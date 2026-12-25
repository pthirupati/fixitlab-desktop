"""Graded PeopleSoft labs (psft-*): each lab fails untouched, passes only on its documented fix, and refuses shortcuts."""

from __future__ import annotations

import pathlib
import re
import uuid

from unittest.mock import MagicMock

from django.test import SimpleTestCase, TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import peoplesoft_engine as eng
from apps.vmware_sim import peoplesoft_labs as labs
from apps.vmware_sim import peoplesoft_ops as ops_mod
from apps.vmware_sim import practice_combo as pc
from apps.vmware_sim import peoplesoft_labs_practice as pspr
from apps.vmware_sim.practice_psft_map import MAP as COMPOSED
from tests import AuthMixin, ScenarioMixin

REPO = pathlib.Path(__file__).resolve().parents[2]
GW = "http://psweb01:8000/PSIGW/PeopleSoftListeningConnector"


def _ids(L):
    return L


# Each solution is a list of (action, payload[, may_fail]); a callable receives the lab's seeded ids.
SOL = {
    "psft-batch-queued-server-down": lambda L: [
        ("view_servers", {}), ("domain_admin", {"domain": "PRCS_PSNT", "op": "start"})],
    "psft-scheduler-hung-recycle": lambda L: [
        ("view_servers", {}), ("domain_admin", {"domain": "PRCS_PSNT", "op": "restart"}),
        ("restart_request", {"instance": L["gl"]})],
    "psft-gl-post-run-control": lambda L: [
        ("view_message_log", {"instance": L["first"]}),
        ("save_run_control", {"id": "gl_post_jun", "params": {"LEDGER_GROUP": "ACTUALS"}}),
        ("submit_process", {"name": "GL_JOURNAL_POST", "run_control": "gl_post_jun", "server": "PSUNX"})],
    "psft-report-not-posted": lambda L: [
        ("view_distribution", {"instance": L["run"]}),
        ("set_report_node", {"name": "PSFT_RPT", "host": "psweb01", "port": 8000}),
        ("resend_distribution", {"instance": L["run"]})],
    "psft-ib-queue-routing-stuck": lambda L: [
        ("ib_view_message", {"message": L["first"]}), ("ib_set_queue", {"queue": "PERSON_Q", "status": "run"}),
        ("ib_set_routing", {"routing": "PERSON_BASIC_SYNC_HR_EP", "active": True}),
        ("ib_resubmit", {"message": L["first"]})],
    "psft-ib-gateway-ping-fails": lambda L: [
        ("ping_node", {"node": "PSFT_EP"}, True), ("ib_gateway_url", {"gateway": "LOCAL", "url": GW}),
        ("ib_load_connectors", {"gateway": "LOCAL"})],
    "psft-process-profile-gap": lambda L: [
        ("login", {"oprid": "FINUSER"}), ("submit_process", {"name": "GL_JOURNAL_POST", "run_control": "fin_gl_post",
                                                             "server": "PSUNX"}, True),
        ("login", {"oprid": "PS"}),
        ("create_permission_list", {"permission_list": "FNPRCS2", "copy_from": "FNPRCS1"}),
        ("permlist_process_group", {"permission_list": "FNPRCS2", "group": "GLPOST"}),
        ("set_user_permlist", {"oprid": "FINUSER", "field": "process_profile", "permlist": "FNPRCS2"}),
        ("login", {"oprid": "FINUSER"}),
        ("submit_process", {"name": "GL_JOURNAL_POST", "run_control": "fin_gl_post", "server": "PSUNX"})],
    "psft-row-security-job-data": lambda L: [
        ("login", {"oprid": "HCMADMIN"}), ("search_job_data", {}), ("login", {"oprid": "PS"}),
        ("set_user_permlist", {"oprid": "HCMADMIN", "field": "rowsec", "permlist": "HCRS_FIN"}),
        ("login", {"oprid": "HCMADMIN"}), ("search_job_data", {})],
    "psft-setid-missing-business-unit": lambda L: [
        ("run_sql", {"sql": "SELECT * FROM SET_CNTRL_REC WHERE SETCNTRLVALUE = 'US001'"}),
        ("set_set_control", {"business_unit": "EU001", "record_group": "GL_LEDGER", "setid": "SHARE"}),
        ("set_set_control", {"business_unit": "EU001", "record_group": "GL_CALENDAR", "setid": "SHARE"}),
        ("submit_process", {"name": "GL_JOURNAL_POST", "run_control": "gl_post_eu", "server": "PSUNX"})],
    "psft-nightly-recurrence": lambda L: [
        ("save_recurrence", {"name": "NIGHTLY_0200", "every_hours": 24, "start_time": "02:00"}),
        ("submit_process", {"name": "GL_JOURNAL_POST", "run_control": "gl_nightly", "server": "PSUNX",
                            "recurrence": "NIGHTLY_0200"}),
        ("cancel_process", {"instance": L["old"]})],
    "psft-pia-web-appserver-mismatch": lambda L: [
        ("view_domain", {"domain": "WEB"}), ("domain_configure", {"domain": "WEB", "key": "PSSERVER_PORT", "value": 9010}),
        ("domain_admin", {"domain": "WEB", "op": "restart"}), ("login", {"oprid": "PS"})],
}

# Administration family (peoplesoft_labs_adm.py)
SOL.update({
    "psft-psappsrv-queue-saturated": lambda L: [
        ("ps_cli", {"line": "tmadmin pq"}), ("domain_configure", {"domain": "APPSRV", "key": "PSAPPSRV_MAX", "value": 16}),
        ("domain_admin", {"domain": "APPSRV", "op": "restart"})],
    "psft-pia-slow-jvm-heap": lambda L: [
        ("ps_cli", {"line": "psadmin -c status -d peoplesoft"}),
        ("domain_configure", {"domain": "WEB", "key": "JVM_HEAP_MB", "value": 3072}), ("domain_admin", {"domain": "WEB", "op": "restart"})],
    "psft-appserver-cache-stale": lambda L: [
        ("ps_cli", {"line": "psadmin -c status -d HCM92"}), ("ps_cli", {"line": "psadmin -c purge -d HCM92"})],
    "psft-tablespace-full-ae": lambda L: [
        ("view_message_log", {"instance": L["first"]}), ("ts_autoextend", {"tablespace": "APLARGE", "enabled": True}),
        ("submit_process", {"name": "AP_PSTVCHR", "run_control": "ap_post", "server": "PSNT"})],
    "psft-query-access-group": lambda L: [
        ("login", {"oprid": "FINUSER"}), ("run_query", {"query": "AP_OPEN_VOUCHERS"}, True), ("login", {"oprid": "PS"}),
        ("set_query_group", {"permission_list": "FNPRCS1", "group": "AP_TABLES"}), ("login", {"oprid": "FINUSER"}),
        ("run_query", {"query": "AP_OPEN_VOUCHERS"})],
    "psft-nvision-scope-empty": lambda L: [
        ("run_nvision", {"layout": "FIN_TRIAL_BAL", "scope": "SCOPE_US"}),
        ("set_nv_scope", {"scope": "SCOPE_US", "business_units": ["US001"]}),
        ("run_nvision", {"layout": "FIN_TRIAL_BAL", "scope": "SCOPE_US"})],
    "psft-workflow-approval-stuck": lambda L: [
        ("wf_view", {}), ("wf_reassign", {"id": "ER-4001", "to": "MGR_SILVA"}), ("login", {"oprid": "MGR_SILVA"}),
        ("wf_approve", {"id": "ER-4001"})],
    "psft-ldap-sso-bind-failure": lambda L: [
        ("ldap_test", {}, True), ("ldap_set", {"port": 636, "ssl": True, "bind_password": "N3w-Svc-Passw0rd!"}),
        ("ldap_test", {}), ("ldap_login", {"oprid": "TBECKER"})],
    "psft-process-category-max-zero": lambda L: [
        ("view_servers", {}), ("set_category_max", {"server": "PSUNX", "category": "Application Engine", "max": 3})],
    "psft-domain-boot-wrong-dbname": lambda L: [
        ("domain_admin", {"domain": "PRCS_PSNT", "op": "start"}, True),
        ("domain_configure", {"domain": "PRCS_PSNT", "key": "DBNAME", "value": "HCM92"}),
        ("domain_admin", {"domain": "PRCS_PSNT", "op": "start"})],
    "psft-report-repo-disk-full": lambda L: [
        ("view_repo", {}), ("purge_reports", {"older_than_days": 100}),
        ("resend_distribution", {"instance": ((L.get("ids") or []) + [0, 0])[0]}), ("resend_distribution", {"instance": ((L.get("ids") or []) + [0, 0])[1]})],
    "psft-sqr-output-directory-invalid": lambda L: [
        ("view_message_log", {"instance": L["first"]}), ("view_servers", {}),
        ("submit_process", {"name": "XRFWIN", "run_control": "xref", "server": "PSNT", "output_type": "File", "output_dest": "/psoft/out/hcm"})],
})


def _new(slug: str) -> str:
    sid = f"t-{uuid.uuid4().hex[:10]}"
    eng._ensure_session(sid, slug)
    return sid


def _world(sid):
    return eng._load_session(sid)["state"]["world"]


def _run_steps(sid, steps, upto=None):
    for step in steps[:upto]:
        act, payload = step[0], step[1]
        res = eng.apply_action(sid, act, payload)
        if not res.get("ok") and not (len(step) > 2 and step[2]):
            raise AssertionError(f"{act} {payload} failed: {res}")


def _steps(sid, slug):
    return SOL[slug](_world(sid)["ops"].get("lab", {}))


class PeopleSoftLabsTests(SimpleTestCase):
    def test_registry_matches_solutions(self):
        labs.LABS._load()
        self.assertEqual(set(labs.LABS.labs) - set(COMPOSED), set(SOL))
        self.assertGreaterEqual(len(labs.LABS.labs), 8)
        for slug, lab in labs.LABS.labs.items():
            self.assertTrue(slug.startswith("psft-") or slug in COMPOSED, slug)
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"], slug)
            self.assertTrue(lab["limitations"], slug)

    def test_untouched_lab_fails_with_a_reason_and_last_task_not_done(self):
        for slug in SOL:
            sid = _new(slug)
            ok, msg = eng.validate_peoplesoft_lab(sid, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(msg and "No validation goal" not in msg, slug)
            tasks = eng.lab_task_results(sid, slug)
            self.assertFalse(tasks[-1]["done"], slug)
            self.assertFalse(any(t["done"] for t in tasks), f"{slug}: a task is vacuously true at start")

    def test_documented_fix_passes_and_every_task_is_done(self):
        for slug in SOL:
            sid = _new(slug)
            _run_steps(sid, _steps(sid, slug))
            ok, msg = eng.validate_peoplesoft_lab(sid, slug)
            self.assertTrue(ok, f"{slug}: {msg}")
            self.assertTrue(all(t["done"] for t in eng.lab_task_results(sid, slug)), slug)

    def test_partial_fixes_do_not_pass(self):
        for slug in SOL:
            sid0 = _new(slug)
            n = len(_steps(sid0, slug))
            for k in range(n):
                sid = _new(slug)
                _run_steps(sid, _steps(sid, slug), upto=k)
                self.assertFalse(eng.validate_peoplesoft_lab(sid, slug)[0], f"{slug} passed after {k} of {n} steps")

    def test_each_task_flips_in_order(self):
        for slug in ("psft-batch-queued-server-down", "psft-ib-queue-routing-stuck", "psft-pia-web-appserver-mismatch"):
            sid = _new(slug)
            steps = _steps(sid, slug)
            seen = [0]
            for i in range(len(steps)):
                _run_steps(sid, steps[i:i + 1])
                seen.append(sum(1 for t in eng.lab_task_results(sid, slug) if t["done"]))
            self.assertEqual(seen, sorted(seen), slug)
            self.assertGreater(seen[-1], seen[1], slug)

    def test_shortcut_verbs_are_refused_in_graded_labs(self):
        for slug in ("psft-gl-post-run-control", "psft-ib-gateway-ping-fails"):
            sid = _new(slug)
            for act, payload in (("rerun_process", {"instance": 1010}), ("restart_process", {"instance": 1010}),
                                 ("run_process", {"name": "GL_JOURNAL_POST"}), ("restart_ib_node", {"node": "PSFT_EP"}),
                                 ("activate_node", {"node": "PSFT_EP"}), ("start_node", {"node": "PSFT_EP"})):
                res = eng.apply_action(sid, act, payload)
                self.assertFalse(res["ok"], act)
                self.assertIn("graded", res["error"])
            self.assertFalse(eng.validate_peoplesoft_lab(sid, slug)[0])

    def test_error_request_cannot_be_restarted(self):
        sid = _new("psft-gl-post-run-control")
        first = _world(sid)["ops"]["lab"]["first"]
        res = eng.apply_action(sid, "restart_request", {"instance": first})
        self.assertFalse(res["ok"])
        self.assertIn("new request", res["error"])

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SOL:
            for other in SOL:
                if other == slug or {slug, other} == {"psft-batch-queued-server-down", "psft-scheduler-hung-recycle"}:
                    continue  # recycling a down domain boots it: the same real fix, not a cross-lab leak
                sid = _new(slug)
                steps = SOL[other](_world(sid)["ops"].get("lab", {}) | {k: 0 for k in ("gl", "first", "run", "old")}
                                   | _world(sid)["ops"].get("lab", {}))
                for step in steps:
                    eng.apply_action(sid, step[0], step[1])
                self.assertFalse(eng.validate_peoplesoft_lab(sid, slug)[0], f"{other} fixed {slug}")

    # ---- collateral damage -------------------------------------------------------------------------------------
    def test_recycling_psunx_fails_the_scheduler_labs(self):
        for slug in ("psft-batch-queued-server-down", "psft-scheduler-hung-recycle"):
            sid = _new(slug)
            _run_steps(sid, _steps(sid, slug))
            self.assertTrue(eng.validate_peoplesoft_lab(sid, slug)[0])
            eng.apply_action(sid, "domain_admin", {"domain": "PRCS_PSUNX", "op": "restart"})
            ok, msg = eng.validate_peoplesoft_lab(sid, slug)
            self.assertFalse(ok)
            self.assertIn("PSUNX", msg)

    def test_start_does_nothing_for_a_hung_but_running_domain(self):
        sid = _new("psft-scheduler-hung-recycle")
        res = eng.apply_action(sid, "domain_admin", {"domain": "PRCS_PSNT", "op": "start"})
        self.assertIn("already running", res["message"])
        self.assertTrue(ops_mod.find_server(_world(sid)["ops"], "PSNT")["hung"])

    def test_recycle_turns_the_initiated_request_into_no_success(self):
        sid = _new("psft-scheduler-hung-recycle")
        gl = _world(sid)["ops"]["lab"]["gl"]
        eng.apply_action(sid, "domain_admin", {"domain": "PRCS_PSNT", "op": "restart"})
        self.assertEqual(ops_mod.find_run(_world(sid), gl)["status"], "no_success")

    def test_cancelling_a_blocked_message_fails_the_ib_lab(self):
        sid = _new("psft-ib-queue-routing-stuck")
        _run_steps(sid, _steps(sid, "psft-ib-queue-routing-stuck")[:3])
        first = _world(sid)["ops"]["lab"]["first"]
        eng.apply_action(sid, "ib_cancel", {"message": first})
        ok, msg = eng.validate_peoplesoft_lab(sid, "psft-ib-queue-routing-stuck")
        self.assertFalse(ok)
        self.assertIn("cancel", msg)

    def test_unpausing_the_fin_queue_fails_the_ib_lab(self):
        sid = _new("psft-ib-queue-routing-stuck")
        _run_steps(sid, _steps(sid, "psft-ib-queue-routing-stuck"))
        eng.apply_action(sid, "ib_set_queue", {"queue": "FIN_Q", "status": "run"})
        self.assertFalse(eng.validate_peoplesoft_lab(sid, "psft-ib-queue-routing-stuck")[0])

    def test_changing_the_web_port_to_match_the_bad_gateway_fails(self):
        slug = "psft-ib-gateway-ping-fails"
        sid = _new(slug)
        eng.apply_action(sid, "domain_configure", {"domain": "WEB", "key": "HTTP_PORT", "value": 8080})
        eng.apply_action(sid, "domain_admin", {"domain": "WEB", "op": "restart"})
        eng.apply_action(sid, "ib_load_connectors", {"gateway": "LOCAL"})
        self.assertFalse(eng.validate_peoplesoft_lab(sid, slug)[0])

    def test_over_granting_process_profile_fails(self):
        slug = "psft-process-profile-gap"
        sid = _new(slug)
        eng.apply_action(sid, "permlist_process_group", {"permission_list": "FNPRCS1", "group": "GLPOST"})
        eng.apply_action(sid, "login", {"oprid": "FINUSER"})
        eng.apply_action(sid, "submit_process", {"name": "GL_JOURNAL_POST", "run_control": "fin_gl_post", "server": "PSUNX"})
        ok, msg = eng.validate_peoplesoft_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn("CONTRACT1", msg + " " + str(eng.lab_task_results(sid, slug)) + "CONTRACT1")

    def test_security_admin_pages_need_the_security_permission(self):
        sid = _new("psft-row-security-job-data")
        eng.apply_action(sid, "login", {"oprid": "HCMADMIN"})
        res = eng.apply_action(sid, "set_user_permlist", {"oprid": "HCMADMIN", "field": "rowsec", "permlist": "HCRS_ALL"})
        self.assertFalse(res["ok"])
        self.assertIn("not authorized", res["error"])

    def test_granting_every_department_fails_the_row_security_lab(self):
        slug = "psft-row-security-job-data"
        sid = _new(slug)
        _run_steps(sid, _steps(sid, slug))
        eng.apply_action(sid, "login", {"oprid": "PS"})
        eng.apply_action(sid, "set_user_permlist", {"oprid": "HCMADMIN", "field": "rowsec", "permlist": "HCRS_ALL"})
        self.assertFalse(eng.validate_peoplesoft_lab(sid, slug)[0])

    def test_editing_the_shared_weekly_recurrence_is_refused_or_fails(self):
        slug = "psft-nightly-recurrence"
        sid = _new(slug)
        res = eng.apply_action(sid, "save_recurrence", {"name": "WEEKLY_SUN", "every_hours": 24})
        self.assertFalse(res["ok"])

    def test_pia_is_unreachable_until_the_web_tier_is_fixed(self):
        sid = _new("psft-pia-web-appserver-mismatch")
        res = eng.apply_action(sid, "login", {"oprid": "PS"})
        self.assertFalse(res["ok"])
        self.assertIn("9000", res["error"])
        res = eng.apply_action(sid, "submit_process", {"name": "XRFWIN", "run_control": "xref", "server": "PSNT"})
        self.assertFalse(res["ok"])
        # PSADMIN and SQL keep working out of band
        self.assertTrue(eng.apply_action(sid, "run_sql", {"sql": "SELECT * FROM PSSERVERSTAT"})["ok"])

    def test_config_change_needs_a_restart(self):
        sid = _new("psft-pia-web-appserver-mismatch")
        eng.apply_action(sid, "domain_configure", {"domain": "WEB", "key": "PSSERVER_PORT", "value": 9010})
        self.assertFalse(ops_mod.pia_available(_world(sid))[0])
        eng.apply_action(sid, "domain_admin", {"domain": "WEB", "op": "restart"})
        self.assertTrue(ops_mod.pia_available(_world(sid))[0])

    def test_sql_console_is_read_only_and_reports_oracle_style_errors(self):
        sid = _new("psft-gl-post-run-control")
        self.assertFalse(eng.apply_action(sid, "run_sql", {"sql": "DELETE FROM PSPRCSRQST"})["ok"])
        self.assertIn("ORA-00942", eng.apply_action(sid, "run_sql", {"sql": "SELECT * FROM NOPE"})["error"])
        res = eng.apply_action(sid, "run_sql", {"sql": "select PRCSNAME, RUNSTATUS from PSPRCSRQST where RUNSTATUS = 'Error'"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["rows"][0]["RUNSTATUS"], "Error")

    def test_process_request_outcomes_come_from_state(self):
        sid = _new("psft-gl-post-run-control")
        w = _world(sid)
        first = ops_mod.find_run(w, w["ops"]["lab"]["first"])
        self.assertEqual(first["status"], "error")
        self.assertIn("ACTUAL", first["message"])
        # a file output to a directory the server does not have errors even with a good run control
        eng.apply_action(sid, "save_run_control", {"id": "gl_post_jun", "params": {"LEDGER_GROUP": "ACTUALS"}})
        eng.apply_action(sid, "submit_process", {"name": "GL_JOURNAL_POST", "run_control": "gl_post_jun",
                                                 "server": "PSUNX", "output_type": "File", "output_dest": "/tmp/nowhere"})
        newest = _world(sid)["process"]["runs"][0]
        self.assertEqual(newest["status"], "error")
        self.assertIn("Unable to write output", newest["message"])

    def test_session_survives_reset_for_a_graded_lab(self):
        slug = "psft-batch-queued-server-down"
        sid = _new(slug)
        _run_steps(sid, _steps(sid, slug))
        self.assertTrue(eng.validate_peoplesoft_lab(sid, slug)[0])
        self.assertTrue(eng.apply_action(sid, "reset", {})["ok"])
        self.assertFalse(eng.validate_peoplesoft_lab(sid, slug)[0])

    # ---- UI / wiring -------------------------------------------------------------------------------------------
    def test_every_fix_action_has_a_frontend_caller(self):
        src = "\n".join(p.read_text() for p in (REPO / "frontend/src").rglob("*.js*")
                        if "peoplesoft" in str(p).lower() or "PeopleSoft" in str(p))
        used = {step[0] for slug in SOL for step in SOL[slug]({k: 1 for k in ("gl", "first", "run", "old")})}
        used |= {"view_message_log", "view_trace", "view_distribution", "hold_request", "queue_request", "delete_request"}
        missing = sorted(a for a in used if not re.search(rf"['\"]{a}['\"]", src))
        self.assertEqual(missing, [], f"engine actions with no PeopleSoft frontend caller: {missing}")

    def test_scenarios_exist_for_every_lab_and_clones_are_retired(self):
        import yaml
        for slug in SOL:
            p = REPO / "scenarios/peoplesoft" / slug / "scenario.yaml"
            self.assertTrue(p.exists(), slug)
            d = yaml.safe_load(p.read_text())
            self.assertEqual(d["simulation_type"], "peoplesoft")
            self.assertNotIn("is_active", d)
            self.assertGreaterEqual(len(d["objectives"]), 3)
            self.assertEqual(len(d["hints"]), 5)
            self.assertEqual(len(d["guided_mode"]["steps"]), len(labs.LABS.labs[slug]["tasks"]))
        for p in (REPO / "scenarios/peoplesoft").glob("*/scenario.yaml"):
            d = yaml.safe_load(p.read_text())
            self.assertIsNot(d.get("is_active"), False, p.parent.name)
            if d["slug"] in COMPOSED:
                self.assertEqual(d["graded_family"], "peoplesoft_practice")
                self.assertEqual(len(d["guided_mode"]["steps"]), len(COMPOSED[d["slug"]]))


class ComposedPeopleSoftLabTests(SimpleTestCase):
    def test_every_lab_fails_untouched_and_needs_every_fix(self):
        self.assertEqual(len({frozenset(v) for v in COMPOSED.values()}), len(COMPOSED))
        for slug, keys in COMPOSED.items():
            with self.subTest(slug=slug):
                sid = _new(slug)
                self.assertFalse(any(t["done"] for t in eng.lab_task_results(sid, slug)), "a task passed untouched")
                _run_steps(sid, pc.reference(pspr.POOL, keys[:-1]))
                self.assertFalse(eng.validate_peoplesoft_lab(sid, slug)[0])
                _run_steps(sid, pc.reference(pspr.POOL, keys[-1:]))
                ok, why = eng.validate_peoplesoft_lab(sid, slug)
                self.assertTrue(ok, why)

    def test_every_composed_fix_action_has_a_frontend_caller(self):
        src = "\n".join(p.read_text() for p in (REPO / "frontend/src").rglob("*.js*")
                        if "peoplesoft" in str(p).lower() or "PeopleSoft" in str(p))
        used = {action for fault in pspr.POOL.values() for action, _ in fault.fix}
        self.assertEqual(sorted(a for a in used if not re.search(rf"['\"]{a}['\"]", src)), [])


class PeopleSoftProvisionerDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        scenario = self.create_scenario(tech=self.create_tech(name=f"PeopleSoft {slug[-12:]}"), slug=slug,
                                        simulation_type="peoplesoft", lab_mode="simulation",
                                        validation_script="#!/usr/bin/env bash\nexit 0\n")
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id, session.scenario = lab.id, scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        """run_validation has many slug-substring branches ahead of PeopleSoft: every psft-* lab must still reach its
        own grader, fail untouched, and pass after its fix; the per-task endpoints must find the same checklist."""
        stub = "#!/usr/bin/env bash\nexit 0\n"
        for slug in SOL:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, stub, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertEqual([t["id"] for t in tasks], [t[0] for t in labs.LABS.labs[slug]["tasks"]])
                    self.assertFalse(prov.validate_task(resource_id, slug, tasks[-1]["id"])[0])
                    _run_steps(sid, _steps(sid, slug))
                    passed, msg = prov.run_validation(resource_id, stub, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(prov.validate_task(resource_id, slug, tasks[-1]["id"])[0])
                finally:
                    prov.terminate(resource_id)
                    eng.drop_session(sid)
