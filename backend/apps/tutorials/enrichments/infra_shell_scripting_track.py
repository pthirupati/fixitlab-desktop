"""Shell scripting track: production depth beyond each lesson walkthrough."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-shell-loops-and-backups": Entry(
        explain="""The lesson changes three known files. Real bulk edits face unknown file names, partial failure and the question of how to get back.

Choose the list carefully. A glob such as `*.conf` is evaluated once, before the loop starts, and gives one word per file even with spaces. If nothing matches, the loop runs once with the literal pattern, so set `shopt -s nullglob` or test with `[ -e "$f" ] || continue`. For files in subdirectories use `find ... -print0` with `while IFS= read -r -d ''`, which survives any character in a name.

A backup is only useful if it holds the original. A script that runs `cp f f.bak` every time overwrites the good copy with the already changed one on its second run. Use `cp -n`-style protection by testing for the backup first, or name backups with a timestamp, and preserve ownership and mode with `cp -p`. Labels matter too on SELinux systems: `cp -a` preserves them.

`sed -i` writes a new file and renames it over the old one. That is safe against half-written content, but it breaks hard links and replaces a symbolic link with a regular file unless `--follow-symlinks` is used.

Decide what happens when the third file of ten fails. Stop and leave a mixed state, continue and report, or restore everything. Say which, and make the script print what it changed.

Always preview: replace the command with `echo`, or run `sed` without `-i` through `diff`, before editing for real.""",
        diagram="""glob or find -> for each file:
      skip if not a regular file
      backup exists? no -> cp -p file file.bak
      preview (diff) -> edit -> validate
                                  | bad: restore from backup, record failure
report: changed N, skipped M, failed K  -> exit status""",
        example="""Turn debug off across configs, safely repeatable, with a preview first.

Illustrative output (not captured from a live system):

```bash
$ sed 's/^debug=true$/debug=false/' web.conf | diff web.conf -
2c2
< debug=true
---
> debug=false
$ for f in *.conf; do
>   grep -qx 'debug=true' "$f" || continue
>   [ -e "$f.orig" ] || cp -p -- "$f" "$f.orig"
>   sed -i 's/^debug=true$/debug=false/' "$f" && echo "changed $f"
> done
changed web.conf
changed worker.conf
$ for f in *.conf; do ...same loop...; done
$
```

The second run prints nothing: files already correct are skipped, so the `.orig` copy still holds the true original. The pattern is anchored with `^` and `$`, which stops it from also rewriting a commented line or a setting such as `nodebug=true`. Restore with `for f in *.orig; do cp -p -- "$f" "${f%.orig}"; done`.""",
        commands="""shopt -s nullglob                           # no match means no iterations
for f in ./*.conf; do echo "would edit $f"; done   # dry run of the file list
find /etc/app -name '*.conf' -print0 | while IFS= read -r -d '' f; do echo "$f"; done
cp -p -- "$f" "$f.$(date +%Y%m%d-%H%M%S)"    # timestamped backup
diff -u web.conf.orig web.conf               # exactly what changed
grep -L 'debug=false' ./*.conf               # files that still lack the setting""",
        failures=(
            ("The second run overwrites the only good backup", "Compare the backup with the current file and find them identical", "Create the backup only if it does not already exist, or timestamp it"),
            ("The loop runs once on a file literally named *.conf", "No file matches the pattern in that directory", "Enable nullglob or skip entries that do not exist"),
            ("A symlinked config becomes a regular file after sed -i", "ls -l no longer shows the link", "Edit the link target or use sed with --follow-symlinks"),
            ("Only half the files were changed after an error", "The output lists changes that stop partway", "Restore from the backups, fix the cause and rerun the whole change"),
        ),
        real="""A loop with backups is right for one host during an incident. Across a fleet the same edit belongs in configuration management: Ansible's `lineinfile` or `template` modules are idempotent, take `backup: yes`, support `--check --diff` and can validate before replacing. Version control is the real backup, and `etckeeper` can record local `/etc` changes. A manual loop on many servers leaves no reviewable record and is silently undone by the next automation run, so after any emergency edit, put the change into the code. Services usually need a reload after a config edit; forgetting that is the usual reason the "fix" appears not to work.""",
        quiz=(
            ("Why test for an existing backup before copying?", "A rerun would replace the original with the edited file", ("cp fails if the source is in use", "Backups can only be made once per boot", "The loop variable would be reused"), "Protect the first good copy."),
            ("Why anchor the pattern as ^debug=true$?", "To change only the whole exact line", ("To make sed run faster on large files", "To edit all files at once", "To keep the file's permissions"), "Unanchored patterns match inside other text."),
            ("Which form handles any file name from find?", "-print0 read with read -r -d ''", ("for f in $(find .)", "find . | xargs echo", "ls -R | while read f"), "NUL is the only byte that cannot appear in a name."),
        ),
    ),
    "track-shell-exit-status": Entry(
        explain="""The lesson uses exit status to choose a word. In real checks the difficulty is that one status often has to carry three answers: found, not found, and could not look.

`grep` returns 0 for a match, 1 for no match and 2 for an error such as a missing file. `grep -q FATAL log && echo degraded || echo healthy` reports *healthy* when the log cannot be read, which is the worst possible answer. Capture the status and branch on all three with `case`.

Redirection is set up by the shell before the command runs. `>` truncates the target at that moment, so even a command that fails leaves an emptied file. `>>` appends. `2>` redirects standard error, and `2>&1` must come **after** the file redirection to send both there: `cmd > out 2>&1`. `< file` feeds standard input, and `set -o noclobber` makes `>` refuse to overwrite.

In a pipeline the status is that of the last command unless `pipefail` is set; Bash also records each stage in `PIPESTATUS`, which must be read immediately. With `pipefail`, a command such as `yes | head -1` or a `grep -q` that exits early can report failure because the writer was stopped by SIGPIPE, so know why a status is non-zero before acting on it.

`!` inverts a status. `&&` and `||` have equal precedence and group from left to right, so long chains are hard to reason about; use `if` once there are more than two parts. A function returns the status of its last command, so an `echo` added for logging at the end turns a failure into success.""",
        diagram="""grep -q FATAL app.log
   status 0 -> match        -> degraded
   status 1 -> no match     -> healthy
   status 2 -> cannot read  -> unknown   (never report healthy)
stdout(1) --> file        stderr(2) --> 2>&1 (after the file redirect)""",
        example="""Turn the one-liner into a check that cannot report healthy by accident.

Illustrative output (not captured from a live system):

```bash
$ cat health.sh
#!/bin/sh
log=${1:-/var/log/app/app.log}
grep -q FATAL "$log" 2>/dev/null
case $? in
  0) echo degraded; exit 2 ;;
  1) echo healthy;  exit 0 ;;
  *) echo unknown;  exit 3 ;;
esac
$ sh health.sh; echo "rc=$?"
degraded
rc=2
$ sh health.sh /var/log/app/missing.log; echo "rc=$?"
unknown
rc=3
```

The `case` reads `$?` straight after `grep`, before anything else can overwrite it. The exit codes follow the monitoring plugin convention so an existing system can consume them. Note what the check still misses: a log that stopped being written yesterday contains no FATAL and reads healthy. Add a freshness test, for example `find "$log" -mmin -5`, which prints the file only if it changed in the last five minutes.""",
        commands="""grep -q FATAL app.log; echo $?          # 0 match, 1 none, 2 error
cmd > out.log 2>&1                       # both streams to one file
cmd 2> errors.log | wc -l                # keep errors out of the pipeline
false | true; echo "${PIPESTATUS[*]}"     # status of each stage
set -o noclobber                         # > refuses to overwrite existing files
cmd | tee -a run.log; echo "${PIPESTATUS[0]}"   # status of cmd, not of tee""",
        failures=(
            ("A check reports healthy when the log file is missing", "Run it against a missing path and read the status", "Treat grep status 2 separately from no match and report unknown"),
            ("A file is emptied although the command failed", "The redirection used a single greater-than sign", "Write to a temporary file and rename it only after success"),
            ("Errors still appear on the terminal despite 2>&1", "2>&1 was written before the file redirection", "Put the file redirection first and then duplicate standard error"),
            ("A function reports success after its real work failed", "Its last line is a logging command", "Save the status of the work and return it at the end"),
        ),
        real="""Load balancers, Kubernetes probes, systemd, cron wrappers and monitoring agents all act on these statuses. A probe that says healthy when it cannot check keeps a broken node in service, and one that fails on any hiccup can restart every replica at once, so thresholds and retries are set in the probing system. Log-scraping checks are a fallback: applications should expose a health endpoint and metrics, with Prometheus alerting on error rates and on the absence of data. When a script feeds a pipeline, keep its documented codes stable, since other teams' automation may branch on them.""",
        quiz=(
            ("What does grep return when it cannot open the file?", "A status of 2 or more, distinct from no match", ("0, the same as a match", "1, the same as no match", "127, command not found"), "Handle errors separately."),
            ("What happens to out.txt with failing_cmd > out.txt?", "It is truncated before the command even runs", ("It is left unchanged because the command failed", "It receives the exit status", "It is deleted after the failure"), "The shell opens redirections first."),
            ("In a && b || c, when is c executed?", "Whenever a or b ends with a non-zero status", ("Only when a fails", "Only when b fails", "Only when both succeed"), "Left to right with equal precedence."),
        ),
    ),
    "track-shell-robust-report-script": Entry(
        explain="""Strict mode and an argument check make the lesson script honest. A report that other people rely on needs a few more properties.

**Empty is not an error, but strict mode may think so.** `grep` exits 1 when there are no ERROR lines; with `set -e` and `pipefail` a perfectly healthy day makes the report "fail". Allow that one status explicitly, for example `{ grep ' ERROR ' "$log" || [ $? -eq 1 ]; } | ...`, which keeps real errors (status 2) fatal. Blanket `|| true` would hide an unreadable file too.

**Parse fields, not text.** `cut -d' ' -f3` breaks when a logger pads columns with two spaces; `awk '$2=="ERROR" {print $3}'` splits on runs of whitespace and tests the right column, so the word ERROR inside a message is not counted.

**Check inputs properly.** `-f` says it is a regular file and `-r` that you may read it; testing only existence gives a confusing error later.

**Decide the output contract.** Results on standard output, problems on standard error, and a stable format another program can read. Sort on count then name so equal counts appear in a fixed order; unstable output makes diffs and tests flaky.

**Make it testable.** A few fixture logs with known answers, including an empty one and one with spaces in odd places, checked by Bats in CI, catch regressions. `bash -n` and ShellCheck catch the rest of the mechanical problems.

**Mind the data.** Logs contain addresses, user names and sometimes tokens. A report that copies message text into email or chat spreads it further than the log's access controls allow.""",
        diagram="""report.sh LOG
  [ -f LOG ] && [ -r LOG ] ? no -> stderr, exit 3
  awk (level == ERROR -> service)
     -> sort -> uniq -c -> sort -nr, then name
  no errors -> empty report, exit 0     read failure -> non-zero""",
        example="""The script fails every quiet night. Reproduce with a log that has no errors.

Illustrative output (not captured from a live system):

```bash
$ cat /tmp/quiet.log
2026-12-02 INFO api msg
$ bash /root/report.sh /tmp/quiet.log; echo "rc=$?"
rc=1
$ cat report.sh        # after rewriting it
#!/usr/bin/env bash
set -euo pipefail
log=${1:?usage: report.sh LOGFILE}
[[ -f $log && -r $log ]] || { echo "cannot read $log" >&2; exit 3; }
awk '$2 == "ERROR" {n[$3]++} END {for (s in n) print n[s], s}' "$log" | sort -k1,1nr -k2,2
$ bash report.sh /tmp/quiet.log; echo "rc=$?"
rc=0
$ bash report.sh /var/log/app.log
3 db
1 api
```

`awk` succeeds whether or not any line matches, so a quiet day is a success without special handling, while an unreadable file is still caught. `for (s in n)` returns keys in no particular order, which is why the explicit `sort` with two keys is there.""",
        commands="""bash -n report.sh                       # syntax
shellcheck report.sh                    # hazards
awk '$2 == "ERROR" {print $3}' app.log | sort | uniq -c   # quick interactive version
bash -x report.sh app.log 2>trace.txt   # trace to a file
bash report.sh /nope; echo $?           # prove the failure path
: > empty.log; bash report.sh empty.log; echo $?   # prove the quiet path""",
        failures=(
            ("The report exits 1 on days with no errors", "Run it on a log without ERROR lines", "Accept the no-match status only, or count with awk which succeeds anyway"),
            ("Services are counted under the wrong field on some lines", "Inspect lines with repeated spaces", "Split on whitespace with awk instead of cut on a single space"),
            ("Two runs on the same data produce different line order", "Entries with equal counts swap places", "Add a second sort key so ties are ordered by name"),
            ("The emailed report contains customer data", "Read the output for message text or identifiers", "Report only aggregated counts and leave details in the access-controlled log"),
        ),
        real="""A report like this often becomes an early warning: run by a systemd timer, mailed or posted to chat, and then relied upon. The durable version is a log pipeline (Loki, Elasticsearch or Splunk) with a query and an alert on error rate per service, because it covers all hosts, survives rotation and keeps history. Until then, ship the script through Git with CI tests, run it as an unprivileged user that can read only those logs, and alert if no report arrived, since silence is easy to mistake for a good day. When the log format changes, the parser must change with it; ask application teams for structured JSON.""",
        quiz=(
            ("Why is a blanket || true on the grep a poor fix?", "It also hides a failure to read the file", ("It makes grep print nothing", "It changes the sort order", "It disables set -u"), "Allow only the status you expect."),
            ("Why test column two with awk instead of grepping for ERROR?", "Messages containing the word ERROR would be miscounted", ("grep cannot read log files", "awk does not need the file to exist", "grep cannot be used in pipelines"), "Match the field, not the line."),
            ("What should the script produce for a log with no errors?", "An empty report and exit status 0", ("A non-zero status and a warning", "The whole log file", "An exit status of 3"), "No errors is a successful result."),
        ),
    ),
    "track-shell-scheduled-backup": Entry(
        explain="""The lesson proves a scheduled archive exists. A backup is only proven when it restores, and several things separate the two.

**Consistency.** `tar` of files that change while being read can capture a mix of before and after; GNU tar warns "file changed as we read it" and exits 1. Databases must be dumped with their own tool or snapshotted while quiesced.

**Atomic output.** Writing straight to `app.tgz` destroys yesterday's good copy the moment today's run starts. Write to a temporary name in the same directory and rename after success, and keep several dated generations with a retention rule.

**Location.** An archive on the same disk or host dies with it. A common guide is 3-2-1: three copies, on two kinds of storage, one off site. Ransomware makes an immutable or offline copy important too.

**Verification.** `tar -tzf` shows the archive is readable; a checksum detects later corruption; only a restore into a scratch location, on a schedule, shows that the content and permissions are what the application needs.

**Scheduling.** `OnCalendar=daily` means midnight, so every host fires together; `RandomizedDelaySec=` spreads them. `Persistent=true` runs a missed job after downtime. A `oneshot` service that fails is visible in `systemctl --failed`, and `OnFailure=` can start a notification unit. systemd will not start a second copy while the first is still running.

**Security.** An archive of `/srv/app` may hold secrets: restrict the directory to root (`umask 077`), and encrypt before it leaves the host.""",
        diagram="""app-backup.timer (daily + random delay)
  -> app-backup.service (oneshot, umask 077)
       tar -> app-DATE.tgz.partial -> verify -> rename -> app-DATE.tgz
       -> sha256 -> copy off host -> prune old generations
  OnFailure -> notify      monitoring: age of newest verified backup""",
        example="""Harden the script and prove a restore.

Illustrative output (not captured from a live system):

```bash
$ cat /usr/local/bin/backup.sh
#!/usr/bin/env bash
set -euo pipefail
umask 077
dir=/var/backups; mkdir -p "$dir"
out=$dir/app-$(date +%F).tgz
tar -czf "$out.partial" -C /srv app
tar -tzf "$out.partial" >/dev/null
mv "$out.partial" "$out"
find "$dir" -name 'app-*.tgz' -mtime +14 -delete
logger -t backup "ok $out $(stat -c %s "$out") bytes"
$ sudo systemctl start app-backup.service && journalctl -t backup -n 1 -o cat
ok /var/backups/app-2026-12-29.tgz 214 bytes
$ d=$(mktemp -d); sudo tar -xzf /var/backups/app-2026-12-29.tgz -C "$d" && sudo diff -r /srv/app "$d/app" && echo restore-ok
restore-ok
```

`-C /srv app` stores relative paths, so a restore goes wherever you choose instead of overwriting the live directory. Pruning runs only after a new good archive exists, because `set -e` stops the script earlier on failure; repeated failures therefore never delete the last good copies.""",
        commands="""systemctl list-timers app-backup.timer     # last and next run
systemctl status app-backup.service         # result of the last run
journalctl -u app-backup.service -n 20      # its output
systemd-analyze calendar daily              # what the schedule expression means
tar -tzf /var/backups/app.tgz | head        # list without extracting
sha256sum /var/backups/*.tgz > SHA256SUMS   # detect later corruption""",
        failures=(
            ("tar reports file changed as we read it and exits 1", "journalctl shows which path was being written", "Snapshot or quiesce the data, or use the application's own dump tool"),
            ("Yesterday's archive is gone after today's run failed", "The script writes directly over the previous file name", "Write to a partial file, then rename, and keep dated generations"),
            ("The backup volume fills up", "du on the backup directory shows months of archives", "Add a retention step that prunes old archives after a successful run"),
            ("The timer is enabled but nothing has run for days", "systemctl list-timers shows no next time and is-active is inactive", "Enable and start the timer unit, not only the service"),
        ),
        real="""Enterprise backup is normally a product (Commvault, Veeam, NetBackup, a cloud backup service) with central scheduling, catalogues, retention policies and immutability; a script like this produces the consistent dump that the product then collects, or covers a small case. Ownership is explicit: each system has a recovery point objective and recovery time objective, and restore tests are run and recorded against them. Prometheus alerts on the age of the last success, using a textfile collector metric written by the script. Ansible installs the script and units. The incident that teaches this is always the same: jobs green for a year, and the first restore attempt finds empty or unusable archives.""",
        quiz=(
            ("What proves a backup is usable?", "A successful test restore", ("A zero exit status from the job", "The timer being enabled", "The file having a recent date"), "Only a restore exercises the content."),
            ("Why rename from a partial file at the end?", "A failed run then cannot damage the previous good copy", ("Renaming compresses the archive", "tar cannot write files ending in tgz", "It makes the timer run sooner"), "The final name only ever holds complete archives."),
            ("What does Persistent=true do in a timer?", "Runs a missed job after the machine was off", ("Keeps the service running forever", "Restarts the service after failure", "Saves the archive permanently"), "It catches up once after downtime."),
        ),
    ),
}
