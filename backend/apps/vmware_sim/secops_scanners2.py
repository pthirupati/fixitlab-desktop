"""More deterministic tools for the DevSecOps pipeline model: hadolint (Dockerfile lint), checkov (Terraform), kube-linter and a
Pod Security Admission dry-run for Kubernetes manifests. Same contract as `secops_scanners`: real flag semantics, rule ids and
messages of the tool they imitate for a documented subset, facts only from the lab's files, no network, nothing executed."""

from __future__ import annotations

import re

import yaml

from .secops_pipeline import Ctx, tool

LEVELS = ["style", "info", "warning", "error"]


def norm_path(p: str) -> str:
    """`./k8s/` and `k8s//a.yaml` -> `k8s` and `k8s/a.yaml` (what a shell would find the same file as)."""
    p = str(p or "").strip()
    while p.startswith("./"):
        p = p[2:]
    p = re.sub(r"/+", "/", p).rstrip("/")
    return p or "."


def positional(args: list[str], value_flags: tuple = ()) -> list[str]:
    """Arguments that are not flags and not the value of a flag that takes one (`--format json`)."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in value_flags:
            skip = True
        elif not a.startswith("-"):
            out.append(a)
    return out


def exists_in(fs: dict, path: str) -> bool:
    path = norm_path(path)
    return path == "." or path in fs or any(p.startswith(path + "/") for p in fs)


def version_line(tool: str, version: str) -> str:
    return f"{tool} {version} (FixitLab model: a deterministic subset of the real tool)"


def _lvl(name: str) -> int:
    return LEVELS.index(name) if name in LEVELS else 1


def _opt(argv: list[str], names: tuple, default=None):
    for i, a in enumerate(argv):
        for n in names:
            if a == n and i + 1 < len(argv):
                return argv[i + 1]
            if a.startswith(n + "=") and n.startswith("--"):
                return a.split("=", 1)[1]
    return default


def _opts_all(argv: list[str], names: tuple) -> list[str]:
    out = []
    for i, a in enumerate(argv):
        for n in names:
            if a == n and i + 1 < len(argv):
                out.append(argv[i + 1])
            elif a.startswith(n + "=") and n.startswith("--"):
                out.append(a.split("=", 1)[1])
    return out


# ══ hadolint ═════════════════════════════════════════════════════════════════════════════════════════════════════════════

HADO_MSG = {
    "DL3002": ("warning", "Last USER should not be root"),
    "DL3006": ("warning", "Always tag the version of an image explicitly"),
    "DL3007": ("warning", "Using latest is prone to errors if the image will ever update. Pin the version explicitly to a release tag"),
    "DL3008": ("warning", "Pin versions in apt get install. Instead of `apt-get install <package>` use `apt-get install <package>=<version>`"),
    "DL3009": ("info", "Delete the apt-get lists after installing something"),
    "DL3013": ("warning", "Pin versions in pip. Instead of `pip install <package>` use `pip install <package>==<version>`"),
    "DL3015": ("info", "Avoid additional packages by specifying `--no-install-recommends`"),
    "DL3020": ("error", "Use COPY instead of ADD for files and folders"),
    "DL3025": ("warning", "Use arguments JSON notation for CMD and ENTRYPOINT arguments"),
    "DL3042": ("warning", "Avoid use of cache directory with pip. Use `pip install --no-cache-dir <package>`"),
}


def hadolint_findings(text: str) -> list[dict]:
    """[{line, code, level, msg, ignored_inline}] for a Dockerfile."""
    instrs, buf, start, pending_ignore, ignores = [], "", 0, set(), {}
    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not buf:
            m = re.match(r"#\s*hadolint\s+ignore=([\w,\s]+)", s)
            if m:
                pending_ignore = {x.strip() for x in m.group(1).split(",") if x.strip()}
                continue
            if not s or s.startswith("#"):
                continue
            start = n
        if s.endswith("\\"):
            buf += " " + s[:-1]
            continue
        buf += " " + s
        instrs.append((start, buf.strip()))
        ignores[start] = pending_ignore
        pending_ignore, buf = set(), ""
    out, aliases, last_user = [], set(), None

    def add(line, code):
        lv, msg = HADO_MSG[code]
        out.append({"line": line, "code": code, "level": lv, "msg": msg, "inline": code in ignores.get(line, set())})

    apt_update_line = None
    for line, ins in instrs:
        kw, _, rest = ins.partition(" ")
        kw, rest = kw.upper(), rest.strip()
        if kw == "FROM":
            m = re.match(r"(?:--platform=\S+\s+)?(\S+)(?:\s+[Aa][Ss]\s+(\w+))?", rest)
            if m:
                ref, alias = m.group(1), m.group(2)
                if ref != "scratch" and ref not in aliases:
                    last = ref.rsplit("/", 1)[-1]
                    if "@" not in ref and ":" not in last:
                        add(line, "DL3006")
                    elif last.endswith(":latest") and "@" not in ref:
                        add(line, "DL3007")
                if alias:
                    aliases.add(alias)
                last_user = None
        elif kw == "USER":
            last_user = (line, rest.split(":")[0].strip())
        elif kw == "ADD":
            args = [a for a in rest.split() if not a.startswith("--")]
            srcs = args[:-1]
            if srcs and not all(re.match(r"https?://", s) or re.search(r"\.(tar|tgz|tar\.gz|tar\.xz|tar\.bz2|txz)$", s) for s in srcs):
                add(line, "DL3020")
        elif kw in ("CMD", "ENTRYPOINT"):
            if not rest.startswith("["):
                add(line, "DL3025")
        elif kw == "RUN":
            for cmd in re.split(r"&&|;|\|\|", rest):
                words = cmd.split()
                if "apt-get" in words and "install" in words:
                    pk = [w for w in words[words.index("install") + 1:] if not w.startswith("-")]
                    if any("=" not in p for p in pk):
                        add(line, "DL3008")
                    if "--no-install-recommends" not in words:
                        add(line, "DL3015")
                    if apt_update_line is None:
                        apt_update_line = line
                    if "rm -rf /var/lib/apt/lists" not in rest:
                        add(line, "DL3009")
                if "pip" in words or "pip3" in words:
                    if "install" in words:
                        after = words[words.index("install") + 1:]
                        pkgs, skip = [], False
                        for w in after:
                            if skip:
                                skip = False
                                continue
                            if w in ("-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-i", "--index-url", "--extra-index-url"):
                                skip = True
                                continue
                            if w.startswith("-") or w in (".", "..") or w.startswith(("./", "/", "git+", "http")):
                                continue
                            pkgs.append(w)
                        if any("==" not in p and "@" not in p for p in pkgs):
                            add(line, "DL3013")
                        if "--no-cache-dir" not in words and "PIP_NO_CACHE_DIR" not in text:
                            add(line, "DL3042")
    if last_user and last_user[1] in ("root", "0"):
        add(last_user[0], "DL3002")
    return out


@tool("hadolint")
def hadolint(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if "--version" in args or "-v" in args:
        return 0, version_line("hadolint", "2.12.0")
    cfg_path = _opt(args, ("--config", "-c"), ".hadolint.yaml")
    cfg = {}
    if cfg_path in ctx.fs:
        try:
            cfg = yaml.safe_load(ctx.fs[cfg_path]) or {}
        except yaml.YAMLError as exc:
            return 1, f"hadolint: could not parse {cfg_path}: {exc}"
    ignored = set(cfg.get("ignored") or []) | set(_opts_all(args, ("--ignore",)))
    threshold = _opt(args, ("--failure-threshold", "-t"), cfg.get("failure-threshold", "info"))
    if threshold not in LEVELS:
        return 1, f"hadolint: invalid failure threshold {threshold}"
    files = [norm_path(a) for a in positional(args, ("--config", "-c", "--ignore", "--failure-threshold", "-t", "--format", "-f", "--trusted-registry"))]
    if not files:
        return 1, "hadolint: no Dockerfile given"
    out, fail = [], False
    for path in files:
        if path not in ctx.fs:
            return 1, f"hadolint: {path}: openFile: does not exist (No such file or directory)"
        for f in hadolint_findings(ctx.fs[path]):
            if f["code"] in ignored or f["inline"]:
                continue
            out.append(f"{path}:{f['line']} {f['code']} {f['level']}: {f['msg']}")
            if _lvl(f["level"]) >= _lvl(threshold):
                fail = True
    if "--no-fail" in args:
        fail = False
    return (1 if fail else 0), "\n".join(out) if out else "no findings"


# ══ checkov (Terraform) ══════════════════════════════════════════════════════════════════════════════════════════════════

def parse_tf(path: str, text: str) -> list[dict]:
    """Resources of a .tf file: {type, name, start, end, attrs, blocks, comments}. A pragmatic HCL subset (blocks, key = value, lists)."""
    lines = text.splitlines()
    res, i = [], 0
    while i < len(lines):
        m = re.match(r'\s*resource\s+"([\w-]+)"\s+"([\w-]+)"\s*\{', lines[i])
        if not m:
            i += 1
            continue
        start, depth, j = i, 0, i
        body = []
        while j < len(lines):
            depth += lines[j].count("{") - lines[j].count("}")
            body.append(lines[j])
            if depth <= 0:
                break
            j += 1
        r = {"file": path, "type": m.group(1), "name": m.group(2), "start": start + 1, "end": j + 1, "attrs": {}, "blocks": {}, "skips": {}}
        prev = lines[start - 1] if start else ""
        for ln in [prev] + body:
            for sm in re.finditer(r"checkov:skip=(CKV_\w+)(?::\s*(.*))?", ln):
                r["skips"][sm.group(1)] = (sm.group(2) or "").strip()
        stack, k = [r["attrs"]], 1
        while k < len(body):
            ln = body[k].split("#")[0].split("//")[0].rstrip()
            s = ln.strip()
            k += 1
            if not s:
                continue
            bm = re.match(r"([\w-]+)\s*\{$", s)
            if bm:
                d: dict = {}
                r["blocks"].setdefault(bm.group(1), []).append(d)
                stack.append(d)
                continue
            if s == "}":
                if len(stack) > 1:
                    stack.pop()
                continue
            am = re.match(r"([\w-]+)\s*=\s*(.*)$", s)
            if am:
                val = am.group(2).strip()
                if val.startswith("[") and val.count("[") > val.count("]"):
                    while k < len(body) and val.count("[") > val.count("]"):
                        val += " " + body[k].split("#")[0].strip()
                        k += 1
                stack[-1][am.group(1)] = val
        res.append(r)
        i = j + 1
    return res


def _truthy(v) -> bool:
    return str(v).strip().lower() == "true"


def _s(v) -> str:
    return str(v).strip().strip('"')


def _port_open(r: dict, port: int) -> bool:
    for b in r["blocks"].get("ingress", []):
        try:
            lo, hi = int(_s(b.get("from_port", "0"))), int(_s(b.get("to_port", "0")))
        except ValueError:
            continue
        cidrs = (b.get("cidr_blocks", "") or "") + (b.get("ipv6_cidr_blocks", "") or "")
        if lo <= port <= hi and ("0.0.0.0/0" in cidrs or "::/0" in cidrs):
            return True
    return False


CHECKOV = [
    ("CKV_AWS_20", "S3 Bucket has an ACL defined which allows public READ access", ("aws_s3_bucket",), lambda r: _s(r["attrs"].get("acl", "private")) not in ("public-read", "public-read-write", "authenticated-read")),
    ("CKV_AWS_19", "Ensure all data stored in the S3 bucket is securely encrypted at rest", ("aws_s3_bucket",), lambda r: "server_side_encryption_configuration" in r["blocks"]),
    ("CKV_AWS_18", "Ensure the S3 bucket has access logging enabled", ("aws_s3_bucket",), lambda r: "logging" in r["blocks"]),
    ("CKV_AWS_24", "Ensure no security groups allow ingress from 0.0.0.0:0 to port 22", ("aws_security_group",), lambda r: not _port_open(r, 22)),
    ("CKV_AWS_25", "Ensure no security groups allow ingress from 0.0.0.0:0 to port 3389", ("aws_security_group",), lambda r: not _port_open(r, 3389)),
    ("CKV_AWS_16", "Ensure all data stored in the RDS is securely encrypted at rest", ("aws_db_instance",), lambda r: _truthy(r["attrs"].get("storage_encrypted", "false"))),
    ("CKV_AWS_17", "Ensure all data stored in RDS is not publicly accessible", ("aws_db_instance",), lambda r: not _truthy(r["attrs"].get("publicly_accessible", "false"))),
    ("CKV_AWS_3", "Ensure all data stored in the EBS is securely encrypted", ("aws_ebs_volume",), lambda r: _truthy(r["attrs"].get("encrypted", "false"))),
    ("CKV_AWS_79", "Ensure Instance Metadata Service Version 1 is not enabled", ("aws_instance",),
     lambda r: any(_s(b.get("http_tokens", "optional")) == "required" for b in r["blocks"].get("metadata_options", []))),
]
CHECKOV_MIN = ("CKV_AWS_20", "CKV_AWS_24", "CKV_AWS_16", "CKV_AWS_17", "CKV_AWS_3", "CKV_AWS_79", "CKV_AWS_19", "CKV_AWS_25", "CKV_AWS_18")


def checkov_scan(fs: dict, root: str = ".", skip: set | None = None, only: set | None = None) -> dict:
    root = norm_path(root)
    prefix = "" if root == "." else root + "/"
    passed, failed, skipped = [], [], []
    for path in sorted(fs):
        if not path.endswith(".tf") or not path.startswith(prefix):
            continue
        for r in parse_tf(path, fs[path]):
            for cid, title, types, ok in CHECKOV:
                if r["type"] not in types or (only and cid not in only):
                    continue
                row = {"id": cid, "title": title, "resource": f"{r['type']}.{r['name']}", "file": path, "start": r["start"], "end": r["end"]}
                if cid in (skip or set()):
                    skipped.append({**row, "by": "--skip-check"})
                elif cid in r["skips"]:
                    skipped.append({**row, "by": r["skips"][cid] or "(no reason given)", "inline": True})
                elif ok(r):
                    passed.append(row)
                else:
                    failed.append(row)
    return {"passed": passed, "failed": failed, "skipped": skipped}


@tool("checkov")
def checkov(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if "--version" in args or "-v" in args:
        return 0, version_line("checkov", "3.2.255")
    root = _opt(args, ("-d", "--directory"), None)
    one = _opt(args, ("-f", "--file"), None)
    if not root and not one:
        return 1, "checkov: provide -d <directory> or -f <file>"
    root, one = (norm_path(root) if root else None), (norm_path(one) if one else None)
    if (root and not exists_in(ctx.fs, root)) or (one and one not in ctx.fs):
        return 1, f"ERROR: {root or one} does not exist: checkov found nothing to scan"
    skip = {c for v in _opts_all(args, ("--skip-check",)) for c in v.split(",") if c}
    only = {c for v in _opts_all(args, ("--check",)) for c in v.split(",") if c}
    fw = _opt(args, ("--framework",), "terraform")
    if fw not in ("terraform", "all"):
        return 0, f"checkov: framework {fw} is not modelled in this lab (terraform only)"
    fs = {one: ctx.fs[one]} if one and one in ctx.fs else ctx.fs
    res = checkov_scan(fs, root or ".", skip, only)
    out = [f"terraform scan results:\n\nPassed checks: {len(res['passed'])}, Failed checks: {len(res['failed'])}, Skipped checks: {len(res['skipped'])}\n"]
    if "--compact" not in args and "--quiet" not in args:
        for p in res["passed"]:
            out.append(f"Check: {p['id']}: \"{p['title']}\"\n\tPASSED for resource: {p['resource']}\n\tFile: /{p['file']}:{p['start']}-{p['end']}\n")
    for s in res["skipped"]:
        out.append(f"Check: {s['id']}: \"{s['title']}\"\n\tSKIPPED for resource: {s['resource']}\n\tSuppress comment: {s['by']}\n\tFile: /{s['file']}:{s['start']}-{s['end']}\n")
    for f in res["failed"]:
        out.append(f"Check: {f['id']}: \"{f['title']}\"\n\tFAILED for resource: {f['resource']}\n\tFile: /{f['file']}:{f['start']}-{f['end']}\n")
    return (1 if res["failed"] and "--soft-fail" not in args else 0), "\n".join(out)


# ══ Kubernetes: workloads, kube-linter, Pod Security Admission ═══════════════════════════════════════════════════════════

WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "CronJob", "Pod"}


def k8s_docs(fs: dict, root: str) -> list[dict]:
    """Every YAML document under `root` (a file or a directory) as {file, obj}."""
    root = norm_path(root)
    if root in fs:
        paths = [root]
    else:
        prefix = "" if root == "." else root + "/"
        paths = [p for p in sorted(fs) if p.startswith(prefix) and p.endswith((".yaml", ".yml"))]
    out = []
    for p in paths:
        try:
            for d in yaml.safe_load_all(fs[p]):
                if isinstance(d, dict) and d.get("kind"):
                    out.append({"file": p, "obj": d})
        except yaml.YAMLError as exc:
            out.append({"file": p, "error": str(exc).splitlines()[0]})
    return out


def pod_spec(obj: dict) -> dict | None:
    k = obj.get("kind")
    spec = obj.get("spec") or {}
    if k == "Pod":
        return spec
    if k == "CronJob":
        return (((spec.get("jobTemplate") or {}).get("spec") or {}).get("template") or {}).get("spec")
    if k in WORKLOADS:
        return (spec.get("template") or {}).get("spec")
    return None


def containers(ps: dict, init: bool = True) -> list[dict]:
    return list(ps.get("containers") or []) + (list(ps.get("initContainers") or []) if init else [])


def _sc(c: dict) -> dict:
    return c.get("securityContext") or {}


def _lint_checks(obj: dict, ps: dict) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    psc = ps.get("securityContext") or {}
    for c in containers(ps):
        nm = c.get("name", "?")
        sc = _sc(c)
        if sc.get("privileged"):
            out.append(("privileged-container", f"container \"{nm}\" is privileged"))
        rnr = sc.get("runAsNonRoot", psc.get("runAsNonRoot"))
        ruid = sc.get("runAsUser", psc.get("runAsUser"))
        if not (rnr is True or (isinstance(ruid, int) and ruid > 0)):
            out.append(("run-as-non-root", f"container \"{nm}\" is not set to runAsNonRoot"))
        if not sc.get("readOnlyRootFilesystem"):
            out.append(("no-read-only-root-fs", f"container \"{nm}\" does not have a read-only root file system"))
        res = c.get("resources") or {}
        if not ((res.get("limits") or {}).get("cpu") or (res.get("requests") or {}).get("cpu")):
            out.append(("unset-cpu-requirements", f"container \"{nm}\" has cpu limit 0"))
        if not ((res.get("limits") or {}).get("memory") or (res.get("requests") or {}).get("memory")):
            out.append(("unset-memory-requirements", f"container \"{nm}\" has memory limit 0"))
        img = str(c.get("image", ""))
        last = img.rsplit("/", 1)[-1]
        if "@" not in img and (":" not in last or last.endswith(":latest")):
            out.append(("latest-tag", f"The container \"{nm}\" is using an invalid container image, \"{img}\". Please use images that are not blocked by the `BlockList` criteria"))
        if sc.get("allowPrivilegeEscalation") is True:
            out.append(("privilege-escalation-container", f"container \"{nm}\" has AllowPrivilegeEscalation set to true"))
        drop = [str(x).upper() for x in ((sc.get("capabilities") or {}).get("drop") or [])]
        if "NET_RAW" not in drop and "ALL" not in drop:
            out.append(("drop-net-raw-capability", f"container \"{nm}\" has ADD NET_RAW capability not dropped"))
        for e in c.get("env") or []:
            if re.search(r"(?i)(password|secret|token|api_?key)", str(e.get("name", ""))) and "value" in e and "valueFrom" not in e:
                out.append(("env-var-secret", f"environment variable {e['name']} in container \"{nm}\" found"))
    if ps.get("hostNetwork"):
        out.append(("host-network", "resource shares host's network namespace (via hostNetwork=true)"))
    if ps.get("hostPID"):
        out.append(("host-pid", "resource shares host's process namespace (via hostPID=true)"))
    if ps.get("hostIPC"):
        out.append(("host-ipc", "resource shares host's IPC namespace (via hostIPC=true)"))
    for v in ps.get("volumes") or []:
        if (v.get("hostPath") or {}).get("path") == "/var/run/docker.sock":
            out.append(("docker-sock", f"volume \"{v.get('name')}\" mounts the Docker socket"))
    if str(ps.get("serviceAccountName", "default")) == "default":
        out.append(("default-service-account", "serviceAccount \"default\" is used"))
    return out


@tool("kube-linter")
def kube_linter(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if args[:1] in (["version"], ["--version"]):
        return 0, version_line("kube-linter", "0.6.8")
    if args[:2] == ["checks", "list"]:
        return 0, "\n".join(sorted({c for c, _m in _lint_checks({"kind": "Pod"}, {"containers": [{"name": "x", "image": "x"}], "hostNetwork": True, "hostPID": True, "hostIPC": True})}))
    if args[:1] != ["lint"] or len(args) < 2:
        return 2, "usage: kube-linter lint <file|dir> [--config .kube-linter.yaml]"
    cfg_path = _opt(args, ("--config",), ".kube-linter.yaml")
    exclude: set = set()
    if cfg_path in ctx.fs:
        try:
            cfg = yaml.safe_load(ctx.fs[cfg_path]) or {}
        except yaml.YAMLError as exc:
            return 1, f"Error: failed to load config file {cfg_path}: {exc}"
        exclude = set(((cfg.get("checks") or {}).get("exclude")) or [])
    target = positional(args[1:], ("--config", "--format", "-f", "--with-pattern"))
    if not target:
        return 2, "usage: kube-linter lint <file|dir> [--config .kube-linter.yaml]"
    if not exists_in(ctx.fs, target[0]):
        return 1, f"Error: no such file or directory: {target[0]}"
    docs = k8s_docs(ctx.fs, target[0])
    out, n = [], 0
    for d in docs:
        if "error" in d:
            return 1, f"Error: failed to parse {d['file']}: {d['error']}"
        obj = d["obj"]
        ps = pod_spec(obj)
        if ps is None:
            continue
        ann = (obj.get("metadata") or {}).get("annotations") or {}
        name = (obj.get("metadata") or {}).get("name", "?")
        for check, msg in _lint_checks(obj, ps):
            if check in exclude or f"ignore-check.kube-linter.io/{check}" in ann:
                continue
            n += 1
            out.append(f"{d['file']}: (object: <no namespace>/{name} {obj['kind']}) {msg} (check: {check}, remediation: see the kube-linter docs for {check})")
    if n:
        return 1, "\n".join(out) + f"\nError: found {n} lint errors"
    return 0, "No lint errors found!"


# Pod Security Standards ----------------------------------------------------------------------------------------------------

BASELINE_CAPS = {"AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "MKNOD", "NET_BIND_SERVICE", "SETFCAP", "SETGID", "SETPCAP", "SETUID", "SYS_CHROOT"}
RESTRICTED_VOLUMES = {"configMap", "csi", "downwardAPI", "emptyDir", "ephemeral", "persistentVolumeClaim", "projected", "secret"}


def pss_violations(ps: dict, level: str) -> list[str]:
    """Violation phrases in the wording of the PodSecurity admission plugin for `baseline` or `restricted`."""
    if level == "privileged":
        return []
    v: list[str] = []
    psc = ps.get("securityContext") or {}
    cs = containers(ps)
    names = lambda bad: ", ".join(f'"{n}"' for n in bad)  # noqa: E731
    if ps.get("hostNetwork"):
        v.append("host namespaces (hostNetwork=true)")
    if ps.get("hostPID"):
        v.append("host namespaces (hostPID=true)")
    if ps.get("hostIPC"):
        v.append("host namespaces (hostIPC=true)")
    bad = [c["name"] for c in cs if _sc(c).get("privileged")]
    if bad:
        v.append(f"privileged (container{'s' if len(bad) > 1 else ''} {names(bad)} must not set securityContext.privileged=true)")
    hp = [x.get("name") for x in ps.get("volumes") or [] if "hostPath" in x]
    if hp:
        v.append(f"hostPath volumes ({names(hp)})")
    bad = [c["name"] for c in cs for p in c.get("ports") or [] if p.get("hostPort")]
    if bad:
        v.append(f"hostPort (container{'s' if len(bad) > 1 else ''} {names(sorted(set(bad)))} must not set hostPort)")
    adds = [c["name"] for c in cs if {str(x).upper() for x in (_sc(c).get("capabilities") or {}).get("add") or []} - (BASELINE_CAPS if level == "baseline" else {"NET_BIND_SERVICE"})]
    if adds:
        v.append(f"non-default capabilities (container{'s' if len(adds) > 1 else ''} {names(adds)} must not include capabilities.add beyond the allowed list)")
    if level == "restricted":
        bad = [c["name"] for c in cs if _sc(c).get("allowPrivilegeEscalation") is not False]
        if bad:
            v.append(f"allowPrivilegeEscalation != false (container{'s' if len(bad) > 1 else ''} {names(bad)} must set securityContext.allowPrivilegeEscalation=false)")
        bad = [c["name"] for c in cs if "ALL" not in [str(x).upper() for x in (_sc(c).get("capabilities") or {}).get("drop") or []]]
        if bad:
            v.append(f"unrestricted capabilities (container{'s' if len(bad) > 1 else ''} {names(bad)} must set securityContext.capabilities.drop=[\"ALL\"])")
        bad = [c["name"] for c in cs if not (_sc(c).get("runAsNonRoot", psc.get("runAsNonRoot")) is True)]
        if bad:
            v.append(f"runAsNonRoot != true (pod or container{'s' if len(bad) > 1 else ''} {names(bad)} must set securityContext.runAsNonRoot=true)")
        bad = [c["name"] for c in cs if _sc(c).get("runAsUser", psc.get("runAsUser")) == 0]
        if bad:
            v.append(f"runAsUser=0 (container{'s' if len(bad) > 1 else ''} {names(bad)} must not set runAsUser=0)")
        bad = [c["name"] for c in cs if (_sc(c).get("seccompProfile") or psc.get("seccompProfile") or {}).get("type") not in ("RuntimeDefault", "Localhost")]
        if bad:
            v.append(f"seccompProfile (pod or container{'s' if len(bad) > 1 else ''} {names(bad)} must set securityContext.seccompProfile.type to \"RuntimeDefault\" or \"Localhost\")")
        vol = [x.get("name") for x in ps.get("volumes") or [] if any(k not in RESTRICTED_VOLUMES for k in set(x) - {"name"})]
        if vol:
            v.append(f"restricted volume types ({names(vol)} use disallowed volume types)")
    return v


def namespace_levels(docs: list[dict]) -> dict:
    out = {}
    for d in docs:
        o = d.get("obj") or {}
        if o.get("kind") == "Namespace":
            lab = (o.get("metadata") or {}).get("labels") or {}
            out[o["metadata"]["name"]] = {"enforce": lab.get("pod-security.kubernetes.io/enforce", "privileged"),
                                          "warn": lab.get("pod-security.kubernetes.io/warn")}
    return out


def psa_report(fs: dict, root: str = ".") -> list[dict]:
    """[{file, kind, name, namespace, level, violations}] for each workload under `root` against its namespace's enforce level."""
    docs = k8s_docs(fs, ".")
    levels = namespace_levels(docs)
    rows = []
    for d in k8s_docs(fs, root):
        o = d.get("obj")
        if not o:
            continue
        ps = pod_spec(o)
        if ps is None:
            continue
        ns = (o.get("metadata") or {}).get("namespace", "default")
        lv = levels.get(ns, {}).get("enforce", "privileged")
        rows.append({"file": d["file"], "kind": o["kind"], "name": (o.get("metadata") or {}).get("name", "?"), "namespace": ns, "level": lv, "violations": pss_violations(ps, lv)})
    return rows


@tool("kubectl")
def kubectl(ctx: Ctx, argv: list[str], env: dict):
    args = argv[1:]
    if "version" in args[:1] or "--version" in args:
        return 0, version_line("kubectl", "v1.30.0")
    if args[:1] != ["apply"]:
        return 0, "kubectl: only `kubectl apply --dry-run=server -f <path>` is modelled in this lab (no cluster is running)"
    args = [a.replace("--filename=", "-f=", 1) if a.startswith("--filename=") else a for a in args]
    path = _opt(args, ("-f", "--filename"), None)
    if path is None:
        eq = next((a for a in args if a.startswith("-f=")), None)
        path = eq[3:] if eq else None
    if not path:
        return 1, "error: must specify one of -f and -k"
    path = norm_path(path)
    if not exists_in(ctx.fs, path):
        return 1, f"error: the path \"{path}\" does not exist"
    out, rc = [], 0
    for r in psa_report(ctx.fs, path):
        res = {"Deployment": "deployment.apps", "StatefulSet": "statefulset.apps", "DaemonSet": "daemonset.apps", "Job": "job.batch", "CronJob": "cronjob.batch", "Pod": "pod", "ReplicaSet": "replicaset.apps"}[r["kind"]]
        if r["violations"]:
            if r["kind"] == "Pod":
                out.append(f"Error from server (Forbidden): error when creating \"{r['file']}\": pods \"{r['name']}\" is forbidden: violates PodSecurity \"{r['level']}:latest\": " + ", ".join(r["violations"]))
                rc = 1
                continue
            out.append(f"Warning: would violate PodSecurity \"{r['level']}:latest\": " + ", ".join(r["violations"]))
            out.append(f"{res}/{r['name']} created (server dry run)  # its pods will be rejected by the admission plugin: the ReplicaSet reports FailedCreate")
        else:
            out.append(f"{res}/{r['name']} created (server dry run)")
    return rc, "\n".join(out) or "no workload objects found"
