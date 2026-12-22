"""Image build labs: multi-stage builds, ARG versus ENV, layer hygiene and image size, platform mismatch."""

from __future__ import annotations

from . import docker_rt as rtm
from .docker_labs import LABS, add_file, app_model, build_image, ctr, finish_setup, image_boots, is_up, saw, sh


def _df(state: dict) -> list[tuple[str, str, int]]:
    return rtm.parse_dockerfile(rtm.context_files(state).get("Dockerfile", {}).get("content", ""))


def _images(state: dict, repo: str) -> list[dict]:
    return [i for i in state.get("images", []) if i["repository"] == repo and not i.get("dangling")]


# ── 1. multi-stage build: a Go service shipped with its toolchain ───────────

GO_DF = """FROM golang:1.22
WORKDIR /src
COPY go.mod main.go ./
RUN go build -o /out/ledger-api .
EXPOSE 8090
CMD ["/out/ledger-api"]
"""


def _setup_multistage(state: dict) -> None:
    add_file(state, "Dockerfile", GO_DF)
    add_file(state, "go.mod", "module acme/ledger-api\n\ngo 1.22\n")
    add_file(state, "main.go", "// ledger-api (application source; behaviour is modelled by the lab environment)\npackage main\n")
    app_model(state, "main.go", name="ledger-api", listen=[8090], health_path="/health", mem_mb=18)
    build_image(state, "acme/ledger-api:1.0")
    sh(state, "docker run -d --name ledger-api -p 8090:8090 acme/ledger-api:1.0")
    finish_setup(state)


def _ms_small_images(state):
    return [i for i in _images(state, "acme/ledger-api") if i["tag"] != "1.0"]


def _ms_diag(state):
    return (True, "") if saw(state, "history", "images", "system-df") else (False, "see where the size comes from: docker images, docker history acme/ledger-api:1.0")


def _ms_dockerfile(state):
    ins = _df(state)
    froms = [r for w, r, _ in ins if w == "FROM"]
    if len(froms) < 2 or not any(w == "COPY" and "--from" in r for w, r, _ in ins):
        return False, "the Dockerfile must be a multi-stage build: a `FROM golang... AS build` stage that compiles and a small final stage that does `COPY --from=build ...`"
    if not any(w == "RUN" and "go build" in r for w, r, _ in ins):
        return False, "the build stage must still compile the program (RUN go build ...)"
    return True, ""


def _ms_small(state):
    if not _ms_dockerfile(state)[0]:
        return False, "write the multi-stage Dockerfile first"
    cands = _ms_small_images(state)
    if not cands:
        return False, "build it under a new tag: docker build -t acme/ledger-api:1.1 ."
    img = cands[0]
    if img["sizeMb"] > 60:
        return False, f"{img['repoTag']} is {img['sizeMb']} MB: the final stage still carries the toolchain. Start the last stage from alpine or scratch"
    if "go" in img["bins"] or any(p.endswith(".go") for p in img["fs"]):
        return False, "the final image still contains the Go toolchain or the source files"
    ok, why = image_boots(state, img["repoTag"])
    if not ok:
        return False, f"{img['repoTag']} is small but its process does not start ({why}). A dynamically linked binary cannot run on scratch/alpine: build it with CGO_ENABLED=0"
    return True, ""


def _ms_running(state):
    if not _ms_small(state)[0]:
        return False, "build the small image first"
    c = ctr(state, "ledger-api")
    if not is_up(c) or c["image"] == "acme/ledger-api:1.0":
        return False, "replace the container: docker rm -f ledger-api; docker run -d --name ledger-api -p 8090:8090 acme/ledger-api:1.1"
    img = rtm.find_image_by_id(state, c["cfg"]["image_id"])
    if img is None or img["sizeMb"] > 60:
        return False, "the running container does not use the small image"
    if not any(int(p["container"]) == 8090 for p in c["cfg"].get("ports", [])):
        return False, "publish port 8090 as before"
    return True, ""


def _ms_serving(state):
    if not _ms_running(state)[0]:
        return False, "run the small image first"
    res, status, _ = rtm.probe(state, None, "localhost", 8090, "/health")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8090/health does not answer")


LABS.register(
    "dock-build-multistage-bloat",
    title="Ledger API Image Is 850 MB: Ship the Binary, Not the Compiler",
    ticket=("Every deploy of `acme/ledger-api` pulls an 850 MB image because the Dockerfile compiles the Go service in the golang image and ships "
            "that same image. Rebuild it as a multi-stage build so the runtime image holds only the binary (target: under 60 MB, no Go "
            "toolchain, no source), keep the service behaviour (port 8090, /health), and replace the running container."),
    setup=_setup_multistage,
    tasks=[
        ("diagnose", "Find where the size comes from", "docker images shows 850 MB; docker history acme/ledger-api:1.0 lists the layers and their sizes.", _ms_diag),
        ("dockerfile", "The Dockerfile is a multi-stage build that still compiles the program",
         "FROM golang:1.22 AS build ... RUN go build ... then FROM alpine:3.20 and COPY --from=build /out/ledger-api /ledger-api.", _ms_dockerfile),
        ("small", "A new image is under 60 MB, has no toolchain and its process starts",
         "docker build -t acme/ledger-api:1.1 . A binary built with CGO enabled is dynamically linked and fails on alpine/scratch: use CGO_ENABLED=0 go build.", _ms_small),
        ("running", "`ledger-api` runs from the small image on port 8090", "docker rm -f ledger-api, then docker run -d --name ledger-api -p 8090:8090 acme/ledger-api:1.1", _ms_running),
        ("serving", "http://localhost:8090/health answers", "curl http://localhost:8090/health", _ms_serving),
    ],
    constraints=[lambda s: (True, "") if _df(s) and any(w == "RUN" and "go build" in r for w, r, _ in _df(s)) else (False, "the Dockerfile must keep building the service from source")],
    limitations=["Sizes are modelled per layer from the base image (golang 840 MB, alpine 8 MB, scratch 0) plus what each step writes; they are close to real figures, not measurements.",
                 "Only `go build` is executed during a build; tests, modules and caches are not modelled. Static versus dynamic linking is modelled through CGO_ENABLED."],
)


# ── 2. ARG is not ENV ───────────────────────────────────────────────────────

REL_DF = """FROM python:3.12-slim
ARG APP_VERSION=dev
WORKDIR /srv
COPY app.py ./
EXPOSE 8083
CMD ["python", "app.py"]
"""


def _setup_argenv(state: dict) -> None:
    add_file(state, "Dockerfile", REL_DF)
    add_file(state, "app.py", "# release info service (modelled application)\n")
    app_model(state, "app.py", name="releaseinfo", listen=[8083], health_path="/version", mem_mb=22, needs_env=["APP_VERSION"],
              env_msg="FATAL: required environment variable APP_VERSION is not set (the service reports its release in /version)")
    sh(state, "docker build --build-arg APP_VERSION=2.4.1 -t acme/releaseinfo:2.4.1 .")
    sh(state, "docker run -d --name releaseinfo -p 8083:8083 acme/releaseinfo:2.4.1")
    finish_setup(state)


def _ae_diag(state):
    return (True, "") if saw(state, "logs", "inspect", "inspect-image", target="releaseinfo") or saw(state, "inspect-image") else (False, "read why the container exits: docker logs releaseinfo, then compare docker inspect -f '{{.Config.Env}}' on the image")


def _ae_dockerfile(state):
    ins = _df(state)
    arg_at = next((k for k, (w, r, _) in enumerate(ins) if w == "ARG" and r.split("=")[0].strip() == "APP_VERSION"), None)
    if arg_at is None:
        return False, "keep `ARG APP_VERSION` so the version still comes from --build-arg"
    for w, r, _ in ins[arg_at + 1:]:
        if w == "ENV" and "APP_VERSION" in r.split("=", 1)[0] + r and ("$APP_VERSION" in r or "${APP_VERSION}" in r):
            return True, ""
    return False, "an ARG exists only while the image is built. Copy it into the environment the container sees: ENV APP_VERSION=$APP_VERSION"


def _ae_image(state):
    if not _ae_dockerfile(state)[0]:
        return False, "fix the Dockerfile first"
    for i in _images(state, "acme/releaseinfo"):
        if "APP_VERSION=2.4.1" in i["cfg"].get("env", []):
            return True, ""
    return False, "build the image with the version baked in: docker build --build-arg APP_VERSION=2.4.1 -t acme/releaseinfo:2.4.1-fixed . (a build without the argument bakes in `dev`)"


def _ae_running(state):
    if not _ae_image(state)[0]:
        return False, "build the corrected image first"
    c = ctr(state, "releaseinfo")
    if not is_up(c):
        return False, "recreate the container from the corrected image: docker rm releaseinfo; docker run -d --name releaseinfo -p 8083:8083 <new tag>"
    img = rtm.find_image_by_id(state, c["cfg"]["image_id"])
    if "APP_VERSION=2.4.1" not in (img or {"cfg": {}})["cfg"].get("env", []):
        return False, "the running container's image does not carry APP_VERSION=2.4.1"
    if any(e.startswith("APP_VERSION=") for e in c["cfg"].get("env", [])):
        return False, "APP_VERSION must come from the image (any host that runs it reports the right release), not from a -e override on this one container"
    return True, ""


def _ae_serving(state):
    if not _ae_running(state)[0]:
        return False, "run the corrected image first"
    res, status, _ = rtm.probe(state, None, "localhost", 8083, "/version")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8083/version does not answer")


LABS.register(
    "dock-build-arg-vs-env",
    title="releaseinfo Exits: The Build Argument Never Reaches the Container",
    ticket=("CI builds `acme/releaseinfo:2.4.1` with `--build-arg APP_VERSION=2.4.1`, yet the container exits at start-up complaining that APP_VERSION is "
            "not set. The release number must be baked into the image so that any host running it reports the right version, without anyone "
            "passing -e at run time. Fix the Dockerfile, rebuild and run it."),
    setup=_setup_argenv,
    tasks=[
        ("diagnose", "Find out what the container sees", "docker logs releaseinfo; docker inspect -f '{{.Config.Env}}' acme/releaseinfo:2.4.1 shows the image environment.", _ae_diag),
        ("dockerfile", "ARG is copied into ENV", "ARG lives only during `docker build`. Add ENV APP_VERSION=$APP_VERSION after the ARG line.", _ae_dockerfile),
        ("image", "An image carries APP_VERSION=2.4.1", "docker build --build-arg APP_VERSION=2.4.1 -t acme/releaseinfo:2.4.1-fixed . then docker inspect -f '{{.Config.Env}}' on it.", _ae_image),
        ("running", "`releaseinfo` runs from it with no -e override", "docker rm releaseinfo; docker run -d --name releaseinfo -p 8083:8083 acme/releaseinfo:2.4.1-fixed", _ae_running),
        ("serving", "http://localhost:8083/version answers", "curl http://localhost:8083/version", _ae_serving),
    ],
    constraints=[lambda s: (True, "") if any(w == "ARG" for w, _, _ in _df(s)) else (False, "keep ARG APP_VERSION in the Dockerfile: CI relies on --build-arg")],
    limitations=["ARG and ENV scoping, default values and --build-arg are modelled; the other BuildKit built-in arguments (BUILDPLATFORM, TARGETARCH...) are not.",
                 "The application is a scripted model that requires APP_VERSION in its environment."],
)


# ── 3. layer hygiene and image size ─────────────────────────────────────────

CAT_DF = """FROM python:3.12
RUN apt-get update
RUN apt-get install -y curl
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY app.py ./
EXPOSE 8084
HEALTHCHECK --interval=5s --timeout=3s --retries=2 CMD curl -f http://localhost:8084/health || exit 1
CMD ["python", "app.py"]
"""


def _setup_layers(state: dict) -> None:
    add_file(state, "Dockerfile", CAT_DF)
    add_file(state, "requirements.txt", "flask==3.0.3\ngunicorn==22.0.0\nrequests==2.32.3\n")
    add_file(state, "app.py", "# catalog API (modelled application)\n")
    app_model(state, "app.py", name="catalog-api", listen=[8084], health_path="/health", mem_mb=48)
    build_image(state, "acme/catalog-api:3.0")
    sh(state, "docker run -d --name catalog-api -p 8084:8084 acme/catalog-api:3.0")
    finish_setup(state)


def _ly_new(state):
    return [i for i in _images(state, "acme/catalog-api") if i["tag"] != "3.0"]


def _ly_diag(state):
    return (True, "") if saw(state, "history") else (False, "look at the layers and their sizes: docker history acme/catalog-api:3.0")


def _ly_base(state):
    ins = _df(state)
    first = next((r for w, r, _ in ins if w == "FROM"), "")
    if not any(k in first for k in ("slim", "alpine")):
        return False, f"the base `{first}` is the full Debian image (about 1 GB). Use python:3.12-slim"
    return True, ""


def _ly_size(state):
    if not _ly_base(state)[0]:
        return False, "choose a smaller base image first"
    cands = _ly_new(state)
    if not cands:
        return False, "build it under a new tag: docker build -t acme/catalog-api:3.1 ."
    img = min(cands, key=lambda i: i["sizeMb"])
    if img["sizeMb"] > 200:
        extra = []
        if img.get("apt_lists") or any("apt-get update" in l["instr"] and "rm -rf" not in l["instr"] for l in img["layers"]):
            extra.append("apt lists stay in the layer unless the same RUN removes /var/lib/apt/lists")
        if any("pip install" in l["instr"] and "--no-cache-dir" not in l["instr"] for l in img["layers"]):
            extra.append("pip keeps its download cache unless you pass --no-cache-dir")
        return False, f"{img['repoTag']} is {img['sizeMb']} MB (limit 200 MB)" + (": " + "; ".join(extra) if extra else "")
    if "curl" not in img["bins"]:
        return False, "curl is gone from the image but the HEALTHCHECK needs it: keep `apt-get install curl`"
    ok, why = image_boots(state, img["repoTag"])
    return (True, "") if ok else (False, why)


def _ly_running(state):
    if not _ly_size(state)[0]:
        return False, "build the small image first"
    c = ctr(state, "catalog-api")
    if not is_up(c) or c["image"] == "acme/catalog-api:3.0":
        return False, "replace the container: docker rm -f catalog-api; docker run -d --name catalog-api -p 8084:8084 <new tag>"
    return True, ""


def _ly_healthy(state):
    if not _ly_running(state)[0]:
        return False, "run the small image first"
    c = ctr(state, "catalog-api")
    st = c["rtst"].get("health", {}).get("status")
    if st != "healthy":
        return False, f"the container is {st}: its HEALTHCHECK needs curl and the app on 8084"
    res, status, _ = rtm.probe(state, None, "localhost", 8084, "/health")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8084/health does not answer")


LABS.register(
    "dock-image-layers-cleanup",
    title="catalog-api Image Is 1.1 GB: Slim Base, Clean Layers",
    ticket=("The catalog API image is 1.1 GB for a 3-line Flask app. Registry storage and node pulls are the bill. Rebuild it under 200 MB: "
            "choose a slim base and stop leaving package caches in layers. The HEALTHCHECK uses curl, so curl must stay. Replace the "
            "running container with the new image and show that it is healthy."),
    setup=_setup_layers,
    tasks=[
        ("diagnose", "Read the layer sizes", "docker history acme/catalog-api:3.0 shows a 1 GB base and separate apt/pip layers.", _ly_diag),
        ("base", "The Dockerfile starts from a slim base", "FROM python:3.12-slim (the default python tag is the full Debian image).", _ly_base),
        ("size", "A new image is under 200 MB, still has curl and starts",
         "Combine `apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*` in ONE RUN and use `pip install --no-cache-dir -r requirements.txt`.", _ly_size),
        ("running", "`catalog-api` runs from the new image", "docker rm -f catalog-api; docker run -d --name catalog-api -p 8084:8084 acme/catalog-api:3.1", _ly_running),
        ("healthy", "It is healthy and answers on 8084", "Wait for the HEALTHCHECK (docker ps shows (healthy)); curl localhost:8084/health.", _ly_healthy),
    ],
    constraints=[lambda s: (True, "") if any(w == "HEALTHCHECK" for w, _, _ in _df(s)) else (False, "keep the HEALTHCHECK in the Dockerfile")],
    limitations=["Image size is modelled: base image size plus per-step estimates (apt lists 35 MB until a same-RUN cleanup, pip cache 24 MB until --no-cache-dir, packages per name).",
                 "Layer deduplication, compression and registry-side sizes are not modelled."],
)


# ── 4. wrong platform: an arm64 image on an amd64 host ──────────────────────

PRICE_DF = """FROM --platform=linux/arm64 python:3.12-slim
WORKDIR /srv
COPY pricing.py ./
EXPOSE 8085
CMD ["python", "pricing.py"]
"""


def _setup_platform(state: dict) -> None:
    add_file(state, "Dockerfile", PRICE_DF)
    add_file(state, "pricing.py", "# pricing service (modelled application)\n")
    app_model(state, "pricing.py", name="pricing", listen=[8085], health_path="/", mem_mb=30)
    build_image(state, "acme/pricing:1.2")
    sh(state, "docker run -d --name pricing -p 8085:8085 acme/pricing:1.2")
    finish_setup(state)


def _pl_diag(state):
    return (True, "") if saw(state, "logs", "inspect", "inspect-image") else (False, "read the failure: docker logs pricing, then docker image inspect -f '{{.Architecture}}' acme/pricing:1.2")


def _pl_dockerfile(state):
    ins = _df(state)
    for w, r, _ in ins:
        if w == "FROM" and "--platform=linux/arm64" in r:
            return False, "the FROM line hard-codes --platform=linux/arm64 (a leftover from an Apple-silicon laptop). Remove it so the build targets the host platform"
    return True, ""


def _pl_image(state):
    if not _pl_dockerfile(state)[0]:
        return False, "fix the Dockerfile first"
    for i in _images(state, "acme/pricing"):
        if i["tag"] != "1.2" and i.get("platform") == "linux/amd64":
            return True, ""
    return False, "rebuild: docker build -t acme/pricing:1.2.1 . (docker image inspect -f '{{.Architecture}}' must say amd64)"


def _pl_running(state):
    if not _pl_image(state)[0]:
        return False, "rebuild the image for this host first"
    c = ctr(state, "pricing")
    if not is_up(c) or c["image"] == "acme/pricing:1.2":
        return False, "recreate the container from the new image: docker rm -f pricing; docker run -d --name pricing -p 8085:8085 acme/pricing:1.2.1"
    return True, ""


def _pl_serving(state):
    if not _pl_running(state)[0]:
        return False, "run the rebuilt image first"
    res, status, _ = rtm.probe(state, None, "localhost", 8085, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8085 does not answer")


LABS.register(
    "dock-build-platform-mismatch",
    title="pricing Container Dies With 'exec format error'",
    ticket=("The pricing service image was built on a developer's Apple-silicon laptop and pushed. On the amd64 production host "
            "`docker run` prints a platform warning and the container exits at once. Find out why, rebuild the image for this host "
            "from the project in the Files tab, and run it on port 8085."),
    setup=_setup_platform,
    tasks=[
        ("diagnose", "Find the architecture mismatch", "docker logs pricing prints `exec ... exec format error`; docker image inspect -f '{{.Architecture}}' acme/pricing:1.2 says arm64.", _pl_diag),
        ("dockerfile", "The Dockerfile no longer pins linux/arm64", "Look at the FROM line in the Dockerfile (Files tab).", _pl_dockerfile),
        ("image", "A rebuilt image is linux/amd64", "docker build -t acme/pricing:1.2.1 . (or add --platform linux/amd64), then check docker image inspect.", _pl_image),
        ("running", "`pricing` runs from the rebuilt image", "docker rm -f pricing; docker run -d --name pricing -p 8085:8085 acme/pricing:1.2.1", _pl_running),
        ("serving", "http://localhost:8085 answers", "curl http://localhost:8085", _pl_serving),
    ],
    constraints=[],
    limitations=["Platforms are modelled as a label on the image (linux/amd64 vs linux/arm64) with exec format error for foreign binaries; QEMU emulation and multi-arch manifests are not modelled.",
                 "docker buildx build is accepted as an alias of docker build."],
)
