"""Tools for the DevSecOps labs, part 3: Kyverno policy evaluation with an admission simulator, pip-licenses, pre-commit,
GitHub OIDC trust evaluation, branch-protection application and a merge simulator, custom Semgrep rules, secrets in image layers
(docker history / trivy --scanners secret), Trivy exception files with expiry and ZAP baseline. Same contract as
`secops_scanners`: documented subsets of the real tools' flags and messages, facts only from the lab's files and world."""

from __future__ import annotations

import datetime
import fnmatch
import json
import re

import yaml

from . import secops_nginx as N
from . import secops_scanners as S
from .secops_git import scan_text
from .secops_pipeline import ACTIONS, TOOLS, Ctx, tool
from .secops_scanners2 import _opt, _opts_all, exists_in, k8s_docs, norm_path, pod_spec, positional, version_line

TODAY = datetime.date(2026, 10, 26)


# ══ Kyverno ══════════════════════════════════════════════════════════════════════════════════════════════════════════════

def _atom(pat: str, val: str) -> bool:
    pat = pat.strip()
    if pat.startswith("!"):
        return not fnmatch.fnmatchcase(val, pat[1:].strip())
    if pat == "?*":
        return val != ""
    return fnmatch.fnmatchcase(val, pat)


def str_match(pat: str, val: str) -> bool:
    """Kyverno-style string pattern: `|` is OR (lowest precedence), `&` is AND, `!x` negates, `*` and `?` are wildcards."""
    return any(all(_atom(a, val) for a in alt.split("&")) for alt in pat.split("|"))


def pat_match(pattern, value, path: str = "") -> tuple[bool, str]:
    if isinstance(pattern, dict):
        if not isinstance(value, dict):
            return False, path
        for k, pv in pattern.items():
            m = re.fullmatch(r"=\((.+)\)", str(k))
            if m:
                key = m.group(1)
                if key in value:
                    ok, where = pat_match(pv, value[key], f"{path}/{key}")
                    if not ok:
                        return False, where
                continue
            if k not in value:
                return False, f"{path}/{k}"
            ok, where = pat_match(pv, value[k], f"{path}/{k}")
            if not ok:
                return False, where
        return True, ""
    if isinstance(pattern, list):
        if not isinstance(value, list):
            return False, path
        for i, item in enumerate(value):
            ok, where = pat_match(pattern[0], item, f"{path}/{i}") if pattern else (True, "")
            if not ok:
                return False, where
        return True, ""
    if isinstance(pattern, bool) or isinstance(value, bool):
        return (pattern == value), path
    return (str_match(str(pattern), "" if value is None else str(value)), path)


CONTROLLERS = {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "CronJob"}


def kyverno_eval(policy_text: str, docs: list[dict]) -> tuple[list[dict], str]:
    try:
        pols = [d for d in yaml.safe_load_all(policy_text) if isinstance(d, dict)]
    except yaml.YAMLError as exc:
        return [], f"error: failed to parse the policy: {str(exc).splitlines()[0]}"
    out = []
    for pol in pols:
        if pol.get("kind") not in ("ClusterPolicy", "Policy"):
            return [], f"error: {pol.get('kind')} is not a Kyverno policy"
        spec = pol.get("spec") or {}
        action = str(spec.get("validationFailureAction", "Audit")).capitalize()
        for rule in spec.get("rules") or []:
            val = rule.get("validate")
            if not val:
                continue
            match = rule.get("match") or {}
            groups = list(match.get("any") or []) + list(match.get("all") or []) + ([{"resources": match["resources"]}] if match.get("resources") else [])
            kinds = {k for g in groups for k in ((g.get("resources") or {}).get("kinds") or [])}
            excl = rule.get("exclude") or {}
            egroups = list(excl.get("any") or []) + list(excl.get("all") or []) + ([{"resources": excl["resources"]}] if excl.get("resources") else [])
            ex_ns = [n for g in egroups for n in ((g.get("resources") or {}).get("namespaces") or [])]
            for d in docs:
                obj = d.get("obj")
                if not obj:
                    continue
                kind = obj["kind"]
                ns = (obj.get("metadata") or {}).get("namespace", "default")
                name = (obj.get("metadata") or {}).get("name", "?")
                target = None
                if kind in kinds:
                    target = obj
                elif "Pod" in kinds and kind in CONTROLLERS:
                    ps = pod_spec(obj)
                    target = {"kind": "Pod", "metadata": obj.get("metadata"), "spec": ps} if ps is not None else None
                if target is None:
                    continue
                row = {"policy": pol["metadata"]["name"], "rule": rule.get("name", "?"), "resource": f"{ns}/{kind}/{name}", "action": action,
                       "message": val.get("message", f"validation error: rule {rule.get('name')} failed")}
                if any(fnmatch.fnmatchcase(ns, p) for p in ex_ns):
                    out.append({**row, "status": "skip"})
                    continue
                pats = [val["pattern"]] if "pattern" in val else list(val.get("anyPattern") or [])
                results = [pat_match(p, target) for p in pats]
                ok = any(r[0] for r in results) if "anyPattern" in val else all(r[0] for r in results)
                out.append({**row, "status": "pass" if ok else "fail", "path": next((r[1] for r in results if not r[0]), "")})
    return out, ""


def _policy_texts(fs: dict, path: str) -> list[tuple[str, str]]:
    path = norm_path(path)
    if path in fs:
        return [(path, fs[path])]
    prefix = path + "/"
    return [(p, fs[p]) for p in sorted(fs) if p.startswith(prefix) and p.endswith((".yaml", ".yml"))]


@tool("kyverno")
def kyverno(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:1] in (["version"], ["--version"]):
        return 0, version_line("kyverno", "1.12.5")
    if args[:1] != ["apply"] or len(args) < 2:
        return 2, "usage: kyverno apply <policy.yaml|dir> --resource <file|dir> [--audit-warn]"
    flags = ("--resource", "-r", "--set", "-s", "--values-file", "-f", "--namespace", "-n")
    pos = positional(args[1:], flags)
    res = _opt(args, ("--resource", "-r"), None) or "."
    if not pos:
        return 2, "usage: kyverno apply <policy.yaml|dir> --resource <file|dir> [--audit-warn]"
    texts = _policy_texts(ctx.fs, pos[0])
    if not texts:
        return 1, f"Error: failed to load policies: {pos[0]}: no such file or directory"
    if not exists_in(ctx.fs, res):
        return 1, f"Error: failed to load resources: {res}: no such file or directory"
    docs = k8s_docs(ctx.fs, res)
    rows = []
    for _p, text in texts:
        r, err = kyverno_eval(text, docs)
        if err:
            return 1, err
        rows += r
    n_res = len({r["resource"] for r in rows})
    out = [f"Applying {len({(r['policy'], r['rule']) for r in rows})} policy rule(s) to {n_res} resource(s)..."]
    counts = {"pass": 0, "fail": 0, "warn": 0, "skip": 0}
    for r in rows:
        st = r["status"]
        if st == "fail" and r["action"] == "Audit" and "--audit-warn" in args:
            st = "warn"
        counts[st] += 1
        if st in ("fail", "warn"):
            out.append(f"policy {r['policy']} -> resource {r['resource']} {'failed' if st == 'fail' else 'warned'}:\n1. {r['rule']}: {r['message']} (failed at path {r['path']}/)")
    out.append(f"pass: {counts['pass']}, fail: {counts['fail']}, warn: {counts['warn']}, error: 0, skip: {counts['skip']}")
    return (1 if counts["fail"] else 0), "\n".join(out)


def admit_report(fs: dict, policy_paths: list[str], resources: str) -> dict:
    """What the admission webhook would do for each workload: {resource: {"denied": [...], "audit": [...]}}"""
    docs = k8s_docs(fs, resources)
    verdict: dict = {}
    for pp in policy_paths:
        rows, _err = kyverno_eval(fs.get(pp, ""), docs)
        for r in rows:
            v = verdict.setdefault(r["resource"], {"denied": [], "audit": []})
            if r["status"] == "fail":
                (v["denied"] if r["action"] == "Enforce" else v["audit"]).append(r)
    return verdict


@tool("admit")
def admit(ctx: Ctx, argv: list[str], env: dict):
    """Lab-only: `admit <file|dir>` simulates the Kyverno admission webhook for the policies in the project (policy/*.yaml)."""
    target = norm_path(argv[1]) if len(argv) > 1 else "."
    pols = sorted(p for p in ctx.fs if p.startswith("policy/") and p.endswith((".yaml", ".yml")))
    if not pols:
        return 1, "admit: no policy/*.yaml in the project"
    if not exists_in(ctx.fs, target):
        return 1, f"admit: {target}: no such file or directory"
    rep = admit_report(ctx.fs, pols, target)
    docs = [d for d in k8s_docs(ctx.fs, target) if d.get("obj") and pod_spec(d["obj"]) is not None]
    out, rc = [], 0
    for d in docs:
        o = d["obj"]
        key = f"{(o.get('metadata') or {}).get('namespace', 'default')}/{o['kind']}/{(o.get('metadata') or {}).get('name', '?')}"
        v = rep.get(key, {"denied": [], "audit": []})
        if v["denied"]:
            rc = 1
            out.append(f"Error from server: admission webhook \"validate.kyverno.svc-fail\" denied the request: resource {key} was blocked due to the following policies\n"
                       + "\n".join(f"{r['policy']}:\n  {r['rule']}: {r['message']}" for r in v["denied"]))
        else:
            out.append(f"{key}: admitted" + (f"  (policy report: {len(v['audit'])} Audit violation(s): " + ", ".join(r["policy"] + "/" + r["rule"] for r in v["audit"]) + ")" if v["audit"] else ""))
    return rc, "\n".join(out) or "no workloads found"


# ══ pip-licenses ═════════════════════════════════════════════════════════════════════════════════════════════════════════

@tool("pip-licenses")
def pip_licenses(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    reqs = S.parse_requirements(ctx.fs.get("requirements.txt", ""))[0]
    table = (ctx.world.get("licenses") or {})
    fail_on = [x.strip() for x in (_opt(args, ("--fail-on",), "") or "").split(";") if x.strip()]
    allow = [x.strip() for x in (_opt(args, ("--allow-only",), "") or "").split(";") if x.strip()]
    partial = "--partial-match" in args
    rows = [(r["name"], r["version"] or "?", table.get(r["name"], "UNKNOWN")) for r in reqs]
    lines = [f"{n:<16}{v:<10}{lic}" for n, v, lic in rows]

    def hit(lic: str, pattern: str) -> bool:
        return (pattern.lower() in lic.lower()) if partial else lic == pattern

    for n, v, lic in rows:
        if any(hit(lic, p) for p in fail_on):
            return 1, "\n".join(lines) + f"\nfail-on license {lic} was found for package {n}:{v}"
        if allow and not any(hit(lic, p) for p in allow):
            return 1, "\n".join(lines) + f"\nallow-only license {lic} not in the allowed list: package {n}:{v}"
    return 0, "\n".join(lines)


# ══ pre-commit ═══════════════════════════════════════════════════════════════════════════════════════════════════════════

MUTABLE_REVS = {"main", "master", "HEAD", "develop", "latest", "stable"}


def precommit_load(fs: dict) -> tuple[dict | None, list[str], str]:
    text = fs.get(".pre-commit-config.yaml")
    if text is None:
        return None, [], "An error has occurred: InvalidConfigError: .pre-commit-config.yaml is not a file"
    try:
        cfg = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return None, [], f"An error has occurred: InvalidConfigError: invalid yaml: {str(exc).splitlines()[0]}"
    if not isinstance(cfg, dict) or not isinstance(cfg.get("repos"), list):
        return None, [], "An error has occurred: InvalidConfigError: expected a mapping with a `repos` list"
    warns = []
    for r in cfg["repos"]:
        if isinstance(r, dict) and str(r.get("rev", "")) in MUTABLE_REVS:
            warns.append(f"[WARNING] The 'rev' field of repo '{r.get('repo')}' appears to be a mutable reference (moving tag / branch).  Mutable references are never updated after first install and are not supported.")
    return cfg, warns, ""


def _hook_files(fs: dict, cfg_exclude: str, hook: dict) -> list[str]:
    files = sorted(p for p in fs if not p.startswith(".git/") and p != ".pre-commit-config.yaml")
    for rx in (cfg_exclude, hook.get("exclude", "")):
        if rx:
            files = [p for p in files if not re.search(rx, p)]
    if hook.get("files"):
        files = [p for p in files if re.search(hook["files"], p)]
    return files


def precommit_run(ctx: Ctx, all_files: bool, only: str | None) -> tuple[int, str, dict]:
    cfg, warns, err = precommit_load(ctx.fs)
    if err:
        return 1, err, {}
    catalog = ctx.world.get("precommit") or {}
    out, rc, results, matched = list(warns), 0, {}, False
    for repo in cfg["repos"]:
        url = repo.get("repo")
        cat = catalog.get(url)
        if cat is None and url not in ("local", "meta"):
            out.append(f"[INFO] Initializing environment for {url}.\nAn unexpected error has occurred: CalledProcessError: git fetch {url}: repository not found")
            return 1, "\n".join(out), results
        for hook in repo.get("hooks") or []:
            hid = hook.get("id")
            if cat is not None and hid not in cat["hooks"]:
                out.append(f"[ERROR] `{hid}` is not present in repository `{url}`.  Typo? Perhaps it is introduced in a newer version?  Often `pre-commit autoupdate` fixes this.")
                return 1, "\n".join(out), results
            if only and hid != only:
                continue
            matched = True
            label = (cat["hooks"][hid].get("name") if cat else hid) or hid
            dots = "." * max(3, 70 - len(label) - 6)
            if not all_files:
                out.append(f"{label}{dots}(no files to check)Skipped")
                results[hid] = "skipped"
                continue
            files = _hook_files(ctx.fs, cfg.get("exclude", ""), hook)
            kind = cat["hooks"][hid]["kind"] if cat else "none"
            bad: list[str] = []
            if kind == "gitleaks":
                for p in files:
                    paths, regexes, _e = S.gitleaks_config(ctx.fs)
                    for f in scan_text(p, ctx.fs[p], paths, regexes):
                        bad.append(f"{f['file']}:{f['line']} {f['rule']}")
            elif kind == "private-key":
                bad = [f"{p}" for p in files if re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", ctx.fs[p])]
            elif kind == "large-files":
                maxkb = 500
                for a in hook.get("args") or []:
                    m = re.match(r"--maxkb=(\d+)", str(a))
                    if m:
                        maxkb = int(m.group(1))
                bad = [f"{p} ({len(ctx.fs[p]) // 1024} KB) exceeds {maxkb} KB" for p in files if len(ctx.fs[p]) > maxkb * 1024]
            if bad:
                rc = 1
                results[hid] = "failed"
                out.append(f"{label}{dots}Failed\n- hook id: {hid}\n- exit code: 1\n\n" + "\n".join(bad))
            else:
                results[hid] = "passed"
                out.append(f"{label}{dots}Passed")
    if only and not matched:
        out.append(f"No hook with id `{only}` in stage `pre-commit`")
        rc = 1
    return rc, "\n".join(out), results


@tool("pre-commit")
def pre_commit(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    sub = args[0] if args else "run"
    if sub in ("--version", "version"):
        return 0, version_line("pre-commit", "3.8.0")
    if sub == "install":
        return 0, "pre-commit installed at .git/hooks/pre-commit"
    if sub == "autoupdate":
        return 1, "pre-commit autoupdate needs network access to the hook repositories, which this lab does not have: set `rev:` to a released tag yourself (the tags are listed by `pre-commit validate-config` when a rev is unknown)"
    if sub == "validate-config":
        _cfg, warns, err = precommit_load(ctx.fs)
        return (1 if err else 0), "\n".join(warns + ([err] if err else []))
    if sub == "run" or sub.startswith("-"):
        body = args[1:] if sub == "run" else args
        rest = positional(body, ("--files", "--from-ref", "--to-ref", "--color", "-c", "--config"))
        only_files = []
        if "--files" in body:
            i = body.index("--files") + 1
            while i < len(body) and not body[i].startswith("-"):
                only_files.append(norm_path(body[i]))
                i += 1
            rest = [r for r in rest if r not in only_files]
        saved = None
        if only_files:
            saved = {k: v for k, v in ctx.fs.items() if k not in only_files and not k.startswith(".git/") and k != ".pre-commit-config.yaml"}
            for k in saved:
                ctx.fs.pop(k)
        try:
            rc, out, _ = precommit_run(ctx, "--all-files" in body or "-a" in body or bool(only_files), rest[0] if rest else None)
        finally:
            if saved:
                ctx.fs.update(saved)
        return rc, out
    return 2, "usage: pre-commit run [--all-files] [hook-id] | install | validate-config"


# ══ GitHub OIDC -> AWS ═══════════════════════════════════════════════════════════════════════════════════════════════════

def github_sub(ctx: Ctx) -> str:
    ev = ctx.event
    if ctx.environment:
        return f"repo:acme/shop:environment:{ctx.environment}"
    if ev["name"] == "pull_request":
        return "repo:acme/shop:pull_request"
    return f"repo:acme/shop:ref:refs/heads/{ev.get('branch', 'main')}"


def trust_allows(policy_text: str, sub: str, aud: str = "sts.amazonaws.com") -> tuple[bool, str]:
    try:
        pol = json.loads(policy_text)
    except ValueError as exc:
        return False, f"MalformedPolicyDocument: {exc}"
    for st in pol.get("Statement") or []:
        if st.get("Effect") != "Allow":
            continue
        act = st.get("Action")
        acts = [act] if isinstance(act, str) else act or []
        if "sts:AssumeRoleWithWebIdentity" not in acts:
            continue
        fed = (st.get("Principal") or {}).get("Federated", "")
        feds = [fed] if isinstance(fed, str) else fed
        if not any("token.actions.githubusercontent.com" in str(f) for f in feds):
            continue
        cond = st.get("Condition") or {}
        ok = True
        for op, kv in cond.items():
            for key, want in kv.items():
                vals = [want] if isinstance(want, str) else list(want)
                have = {"token.actions.githubusercontent.com:aud": aud, "token.actions.githubusercontent.com:sub": sub}.get(key)
                if have is None:
                    ok = False
                    continue
                if op in ("StringEquals", "ForAnyValue:StringEquals"):
                    ok = ok and have in vals
                elif op in ("StringLike", "ForAnyValue:StringLike"):
                    ok = ok and any(fnmatch.fnmatchcase(have, v) for v in vals)
                else:
                    ok = False
        if ok:
            return True, ""
    return False, "Not authorized to perform sts:AssumeRoleWithWebIdentity"


def _assume(ctx: Ctx, sub: str, role: str) -> tuple[bool, str]:
    path = (ctx.world.get("roles") or {}).get(role)
    if path is None:
        return False, f"An error occurred (InvalidParameterValue) when calling the AssumeRoleWithWebIdentity operation: role {role} does not exist"
    if path not in ctx.fs:
        return False, f"trust policy file {path} is missing"
    return trust_allows(ctx.fs[path], sub)


def _a_aws(ctx: Ctx, uses: str, w: dict, st: dict) -> int:
    from .secops_scanners import _resolve_action
    ok, why = _resolve_action(ctx, uses)
    if not ok:
        ctx.step_log.append("Error: " + why)
        return 1
    role = str(w.get("role-to-assume", ""))
    if not role:
        if w.get("aws-access-key-id"):
            ctx.run.notes.append("static AWS access keys were used")
            return 0
        ctx.step_log.append("Error: Credentials could not be loaded, please check your action inputs: Could not load credentials from any providers")
        return 1
    if ctx.perms.get("id-token") != "write":
        ctx.step_log.append("Error: Credentials could not be loaded, please check your action inputs: Could not load credentials from any providers\n(the job needs `permissions: id-token: write` to request an OIDC token)")
        return 1
    sub = github_sub(ctx)
    ok, why = _assume(ctx, sub, role)
    if not ok:
        ctx.step_log.append(f"Error: Could not assume role with OIDC: {why} (token subject: {sub})")
        return 1
    ctx.world.setdefault("assumed", []).append({"role": role, "sub": sub, "job": ctx.job})
    ctx.step_log.append(f"Assumed role {role} with the OIDC token for subject {sub}")
    return 0


ACTIONS["aws-actions/configure-aws-credentials"] = _a_aws


@tool("trust-check")
def trust_check(ctx: Ctx, argv: list[str], env: dict):
    """Lab-only: `trust-check <sub>` evaluates the role's trust policy for a GitHub OIDC subject claim."""
    if len(argv) < 2:
        return 2, "usage: trust-check <subject>   e.g. repo:acme/shop:ref:refs/heads/main | repo:acme/shop:pull_request | repo:acme/shop:environment:production"
    role = next(iter(ctx.world.get("roles") or {}), "")
    ok, why = _assume(ctx, argv[1], role)
    return (0, f"ALLOW  {argv[1]} can assume {role}") if ok else (1, f"DENY   {argv[1]}: {why}")


# ══ branch protection (gh api) and the merge simulator ═══════════════════════════════════════════════════════════════════

_orig_gh = TOOLS.get("gh")


def _gh(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:1] == ["api"]:
        method = _opt(args, ("-X", "--method"), "GET").upper()
        paths = [a for i, a in enumerate(args[1:], 1) if not a.startswith("-") and args[i - 1] not in ("-X", "--method", "--input")]
        path = paths[0] if paths else ""
        if re.fullmatch(r"repos/acme/shop/branches/main/protection", path):
            if method == "PUT":
                src = _opt(args, ("--input",), None)
                if not src or src not in ctx.fs:
                    return 1, "gh: --input <file> is required"
                try:
                    body = json.loads(ctx.fs[src])
                except ValueError as exc:
                    return 1, f"gh: invalid JSON in {src}: {exc}"
                for key in ("required_status_checks", "enforce_admins", "required_pull_request_reviews", "restrictions"):
                    if key not in body:
                        return 1, f"gh: HTTP 422: Invalid request.\n\"{key}\" wasn't supplied."
                ctx.world["protection"] = body
                return 0, json.dumps({"url": "https://api.github.com/repos/acme/shop/branches/main/protection", "enforce_admins": {"enabled": bool(body["enforce_admins"])}}, indent=2)
            prot = ctx.world.get("protection")
            return (0, json.dumps(prot, indent=2)) if prot else (1, "gh: Branch not protected (HTTP 404)")
        return 0, ""
    return _orig_gh(ctx, argv, env) if _orig_gh else (0, "")


TOOLS["gh"] = _gh


def merge_verdict(world: dict, workflow_jobs: list[str], scenario: str) -> tuple[bool, str]:
    """(allowed, why) for a merge scenario against the stored protection of `main`."""
    prot = world.get("protection")
    if not prot:
        return True, "main has no branch protection: anything can be merged or pushed"
    rsc = prot.get("required_status_checks") or {}
    contexts = list(rsc.get("contexts") or []) + [c.get("context") for c in rsc.get("checks") or []]
    rev = prot.get("required_pull_request_reviews") or {}
    if scenario == "green-and-approved":
        missing = [c for c in contexts if c not in workflow_jobs]
        if missing:
            return False, "blocked: Expected - Waiting for status to be reported: " + ", ".join(missing) + " (no job produces that check name)"
        return True, "mergeable: required checks passed and the review requirement is met"
    if scenario == "failing-tests":
        failing = "test"
        if failing in contexts:
            return False, "blocked: required status check `test` failed"
        return True, "MERGED although the `test` job failed: it is not a required check"
    if scenario == "no-review":
        if int(rev.get("required_approving_review_count", 0)) >= 1:
            return False, "blocked: at least 1 approving review is required"
        return True, "MERGED with no approving review"
    if scenario == "stale-approval":
        if rev.get("dismiss_stale_reviews"):
            return False, "blocked: the approval was dismissed when new commits were pushed"
        return True, "MERGED with an approval that predates the last push"
    if scenario == "workflow-change":
        owners = world.get("codeowners_text", "")
        covered = any(re.match(r"^/?\.github(/workflows)?/?\s+@", ln) for ln in owners.splitlines())
        if rev.get("require_code_owner_reviews") and covered:
            return False, "blocked: review from a code owner of .github/ is required"
        return True, "MERGED a change to .github/workflows approved by a non-owner"
    if scenario == "admin-push":
        if (prot.get("enforce_admins") in (True, {"enabled": True})):
            return False, "blocked: protection applies to administrators too"
        return True, "an administrator pushed straight to main, bypassing every rule"
    if scenario == "force-push":
        fp = prot.get("allow_force_pushes")
        if fp in (True, {"enabled": True}):
            return True, "history of main was rewritten by a force push"
        return False, "blocked: force pushes are disabled"
    return False, f"unknown scenario {scenario}"


MERGE_SCENARIOS = ["green-and-approved", "failing-tests", "no-review", "stale-approval", "workflow-change", "admin-push", "force-push"]


@tool("merge-sim")
def merge_sim(ctx: Ctx, argv: list[str], env: dict):
    """Lab-only simulator: `merge-sim <scenario>|all` against the protection applied to main."""
    from .secops_pipeline import load_workflow
    try:
        wf = load_workflow(ctx.fs.get(".github/workflows/ci.yml", ""))
    except Exception as exc:  # noqa: BLE001
        return 1, f"merge-sim: cannot read the workflow: {exc}"
    jobs = [str(j.get("name") or jid) for jid, j in wf["jobs"].items()]
    w = dict(ctx.world)
    w["codeowners_text"] = ctx.fs.get(".github/CODEOWNERS", ctx.fs.get("CODEOWNERS", ""))
    w["protection"] = ctx.world.get("protection")
    note = []
    if not w["protection"] and ".github/branch-protection.json" in ctx.fs:
        try:
            w["protection"] = json.loads(ctx.fs[".github/branch-protection.json"])
            note = ["(assuming the `protect` job applied .github/branch-protection.json to main)"]
        except ValueError as exc:
            return 1, f"merge-sim: .github/branch-protection.json is not valid JSON: {exc}"
    names = MERGE_SCENARIOS if len(argv) < 2 or argv[1] == "all" else argv[1:2]
    out = [f"check names produced by .github/workflows/ci.yml: {', '.join(jobs)}"] + note
    for s in names:
        ok, why = merge_verdict(w, jobs, s)
        out.append(f"{s:<20} {'ALLOWED' if ok else 'BLOCKED':<8} {why}")
    return 0, "\n".join(out)


# ══ Semgrep with custom rules ════════════════════════════════════════════════════════════════════════════════════════════

_orig_semgrep = TOOLS["semgrep"]


def _pattern_regex(pat: str) -> re.Pattern:
    out, i = [], 0
    while i < len(pat):
        if pat.startswith("$...", i):
            m = re.match(r"\$\.\.\.[A-Z_]+", pat[i:])
            out.append(r"[\s\S]*?")
            i += len(m.group(0)) if m else 4
        elif pat.startswith("...", i):
            out.append(r"[\s\S]*?")
            i += 3
        elif pat[i] == "$":
            m = re.match(r"\$[A-Z_][A-Z0-9_]*", pat[i:])
            if m:
                out.append(r"[A-Za-z_][\w.]*")
                i += len(m.group(0))
            else:
                out.append(re.escape("$"))
                i += 1
        elif pat[i].isspace():
            out.append(r"\s*")
            while i < len(pat) and pat[i].isspace():
                i += 1
        elif pat[i] == "(":
            out.append(r"\s*\(")
            i += 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    return re.compile("".join(out))


def _resolve_aliases(src: str) -> str:
    amap: dict[str, str] = {}
    for m in re.finditer(r"^\s*import\s+([\w.]+)\s+as\s+(\w+)\s*$", src, re.M):
        amap[m.group(2)] = m.group(1)
    for m in re.finditer(r"^\s*from\s+([\w.]+)\s+import\s+(.+)$", src, re.M):
        for part in m.group(2).replace("(", "").replace(")", "").split(","):
            bits = part.strip().split(" as ")
            if bits[0].strip():
                amap[(bits[1] if len(bits) > 1 else bits[0]).strip()] = f"{m.group(1)}.{bits[0].strip()}"
    for alias, full in sorted(amap.items(), key=lambda kv: -len(kv[0])):
        if alias == full:
            continue
        src = re.sub(rf"(?<![\w.]){re.escape(alias)}(?=[.(])", full, src)
    return src


def _rule_spans(rule: dict, text: str) -> list[tuple[int, int]]:
    def spans_of(node) -> list[tuple[int, int]]:
        if "pattern" in node:
            return [(m.start(), m.end()) for m in _pattern_regex(str(node["pattern"])).finditer(text)]
        if "pattern-either" in node:
            return sorted({s for sub in node["pattern-either"] for s in spans_of(sub)})
        if "patterns" in node:
            subs = node["patterns"]
            pos = [s for s in subs if "pattern-not" not in s]
            neg = [s for s in subs if "pattern-not" in s]
            base = spans_of(pos[0]) if pos else []
            keep = []
            for a, b in base:
                if any(not any(x >= a and y <= b for x, y in spans_of(p)) for p in pos[1:]):
                    continue
                if any(any(x >= a and y <= b for x, y in [(m.start(), m.end()) for m in _pattern_regex(str(n["pattern-not"])).finditer(text)]) for n in neg):
                    continue
                keep.append((a, b))
            return keep
        return []
    return spans_of(rule)


def _semgrep(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if "--version" in args:
        return 0, version_line("semgrep", "1.85.0")
    if args[:1] == ["ci"]:
        return 2, "semgrep ci needs a Semgrep AppSec Platform login and a network, which this lab does not have: use `semgrep scan --config <rules> --error`"
    asked = _opts_all(args, ("--config", "-c"))
    missing = [c for c in asked if norm_path(c) not in ctx.fs and not exists_in(ctx.fs, c) and (c.endswith((".yml", ".yaml")) or c.startswith(("./", "rules")))]
    if missing:
        return 7, f"Invalid configuration: {missing[0]}: file or directory not found"
    cfgs = [norm_path(c) for c in asked if exists_in(ctx.fs, c) and c not in ("auto",)]
    if not cfgs:
        return _orig_semgrep(ctx, argv, env)
    if args[:1] == ["scan"]:
        args = args[1:]
    rules = []
    for c in cfgs:
        for p in ([c] if c in ctx.fs else sorted(q for q in ctx.fs if q.startswith(c.rstrip("/") + "/") and q.endswith((".yml", ".yaml")))):
            try:
                doc = yaml.safe_load(ctx.fs[p])
            except yaml.YAMLError as exc:
                return 7, f"Invalid rule file {p}: {str(exc).splitlines()[0]}"
            if not isinstance(doc, dict) or not isinstance(doc.get("rules"), list):
                return 7, f"Invalid rule file {p}: top-level key `rules` (a list) is required"
            for r in doc["rules"]:
                miss = [k for k in ("id", "message", "severity", "languages") if k not in r]
                if miss or not any(k in r for k in ("pattern", "patterns", "pattern-either")):
                    return 7, f"Invalid rule {r.get('id', '?')} in {p}: missing " + (", ".join(miss) if miss else "a pattern / patterns / pattern-either key")
                if r["severity"] not in ("INFO", "WARNING", "ERROR"):
                    return 7, f"Invalid rule {r['id']}: severity must be INFO, WARNING or ERROR"
                rules.append(r)
    sev = _opt(args, ("--severity",), None)
    paths = [a for i, a in enumerate(args) if not a.startswith("-") and (i == 0 or args[i - 1] not in ("--config", "-c", "--severity", "--exclude", "--exclude-rule"))]
    paths = paths or ["."]
    findings = []
    for path in sorted(ctx.fs):
        if not any(p in (".", "./") or path == p or path.startswith(p.rstrip("/") + "/") for p in paths):
            continue
        if path.endswith((".yml", ".yaml")) and path in cfgs or any(path.startswith(c.rstrip("/") + "/") for c in cfgs):
            continue
        text = ctx.fs[path]
        resolved = _resolve_aliases(text) if path.endswith(".py") else text
        for r in rules:
            langs = [str(x) for x in r["languages"]]
            if not (("generic" in langs) or (path.endswith(".py") and ("python" in langs or "py" in langs)) or (path.endswith((".js", ".ts")) and ("javascript" in langs or "typescript" in langs))):
                continue
            pi = (r.get("paths") or {}).get("include")
            px = (r.get("paths") or {}).get("exclude")
            if pi and not any(fnmatch.fnmatch(path, g) or path.startswith(g.rstrip("/*") + "/") for g in pi):
                continue
            if px and any(fnmatch.fnmatch(path, g) or path.startswith(g.rstrip("/*") + "/") for g in px):
                continue
            if sev and r["severity"] != sev.upper():
                continue
            for a, _b in _rule_spans(r, resolved):
                line = resolved.count("\n", 0, a) + 1
                src_line = text.splitlines()[line - 1] if line <= len(text.splitlines()) else ""
                if "nosemgrep" in src_line and "--disable-nosem" not in args:
                    continue
                findings.append((path, line, r["id"], r["severity"], r["message"]))
    out = [f"{p}:{n}  {s}  {rid}: {m}" for p, n, rid, s, m in findings] + [f"Ran {len(rules)} rule(s); {len(findings)} finding(s)."]
    return (1 if findings and "--error" in args else 0), "\n".join(out)


TOOLS["semgrep"] = _semgrep


# ══ docker history / secrets in layers, Trivy exceptions ═════════════════════════════════════════════════════════════════

_orig_docker = TOOLS["docker"]
_orig_trivy = TOOLS["trivy"]
SECRETISH = re.compile(r"(?i)(token|secret|password|passwd|api_?key|credential)")
PLACE = re.compile(r"(?i)(changeme|example|placeholder|<[^>]+>|\$\{?\w+\}?|^$)")


def _ignored_by_dockerignore(path: str, ignore: str) -> bool:
    for ln in ignore.splitlines():
        p = ln.strip()
        if not p or p.startswith("#"):
            continue
        p = p.lstrip("!") if False else p
        base = p.rstrip("/")
        if path == base or path.startswith(base + "/") or fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path.rsplit("/", 1)[-1], p) or fnmatch.fnmatch(path, p.replace("**/", "")):
            return True
    return False


def _norm_docker(args: list[str]) -> list[str]:
    """`docker image build`, `docker buildx build`, `--tag=x`, `--file f` -> the canonical `docker build -t x -f f` the model understands."""
    if len(args) > 1 and args[0] in ("image", "buildx", "builder", "container"):
        args = args[1:]
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a in ("--tag",) and i + 1 < len(args):
            out += ["-t", args[i + 1]]
            i += 2
        elif a.startswith(("--tag=", "-t=")):
            out += ["-t", a.split("=", 1)[1]]
            i += 1
        elif a == "--file" and i + 1 < len(args):
            out += ["-f", args[i + 1]]
            i += 2
        else:
            out.append(a)
            i += 1
    return out


def _docker(ctx: Ctx, argv: list[str], env: dict):
    args = _norm_docker(argv[1:])
    argv = ["docker"] + args
    if args and args[0] not in ("build", "push", "history", "login", "tag"):
        return 0, f"docker {args[0]}: not modelled in this lab (no Docker daemon is running); the model covers build, push, history and login"
    if args[:1] == ["history"]:
        args = [a for a in args if a not in ("--no-trunc", "-q", "--quiet", "-H", "--human")]
        ref = args[-1]
        built = (ctx.world.get("built") or {}).get(ref)
        if not built:
            return 1, f"Error response from daemon: No such image: {ref}"
        return 0, "IMAGE          CREATED BY\n" + "\n".join(built.get("history") or [])
    rc, out = _orig_docker(ctx, argv, env)
    if args[:1] != ["build"] or rc != 0:
        return rc, out
    tag = S.flag(args, "-t")
    built = ctx.world["built"][tag or "image"]
    df = ctx.fs.get("Dockerfile", "")
    build_args = dict(a.split("=", 1) for a in S.flags_all(args, "--build-arg") if "=" in a)
    secrets_given = {s.split(",")[0].replace("id=", "") for s in S.flags_all(args, "--secret")}
    ignore = ctx.fs.get(".dockerignore", "")
    leaks, history = [], []
    joined: list[str] = []
    buf = ""
    for raw in df.splitlines():
        if raw.rstrip().endswith("\\"):
            buf += raw.rstrip()[:-1] + " "
            continue
        joined.append((buf + raw).strip())
        buf = ""
    declared_args = set()
    for ins in joined:
        kw = ins.split(" ", 1)[0].upper()
        rest = ins.split(" ", 1)[1].strip() if " " in ins else ""
        if kw == "ARG":
            nm = rest.split("=")[0]
            declared_args.add(nm)
            if SECRETISH.search(nm) and nm in build_args:
                leaks.append({"where": "image history", "what": f"build argument {nm} (its value is recorded in `docker history`)", "rule": "build-arg-secret"})
                history.append(f"<missing>      ARG {nm}={build_args[nm]}")
            else:
                history.append(f"<missing>      ARG {rest}")
        elif kw == "ENV":
            for kvm in re.finditer(r"(\w+)=(\S+)", rest) or []:
                if SECRETISH.search(kvm.group(1)) and not PLACE.search(kvm.group(2)):
                    leaks.append({"where": "image config", "what": f"ENV {kvm.group(1)} holds a credential", "rule": "env-secret"})
            history.append(f"<missing>      ENV {rest}")
        elif kw in ("COPY", "ADD"):
            srcs = [a for a in rest.split() if not a.startswith("--")][:-1]
            for p in sorted(ctx.fs):
                if p in ("Dockerfile", ".dockerignore") or _ignored_by_dockerignore(p, ignore):
                    continue
                if any(s in (".", "./") or p == s or p.startswith(s.rstrip("/") + "/") or fnmatch.fnmatch(p, s) for s in srcs):
                    for f in scan_text(p, ctx.fs[p]):
                        leaks.append({"where": f"layer: {kw} {rest}", "what": f"{f['rule']} in {p}:{f['line']}", "rule": f["rule"]})
            history.append(f"<missing>      {kw} {rest}")
        elif kw == "RUN":
            for m in re.finditer(r"--mount=type=secret,id=(\w+)", rest):
                if m.group(1) not in secrets_given:
                    return 1, f"ERROR: failed to solve: secret {m.group(1)} not found (pass --secret id={m.group(1)},src=<file>)"
            pre = "|" + str(len([a for a in declared_args if a in build_args])) + " " + " ".join(f"{a}={build_args[a]}" for a in declared_args if a in build_args) + " " if any(a in build_args for a in declared_args) else ""
            history.append(f"<missing>      RUN {pre}/bin/sh -c {rest}")
        else:
            history.append(f"<missing>      {kw} {rest}")
    built["leaks"], built["history"] = leaks, list(reversed(history))
    return rc, out


TRIVY_VALUE_FLAGS = {"--severity", "-s", "--exit-code", "--ignorefile", "--scanners", "--format", "-f", "--output", "-o", "--timeout", "--cache-dir", "--skip-dirs", "--skip-files",
                     "--security-checks", "--ignore-policy", "--vuln-type", "--platform", "--template", "-t", "--db-repository"}


def _norm_trivy(args: list[str]) -> tuple[list[str], list[str]]:
    """Flags may come before or after the image reference in the real CLI: split them out and use the long spelling of -s."""
    flags, pos, i = [], [], 0
    while i < len(args):
        a = args[i]
        if a in TRIVY_VALUE_FLAGS and i + 1 < len(args):
            flags += ["--severity" if a == "-s" else a, args[i + 1]]
            i += 2
        elif a.startswith("-"):
            flags.append(a.replace("-s=", "--severity=", 1) if a.startswith("-s=") else a)
            i += 1
        else:
            pos.append(a)
            i += 1
    return flags, pos


def _trivy(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:1] == ["--version"] or args[:1] == ["version"]:
        return 0, version_line("trivy", "0.54.1")
    today = ctx.world.get("today") or TODAY
    if args[:1] != ["image"]:
        return _orig_trivy(ctx, argv, env)
    flags, pos = _norm_trivy(args[1:])
    if not pos:
        return 2, "trivy image: an image reference is required (trivy image [flags] IMAGE_NAME)"
    ref = pos[0]
    scanners = [x for x in (S.flag(flags, "--scanners", "") or "").split(",") if x]
    code = int(S.flag(flags, "--exit-code", "0") or 0)
    want_secret = "secret" in scanners
    want_vuln = not scanners or any(x in ("vuln", "vulnerability") for x in scanners)
    parts, rc = [], 0
    if want_secret:
        built = (ctx.world.get("built") or {}).get(ref)
        if built is None:
            return 1, f"FATAL image scan error: unable to find the specified image \"{ref}\": build it first (docker build -t {ref} .)"
        leaks = built.get("leaks") or []
        parts.append(f"{ref}\nSecrets (secrets): total {len(leaks)}" + "".join(f"\n  {lk['rule']}: {lk['what']}  [{lk['where']}]" for lk in leaks))
        rc = code if leaks else 0
    if want_vuln:
        path = S.flag(flags, "--ignorefile", None)
        yml = path if path and path.endswith((".yaml", ".yml")) else (".trivyignore.yaml" if ".trivyignore.yaml" in ctx.fs and not path else None)
        notes: list[str] = []
        cleaned, skip = ["image"], False
        for f in flags:
            if skip:
                skip = False
                continue
            if f == "--scanners":
                skip = True
                continue
            if f.startswith("--scanners="):
                continue
            cleaned.append(f)
        new = cleaned
        if yml:
            if yml not in ctx.fs:
                return 1, f"FATAL ignore file {yml} not found"
            try:
                doc = yaml.safe_load(ctx.fs[yml]) or {}
            except yaml.YAMLError as exc:
                return 1, f"FATAL could not parse {yml}: {str(exc).splitlines()[0]}"
            ids = []
            for e in doc.get("vulnerabilities") or []:
                exp = e.get("expired_at")
                if exp:
                    d = exp if isinstance(exp, datetime.date) else datetime.date.fromisoformat(str(exp))
                    if d < today:
                        notes.append(f"WARN ignore entry {e.get('id')} expired on {d.isoformat()} and no longer applies")
                        continue
                ids.append(str(e.get("id")))
            ctx.fs["__ignore_tmp"] = "\n".join(ids)
            if "--ignorefile" in new:
                new[new.index("--ignorefile") + 1] = "__ignore_tmp"
            else:
                new += ["--ignorefile", "__ignore_tmp"]
        try:
            vrc, vout = _orig_trivy(ctx, ["trivy"] + new + [ref], env)
        finally:
            ctx.fs.pop("__ignore_tmp", None)
        parts.append("\n".join(notes + [vout]))
        rc = max(rc, vrc)
    return rc, "\n".join(parts)


TOOLS["docker"] = _docker
TOOLS["trivy"] = _trivy


# ══ ZAP baseline ═════════════════════════════════════════════════════════════════════════════════════════════════════════

ZAP_NAMES = {"10038": "Content Security Policy (CSP) Header Not Set", "10020": "Missing Anti-clickjacking Header", "10021": "X-Content-Type-Options Header Missing",
             "10035": "Strict-Transport-Security Header Not Set", "10036": "Server Leaks Version Information via \"Server\" HTTP Response Header Field",
             "10010": "Cookie No HttpOnly Flag", "10011": "Cookie Without Secure Flag", "10054": "Cookie without SameSite Attribute"}


def zap_alerts(ctx: Ctx) -> tuple[dict, str]:
    site = ctx.world.get("zap_site") or {}
    conf_path = site.get("conf", "nginx.conf")
    try:
        conf = N.parse(ctx.fs.get(conf_path, ""))
    except N.ConfError as exc:
        return {}, f"nginx configuration error: {exc} (line {exc.line})"
    srv = next((s for s in N.servers(conf) if site.get("host") in [a for d in N.find(s.block, "server_name") for a in d.args]), None)
    if srv is None:
        return {}, f"no server block answers for {site.get('host')}"
    hits: dict[str, int] = {}
    for page in site.get("pages", ["/"]):
        h = N.response_headers(conf, srv, page, 200)
        if "content-security-policy" not in h:
            hits["10038"] = hits.get("10038", 0) + 1
        if "x-frame-options" not in h and "frame-ancestors" not in h.get("content-security-policy", ""):
            hits["10020"] = hits.get("10020", 0) + 1
        if "x-content-type-options" not in h:
            hits["10021"] = hits.get("10021", 0) + 1
        if "strict-transport-security" not in h:
            hits["10035"] = hits.get("10035", 0) + 1
        if N.server_tokens_on(conf, srv):
            hits["10036"] = hits.get("10036", 0) + 1
    flags = N.cookie_flags(conf, srv, "/")
    for _name in site.get("cookies", []):
        if "HttpOnly" not in flags:
            hits["10010"] = hits.get("10010", 0) + 1
        if "Secure" not in flags:
            hits["10011"] = hits.get("10011", 0) + 1
        if "SameSite" not in flags:
            hits["10054"] = hits.get("10054", 0) + 1
    return hits, ""


def zap_rules(text: str) -> dict:
    out = {}
    for ln in text.splitlines():
        bits = ln.split("\t")
        if len(bits) >= 2 and bits[0].strip().isdigit():
            out[bits[0].strip()] = bits[1].strip().upper()
    return out


@tool("zap-baseline.py")
def zap_baseline(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    target = _opt(args, ("-t",), None)
    site = ctx.world.get("zap_site") or {}
    if not target or site.get("host") not in target:
        return 3, f"Failed to access: {target or '(no target)'}"
    hits, err = zap_alerts(ctx)
    if err:
        return 3, err
    cfg = _opt(args, ("-c",), None)
    rules = zap_rules(ctx.fs.get(cfg, "")) if cfg and cfg in ctx.fs else {}
    if cfg and cfg not in ctx.fs:
        return 3, f"Failed to read the config file {cfg}"
    counts = {"FAIL": 0, "WARN": 0, "IGNORE": 0, "INFO": 0}
    out = []
    for rid, n in sorted(hits.items()):
        act = rules.get(rid, "WARN")
        counts[act if act in counts else "WARN"] += 1
        if act == "IGNORE":
            continue
        out.append(f"{act}-NEW: {ZAP_NAMES[rid]} [{rid}] x {n}")
    out.append(f"FAIL-NEW: {counts['FAIL']}\tFAIL-INPROG: 0\tWARN-NEW: {counts['WARN']}\tWARN-INPROG: 0\tINFO: {counts['INFO']}\tIGNORE: {counts['IGNORE']}\tPASS: {len(ZAP_NAMES) - len(hits)}")
    code = 1 if counts["FAIL"] else (2 if counts["WARN"] and "-I" not in args else 0)
    return code, "\n".join(out)
