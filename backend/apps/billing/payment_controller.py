"""
Production Payment API Controller.

Endpoints:
- POST /api/billing/status/ — Check if payment gateways are configured
- POST /api/billing/create-order/ — Create Razorpay order
- POST /api/billing/verify-payment/ — Verify payment + activate subscription
- POST /api/billing/webhook/razorpay/ — Razorpay webhook handler
- POST /api/billing/webhook/stripe/ — Stripe webhook handler
"""

import json
import logging
import hmac
import hashlib
from decimal import Decimal
import stripe

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView
from rest_framework import status as http_status

from .models import TechnologySubscription, Plan, PaymentTransaction, ProcessedWebhookEvent
from .payment_service import PaymentService, PaymentServiceException
from .email_service import EmailAlertService
from .services import get_user_subscription

logger = logging.getLogger(__name__)


class BillingRateThrottle(UserRateThrottle):
    """Rate limit for payment-related endpoints."""
    rate = '30/minute'


class PaymentStatusView(APIView):
    """Check payment gateway configuration."""
    permission_classes = [AllowAny]

    def get(self, request):
        """Check which gateways are configured."""
        try:
            service = PaymentService(user=None, amount=0)
            gateways = service.check_gateway_configured()
        except Exception as exc:
            logger.warning("Payment status check failed: %s", exc)
            return Response({
                "configured": False,
                "message": "Payment gateway status unavailable.",
                "gateways": {"razorpay": False, "stripe": False},
            }, status=http_status.HTTP_200_OK)

        if not any(gateways.values()):
            logger.warning("Payment gateways not configured")
            return Response({
                "configured": False,
                "message": "Payment gateway is not configured. Please contact support.",
                "gateways": gateways,
            }, status=http_status.HTTP_200_OK)

        return Response({
            "configured": True,
            "gateways": gateways,
        })


class CreatePaymentOrderView(APIView):
    """Create payment order (Razorpay)."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [BillingRateThrottle]

    def post(self, request):
        """POST /api/billing/create-order/
        {
            "technology_id": "...",
            "currency": "INR"
        }
        """
        from apps.question_bank.models import Technology

        technology_id = request.data.get("technology_id")
        if not technology_id:
            return Response(
                {"error": "technology_id is required"},
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            technology = Technology.objects.get(id=technology_id, is_active=True)
        except Technology.DoesNotExist:
            return Response(
                {"error": "Technology not found"},
                status=http_status.HTTP_404_NOT_FOUND,
            )

        # Check if already subscribed
        existing = TechnologySubscription.objects.filter(
            user=request.user,
            technology=technology,
            is_active=True,
            payment_verified=True
        ).first()

        if existing:
            return Response(
                {"error": "You already have access to this technology"},
                status=http_status.HTTP_409_CONFLICT,
            )

        # Get server-side price (CRITICAL: never trust client)
        amount = Decimal(str(getattr(technology, 'price', 0) or 0))
        if amount <= 0:
            return Response(
                {"error": "Price not configured for this technology"},
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Currency is server-side for the same reason the amount above is (audit
        # Z1-10). This read `request.data.get("currency", "INR")` three lines below a
        # comment insisting we never trust the client on price — but amount and
        # currency are one fact, not two. Posting {"currency": "USD"} produced a $499
        # order for a ₹499 product (~83x), and it then passed verification, because
        # payment_service compares the payment against the currency STORED on the
        # order. Technology prices are denominated in INR; CreateRazorpayOrderView
        # already hardcodes it.
        currency = "INR"

        try:
            # Renewal-safe (audit Z1-7). The duplicate guard above filters
            # `is_active=True`, so a LAPSED subscription passes it — and a bare
            # .create() then hit `unique_together = ("user", "technology")` and 500'd.
            # Every attempt to re-subscribe to an expired technology failed, which is
            # the renewal path: the customer most likely to pay could not.
            #
            # get_or_create_technology_subscription takes select_for_update and
            # catches the IntegrityError, so it is also safe against two concurrent
            # checkouts. On an existing row we reset it to pending: this order is not
            # paid yet, and leaving a stale is_active=True would grant access before
            # verification.
            from .subscription_utils import get_or_create_technology_subscription

            tech_sub, _created = get_or_create_technology_subscription(
                request.user,
                technology,
                defaults={
                    "amount": amount,
                    "is_active": False,   # activated after payment verification
                    "payment_verified": False,
                },
            )
            if not _created:
                tech_sub.amount = amount
                tech_sub.is_active = False
                tech_sub.payment_verified = False
                tech_sub.save(
                    update_fields=["amount", "is_active", "payment_verified"]
                )

            # Create payment order via service
            service = PaymentService(
                user=request.user,
                amount=amount,
                currency=currency,
                payment_method="razorpay"
            )

            order_data = service.create_razorpay_order(
                tech_subscription=tech_sub,
                description=f"Subscribe to {technology.name}"
            )

            return Response(order_data, status=http_status.HTTP_201_CREATED)

        except PaymentServiceException as e:
            logger.error(str(e))
            EmailAlertService.send_payment_error_alert(
                request.user,
                technology.name,
                str(e),
                request.data
            )
            return Response(
                {"error": str(e)},
                status=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as e:
            logger.exception(f"Order creation error: {e}")
            EmailAlertService.send_payment_error_alert(
                request.user,
                technology.name,
                str(e),
                request.data
            )
            return Response(
                {"error": "Failed to create payment order"},
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class VerifyPaymentView(APIView):
    """Verify payment (server-side) and activate subscription."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [BillingRateThrottle]

    def post(self, request):
        """POST /api/billing/verify-payment/
        {
            "razorpay_order_id": "...",
            "razorpay_payment_id": "...",
            "razorpay_signature": "...",
            "transaction_id": "..."
        }
        """
        razorpay_order_id = request.data.get("razorpay_order_id")
        razorpay_payment_id = request.data.get("razorpay_payment_id")
        razorpay_signature = request.data.get("razorpay_signature")
        transaction_id = request.data.get("transaction_id")

        if not all([razorpay_order_id, razorpay_payment_id, razorpay_signature, transaction_id]):
            return Response(
                {"error": "Missing payment verification fields"},
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            # Get transaction
            transaction = PaymentTransaction.objects.get(
                id=transaction_id,
                user=request.user,
                status__in=["pending", "processing"]
            )

            # Create service with same user/amount/currency
            service = PaymentService(
                user=request.user,
                amount=transaction.amount,
                currency=transaction.currency,
                payment_method="razorpay"
            )
            service.transaction = transaction

            # Verify payment (server-side)
            verified, message = service.verify_razorpay_payment(
                razorpay_payment_id,
                razorpay_order_id,
                razorpay_signature
            )

            if not verified:
                transaction.mark_failed(message)
                EmailAlertService.send_payment_error_alert(
                    request.user,
                    "Technology Subscription",
                    message,
                    request.data
                )
                logger.warning(f"Payment verification failed: {message}")
                return Response(
                    {"error": message},
                    status=http_status.HTTP_400_BAD_REQUEST,
                )

            # Send confirmation emails
            if transaction.tech_subscription:
                self._send_subscription_emails(
                    request.user,
                    transaction.tech_subscription.technology,
                    transaction.tech_subscription.subscription_id,
                    transaction.amount
                )

            EmailAlertService.send_payment_success_email(request.user, transaction)

            logger.info(f"Payment verified and subscription activated for user {request.user.id}")

            return Response({
                "success": True,
                "message": "Payment verified successfully",
                "transaction_id": str(transaction.id),
                "subscription_id": str(transaction.tech_subscription.subscription_id) if transaction.tech_subscription else None,
            }, status=http_status.HTTP_200_OK)

        except PaymentTransaction.DoesNotExist:
            return Response(
                {"error": "Transaction not found"},
                status=http_status.HTTP_404_NOT_FOUND,
            )
        except PaymentServiceException as e:
            logger.error(str(e))
            EmailAlertService.send_payment_error_alert(
                request.user,
                "Technology Subscription",
                str(e),
                request.data
            )
            return Response(
                {"error": str(e)},
                status=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as e:
            logger.exception(f"Payment verification error: {e}")
            EmailAlertService.send_payment_error_alert(
                request.user,
                "Technology Subscription",
                str(e),
                request.data
            )
            return Response(
                {"error": "Verification failed"},
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def _send_subscription_emails(self, user, technology, sub_id, amount):
        """Send confirmation emails (can be async task later)."""
        try:
            # This would typically be an async task
            from apps.notifications.tasks import send_notification_email
            from django.core.mail import EmailMultiAlternatives

            # User email
            msg_body = f"Welcome! You now have access to {technology.name}"
            msg = EmailMultiAlternatives(
                subject=f"Subscription Confirmed - {technology.name}",
                body=msg_body,
                from_email=settings.EMAIL_HOST_USER,
                to=[user.email]
            )
            msg.send(fail_silently=True)

            # Admin email
            msg_admin = EmailMultiAlternatives(
                subject=f"[NEW SUBSCRIPTION] {technology.name} - {user.email}",
                body=f"User {user.email} subscribed to {technology.name}. Subscription ID: {sub_id}",
                from_email=settings.EMAIL_HOST_USER,
                to=[getattr(settings, 'PAYMENT_EMAIL', settings.PRIMARY_EMAIL)]
            )
            msg_admin.send(fail_silently=True)

        except Exception as e:
            logger.error(f"Failed to send subscription emails: {e}")


class RazorpayWebhookView(APIView):
    """Handle Razorpay webhook events."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        """Razorpay webhook endpoint."""
        try:
            payload = request.body
            signature = request.META.get("HTTP_X_RAZORPAY_SIGNATURE", "")

            # Verify webhook signature.
            # _verify_webhook_signature returns:
            #   None  → webhook secret not configured (log + return 200 to stop retries)
            #   False → signature present but invalid (reject with 401)
            #   True  → valid
            sig_result = self._verify_webhook_signature(payload, signature)
            if sig_result is None:
                from django.conf import settings as django_settings
                if not django_settings.DEBUG:
                    logger.error("Razorpay webhook secret not configured in production")
                    return Response(
                        {"error": "Webhook not configured"},
                        status=http_status.HTTP_503_SERVICE_UNAVAILABLE,
                    )
                return Response({"status": "webhook_secret_not_configured"}, status=http_status.HTTP_200_OK)
            if not sig_result:
                logger.warning("Invalid Razorpay webhook signature")
                return Response(
                    {"error": "Invalid signature"},
                    status=http_status.HTTP_401_UNAUTHORIZED,
                )

            event = json.loads(payload)
            event_type = event.get("event", "")
            # Prefer Razorpay's dedicated event-id header; fall back to the
            # payload id so replays are still deduplicated when the header is
            # absent (older webhook versions / manual replays).
            event_id = (
                request.META.get("HTTP_X_RAZORPAY_EVENT_ID", "")
                or event.get("id")
                or event.get("event_id", "")
            )

            # Replay window. Razorpay redelivers a FAILED event for up to 24h and keeps
            # the original ``created_at``, so a flat 5-minute limit made every retry
            # of an event that failed once look "stale" and get dropped: a paid
            # customer could never be fulfilled after a transient error. When a
            # durable event id exists, replays are stopped by ProcessedWebhookEvent
            # (below), so the age limit only needs to bound redelivery (24h). Events
            # with no id have no durable gate and keep the strict 5-minute limit.
            import time as _time
            event_ts = event.get("created_at")
            max_age = 86400 if event_id else 300
            if event_ts:
                age_seconds = _time.time() - int(event_ts)
                if age_seconds > max_age:
                    logger.warning(
                        "Razorpay webhook too old (%ds), possible replay: %s",
                        int(age_seconds), event_id,
                    )
                    return Response({"status": "stale_event"}, status=http_status.HTTP_200_OK)

            # Fast-path dedup via Redis (best-effort). A Redis flush would reopen
            # the replay window, so the durable ProcessedWebhookEvent row below is
            # the authoritative idempotency gate.
            cache_key = None
            if event_id:
                cache_key = f"razorpay_webhook:{event_id}"
                if not cache.add(cache_key, True, timeout=86400):
                    logger.info("Duplicate Razorpay webhook ignored (cache): %s", event_id)
                    return Response({"status": "duplicate"})

            logger.info(f"Razorpay webhook: {event_type}")

            def _dispatch():
                if event_type == "payment.authorized":
                    self._handle_payment_authorized(event)
                elif event_type == "payment.failed":
                    self._handle_payment_failed(event)
                elif event_type == "payment.captured":
                    self._handle_payment_captured(event)
                elif event_type in ("refund.processed", "refund.created"):
                    self._handle_refund_processed(event)

            if event_id:
                # Durable, authoritative idempotency: create the processed-event
                # row and run fulfillment atomically. On replay the row already
                # exists (created is False) so we skip fulfillment entirely.
                with transaction.atomic():
                    _, created = ProcessedWebhookEvent.objects.get_or_create(
                        event_id=event_id,
                        defaults={"provider": "razorpay"},
                    )
                    if not created:
                        logger.info("Duplicate Razorpay webhook ignored (db): %s", event_id)
                        return Response({"status": "duplicate"})
                    _dispatch()
            else:
                # No event id available — fall back to prior behaviour (no durable
                # gate) rather than crash.
                _dispatch()

            return Response({"status": "ok"})

        except json.JSONDecodeError:
            logger.error("Invalid webhook payload")
            return Response(
                {"error": "Invalid JSON"},
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            logger.error(f"Webhook processing error: {e}")
            # The durable row rolled back with the transaction; also drop the Redis
            # fast-path marker, otherwise the gateway's retry is answered "duplicate"
            # and the failed event is lost for good.
            try:
                if cache_key:
                    cache.delete(cache_key)
            except Exception:  # noqa: BLE001
                pass
            return Response(
                {"error": "Error processing webhook"},
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def _verify_webhook_signature(self, payload, signature):
        """Verify Razorpay webhook signature using RAZORPAY_WEBHOOK_SECRET.

        IMPORTANT: The webhook secret is separate from RAZORPAY_KEY_SECRET.
        Do NOT fall back to the key secret — they are different credentials.
        If the webhook secret is not configured, return None so the caller
        can return HTTP 200 (to stop Razorpay retries) while logging the error.
        """
        secret = getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")
        if not secret:
            logger.error(
                "RAZORPAY_WEBHOOK_SECRET is not configured — webhook signature "
                "cannot be verified. Set the env var to the secret configured "
                "in the Razorpay dashboard."
            )
            return None  # None signals 'unconfigured', distinct from False ('bad sig')

        expected_sig = hmac.new(
            secret.encode(),
            payload,
            hashlib.sha256
        ).hexdigest()

        return hmac.compare_digest(signature, expected_sig)

    def _handle_payment_authorized(self, event):
        """Handle payment.authorized event."""
        try:
            payment_data = event.get("payload", {}).get("payment", {}).get("entity", {})
            order_id = payment_data.get("order_id", "")
            payment_id = payment_data.get("id", "")

            transaction = PaymentTransaction.objects.filter(
                gateway_order_id=order_id
            ).first()

            if transaction:
                logger.info(f"Payment authorized: {payment_id}")

        except Exception as e:
            logger.error(f"Error handling payment.authorized: {e}")

    def _handle_payment_failed(self, event):
        """Handle payment.failed event.

        PRODUCTION_AUDIT REL-06 / idempotency: a late or replayed ``payment.failed``
        must NOT overwrite a transaction that has already been captured/succeeded
        or refunded. We lock the row and only fail it when it is still in a
        non-terminal state.
        """
        try:
            payment_data = event.get("payload", {}).get("payment", {}).get("entity", {})
            order_id = payment_data.get("order_id", "")
            # error_description is the correct Razorpay field for failure reason
            error_obj = payment_data.get("error_description", "")
            reason = error_obj or payment_data.get("description", "") or "Payment declined"

            from django.db import transaction as db_transaction

            with db_transaction.atomic():
                tx = (
                    PaymentTransaction.objects.select_for_update()
                    .filter(gateway_order_id=order_id)
                    .first()
                )
                if not tx:
                    return
                if tx.status in ("success", "refunded"):
                    logger.info(
                        "Ignoring payment.failed for already-%s transaction %s",
                        tx.status, tx.id,
                    )
                    return
                tx.mark_failed(reason)
                logger.warning(f"Payment failed for transaction {tx.id}: {reason}")

        except Exception as e:
            logger.error(f"Error handling payment.failed: {e}")

    def _handle_payment_captured(self, event):
        """Handle payment.captured event."""
        try:
            payment_data = event.get("payload", {}).get("payment", {}).get("entity", {})
            payment_id = payment_data.get("id", "")
            order_id = payment_data.get("order_id", "")

            # Idempotent handling: find transaction and process only once
            transaction = PaymentTransaction.objects.filter(gateway_order_id=order_id).first()

            if not transaction:
                logger.warning(f"No transaction found for order_id={order_id} (payment_id={payment_id})")
                return

            # Use DB-level locking to prevent concurrent processing
            from django.db import transaction as db_transaction
            with db_transaction.atomic():
                tx = PaymentTransaction.objects.select_for_update().get(id=transaction.id)

                # If already successful with same payment id, skip
                if tx.status == 'success' and tx.gateway_payment_id == payment_id:
                    logger.info(f"Duplicate webhook ignored for payment {payment_id}")
                    return
                # Out-of-order / replayed capture after a refund: refunded is terminal.
                # Re-activating here would hand access back for a refunded payment.
                if tx.status == 'refunded':
                    logger.info("Ignoring payment.captured for refunded tx %s", tx.id)
                    return

                # Mark as processing to avoid races
                tx.status = 'processing'
                tx.save(update_fields=['status'])

                # Validate amount before activation
                if int(payment_data.get("amount", 0)) != int(tx.amount * 100):
                    logger.error(
                        "Webhook amount mismatch for order %s: expected %s got %s",
                        order_id, tx.amount, payment_data.get("amount"),
                    )
                    tx.mark_failed("Webhook amount mismatch")
                    return

                # MERGE the payment entity into the existing gateway_response
                # rather than replacing it — the original order metadata
                # (technology_id / product_type / plan_code) lives there and is
                # required by _activate_subscription to resolve what to fulfil.
                # Overwriting it would leave a captured payment with no product
                # to grant (silent paid-but-no-access).
                merged_response = tx.gateway_response if isinstance(tx.gateway_response, dict) else {}
                merged_response = {**merged_response, "payment": payment_data}
                tx.mark_success(gateway_payment_id=payment_id, gateway_response=merged_response)
                service = PaymentService(
                    user=tx.user,
                    amount=tx.amount,
                    currency=tx.currency,
                    payment_method="razorpay",
                )
                service.transaction = tx
                service._activate_subscription(tx)
                logger.info(f"Payment captured and subscription activated: {payment_id} -> tx {tx.id}")
                from apps.account_data.services import audit
                audit(tx.user, "entitlement_changed", change="activated", transaction_id=str(tx.id))

        except Exception as e:
            logger.error(f"Error handling payment.captured: {e}")
            # Propagate: swallowing it committed the dedupe row and answered 200, so the
            # gateway never retried and a paid customer stayed without access.
            raise

    def _handle_refund_processed(self, event):
        """Apply a gateway refund exactly once (by refund id), order-independent."""
        from decimal import Decimal

        from django.db import transaction as db_transaction

        refund = event.get("payload", {}).get("refund", {}).get("entity", {})
        refund_id = refund.get("id", "")
        payment_id = refund.get("payment_id", "")
        amount_paise = int(refund.get("amount", 0) or 0)
        if not refund_id or not payment_id or amount_paise <= 0:
            logger.warning("Malformed refund webhook ignored")
            return

        with db_transaction.atomic():
            tx = (
                PaymentTransaction.objects.select_for_update()
                .filter(gateway_payment_id=payment_id)
                .first()
            )
            if tx is None:
                # Refund arrived before the capture was recorded (out-of-order).
                # Fail so the gateway redelivers once payment.captured has landed.
                raise LookupError(f"refund for unknown payment {payment_id}")
            gw = tx.gateway_response if isinstance(tx.gateway_response, dict) else {}
            refunds = list(gw.get("refunds") or [])
            if any(r.get("id") == refund_id for r in refunds):
                return  # already counted (admin action or an earlier delivery)
            refunds.append({"id": refund_id, "amount": amount_paise, "status": "processed", "by": "webhook"})
            gw["refunds"] = refunds
            tx.gateway_response = gw
            tx.refunded_amount = min(
                tx.amount, (tx.refunded_amount or Decimal("0")) + Decimal(amount_paise) / Decimal(100)
            )
            if tx.refunded_amount >= tx.amount:
                tx.status = "refunded"
            tx.save(update_fields=["gateway_response", "refunded_amount", "status"])
            if tx.status == "refunded":
                from .views import _revoke_entitlement_for_transaction

                _revoke_entitlement_for_transaction(tx)
            from apps.account_data.services import audit

            audit(tx.user, "refund_applied", transaction_id=str(tx.id), refund_id=refund_id,
                  full=tx.status == "refunded")


class StripeWebhookView(APIView):
    """Handle Stripe webhook events with signature verification and idempotency."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        payload = request.body
        sig_header = request.META.get('HTTP_STRIPE_SIGNATURE', '')

        if not settings.STRIPE_WEBHOOK_SECRET:
            logger.error("Stripe webhook secret not configured")
            return Response({"error": "Stripe not configured"}, status=http_status.HTTP_503_SERVICE_UNAVAILABLE)

        try:
            event = stripe.Webhook.construct_event(
                payload=payload, sig_header=sig_header, secret=settings.STRIPE_WEBHOOK_SECRET
            )
        except ValueError:
            logger.error("Invalid Stripe webhook payload")
            return Response({"error": "Invalid payload"}, status=http_status.HTTP_400_BAD_REQUEST)
        except stripe.error.SignatureVerificationError:
            logger.warning("Invalid Stripe webhook signature")
            return Response({"error": "Invalid signature"}, status=http_status.HTTP_401_UNAUTHORIZED)

        event_id = event.get('id')
        event_type = event.get('type')
        logger.info(f"Stripe webhook received: {event_type} (id={event_id})")

        def _dispatch():
            if event_type == 'checkout.session.completed':
                self._handle_checkout_session_completed(event)
            elif event_type == 'invoice.payment_succeeded':
                self._handle_invoice_payment_succeeded(event)
            # Add more event types as needed

        try:
            if event_id:
                # Durable idempotency, matching the Razorpay handler above.
                #
                # This used to be `cache.add(f"stripe_webhook:{id}", ttl=1h)`.
                # Redis-only, and only one hour — while Stripe retries failed
                # webhooks for up to three days. A Redis restart or eviction
                # inside that window reopened a double-fulfillment hole: a replay
                # re-ran activate_interview_plan, resetting interviews_remaining
                # and extending period_end by another 365 days on a single
                # payment. The Razorpay path was hardened for exactly this reason
                # and Stripe never got the same treatment.
                with transaction.atomic():
                    _, created = ProcessedWebhookEvent.objects.get_or_create(
                        event_id=event_id,
                        defaults={"provider": "stripe"},
                    )
                    if not created:
                        logger.info("Duplicate Stripe webhook ignored (db): %s", event_id)
                        return Response({"status": "duplicate"})
                    _dispatch()
            else:
                # No event id — fall back rather than crash, same as Razorpay.
                _dispatch()

            return Response({"status": "ok"})
        except Exception as e:
            logger.exception(f"Error processing Stripe event {event_id}: {e}")
            return Response({"error": "processing error"}, status=http_status.HTTP_500_INTERNAL_SERVER_ERROR)

    def _handle_checkout_session_completed(self, event):
        session = event.get('data', {}).get('object', {})
        session_id = session.get('id')

        if not session_id:
            logger.warning("Stripe session.completed without id")
            return

        transaction = PaymentTransaction.objects.filter(gateway_order_id=session_id).first()
        if not transaction:
            logger.warning(f"No transaction for Stripe session {session_id}")
            return

        from django.db import transaction as db_transaction
        with db_transaction.atomic():
            tx = PaymentTransaction.objects.select_for_update().get(id=transaction.id)
            if tx.status == 'success':
                logger.info(f"Stripe session already processed for tx {tx.id}")
                return

            # Fetch session details from Stripe to validate amounts
            stripe.api_key = settings.STRIPE_SECRET_KEY
            try:
                stripe_session = stripe.checkout.Session.retrieve(session_id)
            except Exception as e:
                logger.error(f"Failed to retrieve Stripe session {session_id}: {e}")
                tx.mark_failed(str(e))
                return

            _ps = getattr(stripe_session, 'payment_status', None) or (
                stripe_session.get('payment_status') if hasattr(stripe_session, 'get') else None)
            if _ps not in (None, 'paid', 'no_payment_required'):
                logger.warning(f"Stripe session {session_id} not paid ({_ps}) — not activating")
                return

            # Validate amount if available (may be subscription-based)
            amount_total = getattr(stripe_session, 'amount_total', None) or stripe_session.get('amount_total')
            if amount_total is not None:
                # Stripe amount is in cents
                expected = int(tx.amount * 100)
                if int(amount_total) != expected:
                    tx.mark_failed('Amount mismatch')
                    logger.error(f"Stripe amount mismatch for tx {tx.id}: expected {expected}, got {amount_total}")
                    return

            # Mark success and activate subscription
            tx.mark_success(gateway_payment_id=stripe_session.payment_intent or stripe_session.id, gateway_response=stripe_session)
            service = PaymentService(user=tx.user, amount=tx.amount, currency=tx.currency, payment_method='stripe')
            service.transaction = tx
            service._activate_subscription(tx)

    def _handle_invoice_payment_succeeded(self, event):
        invoice = event.get('data', {}).get('object', {})
        invoice_id = invoice.get('id')

        if not invoice_id:
            logger.warning('Stripe invoice.payment_succeeded without id')
            return

        transaction = PaymentTransaction.objects.filter(gateway_order_id=invoice_id).first()
        if not transaction:
            logger.warning(f"No transaction for Stripe invoice {invoice_id}")
            return

        from django.db import transaction as db_transaction
        with db_transaction.atomic():
            tx = PaymentTransaction.objects.select_for_update().get(id=transaction.id)
            if tx.status == 'success':
                logger.info(f"Stripe invoice already processed for tx {tx.id}")
                return

            # Mark success
            tx.mark_success(gateway_payment_id=invoice.get('charge') or invoice_id, gateway_response=invoice)
            service = PaymentService(user=tx.user, amount=tx.amount, currency=tx.currency, payment_method='stripe')
            service.transaction = tx
            service._activate_subscription(tx)
