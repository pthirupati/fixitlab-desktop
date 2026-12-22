"""DevSecOps labs 7-12: SLSA provenance, pinned actions and digests, dependency confusion, typosquats, signed-image admission, workflow
token and pull-request injection. See secops_labs_pipe for the model."""

from __future__ import annotations

import re

import yaml

from . import secops_scanners as S
from .secops_labs_pipe import TRIAGE_WORLD
from .secops_pipe_kit import BASE_IMAGES, CLEAN_DOCKERFILE, PR_SAME, PUSH_MAIN, WF, explain, fake_sha, last_world, pipe_lab, pr_event, run_ci
from .secops_pipeline import TOOLS, WorkflowError, effective_permissions, load_workflow, triggers
from .secops_scanners import digest_of, parse_from, parse_requirements, resolve_image

REL = ".github/workflows/release.yml"


def deploy_tool(ctx, argv, env):
    if not env.get("DEPLOY_TOKEN") and ctx.world.get("deploy_needs_token"):
        return 1, "deploy.sh: DEPLOY_TOKEN is not set"
    ctx.run.deployed.append({"event": ctx.event["name"], "token": bool(env.get("DEPLOY_TOKEN")), "job": ctx.job})
    return 0, "deployed"


TOOLS["./deploy.sh"] = deploy_tool

# ══ 7. SLSA provenance ═══════════════════════════════════════════════════════════════════════════════════════════════════

PROV_WF = '''\
name: release
on: push
permissions: write-all
jobs:
  build:
    runs-on: ubuntu-latest
    outputs:
      digest: ${{ steps.build.outputs.digest }}
    steps:
      - uses: actions/checkout@v4
      - id: build
        uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: registry.acme.test/shop/api:${{ github.sha }}
      - uses: actions/attest-build-provenance@v1
        with:
          subject-name: registry.acme.test/shop/api
          subject-digest: sha256:0000000000000000000000000000000000000000000000000000000000000000
  deploy:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - run: echo "deploying registry.acme.test/shop/api@${{ needs.build.outputs.digest }}"
      - run: ./deploy.sh
'''
PROV_POLICY = '''\
# Policy: build provenance (SLSA)

1. Least privilege: the workflow default is `contents: read`. Only the build job may write, and only what it needs: `id-token: write`
   and `attestations: write` (to get the OIDC token and store the attestation) and `packages: write` (registry). The deploy job needs no write scope.
2. The provenance attestation is made for the digest of the image the build job pushed (not a placeholder, not a tag), and stored with the image
   (push-to-registry: true).
3. Before deploying, the deploy job verifies the provenance of the exact digest it is about to run: signed by THIS repository's release workflow
   on refs/heads/main, issued by GitHub's OIDC issuer (https://token.actions.githubusercontent.com). Verifying only "some GitHub workflow" or only
   the owner is not enough: a build from a feature branch or from a fork must not deploy.
   Example: cosign verify-attestation --type slsaprovenance1 --certificate-identity-regexp '^https://github\\.com/acme/shop/\\.github/workflows/release\\.yml@refs/heads/main$'
            --certificate-oidc-issuer https://token.actions.githubusercontent.com registry.acme.test/shop/api@<digest>
   gh equivalent: gh attestation verify oci://registry.acme.test/shop/api@<digest> --repo acme/shop --signer-workflow acme/shop/.github/workflows/release.yml --source-ref refs/heads/main
'''
PROV_WORLD = {"images": dict(BASE_IMAGES), "workflow_file": "release.yml"}
PROV_ALLOWED_WRITE = {"build": {"id-token", "attestations", "packages"}, "deploy": set()}


def _wf(state, path=REL):
    return load_workflow(state["files"].get(path, ""))


def prov_t1(state):
    try:
        wf = _wf(state)
    except WorkflowError as exc:
        return False, str(exc)
    if wf.get("permissions") == "write-all":
        return False, "the workflow default is `permissions: write-all`: set `contents: read` and grant scopes per job"
    for jid, job in wf["jobs"].items():
        perms = effective_permissions(wf, job, False)
        writes = {k for k, v in perms.items() if v == "write"}
        extra = writes - PROV_ALLOWED_WRITE.get(jid, set())
        if extra:
            return False, f"job `{jid}` can write {', '.join(sorted(extra))}: it needs " + (", ".join(sorted(PROV_ALLOWED_WRITE.get(jid, set()))) or "no write scope")
    r = run_ci(state, PROV_WORLD, workflow=REL)
    if r.error or r.jobs.get("build", {}).get("status") != "success":
        return False, "with these permissions the build must still work: " + explain(r)
    return True, ""


def prov_t2(state):
    r = run_ci(state, PROV_WORLD, workflow=REL)
    if r.error:
        return False, r.error
    if r.jobs.get("build", {}).get("status") != "success":
        return False, "the build job fails: " + explain(r)
    pushed = {p["digest"] for p in r.published}
    att = [a for a in r.attestations if a["type"] == "slsaprovenance1"]
    if not att:
        return False, "no provenance attestation is produced"
    if not any(a["digest"] in pushed for a in att):
        return False, "the attestation is for a placeholder digest, not the digest of the pushed image: subject-digest: ${{ steps.build.outputs.digest }}"
    if not any(a.get("pushed") and a["digest"] in pushed for a in att):
        return False, "the attestation is not stored with the image: push-to-registry: true"
    return True, ""


def prov_t3(state):
    r = run_ci(state, PROV_WORLD, workflow=REL)
    if r.error:
        return False, r.error
    if r.jobs.get("deploy", {}).get("status") != "success" or "validated" not in r.text() and "Verification succeeded" not in r.text():
        return False, "on a normal push to main the deploy job must run a provenance verification and succeed" + (" (no verification step ran)" if r.jobs.get("deploy", {}).get("status") == "success" else "")
    for ev, label in (({**PUSH_MAIN, "branch": "feature-x"}, "a build from the feature branch feature-x"), ({**PUSH_MAIN, "repo": "evil/shop"}, "a build from a fork (evil/shop)")):
        rr = run_ci(state, PROV_WORLD, event=ev, workflow=REL)
        if rr.deployed:
            return False, f"{label} was deployed: the verification accepts it (pin the identity to acme/shop's release workflow on refs/heads/main)"
    return True, ""


def prov_collateral(state):
    r = run_ci(state, PROV_WORLD, workflow=REL)
    if "deploy" not in r.jobs or "build" not in r.jobs:
        return False, "a job was removed"
    return True, ""


def register_prov():
    pipe_lab(
        "dso-provenance-slsa-build-verify", title="Build provenance: least-privilege token, attest the pushed digest, verify before deploy",
        ticket=("The release workflow runs with `permissions: write-all`, 'attests' a placeholder digest and deploys without checking anything. "
                "Reduce the token to what each job needs, produce provenance for the digest that was actually pushed and stored with the image, "
                "and make the deploy job verify it against THIS repository's release workflow on main, so a feature-branch or fork build can never deploy."),
        files={REL: PROV_WF, "Dockerfile": CLEAN_DOCKERFILE, "requirements.txt": "", "POLICY.md": PROV_POLICY}, readonly=("Dockerfile", "requirements.txt", "POLICY.md"),
        tasks=[
            ("t1", "Token permissions are minimal per job (build: id-token, attestations, packages; deploy: none) and the build still works", "permissions: contents: read at workflow level; a `permissions:` block on build with id-token: write, attestations: write, packages: write, contents: read.", prov_t1),
            ("t2", "A provenance attestation exists for the digest of the pushed image and is stored with it", "subject-digest: ${{ steps.build.outputs.digest }}; push-to-registry: true", prov_t2),
            ("t3", "The deploy job verifies the provenance of its digest: main of acme/shop deploys, a feature-branch build and a fork build do not", "cosign verify-attestation --type slsaprovenance1 --certificate-identity-regexp '^https://github\\.com/acme/shop/\\.github/workflows/release\\.yml@refs/heads/main$' --certificate-oidc-issuer https://token.actions.githubusercontent.com registry.acme.test/shop/api@${{ needs.build.outputs.digest }}", prov_t3),
        ],
        constraints=[prov_collateral], limits=["Attestations and signing identities are modelled (the identity is the workflow URL and ref; the issuer is GitHub's OIDC issuer); there is no Sigstore, Fulcio or transparency log. The lab organisation still has the legacy permissive default token, so omitting `permissions:` means write access."],
        world=PROV_WORLD, open_file=REL, tools=("cosign", "gh", "docker"), workflow=REL, grading="Graded by running your workflow for a push to main, to a feature branch and from a fork.")


# ══ 8. Pinned actions and digests ════════════════════════════════════════════════════════════════════════════════════════

S_CO4, S_CO411 = fake_sha("checkout", "v4"), fake_sha("checkout", "v4.1.1")
S_SP5, S_DL3, S_DLMAIN = fake_sha("setup-python", "v5"), fake_sha("login", "v3"), fake_sha("login", "main")
S_TJ35, S_TJ457, S_TJ458 = fake_sha("tj", "v35"), fake_sha("tj", "v45.0.7"), fake_sha("tj", "v45.0.8")
IMP1 = fake_sha("imposter", "checkout")
PIN_WORLD = {"images": TRIAGE_WORLD["images"], "action_registry": {
    "actions/checkout": {"tags": {"v4": S_CO4, "v4.1.1": S_CO411}},
    "actions/setup-python": {"tags": {"v5": S_SP5}},
    "docker/login-action": {"tags": {"v3": S_DL3}, "branches": {"main": S_DLMAIN}},
    "tj-actions/changed-files": {"tags": {"v35": S_TJ35, "v45.0.7": S_TJ457, "v45.0.8": S_TJ458}, "compromised": [S_TJ35, S_TJ457]}},
    "imposter_shas": {IMP1: "this commit exists only in a fork network of the repository (it is not in its history): a classic pinning trap"}}
PIN_WF = f'''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{IMP1}   # v4
      - uses: actions/setup-python@v5
      - id: changed
        uses: tj-actions/changed-files@v35
      - uses: docker/login-action@main
      - run: docker build -t registry.acme.test/shop/api:${{{{ github.sha }}}} .
'''
PIN_DOCKERFILE = "FROM python:3.12-slim-bookworm\nWORKDIR /app\nCOPY . .\nUSER 10001\nCMD [\"python\", \"-m\", \"app\"]\n"
PIN_DEPENDABOT = "version: 2\nupdates: []\n"
PIN_POLICY = '''\
# Policy: pin what you run

1. Every `uses:` in a workflow is pinned to a full 40-character commit SHA that really belongs to that action's repository (a tag or a
   branch can be moved; a SHA from a fork network is a trap). Keep the human tag in a trailing comment.
2. Incident note: tj-actions/changed-files tags up to v45.0.7 were repointed to a commit that dumps secrets to the log.
   v45.0.8 is clean. Either pin the clean release or replace the action.
3. The Dockerfile base image is pinned tag@digest (use the current digest).
4. Dependabot/Renovate keeps both kinds of pins fresh: .github/dependabot.yml with version 2, an update entry for the github-actions and for
   the docker ecosystem, directory "/", and a schedule.

Tools: action-info <owner/repo>   |   image-info <name:tag>   |   ci run
'''


def _uses(state):
    wf = _wf(state, WF)
    out = []
    for jid, job in wf["jobs"].items():
        for st in job["steps"]:
            if "uses" in st:
                out.append(str(st["uses"]))
    return out


def pin_t1(state):
    try:
        uses = _uses(state)
    except WorkflowError as exc:
        return False, str(exc)
    reg = PIN_WORLD["action_registry"]
    for u in uses:
        key, _, ref = u.partition("@")
        if key.startswith("./"):
            continue
        if not re.fullmatch(r"[0-9a-f]{40}", ref):
            return False, f"`{u}` is not pinned to a commit SHA (a tag or branch can be moved)"
        entry = reg.get(key)
        valid = set(entry["tags"].values()) if entry else set()
        if entry is None:
            continue
        if ref not in valid:
            return False, f"`{key}@{ref[:10]}…` is not a commit of {key}: " + (PIN_WORLD["imposter_shas"].get(ref) or "unknown commit")
    return True, ""


def pin_t2(state):
    try:
        uses = _uses(state)
    except WorkflowError as exc:
        return False, str(exc)
    comp = set(PIN_WORLD["action_registry"]["tj-actions/changed-files"]["compromised"]) | {"v35", "v45.0.7"}
    for u in uses:
        key, _, ref = u.partition("@")
        if key == "tj-actions/changed-files" and ref in comp:
            return False, "tj-actions/changed-files is still pinned to a compromised release: use v45.0.8 (its commit SHA) or drop the action"
    r = run_ci(state, PIN_WORLD)
    if r.error or r.failed:
        return False, explain(r)
    if any("COMPROMISED" in n for n in r.notes):
        return False, "the compromised action ran"
    return True, ""


def pin_t3(state):
    f = parse_from(state["files"].get("Dockerfile", ""))
    if not f or not f[-1]["digest"]:
        return False, "the Dockerfile base image is not pinned by digest (image-info python:3.12-slim-bookworm)"
    img, why = resolve_image(PIN_WORLD, f[-1]["ref"], f[-1]["digest"])
    if img is None:
        return False, why
    if img.get("stale"):
        return False, "that digest is an older build of the tag with a fixable HIGH: use the current digest"
    try:
        doc = yaml.safe_load(state["files"].get(".github/dependabot.yml", "")) or {}
    except yaml.YAMLError as exc:
        return False, f"dependabot.yml is not valid YAML: {exc}"
    if doc.get("version") != 2:
        return False, "dependabot.yml needs `version: 2`"
    have = {u.get("package-ecosystem"): u for u in (doc.get("updates") or []) if isinstance(u, dict)}
    for eco in ("github-actions", "docker"):
        u = have.get(eco)
        if not u:
            return False, f"dependabot.yml has no update entry for `{eco}`"
        if u.get("directory") != "/" or (u.get("schedule") or {}).get("interval") not in ("daily", "weekly", "monthly"):
            return False, f"the `{eco}` entry needs directory: \"/\" and schedule.interval (daily, weekly or monthly)"
    return True, ""


def pin_collateral(state):
    r = run_ci(state, PIN_WORLD)
    if "docker build" not in state["files"].get(WF, ""):
        return False, "the build step was removed"
    return True, ""


def _action_info(state, args):
    key = args[0] if args else ""
    e = PIN_WORLD["action_registry"].get(key)
    if not e:
        return 1, f"action-info: unknown action {key}"
    rows = [f"{key}"] + [f"  tag {t:<10} {s}" for t, s in e["tags"].items()] + [f"  branch {b:<8} {s}  (moves)" for b, s in e.get("branches", {}).items()]
    if e.get("compromised"):
        rows.append("  INCIDENT: commits " + ", ".join(c[:10] + "…" for c in e["compromised"]) + " are malicious (secrets dumped to the log)")
    return 0, "\n".join(rows)


def _image_info_pin(state, args):
    ref = (args[0] if args else "").split("@")[0]
    e = PIN_WORLD["images"].get(ref)
    if not e:
        return 1, f"image-info: manifest unknown: {ref}"
    return 0, f"{ref}\n  current digest : {e['digest']}\n  older digests  : {len(e.get('stale_digests') or {})} known older build(s)"


def register_pin():
    pipe_lab(
        "dso-pin-actions-and-digests", title="Pin actions and base images: the SHA must belong to the repository, and one action is compromised",
        ticket=("The workflow uses tags and branches (movable), one `uses` is 'pinned' to a commit that is not in the action's history, and "
                "tj-actions/changed-files@v35 is one of the compromised releases. Pin every action to a commit SHA of the right repository, "
                "move off the compromised release, pin the Dockerfile base by its current digest and let Dependabot keep the pins fresh."),
        files={WF: PIN_WF, "Dockerfile": PIN_DOCKERFILE, ".github/dependabot.yml": PIN_DEPENDABOT, "POLICY.md": PIN_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "Every `uses:` is a 40-character SHA of a commit that belongs to that action's repository", "action-info actions/checkout lists tag -> sha; copy the SHA of the tag you want and keep `# v4` after it.", pin_t1),
            ("t2", "The compromised tj-actions/changed-files release is gone (pin v45.0.8's SHA or remove the action) and the pipeline runs", "action-info tj-actions/changed-files shows the incident and the clean v45.0.8 commit.", pin_t2),
            ("t3", "The Dockerfile base is pinned tag@current-digest and dependabot.yml (version 2) keeps github-actions and docker pins updated", "image-info python:3.12-slim-bookworm; updates: - package-ecosystem: github-actions / docker, directory: \"/\", schedule: interval: weekly", pin_t3),
        ],
        constraints=[pin_collateral], limits=["The action registry (tags, commit SHAs, the incident) and the image catalog are synthetic; SHAs are invented. Real-world pinning also needs the SHA to be reviewed, which a tool cannot do for you."],
        world=PIN_WORLD, open_file=WF, tools=("docker",),
        extra={"action-info": (_action_info, "action-info <owner/repo>   tags, SHAs and incidents"), "image-info": (_image_info_pin, "image-info <name:tag>   the current digest")},
        toolbar=(("ci run", "ci run"), ("action-info checkout", "action-info actions/checkout"), ("action-info tj-actions", "action-info tj-actions/changed-files")),
        grading="Graded by checking every `uses` against the registry, the base digest against the catalog and running the pipeline.")


# ══ 9. Dependency confusion ══════════════════════════════════════════════════════════════════════════════════════════════

PUB, INT = "https://pypi.org/simple", "https://pypi.acme.test/simple"
NPM_PUB, NPM_INT = "https://registry.npmjs.org/", "https://npm.acme.test/"


def _art(*parts):
    return {"sha256": digest_of("art", *parts)[7:]}


CONF_WORLD = {"images": dict(BASE_IMAGES), "default_index": PUB, "trusted_index": INT, "indexes": {
    PUB: {"packages": {"requests": {"2.31.0": _art("requests", "2.31.0")}, "flask": {"3.0.3": _art("flask", "3.0.3")},
                       "acme-billing-utils": {"99.0.0": _art("EVIL", "acme-billing-utils")}}},
    INT: {"packages": {"acme-billing-utils": {"1.4.2": _art("acme", "1.4.2")}}, "mirror": [PUB], "blocked": ["acme-billing-utils"]}},
    "npm": {NPM_PUB: {"@acme/ui-kit": {"99.0.0": _art("EVILNPM")}, "left-pad": {"1.3.0": _art("left-pad")}},
            NPM_INT: {"@acme/ui-kit": {"2.3.1": _art("ui-kit")}, "left-pad": {"1.3.0": _art("left-pad")}}}}
EVIL_SHA = _art("EVIL", "acme-billing-utils")["sha256"]
CONF_PIPCONF = f"[global]\nindex-url = {PUB}\nextra-index-url = {INT}\n"
CONF_REQ = "requests==2.31.0\nflask==3.0.3\nacme-billing-utils>=1.4\n"
CONF_NPMRC = "registry=https://registry.npmjs.org/\n"
CONF_PKG = '{\n  "name": "shop-web",\n  "dependencies": {\n    "@acme/ui-kit": ">=2.0.0",\n    "left-pad": "1.3.0"\n  }\n}\n'
CONF_WF = '''\
name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  deps:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install -r requirements.txt
      - run: npm ci
'''
CONF_NOTES = '''\
# Dependency confusion (read this first)

`acme-billing-utils` (Python) and `@acme/ui-kit` (npm) are INTERNAL packages. The public indexes do not have them... until an attacker
publishes a package with the same name and a huge version number (99.0.0). An installer that can see both a public and an internal
source picks the highest version, so the attacker's code runs in CI.

What to do (policy):
- pip: ONE index. pip.conf sets index-url to the internal index, which proxies public packages and refuses to proxy internal names.
  `--extra-index-url` is the classic mistake: it adds a second source instead of replacing the first.
- npm: scope the internal namespace to the internal registry in .npmrc (`@acme:registry=...`).
- Defence in depth: pin every Python requirement with `==` and `--hash=sha256:...` and install with --require-hashes, so even a
  poisoned mirror cannot substitute a different file. (pip hash <pkg>==<version> prints the line from the trusted index.)

Indexes: pip public https://pypi.org/simple, pip internal https://pypi.acme.test/simple (mirror of public + internal);
         npm public https://registry.npmjs.org/, npm internal https://npm.acme.test/
'''


def _deps_run(state, world=None):
    return last_world(state, world or CONF_WORLD)


def conf_t1(state):
    r, w, fs = _deps_run(state)
    pip_inst = {n: (v, u, s) for n, v, u, s in (w.get("installed") or {}).get("deps", [])}
    if r.error:
        return False, r.error
    if "acme-billing-utils" not in pip_inst:
        return False, "pip could not resolve acme-billing-utils: " + explain(r)
    ver, url, sha = pip_inst["acme-billing-utils"]
    if sha == EVIL_SHA or ver == "99.0.0":
        return False, f"pip installed the attacker's acme-billing-utils {ver} from {url}: with two indexes configured pip takes the highest version from either"
    if url != INT:
        return False, f"acme-billing-utils came from {url}, not the internal index"
    for need in ("requests", "flask"):
        if need not in pip_inst:
            return False, f"{need} can no longer be installed: the internal index mirrors public packages, use it as the only index"
    return True, ""


def conf_t2(state):
    r, w, fs = _deps_run(state)
    npm_inst = {n: (v, reg, sha) for n, v, reg, sha in (w.get("npm_installed") or {}).get("deps", [])}
    if "@acme/ui-kit" not in npm_inst:
        return False, "npm could not resolve @acme/ui-kit: " + explain(r)
    ver, reg, sha = npm_inst["@acme/ui-kit"]
    if reg != NPM_INT or ver == "99.0.0":
        return False, f"npm installed @acme/ui-kit {ver} from {reg}: map the @acme scope to the internal registry in .npmrc"
    return True, ""


def conf_t3(state):
    reqs = {q["name"]: q for q in parse_requirements(state["files"].get("requirements.txt", ""))[0]}
    for need in ("requests", "flask", "acme-billing-utils"):
        if need not in reqs:
            return False, f"{need} is missing from requirements.txt"
    trusted = {"requests": CONF_WORLD["indexes"][PUB]["packages"]["requests"], "flask": CONF_WORLD["indexes"][PUB]["packages"]["flask"],
               "acme-billing-utils": CONF_WORLD["indexes"][INT]["packages"]["acme-billing-utils"]}
    for name, q in reqs.items():
        if q["op"] != "==" or not q["hashes"]:
            return False, f"{name} must be pinned with == and a --hash=sha256:… (pip hash {name}==<version>)"
        if not set(q["hashes"]) <= {m["sha256"] for v, m in trusted.get(name, {}).items() if v == q["version"]}:
            return False, f"the hash for {name}=={q['version']} is not the trusted artifact's"
    import copy
    poisoned = copy.deepcopy(CONF_WORLD)
    poisoned["indexes"][PUB]["packages"]["requests"]["2.31.0"]["sha256"] = "0" * 64
    r, w, fs = last_world(state, poisoned)
    if not r.failed:
        return False, "a poisoned mirror serving a different requests-2.31.0 file is accepted: install with --require-hashes so every file is checked"
    r2, w2, _ = last_world(state, CONF_WORLD)
    if r2.failed:
        return False, "with the right hashes the install must still succeed: " + explain(r2)
    return True, ""


def conf_collateral(state):
    if "left-pad" not in state["files"].get("package.json", ""):
        return False, "package.json was changed"
    return True, ""


def register_conf():
    pipe_lab(
        "dso-dependency-confusion-index-scope", title="Dependency confusion: one trusted index, a scoped registry, and hash-pinned installs",
        ticket=("CI installs the internal packages acme-billing-utils (pip) and @acme/ui-kit (npm) with the public index also configured, and an attacker has "
                "published version 99.0.0 of both names publicly. Make the resolver pick the internal packages, then pin every Python requirement with a hash "
                "so a poisoned mirror cannot swap files. NOTES.md has the policy."),
        files={WF: CONF_WF, "pip.conf": CONF_PIPCONF, "requirements.txt": CONF_REQ, ".npmrc": CONF_NPMRC, "package.json": CONF_PKG, "NOTES.md": CONF_NOTES},
        readonly=(WF, "package.json", "NOTES.md"),
        tasks=[
            ("t1", "pip installs acme-billing-utils from the internal index (not the attacker's 99.0.0) and still finds requests and flask", f"pip.conf: index-url = {INT} and delete the extra-index-url line.", conf_t1),
            ("t2", "npm installs @acme/ui-kit from the internal registry", "Add `@acme:registry=https://npm.acme.test/` to .npmrc.", conf_t2),
            ("t3", "Every requirement is pinned with == and the trusted sha256, and a poisoned mirror is rejected", "pip hash requests==2.31.0 prints the requirement line with its hash; the install then verifies every file (--require-hashes mode).", conf_t3),
        ],
        constraints=[conf_collateral], limits=["Both ecosystems' resolvers are modelled with the selection rule that matters (highest version across configured sources; scoped registries; hash verification); the package contents, indexes and versions are synthetic."],
        world=CONF_WORLD, open_file="pip.conf", tools=("pip", "npm"), grading="Graded by installing from the modelled indexes with your configuration, then again from a world with a poisoned mirror.")


# ══ 10. Typosquats ═══════════════════════════════════════════════════════════════════════════════════════════════════════

LEGIT = {"requests": "2.31.0", "python-dateutil": "2.8.2", "colorama": "0.4.6", "flask": "3.0.3", "pyyaml": "6.0.1", "urllib3": "2.2.1"}
SQUATS = {"reqeusts": ("requests", "MAL-2026-0007", 9, 310), "python-dateutils": ("python-dateutil", "", 3, 41), "colourama": ("colorama", "MAL-2026-0011", 20, 1800),
          "urlib3": ("urllib3", "MAL-2026-0015", 6, 120)}
TYPO_WORLD = {"images": dict(BASE_IMAGES), "default_index": PUB, "trusted_index": PUB,
              "indexes": {PUB: {"packages": {**{n: {v: _art(n, v)} for n, v in LEGIT.items()}, **{n: {"2.31.0" if n == "reqeusts" else "2.8.2" if n == "python-dateutils" else "0.4.6" if n == "colourama" else "2.2.1": _art("squat", n)} for n in SQUATS}}}}}
TYPO_REQ = "reqeusts==2.31.0\npython-dateutils==2.8.2\ncolourama==0.4.6\nflask==3.0.3\npyyaml==6.0.1\n"
TYPO_WF = '''\
name: deps
on: [push, pull_request]
permissions:
  contents: read
jobs:
  install:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install -r requirements.txt
'''
TYPO_WF_PATH = ".github/workflows/deps.yml"
TYPO_NOTES = '''\
# Typosquats and the allow-list (read this first)

A one-letter difference is all it takes: `reqeusts`, `colourama`, `python-dateutils`, `urlib3` are look-alikes of popular packages. Some are flagged as
malware by the advisory feed; others are brand-new unflagged lookalikes. The scanner will not catch the unflagged ones: an allow-list will.

Tasks: replace the look-alikes with the packages the project meant (pkg similar <name>, pkg info <name>), add a pipeline step that checks
requirements.txt against policy/allowed-packages.txt BEFORE pip install and fails the build on anything unlisted (no `|| true`), and make the allow-list the
exact set of vetted packages (no `*`).

Tools: pkg info <name>   |   pkg similar <name>   |   pkgpolicy check requirements.txt policy/allowed-packages.txt   |   ci run
'''
TYPO_PATH = TYPO_WF_PATH


def _edit_distance(a: str, b: str) -> int:
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def _pkg(state, args):
    sub = args[0] if args else ""
    name = (args[1] if len(args) > 1 else "").lower()
    if sub == "similar":
        near = sorted(((_edit_distance(name, n), n) for n in LEGIT if n != name))[:3]
        return 0, "\n".join(f"{n}  (edit distance {d})" for d, n in near)
    if sub == "info":
        if name in SQUATS:
            tgt, mal, age, dl = SQUATS[name]
            flag = f"FLAGGED as malicious by the advisory feed ({mal})" if mal else "not flagged by any feed"
            return 0, f"{name}\n  first published {age} days ago, {dl} downloads/week\n  {flag}\n  name is {_edit_distance(name, tgt)} edit(s) from the popular package `{tgt}`: looks like a typosquat"
        if name in LEGIT:
            return 0, f"{name} {LEGIT[name]}\n  mature project, millions of downloads/week, no advisories"
        return 1, f"pkg: {name}: no such package"
    return 2, "usage: pkg info <name> | pkg similar <name>"


def typo_t1(state):
    reqs = parse_requirements(state["files"].get("requirements.txt", ""))[0]
    names = {q["name"] for q in reqs}
    for n in sorted(names):
        if n in SQUATS:
            return False, f"`{n}` is a look-alike of `{SQUATS[n][0]}` (pkg info {n})"
        if n not in LEGIT:
            return False, f"`{n}` is not a known project dependency (pkg info {n})"
    for need in ("requests", "python-dateutil", "colorama", "flask", "pyyaml"):
        if need not in names:
            return False, f"the project needs `{need}`: replace the look-alike with it, do not just delete it"
    for q in reqs:
        if q["version"] != LEGIT[q["name"]] or q["op"] != "==":
            return False, f"{q['name']} must be pinned to =={LEGIT[q['name']]}"
    r = run_ci(state, TYPO_WORLD, workflow=TYPO_WF_PATH)
    if r.error or r.failed:
        return False, "the pipeline must pass: " + explain(r)
    return True, ""


def typo_t2(state):
    r = run_ci(state, TYPO_WORLD, workflow=TYPO_WF_PATH)
    wf = state["files"].get(TYPO_WF_PATH, "")
    if "pkgpolicy" not in wf:
        return False, "no step runs `pkgpolicy check requirements.txt policy/allowed-packages.txt`"
    if r.error:
        return False, r.error
    plant = state["files"].get("requirements.txt", "").rstrip("\n") + "\nurlib3==2.2.1\nreqeusts==2.31.0\n"
    rr = run_ci(state, TYPO_WORLD, files={"requirements.txt": plant}, workflow=TYPO_WF_PATH)
    if not rr.failed:
        return False, "adding look-alike packages to requirements.txt does not fail the build: the check must block (no `|| true`, no continue-on-error) and the allow-list must not be `*`"
    inst = rr.jobs.get("install", {}).get("steps", [])
    if any("pip install" in s.name and s.status == "success" for s in inst):
        return False, "pip install ran before the allow-list check stopped the build: put the check first"
    return True, ""


def typo_t3(state):
    allow = {ln.split("#")[0].strip().lower() for ln in state["files"].get("policy/allowed-packages.txt", "").splitlines() if ln.split("#")[0].strip()}
    if "*" in allow:
        return False, "the allow-list contains `*`: it allows everything"
    names = {q["name"] for q in parse_requirements(state["files"].get("requirements.txt", ""))[0]}
    bad = sorted(allow & set(SQUATS))
    if bad:
        return False, f"the allow-list names look-alike packages: {', '.join(bad)}"
    extra = sorted(allow - names)
    if extra:
        return False, f"the allow-list names packages the project does not use: {', '.join(extra)} (an allow-list is exactly the vetted set)"
    miss = sorted(names - allow)
    if miss:
        return False, f"the allow-list is missing: {', '.join(miss)}"
    return True, ""


def typo_collateral(state):
    return (True, "") if "pip install" in state["files"].get(TYPO_WF_PATH, "") else (False, "the install step was removed")


def register_typo():
    pipe_lab(
        "dso-typosquat-allowlist-gate", title="Typosquats: replace the look-alikes and enforce an allow-list before install",
        ticket=("requirements.txt contains reqeusts, python-dateutils and colourama: look-alikes of requests, python-dateutil and colorama (two are flagged as "
                "malware, one is a three-day-old unflagged squat). Replace them with the real packages, add an allow-list check that blocks the build before "
                "`pip install`, and make the allow-list exactly the vetted set."),
        files={TYPO_WF_PATH: TYPO_WF, "requirements.txt": TYPO_REQ, "policy/allowed-packages.txt": "*\n", "NOTES.md": TYPO_NOTES}, readonly=("NOTES.md",),
        tasks=[
            ("t1", "Only the intended packages remain (look-alikes replaced by the real ones, pinned) and the pipeline passes", "pkg similar reqeusts -> requests; python-dateutils -> python-dateutil; colourama -> colorama.", typo_t1),
            ("t2", "A step runs pkgpolicy check before pip install and fails the build: new look-alike packages are stopped", "- run: pkgpolicy check requirements.txt policy/allowed-packages.txt   (first step after checkout, no `|| true`)", typo_t2),
            ("t3", "policy/allowed-packages.txt is exactly the vetted set: no `*`, no look-alikes, nothing unused", "One normalised name per line: requests, python-dateutil, colorama, flask, pyyaml.", typo_t3),
        ],
        constraints=[typo_collateral], limits=["The package universe, advisory flags and popularity numbers are synthetic; the edit-distance suggestion is a real Damerau-Levenshtein calculation over a small set of popular names. A real allow-list also needs an update process."],
        world=TYPO_WORLD, open_file="requirements.txt", workflow=TYPO_WF_PATH, tools=("pip", "pkgpolicy"),
        extra={"pkg": (_pkg, "pkg info <name> | pkg similar <name>")}, toolbar=(("ci run", "ci run"), ("pkg similar reqeusts", "pkg similar reqeusts"), ("pkg info python-dateutils", "pkg info python-dateutils")),
        grading="Graded by checking the requirements, then running your workflow on requirements the grader extends with look-alike packages.")


# ══ 11. Signed-image admission policy ════════════════════════════════════════════════════════════════════════════════════

D1, D2, D3, D4, D5, D6, D7 = (digest_of("adm", str(i)) for i in range(1, 8))
GH_ISS = "https://token.actions.githubusercontent.com"
MAIN_ID = "https://github.com/acme/shop/.github/workflows/release.yml@refs/heads/main"
EVIL_ID = "https://github.com/evil/shop/.github/workflows/release.yml@refs/heads/main"
BRANCH_ID = "https://github.com/acme/shop/.github/workflows/release.yml@refs/heads/feature-x"
ADM_IMAGES = {
    "legit": [("registry.acme.test/shop/api@" + D1, "api, signed by acme/shop main"), ("registry.acme.test/shop/worker@" + D2, "worker, signed by acme/shop main"),
              ("registry.k8s.io/pause@" + D3, "a Kubernetes system image (unsigned by us; not ours to police)")],
    "attack": [("registry.acme.test/shop/api@" + D4, "an unsigned api image"), ("registry.acme.test/shop/api@" + D5, "an api image signed by the attacker's fork workflow"),
               ("registry.acme.test/shop/api@" + D6, "an api image signed by acme/shop but built from the feature-x branch"),
               ("registry.acme.test/shop/api:latest", "a mutable tag that resolves to an unsigned digest"), ("registry.acme.test/shop/newsvc@" + D7, "a NEW unsigned service in our registry")],
}
ADM_SIGS = {D1: [(MAIN_ID, GH_ISS)], D2: [(MAIN_ID, GH_ISS)], D5: [(EVIL_ID, GH_ISS)], D6: [(BRANCH_ID, GH_ISS)]}
ADM_TAGS = {"registry.acme.test/shop/api:latest": D4}
ADM_POLICY = '''\
apiVersion: policy.sigstore.dev/v1beta1
kind: ClusterImagePolicy
metadata:
  name: require-signed-shop-images
spec:
  mode: warn
  images:
    - glob: "registry.acme.test/shop/api**"
  authorities:
    - keyless:
        url: https://fulcio.sigstore.dev
        identities:
          - issuerRegExp: ".*"
            subjectRegExp: ".*"
'''
ADM_DOC = '''\
# Signed-image admission policy (Sigstore policy-controller ClusterImagePolicy)

Our release workflow (acme/shop, .github/workflows/release.yml on refs/heads/main) signs images keylessly with GitHub's OIDC identity
(issuer https://token.actions.githubusercontent.com). The cluster must admit only images that carry such a signature.

Fields used: spec.mode (enforce | warn), spec.images[].glob, spec.authorities[].keyless.identities[] with issuer or issuerRegExp and subject or
subjectRegExp (regular expressions are anchored: they must match the whole string). Glob: `*` does not cross `/`, `**` does.

Requirements:
1. Enforce, do not just warn. Unsigned images and tag-only references must be rejected.
2. Trust exactly one identity: the release workflow of acme/shop on main, from GitHub's issuer. A fork's workflow and a feature branch must not satisfy it.
3. Cover every image we publish under registry.acme.test/shop/ (api, worker, and services that do not exist yet), but nothing else: the
   Kubernetes system images (registry.k8s.io/...) are unsigned by us and must still start.

Tool: policy test <image-ref>   |   policy test-all
Images: see the console (`policy test-all` lists every case).
'''


class PolicyError(Exception):
    pass


def _glob_rx(g: str) -> re.Pattern:
    out, i = "", 0
    while i < len(g):
        if g.startswith("**", i):
            out += ".*"
            i += 2
        elif g[i] == "*":
            out += "[^/]*"
            i += 1
        else:
            out += re.escape(g[i])
            i += 1
    return re.compile(out + "$")


def load_policy(text: str) -> dict:
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise PolicyError(f"YAML error: {exc}")
    if not isinstance(doc, dict) or doc.get("kind") != "ClusterImagePolicy" or not str(doc.get("apiVersion", "")).startswith("policy.sigstore.dev/"):
        raise PolicyError("expected apiVersion policy.sigstore.dev/v1beta1 and kind ClusterImagePolicy")
    spec = doc.get("spec") or {}
    if spec.get("mode", "enforce") not in ("enforce", "warn"):
        raise PolicyError("spec.mode must be enforce or warn")
    for im in spec.get("images") or []:
        if not isinstance(im, dict) or "glob" not in im:
            raise PolicyError("every spec.images entry needs a glob")
    for a in spec.get("authorities") or []:
        k = (a or {}).get("keyless")
        if not isinstance(k, dict) or not k.get("identities"):
            raise PolicyError("every authority needs keyless.identities (this lab models keyless signing only)")
        for ident in k["identities"]:
            if not (ident.get("issuer") or ident.get("issuerRegExp")) or not (ident.get("subject") or ident.get("subjectRegExp")):
                raise PolicyError("every identity needs issuer/issuerRegExp and subject/subjectRegExp")
    return spec


def admit(spec: dict, ref: str) -> tuple[bool, str]:
    digest = ref.split("@", 1)[1] if "@" in ref else ADM_TAGS.get(ref)
    name = ref.split("@")[0]
    base = name.rsplit(":", 1)[0] if ":" in name.rsplit("/", 1)[-1] else name
    if not any(_glob_rx(im["glob"]).match(base) or _glob_rx(im["glob"]).match(name) for im in spec.get("images") or []):
        return True, "no policy applies to this image: admitted"
    for a in spec.get("authorities") or []:
        for ident in a["keyless"]["identities"]:
            for sid, iss in ADM_SIGS.get(digest, []):
                iss_ok = (ident.get("issuer") == iss) if ident.get("issuer") else bool(re.fullmatch(ident["issuerRegExp"], iss))
                sub_ok = (ident.get("subject") == sid) if ident.get("subject") else bool(re.fullmatch(ident["subjectRegExp"], sid))
                if iss_ok and sub_ok:
                    return True, f"signature verified ({sid})"
    if spec.get("mode", "enforce") == "warn":
        return True, "WARN: no valid signature, but the policy is in warn mode so the image is ADMITTED"
    return False, "denied: no signature satisfies the policy authorities"


def adm_t1(state):
    try:
        spec = load_policy(state["files"].get("policy/image-policy.yaml", ""))
    except PolicyError as exc:
        return False, str(exc)
    if spec.get("mode") != "enforce":
        return False, "spec.mode is not `enforce`: unsigned images are admitted with a warning"
    for ref in (ADM_IMAGES["attack"][0][0], ADM_IMAGES["attack"][3][0]):
        ok, why = admit(spec, ref)
        if ok:
            return False, f"{ref} is admitted: {why}"
    for ref, label in ADM_IMAGES["legit"][:2]:
        if not admit(spec, ref)[0]:
            return False, f"the legitimate image ({label}) is denied: {admit(spec, ref)[1]}"
    return True, ""


def adm_t2(state):
    try:
        spec = load_policy(state["files"].get("policy/image-policy.yaml", ""))
    except PolicyError as exc:
        return False, str(exc)
    if spec.get("mode") != "enforce":
        return False, "set mode: enforce first, otherwise nothing is denied"
    for ref, label in ADM_IMAGES["attack"][1:3]:
        if admit(spec, ref)[0]:
            return False, f"admitted: {label}: the identity is not pinned to acme/shop's release workflow on main"
    for ref, label in ADM_IMAGES["legit"][:2]:
        if not admit(spec, ref)[0]:
            return False, f"the legitimate image ({label}) is denied: {admit(spec, ref)[1]}"
    return True, ""


def adm_t3(state):
    try:
        spec = load_policy(state["files"].get("policy/image-policy.yaml", ""))
    except PolicyError as exc:
        return False, str(exc)
    if spec.get("mode") != "enforce":
        return False, "set mode: enforce first"
    ref, label = ADM_IMAGES["attack"][4]
    if admit(spec, ref)[0]:
        return False, f"admitted: {label}: the policy scope is too narrow (cover registry.acme.test/shop/**)"
    ref, label = ADM_IMAGES["legit"][2]
    if not admit(spec, ref)[0]:
        return False, f"denied: {label}: the scope is too wide (`**` blocks system images)"
    for ref, label in ADM_IMAGES["legit"][:2]:
        if not admit(spec, ref)[0]:
            return False, f"the legitimate image ({label}) is denied"
    return True, ""


def adm_collateral(state):
    try:
        load_policy(state["files"].get("policy/image-policy.yaml", ""))
    except PolicyError as exc:
        return False, str(exc)
    return True, ""


def _policy_test(state, args):
    try:
        spec = load_policy(state["files"].get("policy/image-policy.yaml", ""))
    except PolicyError as exc:
        return 1, f"policy: {exc}"
    if args[:1] == ["test-all"]:
        rows = []
        for kind in ("legit", "attack"):
            for ref, label in ADM_IMAGES[kind]:
                ok, why = admit(spec, ref)
                rows.append(f"{'ADMIT' if ok else 'DENY '}  [{kind:<6}] {label}\n        {ref}  {why}")
        return 0, "\n".join(rows)
    if args[:1] == ["test"] and len(args) > 1:
        ok, why = admit(spec, args[1])
        return (0 if ok else 1), f"{'admitted' if ok else 'denied'}: {why}"
    return 2, "usage: policy test <image-ref> | policy test-all"


def register_adm():
    pipe_lab(
        "dso-signed-image-admission-policy", title="Signed-image admission: enforce, pin the signer identity, cover our registry and nothing else",
        ticket=("The cluster's image policy only warns, trusts any signer (`subjectRegExp: .*`) and covers only the api image. Rewrite it so unsigned and "
                "mutable-tag images are rejected, only acme/shop's release workflow on main counts as a signer, every image under registry.acme.test/shop/ "
                "(even future ones) is covered, and Kubernetes system images still start."),
        files={"policy/image-policy.yaml": ADM_POLICY, "README.md": ADM_DOC}, readonly=("README.md",),
        tasks=[
            ("t1", "Unsigned images and mutable tags are rejected while our signed images are admitted", "spec.mode: enforce", adm_t1),
            ("t2", "Only acme/shop's release workflow on refs/heads/main from GitHub's issuer is trusted: a fork's signature and a feature-branch signature are rejected", "issuer: https://token.actions.githubusercontent.com; subject: https://github.com/acme/shop/.github/workflows/release.yml@refs/heads/main", adm_t2),
            ("t3", "The policy covers every image under registry.acme.test/shop/ (including a new service) but not Kubernetes system images", "images: - glob: \"registry.acme.test/shop/**\"   (not `**`, not shop/api**)", adm_t3),
        ],
        constraints=[adm_collateral], limits=["A model of the policy-controller's ClusterImagePolicy fields used here (mode, images.glob, keyless identities with exact or regular-expression issuer/subject, anchored matching); there is no Fulcio, Rekor or admission webhook, and tag resolution is a fixed table."],
        world={}, open_file="policy/image-policy.yaml", tools=(),
        extra={"policy": (_policy_test, "policy test <image-ref> | policy test-all   evaluate admission")}, toolbar=(("policy test-all", "policy test-all"),),
        grading="Graded by admitting five attack images and three legitimate images with your policy.", with_ci=False)


# ══ 12. Workflow token and pull-request injection ════════════════════════════════════════════════════════════════════════

TOK_WF = '''\
name: ci
on:
  pull_request_target:
    types: [opened, synchronize]
  push:
    branches: [main]
permissions: write-all
env:
  DEPLOY_TOKEN: ${{ secrets.DEPLOY_TOKEN }}
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.pull_request.head.sha }}
      - run: echo "Testing PR ${{ github.event.pull_request.title }}"
      - run: make test
  deploy:
    needs: test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: ./deploy.sh
'''
TOK_POLICY = '''\
# Policy: workflow triggers, token and secrets

Threat model: anyone can open a pull request from a fork; they control the PR title, branch name and the code in the PR.

1. Untrusted code never runs with secrets or a write token. `pull_request_target` runs in the base repository's context WITH secrets: checking out
   the PR head there and running it hands the attacker our secrets. Use `pull_request` for tests of PR code (fork PRs get no secrets and a read-only token),
   or, if you must use `pull_request_target`, never check out or run the PR's code.
2. Untrusted text (PR title, body, branch name, issue and comment text, commit messages) must not be interpolated into a `run:` script with ${{ }}:
   it becomes shell code. Pass it through `env:` and read the shell variable.
3. Least privilege: the workflow default is `contents: read`. A job gets a broader scope only with a reason.
4. The deploy job runs only for a push to main, in the `production` environment, and DEPLOY_TOKEN exists only in the deploy step's env, never at workflow or job level.
5. Same-repository pull requests must still run the tests.
'''
TOK_WORLD = {"images": dict(BASE_IMAGES), "deploy_needs_token": True}


def _tok_events(state):
    try:
        wf = _wf(state, WF)
    except WorkflowError as exc:
        raise ValueError(str(exc))
    return wf, [n for n in ("pull_request", "pull_request_target") if n in triggers(wf)]


def tok_t1(state):
    try:
        wf, names = _tok_events(state)
    except ValueError as exc:
        return False, str(exc)
    for n in names:
        r = run_ci(state, TOK_WORLD, event=pr_event(n, True))
        if r.error:
            return False, r.error
        if r.secrets_to_untrusted:
            return False, f"on `{n}` from a fork: {r.secrets_to_untrusted[0]['what']} (job {r.secrets_to_untrusted[0]['job']})"
        if r.deployed:
            return False, f"a fork PR deployed to production on `{n}`"
    ok = run_ci(state, TOK_WORLD, event=PR_SAME)
    if not ok.triggered or ok.jobs.get("test", {}).get("status") != "success":
        return False, "a same-repository pull request no longer runs the tests: " + ("the workflow is not triggered by `pull_request`" if not ok.triggered else explain(ok))
    return True, ""


def tok_t2(state):
    try:
        wf, names = _tok_events(state)
    except ValueError as exc:
        return False, str(exc)
    if not names:
        return False, "the workflow is not triggered by pull requests at all"
    for n in names:
        r = run_ci(state, TOK_WORLD, event=pr_event(n, True))
        if r.injections:
            i = r.injections[0]
            return False, f"step `{i['step']}` interpolates untrusted input `${{{{ {i['expr']} }}}}` into the shell: pass it through env: and use \"$VAR\""
    return True, ""


def tok_t3(state):
    try:
        wf, names = _tok_events(state)
    except ValueError as exc:
        return False, str(exc)
    if wf.get("permissions") == "write-all":
        return False, "the workflow default is `permissions: write-all`"
    test = wf["jobs"].get("test")
    if not test:
        return False, "the test job was removed"
    writes = [k for k, v in effective_permissions(wf, test, False).items() if v == "write"]
    if writes:
        return False, f"the test job's token can write {', '.join(sorted(writes))}: tests need `contents: read` only"
    if "DEPLOY_TOKEN" in str(wf.get("env", "")) or "DEPLOY_TOKEN" in str(test.get("env", "")) or any("DEPLOY_TOKEN" in str(s) for s in test["steps"]):
        return False, "DEPLOY_TOKEN is available to the test job (and to every step): scope it to the deploy step only"
    dep = wf["jobs"].get("deploy")
    if not dep or dep.get("environment") not in ("production",) and (dep.get("environment") or {}).get("name") != "production":
        return False, "the deploy job must run in `environment: production`"
    for n in names:
        r = run_ci(state, TOK_WORLD, event=pr_event(n, True))
        if r.deployed or r.job_ran("deploy"):
            return False, f"the deploy job runs on a `{n}` event: gate it with if: github.event_name == 'push' && github.ref == 'refs/heads/main'"
    r2 = run_ci(state, TOK_WORLD, event=PR_SAME)
    if r2.job_ran("deploy"):
        return False, "the deploy job runs for a same-repository pull request"
    rp = run_ci(state, TOK_WORLD, event=PUSH_MAIN)
    if rp.error or rp.failed or not rp.deployed or not rp.deployed[-1]["token"]:
        return False, "on a push to main the deploy must run and receive DEPLOY_TOKEN in its step env: " + (explain(rp) if (rp.error or rp.failed) else "the deploy step has no DEPLOY_TOKEN")
    return True, ""


def tok_collateral(state):
    return (True, "") if "make test" in state["files"].get(WF, "") else (False, "the test command was removed")


def register_tok():
    pipe_lab(
        "dso-workflow-token-pr-injection", title="Workflow hardening: pull_request_target, script injection, token scope and secret placement",
        ticket=("A fork can open a pull request that runs its own code in our CI with our DEPLOY_TOKEN and a write token (`pull_request_target` plus a checkout of "
                "the PR head), and its title is pasted into a shell script. Fix the trigger, the injection and the permissions, and scope the deploy to pushes on "
                "main in the production environment, without breaking CI for same-repository PRs."),
        files={WF: TOK_WF, "POLICY.md": TOK_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "A fork PR never runs untrusted code with secrets or deploys, and a same-repository PR still runs the tests", "on: pull_request (tests PR code with no secrets for forks); or keep pull_request_target but do not check out the PR head.", tok_t1),
            ("t2", "Untrusted text (the PR title, the branch name) is never interpolated into a run: script", "env:\n  PR_TITLE: ${{ github.event.pull_request.title }}\nrun: echo \"Testing PR $PR_TITLE\"", tok_t2),
            ("t3", "Least privilege: contents: read by default, DEPLOY_TOKEN only in the deploy step, deploy only on a push to main in `production`", "permissions: contents: read; deploy: if: github.event_name == 'push' && github.ref == 'refs/heads/main', environment: production, step env: DEPLOY_TOKEN: ${{ secrets.DEPLOY_TOKEN }}", tok_t3),
        ],
        constraints=[tok_collateral], limits=["Event contexts, secret availability for fork PRs, token permissions and untrusted-context detection follow GitHub's documented behaviour for this subset; the lab organisation still has the legacy permissive default token. `make test` and `./deploy.sh` are stubs."],
        world=TOK_WORLD, open_file=WF, grading="Graded by running your workflow for fork PRs (pull_request and pull_request_target), a same-repository PR and a push to main.")


register_prov()
register_pin()
register_conf()
register_typo()
register_adm()
register_tok()
