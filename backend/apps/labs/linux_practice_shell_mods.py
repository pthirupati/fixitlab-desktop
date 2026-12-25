"""Shell-script exercise modules: one bash function with one real defect, its correct form and hidden behaviour tests.

A lab combines three modules into one script with a subcommand each, so the modules cannot interfere.  `@F@` in the
code is the function name.  Cases receive a random generator and return dictionaries of `ScriptCase` arguments; `args`
are the arguments after the subcommand.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Callable


@dataclass
class Mod:
    key: str
    cmd: str            # subcommand
    name: str           # short name used in titles
    bad: str
    good: str
    cases: Callable     # rng -> list[dict]
    contract: str       # behaviour, shown in the README
    symptom: str
    concept: str
    shape: str


MODS: dict = {}


def mod(key, cmd, name, contract, symptom, concept, shape, bad, good):
    def deco(fn):
        fn_name = cmd.replace("-", "_") + "_cmd"
        MODS[key] = Mod(key, cmd, name, bad.strip("\n").replace("@F@", fn_name), good.strip("\n").replace("@F@", fn_name), fn, contract, symptom, concept, shape)
        return fn
    return deco


_WORDS = ["alpha", "bravo", "cedar", "delta", "ember", "falcon", "garnet", "harbor", "indigo", "juniper", "kestrel", "lagoon", "meadow",
          "nickel", "onyx", "pepper", "quartz", "raven", "sorrel", "tundra", "umber", "violet", "willow", "yarrow", "zephyr"]


def words(rng: random.Random, n: int) -> list:
    return rng.sample(_WORDS, n)


def C(cid, args=(), **kw) -> dict:
    return {"id": cid, "args": list(args), **kw}


def lines(*xs) -> str:
    return "".join(f"{x}\n" for x in xs)


# =========================================================================== variables
@mod("v_default", "greet", "default values", "greet [NAME]: print `hello NAME`; NAME defaults to the environment variable WHO, then to `world`.",
     "greeting without a name prints a bare `hello`", "${VAR:-fallback} substitutes a value when VAR is unset or empty; defaults can be nested.", "name=${1:-${WHO:-world}}",
     """
@F@() {
  name=$1
  echo "hello $name"
}""", """
@F@() {
  local name=${1:-${WHO:-world}}
  echo "hello $name"
}""")
def _v_default(r):
    a, b = words(r, 2)
    return [C("arg", [a], stdout=f"hello {a}"), C("env", [], env={"WHO": b}, stdout=f"hello {b}"), C("none", [], stdout="hello world"),
            C("empty", [""], env={"WHO": a}, stdout=f"hello {a}")]


@mod("v_unbound", "label", "unbound variable", "label NAME [SUFFIX]: print NAME-SUFFIX, or just NAME when no suffix is given.",
     "with `set -u` the command dies on the optional argument", "Under set -u an unset parameter is an error; ${2:-} reads it safely.", 'suffix=${2:-}; echo "$1${suffix:+-$suffix}"',
     """
@F@() {
  set -u
  local suffix=$2
  echo "$1-$suffix"
}""", """
@F@() {
  set -u
  local suffix=${2:-}
  echo "$1${suffix:+-$suffix}"
}""")
def _v_unbound(r):
    a, b = words(r, 2)
    return [C("both", [a, b], stdout=f"{a}-{b}", rc=0), C("one", [a], stdout=a, rc=0, stderr_empty=True)]


@mod("v_readonly", "limit", "readonly variable", "limit [N]: print `limit=N`; without N use the built-in limit 100.",
     "passing a limit fails with `readonly variable`", "A readonly name cannot be assigned again; decide the value first, then freeze it.", "readonly LIMIT=${1:-100}",
     """
@F@() {
  readonly LIMIT=100
  [ $# -gt 0 ] && LIMIT=$1
  echo "limit=$LIMIT"
}""", """
@F@() {
  local -r LIMIT=${1:-100}
  echo "limit=$LIMIT"
}""")
def _v_readonly(r):
    n = r.randint(101, 999)
    return [C("given", [str(n)], stdout=f"limit={n}", rc=0, stderr_empty=True), C("default", [], stdout="limit=100", rc=0)]


@mod("v_local", "total", "variable scope", "total FILE...: print `FILE LINES` for every file, then `total N`.",
     "the grand total is wrong because a helper overwrites the caller's variable", "Variables are global unless declared local inside the function.", "local count inside the helper",
     """
_lines_of() {
  count=$(wc -l < "$1" | tr -d ' ')
  echo "$1 $count"
}
@F@() {
  count=0
  for f in "$@"; do
    _lines_of "$f"
    count=$((count + count))
  done
  echo "total $count"
}""", """
_lines_of() {
  local count
  count=$(wc -l < "$1" | tr -d ' ')
  echo "$1 $count"
}
@F@() {
  local total=0 f
  for f in "$@"; do
    _lines_of "$f"
    total=$((total + $(wc -l < "$f")))
  done
  echo "total $total"
}""")
def _v_local(r):
    a, b, c = words(r, 3)
    n = [r.randint(1, 4), r.randint(1, 4), r.randint(9, 12)]  # twice the last count never equals the sum
    files = {x: lines(*range(k)) for x, k in zip((a, b, c), n)}
    return [C("three", [a, b, c], files=files, stdout=lines(*[f"{x} {k}" for x, k in zip((a, b, c), n)], f"total {sum(n)}"))]


@mod("v_expand", "stem", "parameter expansion", "stem PATH...: print each file name without its directory and without the last extension.",
     "names with several dots or spaces come out truncated", "${p##*/} removes the directory, ${b%.*} only the last extension; quote every expansion.", 'b=${p##*/}; echo "${b%.*}"',
     """
@F@() {
  for p in $@; do
    basename $p | cut -d. -f1
  done
}""", """
@F@() {
  local p b
  for p in "$@"; do
    b=${p##*/}
    echo "${b%.*}"
  done
}""")
def _v_expand(r):
    a, b, c = words(r, 3)
    return [C("dots", [f"/var/x/{a}.{b}.log", f"{c}.txt"], stdout=lines(f"{a}.{b}", c)), C("space", [f"dir one/{a} {b}.csv", c], stdout=lines(f"{a} {b}", c))]


@mod("v_subshell", "count-errors", "variable lost in a pipeline", "count-errors FILE: print the number of lines containing ERROR.",
     "it always reports 0", "Each side of a pipe runs in a subshell, so variables changed there vanish.", "while read ...; done < \"$1\"",
     """
@F@() {
  local n=0
  cat "$1" | while read -r line; do
    case $line in *ERROR*) n=$((n+1)) ;; esac
  done
  echo "$n"
}""", """
@F@() {
  local n=0 line
  while read -r line || [ -n "$line" ]; do
    case $line in *ERROR*) n=$((n+1)) ;; esac
  done < "$1"
  echo "$n"
}""")
def _v_subshell(r):
    k, m = r.randint(2, 7), r.randint(1, 5)
    rows = ["ERROR x"] * k + ["INFO y"] * m
    r.shuffle(rows)
    return [C("mixed", ["app.log"], files={"app.log": lines(*rows)}, stdout=str(k)), C("none", ["app.log"], files={"app.log": "ok\n"}, stdout="0")]


@mod("v_zero", "next-id", "leading zeros", "next-id NUMBER: print NUMBER+1 padded with zeros to four digits.",
     "ids such as 0009 fail with `value too great for base`", "A leading 0 means octal in arithmetic; force base ten with 10#.", 'printf "%04d\\n" $((10#$1 + 1))',
     """
@F@() {
  local n=$(($1 + 1))
  printf '%04d\\n' $n
}""", """
@F@() {
  printf '%04d\\n' $((10#$1 + 1))
}""")
def _v_zero(r):
    a = r.choice([8, 9, 18, 19, 80, 89, 99])
    b = r.randint(10, 70)
    return [C("eights", [f"{a:04d}"], stdout=f"{a + 1:04d}", rc=0), C("octalish", [f"{b:04d}"], stdout=f"{b + 1:04d}", rc=0)]


@mod("v_export", "deploy", "exported variable", "deploy STAGE: run `bin/runner` with bash; it reads the environment variable STAGE.",
     "the helper reports that STAGE is empty", "Only exported variables reach child processes.", "STAGE=$1 bash bin/runner",
     """
@F@() {
  STAGE=$1
  bash bin/runner
}""", """
@F@() {
  STAGE=$1 bash bin/runner
}""")
def _v_export(r):
    a = r.choice(["dev", "qa", "uat", "prod", "lab"]) + str(r.randint(1, 9))
    return [C("stage", [a], files={"bin/runner": 'echo "deploying to ${STAGE:-nowhere}"\n'}, stdout=f"deploying to {a}")]


# =========================================================================== conditionals
@mod("c_numeric", "threshold", "numeric comparison", "threshold VALUE LIMIT: print `high` when VALUE is greater than LIMIT, else `ok`.",
     "9 is reported as higher than 80", "`>` inside [[ ]] compares text; use -gt or (( )).", "if (( $1 > $2 ))",
     """
@F@() {
  if [[ $1 > $2 ]]; then echo high; else echo ok; fi
}""", """
@F@() {
  if (($1 > $2)); then echo high; else echo ok; fi
}""")
def _c_numeric(r):
    lim = r.randint(20, 89)
    return [C("small", ["9", str(lim)], stdout="ok"), C("big", ["100", str(lim)], stdout="high"), C("equal", [str(lim), str(lim)], stdout="ok"),
            C("above", [str(lim + 1), str(lim)], stdout="high")]


@mod("c_filetest", "kind", "file type test", "kind PATH: print `dir`, `file`, `empty` (a regular file of size 0) or `missing`.",
     "directories and empty files are misreported", "-d, -s, -f and -e test different things; order the tests from specific to general.", "[ -d ] then [ ! -e ] then [ ! -s ]",
     """
@F@() {
  if [ -e $1 ]; then echo file; else echo missing; fi
}""", """
@F@() {
  if [ -d "$1" ]; then echo dir
  elif [ ! -e "$1" ]; then echo missing
  elif [ ! -s "$1" ]; then echo empty
  else echo file; fi
}""")
def _c_filetest(r):
    a, b, c = words(r, 3)
    files = {f"{a} dir/x": "x\n", f"{b} data": "1\n", c: ""}
    return [C("dir", [f"{a} dir"], files=files, stdout="dir"), C("file", [f"{b} data"], files=files, stdout="file"), C("empty", [c], files=files, stdout="empty"),
            C("missing", ["nothing here"], files=files, stdout="missing")]


@mod("c_divzero", "percent", "division by zero", "percent PART WHOLE: print the integer percentage; when WHOLE is 0 print `n/a` and succeed.",
     "an idle counter makes the script die with a division by 0", "Arithmetic on a zero divisor is an error; test it first.", '[ "$2" -eq 0 ] && { echo n/a; return 0; }',
     """
@F@() {
  echo $(($1 * 100 / $2))
}""", """
@F@() {
  [ "$2" -eq 0 ] && { echo "n/a"; return 0; }
  echo $(($1 * 100 / $2))
}""")
def _c_divzero(r):
    w = r.randint(5, 60)
    p = r.randint(1, w)
    return [C("normal", [str(p), str(w)], stdout=str(p * 100 // w), rc=0), C("zero", ["0", "0"], stdout="n/a", rc=0, stderr_empty=True)]


@mod("c_answer", "confirm", "yes/no matching", "confirm ANSWER: exit 0 and print `yes` for y or yes in any letter case; otherwise print `no` and exit 1.",
     "`Y` and `YES` are refused while `yesterday` is accepted", "case patterns match the whole word; character classes handle letter case.", "case $1 in [yY]|[yY][eE][sS]) ...",
     """
@F@() {
  if [[ $1 == y* ]]; then echo yes; else echo no; return 1; fi
}""", """
@F@() {
  case $1 in
    [yY] | [yY][eE][sS]) echo yes ;;
    *) echo no; return 1 ;;
  esac
}""")
def _c_answer(r):
    good = r.choice(["Y", "YES", "Yes", "yEs"])
    return [C("upper", [good], stdout="yes", rc=0), C("plain", ["y"], stdout="yes", rc=0), C("trap", ["yesterday"], stdout="no", rc=1), C("empty", [""], stdout="no", rc=1)]


@mod("c_empty", "require", "empty test", "require VALUE: print `ok: VALUE` when VALUE is not empty; otherwise print `missing` and exit 2.",
     "values with spaces cause `too many arguments` and empty values pass", "Quote the operand of test: unquoted, it disappears or splits.", '[ -n "$1" ]',
     """
@F@() {
  if [ -n $1 ]; then echo "ok: $1"; else echo missing; exit 2; fi
}""", """
@F@() {
  if [ -n "${1:-}" ]; then echo "ok: $1"; else echo missing; return 2; fi
}""")
def _c_empty(r):
    a, b, c = words(r, 3)
    return [C("phrase", [f"{a} {b} {c}"], stdout=f"ok: {a} {b} {c}", rc=0, stderr_empty=True), C("empty", [""], stdout="missing", rc=2),
            C("none", [], stdout="missing", rc=2)]


@mod("c_float", "ratio", "decimal arithmetic", "ratio A B: print A/B with exactly two decimals (use awk; B is never 0).",
     "ratios are truncated to whole numbers", "Shell arithmetic is integer only; let awk compute and format.", "awk -v a=\"$1\" -v b=\"$2\" 'BEGIN{printf \"%.2f\\n\", a/b}'",
     """
@F@() {
  echo $(($1 / $2))
}""", """
@F@() {
  awk -v a="$1" -v b="$2" 'BEGIN { printf "%.2f\\n", a / b }'
}""")
def _c_float(r):
    a, b = r.randint(1, 500), r.choice([3, 7, 8, 16, 40])
    c = r.randint(2, 9)
    return [C("frac", [str(a), str(b)], stdout=f"{a / b:.2f}"), C("whole", [str(c * 4), "4"], stdout=f"{c}.00")]


# =========================================================================== loops
@mod("l_glob", "list-logs", "empty glob", "list-logs DIR: print the name of every *.log file in DIR, one per line; print nothing when there are none.",
     "an empty directory yields the literal `*.log`", "An unmatched glob stays as text; test that the item exists (or enable nullglob).", '[ -e "$f" ] || continue',
     """
@F@() {
  for f in "$1"/*.log; do
    echo "${f##*/}"
  done
}""", """
@F@() {
  local f
  for f in "$1"/*.log; do
    [ -e "$f" ] || continue
    echo "${f##*/}"
  done
}""")
def _l_glob(r):
    a, b = words(r, 2)
    want = sorted([f"{a}.log", f"{b} x.log"])
    return [C("some", ["d"], files={f"d/{a}.log": "1", f"d/{b} x.log": "2", "d/n.txt": "3"}, stdout=lambda o, w=want: sorted(x for x in o.split("\n") if x) == w),
            C("empty", ["d"], files={"d/n.txt": "3"}, stdout="", rc=0)]


@mod("l_split", "each-host", "word splitting", "each-host FILE: print `host=LINE` for every line of FILE, spaces and wildcards intact.",
     "lines with spaces are printed in pieces and `*` turns into file names", "for over $(cat) splits on blanks and expands globs; read line by line instead.", 'while IFS= read -r line; do ...; done < "$1"',
     """
@F@() {
  for line in $(cat $1); do
    echo "host=$line"
  done
}""", """
@F@() {
  local line
  while IFS= read -r line || [ -n "$line" ]; do
    echo "host=$line"
  done < "$1"
}""")
def _l_split(r):
    a, b, c = words(r, 3)
    rows = [f"{a} {b}", "*", f"  {c}"]
    return [C("tricky", ["hosts"], files={"hosts": lines(*rows), "decoy": "x"}, stdout=lines(*[f"host={x}" for x in rows]))]


@mod("l_readline", "number", "reading lines", "number FILE: print each line as `N:LINE`, keeping backslashes and leading blanks, including a last line without a newline.",
     "backslashes vanish and the final line is missing", "read -r keeps backslashes, IFS= keeps blanks, and `|| [ -n \"$line\" ]` handles the unterminated line.", 'while IFS= read -r line || [ -n "$line" ]',
     """
@F@() {
  n=0
  while read line; do
    n=$((n+1))
    echo "$n:$line"
  done < "$1"
}""", """
@F@() {
  local n=0 line
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n+1))
    printf '%s:%s\\n' "$n" "$line"
  done < "$1"
}""")
def _l_readline(r):
    a, b, c = words(r, 3)
    rows = [f"C:\\{a}\\{b}", f"   indented {c}", "last"]
    return [C("raw", ["f"], files={"f": "\n".join(rows)}, stdout=lines(*[f"{i}:{x}" for i, x in enumerate(rows, 1)]))]


@mod("l_array", "tags", "array expansion", "tags ITEM...: store the arguments in an array and print `COUNT` on the first line, then each item in brackets, one per line.",
     "an item containing spaces is counted and printed as several", '"${arr[@]}" keeps one word per element; unquoted or [*] does not.', 'arr=("$@"); for x in "${arr[@]}"',
     """
@F@() {
  arr=($@)
  echo ${#arr[@]}
  for x in ${arr[*]}; do echo "[$x]"; done
}""", """
@F@() {
  local arr=("$@") x
  echo ${#arr[@]}
  for x in "${arr[@]}"; do echo "[$x]"; done
}""")
def _l_array(r):
    a, b, c = words(r, 3)
    return [C("spaces", [f"{a} {b}", c, "*"], files={"decoy": "1"}, stdout=lines("3", f"[{a} {b}]", f"[{c}]", "[*]"))]


@mod("l_find", "find-conf", "find with spaces", "find-conf DIR: print `LINES PATH` for every *.conf file below DIR (LINES is its line count), sorted by path.",
     "paths containing spaces break into fragments", "Feed find results to a read loop or -exec, not through word splitting.", 'find "$1" -name "*.conf" | sort | while IFS= read -r f',
     """
@F@() {
  for f in $(find $1 -name '*.conf'); do
    echo "$(wc -l < $f | tr -d ' ') $f"
  done
}""", """
@F@() {
  find "$1" -type f -name '*.conf' | LC_ALL=C sort | while IFS= read -r f; do
    echo "$(wc -l < "$f" | tr -d ' ') $f"
  done
}""")
def _l_find(r):
    a, b, c = words(r, 3)
    n, m = r.randint(1, 5), r.randint(1, 5)
    files = {f"etc/{a} {b}.conf": lines(*range(n)), f"etc/sub dir/{c}.conf": lines(*range(m)), "etc/skip.txt": "1\n"}
    want = sorted([(f"etc/{a} {b}.conf", n), (f"etc/sub dir/{c}.conf", m)])
    return [C("nested", ["etc"], files=files, stdout=lines(*[f"{k} {p}" for p, k in want]))]


@mod("l_ssh", "uptime-all", "stdin eaten in a loop", "uptime-all FILE: run `bin/ssh HOST uptime` for every host listed in FILE.",
     "only the first host is contacted", "A command inside a read loop inherits the loop's stdin and swallows it; redirect from /dev/null (or ssh -n).", 'bash bin/ssh "$h" uptime < /dev/null',
     """
@F@() {
  while read -r h; do
    bash bin/ssh "$h" uptime
  done < "$1"
}""", """
@F@() {
  local h
  while read -r h; do
    bash bin/ssh "$h" uptime < /dev/null
  done < "$1"
}""")
def _l_ssh(r):
    hosts = words(r, 4)
    return [C("all", ["hosts"], files={"hosts": lines(*hosts), "bin/ssh": 'cat >/dev/null\necho "$1 up"\n'}, stdout=lines(*[f"{h} up" for h in hosts]))]


@mod("l_wait", "fetch-all", "background jobs", "fetch-all NAME...: run `bin/job NAME` for all names in parallel; exit 0 only if every job succeeded, then print `done`.",
     "the script prints done before the jobs finish and hides failures", "wait PID returns that job's status; collect every PID and wait for each.", 'pids+=($!) ... for p in "${pids[@]}"; do wait "$p" || rc=1; done',
     """
@F@() {
  for n in "$@"; do
    bash bin/job "$n" &
  done
  echo done
}""", """
@F@() {
  local n p rc=0 pids=()
  for n in "$@"; do
    bash bin/job "$n" &
    pids+=($!)
  done
  for p in "${pids[@]}"; do wait "$p" || rc=1; done
  [ $rc -eq 0 ] && echo done
  return $rc
}""")
def _l_wait(r):
    a, b, c = words(r, 3)
    job = 'sleep 0.3\necho "got $1" > "$1.out"\ncase $1 in bad*) exit 3;; esac\n'
    return [C("ok", [a, b, c], files={"bin/job": job}, stdout="done", rc=0, files_after={f"{a}.out": f"got {a}\n", f"{c}.out": f"got {c}\n"}),
            C("fail", [a, "bad" + b], files={"bin/job": job}, stdout="", rc=1)]


# =========================================================================== functions
@mod("f_mask", "version", "masked exit status", "version: print `version X` from `bin/probe`; if the probe fails, print nothing and exit 1.",
     "a failing probe is reported as success", "`local v=$(cmd)` returns the status of local, not of cmd; declare first, assign after.", 'local v; v=$(cmd) || return 1',
     """
@F@() {
  local v=$(bash bin/probe)
  if [ $? -ne 0 ]; then return 1; fi
  echo "version $v"
}""", """
@F@() {
  local v
  v=$(bash bin/probe) || return 1
  echo "version $v"
}""")
def _f_mask(r):
    v = f"{r.randint(1, 9)}.{r.randint(0, 20)}"
    return [C("ok", [], files={"bin/probe": f"echo {v}\n"}, stdout=f"version {v}", rc=0), C("fail", [], files={"bin/probe": "exit 4\n"}, stdout="", rc=1)]


@mod("f_return", "square-sum", "returning values", "square-sum N...: print the sum of the squares of the arguments (results can exceed 255).",
     "large sums come out wrong", "return only carries an exit status (0-255); print the result and capture it with $( ).", 'echo $((n*n)) in the helper, v=$(helper n) in the caller',
     """
_square() {
  return $(($1 * $1))
}
@F@() {
  local total=0 n
  for n in "$@"; do
    _square "$n"
    total=$((total + $?))
  done
  echo "$total"
}""", """
_square() {
  echo $(($1 * $1))
}
@F@() {
  local total=0 n
  for n in "$@"; do
    total=$((total + $(_square "$n")))
  done
  echo "$total"
}""")
def _f_return(r):
    a, b, c = r.randint(17, 40), r.randint(20, 50), r.randint(1, 9)
    return [C("big", [str(a), str(b), str(c)], stdout=str(a * a + b * b + c * c))]


@mod("f_source", "banner", "sourcing from any directory", "banner: source `lib/common.sh` that sits next to the script and call its `show_banner` function, from any working directory.",
     "it only works when started from the script's own folder", "Relative paths follow the caller's directory; build the path from the script's own location.", 'here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)',
     """
@F@() {
  source ./lib/common.sh
  show_banner
}""", """
@F@() {
  local here
  here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
  source "$here/lib/common.sh"
  show_banner
}""")
def _f_source(r):
    w = words(r, 1)[0]
    # the library is written next to the script by the case's setup step, see `needs_lib`
    return [C("elsewhere", [], stdout=f"banner {w}", rc=0, lib=f'show_banner() {{ echo "banner {w}"; }}\n')]


@mod("f_ifs", "split-csv", "global IFS", "split-csv CSV WORD...: print each comma separated field of CSV on its own line, then all original arguments joined by single spaces on the last line.",
     "after splitting, the rest of the script joins words with commas", "Changing IFS globally affects every later expansion; scope it to the one read.", 'IFS=, read -ra f <<< "$1"',
     """
@F@() {
  IFS=,
  for f in $1; do echo "$f"; done
  echo "$*"
}""", """
@F@() {
  local f fields
  IFS=, read -ra fields <<< "$1"
  for f in "${fields[@]}"; do echo "$f"; done
  echo "$*"
}""")
def _f_ifs(r):
    a, b, c, d = words(r, 4)
    return [C("join", [f"{a},{b} {c}", d], stdout=lines(a, f"{b} {c}", f"{a},{b} {c} {d}"))]


@mod("f_shift", "tag-files", "positional parameters", "tag-files TAG FILE...: print `TAG:FILE` for every file argument.",
     "the first file after the tag is lost", "shift removes exactly the parameters you have consumed; shifting twice eats data.", 'tag=$1; shift; for f in "$@"',
     """
@F@() {
  local tag=$1
  shift 2
  for f in "$@"; do echo "$tag:$f"; done
}""", """
@F@() {
  local tag=$1 f
  shift
  for f in "$@"; do echo "$tag:$f"; done
}""")
def _f_shift(r):
    a, b, c, d = words(r, 4)
    return [C("three", [a, b, f"{c} {d}"], stdout=lines(f"{a}:{b}", f"{a}:{c} {d}")), C("one", [a, d], stdout=f"{a}:{d}")]


@mod("f_args", "wrap", "passing arguments through", "wrap ARG...: call `bin/show` with exactly the arguments received (show prints each in <>).",
     "arguments with spaces arrive split", '"$@" preserves every argument; $* and unquoted $@ do not.', 'bash bin/show "$@"',
     """
@F@() {
  bash bin/show $*
}""", """
@F@() {
  bash bin/show "$@"
}""")
def _f_args(r):
    a, b, c = words(r, 3)
    show = 'for a in "$@"; do printf "<%s>\\n" "$a"; done\n'
    return [C("spaces", [f"{a} {b}", "", c], files={"bin/show": show}, stdout=lines(f"<{a} {b}>", "<>", f"<{c}>"))]


# =========================================================================== pipes and redirection
@mod("p_pipefail", "summary", "pipeline failures", "summary FILE: print the sorted unique lines of FILE; exit non-zero when FILE cannot be read.",
     "a missing input still exits 0", "A pipeline returns the status of its last command unless pipefail is set.", "set -o pipefail",
     """
@F@() {
  cat "$1" | sort -u
}""", """
@F@() {
  set -o pipefail
  cat "$1" | LC_ALL=C sort -u
}""")
def _p_pipefail(r):
    a, b = sorted(words(r, 2))
    return [C("ok", ["f"], files={"f": lines(b, a, b)}, stdout=lines(a, b), rc=0), C("missing", ["nope"], rc_nonzero=True)]


@mod("p_stderr", "run-logged", "capturing errors", "run-logged LOG: run `bin/task`, sending both its normal output and its errors into LOG (nothing on the terminal).",
     "error messages never reach the log", "Redirections apply left to right: > LOG 2>&1 sends both streams to the file.", 'bash bin/task > "$1" 2>&1',
     """
@F@() {
  bash bin/task 2>&1 > "$1"
}""", """
@F@() {
  bash bin/task > "$1" 2>&1
}""")
def _p_stderr(r):
    a, b = words(r, 2)
    return [C("both", ["out.log"], files={"bin/task": f"echo {a}\necho {b} >&2\n"}, stdout="", stderr_empty=True, files_after={"out.log": lines(a, b)})]


@mod("p_common", "common", "comparing two lists", "common A B: print the lines present in both files, sorted, each once.",
     "nothing is found when the files are not sorted", "comm needs sorted input; process substitution supplies it without temporary files.", 'comm -12 <(sort -u "$1") <(sort -u "$2")',
     """
@F@() {
  comm -12 "$1" "$2"
}""", """
@F@() {
  LC_ALL=C comm -12 <(LC_ALL=C sort -u "$1") <(LC_ALL=C sort -u "$2")
}""")
def _p_common(r):
    a, b, c, d, e = words(r, 5)
    x, y = [c, a, b, d, a], [d, e, a, c]
    return [C("unsorted", ["a", "b"], files={"a": lines(*x), "b": lines(*y)}, stdout=lines(*sorted({a, c, d})), stderr_empty=True)]


@mod("p_printf", "show-path", "backslashes and dashes", "show-path TEXT: print TEXT exactly as given, whatever it contains.",
     "text such as `-n` or `\\t` is interpreted instead of printed", "echo treats some strings as options or escapes; printf '%s\\n' does not.", "printf '%s\\n' \"$1\"",
     """
@F@() {
  echo -e $1
}""", """
@F@() {
  printf '%s\\n' "$1"
}""")
def _p_printf(r):
    a, b = words(r, 2)
    return [C("escapes", [f"C:\\{a}\\new\\table  {b}"], stdout=f"C:\\{a}\\new\\table  {b}"), C("dash", ["-n"], stdout="-n")]


@mod("p_top", "top", "counting with a pipeline", "top FILE: print `COUNT WORD` for the three most frequent lines, most frequent first, ties by name.",
     "the ranking is alphabetical instead of by frequency", "uniq -c needs sorted input, and the counts must then be sorted numerically in reverse.", "sort | uniq -c | sort -k1,1nr -k2 | head -3",
     """
@F@() {
  uniq -c "$1" | sort | head -3
}""", """
@F@() {
  LC_ALL=C sort "$1" | uniq -c | LC_ALL=C sort -k1,1nr -k2,2 | head -n 3 | awk '{print $1, $2}'
}""")
def _p_top(r):
    ws = words(r, 5)
    counts = dict(zip(ws, [r.randint(12, 15), 9, 5, 5, 1]))
    rows = [w for w, n in counts.items() for _ in range(n)]
    r.shuffle(rows)
    order = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return [C("rank", ["f"], files={"f": lines(*rows)}, stdout=lines(*[f"{n} {w}" for w, n in order]))]


@mod("p_trailing", "copy-text", "trailing newlines", "copy-text SRC DST: write the content of SRC to DST byte for byte, including empty lines at the end.",
     "blank lines at the end of the file disappear", "$( ) strips trailing newlines; copy the stream or the file itself.", 'cat "$1" > "$2"',
     """
@F@() {
  data=$(cat "$1")
  echo "$data" > "$2"
}""", """
@F@() {
  cat -- "$1" > "$2"
}""")
def _p_trailing(r):
    a, b = words(r, 2)
    content = f"{a}\n{b}\n\n\n"
    return [C("blank-tail", ["s", "d"], files={"s": content}, files_after={"d": lambda o, c=content: o == c}, files_unchanged=["s"]),
            C("no-newline", ["s", "d"], files={"s": a}, files_after={"d": lambda o, c=a: o == c})]


@mod("p_heredoc", "write-config", "here-document", "write-config NAME PORT: create the file app.conf with the two lines `name=NAME` and `port=PORT`.",
     "the file is written with the variables unexpanded and stray text in it", "An unquoted delimiter expands variables, and the closing delimiter must be at the start of its line.", "cat > app.conf <<EOF ... EOF",
     """
@F@() {
  cat > app.conf <<'EOF'
name=$1
port=$2
  EOF
EOF
}""", """
@F@() {
  cat > app.conf <<EOF
name=$1
port=$2
EOF
}""")
def _p_heredoc(r):
    a, p = words(r, 1)[0], r.randint(1024, 9999)
    return [C("render", [a, str(p)], files_after={"app.conf": f"name={a}\nport={p}\n"}, rc=0)]


@mod("p_literal", "write-hook", "literal here-document", "write-hook FILE: create FILE containing exactly two lines: `#!/usr/bin/env bash` and `echo \"started by $USER in $(pwd)\"`.",
     "the generated hook contains the current user and folder instead of the variables", "Quoting the here-document delimiter keeps the body literal.", "cat > \"$1\" <<'EOF'",
     """
@F@() {
  cat > "$1" <<EOF
echo "started by $USER in $(pwd)"
EOF
}""", """
@F@() {
  cat > "$1" <<'EOF'
#!/usr/bin/env bash
echo "started by $USER in $(pwd)"
EOF
}""")
def _p_literal(r):
    f = words(r, 1)[0] + ".sh"
    return [C("literal", [f], files_after={f: '#!/usr/bin/env bash\necho "started by $USER in $(pwd)"\n'}, env={"USER": "someone"}, rc=0)]


# =========================================================================== traps and error handling
@mod("t_cleanup", "checksum", "temporary file cleanup", "checksum FILE: copy FILE to a temporary file under $TMPDIR, print its line count, and leave no temporary file behind, also on failure.",
     "temporary files pile up after every run", "A trap on EXIT runs however the script ends.", "tmp=$(mktemp); trap 'rm -f \"$tmp\"' EXIT",
     """
@F@() {
  tmp=$(mktemp "${TMPDIR:-/tmp}/sum.XXXXXX")
  cp "$1" "$tmp" || exit 1
  wc -l < "$tmp" | tr -d ' '
}""", """
@F@() {
  tmp=$(mktemp "${TMPDIR:-/tmp}/sum.XXXXXX")
  trap 'rm -f "$tmp"' EXIT
  cp "$1" "$tmp" || exit 1
  wc -l < "$tmp" | tr -d ' '
}""")
def _t_cleanup(r):
    n = r.randint(2, 9)
    return [C("ok", ["f"], files={"f": lines(*range(n))}, stdout=str(n), tmp_left=0, rc=0), C("fail", ["nope"], rc=1, tmp_left=0)]


@mod("t_twotraps", "stage", "overwritten EXIT trap", "stage: create two temporary files under $TMPDIR, print `staged`, and remove both on exit (files of others stay).",
     "one of the two temporary files stays behind", "A second trap on the same signal replaces the first; clean everything in one handler.", "trap 'rm -f \"$a\" \"$b\"' EXIT",
     """
@F@() {
  a=$(mktemp "${TMPDIR:-/tmp}/a.XXXXXX")
  trap 'rm -f "$a"' EXIT
  b=$(mktemp "${TMPDIR:-/tmp}/b.XXXXXX")
  trap 'rm -f "$b"' EXIT
  echo staged
}""", """
@F@() {
  a=$(mktemp "${TMPDIR:-/tmp}/a.XXXXXX")
  b=$(mktemp "${TMPDIR:-/tmp}/b.XXXXXX")
  trap 'rm -f "$a" "$b"' EXIT
  echo staged
}""")
def _t_twotraps(r):
    w = words(r, 1)[0]
    return [C("both", [], stdout="staged", tmp_files={w: "keep"}, tmp_left=1, tmp_keep=[w])]


@mod("t_err", "steps", "failing step", "steps: run `bin/one`, `bin/two`, `bin/three` in order; on the first failure print `failed at STEP` on stderr, run nothing more and exit 1.",
     "a failing step goes unnoticed and later steps run", "Check each step's status (or use set -e with an ERR trap) and name the failing one.", 'bash "bin/$s" || { echo "failed at $s" >&2; return 1; }',
     """
@F@() {
  for s in one two three; do
    bash "bin/$s"
  done
}""", """
@F@() {
  local s
  for s in one two three; do
    bash "bin/$s" || { echo "failed at $s" >&2; return 1; }
  done
}""")
def _t_err(r):
    ok_ = {"bin/one": "echo 1\n", "bin/two": "echo 2\n", "bin/three": "echo 3 > three.done\n"}
    bad = {**ok_, "bin/two": "exit 7\n"}
    return [C("good", [], files=ok_, rc=0, stdout="1\n2", files_after={"three.done": "3\n"}),
            C("bad", [], files=bad, rc=1, stdout="1", stderr_nonempty=True, files_after={"three.done": None})]


@mod("t_seterr", "release", "unchecked cd", "release DIR: enter DIR and remove its file `stale.lock`, then print `released`; if DIR does not exist, change nothing and exit non-zero.",
     "when the directory is missing, the file in the current folder is removed", "An unchecked cd leaves you where you were, and the next command acts there.", 'cd "$1" || return 1',
     """
@F@() {
  cd "$1"
  rm -f stale.lock
  echo released
}""", """
@F@() {
  cd "$1" || return 1
  rm -f stale.lock
  echo released
}""")
def _t_seterr(r):
    d = words(r, 1)[0] + " dir"
    return [C("ok", [d], files={f"{d}/stale.lock": "x", "stale.lock": "keep"}, stdout="released", files_after={f"{d}/stale.lock": None}, files_unchanged=["stale.lock"], rc=0),
            C("missing", ["absent"], files={"stale.lock": "keep"}, rc_nonzero=True, stdout="", files_unchanged=["stale.lock"])]


@mod("t_lock", "report", "stale lock file", "report FILE: refuse to run (exit 1) while job.lock exists; otherwise create it, print the line count of FILE, and always remove it afterwards, even when FILE is unreadable.",
     "after one failure every later run says the job is locked", "Release a lock in an EXIT trap, and only the lock you created.", "[ -e job.lock ] && exit 1; : > job.lock; trap 'rm -f job.lock' EXIT",
     """
@F@() {
  [ -e job.lock ] && { echo locked >&2; exit 1; }
  touch job.lock
  wc -l < "$1" >/dev/null || exit 2
  wc -l < "$1" | tr -d ' '
  rm job.lock
}""", """
@F@() {
  [ -e job.lock ] && { echo locked >&2; exit 1; }
  touch job.lock
  trap 'rm -f job.lock' EXIT
  wc -l < "$1" >/dev/null || exit 2
  wc -l < "$1" | tr -d ' '
}""")
def _t_lock(r):
    n = r.randint(1, 8)
    return [C("ok", ["f"], files={"f": lines(*range(n))}, stdout=str(n), files_after={"job.lock": None}),
            C("fail", ["nope"], rc_nonzero=True, files_after={"job.lock": None}), C("held", ["f"], files={"f": "1\n", "job.lock": "x"}, rc=1, files_after={"job.lock": "x"})]


@mod("t_signal", "long-job", "signal handling", "long-job: hold worker.pid while `bin/work` runs; remove it on normal end and when the script receives TERM (exit status then non-zero).",
     "killing the job leaves worker.pid behind", "A trap on EXIT together with trapping TERM/INT cleans up on signals too.", "trap 'rm -f worker.pid' EXIT; trap 'exit 143' TERM INT",
     """
@F@() {
  echo $$ > worker.pid
  bash bin/work
  rm -f worker.pid
}""", """
@F@() {
  trap 'rm -f worker.pid' EXIT
  trap 'exit 143' TERM INT
  echo $$ > worker.pid
  bash bin/work
}""")
def _t_signal(r):
    return [C("normal", [], files={"bin/work": "echo working\n"}, stdout="working", rc=0, files_after={"worker.pid": None}),
            C("term", [], files={"bin/work": "kill -TERM $PPID\nsleep 0.2\n"}, rc_nonzero=True, files_after={"worker.pid": None})]


@mod("t_status", "verify", "preserving the exit status", "verify: run `bin/check`, then always print `verification finished`; exit with the status of the check.",
     "a failed check is reported as success", "Save $? immediately; every following command replaces it.", "bash bin/check; rc=$?; ...; return $rc",
     """
@F@() {
  bash bin/check
  echo "verification finished"
}""", """
@F@() {
  bash bin/check
  local rc=$?
  echo "verification finished"
  return $rc
}""")
def _t_status(r):
    n = r.randint(2, 40)
    return [C("pass", [], files={"bin/check": "exit 0\n"}, rc=0, stdout="verification finished"),
            C("fail", [], files={"bin/check": f"exit {n}\n"}, rc=n, stdout="verification finished")]


# =========================================================================== cron jobs
@mod("n_path", "heartbeat", "PATH under cron", "heartbeat FILE: append `beat` to FILE and print its line count; it must work even when PATH is nearly empty, as under cron.",
     "from cron the job fails with `command not found`", "cron starts jobs with a minimal PATH; set it inside the script.", "PATH=/usr/bin:/bin:$PATH",
     """
@F@() {
  echo beat >> "$1"
  wc -l < "$1" | tr -d ' '
}""", """
@F@() {
  PATH=/usr/bin:/bin:$PATH
  echo beat >> "$1"
  wc -l < "$1" | tr -d ' '
}""")
def _n_path(r):
    n = r.randint(1, 6)
    return [C("nopath", ["f"], files={"f": lines(*["beat"] * n)}, env={"PATH": "/nonexistent"}, stdout=str(n + 1), rc=0, stderr_empty=True)]


@mod("n_date", "stamp", "locale independent dates", "stamp DD/MM/YYYY: print the date as `YYYY-MM-DD`, without depending on the locale.",
     "the job swaps day and month", "Split the known format yourself instead of trusting locale-dependent parsing.", 'IFS=/ read -r d m y <<< "$1"',
     """
@F@() {
  echo "$1" | awk -F/ '{print $3 "-" $1 "-" $2}'
}""", """
@F@() {
  local d m y
  IFS=/ read -r d m y <<< "$1"
  echo "$y-$m-$d"
}""")
def _n_date(r):
    d, m, y = r.randint(13, 28), r.randint(1, 12), r.randint(2020, 2030)
    e = r.randint(1, 9)
    return [C("dmy", [f"{d:02d}/{m:02d}/{y}"], stdout=f"{y}-{m:02d}-{d:02d}"), C("low", [f"0{e}/11/{y}"], stdout=f"{y}-11-0{e}")]


@mod("n_quiet", "nightly", "quiet success", "nightly: run `bin/backup`; print nothing when it succeeds (cron mails any output), and print its output and exit 1 when it fails.",
     "cron mails a report every night even when all is well", "Capture the output and show it only on failure.", 'out=$(cmd 2>&1) || { printf "%s\\n" "$out"; return 1; }',
     """
@F@() {
  bash bin/backup
}""", """
@F@() {
  local out
  out=$(bash bin/backup 2>&1) || { printf '%s\\n' "$out"; return 1; }
}""")
def _n_quiet(r):
    w = words(r, 1)[0]
    return [C("ok", [], files={"bin/backup": f"echo copied {w}\n"}, stdout="", stderr_empty=True, rc=0),
            C("fail", [], files={"bin/backup": f"echo disk {w} full >&2\nexit 2\n"}, stdout=f"disk {w} full", rc=1)]


@mod("n_single", "once", "one instance at a time", "once: take the lock by creating the directory run.lock; if it already exists print `busy` and exit 1; otherwise run `bin/work` and remove the lock.",
     "overlapping runs both do the work", "mkdir is atomic: it succeeds for exactly one process. Testing and then creating leaves a gap.", "mkdir run.lock 2>/dev/null || { echo busy; return 1; }",
     """
@F@() {
  [ -f run.lock ] && { echo busy; return 1; }
  bash bin/work
}""", """
@F@() {
  mkdir run.lock 2>/dev/null || { echo busy; return 1; }
  trap 'rmdir run.lock' EXIT
  bash bin/work
}""")
def _n_single(r):
    return [C("free", [], files={"bin/work": "[ -d run.lock ] && echo locked-work\n"}, stdout="locked-work", rc=0),
            C("held", [], files={"bin/work": "echo ran > ran\n", "run.lock/owner": "1"}, stdout="busy", rc=1, files_after={"ran": None})]


@mod("n_cron", "cron-line", "building a schedule line", "cron-line MINUTES SCRIPT: print the crontab line that runs SCRIPT every MINUTES minutes (1-59); any other value is an error with exit 64.",
     "the generated line runs once per hour or is invalid", "`*/N` in the minute field means every N minutes; quote the asterisks so the shell leaves them alone.", 'printf \'*/%s * * * * %s\\n\' "$1" "$2"',
     """
@F@() {
  echo $1 \\* \\* \\* \\* $2
}""", """
@F@() {
  case $1 in '' | *[!0-9]*) return 64 ;; esac
  [ "$1" -ge 1 ] && [ "$1" -le 59 ] || return 64
  printf '*/%s * * * * %s\\n' "$1" "$2"
}""")
def _n_cron(r):
    n = r.randint(2, 30)
    s = f"/opt/{words(r, 1)[0]}.sh"
    return [C("every", [str(n), s], stdout=f"*/{n} * * * * {s}", rc=0), C("high", ["90", s], rc=64, stdout=""), C("word", ["ten", s], rc=64, stdout="")]


# =========================================================================== logging
@mod("g_format", "log", "log line format", "log LEVEL MESSAGE...: append `[LEVEL] MESSAGE` to app.log, the level in capitals and the message words as given.",
     "messages are cut to their first word and the log is overwritten", "shift off the level and use \"$*\" for the rest; tr converts the case; >> appends.", 'level=$(echo "$1" | tr a-z A-Z); shift',
     """
@F@() {
  echo "[$1] $2" > app.log
}""", """
@F@() {
  local level
  level=$(printf '%s' "$1" | tr a-z A-Z)
  shift
  printf '[%s] %s\\n' "$level" "$*" >> app.log
}""")
def _g_format(r):
    a, b, c = words(r, 3)
    lvl = r.choice(["info", "warn", "error"])
    return [C("append", [lvl, a, b, c], files={"app.log": "[INFO] start\n"}, files_after={"app.log": f"[INFO] start\n[{lvl.upper()}] {a} {b} {c}\n"})]


@mod("g_rotate", "rotate", "size based rotation", "rotate FILE BYTES: when FILE is larger than BYTES, move it to FILE.1 and leave an empty FILE; otherwise do nothing.",
     "the log is emptied even when small, and the old content is lost", "Compare the size from wc -c numerically, move first, then recreate.", 'size=$(wc -c < "$1"); [ "$size" -gt "$2" ]',
     """
@F@() {
  : > "$1"
}""", """
@F@() {
  local size
  size=$(wc -c < "$1" | tr -d ' ')
  if [ "$size" -gt "$2" ]; then
    mv -- "$1" "$1.1"
    : > "$1"
  fi
}""")
def _g_rotate(r):
    w = words(r, 1)[0]
    big = (w + "\n") * 40
    return [C("big", ["app.log", "100"], files={"app.log": big}, files_after={"app.log": "", "app.log.1": big}),
            C("small", ["app.log", "100"], files={"app.log": w + "\n"}, files_after={"app.log": w + "\n", "app.log.1": None})]


@mod("g_mask", "redact", "masking secrets", "redact FILE: print FILE with every `password=VALUE` changed to `password=***`; other text is unchanged.",
     "passwords appear in the shared log", "A global substitution of the value (everything up to the next blank) hides it.", "sed 's/password=[^ ]*/password=***/g'",
     """
@F@() {
  sed 's/password=/password=***/' "$1"
}""", """
@F@() {
  sed 's/password=[^ ]*/password=***/g' "$1"
}""")
def _g_mask(r):
    a, b = words(r, 2)
    s1, s2 = f"S{r.randint(1000, 9999)}x", f"p@{r.randint(10, 99)}"
    return [C("two", ["f"], files={"f": f"user={a} password={s1} ok\nretry password={s2} password={s1} {b}\n"},
              stdout=f"user={a} password=*** ok\nretry password=*** password=*** {b}", files_unchanged=["f"])]


@mod("g_level", "errors", "filtering by level", "errors FILE: print only lines whose level (the second field) is ERROR or FATAL.",
     "lines that merely mention errors are included and FATAL ones are missed", "Match the field, not the whole line.", "awk '$2 == \"ERROR\" || $2 == \"FATAL\"'",
     """
@F@() {
  grep -i error "$1"
}""", """
@F@() {
  awk '$2 == "ERROR" || $2 == "FATAL"' "$1"
}""")
def _g_level(r):
    a, b, c = words(r, 3)
    rows = [f"10:00 INFO no error in {a}", f"10:01 ERROR {b} down", f"10:02 FATAL {c} gone", "10:03 WARN errors rising"]
    return [C("levels", ["f"], files={"f": lines(*rows)}, stdout=lines(rows[1], rows[2]))]


@mod("g_count", "tally", "counting by level", "tally FILE: print `LEVEL COUNT` (the level is the first word of each line), sorted by level name.",
     "counts are per line instead of per level", "awk arrays accumulate per key; sort the result.", "awk '{n[$1]++} END{for (k in n) print k, n[k]}' | sort",
     """
@F@() {
  sort "$1" | uniq -c
}""", """
@F@() {
  awk 'NF { n[$1]++ } END { for (k in n) print k, n[k] }' "$1" | LC_ALL=C sort
}""")
def _g_count(r):
    a, b, c = r.randint(2, 5), r.randint(1, 4), r.randint(1, 3)
    rows = [f"INFO m{i}" for i in range(a)] + [f"ERROR e{i}" for i in range(b)] + [f"WARN w{i}" for i in range(c)]
    r.shuffle(rows)
    return [C("mix", ["f"], files={"f": lines(*rows)}, stdout=lines(f"ERROR {b}", f"INFO {a}", f"WARN {c}"))]


@mod("g_tee", "build", "log and show", "build LOG: run `bin/make`, showing its output and errors on the terminal and appending them to LOG; exit with the status of bin/make.",
     "the log is overwritten and failures exit 0", "tee -a appends; PIPESTATUS keeps the status of the first command.", 'bash bin/make 2>&1 | tee -a "$1"; return ${PIPESTATUS[0]}',
     """
@F@() {
  bash bin/make | tee "$1"
}""", """
@F@() {
  bash bin/make 2>&1 | tee -a "$1"
  return ${PIPESTATUS[0]}
}""")
def _g_tee(r):
    a = words(r, 1)[0]
    n = r.randint(2, 9)
    return [C("fail", ["b.log"], files={"bin/make": f"echo {a}\nexit {n}\n", "b.log": "old\n"}, stdout=a, rc=n, files_after={"b.log": f"old\n{a}\n"}),
            C("ok", ["b.log"], files={"bin/make": f"echo {a}\n"}, stdout=a, rc=0, files_after={"b.log": f"{a}\n"})]


# =========================================================================== safe deletion and files
@mod("d_rmvar", "clean-build", "guarding rm -rf", "clean-build ROOT (a relative path): remove the folder ROOT/build. Refuse (non-zero exit, nothing removed) when ROOT is empty or not a directory.",
     "an empty argument makes it delete the wrong `build` folder", "Validate the variable before it reaches rm -rf.", '[ -n "$1" ] && [ -d "$1" ] || return 1',
     """
@F@() {
  ROOT=$1
  rm -rf -- "./$ROOT/build"
}""", """
@F@() {
  [ -n "${1:-}" ] && [ -d "./$1" ] || { echo "refusing" >&2; return 1; }
  rm -rf -- "./$1/build"
}""")
def _d_rmvar(r):
    p = words(r, 1)[0] + " project"
    base = {f"{p}/build/o": "1", "build/precious": "keep"}
    return [C("ok", [p], files=base, rc=0, files_after={f"{p}/build/o": None, "build/precious": "keep"}),
            C("empty", [""], files=base, rc_nonzero=True, files_after={"build/precious": "keep"}), C("nodir", ["ghost"], files=base, rc_nonzero=True, files_after={"build/precious": "keep"})]


@mod("d_sync", "mirror", "safe mirroring", "mirror SRC DST (relative paths): make DST contain exactly the files of SRC. When SRC is missing or has no files, change nothing and exit 1.",
     "a missing source empties the destination", "Check the source before deleting anything in the destination.", '[ -d "$1" ] && [ -n "$(ls -A "$1")" ] || return 1',
     """
@F@() {
  rm -f -- "./$2"/*
  cp "$1"/* "./$2"/
}""", """
@F@() {
  [ -d "$1" ] && [ -n "$(ls -A "$1")" ] && [ -n "${2:-}" ] || { echo "empty source or no destination" >&2; return 1; }
  mkdir -p -- "./$2"
  local f
  for f in "./$2"/*; do [ -f "$f" ] && rm -f -- "$f"; done
  cp -R "$1"/. "./$2"/
}""")
def _d_sync(r):
    a, b, c = words(r, 3)
    return [C("ok", ["s", "d"], files={f"s/{a}": "1\n", f"s/{b} b": "2\n", f"d/{c}": "old\n"}, rc=0, files_after={f"d/{a}": "1\n", f"d/{b} b": "2\n", f"d/{c}": None}),
            C("missing", ["gone", "d"], files={f"d/{c}": "old\n"}, rc=1, files_after={f"d/{c}": "old\n"})]


@mod("d_trash", "discard", "move to trash", "discard FILE...: move every named file into the folder .trash (never overwrite an earlier one with the same name: append .1, .2 ...).",
     "files are deleted for good", "mv into a trash folder, checking for an existing name first.", 'while [ -e ".trash/$name" ]; do ... done; mv -- "$f" ".trash/$name"',
     """
@F@() {
  rm -f "$@"
}""", """
@F@() {
  mkdir -p .trash
  local f base name i
  for f in "$@"; do
    base=${f##*/}
    name=$base
    i=1
    while [ -e ".trash/$name" ]; do name="$base.$i"; i=$((i+1)); done
    mv -- "$f" ".trash/$name"
  done
}""")
def _d_trash(r):
    a, b = words(r, 2)
    return [C("keep", [f"{a} x", b], files={f"{a} x": "new-a\n", b: "b\n", f".trash/{b}": "older\n"}, rc=0,
              files_after={f"{a} x": None, b: None, f".trash/{a} x": "new-a\n", f".trash/{b}": "older\n", f".trash/{b}.1": "b\n"})]


@mod("d_dryrun", "purge", "dry run", "purge [-n] DIR: delete the *.tmp files in DIR; with -n only print their names, one per line, and delete nothing.",
     "the dry run deletes the files", "Parse the flag first and branch before the destructive command.", 'if [ "$1" = -n ]; then dry=1; shift; fi',
     """
@F@() {
  [ "$1" = -n ] && shift
  rm -f -- "./$1"/*.tmp
}""", """
@F@() {
  local dry=0 f
  if [ "${1:-}" = -n ]; then dry=1; shift; fi
  for f in "./$1"/*.tmp; do
    [ -e "$f" ] || continue
    if [ $dry -eq 1 ]; then echo "${f##*/}"; else rm -- "$f"; fi
  done
}""")
def _d_dryrun(r):
    a, b = sorted(words(r, 2))
    files = {f"d/{a}.tmp": "1", f"d/{b}.tmp": "2", "d/keep.txt": "3"}
    return [C("dry", ["-n", "d"], files=files, stdout=lines(f"{a}.tmp", f"{b}.tmp"), files_after={f"d/{a}.tmp": "1", f"d/{b}.tmp": "2"}),
            C("real", ["d"], files=files, rc=0, files_after={f"d/{a}.tmp": None, f"d/{b}.tmp": None, "d/keep.txt": "3"})]


@mod("d_tmp", "scratch", "secure temporary file", "scratch WORD: write WORD to a new unique temporary file under $TMPDIR, print the word read back, and remove only that file.",
     "a predictable name overwrites someone else's file", "Predictable temp names can be hijacked; mktemp creates a unique one.", 't=$(mktemp "${TMPDIR:-/tmp}/s.XXXXXX")',
     """
@F@() {
  t="${TMPDIR:-/tmp}/scratch.txt"
  echo "$1" > "$t"
  cat "$t"
  rm "$t"
}""", """
@F@() {
  local t
  t=$(mktemp "${TMPDIR:-/tmp}/s.XXXXXX") || return 1
  printf '%s\\n' "$1" > "$t"
  cat "$t"
  rm -f "$t"
}""")
def _d_tmp(r):
    w = words(r, 1)[0]
    return [C("unique", [w], stdout=w, tmp_files={"scratch.txt": "someone else's"}, tmp_left=1, tmp_keep=["scratch.txt"])]


@mod("d_noclobber", "export", "not overwriting output", "export OUT: write `snapshot` to OUT; if OUT already exists leave it untouched, print an error on stderr and exit 3.",
     "an existing report is overwritten", "Test for the file (or use set -C) before redirecting.", '[ -e "$1" ] && { echo exists >&2; return 3; }',
     """
@F@() {
  echo snapshot > "$1"
}""", """
@F@() {
  [ -e "$1" ] && { echo "$1 exists" >&2; return 3; }
  echo snapshot > "$1"
}""")
def _d_noclobber(r):
    a = words(r, 1)[0] + ".rep"
    return [C("new", [a], rc=0, files_after={a: "snapshot\n"}), C("exists", [a], files={a: "precious\n"}, rc=3, stderr_nonempty=True, files_after={a: "precious\n"})]


@mod("d_backup", "backup", "writing a backup", "backup DIR ARCHIVE: create the gzip tar ARCHIVE of DIR with relative member names starting with DIR's own name, and print `ok`; exit non-zero if DIR is missing.",
     "the archive stores full paths and failures are reported as ok", "tar -C changes directory first, so members are stored relative to it.", 'tar -czf "$2" -C "$(dirname "$1")" "$(basename "$1")" || return 1',
     """
@F@() {
  tar -czf $2 "$PWD/$1" 2>/dev/null
  echo ok
}""", """
@F@() {
  [ -d "$1" ] || return 1
  tar -czf "$2" -C "$(dirname "$1")" "$(basename "$1")" || return 1
  tar -tzf "$2" > members.txt
  echo ok
}""")
def _d_backup(r):
    a, b = words(r, 2)
    want = f"{a} set/{b}"
    # members.txt is produced by the archive listing below, which the README asks for
    return [C("relative", [f"data/{a} set", "b.tgz"], files={f"data/{a} set/{b}": "1\n"}, stdout="ok", rc=0,
              files_after={"members.txt": lambda o, w=want: w in o.split("\n") and not any(x.startswith("/") or "data/" in x for x in o.split("\n"))}),
            C("missing", ["nowhere", "c.tgz"], rc_nonzero=True, stdout="")]


@mod("d_perm", "run-hooks", "scripts without the execute bit", "run-hooks DIR: run every *.sh file in DIR with bash, in name order, whether or not it is executable.",
     "hooks fail with `Permission denied`", "Running ./file needs the execute bit; `bash file` only needs read permission (or chmod +x first).", 'for h in "$1"/*.sh; do bash "$h"; done',
     """
@F@() {
  for h in "$1"/*.sh; do
    "./$h"
  done
}""", """
@F@() {
  local h
  for h in "$1"/*.sh; do
    [ -e "$h" ] || continue
    bash "$h"
  done
}""")
def _d_perm(r):
    a, b = words(r, 2)
    return [C("noexec", ["hooks"], files={"hooks/10.sh": f"echo {a}\n", "hooks/20.sh": (f"echo {b}\n", "755")}, stdout=lines(a, b), rc=0, stderr_empty=True)]


@mod("d_shebang", "new-tool", "interpreter line", "new-tool FILE: create an executable bash tool FILE that prints `ready`, and start it directly (./FILE).",
     "the generated tool runs under the wrong interpreter", "Start the file with #!/usr/bin/env bash and set the execute bit.", "printf '#!/usr/bin/env bash\\n...' > \"$1\"; chmod +x \"$1\"; \"./$1\"",
     """
@F@() {
  echo 'arr=(ready); echo ${arr[0]}' > "$1"
  sh "./$1"
}""", """
@F@() {
  printf '#!/usr/bin/env bash\\narr=(ready)\\necho "${arr[0]}"\\n' > "$1"
  chmod +x "$1"
  "./$1"
}""")
def _d_shebang(r):
    a = words(r, 1)[0] + "-tool"
    return [C("make", [a], stdout="ready", rc=0, files_after={a: lambda o: o.startswith("#!") and "bash" in o.split("\n")[0]})]


# =========================================================================== arguments
@mod("a_getopts", "pack", "option parsing", "pack [-v] [-o NAME] FILE...: print `out=NAME verbose=0|1 files=N`; NAME defaults to bundle; an unknown option exits 64.",
     "the file count includes the options and -o is ignored", "getopts needs a colon after options that take a value, and shift $((OPTIND-1)) removes what it parsed.", 'while getopts "vo:" opt; do ...; done; shift $((OPTIND-1))',
     """
@F@() {
  out=bundle; v=0
  while getopts "vo" opt; do
    case $opt in
      v) v=1 ;;
      o) out=$OPTARG ;;
    esac
  done
  echo "out=$out verbose=$v files=$#"
}""", """
@F@() {
  local out=bundle v=0 opt OPTIND=1
  while getopts "vo:" opt; do
    case $opt in
      v) v=1 ;;
      o) out=$OPTARG ;;
      *) return 64 ;;
    esac
  done
  shift $((OPTIND - 1))
  echo "out=$out verbose=$v files=$#"
}""")
def _a_getopts(r):
    a, b, c = words(r, 3)
    return [C("full", ["-v", "-o", a, b, c], stdout=f"out={a} verbose=1 files=2"), C("bare", [b], stdout="out=bundle verbose=0 files=1"),
            C("bad", ["-z"], rc=64, stdout="")]


@mod("a_long", "serve", "long options", "serve [--port N|--port=N] [--debug]: print `port=N debug=0|1` (port 8080 by default); any other option exits 64.",
     "long options are silently ignored", "getopts has no long options; loop over $1 with case and shift.", 'while [ $# -gt 0 ]; do case $1 in --port) port=$2; shift 2;; --port=*) port=${1#*=}; shift;; ...',
     """
@F@() {
  port=8080; debug=0
  [ "$1" = --port ] && port=$2
  echo "port=$port debug=$debug"
}""", """
@F@() {
  local port=8080 debug=0
  while [ $# -gt 0 ]; do
    case $1 in
      --port) port=$2; shift 2 ;;
      --port=*) port=${1#*=}; shift ;;
      --debug) debug=1; shift ;;
      *) return 64 ;;
    esac
  done
  echo "port=$port debug=$debug"
}""")
def _a_long(r):
    p = r.randint(1025, 9999)
    return [C("eq", [f"--port={p}", "--debug"], stdout=f"port={p} debug=1"), C("sep", ["--debug", "--port", str(p)], stdout=f"port={p} debug=1"),
            C("none", [], stdout="port=8080 debug=0"), C("bad", ["--nope"], rc=64, stdout="")]


@mod("a_usage", "copy", "argument validation", "copy SRC DST: copy the file; with a wrong number of arguments print usage on stderr and exit 64; exit 66 when SRC is not a file.",
     "bad calls fail with confusing messages from cp", "Check $# and the input before doing the work, with distinct exit codes.", '[ $# -eq 2 ] || { echo usage >&2; return 64; }',
     """
@F@() {
  cp $1 $2
}""", """
@F@() {
  [ $# -eq 2 ] || { echo "usage: copy SRC DST" >&2; return 64; }
  [ -f "$1" ] || { echo "no such file: $1" >&2; return 66; }
  cp -- "$1" "$2"
}""")
def _a_usage(r):
    a, b = words(r, 2)
    return [C("ok", [f"{a} file", b], files={f"{a} file": "z\n"}, rc=0, files_after={b: "z\n"}), C("one", [a], rc=64, stderr_nonempty=True, stdout=""),
            C("missing", ["ghost", b], rc=66, stderr_nonempty=True)]


@mod("a_eval", "setting", "removing eval", "setting NAME: print the value of NAME from settings.env (lines NAME=VALUE). Unknown or malformed names exit 1. Input is never executed.",
     "a crafted name runs commands", "eval runs whatever the text contains; look the key up as data.", "awk -F= -v k=\"$1\" '$1 == k { sub(/^[^=]*=/, \"\"); print; f=1 } END { exit !f }'",
     """
@F@() {
  . ./settings.env
  eval echo \\$$1
}""", """
@F@() {
  awk -F= -v k="$1" '$1 == k { sub(/^[^=]*=/, ""); print; f = 1 } END { exit !f }' settings.env
}""")
def _a_eval(r):
    a, b = words(r, 2)
    env = f"region={a}\nowner={b}\n"
    return [C("get", ["owner"], files={"settings.env": env}, stdout=b, rc=0), C("unknown", ["nope"], files={"settings.env": env}, rc=1, stdout=""),
            C("inject", ["region;touch PWNED"], files={"settings.env": env}, rc=1, files_after={"PWNED": None})]


@mod("a_secret", "login", "secrets off the command line", "login USER: run `bin/dbtool USER`, giving it the password from secret.txt in the environment variable DBPASS, never as an argument.",
     "the password is visible in the process list", "Command line arguments are world readable through ps; pass secrets by environment or stdin.", 'DBPASS=$(cat secret.txt) bash bin/dbtool "$1"',
     """
@F@() {
  bash bin/dbtool "$1" "--password=$(cat secret.txt)"
}""", """
@F@() {
  DBPASS=$(cat secret.txt) bash bin/dbtool "$1"
}""")
def _a_secret(r):
    u = words(r, 1)[0]
    s = f"pw{r.randint(10000, 99999)}"
    tool = f'printf "%s\\n" "$*" > argv.log\n[ "$DBPASS" = "{s}" ] && echo "connected $1" || echo denied\n'
    return [C("env", [u], files={"secret.txt": s + "\n", "bin/dbtool": tool}, stdout=f"connected {u}", files_after={"argv.log": f"{u}\n"})]


@mod("a_curl", "fetch", "HTTP errors", "fetch URL OUT: download URL to OUT with `bin/curl`; on an HTTP error leave no OUT file and exit non-zero.",
     "an error page is saved as if it were the file", "curl exits 0 on HTTP errors unless --fail is given.", 'bash bin/curl -fsS "$1" -o "$2" || { rm -f "$2"; return 1; }',
     """
@F@() {
  bash bin/curl -s "$1" -o "$2"
}""", """
@F@() {
  bash bin/curl -fsS "$1" -o "$2" || { rm -f "$2"; return 1; }
}""")
def _a_curl(r):
    w = words(r, 1)[0]
    stub = ('f=0; out=; url=\nwhile [ $# -gt 0 ]; do case $1 in -o) out=$2; shift;; --fail) f=1;; -*f*) f=1;; -*) ;; *) url=$1;; esac; shift; done\n'
            'case $url in *missing*) [ $f = 1 ] && { echo "curl: (22) 404" >&2; exit 22; }; echo "<h1>404</h1>" > "$out";; *) echo "payload ' + w + '" > "$out";; esac\n')
    return [C("ok", ["http://h/file", "o"], files={"bin/curl": stub}, rc=0, files_after={"o": f"payload {w}\n"}),
            C("404", ["http://h/missing", "o"], files={"bin/curl": stub}, rc_nonzero=True, files_after={"o": None})]
