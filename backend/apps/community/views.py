import logging
from django.db import models, transaction
from django.db.models import F
from django.db.models.functions import Greatest
from rest_framework import status as http_status
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.views import APIView

from common.throttles import (
    UgcLightThrottle,
    UgcReportThrottle,
    UgcUploadThrottle,
    UgcWriteThrottle,
)
from rest_framework.pagination import PageNumberPagination

from .models import Thread, Reply, ThreadVote
from .serializers import (
    ThreadListSerializer,
    ThreadDetailSerializer,
    ReplySerializer,
)

logger = logging.getLogger(__name__)


def _record_moderation(actor, thread, changes: dict) -> None:
    """Record who moderated what (audit Z3-8).

    Pinning, locking and soft-deleting other people's threads left no trace at all,
    so "why was my thread removed?" had no answer and neither did "who removed it".
    The Z2-4 meta-audit made the same argument for clearing the security log: an
    accountability trail that can be bypassed provides the *appearance* of
    accountability rather than the fact of it.

    Uses `action="admin_action"`, deliberately — that action is outside
    `_SECURITY_CLEAR_ACTIONS`, so these rows survive the security-log sweep. A
    moderation record deleted by an unrelated cleanup would be worse than none,
    because the gap reads as "nothing happened".

    Best-effort: a bookkeeping failure must not block a moderator mid-action, but it
    is logged at ERROR rather than swallowed, because the resulting action is
    unattributed.
    """
    try:
        from apps.audit.models import AuditLog

        AuditLog.objects.create(
            user=actor,
            action="admin_action",
            resource=f"/community/threads/{thread.id}",
            metadata={
                "event": "thread_moderated",
                "thread_id": str(thread.id),
                "thread_author_id": thread.author_id,
                "changes": changes,
            },
        )
    except Exception as exc:
        logger.error(
            "Moderation meta-audit failed for thread %s by user %s (%s) — this "
            "action is now unattributed",
            thread.id, getattr(actor, "id", "?"), exc,
        )


class ThreadPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50


class ThreadListView(APIView):
    """List threads or create a new thread."""
    permission_classes = [IsAuthenticatedOrReadOnly]
    throttle_classes = [UgcWriteThrottle]

    def get(self, request):
        threads = Thread.objects.filter(is_deleted=False).select_related("author", "technology")

        # Filter by technology
        tech = request.query_params.get("technology")
        if tech:
            threads = threads.filter(technology__slug=tech)

        # Search
        search = request.query_params.get("search")
        if search:
            threads = threads.filter(
                models.Q(title__icontains=search) | models.Q(body__icontains=search)
            )

        paginator = ThreadPagination()
        page = paginator.paginate_queryset(threads, request)
        serializer = ThreadListSerializer(page, many=True, context={"request": request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Authentication required"},
                status=http_status.HTTP_401_UNAUTHORIZED,
            )
        serializer = ThreadListSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save(author=request.user)
        return Response(serializer.data, status=http_status.HTTP_201_CREATED)


class ThreadDetailView(APIView):
    """Get, update, or delete a thread."""
    permission_classes = [IsAuthenticatedOrReadOnly]
    throttle_classes = [UgcWriteThrottle]

    def get(self, request, thread_id):
        try:
            thread = Thread.objects.select_related("author", "technology").prefetch_related(
                "attachments",
                "replies__attachments",
                "replies__reactions",
                "replies__author",
                "replies__children__attachments",
                "replies__children__reactions",
                "replies__children__author",
            ).get(
                id=thread_id, is_deleted=False
            )
        except Thread.DoesNotExist:
            return Response({"error": "Thread not found"}, status=http_status.HTTP_404_NOT_FOUND)

        serializer = ThreadDetailSerializer(thread, context={"request": request})
        return Response(serializer.data)

    def patch(self, request, thread_id):
        try:
            thread = Thread.objects.get(id=thread_id, is_deleted=False)
        except Thread.DoesNotExist:
            return Response({"error": "Thread not found"}, status=http_status.HTTP_404_NOT_FOUND)

        # Only author or admin can edit
        if thread.author != request.user and not request.user.is_staff:
            return Response({"error": "Permission denied"}, status=http_status.HTTP_403_FORBIDDEN)

        allowed_fields = ["title", "body"]
        if request.user.is_staff:
            allowed_fields.extend(["is_pinned", "is_locked"])

        # `title` is CharField(max_length=300) and this wrote straight through with
        # setattr, so a 301-character title reached the database and came back as a
        # DataError — a 500 for what is plainly a bad request (audit Z3-8).
        title = request.data.get("title")
        if title is not None and len(str(title)) > 300:
            return Response(
                {"error": "Title must be 300 characters or fewer."},
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        if title is not None and not str(title).strip():
            return Response(
                {"error": "Title cannot be empty."},
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        # Moderator actions are recorded before they take effect, and only when a
        # moderator is acting on someone else's thread — an author editing their own
        # post is not moderation, and logging it would bury the rows that matter.
        moderation_changes = {
            f: request.data[f]
            for f in ("is_pinned", "is_locked")
            if f in request.data and getattr(thread, f) != request.data[f]
        }
        if moderation_changes and thread.author_id != request.user.id:
            _record_moderation(request.user, thread, moderation_changes)

        from .serializers import sanitize_text

        for field in allowed_fields:
            if field in request.data:
                value = request.data[field]
                if field in ("title", "body"):
                    # Same HTML stripping as create; edits used to bypass it.
                    value = sanitize_text(str(value))
                setattr(thread, field, value)
        thread.save()

        serializer = ThreadDetailSerializer(thread, context={"request": request})
        return Response(serializer.data)

    def delete(self, request, thread_id):
        try:
            thread = Thread.objects.get(id=thread_id, is_deleted=False)
        except Thread.DoesNotExist:
            return Response({"error": "Thread not found"}, status=http_status.HTTP_404_NOT_FOUND)

        # Only author or admin can delete
        if thread.author != request.user and not request.user.is_staff:
            return Response({"error": "Permission denied"}, status=http_status.HTTP_403_FORBIDDEN)

        if thread.author_id != request.user.id:
            _record_moderation(request.user, thread, {"is_deleted": True})

        thread.is_deleted = True
        thread.save(update_fields=["is_deleted"])
        return Response(status=http_status.HTTP_204_NO_CONTENT)


class ReplyView(APIView):
    """Create a reply to a thread."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [UgcWriteThrottle]

    def post(self, request, thread_id):
        try:
            thread = Thread.objects.get(id=thread_id, is_deleted=False)
        except Thread.DoesNotExist:
            return Response({"error": "Thread not found"}, status=http_status.HTTP_404_NOT_FOUND)

        if thread.is_locked and not request.user.is_staff:
            return Response(
                {"error": "This thread is locked"},
                status=http_status.HTTP_403_FORBIDDEN,
            )

        serializer = ReplySerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        # A reply's parent must live in THIS thread. `parent` is client-writable, so a
        # reply posted to an open thread could be parented onto a reply in a locked (or
        # otherwise inaccessible) thread and would then render there, bypassing the lock.
        parent = serializer.validated_data.get("parent")
        if parent is not None and (parent.thread_id != thread.id or parent.is_deleted):
            return Response(
                {"error": "Parent reply does not belong to this thread"},
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        reply = serializer.save(author=request.user, thread=thread)

        # Update reply count
        Thread.objects.filter(id=thread_id).update(reply_count=F("reply_count") + 1)

        # Parse @mentions and notify mentioned users
        import re
        reply_content = reply.body or ""
        mentioned_usernames = re.findall(r'@(\w+)', reply_content)
        for username in set(mentioned_usernames):
            try:
                from django.contrib.auth import get_user_model
                User = get_user_model()
                mentioned_user = User.objects.filter(username=username).first()
                if mentioned_user and mentioned_user != request.user:
                    # Shared helper so the user's in-app preference is honoured
                    # (audit Z3-6) — this wrote straight to the table before.
                    from apps.notifications.email_helpers import (
                        deliver_inapp_notification,
                    )
                    deliver_inapp_notification(
                        mentioned_user,
                        'system',
                        f'@{request.user.username} mentioned you',
                        reply_content[:200],
                        {'mention_by': request.user.username, 'thread_id': str(thread_id)},
                    )
            except Exception:
                pass

        return Response(serializer.data, status=http_status.HTTP_201_CREATED)


class ReplyDetailView(APIView):
    """Update or delete a reply."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [UgcWriteThrottle]

    def patch(self, request, reply_id):
        try:
            reply = Reply.objects.get(id=reply_id, is_deleted=False)
        except Reply.DoesNotExist:
            return Response({"error": "Reply not found"}, status=http_status.HTTP_404_NOT_FOUND)

        if reply.author != request.user and not request.user.is_staff:
            return Response({"error": "Permission denied"}, status=http_status.HTTP_403_FORBIDDEN)

        if "body" in request.data:
            from .serializers import sanitize_text

            reply.body = sanitize_text(str(request.data["body"]))
            reply.save(update_fields=["body", "updated_at"])

        serializer = ReplySerializer(reply, context={"request": request})
        return Response(serializer.data)

    def delete(self, request, reply_id):
        try:
            reply = Reply.objects.get(id=reply_id, is_deleted=False)
        except Reply.DoesNotExist:
            return Response({"error": "Reply not found"}, status=http_status.HTTP_404_NOT_FOUND)

        if reply.author != request.user and not request.user.is_staff:
            return Response({"error": "Permission denied"}, status=http_status.HTTP_403_FORBIDDEN)

        reply.is_deleted = True
        reply.save(update_fields=["is_deleted"])

        # Update reply count
        Thread.objects.filter(id=reply.thread_id).update(reply_count=F("reply_count") - 1)

        return Response(status=http_status.HTTP_204_NO_CONTENT)


class VoteView(APIView):
    """Vote on a thread or reply."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [UgcLightThrottle]

    def post(self, request, thread_id=None, reply_id=None):
        vote_type = request.data.get("vote_type", "up")
        if vote_type not in ("up", "down"):
            return Response(
                {"error": "Invalid vote type"},
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        try:
            if thread_id:
                return self._vote_thread(request, thread_id, vote_type)
            if reply_id:
                return self._vote_reply(request, reply_id, vote_type)
            return Response({"error": "Invalid target"}, status=http_status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            logger.exception("Vote failed for thread=%s reply=%s: %s", thread_id, reply_id, exc)
            return Response(
                {"error": "Vote could not be recorded"},
                status=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def _vote_thread(self, request, thread_id, vote_type):
        try:
            target = Thread.objects.get(id=thread_id, is_deleted=False)
        except Thread.DoesNotExist:
            return Response({"error": "Thread not found"}, status=http_status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            return self._apply_thread_vote(request, thread_id, target, vote_type)

    def _apply_thread_vote(self, request, thread_id, target, vote_type):
        existing = ThreadVote.objects.filter(user=request.user, thread=target).first()
        if existing:
            if existing.vote_type == vote_type:
                existing.delete()
                if vote_type == "up" and target.upvotes > 0:
                    Thread.objects.filter(id=thread_id).update(
                        upvotes=Greatest(F("upvotes") - 1, 0)
                    )
                return Response({"status": "vote_removed"})
            was_up = existing.vote_type == "up"
            existing.vote_type = vote_type
            existing.save(update_fields=["vote_type"])
            if was_up and vote_type == "down" and target.upvotes > 0:
                Thread.objects.filter(id=thread_id).update(
                    upvotes=Greatest(F("upvotes") - 1, 0)
                )
            elif not was_up and vote_type == "up":
                Thread.objects.filter(id=thread_id).update(upvotes=F("upvotes") + 1)
            return Response({"status": "vote_changed"})

        ThreadVote.objects.create(user=request.user, thread=target, vote_type=vote_type)
        if vote_type == "up":
            Thread.objects.filter(id=thread_id).update(upvotes=F("upvotes") + 1)
        return Response({"status": "voted"}, status=http_status.HTTP_201_CREATED)

    def _vote_reply(self, request, reply_id, vote_type):
        try:
            target = Reply.objects.get(id=reply_id, is_deleted=False)
        except Reply.DoesNotExist:
            return Response({"error": "Reply not found"}, status=http_status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            return self._apply_reply_vote(request, reply_id, target, vote_type)

    def _apply_reply_vote(self, request, reply_id, target, vote_type):
        existing = ThreadVote.objects.filter(user=request.user, reply=target).first()
        if existing:
            if existing.vote_type == vote_type:
                existing.delete()
                if vote_type == "up" and target.upvotes > 0:
                    Reply.objects.filter(id=reply_id).update(
                        upvotes=Greatest(F("upvotes") - 1, 0)
                    )
                return Response({"status": "vote_removed"})
            was_up = existing.vote_type == "up"
            existing.vote_type = vote_type
            existing.save(update_fields=["vote_type"])
            if was_up and vote_type == "down" and target.upvotes > 0:
                Reply.objects.filter(id=reply_id).update(
                    upvotes=Greatest(F("upvotes") - 1, 0)
                )
            elif not was_up and vote_type == "up":
                Reply.objects.filter(id=reply_id).update(upvotes=F("upvotes") + 1)
            return Response({"status": "vote_changed"})

        ThreadVote.objects.create(user=request.user, reply=target, vote_type=vote_type)
        if vote_type == "up":
            Reply.objects.filter(id=reply_id).update(upvotes=F("upvotes") + 1)
        return Response({"status": "voted"}, status=http_status.HTTP_201_CREATED)


class ThreadAttachmentUploadView(APIView):
    """Upload screenshot/image to a thread or reply."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [UgcUploadThrottle]
    MAX_BYTES = 5 * 1024 * 1024

    def post(self, request, thread_id):
        try:
            thread = Thread.objects.get(id=thread_id, is_deleted=False)
        except Thread.DoesNotExist:
            return Response({"error": "Thread not found"}, status=http_status.HTTP_404_NOT_FOUND)

        # Only the thread's author (or staff) may attach to the thread, and only a
        # reply's author (or staff) to a reply. This was open to any signed-in user.
        _reply_id = request.data.get("reply_id")
        if _reply_id:
            _target = Reply.objects.filter(id=_reply_id, thread=thread, is_deleted=False).first()
            if _target is not None and _target.author_id != request.user.id and not request.user.is_staff:
                return Response({"error": "Permission denied"}, status=http_status.HTTP_403_FORBIDDEN)
        elif thread.author_id != request.user.id and not request.user.is_staff:
            return Response({"error": "Permission denied"}, status=http_status.HTTP_403_FORBIDDEN)

        upload = request.FILES.get("file")
        if not upload:
            return Response({"error": "No file"}, status=http_status.HTTP_400_BAD_REQUEST)
        if upload.size > self.MAX_BYTES:
            return Response({"error": "Max 5MB"}, status=http_status.HTTP_400_BAD_REQUEST)

        from common.media_utils import validate_image_upload, image_specs_for_api
        try:
            validate_image_upload(upload, "community_screenshot")
        except ValueError as exc:
            return Response(
                {"error": str(exc), "spec": image_specs_for_api().get("community_screenshot")},
                status=http_status.HTTP_400_BAD_REQUEST,
            )

        reply_id = request.data.get("reply_id")
        reply = None
        if reply_id:
            reply = Reply.objects.filter(id=reply_id, thread=thread, is_deleted=False).first()
            if not reply:
                return Response({"error": "Reply not found"}, status=http_status.HTTP_404_NOT_FOUND)

        from .models import ThreadAttachment
        from .serializers import ThreadAttachmentSerializer

        att = ThreadAttachment.objects.create(
            thread=thread if not reply else None,
            reply=reply,
            uploaded_by=request.user,
            file=upload,
            original_name=upload.name[:255],
            content_type=upload.content_type or "",
        )
        return Response(
            ThreadAttachmentSerializer(att, context={"request": request}).data,
            status=http_status.HTTP_201_CREATED,
        )


class ReplyReactionView(APIView):
    """Toggle emoji reaction on a reply."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [UgcLightThrottle]
    ALLOWED = ("👍", "👎", "❤️", "🎉", "😂", "🚀", "👀", "✅", "🔥", "💡")

    def post(self, request, reply_id):
        emoji = (request.data.get("emoji") or "").strip()
        if emoji not in self.ALLOWED:
            return Response({"error": "Invalid emoji"}, status=http_status.HTTP_400_BAD_REQUEST)
        try:
            reply = Reply.objects.get(id=reply_id, is_deleted=False)
        except Reply.DoesNotExist:
            return Response({"error": "Reply not found"}, status=http_status.HTTP_404_NOT_FOUND)

        from .models import ReplyReaction
        from .serializers import ReplySerializer

        existing = ReplyReaction.objects.filter(reply=reply, user=request.user, emoji=emoji).first()
        if existing:
            existing.delete()
        else:
            ReplyReaction.objects.create(reply=reply, user=request.user, emoji=emoji)

        reply.refresh_from_db()
        return Response(ReplySerializer(reply, context={"request": request}).data)


class ThreadReportView(APIView):
    """Report a community thread for moderation."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [UgcReportThrottle]

    def post(self, request, thread_id):
        from .models import ThreadReport

        try:
            thread = Thread.objects.get(id=thread_id, is_deleted=False)
        except Thread.DoesNotExist:
            return Response({"error": "Thread not found"}, status=http_status.HTTP_404_NOT_FOUND)

        reason = (request.data.get("reason") or "other").strip()
        valid = {c[0] for c in ThreadReport.REASON_CHOICES}
        if reason not in valid:
            return Response({"error": "Invalid reason"}, status=http_status.HTTP_400_BAD_REQUEST)

        details = (request.data.get("details") or "").strip()[:2000]
        report, created = ThreadReport.objects.get_or_create(
            thread=thread,
            reporter=request.user,
            defaults={"reason": reason, "details": details},
        )
        if not created:
            return Response({"error": "You already reported this thread"}, status=http_status.HTTP_400_BAD_REQUEST)
        return Response(
            {"reported": True, "id": str(report.id), "status": report.status},
            status=http_status.HTTP_201_CREATED,
        )
