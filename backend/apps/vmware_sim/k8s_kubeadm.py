"""kubeadm upgrades on the learner's own clusters, run over `ssh <node>`: the pkgs.k8s.io repository, apt, kubeadm and kubelet.

The order and the commands follow the kubeadm upgrade and "change the package repository" pages on kubernetes.io: one
minor version at a time, control plane first, drain a node before its kubelet moves to a new minor. Only the two
`[upgrade/...]` success lines are copied from those pages; the rest of the output is this lab's own, shorter text.
`kubeadm init`, `join` and `reset`, and etcd backup, are not part of it.
"""
from __future__ import annotations

import fnmatch
import re
import shlex
from typing import Any

from . import k8s_model as M

# The patch release each minor repository offers: the releases the workspace can create.
RELEASES = {"1.36": "1.36.8", "1.37": "1.37.4", "1.38": "1.38.0"}
PACKAGES = ("kubeadm", "kubelet", "kubectl")
SOURCE_FILE = "/etc/apt/sources.list.d/kubernetes.list"
PROGRAMS = ("kubeadm", "apt", "apt-get", "apt-cache", "apt-mark", "sed", "cat", "systemctl", "kubelet")


def _minor(version: str) -> str:
    return ".".join(version.lstrip("v").split(".")[:2])


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def packages(node: dict) -> dict:
    host = node.setdefault("_host", {})
    if "apt" not in host:
        version = node["status"]["nodeInfo"]["kubeletVersion"].lstrip("v")
        host["apt"] = {"repo": _minor(version), "index": _minor(version), "held": list(PACKAGES),
                       "installed": {name: version for name in PACKAGES}}
    return host["apt"]


def source_line(minor: str) -> str:
    return f"deb [signed-by=/etc/apt/keyrings/kubernetes-apt-keyring.gpg] https://pkgs.k8s.io/core:/stable:/v{minor}/deb/ /"


def is_control_plane(node: dict) -> bool:
    return "node-role.kubernetes.io/control-plane" in M.labels_of(node)


# --------------------------------------------------------------------------- apt

def _apt(apt: dict, prog: str, args: list[str]) -> tuple[str, int]:
    words = [a for a in args if not a.startswith("-")]
    verb, names = (words[0], words[1:]) if words else ("", [])
    if prog == "apt-mark":
        if verb == "showhold":
            return "\n".join(sorted(apt["held"])), 0
        if verb in ("hold", "unhold") and names and all(n in PACKAGES for n in names):
            for n in names:
                if verb == "hold" and n not in apt["held"]:
                    apt["held"].append(n)
                if verb == "unhold" and n in apt["held"]:
                    apt["held"].remove(n)
            return "\n".join(f"{n} set on hold." if verb == "hold" else f"Canceled hold on {n}." for n in names), 0
        return "apt-mark: use hold, unhold or showhold with kubeadm, kubelet or kubectl", 100
    if prog == "apt-cache":
        if verb == "madison" and names and names[0] in PACKAGES:
            minor = apt["index"]
            return (f"   {names[0]} | {RELEASES[minor]}-1.1 | https://pkgs.k8s.io/core:/stable:/v{minor}/deb  Packages"), 0
        return "apt-cache: only `apt-cache madison kubeadm|kubelet|kubectl` is available here", 100
    if verb == "update":
        apt["index"] = apt["repo"]
        return (f"Get:1 https://pkgs.k8s.io/core:/stable:/v{apt['repo']}/deb  InRelease\nReading package lists... Done"), 0
    if verb != "install" or not names:
        return f"{prog}: only `update` and `install` of kubeadm, kubelet and kubectl are available here", 100
    wanted: list[tuple[str, str]] = []
    offered = RELEASES[apt["index"]]
    for item in names:
        name, _, pattern = item.partition("=")
        if name not in PACKAGES:
            return f"E: Unable to locate package {name}", 100
        if pattern and not fnmatch.fnmatchcase(f"{offered}-1.1", pattern):
            return f"E: Version '{pattern}' for '{name}' was not found", 100
        wanted.append((name, offered))
    changed = [(n, v) for n, v in wanted if apt["installed"][n] != v]
    if any(n in apt["held"] for n, _ in changed) and "--allow-change-held-packages" not in args:
        return "E: Held packages were changed and -y was used without --allow-change-held-packages.", 100
    if changed and not {"-y", "--yes"} & set(args):
        return "Do you want to continue? [Y/n] Abort. (this lab terminal cannot answer prompts: add -y)", 1
    if not changed:
        return "\n".join(f"{n} is already the newest version ({v}-1.1)." for n, v in wanted), 0
    for name, version in changed:
        apt["installed"][name] = version
    return "\n".join(f"Setting up {n} ({v}-1.1) ..." for n, v in changed), 0


# --------------------------------------------------------------------------- kubeadm

def _upgrade_control_plane(state: dict, version: str) -> None:
    from . import k8s_world
    state["cluster_version"] = version
    image = f"registry.k8s.io/kube-proxy:{version}"
    k8s_world.add_image(state, image, k8s_world.base_registry()["registry.k8s.io"]["repos"]["kube-proxy"]["def"])
    proxy = M.get(state, "DaemonSet", "kube-system", "kube-proxy")
    if proxy:
        proxy["spec"]["template"]["spec"]["containers"][0]["image"] = image


def _kubeadm(ctx: Any, node: dict, apt: dict, args: list[str]) -> tuple[str, int]:
    state = ctx.state
    own = "v" + apt["installed"]["kubeadm"]
    current = state.get("cluster_version") or M.SERVER_VERSION
    if args[:1] == ["version"]:
        short = "-o" in args and "short" in args
        return (own if short else f'kubeadm version: &version.Info{{GitVersion:"{own}"}}'), 0
    if args[:1] != ["upgrade"] or len(args) < 2:
        return "kubeadm: this lab supports `kubeadm version` and `kubeadm upgrade plan|apply|node`", 1
    action, rest = args[1], args[2:]
    if action == "node":
        return "[upgrade] The configuration for this node was successfully updated!\n[upgrade] Now you should go ahead and upgrade the kubelet package using your package manager.", 0
    if action not in ("plan", "apply"):
        return f"kubeadm upgrade: unknown command {action}", 1
    if not is_control_plane(node):
        return f"error: `kubeadm upgrade {action}` runs on a control plane node; on a worker use `kubeadm upgrade node`", 1
    if action == "plan":
        lines = [f"[upgrade/versions] Cluster version: {current}", f"[upgrade/versions] kubeadm version: {own}"]
        if _key(own) <= _key(current):
            return "\n".join(lines + ["No newer version can be applied with this kubeadm. Upgrade the kubeadm package first."]), 0
        return "\n".join(lines + ["", "You can now apply the upgrade by executing the following command:", "",
                                  f"\tkubeadm upgrade apply {own}", "",
                                  "Components that must be upgraded manually after you have upgraded the control plane: kubelet on every node."]), 0
    target = next((a for a in rest if a.startswith("v")), "")
    if not target:
        return "error: missing one or more required arguments. Required arguments: [version]", 1
    if target.lstrip("v") not in RELEASES.values():
        return f"error: {target} is not a release this lab offers ({', '.join('v' + v for v in RELEASES.values())})", 1
    if _key(target) > _key(own):
        return f'error: the --version argument is invalid: version "{target}" is higher than the kubeadm version "{own}". Upgrade kubeadm first.', 1
    if _key(target)[1] > _key(current)[1] + 1:
        return f'error: cannot upgrade from {current} to {target}: skipping MINOR versions is unsupported', 1
    if _key(target) < _key(current):
        return f"error: {target} is older than the cluster version {current}", 1
    if not {"-y", "--yes"} & set(rest):
        return "[upgrade/confirm] Are you sure you want to proceed? [y/N] (this lab terminal cannot answer prompts: add -y)", 1
    _upgrade_control_plane(state, target)
    ctx.note("kubeadm-upgrade", "Node", "", M.name_of(node))
    return (f'[upgrade/successful] SUCCESS! Your cluster was upgraded to "{target}". Enjoy!\n\n'
            "[upgrade/kubelet] Now that your control plane is upgraded, please proceed with upgrading your kubelets if you haven't already done so."), 0


# --------------------------------------------------------------------------- ssh

def _one(ctx: Any, node: dict, cmd: list[str]) -> tuple[str, int] | None:
    """One command on the node, or None when the ordinary node shell should handle it."""
    if cmd and cmd[0] == "sudo":
        cmd = cmd[1:]
    if not cmd or cmd[0] not in PROGRAMS:
        return None
    prog, args = cmd[0], cmd[1:]
    apt = packages(node)
    if prog == "systemctl":
        if args[:1] == ["daemon-reload"]:
            return "", 0
        blocked = ((node.get("_host") or {}).get("blockers") or {}).get("kubelet")
        if args[:1] == ["restart"] and [a.replace(".service", "") for a in args[1:]] == ["kubelet"] and not blocked:
            node["status"]["nodeInfo"]["kubeletVersion"] = "v" + apt["installed"]["kubelet"]
            node["_host"].setdefault("units", {}).setdefault("kubelet", {}).update(active=True, state="active (running)")
        return None
    if prog == "cat":
        return (source_line(apt["repo"]), 0) if args == [SOURCE_FILE] else None
    if prog == "sed":
        swap = re.fullmatch(r"s(.)v?(1\.\d+)\1v?(1\.\d+)\1g?", next((a for a in args if a.startswith("s")), ""))
        if "-i" not in args or SOURCE_FILE not in args or not swap:
            return f"sed: in this lab use `sed -i 's/v1.36/v1.37/' {SOURCE_FILE}`", 1
        if swap.group(2) == apt["repo"]:
            if swap.group(3) not in RELEASES:
                return f"sed: this lab has no package repository for v{swap.group(3)}", 1
            apt["repo"] = swap.group(3)
        return "", 0
    if prog == "kubelet":
        return (f"Kubernetes v{apt['installed']['kubelet']}", 0) if args == ["--version"] else ("kubelet: only --version is available here", 1)
    if prog == "kubeadm":
        return _kubeadm(ctx, node, apt, args)
    return _apt(apt, prog, args)


def node_command(ctx: Any, node: dict, cmd: list[str]) -> tuple[str, int] | None:
    """`ssh NODE ...` for upgrade commands; also a quoted `'a && b'` chain. None when this module has nothing to do."""
    if not ctx.state.get("workspace"):
        return None
    if len(cmd) != 1 or " " not in cmd[0]:
        return _one(ctx, node, cmd)
    lex = shlex.shlex(cmd[0], posix=True, punctuation_chars=";&|")
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        return "bash: syntax error: unterminated quoted string", 2
    parts: list[list[str]] = [[]]
    for token in tokens:
        if token in ("&&", ";"):
            parts.append([])
        else:
            parts[-1].append(token)
    outputs = []
    for part in filter(None, parts):
        result = _one(ctx, node, part)
        if result is None:
            if part[-1:] == ["daemon-reload"] or part[-2:] == ["restart", "kubelet"]:
                result = ("", 0)
            else:
                result = (f"bash: {part[0]}: not available in a chained command in this lab; run it on its own", 127)
        text, rc = result
        if text:
            outputs.append(text)
        if rc:
            return "\n".join(outputs), rc
    return "\n".join(outputs), 0
