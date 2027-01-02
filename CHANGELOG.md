# Changelog

Notable changes to FixItLab Desktop, newest first. Versions match the git tags and the
installers on [GitHub Releases](https://github.com/pthirupati/fixitlab-desktop/releases).

## [1.0.0]

A desktop app in which the engine, content and interface run on your own computer, for macOS
(Apple silicon and Intel, macOS 13 or newer), Windows and Linux.

**Already have 1.1.0 to 1.4.0?** The app will not offer this version as an update. Download the installer
and run it over your copy; your progress is kept. Back it up first from Settings.

### Finding your way
- The side menu has seven entries: Home, Learn, Practice, Company, Interview, Progress and Settings. The pages of each
  are tabs at the top; help and legal pages are under Settings.
- Choose the job you are working toward and get one lab to start with, then the next. Home leads with the paused lab,
  the next lesson and the open ticket.
- No page text is smaller than 12px, and small text follows the text size setting.
- A lesson check no longer moves the buttons, and says whether the command was run and failed, or not run yet.
- The update card shows only on Home and Settings.
- Change control is explained the first time in the lab panel, can draft the change for you to submit, and can be relaxed
  in Settings.
- A problem with a lab can be saved to a file or emailed, as well as opened as a public GitHub issue.

### Change control and one company
- Editing configuration files and running scripts that change a system need an approved change in scored labs.
  Overlapping changes collide, repeated incidents suggest a problem, and drills and asset changes need a company change.
- The physical database server is `db-bm-01`; `db-prod-01` is the virtual machine. The network, AI, data and GPU
  consoles run on company machines, CI/CD deployments run as containers, and CloudWatch charts and billing follow the
  resources you have.

### Hardware and clusters behave as one system
- Console and terminal read one Kubernetes cluster, including kustomize overlays and volume snapshots. The GPU node is
  part of the company cluster: overheating or a lost GPU shows on the datacenter floor, in kubectl and in the node's shell.
- Powering a server off from its management controller makes its shell unreachable, and powering it on is a new boot.
  Reboot and shutdown of hosts need an approved change.
- Infrastructure, developer and security topic labs have graded terminals, and product and developer labs appear in the
  CMDB, monitoring, incidents and change control.
- New practice: Helm and MongoDB labs, and practice sets mapped to exam objective areas (not affiliated with any exam
  provider).

### Installs and commands behave like a real machine
- In the main Linux terminal, rpm, dnf, apt, dpkg, pip and npm share one package database. An installed package shows
  in `rpm -qa` or `dpkg -l` with its files, services, accounts and history, and stays after a reboot or snapshot
  restore. Red Hat machines answer rpm and dnf, Ubuntu machines apt and dpkg.
- Long options and several command output formats are corrected, including `rm --force`, which deleted directories.

### Local AI without an account
- Setup installs Ollama's standalone server instead of the Ollama application, which asks people to sign in. No
  account, key or extra window. It is offered by default with its download size, can be skipped, downloads in the
  background and carries on after a restart. A smaller model is used when the disk is short.
- An Ollama you installed yourself is used as before. If an earlier version of FixItLab installed the Ollama
  application, Settings offers to replace it; it is not removed without you.
- Gemma 3 is the suggested model only where there is a usable graphics processor (Apple silicon, or a large enough
  NVIDIA or AMD card) and 12 GB of memory. Otherwise it is Qwen 2.5; Gemma 3 can still be chosen, and is slow there.
  Under 7.5 GB of memory, interviews use the built-in engine unless you turn local AI on.
- On macOS, local AI needs macOS 14 or newer.

### Labs and learning
- Break-fix labs with hints, solutions and automatic grading, in a built-in simulator. Docker is not needed and no
  longer offered. Labs in a topic series set up and grade that topic.
- Practice labs have no clock and can be paused and resumed. Timed exams grade work done in time and show a clock.
- Coding labs, shell-script labs, Python project labs and code playgrounds run inside a sandbox: the operating
  system's own where there is one, otherwise compiled to WebAssembly. React labs are real React with JSX and
  hooks, Node labs use in-memory versions of the Node modules, and the Java track is written and graded in
  JavaScript (no Java runtime ships). The source of the GPL software used for shell labs is published on the
  same release (`FixItLab-shell-vm-source.tar`).
- Tutorials and hand-written lessons with a live machine and task checks, at every level of every technology,
  with end-of-module quizzes. Projects with a task board, printable certificates and certification practice
  tracks. The tracks do not cover every objective.
- Kubernetes workspaces and clusters of your own, EKS, AKS and GKE, NVIDIA and AMD GPU labs, AI infrastructure,
  Forward Deployed Engineering and cybersecurity labs. Clusters, GPUs and models are simulated.

### Catalogue, drills and content updates
- Lists show a recommended core of 500 labs, with the rest under "More practice". Search still finds every lab.
- Combined-fault labs are titled by one symptom, and the ticket lists the others.
- Command drills under Practice repeat commands on a schedule and grade the machine's state.
- Lab content can be updated apart from the app with signed packs, and removed again without losing progress.
- vCenter host profiles list NTP, SSH, DNS and power policy differences per host.
- Labs that only check commands, with no modelled product behind them, are labelled "Command practice".

### Question banks, interviews and team chat
- Question banks for each certification track, your own banks, import and export as plain data files, and a skill
  map by exam objective.
- Interview styles can be picked per round. A technical round can include a typed hands-on task, with remarks on the
  commands you type. Questions answered weakly come back. Live captions while you speak. Hindi and Telugu scorecard
  labels (not reviewed by a native speaker).
- A Teams-style channel per open ticket with the same operations team bots (simulated).
- Settings shows what takes disk space and can clear history.

### Known limits
- Hardware, clusters and cloud services are modelled, not real. Nothing here was compared against real equipment.
- Installers are not code-signed. Intel Mac and arm64 builds other than Apple silicon have had little testing.
- The microphone and camera paths of interviews have only been tested with generated input.
- Many labs do not yet show a per-step "Done when" outcome.
- 133 labs check commands only ("Command practice"). Several variants share a title.
- Graphics card detection has not been tried on real NVIDIA or AMD hardware.
- Lesson sample outputs marked illustrative were not executed, and vendor output layouts are not all fact-checked.

### Terminals and editors
- vi and vim open a real modal editor, with nano keys as well, in the lab terminals and most consoles.
- Tabs and split panes are separate sessions. `top`, `watch`, `tail -f` and `ping` stop with Ctrl-C, pagers page,
  passwords are not echoed or kept in history.

### One company across the consoles
- A change made in vSphere, AWS, Azure, Google Cloud, OpenStack, the datacenter or MAAS is what the machine's
  terminal shows next, including its uptime. What is and is not connected: [docs/INTEGRATION.md](docs/INTEGRATION.md).
- A CMDB of the company's assets and a datacenter view across sites, rooms, racks and positions.
- A walkable AI datacenter, a ticket board, change approval before risky actions, and incidents that close only
  after recovery. All of the company is invented.

### Mock interviews
- Spoken or typed interviews in English, Hindi or Telugu with on-device voices and speech recognition. Camera and
  microphone are off each time you join until you turn them on. An uploaded resume can be replaced or removed.

### App
- Updates you can cancel, keep for later or leave to run, from a signed update list checked before installing.
- Weekly automatic backups, restore during setup, a recovery screen for a damaged database, and erasing your data.
- Command palette, find on page, notes and notifications.
- Version sharing is off unless you say yes: version and operating system, once a month.

### Security
- Learner code runs only inside a sandbox, and learner SQL is kept inside its own database.
- The local engine refuses requests that do not come from the app, and unknown web addresses ask before opening.
- If you have a 0.1.x build installed, replace it: the SQL playground in 0.1.5 and earlier could read and write
  files on your computer.

### Known limitations in this release
- The installers are not signed with a paid certificate: macOS and Windows warn the first time you open them.
- The Windows update path (silent install, then restart) has automated tests but has not been confirmed on a real
  Windows computer, and it cannot roll back.
- Every technology is simulated. Not all of the consoles are connected to each other; see
  [docs/INTEGRATION.md](docs/INTEGRATION.md).
- On macOS, learner programs have no memory limit, and files in `/tmp` are readable and writable by them.
- Linux AppImage needs `libfuse2`; code labs are faster with `bubblewrap`.
