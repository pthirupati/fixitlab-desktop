"""End-to-end hardware incidents: one physical fault (``hw_faults``) seen by the datacenter floor and by what runs on
the machine. The fault itself is seeded by ``hw_faults.SEEDS``; these register each side's world and grading.

The order matters and is enforced by the floor: drain or evacuate, approved change, replace the part, reset.
"""
from __future__ import annotations

from apps.vmware_sim import datacenter_labs as dl
from apps.vmware_sim import gpu_model as GM
from apps.vmware_sim import k8s_gpu as G
from apps.vmware_sim import k8s_kubectl as K
from apps.vmware_sim import k8s_model as M
from apps.vmware_sim import k8s_world as W
from apps.vmware_sim import vmware_labs as vl
from apps.vmware_sim.k8s_labs import LABS as K8S
from apps.vmware_sim.k8s_labs import audit_has, dep_healthy

from . import crosstech
from .crosstech import Cross

GPU_NODE, ESXI = "srv-r03-u08", "srv-r01-u12"
_LIM = ["Each tool is a training model: the fault, its temperatures, Xid codes and command output are computed, not "
        "read from hardware. The change calendar's CAB approves when you press approve.",
        "A change covers a machine when its title or impact names the machine."]


def _ok(cond, bad: str):
    return (True, "") if cond else (False, bad)


# ── the floor side, the same shape for every hardware incident ──────────

def _changed(host: str):
    def pred(state):
        changes = (state.get("change_calendar") or {}).get("changes") or []
        return _ok(any(c.get("status") in ("implementing", "verified", "closed")
                       and host in f"{c.get('title', '')} {c.get('impact', '')}".lower() for c in changes),
                   f"no approved change naming {host} has been implemented")
    return pred


def _repaired(state):
    open_now = state.get("hardware_faults")
    return _ok(open_now == [], "the hardware fault is still open: " + "; ".join(
        f"{f['title']} ({f['stage']})" for f in open_now or []))


def _floor(slug: str, title: str, ticket: str, host: str, server_id: str, part: str, how: str) -> None:
    hidden, dl.LABS = dl.LABS, dl.CROSS
    try:
        dl.register(slug, title=title, ticket=ticket, setup=lambda state: None, tasks=[
            ("change", f"The work on {host} has an approved change that was put into implementation",
             f"Change calendar: create a change whose title names {host}, submit to CAB, approve, implement.",
             _changed(host)),
            ("repair", f"The {part} of {host} is replaced and the fault has cleared", how, _repaired),
        ], constraints=[lambda state: dl.all_other_servers_up(state, {server_id})], limitations=_LIM)
    finally:
        dl.LABS = hidden


# ── the Kubernetes side ──────────────────────────────────────────────────

def _sh(state: dict, line: str) -> None:
    text, rc = K.run_line(state, line)
    if rc != 0:
        raise RuntimeError(f"lab setup command failed: {line}: {text}")


def _workload(name: str, resource: str) -> str:
    return f"""apiVersion: apps/v1
kind: Deployment
metadata: {{name: {name}, namespace: ml}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: {name}}}}}
  template:
    metadata: {{labels: {{app: {name}}}}}
    spec:
      containers:
        - name: main
          image: nginx:1.27
          resources: {{limits: {{{resource}: 1}}}}
"""


def _cluster(vendor: str, name: str):
    def setup(state: dict) -> None:
        state["lab_ns"] = "ml"
        G.register_images(state)
        G.add_nodes(state, vendor, 2, 4)
        if vendor == "nvidia":  # the nodes are the floor's H100 servers, not the default A100 ones
            for node in M.listing(state, "Node"):
                if (node.get("_host") or {}).get("gpu"):
                    host = M.name_of(node)
                    node["_host"]["gpu"]["record"] = GM.new_node(f"{state['seed']}:{host}", sku="h100-80", gpus=8,
                                                                 hostname=host, driver=G.NVIDIA_DRIVER)
        W.ensure_namespace(state, "ml")
        if vendor == "nvidia":
            _sh(state, f"helm repo add nvidia {G.NVIDIA_REPO} && helm install gpu-operator -n gpu-operator "
                       "--create-namespace nvidia/gpu-operator")
        else:
            _sh(state, f"helm repo add rocm {G.AMD_REPO} && helm install amd-gpu-operator rocm/gpu-operator-charts "
                       "-n kube-amd-gpu --create-namespace")
            W.apply_yaml(state, "apiVersion: amd.com/v1alpha1\nkind: DeviceConfig\n"
                                "metadata: {name: deviceconfig, namespace: kube-amd-gpu}\n"
                                "spec: {driver: {enable: false}}\n", "kube-amd-gpu")
        W.apply_yaml(state, _workload(name, G.VENDORS[vendor]), "ml")
    return setup


def _k8s(slug: str, title: str, ticket: str, vendor: str, workload: str) -> None:
    resource = G.VENDORS[vendor]

    def drained(state):
        return _ok(audit_has(state, ("drain",), "Node", "gpu-worker-1"), "gpu-worker-1 has not been drained")

    def moved(state):
        done, why = drained(state)
        if not done:
            return done, why
        return dep_healthy(state, "ml", workload, 1)

    def returned(state):
        done, why = drained(state)
        if not done:
            return done, why
        node = M.get(state, "Node", "", "gpu-worker-1") or {}
        if (node.get("spec") or {}).get("unschedulable"):
            return False, "gpu-worker-1 is still cordoned"
        if any(c.get("type") == "GpuHealthy" and c.get("status") != "True"
               for c in (node.get("status") or {}).get("conditions") or []):
            return False, "gpu-worker-1 still reports GpuHealthy=False"
        have = ((node.get("status") or {}).get("allocatable") or {}).get(resource)
        return _ok(have == "8", f"gpu-worker-1 offers {have or 0} of 8 {resource}")

    def undisturbed(state):
        other = M.get(state, "Node", "", "gpu-worker-2")
        return _ok(other and not other["spec"].get("unschedulable"), "gpu-worker-2 was cordoned or removed")

    K8S.register_cross(slug, title=title, ticket=ticket, setup=_cluster(vendor, workload), tasks=[
        ("drain", f"gpu-worker-1 is drained and {workload} runs again elsewhere",
         "kubectl describe node gpu-worker-1; kubectl drain gpu-worker-1 --ignore-daemonsets --delete-emptydir-data", moved),
        ("return", f"gpu-worker-1 is healthy, offers all 8 {resource} and is uncordoned",
         "After the repair and the reset: kubectl describe node gpu-worker-1, then kubectl uncordon gpu-worker-1", returned),
    ], constraints=[undisturbed, lambda s: dep_healthy(s, "ml", workload, 1)], limitations=_LIM)


# ── 1. NVIDIA GPU off the bus ────────────────────────────────────────────

S = "xt-hw-gpu-xid79-node"
TITLE = "Xid 79: a GPU Fell Off the Bus on a Kubernetes Node"
T = ("Monitoring reports GpuMissing on gpu-node-01 (R03-U08), the server under Kubernetes node gpu-worker-1. Confirm it "
     "(ssh gpu-worker-1 nvidia-smi, dmesg; the floor's server console shows the same), drain the node, get a change "
     "approved, replace the GPU on the datacenter floor, reset it (nvidia-smi --gpu-reset -i <index>, or power cycle "
     "from the BMC) and return the node to service.")
_floor(S, TITLE, T, "gpu-node-01", GPU_NODE, "GPU",
       "Drain first. Replace the GPU from the server's service view, then reset it or power cycle from the BMC.")
_k8s(S, TITLE, T, "nvidia", "trainer")
crosstech.register(Cross(S, TITLE, T, ("k8s", "datacenter"), limitations=_LIM))


# ── 2. AMD GPU overheating behind a failed fan ───────────────────────────

S = "xt-hw-amd-gpu-overheat"
TITLE = "An AMD GPU Is Overheating Under a Failed Fan"
T = ("GpuTemperatureHigh on gpu-node-01 (R03-U08), the server under Kubernetes node gpu-worker-1: the temperature is "
     "climbing and the card will throttle and then drop off the bus (amd-smi metric, ipmitool sensor, dmesg). Drain the "
     "node, get a change approved, replace the failed fan on the datacenter floor, reset the GPU (amd-smi reset "
     "--gpureset -g <index>, or power cycle from the BMC) and return the node to service.")
_floor(S, TITLE, T, "gpu-node-01", GPU_NODE, "fan",
       "Drain first. Find the failed part (ipmitool sensor), replace the fan, then reset the GPU.")
_k8s(S, TITLE, T, "amd", "inference")
crosstech.register(Cross(S, TITLE, T, ("k8s", "datacenter"), limitations=_LIM))


# ── 3. ESXi host with a failing DIMM ─────────────────────────────────────

S = "xt-hw-esxi-dimm"
TITLE = "Uncorrectable Memory Errors on an ESXi Host"
T = ("esxi-01 (R01-U12) logs uncorrectable errors on a DIMM while it runs production VMs. In vCenter vMotion every VM off "
     "esxi-01 without powering any off and enter maintenance mode. On the datacenter floor get a change approved, replace "
     "the DIMM and power cycle the server. Then take esxi-01 out of maintenance mode.")


def _vm_setup(state):
    for vm in state.get("vms", []):
        vm["power"] = "poweredOn"
        vm["tools"] = "ok"
    state["xt_vms"] = [v["name"] for v in state.get("vms", [])]


def _evacuated(state):
    host = vl._host(state, "host-01")
    left = [v["name"] for v in state.get("vms", []) if v.get("host_id") == "host-01"]
    return _ok(host.get("hw_was_maintenance") and not left,
               "esxi-01 has not been emptied and put in maintenance mode")


def _back(state):
    host = vl._host(state, "host-01")
    return _ok(host.get("hw_was_maintenance") and not host.get("maintenance") and not host.get("hardware_faults")
               and host.get("status") == "connected", "esxi-01 is not healthy and back in service")


def _vms_running(state):
    on = {v["name"] for v in state.get("vms", []) if v.get("power") == "poweredOn"}
    off = [n for n in state.get("xt_vms") or [] if n not in on]
    return _ok(not off, f"{', '.join(off)} was powered off; vMotion it instead")


vl.CROSS[S] = {"ticket": T, "setup": _vm_setup, "tasks": [
    ("evacuate", "Every VM left esxi-01 and the host was put in maintenance mode",
     "vMotion each VM to esxi-02, then Enter Maintenance Mode.", _evacuated),
    ("return", "esxi-01 has no hardware alarm and is out of maintenance mode",
     "After the repair: Exit Maintenance Mode.", _back),
], "constraints": [_vms_running]}
_floor(S, TITLE, T, "esxi-01", ESXI, "DIMM",
       "Evacuate the host first. Replace the DIMM from the service view, then power cycle from the BMC.")
crosstech.register(Cross(S, TITLE, T, ("vmware", "datacenter"), limitations=_LIM))
