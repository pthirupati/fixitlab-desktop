"""More `uses:` actions for the workflow runner: artifacts, release publishing, metadata and the setup-* family.

Registered into `cicd_actions.ACTIONS` when `cicd_actions` finishes importing. Behaviour follows the real actions where labs depend
on it: upload-artifact v4 refuses a second artifact with the same name in a run, v1-v3 of the artifact actions are retired,
download-artifact reports a missing name, paths are stored relative to the least common ancestor of the matched files.
"""

from __future__ import annotations

import re

from . import cicd_actions as A
from . import cicd_cmds as C
from . import cicd_repo as repo

DEPRECATED_ARTIFACT = ("##[error]This request has been automatically failed because it uses a deprecated version of `actions/{name}: {ver}`. "
                       "Learn more: https://github.blog/changelog/2024-04-16-deprecation-notice-v3-of-the-artifact-actions/")


def _version(step: dict) -> str:
    return str(step.get("uses", "")).partition("@")[2]


def _major(ver: str) -> int:
    m = re.match(r"v?(\d+)", ver)
    return int(m.group(1)) if m else 4


def _match(ctx, patterns: list[str]) -> list[str]:
    from .cicd_runs import gh_glob
    paths = sorted(C.fs_all_paths(ctx))
    inc: list[str] = []
    for pat in patterns:
        neg = pat.startswith("!")
        p = pat[1:] if neg else pat
        p = p.strip().removeprefix("./")
        base = p.rstrip("/")
        rx = gh_glob(base)
        hits = [x for x in paths if rx.fullmatch(x) or x.startswith(base + "/")]
        if neg:
            inc = [x for x in inc if x not in hits]
        else:
            inc += [x for x in hits if x not in inc]
    return inc


def _lca(paths: list[str], patterns: list[str]) -> str:
    """The directory the artifact is rooted at (what actions/upload-artifact calls the least common ancestor)."""
    if not paths:
        return ""
    dirs = [p.rsplit("/", 1)[0] if "/" in p else "" for p in paths]
    parts = [d.split("/") if d else [] for d in dirs]
    common = parts[0]
    for q in parts[1:]:
        k = 0
        while k < min(len(common), len(q)) and common[k] == q[k]:
            k += 1
        common = common[:k]
    return "/".join(common)


def act_upload_artifact(ctx, step, w):
    ver = _version(step)
    if _major(ver) < 4:
        ctx.emit(DEPRECATED_ARTIFACT.format(name="upload-artifact", ver=ver))
        return 1
    name = w.get("name") or "artifact"
    patterns = [p.strip() for p in str(w.get("path", "")).splitlines() if p.strip()]
    if not patterns:
        ctx.emit("##[error]Input required and not supplied: path")
        return 1
    on_missing = str(w.get("if-no-files-found", "warn")).lower()
    paths = _match(ctx, patterns)
    if not paths:
        msg = f"No files were found with the provided path: {', '.join(patterns)}. No artifacts will be uploaded."
        if on_missing == "error":
            ctx.emit(f"##[error]{msg}")
            return 1
        if on_missing == "warn":
            ctx.emit(f"##[warning]{msg}")
        return 0
    arts = ctx.state.setdefault("artifacts", [])
    clash = next((x for x in arts if x["run_id"] == ctx.run["id"] and x["name"] == name), None)
    if clash is not None:
        if str(w.get("overwrite", "false")).lower() == "true":
            arts.remove(clash)
        else:
            ctx.emit("##[error]Failed to CreateArtifact: Received non-retryable error: Failed request: (409) Conflict: an artifact with this name already exists on the workflow run")
            return 1
    root = _lca(paths, patterns)
    files = {(p[len(root) + 1:] if root else p): (C.fs_read(ctx, "/home/runner/work/app/app/" + p) or "") for p in paths}
    ctx.state["artifact_seq"] = int(ctx.state.get("artifact_seq", 0)) + 1
    arts.append({"id": 5000 + ctx.state["artifact_seq"], "run_id": ctx.run["id"], "name": name, "files": files,
                 "size": sum(len(t) for t in files.values()) or 1, "retention_days": int(w.get("retention-days") or 90), "job": ctx.job_id})
    sid = step.get("id")
    if sid:
        ctx.step_state.setdefault(sid, {}).setdefault("outputs", {}).update({"artifact-id": str(5000 + ctx.state["artifact_seq"]),
                                                                           "artifact-url": f"https://github.com/{ctx.state['repo']['name']}/actions/runs/{ctx.run['id']}/artifacts/{5000 + ctx.state['artifact_seq']}"})
    ctx.emit(f"With the provided path, there will be {len(files)} file(s) uploaded\nArtifact {name} has been successfully uploaded! Final size is {sum(len(t) for t in files.values()) or 1} bytes.")
    return 0


def act_download_artifact(ctx, step, w):
    ver = _version(step)
    if _major(ver) < 4:
        ctx.emit(DEPRECATED_ARTIFACT.format(name="download-artifact", ver=ver))
        return 1
    name = w.get("name")
    dest = str(w.get("path", ".") or ".")
    run_id = int(w.get("run-id") or ctx.run["id"])
    arts = [x for x in ctx.state.get("artifacts", []) if x["run_id"] == run_id and not x.get("expired")]
    if name:
        arts = [x for x in arts if x["name"] == name]
        if not arts:
            ctx.emit(f"##[error]Unable to download artifact(s): Artifact not found for name: {name}\n"
                     "        Please ensure that your artifact is not expired and the artifact was uploaded using actions/upload-artifact@v4+\n"
                     "        Ref: https://github.com/actions/download-artifact#download-all-artifacts")
            return 1
    elif not arts:
        ctx.emit("##[warning]No artifacts found to download")
        return 0
    base = repo.norm_path("", dest)
    for art in arts:
        sub = base if name else repo.norm_path(base, art["name"])
        for rel, text in art["files"].items():
            C.fs_write(ctx, "/home/runner/work/app/app/" + repo.norm_path(sub, rel), text)
        ctx.dirs.add(sub)
        ctx.emit(f"Downloaded {art['name']} ({len(art['files'])} file(s)) to /home/runner/work/app/app/{sub}".replace("app//", "app/"))
    return 0


def act_gh_release(ctx, step, w):
    r = ctx.state["repo"]
    if ctx.perms.get("contents") != "write":
        ctx.emit(f"##[error]GitHub release failed with status: 403\n{{\"message\":\"Resource not accessible by integration\",\"documentation_url\":\"https://docs.github.com/rest/releases/releases#create-a-release\"}}")
        return 1
    tag = str(w.get("tag_name") or (ctx.branch if ctx.ref_type == "tag" else ""))
    if not tag:
        ctx.emit("##[error]GitHub Releases requires a tag")
        return 1
    patterns = [p.strip() for p in str(w.get("files", "")).splitlines() if p.strip()]
    assets = _match(ctx, patterns) if patterns else []
    for pat in patterns:
        if not _match(ctx, [pat]):
            ctx.emit(f"##[warning]Pattern '{pat}' does not match any files.")
    rel = ctx.state.setdefault("releases", [])
    if any(x["tag"] == tag for x in rel):
        rel[:] = [x for x in rel if x["tag"] != tag]
    r.setdefault("tags", {}).setdefault(tag, ctx.sha)
    rel.append({"tag": tag, "title": str(w.get("name") or tag), "sha": r["tags"][tag], "by": "github-actions[bot]", "run_id": ctx.run["id"], "assets": assets,
                "notes": str(w.get("generate_release_notes", "false")).lower() == "true"})
    ctx.run.setdefault("meta", {}).setdefault("releases", []).append(tag)
    ctx.emit(f"Uploading {len(assets)} asset(s)\nrelease: https://github.com/{r['name']}/releases/tag/{tag}")
    return 0


def act_metadata(ctx, step, w):
    images = [x.strip() for x in str(w.get("images", "")).splitlines() if x.strip()]
    rules = [x.strip() for x in str(w.get("tags", "")).splitlines() if x.strip()] or ["type=ref,event=branch", "type=ref,event=pr", "type=semver,pattern={{version}}"]
    tags: list[str] = []
    version = ""
    tagname = ctx.branch if ctx.ref_type == "tag" else ""
    for rule in rules:
        kv = dict(p.split("=", 1) for p in rule.split(",") if "=" in p)
        t = kv.get("type")
        val = ""
        if t == "ref" and kv.get("event") == "branch" and ctx.ref_type == "branch" and ctx.event == "push":
            val = ctx.branch.replace("/", "-")
        elif t == "ref" and kv.get("event") == "tag" and tagname:
            val = tagname
        elif t == "ref" and kv.get("event") == "pr" and ctx.event == "pull_request":
            val = "pr-" + str(ctx.run.get("payload", {}).get("number", ""))
        elif t == "semver" and tagname and re.fullmatch(r"v?\d+\.\d+\.\d+.*", tagname):
            sv = tagname.lstrip("v").split("-")[0]
            pat = kv.get("pattern", "{{version}}")
            major, minor, _patch = sv.split(".")[:3]
            val = pat.replace("{{version}}", sv).replace("{{major}}", major).replace("{{minor}}", minor).replace("{{raw}}", tagname)
            if "{{major}}.{{minor}}" in pat:
                val = f"{major}.{minor}"
        elif t == "sha":
            val = "sha-" + ctx.sha[:7]
        elif t == "raw":
            val = A.interpolate(ctx, kv.get("value", ""))
        elif t == "schedule":
            val = ""
        if val:
            tags.append(val)
    if str(w.get("flavor", "")).find("latest=false") < 0 and tagname:
        tags.append("latest")
    full = [f"{img}:{t}" for img in images for t in tags] or tags
    sid = step.get("id")
    version = tags[0] if tags else ""
    if sid:
        ctx.step_state.setdefault(sid, {}).setdefault("outputs", {}).update({"tags": "\n".join(full), "version": version,
                                                                           "labels": f"org.opencontainers.image.revision={A.full_sha(ctx.sha)}"})
    ctx.emit("Docker tags\n" + ("\n".join(full) if full else "(none: no rule matched this event)"))
    return 0


def _setup(label: str, ok_msg: str):
    def act(ctx, step, w):
        ctx.emit(ok_msg.format(**{k.replace("-", "_"): v for k, v in w.items()}) if "{" in ok_msg else ok_msg)
        return 0
    act.__name__ = label
    return act


def register() -> None:
    new = {
        "actions/upload-artifact": act_upload_artifact,
        "actions/download-artifact": act_download_artifact,
        "softprops/action-gh-release": act_gh_release,
        "docker/metadata-action": act_metadata,
        "docker/setup-buildx-action": _setup("buildx", "Docker Buildx 0.17.1 is ready (docker-container driver)"),
        "docker/setup-qemu-action": _setup("qemu", "QEMU emulation is ready for linux/amd64, linux/arm64"),
        "azure/setup-helm": _setup("helm", "Helm v3.15.4 is installed"),
        "azure/setup-kubectl": _setup("kubectl", "kubectl v1.30.4 is installed"),
        "actions/setup-python": _setup("python", "Python 3.12 is installed (the lab runner does not execute Python code)"),
        "actions/setup-java": _setup("java", "Java 21 is installed (the lab runner does not execute Java code)"),
        "actions/setup-go": _setup("go", "Go 1.22 is installed (the lab runner does not execute Go code)"),
    }
    A.ACTIONS.update(new)
    A.SUPPORTED_ACTIONS = tuple(dict.fromkeys(list(A.SUPPORTED_ACTIONS) + list(new)))
