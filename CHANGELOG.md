# Changelog

Notable changes to FixItLab Desktop, newest first. Versions match the git tags and the
installers on [GitHub Releases](https://github.com/pthirupati/fixitlab-desktop/releases).

## [Unreleased]

vi is now vim. Every lab console opens the same editor for vi, vim, view, nano, vimdiff, visudo, crontab -e and the like.

- Normal, insert, visual and command-line modes, arrow keys and Escape, motions, operators, search, substitute, undo and redo.
- Saves write the simulated file under its permissions; read-only files, swap files and the usual vim messages behave as in vim.
- Multi-line paste runs line by line, keys the terminal does not use no longer swallow the next one, and long lines repaint correctly.
- Ctrl+R and Ctrl+W typed in a console command line no longer reload or close the app on Windows and Linux.

Technologies in one lab now act on each other. What is and is not connected: [docs/INTEGRATION.md](docs/INTEGRATION.md).

- React labs are now real React: components with JSX and hooks in App.jsx, rendered and tested with React.
- Node labs now use http, fs, path, events, streams and crypto (in-memory versions inside the sandbox) in app.js.
- The Java track says that its exercises are written and graded in JavaScript; no Java runtime ships.
- Drafts saved for the old React and Node tasks are not loaded into the new ones; solved labs stay solved.
- A reboot, stop and start, resize, disk change, snapshot revert or delete made in vSphere, AWS, Azure, Google Cloud, OpenStack, the data centre or MAAS is what the machine's terminal shows next, including its uptime.
- A machine that goes down is unreachable from other machines, takes its Kubernetes node down, is unreachable to AWX and fails its Commvault backup with the reason.
- Directory accounts, DNS names and cloud firewall rules made in one console are honoured in the terminal.
- The company view shows whether cloud disks, buckets and databases have a snapshot, versioning or backups.
- A power action on one virtual machine no longer disconnects the lab's terminal when the terminal is on another machine.
- A change to one server no longer shows in the terminal of another.
- A disabled or locked directory account is refused by every console; read-only groups cannot change anything.
- New cloud instances are discovered by monitoring; Commvault backs up and restores cloud instances, disks, buckets and databases.
- Stand-alone applications (PeopleSoft, CI/CD, mesh, scanners and others) are unavailable while the machine they run on is down.
- After a reboot, settings made only at runtime (sysctl, firewall rules) are gone and processes have new ids.
- Pending changes between a console and the terminal, and injected faults, now survive an app update.
- Version sharing, off unless you say yes: the app can report its version and operating system (and, after an update, the previous version), once a month. The releases page shows the totals by month. Change it in Settings.
- Updates: Settings offers the latest version first and lets you choose any other release newer than yours, with its notes. Older versions are never installed. Automatic updates still move to the latest.

Tutorials, lessons and projects

- Course tutorials were rewritten: each module has hand-written, topic-specific material, and the generated filler text is gone. The website draws their diagrams, examples and failures.
- More lessons at every level for GPU and AI infrastructure, Docker, Kubernetes, Linux, RHEL, Networking, Terraform, Git, Ansible and AWS. A check now needs the work to be done, not an answer typed.
- Four end-to-end projects across technologies, security practicals and two cyber range labs.

Simulators behave more like the real thing

- Stopping, deleting, filling and revoking have their consequences in Linux, containers, Terraform and the cloud, storage and virtualisation consoles.
- Actions that did nothing but reported success now do the work or say they are not supported. Some older labs can no longer be completed by claiming a fix.
- Sample requests in Python labs no longer succeed for any address, and copying a prompt exercise's own text no longer passes it.

The releases page on the website shows GitHub's download count for each installer.

## [1.4.0]

Redesigned tutorials, deeper simulators, and updates that you can cancel or leave to run by themselves.

New
- Tutorials: a new look for every technology, with a header per technology, layered and flow diagrams, progress cues and more reading where a tutorial was thin. More interactive lessons.
- Updates: cancel a download; a finished download is remembered after closing the app; an optional "Update automatically" setting. A download interrupted half way starts again.
- Kubernetes: AI infrastructure labs, admission policies, VPA, `kubectl debug` and `cp`, your own Helm charts, GPU operators, priority and preemption, and more scheduling behaviour.
- GPUs: more NVIDIA and AMD host labs, separate learning paths, and GPU bare-metal labs.
- Managed Kubernetes clusters appear in the AWS, Azure and Google Cloud consoles; vCenter lifecycle actions, CPU and memory hot add.
- Cross-technology labs offer every console their ticket needs.
- Terraform `check` blocks and more functions; Redfish and `ipmitool` actions; `tc` delay and loss on network lab hosts; delete locks and deletion protection in Azure and Google Cloud.

Changed
- Azure storage and Google Cloud bucket names that the real services would refuse are now refused.
- SSH to a practice EC2 instance is refused when its security groups do not allow port 22.
- Powering a guest off from the terminal stops the cloud instance, a failed GPU disappears from `nvidia-smi`, and monitoring shows a machine another console took down as down.

Fixed
- Many commands shown in labs and documentation that did not work.
- A damaged saved lab state starts a fresh environment instead of showing an error.
- A malformed request to the router console no longer fails with a server error.

The update from 1.3.0 to this version still behaves as 1.3.0 does; the new update options work from 1.4.0 on. GPU, cluster, cloud and datacenter behaviour is simulated.

## [1.3.0]

Managed and self-built Kubernetes clusters, separate NVIDIA and AMD GPU labs, and labs that keep their state.

New
- Kubernetes: EKS, AKS and GKE with `aws`, `az` and `gcloud` in the lab terminal; `kubeadm` init, join, certificates, static pods and etcd backup and restore; GPU sharing with HAMi on mock GPUs; Gateway API; Pod Security Admission; node pool autoscaling; a two-cluster migration lab.
- GPUs: NVIDIA and AMD labs are now separate, with driver, software stack, partitioning, log and health labs and ROCm commands on AMD nodes.
- Lessons for shell, Ansible, Terraform, the three clouds, NetApp, security, datacenter, networking and GPU nodes.
- Incidents raised from the simulated systems that close only after recovery, change approval for destructive actions, and views of what depends on what.
- Dell EMC: PowerStore restore and thin clone and Data Domain replication labs.

Fixed
- GPU, service mesh, OpenTelemetry and router labs keep your work instead of losing it after two hours.
- Desktop backup and restore include environments kept between labs.
- Controls in the Windows, Grafana and vSphere consoles that did nothing or claimed success.
- The Windows calculator crash.

## [1.2.0]

A Kubernetes workspace of your own, interactive lessons, and two new technologies.

New
- Kubernetes: your own clusters that keep their state, a VS Code style project editor, image build and push, NVIDIA and AMD GPU clusters, `kubeadm` upgrades and AI labs. Clusters, GPUs and models are simulated.
- Interactive lessons with a live machine and task checks, for Linux, Git, Docker and Kubernetes.
- Forward Deployed Engineering and Cybersecurity, each with graded labs, projects, a learning path and interview questions.
- Datacenter AI site labs: DGX, HGX, Dell, AMD Instinct and GB300 racks.
- NetApp and Commvault labs on the vCenter cluster.
- DevOps, GitOps and Ansible consoles: an editor and terminal on one working copy, a delivery view, and change approval before deploys and rollbacks in four labs.

Fixed
- AWS, Azure and Google Cloud consoles: resource detail pages, working actions, and `terraform` changes and destroys reach the console.
- The code editor previews and grades your latest code.
- Database labs no longer mix MySQL and PostgreSQL.
- PeopleSoft buttons that did nothing are gone.

## [1.1.0]

Fixes to labs, simulators and interviews, and new company-wide tools.

Fixed
- The terminal is no longer hidden behind the sidebar, and the hide and show controls work.
- Finishing or closing a lab returns you to that technology's scenarios.
- HTML runs and previews in the code editor.
- Disks that a lab creates now appear in `lsblk` and `fdisk`.
- Interviews reuse speech and language models you already have, and ignore noise that is not speech.

New
- vCenter: remove disks, network cards and other devices; lab servers appear there.
- Datacenter inventory (CMDB), with cabling and part installation.
- `terraform apply` creates resources you can open in the matching cloud console.
- A ticket board, change requests with automated approval before risky actions, and a company inventory.
- Vulnerability labs, CI/CD labs and a new set of AI support-bot labs.
- An AMD MI300X simulator and fixes to NVIDIA GPU behaviour. All GPU output is simulated.
- Simulator state is saved between sessions for Kubernetes, Docker and VMware.
- After an interview you can remove the models the app downloaded.

Changed
- Tutorial quizzes are graded by the app, and answers appear after you pass.

## [1.0.2]

Keeps the app's building blocks up to date. There are no new features.

- Updated the code editor, the styling library and other interface packages.
- Updated the minimum versions of three engine libraries, including a new major version of the Stripe client.
- Updated the tools GitHub uses to test and build the installers.

## [1.0.1]

Uses less processor time and memory.

- A hidden or minimised window now slows its timers and animations. Interview screens are the exception.
- Speech models are unloaded after 10 minutes without use, and use at most 4 processor threads.
- Idle lab engines, expired cache files and old compiled sandboxes are cleaned up while the app runs.
- Ticket resets and team-mate replies share one timer instead of one thread each.
- The AWS console no longer rewrites its saved state every second, and the 3D hall stops drawing while covered.
- Terminal and console windows keep the last 1,000 entries.
- The database is migrated at start only when an update needs it.
- On Windows, fixed a code run now and then failing to start under load (the sandbox could not tell what processor it had).

## [1.0.0]

The first release: a desktop app in which the engine, content and interface run entirely on your own
computer, for macOS (Apple silicon and Intel, macOS 13 or newer), Windows and Linux.

### Labs and learning
- Break-fix labs with hints, solutions and automatic grading, in a built-in simulator or, where Docker
  is available, in containers. Most grading reads your files and the simulated machine; the cloud,
  virtualisation and datacenter consoles are simulations.
- Coding labs, shell-script labs, Python project labs and code playgrounds run inside a sandbox: the
  operating system's own where there is one, otherwise compiled to WebAssembly. The source of the GPL
  software used for shell labs is published on the same release (`FixItLab-shell-vm-source.tar`).
- A walkable AI datacenter in which you can buy, rack, cable and power your own servers.
- Tutorials with end-of-module quizzes, projects and certification practice tracks. The tracks do not
  cover every objective: several in the CKS, AWS, Azure and Google Cloud tracks have no lab yet.

- Datacenter hall servers have files, users, permissions and an editor; pulling a part needs an open
  change record. The GPU lab shell has `lsblk`, `rocm-smi` and `maas`.
- Revealed solutions list their commands one per line.

### Mock interviews
- The interviewer answers your own questions, recognises more ways of asking to repeat, and has its
  own SQLite and OpenStack questions.
- Spoken interviews in English, Hindi or Telugu with on-device voices and speech recognition. Camera
  and microphone are off each time you join until you turn them on.

### App
- Backup and restore of your progress, including lab history, interview transcripts and reports, and
  certificates.
- Signed update list: the app checks each download before installing it.

### Security
- Learner code runs only inside a sandbox, and learner SQL is kept inside its own database.
- If you have a 0.1.x build installed, update to 1.0.0: the SQL playground in 0.1.5 and earlier could
  read and write files on your computer.
- The local engine refuses requests that do not come from the app.
