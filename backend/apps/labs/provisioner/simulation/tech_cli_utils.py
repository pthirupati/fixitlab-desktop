"""Everyday tools the base shell did not have: jq, yq, patch, zip, tree, bc and friends, and a few bash builtins.

All of them read and write the lab's own filesystem; system figures come from the lab's state.
"""
from __future__ import annotations

import ast
import hashlib
import json
import operator
import re

import yaml

from . import tech_cli_jq as J
from .tech_cli import CmdOut, Usage, store

MAX_BYTES = 400_000


def _stdin(shell) -> str:
    return getattr(shell, "_stdin", None) or ""


def _read(shell, name: str, prog: str) -> str:
    text = shell.state.read_file(shell.state.resolve_path(name))
    if text is None:
        raise Usage(f"{prog}: {name}: {'Is a directory' if shell.state.is_dir(name) else 'No such file or directory'}", 2)
    return text


def _split_args(argv, flags_with_value=()):
    opts, pos = [], []
    it = iter(argv[1:])
    for a in it:
        if a.startswith("-") and len(a) > 1 and not pos:
            opts.append(a)
            if a in flags_with_value:
                opts.append(next(it, ""))
        else:
            pos.append(a)
    return opts, pos


def _json_docs(text: str) -> list:
    decoder, pos, docs = json.JSONDecoder(), 0, []
    text = text.strip()
    while pos < len(text):
        try:
            doc, end = decoder.raw_decode(text, pos)
        except ValueError as exc:
            raise Usage(f"jq: parse error: {exc}", 4) from None
        docs.append(doc)
        pos = end + len(text[end:]) - len(text[end:].lstrip())
    return docs


def jq(shell, argv):
    opts, pos = _split_args(argv, ("--indent",))
    if "--version" in opts:
        return "jq-1.6"
    short = "".join(o[1:] for o in opts if not o.startswith("--"))
    raw, compact = "r" in short or "--raw-output" in opts, "c" in short or "--compact-output" in opts
    if set(short) - set("rcnseSM"):
        raise Usage(f"jq: Unknown option in {' '.join(opts)}", 2)
    if not pos and not _stdin(shell):
        raise Usage("jq - commandline JSON processor\nUsage: jq [options] <jq filter> [file...]", 2)
    expr, files = (pos[0], pos[1:]) if pos else (".", [])
    text = "".join(_read(shell, f, "jq") for f in files) if files else _stdin(shell)
    try:
        program = J.parse(expr)
        docs = [None] if "n" in short else _json_docs(text)
        if "s" in short:
            docs = [docs]
        out = [o for d in docs for o in J.run(program, d)]
    except J.JqError as exc:
        raise Usage(f"jq: error: {exc}", 3) from None
    rendered = "\n".join(o if raw and isinstance(o, str) else
                         json.dumps(o, separators=(",", ":")) if compact else json.dumps(o, indent=2, ensure_ascii=False) for o in out)
    if "e" in short and (not out or out[-1] in (None, False)):
        return CmdOut(rendered, 1)
    return rendered


def yq(shell, argv):
    """mikefarah yq v4: `yq [eval] [-i] [-r] '<expr>' file...`."""
    args = [argv[0]] + [a for a in argv[1:] if a not in ("eval", "e")]
    opts, pos = _split_args(args, ("-o",))
    if "--version" in opts:
        return "yq (https://github.com/mikefarah/yq/) version v4.44.1"
    inplace = "-i" in opts or "--inplace" in opts
    if not pos:
        raise Usage("Usage: yq [eval] [-i] <expression> [file...]", 1)
    expr, files = (pos[0], pos[1:])
    if not files and not _stdin(shell) and shell.state.read_file(shell.state.resolve_path(expr)) is not None:
        expr, files = ".", [expr]
    try:
        program = J.parse(expr)
        outputs = []
        for name in files or [None]:
            text = _read(shell, name, "yq") if name else _stdin(shell)
            try:
                docs = list(yaml.safe_load_all(text))
            except yaml.YAMLError as exc:
                raise Usage(f"Error: bad file '{name or '-'}': {str(exc).splitlines()[0]}", 1) from None
            results = [o for d in docs for o in J.run(program, d)]
            if inplace and name:
                shell.state.write_file(shell.state.resolve_path(name), "---\n".join(
                    yaml.safe_dump(r, sort_keys=False, default_flow_style=False) for r in results))
            else:
                outputs += results
    except J.JqError as exc:
        raise Usage(f"Error: {exc}", 1) from None
    if "-o" in opts and opts[opts.index("-o") + 1] == "json":
        return "\n".join(json.dumps(o, indent=2) for o in outputs)
    return "\n".join(o if isinstance(o, str) else "null" if o is None else str(o).lower() if isinstance(o, bool) else
                     str(o) if isinstance(o, (int, float)) else yaml.safe_dump(o, sort_keys=False).rstrip("\n") for o in outputs)


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Mod: operator.mod}
_CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.Gt: operator.gt, ast.LtE: operator.le, ast.GtE: operator.ge}


def bc(shell, argv):
    opts, pos = _split_args(argv)
    text = "".join(_read(shell, f, "bc") for f in pos) if pos else _stdin(shell)
    if not text:
        raise Usage("bc: this terminal has no interactive mode; pipe an expression in, e.g. echo '2^10' | bc", 1)
    scale, out = 20 if "-l" in opts else 0, []

    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -value(node.operand)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            return int(_CMP[type(node.ops[0])](value(node.left), value(node.comparators[0])))
        if isinstance(node, ast.BinOp):
            a, b = value(node.left), value(node.right)
            if isinstance(node.op, ast.Pow):
                if abs(b) > 512 or abs(a) > 10 ** 12:
                    raise ValueError("number too large")
                return a ** int(b)
            if isinstance(node.op, ast.Div):
                if b == 0:
                    raise ZeroDivisionError
                q = a / b
                return int(q * 10 ** scale) / 10 ** scale if scale else int(q)
            result = _BIN[type(node.op)](a, b)
            if abs(result) > 10 ** 100:
                raise ValueError("number too large")
            return result
        raise ValueError("syntax")

    for line in re.split(r"[\n;]", text[:2000]):
        line = line.strip()
        if not line or line == "quit":
            continue
        m = re.fullmatch(r"scale\s*=\s*(\d+)", line)
        if m:
            scale = min(int(m[1]), 30)
            continue
        try:
            v = value(ast.parse(line.replace("^", "**"), mode="eval").body)
        except ZeroDivisionError:
            out.append("Runtime error (func=(main), adr=3): Divide by zero")
            continue
        except (SyntaxError, ValueError, KeyError, RecursionError):
            out.append("(standard_in) 1: syntax error")
            continue
        out.append(str(v) if isinstance(v, int) or not scale else f"{v:.{scale}f}".replace("0.", ".", 1) if 0 <= v < 1 else f"{v:.{scale}f}")
    return "\n".join(out)


def join(shell, argv):
    opts, pos = _split_args(argv, ("-t", "-1", "-2"))
    if len(pos) != 2:
        raise Usage("join: missing operand", 1)
    sep = opts[opts.index("-t") + 1] if "-t" in opts else None
    k1 = int(opts[opts.index("-1") + 1]) - 1 if "-1" in opts else 0
    k2 = int(opts[opts.index("-2") + 1]) - 1 if "-2" in opts else 0

    def rows(name):
        text = _stdin(shell) if name == "-" else _read(shell, name, "join")
        return [ln.split(sep) for ln in text.splitlines() if ln.strip()]

    right: dict = {}
    for r in rows(pos[1]):
        if len(r) > k2:
            right.setdefault(r[k2], []).append(r[:k2] + r[k2 + 1:])
    return "\n".join((sep or " ").join([r[k1]] + r[:k1] + r[k1 + 1:] + other)
                     for r in rows(pos[0]) if len(r) > k1 for other in right.get(r[k1], []))


def xxd(shell, argv):
    opts, pos = _split_args(argv, ("-l", "-s", "-c"))
    text = _read(shell, pos[0], "xxd") if pos else _stdin(shell)
    if "-r" in opts:
        compact = re.sub(r"(?m)^[0-9a-f]{8}: |  .*$", "", text)
        try:
            return bytes.fromhex(re.sub(r"\s", "", compact)).decode("utf-8", "replace").rstrip("\n")
        except ValueError:
            raise Usage("xxd: invalid hex input", 1) from None
    data = text.encode()[:MAX_BYTES]
    if "-l" in opts:
        data = data[:int(opts[opts.index("-l") + 1])]
    if "-p" in opts:
        return "\n".join(data.hex()[i:i + 60] for i in range(0, len(data.hex()), 60))
    lines = []
    for off in range(0, min(len(data), 4096), 16):
        chunk = data[off:off + 16]
        groups = " ".join(chunk[i:i + 2].hex() for i in range(0, len(chunk), 2))
        lines.append(f"{off:08x}: {groups:<39}  " + "".join(chr(b) if 32 <= b < 127 else "." for b in chunk))
    return "\n".join(lines)


def strings(shell, argv):
    opts, pos = _split_args(argv, ("-n",))
    size = int(opts[opts.index("-n") + 1]) if "-n" in opts else 4
    texts = [_read(shell, f, "strings") for f in pos] if pos else [_stdin(shell)]
    return "\n".join(s for t in texts for s in re.findall(r"[\t\x20-\x7e]{%d,}" % max(1, min(size, 200)), t))


def tree(shell, argv):
    opts, pos = _split_args(argv, ("-L",))
    root = pos[0] if pos else "."
    base = shell.state.resolve_path(root)
    if not shell.state.is_dir(base):
        return CmdOut(f"{root}  [error opening dir]\n\n0 directories, 0 files", 2)
    depth = int(opts[opts.index("-L") + 1]) if "-L" in opts else 20
    prefix = base.rstrip("/") + "/"
    nested: dict = {}
    for path in sorted(shell.state.vfs)[:20000]:
        if not path.startswith(prefix) or path == prefix:
            continue
        parts = path[len(prefix):].split("/")
        if any(p.startswith(".") for p in parts) and "-a" not in opts:
            continue
        cur = nested
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        node = shell.state.vfs[path]
        if isinstance(node, dict) and node.get("type") == "dir":
            cur.setdefault(parts[-1], {})
        else:
            cur.setdefault(parts[-1], None)
    lines, count = [root], [0, 0]

    def walk(level: dict, indent: str, d: int):
        names = sorted(n for n in level if "-d" not in opts or level[n] is not None)
        for i, n in enumerate(names):
            last = i == len(names) - 1
            lines.append(f"{indent}{'└── ' if last else '├── '}{n}")
            count[0 if level[n] is not None else 1] += 1
            if level[n] is not None and d < depth and len(lines) < 2000:
                walk(level[n], indent + ("    " if last else "│   "), d + 1)

    walk(nested, "", 1)
    lines.append(f"\n{count[0]} directories" + ("" if "-d" in opts else f", {count[1]} files"))
    return "\n".join(lines)


def timeout(shell, argv):
    opts, pos = _split_args(argv, ("-s", "-k"))
    if len(pos) < 2 or not re.fullmatch(r"\d+(\.\d+)?[smhd]?", pos[0]):
        raise Usage("Try 'timeout --help' for more information.", 125)
    import shlex
    out = shell.run(shlex.join(pos[1:]))
    return CmdOut(out, getattr(shell.state, "last_exit_code", 0) or 0)


def printenv(shell, argv):
    if len(argv) == 1:
        return "\n".join(f"{k}={v}" for k, v in shell.state.env.items())
    values = [str(shell.state.env[k]) for k in argv[1:] if k in shell.state.env]
    return CmdOut("\n".join(values), 0 if len(values) == len(argv) - 1 else 1)


def shuf(shell, argv):
    opts, pos = _split_args(argv, ("-n", "-i", "-o"))
    if "-i" in opts:
        lo, hi = opts[opts.index("-i") + 1].split("-")
        lines = [str(i) for i in range(int(lo), min(int(hi), int(lo) + 10000) + 1)]
    else:
        lines = (_read(shell, pos[0], "shuf") if pos else _stdin(shell)).splitlines()
    seed = store(shell, "shuf", {"n": 0})
    seed["n"] += 1
    lines = sorted(lines, key=lambda s: hashlib.sha256(f"{seed['n']}:{s}".encode()).digest())
    if "-n" in opts:
        lines = lines[:int(opts[opts.index("-n") + 1])]
    return "\n".join(lines)


def whereis(shell, argv):
    out = []
    for name in argv[1:]:
        hits = [p for d in ("/usr/bin", "/usr/sbin", "/usr/lib64", "/etc", "/usr/share")
                for p in [f"{d}/{name}"] if p in shell.state.vfs]
        out.append(f"{name}:" + "".join(f" {h}" for h in hits))
    if not out:
        raise Usage("whereis: not enough arguments", 1)
    return "\n".join(out)


def lsmem(shell, argv):
    gib = max(1, round(getattr(shell.state, "mem_mb", 4096) / 1024))
    return (f"RANGE                                  SIZE  STATE REMOVABLE BLOCK\n0x0000000000000000-0x{gib * 2**30 - 1:016x}  "
            f"{gib}G online       yes  0-{gib * 8 - 1}\n\nMemory block size:       128M\nTotal online memory:       {gib}G\nTotal offline memory:      0B")


def lspci(shell, argv):
    rows = ["00:00.0 Host bridge: Intel Corporation 440FX - 82441FX PMC [Natoma] (rev 02)",
            "00:01.0 ISA bridge: Intel Corporation 82371SB PIIX3 ISA [Natoma/Triton II]",
            "00:03.0 Ethernet controller: Red Hat, Inc. Virtio network device",
            "00:04.0 SCSI storage controller: Red Hat, Inc. Virtio block device"]
    rows += [f"{g.pci_bus_id[-7:]} 3D controller: NVIDIA Corporation {g.name.replace('NVIDIA ', '')}"
             for g in getattr(shell.state, "gpus", [])]
    if "-k" in argv or "-nnk" in argv:
        rows = [r + "\n\tKernel driver in use: " + ("virtio-pci" if "Virtio" in r else "nvidia" if "NVIDIA" in r else "none") for r in rows]
    return "\n".join(rows)


def lsusb(shell, argv):
    return ("Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub\n"
            "Bus 001 Device 002: ID 0627:0001 Adomax Technology Co., Ltd QEMU Tablet")


def patch(shell, argv):
    opts, pos = _split_args(argv, ("-i", "-d"))
    diff = _read(shell, opts[opts.index("-i") + 1], "patch") if "-i" in opts else _read(shell, pos[1], "patch") if len(pos) > 1 else _stdin(shell)
    strip = next((int(o[2:]) for o in opts if re.fullmatch(r"-p\d+", o)), None)
    reverse, dry = "-R" in opts or "--reverse" in opts, "--dry-run" in opts
    files = re.split(r"(?m)^--- ", "\n" + diff)[1:]
    if not files:
        raise Usage("patch: **** Only garbage was found in the patch input.", 2)
    out, failed = [], 0
    for block in files:
        lines = block.split("\n")
        old, new = lines[0].split("\t")[0], lines[1].removeprefix("+++ ").split("\t")[0] if len(lines) > 1 else ""
        name = pos[0] if pos else (old if new == "/dev/null" else new)
        if not pos and strip is not None:
            name = "/".join(name.split("/")[strip:])
        elif not pos:
            name = name.rsplit("/", 1)[-1]
        text = shell.state.read_file(shell.state.resolve_path(name))
        if text is None and old != "/dev/null":
            raise Usage(f"can't find file to patch at input line 3: {name}", 1)
        content = (text or "").split("\n")
        hunks = re.split(r"(?m)^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@.*\n", "\n".join(lines[2:]) + "\n")[1:]
        offset = 0
        for n in range(0, len(hunks), 3):
            start, body = int(hunks[n + 1 if reverse else n]), hunks[n + 2]
            rows = [r for r in body.split("\n") if r[:1] in (" ", "+", "-")]
            minus, plus = ("+", "-") if reverse else ("-", "+")
            before = [r[1:] for r in rows if r[0] in (" ", minus)]
            after = [r[1:] for r in rows if r[0] in (" ", plus)]
            spots = sorted(range(len(content) - len(before) + 1), key=lambda i: abs(i - (start - 1 + offset)))
            at = next((i for i in spots if content[i:i + len(before)] == before), None)
            if at is None:
                failed += 1
                out.append(f"Hunk #{n // 3 + 1} FAILED at {start}.")
                continue
            content[at:at + len(before)] = after
            offset += len(after) - len(before)
        out.insert(0, f"{'checking' if dry else 'patching'} file {name}")
        if not dry and not failed:
            shell.state.write_file(shell.state.resolve_path(name), "\n".join(content))
    return CmdOut("\n".join(out), 1 if failed else 0)


_ZIP = "PK-LAB\n"


def zip_(shell, argv):
    opts, pos = _split_args(argv)
    if len(pos) < 2:
        raise Usage("zip error: Nothing to do!", 12)
    archive = pos[0] if "." in pos[0].rsplit("/", 1)[-1] else pos[0] + ".zip"
    path = shell.state.resolve_path(archive)
    existing = shell.state.read_file(path)
    members = json.loads(existing[len(_ZIP):]) if existing and existing.startswith(_ZIP) else {}
    out = []
    for name in pos[1:]:
        full = shell.state.resolve_path(name)
        if shell.state.is_dir(full):
            if "-r" not in opts:
                out.append(f"  adding: {name}/ (stored 0%)")
                continue
            found = [(name.rstrip("/") + p[len(full):], n.get("content", "")) for p, n in sorted(shell.state.vfs.items())
                     if p.startswith(full + "/") and isinstance(n, dict) and n.get("type") == "file"]
        elif shell.state.read_file(full) is not None:
            found = [(name, shell.state.read_file(full))]
        else:
            out.append(f"zip warning: name not matched: {name}")
            continue
        for member, text in found:
            members[member.lstrip("/")] = text
            out.append(f"  adding: {member.lstrip('/')} (deflated 0%)")
    if not members:
        raise Usage("\n".join(out) + "\nzip error: Nothing to do!", 12)
    shell.state.write_file(path, _ZIP + json.dumps(members))
    return "\n".join(out)


def unzip(shell, argv):
    opts, pos = _split_args(argv, ("-d",))
    rest = pos
    if "-d" in pos:  # unzip accepts -d after the archive
        opts += ["-d", pos[pos.index("-d") + 1] if pos.index("-d") + 1 < len(pos) else "."]
        rest = pos[:pos.index("-d")]
    if not rest:
        raise Usage("Usage: unzip [-l] file.zip [-d exdir]", 10)
    text = _read(shell, rest[0], "unzip")
    if not text.startswith(_ZIP):
        raise Usage(f"  End-of-central-directory signature not found. unzip: cannot find zipfile directory in {rest[0]}.", 9)
    members = json.loads(text[len(_ZIP):])
    if "-l" in opts:
        return "  Length      Name\n---------  ----\n" + "\n".join(f"{len(v):>9}  {k}" for k, v in members.items())
    dest = opts[opts.index("-d") + 1] if "-d" in opts else "."
    out = [f"Archive:  {rest[0]}"]
    for name, body in members.items():
        if ".." in name.split("/"):
            continue
        target = shell.state.resolve_path(f"{dest.rstrip('/')}/{name}")
        if shell.state.read_file(target) is not None and "-o" not in opts:
            out.append(f"  skipping: {name} (exists; use -o to overwrite)")
            continue
        shell.state.write_file(target, body)
        out.append(f"  inflating: {name}")
    return "\n".join(out)


def xz(shell, argv):
    prog = argv[0].rsplit("/", 1)[-1]
    opts, pos = _split_args(argv)
    decompress = prog == "unxz" or "-d" in opts
    out = []
    for name in pos:
        text = _read(shell, name, prog)
        path = shell.state.resolve_path(name)
        if decompress:
            if not text.startswith("XZ-LAB\n"):
                raise Usage(f"{prog}: {name}: File format not recognized", 1)
            target, body = path.removesuffix(".xz"), text[len("XZ-LAB\n"):]
        else:
            target, body = path + ".xz", "XZ-LAB\n" + text
        shell.state.write_file(target, body)
        if "-k" not in opts:
            shell.state.vfs.pop(path, None)
    if not pos:
        raise Usage(f"{prog}: this terminal compresses named files only", 1)
    return "\n".join(out)


def wall(shell, argv):
    text = " ".join(argv[1:]) or _stdin(shell).rstrip("\n")
    return f"\nBroadcast message from {shell.state.env.get('USER', 'root')}@{shell.state.hostname}:\n\n{text}"


# ── builtins ─────────────────────────────────────────────────────────────────

def exec_(shell, argv):
    if len(argv) == 1 or argv[1] in ("bash", "sh", "-l", "/bin/bash", "/bin/sh"):
        return ""  # a fresh login shell: nothing to show
    import shlex
    out = shell.run(shlex.join(argv[1:]))
    return CmdOut(out, getattr(shell.state, "last_exit_code", 0) or 0)


def read(shell, argv):
    opts, names = _split_args(argv, ("-p", "-d", "-n"))
    data = _stdin(shell)
    names = names or ["REPLY"]
    if not data:
        return CmdOut("", 1)  # end of input
    words = data.split("\n", 1)[0].split()
    for i, name in enumerate(names):
        shell.state.env[name] = " ".join(words[i:]) if i == len(names) - 1 else words[i] if i < len(words) else ""
    return ""


def mapfile(shell, argv):
    opts, names = _split_args(argv, ("-n", "-s", "-d"))
    name = names[0] if names else "MAPFILE"
    lines = _stdin(shell).splitlines()
    for i, line in enumerate(lines[:2000]):
        shell.state.env[f"{name}[{i}]"] = line
    shell.state.env[name] = lines[0] if lines else ""
    return ""


def local(shell, argv):
    if getattr(shell, "_depth", 1) <= 1:
        raise Usage("bash: local: can only be used in a function", 1)
    for item in argv[1:]:
        if not item.startswith("-"):
            key, _, value = item.partition("=")
            shell.state.env[key] = value
    return ""


def trap(shell, argv):
    traps = store(shell, "traps", {})
    args = argv[1:]
    if args in ([], ["-p"]):
        return "\n".join(f"trap -- '{cmd}' {sig}" for sig, cmd in sorted(traps.items()))
    if args == ["-l"]:
        return " 1) SIGHUP\t 2) SIGINT\t 3) SIGQUIT\t 9) SIGKILL\t15) SIGTERM"
    action, signals = args[0], args[1:]
    if not signals:
        signals, action = [action], "-"
    for sig in signals:
        name = sig if sig in ("EXIT", "ERR", "DEBUG", "RETURN") else "SIG" + sig.removeprefix("SIG")
        if action == "-":
            traps.pop(name, None)
        else:
            traps[name] = action
    return ""


def getopts(shell, argv):
    if len(argv) < 3:
        raise Usage("getopts: usage: getopts optstring name [arg ...]", 2)
    spec, name, args = argv[1], argv[2], argv[3:]
    index = int(shell.state.env.get("OPTIND", "1") or 1)
    if index > len(args) or not args[index - 1].startswith("-") or args[index - 1] in ("-", "--"):
        shell.state.env[name] = "?"
        return CmdOut("", 1)
    opt = args[index - 1][1:2]
    index += 1
    shell.state.env.pop("OPTARG", None)
    if opt not in spec.replace(":", ""):
        shell.state.env.update({name: "?", "OPTIND": str(index)})
        return f"bash: illegal option -- {opt}"
    if f"{opt}:" in spec:
        value = args[index - 2][2:]
        if not value and index <= len(args):
            value, index = args[index - 1], index + 1
        shell.state.env["OPTARG"] = value
    shell.state.env.update({name: opt, "OPTIND": str(index)})
    return ""


COMMANDS = {
    "jq": jq, "yq": yq, "bc": bc, "join": join, "xxd": xxd, "strings": strings, "tree": tree, "timeout": timeout,
    "printenv": printenv, "shuf": shuf, "whereis": whereis, "lsmem": lsmem, "lspci": lspci, "lsusb": lsusb, "patch": patch,
    "zip": zip_, "unzip": unzip, "xz": xz, "unxz": xz, "wall": wall,
    "exec": exec_, "read": read, "mapfile": mapfile, "readarray": mapfile, "local": local, "trap": trap, "getopts": getopts,
}
