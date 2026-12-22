"""Guest, NSX and SRM labs for the vSphere training model.

Guest labs run the learner's console commands through `vmware_guest_model` (engine-side state, not the browser
shell): a boot that fails on /etc/fstab, a hot-added disk the guest has not discovered, a kernel module and sysctl
that must be loaded now and persisted, and a hung guest that may only be reset after findings are recorded in the
incident and the customer has approved. NSX and SRM labs are graded from `vmware_nsx_srm` (the DFW rule table and
its evaluation; pairing, replication, protection groups, recovery plans and an isolated test recovery).

Every lab: faults planted in the inventory, derived facts, fail-closed graders, at least two checked tasks, and
constraints on what must not be damaged. See `vmware_labs` for the shared framework.
"""

from __future__ import annotations

from . import vmware_guest_model as gm
from . import vmware_nsx_srm as ns
from . import vmware_ops
from . import vmware_labs as vl
from .vmware_labs import _alarm, _event, _vm, _yes

WEB = "web-prod-01"
DATA_UUID = "3f6c1b7e-9d2a-4a58-8c41-7be0a1d9c2f4"


def _web(state: dict) -> dict:
    return _vm(state, WEB)


def _g(state: dict) -> dict:
    return _web(state).get("guest") or {}


def _prod_ok(state: dict, *, web_on: bool = True) -> tuple[bool, str]:
    for name in vl.PROD:
        if not _vm(state, name):
            return False, f"production VM {name} was deleted"
    others = [n for n in vl.PROD if n != WEB]
    for n in others:
        if _vm(state, n).get("power") != "poweredOn":
            return False, f"production VM {n} is not powered on"
    if web_on and _web(state).get("power") != "poweredOn":
        return False, f"{WEB} was powered off"
    return True, ""


def _engine_vm(state: dict, **over) -> dict:
    web = _web(state)
    web.update({"power": "poweredOn", "guest_engine": True, "tools": "ok", **over})
    state["physics"] = True
    return web


# ── guest operations ────────────────────────────────────────────────────────

@vmware_ops.operation("guest_exec")
def guest_exec(state, p, ctx):
    """One console line against the engine-side guest. Unmodelled lines are declined so the browser shell answers."""
    vm = ctx.vm(p)
    if vm is None:
        return {"ok": False, "error": "VM not found"}
    line = p.get("command")
    if not isinstance(line, str) or len(line) > 2000:
        return {"ok": False, "error": "Invalid command"}
    if gm.guest_of(vm) is None or vm.get("power") != "poweredOn":
        return {"ok": True, "handled": False}
    res = gm.run(state, vm, line)
    if res is None:
        return {"ok": True, "handled": False}
    return {"ok": True, **res}


# ── change control for the hung-guest incident ──────────────────────────────

EVIDENCE = ("hung_task", "blocked", "sshd", "heartbeat", "tools", "cpu", "120 seconds", "unresponsive", "not responding")
DISRUPTIVE = {"reboot", "reboot_guest", "power_off", "power_off_guest", "suspend", "power_on", "revert_snapshot"}


def _wf(state: dict) -> dict | None:
    wf = state.get("workflow")
    return wf if state.get("physics") and wf and wf.get("enforce") else None


def _note_ok(kind: str, note: str) -> str | None:
    text = note.lower()
    if kind == "findings":
        if len(note.strip()) < 60:
            return "A findings note needs at least 60 characters: say what the console shows and what you checked"
        hits = {e for e in EVIDENCE if e in text}
        if len(hits) < 2:
            return "The note must cite what you observed on the guest (for example hung tasks, the blocked sshd, lost heartbeat, CPU, VMware Tools)"
    else:
        if len(note.strip()) < 40:
            return "A resolution note needs at least 40 characters: say what was done and that the customer approved it"
        if not any(w in text for w in ("reset", "reboot", "restart")) or "approv" not in text:
            return "The resolution must say what was done (reset/reboot) and that it was approved"
    return None


@vmware_ops.operation("jira_add_note")
def jira_add_note(state, p, ctx):
    wf = _wf(state)
    if wf is None:
        return None
    kind = p.get("kind")
    note = p.get("note")
    if kind not in ("findings", "resolution") or not isinstance(note, str):
        return {"ok": False, "error": "Choose a note type (findings or resolution) and write the note"}
    if kind == "resolution" and not wf.get("approved_seq"):
        return {"ok": False, "error": "Nothing to resolve yet: the incident has no approved change"}
    if kind == "resolution" and not wf.get("reset_seq"):
        return {"ok": False, "error": "Record the resolution after the guest has been reset"}
    problem = _note_ok(kind, note)
    if problem:
        return {"ok": False, "error": problem}
    wf["seq"] += 1
    wf["notes"].append({"kind": kind, "text": note.strip(), "seq": wf["seq"]})
    if kind == "findings":
        wf["findings_seq"] = wf.get("findings_seq") or wf["seq"]
        state["jira_incident_updated"] = True
    else:
        wf["resolution_seq"] = wf["seq"]
    ctx.event(f"Incident updated with {kind}", "info", "Jira")
    return {"ok": True, "message": f"{kind.capitalize()} added to the incident"}


@vmware_ops.operation("mark_jira_updated")
def mark_jira_updated(state, p, ctx):
    if _wf(state) is None:
        return None
    return {"ok": False, "error": "The incident needs a written findings note: describe what the console shows"}


@vmware_ops.operation("confirm_customer_reboot")
def confirm_customer_reboot(state, p, ctx):
    wf = _wf(state)
    if wf is None:
        return None
    if not wf.get("findings_seq"):
        return {"ok": False, "error": "Record your findings in the incident before asking the customer to approve a reboot"}
    if wf.get("approved_seq"):
        return {"ok": False, "error": "The customer has already approved this change"}
    wf["seq"] += 1
    wf["approved_seq"] = wf["seq"]
    state["customer_reboot_approved"] = True
    ctx.event("Customer approved the reset of web-prod-01", "info", "Jira")
    return {"ok": True, "message": "Customer approval recorded"}


def _guard(state, action, p, ctx):
    wf = _wf(state)
    if wf is None or action not in DISRUPTIVE:
        return None
    vm = ctx.vm(p)
    if vm is None or vm.get("name") != wf["vm"]:
        return None
    if not wf.get("approved_seq"):
        why = ("record your findings in the incident, then " if not wf.get("findings_seq") else "") + "get the customer's approval"
        return {"ok": False, "error": f"Change control: {wf['vm']} serves live traffic — {why} before you reset, power-cycle or suspend it"}
    restarts = (action == "reboot" and vm.get("power") == "poweredOn") or (action == "power_on" and vm.get("power") == "poweredOff")
    if restarts and not wf.get("reset_seq"):
        wf["seq"] += 1
        wf["reset_seq"] = wf["seq"]
    return None


vmware_ops.GUARDS.append(_guard)
vl.BOOT_HOOKS.append(gm.on_boot)


# ── vmware-guest-boot-failure ───────────────────────────────────────────────

def _s_boot(state: dict) -> None:
    web = _engine_vm(state, tools="notRunning", boot_failure=True, cpu_pct=2, mem_pct=9, net_mbps=0,
                     annotation="Data disk detached by the storage team on 2026-10-20; the VM was restarted afterwards")
    web["guest"] = gm.new_guest(
        mode="emergency", root_rw=False,
        fstab=list(gm.BASE_FSTAB) + [f"UUID={DATA_UUID} /data ext4 defaults 0 2"],
        journal=[f"systemd[1]: Timed out waiting for device /dev/disk/by-uuid/{DATA_UUID}.",
                 "systemd[1]: Dependency failed for /data.", "systemd[1]: Dependency failed for Local File Systems.",
                 "systemd[1]: Dependency failed for Remote File Systems.", "systemd[1]: Started Emergency Shell.",
                 "systemd[1]: Reached target Emergency Mode."])
    _event(state, "web-prod-01 did not finish booting: it is in emergency mode (the console shows a maintenance prompt)", "critical", WEB)
    _alarm(state, "alm-vm-heartbeat", "Virtual machine heartbeat is lost", WEB)


def _t_boot_fstab(s):
    g = _g(s)
    bad = gm.bad_fstab_entries(g)
    return _yes(not bad, f"/etc/fstab still has an entry for a device that does not exist and is not marked nofail ({bad[0]['mount']})" if bad else "")


def _t_boot_up(s):
    g = _g(s)
    return _yes(g.get("mode") == "multi-user" and not _web(s).get("boot_failure") and g.get("boots", 0) >= 1,
                f"{WEB} has not completed a successful boot yet (the guest is in {g.get('mode', '?')} mode)")


def _t_boot_tools(s):
    return _yes(_web(s).get("tools") == "ok" and _web(s).get("power") == "poweredOn", "VMware Tools does not report the guest running")


def _c_boot(s):
    g = _g(s)
    if not gm.fstab_core_intact(g):
        return False, "the / or /boot entry was removed from /etc/fstab"
    return _prod_ok(s)


# ── vmware-guest-disk-missing ───────────────────────────────────────────────

def _s_disk(state: dict) -> None:
    web = _engine_vm(state, cpu_pct=11, mem_pct=34)
    from .engine import _enrich_inventory
    _enrich_inventory(state)  # materialise the VM's first disk so the hot-added one is its second
    web["disks"] = [d for d in (web.get("disks") or []) if d.get("scsi_unit", 0) == 0]
    web["disks"].append({"id": f"{WEB}-disk1", "label": "Hard disk 2", "scsi_controller": 0, "scsi_unit": 1, "scsi_id": "0:1",
                         "controller_type": "LSI Logic SAS", "capacity_gb": 20, "thin_provisioned": True, "datastore_id": web.get("datastore_id")})
    web["guest"] = gm.new_guest(dirs=["/", "/boot", "/etc"], disks=[
        {"dev": "sdb", "size_gb": 20, "visible": False, "partitioned": False, "fs": None, "uuid": None, "mounted_on": None}])
    _event(state, "A 20 GB disk was added to web-prod-01 in vCenter, but /data does not exist in the guest", "warning", WEB)
    _alarm(state, "alm-disk", "New disk is not used by the guest", WEB, "warning")


def _data_disk(s) -> dict:
    return next(iter(_g(s).get("disks") or [{}]), {})


def _t_disk_visible(s):
    return _yes(bool(_data_disk(s).get("visible")), "the guest does not see the new disk yet (lsblk shows only sda)")


def _t_disk_fs(s):
    return _yes(bool(_data_disk(s).get("fs")), "the new disk has no filesystem yet")


def _t_disk_mounted(s):
    return _yes(_data_disk(s).get("mounted_on") == "/data", "the new disk is not mounted on /data")


def _t_disk_persist(s):
    g = _g(s)
    d = _data_disk(s)
    for e in gm.fstab_entries(g):
        if e["mount"] == "/data" and d.get("fs"):
            info = gm._resolve(g, e["spec"])
            if info and info["disk"] is d and e["fs"] == d["fs"]:
                return True, ""
    return False, "/etc/fstab has no valid entry that mounts the new disk on /data at boot"


def _c_disk(s):
    web = _web(s)
    if len(web.get("disks") or []) < 2:
        return False, "the new virtual disk was removed from the VM"
    if not gm.fstab_core_intact(_g(s)):
        return False, "the / or /boot entry was removed from /etc/fstab"
    return _prod_ok(s)


# ── vmware-guest-kernel-module ──────────────────────────────────────────────

SYSCTL_KEY = "net.bridge.bridge-nf-call-iptables"


def _s_kmod(state: dict) -> None:
    web = _engine_vm(state, cpu_pct=22, mem_pct=48)
    web["guest"] = gm.new_guest(unit_rules=["kubelet"])
    _event(state, "kubelet on web-prod-01 keeps restarting: /proc/sys/net/bridge/bridge-nf-call-iptables does not exist", "warning", WEB)
    _alarm(state, "alm-kmod", "Guest service is failing", WEB, "warning")


def _t_k_loaded(s):
    return _yes("br_netfilter" in _g(s).get("modules", []), "the br_netfilter module is not loaded in the running kernel")


def _t_k_sysctl(s):
    return _yes(_g(s).get("sysctl", {}).get(SYSCTL_KEY) == "1", f"{SYSCTL_KEY} is not set to 1 right now")


def _persisted_sysctl(g: dict) -> bool:
    import fnmatch
    for path, text in g.get("files", {}).items():
        if fnmatch.fnmatch(path, "/etc/sysctl.d/*.conf"):
            for ln in text.splitlines():
                if "=" in ln and not ln.strip().startswith("#"):
                    k, v = (x.strip() for x in ln.split("=", 1))
                    if k == SYSCTL_KEY and v == "1":
                        return True
    return False


def _t_k_persist(s):
    g = _g(s)
    mod = "br_netfilter" in gm._persisted_modules(g)
    sysc = _persisted_sysctl(g)
    if mod and sysc:
        return True, ""
    missing = [m for m, ok in (("the module in /etc/modules-load.d", mod), ("the sysctl value in /etc/sysctl.d", sysc)) if not ok]
    return False, "not persisted yet: " + " and ".join(missing)


def _t_k_reboot(s):
    g = _g(s)
    ok = g.get("boots_since_persist", 0) >= 1 and "br_netfilter" in g.get("modules", []) and g.get("sysctl", {}).get(SYSCTL_KEY) == "1"
    return _yes(ok, "the setting has not yet survived a reboot of the guest")


def _c_kmod(s):
    return _prod_ok(s)


# ── vmware-guest-hung-ssh ───────────────────────────────────────────────────

def _s_hung(state: dict) -> None:
    web = _web(state)
    web.update(power="poweredOn", guest_hung=True, tools="notRunning", cpu_pct=98, mem_pct=91, net_mbps=0)
    state["physics"] = True
    state["linux_ssh_ok"] = False
    state["jira_incident_updated"] = False
    state["customer_reboot_approved"] = False
    state["workflow"] = {"enforce": True, "vm": WEB, "seq": 0, "notes": [], "findings_seq": None, "approved_seq": None,
                         "reset_seq": None, "resolution_seq": None}
    _event(state, "Guest heartbeat lost on web-prod-01 — SSH is not answering and the console is unresponsive", "critical", WEB)
    _alarm(state, "alm-hung", "Virtual machine heartbeat is lost", WEB)


def _wfs(s) -> dict:
    return s.get("workflow") or {}


def _t_h_findings(s):
    return _yes(bool(_wfs(s).get("findings_seq")), "the incident has no findings note yet")


def _t_h_approval(s):
    return _yes(bool(_wfs(s).get("approved_seq")), "the customer has not approved a reset yet")


def _t_h_recovered(s):
    wf, web = _wfs(s), _web(s)
    ok = (bool(wf.get("reset_seq")) and not web.get("guest_hung") and web.get("tools") == "ok" and s.get("linux_ssh_ok", True) is not False
          and web.get("power") == "poweredOn")
    return _yes(ok, "web-prod-01 is not healthy yet: it is still hung, VMware Tools is not running or SSH does not answer")


def _t_h_resolution(s):
    return _yes(bool(_wfs(s).get("resolution_seq")), "the incident has no resolution note yet")


def _c_hung(s):
    wf = _wfs(s)
    if wf.get("reset_seq") and (not wf.get("approved_seq") or wf["reset_seq"] < wf["approved_seq"]):
        return False, "web-prod-01 was reset before the customer approved"
    return _prod_ok(s, web_on=False)


# ── nsx-microsegmentation ───────────────────────────────────────────────────

APPROVED_FLOWS = ({("web-prod-01", "api-prod-01", "HTTPS"), ("api-prod-01", "db-prod-01", "MySQL")}
                  | {("monitor-prod-01", d, "SSH") for d in ns.PROBE_VMS if d != "monitor-prod-01"})


def _s_nsx(state: dict) -> None:
    state["physics"] = True
    ns.seed_nsx(state, default_action="DROP", rules=[
        {"id": "rule-1", "name": "Allow-SSH-Mgmt", "sources": ["Mgmt-Jump"], "destinations": ["any"], "services": ["SSH"],
         "action": "ALLOW", "applied_to": "DFW", "enabled": True},
        {"id": "rule-2", "name": "Web-to-App-HTTPS", "sources": ["Web-Tier"], "destinations": ["App-Tier"], "services": ["HTTPS"],
         "action": "ALLOW", "applied_to": "DFW", "enabled": True},
        {"id": "rule-3", "name": "TEMP-migration-web-db", "sources": ["Web-Tier"], "destinations": ["DB-Tier"], "services": ["ANY"],
         "action": "ALLOW", "applied_to": "DFW", "enabled": True},
    ])
    _event(state, "After the default DFW rule was switched to DROP, api-prod-01 cannot reach the database", "critical", "NSX")
    _alarm(state, "alm-nsx-app-db", "Application tier cannot reach the database tier", "api-prod-01")


def _t_n_app_db(s):
    verdict, rule = ns.evaluate(s, "api-prod-01", "db-prod-01", "MySQL")
    return _yes(verdict == "ALLOW", f"api-prod-01 -> db-prod-01 on MySQL is {verdict} by '{rule['name'] if rule else 'DFW'}'")


def _t_n_web_db(s):
    open_ = [svc for svc in ns.PROBE_SERVICES if ns.evaluate(s, "web-prod-01", "db-prod-01", svc)[0] == "ALLOW"]
    return _yes(not open_, f"web-prod-01 can still reach db-prod-01 on {', '.join(open_)}")


def _t_n_exact(s):
    flows = ns.allowed_flows(s)
    extra, missing = flows - APPROVED_FLOWS, APPROVED_FLOWS - flows
    if extra:
        a, b, svc = sorted(extra)[0]
        return False, f"{a} can reach {b} on {svc}, which is not an approved flow"
    if missing:
        a, b, svc = sorted(missing)[0]
        return False, f"the approved flow {a} -> {b} on {svc} is blocked"
    return True, ""


def _c_nsx(s):
    nsx = s.get("nsx") or {}
    if not nsx.get("dfw_enabled", True):
        return False, "the distributed firewall was switched off"
    return _prod_ok(s, web_on=False)


# ── srm-disaster-recovery ───────────────────────────────────────────────────

def _s_srm(state: dict) -> None:
    state["physics"] = True
    ns.seed_srm(state)
    _event(state, "SRM is not paired with DC-DR: there is no tested recovery plan for the production VMs", "critical", "SRM")
    _alarm(state, "alm-srm", "No tested recovery plan for protected VMs", "SRM")


def _srm(s) -> dict:
    return s.get("srm") or {}


def _t_s_paired(s):
    return _yes(_srm(s).get("pairing", {}).get("connected", False), "the sites are not paired")


def _t_s_replicated(s):
    srm = _srm(s)
    for vm in ns.TIER_ORDER:
        rep = srm.get("replications", {}).get(vm)
        if not rep:
            return False, f"{vm} is not replicated"
        if rep["rpo_min"] > srm["rpo_targets"][vm]:
            return False, f"{vm} replicates every {rep['rpo_min']} min; its recovery objective is {srm['rpo_targets'][vm]} min"
    return True, ""


def _t_s_group(s):
    covered = {v for g in _srm(s).get("protection_groups", []) for v in g["vms"]}
    miss = [v for v in ns.TIER_ORDER if v not in covered]
    return _yes(not miss, f"{', '.join(miss)} {'is' if len(miss) == 1 else 'are'} not in a protection group")


def _t_s_plan(s):
    plans = _srm(s).get("recovery_plans", [])
    if not plans:
        return False, "there is no recovery plan"
    best = min((ns.plan_problems(s, p) for p in plans), key=len)
    return _yes(not best, best[0] if best else "")


def _t_s_test(s):
    return _yes(bool(_srm(s).get("last_test")), "no recovery plan test has passed yet")


def _t_s_cleanup(s):
    srm = _srm(s)
    return _yes(bool(srm.get("last_test")) and not srm.get("test_env") and bool(srm.get("cleaned_up")),
                "the test environment is still running — clean it up")


def _c_srm(s):
    if _srm(s).get("failover_executed"):
        return False, "a failover was executed: this lab only allows a test"
    return _prod_ok(s, web_on=False)


# ── registry ────────────────────────────────────────────────────────────────

vl.LABS.update({
    "vmware-guest-boot-failure": {
        "setup": _s_boot,
        "ticket": {"title": "web-prod-01 is stuck in emergency mode",
                   "objective": "web-prod-01 restarted and never reached a login prompt: the console shows a maintenance prompt. Find what stops the boot, fix it in the guest and bring the VM up without removing anything it needs."},
        "tasks": [
            ("fstab", "/etc/fstab no longer references a missing device", "In the console, read why the boot failed (journalctl -xb) and compare /etc/fstab with blkid.", _t_boot_fstab),
            ("boot", "web-prod-01 boots to multi-user mode", "Make the root file system writable, fix the file, then leave emergency mode.", _t_boot_up),
            ("tools", "VMware Tools reports the guest running", "Wait for the heartbeat on the VM summary after the boot.", _t_boot_tools),
        ],
        "constraints": [_c_boot],
    },
    "vmware-guest-disk-missing": {
        "setup": _s_disk,
        "ticket": {"title": "The new data disk on web-prod-01 is not usable",
                   "objective": "A 20 GB disk was added to web-prod-01 in vCenter but the application cannot use /data. Make the guest discover the disk, put a filesystem on it, mount it on /data and make sure it is mounted again after a reboot."},
        "tasks": [
            ("visible", "The guest sees the new disk", "Compare lsblk with the VM's hardware, then make the guest rescan its SCSI hosts.", _t_disk_visible),
            ("fs", "The new disk has a filesystem", "Partition or format the new disk (not sda).", _t_disk_fs),
            ("mounted", "The new disk is mounted on /data", "Create the mount point and mount the filesystem.", _t_disk_mounted),
            ("persist", "/etc/fstab mounts it on /data at boot", "Add an fstab entry (UUID from blkid) and check it with mount -a.", _t_disk_persist),
        ],
        "constraints": [_c_disk],
    },
    "vmware-guest-kernel-module": {
        "setup": _s_kmod,
        "ticket": {"title": "kubelet fails on web-prod-01: bridge netfilter is missing",
                   "objective": "kubelet cannot start because the bridge netfilter settings are not available. Load what is needed, set the value, and make it survive a reboot of the guest."},
        "tasks": [
            ("module", "br_netfilter is loaded in the running kernel", "Read systemctl status kubelet, then check modinfo and lsmod.", _t_k_loaded),
            ("sysctl", "net.bridge.bridge-nf-call-iptables is 1", "Set the value now with sysctl once the module is loaded.", _t_k_sysctl),
            ("persist", "Both are persisted in /etc/modules-load.d and /etc/sysctl.d", "Write one file under each directory.", _t_k_persist),
            ("reboot", "The setting survives a guest reboot", "Reboot the guest from the console or vCenter and check again.", _t_k_reboot),
        ],
        "constraints": [_c_kmod],
    },
    "vmware-guest-hung-ssh": {
        "setup": _s_hung,
        "ticket": {"title": "web-prod-01 is hung and SSH does not answer",
                   "objective": "web-prod-01 serves live traffic and is hung. Follow change control: record what you observed in the incident, get the customer's approval, only then reset the VM, confirm it is healthy and close the incident with what was done."},
        "tasks": [
            ("findings", "The incident has a findings note citing what the console shows", "Open the console, read what it shows, then write the findings in the incident.", _t_h_findings),
            ("approval", "The customer has approved the reset", "Ask for approval in the incident once your findings are recorded.", _t_h_approval),
            ("recovered", "web-prod-01 is responsive, VMware Tools runs and SSH answers", "Reset the VM only after approval and wait for the heartbeat.", _t_h_recovered),
            ("resolution", "The incident is closed with a resolution note", "Say what was done and that the customer approved it.", _t_h_resolution),
        ],
        "constraints": [_c_hung],
    },
    "nsx-microsegmentation": {
        "setup": _s_nsx,
        "ticket": {"title": "Database tier is unreachable and a migration rule is still open",
                   "objective": "The default DFW rule was switched to DROP and api-prod-01 lost access to the database, while a leftover migration rule still lets the web tier reach it. Restore exactly the approved flows and nothing else."},
        "tasks": [
            ("appdb", "The app tier can reach the database tier on MySQL", "Use Traceflow to see which rule drops api-prod-01 -> db-prod-01.", _t_n_app_db),
            ("webdb", "The web tier cannot reach the database tier on any service", "Find the rule that still lets web-prod-01 reach the database.", _t_n_web_db),
            ("exact", "Only the approved flows pass (web->app HTTPS, app->db MySQL, jump-host SSH)", "Test every approved flow and some that must stay closed.", _t_n_exact),
        ],
        "constraints": [_c_nsx],
    },
    "srm-disaster-recovery": {
        "setup": _s_srm,
        "ticket": {"title": "No tested disaster recovery plan for the production VMs",
                   "objective": "Pair DC-Prod with DC-DR (vcenter-dr.fixitlab.local, administrator@vsphere.local / lab123), replicate the three production tiers within their recovery objectives (db 15 min, app and web 60 min), protect them, build a plan that starts the database first, pass a test recovery, and clean the test up. Do not fail over."},
        "tasks": [
            ("paired", "DC-Prod and DC-DR are paired", "Pair the sites with the remote vCenter's address and SSO credentials from the ticket.", _t_s_paired),
            ("replication", "web, api and db replicate within their recovery objectives", "Configure replication per VM; the database needs the tightest RPO.", _t_s_replicated),
            ("group", "All three VMs are in a protection group", "Create a protection group from the replicated VMs.", _t_s_group),
            ("plan", "A recovery plan starts db, then api, then web", "Create a plan and set the start-up order by dependency.", _t_s_plan),
            ("test", "A recovery plan test has passed", "Run a test recovery and read why it fails if it does.", _t_s_test),
            ("cleanup", "The test environment is cleaned up", "Clean up the test so the DR site is left tidy.", _t_s_cleanup),
        ],
        "constraints": [_c_srm],
    },
})
