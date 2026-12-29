"""Bash guides."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "bash-scripting-introduction": Entry(
        explain="""Typing commands works once. A script records them so that the same steps run the same way tomorrow, on another server, or at 3 a.m. with nobody watching.

When you run `./hello.sh`, the kernel reads the first two bytes. `#!` tells it to start the named interpreter and give it the file. `#!/usr/bin/env bash` finds `bash` on the `PATH`; `#!/bin/sh` asks for a POSIX shell, which on Debian and Ubuntu is `dash` and lacks `[[ ]]` and arrays. The file also needs execute permission (`chmod +x`), and the current directory is not searched by default, hence the `./`.

The script runs in a **new process**. Its `cd` and variables disappear when it ends; `source hello.sh` runs the lines in your current shell instead.

Each line is a command with an **exit status**: 0 for success. By default Bash carries on after a failure, which is the first thing that surprises people. Starting scripts with `set -euo pipefail` stops on most failures and on misspelled variables.

Arguments arrive as `$1`, `$2`, with `$#` counting them and `"$@"` standing for all of them. Input can also come from `read`, but scripts that may run unattended should take arguments instead of prompting.

Good habits from the first day: quote every variable expansion, check arguments before acting, try destructive commands with `echo` in front first, and keep the script in version control. When logic becomes complicated, with nested data or many error cases, a language such as Python is the better tool.""",
        diagram="""$ ./hello.sh web01
   kernel reads "#!/usr/bin/env bash" -> starts bash on the file
   new process: $0=./hello.sh  $1=web01  $#=1
   line 1 -> line 2 -> ... -> exit status -> back to your shell ($?)""",
        example="""Write a first script that is already safe: it checks its argument and reports clearly.

Illustrative output (not captured from a live system):

```bash
$ cat hello.sh
#!/usr/bin/env bash
set -euo pipefail
if (( $# != 1 )); then
  echo "usage: $0 HOSTNAME" >&2
  exit 64
fi
host=$1
echo "Checking $host"
if ping -c 1 -W 2 "$host" >/dev/null 2>&1; then
  echo "$host answers"
else
  echo "$host does not answer" >&2
  exit 1
fi
$ ./hello.sh
bash: ./hello.sh: Permission denied
$ chmod +x hello.sh
$ ./hello.sh
usage: ./hello.sh HOSTNAME
$ ./hello.sh localhost
Checking localhost
localhost answers
```

The first error is about the file, not the code. The usage message goes to standard error and uses a non-zero status, so anything calling the script knows it did not run. The `-W` timeout option shown is the Linux `ping` one.""",
        commands="""chmod +x hello.sh          # make it executable
./hello.sh web01           # run it; ./ because the current directory is not in PATH
bash -x hello.sh web01     # show each command as it runs
bash -n hello.sh           # check syntax without running
echo $?                    # exit status of the last run
head -1 hello.sh           # confirm the interpreter line""",
        failures=(
            ("Permission denied when running ./script.sh", "ls -l shows no x in the mode", "Add execute permission with chmod +x"),
            ("Command not found when typing the script name", "The directory is not listed in PATH", "Run it with ./ or install it into a directory on PATH"),
            ("bad interpreter: No such file or directory", "Look at the first line and for Windows line endings", "Correct the shebang path and save the file with Unix line endings"),
            ("name: command not found on an assignment line", "The line has spaces around the equals sign", "Write assignments with no spaces around the equals sign"),
        ),
        real="""Small scripts are everywhere in operations: cloud-init user data when a VM boots, CI job steps, container entrypoints, cron jobs and health checks. Because they run unattended, the habits above decide whether a failure is noticed. Teams keep scripts in Git, have them reviewed, and run ShellCheck in CI. Once a script must make many servers match a desired state, Ansible or another configuration tool is the better fit, since it can be rerun safely and reports what changed. Never store passwords in a script; read them from a secret manager or a protected environment file at run time.""",
        quiz=(
            ("What does the first line starting #! do?", "It names the interpreter that runs the file", ("It is a comment with no effect at all", "It makes the file executable", "It sets the working directory"), "The kernel reads it when the file is executed."),
            ("Why does a cd inside a script not change your terminal's directory?", "The script runs in a separate child process", ("cd is disabled inside scripts", "The terminal ignores relative paths", "Scripts always run in /tmp"), "source would run it in the current shell."),
            ("By default, what does Bash do when a line in a script fails?", "It continues with the next line", ("It stops immediately", "It retries the line once", "It reboots the shell"), "set -e changes this behaviour."),
        ),
    ),
    "bash-shell-scripting-fundamentals": Entry(
        explain="""The fundamentals fit one model: the shell builds a list of words, finds a program, connects three streams to it and reads back a number.

**Finding the program.** A name is looked up as an alias (interactive shells), keyword, function, builtin, then an executable on `PATH`. `type -a name` shows which wins. Builtins such as `cd` must be inside the shell, because a separate process could not change the shell's own directory.

**Streams.** Every process starts with standard input (0), standard output (1) and standard error (2). Redirection points them at files; a pipe connects one process's output to the next one's input, with both running at once. Redirections apply left to right, so `>file 2>&1` sends both to the file while `2>&1 >file` does not.

**Command substitution.** `$(command)` inserts the output, with trailing newlines removed. Quote it unless you want it split into words.

**Exit status.** The only machine-readable verdict. Pipelines report the last command unless `pipefail` is set.

**Environment.** Exported variables are copied to children. A login shell, an interactive non-login shell and a script read different startup files, which is why an alias or `PATH` entry from your terminal may not exist in a script or cron job.

The portability choice matters: POSIX `sh` runs almost everywhere, including minimal container images, but offers no arrays or `[[ ]]`. Bash is richer but may be absent on Alpine images or old on macOS. Pick one, state it in the shebang and test with that shell.

Keep scripts readable: comments that say why, one task per function, meaningful names.""",
        diagram="""                stdin(0)                    stdout(1)
 file / keyboard ------> [ command A ] --|pipe|--> [ command B ] ------> file
                              |                          |
                           stderr(2) ----------------> terminal or 2>log
 status of A, B -> PIPESTATUS ; $? = last (or first failure with pipefail)""",
        example="""Capture disk usage into a report and keep errors separate.

Illustrative output (not captured from a live system):

```bash
$ type -a echo
echo is a shell builtin
echo is /usr/bin/echo
$ used=$(df -P / | awk 'NR==2 {print $5}')
$ echo "root filesystem at ${used}"
root filesystem at 41%
$ ls /etc/hosts /nope > out.txt 2> err.txt; echo "rc=$?"
rc=2
$ cat out.txt
/etc/hosts
$ cat err.txt
ls: cannot access '/nope': No such file or directory
```

One command produced both a result and an error, each in its own file, and a non-zero status because part of the request failed. A script that only checked whether `out.txt` had content would have missed that. `df -P` requests the portable single-line format; without it a long device name can wrap onto two lines and break the field numbering. The exact `ls` wording and status shown are those of GNU coreutils.""",
        commands="""type -a python3                 # every match on the path, in order
echo "$PATH" | tr ':' '\\n'       # the search path, one directory per line
command > all.log 2>&1          # both streams to a file
printf '%s\\n' "$(date +%F)"     # command substitution, quoted
env | grep '^APP_'              # exported variables a child will see
help export                     # documentation for a builtin""",
        failures=(
            ("A script cannot find a command that works in the terminal", "Print PATH inside the script and compare", "Set PATH in the script or call the program by its full path"),
            ("An alias from the terminal does not work in a script", "Aliases are not expanded in non-interactive shells by default", "Write a function in the script instead of relying on an alias"),
            ("Error messages still appear on screen after redirecting output", "Only standard output was redirected", "Redirect standard error as well with 2> or 2>&1 after the file"),
            ("Syntax error on arrays inside a minimal container", "The image has only a POSIX sh", "Install bash in the image or rewrite the script for POSIX sh"),
        ),
        real="""These basics decide how scripts behave in the systems around them. systemd and cron start commands with a small environment and no profile files, so explicit paths and variables are required. Container images often ship only `sh`, and Kubernetes `exec` probes receive arguments directly with no shell unless you call one. CI systems collect standard output and error as the job log and judge the step by exit status. Keeping scripts consistent across a team is done with a style guide (Google publishes one), ShellCheck and `shfmt` in CI, and review.""",
        quiz=(
            ("Why is cd a shell builtin rather than a program?", "A child process cannot change the parent shell's directory", ("Programs are not allowed to read directories", "It would be too slow as a file", "It needs root privileges"), "The working directory belongs to each process."),
            ("Which redirection sends both output and errors to all.log?", "> all.log 2>&1", ("2>&1 > all.log", "> all.log 1>&2", "< all.log 2>&1"), "Order matters: redirect stdout first."),
            ("What does $(date +%F) do?", "Runs date and inserts its output into the line", ("Defines a variable named date", "Runs date in the background", "Tests whether date succeeded"), "This is command substitution."),
        ),
    ),
    "bash-variables-conditionals-loops": Entry(
        explain="""Variables, tests and loops are where a list of commands becomes a program. Each has one behaviour that explains most bugs.

**Variables are strings.** Arithmetic happens only in an arithmetic context, `$(( ))` or `(( ))`, and only on integers; use `awk` or `bc` for decimals. A leading zero means octal there, so `$((08 + 1))` is an error: force base ten with `$((10#$month + 1))`, a real trap with dates.

**Conditions are commands.** `if` looks at the exit status. That means you can test the thing itself, `if systemctl is-active -q nginx; then`, without capturing and comparing text. `[[ ]]` compares strings and patterns; the right side of `==` is a pattern unless quoted.

**Loops iterate over words.** What the list contains is decided by expansion before the first iteration. Use arrays and globs for lists, `while read` for lines.

**Arithmetic and `set -e` interact.** `((count++))` returns status 1 when the old value was 0, because the expression evaluated to zero, and under `set -e` the script exits. `count=$((count + 1))` has no such surprise.

Control flow that waits for something needs a limit. A loop `until curl ...; do sleep 5; done` hangs forever if the service never comes up; count attempts or use `SECONDS` as a deadline and fail with a message.

For configuration values, prefer defaults that are safe: `env=${DEPLOY_ENV:-staging}` is reasonable, defaulting to production is not.""",
        diagram="""list (array / glob / lines)
   for item -> if test(item) -> then action
                 |               else skip (continue)
   waiting:  attempt 1..N -> success? break : sleep and retry -> give up (exit 1)""",
        example="""Wait for a service to become healthy after a deployment, but never forever.

Illustrative output (not captured from a live system):

```bash
$ cat wait_healthy.sh
#!/usr/bin/env bash
set -euo pipefail
url=${1:?usage: wait_healthy.sh URL}
deadline=$((SECONDS + ${TIMEOUT:-60}))
attempt=0
until curl -fsS --max-time 3 "$url" >/dev/null 2>&1; do
  attempt=$((attempt + 1))
  if (( SECONDS >= deadline )); then
    echo "gave up after $attempt attempts" >&2
    exit 1
  fi
  sleep 5
done
echo "healthy after $attempt failed attempts"
$ ./wait_healthy.sh http://localhost:8080/healthz
healthy after 2 failed attempts
$ TIMEOUT=10 ./wait_healthy.sh http://localhost:9/healthz
gave up after 3 attempts
```

`curl -f` makes HTTP error statuses count as failures; without it a 500 page would be "healthy". `--max-time` stops one slow request from consuming the whole deadline. The attempt counter uses plain assignment rather than `((attempt++))`, which would have ended the script on the first pass.""",
        commands="""declare -p var                      # show value and type
echo $(( (used * 100) / total ))    # integer percentage: multiply first
echo $((10#$(date +%m) + 1))         # force base ten on 08 and 09
if systemctl is-active -q sshd; then echo up; fi     # test with the command itself
case $1 in start|stop) echo ok ;; *) echo usage ;; esac
for i in {1..3}; do echo "try $i"; done              # fixed number of attempts""",
        failures=(
            ("A script with set -e exits at a counter increment", "The increment form returns status 1 when the value was zero", "Increment with an assignment using arithmetic expansion"),
            ("value too great for base on a date calculation", "The number has a leading zero such as 08", "Prefix the value with 10# to force base ten"),
            ("A wait loop hangs a deployment indefinitely", "The loop has no attempt limit or deadline", "Add a deadline and exit with an error when it passes"),
            ("A percentage calculation always prints zero", "Integer division happened before multiplication", "Multiply by 100 before dividing"),
        ),
        real="""Deployment pipelines use exactly this shape: act, then poll until healthy or give up, then either continue or roll back. Kubernetes (`kubectl rollout status --timeout`), Ansible (`until`, `retries`, `delay`) and Terraform provisioners offer it built in, and using the built-in version gives better reporting than a hand-written loop. Where a script is the right tool, make the timeout configurable, log each attempt sparingly and return a distinct code for "gave up". Retries across a large fleet need jitter so thousands of clients do not hit a recovering service at the same moment.""",
        quiz=(
            ("Why can ((n++)) end a script that uses set -e?", "It returns a failure status when n was zero", ("It is a syntax error in Bash", "It overflows on the first use", "It runs in a subshell"), "The status reflects the expression's value."),
            ("What does curl -f change in a health check?", "HTTP error responses give a non-zero exit status", ("It follows redirects to the final page", "It forces a new connection", "It prints the response headers"), "Without it a 500 response counts as success."),
            ("Why should a wait loop have a deadline?", "So a service that never starts causes a clear failure", ("So sleep uses less CPU", "So the URL is cached", "So variables are reset"), "Unbounded waits hang automation."),
        ),
    ),
    "bash-robust-production-scripts": Entry(
        explain="""A robust script assumes that every step can fail, that it can be interrupted and that someone will run it twice.

**Fail early, but understand the net.** `set -euo pipefail` stops on most errors. It does not apply inside conditions, and `local x=$(cmd)` hides a failure. Check critical commands explicitly and say what went wrong.

**Validate, then act.** Check arguments, required programs (`command -v`), permissions and free space before the first change, so failures happen while nothing has moved.

**Undo on the way out.** A `trap ... EXIT` handles errors and interrupts in one place. Set the trap only after the thing to clean up exists, and make the cleanup itself tolerate partial state.

**Change atomically.** Build in a temporary location and switch with one rename or symlink swap. For releases, a `current` symlink pointing at a versioned directory gives an immediate rollback.

**Serialise.** `flock` prevents two runs interleaving.

**Bound everything.** Network calls get timeouts, loops get limits, retries are for idempotent operations only and use growing delays.

**Be observable.** Timestamped messages on standard error, a clear final line, a documented exit code and a success marker that monitoring can age.

**Least privilege.** Run as a dedicated user; grant specific `sudo` commands rather than running the whole script as root. Keep secrets out of arguments, traces and the repository.

The trade-off is size: each safeguard adds lines. Scale them to what the script can damage, and when the safeguards outgrow the logic, move to a tool that provides them, such as Ansible, a CI pipeline or a real programming language.""",
        diagram="""deploy.sh v42
  flock -> checks (args, tools, space)
  unpack to releases/v42.tmp -> verify -> rename releases/v42
  ln -sfn releases/v42 current -> restart -> health check
        ok   -> log success
        fail -> point current back to v41 -> restart -> exit 1""",
        example="""A deployment with an automatic way back. The interesting part is what happens when the new release is unhealthy.

Illustrative output (not captured from a live system):

```bash
$ cat deploy.sh
#!/usr/bin/env bash
set -euo pipefail
ver=${1:?usage: deploy.sh VERSION}
root=/opt/app
exec 9>/run/lock/app-deploy.lock; flock -n 9 || { echo "deploy in progress" >&2; exit 75; }
[[ -d $root/releases/$ver ]] || { echo "no release $ver" >&2; exit 66; }
prev=$(readlink -f "$root/current")
switch() { ln -sfn "$1" "$root/current.new" && mv -T "$root/current.new" "$root/current" && systemctl restart app; }
if ! { switch "$root/releases/$ver" &&
       curl -fsS --retry 5 --retry-connrefused --max-time 3 http://localhost:8080/healthz >/dev/null; }; then
  echo "unhealthy, rolling back to ${prev##*/}" >&2
  switch "$prev"; exit 1
fi
echo "deployed $ver"
$ sudo ./deploy.sh v42
unhealthy, rolling back to v41
```

`ln` creates the new link beside the old one and `mv -T` renames it into place in one step, so there is never a moment without `current`. The previous target is recorded before any change. `mv -T` is a GNU option.""",
        commands=r"""set -Eeuo pipefail; trap 'echo "failed: line $LINENO" >&2' ERR   # report where
command -v jq >/dev/null || { echo "jq required" >&2; exit 127; }    # dependency check
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT                        # guaranteed cleanup
flock -n /run/lock/job.lock ./job.sh                                 # single instance
timeout 60 ./migrate.sh || echo "status $?"                          # 124 means timed out
shellcheck deploy.sh                                                 # static analysis""",
        failures=(
            ("The cleanup trap removes something that was never created", "A variable used by the trap is empty when an early step fails", "Set the trap immediately after creating the resource it cleans"),
            ("Two scheduled runs overlap and corrupt the output", "The journal shows a second start before the first finished", "Take an exclusive lock with flock at the start"),
            ("A failed release leaves the service pointing at broken files", "The current link targets the new release after an error", "Record the previous target and switch back when the health check fails"),
            ("A variable assignment hides a failed command", "local or export is combined with command substitution", "Declare the variable first and assign it in a separate statement"),
        ),
        real="""Deploy logic like this runs from a CI/CD pipeline with approvals, not from a laptop, and on many hosts it is wrapped by Ansible with `serial` batches behind a load balancer. Container platforms replace the symlink swap with immutable images and rolling updates, which give the same "keep the previous version ready" property. Database migrations need separate thought, since switching code back does not reverse a schema change, so they are made backward compatible. Logs go to the journal and on to central logging; the pipeline records who deployed which version. Rollback paths that are never exercised tend not to work, so teams test them deliberately.""",
        quiz=(
            ("Why switch releases with a rename of a symlink?", "The change happens in one step with no missing state", ("It copies the files faster", "It restarts the service automatically", "It validates the new release"), "Rename is atomic on one filesystem."),
            ("Where should the EXIT trap for a temporary directory be set?", "Right after the directory is created", ("At the very end of the script", "Inside every function", "Before the variables are declared"), "Then every later exit path cleans it."),
            ("Why is switching code back not always a full rollback?", "Data or schema changes made by the new version remain", ("Symlinks cannot point backwards", "systemd refuses to restart twice", "Old releases are deleted by ln"), "Plan migrations to be backward compatible."),
        ),
    ),
}
