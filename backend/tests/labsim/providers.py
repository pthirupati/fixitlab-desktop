"""Where the lab harness gets each lab's documented solution from.

Nothing here re-states a fix that already exists: engine labs reuse the recipes in the per-technology unit tests (and in the
engines' own FIXES tables), coding labs reuse the reference solutions their authoring scripts were verified against. Only labs
that had no reference anywhere are written out in ``academy_refs.py``.

``collect(scenarios)`` returns ``{slug: Solution}``.
"""
from __future__ import annotations

import importlib
import re
import sys
import unittest
from unittest import mock
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT / "scripts"), str(ROOT / "scripts" / "coding_gen"), str(ROOT / "backend")):
    if _p not in sys.path:
        sys.path.append(_p)


@dataclass
class Solution:
    kind: str                       # "engine" | "terminal" | "code" | "prompt" | "cross"
    source: str                     # module the recipe comes from
    console: str = ""               # engine URL segment ("" = vmware), for kind == "engine"
    apply: Callable | None = None   # engine: apply(sid)
    data: Any = None                # code: {path: content}; terminal: [lines] or lab object; prompt: {exercise: text}
    starter: Any = None             # set by the harness while it checks the untouched lab

    def apply_terminal(self, runner, sid):
        """Type the documented commands into the lab terminal."""
        kind, value = self.data
        if kind == "linux":
            lines = lambda: _linux_lines(value, sid)
        elif callable(value):
            lines = lambda: value(sid)
        else:
            lines = value
        out = runner.terminal(sid, lines)
        self.transcript = out[1:]


def _linux_lines(lab, sid):
    from apps.labs.models import LabSession
    from apps.labs.provisioner.simulation import linux_script_labs as S
    from apps.labs.provisioner.simulation.shell import get_sim_session
    if lab.script:                                            # the learner rewrites the script; do it with a heredoc
        spec = lab.script
        return [f"cat > {S.LAB_DIR}/{spec.script} <<'FXL_EOF'\n{spec.solution.rstrip(chr(10))}\nFXL_EOF"]
    if not lab.fix_fn:
        return list(lab.fix)
    session = LabSession.objects.get(pk=sid)
    entry = get_sim_session(sid) or get_sim_session(session.container_id)
    return list(lab.fix_fn((entry.get("state") or entry)["engine"].shell.state))


def _mod(name):
    return importlib.import_module(name)


def _helper(module, *attrs):
    """An instance of the test class in ``module`` that drives labs, without running its setUp (which clears the cache)."""
    for obj in vars(module).values():
        if isinstance(obj, type) and issubclass(obj, unittest.TestCase) and all(hasattr(obj, a) for a in attrs):
            names = [n for n in dir(obj) if n.startswith("test")]
            if names:
                return obj(names[0])
    raise LookupError(f"{module.__name__}: no test class with {attrs}")


def _bind(cls, slug, sid, login=False):
    """A test module's ``_Lab`` driver attached to the live session instead of a new one."""
    lab = cls.__new__(cls)
    lab.slug, lab.sid = slug, sid
    if login:
        lab.act("login")
    return lab


def _settle(lab):
    """Let simulated jobs finish (the recipes' own ``done()`` does this before reading a verdict)."""
    if hasattr(lab, "settle"):
        lab.settle()


def _run_lab(fix, lab):
    fix(lab)
    _settle(lab)


def _topic_fault_recipes():
    """Reference steps of the topic faults that are parts of combined-ticket labs (infra_fault_kit)."""
    kit = _mod("apps.vmware_sim.infra_fault_kit")
    for engine in ("netapp", "dellemc", "commvault", "datacenter"):
        sim = _mod(f"apps.vmware_sim.{engine}_engine")
        for key, f in kit.load(engine).items():
            yield key, engine, "infra_fault_kit", (lambda s, f: lambda sid: kit.solve(s, sid, f))(sim, f)


def _ai_hall_recipes():
    """The walkable AI datacenter hall labs: the reference route lives with their tests. The hall runs on a clock
    (vendor shipping, burn-in), so the route moves a patched one forward instead of sleeping."""
    def apply(sid, slug):
        hall = _mod("apps.vmware_sim.datacenter_ai_hall")
        hall_tests = _mod("tests.test_datacenter_ai_hall_business")
        case = hall_tests.GradedHallLabTests("test_gpu_rma")
        case.sid, case.clock = sid, hall.now()
        with mock.patch.object(hall, "now", lambda: case.clock):
            case.solve(slug)

    for slug in _mod("tests.test_datacenter_ai_hall_business").LABS:
        yield slug, "datacenter", "tests.test_datacenter_ai_hall_business", (lambda s: lambda sid: apply(sid, s))(slug)


def _engine_recipes():
    """Yield (slug, console, source, apply(sid))."""
    def table(mod, attr, console, make):
        m = _mod(mod)
        for slug, steps in getattr(m, attr).items():
            yield slug, console, mod, make(m, slug, steps)

    def run_steps(*attrs):
        def make(m, slug, steps):
            return lambda sid: _helper(m, *attrs).run_steps(sid, steps)
        return make

    yield from table("tests.test_aws_labs", "FIX", "aws", run_steps("run_steps", "settle"))
    yield from table("tests.test_awx_labs", "FIX", "awx", run_steps("run_steps", "act"))
    yield from table("tests.test_awx_labs_w2", "FIX", "awx",
                     lambda m, s, st: lambda sid: [_helper(m, "act", "start").act(sid, *x) for x in st])

    def azure(m, slug, _):
        return lambda sid: _helper(m, "fix", "eng").fix(sid, slug)
    yield from table("tests.test_azure_labs", "FIX", "azure", azure)
    for mod in ("tests.test_baremetal_labs", "tests.test_baremetal_ops_labs"):
        yield from table(mod, "FIX", "baremetal",
                         lambda m, s, st: lambda sid: [_helper(m, "act", "start").act(sid, a, p) for a, p in st])
    yield from table("tests.test_datacenter_labs_hw", "FIX", "datacenter", run_steps("run_steps"))

    def bm_gpu(m, slug, steps):
        def apply(sid):
            driver = m.BaremetalGpuLabTests()
            for action, payload in [("login", {}), *steps]:
                driver.act(sid, action, payload)
        return apply
    yield from table("tests.test_baremetal_gpu_labs", "FIX", "baremetal", bm_gpu)

    yield from _topic_fault_recipes()
    yield from _ai_hall_recipes()

    cross = _mod("tests.test_crosstech_labs")
    for slug, sides in [*cross.FIX.items(), *cross.HW_FIX.items()]:
        yield slug, "cross", "tests.test_crosstech_labs", sides

    fleet = _mod("tests.test_fleet_labs")

    def fleet_solve(steps):
        def apply(sid):
            for action, payload in steps:
                fleet.FleetDriver().act(sid, action, payload)
        return apply
    for table_, console in ((fleet.FIX, "baremetal"), (fleet.POWER_FIX, "datacenter")):
        for slug, steps in table_.items():
            yield slug, console, "tests.test_fleet_labs", fleet_solve(steps)
    yield from table("tests.test_datacenter_labs_net", "FIXES", "datacenter",
                     lambda m, s, st: lambda sid: _helper(m, "run_steps").run_steps(sid, st, must_ok=False))
    yield from table("tests.test_datacenter_labs_facility", "FIX", "datacenter",
                     lambda m, s, st: lambda sid: _helper(m, "_run")._run(sid, st))
    yield from table("tests.test_datacenter_labs_parts", "FIXES", "datacenter",
                     lambda m, s, st: lambda sid: m.run_steps(sid, st))
    yield from table("tests.test_dcgpu", "FIXES", "datacenter", lambda m, s, st: lambda sid: m.play(sid, st))
    yield from table("tests.test_dcgpu_site", "FIXES", "datacenter", lambda m, s, st: lambda sid: m.play(sid, st))

    def dc_support(sid, slug):
        m = _mod("tests.test_dc_support")
        base = _helper(m, "st", "srv", "act")
        for action, payload in m.Fixes(base, sid).fix(slug):
            base.act(sid, action, payload)
    for slug in _mod("tests.test_dc_support").SLUGS:
        yield slug, "datacenter", "tests.test_dc_support", (lambda s: lambda sid: dc_support(sid, s))(slug)

    def gcp(m, slug, steps):
        def apply(sid):
            helper = _helper(m, "run_steps", "settle")
            helper.run_steps(sid, steps)
            helper.settle(sid)
        return apply
    yield from table("tests.test_gcp_labs", "FIX", "gcp", gcp)
    def gcp2(m, slug, steps):
        def apply(sid):
            helper = _helper(m, "run_steps", "fail_msg")
            helper.run_steps(sid, steps)
            helper.settle(sid)
        return apply
    yield from table("tests.test_gcp_labs_wave2", "FIX2", "gcp", gcp2)
    for mod in ("tests.test_k8s_labs", "tests.test_k8s_labs_w2", "tests.test_k8s_labs_ai", "tests.test_k8s_labs_ai2", "tests.test_k8s_labs_gaps", "tests.test_k8s_labs_gpu2", "tests.test_k8s_labs_kubeadm", "tests.test_k8s_hami", "tests.test_k8s_managed", "tests.test_k8s_security", "tests.test_k8s_labs_api", "tests.test_k8s_labs_delivery"):
        yield from table(mod, "FIX", "k8s", lambda m, s, st: lambda sid: _helper(m, "run_cmds").run_cmds(sid, st))
    pc = _mod("tests.test_practice_containers")
    for slug in pc.DOCKER_FIX:
        yield slug, "docker", "tests.test_practice_containers", (
            lambda s: lambda sid: pc._Docker("start").do(sid, pc.DOCKER_FIX[s]))(slug)
    for slug in pc.K8S_FIX:
        yield slug, "k8s", "tests.test_practice_containers", (lambda s: lambda sid: pc._K8s("run_cmds").run_cmds(sid, pc.K8S_FIX[s]))(slug)
    for slug in pc.MESH_FIX:
        yield slug, "mesh", "tests.test_practice_containers", (lambda s: lambda sid: pc._Mesh("run_fix").run_fix(sid, pc.MESH_FIX[s]))(slug)
    for slug in pc.OTEL_FIX:
        yield slug, "otel", "tests.test_practice_containers", (lambda s: lambda sid: pc._Otel("run_fix").run_fix(sid, pc.OTEL_FIX[s]))(slug)
    def secret_mount(sid):
        de = _mod("apps.vmware_sim.docker_engine")
        target = {"container": de.LEAKED_SECRET_CONTAINER}
        steps = [("mount_secret", {**target, "secret": de.LEAKED_SECRET_NAME}),
                 ("unset_env", {**target, "key": de.LEAKED_SECRET_ENV}), ("unset_env", {**target, "key": "DATABASE_URL"})]
        for action, payload in steps:
            res = de.apply_action(sid, action, payload)
            assert res.get("ok"), (action, res)
    yield "docker-secrets-in-env", "docker", "tests.labsim.providers", secret_mount
    for table_ in (pc.PROM_FIX, pc.GRAF_FIX):
        for slug in table_:
            yield slug, "monitoring", "tests.test_practice_containers", (
                lambda t, s: lambda sid: pc.monitoring_fix(_bind(_mod("tests.monitoring_lab_helpers").Lab, s, sid), t[s]))(table_, slug)
    for mod in ("tests.test_docker_labs", "tests.test_docker_labs_w2"):
        yield from table(mod, "FIX", "docker", lambda m, s, st: lambda sid: _helper(m, "do", "start").do(sid, st))
    for mod in ("tests.test_terraform_labs", "tests.test_terraform_labs_w2"):
        yield from table(mod, "FIX", "terraform", lambda m, s, st: lambda sid: _helper(m, "do", "files").do(sid, st))
    for mod in ("tests.test_netlab_labs", "tests.netlab_fixtures"):
        yield from table(mod, "FIX", "netlab",
                         lambda m, s, st: lambda sid: _helper(_mod("tests.test_netlab_labs"), "do", "start").do(sid, st))
    yield from table("tests.test_practice_network", "FIX_NET", "netlab",
                     lambda m, s, st: lambda sid: _helper(_mod("tests.test_netlab_labs"), "do", "start").do(sid, st))
    yield from table("tests.test_practice_network", "FIX_NMAP", "nmap",
                     lambda m, s, st: lambda sid: _helper(_mod("tests.test_nmap_labs"), "solve").solve(sid, s, st))
    yield from table("tests.test_nmap_labs", "FIX", "nmap", lambda m, s, st: lambda sid: _helper(m, "solve").solve(sid, s))
    for mod in ("tests.test_soc_labs", "tests.test_soc_labs_more"):
        yield from table(mod, "FIX", "soc", lambda m, s, st: lambda sid: _helper(m, "solve").solve(sid, s))
    yield from table("tests.test_openstack_labs", "FIXES", "openstack",
                     lambda m, s, st: lambda sid: _helper(m, "fix", "cli").fix(sid, s))
    yield from table("tests.test_practice_network", "FIX_WIN", "windows",
                     lambda m, s, st: lambda sid: _helper(_mod("tests.test_windows_labs"), "fix", "ps").fix(sid, s, st))
    for mod in ("tests.test_windows_labs", "tests.test_windows_labs_ops"):
        yield from table(mod, "FIXES", "windows", lambda m, s, st: lambda sid: _helper(m, "fix", "ps").fix(sid, s))

    # storage, backup and vSphere drivers: the recipes are functions of a small lab object
    for mod, console, login, attr in (
        ("tests.test_netapp_labs", "netapp", True, "FIXES"),
        ("tests.test_netapp_tasks", "netapp", True, "ALL_FIXES"),
        ("tests.test_dellemc_labs", "dellemc", True, "FIXES"),
        ("tests.test_commvault_labs", "commvault", True, "FIXES"),
        ("tests.test_commvault_ops_labs", "commvault", True, "FIXES"),
        ("tests.test_vmware_lab_dispatch", "", False, "FIXES"),
    ):
        m = _mod(mod)
        cls_mod = {"tests.test_netapp_tasks": "tests.test_netapp_labs",
                   "tests.test_vmware_lab_dispatch": "tests.test_vmware_labs"}.get(mod, mod)
        for slug, fix in getattr(m, attr).items():
            yield slug, console, mod, (lambda c, f, s, lg: lambda sid: _run_lab(f, _bind(_mod(c)._Lab, s, sid, lg)))(cls_mod, fix, slug, login)

    sb = _mod("tests.test_storage_boot_labs")
    for attr, console, cls_mod in (("NA", "netapp", "tests.test_netapp_labs"), ("DE", "dellemc", "tests.test_dellemc_labs")):
        for slug, fix in getattr(sb, attr).items():
            yield slug, console, "tests.test_storage_boot_labs", (
                lambda c, f, s, after: lambda sid: (lambda lab: (f(lab), after and after(lab)))(_bind(_mod(c)._Lab, s, sid, True)))(
                    cls_mod, fix, slug, sb._mount if attr == "NA" else None)

    mh = _mod("tests.monitoring_lab_helpers")
    for mod in ("tests.test_monitoring_labs_graf", "tests.test_monitoring_labs_graf2",
                "tests.test_monitoring_labs_prom", "tests.test_monitoring_labs_prom2"):
        for slug, fix in _mod(mod).FIXES.items():
            yield slug, "monitoring", mod, (lambda f, s: lambda sid: f(_bind(mh.Lab, s, sid)))(fix, slug)

    for mod in ("tests.test_commvault_vmware_fabric",):
        m = _mod(mod)
        for slug, fix in getattr(m, "VMWARE_FIXES", {}).items():
            yield slug, "commvault", mod, (lambda f, s: lambda sid: _run_lab(f, _bind(_mod("tests.test_commvault_labs")._Lab, s, sid, True)))(fix, slug)

    ps = _mod("tests.test_peoplesoft_labs")
    for slug, keys in ps.COMPOSED.items():
        yield slug, "peoplesoft", "tests.test_peoplesoft_labs", (
            lambda k: lambda sid: ps._run_steps(sid, ps.pc.reference(ps.pspr.POOL, k)))(keys)
    for slug in ps.SOL:
        yield slug, "peoplesoft", "tests.test_peoplesoft_labs", (lambda s: lambda sid: ps._run_steps(sid, ps._steps(sid, s)))(slug)

    s1 = _mod("tests.test_secops_labs")
    for slug in s1.ALL_REF:
        yield slug, "secops", "tests.test_secops_labs", (lambda s: lambda sid: s1.apply_reference(sid, s))(slug)
    s2 = _mod("tests.test_secops_labs_more")
    for slug in s2.NEW:
        yield slug, "secops", "tests.test_secops_labs_more", (lambda s: lambda sid: s2.apply_reference(sid, s))(slug)

    pdso = _mod("apps.vmware_sim.practice_dso_labs")

    def pdso_solve(sid, slug):
        eng = _mod("apps.vmware_sim.secops_engine")
        eng.get_state(sid, slug)
        res = eng.apply_action(sid, "save_files", {"files": pdso.reference_files(slug)})
        assert res.get("ok"), res
    for slug in pdso.SLUGS:
        yield slug, "secops", "apps.vmware_sim.practice_dso_labs", (lambda s: lambda sid: pdso_solve(sid, s))(slug)

    pjava = _mod("apps.vmware_sim.practice_java_labs")

    def pjava_solve(sid, slug):
        eng = _mod("apps.vmware_sim.secops_engine")
        eng.get_state(sid, slug)
        ref = pjava.ALL[slug].reference()
        res = eng.apply_action(sid, "save_files", {"files": {p: c for p, c in ref.items() if c is not None}})
        assert res.get("ok"), res
        for path in (p for p, c in ref.items() if c is None):
            res = eng.apply_action(sid, "delete_file", {"path": path})
            assert res.get("ok"), res
    for slug in pjava.SLUGS:
        yield slug, "secops", "apps.vmware_sim.practice_java_labs", (lambda s: lambda sid: pjava_solve(sid, s))(slug)

    cyr = _mod("tests.test_secrange_labs")

    def range_solve(sid, slug):
        _mod("apps.vmware_sim.secops_engine").get_state(sid, slug)
        cyr.apply_fix(sid, slug)
    for slug in cyr.SPECS:
        yield slug, "secops", "apps.vmware_sim.secrange_labs", (lambda s: lambda sid: range_solve(sid, s))(slug)

    ws = _mod("tests.test_wireshark_labs")

    def wireshark(sid, slug):
        we = _mod("apps.vmware_sim.wireshark_engine")
        for action, payload in ws.solve(slug):
            res = we.apply_action(sid, action, payload)
            assert res.get("ok"), (action, payload, res)
    for slug in ws.SLUGS:
        yield slug, "wireshark", "tests.test_wireshark_labs", (lambda s: lambda sid: wireshark(sid, s))(slug)

    for slug, steps in _mod("tests.test_practice_network").FIX_WS.items():
        def wireshark_composed(sid, st=steps):
            we = _mod("apps.vmware_sim.wireshark_engine")
            for action, payload in st:
                res = we.apply_action(sid, action, payload)
                assert res.get("ok"), (action, payload, res)
        yield slug, "wireshark", "tests.test_practice_network", wireshark_composed
    mesh = _mod("apps.vmware_sim.mesh_labs")
    mesh.LABS._load()

    def mesh_solve(sid, slug):
        engine = _mod("apps.vmware_sim.mesh_engine")
        state = engine.get_state(sid, slug)
        files = {f["name"]: f["content"] for f in state["files"] if f["editable"]}
        _mod("tests.test_mesh_labs").solve(sid, slug, files)
    for slug in mesh.FIXES:
        yield slug, "mesh", "apps.vmware_sim.mesh_labs", (lambda s: lambda sid: mesh_solve(sid, s))(slug)

    otel = _mod("apps.vmware_sim.otel_labs")
    otel.LABS._load()

    def otel_solve(sid, slug):
        engine = _mod("apps.vmware_sim.otel_engine")
        engine.get_state(sid, slug)
        files = dict(engine._ensure(sid, slug)["state"]["files"])
        fixed = otel.FIXES[slug](dict(files))
        changed = [n for n in fixed if fixed[n] != files.get(n)]
        for name in changed:
            assert engine.apply_action(sid, "edit_file", {"file": name, "content": fixed[name]})["ok"], name
        for name in changed:
            res = engine.apply_action(sid, "apply_file", {"file": name})
            assert res["ok"], (name, res)
    for slug in otel.FIXES:
        yield slug, "otel", "apps.vmware_sim.otel_labs", (lambda s: lambda sid: otel_solve(sid, s))(slug)

    for mod_name in ("tests.test_cicd_labs", "tests.test_cicd_labs_w2", "tests.test_cicd_labs_fixitlab"):
        yield from _cicd_recipes(mod_name)

    cloud = _mod("tests.test_cloud_practice_labs")
    for tech in cloud.TECHS:
        for slug in _mod(f"apps.vmware_sim.{tech}_practice_map").MAP:
            yield slug, tech, f"apps.vmware_sim.{tech}_practice_faults", (lambda t, s: lambda sid: cloud.solve(t, sid, s))(tech, slug)


def _cicd_recipes(mod_name):
    """cicd tests are one class per lab; its ``test_*fix*/pass*`` method that ends in assertPasses() is the documented solve."""
    import inspect
    m = _mod(mod_name)
    base = _mod("tests.test_cicd_labs").LabCase
    for cls in list(vars(m).values()):
        if not (isinstance(cls, type) and issubclass(cls, base) and cls.__dict__.get("slug")):
            continue
        for name, fn in cls.__dict__.items():
            if not name.startswith("test"):
                continue
            src = inspect.getsource(fn)
            if "assertPasses" not in src:
                continue

            def solve(sid, cls=cls, name=name):
                case = cls(name)
                case.sid = sid
                getattr(case, name)()
            yield cls.slug, "cicd", f"{mod_name}.{cls.__name__}.{name}", solve
            break


def _terminal_recipes(scenarios):
    from apps.labs.provisioner.simulation import linux_labs as L
    from apps.labs.provisioner.simulation import linux_script_labs as S

    for slug, lab in L.LABS.items():
        yield slug, "apps.linux_labs", ("linux", lab)
    for source in ("tests.gpu_lab_fixes", "tests.gpu_vendor_fixes", "tests.aiplat_fixes"):
        for slug, lines in _mod(source).FIXES.items():
            yield slug, source, ("lines", lines)
    del S


def _code_recipes(scenarios):
    """Yield (slug, source, {path: content})."""
    def entry(slug, spec=None):
        cs = (scenarios.get(slug) or {}).get("coding_spec") or {}
        return cs.get("entrypoint") or next((f["path"] for f in cs.get("files", []) if not f.get("readonly")), "solution.py")

    def as_files(slug, value):
        return value if isinstance(value, dict) else {entry(slug): value}

    for mod in ("database_specs_sqlite", "database_specs_mysql", "database_specs_pg", "database_specs_database",
                "database_specs_mysql_ops", "database_specs_mysql_ops2", "database_specs_pg_ops", "database_specs_pg_ops2",
                "database_specs_sqlite_ops", "database_specs_database_ops", "database_specs_database_ops2"):
        common = _mod("database_lab_common")
        for lab in _mod(mod).LABS:
            sol = lab["solution"]
            if not isinstance(sol, dict):
                writable = [f["path"] for f in lab["files"] if not f.get("readonly") and f["path"].endswith((".sql", ".py"))]
                sol = {writable[0]: sol} if writable else as_files(lab["slug"], sol)
            yield lab["slug"], mod, sol
        del common

    authoring = _mod("aiml_lab_authoring")
    for mod in ("aiml_labs_ml", "aiml_labs_pe"):
        for slug, spec in _mod(mod).LABS.items():
            yield slug, mod, {"solution.py": authoring.compose_file(spec, "ref")}
    for slug, src in _mod("tests.test_aiml_labs")._EXISTING_REFERENCES.items():
        yield slug, "tests.test_aiml_labs", as_files(slug, src)
    project = _mod("supportbot_lab_author").project_files()
    for spec in _mod("supportbot_labs").LABS:
        yield spec["slug"], "supportbot_labs", dict(project)

    fde = _mod("fde_common")
    for lab in fde.load():
        yield lab["slug"], "fde_common", {lab["edit"]: lab["solution"]}

    # academy data-science / sqlite packs: slug = academy-<tech>-NNN-<domain>-<topic>[-cycle]
    for tech, module, key in (("data-science", "data_science_academy_catalog", "reference"),
                              ("sqlite", "sqlite_academy_catalog", "solution")):
        cat = _mod(module)
        for slug in scenarios:
            m = re.match(rf"academy-{tech}-\d{{3}}-(\w+)-(.+?)(?:-(\d+))?$", slug)
            if m:
                spec = cat.catalog(f"{m.group(1)}-{m.group(2)}", int(m.group(3) or 1))
                if spec:
                    yield slug, module, as_files(slug, spec[key])
    fix = _mod("data_science_fix_catalog")
    generic = sorted((s for s in scenarios if re.fullmatch(r"data-science-lab-\d+", s)), key=lambda s: int(s.rsplit("-", 1)[1]))
    index = {s: i for i, s in enumerate(generic)}
    for slug in scenarios:
        if slug in fix.NAMED or slug in index:
            yield slug, "data_science_fix_catalog", as_files(slug, fix.build(slug, index.get(slug))["reference"])


def collect(scenarios: dict) -> dict:
    out: dict = {}
    audit = _mod("coding_lab_audit")                 # generator banks + academy / html references
    for slug, data in scenarios.items():
        spec = data.get("coding_spec") or {}
        if data.get("coding_mode") and spec.get("kind") != "prompt":
            files = audit.reference_for(slug, data["_tech"], spec)
            if files:
                out[slug] = Solution("code", "coding_lab_audit", data=files)
    for slug, console, source, apply in _engine_recipes():
        if console == "cross":          # one ticket, several tools: `apply` is {side: steps}
            out[slug] = Solution("cross", source, data=apply)
        else:
            out[slug] = Solution("engine", source, console=console, apply=apply)
    for slug, source, data in _terminal_recipes(scenarios):
        out[slug] = Solution("terminal", source, data=data)
    for slug, source, files in _code_recipes(scenarios):
        out[slug] = Solution("code", source, data=files)
    own = _mod("build_coding_labs")                  # one task per lab, authored in scripts/coding_specs
    for tech in own.techs():
        for lab in own.load(tech):
            if lab["slug"] in scenarios:
                out[lab["slug"]] = Solution("code", "coding_specs", data=own.reference_files(tech, lab))
    from . import extra, gui, recipes
    out.update(extra.solutions(scenarios))
    for slug, solution in gui.solutions().items():
        out.setdefault(slug, solution)
    for slug in [*recipes.LINES, *recipes.VMWARE]:
        if slug not in out:
            lines = recipes.lines_for(slug)
            out[slug] = Solution("terminal", "labsim.marker-only" if slug in recipes.MARKER_ONLY else "labsim.recipes",
                                 data=("lines", (lambda f: lambda sid: f(sid))(lines) if callable(lines) else lines))
    for slug, data in scenarios.items():                     # last resort: type the lab's own written commands
        if slug not in out and not data.get("coding_mode") and extra.documented_commands(data):
            out[slug] = Solution("terminal", "scenario.yaml solution.commands_run",
                                 data=("lines", extra.service_repair(extra.documented_commands(data))))
    _composite_recipes(scenarios, out)
    return {s: v for s, v in out.items() if s in scenarios}


def _composite_recipes(scenarios: dict, out: dict) -> None:
    """Two-ticket labs (scripts/practice_infra_authoring.py): the reference is both parts' references, in order."""
    import json

    import practice_infra_lib as lib
    path = ROOT / "backend" / "apps" / "vmware_sim" / "practice_composites.json"
    for slug, entry in (json.loads(path.read_text()) if path.exists() else {}).items():
        if slug not in scenarios:
            continue
        parts = entry["parts"]
        if entry["engine"] == "bm_modules":
            out[slug] = Solution("engine", "practice_composites", console="baremetal", apply=_bm_steps(parts))
            continue
        if any(p.startswith("t:") for p in parts) and entry["engine"] == "gpu":
            from apps.vmware_sim import gpu_topics
            out.update({p: Solution("terminal", "gpu_topics", data=("lines", gpu_topics.solution(p[2:])))
                        for p in parts if p.startswith("t:")})
        if entry["engine"] == "code" and any(p.startswith("topic:") for p in parts):   # scripts/practice_topic_authoring.py
            import practice_topic_authoring as topic
            out[slug] = Solution("code", "practice_topic", data=topic.reference(entry, scenarios, out))
            continue
        if any(p not in out for p in parts):
            continue
        if entry["engine"] == "code":
            infos = [lib.part_info(scenarios[p], out[p].data) for p in parts]
            out[slug] = Solution("code", "practice_composites", data=lib.compose(*infos)[1])
        elif out[parts[0]].kind == "terminal":
            out[slug] = Solution("terminal", "practice_composites", data=("lines", [x for p in parts for x in out[p].data[1]]))
        else:
            def apply(sid, fns=[out[p].apply for p in parts]):
                for fn in fns:
                    fn(sid)
            out[slug] = Solution("engine", "practice_composites", console=out[parts[0]].console, apply=apply)


def _bm_steps(parts):
    def apply(sid):
        from apps.vmware_sim import baremetal_engine as bm, baremetal_labs_modules as modules
        for action, payload in modules.steps(parts):
            if action == "__wait__":
                entry = bm._load(sid)
                bm._tick(entry["state"], now=bm._now() + 10_000, session_id=sid)
                bm._save(sid, entry)
                continue
            res = bm.apply_action(sid, action, payload)
            assert res.get("ok"), (action, payload, res)
    return apply
