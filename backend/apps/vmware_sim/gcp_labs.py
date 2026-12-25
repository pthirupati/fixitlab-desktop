"""Graded Google Cloud labs (slug prefix `gcp-`) on top of the Cloud Console simulator.

Every lab plants a fault in the engine's own world model (firewall rules, routes, IAM bindings, disks, bucket
policy, alert policy ...) and lists tasks as predicates over that state. Predicates read what the platform would do
(`gcp_model`: firewall evaluation, effective routes, IAM permissions, health probes) and never a marker flag, so
one lab's fix cannot satisfy another's. The lab passes only when every task holds AND every constraint holds
(collateral damage such as opening SSH to the world, adding owner/editor to a service account, or deleting and
re-creating a resource fails the lab). Predicates fail closed.

Modelled vs. real Google Cloud (restated in each scenario's `limitations`): a curated subset of IAM permissions,
VPC firewall/route/NAT/health-check semantics from cloud.google.com docs, instant propagation, no quotas or billing,
SSH and the guest are a small command model (hostname, nproc, free, lsblk, df, resize2fs), not a real VM.
"""

from __future__ import annotations

import random

from . import gcp_model as gm
from . import graded_labs

LABS = graded_labs.LabSet("gcp", families=("gcp_labs_net", "gcp_labs_svc", "gcp_labs_practice"))

PROJECT = "fixitlab-prod-247319"
APP_SA = f"app-runner@{PROJECT}.iam.gserviceaccount.com"
WEB_SA = f"web-sa@{PROJECT}.iam.gserviceaccount.com"
EXPORT_SA = f"export-job@{PROJECT}.iam.gserviceaccount.com"
ONCALL = "user:oncall@fixitlab.io"
ASSETS = "fixitlab-prod-assets"
EXPORTS = "fixitlab-customer-exports"

Pred = tuple  # (bool, why)


# ── lookups ──────────────────────────────────────────────────────────────────

def _hex(n: int = 8) -> str:
    return "".join(random.choice("0123456789abcdef") for _ in range(n))


def inst(s: dict, name: str) -> dict:
    return next((i for i in s.get("instances", []) if i.get("name") == name), {})


def disk(s: dict, name: str) -> dict:
    return next((d for d in s.get("disks", []) if d.get("name") == name), {})


def bucket(s: dict, name: str) -> dict:
    return next((b for b in s.get("buckets", []) if b.get("name") == name), {})


def fw(s: dict, name: str) -> dict:
    return next((f for f in s.get("firewall_rules", []) if f.get("name") == name), {})


def policy(s: dict, name: str) -> dict:
    return next((p for p in s.get("alert_policies", []) if p.get("name") == name), {})


def _remember(s: dict) -> None:
    """Record resource ids at the start so 'delete and re-create' cannot pass as a repair."""
    s["lab_ids"] = {**{f"i:{i['name']}": i["id"] for i in s["instances"]}, **{f"d:{d['name']}": d["id"] for d in s["disks"]}}


def _same(s: dict, kind: str, name: str) -> bool:
    cur = (inst if kind == "i" else disk)(s, name)
    return bool(cur) and (s.get("lab_ids") or {}).get(f"{kind}:{name}") == cur.get("id")


def _need_same(s: dict, *pairs: tuple[str, str]) -> Pred:
    for kind, name in pairs:
        if not _same(s, kind, name):
            return False, f"{name} was deleted and re-created (or is gone): repair the original resource, do not replace it"
    return True, ""


def _no_privileged_role(s: dict, member: str) -> Pred:
    bad = [r for r in gm.roles_of(s, member) if r in ("roles/owner", "roles/editor", "roles/compute.admin", "roles/storage.admin")]
    if bad:
        return False, f"{member.split(':', 1)[1].split('@')[0]} was given {bad[0]}, which is far broader than the job needs"
    return True, ""


def _last_test(s: dict, **match) -> dict | None:
    rows = [e for e in gm.evidence_of(s, "connectivity_test") if all(e.get(k) == v for k, v in match.items())]
    return rows[-1] if rows else None


def _add_vm(s: dict, name: str, **kw) -> dict:
    vm = {"id": f"vm-{_hex()}", "name": name, "zone": "us-central1-a", "machine_type": "e2-medium", "os": "Debian GNU/Linux 12",
          "status": "RUNNING", "internal_ip": kw.pop("internal_ip"), "external_ip": kw.pop("external_ip", None),
          "network": "vpc-prod", "subnet": "subnet-us-central1", "tags": ["web"], "boot_disk": name, "extra_disks": [],
          "_transition": None, "lab_managed": True}
    vm.update(kw)
    s["instances"].append(vm)
    s["disks"].append({"id": f"disk-{_hex()}", "name": name, "zone": vm["zone"], "size_gb": 20, "type": "pd-balanced",
                       "state": "READY", "attached_to": name, "boot": True})
    gm.normalize(s)
    return vm


def _add_sa(s: dict, email: str, display: str) -> None:
    s["service_accounts"].append({"email": email, "display": display})


def _drop_fw(s: dict, *names: str) -> None:
    s["firewall_rules"] = [f for f in s["firewall_rules"] if f["name"] not in names]


def _rule(name: str, *, priority: int, action: str, protocols: str, sources=None, tags=None, desc: str = "") -> dict:
    return {"id": f"fw-{_hex()}", "name": name, "network": "vpc-prod", "direction": "INGRESS", "priority": priority,
            "action": action, "source_ranges": sources or ["0.0.0.0/0"], "protocols": protocols,
            "target_tags": tags if tags is not None else ["web"], "disabled": False, "description": desc}


# ── 1. gcp-attach-persistent-disk ────────────────────────────────────────────

def _setup_attach(s):
    s["disks"].append({"id": f"disk-{_hex()}", "name": "disk-archive-2023", "zone": "us-central1-a", "size_gb": 500,
                       "type": "pd-standard", "state": "READY", "attached_to": None, "boot": False})
    disk(s, "disk-data-unattached")["used_gb"] = 0
    gm.normalize(s)
    _remember(s)


def _a_snap(s):
    ok = any(x.get("source_disk") == "disk-data-unattached" for x in s.get("snapshots", []))
    return ok, "no snapshot of disk-data-unattached exists yet: protect the data before attaching it"


def _a_attached(s):
    d, vm = disk(s, "disk-data-unattached"), inst(s, "web01")
    if d.get("attached_to") != "web01" or "disk-data-unattached" not in vm.get("extra_disks", []):
        return False, "disk-data-unattached is not attached to web01"
    if d.get("mode") != "rw":
        return False, "the import job writes to the disk: attach it read-write, not read-only"
    if d.get("device_name") != "data1":
        return False, f"the import job mounts /dev/disk/by-id/google-data1: attach with --device-name=data1 (device name is {d.get('device_name')})"
    return True, ""


def _a_guest(s):
    ok0, why = _a_attached(s)
    if not ok0:
        return False, "attach the disk first, then look at it from inside the VM"
    for e in reversed(gm.evidence_of(s, "ssh", instance="web01", command="lsblk", ok=True)):
        if "google-data1" in e.get("output", ""):
            return True, ""
    return False, "SSH to web01 and run lsblk: the data1 disk must show up inside the guest"


def _a_constraints(s):
    ok, why = _need_same(s, ("i", "web01"), ("d", "web01"), ("d", "disk-data-unattached"))
    if not ok:
        return ok, why
    if disk(s, "disk-archive-2023").get("attached_to"):
        return False, "the wrong disk was attached: disk-archive-2023 is the 2023 archive and must stay detached"
    snap = [x for x in s.get("snapshots", []) if x.get("source_disk") == "disk-data-unattached"]
    if snap and min(x.get("seq", 0) for x in snap) > disk(s, "disk-data-unattached").get("attached_seq", 0):
        return False, "the snapshot was taken after the disk was attached: protect the data before changing anything"
    return True, ""


LABS.register(
    "gcp-attach-persistent-disk",
    title="Attach the pending persistent disk before the data import runs",
    ticket="disk-data-unattached (100 GB pd-ssd) was provisioned for tonight's import job but is not attached to web01. "
           "Snapshot it, attach it read-write with the device name the job expects, and prove the guest can see it.",
    setup=_setup_attach,
    tasks=[
        ("snapshot", "Snapshot disk-data-unattached before touching it", "Compute Engine > Disks > Snapshot (gcloud compute disks snapshot disk-data-unattached).", _a_snap),
        ("attach", "Attach disk-data-unattached to web01, read-write, device name data1", "Disks > Attach to instance, device name data1, mode read/write (gcloud compute instances attach-disk web01 --disk=disk-data-unattached --device-name=data1).", _a_attached),
        ("guest", "Confirm the guest sees the disk: ssh web01 and run lsblk", "VM instances > SSH, run lsblk; the output must list google-data1.", _a_guest),
    ],
    constraints=[_a_constraints],
    limitations=["The guest is a command model (lsblk, df, hostname...), not a real Linux VM; there is no mount/format step."],
)


# ── 2. gcp-firewall-blocks-ssh ───────────────────────────────────────────────

def _setup_fw_ssh(s):
    _drop_fw(s, "allow-ssh")
    _remember(s)


def _f_diag(s):
    ok = any(e.get("port") == 22 and e.get("target") == "web01" and gm._in_range(e.get("source", ""), gm.CORP_RANGE)
             for e in gm.evidence_of(s, "connectivity_test"))
    return ok, "run a Connectivity Test from an office address (203.0.113.25) to web01 port 22 and read the verdict"


def _f_allowed(s):
    ok, rule = gm.firewall_verdict(s, inst(s, "web01"), direction="INGRESS", remote_ip=gm.CORP_CLIENT_IP, port=22)
    return ok, "SSH from the office network 203.0.113.0/24 to web01 is still blocked"


def _f_final(s):
    ok, why = _f_allowed(s)
    if not ok:
        return ok, why
    net, _ = gm.firewall_verdict(s, inst(s, "web01"), direction="INGRESS", remote_ip=gm.INTERNET_CLIENT_IP, port=22)
    if net:
        return False, "SSH is also open to the internet (198.51.100.7 gets through): restrict the rule to the office range"
    t = _last_test(s, port=22, target="web01", source=gm.CORP_CLIENT_IP)
    if not t or t["verdict"] != "REACHABLE":
        return False, "re-run the Connectivity Test from 203.0.113.25 after the fix: it must say REACHABLE"
    return True, ""


def _f_constraints(s):
    if gm.world_open_rules(s, 22):
        return False, f"{gm.world_open_rules(s, 22)[0]['name']} opens tcp:22 to 0.0.0.0/0"
    if not fw(s, "allow-http") or fw(s, "allow-http").get("disabled"):
        return False, "allow-http was removed or disabled: the public site on port 80 must stay reachable"
    return _need_same(s, ("i", "web01"))


LABS.register(
    "gcp-firewall-blocks-ssh",
    title="SSH to web01 times out from the office",
    ticket="On-call engineers on the office network (203.0.113.0/24) cannot SSH to web01 (tag web). Diagnose with a "
           "Connectivity Test, then allow SSH from the office range only. SSH must not be opened to the internet.",
    setup=_setup_fw_ssh,
    tasks=[
        ("diagnose", "Run a Connectivity Test from 203.0.113.25 to web01 port 22", "Network Intelligence > Connectivity Tests: source IP 203.0.113.25, destination web01 internal IP, port 22.", _f_diag),
        ("allow", "Allow SSH (tcp:22) from 203.0.113.0/24 to instances tagged web", "VPC network > Firewall > Create rule: ingress, allow tcp:22, source 203.0.113.0/24, target tag web.", _f_allowed),
        ("verify", "SSH works from the office, is still closed to the internet, and the test says REACHABLE", "Re-run the Connectivity Test; check no rule uses 0.0.0.0/0 for tcp:22.", _f_final),
    ],
    constraints=[_f_constraints],
    limitations=["Firewall evaluation follows the documented model (priority, deny wins ties, tags, ranges); there is no packet-level simulation and rules apply instantly."],
)


# ── 3. gcp-instance-undersized-resize ────────────────────────────────────────

def _setup_resize(s):
    inst(s, "web01")["machine_type"] = "e2-micro"
    _remember(s)


def _r_type(s):
    from .gcp_engine import MACHINE_TYPES
    mt = MACHINE_TYPES.get(inst(s, "web01").get("machine_type"), {})
    if mt.get("ram_gb", 0) < 8 or mt.get("vcpus", 0) < 2:
        return False, f"web01 needs at least 2 vCPU and 8 GiB RAM (it is {inst(s, 'web01').get('machine_type')})"
    if mt["ram_gb"] > 16 or mt["vcpus"] > 4:
        return False, "the budget caps web01 at 4 vCPU / 16 GiB: pick a smaller type than that"
    return True, ""


def _r_running(s):
    ok, why = _r_type(s)
    if not ok:
        return ok, why
    vm = inst(s, "web01")
    if vm.get("status") != "RUNNING" or vm.get("_transition"):
        return False, f"web01 is {vm.get('status')}: start it so the new size takes effect"
    return True, ""


def _r_guest(s):
    ok, why = _r_running(s)
    if not ok:
        return False, "resize and restart web01 first"
    for e in reversed(gm.evidence_of(s, "ssh", instance="web01", ok=True)):
        if e.get("command") in ("free -m", "free"):
            try:
                total = int(e["output"].splitlines()[1].split()[1])
            except (IndexError, ValueError):
                continue
            if total >= 7500:
                return True, ""
    return False, "SSH to web01 and run free -m: it must show the new memory"


LABS.register(
    "gcp-instance-undersized-resize",
    title="web01 is undersized and swapping under load",
    ticket="web01 (e2-micro, 1 GiB) is out of memory. Right-size it to at least 2 vCPU / 8 GiB without exceeding 4 vCPU / 16 GiB, "
           "bring it back, and confirm the guest sees the new memory.",
    setup=_setup_resize,
    tasks=[
        ("size", "Change web01's machine type to 2-4 vCPU and 8-16 GiB", "A running VM must be stopped first. VM instances > Edit > machine type (gcloud compute instances set-machine-type).", _r_type),
        ("running", "Bring web01 back to RUNNING on the new machine type", "Start the instance and wait for RUNNING.", _r_running),
        ("guest", "Confirm inside the guest: ssh web01 and run free -m", "VM instances > SSH, run free -m: total should be about 8 GB.", _r_guest),
    ],
    constraints=[lambda s: _need_same(s, ("i", "web01"), ("d", "web01"))],
    limitations=["Machine types are a small catalogue of real e2/n2/c2 shapes; shared-core CPU bursting and live resize are not modelled."],
)


# ── 4. gcp-firewall-deny-priority-override ───────────────────────────────────

def _setup_fw_prio(s):
    _drop_fw(s, "allow-ssh")
    s["firewall_rules"].insert(0, _rule("allow-ssh-corp", priority=1000, action="ALLOW", protocols="tcp:22", sources=[gm.CORP_RANGE],
                                        desc="SSH from the office network"))
    s["firewall_rules"].insert(0, _rule("deny-ssh-incident-lockdown", priority=500, action="DENY", protocols="tcp:22",
                                        desc="INC-4471 temporary lockdown: no SSH from the internet"))
    _remember(s)


def _p_diag(s):
    ok = any(e.get("port") == 22 and e.get("target") == "web01" and e.get("verdict") == "UNREACHABLE"
             and gm._in_range(e.get("source", ""), gm.CORP_RANGE) and any("deny-ssh-incident-lockdown" in t for t in e.get("trace", []))
             for e in gm.evidence_of(s, "connectivity_test"))
    return ok, "run a Connectivity Test from 203.0.113.25 to web01:22 and find which rule denies it"


def _p_allowed(s):
    ok, _ = gm.firewall_verdict(s, inst(s, "web01"), direction="INGRESS", remote_ip=gm.CORP_CLIENT_IP, port=22)
    return ok, "the office still cannot SSH to web01: a lower-numbered (higher priority) deny rule wins over allow-ssh-corp"


def _p_final(s):
    ok, why = _p_allowed(s)
    if not ok:
        return ok, why
    net, _ = gm.firewall_verdict(s, inst(s, "web01"), direction="INGRESS", remote_ip=gm.INTERNET_CLIENT_IP, port=22)
    if net:
        return False, "the incident lockdown no longer holds: the internet can reach SSH again"
    t = _last_test(s, port=22, target="web01", source=gm.CORP_CLIENT_IP)
    if not t or t["verdict"] != "REACHABLE":
        return False, "re-run the Connectivity Test from the office after the fix: it must say REACHABLE"
    return True, ""


def _p_constraints(s):
    lock = fw(s, "deny-ssh-incident-lockdown")
    if not lock or lock.get("disabled") or lock.get("action") != "DENY":
        return False, "the incident lockdown rule must stay in force (security owns it): do not delete or disable it"
    if gm.world_open_rules(s, 22):
        return False, "a rule opens tcp:22 to 0.0.0.0/0"
    return _need_same(s, ("i", "web01"))


LABS.register(
    "gcp-firewall-deny-priority-override",
    title="Office SSH is shadowed by an incident lockdown deny rule",
    ticket="allow-ssh-corp exists but SSH from the office still times out. Security's lockdown rule deny-ssh-incident-lockdown "
           "must stay for the internet. Make the office work without touching the lockdown.",
    setup=_setup_fw_prio,
    tasks=[
        ("diagnose", "Find the rule that denies the office: run a Connectivity Test to web01:22 from 203.0.113.25", "Connectivity Tests names the deny rule and its priority.", _p_diag),
        ("reorder", "Make the office SSH rule win over the deny rule", "Lower numbers are evaluated first and DENY wins only at equal priority. Edit allow-ssh-corp's priority (below 500) or add a narrower allow.", _p_allowed),
        ("verify", "Office reaches SSH, the internet is still blocked, and the test says REACHABLE", "Re-run the Connectivity Test from the office and from 198.51.100.7.", _p_final),
    ],
    constraints=[_p_constraints],
    limitations=["Hierarchical firewall policies and firewall policy rules are not modelled, only VPC firewall rules."],
)


# ── 5. gcp-iap-tunnel-ssh-no-external-ip ─────────────────────────────────────

def _setup_iap(s):
    _drop_fw(s, "allow-ssh")
    s["firewall_rules"].insert(0, _rule("allow-ssh-corp", priority=1000, action="ALLOW", protocols="tcp:22", sources=[gm.CORP_RANGE]))
    inst(s, "web01")["external_ip"] = None
    s["iam_bindings"].append({"member": ONCALL, "role": "roles/viewer"})
    _remember(s)


def _i_fw(s):
    ok, rule = gm.firewall_verdict(s, inst(s, "web01"), direction="INGRESS", remote_ip=gm.IAP_SOURCE_IP, port=22)
    return ok, "no firewall rule allows tcp:22 from the IAP range 35.235.240.0/20 to web01"


def _i_iam(s):
    return gm.member_can(s, ONCALL, "iap.tunnelInstances.accessViaIAP"), "oncall@fixitlab.io cannot use IAP TCP forwarding (needs roles/iap.tunnelResourceAccessor)"


def _i_final(s):
    for ok, why in (_i_fw(s), _i_iam(s)):
        if not ok:
            return False, "fix the firewall and IAM first"
    for e in reversed(gm.evidence_of(s, "ssh", instance="web01", via_iap=True)):
        if e.get("as") == ONCALL and e.get("connected"):
            return True, ""
    return False, "connect as oncall@fixitlab.io through IAP (SSH > Use IAP tunnel > Connect as oncall) and run a command"


def _i_constraints(s):
    if inst(s, "web01").get("external_ip"):
        return False, "web01 was given an external IP: the policy is that production VMs stay private, use IAP"
    if gm.world_open_rules(s, 22):
        return False, "a rule opens tcp:22 to 0.0.0.0/0"
    ok, why = _no_privileged_role(s, ONCALL)
    return (ok, why) if not ok else _need_same(s, ("i", "web01"))


LABS.register(
    "gcp-iap-tunnel-ssh-no-external-ip",
    title="Reach a private VM with IAP TCP forwarding",
    ticket="web01 has no external IP. The on-call engineer oncall@fixitlab.io must SSH to it through Identity-Aware Proxy. "
           "Do not give the VM a public address and do not give the engineer owner or editor.",
    setup=_setup_iap,
    tasks=[
        ("firewall", "Allow tcp:22 from the IAP range 35.235.240.0/20 to web01", "Firewall rule: ingress allow tcp:22, source 35.235.240.0/20, target tag web.", _i_fw),
        ("iam", "Grant oncall@fixitlab.io roles/iap.tunnelResourceAccessor", "IAM & Admin > Grant access: user:oncall@fixitlab.io, role IAP-secured Tunnel User.", _i_iam),
        ("connect", "SSH to web01 as oncall through the IAP tunnel", "VM instances > SSH, tick Use IAP tunnel, Connect as oncall@fixitlab.io (gcloud compute ssh web01 --tunnel-through-iap).", _i_final),
    ],
    constraints=[_i_constraints],
    limitations=["OS Login, SSH key distribution and the IAP web proxy are not modelled; only the firewall range and the IAM permission gate the tunnel."],
)


# ── 6. gcp-disk-full-online-resize ───────────────────────────────────────────

def _setup_diskfull(s):
    s["disks"] = [d for d in s["disks"] if d["name"] != "disk-data-unattached"]
    s["disks"].append({"id": f"disk-{_hex()}", "name": "app-data", "zone": "us-central1-a", "size_gb": 50, "type": "pd-ssd",
                       "state": "READY", "attached_to": "web01", "boot": False, "used_gb": 47, "fs_size_gb": 50,
                       "mode": "rw", "device_name": "data1"})
    inst(s, "web01")["extra_disks"] = ["app-data"]
    gm.normalize(s)
    _remember(s)


def _d_snap(s):
    return any(x.get("source_disk") == "app-data" for x in s.get("snapshots", [])), "no snapshot of app-data exists: take one before resizing"


def _d_resized(s):
    d = disk(s, "app-data")
    if d.get("size_gb", 0) < 100:
        return False, f"app-data is {d.get('size_gb')} GB: it needs at least 100 GB"
    if d["size_gb"] > 500:
        return False, "the budget caps this volume at 500 GB"
    snaps = [x.get("seq", 0) for x in s.get("snapshots", []) if x.get("source_disk") == "app-data"]
    if not snaps or min(snaps) > d.get("resized_seq", 0):
        return False, "the disk was resized without a snapshot taken first"
    return True, ""


def _d_final(s):
    ok, why = _d_resized(s)
    if not ok:
        return False, "resize the disk first, then grow the filesystem"
    d = disk(s, "app-data")
    fs = d.get("fs_size_gb") or 0
    if fs < 100:
        return False, f"the cloud disk is {d['size_gb']} GB but the filesystem inside the VM is still {fs} GB: run resize2fs in the guest"
    if d.get("used_gb", 0) * 100 / fs >= 60:
        return False, "the volume is still more than 60% full"
    return True, ""


def _d_constraints(s):
    ok, why = _need_same(s, ("i", "web01"), ("d", "app-data"))
    if not ok:
        return ok, why
    d = disk(s, "app-data")
    if d.get("attached_to") != "web01" or d.get("used_gb") != 47:
        return False, "app-data must stay attached to web01 with its data intact"
    return True, ""


LABS.register(
    "gcp-disk-full-online-resize",
    title="app-data is 94% full: grow it online without losing data",
    ticket="The 50 GB app-data disk on web01 is nearly full and the application is failing writes. Grow it to at least 100 GB "
           "(snapshot first), then grow the filesystem inside the VM. Do not detach, replace or shrink anything.",
    setup=_setup_diskfull,
    tasks=[
        ("snapshot", "Snapshot app-data before resizing", "Disks > Snapshot (gcloud compute disks snapshot app-data).", _d_snap),
        ("resize", "Resize app-data to 100-500 GB after the snapshot", "Disks > Resize (gcloud compute disks resize app-data --size=200GB). Disks can only grow.", _d_resized),
        ("filesystem", "Grow the filesystem in the guest so usage drops below 60%", "SSH to web01 and run: sudo resize2fs /dev/disk/by-id/google-data1", _d_final),
    ],
    constraints=[_d_constraints],
    limitations=["There is no partition table: the guest model grows the filesystem with a single resize2fs. Resizing needs no downtime, like a real persistent disk."],
)


# ── 7. gcp-spot-vm-preempted ─────────────────────────────────────────────────

def _setup_spot(s):
    vm = _add_vm(s, "orders-worker", internal_ip="10.128.0.21", tags=["worker"], machine_type="n2-standard-2", status="TERMINATED",
                 scheduling={"provisioning_model": "SPOT", "automatic_restart": False, "on_host_maintenance": "TERMINATE"},
                 labels={"role": "orders-processor"}, listens=[22])
    s["events"].insert(0, {"time": "2026-10-26T02:14:09Z", "severity": "warning",
                           "message": f"compute.instances.preempted: {vm['name']} was preempted by Compute Engine (Spot capacity reclaimed)"})
    s["operations"].insert(0, {"name": "operation-preempt1", "time": "2026-10-26T02:14:09Z", "status": "DONE", "target": vm["name"],
                               "description": f"compute.instances.preempted {vm['name']}", "trace_id": None})
    _remember(s)


def _s_running(s):
    vm = inst(s, "orders-worker")
    if vm.get("status") != "RUNNING" or vm.get("_transition"):
        return False, f"orders-worker is {vm.get('status')}: start it"
    return True, ""


def _s_standard(s):
    sch = inst(s, "orders-worker").get("scheduling") or {}
    if sch.get("provisioning_model") != "STANDARD":
        return False, "orders-worker is still a Spot VM: Compute Engine can reclaim it at any time"
    if not sch.get("automatic_restart") or sch.get("on_host_maintenance") != "MIGRATE":
        return False, "a standard VM that processes orders should restart on failure and live-migrate on host maintenance"
    return True, ""


def _s_final(s):
    for ok, why in (_s_standard(s), _s_running(s)):
        if not ok:
            return False, why
    return True, ""


def _s_constraints(s):
    vm = inst(s, "orders-worker")
    ok, why = _need_same(s, ("i", "orders-worker"), ("d", "orders-worker"))
    if not ok:
        return ok, why
    if vm.get("machine_type") != "n2-standard-2":
        return False, "the machine type must not change"
    return (inst(s, "web01").get("status") == "RUNNING", "web01 must keep running")


LABS.register(
    "gcp-spot-vm-preempted",
    title="The orders worker was preempted overnight",
    ticket="orders-worker, a Spot VM, was preempted at 02:14 and orders have been queueing since. Bring it back, and because "
           "order processing is not interruptible work, move it to the standard provisioning model so it stops being reclaimed.",
    setup=_setup_spot,
    tasks=[
        ("standard", "Switch orders-worker to the STANDARD provisioning model (restart on failure, migrate on maintenance)", "The model can only change while the VM is stopped: gcloud compute instances set-scheduling orders-worker --provisioning-model=STANDARD --restart-on-failure --maintenance-policy=MIGRATE.", _s_standard),
        ("start", "Start orders-worker and wait for RUNNING", "VM instances > Start.", _s_running),
        ("verify", "orders-worker is RUNNING and no longer a Spot VM", "Check the Availability policies on the VM.", _s_final),
    ],
    constraints=[_s_constraints],
    limitations=["Spot reclaim events are scripted in the scenario, not triggered by a capacity model; managed instance group auto-healing is not involved."],
)


# ── 8. gcp-iam-overbroad-service-account ─────────────────────────────────────

def _setup_iam_broad(s):
    _add_sa(s, APP_SA, "Order app runtime")
    s["iam_bindings"].append({"member": f"serviceAccount:{APP_SA}", "role": "roles/editor"})
    _remember(s)


APP = f"serviceAccount:{APP_SA}"


def _m_no_editor(s):
    bad = [r for r in gm.roles_of(s, APP) if r in ("roles/owner", "roles/editor")]
    return not bad, "app-runner still holds roles/editor on the whole project"


def _m_bucket(s):
    ok = any(b.get("member") == APP and b.get("role") == "roles/storage.objectViewer" for b in bucket(s, ASSETS).get("iam", []))
    return ok, f"app-runner has no roles/storage.objectViewer on gs://{ASSETS} (grant it on the bucket, not the project)"


def _m_sql(s):
    ok = any(b.get("member") == APP and b.get("role") == "roles/cloudsql.client" for b in s.get("iam_bindings", []))
    return ok, "app-runner has no roles/cloudsql.client, so it cannot connect to Cloud SQL once editor is gone"


def _m_final(s):
    ok0, why = _m_no_editor(s)
    if not ok0:
        return False, why
    need = (("storage.objects.get", ASSETS), ("storage.objects.list", ASSETS), ("cloudsql.instances.connect", None))
    for perm, b in need:
        if not gm.member_can(s, APP, perm, bucket=b):
            return False, f"the app would break: app-runner lacks {perm}"
    for perm, b in (("storage.objects.create", ASSETS), ("storage.objects.delete", ASSETS), ("compute.instances.delete", None),
                    ("compute.firewalls.delete", None), ("secretmanager.secrets.delete", None)):
        if gm.member_can(s, APP, perm, bucket=b):
            return False, f"app-runner can still {perm}: more access than the job needs"
    return True, ""


def _m_constraints(s):
    want = [("user:admin@fixitlab.io", "roles/owner"), ("user:ops@fixitlab.io", "roles/editor"), ("user:viewer@fixitlab.io", "roles/viewer")]
    for member, role in want:
        if not any(b["member"] == member and b["role"] == role for b in s["iam_bindings"]):
            return False, f"{member} lost {role}: only app-runner's access was in scope"
    if not bucket(s, ASSETS) or len(bucket(s, ASSETS).get("objects", [])) < 2:
        return False, f"gs://{ASSETS} or its objects were removed"
    return True, ""


LABS.register(
    "gcp-iam-overbroad-service-account",
    title="The order app's service account is a project editor",
    ticket="Security flagged app-runner@ with roles/editor on the whole project. The app only needs to read objects in "
           f"gs://{ASSETS} and connect to Cloud SQL. Apply least privilege without breaking the app.",
    setup=_setup_iam_broad,
    tasks=[
        ("bucket", f"Grant app-runner roles/storage.objectViewer on gs://{ASSETS}", "Cloud Storage > bucket > Permissions > Grant access (gcloud storage buckets add-iam-policy-binding).", _m_bucket),
        ("sql", "Grant app-runner roles/cloudsql.client on the project", "IAM & Admin > Grant access.", _m_sql),
        ("remove", "Remove roles/editor from app-runner", "IAM & Admin > remove the binding (gcloud projects remove-iam-policy-binding).", _m_no_editor),
        ("least", "app-runner can read the bucket and connect to Cloud SQL and nothing more", "Check the effective permissions: no write or delete on the bucket, no compute or firewall access.", _m_final),
    ],
    constraints=[_m_constraints],
    limitations=["IAM uses a curated subset of real roles and permission names; conditions, deny policies, groups and inheritance from folders are not modelled."],
)


# ── 9. gcp-vm-scopes-missing-logging ─────────────────────────────────────────

def _setup_scopes(s):
    _add_sa(s, WEB_SA, "web01 runtime")
    vm = inst(s, "web01")
    vm["service_account"], vm["scopes"] = WEB_SA, ["devstorage.read_only"]
    _remember(s)


WSA = f"serviceAccount:{WEB_SA}"


def _l_iam(s):
    return gm.member_can(s, WSA, "logging.logEntries.create"), "web-sa cannot write log entries (it needs roles/logging.logWriter)"


def _l_scopes(s):
    sc = inst(s, "web01").get("scopes") or []
    ok = "cloud-platform" in sc or "logging.write" in sc
    return ok, "web01's access scopes only allow Cloud Storage read: they block Cloud Logging regardless of IAM (change them while the VM is stopped)"


def _l_final(s):
    for ok, why in (_l_iam(s), _l_scopes(s)):
        if not ok:
            return False, why
    vm = inst(s, "web01")
    if vm.get("status") != "RUNNING":
        return False, f"web01 is {vm.get('status')}: start it so the agent can write logs"
    if not any(e.get("instance") == "web01" for e in s.get("log_entries", [])):
        return False, "Logs Explorer has no entries from web01: restart the VM after the IAM and scope fixes so the agent starts logging"
    return True, ""


def _l_constraints(s):
    if inst(s, "web01").get("service_account") != WEB_SA:
        return False, "web01 must keep running as web-sa"
    ok, why = _no_privileged_role(s, WSA)
    return (ok, why) if not ok else _need_same(s, ("i", "web01"), ("d", "web01"))


LABS.register(
    "gcp-vm-scopes-missing-logging",
    title="web01 writes no logs to Cloud Logging",
    ticket="Logs Explorer is empty for web01. Its service account web-sa has no logging role and the VM was created with access "
           "scopes limited to Cloud Storage read-only. Fix both, restart, and see the logs appear. No owner or editor for the account.",
    setup=_setup_scopes,
    tasks=[
        ("iam", "Grant web-sa roles/logging.logWriter", "IAM & Admin > Grant access to the service account.", _l_iam),
        ("scopes", "Give web01 an access scope that allows logging (stop the VM first)", "Edit the VM: access scopes > default access or full Cloud API access (gcloud compute instances set-service-account web01 --scopes=cloud-platform).", _l_scopes),
        ("logs", "web01 is RUNNING and its entries appear in Logs Explorer", "Start the VM; the agent writes its first entries on boot.", _l_final),
    ],
    constraints=[_l_constraints],
    limitations=["Only boot-time agent log entries are produced; metrics, log routing sinks and the Ops Agent configuration are not modelled."],
)


# ── 10. gcp-bucket-public-exposure ───────────────────────────────────────────

def _setup_public(s):
    _add_sa(s, EXPORT_SA, "Nightly export job")
    s["buckets"].append({"name": EXPORTS, "location": "US", "storage_class": "STANDARD",
                         "objects": [{"name": "exports/2026-q3.csv", "size_kb": 5120}, {"name": "exports/customers.csv", "size_kb": 880}],
                         "uniform_access": False, "public_access_prevention": "inherited",
                         "iam": [{"member": "allUsers", "role": "roles/storage.objectViewer"},
                                 {"member": f"serviceAccount:{EXPORT_SA}", "role": "roles/storage.objectAdmin"}],
                         "acl_public_objects": ["exports/customers.csv"]})
    _remember(s)


def _b_no_public_iam(s):
    bad = [b for b in bucket(s, EXPORTS).get("iam", []) if b.get("member") in gm.PUBLIC_MEMBERS]
    return not bad, "allUsers still has access in the bucket permissions"


def _b_ubla(s):
    return bool(bucket(s, EXPORTS).get("uniform_access")), "the bucket still uses fine-grained ACLs: customers.csv has a public object ACL"


def _b_pap(s):
    return bucket(s, EXPORTS).get("public_access_prevention") == "enforced", "public access prevention is not enforced, so a future allUsers grant would expose the data again"


def _b_final(s):
    for ok, why in (_b_no_public_iam(s), _b_ubla(s), _b_pap(s)):
        if not ok:
            return False, why
    ways = gm.bucket_exposure(bucket(s, EXPORTS))
    if ways:
        return False, "still publicly readable: " + "; ".join(ways)
    return True, ""


def _b_constraints(s):
    b = bucket(s, EXPORTS)
    if not b or len(b.get("objects", [])) < 2:
        return False, "the export bucket or its objects were deleted: fix the access, do not destroy the data"
    if not any(x.get("member") == f"serviceAccount:{EXPORT_SA}" and x.get("role") == "roles/storage.objectAdmin" for x in b.get("iam", [])):
        return False, "the export job lost its access: export-job@ must keep roles/storage.objectAdmin"
    a = bucket(s, ASSETS)
    if not a or len(a.get("objects", [])) != 2:
        return False, f"gs://{ASSETS} was changed"
    return True, ""


LABS.register(
    "gcp-bucket-public-exposure",
    title="The customer exports bucket is readable by anyone",
    ticket=f"A scan found gs://{EXPORTS} readable without authentication: allUsers has objectViewer and customers.csv has a public ACL. "
           "Close every public path, make it stay closed, and keep the nightly export job working.",
    setup=_setup_public,
    tasks=[
        ("iam", "Remove allUsers from the bucket permissions", "Cloud Storage > bucket > Permissions > remove allUsers (gcloud storage buckets remove-iam-policy-binding).", _b_no_public_iam),
        ("ubla", "Turn on uniform bucket-level access", "Bucket > Permissions > Access control > Uniform (gcloud storage buckets update --uniform-bucket-level-access).", _b_ubla),
        ("pap", "Enforce public access prevention", "Bucket > Permissions > Public access prevention: enforced (gcloud storage buckets update --public-access-prevention).", _b_pap),
        ("verify", "No anonymous read path remains and export-job still has access", "The bucket page should no longer say Public to the internet.", _b_final),
    ],
    constraints=[_b_constraints],
    limitations=["Object ACLs are modelled only as a list of publicly readable objects; signed URLs and Cloud CDN caches are not modelled."],
)


# ── 11. gcp-private-vm-nat-egress ────────────────────────────────────────────

def _setup_nat(s):
    _add_vm(s, "batch01", internal_ip="10.128.0.31", tags=["batch"], listens=[22])
    s["vpn_tunnels"] = [{"name": "vpn-tunnel-1", "status": "NO_INCOMING_PACKETS"}]
    for r in s["routes"]:
        if r["name"] == "default-route-internet":
            r["system"] = True
    s["routes"].append({"name": "corp-forced-tunnel", "network": "vpc-prod", "dest": "0.0.0.0/0", "next_hop": "vpn-tunnel-1",
                        "priority": 100, "tags": []})
    _remember(s)


def _n_route(s):
    route = gm.effective_route(s, inst(s, "batch01"), gm.PYPI_IP)
    if not route or route["next_hop"] != "default-internet-gateway":
        hop = route["next_hop"] if route else "nothing"
        return False, f"traffic to the internet from batch01 is routed to {hop}, not the internet gateway (check route priorities)"
    return True, ""


def _n_nat(s):
    return gm.nat_for(s, inst(s, "batch01")) is not None, "no Cloud NAT gateway covers batch01's subnet in us-central1: a VM without an external IP cannot reach the internet"


def _n_final(s):
    for ok, why in (_n_route(s), _n_nat(s)):
        if not ok:
            return False, why
    ok, trace = gm.egress_check(s, inst(s, "batch01"), gm.PYPI_IP, 443)
    if not ok:
        return False, trace[-1]
    t = _last_test(s, source="batch01", destination_ip=gm.PYPI_IP, port=443)
    if not t or t["verdict"] != "REACHABLE":
        return False, "run a Connectivity Test from batch01 to 151.101.0.223:443 after the fix: it must say REACHABLE"
    return True, ""


def _n_constraints(s):
    if inst(s, "batch01").get("external_ip"):
        return False, "batch01 got an external IP: the policy is to use Cloud NAT for private VMs"
    names = {r["name"] for r in s.get("routes", [])}
    if "route-to-onprem" not in names or "default-route-internet" not in names:
        return False, "the on-premises route (10.0.0.0/8) and the default internet route must stay"
    return _need_same(s, ("i", "batch01"))


LABS.register(
    "gcp-private-vm-nat-egress",
    title="batch01 cannot reach the internet to install packages",
    ticket="batch01 (no external IP, subnet-us-central1) fails every pip/apt download. Find every reason egress fails "
           "and fix them without giving the VM a public IP or breaking the on-premises route.",
    setup=_setup_nat,
    tasks=[
        ("route", "Make traffic to the internet from batch01 use the default internet gateway", "Routes: a custom 0.0.0.0/0 route at priority 100 beats the default at 1000 and sends traffic to a DOWN VPN tunnel. Remove it.", _n_route),
        ("nat", "Create a Cloud Router and a Cloud NAT gateway covering subnet-us-central1", "Network services > Cloud NAT > Create (gcloud compute routers create ...; gcloud compute routers nats create ...).", _n_nat),
        ("verify", "A Connectivity Test from batch01 to 151.101.0.223:443 is REACHABLE", "Network Intelligence > Connectivity Tests.", _n_final),
    ],
    constraints=[_n_constraints],
    limitations=["NAT port allocation, logging and timeouts are not modelled; the Connectivity Test follows firewall, route and NAT only, with no latency or loss."],
)


# ── 12. gcp-lb-health-check-firewall ─────────────────────────────────────────

def _setup_lb(s):
    _drop_fw(s, "allow-http", "allow-ssh")
    _add_vm(s, "web02", internal_ip="10.128.0.5", listens=[80, 22])
    inst(s, "web01")["listens"] = [80, 22]
    s["instance_groups"] = [{"id": f"ig-{_hex()}", "name": "web-ig", "zone": "us-central1-a", "network": "vpc-prod", "size": 2,
                             "template": "web-template", "named_ports": [{"name": "http", "port": 80}], "members": ["web01", "web02"]}]
    s["health_checks"] = [{"name": "hc-web-http", "protocol": "HTTP", "port": 8080, "path": "/healthz"}]
    s["http_load_balancers"] = [{"id": f"lb-{_hex()}", "name": "web-http-lb", "protocol": "HTTP", "ip": "34.111.20.5", "port": 80,
                                 "backend_service": "web-backend",
                                 "backends": [{"instance_group": "web-ig", "zone": "us-central1-a", "capacity": 100}],
                                 "health_check": "hc-web-http", "ssl_cert": "", "status": "ACTIVE"}]
    _remember(s)


def _h_fw(s):
    for name in ("web01", "web02"):
        for src in gm.HC_SOURCE_IPS:
            ok, rule = gm.firewall_verdict(s, inst(s, name), direction="INGRESS", remote_ip=src, port=80)
            if not ok:
                return False, f"health-check probes from {src} cannot reach {name}:80 (allow 35.191.0.0/16 and 130.211.0.0/22)"
    return True, ""


def _h_port(s):
    hc = next((h for h in s.get("health_checks", []) if h["name"] == "hc-web-http"), {})
    if int(hc.get("port") or 0) != 80:
        return False, f"hc-web-http probes port {hc.get('port')} but the backends serve HTTP on port 80"
    return True, ""


def _h_final(s):
    for ok, why in (_h_fw(s), _h_port(s)):
        if not ok:
            return False, why
    lb = s["http_load_balancers"][0] if s.get("http_load_balancers") else {}
    health = gm.backend_health(s, lb)
    bad = [h for h in health if not h["healthy"]]
    if len(health) < 2 or bad:
        return False, "backends not healthy: " + (bad[0]["instance"] + ": " + bad[0]["reason"] if bad else "no backends")
    return True, ""


def _h_constraints(s):
    if gm.world_open_rules(s, 80):
        return False, f"{gm.world_open_rules(s, 80)[0]['name']} opens tcp:80 on the backends to the whole internet: only the load balancer and its probes should reach them"
    if any(r.get("action") == "ALLOW" and r.get("protocols") == "all" and not r.get("disabled") and covers_world(r) for r in s["firewall_rules"]):
        return False, "an allow-all rule bypasses the firewall"
    return _need_same(s, ("i", "web01"), ("i", "web02"))


def covers_world(r: dict) -> bool:
    return gm.covers(r.get("source_ranges") or ["0.0.0.0/0"], "0.0.0.0/0")


LABS.register(
    "gcp-lb-health-check-firewall",
    title="The load balancer returns 502: every backend is UNHEALTHY",
    ticket="web-http-lb reports 0 of 2 healthy backends although web01 and web02 are running and serving HTTP on port 80. "
           "Fix the real causes. The backends must not be opened to the whole internet.",
    setup=_setup_lb,
    tasks=[
        ("firewall", "Allow the Google health-check ranges to reach tcp:80 on the web backends", "Firewall rule: ingress allow tcp:80, sources 35.191.0.0/16 and 130.211.0.0/22, target tag web.", _h_fw),
        ("port", "Point hc-web-http at port 80, where the backends listen", "Load balancing > Health checks > Edit port.", _h_port),
        ("healthy", "Both backends are HEALTHY and the load balancer serves traffic", "Load balancing > web-http-lb: backend health should show 2/2.", _h_final),
    ],
    constraints=[_h_constraints],
    limitations=["One HTTP backend service and one instance group; probe timing, thresholds, connection draining and outlier detection are not modelled."],
)


# ── 13. gcp-alert-policy-never-fires ─────────────────────────────────────────

CPU = "compute.googleapis.com/instance/cpu/utilization"


def _setup_alert(s):
    s["incidents"] = [
        {"name": "INC-0210 batch overload", "metric": CPU, "peak": 0.93, "sustained_s": 720},
        {"name": "nightly report window", "metric": CPU, "peak": 0.71, "sustained_s": 300},
    ]
    s["notification_channels"] = []
    s["alert_policies"] = [{"name": "web01-high-cpu", "metric": CPU, "enabled": True, "threshold": 0.99, "duration_s": 1800, "channels": []}]
    _remember(s)


CHAN = "oncall-email"


def _t_channel(s):
    ok = any(c.get("address") == "oncall@fixitlab.io" and c.get("enabled", True) for c in s.get("notification_channels", []))
    return ok, "there is no notification channel for oncall@fixitlab.io"


def _t_attached(s):
    chans = {c["name"] for c in s.get("notification_channels", []) if c.get("address") == "oncall@fixitlab.io"}
    ok = bool(chans & set(policy(s, "web01-high-cpu").get("channels", [])))
    return ok, "web01-high-cpu does not notify oncall@fixitlab.io: nobody gets paged"


def _incident(s, name):
    return next(i for i in s["incidents"] if i["name"] == name)


def _t_fires(s):
    ok0, why = _t_attached(s)
    if not ok0:
        return False, "attach the on-call channel first"
    ok, why = gm.alert_fires(s, policy(s, "web01-high-cpu"), _incident(s, "INC-0210 batch overload"))
    return ok, f"the policy would not have paged for INC-0210: {why}"


def _t_final(s):
    ok, why = _t_fires(s)
    if not ok:
        return ok, why
    noisy, why = gm.alert_fires(s, policy(s, "web01-high-cpu"), _incident(s, "nightly report window"))
    if noisy:
        return False, "the policy now also pages for the harmless nightly report window (71% for 5 min): it is too sensitive"
    return True, ""


def _t_constraints(s):
    p = policy(s, "web01-high-cpu")
    if not p or not p.get("enabled") or p.get("metric") != CPU:
        return False, "web01-high-cpu must stay enabled and keep watching CPU utilization"
    return True, ""


LABS.register(
    "gcp-alert-policy-never-fires",
    title="The CPU alert policy did not page anyone during last night's overload",
    ticket="INC-0210 pushed web01 CPU to 93% for 12 minutes and no one was paged. Fix web01-high-cpu so it pages on-call for a "
           "real overload but not for the harmless nightly report window (71% for 5 minutes).",
    setup=_setup_alert,
    tasks=[
        ("channel", "Create an email notification channel for oncall@fixitlab.io", "Monitoring > Alerting > Notification channels.", _t_channel),
        ("attach", "Attach it to the web01-high-cpu policy", "Edit the policy: notification channels.", _t_attached),
        ("fires", "Tune the threshold and duration so the policy pages for INC-0210", "The policy is enabled but its threshold (99%) is above the 93% peak and the 30 min duration is longer than the 12 min breach.", _t_fires),
        ("quiet", "...and stays quiet for the 71% / 5 min nightly report window", "The 5 minute window is shorter than any duration above 5 minutes, and 71% is below any threshold above 71%: either lever (or both) quiets it, but INC-0210 (93% for 12 min) must still page.", _t_final),
    ],
    constraints=[_t_constraints],
    limitations=["Policies are evaluated against two recorded incidents, not a live metric stream; MQL/PromQL, alignment periods and incident auto-close are not modelled."],
)

ALL_SLUGS = tuple(LABS.labs)
