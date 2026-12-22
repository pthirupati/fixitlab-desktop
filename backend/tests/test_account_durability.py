"""Integration tests for durable account data (docs/account-sync-architecture.md).

Real views + real database via APIClient; nothing in the account_data layer is
mocked. Two independent APIClient instances stand in for two browsers.
"""
import json
import uuid
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from apps.account_data.models import LabCompletionEvent, UserNote
from apps.accounts.models import EmailVerificationOTP
from apps.labs.models import LabSession
from apps.progress.services import record_attempt
from apps.question_bank.models import Bookmark, Scenario, Technology

User = get_user_model()
PW = "Str0ng-Pass-9x!"
HDR = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


def browser(access=None):
    c = APIClient()
    if access:
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return c


def login(email, password=PW):
    r = browser().post("/api/auth/login/", {"email": email, "password": password}, format="json")
    assert r.status_code == 200, r.content
    return r.data


@override_settings(JWT_SESSION_ENFORCEMENT=False)
class Base(APITestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = User.objects.create_user(username="alice@example.com", email="alice@example.com", password=PW)
        self.other = User.objects.create_user(username="bob@example.com", email="bob@example.com", password=PW)
        self.tech = Technology.objects.create(name="Linux", slug="linux")
        self.sc1 = Scenario.objects.create(title="s1", slug="s1", technology=self.tech, is_active=True)
        self.sc2 = Scenario.objects.create(title="s2", slug="s2", technology=self.tech, is_active=True)

    def complete(self, user, scenario, score=120):
        s = LabSession.objects.create(user=user, scenario=scenario, status="RUNNING")
        s.mark_completed(score=score)  # the server's own completion state change
        record_attempt(user, scenario, score, completed=True, time_seconds=60)
        return s


class AuthLifecycleTests(Base):
    def test_register_verify_login_logout_recover(self):
        email = "new@example.com"
        _otp, code, token = EmailVerificationOTP.generate(email, minutes=5)
        c = browser()
        r = c.post("/api/auth/verify-otp/", {"session_token": token, "code": code}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        r = c.post("/api/auth/register/", {
            "session_token": token, "email": email, "password": PW, "accepted_legal": True,
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        tokens = login(email)
        # logout
        out = browser(tokens["access"]).post(
            "/api/auth/logout/", {"refresh": tokens["refresh"]}, format="json", **HDR)
        self.assertEqual(out.status_code, 200)
        # the revoked refresh token cannot mint access any more
        r = browser().post("/api/auth/refresh/", {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(r.status_code, 401)
        # recovery: forgot + reset via the real token
        from apps.accounts.models import PasswordResetToken
        u = User.objects.get(email=email)
        _obj, raw = PasswordResetToken.generate_token(u, hours=1)
        r = browser().post("/api/auth/reset-password/", {"token": raw, "new_password": "An0ther-Pass-7y!"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        again = login(email, "An0ther-Pass-7y!")
        self.assertTrue(again["access"])
        # password reset is in the security log
        log = browser(again["access"]).get("/api/account/security-log/").data["events"]
        self.assertIn("password_changed", [e["action"] for e in log])

    def test_completions_survive_logout_and_login(self):
        self.complete(self.user, self.sc1)
        t1 = login("alice@example.com")
        before = browser(t1["access"]).get("/api/account/completions/").data["events"]
        browser(t1["access"]).post("/api/auth/logout/", {"refresh": t1["refresh"]}, format="json", **HDR)
        t2 = login("alice@example.com")
        after = browser(t2["access"]).get("/api/account/completions/").data["events"]
        self.assertEqual(len(before), 1)
        self.assertEqual(before, after)


class CompletionTests(Base):
    def test_signal_records_one_event_per_session_and_is_append_only(self):
        s = self.complete(self.user, self.sc1)
        s.save()  # repeated saves must not duplicate
        s.save()
        self.assertEqual(LabCompletionEvent.objects.filter(user=self.user).count(), 1)
        ev = LabCompletionEvent.objects.get()
        with self.assertRaises(ValueError):
            ev.score = 1
            ev.save()
        with self.assertRaises(ValueError):
            ev.delete()

    def test_failed_or_running_session_records_nothing(self):
        LabSession.objects.create(user=self.user, scenario=self.sc1, status="RUNNING")
        f = LabSession.objects.create(user=self.user, scenario=self.sc1, status="RUNNING")
        f.mark_failed()
        self.assertEqual(LabCompletionEvent.objects.count(), 0)

    def test_reconcile_repairs_a_missed_event(self):
        s = self.complete(self.user, self.sc1)
        LabCompletionEvent.objects.filter(session_id=s.id)._raw_delete(LabCompletionEvent.objects.db)
        r = browser(login("alice@example.com")["access"]).get("/api/account/completions/")
        self.assertEqual([e["session_id"] for e in r.data["events"]], [str(s.id)])

    def test_clients_cannot_write_completions(self):
        c = browser(login("alice@example.com")["access"])
        for method in ("post", "put", "delete", "patch"):
            r = getattr(c, method)("/api/account/completions/", {"scenario_slug": "s1"}, format="json", **HDR)
            self.assertEqual(r.status_code, 405, method)
        self.assertEqual(LabCompletionEvent.objects.count(), 0)

    def test_concurrent_devices_keep_both_completions(self):
        a = browser(login("alice@example.com")["access"])
        b = browser(login("alice@example.com")["access"])
        self.complete(self.user, self.sc1)   # "device A" solves s1
        self.complete(self.user, self.sc2)   # "device B" solves s2
        ea = a.get("/api/account/completions/").data["events"]
        eb = b.get("/api/account/completions/").data["events"]
        self.assertEqual({e["scenario_slug"] for e in ea}, {"s1", "s2"})
        self.assertEqual(ea, eb)
        self.assertEqual(a.get("/api/account/summary/").data["completed_scenarios"], 2)

    def test_paging_with_after_cursor_reproduces_full_history(self):
        for i in range(5):
            sc = Scenario.objects.create(title=f"x{i}", slug=f"x{i}", technology=self.tech, is_active=True)
            self.complete(self.user, sc)
        c = browser(login("alice@example.com")["access"])
        full = c.get("/api/account/completions/?limit=500").data["events"]
        got, after = [], 0
        while True:
            d = c.get(f"/api/account/completions/?after={after}&limit=2").data
            got += d["events"]
            if not d["next_after"]:
                break
            after = d["next_after"]
        self.assertEqual(got, full)
        self.assertEqual(len(full), 5)

    def test_lab_restart_only_touches_execution_state(self):
        self.complete(self.user, self.sc1)
        running = LabSession.objects.create(user=self.user, scenario=self.sc1, status="RUNNING")
        c = browser(login("alice@example.com")["access"])
        with mock.patch("apps.public_api.views.DockerProvisioner") as dp:
            dp.return_value.terminate.return_value = None
            dp.return_value.provision.return_value = None
            r = c.post(f"/api/labs/{running.id}/restart/", {}, format="json", **HDR)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(LabCompletionEvent.objects.filter(user=self.user).count(), 1)
        summ = c.get("/api/account/summary/").data
        self.assertEqual(summ["completed_scenarios"], 1)
        self.assertEqual(summ["best_scores"]["s1"], 120)

    def test_summary_best_score_is_monotonic(self):
        self.complete(self.user, self.sc1, score=150)
        self.complete(self.user, self.sc1, score=80)
        c = browser(login("alice@example.com")["access"])
        self.assertEqual(c.get("/api/account/summary/").data["best_scores"]["s1"], 150)


class SessionTests(Base):
    def test_list_and_revoke_one_session_keeps_others_and_data(self):
        self.complete(self.user, self.sc1)
        t1, t2 = login("alice@example.com"), login("alice@example.com")
        a, b = browser(t1["access"]), browser(t2["access"])
        sessions = a.get("/api/account/sessions/").data["sessions"]
        self.assertEqual(len([s for s in sessions if s["sid"]]), 2)
        self.assertEqual(sum(1 for s in sessions if s["current"]), 1)
        sid_b = [s["sid"] for s in b.get("/api/account/sessions/").data["sessions"] if s["current"]][0]
        r = a.delete(f"/api/account/sessions/{sid_b}/", **HDR)
        self.assertEqual(r.status_code, 204)
        # revoked session: access token refused immediately, refresh refused
        self.assertEqual(b.get("/api/account/summary/").status_code, 401)
        self.assertEqual(browser().post("/api/auth/refresh/", {"refresh": t2["refresh"]}, format="json").status_code, 401)
        # the other session and ALL data are intact
        self.assertEqual(a.get("/api/account/summary/").data["completions_total"], 1)
        self.assertEqual(LabCompletionEvent.objects.filter(user=self.user).count(), 1)
        ref = browser().post("/api/auth/refresh/", {"refresh": t1["refresh"]}, format="json")
        self.assertEqual(ref.status_code, 200)

    def test_sid_survives_refresh_rotation(self):
        t = login("alice@example.com")
        sid = [s["sid"] for s in browser(t["access"]).get("/api/account/sessions/").data["sessions"]][0]
        ref = browser().post("/api/auth/refresh/", {"refresh": t["refresh"]}, format="json")
        self.assertEqual(ref.status_code, 200)
        sess = browser(ref.data["access"]).get("/api/account/sessions/").data["sessions"]
        self.assertEqual([s["sid"] for s in sess if s["sid"]], [sid])  # same session, not a new one
        # revoking by sid also kills the rotated token
        self.assertEqual(browser(ref.data["access"]).delete(f"/api/account/sessions/{sid}/", **HDR).status_code, 204)
        self.assertEqual(browser().post("/api/auth/refresh/", {"refresh": ref.data["refresh"]}, format="json").status_code, 401)

    def test_revoke_others(self):
        t1, t2, t3 = (login("alice@example.com") for _ in range(3))
        r = browser(t1["access"]).post("/api/account/sessions/revoke-others/", {}, format="json", **HDR)
        self.assertEqual(r.data["revoked"], 2)
        self.assertEqual(browser(t2["access"]).get("/api/account/summary/").status_code, 401)
        self.assertEqual(browser(t3["access"]).get("/api/account/summary/").status_code, 401)
        self.assertEqual(browser(t1["access"]).get("/api/account/summary/").status_code, 200)

    def test_legacy_sessions_are_listed_and_revoked_by_revoke_others(self):
        from rest_framework_simplejwt.tokens import RefreshToken
        legacy = RefreshToken.for_user(self.user)          # issued without a sid claim
        t = login("alice@example.com")
        c = browser(t["access"])
        listed = c.get("/api/account/sessions/").data["sessions"]
        self.assertTrue(any(s.get("legacy") for s in listed))
        r = c.post("/api/account/sessions/revoke-others/", {}, format="json", **HDR)
        self.assertEqual(r.data["revoked"], 1)
        self.assertEqual(browser().post("/api/auth/refresh/", {"refresh": str(legacy)}, format="json").status_code, 401)
        self.assertEqual(c.get("/api/account/summary/").status_code, 200)

    def test_cannot_revoke_another_users_session(self):
        tb = login("bob@example.com")
        sid_b = browser(tb["access"]).get("/api/account/sessions/").data["sessions"][0]["sid"]
        ta = login("alice@example.com")
        r = browser(ta["access"]).delete(f"/api/account/sessions/{sid_b}/", **HDR)
        self.assertEqual(r.status_code, 404)
        self.assertEqual(browser(tb["access"]).get("/api/account/summary/").status_code, 200)
        self.assertEqual(browser().post("/api/auth/refresh/", {"refresh": tb["refresh"]}, format="json").status_code, 200)

    def test_unauthenticated_is_rejected_everywhere(self):
        c = browser()
        for url in ("sessions/", "notes/", "bookmarks/", "preferences/", "completions/",
                    "summary/", "entitlements/", "security-log/"):
            self.assertEqual(c.get(f"/api/account/{url}").status_code, 401, url)


class NoteTests(Base):
    def setUp(self):
        super().setUp()
        self.c = browser(login("alice@example.com")["access"])
        self.id = str(uuid.uuid4())

    def put(self, c, nid, body, if_match=None, **kw):
        extra = dict(HDR)
        if if_match is not None:
            extra["HTTP_IF_MATCH"] = f'"{if_match}"'
        return c.put(f"/api/account/notes/{nid}/", body, format="json", **extra, **kw)

    def test_create_update_etag_and_second_browser_sees_it(self):
        r = self.put(self.c, self.id, {"title": "t", "body": "v1"})
        self.assertEqual((r.status_code, r["ETag"]), (201, '"1"'))
        r = self.put(self.c, self.id, {"title": "t", "body": "v2"}, if_match=1)
        self.assertEqual((r.status_code, r.data["version"]), (200, 2))
        other_browser = browser(login("alice@example.com")["access"])
        self.assertEqual(other_browser.get(f"/api/account/notes/{self.id}/").data["body"], "v2")

    def test_stale_update_rejected_409_and_never_overwrites(self):
        self.put(self.c, self.id, {"body": "v1"})
        self.put(self.c, self.id, {"body": "device-A"}, if_match=1)
        r = self.put(self.c, self.id, {"body": "device-B-stale"}, if_match=1)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.data["code"], "version_conflict")
        self.assertEqual(r.data["server"]["body"], "device-A")
        self.assertEqual(UserNote.objects.get(id=self.id).body, "device-A")

    def test_fork_on_conflict_keeps_both(self):
        self.put(self.c, self.id, {"title": "n", "body": "v1"})
        self.put(self.c, self.id, {"title": "n", "body": "A"}, if_match=1)
        r = self.put(self.c, self.id, {"title": "n", "body": "B"}, if_match=1, QUERY_STRING="on_conflict=fork")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["forked_from"], self.id)
        self.assertEqual(UserNote.objects.get(id=self.id).body, "A")
        self.assertEqual(r.data["note"]["body"], "B")
        self.assertIn("conflict copy", r.data["note"]["title"])

    def test_if_match_required_and_retry_is_idempotent(self):
        self.put(self.c, self.id, {"body": "v1"})
        self.assertEqual(self.put(self.c, self.id, {"body": "x"}).status_code, 428)
        a = self.put(self.c, self.id, {"body": "v2", "mutation_id": "m-1"}, if_match=1)
        b = self.put(self.c, self.id, {"body": "v2", "mutation_id": "m-1"}, if_match=1)  # lost-response retry
        self.assertEqual((a.status_code, b.status_code), (200, 200))
        self.assertEqual(UserNote.objects.get(id=self.id).version, 2)

    def test_duplicate_create_does_not_duplicate(self):
        self.put(self.c, self.id, {"body": "v1", "mutation_id": "m"})
        r = self.c.put(f"/api/account/notes/{self.id}/", {"body": "v1", "mutation_id": "m"},
                       format="json", HTTP_IF_NONE_MATCH="*", **HDR)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(UserNote.objects.filter(user=self.user).count(), 1)

    def test_delete_tombstone_and_stale_delete(self):
        self.put(self.c, self.id, {"body": "v1"})
        self.put(self.c, self.id, {"body": "v2"}, if_match=1)
        r = self.c.delete(f"/api/account/notes/{self.id}/", HTTP_IF_MATCH='"1"', **HDR)
        self.assertEqual(r.status_code, 409)
        r = self.c.delete(f"/api/account/notes/{self.id}/", HTTP_IF_MATCH='"2"', **HDR)
        self.assertEqual(r.status_code, 204)
        self.assertEqual(self.c.delete(f"/api/account/notes/{self.id}/", **HDR).status_code, 204)  # idempotent
        self.assertEqual(self.c.get("/api/account/notes/").data["notes"], [])
        self.assertEqual(len(self.c.get("/api/account/notes/?include_deleted=1").data["notes"]), 1)

    def test_size_limits(self):
        r = self.put(self.c, self.id, {"body": "x" * 70000})
        self.assertEqual((r.status_code, r.data["code"]), (413, "payload_too_large"))
        self.assertEqual(self.put(self.c, self.id, {"title": "t" * 201}).status_code, 400)
        self.assertEqual(self.put(self.c, self.id, {"body": 5}).status_code, 400)

    def test_idor_notes(self):
        self.put(self.c, self.id, {"body": "private"})
        bob = browser(login("bob@example.com")["access"])
        self.assertEqual(bob.get(f"/api/account/notes/{self.id}/").status_code, 404)
        self.assertEqual(self.put(bob, self.id, {"body": "hijack"}, if_match=1).status_code, 404)
        self.assertEqual(self.put(bob, self.id, {"body": "hijack"}).status_code, 404)  # no create over someone's id
        self.assertEqual(bob.delete(f"/api/account/notes/{self.id}/", HTTP_IF_MATCH='"1"', **HDR).status_code, 404)
        self.assertEqual(bob.get("/api/account/notes/").data["notes"], [])
        self.assertEqual(UserNote.objects.get(id=self.id).body, "private")

    def test_bad_ids_and_headers(self):
        self.assertEqual(self.c.get("/api/account/notes/not-a-uuid/").status_code, 404)
        r = self.c.put(f"/api/account/notes/{self.id}/", {"body": "x"}, format="json", HTTP_IF_MATCH="abc", **HDR)
        self.assertEqual(r.status_code, 400)


class BookmarkPrefTests(Base):
    def setUp(self):
        super().setUp()
        self.c = browser(login("alice@example.com")["access"])

    def test_put_delete_idempotent_and_visible_in_second_browser(self):
        for _ in range(2):
            self.assertTrue(self.c.put("/api/account/bookmarks/s1/", {}, format="json", **HDR).data["bookmarked"])
        self.assertEqual(Bookmark.objects.filter(user=self.user).count(), 1)
        other = browser(login("alice@example.com")["access"])
        self.assertEqual([b["scenario_slug"] for b in other.get("/api/account/bookmarks/").data["bookmarks"]], ["s1"])
        for _ in range(2):
            self.assertFalse(self.c.delete("/api/account/bookmarks/s1/", **HDR).data["bookmarked"])
        self.assertEqual(Bookmark.objects.count(), 0)

    def test_stale_add_loses_to_newer_tombstone_and_fresh_add_wins(self):
        self.c.put("/api/account/bookmarks/s1/", {}, format="json", **HDR)
        old = (timezone.now() - timedelta(minutes=5)).isoformat()
        self.c.delete("/api/account/bookmarks/s1/", **HDR)
        r = self.c.put("/api/account/bookmarks/s1/", {"client_ts": old}, format="json", **HDR)
        self.assertEqual(r.data, {"bookmarked": False, "stale": True})
        self.assertEqual(Bookmark.objects.count(), 0)
        r = self.c.put("/api/account/bookmarks/s1/", {}, format="json", **HDR)
        self.assertTrue(r.data["bookmarked"])
        self.assertEqual(self.c.get("/api/account/bookmarks/").data["tombstones"], [])

    def test_union_of_adds_from_two_browsers(self):
        b = browser(login("alice@example.com")["access"])
        self.c.put("/api/account/bookmarks/s1/", {}, format="json", **HDR)
        b.put("/api/account/bookmarks/s2/", {}, format="json", **HDR)
        got = {x["scenario_slug"] for x in self.c.get("/api/account/bookmarks/").data["bookmarks"]}
        self.assertEqual(got, {"s1", "s2"})

    def test_legacy_toggle_keeps_working_and_writes_tombstone(self):
        r = self.c.post("/api/bookmarks/", {"scenario_id": self.sc1.id}, format="json", **HDR)
        self.assertEqual((r.status_code, r.data["bookmarked"]), (201, True))
        r = self.c.post("/api/bookmarks/", {"scenario_id": self.sc1.id}, format="json", **HDR)
        self.assertFalse(r.data["bookmarked"])
        self.assertEqual(len(self.c.get("/api/account/bookmarks/").data["tombstones"]), 1)

    def test_bookmarks_are_per_user(self):
        self.c.put("/api/account/bookmarks/s1/", {}, format="json", **HDR)
        bob = browser(login("bob@example.com")["access"])
        self.assertEqual(bob.get("/api/account/bookmarks/").data["bookmarks"], [])
        bob.delete("/api/account/bookmarks/s1/", **HDR)  # bob's remove must not touch alice
        self.assertEqual(Bookmark.objects.filter(user=self.user).count(), 1)
        self.assertEqual(self.c.put("/api/account/bookmarks/nope/", {}, format="json", **HDR).status_code, 404)

    def test_preferences_per_key_lww_with_versions(self):
        r = self.c.put("/api/account/preferences/", {"preferences": {"theme": {"value": "dark"}}}, format="json", **HDR)
        self.assertEqual(r.data["applied"], {"theme": 1})
        r = self.c.put("/api/account/preferences/", {"preferences": {
            "theme": {"value": "light", "base_version": 0}, "lang": {"value": "en"}}}, format="json", **HDR)
        self.assertEqual(r.data["superseded"], ["theme"])
        prefs = self.c.get("/api/account/preferences/").data["preferences"]
        self.assertEqual((prefs["theme"]["value"], prefs["theme"]["version"], prefs["lang"]["value"]), ("light", 2, "en"))
        bob = browser(login("bob@example.com")["access"])
        self.assertEqual(bob.get("/api/account/preferences/").data["preferences"], {})
        self.assertEqual(bob.delete("/api/account/preferences/theme/", **HDR).status_code, 204)
        self.assertIn("theme", self.c.get("/api/account/preferences/").data["preferences"])

    def test_preference_validation(self):
        for body in ({"preferences": {"Bad Key": {"value": 1}}}, {"preferences": {}}, {"preferences": {"k": 5}}):
            self.assertEqual(self.c.put("/api/account/preferences/", body, format="json", **HDR).status_code, 400)
        big = {"preferences": {"k": {"value": "x" * 5000}}}
        self.assertEqual(self.c.put("/api/account/preferences/", big, format="json", **HDR).status_code, 413)


class EntitlementTests(Base):
    def test_entitlements_identical_across_two_browsers_and_per_user(self):
        from apps.billing.models import TechnologySubscription
        TechnologySubscription.objects.create(
            user=self.user, technology=self.tech, is_active=True, payment_verified=True,
            expires_at=timezone.now() + timedelta(days=100))
        a = browser(login("alice@example.com")["access"])
        b = browser(login("alice@example.com")["access"])
        ra, rb = a.get("/api/account/entitlements/"), b.get("/api/account/entitlements/")
        self.assertEqual(ra.data["technologies"], rb.data["technologies"])
        self.assertEqual(ra.data["technologies"][0]["technology_slug"], "linux")
        self.assertEqual(ra["Cache-Control"], "no-store")
        bob = browser(login("bob@example.com")["access"])
        self.assertEqual(bob.get("/api/account/entitlements/").data["technologies"], [])

    def test_expired_subscription_not_listed(self):
        from apps.billing.models import TechnologySubscription
        TechnologySubscription.objects.create(
            user=self.user, technology=self.tech, is_active=True, payment_verified=True,
            expires_at=timezone.now() - timedelta(days=100))
        a = browser(login("alice@example.com")["access"])
        self.assertEqual(a.get("/api/account/entitlements/").data["technologies"], [])


class ExportAndDeletionTests(Base):
    def test_export_includes_durable_data_only_for_self(self):
        self.complete(self.user, self.sc1)
        self.complete(self.other, self.sc2)
        c = browser(login("alice@example.com")["access"])
        c.put("/api/account/bookmarks/s1/", {}, format="json", **HDR)
        nid = str(uuid.uuid4())
        c.put(f"/api/account/notes/{nid}/", {"title": "mine", "body": "secret-alice"}, format="json", **HDR)
        data = c.get("/api/auth/account/export/").data
        self.assertEqual(data["export_version"], 2)
        ad = data["account_data"]
        self.assertEqual([x["scenario_slug"] for x in ad["completions"]], ["s1"])
        self.assertEqual([n["body"] for n in ad["notes"]], ["secret-alice"])
        self.assertNotIn("s2", json.dumps(ad))
        log = c.get("/api/account/security-log/").data["events"]
        self.assertIn("account_export", [e["action"] for e in log])

    def test_delete_without_payments_hard_deletes_and_logs_in_audit(self):
        from apps.audit.models import AuditLog
        self.complete(self.user, self.sc1)
        t = login("alice@example.com")
        r = browser(t["access"]).post("/api/auth/account/delete/", {
            "confirm": "DELETE MY ACCOUNT", "password": PW, "refresh": t["refresh"]}, format="json", **HDR)
        self.assertEqual((r.status_code, r.data["outcome"]), (200, "deleted"))
        self.assertFalse(User.objects.filter(email="alice@example.com").exists())
        self.assertEqual(LabCompletionEvent.objects.count(), 0)
        row = AuditLog.objects.get(action="account_delete")
        self.assertNotIn("alice@example.com", json.dumps(row.metadata))

    def test_delete_with_payment_history_anonymises_and_keeps_ledger(self):
        from apps.billing.models import PaymentTransaction
        self.complete(self.user, self.sc1)
        tx = PaymentTransaction.objects.create(
            user=self.user, amount=499, payment_method="razorpay", status="success",
            idempotency_key="k-del", gateway_payment_id="pay_del")
        t = login("alice@example.com")
        c = browser(t["access"])
        c.put(f"/api/account/notes/{uuid.uuid4()}/", {"body": "x"}, format="json", **HDR)
        r = c.post("/api/auth/account/delete/", {"confirm": "DELETE MY ACCOUNT", "password": PW}, format="json", **HDR)
        self.assertEqual((r.status_code, r.data["outcome"]), (200, "anonymised"), r.content)
        u = User.objects.get(pk=self.user.pk)
        self.assertFalse(u.is_active)
        self.assertFalse(u.has_usable_password())
        self.assertNotIn("alice", u.email + u.username)
        self.assertTrue(PaymentTransaction.objects.filter(pk=tx.pk).exists())
        self.assertEqual(UserNote.objects.filter(user=u).count(), 0)
        self.assertEqual(LabCompletionEvent.objects.filter(user=u).count(), 0)
        # cannot sign in or refresh any more
        self.assertEqual(browser().post("/api/auth/login/", {"email": "alice@example.com", "password": PW}, format="json").status_code, 401)
        self.assertEqual(browser().post("/api/auth/refresh/", {"refresh": t["refresh"]}, format="json").status_code, 401)

    def test_delete_requires_confirmation_and_password(self):
        c = browser(login("alice@example.com")["access"])
        self.assertEqual(c.post("/api/auth/account/delete/", {"confirm": "no", "password": PW}, format="json", **HDR).status_code, 400)
        self.assertEqual(c.post("/api/auth/account/delete/", {"confirm": "DELETE MY ACCOUNT", "password": "wrong"}, format="json", **HDR).status_code, 400)
        self.assertTrue(User.objects.filter(email="alice@example.com").exists())
