"""Cross-technology labs: untouched fails, solving only one tool still fails (whichever side), solving both passes."""

import json
import uuid
from types import SimpleNamespace

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs import crosstech
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import (aws_engine, awx_engine, baremetal_engine, cicd_engine, datacenter_engine, engine, k8s_engine,
                             monitoring_engine, terraform_engine)

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "crosstech-labs"}}
WAIT = ("__wait__", {})


def vm(action, **kw):
    return (action, kw)


def svc(asset, op, **kw):
    return ("service_mode_action", {"asset_id": asset, "op": op, **kw})


def cli(cmd):
    return ("terraform_cli", {"command": cmd})


def tf_edit(old, new):
    return ("__edit__", {"old": old, "new": new})


TF_APPLY = cli("terraform apply -auto-approve")

# slug -> {side: steps}. "linux" steps are terminal lines.
FIX = {
    "xt-rightsize-orders-api": {
        "vmware": [vm("power_off", vm_name="api-prod-01"), vm("edit_vm", vm_name="api-prod-01", cpu=4, memory_mb=8192),
                   vm("power_on", vm_name="api-prod-01")],
        "linux": ["sed -i 's/HEAP_MB=12288/HEAP_MB=6144/' /etc/sysconfig/orders-api", "systemctl enable --now orders-api"]},
    "xt-db-snapshot-and-hardening": {
        "vmware": [("__delete_snapshot__", {"vm": "db-prod-01", "name": "pre-upgrade-2024-01"}),
                   vm("take_snapshot", vm_name="db-prod-01", name="pre-hardening")],
        "linux": ["sed -i 's/^PermitRootLogin yes/PermitRootLogin no/' /etc/ssh/sshd_config", "chmod 600 /etc/orders/db.env"]},
    "xt-backup-network-rsync": {
        "vmware": [vm("create_portgroup", name="Backup-VLAN-150", vlan=150),
                   ("__edit_nic__", {"vm": "api-prod-01", "network": "Backup-VLAN-150"})],
        "linux": ["firewall-cmd --permanent --add-port=873/tcp", "firewall-cmd --reload", "systemctl enable --now rsyncd"]},
    "xt-esxi-evacuate-psu": {
        "vmware": [vm("migrate_vm", vm_name="db-prod-01", target_host="esxi-01.fixitlab.local"),
                   vm("migrate_vm", vm_name="monitor-prod-01", target_host="esxi-01.fixitlab.local"),
                   ("__migrate_rest__", {}), vm("enter_maintenance", host_name="esxi-02.fixitlab.local")],
        "datacenter": [svc("srv-r05-u10", "hotswap_psu", psu_id="PSU1")]},
    "xt-db-array-and-backup-job": {
        "datacenter": [("raid_assign_hotspare", {"asset_id": "srv-r02-u10", "disk_id": "PD5"}),
                       ("raid_rebuild", {"asset_id": "srv-r02-u10", "vd_id": "VD1"}), *[("live_tick", {})] * 6],
        "linux": ["chmod 755 /usr/local/bin/backup.sh", "sed -i 's/^#30 1/30 1/' /etc/cron.d/nightly-backup"]},
    "xt-web-cable-and-https": {
        "datacenter": [("plug_cable", {"asset_id": "srv-r01-u12", "cable_id": "NIC1-rear"})],
        "linux": ["systemctl enable --now nginx", "firewall-cmd --permanent --add-service=https", "firewall-cmd --reload"]},
    "xt-gpu-fan-and-powercap": {
        "datacenter": [("replace_fan", {"asset_id": "srv-r03-u08"})],
        "linux": ["systemctl disable --now gpu-powercap", "systemctl enable --now training"]},
    "xt-switch-vlan-and-gateway": {
        "datacenter": [("switch_cli", {"switch_id": "sw-core-01", "command": "interface Ethernet1"}),
                       ("switch_cli", {"switch_id": "sw-core-01", "command": "switchport access vlan 10"})],
        "linux": ["nmcli con mod eth0 ipv4.gateway 10.20.0.1 ipv4.dns 10.20.0.53", "nmcli con up eth0"]},
    "xt-maas-deploy-ansible-inventory": {
        "baremetal": [("maas_commission", {"machine_ids": [1]}), WAIT,
                      ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
        "linux": ["sed -i 's/^10.10.20.55/10.10.20.11/' /etc/ansible/hosts"]},
    "xt-lxd-backend-and-proxy": {
        "baremetal": [("lxd_start", {"name": "batch-job"})],
        "linux": ["sed -i 's/10.10.2.99/10.10.2.6/' /etc/nginx/conf.d/api.conf", "systemctl enable --now nginx"]},
    "xt-terraform-bucket-k8s-backup": {
        "terraform": [("__append__", {"text": '\nresource "aws_s3_bucket" "backups" {\n  bucket = "acme-orders-backups-prod"\n}\n'}),
                      TF_APPLY],
        "k8s": ["kubectl patch configmap backup-config -n shop --type=merge -p '{\"data\":{\"BUCKET\":\"acme-orders-backups-prod\"}}'",
                "kubectl scale deployment backup-agent -n shop --replicas=2"]},
    "xt-api-port-terraform-and-host": {
        "terraform": [tf_edit("from_port   = 22\n    to_port     = 22", "from_port   = 8443\n    to_port     = 8443"),
                      tf_edit('cidr_blocks = ["0.0.0.0/0"]', 'cidr_blocks = ["10.0.0.0/8"]'), TF_APPLY],
        "linux": ["firewall-cmd --permanent --add-port=8443/tcp", "firewall-cmd --reload", "systemctl enable --now orders-api"]},
}


from apps.labs import crosstech_combos  # noqa: E402

FIX.update({slug: crosstech_combos.fixes(slug) for slug in crosstech_combos.COMBOS})


HOST1 = "esxi-01.fixitlab.local"


def _node_fix(change: str, host_part: str, gpu_reset: str):
    """Drain, repair on the floor under change control, reset, return the node. The floor refuses any other order."""
    return {"k8s": ["kubectl drain gpu-worker-1 --ignore-daemonsets --delete-emptydir-data -n ml"],
            "datacenter": [("__change__", {"title": change}), (host_part, {"asset_id": "srv-r03-u08"})],
            "k8s:2": [gpu_reset, "kubectl uncordon gpu-worker-1"]}


# Hardware incidents: the sides have an order, so a key "side:2" is that tool's second visit.
HW_FIX = {
    "xt-hw-gpu-xid79-node": _node_fix("Replace the GPU in gpu-node-01", "replace_gpu",
                                      "ssh gpu-worker-1 nvidia-smi --gpu-reset -i 3"),
    "xt-hw-amd-gpu-overheat": _node_fix("Replace the fan in gpu-node-01", "replace_fan",
                                        "ssh gpu-worker-1 amd-smi reset --gpureset -g 2"),
    "xt-hw-esxi-dimm": {
        "vmware": [("__empty_host__", {"host": "host-01", "target": "esxi-02.fixitlab.local"}),
                   vm("enter_maintenance", host_name=HOST1)],
        "datacenter": [("__change__", {"title": "Replace the DIMM in esxi-01"}), ("replace_dimm", {"asset_id": "srv-r01-u12"}),
                       ("bmc_power", {"asset_id": "srv-r01-u12", "mode": "cycle"})],
        "vmware:2": [vm("exit_maintenance", host_name=HOST1)],
    },
}


class CrossDriver:
    """Plays one side of a lab against its engine (or the terminal host)."""

    def __init__(self, slug):
        self.slug, self.sid = slug, str(uuid.uuid4())
        self.host = None
        if crosstech.LABS[slug].host:
            self.host = UnifiedSimulationEngine(scenario_slug=slug, simulation_type="rhel")
            assert crosstech.apply_host(slug, self.host.shell)
        crosstech.task_results(self.sid, slug, self.state)

    def state(self):
        return self.host.shell.state if self.host else None

    def passed(self):
        return crosstech.validate(self.sid, self.slug, self.state)

    def side(self, kind, steps):
        kind = kind.split(":")[0]
        for step in steps:
            if kind == "linux":
                self.host.shell.run(step)
            elif kind == "k8s":
                res = k8s_engine.run_command(self.sid, step, self.slug)
                assert res["exit_code"] == 0, (step, res["output"])
            else:
                self.act(kind, *step)

    def act(self, kind, action, payload):
        payload = dict(payload)
        module = {"vmware": engine, "datacenter": datacenter_engine, "baremetal": baremetal_engine,
                  "terraform": terraform_engine, "aws": aws_engine, "awx": awx_engine, "cicd": cicd_engine,
                  "monitoring": monitoring_engine}[kind]
        if action == "__wait__" and kind == "awx":
            entry = awx_engine._load(self.sid)     # jobs finish on the wall clock: age them instead of sleeping
            for job in entry["state"].get("jobs") or []:
                if job.get("started_ts"):
                    job["started_ts"] -= 3600
            awx_engine._advance_jobs(entry["state"])
            awx_engine._save(self.sid, entry)
            return
        if action == "__wait__":
            entry = baremetal_engine._load(self.sid)
            baremetal_engine._tick(entry["state"], now=baremetal_engine._now() + 10_000, session_id=self.sid)
            baremetal_engine._save(self.sid, entry)
            return
        if action == "__change__":
            def change(**kw):
                res = datacenter_engine.apply_action(self.sid, "change_ops", kw)
                assert res.get("ok"), (kw, res)
                return res
            cid = change(op="create", title=payload["title"])["change_calendar"]["changes"][0]["id"]
            for op in ("submit_cab", "cab_approve", "implement"):
                change(op=op, change_id=cid)
            return
        if action == "__empty_host__":
            for v in list(engine._load_session(self.sid)["state"]["vms"]):
                if v.get("host_id") == payload["host"]:
                    self.act(kind, "migrate_vm", {"vm_name": v["name"], "target_host": payload["target"]})
            return
        if action == "__edit_nic__":
            state = engine._load_session(self.sid)["state"]
            nic = next(v for v in state["vms"] if v["name"] == payload["vm"])["nics"][0]
            net = next(n for n in state["networks"] if n["name"] == payload["network"])
            action, payload = "edit_nic", {"vm_name": payload["vm"], "nic_id": nic["id"], "network_id": net["id"]}
        if action == "__delete_snapshot__":
            state = engine._load_session(self.sid)["state"]
            snap = next(s for v in state["vms"] if v["name"] == payload["vm"] for s in v["snapshots"] if s["name"] == payload["name"])
            action, payload = "delete_snapshot", {"vm_name": payload["vm"], "snapshot_id": snap["id"]}
        if action == "__migrate_rest__":
            for v in list(engine._load_session(self.sid)["state"]["vms"]):
                if v.get("host_id") == "host-02":
                    self.act(kind, "migrate_vm", {"vm_name": v["name"], "target_host": "esxi-01.fixitlab.local"})
            return
        if action in ("__edit__", "__append__"):
            files = dict(terraform_engine._load(self.sid)["state"]["files"])
            if action == "__append__":
                files["main.tf"] += payload["text"]
            else:
                assert payload["old"] in files["main.tf"], payload["old"]
                files["main.tf"] = files["main.tf"].replace(payload["old"], payload["new"], 1)
            action, payload = "save_files", {"files": files}
        if module in (baremetal_engine, awx_engine):
            module.apply_action(self.sid, "login", {})
        res = module.apply_action(self.sid, action, payload)
        assert res.get("ok") is not False, f"{action} {payload} refused: {res}"


@override_settings(CACHES=LOCMEM)
class CrossTechLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_every_lab_has_a_two_sided_fix(self):
        self.assertEqual(set(FIX) | set(HW_FIX), set(crosstech.LABS))
        for slug, sides in HW_FIX.items():
            self.assertEqual({k.split(":")[0] for k in sides}, set(crosstech.LABS[slug].consoles), slug)
        self.assertGreaterEqual(len(FIX), 12)
        for slug, sides in FIX.items():
            lab = crosstech.LABS[slug]
            self.assertEqual(set(sides), set(lab.consoles) | ({"linux"} if lab.host else set()), slug)

    def test_untouched_fails(self):
        for slug in [*FIX, *HW_FIX]:
            with self.subTest(slug):
                d = CrossDriver(slug)
                ok, why = d.passed()
                self.assertFalse(ok)
                self.assertTrue(why)
                rows = crosstech.task_results(d.sid, slug, d.state)
                self.assertFalse(any(r["done"] for r in rows if not r["id"].endswith("constraint")), rows)

    def test_one_side_alone_fails_and_both_pass(self):
        for slug, sides in FIX.items():
            for first in sides:
                with self.subTest(lab=slug, only=first):
                    d = CrossDriver(slug)
                    d.side(first, sides[first])
                    ok, why = d.passed()
                    self.assertFalse(ok, f"{first} alone solved it")
                    for other in sides:
                        if other != first:
                            d.side(other, sides[other])
                    ok, why = d.passed()
                    self.assertTrue(ok, why)

    def test_hardware_incidents_need_every_step_in_order(self):
        for slug, sides in HW_FIX.items():
            with self.subTest(slug):
                d = CrossDriver(slug)
                names = list(sides)
                for name in names:
                    ok, why = d.passed()
                    self.assertFalse(ok, f"passed before {name}")
                    d.side(name, sides[name])
                ok, why = d.passed()
                self.assertTrue(ok, why)

    def test_host_commands_survive_a_worker_restore(self):
        from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
        for slug, sides in FIX.items():
            if "linux" not in sides:
                continue
            with self.subTest(slug):
                d = CrossDriver(slug)
                d.host = restore_engine(snapshot_engine(d.host))
                for kind, steps in sides.items():
                    d.side(kind, steps)
                ok, why = d.passed()
                self.assertTrue(ok, why)


@override_settings(CACHES=LOCMEM)
class CrossTechConsolePathTests(SimpleTestCase):
    """What the lab page opens: every console listed for a cross-technology lab shows that lab's own graded world."""

    MODULES = {"vmware": engine, "datacenter": datacenter_engine, "baremetal": baremetal_engine,
               "terraform": terraform_engine, "k8s": k8s_engine, "aws": aws_engine, "awx": awx_engine, "cicd": cicd_engine,
               "monitoring": monitoring_engine}

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_every_console_shows_the_tickets_tasks(self):
        for slug, lab in crosstech.LABS.items():
            for kind in lab.consoles:
                with self.subTest(lab=slug, console=kind):
                    sid = str(uuid.uuid4())
                    view = json.dumps(self.MODULES[kind].get_state(sid, slug), default=str)
                    ensure, results, _check = crosstech._engine(kind)
                    for row in results(sid, slug):
                        self.assertIn(json.dumps(row["text"]), view)

    def test_the_lab_session_lists_the_consoles(self):
        for slug, lab in crosstech.LABS.items():
            with self.subTest(slug):
                listed = crosstech.consoles_for(SimpleNamespace(slug=slug, consoles=[]))
                self.assertTrue(set(lab.consoles) <= set(listed), listed)
                self.assertEqual("terminal" in listed, lab.host is not None)
        self.assertEqual(crosstech.consoles_for(SimpleNamespace(slug="k8s-not-a-ticket", consoles=["k8s"])), [])

    def test_kubernetes_sides_open_on_the_tickets_namespace_with_editor_files_shared(self):
        manifest = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: xt-note\ndata:\n  a: b\n"
        for slug, lab in crosstech.LABS.items():
            if "k8s" not in lab.consoles:
                continue
            with self.subTest(slug):
                sid = str(uuid.uuid4())
                view = k8s_engine.get_state(sid, slug)
                self.assertTrue(view["graded"])
                self.assertTrue(view["limitations"])
                ns = view["cluster"]["lab_ns"]
                steps = " ".join((FIX.get(slug) or HW_FIX[slug])["k8s"])
                self.assertIn(f"-n {ns}", steps)
                # A file saved in the editor is the file the terminal applies, on the cluster the console shows.
                saved = k8s_engine.apply_action(sid, "save_manifest", {"name": "note.yaml", "text": manifest})
                self.assertTrue(saved["ok"], saved)
                applied = k8s_engine.run_command(sid, f"kubectl apply -f note.yaml -n {ns}", slug)
                self.assertEqual(applied["exit_code"], 0, applied["output"])
                names = [(c["namespace"], c["name"]) for c in k8s_engine.get_state(sid, slug)["cluster"]["configmaps"]]
                self.assertIn((ns, "xt-note"), names)
