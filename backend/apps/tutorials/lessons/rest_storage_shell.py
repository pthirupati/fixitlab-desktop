"""Shell scripting lessons at the prompt: scripts that are written, run and judged by what they leave on disk."""
from __future__ import annotations

from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

from .track_kit import after, both, content_of, files, has_text, lesson, see, task


def _write(path: str, *lines: str) -> list[str]:
    """Commands that write a file line by line; the lines hold no single quote."""
    return [f"echo '{line}' {'>' if i == 0 else '>>'} {path}" for i, line in enumerate(lines)]


def _lines(env, path: str) -> list[str]:
    return [line.strip() for line in (content_of(env, path) or "").splitlines() if line.strip()]


def _exists(env, path: str) -> bool:
    return content_of(env, path) is not None


def _tree(dirs: tuple, content: dict):
    def setup(env):
        for path in dirs:
            mkdir(env.state, path)
        for path, text in content.items():
            mkdir(env.state, path.rsplit("/", 1)[0])
            mkfile(env.state, path, text)
    return setup


# =========================================================================== beginner 1: variables and quoting
_SALES = "/srv/reports/Q3 sales.csv"
_SALES_TEXT = "region,total\nnorth,120\nsouth,95\nwest,143\n"


def _copied(env):
    if content_of(env, "/srv/archive/Q3 sales.csv") != _SALES_TEXT:
        return False, "/srv/archive/Q3 sales.csv is not a full copy yet."
    return content_of(env, _SALES) == _SALES_TEXT, "Keep the original where it was."


QUOTING = lesson(
    "shell-variables-and-quoting", "Shell scripting", "beginner", "Variables, quotes and file names with spaces",
    "Store values in variables, keep a name with a space in one piece and capture a command's output.",
    "A variable is a name for a value. Double quotes keep the value in one piece when you use it.",
    "Putting a label on a box, and carrying the box instead of its loose contents.",
    "Unquoted variables are the most common cause of scripts that act on the wrong files.",
    ["variable | name=value, read with $name", "double quotes | expand variables, keep one word", "single quotes | keep everything literal",
     "command substitution | $(command) becomes its output"],
    "flowchart LR\n  file[\"file=/srv/reports/Q3 sales.csv\"] --> q[\"\\\"$file\\\": one argument\"]\n  file --> u[\"$file: two arguments\"]",
    ["assignment | stores a value | retyping long paths", "quotes | control splitting | wrong files are touched",
     "substitution | reuses output | copying by hand"],
    ["No such file with half a name | the variable is unquoted | write \"$file\"", "Value is empty | spaces around = | name=value with none",
     "$name printed literally | single quotes | use double quotes"],
    "Quote every variable unless you have a reason not to; linters such as ShellCheck flag the ones you miss.",
    (see("list", "Find the awkward file", "List the reports.", ["ls /srv/reports"], how="The name contains a space."),
     see("subst", "Capture output", "Put a command's output in a variable and use it.", ['name=$(hostname); echo "working on $name"'],
         how="$(...) is replaced by what the command prints."),
     task("copy", "Copy it in one piece", "Store the full path in file, then copy it to /srv/archive.", _copied,
          [f'file="{_SALES}"', 'cp "$file" /srv/archive/'], ['file="..." with no spaces around =', 'Use "$file" with the quotes.']),
     task("count", "Count its rows", "Write rows=N to /root/rows.txt, where N comes from counting the file's lines.",
          after(has_text("/root/rows.txt", r"^rows=4$", why="/root/rows.txt should say rows= and the number of lines."),
                (r"(?:\w+=\$\()?wc\b", "wc on the file")),
          ['rows=$(wc -l < "$file")', 'echo "rows=$rows" > /root/rows.txt'], ["wc -l < FILE prints only the number."])),
    ("What does \"$file\" do that $file does not?",
     ["Runs faster", "Keeps the value as one argument even with spaces", "Makes it read only", "Nothing"], 1,
     "Without quotes the shell splits the value on spaces."),
    setup=_tree(("/srv/archive",), {_SALES: _SALES_TEXT}))


# =========================================================================== beginner 2: arguments and tests
_FC = "/root/filecheck.sh"
_FC_LINES = ("#!/bin/bash", "if [ $# -eq 0 ]; then", '  echo "usage: filecheck.sh FILE" >&2', "  exit 2", "fi",
             'if [ -f "$1" ]; then', '  echo "found $1"', "else", '  echo "missing $1"', "  exit 1", "fi")


def _checked(env):
    if _lines(env, "/root/found.txt") != ["found /etc/shop/shop.conf"]:
        return False, "/root/found.txt should hold the script's line for the file that exists."
    return _lines(env, "/root/missing.txt") == ["missing /etc/shop/old.conf", "1"], \
        "/root/missing.txt should hold the script's line for the missing file, then its exit status."


ARGUMENTS = lesson(
    "shell-arguments-and-tests", "Shell scripting", "beginner", "A script that takes an argument",
    "Write a script that checks the file it is given and reports with its exit status.",
    "$1 is the first word typed after the script name, and $# is how many words there were.",
    "A form with a blank: the script is the form, the argument fills the blank.",
    "A script that only works on one hard-coded file has to be copied and edited for every new one.",
    ["$1 | first argument", "$# | number of arguments", "[ -f path ] | true when path is a regular file", "exit | ends the script with a status"],
    "flowchart TB\n  start --> n{\"$# is 0?\"}\n  n -- yes --> usage[\"usage, exit 2\"]\n  n -- no --> f{\"-f $1\"}\n  f -- yes --> found\n  f -- no --> missing[\"exit 1\"]",
    ["argument | what to act on | one script per file", "test | a yes or no question | acting on nothing", "exit status | the answer for other programs | callers cannot react"],
    ["[: missing ] | no space before the bracket | [ -f \"$1\" ] with spaces", "Always says missing | the path is relative | give the full path",
     "Nothing happens | the script was only written | run it with bash"],
    "Print usage to standard error (>&2) so it never lands in a file that expects results.",
    (see("test", "Ask a question", "Test for a file and read the status.", ["test -f /etc/shop/shop.conf; echo $?"], how="0 means yes."),
     task("write", "Write the script", "Create /root/filecheck.sh: usage and exit 2 without arguments, otherwise found or missing (exit 1).",
          has_text(_FC, r"\$#", r"-f ", r"exit 2", r"exit 1", why="The script needs the argument count check, the -f test and both exit codes."),
          _write(_FC, *_FC_LINES), ["Start with #!/bin/bash.", "if [ $# -eq 0 ]; then ... fi", "Then if [ -f \"$1\" ]; then ... else ... fi"]),
     task("run", "Try both answers", "Save the output for /etc/shop/shop.conf in /root/found.txt; for /etc/shop/old.conf save output and status in /root/missing.txt.",
          after(_checked, (r"bash\s+(?:/root/)?filecheck\.sh", "your script")),
          ["bash /root/filecheck.sh /etc/shop/shop.conf > /root/found.txt",
           "bash /root/filecheck.sh /etc/shop/old.conf > /root/missing.txt; echo $? >> /root/missing.txt"],
          ["echo $? >> file appends the status."]),
     task("usage", "Forget the argument", "Run it with no argument and save the exit status to /root/usage.txt.",
          after(has_text("/root/usage.txt", r"^2$", why="/root/usage.txt should hold the status of a run without arguments."),
                (r"bash\s+(?:/root/)?filecheck\.sh", "your script")),
          ["bash /root/filecheck.sh; echo $? > /root/usage.txt"], ["Separate the two commands with ;"])),
    ("Inside a script run as 'bash x.sh a b', what is $#?",
     ["a", "2", "b", "0"], 1, "It counts the arguments."),
    setup=files({"/etc/shop/shop.conf": "port=8080\n"}))


# =========================================================================== intermediate 1: loop over logs
_SUM = "/root/summary.sh"
_ERRORS = "/root/errors-by-service.txt"


def _logs(env):
    files({"/var/log/shop/api.log": "INFO start\nERROR timeout\nINFO done\n",
           "/var/log/shop/db.log": "ERROR lock\nERROR lock\nWARN slow\nERROR disk\n",
           "/var/log/shop/web.log": "INFO start\nINFO done\n"})(env)


def _summarised(env):
    return sorted(_lines(env, _ERRORS)) == ["api 1", "db 3", "web 0"], f"{_ERRORS} should hold one 'service count' line per log."


SUMMARY = lesson(
    "shell-summarise-many-logs", "Shell scripting", "intermediate", "One report from many log files",
    "Loop over every log, count its errors and rank the services.",
    "A glob such as *.log stands for every matching file, so the loop keeps working when a new log appears.",
    "A teacher marking every paper in the pile, however many there are.",
    "Hand counting stops being possible at the third server.",
    ["glob | a pattern that expands to file names", "basename | the file name without its path and suffix", "grep -c | count matching lines",
     "sort -k2 -nr | order by the second column, largest first"],
    "flowchart LR\n  glob[\"/var/log/shop/*.log\"] --> loop[\"for f\"] --> count[\"grep -c ERROR\"] --> report[\"name count\"] --> sort",
    ["glob | finds the files | a new service is missed", "substitution | holds each count | nothing to print", "sort | ranks | reading every line"],
    ["Loop runs once with a * in the name | no file matched | check the directory", "Count is empty | the variable was not quoted or set | echo it inside the loop",
     "Wrong order | text sort used | add -n"],
    "Put the report script in version control; the next incident asks the same question.",
    (see("loop", "See what the loop visits", "Print the service name of each log.", ["for f in /var/log/shop/*.log; do basename $f .log; done"],
         how="Three services."),
     task("write", "Write the summary script", "Create /root/summary.sh that prints 'service count' of ERROR lines for every log.",
          has_text(_SUM, r"for \w+ in /var/log/shop/\*\.log", r"grep -c", why="Loop over /var/log/shop/*.log and count with grep -c."),
          _write(_SUM, "#!/bin/bash", "for f in /var/log/shop/*.log; do", '  name=$(basename "$f" .log)',
                 '  count=$(grep -c ERROR "$f")', '  echo "$name $count"', "done"),
          ["name=$(basename \"$f\" .log)", "count=$(grep -c ERROR \"$f\")"]),
     task("run", "Run it", f"Save its output to {_ERRORS}.", after(_summarised, (r"bash\s+(?:/root/)?summary\.sh", "your script")),
          [f"bash /root/summary.sh > {_ERRORS}"], ["> saves the output."]),
     task("worst", "Name the worst", "Write the line with the most errors to /root/worst.txt.",
          after(has_text("/root/worst.txt", r"^db 3$", why="/root/worst.txt should hold the top line."), (r"sort\b", "sort on the report")),
          [f"sort -k2 -nr {_ERRORS} | head -1 > /root/worst.txt"], ["sort -k2 -nr, then head -1."])),
    ("Why loop over *.log instead of naming the three files?",
     ["It is faster", "New logs are included without editing the script", "grep requires it", "It sorts them"], 1,
     "The pattern is expanded every time it runs."),
    setup=_logs)


# =========================================================================== intermediate 2: functions
_PRE = "/root/preflight.sh"


def _preflight_failed(env):
    out = _lines(env, "/root/preflight.txt")
    if "MISSING /srv/app/cache" not in out or "OK /srv/app/logs" not in out:
        return False, "/root/preflight.txt should hold one OK or MISSING line per directory."
    return _lines(env, "/root/preflight.status") == ["1"], "/root/preflight.status should hold the number of missing directories."


def _preflight_ok(env):
    if not env.state.is_dir("/srv/app/cache"):
        return False, "/srv/app/cache does not exist yet."
    return _lines(env, "/root/preflight.status") == ["0"], "Run the check again and save its status."


FUNCTIONS = lesson(
    "shell-functions-and-return-codes", "Shell scripting", "intermediate", "A preflight check built from a function",
    "Write a function that answers for one directory and let the script's status count the failures.",
    "A function is a named group of commands. return sets its status, so it can be used with && and ||.",
    "A checklist item you can tick for every room.",
    "Deployments that check their prerequisites fail early with a clear message instead of halfway through.",
    ["function | name() { commands }", "return | ends the function with a status", "|| | run this when the left side fails", "$((a+1)) | arithmetic"],
    "flowchart LR\n  loop --> check[\"check dir\"] -->|return 0| ok[\"OK\"]\n  check -->|return 1| miss[\"MISSING, count+1\"]\n  miss --> exit[\"exit count\"]",
    ["function | one test, many uses | copied code drifts", "return code | reports failure | callers cannot tell", "exit count | stops the pipeline | a deploy continues"],
    ["Function prints nothing | it was defined, not called | call check DIR", "Status always 0 | the last command succeeded | exit with your counter",
     "Count stays 0 | the arithmetic syntax | missing=$((missing+1))"],
    "CI systems stop on a non-zero status, so the script becomes a gate without extra configuration.",
    (see("look", "What is there?", "List the application's directories.", ["ls /srv/app"], how="One expected directory is absent."),
     task("write", "Write the check", "Create /root/preflight.sh with a function check that prints OK or MISSING, and exit with the number missing.",
          has_text(_PRE, r"check\(\)", r"return 1", r"exit \$missing", why="Define check(), return 1 for a missing directory and exit $missing."),
          _write(_PRE, "#!/bin/bash", "check() {", '  if [ -d "$1" ]; then', '    echo "OK $1"', "  else", '    echo "MISSING $1"',
                 "    return 1", "  fi", "}", "missing=0", "for d in /srv/app/logs /srv/app/data /srv/app/cache; do",
                 '  check "$d" || missing=$((missing+1))', "done", "exit $missing"),
          ["check() { ... }", "check \"$d\" || missing=$((missing+1))"]),
     task("run", "Run the gate", "Save the output to /root/preflight.txt and the status to /root/preflight.status.",
          after(_preflight_failed, (r"bash\s+(?:/root/)?preflight\.sh", "your script")),
          ["bash /root/preflight.sh > /root/preflight.txt; echo $? > /root/preflight.status"], ["$? is the script's status."]),
     task("fix", "Fix and re-run", "Create the missing directory and run the check again until the status is 0.",
          after(_preflight_ok, (r"bash\s+(?:/root/)?preflight\.sh", "your script")),
          ["mkdir /srv/app/cache", "bash /root/preflight.sh; echo $? > /root/preflight.status"], ["mkdir, then run it again."])),
    ("What does 'return 1' do inside a function?",
     ["Ends the whole script", "Ends the function with a failure status", "Prints 1", "Repeats the function"], 1,
     "exit would end the script; return only leaves the function."),
    setup=_tree(("/srv/app/logs", "/srv/app/data"), {}))


# =========================================================================== advanced 1: safe cleanup
_CLEAN = "/root/clean.sh"
_BUILDS = "/var/tmp/builds"


def _dry(env):
    out = _lines(env, "/root/plan.txt")
    if sorted(out) != [f"would remove {_BUILDS}/a.tmp", f"would remove {_BUILDS}/b.tmp"]:
        return False, "/root/plan.txt should list the two temporary files as 'would remove PATH'."
    return all(_exists(env, f"{_BUILDS}/{name}") for name in ("a.tmp", "b.tmp", "keep.conf")), "A dry run deletes nothing."


def _cleaned(env):
    if any(_exists(env, f"{_BUILDS}/{name}") for name in ("a.tmp", "b.tmp")):
        return False, "The temporary files are still there."
    if not _exists(env, f"{_BUILDS}/keep.conf"):
        return False, "keep.conf must survive. Reset the lesson and check your pattern."
    return len([line for line in _lines(env, "/root/done.txt") if line.startswith("removed ")]) == 2, \
        "Save the script's 'removed' lines in /root/done.txt."


CLEANUP = lesson(
    "shell-dry-run-before-delete", "Shell scripting", "advanced", "A cleanup script that shows its plan first",
    "Make deleting the exception: the script only lists until it is given --delete.",
    "A dry run does everything except the dangerous step and prints what it would have done.",
    "Measuring twice before cutting.",
    "A wrong variable in a delete command can remove far more than you meant, with no undo.",
    ["dry run | show, do not change", "flag | an argument such as --delete", "glob guard | skip when nothing matched", "[ -f ] | only act on real files"],
    "flowchart LR\n  files[\"*.tmp\"] --> q{\"--delete?\"}\n  q -- no --> plan[\"would remove\"]\n  q -- yes --> rm[\"rm and report\"]",
    ["default | the safe behaviour | a mistyped run deletes", "explicit flag | states intent | surprises", "report | a record | nobody knows what went"],
    ["Prints nothing | the pattern matches no file | check the directory", "Deletes on a plain run | the condition is inverted | test the dry run first",
     "rm: cannot remove '*.tmp' | the glob matched nothing | guard with [ -f \"$f\" ]"],
    "Keep the dry run output with the change record and compare it with what was actually removed.",
    (see("look", "What is in the directory?", "List it.", [f"ls {_BUILDS}"], how="One file must be kept."),
     task("write", "Write the script", "Create /root/clean.sh: for each *.tmp there, print 'would remove PATH', or remove it and print 'removed PATH' when given --delete.",
          has_text(_CLEAN, r"--delete", r"would remove", r"removed", r"\*\.tmp", why="The script needs the *.tmp loop, the --delete test and both messages."),
          _write(_CLEAN, "#!/bin/bash", f"for f in {_BUILDS}/*.tmp; do", '  [ -f "$f" ] || continue', '  if [ "$1" = "--delete" ]; then',
                 '    rm "$f"', '    echo "removed $f"', "  else", '    echo "would remove $f"', "  fi", "done"),
          ["[ \"$1\" = \"--delete\" ]", "Guard with [ -f \"$f\" ] || continue"]),
     task("plan", "Dry run", "Run it without arguments and save the plan to /root/plan.txt.", after(_dry, (r"bash\s+(?:/root/)?clean\.sh", "your script")),
          ["bash /root/clean.sh > /root/plan.txt"], ["No argument means dry run."]),
     task("delete", "Delete for real", "After reading the plan, run it with --delete and save the report to /root/done.txt.",
          after(_cleaned, (r"bash\s+(?:/root/)?clean\.sh\s+--delete", "your script with --delete")),
          ["bash /root/clean.sh --delete > /root/done.txt"], ["Add --delete."])),
    ("Why should deleting require a flag?",
     ["It runs faster", "So running it without thought changes nothing", "rm needs it", "To save disk"], 1,
     "The safe action should be the default."),
    setup=_tree((), {f"{_BUILDS}/a.tmp": "x\n", f"{_BUILDS}/b.tmp": "y\n", f"{_BUILDS}/keep.conf": "keep=1\n"}))


# =========================================================================== advanced 2: false success
_PUB = "/opt/tools/publish.sh"
_PAGE = "<h1>Shop v2</h1>\n"


def _fails_honestly(env):
    if _lines(env, "/root/status.txt") != ["1"]:
        return False, "/root/status.txt should show the failed run's status, which must be 1."
    out = _lines(env, "/root/fail.txt")
    return bool(out) and "published" not in out, "A failed copy must not print 'published'."


def _published(env):
    return content_of(env, "/srv/www/index.html") == _PAGE, "The site does not have the new page."


FALSE_SUCCESS = lesson(
    "shell-script-reports-false-success", "Shell scripting", "advanced", "The script says published, but nothing was",
    "Reproduce a script that hides a failure, make it stop on the error and prove both paths.",
    "A script's status is that of its last command. An error in the middle is forgotten unless you act on it.",
    "A courier who says delivered because he finished his round, not because you got the parcel.",
    "Pipelines believe the exit status: a hidden failure ships as success.",
    ["exit status | that of the last command run", "cmd || exit 1 | stop when cmd fails", "reproduce | make the bug happen on purpose",
     "both paths | test success and failure"],
    "flowchart LR\n  cp[\"cp fails\"] --> echo[\"echo published\"] --> zero[\"status 0\"]\n  cp2[\"cp || exit 1\"] --> one[\"status 1\"]",
    ["error handling | stops at the failure | false success", "status | tells the caller | broken release", "failure test | proves the fix | hope"],
    ["Success message after an error line | errors are ignored | || exit 1", "Status 0 despite failure | last command succeeded | exit early",
     "Works by hand, fails in CI | missing argument | check $# first"],
    "set -e catches many of these, but an explicit check on the step that matters is clearest to the next reader.",
    (see("read", "Read the script", "Print it before running it.", [f"cat {_PUB}"], how="What happens if cp fails?"),
     see("repro", "Reproduce", "Publish a file that does not exist and read the status.", [f"bash {_PUB} /srv/site/missing.html; echo $?"],
         how="An error, then published, then 0."),
     task("fix", "Stop on failure", "Change the copy line so the script exits 1 when the copy fails.",
          has_text(_PUB, r"^cp .*\|\|\s*exit 1", why="The cp line should end with || exit 1."),
          [f"sed -i '/^cp /s/$/ || exit 1/' {_PUB}"], ["Add || exit 1 to the cp line.", "sed can append to a line that starts with cp."]),
     task("prove", "Prove the failure path", "Run it on the missing file again, saving output to /root/fail.txt and the status to /root/status.txt.",
          after(_fails_honestly, (r"bash\s+/opt/tools/publish\.sh", "the publish script")),
          [f"bash {_PUB} /srv/site/missing.html > /root/fail.txt; echo $? > /root/status.txt"], ["echo $? > file, after a ;"]),
     task("real", "Publish for real", "Publish /srv/site/index.html.", after(_published, (r"bash\s+/opt/tools/publish\.sh\s+/srv/site/index\.html", "the publish script")),
          [f"bash {_PUB} /srv/site/index.html"], ["Give the real file as the argument."])),
    ("Why did the old script exit 0?",
     ["cp always succeeds", "Its last command, echo, succeeded", "bash ignores cp", "The file existed"], 1,
     "Only the last command's status is returned."),
    setup=_tree(("/srv/www",), {
        _PUB: '#!/bin/bash\nsrc=$1\ndest=/srv/www/index.html\necho "publishing $src"\ncp "$src" "$dest"\necho "published"\n',
        "/srv/site/index.html": _PAGE}))


# =========================================================================== production 1: health check
_HEALTH = "/root/health.sh"
_UNITS = "/etc/healthcheck.units"


def _detected(env):
    out = _lines(env, "/root/health.txt")
    if "FAIL crond" not in out or "OK sshd" not in out:
        return False, "/root/health.txt should show crond failing and sshd fine."
    if _lines(env, "/root/health.status") != ["1"]:
        return False, "/root/health.status should be 1 while something is down."
    return "crond is down" in (content_of(env, "/var/log/messages") or ""), "The failure should be logged with logger."


def _recovered(env):
    if env.state.services["crond"].active != "active":
        return False, "crond is still not running."
    return _lines(env, "/root/health.status") == ["0"], "Run the health check again and save its status."


HEALTH = lesson(
    "shell-service-health-check", "Shell scripting", "production", "A health check that reads its list from a file",
    "Check every listed service, log failures, exit non-zero and confirm recovery.",
    "The script holds the logic; a separate file holds what to check. Adding a service needs no code change.",
    "A night guard with a list of doors: the list changes, the round does not.",
    "Monitoring, cron and load balancers all act on the status a health check returns.",
    ["while read | one line of a file at a time", "is-active | status 0 when a unit runs", "logger | write to the system log", "exit 1 | tell the caller something is wrong"],
    "flowchart LR\n  list[\"healthcheck.units\"] --> loop[\"while read unit\"] --> active{\"is-active?\"}\n  active -- no --> log[\"logger, fail=1\"]\n  active -- yes --> ok[\"OK\"]\n  log --> exit[\"exit $fail\"]",
    ["list file | what to check | editing code to add a service", "log line | history | no trace after recovery", "status | the alert | silent outage"],
    ["Loop checks nothing | the file is not fed to the loop | done < FILE", "Always healthy | the status is overwritten | set fail=1 and exit $fail",
     "Flapping alerts | the service restarts | read its journal"],
    "Test a health check by breaking something on purpose in a safe place; an untested check is a guess.",
    (see("list", "Read the list", "See what must be running.", [f"cat {_UNITS}"], how="One unit per line."),
     task("write", "Write the check", "Create /root/health.sh: print OK or FAIL per listed unit, log failures with tag healthcheck, exit 1 if any failed.",
          has_text(_HEALTH, r"while read", r"is-active", r"logger -t healthcheck", r"exit \$fail",
                   why="Use while read, systemctl is-active, logger -t healthcheck and exit $fail."),
          _write(_HEALTH, "#!/bin/bash", "fail=0", "while read unit; do", '  if systemctl is-active --quiet "$unit"; then', '    echo "OK $unit"',
                 "  else", '    echo "FAIL $unit"', '    logger -t healthcheck "$unit is down"', "    fail=1", "  fi", f"done < {_UNITS}", "exit $fail"),
          ["while read unit; do ... done < FILE", "systemctl is-active --quiet \"$unit\""]),
     task("detect", "Make it catch an outage", "Stop crond on purpose, run the check, save output to /root/health.txt and status to /root/health.status.",
          after(_detected, (r"bash\s+(?:/root/)?health\.sh", "your health check")),
          ["systemctl stop crond", "bash /root/health.sh > /root/health.txt; echo $? > /root/health.status"], ["systemctl stop crond first."]),
     task("repair", "Restore and confirm", "Start crond and run the check again, saving the status.",
          after(_recovered, (r"bash\s+(?:/root/)?health\.sh", "your health check")),
          ["systemctl start crond", "bash /root/health.sh; echo $? > /root/health.status"], ["Status 0 means healthy."])),
    ("Why exit non-zero when a service is down?",
     ["To restart it", "So cron, CI or monitoring can act on the result", "To clear the log", "It is required by bash"], 1,
     "The status is what machines read."),
    setup=files({_UNITS: "sshd\ncrond\nchronyd\n"}))


# =========================================================================== production 2: rotation
_ROT = "/root/rotate.sh"
_DEST = "/var/backups/web"
_OLD = ("web-2026-12-26.tgz", "web-2026-12-27.tgz", "web-2026-12-28.tgz", "web-2026-12-29.tgz")


def _backed_up(env):
    text = content_of(env, f"{_DEST}/web-2026-12-30.tgz")
    return bool(text) and "/srv/web/index.html" in text, "There is no archive of /srv/web dated 2026-12-30."


def _rotated(env):
    present = sorted(name for name in (*_OLD, "web-2026-12-30.tgz") if _exists(env, f"{_DEST}/{name}"))
    return present == ["web-2026-12-28.tgz", "web-2026-12-29.tgz", "web-2026-12-30.tgz"], "Exactly the three newest archives should remain."


ROTATION = lesson(
    "shell-backup-with-rotation", "Shell scripting", "production", "Back up, verify, then delete the old ones",
    "Create a dated archive, check it can be read and only then keep the newest three.",
    "Rotation removes old backups so the disk does not fill. It must never run when the new backup failed.",
    "Throwing away last week's milk only after today's delivery has arrived.",
    "Backups either fill the disk or, rotated carelessly, delete the only good copy.",
    ["archive | many files in one", "tar -t | list an archive to check it", "retention | how many copies to keep", "dated name | sorts in time order"],
    "flowchart LR\n  src[\"/srv/web\"] --> tar[\"web-DATE.tgz\"] --> verify[\"tar -tzf\"] --> prune[\"keep newest 3\"]",
    ["dated name | orders copies | overwriting the last one", "verify | proves it opens | trusting a broken file", "prune after | protects good copies | nothing left"],
    ["Archive missing | tar failed | stop before pruning", "Too many removed | wrong sort order | print the list before deleting",
     "Disk still fills | pruning never runs | check the script's status"],
    "Keep a copy off the machine as well, and restore from it now and then.",
    (see("list", "What is there now?", "List the existing archives.", [f"ls {_DEST}"], how="Four dated copies."),
     task("write", "Write the script", "Create /root/rotate.sh DATE: archive /srv/web, verify it (exit 1 if it fails), then remove all but the newest three.",
          has_text(_ROT, r"tar -czf", r"tar -tzf", r"exit 1", r"sort -r", why="Archive, verify with tar -tzf, exit 1 on failure, then prune by reverse order."),
          _write(_ROT, "#!/bin/bash", f"dir={_DEST}", "new=$dir/web-$1.tgz", "tar -czf $new /srv/web || exit 1",
                 "tar -tzf $new > /dev/null || exit 1", "ls $dir | sort -r | sed -n 4,100p | while read old; do", '  rm "$dir/$old"',
                 '  echo "removed $old"', "done"),
          ["The date is $1.", "ls | sort -r lists newest first; sed -n 4,100p keeps the fourth onwards."]),
     task("run", "Run tonight's backup", "Run it for 2026-12-30.",
          after(both(_backed_up, _rotated), (r"bash\s+(?:/root/)?rotate\.sh\s+2026-12-30", "your script with the date")),
          ["bash /root/rotate.sh 2026-12-30"], ["The date is the argument."]),
     task("verify", "Record the evidence", "Save the new archive's file list to /root/contents.txt.",
          after(has_text("/root/contents.txt", r"/srv/web/index\.html", why="/root/contents.txt should list what the archive holds."),
                (r"tar\s+-tzf\s+\S*web-2026-12-30\.tgz", "tar -tzf on the new archive")),
          [f"tar -tzf {_DEST}/web-2026-12-30.tgz > /root/contents.txt"], ["tar -tzf ARCHIVE > FILE"])),
    ("When is it safe to delete old backups?",
     ["Before making the new one", "After the new one is made and verified", "Never", "While it is being written"], 1,
     "Never reduce your good copies before you have the next one."),
    setup=_tree((), {"/srv/web/index.html": "<h1>web</h1>\n", **{f"{_DEST}/{name}": "TARSIM1\n{}" for name in _OLD}}))


LESSONS = (QUOTING, ARGUMENTS, SUMMARY, FUNCTIONS, CLEANUP, FALSE_SUCCESS, HEALTH, ROTATION)
ANSWER_ONLY = (
    ("shell-variables-and-quoting", "count", ["echo rows=4 > /root/rows.txt"]),
    ("shell-arguments-and-tests", "usage", ["echo 2 > /root/usage.txt"]),
    ("shell-summarise-many-logs", "run", ["echo 'api 1' > /root/errors-by-service.txt", "echo 'db 3' >> /root/errors-by-service.txt",
                                          "echo 'web 0' >> /root/errors-by-service.txt"]),
    ("shell-summarise-many-logs", "worst", ["echo 'db 3' > /root/worst.txt"]),
    ("shell-service-health-check", "repair", ["echo 0 > /root/health.status"]),
)
