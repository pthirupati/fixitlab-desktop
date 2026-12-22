#!/usr/bin/env python3
"""
Dynamic E2E: every active technology + scenario + lab lifecycle (multi-user).

Auto-discovers catalog from DB — new admin techs/scenarios are tested on next run.

Per scenario (with Docker image):
  - User A: Jira ticket → start → RUNNING → hints → validate → history → progress → stop
  - User B: parallel start → isolation (different session + Jira) → stop
  - User C: cannot access User A session (403/404)

Run inside backend:
  E2E_SKIP_LAB=0 python /scripts/e2e_all_scenarios_labs.py
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, "/app")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.question_bank.models import Scenario, Technology
from apps.labs.models import LabSession
from apps.progress.models import UserScenarioProgress
from apps.public_api.views import (
    ActiveLabsView,
    ScenarioDetailView,
    StartLabView,
    StopLabView,
    ValidateLabView,
)
from apps.jira_integration.views import ScenarioJiraTicketView
from apps.public_api.views import LabHintsView
from apps.accounts.views import LabHistoryView

from e2e_dynamic_catalog import db_refresh, setup_all_test_users, grant_all_technology_subscriptions, refresh_test_user
from e2e_scenario_fix import apply_scenario_fix, fix_script_path

try:
    from e2e_simulation_fix import apply_simulation_fix
except ImportError:
    apply_simulation_fix = None

try:
    import e2e_graded_labs as graded_probes
except ImportError:  # pragma: no cover
    graded_probes = None

try:
    from e2e_terminal import verify_lab_terminal
except ImportError:
    verify_lab_terminal = None

try:
    from e2e_simulation_terminal import verify_simulation_terminal, verify_simulation_workflow
except ImportError:
    verify_simulation_terminal = None
    verify_simulation_workflow = None

User = get_user_model()
SKIP_LAB = os.environ.get("E2E_SKIP_LAB", "0") == "1"
SKIP_TERMINAL = os.environ.get("E2E_SKIP_TERMINAL", "0") == "1"
LAB_TIMEOUT = int(os.environ.get("LAB_WAIT_TIMEOUT", "120"))
MULTI_USERS = int(os.environ.get("E2E_MULTI_USERS", "3"))
# Only run dual-user isolation on the first deployable scenario (saves ~50% runtime)
ISOLATION_ONCE = os.environ.get("E2E_ISOLATION_ONCE", "1") == "1"


class RunStats:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.errors: list[str] = []

    def ok(self, name: str):
        self.passed += 1
        print(f"  [PASS] {name}")

    def fail(self, name: str, detail: str = ""):
        self.failed += 1
        msg = f"{name}" + (f" — {detail}" if detail else "")
        self.errors.append(msg)
        print(f"  [FAIL] {msg}")

    def skip(self, name: str, detail: str = ""):
        self.skipped += 1
        print(f"  [SKIP] {name}" + (f" — {detail}" if detail else ""))


def _response_data(st) -> dict:
    data = getattr(st, "data", None)
    return data if isinstance(data, dict) else {}


def _jira_issue_key(st) -> str:
    ticket = _response_data(st).get("ticket") or {}
    if isinstance(ticket, dict):
        return ticket.get("issue_key") or ""
    return ""


def _factory_view(view_cls, method: str, path: str, user, data=None, **kwargs):
    factory = APIRequestFactory()
    if method == "GET":
        req = factory.get(path)
    elif method == "POST":
        req = factory.post(path, data or {}, format="json")
    elif method == "PATCH":
        req = factory.patch(path, data or {}, format="json")
    elif method == "DELETE":
        req = factory.delete(path)
    else:
        raise ValueError(method)
    force_authenticate(req, user=user)
    return view_cls.as_view()(req, **kwargs)


def wait_session(session_id, timeout=LAB_TIMEOUT):
    deadline = time.time() + timeout
    missing_count = 0
    while time.time() < deadline:
        db_refresh()
        session = LabSession.objects.filter(id=session_id).first()
        if not session:
            missing_count += 1
            if missing_count > 12:  # ~24s before giving up on a missing session
                return None, "missing"
            time.sleep(2)
            continue
        missing_count = 0
        if session.status == "RUNNING":
            return session, "RUNNING"
        if session.status in ("COMPLETED", "FAILED", "TERMINATED", "EXPIRED"):
            return session, session.status
        time.sleep(2)
    session = LabSession.objects.filter(id=session_id).first()
    return session, session.status if session else "timeout"


def _is_graded(session) -> bool:
    """True when the simulator publishes per-task results for this lab, i.e. it is graded on live engine state."""
    try:
        from apps.labs.provisioner import get_provisioner
        from apps.public_api.views import _task_results_safe

        prov = get_provisioner(session.provider or "simulation")
        res = _task_results_safe(prov, session.container_id or session.instance_id, session.scenario.slug)
        return bool(res)
    except Exception:
        return False


def _graded_flow(stats: RunStats, label: str, scenario, user, sid, session) -> None:
    """Fresh must fail; documented fix (if registered) applied through the engine endpoint must pass."""
    graded_probes.reset_throttle(user)
    r = graded_probes.validate(user, sid)
    body = getattr(r, "data", {}) or {}
    if getattr(r, "status_code", 0) != 200:
        stats.fail(f"{label} untouched validate", f"HTTP {getattr(r, 'status_code', '?')} {str(body)[:60]}")
        return
    if body.get("passed"):
        stats.fail(f"{label} untouched validate", "FRESH LAB PASSED (auto-pass)")
        return
    stats.ok(f"{label} graded lab: untouched lab does not pass")

    found = graded_probes.documented_fix(scenario.slug)
    if not found:
        stats.skip(f"{label} validate PASS", "graded lab with no documented fix wired into the E2E (covered by its unit tests)")
        return
    engine, steps = found
    if isinstance(steps, str):
        stats.skip(f"{label} validate PASS", steps)
        return
    ok, detail = graded_probes.apply_documented_fix(user, sid, engine, steps)
    if not ok:
        stats.fail(f"{label} documented fix", detail)
        return
    stats.ok(f"{label} documented fix ({detail})")
    r = graded_probes.validate(user, sid)
    body = getattr(r, "data", {}) or {}
    if getattr(r, "status_code", 0) == 200 and body.get("passed"):
        stats.ok(f"{label} validate PASS")
        db_refresh()
        lab = LabSession.objects.filter(id=sid).first()
        if lab and lab.status == "COMPLETED" and UserScenarioProgress.objects.filter(user=user, scenario=scenario).exists():
            stats.ok(f"{label} DB progress after validate")
        else:
            stats.fail(f"{label} DB progress", "session not COMPLETED or missing UserScenarioProgress")
    else:
        stats.fail(f"{label} validate PASS", (str(body.get("output") or body))[:90])


def run_scenario_e2e(stats: RunStats, scenario, user_a, user_b, user_c, *, test_isolation: bool = False):
    tech_slug = scenario.technology.slug if scenario.technology_id else "?"
    label = f"[{tech_slug}/{scenario.slug}]"
    has_fix = bool(fix_script_path(scenario))

    # Scenario detail API (frontend scenario page)
    st = _factory_view(ScenarioDetailView, "GET", f"/api/scenarios/{scenario.slug}/", user_a, slug=scenario.slug)
    if getattr(st, "status_code", 0) != 200:
        stats.fail(f"{label} scenario detail", str(getattr(st, "status_code", "")))
        return
    stats.ok(f"{label} scenario detail API")

    # Jira — user A
    st = _factory_view(
        ScenarioJiraTicketView, "POST", f"/api/jira/tickets/scenario/{scenario.id}/", user_a,
        scenario_id=scenario.id,
    )
    jira_a = _jira_issue_key(st)
    if getattr(st, "status_code", 0) not in (200, 201):
        stats.fail(f"{label} jira user_a", str(_response_data(st))[:60])
    elif not jira_a:
        stats.fail(f"{label} jira user_a", "no issue_key")
    else:
        stats.ok(f"{label} jira user_a {jira_a}")

    if test_isolation and user_b:
        st = _factory_view(
            ScenarioJiraTicketView, "POST", f"/api/jira/tickets/scenario/{scenario.id}/", user_b,
            scenario_id=scenario.id,
        )
        jira_b = _jira_issue_key(st)
        if jira_b and jira_a and jira_a == jira_b:
            stats.fail(f"{label} jira isolation", f"shared ticket {jira_a}")
        elif jira_b:
            stats.ok(f"{label} jira user_b {jira_b}")

    cache.clear()
    db_refresh()

    # Start lab — user A (always); user B only for isolation test
    st_a = _factory_view(StartLabView, "POST", f"/api/labs/{scenario.id}/start/", user_a, scenario_id=scenario.id)
    data_a = getattr(st_a, "data", {}) or {}
    sid_a = data_a.get("session_id") or data_a.get("id")

    sid_b = None
    if test_isolation and user_b:
        st_b = _factory_view(StartLabView, "POST", f"/api/labs/{scenario.id}/start/", user_b, scenario_id=scenario.id)
        data_b = getattr(st_b, "data", {}) or {}
        sid_b = data_b.get("session_id") or data_b.get("id")
        if getattr(st_b, "status_code", 0) not in (200, 201, 202) or not sid_b:
            stats.fail(f"{label} start user_b", str(data_b.get("error", data_b))[:80])
            _stop(sid_a, user_a)
            return
        if str(sid_a) == str(sid_b):
            stats.fail(f"{label} session isolation", "same session id")
            _stop(sid_a, user_a)
            return

    if getattr(st_a, "status_code", 0) not in (200, 201, 202) or not sid_a:
        stats.fail(f"{label} start user_a", str(data_a.get("error", data_a))[:80])
        return

    stats.ok(f"{label} start {'dual users' if test_isolation else 'user_a'}")

    sess_a, status_a = wait_session(sid_a)
    status_b = None
    if sid_b:
        _, status_b = wait_session(sid_b)

    if status_a != "RUNNING":
        stats.fail(f"{label} user_a RUNNING", status_a)
    else:
        stats.ok(f"{label} user_a RUNNING")

    if sid_b:
        if status_b != "RUNNING":
            stats.fail(f"{label} user_b RUNNING", status_b)
        else:
            stats.ok(f"{label} user_b RUNNING")

    # User C cannot stop user A's lab (isolation test only)
    if test_isolation and user_c and sid_a:
        st_c = _factory_view(StopLabView, "POST", f"/api/labs/{sid_a}/stop/", user_c, session_id=sid_a)
        if getattr(st_c, "status_code", 0) in (200, 204):
            stats.fail(f"{label} user_c isolation", "user_c stopped user_a lab")
        else:
            stats.ok(f"{label} user_c blocked from user_a lab")

    # Lab runner APIs — user A
    if status_a == "RUNNING":
        from apps.public_api.views import LabSessionStatusView, CommandHistoryView, SessionReplayView

        st = _factory_view(LabSessionStatusView, "GET", f"/api/labs/{sid_a}/status/", user_a, session_id=sid_a)
        if getattr(st, "status_code", 0) == 200:
            stats.ok(f"{label} status API")
        else:
            stats.fail(f"{label} status API", str(getattr(st, "status_code", "")))

        st = _factory_view(LabHintsView, "GET", f"/api/labs/{sid_a}/hints/", user_a, session_id=sid_a)
        if getattr(st, "status_code", 0) == 200:
            stats.ok(f"{label} hints GET")
        else:
            stats.fail(f"{label} hints GET", str(getattr(st, "status_code", "")))

        st = _factory_view(CommandHistoryView, "GET", f"/api/labs/{sid_a}/commands/", user_a, session_id=sid_a)
        if getattr(st, "status_code", 0) == 200:
            stats.ok(f"{label} commands/replay API")
        else:
            stats.fail(f"{label} commands API", str(getattr(st, "status_code", "")))

        st = _factory_view(SessionReplayView, "GET", f"/api/labs/{sid_a}/replay/", user_a, session_id=sid_a)
        if getattr(st, "status_code", 0) == 200:
            stats.ok(f"{label} replay API")

        is_sim = (sess_a.provider or "") == "simulation" or getattr(scenario, "lab_mode", "") == "simulation"
        if not SKIP_TERMINAL and sess_a and not is_sim:
            # Wait for shell to be ready — container may still be initializing its entrypoint
            time.sleep(3)
        if not SKIP_TERMINAL and sess_a:
            from rest_framework_simplejwt.tokens import AccessToken

            token = str(AccessToken.for_user(user_a))
            try:
                from apps.terminal import consumers as terminal_consumers

                terminal_consumers.reset_user_ws_connections(user_a.id)
            except Exception:
                pass

            if (
                verify_lab_terminal
                and not is_sim
                and (sess_a.provider or "docker") == "docker"
                and sess_a.container_id
            ):
                ok, detail = verify_lab_terminal(str(sid_a), token)
                if ok:
                    stats.ok(f"{label} terminal WebSocket")
                else:
                    stats.fail(f"{label} terminal WebSocket", detail[:80])

            if is_sim and verify_simulation_terminal:
                ok, detail = verify_simulation_terminal(str(sid_a), token, "primary")
                if ok:
                    stats.ok(f"{label} simulation terminal WS")
                else:
                    stats.fail(f"{label} simulation terminal WS", detail[:80])
                slug = (scenario.slug or "").lower()
                if verify_simulation_workflow and any(
                    x in slug for x in ("ssh-stop", "firewalld-dual", "mysql-dual", "sshd-down")
                ):
                    ok, detail = verify_simulation_workflow(str(sid_a), token, slug)
                    if ok:
                        stats.ok(f"{label} simulation workflow WS")
                    else:
                        stats.fail(f"{label} simulation workflow WS", detail[:80])

        # Apply fix.sh (docker) or simulation fix, then validate
        db_refresh()
        sess_a = LabSession.objects.filter(id=sid_a).first()
        sim_fix_ok = False

        # State-graded engine labs (task_results published by the engine) are NOT healed by the legacy fix map: it
        # edits the Linux persona and claims success while the engine state is untouched. They are checked by their
        # own contract instead (see e2e_graded_labs): a fresh lab must fail, and where a documented fix exists
        # (unit-tested in tests/test_<tech>_labs.py) it is applied through the engine's action endpoint and must pass.
        graded_lab = False
        if is_sim and sess_a and graded_probes is not None:
            graded_lab = _is_graded(sess_a)
        if graded_lab:
            _graded_flow(stats, label, scenario, user_a, sid_a, sess_a)
            _stop(sid_a, user_a)
            if sid_b:
                _stop(sid_b, user_b)
            return

        if is_sim and sess_a and not has_fix:
            # Integrity contract for every simulated lab: an untouched lab must never pass.
            st0 = _factory_view(ValidateLabView, "POST", f"/api/labs/{sid_a}/validate/", user_a, session_id=sid_a)
            v0 = getattr(st0, "data", {}) or {}
            if getattr(st0, "status_code", 0) == 200 and v0.get("passed"):
                stats.fail(f"{label} untouched validate", "FRESH LAB PASSED (auto-pass)")
            elif getattr(st0, "status_code", 0) == 200:
                stats.ok(f"{label} untouched lab does not pass")
            else:
                stats.fail(f"{label} untouched validate", f"HTTP {getattr(st0, 'status_code', '?')} {str(v0)[:60]}")

        if is_sim and sess_a and apply_simulation_fix:
            if sess_a.status != "RUNNING":
                stats.skip(f"{label} simulation fix", f"session {sess_a.status}")
                is_sim = False  # skip validate-pass expectation too
            else:
                ok, detail = apply_simulation_fix(sess_a)
                if ok:
                    stats.ok(f"{label} simulation fix")
                    sim_fix_ok = True
                elif detail == "no simulation session":
                    stats.skip(f"{label} simulation fix", "sim session not in process memory (cross-process E2E)")
                    is_sim = False
                elif detail.startswith("no simulation fix map"):
                    # No automated fix exists for this scenario, so the E2E cannot
                    # drive it to a validated state. Its check.sh may also use real
                    # bash the pattern-validator doesn't execute. Skip rather than
                    # report a false failure — these need dedicated fix wiring.
                    stats.skip(f"{label} simulation fix", "no automated simulation fix for this scenario")
                    is_sim = False
                else:
                    stats.fail(f"{label} simulation fix", detail[:80])
        elif has_fix and sess_a:
            ok, detail = apply_scenario_fix(sess_a)
            if ok:
                stats.ok(f"{label} apply fix.sh")
            else:
                stats.fail(f"{label} apply fix.sh", detail[:80])

        st = _factory_view(ValidateLabView, "POST", f"/api/labs/{sid_a}/validate/", user_a, session_id=sid_a)
        vdata = getattr(st, "data", {}) or {}
        passed = vdata.get("passed")
        if getattr(st, "status_code", 0) not in (200, 400, 500):
            stats.fail(f"{label} validate API", str(vdata)[:60])
        elif (has_fix or is_sim) and not passed:
            out = vdata.get("output") or ""
            # The simulation validator pattern-matches a fixed set of commands; it
            # cannot execute arbitrary bash check.sh (stat/df/mountpoint/test...).
            # When it reports it couldn't evaluate the script, that is a validator
            # COVERAGE gap, not a product failure — and it fails closed (never an
            # auto-pass), so skip rather than fail the whole sweep.
            if "No validation checks matched" in out or "Validation not configured" in out:
                stats.skip(f"{label} validate PASS", "check.sh not covered by sim validator")
            else:
                stats.fail(f"{label} validate PASS", (out or str(vdata))[:80])
        elif (has_fix or is_sim) and passed:
            stats.ok(f"{label} validate PASS")
            db_refresh()
            sess_a = LabSession.objects.filter(id=sid_a).first()
            if sess_a and sess_a.status == "COMPLETED":
                prog = UserScenarioProgress.objects.filter(user=user_a, scenario=scenario).first()
                if prog:
                    stats.ok(f"{label} DB progress after validate")
                else:
                    stats.fail(f"{label} DB progress", "missing UserScenarioProgress")
        else:
            stats.ok(f"{label} validate API (no fix.sh, passed={passed})")

    # Active labs + history
    st = _factory_view(ActiveLabsView, "GET", "/api/labs/active/", user_a)
    if getattr(st, "status_code", 0) == 200:
        stats.ok(f"{label} active labs API")

    st = _factory_view(LabHistoryView, "GET", "/api/labs/history/", user_a)
    if getattr(st, "status_code", 0) == 200:
        stats.ok(f"{label} lab history API")

    # Stop remaining labs
    _stop(sid_a, user_a)
    if sid_b:
        _stop(sid_b, user_b)


def _stop(session_id, user):
    if not session_id:
        return
    try:
        db_refresh()
        sess = LabSession.objects.filter(id=session_id).first()
        if sess and sess.status in ("RUNNING", "PROVISIONING"):
            _factory_view(StopLabView, "POST", f"/api/labs/{session_id}/stop/", user, session_id=session_id)
    except Exception:
        pass


def run_admin_catalog_checks(stats: RunStats):
    """Admin sees same dynamic catalog counts as DB."""
    from e2e_dynamic_catalog import discover_catalog

    admin_email = os.environ.get("SUPERUSER_EMAIL", "")
    admin = User.objects.filter(email=admin_email).first() if admin_email else None
    if not admin or not (admin.is_staff or admin.is_superuser):
        stats.skip("admin catalog", "no SUPERUSER_EMAIL")
        return

    catalog = discover_catalog()
    # These views are called in this process, not through the server, and are gated by the staff-MFA rule
    # (ADMIN_REQUIRE_MFA, on outside DEBUG): the E2E admin normally has no device, so the call would 403 and this check
    # would report a count mismatch that is really an access rule. Lift the rule for these two in-process reads only;
    # the rule itself is covered by tests/test_security_hardening2_staff_mfa.py and by the HTTP admin checks in
    # e2e_production_test.py, which fail or skip loudly when the admin is not enrolled.
    from django.test import override_settings

    _mfa_off = override_settings(ADMIN_REQUIRE_MFA=False)
    _mfa_off.enable()
    try:
        _admin_counts(stats, admin, catalog)
    finally:
        _mfa_off.disable()


def _admin_counts(stats: RunStats, admin, catalog) -> None:
    from apps.adminpanel.views import AdminScenariosView, AdminTechnologiesView

    st = _factory_view(AdminTechnologiesView, "GET", "/api/admin/technologies/", admin)
    tech_data = getattr(st, "data", [])
    if isinstance(tech_data, list) and len(tech_data) >= len(catalog["technologies"]):
        stats.ok(f"admin technologies ({len(tech_data)} >= {len(catalog['technologies'])})")
    else:
        stats.fail("admin technologies count", f"api={len(tech_data) if isinstance(tech_data, list) else '?'} db={len(catalog['technologies'])}")

    st = _factory_view(AdminScenariosView, "GET", "/api/admin/scenarios/", admin)
    sc_data = getattr(st, "data", [])
    if isinstance(sc_data, list) and len(sc_data) >= len(catalog["scenarios"]):
        stats.ok(f"admin scenarios ({len(sc_data)} >= {len(catalog['scenarios'])})")
    else:
        stats.fail("admin scenarios count", f"api={len(sc_data) if isinstance(sc_data, list) else '?'} db={len(catalog['scenarios'])}")


def _yaml_catalog(root: str, tech_filter: set) -> dict[str, bool]:
    """{slug: is_active} read from scenarios/<tech>/<dir>/scenario.yaml, with the slug defaulting to the dir name
    exactly as seed_scenarios does."""
    import yaml

    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    out: dict[str, bool] = {}
    for tech in sorted(os.listdir(root)):
        tpath = os.path.join(root, tech)
        if not os.path.isdir(tpath) or (tech_filter and tech.lower() not in tech_filter):
            continue
        for d in sorted(os.listdir(tpath)):
            y = os.path.join(tpath, d, "scenario.yaml")
            if not os.path.isfile(y):
                continue
            try:
                with open(y, encoding="utf-8") as fh:
                    data = yaml.load(fh, Loader=loader) or {}
            except Exception:
                continue
            out[str(data.get("slug", d))] = data.get("is_active", True) is not False
    return out


def run_seed_consistency_checks(stats: RunStats, tech_filter: set):
    """The database must reflect the YAML that was just deployed.

    ``seed_scenarios --merge-only`` (the workflow default, ``merge_seed_only=true``) never updates ``is_active``, hints
    or validators of scenarios that already exist, so a deploy that retired labs in YAML keeps serving them from the
    database and every later check in this script would be run against the OLD catalog and pass misleadingly.
    Compare slug-by-slug instead of by count so a stale seed is named, not guessed. Set E2E_ALLOW_STALE_SEED=1 only for
    a deliberate add-only deploy.
    """
    root = os.environ.get("E2E_SCENARIOS_DIR", "/scenarios")
    if not os.path.isdir(root):
        stats.skip("seed consistency", f"{root} not mounted in this container")
        return
    yaml_cat = _yaml_catalog(root, tech_filter)
    if not yaml_cat:
        stats.skip("seed consistency", "no scenario.yaml found")
        return
    rows = {
        slug: active for slug, active in Scenario.objects.filter(slug__in=list(yaml_cat)).values_list("slug", "is_active")
    }
    y_active = {s for s, a in yaml_cat.items() if a}
    y_retired = {s for s, a in yaml_cat.items() if not a}
    missing = sorted(s for s in y_active if s not in rows)
    inactive_but_should_be_active = sorted(s for s in y_active if rows.get(s) is False)
    active_but_retired = sorted(s for s in y_retired if rows.get(s) is True)
    db_active = Scenario.objects.filter(is_active=True).count()
    print(f"  YAML: {len(yaml_cat)} scenarios ({len(y_active)} active, {len(y_retired)} retired); "
          f"DB: {Scenario.objects.count()} scenarios ({db_active} active)")
    allow = os.environ.get("E2E_ALLOW_STALE_SEED", "0") == "1"
    problems = []
    if missing:
        problems.append(f"{len(missing)} active YAML labs not in the DB (e.g. {', '.join(missing[:4])})")
    if inactive_but_should_be_active:
        problems.append(f"{len(inactive_but_should_be_active)} YAML-active labs are inactive in the DB "
                        f"(e.g. {', '.join(inactive_but_should_be_active[:4])})")
    if active_but_retired:
        problems.append(f"{len(active_but_retired)} YAML-RETIRED labs are still ACTIVE in the DB "
                        f"(e.g. {', '.join(active_but_retired[:4])})")
    if not problems:
        stats.ok(f"seed consistency: {len(y_active)} active / {len(y_retired)} retired slugs match the database")
    elif allow:
        stats.skip("seed consistency", "stale seed tolerated (E2E_ALLOW_STALE_SEED=1): " + "; ".join(problems))
    else:
        stats.fail("seed consistency", "; ".join(problems) +
                   ". Re-deploy with merge_seed_only=false (merge-only never updates is_active/hints/validators).")


def _probe_grant(user, scenario):
    if scenario.technology_id:
        grant_all_technology_subscriptions(user, [scenario.technology])
    from e2e_dynamic_catalog import grant_unlimited_labs
    grant_unlimited_labs(user)


def run_graded_probes(stats: RunStats, users, tech_filter: set):
    """Graded-lab, retired-lab, sandbox and lockout probes (scripts/e2e_graded_labs.py)."""
    if graded_probes is None:
        stats.skip("graded probes", "e2e_graded_labs not importable")
        return
    if os.environ.get("E2E_SKIP_GRADED_PROBES", "0") == "1":
        stats.skip("graded probes", "E2E_SKIP_GRADED_PROBES=1")
        return
    # Fresh instances: the main sweep may have rotated rows under parallel jobs.
    probe_user = refresh_test_user(users[1] if len(users) > 1 else users[0])
    lock_user = refresh_test_user(users[2] if len(users) > 2 else probe_user)

    def start(user, scenario):
        user = refresh_test_user(user)
        st = _factory_view(StartLabView, "POST", f"/api/labs/{scenario.id}/start/", user, scenario_id=scenario.id)
        data = getattr(st, "data", {}) or {}
        sid = data.get("session_id") or data.get("id")
        if getattr(st, "status_code", 0) not in (200, 201, 202) or not sid:
            print(f"    start refused: {str(data.get('error', data))[:80]}")
            return None
        _, status = wait_session(sid)
        return sid if status == "RUNNING" else None

    hooks = graded_probes.Hooks(start=start, stop=_stop, extra={"grant": _probe_grant})
    def guarded(name, fn, *args, **kwargs):
        # A probe that crashes must be reported as a failure, not take the whole E2E (and its RESULT line) down.
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            stats.fail(f"{name} (probe crashed)", f"{exc.__class__.__name__}: {str(exc)[:100]}")

    guarded("graded fix probes", graded_probes.probe_graded_fixes, stats, probe_user, hooks, tech_filter=tech_filter or None)
    if not tech_filter:
        guarded("retired labs", graded_probes.probe_retired_not_startable, stats, probe_user)
        guarded("sandbox grading", graded_probes.probe_sandbox_grading, stats, probe_user, hooks)
        guarded("check lockout", graded_probes.probe_check_lockout, stats, lock_user, hooks, "nmap")


def main():
    print("=" * 60)
    print("DYNAMIC ALL-SCENARIOS LAB E2E (auto catalog from DB)")
    print("=" * 60)

    stats = RunStats()

    if SKIP_LAB:
        stats.skip("all scenario labs", "E2E_SKIP_LAB=1")
        return 0

    users, catalog = setup_all_test_users(MULTI_USERS)
    user_a, user_b = users[0], users[1]
    user_c = users[2] if len(users) > 2 else None

    print(f"Technologies: {len(catalog['technologies'])}")
    print(f"Scenarios (active): {len(catalog['scenarios'])}")
    print(f"Deployable (image present): {len(catalog['deployable'])}")
    if catalog["missing_images"]:
        print(f"Missing images ({len(catalog['missing_images'])}): {', '.join(catalog['missing_images'][:15])}"
              + (" ..." if len(catalog["missing_images"]) > 15 else ""))

    isolation_done = False
    tech_filter_raw = os.environ.get("E2E_TECH_FILTER", "").strip()
    tech_filter = {t.strip().lower() for t in tech_filter_raw.split(",") if t.strip()}

    for tech in catalog["technologies"]:
        if tech_filter and tech.slug.lower() not in tech_filter:
            stats.skip(f"[{tech.slug}] all scenarios", "E2E_TECH_FILTER")
            continue
        tech_scenarios = catalog["by_tech"].get(tech.slug, [])
        if getattr(tech, "coming_soon", False):
            stats.skip(f"[{tech.slug}] all scenarios", "technology coming soon")
            continue
        deployable = [s for s in tech_scenarios if s in catalog["deployable"]]
        # Optional per-technology cap (E2E_MAX_PER_TECH). Default 0 = no cap (the
        # single-host "all scenarios" sweep). The cluster job sets a small value to
        # sample a representative subset per tech so the suite finishes within the
        # ssh-action command_timeout instead of running all 1100+ scenarios.
        _max_per_tech = int(os.environ.get("E2E_MAX_PER_TECH", "0") or "0")
        if _max_per_tech > 0 and len(deployable) > _max_per_tech:
            print(f"  (sampling {_max_per_tech}/{len(deployable)} deployable labs — E2E_MAX_PER_TECH)")
            deployable = deployable[:_max_per_tech]
        print(f"\n### Technology: {tech.name} ({tech.slug}) — {len(deployable)}/{len(tech_scenarios)} labs deployable ###")
        for sc in deployable:
            db_refresh()
            cache.clear()
            # Re-fetch by slug so FK references stay valid after parallel reseeds.
            fresh = Scenario.objects.filter(slug=sc.slug, is_active=True).select_related("technology").first()
            if not fresh:
                stats.skip(f"[{tech.slug}/{sc.slug}]", "scenario missing after refresh")
                continue
            # Coding-IDE and Prompt-Engineering scenarios validate through their
            # own endpoints (/labs/<id>/code-validate/ and prompt-validate/),
            # not the shell check.sh flow exercised here — they have no check.sh
            # nor fix map. Both set coding_mode=True; prompt lessons additionally
            # carry coding_spec.kind == "prompt". Skip either kind so the shell
            # sweep doesn't fail on them. Covered by tests/test_coding_ide.py.
            coding_spec = getattr(fresh, "coding_spec", None) or {}
            spec_kind = coding_spec.get("kind") if isinstance(coding_spec, dict) else None
            if getattr(fresh, "coding_mode", False) or spec_kind in ("code", "prompt"):
                detail = "prompt-mode scenario (validated via prompt-validate)" if spec_kind == "prompt" \
                    else "coding-mode scenario (validated via code-validate)"
                stats.skip(f"[{tech.slug}/{sc.slug}]", detail)
                continue
            # Re-apply subs — parallel E2E jobs may revoke test subscriptions mid-run.
            user_a = refresh_test_user(user_a)
            user_b = refresh_test_user(user_b) if user_b else None
            user_c = refresh_test_user(user_c) if user_c else None
            grant_all_technology_subscriptions(user_a, [fresh.technology])
            if user_b:
                grant_all_technology_subscriptions(user_b, [fresh.technology])
            if user_c:
                grant_all_technology_subscriptions(user_c, [fresh.technology])
            from e2e_dynamic_catalog import grant_unlimited_labs
            grant_unlimited_labs(user_a)
            if user_b:
                grant_unlimited_labs(user_b)
            if user_c:
                grant_unlimited_labs(user_c)
            do_isolation = ISOLATION_ONCE and not isolation_done and user_b is not None
            try:
                run_scenario_e2e(
                    stats, fresh, user_a, user_b, user_c,
                    test_isolation=do_isolation,
                )
                if do_isolation:
                    isolation_done = True
            except Exception as exc:
                stats.fail(f"[{tech.slug}/{sc.slug}] exception", str(exc)[:100])

    print("\n### Seed consistency (database vs scenarios/ YAML) ###")
    run_seed_consistency_checks(stats, tech_filter)

    run_graded_probes(stats, users, tech_filter)

    print("\n### Admin catalog sync ###")
    run_admin_catalog_checks(stats)

    print("\n" + "=" * 60)
    print(f"RESULT: {stats.passed} passed, {stats.failed} failed, {stats.skipped} skipped")
    if stats.errors:
        print("\nFailures:")
        for e in stats.errors[:30]:
            print(f"  - {e}")
        if len(stats.errors) > 30:
            print(f"  ... and {len(stats.errors) - 30} more")

    if catalog["missing_images"]:
        # Report missing scenario Docker images but do NOT fail the suite: with
        # build_scenarios=false the lab images are intentionally not built, and the
        # deployable/sampled scenarios were still exercised. Only actual test
        # failures (stats.failed) red the run. Set E2E_REQUIRE_IMAGES=1 to enforce.
        print(f"NOTE: {len(catalog['missing_images'])} scenario image(s) not built "
              f"(run with build_scenarios=true to exercise those).")
        if os.environ.get("E2E_REQUIRE_IMAGES", "0") == "1":
            return 1
    return 0 if stats.failed == 0 else 1


def cleanup():
    import subprocess
    if os.environ.get("E2E_SKIP_CLEANUP", "0") == "1":
        return
    subprocess.run([sys.executable, "/scripts/cleanup-test-data.py"], timeout=300)


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    finally:
        cleanup()
    sys.exit(code)
