"""Shell-scripting labs 11-17 (beginner to intermediate): arguments, file tests, case, read loops, check chains, brace-expansion
traps and associative arrays.  Same contract as linux_script_labs.py: the learner's script is RUN against hidden cases.

`register_specs` is shared with linux_script_labs3.py / linux_script_labs4.py.
"""
from __future__ import annotations

import random
import re

from .linux_labs import Lab, Task, register
from .linux_script_labs import ScriptLabSpec, _fixture_words, _make_setup
from .script_runner import ScriptCase

SPECS2: dict = {}


def register_specs(specs: dict) -> None:
    for slug, c in specs.items():
        SPECS2[slug] = c
        spec = ScriptLabSpec(script=c["file"], starter=c["starter"], readme=c["readme"], cases=c["cases"], solution=c["solution"], samples=c["samples"])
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


# =========================================================================== S11 positional parameters
S11_STARTER = '''#!/bin/bash
# greet.sh NAME...
for n in $*; do
  echo Hello, $n!
done
'''
S11_SOLUTION = '''#!/bin/bash
if [ "$#" -eq 0 ]; then
  echo "usage: greet.sh NAME..." >&2
  exit 64
fi
count=0
for name in "$@"; do
  echo "Hello, ${name}!"
  count=$((count + 1))
done
if [ "$count" -eq 1 ]; then
  echo "Greeted 1 person"
else
  echo "Greeted $count people"
fi
'''


def _s11_cases(rng):
    w = _fixture_words(rng, 6)
    full = f"{w[0].capitalize()} {w[1].capitalize()}"
    return [
        ScriptCase("one", "t1", args=[w[0]], stdout_lines=[f"Hello, {w[0]}!", "Greeted 1 person"], rc=0, why="a single name"),
        ScriptCase("space", "t1", args=[full, w[2]], stdout_lines=[f"Hello, {full}!", f"Hello, {w[2]}!", "Greeted 2 people"], rc=0, why="a name with a space is ONE name"),
        ScriptCase("glob", "t1", args=["*", w[3]], files={"a.txt": "x", "b.txt": "y"}, stdout_lines=["Hello, *!", f"Hello, {w[3]}!", "Greeted 2 people"], rc=0,
                   why="a * argument must not expand to file names"),
        ScriptCase("count", "t2", args=[w[0], w[1], w[2], w[3]], stdout=lambda o: o.rstrip("\n").endswith("Greeted 4 people"), rc=0, why="the summary line counts the arguments"),
        ScriptCase("none", "t3", args=[], rc=64, stderr_nonempty=True, stdout="", why="no arguments: usage on stderr, nothing on stdout"),
        ScriptCase("empty-arg", "t3", args=[""], stdout_lines=["Hello, !", "Greeted 1 person"], rc=0, why="an empty argument is still an argument"),
        ScriptCase("untouched", "constraint", args=[w[0]], files={"keep.txt": "keep\n"}, files_unchanged=["keep.txt"], why="the script leaves files alone"),
    ]


S11_README = """greet.sh NAME...

Print one line per argument:   Hello, <name>!
then a summary line:           Greeted <N> people      (exactly "Greeted 1 person" for one name)
Names may contain spaces or look like globs (*): every argument is exactly one name.
No arguments: usage on stderr, nothing on stdout, exit status 64.
"""


def _s11_samples(rng):
    return {"names.txt": "Ada Lovelace\nGrace Hopper\n"}


# =========================================================================== S12 file tests
S12_STARTER = '''#!/bin/bash
# classify.sh PATH...
if [ -d $1 ]; then
  echo "$1: directory"
elif [ -f $1 ]; then
  echo "$1: regular file"
else
  echo "$1: missing"
fi
'''
S12_SOLUTION = '''#!/bin/bash
[ "$#" -ge 1 ] || { echo "usage: classify.sh PATH..." >&2; exit 64; }
missing=0
for p in "$@"; do
  if [ -d "$p" ]; then
    echo "$p: directory"
  elif [ -f "$p" ]; then
    if [ -s "$p" ]; then
      echo "$p: regular file"
    else
      echo "$p: empty file"
    fi
  else
    echo "$p: missing"
    missing=$((missing + 1))
  fi
done
exit "$missing"
'''


def _s12_cases(rng):
    w = _fixture_words(rng, 6)
    files = {f"{w[0]}.txt": "data\n", f"{w[1]} notes.txt": "n\n", f"{w[2]}.empty": "", f"{w[3]}/inner.txt": "i\n", f"{w[4]} dir/x": "x"}
    return [
        ScriptCase("kinds", "t1", args=[f"{w[0]}.txt", w[3], "nope"], files=files, stdout_lines=[f"{w[0]}.txt: regular file", f"{w[3]}: directory", "nope: missing"], rc=1,
                   why="regular file, directory and a missing path"),
        ScriptCase("spaces", "t1", args=[f"{w[1]} notes.txt", f"{w[4]} dir"], files=files, stdout_lines=[f"{w[1]} notes.txt: regular file", f"{w[4]} dir: directory"], rc=0,
                   why="paths containing spaces"),
        ScriptCase("empty", "t2", args=[f"{w[2]}.empty", f"{w[0]}.txt"], files=files, stdout_lines=[f"{w[2]}.empty: empty file", f"{w[0]}.txt: regular file"], rc=0,
                   why="a zero-length file is reported as empty"),
        ScriptCase("status", "t3", args=["a", "b", f"{w[0]}.txt", "c"], files=files, stdout_lines=["a: missing", "b: missing", f"{w[0]}.txt: regular file", "c: missing"], rc=3,
                   why="the exit status is the number of missing paths"),
        ScriptCase("usage", "t3", args=[], rc=64, stderr_nonempty=True, stdout="", why="no arguments"),
        ScriptCase("untouched", "constraint", args=[f"{w[0]}.txt", w[3]], files=files, files_unchanged=[f"{w[0]}.txt", f"{w[3]}/inner.txt"], why="inputs are only inspected"),
    ]


S12_README = """classify.sh PATH...

For each PATH print one line:   <PATH>: directory | regular file | empty file | missing
(empty file = a regular file of size 0). Paths may contain spaces; handle every argument, in order.
Exit status: the number of missing paths (0 when none). No arguments: usage on stderr, exit 64.
"""


def _s12_samples(rng):
    return {"demo/a.txt": "a\n", "demo/b.empty": "", "demo/sub/c": "c\n"}


# =========================================================================== S13 case statement
S13_STARTER = '''#!/bin/bash
# svcctl.sh ACTION NAME
if [ $1 = start ]; then
  echo "would start $2"
fi
if [ $1 = stop ]; then
  echo "would stop $2"
fi
echo done
'''
S13_SOLUTION = '''#!/bin/bash
usage() { echo "usage: svcctl.sh {start|stop|restart|status} NAME" >&2; exit 64; }
[ "$#" -eq 2 ] || usage
action=$1
name=$2
case "$action" in
  start|stop|restart)
    echo "would $action $name"
    ;;
  status)
    if [ ! -r services.state ]; then
      echo "svcctl: services.state not found" >&2
      exit 66
    fi
    state=$(awk -v n="$name" '$1 == n {print $2}' services.state)
    if [ -z "$state" ]; then
      echo "$name: unknown"
      exit 4
    fi
    echo "$name: $state"
    [ "$state" = running ] && exit 0
    exit 3
    ;;
  *)
    usage
    ;;
esac
'''


def _s13_cases(rng):
    w = _fixture_words(rng, 5)
    state = f"{w[0]} running\n{w[1]} stopped\n{w[2]} running\n"
    return [
        ScriptCase("start", "t1", args=["start", w[0]], stdout=f"would start {w[0]}", rc=0, why="start"),
        ScriptCase("restart", "t1", args=["restart", w[3]], stdout=f"would restart {w[3]}", rc=0, why="restart is a documented action"),
        ScriptCase("stop", "t1", args=["stop", w[1]], stdout=f"would stop {w[1]}", rc=0, why="stop prints only its own line"),
        ScriptCase("status-running", "t2", args=["status", w[0]], files={"services.state": state}, stdout=f"{w[0]}: running", rc=0, why="status of a running service"),
        ScriptCase("status-stopped", "t2", args=["status", w[1]], files={"services.state": state}, stdout=f"{w[1]}: stopped", rc=3, why="a stopped service exits 3"),
        ScriptCase("status-unknown", "t2", args=["status", w[4]], files={"services.state": state}, stdout=f"{w[4]}: unknown", rc=4, why="an unknown service exits 4"),
        ScriptCase("bad-action", "t3", args=["frobnicate", w[0]], rc=64, stderr_nonempty=True, stdout="", why="unknown action"),
        ScriptCase("missing-name", "t3", args=["start"], rc=64, stderr_nonempty=True, stdout="", why="missing service name"),
        ScriptCase("empty-action", "t3", args=["", w[0]], rc=64, stderr_nonempty=True, stdout="", why="an empty action must not match anything"),
        ScriptCase("untouched", "constraint", args=["status", w[0]], files={"services.state": state}, files_unchanged=["services.state"], why="the state file is only read"),
    ]


S13_README = """svcctl.sh ACTION NAME

ACTION is one of start, stop, restart, status.
start/stop/restart: print   would <action> <name>   and exit 0 (nothing is really started).
status: look NAME up in ./services.state (lines "name running|stopped"); print   <name>: <state>   and exit 0 if running, 3 if stopped;
        an unknown name prints   <name>: unknown   and exits 4; a missing services.state is an error on stderr, exit 66.
Any other action, or the wrong number of arguments: usage on stderr, exit 64.
"""


def _s13_samples(rng):
    return {"services.state": "web running\ndb stopped\n"}


# =========================================================================== S14 read loop with validation
S14_STARTER = '''#!/bin/bash
# ask_port.sh  -- reads candidate ports from stdin
read p || exit 1
echo port=$p
'''
S14_SOLUTION = '''#!/bin/bash
attempts=0
while IFS= read -r line || [ -n "$line" ]; do
  case $line in
    ''|*[!0-9]*)
      echo "invalid: $line" >&2
      ;;
    *)
      if [ "$line" -ge 1 ] && [ "$line" -le 65535 ]; then
        echo "port=$line"
        exit 0
      fi
      echo "invalid: $line" >&2
      ;;
  esac
  attempts=$((attempts + 1))
  if [ "$attempts" -ge 3 ]; then
    echo "too many invalid attempts" >&2
    exit 1
  fi
done
echo "no valid port given" >&2
exit 2
'''


def _s14_cases(rng):
    p = rng.randint(1025, 65000)
    return [
        ScriptCase("first", "t1", stdin=f"{p}\n", stdout=f"port={p}", rc=0, why="a valid port on the first line"),
        ScriptCase("edges", "t1", stdin="65535\n", stdout="port=65535", rc=0, why="65535 is valid"),
        ScriptCase("retry", "t2", stdin=f"abc\n70000\n{p}\n", stdout=f"port={p}", rc=0, stderr_nonempty=True, why="invalid lines are reported and the next line is tried"),
        ScriptCase("zero", "t2", stdin=f"0\n{p}\n", stdout=f"port={p}", rc=0, why="0 is not a valid port"),
        ScriptCase("spaces", "t2", stdin=f" 80\n{p}\n", stdout=f"port={p}", rc=0, stderr_nonempty=True, why="a line with a leading space is invalid"),
        ScriptCase("three-bad", "t3", stdin=f"x\ny\nz\n{p}\n", rc=1, stdout="", stderr_nonempty=True, why="three invalid attempts abort with status 1"),
        ScriptCase("eof", "t3", stdin="", rc=2, stdout="", stderr_nonempty=True, why="end of input before a valid port"),
        ScriptCase("eof-after-bad", "t3", stdin="nope\n", rc=2, stdout="", stderr_nonempty=True, why="end of input after one invalid line"),
        ScriptCase("no-newline", "t1", stdin=str(p), stdout=f"port={p}", rc=0, why="a last line without a trailing newline"),
    ]


S14_README = """ask_port.sh      (reads one candidate per line from standard input)

Accept the first line that is a whole number from 1 to 65535: print   port=<n>   and exit 0.
Every other line is reported on stderr as   invalid: <line>   (not on stdout) and counts as one attempt.
After 3 invalid attempts print a message on stderr and exit 1.  If input ends first, message on stderr, exit 2.
A final line without a newline still counts.
"""


def _s14_samples(rng):
    return {"ports.txt": "abc\n99999\n8080\n"}


# =========================================================================== S15 check chain
S15_STARTER = '''#!/bin/bash
# healthcheck.sh CHECK...   CHECK = file:PATH | dir:PATH | nonempty:PATH
for c in "$@"; do
  kind=${c%%:*}
  path=${c#*:}
  [ -e $path ] && echo "PASS $c" || echo "FAIL $c"
done
exit 0
'''
S15_SOLUTION = '''#!/bin/bash
[ "$#" -ge 1 ] || { echo "usage: healthcheck.sh CHECK..." >&2; exit 64; }
failed=0
for c in "$@"; do
  kind=${c%%:*}
  path=${c#*:}
  case "$kind" in
    file)     test -f "$path" ;;
    dir)      test -d "$path" ;;
    nonempty) test -s "$path" ;;
    *)        echo "healthcheck: unknown check kind: $kind" >&2; exit 64 ;;
  esac
  if [ $? -eq 0 ]; then
    echo "PASS $c"
  else
    echo "FAIL $c"
    failed=$((failed + 1))
  fi
done
[ "$failed" -eq 0 ] || exit 1
exit 0
'''


def _s15_cases(rng):
    w = _fixture_words(rng, 6)
    files = {f"{w[0]}.log": "x\n", f"{w[1]}.empty": "", f"{w[2]} space.txt": "s\n", f"{w[3]}/k": "k"}
    return [
        ScriptCase("all-pass", "t1", args=[f"file:{w[0]}.log", f"dir:{w[3]}", f"nonempty:{w[0]}.log"], files=files,
                   stdout_lines=[f"PASS file:{w[0]}.log", f"PASS dir:{w[3]}", f"PASS nonempty:{w[0]}.log"], rc=0, why="all checks pass"),
        ScriptCase("kind-matters", "t1", args=[f"dir:{w[0]}.log", f"file:{w[3]}"], files=files, stdout_lines=[f"FAIL dir:{w[0]}.log", f"FAIL file:{w[3]}"], rc=1,
                   why="a file is not a dir and a dir is not a file: the kind decides the test"),
        ScriptCase("empty", "t2", args=[f"nonempty:{w[1]}.empty", f"file:{w[1]}.empty"], files=files, stdout_lines=[f"FAIL nonempty:{w[1]}.empty", f"PASS file:{w[1]}.empty"], rc=1,
                   why="nonempty fails on a zero-length file"),
        ScriptCase("status", "t2", args=[f"file:{w[0]}.log", "file:nope", "dir:nope2"], files=files, stdout_lines=[f"PASS file:{w[0]}.log", "FAIL file:nope", "FAIL dir:nope2"], rc=1,
                   why="exit status 1 when any check fails"),
        ScriptCase("spaces", "t3", args=[f"file:{w[2]} space.txt"], files=files, stdout_lines=[f"PASS file:{w[2]} space.txt"], rc=0, why="a path with a space"),
        ScriptCase("colon-path", "t3", args=["file:dir:odd"], files={"dir:odd": "x"}, stdout_lines=["PASS file:dir:odd"], rc=0, why="only the first colon separates kind and path"),
        ScriptCase("bad-kind", "t3", args=["socket:/tmp"], rc=64, stderr_nonempty=True, stdout="", why="unknown check kind"),
        ScriptCase("usage", "t3", args=[], rc=64, stderr_nonempty=True, stdout="", why="no checks given"),
    ]


S15_README = """healthcheck.sh CHECK...

Each CHECK is KIND:PATH with KIND = file (regular file exists), dir (directory exists) or nonempty (regular file with size > 0).
Only the FIRST colon separates the kind from the path.  Print one line per check:   PASS <check>   or   FAIL <check>   (the check as given).
Exit status 0 when every check passed, 1 when at least one failed. Unknown kind: message on stderr, exit 64.  No arguments: usage, exit 64.
"""


def _s15_samples(rng):
    return {"var/app.log": "started\n", "var/empty.log": ""}


# =========================================================================== S16 brace expansion with variables
S16_STARTER = '''#!/bin/bash
# sum_range.sh A B [STEP]
total=0
for i in {$1..$2}; do
  total=$((total + i))
done
echo "sum=$total"
'''
S16_SOLUTION = '''#!/bin/bash
usage() { echo "usage: sum_range.sh A B [STEP]" >&2; exit 64; }
[ "$#" -ge 2 ] && [ "$#" -le 3 ] || usage
a=$1
b=$2
step=${3:-1}
for v in "$a" "$b" "$step"; do
  case $v in
    ''|-|*[!0-9-]*|?*-*) echo "sum_range: not an integer: $v" >&2; exit 65 ;;
  esac
done
[ "$step" -gt 0 ] || { echo "sum_range: STEP must be positive" >&2; exit 65; }
total=0
if [ "$a" -le "$b" ]; then
  i=$a
  while [ "$i" -le "$b" ]; do
    total=$((total + i))
    i=$((i + step))
  done
else
  i=$a
  while [ "$i" -ge "$b" ]; do
    total=$((total + i))
    i=$((i - step))
  done
fi
echo "sum=$total"
'''


def _s16_cases(rng):
    a, b = rng.randint(1, 5), rng.randint(20, 40)
    exp = sum(range(a, b + 1))
    return [
        ScriptCase("basic", "t1", args=["1", "10"], stdout="sum=55", rc=0, why="brace expansion does not expand variables: {$1..$2} is the literal text"),
        ScriptCase("random", "t1", args=[str(a), str(b)], stdout=f"sum={exp}", rc=0, why="a computed range"),
        ScriptCase("single", "t1", args=["7", "7"], stdout="sum=7", rc=0, why="A equal to B"),
        ScriptCase("down", "t2", args=["5", "1"], stdout="sum=15", rc=0, why="a descending range"),
        ScriptCase("negative", "t2", args=["-3", "3"], stdout="sum=0", rc=0, why="negative numbers"),
        ScriptCase("step", "t3", args=["1", "10", "3"], stdout="sum=22", rc=0, why="a step of 3 (1+4+7+10)"),
        ScriptCase("step-down", "t3", args=["10", "1", "4"], stdout="sum=18", rc=0, why="descending with a step (10+6+2)"),
        ScriptCase("not-int", "t4", args=["1", "x"], rc=65, stderr_nonempty=True, stdout="", why="a non-integer bound"),
        ScriptCase("bad-step", "t4", args=["1", "5", "0"], rc=65, stderr_nonempty=True, stdout="", why="STEP 0 would loop forever"),
        ScriptCase("usage", "t4", args=["5"], rc=64, stderr_nonempty=True, stdout="", why="wrong number of arguments"),
        ScriptCase("untouched", "constraint", args=["1", "3"], files={"keep": "k"}, files_unchanged=["keep"], why="no files are touched"),
    ]


S16_README = """sum_range.sh A B [STEP]

Print   sum=<total>   where total is A + (A±STEP) + ... staying within A..B (descending when A > B). STEP defaults to 1.
A, B (possibly negative) and STEP must be integers and STEP must be positive: otherwise a message on stderr and exit 65.
Wrong number of arguments: usage on stderr, exit 64.  Hint: `echo {1..$n}` does not do what you expect.
"""


def _s16_samples(rng):
    return {"notes.txt": "try: bash sum_range.sh 1 10   (expected sum=55)\n"}


# =========================================================================== S17 associative array
S17_STARTER = '''#!/bin/bash
# wordfreq.sh FILE [N]
cat $1 | tr ' ' '\\n' | sort | uniq -c | sort -rn | head -${2:-3}
'''
S17_SOLUTION = '''#!/bin/bash
usage() { echo "usage: wordfreq.sh FILE [N]" >&2; exit 64; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
file=$1
n=${2:-3}
case $n in ''|*[!0-9]*|0) usage ;; esac
[ -r "$file" ] || { echo "wordfreq: cannot read $file" >&2; exit 66; }
declare -A count
while IFS= read -r line || [ -n "$line" ]; do
  line=${line,,}
  line=${line//[^a-z0-9\\' ]/ }
  for w in $line; do
    count[$w]=$(( ${count[$w]:-0} + 1 ))
  done
done < "$file"
for w in "${!count[@]}"; do
  printf '%d %s\\n' "${count[$w]}" "$w"
done | sort -k1,1nr -k2,2 | head -n "$n"
'''


def _s17_cases(rng):
    w = _fixture_words(rng, 8)
    text = f"The {w[0]} and the {w[1]}. THE {w[0]}, the {w[2]}!\n{w[0]} {w[1]} (the) {w[3]}\nand {w[1]}\n"
    # counts: the=5 ; w0=3 ; w1=3 ; and=2 ; w2=1 ; w3=1
    exp = [("the", 5), (min(w[0], w[1]), 3), (max(w[0], w[1]), 3), ("and", 2)]
    exp.sort(key=lambda t: (-t[1], t[0]))
    return [
        ScriptCase("top3", "t1", args=["words.txt"], files={"words.txt": text}, stdout_lines=[f"{c} {x}" for x, c in exp[:3]], rc=0,
                   why="case-insensitive counts, punctuation removed, busiest first, ties alphabetical"),
        ScriptCase("top4", "t2", args=["words.txt", "4"], files={"words.txt": text}, stdout_lines=[f"{c} {x}" for x, c in exp[:4]], rc=0, why="an explicit N"),
        ScriptCase("n-larger", "t2", args=["words.txt", "50"], files={"words.txt": text}, stdout=lambda o: len(o.strip().splitlines()) == 6, rc=0,
                   why="N larger than the number of distinct words"),
        ScriptCase("no-newline", "t3", args=["w.txt", "1"], files={"w.txt": "b a b"}, stdout="2 b", rc=0, why="the last line has no newline"),
        ScriptCase("apostrophe", "t3", args=["w.txt", "1"], files={"w.txt": "don't Don't dont\n"}, stdout="2 don't", rc=0, why="apostrophes stay inside words"),
        ScriptCase("missing", "t4", args=["nope.txt"], rc=66, stderr_nonempty=True, stdout="", why="an unreadable file"),
        ScriptCase("bad-n", "t4", args=["words.txt", "x"], files={"words.txt": text}, rc=64, stderr_nonempty=True, stdout="", why="N must be a positive integer"),
        ScriptCase("untouched", "constraint", args=["words.txt"], files={"words.txt": text}, files_unchanged=["words.txt"], why="the input is only read"),
    ]


S17_README = """wordfreq.sh FILE [N]

Print the N (default 3) most frequent words of FILE as lines   <count> <word>
Words are case-insensitive, made of letters, digits and apostrophes; every other character separates words.
Order: count descending, then word ascending.  Unreadable FILE: stderr, exit 66.  N not a positive integer: usage on stderr, exit 64.
With bash 4+ use associative arrays (declare -A) and ${line,,}.  Stock macOS only has bash 3.2, which has neither:
there, solve it with tr, awk and sort (only the behaviour is checked), or `brew install bash`.
"""


def _s17_samples(rng):
    return {"words.txt": "The cat and the hat.\nThe end, and THE start!\n"}


register_specs({
    "sh-args-quoting-greet": dict(
        title="greet.sh Splits Names on Spaces and Never Counts", difficulty="easy", minutes=15, xp=150, file="greet.sh", starter=S11_STARTER, solution=S11_SOLUTION,
        readme=S11_README, cases=_s11_cases, samples=_s11_samples,
        summary="Positional parameters: \"$@\" versus $*, $#, and a usage check.",
        ticket="The onboarding greeter prints `Hello, Mary!` and `Hello, Ann!` for the single name `Mary Ann`, expands a * argument into file names and has no usage message.",
        symptom="`bash greet.sh \"Mary Ann\"` prints two greetings.",
        objectives=["Loop over \"$@\" instead of $*", "Quote every expansion", "Count the arguments and print the singular/plural summary", "Validate the argument count with the right status"],
        tasks=[("t1", "One greeting per argument, including names with spaces and globs"), ("t2", "The summary line counts the arguments (1 person / N people)"),
               ("t3", "No arguments fails with usage on stderr and status 64; an empty argument is still a name")],
        constraint_text="The script leaves the files in its working directory alone",
        hints=[(0, "Run `bash greet.sh \"Mary Ann\"` and `bash greet.sh '*'` to see what the starter does with them."),
               (10, "`$*` and unquoted `$@` re-split on whitespace and expand globs. `\"$@\"` keeps each argument as one word."),
               (25, "`$#` is the number of arguments: test it first with `[ \"$#\" -eq 0 ]` and print usage to stderr (`>&2`) before `exit 64`."),
               (40, "Count inside the loop with `count=$((count + 1))`, then print `Greeted 1 person` or `Greeted $count people`."),
               (60, "Always write `echo \"Hello, ${name}!\"`: quotes stop word splitting, and the braces keep `!` from being read as part of the variable name.")],
        solution_text="for name in \"$@\"; do ... done with a counter, a $# check and exit 64.",
        tags=["bash", "positional-parameters", "quoting", "usage"], learn=["\"$@\" vs $*", "$#", "Quoting protects globs", "Usage to stderr, status 64"]),
    "sh-file-tests-classify": dict(
        title="classify.sh Only Looks at the First Path and Breaks on Spaces", difficulty="easy", minutes=15, xp=150, file="classify.sh", starter=S12_STARTER,
        solution=S12_SOLUTION, readme=S12_README, cases=_s12_cases, samples=_s12_samples,
        summary="File test operators (-d, -f, -s), quoting in tests and an exit status that carries a count.",
        ticket="The inventory helper reports on one path only, fails with `too many arguments` on names with spaces and cannot tell an empty file from a full one.",
        symptom="`bash classify.sh a.txt b.txt` prints a single line and `bash classify.sh 'my file'` prints an error.",
        objectives=["Loop over all arguments", "Quote the variable in every test", "Report empty files separately with -s", "Return the number of missing paths as the exit status"],
        tasks=[("t1", "Every path is classified as directory, regular file or missing, spaces included"), ("t2", "A zero-length file is reported as empty"),
               ("t3", "Exit status = number of missing paths; no arguments gives usage and 64")],
        constraint_text="The inspected files are never modified",
        hints=[(0, "Try `bash classify.sh a b` and `bash classify.sh 'x y'` on files you create with touch."),
               (10, "`$1` is only the first argument. Loop with `for p in \"$@\"`. Unquoted `$p` inside `[ ]` splits on spaces: write `[ -d \"$p\" ]`."),
               (25, "`-d` directory, `-f` regular file, `-s` file exists and has a size greater than zero. Check `-d` first, then `-f` and inside it `-s`."),
               (40, "Count the missing ones in a variable and finish with `exit \"$missing\"`; check `$#` at the top for the usage case."),
               (60, "The order of the checks matters: a directory is not a regular file, and `-s` on a directory is true, so test -d before -s.")],
        solution_text="for p in \"$@\" with quoted tests (-d, -f, -s) and exit \"$missing\".",
        tags=["bash", "test", "file-tests", "exit-status"], learn=["[ -d -f -s ]", "Quote variables in tests", "Looping over arguments", "Exit status as data"]),
    "sh-case-svcctl": dict(
        title="svcctl.sh Chains if-Statements and Prints 'done' After Every Action", difficulty="easy", minutes=20, xp=150, file="svcctl.sh", starter=S13_STARTER,
        solution=S13_SOLUTION, readme=S13_README, cases=_s13_cases, samples=_s13_samples,
        summary="case statements: actions, a default branch, status lookups with documented exit codes.",
        ticket="The service wrapper handles only start and stop, fails with `[: =: unary operator expected` when the action is empty and accepts anything else silently.",
        symptom="`bash svcctl.sh restart web` prints only `done`; `bash svcctl.sh` shows a test error.",
        objectives=["Replace the if chain with one case statement", "Support restart and status with the documented outputs and exit codes", "Reject unknown actions and wrong argument counts",
                    "Read ./services.state without modifying it"],
        tasks=[("t1", "start, stop and restart print exactly their own line"), ("t2", "status reports running/stopped/unknown with exit 0/3/4"),
               ("t3", "Unknown or empty action and missing arguments fail with usage and 64")],
        constraint_text="services.state is only read",
        hints=[(0, "Run `bash svcctl.sh restart web`, `bash svcctl.sh '' web` and `bash svcctl.sh` to see the three failure modes."),
               (10, "`case \"$action\" in start|stop|restart) ... ;; status) ... ;; *) usage ;; esac`: patterns are matched in order and `*` is the default branch."),
               (25, "Check `[ \"$#\" -eq 2 ]` before anything else; quote `\"$action\"` so an empty value cannot break the syntax."),
               (40, "For status, `awk -v n=\"$name\" '$1 == n {print $2}' services.state` returns the state; an empty result means unknown (exit 4); stopped exits 3."),
               (60, "Print usage to stderr with `>&2` and `exit 64`; a missing services.state is exit 66 with a message on stderr.")],
        solution_text="One case statement with start|stop|restart, status and a * default; $# checked first; awk lookup for status.",
        tags=["bash", "case", "exit-codes", "awk"], learn=["case patterns and the * default", "Quoting inside tests", "Lookup in a state file", "Exit codes as an API"]),
    "sh-read-loop-validate": dict(
        title="ask_port.sh Reads One Line and Trusts It", difficulty="medium", minutes=20, xp=200, file="ask_port.sh", starter=S14_STARTER, solution=S14_SOLUTION,
        readme=S14_README, cases=_s14_cases, samples=_s14_samples,
        summary="read -r loops over stdin: validating input, counting attempts and handling end of input.",
        ticket="The installer's port prompt accepts `abc` and `70000`, gives up never and crashes on end of input.",
        symptom="`echo abc | bash ask_port.sh` prints `port=abc`.",
        objectives=["Read lines in a loop with IFS= read -r", "Accept only whole numbers 1-65535", "Send diagnostics to stderr and stop after 3 invalid attempts",
                    "Exit with a different status when input ends"],
        tasks=[("t1", "A valid port is accepted, including a last line without a newline"), ("t2", "Invalid lines (text, out of range, 0, leading space) are skipped with a stderr message"),
               ("t3", "Three invalid attempts exit 1; end of input exits 2")],
        constraint_text="The script writes no files",
        hints=[(0, "Edit /home/student/lab/ask_port.sh. Test: `printf 'abc\\n8080\\n' | bash ask_port.sh` and `printf '' | bash ask_port.sh`."),
               (10, "`while IFS= read -r line; do ... done` reads every line; add `|| [ -n \"$line\" ]` to the condition to keep a final line without a newline."),
               (25, "Validate in two steps: a `case $line in ''|*[!0-9]*) invalid ;; esac` rejects non-digits (and spaces), then compare numerically with -ge 1 and -le 65535."),
               (40, "Keep an `attempts` counter incremented on every invalid line; at 3, print to stderr and `exit 1`. After the loop ends (EOF) exit 2."),
               (60, "Print the diagnostics with `echo \"invalid: $line\" >&2` so nothing but `port=N` ever reaches stdout.")],
        solution_text="while IFS= read -r loop, case/arith validation, an attempts counter and distinct exit statuses.",
        tags=["bash", "read", "validation", "stdin", "loops"], learn=["IFS= read -r", "Validating numbers in pure bash", "Streams: stdout vs stderr", "Exit status per failure mode"]),
    "sh-check-chain-health": dict(
        title="healthcheck.sh Reports PASS for Everything and Always Exits 0", difficulty="medium", minutes=20, xp=200, file="healthcheck.sh", starter=S15_STARTER,
        solution=S15_SOLUTION, readme=S15_README, cases=_s15_cases, samples=_s15_samples,
        summary="Command lists and exit statuses: `&&`/`||` pitfalls, $? timing, counting failures.",
        ticket="The deploy gate prints PASS for missing directories, ignores the check kind and exits 0 even when checks fail, so a broken release went out.",
        symptom="`bash healthcheck.sh dir:/etc/hostname` prints PASS and exits 0.",
        objectives=["Pick the right test for each check kind", "Count failures without stopping at the first one", "Exit non-zero when anything failed", "Handle paths with spaces and colons"],
        tasks=[("t1", "The kind selects the test (file, dir): a file is not a dir"), ("t2", "nonempty works and the exit status reflects failures"),
               ("t3", "Spaces, colons in paths, unknown kinds and no arguments are handled")],
        constraint_text="The script writes no files",
        hints=[(0, "Try `bash healthcheck.sh dir:/etc/hostname file:/nonexistent; echo $?`."),
               (10, "`[ -e path ]` is true for anything that exists. Use `-f`, `-d` or `-s` according to the kind (`case \"$kind\" in file) ... ;; dir) ... ;; esac`)."),
               (25, "`A && echo PASS || echo FAIL` also prints FAIL when `echo PASS` fails; use an `if` and count failures in a variable."),
               (40, "`${c%%:*}` is everything before the first colon, `${c#*:}` everything after it: that handles paths that contain colons."),
               (60, "Finish with `[ \"$failed\" -eq 0 ] || exit 1`; unknown kinds are a usage error (exit 64 with stderr).")],
        solution_text="case on the kind with test -f/-d/-s, an if per check, a failure counter and exit 1.",
        tags=["bash", "test", "case", "exit-status", "parameter-expansion"], learn=["&& / || are not if/else", "$? right after the command", "${var%%:*} and ${var#*:}", "Gate scripts must fail loudly"]),
    "sh-brace-expansion-range": dict(
        title="sum_range.sh Prints sum=0 Because {$1..$2} Does Not Expand", difficulty="medium", minutes=20, xp=200, file="sum_range.sh", starter=S16_STARTER,
        solution=S16_SOLUTION, readme=S16_README, cases=_s16_cases, samples=_s16_samples,
        summary="Brace expansion happens before variable expansion: use arithmetic loops, support descending ranges, steps and validation.",
        ticket="The capacity helper sums a range of IDs but prints sum=0 for `1 10`; someone pasted `for i in {$1..$2}` from a forum post.",
        symptom="`bash sum_range.sh 1 10` prints `sum=0`.",
        objectives=["Understand why {$1..$2} is not a range", "Use a C-style or while loop with arithmetic", "Support descending ranges and a step", "Validate integers and a positive step"],
        tasks=[("t1", "Ascending ranges, including A equal to B, sum correctly"), ("t2", "Descending ranges and negative numbers work"),
               ("t3", "A STEP argument works in both directions"), ("t4", "Non-integers and STEP 0 exit 65; wrong argument count exits 64")],
        constraint_text="The script writes no files",
        hints=[(0, "Edit /home/student/lab/sum_range.sh. `echo {1..3}` prints 1 2 3 but `a=1; b=3; echo {$a..$b}` prints the text unchanged."),
               (10, "Brace expansion runs BEFORE parameter expansion, so variables are not yet known. Use `seq \"$a\" \"$b\"` or an arithmetic loop."),
               (25, "`i=$a; while [ \"$i\" -le \"$b\" ]; do total=$((total + i)); i=$((i + step)); done` handles steps; descending needs `-ge` and subtraction."),
               (40, "Validate each of A, B, STEP with a `case` pattern before using them in arithmetic; a step of 0 would never finish."),
               (60, "Decide the direction once: `if [ \"$a\" -le \"$b\" ]` ascending else descending; negative numbers are valid integers (allow one leading minus).")],
        solution_text="while loops with arithmetic in both directions, validated integers and a positive step.",
        tags=["bash", "brace-expansion", "loops", "arithmetic", "validation"], learn=["Order of expansions in bash", "Arithmetic loops", "Validating integers", "Avoiding infinite loops"]),
    "sh-assoc-array-wordfreq": dict(
        title="wordfreq.sh Counts 'The' and 'the' Separately and Keeps Punctuation", difficulty="hard", minutes=30, xp=250, file="wordfreq.sh", starter=S17_STARTER, min_bash=4,
        solution=S17_SOLUTION, readme=S17_README, cases=_s17_cases, samples=_s17_samples,
        summary="Associative arrays, case folding and character-class substitution in pure bash, with deterministic ordering and argument validation.",
        ticket="The text-statistics tool counts `The`, `the` and `the,` as different words, orders ties randomly and prints uniq's padded format.",
        symptom="`bash wordfreq.sh words.txt` shows entries such as `1 the.` and `2 The`.",
        objectives=["Fold case with ${line,,} and strip punctuation with ${line//[^...]/ }", "Count with declare -A", "Order by count then word and print `COUNT WORD`", "Validate N and the file"],
        tasks=[("t1", "Counts are case-insensitive, punctuation-free, ordered by count then word"), ("t2", "An explicit N and N larger than the vocabulary"),
               ("t3", "A last line without a newline and apostrophes inside words"), ("t4", "Missing file exits 66; invalid N exits 64")],
        constraint_text="The input file is only read",
        hints=[(0, "Run it on words.txt: look at how `The`, `the` and `end,` are counted by the starter's uniq -c pipeline."),
               (10, "`line=${line,,}` lowercases (bash 4+); `${line//[^a-z0-9' ]/ }` replaces every other character with a space."),
               (25, "`declare -A count` then `count[$w]=$(( ${count[$w]:-0} + 1 ))` for each word obtained by letting the shell split the cleaned line."),
               (40, "Print `printf '%d %s\\n' \"${count[$w]}\" \"$w\"` for each key and sort with `sort -k1,1nr -k2,2` so ties are alphabetical; then `head -n \"$n\"`."),
               (60, "Read with `while IFS= read -r line || [ -n \"$line\" ]` so a final line without a newline is not lost; validate N with a case pattern before use.")],
        solution_text="declare -A counts with ${line,,} and ${line//[^a-z0-9' ]/ }, sort -k1,1nr -k2,2, head -n N, validated arguments.",
        tags=["bash", "associative-array", "parameter-expansion", "sort", "text-processing"], learn=["declare -A", "${var,,} and ${var//pat/repl}", "Deterministic ordering with sort keys", "Last line without newline"]),
})

_ = (random, re)
