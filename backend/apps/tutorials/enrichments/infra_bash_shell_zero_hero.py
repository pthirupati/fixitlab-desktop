"""Bash shell scripting: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "bash-shell-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-shell-syntax-quoting-and-expansion": Entry(
        explain="""The shell does not pass your line to a program as typed. It rewrites it first, and most scripting bugs are a surprise in that rewriting.

Bash reads the line, splits it into words at unquoted spaces and operators, and then expands each word in order: brace expansion, then tilde, parameter and variable, arithmetic and command substitution (left to right), then **word splitting** of the unquoted results, then **filename expansion** (globbing), and finally quote removal. Redirections are set up before the command runs.

The dangerous pair is word splitting and globbing. `rm $file` with `file="old report.txt"` passes two arguments; if the value contains `*` it is matched against the current directory. Double quotes stop both while still expanding variables and `$( )`. Single quotes make everything literal. `"$@"` expands to each script argument as its own word; unquoted `$@` or `"$*"` does not preserve them.

The program receives an argument list, not a command line, so quoting is how you control that list. A glob that matches nothing is left as the literal pattern unless `nullglob` is set. A heredoc with a quoted delimiter (`<<'EOF'`) suppresses expansion; unquoted, it expands, which matters when generating scripts for remote hosts.

Security follows from the same rules. Never build a command as a string and `eval` it from untrusted input. Put arguments in an array, and use `--` to end options so a file named `-rf` is treated as a file.""",
        diagram="""line -> tokens -> brace -> tilde/parameter/arithmetic/command substitution
      -> word splitting (IFS)  -> pathname expansion (globs)  -> quote removal
      -> argv[0] argv[1] argv[2] ...  -> program
      "quoted" results skip splitting and globbing""",
        example="""A cleanup job deletes more than intended. Make the argument list visible with `printf '[%s]\\n'`, which prints each argument on its own line.

Illustrative output (not captured from a live system):

```bash
$ f='q1 report *.txt'
$ printf '[%s]\n' $f
[q1]
[report]
[a.txt]
[b.txt]
$ printf '[%s]\n' "$f"
[q1 report *.txt]
$ printf '[%s]\n' '$HOME' "$((3*4))" file{1..3}
[$HOME]
[12]
[file1]
[file2]
[file3]
```

Unquoted, one value became four arguments, two of them files that happened to be in the directory. With `rm` in place of `printf` those files would be gone. The fix is not to sanitise file names but to quote: `rm -- "$f"`. For a list of options, use an array, `opts=(-a --exclude='*.tmp'); rsync "${opts[@]}" "$src/" "$dst/"`, so each element stays one argument however many spaces it holds.""",
        commands=r"""printf '[%s]\n' "$var"          # see exactly which arguments a command receives
set -x                          # print each line after expansion; set +x to stop
shopt -s nullglob               # unmatched globs expand to nothing
ls -- "$file"                   # -- protects against names starting with a dash
type -a ls                      # alias, function, builtin or file that will run
shellcheck script.sh            # flags unquoted expansions (SC2086)""",
        failures=(
            ("A file with spaces is treated as several files", "Run with bash -x and look at how the arguments were split", "Double-quote the variable expansion so it stays one argument"),
            ("A loop over *.log runs once with the literal pattern", "The directory has no matching file", "Enable nullglob or test that the path exists before using it"),
            ("Variables are expanded locally in a command sent over ssh", "echo the command string before sending it", "Single-quote the remote command or pass a script on standard input"),
            ("A file named with a leading dash is read as an option", "The command reports an invalid option", "Put -- before file arguments or prefix the path with ./"),
        ),
        real="""Quoting defects are the commonest finding in infrastructure script reviews, so teams run ShellCheck in pre-commit and CI and fail the build on warnings. The shell appears in places that do not look like scripts: Dockerfile `RUN` lines, Kubernetes `command` with `sh -c`, CI job steps, Terraform `local-exec`, cron and Ansible's `shell` module. Each has a second layer of quoting, and values such as branch names or ticket titles arriving from outside can become command injection in a pipeline. Pass them as environment variables and quote them, rather than pasting them into the script text. Where logic grows past a screen or handles structured data, move to Python or use `jq` for JSON instead of cutting strings.""",
        quiz=(
            ("Which expansion steps do double quotes prevent?", "Word splitting and filename expansion", ("Variable expansion and arithmetic", "Command substitution and escaping", "Redirection and piping"), "Variables still expand inside double quotes."),
            ("What does \"$@\" give a script?", "Each original argument as its own separate word", ("All arguments joined into one string", "Only the first argument", "The number of arguments"), "Use it to forward arguments faithfully."),
            ("Why is a heredoc delimiter sometimes quoted?", "To write the body literally without expansions", ("To allow the body to span lines", "To send the body to standard error", "To run the body in a subshell"), "<<'EOF' disables expansion."),
        ),
    ),
    _P + "02-variables-arrays-and-parameter-expansion": Entry(
        explain="""A shell variable is a named string in the shell's memory. `export` puts it in the **environment**, which child processes receive as a copy; a child can never change its parent's variables. That is why a script that sets `PATH` does nothing for your terminal unless you `source` it.

Scope is global by default, even inside functions. `local` limits a variable to the function and its callees, and forgetting it is a frequent source of one function silently changing another's counter.

**Parameter expansion** does string work without starting a process: `${v:-default}` uses a fallback, `${v:?message}` aborts if unset or empty, `${v#prefix}` and `${v##prefix}` strip the shortest or longest match from the front, `%` and `%%` from the end, `${v/old/new}` substitutes, `${#v}` is the length. Without the colon (`${v-default}`) only unset, not empty, triggers the fallback.

Indexed arrays hold ordered lists; associative arrays (`declare -A`, Bash 4 and later) map keys to values. Expand with `"${a[@]}"` to keep elements intact; `${#a[@]}` counts them; `${!a[@]}` lists indexes or keys. `mapfile -t` reads lines of a file or command into an array. macOS still ships Bash 3.2, which lacks associative arrays and `mapfile`, so declare which Bash a script needs.

Arrays cannot be exported to child processes. Secrets in environment variables are visible to the process's owner through `/proc/<pid>/environ` and are inherited by every child, so unset them when done, and never pass them as command-line arguments, which appear in `ps`.""",
        diagram="""parent shell:  x=1 (not exported)   export y=2
      |  fork + exec
child process: sees y=2 only ; changes die with the child
function f(): local i  -> private      j=5 -> global (leaks)
source file.sh -> runs in the CURRENT shell, variables remain""",
        example="""A deploy script derives names from an artifact path and checks its inputs, using no external commands.

Illustrative output (not captured from a live system):

```bash
$ path=/srv/releases/orders-api-2.4.1.tar.gz
$ file=${path##*/};            echo "$file"
orders-api-2.4.1.tar.gz
$ base=${file%.tar.gz};        echo "$base"
orders-api-2.4.1
$ echo "name=${base%-*} version=${base##*-}"
name=orders-api version=2.4.1
$ declare -A port=([web]=8080 [api]=9090)
$ for s in "${!port[@]}"; do echo "$s:${port[$s]}"; done | sort
api:9090
web:8080
$ bash -c ': "${DEPLOY_ENV:?set DEPLOY_ENV to staging or prod}"'
bash: line 1: DEPLOY_ENV: set DEPLOY_ENV to staging or prod
```

Choosing `##*/` (longest prefix) removes every directory, while `%-*` (shortest suffix) removes only the version after the last dash, which keeps `orders-api` whole. The `:?` line turns a missing variable into an immediate, readable failure instead of deploying to an empty target.""",
        commands="""declare -p var            # type, attributes and exact value of a variable
env | sort                # what child processes will inherit
: "${TARGET:?TARGET is required}"      # abort early on missing input
mapfile -t hosts < hosts.txt           # one array element per line
echo "${#hosts[@]} ${hosts[0]}"        # count and first element
unset API_TOKEN                        # remove a secret once used""",
        failures=(
            ("bash reports an unbound variable under set -u", "Identify the name in the message and where it should be set", "Provide a default with the dash-colon form or require it with the question-mark form"),
            ("A variable set in a while loop fed by a pipe is empty afterwards", "The loop ran in a subshell created by the pipe", "Feed the loop with process substitution or a redirection instead of a pipe"),
            ("A function overwrites the caller's loop counter", "declare -p before and after calling the function", "Declare the variables inside the function with local"),
            ("declare -A fails with an invalid option", "bash --version shows 3.2", "Run the script with Bash 4 or later, or avoid associative arrays"),
        ),
        real="""Configuration reaches scripts through the environment: CI variables, systemd `EnvironmentFile=`, Kubernetes ConfigMaps and Secrets. A script should state its required variables at the top with `:?` checks, so a misconfigured pipeline fails in the first second rather than halfway through a change. Secrets come from a manager such as Vault or the cloud provider's secret service at runtime, not from the repository; CI masking hides known values in logs but not values you transform, and `set -x` will print them. Across many hosts, differences in Bash versions and in `/bin/sh` (dash on Debian-family systems) break array code, so CI should test with the shell the target really uses.""",
        quiz=(
            ("What is the difference between ${v:-x} and ${v-x}?", "The colon form also uses x when v is set but empty", ("The colon form assigns x to v permanently", "The colon form works only on arrays", "The colon form exits when v is unset"), "Without the colon only unset counts."),
            ("Why is a variable set by a script not visible in your terminal afterwards?", "The script ran in a child process with its own copy", ("Variables expire when a command ends", "The terminal filters new variable names", "Only root can set persistent variables"), "source runs the file in the current shell."),
            ("Which expansion removes the longest matching prefix?", "${v##pattern}", ("${v#pattern}", "${v%pattern}", "${v%%pattern}"), "Two characters mean longest; # is the front."),
        ),
    ),
    _P + "03-conditionals-tests-and-exit-codes": Entry(
        explain="""`if` does not evaluate expressions; it runs a command and looks at its **exit status**. Zero is true, anything else false. `[ ... ]` is itself a command (`test`), which explains its odd syntax: the spaces are required because `[` and `]` are words.

Inside `[ ]`, unquoted empty variables vanish and cause syntax errors. Bash's `[[ ... ]]` is a keyword that avoids word splitting and globbing, supports `&&` and `||` inside, matches patterns with `==` and regular expressions with `=~`. Use `(( ... ))` for arithmetic. In a POSIX `sh` script only `[ ]` exists.

String operators are `=`, `!=`, `-z`, `-n`; numeric ones are `-eq`, `-lt`, `-ge`; file ones include `-e` exists, `-f` regular file, `-d` directory, `-s` non-empty, `-r`, `-w`, `-x`. Comparing numbers with `<` inside `[[ ]]` compares strings, so 10 sorts before 9.

Exit statuses carry conventions: 126 means found but not executable, 127 command not found, and 128+N terminated by signal N (137 is SIGKILL, often the out-of-memory killer; 143 is SIGTERM). Choose your own codes below 126 and document them, because schedulers and monitoring act on them.

`a && b || c` is not if/else: `c` also runs when `b` fails. And `$?` is overwritten by every command, including the test you use to examine it, so save it immediately: `rc=$?`.

For many alternatives, `case` with patterns reads better than a chain of `elif` and is the normal way to dispatch subcommands.""",
        diagram="""command ---> exit status 0..255
                |-- 0      success -> then-branch, && runs
                |-- 1-125  failure chosen by the program
                |-- 126    not executable     127 not found
                '-- 128+N  killed by signal N (137 KILL, 143 TERM)""",
        example="""A health check must tell monitoring the difference between "service down" and "the check itself could not run". Monitoring plugins conventionally use 0 OK, 1 warning, 2 critical, 3 unknown.

Illustrative output (not captured from a live system):

```bash
$ cat check_disk.sh
#!/usr/bin/env bash
path=${1:?usage: check_disk.sh PATH}
use=$(df -P "$path" 2>/dev/null | awk 'NR==2 {sub("%","",$5); print $5}')
[[ $use =~ ^[0-9]+$ ]] || { echo "UNKNOWN: cannot read $path"; exit 3; }
if   (( use >= 90 )); then echo "CRITICAL: $path $use%"; exit 2
elif (( use >= 80 )); then echo "WARNING: $path $use%";  exit 1
else                       echo "OK: $path $use%"
fi
$ ./check_disk.sh /var; echo "rc=$?"
WARNING: /var 84%
rc=1
$ ./check_disk.sh /nope; echo "rc=$?"
UNKNOWN: cannot read /nope
rc=3
```

The regular expression guard matters: without it an empty value would make `(( use >= 90 ))` false and the check would report OK for a filesystem it never read.""",
        commands="""echo $?                      # status of the last command, read it immediately
false | true; echo "${PIPESTATUS[@]}"   # status of every stage of a pipeline
[[ -s $file ]] && echo non-empty        # file exists and has content
[[ $host == web* ]] && echo web-tier    # pattern match, pattern unquoted
command -v kubectl >/dev/null || exit 127   # portable dependency check
help test                    # list of test operators""",
        failures=(
            ("[: too many arguments", "An unquoted variable inside single brackets expanded to several words", "Quote the variable or use the double bracket form"),
            ("A numeric threshold check treats 10 as less than 9", "The comparison uses < inside double brackets", "Compare numbers with -lt and -gt or use an arithmetic context"),
            ("A job reports exit status 137 with no error message", "dmesg or journalctl -k for an out-of-memory kill", "Reduce memory use or raise the limit, since the process received SIGKILL"),
            ("Both branches of an a && b || c line run", "b returned a non-zero status after a succeeded", "Rewrite it as an explicit if and else block"),
        ),
        real="""Exit status is the contract between scripts and everything that runs them: cron mail wrappers, systemd (`Result=exit-code`), CI stages, Kubernetes probes, Ansible's `failed_when` and monitoring plugins. A script that logs "ERROR" and exits 0 will be recorded as a success by all of them. Good pipelines treat specific codes differently, for example retrying only transient ones, so documenting codes in the script header is worthwhile. At scale the classic incident is a backup whose failure was swallowed by `|| true` added to quiet a noisy job, discovered at restore time. Review every `|| true` and require a comment saying why that failure is harmless.""",
        quiz=(
            ("What does exit status 127 usually mean?", "The command was not found", ("The command was killed by a signal", "Permission was denied on a directory", "The command succeeded with warnings"), "126 is found but not executable."),
            ("When does c run in a && b || c?", "When a fails, or when a succeeds and b fails", ("Only when a fails", "Only when both succeed", "Never"), "It is not an if/else."),
            ("Why is [[ -z $x ]] safe without quotes while [ -z $x ] is fragile?", "Double brackets do not word split or glob variables", ("Single brackets cannot test strings", "Double brackets trim all spaces", "Single brackets ignore empty strings"), "[[ is shell syntax, [ is a command."),
        ),
    ),
    _P + "04-loops-functions-and-sourcing": Entry(
        explain="""Loops apply one piece of logic to many items; functions name it; sourcing shares it between scripts.

`for x in words` iterates over an already expanded list. Use globs (`for f in *.log`), arrays (`"${hosts[@]}"`) or brace ranges, not `$(ls)`, which splits names on spaces. To read a file line by line use `while IFS= read -r line; do ...; done < file`: `IFS=` keeps leading spaces and `-r` keeps backslashes. A `while` at the end of a pipeline runs in a subshell, so variables set inside it are lost; redirect or use `< <(command)` instead. Commands inside such a loop that read standard input, notably `ssh`, will swallow the remaining lines unless given `-n` or `< /dev/null`.

`until` with a counter and `sleep` implements bounded retries; an unbounded wait hangs pipelines.

A function receives `$1`, `$@` like a script. `return` sets its status (0 to 255), while data goes out on standard output, captured with `$( )`, so send diagnostics to standard error. Note that `local v=$(cmd)` reports the status of `local`, hiding a failure; declare first, assign second.

`source lib.sh` (or `. lib.sh`) executes a file in the current shell, so its functions and variables remain. A library should define things and do nothing else, should not `exit` (that would end the caller), and should be located relative to itself using `${BASH_SOURCE[0]}`, not the current directory. Guard a script's main code with `[[ ${BASH_SOURCE[0]} == "$0" ]]` so tests can source it without running it.""",
        diagram="""main.sh
  source "$dir/lib/log.sh"     -> functions now exist in main's shell
  for host in "${hosts[@]}"    -> deploy_one "$host"
        deploy_one: local vars ; data on stdout ; logs on stderr ; return rc
  while read -r line; do ...; done < inventory   (no pipe: variables survive)""",
        example="""Restart a service on a list of hosts, stop after failures, and report which failed.

Illustrative output (not captured from a live system):

```bash
$ cat roll.sh
#!/usr/bin/env bash
set -uo pipefail
failed=()
restart_one() {
  local host=$1
  ssh -n -o ConnectTimeout=5 "$host" 'sudo systemctl restart nginx && systemctl is-active -q nginx'
}
while IFS= read -r h; do
  [[ -z $h || $h == \#* ]] && continue
  if restart_one "$h"; then echo "ok   $h"; else echo "FAIL $h" >&2; failed+=("$h"); fi
  (( ${#failed[@]} >= 2 )) && break
done < hosts.txt
(( ${#failed[@]} == 0 )) || { echo "failed: ${failed[*]}" >&2; exit 1; }
$ ./roll.sh
ok   web01
FAIL web02
ok   web03
failed: web02
```

`ssh -n` is essential: without it the first `ssh` consumes the rest of `hosts.txt` and the loop silently ends after one host. Stopping at two failures limits damage if the new configuration is bad everywhere.""",
        commands="""for f in /var/log/app/*.log; do echo "$f"; done   # glob, safe with spaces
while IFS= read -r l; do echo "$l"; done < file   # exact line reading
declare -F                      # names of defined functions
type deploy_one                 # show a function's body
bash -n lib.sh main.sh          # syntax check without running
for i in {1..5}; do curl -fsS http://localhost/healthz && break; sleep 2; done   # bounded retry""",
        failures=(
            ("A loop over hosts stops after the first one", "The body runs ssh without -n", "Give ssh the -n option so it does not read the loop's input"),
            ("A counter incremented in a piped while loop stays zero", "The pipeline ran the loop in a subshell", "Redirect the file or use process substitution into the loop"),
            ("A failure inside local x=$(cmd) goes unnoticed", "$? is zero because local succeeded", "Declare the local variable first and assign it on a separate line"),
            ("source lib.sh fails when the script runs from another directory", "The path is relative to the current directory", "Build the path from the directory of BASH_SOURCE"),
        ),
        real="""Shell loops over hosts are fine for a handful of machines and for break-glass work. Beyond that, Ansible gives parallelism, `serial` batches, idempotent modules and a record of results, so the loop should become a playbook. Shared Bash libraries for logging, retries and locking are kept in one repository, versioned, linted and tested with Bats, then installed by package or configuration management rather than copied. CI systems run job steps in separate shells, so functions must be sourced in each step that uses them. The failure that appears at scale is a serial loop that takes hours and stops halfway when a laptop sleeps, leaving a fleet in two states.""",
        quiz=(
            ("How does a function return a string to its caller?", "It prints it and the caller captures the output", ("It uses return with the string", "It assigns it to the exit status", "It writes it to standard error"), "return only sets a status from 0 to 255."),
            ("Why should a sourced library avoid calling exit?", "exit would terminate the calling shell too", ("exit is not allowed inside functions", "exit removes the sourced functions", "exit resets all variables to empty"), "Sourced code runs in the caller's shell."),
            ("Which loop safely processes file names containing spaces?", "for f in *.log with \"$f\" quoted", ("for f in $(ls *.log)", "for f in `cat list`", "for f in $*"), "Globs produce one word per name."),
        ),
    ),
    _P + "05-text-processing-with-awk-sed-grep": Entry(
        explain="""Three tools cover most log and config work, each with one job: **grep** selects lines, **sed** edits a stream, **awk** works with fields and keeps state. They read line by line, so they handle files far larger than memory and compose with pipes.

`grep -E` enables extended regular expressions; `-F` treats the pattern as a fixed string, which is what you want for addresses like `10.0.0.1` where `.` would match anything. `-c` counts matching lines, `-o` prints only the match, `-r` recurses, `-v` inverts. Status 1 means no match, not an error.

`sed 's/old/new/g'` substitutes; an address limits it (`/^#/d`, `3,5p`). `-n` with `p` prints selected lines. `-i` edits in place and replaces the file, so keep a backup with `-i.bak`. GNU and BSD (macOS) sed differ in `-i` syntax.

`awk` splits each line into `$1`, `$2`, ... on whitespace (or `-F`), runs `pattern { action }` pairs, and has `BEGIN` and `END` blocks, variables and associative arrays. `count[$1]++` followed by a loop in `END` is the group-by you would otherwise write in SQL.

Regex quantifiers are greedy, and locale affects ranges and sorting; `LC_ALL=C` gives byte order and is often much faster on large files. `uniq` only merges adjacent lines, so sort first.

Structured formats need structured tools: parse JSON with `jq` and YAML with `yq` or a real library. Regular expressions over nested data work until the formatting changes.""",
        diagram="""access.log --> grep ' 5[0-9][0-9] ' --> awk '{c[$1]++} END{...}' --> sort -nr --> head
               select lines             group and count fields       rank""",
        example="""Error rate jumped on `web01`. Find which clients and which URLs produce the 5xx responses in a combined-format access log, where field 1 is the client, field 7 the path and field 9 the status.

Illustrative output (not captured from a live system):

```bash
$ awk '$9 ~ /^5/ {n++} END {printf "%d of %d (%.1f%%)\n", n, NR, 100*n/NR}' access.log
412 of 10340 (4.0%)
$ awk '$9 ~ /^5/ {print $7}' access.log | sort | uniq -c | sort -nr | head -3
    389 /api/checkout
     15 /api/cart
      8 /healthz
$ awk '$9 ~ /^5/ {print $1}' access.log | sort | uniq -c | sort -nr | head -2
     71 10.0.5.12
     68 10.0.5.11
$ grep -F '10.0.5.12' access.log | grep -c ' 502 '
40
```

Nearly all errors are one endpoint, spread evenly over the load balancer addresses, so this is a backend fault and not one abusive client. Filtering on field 9 is safer than `grep 500`, which would also match a byte count or part of a URL.""",
        commands="""grep -rnE 'listen\\s+[0-9]+' /etc/nginx        # where ports are set, with line numbers
grep -c ' ERROR ' app.log                     # number of matching lines
sed -n '/^\\[database\\]/,/^\\[/p' app.ini       # print one section of a config
sed -i.bak 's/^debug=true/debug=false/' app.conf   # edit with a backup
awk -F: '$3 >= 1000 {print $1, $3}' /etc/passwd    # regular user accounts
jq -r '.items[].metadata.name' pods.json      # JSON: use jq, not grep""",
        failures=(
            ("A pattern for an IP address also matches other numbers", "The unescaped dots match any character", "Use grep -F for a literal string or escape each dot"),
            ("uniq -c shows the same value on several lines", "The input was not sorted before uniq", "Sort the data first so equal lines become adjacent"),
            ("A script using set -e exits when grep finds nothing", "grep returns status 1 for no match", "Handle the no-match status in an if statement"),
            ("Redirecting sed output to the input file leaves it empty", "The shell truncated the file before sed read it", "Use sed -i with a backup suffix or write to a temporary file"),
        ),
        real="""These tools are the first response during an incident, before or instead of the central log system. For anything routine, ship logs to Loki, Elasticsearch or Splunk and alert there; a cron job that greps a file misses events across rotation and cannot see the other hosts. When a script depends on log text, the application team can break it by rewording a message, so prefer structured (JSON) logging with `jq`, or metrics. In pipelines, `sed` edits of YAML manifests are fragile: use Kustomize, Helm values or `yq`. On multi-gigabyte files, filter early with `grep -F` and `LC_ALL=C`, and avoid running heavy sorts on a production host short of memory or temporary space.""",
        quiz=(
            ("Which awk idiom counts requests per client address?", "count[$1]++ then print the array in END", ("print $1 in BEGIN", "NR == $1 { count }", "uniq($1) inside the action"), "Associative arrays do grouping."),
            ("What does grep -F change?", "The pattern is matched as a literal string", ("Only the first match is printed", "The file is followed for new lines", "Matching ignores letter case"), "No character is treated as a regex operator."),
            ("Why is uniq usually preceded by sort?", "uniq only compares neighbouring lines", ("uniq can only read sorted files without failing", "sort removes the duplicates first", "uniq needs numeric input"), "Non-adjacent duplicates are otherwise counted separately."),
        ),
    ),
    _P + "06-process-control-and-job-control": Entry(
        explain="""Every command the shell runs, apart from builtins, is a child process: the shell forks, the child executes the program, and the parent waits for its status. Each process has a PID, a parent, a process group and a controlling terminal.

Ending a command with `&` starts it in the background; `$!` is its PID. `jobs` lists the shell's jobs, `fg` and `bg` resume them, and Ctrl-Z stops the foreground job. Job control is an interactive feature and is off by default in scripts, where you use `$!` and `wait`.

`wait $pid` returns that child's exit status, which is how a script runs work in parallel and still notices failures; plain `wait` with no arguments returns 0 regardless. `wait -n` (Bash 4.3 and later) waits for whichever finishes first, useful for limiting concurrency. `xargs -P` does bounded parallelism with less code.

Signals are how processes are asked to change: Ctrl-C sends SIGINT to the foreground process group, `kill` sends SIGTERM by default, SIGKILL cannot be caught, and SIGHUP arrives when the terminal closes. That is why a long job started over SSH can die when the connection drops. `nohup`, `tmux`, or better `systemd-run`, detach it properly.

A finished child that its parent has not waited for is a **zombie**: it holds only a table entry, and killing it does nothing; the parent must reap it or exit. A process in state `D` is in uninterruptible I/O wait and will not die until the I/O completes, often a hung NFS mount.""",
        diagram="""bash (PID 100)
  |-- cmd &            PID 201  <- $!      wait 201 -> its exit status
  |-- cmd &            PID 202
  '-- a | b            one process group; Ctrl-C signals the whole group
terminal closes -> SIGHUP -> jobs may die   (systemd-run / tmux avoid this)""",
        example="""Back up three databases in parallel and fail if any one fails.

Illustrative output (not captured from a live system):

```bash
$ cat backup_all.sh
#!/usr/bin/env bash
set -uo pipefail
declare -A pid
for db in orders users billing; do
  pg_dump -Fc "$db" > "/backup/$db.dump" &
  pid[$db]=$!
done
rc=0
for db in "${!pid[@]}"; do
  if wait "${pid[$db]}"; then echo "ok   $db"; else echo "FAIL $db" >&2; rc=1; fi
done
exit $rc
$ ./backup_all.sh; echo "rc=$?"
ok   orders
FAIL users
ok   billing
rc=1
```

Waiting on each PID is the whole point. A version ending in a bare `wait` would exit 0 even though the `users` dump failed, and the scheduler would report success. Three parallel dumps also triple the load on the database server; if that hurts, run them one at a time or cap concurrency with `xargs -P 2`.""",
        commands="""ps -o pid,ppid,pgid,stat,etime,cmd -u "$USER"   # parentage, state and age
pgrep -af nginx              # matching processes with their command lines
kill -TERM 4321              # ask to stop; use KILL only if it does not
jobs -l                      # background jobs of this shell with PIDs
printf '%s\\n' web01 web02 web03 | xargs -P 2 -I{} ssh -n {} uptime   # two at a time
systemd-run --unit=reindex /usr/local/bin/reindex.sh   # survives logout, logs to journal""",
        failures=(
            ("A long job dies when the SSH session drops", "The process was a child of the login session and received SIGHUP", "Start it with systemd-run or inside tmux so it outlives the terminal"),
            ("A parallel script exits 0 although a task failed", "The script uses wait without any PID", "Wait on each saved PID and record non-zero statuses"),
            ("kill -9 has no effect on a process", "ps shows state Z or D", "Fix the parent that is not reaping, or the storage that is not responding"),
            ("Ctrl-C leaves background children running", "ps shows the children still alive after the script ended", "Trap INT and TERM and kill the saved child PIDs"),
        ),
        real="""In production, long-running work belongs to a supervisor, not a shell: systemd services and timers, Kubernetes Jobs, or a CI runner, each of which records status, captures logs and enforces timeouts. Scripts inside containers need care because the script is often PID 1, which gets no default signal handling and must reap children; use `exec` to hand PID 1 to the real program, or an init such as `tini`. Parallel fleet operations should cap concurrency, since 200 simultaneous SSH sessions or API calls hit `MaxStartups` limits and rate limits. Monitoring process counts and zombie numbers with node_exporter catches leaking supervisors early.""",
        quiz=(
            ("What does $! contain?", "The PID of the most recent background command", ("The exit status of the last command", "The PID of the current shell", "The number of running jobs"), "$$ is the shell's own PID."),
            ("Why can a zombie process not be killed?", "It has already exited and only waits to be reaped", ("It ignores SIGKILL by configuration", "It runs inside the kernel", "It is owned by root"), "The parent must wait for it."),
            ("What does a bare wait return after background jobs finish?", "Zero, even if a job failed", ("The status of the first failed job", "The number of jobs", "The sum of all statuses"), "Wait on specific PIDs to see failures."),
        ),
    ),
    _P + "07-signal-traps-and-error-handling": Entry(
        explain="""A script that stops halfway can leave a lock file, a half-written config or a host out of the load balancer. Error handling decides what state you leave behind.

`set -e` exits when a command fails, but with exceptions that surprise people: it is ignored in `if`, `while` and `until` conditions, on the left of `&&` or `||`, and after `!`. A function called in one of those places runs with errexit off throughout. `set -u` rejects unset variables; `set -o pipefail` makes a pipeline fail if any stage fails. Treat `set -e` as a safety net and still check the commands that matter.

`trap 'code' EXIT` runs whenever the shell exits, including errors and most signals handled by Bash, so it is the single right place for cleanup. `ERR` fires where errexit would, useful for reporting `$LINENO`; use `set -E` so functions inherit it. Trap `INT` and `TERM` if you need to stop children. SIGKILL cannot be trapped, so design for it: the next run must cope with leftovers.

While Bash waits for a foreground command, a trapped signal is handled only after that command finishes. Run it in the background and `wait` if you need an immediate response.

Make changes atomic: write to a temporary file from `mktemp` in the **same filesystem**, then `mv` it over the target, which replaces it in one step. Use `flock` to prevent two copies running; the kernel releases the lock even if the process is killed, unlike a hand-made PID file.""",
        diagram="""start -> flock (only one) -> mktemp -> do work -> validate -> mv into place
              |                                                    |
        any error, INT, TERM  ---->  trap EXIT: remove temp, restore, report
        SIGKILL / power loss  ---->  no trap; next run must tolerate leftovers""",
        example="""Regenerate an nginx upstream file safely, so that a failure never leaves a broken config.

Illustrative output (not captured from a live system):

```bash
$ cat gen_upstream.sh
#!/usr/bin/env bash
set -Eeuo pipefail
conf=/etc/nginx/conf.d/upstream.conf
exec 9>/run/gen_upstream.lock
flock -n 9 || { echo "already running" >&2; exit 75; }
tmp=$(mktemp "$conf.XXXXXX"); bak="$conf.bak"
trap 'rm -f "$tmp"' EXIT
trap 'echo "failed at line $LINENO" >&2' ERR
{ echo 'upstream api {'; sed 's/.*/  server &:9090;/' /etc/api-hosts; echo '}'; } > "$tmp"
grep -q 'server ' "$tmp"
cp -p "$conf" "$bak"; chmod 644 "$tmp"; mv "$tmp" "$conf"
nginx -t || { mv "$bak" "$conf"; exit 1; }
systemctl reload nginx
$ sudo ./gen_upstream.sh
failed at line 10
```

Line 10 is the `grep`: the host list was empty, so the script refused to install an upstream with no servers. The live file was never touched, and the trap removed the temporary one. `mktemp` next to the target keeps `mv` atomic; a temporary file in `/tmp` on another filesystem would become a copy.""",
        commands=r"""trap 'rm -rf "$work"' EXIT            # cleanup on every exit path
trap 'echo "line $LINENO: $BASH_COMMAND" >&2' ERR   # say what failed
flock -n /run/job.lock /usr/local/bin/job.sh      # refuse to overlap
timeout 30s curl -fsS http://localhost/healthz    # bound a command; status 124 on timeout
kill -l                                           # signal names and numbers
trap -p                                           # traps currently set""",
        failures=(
            ("set -e does not stop on a failing command inside a function used in if", "errexit is suspended for the whole condition", "Check important commands explicitly inside the function and return on failure"),
            ("A stale lock file blocks every later run", "The PID in the lock file no longer exists", "Use flock, whose lock the kernel releases when the process ends"),
            ("A trap on TERM runs only after a long command completes", "Bash defers the trap while the foreground child runs", "Run the command in the background and wait on it"),
            ("Readers sometimes see a half-written configuration", "The script writes directly into the live file", "Write a temporary file in the same directory and rename it over the target"),
        ),
        real="""Every scheduler eventually sends SIGTERM: systemd on stop, Kubernetes before killing a pod after its grace period, CI when a job is cancelled. Scripts that drain, unlock or deregister must handle it, and finish within the grace period. Deployment scripts should be re-runnable, because the reaction to a failure is to run them again; that means checking state before acting rather than assuming a clean start. Monitoring should alert on a job that has not succeeded recently, which also covers the cases no trap can: a killed host or a scheduler that never started it. Configuration tools such as Ansible provide validation and atomic writes already, a good reason to move file generation there.""",
        quiz=(
            ("Which signal can never be trapped?", "SIGKILL", ("SIGTERM", "SIGINT", "SIGHUP"), "The kernel ends the process immediately."),
            ("Why create the temporary file in the target's directory?", "So the final rename is atomic on one filesystem", ("So it inherits the target's contents", "So that mktemp can run without root", "So the EXIT trap can find it"), "mv across filesystems copies instead."),
            ("What does set -o pipefail protect against?", "A failure early in a pipeline being hidden by the last command", ("Pipelines running in parallel", "Commands reading standard input", "Variables being unset"), "The pipeline reports the rightmost failing status."),
        ),
    ),
    _P + "08-debugging-with-set--x-and-shellcheck": Entry(
        explain="""Debugging a script means finding the point where what the shell did differs from what you meant. Three levels help: check syntax, analyse statically, then trace execution.

`bash -n script` parses without running and finds missing `fi`, `done` or quotes. It does not find logic errors or misspelled commands.

**ShellCheck** reads the source and warns about real hazards, each with a code and a wiki page: SC2086 (unquoted expansion), SC2155 (declare and assign together hides the status), SC2164 (`cd` without handling failure), SC2046 (unquoted command substitution). Run it with the correct shell, taken from the shebang or `--shell=`. When a warning is genuinely wrong, disable that one line with `# shellcheck disable=SCxxxx` and say why; do not switch checks off globally.

`set -x` prints each command after expansion, prefixed by `PS4`. Setting `PS4` to include `${BASH_SOURCE}` and `${LINENO}` turns a wall of output into a map. Trace only the suspicious section with `set -x` and `set +x`, or send the trace elsewhere with `BASH_XTRACEFD` so it does not mix with the script's real output. `set -v` prints lines before expansion.

Many "works for me" bugs are environmental: cron and systemd give a minimal `PATH`, no interactive profile and a different working directory; `sh script.sh` ignores a `#!/usr/bin/env bash` line and runs a different shell; files saved with Windows line endings fail with `$'\\r': command not found`.

Traces print expanded values, so they will print passwords and tokens. Never leave `set -x` on in shared CI logs.""",
        diagram="""script.sh --> bash -n (parses?) --> shellcheck (hazards?) --> bats tests
                                                             |
   failure in the field --> PS4 + set -x --> trace to a file --> compare with intent
                        --> env -i run    --> missing PATH / variables""",
        example="""A backup works from a terminal but produces an empty archive from cron.

Illustrative output (not captured from a live system):

```bash
$ shellcheck backup.sh
In backup.sh line 4:
cd $APP_DIR
^---------^ SC2164 (warning): Use 'cd ... || exit' in case cd fails.
   ^------^ SC2086 (info): Double quote to prevent globbing and word splitting.
$ env -i HOME=/root /bin/bash -c 'export PS4="+ ${BASH_SOURCE##*/}:${LINENO}: "; bash -x /opt/backup.sh'
+ backup.sh:4: cd
+ backup.sh:5: tar -czf /backup/app.tgz .
```

The trace shows `cd` with no argument: `APP_DIR` is set by the interactive profile, not by cron. `cd` went to the home directory and `tar` archived whatever was there, exiting 0. Fix both causes: require the variable with `: "${APP_DIR:?}"`, and write `cd -- "$APP_DIR" || exit 1`. Running with `env -i` reproduced cron's bare environment without waiting for the schedule.""",
        commands=r"""bash -n script.sh                       # parse only
shellcheck -S warning script.sh         # report warnings and errors
export PS4='+ ${BASH_SOURCE}:${LINENO}: '; bash -x script.sh   # trace with locations
exec 5>/tmp/trace.log; BASH_XTRACEFD=5; set -x                 # trace to a separate file
env -i /bin/bash --noprofile --norc script.sh                  # run without your environment
file script.sh                          # reports CRLF line terminators""",
        failures=(
            ("$'\\r': command not found", "file script.sh reports CRLF line terminators", "Convert the file to Unix line endings and set the repository to keep them"),
            ("Script works by hand but fails under cron with command not found", "Print PATH at the start of the job", "Set PATH explicitly in the script or use absolute command paths"),
            ("Syntax error near an unexpected parenthesis on arrays", "The script was run with sh rather than bash", "Run it with bash and keep a bash shebang line"),
            ("Secrets appear in the CI job log", "The log shows expanded commands with tokens", "Remove set -x around secret use and rotate the exposed credential"),
        ),
        real="""Quality gates live in CI: `bash -n`, ShellCheck and `shfmt -d` on every script, plus Bats tests that stub dangerous commands. The same checks run in pre-commit so authors see them first; `actionlint` and `hadolint` apply ShellCheck to shell embedded in GitHub Actions workflows and Dockerfiles. Production scripts log with timestamps to the journal or a central system, and offer a `--debug` flag or `DEBUG=1` variable to enable tracing without editing the file on the server. Editing a script on a live host to add traces is itself drift; reproduce in a container that matches the target image instead.""",
        quiz=(
            ("What does bash -n detect?", "Syntax errors, without executing anything", ("Unquoted variables", "Commands that do not exist", "Logic errors in tests"), "Use ShellCheck for hazards."),
            ("Why might set -x be dangerous in a shared pipeline?", "It prints expanded secrets into the log", ("It changes the exit status of commands", "It disables error handling", "It runs each command twice"), "Traces show values after expansion."),
            ("Which change makes a trace show file and line numbers?", "Setting PS4 to include BASH_SOURCE and LINENO", ("Running bash -v instead", "Adding set -u", "Setting IFS to a newline"), "PS4 is the trace prefix."),
        ),
    ),
    _P + "09-production-scripting-patterns": Entry(
        explain="""A production script is run by a scheduler or a colleague who did not write it, often at a bad hour. It must be predictable, safe to repeat and clear about what happened.

**Interface.** Parse options with `getopts`, print usage on `-h` and on errors, take no interactive input, and use distinct exit codes. Send results to standard output and messages to standard error, so the script can be piped.

**Safety.** Validate every input before the first change. Offer a dry run that prints the commands. Refuse empty or suspicious targets: `rm -rf "${dir:?}/"` aborts if `dir` is empty, instead of removing from the root of the filesystem.

**Idempotence.** Running twice should be harmless: `mkdir -p`, `ln -sfn`, "add the line only if `grep -qxF` does not find it", check a service state before changing it.

**Concurrency and time.** Lock with `flock`; bound every network call with `timeout` or the tool's own limits; retry only operations that are safe to repeat, with increasing delay and a maximum.

**Observability.** Log timestamp, host and action; use `logger` or let systemd capture output in the journal; report success somewhere monitoring can see.

**Structure.** Put functions first and a `main "$@"` call last. Bash reads a script as it runs, so defining `main` and calling it at the end also avoids odd behaviour if the file is replaced mid-run.

**Know the limit.** Bash is good at gluing commands. Once you need nested data, API pagination, real unit tests or cross-platform behaviour, write Python or Go, or use Ansible for host state.""",
        diagram="""args -> validate -> lock -> plan (dry-run prints) -> act (idempotent steps)
                                                       |          |
                                            logs to stderr/journal |
                                        exit code + success marker -> monitoring""",
        example="""A log pruning script has to be safe to run with any argument.

Illustrative output (not captured from a live system):

```bash
$ cat prune.sh
#!/usr/bin/env bash
set -euo pipefail
usage() { echo "usage: ${0##*/} [-n] [-d DAYS] DIR" >&2; exit 64; }
days=14 dry=0
while getopts 'nd:h' o; do
  case $o in n) dry=1 ;; d) days=$OPTARG ;; *) usage ;; esac
done
shift $((OPTIND - 1))
(( $# == 1 )) || usage
dir=$1
[[ $dir == /var/log/* && -d $dir ]] || { echo "refusing: $dir" >&2; exit 65; }
[[ $days =~ ^[0-9]+$ ]] || usage
args=("$dir" -xdev -type f -name '*.log.gz' -mtime "+$days")
if (( dry )); then find "${args[@]}" -print; else find "${args[@]}" -print -delete; fi
$ ./prune.sh -n /var/log/app
/var/log/app/app.log.3.gz
$ ./prune.sh /etc; echo "rc=$?"
refusing: /etc
rc=65
```

The dry run and the real run share one argument array, so what is previewed is exactly what is deleted. The path allow-list and `-xdev` limit the damage of a mistake. For ordinary log rotation, `logrotate` is the better tool; this pattern is for cases it does not cover.""",
        commands=r"""shellcheck prune.sh && bash -n prune.sh          # gate before shipping
install -m 0755 -o root -g root prune.sh /usr/local/sbin/prune   # deploy with mode in one step
flock -n /run/prune.lock /usr/local/sbin/prune /var/log/app       # no overlap
timeout 10m /usr/local/sbin/prune /var/log/app                    # bounded runtime
logger -t prune -p user.info "removed 12 files"                   # journal entry
journalctl -t prune --since today                                 # read it back""",
        failures=(
            ("An unset directory variable makes rm target the filesystem root", "The command expands to rm -rf with only a slash", "Use the question-mark expansion form so an empty variable aborts"),
            ("Running the script twice duplicates lines in a config", "grep -c shows the line more than once", "Add the line only when an exact whole-line match is absent"),
            ("A scheduled job hangs for days on a network call", "ps shows an old curl or ssh child", "Bound the call with timeout or the client's connect and total limits"),
            ("Retrying a failed request creates duplicate records", "The operation is not safe to repeat", "Retry only idempotent calls or send an idempotency key"),
        ),
        real="""Scripts are treated as software: a repository, review, tests, a version and a release path (a package, or Ansible copying to `/usr/local/sbin`). systemd units wrap them to set the user, environment, timeout and resource limits, and timers give `Persistent=` catch-up and journal history that cron lacks. Secrets are fetched at run time from Vault or a cloud secret manager using the machine's identity, so none are stored beside the script. Monitoring watches the age of the last success. When the same script starts to be copied and modified across teams, that is the signal to turn it into a shared tool, a pipeline or an Ansible role with one owner.""",
        quiz=(
            ("What makes a script idempotent?", "Running it again leaves the same end state", ("It never returns an error", "It runs only once per boot", "It uses no variables"), "Check state before changing it."),
            ("Why should diagnostics go to standard error?", "So standard output carries only results that can be piped", ("So they are hidden from operators", "So the exit status stays zero", "So cron discards them"), "Separate data from messages."),
            ("What does ${dir:?} do when dir is empty?", "Aborts with an error before the command runs", ("Substitutes the current directory", "Creates the directory", "Expands to a single slash"), "It guards destructive commands."),
        ),
    ),
    _P + "10-enterprise-automation-and-ci-hooks": Entry(
        explain="""In an organisation, shell scripts are part of the delivery system: they run in Git hooks, CI jobs, image builds and deployment steps. That changes what matters, from "does it work on my machine" to "is it repeatable, reviewable and safe with credentials".

**Git hooks** are executables in `.git/hooks`: `pre-commit` can lint, `commit-msg` checks the message, `pre-push` runs tests. They are local and not cloned with the repository, and `--no-verify` skips them. Share them through a tracked directory with `core.hooksPath` or a tool such as pre-commit. They give fast feedback; they are not a control. Enforcement belongs on the server: required CI checks and protected branches.

**CI jobs** run steps in fresh shells on runners. Know the shell flags: GitHub Actions runs `bash` steps with `-e`, and adds `pipefail` when `shell: bash` is set explicitly. Variables do not carry between steps unless you write them to the mechanism the system provides. Keep logic in scripts in the repository, not in long YAML blocks, so it can be linted and run locally.

**Credentials** should be short-lived, for example OIDC federation from the CI system to the cloud provider instead of stored keys. Never interpolate untrusted values such as a pull request title directly into a script: pass them through environment variables and quote them.

**Supply chain.** Pin tool versions and third-party actions, verify checksums of downloads, and do not pipe an unreviewed download into a shell. Build once, then promote the same artifact through environments.""",
        diagram="""developer: git commit -> pre-commit hook (fast lint)
   git push -> server -> CI runner: ./ci/lint.sh -> ./ci/test.sh -> ./ci/build.sh
                                     required checks block merge
   merge -> artifact (by digest) -> deploy.sh staging -> approval -> deploy.sh prod""",
        example="""Add a shared hook and the matching server-side job so the same script runs in both places.

Illustrative output (not captured from a live system):

```bash
$ cat ci/lint.sh
#!/usr/bin/env bash
set -euo pipefail
mapfile -t files < <(git ls-files '*.sh')
(( ${#files[@]} )) || exit 0
for f in "${files[@]}"; do bash -n "$f"; done
shellcheck "${files[@]}"
$ cat .githooks/pre-commit
#!/usr/bin/env bash
exec ./ci/lint.sh
$ git config core.hooksPath .githooks
$ git commit -m 'add deploy helper'
In deploy.sh line 7:
rm -rf $BUILD/
       ^----^ SC2086 (info): Double quote to prevent globbing and word splitting.
```

The hook blocked the commit because `shellcheck` exited non-zero. The CI workflow calls the very same `ci/lint.sh` as a required check, so skipping the hook only delays the failure. `git ls-files` checks tracked scripts, which avoids linting vendored or ignored files.""",
        commands="""git config core.hooksPath .githooks            # use the tracked hooks directory
chmod +x .githooks/pre-commit ci/*.sh           # hooks must be executable
./ci/lint.sh                                    # run exactly what CI runs
sha256sum -c tool.tar.gz.sha256                 # verify a download before use
git update-index --chmod=+x ci/lint.sh          # record the executable bit in Git
docker run --rm -v "$PWD:/w" -w /w koalaman/shellcheck:stable ci/lint.sh   # lint in a container""",
        failures=(
            ("A hook never runs after cloning the repository", "git config core.hooksPath is unset in the new clone", "Set core.hooksPath in the setup script or install hooks with a hook manager"),
            ("Script runs locally but CI says permission denied", "git ls-files -s shows mode 100644", "Commit the executable bit with git update-index or call the script through bash"),
            ("A pipeline step succeeds although a piped command failed", "The step's shell runs without pipefail", "Set pipefail at the top of the script that the step calls"),
            ("A crafted branch name executes commands in the pipeline", "The workflow pastes the value into the script text", "Pass the value through an environment variable and quote its expansion"),
        ),
        real="""A platform team usually provides reusable pipeline templates that call repository scripts, so a fix to the deploy logic reaches every service. Branch protection requires the checks and a review; deployment to production needs an approval tied to an identity from the company's IdP, and runners obtain cloud access through OIDC with a narrow role. Artifacts are signed and referenced by digest, and the pipeline log is the change evidence. Shell hands off to the right tools: Terraform for infrastructure, Ansible for host configuration, Argo CD or Flux for Kubernetes state. Problems at scale are copy-pasted pipeline scripts that drift, self-hosted runners that keep state between jobs, and unpinned dependencies changing under a release.""",
        quiz=(
            ("Why can a client-side Git hook not be relied on as a control?", "Users can skip or remove it on their own machine", ("Hooks only run on the server", "Hooks cannot return a failure status", "Git deletes hooks on every pull"), "Enforce with required server-side checks."),
            ("How should a CI job obtain cloud credentials where possible?", "Short-lived tokens through OIDC federation", ("A long-lived key committed to the repository", "A shared password in the script", "A key baked into the runner image"), "Nothing long-lived to leak."),
            ("Why keep pipeline logic in repository scripts rather than long YAML blocks?", "They can be linted, reviewed and run locally", ("YAML cannot contain shell commands", "Scripts run without any permissions", "CI ignores failures inside YAML"), "Same code path on a laptop and in CI."),
        ),
    ),
}
