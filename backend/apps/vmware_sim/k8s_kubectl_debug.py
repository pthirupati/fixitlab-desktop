"""`kubectl debug` (ephemeral containers, pod copies, node debugging) and `kubectl cp`.

An ephemeral container shares the pod's network namespace, and with --target the target's processes, so /proc/1/root shows
the target's files. There is no interactive shell: a command follows `--`, or is run later with `kubectl exec -c`.
`kubectl cp` needs `tar` in the container, so it fails against distroless images as it does on a real cluster.
"""
from __future__ import annotations

import copy
import shlex

from . import k8s_api as A
from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_net as N
from .k8s_model import K8sError

_NO_TAR = ('OCI runtime exec failed: exec failed: unable to start container process: exec: "tar": executable file not found in '
           "$PATH: unknown\ncommand terminated with exit code 126")


def _defn(state: dict, image: str) -> dict:
    return M.lookup_image(state, image)[2] or {}


def container_files(state: dict, pod: dict, c: dict) -> dict[str, str]:
    """path -> content of every file the container has: from its image, its ConfigMap and Secret mounts, and kubectl cp."""
    return {**_defn(state, c["image"]).get("fs", {}), **C.mounted_files(state, pod, c),
            **(pod["metadata"].get("_files") or {}).get(c["name"], {})}


def ephemeral(pod: dict, name: str) -> dict | None:
    return next((c for c in pod["spec"].get("ephemeralContainers") or [] if c["name"] == name), None)


def _target(pod: dict, debug: dict) -> dict | None:
    name = debug.get("targetContainerName")
    return next((c for c in pod["spec"]["containers"] if c["name"] == name), None)


def _resolve(state: dict, pod: dict, c: dict, path: str) -> tuple[dict[str, str], str]:
    """The filesystem `path` is in, as seen from container `c`, and the path inside it."""
    if "targetContainerName" in c or ephemeral(pod, c["name"]) is not None:
        if path == "/proc/1/root" or path.startswith("/proc/1/root/"):
            target = _target(pod, c)
            if target is None:
                raise K8sError("ls: /proc/1/root: the debug container does not share the target's processes (use --target)\n"
                               "command terminated with exit code 1")
            return container_files(state, pod, target), path[len("/proc/1/root"):] or "/"
    return container_files(state, pod, c), path


def debug_exec(ctx, pod: dict, debug: dict, argv: list[str]) -> tuple[str, int]:
    """One command inside a debug container."""
    state = ctx.state
    defn = _defn(state, debug["image"])
    prog = argv[0]
    missing = (f'OCI runtime exec failed: exec failed: unable to start container process: exec: "{prog}": executable file not found '
               "in $PATH: unknown\ncommand terminated with exit code 126")
    if defn.get("distroless"):
        return missing, 126
    if prog in ("sh", "bash", "ash"):
        if "-c" not in argv or argv.index("-c") + 1 >= len(argv):
            return ("an interactive shell is not available in this lab terminal: run one command per `kubectl exec POD -c "
                    "CONTAINER -- COMMAND`"), 1
        out, rc = [], 0
        for part in argv[argv.index("-c") + 1].split(";"):
            if part.strip():
                text, rc = debug_exec(ctx, pod, debug, shlex.split(part))
                out.append(text)
        return "\n".join(out), rc
    args = [a for a in argv[1:] if not a.startswith("-")]
    target = _target(pod, debug)
    if prog == "ps":
        rows = ["PID   USER     COMMAND"]
        if target is not None:
            command = target.get("command") or _defn(state, target["image"]).get("entrypoint") or [target["name"]]
            rows.append(f"    1 65532    {' '.join(command + (target.get('args') or []))}")
        rows.append(f"   {'14' if target else ' 1'} root     sh")
        ctx.note("debug-ps", "Pod", M.ns_of(pod), M.name_of(pod))
        return "\n".join(rows), 0
    if prog in ("netstat", "ss"):
        rows = ["Proto Local Address           State"]
        for c in pod["spec"]["containers"]:
            port = _defn(state, c["image"]).get("listen")
            if port:
                rows.append(f"tcp   :::{port:<20}LISTEN")
        ctx.note("debug-netstat", "Pod", M.ns_of(pod), M.name_of(pod))
        return "\n".join(rows), 0
    if prog in ("cat", "ls"):
        out = []
        for path in args or ["/"]:
            files, inner = _resolve(state, pod, debug, path)
            if prog == "cat":
                if inner not in files:
                    return f"cat: can't open '{path}': No such file or directory\ncommand terminated with exit code 1", 1
                out.append(files[inner].rstrip("\n"))
            else:
                base = inner.rstrip("/")
                names = sorted({p[len(base) + 1:].split("/")[0] for p in files if p.startswith(base + "/")})
                if not names:
                    return f"ls: {path}: No such file or directory\ncommand terminated with exit code 1", 1
                out.append("\n".join(names))
        ctx.note("debug-files", "Pod", M.ns_of(pod), M.name_of(pod))
        return "\n".join(out), 0
    if prog in ("curl", "wget", "nslookup", "env", "printenv"):
        from . import k8s_kubectl as K
        ip = pod["metadata"].get("_ip", "")
        shared = copy.copy(pod)  # same network identity, the debug container's own image and environment
        shared["spec"] = {**pod["spec"], "containers": [debug]}
        local = [a.replace("://localhost", f"://{ip}").replace("://127.0.0.1", f"://{ip}") for a in argv]
        local = [a.replace("localhost:", f"{ip}:", 1) if a.startswith("localhost:") else a for a in local]
        return K.exec_in_pod(ctx, shared, debug["name"], local)
    return missing, 126


# --------------------------------------------------------------------------- kubectl debug

def cmd_debug(ctx, a) -> None:
    from . import k8s_kubectl as K
    state = ctx.state
    ns = K._ns(ctx, a)  # noqa: SLF001
    if not a.pos:
        raise K8sError("error: NAME is required: kubectl debug (POD | TYPE/NAME) [--image=IMAGE] [-- COMMAND]")
    spec, image = a.pos[0], a.get("--image")
    command = a.after or a.pos[1:]
    if spec.startswith("node/"):
        return _debug_node(ctx, spec[5:], image, command)
    name = spec[4:] if spec.startswith(("pod/", "pods/")) else spec
    if "/" in name:
        raise K8sError(f"error: kubectl debug supports pods and nodes, not {spec}")
    pod = M.get(state, "Pod", ns, name)
    if pod is None:
        raise K8sError(f'Error from server (NotFound): pods "{name}" not found')
    K._forbid(ctx, a, "patch", "pods/ephemeralcontainers", ns)  # noqa: SLF001
    copy_to, target = a.get("--copy-to"), a.get("--target")
    cname = a.get("-c", "--container") or f"debugger-{M.det_suffix(name + str(M.next_seq(state)))}"
    set_images = dict(x.split("=", 1) for x in a.all("--set-image") if "=" in x)
    if not image and not (copy_to and set_images):
        raise K8sError("error: you must specify --image (or --set-image with --copy-to)")
    if image and _defn(state, image) == {}:
        raise K8sError(f'error: the debug image "{image}" cannot be pulled')
    if target and target not in {c["name"] for c in pod["spec"]["containers"]}:
        raise K8sError(f'error: unable to find a container named "{target}" in pod {name}')
    if copy_to:
        new = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": copy_to, "namespace": ns},
               "spec": {k: copy.deepcopy(v) for k, v in pod["spec"].items() if k not in ("nodeName", "ephemeralContainers")}}
        for c in new["spec"]["containers"]:
            c["image"] = set_images.get(c["name"], set_images.get("*", c["image"]))
        debug = None
        if image:
            debug = {"name": cname, "image": image, "command": ["sleep", "infinity"]}
            new["spec"]["containers"].append(dict(debug))
            new["spec"]["shareProcessNamespace"] = True
        A.create(state, new, ns)
        C.reconcile(state)
        ctx.note("debug-copy", "Pod", ns, name)
        live = M.get(state, "Pod", ns, copy_to)
        ctx.out.say(f"pod/{copy_to} created")
        if debug and command:
            debug["targetContainerName"] = new["spec"]["containers"][0]["name"]
            text, rc = debug_exec(ctx, live, debug, command)
            ctx.out.say(text)
            ctx.out.rc = rc
        return
    if ephemeral(pod, cname) or cname in {c["name"] for c in pod["spec"]["containers"]}:
        raise K8sError(f'error: ephemeral container "{cname}" already exists in pod {name}')
    debug = {"name": cname, "image": image, "stdin": a.has("-i", "-it", "-ti"), "tty": a.has("-t", "-it", "-ti")}
    if target:
        debug["targetContainerName"] = target
    pod["spec"].setdefault("ephemeralContainers", []).append(debug)
    A.record_event(state, pod, "Normal", "Started", f"Started container {cname}", source="kubelet")
    ctx.note("debug", "Pod", ns, name)
    if target:
        ctx.out.say(f'Targeting container "{target}". If you don\'t see processes from this container it may be because the '
                    "container runtime doesn't support this feature.")
    if not a.get("-c", "--container"):
        ctx.out.say(f"Defaulting debug container name to {cname}.")
    if command:
        text, rc = debug_exec(ctx, pod, debug, command)
        ctx.out.say(text)
        ctx.out.rc = rc
    else:
        ctx.out.say(f"The debug container is running. This terminal has no interactive shell: run commands with "
                    f"`kubectl exec {name} -c {cname} -- <command>`.")


def _debug_node(ctx, node: str, image: str | None, command: list[str]) -> None:
    from . import k8s_kubectl as K
    state = ctx.state
    if M.get(state, "Node", "", node) is None:
        raise K8sError(f'Error from server (NotFound): nodes "{node}" not found')
    if not image:
        raise K8sError("error: you must specify --image")
    pod_name = f"node-debugger-{node}-{M.det_suffix(node + str(M.next_seq(state)))}"
    A.create(state, {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": pod_name, "namespace": "default"},
                     "spec": {"nodeName": node, "hostPID": True, "hostNetwork": True, "restartPolicy": "Never",
                              "containers": [{"name": "debugger", "image": image, "stdin": True, "tty": True,
                                              "volumeMounts": [{"name": "host-root", "mountPath": "/host"}]}],
                              "volumes": [{"name": "host-root", "hostPath": {"path": "/"}}]}}, "default")
    C.reconcile(state)
    ctx.out.say(f"Creating debugging pod {pod_name} with container debugger on node {node}.")
    if command[:2] == ["chroot", "/host"]:
        host = command[2:]
    elif command[:1] in (["cat"], ["ls"]) and all(x.startswith(("/host/", "-")) for x in command[1:]):
        host = [command[0]] + [x[5:] if x.startswith("/host/") else x for x in command[1:]]
    else:
        host = []
    if host:
        K.run_ssh(ctx, ["ssh", node, *host])
    else:
        ctx.out.say("The node's filesystem is mounted at /host. This terminal has no interactive shell: pass a command, e.g. "
                    f"kubectl debug node/{node} -it --image={image} -- chroot /host systemctl status kubelet")


# --------------------------------------------------------------------------- kubectl cp

def _remote(spec: str) -> tuple[str, str] | None:
    head, sep, path = spec.partition(":")
    return (head, path) if sep and head else None


def _local(path: str) -> str:
    if path.startswith("/"):
        return path
    while path.startswith("./"):
        path = path[2:]
    return "/home/lab" if path in ("", ".") else f"/home/lab/{path}"


def cmd_cp(ctx, a) -> None:
    from . import k8s_kubectl as K
    state = ctx.state
    if len(a.pos) != 2:
        raise K8sError("error: source and destination are required: kubectl cp <file-spec-src> <file-spec-dest>")
    source, dest = a.pos
    remote_src, remote_dst = _remote(source), _remote(dest)
    if bool(remote_src) == bool(remote_dst):
        raise K8sError("error: one of src or dest must be a local file specification and the other pod:path")
    where, path = remote_src or remote_dst
    ns, _, name = where.rpartition("/")
    ns = ns or K._ns(ctx, a)  # noqa: SLF001
    pod = M.get(state, "Pod", ns, name)
    if pod is None:
        raise K8sError(f'Error from server (NotFound): pods "{name}" not found')
    K._forbid(ctx, a, "create", "pods/exec", ns)  # noqa: SLF001
    cname = a.get("-c", "--container") or pod["spec"]["containers"][0]["name"]
    c = next((x for x in pod["spec"]["containers"] if x["name"] == cname), None) or ephemeral(pod, cname)
    if c is None:
        raise K8sError(f"Error from server (BadRequest): container {cname} is not valid for pod {name}")
    if not C.pod_ready(pod) and (pod.get("status") or {}).get("phase") != "Running":
        raise K8sError(f"error: unable to upgrade connection: container not found (\"{cname}\")")
    if _defn(state, c["image"]).get("distroless"):
        ctx.out.fail(_NO_TAR, 126)
        return
    local = state.setdefault("files", {})
    if remote_src:
        files, inner = _resolve(state, pod, c, path)
        target = _local(dest)
        if inner in files:
            if dest.endswith("/") or dest == ".":
                target = f"{target.rstrip('/')}/{inner.rsplit('/', 1)[-1]}"
            local[target] = files[inner]
        else:
            base = inner.rstrip("/")
            found = {p: t for p, t in files.items() if p.startswith(base + "/")}
            if not found:
                ctx.out.fail(f"tar: {path.lstrip('/')}: Cannot stat: No such file or directory\nerror: {path} no such file or directory", 1)
                return
            for p, t in found.items():
                local[f"{target.rstrip('/')}{p[len(base):]}"] = t
        if path.startswith("/"):
            ctx.out.say("tar: Removing leading `/' from member names")
        ctx.note("cp-from", "Pod", ns, name)
        return
    origin = _local(source)
    if origin not in local:
        raise K8sError(f"error: {source} doesn't exist in local filesystem")
    if path.endswith("/"):
        path += origin.rsplit("/", 1)[-1]
    if "targetContainerName" in c and path.startswith("/proc/1/root/"):
        cname, path = c["targetContainerName"], path[len("/proc/1/root"):]
    pod["metadata"].setdefault("_files", {}).setdefault(cname, {})[path] = local[origin]
    ctx.note("cp-to", "Pod", ns, name)
