"""trivy, syft, grype, cosign, gitleaks and conftest over a small synthetic registry plus the files in the lab filesystem.

Image contents, CVE ids and digests are invented; signatures and attestations made in the session are remembered, so verify
succeeds only for what was really signed with the matching key.
"""
from __future__ import annotations

import hashlib
import json
import re

from .tech_cli import CmdOut, Usage, flags, store, unknown

SEVERITIES = ["UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
REGISTRY_KEY = "release-team"

_OS = [("libc6", "2.36-9", "deb"), ("openssl", "3.0.11-1", "deb"), ("zlib1g", "1.2.13", "deb")]


def _cve(n: int, sev: str, pkg: str, installed: str, fixed: str, title: str) -> dict:
    return {"id": f"CVE-2026-{n}", "sev": sev, "pkg": pkg, "installed": installed, "fixed": fixed, "title": title}


IMAGES = {
    "billing:2.1": {"base": "debian 12.5", "pkgs": [("flask", "3.0.3", "python"), ("requests", "2.31.0", "python")],
                    "cves": [_cve(1101, "LOW", "tzdata", "2024a", "", "stale zone data")], "secrets": [], "signed": REGISTRY_KEY},
    "checkout:1.8": {"base": "debian 12.1", "pkgs": [("express", "4.17.1", "npm"), ("lodash", "4.17.19", "npm")],
                     "cves": [_cve(2001, "CRITICAL", "openssl", "3.0.11-1", "3.0.13-1", "openssl: buffer overflow in certificate parsing"),
                              _cve(2002, "HIGH", "lodash", "4.17.19", "4.17.21", "lodash: command injection via template"),
                              _cve(2003, "MEDIUM", "zlib1g", "1.2.13", "", "zlib: integer overflow")], "secrets": []},
    "analytics:3.0": {"base": "debian 12.5", "pkgs": [("pandas", "2.2.2", "python")], "cves": [], "secrets": [], "signed": "unknown-builder"},
    "gateway:4.2": {"base": "alpine 3.20", "pkgs": [("envoy", "1.30.1", "binary")], "cves": [], "secrets": [], "signed": REGISTRY_KEY,
                    "attest": [{"type": "slsaprovenance", "key": REGISTRY_KEY, "predicate": {"builder": {"id": "https://ci.acme.test/builder"}}}]},
    "reporting:5.4": {"base": "debian 12.5", "pkgs": [("jinja2", "3.1.2", "python")],
                      "cves": [_cve(3001, "HIGH", "jinja2", "3.1.2", "3.1.4", "jinja2: sandbox escape")],
                      "secrets": [{"rule": "aws-access-key-id", "sev": "CRITICAL", "path": "/app/.env", "line": 3, "match": "AKIA****************"}]},
    "nginx:1.25": {"base": "debian 12.2", "pkgs": [("nginx", "1.25.0", "deb")],
                   "cves": [_cve(4001, "HIGH", "nginx", "1.25.0", "1.25.4", "nginx: HTTP/3 memory disclosure")], "secrets": []},
}


def _ref(ref: str) -> str:
    name = ref.split("@")[0]
    for prefix in ("docker.io/library/", "registry.acme.test/shop/", "registry.acme.test/"):
        name = name.removeprefix(prefix)
    return name if ":" in name else name + ":latest"


def _digest(ref: str) -> str:
    return "sha256:" + hashlib.sha256(_ref(ref).encode()).hexdigest()


def _image(ref: str, tool: str) -> dict:
    img = IMAGES.get(_ref(ref))
    if img is None:
        raise Usage(f"FATAL\t{tool}: unable to find the specified image \"{ref}\": MANIFEST_UNKNOWN: manifest unknown\n"
                    f"(images in this lab: {', '.join(sorted(IMAGES))})")
    return img


def _walk(shell, root: str) -> list[tuple[str, str]]:
    base = shell.state.resolve_path(root)
    if shell.state.read_file(base) is not None:
        return [(root, shell.state.read_file(base) or "")]
    if not shell.state.is_dir(base):
        raise Usage(f"FATAL\tstat {root}: no such file or directory")
    prefix = base.rstrip("/") + "/"
    out = []
    for path, node in sorted(shell.state.vfs.items()):
        if path.startswith(prefix) and isinstance(node, dict) and node.get("content"):
            out.append((path[len(prefix):], node["content"]))
    return out[:500]


def _components(shell, target: str) -> tuple[str, list]:
    if target.startswith("dir:") or target == ".":
        comps = []
        for path, text in _walk(shell, target.removeprefix("dir:") or "."):
            if path.rsplit("/", 1)[-1] == "requirements.txt":
                comps += [(m[1], m[2], "python") for m in re.finditer(r"(?m)^([A-Za-z0-9_.-]+)==([\w.]+)", text)]
            elif path.rsplit("/", 1)[-1] == "package.json":
                try:
                    comps += [(k, v.lstrip("^~"), "npm") for k, v in (json.loads(text).get("dependencies") or {}).items()]
                except (ValueError, AttributeError):
                    pass
        return target, comps
    img = _image(target, "syft")
    return _ref(target), _OS + img["pkgs"]


def _emit(shell, text: str, path: str | None) -> str:
    if not path:
        return text
    shell.state.write_file(path, text + "\n")
    return ""


def _trivy_table(title: str, rows: list[dict]) -> str:
    count = {s: sum(1 for r in rows if r["sev"] == s) for s in SEVERITIES}
    head = f"{title}\n{'=' * len(title)}\nTotal: {len(rows)} (" + ", ".join(f"{s}: {count[s]}" for s in SEVERITIES) + ")\n"
    if not rows:
        return head
    head += f"\n{'Library':<14}{'Vulnerability':<16}{'Severity':<10}{'Installed':<12}{'Fixed':<12}Title"
    return head + "".join(f"\n{r['pkg']:<14}{r['id']:<16}{r['sev']:<10}{r['installed']:<12}{r['fixed']:<12}{r['title']}" for r in rows)


def trivy(shell, argv):
    args = argv[1:]
    if args[:1] in (["--version"], ["version"], ["-v"]):
        return "Version: 0.54.1"
    if not args or args[0] in ("-h", "--help", "help"):
        return "Usage:\n  trivy [global flags] command [flags] target\n\nCommands: image, filesystem (fs), config, version"
    sub = {"i": "image", "filesystem": "fs"}.get(args[0], args[0])
    if sub not in ("image", "fs", "config"):
        raise unknown("trivy", sub)
    opts, pos = flags(args[1:], ("--severity", "-s", "--exit-code", "--scanners", "--format", "-f", "--output", "-o", "--ignorefile"),
                      ("--ignore-unfixed", "--list-all-pkgs", "--quiet", "-q", "--no-progress"), f"trivy {sub}")
    if len(pos) != 1:
        raise Usage(f"FATAL\trequires 1 argument (got {len(pos)}): trivy {sub} [flags] TARGET")
    target = pos[0]
    sev = [s.strip().upper() for s in (opts.get("--severity") or opts.get("-s") or ",".join(SEVERITIES)).split(",")]
    bad = [s for s in sev if s not in SEVERITIES]
    if bad:
        raise Usage(f"FATAL\tunknown severity: {bad[0]}")
    try:
        code = int(opts.get("--exit-code", 0))
    except ValueError:
        raise Usage("FATAL\t--exit-code must be an integer") from None
    fmt = opts.get("--format") or opts.get("-f") or "table"
    # Like trivy, a CycloneDX report is an SBOM: vulnerabilities are added only when the scanner is asked for.
    default = "misconfig" if sub == "config" else "" if fmt == "cyclonedx" else "vuln,secret"
    scanners = (opts.get("--scanners") or default).split(",")
    if fmt not in ("table", "json", "cyclonedx"):
        raise Usage(f"FATAL\tunsupported format: {fmt}")
    ignored = set()
    ignore_text = shell.state.read_file(shell.state.resolve_path(opts.get("--ignorefile", ".trivyignore")))
    if ignore_text:
        ignored = {ln.split("#")[0].strip() for ln in ignore_text.splitlines()} - {""}
    vulns, secrets, misconf, pkgs = [], [], [], []
    title = target
    if sub == "image":
        img = _image(target, "image scan error")
        title = f"{target} ({img['base']})"
        if "vuln" in scanners:
            vulns = img["cves"]
        if "secret" in scanners:
            secrets = img["secrets"]
        pkgs = _OS + img["pkgs"]
    elif sub == "fs":
        from apps.vmware_sim.secops_git import scan_text
        for path, text in _walk(shell, target):
            if "secret" in scanners:
                secrets += [{"rule": f["rule"], "sev": "CRITICAL", "path": path, "line": f["line"], "match": f["secret"][:4] + "*" * 12}
                            for f in scan_text(path, text)]
        pkgs = _components(shell, "dir:" + target)[1]
    else:
        for path, text in _walk(shell, target):
            name = path.rsplit("/", 1)[-1]
            if name.startswith("Dockerfile") or name.endswith(".dockerfile"):
                if not re.search(r"(?m)^USER\s+(?!root\b|0\b)\S+", text):
                    misconf.append({"id": "DS002", "sev": "HIGH", "path": path, "title": "Image user should not be 'root'"})
                if re.search(r"(?m)^FROM\s+\S+:latest\b", text):
                    misconf.append({"id": "DS001", "sev": "MEDIUM", "path": path, "title": "':latest' tag used"})
            elif name.endswith((".yaml", ".yml")) and "kind:" in text and re.search(r"privileged:\s*true", text):
                misconf.append({"id": "KSV017", "sev": "HIGH", "path": path, "title": "Privileged container"})
    vulns = [v for v in vulns if v["sev"] in sev and v["id"] not in ignored and not (opts.get("--ignore-unfixed") and not v["fixed"])]
    secrets = [s for s in secrets if s["sev"] in sev and s["rule"] not in ignored]
    misconf = [m for m in misconf if m["sev"] in sev and m["id"] not in ignored]
    if fmt == "cyclonedx":
        out = json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.6", "metadata": {"component": {"name": target}},
                          "components": [{"type": "library", "name": n, "version": v, "purl": f"pkg:{t}/{n}@{v}"} for n, v, t in pkgs],
                          "vulnerabilities": [{"id": v["id"], "ratings": [{"severity": v["sev"].lower()}],
                                               "affects": [{"ref": f"{v['pkg']}@{v['installed']}"}]} for v in vulns]}, indent=2)
    elif fmt == "json":
        out = json.dumps({"ArtifactName": target, "Results": [{"Target": title, "Vulnerabilities": vulns, "Secrets": secrets,
                                                              "Misconfigurations": misconf}]}, indent=2)
    else:
        blocks = []
        if "vuln" in scanners and sub != "config":
            blocks.append(_trivy_table(title, vulns))
        if secrets:
            blocks.append(f"{target} (secrets)\nTotal: {len(secrets)}\n" + "\n".join(
                f"{s['sev']}: {s['rule']}  {s['path']}:{s['line']}  {s['match']}" for s in secrets))
        elif scanners == ["secret"]:
            blocks.append(f"{target} (secrets)\nTotal: 0")
        if sub == "config":
            blocks.append(f"{target} (misconfigurations)\nTotal: {len(misconf)}" + "".join(
                f"\n{m['sev']}: {m['id']} {m['path']}: {m['title']}" for m in misconf))
        if opts.get("--list-all-pkgs"):
            blocks.append("Packages:\n" + "\n".join(f"  {n} {v} ({t})" for n, v, t in pkgs))
        out = "\n\n".join(blocks)
    out = _emit(shell, out, opts.get("--output") or opts.get("-o"))
    return CmdOut(out, code if (vulns or secrets or misconf) else 0)


def syft(shell, argv):
    args = argv[1:]
    if args[:1] in (["version"], ["--version"]):
        return "syft 1.11.0"
    if args[:1] in (["scan"], ["packages"]):
        args = args[1:]
    opts, pos = flags(args, ("-o", "--output", "--file"), ("-q", "--quiet"), "syft")
    if len(pos) != 1:
        raise Usage("an image/directory argument is required: syft <image|dir:PATH> [-o FORMAT[=FILE]]")
    name, comps = _components(shell, pos[0])
    fmt, _, path = (opts.get("-o") or opts.get("--output") or "syft-table").partition("=")
    path = path or opts.get("--file")
    if fmt == "cyclonedx-json":
        text = json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "metadata": {"component": {"name": name}},
                           "components": [{"type": "library", "name": n, "version": v, "purl": f"pkg:{t}/{n}@{v}"} for n, v, t in comps]}, indent=2)
    elif fmt == "spdx-json":
        text = json.dumps({"spdxVersion": "SPDX-2.3", "name": name,
                           "packages": [{"name": n, "versionInfo": v} for n, v, t in comps]}, indent=2)
    elif fmt in ("syft-table", "table"):
        text = f"{'NAME':<16}{'VERSION':<14}TYPE" + "".join(f"\n{n:<16}{v:<14}{t}" for n, v, t in comps)
    else:
        raise Usage(f"unsupported output format '{fmt}', supported formats are: cyclonedx-json, spdx-json, syft-table")
    return _emit(shell, text, path)


def grype(shell, argv):
    args = argv[1:]
    if args[:1] in (["version"], ["--version"]):
        return "grype 0.79.0"
    opts, pos = flags(args, ("--fail-on", "-f", "-o", "--output"), ("--only-fixed", "-q", "--quiet"), "grype")
    if len(pos) != 1:
        raise Usage("an image/directory argument is required: grype <image|sbom:FILE|dir:PATH>")
    target = pos[0]
    if target.startswith("sbom:"):
        text = shell.state.read_file(shell.state.resolve_path(target[5:]))
        if text is None:
            raise Usage(f"failed to load sbom: open {target[5:]}: no such file or directory")
        try:
            doc = json.loads(text)
            comps = [(c["name"], c.get("version") or c.get("versionInfo", "")) for c in (doc.get("components") or doc.get("packages") or [])]
        except (ValueError, KeyError, AttributeError):
            raise Usage(f"failed to load sbom {target[5:]}: unable to identify the SBOM format") from None
    elif target.startswith("dir:") or target == ".":
        comps = [(n, v) for n, v, _ in _components(shell, target)[1]]
    else:
        _image(target, "grype")
        comps = [(n, v) for n, v, _ in _components(shell, target)[1]]
    every = {(c["pkg"], c["installed"]): c for img in IMAGES.values() for c in img["cves"]}
    found = [every[k] for k in comps if k in every]
    if opts.get("--only-fixed"):
        found = [c for c in found if c["fixed"]]
    fmt = opts.get("-o") or opts.get("--output") or "table"
    if fmt == "json":
        out = json.dumps({"matches": [{"vulnerability": {"id": c["id"], "severity": c["sev"].title()},
                                       "artifact": {"name": c["pkg"], "version": c["installed"]}} for c in found]}, indent=2)
    elif not found:
        out = "No vulnerabilities found"
    else:
        out = f"{'NAME':<14}{'INSTALLED':<12}{'FIXED-IN':<12}{'VULNERABILITY':<16}SEVERITY" + "".join(
            f"\n{c['pkg']:<14}{c['installed']:<12}{c['fixed']:<12}{c['id']:<16}{c['sev'].title()}" for c in found)
    gate = (opts.get("--fail-on") or opts.get("-f") or "").upper()
    if gate and gate not in SEVERITIES:
        raise Usage(f"bad --fail-on severity value '{gate.lower()}'")
    failed = gate and any(SEVERITIES.index(c["sev"]) >= SEVERITIES.index(gate) for c in found)
    if failed:
        out += "\n1 error occurred:\n\t* discovered vulnerabilities at or above the severity threshold"
    return CmdOut(out, 2 if failed else 0)


# ── cosign ───────────────────────────────────────────────────────────────────

def _signatures(shell) -> dict:
    def seed():
        return {ref: {"sigs": [img["signed"]] if img.get("signed") else [], "atts": list(img.get("attest", [])), "sbom": None}
                for ref, img in IMAGES.items()}
    return store(shell, "cosign", seed)


def _key(shell, path: str, kind: str) -> str:
    """The identity inside a key file written by generate-key-pair (or seeded by the lab)."""
    text = shell.state.read_file(shell.state.resolve_path(path))
    if text is None and path.rsplit("/", 1)[-1] == "cosign.pub" and path.startswith("/supplychain/"):
        return REGISTRY_KEY
    if text is None:
        raise Usage(f"Error: loading {kind} key: open {path}: no such file or directory")
    m = re.search(rf"-----BEGIN (?:ENCRYPTED SIGSTORE )?{kind.upper()}[A-Z ]*-----\n(\S+)\n", text)
    if not m:
        raise Usage(f"Error: loading {kind} key: {path}: not a PEM {kind} key")
    return m[1]


def cosign(shell, argv):
    args = argv[1:]
    sub = args[0] if args else ""
    if sub in ("version", "--version"):
        return "GitVersion:    v2.4.0"
    if sub in ("", "-h", "--help", "help"):
        return "Usage:\n  cosign [command]\n\nCommands: generate-key-pair, sign, verify, attest, verify-attestation, tree, download, version"
    if sub == "generate-key-pair":
        flags(args[1:], (), (), "cosign generate-key-pair")
        serial = store(shell, "cosign_serial", {"n": 0})
        serial["n"] += 1
        ident = hashlib.sha256(f"{shell.state.hostname}:{serial['n']}".encode()).hexdigest()[:40]
        shell.state.write_file(shell.state.resolve_path("cosign.key"), f"-----BEGIN ENCRYPTED SIGSTORE PRIVATE KEY-----\n{ident}\n-----END ENCRYPTED SIGSTORE PRIVATE KEY-----\n")
        shell.state.write_file(shell.state.resolve_path("cosign.pub"), f"-----BEGIN PUBLIC KEY-----\n{ident}\n-----END PUBLIC KEY-----\n")
        return "Private key written to cosign.key\nPublic key written to cosign.pub"
    if sub not in ("sign", "verify", "attest", "verify-attestation", "tree", "download"):
        raise unknown("cosign", sub)
    what = ""
    rest = args[1:]
    if sub == "download":
        what, rest = (rest[0] if rest else ""), rest[1:]
        if what not in ("sbom", "attestation", "signature"):
            raise unknown("cosign download", what)
    opts, pos = flags(rest, ("--key", "--type", "--predicate", "--certificate-identity", "--certificate-identity-regexp",
                             "--certificate-oidc-issuer", "--certificate-oidc-issuer-regexp"),
                      ("--yes", "-y", "--insecure-ignore-tlog", "--allow-insecure-registry"), f"cosign {sub}")
    if len(pos) != 1:
        raise Usage(f"Error: cosign {sub} needs exactly one image reference")
    ref = pos[0]
    if _ref(ref) not in IMAGES:
        raise Usage(f"Error: {sub}: MANIFEST_UNKNOWN: manifest unknown; map[Name:{ref}]")
    rec = _signatures(shell)[_ref(ref)]
    typ = opts.get("--type", "custom")
    if sub == "tree":
        lines = [f"📦 Supply Chain Security Related artifacts for an image: {ref}"]
        lines += [f"└── Signatures: {len(rec['sigs'])}"] if rec["sigs"] else []
        lines += [f"└── Attestations: {', '.join(a['type'] for a in rec['atts'])}"] if rec["atts"] else []
        return "\n".join(lines if len(lines) > 1 else lines + ["No Supply Chain Security Related Artifacts found for image"])
    if sub == "download":
        if what == "sbom":
            if not rec["sbom"]:
                raise Usage(f"Error: no SBOM found for {ref}")
            return rec["sbom"]
        if what == "signature":
            if not rec["sigs"]:
                raise Usage(f"Error: no signatures associated with {ref}")
            return "\n".join(json.dumps({"Base64Signature": hashlib.sha256((k + _digest(ref)).encode()).hexdigest()}) for k in rec["sigs"])
        if not rec["atts"]:
            raise Usage(f"Error: found no attestations for {ref}")
        return "\n".join(json.dumps({"payloadType": "application/vnd.in-toto+json", "predicateType": a["type"], "predicate": a["predicate"]})
                         for a in rec["atts"])
    if sub in ("sign", "attest"):
        if not opts.get("--key"):
            raise Usage("Error: signing: keyless signing needs a browser login, which this terminal does not have; pass --key cosign.key")
        ident = _key(shell, opts["--key"], "private")
        if sub == "sign":
            if ident not in rec["sigs"]:
                rec["sigs"].append(ident)
            return f"Pushing signature to: {ref.split('@')[0].rsplit(':', 1)[0]}"
        pred = opts.get("--predicate")
        if not pred:
            raise Usage('Error: required flag(s) "predicate" not set')
        text = shell.state.read_file(shell.state.resolve_path(pred))
        if text is None:
            raise Usage(f"Error: open {pred}: no such file or directory")
        try:
            doc = json.loads(text)
        except ValueError:
            doc = {"Data": text}
        rec["atts"].append({"type": typ, "key": ident, "predicate": doc})
        return f"Using payload from: {pred}"
    if opts.get("--key"):
        ident = _key(shell, opts["--key"], "public")
        ok = lambda k: k == ident  # noqa: E731
    elif (opts.get("--certificate-identity") or opts.get("--certificate-identity-regexp")) and (
            opts.get("--certificate-oidc-issuer") or opts.get("--certificate-oidc-issuer-regexp")):
        ok = lambda k: False  # noqa: E731  (this registry holds key signatures only)
    else:
        raise Usage("Error: --certificate-identity or --certificate-identity-regexp is required for verification in keyless mode (or pass --key)")
    if sub == "verify":
        if not rec["sigs"]:
            raise Usage(f"Error: no signatures found\nmain.go:69: error during command execution: no signatures found")
        if not any(ok(k) for k in rec["sigs"]):
            raise Usage("Error: no matching signatures: invalid signature when validating ASN.1 encoded signature")
        body = [{"critical": {"identity": {"docker-reference": ref}, "image": {"docker-manifest-digest": _digest(ref)}, "type": "cosign container image signature"}}]
        return (f"\nVerification for {ref} --\nThe following checks were performed on each of these signatures:\n"
                "  - The cosign claims were validated\n  - The signatures were verified against the specified public key\n\n" + json.dumps(body))
    matches = [a for a in rec["atts"] if a["type"] == typ and ok(a["key"])]
    if not matches:
        raise Usage(f"Error: no matching attestations: none of the attestations matched the predicate type: {typ}")
    return f"\nVerification for {ref} --\nThe cosign claims were validated\n" + "\n".join(json.dumps({"predicateType": a["type"], "predicate": a["predicate"]}) for a in matches)


def gitleaks(shell, argv):
    args = argv[1:]
    sub = args[0] if args else ""
    if sub == "version":
        return "8.18.4"
    if sub not in ("detect", "dir"):
        raise unknown("gitleaks", sub)
    opts, pos = flags(args[1:], ("--source", "-s", "--config", "-c", "--report-path", "-r", "--report-format", "-f", "--exit-code"),
                      ("--no-git", "--redact", "--verbose", "-v", "--no-banner"), f"gitleaks {sub}")
    root = (pos[0] if sub == "dir" and pos else opts.get("--source") or opts.get("-s") or ".")
    from apps.vmware_sim.secops_git import scan_text
    found = []
    for path, text in _walk(shell, root):
        if not path.startswith(".git/") and path != ".gitleaks.toml":
            found += scan_text(path, text)
    hide = (lambda s: "REDACTED") if opts.get("--redact") else (lambda s: s)
    out = [f"Finding:     {hide(f['secret'])}\nSecret:      {hide(f['secret'])}\nRuleID:      {f['rule']}\nFile:        {f['file']}\nLine:        {f['line']}\n" for f in found]
    out.append(f"WRN leaks found: {len(found)}" if found else "INF no leaks found")
    report = opts.get("--report-path") or opts.get("-r")
    if report:
        shell.state.write_file(shell.state.resolve_path(report), json.dumps(
            [{"RuleID": f["rule"], "File": f["file"], "StartLine": f["line"], "Secret": hide(f["secret"])} for f in found], indent=2) + "\n")
    return CmdOut("\n".join(out), int(opts.get("--exit-code", 1)) if found else 0)


from .tech_cli_conftest import conftest  # noqa: E402

COMMANDS = {"conftest": conftest, "trivy": trivy, "syft": syft, "grype": grype, "cosign": cosign, "gitleaks": gitleaks}
