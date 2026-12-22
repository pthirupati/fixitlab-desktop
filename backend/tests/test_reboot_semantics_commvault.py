"""Restart semantics of the Commvault model: boot epoch and uptime restart, in-flight jobs restart, volatile state resets,
persistent configuration survives. The cross-engine umbrella calls `check_restart_contract` of each engine module."""
import uuid

from django.test import SimpleTestCase

from apps.vmware_sim import commvault_engine as cv


def _lab(slug="cv-op-window-blackout"):
    sid = str(uuid.uuid4())
    cv.get_state(sid, slug)
    cv.apply_action(sid, "login", {})
    return sid


def check_restart_contract():
    """Returns a list of (name, ok) the umbrella test asserts."""
    sid = _lab("cv-commvault-restart-probe")
    st = cv.get_state(sid)["state"]
    out = []
    ma0 = st["cvx"]["ma"]["MA-01"]
    cv.apply_action(sid, "run_backup", {"client": "web01"})
    res = cv.apply_action(sid, "ma_services", {"name": "MA-01", "op": "restart"})
    st = cv.get_state(sid)["state"]
    out.append(("ma boot epoch increments", st["cvx"]["ma"]["MA-01"]["boot_epoch"] == ma0["boot_epoch"] + 1 and res["ok"]))
    out.append(("ma uptime restarts near zero", st["cvx"]["ma"]["MA-01"]["uptime_h"] < 1))
    out.append(("running job went pending", any(j.get("restarts") for j in st["jobs"])))
    cs0 = st["cvx"]["commserve"]["boot_epoch"]
    cv.apply_action(sid, "commserve_restart", {})
    st = cv.get_state(sid)["state"]
    out.append(("commserve epoch increments", st["cvx"]["commserve"]["boot_epoch"] == cs0 + 1))
    out.append(("web session closed (volatile)", st["session"]["logged_in"] is False))
    out.append(("config persists", len(st["schedules"]) >= 2 and st["cvx"]["op_windows"]))
    cv.drop_session(sid)
    return out


class CommvaultRestartSemanticsTests(SimpleTestCase):
    def test_contract(self):
        for name, ok in check_restart_contract():
            with self.subTest(name):
                self.assertTrue(ok, name)

    def test_running_jobs_restart_and_still_complete(self):
        sid = _lab()
        cv.apply_action(sid, "op_window_update", {"id": "ow2", "start": 8, "end": 18})
        cv.apply_action(sid, "run_backup", {"client": "db01"})
        cv.apply_action(sid, "commserve_restart", {})
        entry = cv._load(sid)
        job = entry["state"]["jobs"][0]
        self.assertEqual((job["status"], job["restarts"]), ("pending", 1))
        job["started_ts"] -= 60
        cv._save(sid, entry)
        cv.get_state(sid)
        cv.apply_action(sid, "login", {})
        self.assertEqual(cv._load(sid)["state"]["jobs"][0]["status"], "completed")

    def test_actions_after_restart_need_a_new_login(self):
        sid = _lab()
        cv.apply_action(sid, "commserve_restart", {})
        res = cv.apply_action(sid, "run_backup", {"client": "db01"})
        self.assertFalse(res["ok"])
        self.assertIn("Sign in", res["error"])

    def test_dead_hardware_does_not_get_a_new_boot_epoch(self):
        sid = _lab("cv-mediaagent-failover")
        before = cv._load(sid)["state"]["cvx"]["ma"]["MA-01"]["boot_epoch"]
        res = cv.apply_action(sid, "ma_services", {"name": "MA-01", "op": "restart"})
        self.assertFalse(res["ok"])
        self.assertEqual(cv._load(sid)["state"]["cvx"]["ma"]["MA-01"]["boot_epoch"], before)
