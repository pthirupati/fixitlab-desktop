"""Post-deploy E2E probes for the rebuilt, engine-graded labs (shared by the lab E2E and a unit test).

Why this exists
---------------
The lab sweep in ``e2e_all_scenarios_labs.py`` was written when labs were graded by ``check.sh`` markers and a
pattern validator. Since then ~560 labs became *state-graded simulations*: the grader reads the live engine state,
the one-click "fix" shortcuts are refused, and the only way to pass is to perform the documented fix through the
engine's own action endpoint. The legacy fix map (``e2e_simulation_fix.py``) cannot heal those engines, so it
reported "simulation fix" as done and then ``validate`` correctly refused (the 4D failure on
``gcp/gcp-firewall-blocks-ssh``: "Unresolved GCP issue (firewall_blocks_ssh)").

What it checks, all through the production views (URL-resolved, so routing, entitlement and the validators run):

  1. ``probe_graded_fixes``  fresh lab does NOT pass; the documented fix, applied through
                             ``/api/vmware/<engine>/sessions/<sid>/action/``, DOES pass; the session completes.
                             One lab per engine whose fix is a plain list of engine actions (see ``ENGINES``).
  2. ``probe_retired_not_startable``  retired labs answer 404 on start and detail, and are absent from the catalog.
  3. ``probe_sandbox_grading``  one coding lab per coding technology graded in the code-exec sandbox: untouched starter
                             fails, the reference solution passes (``/api/labs/<sid>/code-validate/``).
  4. ``probe_check_lockout``  Wireshark/Nmap per-session lockout: 429 after the free failed checks.

The documented fixes are NOT duplicated here: they are read from the unit tests that already prove them
(``tests/test_<tech>_labs.py``), so a change to a lab's fix updates the unit test and this probe together.
A lab whose fix needs wall-clock time (``settle``/``wait``) or code (callables) is not probed over HTTP and is
reported as a skip with the reason, never as a pass.
"""
from __future__ import annotations

import importlib
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Callable

# Ensure `tests` (backend/tests, shipped in the image) and `scripts/coding_gen` are importable when run as a script.
for _p in ("/app", os.path.dirname(os.path.abspath(__file__)),
           os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

# Actions that wait for simulated time; they are driven by the unit tests (which rewind the clock), not over HTTP.
_WAIT_ACTIONS = {"settle", "__settle__", "__wait__"}


# ---------------------------------------------------------------------------
# Step adapters: raw FIX entry from the unit tests -> [(engine action, payload)] or a skip reason string
# ---------------------------------------------------------------------------
def _actions(raw, login=None):
    """FIX entry that is already a list of (action, payload)."""
    out = []
    for step in raw:
        if not (isinstance(step, tuple) and len(step) == 2 and isinstance(step[0], str) and isinstance(step[1], dict)):
            return "fix has steps that are not plain engine actions (callable/composite)"
        if step[0] in _WAIT_ACTIONS:
            return "fix needs simulated time to pass (verified by the unit test, not over HTTP)"
        out.append(step)
    return out


def _soc(raw):
    flat = []
    for item in raw:
        if not (isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], list)):
            return "unexpected soc fix shape"
        flat.extend(item[1])
    return _actions(flat)


def _nmap(raw):
    out = []
    for step in raw:
        if isinstance(step, str):
            out.append(("scan", {"command": step}))
        elif isinstance(step, tuple) and len(step) == 2 and step[0] == "finding":
            out.append(("record_finding", step[1]))
        else:
            return "unexpected nmap fix step"
    return out


def _netlab(raw):
    out = []
    for step in raw:
        if not (isinstance(step, tuple) and len(step) == 2 and all(isinstance(x, str) for x in step)):
            return "unexpected netlab fix step"
        out.append(("cli", {"device": step[0], "line": step[1]}))
    return out


def _docker(raw):
    out = []
    for step in raw:
        if isinstance(step, tuple) and step[0] == "cli":
            out.append(("cli", {"line": step[1]}))
        elif isinstance(step, tuple) and step[0] == "write" and len(step) == 3:
            out.append(("write_file", {"path": step[1], "content": step[2]}))
        else:
            return "unexpected docker fix step"
    return out


def _terraform(raw):
    out = []
    for step in raw:
        if isinstance(step, tuple) and step[0] == "cli":
            out.append(("terraform_cli", {"command": step[1]}))
        else:
            return "fix edits project files (driven by the unit test, not over HTTP)"
    return out


def _k8s(raw):
    if not all(isinstance(s, str) for s in raw):
        return "unexpected kubernetes fix step"
    return [("kubectl", {"line": s}) for s in raw]


@dataclass
class Engine:
    key: str  # URL segment: /api/vmware/<key>/sessions/<sid>/action/
    modules: tuple  # (module, attribute) pairs holding {slug: fix}
    adapt: Callable
    login: dict | None = None
    note: str = ""


def _azure_login():
    try:
        from apps.vmware_sim import azure_ops
        return {"user": azure_ops.ADMIN_PRINCIPAL}
    except Exception:  # pragma: no cover
        return {}


ENGINES: dict[str, Engine] = {
    "gcp": Engine("gcp", (("tests.test_gcp_labs", "FIX"),), _actions, {"user": "admin@fixitlab.io"}),
    "aws": Engine("aws", (("tests.test_aws_labs", "FIX"),), _actions),
    "azure": Engine("azure", (("tests.test_azure_labs", "FIX"),), _actions, _azure_login()),
    "baremetal": Engine("baremetal", (("tests.test_baremetal_labs", "FIX"),), _actions, {}),
    "awx": Engine("awx", (("tests.test_awx_labs", "FIX"),), _actions, {}),
    "datacenter": Engine("datacenter", (("tests.test_datacenter_labs_hw", "FIX"), ("tests.test_datacenter_labs_net", "FIX"),
                                        ("tests.test_datacenter_labs_facility", "FIX"), ("tests.test_dcgpu", "FIXES"),
                                        ("tests.test_dcgpu_site", "FIXES")), _actions),
    "netlab": Engine("netlab", (("tests.test_netlab_labs", "FIX"),), _netlab),
    "docker": Engine("docker", (("tests.test_docker_labs", "FIX"),), _docker),
    "terraform": Engine("terraform", (("tests.test_terraform_labs", "FIX"),), _terraform),
    "soc": Engine("soc", (("tests.test_soc_labs", "FIX"),), _soc, {"user": "analyst"}),
    "nmap": Engine("nmap", (("tests.test_nmap_labs", "FIX"),), _nmap),
    "k8s": Engine("k8s", (("tests.test_k8s_labs", "FIX"),), _k8s, {}),
}


def load_fixes(engine: Engine) -> dict:
    """slug -> raw fix, merged over the engine's unit-test modules. Missing modules are skipped (never faked)."""
    merged: dict = {}
    for mod_name, attr in engine.modules:
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            continue
        table = getattr(mod, attr, None)
        if isinstance(table, dict):
            merged.update({str(k): v for k, v in table.items()})
    return merged


def documented_fix(slug: str):
    """(engine, steps) for a slug with a documented HTTP-drivable fix; (engine, reason) if it has one we cannot
    drive over HTTP; None when no unit-tested fix is registered for the slug."""
    for engine in ENGINES.values():
        raw = load_fixes(engine).get(slug)
        if raw is None:
            continue
        steps = engine.adapt(raw)
        return engine, steps
    return None


# ---------------------------------------------------------------------------
# Calling production views in-process (same technique as e2e_all_scenarios_labs._factory_view, but URL-resolved)
# ---------------------------------------------------------------------------
def call(user, method: str, path: str, data=None):
    from django.urls import resolve
    from rest_framework.test import APIRequestFactory, force_authenticate

    factory = APIRequestFactory()
    req = getattr(factory, method.lower())(path, data or {}, format="json") if method != "GET" else factory.get(path)
    force_authenticate(req, user=user)
    match = resolve(path.split("?", 1)[0])
    resp = match.func(req, **match.kwargs)
    if hasattr(resp, "render"):
        resp.render()
    return resp


def reset_throttle(user) -> None:
    """Forget this user's `lab_start` throttle history (60/hour, counts validate calls too).

    Deletes ONE cache key. The legacy sweep calls ``cache.clear()`` for the same purpose, which also wipes every live
    simulation session held in the cache; the probes must not do that to a session they are in the middle of.
    """
    try:
        from django.core.cache import cache
        cache.delete(f"throttle_lab_start_{user.pk}")
    except Exception:  # pragma: no cover
        pass


def _data(resp) -> dict:
    d = getattr(resp, "data", None)
    return d if isinstance(d, dict) else {}


class Stats:
    """Minimal stats sink compatible with RunStats in e2e_all_scenarios_labs.py."""

    def __init__(self):
        self.passed = self.failed = self.skipped = 0
        self.errors: list[str] = []

    def ok(self, name):
        self.passed += 1
        print(f"  [PASS] {name}")

    def fail(self, name, detail=""):
        self.failed += 1
        self.errors.append(f"{name}" + (f" — {detail}" if detail else ""))
        print(f"  [FAIL] {self.errors[-1]}")

    def skip(self, name, detail=""):
        self.skipped += 1
        print(f"  [SKIP] {name}" + (f" — {detail}" if detail else ""))


# ---------------------------------------------------------------------------
# 1. Graded labs: fresh must not pass, documented fix must
# ---------------------------------------------------------------------------
@dataclass
class Hooks:
    """How the caller starts and stops a lab session (E2E: StartLabView; unit test: provisioner)."""
    start: Callable  # (user, scenario) -> session_id or None
    stop: Callable = lambda sid, user: None
    sleep: Callable = time.sleep
    extra: dict = field(default_factory=dict)


def validate(user, sid):
    reset_throttle(user)
    return call(user, "POST", f"/api/labs/{sid}/validate/")


def apply_documented_fix(user, sid, engine: Engine, steps) -> tuple[bool, str]:
    """Drive the fix through the engine's HTTP action endpoint. Returns (ok, detail)."""
    base = f"/api/vmware/{engine.key}/sessions/{sid}"
    st = call(user, "GET", f"{base}/")  # make sure the engine session exists, like the UI's first call
    if getattr(st, "status_code", 0) != 200:
        return False, f"state endpoint answered {getattr(st, 'status_code', '?')}: {str(_data(st))[:80]}"
    if engine.login is not None:
        r = call(user, "POST", f"{base}/action/", {"action": "login", "payload": engine.login})
        if getattr(r, "status_code", 0) != 200:
            return False, f"login answered {r.status_code}: {str(_data(r))[:80]}"
    for i, (action, payload) in enumerate(steps, 1):
        r = call(user, "POST", f"{base}/action/", {"action": action, "payload": payload})
        body = _data(r)
        if getattr(r, "status_code", 0) != 200 or body.get("ok") is False:
            return False, f"step {i}/{len(steps)} {action} refused ({r.status_code}): {str(body.get('error', body))[:100]}"
        if body.get("exit_code") not in (None, 0):  # kubectl-style command that ran but failed
            return False, f"step {i}/{len(steps)} {action} exited {body.get('exit_code')}: {str(body.get('output'))[:100]}"
    return True, f"{len(steps)} steps"


def probe_one_graded(stats, user, scenario, engine: Engine, steps, hooks: Hooks) -> None:
    from apps.labs.models import LabSession

    label = f"[{engine.key}/{scenario.slug}]"
    reset_throttle(user)
    sid = hooks.start(user, scenario)
    if not sid:
        stats.fail(f"{label} graded start", "lab did not reach RUNNING")
        return
    try:
        # (a) a fresh lab must not pass (and must explain itself)
        r = validate(user, sid)
        body = _data(r)
        if r.status_code != 200:
            stats.fail(f"{label} untouched validate", f"HTTP {r.status_code}: {str(body)[:80]}")
            return
        if body.get("passed"):
            stats.fail(f"{label} untouched validate", "FRESH LAB PASSED (auto-pass)")
            return
        if not (body.get("message") or body.get("output")):
            stats.fail(f"{label} untouched validate", "no reason given")
            return
        stats.ok(f"{label} fresh lab fails with a reason")

        # (b) the documented fix, through the engine endpoint
        ok, detail = apply_documented_fix(user, sid, engine, steps)
        if not ok:
            stats.fail(f"{label} documented fix", detail)
            return
        stats.ok(f"{label} documented fix applied ({detail})")

        # (c) it must now pass and complete the session
        r = validate(user, sid)
        body = _data(r)
        if r.status_code != 200 or not body.get("passed"):
            stats.fail(f"{label} validate PASS", (str(body.get("output") or body))[:100])
            return
        stats.ok(f"{label} validate PASS")
        lab = LabSession.objects.filter(pk=sid).first()
        if lab is not None and lab.status == "COMPLETED":
            stats.ok(f"{label} session completed")
        else:
            stats.fail(f"{label} session completed", f"status {getattr(lab, 'status', 'missing')}")
    finally:
        hooks.stop(sid, user)


def pick_probe_labs(per_engine: int = 1, tech_filter: set | None = None):
    """[(engine, scenario, steps)] - first active labs per engine whose fix is HTTP-drivable; plus skip reasons."""
    from apps.question_bank.models import Scenario

    picks, skips = [], []
    for name, engine in ENGINES.items():
        fixes = load_fixes(engine)
        if not fixes:
            skips.append((name, "no unit-test fix table importable (tests package missing from this image?)"))
            continue
        chosen = 0
        for slug, raw in fixes.items():
            steps = engine.adapt(raw)
            if isinstance(steps, str):
                continue
            sc = Scenario.objects.filter(slug=slug, is_active=True).select_related("technology").first()
            if sc is None:
                continue
            if tech_filter and (sc.technology.slug if sc.technology_id else "").lower() not in tech_filter:
                continue
            picks.append((engine, sc, steps))
            chosen += 1
            if chosen >= per_engine:
                break
        if not chosen:
            skips.append((name, "no active lab with an HTTP-drivable documented fix"))
    return picks, skips


def probe_graded_fixes(stats, user, hooks: Hooks, per_engine: int | None = None, tech_filter: set | None = None):
    n = per_engine if per_engine is not None else int(os.environ.get("E2E_GRADED_PER_ENGINE", "1") or "1")
    picks, skips = pick_probe_labs(n, tech_filter)
    print(f"\n### Graded labs: documented fix through the production validate API ({len(picks)} labs) ###")
    for name, why in ([] if tech_filter else skips):
        stats.skip(f"[{name}] graded fix probe", why)
    for engine, sc, steps in picks:
        grant = hooks.extra.get("grant")
        if grant:
            grant(user, sc)
        try:
            probe_one_graded(stats, user, sc, engine, steps, hooks)
        except Exception as exc:  # noqa: BLE001
            stats.fail(f"[{engine.key}/{sc.slug}] graded probe exception", str(exc)[:120])
    return len(picks)


# ---------------------------------------------------------------------------
# 2. Retired labs must not be startable
# ---------------------------------------------------------------------------
def probe_retired_not_startable(stats, user, sample: int | None = None):
    from apps.question_bank.models import Scenario

    n = sample if sample is not None else int(os.environ.get("E2E_RETIRED_SAMPLE", "40") or "40")
    retired = Scenario.objects.filter(is_active=False).select_related("technology")
    total = retired.count()
    print(f"\n### Retired labs are not startable ({total} inactive in the database) ###")
    if total == 0:
        stats.skip("retired labs not startable", "no inactive scenarios in this database (retirements not seeded?)")
        return
    # spread across technologies, deterministic
    by_tech: dict[str, list] = {}
    for sc in retired.order_by("technology__slug", "slug"):
        by_tech.setdefault(sc.technology.slug if sc.technology_id else "?", []).append(sc)
    picks, i = [], 0
    while len(picks) < n and any(by_tech.values()):
        for tech in sorted(by_tech):
            if by_tech[tech] and len(picks) < n:
                picks.append(by_tech[tech].pop(0))
        i += 1
    bad = 0
    for sc in picks:
        label = f"[{sc.technology.slug if sc.technology_id else '?'}/{sc.slug}]"
        reset_throttle(user)
        r = call(user, "POST", f"/api/labs/{sc.id}/start/")
        d = call(user, "GET", f"/api/scenarios/{sc.slug}/")
        if sc.is_practice:
            # Openable by design, but its retired grader must never produce a pass.
            sid = (r.data or {}).get("id") if r.status_code < 300 else None
            v = call(user, "POST", f"/api/labs/{sid}/validate/") if sid else None
            if sid:
                call(user, "POST", f"/api/labs/{sid}/stop/")
            if v is not None and v.status_code == 200 and v.data.get("passed") is False and v.data.get("practice"):
                continue
            bad += 1
            stats.fail(f"{label} practice lab did not refuse grading", f"start={r.status_code} check={getattr(v, 'data', None)}")
            continue
        if r.status_code in (400, 404) and d.status_code == 404:
            continue
        bad += 1
        stats.fail(f"{label} retired lab is reachable", f"start={r.status_code} detail={d.status_code}")
    if not bad:
        stats.ok(f"retired labs: {len(picks)} sampled across {len(by_tech)} technologies are either unreachable or unscored practice")
    # the public catalog must not list any inactive lab
    r = call(user, "GET", "/api/scenarios/?page_size=500")
    body = r.data if hasattr(r, "data") else {}
    items = body if isinstance(body, list) else (body.get("results") or [])
    leaked = [s.get("slug") for s in items if s.get("is_active") is False]
    if r.status_code == 200 and not leaked:
        stats.ok("retired labs: none appear in the public scenario catalog")
    else:
        stats.fail("retired labs in public catalog", f"status={r.status_code} leaked={leaked[:5]}")


# ---------------------------------------------------------------------------
# 3. Sandbox grading path (code-exec container / launcher + stdin staging)
# ---------------------------------------------------------------------------
def probe_sandbox_grading(stats, user, hooks: Hooks, languages=("python", "java", "javascript", "nodejs", "react", "html")):
    from apps.question_bank.models import Scenario

    print("\n### Code sandbox grading through /api/labs/<sid>/code-validate/ ###")
    try:
        import coding_lab_audit as audit  # scripts/coding_lab_audit.py (reference solutions live outside the YAML)
    except Exception as exc:
        stats.skip("sandbox grading", f"reference solutions not importable: {exc.__class__.__name__}")
        return
    done = set()
    for tech in languages:
        found = None
        for sc in Scenario.objects.filter(is_active=True, coding_mode=True, technology__slug=tech).order_by("slug")[:60]:
            spec = sc.coding_spec or {}
            if spec.get("kind") == "prompt" or not (spec.get("hidden_tests") or spec.get("visible_tests")):
                continue
            ref = audit.reference_for(sc.slug, tech, spec)
            if ref:
                found = (sc, spec, ref)
                break
        if not found:
            stats.skip(f"[{tech}] sandbox grading", "no active coding lab with a registered reference solution")
            continue
        sc, spec, ref = found
        label = f"[{tech}/{sc.slug}]"
        starter = audit.starter_files(spec)
        grant = hooks.extra.get("grant")
        if grant:
            grant(user, sc)
        reset_throttle(user)
        sid = hooks.start(user, sc)
        if not sid:
            stats.fail(f"{label} sandbox start", "lab did not reach RUNNING")
            continue
        try:
            reset_throttle(user)
            r = call(user, "POST", f"/api/labs/{sid}/code-validate/", {"files": starter, "language": spec.get("language") or tech})
            body = _data(r)
            if r.status_code != 200 or body.get("passed") or body.get("needs_review"):
                stats.fail(f"{label} starter must fail in the sandbox", f"HTTP {r.status_code} passed={body.get('passed')} "
                           f"review={body.get('needs_review')} {str(body.get('message') or body.get('error'))[:80]}")
                continue
            stats.ok(f"{label} untouched starter fails in the sandbox")
            reset_throttle(user)
            r = call(user, "POST", f"/api/labs/{sid}/code-validate/", {"files": ref, "language": spec.get("language") or tech})
            body = _data(r)
            if r.status_code == 200 and body.get("passed"):
                stats.ok(f"{label} reference solution passes in the sandbox")
                done.add(tech)
            else:
                stats.fail(f"{label} reference solution must pass in the sandbox",
                           f"HTTP {r.status_code} {str(body.get('message') or body.get('error') or body)[:120]} "
                           "(sandbox unreachable/failing closed?)")
        finally:
            hooks.stop(sid, user)
    return done


# ---------------------------------------------------------------------------
# 4. Wireshark / Nmap check lockout
# ---------------------------------------------------------------------------
def probe_check_lockout(stats, user, hooks: Hooks, technology="nmap"):
    from apps.labs import check_guard
    from apps.question_bank.models import Scenario

    print(f"\n### Per-session check lockout ({technology}) ###")
    sc = Scenario.objects.filter(is_active=True, technology__slug=technology).select_related("technology").order_by("slug").first()
    if sc is None:
        stats.skip(f"[{technology}] check lockout", "no active lab")
        return
    grant = hooks.extra.get("grant")
    if grant:
        grant(user, sc)
    reset_throttle(user)
    sid = hooks.start(user, sc)
    if not sid:
        stats.fail(f"[{technology}/{sc.slug}] lockout start", "lab did not reach RUNNING")
        return
    label = f"[{technology}/{sc.slug}]"
    try:
        codes = []
        for _ in range(check_guard.FREE_FAILS + 3):
            r = validate(user, sid)
            locked = r.status_code == 429 and _data(r).get("error_code") == "check_cooldown"
            codes.append(r.status_code if not locked else "locked")
            if r.status_code == 429 and not locked:
                stats.fail(f"{label} check lockout", "429 came from the request throttle, not the check guard")
                return
            if locked:
                break
        first_429 = codes.index("locked") + 1 if "locked" in codes else None
        free = check_guard.FREE_FAILS
        if first_429 is None:
            stats.fail(f"{label} check lockout", f"no 429 after {len(codes)} failed checks (guard not effective; cache backend?)")
        elif first_429 <= free:
            stats.fail(f"{label} check lockout", f"locked after only {first_429 - 1} failures (free allowance is {free})")
        else:
            stats.ok(f"{label} checks refused with 429 on call {first_429} (after {free} free failures + 1 starting the lock)")
        if first_429 is not None and any(c not in (200, "locked") for c in codes):
            stats.fail(f"{label} lockout responses", f"unexpected codes {sorted(set(codes))}")
    finally:
        hooks.stop(sid, user)
        try:
            from django.core.cache import cache
            for k in check_guard._keys(sid):
                cache.delete(k)
        except Exception:
            pass
