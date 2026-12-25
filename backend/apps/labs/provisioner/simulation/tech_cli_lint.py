"""ansible-lint, yamllint, shellcheck and hadolint over the files in the lab filesystem (each with a documented subset of
the real rules), and crane and skopeo over the lab's synthetic registry, the one trivy and cosign read."""
from __future__ import annotations

import json
import re

import yaml

from . import tech_cli_supply as supply
from .tech_cli import CmdOut, Usage, flags, store, unknown

# ── linters ──────────────────────────────────────────────────────────────────


def _files(shell, targets: list[str], match, prog: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for target in targets:
        base = shell.state.resolve_path(target)
        text = shell.state.read_file(base)
        if text is not None:
            out.append((target, text))
        elif shell.state.is_dir(base):
            prefix = base.rstrip("/") + "/"
            out += [(p[len(prefix):], n.get("content", "")) for p, n in sorted(shell.state.vfs.items())
                    if p.startswith(prefix) and isinstance(n, dict) and n.get("type") == "file" and match(p)]
        else:
            raise Usage(f"{prog}: {target}: No such file or directory", 2)
    return out[:200]


def _is_yaml(path: str) -> bool:
    return path.endswith((".yml", ".yaml"))


_MODULES = ("apt", "dnf", "yum", "package", "service", "systemd", "copy", "template", "file", "command", "shell", "raw", "user",
            "group", "lineinfile", "blockinfile", "get_url", "uri", "debug", "set_fact", "include_tasks", "import_tasks",
            "unarchive", "git", "pip", "cron", "mount", "firewalld", "sysctl", "stat", "assert", "fail", "reboot", "wait_for")
_TASK_KEYS = {"name", "when", "loop", "register", "become", "become_user", "notify", "tags", "vars", "with_items", "ignore_errors",
              "changed_when", "failed_when", "delegate_to", "run_once", "no_log", "environment", "args", "until", "retries", "delay",
              "listen", "block", "rescue", "always", "check_mode", "diff", "any_errors_fatal", "loop_control"}


def _tasks(doc):
    for item in doc if isinstance(doc, list) else []:
        if not isinstance(item, dict):
            continue
        if "hosts" in item:
            for section in ("pre_tasks", "tasks", "post_tasks", "handlers"):
                yield from _tasks(item.get(section))
        elif any(k in item for k in ("block", "rescue", "always")):
            for section in ("block", "rescue", "always"):
                yield from _tasks(item.get(section))
        else:
            yield item


def _ansible_findings(path: str, text: str) -> list[tuple[str, int, str]]:
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        return [("syntax-check[specific]", (mark.line + 1) if mark else 1, f"{getattr(exc, 'problem', 'invalid YAML')}")]
    out: list[tuple[str, int, str]] = []
    lines = text.splitlines()

    def line_of(needle: str, start: int = 0) -> int:
        return next((i + 1 for i in range(start, len(lines)) if needle and needle in lines[i]), 1)

    for n, line in enumerate(lines, 1):
        if re.search(r":\s+(yes|no|on|off|True|False)\s*(#.*)?$", line):
            out.append(("yaml[truthy]", n, "Truthy value should be one of [false, true]"))
        if line != line.rstrip():
            out.append(("yaml[trailing-spaces]", n, "Trailing spaces"))
    for play in doc if isinstance(doc, list) else []:
        if isinstance(play, dict) and "hosts" in play and not play.get("name"):
            out.append(("name[play]", line_of("hosts:"), "All plays should be named."))
    for task in _tasks(doc):
        key = next((k for k in task if k not in _TASK_KEYS and not k.startswith("with_")), "")
        short = key.rsplit(".", 1)[-1]
        args = task.get(key)
        at = line_of(f"{key}:")
        name = str(task.get("name") or "")
        if not name:
            out.append(("name[missing]", at, "All tasks should be named."))
        elif name[:1].islower():
            out.append(("name[casing]", line_of(name), "All names should start with an uppercase letter."))
        if key in _MODULES:
            out.append(("fqcn[action-core]", at, f"Use FQCN for builtin module actions ({key})."))
        if short in ("command", "shell", "raw"):
            cmd = args if isinstance(args, str) else str((args or {}).get("cmd", ""))
            if "changed_when" not in task and not any(k in str(args) for k in ("creates", "removes")):
                out.append(("no-changed-when", at, "Commands should not change things if nothing needs doing."))
            first = cmd.split()[0] if cmd.split() else ""
            module = {"yum": "yum", "dnf": "dnf", "apt-get": "apt", "systemctl": "systemd", "useradd": "user", "git": "git",
                      "curl": "get_url or uri", "wget": "get_url", "mount": "mount", "rm": "file", "mkdir": "file"}.get(first)
            if module:
                out.append(("command-instead-of-module", at, f"{first} used in place of {module} module"))
            if short == "shell" and cmd and not re.search(r"[|<>&;*$`]", cmd):
                out.append(("command-instead-of-shell", at, "Use shell only when shell functionality is required."))
            if "|" in cmd and short == "shell" and "pipefail" not in cmd:
                out.append(("risky-shell-pipe", at, "Shells that use pipes should set the pipefail option."))
        params = args if isinstance(args, dict) else {}
        if short in ("copy", "template", "file", "lineinfile", "blockinfile", "get_url", "unarchive") and "mode" not in params \
                and params.get("state") not in ("absent", "link") and (short not in ("lineinfile", "blockinfile") or params.get("create")):
            out.append(("risky-file-permissions", at, "File permissions unset or incorrect."))
        if isinstance(params.get("mode"), int):
            out.append(("risky-octal", at, "Octal file permissions must contain leading zero or be a string."))
        if short in ("apt", "dnf", "yum", "package", "pip") and params.get("state") == "latest":
            out.append(("package-latest", at, "Package installs should not use latest."))
        if task.get("ignore_errors") is True:
            out.append(("ignore-errors", at, "Use failed_when and specify error conditions instead of using ignore_errors."))
        if re.search(r"(password|secret|token)", json.dumps(params, default=str), re.I) and "{{" not in json.dumps(params, default=str) \
                and any(re.search(r"(password|secret|token)$", k, re.I) for k in params) and not task.get("no_log"):
            out.append(("no-log-password", at, "Do not log or hard-code passwords."))
    return out


def ansible_lint(shell, argv):
    args = argv[1:]
    if "--version" in args:
        return "ansible-lint 6.22.2 using ansible-core:2.15.3 (lab subset of the rules)"
    opts, pos = flags(args, ("-p", "--profile", "-x", "--skip-list", "-c"), ("-q", "--offline", "--nocolor", "-v"), "ansible-lint")
    targets = pos or ["."]
    skip = set(str(opts.get("-x") or opts.get("--skip-list") or "").split(","))
    config = shell.state.read_file(shell.state.resolve_path(".ansible-lint"))
    if config:
        try:
            skip |= set((yaml.safe_load(config) or {}).get("skip_list") or [])
        except (yaml.YAMLError, AttributeError, TypeError):
            raise Usage("ansible-lint: .ansible-lint: invalid configuration", 3) from None
    files = _files(shell, targets, _is_yaml, "ansible-lint")
    files = [(p, t) for p, t in files if _is_yaml(p)]
    if not files:
        raise Usage("ansible-lint: no YAML playbooks or task files here; name a file, e.g. ansible-lint site.yml", 2)
    found = [(rule, path, line, msg) for path, text in files for rule, line, msg in _ansible_findings(path, text)
             if rule not in skip and rule.split("[")[0] not in skip]
    if not found:
        return f"Passed: 0 failure(s), 0 warning(s) on {len(files)} files."
    body = "\n".join(f"{rule}: {msg}\n{path}:{line}\n" for rule, path, line, msg in found)
    return CmdOut(f"{body}\nFailed: {len(found)} failure(s), 0 warning(s) on {len(files)} files.", 2)


def yamllint(shell, argv):
    opts, pos = flags(argv[1:], ("-d", "-c", "-f"), ("-s", "--strict", "--version"), "yamllint")
    if opts.get("--version"):
        return "yamllint 1.35.1"
    if not pos:
        raise Usage("usage: yamllint [-h] [-d CONFIG] FILE_OR_DIR ...", 2)
    relaxed = "relaxed" in str(opts.get("-d", ""))
    out, errors = [], 0
    for path, text in _files(shell, pos, _is_yaml, "yamllint"):
        rows: list[tuple[int, int, str, str, str]] = []
        try:
            list(yaml.safe_load_all(text))
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            rows.append(((mark.line + 1) if mark else 1, (mark.column + 1) if mark else 1, "error",
                         f"syntax error: {getattr(exc, 'problem', 'invalid')}", "syntax"))
        lines = text.splitlines()
        if lines and lines[0].strip() != "---" and not relaxed:
            rows.append((1, 1, "warning", 'missing document start "---"', "document-start"))
        for n, line in enumerate(lines, 1):
            if len(line) > 80:
                rows.append((n, 81, "warning" if relaxed else "error", f"line too long ({len(line)} > 80 characters)", "line-length"))
            if line != line.rstrip():
                rows.append((n, len(line.rstrip()) + 1, "error", "trailing spaces", "trailing-spaces"))
            if re.match(r"^ *\t", line):
                rows.append((n, 1, "error", "found character that cannot start any token", "syntax"))
            if re.search(r":\s+(yes|no|on|off|True|False)\s*(#.*)?$", line) and not relaxed:
                rows.append((n, line.index(":") + 3, "warning", "truthy value should be one of [false, true]", "truthy"))
        if text and not text.endswith("\n"):
            rows.append((len(lines), len(lines[-1]) + 1, "error", "no new line character at the end of file", "new-line-at-end-of-file"))
        if rows:
            out.append(path + "\n" + "\n".join(f"  {ln}:{col:<8}{lvl:<9}{msg}  ({rule})" for ln, col, lvl, msg, rule in sorted(rows)))
            errors += any(r[2] == "error" for r in rows) or bool(opts.get("-s") or opts.get("--strict"))
    return CmdOut("\n".join(out), 1 if errors else 0)


def shellcheck(shell, argv):
    opts, pos = flags(argv[1:], ("-s", "--shell", "-S", "--severity", "-e", "--exclude", "-f"), ("-x", "-a", "--version", "-V"), "shellcheck")
    if opts.get("--version") or opts.get("-V"):
        return "ShellCheck - shell script analysis tool\nversion: 0.9.0 (lab subset of the checks)"
    if not pos:
        raise Usage("No files specified.\n\nUsage: shellcheck [OPTIONS...] FILES...", 3)
    skip = set(str(opts.get("-e") or opts.get("--exclude") or "").split(","))
    out = []
    for path, text in _files(shell, pos, lambda p: p.endswith((".sh", ".bash")), "shellcheck"):
        lines = text.splitlines()
        found: list[tuple[int, str, str, str]] = []
        if lines and not lines[0].startswith("#!") and not (opts.get("-s") or opts.get("--shell")):
            found.append((1, "SC2148", "error", "Tips depend on target shell and yours is unknown. Add a shebang."))
        strict = bool(re.search(r"(?m)^\s*set\s+-\w*e", text))
        for n, raw in enumerate(lines, 1):
            line = re.sub(r"'[^']*'", "''", raw)
            if line.lstrip().startswith("#"):
                continue
            if "`" in line:
                found.append((n, "SC2006", "style", "Use $(...) notation instead of legacy backticks `...`."))
            if re.match(r"\s*cd\s+[^|&;]+$", line) and not strict:
                found.append((n, "SC2164", "warning", "Use 'cd ... || exit' or 'cd ... || return' in case cd fails."))
            bare = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
            if "[[" not in bare and "((" not in bare and re.search(r"(?<![=\w\\])\$(?:\{[A-Za-z_]\w*\}|[A-Za-z_]\w*|[@*1-9])", bare) \
                    and not re.match(r"\s*(?:local\s+|export\s+|readonly\s+)?[A-Za-z_]\w*=\S*\s*$", bare) and not re.match(r"\s*(for|case)\b", bare):
                found.append((n, "SC2086", "info", "Double quote to prevent globbing and word splitting."))
            if re.search(r"\bfor\s+\w+\s+in\s+\$\(\s*(ls|cat|find)\b", line):
                found.append((n, "SC2045" if " ls" in line else "SC2013", "warning", "Iterating over command output is fragile. Use a glob or while read."))
            if re.search(r"\[\s+\$[\w{}]+\s+(=|==|!=)", bare):
                found.append((n, "SC2070", "error", "Quote the variable inside [ ] so an empty value does not break the test."))
            if re.search(r"(^|[;&|]\s*)read\s+(?!.*-r)", bare):
                found.append((n, "SC2162", "info", "read without -r will mangle backslashes."))
        for n, code, level, msg in found:
            if code not in skip:
                out.append(f"In {path} line {n}:\n{lines[n - 1]}\n^-- {code} ({level}): {msg}\n")
    return CmdOut("\n".join(out), 1 if out else 0)


def hadolint(shell, argv):
    opts, pos = flags(argv[1:], ("--failure-threshold", "-t", "--ignore", "-f", "--format", "-c", "--config"), ("--version", "-v"), "hadolint")
    if opts.get("--version") or opts.get("-v"):
        return "Haskell Dockerfile Linter 2.12.0 (lab subset of the rules)"
    if not pos:
        raise Usage("Usage: hadolint [DOCKERFILE...]", 1)
    threshold = str(opts.get("--failure-threshold") or opts.get("-t") or "info")
    order = ["style", "info", "warning", "error"]
    if threshold not in order + ["none", "ignore"]:
        raise Usage(f"hadolint: invalid failure threshold {threshold}", 1)
    out, fail = [], False
    for path in pos:
        text = shell.state.read_file(shell.state.resolve_path(path))
        if text is None:
            raise Usage(f"hadolint: {path}: openBinaryFile: does not exist", 1)
        user = ""
        found: list[tuple[int, str, str, str]] = []
        for n, line in enumerate(text.splitlines(), 1):
            word, _, rest = line.strip().partition(" ")
            word = word.upper()
            if word == "FROM":
                image = rest.split()[0] if rest.split() else ""
                user = ""
                if image != "scratch" and "@" not in image and ":" not in image.rsplit("/", 1)[-1]:
                    found.append((n, "DL3006", "warning", "Always tag the version of an image explicitly"))
                elif image.endswith(":latest"):
                    found.append((n, "DL3007", "warning", "Using latest is prone to errors if the image will ever update."))
            elif word == "USER":
                user = rest.strip()
            elif word in ("CMD", "ENTRYPOINT") and not rest.strip().startswith("["):
                found.append((n, "DL3025", "warning", "Use arguments JSON notation for CMD and ENTRYPOINT arguments"))
            elif word == "ADD" and not re.search(r"https?://|\.(tar|tgz|tar\.gz|tar\.xz)\b", rest):
                found.append((n, "DL3020", "error", "Use COPY instead of ADD for files and folders"))
            elif word == "RUN":
                if re.search(r"apt-get install(?![^&|;]*=)", rest):
                    found.append((n, "DL3008", "warning", "Pin versions in apt get install."))
                if re.search(r"apt-get install(?![^&|;]*--no-install-recommends)", rest):
                    found.append((n, "DL3015", "info", "Avoid additional packages by specifying --no-install-recommends"))
                if re.search(r"(^|&&\s*)sudo\b", rest):
                    found.append((n, "DL3004", "error", "Do not use sudo"))
                if "|" in rest.replace("||", "") and "pipefail" not in text:
                    found.append((n, "DL4006", "warning", "Set the SHELL option -o pipefail before RUN with a pipe in it."))
        if user.split(":")[0] in ("root", "0"):
            found.append((len(text.splitlines()), "DL3002", "warning", "Last USER should not be root"))
        ignore = set(str(opts.get("--ignore", "")).split(","))
        for n, code, level, msg in found:
            if code not in ignore:
                out.append(f"{path}:{n} {code} {level}: {msg}")
                fail |= threshold in order and order.index(level) >= order.index(threshold)
    return CmdOut("\n".join(out), 1 if fail else 0)


# ── registry clients ─────────────────────────────────────────────────────────

REGISTRY = "registry.acme.test/"


def _registry(shell) -> dict:
    """tag -> image it points at; starts with the images the other supply-chain tools know."""
    return store(shell, "registry", lambda: {name: name for name in supply.IMAGES})


def _lookup(shell, ref: str, prog: str) -> tuple[str, str]:
    ref = ref.removeprefix("docker://")
    name, _, digest = ref.partition("@")
    tags = _registry(shell)
    if digest:
        hit = next((s for s in tags.values() if supply._digest(s) == digest), None)  # noqa: SLF001
    else:
        hit = tags.get(supply._ref(name))  # noqa: SLF001
    if hit is None:
        raise Usage(f"Error: {prog}: GET https://{REGISTRY}v2/{name}: MANIFEST_UNKNOWN: manifest unknown "
                    f"(tags in this lab: {', '.join(sorted(tags))})")
    return supply._ref(name), hit  # noqa: SLF001


def _config(source: str) -> dict:
    img = supply.IMAGES[source]
    return {"architecture": "amd64", "os": "linux", "config": {"Labels": {"org.opencontainers.image.base.name": img["base"]}},
            "rootfs": {"type": "layers", "diff_ids": [supply._digest(f"{source}/{p[0]}") for p in img["pkgs"]]}}  # noqa: SLF001


def _manifest(source: str) -> dict:
    return {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": {"mediaType": "application/vnd.oci.image.config.v1+json", "digest": supply._digest(source + "/config")},  # noqa: SLF001
            "layers": [{"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip", "digest": d} for d in _config(source)["rootfs"]["diff_ids"]]}


def crane(shell, argv):
    args = argv[1:]
    sub = args[0] if args else "help"
    if sub in ("help", "-h", "--help"):
        return "Crane is a tool for managing container images\n\nCommands: auth, catalog, config, copy (cp), delete, digest, ls, manifest, pull, tag, version"
    if sub == "version":
        return "0.20.2"
    opts, pos = flags(args[1:], ("--platform", "-u", "-p"), ("--full-ref", "--password-stdin"), f"crane {sub}")
    tags = _registry(shell)

    def need(n: int):
        if len(pos) != n:
            raise Usage(f"Error: accepts {n} arg(s), received {len(pos)}")

    if sub == "auth":
        return "logged in via /root/.docker/config.json" if pos[:1] == ["login"] else ""
    if sub == "catalog":
        return "\n".join(sorted({t.split(":")[0] for t in tags}))
    if sub == "ls":
        need(1)
        repo = pos[0].removeprefix(REGISTRY).removeprefix("shop/")
        found = [t.split(":", 1)[1] for t in sorted(tags) if t.split(":")[0] == repo]
        if not found:
            raise Usage(f"Error: reading tags for {pos[0]}: NAME_UNKNOWN: repository name not known to registry")
        return "\n".join(found)
    if sub in ("digest", "manifest", "config"):
        need(1)
        _, source = _lookup(shell, pos[0], sub)
        if sub == "digest":
            return supply._digest(source)  # noqa: SLF001
        return json.dumps(_manifest(source) if sub == "manifest" else _config(source), indent=2)
    if sub in ("copy", "cp", "tag"):
        need(2)
        name, source = _lookup(shell, pos[0], sub)
        target = f"{name.split(':')[0]}:{pos[1]}" if sub == "tag" else supply._ref(pos[1])  # noqa: SLF001
        tags[target] = source
        return f"{REGISTRY}{target}: digest: {supply._digest(source)}"  # noqa: SLF001
    if sub == "delete":
        need(1)
        name, source = _lookup(shell, pos[0], sub)
        for tag in [t for t, s in tags.items() if (s == source if "@" in pos[0] else t == name)]:
            del tags[tag]
        return ""
    if sub == "pull":
        need(2)
        _, source = _lookup(shell, pos[0], sub)
        shell.state.write_file(shell.state.resolve_path(pos[1]), json.dumps({"manifest": _manifest(source), "config": _config(source)}) + "\n")
        return ""
    raise unknown("crane", sub)


def skopeo(shell, argv):
    args = argv[1:]
    sub = args[0] if args else ""
    if sub in ("--version", "-v"):
        return "skopeo version 1.14.0"
    opts, pos = flags(args[1:], ("--src-creds", "--dest-creds", "--creds"),
                      ("--raw", "--config", "--all", "--tls-verify", "--src-tls-verify", "--dest-tls-verify"), f"skopeo {sub}")
    if sub not in ("inspect", "copy", "list-tags", "delete"):
        raise unknown("skopeo", sub or "(none)")
    if not pos or not all(p.startswith("docker://") for p in pos):
        raise Usage("FATA[0000] Invalid image name: use the docker://registry/repo:tag transport")
    if sub == "copy":
        if len(pos) != 2:
            raise Usage("FATA[0000] Exactly two arguments expected")
        _, source = _lookup(shell, pos[0], sub)
        _registry(shell)[supply._ref(pos[1].removeprefix("docker://"))] = source  # noqa: SLF001
        return "Getting image source signatures\nCopying config done\nWriting manifest to image destination"
    if sub == "list-tags":
        repo = pos[0].removeprefix("docker://").removeprefix(REGISTRY).removeprefix("shop/").split(":")[0]
        return json.dumps({"Repository": REGISTRY + repo, "Tags": [t.split(":")[1] for t in sorted(_registry(shell)) if t.split(":")[0] == repo]}, indent=4)
    name, source = _lookup(shell, pos[0], sub)
    if sub == "delete":
        _registry(shell).pop(name, None)
        return ""
    if opts.get("--raw"):
        return json.dumps(_manifest(source))
    if opts.get("--config"):
        return json.dumps(_config(source), indent=4)
    return json.dumps({"Name": REGISTRY + name.split(":")[0], "Digest": supply._digest(source), "Architecture": "amd64", "Os": "linux",  # noqa: SLF001
                       "Layers": _config(source)["rootfs"]["diff_ids"], "Labels": _config(source)["config"]["Labels"]}, indent=4)


COMMANDS = {"ansible-lint": ansible_lint, "yamllint": yamllint, "shellcheck": shellcheck, "hadolint": hadolint,
            "crane": crane, "skopeo": skopeo}
