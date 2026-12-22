"""A tiny git repository model plus a deterministic secret scanner (gitleaks-style rules) for the secrets-in-history lab.

The model keeps commits (oldest first) with full file snapshots, a local history, a remote ("origin") history and the set of
credentials the leaked secrets belong to. `filter_repo` follows git-filter-repo's observable behaviour: it refuses without
--force on a non-fresh clone, rewrites every commit (new SHAs), prunes commits that became empty, and removes the `origin`
remote. All data is synthetic and nothing leaves the process.
"""

from __future__ import annotations

import copy
import hashlib
import re

AWS_ID = "AKIAIOSFODNN7EXAMPLE"
AWS_SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
GH_PAT = "ghp_" + "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1eF3hJ5"
DB_PASSWORD = "Sup3rS3cretPw"
DB_URL = f"postgres://orders:{DB_PASSWORD}@db.internal:5432/orders"
assert len(AWS_ID) == 20 and len(AWS_SECRET) == 40 and len(GH_PAT) == 40

RULES = [
    ("aws-access-key-id", re.compile(r"\b(AKIA[0-9A-Z]{16})\b")),
    ("aws-secret-access-key", re.compile(r"(?i)aws_secret_access_key\s*[=:]\s*['\"]?([A-Za-z0-9/+=]{40})")),
    ("github-pat", re.compile(r"\b(ghp_[A-Za-z0-9]{36})\b")),
    ("database-url-password", re.compile(r"[a-z+]+://[^:\s/@]+:([^@\s'\"]{6,})@")),
    ("private-key", re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)")),
]
PLACEHOLDER = re.compile(r"(?i)(example|changeme|placeholder|\*\*\*|redacted|<[^>]+>|xxxx|\$\{[^}]+\}|\{\{[^}]+\}\})")


def sha(parts: list[str]) -> str:
    return hashlib.sha1("\0".join(parts).encode()).hexdigest()[:7]


def commit(parent: str | None, msg: str, files: dict) -> dict:
    body = [parent or "", msg] + [f"{p}={files[p]}" for p in sorted(files)]
    return {"sha": sha(body), "parent": parent, "msg": msg, "files": dict(files)}


def make_repo() -> dict:
    readme = "# orders\nSmall orders service.\n"
    main = "from app import settings\n\nprint('orders up', settings.DEBUG)\n"
    c1 = commit(None, "initial import", {
        "README.md": readme, "app/main.py": main,
        "app/settings.py": f'import os\n\nDEBUG = False\nDATABASE_URL = os.environ.get("DATABASE_URL", "{DB_URL}")\n'})
    c2 = commit(c1["sha"], "add S3 export job", {
        **c1["files"],
        "app/settings.py": c1["files"]["app/settings.py"] + f'AWS_ACCESS_KEY_ID = "{AWS_ID}"\nAWS_SECRET_ACCESS_KEY = "{AWS_SECRET}"\n',
        "app/export.py": "from app import settings\n\ndef export(rows):\n    return len(rows)\n"})
    c3 = commit(c2["sha"], "add local env file for convenience", {
        **c2["files"], ".env": f"DATABASE_URL={DB_URL}\nGITHUB_TOKEN={GH_PAT}\n"})
    c4 = commit(c3["sha"], "use the instance IAM role instead of access keys", {
        **c3["files"], "app/settings.py": c1["files"]["app/settings.py"]})
    c5 = commit(c4["sha"], "docs: usage", {**c4["files"], "README.md": readme + "\nRun: python -m app.main\n"})
    chain = [c1, c2, c3, c4, c5]
    return {"local": copy.deepcopy(chain), "remote": copy.deepcopy(chain), "remote_configured": True, "must_keep": [c["msg"] for c in (c1, c2, c4, c5)],
            "credentials": {
                "aws-key-1": {"label": "AWS access key " + AWS_ID, "status": "active", "secret": AWS_SECRET},
                "gh-pat-1": {"label": "GitHub personal access token ghp_…" + GH_PAT[-4:], "status": "active", "secret": GH_PAT},
                "db-password": {"label": "orders database password (user orders)", "status": "active", "secret": DB_PASSWORD}},
            "vault": {}, "fresh_clone": False}


def scan_text(path: str, text: str, allow_paths: list[str] | None = None, allow_regex: list[str] | None = None) -> list[dict]:
    if any(re.search(p, path) for p in (allow_paths or [])):
        return []
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        line = line[:4000]  # minified blobs: the rules are quadratic on very long lines, and real keys are short
        for rule, rx in RULES:
            for m in rx.finditer(line):
                secret = m.group(1)
                if any(re.search(r, secret) or re.search(r, line) for r in (allow_regex or [])):
                    continue
                if rule in ("database-url-password",) and PLACEHOLDER.search(secret):
                    continue
                out.append({"rule": rule, "file": path, "line": n, "secret": secret})
    return out


def redact(secret: str) -> str:
    return secret[:4] + "…" + "*" * 6


def scan_commits(commits: list[dict], allow_paths=None, allow_regex=None) -> list[dict]:
    found = []
    for c in commits:
        prev = {}
        idx = commits.index(c)
        if idx:
            prev = commits[idx - 1]["files"]
        for path, text in c["files"].items():
            if prev.get(path) == text:
                continue  # only what the commit introduced, like `gitleaks detect` over each diff
            for f in scan_text(path, text, allow_paths, allow_regex):
                found.append({**f, "commit": c["sha"], "msg": c["msg"]})
    return found


def rewrite(commits: list[dict], file_fn) -> list[dict]:
    """Rewrite history: file_fn(path, text) -> new text, or None to drop the file. Empty commits are pruned (filter-repo default)."""
    out: list[dict] = []
    parent: str | None = None
    prev_files: dict = {}
    for c in commits:
        files = {}
        for p, t in c["files"].items():
            nt = file_fn(p, t)
            if nt is not None:
                files[p] = nt
        if out and files == prev_files:
            continue  # became empty
        nc = commit(parent, c["msg"], files)
        out.append(nc)
        parent, prev_files = nc["sha"], files
    return out


def replace_text_rules(text: str) -> tuple[list[tuple[str, str, bool]], str]:
    rules, err = [], ""
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        src, _, repl = line.partition("==>")
        regex = False
        if src.startswith("regex:"):
            src, regex = src[6:], True
        elif src.startswith("glob:"):
            err = f"line {n}: glob: expressions are not modelled in this lab (use a literal or regex:)"
        if not src:
            err = f"line {n}: empty expression"
            continue
        if regex:
            try:
                re.compile(src)
            except re.error as exc:
                err = f"line {n}: invalid regex ({exc})"
        rules.append((src, repl if "==>" in line else "***REMOVED***", regex))
    return rules, err


def apply_rules(rules: list[tuple[str, str, bool]], text: str) -> str:
    for src, repl, regex in rules:
        text = re.sub(src, repl, text) if regex else text.replace(src, repl)
    return text
