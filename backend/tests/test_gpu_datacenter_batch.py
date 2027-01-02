"""GPU, data centre and bare-metal behaviour: the tools answer from one provider per vendor, a failed floor GPU reaches
Kubernetes, and the newer commands (power-cap types, TransferBench, gpu-admin-tools, Redfish BIOS) do what they say."""
import json
import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import baremetal_engine as bm
from apps.vmware_sim import datacenter_ai_hall as hall_mod
from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import gpu_engine  # noqa: F401  (registers the node commands)
from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim import gpu_topics as T
from apps.vmware_sim import gpu_world as W
from apps.vmware_sim import k8s_engine, k8s_kubectl
from apps.vmware_sim.gpu_fleet.amd import host as amd_host

from .test_sim_store import SimStoreTestCase

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "gpu-dc-batch"}}


def run(S, line):
    return sh.run_line(S, line)["out"]


def amd_world():
    S = W.base_world("batch-amd", sku="h100-80", nvswitch=False)
    node = amd_host.amd_world(S)
    return S, node


class NodeConsoleTests(SimpleTestCase):
    def test_power_cap_accepts_the_cap_type_and_the_short_form(self):
        S, node = amd_world()
        for line, watts in (("amd-smi set --power-cap ppt0 550 --gpu 1", 550), ("amd-smi set -o ppt0 600 --gpu 1", 600),
                            ("amd-smi set --power-cap 500 --gpu 1", 500)):
            self.assertIn("Successfully set", run(S, line), line)
            self.assertEqual(node["gpus"][1]["power_cap"], watts)
        self.assertIn("unsupported", run(S, "amd-smi set --power-cap ppt1 500 --gpu 1"))

    def test_transferbench_shows_a_lost_xgmi_link(self):
        S, node = amd_world()
        out = run(S, "TransferBench p2p")
        self.assertIn("SIMULATED", out)
        self.assertNotIn("22.0", out)
        node["gpus"][2]["xgmi_down"] = True
        self.assertIn("22.0", run(S, "TransferBench p2p"))
        self.assertIn("command not found", run(W.base_world("batch-nv", sku="h100-80"), "TransferBench p2p"))

    def test_b200_is_in_the_catalog(self):
        S = W.base_world("batch-b200", sku="b200-180", nvswitch=False)
        self.assertIn("183359MiB", run(S, "nvidia-smi"))
        self.assertIn("1g.23gb", run(S, "nvidia-smi mig -lgip -i 0"))

    def test_gpu_admin_tools_modes(self):
        S = W.base_world("batch-cc", sku="h100-80", nvswitch=True)
        S["procs"] = []
        tool = "sudo python3 nvidia_gpu_tools.py --devices gpus"
        self.assertIn("CC mode is off", run(S, f"{tool} --query-cc-mode"))
        self.assertIn("staged", run(S, f"{tool} --set-cc-mode=on"))
        self.assertIn("pending: on", run(S, f"{tool} --query-cc-mode"))
        run(S, "nvidia-smi --gpu-reset")
        self.assertNotIn("pending", run(S, f"{tool} --query-cc-mode"))
        self.assertIn("exclusive", run(S, f"{tool} --set-ppcie-mode=on --reset-after-ppcie-mode-switch"))
        run(S, f"{tool} --set-cc-mode=off --reset-after-cc-mode-switch")
        self.assertIn("set to on", run(S, f"{tool} --set-ppcie-mode=on --reset-after-ppcie-mode-switch"))
        old = W.base_world("batch-a100", sku="a100-80")
        self.assertIn("not supported", run(old, "python3 ./nvidia_gpu_tools.py --gpu=0 --query-cc-mode"))

    def test_the_ticket_tool_is_labelled_as_lab_tooling(self):
        S = W.base_world("batch-rma")
        T.part("gpu-b300-hbm-ecc-threshold")["setup"](S)
        outputs = [run(S, line) for line in T.solution("gpu-b300-hbm-ecc-threshold")]
        self.assertTrue(any("lab tooling, not a vendor command" in text for text in outputs), outputs)


@override_settings(CACHES=LOCMEM)
class HallToolTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        patcher = mock.patch.object(hall_mod, "now", lambda: 1_000.0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sid = str(uuid.uuid4())
        dc.get_state(self.sid, "dc-dimm-ecc-replace")

    def sh(self, line, host):
        res = dc.apply_action(self.sid, "aihall_exec", {"line": line, "host": host})
        self.assertTrue(res["ok"], res)
        return res["output"]

    def test_nvidia_tools_come_from_the_node_provider(self):
        self.assertIn("550.90.07", self.sh("nvidia-smi", "dgx-02"))
        self.assertIn("Serial Number", self.sh("nvidia-smi -q", "dgx-02"))
        self.assertIn("8 GPUs found", self.sh("dcgmi discovery -l", "dgx-02"))
        self.assertIn("was set to 500.00 W", self.sh("nvidia-smi -pl 500", "dgx-02"))
        self.assertIn("500.00 W", self.sh("nvidia-smi --query-gpu=power.limit --format=csv", "dgx-02"))
        self.assertNotIn("Targeted Power", self.sh("dcgmi diag -r 1", "dgx-02"))
        self.assertIn("Targeted Power", self.sh("dcgmi diag -r 2", "dgx-02"))
        self.assertIn("not modelled", self.sh("nvidia-smi --gpu-reset", "dgx-02"))

    def test_amd_tools_come_from_the_amd_provider(self):
        self.assertIn("MARKET_NAME: AMD Instinct MI300X", self.sh("amd-smi static --asic", "amd-01"))
        self.assertIn("SOCKET_POWER", self.sh("amd-smi metric -p", "amd-01"))
        out = self.sh("rocm-smi", "amd-01")
        self.assertIn("ROCm System Management Interface", out)
        self.assertIn("PwrCap", out)
        self.assertIn("Serial Number", self.sh("rocm-smi --showid", "amd-01"))

    def test_redfish_bios_and_secure_boot_apply_at_the_next_boot(self):
        curl = f"curl -k -u {hall_mod.BMC_USER}:{hall_mod.BMC_PASSWORD} "
        base = "https://10.40.1.11/redfish/v1/Systems/DGX"
        self.assertIn("enabled", self.sh("mokutil --sb-state", "dgx-01"))
        self.assertIn("204", self.sh(f"{curl}-X PATCH -d '{{\"Attributes\":{{\"Sriov\":\"Disabled\"}}}}' {base}/Bios/Settings", ""))
        self.assertIn("204", self.sh(f"{curl}-X PATCH -d '{{\"SecureBootEnable\":false}}' {base}/SecureBoot", ""))
        self.assertEqual(json.loads(self.sh(f"{curl}{base}/Bios", ""))["Attributes"]["Sriov"], "Enabled")
        self.assertIn("enabled", self.sh("mokutil --sb-state", "dgx-01"))
        self.sh("reboot", "dgx-01")
        self.assertEqual(json.loads(self.sh(f"{curl}{base}/Bios", ""))["Attributes"]["Sriov"], "Disabled")
        self.assertIn("disabled", self.sh("mokutil --sb-state", "dgx-01"))
        self.assertIn("must be one of", self.sh(f"{curl}-X PATCH -d '{{\"Attributes\":{{\"Sriov\":\"x\"}}}}' {base}/Bios/Settings", ""))


@override_settings(CACHES=LOCMEM)
class LxdSmiTests(SimpleTestCase):
    def test_nvidia_smi_in_an_instance_follows_the_passed_through_gpu(self):
        sid = str(uuid.uuid4())
        bm.get_state(sid, "ai-infra-lxd-gpu-passthrough")
        bm.apply_action(sid, "login", {"user": "admin"})

        def smi(command="nvidia-smi"):
            return bm.apply_action(sid, "lxd_exec_echo", {"name": "infer-svc", "command": command})["output"]

        bm.apply_action(sid, "lxd_config_device_add", {"name": "infer-svc", "device": "gpu", "type": "gpu", "pci": "0000:19:00.0"})
        self.assertIn("Persistence-M", smi())
        self.assertIn("00000000:19:00.0", smi())
        self.assertIn("UUID: GPU-", smi("nvidia-smi -L"))
        self.assertIn("Insufficient Permissions", smi("nvidia-smi -pl 100"))


class FloorGpuKubernetesTests(SimStoreTestCase):
    def test_a_failed_floor_gpu_lowers_the_node_and_crashes_its_pod(self):
        sid = str(self._session().id)
        slug = "k8s-gpu-feature-discovery-scheduling"
        k8s_engine.get_state(sid, slug)
        entry = k8s_engine._load_session(sid)
        manifest = ("apiVersion: v1\nkind: Pod\nmetadata:\n  name: holder\nspec:\n  nodeSelector:\n"
                    "    kubernetes.io/hostname: gpu-worker-1\n  containers:\n  - name: c\n    image: ubuntu:22.04\n"
                    "    command: [\"sleep\", \"1d\"]\n    resources:\n      limits:\n        nvidia.com/gpu: 1\n")
        text, code = k8s_kubectl.run_line(entry["state"], f"kubectl apply -f - <<EOF\n{manifest}EOF")
        self.assertEqual(code, 0, text)
        k8s_engine._save_session(sid, entry)

        def look():
            k8s_engine.get_state(sid, slug)
            state = k8s_engine._load_session(sid)["state"]
            node, pod = (next(o for o in k8s_kubectl.M.listing(state, kind, None) if o["metadata"]["name"] == name)
                         for kind, name in (("Node", "gpu-worker-1"), ("Pod", "holder")))
            crashed = any((c.get("state") or {}).get("waiting", {}).get("reason") == "CrashLoopBackOff"
                          for c in pod["status"].get("containerStatuses") or [])
            return (node["status"]["allocatable"]["nvidia.com/gpu"],
                    "CrashLoopBackOff" if crashed else pod["status"]["phase"])

        self.assertEqual(look(), ("8", "Running"))

        def floor(health):
            dc.get_state(sid)
            stored = dc._load(sid)
            next(s for s in stored["state"]["servers"] if s["hostname"] == "gpu-node-01")["components"]["gpu"] = health
            dc._save(sid, stored)

        floor("failed")
        self.assertEqual(look(), ("7", "CrashLoopBackOff"))  # Kubernetes does not evict it
        floor("healthy")
        self.assertEqual(look(), ("8", "Running"))


class FloorGpuEventTests(SimStoreTestCase):
    def test_one_floor_fault_reaches_the_bmc_log_the_node_and_the_metrics(self):
        from apps.vmware_sim.gpu_fleet import events

        sid = str(self._session().id)
        slug = "k8s-gpu-feature-discovery-scheduling"
        k8s_engine.get_state(sid, slug)
        dc.get_state(sid)
        stored = dc._load(sid)
        server = next(s for s in stored["state"]["servers"] if s["hostname"] == "gpu-node-01")
        server["components"]["gpu"] = "healthy"
        for card in server["hardware"]["gpus"]:
            card["status"] = "healthy"
        dc._save(sid, stored)

        def samples(name, **labels):
            return [m["value"] for m in events.metrics(sid)
                    if m["name"] == name and all(m["labels"].get(k) == v for k, v in labels.items())]

        def node_gpus():
            k8s_engine.get_state(sid, slug)
            return samples("kube_node_status_allocatable", node="gpu-worker-1", resource="nvidia_com_gpu")

        self.assertEqual(node_gpus(), [8])
        dc.apply_action(sid, "inject_failure", {"preset": "gpu", "asset_id": "srv-r03-u08", "unit_id": "GPU2"})
        sel = next(s for s in dc.get_state(sid)["state"]["servers"] if s["id"] == "srv-r03-u08")["bmc"]["sel"]
        self.assertIn("GPU2: device not responding", sel[0]["message"])
        self.assertEqual(node_gpus(), [7])
        self.assertEqual(samples("DCGM_FI_DEV_XID_ERRORS", gpu="2", Hostname="gpu-node-01"), [79])
        self.assertEqual(samples("DCGM_FI_DEV_XID_ERRORS", gpu="0", Hostname="gpu-node-01"), [0])
        self.assertEqual(samples("DCGM_FI_DEV_COUNT", Hostname="gpu-node-01"), [3])
        dc.apply_action(sid, "replace_gpu", {"asset_id": "srv-r03-u08", "unit_id": "GPU2"})
        self.assertEqual(node_gpus(), [8])
        sel = next(s for s in dc.get_state(sid)["state"]["servers"] if s["id"] == "srv-r03-u08")["bmc"]["sel"]
        self.assertEqual(sel[0]["message"], "GPU2: device present and healthy")


@override_settings(CACHES=LOCMEM)
class RedfishTaskTests(SimpleTestCase):
    def test_a_firmware_update_leaves_a_task_that_can_be_read_back(self):
        from apps.vmware_sim.datacenter_ai_shell import _redfish

        hall = hall_mod.ensure({})
        dev = next(d for d in hall["devices"] if d.get("bmc_ip") and d["vendor"] == "Dell" and hall_mod.bmc_up(hall, d) and hall_mod.mgmt_ok(hall))
        base = f"https://{dev['bmc_ip']}/redfish/v1"
        auth = f"{hall_mod.BMC_USER}:{hall_mod.BMC_PASSWORD}"

        def get(path, *extra):
            return json.loads(_redfish(hall, ["-k", "-u", auth, *extra, base + path]))

        self.assertEqual(get("/TaskService/Tasks")["Members@odata.count"], 0)
        update = get("/UpdateService/Actions/UpdateService.SimpleUpdate", "-d", '{"ImageURI": "http://repo/bmc-7.20.bin"}')
        task = get(update["@odata.id"][len("/redfish/v1"):])
        self.assertEqual((task["TaskState"], task["PercentComplete"]), ("Completed", 100))
        self.assertIn("404", get("/TaskService/Tasks/99")["error"]["message"])
