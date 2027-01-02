@@ fixitlab-simulation-zero-hero-m01-simulation-engine-overview
summary: What runs on your computer when a lab starts, and where the lab's machine and consoles keep their state.
minutes: 25
== overview
A FixItLab lab is a ticket against a system that is broken in a specific way. For most labs that system is not a virtual machine or a cloud account. It is a model: Python code that holds users, files, services, volumes, pods or instances as data and answers your commands from that data.

The reason is practical. A real environment for a storage array, a vCenter or a data-centre floor would need hardware and licences, and it would take minutes to build. A model starts at once, works without a network, can be put into exactly the same fault every time, and can be thrown away. The price is that a model only knows what it was written to know. A flag nobody implemented is refused, and a behaviour nobody modelled does not happen. Treat the lab model as a place to practise diagnosis and order of operations, then confirm version details against the real product's documentation before you use them at work.

Docker is optional. When you choose the container runtime, container labs use it. Everything else stays modelled.
== how
The desktop app is three layers. An Electron shell starts a Django backend bound to `127.0.0.1:8765` and opens a window onto it. The React interface in that window talks to the backend over HTTP and WebSocket. The backend keeps everything in one SQLite database in your per-user data folder.

Two kinds of engine answer lab actions. The Linux terminal is one engine that models a host: it is held in memory while you work and written to the lab session shortly after each command. Each web console (vSphere, Terraform, AWX, Grafana, Kubernetes and others) is its own engine that saves one document per lab and engine, with a cache in front of the database.

| What | Where it lives | What happens when the lab ends |
|---|---|---|
| Terminal machine | A snapshot on the lab session | Goes with the session |
| Console state | One row per lab and engine | Removed |
| Your own Kubernetes cluster | Its own saved state | Kept, and included in backups |
| Progress and scores | Database tables | Kept |

Engines also publish short resource records to a shared index. That is how a monitoring console can list a server that another console created.

> [!GOTCHA] Sharing is selective. The data-centre floor is visible from the lab terminal, the GPU tools and monitoring, but it does not reach the Kubernetes clusters. Do not assume a change in one console appears everywhere.
== diagram layers | From your keystroke to saved state
Electron window :: the React interface with the terminal and consoles
Local backend :: Django on the loopback address, port 8765
Engine :: models the host or product and answers the action
Cache :: holds the current state so each action is quick
SQLite database :: survives closing the app or rebooting
== walkthrough
The first example checks that the backend is alive. The second lists which console engines have saved state, which shows the one-row-per-lab-and-engine design.
== example Check the local backend
Run this on your own computer while the app is open.
```bash
$ curl -s http://127.0.0.1:8765/api/health/
{"status": "ok"}
```
== example See what the consoles have saved
Open the database read-only. The path shown is the macOS one; on Linux it is under `~/.local/share/FixItLab`, on Windows under `%APPDATA%\FixItLab`.
```bash
$ sqlite3 -readonly ~/Library/Application\ Support/FixItLab/fixitlab.sqlite3 \
    "select engine, count(*) from labs_simdocument group by engine order by engine;"
terraform|1
vmware|1
```
== fail The health request is refused with "Connection refused"
cause: The app is not running, or its backend did not start, so nothing listens on port 8765.
fix: Open the app and wait for the window to load. If it does not, read the newest lines of `logs/fixitlab.log` in the data folder.
check: tail -n 3 ~/Library/Application\ Support/FixItLab/logs/fixitlab.log
== fail A real command option is rejected inside a lab
cause: The engine models a subset of the tool. An option that was not implemented cannot be guessed.
fix: Use the command the ticket or hint points at, or the closest supported form. Try `--help` in the lab to see what the model accepts, and check the real option in the vendor documentation afterwards.
== fail A console change does not show in another console
cause: The two engines do not share that object. Only rows published to the shared resource index cross engines.
fix: Verify the change in the console or terminal that owns the object, and only expect it elsewhere where the lab's ticket links the two tools.
== practice
Start any terminal lab, create a directory under `/tmp`, close the app completely, reopen it and resume the lab. You succeed when the directory is still there. Then stop the lab, start it again and confirm that the directory is gone, because a new session is a new machine.
== real
Teams use modelled environments for the parts of operations that are too risky or too costly to rehearse on live systems: a failed disk in an array, a locked Terraform state, a broken backup chain. The habit to carry over is to read state before changing it. The habit to drop is assuming that a command which worked in a model will behave identically on your version of the real product, so keep a short list of things to confirm in a test environment.
== takeaways
- A lab is modelled state plus code that answers actions from that state.
- The terminal and each console save their state separately.
- The backend listens on the loopback address only.

> [!TIP] When a result surprises you, ask which engine owns the object before you repeat the command.
== quiz
? Why can a lab run with no network connection?
+ The systems are modelled by the local backend
- The app downloads a virtual machine when a lab starts
- A cloud account is reused between labs
- The browser caches the vendor's web pages
= The engines run inside the local Django backend, so no outside service is involved.
? Where does a web console's state live while a lab is running?
+ One saved document per lab and engine, with a cache in front
- Only in the browser tab that shows the console
- In a text file beside the installer
- On the vendor's servers
= Each engine writes its own row for the environment and reads it through the cache.
? A supported tool rejects a flag that works in production. What is the most likely reason?
+ The model implements only part of the tool
- The lab has run out of time
- The database is corrupted
- Docker is not installed
= A lab model refuses what it does not model.
? What happens to console state when a lab is stopped?
+ It is removed with the lab
- It is copied into the next lab of the same kind
- It becomes part of your Kubernetes cluster
- It is exported to a JSON file automatically
= Lab state belongs to the session; only progress and your own cluster are kept.
? Which address does the backend accept connections on?
+ The loopback address of your own machine
- Every network interface, so colleagues can join
- A public address registered at install
- A Docker bridge address
= The desktop backend is bound to 127.0.0.1.

@@ fixitlab-simulation-zero-hero-m02-terminal-vs-gui-labs
summary: When a ticket is solved in the shell, when in a web console, and how to choose where to look first.
minutes: 20
== overview
FixItLab gives you two working surfaces. A terminal lab hands you a shell on a modelled host: you read logs, edit files and restart services. A console lab hands you a web interface modelled on a management product such as vSphere, AWX, Grafana or a cloud portal: you inspect objects, open task histories and change settings in forms. Some consoles have their own command line as well, for example the Terraform workspace.

The difference matters because the evidence is in different places. A shell shows you one host from the inside. A console shows many objects from the control plane, including things no single host can see, such as which datastore a virtual machine sits on or why a job template picked the wrong inventory. Good operators move between the two: the console says what the platform believes, the host says what is actually happening.
== how
A terminal session is a WebSocket stream to the Linux engine. Every line you type is parsed by the model, which changes its host state and returns text. Files you edit are stored in that state, so a service that reads a configuration file behaves according to what you saved.

A console is ordinary web pages. Each button sends an action with parameters to the engine's action route for your session, the engine changes its state, and the page reloads the state to show the result.

| Question | Terminal lab | Console lab |
|---|---|---|
| Evidence | Logs, files, process and service state | Object properties, events, tasks and jobs |
| Change | Commands and file edits | Forms, buttons, and some built-in editors |
| Typical mistake | Fixing a symptom in one file | Clicking through without reading the task error |
| Proof of the fix | A status command or a request | The object's state and the job result |

> [!GOTCHA] A button that reports success only says the action was accepted. Open the object, the job output or the alert again and confirm that the state changed.

Which consoles a running lab offers depends on the ticket. A lab whose server is a virtual machine also offers vCenter, so you can check the machine from outside.
== diagram flow | Working a ticket across both surfaces
Read the ticket :: note the symptom and the constraint
Pick the surface :: host problem in the shell, platform problem in the console
Collect evidence :: logs or events before any change
Change one thing :: a file, a setting or a job
Verify from the other side :: confirm in the surface you did not change
== walkthrough
Both examples look at the same idea from the shell: find out whether a service is running and why it is not.
== example Read service state before touching it
```bash
$ systemctl is-active nginx
failed
$ journalctl -u nginx -n 1 --no-pager
nginx: [emerg] unexpected "}" in /etc/nginx/nginx.conf:41
```
== example Test the fix before restarting
After correcting line 41, ask the program to parse its own configuration.
```bash
$ nginx -t
nginx: the configuration file /etc/nginx/nginx.conf syntax is ok
nginx: configuration file /etc/nginx/nginx.conf test is successful
$ systemctl restart nginx && systemctl is-active nginx
active
```
== fail The console shows the old value after a change
cause: The page is still showing state it fetched before the action, or the action was rejected.
fix: Read the message the action returned, then refresh the view. If the object is unchanged, the form was not applied.
== fail You edit a file but the service behaves as before
cause: The process read the file when it started and has not been told to read it again.
fix: Reload or restart the service, then check its state.
check: systemctl status nginx --no-pager
== fail A fix in the shell does not satisfy the console part of the lab
cause: The ticket has two sides, and only one of them was solved.
fix: Open the console named in the ticket and complete its objective as well. The objective list shows which side is still open.
== practice
Take one console lab and one terminal lab. For each, write down before you change anything: where the evidence is, what the single change will be, and how you will prove it worked. Compare your notes with what you actually did once the check passes.
== real
On a real estate the console is often the only view a service desk has, while the shell is restricted to a few people and recorded. Incidents go wrong when the two views are not compared: the platform reports a healthy virtual machine while the guest has a full disk. Writing both observations into the ticket saves the next engineer from repeating the work.
== takeaways
- The terminal shows one host; a console shows the platform around it.
- Console actions change engine state; reread the object to confirm.
- Reload or restart a service after editing its configuration.

> [!TIP] Before the first change, decide which command or screen will prove that the problem is gone.
== quiz
? A virtual machine looks healthy in vCenter but users get errors. Where next?
+ The guest operating system's logs and service state
- The licence page of vCenter
- A second snapshot of the machine
- The console's theme settings
= The platform view cannot see a failed process or a full filesystem inside the guest.
? What does a success message after a console button prove?
+ The action was accepted
- The root cause is fixed
- The lab has been graded
- Every other console has been updated
= Acceptance is not verification; check the resulting state.
? You corrected a configuration file and nothing changed. Why?
+ The running process has not reloaded the file
- The terminal engine does not store files
- The file must be edited from a console
- Edits apply only after the lab ends
= Services generally read configuration at start or on reload.
? Which evidence is a console better at than a shell?
+ Which datastore a virtual machine is placed on
- The exact line a program failed to parse
- The permissions on a file
- The processes using a port
= Placement is a platform property that a guest cannot report.
? What should you do before changing anything in either surface?
+ Record the current state and how you will verify
- Restart the affected system
- Reveal all three hints
- Stop and start the lab
= A baseline lets you tell whether your change had the intended effect.

@@ fixitlab-simulation-zero-hero-m03-validation-and-grading
summary: How the checker decides a lab is solved, how to run it from the terminal, and why it can refuse work that looks done.
minutes: 25
== overview
A lab passes when the system is in a healthy state, not when you have typed a particular command. The checker reads the engine's state (files, services, objects, job results) and tests conditions on it. Any route that reaches a correct state counts, and a command copied without effect does not.

This matters for how you practise. Marker files and lucky guesses teach nothing. A state-based check teaches you to finish the job: a service that is running now but not enabled at boot, or a volume mounted by hand but missing from `/etc/fstab`, can be rejected when the objective asks for something that lasts.
== how
The **Check Solution** button sends the session to the validate route. The backend confirms that the lab is running, finds which grader is registered for the scenario, and runs it against the saved state. A lab that spans two tools asks every side, and passes only when all of them pass.

`check.sh` typed in the lab terminal runs the same grading but does not complete the lab. It exits 0 and prints `PASS:` with a message, or exits 1 and prints `FAIL:` with the first thing still wrong.

| Way to check | Grades the same conditions | Completes the lab | Records a score |
|---|---|---|---|
| Check Solution | Yes | Yes, on a pass | Yes |
| `check.sh` in the terminal | Yes | No | No |
| Guided step check | One step | No | No |

Some labs are practice labs. They run, but they are not scored, and the checker says so.

> [!GOTCHA] Wireshark and Nmap labs are graded on answers you record. After 10 failed checks within half an hour the check is locked for 60 seconds, and the lock doubles on repeated failures up to 10 minutes. Guessing is slower than reading the capture.
== diagram flow | What happens when you press Check Solution
Request :: the session id is sent to the validate route
Guard :: the lab must be running and not locked
Grader :: chosen from the scenario's registry
State tests :: files, services, objects and jobs are examined
Result :: completion and score on a pass, a reason on a failure
== walkthrough
Use the terminal check as a test run while you work. These are two states of a Terraform lab.
== example A check that fails with a reason
```bash
$ check.sh
FAIL: Run terraform init first
$ echo $?
1
```
== example The same lab after the work is done
The Terraform console in a lab is non-interactive, so apply needs `-auto-approve` or a saved plan.
```bash
$ terraform init && terraform plan -out=fix.tfplan && terraform apply fix.tfplan
...
$ check.sh; echo $?
PASS: ...
0
```
== fail The service is running but the check still fails
cause: The objective also requires persistence, such as the unit being enabled or the mount listed in `/etc/fstab`.
fix: Reread the objectives and make the state survive a restart.
check: systemctl is-enabled nginx
```output
disabled
```
== fail "Lab environment is not running" when you press Check Solution
cause: The session expired or was stopped, so there is no running environment to grade.
fix: Restart the lab and repeat the change. Extend the session before it runs out next time.
== fail check.sh says the lab is not scored
cause: The scenario is a practice lab, which has no automatic pass condition.
fix: Compare the system state with what the ticket asks for yourself, using the objectives as the list.
== practice
Solve a lab, but before pressing Check Solution run `check.sh` after each change and write down how the failure message moves. When it prints PASS, undo one change on purpose and confirm the message returns.
== real
The same idea appears in production as post-change verification and as tests in a pipeline: assert the outcome, not the steps. A change ticket that says "ran the command" proves little; one that shows the health check before and after proves the change. Writing your own two-line check for a service you look after is one of the most useful habits this module can leave you with.
== takeaways
- Grading tests the resulting state.
- `check.sh` grades without completing the lab.
- A cross-tool lab needs every side to pass.

> [!TIP] Treat each FAIL message as the next item of evidence, not as the whole solution.
== quiz
? What does the checker examine?
+ The state of the modelled system
- The order of the commands in your history
- The time you spent reading hints
- A file you create to say you have finished
= Conditions are tested on state, so any correct route passes.
? What is different about running check.sh in the terminal?
+ It grades but does not complete the lab
- It grades only the first objective
- It deducts points for each run
- It reveals the full solution
= It is a dry run of the same grading.
? A mount works but the lab fails on persistence. What is missing?
+ An entry that restores the mount after a reboot
- A second manual mount command
- A larger filesystem
- A hint reveal
= A mount made by hand disappears at reboot.
? A two-sided lab passes only when
+ every side meets its conditions
- the terminal side meets its conditions
- the last console you opened meets its conditions
- half the objectives are complete
= No side can satisfy another.
? Why are answer-style checks locked after many failures?
+ To stop answers being found by trial and error
- Because the engine needs time to restart
- To save disk space
- Because the capture file is being rebuilt
= Without a limit a multiple-choice value could be guessed in a few calls.

@@ fixitlab-simulation-zero-hero-m04-cross-technology-sessions
summary: Tickets whose fix spans two tools, and how to trace one symptom across a console and a server.
minutes: 30
== overview
Real incidents rarely stay inside one product. A server is slow because its datastore is full; a deployment fails because the playbook is right but the inventory is wrong and the host's disk is out of space. A cross-technology lab models this: one ticket, a fix that needs two tools, and a grade based on the state of both.

The skill is following a symptom to the layer that causes it. Fixing the layer where you first noticed the problem often clears the alert for a short while and leaves the cause in place. Cross labs are built so that this is not enough.
== how
A cross lab is defined as a list of sides. A console side is a registration in that product's engine, so opening the console sets up that half of the fault. A Linux side plants a fault on the lab's host and defines its own tasks. Grading asks every side.

| Side | Where you work | Typical evidence |
|---|---|---|
| Server terminal | The lab shell | Logs, mounts, service state |
| vSphere | vCenter console | Datastore, virtual machine, events |
| Terraform | Workspace | Plan output, state, variables |
| AWX | Controller console | Job output, inventory, credentials |
| Monitoring | Grafana and Prometheus views | Targets, alerts, rules |

Each Linux side can also carry a constraint: a test that you did no collateral damage. Deleting a directory to free space may satisfy a disk check and still fail the lab because something else depended on it.

> [!GOTCHA] Objectives belong to sides. If the console objective is green and the lab does not pass, the open item is on the host, and pressing the same console button again will not help.
== diagram map | One ticket, several places to look | The ticket
Server terminal :: what the host actually reports
Platform console :: the resources underneath the host
Automation :: what was meant to configure it
Monitoring :: when it started and what else changed
== walkthrough
A common cross pattern is storage: the host reports a full filesystem, and the space has to be added below it first.
== example Confirm the symptom on the host
```bash
$ df -h /var/lib/app
Filesystem                  Size  Used Avail Use% Mounted on
/dev/mapper/vg_app-lv_data   20G   20G     0 100% /var/lib/app
$ vgs vg_app
  VG     #PV #LV #SN Attr   VSize  VFree
  vg_app   1   1   0 wz--n- 20.00g    0
```
== example Grow from the bottom up after adding a disk in the platform console
The new disk appears as `/dev/sdc` in this example.
```bash
$ pvcreate /dev/sdc && vgextend vg_app /dev/sdc
  Physical volume "/dev/sdc" successfully created.
  Volume group "vg_app" successfully extended
$ lvextend -r -l +100%FREE /dev/vg_app/lv_data
...
  Logical volume vg_app/lv_data successfully resized.
```
== fail The new disk is added in the console but the filesystem is unchanged
cause: Adding capacity to the machine does not grow the volume group, the logical volume or the filesystem.
fix: Extend each layer in order: physical volume, volume group, then logical volume with `-r` so the filesystem grows with it.
check: lsblk /dev/sdc
```output
NAME MAJ:MIN RM SIZE RO TYPE MOUNTPOINTS
sdc    8:32   0  20G  0 disk
```
== fail The disk check passes but the lab does not
cause: Another side is still broken, or a constraint test found damage such as removed data.
fix: Read the objective list to see which side is open, and restore anything you removed to make space.
== fail A console shows none of the lab's objects
cause: The console was not one of this ticket's sides, or you opened it for a different lab session.
fix: Use the console the ticket names, opened from the running lab.
== practice
Pick a lab that names two tools. Before touching either, draw the chain from the user's symptom down to the suspected cause, one box per layer, and mark which command or screen proves each link. Solve the lab and correct your drawing.
== real
In organisations the two halves of such a fault often belong to different teams. The useful artefact is a short, factual handover: what the host shows, what the platform shows, the time it started, and what you have already changed. Teams that pass on conclusions without evidence tend to bounce the ticket back and forth.
== takeaways
- Follow the symptom down to the layer that causes it.
- Every side of a cross lab is graded.
- Freeing space by deleting can break a constraint.

> [!TIP] When one side is green, stop working there and reread the remaining objectives.
== quiz
? A disk was added to a virtual machine but `df` shows no change. Why?
+ The volume group, logical volume and filesystem were not extended
- The platform console only simulates disks
- `df` never reports new space
- The machine needs a new hostname
= Capacity has to be taken up layer by layer.
? Your console objective is complete and the lab still fails. What now?
+ Work on the side whose objective is still open
- Repeat the console change until it passes
- Delete the lab's log files
- Assume the checker is wrong
= Every side is graded on its own state.
? What is a constraint test for?
+ Detecting collateral damage from the fix
- Limiting how many commands you may type
- Forcing one particular command
- Hiding the console until a hint is used
= A fix that destroys something else is not a fix.
? Which option of lvextend grows the filesystem in the same step?
+ -r
- -n
- -s
- -v
= `-r` (`--resizefs`) resizes the filesystem along with the volume.
? What belongs in a handover to another team?
+ Observed evidence, start time and changes made
- Your opinion of who caused it
- Only the ticket number
- A screenshot of your desktop
= Evidence lets the other team continue without repeating your steps.

@@ fixitlab-simulation-zero-hero-m05-hints-and-scoring
summary: What each hint tier gives you, how a lab score is calculated, and how to use both to learn.
minutes: 20
== overview
Hints exist so that being stuck does not end the learning. Scoring exists so you can see progress: solving the same kind of fault faster and with less help. Neither measures how good an engineer you are on a single attempt, and a solved lab with two hints teaches far more than an abandoned one.

The choice in front of you is when to ask. Ask too early and you follow instructions without forming a hypothesis. Ask too late and you repeat the same failed command until the session expires.
== how
Hints come in tiers that unlock in order: first where to look, then a step-by-step guide, then the full solution. Some labs add further coaching hints.

On a pass the score is computed as 100, plus a time bonus, minus the hint penalties, with a floor of 10. The time bonus is the share of the time window still remaining, from 0 to 100.

| Hint revealed | Penalty for that hint | Total deducted so far |
|---|---|---|
| 1, where to look | 0 | 0 |
| 2, step-by-step | 25 | 25 |
| 3, full solution | 50 | 75 |
| Each further hint | 10 | 85, then 95 |

So with half the window left and two hints revealed the score is 100 + 50 - 25 = 125. A session can be extended by 30 minutes at a time in the desktop app.

> [!GOTCHA] The first hint is free. Refusing to open it out of pride costs time, which lowers the bonus, and saves no points.
== diagram flow | A rule for asking
Own diagnosis :: read state and logs and write a hypothesis
Hint 1 :: after about ten minutes without a new observation
Test the pointer :: collect the evidence it names
Hint 2 :: when you know the area and not the method
Solution :: to study, then repeat the lab unaided
== walkthrough
Working out the score yourself shows what each decision is worth.
== example Compare two attempts
```bash
$ python3 -c 'print(100 + int(1500*100/1800) - 0)'
183
$ python3 -c 'print(100 + int(300*100/1800) - (25 + 50))'
41
```
== example Keep a diagnosis note while you work
Write one line per observation before opening the next hint.
```bash
$ printf '%s\n' 'symptom: 502 from nginx' 'seen: upstream refused on 127.0.0.1:8000' 'next: is the app listening?' >> ~/notes.txt
$ tail -n 1 ~/notes.txt
next: is the app listening?
```
== fail The score is much lower than expected
cause: Penalties add up: revealing hints 2 and 3 removes 75 points, and little time was left for a bonus.
fix: Repeat the lab later without the solution open. The second attempt is the real measure.
== fail The session expires while you are still diagnosing
cause: The time window ran out without an extension.
fix: Add 30 minutes before the timer ends, and note what you had found so the next session starts from evidence.
== fail The next hint cannot be revealed
cause: Hints unlock in order, so an earlier one has not been opened yet.
fix: Open the earlier hint first and act on it before moving on.
== practice
Redo a lab you solved with hints, a few days later, with none. Record the time and score of both attempts and write down the one command that would have led you to the cause soonest.
== real
On call, the equivalent of a hint is a runbook or a colleague, and escalating has a cost too: another person's attention. Good practice is to time-box your own investigation, then escalate with what you have ruled out. The notes habit from this module is exactly that escalation message.
== takeaways
- Score is 100 plus time bonus minus hint penalties, never below 10.
- The first hint costs nothing.
- A repeat without help shows what you learned.

> [!TIP] Set yourself a time box before you start, and open hint 1 when it ends.
== quiz
? What is the penalty for revealing hints 1, 2 and 3?
+ 75 points in total
- 25 points in total
- 100 points in total
- No penalty until a fourth hint
= The tiers cost 0, 25 and 50.
? A lab is passed with no time left and three hints. What is the score?
+ 25
- 10
- 0
- 100
= 100 plus a bonus of 0, minus 75.
? When is opening hint 1 the right call?
+ When you have stopped producing new observations
- Before reading the ticket
- Never, because it lowers the score
- Only after the session has expired
= It is free and points you to where evidence is.
? What does the time bonus depend on?
+ The share of the time window that remains
- The number of commands typed
- The difficulty label alone
- The number of previous attempts
= Remaining time over the window, scaled to 100.
? How do you best confirm you have learned a fault?
+ Solve it again later without hints
- Reread the solution twice
- Reveal every hint for completeness
- Start a different technology
= Recall without support is the test.

@@ fixitlab-simulation-zero-hero-m06-simulator-launcher
summary: Finding the right console, why consoles open only inside a lab, and choosing a scenario that exercises it.
minutes: 15
== overview
The console launcher is a catalogue of the consoles FixItLab models: the Linux server terminal, vCenter, Terraform, AWX, Grafana, Prometheus, Windows Server, PeopleSoft, Nmap, Wireshark, an agent builder, a data dashboard, bare metal and OpenStack among them. It exists to answer one question: what can I practise on?

It does not open a console by itself. Each card leads to that technology's scenarios, and a console appears inside a running lab. A console without a scenario would have no fault to find and nothing to grade.
== how
Following a card takes you to the technology page, where scenarios are listed with difficulty and type. Starting one creates a lab session. The engine for that technology seeds its state with the scenario's fault, and the lab view offers the console together with Hints, Check, the extend control and Stop.

| Control in the lab view | What it does |
|---|---|
| Hints | Opens the next hint tier |
| Check Solution | Grades the current state |
| Add 30 min | Extends the session |
| Stop | Ends the session and removes its lab state |

Which extra consoles appear depends on the lab. vCenter, for example, is offered when the lab's server is a virtual machine there or its storage and backups are linked to it.

> [!GOTCHA] Stop is not a pause button for your changes. Stopping removes the lab's console state, so the next start begins from the original fault.
== diagram flow | From the catalogue to a console
Launcher :: pick a product
Technology page :: pick a scenario by level and type
Start :: a session is created and the fault is seeded
Lab view :: terminal or console with the lab controls
== walkthrough
The scenario catalogue is plain files in the source tree, which is a quick way to see what a technology offers.
== example List scenarios for one technology from a source checkout
```bash
$ ls scenarios/ansible | head -3
academy-ansible-001-learn-inventory
academy-ansible-002-build-playbooks
academy-ansible-003-operate-roles
```
== example Read what a scenario asks for
```bash
$ grep -E '^(title|difficulty|scenario_type|time_limit):' scenarios/linux/academy-linux-001-learn-users-groups/scenario.yaml
title: Users And Groups — Learn Lab
difficulty: easy
scenario_type: do
time_limit: 900
```
== fail There is no button to open a console from the launcher
cause: The launcher is a catalogue. Consoles exist only inside a lab session.
fix: Open the technology, choose a scenario and start it.
== fail The vCenter console is not offered in a lab
cause: Nothing in that ticket involves VMware objects.
fix: Choose a lab in the VMware technology, or one whose ticket mentions the virtual machine or its datastore.
== fail Your earlier changes are missing after reopening a technology
cause: The previous session was stopped or expired, and a new one was started.
fix: Resume the running session while it lasts, and add time before it expires.
== practice
Choose three consoles from the launcher that match your job. For each, start the easiest scenario, find where the console lists events or task history, and stop the lab. You are done when you can say in one sentence where evidence lives in each.
== real
New joiners in operations teams are often given access to a dozen portals on the first day with no idea which answers which question. Building that map in a safe place first (which tool shows events, which shows configuration, which shows performance) shortens real incidents considerably.
== takeaways
- The launcher lists products; scenarios open them.
- Lab controls are the same across consoles.
- Stopping a lab discards its state.

> [!TIP] When you meet a new console, find its event or task log before anything else.
== quiz
? What does a card in the launcher open?
+ The scenarios of that technology
- An empty console with no lab
- The vendor's public website
- A terminal on your own computer
= Consoles are reached by starting a scenario.
? Why does a console need a scenario?
+ The scenario seeds the fault and defines the grade
- The console cannot draw without a timer
- A licence key is issued per scenario
- Scenarios are what install Docker
= Without it there is nothing to find or check.
? Which control discards the lab's state?
+ Stop
- Add 30 min
- Hints
- Check Solution
= Stopping ends the session and removes its console state.
? When does a non-VMware lab offer vCenter?
+ When the lab's server or storage is linked to VMware
- Always, after the first hint
- Only on macOS
- When the score is above 100
= Companion consoles follow the ticket.
? Where should you look first in an unfamiliar console?
+ Its events or task history
- Its appearance settings
- Its licence page
- Its export button
= Events show what happened and when.

@@ fixitlab-simulation-zero-hero-m07-terraform-and-awx-sims
summary: What the Terraform workspace and the AWX controller model, what they refuse, and how to verify work in each.
minutes: 30
== overview
Terraform and AWX are the two automation consoles you meet most. Terraform declares the resources that should exist and keeps a state file describing what it manages. AWX (the open-source upstream of Ansible's automation controller) runs playbooks against inventories with stored credentials and records every job.

Practising them on a model lets you break things that are frightening to break for real: a stale state lock, drift after a manual change, a job template pointing at the wrong inventory.
== how
A Terraform lab is a workspace with HCL files, a state file, a backend, a lock table and a modelled AWS account. The lab is built by applying a previous, working configuration and then swapping in the faulty files or changing the cloud behind Terraform's back. Nothing is a flag you can clear: tasks test files, state, backend, locks and cloud.

The console is a training model of Terraform, not the real binary. Only part of the language, resource types and flags exists, anything else fails with an explicit error, and it is non-interactive: `terraform apply` needs `-auto-approve` or a saved plan, and `force-unlock` needs `-force`.

An AWX lab holds inventories, credentials, projects, job templates and jobs. A launched job moves through pending, waiting and running to successful or failed, so its output is worth reading while and after it runs.

| Problem | First thing to read | Proof of repair |
|---|---|---|
| Drift | `terraform plan` | A plan with no changes |
| State lock | The lock error with its ID | Plan runs again |
| Failed job | Job output, first failed task | A successful job |
| Wrong hosts | Template's inventory and limit | Job summary lists the right hosts |

> [!GOTCHA] Never force-unlock a state until you know nobody else is applying. The lock exists to stop two writers corrupting state.
== diagram flow | The Terraform repair loop
Read the plan :: what would change and why
Decide the truth :: the code or the real resource
Edit or import :: bring the two into line
Apply a saved plan :: exactly what you reviewed
Plan again :: expect no changes
== walkthrough
The first example clears a stale lock with care; the second proves that drift is gone.
== example Release a stale lock
The ID comes from the error message of the failed plan.
```bash
$ terraform force-unlock -force 3f1c2a9e-0000-4000-8000-000000000001
Terraform state has been successfully unlocked!
```
== example Review, apply and confirm
```bash
$ terraform plan -out=fix.tfplan
...
Plan: 0 to add, 1 to change, 0 to destroy.
$ terraform apply fix.tfplan
...
Apply complete! Resources: 0 added, 1 changed, 0 destroyed.
$ terraform plan
...
No changes. Your infrastructure matches the configuration.
```
== fail "Error acquiring the state lock"
cause: A previous run stopped without releasing the lock, or another run is still active.
fix: Confirm that no run is active, then use `terraform force-unlock` with the ID shown in the error.
== fail A command works on your laptop and errors in the console
cause: The model implements a subset of commands, resources and flags.
fix: Use the supported form named in the error or the hint. Note the difference so you do not carry it into real work.
== fail An AWX job succeeds but nothing changed on the target host
cause: The template ran against a different inventory or limit than you meant.
fix: Open the job, read which hosts appear in the play recap, then correct the template's inventory or limit and relaunch.
== practice
In a Terraform lab, produce a plan and write down, for every resource it wants to change, whether the code or the cloud is right and why. Only then apply. In an AWX lab, find the first failed task of a failed job and state its cause before editing anything.
== real
Teams protect state with a remote backend and locking, require a reviewed plan before apply, and give AWX users permission to launch templates rather than to see credentials. Manual changes in a cloud portal are the usual source of drift, so the practice to adopt is to change code first and treat a non-empty scheduled plan as an alert.
== takeaways
- Plan, decide which side is true, then apply what you reviewed.
- Unlock only after confirming there is no other writer.
- In AWX the job output and play recap are the evidence.

> [!TIP] Finish every Terraform fix with a second plan that reports no changes.
== quiz
? Why apply a saved plan file?
+ It applies exactly the changes you reviewed
- It skips the state lock
- It upgrades the providers
- It needs no credentials
= The plan file fixes the set of actions.
? What must you check before force-unlock?
+ That no other run is writing the state
- That the state file is empty
- That the providers are the newest
- That the workspace has no outputs
= Two writers can corrupt state.
? A job succeeds but the target is unchanged. What do you read?
+ The hosts listed in the play recap
- The theme of the controller
- The age of the project folder
- The number of earlier jobs
= It shows where the play actually ran.
? What does the lab's Terraform console require for apply?
+ -auto-approve or a saved plan
- A typed confirmation word
- A second user's approval
- A restart of the lab
= The console is non-interactive.
? How is drift best confirmed as fixed?
+ A later plan reports no changes
- The apply command printed something
- The lock table is empty
- The files were saved
= A clean plan shows code, state and resources agree.

@@ fixitlab-simulation-zero-hero-m08-monitoring-simulators
summary: Working the Prometheus and Grafana labs: targets, queries, rules and alert delivery, graded on real configuration.
minutes: 30
== overview
Monitoring labs give you a Prometheus view and a Grafana view over the same modelled world. Faults are the ones that hurt in production: a target that is silently not scraped, a query that reads zero because a label changed, an alert that fires but reaches nobody.

The lesson of this module is that monitoring is configuration with consequences. A dashboard is not healthy because it has lines on it, and an alert does not exist for your team until a notification arrives.
== how
In a graded monitoring lab you edit the configuration files and Grafana objects in the lab workbench, then reload, as you would on the servers. The engine derives what the targets, rules, alerts and panels show from that configuration. One-click shortcuts that would mark a fault as fixed without doing the work are refused.

| Stage | Question to answer | Where to look |
|---|---|---|
| Scrape | Is the target up? | Targets page or the `up` metric |
| Query | Does the expression return the series you expect? | Query box |
| Rule | Is the alert inactive, pending or firing? | Alerts page |
| Delivery | Did a notification reach the receiver? | Alert delivery and silences |

An alert with a `for` duration stays pending until the condition has held that long, so give it time before concluding that the rule is wrong.

> [!GOTCHA] A silence hides notifications without fixing anything. A firing alert that nobody receives may simply be silenced.
== diagram flow | Debug a missing alert in order
Scrape :: the data must exist
Query :: the expression must match it
Pending :: the condition must last for the set time
Firing :: the alert is raised
Delivery :: routing sends it to someone
== walkthrough
Work from the data upwards. These queries are typed in the Prometheus query box; the shell form shows the same API.
== example Is the target being scraped?
```bash
$ promtool query instant http://localhost:9090 'up{job="api"}'
up{instance="app01:9100", job="api"} => 0 @[1767012000]
```
== example Validate rules before reloading
```bash
$ promtool check rules alerts.yml
Checking alerts.yml
  SUCCESS: 2 rules found
```
== fail A panel shows "No data"
cause: The query selects a label value that no series has, often after a job or instance was renamed.
fix: Query the bare metric name, read the labels that exist, then correct the selector.
check: promtool query instant http://localhost:9090 'count by (job) (up)'
```output
{job="api-server"} => 2 @[1767012000]
```
== fail The alert stays pending
cause: The condition has not held for the whole `for` period, or it keeps flapping and the timer restarts.
fix: Wait out the period. If it flaps, graph the expression and choose a threshold or window that matches the real condition.
== fail The alert fires but no message arrives
cause: The route does not match the alert's labels, the contact point is wrong, or a silence covers it.
fix: Compare the alert's labels with the route matchers, then check silences and the contact point.
== practice
In a monitoring lab, break one thing after you have solved it (rename the job label), watch which panel and which rule stop working, and repair both. You are done when the alert reaches its receiver again.
== real
Teams that keep rules and dashboards in version control can review a change to a threshold as carefully as a change to code, and can run `promtool check rules` in the pipeline. The failure that does the most damage is a quiet one: a renamed label that leaves an alert matching nothing, so it never fires. An alert on `absent()` for critical series guards against that.
== takeaways
- Check scrape, query, rule and delivery in that order.
- Pending is normal until the `for` time has passed.
- Silences suppress delivery, not the problem.

> [!TIP] Test an alert end to end at least once: raise the condition and confirm the message arrives.
== quiz
? A panel is empty after a service rename. What do you check first?
+ Which label values the metric has now
- The Grafana colour scheme
- The age of the dashboard
- The receiver's mailbox size
= The selector probably no longer matches.
? What does pending mean for an alert?
+ The condition is true but not yet for long enough
- The notification is queued at the receiver
- The rule has a syntax error
- The target has been deleted
= The `for` duration has not elapsed.
? A firing alert reaches nobody. Which is a likely cause?
+ A silence or a route that does not match
- The scrape interval is shorter than a minute
- The dashboard is private
- The rule file is in YAML
= Delivery depends on routing and silences.
? What does up equal to 0 tell you?
+ The last scrape of that target failed
- The service has no traffic
- The alert was resolved
- The query is invalid
= `up` records scrape success.
? How do you catch a series that stops existing?
+ Alert on absent() for it
- Lower the dashboard refresh rate
- Add a second datasource
- Increase retention
= A threshold rule over no data never fires.

@@ fixitlab-simulation-zero-hero-m09-windows-and-vmware-gui
summary: Administering through graphical consoles: Active Directory, Windows services and updates, and vSphere objects.
minutes: 30
== overview
Much of enterprise operations happens in graphical tools. The Windows Server lab models Server Manager, Active Directory Users and Computers, Windows Update and the Services console. The vCenter lab models the vSphere inventory with its hosts, datastores, networks and virtual machines.

Clicking is easy to do and hard to repeat. The aim here is to click with the same discipline you would use in a shell: read the current state, change one thing, verify, and know the command that does the same job for the next hundred times.
== how
The Windows model holds a domain, installed and available roles, directory objects, update entries and services with their status and startup type. A scenario breaks one of these: a locked user, a missing group membership, a stopped critical service, a server not yet joined to the domain. The vSphere model holds inventory and records actions as tasks and events.

| Ticket | Where in the GUI | PowerShell or PowerCLI equivalent |
|---|---|---|
| User locked out | ADUC, account properties | `Unlock-ADAccount` |
| Missing access | ADUC, group members | `Add-ADGroupMember` |
| Service stopped | Services console | `Start-Service`, `Set-Service` |
| Machine powered off | vCenter, VM actions | `Start-VM` |

The commands in the last column are what you would use on real systems, where the ActiveDirectory module or VMware PowerCLI is installed.

> [!GOTCHA] Starting a stopped service fixes today. If its startup type is Manual or Disabled it will be stopped again after the next reboot.
== diagram map | What a Windows scenario can break | Windows Server lab
Directory objects :: users, groups and organisational units
Roles :: server features installed or available
Services :: status and startup type
Updates :: pending, installed or failed
Domain :: joined or not
== walkthrough
These are the real commands behind two common clicks, useful when you move from the lab to a domain.
== example Find and unlock a locked account
```bash
$ pwsh -Command "Search-ADAccount -LockedOut | Select-Object -ExpandProperty SamAccountName"
jdoe
$ pwsh -Command "Unlock-ADAccount -Identity jdoe; (Get-ADUser jdoe -Properties LockedOut).LockedOut"
False
```
== example Make a service fix survive a reboot
```bash
$ pwsh -Command "Set-Service -Name Spooler -StartupType Automatic; Start-Service Spooler; (Get-Service Spooler).Status"
Running
```
== fail The user is added to the group but still has no access
cause: Group membership is put into the access token at sign-in, so the existing session does not have it.
fix: Have the user sign out and in again, then test.
== fail The service is running but the lab still fails
cause: The objective requires it to start automatically.
fix: Set the startup type to Automatic as well as starting it.
== fail A virtual machine will not power on
cause: The task error names the cause, for example insufficient resources or a datastore problem.
fix: Read the failed task and its events, fix the named resource, then power on again.
== practice
In a Windows lab, solve the ticket through the GUI and then write the PowerShell that would have done it, including a command that verifies the result. In a vCenter lab, find the task entry your change created.
== real
Service desks unlock accounts many times a day, so repeated lockouts are worth tracing to their source, such as a phone with an old password, rather than unlocking again. In vSphere, the tasks and events view answers "who changed this and when", which is usually the first question after something breaks.
== takeaways
- Verify graphical changes as carefully as shell commands.
- Group changes apply at the next sign-in.
- Startup type decides what survives a reboot.

> [!TIP] After solving by clicking, write the equivalent command; it becomes your automation.
== quiz
? Why does a new group membership not work immediately?
+ The user's token was built at sign-in
- Active Directory applies it after a week
- The group must be renamed first
- The server needs more memory
= A new sign-in rebuilds the token.
? A started service is stopped again after reboot. What was missed?
+ Its startup type
- Its display name
- The domain's password length
- A virtual machine snapshot
= Only automatic services start at boot.
? Which cmdlet unlocks an Active Directory account?
+ Unlock-ADAccount
- Enable-ADOptionalFeature
- Set-ADForest
- Reset-ComputerMachinePassword
= It clears the lockout.
? Where do you look when a VM power-on fails in vCenter?
+ The failed task and its events
- The login banner
- The inventory's sort order
- The client's language setting
= The task records the reason.
? An account locks again an hour after every unlock. What is the better action?
+ Find the device or job using an old password
- Disable the lockout policy
- Unlock it on a schedule
- Delete and recreate the user
= Fix the source, not the symptom.

@@ fixitlab-simulation-zero-hero-m10-enterprise-training-deployment
summary: Running FixItLab for a team: offline installs, data locations, backups, content updates and support evidence.
minutes: 25
== overview
The desktop app is a per-person installation. There is no shared server, no login and no central scoreboard: each engineer has a local database. That makes rollout simple and private, and it decides what a training lead can and cannot do. You can standardise versions and content and ask people to share their progress export; you cannot watch their labs from a dashboard.

Plan a training programme around that: a list of labs per role, a date to review them together, and a way to collect evidence that the learner chooses to send.
== how
Installers exist for macOS, Windows and Linux. They are not signed with paid certificates, so the operating system warns on first run; your security team should decide how that is approved. Each install creates its own data folder, holding the database, logs, scenario packs and cache.

The app checks a signed update list. Scenario packs are verified by size and SHA-256 before installation, and program updates are checked against the signed list.

| Platform | Data folder |
|---|---|
| macOS | `~/Library/Application Support/FixItLab` |
| Windows | `%APPDATA%\FixItLab` |
| Linux | `~/.local/share/FixItLab` |

The environment variable `FIXITLAB_DATA_DIR` moves the folder. Settings offers an export of progress, lab history, interview reports, certificates, bookmarks, notes and preferences to one JSON file; restore only adds what is missing.

> [!GOTCHA] Two copies of the app cannot share one database. Do not put the data folder on a network share for several people.
== diagram flow | A rollout that stays manageable
Pick a version :: everyone starts on the same release
Approve the installer :: agree how the warning is handled
Assign labs :: a short list per role
Review :: learners share exports or walk through a fix
Update together :: move versions and packs on a set date
== walkthrough
Two checks a support person can run on a learner's machine without opening the database.
== example Confirm that the app's backend answers
```bash
$ curl -s http://127.0.0.1:8765/api/health/
{"status": "ok"}
```
== example Measure what the app is using on disk
```bash
$ du -sh ~/Library/Application\ Support/FixItLab/*/ 
120K	.../FixItLab/cache/
2.1M	.../FixItLab/logs/
 12M	.../FixItLab/scenario_packs/
```
== fail macOS says the application is damaged
cause: The download carries a quarantine attribute and the app is not notarised.
fix: After confirming the file came from the official release, remove the attribute.
check: xattr -cr /Applications/FixItLab.app
== fail A learner's progress is missing on a new laptop
cause: Progress is stored locally and was never moved.
fix: Export a backup on the old machine and restore it on the new one.
== fail An update cannot be found on an isolated network
cause: The app cannot reach the update list.
fix: Distribute the installer for the chosen version through your own software channel.
== practice
Write a one-page rollout plan for five engineers: the version, how the installer is approved, five labs per person, and when exports are reviewed. Then export your own backup and restore it into a second data folder set with `FIXITLAB_DATA_DIR` to prove the procedure works.
== real
Training that survives contact with a busy team is small and scheduled: one lab a week tied to a recent incident, discussed for half an hour. Because data stays on each machine, collect only what is needed and say who will see it. That is easier to agree with staff and with a privacy officer than silent monitoring.
== takeaways
- Every install is independent, with its own database.
- Backups are one JSON file and restore only adds.
- Agree versions and lab lists as a team.

> [!TIP] Test the backup and restore path before the first person changes laptops.
== quiz
? Can a lead watch learners' labs centrally in the desktop app?
+ No, each install keeps its own data
- Yes, through a built-in team dashboard
- Yes, if both use the same operating system
- Only during an update
= There is no shared server.
? How does progress move to a new laptop?
+ Export a backup and restore it there
- Sign in with the same account
- It follows the installer
- Copy the application bundle
= The data is local.
? What does restore do to an existing record?
+ Leaves it unchanged
- Overwrites it
- Deletes it
- Renames it
= Restore only adds what is missing.
? What is verified before a scenario pack is installed?
+ Its size and SHA-256
- The learner's score
- The machine's serial number
- The colour of its icon
= The checksum must match the signed list.
? Why not place the data folder on a shared drive for the team?
+ Two copies cannot safely share one database
- The app refuses all folders outside home
- Scenario packs would stop being signed
- Labs would be graded twice
= Each install needs its own database.
