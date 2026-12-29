@@ ansible-automation-introduction
summary: What Ansible is, how a task travels from your machine to a host and back, and how to run a first safe playbook.
minutes: 30
== overview
Ansible configures many machines from one place. You describe the state you want (this package installed, this file with this content, this service running) and Ansible works out on each host whether anything needs to change. The machine you run it from is the control node; the machines it changes are managed nodes. Linux managed nodes need no agent: Ansible connects over SSH and uses the Python already there.

The problem it solves is drift. Ten servers configured by hand end up ten different ways, and nobody can say what the difference is. A playbook in version control is a description that can be reviewed, repeated and applied again to repair a host.

It is a poor fit for reacting within seconds to events, and it is not a replacement for a tool that tracks the lifecycle of cloud resources. It describes what should be on a machine each time you run it.
== how
An **inventory** lists hosts and groups them. A **playbook** is a list of plays; each play maps a group of hosts to an ordered list of **tasks**. Each task calls one **module**, such as `ansible.builtin.copy` or `ansible.builtin.service`, with arguments.

For each task Ansible connects to the hosts, copies the module code to a temporary directory, runs it, reads back a JSON result and removes the files. Tasks run in order, and each task finishes across the targeted hosts (in batches of `forks`, 5 by default) before the next begins. A host that fails a task is dropped from the rest of the play.

Most modules are idempotent: they compare the current state with the requested one and report `changed` only when they altered something. `command` and `shell` cannot know that, so they report changed every time unless you add `creates`, `removes` or `changed_when`.

| Piece | Holds | Example |
|---|---|---|
| Inventory | Which hosts, in which groups | `inventory.ini` |
| Playbook | Plays and ordered tasks | `site.yml` |
| Module | One kind of change | `ansible.builtin.package` |
| Handler | A task run when notified | restart after a config change |

> [!GOTCHA] A handler runs at the end of the play, not at the moment it is notified. If a later task fails on that host, the notified handler does not run unless you force handlers.
== diagram flow | One task on one host
Control node :: reads the inventory and the playbook
Connect :: opens SSH to the managed node
Transfer :: copies the module to a temporary directory
Execute :: the module compares and changes state
Report :: returns JSON with changed or failed
== walkthrough
Check that you can reach the hosts, preview a playbook, then apply it twice.
== example Prove the connection
The `ping` module tests login and Python, not ICMP.
```bash
$ ansible all -i 'web1,web2,' -m ansible.builtin.ping
web1 | SUCCESS => {
    "changed": false,
    "ping": "pong"
}
web2 | SUCCESS => {
    "changed": false,
    "ping": "pong"
}
```
== example A first playbook
Save this as `site.yml`.
```yaml
- name: Web servers serve a page
  hosts: web
  become: true
  tasks:
    - name: nginx is installed
      ansible.builtin.package:
        name: nginx
        state: present
    - name: nginx is running and starts at boot
      ansible.builtin.service:
        name: nginx
        state: started
        enabled: true
```
== example Preview, then apply twice
The second run is the test of idempotence.
```bash
$ ansible-playbook -i inventory.ini site.yml --check
...
$ ansible-playbook -i inventory.ini site.yml
...
web1 : ok=3 changed=2 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0
$ ansible-playbook -i inventory.ini site.yml
...
web1 : ok=3 changed=0 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0
```
== fail "UNREACHABLE!" with "Permission denied (publickey,password)"
cause: SSH cannot log in: wrong user, missing key, or the key is not authorised on the host.
fix: Log in with plain `ssh` first, then set `ansible_user` and the key in the inventory.
check: ssh -o BatchMode=yes deploy@web1 true
```output
deploy@web1: Permission denied (publickey,password).
```
== fail "Missing sudo password"
cause: The play uses `become: true` and the remote user needs a password for sudo.
fix: Pass `--ask-become-pass`, or grant that account the sudo rights your policy allows.
== fail A YAML error before any host is contacted
cause: Indentation is wrong, or a value starting with `{{` is not quoted.
fix: Quote templated values and check the file's syntax.
check: ansible-playbook -i inventory.ini site.yml --syntax-check
== practice
Write a playbook that creates a user `appadmin` and places a file with a fixed line in that user's home directory. Run it twice. You succeed when the second run reports `changed=0`, and after you edit the file by hand a third run reports exactly one change and restores it.
== real
Teams keep inventory and playbooks in Git, review changes like code, run `--check --diff` against production before applying, and roll out with `serial` so that a bad change hits one batch and stops. What goes wrong at scale is uncontrolled `shell` tasks: they report change every run, hide real drift and cannot be previewed.
== takeaways
- Ansible describes state; modules decide whether to act.
- SSH and Python are all a Linux managed node needs.
- A second run with no changes shows the playbook is idempotent.

> [!TIP] Name every task for the state it guarantees; the run output then reads as a status report.
== quiz
? What must a Linux managed node have for ordinary modules?
+ SSH access and Python
- An Ansible agent service
- A shared filesystem with the control node
- A web server on port 443
= Ansible is agentless and runs modules with the host's Python.
? A playbook reports changed on every run for one shell task. Why?
+ The shell module cannot tell whether anything needed doing
- The inventory lists the host twice
- SSH sessions always count as changes
- Handlers run before tasks
= Add `creates` or `changed_when`, or use a real module.
? What does `--check` do?
+ Reports what would change without changing it
- Verifies only the YAML indentation
- Runs the playbook twice
- Tests each host's disk health
= It is a dry run, for modules that support it.
? A task fails on web1 in a two-host play. What happens?
+ web1 is dropped from the rest of the play and web2 continues
- The whole play stops for both hosts at once
- web1 retries until it succeeds
- The next task still runs on web1
= Failed hosts are removed from later tasks.
? When does a notified handler run?
+ At the end of the play
- Immediately after the notifying task
- Before the first task
- Only when the playbook is run again
= Handlers are collected and run once.

@@ git-version-control-essentials
summary: How Git stores history as snapshots, what the three areas are, and how to make, inspect and share commits.
minutes: 30
== overview
Git records the history of a set of files so that you can see what changed, when and by whom, return to any earlier state, and combine work from several people. It is distributed: every clone holds the full history, so most operations are local and fast, and a server such as GitHub or GitLab is a shared meeting point, not the only copy of the past.

For operations work it is the record of intent. Configuration, scripts and infrastructure code in Git answer "what was this yesterday?" during an incident, which memory and file backups do badly. Git is not a good home for secrets, since a committed secret stays in history, nor for large binary files that change often.
== how
Git stores **objects** identified by a hash of their content. A *blob* is a file's content, a *tree* is a directory listing, and a *commit* points to one tree, its parent commit or commits, an author and a message. A commit is therefore a snapshot of the whole project, and unchanged files are reused.

A **branch** is only a movable name pointing at a commit. `HEAD` names the branch you are on. Committing creates a new commit and moves that name forward.

Your work passes through three places: the working tree (files you edit), the index or staging area (what the next commit will contain) and the repository (committed history).

| Command | Moves content | Reads or writes |
|---|---|---|
| `git add` | working tree to index | writes the index |
| `git commit` | index to repository | writes history |
| `git diff` | compares working tree with index | reads |
| `git diff --staged` | compares index with last commit | reads |
| `git push` / `git fetch` | between repositories | network |

> [!GOTCHA] `git add` takes the content as it is at that moment. If you edit the file again before committing, the later edit is not in the commit until you add it again.
== diagram flow | Where a change travels
Working tree :: you edit files
Index :: git add selects what goes in the next commit
Local repository :: git commit records a snapshot
Remote repository :: git push shares it
== walkthrough
Create a repository, make two commits and read the history.
== example Start a repository and commit
```bash
$ git init -b main site && cd site
Initialized empty Git repository in /home/dev/site/.git/
$ echo 'listen 80;' > nginx.conf
$ git add nginx.conf && git commit -m "Add web server listen port"
[main (root-commit) 4f2a9c1] Add web server listen port
 1 file changed, 1 insertion(+)
 create mode 100644 nginx.conf
```
== example See a change before and after staging
```bash
$ echo 'listen 443 ssl;' >> nginx.conf
$ git status --short
 M nginx.conf
$ git diff
diff --git a/nginx.conf b/nginx.conf
...
 listen 80;
+listen 443 ssl;
$ git add nginx.conf && git status --short
M  nginx.conf
```
== example Read history
```bash
$ git commit -q -m "Listen for TLS on 443"
$ git log --oneline
9b07d3e (HEAD -> main) Listen for TLS on 443
4f2a9c1 Add web server listen port
```
== fail "fatal: not a git repository (or any of the parent directories): .git"
cause: The command was run outside a repository.
fix: Change into the project directory, or create a repository with `git init` or `git clone`.
check: git rev-parse --show-toplevel
== fail "Author identity unknown" on the first commit
cause: Git has no name and email to record.
fix: Set `user.name` and `user.email` with `git config`, globally or for this repository.
check: git config user.email
== fail A push is rejected with "Updates were rejected because the remote contains work that you do not have locally"
cause: Someone pushed commits that your branch does not include.
fix: Fetch and integrate them (`git pull --rebase` or `git pull`), resolve any conflicts, then push again. Do not force the push to make the message go away.
== practice
Put three of your own scripts into a new repository with one commit each. Change one, commit it, then use `git log -p` on that file to show both versions. You succeed when `git status` reports a clean tree and you can name the hash that introduced a particular line with `git blame`.
== real
Teams work on short-lived branches, open a pull request for review and keep `main` releasable. Messages that say why a change was made pay for themselves during incidents. The expensive mistakes are committing a password (rotate it; deleting the file does not remove it from history) and force-pushing a shared branch.
== takeaways
- A commit is a snapshot with a parent, not a diff.
- The index decides what the next commit contains.
- A branch is a name that moves as you commit.

> [!TIP] Read `git diff --staged` before every commit; it is your last review of what will be recorded.
== quiz
? What does a branch point to?
+ A commit
- A folder on the server
- A single file
- A list of users
= A branch is a movable reference to a commit.
? You staged a file, edited it again and committed. What is recorded?
+ The content as it was when you staged it
- The latest content on disk
- Nothing, the commit fails
- Both versions in one commit
= The commit takes the index, not the working tree.
? Which command shows what will go into the next commit?
+ git diff --staged
- git diff
- git log
- git remote -v
= It compares the index with the last commit.
? A token was committed and pushed. What is the first action?
+ Revoke and rotate the token
- Delete the file in a new commit
- Add it to .gitignore
- Rename the branch
= History and clones still contain it.
? Why is most of Git usable offline?
+ Each clone holds the full history
- The server caches commands for later
- Git stores only the latest files
- Commits are sent by email
= Only fetch and push need the network.

@@ simulation-engine-zero-to-hero
summary: A tour of the lab simulator: how to approach a ticket, read evidence, verify a fix and grow from guided to unaided work.
minutes: 30
== overview
The simulation engine is what lets you break and repair systems with nothing but your own computer. A lab is a ticket plus a modelled environment in a known broken state. You investigate in a terminal or a web console, change the system, and the checker tests the result.

This guide is about getting from "I clicked around" to a method you can reuse at work: state the symptom, observe, form one hypothesis, change one thing, verify, and write down what you found. The simulator is a model, so it teaches the method and the common tooling well, and it cannot teach behaviour that nobody modelled.
== how
The app runs a local backend that holds the engines. The Linux engine models a host and answers shell commands. Console engines model products such as vCenter, AWX or Grafana. Each keeps its state in the local database, so a lab survives closing the app, and a stopped lab is discarded.

Levels of help are built in, and you can lower them as you improve.

| Stage | How you work | Ready to move on when |
|---|---|---|
| Guided | Follow step checks and read each explanation | You can say why each step was needed |
| Hinted | Diagnose first, open a hint when stuck | Hint 1 is usually enough |
| Unaided | No hints, check only at the end | You predict the check result |
| Mixed | Tickets that span tools | You find the failing layer first |

> [!GOTCHA] Finishing a lab by copying the full solution marks it solved and teaches very little. Repeat it later from the ticket alone.
== diagram flow | The method for any ticket
Symptom :: what the user or alert reports, in one sentence
Observe :: status, logs and configuration, read only
Hypothesis :: one cause that explains every observation
Change :: the smallest fix for that cause
Verify :: the symptom is gone and will stay gone
== walkthrough
A typical web fault, worked in that order: the service is down, the log says why, the check confirms the repair.
== example Observe without changing anything
```bash
$ systemctl is-active nginx
failed
$ ss -ltnp | grep ':80 '
LISTEN 0 511 0.0.0.0:80 0.0.0.0:* users:(("httpd",pid=812,fd=4))
```
== example Change one thing and verify
Another server holds the port, so stop it and keep it from returning at boot.
```bash
$ systemctl disable --now httpd
Removed "/etc/systemd/system/multi-user.target.wants/httpd.service".
$ systemctl start nginx && curl -sI http://localhost | head -1
HTTP/1.1 200 OK
```
== example Ask the grader
```bash
$ check.sh
PASS: ...
```
== fail nginx reports "bind() to 0.0.0.0:80 failed (98: Address already in use)"
cause: Another process is already listening on the port.
fix: Find the owner of the port and decide which service should have it.
check: ss -ltnp
== fail The fix works and the lab fails on reboot persistence
cause: A service was started but not enabled, or a competing one was stopped but not disabled.
fix: Make the change persistent with `systemctl enable` or `disable`.
check: systemctl is-enabled httpd
```output
enabled
```
== fail You have changed several things and no longer know what mattered
cause: Changes were made without verifying in between.
fix: Stop the lab, start it again and change one thing at a time, checking after each.
== practice
Solve one lab twice. The first time, write the five steps of the method as you go. The second time, a day later, predict what `check.sh` will print before you run it. You are ready for the next level when your prediction is right.
== real
The same loop is what separates a calm incident from a chaotic one. Teams that record symptom, evidence, hypothesis and change as they go can hand over without starting again, and write the post-incident review from their notes. Simulated practice is where the habit is cheapest to build.
== takeaways
- Observe before you change.
- One hypothesis, one change, one verification.
- A fix includes surviving a restart.

> [!TIP] Keep a small file of faults you have solved, with the command that revealed each one.
== quiz
? What comes before changing anything?
+ Read-only observation of the current state
- Restarting the affected service
- Opening the full solution
- Reinstalling the package
= Restarting can destroy the evidence.
? nginx cannot bind port 80. What do you check?
+ Which process is listening on that port
- Whether the disk has spare inodes
- The system's time zone
- The browser cache
= The error says the address is in use.
? A stopped competing service returns after reboot. What was missed?
+ Disabling it
- Reloading nginx
- Changing the hostname
- Running the check twice
= Stop affects now; disable affects boot.
? When is copying the solution useful?
+ As study before repeating the lab unaided
- As the normal way to finish labs
- To raise the score
- To extend the session
= Learning shows in the unaided repeat.
? What makes a good hypothesis?
+ It explains all observations and can be tested
- It names the most recent change anyone made
- It requires a reboot to check
- It covers several causes at once
= A testable, complete explanation guides one change.
