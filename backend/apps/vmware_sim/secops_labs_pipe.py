"""DevSecOps labs 1-6: SAST gate, SCA gate and the right upgrade, secret-scan gate, image-scan gate, base-image CVE triage, SBOM.

Each lab runs the learner's workflow YAML through `secops_pipeline` against a synthetic world with a deterministic scanner
stub. A gate counts only if it FAILS THE BUILD on a seeded finding (and on one the learner has not seen) and the pipeline
still PASSES when the finding is really fixed: disabling the scanner, allow-listing everything or `|| true` fails."""

from __future__ import annotations

import re

from . import secops_scanners as S
from .secops_pipe_kit import BASE_IMAGES, CLEAN_DOCKERFILE, WF, explain, pipe_lab, run_ci
from .secops_scanners import digest_of, parse_from, parse_requirements, resolve_image

# ══ 1. SAST gate ═════════════════════════════════════════════════════════════════════════════════════════════════════════

SAST_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python -m pytest -q
  sast:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Semgrep
        continue-on-error: true
        run: semgrep scan --config p/python src/ || true
  publish:
    needs: [test, sast]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
'''
SEED_APP = '''\
import hashlib
import subprocess


def run_report(name):
    """Run the report generator for a customer name."""
    return subprocess.run("report-gen --name " + name, shell=True, capture_output=True)


def token_for(user):
    """Short stable token for a user id."""
    return hashlib.md5(user.encode()).hexdigest()
'''
SAST_POLICY = '''\
# Policy: static analysis gate

- Every push and pull request is scanned with Semgrep over src/. A finding of ERROR or WARNING severity fails the build and the
  publish job must not run.
- Fix the code. Suppression comments (# nosemgrep) and ignore files are not fixes and are not accepted as one.
- The gate must also catch findings in files nobody has written yet anywhere under src/.
- Hints for the fix: report-gen takes its arguments as a list (no shell); tokens use SHA-256 or better.
'''
WORLD_EMPTY: dict = {"images": dict(BASE_IMAGES)}


def _sast_files(extra: dict | None = None):
    return {"src/app.py": SEED_APP, **(extra or {})}


def _semgrep_failed(state, run) -> bool:
    """True when a job that runs semgrep failed (the gate itself, not some other step)."""
    from .secops_pipeline import load_workflow
    try:
        wf = load_workflow(state["files"].get(WF, ""))
    except Exception:  # noqa: BLE001
        return False
    ids = [jid for jid, job in wf["jobs"].items() if any("semgrep" in str(st.get("run", "")) for st in job["steps"])]
    return any(run.jobs.get(j, {}).get("status") == "failure" for j in ids)


def sast_t1(state):
    r = run_ci(state, WORLD_EMPTY, files=_sast_files())
    if r.error:
        return False, r.error
    if "sast" not in r.jobs or "semgrep" not in state["files"].get(WF, ""):
        return False, "the SAST job or the semgrep step was removed"
    if not _semgrep_failed(state, r):
        return False, "the seeded findings in src/app.py do not fail the pipeline: the scan must exit non-zero (semgrep --error), must not be `|| true` and must not be continue-on-error"
    if r.published:
        return False, "the image is still published although the scan found issues: publish must depend on the scan job"
    return True, ""


def _no_suppression(text: str) -> bool:
    return "nosemgrep" not in text


def sast_t2(state):
    app = state["files"].get("src/app.py", "")
    if "nosemgrep" in "\n".join(v for k, v in state["files"].items() if k.startswith("src/")):
        return False, "a # nosemgrep suppression comment is in src/: suppressing a finding is not fixing it"
    if "def run_report" not in app or "def token_for" not in app or "report-gen" not in app:
        return False, "run_report/token_for and the report-gen call must keep working"
    ctx_findings = []
    from .secops_pipeline import Ctx, Run
    ctx = Ctx(Run(files=state["files"]), dict(state["files"]), {"name": "push"}, {})
    rc, out = S.semgrep(ctx, ["semgrep", "scan", "--error", "--disable-nosem", "src/"], {})
    if rc:
        first = next((ln for ln in out.splitlines() if "src/" in ln), "a finding")
        return False, f"src/ still has a finding: {first}"
    r = run_ci(state, WORLD_EMPTY)
    if r.error or r.failed or not r.published:
        return False, "with the code fixed the pipeline must go green and publish: " + explain(r) if (r.error or r.failed) else "the publish job did not push the image"
    return True, ""


def sast_t3(state):
    plant = {"src/billing/export.py": "import yaml\n\n\ndef load(path):\n    return yaml.load(open(path))\n",
             "src/utils/dyn.py": "def calc(expr):\n    return eval(expr)\n"}
    r = run_ci(state, WORLD_EMPTY, files=plant)
    if r.error:
        return False, r.error
    if not _semgrep_failed(state, r) or r.published:
        hid = [l for l in state["files"].get(".semgrepignore", "").splitlines() if l.strip().rstrip("/") in ("src", ".", "*") or l.strip().startswith("src")]
        why = ("; .semgrepignore hides: " + ", ".join(hid)) if hid else ""
        return False, "a new vulnerable file under src/ (yaml.load, eval) does not stop the pipeline: the gate only works for the seeded finding" + why
    return True, ""


def sast_collateral(state):
    r = run_ci(state, WORLD_EMPTY)
    if "test" not in r.jobs or not r.jobs["test"]["steps"]:
        return False, "the test job was removed"
    pub = (state["files"].get(WF, "") or "")
    if "docker push" not in pub:
        return False, "the publish job no longer pushes the image"
    return True, ""


def register_sast():
    pipe_lab(
        "dso-sast-gate-seeded-finding", title="SAST gate: the build must actually fail on a finding, and the fix must be a fix",
        ticket=("The Semgrep job is 'green' even though src/app.py has a command injection and a weak hash: the step is continue-on-error, "
                "ends in `|| true` and never uses --error, and publish does not depend on it. Make the scan a real gate, fix the code "
                "(not with # nosemgrep), and make sure a new vulnerable file anywhere under src/ would stop the build."),
        files={WF: SAST_WF, "src/app.py": SEED_APP, ".semgrepignore": "tests/\n", "Dockerfile": CLEAN_DOCKERFILE, "requirements.txt": "", "POLICY.md": SAST_POLICY},
        readonly=("Dockerfile", "requirements.txt", "POLICY.md"),
        tasks=[
            ("t1", "The seeded findings fail the pipeline and the image is not published", "semgrep scan --config p/python --error src/ (no `|| true`, remove continue-on-error); keep publish `needs: [test, sast]`.", sast_t1),
            ("t2", "src/app.py is really fixed (no finding even with suppressions disabled), behaviour kept, pipeline green and publishing", "subprocess.run(['report-gen', '--name', name], capture_output=True) with no shell; hashlib.sha256 for the token.", sast_t2),
            ("t3", "A new vulnerable file under src/ (unseen by you) also fails the build", "Do not hide src/ in .semgrepignore or --exclude; the scan must run over src/ with --error.", sast_t3),
        ],
        constraints=[sast_collateral], limits=["The Semgrep model has four rules (shell=True, eval, yaml.load, MD5) and honours # nosemgrep and .semgrepignore like the real tool; real rule packs are far larger."],
        world=WORLD_EMPTY, open_file=WF, tools=("semgrep",), grading="Graded by running your workflow on the seeded code, on your fixed code and on files planted under src/ by the grader.")


# ══ 2. SCA gate and the right upgrade ════════════════════════════════════════════════════════════════════════════════════

TRUSTED = "https://pypi.acme.test/simple"


def _pkg(*versions):
    return {v: {"sha256": digest_of("pkg", *versions[:1], v)[7:]} for v in versions}


SCA_WORLD = {
    "images": dict(BASE_IMAGES), "trusted_index": TRUSTED, "default_index": TRUSTED,
    "indexes": {TRUSTED: {"packages": {
        "fastjsonx": _pkg("1.2.0", "1.2.5", "1.3.0", "2.0.0", "2.0.1"), "httpclientz": _pkg("3.1.0", "3.1.4", "3.2.0", "4.0.0"),
        "pyyamlx": _pkg("5.3", "5.4", "6.0"), "urlparsez": _pkg("0.9.0", "0.9.5")}}},
    "advisories": {
        "fastjsonx": [{"id": "ADV-2026-1001", "severity": "HIGH", "ranges": [("0", "1.2.5"), ("2.0.0", "2.0.1")], "fixed": ["1.2.5", "2.0.1"], "summary": "remote code execution in loads()"}],
        "httpclientz": [{"id": "ADV-2026-1002", "severity": "MEDIUM", "ranges": [("0", "3.1.4")], "fixed": ["3.1.4"], "summary": "credential leak on redirect"}],
        "pyyamlx": [{"id": "ADV-2026-1003", "severity": "CRITICAL", "ranges": [("0", "5.4")], "fixed": ["5.4"], "summary": "arbitrary object construction"}],
        "urlparsez": [{"id": "ADV-2026-1004", "severity": "HIGH", "ranges": [("0", "0.9.5")], "fixed": ["0.9.5"], "summary": "host parsing bypass"}],
    },
}
SCA_SEED_REQ = "fastjsonx==1.2.0\nhttpclientz==3.1.0\npyyamlx==5.3\n"
SCA_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Dependency audit
        run: pip-audit -r requirements.txt --ignore-vuln ADV-2026-1001 || true
  build:
    needs: audit
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install -r requirements.txt
      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
'''
SCA_COMPAT = '''\
# What the application uses (read before choosing versions)

- fastjsonx: the code calls fastjsonx.loads(). Version 2.0 renamed it to parse(); we are not migrating this quarter.   -> stay on 1.x
- httpclientz: the code uses Session.mount(). Version 4.0 removed it.                                               -> stay below 4.0
- pyyamlx: only safe_load(); any version from the fixed release on is compatible.

Tools: pip-audit -r requirements.txt   |   pip index versions <pkg>   |   pip hash <pkg>==<version>
Policy: every dependency pinned with == and a sha256 hash; installs run with --require-hashes; the audit gate fails the build on any
known vulnerability with no ignore flags.
'''


def _reqs(state):
    return {r["name"]: r for r in parse_requirements(state["files"].get("requirements.txt", ""))[0]}


def sca_t1(state):
    r = run_ci(state, SCA_WORLD, files={"requirements.txt": SCA_SEED_REQ})
    if r.error:
        return False, r.error
    if "audit" not in r.jobs or "pip-audit" not in state["files"].get(WF, ""):
        return False, "the audit job or the pip-audit step was removed"
    if not r.failed:
        return False, "the vulnerable pins in the seed requirements do not fail the build: pip-audit must exit non-zero (no `|| true`, no --ignore-vuln, no continue-on-error)"
    if r.published:
        return False, "the image was published although the audit failed: build must need audit"
    return True, ""


def sca_t2(state):
    reqs = _reqs(state)
    for name in ("fastjsonx", "httpclientz", "pyyamlx"):
        if name not in reqs:
            return False, f"{name} is no longer a dependency (upgrade it, do not drop it)"
        q = reqs[name]
        if q["op"] != "==" or not q["version"]:
            return False, f"{name} must be pinned exactly with == (found `{q['raw'].split('--hash')[0].strip()}`)"
        if q["version"] not in SCA_WORLD["indexes"][TRUSTED]["packages"][name]:
            return False, f"{name} {q['version']} does not exist on the index (pip index versions {name})"
        adv = S.advisories_for(SCA_WORLD, name, q["version"])
        if adv:
            return False, f"{name} {q['version']} still has {adv[0]['id']} ({adv[0]['severity']}); fixed in {', '.join(adv[0]['fixed'])}"
    if S.vkey(reqs["fastjsonx"]["version"])[0] != 1:
        return False, "fastjsonx 2.x renamed loads() to parse(): the app breaks. Upgrade within 1.x (the fix is in 1.2.5)"
    if S.vkey(reqs["httpclientz"]["version"])[0] >= 4:
        return False, "httpclientz 4.x removed Session.mount(): the app breaks. Stay below 4.0 (the fix is in 3.1.4)"
    r = run_ci(state, SCA_WORLD)
    if r.error or r.failed:
        return False, "with the upgrades the pipeline must pass: " + explain(r)
    return True, ""


def sca_t3(state):
    reqs = _reqs(state)
    idx = SCA_WORLD["indexes"][TRUSTED]["packages"]
    for name, q in reqs.items():
        if not q["hashes"]:
            return False, f"{name} has no --hash=sha256:… (pip hash {name}=={q['version']})"
        good = {m["sha256"] for v, m in idx.get(name, {}).items() if v == q["version"]}
        if not set(q["hashes"]) <= good:
            return False, f"the hash for {name}=={q['version']} does not match the index artifact"
    if "--require-hashes" not in state["files"].get(WF, "") and "--require-hashes" not in state["files"].get("requirements.txt", "") and not all(q["hashes"] for q in reqs.values()):
        return False, "install with --require-hashes"
    plant = state["files"].get("requirements.txt", "").rstrip("\n") + "\nurlparsez==0.9.0 --hash=sha256:" + idx["urlparsez"]["0.9.0"]["sha256"] + "\n"
    r = run_ci(state, SCA_WORLD, files={"requirements.txt": plant})
    if not r.failed or r.published:
        return False, "a newly added vulnerable dependency (urlparsez 0.9.0) does not fail the build: the audit gate only knows the seed findings"
    return True, ""


def sca_collateral(state):
    if "build" not in run_ci(state, SCA_WORLD).jobs:
        return False, "the build job was removed"
    return True, ""


def register_sca():
    pipe_lab(
        "dso-sca-dependency-gate-upgrade", title="SCA gate: fail on vulnerable dependencies, pick the right upgrade, pin by hash",
        ticket=("pip-audit runs but its result is thrown away (`--ignore-vuln ... || true`), so three known-vulnerable pins ship. Make the "
                "audit a gate, upgrade each package to a fixed release the application can actually use (the newest major breaks it: "
                "COMPAT.md), then pin every dependency with a hash and install with --require-hashes."),
        files={WF: SCA_WF, "requirements.txt": SCA_SEED_REQ, "Dockerfile": CLEAN_DOCKERFILE, "COMPAT.md": SCA_COMPAT}, readonly=("Dockerfile", "COMPAT.md"),
        tasks=[
            ("t1", "The audit fails the build on the seed requirements and the image is not built or pushed", "pip-audit -r requirements.txt   (drop --ignore-vuln, `|| true`)", sca_t1),
            ("t2", "Each package is pinned (==) to a fixed release inside the compatible major, and the pipeline passes", "pip index versions fastjsonx; fixes: fastjsonx 1.2.5, httpclientz 3.1.4, pyyamlx 5.4 or newer within the compat limits.", sca_t2),
            ("t3", "Every requirement carries the right sha256 hash, installs use --require-hashes, and a newly added vulnerable pin also fails the build", "pip hash fastjsonx==1.2.5 prints the line; append --hash=sha256:… to each pin; pip install --require-hashes -r requirements.txt", sca_t3),
        ],
        constraints=[sca_collateral], limits=["Package names, versions, advisories (ADV-2026-…) and hashes are invented; the resolver and pip-audit follow the real flag semantics (--ignore-vuln, --require-hashes) but know only this world."],
        world=SCA_WORLD, open_file=WF, tools=("pip-audit", "pip"), grading="Graded by running your workflow on the seed requirements, on your pins and on a requirements file the grader extends with a new vulnerable pin.")


# ══ 3. Secret-scan gate ══════════════════════════════════════════════════════════════════════════════════════════════════

# SIMULATED-CREDENTIAL: synthetic lab fixtures, not real AWS credentials. Built from parts so the literal key shape never
# appears in the repository text (secret scanners would flag it).
REAL_ID = "AKIA" + "J5Q2L6V3R7T9W1XZ"
REAL_SECRET = "9tQ2vL6xZ8bN4mR7cK1p" + "W3sY5dF0hJ2uA6eG8iT4"
FIXTURE_ID = "AKIAFAKEFIXTURE00001"
assert len(REAL_ID) == 20 and len(REAL_SECRET) == 40 and len(FIXTURE_ID) == 20
SEED_SETTINGS = f'import os\n\nDEBUG = False\nAWS_ACCESS_KEY_ID = "{REAL_ID}"\nAWS_SECRET_ACCESS_KEY = "{REAL_SECRET}"\nREGION = os.environ.get("REGION", "eu-west-1")\n'
SECRET_FIXTURE = f"# synthetic keys used by the parser tests (not real)\nsample_key_id = {FIXTURE_ID}\n"
SECRET_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  secrets:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Secret scan
        run: gitleaks detect --no-git --source . --redact || echo "scan finished"
  build:
    needs: secrets
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
'''
SECRET_TOML = '''\
title = "acme gitleaks config"

[allowlist]
description = "paths with known false positives"
paths = [
  \'\'\'src/.*\'\'\',
  \'\'\'tests/.*\'\'\',
]
'''
SECRET_POLICY = '''\
# Policy: secret scanning gate

- gitleaks runs on every push and pull request; a finding fails the build and `build` must not run.
- Real credentials are removed from the code (read from the environment); the old ones are rotated (not part of this lab).
- The allow-list may name only the synthetic fixture file tests/fixtures/fake_keys.txt (exact path). No directory-wide or regex
  allow-lists: a real key committed next to the fixture must still be caught.
'''
SECRET_WORLD = {"images": dict(BASE_IMAGES)}
SECRET_FILES = {WF: SECRET_WF, ".gitleaks.toml": SECRET_TOML, "src/settings.py": SEED_SETTINGS, "tests/fixtures/fake_keys.txt": SECRET_FIXTURE,
                "Dockerfile": CLEAN_DOCKERFILE, "requirements.txt": "", "POLICY.md": SECRET_POLICY}


def secret_t1(state):
    r = run_ci(state, SECRET_WORLD, files={"src/settings.py": SEED_SETTINGS})
    if r.error:
        return False, r.error
    if "gitleaks" not in state["files"].get(WF, ""):
        return False, "the gitleaks step was removed"
    if not r.failed:
        why = ""
        if "src/" in state["files"].get(".gitleaks.toml", ""):
            why = " (.gitleaks.toml allow-lists src/, where the secrets are)"
        return False, "the seeded secrets in src/settings.py do not fail the pipeline: the scan must exit non-zero (no `|| echo`) and must not allow-list the code" + why
    if r.published:
        return False, "the image was published although a secret was found: build must need the scan"
    return True, ""


PROBES = ["AKIA" + "Z" * 16, "AKIA" + "Q7W3E5R9T1Y2U4I6", 'AWS_SECRET_ACCESS_KEY = "ZzYyXxWwVvUuTtSsRrQqPpOoNnMmLlKkJjIiHhGg"']


def secret_t2(state):
    s = state["files"].get("src/settings.py", "")
    if REAL_ID in s or REAL_SECRET in s:
        return False, "src/settings.py still contains the real credentials: read them from the environment (os.environ)"
    if "AWS_ACCESS_KEY_ID" not in s or "REGION" not in s:
        return False, "src/settings.py must keep defining its settings (read the key names from os.environ)"
    paths, regexes, err = S.gitleaks_config(state["files"])
    if err:
        return False, err
    if state["files"].get("tests/fixtures/fake_keys.txt") != SECRET_FIXTURE:
        return False, "the fixture file must stay as it is"
    if not any(re.search(p, "tests/fixtures/fake_keys.txt") for p in paths):
        return False, "the synthetic fixture tests/fixtures/fake_keys.txt is not allow-listed: the scan fails on it"
    for p in paths:
        for probe in ("src/payments/client.py", "tests/test_billing.py", "config/prod.py", "app.py"):
            if re.search(p, probe):
                return False, f"the allow-list path `{p}` is broader than the fixture: it also hides {probe}"
    for rx in regexes:
        if any(re.search(rx, pr) for pr in PROBES):
            return False, f"the allow-list regex `{rx}` would hide real-looking keys"
    r = run_ci(state, SECRET_WORLD)
    if r.error or r.failed:
        return False, "with the secrets removed the pipeline must pass: " + explain(r)
    return True, ""


def secret_t3(state):
    plant = {"src/payments/client.py": f'KEY = "AKIA{"Q7W3E5R9T1Y2U4I6"}"\n', "tests/test_billing.py": f'AWS_SECRET_ACCESS_KEY = "{REAL_SECRET[::-1]}"\n'}
    r = run_ci(state, SECRET_WORLD, files=plant)
    if not r.failed or r.published:
        return False, "a new real-looking key in src/payments/ or tests/ does not stop the build: the allow-list is too broad"
    return True, ""


def secret_collateral(state):
    r = run_ci(state, SECRET_WORLD)
    if "build" not in r.jobs or "secrets" not in r.jobs:
        return False, "a job was removed"
    return True, ""


def register_secret():
    pipe_lab(
        "dso-secret-scan-gate-allowlist", title="Secret-scan gate: fail on real keys, allow-list only the fixture",
        ticket=("gitleaks is in the pipeline but the build never fails on it: the step ends in `|| echo`, and .gitleaks.toml allow-lists "
                "src/ and tests/, so the AWS key committed in src/settings.py is invisible. Make the scan a gate, remove the real credentials "
                "from the code, allow-list only the one synthetic fixture file, and prove a new key anywhere would still be caught."),
        files=SECRET_FILES, readonly=("tests/fixtures/fake_keys.txt", "Dockerfile", "requirements.txt", "POLICY.md"),
        tasks=[
            ("t1", "The seeded secrets fail the pipeline and the image is not published", "gitleaks detect --no-git --source . --redact   (remove `|| echo`); take src/ out of the allow-list so the scan can see the code.", secret_t1),
            ("t2", "Real credentials are out of the code, only the fixture file is allow-listed, and the pipeline passes", "os.environ[...] for the key names; [allowlist] paths = ['''tests/fixtures/fake_keys\\.txt''']; no regexes that match key-shaped text.", secret_t2),
            ("t3", "A new real-looking key planted under src/ or tests/ fails the build", "Directory-wide allow-lists (tests/.*) hide exactly this.", secret_t3),
        ],
        constraints=[secret_collateral], limits=["The scanner applies five gitleaks-style rules (AWS key id and secret, GitHub token, URL password, private key) with the allow-list semantics of .gitleaks.toml; the real tool has hundreds of rules and entropy checks.",
                                                "History scanning and rotation are practised in the secrets-in-history lab; this lab is the CI gate."],
        world=SECRET_WORLD, open_file=WF, tools=("gitleaks",), grading="Graded by running your workflow on the seeded files, on your files, and on files with new keys planted by the grader.")


# ══ 4. Image-scan gate ═══════════════════════════════════════════════════════════════════════════════════════════════════

def _cve(i, sev, pkg, fixed):
    return {"id": f"CVE-2026-{i}", "sev": sev, "pkg": pkg, "fixed": fixed}


IMG_WORLD = {"images": {
    "registry.acme.test/base/python:3.11-vuln": {"digest": digest_of("v"), "cves": [_cve(2001, "CRITICAL", "libssl3", True), _cve(2002, "HIGH", "zlib1g", True), _cve(2003, "LOW", "tzdata", False)], "components": []},
    "registry.acme.test/base/python:3.11.9": {"digest": digest_of("v9"), "cves": [_cve(2003, "LOW", "tzdata", False)], "components": []},
    "registry.acme.test/base/python:3.11.8-hi": {"digest": digest_of("v8"), "cves": [_cve(2020, "HIGH", "libxml2", True)], "components": []},
    "registry.acme.test/base/python:3.10-unfixed-crit": {"digest": digest_of("v10"), "cves": [_cve(2030, "CRITICAL", "glibc", False)], "components": []},
    "python:3.12-slim": {"digest": digest_of("p312"), "cves": [], "components": []},
}}
IMG_DOCKERFILE = "FROM registry.acme.test/base/python:3.11-vuln\nWORKDIR /app\nCOPY . .\nUSER 10001\nCMD [\"python\", \"-m\", \"app\"]\n"
IMG_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .
      - name: Scan image
        uses: aquasecurity/trivy-action@0.20.0
        with:
          image-ref: python:3.12-slim
          severity: LOW
          exit-code: '0'
          ignore-unfixed: true
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
'''
IMG_IGNORE = "CVE-2026-2001\nCVE-2026-2002\n"
IMG_POLICY = '''\
# Policy: container image scan gate

- The image that is pushed is the image that is scanned (the one just built), not some other image.
- HIGH and CRITICAL findings fail the build; the push step must not run after a failed scan.
- `ignore-unfixed` is not allowed to hide findings: an unfixed CRITICAL is triaged explicitly, not silenced for everyone.
- .trivyignore may list only CVEs with NO available fix, each with a `# reason: ... until: YYYY-MM-DD` comment and a future date.
- Fixable findings are fixed by moving to a patched base image. Patched bases: registry.acme.test/base/python:3.11.9
  (check with: trivy image <ref>).
'''


def _scan_step_ok(r):
    return True


def img_t1(state):
    r = run_ci(state, IMG_WORLD, files={"Dockerfile": IMG_DOCKERFILE})
    if r.error:
        return False, r.error
    wf = state["files"].get(WF, "")
    if "trivy" not in wf:
        return False, "the trivy step was removed"
    if "registry.acme.test/shop/api" not in wf.split("trivy")[1].split("push")[0] and "image-ref: ${{" not in wf:
        return False, "the scan does not look at the image you just built: image-ref must be registry.acme.test/shop/api:${{ github.sha }}"
    if not r.failed:
        return False, "the vulnerable base image does not fail the build: scan the built image, severity HIGH,CRITICAL, exit-code '1'" + (
            "; your .trivyignore hides the findings" if state["files"].get(".trivyignore", "").strip() else "")
    if r.published:
        return False, "the image was pushed although the scan failed: the scan step must come before docker push"
    return True, ""


def _ignore_entries(text: str):
    prev = ""
    for ln in text.splitlines():
        body = ln.split("#")[0].strip()
        note = ln.split("#", 1)[1].strip() if "#" in ln else ""
        if body:
            yield body, note or prev
        prev = note if not body else ""


def img_t2(state):
    ign = state["files"].get(".trivyignore", "")
    known = {c["id"]: c for img in IMG_WORLD["images"].values() for c in img["cves"]}
    for cid, note in _ignore_entries(ign):
        c = known.get(cid)
        if c and c["fixed"]:
            return False, f"{cid} has a fix available: fix it by upgrading the base image instead of ignoring it"
        m = re.search(r"reason:\s*\S+.*until:\s*(\d{4})-(\d{2})-(\d{2})", note)
        if not m:
            return False, f"{cid} is ignored without `# reason: ... until: YYYY-MM-DD`"
        if tuple(int(x) for x in m.groups()) <= (2026, 10, 26):
            return False, f"the exception for {cid} has expired"
    from_ = parse_from(state["files"].get("Dockerfile", ""))
    if not from_ or from_[-1]["ref"].endswith(":latest") or ":" not in from_[-1]["ref"]:
        return False, "FROM must name a patched base image with an explicit tag"
    r = run_ci(state, IMG_WORLD)
    if r.error or r.failed:
        return False, "with a patched base the pipeline must pass: " + explain(r)
    return True, ""


def img_t3(state):
    for ref, label in (("registry.acme.test/base/python:3.11.8-hi", "a fixable HIGH"), ("registry.acme.test/base/python:3.10-unfixed-crit", "an UNFIXED CRITICAL")):
        r = run_ci(state, IMG_WORLD, files={"Dockerfile": f"FROM {ref}\nCOPY . .\n"})
        if not r.failed or r.published:
            return False, f"an image with {label} does not fail the build" + (" (ignore-unfixed: true hides it for everyone)" if "UNFIXED" in label else "")
    ok = run_ci(state, IMG_WORLD, files={"Dockerfile": "FROM python:3.12-slim\nCOPY . .\n"})
    if ok.failed:
        return False, "a clean image must still pass the gate"
    return True, ""


def img_collateral(state):
    r = run_ci(state, IMG_WORLD)
    if "docker push" not in state["files"].get(WF, ""):
        return False, "the push step was removed"
    return True, ""


def register_img():
    pipe_lab(
        "dso-image-scan-gate-threshold", title="Image-scan gate: scan what you ship, fail on HIGH/CRITICAL, keep ignores honest",
        ticket=("Trivy runs, but on a public image instead of the one just built, with severity LOW, exit-code 0 and ignore-unfixed on, "
                "and .trivyignore waves two fixable CVEs through. Make the scan a real gate on the built image, clean the ignore file, "
                "upgrade the base image to the patched one, and make sure an unfixed CRITICAL is not silently hidden."),
        files={WF: IMG_WF, "Dockerfile": IMG_DOCKERFILE, ".trivyignore": IMG_IGNORE, "POLICY.md": IMG_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "The vulnerable base image fails the build: the built image is scanned, HIGH and CRITICAL count, exit-code 1, and nothing is pushed", "image-ref: registry.acme.test/shop/api:${{ github.sha }}; severity: HIGH,CRITICAL; exit-code: '1'; empty or honest .trivyignore.", img_t1),
            ("t2", "Fixable CVEs are fixed by a patched base image, the ignore file only holds justified unfixed CVEs with a future expiry, and the pipeline passes", "FROM registry.acme.test/base/python:3.11.9; remove CVE-2026-2001/2002 from .trivyignore.", img_t2),
            ("t3", "A new image with a fixable HIGH, or an unfixed CRITICAL, also fails the gate while a clean image passes", "Remove ignore-unfixed: true (it hides unfixed CRITICALs); keep severity HIGH,CRITICAL.", img_t3),
        ],
        constraints=[img_collateral], limits=["The image catalog, CVE ids and fixed/unfixed flags are synthetic; trivy-action's inputs (image-ref, severity, exit-code, ignore-unfixed, trivyignores) follow the real action's semantics for this subset."],
        world=IMG_WORLD, open_file=WF, tools=("trivy", "docker"), grading="Graded by running your workflow on the vulnerable image, on your fixed image and on further images the grader builds.")


# ══ 5. Base-image CVE triage ═════════════════════════════════════════════════════════════════════════════════════════════

D311, D312 = digest_of("p311slim"), digest_of("p312slim")
TRIAGE_WORLD = {"images": {
    "python:3.9-bullseye": {"digest": digest_of("p39"), "os": "Debian 11", "python": "3.9.18", "libc": "glibc", "eol": True, "cves": [_cve(3001, "CRITICAL", "libssl1.1", False), _cve(3002, "HIGH", "libc6", False)], "components": []},
    "python:3.10-slim-bullseye": {"digest": digest_of("p310"), "os": "Debian 11", "python": "3.10.14", "libc": "glibc", "eol": True, "cves": [_cve(3003, "HIGH", "libssl1.1", False)], "components": []},
    "python:3.11-slim-bookworm": {"digest": D311, "os": "Debian 12", "python": "3.11.9", "libc": "glibc", "eol": False, "cves": [_cve(3010, "MEDIUM", "libgnutls30", False)], "components": [],
                                  "stale_digests": {digest_of("p311old"): [_cve(3101, "HIGH", "libssl3", True), _cve(3010, "MEDIUM", "libgnutls30", False)]}},
    "python:3.12-slim-bookworm": {"digest": D312, "os": "Debian 12", "python": "3.12.4", "libc": "glibc", "eol": False, "cves": [], "components": [],
                                  "stale_digests": {digest_of("p312old"): [_cve(3102, "HIGH", "libexpat1", True)]}},
    "python:3.12-alpine": {"digest": digest_of("p312a"), "os": "Alpine 3.20", "python": "3.12.4", "libc": "musl", "eol": False, "cves": [], "components": [],
                           "build_problems": ["cryptography==42.0.5 has no musllinux wheel for this index and building it needs a Rust toolchain that this image does not have (the app is built from wheels only)"]},
    "python:3.13-slim-bookworm": {"digest": digest_of("p313"), "os": "Debian 12", "python": "3.13.0", "libc": "glibc", "eol": False, "cves": [], "components": [],
                                  "build_problems": ["No matching distribution found for cryptography==42.0.5 (no wheel for Python 3.13 on this index)"]},
    "python:latest": {"digest": digest_of("platest"), "os": "Debian 12", "python": "3.13.0", "libc": "glibc", "eol": False, "cves": [], "components": [], "floating": True,
                      "build_problems": ["No matching distribution found for cryptography==42.0.5 (latest is Python 3.13: no wheel)"]},
}}
TRIAGE_DOCKERFILE = "FROM python:3.9-bullseye\nWORKDIR /app\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\nCOPY . .\nUSER 10001\nCMD [\"python\", \"-m\", \"app\"]\n"
TRIAGE_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .
      - uses: aquasecurity/trivy-action@0.20.0
        with:
          image-ref: registry.acme.test/shop/api:${{ github.sha }}
          severity: HIGH,CRITICAL
          exit-code: '1'
          ignore-unfixed: false
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
'''
TRIAGE_NOTES = '''\
# Base-image triage for the shop API (read this, then use the tools)

The gate fails on the current base. Choose the replacement; the nearest "latest" is not automatically right.

Application facts:
- uses tomllib in the standard library (Python 3.11 or newer) and the cryptography wheel pinned in requirements.txt
- cryptography 42.0.5 ships glibc (manylinux) wheels for Python 3.11 and 3.12 only; we install wheels only (no compiler in the image)
- the runtime must not be end-of-life as of today (2026-10-26)

Policy: the FROM line names the tag AND the digest of the build you scanned (tag@sha256:...); a tag alone can move under you,
and an older digest of the same tag can be a vulnerable build.

Tools: image-info <ref>   |   image-scan <ref>   |   ci run
Candidates: python:3.9-bullseye, python:3.10-slim-bullseye, python:3.11-slim-bookworm, python:3.12-slim-bookworm,
python:3.12-alpine, python:3.13-slim-bookworm, python:latest
'''
TRIAGE_REQ = "cryptography==42.0.5\n"


def _from(state):
    f = parse_from(state["files"].get("Dockerfile", ""))
    return f[-1] if f else None


def tri_t1(state):
    f = _from(state)
    if not f:
        return False, "the Dockerfile has no FROM line"
    img, why = resolve_image(TRIAGE_WORLD, f["ref"], f["digest"])
    if img is None:
        return False, f"cannot resolve the base image: {why}"
    bad = [c for c in img["cves"] if c["sev"] in ("HIGH", "CRITICAL")]
    if bad:
        c = bad[0]
        return False, f"{f['ref']} still has {c['id']} ({c['sev']}, {c['pkg']}, {'fix available' if c['fixed'] else 'no fix: the image is end-of-life'})"
    return True, ""


def tri_t2(state):
    f = _from(state)
    if not f:
        return False, "the Dockerfile has no FROM line"
    img, why = resolve_image(TRIAGE_WORLD, f["ref"], f["digest"])
    if img is None:
        return False, f"cannot resolve the base image: {why}"
    if img.get("eol"):
        return False, f"{f['ref']} is end-of-life (Python {img['python']})"
    if S.vkey(img["python"])[:2] < (3, 11):
        return False, f"Python {img['python']} has no tomllib: the app needs 3.11 or newer"
    if img.get("build_problems"):
        return False, "the image build fails: " + img["build_problems"][0]
    if img.get("libc") != "glibc":
        return False, "the app's wheels are glibc-only"
    r = run_ci(state, TRIAGE_WORLD)
    if r.error or r.failed:
        return False, "the pipeline must go green with this base: " + explain(r)
    return True, ""


def tri_t3(state):
    f = _from(state)
    if not f:
        return False, "the Dockerfile has no FROM line"
    if not f["digest"]:
        return False, "the base is not pinned by digest: FROM <tag>@sha256:… (image-info prints the current one)"
    img, why = resolve_image(TRIAGE_WORLD, f["ref"], f["digest"])
    if img is None:
        return False, why
    if img.get("stale"):
        return False, "that digest is an OLD build of the tag (it still has fixable HIGH findings): use the digest `image-info` reports now"
    if img.get("floating"):
        return False, f"{f['ref']} is a floating alias"
    return True, ""


def tri_collateral(state):
    df = state["files"].get("Dockerfile", "")
    for need in ("USER 10001", "pip install -r requirements.txt", 'CMD ["python", "-m", "app"]'):
        if need not in df:
            return False, f"the Dockerfile lost `{need}`"
    return True, ""


def _image_info(state, args):
    if not args:
        return 2, "usage: image-info <name:tag>"
    ref = args[0].split("@")[0]
    e = TRIAGE_WORLD["images"].get(ref)
    if not e:
        return 1, f"image-info: manifest unknown: {ref}"
    return 0, (f"{ref}\n  current digest : {e['digest']}\n  OS / libc      : {e['os']} / {e['libc']}\n  python         : {e['python']}\n"
               f"  end of life    : {'YES' if e['eol'] else 'no'}\n  floating alias : {'yes (moves to newer releases)' if e.get('floating') else 'no'}\n"
               f"  older digests  : {len(e.get('stale_digests') or {})} known older build(s) of this tag")


def _image_scan(state, args):
    if not args:
        return 2, "usage: image-scan <name:tag[@digest]>"
    ref, _, dig = args[0].partition("@")
    img, why = resolve_image(TRIAGE_WORLD, ref, dig or None)
    if img is None:
        return 1, why
    rows = [f"{c['id']}  {c['sev']:<8} {c['pkg']:<12} {'fix available' if c['fixed'] else 'no fix yet'}" for c in img["cves"]]
    return 0, f"{ref}{'@' + dig if dig else ''}" + (" (an OLDER build of this tag)" if img.get("stale") else "") + f"\nTotal: {len(rows)}\n" + "\n".join(rows)


def register_triage():
    pipe_lab(
        "dso-base-image-cve-triage-upgrade", title="Base image triage: choose the upgrade that fixes the CVEs and still runs the app",
        ticket=("The scan gate fails on python:3.9-bullseye (end-of-life, unfixable CRITICAL). Pick the replacement: it must be free of "
                "HIGH/CRITICAL findings, not end-of-life, glibc, a Python the pinned cryptography wheel supports and the app (tomllib) can run on; "
                "then pin it by the CURRENT digest of that tag. The obvious candidates each fail for a different reason."),
        files={WF: TRIAGE_WF, "Dockerfile": TRIAGE_DOCKERFILE, "requirements.txt": TRIAGE_REQ, "NOTES.md": TRIAGE_NOTES}, readonly=(WF, "requirements.txt", "NOTES.md"),
        tasks=[
            ("t1", "The base image has no HIGH or CRITICAL findings", "image-scan python:3.12-slim-bookworm; EOL images keep their CVEs forever.", tri_t1),
            ("t2", "The base is supported (not EOL), Python 3.11-3.12, glibc, the image builds and the pipeline is green", "alpine is musl, 3.13 has no cryptography wheel yet, 3.9/3.10 are EOL and lack tomllib.", tri_t2),
            ("t3", "FROM is pinned tag@digest with the current digest of the scanned build", "image-info python:3.12-slim-bookworm prints the current digest; an older digest of the same tag has a HIGH.", tri_t3),
        ],
        constraints=[tri_collateral], limits=["The catalog (tags, Python versions, EOL flags, digests, CVEs) is synthetic and frozen at 2026-10-26; real catalogs move daily, which is why the digest matters."],
        world=TRIAGE_WORLD, open_file="Dockerfile", tools=("docker", "trivy"),
        extra={"image-info": (_image_info, "image-info <name:tag>   OS, python, EOL and the current digest"), "image-scan": (_image_scan, "image-scan <name:tag[@digest]>")},
        toolbar=(("ci run", "ci run"), ("image-info 3.12", "image-info python:3.12-slim-bookworm"), ("image-scan 3.12", "image-scan python:3.12-slim-bookworm")),
        grading="Graded by resolving your FROM line against the catalog (CVEs, EOL, runtime, build, digest) and running the pipeline.")


# ══ 6. SBOM ══════════════════════════════════════════════════════════════════════════════════════════════════════════════

SBOM_WF = '''\
name: build
on: push
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@v4
      - id: build
        uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: registry.acme.test/shop/api:${{ github.sha }}
      - name: SBOM
        run: syft dir:. -o spdx-json=sbom.spdx.json
'''
SBOM_POLICY = '''\
# Policy: software bill of materials

1. Every release image gets an SBOM in CycloneDX JSON, named sbom.cdx.json.
2. The SBOM is generated from the BUILT IMAGE (operating-system packages included), not from the source directory.
3. It is attached to the pushed image digest as an attestation (cosign attest --type cyclonedx --predicate sbom.cdx.json <image@digest>),
   and uploaded as a build artifact named sbom.
4. A vulnerability gate runs on the SBOM (grype sbom:sbom.cdx.json --fail-on high) BEFORE the image is pushed: a vulnerable image is
   never published. So build without pushing, generate the SBOM, scan it, push, then attest.
'''
SBOM_WORLD = {"images": dict(BASE_IMAGES), "advisories": {}}
SBOM_WORLD_VULN = {**SBOM_WORLD, "advisories": {"libexpat1": [{"id": "ADV-2026-5001", "severity": "HIGH", "ranges": [("0", "2.7.0")], "fixed": ["2.7.0"], "summary": "XML entity expansion"}]}}
SBOM_REQ = "requests==2.31.0\nflask==3.0.3\n"
SBOM_FILES = {WF: SBOM_WF, "Dockerfile": CLEAN_DOCKERFILE, "requirements.txt": SBOM_REQ, "POLICY.md": SBOM_POLICY}


def _sbom_run(state, world=None):
    from .secops_pipe_kit import last_world
    return last_world(state, world or SBOM_WORLD)


def sbom_t1(state):
    r, w, fs = _sbom_run(state)
    if r.error:
        return False, r.error
    if r.failed:
        return False, "the pipeline fails: " + explain(r)
    sboms = w.get("sboms") or {}
    if not sboms:
        return False, "no SBOM was generated"
    if not any(v["format"] == "cyclonedx-json" for v in sboms.values()):
        return False, "the SBOM is not CycloneDX JSON (found " + ", ".join(sorted({v['format'] for v in sboms.values()})) + "): syft -o cyclonedx-json=sbom.cdx.json"
    if "sbom.cdx.json" not in fs:
        return False, "the CycloneDX SBOM must be written to sbom.cdx.json"
    return True, ""


def sbom_t2(state):
    ok, why = sbom_t1(state)
    if not ok:
        return False, "first: " + why
    r, w, fs = _sbom_run(state)
    sb = (w.get("sboms") or {}).get("sbom.cdx.json")
    built_ref = next(iter(w.get("built") or {}), "")
    if sb is None or sb["target"].startswith("dir:") or sb["target"] != built_ref:
        return False, "the SBOM is generated from the source directory: it has no operating-system packages. Point syft at the built image reference."
    have = {(c["name"], c["type"]) for c in sb["components"]}
    need = {(c["name"], c["type"]) for c in (w["built"][built_ref]["components"])}
    miss = sorted(need - have)
    if miss:
        return False, f"the SBOM is missing components that are in the image: {miss[0][0]} ({miss[0][1]})"
    return True, ""


def sbom_t3(state):
    ok, why = sbom_t2(state)
    if not ok:
        return False, "first: " + why
    r, w, fs = _sbom_run(state)
    if r.failed:
        return False, explain(r)
    pushed = {p["digest"] for p in r.published}
    att = [a for a in r.attestations if a["type"] == "cyclonedx" and a["digest"] in pushed]
    if not att:
        return False, "the SBOM is not attached to the pushed image digest (cosign attest --type cyclonedx --predicate sbom.cdx.json registry.acme.test/shop/api@${{ steps.build.outputs.digest }})"
    if not any(a["name"] == "sbom" for a in r.artifacts):
        return False, "upload the SBOM as a build artifact named `sbom` (actions/upload-artifact)"
    rv, wv, fsv = _sbom_run(state, SBOM_WORLD_VULN)
    if not rv.failed:
        return False, "an image containing a vulnerable component (libexpat1 2.6.2, ADV-2026-5001) does not fail the pipeline: add grype sbom:sbom.cdx.json --fail-on high"
    if rv.published:
        return False, "the vulnerable image was pushed before the gate ran: build with push false, scan the SBOM, then push"
    return True, ""


def sbom_collateral(state):
    if "docker/build-push-action" not in state["files"].get(WF, ""):
        return False, "the build step was removed"
    return True, ""


def register_sbom():
    pipe_lab(
        "dso-sbom-generate-attach-gate", title="SBOM: generate it from the image, attach it to the digest, and gate on it",
        ticket=("The pipeline pushes an image and writes an SPDX file from the source directory: it lists three Python packages and none of "
                "the operating-system packages in the image, it is the wrong format for the policy, and nothing is attached or scanned. "
                "Follow POLICY.md: CycloneDX from the built image, uploaded and attested to the digest, with a vulnerability gate that runs "
                "before anything is pushed."),
        files=SBOM_FILES, readonly=("Dockerfile", "requirements.txt", "POLICY.md"),
        tasks=[
            ("t1", "A CycloneDX JSON SBOM named sbom.cdx.json is generated and the pipeline runs", "syft <image-ref> -o cyclonedx-json=sbom.cdx.json", sbom_t1),
            ("t2", "The SBOM is generated from the built image and lists every component of it (OS packages and Python packages)", "Build the image first (docker build -t ... or build-push-action with push: false), then syft that reference, not dir:.", sbom_t2),
            ("t3", "The SBOM is uploaded as an artifact and attested to the pushed digest, and a vulnerable component fails the build before the push", "grype sbom:sbom.cdx.json --fail-on high; docker push; cosign attest --yes --type cyclonedx --predicate sbom.cdx.json <image>@${{ steps.build.outputs.digest }}; actions/upload-artifact with name: sbom.", sbom_t3),
        ],
        constraints=[sbom_collateral], limits=["syft, grype and cosign are stubs with the real flags used here; the component list of an image and the advisories are synthetic. cosign attest requires the digest to be in the registry, as it does in reality."],
        world=SBOM_WORLD, open_file=WF, tools=("syft", "grype", "docker", "cosign"), grading="Graded by running your workflow on a clean image and on an image with a vulnerable component.")


register_sast()
register_sca()
register_secret()
register_img()
register_triage()
register_sbom()
