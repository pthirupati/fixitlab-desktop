"""`docker build` / `docker push` for the learner's own Kubernetes environment.

The commands run on the Docker lab model (`docker_cli`) over the same project files the editor shows. Pushing to
registry.local:5000 publishes the image to every simulated cluster, with what the kubelet needs taken from the built
image (command, binaries, listening port, the files a web server would serve). Nothing is built or run for real.
"""
from __future__ import annotations

import posixpath
import shlex

from . import docker_cli
from . import k8s_ctl as C
from . import k8s_files
from . import k8s_world

REGISTRY = "registry.local:5000"
VERBS = ("build", "buildx", "builder", "history", "image", "images", "info", "inspect", "login", "logout", "pull", "push", "rmi",
         "tag", "version")
_DOCKER_DIR = docker_cli.PROJECT_DIR
_DOCROOTS = {"nginx": "/usr/share/nginx/html", "httpd": "/usr/local/apache2/htdocs", "httpd-foreground": "/usr/local/apache2/htdocs"}
_INTERPRETERS = ("python", "python3", "node")
_SHELLS = ("sh", "bash", "ash")
MAX_CONTENTS = 30


def new_docker(seed: str) -> dict:
    from .docker_labs import base_world

    state = base_world(seed)
    state["rt"]["registry"] = {"host": REGISTRY, "user": "", "password": "", "repos": {}, "logged_in": False, "auth_required": False}
    return state


def run_docker(ctx, args: list[str]) -> None:
    """One `docker ...` line typed in the cluster terminal. `ctx.state` is bound to the environment's files and daemon."""
    state = ctx.state
    docker = state["_docker"]
    sub, rest = (args[0], args[1:]) if args else ("", [])
    if sub and sub not in VERBS and sub not in ("help", "--help", "-h"):
        ctx.out.fail(f"docker {sub}: not available in this cluster terminal. It builds and publishes images "
                     "(build, tag, push, images, history, rmi); run them with kubectl.")
        return
    files = state.get("files") or {}
    docker["rt"]["files"] = {k8s_files.relative(p): {"content": text, "mode": "0644"}
                             for p, text in files.items() if p.startswith(k8s_files.ROOT + "/")}
    # The Docker model's project folder stands for /home/lab here.
    translated = [_DOCKER_DIR + a[len(k8s_files.ROOT):] if a == k8s_files.ROOT or a.startswith(k8s_files.ROOT + "/") else a
                  for a in rest]
    result = docker_cli.dispatch_top(docker, sub, translated)
    docker["rt"].pop("files", None)
    text = "\n".join(result.lines).replace(_DOCKER_DIR, k8s_files.ROOT)
    if result.code:
        ctx.out.fail(text, result.code)
    else:
        ctx.out.say(text)
    _trim(docker)
    publish(state, docker)


def _trim(docker: dict) -> None:
    images = docker.get("images") or []
    dangling = [i for i in images if i.get("dangling")]
    for old in dangling[10:]:
        images.remove(old)
    docker["events"] = (docker.get("events") or [])[-100:]


def publish(state: dict, docker: dict) -> bool:
    """Make every pushed tag pullable in this cluster. Returns whether anything new arrived."""
    seen = state.setdefault("published", {})
    changed = False
    for name, tags in ((docker.get("rt") or {}).get("registry") or {}).get("repos", {}).items():
        for tag, entry in tags.items():
            ref, digest = f"{REGISTRY}/{name}:{tag}", entry["digest"]
            if seen.get(ref) == digest:
                continue
            contract, content = contract_for(entry["image"], digest)
            k8s_world.add_image(state, ref, private=False)
            k8s_world.tag_override(state, ref, **contract)
            contents = state.setdefault("image_content", {})
            contents[digest] = content
            for stale in list(contents)[:-MAX_CONTENTS]:
                del contents[stale]
            seen[ref] = digest
            changed = True
    if changed:
        C.reconcile(state)
    return changed


def _argv(cfg: dict) -> list[str]:
    entry, cmd = list(cfg.get("entrypoint") or []), list(cfg.get("cmd") or [])
    if entry and cfg.get("entrypoint_shell"):
        return ["/bin/sh", "-c", entry[0]]  # shell form: CMD is ignored
    if cmd and cfg.get("cmd_shell") and not entry:
        cmd = ["/bin/sh", "-c", cmd[0]]
    return entry + cmd


def _program(argv: list[str]) -> list[str]:
    """The command a shell-form line ends up running."""
    if argv[:2] == ["/bin/sh", "-c"] and len(argv) > 2:
        try:
            words = shlex.split(argv[2])
        except ValueError:
            return argv
        if words[:1] == ["exec"]:
            words = words[1:]
        return words or argv
    # Official images wrap the command in docker-entrypoint.sh, which hands an interpreter straight through.
    if len(argv) > 1 and posixpath.basename(argv[0]) == "docker-entrypoint.sh" and posixpath.basename(argv[1]) in _INTERPRETERS:
        return argv[1:]
    return argv


def _app_path(workdir: str, path: str) -> str:
    """Where a file of the image goes, relative to the program's working directory."""
    base = workdir.rstrip("/") + "/"
    return path[len(base):] if path.startswith(base) else path.lstrip("/")


def _app_files(fs: dict, workdir: str, script: str) -> dict[str, str]:
    """The script and the text files beside it in WORKDIR: what the program can import or open."""
    base = workdir.rstrip("/") + "/"
    found = {script: fs[script]} if base == "/" else {p: n for p, n in fs.items() if p.startswith(base) or p == script}
    out, size = {}, 0
    for path, node in sorted(found.items(), key=lambda item: item[0] != script):
        text = str(node.get("content", ""))
        rel = _app_path(workdir, path)
        size += len(text)
        if node.get("dir") or ".." in rel.split("/") or size > 512 * 1024 or len(out) >= 60:
            continue
        out[rel] = text
    return out


def contract_for(image: dict, digest: str) -> tuple[dict, dict]:
    """(what the kubelet model needs to know about a built image, what it answers to HTTP requests)."""
    cfg, fs, app = image.get("cfg") or {}, image.get("fs") or {}, image.get("app") or {}
    argv = _argv(cfg)
    program = _program(argv)
    name = posixpath.basename(program[0]) if program else ""
    binaries = set(k8s_world.PUBLIC_BINARIES)
    for b in image.get("bins") or []:
        binaries.update((b, f"/{b}", f"/bin/{b}", f"/usr/bin/{b}", f"/usr/local/bin/{b}", f"/usr/sbin/{b}"))
    for path, node in fs.items():
        if not node.get("dir") and int(str(node.get("mode") or "0")[-3:] or "0", 8) & 0o111:
            binaries.add(path)
    workdir = cfg.get("workdir") or "/"
    server = next((posixpath.basename(a) for a in program if posixpath.basename(a) in _DOCROOTS), "")
    contract = {"listen": int((app.get("listen") or [0])[0]), "entrypoint": argv, "binaries": sorted(binaries),
                "endpoints": {}, "mem_mb": int(app.get("mem_mb") or 30), "startup_seconds": 0, "digest": digest,
                "env_required": list(app.get("needs_env") or []), "log_start": "", "banner": app.get("banner", "ok")}
    content = {"kind": "other", "files": {}}
    if server and contract["listen"]:
        root = _DOCROOTS[server]
        served = {p[len(root):]: str(node.get("content", "")) for p, node in fs.items()
                  if p.startswith(root + "/") and not node.get("dir")}
        content = {"kind": "static", "files": served}
        contract["endpoints"] = {path: 200 for path in served} | {"/": 200}
        contract["log_start"] = f"{server}: configuration complete; ready for start up"
    elif name in _INTERPRETERS:
        args = program[1:]
        rest = []
        script = "" if "-m" in args or "-c" in args or "-e" in args else next((a for a in args if not a.startswith("-")), "")
        exposed = cfg.get("exposed") or []
        contract.update(listen=int(exposed[0]) if exposed else 0, endpoints={"/": 200})
        content = {"kind": "code", "files": {}}
        contract["log_start"] = (f"(simulator: {name} code is not executed"
                                 + ("" if exposed else "; no EXPOSE line, so no listening port is known") + ")")
        if not args:
            contract["startup_error"] = {"code": 0, "log": []}  # an interpreter with no script and no terminal exits
        elif script:
            path = posixpath.normpath(posixpath.join(workdir, script))
            if path in fs and (name.startswith("python") or name in ("node", "nodejs")) and contract["listen"]:
                rest = args[args.index(script) + 1:]
                content = {"kind": "code", "files": _app_files(fs, workdir, path), "args": rest,
                           "script": _app_path(workdir, path)}
                contract["log_start"] = ""
            if path not in fs:
                contract["startup_error"] = {"code": 2 if name.startswith("python") else 1, "log": [
                    f"{name}: can't open file '{path}': [Errno 2] No such file or directory" if name.startswith("python")
                    else f"Error: Cannot find module '{path}'"]}
    elif not app and (not program or (name in _SHELLS and len(program) == 1)):
        contract["startup_error"] = {"code": 0, "log": []}
    return contract, content
