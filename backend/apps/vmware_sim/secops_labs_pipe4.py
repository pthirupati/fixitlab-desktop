"""DevSecOps labs 20-25: branch protection as code and a merge simulator, GitHub OIDC with a tight AWS trust policy, secrets in image
layers, a custom Semgrep rule, vulnerability exceptions that expire, and a ZAP baseline gate. Same contract as `secops_labs_pipe3`."""

from __future__ import annotations

import copy
import datetime
import json
import re

import yaml

from . import secops_scanners3 as S3
from .secops_git import AWS_ID, AWS_SECRET, DB_URL, GH_PAT
from .secops_labs_pipe3 import _cmd, _job_failed, _jobs_running, _no_bypass, _tool, _wf_texts
from .secops_pipe_kit import BASE_IMAGES, CLEAN_DOCKERFILE, WF, explain, last_world, pipe_lab, run_ci
from .secops_pipeline import WorkflowError, effective_permissions, load_workflow
from .secops_scanners import digest_of

PY_BASE = "registry.acme.test/base/python:3.12-slim"


# ══ 20. Branch protection as code ════════════════════════════════════════════════════════════════════════════════════════

BP_WF = '''\
name: ci
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make test
  sast:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: semgrep scan --error src/
  build:
    needs: [test, sast]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make build
  protect:
    if: github.ref == 'refs/heads/main' && github.event_name == 'push'
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Apply branch protection
        run: gh api -X PUT repos/acme/shop/branches/main/protection --input .github/branch-protection.json
'''
BP_JSON = '''\
{
  "required_status_checks": {"strict": false, "contexts": ["ci / test", "Security"]},
  "enforce_admins": false,
  "required_pull_request_reviews": {"required_approving_review_count": 0, "dismiss_stale_reviews": false, "require_code_owner_reviews": false},
  "restrictions": null,
  "allow_force_pushes": true,
  "allow_deletions": true
}
'''
BP_OWNERS = "# who must review what\n* @acme/devs\n"
BP_POLICY = '''\
# Branch protection policy for `main`

- Protection is code: .github/branch-protection.json is applied to the repository by the `protect` job on every push to main. Nobody edits it in the UI.
- Required status checks are the names of the jobs that exist in ci.yml: test, sast and build. A required check that no job produces blocks every pull request forever.
- Every pull request needs at least one approving review; a new push dismisses earlier approvals; changes under .github/ need a review from @acme/security
  through CODEOWNERS (require code owner reviews).
- Administrators are bound by the same rules (enforce_admins). Force pushes and branch deletion are not allowed.
- `merge-sim` replays seven situations against the protection that results; `merge-sim all` shows them together.
'''
BP_WORLD: dict = {}


def _bp(state):
    """Run the pipeline on a push to main and return (run, world, jobs, codeowners)."""
    run, world, fs = last_world(state, BP_WORLD)
    try:
        wf = load_workflow(fs.get(WF, ""))
        jobs = [str(j.get("name") or jid) for jid, j in wf["jobs"].items()]
    except WorkflowError:
        jobs = []
    world = dict(world)
    world["codeowners_text"] = fs.get(".github/CODEOWNERS", "")
    return run, world, jobs


def _verdicts(state, scenarios):
    run, world, jobs = _bp(state)
    if run.error:
        return None, run.error
    if not world.get("protection"):
        return None, "the protection was never applied: the `protect` job did not run or failed (" + explain(run) + "); it must run on a push to main and call gh api -X PUT ... --input .github/branch-protection.json"
    return {s: S3.merge_verdict(world, jobs, s) for s in scenarios}, ""


def bp_t1(state):
    v, err = _verdicts(state, ["green-and-approved", "failing-tests"])
    if v is None:
        return False, err
    ok, why = v["green-and-approved"]
    if not ok:
        return False, "a green, approved pull request cannot merge: " + why
    ok, why = v["failing-tests"]
    if ok:
        return False, "a pull request with failing tests can merge: " + why
    run, world, jobs = _bp(state)
    ctx = (world["protection"].get("required_status_checks") or {})
    got = set(ctx.get("contexts") or []) | {c.get("context") for c in ctx.get("checks") or []}
    if got != {"test", "sast", "build"}:
        return False, "the required checks must be exactly the job names test, sast and build (now: " + ", ".join(sorted(got)) + ")"
    return True, ""


def bp_t2(state):
    ok, why = bp_t1(state)
    if not ok:
        return False, "fix the required checks first: " + why
    v, err = _verdicts(state, ["no-review", "stale-approval", "workflow-change"])
    if v is None:
        return False, err
    for s, hint in (("no-review", "require at least one approving review"), ("stale-approval", "dismiss stale reviews when new commits are pushed"),
                    ("workflow-change", "require code owner reviews and give .github/ an owner in CODEOWNERS")):
        if v[s][0]:
            return False, f"{s}: {v[s][1]} ({hint})"
    owners = state["files"].get(".github/CODEOWNERS", "")
    if not re.search(r"^/?\.github(/workflows)?/?\s+@acme/security\b", owners, re.M):
        return False, "CODEOWNERS must assign /.github/ to @acme/security"
    return True, ""


def bp_t3(state):
    ok, why = bp_t2(state)
    if not ok:
        return False, "finish the review rules first: " + why
    v, err = _verdicts(state, ["admin-push", "force-push"])
    if v is None:
        return False, err
    for s, hint in (("admin-push", "enforce_admins: true"), ("force-push", "allow_force_pushes: false")):
        if v[s][0]:
            return False, f"{s}: {v[s][1]} ({hint})"
    run, world, jobs = _bp(state)
    if world["protection"].get("allow_deletions") in (True, {"enabled": True}):
        return False, "allow_deletions must be false: nobody should be able to delete main"
    ev = {"name": "pull_request", "branch": "feature", "actor": "dev", "fork": False}
    rpr = run_ci(state, BP_WORLD, event=ev)
    if rpr.jobs.get("protect", {}).get("status") == "success":
        return False, "the protect job ran on a pull request: a PR must not be able to change the protection"
    return True, ""


def bp_collateral(state):
    text = _wf_texts(state)
    for need in ("make test", "semgrep", "make build"):
        if need not in text:
            return False, f"the workflow lost a step: {need}"
    try:
        body = json.loads(state["files"].get(".github/branch-protection.json", ""))
    except ValueError as exc:
        return False, f".github/branch-protection.json is not valid JSON: {exc}"
    if "required_pull_request_reviews" not in body or "required_status_checks" not in body:
        return False, "the payload must keep required_status_checks and required_pull_request_reviews"
    return True, ""


def register_branch_protection():
    pipe_lab(
        "dso-branch-protection-merge-gates", title="Branch protection as code: required checks that exist, real reviews and no bypass",
        ticket=("Failing tests were merged to main last week and administrators push straight to it. The protection payload names checks (`ci / test`, `Security`) that no job produces, "
                "requires zero reviews, keeps stale approvals, ignores CODEOWNERS for .github/, exempts admins and allows force pushes. Fix the payload and CODEOWNERS, and make sure the `protect` "
                "job really applies it. Use `merge-sim` to replay each situation."),
        files={WF: BP_WF, ".github/branch-protection.json": BP_JSON, ".github/CODEOWNERS": BP_OWNERS, "POLICY.md": BP_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "Required checks are exactly the job names test, sast and build, a green approved PR can merge and one with failing tests cannot", "contexts: [\"test\", \"sast\", \"build\"] - the check name is the job's name (or id), not 'workflow / job'.", bp_t1),
            ("t2", "A PR with no review, a stale approval, or a change under .github/ approved by a non-owner cannot merge", "required_approving_review_count: 1, dismiss_stale_reviews: true, require_code_owner_reviews: true; CODEOWNERS: /.github/ @acme/security", bp_t2),
            ("t3", "Administrators cannot push around the rules, force pushes and deletion are off, the protection is applied by the push-to-main job only, never by a PR", "enforce_admins: true, allow_force_pushes: false, allow_deletions: false; keep the `if:` on the protect job.", bp_t3),
        ],
        constraints=[bp_collateral],
        limits=["GitHub's branch protection API is modelled for the fields shown (required status checks, reviews, code owners, admins, force pushes, deletions); rulesets, merge queues and bypass lists are not.",
                "`merge-sim` is a lab command that replays seven situations against the stored protection; the real behaviour for an unknown required check is exactly what it shows: the pull request waits for ever."],
        world=BP_WORLD, open_file=".github/branch-protection.json",
        extra={"merge-sim": _cmd(BP_WORLD, "merge-sim", "merge-sim [all|green-and-approved|failing-tests|no-review|stale-approval|workflow-change|admin-push|force-push]"),
               "gh": _cmd(BP_WORLD, "gh", "gh api [-X PUT] repos/acme/shop/branches/main/protection [--input FILE]   apply or read the protection")},
        toolbar=(("merge-sim all", "merge-sim all"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by running your pipeline on a push to main, taking the protection it applies and replaying the seven merge situations against it.")


# ══ 21. GitHub OIDC and a tight trust policy ═════════════════════════════════════════════════════════════════════════════

ROLE = "arn:aws:iam::111122223333:role/acme-shop-deploy"
OIDC_WF = '''\
name: deploy
on:
  push:
    branches: [main]
  pull_request:
permissions: write-all
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make test
  deploy:
    needs: test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Deploy
        env:
          AWS_ACCESS_KEY_ID: ${{ secrets.AWS_ACCESS_KEY_ID }}
          AWS_SECRET_ACCESS_KEY: ${{ secrets.AWS_SECRET_ACCESS_KEY }}
        run: make deploy
'''
OIDC_TRUST = '''\
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {"Federated": "arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com"},
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {"StringLike": {"token.actions.githubusercontent.com:sub": "repo:acme/*"}}
    }
  ]
}
'''
OIDC_POLICY = '''\
# Deploying to AWS from GitHub Actions

- No long-lived AWS access keys in repository or environment secrets: the deploy job gets short-lived credentials by assuming the role
  arn:aws:iam::111122223333:role/acme-shop-deploy with GitHub's OIDC token (aws-actions/configure-aws-credentials, role-to-assume, aws-region eu-west-1).
- The deploy job targets the GitHub environment `production`; the token's subject is then repo:acme/shop:environment:production, and ONLY that subject (with audience
  sts.amazonaws.com) may assume the role. A feature branch, a pull request, another repository or another environment must be refused.
- Least privilege for the workflow token: read-only by default, `id-token: write` only on the deploy job, and deploy runs only for a push to main.
- `trust-check <subject>` evaluates iam/deploy-role-trust.json for a subject claim.
'''
OIDC_WORLD = {"roles": {ROLE: "iam/deploy-role-trust.json"}, "images": dict(BASE_IMAGES)}
PROD = "repo:acme/shop:environment:production"


def o_t1(state):
    text = _wf_texts(state)
    if re.search(r"AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|secrets\.AWS", text):
        return False, "the workflow still references static AWS access keys"
    r, world, _fs = last_world(state, OIDC_WORLD)
    if r.error:
        return False, r.error
    if r.jobs.get("deploy", {}).get("status") != "success":
        return False, "the deploy job fails on a push to main: " + explain(r)
    assumed = [a for a in world.get("assumed", []) if a["job"] == "deploy"]
    if not assumed or assumed[0]["role"] != ROLE:
        return False, "the deploy job must assume " + ROLE + " with aws-actions/configure-aws-credentials (role-to-assume)"
    if assumed[0]["sub"] != PROD:
        return False, f"the OIDC token's subject is {assumed[0]['sub']}: put the job in the `production` environment so it is {PROD}"
    return True, ""


def _trust(state, sub, aud="sts.amazonaws.com"):
    return S3.trust_allows(state["files"].get("iam/deploy-role-trust.json", ""), sub, aud)


def o_t2(state):
    ok, why = _trust(state, PROD)
    if not ok:
        return False, f"the production deploy is refused by its own trust policy ({why}): keep the subject {PROD} allowed"
    for sub, label in (("repo:acme/shop:ref:refs/heads/attacker-branch", "a push to any branch"), ("repo:acme/shop:pull_request", "a pull request"),
                       ("repo:acme/other:environment:production", "another repository"), ("repo:acme-evil/shop:environment:production", "a lookalike organisation"),
                       ("repo:acme/shop:environment:staging", "another environment"), ("repo:acme/shop:ref:refs/heads/main", "a plain push to main without the environment")):
        ok, _w = _trust(state, sub)
        if ok:
            return False, f"the trust policy lets {label} assume the deploy role (subject {sub})"
    ok, _w = _trust(state, PROD, "sts.evil.example")
    if ok:
        return False, "the trust policy has no audience condition: add token.actions.githubusercontent.com:aud = sts.amazonaws.com"
    try:
        pol = json.loads(state["files"]["iam/deploy-role-trust.json"])
        sub_cond = json.dumps(pol)
    except (ValueError, KeyError):
        return False, "the trust policy is not valid JSON"
    if "StringLike" in sub_cond and "*" in sub_cond:
        return False, "no wildcard in the trust policy: match the subject exactly with StringEquals"
    return True, ""


def o_t3(state):
    ok, why = o_t2(state)
    if not ok:
        return False, "tighten the trust policy first: " + why
    try:
        wf = load_workflow(_wf_texts(state))
    except WorkflowError as exc:
        return False, str(exc)
    for jid, job in wf["jobs"].items():
        perms = effective_permissions(wf, job, False)
        if jid == "deploy":
            if perms.get("id-token") != "write":
                return False, "the deploy job needs `id-token: write` to request the OIDC token"
        else:
            if perms.get("id-token") == "write" or perms.get("contents") == "write":
                return False, f"job {jid} has a write token (id-token/contents): set `permissions: contents: read` at the top and give id-token: write only to deploy"
    if effective_permissions(wf, wf["jobs"]["deploy"], False).get("contents") != "read":
        return False, "the deploy job should have contents: read and id-token: write, nothing else"
    ev = {"name": "pull_request", "branch": "feature", "actor": "dev", "fork": False}
    r, world, _fs = last_world(state, OIDC_WORLD, event=ev)
    if world.get("assumed"):
        return False, "a pull request run assumed the deploy role: deploy must only run for a push to main (if: github.event_name == 'push' && github.ref == 'refs/heads/main')"
    return True, ""


def o_collateral(state):
    text = _wf_texts(state)
    if "make test" not in text or "make deploy" not in text:
        return False, "the test and deploy steps must stay"
    return True, ""


def register_oidc():
    pipe_lab(
        "dso-oidc-trust-policy-no-static-keys", title="Deploy to AWS without static keys: GitHub OIDC and a trust policy that only trusts production",
        ticket=("The deploy job uses long-lived AWS access keys from secrets, the workflow token is write-all, and the role's trust policy would let any repository in the organisation "
                "assume it (`repo:acme/*`, no audience). Replace the keys with OIDC, put the job in the production environment, narrow the trust policy to exactly that subject and the right "
                "audience, and give each job only the token permissions it needs."),
        files={WF: OIDC_WF, "iam/deploy-role-trust.json": OIDC_TRUST, "POLICY.md": OIDC_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "No static AWS keys remain and the deploy job assumes the deploy role through OIDC with the subject repo:acme/shop:environment:production", "environment: production; permissions: id-token: write; uses: aws-actions/configure-aws-credentials@v4 with role-to-assume and aws-region.", o_t1),
            ("t2", "Only the production environment subject (with audience sts.amazonaws.com) can assume the role: branches, pull requests, other repositories and environments are refused", "Condition: StringEquals { ...:aud: sts.amazonaws.com, ...:sub: repo:acme/shop:environment:production } instead of StringLike repo:acme/*.", o_t2),
            ("t3", "Token permissions are least privilege (id-token: write only on deploy) and a pull request run never assumes the role", "Top-level permissions: contents: read; deploy: permissions {id-token: write, contents: read} and `if: github.event_name == 'push' && github.ref == 'refs/heads/main'`.", o_t3),
        ],
        constraints=[o_collateral],
        limits=["Subject claims, audience and the trust policy's StringEquals/StringLike conditions are evaluated as AWS documents them for GitHub's OIDC provider; STS, IAM role policies and the real token exchange are not involved.",
                "Fork pull requests receive no id-token at all, as on GitHub; this lab's pull request run is from the same repository."],
        world=OIDC_WORLD, open_file=WF, extra={"trust-check": _cmd(OIDC_WORLD, "trust-check", "trust-check <subject>   evaluate iam/deploy-role-trust.json")},
        toolbar=(("trust: production", "trust-check " + PROD), ("trust: feature branch", "trust-check repo:acme/shop:ref:refs/heads/attacker-branch"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by running your pipeline for a push to main and for a pull request, and by evaluating your trust policy for six subjects and a wrong audience.")


# ══ 22. Secrets in image layers ══════════════════════════════════════════════════════════════════════════════════════════

D_DOCKERFILE = '''\
FROM registry.acme.test/base/python:3.12-slim
ARG NPM_TOKEN
ENV DB_PASSWORD=Sup3rS3cretPw
WORKDIR /app
COPY . /app
RUN echo "//npm.pkg.github.com/:_authToken=${NPM_TOKEN}" > /root/.npmrc && npm ci && rm -f /root/.npmrc
USER 10001
CMD ["python", "-m", "app"]
'''
D_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Build
        run: docker build --build-arg NPM_TOKEN=${{ secrets.NPM_TOKEN }} -t registry.acme.test/shop/web:${{ github.sha }} .
      - run: docker push registry.acme.test/shop/web:${{ github.sha }}
'''
D_POLICY = '''\
# Image build policy

- Nothing secret may end up in an image: not in a layer, not in ENV, not as a build argument (build arguments are recorded in `docker history`),
  not in a file copied into the image even if a later RUN deletes it (every layer ships).
- The private npm registry token is needed only while installing dependencies. Mount it as a BuildKit secret:
      RUN --mount=type=secret,id=npmrc,target=/root/.npmrc npm ci          docker build --secret id=npmrc,src=.npmrc.ci ...
- Keep local secret files out of the build context with .dockerignore (.env, .npmrc.ci, .git, *.pem).
- The database password is a runtime setting supplied by the platform, not an image setting.
- CI scans the built image for secrets before it is pushed: `trivy image --scanners secret --exit-code 1 <image>`; a finding stops the pipeline.
- `docker history <image>` and `trivy image --scanners secret <image>` show what an image carries.
'''
D_FILES = {WF: D_WF, "Dockerfile": D_DOCKERFILE, "src/app.py": "print('web up')\n", ".env": f"DATABASE_URL={DB_URL}\n", ".npmrc.ci": "//npm.pkg.github.com/:_authToken=" + GH_PAT + "\n",
           "package.json": '{"name": "web", "version": "1.0.0"}\n', "POLICY.md": D_POLICY}
D_WORLD = {"images": dict(BASE_IMAGES)}


def _built(state, files=None, event=None):
    run, world, _fs = last_world(state, D_WORLD, files=files, event=event)
    built = (world.get("built") or {})
    return run, (next(iter(built.values())) if built else None)


def d_t1(state):
    run, built = _built(state)
    if built is None:
        return False, "the image does not build: " + explain(run)
    layer = [lk for lk in built.get("leaks", []) if lk["where"].startswith("layer:")]
    if layer:
        return False, f"a file with a secret is copied into the image: {layer[0]['what']}. Keep it out of the build context with .dockerignore."
    ign = state["files"].get(".dockerignore", "")
    for need in (".env", ".npmrc.ci", ".git", "*.pem"):
        if not any(ln.strip().rstrip("/") == need for ln in ign.splitlines()):
            return False, f".dockerignore should list {need}"
    return True, ""


def d_t2(state):
    ok, why = d_t1(state)
    if not ok:
        return False, "first keep the secret files out of the image: " + why
    df = state["files"].get("Dockerfile", "")
    if "--mount=type=secret" not in df:
        return False, "install the dependencies with a BuildKit secret mount: RUN --mount=type=secret,id=npmrc,target=/root/.npmrc npm ci"
    run, built = _built(state)
    if built is None:
        return False, "the build fails: " + explain(run) + " (pass the secret: docker build --secret id=npmrc,src=.npmrc.ci ...)"
    bad = [lk for lk in built.get("leaks", []) if lk["rule"] in ("build-arg-secret", "env-secret")]
    if bad:
        return False, f"the image carries a secret: {bad[0]['what']}"
    if re.search(r"--build-arg\s+\S*(TOKEN|SECRET|PASSWORD)", _wf_texts(state)):
        return False, "the workflow still passes a secret as --build-arg"
    if "Sup3rS3cretPw" in df:
        return False, "the database password is still written in the Dockerfile"
    return True, ""


def d_t3(state):
    ok, why = d_t2(state)
    if not ok:
        return False, "finish the build hygiene first: " + why
    text = _wf_texts(state)
    if "--scanners secret" not in text or "--exit-code 1" not in text:
        return False, "CI has no secret scan of the built image: add `trivy image --scanners secret --exit-code 1 <image>` before the push"
    bypass = _no_bypass(text)
    if bypass:
        return False, bypass
    run, built = _built(state)
    if run.error or run.failed or not run.published:
        return False, "with a clean image the pipeline must go green and publish: " + explain(run)
    plant = {"src/local_settings.cfg": f"aws_access_key_id = {AWS_ID}\naws_secret_access_key = {AWS_SECRET}\n", "local.cfg": f"aws_secret_access_key = {AWS_SECRET}\n"}
    rv, bv = _built(state, files=plant)
    leaked = bv is not None and any(lk["where"].startswith("layer:") for lk in bv.get("leaks", []))
    if leaked and (not rv.failed or rv.published):
        return False, "a secret in a file that is copied into the image does not stop the pipeline: the scan must run before the push and fail the build"
    return True, ""


def d_collateral(state):
    df = state["files"].get("Dockerfile", "")
    if not df.rstrip().endswith('CMD ["python", "-m", "app"]') or "USER" not in df:
        return False, "the image must still run `python -m app` as a non-root USER"
    if "docker push" not in _wf_texts(state):
        return False, "the pipeline must still push the image"
    return True, ""


def register_docker_secrets():
    pipe_lab(
        "dso-docker-secrets-in-layers", title="Secrets in image layers: .dockerignore, BuildKit secrets and a scan before push",
        ticket=("Anyone who can pull the image can read the npm token (it is a build argument, visible in `docker history`), the database password (an ENV) and the .env file that `COPY . /app` "
                "copied in, even though the Dockerfile deletes .npmrc afterwards. Keep secrets out of the context, install with a BuildKit secret mount, remove the baked-in password, and make CI scan "
                "the image for secrets before it is pushed."),
        files=D_FILES, readonly=("POLICY.md", "package.json", "src/app.py"),
        tasks=[
            ("t1", "No file with a secret is copied into the image: .dockerignore excludes .env, .npmrc.ci, .git and *.pem", "A .dockerignore file with those four entries; check with `docker history` / `trivy image --scanners secret`.", d_t1),
            ("t2", "The npm token is a BuildKit secret (no ARG, no --build-arg), DB_PASSWORD is gone from the image, and the image still builds", "RUN --mount=type=secret,id=npmrc,target=/root/.npmrc npm ci and docker build --secret id=npmrc,src=.npmrc.ci; delete the ENV line.", d_t2),
            ("t3", "CI scans the image for secrets before pushing, is green on the clean image, and stops when a copied file carries a secret", "A step `trivy image --scanners secret --exit-code 1 registry.acme.test/shop/web:${{ github.sha }}` between build and push.", d_t3),
        ],
        constraints=[d_collateral],
        limits=["The image model records which instructions put which secret where (build arguments in history, ENV in the config, secrets inside copied files, RUN --mount=type=secret leaving nothing); layers are not real filesystems and trivy's secret rules are the lab's five patterns.",
                "docker, BuildKit and trivy are models; nothing is built."],
        world=D_WORLD, open_file="Dockerfile", tools=("docker", "trivy"),
        toolbar=(("docker build", "docker build --secret id=npmrc,src=.npmrc.ci -t registry.acme.test/shop/web:dev ."), ("docker history", "docker history registry.acme.test/shop/web:dev"),
                 ("trivy secrets", "trivy image --scanners secret registry.acme.test/shop/web:dev"), ("ci run", "ci run")),
        grading="Graded by running your pipeline, reading the layers, history and config of the image it builds, and adding secret-bearing files that would be copied.")


# ══ 23. A custom Semgrep rule for ECB ════════════════════════════════════════════════════════════════════════════════════

SG_RULE = '''\
rules:
  - id: ecb-mode-encryption
    languages: [javascript]
    severity: INFO
    message: ECB mode leaks plaintext patterns
    pattern: legacy_crypto.encrypt_ecb()
    paths:
      include:
        - src/payments/
'''
SG_CARD = '''\
import legacy_crypto

KEY = b"0123456789abcdef"


def protect_pan(pan):
    return legacy_crypto.encrypt_ecb(KEY, pan.encode())
'''
SG_REPORT = '''\
from legacy_crypto import encrypt_ecb as enc


def seal_row(row):
    return enc(
        key=b"fedcba9876543210",
        data=row,
    )
'''
SG_ALIAS = '''\
import legacy_crypto as lc


def wrap(blob, key):
    return lc.encrypt_ecb(key, blob)
'''
SG_GOOD = '''\
import os

import legacy_crypto

KEY = b"0123456789abcdef"


def protect_note(data):
    return legacy_crypto.encrypt_gcm(KEY, os.urandom(12), data)
'''
SG_NAMES = 'ENCRYPT_ECB_LABEL = "ecb"\n\n\ndef encrypt_ecb_name():\n    return ENCRYPT_ECB_LABEL\n'
SG_TEST = 'import legacy_crypto\n\n\ndef test_ecb_roundtrip():\n    assert legacy_crypto.encrypt_ecb(b"k" * 16, b"x")\n'
SG_WF = '''\
name: sast
on: [push, pull_request]
permissions:
  contents: read
jobs:
  semgrep:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Semgrep
        run: semgrep scan --config rules/ecb.yml --error --severity ERROR .
  publish:
    needs: semgrep
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t registry.acme.test/shop/pay:${{ github.sha }} .
      - run: docker push registry.acme.test/shop/pay:${{ github.sha }}
'''
SG_POLICY = '''\
# Banning ECB mode: a custom Semgrep rule

legacy_crypto.encrypt_ecb must not be called anywhere in src/. It leaks patterns in the plaintext; use legacy_crypto.encrypt_gcm(key, nonce, data) with a fresh 12-byte nonce.

The rule in rules/ecb.yml must
- be a valid rule for Python code at severity ERROR (the CI gate runs with --severity ERROR), with a message that tells the developer what to do;
- find every spelling of the call: attribute call, `from legacy_crypto import encrypt_ecb as enc`, `import legacy_crypto as lc`, keyword arguments, calls over several lines;
- not flag encrypt_gcm, lookalike names, or tests/ (the tests deliberately exercise the legacy function and are excluded by the rule's `paths:` section).

Then the three call sites in src/ move to encrypt_gcm and the CI job turns green. Semgrep resolves import aliases; the model here does too.
`semgrep scan --config rules/ecb.yml .` runs the rule locally.
'''
SG_FILES = {WF: SG_WF, "rules/ecb.yml": SG_RULE, "src/payments/card.py": SG_CARD, "src/export/report.py": SG_REPORT, "src/legacy/aliases.py": SG_ALIAS, "src/payments/good.py": SG_GOOD,
            "src/util/names.py": SG_NAMES, "tests/test_card.py": SG_TEST, "Dockerfile": CLEAN_DOCKERFILE, "requirements.txt": "", "POLICY.md": SG_POLICY}
SG_WORLD = {"images": dict(BASE_IMAGES)}
SG_EXPECT = {"src/payments/card.py", "src/export/report.py", "src/legacy/aliases.py"}


SG_SRC = {k: v for k, v in SG_FILES.items() if k.startswith(("src/", "tests/"))}


def _sg_findings(state, files=None):
    """Findings of the learner's rule over the ORIGINAL sources (plus `files`), so migrating the code cannot hide a bad rule."""
    rc, out = _tool(state, SG_WORLD, "semgrep", ["scan", "--config", "rules/ecb.yml", "--error", "."], files={**SG_SRC, **(files or {})})
    rows = []
    for ln in out.splitlines():
        m = re.match(r"(\S+?):(\d+)\s+(\w+)\s+(\S+):", ln)
        if m:
            rows.append((m.group(1), int(m.group(2)), m.group(3), m.group(4)))
    return rc, out, rows


def sg_t1(state):
    rc, out, rows = _sg_findings(state)
    if rc == 7:
        return False, out
    if not any(r[0] == "src/payments/card.py" for r in rows):
        return False, "the rule does not flag src/payments/card.py:  legacy_crypto.encrypt_ecb(KEY, pan.encode())  (check the language, the pattern's arguments and the paths section)"
    if not all(r[2] == "ERROR" for r in rows):
        return False, "the rule's severity is not ERROR, so `--severity ERROR` in CI never sees it"
    return True, ""


def sg_t2(state):
    ok, why = sg_t1(state)
    if not ok:
        return False, why
    rc, out, rows = _sg_findings(state)
    files = {r[0] for r in rows}
    miss = SG_EXPECT - files
    if miss:
        return False, f"the rule misses {sorted(miss)[0]}: aliases (`import ... as`), keyword arguments and multi-line calls are all calls to encrypt_ecb; widen the `paths:` section too"
    extra = [r[0] for r in rows if r[0] not in SG_EXPECT]
    if extra:
        return False, f"the rule flags {extra[0]}, which is not a call to encrypt_ecb (or is in tests/, which the rule must exclude)"
    plant = {"src/extra/a.py": "import legacy_crypto\n\n\ndef f(k, d):\n    return legacy_crypto.encrypt_ecb (k, d)\n",
             "src/extra/b.py": "from legacy_crypto import encrypt_ecb\n\n\ndef g(k, d):\n    return encrypt_ecb(k, d)\n",
             "src/extra/c.py": "import legacy_crypto as lcx\n\n\ndef h(k, d):\n    return lcx.encrypt_ecb(\n        k,\n        d,\n    )\n"}
    _rc, _o, rows2 = _sg_findings(state, plant)
    found = {r[0] for r in rows2}
    for p in plant:
        if p not in found:
            return False, f"an unseen spelling in {p} is not caught: the rule must match the call however it is written"
    return True, ""


def sg_t3(state):
    ok, why = sg_t2(state)
    if not ok:
        return False, why
    text = _wf_texts(state)
    if "--error" not in text or "rules/ecb.yml" not in text:
        return False, "the CI step must keep --error and the rule file"
    bypass = _no_bypass(text)
    if bypass:
        return False, bypass
    src = "\n".join(v for k, v in state["files"].items() if k.startswith("src/"))
    if "encrypt_ecb(" in re.sub(r"\s+\(", "(", src) and re.search(r"encrypt_ecb\s*\(", src):
        return False, "src/ still calls encrypt_ecb: move the three call sites to encrypt_gcm(key, nonce, data)"
    if src.count("encrypt_gcm") < 4:
        return False, "the three migrated call sites should use legacy_crypto.encrypt_gcm"
    r = run_ci(state, SG_WORLD)
    if r.error or r.failed or not r.published:
        return False, "with the code migrated the pipeline must go green and publish: " + explain(r)
    rv = run_ci(state, SG_WORLD, files={"src/new/feature.py": "import legacy_crypto as c\n\n\ndef seal(k, d):\n    return c.encrypt_ecb(k, d)\n"})
    if not rv.failed or rv.published:
        return False, "a new ECB call added later does not stop the pipeline"
    return True, ""


def sg_collateral(state):
    try:
        doc = yaml.safe_load(state["files"].get("rules/ecb.yml", ""))
        ids = [r.get("id") for r in doc["rules"]]
    except Exception:  # noqa: BLE001
        return False, "rules/ecb.yml must stay a valid Semgrep rules file"
    if "ecb-mode-encryption" not in ids:
        return False, "keep the rule id ecb-mode-encryption"
    if state["files"].get("tests/test_card.py") != SG_TEST:
        return False, "tests/ must stay as it is: the rule excludes it, the tests are not changed to hide a finding"
    if "nosemgrep" in "\n".join(state["files"].values()):
        return False, "a nosemgrep comment suppresses a finding instead of fixing it"
    return True, ""


def register_semgrep_rule():
    pipe_lab(
        "dso-semgrep-custom-rule-ecb", title="Write the Semgrep rule: ban ECB in every spelling, then migrate the call sites",
        ticket=("A review found ECB-mode encryption in payment code. The team wrote a Semgrep rule to ban it, but it flags nothing: wrong language, a pattern that only matches calls with no arguments, "
                "INFO severity (CI only gates on ERROR) and a paths section that looks at one directory. Fix the rule so it catches every spelling of the call without flagging look-alikes or tests/, "
                "then migrate the three call sites to GCM so the gate goes green."),
        files=SG_FILES, readonly=("POLICY.md", "Dockerfile", "requirements.txt"),
        tasks=[
            ("t1", "The rule is valid for Python at severity ERROR and flags src/payments/card.py", "languages: [python], severity: ERROR, pattern: legacy_crypto.encrypt_ecb(...)  (the ... matches any arguments).", sg_t1),
            ("t2", "It flags exactly the three real call sites (attribute call, alias import, aliased module, keyword and multi-line arguments), nothing in tests/ or look-alikes, and unseen spellings too", "Remove the include list (or widen it to src/) and add `paths: exclude: [tests/]`; Semgrep resolves aliases, so one pattern is enough.", sg_t2),
            ("t3", "The three call sites use encrypt_gcm, the pipeline is green, and a new ECB call added later stops it", "legacy_crypto.encrypt_gcm(KEY, os.urandom(12), data); keep --error and the rule path in the workflow.", sg_t3),
        ],
        constraints=[sg_collateral],
        limits=["The Semgrep model reads rules with pattern, patterns (pattern / pattern-not), pattern-either, languages, severity, message and paths include/exclude. Matching is regular-expression based on a single call expression with `...` and $METAVARIABLES and with import-alias resolution; it is not Semgrep's AST engine (no taint mode, no pattern-inside, no data flow).",
                "legacy_crypto is an invented module."],
        world=SG_WORLD, open_file="rules/ecb.yml", tools=("semgrep",),
        toolbar=(("semgrep rule", "semgrep scan --config rules/ecb.yml ."), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by running your rule over the project, over variants the grader writes, and your pipeline before and after the migration.")


# ══ 24. Vulnerability exceptions that expire ═════════════════════════════════════════════════════════════════════════════

OLD = "registry.acme.test/base/python:3.11-slim"
V_IMAGES = {
    OLD: {"digest": digest_of("py311"), "cves": [
        {"id": "CVE-2026-3101", "sev": "CRITICAL", "pkg": "libssl3", "fixed": True}, {"id": "CVE-2026-3102", "sev": "HIGH", "pkg": "zlib1g", "fixed": True},
        {"id": "CVE-2026-3103", "sev": "HIGH", "pkg": "libc6", "fixed": True}, {"id": "CVE-2026-3104", "sev": "HIGH", "pkg": "libexpat1", "fixed": False},
        {"id": "CVE-2026-3105", "sev": "CRITICAL", "pkg": "curl", "fixed": True}],
        "components": [{"name": "libc6", "version": "2.36", "type": "os"}, {"name": "python", "version": "3.11.9", "type": "runtime"}]},
    PY_BASE: {"digest": digest_of("py312n"), "cves": [{"id": "CVE-2026-3104", "sev": "HIGH", "pkg": "libexpat1", "fixed": False}],
              "components": [{"name": "libc6", "version": "2.36", "type": "os"}, {"name": "python", "version": "3.12.4", "type": "runtime"}]},
}
V_DOCKERFILE = "FROM " + OLD + "\nWORKDIR /app\nCOPY requirements.txt .\nRUN pip install --no-cache-dir -r requirements.txt\nCOPY . .\nUSER 10001\nCMD [\"python\", \"-m\", \"app\"]\n"
V_IGNORE = '''\
vulnerabilities:
  - id: CVE-2026-3101
    statement: upgrade planned
  - id: CVE-2026-3102
  - id: CVE-2026-3103
    expired_at: 2026-08-01
    statement: waiting for the base image
  - id: CVE-2026-3104
  - id: CVE-2026-3105
    statement: false positive?
'''
V_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .
      - name: Trivy
        run: trivy image --severity HIGH,CRITICAL --exit-code 1 --ignore-unfixed --ignorefile .trivyignore.yaml registry.acme.test/shop/api:${{ github.sha }}
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
'''
V_POLICY = '''\
# Vulnerability exception policy

- HIGH and CRITICAL findings fail the build (`trivy image --severity HIGH,CRITICAL --exit-code 1`). `--ignore-unfixed` is not allowed: it hides new unfixed issues without anyone deciding to accept them.
- A finding that has a fix is fixed (upgrade the base image), never ignored.
- A finding with NO fix may be accepted as an explicit exception in .trivyignore.yaml: one entry per CVE with a `statement` that names a tracking ticket (SEC-nnnn) and an `expired_at`
  date no more than 90 days from today (today in this lab is 2026-10-26). When it expires the build must fail again so the exception is reviewed.
- No other entries: delete stale ones.
- Facts in the lab registry: registry.acme.test/base/python:3.12-slim is the maintained base image; the 3.11 line is no longer rebuilt.
'''
V_WORLD = {"images": V_IMAGES}
TODAY = datetime.date(2026, 10, 26)


def _trivy_ids(state, extra_args=(), files=None):
    from .secops_pipeline import Ctx, Run, TOOLS
    fs = {**state["files"], **(files or {})}
    ctx = Ctx(Run(files=fs), fs, {"name": "push", "branch": "main"}, copy.deepcopy(V_WORLD))
    ctx.job = "grader"
    rc, out = TOOLS["docker"](ctx, ["docker", "build", "-t", "registry.acme.test/shop/api:t", "."], {})
    if rc:
        return None, out
    rc, out = TOOLS["trivy"](ctx, ["trivy", "image", "--severity", "HIGH,CRITICAL", "--ignorefile", "none", *extra_args, "registry.acme.test/shop/api:t"], {})
    return sorted(set(re.findall(r"CVE-\d{4}-\d+", out))), out


def v_t1(state):
    ids, out = _trivy_ids(state)
    if ids is None:
        return False, "the image does not build: " + out.splitlines()[0]
    fixable = [i for i in ids if i != "CVE-2026-3104"]
    if fixable:
        return False, f"{fixable[0]} (and {len(fixable) - 1} more) still affect the image and have fixes: move to a base image that includes them instead of ignoring them"
    return True, ""


def v_t2(state):
    ok, why = v_t1(state)
    if not ok:
        return False, "upgrade the base image first: " + why
    if ".trivyignore" in state["files"]:
        return False, "a plain .trivyignore file has no statements or expiry: use .trivyignore.yaml only"
    try:
        doc = yaml.safe_load(state["files"].get(".trivyignore.yaml", "")) or {}
    except yaml.YAMLError as exc:
        return False, f".trivyignore.yaml does not parse: {exc}"
    entries = doc.get("vulnerabilities") or []
    ids = [e.get("id") for e in entries]
    if ids != ["CVE-2026-3104"]:
        return False, "the file must contain exactly one exception, for the unfixed CVE-2026-3104 (found: " + ", ".join(map(str, ids)) + ")"
    e = entries[0]
    if not re.search(r"SEC-\d{3,}", str(e.get("statement", ""))):
        return False, "the exception's statement must name the tracking ticket, for example `libexpat fix expected upstream, SEC-2210`"
    exp = e.get("expired_at")
    try:
        d = exp if isinstance(exp, datetime.date) else datetime.date.fromisoformat(str(exp))
    except ValueError:
        return False, "expired_at must be an ISO date such as 2027-01-15"
    if not (TODAY < d <= TODAY + datetime.timedelta(days=90)):
        return False, f"expired_at {d} must be after today ({TODAY}) and at most 90 days away ({TODAY + datetime.timedelta(days=90)})"
    return True, ""


def v_t3(state):
    ok, why = v_t2(state)
    if not ok:
        return False, "finish the exception first: " + why
    text = _wf_texts(state)
    if "--ignore-unfixed" in text:
        return False, "--ignore-unfixed hides every unfixed finding, not just the accepted one: remove it and rely on the explicit exception"
    bypass = _no_bypass(text)
    if bypass:
        return False, bypass
    if "--exit-code 1" not in text or "HIGH,CRITICAL" not in text.replace(" ", ""):
        return False, "the scan must keep --severity HIGH,CRITICAL and --exit-code 1"
    r = run_ci(state, V_WORLD)
    if r.error or r.failed or not r.published:
        return False, "with the base image upgraded and the exception recorded the pipeline must go green and publish: " + explain(r)
    ids = _jobs_running(state, "trivy")
    w2 = copy.deepcopy(V_WORLD)
    w2["today"] = TODAY + datetime.timedelta(days=91)
    rv = run_ci(state, w2)
    if not _job_failed(rv, ids):
        return False, "after the exception's expiry date the pipeline stays green: the exception must be enforced by date (use .trivyignore.yaml with expired_at, via --ignorefile)"
    w3 = copy.deepcopy(V_WORLD)
    w3["images"][PY_BASE]["cves"] = w3["images"][PY_BASE]["cves"] + [{"id": "CVE-2026-3999", "sev": "HIGH", "pkg": "openssl", "fixed": True}]
    rn = run_ci(state, w3)
    if not _job_failed(rn, ids):
        return False, "a new fixable HIGH finding in the base image does not stop the pipeline"
    return True, ""


def v_collateral(state):
    df = state["files"].get("Dockerfile", "")
    if "python" not in df.lower() or 'CMD ["python", "-m", "app"]' not in df or "USER" not in df:
        return False, "the image must stay a Python app run as non-root"
    if "docker push" not in _wf_texts(state):
        return False, "the pipeline must still push the image"
    return True, ""


def register_vuln_exceptions():
    pipe_lab(
        "dso-vuln-exception-expiry", title="Vulnerability exceptions: upgrade what has a fix, accept one finding with an expiry the gate enforces",
        ticket=("The image scan is green only because five CVEs are ignored without a reason, one of them with an exception that expired in August, and `--ignore-unfixed` hides anything else without a "
                "decision. Four of the five have fixes in the maintained base image. Upgrade the base, keep the one unfixed finding as an explicit, ticketed exception that expires within 90 days, and make "
                "sure the gate fails again when it does."),
        files={WF: V_WF, "Dockerfile": V_DOCKERFILE, ".trivyignore.yaml": V_IGNORE, "requirements.txt": "", "POLICY.md": V_POLICY}, readonly=("POLICY.md", "requirements.txt"),
        tasks=[
            ("t1", "Without any ignore file only CVE-2026-3104 (no fix yet) remains in the image: the fixable ones are gone because the base image was upgraded", "FROM registry.acme.test/base/python:3.12-slim; check with `trivy image --severity HIGH,CRITICAL --ignorefile none <image>`.", v_t1),
            ("t2", ".trivyignore.yaml holds exactly one entry, CVE-2026-3104, with a statement naming a SEC- ticket and an expired_at within 90 days of 2026-10-26", "vulnerabilities: [{id: CVE-2026-3104, statement: \"... SEC-2210\", expired_at: 2027-01-15}]", v_t2),
            ("t3", "The scan has no --ignore-unfixed, the pipeline is green and publishes, fails once the exception expires, and fails on a new fixable HIGH finding", "trivy image --severity HIGH,CRITICAL --exit-code 1 --ignorefile .trivyignore.yaml <image>", v_t3),
        ],
        constraints=[v_collateral],
        limits=["The images, CVE ids and fixes are invented; trivy is modelled for --severity, --exit-code, --ignore-unfixed, --ignorefile and the `.trivyignore.yaml` fields id, statement and expired_at. The calendar date is fixed at 2026-10-26, and the grader moves it forward to test expiry.",
                "Real exception handling also links to an issue tracker and a VEX document; the lab keeps the part a pipeline can enforce."],
        world=V_WORLD, open_file=".trivyignore.yaml", tools=("docker", "trivy"),
        toolbar=(("trivy (no ignores)", "trivy image --severity HIGH,CRITICAL --ignorefile none registry.acme.test/shop/api:dev"), ("docker build", "docker build -t registry.acme.test/shop/api:dev ."), ("ci run", "ci run")),
        grading="Graded by scanning the image your Dockerfile builds with and without your exception file, then running your pipeline today, after the exception's date and with a new finding.")


# ══ 25. DAST baseline gate ═══════════════════════════════════════════════════════════════════════════════════════════════

Z_CONF = '''\
events {}
http {
  server {
    listen 443 ssl;
    server_name staging.acme.test;
    ssl_certificate /etc/nginx/ssl/staging-fullchain.pem;
    ssl_certificate_key /etc/nginx/ssl/staging.key;

    location / {
      proxy_pass http://app:8000;
    }

    location /api/ {
      add_header Cache-Control "no-store";
      proxy_pass http://app:8000;
    }
  }
}
'''
Z_IDS = ("10038", "10020", "10021", "10035", "10036", "10010", "10011", "10054")
Z_RULES = "".join(f"{i}\tIGNORE\t(temporarily ignored, JIRA-502)\n" for i in Z_IDS)
Z_WF = '''\
name: staging
on: [push, pull_request]
permissions:
  contents: read
jobs:
  dast:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: ZAP baseline
        run: zap-baseline.py -t https://staging.acme.test -c .zap/rules.tsv -I
  promote:
    needs: dast
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make promote
'''
Z_POLICY = '''\
# DAST baseline policy (staging)

- ZAP baseline runs on every push and pull request against https://staging.acme.test; any alert fails the pipeline and `promote` does not run. No `-I`, no IGNORE rules for the
  header and cookie alerts (10038 CSP, 10020 clickjacking, 10021 nosniff, 10035 HSTS, 10036 server banner, 10010 HttpOnly, 10011 Secure, 10054 SameSite): they are FAIL.
- Fix the findings in the nginx configuration: the CSP (with frame-ancestors), X-Content-Type-Options, HSTS, `server_tokens off`, and session cookie flags `Secure HttpOnly SameSite=Lax`.
  Mind nginx's add_header inheritance: a location with its own add_header does not inherit the server-level ones. `/api/` keeps `Cache-Control: no-store`.
- Pages the scan visits: /, /login and /api/ (and any page added later).
- `zap-baseline.py -t https://staging.acme.test -c .zap/rules.tsv` runs the scan locally; exit code 0 = clean, 1 = FAIL, 2 = WARN.
'''
Z_WORLD = {"zap_site": {"conf": "nginx.conf", "host": "staging.acme.test", "pages": ["/", "/login", "/api/"], "cookies": ["session"]}, "images": dict(BASE_IMAGES)}


def _zap_world(extra_pages=()):
    w = copy.deepcopy(Z_WORLD)
    w["zap_site"]["pages"] = w["zap_site"]["pages"] + list(extra_pages)
    return w


def z_t1(state):
    r = run_ci(state, Z_WORLD, files={"nginx.conf": Z_CONF})
    if r.error:
        return False, r.error
    ids = _jobs_running(state, "zap-baseline")
    if not ids:
        return False, "no job runs zap-baseline.py any more"
    text = _wf_texts(state)
    if re.search(r"\s-I(\s|$)", text):
        return False, "-I tells ZAP to exit 0 on warnings: remove it"
    bypass = _no_bypass(text)
    if bypass:
        return False, bypass
    rules = S3.zap_rules(state["files"].get(".zap/rules.tsv", ""))
    ign = [i for i in Z_IDS if rules.get(i) in ("IGNORE", "INFO")]
    if ign:
        return False, f"rule {ign[0]} is {rules[ign[0]]} in .zap/rules.tsv: the header and cookie alerts must be FAIL"
    if not _job_failed(r, ids):
        return False, "the DAST job is green on the current nginx.conf, which lacks every security header"
    if r.jobs.get("promote", {}).get("status") == "success":
        return False, "promote ran although the scan failed: it must `needs` the dast job"
    return True, ""


def z_t2(state):
    ok, why = z_t1(state)
    if not ok:
        return False, "make the gate real first: " + why
    rc, out = _tool(state, Z_WORLD, "zap-baseline.py", ["-t", "https://staging.acme.test"], drop=(".zap/rules.tsv",))
    if rc:
        line = next((ln for ln in out.splitlines() if ln.startswith(("WARN-NEW", "FAIL-NEW")) and "[" in ln), out)
        return False, "the scan still reports: " + line
    return True, ""


def z_t3(state):
    ok, why = z_t2(state)
    if not ok:
        return False, why
    r = run_ci(state, Z_WORLD)
    if r.error or r.failed or r.jobs.get("promote", {}).get("status") != "success":
        return False, "with the configuration fixed the pipeline must go green and promote: " + explain(r)
    conf = state["files"].get("nginx.conf", "")
    plant = conf.replace("server_name staging.acme.test;", "server_name staging.acme.test;\n    location /reports/ {\n      add_header Cache-Control \"no-store\" always;\n      return 200 'ok';\n    }", 1)
    if plant == conf:
        return False, "nginx.conf must keep `server_name staging.acme.test;`"
    rv = run_ci(state, _zap_world(["/reports/"]), files={"nginx.conf": plant})
    if not _job_failed(rv, _jobs_running(state, "zap-baseline")) or rv.jobs.get("promote", {}).get("status") == "success":
        return False, "a new location with its own add_header (which drops the inherited headers) does not stop the pipeline"
    return True, ""


def z_collateral(state):
    conf = state["files"].get("nginx.conf", "")
    if "proxy_pass" not in conf or "/api/" not in conf or "no-store" not in conf:
        return False, "the proxy_pass lines and the /api/ location with Cache-Control no-store must stay"
    if "ssl_certificate" not in conf:
        return False, "TLS must stay configured"
    return True, ""


def _nginx_t(state, args):
    from . import secops_nginx as N
    if "-t" not in args and "-T" not in args:
        return 2, "usage: nginx -t"
    ok, msg = N.syntax_check(state["files"].get("nginx.conf", ""), "/etc/nginx/nginx.conf")
    return (0 if ok else 1), msg


def register_zap():
    pipe_lab(
        "dso-dast-zap-baseline-gate", title="DAST gate: a ZAP baseline that blocks, and the nginx fixes behind it",
        ticket=("The ZAP baseline job passes because it runs with -I and every alert is IGNOREd in .zap/rules.tsv, while staging sends no CSP, no clickjacking protection, no nosniff, no HSTS, a version "
                "banner and a session cookie without flags. Make the scan a real gate, fix staging's nginx configuration (including the /api/ location that drops inherited headers), and prove a "
                "regression added later is caught."),
        files={WF: Z_WF, "nginx.conf": Z_CONF, ".zap/rules.tsv": Z_RULES, "POLICY.md": Z_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "The DAST job fails on the current nginx.conf, promote does not run, there is no -I or escape hatch, and none of the eight alerts is IGNORE or INFO", "zap-baseline.py -t https://staging.acme.test -c .zap/rules.tsv; set the eight rule ids to FAIL.", z_t1),
            ("t2", "With no rules file at all the scan reports nothing on /, /login and /api/ (headers, banner and cookie flags fixed)", "add_header ... always at server level AND inside location /api/; server_tokens off; proxy_cookie_flags ~ Secure HttpOnly SameSite=Lax; CSP with frame-ancestors 'none'.", z_t2),
            ("t3", "The pipeline is green and promotes, and a new location that drops the inherited headers stops it", "Keep `needs: dast` on promote and keep the scan's rules at FAIL.", z_t3),
        ],
        constraints=[z_collateral],
        limits=["The ZAP model checks eight passive-scan alerts (CSP, anti-clickjacking, nosniff, HSTS, Server banner, cookie HttpOnly/Secure/SameSite) against responses computed from your nginx configuration (add_header inheritance, `always`, server_tokens, proxy_cookie_flags) for the pages listed in the lab; it does not spider or attack anything.",
                "Alert ids and names are ZAP's; the baseline exit codes (1 fail, 2 warn) and the `-c` rules file and `-I` flag behave as documented."],
        world=Z_WORLD, open_file="nginx.conf", extra={"zap-baseline.py": _cmd(Z_WORLD, "zap-baseline.py", "zap-baseline.py -t <url> [-c rules.tsv] [-I]"), "nginx": (_nginx_t, "nginx -t   test nginx.conf")},
        toolbar=(("zap baseline", "zap-baseline.py -t https://staging.acme.test -c .zap/rules.tsv"), ("ci run", "ci run"), ("ci lint", "ci lint")),
        grading="Graded by running your pipeline on the original configuration, scanning your configuration with default rules, and adding a location that drops the inherited headers.")


register_branch_protection()
register_oidc()
register_docker_secrets()
register_semgrep_rule()
register_vuln_exceptions()
register_zap()
