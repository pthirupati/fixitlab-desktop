"""Worked examples, troubleshooting and working practice for the short delivery, data and programming guides.

These guides explained their subject but showed nothing run and nothing broken. Names and data are FixitLab's.
"""
from __future__ import annotations

from dataclasses import replace

from .entry import Entry

_NOTE = "Illustrative output (not captured from a live system):"


def _session(lang: str, code: str, after: str) -> str:
    return f"{_NOTE}\n\n```{lang}\n{code.strip()}\n```\n\n{after.strip()}"


def _guide(explain: str, task: str, code: str, after: str, failures: tuple, real: str, lang: str = "bash") -> Entry:
    return Entry(explain=explain, example=f"{task}\n\n{_session(lang, code, after)}", failures=failures, real=real, quiz=())


ENTRIES: dict[str, Entry] = {
    # ------------------------------------------------------------------ Ansible
    "ansible-inventories-and-ad-hoc-commands": _guide(
        "Ansible builds the list of targets from the inventory before it connects anywhere. Host patterns such as `web`, "
        "`web:&prod` (in both) or `all:!db` (everything except) are evaluated against that list, and variables are merged "
        "from `group_vars` and `host_vars`, with the more specific source winning. An ad-hoc command then runs one module "
        "once on each matched host over SSH.",
        "Before changing anything, confirm which hosts a pattern selects and that they answer.",
        """
$ cat inventory.ini
[web]
web01.fixitlab.internal
web02.fixitlab.internal

[db]
db01.fixitlab.internal
$ ansible web -i inventory.ini --list-hosts
  hosts (2):
    web01.fixitlab.internal
    web02.fixitlab.internal
$ ansible web -i inventory.ini -m ansible.builtin.command -a "systemctl is-active nginx"
web01.fixitlab.internal | CHANGED | rc=0 >>
active
web02.fixitlab.internal | FAILED | rc=3 >>
inactive
""",
        "`--list-hosts` costs nothing and catches a wrong pattern. `command` always reports `CHANGED` because Ansible cannot "
        "know whether a command altered anything, and a non-zero exit status marks the host failed even when the command was only a question.",
        (("`Could not match supplied host pattern`", "`ansible-inventory -i inventory.ini --graph`", "Fix the group name, or point `-i` at the right file"),
         ("A pipe or redirect in `-a` is treated as an argument", "The module in use is `command`", "Use the `shell` module, and only when a shell feature is needed"),
         ("Variables have unexpected values", "`ansible-inventory --host web01.fixitlab.internal`", "Find the `group_vars` or `host_vars` file that overrides them")),
        "In production, ad-hoc commands are for questions: disk space, service state, package versions. A change that must be "
        "repeated or reviewed goes into a playbook in version control."),
    "ansible-playbooks-and-tasks": _guide(
        "A playbook is a list of plays; each play maps a host pattern to an ordered list of tasks. Ansible runs one task on "
        "all hosts before starting the next, and a host that fails drops out of the rest of the play. Handlers run once, at "
        "the end of the play, and only when a task that notifies them reported a change.",
        "Install and configure a web server, then run the same playbook again.",
        """
$ cat web.yml
- hosts: web
  become: true
  tasks:
    - name: nginx is installed
      ansible.builtin.package:
        name: nginx
        state: present
    - name: site is configured
      ansible.builtin.template:
        src: site.conf.j2
        dest: /etc/nginx/conf.d/site.conf
      notify: reload nginx
  handlers:
    - name: reload nginx
      ansible.builtin.service:
        name: nginx
        state: reloaded
$ ansible-playbook -i inventory.ini web.yml
PLAY RECAP
web01.fixitlab.internal : ok=4  changed=3  unreachable=0  failed=0
$ ansible-playbook -i inventory.ini web.yml
PLAY RECAP
web01.fixitlab.internal : ok=3  changed=0  unreachable=0  failed=0
""",
        "The second run changes nothing and the handler does not fire. A playbook that keeps reporting changes has a task that "
        "describes an action rather than a state.",
        (("The handler never runs", "The notifying task reports `ok`, not `changed`", "Nothing changed; restart by hand once, or use `--force-handlers` after a failed run"),
         ("`ERROR! ... mapping values are not allowed`", "`ansible-playbook --syntax-check web.yml`", "Quote values that contain `: ` and check the indentation"),
         ("One host is skipped from the middle of the play on", "The first `fatal:` line for that host", "Fix that task; later tasks were never attempted on it")),
        "In production, playbooks are reviewed like code, tried with `--check --diff` against a few hosts, and rolled out in "
        "batches with `serial` so that a mistake stops before it reaches every server."),
    "ansible-roles-variables-and-templates": _guide(
        "A role is a directory with a fixed layout (`tasks`, `handlers`, `templates`, `defaults`, `vars`) that Ansible loads "
        "by name. Values in `defaults/main.yml` are the weakest and are meant to be overridden; `vars/main.yml` is much "
        "stronger. Templates are rendered by Jinja2 on the control machine and then copied to the host.",
        "Override one default for a single group and check the rendered file before it is written.",
        """
$ cat roles/web/defaults/main.yml
web_port: 80
$ cat group_vars/staging.yml
web_port: 8080
$ cat roles/web/templates/site.conf.j2
server { listen {{ web_port }}; server_name {{ inventory_hostname }}; }
$ ansible-playbook -i inventory.ini site.yml --limit staging --check --diff
--- before: /etc/nginx/conf.d/site.conf
+++ after: /etc/nginx/conf.d/site.conf
-server { listen 80; server_name stage01.fixitlab.internal; }
+server { listen 8080; server_name stage01.fixitlab.internal; }
""",
        "The diff shows the effect of the group variable without touching the host. Read it before every run that changes configuration.",
        (("`'web_port' is undefined`", "Which file is meant to define it for this host", "Add a default in the role and override it in `group_vars`"),
         ("An override has no effect", "Whether the role sets it in `vars/main.yml`", "Move the value to `defaults/main.yml`"),
         ("The service fails after a template change", "The rendered file on the host", "Add `validate:` to the template task where the program can check a file")),
        "In production, roles are versioned and shared between teams, so their defaults act as an interface: document each one "
        "and avoid renaming it without a transition."),
    # ------------------------------------------------------------------ Cybersecurity
    "linux-hardening-ssh-security": _guide(
        "`sshd` reads its configuration when it starts or reloads, and for most keywords the first value it reads wins. "
        "Distributions include `/etc/ssh/sshd_config.d/*.conf` near the top of the main file, so a drop-in can override a "
        "line you are editing further down. The effective configuration, not any one file, is what matters.",
        "Turn off password logins and prove the setting the server will actually use.",
        """
$ sudo sshd -T | grep -i '^passwordauthentication'
passwordauthentication yes
$ cat /etc/ssh/sshd_config.d/10-hardening.conf
PasswordAuthentication no
PermitRootLogin no
$ sudo sshd -t && sudo systemctl reload sshd
$ sudo sshd -T | grep -Ei '^(passwordauthentication|permitrootlogin)'
permitrootlogin no
passwordauthentication no
""",
        "`sshd -t` checks the syntax before the reload, and `sshd -T` prints the merged result. Keep the current session open "
        "and log in from a second one before you disconnect. On Debian and Ubuntu the unit is called `ssh`.",
        (("The edit has no effect", "`sshd -T` and the files in `sshd_config.d`", "Change the file that is read first, then reload"),
         ("Key login is refused", "`journalctl -u sshd` on the server", "Correct ownership and permissions of the home directory, `.ssh` and `authorized_keys`"),
         ("Locked out after hardening", "Whether any key or console path was tested", "Use the console to restore the file; test in a second session next time")),
        "In production, SSH settings are applied by configuration management so that every server matches, administrators use "
        "their own accounts with `sudo`, and failed logins are collected centrally."),
    "owasp-top-10-web-app-security": _guide(
        "Most items on the list share one cause: the server trusts something the client controls. An identifier in a URL, a "
        "form field placed into a query, or a hidden price can all be changed. The defence is to check permission on every "
        "request on the server and to pass data separately from code.",
        "Check for broken access control with two accounts you are allowed to use, against your own test system.",
        """
$ curl -s -o /dev/null -w '%{http_code}\\n' -H "Authorization: Bearer $ASHA_TOKEN" https://shop.fixitlab.internal/api/orders/1001
200
$ curl -s -o /dev/null -w '%{http_code}\\n' -H "Authorization: Bearer $RAVI_TOKEN" https://shop.fixitlab.internal/api/orders/1001
200
""",
        "Order 1001 belongs to Asha, so the second answer should be `403` or `404`. The handler looks the order up by id only. "
        "The fix is to include the signed-in user in the query (`WHERE id = ? AND owner_id = ?`) and to add this case to the tests. "
        "Test only systems you have permission to test.",
        (("A user can read another user's record", "Request the same URL with a second account", "Check ownership on the server for every object"),
         ("A quote character in a search box causes a server error", "The query in the server log", "Use parameterised queries, never string concatenation"),
         ("Script from a comment runs in another browser", "View the page source around the comment", "Encode on output and add a Content-Security-Policy")),
        "In production, these checks belong in code review and automated tests, with dependency scanning for known "
        "vulnerabilities and logs that record refused requests so that probing is noticed."),
    "nmap-network-reconnaissance-intro": _guide(
        "Nmap sends probes and reads what comes back. A TCP SYN answered by SYN/ACK means `open`, by RST means `closed`, and "
        "silence or an ICMP unreachable means `filtered`, which usually points to a firewall. `-sV` then talks to open ports "
        "to identify the service. Scan only hosts you are authorised to scan.",
        "Compare what a server offers with what it is supposed to offer.",
        """
$ nmap -p 22,80,443,3306 web01.fixitlab.internal
PORT     STATE    SERVICE
22/tcp   open     ssh
80/tcp   open     http
443/tcp  closed   https
3306/tcp filtered mysql
""",
        "`closed` on 443 says the host answered but nothing listens there, so look at the web server. `filtered` on 3306 says a "
        "firewall dropped the probe, which is what you want for a database port on a web server.",
        (("`Host seems down`", "Whether ping is blocked on the path", "Add `-Pn` for a host you know exists and may scan"),
         ("Every port is `filtered`", "Firewall rules and the route to the host", "Scan from an allowed network or open the required rule"),
         ("A scan takes a very long time", "How many ports and hosts were requested", "Limit with `-p` and scan smaller ranges")),
        "In production, scans are agreed in advance, run from a known address, and compared with the previous result so that a "
        "newly opened port is investigated and recorded."),
    # ------------------------------------------------------------------ Data science
    "data-wrangling-python-standard-library": _guide(
        "`csv` reads every field as text and `DictReader` takes the names from the first row. Types, missing values and stray "
        "spaces are yours to handle, and handling them explicitly is the useful part: a row you skip should be counted, not lost.",
        "Total sales per region from a file with one bad row.",
        """
$ cat sales.csv
region,amount
north,120.50
south,
North ,30
$ cat total.py
import csv
from collections import defaultdict
totals, skipped = defaultdict(float), 0
with open("sales.csv", newline="") as f:
    for row in csv.DictReader(f):
        region = row["region"].strip().lower()
        try:
            amount = float(row["amount"])
        except ValueError:
            skipped += 1
            continue
        totals[region] += amount
print(dict(totals), "skipped:", skipped)
$ python3 total.py
{'north': 150.5} skipped: 1
""",
        "`North ` and `north` were one region only because the key was normalised. `south` does not appear at all, and the skipped "
        "count is the only sign of it, so report that number with the result.",
        (("`KeyError` on a column that is visible in the file", "`print(reader.fieldnames)`", "Open with `encoding=\"utf-8-sig\"` to drop a byte order mark, or strip the names"),
         ("Blank lines appear between written rows", "How the output file was opened", "Pass `newline=\"\"` to `open`"),
         ("The same category appears twice", "`repr()` of both values", "Normalise case and whitespace before grouping")),
        "In production, a cleaning script records how many rows it read, changed and rejected, keeps the original file untouched, "
        "and fails loudly when the rejected share jumps."),
    "sql-for-analytics-group-by-window-functions": _guide(
        "`GROUP BY` folds rows into one per group. A window function keeps every row and adds a value computed over related rows. "
        "`WHERE` filters before grouping, `HAVING` after, and window functions are evaluated later still, so filter on their "
        "result from an outer query.",
        "Show each order with its customer's total and the order's rank within that customer.",
        """
$ sqlite3 shop.db "SELECT customer, amount,
    SUM(amount) OVER (PARTITION BY customer) AS total,
    RANK() OVER (PARTITION BY customer ORDER BY amount DESC) AS pos
  FROM orders ORDER BY customer, pos"
asha|90|150|1
asha|60|150|2
ravi|40|40|1
""",
        "Both of Asha's rows carry the same total while staying separate rows, which a plain `GROUP BY` cannot do.",
        (("Totals are too large after a join", "Count rows before and after joining", "Aggregate each side first, or join on the full key"),
         ("`NULL` rows vanish from a condition", "`SELECT ... WHERE col IS NULL`", "Handle missing values with `IS NULL` or `COALESCE`"),
         ("A running total jumps for tied rows", "Whether the `ORDER BY` values repeat", "Add a unique column to the order, or use a `ROWS` frame")),
        "In production, a report query is checked against a hand-counted sample, and its definition of each measure is written "
        "down so that two dashboards do not report different revenue."),
    "from-data-to-dashboard-aggregation-chart-choice": _guide(
        "A dashboard number is an aggregation over a time window and a set of rows, and changing any of the three changes the "
        "answer. Choose the chart from the question: a line for change over time, bars for comparing categories, a single value "
        "for the current state, a histogram for spread.",
        "Check what an average hides before putting it on a dashboard.",
        """
$ python3 -c "import statistics as s; t=[110,120,130,120,2400]; print(s.mean(t), s.median(t), max(t))"
576 120 2400
""",
        "One slow request lifts the mean to 576 ms although four of five took about 120 ms. Show the median and a high "
        "percentile together: one describes the typical request, the other the worst experience.",
        (("A trend changes when the window changes", "Bucket size and partial last bucket", "Exclude the incomplete period and label the window"),
         ("Two panels disagree on the same measure", "The filters behind each query", "Define the measure once and reuse it"),
         ("A bar chart exaggerates a small difference", "Where the value axis starts", "Start bar axes at zero")),
        "In production, each panel has an owner and answers a question someone acts on; panels nobody reads are removed, and "
        "definitions are kept beside the dashboard."),
    # ------------------------------------------------------------------ DevOps
    "cicd-first-github-actions-pipeline": _guide(
        "A push or pull request starts a workflow. Each job gets a fresh machine, so nothing carries over between jobs unless "
        "you upload it as an artifact or cache it. Steps in one job run in order, and the first failing step stops the job.",
        "Find out why a run failed from the command line.",
        """
$ gh run list --limit 2
STATUS  TITLE                WORKFLOW  BRANCH     EVENT         ID
X       Add price rounding   tests     rounding   pull_request  8812
✓       Update readme        tests     main       push          8809
$ gh run view 8812 --log-failed
test  Run pytest  FAILED tests/test_price.py::test_rounds_half_up - assert 2.67 == 2.68
""",
        "`--log-failed` shows only the failing step. Reproduce that test locally before changing anything in the workflow.",
        (("The workflow does not start", "The file path and the `on:` block", "Keep it in `.github/workflows/` and check the branch filters"),
         ("It passes locally and fails in CI", "Versions, environment variables and files not committed", "Pin versions and commit the lock file"),
         ("A secret is empty in a pull request", "Whether the branch comes from a fork", "Do not give forks secrets; run those steps after merge")),
        "In production, the main branch requires the checks to pass, third-party actions are pinned to a commit, and tokens get "
        "the least permission the job needs."),
    "infrastructure-as-code-basics": _guide(
        "A declarative tool compares three things: your files, its record of what it created (state), and what really exists. "
        "The plan is the difference, and applying it moves reality towards the files. A change made by hand shows up as drift "
        "at the next plan.",
        "Read a plan before applying it.",
        """
$ terraform plan
  # aws_instance.web will be updated in-place
  ~ instance_type = "t3.small" -> "t3.micro"

Plan: 0 to add, 1 to change, 0 to destroy.
""",
        "Nobody edited this line in the files recently, so someone resized the instance by hand. Decide which is right: record "
        "`t3.small` in the code, or let the apply undo the manual change.",
        (("A plan wants to replace a resource", "The attribute marked `forces replacement`", "Change approach, or schedule the replacement"),
         ("`Error acquiring the state lock`", "Whether another run is active", "Wait for it; force-unlock only when you know it is dead"),
         ("Resources exist but the tool creates them again", "`terraform state list`", "Import them into state instead of creating duplicates")),
        "In production, state is stored remotely with locking, plans are reviewed in the pull request, and applies run from "
        "the pipeline rather than from a laptop."),
    "observability-fundamentals-metrics-logs-alerts": _guide(
        "Metrics are cheap numbers over time that tell you something is wrong; logs are detailed events that help say why; "
        "traces show where the time went. An alert should fire on a symptom users feel, and stay quiet long enough to ignore "
        "a single bad sample.",
        "Move from an error-rate symptom to the cause.",
        """
$ curl -s http://web01.fixitlab.internal:9100/metrics | grep '^node_filesystem_avail_bytes.*mountpoint="/var"'
node_filesystem_avail_bytes{device="/dev/sdb1",fstype="xfs",mountpoint="/var"} 0
$ journalctl -u nginx -n 1 --no-pager
Jan 02 10:14:07 web01 nginx[812]: [crit] write() to "/var/log/nginx/access.log" failed (28: No space left on device)
""",
        "The metric shows that the filesystem is full and the log shows what that broke. Alert on predicted exhaustion so the "
        "next one is handled before requests fail.",
        (("An alert fires and clears repeatedly", "The evaluation window and threshold", "Require the condition to hold (`for:`) before firing"),
         ("A target shows no data", "Whether the scrape itself succeeds (`up == 0`)", "Alert on the missing target as well as on its values"),
         ("Queries are slow and storage grows fast", "Labels with many distinct values", "Remove user ids and request ids from metric labels")),
        "In production, every paging alert names its runbook and owner, and after an incident the team asks which signal "
        "would have shown it sooner."),
    # ------------------------------------------------------------------ Git
    "git-everyday-workflow-add-commit-branch-merge": _guide(
        "A commit is a snapshot with a parent. A branch is a movable name for one commit. `git add` copies content into the "
        "index, and `git commit` records the index, not the working tree.",
        "Make a change on a branch and merge it back.",
        """
$ git switch -c fix-typo
Switched to a new branch 'fix-typo'
$ git commit -am "Fix typo in banner"
[fix-typo 7c1d9a2] Fix typo in banner
 1 file changed, 1 insertion(+), 1 deletion(-)
$ git switch main
Switched to branch 'main'
$ git merge fix-typo
Updating 41af0b3..7c1d9a2
Fast-forward
""",
        "`Fast-forward` means `main` had no new commits, so Git only moved the name. Note that `commit -a` includes changes to "
        "tracked files only; new files still need `git add`.",
        (("A new file is missing from the commit", "`git status` under `Untracked files`", "`git add` it, then commit"),
         ("`CONFLICT (content)` during a merge", "`git status` for the unmerged files", "Edit the markers, `git add` the files, then commit"),
         ("Commits were made on `main` by mistake", "`git log --oneline -3`", "Create a branch here, then reset `main` to the remote if nothing was pushed")),
        "In production, work reaches the main branch through a reviewed pull request, and small commits with clear messages "
        "make it possible to find and revert one change."),
    "git-rebase-and-resolving-merge-conflicts": _guide(
        "Rebase takes your commits and replays them, one at a time, on a new base. Each replayed commit is a new commit with a "
        "new id. During a rebase `ours` is the branch you are replaying onto and `theirs` is your own commit, the reverse of "
        "what many people expect.",
        "Update a feature branch and resolve one conflict.",
        """
$ git rebase main
Auto-merging config.yml
CONFLICT (content): Merge conflict in config.yml
error: could not apply 9b2e4d1... Raise request timeout
$ cat config.yml
<<<<<<< HEAD
timeout: 20
=======
timeout: 60
>>>>>>> 9b2e4d1 (Raise request timeout)
$ git add config.yml
$ git rebase --continue
Successfully rebased and updated refs/heads/timeouts.
""",
        "Before `git add`, edit the file to the value that should win and remove all three marker lines. `git rebase --abort` "
        "returns the branch to where it started.",
        (("The same conflict appears at several commits", "How many commits are being replayed", "Squash related commits first, or enable `git rerere`"),
         ("A push is rejected after rebasing", "`git status` shows diverged", "`git push --force-with-lease` on your own branch only"),
         ("Marker lines end up in a commit", "`git diff --check`", "Remove the markers and amend before pushing")),
        "In production, teams agree which branches may be rewritten. A shared branch is merged, not rebased, so that nobody "
        "else's history disappears."),
    "git-undoing-mistakes-reset-revert-reflog": _guide(
        "`reset` moves a branch name, `revert` adds a commit that undoes an earlier one, and `restore` changes files. The "
        "reflog records where `HEAD` has been, so a commit that no branch names can usually still be recovered for some weeks.",
        "Recover a commit lost by a hard reset.",
        """
$ git reset --hard HEAD~1
HEAD is now at 41af0b3 Update readme
$ git reflog -2
41af0b3 HEAD@{0}: reset: moving to HEAD~1
7c1d9a2 HEAD@{1}: commit: Fix typo in banner
$ git branch rescued 7c1d9a2
$ git log --oneline -1 rescued
7c1d9a2 Fix typo in banner
""",
        "Committed work came back. Changes that were never added or committed would not: `reset --hard` discards them for good.",
        (("A bad commit is already pushed", "Whether others have pulled the branch", "`git revert` it instead of rewriting history"),
         ("Reverting a merge fails", "The parents with `git show`", "Give the mainline with `git revert -m 1`"),
         ("The wrong files were staged", "`git status`", "`git restore --staged <file>` keeps the edits and unstages them")),
        "In production, protected branches refuse force pushes, so fixes are reverts with a clear message, which also leaves "
        "a record for the incident review."),
    # ------------------------------------------------------------------ MySQL
    "mysql-getting-started-databases-tables-crud": _guide(
        "The server checks an account as a user name together with the host it connects from. Tables in InnoDB are stored in "
        "primary key order, and with autocommit on each statement is its own transaction unless you open one.",
        "Change data safely inside a transaction.",
        """
$ mysql shop
mysql> START TRANSACTION;
Query OK, 0 rows affected (0.00 sec)
mysql> UPDATE products SET price = price * 1.1;
Query OK, 240 rows affected (0.01 sec)
mysql> ROLLBACK;
Query OK, 0 rows affected (0.01 sec)
""",
        "240 rows is every product: the `WHERE` clause was forgotten, and the rollback undid it. Read the row count before you commit.",
        (("`ERROR 1045 (28000): Access denied`", "`SELECT user, host FROM mysql.user`", "Create or grant the account for the host you connect from"),
         ("`ERROR 1452` when inserting", "Whether the referenced row exists", "Insert the parent row first"),
         ("Accented text is garbled", "The character set of table and connection", "Use `utf8mb4` for both")),
        "In production, applications use their own account with only the rights they need, backups are restored regularly to "
        "prove they work, and bulk changes are rehearsed on a copy."),
    "mysql-joins-and-indexes-explained": _guide(
        "A join reads one table and looks up matches in the next. Without an index on the joined column each lookup scans the "
        "whole table. A composite index is usable from its leftmost column onwards.",
        "Use `EXPLAIN` before and after adding an index.",
        """
$ mysql shop -e "EXPLAIN SELECT * FROM orders WHERE customer_id = 7\\G" | grep -E 'type|key:|rows'
         type: ALL
          key: NULL
         rows: 98214
$ mysql shop -e "CREATE INDEX idx_orders_customer ON orders (customer_id)"
$ mysql shop -e "EXPLAIN SELECT * FROM orders WHERE customer_id = 7\\G" | grep -E 'type|key:|rows'
         type: ref
          key: idx_orders_customer
         rows: 12
""",
        "`ALL` is a full scan. After the index the server expects to read 12 rows. The row figure is an estimate, not a count.",
        (("An index exists but is not used", "Whether the column is wrapped in a function", "Compare the bare column with a computed range"),
         ("A left join behaves like an inner join", "Conditions on the right table in `WHERE`", "Move them into the `ON` clause"),
         ("Writes became slower", "How many indexes the table has", "Drop indexes that no query uses")),
        "In production, the slow query log decides which indexes are worth adding, and large indexes are created with the "
        "effect on writes and replication lag in mind."),
    # ------------------------------------------------------------------ Node.js
    "nodejs-fundamentals-runtime-modules-npm": _guide(
        "Node.js runs JavaScript on one main thread with an event loop; file and network work is handed off and its callback "
        "queued. A file is either CommonJS (`require`) or an ES module (`import`), decided by its extension and by `type` in "
        "`package.json`.",
        "See the order in which synchronous and queued work runs.",
        """
$ cat order.js
console.log("start");
setTimeout(() => console.log("timer"), 0);
Promise.resolve().then(() => console.log("promise"));
console.log("end");
$ node order.js
start
end
promise
timer
""",
        "All synchronous code runs first, then promise callbacks, then timers, even with a delay of zero.",
        (("`Cannot use import statement outside a module`", "`type` in `package.json`", "Set `\"type\": \"module\"` or use the `.mjs` extension"),
         ("`Cannot find module`", "Whether the package is listed and installed", "`npm install`, and check relative paths start with `./`"),
         ("Builds differ between machines", "Whether the lock file is committed", "Commit it and use `npm ci` in automation")),
        "In production, the Node.js version is pinned to a supported release, dependencies are audited, and nothing that "
        "blocks the event loop runs in request handling."),
    "nodejs-async-and-building-an-http-api": _guide(
        "`await` pauses one function, not the process. A rejected promise that nobody handles ends the process in current "
        "versions. Request bodies arrive in pieces, and input from the client must be validated before use.",
        "Test an endpoint with good and bad input.",
        """
$ curl -i -X POST localhost:3000/items -d '{"name":"cable"}'
HTTP/1.1 201 Created

{"id":1,"name":"cable"}
$ curl -i -X POST localhost:3000/items -d 'not json'
HTTP/1.1 400 Bad Request

{"error":"body must be JSON"}
""",
        "The second request matters as much as the first. A server that calls `JSON.parse` outside `try` would crash or answer "
        "`500`. Headers are shortened here.",
        (("`EADDRINUSE`", "Which process holds the port", "Stop it or listen on another port"),
         ("A request never finishes", "A code path that sends no response", "End every branch, including errors"),
         ("The process exits on one failed call", "The stack trace for an unhandled rejection", "Catch errors around `await` in each handler")),
        "In production, services set timeouts on outgoing calls, limit request size, log with a request id and finish work in "
        "progress before shutting down."),
    # ------------------------------------------------------------------ PostgreSQL
    "postgresql-sql-basics": _guide(
        "A statement goes to a server process that parses it, plans it and runs it. Identifiers that are not quoted fold to "
        "lower case, strings use single quotes, and `NULL` means unknown, so comparisons with it are never true.",
        "Find the rows that have no value.",
        """
$ psql shop -c "SELECT count(*) FROM customers WHERE phone = NULL"
 count
-------
     0
(1 row)
$ psql shop -c "SELECT count(*) FROM customers WHERE phone IS NULL"
 count
-------
    14
(1 row)
""",
        "The first query is valid SQL and silently wrong. Use `IS NULL` and `IS NOT NULL`.",
        (("`relation \"Orders\" does not exist`", "`\\dt` for the stored name", "Use lower case, or quote the exact name"),
         ("`column \"paid\" does not exist` for a text value", "The quotes around the value", "Use single quotes for strings"),
         ("A `NOT IN` query returns nothing", "Whether the list contains `NULL`", "Use `NOT EXISTS`")),
        "In production, changes to data are tried as a `SELECT` with the same `WHERE` first, and run inside a transaction so "
        "that a surprising row count can be rolled back."),
    "postgresql-querying-data-select-where-join-group-by": _guide(
        "The logical order is `FROM` and joins, `WHERE`, `GROUP BY`, `HAVING`, `SELECT`, `ORDER BY`, `LIMIT`. That order "
        "explains why a column alias works in `ORDER BY` but not in `WHERE`.",
        "Count orders per customer, including customers with none.",
        """
$ psql shop -c "SELECT c.name, count(o.id) AS orders FROM customers c LEFT JOIN orders o ON o.customer_id = c.id GROUP BY c.id, c.name ORDER BY orders DESC"
 name  | orders
-------+--------
 Asha  |      2
 Ravi  |      1
 Meena |      0
(3 rows)
""",
        "`count(o.id)` counts matched orders, so Meena shows 0. `count(*)` would have shown 1 for her row of `NULL`s.",
        (("`must appear in the GROUP BY clause`", "Selected columns outside an aggregate", "Group by them or aggregate them"),
         ("Pages of results overlap", "Whether `ORDER BY` is unique", "Add the primary key as a final sort column"),
         ("Far more rows than expected", "The join condition", "Join on the complete key")),
        "In production, application queries name their columns instead of `SELECT *`, limit results, and pass values as "
        "parameters."),
    "postgresql-getting-started-psql-and-tables": _guide(
        "One server holds several databases; each has schemas, and an unqualified name is looked up along `search_path`. "
        "`psql` commands that start with a backslash are handled by the client, not the server.",
        "Create a table and inspect what was made.",
        """
$ psql shop -c "CREATE TABLE products (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, name text NOT NULL, price numeric(10,2) CHECK (price >= 0))"
CREATE TABLE
$ psql shop -c "INSERT INTO products (name, price) VALUES ('cable', -1)"
ERROR:  new row for relation "products" violates check constraint "products_price_check"
""",
        "The constraint refused a bad row whichever program sent it. Check in `psql` with `\\d products`.",
        (("`Peer authentication failed`", "How you connect and `pg_hba.conf`", "Connect over TCP with `-h` and a password, or use the matching system user"),
         ("`permission denied for schema public`", "Grants on the schema", "Create a schema for the application or grant `CREATE`"),
         ("A command does nothing", "Whether the prompt ends in `-#`", "Finish the statement with a semicolon")),
        "In production, schema changes are written as migrations, reviewed, and applied the same way in every environment."),
    "postgresql-window-functions-and-ctes": _guide(
        "A common table expression names a query result for the statement that follows. Window functions compute over a "
        "frame of related rows without merging them. With `ORDER BY` and no explicit frame, tied rows are added together.",
        "Keep only the latest order per customer.",
        """
$ psql shop -c "WITH ranked AS (SELECT *, row_number() OVER (PARTITION BY customer_id ORDER BY placed_at DESC, id DESC) AS n FROM orders) SELECT customer_id, id FROM ranked WHERE n = 1 ORDER BY customer_id"
 customer_id | id
-------------+----
           1 | 31
           2 | 27
(2 rows)
""",
        "The filter on `n` sits outside the CTE because window results do not exist yet when `WHERE` runs in the same query.",
        (("`window functions are not allowed in WHERE`", "Where the condition is written", "Move it to an outer query"),
         ("A different row wins on each run", "Ties in the window `ORDER BY`", "Add a unique tie-breaker"),
         ("A recursive query never ends", "Whether the data contains a cycle", "Track visited ids or use the `CYCLE` clause")),
        "In production, a CTE chain is a readable way to build a report in checked steps; run each step alone while developing."),
    "postgresql-indexes-and-explain-faster-queries": _guide(
        "The planner estimates costs from table statistics and picks the cheapest plan. A sequential scan is right when most "
        "rows are needed. `EXPLAIN ANALYZE` really runs the statement, so wrap a write in a transaction you roll back.",
        "Compare estimated and actual rows after adding an index.",
        """
$ psql shop -c "EXPLAIN ANALYZE SELECT * FROM orders WHERE customer_id = 7"
 Seq Scan on orders  (cost=0.00..1834.00 rows=11 width=40) (actual time=0.020..9.310 rows=12 loops=1)
   Filter: (customer_id = 7)
$ psql shop -c "CREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id)"
CREATE INDEX
$ psql shop -c "EXPLAIN ANALYZE SELECT * FROM orders WHERE customer_id = 7"
 Index Scan using idx_orders_customer on orders  (cost=0.29..46.10 rows=11 width=40) (actual time=0.031..0.052 rows=12 loops=1)
""",
        "Estimates close to the actual count mean the statistics are good. A large gap is the first thing to fix, with `ANALYZE`. "
        "Some summary lines are omitted.",
        (("The estimate is far from the actual rows", "When the table was last analysed", "Run `ANALYZE` on the table"),
         ("`lower(email) = ...` ignores the index", "The indexed expression", "Create an index on `lower(email)`"),
         ("A concurrent index build failed", "`\\d table` shows it as `INVALID`", "Drop it and build it again")),
        "In production, `pg_stat_statements` shows which queries cost the most in total, and indexes are built concurrently "
        "to avoid blocking writes."),
    "postgresql-transactions-and-acid": _guide(
        "Readers see a snapshot and do not block writers. At the default `READ COMMITTED` each statement takes a new snapshot. "
        "Two writers of the same row wait for each other, and after an error the transaction accepts nothing but a rollback.",
        "Transfer an amount so that both updates happen or neither does.",
        """
$ psql shop
shop=# BEGIN;
BEGIN
shop=*# UPDATE accounts SET balance = balance - 50 WHERE id = 1;
UPDATE 1
shop=*# UPDATE accounts SET balance = balance + 50 WHERE id = 99;
UPDATE 0
shop=*# ROLLBACK;
ROLLBACK
""",
        "`UPDATE 0` is not an error: the destination account does not exist. Only checking the row count, then rolling back, "
        "kept the money from disappearing.",
        (("`current transaction is aborted`", "The first error above it", "`ROLLBACK`, fix that statement and start again"),
         ("`deadlock detected`", "The order in which rows are locked", "Lock rows in one consistent order and retry"),
         ("Tables keep growing", "`pg_stat_activity` for `idle in transaction`", "Close transactions promptly and set a timeout")),
        "In production, transactions are short, no user input or network call happens inside one, and code retries after a "
        "serialisation failure."),
    # ------------------------------------------------------------------ Python
    "python-fundamentals-for-beginners": _guide(
        "Python compiles a file to bytecode and runs it from top to bottom. A name refers to an object; the object has the type, "
        "the name does not. Blocks are defined by indentation. `input()` always returns text.",
        "Add two numbers a user typed, correctly.",
        """
$ cat add.py
a = input("first: ")
b = input("second: ")
print(a + b)
print(int(a) + int(b))
$ python3 add.py
first: 2
second: 3
23
5
""",
        "The first line joined two strings. Convert input to the type you mean before using it.",
        (("`IndentationError`", "Mixed tabs and spaces", "Use four spaces throughout"),
         ("`NameError: name 'x' is not defined`", "Spelling and the order of lines", "Assign the name before using it"),
         ("`TypeError: can only concatenate str`", "The types with `type()`", "Convert with `int()` or format with an f-string")),
        "In production, each project has its own virtual environment with recorded versions, and small scripts still check "
        "their input and exit with a non-zero status on failure."),
    "python-data-structures-lists-dicts-sets": _guide(
        "A list keeps order and finds a value by scanning. A dict and a set use hashing, so lookup stays fast as they grow, and "
        "their keys must be hashable. Assignment copies the reference, not the container.",
        "See two names change one list.",
        """
$ python3
>>> hosts = ["web01", "web02"]
>>> backup = hosts
>>> hosts.append("db01")
>>> backup
['web01', 'web02', 'db01']
>>> sorted(set(hosts) - {"db01"})
['web01', 'web02']
""",
        "`backup` was never a backup. `hosts.copy()` makes a separate list; nested containers need `copy.deepcopy`.",
        (("`KeyError`", "Which keys exist", "Use `.get(key, default)` when absence is normal"),
         ("Items are skipped while removing in a loop", "The list is changed during iteration", "Build a new list with a comprehension"),
         ("`TypeError: unhashable type: 'list'`", "What is used as a key", "Use a tuple")),
        "In production, the choice of structure decides speed: a membership test against a large list inside a loop is a common "
        "cause of a script that worked in testing and crawls on real data."),
    "python-functions-and-comprehensions": _guide(
        "A function creates a new local scope each time it runs. Default values are evaluated once, when `def` executes. A "
        "comprehension builds a whole list; a generator expression produces items one at a time.",
        "Reproduce the shared-default mistake.",
        """
$ python3
>>> def add(item, into=[]):
...     into.append(item)
...     return into
...
>>> add("a")
['a']
>>> add("b")
['a', 'b']
""",
        "Both calls used the same list. Write `into=None` and create the list inside the function.",
        (("A default keeps old values", "A list or dict default", "Default to `None`"),
         ("A function returns `None` unexpectedly", "A missing `return` on one branch", "Return on every path"),
         ("A generator is empty the second time", "Whether it was already consumed", "Create it again or store a list")),
        "In production, functions are small, take what they need as arguments and are tested; a comprehension with several "
        "conditions is rewritten as a loop when a reviewer has to puzzle over it."),
    "python-files-exceptions-and-modules": _guide(
        "`with` closes a file even when an error occurs. Exceptions travel up the call stack until something handles them, and "
        "a handler should name the errors it expects. Importing a module runs its top level once.",
        "Handle a missing file without hiding other errors.",
        """
$ cat load.py
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        print(json.load(f)["name"])
except FileNotFoundError as exc:
    sys.exit(f"no such file: {exc.filename}")
$ python3 load.py missing.json
no such file: missing.json
$ echo $?
1
""",
        "A file with bad JSON would still raise `JSONDecodeError` with a full traceback, which is what you want for a case you "
        "did not plan for.",
        (("`ModuleNotFoundError`", "Which interpreter is running", "Install into the same virtual environment"),
         ("`ImportError` from a circular import", "Two modules importing each other", "Move the shared part into a third module"),
         ("A local file shadows a library", "A file named like `json.py`", "Rename it")),
        "In production, errors are logged with enough context to act on, and a bare `except:` that swallows them is rejected "
        "in review."),
    # ------------------------------------------------------------------ React
    "react-fundamentals-components-jsx-props-state": _guide(
        "A component is a function from props and state to a description of the interface. Setting state asks React to call it "
        "again; React compares the result and updates the page. The state value inside one render does not change.",
        "Test a counter that should go up by two per click.",
        """
$ cat Counter.test.jsx
render(<Counter />);
fireEvent.click(screen.getByRole("button"));
expect(screen.getByRole("button").textContent).toBe("2");
$ npx vitest run Counter.test.jsx
AssertionError: expected '1' to be '2'
""",
        "The handler called `setCount(count + 1)` twice with the same `count`. `setCount(c => c + 1)` twice gives 2. The test "
        "file is shortened to its three relevant lines.",
        (("The screen does not update", "Whether the object or array was mutated", "Set a new object or array"),
         ("`Each child in a list should have a unique key`", "The `key` in the `map`", "Use a stable id, not the index"),
         ("`Too many re-renders`", "A setter called during rendering", "Call it from an event handler")),
        "In production, components are tested through what a user sees and does, and state is kept as close as possible to "
        "where it is used."),
    "react-hooks-effects-and-data-fetching": _guide(
        "An effect runs after rendering to synchronise with something outside React. Its dependency list says which values it "
        "uses, and its cleanup runs before the next run and on removal. Strict mode runs effects twice in development to "
        "expose missing cleanup.",
        "Find a request that an old render still applies.",
        """
$ npx vitest run Profile.test.jsx
AssertionError: expected 'Asha Rao' to be 'Ravi Kumar'
""",
        "The test changes the user id while the first request is still pending, and the slower old answer wins. Set a flag (or "
        "use `AbortController`) in the effect and ignore the result in the cleanup.",
        (("The effect loops forever", "A dependency created on each render", "Move it inside the effect or memoise it"),
         ("Stale values inside a timer", "The dependency list", "Include the value or use the updater form"),
         ("State shows data for the previous item", "Whether the cleanup cancels the request", "Ignore or abort the old request")),
        "In production, teams often use a data library for caching, retries and cancellation instead of writing these in each "
        "component."),
    # ------------------------------------------------------------------ SQLite
    "sqlite-getting-started-zero-config-database": _guide(
        "SQLite is a library that reads and writes one file; there is no server. A column type is a preference (affinity), not "
        "a strict rule, unless the table is declared `STRICT`, and foreign keys are enforced only when switched on per connection.",
        "See a text value accepted by an integer column, then refused.",
        """
$ sqlite3 shop.db "CREATE TABLE a(qty INTEGER); INSERT INTO a VALUES('many'); SELECT typeof(qty) FROM a"
text
$ sqlite3 shop.db "CREATE TABLE b(qty INTEGER) STRICT; INSERT INTO b VALUES('many')"
Error: stepping, cannot store TEXT value in INTEGER column b.qty (19)
""",
        "`STRICT` tables need SQLite 3.37 or later. The wording of the error differs a little between versions.",
        (("A new empty database appears", "The path given to `sqlite3`", "Use the full path; a wrong name creates a file"),
         ("Deleting a parent leaves orphans", "`PRAGMA foreign_keys`", "Set it to `ON` for every connection"),
         ("`no such table`", "`.tables` on the same file", "Open the file the application uses")),
        "In production, SQLite suits applications, devices and tests where one machine owns the data; back it up with "
        "`.backup`, not by copying a file that is being written."),
    "sqlite-transactions-constraints-and-performance": _guide(
        "Each write outside a transaction commits on its own and waits for the disk. One writer holds the lock at a time; in WAL "
        "mode readers continue while it writes.",
        "Handle a write while another process holds the lock.",
        """
$ sqlite3 shop.db "PRAGMA journal_mode=WAL"
wal
$ sqlite3 shop.db "UPDATE a SET qty = 1"
Error: stepping, database is locked (5)
$ sqlite3 shop.db "PRAGMA busy_timeout=5000; UPDATE a SET qty = 1"
5000
""",
        "The second command met another writer and gave up at once. With a busy timeout it waited for the lock and succeeded. "
        "Wording differs between versions.",
        (("Thousands of inserts take minutes", "Whether they run in one transaction", "Wrap them in `BEGIN` and `COMMIT`"),
         ("`database is locked`", "Long-open transactions", "Shorten writes and set `busy_timeout`"),
         ("A query scans the whole table", "`EXPLAIN QUERY PLAN`", "Add an index on the filtered column")),
        "In production, the WAL file is part of the database, so backups and moves must take that into account."),
}


# The written questions of each guide; the module quiz adds one per failure until there are five.
_QUIZ = {
    'ansible-inventories-and-ad-hoc-commands': (
        ('What does the host pattern web:&prod select?', 'Hosts that are in both web and prod', ('Hosts in web or prod', 'Hosts in web but not in prod', 'A group literally named web:&prod'), 'The ampersand means intersection.'),
        ('What is the safest first check of a host pattern?', 'Run it with --list-hosts', ('Run the change on all hosts', 'Restart the SSH service', 'Delete the group variables'), 'Listing hosts connects to nothing and changes nothing.'),
    ),
    'ansible-playbooks-and-tasks': (
        ('When does a handler run?', 'When a task that notifies it reports a change', ('Before the first task', 'On every run, changed or not', 'Only when a task fails'), 'Handlers react to change.'),
        ('What does running a playbook with --check do?', 'Reports what would change without changing it', ('Validates only the inventory', 'Runs the handlers alone', 'Repeats the last run'), 'Check mode is a preview.'),
    ),
    'ansible-roles-variables-and-templates': (
        ('Where should a role put a value that users are expected to override?', 'defaults/main.yml', ('vars/main.yml', 'tasks/main.yml', 'handlers/main.yml'), 'Role defaults have the lowest precedence.'),
        ('What does validate on a template task do?', 'Checks the rendered file before it replaces the old one', ('Encrypts the file', 'Restarts the service', 'Compares the hosts'), 'A broken file never reaches the destination.'),
    ),
    'linux-hardening-ssh-security': (
        ('Which command checks the SSH server configuration before a reload?', 'sshd -t', ('ssh -V', 'ssh-keygen -l', 'ssh-add -L'), 'The test mode reports syntax errors without touching the running daemon.'),
        ('Why keep the current session open while changing SSH settings?', 'It is the way back if new logins fail', ('It makes the reload faster', 'It stores the host key', 'It disables the firewall'), 'Existing sessions survive a reload.'),
    ),
    'owasp-top-10-web-app-security': (
        ('What prevents SQL injection?', 'Passing values as query parameters', ('Hiding error pages', 'Using a longer database password', 'Minifying the scripts'), 'Parameters are never parsed as SQL.'),
        ('Where must access control be enforced?', 'On the server, for every request', ('In the browser only', 'In the page title', 'In the style sheet'), 'Anything in the browser can be bypassed.'),
    ),
    'nmap-network-reconnaissance-intro': (
        ('What does a filtered port state mean?', 'Nmap got no usable answer, usually because a firewall drops the probe', ('A service accepted the connection', 'Nothing listens and the host said so', 'The host has no address'), 'Closed ports answer; filtered ones do not.'),
        ('What must you have before scanning a network?', 'Permission from its owner', ('A public address', 'A second network card', 'A web browser'), 'Unauthorised scanning is not acceptable.'),
    ),
    'data-wrangling-python-standard-library': (
        ('Which module reads CSV rows as dictionaries keyed by the header?', 'csv', ('json', 'shutil', 'argparse'), 'csv.DictReader does this.'),
        ('Why convert values read from a CSV file before adding them?', 'Every field is read as text', ('Numbers are encrypted', 'The file is read backwards', 'Dictionaries cannot hold numbers'), 'Adding text joins strings or fails.'),
    ),
    'sql-for-analytics-group-by-window-functions': (
        ('How does a window function differ from GROUP BY?', 'It keeps every row and adds a computed column', ('It deletes duplicate rows', 'It only sorts the result', 'It changes the stored table'), 'GROUP BY collapses rows; a window does not.'),
        ('Which clause filters groups after aggregation?', 'HAVING', ('WHERE', 'LIMIT', 'FROM'), 'WHERE filters rows before grouping.'),
    ),
    'from-data-to-dashboard-aggregation-chart-choice': (
        ('Which chart suits a value changing over time?', 'A line chart', ('A pie chart', 'A single number', 'A word cloud'), 'A line shows direction and rate of change.'),
        ('Why can an average mislead for response times?', 'A few very slow requests hide inside it', ('It is always zero', 'It cannot be computed', 'It ignores fast requests'), 'Percentiles show the slow tail.'),
    ),
    'cicd-first-github-actions-pipeline': (
        ('What does needs do between two jobs?', 'Makes one job wait for the other to succeed', ('Copies the repository', 'Encrypts the secrets', 'Chooses the runner size'), 'Jobs run in parallel unless linked.'),
        ('Where should a deployment token be kept?', 'In the repository or environment secrets', ('In the workflow file', 'In the README', 'In a commit message'), 'Secrets are masked and not stored in history.'),
    ),
    'infrastructure-as-code-basics': (
        ('What does a plan show?', 'The changes that would be made before they are made', ('The past log of the servers', 'The cost of the team', 'The source of the tool'), 'Review the plan, then apply.'),
        ('What is drift?', 'Real resources no longer matching the code', ('A slow network', 'An old version of the tool', 'A deleted branch'), 'Manual changes are a common cause.'),
    ),
    'observability-fundamentals-metrics-logs-alerts': (
        ('Which signal is best for seeing how a rate changes over weeks?', 'Metrics', ('A single log line', 'A heap dump', 'A ticket comment'), 'Metrics are small numbers kept over time.'),
        ('What makes an alert worth waking someone?', 'It describes harm to users that needs action now', ('A value changed', 'A log line appeared', 'A dashboard was opened'), 'Alerts without an action are noise.'),
    ),
    'git-everyday-workflow-add-commit-branch-merge': (
        ('What does git add do?', 'Puts the current changes into the staging area', ('Sends commits to the server', 'Creates a branch', 'Deletes untracked files'), 'The commit is made from the staging area.'),
        ('Which command shows what is staged and what is not?', 'git status', ('git push', 'git tag', 'git gc'), 'Check it before every commit.'),
    ),
    'git-rebase-and-resolving-merge-conflicts': (
        ('What does a rebase do to your commits?', 'Reapplies them on a new base as new commits', ('Deletes them', 'Merges them into one file', 'Pushes them'), 'The new commits have new identifiers.'),
        ('How do you give up a rebase that went wrong?', 'git rebase --abort', ('git push --force', 'git init', 'git clean -x'), 'The branch returns to where it started.'),
    ),
    'git-undoing-mistakes-reset-revert-reflog': (
        ('Which command records where HEAD has been?', 'git reflog', ('git blame', 'git diff', 'git remote'), 'It is the way to find a commit that a reset left behind.'),
        ('What does git reset --soft keep?', 'The changes, still staged', ('Nothing', 'Only untracked files', 'Only the branch name'), 'Soft moves the branch and leaves index and files.'),
    ),
    'mysql-getting-started-databases-tables-crud': (
        ('What does a primary key guarantee?', 'Each row can be identified uniquely', ('Rows are encrypted', 'The table is read only', 'Queries never scan'), 'It is unique and not null.'),
        ('What happens with UPDATE and no WHERE clause?', 'Every row is changed', ('Nothing is changed', 'Only the first row is changed', 'The table is dropped'), 'Check the condition with a SELECT first.'),
    ),
    'mysql-joins-and-indexes-explained': (
        ('What does a left join keep?', 'All rows of the left table, matched or not', ('Only matched rows', 'Only unmatched rows', 'All rows of the right table only'), 'Missing right-hand values are NULL.'),
        ('Which statement shows how a query will be run?', 'EXPLAIN', ('DESCRIBE DATABASE', 'GRANT', 'TRUNCATE'), 'Read it before adding an index.'),
    ),
    'nodejs-fundamentals-runtime-modules-npm': (
        ('What is package-lock.json for?', 'Recording the exact versions that were installed', ('Storing passwords', 'Listing Node.js releases', 'Compiling the code'), 'npm ci installs exactly what it records.'),
        ('What does node_modules hold?', 'The installed packages', ('Your source files', 'The operating system', 'The test results'), 'It is rebuilt from the lock file and not committed.'),
    ),
    'nodejs-async-and-building-an-http-api': (
        ('What does await do?', 'Pauses this function until the promise settles, while other work continues', ('Stops the whole process', 'Starts a new thread for each call', 'Ignores errors'), 'The event loop stays free.'),
        ('Which status code fits a request for a record that does not exist?', '404', ('200', '201', '500'), '500 means the server itself failed.'),
    ),
    'postgresql-sql-basics': (
        ('How are string values quoted in SQL?', 'With single quotes', ('With double quotes', 'With backslashes', 'With square brackets'), 'Double quotes name identifiers.'),
        ('How do you test for a missing value?', 'IS NULL', ('= NULL', '== NULL', "= 'NULL'"), 'Comparing with NULL gives unknown.'),
    ),
    'postgresql-querying-data-select-where-join-group-by': (
        ('Which clause filters rows before they are grouped?', 'WHERE', ('HAVING', 'ORDER BY', 'LIMIT'), 'HAVING works on the groups.'),
        ('Why give ORDER BY a unique last column when paging?', 'Tied rows then keep one order across pages', ('It makes the table smaller', 'It removes NULL values', 'It locks the rows'), 'Without it, ties may come out in any order.'),
    ),
    'postgresql-getting-started-psql-and-tables': (
        ('Which psql command lists tables?', '\\dt', ('\\q', '\\c', '\\password'), 'Backslash commands are handled by psql itself.'),
        ('What ends an SQL statement in psql?', 'A semicolon', ('A full stop', 'A blank comment', 'A colon'), 'Until then psql waits for more input.'),
    ),
    'postgresql-window-functions-and-ctes': (
        ('What does PARTITION BY do in a window?', 'Restarts the calculation for each group', ('Splits the table on disk', 'Removes duplicate rows', 'Sorts the final result'), 'Each partition is computed on its own.'),
        ('What is a common table expression?', 'A named query used within one statement', ('A permanent table', 'An index type', 'A user role'), 'It starts with WITH.'),
    ),
    'postgresql-indexes-and-explain-faster-queries': (
        ('What does EXPLAIN ANALYZE do that EXPLAIN does not?', 'Runs the query and reports actual rows and time', ('Creates the missing index', 'Rewrites the query', 'Locks the database'), 'Take care: it really runs data changes too.'),
        ('What does an index cost?', 'Extra storage and slower writes', ('Nothing', 'Slower reads of indexed columns', 'Loss of constraints'), 'Every write has to keep it up to date.'),
    ),
    'postgresql-transactions-and-acid': (
        ('What does atomicity promise?', 'All the changes of a transaction happen, or none', ('Queries are always fast', 'Data is never read twice', 'Only one user can connect'), 'A failure leaves no half-done work.'),
        ('What makes the changes of a transaction permanent?', 'COMMIT', ('BEGIN', 'ROLLBACK', 'SAVEPOINT'), 'Until then they can be undone.'),
    ),
    'python-fundamentals-for-beginners': (
        ('What does input() return?', 'A string', ('An integer', 'A list', 'Nothing'), 'Convert it before doing arithmetic.'),
        ('What marks the body of a loop or function?', 'Indentation', ('Braces', 'Semicolons', 'The word end'), 'Use four spaces.'),
    ),
    'python-data-structures-lists-dicts-sets': (
        ('Which structure keeps only unique items?', 'A set', ('A list', 'A tuple', 'A string'), 'Adding a duplicate changes nothing.'),
        ('What does a dictionary map?', 'Keys to values', ('Indexes to files', 'Functions to modules', 'Lines to columns'), 'Look up by key.'),
    ),
    'python-functions-and-comprehensions': (
        ('What does a list comprehension produce?', 'A new list', ('A changed original list', 'A dictionary', 'A module'), 'The source is left as it was.'),
        ('When is a default argument value evaluated?', 'Once, when the function is defined', ('At every call', 'When the module ends', 'Never'), 'That is why a list default keeps old values.'),
    ),
    'python-files-exceptions-and-modules': (
        ('Why open a file with a with block?', 'It is closed even if an error is raised', ('It is read faster', 'It becomes read only', 'It is compressed'), 'The block handles the cleanup.'),
        ('What is wrong with a bare except that does nothing?', 'It hides errors you did not expect', ('It is a syntax error', 'It doubles memory use', 'It stops imports'), 'Catch the errors you can handle.'),
    ),
    'react-fundamentals-components-jsx-props-state': (
        ('Who changes the value of a prop?', 'The parent that passes it', ('The child that receives it', 'The browser cache', 'The bundler'), 'Props are read only for the child.'),
        ('What happens when a component sets new state?', 'It renders again', ('The page reloads', 'The state is saved to disk', 'The parent is deleted'), 'React updates what differs.'),
    ),
    'react-hooks-effects-and-data-fetching': (
        ('What does an empty dependency array mean for an effect?', 'It runs after the first render and not on later updates', ('It runs after every render', 'It never runs', 'It runs before rendering'), 'Development strict mode may run it twice to expose missing cleanup.'),
        ('What is the function returned by an effect for?', 'Cleaning up before the next run or removal', ('Returning data to the parent', 'Rendering the page', 'Naming the hook'), 'Cancel timers and requests there.'),
    ),
    'sqlite-getting-started-zero-config-database': (
        ('Where does an SQLite database live?', 'In an ordinary file', ('In a server process', 'Only in memory', 'In the registry'), 'There is no server to start.'),
        ('Which sqlite3 command lists the tables?', '.tables', ('SHOW TABLES', 'LIST', 'describe all'), 'Dot commands belong to the shell.'),
    ),
    'sqlite-transactions-constraints-and-performance': (
        ('What does a UNIQUE constraint do?', 'Refuses a second row with the same value', ('Sorts the table', 'Encrypts the column', 'Fills empty values'), 'The database enforces it for every writer.'),
        ('What does WAL mode allow?', 'Readers to continue while one writer writes', ('Many writers at the same time', 'Queries without a file', 'Automatic replication'), 'There is still one writer at a time.'),
    ),
}

ENTRIES = {slug: replace(entry, quiz=_QUIZ[slug]) for slug, entry in ENTRIES.items()}
