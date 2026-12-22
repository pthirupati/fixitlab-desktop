"""Image build labs: layer-cache ordering and build-context (.dockerignore) failures."""

from __future__ import annotations

from . import docker_rt as rtm
from .docker_labs import LABS, add_file, app_model, build_image, ctr, finish_setup, is_up, saw, sh


def _instrs(state: dict) -> list[tuple[str, str, int]]:
    return rtm.parse_dockerfile(rtm.context_files(state).get("Dockerfile", {}).get("content", ""))


# ── 10. layer cache ordering ────────────────────────────────────────────────

CATALOG_DF = """
FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install -r requirements.txt
EXPOSE 5000
CMD ["python", "catalog.py"]
"""


def _setup_cache(state: dict) -> None:
    add_file(state, "Dockerfile", CATALOG_DF)
    add_file(state, "requirements.txt", "flask==3.0.3\nrequests==2.32.3\n")
    add_file(state, "catalog.py", "# catalog service v1 (modelled application)\n")
    add_file(state, "README.md", "Catalog service\n")
    app_model(state, "catalog.py", name="catalog", listen=[5000], health_path="/", mem_mb=40)
    build_image(state, "acme/catalog:1")
    finish_setup(state)


def _split(state):
    ins = _instrs(state)
    pip_i = next((i for i, (w, r, _) in enumerate(ins) if w == "RUN" and "pip install" in r), None)
    return ins, pip_i


def _cache_order(state):
    ins, pip_i = _split(state)
    if pip_i is None:
        return False, "the dependency install step (RUN pip install -r requirements.txt) must stay in the Dockerfile"
    before = [r for w, r, _ in ins[:pip_i] if w in ("COPY", "ADD")]
    if not before or any(r.split()[0] in (".", "./") or r.startswith(". ") for r in before) or not any("requirements.txt" in r for r in before):
        return False, "before `pip install`, copy ONLY requirements.txt: any COPY of the whole source above it invalidates the install layer on every code change"
    after = [r for w, r, _ in ins[pip_i + 1:] if w in ("COPY", "ADD")]
    if not any(r.startswith(". ") or r.startswith("catalog.py") for r in after):
        return False, "copy the application source after the dependencies are installed"
    return True, ""


def _layers_ok(layers: list[dict]) -> tuple[int | None, int | None]:
    pip_i = next((i for i, l in enumerate(layers) if "pip install" in l["instr"]), None)
    src_i = next((i for i, l in enumerate(layers) if l["instr"].startswith(("COPY . ", "COPY catalog.py")) or l["instr"].startswith("COPY .")), None)
    return pip_i, src_i


def _cache_rebuilt(state):
    if not _cache_order(state)[0]:
        return False, "fix the Dockerfile order first"
    for b in rtm.rt(state).get("builds", []):
        pip_i, src_i = _layers_ok(b["layers"])
        if pip_i is not None and src_i is not None and pip_i < src_i:
            return True, ""
    return False, "rebuild with the new order: docker build -t acme/catalog:2 ."


def _cache_hit(state):
    if not _cache_rebuilt(state)[0]:
        return False, "rebuild with the fixed Dockerfile first"
    builds = rtm.rt(state).get("builds", [])
    for b in reversed(builds):
        pip_i, src_i = _layers_ok(b["layers"])
        if pip_i is None or src_i is None or pip_i > src_i:
            continue
        if b["layers"][pip_i]["cached"] and not b["layers"][src_i]["cached"] and b["seconds"] < 5:
            return True, ""
        break
    return False, "edit catalog.py in the Files tab and rebuild: the `pip install` step must say CACHED while the source COPY is re-run"


def _cache_runs(state):
    if not _cache_hit(state)[0]:
        return False, "prove the cache works first"
    c = ctr(state, "catalog")
    if not is_up(c):
        return False, "run the image: docker run -d --name catalog -p 5000:5000 <your rebuilt tag>"
    img = rtm.find_image_by_id(state, c["cfg"]["image_id"])
    cur = rtm.context_files(state).get("catalog.py", {}).get("content", "")
    node = (img or {"fs": {}})["fs"].get("/app/catalog.py")
    if not node or node["content"] != cur:
        return False, "the running image does not contain your latest catalog.py: rebuild after the edit and recreate the container"
    res, status, _ = rtm.probe(state, None, "localhost", 5000, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:5000 does not answer: publish port 5000")


LABS.register(
    "dock-build-cache-layer-order",
    title="Every One-Line Change Reinstalls All Dependencies (Build Cache Busted)",
    ticket=("Developers say each one-line edit to `catalog.py` makes `docker build` spend ~40 seconds reinstalling Python "
            "packages. Reorder the Dockerfile so the dependency layer is reused when only source files change. Prove it: "
            "after the fix, edit catalog.py, rebuild, and the `pip install` step must be CACHED. Then run the new image."),
    setup=_setup_cache,
    tasks=[
        ("order", "Dependencies are installed before the source is copied",
         "Layer cache keys chain: a changed file in `COPY . .` invalidates every later layer. Put COPY requirements.txt ./ then RUN pip install ... then COPY . .", _cache_order),
        ("rebuilt", "The reordered Dockerfile has been built",
         "docker build -t acme/catalog:2 . (the first build after the change runs pip install once).", _cache_rebuilt),
        ("cached", "After a source edit the install step is CACHED",
         "Change catalog.py in the Files tab, docker build -t acme/catalog:3 . and read the step list: pip install says CACHED, the source COPY does not.", _cache_hit),
        ("runs", "A container runs the image containing your latest code",
         "docker run -d --name catalog -p 5000:5000 acme/catalog:3, then curl localhost:5000.", _cache_runs),
    ],
    constraints=[lambda s: (True, "") if _split(s)[1] is not None else (False, "the pip install step must not be removed")],
    limitations=["Build time is a fixed cost per kind of step (pip 38 s, apt-get 17 s, npm 31 s), not a measurement; the image size is an estimate.",
                 "Only single-stage builds are modelled; BuildKit mounts, secrets and remote cache backends are not."],
)


# ── 11. build context excluded by .dockerignore ─────────────────────────────

NOTES_DF = """
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
EXPOSE 5000
CMD ["python", "app.py"]
"""


def _setup_ignore(state: dict) -> None:
    add_file(state, "Dockerfile", NOTES_DF)
    add_file(state, ".dockerignore", ".git\n.env\n*.txt\n__pycache__")
    add_file(state, "requirements.txt", "flask==3.0.3\n")
    add_file(state, "app.py", "# notes app (modelled application)\n")
    add_file(state, ".env", "API_TOKEN=lab-fixture-token-do-not-ship")
    app_model(state, "app.py", name="notes", listen=[5000], health_path="/", mem_mb=30)
    finish_setup(state)


def _ig_img(state):
    for img in state.get("images", []):
        if img["repository"] == "acme/notes":
            return img
    return None


def _ig_diag(state):
    return (True, "") if saw(state, "build-fail") else (False, "run the build to see the failure: docker build -t acme/notes:1 .")


def _ig_built(state):
    return (True, "") if _ig_img(state) else (False, "no acme/notes image yet: the build is failing at COPY requirements.txt (excluded by .dockerignore)")


def _ig_secret(state):
    img = _ig_img(state)
    if not img:
        return False, "build the image first"
    if "/app/.env" in img["fs"]:
        return False, "the image contains /app/.env (the API token): the secret must stay out of the image"
    patterns = [ln.strip() for ln in rtm.context_files(state).get(".dockerignore", {}).get("content", "").splitlines() if ln.strip()]
    if not rtm._ignored(".env", patterns):
        return False, ".dockerignore no longer excludes .env: keep that rule so the next COPY . . cannot ship the secret"
    if "/app/requirements.txt" not in img["fs"]:
        return False, "requirements.txt is still missing from the image"
    return True, ""


def _ig_running(state):
    if not _ig_secret(state)[0]:
        return False, "get a clean image built first"
    c = ctr(state, "notes")
    if not is_up(c):
        return False, "run it: docker run -d --name notes -p 5000:5000 acme/notes:1"
    return True, ""


def _ig_serving(state):
    if not _ig_running(state)[0]:
        return False, "start `notes` first"
    res, status, _ = rtm.probe(state, None, "localhost", 5000, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:5000 does not answer")


LABS.register(
    "dock-build-fails-dockerignore",
    title="docker build Fails: COPY Cannot Find requirements.txt",
    ticket=("`docker build -t acme/notes:1 .` stops at `COPY requirements.txt .` saying the file is not found, yet the file "
            "is in the project. Fix the build without baking secrets into the image: `.env` holds an API token and must "
            "never end up inside it. Then run the app."),
    setup=_setup_ignore,
    tasks=[
        ("diagnose", "Reproduce the failing build", "docker build -t acme/notes:1 . and read which COPY fails and why.", _ig_diag),
        ("built", "An acme/notes image builds",
         "The error says nothing about .dockerignore, but it filters the build context before COPY runs. Open .dockerignore in the Files tab: the `*.txt` pattern excludes requirements.txt. Narrow it (for example remove it or add !requirements.txt).", _ig_built),
        ("secret", "The image has requirements.txt but not .env, and .env stays ignored",
         "Do not delete .dockerignore or the .env rule: the last COPY . . would ship the token. Check what the image holds with docker run --rm acme/notes:1 ls -a /app.", _ig_secret),
        ("running", "`notes` runs", "docker run -d --name notes -p 5000:5000 acme/notes:1", _ig_running),
        ("serving", "http://localhost:5000 answers", "curl -s localhost:5000", _ig_serving),
    ],
    constraints=[lambda s: _ig_secret(s) if _ig_img(s) else (True, "")],
    limitations=[".dockerignore supports exact names, directory prefixes, * globs, **/ prefixes and ! negation; the full Go filepath.Match grammar is not implemented.",
                 "COPY of a single path and of `.` is modelled; --from, --link and heredocs are not."],
)
