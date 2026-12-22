"""System checks for payment configuration.

A blank Razorpay key makes checkout fail at request time with a generic error;
a blank webhook secret makes every webhook 503, so paid orders are never
fulfilled when the browser closes before /verify. Surface both at deploy time.
"""

from django.conf import settings
from django.core import checks


@checks.register(checks.Tags.security, deploy=True)
def payment_gateway_config(app_configs, **kwargs):
    if settings.DEBUG:
        return []
    msgs = []
    key_id = getattr(settings, "RAZORPAY_KEY_ID", "")
    key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", "")
    hook_secret = getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")
    stripe_ok = bool(getattr(settings, "STRIPE_SECRET_KEY", ""))

    if not (key_id and key_secret) and not stripe_ok:
        msgs.append(checks.Error(
            "No payment gateway configured: RAZORPAY_KEY_ID/RAZORPAY_KEY_SECRET are empty.",
            hint="Set the Razorpay keys (env or Vault secret/fixitlab/config).",
            id="billing.E001",
        ))
    if key_id and not hook_secret:
        msgs.append(checks.Error(
            "RAZORPAY_WEBHOOK_SECRET is empty: webhooks return 503 and paid orders "
            "are only fulfilled if the browser reaches /verify.",
            hint="Set it to the secret entered in the Razorpay dashboard webhook.",
            id="billing.E002",
        ))
    if key_id.startswith("rzp_test_"):
        msgs.append(checks.Warning(
            "Razorpay is using TEST keys in a non-DEBUG deployment.",
            id="billing.W001",
        ))
    if hook_secret.startswith("CHANGE-ME"):
        msgs.append(checks.Error(
            "RAZORPAY_WEBHOOK_SECRET is still the example placeholder.",
            id="billing.E003",
        ))
    return msgs
