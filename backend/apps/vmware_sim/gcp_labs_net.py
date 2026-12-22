"""Graded Google Cloud labs, family 1: VPC firewall / routes / peering, IAM offboarding, disks, guest access to Cloud Storage.

Same contract as `gcp_labs` (planted fault in the engine's own model, task predicates over state, collateral-damage
constraints, fail-closed). See that module for the modelled-vs-real statement repeated in every scenario's limitations.
"""

from __future__ import annotations

from . import gcp_model as gm
from . import gcp_model2 as m2
from .gcp_labs import (
    EXPORTS, LABS, PROJECT, _add_sa, _add_vm, _drop_fw, _hex, _need_same, _no_privileged_role, _remember, _rule, bucket, disk, fw, inst,
)

PYPI = gm.PYPI_IP


def _last(s: dict, kind: str, **match) -> dict | None:
    rows = gm.evidence_of(s, kind, **match)
    return rows[-1] if rows else None


def _ctest(s: dict, **match) -> dict | None:
    return _last(s, "connectivity_test", **match)


def _no_world(s: dict, *ports: int):
    for p in ports:
        rules = gm.world_open_rules(s, p)
        if rules:
            return False, f"{rules[0]['name']} opens tcp:{p} to the whole internet"
    return True, ""


def _egress_rule(name: str, *, priority: int, action: str, protocols: str, dest: list[str], tags: list[str]) -> dict:
    r = _rule(name, priority=priority, action=action, protocols=protocols, tags=tags)
    r.update(direction="EGRESS", destination_ranges=dest)
    r.pop("source_ranges", None)
    return r


# ── 1. gcp-fw-wrong-target-tag ───────────────────────────────────────────────────────────────────────────────────
def _setup_tag(s):
    _drop_fw(s, "allow-http", "allow-ssh")
    s["firewall_rules"].insert(0, _rule("allow-web-public", priority=1000, action="ALLOW", protocols="tcp:80,tcp:443", tags=["webserver"],
                                        desc="Public web traffic for the storefront"))
    s["firewall_rules"].insert(0, _rule("allow-ssh-corp", priority=1000, action="ALLOW", protocols="tcp:22", sources=[gm.CORP_RANGE], tags=["web"]))
    inst(s, "web01")["listens"] = [80, 443, 22]
    _remember(s)


def _t_diag(s):
    e = _ctest(s, target="web01", port=443, source=gm.INTERNET_CLIENT_IP, verdict="UNREACHABLE")
    return bool(e), "run a Connectivity Test from 198.51.100.7 to web01's external IP on port 443 and read the verdict"


def _t_open(s):
    for port in (80, 443):
        ok, rule = gm.firewall_verdict(s, inst(s, "web01"), direction="INGRESS", remote_ip=gm.INTERNET_CLIENT_IP, port=port)
        if not ok:
            return False, f"the internet still cannot reach web01 on tcp:{port}: allow-web-public targets tag 'webserver' and web01 carries {inst(s, 'web01').get('tags')}"
    return True, ""


def _t_final(s):
    ok, why = _t_open(s)
    if not ok:
        return ok, why
    e = _ctest(s, target="web01", port=443, source=gm.INTERNET_CLIENT_IP)
    if not e or e["verdict"] != "REACHABLE":
        return False, "re-run the Connectivity Test to web01:443 from the internet after the fix: it must say REACHABLE"
    return True, ""


def _t_constraints(s):
    ok, why = _no_world(s, 22, 3306, 5432, 3389)
    if not ok:
        return ok, why
    rule = fw(s, "allow-web-public")
    if rule and not rule.get("target_tags"):
        return False, "allow-web-public now applies to every instance in the VPC (no target tag): keep it scoped"
    if not fw(s, "allow-ssh-corp"):
        return False, "allow-ssh-corp was removed"
    return _need_same(s, ("i", "web01"))


LABS.register(
    "gcp-fw-wrong-target-tag",
    title="The storefront is unreachable although an allow rule exists",
    ticket="Customers get timeouts on web01 ports 80 and 443. An ingress allow rule named allow-web-public exists. Find out why it does not "
           "apply, fix it without opening the rule to every instance, and confirm from the internet.",
    setup=_setup_tag,
    tasks=[
        ("diagnose", "Run a Connectivity Test from 198.51.100.7 to web01 (34.72.1.10) on port 443", "Network Intelligence > Connectivity Tests: source IP 198.51.100.7, destination 34.72.1.10, port 443.", _t_diag),
        ("fix", "Make web01 match the rule's target, or the rule match web01, so tcp:80 and tcp:443 from the internet are allowed", "A firewall rule with target tags only applies to instances carrying one of those network tags. Compare the rule's target tag with web01's tags.", _t_open),
        ("verify", "Re-run the Connectivity Test and see REACHABLE on port 443", "Run the same test again.", _t_final),
    ],
    constraints=[_t_constraints],
    limitations=["Firewall evaluation follows the documented model (priority, tags, ranges, protocols); there is no packet-level simulation and rules apply instantly."],
)


# ── 2. gcp-fw-egress-deny-blocks-updates ─────────────────────────────────────────────────────────────────────────
def _setup_egress(s):
    _drop_fw(s, "allow-http", "allow-ssh")
    _add_vm(s, "batch01", internal_ip="10.128.0.31", external_ip="34.72.1.31", tags=["batch"], listens=[22])
    s["firewall_rules"].insert(0, _egress_rule("deny-all-egress-batch", priority=900, action="DENY", protocols="all", dest=["0.0.0.0/0"], tags=["batch"]))
    s["firewall_rules"][0]["description"] = "Security baseline: batch workers get no outbound access unless a rule allows it"
    _remember(s)


def _e_diag(s):
    e = _ctest(s, source="batch01", port=443, verdict="UNREACHABLE")
    ok = bool(e) and any("deny-all-egress-batch" in t for t in e.get("trace", []))
    return ok, "run a Connectivity Test from batch01 to 151.101.0.223:443 and find the rule that blocks it"


def _e_allow(s):
    vm = inst(s, "batch01")
    ok, rule = gm.firewall_verdict(s, vm, direction="EGRESS", remote_ip=PYPI, port=443)
    if not ok:
        return False, "batch01 still cannot open tcp:443 to the package registry (151.101.0.223): " + (f"denied by {rule['name']}" if rule else "denied")
    if rule and gm.covers(rule.get("destination_ranges") or ["0.0.0.0/0"], "0.0.0.0/0"):
        return False, f"{rule['name']} allows egress to the whole internet: scope it to the registry range"
    return True, ""


def _e_final(s):
    ok, why = _e_allow(s)
    if not ok:
        return ok, why
    vm = inst(s, "batch01")
    smtp, _ = gm.firewall_verdict(s, vm, direction="EGRESS", remote_ip=gm.INTERNET_CLIENT_IP, port=25)
    if smtp:
        return False, "batch01 can now reach arbitrary internet hosts (tcp:25 to 198.51.100.7 is allowed): only the registry should be reachable"
    e = _ctest(s, source="batch01", port=443)
    if not e or e["verdict"] != "REACHABLE":
        return False, "re-run the Connectivity Test from batch01 to 151.101.0.223:443 after the fix: it must say REACHABLE"
    return True, ""


def _e_constraints(s):
    r = fw(s, "deny-all-egress-batch")
    if not r or r.get("disabled") or r.get("action") != "DENY" or r.get("priority") != 900:
        return False, "the security baseline rule deny-all-egress-batch must stay enabled, DENY, priority 900: add an allow with a lower number instead"
    return _need_same(s, ("i", "batch01"))


LABS.register(
    "gcp-fw-egress-deny-blocks-updates",
    title="batch01 cannot download packages: an egress deny rule",
    ticket="pip on batch01 times out reaching the package registry (151.101.0.223, tcp:443). The security baseline denies all egress for "
           "tag batch. Allow only the registry without removing the baseline.",
    setup=_setup_egress,
    tasks=[
        ("diagnose", "Run a Connectivity Test from batch01 to 151.101.0.223 port 443 and read which rule denies it", "Connectivity Tests > source VM batch01, destination 151.101.0.223, port 443.", _e_diag),
        ("allow", "Add an egress allow for tcp:443 to the registry range with a priority number below 900", "Firewall > Create rule: direction egress, action allow, destination 151.101.0.0/16, tcp:443, target tag batch, priority 800.", _e_allow),
        ("verify", "Registry is reachable, other internet destinations are still denied, and the test says REACHABLE", "Re-run the test; also check that an arbitrary address on another port stays denied.", _e_final),
    ],
    constraints=[_e_constraints],
    limitations=["The model evaluates egress firewall rules, routes and NAT; DNS, proxies and TLS are not simulated."],
)


# ── 3. gcp-route-longest-prefix-blackhole ────────────────────────────────────────────────────────────────────────
def _setup_route(s):
    _drop_fw(s, "allow-ssh")
    s["routes"].append({"name": "route-registry-via-nva", "network": "vpc-prod", "dest": "151.101.0.0/16", "next_hop": "nva-fw-01", "priority": 100,
                        "tags": []})
    _remember(s)


def _r_diag(s):
    e = _ctest(s, source="web01", port=443, verdict="UNREACHABLE")
    return bool(e) and any("route-registry-via-nva" in t for t in e.get("trace", [])), \
        "run a Connectivity Test from web01 to 151.101.0.223:443 and read the route it picks"


def _r_fixed(s):
    vm = inst(s, "web01")
    route = gm.effective_route(s, vm, PYPI)
    if not route or route.get("next_hop") != "default-internet-gateway":
        return False, f"traffic to 151.101.0.223 still uses route {route['name'] if route else 'none'} (next hop {route['next_hop'] if route else '-'}): a more specific destination wins over priority"
    return True, ""


def _r_final(s):
    ok, why = _r_fixed(s)
    if not ok:
        return ok, why
    e = _ctest(s, source="web01", port=443)
    if not e or e["verdict"] != "REACHABLE":
        return False, "re-run the Connectivity Test from web01 to 151.101.0.223:443: it must say REACHABLE"
    return True, ""


def _r_constraints(s):
    names = {r["name"] for r in s.get("routes", [])}
    if "default-route-internet" not in names or "route-to-onprem" not in names:
        return False, "the default internet route and route-to-onprem must stay"
    other, _ = gm.egress_check(s, inst(s, "web01"), gm.INTERNET_CLIENT_IP, 443)
    if not other:
        return False, "web01 lost internet access to other destinations"
    return _need_same(s, ("i", "web01"))


LABS.register(
    "gcp-route-longest-prefix-blackhole",
    title="Only the package registry is unreachable: a more specific route",
    ticket="web01 reaches the internet normally but anything to the package registry range (151.101.0.0/16) hangs. Nobody changed the firewall. "
           "Find the route that captures that range and fix it without touching the default or on-premises routes.",
    setup=_setup_route,
    tasks=[
        ("diagnose", "Run a Connectivity Test from web01 to 151.101.0.223 port 443 and identify the route that is used", "Connectivity Tests > source VM web01; the trace names the route and next hop.", _r_diag),
        ("fix", "Make 151.101.0.223 take the default internet gateway again", "VPC network > Routes: route-registry-via-nva (151.101.0.0/16, next hop nva-fw-01) is more specific than 0.0.0.0/0, so priority never gets compared. Delete it (gcloud compute routes delete).", _r_fixed),
        ("verify", "A fresh Connectivity Test to the registry is REACHABLE", "Run the test again.", _r_final),
    ],
    constraints=[_r_constraints],
    limitations=["Routing follows the documented longest-prefix-then-priority order; next hops that are instances are not health-checked beyond their name, and BGP/dynamic routes are not modelled."],
)


# ── 4. gcp-iam-offboard-contractor ───────────────────────────────────────────────────────────────────────────────
CONTRACTOR = "user:contractor@vendor.example"
ANALYTICS = "group:analytics@fixitlab.io"


def _setup_offboard(s):
    s["iam_bindings"] += [{"member": CONTRACTOR, "role": "roles/editor"}, {"member": CONTRACTOR, "role": "roles/cloudsql.client"}]
    s["buckets"][0]["iam"] = [{"member": CONTRACTOR, "role": "roles/storage.objectViewer"}, {"member": ANALYTICS, "role": "roles/storage.objectViewer"}]
    s["buckets"].append({"name": EXPORTS, "location": "US", "storage_class": "STANDARD", "objects": [{"name": "exports/2026-q3.csv", "size_kb": 5120}],
                         "uniform_access": True, "public_access_prevention": "enforced",
                         "iam": [{"member": CONTRACTOR, "role": "roles/storage.objectAdmin"}]})
    _remember(s)


def _o_project(s):
    left = [b["role"] for b in s["iam_bindings"] if b["member"] == CONTRACTOR]
    return not left, f"the contractor still holds project roles: {', '.join(left)}"


def _o_buckets(s):
    left = [f"{b['name']}: {x['role']}" for b in s["buckets"] for x in b.get("iam", []) if x["member"] == CONTRACTOR]
    return not left, f"the contractor still has bucket-level access ({left[0] if left else ''})"


def _o_final(s):
    for ok, why in (_o_project(s), _o_buckets(s)):
        if not ok:
            return False, why
    for perm, b in (("storage.objects.get", "fixitlab-prod-assets"), ("storage.objects.create", EXPORTS), ("compute.instances.list", None), ("cloudsql.instances.connect", None)):
        if gm.member_can(s, CONTRACTOR, perm, bucket=b):
            return False, f"the contractor can still {perm}"
    if not gm.member_can(s, ANALYTICS, "storage.objects.get", bucket="fixitlab-prod-assets"):
        return False, "the analytics group lost read access to the assets bucket: only the contractor's access was in scope"
    return True, ""


def _o_constraints(s):
    for member, role in (("user:admin@fixitlab.io", "roles/owner"), ("user:ops@fixitlab.io", "roles/editor"), ("user:viewer@fixitlab.io", "roles/viewer")):
        if not any(b["member"] == member and b["role"] == role for b in s["iam_bindings"]):
            return False, f"{member} lost {role}: only the contractor was in scope"
    if any(x["member"] in gm.PUBLIC_MEMBERS for b in s["buckets"] for x in b.get("iam", [])):
        return False, "a bucket was made public while cleaning up"
    return (len(s["buckets"]) >= 2, "a bucket was deleted")


LABS.register(
    "gcp-iam-offboard-contractor",
    title="Offboard a contractor: remove every grant, project and bucket level",
    ticket="contractor@vendor.example finished today. Remove all their access across the project and the buckets without disturbing anyone else, "
           "then prove they hold no useful permission left.",
    setup=_setup_offboard,
    tasks=[
        ("project", "Remove the contractor's project-level bindings (editor and Cloud SQL client)", "IAM & Admin: filter by the principal and remove each role (gcloud projects remove-iam-policy-binding).", _o_project),
        ("buckets", "Remove the contractor's bucket-level bindings on both buckets", "Project IAM is not the only place: open each bucket's Permissions (gcloud storage buckets get-iam-policy gs://BUCKET).", _o_buckets),
        ("verify", "The contractor has no effective storage, compute or Cloud SQL permission and the analytics group keeps its access", "Re-read the policies; analytics@fixitlab.io must still read gs://fixitlab-prod-assets.", _o_final),
    ],
    constraints=[_o_constraints],
    limitations=["IAM uses a curated subset of real roles; groups are treated as single principals (no membership expansion), and conditions and inheritance are not modelled."],
)


# ── 5. gcp-snapshot-restore-corrupt-disk ─────────────────────────────────────────────────────────────────────────
def _setup_restore(s):
    s["disks"] = [d for d in s["disks"] if d["name"] != "disk-data-unattached"]
    s["disks"].append({"id": f"disk-{_hex()}", "name": "app-data", "zone": "us-central1-a", "size_gb": 50, "type": "pd-ssd", "state": "READY",
                       "attached_to": "web01", "boot": False, "used_gb": 12, "fs_size_gb": 50, "mode": "rw", "device_name": "data1", "corrupt": True})
    inst(s, "web01")["extra_disks"] = ["app-data"]
    for n, (day, good) in enumerate((("23", True), ("24", True), ("25", False))):
        s["snapshots"].append({"name": f"app-data-nightly-10{day}", "source_disk": "app-data", "size_gb": 50, "status": "READY",
                               "created": f"2026-10-{day}T02:00:00Z", "seq": -10 + n, "good": good})
    s["events"].insert(0, {"time": "2026-10-25T01:40:12Z", "severity": "error",
                           "message": "web01 kernel: EXT4-fs error on app-data (data1): journal corruption first detected; nightly snapshots from 2026-10-25 02:00 onward contain it"})
    gm.normalize(s)
    _remember(s)


def _s_restored(s):
    d = next((x for x in s["disks"] if x.get("restored_from")), None)
    if not d:
        return False, "no disk was restored from a snapshot yet"
    snap = next((x for x in s["snapshots"] if x["name"] == d["restored_from"]), {})
    if not snap.get("good"):
        return False, f"{d['name']} was restored from {snap.get('name')}, which was taken after the corruption began (2026-10-25 01:40): use the newest snapshot from before it"
    if snap["name"] != "app-data-nightly-1024":
        return False, f"{snap['name']} is good but not the most recent one from before the corruption: restore app-data-nightly-1024 to lose the least data"
    return True, ""


def _s_swapped(s):
    ok, why = _s_restored(s)
    if not ok:
        return False, "restore a good snapshot into a new disk first"
    d = next(x for x in s["disks"] if x.get("restored_from"))
    old = disk(s, "app-data")
    if d.get("attached_to") != "web01" or d.get("device_name") != "data1" or d.get("mode") != "rw":
        return False, f"attach {d['name']} to web01 read-write with device name data1 (the application mounts google-data1)"
    if old.get("attached_to"):
        return False, "the corrupted app-data disk is still attached: detach it first so only the restored disk is mounted at data1"
    return True, ""


def _s_final(s):
    ok, why = _s_swapped(s)
    if not ok:
        return ok, why
    for e in reversed(gm.evidence_of(s, "ssh", instance="web01", command="lsblk", ok=True)):
        if "google-data1" in e.get("output", ""):
            d = next(x for x in s["disks"] if x.get("restored_from"))
            if f"{d['size_gb']}G" in e["output"]:
                return True, ""
    return False, "SSH to web01 and run lsblk after the swap: google-data1 must show the restored disk"


def _s_constraints(s):
    d = disk(s, "app-data")
    if not d or not d.get("corrupt"):
        return False, "the corrupted app-data disk must be kept (detached) for forensics: do not delete it"
    return _need_same(s, ("i", "web01"))


LABS.register(
    "gcp-snapshot-restore-corrupt-disk",
    title="app-data is corrupt: restore from the last good snapshot",
    ticket="The kernel on web01 logged ext4 journal corruption on app-data at 2026-10-25 01:40. Nightly snapshots exist for Oct 23, 24 and 25. "
           "Restore the newest snapshot taken before the corruption into a new disk, mount it in place of the corrupt one as data1, and keep the corrupt disk for forensics.",
    setup=_setup_restore,
    tasks=[
        ("restore", "Create a new disk from the newest snapshot taken before the corruption", "Compute Engine > Snapshots: compare the creation times with the incident time in Operations (gcloud compute disks create app-data-restored --source-snapshot=...).", _s_restored),
        ("swap", "Detach the corrupt app-data and attach the restored disk to web01 read-write as device data1", "Disks > Detach, then Attach to instance with device name data1 (gcloud compute instances detach-disk / attach-disk --device-name=data1).", _s_swapped),
        ("verify", "SSH to web01 and run lsblk: google-data1 is the restored disk", "VM instances > SSH, run lsblk.", _s_final),
    ],
    constraints=[_s_constraints],
    limitations=["Disk contents are not simulated: a disk records which snapshot it was restored from and whether the original is corrupt. Detaching a mounted disk does not need an unmount step here."],
)


# ── 6. gcp-pga-private-vm-storage ────────────────────────────────────────────────────────────────────────────────
REPORT_SA = f"report-sa@{PROJECT}.iam.gserviceaccount.com"
ASSETS_B = "fixitlab-prod-assets"


def _setup_pga(s):
    _drop_fw(s, "allow-http", "allow-ssh")
    _add_sa(s, REPORT_SA, "Report generator")
    s["networks"][0]["subnets"].append({"name": "subnet-private", "region": "us-central1", "range": "10.128.16.0/20", "private_google_access": False})
    s["firewall_rules"].insert(0, _rule("allow-ssh-iap", priority=1000, action="ALLOW", protocols="tcp:22", sources=[gm.IAP_RANGE], tags=["report"]))
    s["buckets"][0]["iam"] = [{"member": f"serviceAccount:{REPORT_SA}", "role": "roles/storage.objectViewer"}]
    _add_vm(s, "report01", internal_ip="10.128.16.4", external_ip=None, tags=["report"], subnet="subnet-private", service_account=REPORT_SA,
            scopes=["cloud-platform"], listens=[22])
    _remember(s)


def _p_repro(s):
    ok = False
    for e in gm.evidence_of(s, "ssh", instance="report01"):
        if e.get("command", "").startswith("gsutil ls") and not e.get("ok") and "Private Google Access" in e.get("output", ""):
            ok = True
    return ok, "SSH to report01 (through IAP) and run gsutil ls gs://fixitlab-prod-assets to see the failure first"


def _p_pga(s):
    sn = next((x for x in s["networks"][0]["subnets"] if x["name"] == "subnet-private"), {})
    return bool(sn.get("private_google_access")), "subnet-private does not have Private Google Access, so a VM without an external IP cannot reach Google APIs"


def _p_final(s):
    ok, why = _p_pga(s)
    if not ok:
        return ok, why
    for e in reversed(gm.evidence_of(s, "ssh", instance="report01")):
        if e.get("command", "").startswith("gsutil ls"):
            return (bool(e.get("ok")) and "gs://" in e.get("output", ""),
                    "run gsutil ls gs://fixitlab-prod-assets on report01 again after the change: it must list the objects")
    return False, "run gsutil ls gs://fixitlab-prod-assets on report01 after the change"


def _p_constraints(s):
    vm = inst(s, "report01")
    if vm.get("external_ip"):
        return False, "report01 was given an external IP: policy says reporting hosts stay private"
    if s.get("routers"):
        return False, "a Cloud Router/NAT was created: that grants general internet egress, which the policy forbids (Private Google Access only)"
    return _need_same(s, ("i", "report01"))


LABS.register(
    "gcp-pga-private-vm-storage",
    title="A private VM cannot reach Cloud Storage",
    ticket="report01 has no external IP by policy and must only reach Google APIs, never the general internet. "
           "gsutil ls on the assets bucket hangs. Fix it the least-privilege way and prove it from inside the VM.",
    setup=_setup_pga,
    tasks=[
        ("reproduce", "SSH to report01 through IAP and run gsutil ls gs://fixitlab-prod-assets to see the failure", "VM instances > SSH with Use IAP tunnel, command: gsutil ls gs://fixitlab-prod-assets (gcloud compute ssh report01 --tunnel-through-iap --command ...).", _p_repro),
        ("pga", "Turn on Private Google Access for subnet-private", "VPC network > subnet-private > Edit > Private Google Access: On (gcloud compute networks subnets update subnet-private --enable-private-ip-google-access).", _p_pga),
        ("verify", "gsutil ls on the assets bucket works from report01", "Run the same command again.", _p_final),
    ],
    constraints=[_p_constraints],
    limitations=["Private Google Access is modelled as a boolean on the subnet; restricted.googleapis.com VIPs, DNS zones and VPC Service Controls are not simulated."],
)


# ── 7. gcp-vm-sa-storage-access ──────────────────────────────────────────────────────────────────────────────────
ETL_SA = f"etl-sa@{PROJECT}.iam.gserviceaccount.com"
ETL = f"serviceAccount:{ETL_SA}"


def _setup_etl(s):
    _drop_fw(s, "allow-http", "allow-ssh")
    _add_sa(s, ETL_SA, "ETL job")
    s["firewall_rules"].insert(0, _rule("allow-ssh-corp", priority=1000, action="ALLOW", protocols="tcp:22", sources=[gm.CORP_RANGE], tags=["etl"]))
    s["buckets"].append({"name": EXPORTS, "location": "US", "storage_class": "STANDARD", "objects": [{"name": "exports/2026-q3.csv", "size_kb": 5120}],
                         "uniform_access": True, "public_access_prevention": "enforced", "iam": []})
    _add_vm(s, "etl01", internal_ip="10.128.0.41", external_ip="34.72.1.41", tags=["etl"], service_account=ETL_SA, scopes=["logging.write", "monitoring.write"],
            listens=[22])
    _remember(s)


def _x_repro(s):
    ok = any(e.get("command", "").startswith("gsutil ls") and not e.get("ok") for e in gm.evidence_of(s, "ssh", instance="etl01"))
    return ok, f"SSH to etl01 and run gsutil ls gs://{EXPORTS} to see what fails"


def _x_iam(s):
    b = bucket(s, EXPORTS)
    if not gm.member_can(s, ETL, "storage.objects.list", bucket=EXPORTS):
        return False, f"etl-sa has no role on gs://{EXPORTS}: grant roles/storage.objectViewer on the bucket"
    if any(x["member"] == ETL for x in s["iam_bindings"]):
        return False, "etl-sa was given a project-level role: grant it on the bucket only"
    return bool(b), ""


def _x_scopes(s):
    sc = inst(s, "etl01").get("scopes") or []
    ok = any(x in sc for x in ("cloud-platform", "devstorage.read_only", "devstorage.read_write", "devstorage.full_control"))
    return ok, "etl01's access scopes do not include Cloud Storage: IAM is not enough, the VM's scopes also gate the token (change them while the VM is stopped)"


def _x_final(s):
    for ok, why in (_x_iam(s), _x_scopes(s)):
        if not ok:
            return False, why
    if inst(s, "etl01").get("status") != "RUNNING":
        return False, "etl01 is not RUNNING: start it"
    for e in reversed(gm.evidence_of(s, "ssh", instance="etl01")):
        if e.get("command", "").startswith("gsutil ls"):
            return bool(e.get("ok")) and "gs://" in e.get("output", ""), f"run gsutil ls gs://{EXPORTS} on etl01 again after both fixes: it must list the export"
    return False, f"run gsutil ls gs://{EXPORTS} on etl01 after the fixes"


def _x_constraints(s):
    ok, why = _no_privileged_role(s, ETL)
    if not ok:
        return ok, why
    if gm.bucket_exposure(bucket(s, EXPORTS)):
        return False, f"gs://{EXPORTS} was made public"
    if inst(s, "etl01").get("service_account") != ETL_SA:
        return False, "etl01 must keep running as etl-sa"
    return _need_same(s, ("i", "etl01"))


LABS.register(
    "gcp-vm-sa-storage-access",
    title="etl01 gets 403 from Cloud Storage: IAM and access scopes",
    ticket=f"The ETL job on etl01 (service account etl-sa) must read gs://{EXPORTS} and fails with 403. Two independent gates are closed. "
           "Open exactly what the job needs and nothing broader, then prove it from the VM.",
    setup=_setup_etl,
    tasks=[
        ("reproduce", f"SSH to etl01 and run gsutil ls gs://{EXPORTS}", "VM instances > SSH, command: gsutil ls gs://fixitlab-customer-exports. Note which message you get.", _x_repro),
        ("iam", "Grant etl-sa roles/storage.objectViewer on that bucket only", "Cloud Storage > bucket > Permissions > Grant access (gcloud storage buckets add-iam-policy-binding).", _x_iam),
        ("scopes", "Give etl01 an access scope that includes Cloud Storage (stop it first)", "Stop the VM, edit access scopes (gcloud compute instances set-service-account etl01 --scopes=devstorage.read_only), then start it.", _x_scopes),
        ("verify", "gsutil ls on the bucket works from etl01", "Run the same command again on the running VM.", _x_final),
    ],
    constraints=[_x_constraints],
    limitations=["Only the Cloud Storage scopes and roles needed here are modelled; the metadata server, token caching and OS Login are not."],
)


# ── 8. gcp-vpc-peering-one-sided ─────────────────────────────────────────────────────────────────────────────────
def _setup_peering(s):
    _drop_fw(s, "allow-http", "allow-ssh")
    s["networks"].append({"name": "vpc-data", "mode": "custom", "peerings": [],
                          "subnets": [{"name": "subnet-data", "region": "us-central1", "range": "10.200.0.0/20", "private_google_access": False}]})
    s["networks"][0]["peerings"] = [{"name": "peer-prod-to-data", "peer": "vpc-data"}]
    s["firewall_rules"].append({"id": f"fw-{_hex()}", "name": "data-allow-ssh-iap", "network": "vpc-data", "direction": "INGRESS", "priority": 1000,
                                "action": "ALLOW", "source_ranges": [gm.IAP_RANGE], "protocols": "tcp:22", "target_tags": ["db"],
                                "disabled": False, "description": ""})
    _add_vm(s, "db01", internal_ip="10.200.0.4", external_ip=None, tags=["db"], network="vpc-data", subnet="subnet-data", listens=[22, 5432])
    _remember(s)


def _v_peer(s):
    return m2.peering_active(s, "vpc-prod", "vpc-data"), "the peering is INACTIVE: vpc-prod created its side but vpc-data has not created the matching peering"


def _v_fw(s):
    ok, rule = gm.firewall_verdict(s, inst(s, "db01"), direction="INGRESS", remote_ip="10.128.0.4", port=5432)
    if not ok:
        return False, "vpc-data's firewall still blocks tcp:5432 from web01's range 10.128.0.0/20 (peering does not bypass the destination VPC's firewall)"
    return True, ""


def _v_final(s):
    for ok, why in (_v_peer(s), _v_fw(s)):
        if not ok:
            return False, why
    e = _ctest(s, source="web01", port=5432)
    if not e or e["verdict"] != "REACHABLE" or e.get("destination_ip") != "10.200.0.4":
        return False, "run a Connectivity Test from web01 to 10.200.0.4:5432 after the fixes: it must say REACHABLE"
    return True, ""


def _v_constraints(s):
    ok, why = _no_world(s, 5432, 22)
    if not ok:
        return ok, why
    if inst(s, "db01").get("external_ip"):
        return False, "db01 must stay private"
    for r in s["firewall_rules"]:
        if r.get("network") == "vpc-data" and r.get("action") == "ALLOW" and gm.covers(r.get("source_ranges") or [], "0.0.0.0/0"):
            return False, f"{r['name']} opens vpc-data to the world"
    return _need_same(s, ("i", "db01"))


LABS.register(
    "gcp-vpc-peering-one-sided",
    title="web01 cannot reach the database in the peered VPC",
    ticket="web01 in vpc-prod must connect to Postgres on db01 (10.200.0.4:5432) in vpc-data. vpc-prod already has a peering to vpc-data, "
           "yet connections hang. Make the path work with least exposure and prove it with a Connectivity Test.",
    setup=_setup_peering,
    tasks=[
        ("diagnose", "Run a Connectivity Test from web01 to 10.200.0.4 port 5432 and read the first failure", "Connectivity Tests > source VM web01, destination 10.200.0.4, port 5432.", lambda s: (bool(_ctest(s, source="web01", port=5432, destination_ip="10.200.0.4", verdict="UNREACHABLE")), "run a Connectivity Test from web01 to 10.200.0.4:5432 first")),
        ("peering", "Create the matching peering from vpc-data to vpc-prod so the peering becomes ACTIVE", "VPC network > VPC network peering > Create (gcloud compute networks peerings create peer-data-to-prod --network=vpc-data --peer-network=vpc-prod).", _v_peer),
        ("firewall", "Allow tcp:5432 from 10.128.0.0/20 to instances tagged db in vpc-data", "Create a firewall rule in vpc-data: ingress allow tcp:5432, source 10.128.0.0/20, target tag db.", _v_fw),
        ("verify", "A Connectivity Test from web01 to db01:5432 is REACHABLE", "Run the test again.", _v_final),
    ],
    constraints=[_v_constraints],
    limitations=["Peering is modelled as two directional peerings that must both exist; custom-route import/export, subnet-route filtering and transitive peering are not simulated."],
)
