"""Graded DevOps labs, wave 2 (part 1): workflow syntax, matrix builds, artifacts, concurrency and path filters.

Same contract as `cicd_labs_ci`: each world is a repository whose history was replayed through the workflow runner, tasks are
predicates over the resulting state, the last task cannot be true at the start, and the constraints stop the shortcut that
removes the thing being protected (a test, a version, a gate).
"""

from __future__ import annotations

import json
import re

from . import cicd_actions as actions
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, pred
from .cicd_labs import APP_IMAGE, LABS, REGISTRY
from .cicd_labs_ci import KUBECONFIG, PACKAGE_JSON, SERVER_JS, WF, app_files, lock, seed_app_cluster, tasks_ui

TOKEN = "rt_9d41c07be3a5528f10c6e4b7"


def _legs(run: dict | None, job: str) -> list[dict]:
    return [j for j in (run or {}).get("jobs", []) if j.get("job", j["id"]) == job]


def _wf_job(p: P, path: str, job: str) -> dict:
    return (((p.workflow(path) or {}).get("jobs") or {}).get(job)) or {}


def _steps(p: P, path: str, job: str) -> list[dict]:
    return _wf_job(p, path, job).get("steps") or []


def _has_run(steps: list[dict], needle: str) -> bool:
    return any(needle in str(s.get("run", "")) for s in steps)


def _head_run(p: P, path: str, branch: str = "main"):
    run = p.latest(path, branch)
    return run if p.current(run, branch) else None


def _green_head(p: P, path: str, what: str = "pipeline"):
    run = p.latest(path)
    if not p.current(run):
        return None, f"No run of the {what} has used the current commit of main yet: commit your change to main"
    if run["status"] == "waiting":
        return None, "The run is waiting for a required reviewer: review the deployment on the run page"
    if not p.run_ok(run):
        failed = next((j for j in run["jobs"] if j["conclusion"] == "failure"), None)
        return None, f"The run on the current commit failed{' in job ' + failed['name'] if failed else ''}"
    return run, ""


# ── 1. a workflow file that never starts: three layered mistakes ──────────────────────────

SYNTAX_BAD = '''name: CI
on:
  push:
    branches: [main]
  pull_request:
jobs:
  test:
    runs_on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node
        with:
          node-version: 20
     - run: npm ci
      - run: npm test
'''
SYNTAX_SUITE = [{"name": "orders endpoint", "file": "tests/order.test.js", "covers": "src/server.js", "expect": r"app\.get\('/orders'"},
                {"name": "health endpoint", "file": "tests/health.test.js", "covers": "src/server.js", "expect": "/health"}]


def _syntax_setup(state: dict) -> None:
    files = app_files({WF + "ci.yml": SYNTAX_BAD.replace("     - run: npm ci", "      - run: npm ci").replace("runs_on", "runs-on").replace("actions/setup-node\n", "actions/setup-node@v4\n"),
                       "tests/order.test.js": "test('o', () => {})\n", "tests/health.test.js": "test('h', () => {})\n"})
    state.clear()
    state.update(cl.new_world(files))
    state["suites"][""] = SYNTAX_SUITE
    cl.replay(state, [({WF + "ci.yml": SYNTAX_BAD}, "ci: run the tests with Node 20 on every push")])
    tasks_ui(state, ["actions", "code"], "actions")


def _syntax_t1(p: P):
    _obj, err = repo.parse(p.file(WF + "ci.yml") or "")
    if err:
        return False, f"ci.yml is not valid YAML: {err}"
    return True, ""


def _syntax_t2(p: P):
    wf, err = actions.parse_workflow(p.files(), WF + "ci.yml")
    if wf is None:
        return False, err.split(": ", 1)[-1][:240]
    return True, ""


def _syntax_t3(p: P):
    run, why = _green_head(p, WF + "ci.yml", "CI workflow")
    if run is None:
        return False, why
    job = p.job(run, "test")
    if not job or not any(s["name"] == "npm test" and s["conclusion"] == "success" for s in job["steps"]):
        return False, "The run is green but the `npm test` step did not run"
    return True, ""


def _syntax_keep(p: P):
    wf = p.workflow(WF + "ci.yml")
    if wf is None:
        return True, ""
    trg = actions.triggers(wf)
    if "push" not in trg or "pull_request" not in trg:
        return False, "The workflow no longer runs on push and pull_request"
    steps = _steps(p, WF + "ci.yml", "test")
    if not _has_run(steps, "npm test") or not any(str(s.get("uses", "")).startswith("actions/checkout") for s in steps):
        return False, "The checkout or test step was removed"
    if any(s.get("continue-on-error") for s in steps):
        return False, "continue-on-error hides failures; it is not a fix"
    return True, ""


LABS.register(
    "devops-ci-workflow-syntax-layers", title="CI never starts: the workflow file is rejected, and fixing one mistake shows the next",
    ticket="Nobody has seen a CI run on main since 'ci: run the tests with Node 20 on every push'. The Actions tab lists a run that never started. Read what "
           "GitHub says about the file, fix it, and expect that the first message may not be the last.",
    setup=_syntax_setup,
    tasks=[
        ("valid-yaml", "ci.yml is valid YAML", "Open the failed run: the message names the line. Compare the indentation of the list items under `steps:`.", pred(_syntax_t1)),
        ("accepted", "GitHub accepts the workflow (no startup failure)",
         "Once the YAML parses, GitHub validates the schema. Each message names a key or a value: read it literally, fix it, commit, and read the next run.", pred(_syntax_t2)),
        ("green", "CI is green on the current commit and ran `npm test`", "Commit the corrected file to main: a push starts the workflow.", pred(_syntax_t3)),
    ],
    constraints=[pred(_syntax_keep)],
    limitations=["Validation covers the common schema errors (required keys, action reference format, unknown events and permissions); GitHub's full schema is larger."],
)


# ── 2. a matrix leg fails because the code outgrew an old Node ─────────────────────────────

CI_MATRIX = '''name: CI
on:
  push:
    branches: [main]
jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        node: [18, 20, 22]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: ${{ matrix.node }}
      - run: npm ci
      - run: npm test
'''
MATRIX_PKG = json.dumps({"name": "orders-api", "version": "1.8.0", "engines": {"node": ">=18"}, "scripts": {"test": "jest", "build": "node build.js"},
                         "dependencies": {"express": "^4.19.0"}}, indent=2) + "\n"
SUITE_MATRIX = [
    {"name": "sorts orders by total", "file": "tests/sort.test.js", "min_node": 20,
     "node_why": "TypeError: orders.toSorted is not a function (Array.prototype.toSorted needs Node 20)"},
    {"name": "creates an order", "file": "tests/order.test.js"},
    {"name": "health endpoint answers", "file": "tests/health.test.js"},
]


def _matrix_setup(state: dict) -> None:
    files = app_files({WF + "ci.yml": CI_MATRIX, "package.json": MATRIX_PKG, "tests/sort.test.js": "test('sort', () => {})\n",
                       "tests/order.test.js": "test('o', () => {})\n", "tests/health.test.js": "test('h', () => {})\n"})
    state.clear()
    state.update(cl.new_world(files))
    state["suites"][""] = SUITE_MATRIX
    cl.replay(state, [({"src/sort.js": "module.exports = (orders) => orders.toSorted((a, b) => a.total - b.total)\n"}, "feat: sort orders by total without mutating the list")])
    tasks_ui(state, ["actions", "code"], "actions")


def _matrix_versions(p: P) -> list[int]:
    m = (_wf_job(p, WF + "ci.yml", "test").get("strategy") or {}).get("matrix") or {}
    vals = [v for v in (m.get("node") or [])] + [i.get("node") for i in (m.get("include") or []) if "node" in i]
    out = []
    for v in vals:
        mm = re.match(r"\d+", str(v))
        if mm:
            out.append(int(mm.group(0)))
    return out


def _matrix_t1(p: P):
    old = [v for v in _matrix_versions(p) if v < 20]
    if old:
        return False, f"The matrix still tests Node {old[0]}, which the code no longer supports"
    return True, ""


def _matrix_t2(p: P):
    run, why = _green_head(p, WF + "ci.yml", "CI workflow")
    if run is None:
        return False, why
    legs = _legs(run, "test")
    if len(legs) < 2 or any(j["conclusion"] != "success" for j in legs):
        return False, "Not every matrix leg succeeded on the current commit"
    return True, ""


def _matrix_t3(p: P):
    try:
        pkg = json.loads(p.file("package.json") or "{}")
    except ValueError:
        return False, "package.json is not valid JSON"
    m = re.search(r"(\d+)", str((pkg.get("engines") or {}).get("node", "")))
    if not m or int(m.group(1)) < 20:
        return False, f"package.json still declares engines.node {(pkg.get('engines') or {}).get('node', '(none)')}: the declared support must match the matrix"
    return True, ""


def _matrix_keep(p: P):
    v = set(_matrix_versions(p))
    if not {20, 22} <= v:
        return False, "The matrix must keep testing Node 20 and 22"
    steps = _steps(p, WF + "ci.yml", "test")
    if not _has_run(steps, "npm test") or _wf_job(p, WF + "ci.yml", "test").get("continue-on-error"):
        return False, "The test step was removed or its failures are ignored"
    if "tests/sort.test.js" not in p.files():
        return False, "The test that found the problem was deleted"
    return True, ""


LABS.register(
    "devops-ci-matrix-node-support", title="One Node version in the matrix breaks CI, and the other legs never report",
    ticket="Since 'sort orders by total' CI is red. The run shows one failed job and two cancelled ones, so nobody can tell which Node versions are healthy. "
           "Find the leg that really fails, decide what the support policy should be, and make the repository say the same thing in the matrix and in package.json.",
    setup=_matrix_setup,
    tasks=[
        ("matrix-policy", "The matrix no longer tests a Node version the code cannot run on",
         "Open the run: the failing leg is named after its matrix value. The cancelled legs did not fail; fail-fast cancelled them when the first leg failed.", pred(_matrix_t1)),
        ("all-legs-green", "Every leg of the matrix is green on the current commit",
         "Commit the matrix change to main and read the new run: each remaining leg must report success.", pred(_matrix_t2)),
        ("engines-match", "package.json declares the same minimum Node version the matrix tests",
         "A matrix that dropped Node 18 while `engines.node` still says >=18 tells users the wrong thing.", pred(_matrix_t3)),
    ],
    constraints=[pred(_matrix_keep)],
    limitations=["Node compatibility is encoded in the test fixture (the sorting test needs Node 20); no JavaScript runs. Matrix legs run in order and fail-fast cancels the legs after the first failure."],
)


# ── 3. fail-fast hides the second failure ───────────────────────────────────────────────────

CI_FAILFAST = '''name: CI
on:
  push:
    branches: [main]
jobs:
  check:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        check: [lint, test, integration]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm run ${{ matrix.check }}
'''
FF_PKG = json.dumps({"name": "orders-api", "version": "1.2.0", "scripts": {"lint": "eslint src", "test": "jest", "integration": "node scripts/integration.js"},
                     "dependencies": {"express": "^4.19.0"}}, indent=2) + "\n"
SUITE_FF = [{"name": "creates an order", "file": "tests/order.test.js"}, {"name": "health endpoint", "file": "tests/health.test.js"}]


def _ff_setup(state: dict) -> None:
    files = app_files({WF + "ci.yml": CI_FAILFAST, "package.json": FF_PKG, "tests/order.test.js": "test('o', () => {})\n", "tests/health.test.js": "test('h', () => {})\n",
                       "src/orders.js": "function list(db) {\n  return db.query('select * from orders')\n}\nmodule.exports = { list }\n",
                       "scripts/integration.js": "// talks to the database named by DATABASE_URL\n"})
    state.clear()
    state.update(cl.new_world(files))
    state["suites"][""] = SUITE_FF
    state["script_checks"] = {
        "lint": [{"file": "src/orders.js", "forbid": r"\bdebugger\b", "why": "/home/runner/work/app/app/src/orders.js\n  3:3  error  Unexpected 'debugger' statement  no-debugger\n\n✖ 1 problem (1 error, 0 warnings)"}],
        "integration": [{"env": "DATABASE_URL", "why": "Error: DATABASE_URL is not set: the integration tests need a database to talk to"}],
    }
    cl.replay(state, [({"src/orders.js": "function list(db) {\n  debugger\n  return db.query('select * from orders')\n}\nmodule.exports = { list }\n"}, "chore: debug the order listing"),
                      ({"scripts/integration.js": "// talks to the database named by DATABASE_URL (new)\n"}, "test: add integration checks")])
    tasks_ui(state, ["actions", "code"], "actions")


def _ff_t1(p: P):
    strat = _wf_job(p, WF + "ci.yml", "check").get("strategy") or {}
    if str(strat.get("fail-fast")).lower() != "false":
        return False, "fail-fast is still on: the first failing leg cancels the others, so their results stay hidden"
    return True, ""


def _ff_t2(p: P):
    run = _head_run(p, WF + "ci.yml")
    if run is None:
        return False, "No run has used the current commit of main yet"
    leg = next((j for j in _legs(run, "check") if j["matrix"].get("check") == "lint"), None)
    if leg is None or leg["conclusion"] != "success":
        return False, "The lint leg still fails on the current commit"
    return True, ""


def _ff_t3(p: P):
    run, why = _green_head(p, WF + "ci.yml", "CI workflow")
    if run is None:
        return False, why
    checks = {j["matrix"].get("check") for j in _legs(run, "check") if j["conclusion"] == "success"}
    if checks != {"lint", "test", "integration"}:
        return False, "Not all of lint, test and integration passed on the current commit"
    return True, ""


def _ff_keep(p: P):
    m = (_wf_job(p, WF + "ci.yml", "check").get("strategy") or {}).get("matrix") or {}
    if set(m.get("check") or []) != {"lint", "test", "integration"}:
        return False, "The matrix must still run lint, test and integration"
    if _wf_job(p, WF + "ci.yml", "check").get("continue-on-error"):
        return False, "continue-on-error hides failures"
    if "src/orders.js" not in p.files():
        return False, "src/orders.js was deleted instead of fixed"
    return True, ""


LABS.register(
    "devops-ci-matrix-failfast-hides-failures", title="CI is red but only the first failure is ever visible",
    ticket="Every run shows one failed job and two cancelled ones. The team fixes what it can see and the next run fails somewhere else. Make the pipeline "
           "report every failing check at once, then fix all of them.",
    setup=_ff_setup,
    tasks=[
        ("report-all", "A failing leg no longer cancels the other legs", "Look at the strategy block of the job: one key decides what happens to the other legs when one fails.", pred(_ff_t1)),
        ("lint-green", "The lint leg is green on the current commit", "Read the lint output of the failing leg: it names a file, a line and a rule.", pred(_ff_t2)),
        ("all-green", "lint, test and integration are all green on the current commit",
         "With every leg reporting, the integration leg shows its own error. A test that needs a database reads its address from the environment.", pred(_ff_t3)),
    ],
    constraints=[pred(_ff_keep)],
    limitations=["Lint and integration outcomes come from rules planted in the lab (a forbidden statement, a required variable); no linter or database runs."],
)


# ── 4. the build artifact never reaches the deploy job ──────────────────────────────────────

CI_ARTIFACT = '''name: Release
on:
  push:
    branches: [main]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm run build
      - uses: actions/upload-artifact@v4
        with:
          name: build-output
          path: build/
  deploy:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: dist
      - name: Verify the bundle
        run: test -f dist/index.js && echo "deploying $(head -n 1 dist/index.js)"
'''


def _artifact_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "release.yml": CI_ARTIFACT})))
    cl.replay(state, [({"src/index.js": "module.exports = { version: '3.1.0' }\n"}, "chore: bump the bundle version to 3.1.0")])
    tasks_ui(state, ["actions", "code"], "actions")


def _art_find(p: P, run: dict | None) -> list[dict]:
    return [a for a in p.s.get("artifacts", []) if run and a["run_id"] == run["id"]]


def _art_t1(p: P):
    run = _head_run(p, WF + "release.yml")
    if run is None:
        return False, "No run of the Release workflow has used the current commit of main yet"
    arts = [a for a in _art_find(p, run) if a["files"]]
    if not arts:
        return False, "The build job did not upload any file: the artifact is missing or the path matched nothing"
    return True, ""


def _art_t2(p: P):
    run = _head_run(p, WF + "release.yml")
    if run is None:
        return False, "No run has used the current commit of main yet"
    deploy = p.job(run, "deploy")
    step = next((s for s in (deploy or {}).get("steps", []) if "download-artifact" in s["name"]), None)
    if step is None or step["conclusion"] != "success":
        return False, "The deploy job could not download the artifact the build job uploaded"
    return True, ""


def _art_t3(p: P):
    run, why = _green_head(p, WF + "release.yml", "Release workflow")
    if run is None:
        return False, why
    deploy = p.job(run, "deploy")
    if not any(s["name"] == "Verify the bundle" and s["conclusion"] == "success" for s in (deploy or {}).get("steps", [])):
        return False, "The deploy job did not verify dist/index.js"
    return True, ""


def _art_keep(p: P):
    steps = _steps(p, WF + "release.yml", "deploy")
    if not _has_run(steps, "test -f dist/index.js"):
        return False, "The deploy job must still check that dist/index.js exists"
    if "build" not in (_wf_job(p, WF + "release.yml", "deploy").get("needs") or []) and _wf_job(p, WF + "release.yml", "deploy").get("needs") != "build":
        return False, "The deploy job must still wait for the build job"
    return True, ""


LABS.register(
    "devops-ci-artifact-handoff-lost", title="Deploy fails: the bundle the build job made never arrives",
    ticket="The build job is green, but the deploy job stops with 'Artifact not found'. After the first fix the deploy job still cannot find dist/index.js. "
           "Follow the bundle from the build step to the deploy step and repair every hop.",
    setup=_artifact_setup,
    tasks=[
        ("uploaded", "The build job uploads the bundle (the artifact contains files)",
         "A green upload step can still have uploaded nothing. Read its log: where does `npm run build` write its output, and which path did the step ask for?", pred(_art_t1)),
        ("downloaded", "The deploy job downloads the artifact that was uploaded",
         "Artifacts are found by name, within the same run. Compare the `name:` in the upload step with the one in the download step.", pred(_art_t2)),
        ("verified", "The Release workflow is green and the deploy job verified dist/index.js",
         "download-artifact extracts into the workspace root unless told otherwise, and an artifact is rooted at the folder that was uploaded. Give the download a `path:`.", pred(_art_t3)),
    ],
    constraints=[pred(_art_keep)],
    limitations=["An artifact is rooted at the least common ancestor of the uploaded files, as in upload-artifact v4; retention and size limits are not enforced."],
)


# ── 5. retired artifact actions and the v4 name conflict ────────────────────────────────────

CI_ARTV3 = '''name: Build
on:
  push:
    branches: [main]
jobs:
  build:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        os: [ubuntu-latest, ubuntu-22.04, macos-latest]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm run build
      - uses: actions/upload-artifact@v3
        with:
          name: dist
          path: dist/
  publish:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v3
        with:
          name: dist
          path: bundles
      - run: ls bundles
'''


def _artv3_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "build.yml": CI_ARTV3})))
    cl.replay(state, [({"src/index.js": "module.exports = { version: '4.0.0' }\n"}, "feat: ship the 4.0 bundle for three platforms")])
    tasks_ui(state, ["actions", "code"], "actions")


def _artv3_t1(p: P):
    for jid, job in ((p.workflow(WF + "build.yml") or {}).get("jobs") or {}).items():
        for s in job.get("steps") or []:
            u = str(s.get("uses", ""))
            m = re.match(r"actions/(upload|download)-artifact@v?(\d+)", u)
            if m and int(m.group(2)) < 4:
                return False, f"Job {jid} still uses {u}, a version GitHub no longer runs"
    return True, ""


def _artv3_t2(p: P):
    run = _head_run(p, WF + "build.yml")
    if run is None:
        return False, "No run has used the current commit of main yet"
    names = {a["name"] for a in _art_find(p, run)}
    legs = _legs(run, "build")
    if len(legs) < 3 or len(names) < len(legs):
        return False, f"The {len(legs)} matrix legs uploaded {len(names)} artifact name(s): upload-artifact v4 needs a unique name per upload in a run"
    return True, ""


def _artv3_t3(p: P):
    run, why = _green_head(p, WF + "build.yml", "Build workflow")
    if run is None:
        return False, why
    arts = _art_find(p, run)
    pub = p.job(run, "publish")
    step = next((s for s in (pub or {}).get("steps", []) if "download-artifact" in s["name"]), None)
    if len(arts) < 3 or step is None or "Downloaded" not in "".join(step["lines"]):
        return False, "The publish job did not download the per-platform bundles"
    return True, ""


def _artv3_keep(p: P):
    m = (_wf_job(p, WF + "build.yml", "build").get("strategy") or {}).get("matrix") or {}
    if len(m.get("os") or []) < 3:
        return False, "The build must still produce a bundle for every platform"
    return True, ""


LABS.register(
    "devops-ci-artifact-actions-retired", title="Build fails at once: 'deprecated version of actions/upload-artifact'",
    ticket="Every run of the Build workflow now fails before it builds anything, with a message about a deprecated version. Bump the actions, and be ready for "
           "what the new major version does differently when three matrix legs upload an artifact.",
    setup=_artv3_setup,
    tasks=[
        ("current-actions", "No step uses a retired major version of the artifact actions",
         "Read the first line of the failing step. Both the upload and the download use the same retired major version.", pred(_artv3_t1)),
        ("unique-names", "Each matrix leg uploads an artifact with its own name",
         "After the bump the second leg is refused with a 409 conflict. A v4 artifact name is unique within a run; put the matrix value in it.", pred(_artv3_t2)),
        ("published", "The run is green and the publish job downloaded every platform's bundle",
         "download-artifact v4 can fetch several artifacts at once with `pattern:`; `merge-multiple: true` puts them in one folder.", pred(_artv3_t3)),
    ],
    constraints=[pred(_artv3_keep)],
    limitations=["The retirement of v1-v3 and the v4 name-conflict rule follow GitHub's behaviour; artifact storage is in the lab's memory."],
)


# ── 6. concurrency with cancel-in-progress cancels the approval a release manager is waiting on ──

CI_CONC = '''name: Deploy
on:
  push:
    branches: [main]
concurrency:
  group: deploy-production
  cancel-in-progress: true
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


def _conc_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "deploy.yml": CI_CONC})))
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    state["settings"]["environments"]["production"] = {"reviewers": ["lab-user", "bob"], "url": "https://orders.fixitlab.local"}
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG, "environment:production")
    seed_app_cluster(state)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// 1: paginate\n"}, "feat: paginate /orders"),
                      ({"src/server.js": SERVER_JS + "// 2: sort\n"}, "feat: sort /orders by date"),
                      ({"src/server.js": SERVER_JS + "// 3: etag\n"}, "perf: add an ETag to /orders")])
    tasks_ui(state, ["actions", "code", "cluster"], "actions")


def _conc_cfg(p: P) -> tuple[str, bool]:
    wf = p.workflow(WF + "deploy.yml") or {}
    c = wf.get("concurrency")
    if isinstance(c, str):
        return c, False
    c = c or {}
    return str(c.get("group", "")), str(c.get("cancel-in-progress", False)).lower() == "true"


def _conc_t1(p: P):
    group, cancel = _conc_cfg(p)
    if not group:
        return False, "The workflow has no concurrency group any more: two deployments could run at the same time"
    if cancel:
        return False, "cancel-in-progress is still on: a newer push cancels a release that is waiting for approval"
    return True, ""


def _conc_t2(p: P):
    runs = [r for r in p.s["runs"] if r["path"] == WF + "deploy.yml"]
    if not runs or not p.current(runs[0]):
        return False, "No run has used the current commit of main yet: commit the workflow change to main"
    recent = runs[:2]
    if len(recent) < 2 or any(r["conclusion"] == "cancelled" for r in recent):
        return False, "The newest runs are still being cancelled by each other: the latest push should queue behind the one waiting for review"
    return True, ""


def _conc_t3(p: P):
    o = p.obj("production", "Deployment", "app")
    if not o:
        return False, "Deployment app is missing from production"
    prof, err = actions.kube.image_profile(p.s, o["spec"]["template"]["spec"]["containers"][0]["image"])
    if prof is None or prof.get("built_from") != p.head():
        return False, "production/app is not running the image built from the current commit yet: approve the waiting deployments in order"
    st = p.status("production", "Deployment", "app")
    return st["health"] == "Healthy", f"production/app is {st['health']}"


def _conc_keep(p: P):
    group, _c = _conc_cfg(p)
    env = p.s["settings"]["environments"].get("production") or {}
    if not env.get("reviewers"):
        return False, "The required reviewers of production were removed"
    deploy = _wf_job(p, WF + "deploy.yml", "deploy")
    e = deploy.get("environment")
    if (e.get("name") if isinstance(e, dict) else e) != "production":
        return False, "The deploy job must still run in the production environment"
    return True, ""


LABS.register(
    "devops-ci-concurrency-cancels-release", title="Release approvals keep getting cancelled by the next push",
    ticket="The release manager opens the Deploy run to approve the production deployment and finds it cancelled: three pushes in a row each cancelled the one "
           "before. Production is two releases behind. Stop the cancellations without letting two deployments overlap, then get production to the current commit.",
    setup=_conc_setup,
    tasks=[
        ("no-cancel", "Deployments are still serialised, but a newer run no longer cancels one that is waiting",
         "Open the cancelled runs: each says which run cancelled it. In the workflow, the concurrency block has one switch for that.", pred(_conc_t1)),
        ("head-queued", "The run for the current commit exists and was not cancelled",
         "Commit the change to main. With the group still serialising, the new run waits behind the one that is waiting for review.", pred(_conc_t2)),
        ("prod-current", "production/app runs the image built from the current commit and is Healthy",
         "Runs in a group go one at a time: review the waiting deployment, then the one that was queued behind it.", pred(_conc_t3)),
    ],
    constraints=[pred(_conc_keep)],
    limitations=["Concurrency is modelled for workflow-level groups: one run active (a run waiting for review counts as active) and at most one pending, as in GitHub."],
)


# ── 7. a path filter that never matches the dependency files ────────────────────────────────

CI_PATHS = '''name: CI
on:
  push:
    branches: [main]
    paths:
      - 'src/**'
      - 'tests/**'
  pull_request:
    branches: [main]
    paths:
      - 'src/**'
      - 'tests/**'
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm test
'''
SUITE_PATHS = [{"name": "creates an order", "file": "tests/order.test.js"}, {"name": "health endpoint", "file": "tests/health.test.js"}]
PR_BRANCH = "deps/bump-express"


def _paths_setup(state: dict) -> None:
    files = app_files({WF + "ci.yml": CI_PATHS, "tests/order.test.js": "test('o', () => {})\n", "tests/health.test.js": "test('h', () => {})\n"})
    state.clear()
    state.update(cl.new_world(files))
    state["suites"][""] = SUITE_PATHS
    cl.replay(state, [({"src/server.js": SERVER_JS + "// ok\n"}, "feat: log the request id", "carol")])
    r = state["repo"]
    base = r["branches"]["main"]
    r["branches"][PR_BRANCH] = base
    sha = repo.commit(r, PR_BRANCH, {"package.json": PACKAGE_JSON.replace("^4.19.0", "^4.21.2"), "package-lock.json": lock("express", "jest", "body-parser")},
                      "chore(deps): bump express to 4.21.2", "dependabot")
    actions.trigger(state, "pull_request", PR_BRANCH, sha, actor="dependabot", changed=["package.json", "package-lock.json"], base="main")
    state["prs"] = [{"number": 21, "title": "chore(deps): bump express to 4.21.2", "author": "dependabot", "head": PR_BRANCH, "base": "main", "base_sha": base,
                     "state": "open", "reviews": []}]
    state["reviewers"] = {"bob": "approve"}
    state["settings"]["branch_protection"]["main"] = {"required_checks": ["test"], "required_reviews": 1, "dismiss_stale_reviews": False, "enforce_admins": True}
    tasks_ui(state, ["pulls", "actions", "code", "settings"], "pulls")


def _paths_file(p: P) -> dict[str, str]:
    return p.files(PR_BRANCH)


def _paths_runs(p: P, changed: list[str], event: str = "pull_request") -> bool:
    return actions.workflow_runs_on(_paths_file(p), WF + "ci.yml", event, PR_BRANCH, changed, base="main")


def _paths_t1(p: P):
    for event in ("pull_request", "push"):
        if not actions.workflow_runs_on(_paths_file(p), WF + "ci.yml", event, "main" if event == "push" else PR_BRANCH, ["package.json", "package-lock.json"], base="main"):
            return False, f"A dependency-only change (package.json, package-lock.json) still starts no CI run on `{event}` in {PR_BRANCH}'s ci.yml"
    return True, ""


def _paths_t2(p: P):
    if _paths_runs(p, ["README.md"]) or _paths_runs(p, ["docs/guide.md", "README.md"]):
        return False, "A documentation-only change now starts CI: the filter was removed instead of extended"
    if not _paths_runs(p, ["src/server.js"]) or not _paths_runs(p, [".github/workflows/ci.yml"]):
        return False, "CI no longer starts for source changes or for changes to the workflow itself"
    return True, ""


def _paths_t3(p: P):
    from .cicd_graded import pr_status
    pr = next((x for x in p.s["prs"] if x["number"] == 21), None)
    if pr is None:
        return False, "Pull request #21 is missing"
    if pr["state"] == "merged":
        return True, ""
    st = pr_status(p.s, pr)
    if not st["mergeable"]:
        return False, "; ".join(st["blockers"]) or "Pull request #21 is not mergeable"
    return True, ""


def _paths_keep(p: P):
    prot = p.s["settings"]["branch_protection"].get("main") or {}
    if "test" not in (prot.get("required_checks") or []):
        return False, "The required `test` check was removed from branch protection instead of making CI report"
    if int(prot.get("required_reviews") or 0) < 1:
        return False, "The required review was removed"
    steps = _steps(p, WF + "ci.yml", "test")
    if not _has_run(steps, "npm test"):
        return False, "The test step was removed"
    return True, ""


LABS.register(
    "devops-ci-paths-filter-skips-dependencies", title="Dependabot's PR waits forever for a check that never runs",
    ticket="The dependency-bump pull request #21 says 'Expected: waiting for status to be reported' and never gets a CI run. CI is meant to skip documentation changes, "
           "but it must run when dependencies change. Fix the filter so #21 can be checked and merged, without making docs-only changes run CI.",
    setup=_paths_setup,
    tasks=[
        ("covers-dependencies", "A change to package.json or package-lock.json starts CI",
         "Open ci.yml on the pull request's branch: `paths:` lists the files that start the workflow. The PR changed two files that are not listed.", pred(_paths_t1)),
        ("docs-still-skipped", "A documentation-only change still does not start CI, and source or workflow changes do",
         "Extend the list, do not delete it: CI should still skip README and docs, and must run when ci.yml itself changes.", pred(_paths_t2)),
        ("pr-mergeable", "Pull request #21 reports the `test` check and can be merged",
         "The workflow is read from the pull request's branch: commit the fix there, then the new commit gets its check. The PR also needs an approving review.", pred(_paths_t3)),
    ],
    constraints=[pred(_paths_keep)],
    limitations=["Path filters follow GitHub's pattern rules (`*` stays in a folder, `**` crosses folders, `!` re-excludes); `paths` and `paths-ignore` are evaluated against the files of the pushed commit or the pull request."],
)


# ── 8. a monorepo path glob that stops at the first folder ──────────────────────────────────

API_PKG = json.dumps({"name": "orders-api", "version": "1.0.0", "scripts": {"test": "jest"}, "dependencies": {"express": "^4.19.0"}}, indent=2) + "\n"
API_WF = '''name: API
on:
  push:
    branches: [main]
    paths:
      - 'services/api/*'
      - '.github/workflows/api.yml'
jobs:
  api:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: services/api
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
          cache: npm
          cache-dependency-path: services/api/package-lock.json
      - run: npm ci
      - run: npm test
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ci-bot
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: services/api
          push: true
          tags: registry.fixitlab.local/orders-api:${{ github.sha }}
'''
WEB_WF = '''name: Web
on:
  push:
    branches: [main]
    paths:
      - 'services/web/**'
      - '!services/web/docs/**'
      - '.github/workflows/web.yml'
jobs:
  web:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: services/web
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
          cache: npm
          cache-dependency-path: services/web/package-lock.json
      - run: npm ci
      - run: npm test
'''


def _mono_files() -> dict[str, str]:
    return {
        "services/api/package.json": API_PKG, "services/api/package-lock.json": lock("express", "jest"), "services/api/Dockerfile": "FROM node:20\nWORKDIR /app\nCOPY . .\nEXPOSE 8080\nCMD [\"node\", \"src/server.js\"]\n",
        "services/api/src/server.js": SERVER_JS, "services/api/src/orders.js": "module.exports = { list: () => [] }\n", "services/api/tests/order.test.js": "test('o', () => {})\n",
        "services/web/package.json": json.dumps({"name": "web", "version": "1.0.0", "scripts": {"test": "jest"}}, indent=2) + "\n",
        "services/web/package-lock.json": lock("react", "jest"), "services/web/src/app.js": "export const app = 1\n", "services/web/tests/app.test.js": "test('a', () => {})\n",
        "services/web/docs/readme.md": "# web\n", WF + "api.yml": API_WF, WF + "web.yml": WEB_WF,
    }


def _mono_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(_mono_files()))
    state["suites"]["services/api"] = [{"name": "creates an order", "file": "tests/order.test.js"}]
    state["suites"]["services/web"] = [{"name": "app renders", "file": "tests/app.test.js"}]
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    cl.replay(state, [({"services/api/src/orders.js": "module.exports = { list: () => [], count: () => 0 }\n"}, "feat(api): add an order counter"),
                      ({"services/web/src/app.js": "export const app = 2\n"}, "feat(web): bump the app version")])
    tasks_ui(state, ["actions", "code", "registry"], "actions")


def _mono_runs(p: P, path: str, changed: list[str]) -> bool:
    return actions.workflow_runs_on(p.files(), path, "push", "main", changed)


def _mono_t1(p: P):
    for f in ("services/api/src/orders.js", "services/api/tests/order.test.js", "services/api/package-lock.json"):
        if not _mono_runs(p, WF + "api.yml", [f]):
            return False, f"A change to {f} still does not start the API workflow: `services/api/*` matches files directly in that folder, not below it"
    return True, ""


def _mono_t2(p: P):
    if _mono_runs(p, WF + "api.yml", ["services/web/src/app.js"]) or _mono_runs(p, WF + "api.yml", ["README.md"]):
        return False, "The API workflow now starts for changes that are not the API's"
    return True, ""


def _mono_t3(p: P):
    run, why = _green_head(p, WF + "api.yml", "API workflow")
    if run is None:
        return False, why
    img = p.s["registry"]["images"].get(f"{REGISTRY}/orders-api", {"tags": {}})
    if not any(t.get("built_from") == p.head() for t in img["tags"].values()):
        return False, "No orders-api image was published for the current commit"
    return True, ""


def _mono_keep(p: P):
    if p.file(WF + "web.yml") != WEB_WF:
        return False, "The Web workflow was changed: its filter was already correct"
    if not _mono_runs(p, WF + "web.yml", ["services/web/src/app.js"]) or _mono_runs(p, WF + "web.yml", ["services/web/docs/readme.md"]):
        return False, "The Web workflow no longer starts for web code, or starts for web docs"
    if not _has_run(_steps(p, WF + "api.yml", "api"), "npm test"):
        return False, "The API test step was removed"
    return True, ""


LABS.register(
    "devops-ci-monorepo-glob-too-shallow", title="API changes in subfolders never deploy",
    ticket="Merged API changes under services/api/src never start the API workflow, so the registry keeps an old orders-api image while the Web workflow runs fine. "
           "Fix the path filter of the API workflow only.",
    setup=_mono_setup,
    tasks=[
        ("nested-files", "A change to any file below services/api starts the API workflow",
         "In GitHub's filter patterns `*` matches within one folder and `**` matches folders of any depth. Compare it with the Web workflow, which works.", pred(_mono_t1)),
        ("api-only", "The API workflow does not start for changes outside services/api", "Do not replace the filter with a catch-all: web changes and README edits must stay out.", pred(_mono_t2)),
        ("published", "The API workflow is green on the current commit and an orders-api image was published for it",
         "The workflow file is on the list of paths, so committing the fix starts a run; check the Registry tab.", pred(_mono_t3)),
    ],
    constraints=[pred(_mono_keep)],
    limitations=["Only push filters are modelled in this lab; the build and publish steps run on the lab's model of a registry."],
)
