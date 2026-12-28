"""Engagement 4, Cascade Clinics: an air-gapped, on-premises document extraction service."""
from fde_common import add

ENG = "Cascade Clinics"

# ---------------------------------------------------------------------------------------------- 13. offline bundle
_BUNDLE_STARTER = '''
"""Verify an offline release bundle before anything is installed.

verify(manifest, files) -> {"ok": bool, "errors": [sorted strings], "install_order": [component names]}
    manifest = {"components": [{"name", "path", "sha256", "version", "requires": {name: minimum_version}}]}
    files    = {path: bytes}, everything found on the transfer drive
    errors:
        "missing:<path>"           listed file is not on the drive
        "tampered:<path>"          its SHA-256 differs from the manifest
        "unlisted:<path>"          a file on the drive that the manifest does not list
        "unknown_dep:<name>-><dep>"  requires something that is not in the bundle
        "version:<name>-><dep>"    the bundled dep is older than required (versions are dotted numbers: 1.10 > 1.9)
        "cycle"                    components require each other
    install_order lists every component after everything it requires, choosing alphabetically among those that are ready.
    It is empty whenever there is any error.
"""
import hashlib


def verify(manifest, files):
    names = [c["name"] for c in manifest["components"]]
    return {"ok": True, "errors": [], "install_order": names}
'''

_BUNDLE_SOLUTION = '''
import hashlib


def _v(text):
    return tuple(int(p) for p in text.split("."))


def verify(manifest, files):
    parts = {c["name"]: c for c in manifest["components"]}
    errors = []
    for c in parts.values():
        if c["path"] not in files:
            errors.append("missing:" + c["path"])
        elif hashlib.sha256(files[c["path"]]).hexdigest() != c["sha256"]:
            errors.append("tampered:" + c["path"])
        for dep, minimum in c.get("requires", {}).items():
            if dep not in parts:
                errors.append("unknown_dep:%s->%s" % (c["name"], dep))
            elif _v(parts[dep]["version"]) < _v(minimum):
                errors.append("version:%s->%s" % (c["name"], dep))
    listed = {c["path"] for c in parts.values()}
    errors += ["unlisted:" + p for p in files if p not in listed]
    order, done = [], set()
    waiting = {n: {d for d in c.get("requires", {}) if d in parts} for n, c in parts.items()}
    while waiting:
        ready = sorted(n for n, deps in waiting.items() if deps <= done)
        if not ready:
            errors.append("cycle")
            break
        order.append(ready[0])
        done.add(ready[0])
        del waiting[ready[0]]
    return {"ok": not errors, "errors": sorted(errors), "install_order": [] if errors else order}
'''

add(
    slug="fde-airgap-bundle-clinic", engagement=ENG, stage="Provisioning", language="python",
    title="Verify the release bundle before it enters the clinic network",
    difficulty="medium", minutes=35, xp=240,
    summary="Check integrity, completeness, version compatibility and install order of an offline bundle.",
    ticket="Cascade's network has no internet. Releases arrive on a drive, and last month a half-copied file and an old runtime "
           "were installed before anyone noticed. Write the check that runs before installation.",
    objectives=["Detect missing, altered and unexpected files",
                "Check minimum versions numerically",
                "Produce a dependency-safe install order, and none at all when something is wrong"],
    edit="solution.py",
    files={"solution.py": _BUNDLE_STARTER},
    prelude="""
        import hashlib
        def bundle(spec):
            files, comps = {}, []
            for name, version, requires in spec:
                path = name + ".tar"
                files[path] = (name + " " + version).encode()
                comps.append({"name": name, "path": path, "sha256": hashlib.sha256(files[path]).hexdigest(),
                              "version": version, "requires": requires})
            return {"components": comps}, files
        GOOD = [("extractor", "2.4", {"runtime": "1.9", "models": "3.0"}), ("models", "3.0", {"runtime": "1.2"}),
                ("runtime", "1.10", {}), ("dashboard", "1.0", {"extractor": "2.0"})]
    """,
    visible=[("a complete bundle installs dependencies first", """
        out = verify(*bundle(GOOD))
        assert out == {"ok": True, "errors": [], "install_order": ["runtime", "models", "extractor", "dashboard"]}, out
    """)],
    hidden=[
        ("altered, missing and extra files are named", """
            manifest, files = bundle(GOOD)
            files["models.tar"] = b"truncated"
            del files["runtime.tar"]
            files["notes.sh"] = b"echo"
            out = verify(manifest, files)
            assert out == {"ok": False, "errors": ["missing:runtime.tar", "tampered:models.tar", "unlisted:notes.sh"], "install_order": []}, out
        """),
        ("versions compare as numbers", """
            out = verify(*bundle([("a", "1.0", {"b": "1.10"}), ("b", "1.9", {})]))
            assert out["errors"] == ["version:a->b"] and out["install_order"] == [], out
            assert verify(*bundle([("a", "1.0", {"b": "1.9"}), ("b", "1.10", {})]))["ok"]
        """),
        ("unknown dependencies and cycles are refused", """
            out = verify(*bundle([("a", "1.0", {"ghost": "1.0"})]))
            assert out["errors"] == ["unknown_dep:a->ghost"] and out["install_order"] == [], out
            out = verify(*bundle([("a", "1.0", {"b": "1.0"}), ("b", "1.0", {"a": "1.0"}), ("c", "1.0", {})]))
            assert out["errors"] == ["cycle"] and out["install_order"] == [], out
        """),
        ("independent components install alphabetically", """
            out = verify(*bundle([("zeta", "1", {}), ("alpha", "1", {}), ("mid", "1", {"zeta": "1"})]))
            assert out["install_order"] == ["alpha", "zeta", "mid"], out
        """),
    ],
    hints=[
        (0, "solution.py approves everything. Start with hashlib.sha256(files[path]).hexdigest() for each listed path."),
        (10, "Look in both directions: listed files that are absent, and files on the drive that nothing lists."),
        (25, "Compare versions as tuples of integers; as text, '1.10' sorts before '1.9'."),
        (40, "Install order is a topological sort: repeatedly take the alphabetically first component whose requirements are already placed."),
        (60, "If no component is ready while some are waiting, that is the cycle. Return an empty order whenever errors is non-empty."),
    ],
    solution=_BUNDLE_SOLUTION,
    explanation="Without a registry to fall back on, the bundle has to prove itself complete, unaltered and compatible before install.",
    learn=["Checksums for transfer integrity", "Compatibility constraints", "Dependency ordering"],
    limits=["Checksums detect damage and unnoticed edits; proving who built the bundle also needs a signature, which this lab does not cover."],
)

# ---------------------------------------------------------------------------------------------- 15. capacity
_CAP_STARTER = '''
"""Size the extraction cluster from the clinic's numbers. Use whole-number arithmetic and round up.

plan(w) -> {"peak_pages_per_hour", "workers", "storage_gb", "cpu_cores", "ram_gb"}
    w = {"pages_per_day", "peak_hour_percent", "seconds_per_page", "target_utilisation_percent",
         "cores_per_worker", "ram_gb_per_worker", "kb_per_page", "retention_days", "copies"}
    peak_pages_per_hour = pages_per_day * peak_hour_percent / 100
    workers             = enough to process the peak hour inside one hour at the target utilisation,
                          plus one spare for a failed node
    storage_gb          = every page kept for retention_days, stored `copies` times (1 GB = 1048576 KB)
    cpu_cores, ram_gb   = totals over all workers, spare included

shortfalls(p, hardware) -> sorted list of the keys among "cpu_cores", "ram_gb", "storage_gb" where hardware has less than p needs
"""


def plan(w):
    hourly = w["pages_per_day"] // 24
    workers = hourly * w["seconds_per_page"] // 3600
    return {"peak_pages_per_hour": hourly, "workers": workers,
            "storage_gb": w["pages_per_day"] * w["kb_per_page"] // 1048576,
            "cpu_cores": workers * w["cores_per_worker"], "ram_gb": workers * w["ram_gb_per_worker"]}


def shortfalls(p, hardware):
    return []
'''

_CAP_SOLUTION = '''
def _up(a, b):
    return -(-a // b)


def plan(w):
    peak = _up(w["pages_per_day"] * w["peak_hour_percent"], 100)
    workers = _up(peak * w["seconds_per_page"] * 100, 3600 * w["target_utilisation_percent"]) + 1
    storage = _up(w["pages_per_day"] * w["kb_per_page"] * w["retention_days"] * w["copies"], 1048576)
    return {"peak_pages_per_hour": peak, "workers": workers, "storage_gb": storage,
            "cpu_cores": workers * w["cores_per_worker"], "ram_gb": workers * w["ram_gb_per_worker"]}


def shortfalls(p, hardware):
    return sorted(k for k in ("cpu_cores", "ram_gb", "storage_gb") if hardware[k] < p[k])
'''

add(
    slug="fde-capacity-plan-clinic", engagement=ENG, stage="Production readiness", language="python",
    title="Will Cascade's hardware survive Monday morning?",
    difficulty="easy", minutes=25, xp=160,
    summary="Size workers and storage for the peak hour, headroom and a failed node, and report what the offered hardware lacks.",
    ticket="Cascade must order hardware before the next budget round. The first estimate averaged the load over 24 hours and "
           "forgot retention. Produce numbers you would put your name on.",
    objectives=["Size for the peak hour at a target utilisation rather than the daily average",
                "Include a spare worker, retention and replicated copies",
                "Say which resources the proposed hardware is short of"],
    edit="solution.py",
    files={"solution.py": _CAP_STARTER},
    prelude="""
        W = {"pages_per_day": 40000, "peak_hour_percent": 18, "seconds_per_page": 6, "target_utilisation_percent": 70,
             "cores_per_worker": 8, "ram_gb_per_worker": 32, "kb_per_page": 300, "retention_days": 365, "copies": 2}
    """,
    visible=[("the peak hour drives the worker count", """
        p = plan(W)
        assert p["peak_pages_per_hour"] == 7200 and p["workers"] == 19, p
    """)],
    hidden=[
        ("totals include the spare", """
            p = plan(W)
            assert p["cpu_cores"] == 152 and p["ram_gb"] == 608, p
        """),
        ("storage covers retention and copies, rounded up", """
            assert plan(W)["storage_gb"] == 8355, plan(W)["storage_gb"]
            assert plan(dict(W, pages_per_day=1, retention_days=1, copies=1))["storage_gb"] == 1
        """),
        ("rounding never goes down", """
            small = plan(dict(W, pages_per_day=101, peak_hour_percent=10, seconds_per_page=1))
            assert small["peak_pages_per_hour"] == 11 and small["workers"] == 2, small
            exact = plan(dict(W, pages_per_day=2520, peak_hour_percent=100, seconds_per_page=1))
            assert exact["workers"] == 2, exact
        """),
        ("shortfalls are reported", """
            p = plan(W)
            assert shortfalls(p, {"cpu_cores": 160, "ram_gb": 512, "storage_gb": 4000}) == ["ram_gb", "storage_gb"]
            assert shortfalls(p, {"cpu_cores": 152, "ram_gb": 608, "storage_gb": 8355}) == []
        """),
    ],
    hints=[
        (0, "solution.py divides the day by 24. Use peak_hour_percent for the busiest hour instead."),
        (10, "One worker handles 3600 / seconds_per_page pages an hour, but you only plan to use target_utilisation_percent of it."),
        (25, "Round up with -(-a // b). Do not round intermediate values down with //."),
        (40, "Add one worker after rounding: the plan must still meet the peak with one node out."),
        (60, "workers = up(peak * seconds * 100, 3600 * utilisation) + 1; storage = up(pages * kb * days * copies, 1048576)."),
    ],
    solution=_CAP_SOLUTION,
    explanation="Averages hide the hour that matters, and retention usually dominates storage.",
    learn=["Peak-hour sizing", "Headroom and N+1", "Retention arithmetic"],
    limits=["Real sizing also measures seconds_per_page on the target hardware; here it is given."],
)

# ---------------------------------------------------------------------------------------------- 16. upgrade runbook
_APPLIANCE = '''
"""A model of the clinic's appliance and the runner that executes a runbook against it (read-only).

On a failed step the runner executes the rollback of that step and of every earlier step, newest first: the failing step
may have half-applied, so each rollback must be safe to run even when its step did not finish.
Actions: announce_window, close_window, check_disk, stop_workers, start_workers, backup_db, verify_backup, migrate_db,
restore_db, install_new, install_old, health_check, noop.
"""


class StepFailed(Exception):
    pass


class Appliance:
    def __init__(self, free_gb=40):
        self.version, self.schema, self.records = "1.0", 1, 1000
        self.workers, self.window, self.backup, self.free_gb = True, False, None, free_gb
        self.log = []

    def need(self, condition, why):
        if not condition:
            raise StepFailed(why)

    def do(self, action, inject=False):
        self.log.append(action)
        if inject:
            if action == "migrate_db":
                self.schema, self.records = "partial", 400
            raise StepFailed("injected failure in " + action)
        if action == "announce_window":
            self.window = True
        elif action == "close_window":
            self.need(self.workers, "do not close the window while the service is down")
            self.window = False
        elif action == "check_disk":
            self.need(self.free_gb >= 10, "not enough free disk for a backup")
        elif action == "stop_workers":
            self.need(self.window, "stopping the service outside a change window")
            self.workers = False
        elif action == "start_workers":
            self.need((self.version, self.schema) in (("1.0", 1), ("2.0", 2)), "application and database versions do not match")
            self.workers = True
        elif action == "backup_db":
            self.need(not self.workers, "a backup taken while workers write is not consistent")
            self.backup = {"schema": self.schema, "records": self.records, "verified": False}
        elif action == "verify_backup":
            self.need(self.backup is not None, "there is no backup to verify")
            self.backup["verified"] = True
        elif action == "migrate_db":
            self.need(not self.workers, "migrating under live traffic")
            self.need(self.backup and self.backup["verified"], "no verified backup")
            self.schema = 2
        elif action == "restore_db":
            self.need(not self.workers, "restoring under live traffic")
            self.need(self.backup and self.backup["verified"], "no verified backup to restore")
            self.schema, self.records = self.backup["schema"], self.backup["records"]
        elif action == "install_new":
            self.need(self.schema == 2, "version 2.0 needs the migrated schema")
            self.version = "2.0"
        elif action == "install_old":
            self.version = "1.0"
        elif action == "health_check":
            self.need(self.workers, "nothing is running to check")
        elif action != "noop":
            raise StepFailed("unknown action " + action)


def execute(runbook, appliance, fail_at=None):
    """Run runbook = [{"action", "rollback"}]. Returns "upgraded" or "rolled_back"; raises StepFailed if a rollback fails."""
    for i, step in enumerate(runbook):
        try:
            appliance.do(step["action"], inject=(i == fail_at))
        except StepFailed:
            for done in reversed(runbook[: i + 1]):
                appliance.do(done["rollback"])
            return "rolled_back"
    return "upgraded"
'''

_RUNBOOK_STARTER = '''
"""Upgrade runbook for the Cascade appliance, version 1.0 to 2.0.

Every step is {"action": name, "rollback": name}. See appliance.py for what each action needs.
The runbook must upgrade when all goes well, and leave version 1.0 running with all data when any step fails.
It must not stop the service if the upgrade cannot succeed for lack of disk, and it must prove the new version healthy
before the window is closed.
"""

RUNBOOK = [
    {"action": "stop_workers", "rollback": "noop"},
    {"action": "migrate_db", "rollback": "noop"},
    {"action": "install_new", "rollback": "noop"},
    {"action": "start_workers", "rollback": "noop"},
]
'''

_RUNBOOK_SOLUTION = '''
RUNBOOK = [
    {"action": "announce_window", "rollback": "close_window"},
    {"action": "check_disk", "rollback": "noop"},
    {"action": "stop_workers", "rollback": "start_workers"},
    {"action": "backup_db", "rollback": "noop"},
    {"action": "verify_backup", "rollback": "noop"},
    {"action": "migrate_db", "rollback": "restore_db"},
    {"action": "install_new", "rollback": "install_old"},
    {"action": "start_workers", "rollback": "stop_workers"},
    {"action": "health_check", "rollback": "noop"},
    {"action": "close_window", "rollback": "noop"},
]
'''

add(
    slug="fde-upgrade-runbook-clinic", engagement=ENG, stage="Handover", language="python",
    title="Write an upgrade runbook Cascade's night shift can trust",
    difficulty="hard", minutes=45, xp=300,
    summary="Write steps and rollbacks that survive a failure at any point; the runbook is executed, not read.",
    ticket="Cascade's own operators will perform the upgrade after you leave. The draft has no rollback and migrates without "
           "a backup. It will be executed with a failure injected at every step in turn.",
    objectives=["Order the steps so each one's preconditions are met",
                "Give every destructive step a rollback that is safe even if the step half-finished",
                "Abort before downtime when disk is short and verify health before closing the window"],
    edit="solution.py",
    files={"appliance.py": _APPLIANCE, "solution.py": _RUNBOOK_STARTER},
    prelude="""
        def old_and_whole(a):
            return (a.version, a.schema, a.records, a.workers, a.window) == ("1.0", 1, 1000, True, False)
    """,
    visible=[("the happy path upgrades", """
        a = Appliance()
        assert execute(RUNBOOK, a) == "upgraded"
        assert (a.version, a.schema, a.records, a.workers, a.window) == ("2.0", 2, 1000, True, False), a.log
    """)],
    hidden=[
        ("a failure at any step leaves version 1.0 whole", """
            assert len(RUNBOOK) >= 6
            for i in range(len(RUNBOOK)):
                a = Appliance()
                assert execute(RUNBOOK, a, fail_at=i) == "rolled_back"
                assert old_and_whole(a), ("after failing step %d (%s)" % (i + 1, RUNBOOK[i]["action"]),
                                          a.version, a.schema, a.records, a.workers, a.window)
        """),
        ("a full disk aborts before any downtime", """
            a = Appliance(free_gb=5)
            assert execute(RUNBOOK, a) == "rolled_back"
            assert "stop_workers" not in a.log and old_and_whole(a), a.log
        """),
        ("the new version is checked before the window closes", """
            actions = [s["action"] for s in RUNBOOK]
            assert "health_check" in actions and actions[-1] == "close_window", actions
            assert actions.index("health_check") > actions.index("start_workers") > actions.index("install_new")
        """),
        ("the backup is verified before the schema changes", """
            actions = [s["action"] for s in RUNBOOK]
            assert actions.index("backup_db") < actions.index("verify_backup") < actions.index("migrate_db"), actions
        """),
    ],
    hints=[
        (0, "Edit solution.py. appliance.py states what each action requires; the draft fails on its very first step."),
        (10, "Open the change window first, check the disk before stopping anything, and back up only after the workers are stopped."),
        (25, "Rollbacks run newest first, starting with the failed step itself: think about what state each one finds."),
        (40, "migrate_db is undone by restore_db, which needs stopped workers: so the rollback of start_workers must be stop_workers."),
        (60, "announce_window/close_window, check_disk/noop, stop_workers/start_workers, backup, verify, migrate_db/restore_db, install_new/install_old, start_workers/stop_workers, health_check, close_window."),
    ],
    solution=_RUNBOOK_SOLUTION,
    explanation="A runbook is code run by tired people. Testing it with a failure at every step is how you know the rollback exists.",
    learn=["Preconditions and rollback per step", "Verified backups", "Failure injection as acceptance"],
    limits=["The appliance is a small state model; real upgrades add timing, partial networks and human error."],
    shortcuts=[("no rollback at all", """
        RUNBOOK = [{"action": a, "rollback": "noop"} for a in ("announce_window", "check_disk", "stop_workers", "backup_db",
                   "verify_backup", "migrate_db", "install_new", "start_workers", "health_check", "close_window")]
    """)],
)
