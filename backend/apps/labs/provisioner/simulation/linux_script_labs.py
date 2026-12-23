"""Graded shell-scripting labs: the learner's script is RUN against hidden inputs and judged on what it does.

Each lab ships a buggy starter at /home/student/lab/<name>.sh and a README with the contract.  Grading stages fixtures
from a per-session random seed (names, numbers, orderings the learner has never seen), runs `bash <script>` for every
case in the sandbox (script_runner.py) and checks stdout, stderr, exit status, files left behind and $TMPDIR hygiene.
A task is done when all of its cases pass; a final "constraint" group guards collateral damage.  Strings in the script
are never matched, and a script that could not be run never passes.
"""
from __future__ import annotations

import hashlib
import random
import re
import time
from dataclasses import dataclass
from typing import Callable, Optional

from .linux_labs import Lab, Task, add_user, begin, lx, mkdir, mkfile, register, remember
from .script_runner import ScriptCase, CaseResult, run_cases

LAB_DIR = "/home/student/lab"


@dataclass
class ScriptLabSpec:
    script: str                      # file name inside LAB_DIR
    starter: str
    readme: str
    cases: Callable                  # rng -> list[ScriptCase]
    solution: str
    samples: Callable                # rng -> {relative path: content} visible practice files
    min_bash: int = 3                # major version the reference solution needs


def _fixture_words(rng: random.Random, n: int) -> list:
    pool = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo", "lima", "mike",
            "nova", "oscar", "papa", "quebec", "romeo", "sierra", "tango", "uniform", "victor", "whiskey", "xray", "yankee", "zulu"]
    rng.shuffle(pool)
    return pool[:n]


# =========================================================================== S1 quoting / word splitting
S1_STARTER = '''#!/bin/bash
# archive_logs.sh SRC_DIR DEST_DIR
SRC=$1
DEST=$2
mkdir -p $DEST
count=0
for f in $(ls $SRC/*.log); do
  cp $f $DEST/
  count=$((count+1))
done
echo "archived $count files"
'''
S1_SOLUTION = '''#!/bin/bash
usage() { echo "usage: archive_logs.sh SRC_DIR DEST_DIR" >&2; exit 64; }
[ $# -eq 2 ] || usage
src=$1
dest=$2
[ -d "$src" ] || { echo "archive_logs: SRC_DIR not found: $src" >&2; exit 1; }
mkdir -p "$dest"
count=0
for f in "$src"/*.log; do
  [ -f "$f" ] || continue
  cp -- "$f" "$dest/"
  count=$((count+1))
done
echo "archived $count file(s)"
'''


def _s1_cases(rng):
    w = _fixture_words(rng, 12)
    sp = {f"{w[0]} {w[1]}.log": f"{w[0]}-1\n", f"report {rng.randint(2020, 2026)} {w[2]}.log": f"{w[2]}-2\n", f"{w[3]}.log": f"{w[3]}-3\n",
          "notes.txt": "not a log\n"}
    names = [n for n in sp if n.endswith(".log")]
    odd = {f"{w[4]}[1].log": "bracket\n", f"{w[5]}*{w[6]}.log": "star\n", "-n.log": "dash\n", f"{w[7]}.log": "plain\n"}
    mixed = {f"{w[8]} one.log": "m1\n", f"{w[9]}.log": "m2\n", "old.log/inner.log": "dir\n", ".hidden.log": "dot\n", f"{w[10]}.txt": "t\n",
             f"{w[11]} two.log": "m3\n"}
    cs = []
    cs.append(ScriptCase("spaces", "t1", args=["in", "out"], files={f"in/{k}": v for k, v in sp.items()},
                         stdout=re.compile(r"^archived 3 file\(s\)$", re.M), rc=0,
                         files_after={f"out/{n}": sp[n] for n in names}, why="file names containing spaces"))
    cs.append(ScriptCase("glob-chars", "t1", args=["in", "out"], files={f"in/{k}": v for k, v in odd.items()}, rc=0,
                         files_after={f"out/{n}": v for n, v in odd.items()}, stdout=re.compile(r"^archived 4 file\(s\)$", re.M),
                         why="names with [ ] * or a leading dash"))
    cs.append(ScriptCase("none", "t2", args=["in", "out"], files={"in/readme.txt": "x\n"}, rc=0, stdout="archived 0 file(s)",
                         stderr_empty=True, files_after={"out/readme.txt": None}, why="no .log files at all"))
    cs.append(ScriptCase("message", "t2", args=["in", "out2"], files={"in/a.log": "1\n", "in/b.log": "2\n"}, rc=0,
                         stdout="archived 2 file(s)", stderr_empty=True, why="the summary line wording"))
    cs.append(ScriptCase("missing", "t3", args=["nope", "out"], rc=1, stderr_nonempty=True, stdout="", why="source directory missing"))
    cs.append(ScriptCase("usage", "t3", args=[], rc=64, stderr_nonempty=True, stdout="", why="no arguments"))
    cs.append(ScriptCase("mixed", "t4", args=["in", "out"], files={f"in/{k}": v for k, v in mixed.items()}, rc=0,
                         stdout=re.compile(r"^archived 3 file\(s\)$", re.M),
                         files_after={f"out/{w[8]} one.log": "m1\n", f"out/{w[9]}.log": "m2\n", f"out/{w[11]} two.log": "m3\n",
                                      "out/old.log": None, "out/.hidden.log": None, f"out/{w[10]}.txt": None},
                         why="only regular *.log files, no directories or dotfiles"))
    cs.append(ScriptCase("untouched", "constraint", args=["in", "out"], files={f"in/{k}": v for k, v in sp.items()},
                         files_unchanged=[f"in/{k}" for k in sp], why="the source files are never modified or removed"))
    return cs


S1_README = """archive_logs.sh SRC_DIR DEST_DIR

Copy every regular file named *.log that sits directly inside SRC_DIR into DEST_DIR (create DEST_DIR if needed).
Then print exactly:   archived N file(s)
  - names can contain spaces and shell metacharacters; dotfiles, directories and non-.log files are skipped
  - SRC_DIR missing -> message on stderr, exit 1, nothing on stdout
  - wrong number of arguments -> usage on stderr, exit 64
The source files must never be changed.   Edit this file in place; Check Solution runs it against hidden inputs.
"""


def _s1_samples(rng):
    w = _fixture_words(rng, 4)
    return {f"logs/{w[0]} {w[1]}.log": "sample\n", f"logs/{w[2]}.log": "sample\n", "logs/notes.txt": "skip me\n"}


# =========================================================================== S2 exit status / numeric comparison
S2_STARTER = '''#!/bin/bash
# check_usage.sh FILE  -- lines of "mountpoint pct%"
FILE=$1
WARN=${WARN:-75}
CRIT=${CRIT:-90}
while read mount pct; do
  pct=${pct%\\%}
  if [[ $pct > $CRIT ]]; then
    echo "CRITICAL: $mount at ${pct}%"
  elif [[ $pct > $WARN ]]; then
    echo "WARNING: $mount at ${pct}%"
  fi
done < $FILE
echo "done"
exit 0
'''
S2_SOLUTION = '''#!/bin/bash
[ $# -eq 1 ] || { echo "usage: check_usage.sh FILE" >&2; exit 64; }
file=$1
[ -r "$file" ] || { echo "check_usage: cannot read $file" >&2; exit 64; }
warn=${WARN:-75}
crit=${CRIT:-90}
worst=0
while read -r mount pct; do
  [ -n "$mount" ] || continue
  pct=${pct%\\%}
  case $pct in
    ''|*[!0-9]*) echo "check_usage: bad percentage for $mount: $pct" >&2; exit 65 ;;
  esac
  if [ "$pct" -ge "$crit" ]; then
    echo "CRITICAL: $mount at ${pct}%"
    worst=2
  elif [ "$pct" -ge "$warn" ]; then
    echo "WARNING: $mount at ${pct}%"
    [ "$worst" -lt 1 ] && worst=1
  fi
done < "$file"
if [ "$worst" -eq 0 ]; then
  echo "OK: all filesystems below ${warn}%"
fi
exit "$worst"
'''


def _s2_cases(rng):
    mps = ["/", "/var", "/data", "/home", "/boot", "/srv"]
    rng.shuffle(mps)
    low = "\n".join(f"{m} {v}%" for m, v in zip(mps[:4], [9, 42, 8, 70])) + "\n"
    warn = "\n".join([f"{mps[0]} 12%", f"{mps[1]} {rng.randint(76, 89)}%", f"{mps[2]} 5%"]) + "\n"
    crit = "\n".join([f"{mps[0]} {rng.randint(91, 99)}%", f"{mps[1]} {rng.randint(76, 89)}%", f"{mps[2]} 100%"]) + "\n"
    hundred = f"{mps[0]} 100%\n"
    over = f"{mps[0]} 60%\n{mps[1]} 62%\n"
    return [
        ScriptCase("ok-low", "t1", args=["df.txt"], files={"df.txt": low}, rc=0, stdout=re.compile(r"^OK: all filesystems below 75%$", re.M),
                   stderr_empty=True, why="single-digit and low values are healthy"),
        ScriptCase("ok-boundary", "t1", args=["df.txt"], files={"df.txt": "/a 74%\n/b 9%\n"}, rc=0, stdout="OK: all filesystems below 75%",
                   why="74% and 9% are below the warning threshold"),
        ScriptCase("warn", "t2", args=["df.txt"], files={"df.txt": warn}, rc=1,
                   stdout=lambda out: "WARNING: " in out and "CRITICAL" not in out and "OK:" not in out, why="a warning level is exit status 1"),
        ScriptCase("warn-9", "t2", args=["df.txt"], files={"df.txt": f"{mps[0]} 9%\n{mps[1]} 80%\n"}, rc=1,
                   stdout=f"WARNING: {mps[1]} at 80%", why="9% must not be compared as text against 75"),
        ScriptCase("crit", "t3", args=["df.txt"], files={"df.txt": crit}, rc=2,
                   stdout=lambda out: "CRITICAL: " in out and "WARNING: " in out, why="critical wins: exit status 2"),
        ScriptCase("crit-100", "t3", args=["df.txt"], files={"df.txt": hundred}, rc=2, stdout=f"CRITICAL: {mps[0]} at 100%",
                   why="100% is critical (numeric, not alphabetical, comparison)"),
        ScriptCase("env-thresholds", "t4", args=["df.txt"], files={"df.txt": over}, env={"WARN": "50", "CRIT": "61"}, rc=2,
                   stdout=lambda out: f"CRITICAL: {mps[1]} at 62%" in out and f"WARNING: {mps[0]} at 60%" in out, why="WARN/CRIT from the environment"),
        ScriptCase("missing-file", "t4", args=["absent.txt"], rc=64, stderr_nonempty=True, stdout="", why="unreadable input file"),
        ScriptCase("bad-value", "t4", args=["df.txt"], files={"df.txt": "/ abc%\n"}, rc=65, stderr_nonempty=True, stdout="",
                   why="a non-numeric percentage"),
        ScriptCase("untouched", "constraint", args=["df.txt"], files={"df.txt": warn}, files_unchanged=["df.txt"],
                   why="the input file is only read"),
    ]


S2_README = """check_usage.sh FILE      (FILE has lines like:  /var 97%)

Environment: WARN (default 75) and CRIT (default 90), whole percentages.
For every filesystem at or above CRIT print   CRITICAL: <mount> at <pct>%
for every one at or above WARN (but below CRIT) print   WARNING: <mount> at <pct>%
If nothing is at or above WARN print exactly   OK: all filesystems below <WARN>%
Exit status: 0 = ok, 1 = worst is a warning, 2 = worst is critical.
Unreadable FILE or wrong arguments: message on stderr, exit 64. A non-numeric percentage: stderr, exit 65.
"""


def _s2_samples(rng):
    return {"df.txt": "/ 42%\n/var 97%\n/data 9%\n/home 80%\n"}


# =========================================================================== S3 pipefail / loud failure
S3_STARTER = '''#!/bin/bash
# count_errors.sh LOGFILE  -- how many ERROR lines
cat $1 | grep ERROR | wc -l
'''
S3_SOLUTION = '''#!/bin/bash
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: count_errors.sh LOGFILE" >&2; exit 2; }
f=$1
[ -r "$f" ] || { echo "count_errors: cannot read $f" >&2; exit 1; }
n=$(grep -c 'ERROR' "$f" || true)
echo "$n"
'''


def _s3_cases(rng):
    n = rng.randint(4, 9)
    lines = []
    for i in range(n):
        lines.append(f"2026-10-26 10:{i:02d}:00 ERROR job {rng.randint(100, 999)} failed")
        lines.append(f"2026-10-26 10:{i:02d}:30 INFO tick {i}")
    clean = "\n".join(f"2026-10-26 11:{i:02d}:00 INFO fine {i}" for i in range(5)) + "\n"
    return [
        ScriptCase("count", "t1", args=["app.log"], files={"app.log": "\n".join(lines) + "\n"}, rc=0, stdout=str(n), stderr_empty=True,
                   why="counts ERROR lines"),
        ScriptCase("count-space", "t1", args=["my app.log"], files={"my app.log": "ERROR a\nINFO b\nERROR c\n"}, rc=0, stdout="2",
                   why="a file name with a space"),
        ScriptCase("zero", "t2", args=["clean.log"], files={"clean.log": clean}, rc=0, stdout="0", stderr_empty=True,
                   why="no errors is a success that prints 0 (grep exits 1 when nothing matches)"),
        ScriptCase("empty", "t2", args=["empty.log"], files={"empty.log": ""}, rc=0, stdout="0", why="an empty log"),
        ScriptCase("missing", "t3", args=["nothere.log"], rc_nonzero=True, stderr_nonempty=True, stdout="",
                   why="a missing file must fail loudly, not report zero errors"),
        ScriptCase("missing-code", "t3", args=["nothere.log"], rc=1, why="exit status 1 for an unreadable log"),
        ScriptCase("usage", "t4", args=[], rc=2, stderr_nonempty=True, stdout="", why="no argument"),
        ScriptCase("toomany", "t4", args=["a.log", "b.log"], files={"a.log": "ERROR\n", "b.log": "ERROR\n"}, rc=2, stderr_nonempty=True,
                   stdout="", why="two arguments"),
        ScriptCase("untouched", "constraint", args=["app.log"], files={"app.log": "ERROR x\n"}, files_unchanged=["app.log"],
                   why="the log is only read"),
    ]


S3_README = """count_errors.sh LOGFILE

Print the number of lines in LOGFILE that contain ERROR (just the number).
  - no ERROR lines: print 0 and exit 0
  - LOGFILE missing or unreadable: message on stderr, exit 1, NOTHING on stdout (a missing file is not "0 errors")
  - not exactly one argument: usage on stderr, exit 2
The pipeline hides failures today: find out why, and make the script strict.
"""


def _s3_samples(rng):
    return {"app.log": "INFO start\nERROR disk full\nINFO retry\nERROR timeout\n", "clean.log": "INFO ok\nINFO ok\n"}


# =========================================================================== S4 glob with no match
S4_STARTER = '''#!/bin/bash
# purge_tmp.sh DIR  -- remove *.tmp files
DIR=$1
n=0
for f in $DIR/*.tmp; do
  rm $f
  n=$((n+1))
done
echo "removed $n files"
'''
S4_SOLUTION = '''#!/bin/bash
[ $# -eq 1 ] || { echo "usage: purge_tmp.sh DIR" >&2; exit 64; }
dir=$1
[ -d "$dir" ] || { echo "purge_tmp: no such directory: $dir" >&2; exit 1; }
n=0
for f in "$dir"/*.tmp; do
  [ -f "$f" ] || continue
  rm -- "$f"
  n=$((n+1))
done
echo "removed $n file(s)"
'''


def _s4_cases(rng):
    w = _fixture_words(rng, 8)
    base = {f"{w[0]}.tmp": "a", f"{w[1]} {w[2]}.tmp": "b", f"keep-{w[3]}.dat": "keep", "README": "keep"}
    tree = {f"{w[4]}.tmp": "x", f"{w[5]}.tmp/inner.tmp": "must stay", f"sub/{w[6]}.tmp": "nested stays", f"{w[7]}.log": "keep"}
    return [
        ScriptCase("removes", "t1", args=["d"], files={f"d/{k}": v for k, v in base.items()}, rc=0, stdout="removed 2 file(s)",
                   files_after={f"d/{w[0]}.tmp": None, f"d/{w[1]} {w[2]}.tmp": None, f"d/keep-{w[3]}.dat": "keep", "d/README": "keep"},
                   why="removes *.tmp files, including names with spaces, and nothing else"),
        ScriptCase("spaces-dir", "t1", args=["my dir"], files={"my dir/a.tmp": "1", "my dir/b.dat": "2"}, rc=0, stdout="removed 1 file(s)",
                   files_after={"my dir/a.tmp": None, "my dir/b.dat": "2"}, why="a directory name with a space"),
        ScriptCase("no-match", "t2", args=["d"], files={"d/keep.dat": "k"}, rc=0, stdout="removed 0 file(s)", stderr_empty=True,
                   files_after={"d/keep.dat": "k"}, why="no *.tmp files: the unexpanded pattern must not be treated as a file"),
        ScriptCase("empty-dir", "t2", args=["d"], files={"d/.keep": ""}, rc=0, stdout="removed 0 file(s)", stderr_empty=True,
                   why="a directory with no matching files"),
        ScriptCase("tree", "t3", args=["d"], files={f"d/{k}": v for k, v in tree.items()}, rc=0, stdout="removed 1 file(s)",
                   stderr_empty=True,
                   files_after={f"d/{w[4]}.tmp": None, f"d/{w[5]}.tmp/inner.tmp": "must stay", f"d/sub/{w[6]}.tmp": "nested stays",
                                f"d/{w[7]}.log": "keep"},
                   why="only regular files directly in DIR; a directory named x.tmp and nested files stay"),
        ScriptCase("missing", "t4", args=["nodir"], rc=1, stderr_nonempty=True, stdout="", why="missing directory"),
        ScriptCase("usage", "t4", args=[], rc=64, stderr_nonempty=True, stdout="", why="no argument"),
        ScriptCase("untouched", "constraint", args=["d"], files={f"d/{k}": v for k, v in base.items()},
                   files_unchanged=[f"d/keep-{w[3]}.dat", "d/README"], why="files that are not *.tmp survive"),
    ]


S4_README = """purge_tmp.sh DIR

Delete the regular files named *.tmp that sit directly inside DIR, then print   removed N file(s)
  - no match is not an error: print   removed 0 file(s)   and exit 0 with nothing on stderr
  - never delete directories (even one named x.tmp), files in sub-directories, or other file types
  - DIR missing: stderr message, exit 1, nothing on stdout; wrong argument count: usage on stderr, exit 64
"""


def _s4_samples(rng):
    w = _fixture_words(rng, 3)
    return {f"scratch/{w[0]}.tmp": "x", f"scratch/{w[1]} {w[2]}.tmp": "y", "scratch/keep.dat": "z"}


# =========================================================================== S5 while-read in a subshell
S5_STARTER = '''#!/bin/bash
# sum_column.sh FILE COLUMN  -- sum a numeric CSV column chosen by header name
FILE=$1
COL=$2
total=0
cat $FILE | while IFS=, read -r a b c; do
  total=$((total + $b))
done
echo "total=$total"
'''
S5_SOLUTION = '''#!/bin/bash
[ $# -eq 2 ] || { echo "usage: sum_column.sh FILE COLUMN" >&2; exit 64; }
file=$1
col=$2
[ -r "$file" ] || { echo "sum_column: cannot read $file" >&2; exit 66; }
awk -F, -v col="$col" '
  NR == 1 { for (i = 1; i <= NF; i++) if ($i == col) idx = i; if (!idx) { bad = 1; exit } next }
  NF && $idx != "" { total += $idx }
  END { if (bad) { print "sum_column: no such column: " col > "/dev/stderr"; exit 3 } print "total=" total + 0 }
' "$file"
'''


def _s5_cases(rng):
    def table(cols, rows, trailing_nl=True, blank=False):
        out = [",".join(cols)]
        for i, r in enumerate(rows):
            out.append(",".join(str(x) for x in r))
            if blank and i == 1:
                out.append("")
        return "\n".join(out) + ("\n" if trailing_nl else "")
    a = [rng.randint(1, 90) for _ in range(6)]
    b = [rng.randint(-5, 120) for _ in range(6)]
    rows = [(f"item{i}", a[i], b[i]) for i in range(6)]
    cols = ["name", "qty", "price"]
    return [
        ScriptCase("qty", "t1", args=["d.csv", "qty"], files={"d.csv": table(cols, rows)}, rc=0, stdout=f"total={sum(a)}",
                   why="sum of a named column"),
        ScriptCase("price", "t1", args=["d.csv", "price"], files={"d.csv": table(cols, rows)}, rc=0, stdout=f"total={sum(b)}",
                   why="the column is chosen by header name, not position"),
        ScriptCase("moved", "t1", args=["d.csv", "qty"], files={"d.csv": table(["qty", "name", "price"], [(r[1], r[0], r[2]) for r in rows])},
                   rc=0, stdout=f"total={sum(a)}", why="columns in a different order"),
        ScriptCase("no-newline", "t2", args=["d.csv", "qty"], files={"d.csv": table(cols, rows, trailing_nl=False)}, rc=0,
                   stdout=f"total={sum(a)}", why="the last line has no trailing newline"),
        ScriptCase("blank-lines", "t2", args=["d.csv", "price"], files={"d.csv": table(cols, rows, blank=True)}, rc=0,
                   stdout=f"total={sum(b)}", why="blank lines are ignored"),
        ScriptCase("header-only", "t2", args=["d.csv", "qty"], files={"d.csv": "name,qty,price\n"}, rc=0, stdout="total=0",
                   why="a file with only a header"),
        ScriptCase("no-column", "t3", args=["d.csv", "weight"], files={"d.csv": table(cols, rows)}, rc=3, stderr_nonempty=True, stdout="",
                   why="unknown column name"),
        ScriptCase("no-file", "t3", args=["gone.csv", "qty"], rc=66, stderr_nonempty=True, stdout="", why="unreadable file"),
        ScriptCase("usage", "t3", args=["d.csv"], files={"d.csv": table(cols, rows)}, rc=64, stderr_nonempty=True, stdout="",
                   why="missing column argument"),
        ScriptCase("combined", "t4", args=["d.csv", "price"], files={"d.csv": table(["id", "name", "qty", "price"],
                                                                                    [(i, f"n{i}", i, b[i % 6] * 3) for i in range(30)], False, True)},
                   rc=0, stdout=f"total={sum(b[i % 6] * 3 for i in range(30))}", why="larger file, no trailing newline, blank line, 4 columns"),
        ScriptCase("untouched", "constraint", args=["d.csv", "qty"], files={"d.csv": table(cols, rows)}, files_unchanged=["d.csv"],
                   why="the CSV is only read"),
    ]


S5_README = """sum_column.sh FILE COLUMN

FILE is a comma-separated file whose first line is a header. Print   total=<sum>   for the integer values of COLUMN.
  - COLUMN is a header name, wherever it sits; blank lines are ignored; the last line may lack a newline
  - unknown COLUMN: stderr message, exit 3, nothing on stdout
  - FILE unreadable: stderr, exit 66; wrong argument count: usage on stderr, exit 64
Today the total is always 0 - find out why (hint: where does the loop's `total` live?).
"""


def _s5_samples(rng):
    return {"sales.csv": "name,qty,price\nbolt,10,3\nnut,25,1\nwasher,40,2\n"}


# =========================================================================== S6 getopts
S6_STARTER = '''#!/bin/bash
# deploy.sh -n NAME [-e ENV] [-v] [-h]
NAME=$1
ENV=$2
echo "deploy $NAME to $ENV"
'''
S6_SOLUTION = '''#!/bin/bash
usage() { echo "usage: deploy.sh -n NAME [-e staging|prod] [-v] [-h]" >&2; }
name=""
env=staging
verbose=0
while getopts ":n:e:vh" opt; do
  case $opt in
    n) name=$OPTARG ;;
    e) env=$OPTARG ;;
    v) verbose=1 ;;
    h) echo "usage: deploy.sh -n NAME [-e staging|prod] [-v] [-h]"; exit 0 ;;
    \\?) echo "deploy: unknown option -$OPTARG" >&2; usage; exit 64 ;;
    :) echo "deploy: option -$OPTARG needs a value" >&2; usage; exit 64 ;;
  esac
done
if [ -z "$name" ]; then usage; exit 64; fi
case $env in
  staging|prod) ;;
  *) echo "deploy: unknown environment: $env" >&2; exit 65 ;;
esac
echo "deploy $name to $env"
[ "$verbose" -eq 1 ] && echo "verbose: on"
exit 0
'''


def _s6_cases(rng):
    w = _fixture_words(rng, 4)
    return [
        ScriptCase("basic", "t1", args=["-n", w[0]], rc=0, stdout=f"deploy {w[0]} to staging", why="-n with the default environment"),
        ScriptCase("order", "t1", args=["-e", "prod", "-n", w[1]], rc=0, stdout=f"deploy {w[1]} to prod", why="options in any order"),
        ScriptCase("attached", "t1", args=[f"-n{w[2]}", "-e", "prod"], rc=0, stdout=f"deploy {w[2]} to prod", why="a value attached to the flag"),
        ScriptCase("verbose", "t1", args=["-v", "-n", w[3]], rc=0, stdout=f"deploy {w[3]} to staging\nverbose: on", why="-v adds a second line"),
        ScriptCase("spaces", "t1", args=["-n", f"{w[0]} {w[1]}"], rc=0, stdout=f"deploy {w[0]} {w[1]} to staging", why="a quoted name with a space"),
        ScriptCase("bad-env", "t2", args=["-n", w[0], "-e", "qa"], rc=65, stderr_nonempty=True, stdout="", why="unknown environment"),
        ScriptCase("no-name", "t2", args=["-e", "prod"], rc=64, stderr_nonempty=True, stdout="", why="-n is required"),
        ScriptCase("missing-value", "t2", args=["-n"], rc=64, stderr_nonempty=True, stdout="", why="-n without a value"),
        ScriptCase("unknown", "t3", args=["-x", "-n", w[0]], rc=64, stderr_nonempty=True, stdout="", why="unknown option"),
        ScriptCase("help", "t3", args=["-h"], rc=0, stdout=lambda out: out.strip().startswith("usage:"), stderr_empty=True,
                   why="-h prints usage on stdout and succeeds"),
        ScriptCase("help-with-others", "t3", args=["-n", w[0], "-h"], rc=0, stdout=lambda out: out.strip().startswith("usage:"),
                   why="-h wins even after other options"),
        ScriptCase("combined", "t4", args=["-v", "-e", "prod", f"-n{w[1]}"], rc=0, stdout=f"deploy {w[1]} to prod\nverbose: on",
                   why="all options together"),
        ScriptCase("guard", "constraint", args=["-n", w[0]], files={"guard.txt": "keep"}, files_unchanged=["guard.txt"],
                   why="the script leaves the files in its working directory alone"),
    ]


S6_README = """deploy.sh -n NAME [-e ENV] [-v] [-h]

  -n NAME  (required) application name, may contain spaces
  -e ENV   staging (default) or prod
  -v       also print a second line:  verbose: on
  -h       print the usage line to stdout and exit 0
Output of a normal run:   deploy NAME to ENV
Errors go to stderr: missing -n, missing option value or unknown option -> usage, exit 64; unknown ENV -> exit 65.
Use getopts so options can come in any order.
"""


def _s6_samples(rng):
    return {}


# =========================================================================== S7 mktemp + trap cleanup
S7_STARTER = '''#!/bin/bash
# build_report.sh INPUT  -- sorted unique lines
IN=$1
WORK=${TMPDIR:-/tmp}/report.$$
mkdir $WORK
sort $IN | uniq > $WORK/out.txt
cat $WORK/out.txt
'''
S7_SOLUTION = '''#!/bin/bash
[ $# -eq 1 ] || { echo "usage: build_report.sh INPUT" >&2; exit 64; }
in=$1
[ -r "$in" ] || { echo "build_report: cannot read $in" >&2; exit 1; }
work=$(mktemp -d "${TMPDIR:-/tmp}/report.XXXXXX") || exit 1
trap 'rm -rf "$work"' EXIT
if grep -q '^__ABORT__$' "$in"; then
  echo "build_report: aborted by marker" >&2
  exit 3
fi
sort "$in" | uniq > "$work/out.txt"
cat "$work/out.txt"
'''


def _s7_cases(rng):
    w = _fixture_words(rng, 6)
    lines = [w[0], w[1], w[0], w[2], w[1], w[3], w[0]]
    expect = "\n".join(sorted(set(lines)))
    keep = {"keep.me": "do not touch"}
    return [
        ScriptCase("report", "t1", args=["in.txt"], files={"in.txt": "\n".join(lines) + "\n"}, rc=0, stdout=expect, tmp_files=keep,
                   why="sorted unique output"),
        ScriptCase("report-space", "t1", args=["my in.txt"], files={"my in.txt": "b\na\nb\n"}, rc=0, stdout="a\nb", tmp_files=keep,
                   why="an input name with a space"),
        ScriptCase("cleanup-ok", "t2", args=["in.txt"], files={"in.txt": "x\ny\n"}, rc=0, stdout="x\ny", tmp_files=keep, tmp_left=1,
                   why="no scratch directory is left behind after a normal run"),
        ScriptCase("cleanup-missing", "t3", args=["gone.txt"], rc=1, stderr_nonempty=True, stdout="", tmp_files=keep, tmp_left=1,
                   why="missing input fails cleanly"),
        ScriptCase("cleanup-abort", "t3", args=["in.txt"], files={"in.txt": f"{w[0]}\n__ABORT__\n{w[1]}\n"}, rc=3, stderr_nonempty=True,
                   stdout="", tmp_files=keep, tmp_left=1, why="a mid-run failure still cleans up"),
        ScriptCase("usage", "t3", args=[], rc=64, stderr_nonempty=True, stdout="", tmp_files=keep, tmp_left=1, why="no argument"),
        ScriptCase("combined", "t4", args=["in.txt"], files={"in.txt": "\n".join(sorted(lines, reverse=True)) + "\n"}, rc=0, stdout=expect,
                   tmp_files=keep, tmp_left=1, why="correct output and a clean $TMPDIR together"),
        ScriptCase("untouched", "constraint", args=["in.txt"], files={"in.txt": "q\nq\n"}, files_unchanged=["in.txt"],
                   tmp_files=keep, tmp_keep=["keep.me"], why="the input and unrelated files in $TMPDIR are left alone"),
    ]


S7_README = """build_report.sh INPUT

Print the sorted, de-duplicated lines of INPUT. Work in a private scratch directory created with mktemp -d
under ${TMPDIR:-/tmp}, and make sure it is removed on EVERY exit path (success, errors, aborts):
  - INPUT unreadable: stderr, exit 1
  - INPUT contains a line that is exactly __ABORT__: stderr message, exit 3 (after the scratch directory exists!)
  - wrong argument count: usage on stderr, exit 64
Other files in $TMPDIR must never be touched. Use a trap, not a rm at the end of the script.
"""


def _s7_samples(rng):
    return {"names.txt": "kilo\nalpha\nkilo\nbravo\n"}


# =========================================================================== S8 defaults, unset variables
S8_STARTER = '''#!/bin/bash
set -u
# motd.sh -- uses GREETING, NAME and EXTRA from the environment
echo "$GREETING, $NAME!"
[ -n "$EXTRA" ] && echo "  [$EXTRA]"
'''
S8_SOLUTION = '''#!/bin/bash
set -u
name=${NAME:?NAME is required}
greeting=${GREETING:-Welcome}
line="$greeting, $name!"
if [ -n "${EXTRA:-}" ]; then
  line="$line [$EXTRA]"
fi
echo "$line"
'''


def _s8_cases(rng):
    w = _fixture_words(rng, 5)
    return [
        ScriptCase("defaults", "t1", env={"NAME": w[0]}, rc=0, stdout=f"Welcome, {w[0]}!", stderr_empty=True, why="GREETING defaults to Welcome"),
        ScriptCase("greeting", "t1", env={"NAME": w[1], "GREETING": "Hello"}, rc=0, stdout=f"Hello, {w[1]}!", why="GREETING is honoured"),
        ScriptCase("empty-greeting", "t2", env={"NAME": w[2], "GREETING": ""}, rc=0, stdout=f"Welcome, {w[2]}!",
                   why="an empty GREETING counts as unset (:- not -)"),
        ScriptCase("empty-extra", "t2", env={"NAME": w[3], "EXTRA": ""}, rc=0, stdout=f"Welcome, {w[3]}!", stderr_empty=True,
                   why="an empty EXTRA adds nothing"),
        ScriptCase("no-name", "t3", env={}, rc=1, stderr_nonempty=True, stdout="", why="NAME is required: message on stderr, exit 1"),
        ScriptCase("empty-name", "t3", env={"NAME": ""}, rc=1, stderr_nonempty=True, stdout="", why="an empty NAME is as bad as a missing one"),
        ScriptCase("extra", "t4", env={"NAME": w[4], "EXTRA": "night shift"}, rc=0, stdout=f"Welcome, {w[4]}! [night shift]",
                   why="EXTRA is appended in brackets on the same line"),
        ScriptCase("all", "t4", env={"NAME": w[0], "GREETING": "Hi", "EXTRA": "x y"}, rc=0, stdout=f"Hi, {w[0]}! [x y]",
                   stderr_empty=True, why="everything set, and no 'unbound variable' crash anywhere"),
        ScriptCase("guard", "constraint", env={"NAME": w[1]}, files={"guard.txt": "keep"}, files_unchanged=["guard.txt"],
                   why="the script leaves the files in its working directory alone"),
    ]


S8_README = """motd.sh

Reads three environment variables and prints one line:
  NAME      required. If it is unset or empty: message on stderr, exit 1, nothing on stdout.
  GREETING  optional, default "Welcome" (also when it is set but empty)
  EXTRA     optional; when non-empty append  " [EXTRA]"  to the line
Output:   <GREETING>, <NAME>! [EXTRA]
The script runs with `set -u`; keep it that way and make it work.
"""


def _s8_samples(rng):
    return {}


# =========================================================================== S9 find -print0 / spaces / zero files
S9_STARTER = '''#!/bin/bash
# total_size.sh DIR  -- total bytes of all *.dat files below DIR
find $1 -name '*.dat' | xargs wc -c | tail -1 | awk '{print "total=" $1}'
'''
S9_SOLUTION = '''#!/bin/bash
[ $# -eq 1 ] || { echo "usage: total_size.sh DIR" >&2; exit 64; }
dir=$1
[ -d "$dir" ] || { echo "total_size: no such directory: $dir" >&2; exit 1; }
total=0
while IFS= read -r -d '' f; do
  sz=$(wc -c < "$f")
  total=$((total + sz))
done < <(find "$dir" -type f -name '*.dat' -print0)
echo "total=$total"
'''


def _s9_cases(rng):
    w = _fixture_words(rng, 8)
    sizes = [rng.randint(5, 40) for _ in range(7)]

    def blob(n):
        return "x" * n
    flat = {f"d/{w[0]}.dat": blob(sizes[0]), f"d/{w[1]} {w[2]}.dat": blob(sizes[1]), f"d/{w[3]}.txt": blob(99)}
    nested = {f"d/a/{w[4]}.dat": blob(sizes[2]), f"d/a/b c/{w[5]}.dat": blob(sizes[3]), f"d/{w[6]}.dat": blob(sizes[4]), "d/skip.dat.bak": blob(77)}
    nl = {f"d/odd\nname.dat": blob(sizes[5]), f"d/{w[7]}.dat": blob(sizes[6])}
    return [
        ScriptCase("spaces", "t1", args=["d"], files=flat, rc=0, stdout=f"total={sizes[0] + sizes[1]}", why="names containing spaces"),
        ScriptCase("nested", "t4", args=["d"], files=nested, rc=0, stdout=f"total={sizes[2] + sizes[3] + sizes[4]}",
                   why="sub-directories (including a name with a space) and look-alike files"),
        ScriptCase("single", "t1", args=["d"], files={f"d/{w[0]}.dat": blob(sizes[0])}, rc=0, stdout=f"total={sizes[0]}", why="a single file"),
        ScriptCase("zero", "t2", args=["d"], files={f"d/{w[0]}.txt": "nope"}, rc=0, stdout="total=0", stderr_empty=True,
                   why="no .dat files at all must print total=0"),
        ScriptCase("newline-name", "t3", args=["d"], files=nl, rc=0, stdout=f"total={sizes[5] + sizes[6]}",
                   why="a file name that contains a newline"),
        ScriptCase("missing", "t2", args=["gone"], rc=1, stderr_nonempty=True, stdout="", why="missing directory"),
        ScriptCase("usage", "t2", args=[], rc=64, stderr_nonempty=True, stdout="", why="no argument"),
        ScriptCase("untouched", "constraint", args=["d"], files=flat, files_unchanged=[f"d/{w[0]}.dat", f"d/{w[3]}.txt"],
                   why="the files are only measured"),
    ]


S9_README = """total_size.sh DIR

Print   total=<bytes>   where <bytes> is the combined size in bytes of every regular file named *.dat anywhere below DIR.
  - works for names with spaces and even newlines; no .dat files -> total=0
  - DIR missing: stderr message, exit 1; wrong argument count: usage on stderr, exit 64
"""


def _s9_samples(rng):
    w = _fixture_words(rng, 3)
    return {f"data/{w[0]}.dat": "x" * 20, f"data/{w[1]} {w[2]}.dat": "y" * 31, "data/readme.txt": "ignore"}


# =========================================================================== S10 awk / sort top-N
S10_STARTER = '''#!/bin/bash
# top_ips.sh LOG [N]  -- most frequent client IPs
awk '{print $1}' $1 | sort | uniq -c | head -${2:-3}
'''
S10_SOLUTION = '''#!/bin/bash
[ $# -ge 1 ] && [ $# -le 2 ] || { echo "usage: top_ips.sh LOG [N]" >&2; exit 64; }
log=$1
n=${2:-3}
case $n in ''|*[!0-9]*|0) echo "top_ips: N must be a positive integer" >&2; exit 64 ;; esac
[ -r "$log" ] || { echo "top_ips: cannot read $log" >&2; exit 66; }
awk '{c[$1]++} END {for (ip in c) printf "%d %s\\n", c[ip], ip}' "$log" | sort -k1,1nr -k2,2 | head -n "$n"
'''


def _s10_cases(rng):
    ips = [f"10.0.{rng.randint(0, 9)}.{rng.randint(1, 250)}" for _ in range(9)]
    ips = list(dict.fromkeys(ips))[:7]
    weights = [9, 7, 7, 4, 2, 1, 1][:len(ips)]
    lines = []
    for ip, wgt in zip(ips, weights):
        for _ in range(wgt):
            lines.append(f'{ip} - - [26/Oct/2026:10:00:00 +0000] "GET /x{rng.randint(1, 9)} HTTP/1.1" 200 {rng.randint(100, 900)}')
    rng.shuffle(lines)
    log = "\n".join(lines) + "\n"
    counts: dict = {}
    for ln in lines:
        counts[ln.split()[0]] = counts.get(ln.split()[0], 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    exp = lambda k: [f"{c} {ip}" for ip, c in ordered[:k]]  # noqa: E731
    small = f'{ips[0]} - - [x] "GET / HTTP/1.1" 200 1\n{ips[1]} - - [x] "GET / HTTP/1.1" 200 1\n{ips[0]} - - [x] "GET / HTTP/1.1" 200 1\n'
    return [
        ScriptCase("top3", "t1", args=["access.log"], files={"access.log": log}, rc=0, stdout_lines=exp(3), why="default N=3, busiest first"),
        ScriptCase("top5", "t1", args=["access.log", "5"], files={"access.log": log}, rc=0, stdout_lines=exp(5), why="an explicit N"),
        ScriptCase("ties", "t2", args=["access.log", "4"], files={"access.log": log}, rc=0, stdout_lines=exp(4),
                   why="equal counts are ordered by address, ascending"),
        ScriptCase("format", "t2", args=["access.log", "1"], files={"access.log": log}, rc=0, stdout_lines=exp(1),
                   why="exactly 'COUNT IP' separated by one space"),
        ScriptCase("oversize", "t3", args=["access.log", "50"], files={"access.log": log}, rc=0, stdout_lines=exp(50),
                   why="N larger than the number of distinct addresses"),
        ScriptCase("small", "t3", args=["access.log"], files={"access.log": small}, rc=0, stdout_lines=[f"2 {ips[0]}", f"1 {ips[1]}"],
                   why="fewer addresses than N"),
        ScriptCase("bad-n", "t4", args=["access.log", "abc"], files={"access.log": log}, rc=64, stderr_nonempty=True, stdout="",
                   why="N must be a positive integer"),
        ScriptCase("zero-n", "t4", args=["access.log", "0"], files={"access.log": log}, rc=64, stderr_nonempty=True, stdout="", why="N=0"),
        ScriptCase("no-file", "t4", args=["absent.log"], rc=66, stderr_nonempty=True, stdout="", why="unreadable log"),
        ScriptCase("untouched", "constraint", args=["access.log"], files={"access.log": log}, files_unchanged=["access.log"],
                   why="the log is only read"),
    ]


S10_README = """top_ips.sh LOG [N]

LOG is a web access log whose lines start with the client IP. Print the N (default 3) most frequent clients,
one per line, as   COUNT IP   (a single space, no padding), busiest first; equal counts are ordered by IP ascending.
  - N larger than the number of distinct clients prints them all
  - N must be a positive integer: otherwise stderr message, exit 64
  - LOG unreadable: stderr message, exit 66
"""


def _s10_samples(rng):
    return {"access.log": "\n".join(f"10.0.0.{i % 4 + 1} - - [x] \"GET / HTTP/1.1\" 200 1" for i in range(14)) + "\n"}


# =========================================================================== registration
SPECS = {
    "sh-quote-spaces": dict(
        title="archive_logs.sh Breaks on Spaces and Special Characters", difficulty="easy", minutes=15, xp=150,
        file="archive_logs.sh", starter=S1_STARTER, solution=S1_SOLUTION, readme=S1_README, cases=_s1_cases, samples=_s1_samples,
        summary="Fix word splitting and unquoted expansions so a backup script copes with awkward file names.",
        ticket="The log archiver silently skips files whose names contain spaces and chokes on names with brackets or a leading dash. Make it robust.",
        symptom="`bash archive_logs.sh logs out` reports fewer files than exist and prints cp errors.",
        objectives=["Quote every expansion that holds a path", "Replace `for f in $(ls ...)` with a glob and guard against an unmatched pattern",
                    "Produce the exact summary line and exit statuses in the README", "Never modify the source files"],
        tasks=[("t1", "Copies files whose names contain spaces or shell metacharacters"), ("t2", "Prints the exact summary and copes with no .log files"),
               ("t3", "Fails with the right message and status for a missing directory or no arguments"),
               ("t4", "Skips directories, dotfiles and non-.log files in a mixed directory")],
        constraint_text="The source files are never modified or removed",
        hints=[(0, "Run it on the sample: `bash archive_logs.sh logs out; ls out`. Compare the count with `ls logs`."),
               (10, "`for f in $(ls ...)` splits on every whitespace character, and an unquoted `$f` is split again by cp. Parsing ls output is the root problem."),
               (25, "Loop over a glob directly: `for f in \"$src\"/*.log; do ... done` and quote every use of the variable. Use `cp -- \"$f\" \"$dest/\"` so a leading dash is not an option."),
               (40, "If nothing matches, the loop runs once with the literal pattern. Add `[ -f \"$f\" ] || continue` as the first line of the loop; it also skips directories named x.log."),
               (60, "Check argument count with `[ $# -eq 2 ]`, test the directory with `[ -d \"$src\" ]`, write errors to stderr with `>&2`, and end with `echo \"archived $count file(s)\"`.")],
        solution_text="Loop over \"$src\"/*.log with quoting, `[ -f \"$f\" ] || continue`, cp -- and the exact messages.",
        tags=["bash", "quoting", "word-splitting", "globbing"], learn=["Why $(ls) is wrong", "Quote every expansion", "Unmatched globs", "cp -- and option parsing"]),
    "sh-exit-status-usage": dict(
        title="check_usage.sh Always Exits 0 and Compares Numbers as Text", difficulty="medium", minutes=20, xp=200,
        file="check_usage.sh", starter=S2_STARTER, solution=S2_SOLUTION, readme=S2_README, cases=_s2_cases, samples=_s2_samples,
        summary="Numeric comparison, exit statuses a monitoring system can act on, and input validation.",
        ticket="Nagios-style checks call check_usage.sh, but it reports 9% as a warning, misses 100%, and always exits 0 so nothing ever alerts.",
        symptom="`bash check_usage.sh df.txt; echo $?` prints WARNING lines for tiny values and always 0.",
        objectives=["Compare as integers with -ge, not with [[ > ]]", "Return 0/1/2 for ok/warning/critical (worst wins)",
                    "Honour WARN and CRIT from the environment", "Validate input and fail with 64/65"],
        tasks=[("t1", "Healthy filesystems print the OK line and exit 0 (9% is not above 75)"), ("t2", "Warning level exits 1 and prints WARNING lines"),
               ("t3", "Critical level exits 2, including 100%"), ("t4", "WARN/CRIT overrides work and bad input exits 64/65")],
        constraint_text="The input file is only read, never modified",
        hints=[(0, "Run it on the sample and print the status: `bash check_usage.sh df.txt; echo status=$?`."),
               (10, "Inside [[ ]], `>` compares strings: \"9\" sorts after \"75\". Use `[ \"$pct\" -ge \"$warn\" ]` for integers."),
               (25, "The script must remember the worst level seen: keep a variable, raise it to 1 on warning and 2 on critical, and `exit \"$worst\"` at the end."),
               (40, "Strip the % with `pct=${pct%\\%}`, reject anything that is not digits with `case $pct in ''|*[!0-9]*) ...;; esac`, and print errors on stderr with `>&2`."),
               (60, "When nothing is at or above WARN print `OK: all filesystems below ${warn}%`. Use `[ -r \"$file\" ]` before reading and `exit 64`/`exit 65` for the two input errors.")],
        solution_text="Integer comparison with -ge, a worst-status variable, and explicit exit codes 0/1/2/64/65.",
        tags=["bash", "exit-codes", "arithmetic", "monitoring"], learn=["[ -ge ] vs [[ > ]]", "Exit statuses as an API", "Validate numeric input", "Read a file line by line"]),
    "sh-pipefail-strict": dict(
        title="count_errors.sh Reports 0 for a Missing Log", difficulty="medium", minutes=20, xp=200,
        file="count_errors.sh", starter=S3_STARTER, solution=S3_SOLUTION, readme=S3_README, cases=_s3_cases, samples=_s3_samples,
        summary="Strict mode and pipelines: fail loudly on real errors but treat 'no matches' as a normal result.",
        ticket="A dashboard shows zero errors every night even on days the log rotation broke and the file did not exist. Make the counter trustworthy.",
        symptom="`bash count_errors.sh nothere.log` prints 0 and exits 0.",
        objectives=["Understand why a pipeline's status is the last command's", "Fail with status 1 and a stderr message when the file is unreadable",
                    "Keep `no ERROR lines` a success that prints 0 (grep's exit 1 must not abort)", "Validate the argument count"],
        tasks=[("t1", "Counts ERROR lines, including in a file name with a space"), ("t2", "Prints 0 and exits 0 when there are no errors or the file is empty"),
               ("t3", "A missing or unreadable file fails loudly (stderr, exit 1, nothing on stdout)"), ("t4", "Wrong argument count prints usage and exits 2")],
        constraint_text="The log file is only read",
        hints=[(0, "Try `bash count_errors.sh nothere.log; echo $?` and `echo ERROR | grep ERROR | wc -l; false | cat; echo ${PIPESTATUS[*]}`."),
               (10, "A pipeline exits with the status of its LAST command (wc), so failures of cat or grep vanish. `set -o pipefail` makes it the first non-zero status."),
               (25, "Add `set -euo pipefail`, but note: grep exits 1 when it finds nothing, which is not an error here. Use `grep -c ... || true` or test for the file first."),
               (40, "Check `[ -r \"$f\" ]` explicitly and print a message with `>&2` before `exit 1`; quote \"$1\" so names with spaces work."),
               (60, "`n=$(grep -c ERROR \"$f\" || true); echo \"$n\"` prints 0 for a clean log. `[ $# -eq 1 ] || { echo usage >&2; exit 2; }` handles the arguments.")],
        solution_text="set -euo pipefail, an explicit readability test, grep -c with || true, and a usage check.",
        tags=["bash", "pipefail", "set-e", "error-handling"], learn=["Pipeline exit status", "set -euo pipefail and its traps", "grep exit codes", "Fail loudly on bad input"]),
    "sh-glob-nomatch": dict(
        title="purge_tmp.sh Fails When No .tmp Files Exist", difficulty="easy", minutes=15, xp=150,
        file="purge_tmp.sh", starter=S4_STARTER, solution=S4_SOLUTION, readme=S4_README, cases=_s4_cases, samples=_s4_samples,
        summary="The unmatched-glob trap, quoting and deleting only what you mean to delete.",
        ticket="The nightly purge job errors out on quiet days with `rm: cannot remove '/x/*.tmp'`, and last week it left a directory that had .tmp in its name untouched while failing.",
        symptom="`bash purge_tmp.sh empty` prints an rm error and a wrong count.",
        objectives=["Explain what the shell does with a glob that matches nothing", "Skip the literal pattern and anything that is not a regular file",
                    "Quote paths so names with spaces work", "Print the exact summary and use the documented exit statuses"],
        tasks=[("t1", "Removes *.tmp files, including names with spaces, and nothing else"), ("t2", "No match is not an error: removed 0 file(s), exit 0, silent stderr"),
               ("t3", "Never removes directories named x.tmp or files in sub-directories"), ("t4", "Missing directory and missing argument fail properly")],
        constraint_text="Files that are not *.tmp survive",
        hints=[(0, "Run it on a directory without .tmp files: `mkdir empty; bash purge_tmp.sh empty`. Then `echo empty/*.tmp`."),
               (10, "When a glob matches nothing, bash passes the pattern text itself to the command. The loop body then runs once with the literal `*.tmp`."),
               (25, "Guard the loop body: `[ -f \"$f\" ] || continue`. `-f` is false for the literal pattern AND for directories such as `x.tmp`."),
               (40, "Quote `\"$dir\"/*.tmp` and `rm -- \"$f\"`; the quotes go around the variable only, the `*` must stay outside them."),
               (60, "Check `[ $# -eq 1 ]` (usage, exit 64) and `[ -d \"$dir\" ]` (exit 1, stderr), count in a variable and finish with `echo \"removed $n file(s)\"`.")],
        solution_text="Quoted glob, `[ -f \"$f\" ] || continue`, rm --, and the documented messages and statuses.",
        tags=["bash", "globbing", "nullglob", "rm"], learn=["Unmatched glob behaviour", "[ -f ] guards", "Quote paths, not wildcards", "rm --"]),
    "sh-csv-sum-subshell": dict(
        title="sum_column.sh Always Prints total=0", difficulty="medium", minutes=20, xp=200,
        file="sum_column.sh", starter=S5_STARTER, solution=S5_SOLUTION, readme=S5_README, cases=_s5_cases, samples=_s5_samples,
        summary="The pipe-into-while subshell, header-driven CSV parsing and missing trailing newlines.",
        ticket="The finance export script always reports total=0 even though the CSV has data. It also ignores which column was asked for.",
        symptom="`bash sum_column.sh sales.csv qty` prints total=0.",
        objectives=["Find why variables set inside `cat | while read` are lost", "Pick the column by its header name", "Handle files with no trailing newline and blank lines",
                    "Return the documented errors for unknown columns, unreadable files and usage"],
        tasks=[("t1", "Sums the named column regardless of its position"), ("t2", "Handles a missing final newline, blank lines and a header-only file"),
               ("t3", "Unknown column, unreadable file and wrong arguments fail as documented"), ("t4", "A larger realistic file with all the quirks")],
        constraint_text="The CSV is only read",
        hints=[(0, "Run it on sales.csv, then test the idea: `x=0; echo 1 | while read a; do x=5; done; echo $x`."),
               (10, "Each side of a pipe runs in its own subshell, so `total` changes inside the loop disappear when the pipe ends. Redirect the file into the loop (`done < \"$file\"`) or use awk."),
               (25, "The first line is a header: find the index of COLUMN in it and skip the header when summing. `read -r` plus `IFS=,` splits the fields; awk -F, does it for you."),
               (40, "`while read` drops a last line that lacks a newline unless you add `|| [ -n \"$line\" ]`. awk handles it natively. Skip empty lines before doing arithmetic."),
               (60, "An awk one-liner works: set `idx` from the header (NR==1), add `$idx` for later lines, and in END print `total=` plus the sum. Exit 3 when idx was never found.")],
        solution_text="Avoid the pipe-into-while subshell (redirect or awk), map the header to an index and validate arguments.",
        tags=["bash", "subshell", "while-read", "csv", "awk"], learn=["Pipes create subshells", "IFS and read -r", "Last line without newline", "Header-driven parsing"]),
    "sh-getopts-cli": dict(
        title="deploy.sh Takes Positional Arguments Instead of Options", difficulty="medium", minutes=25, xp=200,
        file="deploy.sh", starter=S6_STARTER, solution=S6_SOLUTION, readme=S6_README, cases=_s6_cases, samples=_s6_samples,
        summary="getopts: option parsing in any order, required options, validation and clear exit statuses.",
        ticket="The deploy helper must accept -n/-e/-v/-h like the other team tools, in any order, with proper errors instead of a half-printed plan.",
        symptom="`bash deploy.sh -n web -e prod` prints `deploy -n to web`.",
        objectives=["Parse options with getopts, including values attached to flags", "Require -n, default -e to staging and validate it",
                    "Handle -h and unknown options with the documented streams and statuses", "Support names containing spaces"],
        tasks=[("t1", "Options work in any order, with attached values, -v and quoted names"), ("t2", "Unknown environment, missing -n and missing option values fail with 65/64"),
               ("t3", "-h prints usage on stdout and exits 0; unknown options exit 64"), ("t4", "All options together produce the documented output")],
        constraint_text="The script leaves the files in its working directory alone",
        hints=[(0, "Try `bash deploy.sh -e prod -n web` and `bash deploy.sh -n web -v` to see what the positional version does."),
               (10, "`while getopts \":n:e:vh\" opt; do case $opt in ... esac; done` parses flags; a colon after a letter means it takes a value (in $OPTARG)."),
               (25, "The leading colon in the optstring switches getopts to quiet mode: unknown options arrive as `?` and missing values as `:`, so you can print your own message."),
               (40, "Validate after the loop: empty `$name` -> usage on stderr and exit 64; `case $env in staging|prod) ;; *) ... exit 65 ;; esac`."),
               (60, "Print usage to STDOUT for -h and exit 0 immediately; print `deploy $name to $env` and, only when -v was given, `verbose: on`.")],
        solution_text="getopts with a leading-colon optstring, defaults, validation and explicit exit codes.",
        tags=["bash", "getopts", "cli", "exit-codes"], learn=["getopts optstrings", "OPTARG/OPTIND", "Usage to stderr vs stdout", "Validate after parsing"]),
    "sh-trap-cleanup": dict(
        title="build_report.sh Leaves Scratch Directories Behind", difficulty="hard", minutes=25, xp=250,
        file="build_report.sh", starter=S7_STARTER, solution=S7_SOLUTION, readme=S7_README, cases=_s7_cases, samples=_s7_samples,
        summary="mktemp and trap EXIT so cleanup happens on every exit path, without touching other people's files.",
        ticket="/tmp fills up with report.* directories on every failed run, and one night the script's predictable name collided with another job's.",
        symptom="After a failed run `ls ${TMPDIR:-/tmp}` still shows report.NNNN.",
        objectives=["Create the scratch directory safely with mktemp -d under ${TMPDIR:-/tmp}", "Remove it with a trap on EXIT so every path is covered",
                    "Fail with the documented statuses (1 unreadable, 3 abort marker, 64 usage)", "Leave other files in $TMPDIR untouched"],
        tasks=[("t1", "Prints the sorted unique lines"), ("t2", "No scratch directory is left after a successful run"),
               ("t3", "No scratch directory is left after any failure path (missing input, abort marker, usage)"),
               ("t4", "Correct output and a clean $TMPDIR together, with unrelated files untouched")],
        constraint_text="The input and unrelated files in $TMPDIR are left alone",
        hints=[(0, "Run it twice and look: `bash build_report.sh names.txt; ls ${TMPDIR:-/tmp} | head`. Predictable names like report.$$ are also a race hazard."),
               (10, "`work=$(mktemp -d \"${TMPDIR:-/tmp}/report.XXXXXX\")` creates a unique private directory."),
               (25, "A `rm -rf` at the end only runs on success. `trap 'rm -rf \"$work\"' EXIT` runs on every exit, including `exit 3` and errors under set -e."),
               (40, "Register the trap right after mktemp succeeds, before any code that can fail. Check the input BEFORE creating the directory when you can, but the abort marker is only detected after it exists."),
               (60, "Use single quotes around the trap command so `$work` is expanded when the trap fires, and never `rm -rf \"$TMPDIR\"` itself.")],
        solution_text="mktemp -d under ${TMPDIR:-/tmp} plus trap 'rm -rf \"$work\"' EXIT; documented exit codes.",
        tags=["bash", "trap", "mktemp", "cleanup", "signals"], learn=["trap EXIT", "mktemp -d", "Cleanup on all paths", "Quoting inside trap commands"]),
    "sh-defaults-nounset": dict(
        title="motd.sh Crashes With 'unbound variable' Under set -u", difficulty="easy", minutes=15, xp=150,
        file="motd.sh", starter=S8_STARTER, solution=S8_SOLUTION, readme=S8_README, cases=_s8_cases, samples=_s8_samples,
        summary="Parameter expansion defaults, required variables and the difference between unset and empty.",
        ticket="The login banner script dies with 'unbound variable' on hosts that do not set GREETING or EXTRA, and prints an empty name when NAME is blank.",
        symptom="`NAME=ann bash motd.sh` prints `motd.sh: line 4: GREETING: unbound variable`.",
        objectives=["Give optional variables defaults with ${VAR:-default}", "Treat an empty value like an unset one where the contract says so",
                    "Make NAME required with ${NAME:?message} (stderr, exit 1)", "Append the optional EXTRA text without tripping set -u"],
        tasks=[("t1", "Defaults GREETING to Welcome and honours it when set"), ("t2", "Empty GREETING falls back; empty EXTRA adds nothing"),
               ("t3", "Missing or empty NAME fails with a message on stderr and exit 1"), ("t4", "EXTRA is appended in brackets and nothing crashes with everything set")],
        constraint_text="The script leaves the files in its working directory alone",
        hints=[(0, "Run `NAME=ann bash motd.sh` and `NAME=ann GREETING= bash motd.sh` to see the two failure modes."),
               (10, "With `set -u`, expanding an unset variable aborts. `${VAR:-default}` expands to default when VAR is unset OR empty (`${VAR-default}` only when unset)."),
               (25, "For a required variable use `${NAME:?NAME is required}`: it prints the message to stderr and exits (status 1 in a script)."),
               (40, "`[ -n \"${EXTRA:-}\" ]` is a set -u safe test for an optional variable; build the line in a variable and append ` [$EXTRA]` only when non-empty."),
               (60, "Keep `set -u` at the top; `echo \"$greeting, $name!\"` once both variables are assigned from expansions with defaults.")],
        solution_text="${NAME:?...}, ${GREETING:-Welcome}, ${EXTRA:-} tests, set -u kept.",
        tags=["bash", "parameter-expansion", "set-u", "defaults"], learn=["${var:-d} vs ${var-d}", "${var:?msg}", "set -u safe tests", "Unset vs empty"]),
    "sh-find-null-safe": dict(
        title="total_size.sh Breaks on Spaces and Prints Nothing for Empty Trees", difficulty="hard", minutes=25, xp=250,
        file="total_size.sh", starter=S9_STARTER, solution=S9_SOLUTION, readme=S9_README, cases=_s9_cases, samples=_s9_samples,
        summary="find -print0 with a NUL-delimited read loop: file names with spaces and newlines, and the zero-match case.",
        ticket="The capacity report undercounts directories with spaces in file names, prints a blank total for empty trees and once crashed on a name with a newline.",
        symptom="`bash total_size.sh data` prints the wrong total, or `total=` with no number.",
        objectives=["Stop splitting find output on whitespace", "Pass names NUL-delimited from find to the reader", "Sum sizes in the main shell and print total=0 for no files",
                    "Keep sub-directories and look-alike names (.dat.bak) correct"],
        tasks=[("t1", "Totals files whose names contain spaces and single-file trees"), ("t2", "Prints total=0 for a tree without .dat files; documented errors for missing dir/arguments"),
               ("t3", "Handles a file name containing a newline"), ("t4", "Walks sub-directories and ignores look-alike names")],
        constraint_text="The measured files are never modified",
        hints=[(0, "Create a file with a space: `touch 'data/my file.dat'` and run the script on data."),
               (10, "`find | xargs` splits on whitespace. `find ... -print0 | xargs -0 ...` uses NUL, which cannot occur in a file name."),
               (25, "In bash: `while IFS= read -r -d '' f; do ...; done < <(find \"$dir\" -type f -name '*.dat' -print0)` reads NUL-delimited names without a subshell."),
               (40, "`wc -c < \"$f\"` prints just the byte count; add it to a running total with `$((total + sz))`. Initialise `total=0` so an empty tree prints total=0."),
               (60, "Match files with `-type f -name '*.dat'`: that excludes directories and names such as x.dat.bak. Print `total=$total` at the end.")],
        solution_text="find -print0 piped into a `read -d ''` loop (process substitution), a running total initialised to 0.",
        tags=["bash", "find", "print0", "xargs", "process-substitution"], learn=["Why names need NUL delimiters", "read -d ''", "Process substitution vs pipe", "Initialise accumulators"]),
    "sh-awk-top-talkers": dict(
        title="top_ips.sh Lists the Wrong Clients in the Wrong Order", difficulty="medium", minutes=25, xp=200,
        file="top_ips.sh", starter=S10_STARTER, solution=S10_SOLUTION, readme=S10_README, cases=_s10_cases, samples=_s10_samples,
        summary="sort/uniq/awk reporting: order by count, break ties deterministically, format exactly, validate N.",
        ticket="The abuse report script is supposed to show the busiest clients but lists them alphabetically with padded counts and ignores bad N values.",
        symptom="`bash top_ips.sh access.log` shows low-traffic addresses first.",
        objectives=["Count occurrences per client", "Order by count descending then address ascending", "Format as exactly `COUNT IP`",
                    "Handle N (default, oversize, invalid) and unreadable logs"],
        tasks=[("t1", "Default top 3 and explicit N are ordered by count, busiest first"), ("t2", "Ties are ordered by address and the format is exactly `COUNT IP`"),
               ("t3", "N larger than the number of clients, and fewer clients than N"), ("t4", "Invalid N and unreadable log fail with 64/66")],
        constraint_text="The log is only read",
        hints=[(0, "Run `awk '{print $1}' access.log | sort | uniq -c | sort -rn | head` by hand and compare with the script's output."),
               (10, "uniq -c output has leading spaces and sorts alphabetically by address, not by count. `sort -rn` sorts numerically, descending."),
               (25, "To make ties deterministic sort with two keys: `sort -k1,1nr -k2,2` (count descending, then address ascending)."),
               (40, "Let awk produce the exact format: `awk '{c[$1]++} END {for (ip in c) printf \"%d %s\\n\", c[ip], ip}'` and then sort that output."),
               (60, "Validate N with `case $n in ''|*[!0-9]*|0) ... exit 64;; esac` before using it with `head -n \"$n\"`; check `[ -r \"$log\" ]` for exit 66.")],
        solution_text="awk counts per IP, sort -k1,1nr -k2,2, head -n N, with validation of N and the log.",
        tags=["bash", "awk", "sort", "uniq", "pipelines"], learn=["Pipeline stages and their ordering", "sort keys", "awk associative arrays", "Validate numeric arguments"]),
}


def _make_setup(slug: str, spec: ScriptLabSpec):
    def setup(state):
        add_user(state, "student")
        mkdir(state, LAB_DIR, "755", "student", "student")
        seed = int(time.time() * 1000) % (2 ** 31)
        rng = random.Random(seed)
        d = lx(state)
        d["seed"] = seed
        d["real_bash"] = True
        d["lab_dir"] = LAB_DIR
        mkfile(state, f"{LAB_DIR}/{spec.script}", spec.starter, "755", "student", "student")
        mkfile(state, f"{LAB_DIR}/README.txt", spec.readme, "644", "student", "student")
        for rel, content in spec.samples(rng).items():
            parent = f"{LAB_DIR}/{rel.rsplit('/', 1)[0]}" if "/" in rel else None
            if parent:
                mkdir(state, parent, "755", "student", "student")
            mkfile(state, f"{LAB_DIR}/{rel}", content, "644", "student", "student")
        state.set_prompt_user("student")
        state.cwd = LAB_DIR
        state.env["HOME"] = "/home/student"
        remember(state, "script", spec.script)
    return setup


def _register_all() -> None:
    for slug, c in SPECS.items():
        spec = ScriptLabSpec(script=c["file"], starter=c["starter"], readme=c["readme"], cases=c["cases"], solution=c["solution"],
                             samples=c["samples"], min_bash=c.get("min_bash", 3))
        register(Lab(
            slug=slug, tech="shell-script", title=c["title"], difficulty=c["difficulty"], minutes=c["minutes"], xp=c["xp"],
            priority="Medium", summary=c["summary"], ticket=c["ticket"], symptom=c["symptom"], objectives=c["objectives"], hints=c["hints"],
            solution=c["solution_text"], tags=c["tags"], learn=c["learn"], setup=_make_setup(slug, spec),
            tasks=[Task(tid, text, lambda st: (False, "script lab")) for tid, text in c["tasks"]],
            constraint_text=c["constraint_text"], constraint=lambda st: (True, ""), fix=[], script=spec, hostname="build-host-01",
            limits=["Scripts are run by real bash in an isolated sandbox with no network; only the files in your lab directory are staged.",
                    "The terminal is a training shell: system commands such as systemctl are not available to a script you run here.",
                    "Hidden test inputs change every session; matching the sample output is not enough."],
        ))


_register_all()

_CACHE: dict = {}


def run_script_lab(state, lab: Lab) -> tuple:
    """(results, ran_ok): run all hidden cases against the learner's script file, cached briefly."""
    spec: ScriptLabSpec = lab.script
    text = state.read_file(f"{LAB_DIR}/{spec.script}")
    seed = lx(state).get("seed", 1)
    key = (lab.slug, hashlib.sha1((text or "").encode()).hexdigest(), seed)
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < 20:
        return hit[1]
    if text is None:
        res = [CaseResult("missing", "t1", True, False, f"{LAB_DIR}/{spec.script} no longer exists")]
        return res
    cases = spec.cases(random.Random(seed))
    results = run_cases(text, cases, min_bash=spec.min_bash)
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[key] = (time.time(), results)
    return results


def script_task_results(state, lab: Lab) -> list:
    results = run_script_lab(state, lab)
    out = []
    for t in lab.tasks:
        mine = [r for r in results if r.task == t.id]
        if not mine:
            out.append({"id": t.id, "text": t.text, "done": False, "detail": "no test results"})
            continue
        bad = next((r for r in mine if not r.ok), None)
        if bad is None:
            out.append({"id": t.id, "text": t.text, "done": True, "detail": ""})
        else:
            out.append({"id": t.id, "text": t.text, "done": False, "detail": bad.detail})
    cons = [r for r in results if r.task == "constraint"]
    bad = next((r for r in cons if not r.ok), None)
    out.append({"id": "constraint", "text": lab.constraint_text, "done": bad is None, "detail": "" if bad is None else bad.detail})
    return out
