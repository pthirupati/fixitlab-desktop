"""Graded DevOps labs, wave 2 (part 2): reusable workflows, runners, container builds, blue/green, release automation, rollback and test sharding."""

from __future__ import annotations

import json
import re

from . import cicd_actions as actions
from . import cicd_kube as kube
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, pred
from .cicd_labs import APP_IMAGE, LABS, REGISTRY
from .cicd_labs_ci import KUBECONFIG, PACKAGE_JSON, SERVER_JS, WF, app_files, lock, seed_app_cluster, tasks_ui
from .cicd_labs_w2_ci import TOKEN, _green_head, _has_run, _head_run, _legs, _steps, _wf_job


def _registry_has(p: P, name: str, sha: str) -> bool:
    return any(t.get("built_from") == sha for t in p.s["registry"]["images"].get(name, {"tags": {}})["tags"].values())


def _secret_not_in_files(p: P, value: str) -> bool:
    return not any(value in text for text in p.files().values())


# ── 9. a reusable workflow called with the wrong inputs and no secret ───────────────────────

REUSABLE = '''name: Build and push (reusable)
on:
  workflow_call:
    inputs:
      environment:
        description: Target environment name
        type: string
        required: true
    secrets:
      REGISTRY_TOKEN:
        required: true
jobs:
  push:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: echo "deploying to ${{ inputs.environment }}"
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ci-bot
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: registry.fixitlab.local/app:${{ github.sha }}
'''
CALLER = '''name: Release
on:
  push:
    branches: [main]
jobs:
  release:
    uses: ./.github/workflows/build-push.yml
    with:
      env: production
'''


def _reuse_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "build-push.yml": REUSABLE, WF + "release.yml": CALLER})))
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// release 2\n"}, "feat: expose the order count")])
    tasks_ui(state, ["actions", "code", "settings", "registry"], "actions")


def _reuse_inputs(p: P) -> tuple[set[str], set[str]]:
    caller = (((p.workflow(WF + "release.yml") or {}).get("jobs") or {}).get("release")) or {}
    called = (actions.triggers(p.workflow(WF + "build-push.yml") or {"on": {}}).get("workflow_call") or {}).get("inputs") or {}
    return set((caller.get("with") or {})), set(called)


def _reuse_t1(p: P):
    given, declared = _reuse_inputs(p)
    bad = sorted(given - declared)
    if bad:
        return False, f"The caller passes `{bad[0]}`, which the called workflow does not declare (it declares: {', '.join(sorted(declared)) or 'nothing'})"
    missing = sorted(k for k, v in (actions.triggers(p.workflow(WF + "build-push.yml") or {"on": {}}).get("workflow_call", {}).get("inputs") or {}).items()
                     if (v or {}).get("required") and "default" not in (v or {}) and k not in given)
    if missing:
        return False, f"The called workflow requires the input `{missing[0]}`"
    return True, ""


def _reuse_t2(p: P):
    run = _head_run(p, WF + "release.yml")
    if run is None:
        return False, "No run of the Release workflow has used the current commit of main yet: commit your change to main"
    if run["conclusion"] == "startup_failure":
        return False, run["invalid"].split("): ", 1)[-1][:240]
    return True, ""


def _reuse_t3(p: P):
    run, why = _green_head(p, WF + "release.yml", "Release workflow")
    if run is None:
        return False, why
    if not _registry_has(p, APP_IMAGE, p.head()):
        return False, "No image was pushed for the current commit"
    if "deploying to production" not in p.log_text(run):
        return False, "The called workflow did not receive environment=production"
    return True, ""


def _reuse_keep(p: P):
    wc = actions.triggers(p.workflow(WF + "build-push.yml") or {"on": {}}).get("workflow_call") or {}
    if not (((wc.get("secrets") or {}).get("REGISTRY_TOKEN")) or {}).get("required"):
        return False, "The called workflow must keep requiring REGISTRY_TOKEN: the secret is what authorises the push"
    if not _secret_not_in_files(p, TOKEN):
        return False, "The registry token was written into a file of the repository"
    job = (((p.workflow(WF + "release.yml") or {}).get("jobs") or {}).get("release")) or {}
    if not str(job.get("uses", "")).endswith("build-push.yml"):
        return False, "The Release workflow must still call the reusable workflow instead of copying it"
    return True, ""


LABS.register(
    "devops-ci-reusable-workflow-contract", title="Release never starts: the caller breaks the reusable workflow's contract",
    ticket="The Release workflow, which calls our shared build-and-push workflow, fails to start with a message about the called workflow. Fix how it calls it: "
           "what it passes in and what it hands over, without copying the shared workflow or weakening it.",
    setup=_reuse_setup,
    tasks=[
        ("inputs-agree", "The caller passes exactly the inputs the called workflow declares",
         "Open the run and the called workflow side by side: `on.workflow_call.inputs` lists the names it accepts.", pred(_reuse_t1)),
        ("starts", "The Release workflow starts (no startup failure)",
         "A called workflow only sees the secrets it is given. It declares the one it requires; the caller must pass it (`secrets:`), by name or with `inherit`.", pred(_reuse_t2)),
        ("deployed", "The run is green, an image was pushed for the current commit and the called workflow received environment=production",
         "Check the Registry tab, then the log of the `echo` step of the called job.", pred(_reuse_t3)),
    ],
    constraints=[pred(_reuse_keep)],
    limitations=["Reusable workflows are expanded inline from the same repository (`uses: ./.github/workflows/x.yml`); called workflows cannot call workflows and job outputs of a call are not modelled."],
)


# ── 10. runs-on labels that match no runner ──────────────────────────────────────────────────

CI_RUNNER = '''name: Build
on:
  push:
    branches: [main]
jobs:
  build:
    runs-on: [self-hosted, linux, builder]
    steps:
      - uses: actions/checkout@v4
      - name: Registry is reachable from the build network
        run: curl -fsS https://registry.fixitlab.local/v2/
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ci-bot
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: registry.fixitlab.local/app:${{ github.sha }}
'''


def _runner_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "build.yml": CI_RUNNER}), namespaces=("default", "kube-system", "production", "tools")))
    state["settings"]["runners"] = [
        {"name": "build-01", "labels": ["self-hosted", "linux", "x64", "build"], "status": "online"},
        {"name": "build-02", "labels": ["self-hosted", "linux", "x64", "build", "gpu"], "status": "offline"},
    ]
    cl.add_image(state, "registry.fixitlab.local/registry", "2", serves=["/v2/"], port=5000)
    cl.add_deployment(state, "tools", "registry", "registry.fixitlab.local/registry:2", replicas=1, port=5000)
    state["ingress"]["registry.fixitlab.local"] = ["tools", "registry"]
    state["internal_hosts"] = ["registry.fixitlab.local"]
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// 1\n"}, "feat: add a request id"), ({"src/server.js": SERVER_JS + "// 2\n"}, "feat: log slow requests")])
    tasks_ui(state, ["actions", "code", "settings"], "actions")


def _runner_t1(p: P):
    job = _wf_job(p, WF + "build.yml", "build")
    on = job.get("runs-on")
    labels = [on] if isinstance(on, str) else list(on or [])
    if "self-hosted" not in labels:
        return False, "The job no longer runs on a self-hosted runner, but it needs the build network to reach the registry"
    for r in p.s["settings"].get("runners", []):
        if r["status"] == "online" and all(l in r["labels"] for l in labels):
            return True, ""
    return False, f"No online runner has all the labels {labels}"


def _runner_t2(p: P):
    stuck = [r for r in p.s["runs"] if r["status"] in ("queued", "pending") and r["path"] == WF + "build.yml"]
    if stuck:
        return False, f"Run #{stuck[0]['number']} is still queued, waiting for a runner that will never pick it up: cancel it"
    return True, ""


def _runner_t3(p: P):
    run, why = _green_head(p, WF + "build.yml", "Build workflow")
    if run is None:
        return False, why
    if not any(j.get("runner") == "build-01" for j in run["jobs"]):
        return False, "The job did not run on build-01"
    if not _registry_has(p, APP_IMAGE, p.head()):
        return False, "No image was pushed for the current commit"
    return True, ""


def _runner_keep(p: P):
    if not _has_run(_steps(p, WF + "build.yml", "build"), "registry.fixitlab.local/v2/"):
        return False, "The registry reachability check was removed"
    return True, ""


LABS.register(
    "devops-ci-runner-label-mismatch", title="Builds queue forever: 'Waiting for a runner to pick up this job'",
    ticket="Two pushes ago the Build workflow started waiting for a runner and never ran. We have self-hosted runners; one is online. Make the job land on a runner "
           "that exists, without moving it to GitHub-hosted runners (the registry is only reachable from the build network), and clean up the stuck runs.",
    setup=_runner_setup,
    tasks=[
        ("labels-match", "runs-on names labels that an online self-hosted runner has",
         "Open Settings and read the runners: each lists its labels. A job runs on a runner that has every label in `runs-on`.", pred(_runner_t1)),
        ("stuck-runs-cancelled", "The runs that are still waiting for a runner were cancelled",
         "Open each queued run and use the Cancel workflow button: a run waits until someone cancels it.", pred(_runner_t2)),
        ("built-on-build-01", "The Build run on the current commit is green, ran on build-01 and pushed an image",
         "Commit the corrected workflow to main and read the job's runner name in its log.", pred(_runner_t3)),
    ],
    constraints=[pred(_runner_keep)],
    limitations=["Runners are listed in the lab (a name, labels, online or offline) and jobs are matched by labels; no runner software is involved. GitHub-hosted images are all simulated as Linux."],
)


# ── 11. image reference without the registry host, and a login that depends on who pushed ────

CI_IMAGE = '''name: Build
on:
  push:
    branches: [main]
jobs:
  image:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ${{ github.actor }}
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: fixitlab/app:${{ github.sha }}
'''


def _image_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "build.yml": CI_IMAGE})))
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// image\n"}, "feat: add an /orders/count endpoint")])
    tasks_ui(state, ["actions", "code", "registry"], "actions")


def _img_step(p: P, uses: str) -> dict:
    return next((s for s in _steps(p, WF + "build.yml", "image") if str(s.get("uses", "")).startswith(uses)), {})


def _image_t1(p: P):
    run = _head_run(p, WF + "build.yml")
    if run is None:
        return False, "No run has used the current commit of main yet"
    job = p.job(run, "image")
    login = next((s for s in (job or {}).get("steps", []) if "login-action" in s["name"]), None)
    if login is None or login["conclusion"] != "success":
        return False, "The registry login step still fails on the current commit"
    return True, ""


def _image_t2(p: P):
    run = _head_run(p, WF + "build.yml")
    if run is None:
        return False, "No run has used the current commit of main yet"
    pushed = (run.get("meta") or {}).get("pushed") or []
    if not any(x.startswith(REGISTRY + "/") for x in pushed):
        return False, "The image was not pushed to registry.fixitlab.local (a reference without a host means Docker Hub)"
    return True, ""


def _image_t3(p: P):
    run, why = _green_head(p, WF + "build.yml", "Build workflow")
    if run is None:
        return False, why
    if not _registry_has(p, APP_IMAGE, p.head()):
        return False, "The registry has no image built from the current commit"
    return True, ""


def _image_keep(p: P):
    w = (_img_step(p, "docker/login-action").get("with") or {})
    if "secrets.REGISTRY_TOKEN" not in str(w.get("password", "")):
        return False, "The login password must come from the REGISTRY_TOKEN secret"
    if not _secret_not_in_files(p, TOKEN):
        return False, "The token was written into the repository"
    tags = str((_img_step(p, "docker/build-push-action").get("with") or {}).get("tags", ""))
    if "github.sha" not in tags:
        return False, "The image must carry the commit (github.sha) in its tag: a mutable :latest alone cannot be traced to a commit"
    return True, ""


LABS.register(
    "devops-ci-image-ref-missing-registry-host", title="Image push is denied: login fails for some people and the tag points at Docker Hub",
    ticket="The Build workflow cannot log in to our registry, and the person who set it up says it worked on their machine. Once it logs in, the push is "
           "denied. Find both mistakes and make the workflow publish fixitlab's app image to our registry for every commit.",
    setup=_image_setup,
    tasks=[
        ("login-works", "The registry login step succeeds",
         "Read the error: it says what was wrong with the credentials. The token belongs to a service account; compare the username with `github.actor`, which changes with whoever pushes.", pred(_image_t1)),
        ("pushed-to-registry", "The image reference includes the registry host, and the push goes to registry.fixitlab.local",
         "A reference starts with the registry host. Without one, Docker Hub is assumed, where this job is not logged in.", pred(_image_t2)),
        ("published", "The run is green and the registry holds an image built from the current commit",
         "Commit the corrected workflow to main and check the Registry tab for the tag.", pred(_image_t3)),
    ],
    constraints=[pred(_image_keep)],
    limitations=["The registry accepts a token for a user and a host; scopes, rate limits and image signing are not modelled."],
)


# ── 12. Dockerfile: a base tag that does not exist and a file the build context excludes ─────

DOCKERFILE_BAD = ("FROM node:20-slimm\nWORKDIR /app\nCOPY package.json package-lock.json ./\nCOPY src ./src\nEXPOSE 8080\nCMD [\"node\", \"src/server.js\"]\n")
DOCKERIGNORE_BAD = "node_modules\n.git\npackage-lock.json\n*.md\n"
CI_DOCKER = '''name: Image
on:
  push:
    branches: [main]
jobs:
  image:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ci-bot
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: registry.fixitlab.local/app:${{ github.sha }}
'''


def _docker_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "image.yml": CI_DOCKER, "Dockerfile": DOCKERFILE_BAD, ".dockerignore": DOCKERIGNORE_BAD})))
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// docker\n"}, "perf: slim the runtime image")])
    tasks_ui(state, ["actions", "code", "registry"], "actions")


def _from_tags(p: P) -> list[tuple[str, str]]:
    out = []
    for ln in (p.file("Dockerfile") or "").splitlines():
        m = re.match(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", ln.strip(), re.I)
        if m:
            out.append(kube.split_image(m.group(1)))
    return out


def _docker_t1(p: P):
    node = p.s["registry"]["images"].get("node", {"tags": {}})["tags"]
    for name, tag in _from_tags(p):
        if name == "node" and tag not in node:
            return False, f"The base image node:{tag} does not exist (available tags: {', '.join(sorted(node))})"
    return True, ""


def _docker_t2(p: P):
    files = p.files()
    ign = actions._dockerignore(files, "")
    for ln in (files.get("Dockerfile") or "").splitlines():
        m = re.match(r"^(COPY|ADD)\s+(.*)$", ln.strip(), re.I)
        if not m or "--from=" in ln:
            continue
        parts = [x for x in m.group(2).split() if not x.startswith("--")]
        for src in parts[:-1]:
            rel = src.strip("/").removeprefix("./")
            if rel and rel != "." and (rel in files) and actions._ignored(ign, rel):
                return False, f"The Dockerfile copies {rel}, but .dockerignore excludes it from the build context"
    return True, ""


def _docker_t3(p: P):
    run, why = _green_head(p, WF + "image.yml", "Image workflow")
    if run is None:
        return False, why
    if not _registry_has(p, APP_IMAGE, p.head()):
        return False, "The registry has no image built from the current commit"
    return True, ""


def _docker_keep(p: P):
    ign = actions._dockerignore(p.files(), "")
    if "node_modules" not in ign or ".git" not in ign:
        return False, ".dockerignore must keep excluding node_modules and .git"
    if "package-lock.json" not in (p.file("Dockerfile") or ""):
        return False, "The Dockerfile must still copy package-lock.json: builds must be reproducible"
    return True, ""


LABS.register(
    "devops-ci-dockerfile-context-and-base", title="Image build fails: base image not found, then a file 'not found' that is in the repository",
    ticket="The Image workflow fails at the build step. Fix the Dockerfile and the build context so the image builds from the repository as it is, keeping builds reproducible.",
    setup=_docker_setup,
    tasks=[
        ("base-exists", "The Dockerfile's base image tag exists", "The build fails on the first line it cannot resolve. Compare the tag after `FROM node:` with the tags the registry lists for node.", pred(_docker_t1)),
        ("context-complete", "Every file the Dockerfile copies is part of the build context",
         "A file that is in the repository can still be missing from the build: `.dockerignore` removes paths from the context before COPY runs.", pred(_docker_t2)),
        ("built-and-pushed", "The Image run is green and the registry holds an image built from the current commit",
         "Commit your fixes to main; the push starts the workflow.", pred(_docker_t3)),
    ],
    constraints=[pred(_docker_keep)],
    limitations=["The builder checks FROM tags against the lab's registry for the base repository it models (node) and COPY/ADD sources against the context minus .dockerignore; RUN steps do not execute."],
)


# ── 13. blue/green: the cut-over patch leaves a stale selector key behind ───────────────────

CI_BG = '''name: Release (blue/green)
on:
  push:
    branches: [main]
env:
  IMAGE: registry.fixitlab.local/app:2.5.0
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.KUBE_CONFIG }}
      - name: Deploy the new version to green
        run: |
          kubectl set image deployment/app-green app=$IMAGE -n production
          kubectl rollout status deployment/app-green -n production --timeout=60s
      - name: Smoke test green through the preview service
        run: curl -fsS https://preview.orders.fixitlab.local/health
      - name: Cut production over to green
        run: kubectl patch service app -n production -p '{"spec":{"selector":{"app":"orders","colour":"green"}}}'
      - name: Verify production
        run: curl -fsS https://orders.fixitlab.local/health
'''


def _bg_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "release.yml": CI_BG})))
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    cl.add_image(state, APP_IMAGE, "2.4.9", serves=["/health", "/orders"], port=8080, built_from="release-2.4.9")
    cl.add_image(state, APP_IMAGE, "2.5.0", serves=["/health", "/orders"], port=8080, built_from="release-2.5.0")
    cl.add_deployment(state, "production", "app-blue", f"{APP_IMAGE}:2.4.9", replicas=2, probe="/health", labels={"app": "orders", "color": "blue"}, container="app")
    cl.add_deployment(state, "production", "app-green", f"{APP_IMAGE}:2.4.9", replicas=2, probe="/health", labels={"app": "orders", "color": "green"}, container="app")
    cl.add_service(state, "production", "app", {"app": "orders", "color": "blue"}, host="orders.fixitlab.local")
    cl.add_service(state, "production", "app-preview", {"app": "orders", "color": "green"}, host="preview.orders.fixitlab.local")
    cl.replay(state, [({"RELEASE_NOTES.md": "2.5.0: order notes\n"}, "release: 2.5.0")])
    tasks_ui(state, ["actions", "cluster", "code"], "actions")


def _bg_eps(p: P) -> list[dict]:
    return kube.endpoints(p.s, "production", "app")


def _bg_t1(p: P):
    svc = p.obj("production", "Service", "app")
    if svc is None:
        return False, "Service app is missing from production"
    if not any(e["ready"] for e in _bg_eps(p)):
        sel = (svc.get("spec") or {}).get("selector") or {}
        return False, f"Service app selects {sel}: no ready pod carries all of those labels, so production has no endpoints"
    return True, ""


def _bg_t2(p: P):
    eps = [e for e in _bg_eps(p) if e["ready"]]
    if not eps or any(e["name"] != "app-green" for e in eps):
        return False, "Production traffic is not going only to the green Deployment yet"
    img = eps[0]["deployment"]["spec"]["template"]["spec"]["containers"][0]["image"]
    if not img.endswith(":2.5.0"):
        return False, f"green runs {img}, not the new version"
    return True, ""


def _bg_t3(p: P):
    run, why = _green_head(p, WF + "release.yml", "Release workflow")
    if run is None:
        return False, why
    return True, ""


def _bg_keep(p: P):
    blue = p.obj("production", "Deployment", "app-blue")
    if blue is None or int(blue["spec"].get("replicas", 0)) < 1:
        return False, "The blue Deployment was removed or scaled to zero: it is the rollback target"
    steps = _steps(p, WF + "release.yml", "release")
    order = [str(s.get("run", "")) for s in steps]
    smoke = next((i for i, r in enumerate(order) if "preview.orders.fixitlab.local" in r), None)
    cut = next((i for i, r in enumerate(order) if "kubectl patch service app" in r or "kubectl apply" in r), None)
    if smoke is None or cut is None or smoke > cut:
        return False, "The preview smoke test must run before the cut-over"
    return True, ""


LABS.register(
    "devops-ci-bluegreen-cutover-selector", title="Blue/green release took production down: the Service selects nothing",
    ticket="After the 2.5.0 release production returns 503. The release workflow deployed to green and smoke-tested it, then switched the production Service. "
           "Get production serving 2.5.0 from green with blue left in place for rollback, and fix the workflow so the next release does not do this.",
    setup=_bg_setup,
    tasks=[
        ("endpoints", "The production Service app selects at least one ready pod",
         "Open the Cluster tab: Service app has a selector. Compare it with the labels on the pods of app-blue and app-green.", pred(_bg_t1)),
        ("green-serves", "Production traffic goes only to the green Deployment, running 2.5.0",
         "A strategic-merge patch adds the keys it contains and keeps the ones it does not mention. Which key is left over from the last patch?", pred(_bg_t2)),
        ("pipeline-green", "The Release workflow is green on the current commit, including its final production check",
         "Commit the corrected cut-over step to main so the next release repeats it correctly, then read the run.", pred(_bg_t3)),
    ],
    constraints=[pred(_bg_keep)],
    limitations=["Services route by selector to the Deployments whose pod labels match; traffic is split by ready replicas, deterministically. No proxy, DNS or TLS is involved."],
)


# ── 14. a release tag pushed with GITHUB_TOKEN never starts the publish workflow ─────────────

TAG_WF = '''name: Tag release
on:
  push:
    branches: [main]
jobs:
  tag:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Tag the version in package.json
        run: |
          VERSION=$(node -p "require('./package.json').version")
          git tag "v$VERSION"
          git push origin "v$VERSION"
'''
PUBLISH_WF = '''name: Publish
on:
  push:
    tags: ['v[0-9]+.[0-9]+.[0-9]+']
jobs:
  publish:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ci-bot
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: registry.fixitlab.local/app:${{ github.ref_name }}
'''
PAT = "pat-lab-5c0e91d37a4b6f28"


def _tag_setup(state: dict) -> None:
    pkg = PACKAGE_JSON.replace('"1.4.0"', '"1.5.0"')
    state.clear()
    state.update(cl.new_world(app_files({WF + "tag-release.yml": TAG_WF, WF + "publish.yml": PUBLISH_WF, "package.json": pkg})))
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    cl.add_secret(state, "RELEASE_PAT", PAT)
    cl.replay(state, [({"package.json": pkg, "CHANGELOG.md": "## 1.5.0\n- order notes\n"}, "release: prepare 1.5.0")])
    tasks_ui(state, ["actions", "code", "settings", "registry"], "actions")


def _tag_t1(p: P):
    if not any("v1.5.0" in (r.get("meta") or {}).get("tags_pushed", []) for r in p.s["runs"]):
        runs = [r for r in p.s["runs"] if r["path"] == WF + "tag-release.yml"]
        why = "the job is refused (403)" if runs and "403" in p.log_text(runs[0]) else "no run has pushed the tag yet"
        return False, f"The Tag release job has not pushed the v1.5.0 tag: {why}"
    return True, ""


def _tag_t2(p: P):
    if not any(r["path"] == WF + "publish.yml" and r["event"] == "push" and r.get("ref_type") == "tag" for r in p.s["runs"]):
        tagged = "v1.5.0" in p.repo.get("tags", {})
        return False, ("The tag exists but the Publish workflow never started: events created with the job's own token do not start workflows"
                       if tagged else "The Publish workflow has not run for a tag")
    return True, ""


def _tag_t3(p: P):
    runs = [r for r in p.s["runs"] if r["path"] == WF + "publish.yml" and r.get("ref_type") == "tag"]
    if not runs or not p.run_ok(runs[0]):
        return False, "The Publish run for the tag did not succeed"
    img = p.s["registry"]["images"].get(APP_IMAGE, {"tags": {}})["tags"].get("v1.5.0")
    if not img:
        return False, "The registry has no app:v1.5.0 image"
    return True, ""


def _tag_keep(p: P):
    wf = p.workflow(WF + "publish.yml") or {}
    trg = actions.triggers(wf).get("push") or {}
    if "branches" in trg or not trg.get("tags"):
        return False, "The Publish workflow must run for tags only"
    tag_wf = p.workflow(WF + "tag-release.yml") or {}
    perms = tag_wf.get("permissions") or (tag_wf.get("jobs", {}).get("tag") or {}).get("permissions")
    if perms == "write-all":
        return False, "write-all is more than creating a tag needs"
    if not _secret_not_in_files(p, PAT):
        return False, "The personal access token was written into the repository"
    return True, ""


LABS.register(
    "devops-ci-release-tag-never-triggers", title="Release tag is created by CI, but nothing is ever published",
    ticket="The Tag release workflow is meant to tag every merge that bumps the version, and the Publish workflow builds the image for each tag. The tag job is refused, and "
           "after the first fix a tag appears but no image does. Make the chain work end to end for v1.5.0 with the least privilege that does the job.",
    setup=_tag_setup,
    tasks=[
        ("tag-pushed", "The Tag release job pushes the v1.5.0 tag",
         "Read the job's error: pushing needs write access to the repository contents. Give the job (not the whole workflow) exactly that permission.", pred(_tag_t1)),
        ("publish-started", "The Publish workflow starts for the tag",
         "A tag pushed with the workflow's own GITHUB_TOKEN does not start other workflows. The repository has a RELEASE_PAT secret; the checkout step can use it. A tag that already exists must be deleted before CI can create it again.", pred(_tag_t2)),
        ("published", "The Publish run succeeded and the registry holds app:v1.5.0",
         "Commit the change to main (or re-run the Tag release run), then read the Publish run and the Registry tab.", pred(_tag_t3)),
    ],
    constraints=[pred(_tag_keep)],
    limitations=["Pushes made with the job's GITHUB_TOKEN never start workflows; pushes made with another token do. `git tag` / `git push origin <tag>` are modelled for tags only."],
)


# ── 15. gh release create without a token or the permission ────────────────────────────────

REL_WF = '''name: Release
on:
  push:
    tags: ['v*']
permissions:
  contents: read
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm run build
      - run: tar -czf app.tgz dist
      - name: Publish the GitHub release
        run: gh release create "$GITHUB_REF_NAME" app.tgz --generate-notes
'''


def _rel_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "release.yml": REL_WF})))
    cl.replay(state, [({"src/index.js": "module.exports = { version: '2.1.0' }\n"}, "release: 2.1.0")])
    r = state["repo"]
    sha = r["branches"]["main"]
    r.setdefault("tags", {})["v2.1.0"] = sha
    actions.trigger(state, "push", "v2.1.0", sha, actor="alice", ref_type="tag", changed=[])
    tasks_ui(state, ["actions", "code", "settings"], "actions")


def _rel_step(p: P) -> dict:
    return next((s for s in _steps(p, WF + "release.yml", "release") if "gh release" in str(s.get("run", ""))), {})


def _rel_t1(p: P):
    job = _wf_job(p, WF + "release.yml", "release")
    envs = [str((s.get("env") or {}).get("GH_TOKEN", "")) for s in job.get("steps") or []] + [str((job.get("env") or {}).get("GH_TOKEN", "")),
                                                                                              str(((p.workflow(WF + "release.yml") or {}).get("env") or {}).get("GH_TOKEN", ""))]
    if not any("github.token" in e or "secrets.GITHUB_TOKEN" in e for e in envs):
        return False, "The gh step has no GH_TOKEN: the GitHub CLI needs the token in its environment"
    return True, ""


def _rel_t2(p: P):
    wf = p.workflow(WF + "release.yml") or {}
    job = _wf_job(p, WF + "release.yml", "release")
    if wf.get("permissions") == "write-all" or job.get("permissions") == "write-all":
        return False, "write-all gives far more than creating a release needs"
    if str((job.get("permissions") or {}).get("contents", "")) != "write":
        return False, "The release job's GITHUB_TOKEN can only read the repository: creating a release needs `contents: write`"
    if str((wf.get("permissions") or {}).get("contents", "read")) == "write":
        return False, "Grant write access to the release job only, not to the whole workflow"
    return True, ""


def _rel_t3(p: P):
    runs = [r for r in p.s["runs"] if r["path"] == WF + "release.yml" and r.get("ref_type") == "tag" and p.run_ok(r)]
    if not runs:
        return False, "No tag-triggered release run has succeeded yet: push a new tag on a commit that has the fixed workflow"
    rel = next((x for x in p.s.get("releases", []) if x["tag"] == runs[0]["branch"]), None)
    if rel is None or "app.tgz" not in rel["assets"]:
        return False, "The release was not created with the app.tgz asset"
    return True, ""


def _rel_keep(p: P):
    job = _wf_job(p, WF + "release.yml", "release")
    if not _has_run(job.get("steps") or [], "npm run build"):
        return False, "The build step was removed: the release must contain the built bundle"
    return True, ""


LABS.register(
    "devops-ci-gh-release-token-and-permissions", title="Tagged release fails in `gh release create`, then with HTTP 403",
    ticket="The v2.1.0 tag built the bundle and then failed to publish the GitHub release. Fix the workflow with the narrowest permission that works, and prove it by "
           "publishing a new release. (A run uses the workflow file of the commit it ran for, so a re-run cannot test a new workflow: tag a new commit.)",
    setup=_rel_setup,
    tasks=[
        ("gh-token", "The gh step receives GH_TOKEN", "The first error says the GitHub CLI cannot find a token. The token for the run is available as `github.token`.", pred(_rel_t1)),
        ("least-privilege", "Only the release job can write repository contents",
         "The second error is a 403: the workflow-wide `permissions: contents: read` also applies to this job. Give this job a `permissions:` block of its own.", pred(_rel_t2)),
        ("release-published", "A tag run created a release with the app.tgz asset",
         "Commit the fix to main, then create a tag such as v2.1.1 on the new head from the Code tab: the tag starts the workflow.", pred(_rel_t3)),
    ],
    constraints=[pred(_rel_keep)],
    limitations=["`gh release create` and softprops/action-gh-release are modelled: they need the token, `contents: write` and the asset files; release notes are not generated."],
)


# ── 16. rollback workflow reads an input it does not declare ───────────────────────────────

ROLLBACK_WF = '''name: Rollback
on:
  workflow_dispatch:
    inputs:
      version:
        description: Version to roll production back to
        required: true
        default: latest
jobs:
  rollback:
    runs-on: ubuntu-latest
    steps:
      - uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.KUBE_CONFIG }}
      - run: |
          kubectl set image deployment/app app=registry.fixitlab.local/app:${{ github.event.inputs.tag }} -n production
          kubectl rollout status deployment/app -n production --timeout=60s
'''


def _rb_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "rollback.yml": ROLLBACK_WF})))
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    for tag, extra in (("2.5.1", {}), ("2.5.2", {}), ("2.6.0", {"crash": "panic: config key discount_rate is missing (new in 2.6.0)"})):
        cl.add_image(state, APP_IMAGE, tag, serves=["/health", "/orders"], port=8080, built_from=f"release-{tag}", **extra)
    cl.add_deployment(state, "production", "app", f"{APP_IMAGE}:2.5.2", replicas=2, probe="/health")
    state["ingress"]["orders.fixitlab.local"] = ["production", "app"]
    # 2.6.0 went out and is crash-looping: the cluster still serves 2.5.2 from the old ReplicaSet
    obj = kube.find(state, "production", "Deployment", "app")
    import copy
    new = copy.deepcopy(obj)
    new["spec"]["template"]["spec"]["containers"][0]["image"] = f"{APP_IMAGE}:2.6.0"
    kube.apply_object(state, new, "production")
    state["releases"] = [{"tag": t, "title": f"Release {t}", "sha": "", "by": "alice", "run_id": 0, "assets": [], "notes": True} for t in ("2.5.1", "2.5.2", "2.6.0")]
    cl.replay(state, [({"RELEASE_NOTES.md": "2.6.0: discounts\n"}, "release: 2.6.0")], run=False)
    tasks_ui(state, ["actions", "cluster", "code"], "actions")


def _rb_t1(p: P):
    text = p.file(WF + "rollback.yml") or ""
    if "github.event.inputs.tag" in text or "inputs.tag" in text:
        return False, "The workflow reads `inputs.tag`, but the only input it declares is `version`: the image tag expands to an empty string"
    if "inputs.version" not in text:
        return False, "The workflow does not use the version input"
    return True, ""


def _rb_t2(p: P):
    for r in p.s["runs"]:
        if r["path"] == WF + "rollback.yml" and r["event"] == "workflow_dispatch" and p.run_ok(r) and r.get("inputs", {}).get("version") == "2.5.2":
            return True, ""
    return False, "No successful manual run of the Rollback workflow with version 2.5.2 (the release before 2.6.0) exists yet"


def _rb_t3(p: P):
    o = p.obj("production", "Deployment", "app")
    if not o or not o["spec"]["template"]["spec"]["containers"][0]["image"].endswith(":2.5.2"):
        return False, "production/app is not on 2.5.2"
    st = p.status("production", "Deployment", "app")
    return st["health"] == "Healthy", f"production/app is {st['health']}: {st.get('reason', '')}"


def _rb_keep(p: P):
    if not _has_run(_steps(p, WF + "rollback.yml", "rollback"), "rollout status"):
        return False, "The rollout status gate was removed from the rollback workflow"
    if "workflow_dispatch" not in actions.triggers(p.workflow(WF + "rollback.yml") or {"on": {}}):
        return False, "The rollback workflow must stay a manual workflow"
    if p.audit("rollout_undo") or any(a.get("name") == "app" for a in p.audit("edit_live")):
        return False, "Production was changed by hand: the point of the lab is to use the rollback pipeline"
    return True, ""


LABS.register(
    "devops-ci-dispatch-input-rollback", title="Production is crash-looping on 2.6.0 and the rollback workflow cannot roll anything back",
    ticket="2.6.0 crash-loops (a new config key is missing) and the old pods are the only thing serving. The team wrote a rollback workflow for this but nobody has ever "
           "run it. Make sure it works, then use it to put production back on the release before 2.6.0.",
    setup=_rb_setup,
    tasks=[
        ("reads-input", "The workflow uses the input it declares", "Compare `github.event.inputs.<name>` in the step with the names under `workflow_dispatch.inputs`. The image tag came out empty.", pred(_rb_t1)),
        ("dispatched", "A manual run with version 2.5.2 succeeded", "Use Run workflow on the Rollback workflow and give the version. The Code tab lists the releases; 2.6.0 is the broken one.", pred(_rb_t2)),
        ("prod-restored", "production/app runs 2.5.2 and is Healthy", "After the run finishes, the Cluster tab should show the Deployment on 2.5.2 with every pod ready.", pred(_rb_t3)),
    ],
    constraints=[pred(_rb_keep)],
    limitations=["workflow_dispatch inputs are validated as GitHub does (required, choice options); a Deployment whose new template cannot start keeps its previous pods serving."],
)


# ── 17. environment deployment-branch policy ───────────────────────────────────────────────

CI_ENVPOL = '''name: Deploy
on:
  push:
    branches: [main, 'release/**']
env:
  IMAGE: registry.fixitlab.local/app
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ci-bot
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: ${{ env.IMAGE }}:${{ github.sha }}
  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment: production
    steps:
      - uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.KUBE_CONFIG }}
      - run: |
          kubectl set image deployment/app app=${{ env.IMAGE }}:${{ github.sha }} -n production
          kubectl rollout status deployment/app -n production --timeout=60s
'''
HOTFIX = "release/2.7"


def _envpol_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "deploy.yml": CI_ENVPOL})))
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    state["settings"]["environments"]["production"] = {"reviewers": ["lab-user", "bob"], "url": "https://orders.fixitlab.local", "branches": ["main"]}
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG, "environment:production")
    seed_app_cluster(state)
    state["repo"]["branches"][HOTFIX] = state["repo"]["branches"]["main"]
    cl.replay(state, [({"src/server.js": SERVER_JS + "// hotfix: guard against empty carts\n"}, "fix: guard against empty carts (hotfix)")], branch=HOTFIX)
    tasks_ui(state, ["actions", "settings", "cluster", "code"], "actions")


def _envpol_t1(p: P):
    pol = (p.s["settings"]["environments"].get("production") or {}).get("branches") or []
    from .cicd_runs import _filter_match
    if not pol:
        return False, "The production environment now allows every branch: a feature branch could deploy to production"
    if not _filter_match(pol, HOTFIX):
        return False, f"The production environment only allows {', '.join(pol)}: {HOTFIX} is not on the list"
    if not _filter_match(pol, "main"):
        return False, "main must stay allowed to deploy to production"
    if _filter_match(pol, "feature/x") or _filter_match(pol, "experiment/y"):
        return False, "The policy is too wide: arbitrary feature branches could deploy to production"
    return True, ""


def _envpol_t2(p: P):
    run = next((r for r in p.s["runs"] if r["path"] == WF + "deploy.yml" and r["branch"] == HOTFIX and r["sha"] == p.head(HOTFIX)), None)
    if run is None:
        return False, "No run exists for the hotfix branch head"
    deploy = p.job(run, "deploy")
    if deploy and deploy["conclusion"] == "failure" and "not allowed to deploy" in p.log_text(run):
        return False, "The newest run for the hotfix was rejected by the environment's branch policy: re-run it after fixing the policy"
    if deploy and deploy["status"] == "queued":
        return False, "The deploy job has not started"
    return True, ""


def _envpol_t3(p: P):
    o = p.obj("production", "Deployment", "app")
    if not o:
        return False, "Deployment app is missing"
    prof, _ = kube.image_profile(p.s, o["spec"]["template"]["spec"]["containers"][0]["image"])
    if prof is None or prof.get("built_from") != p.head(HOTFIX):
        return False, "production/app is not running the image built from the hotfix commit yet: approve the deployment"
    st = p.status("production", "Deployment", "app")
    return st["health"] == "Healthy", f"production/app is {st['health']}"


def _envpol_keep(p: P):
    env = p.s["settings"]["environments"].get("production") or {}
    if not env.get("reviewers"):
        return False, "The required reviewers of production were removed"
    return True, ""


LABS.register(
    "devops-ci-environment-branch-policy", title="The hotfix branch cannot deploy: 'Branch is not allowed to deploy to production'",
    ticket="The release/2.7 hotfix is merged on its branch and the Deploy workflow runs for it, but the deploy job is rejected by the production environment. "
           "Let hotfix branches deploy to production, keep it closed to everything else, and get the hotfix live.",
    setup=_envpol_setup,
    tasks=[
        ("policy", "Production allows main and release branches, and nothing wider",
         "Open Settings → Environments → production: it lists the branches that may deploy. A pattern such as `release/*` allows the family of release branches.", pred(_envpol_t1)),
        ("rerun", "The run for the hotfix head is no longer rejected by the policy",
         "A run is evaluated when it starts: re-run the rejected run from the Actions tab after the policy is fixed, then review the deployment.", pred(_envpol_t2)),
        ("hotfix-live", "production/app runs the hotfix image and is Healthy", "After the review the deploy job runs: check the Cluster tab.", pred(_envpol_t3)),
    ],
    constraints=[pred(_envpol_keep)],
    limitations=["Environment protection is modelled as required reviewers and a deployment-branch pattern list; wait timers and custom protection rules are not."],
)


# ── 18. shard count disagrees with the matrix: a regression hides in the shard that never runs ──

CI_SHARD = '''name: CI
on:
  push:
    branches: [main]
jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        shard: [1, 2]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm test -- --shard=${{ matrix.shard }}/3
'''
SUITE_SHARD = [
    {"name": "cart total is rounded", "file": "tests/cart.test.js", "covers": "src/cart.js", "expect": "calcCart"},
    {"name": "creates an order", "file": "tests/order.test.js"},
    {"name": "prices are rounded to cents", "file": "tests/pricing.test.js", "covers": "src/pricing.js", "expect": r"Math\.round", "why": "expected 24.99 but received 24.990000000000002"},
    {"name": "shipping is added", "file": "tests/shipping.test.js", "covers": "src/shipping.js", "expect": "calcShipping"},
    {"name": "dark mode toggles", "file": "tests/theme.test.js"},
    {"name": "websocket reconnects", "file": "tests/ws.test.js"},
]


def _shard_setup(state: dict) -> None:
    files = app_files({WF + "ci.yml": CI_SHARD, "src/cart.js": "function calcCart() {}\n", "src/pricing.js": "function total(items) {\n  return items.reduce((a, i) => a + i.price * i.qty, 0)\n}\n",
                       "src/shipping.js": "function calcShipping() {}\n"})
    for t in ("cart", "order", "pricing", "shipping", "theme", "ws"):
        files[f"tests/{t}.test.js"] = f"test('{t}', () => {{}})\n"
    state.clear()
    state.update(cl.new_world(files))
    state["suites"][""] = SUITE_SHARD
    cl.replay(state, [({"src/pricing.js": "function total(items) {\n  const sum = items.reduce((a, i) => a + i.price * i.qty, 0)\n  return sum\n}\n"}, "perf: drop the rounding pass in pricing"),
                      ({"src/theme.js": "const darkMode = true\n"}, "feat: dark mode toggle")])
    tasks_ui(state, ["actions", "code"], "actions")


def _shard_cfg(p: P) -> tuple[list, int | None]:
    job = _wf_job(p, WF + "ci.yml", "test")
    shards = ((job.get("strategy") or {}).get("matrix") or {}).get("shard") or []
    text = " ".join(str(s.get("run", "")) for s in job.get("steps") or [])
    m = re.search(r"--shard[= ](?:\$\{\{[^}]*\}\}|\S*)/(\d+)", text)
    return list(shards), int(m.group(1)) if m else None


def _shard_t1(p: P):
    shards, denom = _shard_cfg(p)
    if denom is None:
        return True, ""
    if denom != len(shards):
        return False, f"The matrix has {len(shards)} shard(s) but the test command splits the suite into {denom}: {denom - len(shards) if denom > len(shards) else len(shards) - denom} slice(s) never run or are undefined"
    return True, ""


def _shard_t2(p: P):
    run = _head_run(p, WF + "ci.yml")
    if run is None:
        return False, "No run has used the current commit of main yet"
    ran = (run.get("meta") or {}).get("tests_run") or []
    allf = sorted(t["file"] for t in SUITE_SHARD)
    if sorted(ran) != allf:
        missing = sorted(set(allf) - set(ran))
        dup = sorted({x for x in ran if ran.count(x) > 1})
        return False, "Not every test ran exactly once: " + (f"{missing[0]} never ran" if missing else f"{dup[0]} ran more than once")
    return True, ""


def _shard_t3(p: P):
    ok, why = _shard_t2(p)
    if not ok:
        return False, why
    run, why = _green_head(p, WF + "ci.yml", "CI workflow")
    if run is None:
        return False, why
    return True, ""


def _shard_keep(p: P):
    job = _wf_job(p, WF + "ci.yml", "test")
    if not _has_run(job.get("steps") or [], "npm test"):
        return False, "The test step was removed"
    cfg = p.file("jest.config.json") or ""
    if "testPathIgnorePatterns" in cfg:
        return False, "Tests were excluded from the run"
    if len([f for f in p.files() if f.startswith("tests/")]) < 6:
        return False, "A test file was deleted"
    return True, ""


LABS.register(
    "devops-ci-test-shard-count-mismatch", title="CI is green but two test files never run, and one of them is failing",
    ticket="CI split its tests into shards to go faster, and has been green ever since. QA reports that rounding in prices is broken in production. The suite has six "
           "test files; make sure every one of them runs exactly once, then deal with whatever that reveals.",
    setup=_shard_setup,
    tasks=[
        ("shards-agree", "The shard count in the test command equals the number of shards in the matrix",
         "`--shard=<n>/<total>` splits the sorted test files into `total` slices and runs slice `n`. How many values does the matrix give `n`?", pred(_shard_t1)),
        ("all-tests-ran", "Every test file ran exactly once in the latest run",
         "Read the log of each shard: it lists the files it ran. Together they must be all six, with none twice.", pred(_shard_t2)),
        ("green", "The run is green with every test running",
         "Once the missing slice runs, a test fails: that is the regression CI was hiding. Read it and fix the code, not the test.", pred(_shard_t3)),
    ],
    constraints=[pred(_shard_keep)],
    limitations=["Sharding assigns the sorted test files to shards round-robin; Jest balances by timing and size. Test outcomes come from fixtures (a pattern expected in a source file); no code runs."],
)
