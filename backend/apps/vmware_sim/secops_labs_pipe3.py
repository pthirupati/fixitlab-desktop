"""DevSecOps labs 13-19: Dockerfile lint gate (hadolint), Terraform scanning (checkov) with a justified exception, kube-linter
hardening, Pod Security Admission `restricted`, Kyverno enforcement, licence compliance, pre-commit secret hooks with a CI
backstop. Each runs the learner's files through the deterministic tool models in `secops_scanners2/3` and the pipeline model."""

from __future__ import annotations

import copy
import re

import yaml

from . import secops_scanners2 as S2
from . import secops_scanners3 as S3
from .secops_git import AWS_ID, AWS_SECRET
from .secops_pipe_kit import BASE_IMAGES, CLEAN_DOCKERFILE, PUSH_MAIN, WF, explain, pipe_lab, run_ci, tool_cmd
from .secops_pipeline import TOOLS, Ctx, Run, WorkflowError, load_workflow

PY_BASE = "registry.acme.test/base/python:3.12-slim"
PRIV_KEY = "-----BEGIN " + "RSA PRIVATE KEY-----"


def _wf_texts(state) -> str:
    return state["files"].get(WF, "")


def _jobs_running(state, tool_word: str) -> list[str]:
    try:
        wf = load_workflow(_wf_texts(state))
    except WorkflowError:
        return []
    return [jid for jid, job in wf["jobs"].items() if any(tool_word in str(st.get("run", "")) for st in job["steps"])]


def _job_failed(run, ids: list[str]) -> bool:
    return any(run.jobs.get(j, {}).get("status") == "failure" for j in ids)


def _tool(state, world: dict, name: str, args: list[str], files: dict | None = None, drop: tuple = ()) -> tuple[int, str]:
    fs = dict(state["files"])
    fs.update(files or {})
    for d in drop:
        fs.pop(d, None)
    ctx = Ctx(Run(files=fs), fs, PUSH_MAIN, copy.deepcopy(world))
    ctx.job = "grader"
    return TOOLS[name](ctx, [name] + args, {})


def _cmd(world: dict, name: str, help_text: str):
    return (tool_cmd(world, name), help_text)


def _no_bypass(text: str) -> str:
    """'' when a workflow keeps no `|| true` / continue-on-error escape hatch, else the reason."""
    if re.search(r"\|\|\s*true", text):
        return "a `|| true` makes the step pass whatever the tool says"
    if "continue-on-error" in text:
        return "continue-on-error: true lets the job go green when the step fails"
    return ""


# ══ 13. Dockerfile lint gate (hadolint) ══════════════════════════════════════════════════════════════════════════════════

H_IMAGES = {**BASE_IMAGES, "registry.acme.test/base/python:latest": BASE_IMAGES[PY_BASE]}
H_WORLD: dict = {"images": H_IMAGES}
H_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Hadolint
        continue-on-error: true
        run: hadolint --failure-threshold error Dockerfile || true
  build:
    needs: lint
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t registry.acme.test/shop/web:${{ github.sha }} .
      - run: docker push registry.acme.test/shop/web:${{ github.sha }}
'''
H_BAD = '''\
FROM registry.acme.test/base/python:latest
RUN apt-get update && apt-get install -y curl git
RUN pip install flask gunicorn
ADD . /app
WORKDIR /app
USER root
CMD gunicorn -b 0.0.0.0:8000 app:app
'''
H_CFG = "# temporary while we fix the Dockerfile (JIRA-881)\nignored:\n  - DL3008\n  - DL3013\n  - DL3042\nfailure-threshold: error\n"
H_POLICY = '''\
# Dockerfile policy

- hadolint runs on every push and pull request over the Dockerfile and a finding of warning level or above fails the build.
- No `# hadolint ignore=` comments and no `ignored:` list in .hadolint.yaml for the rules this policy covers.
- Base images are pinned to a version tag (or digest); the container does not run as root; local files are copied with COPY;
  OS and Python packages are pinned; CMD uses the JSON (exec) form so signals reach the process.
- The image must still build and be published by the build job.
'''


def _h_run(state, world=H_WORLD, **kw):
    return run_ci(state, world, **kw)


def h_t1(state):
    r = _h_run(state, files={"Dockerfile": H_BAD})
    if r.error:
        return False, r.error
    ids = _jobs_running(state, "hadolint")
    if not ids:
        return False, "no job runs hadolint any more: keep the lint job and make it a gate"
    bypass = _no_bypass(_wf_texts(state))
    if bypass:
        return False, bypass
    if not _job_failed(r, ids):
        return False, "the lint job is green although the Dockerfile has warnings and an ADD: use --failure-threshold warning (or info) and remove the escape hatches"
    if r.published:
        return False, "the image was published although linting failed: build must `needs` the lint job"
    return True, ""


def _last_user(df: str):
    last = None
    for ln in df.splitlines():
        m = re.match(r"\s*USER\s+(\S+)", ln, re.I)
        if m:
            last = m.group(1).split(":")[0]
    return last


def h_t2(state):
    df = state["files"].get("Dockerfile", "")
    if "hadolint ignore" in df:
        return False, "a `# hadolint ignore` comment hides a finding instead of fixing it"
    rc, out = _tool(state, H_WORLD, "hadolint", ["--failure-threshold", "warning", "Dockerfile"])
    if rc:
        return False, "hadolint still reports: " + next((ln for ln in out.splitlines() if "Dockerfile:" in ln), out)
    rc, out = _tool(state, H_WORLD, "hadolint", ["--failure-threshold", "warning", "Dockerfile"], drop=(".hadolint.yaml",))
    if rc:
        return False, "the Dockerfile is only clean because .hadolint.yaml hides findings: " + next((ln for ln in out.splitlines() if "Dockerfile:" in ln), out)
    user = _last_user(df)
    if user is None or user in ("root", "0"):
        return False, "the container still runs as root: set USER to a numeric non-root id"
    rc, out = _tool(state, H_WORLD, "docker", ["build", "-t", "registry.acme.test/shop/web:test", "."])
    if rc:
        return False, "the image no longer builds: " + out.splitlines()[0]
    if "gunicorn" not in df or "app:app" not in df:
        return False, "the image must still start gunicorn app:app"
    return True, ""


def h_t3(state):
    ok, why = h_t2(state)
    if not ok:
        return False, "fix the Dockerfile first: " + why
    r = _h_run(state)
    if r.error or r.failed or not r.published:
        return False, "with the Dockerfile fixed the pipeline must go green and publish: " + explain(r)
    ids = _jobs_running(state, "hadolint")
    df = state["files"]["Dockerfile"]
    variants = {
        "an unpinned base image (FROM ...:latest)": df.replace(PY_BASE, "registry.acme.test/base/python:latest"),
        "an unpinned pip package": df.rstrip("\n") + "\nRUN pip install --no-cache-dir requests\n",
        "a container that runs as root": df.rstrip("\n") + "\nUSER root\n",
        "an ADD of local files": df.rstrip("\n") + "\nADD notes.txt /app/notes.txt\n",
    }
    for label, text in variants.items():
        if text == df:
            continue
        rv = _h_run(state, files={"Dockerfile": text})
        if not _job_failed(rv, ids) or rv.published:
            return False, f"a regression is not stopped by the pipeline: {label}"
    return True, ""


def h_collateral(state):
    text = _wf_texts(state)
    if "docker push" not in text or "docker build" not in text:
        return False, "the build job must still build and push the image"
    try:
        wf = load_workflow(text)
    except WorkflowError as exc:
        return False, str(exc)
    needs = wf["jobs"].get("build", {}).get("needs")
    needs = [needs] if isinstance(needs, str) else list(needs or [])
    if not any(n in _jobs_running(state, "hadolint") for n in needs):
        return False, "build must still depend on the job that runs hadolint"
    return True, ""


def register_hadolint():
    pipe_lab(
        "dso-dockerfile-hadolint-gate", title="Dockerfile lint gate: hadolint that blocks, and a Dockerfile that passes it honestly",
        ticket=("The lint job runs hadolint with `--failure-threshold error`, `|| true` and continue-on-error, and .hadolint.yaml ignores three rules 'temporarily', "
                "so a Dockerfile with `FROM ...:latest`, `USER root`, an ADD and unpinned packages ships every day. Make the gate real, fix the Dockerfile "
                "without ignore comments, and prove the gate catches regressions you have not seen."),
        files={WF: H_WF, "Dockerfile": H_BAD, ".hadolint.yaml": H_CFG, "requirements.txt": "flask==3.0.3\ngunicorn==22.0.0\n", "POLICY.md": H_POLICY},
        readonly=("requirements.txt", "POLICY.md"),
        tasks=[
            ("t1", "The lint job fails on the current Dockerfile, publishes nothing, and has no `|| true` or continue-on-error", "hadolint --failure-threshold warning Dockerfile as a plain step; keep `needs: lint` on build.", h_t1),
            ("t2", "The Dockerfile is clean at warning level with and without .hadolint.yaml, runs as a numeric non-root USER, still builds and starts gunicorn app:app", "Pin the base tag, pin apt packages (curl=7.88.1-10+deb12u5), `pip install --no-cache-dir -r requirements.txt`, COPY instead of ADD, USER 10001, CMD [\"gunicorn\", ...].", h_t2),
            ("t3", "The pipeline is green and publishes with the fixed Dockerfile, and a floating base tag, an unpinned pip package, USER root or an ADD each stop it", "Remove the ignored: list from .hadolint.yaml (or delete the file): a config that ignores DL3013 or DL3006 lets those regressions through.", h_t3),
        ],
        constraints=[h_collateral],
        limits=["The hadolint model implements ten rules (DL3002, 3006, 3007, 3008, 3009, 3013, 3015, 3020, 3025, 3042) with hadolint's ids and wording; the real tool has about a hundred and uses ShellCheck for RUN lines.",
                "docker build is a model: the base image must exist in the lab registry, nothing is executed."],
        world=H_WORLD, open_file=WF, tools=("docker",), extra={"hadolint": _cmd(H_WORLD, "hadolint", "hadolint [--failure-threshold LEVEL] [--ignore DLxxxx] Dockerfile")},
        toolbar=(("hadolint", "hadolint --failure-threshold warning Dockerfile"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by running your pipeline on the original Dockerfile, your fixed Dockerfile and four regression variants the grader writes.")


# ══ 14. Terraform scanning (checkov) with one justified exception ════════════════════════════════════════════════════════

TF_MAIN = '''\
resource "aws_s3_bucket" "assets" {
  bucket = "acme-shop-assets"
  acl    = "public-read"
}

resource "aws_s3_bucket" "site" {
  bucket = "acme-shop-marketing-site"
  acl    = "public-read"

  server_side_encryption_configuration {
    rule {
      apply_server_side_encryption_by_default {
        sse_algorithm = "AES256"
      }
    }
  }

  logging {
    target_bucket = "acme-shop-logs"
  }
}

resource "aws_security_group" "bastion" {
  name = "bastion"

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_db_instance" "orders" {
  identifier          = "orders"
  engine              = "postgres"
  publicly_accessible = true
}

resource "aws_ebs_volume" "data" {
  availability_zone = "eu-west-1a"
  size              = 100
}

resource "aws_instance" "app" {
  ami           = "ami-0abcdef1234567890"
  instance_type = "t3.medium"
}
'''
TF_WF = '''\
name: infra
on: [push, pull_request]
permissions:
  contents: read
jobs:
  iac-scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Checkov
        run: checkov -d infra --framework terraform --soft-fail
  apply:
    needs: iac-scan
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make apply
'''
TF_POLICY = '''\
# IaC policy

- Every push and pull request is scanned with checkov over infra/; a failed check fails the pipeline and `apply` does not run.
- Fix findings in the code. Global suppression (`--skip-check`, `--soft-fail`, `|| true`) is not allowed.
- ONE approved exception: the marketing site bucket `site` is intentionally public (ticket SEC-1423). Suppress CKV_AWS_20 for that
  resource only, with an inline comment that carries the ticket:  #checkov:skip=CKV_AWS_20:public static website, SEC-1423
- Do not remove or rename resources. The bastion must stay reachable by SSH from the office network 10.0.0.0/8.
'''
TF_WORLD: dict = {}


def _tf_scan(state, files=None, skip=None):
    fs = dict(state["files"])
    fs.update(files or {})
    return S2.checkov_scan(fs, "infra", skip)


def tf_t1(state):
    r = run_ci(state, TF_WORLD, files={"infra/main.tf": TF_MAIN})
    if r.error:
        return False, r.error
    ids = _jobs_running(state, "checkov")
    if not ids:
        return False, "no job runs checkov any more"
    text = _wf_texts(state)
    bypass = _no_bypass(text)
    if bypass:
        return False, bypass
    for flag in ("--soft-fail", "--skip-check"):
        if flag in text:
            return False, f"{flag} turns the gate off: findings must fail the build"
    if not _job_failed(r, ids):
        return False, "the IaC scan job is green although infra/main.tf has failed checks"
    if r.jobs.get("apply", {}).get("status") == "success":
        return False, "apply ran although the scan failed: apply must `needs` the scan job"
    return True, ""


def tf_t2(state):
    res = _tf_scan(state)
    if res["failed"]:
        f = res["failed"][0]
        return False, f"{f['id']} still fails for {f['resource']} ({f['file']}:{f['start']}): {f['title']}"
    inline = [s for s in res["skipped"] if s.get("inline")]
    bad = [s for s in inline if not (s["id"] == "CKV_AWS_20" and s["resource"] == "aws_s3_bucket.site")]
    if bad:
        return False, f"{bad[0]['id']} is suppressed for {bad[0]['resource']}: only CKV_AWS_20 on aws_s3_bucket.site is an approved exception"
    site = [s for s in inline if s["resource"] == "aws_s3_bucket.site"]
    if not site:
        return False, "aws_s3_bucket.site fails CKV_AWS_20 and the approved exception is not recorded: add #checkov:skip=CKV_AWS_20:... inside the resource"
    if "SEC-1423" not in site[0]["by"]:
        return False, "the exception must name the ticket: #checkov:skip=CKV_AWS_20:public static website, SEC-1423"
    return True, ""


def tf_collateral(state):
    res = S2.checkov_scan(dict(state["files"]), "infra")
    names = {r["resource"] for r in res["passed"] + res["failed"] + res["skipped"]}
    for need in ("aws_s3_bucket.assets", "aws_s3_bucket.site", "aws_security_group.bastion", "aws_db_instance.orders", "aws_ebs_volume.data", "aws_instance.app"):
        if need not in names:
            return False, f"resource {need} was removed or renamed"
    tf = "\n".join(v for k, v in state["files"].items() if k.startswith("infra/") and k.endswith(".tf"))
    blocks = [r for k, v in state["files"].items() if k.startswith("infra/") and k.endswith(".tf") for r in S2.parse_tf(k, v)]
    site = next((r for r in blocks if r["name"] == "site"), None)
    if site is None or _s(site["attrs"].get("acl")) != "public-read":
        return False, "the marketing site bucket must stay public-read (it serves the public website)"
    bastion = next((r for r in blocks if r["name"] == "bastion"), None)
    cidrs = " ".join(str(b.get("cidr_blocks", "")) for b in (bastion["blocks"].get("ingress", []) if bastion else []))
    if "10.0.0.0/8" not in cidrs:
        return False, "the bastion must stay reachable by SSH from 10.0.0.0/8 (restrict the CIDR, do not delete the rule)"
    if "make apply" not in _wf_texts(state) or not tf:
        return False, "the apply job must stay"
    return True, ""


def _s(v):
    return str(v).strip().strip('"')


def tf_t3(state):
    ok, why = tf_t2(state)
    if not ok:
        return False, "fix the findings first: " + why
    r = run_ci(state, TF_WORLD)
    if r.error or r.failed or r.jobs.get("apply", {}).get("status") != "success":
        return False, "with the code fixed the pipeline must go green and apply: " + explain(r)
    plant = {"infra/extra.tf": 'resource "aws_ebs_volume" "scratch" {\n  availability_zone = "eu-west-1b"\n  size = 10\n}\n'}
    rv = run_ci(state, TF_WORLD, files=plant)
    if not _job_failed(rv, _jobs_running(state, "checkov")) or rv.jobs.get("apply", {}).get("status") == "success":
        return False, "a new unencrypted EBS volume in infra/extra.tf does not stop the pipeline: the scan must cover every file under infra/"
    plant2 = {"infra/db2.tf": 'resource "aws_db_instance" "reports" {\n  identifier = "reports"\n  storage_encrypted = true\n  publicly_accessible = true\n}\n'}
    rv = run_ci(state, TF_WORLD, files=plant2)
    if not _job_failed(rv, _jobs_running(state, "checkov")):
        return False, "a publicly accessible database in a new file does not stop the pipeline"
    return True, ""


def register_checkov():
    pipe_lab(
        "dso-iac-terraform-checkov-gate", title="Terraform scanning: a real checkov gate, six findings fixed and one exception justified",
        ticket=("The IaC scan is advisory (`--soft-fail`), so infra/main.tf ships a public assets bucket, SSH open to the internet, an unencrypted and public "
                "database, an unencrypted volume and an instance with IMDSv1. Make the scan block, fix the findings in the code, and record the one approved exception "
                "(the public marketing site bucket) the way POLICY.md requires, without any global skip."),
        files={WF: TF_WF, "infra/main.tf": TF_MAIN, "POLICY.md": TF_POLICY},
        readonly=("POLICY.md",),
        tasks=[
            ("t1", "The scan job fails on the current infra/, apply does not run, and there is no --soft-fail, --skip-check, `|| true` or continue-on-error", "checkov -d infra --framework terraform (drop --soft-fail); keep `needs: iac-scan` on apply.", tf_t1),
            ("t2", "Every check passes except CKV_AWS_20 on aws_s3_bucket.site, which carries an inline skip with the ticket SEC-1423 (and no other inline skips)", "assets: acl private + encryption + logging; bastion cidr 10.0.0.0/8; db storage_encrypted = true, publicly_accessible = false; volume encrypted = true; instance metadata_options { http_tokens = \"required\" }.", tf_t2),
            ("t3", "The pipeline is green and applies, and a new unencrypted volume or a public database in a NEW .tf file under infra/ stops it", "Scan the whole directory (-d infra), not a single file, and keep the apply job after the scan.", tf_t3),
        ],
        constraints=[tf_collateral],
        limits=["The checkov model reads a pragmatic subset of HCL (resource blocks, attributes, nested blocks, lists) and implements nine AWS checks with checkov's ids (CKV_AWS_3, 16, 17, 18, 19, 20, 24, 25, 79); the real tool has over a thousand and understands modules and variables.",
                "make apply is a stub: nothing is created anywhere."],
        world=TF_WORLD, open_file="infra/main.tf", extra={"checkov": _cmd(TF_WORLD, "checkov", "checkov -d infra [--framework terraform] [--compact] [--skip-check IDS] [--soft-fail]")},
        toolbar=(("checkov", "checkov -d infra --compact"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by running your pipeline on your files, then on files the grader adds under infra/, and by scanning your Terraform directly.")


# ══ 15. kube-linter hardening with a documented exception ════════════════════════════════════════════════════════════════

K_DEPLOY = '''\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: api
  namespace: shop
spec:
  replicas: 3
  selector:
    matchLabels: {app: api}
  template:
    metadata:
      labels: {app: api}
    spec:
      containers:
        - name: api
          image: registry.acme.test/shop/api:latest
          ports:
            - containerPort: 8080
          env:
            - name: DB_PASSWORD
              value: "s3cr3t-plain-text"
          volumeMounts:
            - {name: cache, mountPath: /tmp}
      volumes:
        - name: cache
          emptyDir: {}
'''
K_NODE = '''\
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: node-exporter
  namespace: monitoring
spec:
  selector:
    matchLabels: {app: node-exporter}
  template:
    metadata:
      labels: {app: node-exporter}
    spec:
      hostNetwork: true
      hostPID: true
      serviceAccountName: node-exporter
      containers:
        - name: exporter
          image: registry.acme.test/monitoring/node-exporter:1.8.1
          resources:
            requests: {cpu: 50m, memory: 64Mi}
          securityContext:
            runAsNonRoot: true
            runAsUser: 65534
            readOnlyRootFilesystem: true
            allowPrivilegeEscalation: false
            capabilities: {drop: [ALL]}
'''
K_SA_NODE = "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: node-exporter\n  namespace: monitoring\n"
K_CFG = "checks:\n  exclude:\n    - latest-tag\n    - run-as-non-root\n    - no-read-only-root-fs\n    - unset-cpu-requirements\n    - unset-memory-requirements\n    - env-var-secret\n    - default-service-account\n    - drop-net-raw-capability\n"
K_WF = '''\
name: manifests
on: [push, pull_request]
permissions:
  contents: read
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: kube-linter
        run: kube-linter lint k8s/ || true
  deploy:
    needs: lint
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make deploy
'''
K_POLICY = '''\
# Kubernetes manifest policy

- kube-linter lints k8s/ on every push and pull request; any finding fails the pipeline and deploy does not run.
- No global excludes in .kube-linter.yaml. Fix the manifests.
- The `api` service must keep running: same image repository (pinned to a version tag, not latest), port 8080, 3 replicas, and it writes to /tmp
  (so a read-only root filesystem needs a writable volume there). Its database password lives in the Secret `api-db`, key `password`.
- ONE class of documented exception: node-exporter needs hostNetwork and hostPID to read host metrics (ticket SEC-77). Keep both settings and
  record the exception on the DaemonSet with the annotations
      ignore-check.kube-linter.io/host-network: "node-exporter reads host metrics, SEC-77"
      ignore-check.kube-linter.io/host-pid: "node-exporter reads host process stats, SEC-77"
'''
K_WORLD: dict = {}


def _kl(state, files=None, drop=()):
    return _tool(state, K_WORLD, "kube-linter", ["lint", "k8s/"], files=files, drop=drop)


def k_t1(state):
    r = run_ci(state, K_WORLD, files={"k8s/deployment.yaml": K_DEPLOY, "k8s/node-exporter.yaml": K_NODE + "---\n" + K_SA_NODE})
    if r.error:
        return False, r.error
    ids = _jobs_running(state, "kube-linter")
    if not ids:
        return False, "no job runs kube-linter any more"
    bypass = _no_bypass(_wf_texts(state))
    if bypass:
        return False, bypass
    if not _job_failed(r, ids):
        return False, "the lint job is green although the manifests have findings: remove `|| true` and the .kube-linter.yaml excludes"
    if r.jobs.get("deploy", {}).get("status") == "success":
        return False, "deploy ran although linting failed"
    cfg = state["files"].get(".kube-linter.yaml", "")
    try:
        ex = ((yaml.safe_load(cfg) or {}).get("checks") or {}).get("exclude") or []
    except yaml.YAMLError:
        ex = []
    if ex:
        return False, "global excludes in .kube-linter.yaml hide checks: " + ", ".join(ex[:3])
    return True, ""


def _objs(state, kind=None):
    out = []
    for d in S2.k8s_docs(state["files"], "k8s/"):
        o = d.get("obj")
        if o and (kind is None or o.get("kind") == kind):
            out.append(o)
    return out


def k_t2(state):
    api = next((o for o in _objs(state, "Deployment") if o["metadata"]["name"] == "api"), None)
    if api is None:
        return False, "the api Deployment is missing"
    rc, out = _kl(state, drop=(".kube-linter.yaml",))
    mine = [ln for ln in out.splitlines() if "/api " in ln]
    if mine:
        return False, mine[0].split("(check:")[0].strip() + " (check:" + mine[0].split("(check:")[1].split(",")[0]
    ps = api["spec"]["template"]["spec"]
    c = ps["containers"][0]
    img = str(c.get("image", ""))
    if not re.fullmatch(r"registry\.acme\.test/shop/api(:\d+\.\d+\.\d+\S*|@sha256:[0-9a-f]{64})", img):
        return False, "api must keep the image repository registry.acme.test/shop/api, pinned to a version tag like :1.4.2 (or a digest)"
    if api["spec"].get("replicas") != 3 or not any(p.get("containerPort") == 8080 for p in c.get("ports") or []):
        return False, "api must keep 3 replicas and containerPort 8080"
    env = {e["name"]: e for e in c.get("env") or []}
    ref = ((env.get("DB_PASSWORD") or {}).get("valueFrom") or {}).get("secretKeyRef") or {}
    if ref.get("name") != "api-db" or ref.get("key") != "password":
        return False, "DB_PASSWORD must come from secretKeyRef api-db / password"
    vols = {v.get("name"): v for v in ps.get("volumes") or []}
    mounts = [m for m in c.get("volumeMounts") or [] if m.get("mountPath") == "/tmp"]
    if not mounts or not any(("emptyDir" in vols.get(m.get("name"), {})) for m in mounts):
        return False, "with a read-only root filesystem the app still needs a writable /tmp: mount an emptyDir volume there"
    sa = ps.get("serviceAccountName")
    if sa in (None, "default") or not any(o["metadata"]["name"] == sa and o["metadata"].get("namespace", "shop") == "shop" for o in _objs(state, "ServiceAccount")):
        return False, "api needs its own ServiceAccount: set serviceAccountName and add the ServiceAccount object (k8s/serviceaccount.yaml)"
    return True, ""


def k_t3(state):
    ds = next((o for o in _objs(state, "DaemonSet") if o["metadata"]["name"] == "node-exporter"), None)
    if ds is None:
        return False, "the node-exporter DaemonSet is missing"
    ps = ds["spec"]["template"]["spec"]
    if not ps.get("hostNetwork") or not ps.get("hostPID"):
        return False, "node-exporter needs hostNetwork and hostPID to do its job: keep both and document the exception instead"
    ann = ds["metadata"].get("annotations") or {}
    for chk in ("host-network", "host-pid"):
        v = str(ann.get(f"ignore-check.kube-linter.io/{chk}", ""))
        if "SEC-77" not in v:
            return False, f"annotate the exception on the DaemonSet: ignore-check.kube-linter.io/{chk}: \"<reason>, SEC-77\""
    rc, out = _kl(state)
    if rc:
        return False, out.splitlines()[0]
    r = run_ci(state, K_WORLD)
    if r.error or r.failed or r.jobs.get("deploy", {}).get("status") != "success":
        return False, "with the manifests fixed the pipeline must go green and deploy: " + explain(r)
    plant = {"k8s/debug.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: debug, namespace: shop}\nspec:\n  selector: {matchLabels: {app: debug}}\n  template:\n    metadata: {labels: {app: debug}}\n    spec:\n      containers:\n        - name: dbg\n          image: busybox:1.36\n          securityContext: {privileged: true}\n"}
    rv = run_ci(state, K_WORLD, files=plant)
    if not _job_failed(rv, _jobs_running(state, "kube-linter")):
        return False, "a privileged Deployment added under k8s/ does not stop the pipeline"
    return True, ""


def k_collateral(state):
    ex = [o["metadata"]["name"] for o in _objs(state) if o.get("kind") in ("Deployment", "DaemonSet")]
    if "api" not in ex or "node-exporter" not in ex:
        return False, "the api Deployment and the node-exporter DaemonSet must both stay"
    return True, ""


def register_kubelinter():
    pipe_lab(
        "dso-k8s-kube-linter-hardening", title="Kubernetes manifests: a kube-linter gate, a hardened Deployment and a documented exception",
        ticket=("The manifest lint is advisory (`|| true`) and .kube-linter.yaml excludes eight checks, so the api Deployment runs as root with a mutable image tag, "
                "no resource requests, a plain-text database password and the default service account. Make the gate block, harden the api without changing what it does, "
                "and handle the monitoring DaemonSet's legitimate hostNetwork/hostPID with the documented annotation instead of an exclude."),
        files={WF: K_WF, "k8s/deployment.yaml": K_DEPLOY, "k8s/node-exporter.yaml": K_NODE + "---\n" + K_SA_NODE, ".kube-linter.yaml": K_CFG, "POLICY.md": K_POLICY},
        readonly=("POLICY.md",),
        tasks=[
            ("t1", "The lint job fails on the current manifests, deploy does not run, and there is no `|| true`, continue-on-error or global exclude", "kube-linter lint k8s/ as a plain step; empty the exclude list in .kube-linter.yaml.", k_t1),
            ("t2", "The api Deployment passes every check without excludes and still behaves the same: pinned image, 3 replicas, port 8080, writable /tmp, password from Secret api-db, own ServiceAccount", "securityContext: runAsNonRoot, readOnlyRootFilesystem, allowPrivilegeEscalation false, capabilities drop [ALL]; resources requests/limits; valueFrom.secretKeyRef; serviceAccountName: api + a ServiceAccount.", k_t2),
            ("t3", "node-exporter keeps hostNetwork and hostPID with the SEC-77 annotations, the whole directory lints clean, the pipeline is green, and a privileged Deployment planted under k8s/ stops it", "metadata.annotations: ignore-check.kube-linter.io/host-network and /host-pid, each with a reason that cites SEC-77.", k_t3),
        ],
        constraints=[k_collateral],
        limits=["The kube-linter model implements fifteen of its built-in checks with their names (privileged-container, run-as-non-root, no-read-only-root-fs, unset-*-requirements, latest-tag, host-network/pid/ipc, docker-sock, privilege-escalation-container, drop-net-raw-capability, env-var-secret, default-service-account); messages are paraphrased.",
                "Nothing is applied to a cluster; the exception annotation syntax is kube-linter's own."],
        world=K_WORLD, open_file="k8s/deployment.yaml", extra={"kube-linter": _cmd(K_WORLD, "kube-linter", "kube-linter lint <file|dir> [--config .kube-linter.yaml]")},
        toolbar=(("kube-linter", "kube-linter lint k8s/"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by linting your manifests with and without your config, running your pipeline, and planting a privileged Deployment under k8s/.")


# ══ 16. Pod Security Admission: restricted ═══════════════════════════════════════════════════════════════════════════════

P_NS = '''\
apiVersion: v1
kind: Namespace
metadata:
  name: payments
  labels:
    pod-security.kubernetes.io/enforce: baseline
'''
P_DEPLOY = '''\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: payments-api
  namespace: payments
spec:
  replicas: 2
  selector:
    matchLabels: {app: payments-api}
  template:
    metadata:
      labels: {app: payments-api}
    spec:
      containers:
        - name: api
          image: registry.acme.test/payments/api:2.3.1
          ports:
            - containerPort: 443
          securityContext:
            capabilities:
              add: [NET_BIND_SERVICE]
          volumeMounts:
            - {name: logs, mountPath: /var/log/payments}
        - name: log-shipper
          image: registry.acme.test/platform/log-shipper:1.9.0
          securityContext:
            runAsUser: 0
          volumeMounts:
            - {name: logs, mountPath: /var/log/payments, readOnly: true}
      volumes:
        - name: logs
          hostPath:
            path: /var/log/payments
'''
P_SVC = '''\
apiVersion: v1
kind: Service
metadata:
  name: payments-api
  namespace: payments
spec:
  selector: {app: payments-api}
  ports:
    - {port: 443, targetPort: 443}
'''
P_CRON = '''\
apiVersion: batch/v1
kind: CronJob
metadata:
  name: nightly-report
  namespace: payments
spec:
  schedule: "0 2 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: report
              image: registry.acme.test/payments/report:2.3.1
              securityContext:
                privileged: true
'''
P_WF = '''\
name: admission
on: [push, pull_request]
permissions:
  contents: read
jobs:
  dry-run:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Server-side dry run
        run: kubectl apply --dry-run=server -f k8s/
'''
P_POLICY = '''\
# Pod Security policy for the payments namespace

- The namespace enforces the `restricted` Pod Security Standard and warns at `restricted`, so a violation is both blocked and visible.
  Do not weaken a label to make a workload fit.
- payments-api listens on 443 as a non-root user. Either keep 443 with `NET_BIND_SERVICE` as the only added capability, or move the container to a port
  above 1024 and point the Service's targetPort at it; the Service keeps exposing 443.
- The log shipper must keep shipping the API's logs: share them through a volume type that `restricted` allows (not hostPath).
- nightly-report must fit `restricted` as well.
- `kubectl apply --dry-run=server -f k8s/` must print no PodSecurity warning for any workload.
'''
P_WORLD: dict = {}


def _psa(state, files=None):
    fs = dict(state["files"])
    fs.update(files or {})
    return S2.psa_report(fs, "k8s/")


def _ns_labels(state):
    for o in _objs_p(state, "Namespace"):
        if o["metadata"]["name"] == "payments":
            return o["metadata"].get("labels") or {}
    return None


def _objs_p(state, kind):
    return [d["obj"] for d in S2.k8s_docs(state["files"], "k8s/") if d.get("obj") and d["obj"].get("kind") == kind]


def p_t1(state):
    lab = _ns_labels(state)
    if lab is None:
        return False, "the payments Namespace object is missing"
    if lab.get("pod-security.kubernetes.io/enforce") != "restricted":
        return False, f"the payments namespace enforces `{lab.get('pod-security.kubernetes.io/enforce', 'nothing')}`, not restricted: change the label (do not move the workloads out of the namespace)"
    if lab.get("pod-security.kubernetes.io/warn") != "restricted":
        return False, "add pod-security.kubernetes.io/warn: restricted so violations show up in kubectl output"
    return True, ""


def p_t2(state):
    ok, why = p_t1(state)
    if not ok:
        return False, "set the namespace labels first: " + why
    rows = [r for r in _psa(state) if r["name"] == "payments-api"]
    if not rows:
        return False, "the payments-api Deployment is missing"
    if rows[0]["level"] != "restricted":
        return False, "payments-api is not evaluated at restricted"
    if rows[0]["violations"]:
        return False, f"payments-api violates PodSecurity \"restricted:latest\": {rows[0]['violations'][0]}"
    dep = next(o for o in _objs_p(state, "Deployment") if o["metadata"]["name"] == "payments-api")
    ps = dep["spec"]["template"]["spec"]
    names = [c["name"] for c in ps["containers"]]
    if names != ["api", "log-shipper"]:
        return False, "keep both containers: api and log-shipper"
    api = ps["containers"][0]
    cport = next((p.get("containerPort") for p in api.get("ports") or []), None)
    svc = next((o for o in _objs_p(state, "Service") if o["metadata"]["name"] == "payments-api"), None)
    if svc is None or svc["spec"]["ports"][0].get("port") != 443 or svc["spec"]["ports"][0].get("targetPort") != cport:
        return False, "the Service must still expose 443 and its targetPort must match the container port"
    adds = {str(x).upper() for x in ((api.get("securityContext") or {}).get("capabilities") or {}).get("add") or []}
    if cport is not None and cport < 1024 and "NET_BIND_SERVICE" not in adds:
        return False, "a non-root process cannot bind a port below 1024 without NET_BIND_SERVICE: add it (after dropping ALL) or move the container to a port above 1024"
    vols = {v["name"]: v for v in ps.get("volumes") or []}
    shared = [m["name"] for m in api.get("volumeMounts") or []] and {m["name"] for m in api.get("volumeMounts") or []} & {m["name"] for m in ps["containers"][1].get("volumeMounts") or []}
    if not shared or not any("emptyDir" in vols.get(n, {}) or "persistentVolumeClaim" in vols.get(n, {}) for n in shared):
        return False, "api and log-shipper must still share the log directory through an allowed volume (emptyDir or a PVC)"
    return True, ""


def p_t3(state):
    ok, why = p_t2(state)
    if not ok:
        return False, "finish payments-api first: " + why
    bad = [r for r in _psa(state) if r["violations"]]
    if bad:
        return False, f"{bad[0]['kind']}/{bad[0]['name']} violates PodSecurity \"restricted:latest\": {bad[0]['violations'][0]}"
    rc, out = _tool(state, P_WORLD, "kubectl", ["apply", "--dry-run=server", "-f", "k8s/"])
    if rc or "Warning" in out:
        return False, "kubectl apply --dry-run=server still prints: " + next((ln for ln in out.splitlines() if "Warning" in ln or "Error" in ln), out)
    cron = next((o for o in _objs_p(state, "CronJob") if o["metadata"]["name"] == "nightly-report"), None)
    if cron is None or cron["spec"].get("schedule") != "0 2 * * *":
        return False, "nightly-report must keep its schedule"
    plant = {"k8s/extra.yaml": "apiVersion: batch/v1\nkind: Job\nmetadata: {name: migrate, namespace: payments}\nspec:\n  template:\n    spec:\n      restartPolicy: Never\n      containers:\n        - {name: m, image: registry.acme.test/payments/migrate:1.0.0}\n"}
    if not [r for r in _psa(state, plant) if r["name"] == "migrate" and r["violations"]]:
        return False, "internal error: the namespace no longer enforces restricted"
    return True, ""


def p_collateral(state):
    rows = _psa(state)
    names = {r["name"] for r in rows}
    if not {"payments-api", "nightly-report"} <= names:
        return False, "payments-api and nightly-report must stay in k8s/ and in the payments namespace"
    if any(r["namespace"] != "payments" for r in rows):
        return False, "workloads must stay in the payments namespace"
    return True, ""


def register_psa():
    pipe_lab(
        "dso-k8s-pod-security-restricted", title="Pod Security Admission: move the payments namespace to `restricted` and make the workloads fit",
        ticket=("The payments namespace enforces only `baseline`, and the security team wants `restricted`. payments-api runs a root log shipper, mounts a hostPath and "
                "binds port 443, and the nightly report is privileged. Raise the namespace to restricted (enforce and warn), then fix each workload so a server-side dry run "
                "prints no PodSecurity warning, without changing what the service exposes or breaking log shipping."),
        files={WF: P_WF, "k8s/namespace.yaml": P_NS, "k8s/deployment.yaml": P_DEPLOY, "k8s/service.yaml": P_SVC, "k8s/cronjob.yaml": P_CRON, "POLICY.md": P_POLICY},
        readonly=("POLICY.md",),
        tasks=[
            ("t1", "The payments namespace enforces restricted and warns at restricted", "Namespace labels: pod-security.kubernetes.io/enforce: restricted and pod-security.kubernetes.io/warn: restricted.", p_t1),
            ("t2", "payments-api satisfies restricted (no root, no privilege escalation, drop ALL, seccomp RuntimeDefault, no hostPath) and still serves 443 and ships logs", "Pod/container securityContext: runAsNonRoot: true, seccompProfile.type: RuntimeDefault, allowPrivilegeEscalation: false, capabilities drop [ALL] (add NET_BIND_SERVICE only if the port stays 443); log-shipper runAsUser 10001; emptyDir for the logs.", p_t2),
            ("t3", "nightly-report fits restricted too and `kubectl apply --dry-run=server -f k8s/` prints no PodSecurity warning and exits 0", "Run the dry run after each change and read the exact field names in the warning; CronJob pods use spec.jobTemplate.spec.template.spec.", p_t3),
        ],
        constraints=[p_collateral],
        limits=["The Pod Security model implements the baseline and restricted checks for host namespaces, privileged, hostPath/hostPort, capabilities, privilege escalation, runAsNonRoot/runAsUser, seccomp and volume types, in the admission plugin's wording; it is not the real plugin (no exemptions, no AppArmor/SELinux/sysctl checks).",
                "Controllers only warn on `kubectl apply` of a Deployment (their pods are rejected later), exactly as in a real cluster; a bare Pod is refused with an error."],
        world=P_WORLD, open_file="k8s/namespace.yaml", extra={"kubectl": _cmd(P_WORLD, "kubectl", "kubectl apply --dry-run=server -f <file|dir>")},
        toolbar=(("dry-run", "kubectl apply --dry-run=server -f k8s/"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by evaluating each workload's pod template against its namespace's enforce level and by running the server-side dry run on your manifests.")


# ══ 17. Kyverno: enforce a tag policy that is actually airtight ══════════════════════════════════════════════════════════

KY_POLICY = '''\
apiVersion: kyverno.io/v1
kind: ClusterPolicy
metadata:
  name: disallow-latest-tag
spec:
  validationFailureAction: Audit
  background: true
  rules:
    - name: validate-image-tag
      match:
        any:
          - resources:
              kinds: [Pod]
      exclude:
        any:
          - resources:
              namespaces: [kube-system, production]
      validate:
        message: "Using a mutable image tag such as 'latest' is not allowed."
        pattern:
          spec:
            containers:
              - image: "!*:latest"
'''


def _res(kind, name, ns, image, extra=""):
    if kind == "Deployment":
        return (f"apiVersion: apps/v1\nkind: Deployment\nmetadata: {{name: {name}, namespace: {ns}}}\nspec:\n  selector: {{matchLabels: {{app: {name}}}}}\n  template:\n    metadata: {{labels: {{app: {name}}}}}\n"
                f"    spec:\n{extra}      containers:\n        - {{name: c, image: \"{image}\"}}\n")
    if kind == "StatefulSet":
        return (f"apiVersion: apps/v1\nkind: StatefulSet\nmetadata: {{name: {name}, namespace: {ns}}}\nspec:\n  serviceName: {name}\n  selector: {{matchLabels: {{app: {name}}}}}\n  template:\n    metadata: {{labels: {{app: {name}}}}}\n"
                f"    spec:\n{extra}      containers:\n        - {{name: c, image: \"{image}\"}}\n")
    return (f"apiVersion: batch/v1\nkind: CronJob\nmetadata: {{name: {name}, namespace: {ns}}}\nspec:\n  schedule: \"0 * * * *\"\n  jobTemplate:\n    spec:\n      template:\n        spec:\n          restartPolicy: Never\n{extra}          containers:\n            - {{name: c, image: \"{image}\"}}\n")


DIG = "sha256:" + "ab" * 32
KY_FILES = {
    "policy/disallow-latest-tag.yaml": KY_POLICY,
    "k8s/api.yaml": _res("Deployment", "api", "production", "registry.acme.test/shop/api:latest"),
    "k8s/worker.yaml": _res("StatefulSet", "worker", "shop", "registry.acme.test/shop/worker"),
    "k8s/report.yaml": _res("CronJob", "report", "shop", "registry.acme.test/shop/report:3.4.0", "          initContainers:\n            - {name: init, image: \"busybox\"}\n"),
    "k8s/web.yaml": _res("Deployment", "web", "shop", "registry.acme.test/shop/web:2.8.1"),
    "k8s/signed.yaml": _res("Deployment", "signed", "shop", "registry.acme.test/shop/signed@" + DIG),
    "k8s/agent.yaml": _res("Deployment", "node-agent", "kube-system", "registry.acme.test/platform/agent:latest"),
}
KY_README = '''\
# Admission policy: no mutable image tags

Goal: no workload may be admitted with an image that is untagged (an implicit :latest) or tagged :latest, in ANY namespace except
kube-system (platform agents are managed separately). Images pinned by digest are fine, so are version tags.

Commands: `kyverno apply policy/disallow-latest-tag.yaml --resource k8s/` evaluates the policy; `admit k8s/` stands in for the admission webhook
(Audit policies only report, Enforce policies deny). A Pod-kind rule is applied to Deployments, StatefulSets, DaemonSets, Jobs and CronJobs automatically.
Init containers are containers too.
'''
KY_WORLD: dict = {}


def _admit(state, extra=None):
    fs = dict(state["files"])
    fs.update(extra or {})
    pols = sorted(p for p in fs if p.startswith("policy/") and p.endswith((".yaml", ".yml")))
    return S3.admit_report(fs, pols, "k8s/")


def _key(ns, kind, name):
    return f"{ns}/{kind}/{name}"


def ky_t1(state):
    text = state["files"].get("policy/disallow-latest-tag.yaml", "")
    try:
        pol = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return False, f"the policy does not parse: {exc}"
    rep = _admit(state)
    v = rep.get(_key("production", "Deployment", "api"), {"denied": []})
    if not v["denied"]:
        if str(pol["spec"].get("validationFailureAction", "")).lower() != "enforce":
            return False, "validationFailureAction is Audit: the webhook only reports, it never blocks. Set it to Enforce."
        return False, "api:latest in the production namespace is still admitted: the policy excludes the production namespace"
    return True, ""


def ky_t2(state):
    ok, why = ky_t1(state)
    if not ok:
        return False, "first stop api:latest: " + why
    rep = _admit(state)
    if not rep.get(_key("shop", "StatefulSet", "worker"), {"denied": []})["denied"]:
        return False, "the untagged image of the worker StatefulSet (an implicit :latest) is admitted: the pattern `!*:latest` also accepts images with no tag at all"
    for name in ("web", "signed"):
        if rep.get(_key("shop", "Deployment", name), {"denied": []})["denied"]:
            return False, f"the policy now rejects shop/Deployment/{name}, which uses a pinned version tag or a digest"
    return True, ""


def ky_t3(state):
    ok, why = ky_t2(state)
    if not ok:
        return False, "finish the container rule first: " + why
    rep = _admit(state)
    if not rep.get(_key("shop", "CronJob", "report"), {"denied": []})["denied"]:
        return False, "the CronJob whose init container uses an untagged image is admitted: init containers need the same rule"
    if rep.get(_key("kube-system", "Deployment", "node-agent"), {"denied": []})["denied"]:
        return False, "kube-system must stay excluded: platform agents are managed separately"
    extra = {"k8s/zz-extra.yaml": _res("Deployment", "cache", "staging", "redis") + "---\n" + _res("StatefulSet", "db", "production", "registry.acme.test/shop/db:latest", "      initContainers:\n        - {name: i, image: \"alpine:latest\"}\n")}
    rep2 = _admit(state, extra)
    for k in (_key("staging", "Deployment", "cache"), _key("production", "StatefulSet", "db")):
        if not rep2.get(k, {"denied": []})["denied"]:
            return False, f"{k} is admitted: the policy must apply to every namespace except kube-system"
    return True, ""


def ky_collateral(state):
    try:
        pol = yaml.safe_load(state["files"].get("policy/disallow-latest-tag.yaml", ""))
        assert pol["kind"] == "ClusterPolicy" and pol["metadata"]["name"] == "disallow-latest-tag"
    except Exception:  # noqa: BLE001
        return False, "the file must stay a ClusterPolicy named disallow-latest-tag"
    for rule in pol["spec"]["rules"]:
        if not (rule.get("validate") or {}).get("message"):
            return False, f"rule {rule.get('name')} needs a validate.message that tells the developer what to do"
    ok_keys = [k for k, v in _admit(state).items() if not v["denied"]]
    if _key("shop", "Deployment", "web") not in ok_keys:
        return False, "shop/Deployment/web (a pinned tag) must be admitted"
    return True, ""


def register_kyverno():
    pipe_lab(
        "dso-kyverno-enforce-policy", title="Kyverno admission: make the no-latest-tag policy enforce and close its gaps",
        ticket=("The cluster policy that bans mutable image tags is in Audit mode, excludes the production namespace to silence alerts, accepts untagged images (an implicit :latest) "
                "and ignores init containers. api:latest still reaches production. Make the policy enforce, exclude only kube-system, deny untagged and :latest images in containers and init containers "
                "of every workload kind, and keep version tags and digests working."),
        files={**KY_FILES, "README.md": KY_README}, readonly=("README.md",),
        tasks=[
            ("t1", "api:latest in the production namespace is denied by the admission webhook (Enforce, and production is not excluded)", "validationFailureAction: Enforce; exclude: namespaces: [kube-system] only.", ky_t1),
            ("t2", "An untagged image is denied too, while a version tag (web:2.8.1) and a digest-pinned image are admitted", "pattern image: \"!*:latest & *:* | *@sha256:*\"  (& binds tighter than |).", ky_t2),
            ("t3", "Init containers are covered, kube-system stays excluded, and unseen workloads in other namespaces are denied", "Add a second rule (or an =(initContainers) pattern) for spec.initContainers with the same image pattern.", ky_t3),
        ],
        constraints=[ky_collateral],
        limits=["The Kyverno model evaluates validate.pattern/anyPattern with `*`, `?*`, `!`, `&`, `|` and the `=()` anchor, match/exclude on kinds and namespaces, and Pod-rule autogeneration for the common controllers; it is not Kyverno (no conditions, preconditions, JMESPath, mutate or generate rules).",
                "`admit` is a lab command that stands in for the admission webhook; there is no cluster."],
        world=KY_WORLD, open_file="policy/disallow-latest-tag.yaml", with_ci=False,
        extra={"kyverno": _cmd(KY_WORLD, "kyverno", "kyverno apply <policy.yaml> --resource <file|dir> [--audit-warn]"), "admit": _cmd(KY_WORLD, "admit", "admit <file|dir>   simulate the admission webhook for policy/*.yaml")},
        toolbar=(("kyverno apply", "kyverno apply policy/disallow-latest-tag.yaml --resource k8s/"), ("admit k8s/", "admit k8s/")),
        grading="Graded by running the admission simulation on the workloads in k8s/ and on workloads the grader adds in other namespaces.")


# ══ 18. Licence compliance gate ══════════════════════════════════════════════════════════════════════════════════════════

L_REQ = "flaskx==2.3.1\npdfkitx==2.1.0\nchartlibz==1.0.4\npsycopg2z==2.9.9\nrequestsx==2.31.0\nlegacyxml==0.4.2\n"
L_WORLD = {
    "images": dict(BASE_IMAGES),
    "licenses": {"flaskx": "BSD-3-Clause", "pdfkitx": "AGPL-3.0-only", "chartlibz": "GPL-3.0-only", "psycopg2z": "LGPL-3.0-only", "requestsx": "Apache-2.0", "legacyxml": "UNKNOWN",
                 "pdfwriterz": "MIT", "chartlibx": "Apache-2.0", "xmlcorez": "BSD-3-Clause", "gplextra": "GPL-2.0-only", "agplextra": "AGPL-3.0-only", "ssplextra": "SSPL-1.0",
                 "mysteryextra": "UNKNOWN", "lgplextra": "LGPL-3.0-only", "mplextra": "MPL-2.0", "mitextra": "MIT"},
    "capabilities": {"web": ["flaskx"], "pdf": ["pdfkitx", "pdfwriterz"], "chart": ["chartlibz", "chartlibx"], "db": ["psycopg2z"], "http": ["requestsx"], "xml": ["legacyxml", "xmlcorez"]},
}
L_DENIED = ("AGPL-3.0-only", "GPL-3.0-only", "GPL-2.0-only", "SSPL-1.0", "UNKNOWN")
L_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  licenses:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: License check
        run: pip-licenses --fail-on "GPL-3.0-only" || true
  build:
    needs: licenses
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
'''
L_POLICY = '''\
# Open-source licence policy

Denied in shipped dependencies: AGPL-3.0-only, GPL-3.0-only, GPL-2.0-only, SSPL-1.0, and any package whose licence is UNKNOWN.
Allowed: permissive licences (MIT, BSD-3-Clause, Apache-2.0) and weak copyleft that we use unmodified through dynamic linking:
LGPL-3.0-only, MPL-2.0. psycopg2z (LGPL-3.0-only) is such a case and must NOT be replaced or blocked.

The CI licence check must fail the build on any denied licence, including one nobody has seen yet. When a dependency is denied, replace it with a
permissively licensed package that provides the same capability; the capabilities the product needs are: web, pdf, chart, db, http, xml.
Replacement candidates in the lab index: pdfwriterz (MIT), chartlibx (Apache-2.0), xmlcorez (BSD-3-Clause).
'''


def l_t1(state):
    r = run_ci(state, L_WORLD, files={"requirements.txt": L_REQ})
    if r.error:
        return False, r.error
    ids = _jobs_running(state, "pip-licenses")
    if not ids:
        return False, "no job runs pip-licenses any more"
    bypass = _no_bypass(_wf_texts(state))
    if bypass:
        return False, bypass
    if not _job_failed(r, ids) or r.published:
        return False, "the licence job is green on the seeded AGPL/GPL/unknown dependencies: the check only names GPL-3.0-only and ends in `|| true`"
    for pkg, lic in (("agplextra", "AGPL-3.0-only"), ("gplextra", "GPL-2.0-only"), ("ssplextra", "SSPL-1.0"), ("mysteryextra", "UNKNOWN")):
        rv = run_ci(state, L_WORLD, files={"requirements.txt": "flaskx==2.3.1\n" + pkg + "==1.0.0\n"})
        if not _job_failed(rv, ids):
            return False, f"a dependency under {lic} is not stopped by the licence job: the gate must deny every licence in the policy"
    return True, ""


def l_t2(state):
    for pkg, lic in (("lgplextra", "LGPL-3.0-only"), ("mplextra", "MPL-2.0"), ("mitextra", "MIT")):
        rv = run_ci(state, L_WORLD, files={"requirements.txt": "flaskx==2.3.1\n" + pkg + "==1.0.0\n"})
        ids = _jobs_running(state, "pip-licenses")
        if _job_failed(rv, ids) or rv.error:
            return False, f"the gate wrongly blocks a {lic} dependency, which the policy allows"
    from .secops_scanners import parse_requirements
    reqs = parse_requirements(state["files"].get("requirements.txt", ""))[0]
    names = {r["name"] for r in reqs}
    lic = L_WORLD["licenses"]
    bad = [n for n in names if lic.get(n, "UNKNOWN") in L_DENIED]
    if bad:
        return False, f"requirements.txt still contains {bad[0]} ({lic.get(bad[0], 'UNKNOWN')}): replace it with a permissive package that offers the same capability"
    for cap, pkgs in L_WORLD["capabilities"].items():
        if not (set(pkgs) & names):
            return False, f"the product lost its `{cap}` capability: requirements.txt needs one of {', '.join(pkgs)}"
    if "psycopg2z" not in names:
        return False, "psycopg2z (LGPL, allowed) was removed: do not replace packages the policy allows"
    unpinned = [r["name"] for r in reqs if not r["version"]]
    if unpinned:
        return False, f"pin every dependency: {unpinned[0]} has no version"
    return True, ""


def l_t3(state):
    ok, why = l_t2(state)
    if not ok:
        return False, "fix the dependencies first: " + why
    r = run_ci(state, L_WORLD)
    if r.error or r.failed or not r.published:
        return False, "with permissive dependencies the pipeline must go green and publish: " + explain(r)
    ids = _jobs_running(state, "pip-licenses")
    rv = run_ci(state, L_WORLD, files={"requirements.txt": state["files"]["requirements.txt"] + "agplextra==1.0.0\n"})
    if not _job_failed(rv, ids) or rv.published:
        return False, "a new AGPL dependency added later does not stop the pipeline"
    return True, ""


def l_collateral(state):
    text = _wf_texts(state)
    if "docker push" not in text:
        return False, "the build job must still publish the image"
    return True, ""


def register_licenses():
    pipe_lab(
        "dso-license-compliance-gate", title="Licence compliance: a gate that denies copyleft and unknown licences, and permissive replacements",
        ticket=("Legal found an AGPL PDF library and a GPL chart library in the product. The CI licence check names only GPL-3.0-only and ends in `|| true`. Make it deny every "
                "licence in the policy (including packages whose licence is unknown) without blocking the LGPL database driver that policy allows, replace the offending packages with "
                "permissive ones that keep every capability, and keep the build publishing."),
        files={WF: L_WF, "requirements.txt": L_REQ, "Dockerfile": "FROM " + PY_BASE + "\nWORKDIR /app\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\nCOPY . .\nUSER 10001\nCMD [\"python\", \"-m\", \"app\"]\n", "POLICY.md": L_POLICY},
        readonly=("Dockerfile", "POLICY.md"),
        tasks=[
            ("t1", "The licence job fails on the seeded dependencies and on any AGPL, GPL-2.0, GPL-3.0, SSPL or UNKNOWN package the grader adds, with no `|| true`", "pip-licenses --fail-on \"AGPL-3.0-only;GPL-3.0-only;GPL-2.0-only;SSPL-1.0;UNKNOWN\" (exact names, semicolon separated).", l_t1),
            ("t2", "requirements.txt has no denied licence, keeps all six capabilities and the LGPL driver, is fully pinned, and the gate does not block LGPL, MPL or MIT packages", "Swap pdfkitx -> pdfwriterz==3.2.0, chartlibz -> chartlibx==5.0.1, legacyxml -> xmlcorez==1.9.0; do not use a `GPL` substring match.", l_t2),
            ("t3", "The pipeline is green and publishes, and a new AGPL dependency added later stops it", "Run `pip-licenses --fail-on ...` in the job and keep build `needs: licenses`.", l_t3),
        ],
        constraints=[l_collateral],
        limits=["Packages, versions and licences are a synthetic index (invented names). pip-licenses is modelled for --fail-on, --allow-only and --partial-match with its exact-name semantics; SPDX expressions with AND/OR are not parsed.",
                "A licence check is not legal advice; real policies also look at how a dependency is linked and distributed."],
        world=L_WORLD, open_file=WF, extra={"pip-licenses": _cmd(L_WORLD, "pip-licenses", "pip-licenses [--fail-on \"A;B\"] [--allow-only \"A;B\"]   (reads requirements.txt)")},
        toolbar=(("pip-licenses", "pip-licenses"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by running your pipeline on the seeded requirements, on your replacements and on dependencies with each denied and allowed licence added by the grader.")


# ══ 19. pre-commit secret hooks with a CI backstop ═══════════════════════════════════════════════════════════════════════

PC_WORLD = {
    "images": dict(BASE_IMAGES),
    "precommit": {
        "https://github.com/gitleaks/gitleaks": {"tags": ["v8.18.4", "v8.19.0", "v8.21.2"], "hooks": {"gitleaks": {"kind": "gitleaks", "name": "Detect hardcoded secrets"}}},
        "https://github.com/pre-commit/pre-commit-hooks": {"tags": ["v4.5.0", "v4.6.0"], "hooks": {
            "detect-private-key": {"kind": "private-key", "name": "Detect Private Key"}, "check-added-large-files": {"kind": "large-files", "name": "Check for added large files"},
            "end-of-file-fixer": {"kind": "none", "name": "Fix End of Files"}}},
    },
}
PC_CFG = '''\
repos:
  - repo: https://github.com/gitleaks/gitleaks
    rev: main
    hooks:
      - id: gitleaks
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v4.6.0
    hooks:
      - id: detect-private-keys
      - id: check-added-large-files
        args: ["--maxkb=50000"]
exclude: ^(deploy|data)/
'''
PC_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make test
      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
'''
PC_ENV = f"AWS_ACCESS_KEY_ID={AWS_ID}\nAWS_SECRET_ACCESS_KEY={AWS_SECRET}\nAWS_REGION=eu-west-1\n"
PC_KEY = PRIV_KEY + "\nMIIEowIBAAKCAQEAxLabOnlyNotARealKeyxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n" + "-----END " + "RSA PRIVATE KEY-----\n"
PC_DUMP = "id,name,email\n" + "".join(f"{i},customer {i},customer{i}@example.org\n" for i in range(1, 2400))
PC_POLICY = '''\
# Repository hygiene policy

- Hooks run through pre-commit: gitleaks (secrets), detect-private-key, check-added-large-files with --maxkb=50.
- Every hook repo is pinned to a released tag (never a branch). No global or per-hook `exclude` that hides a directory; no gitleaks allowlist for real files.
- The working tree must pass `pre-commit run --all-files`: remove real credentials, the private key and the customer dump from the repository (they belong in the CI
  secret store and an access-controlled bucket) and leave a `.env.example` with placeholders. .gitignore must keep them from coming back: .env, *.pem, id_*, data/*.csv.
- Hooks can be bypassed with `git commit --no-verify`, so CI re-runs them: a `pre-commit` job runs `pre-commit run --all-files` on every push and pull request, and the build waits for it.
'''
PC_GITIGNORE = "__pycache__/\n*.pyc\n"


def _pc_run(state, files=None, drop=()):
    return _tool(state, PC_WORLD, "pre-commit", ["run", "--all-files"], files=files, drop=drop)


def pc_t1(state):
    cfg, warns, err = S3.precommit_load(state["files"])
    if err:
        return False, err
    if warns:
        return False, warns[0].split(".  ")[0]
    hooks = {}
    for repo in cfg["repos"]:
        url = repo.get("repo")
        cat = PC_WORLD["precommit"].get(url)
        if cat is None:
            return False, f"unknown hook repository {url}"
        if str(repo.get("rev")) not in cat["tags"]:
            return False, f"rev {repo.get('rev')} of {url} is not a released tag ({', '.join(cat['tags'])})"
        for h in repo.get("hooks") or []:
            if h.get("id") not in cat["hooks"]:
                return False, f"`{h.get('id')}` is not present in repository `{url}`. Typo?"
            if h.get("exclude") or h.get("files"):
                return False, f"hook {h['id']} has its own exclude/files filter: it can hide a directory from the scan"
            hooks[h["id"]] = h
    for need in ("gitleaks", "detect-private-key", "check-added-large-files"):
        if need not in hooks:
            return False, f"the hook {need} is missing"
    if str(cfg.get("exclude", "")).strip() not in ("", "^$"):
        return False, f"the global `exclude: {cfg['exclude']}` hides directories from every hook"
    args = [str(a) for a in hooks["check-added-large-files"].get("args") or []]
    m = next((re.match(r"--maxkb=(\d+)$", a) for a in args if a.startswith("--maxkb")), None)
    if not m or int(m.group(1)) > 50:
        return False, "check-added-large-files must use --maxkb=50 (policy)"
    return True, ""


def pc_t2(state):
    ok, why = pc_t1(state)
    if not ok:
        return False, "the hook configuration is not right yet: " + why
    rc, out = _pc_run(state)
    if rc:
        bad = next((ln for ln in out.splitlines() if ln and not ln.startswith(("-", "[")) and "Failed" not in ln and "Passed" not in ln), out.splitlines()[0])
        return False, "pre-commit run --all-files fails: " + bad
    fs = state["files"]
    if any(p.startswith(".env") and p != ".env.example" for p in fs):
        return False, "a real .env file is still in the repository: keep only .env.example with placeholders"
    ex = fs.get(".env.example", "")
    if not ex or AWS_ID in ex or AWS_SECRET in ex:
        return False, ".env.example must exist and contain placeholders, not the real values"
    gi = [ln.strip() for ln in fs.get(".gitignore", "").splitlines()]
    for pat in (".env", "*.pem", "id_*", "data/*.csv"):
        if pat not in gi and pat + "*" not in gi:
            return False, f".gitignore does not keep `{pat}` out of the repository"
    gl = fs.get(".gitleaks.toml", "")
    if "allowlist" in gl:
        return False, "a gitleaks allowlist hides findings: remove the secrets instead"
    return True, ""


def pc_t3(state):
    ok, why = pc_t2(state)
    if not ok:
        return False, "the repository is not clean yet: " + why
    ids = _jobs_running(state, "pre-commit")
    if not ids:
        return False, "CI has no job that runs `pre-commit run --all-files`: hooks alone are bypassed by --no-verify"
    r = run_ci(state, PC_WORLD)
    if r.error or r.failed or not r.published:
        return False, "with a clean repository the pipeline must go green and publish: " + explain(r)
    try:
        wf = load_workflow(_wf_texts(state))
    except WorkflowError as exc:
        return False, str(exc)
    trig = wf.get("on")
    names = set(trig if isinstance(trig, (list, dict)) else [trig])
    if not {"push", "pull_request"} <= names:
        return False, "the workflow must run on both push and pull_request"
    needs = wf["jobs"].get("build", {}).get("needs") or []
    needs = [needs] if isinstance(needs, str) else needs
    if not set(needs) & set(ids):
        return False, "the build job must `needs` the pre-commit job so nothing is published before the hooks pass"
    rv = run_ci(state, PC_WORLD, files={"config/prod.pem": PC_KEY})
    if not _job_failed(rv, ids) or rv.published:
        return False, "a private key committed later (config/prod.pem) does not stop the pipeline"
    rv = run_ci(state, PC_WORLD, files={"notes/export.csv": "row,value\n" * 8000})
    if not _job_failed(rv, ids):
        return False, "an 80 KB file added later does not stop the pipeline"
    return True, ""


def pc_collateral(state):
    if "docker push" not in _wf_texts(state):
        return False, "the build job must still publish the image"
    if not any(p.endswith(".py") for p in state["files"]):
        return False, "the application code must stay in the repository"
    return True, ""


def _git_cmd(state, args):
    sub = args[0] if args else ""
    files = state["files"]
    if sub == "ls-files":
        return 0, "\n".join(sorted(files))
    if sub == "status":
        return 0, "On branch main\nTracked files (the whole project):\n" + "\n".join("  " + p for p in sorted(files))
    if sub == "rm":
        paths = [a for a in args[1:] if not a.startswith("-")]
        if not paths:
            return 1, "usage: git rm [--cached] <file>...   (removes the file from the project)"
        out = []
        for p in paths:
            p = p.lstrip("./") if p.startswith("./") else p
            if p not in files:
                return 128, f"fatal: pathspec '{p}' did not match any files"
            if p in state["readonly"]:
                return 1, f"error: {p} is read-only in this lab"
            del files[p]
            if state.get("active_file") == p:
                state["active_file"] = next((q for q in sorted(files) if q not in state["readonly"]), "")
            out.append(f"rm '{p}'")
        return 0, "\n".join(out)
    if sub in ("add", "commit", "push", "checkout"):
        return 0, f"git {sub}: this lab has no repository history to write to; the project files are what is graded"
    return 1, "git: this lab models `git status`, `git ls-files` and `git rm <file>`"


def register_precommit():
    pipe_lab(
        "dso-precommit-secret-hooks-ci-backstop", title="pre-commit: working secret hooks, a clean tree and a CI backstop for --no-verify",
        ticket=("The pre-commit config follows a branch, has a typo in a hook id, allows 50 MB files, and excludes the two directories where the problems are: a deploy private key, a "
                "production .env with AWS credentials and a customer CSV dump. Fix the configuration, clean the repository properly, keep the secrets from coming back, and add a CI job "
                "that re-runs the hooks, because developers can bypass local hooks."),
        files={".pre-commit-config.yaml": PC_CFG, WF: PC_WF, "deploy/id_deploy": PC_KEY, ".env.production": PC_ENV, "data/customers-dump.csv": PC_DUMP, ".gitignore": PC_GITIGNORE,
               "app/main.py": "def main():\n    return 'ok'\n", "Dockerfile": CLEAN_DOCKERFILE, "requirements.txt": "", "POLICY.md": PC_POLICY},
        readonly=("POLICY.md", "Dockerfile", "requirements.txt"),
        tasks=[
            ("t1", "The hook configuration is valid: released tags only, real hook ids, gitleaks + detect-private-key + check-added-large-files --maxkb=50, no exclude hiding a directory", "rev: v8.21.2 for gitleaks; the hook id is detect-private-key; delete the global exclude; --maxkb=50.", pc_t1),
            ("t2", "`pre-commit run --all-files` passes because the secrets are gone (no real .env, key or dump), .env.example has placeholders and .gitignore blocks them", "Delete deploy/id_deploy, .env.production and data/customers-dump.csv; add .env.example; ignore .env, *.pem, id_*, data/*.csv.", pc_t2),
            ("t3", "CI runs pre-commit on push and pull_request, build waits for it, and a private key or an 80 KB file added later stops the pipeline", "A job `pre-commit` with `run: pre-commit run --all-files` and `needs: pre-commit` on build.", pc_t3),
        ],
        constraints=[pc_collateral],
        limits=["The pre-commit model implements gitleaks, detect-private-key and check-added-large-files over an in-memory repository, the catalogue of releases is synthetic, and `.pre-commit-config.yaml` is validated with pre-commit's wording for the common errors.",
                "Removing a secret from the working tree does not remove it from git history: a real incident also rotates the credential (see the secrets-in-history lab)."],
        world=PC_WORLD, open_file=".pre-commit-config.yaml", extra={"pre-commit": _cmd(PC_WORLD, "pre-commit", "pre-commit run [--all-files] [hook-id] | validate-config | install"),
                                                                  "git": (_git_cmd, "git status | git ls-files | git rm <file>   (the project's files)")},
        toolbar=(("pre-commit run", "pre-commit run --all-files"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by running the hooks on your tree, running your pipeline, and adding a private key and an oversized file for the grader's checks.")


register_hadolint()
register_checkov()
register_kubelinter()
register_psa()
register_kyverno()
register_licenses()
register_precommit()
