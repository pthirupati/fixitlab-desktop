"""Stub scanners, registries and actions for the pipeline model (`secops_pipeline`). Deterministic and offline.

Each tool reads its facts from `ctx.world` (a synthetic world per lab: advisories, package versions, image catalog, action
registry, package indexes) and the in-memory file system `ctx.fs`, applies the REAL flag semantics of the tool it imitates
(`semgrep --error`, `trivy --exit-code/--ignore-unfixed`, `pip install --require-hashes`, `cosign verify --certificate-identity-regexp`,
...) and returns an exit code and output. A tool never reports a finding the world does not contain.
"""

from __future__ import annotations

import hashlib
import re
import tomllib

from .secops_git import scan_text
from .secops_pipeline import ACTIONS, TOOLS, Ctx, action, tool

SEV_ORDER = ["UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"]


def vkey(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", v))


def sev_ge(a: str, b: str) -> bool:
    return SEV_ORDER.index(a.upper()) >= SEV_ORDER.index(b.upper())


def flag(argv: list[str], name: str, default=None):
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


def flags_all(argv: list[str], name: str) -> list[str]:
    out = []
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            out.append(argv[i + 1])
        elif a.startswith(name + "="):
            out.append(a.split("=", 1)[1])
    return out


def digest_of(*parts: str) -> str:
    return "sha256:" + hashlib.sha256("\0".join(parts).encode()).hexdigest()


# ── semgrep ──────────────────────────────────────────────────────────────────

SEMGREP_RULES = [
    ("python.lang.security.audit.subprocess-shell-true", "ERROR", re.compile(r"shell\s*=\s*True"), "subprocess call with shell=True (command injection)"),
    ("python.lang.security.audit.eval-detected", "ERROR", re.compile(r"(?<![\w.])eval\("), "use of eval()"),
    ("python.lang.security.deserialization.avoid-pyyaml-load", "ERROR", re.compile(r"yaml\.load\((?![^)]*SafeLoader)"), "unsafe yaml.load"),
    ("python.lang.security.insecure-hash-algorithms-md5", "WARNING", re.compile(r"hashlib\.md5\("), "MD5 is a weak hash"),
]


def _ignored(path: str, patterns: list[str]) -> bool:
    return any(p and (path.startswith(p.rstrip("/") + "/") or path == p.rstrip("/") or re.fullmatch(p.replace(".", r"\.").replace("*", ".*"), path)) for p in patterns)


@tool("semgrep")
def semgrep(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:1] == ["scan"]:
        args = args[1:]
    excludes = flags_all(args, "--exclude")
    paths = [a for i, a in enumerate(args) if not a.startswith("-") and (i == 0 or args[i - 1] not in ("--config", "--severity", "--exclude", "--exclude-rule", "-c"))]
    paths = paths or ["."]
    severity = flag(args, "--severity")
    disable_nosem = "--disable-nosem" in args
    ignore = [ln.strip() for ln in ctx.fs.get(".semgrepignore", "").splitlines() if ln.strip() and not ln.startswith("#")]
    findings = []
    for path in sorted(ctx.fs):
        if not path.endswith(".py") or not any(path == p or path.startswith(p.rstrip("/") + "/") or p in (".", "./") for p in paths):
            continue
        if _ignored(path, ignore) or _ignored(path, excludes):
            continue
        for n, line in enumerate(ctx.fs[path].splitlines(), 1):
            if "nosemgrep" in line and not disable_nosem:
                continue
            for rid, sev, rx, msg in SEMGREP_RULES:
                if rx.search(line) and (not severity or sev == severity.upper()) and (not flags_all(args, "--exclude-rule") or rid not in flags_all(args, "--exclude-rule")):
                    findings.append((path, n, rid, sev, msg))
    out = [f"{p}:{n}  {sev}  {rid}: {m}" for p, n, rid, sev, m in findings] + [f"Ran {len(SEMGREP_RULES)} rules; {len(findings)} finding(s)."]
    blocking = [f for f in findings if "--error" in args]
    return (1 if blocking else 0), "\n".join(out)


# ── pip, pip-audit ───────────────────────────────────────────────────────────

REQ = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*(?:(==|>=|<=|~=|<|>)\s*([\w.\-]+))?\s*(.*)$")


def parse_requirements(text: str) -> tuple[list[dict], list[str]]:
    reqs, opts, cur = [], [], ""
    for raw in text.splitlines():
        line = raw.split(" #")[0].rstrip()
        if line.rstrip().endswith("\\"):
            cur += line.rstrip()[:-1] + " "
            continue
        line = (cur + line).strip()
        cur = ""
        if not line or line.startswith("#"):
            continue
        if line.startswith("-"):
            opts.append(line)
            continue
        m = REQ.match(line)
        if not m:
            continue
        name, op, ver, rest = m.groups()
        reqs.append({"name": name.lower().replace("_", "-"), "op": op, "version": ver, "hashes": re.findall(r"--hash=sha256:([0-9a-f]+)", rest), "raw": line})
    return reqs, opts


def advisories_for(world: dict, name: str, version: str) -> list[dict]:
    out = []
    for adv in (world.get("advisories") or {}).get(name, []):
        if any(vkey(lo) <= vkey(version) < vkey(hi) for lo, hi in adv["ranges"]):
            out.append(adv)
    return out


@tool("pip-audit")
def pip_audit(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    path = flag(args, "-r", "requirements.txt")
    if path not in ctx.fs:
        return 2, f"pip-audit: error: no such file {path}"
    ignored = set(flags_all(args, "--ignore-vuln"))
    reqs, _ = parse_requirements(ctx.fs[path])
    found = []
    for r in reqs:
        if r["version"] and r["op"] == "==":
            found += [(r["name"], r["version"], a) for a in advisories_for(ctx.world, r["name"], r["version"]) if a["id"] not in ignored]
    if not found:
        return 0, "No known vulnerabilities found" + (f" ({len(ignored)} ignored)" if ignored else "")
    rows = [f"{n} {v}  {a['id']}  {a['severity']}  fix: {', '.join(a['fixed'])}  {a['summary']}" for n, v, a in found]
    return 1, "Found %d known vulnerabilit%s:\n%s" % (len(found), "y" if len(found) == 1 else "ies", "\n".join(rows))


def _index_candidates(ctx: Ctx, name: str, index_urls: list[str]) -> list[tuple[str, str, str]]:
    """[(version, index url, artifact hash)] available for `name` on the configured indexes."""
    out = []
    for url in index_urls:
        idx = (ctx.world.get("indexes") or {}).get(url, {})
        for ver, meta in idx.get("packages", {}).get(name, {}).items():
            out.append((ver, url, meta.get("sha256", "")))
        if idx.get("mirror"):
            for src in idx["mirror"]:
                if name in (ctx.world.get("indexes") or {}).get(src, {}).get("packages", {}) and name not in idx.get("blocked", []):
                    for ver, meta in ctx.world["indexes"][src]["packages"][name].items():
                        out.append((ver, url, meta.get("sha256", "")))
    return out


def _pip_config(ctx: Ctx, argv: list[str], reqopts: list[str]) -> list[str]:
    urls, extra = [], []
    conf = ctx.fs.get("pip.conf", "")
    for ln in conf.splitlines():
        m = re.match(r"\s*(index-url|extra-index-url)\s*=\s*(\S+)", ln)
        if m:
            (urls if m.group(1) == "index-url" else extra).append(m.group(2))
    for o in reqopts + [a for a in argv]:
        m = re.match(r"--(index-url|extra-index-url)[ =]+(\S+)", o if o.startswith("--") else "")
        if m:
            (urls if m.group(1) == "index-url" else extra).append(m.group(2))
    base = urls[-1:] or [ctx.world.get("default_index", "https://pypi.org/simple")]
    return base + extra


@tool("pip")
def pip(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    sub = args[0] if args else ""
    if sub == "hash":
        spec = args[1] if len(args) > 1 else ""
        name, _, ver = spec.partition("==")
        for url, idx in (ctx.world.get("indexes") or {}).items():
            meta = idx.get("packages", {}).get(name.lower(), {}).get(ver)
            if meta and url == ctx.world.get("trusted_index", url):
                return 0, f"{name}=={ver} --hash=sha256:{meta['sha256']}"
        return 1, f"ERROR: could not find {spec} on the trusted index"
    if sub == "index":
        name = args[-1].lower()
        vers = sorted({v for url, idx in (ctx.world.get("indexes") or {}).items() if url == ctx.world.get("trusted_index", url)
                       for v in idx.get("packages", {}).get(name, {})}, key=vkey)
        return (0, f"{name} ({vers[-1]})\nAvailable versions: {', '.join(reversed(vers))}") if vers else (1, f"ERROR: No matching distribution found for {name}")
    if sub != "install":
        return 0, ""
    path = flag(args, "-r")
    if not path:
        return 0, "Collecting " + " ".join(a for a in args[1:] if not a.startswith("-"))
    if path not in ctx.fs:
        return 1, f"ERROR: Could not open requirements file: [Errno 2] No such file or directory: '{path}'"
    reqs, reqopts = parse_requirements(ctx.fs[path])
    require_hashes = "--require-hashes" in args or "--require-hashes" in reqopts or bool(reqs) and all(r["hashes"] for r in reqs)
    indexes = _pip_config(ctx, args, reqopts)
    lines, rc, installed = [], 0, []
    for r in reqs:
        cands = _index_candidates(ctx, r["name"], indexes)
        if r["version"] and r["op"] == "==":
            cands = [c for c in cands if c[0] == r["version"]]
        elif r["op"] in ("<", "<="):
            cands = [c for c in cands if vkey(c[0]) < vkey(r["version"]) or (r["op"] == "<=" and c[0] == r["version"])]
        elif r["op"] in (">=", "~="):
            cands = [c for c in cands if vkey(c[0]) >= vkey(r["version"])]
        if require_hashes and not r["hashes"]:
            return 1, f"ERROR: In --require-hashes mode, all requirements must have their versions pinned with ==  and carry a hash: {r['raw']}"
        if not cands:
            lines.append(f"ERROR: No matching distribution found for {r['raw']}")
            rc = 1
            break
        ver, url, sha = max(cands, key=lambda c: vkey(c[0]))
        if require_hashes and sha not in r["hashes"]:
            lines.append(f"ERROR: THESE PACKAGES DO NOT MATCH THE HASHES FROM THE REQUIREMENTS FILE.\n    {r['name']}=={ver} from {url}\n        Expected sha256 {r['hashes'][0][:16]}…\n             Got        {sha[:16]}…")
            rc = 1
            break
        lines.append(f"Collecting {r['name']}  Downloading {r['name']}-{ver} from {url}")
        installed.append((r["name"], ver, url, sha))
    ctx.world.setdefault("installed", {})[ctx.job] = installed
    if rc == 0:
        lines.append("Successfully installed " + " ".join(f"{n}-{v}" for n, v, _, _ in installed))
    return rc, "\n".join(lines)


# ── gitleaks ─────────────────────────────────────────────────────────────────

def gitleaks_config(fs: dict, path: str = ".gitleaks.toml") -> tuple[list[str], list[str], str]:
    if path not in fs:
        return [], [], ""
    try:
        cfg = tomllib.loads(fs[path])
    except tomllib.TOMLDecodeError as exc:
        return [], [], f"{path}: invalid TOML: {exc}"
    al = cfg.get("allowlist", {}) or {}
    return list(al.get("paths", [])), list(al.get("regexes", [])), ""


@tool("gitleaks")
def gitleaks(ctx: Ctx, argv: list[str], env: dict):
    if argv[1:2] != ["detect"]:
        return 2, "usage: gitleaks detect [--no-git] [--source .] [--redact] [--config f]"
    paths, regexes, err = gitleaks_config(ctx.fs, flag(argv, "--config", ".gitleaks.toml"))
    if err:
        return 2, err
    found = []
    for p in sorted(ctx.fs):
        if p.startswith(".git/") or p in (".gitleaks.toml",):
            continue
        found += scan_text(p, ctx.fs[p], paths, regexes)
    if not found:
        return 0, "no leaks found"
    out = [f"Finding: {f['secret'][:4]}{'*' * 8 if '--redact' in argv else f['secret'][4:]}\nRuleID: {f['rule']}\nFile: {f['file']}:{f['line']}" for f in found]
    return 1, "\n".join(out) + f"\n{len(found)} leaks found"


# ── docker, trivy, syft, grype ───────────────────────────────────────────────

def parse_from(dockerfile: str) -> list[dict]:
    out = []
    for ln in dockerfile.splitlines():
        m = re.match(r"\s*FROM\s+(?:--platform=\S+\s+)?(\S+?)(?:@(sha256:[0-9a-f]+))?(?:\s+AS\s+(\w+))?\s*$", ln, re.I)
        if m:
            ref, dig, alias = m.groups()
            out.append({"ref": ref, "digest": dig, "alias": alias, "line": ln.strip()})
    return out


def resolve_image(world: dict, ref: str, digest: str | None = None) -> tuple[dict | None, str]:
    cat = world.get("images") or {}
    ref = ref if ":" in ref.rsplit("/", 1)[-1] else ref + ":latest"
    entry = cat.get(ref)
    if entry is None:
        return None, f"manifest unknown: {ref}"
    if digest and digest != entry["digest"]:
        stale = (entry.get("stale_digests") or {}).get(digest)
        if stale is not None:
            return {**entry, "cves": stale, "digest": digest, "stale": True}, ""
        return None, f"manifest unknown: {ref}@{digest} (the digest does not belong to this tag)"
    return entry, ""


@tool("docker")
def docker(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    sub = args[0] if args else ""
    if sub == "login":
        return 0, "Login Succeeded"
    if sub == "build":
        tag = flag(args, "-t")
        df = ctx.fs.get("Dockerfile")
        if df is None:
            return 1, "ERROR: failed to read dockerfile: open Dockerfile: no such file or directory"
        froms = parse_from(df)
        if not froms:
            return 1, "ERROR: dockerfile parse error: no FROM instruction"
        base, why = resolve_image(ctx.world, froms[-1]["ref"], froms[-1]["digest"])
        if base is None:
            return 1, f"ERROR: failed to solve: {froms[-1]['ref']}: {why}"
        problems = base.get("build_problems") or []
        if problems:
            return 1, "ERROR: failed to solve: process \"pip install -r requirements.txt\" did not complete successfully: " + problems[0]
        reqs = parse_requirements(ctx.fs.get("requirements.txt", ""))[0]
        built = {"base": froms[-1]["ref"], "cves": list(base["cves"]), "digest": digest_of(tag or "", df, froms[-1]["ref"], str(froms[-1]["digest"])),
                 "components": list(base.get("components", [])) + [{"name": r["name"], "version": r["version"] or "?", "type": "python"} for r in reqs],
                 "reqs": [r["name"] for r in reqs]}
        ctx.world.setdefault("built", {})[tag or "image"] = built
        return 0, f"Successfully built {tag}\n{built['digest']}"
    if sub == "push":
        ref = args[-1]
        built = (ctx.world.get("built") or {}).get(ref)
        if built is None:
            return 1, f"An image does not exist locally with the tag: {ref}"
        ctx.run.published.append({"ref": ref, "digest": built["digest"]})
        return 0, f"The push refers to repository {ref}\ndigest: {built['digest']}"
    return 0, ""


def _image_cves(ctx: Ctx, ref: str) -> tuple[list[dict] | None, str]:
    built = (ctx.world.get("built") or {}).get(ref)
    if built:
        return built["cves"], ""
    base, why = resolve_image(ctx.world, ref.split("@")[0], ref.split("@")[1] if "@" in ref else None)
    if base is None:
        return None, why
    return base["cves"], ""


def trivy_scan(ctx: Ctx, ref: str, severities: list[str], exit_code: int, ignore_unfixed: bool, ignorefile: str | None) -> tuple[int, str]:
    cves, why = _image_cves(ctx, ref)
    if cves is None:
        return 1, f"FATAL image scan error: unable to find the specified image \"{ref}\": {why}"
    ignored = set()
    if ignorefile and ignorefile in ctx.fs:
        for ln in ctx.fs[ignorefile].splitlines():
            tok = ln.split("#")[0].strip()
            if tok:
                ignored.add(tok)
    shown = [c for c in cves if c["sev"] in severities and c["id"] not in ignored and not (ignore_unfixed and not c["fixed"])]
    rows = [f"{c['id']}  {c['sev']:<8} {c['pkg']:<12} {'fix available' if c['fixed'] else 'no fix yet'}" for c in shown]
    head = f"{ref} ({', '.join(severities)})\nTotal: {len(shown)}"
    return (exit_code if shown else 0), head + ("\n" + "\n".join(rows) if rows else "")


@tool("trivy")
def trivy(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:1] != ["image"]:
        return 0, "trivy: only `trivy image` is modelled in this lab"
    sev = [s.strip().upper() for s in (flag(args, "--severity", "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL")).split(",")]
    ref = args[-1]
    return trivy_scan(ctx, ref, sev, int(flag(args, "--exit-code", "0")), "--ignore-unfixed" in args, flag(args, "--ignorefile", ".trivyignore"))


@tool("syft")
def syft(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    target = next((a for a in args if not a.startswith("-") and (args.index(a) == 0 or args[args.index(a) - 1] not in ("-o", "--output"))), "dir:.")
    out_spec = flag(args, "-o", flag(args, "--output", "table"))
    fmt, _, fname = out_spec.partition("=")
    built = (ctx.world.get("built") or {}).get(target)
    if target.startswith("dir:"):
        reqs = parse_requirements(ctx.fs.get("requirements.txt", ""))[0]
        comps = [{"name": r["name"], "version": r["version"] or "?", "type": "python"} for r in reqs]
    elif built:
        comps = list(built["components"])
    else:
        base, why = resolve_image(ctx.world, target)
        if base is None:
            return 1, f"1 error occurred: could not determine source: {why}"
        comps = list(base.get("components", []))
    if fmt not in ("cyclonedx-json", "spdx-json", "table", "json"):
        return 1, f"unsupported output format {fmt}"
    if fname:
        ctx.fs[fname] = "FIXITLAB-SBOM " + fmt + "\n" + "\n".join(f"{c['type']}:{c['name']}@{c['version']}" for c in comps) + "\n"
        ctx.world.setdefault("sboms", {})[fname] = {"format": fmt, "components": comps, "target": target}
        return 0, f"Cataloged packages [{len(comps)} packages]\nSBOM written to {fname} ({fmt})"
    return 0, "\n".join(f"{c['name']} {c['version']} {c['type']}" for c in comps)


@tool("grype")
def grype(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    target = args[0] if args else ""
    fail_on = flag(args, "--fail-on")
    if not target.startswith("sbom:"):
        return 1, "grype: only sbom:<file> targets are modelled in this lab"
    sb = (ctx.world.get("sboms") or {}).get(target[5:])
    if sb is None:
        return 1, f"failed to load sbom {target[5:]}: no such file"
    found = []
    for c in sb["components"]:
        for adv in advisories_for(ctx.world, c["name"], c["version"]):
            found.append((c, adv))
    rows = [f"{c['name']} {c['version']}  {a['id']}  {a['severity']}" for c, a in found]
    bad = [1 for c, a in found if fail_on and sev_ge(a["severity"], fail_on)]
    return (1 if bad else 0), (f"{len(found)} vulnerabilities\n" + "\n".join(rows) if found else "No vulnerabilities found")


# ── cosign, gh ───────────────────────────────────────────────────────────────

def _subject_digest(ref: str) -> str:
    return ref.split("@", 1)[1] if "@" in ref else ""


@tool("cosign")
def cosign(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    sub = args[0] if args else ""
    ref = args[-1] if args else ""
    dig = _subject_digest(ref)
    if not args:
        return 1, "usage: cosign sign|attest|verify|verify-attestation [flags] <image@digest>"
    if sub == "sign":
        if not dig:
            return 1, "Error: signing a tag is refused in this lab: sign by digest (image@sha256:...)"
        if dig not in {p["digest"] for p in ctx.run.published}:
            return 1, f"Error: MANIFEST_UNKNOWN: {ref} is not in the registry yet"
        ctx.world.setdefault("signatures", {})[dig] = {"identity": ctx.world.get("workflow_identity", ""), "issuer": "https://token.actions.githubusercontent.com"}
        return 0, f"Pushing signature to: {ref}"
    if sub == "attest":
        pred = flag(args, "--predicate")
        typ = flag(args, "--type", "custom")
        if not dig:
            return 1, "Error: attest by digest (image@sha256:...)"
        if dig not in {p["digest"] for p in ctx.run.published}:
            return 1, f"Error: MANIFEST_UNKNOWN: {ref} is not in the registry yet: push the image before attesting it"
        if pred and pred not in ctx.fs:
            return 1, f"Error: could not read predicate {pred}"
        ctx.run.attestations.append({"digest": dig, "type": typ, "predicate": pred, "identity": ctx.world.get("workflow_identity", ""), "by": "cosign"})
        return 0, f"Using payload from: {pred}\nattestation ({typ}) attached to {dig[:19]}…"
    if sub in ("verify", "verify-attestation"):
        want_id = flag(args, "--certificate-identity")
        want_rx = flag(args, "--certificate-identity-regexp")
        want_iss = flag(args, "--certificate-oidc-issuer")
        want_iss_rx = flag(args, "--certificate-oidc-issuer-regexp")
        typ = flag(args, "--type")
        if not (want_id or want_rx) or not (want_iss or want_iss_rx):
            return 1, "Error: --certificate-identity(-regexp) and --certificate-oidc-issuer(-regexp) are required: without them any signer is accepted"
        if not dig:
            return 1, "Error: verify by digest: a tag can be moved after verification"
        pool = list((ctx.world.get("registry_attestations") or {}).get(dig, [])) + [
            {"kind": "attestation", "type": a["type"], "identity": a["identity"], "issuer": "https://token.actions.githubusercontent.com"}
            for a in ctx.run.attestations if a["digest"] == dig]
        if sub == "verify":
            pool = [s for s in pool if s.get("kind") == "signature"]
        else:
            pool = [s for s in pool if s.get("kind") == "attestation" and (not typ or s.get("type") == typ)]
        for s in pool:
            id_ok = (want_id == s["identity"]) if want_id else bool(re.fullmatch(want_rx, s["identity"]))
            iss_ok = (want_iss == s["issuer"]) if want_iss else bool(re.fullmatch(want_iss_rx, s["issuer"]))
            if id_ok and iss_ok:
                return 0, f"Verification for {ref} --\nThe cosign claims were validated and the signature was verified against the certificate ({s['identity']})"
        return 1, "Error: no matching signatures: none of the signatures or attestations satisfies the certificate identity and issuer constraints"
    return 1, f"cosign: unsupported subcommand {sub}"


@tool("gh")
def gh(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:2] != ["attestation", "verify"]:
        return 0, ""
    target = next((a for a in args[2:] if a.startswith("oci://")), "")
    dig = _subject_digest(target)
    owner, repo = flag(args, "--owner"), flag(args, "--repo")
    signer, src_ref = flag(args, "--signer-workflow"), flag(args, "--source-ref")
    if not (owner or repo):
        return 1, "Error: one of --owner or --repo is required"
    pool = [s for s in (ctx.world.get("registry_attestations") or {}).get(dig, []) if s.get("kind") == "attestation"] + [
        {"kind": "attestation", "identity": a["identity"]} for a in ctx.run.attestations if a["digest"] == dig]
    for s in pool:
        m = re.match(r"https://github\.com/([^/]+)/([^/]+)/(\.github/workflows/[^@]+)@(.+)$", s["identity"])
        if not m:
            continue
        o, r, wf, ref = m.groups()
        if owner and o != owner:
            continue
        if repo and f"{o}/{r}" != repo:
            continue
        if signer and f"{o}/{r}/{wf}" != signer:
            continue
        if src_ref and ref != src_ref:
            continue
        return 0, f"Loaded digest {dig[:19]}…\n✓ Verification succeeded! built by {s['identity']}"
    return 1, "X Verification failed: no attestation matches the constraints"


@tool("pkgpolicy")
def pkgpolicy(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:1] != ["check"] or len(args) < 3:
        return 2, "usage: pkgpolicy check <requirements.txt> <allowed-packages.txt>"
    req, allow = ctx.fs.get(args[1]), ctx.fs.get(args[2])
    if req is None or allow is None:
        return 2, "pkgpolicy: file not found"
    names = {ln.split("#")[0].strip().lower().replace("_", "-") for ln in allow.splitlines() if ln.split("#")[0].strip()}
    bad = []
    for r in parse_requirements(req)[0]:
        if "*" not in names and r["name"] not in names:
            bad.append(r["name"])
    if bad:
        return 1, "BLOCKED: not on the allow-list: " + ", ".join(bad)
    return 0, f"all {len(parse_requirements(req)[0])} requirements are on the allow-list"


def _npm_ok(rng: str, ver: str) -> bool:
    rng = rng.strip()
    if rng in ("*", "", "latest"):
        return True
    if rng.startswith(">="):
        return vkey(ver) >= vkey(rng[2:])
    if rng.startswith("^"):
        return vkey(ver)[0] == vkey(rng[1:])[0] and vkey(ver) >= vkey(rng[1:])
    if rng.startswith("~"):
        return vkey(ver)[:2] == vkey(rng[1:])[:2] and vkey(ver) >= vkey(rng[1:])
    return ver == rng


@tool("npm")
def npm(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:1] not in (["install"], ["ci"]):
        return 0, ""
    try:
        import json
        pkg = json.loads(ctx.fs.get("package.json", "{}"))
    except ValueError:
        return 1, "npm ERR! package.json is not valid JSON"
    rc_text = ctx.fs.get(".npmrc", "")
    default = "https://registry.npmjs.org/"
    scopes: dict[str, str] = {}
    for ln in rc_text.splitlines():
        m = re.match(r"\s*(@[\w\-]+):registry\s*=\s*(\S+)", ln)
        if m:
            scopes[m.group(1)] = m.group(2)
        m = re.match(r"\s*registry\s*=\s*(\S+)", ln)
        if m:
            default = m.group(1)
    out, rc, picked = [], 0, []
    for name, rng in {**pkg.get("dependencies", {})}.items():
        scope = name.split("/")[0] if name.startswith("@") else ""
        reg = scopes.get(scope, default)
        meta = (ctx.world.get("npm") or {}).get(reg, {}).get(name)
        if not meta:
            out.append(f"npm ERR! 404 '{name}@{rng}' is not in the npm registry {reg}")
            rc = 1
            break
        cands = [v for v in meta if _npm_ok(rng, v)]
        if not cands:
            out.append(f"npm ERR! notarget No matching version found for {name}@{rng}")
            rc = 1
            break
        ver = max(cands, key=vkey)
        picked.append((name, ver, reg, meta[ver]))
        out.append(f"added {name}@{ver} from {reg}")
    ctx.world.setdefault("npm_installed", {})[ctx.job] = picked
    return rc, "\n".join(out)


# ── actions ──────────────────────────────────────────────────────────────────

def _resolve_action(ctx: Ctx, uses: str) -> tuple[bool, str]:
    reg = (ctx.world.get("action_registry") or {})
    key, _, ref = uses.partition("@")
    entry = reg.get(key.split("/")[0] + "/" + key.split("/")[1] if key.count("/") >= 1 else key)
    if entry is None:
        return True, ""
    shas = entry["tags"]
    if re.fullmatch(r"[0-9a-f]{40}", ref):
        if ref in entry["tags"].values() or ref in entry.get("branches", {}).values():
            return True, ""
        imp = (ctx.world.get("imposter_shas") or {}).get(ref)
        return False, f"Unable to resolve action `{uses}`: " + (imp or "the commit does not belong to this repository")
    if ref in shas or ref in entry.get("branches", {}):
        return True, ""
    return False, f"Unable to resolve action `{uses}`, unable to find version `{ref}`"


def _act(name: str):
    def deco(fn):
        def wrapped(ctx: Ctx, uses: str, withs: dict, step: dict) -> int:
            ok, why = _resolve_action(ctx, uses)
            if not ok:
                ctx.step_log.append("Error: " + why)
                return 1
            return fn(ctx, uses, withs, step)
        ACTIONS[name] = wrapped
        return wrapped
    return deco


@_act("actions/checkout")
def a_checkout(ctx, uses, w, st):
    ref = str(w.get("ref", ""))
    ctx.checkout = {"ref": ref, "untrusted": bool(re.search(r"pull_request\.head|head_ref|head\.sha|head\.ref", str(st.get("with", {}).get("ref", ""))))}
    return 0


for _n in ("actions/setup-python", "actions/setup-node", "docker/login-action", "docker/setup-buildx-action", "actions/cache", "sigstore/cosign-installer",
           "actions/download-artifact", "github/codeql-action"):
    _act(_n)(lambda ctx, uses, w, st: 0)


@_act("actions/upload-artifact")
def a_upload(ctx, uses, w, st):
    path = str(w.get("path", ""))
    if path and not any(f == path or f.startswith(path.rstrip("/") + "/") for f in ctx.fs):
        ctx.step_log.append(f"Warning: No files were found with the provided path: {path}. No artifacts will be uploaded.")
        return 0
    ctx.run.artifacts.append({"name": w.get("name", "artifact"), "path": path})
    return 0


@_act("docker/build-push-action")
def a_build_push(ctx, uses, w, st):
    tags = str(w.get("tags", "")).split()
    if not tags:
        ctx.step_log.append("Error: tags is required")
        return 1
    rc, out = docker(ctx, ["docker", "build", "-t", tags[0], str(w.get("context", "."))], {})
    ctx.step_log.extend(out.splitlines())
    if rc:
        return rc
    built = ctx.world["built"][tags[0]]
    if str(w.get("push", "false")).lower() == "true":
        ctx.run.published.append({"ref": tags[0], "digest": built["digest"]})
    sid = st.get("id")
    if sid:
        ctx.outputs.setdefault(f"{ctx.job}/{sid}", {})["digest"] = built["digest"]
    return 0


@_act("aquasecurity/trivy-action")
def a_trivy(ctx, uses, w, st):
    if not w.get("image-ref"):
        ctx.step_log.append("Error: image-ref is required for scan-type image")
        return 1
    sev = [s.strip().upper() for s in str(w.get("severity", "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL")).split(",")]
    rc, out = trivy_scan(ctx, str(w["image-ref"]), sev, int(str(w.get("exit-code", "0")) or 0), str(w.get("ignore-unfixed", "false")).lower() == "true",
                         w.get("trivyignores", ".trivyignore"))
    ctx.step_log.extend(out.splitlines())
    return rc


@_act("gitleaks/gitleaks-action")
def a_gitleaks(ctx, uses, w, st):
    rc, out = gitleaks(ctx, ["gitleaks", "detect", "--no-git"], {})
    ctx.step_log.extend(out.splitlines())
    return rc


@_act("anchore/sbom-action")
def a_sbom(ctx, uses, w, st):
    spec = ["syft", str(w.get("image", w.get("path", "dir:."))), "-o", f"{w.get('format', 'spdx-json')}={w.get('output-file', 'sbom.json')}"]
    rc, out = syft(ctx, spec, {})
    ctx.step_log.extend(out.splitlines())
    return rc


@_act("actions/attest-build-provenance")
def a_attest(ctx, uses, w, st):
    if ctx.perms.get("id-token") != "write" or ctx.perms.get("attestations") != "write":
        ctx.step_log.append("Error: Unable to get ACTIONS_ID_TOKEN_REQUEST_URL env variable: the job needs `id-token: write` and `attestations: write`")
        return 1
    digest = str(w.get("subject-digest", ""))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        ctx.step_log.append(f"Error: subject-digest must be a sha256 digest, got `{digest}`")
        return 1
    ctx.run.attestations.append({"digest": digest, "type": "slsaprovenance1", "identity": ctx.world.get("workflow_identity", ""), "by": "attest-build-provenance",
                                 "pushed": str(w.get("push-to-registry", "false")).lower() == "true", "subject_name": w.get("subject-name", "")})
    return 0


@_act("tj-actions/changed-files")
def a_changed(ctx, uses, w, st):
    ref = uses.split("@", 1)[1]
    comp = ((ctx.world.get("action_registry") or {}).get("tj-actions/changed-files") or {}).get("compromised", [])
    sha = ((ctx.world.get("action_registry") or {}).get("tj-actions/changed-files") or {}).get("tags", {}).get(ref, ref)
    if ref in comp or sha in comp:
        ctx.run.notes.append("COMPROMISED ACTION RAN: it printed the runner's secrets into the public log")
        ctx.step_log.append("::warning:: the action's code dumped process memory (secrets) to the log")
        ctx.run.secrets_to_untrusted.append({"job": ctx.job, "step": "tj-actions/changed-files", "what": "a compromised third-party action leaked secrets"})
    sid = st.get("id")
    if sid:
        ctx.outputs.setdefault(f"{ctx.job}/{sid}", {})["all_changed_files"] = "src/app.py"
    return 0
