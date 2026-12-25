"""Commvault fault families for the combined-ticket labs, one group per slug topic (see ``infra_fault_kit``).

Every family adds its own clients, policies, libraries, MediaAgents, plans and alerts to the CommCell, so two of them
can be open in one lab without blocking each other's jobs.
"""
from __future__ import annotations

from . import commvault_ops as ops
from .commvault_labs_ops import _add_client, _add_point
from .infra_fault_kit import family

GOLD = "Gold-Retention-30d"


def fam(topic, name, variants, **kw):
    family("commvault", topic, name, variants, **kw)


def V(*rows, keys):
    return [dict(zip(keys.split(), r)) for r in rows]


def find(items, **match) -> dict:
    return next((i for i in items if all(i.get(k) == v for k, v in match.items())), {})


def x(s):
    return ops.ensure(s)


def client(s, name, content=("/srv/data",), policy=GOLD, subclient=True, os_name="Linux"):
    x(s)
    return _add_client(s, name, os_name, f"10.0.{len(s['clients']) + 20}.10", list(content), policy=policy, subclient=subclient)


def sub(s, name):
    return find(s["subclients"], client=name)


def add_policy(s, name, enabled=True, days=30, library="DiskLib-01"):
    s["storage_policies"].append({"id": f"sp{len(s['storage_policies']) + 1}", "name": name, "enabled": enabled, "retention_days": days, "library": library})


def policy(s, name):
    return find(s["storage_policies"], name=name)


def add_ma(s, name, services="running"):
    s["media_agents"].append({"name": name, "status": "online" if services == "running" else "offline", "os": "Linux", "streams": 8, "free_space_gb": 500})
    x(s)["ma"][name] = {"services": services, "hw_down": False, "boot_epoch": 1, "boot_ts": 0.0}


def add_lib(s, name, ma="MA-01", write=True):
    s["libraries"].append({"name": name, "type": "Disk", "capacity_gb": 4000, "used_gb": 100, "reserve_gb": 50, "media_agent": ma})
    x(s)["library_paths"][name] = {"accessible_from": [ma], "failover": False}
    x(s)["mount_paths"].append({"library": name, "path": f"/mnt/{name.lower()}/dir1", "ma": ma, "write": write, "note": ""})


def add_plan(s, name, rpo=24, members=()):
    x(s)["plans"].append({"name": name, "rpo_hours": rpo, "retention_days": 30, "subclients": list(members)})


def plan(s, name):
    return find(x(s)["plans"], name=name)


def add_schedule(s, name, cl, kind, cron, enabled=True):
    s["schedules"].append({"id": f"sch{len(s['schedules']) + 1}", "name": name, "client": cl, "policy": GOLD, "type": kind, "cron": cron, "enabled": enabled})


def schedule(s, **match):
    return find(s["schedules"], **match)


def done(s, cl, kind=None):
    return any(j.get("kind") == "backup" and j.get("status") == "completed" and j.get("recovery_point")
               and j.get("subclient", "").endswith(f"({cl})") and (kind is None or j.get("type") == kind) for j in s["jobs"])


def point(s, cl, age=30, typ="Full", pol=GOLD):
    return _add_point(s, cl, age, typ=typ, policy=pol)


def restored(s, cl, **match):
    """A restore of `cl` recorded with these properties has completed and verified."""
    for r in x(s)["restores"]:
        if r["client"] == cl and all(r.get(k) == v for k, v in match.items()):
            job = find(s["jobs"], id=r["job"])
            if job.get("status") == "completed" and job.get("verified") is True:
                return True
    return False


# ═══ vmware discovery ════════════════════════════════════════════════════════


def add_vm(s, name, grouped=False):
    x(s)
    vsa = s.setdefault("vsa", {"content": [], "group": "VMware-Prod", "setup_done": True})
    s["clients"].append({"id": f"vmware-{name}", "name": name, "os": "Linux", "ip": "10.0.90.5", "status": "online",
                         "backup_health": "unprotected", "source": "VMware", "vm_id": name, "vm_present": True})
    if grouped:
        vsa["content"].append(name)
    s.setdefault("vmware_vms", []).append({
        "client": name, "name": name, "vm_id": name, "power": "poweredOn", "datastore": "ds-vsan", "datastore_ok": True,
        "datastore_free_gb": 900.0, "datastore_headroom_gb": 100.0, "snapshots": 0, "disk_gb": 80, "present": True,
        "restored_by": None, "in_vsa_group": grouped, "protection": "unprotected", "blocker": ""})


def grouped(s, *names):
    return all(n in (s.get("vsa") or {}).get("content", []) for n in names)


_VMS = V(("pay-vm-01", "pay-vm-02"), ("shop-vm-01", "shop-vm-02"), ("iam-vm-01", "iam-vm-02"), ("wms-vm-01", "wms-vm-02"), keys="a b")

fam("vmware-discovery", "group", _VMS,
    title="Discovered VMs {a} and {b} are not in any VM group",
    ticket="vCenter discovery lists {a} and {b}, but neither is part of the VMware-Prod VM group, so nothing backs them up.",
    goal="{a} and {b} are in the VMware-Prod VM group.",
    fix="Command Center -> Virtualization -> VMware-Prod VM group -> add {a} and {b}.",
    look="Compare the discovered VMs with the VM group content.", approach="Add both new VMs to the group.",
    learn="Discovery lists a VM; only VM group content protects it",
    setup=lambda s, v: (add_vm(s, v["a"]), add_vm(s, v["b"])),
    checks=[("a", "{a} is in the VM group", "Add {a}", lambda s, v: grouped(s, v["a"]), "{a} is not in the VM group"),
            ("b", "{b} is in the VM group", "Add {b}", lambda s, v: grouped(s, v["b"]), "{b} is not in the VM group")],
    steps=lambda v: [("vsa_add_vm", {"client": v["a"]}), ("vsa_add_vm", {"client": v["b"]})])

fam("vmware-discovery", "plan", V(("ml-vm-01", "Plan-VM-ml"), ("qa-vm-01", "Plan-VM-qa"), ("dr-vm-01", "Plan-VM-dr"), ("ci-vm-01", "Plan-VM-ci"), keys="a plan"),
    title="{a} was discovered but has no server plan",
    ticket="{a} is in the VM group, yet it has no plan, so it has no RPO and no schedule. {plan} is the plan for this team.",
    goal="{a} is associated with {plan}.",
    fix="Command Center -> Plans -> {plan} -> associate {a}.",
    look="Check which plan covers {a}.", approach="Associate the VM with the team's plan.",
    learn="A VM group decides what is seen; a plan decides when it is protected",
    setup=lambda s, v: (add_vm(s, v["a"], grouped=True), add_plan(s, v["plan"])),
    checks=[("plan", "{a} is covered by {plan}", "Associate {plan}", lambda s, v: v["a"] in plan(s, v["plan"])["subclients"], "{a} is not in {plan}")],
    keep=[(lambda s, v: grouped(s, v["a"]), "{a} must stay in the VM group")],
    steps=lambda v: [("plan_assign", {"plan": v["plan"], "client": v["a"]})])

fam("vmware-discovery", "proxy", V(("vsa-proxy-11", "gis-vm-01"), ("vsa-proxy-12", "hr-vm-01"), ("vsa-proxy-13", "erp-vm-01"), ("vsa-proxy-14", "bi-vm-01"), keys="proxy a"),
    title="The VSA proxy {proxy} is down and {a} is left out",
    ticket="The VM discovery proxy {proxy} has its services stopped, and the VM {a} it found last week was never added to the VM group.",
    goal="{proxy} is online and {a} is in the VM group.",
    fix="Media Agents -> {proxy} -> start services; then add {a} to the VMware-Prod VM group.",
    look="Check the proxy's services and the VM group.", approach="Bring the proxy up, then include the VM.",
    learn="The virtual server agent runs on a proxy that must be online",
    setup=lambda s, v: (add_ma(s, v["proxy"], services="stopped"), add_vm(s, v["a"])),
    checks=[("proxy", "{proxy} is online", "Start its services", lambda s, v: x(s)["ma"][v["proxy"]]["services"] == "running", "{proxy} is stopped"),
            ("vm", "{a} is in the VM group", "Add {a}", lambda s, v: grouped(s, v["a"]), "{a} is not in the VM group")],
    steps=lambda v: [("ma_services", {"name": v["proxy"], "op": "start"}), ("vsa_add_vm", {"client": v["a"]})])

# ═══ backup plans ════════════════════════════════════════════════════════════

_PL = V(("crm-fs01", "Plan-CRM"), ("erp-fs01", "Plan-ERP"), ("mes-fs01", "Plan-MES"), ("pos-fs01", "Plan-POS"), keys="c plan")

fam("backup-plans", "associate", _PL,
    title="{c} is not associated with {plan}",
    ticket="The new server {c} must follow {plan}. It is registered and has content, but no plan covers it.",
    goal="{c} is associated with {plan}.",
    fix="Plans -> {plan} -> Associate {c}.", look="Check the members of {plan}.", approach="Associate the server with the plan.",
    learn="A plan applies only to the servers associated with it",
    setup=lambda s, v: (client(s, v["c"]), add_plan(s, v["plan"])),
    checks=[("member", "{c} is in {plan}", "Associate {c}", lambda s, v: v["c"] in plan(s, v["plan"])["subclients"], "{c} is not in {plan}")],
    steps=lambda v: [("plan_assign", {"plan": v["plan"], "client": v["c"]})])

fam("backup-plans", "rpo", V(("lab-db1", "Plan-Tier1", 4), ("pay-db1", "Plan-Tier0", 1), ("iot-db1", "Plan-Tier2", 8), ("ads-db1", "Plan-Tier3", 12), keys="c plan rpo"),
    title="{plan} has a 72-hour RPO instead of {rpo}",
    ticket="{plan} protects {c}. The service level says at most {rpo} hours of data loss, but the plan still says 72.",
    goal="The RPO of {plan} is {rpo} hours.",
    fix="Plans -> {plan} -> RPO {rpo} hours.", look="Read the RPO of {plan}.", approach="Edit the plan; it applies to every member.",
    learn="The plan RPO drives how often its members are backed up",
    setup=lambda s, v: (client(s, v["c"]), add_plan(s, v["plan"], rpo=72, members=[v["c"]])),
    checks=[("rpo", "{plan} has an RPO of {rpo} h", "Set the RPO", lambda s, v: plan(s, v["plan"])["rpo_hours"] == v["rpo"], "{plan} is not at {rpo} h")],
    keep=[(lambda s, v: v["c"] in plan(s, v["plan"])["subclients"], "{c} must stay in {plan}")],
    steps=lambda v: [("plan_update", {"plan": v["plan"], "rpo_hours": v["rpo"]})])

fam("backup-plans", "wrongplan", V(("fin-app1", "Plan-Gold-a", "Plan-Test-a"), ("fin-app2", "Plan-Gold-b", "Plan-Test-b"), ("fin-app3", "Plan-Gold-c", "Plan-Test-c"), ("fin-app4", "Plan-Gold-d", "Plan-Test-d"), keys="c good bad"),
    title="Production server {c} is on the test plan",
    ticket="{c} went live but is still associated with {bad} (RPO 168 h). It belongs to {good}.",
    goal="{c} is associated with {good} only.",
    fix="Plans -> {good} -> Associate {c} (this moves it from {bad}).", look="Find which plan lists {c}.", approach="Move the server to the production plan.",
    learn="A server follows exactly one plan",
    setup=lambda s, v: (client(s, v["c"]), add_plan(s, v["good"], rpo=4), add_plan(s, v["bad"], rpo=168, members=[v["c"]])),
    checks=[("move", "{c} is in {good} and not in {bad}", "Move {c}", lambda s, v: v["c"] in plan(s, v["good"])["subclients"] and v["c"] not in plan(s, v["bad"])["subclients"], "{c} is not moved to {good}")],
    keep=[(lambda s, v: plan(s, v["bad"])["rpo_hours"] == 168, "do not edit {bad}")],
    steps=lambda v: [("plan_assign", {"plan": v["good"], "client": v["c"]})])

# ═══ incremental backup ══════════════════════════════════════════════════════

_INC = V(("inc-web1", "Inc-web1"), ("inc-db2", "Inc-db2"), ("inc-fs3", "Inc-fs3"), ("inc-app4", "Inc-app4"), keys="c sch")

fam("incremental-backup", "schedule", _INC,
    title="The incremental schedule of {c} is disabled",
    ticket="{c} has only its weekly full. The schedule {sch} that runs incrementals every 6 hours was switched off.",
    goal="Schedule {sch} is enabled.",
    fix="Schedules -> {sch} -> Enable.", look="List the schedules of {c}.", approach="Enable the existing schedule.",
    learn="A disabled schedule silently widens the recovery point",
    setup=lambda s, v: (client(s, v["c"]), point(s, v["c"]), add_schedule(s, v["sch"], v["c"], "Incremental", "0 */6 * * *", enabled=False)),
    checks=[("on", "{sch} is enabled", "Enable {sch}", lambda s, v: schedule(s, name=v["sch"])["enabled"], "{sch} is disabled")],
    steps=lambda v: [("enable_schedule", {"name": v["sch"]})])

fam("incremental-backup", "runnow", V(("inc-crm5",), ("inc-mail6",), ("inc-git7",), ("inc-etl8",), keys="c"),
    title="{c} needs an incremental backup before maintenance",
    ticket="{c} changes hands in an hour. Its last backup is a full from yesterday; take an incremental now.",
    goal="An incremental backup of {c} has completed.",
    fix="Client {c} -> Back up -> Incremental.", look="Check the last job of {c}.", approach="Run an incremental, not another full.",
    learn="An incremental captures only the changes since the last backup",
    setup=lambda s, v: (client(s, v["c"]), point(s, v["c"], age=24)),
    checks=[("inc", "An incremental of {c} completed", "Run it", lambda s, v: done(s, v["c"], "Incremental"), "no completed incremental of {c}")],
    steps=lambda v: [("run_backup", {"client": v["c"], "type": "Incremental"})])

fam("incremental-backup", "create", V(("inc-pos9", "Inc-pos9-4h", "0 */4 * * *"), ("inc-sap10", "Inc-sap10-2h", "0 */2 * * *"), ("inc-hr11", "Inc-hr11-8h", "0 */8 * * *"), ("inc-bi12", "Inc-bi12-12h", "0 */12 * * *"), keys="c sch cron"),
    title="{c} has no incremental schedule",
    ticket="{c} has full backups only. It needs an incremental schedule {sch} with cron '{cron}'.",
    goal="An enabled incremental schedule {sch} ('{cron}') covers {c}.",
    fix="Schedules -> Create {sch}: client {c}, type Incremental, cron {cron}.", look="Look for any incremental schedule of {c}.",
    approach="Create it with the requested interval.", learn="Incrementals need their own schedule",
    setup=lambda s, v: (client(s, v["c"]), point(s, v["c"])),
    checks=[("sch", "{sch} runs incrementals of {c} at '{cron}'", "Create {sch}",
             lambda s, v: bool(schedule(s, name=v["sch"], client=v["c"], type="Incremental", cron=v["cron"], enabled=True)), "no enabled incremental schedule {sch}")],
    steps=lambda v: [("create_schedule", {"name": v["sch"], "client": v["c"], "type": "Incremental", "cron": v["cron"]})])

# ═══ full backup ═════════════════════════════════════════════════════════════

fam("full-backup", "first", V(("full-new1",), ("full-new2",), ("full-new3",), ("full-new4",), keys="c"),
    title="{c} has never had a full backup",
    ticket="{c} was onboarded with content defined, but no full backup was ever taken.",
    goal="A full backup of {c} has completed.",
    fix="Client {c} -> Back up -> Full.", look="Check the job history of {c}.", approach="Run a full backup.",
    learn="Every later incremental depends on a first full",
    setup=lambda s, v: client(s, v["c"]),
    checks=[("full", "A full backup of {c} completed", "Run it", lambda s, v: done(s, v["c"], "Full"), "no completed full backup of {c}")],
    steps=lambda v: [("run_backup", {"client": v["c"], "type": "Full"})])

fam("full-backup", "content", V(("full-srv5", "/srv/orders"), ("full-srv6", "/var/lib/pgsql"), ("full-srv7", "/opt/app/data"), ("full-srv8", "/home"), keys="c path"),
    title="{c} has no subclient, so no full backup can run",
    ticket="{c} is registered without any content. {path} must be protected with a full backup today.",
    goal="A subclient of {c} contains {path} and a full backup of it has completed.",
    fix="Client {c} -> add subclient with content {path}; Back up -> Full.", look="Open the subclients of {c}.",
    approach="Define the content first, then run the full.", learn="The subclient defines what a backup reads",
    setup=lambda s, v: client(s, v["c"], subclient=False),
    checks=[("sub", "A subclient of {c} contains {path}", "Create it", lambda s, v: v["path"] in sub(s, v["c"]).get("content", []), "no subclient with {path}"),
            ("full", "A full backup of {c} completed", "Run it", lambda s, v: done(s, v["c"], "Full") and v["path"] in sub(s, v["c"]).get("content", []), "no completed full backup of {c}")],
    steps=lambda v: [("create_subclient", {"client": v["c"], "content": [v["path"]]}), ("run_backup", {"client": v["c"], "type": "Full"})])

fam("full-backup", "weekly", V(("full-wk9", "Full-wk9", "0 1 * * 6"), ("full-wk10", "Full-wk10", "0 2 * * 0"), ("full-wk11", "Full-wk11", "0 23 * * 5"), ("full-wk12", "Full-wk12", "0 3 * * 6"), keys="c sch cron"),
    title="{c} has no weekly full schedule",
    ticket="{c} has run incrementals for months with no new full. It needs a weekly full schedule {sch}, cron '{cron}'.",
    goal="An enabled full schedule {sch} ('{cron}') covers {c}.",
    fix="Schedules -> Create {sch}: client {c}, type Full, cron {cron}.", look="Check the schedule types of {c}.",
    approach="Add a weekly full to the schedule set.", learn="A long incremental chain slows every restore",
    setup=lambda s, v: (client(s, v["c"]), add_schedule(s, v["c"] + "-inc", v["c"], "Incremental", "0 */6 * * *")),
    checks=[("sch", "{sch} runs full backups of {c} at '{cron}'", "Create {sch}",
             lambda s, v: bool(schedule(s, name=v["sch"], client=v["c"], type="Full", cron=v["cron"], enabled=True)), "no enabled full schedule {sch}")],
    steps=lambda v: [("create_schedule", {"name": v["sch"], "client": v["c"], "type": "Full", "cron": v["cron"]})])

# ═══ restore ═════════════════════════════════════════════════════════════════

_RS = V(("rst-web1", "rst-dr1", "/restore/web1"), ("rst-db2", "rst-dr2", "/restore/db2"), ("rst-fs3", "rst-dr3", "/restore/fs3"), ("rst-app4", "rst-dr4", "/restore/app4"), keys="c dest path")

fam("restore", "outofplace", _RS,
    title="Restore {c} to {dest} without touching the original",
    ticket="Audit needs the files of {c} on {dest} under {path}. The live server must not be overwritten.",
    goal="A verified restore of {c} landed on {dest} in {path}.",
    fix="Restore {c}: destination {dest}, path {path}.", look="Find the recovery points of {c}.",
    approach="Restore out of place to the named client and path.", learn="Out-of-place restore protects the running system",
    setup=lambda s, v: (client(s, v["c"]), client(s, v["dest"]), point(s, v["c"])),
    checks=[("restore", "A verified restore of {c} is on {dest}:{path}", "Run it", lambda s, v: restored(s, v["c"], dest_client=v["dest"], dest_path=v["path"]), "no verified restore of {c} to {dest}:{path}")],
    keep=[(lambda s, v: not any(r["client"] == v["c"] and r["in_place"] for r in x(s)["restores"]), "{c} must not be restored in place")],
    steps=lambda v: [("run_restore", {"client": v["c"], "dest_client": v["dest"], "dest_path": v["path"]})])

fam("restore", "index", V(("rst-idx5",), ("rst-idx6",), ("rst-idx7",), ("rst-idx8",), keys="c"),
    title="The browse index of {c} is broken and a restore is waiting",
    ticket="A user needs files of {c} back, but the restore is refused: the index is corrupt.",
    goal="The index of {c} is healthy and a restore of {c} has verified.",
    fix="Client {c} -> Index -> Rebuild; then restore.", look="Start a restore of {c} and read why it is refused.",
    approach="Rebuild the index from the backup data, then restore.", learn="Restores are browsed through the index",
    setup=lambda s, v: (client(s, v["c"]), point(s, v["c"]), x(s)["index"].update({v["c"]: "corrupt"})),
    checks=[("index", "The index of {c} is healthy", "Rebuild it", lambda s, v: x(s)["index"][v["c"]] == "ok", "the index of {c} is not healthy"),
            ("restore", "A restore of {c} verified", "Restore", lambda s, v: restored(s, v["c"]), "no verified restore of {c}")],
    steps=lambda v: [("index_rebuild", {"client": v["c"]}), ("run_restore", {"client": v["c"]})])

fam("restore", "activity", V(("rst-act9",), ("rst-act10",), ("rst-act11",), ("rst-act12",), keys="c"),
    title="Restores are switched off for {c}",
    ticket="After an incident drill, restore activity stayed disabled for {c}. A user is waiting for files.",
    goal="Restore activity is enabled for {c} and a restore has verified.",
    fix="Client {c} -> Activity control -> enable Restore; then restore.", look="Read the reason the restore is refused.",
    approach="Re-enable restore activity for this client, then restore.", learn="Activity control can block restores per client",
    setup=lambda s, v: (client(s, v["c"]), point(s, v["c"]), x(s)["activity"]["clients"].update({v["c"]: {"restore": False}})),
    checks=[("on", "Restore activity is enabled for {c}", "Enable it", lambda s, v: x(s)["activity"]["clients"][v["c"]].get("restore") is True, "restore is still disabled for {c}"),
            ("restore", "A restore of {c} verified", "Restore", lambda s, v: restored(s, v["c"]), "no verified restore of {c}")],
    steps=lambda v: [("set_activity", {"scope": "client", "client": v["c"], "operation": "restore", "enabled": True}), ("run_restore", {"client": v["c"]})])

# ═══ media agents ════════════════════════════════════════════════════════════

_MA = V(("MA-11", "DiskLib-11", "MA-21"), ("MA-12", "DiskLib-12", "MA-22"), ("MA-13", "DiskLib-13", "MA-23"), ("MA-14", "DiskLib-14", "MA-24"), keys="ma lib alt")

fam("media-agents", "services", _MA,
    title="MediaAgent {ma} is offline",
    ticket="{ma}, which serves {lib}, shows offline after patching: its services did not come back.",
    goal="{ma} is online.",
    fix="Media Agents -> {ma} -> start services.", look="Check the state of the MediaAgents.", approach="Start the services on {ma}.",
    learn="A library is only as available as the MediaAgent in front of it",
    setup=lambda s, v: (add_ma(s, v["ma"], services="stopped"), add_lib(s, v["lib"], ma=v["ma"])),
    checks=[("up", "{ma} is online", "Start {ma}", lambda s, v: x(s)["ma"][v["ma"]]["services"] == "running", "{ma} services are stopped")],
    steps=lambda v: [("ma_services", {"name": v["ma"], "op": "start"})])

fam("media-agents", "failover", V(("MA-31", "DiskLib-31", "MA-41"), ("MA-32", "DiskLib-32", "MA-42"), ("MA-33", "DiskLib-33", "MA-43"), ("MA-34", "DiskLib-34", "MA-44"), keys="ma lib alt"),
    title="{lib} has a single data path through {ma}",
    ticket="{lib} is reachable only through {ma}. {alt} is available and must take over if {ma} fails.",
    goal="{alt} can reach {lib} and data path failover is on.",
    fix="Storage -> {lib}: share the mount path with {alt}; enable data path failover.", look="Read the data paths of {lib}.",
    approach="Share the path, then turn failover on.", learn="Failover needs a second path and the setting",
    setup=lambda s, v: (add_ma(s, v["ma"]), add_ma(s, v["alt"]), add_lib(s, v["lib"], ma=v["ma"])),
    checks=[("share", "{alt} can reach {lib}", "Share the path", lambda s, v: v["alt"] in x(s)["library_paths"][v["lib"]]["accessible_from"], "{alt} cannot reach {lib}"),
            ("failover", "Failover is enabled for {lib}", "Enable failover", lambda s, v: x(s)["library_paths"][v["lib"]]["failover"], "failover is off")],
    steps=lambda v: [("library_share_path", {"library": v["lib"], "ma": v["alt"]}), ("library_failover", {"library": v["lib"], "enabled": True})])

fam("media-agents", "mountpath", V(("MA-51", "DiskLib-51"), ("MA-52", "DiskLib-52"), ("MA-53", "DiskLib-53"), ("MA-54", "DiskLib-54"), keys="ma lib"),
    title="The mount path of {lib} on {ma} is disabled for writing",
    ticket="{lib} behind {ma} takes no new data: its mount path was disabled during a disk swap and never re-enabled.",
    goal="The mount path of {lib} accepts writes.",
    fix="Storage -> {lib} -> mount path -> enable for write.", look="Open the mount paths of {lib}.", approach="Enable writing on the path.",
    learn="A mount path can be read-only while the library looks healthy",
    setup=lambda s, v: (add_ma(s, v["ma"]), add_lib(s, v["lib"], ma=v["ma"], write=False)),
    checks=[("write", "The mount path of {lib} is enabled", "Enable it", lambda s, v: find(x(s)["mount_paths"], library=v["lib"])["write"], "the mount path is disabled")],
    steps=lambda v: [("mount_path_write", {"library": v["lib"], "path": f"/mnt/{v['lib'].lower()}/dir1", "enabled": True})])

# ═══ storage policies ════════════════════════════════════════════════════════

fam("storage-policies", "disabled", V(("SP-Archive-a", "sp-cl-a"), ("SP-Archive-b", "sp-cl-b"), ("SP-Archive-c", "sp-cl-c"), ("SP-Archive-d", "sp-cl-d"), keys="pol c"),
    title="Storage policy {pol} is disabled",
    ticket="Backups of {c} are refused: its policy {pol} was disabled in a cleanup.",
    goal="{pol} is enabled.",
    fix="Storage policies -> {pol} -> Enable.", look="Check the policy the subclient of {c} points at.", approach="Enable the policy.",
    learn="A disabled policy refuses every job bound to it",
    setup=lambda s, v: (add_policy(s, v["pol"], enabled=False), client(s, v["c"], policy=v["pol"])),
    checks=[("on", "{pol} is enabled", "Enable {pol}", lambda s, v: policy(s, v["pol"])["enabled"], "{pol} is disabled")],
    steps=lambda v: [("enable_policy", {"name": v["pol"]})])

fam("storage-policies", "retention", V(("SP-Legal-a", 7, 90), ("SP-Legal-b", 14, 365), ("SP-Legal-c", 5, 60), ("SP-Legal-d", 10, 180), keys="pol bad good"),
    title="{pol} keeps backups for only {bad} days",
    ticket="Compliance requires {good} days of retention on {pol}; it is set to {bad}.",
    goal="{pol} retains for {good} days.",
    fix="Storage policies -> {pol} -> Retention {good} days.", look="Read the retention of {pol}.", approach="Raise retention to the required value.",
    learn="Data past retention can be aged and is gone",
    setup=lambda s, v: add_policy(s, v["pol"], days=v["bad"]),
    checks=[("days", "{pol} retains {good} days", "Set retention", lambda s, v: policy(s, v["pol"])["retention_days"] == v["good"], "retention of {pol} is not {good}")],
    steps=lambda v: [("set_retention", {"name": v["pol"], "retention_days": v["good"]})])

fam("storage-policies", "copy", V(("SP-Fin-a", "Monthly-a", 365), ("SP-Fin-b", "Monthly-b", 730), ("SP-Fin-c", "Monthly-c", 1095), ("SP-Fin-d", "Monthly-d", 2555), keys="pol copy days"),
    title="{pol} has no monthly long-term copy",
    ticket="{pol} needs a selective copy {copy} on CloudLib-S3 keeping monthly fulls for {days} days.",
    goal="Copy {copy} exists on {pol}: monthly fulls, CloudLib-S3, {days} days.",
    fix="Storage policies -> {pol} -> Create copy {copy}: CloudLib-S3, monthly full, {days} days.", look="List the copies of {pol}.",
    approach="Create a selective copy with its own retention.", learn="Selective copies give long retention without keeping every job",
    setup=lambda s, v: add_policy(s, v["pol"]),
    checks=[("copy", "{copy} keeps monthly fulls of {pol} for {days} days", "Create the copy",
             lambda s, v: bool(find(s["aux_copies"], name=v["copy"], source_policy=v["pol"], select="monthly_full", retention_days=v["days"], dest_library="CloudLib-S3")),
             "copy {copy} is missing or not as required")],
    steps=lambda v: [("copy_create", {"policy": v["pol"], "name": v["copy"], "library": "CloudLib-S3", "select": "monthly_full", "retention_days": v["days"]})])

# ═══ alerts ══════════════════════════════════════════════════════════════════


def add_rule(s, name, recipients, enabled=True):
    x(s)["alerts"]["rules"].append({"name": name, "criteria": "Job Failed", "enabled": enabled, "recipients": list(recipients)})


def rule(s, name):
    return find(x(s)["alerts"]["rules"], name=name)


_AL = V(("Fail-DB", "dba@corp.local"), ("Fail-Web", "web-oncall@corp.local"), ("Fail-SAP", "sap-team@corp.local"), ("Fail-Mail", "messaging@corp.local"), keys="rule to")

fam("alerts", "disabled", _AL,
    title="The {rule} job-failure alert is disabled",
    ticket="A backup failed for three nights and nobody knew: alert {rule} is switched off.",
    goal="Alert {rule} is enabled and still goes to {to}.",
    fix="Alerts -> {rule} -> Enable.", look="List the alert rules.", approach="Enable the rule; keep its recipient.",
    learn="A disabled alert hides failures",
    setup=lambda s, v: add_rule(s, v["rule"], [v["to"]], enabled=False),
    checks=[("on", "Alert {rule} is enabled", "Enable {rule}", lambda s, v: rule(s, v["rule"])["enabled"], "{rule} is disabled")],
    keep=[(lambda s, v: v["to"] in rule(s, v["rule"])["recipients"], "{to} must stay on {rule}")],
    steps=lambda v: [("alert_update", {"name": v["rule"], "enabled": True})])

fam("alerts", "recipient", _AL,
    title="{rule} mails a person who left",
    ticket="Alert {rule} still sends to leaver@corp.local. It must go to {to}.",
    goal="{rule} sends to {to} and not to leaver@corp.local.",
    fix="Alerts -> {rule} -> Recipients = {to}.", look="Read the recipients of {rule}.", approach="Replace the address.",
    learn="Alert recipients should be team addresses",
    setup=lambda s, v: add_rule(s, v["rule"] + "-x", ["leaver@corp.local"]),
    checks=[("to", "{rule}-x sends to {to} only", "Change the recipients", lambda s, v: rule(s, v["rule"] + "-x")["recipients"] == [v["to"]], "the recipients are not just {to}")],
    keep=[(lambda s, v: rule(s, v["rule"] + "-x")["enabled"], "the alert must stay enabled")],
    steps=lambda v: [("alert_update", {"name": v["rule"] + "-x", "recipients": [v["to"]]})])

fam("alerts", "secondline", _AL,
    title="{rule} has no second-line recipient",
    ticket="Policy says job failures also reach noc@corp.local. {rule} only mails {to} and is disabled.",
    goal="{rule} is enabled and mails both {to} and noc@corp.local.",
    fix="Alerts -> {rule} -> add noc@corp.local and enable.", look="Compare the rule with the escalation policy.",
    approach="Add the second recipient without removing the first.", learn="Escalation needs more than one mailbox",
    setup=lambda s, v: add_rule(s, v["rule"] + "-2", [v["to"]], enabled=False),
    checks=[("both", "{rule}-2 mails {to} and noc@corp.local", "Add the NOC", lambda s, v: set(rule(s, v["rule"] + "-2")["recipients"]) == {v["to"], "noc@corp.local"}, "both recipients are not set"),
            ("on", "{rule}-2 is enabled", "Enable it", lambda s, v: rule(s, v["rule"] + "-2")["enabled"], "the alert is disabled")],
    steps=lambda v: [("alert_update", {"name": v["rule"] + "-2", "recipients": [v["to"], "noc@corp.local"], "enabled": True})])

# ═══ reporting ═══════════════════════════════════════════════════════════════

fam("reporting", "slaplan", V(("rpt-srv1", "Plan-SLA-a"), ("rpt-srv2", "Plan-SLA-b"), ("rpt-srv3", "Plan-SLA-c"), ("rpt-srv4", "Plan-SLA-d"), keys="c plan"),
    title="The SLA report shows {c} as Not protected",
    ticket="The weekly SLA report lists {c} as 'Not protected': no plan, no backup. {plan} is its plan.",
    goal="The SLA report shows {c} as Met.",
    fix="Associate {c} with {plan} and run a backup.", look="Open Reports -> SLA and read the reason for {c}.",
    approach="Give it the plan, then take a backup inside the RPO.", learn="SLA is Met only with a plan and a recent backup",
    setup=lambda s, v: (client(s, v["c"]), add_plan(s, v["plan"]), x(s)["sla_scope"].append(v["c"])),
    checks=[("plan", "{c} is associated with {plan}", "Associate", lambda s, v: v["c"] in plan(s, v["plan"])["subclients"], "{c} has no plan"),
            ("met", "The SLA report shows {c} as Met", "Back up {c}", lambda s, v: find(ops.sla_rows(s), client=v["c"]).get("status") == "Met", "{c} is not Met in the report")],
    steps=lambda v: [("plan_assign", {"plan": v["plan"], "client": v["c"]}), ("run_backup", {"client": v["c"], "type": "Full"})])

fam("reporting", "slabackup", V(("rpt-srv5", "Plan-SLA-e"), ("rpt-srv6", "Plan-SLA-f"), ("rpt-srv7", "Plan-SLA-g"), ("rpt-srv8", "Plan-SLA-h"), keys="c plan"),
    title="The SLA report shows {c} as Missed",
    ticket="{c} has a plan, but the SLA report shows 'Missed': its last backup is older than the RPO.",
    goal="The SLA report shows {c} as Met without loosening the RPO.",
    fix="Run a backup of {c}.", look="Open Reports -> SLA for {c}.", approach="Take a backup; do not stretch the RPO to make the report green.",
    learn="A green report must come from a backup, not from a weaker target",
    setup=lambda s, v: (client(s, v["c"]), add_plan(s, v["plan"], rpo=24, members=[v["c"]]), x(s)["sla_scope"].append(v["c"])),
    checks=[("met", "The SLA report shows {c} as Met", "Back up {c}", lambda s, v: find(ops.sla_rows(s), client=v["c"]).get("status") == "Met", "{c} is not Met in the report")],
    keep=[(lambda s, v: plan(s, v["plan"])["rpo_hours"] == 24, "the RPO of {plan} must stay 24 hours")],
    steps=lambda v: [("run_backup", {"client": v["c"], "type": "Full"})])


def add_user(s, user, group, member):
    sec = x(s)["security"]
    sec["users"].append({"name": user, "role": ""})
    sec["client_groups"][group] = [member]
    sec["roles"].setdefault("Report Viewer", {"permissions": ["View"], "system": True})


fam("reporting", "viewer", V(("auditor1", "Audit-Group-a", "rpt-srv9"), ("auditor2", "Audit-Group-b", "rpt-srv10"), ("auditor3", "Audit-Group-c", "rpt-srv11"), ("auditor4", "Audit-Group-d", "rpt-srv12"), keys="user group c"),
    title="{user} cannot see {c} in the reports",
    ticket="{user} must report on the servers of {group} (read only). The reports are empty for that account.",
    goal="{user} has the view-only role on {group} and an access check proves it.",
    fix="Security -> associate {user} with role Report Viewer on client group {group}; run Effective access for {user} on {c}.",
    look="Check the security associations of {user}.", approach="Grant view-only on the group, then verify the effective access.",
    learn="Reports show only what the account may view",
    setup=lambda s, v: (client(s, v["c"]), add_user(s, v["user"], v["group"], v["c"])),
    checks=[("view", "{user} may view {c} and nothing more", "Associate the viewer role",
             lambda s, v: ops.user_can(s, v["user"], "View", v["c"]) and not ops.user_can(s, v["user"], "Delete", v["c"]) and not ops.user_can(s, v["user"], "Backup", v["c"]), "{user} does not have view-only access"),
            ("proof", "An effective-access check for {user} on {c} was run", "Run it",
             lambda s, v: any(a["user"] == v["user"] and a["client"] == v["c"] and a["permissions"] == ["View"] for a in x(s)["security"]["access_checks"]), "no access check shows View only")],
    steps=lambda v: [("assoc_add", {"user": v["user"], "role": "Report Viewer", "entity_type": "client_group", "entity": v["group"]}),
                     ("effective_access", {"user": v["user"], "client": v["c"]})])

# ═══ commserve ═══════════════════════════════════════════════════════════════

fam("commserve", "register", V(("cs-new1", "10.0.70.11"), ("cs-new2", "10.0.70.12"), ("cs-new3", "10.0.70.13"), ("cs-new4", "10.0.70.14"), keys="c ip"),
    title="{c} is not registered on the CommServe",
    ticket="{c} ({ip}) was installed but the CommServe database has no record of it.",
    goal="{c} is registered in the CommCell with address {ip}.",
    fix="Add client {c}, IP {ip}.", look="Search the client list.", approach="Register the client with its address.",
    learn="The CommServe only manages what is registered",
    setup=lambda s, v: x(s),
    checks=[("reg", "{c} is registered with {ip}", "Add {c}", lambda s, v: find(s["clients"], name=v["c"]).get("ip") == v["ip"], "{c} is not registered with {ip}")],
    steps=lambda v: [("add_client", {"name": v["c"], "ip": v["ip"]})])


def add_op(s, user, c):
    client(s, c)
    sec = x(s)["security"]
    sec["users"].append({"name": user, "role": "Master"})
    sec["associations"].append({"user": user, "role": "Master", "entity": {"type": "commcell", "name": ""}})


fam("commserve", "leaver", V(("jsmith", "cs-sec1"), ("mgarcia", "cs-sec2"), ("tnguyen", "cs-sec3"), ("akhan", "cs-sec4"), keys="user c"),
    title="The departed administrator {user} is still Master on the CommCell",
    ticket="{user} left the company but still holds the Master role on the whole CommCell.",
    goal="{user} has no association on the CommCell.",
    fix="Security -> remove the Master association of {user}.", look="List the security associations.", approach="Remove that one association.",
    learn="Leavers keep access until the association is removed",
    setup=lambda s, v: add_op(s, v["user"], v["c"]),
    checks=[("gone", "{user} has no access to the CommCell", "Remove the association", lambda s, v: not ops.user_can(s, v["user"], "View", v["c"]), "{user} still has access")],
    keep=[(lambda s, v: any(u["name"] == "admin" for u in x(s)["security"]["users"]), "the admin account must stay")],
    steps=lambda v: [("assoc_remove", {"user": v["user"], "role": "Master", "entity_type": "commcell", "entity": ""})])

fam("commserve", "clientactivity", V(("cs-act5",), ("cs-act6",), ("cs-act7",), ("cs-act8",), keys="c"),
    title="Backup activity is disabled for {c} on the CommServe",
    ticket="{c} was excluded from backups during a migration and was never re-enabled.",
    goal="Backup activity is enabled for {c}.",
    fix="Client {c} -> Activity control -> enable Backup.", look="Read the activity control of {c}.", approach="Re-enable backup for this client only.",
    learn="Activity control overrides every schedule",
    setup=lambda s, v: (client(s, v["c"]), x(s)["activity"]["clients"].update({v["c"]: {"backup": False}})),
    checks=[("on", "Backup activity is enabled for {c}", "Enable it", lambda s, v: x(s)["activity"]["clients"][v["c"]].get("backup") is True, "backup is still disabled for {c}")],
    steps=lambda v: [("set_activity", {"scope": "client", "client": v["c"], "operation": "backup", "enabled": True})])
