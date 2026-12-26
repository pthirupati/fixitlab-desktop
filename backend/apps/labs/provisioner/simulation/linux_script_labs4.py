"""Shell-scripting labs 25-30 (advanced): retry with backoff, CSV to JSON, step runners and set -e, directory comparison, NUL-safe cleanup,
argument arrays.  Same contract as linux_script_labs.py (the learner's script is RUN against hidden cases).
"""
from __future__ import annotations

import re

from .linux_script_labs import _fixture_words
from .linux_script_labs2 import register_specs
from .script_runner import ScriptCase

# =========================================================================== S25 retry with backoff
S25_STARTER = '''#!/bin/bash
# retry.sh N CMD...
"$@"
'''
S25_SOLUTION = '''#!/bin/bash
usage() { echo "usage: retry.sh N CMD..." >&2; exit 64; }
[ "$#" -ge 2 ] || usage
max=$1
shift
case $max in ''|*[!0-9]*|0) usage ;; esac
delay=${RETRY_DELAY:-0.05}
attempt=1
status=0
while :; do
  echo "attempt $attempt"
  "$@"
  status=$?
  [ "$status" -eq 0 ] && exit 0
  if [ "$attempt" -ge "$max" ]; then
    echo "giving up after $attempt attempts (last status $status)" >&2
    exit "$status"
  fi
  sleep "$delay"
  delay=$(awk -v d="$delay" 'BEGIN { printf "%.3f", d * 2 }')
  attempt=$((attempt + 1))
done
'''


def _flaky(succeed_on: int) -> str:
    return ("#!/bin/bash\nn=0\n[ -f count ] && n=$(cat count)\nn=$((n + 1))\necho $n > count\n"
            f"if [ \"$n\" -ge {succeed_on} ]; then echo flaky-ok; exit 0; fi\necho flaky-fail >&2\nexit 3\n")


def _s25_cases(rng):
    k = rng.randint(2, 3)
    return [
        ScriptCase("first", "t1", args=["3", "true"], env={"RETRY_DELAY": "0.01"}, stdout="attempt 1", rc=0, why="a command that succeeds immediately runs once"),
        ScriptCase("eventually", "t2", args=["5", "bash", "flaky.sh"], files={"flaky.sh": (_flaky(k), "755")}, env={"RETRY_DELAY": "0.01"}, rc=0,
                   stdout=lambda o: o.splitlines()[-1] == "flaky-ok" and f"attempt {k}" in o and f"attempt {k + 1}" not in o,
                   files_after={"count": f"{k}\n"}, why="retries until the command succeeds and stops there"),
        ScriptCase("give-up", "t3", args=["3", "bash", "flaky.sh"], files={"flaky.sh": (_flaky(99), "755")}, env={"RETRY_DELAY": "0.01"}, rc=3, stderr_nonempty=True,
                   files_after={"count": "3\n"}, why="exactly N attempts, then the command's last status and a message on stderr"),
        ScriptCase("status-kept", "t3", args=["2", "sh", "-c", "exit 42"], env={"RETRY_DELAY": "0.01"}, rc=42, stderr_nonempty=True, why="the last exit status is preserved"),
        ScriptCase("backoff", "t4", args=["4", "false"], env={"RETRY_DELAY": "0.3"}, rc=1, stderr_nonempty=True,
                   stdout=lambda o: o.count("attempt") == 4, why="delays grow: 4 attempts with a 0.3s base fit the time limit only if the wait is doubled, not tripled"),
        ScriptCase("bad-n", "t4", args=["x", "true"], rc=64, stderr_nonempty=True, stdout="", why="N must be a positive number"),
        ScriptCase("no-cmd", "t4", args=["3"], rc=64, stderr_nonempty=True, stdout="", why="a command is required"),
        ScriptCase("args-spaces", "t4", args=["2", "echo", "a  b"], env={"RETRY_DELAY": "0.01"}, stdout_lines=["attempt 1", "a  b"], rc=0, why="arguments with spaces are passed unchanged"),
    ]


S25_README = """retry.sh N CMD...

Run CMD with its arguments up to N times.  Before each run print   attempt <k>   (k = 1, 2, ...) on stdout.
Stop at the first success and exit 0.  After a failure wait RETRY_DELAY seconds (default 0.05; a decimal), then DOUBLE the delay for the next wait.
After N failed attempts print   giving up after N attempts (last status S)   on stderr and exit with the command's last status.
N must be a positive integer and a command must be given (usage on stderr, exit 64).  The command's own arguments must be passed through unchanged.
"""


def _s25_samples(rng):
    return {"flaky.sh": (_flaky(3), "755")[0]}


# =========================================================================== S26 CSV to JSON
S26_STARTER = '''#!/bin/bash
# csv2json.sh FILE
awk -F, 'NR==1 {for (i=1;i<=NF;i++) h[i]=$i; next} {printf "{"; for (i=1;i<=NF;i++) printf "%s:%s,", h[i], $i; print "}"}' $1
'''
S26_SOLUTION = '''#!/bin/bash
usage() { echo "usage: csv2json.sh FILE" >&2; exit 64; }
[ "$#" -eq 1 ] || usage
[ -r "$1" ] || { echo "csv2json: cannot read $1" >&2; exit 66; }
awk -F, '
  function esc(s) { gsub(/\\\\/, "\\\\\\\\", s); gsub(/"/, "\\\\\\"", s); sub(/\\r$/, "", s); return s }
  NR == 1 { n = NF; for (i = 1; i <= NF; i++) h[i] = esc($i); next }
  NF == 0 { next }
  {
    if (NF != n) { bad = NR; exit 65 }
    row[++rows] = $0
    for (i = 1; i <= NF; i++) cell[rows, i] = esc($i)
  }
  END {
    if (bad) { printf "csv2json: line %d has the wrong number of fields\\n", bad > "/dev/stderr"; exit 65 }
    if (NR == 0) { print "[]"; exit 0 }
    print "["
    for (r = 1; r <= rows; r++) {
      printf "  {"
      for (i = 1; i <= n; i++) printf "%s\\"%s\\": \\"%s\\"", (i > 1 ? ", " : ""), h[i], cell[r, i]
      printf "}%s\\n", (r < rows ? "," : "")
    }
    print "]"
  }' "$1"
exit $?
'''


def _s26_cases(rng):
    w = _fixture_words(rng, 6)
    csv = f"name,city,note\n{w[0]},{w[1]},plain\n{w[2]},{w[3]},say \"hi\"\n{w[4]},{w[5]},back\\slash\n"
    exp = (f'[\n  {{"name": "{w[0]}", "city": "{w[1]}", "note": "plain"}},\n  {{"name": "{w[2]}", "city": "{w[3]}", "note": "say \\"hi\\""}},\n'
           f'  {{"name": "{w[4]}", "city": "{w[5]}", "note": "back\\\\slash"}}\n]')
    return [
        ScriptCase("basic", "t1", args=["d.csv"], files={"d.csv": f"a,b\n{w[0]},{w[1]}\n"}, stdout_lines=["[", f'  {{"a": "{w[0]}", "b": "{w[1]}"}}', "]"], rc=0,
                   why="one object per row, keys from the header, all values as strings"),
        ScriptCase("escape", "t2", args=["d.csv"], files={"d.csv": csv}, stdout=exp, rc=0, why="quotes and backslashes in values are escaped; commas separate objects"),
        ScriptCase("header-only", "t3", args=["d.csv"], files={"d.csv": "a,b\n"}, stdout_lines=["[", "]"], rc=0, why="a header without rows is an empty array"),
        ScriptCase("empty-file", "t3", args=["d.csv"], files={"d.csv": ""}, stdout="[]", rc=0, why="an empty file is []"),
        ScriptCase("no-newline", "t3", args=["d.csv"], files={"d.csv": "a,b\n1,2"}, stdout_lines=["[", '  {"a": "1", "b": "2"}', "]"], rc=0, why="no newline after the last row"),
        ScriptCase("crlf", "t3", args=["d.csv"], files={"d.csv": "a,b\r\n1,2\r\n"}, stdout_lines=["[", '  {"a": "1", "b": "2"}', "]"], rc=0, why="Windows line endings"),
        ScriptCase("ragged", "t4", args=["d.csv"], files={"d.csv": "a,b\n1,2,3\n"}, rc=65, stderr_nonempty=True, stdout="", why="a row with the wrong number of fields"),
        ScriptCase("missing", "t4", args=["nope.csv"], rc=66, stderr_nonempty=True, stdout="", why="unreadable file"),
        ScriptCase("untouched", "constraint", args=["d.csv"], files={"d.csv": csv}, files_unchanged=["d.csv"], why="the CSV is only read"),
    ]


S26_README = """csv2json.sh FILE       (simple CSV: comma separated, first line is the header, no quoted commas)

Print a JSON array with one object per data row.  Keys come from the header; every value is a JSON string.
Exact layout:  the line [  then each object on its own line indented by two spaces as  {"key": "value", "key2": "value2"}  followed by a comma
except after the last one, then the line ].  No data rows -> the two lines [ and ]; an empty file -> [] on one line.
Escape " and \\ in keys and values; strip a trailing carriage return.  A row with a different number of fields than the header:
message on stderr, exit 65, nothing on stdout.  Unreadable FILE: stderr, exit 66.
"""


def _s26_samples(rng):
    return {"people.csv": "name,city\nAda,London\nGrace,New York\n"}


# =========================================================================== S27 step runner with set -e semantics
S27_STARTER = '''#!/bin/bash
# runsteps.sh FILE   (lines: "name: command", a leading "-" on the name means: failure is allowed)
while read -r line; do
  name=${line%%:*}
  cmd=${line#*: }
  bash -c "$cmd"
  echo "done $name"
done < $1
'''
S27_SOLUTION = '''#!/bin/bash
usage() { echo "usage: runsteps.sh FILE" >&2; exit 64; }
[ "$#" -eq 1 ] || usage
[ -r "$1" ] || { echo "runsteps: cannot read $1" >&2; exit 66; }
while IFS= read -r line || [ -n "$line" ]; do
  case $line in ''|'#'*) continue ;; esac
  name=${line%%:*}
  cmd=${line#*:}
  cmd=${cmd# }
  optional=0
  case $name in -*) optional=1; name=${name#-} ;; esac
  bash -c "$cmd" </dev/null
  rc=$?
  if [ "$rc" -eq 0 ]; then
    echo "ok $name"
  elif [ "$optional" -eq 1 ]; then
    echo "failed (ignored) $name status $rc"
  else
    echo "step $name failed (status $rc)" >&2
    exit "$rc"
  fi
done < "$1"
exit 0
'''


def _s27_cases(rng):
    return [
        ScriptCase("all-ok", "t1", args=["steps.txt"], files={"steps.txt": "build: echo building\ntest: true\npackage: echo pack > out.txt\n"}, stdout_lines=["building", "ok build", "ok test", "ok package"], rc=0,
                   files_after={"out.txt": "pack\n"}, why="runs each step in order and reports it"),
        ScriptCase("stop", "t2", args=["steps.txt"], files={"steps.txt": "build: true\ntest: exit 3\npackage: echo should-not-run > out.txt\n"}, stdout_lines=["ok build"], rc=3, stderr_nonempty=True,
                   files_after={"out.txt": None}, why="stops at the first failing step, exits with its status and names it on stderr"),
        ScriptCase("optional", "t3", args=["steps.txt"], files={"steps.txt": "-lint: exit 2\nbuild: true\n"}, stdout_lines=["failed (ignored) lint status 2", "ok build"], rc=0,
                   why="a step whose name starts with - may fail"),
        ScriptCase("colon-cmd", "t3", args=["steps.txt"], files={"steps.txt": "show: echo a:b:c\n"}, stdout_lines=["a:b:c", "ok show"], rc=0, why="only the first colon splits name and command"),
        ScriptCase("blank-comment", "t4", args=["steps.txt"], files={"steps.txt": "# plan\n\nbuild: true\n"}, stdout_lines=["ok build"], rc=0, why="comments and blank lines are skipped"),
        ScriptCase("stdin-safe", "t4", args=["steps.txt"], files={"steps.txt": "a: cat > /dev/null\nb: true\n"}, stdout_lines=["ok a", "ok b"], rc=0,
                   why="a step that reads stdin must not swallow the remaining step lines"),
        ScriptCase("no-newline", "t4", args=["steps.txt"], files={"steps.txt": "a: true\nb: echo last"}, stdout_lines=["ok a", "last", "ok b"], rc=0, why="last line without a newline"),
        ScriptCase("missing", "t4", args=["nope.txt"], rc=66, stderr_nonempty=True, stdout="", why="unreadable file"),
    ]


S27_README = """runsteps.sh FILE        (lines:  name: command     a leading - on the name means the step may fail)

Run the steps in order, each with   bash -c "<command>"   (stdin from /dev/null so a step cannot eat the step list).
Success: print   ok <name>.   Failure of a normal step: print   step <name> failed (status N)   on stderr, STOP and exit with N.
Failure of a "-name" step: print   failed (ignored) <name> status N   on stdout and continue.  Comment (#) and blank lines are skipped.
Only the first colon splits name and command.  Unreadable FILE: stderr, exit 66.  Wrong argument count: usage, exit 64.
"""


def _s27_samples(rng):
    return {"steps.txt": "build: echo building\ntest: true\n"}


# =========================================================================== S28 directory comparison
S28_STARTER = '''#!/bin/bash
# dirdiff.sh DIR1 DIR2
diff -r $1 $2
'''
S28_SOLUTION = '''#!/bin/bash
usage() { echo "usage: dirdiff.sh DIR1 DIR2" >&2; exit 64; }
[ "$#" -eq 2 ] || usage
a=$1 b=$2
for d in "$a" "$b"; do
  [ -d "$d" ] || { echo "dirdiff: not a directory: $d" >&2; exit 66; }
done
differ=0
list() {
  shopt -s dotglob nullglob
  for f in "$1"/*; do
    [ -f "$f" ] && printf '%s\\n' "${f##*/}"
  done | LC_ALL=C sort
}
tmpa=$(mktemp "${TMPDIR:-/tmp}/dd.XXXXXX") || exit 1
tmpb=$(mktemp "${TMPDIR:-/tmp}/dd.XXXXXX") || exit 1
trap 'rm -f "$tmpa" "$tmpb"' EXIT
list "$a" > "$tmpa"
list "$b" > "$tmpb"
{
  LC_ALL=C comm -23 "$tmpa" "$tmpb" | while IFS= read -r f; do printf '%s\\t%s\\n' "$f" "< $f"; done
  LC_ALL=C comm -13 "$tmpa" "$tmpb" | while IFS= read -r f; do printf '%s\\t%s\\n' "$f" "> $f"; done
  LC_ALL=C comm -12 "$tmpa" "$tmpb" | while IFS= read -r f; do
    cmp -s -- "$a/$f" "$b/$f" || printf '%s\\t%s\\n' "$f" "! $f"
  done
} | LC_ALL=C sort -t "$(printf '\\t')" -k1,1 | cut -f2- > "$tmpa.out"
cat "$tmpa.out"
[ -s "$tmpa.out" ] && differ=1
rm -f "$tmpa.out"
exit "$differ"
'''


def _s28_cases(rng):
    w = _fixture_words(rng, 6)
    files = {f"one/{w[0]}.txt": "same\n", f"two/{w[0]}.txt": "same\n", f"one/{w[1]}.txt": "left only\n", f"two/{w[2]}.txt": "right only\n",
             f"one/{w[3]} report.txt": "v1\n", f"two/{w[3]} report.txt": "v2\n", "one/sub/deep.txt": "d", "two/sub/other.txt": "o"}
    exp = sorted([f"< {w[1]}.txt", f"> {w[2]}.txt", f"! {w[3]} report.txt"], key=lambda s: s[2:])
    return [
        ScriptCase("diff", "t1", args=["one", "two"], files=files, stdout_lines=exp, rc=1, why="only-left (<), only-right (>) and changed (!) files sorted by name, status 1"),
        ScriptCase("identical", "t2", args=["one", "two"], files={"one/a": "x", "two/a": "x"}, stdout="", rc=0, why="identical directories print nothing and exit 0"),
        ScriptCase("spaces", "t3", args=["one", "two"], files={"one/my file.txt": "1", "two/my file.txt": "2"}, stdout_lines=["! my file.txt"], rc=1, why="names with spaces"),
        ScriptCase("top-level-only", "t3", args=["one", "two"], files={"one/sub/x": "1", "two/other/y": "2"}, stdout="", rc=0, why="sub-directories are ignored (regular files directly inside only)"),
        ScriptCase("bad-dir", "t4", args=["one", "nope"], files={"one/a": "x"}, rc=66, stderr_nonempty=True, stdout="", why="a missing directory"),
        ScriptCase("usage", "t4", args=["one"], rc=64, stderr_nonempty=True, stdout="", why="wrong argument count"),
        ScriptCase("tmp-clean", "t4", args=["one", "two"], files=files, rc=1, tmp_left=0, why="no temporary files are left in $TMPDIR"),
        ScriptCase("untouched", "constraint", args=["one", "two"], files=files, files_unchanged=[f"one/{w[0]}.txt", f"two/{w[2]}.txt"], why="the directories are only read"),
    ]


S28_README = """dirdiff.sh DIR1 DIR2

Compare the regular files that sit DIRECTLY inside the two directories (no recursion; sub-directories are ignored) and print one line per difference,
ordered by file name (byte order):
   < NAME     only in DIR1
   > NAME     only in DIR2
   ! NAME     in both with different content
Names may contain spaces.  Exit status 1 if anything was printed, else 0.  A missing directory: stderr, exit 66.  Wrong argument count: usage, 64.
Leave nothing behind in $TMPDIR.
"""


def _s28_samples(rng):
    return {"one/a.txt": "1\n", "one/b.txt": "b\n", "two/a.txt": "2\n", "two/c.txt": "c\n"}


# =========================================================================== S29 NUL-safe cleanup with dry run
S29_STARTER = '''#!/bin/bash
# prune_empty.sh [-n] DIR
find $1 -size 0 | xargs rm
'''
S29_SOLUTION = '''#!/bin/bash
usage() { echo "usage: prune_empty.sh [-n] DIR" >&2; exit 64; }
dry=0
if [ "${1:-}" = "-n" ]; then dry=1; shift; fi
[ "$#" -eq 1 ] || usage
dir=$1
[ -d "$dir" ] || { echo "prune_empty: not a directory: $dir" >&2; exit 66; }
count=0
while IFS= read -r -d '' f; do
  if [ "$dry" -eq 1 ]; then
    printf 'would remove %s\\n' "$f"
  else
    rm -f -- "$f"
    printf 'removed %s\\n' "$f"
  fi
  count=$((count + 1))
done < <(find "$dir" -type f -size 0 -print0 | LC_ALL=C sort -z)
if [ "$dry" -eq 1 ]; then
  echo "would remove $count file(s)"
else
  echo "removed $count file(s)"
fi
'''


def _s29_cases(rng):
    w = _fixture_words(rng, 6)
    files = {f"d/{w[0]}.log": "", f"d/{w[1]} space.log": "", f"d/{w[2]}.log": "keep\n", f"d/sub/{w[3]}.log": "", f"d/sub/{w[4]}.txt": "data\n", f"d/empty dir/{w[5]}": ""}
    kept = {f"d/{w[2]}.log": "keep\n", f"d/sub/{w[4]}.txt": "data\n"}
    gone = [f"d/{w[0]}.log", f"d/{w[1]} space.log", f"d/sub/{w[3]}.log", f"d/empty dir/{w[5]}"]
    allp = sorted(gone)
    return [
        ScriptCase("remove", "t1", args=["d"], files=files, stdout_lines=[*(f"removed {p}" for p in allp), "removed 4 file(s)"], rc=0,
                   files_after={**kept, **{g: None for g in gone}}, why="removes zero-length regular files recursively, sorted, with a summary; others are untouched"),
        ScriptCase("dry", "t2", args=["-n", "d"], files=files, stdout_lines=[*(f"would remove {p}" for p in allp), "would remove 4 file(s)"], rc=0,
                   files_after={**kept, **{g: "" for g in gone}}, why="-n only reports, nothing is removed"),
        ScriptCase("none", "t3", args=["d"], files={"d/a": "x\n"}, stdout="removed 0 file(s)", rc=0, files_after={"d/a": "x\n"}, why="nothing to remove"),
        ScriptCase("newline-name", "t3", args=["d"], files={"d/odd\nname": "", "d/ok": "x"}, stdout=lambda o: o.rstrip("\n").endswith("removed 1 file(s)"), rc=0,
                   files_after={"d/odd\nname": None, "d/ok": "x"}, why="a name containing a newline is one file"),
        ScriptCase("dash-name", "t3", args=["d"], files={"d/-rf": "", "d/keep": "x"}, stdout=lambda o: "removed 1 file(s)" in o, rc=0, files_after={"d/-rf": None, "d/keep": "x"},
                   why="a name starting with a dash is not an option"),
        ScriptCase("dirs-stay", "t3", args=["d"], files={"d/sub/x": ""}, rc=0, files_after={"d/sub/x": None}, why="empty directories are kept (only files are removed)"),
        ScriptCase("bad-dir", "t4", args=["nope"], rc=66, stderr_nonempty=True, stdout="", why="a missing directory"),
        ScriptCase("usage", "t4", args=[], rc=64, stderr_nonempty=True, stdout="", why="no argument"),
        ScriptCase("untouched", "constraint", args=["-n", "d"], files=files, files_unchanged=[g for g in gone[:2]], why="a dry run changes nothing"),
    ]


S29_README = """prune_empty.sh [-n] DIR

Remove every zero-length REGULAR file under DIR (recursively); keep directories and non-empty files.  For each file print   removed <path>   in byte order
of the path, then   removed <N> file(s).  With -n (first argument) only report: lines   would remove <path>   and   would remove <N> file(s)   and remove nothing.
File names may contain spaces, newlines or start with a dash.  Missing DIR: stderr, exit 66.  Wrong arguments: usage, exit 64.
"""


def _s29_samples(rng):
    return {"cache/a.tmp": "", "cache/b.tmp": "data\n", "cache/old/c.tmp": ""}


# =========================================================================== S30 arrays for argument lists
S30_STARTER = '''#!/bin/bash
# mkcmd.sh [-v] [-o OUT] FILE...    prints the tar command it would run
args="-cf $OUT"
for f in "$@"; do
  args="$args $f"
done
echo tar $args
'''
S30_SOLUTION = '''#!/bin/bash
usage() { echo "usage: mkcmd.sh [-v] [-o OUT] FILE..." >&2; exit 64; }
verbose=0
out=backup.tar
while getopts ":vo:" opt; do
  case $opt in
    v) verbose=1 ;;
    o) out=$OPTARG ;;
    *) usage ;;
  esac
done
shift $((OPTIND - 1))
[ "$#" -ge 1 ] || usage
cmd=(tar)
[ "$verbose" -eq 1 ] && cmd+=(-v)
cmd+=(-cf "$out" --)
for f in "$@"; do
  [ -e "$f" ] || { echo "mkcmd: no such file: $f" >&2; exit 66; }
  cmd+=("$f")
done
for a in "${cmd[@]}"; do
  printf 'arg: %s\\n' "$a"
done
'''


def _s30_cases(rng):
    w = _fixture_words(rng, 4)
    files = {f"{w[0]}.txt": "a", f"{w[1]} notes.txt": "b", "-odd": "c", f"{w[2]}*": "d"}
    return [
        ScriptCase("basic", "t1", args=[f"{w[0]}.txt"], files=files, stdout_lines=["arg: tar", "arg: -cf", "arg: backup.tar", "arg: --", f"arg: {w[0]}.txt"], rc=0,
                   why="default archive name, options end with --"),
        ScriptCase("spaces", "t2", args=[f"{w[1]} notes.txt", f"{w[0]}.txt"], files=files,
                   stdout_lines=["arg: tar", "arg: -cf", "arg: backup.tar", "arg: --", f"arg: {w[1]} notes.txt", f"arg: {w[0]}.txt"], rc=0, why="a file name with spaces is ONE argument"),
        ScriptCase("options", "t3", args=["-v", "-o", "my out.tar", f"{w[0]}.txt"], files=files,
                   stdout_lines=["arg: tar", "arg: -v", "arg: -cf", "arg: my out.tar", "arg: --", f"arg: {w[0]}.txt"], rc=0, why="-v and -o OUT (with a space in OUT)"),
        ScriptCase("dash-file", "t3", args=["--", "-odd"], files=files, stdout_lines=["arg: tar", "arg: -cf", "arg: backup.tar", "arg: --", "arg: -odd"], rc=0,
                   why="a file named -odd after --"),
        ScriptCase("glob-char", "t3", args=[f"{w[2]}*"], files=files, stdout_lines=["arg: tar", "arg: -cf", "arg: backup.tar", "arg: --", f"arg: {w[2]}*"], rc=0,
                   why="a literal * in a name is not expanded"),
        ScriptCase("missing", "t4", args=["nope"], files=files, rc=66, stderr_nonempty=True, stdout="", why="a file that does not exist"),
        ScriptCase("usage", "t4", args=["-v"], rc=64, stderr_nonempty=True, stdout="", why="no files"),
        ScriptCase("bad-opt", "t4", args=["-x", f"{w[0]}.txt"], files=files, rc=64, stderr_nonempty=True, stdout="", why="unknown option"),
        ScriptCase("untouched", "constraint", args=[f"{w[0]}.txt"], files=files, files_unchanged=[f"{w[0]}.txt"], why="the files are not modified"),
    ]


S30_README = """mkcmd.sh [-v] [-o OUT] FILE...

Print, one per line as   arg: <value>   , the arguments of the tar command that would archive the FILEs:
   tar [-v] -cf OUT -- FILE...        (-v only when requested; OUT defaults to backup.tar; the -- ends options so names like -odd are safe)
Every value must be exactly one argument: file names and OUT may contain spaces or look like globs.  A FILE that does not exist: stderr, exit 66
(nothing on stdout).  No FILE or an unknown option: usage on stderr, exit 64.  Do not use eval; build the command in an array.
"""


def _s30_samples(rng):
    return {"report one.txt": "r\n", "data.csv": "d\n"}


register_specs({
    "sh-retry-backoff": dict(
        title="retry.sh Runs the Command Once and Never Retries", difficulty="hard", minutes=30, xp=250, file="retry.sh", starter=S25_STARTER, solution=S25_SOLUTION,
        readme=S25_README, cases=_s25_cases, samples=_s25_samples,
        summary="A retry loop with exponential backoff, argument pass-through and the command's own exit status.",
        ticket="The deploy hook calls a flaky registry. The wrapper is supposed to retry with growing pauses but just runs the command once and loses its status.",
        symptom="`bash retry.sh 3 bash flaky.sh` fails on the first attempt.",
        objectives=["Loop up to N attempts, printing `attempt k`", "Stop on the first success", "Double the delay between attempts (RETRY_DELAY)", "Return the last status after giving up"],
        tasks=[("t1", "A command that succeeds immediately runs exactly once"), ("t2", "Retries until success and stops there"),
               ("t3", "After N failures: stderr message and the command's last exit status"), ("t4", "Delays double, bad N/missing command, arguments pass through unchanged")],
        constraint_text="The script writes no files of its own",
        hints=[(0, "Run `bash flaky.sh` a few times: it fails twice and then succeeds. The starter only calls it once."),
               (10, "`while :; do ... done` with an `attempt` counter; run `\"$@\"` and capture `status=$?` immediately."),
               (25, "Exit 0 on success; when `attempt` reaches N print the message to stderr and `exit \"$status\"`."),
               (40, "`sleep \"$delay\"` accepts decimals; double with `delay=$(awk -v d=\"$delay\" 'BEGIN{printf \"%.3f\", d*2}')` because bash arithmetic has no floats."),
               (60, "Quote `\"$@\"` so arguments with spaces survive; validate N with `case $max in ''|*[!0-9]*|0) usage ;; esac` after `shift`.")],
        solution_text="while loop with counter, \"$@\", status capture, doubling delay via awk and a final exit with the last status.",
        tags=["bash", "retry", "backoff", "exit-status", "loops"], learn=["Capturing $? immediately", "Floating delays with awk", "\"$@\" pass-through", "Giving up with the right status"]),
    "sh-csv-to-json-awk": dict(
        title="csv2json.sh Prints Unquoted Pseudo-JSON", difficulty="hard", minutes=35, xp=300, file="csv2json.sh", starter=S26_STARTER, solution=S26_SOLUTION,
        readme=S26_README, cases=_s26_cases, samples=_s26_samples,
        summary="awk report generation: header-driven keys, JSON string escaping, empty and ragged inputs, exact layout.",
        ticket="The export tool is supposed to turn CSVs into valid JSON for the API. It prints unquoted text, breaks on quotes and backslashes and emits a trailing comma.",
        symptom="`bash csv2json.sh people.csv` prints `{name:Ada,city:London,}` lines.",
        objectives=["Use the header row as keys", "Escape quotes and backslashes and strip carriage returns", "Produce the exact array layout including empty cases", "Reject ragged rows with status 65"],
        tasks=[("t1", "A simple CSV becomes the documented array of objects"), ("t2", "Quotes and backslashes in values are escaped"),
               ("t3", "Header-only, empty, unterminated and CRLF inputs"), ("t4", "Ragged rows (65) and unreadable files (66)")],
        constraint_text="The CSV is only read",
        hints=[(0, "Run it on people.csv and compare with the layout in README.txt."),
               (10, "Collect rows in END so you know which one is last (no trailing comma) and so a ragged row can abort before anything is printed."),
               (25, "Escape with `gsub(/\\\\/, \"\\\\\\\\\", s); gsub(/\"/, \"\\\\\\\"\", s)` in a function; remove a trailing `\\r` with `sub(/\\r$/, \"\", s)`."),
               (40, "Remember NR==1 is the header: an empty file has NR==0 and must print `[]`, a header-only file prints `[` and `]` on separate lines."),
               (60, "In a ragged row call `exit 65` after writing the message to /dev/stderr; wrap the awk call so its status becomes the script's status.")],
        solution_text="awk with an esc() function, rows buffered until END, explicit layout printing and exit 65 for ragged input.",
        tags=["bash", "awk", "json", "csv", "escaping"], learn=["Header-driven parsing", "Escaping for a target format", "Buffering for last-item logic", "Exit codes from awk"]),
    "sh-steps-runner-errexit": dict(
        title="runsteps.sh Keeps Going After a Failed Step and Eats Its Own Input", difficulty="hard", minutes=30, xp=250, file="runsteps.sh", starter=S27_STARTER,
        solution=S27_SOLUTION, readme=S27_README, cases=_s27_cases, samples=_s27_samples,
        summary="Running commands from a file: failure handling, optional steps, stdin isolation and exact status propagation.",
        ticket="The release runner printed `done package` after the tests had failed, and a step that reads stdin swallowed the remaining plan lines.",
        symptom="`bash runsteps.sh steps.txt` continues after `exit 3` and prints `done test`.",
        objectives=["Stop at the first failing step and exit with its status", "Support optional steps (-name) that may fail", "Isolate each step's stdin (</dev/null)", "Split name and command at the first colon only"],
        tasks=[("t1", "Each successful step is reported in order"), ("t2", "The first failure stops the run: stderr message, same exit status, later steps not run"),
               ("t3", "Optional steps and colons inside commands"), ("t4", "Comments, blank lines, stdin readers, no trailing newline and a missing file")],
        constraint_text="Only the steps' own side effects happen",
        hints=[(0, "Run it on a plan whose second step is `exit 3` and look at what is printed afterwards."),
               (10, "Capture `rc=$?` right after `bash -c \"$cmd\"` and branch on it; `exit \"$rc\"` stops the runner with the step's status."),
               (25, "A step like `cat` inherits the loop's stdin, which is the plan file. Give every step `</dev/null` (or read the plan from another file descriptor)."),
               (40, "`${line%%:*}` is the name, `${line#*:}` the command (drop one leading space with `${cmd# }`); a name starting with `-` marks an optional step."),
               (60, "Skip comments and blank lines with a case; use `|| [ -n \"$line\" ]` so a last line without a newline still runs.")],
        solution_text="while read loop, bash -c with </dev/null, rc handling with optional steps, first-colon split.",
        tags=["bash", "errexit", "exit-status", "stdin", "automation"], learn=["Capturing and propagating exit status", "Stdin inheritance in loops", "First-colon splitting", "Optional steps"]),
    "sh-dir-compare-comm": dict(
        title="dirdiff.sh Dumps diff -r Output Instead of a Name-Based Report", difficulty="hard", minutes=35, xp=300, file="dirdiff.sh", starter=S28_STARTER,
        solution=S28_SOLUTION, readme=S28_README, cases=_s28_cases, samples=_s28_samples,
        summary="Comparing two directory listings: sorted name lists, comm, cmp, NUL-free temp files cleaned with trap and a stable output order.",
        ticket="Release engineering needs a quick `which files differ` report between two build directories; the current script prints a full diff -r that nobody can parse.",
        symptom="`bash dirdiff.sh one two` prints diff hunks and recurses into sub-directories.",
        objectives=["List regular files directly inside each directory in byte order", "Use comm to find files only in one side", "Use cmp to flag changed common files", "Clean temporary files with a trap"],
        tasks=[("t1", "Prints `<`, `>` and `!` lines ordered by name with status 1"), ("t2", "Identical directories print nothing and exit 0"),
               ("t3", "Names with spaces; sub-directories ignored"), ("t4", "Missing directory, usage error and no leftover temporary files")],
        constraint_text="The directories are only read",
        hints=[(0, "Create two directories with a few differing files and run the starter to see the diff -r format."),
               (10, "`for f in \"$dir\"/*; do [ -f \"$f\" ] && echo \"${f##*/}\"; done | LC_ALL=C sort` gives a sorted name list of the regular files; `comm -23 A B` prints names only in A, `comm -13 A B` only in B, `comm -12` both."),
               (25, "For the names in both, `cmp -s \"$a/$f\" \"$b/$f\"` returns non-zero when the content differs."),
               (40, "To order the three kinds together print `NAME<TAB>LINE` and sort by the first field, then `cut` the second field away."),
               (60, "Create the two list files with mktemp and remove them with `trap 'rm -f \"$tmpa\" \"$tmpb\"' EXIT`; exit 1 when anything was printed.")],
        solution_text="sorted find lists, comm for exclusive files, cmp for changed ones, sort by name, trap cleanup.",
        tags=["bash", "comm", "cmp", "find", "sort", "trap"], learn=["comm on sorted lists", "cmp vs diff", "Byte-order sorting with LC_ALL=C", "Temp file hygiene"]),
    "sh-find-print0-prune-empty": dict(
        title="prune_empty.sh Uses find | xargs rm and Has No Dry Run", difficulty="hard", minutes=30, xp=250, file="prune_empty.sh", starter=S29_STARTER,
        solution=S29_SOLUTION, readme=S29_README, cases=_s29_cases, samples=_s29_samples,
        summary="NUL-delimited deletion with a dry-run mode: names with spaces, newlines and leading dashes, files only, deterministic reporting.",
        ticket="The cache cleaner broke on `my file.log`, deleted a directory called -rf-like once and offers no way to preview what it will remove.",
        symptom="`bash prune_empty.sh cache` fails for names with spaces and cannot be previewed.",
        objectives=["Select only zero-length regular files", "Pass names NUL-delimited to a read -d '' loop", "Implement -n (report only) with a summary", "Never treat a name as an option"],
        tasks=[("t1", "Removes only empty regular files recursively, reporting them in order"), ("t2", "-n reports what would be removed and removes nothing"),
               ("t3", "Newline in names, leading dash, empty directories are kept, nothing to do"), ("t4", "Missing directory and usage errors")],
        constraint_text="A dry run changes nothing",
        hints=[(0, "Create `my file.log` (empty) and run the starter: xargs splits it. Also try a file called `-rf`."),
               (10, "`find \"$dir\" -type f -size 0 -print0` prints names separated by NUL; read them with `while IFS= read -r -d '' f`."),
               (25, "Feed the loop with process substitution (`done < <(find ...)`) so the counter survives; a pipe would run the loop in a subshell."),
               (40, "Use `rm -f -- \"$f\"`: the `--` stops option parsing so `-rf` is just a name. Sort with `sort -z` (and LC_ALL=C) for a deterministic order."),
               (60, "Parse `-n` before the directory argument; in dry-run mode print `would remove ...` and the summary `would remove N file(s)` without deleting.")],
        solution_text="find -type f -size 0 -print0 | sort -z into a read -d '' loop, rm -f --, -n dry run and counters.",
        tags=["bash", "find", "print0", "dry-run", "safe-delete"], learn=["NUL-delimited pipelines", "rm --", "Dry-run design", "Process substitution to keep counters"]),
    "sh-arrays-build-command": dict(
        title="mkcmd.sh Builds a Command in a String and Loses Every Space", difficulty="hard", minutes=30, xp=250, file="mkcmd.sh", starter=S30_STARTER,
        solution=S30_SOLUTION, readme=S30_README, cases=_s30_cases, samples=_s30_samples,
        summary="Bash arrays for argument lists: getopts, += appends, \"${cmd[@]}\", -- and why eval and string concatenation break.",
        ticket="The backup wrapper builds its tar command line in a string. File names with spaces split into several arguments and a file called -odd is read as an option.",
        symptom="`bash mkcmd.sh 'report one.txt'` prints two separate arguments.",
        objectives=["Parse -v and -o OUT with getopts", "Build the command in an array with += and quote each element", "Insert -- before the file names", "Validate files and usage"],
        tasks=[("t1", "Default command with backup.tar and --"), ("t2", "Names with spaces stay single arguments"), ("t3", "-v, -o with spaces, dash-names and glob characters"),
               ("t4", "Missing files (66), no files and unknown options (64)")],
        constraint_text="The files are not modified",
        hints=[(0, "Edit /home/student/lab/mkcmd.sh. Run the starter with a file name containing a space and count the `arg:` lines it would produce with a correct array."),
               (10, "`cmd=(tar)` creates an array; `cmd+=(-cf \"$out\" --)` appends elements without splitting them; `printf 'arg: %s\\n' \"${cmd[@]}\"` prints one per line."),
               (25, "getopts: `while getopts \":vo:\" opt; do case $opt in v) ...;; o) out=$OPTARG ;; *) usage ;; esac; done; shift $((OPTIND-1))`."),
               (40, "Check each file with `[ -e \"$f\" ]` before adding it; do all validation before printing anything so a failure leaves stdout empty."),
               (60, "`--` ends tar's option parsing, so a file called `-odd` is safe; `printf` with `%s` prints a `*` literally.")],
        solution_text="getopts, an array built with +=, -- before the files, validation before any output.",
        tags=["bash", "arrays", "getopts", "quoting", "eval"], learn=["Arrays for argv", "\"${arr[@]}\"", "-- and dash-named files", "Why not eval"]),
})

_ = re
