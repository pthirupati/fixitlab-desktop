"""The healthy baseline of a GPU node and the helpers lab setups use to plant a fault in it.

`base_world(slug)` returns a node whose services are started through the same handlers a learner's `systemctl start` uses, so
a planted fault is a state the model reached, not a flag. Importing this module registers every command (smi, ops, stack, net).
"""

from __future__ import annotations

from . import gpu_model as M
from . import gpu_net as net  # noqa: F401  (registers commands)
from . import gpu_ops as ops
from . import gpu_shell as sh
from . import gpu_smi  # noqa: F401
from . import gpu_stack as stack
from . import gpu_ext  # noqa: F401  (registers commands)
from . import gpu_nvidia  # noqa: F401  (registers commands)
from .ai_platform import cli as aiplat_cli  # noqa: F401  (registers aiplat and its gateway)
from .gpu_fleet.amd import cli as amd_cli
from .gpu_fleet.amd import host as amd_host  # noqa: F401  (registers the AMD host commands)
from . import gpu_depth_nvidia  # noqa: F401,E402  (wraps apt, dpkg and reboot, so after the modules above)
from . import gpu_depth_amd  # noqa: F401,E402
from . import gpu_hostos  # noqa: F401,E402  (outermost: ordinary package, unit and log commands)

amd_cli.guard_nvidia_tools()

UNITS = {
    "nvidia-persistenced": ("NVIDIA Persistence Daemon", "[Unit]\nDescription=NVIDIA Persistence Daemon\nAfter=network-online.target\n\n[Service]\nType=forking\nExecStart=/usr/bin/nvidia-persistenced --verbose\n\n[Install]\nWantedBy=multi-user.target"),
    "nvidia-fabricmanager": ("NVIDIA fabric manager service", "[Unit]\nDescription=NVIDIA fabric manager service\nAfter=network-online.target\n\n[Service]\nType=forking\nExecStart=/usr/bin/nv-fabricmanager -c /usr/share/nvidia/nvswitch/fabricmanager.cfg\n\n[Install]\nWantedBy=multi-user.target"),
    "nvidia-dcgm": ("NVIDIA DCGM service", "[Unit]\nDescription=NVIDIA DCGM service\n\n[Service]\nExecStart=/usr/bin/nv-hostengine -n --service-account nvidia-dcgm\n\n[Install]\nWantedBy=multi-user.target"),
    "dcgm-exporter": ("DCGM exporter", "[Unit]\nDescription=DCGM exporter\nAfter=nvidia-dcgm.service\n\n[Service]\nExecStart=/usr/bin/dcgm-exporter -f /etc/dcgm-exporter/default-counters.csv -a :9400\nRestart=always\n\n[Install]\nWantedBy=multi-user.target"),
    "docker": ("Docker Application Container Engine", "[Unit]\nDescription=Docker Application Container Engine\n\n[Service]\nExecStart=/usr/bin/dockerd -H fd:// --containerd=/run/containerd/containerd.sock\n\n[Install]\nWantedBy=multi-user.target"),
    "containerd": ("containerd container runtime", "[Unit]\nDescription=containerd container runtime\n\n[Service]\nExecStart=/usr/bin/containerd\n\n[Install]\nWantedBy=multi-user.target"),
    "kubelet": ("kubelet: The Kubernetes Node Agent", "[Unit]\nDescription=kubelet: The Kubernetes Node Agent\n\n[Service]\nExecStart=/usr/bin/kubelet\n\n[Install]\nWantedBy=multi-user.target"),
    "prometheus": ("Prometheus", "[Unit]\nDescription=Prometheus\n\n[Service]\nExecStart=/usr/local/bin/prometheus --config.file=/etc/prometheus/prometheus.yml --web.enable-lifecycle\n\n[Install]\nWantedBy=multi-user.target"),
}
DEFAULT_COUNTERS = """# Format
# If line starts with a '#' it is considered a comment
# DCGM FIELD, Prometheus metric type, help message
DCGM_FI_DEV_SM_CLOCK, gauge, SM clock frequency (in MHz).
DCGM_FI_DEV_GPU_TEMP, gauge, GPU temperature (in C).
DCGM_FI_DEV_POWER_USAGE, gauge, Power draw (in W).
DCGM_FI_DEV_GPU_UTIL, gauge, GPU utilization (in %).
DCGM_FI_DEV_FB_USED, gauge, Framebuffer memory used (in MiB).
DCGM_FI_DEV_XID_ERRORS, gauge, Value of the last XID error encountered."""
PROM_CFG = """global:
  scrape_interval: 15s
scrape_configs:
  - job_name: dcgm
    metrics_path: /metrics
    static_configs:
      - targets: ['gpu-node-07:9400']
  - job_name: node
    static_configs:
      - targets: ['gpu-node-07:9100']
"""
NODE_EXPORTER = "# HELP node_load1 1m load average.\n# TYPE node_load1 gauge\nnode_load1 0.31"
DAEMON_JSON = """{
    "runtimes": {"nvidia": {"args": [], "path": "nvidia-container-runtime"}},
    "log-driver": "json-file",
    "log-opts": {"max-size": "100m", "max-file": "3"},
    "data-root": "/data/docker",
    "live-restore": false
}"""


def base_world(slug: str, *, sku: str = "a100-80", gpus: int = 8, hostname: str = "gpu-node-07", driver: str = "535.129.03",
               nvswitch: bool = True) -> dict:
    S = M.new_node(slug, sku=sku, gpus=gpus, hostname=hostname, driver=driver)
    S["nvswitch"] = nvswitch
    S["slug"] = slug
    for name, (desc, unit) in UNITS.items():
        M.svc_add(S, name, active=False, enabled=True, unit=unit, desc=desc)
    S["services"]["nvidia-fabricmanager"]["enabled"] = nvswitch
    M.put_file(S, "/etc/dcgm-exporter/default-counters.csv", DEFAULT_COUNTERS)
    M.put_file(S, "/etc/prometheus/prometheus.yml", PROM_CFG)
    M.put_file(S, "/etc/docker/daemon.json", DAEMON_JSON)
    M.put_file(S, "/etc/containerd/config.toml", stack.CONTAINERD_BASE.replace('default_runtime_name = "runc"', 'default_runtime_name = "nvidia"') + stack.NVIDIA_RT_BLOCK)
    net.HTTP["node-exporter"] = lambda S, m, p, b: (200, NODE_EXPORTER) if p.split("?")[0] == "/metrics" else (404, "")
    net.listen(S, 9100, "node-exporter")
    S["docker"]["images"] = dict(stack.IMAGES)
    S["docker"]["data_root"] = "/data/docker"
    stack.build_k8s(S)
    S["remote_hosts"] = {"prom-01": 1}
    S["serving"]["load_util"] = 0
    S["programs"] = {}
    stack.docker_start(S, "")
    S["services"]["docker"]["active"] = "active"
    stack.containerd_start(S, "")
    S["services"]["containerd"]["active"] = "active"
    S["services"]["kubelet"]["active"] = "active"
    S["services"]["prometheus"]["active"] = "active"
    net.prom_load(S)
    for n in ("nvidia-dcgm", "nvidia-persistenced", "dcgm-exporter") + (("nvidia-fabricmanager",) if nvswitch else ()):
        ops.start_service(S, n)
    S["journal"] = {}
    S["env"] = {}
    gpu_hostos.seed_logs(S)
    return S


def boot_node_services(S: dict) -> None:
    for n in ("nvidia-dcgm", "nvidia-persistenced", "dcgm-exporter", "nvidia-fabricmanager"):
        if n in S["services"] and S["services"][n]["enabled"] and S["services"][n]["active"] != "active":
            ops.start_service(S, n)


def stop_all_gpu_daemons(S: dict) -> None:
    for n in ("dcgm-exporter", "nvidia-dcgm", "nvidia-persistenced", "nvidia-fabricmanager"):
        if S["services"][n]["active"] == "active":
            ops.stop_service(S, n)


def add_job(S: dict, user: str, name: str, cmdline: str, gpus, mem: int, util: int, **kw) -> dict:
    return M.add_proc(S, user, name, cmdline, gpus, mem, util, **kw)


def set_unit(S: dict, name: str, text: str, loaded: bool = True) -> None:
    M.put_file(S, ops.unit_path(S, name), text)
    if loaded:
        S["unit_loaded"][name] = S["fs"][ops.unit_path(S, name)]["c"]


def add_service(S: dict, name: str, desc: str, unit: str, active: bool = False, enabled: bool = True) -> None:
    M.svc_add(S, name, active=False, enabled=enabled, unit=unit, desc=desc)
    if active:
        S["services"][name]["active"] = "active"
        h = ops.SVC.get(name)
        if h and h.get("start"):
            h["start"](S, S["unit_loaded"][name])


def run(S: dict, line: str) -> dict:
    """Run a command during lab setup without recording it as the learner's history/evidence."""
    r = sh.run_line(S, line, record=False)
    return r


def clean_trace(S: dict) -> None:
    """The learner starts with an empty history and no evidence; the planted fault stays in the state."""
    S["history"], S["evidence"], S["killed"], S["evicted"] = [], [], [], []
    S["journal_marker"] = len(S["kernlog"])
