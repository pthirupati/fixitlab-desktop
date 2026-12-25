"""Run a learner's bash script for real against hidden test cases (shell-script labs).

The simulated RHEL shell cannot execute control flow, so shell-scripting labs are graded by RUNNING the script:
`run_cases` stages every case (fixture files, arguments, stdin, environment) into a scratch directory, runs
`bash learner.sh ARGS < stdin` for each case with a wall-clock limit, and returns what the script printed, its exit
status and the files it left behind.  The pass/fail decision is made here, in Python, from those observations;
the script is never matched against a string.

Isolation follows `apps.labs.code_exec`: with SANDBOX_DOCKER on, the whole harness runs inside the locked-down
throwaway container (`sandbox_runner.run_in_container("bash", ...)`: no network, read-only root, non-root, capped
CPU/memory/pids) and a missing engine FAILS CLOSED; with it off (dev/CI) it runs in an rlimit-ed subprocess.
A lab is never marked passed when the script could not be run (`CaseResult.ran` is False).
"""
from __future__ import annotations

import base64
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Optional, Union

Expect = Union[str, "re.Pattern[str]", Callable[[str], bool], None]

RUNTIME = "bash"
RUNNER_NAME = "runner.sh"
PER_CASE_SECONDS = 4
# In the emulated shell (common/wasm_sandbox.py) starting a program costs tens of milliseconds, and loops run slower.
PORTABLE_CASE_SECONDS = 30
MAX_OUTPUT = 64 * 1024


@dataclass
class ScriptCase:
    """One hidden test: inputs and what a correct script must do with them."""

    id: str
    task: str                                   # lab task id this case belongs to
    args: list[str] = field(default_factory=list)
    stdin: str = ""
    files: dict[str, Union[str, tuple[str, str]]] = field(default_factory=dict)  # rel path -> content | (content, mode)
    env: dict[str, str] = field(default_factory=dict)
    stdout: Expect = None                       # str: exact (trailing newlines ignored); regex; callable(out)->bool
    stdout_lines: Optional[list[str]] = None    # exact line list, order matters
    rc: Optional[int] = None                    # exact exit status
    rc_nonzero: bool = False
    stderr_nonempty: bool = False
    stderr_empty: bool = False
    files_after: dict[str, Expect] = field(default_factory=dict)   # rel path -> expectation; None => must not exist
    files_unchanged: list[str] = field(default_factory=list)       # fixture paths that must survive byte-for-byte
    why: str = ""                               # learner-safe description of the behaviour under test
    cwd: str = ""                               # sub-directory of the staged tree to run in
    tmp_files: dict[str, str] = field(default_factory=dict)   # staged into $TMPDIR before the run
    tmp_left: Optional[int] = None              # entries expected in $TMPDIR afterwards (None: not checked)
    tmp_keep: list[str] = field(default_factory=list)  # files in $TMPDIR that must still exist afterwards
    capture_tree: bool = False                  # interactive runs: report every file so the caller can sync it back


@dataclass
class CaseResult:
    id: str
    task: str
    ran: bool
    ok: bool
    detail: str = ""


@lru_cache(maxsize=1)
def host_bash() -> tuple[str, int]:
    """(path, major version) of the newest usable bash on this host; ("", 0) when there is none.

    macOS ships bash 3.2 as /bin/bash (no `declare -A`, no `${v,,}`), and an app started from Finder does not have a
    Homebrew directory on PATH, so the usual install locations are tried as well.
    """
    best = ("", 0)
    for path in (shutil.which("bash"), "/opt/homebrew/bin/bash", "/usr/local/bin/bash"):
        if not path or not os.path.isfile(path):
            continue
        try:
            done = subprocess.run([path, "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True, text=True, timeout=5)
            major = int(done.stdout.strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        if major > best[1]:
            best = (path, major)
        if major >= 4:
            break
    return best


def case_seconds() -> int:
    from common import learner_sandbox
    return PORTABLE_CASE_SECONDS if learner_sandbox.portable() else PER_CASE_SECONDS


def _b64(s: Union[str, bytes]) -> str:
    raw = s.encode("utf-8", "surrogateescape") if isinstance(s, str) else s
    return base64.b64encode(raw).decode("ascii")


def _unb64(s: str) -> str:
    return base64.b64decode(s.encode("ascii")).decode("utf-8", "replace")


def build_harness(script_text: str, cases: list[ScriptCase]) -> str:
    """One self-contained bash program; everything it needs is embedded as base64."""
    out: list[str] = [
        "#!/usr/bin/env bash",
        "# FixitLab script-lab harness (generated). Prints @@-framed records; verdicts are decided by the caller.",
        "set -u",
        'ROOT="$(pwd)"',
        'mkdir -p "$ROOT/cases" "$ROOT/tmps"',
        f"printf '%s' {shlex.quote(_b64(script_text))} | base64 -d > \"$ROOT/learner.sh\"",
        'chmod 755 "$ROOT/learner.sh"',
        'dec() { printf "%s" "$1" | base64 -d; }',
        'enc() { base64 | tr -d "\\n"; }',
    ]
    for i, c in enumerate(cases):
        d = f'"$ROOT/cases/{i}"'
        t = f'"$ROOT/tmps/{i}"'
        out.append(f"mkdir -p {d}")
        for rel, spec in c.files.items():
            content, mode = (spec, "644") if isinstance(spec, str) else spec
            out.append(f'f="$(dec {_b64(rel)})"; mkdir -p "$(dirname {d}/"$f")"; '
                       f'printf "%s" {shlex.quote(_b64(content))} | base64 -d > {d}/"$f"; chmod {mode} {d}/"$f"')
        # snapshot the fixtures that must survive
        for rel in c.files_unchanged:
            out.append(f'f="$(dec {_b64(rel)})"; cp -p {d}/"$f" {d}/"$f".__orig 2>/dev/null || true')
        env_prefix = " ".join(f"{k}={shlex.quote(v)}" for k, v in c.env.items() if re.fullmatch(r"[A-Z_][A-Z0-9_]*", k))
        args = " ".join(shlex.quote(a) for a in c.args)
        stdin_b64 = _b64(c.stdin)
        out.append(f"mkdir -p {t}")
        for rel, content in c.tmp_files.items():
            out.append(f'f="$(dec {_b64(rel)})"; printf "%s" {shlex.quote(_b64(content))} | base64 -d > {t}/"$f"')
        cwd_dir = f'{d}/{shlex.quote(c.cwd)}' if c.cwd else d
        out.append(
            f"( cd {cwd_dir} && printf '%s' {shlex.quote(stdin_b64)} | base64 -d > {d}/.stdin && "
            f"{ 'env ' + env_prefix + ' ' if env_prefix else ''}"
            f"TMPDIR={t} \"$BASH\" \"$ROOT/learner.sh\" {args} < {d}/.stdin > {d}/.stdout 2> {d}/.stderr; echo $? > {d}/.rc ) &"
        )
        out.append("pid=$!")
        out.append(f"( sleep {case_seconds()}; kill -9 $pid 2>/dev/null; pkill -9 -P $pid 2>/dev/null ) >/dev/null 2>&1 &")
        out.append("killer=$!")
        out.append('wait $pid 2>/dev/null; kill $killer 2>/dev/null; wait $killer 2>/dev/null')
        out.append(f'if [ -f {d}/.rc ]; then rc="$(cat {d}/.rc)"; else rc=TIMEOUT; fi')
        out.append(f'echo "@@CASE {i} $rc"')
        out.append(f'echo "@@OUT $(head -c {MAX_OUTPUT} {d}/.stdout 2>/dev/null | enc)"')
        out.append(f'echo "@@ERR $(head -c {MAX_OUTPUT} {d}/.stderr 2>/dev/null | enc)"')
        want = set(c.files_after) | set(c.files_unchanged)
        for rel in sorted(want):
            out.append(
                f'f="$(dec {_b64(rel)})"; if [ -e {d}/"$f" ]; then echo "@@FILE {_b64(rel)} $(head -c {MAX_OUTPUT} {d}/"$f" | enc)"; '
                f'else echo "@@FILE {_b64(rel)} -"; fi'
            )
        for rel in c.files_unchanged:
            out.append(
                f'f="$(dec {_b64(rel)})"; if cmp -s {d}/"$f" {d}/"$f".__orig; then echo "@@SAME {_b64(rel)} 1"; '
                f'else echo "@@SAME {_b64(rel)} 0"; fi'
            )
        out.append(f'echo "@@LEFT {i} $(ls -A {t} 2>/dev/null | wc -l | tr -d " ")"')
        for rel in c.tmp_keep:
            out.append(f'f="$(dec {_b64(rel)})"; if [ -e {t}/"$f" ]; then echo "@@TK {_b64(rel)} 1"; else echo "@@TK {_b64(rel)} 0"; fi')
        if c.capture_tree:
            out.append(f'( cd {d} && find . -type f ! -name ".stdin" ! -name ".stdout" ! -name ".stderr" ! -name ".rc" ! -name "*.__orig" | head -300 | '
                       f'while IFS= read -r f; do echo "@@T $(printf "%s" "$f" | enc) $(head -c 200000 "$f" | enc)"; done )')
        out.append(f'echo "@@END {i}"')
    out.append('echo "@@DONE"')
    return "\n".join(out) + "\n"


def _parse(stdout: str, n: int) -> dict[int, dict]:
    recs: dict[int, dict] = {}
    cur: Optional[dict] = None
    for line in stdout.splitlines():
        m = re.match(r"^@@CASE (\d+) (\S+)$", line)
        if m:
            cur = {"rc": m.group(2), "files": {}, "same": {}, "left": 0, "out": "", "err": ""}
            recs[int(m.group(1))] = cur
            continue
        if cur is None:
            continue
        if line.startswith("@@OUT"):
            cur["out"] = _unb64(line[6:].strip()) if len(line) > 6 else ""
        elif line.startswith("@@ERR"):
            cur["err"] = _unb64(line[6:].strip()) if len(line) > 6 else ""
        elif line.startswith("@@FILE "):
            _, rel, rest = (line.split(" ", 2) + [""])[:3]
            cur["files"][_unb64(rel)] = None if rest.strip() == "-" else _unb64(rest.strip())
        elif line.startswith("@@SAME "):
            _, rel, flag = line.split(" ")
            cur["same"][_unb64(rel)] = flag == "1"
        elif line.startswith("@@LEFT "):
            cur["left"] = int(line.split(" ")[2] or 0)
        elif line.startswith("@@TK "):
            _, rel, flag = line.split(" ")
            cur.setdefault("tmpkeep", {})[_unb64(rel)] = flag == "1"
        elif line.startswith("@@T "):
            parts = line.split(" ", 2)
            cur.setdefault("tree", {})[_unb64(parts[1])] = _unb64(parts[2]) if len(parts) > 2 and parts[2].strip() else ""
    return recs


def _matches(expect: Expect, text: str) -> bool:
    if expect is None:
        return True
    if callable(expect) and not isinstance(expect, str):
        try:
            return bool(expect(text))
        except Exception:  # noqa: BLE001
            return False
    if hasattr(expect, "search"):
        return bool(expect.search(text))
    return text.rstrip("\n") == str(expect).rstrip("\n")


def evaluate(case: ScriptCase, rec: dict) -> CaseResult:
    why = case.why or case.id
    if rec["rc"] == "TIMEOUT":
        return CaseResult(case.id, case.task, True, False, f"{why}: the script did not finish within {case_seconds()}s")
    rc = int(rec["rc"]) if rec["rc"].lstrip("-").isdigit() else -1
    out, err = rec["out"], rec["err"]
    if case.rc is not None and rc != case.rc:
        return CaseResult(case.id, case.task, True, False, f"{why}: exit status {rc}, expected {case.rc}")
    if case.rc_nonzero and rc == 0:
        return CaseResult(case.id, case.task, True, False, f"{why}: exited 0 but the input is invalid; it must fail")
    if case.stdout_lines is not None:
        got = out.rstrip("\n").split("\n") if out.strip("\n") else []
        if got != case.stdout_lines:
            return CaseResult(case.id, case.task, True, False,
                              f"{why}: stdout has {len(got)} line(s), expected {len(case.stdout_lines)} "
                              f"(first difference near line {_first_diff(got, case.stdout_lines)})")
    if not _matches(case.stdout, out):
        return CaseResult(case.id, case.task, True, False, f"{why}: stdout does not match what the input requires")
    if case.stderr_nonempty and not err.strip():
        return CaseResult(case.id, case.task, True, False, f"{why}: nothing was written to stderr")
    if case.stderr_empty and err.strip():
        return CaseResult(case.id, case.task, True, False, f"{why}: unexpected stderr output: {err.strip()[:120]}")
    for rel, expect in case.files_after.items():
        got = rec["files"].get(rel)
        if expect is None:
            if got is not None:
                return CaseResult(case.id, case.task, True, False, f"{why}: {rel} should not exist")
        elif got is None or not _matches(expect, got):
            return CaseResult(case.id, case.task, True, False, f"{why}: {rel} is missing or has the wrong content")
    for rel in case.files_unchanged:
        if not rec["same"].get(rel, False):
            return CaseResult(case.id, case.task, True, False, f"{why}: {rel} was modified or deleted")
    for rel in case.tmp_keep:
        if not rec.get("tmpkeep", {}).get(rel, False):
            return CaseResult(case.id, case.task, True, False, f"{why}: {rel} was removed from $TMPDIR")
    if case.tmp_left is not None and rec["left"] != case.tmp_left:
        return CaseResult(case.id, case.task, True, False,
                          f"{why}: {rec['left'] - case.tmp_left:+d} leftover entr{'y' if abs(rec['left'] - case.tmp_left) == 1 else 'ies'} in $TMPDIR after the script exited")
    return CaseResult(case.id, case.task, True, True, "")


def _first_diff(a: list[str], b: list[str]) -> int:
    for i in range(max(len(a), len(b))):
        if i >= len(a) or i >= len(b) or a[i] != b[i]:
            return i + 1
    return 0


def runtime_available() -> tuple[bool, str]:
    """(ok, reason). Fails closed when production requires the container and it is unreachable."""
    try:
        from apps.labs import sandbox_runner
        if sandbox_runner.docker_sandbox_enabled():
            if sandbox_runner.docker_runtime_available():
                return True, ""
            return False, "the script sandbox is unavailable right now; your script was not run"
    except Exception:  # noqa: BLE001
        pass
    from common import learner_sandbox
    why = learner_sandbox.refusal("shell")
    if why:
        return False, why
    from apps.labs import code_exec
    if not code_exec._inprocess_grading_allowed():  # noqa: SLF001
        return False, "script execution is disabled on this server; your script was not run"
    return bool(shell()[0]), "bash is not installed on the grading host"


def shell() -> tuple[str, int]:
    """(program, major version) that runs the harness: the emulated machine's bash, else this computer's."""
    from common import learner_sandbox
    return ("bash", 5) if learner_sandbox.portable() else host_bash()


def run_cases(script_text: str, cases: list[ScriptCase], *, timeout: Optional[int] = None,
              min_bash: int = 3) -> list[CaseResult]:
    """Run every case; returns one CaseResult each.  `ran=False` results are never passes."""
    ok, why = runtime_available()
    old_bash = ""
    if ok and min_bash > 3:
        from apps.labs import sandbox_runner
        if not sandbox_runner.docker_sandbox_enabled() and shell()[1] < min_bash:
            # Grading is by behaviour, so a portable script (tr, awk, sort) can still pass: run it, and say why
            # newer syntax fails here.
            old_bash = (f" (this computer only has bash {shell()[1]}, so bash {min_bash} features are not available: "
                        "use tr/awk/sort, or install a newer bash, on macOS `brew install bash`)")
    if not ok:
        return [CaseResult(c.id, c.task, False, False, why) for c in cases]
    if not (script_text or "").strip():
        return [CaseResult(c.id, c.task, True, False, "the script is empty") for c in cases]
    from apps.labs import code_exec
    harness = build_harness(script_text, cases)
    total = timeout or (PER_CASE_SECONDS * len(cases) + 10)
    if not timeout:
        from common import learner_sandbox
        if learner_sandbox.portable():
            total = max(total, 150)
    workdir = tempfile.mkdtemp(prefix="fixitlab_sh_")
    try:
        path = os.path.join(workdir, RUNNER_NAME)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(harness)
        bash = shell()[0] or "bash"
        try:
            rc, stdout, stderr, timed_out = code_exec._execute(  # noqa: SLF001
                RUNTIME, harness, RUNNER_NAME, [bash, RUNNER_NAME], workdir, total, limit_address_space=False, limit_processes=False)
        except code_exec.InProcessExecutionForbidden:
            return [CaseResult(c.id, c.task, False, False,
                               "the script sandbox is unavailable right now; your script was not run") for c in cases]
        if timed_out or "@@DONE" not in (stdout or ""):
            return [CaseResult(c.id, c.task, True, False,
                               "the script ran past its time limit or crashed the test harness") for c in cases]
        recs = _parse(stdout, len(cases))
        results = []
        for i, c in enumerate(cases):
            rec = recs.get(i)
            results.append(evaluate(c, rec) if rec else CaseResult(c.id, c.task, True, False, "no result recorded"))
        if old_bash:
            for r in results:
                if not r.ok:
                    r.detail += old_bash
        return results
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def run_once(script_text: str, args: list[str], files: dict[str, str], stdin: str = "", timeout: int = 15,
             cwd: str = "", env: Optional[dict] = None):
    """Interactive `bash script.sh args` from the lab terminal.

    Returns (ran, rc, stdout, stderr, why, tree) where `tree` maps every file left in the staged directory
    (relative path) to its content, so the caller can mirror the script's file effects back into the terminal's
    filesystem."""
    case = ScriptCase(id="interactive", task="", args=args, files=dict(files), stdin=stdin, cwd=cwd, env=env or {},
                      capture_tree=True)
    ok, why = runtime_available()
    if not ok:
        return False, 126, "", "", why, {}
    from apps.labs import code_exec
    harness = build_harness(script_text, [case])
    workdir = tempfile.mkdtemp(prefix="fixitlab_sh_")
    try:
        with open(os.path.join(workdir, RUNNER_NAME), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(harness)
        bash = shell()[0] or "bash"
        try:
            _rc, stdout, _e, timed_out = code_exec._execute(  # noqa: SLF001
                RUNTIME, harness, RUNNER_NAME, [bash, RUNNER_NAME], workdir, timeout, limit_address_space=False,
                limit_processes=False)
        except code_exec.InProcessExecutionForbidden:
            return False, 126, "", "", "the script sandbox is unavailable right now; your script was not run", {}
        recs = _parse(stdout or "", 1)
        rec = recs.get(0)
        if timed_out or not rec:
            return True, 124, "", "", "timed out", {}
        rc = int(rec["rc"]) if rec["rc"].lstrip("-").isdigit() else 124
        return True, rc, rec["out"], rec["err"], "", rec.get("tree", {})
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
