"""Security audit 2026-10: controls the React UI merely displays must be enforced by the API.

Covers: every /api/admin/* route is staff-only, community ownership/lock rules, and
paid-feature 403s for a free user calling the API directly.
"""
import re

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import get_resolver
from django.urls.resolvers import URLResolver
from rest_framework.test import APIClient

from apps.community.models import Reply, Thread
from apps.question_bank.models import Scenario, Technology

User = get_user_model()
PW = "Str0ng-Pass-1!xyz"
# Intentionally reachable with a monitoring-agent token as well as by staff.
AGENT_TOKEN_ROUTES = {"api/admin/monitoring/metrics/"}


def _admin_routes():
    out = []

    def walk(patterns, prefix):
        for p in patterns:
            full = prefix + str(p.pattern)
            if isinstance(p, URLResolver):
                walk(p.url_patterns, full)
            elif full.startswith("api/admin/"):
                out.append(full)

    walk(get_resolver().url_patterns, "")
    return out


def _materialize(route):
    route = re.sub(r"<uuid:[^>]+>", "00000000-0000-0000-0000-000000000001", route)
    route = re.sub(r"<int:[^>]+>", "1", route)
    route = re.sub(r"<str:[^>]+>", "x", route)
    route = re.sub(r"<slug:[^>]+>", "x", route)
    return "/" + route


class AdminRoutesAreStaffOnlyTests(TestCase):
    def setUp(self):
        self.learner = User.objects.create_user("l@example.com", "l@example.com", PW)

    def test_route_inventory_is_not_empty(self):
        self.assertGreater(len(_admin_routes()), 80)

    def test_anonymous_and_non_staff_rejected_on_every_admin_route(self):
        anon = APIClient()
        user = APIClient()
        user.force_authenticate(self.learner)
        bad = []
        for route in _admin_routes():
            if route in AGENT_TOKEN_ROUTES:
                continue
            url = _materialize(route)
            for client, label in ((anon, "anon"), (user, "learner")):
                for method in ("get", "post", "put", "patch", "delete"):
                    code = getattr(client, method)(url, {}, format="json").status_code
                    if code not in (401, 403, 405):
                        bad.append((label, method.upper(), url, code))
        self.assertEqual(bad, [])


class CommunityOwnershipTests(TestCase):
    def setUp(self):
        self.tech = Technology.objects.create(name="Comm", slug="comm")
        self.author = User.objects.create_user("au@example.com", "au", PW)
        self.other = User.objects.create_user("ot@example.com", "ot", PW)
        self.thread = Thread.objects.create(author=self.author, title="t", body="b", technology=self.tech)
        self.reply = Reply.objects.create(thread=self.thread, author=self.author, body="r")

    def _c(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_non_author_cannot_edit_or_delete(self):
        c = self._c(self.other)
        self.assertEqual(c.patch(f"/api/community/threads/{self.thread.id}/", {"title": "x"}, format="json").status_code, 403)
        self.assertEqual(c.delete(f"/api/community/threads/{self.thread.id}/").status_code, 403)
        self.assertEqual(c.patch(f"/api/community/replies/{self.reply.id}/", {"body": "x"}, format="json").status_code, 403)
        self.assertEqual(c.delete(f"/api/community/replies/{self.reply.id}/").status_code, 403)

    def test_non_staff_cannot_pin_or_lock_own_thread(self):
        c = self._c(self.author)
        c.patch(f"/api/community/threads/{self.thread.id}/", {"is_pinned": True, "is_locked": True}, format="json")
        self.thread.refresh_from_db()
        self.assertFalse(self.thread.is_pinned or self.thread.is_locked)

    def test_cannot_reply_in_locked_thread(self):
        Thread.objects.filter(pk=self.thread.pk).update(is_locked=True)
        r = self._c(self.other).post(f"/api/community/threads/{self.thread.id}/replies/", {"body": "hi"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_cannot_bypass_lock_by_parenting_onto_a_locked_threads_reply(self):
        Thread.objects.filter(pk=self.thread.pk).update(is_locked=True)
        open_thread = Thread.objects.create(author=self.author, title="o", body="b", technology=self.tech)
        r = self._c(self.other).post(
            f"/api/community/threads/{open_thread.id}/replies/",
            {"body": "sneaky", "parent": str(self.reply.id)},
            format="json",
        )
        self.assertEqual(r.status_code, 400, r.content)
        self.assertFalse(Reply.objects.filter(body="sneaky").exists())

    def test_edits_are_sanitised_like_creates(self):
        c = self._c(self.author)
        c.patch(f"/api/community/threads/{self.thread.id}/", {"title": "<script>x</script>ok", "body": "<img src=x onerror=1>hi"}, format="json")
        c.patch(f"/api/community/replies/{self.reply.id}/", {"body": "<b onclick=1>y</b>"}, format="json")
        self.thread.refresh_from_db()
        self.reply.refresh_from_db()
        for v in (self.thread.title, self.thread.body, self.reply.body):
            self.assertNotIn("<", v)

    def test_cannot_attach_files_to_someone_elses_thread_or_reply(self):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        buf = io.BytesIO()
        Image.new("RGB", (300, 200), "red").save(buf, "PNG")
        f = SimpleUploadedFile("a.png", buf.getvalue(), content_type="image/png")
        r = self._c(self.other).post(f"/api/community/threads/{self.thread.id}/attachments/", {"file": f}, format="multipart")
        self.assertEqual(r.status_code, 403, r.content)


class PaidFeaturesEnforcedServerSideTests(TestCase):
    def setUp(self):
        self.tech = Technology.objects.create(name="Paid", slug="paid-tech")
        self.scenario = Scenario.objects.create(
            title="Paid lab", slug="paid-lab", technology=self.tech, difficulty="easy", is_free=False
        )
        self.free = User.objects.create_user("f@example.com", "f@example.com", PW)
        self.c = APIClient()
        self.c.force_authenticate(self.free)

    def test_lab_start_requires_subscription(self):
        r = self.c.post(f"/api/labs/{self.scenario.id}/start/", {}, format="json")
        self.assertEqual(r.status_code, 403, r.content)

    def test_itsm_ticket_requires_technology_subscription(self):
        r = self.c.get(f"/api/itsm/scenario/{self.scenario.id}/")
        self.assertEqual(r.status_code, 403)


class ProjectEndpointsTests(TestCase):
    def setUp(self):
        from apps.question_bank.models import Project, ProjectTask

        self.paid_tech = Technology.objects.create(name="PaidP", slug="paid-p", is_free=False)
        self.free_tech = Technology.objects.create(name="FreeP", slug="free-p", is_free=True)
        self.paid_project = Project.objects.create(technology=self.paid_tech, title="P", description="d")
        self.paid_task = ProjectTask.objects.create(
            project=self.paid_project, title="t", jira_key="P-1", description="secret brief", hint="secret hint"
        )
        self.free_project = Project.objects.create(technology=self.free_tech, title="F", description="d")
        self.free_task = ProjectTask.objects.create(
            project=self.free_project, title="t", jira_key="F-1", description="d"
        )
        self.user = User.objects.create_user("p@example.com", "p@example.com", PW)
        self.c = APIClient()
        self.c.force_authenticate(self.user)

    def test_task_update_and_bot_require_technology_subscription(self):
        base = f"/api/projects/{self.paid_project.id}/tasks/{self.paid_task.id}"
        self.assertEqual(self.c.post(f"{base}/update/", {"status": "done"}, format="json").status_code, 403)
        bot = self.c.post(f"{base}/bot/", {"message": "help"}, format="json")
        self.assertEqual(bot.status_code, 403)
        self.assertNotIn("secret", bot.content.decode())

    def test_html_disguised_as_image_is_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        evil = SimpleUploadedFile("x.html", b"<script>alert(1)</script>", content_type="image/png")
        r = self.c.post(
            f"/api/projects/{self.free_project.id}/tasks/{self.free_task.id}/update/",
            {"status": "in_progress", "screenshot": evil},
            format="multipart",
        )
        self.assertEqual(r.status_code, 400, r.content)

    def test_real_image_with_html_extension_is_renamed(self):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from common.media_utils import validate_image_upload

        buf = io.BytesIO()
        Image.new("RGB", (20, 20), "red").save(buf, "PNG")
        up = SimpleUploadedFile("shot.html", buf.getvalue(), content_type="image/png")
        validate_image_upload(up, "project_screenshot")
        self.assertTrue(up.name.endswith(".png"), up.name)
