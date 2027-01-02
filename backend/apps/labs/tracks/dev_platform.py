"""Docker, Grafana, Java, OpenTelemetry, shell and service-mesh topic labs."""
from __future__ import annotations

import json
import re
from types import SimpleNamespace

from apps.labs.provisioner.simulation import tech_cli_jq as J
from apps.labs.provisioner.simulation.lw_core import lx

from .dev_common import W, check, code, dumps, load, runs, text, wr
from .devkit import command_fail, dlab, ok, put

# ------------------------------------------------------------------------------------------------ Docker: BuildKit secret mount

_DF_ARG = """# syntax=docker/dockerfile:1
FROM node:22-slim
WORKDIR /app
ARG NPM_TOKEN
RUN echo "//npm.company.internal/:_authToken=$NPM_TOKEN" > .npmrc && npm ci && rm .npmrc
COPY . .
CMD ["node", "server.js"]
"""
_DF_SECRET = """# syntax=docker/dockerfile:1
FROM node:22-slim
WORKDIR /app
RUN --mount=type=secret,id=npmrc,target=/app/.npmrc npm ci
COPY . .
CMD ["node", "server.js"]
"""
_DOCKER_LIMITS = "Docker is modelled for this ticket: the command reads these files and reports what that build or run would do; no image is built and no container starts."


def _image_of(state) -> dict:
    runs_ = [r for r in runs(state) if r[0] == "build"]
    return runs_[-1][1] if runs_ else {}


def docker_secret(state, args):
    if args[:1] == ["history"]:
        img = _image_of(state)
        if not img:
            return command_fail("Error: No such image: orders-web:2.0", 1)
        return ok("\n".join(img["history"]))
    if args[:1] != ["build"]:
        return command_fail("usage: docker build [--secret id=npmrc,src=.npmrc] [--build-arg K=V] -t orders-web:2.0 .  |  docker history orders-web:2.0")
    line = " ".join(args)
    df = code(state, "Dockerfile")
    mounted = "--mount=type=secret,id=npmrc" in df
    given = bool(re.search(r"--secret[ =]id=npmrc,src=\S*\.npmrc", line))
    if mounted and not given:
        return command_fail("ERROR: failed to solve: npm ci: E401 authentication required (the secret npmrc was not passed to the build)", 1)
    if not mounted and "--build-arg" not in line:
        return command_fail("ERROR: failed to solve: npm ci: E401 authentication required", 1)
    history = [f"RUN {x[4:]}" for x in df.splitlines() if x.startswith("RUN ")]
    token = re.search(r"NPM_TOKEN=(\S+)", line)
    if token and "ARG NPM_TOKEN" in df:
        history = [f"|1 NPM_TOKEN={token[1]} /bin/sh -c #(run) {h[4:]}" for h in history]
    runs(state).append(["build", {"history": history, "mounted": mounted and given, "leak": any("NPM_TOKEN=" in h for h in history)}])
    return ok("[+] Building 12.4s (9/9) FINISHED\n => => naming to docker.io/library/orders-web:2.0")


dlab("docker", "docker-buildkit-secret-mount", "medium", "The Registry Token Can Be Read From the Image History",
     ticket="A scan of orders-web found the private npm token in the published image's history.",
     symptom="The token is passed as a build argument, which the image records.",
     files={"Dockerfile": _DF_ARG, ".npmrc": "//npm.company.internal/:_authToken=npm_lab_7Qd2  # SIMULATED-CREDENTIAL\n", "server.js": "// orders web\n"},
     editable=("Dockerfile",), tools={"docker": docker_secret},
     tasks=[("The Dockerfile mounts the token as a BuildKit secret, with no token ARG", lambda s: check("--mount=type=secret,id=npmrc" in code(s, "Dockerfile") and "NPM_TOKEN" not in code(s, "Dockerfile"), "the Dockerfile still takes the token as an argument")),
            ("The image is built with the secret", lambda s: check(_image_of(s).get("mounted"), "build with --secret id=npmrc,src=.npmrc")),
            ("The history of the built image holds no token", lambda s: check(_image_of(s) and not _image_of(s).get("leak"), "no clean image has been built yet"))],
     fix=[wr("Dockerfile", _DF_SECRET), "cd /root/work", "docker build --secret id=npmrc,src=.npmrc -t orders-web:2.0 .", "docker history orders-web:2.0"],
     partial=[[wr("Dockerfile", _DF_SECRET)]],
     hints=["Build once with --build-arg and read `docker history orders-web:2.0`.", "ARG values are kept in the image metadata, even if the file they wrote is removed.",
            "RUN --mount=type=secret,id=npmrc makes a file available during one step only.",
            "Use RUN --mount=type=secret,id=npmrc,target=/app/.npmrc npm ci, then build with --secret id=npmrc,src=.npmrc."],
     learn=["Why build arguments leak", "BuildKit secret mounts"], change="", limits=_DOCKER_LIMITS)

# ------------------------------------------------------------------------------------------------ Docker: registry mirror

_DAEMON_BAD = '{\n  "registry-mirrors": ["http://mirror.company.internal:5000"],\n  "insecure-registries": []\n}\n'
_DAEMON_GOOD = '{\n  "registry-mirrors": ["https://mirror.company.internal"],\n  "insecure-registries": []\n}\n'


def _daemon(state) -> dict:
    try:
        return json.loads(text(state, "daemon.json"))
    except ValueError:
        return {}


def docker_mirror(state, args):
    if args == ["config", "validate"]:
        return ok("configuration OK") if _daemon(state) else command_fail("unable to configure the Docker daemon: invalid character in daemon.json")
    if args[:1] != ["pull"]:
        return command_fail("usage: docker config validate  |  docker pull IMAGE")
    mirrors = _daemon(state).get("registry-mirrors") or []
    if "https://mirror.company.internal" in mirrors:
        runs(state).append(["pull", args[-1]])
        return ok(f"{args[-1]}: pulled through mirror.company.internal")
    if any(m.startswith("http://") for m in mirrors):
        return command_fail('Error response from daemon: Get "http://mirror.company.internal:5000/v2/": dial tcp: connect: connection refused', 1)
    return command_fail("toomanyrequests: You have reached your unauthenticated pull rate limit (no mirror was used)", 1)


dlab("docker", "docker-registry-mirror-pull", "easy", "CI Runners Hit the Public Registry's Pull Limit",
     ticket="Builds on ci-runner-01 fail with pull errors. The company mirror answers only over HTTPS at mirror.company.internal.",
     symptom="The staged daemon.json points at the mirror's old plain-HTTP port.",
     files={"daemon.json": _DAEMON_BAD, "mirror-notice.txt": "The mirror moved to https://mirror.company.internal (port 443). Port 5000 is closed. Do not add insecure registries.\n"},
     editable=("daemon.json",), tools={"docker": docker_mirror},
     tasks=[("daemon.json names the HTTPS mirror and stays valid", lambda s: check("https://mirror.company.internal" in (_daemon(s).get("registry-mirrors") or []), "the HTTPS mirror is not configured")),
            ("No registry is trusted without TLS", lambda s: check(_daemon(s) and not _daemon(s).get("insecure-registries"), "remove insecure-registries entries")),
            ("An image has been pulled through the mirror", lambda s: check(any(r[0] == "pull" for r in runs(s)), "pull an image to confirm"))],
     fix=[wr("daemon.json", _DAEMON_GOOD), "docker config validate", "docker pull python:3.12-slim"],
     partial=[[wr("daemon.json", _DAEMON_GOOD)]],
     hints=["`docker pull python:3.12-slim` shows the error.", "mirror-notice.txt says where the mirror is now.",
            "Change registry-mirrors; do not weaken TLS.", "Set registry-mirrors to [\"https://mirror.company.internal\"], then pull."],
     learn=["Registry mirrors in daemon.json", "Why insecure registries are a poor fix"], change="config", limits=_DOCKER_LIMITS)

# ------------------------------------------------------------------------------------------------ Docker: compose watch

_COMPOSE_BAD = """services:
  web:
    build: .
    develop:
      watch:
        - action: rebuild
          path: .
"""
_COMPOSE_GOOD = """services:
  web:
    build: .
    develop:
      watch:
        - action: sync
          path: ./src
          target: /app/src
        - action: rebuild
          path: package.json
"""
_CHANGES = "src/routes/orders.js\nsrc/views/cart.ejs\npackage.json\nREADME.md\n"


def _watch_plan(state) -> dict:
    doc = load(state, "compose.yaml")
    try:
        rules = doc["services"]["web"]["develop"]["watch"]
        plan = {}
        for path in text(state, "changes.txt").split():
            plan[path] = "ignore"
            for r in rules:
                root = str(r.get("path", "")).removeprefix("./").rstrip("/")
                if root in ("", ".") or path == root or path.startswith(root + "/"):
                    plan[path] = r.get("action") if r.get("action") != "sync" or r.get("target") else "error"
                    break
        return plan
    except (KeyError, TypeError, AttributeError):
        return {}


def docker_watch(state, args):
    if args != ["compose", "watch", "--dry-run"]:
        return command_fail("usage: docker compose watch --dry-run")
    plan = _watch_plan(state)
    return ok("\n".join(f"{p}: {a}" for p, a in plan.items())) if plan else command_fail("compose.yaml: services.web.develop.watch is not usable")


def _plan_is(paths, action):
    return lambda s: check(all(_watch_plan(s).get(p) == action for p in paths), f"{', '.join(paths)} should be: {action}")


dlab("docker", "docker-compose-watch-sync", "easy", "Every Saved File Rebuilds the Web Image",
     ticket="Developers of orders-web wait two minutes after each edit with `docker compose watch`.",
     symptom="One rule rebuilds the image for any change in the project, including the README.",
     files={"changes.txt": _CHANGES, "compose.yaml": _COMPOSE_BAD}, editable=("compose.yaml",), tools={"docker": docker_watch},
     tasks=[("Source edits are synced into the container", _plan_is(("src/routes/orders.js", "src/views/cart.ejs"), "sync")),
            ("A dependency change rebuilds the image", _plan_is(("package.json",), "rebuild")),
            ("Documentation changes do nothing", _plan_is(("README.md",), "ignore"))],
     fix=[wr("compose.yaml", _COMPOSE_GOOD), "cd /root/work", "docker compose watch --dry-run"],
     partial=[["sed -i 's/path: \\./path: package.json/' /root/work/compose.yaml"]],
     hints=["`docker compose watch --dry-run` shows what each changed file triggers.", "watch has the actions sync and rebuild. Decide which changed paths need only a copy and which need a new image.",
            "Sync copies files into the running container; rebuild is for what is baked into the image.",
            "Add action: sync, path: ./src, target: /app/src and limit rebuild to package.json."],
     learn=["develop.watch actions", "What needs a rebuild"], change="", limits=_DOCKER_LIMITS + " The dry run lists the action per changed file of changes.txt.")

# ------------------------------------------------------------------------------------------------ Docker: distroless runtime

_DIST_BAD = """FROM golang:1.23 AS build
WORKDIR /src
COPY . .
RUN go build -o /out/priceapi .
FROM golang:1.23
COPY --from=build /out/priceapi /priceapi
CMD /priceapi --port 8080
"""
_DIST_GOOD = """FROM golang:1.23 AS build
WORKDIR /src
COPY . .
RUN CGO_ENABLED=0 go build -o /out/priceapi .
FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/priceapi /priceapi
USER nonroot:nonroot
CMD ["/priceapi", "--port", "8080"]
"""


def _final_stage(state) -> list:
    rows = [x.strip() for x in code(state, "Dockerfile").splitlines() if x.strip()]
    froms = [i for i, x in enumerate(rows) if x.upper().startswith("FROM ")]
    return rows[froms[-1]:] if froms else []


def _run_result(state) -> str:
    stage = _final_stage(state)
    if not stage or "distroless" not in stage[0]:
        return "shell"
    cmd = next((x for x in stage if x.startswith(("CMD", "ENTRYPOINT"))), "")
    if not cmd.split(maxsplit=1)[-1].startswith("["):
        return "exec /bin/sh: no such file or directory"
    if "CGO_ENABLED=0" not in code(state, "Dockerfile"):
        return "exec /priceapi: no such file or directory (dynamically linked binary, no C library in the image)"
    return "ok"


def docker_distroless(state, args):
    if args[:1] != ["run"]:
        return command_fail("usage: docker run --rm priceapi:1.0   (builds the image from ./Dockerfile first)")
    result = _run_result(state)
    if result == "shell":
        return ok("priceapi listening on :8080   (image 861 MB: full toolchain, shell and package manager included)")
    return ok("priceapi listening on :8080   (image 9 MB, user nonroot)") if result == "ok" else command_fail(result, 127)


dlab("docker", "docker-distroless-runtime", "hard", "The Price API Image Ships a Compiler and a Shell to Production",
     ticket="Security rejected priceapi: the runtime image is the Go toolchain image and runs as root.",
     symptom="The final stage reuses the build image and starts the program through a shell.",
     files={"Dockerfile": _DIST_BAD, "main.go": "package main // price API\n"}, editable=("Dockerfile",), tools={"docker": docker_distroless},
     tasks=[("The runtime stage is a distroless image", lambda s: check(_final_stage(s) and "distroless" in _final_stage(s)[0], "the last stage still has a full operating system")),
            ("The container starts", lambda s: check(_run_result(s) == "ok", "docker run fails: " + _run_result(s))),
            ("It runs as a non-root user", lambda s: check(any(x.startswith("USER ") and "root" != x.split()[1].split(":")[0] for x in _final_stage(s)), "no non-root USER in the runtime stage"))],
     fix=[wr("Dockerfile", _DIST_GOOD), "cd /root/work", "docker run --rm priceapi:1.0"],
     partial=[["sed -i 's#^FROM golang:1.23$#FROM gcr.io/distroless/static-debian12:nonroot#' /root/work/Dockerfile"]],
     hints=["`docker run --rm priceapi:1.0` shows size and contents today.", "A distroless image has no shell and no package manager.",
            "Without a shell CMD must be in exec (JSON) form, and the binary must be static.",
            "CGO_ENABLED=0 in the build stage; FROM gcr.io/distroless/static-debian12:nonroot; USER nonroot:nonroot; CMD [\"/priceapi\", \"--port\", \"8080\"]."],
     learn=["Multi-stage builds with distroless", "Exec form and static linking"], change="", limits=_DOCKER_LIMITS)

# ------------------------------------------------------------------------------------------------ Docker: Scout and SBOM

_SCOUT_DF = "FROM python:3.12.1-slim-bullseye\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\nCOPY app.py .\nCMD [\"python\", \"app.py\"]\n"
_ADVISORIES = {"python:3.12.1-slim-bullseye": [("CRITICAL", "openssl", "1.1.1n")], "jinja2==3.1.2": [("HIGH", "jinja2", "3.1.4")]}


def _findings(state) -> list:
    df, reqs = code(state, "Dockerfile"), code(state, "requirements.txt").split()
    base = next((x.split()[1] for x in df.splitlines() if x.startswith("FROM ")), "")
    return _ADVISORIES.get(base, []) + [f for r in reqs for f in _ADVISORIES.get(r, [])]


def docker_scout(state, args):
    if args[:2] == ["scout", "cves"]:
        rows = _findings(state)
        return ok("\n".join(f"{sev:<9}{pkg}  fixed in {fixed}" for sev, pkg, fixed in rows) or "No vulnerable packages detected")
    if args[:1] == ["build"] and "--sbom=true" in args:
        reqs = code(state, "requirements.txt").split()
        put(state, f"{W}/sbom.cdx.json", dumps({"bomFormat": "CycloneDX", "components": [dict(zip(("name", "version"), r.split("=="), strict=False)) for r in reqs]}))
        runs(state).append(["sbom", reqs])
        return ok("=> exporting attestation manifest (sbom)\n=> written: sbom.cdx.json")
    return command_fail("usage: docker scout cves shop/report:1.4  |  docker build --sbom=true -t shop/report:1.4 .")


def _sbom_current(state):
    got = [r for r in runs(state) if r[0] == "sbom"]
    return check(got and got[-1][1] == code(state, "requirements.txt").split() and "jinja2==3.1.4" in got[-1][1], "no SBOM has been built from the fixed requirements")


dlab("docker", "docker-sbom-scout-triage", "medium", "The Release Gate Blocks shop/report for Known Vulnerabilities",
     ticket="shop/report:1.4 may not ship: the gate wants no critical or high findings and an SBOM with the image.",
     symptom="The base image and one pinned library have published fixes, and no SBOM is produced.",
     files={"Dockerfile": _SCOUT_DF, "requirements.txt": "flask==3.0.3\njinja2==3.1.2\n", "app.py": "# report service\n",
            "approved-bases.txt": "python:3.12.8-slim-bookworm\n"},
     editable=("Dockerfile", "requirements.txt"), tools={"docker": docker_scout},
     tasks=[("The base image is the approved, fixed one", lambda s: check("FROM python:3.12.8-slim-bookworm" in code(s, "Dockerfile"), "the base is not the approved image")),
            ("Scout reports no critical or high finding", lambda s: check(not _findings(s) and "flask==" in code(s, "requirements.txt"), "findings remain: docker scout cves shop/report:1.4")),
            ("The image is built with an SBOM of what it holds", _sbom_current)],
     fix=["cd /root/work", "sed -i 's/^FROM .*/FROM python:3.12.8-slim-bookworm/' Dockerfile", "sed -i 's/jinja2==3.1.2/jinja2==3.1.4/' requirements.txt",
          "docker scout cves shop/report:1.4", "docker build --sbom=true -t shop/report:1.4 ."],
     partial=[["cd /root/work", "sed -i 's/jinja2==3.1.2/jinja2==3.1.4/' requirements.txt", "docker build --sbom=true -t shop/report:1.4 ."]],
     hints=["`docker scout cves shop/report:1.4` lists what is vulnerable and where it is fixed.", "approved-bases.txt lists the base images you may use.",
            "One finding comes from the base image, one from requirements.txt.",
            "Use python:3.12.8-slim-bookworm, jinja2==3.1.4, then docker build --sbom=true."],
     learn=["Reading a Scout report", "Shipping an SBOM"], change="", limits=_DOCKER_LIMITS + " The advisory list is invented for the lab.")

# ------------------------------------------------------------------------------------------------ Docker: cosign

_POLICY_BAD = "image: analytics:3.0\nverify_signature: false\nkey: \"\"\n"
_POLICY_GOOD = "image: analytics:3.0\nverify_signature: true\nkey: cosign.pub\n"


def _team_signed(state) -> bool:
    m = re.search(r"-----BEGIN PUBLIC KEY-----\n(\S+)\n", text(state, "cosign.pub"))
    sigs = lx(state).get("tech_cli", {}).get("cosign", {}).get("analytics:3.0", {}).get("sigs", [])
    return bool(m and m[1] in sigs)


def _policy_on(state):
    p = load(state, "deploy-policy.yaml")
    return check(p.get("verify_signature") is True and p.get("key") == "cosign.pub" and p.get("image") == "analytics:3.0", "the deploy policy does not require a signature checked with cosign.pub")


dlab("docker", "docker-cosign-verify-deploy", "medium", "An Image Signed by an Unknown Builder Can Be Deployed",
     ticket="analytics:3.0 carries a signature nobody recognises, and the deploy policy does not check signatures at all.",
     symptom="No company key signed the image and verification is switched off.",
     files={"deploy-policy.yaml": _POLICY_BAD, "release-note.txt": "analytics:3.0 was rebuilt and reviewed by the data team today; sign it with the team key.\n"},
     editable=("deploy-policy.yaml",), tools={},
     tasks=[("A team key pair exists and analytics:3.0 is signed with it", lambda s: check(_team_signed(s), "no signature from your key: cosign generate-key-pair, then cosign sign --key cosign.key analytics:3.0")),
            ("The deploy policy requires verification with cosign.pub", _policy_on),
            ("The private key stays out of the policy", lambda s: check("cosign.key" not in text(s, "deploy-policy.yaml") and load(s, "deploy-policy.yaml").get("verify_signature") is True, "the policy must name the public key only"))],
     fix=["cd /root/work", "cosign generate-key-pair", "cosign sign --key cosign.key analytics:3.0", "cosign verify --key cosign.pub analytics:3.0",
          wr("deploy-policy.yaml", _POLICY_GOOD)],
     partial=[[wr("deploy-policy.yaml", _POLICY_GOOD)]],
     hints=["`cosign tree analytics:3.0` shows what is attached to the image today.", "You need your own key pair: `cosign generate-key-pair`.",
            "Sign with the private key, verify and enforce with the public key.",
            "cosign sign --key cosign.key analytics:3.0; set verify_signature: true and key: cosign.pub."],
     learn=["Signing and verifying images with cosign", "Enforcing signatures at deploy time"],
     change="config", limits="cosign is modelled over the lab registry; keys and signatures are identifiers, not cryptography.")

# ------------------------------------------------------------------------------------------------ Docker: writable layer

_OVL_BAD = "services:\n  api:\n    image: shop/api:2.3\n    environment:\n      CACHE_DIR: /var/cache/api\n"
_OVL_GOOD = ("services:\n  api:\n    image: shop/api:2.3\n    environment:\n      CACHE_DIR: /var/cache/api\n    volumes:\n"
             "      - api-cache:/var/cache/api\nvolumes:\n  api-cache:\n")


def _cache_mounted(state) -> bool:
    doc = load(state, "compose.yaml")
    try:
        api = doc["services"]["api"]
        named = any(str(v).split(":")[1:2] == ["/var/cache/api"] and str(v).split(":")[0] in (doc.get("volumes") or {}) for v in api.get("volumes") or [])
        tmp = any(str(v).startswith("/var/cache/api:size=") or str(v) == "/var/cache/api" for v in api.get("tmpfs") or [])
        return named or tmp
    except (KeyError, TypeError, AttributeError):
        return False


def _recreated(state) -> bool:
    return any(r[0] == "up" and r[1] for r in runs(state))


def docker_overlay(state, args):
    if args[:2] == ["ps", "-s"]:
        size = "12kB" if _recreated(state) else "38.4GB"
        return ok(f"NAMES   IMAGE          SIZE\napi-1   shop/api:2.3   {size} (virtual 210MB)")
    if args[:1] == ["diff"]:
        return ok("C /var/cache/api\nA /var/cache/api/render-000001.bin\nA /var/cache/api/render-000002.bin" if not _recreated(state) else "")
    if args[:3] == ["compose", "up", "-d"]:
        runs(state).append(["up", _cache_mounted(state)])
        return ok("Container api-1  Recreated\nContainer api-1  Started")
    return command_fail("usage: docker ps -s  |  docker diff api-1  |  docker compose up -d")


dlab("docker", "docker-overlay2-writable-layer", "easy", "A Container's Writable Layer Is Filling /var/lib/docker",
     ticket="app-prod-01 reports /var/lib/docker/overlay2 at 91% full.",
     symptom="The API writes its render cache inside the container, into its overlay2 writable layer.",
     files={"compose.yaml": _OVL_BAD, "notes.txt": "The render cache can be rebuilt at any time; it must survive a container restart.\n"},
     editable=("compose.yaml",), tools={"docker": docker_overlay},
     tasks=[("The cache directory is a named volume", lambda s: check(_cache_mounted(s) and (load(s, "compose.yaml").get("volumes") or {}), "nothing named is mounted at /var/cache/api, or it would not survive a restart")),
            ("The service is recreated with the mount", lambda s: check(_recreated(s), "run docker compose up -d after the change"))],
     fix=[wr("compose.yaml", _OVL_GOOD), "cd /root/work", "docker compose up -d", "docker ps -s"],
     partial=[[wr("compose.yaml", _OVL_GOOD)], ["cd /root/work", "docker compose up -d"]],
     hints=["`docker ps -s` and `docker diff api-1` show what is growing.", "Files written in a container live in its overlay2 upper directory.",
            "notes.txt says the cache must survive a restart, so tmpfs is not enough.",
            "Mount a named volume at /var/cache/api, declare it, and run docker compose up -d."],
     learn=["The overlay2 writable layer", "Volumes for data a container writes"], change="config", limits=_DOCKER_LIMITS)

# ------------------------------------------------------------------------------------------------ Grafana: Tempo

_DS_BAD = """apiVersion: 1
datasources:
  - name: Loki
    type: loki
    uid: loki-main
    url: http://loki.mon:3100
  - name: Tempo
    type: tempo
    uid: tempo-main
    url: http://tempo.mon:3100
    jsonData: {}
"""
_DS_GOOD = """apiVersion: 1
datasources:
  - name: Loki
    type: loki
    uid: loki-main
    url: http://loki.mon:3100
  - name: Tempo
    type: tempo
    uid: tempo-main
    url: http://tempo.mon:3200
    jsonData:
      tracesToLogsV2:
        datasourceUid: loki-main
        tags: [{key: service.name, value: service}]
        filterByTraceID: true
"""


def _tempo(state) -> dict:
    doc = load(state, "datasources.yaml")
    return next((d for d in doc.get("datasources", []) if d.get("type") == "tempo"), {}) if isinstance(doc, dict) else {}


def _tempo_up(state) -> bool:
    return _tempo(state).get("url") == "http://tempo.mon:3200"


def _logs_link(state) -> bool:
    t = (_tempo(state).get("jsonData") or {}).get("tracesToLogsV2") or {}
    return t.get("datasourceUid") == "loki-main" and t.get("filterByTraceID") is True and any(x.get("key") == "service.name" and x.get("value") == "service" for x in t.get("tags") or [] if isinstance(x, dict))


def grafana_tempo(state, args):
    if args[:2] == ["test", "Tempo"]:
        return ok("Data source is working") if _tempo_up(state) else command_fail("Tempo: failed to connect: dial tcp tempo.mon:3100: connection refused")
    if args[:1] == ["trace"]:
        if not _tempo_up(state):
            return command_fail("Query error: Tempo data source is not reachable")
        link = 'Logs for this span: {service="checkout"} |= "4bf92f35"' if _logs_link(state) else "(no log link on spans)"
        return ok(f"trace 4bf92f35  checkout POST /orders 2.31s\n  payment.authorize 2.05s\n{link}")
    return command_fail("usage: grafana-ctl test Tempo  |  grafana-ctl trace 4bf92f35")


dlab("grafana", "graf-tempo-trace-to-logs", "medium", "Slow Traces Cannot Be Followed to Their Logs",
     ticket="On-call cannot get from a slow checkout trace to its log lines. Tempo serves its HTTP API on port 3200.",
     symptom="The Tempo data source does not connect and has no trace-to-logs settings.",
     files={"datasources.yaml": _DS_BAD, "collector-notes.txt": "Spans carry service.name; Loki streams carry the label service. Log lines include the trace id.\n"},
     editable=("datasources.yaml",), tools={"grafana-ctl": grafana_tempo},
     tasks=[("The Tempo data source connects", lambda s: check(_tempo_up(s), "Save & test still fails")),
            ("Spans link to Loki, matched by service and trace id", lambda s: check(_logs_link(s), "tracesToLogsV2 is missing or does not map service.name to service"))],
     fix=[wr("datasources.yaml", _DS_GOOD), "grafana-ctl test Tempo", "grafana-ctl trace 4bf92f35"],
     partial=[["sed -i 's#tempo.mon:3100#tempo.mon:3200#' /root/work/datasources.yaml"]],
     hints=["`grafana-ctl test Tempo` shows why the data source fails.", "Port 3100 belongs to Loki. Check which port each data source address is really pointing at.",
            "The trace-to-logs link is configured under jsonData.tracesToLogsV2 of the Tempo data source.",
            "datasourceUid: loki-main, tags: service.name to service, filterByTraceID: true, url port 3200."],
     learn=["Provisioning a Tempo data source", "Trace to logs correlation"],
     change="config", limits="Grafana is modelled for this ticket: grafana-ctl stands for Save & test and the trace view of the provisioned data sources.")

# ------------------------------------------------------------------------------------------------ Grafana: transformations

_PANEL_BAD = '{"title": "Hosts", "queries": ["cpu", "owner"], "transformations": []}\n'
_PANEL_GOOD = ('{"title": "Hosts", "queries": ["cpu", "owner"], "transformations": [{"id": "joinByField", "options": {"byField": "host"}}, '
               '{"id": "organize", "options": {"renameByName": {"cpu_pct": "CPU %"}, "excludeByName": {"job": true}}}, '
               '{"id": "sortBy", "options": {"field": "CPU %", "desc": true}}]}\n')
_FRAMES = dumps({"cpu": [{"host": "web-prod-01", "cpu_pct": 41, "job": "node"}, {"host": "db-prod-01", "cpu_pct": 93, "job": "node"}],
                 "owner": [{"host": "db-prod-01", "team": "data"}, {"host": "web-prod-01", "team": "web"}]})


def _table(state) -> list:
    panel, frames = load(state, "panel.json"), load(state, "frames.json")
    try:
        rows = [dict(r) for q in panel["queries"] for r in frames[q]]
        for t in panel.get("transformations") or []:
            o = t.get("options") or {}
            if t.get("id") == "joinByField":
                joined: dict = {}
                for r in rows:
                    joined.setdefault(r[o["byField"]], {}).update(r)
                rows = list(joined.values())
            elif t.get("id") == "organize":
                rows = [{(o.get("renameByName") or {}).get(k, k): v for k, v in r.items() if not (o.get("excludeByName") or {}).get(k)} for r in rows]
            elif t.get("id") == "sortBy":
                rows.sort(key=lambda r: r.get(o.get("field"), 0), reverse=bool(o.get("desc")))
        return rows
    except (KeyError, TypeError, AttributeError):
        return []


def grafana_panel(state, args):
    if args[:2] != ["panel", "render"]:
        return command_fail("usage: grafana-ctl panel render")
    rows = _table(state)
    if not rows:
        return command_fail("Transformation error: check the panel JSON")
    cols = list(dict.fromkeys(k for r in rows for k in r))
    return ok("\n".join([" | ".join(cols)] + [" | ".join(str(r.get(c, "-")) for c in cols) for r in rows]))


dlab("grafana", "graf-transformations-join", "medium", "The Host Table Shows Two Half-Empty Rows per Server",
     ticket="The operations table should show one row per host with its CPU and owning team.",
     symptom="Two queries are stacked instead of joined, with raw column names and no order.",
     files={"frames.json": _FRAMES, "panel.json": _PANEL_BAD}, editable=("panel.json",), tools={"grafana-ctl": grafana_panel},
     tasks=[("One row per host, joined on host", lambda s: check(len(_table(s)) == 2 and all("team" in r and ("cpu_pct" in r or "CPU %" in r) for r in _table(s)), "rows are not joined")),
            ("The CPU column is called CPU % and job is hidden", lambda s: check(_table(s) and all("CPU %" in r and "job" not in r for r in _table(s)), "rename cpu_pct and hide job")),
            ("The busiest host is first", lambda s: check(_table(s) and len(_table(s)) == 2 and _table(s)[0].get("CPU %") == 93, "sort by CPU % descending"))],
     fix=[wr("panel.json", _PANEL_GOOD.rstrip()), "grafana-ctl panel render"],
     partial=[[wr("panel.json", '{"title": "Hosts", "queries": ["cpu", "owner"], "transformations": [{"id": "joinByField", "options": {"byField": "host"}}]}')]],
     hints=["`grafana-ctl panel render` shows the table as it is.", "Transformations run in order on the query results.",
            "joinByField, organize and sortBy are the three you need.",
            "joinByField on host; organize renaming cpu_pct to CPU % and excluding job; sortBy CPU % with desc true."],
     learn=["Join, organize and sort transformations"], change="", limits="Only the joinByField, organize and sortBy transformations are modelled, on fixed query results.")

# ------------------------------------------------------------------------------------------------ Java: virtual threads

_JAVA_BAD = """public class QuoteClient {
    private final HttpCalls http;

    public QuoteClient(HttpCalls http) { this.http = http; }

    public synchronized String quote(String sku) {
        return http.get("/quote/" + sku);   // blocks about 200 ms
    }
}
"""
_JAVA_GOOD = """public class QuoteClient {
    private final HttpCalls http;

    public QuoteClient(HttpCalls http) { this.http = http; }

    public String quote(String sku) {
        return http.get("/quote/" + sku);   // blocks about 200 ms
    }
}
"""
_PROPS = "spring.threads.virtual.enabled=false\nserver.tomcat.threads.max=200\n"


def _virtual(state) -> bool:
    return "spring.threads.virtual.enabled=true" in code(state, "application.properties").split()


def _pinned(state) -> bool:
    src = re.sub(r"//.*", "", text(state, "QuoteClient.java"))
    return bool(re.search(r"\bsynchronized\b", src))


def java_load(state, args):
    if not _virtual(state):
        return command_fail("2000 concurrent requests: 1000 req/s, p99 2.1s (200 platform threads, all waiting on quote())")
    if _pinned(state):
        return command_fail("2000 concurrent requests: 38 req/s, p99 51s (virtual threads pinned to 8 carrier threads)")
    return ok("2000 concurrent requests: 9800 req/s, p99 230ms")


def java_jcmd(state, args):
    if not _virtual(state) or not _pinned(state):
        return ok("no pinned virtual threads recorded")
    return ok("jdk.VirtualThreadPinned { duration = 201 ms\n  stackTrace = [ QuoteClient.quote(String) line: 7 <== monitors:1 ]\n}")


def _quote_intact(state):
    src = text(state, "QuoteClient.java")
    return 'http.get("/quote/" + sku)' in src and "class QuoteClient" in src


dlab("java", "java-virtual-thread-pinning", "hard", "Virtual Threads Made the Quote Service Slower",
     ticket="quote-service on api-prod-01 runs Java 21. It must handle 2000 concurrent requests; each calls a 200 ms backend.",
     symptom="With platform threads the pool is exhausted; the first try with virtual threads stalled on eight carriers.",
     files={"QuoteClient.java": _JAVA_BAD, "application.properties": _PROPS, "runtime.txt": "openjdk 21.0.4, 8 CPUs\n"},
     editable=("QuoteClient.java", "application.properties"), tools={"load-test": java_load, "jcmd": java_jcmd},
     tasks=[("Requests are served by virtual threads", lambda s: check(_virtual(s), "spring.threads.virtual.enabled is not true")),
            ("No virtual thread is pinned while it blocks", lambda s: check(_quote_intact(s) and not _pinned(s), "quote() still blocks inside a monitor")),
            ("The load test holds the latency target", lambda s: check(_virtual(s) and not _pinned(s) and _quote_intact(s), "run load-test and check the figures"))],
     fix=["sed -i 's/virtual.enabled=false/virtual.enabled=true/' /root/work/application.properties", "jcmd 4121 JFR.dump",
          "sed -i 's/public synchronized String/public String/' /root/work/QuoteClient.java", "load-test"],
     partial=[["sed -i 's/virtual.enabled=false/virtual.enabled=true/' /root/work/application.properties"]],
     hints=["Enable virtual threads, run `load-test`, then `jcmd 4121 JFR.dump`.", "A virtual thread that blocks inside synchronized cannot leave its carrier in Java 21.",
            "The method guards nothing shared: HttpCalls is thread safe.", "Set spring.threads.virtual.enabled=true and remove synchronized from quote()."],
     learn=["Virtual threads and carrier threads", "Finding pinning in a recording"],
     change="", limits="No JVM runs: load-test and jcmd report what Java 21 would do for these two settings of this class.")

# ------------------------------------------------------------------------------------------------ OpenTelemetry: k8sattributes

_COL_BAD = """receivers:
  otlp:
    protocols:
      grpc: {endpoint: 0.0.0.0:4317}
processors:
  batch: {}
exporters:
  otlphttp/backend: {endpoint: http://tempo.mon:4318}
service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [batch]
      exporters: [otlphttp/backend]
"""
_COL_GOOD = _COL_BAD.replace("processors:\n  batch: {}", """processors:
  k8sattributes:
    extract:
      metadata: [k8s.namespace.name, k8s.pod.name, k8s.deployment.name]
    pod_association:
      - sources: [{from: connection}]
  batch: {}""").replace("processors: [batch]", "processors: [k8sattributes, batch]")
_RBAC_NOTE = "The collector service account already may get, list and watch pods, namespaces and replicasets.\n"


def _span_attrs(state) -> set:
    cfg = load(state, "collector.yaml")
    try:
        chain = cfg["service"]["pipelines"]["traces"]["processors"]
        if "k8sattributes" not in chain or ("batch" in chain and chain.index("batch") < chain.index("k8sattributes")):
            return set()
        proc = cfg["processors"]["k8sattributes"]
        if not any(s.get("from") == "connection" for a in proc.get("pod_association") or [] for s in a.get("sources") or []):
            return set()
        return set(proc["extract"]["metadata"])
    except (KeyError, TypeError, AttributeError, ValueError):
        return set()


def otel_spans(state, args):
    if args[:1] != ["last-span"]:
        return command_fail("usage: trace-query last-span")
    attrs = {"service.name": "checkout", "k8s.namespace.name": "shop", "k8s.pod.name": "checkout-7d9f-x2kq", "k8s.deployment.name": "checkout"}
    shown = {"service.name"} | _span_attrs(state)
    return ok("\n".join(f"{k}={v}" for k, v in attrs.items() if k in shown))


def _has_attrs(*names):
    return lambda s: check(set(names) <= _span_attrs(s), "spans do not carry " + ", ".join(names))


dlab("opentelemetry", "otel-k8sattributes-missing", "medium", "Spans Do Not Say Which Pod or Namespace Sent Them",
     ticket="During an incident nobody could tell which checkout pod produced the failing spans.",
     symptom="The collector adds no Kubernetes metadata to traces.",
     files={"collector.yaml": _COL_BAD, "rbac.txt": _RBAC_NOTE}, editable=("collector.yaml",), tools={"trace-query": otel_spans},
     tasks=[("Spans carry the namespace and pod name", _has_attrs("k8s.namespace.name", "k8s.pod.name")),
            ("Spans carry the deployment name", _has_attrs("k8s.deployment.name"))],
     fix=[wr("collector.yaml", _COL_GOOD), "trace-query last-span"],
     partial=[["sed -i 's/processors: \\[batch\\]/processors: [k8sattributes, batch]/' /root/work/collector.yaml"]],
     hints=["`trace-query last-span` shows the resource attributes that arrive.", "The k8sattributes processor looks up the sending pod.",
            "Declare it, say which metadata to extract and how to associate the pod, and put it in the traces pipeline before batch.",
            "extract.metadata: the three k8s names; pod_association from connection; processors: [k8sattributes, batch]."],
     learn=["The k8sattributes processor", "Processor order"],
     change="config", limits="The collector is modelled for this one processor: trace-query shows the attributes the pipeline would add; no cluster API is called.")

# ------------------------------------------------------------------------------------------------ Shell: jq

_INV = dumps({"hosts": [{"name": "web-prod-01", "env": "prod", "role": "web", "patched": False}, {"name": "web-prod-02", "env": "prod", "role": "web", "patched": True},
                        {"name": "web-stg-01", "env": "staging", "role": "web", "patched": False}, {"name": "db-prod-01", "env": "prod", "role": "db", "patched": False},
                        {"name": "web-prod-03", "env": "prod", "role": "web", "patched": False}]})


def _jq(state) -> list:
    try:
        return J.run(J.parse(text(state, "filter.jq").strip()), json.loads(text(state, "inventory.json")))
    except Exception:  # noqa: BLE001 - a filter that does not run is a result
        return []


dlab("shell-script", "sh-jq-inventory-filter", "easy", "The Patch List Includes Staging and Database Hosts",
     ticket="The patch script builds its host list with jq from inventory.json and would reboot db-prod-01.",
     symptom="filter.jq selects every unpatched host, whatever its environment and role.",
     files={"inventory.json": _INV, "filter.jq": ".hosts[] | select(.patched == false) | .name\n",
            "patch.sh": "#!/bin/bash\n# patch-list prints the hosts that filter.jq selects from inventory.json\npatch-list\n"},
     editable=("filter.jq",), tools={"patch-list": lambda state, args: ok("\n".join(str(x) for x in _jq(state)))},
     tasks=[("Only production web hosts are listed", lambda s: check(_jq(s) and all(h.startswith("web-prod-") for h in _jq(s) if isinstance(h, str)), "the filter still returns other hosts")),
            ("Exactly the unpatched ones, as plain names", lambda s: check(sorted(x for x in _jq(s) if isinstance(x, str)) == ["web-prod-01", "web-prod-03"] and len(_jq(s)) == 2, "the list is not web-prod-01 and web-prod-03"))],
     fix=[wr("filter.jq", '.hosts[] | select(.env == "prod") | select(.role == "web") | select(.patched == false) | .name'), "cd /root/work", "patch-list"],
     partial=[[wr("filter.jq", '.hosts[] | select(.role == "web") | select(.patched == false) | .name')]],
     hints=["Run `patch-list` and compare what it prints with what the ticket wants.", "Each host has env, role and patched. Select on all three fields before printing the names.",
            "`select` takes one condition; several selects in a row narrow the list.",
            "Pipe through select(.env == \"prod\"), select(.role == \"web\") and select(.patched == false), then .name."],
     learn=["Filtering JSON with jq select"], change="", limits="The jq filter really runs on the inventory file; patching itself is not performed.")

# ------------------------------------------------------------------------------------------------ Shell: flock

_REPORT = "#!/bin/bash\nset -e\nsleep 90\ncp /root/work/sales.csv /root/work/report.tmp\nmv /root/work/report.tmp /root/work/report.csv\n"
_REPORT_LOCKED = ("#!/bin/bash\nset -e\nexec 9>/var/lock/report.lock\nflock -n 9 || exit 0\nsleep 90\ncp /root/work/sales.csv /root/work/report.tmp\n"
                  "mv /root/work/report.tmp /root/work/report.csv\n")


def _lock(state) -> dict:
    rows = [x.strip() for x in code(state, "report.sh").splitlines() if x.strip()]
    opened = next((i for i, x in enumerate(rows) if re.match(r"exec\s+(\d+)>\s*/var/lock/\S+$", x)), None)
    taken = next((i for i, x in enumerate(rows) if re.match(r"(?:if\s+!\s+)?flock\s+(?:-x\s+)?-n\s+\d+", x)), None)
    work = next((i for i, x in enumerate(rows) if x.startswith(("cp ", "sleep ", "mv "))), None)
    fd_ok = opened is not None and taken is not None and re.match(r"exec\s+(\d+)", rows[opened])[1] in rows[taken].split()
    held = bool(fd_ok and work is not None and opened < taken < work and ("||" in rows[taken] and "exit" in rows[taken]))
    return {"held": held, "released": any(x.startswith("flock -u") for x in rows), "work": sum(x.startswith(("cp ", "mv ")) for x in rows)}


def run_twice(state, args):
    got = _lock(state)
    if got["held"] and not got["released"]:
        return ok("run 1: working (holds /var/lock/report.lock)\nrun 2: lock busy, exited 0")
    return command_fail("run 1: working\nrun 2: working\nmv: cannot stat '/root/work/report.tmp': No such file or directory")


dlab("shell-script", "sh-flock-cron-overlap", "medium", "Two Copies of the Report Job Run at Once",
     ticket="The report cron job runs every minute but takes 90 seconds; runs collide and the report is sometimes missing.",
     symptom="Nothing stops a second copy while the first is still writing.",
     files={"report.sh": _REPORT, "sales.csv": "region,total\neu,120\n", "crontab.txt": "* * * * * /root/work/report.sh\n"},
     editable=("report.sh",), tools={"overlap-test": run_twice},
     tasks=[("A lock is held on a file descriptor for the whole run", lambda s: check(_lock(s)["held"] and not _lock(s)["released"], "no lock is taken before the work and kept until the script ends")),
            ("The report is still produced", lambda s: check(_lock(s)["held"] and _lock(s)["work"] >= 2, "keep the copy and rename that build the report"))],
     fix=["sed -i 's/^set -e$/set -e\\nexec 9>\\/var\\/lock\\/report.lock\\nflock -n 9 || exit 0/' /root/work/report.sh", "overlap-test"],
     partial=[[wr("report.sh", _REPORT.replace("sleep 90", "touch /var/lock/report.lock\nsleep 90"))]],
     hints=["`overlap-test` starts two runs close together.", "A lock file that is only checked leaves a gap between check and create.",
            "Open a file descriptor on the lock file and lock it with `flock -n`.",
            "Before the work: exec 9>/var/lock/report.lock and flock -n 9 || exit 0."],
     learn=["Locking a cron job with flock"], change="", limits="overlap-test reads the script's locking lines and reports what two close runs would do; the script is not executed.")

# ------------------------------------------------------------------------------------------------ Shell: shellcheck

_CLEAN_BAD = """#!/bin/bash
SPOOL="/var/spool/acme exports"
cd $SPOOL
for f in $(ls *.tmp); do
    rm -f $f
done
echo "done at `date`"
"""
_CLEAN_GOOD = """#!/bin/bash
SPOOL="/var/spool/acme exports"
cd "$SPOOL" || exit 1
for f in ./*.tmp; do
    rm -f "$f"
done
echo "done at $(date)"
"""


def _lint(state) -> bool:
    from apps.labs.provisioner.simulation.tech_cli_lint import shellcheck
    if not text(state, "cleanup.sh"):
        return False
    out = shellcheck(SimpleNamespace(state=state), ["shellcheck", f"{W}/cleanup.sh"])
    return out.code == 0


def _guarded(state):
    src = code(state, "cleanup.sh")
    return check(re.search(r"(?m)^cd \"\$SPOOL\"\s*\|\|\s*exit", src) and "*.tmp" in src and "rm -f" in src, "the script must stop when cd fails, and still remove the .tmp files")


dlab("shell-script", "sh-shellcheck-cleanup-script", "medium", "The Cleanup Script Deleted Files in the Wrong Directory",
     ticket="cleanup.sh removed .tmp files from root's home: the spool path has a space and the cd failed unnoticed.",
     symptom="Unquoted variables, an unchecked cd and a loop over `ls` output.",
     files={"cleanup.sh": _CLEAN_BAD, "incident.txt": "Spool directory: /var/spool/acme exports\n"}, editable=("cleanup.sh",), tools={},
     tasks=[("shellcheck reports nothing", lambda s: check(_lint(s), "run shellcheck cleanup.sh and fix what it lists")),
            ("The script stops if it cannot enter the spool, and still cleans it", _guarded)],
     fix=[wr("cleanup.sh", _CLEAN_GOOD), "cd /root/work", "shellcheck cleanup.sh"],
     partial=[["sed -i 's/rm -f $f/rm -f \"$f\"/' /root/work/cleanup.sh"]],
     hints=["Start with `shellcheck cleanup.sh`. Fix each warning that it reports, starting at the top.", "A path with a space breaks into two words unless quoted.",
            "Check cd, quote expansions, loop over a glob and use $( ) instead of backticks.",
            "cd \"$SPOOL\" || exit 1; for f in ./*.tmp; do rm -f \"$f\"; done; echo \"done at $(date)\"."],
     learn=["Reading shellcheck findings", "Safe deletion in scripts"],
     change="", limits="shellcheck in this terminal covers a subset of the real checks.")

# ------------------------------------------------------------------------------------------------ Service mesh: ambient waypoint

_NS_BAD = "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: shop\n  labels:\n    istio.io/dataplane-mode: ambient\n"
_L7 = """apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata:
  name: orders-read-only
  namespace: shop
spec:
  targetRefs:
    - kind: Service
      group: ""
      name: orders
  action: ALLOW
  rules:
    - to:
        - operation:
            methods: ["GET"]
"""
_WAYPOINT = """apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: waypoint
  namespace: shop
  labels:
    istio.io/waypoint-for: service
spec:
  gatewayClassName: istio-waypoint
  listeners:
    - name: mesh
      port: 15008
      protocol: HBONE
"""


def _waypoint(state) -> bool:
    gw = load(state, "waypoint.yaml")
    ns = load(state, "namespace.yaml")
    try:
        return (gw["kind"] == "Gateway" and gw["spec"]["gatewayClassName"] == "istio-waypoint" and gw["metadata"]["namespace"] == "shop"
                and any(x.get("protocol") == "HBONE" and x.get("port") == 15008 for x in gw["spec"]["listeners"])
                and ns["metadata"]["labels"].get("istio.io/use-waypoint") == gw["metadata"]["name"])
    except (KeyError, TypeError, AttributeError):
        return False


def _ambient(state) -> bool:
    ns = load(state, "namespace.yaml")
    return isinstance(ns, dict) and ((ns.get("metadata") or {}).get("labels") or {}).get("istio.io/dataplane-mode") == "ambient"


def mesh_probe(state, args):
    if args[:1] == ["ztunnel-log"]:
        return ok("connection complete src.workload=shop/web dst.workload=shop/orders direction=outbound bytes=512 (L4 only: methods are not seen here)")
    if args[:1] in (["GET"], ["DELETE"]):
        denied = args[0] == "DELETE" and _waypoint(state) and _ambient(state)
        return command_fail("HTTP 403 RBAC: access denied", 22) if denied else ok("HTTP 200")
    return command_fail("usage: mesh-probe GET|DELETE  (request from web to orders)  |  mesh-probe ztunnel-log")


dlab("service-mesh", "mesh-ambient-waypoint-l7", "hard", "An HTTP Method Policy Has No Effect in the Ambient Mesh",
     ticket="orders in namespace shop should accept only GET from other services, yet DELETE still succeeds.",
     symptom="The namespace uses ambient mode: ztunnel handles L4 only, and no waypoint exists to enforce an HTTP rule.",
     files={"policy.yaml": _L7, "namespace.yaml": _NS_BAD, "waypoint.yaml": ""}, editable=("namespace.yaml", "waypoint.yaml"), tools={"mesh-probe": mesh_probe},
     tasks=[("A waypoint exists for the namespace and shop uses it", lambda s: check(_waypoint(s), "no waypoint Gateway in shop, or the namespace does not use it")),
            ("The mesh stays ambient, with no sidecars", lambda s: check(_waypoint(s) and _ambient(s), "keep istio.io/dataplane-mode: ambient"))],
     fix=[wr("waypoint.yaml", _WAYPOINT), "echo '    istio.io/use-waypoint: waypoint' >> /root/work/namespace.yaml", "mesh-probe GET"],
     partial=[[wr("waypoint.yaml", _WAYPOINT)]],
     hints=["`mesh-probe DELETE` succeeds; `mesh-probe ztunnel-log` shows what ztunnel can see.", "L7 rules in ambient mode are enforced by a waypoint proxy.",
            "A waypoint is a Gateway of class istio-waypoint; the namespace opts in with a label.",
            "Create the Gateway (HBONE, port 15008) in waypoint.yaml and label the namespace istio.io/use-waypoint: waypoint."],
     learn=["ztunnel and waypoint roles in ambient mesh"], change="config", limits="The mesh is modelled: mesh-probe applies the policy only when a waypoint is declared and used.")

# ------------------------------------------------------------------------------------------------ Service mesh: Consul intentions

_INT_BAD = 'Kind = "service-intentions"\nName = "payments"\nSources = [\n  { Name = "*", Action = "allow" },\n]\n'
_INT_GOOD = 'Kind = "service-intentions"\nName = "payments"\nSources = [\n  { Name = "checkout", Action = "allow" },\n  { Name = "*", Action = "deny" },\n]\n'


def _intent(state, source: str) -> str:
    rows = re.findall(r'\{\s*Name\s*=\s*"([^"]+)"\s*,\s*Action\s*=\s*"(allow|deny)"\s*\}', code(state, "payments.hcl"))
    exact = dict(rows).get(source)
    return exact or dict(rows).get("*", "deny")


def consul(state, args):
    if args[:2] == ["intention", "check"] and len(args) == 4:
        return ok("Allowed") if _intent(state, args[2]) == "allow" else command_fail("Denied", 2)
    return command_fail("usage: consul intention check SOURCE payments")


dlab("service-mesh", "mesh-consul-intentions-open", "medium", "Any Service in the Consul Mesh Can Call Payments",
     ticket="An audit found that the reporting service can call payments. Only checkout should.",
     symptom="The service intention for payments allows every source.",
     files={"payments.hcl": _INT_BAD, "callers.txt": "checkout (needs access), reporting, web\n"}, editable=("payments.hcl",), tools={"consul": consul},
     tasks=[("checkout may call payments", lambda s: check(_intent(s, "checkout") == "allow" and _intent(s, "reporting") == "deny", "checkout must be allowed while others are refused")),
            ("reporting, web and any new service are refused", lambda s: check(all(_intent(s, x) == "deny" for x in ("reporting", "web", "newcomer")), "some source is still allowed"))],
     fix=[wr("payments.hcl", _INT_GOOD), "consul intention check checkout payments"],
     partial=[["sed -i 's/\"allow\"/\"deny\"/' /root/work/payments.hcl"]],
     hints=["`consul intention check reporting payments` shows the decision.", "An exact source name wins over the wildcard.",
            "Allow the one caller, deny `*`. A specific source rule takes priority over the wildcard.", "Sources: checkout allow, and * deny. Write both entries in the intention for that destination."],
     learn=["Consul service intentions and precedence"], change="access", limits="Only intention matching by source name is modelled; no Consul agent or proxy runs.")

# ------------------------------------------------------------------------------------------------ Service mesh: Gateway API

_ROUTE_BAD = """apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: shop
  namespace: shop
spec:
  parentRefs:
    - name: public-gateway
  hostnames: ["shop.company.internal"]
  rules:
    - backendRefs:
        - name: web
          port: 80
"""
_ROUTE_GOOD = """apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: shop
  namespace: shop
spec:
  parentRefs:
    - name: public-gateway
      namespace: infra
  hostnames: ["shop.company.internal"]
  rules:
    - matches:
        - path: {type: PathPrefix, value: /api}
      backendRefs:
        - name: api-v1
          port: 80
          weight: 90
        - name: api-v2
          port: 80
          weight: 10
    - backendRefs:
        - name: web
          port: 80
"""


def _route(state, path: str) -> dict:
    r = load(state, "httproute.yaml")
    try:
        if not any(p.get("name") == "public-gateway" and p.get("namespace") == "infra" for p in r["spec"]["parentRefs"]):
            return {}
        best, length = None, -1
        for rule in r["spec"]["rules"]:
            for m in rule.get("matches") or [{"path": {"value": "/"}}]:
                v = m["path"]["value"]
                if (path == v or path.startswith(v.rstrip("/") + "/")) and len(v) > length:
                    best, length = rule, len(v)
        refs = best["backendRefs"]
        total = sum(b.get("weight", 1) for b in refs)
        return {b["name"]: round(100 * b.get("weight", 1) / total) for b in refs}
    except (KeyError, TypeError, AttributeError, ZeroDivisionError):
        return {}


def gwctl(state, args):
    if args[:1] != ["route"] or len(args) != 2:
        return command_fail("usage: gwctl route /PATH")
    got = _route(state, args[1])
    return ok(", ".join(f"{k} {v}%" for k, v in got.items())) if got else command_fail("no route: the HTTPRoute is not Accepted by a Gateway")


dlab("service-mesh", "mesh-gateway-api-httproute", "medium", "The New API Version Gets No Traffic Through the Gateway",
     ticket="public-gateway lives in namespace infra. /api should reach api-v1, with 10% on api-v2; the rest goes to web.",
     symptom="The HTTPRoute is not accepted by the gateway and has no path rule or weights.",
     files={"gateway.txt": "Gateway infra/public-gateway, listener http :80, allowedRoutes: namespaces from All.\n", "httproute.yaml": _ROUTE_BAD},
     editable=("httproute.yaml",), tools={"gwctl": gwctl},
     tasks=[("The route attaches to the gateway in infra", lambda s: check(_route(s, "/"), "the parentRef does not name the gateway's namespace")),
            ("/api is split 90/10 between api-v1 and api-v2", lambda s: check(_route(s, "/api/orders") == {"api-v1": 90, "api-v2": 10}, "the /api split is wrong")),
            ("Other paths still go to web", lambda s: check(_route(s, "/cart") == {"web": 100}, "web no longer serves the rest"))],
     fix=[wr("httproute.yaml", _ROUTE_GOOD), "gwctl route /api/orders"],
     partial=[["sed -i 's/- name: public-gateway/- name: public-gateway\\n      namespace: infra/' /root/work/httproute.yaml"]],
     hints=["`gwctl route /api/orders` shows where a request goes.", "A parentRef without a namespace means the route's own namespace.",
            "Add a rule matching PathPrefix /api with two weighted backendRefs.",
            "parentRefs namespace: infra; /api to api-v1 weight 90 and api-v2 weight 10; keep the default rule to web."],
     learn=["Gateway API parentRefs, matches and weights"], change="network", limits="Only HTTPRoute attachment, path prefixes and weights are modelled.")
