"""GPU-fleet (MAAS / LXD / image factory) and AI-floor power labs: each grades its own fault, so no lab's fix solves
another, the untouched lab fails, and every step of the documented fix is needed."""

import pathlib
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import baremetal_engine as bm
from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim.baremetal_labs import LABS, VAULT_MAAS

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "fleet-labs"}}
WAIT = ("__wait__", {})
PIPELINE = ("__pipeline__", {})

NVME = ["nvme0n1", "nvme1n1", "nvme2n1", "nvme3n1"]
CLOUD_INIT_LINES = """      write_files:
        - path: /etc/modprobe.d/blacklist-nouveau.conf
          content: |
            blacklist nouveau
      ntp:
        enabled: true
        servers: [ntp.ubuntu.com]
"""


def params(mid, **kw):
    base = {"machine_id": mid, "power_type": "ipmi", "power_address": f"10.20.0.{100 + mid}", "power_user": "maas",
            "power_pass": VAULT_MAAS, "power_driver": "LAN_2_0", "privilege_level": "OPERATOR"}
    base.update(kw)
    return ("bm_set_power_params", base)


def commission(*mids):
    return [("maas_commission", {"machine_ids": list(mids)}), WAIT]


def deploy(*mids, image="ubuntu/jammy", kernel=None):
    payload = {"machine_ids": list(mids), "boot_resource": image}
    if kernel:
        payload["hwe_kernel"] = kernel
    return [("maas_deploy", payload), WAIT]


IDE = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "packer" / "PackerWorkspaceIde.jsx"


def ide_template(extra: str = "") -> str:
    """The template the Packer workspace opens with, optionally with extra cloud-config lines typed into it."""
    text = IDE.read_text(encoding="utf-8").split("const DEFAULT_MAIN = `", 1)[1].split("\n`\n", 1)[0]
    text = text.replace("\\$", "$")
    marker = "      #cloud-config\n"
    assert marker in text
    return text.replace(marker, marker + extra)


RELEASE_ERASE = [("maas_release", {"machine_ids": [2], "erase": True, "secure_erase": True}), WAIT]

FIX = {
    "ai-infra-maas-commission-h100": [params(1), *commission(1), *deploy(1),
                                      ("maas_set_pool", {"machine_id": 1, "pool": "production"})],
    "ai-infra-maas-commission-h200": [("bm_storage_op", {"machine_id": 1, "op": "create_raid", "level": 0, "devices": NVME}),
                                      ("bm_storage_op", {"machine_id": 1, "op": "format", "device": "md0", "fs": "xfs",
                                                         "mount": "/scratch"}), *deploy(1)],
    "ai-infra-maas-commission-b300": [*commission(1), *deploy(1, kernel="hwe-22.04"),
                                      ("maas_tag_machine", {"hostname": "b300-gpu-01", "tag": "inference"})],
    "ai-infra-maas-commission-mi300x": [("maas_upload_boot_resource", {"name": "custom/mi300x-jammy",
                                                                       "architecture": "amd64/generic"}),
                                        *commission(1), *deploy(1, image="custom/mi300x-jammy")],
    "ai-infra-maas-commission-a4000": [params(3), *commission(3), *deploy(3),
                                       ("maas_set_pool", {"machine_id": 3, "pool": "workstations"})],
    "ai-infra-maas-commission-a6000": [("maas_mark_broken", {"machine_id": 4, "comment": "DIMM_C2 uncorrectable ECC"}),
                                       ("bm_work_order", {"machine_id": 4, "kind": "replace_dimm", "component": "C2"}),
                                       ("maas_mark_fixed", {"machine_id": 4}), *commission(4),
                                       ("maas_test", {"machine_id": 4, "tests": ["memtester"]}), WAIT, *deploy(4)],
    "ai-infra-maas-pxe-full-lifecycle": [("maas_controller_restart_service", {"controller": "rack-1", "service": "tftp"}),
                                         *commission(1, 2), *deploy(1, 2)],
    "academy-ai-infra-001-learn-maas": [params(6), *commission(6)],
    "academy-ai-infra-011-learn-maas-2": [("maas_unlock", {"machine_id": 1}),
                                          ("maas_set_zone", {"machine_id": 1, "zone": "ai-row-a"}),
                                          *deploy(1, image="ubuntu/noble", kernel="ga-24.04"),
                                          ("maas_lock", {"machine_id": 1})],
    "academy-ai-infra-021-learn-maas-3": [("maas_mark_broken", {"machine_id": 2, "comment": "BMC link down"}),
                                          ("bm_work_order", {"machine_id": 2, "kind": "restore_bmc_link"}),
                                          ("maas_mark_fixed", {"machine_id": 2}), *commission(2), *deploy(2)],
    "academy-ai-infra-031-learn-maas-4": [*RELEASE_ERASE, *deploy(2),
                                          ("maas_tag_machine", {"hostname": "gpu-node-02", "tag": "serving"})],
    "academy-ai-infra-002-build-lxd": [("lxd_snapshot", {"name": "batch-job", "snapshot": "pre-change"}),
                                       ("lxd_config_set", {"name": "batch-job", "key": "limits.cpu", "value": "4"}),
                                       ("lxd_start", {"name": "batch-job"})],
    "ai-infra-lxd-cluster-gpu": [("lxd_launch", {"name": "gpu-worker-2"}),
                                 ("lxd_config_device_add", {"name": "gpu-worker-2", "device": "gpu0", "type": "gpu"})],
    "ai-infra-lxd-gpu-passthrough-profile": [("lxd_profile_set", {"name": "gpu-passthrough",
                                                                  "config": {"nvidia.runtime": "true"},
                                                                  "devices": {"gpu0": {"type": "gpu"}}}),
                                             ("lxd_start", {"name": "infer-svc"})],
    "ai-infra-lxd-gpu-passthrough-nvidia-smi": [("lxd_config_device_add", {"name": "batch-job", "device": "eth1", "type": "nic",
                                                                           "network": "lxdbr0"}),
                                                ("lxd_restart", {"name": "batch-job"})],
    "academy-ai-infra-010-integration-packer": [PIPELINE, *commission(1), *deploy(1, image="custom/h100-jammy")],
    "ai-infra-imagedev-gpu-sanity-suite": [PIPELINE, ("maas_release", {"machine_ids": [1]}), WAIT,
                                           *deploy(1, image="custom/h100-jammy")],
    "ai-infra-imagedev-cloud-init-gpu": [("__pipeline__", {"extra": CLOUD_INIT_LINES}), *deploy(1, image="custom/h100-jammy")],
}

POWER_FIX = {
    "academy-ai-infra-009-backup-chassis": [
        ("service_mode_action", {"asset_id": "srv-r01-u14", "op": "hotswap_psu", "psu_id": "PSU2"}),
        ("bmc_run_diagnostics", {"asset_id": "srv-r01-u14", "suite": "quick"}),
        ("open_vendor_ticket", {"asset_id": "srv-r01-u14", "component": "power"})],
    "ai-infra-dcops-badge-dock-rma": [
        ("open_vendor_ticket", {"asset_id": "srv-r01-u14", "component": "power"}),
        ("__resolve__", {}),
        ("service_mode_action", {"asset_id": "srv-r01-u14", "op": "hotswap_psu", "psu_id": "PSU1"}),
        ("bmc_power", {"asset_id": "srv-r01-u14", "mode": "on"})],
    "ai-infra-sxm-tray-donor-swap": [
        ("service_mode_action", {"asset_id": "srv-r03-u08", "op": "hotswap_psu", "psu_id": "PSU2"}),
        ("service_mode_action", {"asset_id": "srv-r03-u08", "op": "reconnect_power"}),
        ("service_mode_action", {"asset_id": "srv-r03-u08", "op": "close_cover"}),
        ("service_mode_action", {"asset_id": "srv-r03-u08", "op": "retract_rails"}),
        ("bmc_power", {"asset_id": "srv-r03-u08", "mode": "on"})],
}


class FleetDriver:
    """Plays a FIX table through the two consoles these labs use."""

    def start(self, slug):
        sid = str(uuid.uuid4())
        if slug in POWER_FIX:
            dc.get_state(sid, slug)
        else:
            bm.get_state(sid, slug)
            bm.apply_action(sid, "login", {})
        return sid

    def act(self, sid, action, payload=None):
        payload = dict(payload or {})
        engine = dc if action in ("service_mode_action", "bmc_run_diagnostics", "open_vendor_ticket", "bmc_power",
                                  "resolve_vendor_ticket", "__resolve__", "bmc_login") else bm
        if action == "__wait__":
            entry = bm._load(sid)
            bm._tick(entry["state"], now=bm._now() + 10_000, session_id=sid)
            bm._save(sid, entry)
            return
        if action == "__pipeline__":
            return self.pipeline(sid, ide_template(payload.get("extra", "")))
        if action == "__resolve__":
            ticket = dc._load(str(sid))["state"]["tickets"][-1]
            return self.act(sid, "resolve_vendor_ticket", {"ticket_id": ticket["id"]})
        res = engine.apply_action(sid, action, payload)
        assert res.get("ok") is not False, f"{action} {payload} refused: {res}"
        return res

    def pipeline(self, sid, template):
        payload = {"sku": "h100", "template": template, "files": {"gpu-h100.pkr.hcl": template}}
        self.act(sid, "packer_factory_start_pipeline", payload)
        for _ in range(30):
            run = bm.apply_action(sid, "packer_factory_get_state", {}).get("active_run") or {}
            if run.get("publish_enabled"):
                break
            self.act(sid, "packer_factory_advance_job", {})
        self.act(sid, "packer_factory_publish_artifact", {"sku": "h100"})

    def passed(self, sid, slug):
        if slug in POWER_FIX:
            return dc.validate_datacenter_lab(sid, slug)
        return bm.validate_baremetal_lab(sid, slug)


ALL = {**FIX, **POWER_FIX}


@override_settings(CACHES=LOCMEM)
class FleetLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.d = FleetDriver()

    def play(self, sid, steps):
        for action, payload in steps:
            self.d.act(sid, action, payload)

    def test_untouched_fails_and_documented_fix_passes(self):
        for slug, steps in ALL.items():
            with self.subTest(slug):
                sid = self.d.start(slug)
                ok, why = self.d.passed(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                self.play(sid, steps)
                ok, why = self.d.passed(sid, slug)
                self.assertTrue(ok, why)

    def test_fix_without_its_last_step_fails(self):
        for slug, steps in ALL.items():
            with self.subTest(slug):
                sid = self.d.start(slug)
                last = max(i for i, s in enumerate(steps) if s[0] != "__wait__")
                self.play(sid, steps[:last] + [WAIT] if slug not in POWER_FIX else steps[:last])
                self.assertFalse(self.d.passed(sid, slug)[0])

    def test_no_labs_fix_solves_another(self):
        for slug in ALL:
            for other, steps in ALL.items():
                if other == slug or (slug in POWER_FIX) != (other in POWER_FIX):
                    continue
                with self.subTest(lab=slug, fix=other):
                    sid = self.d.start(slug)
                    for action, payload in steps:
                        try:
                            self.d.act(sid, action, payload)
                        except (AssertionError, IndexError, KeyError):
                            pass
                    self.assertFalse(self.d.passed(sid, slug)[0])

    def test_each_has_tasks_and_a_constraint(self):
        LABS._load()
        for slug in FIX:
            self.assertGreaterEqual(len(LABS.labs[slug]["tasks"]), 2, slug)
            self.assertTrue(LABS.labs[slug]["constraints"], slug)
