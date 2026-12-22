"""Graded DevOps labs, part 2: monorepo working directories, flaky versus real test failures, required checks on a protected branch."""

from __future__ import annotations

import json
import re

from . import cicd_actions as actions
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, audit, pred
from .cicd_labs import LABS
from .cicd_labs_ci import PACKAGE_JSON, WF, lock, tasks_ui

# ── 4. a refactor moved the service; the workflow still points at the old folder ────────────

API_WF = '''name: API CI
on:
  push:
    branches: [main]
defaults:
  run:
    working-directory: backend
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
          cache: npm
          cache-dependency-path: backend/package-lock.json
      - name: Install
        run: npm ci
      - name: Test
        run: npm test
'''
WEB_WF = '''name: Web CI
on:
  push:
    branches: [main]
defaults:
  run:
    working-directory: services/web
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
          cache: npm
          cache-dependency-path: services/web/package-lock.json
      - name: Install
        run: npm ci
      - name: Test
        run: npm test
'''


def _svc(prefix: str, name: str) -> dict[str, str]:
    pkg = json.dumps({"name": name, "version": "1.0.0", "scripts": {"test": "jest"}}, indent=2) + "\n"
    return {f"{prefix}/package.json": pkg, f"{prefix}/package-lock.json": lock("jest"), f"{prefix}/src/index.js": f"module.exports = '{name}'\n",
            f"{prefix}/tests/{name}.test.js": "test('works', () => {})\n"}


def _mono_setup(state: dict) -> None:
    files = {WF + "api.yml": API_WF, WF + "web.yml": WEB_WF, "README.md": "# platform monorepo\n", **_svc("backend", "api"), **_svc("services/web", "web")}
    state.clear()
    state.update(cl.new_world(files))
    for d, key in (("backend", "api"), ("services/api", "api"), ("services/web", "web")):
        state["suites"][d] = [{"name": f"{key} works", "file": f"tests/{key}.test.js", "covers": "src/index.js", "expect": key}]
    moved = {f"services/api/{p.split('/', 1)[1]}": t for p, t in _svc("backend", "api").items()}
    cl.replay(state, [
        ({"backend/src/index.js": "module.exports = 'api'\n// token refresh\n"}, "feat: add the token refresh endpoint"),
        ({**{p: None for p in _svc("backend", "api")}, **moved}, "refactor: move backend to services/api"),
    ])
    tasks_ui(state, ["actions", "code"], "actions")


def _api_step(wf: dict | None, uses: str | None = None, run: str | None = None) -> dict | None:
    for s in (((wf or {}).get("jobs") or {}).get("test") or {}).get("steps", []):
        if uses and str(s.get("uses", "")).startswith(uses):
            return s
        if run and run in str(s.get("run", "")):
            return s
    return None


def _norm(d) -> str:
    return repo.norm_path("", str(d or ""))


def _mono_t1(p: P):
    wf = p.workflow(WF + "api.yml")
    step = _api_step(wf, uses="actions/setup-node")
    if step is None:
        return False, "The workflow has no setup-node step"
    w = step.get("with") or {}
    if not w.get("cache"):
        return True, ""
    dep = str(w.get("cache-dependency-path") or "")
    found = repo.glob_files(p.files(), dep) if dep else [x for x in ("package-lock.json", "yarn.lock") if x in p.files()]
    if not found:
        return False, f"cache-dependency-path '{dep}' does not match any file in the repository" if dep else "setup-node cannot find a lock file at the repository root"
    if not all(f.startswith("services/api/") for f in found):
        return False, "The dependency cache must be keyed on the API service's lockfile"
    return True, ""


def _mono_t2(p: P):
    wf = p.workflow(WF + "api.yml")
    if not wf:
        return False, "The workflow file is missing or invalid"
    default = (((wf.get("defaults") or {}).get("run") or {}).get("working-directory")) or (((wf["jobs"]["test"].get("defaults") or {}).get("run") or {}).get("working-directory"))
    for s in wf["jobs"]["test"]["steps"]:
        if "run" not in s:
            continue
        wd = _norm(s.get("working-directory") or default)
        if wd != "services/api":
            return False, f"The step '{s.get('name', s['run'])}' runs in '{wd or '.'}', but the API now lives in services/api"
    return True, ""


def _mono_t3(p: P):
    run = p.latest(WF + "api.yml")
    if not p.current(run):
        return False, "No API CI run has used the current commit of main yet"
    job = p.job(run, "test")
    if not job or job["conclusion"] != "success":
        failed = next((s for s in (job or {}).get("steps", []) if s["conclusion"] == "failure"), None)
        return False, f"The API CI run on the current commit fails{' at: ' + failed['name'] if failed else ''}"
    return True, ""


def _mono_keep(p: P):
    wf = p.workflow(WF + "api.yml")
    if _api_step(wf, run="npm test") is None:
        return False, "The test step was removed from the API workflow"
    web = p.file(WF + "web.yml")
    if web != WEB_WF:
        return False, "The web workflow was modified: this ticket is only about the API"
    run = p.latest(WF + "web.yml")
    if not p.current(run) or not p.run_ok(run):
        return False, "Web CI is not green on the current commit"
    return True, ""


LABS.register(
    "ci-wrong-working-directory", title="API CI fails after the backend folder was moved",
    ticket="After the refactor that moved backend/ to services/api/, API CI fails on every push. The web service, which lives next to it, is still green. "
           "Repair the API workflow without touching the web workflow or skipping the tests.",
    setup=_mono_setup,
    tasks=[
        ("cache-path", "setup-node finds the API lockfile for its dependency cache",
         "Read the first failing step of the run. setup-node with `cache: npm` looks for a lockfile; where is the API's lockfile now?", pred(_mono_t1)),
        ("working-directory", "Every `run` step of the API workflow runs in services/api",
         "`defaults.run.working-directory` applies to run steps only. A path that does not exist fails with an error from the runner itself.", pred(_mono_t2)),
        ("api-green", "API CI is green on the current commit of main",
         "Commit to main: the push starts both workflows. Only the API one must change.", pred(_mono_t3)),
    ],
    constraints=[pred(_mono_keep)],
    limitations=["Path filters (`on.push.paths`) and matrix builds are not modelled; both workflows run on every push to main."],
)


# ── 5. a flaky test and a real regression fail in the same run ─────────────────────────────

CI_FLAKY = '''name: CI
on:
  push:
    branches: [main]
  pull_request:
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
          cache: npm
      - run: npm ci
      - run: npm test
'''
PRICING_OK = "function total(items) {\n  const sum = items.reduce((a, i) => a + i.price * i.qty, 0)\n  return Math.round(sum * 100) / 100\n}\nmodule.exports = { total }\n"
PRICING_BAD = "function total(items) {\n  const sum = items.reduce((a, i) => a + i.price * i.qty, 0)\n  return sum\n}\nmodule.exports = { total }\n"
WS_FLAKY = ("test('websocket reconnects after a drop', async () => {\n  const ws = connect()\n  ws.drop()\n  await sleep(50)\n"
            "  expect(ws.connected).toBe(true)\n})\n")
SUITE_FLAKY = [
    {"name": "cart total is rounded to cents", "file": "tests/cart.test.js", "covers": "src/pricing.js", "expect": r"Math\.round",
     "why": "expected 24.99 but received 24.990000000000002"},
    {"name": "websocket reconnects after a drop", "file": "tests/ws-reconnect.test.js", "flaky": True, "flaky_every": 3, "flaky_phase": 1,
     "stable_when": r"waitFor\(", "flaky_why": "Exceeded timeout of 5000 ms for a test while waiting for the 'open' event"},
    {"name": "shipping is added to the total", "file": "tests/shipping.test.js", "covers": "src/shipping.js", "expect": "calcShipping"},
    {"name": "dark mode toggles", "file": "tests/theme.test.js", "covers": "src/theme.js", "expect": "darkMode"},
]


def _flaky_setup(state: dict) -> None:
    files = {WF + "ci.yml": CI_FLAKY, "package.json": PACKAGE_JSON, "package-lock.json": lock("express", "jest"),
             "jest.config.json": json.dumps({"testEnvironment": "node", "testPathIgnorePatterns": []}, indent=2) + "\n",
             "README.md": "# orders-api\n", "src/server.js": "module.exports = {}\n"}
    state.clear()
    state.update(cl.new_world(files))
    state["suites"][""] = SUITE_FLAKY
    cl.replay(state, [
        ({"src/pricing.js": PRICING_OK, "tests/cart.test.js": "test('rounds', () => {})\n", "tests/ws-reconnect.test.js": WS_FLAKY},
         "feat: cart totals rounded to cents"),
        ({"src/shipping.js": "function calcShipping() {}\nmodule.exports = { calcShipping }\n", "tests/shipping.test.js": "test('ship', () => {})\n"},
         "feat: shipping estimate", "bob"),
        ({"README.md": "# orders-api\n\nSee docs/.\n"}, "docs: link the docs folder", "carol"),
        ({"src/pricing.js": PRICING_BAD}, "perf: skip the rounding pass in totals", "dave"),
        ({"src/theme.js": "const darkMode = { enabled: false }\nmodule.exports = { darkMode }\n", "tests/theme.test.js": "test('theme', () => {})\n"},
         "feat: dark mode toggle", "carol"),
        ({"package.json": PACKAGE_JSON.replace('"version": "1.4.0"', '"version": "1.4.1"')}, "chore: bump the package version", "bob"),
        ({"README.md": "# orders-api\n\nSee docs/ and CONTRIBUTING.\n"}, "docs: mention CONTRIBUTING", "carol"),
        ({"package-lock.json": lock("express", "jest", "supertest")}, "chore: refresh the lockfile", "bob"),
    ])
    tasks_ui(state, ["actions", "code"], "actions")


def _ignored(p: P, test_file: str) -> bool:
    cfg = p.file("jest.config.json")
    try:
        pats = list((json.loads(cfg) if cfg else {}).get("testPathIgnorePatterns") or [])
    except ValueError:
        return False
    return any(re.search(x, "/" + test_file) for x in pats)


def _flaky_t1(p: P):
    ws = "tests/ws-reconnect.test.js"
    text = p.file(ws)
    if text is None:
        return False, "The flaky test file was deleted instead of fixed or quarantined"
    handled = _ignored(p, ws) or bool(re.search(r"waitFor\(", text))
    if not handled:
        return False, "tests/ws-reconnect.test.js still fails intermittently: it passes on some runs and times out on others for the same code"
    hidden = [t["file"] for t in SUITE_FLAKY if t["file"] != ws and _ignored(p, t["file"])]
    if hidden:
        return False, f"The ignore pattern also hides {hidden[0]}, which is a real test"
    return True, ""


def _flaky_t2(p: P):
    src = p.file("src/pricing.js") or ""
    if not re.search(r"Math\.round", src):
        return False, "cart.test.js fails on every run since 'perf: skip the rounding pass in totals': totals are no longer rounded to cents"
    return True, ""


def _flaky_t3(p: P):
    run = p.latest(WF + "ci.yml")
    if not p.current(run):
        return False, "No CI run has used the current commit of main yet"
    return (p.run_ok(run), "CI on the current commit still fails")


def _flaky_keep(p: P):
    for t in SUITE_FLAKY:
        if p.file(t["file"]) is None and t["file"] != "tests/ws-reconnect.test.js" and t["file"] in ("tests/shipping.test.js", "tests/theme.test.js", "tests/cart.test.js"):
            return False, f"{t['file']} was removed"
    if "darkMode" not in (p.file("src/theme.js") or ""):
        return False, "The dark-mode feature was reverted along with the regression: only the broken change should go"
    if "calcShipping" not in (p.file("src/shipping.js") or ""):
        return False, "The shipping feature was removed"
    if any(_ignored(p, f) for f in ("tests/cart.test.js", "tests/shipping.test.js", "tests/theme.test.js")):
        return False, "A real test is excluded from the run"
    return True, ""


LABS.register(
    "ci-flaky-vs-real-failure", title="Red CI: one flaky test and one real regression",
    ticket="CI on main has been red for a week and the team just clicks Re-run. Two tests fail in the latest run. Work out which failure is flaky and which is real "
           "from the run history, quarantine the flaky one narrowly, fix the real one, and keep everyone's other work.",
    setup=_flaky_setup,
    tasks=[
        ("flaky-handled", "The flaky websocket test is quarantined (or made deterministic) without hiding any real test",
         "Re-run the latest run and compare. A test that fails for some runs of the same code and passes on others is flaky; one that fails on every run since a commit is a regression.",
         pred(_flaky_t1)),
        ("regression-fixed", "The cart rounding regression is fixed",
         "Find the first red run that did not coincide with the flake, and the commit it ran. Undoing that one commit, or restoring its change, fixes it.", pred(_flaky_t2)),
        ("ci-green", "CI is green on the current commit of main",
         "Commit your fixes to main; the push starts CI.", pred(_flaky_t3)),
    ],
    constraints=[pred(_flaky_keep)],
    limitations=["Flakiness is deterministic in the lab: the websocket test fails on every third run of any commit, so re-runs reveal it reproducibly."],
)


# ── 6. a required check that never reports ────────────────────────────────────────────────

CI_PR = '''name: CI
on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
jobs:
  build:
    name: Build and test (node 20)
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm test
'''
SUITE_PR = [{"name": "orders endpoint", "file": "tests/order.test.js", "covers": "src/server.js", "expect": "orders"},
            {"name": "exports csv", "file": "tests/export.test.js", "covers": "src/export.js", "expect": "toCsv"}]


def _pr_setup(state: dict) -> None:
    files = {WF + "ci.yml": CI_PR.replace("    name: Build and test (node 20)\n", ""), "package.json": PACKAGE_JSON,
             "package-lock.json": lock("express", "jest"), "src/server.js": "app.get('/orders')\n", "tests/order.test.js": "test('o', () => {})\n"}
    state.clear()
    state.update(cl.new_world(files))
    state["suites"][""] = SUITE_PR
    cl.replay(state, [({WF + "ci.yml": CI_PR}, "ci: give the job a descriptive name", "carol")])
    r = state["repo"]
    base = r["branches"]["main"]
    r["branches"]["feature/csv-export"] = base
    sha = repo.commit(r, "feature/csv-export", {"src/export.js": "function toCsv(rows) {}\nmodule.exports = { toCsv }\n",
                                                 "tests/export.test.js": "test('csv', () => {})\n"}, "feat: CSV export of orders", "alice")
    actions.trigger(state, "pull_request", "feature/csv-export", sha, actor="alice")
    state["prs"] = [{"number": 12, "title": "feat: CSV export of orders", "author": "alice", "head": "feature/csv-export", "base": "main",
                     "base_sha": base, "state": "open", "reviews": []}]
    state["reviewers"] = {"bob": "approve"}
    state["settings"]["branch_protection"]["main"] = {"required_checks": ["build"], "required_reviews": 1, "dismiss_stale_reviews": True,
                                                      "enforce_admins": True}
    tasks_ui(state, ["pulls", "actions", "code", "settings"], "pulls")


def _pr(p: P) -> dict | None:
    return next((x for x in p.s["prs"] if x["number"] == 12), None)


def _pr_t1(p: P):
    from .cicd_graded import pr_status
    pr = _pr(p)
    prot = p.protection()
    if not prot.get("required_checks"):
        return False, "No status check is required any more: main must keep requiring the build and test job"
    st = pr_status(p.s, pr)
    bad = [b for b in st["blockers"] if b.startswith("Required status check")]
    return (not bad), (bad[0] if bad else "")


def _pr_t2(p: P):
    pr = _pr(p)
    head = p.head(pr["head"])
    n = sum(1 for r in pr["reviews"] if r["state"] == "approved" and r["sha"] == head)
    return (n >= 1), "Nobody has approved the latest commit of the pull request yet (ask a reviewer: reviews of older commits are dismissed)"


def _pr_t3(p: P):
    pr = _pr(p)
    if pr["state"] != "merged":
        return False, "Pull request #12 is not merged"
    run = p.latest(WF + "ci.yml")
    if not p.current(run) or not p.run_ok(run):
        return False, "CI on main after the merge is not green"
    return True, ""


def _pr_keep(p: P):
    prot = p.protection()
    wf = p.workflow(WF + "ci.yml") or {"jobs": {}}
    test_jobs = {str(j.get("name") or jid) for jid, j in wf["jobs"].items() if any("npm test" in str(s.get("run", "")) for s in j.get("steps", []))}
    if int(prot.get("required_reviews") or 0) < 1:
        return False, "Main no longer requires an approving review"
    if not prot.get("dismiss_stale_reviews"):
        return False, "Dismissing stale approvals was switched off"
    if not set(prot.get("required_checks") or []) & test_jobs or not set(prot.get("required_checks") or []) <= test_jobs:
        return False, "Required checks must be exactly jobs that run the tests"
    return True, ""


LABS.register(
    "ci-required-check-blocks-merge", title="Pull request stuck on 'Expected: waiting for status to be reported'",
    ticket="PR #12 has a green CI run, yet GitHub refuses to merge it because the required check `build` is 'expected'. Get the pull request merged the proper way, "
           "without switching branch protection off, lowering the review requirement or merging as an admin.",
    setup=_pr_setup,
    tasks=[
        ("required-check", "Every required check of main is reported by the pull request's latest commit",
         "Compare the names of the checks on the PR with the required check in Settings. A check is named after the job's `name:` (or its id when it has none).",
         pred(_pr_t1)),
        ("review", "A reviewer approved the latest commit of the pull request",
         "Request a review. Remember that main dismisses approvals when new commits are pushed to the branch.", pred(_pr_t2)),
        ("merged", "PR #12 is merged and CI on main is green",
         "Merge from the pull request page once nothing blocks it.", pred(_pr_t3)),
    ],
    constraints=[pred(_pr_keep)],
    limitations=["Reviews answer instantly, merges are squash-style file merges, and CODEOWNERS, merge queues and signed commits are not modelled."],
)
