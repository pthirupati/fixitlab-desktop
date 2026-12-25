"""Graded Docker labs: the registry and the helpers every lab family shares.

A lab plants its fault by running the real commands against a fresh world (so the broken state is one the engine
reached, not a flag), then grades predicates over the runtime model in `docker_rt`: container state, image content,
network membership, volume ownership, registry contents. One-click fixes do not exist in a graded session; the GUI
buttons are routed through the same CLI the terminal uses.
"""

from __future__ import annotations

import copy

from . import docker_cli as cli
from . import docker_rt as rtm
from . import graded_labs

LABS = graded_labs.LabSet("docker", families=("docker_labs_core", "docker_labs_build", "docker_labs_daemon", "docker_labs_img", "docker_labs_sec",
                                              "docker_labs_compose", "docker_labs_ops",
                                              "practice_docker"))

GRADED_REFUSAL = graded_labs.GRADED_REFUSAL
ENV_REFUSAL = ("An existing container's environment cannot be edited in place (docker update does not change env). "
               "Recreate it: docker run -e ... or edit the compose file and run docker compose up -d.")
LEGACY_REFUSAL = ("This lab is graded on the real state of the host. Fix it with the docker CLI in the Terminal tab "
                  "(or the Files tab for the Dockerfile and compose file); the one-click fault shortcuts are disabled.")

DEFAULT_HOST_PORTS = {
    "22": {"process": "sshd", "pid": 812, "banner": "SSH-2.0-OpenSSH_9.2"},
    "9100": {"process": "node_exporter", "pid": 931, "banner": "# HELP node_cpu_seconds_total Seconds the CPUs spent in each mode."},
}


def base_world(slug: str) -> dict:
    net = rtm.new_network({"rt": {"seed": slug}}, "bridge", subnet="172.17.0.0/16")
    net["id"] = rtm._h("net-bridge", slug)[:24]
    others = [dict(id=rtm._h("net", n, slug)[:24], name=n, driver="host" if n == "host" else "null", scope="local",
                   subnet="", gateway="", internal=False, containers=[], created=rtm.iso(0)) for n in ("host", "none")]
    return {
        "server_version": "24.0.7", "api_version": "1.43", "os": "linux", "arch": "x86_64", "kernel": "6.1.0-21-amd64",
        "session": {"logged_in": False, "user": ""}, "containers": [], "images": [], "networks": [net] + others,
        "volumes": [], "compose_services": [],
        "disk_usage": {"totalMb": 0, "imagesMb": 0, "containersMb": 0, "volumesMb": 0, "buildCacheMb": 0},
        "events": [], "validation": {},
        "rt": {"clock": 0, "seq": 0, "seed": slug, "files": {}, "host_ports": copy.deepcopy(DEFAULT_HOST_PORTS),
               "hostdirs": {}, "app_models": {}, "evidence": [], "history": [], "project": "app",
               "registry": {"host": cli.REG_HOST_DEFAULT, "user": "deploy", "password": "lab-push-token-7f3a",
                            "repos": {}, "logged_in": False, "auth_required": True}},
    }


# ── authoring helpers (used by lab setup functions) ─────────────────────────

def add_file(state: dict, path: str, content: str, mode: str = "0644") -> None:
    rtm.rt(state).setdefault("files", {})[path] = {"content": content.strip("\n") + "\n", "mode": mode}


def app_model(state: dict, basename: str, **spec) -> None:
    rtm.rt(state).setdefault("app_models", {})[basename] = spec


def sh(state: dict, line: str) -> dict:
    return cli.run_line(state, line)


def build_image(state: dict, tag: str, **build_kw) -> dict:
    res = rtm.build(state, rtm.context_files(state)["Dockerfile"]["content"], [tag], **build_kw)
    if not res["ok"]:
        raise RuntimeError(f"lab setup build failed: {res['error']}")
    rtm.add_image(state, res["image"], [tag])
    return res["image"]


def app_image(state: dict, tag: str, source: str, port: int, base: str = "python:3.12-slim", user: str = "", **spec) -> dict:
    """Build `tag` from a throw-away context (Dockerfile + one source file carrying the modelled application) so a lab
    or a compose service can use it, then restore the project folder exactly as it was."""
    files = rtm.context_files(state)
    saved = {k: files.get(k) for k in ("Dockerfile", source)}
    interp = "node" if base.startswith("node") else "python"
    df = f"FROM {base}\nWORKDIR /srv\nCOPY {source} ./\nEXPOSE {port}\n" + (f"USER {user}\n" if user else "") + f"CMD [\"{interp}\", \"{source}\"]\n"
    files["Dockerfile"] = {"content": df, "mode": "0644"}
    files[source] = {"content": f"# {tag} (modelled application)\n", "mode": "0644"}
    rtm.rt(state).setdefault("app_models", {})[source] = dict({"name": tag.split("/")[-1].split(":")[0], "listen": [port], "health_path": "/health", "mem_mb": 40}, **spec)
    img = build_image(state, tag)
    for k, v in saved.items():
        if v is None:
            files.pop(k, None)
        else:
            files[k] = v
    return img


def finish_setup(state: dict) -> None:
    """The learner starts at t=0 with a clean history; the planted fault stays in the engine state."""
    r = rtm.rt(state)
    r["history"], r["evidence"], r["builds"] = [], [], []
    r["clock"] = 0
    for c in state.get("containers", []):
        c["rtst"]["started_at"] = 0 if c["state"] in ("running", "restarting") else c["rtst"].get("started_at", 0)
        if c["rtst"].get("finished_at") is not None:
            c["rtst"]["finished_at"] = 0
        c["created"] = rtm.iso(0)
        rtm._finish_view(state, c)
    # the environment existed before the learner arrived: show that in the clock
    r["clock"] = 600
    for c in state.get("containers", []):
        if c["state"] == "running":
            c["rtst"]["started_at"] = 0
            c["rtst"]["ready_at"] = 0
        rtm.refresh_health(state, c)
        rtm._finish_view(state, c)
    state["disk_usage"]["imagesMb"] = sum(i["sizeMb"] for i in state["images"])
    state["disk_usage"]["totalMb"] = state["disk_usage"]["imagesMb"]


# ── predicate helpers ───────────────────────────────────────────────────────

def ctr(state: dict, name: str) -> dict | None:
    c = rtm.find_container(state, name)
    return c if c and c["shortName"] == name else None


def is_up(c: dict | None) -> bool:
    return bool(c) and c["state"] == "running"


def saw(state: dict, *kinds: str, target: str | None = None) -> bool:
    return any(e["kind"] in kinds and (target is None or target in e["target"].split(",") or target == e["target"])
               for e in rtm.rt(state).get("evidence", []))


def image_boots(state: dict, ref: str, **cfg_over) -> tuple[bool, str]:
    """Would a container made from this image get its process started? (create-stage errors and early exits fail.)"""
    img = rtm.find_image(state, ref)
    if img is None:
        return False, f"image {ref} does not exist"
    probe = rtm.new_container(state, "probe", img, ref, dict(cfg_over))
    out = rtm.run_program(state, probe, rtm.argv_for(state, probe))
    if out.get("error"):
        return False, out["error"]
    if out["kind"] != "running":
        return False, f"the process exits with code {out['code']}: {' '.join(out.get('log', [])[-1:])}"
    return True, ""


def total_memory_limits(state: dict, exclude: str = "") -> float:
    return sum(c["cfg"].get("memory_mb") or 0 for c in state.get("containers", []) if c["shortName"] != exclude)


def lab_task_results(state: dict, slug: str) -> list[dict] | None:
    return LABS.task_results(state, slug)
