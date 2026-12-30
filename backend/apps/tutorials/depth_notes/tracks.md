@@ track-nvidia-identify-gpus-and-driver
== concepts
### Three numbering schemes for the same card
A GPU in a server has more than one name, and mixing them up is how the wrong card gets replaced. The `nvidia-smi` **index** follows the order the driver enumerates devices. The **UUID** belongs to that physical GPU and moves with it to another slot or host. The **PCI bus ID** belongs to the location: a replacement card in the same slot normally appears at the same address with a new UUID. So an asset record wants both, plus the serial number from `nvidia-smi -q`, which is what a support case will ask for.

CUDA adds a trap of its own. By default CUDA orders devices with the fastest first, which need not match `nvidia-smi`. In a mixed server, "device 0" in an application may not be GPU 0 in your report. Setting `CUDA_DEVICE_ORDER=PCI_BUS_ID` makes the two agree, and `CUDA_VISIBLE_DEVICES` also accepts UUIDs, which survives renumbering.

On a real host, compare the count from `nvidia-smi -L` with `lspci` for NVIDIA devices. `lspci` works without the NVIDIA driver, so a card seen there and missing from `nvidia-smi` points at the driver or card initialisation, while a card missing from both points at seating, power or hardware.
@@ track-amd-find-the-cards
== concepts
### What the memory figure is for
The VRAM size is the first number a capacity plan needs, but it is a ceiling, not free space. A loaded model needs its weights, its working buffers and, for serving, a cache that grows with concurrent requests. Compare the size you recorded with the current use before promising a card to anyone.

Record the figure per card rather than assuming all cards match. The BDF tells you where a card sits, and a serial or UUID tells you which card it is; after a replacement the address usually stays while the identity changes. Keeping both lets you see that a swap happened.

Containers add one more difference from this lab. A container only sees the device nodes passed into it, typically `/dev/kfd` and selected `/dev/dri/renderD*` entries, so a tool inside it can report fewer cards than the host holds without anything being broken.
== takeaways
### In production use
Capacity and placement decisions are made from this inventory, usually collected automatically after each provisioning run and compared with what the server model should contain. A node that reports seven cards where eight were ordered is held back from the scheduler rather than discovered by a failed job. When two tools disagree on a product name, keep the raw output of both in the record; marketing names are less precise than the device ID shown by `lspci -nn`.
@@ track-amd-check-the-software-stack
== concepts
### Why a kernel update can remove your GPUs
A DKMS module is compiled against the headers of one particular kernel. When the package manager installs a new kernel, DKMS tries to build `amdgpu` for it. If the headers for that kernel are missing, or the driver source does not compile against the newer kernel, the build fails while the update itself appears to succeed. The machine then boots the new kernel with no packaged module, and the problem shows up as "the GPUs are gone".

So check two things together: `uname -r` for the running kernel, and the `dkms status` line for that exact version. A line saying installed for an older kernel proves nothing about this one. Note also that many distributions ship an in-kernel `amdgpu` driver, so a module may load even when the packaged one failed to build, with a different version from the one your ROCm release was tested against. `modinfo amdgpu` shows which file would be loaded.
== takeaways
### In production use
Clusters pin the kernel and the ROCm release together and move them as one tested bundle, one node or one rack at a time. Automatic kernel updates are excluded on GPU nodes. After any reboot a health check confirms that the module loaded, that the card count matches the inventory and that a small ROCm program runs, before the scheduler is allowed to place work. A version table per node makes the odd one out visible in seconds.
@@ track-amd-check-xgmi-links
== concepts
### Reading a link problem correctly
Two different facts are on screen. The topology matrix describes how a pair of GPUs is connected, for example XGMI or PCIe, and how many hops apart they are. Link status says whether those links are working now. A pair that should show XGMI but shows a PCIe path is a significant finding, because traffic between them would still arrive, only much more slowly. That is why a broken fabric often looks like "training got slow" and not like an error.

`amd-smi xgmi` can report link status and link traffic metrics separately, and XGMI error counts are available through `amd-smi metric`. Take the baseline with the same command and software release you will use later, since output layouts change between releases.
== walkthrough
### What to do with a difference
Suppose one link is down after a board swap. First compare with the saved baseline to see exactly which GPU pair changed; one GPU losing all its links suggests that module, while a single pair suggests the path between them. Drain the node so no collective job starts on it, collect `dmesg` output, and follow the server vendor's service procedure. Then verify with the same command and a multi-GPU bandwidth test. A link reported as up but carrying far less than its neighbours is only visible under load.
@@ track-amd-performance-level
== concepts
### What the levels really control
The performance level tells the driver how to manage clock frequencies. `AUTO` lets it scale with load, `LOW` holds them down and `HIGH` holds them up. `amd-smi set` accepts further values such as `MANUAL`, `STABLE_STD`, `STABLE_PEAK` and `DETERMINISM` on hardware that supports them; the stable profiles exist for benchmarking and profiling. Check the help of your installed release before scripting one.

`HIGH` does not guarantee a constant clock. The card still obeys its power cap and temperature limits, so a hot or power-limited GPU can run below the requested level. A benchmark record should therefore include the clocks, temperature and power observed during the run, not only the setting you asked for.
== walkthrough
### Make the restore automatic
The risk in this task is forgetting the last step, or a test script that fails halfway. In a real script, register the restore before making the change: a shell `trap` that runs `amd-smi set --perf-level AUTO --gpu 0` on exit returns the card to normal whether the test passes, fails or is interrupted. Setting the level needs root. Confirm that nobody else's job is on that GPU first, because the change affects whatever is running there, and verify the level afterwards rather than trusting that the command ran.
@@ track-amd-rack-power-cap
== concepts
### The arithmetic the change record needs
Lowering eight cards from 750 W to 600 W removes at most 8 x 150 W = 1200 W from the GPUs' worst case. Wall power falls by a somewhat different amount, because CPUs, memory, fans and power supply losses are not capped by this command. Confirm the saving at the PDU or BMC, which is what the breaker actually sees.

Performance does not usually fall in proportion to watts, but how much it falls depends on the workload, so measure one representative job before and after and quote that figure to the job owners. The allowed range differs by card and server design; read the reported minimum and maximum instead of assuming 600 W is accepted everywhere.

A cap set at runtime may not survive a reboot or driver reload. Apply it from a boot-time service or configuration management and alert when the reported cap differs from the intended one. When the emergency is over, remove that configuration as deliberately as you added it.
@@ track-ai-infra-model-memory
== concepts
### What the 70 GB does not include
Parameters times bytes gives the weights only. A serving process also needs memory for activations, the runtime's own buffers and the key value cache, which grows with the number of concurrent sequences and their length. On this exercise INT8 leaves 10 GB of an 80 GB card for all of that, which may be enough for short requests at low concurrency and too little for long chats from many users.

Two things differ on a real system. Vendors often quote GB as billions of bytes while tools report GiB, so 80 GB is about 74.5 GiB and the margin is smaller than it looks. And quantised models are rarely a pure conversion: some layers stay at higher precision, and the serving framework must support the chosen format on that GPU. Load the model and test with realistic prompt lengths before buying hardware on the strength of the estimate, then score the quantised model on your own evaluation set.
@@ track-ai-infra-read-the-job-queue
== concepts
### Free in total is not free in one place
This exercise has one node, so the free count is a single subtraction. On a cluster it is not: two free GPUs on each of four nodes do not satisfy a request for four GPUs on one node. When a job waits while the dashboard shows idle cards, look at where they are.

Real schedulers tell you their reason. In Slurm, the reason column of `squeue` distinguishes waiting for resources from waiting behind higher priority work, and `scontrol show job` gives the detail. On Kubernetes, `kubectl describe pod` shows the scheduling events for a Pending pod. Read that first; resubmitting usually sends the job to the back of the line.
== walkthrough
### Shrinking a request safely
Changing four GPUs to two in the file is only half the change. A training script may assume a world size of four, and batch size per device, memory use and runtime all move with it. Twice the runtime that starts now can still finish before the full-size job would have started, but check that the model fits on two cards. State the time limit honestly as well, because backfill uses it to decide whether your job fits into a gap.
@@ track-ai-infra-checkpoint-interval
== concepts
### Choosing 30 rather than guessing it
Saving is not free: the job often pauses while state is written. A common starting point is Young's approximation, interval roughly equal to the square root of twice the save time multiplied by the mean time between failures. With a two minute save and a failure about every day across the job's nodes, that is the square root of 2 x 2 x 1440, around 76 minutes. A shorter interval such as 30 minutes trades some throughput for less lost work.

A usable checkpoint holds more than weights: optimiser state, scheduler position, step number and data position. Without them a "resume" silently changes the training. Write to a temporary name and rename when complete, so a crash during the save does not leave the newest file half written, which is also why keeping three is safer than keeping one.
== takeaways
### In production use
Teams rehearse recovery: stop a job deliberately, restart it and confirm the step number and loss curve continue where they left off. Schedulers that preempt or requeue jobs make this routine, not exceptional. Checkpoints of large models are big enough that the shared filesystem's write bandwidth matters, so many jobs saving at the same moment can stall each other. Watch save duration as a metric, and set retention before the volume fills.
@@ track-ai-infra-data-loader-bottleneck
== concepts
### Why workers help, and when they stop helping
With `num_workers: 0` the training process itself reads and prepares each batch, then runs the GPU, so the two never overlap. Worker processes prepare the next batches while the GPU computes, and prefetch keeps a few ready. The step time then approaches the larger of the two times instead of their sum.

That also tells you the limit. Once batches arrive faster than the GPU consumes them, more workers only add memory use and contention. If storage throughput or CPU cores are the ceiling, more workers will not raise it; caching data on local disk, using fewer larger files or moving decoding onto the GPU may.
== walkthrough
### Check the change on a real host
Take the same step log again after editing, over enough steps to get past start-up, since the first batches are slow while workers launch. Count the CPU cores the job was actually allocated, not the cores in the server: eight workers per GPU on an eight-GPU node asks for 64. In containers, loader workers pass batches through shared memory, and a small `/dev/shm` causes crashes that look unrelated to loading.
@@ track-ai-infra-fair-share-quotas
== concepts
### A guarantee is only as good as the reclaim
Once research is set to 8, the guarantees total the 32 GPUs that exist, so every team can claim its share at the same time. Borrowing then keeps idle cards busy, and preemption is what turns a borrowed card back into a guaranteed one.

Preemption has a cost that the policy file does not show: the borrower's job is stopped. Work that checkpoints loses a little; work that does not can lose days. Say clearly that borrowed capacity is interruptible, and give a grace period long enough to save state. Also expect fragmentation: reclaiming eight GPUs scattered one per node does not help an owner whose job needs eight on one node. Schedulers express these ideas differently, for example as partitions, QOS and fair-share priority in Slurm or as queues and quotas on Kubernetes, so check which limits are hard and which only affect ordering.
== takeaways
### In production use
Quotas are negotiated with numbers: capacity on one side, each team's recent use and queue waits on the other. Put the sum-to-capacity check in the pipeline that applies the quota file, so an over-promise is rejected at review time. Reserve a plan for node failures too, because 32 guaranteed GPUs cannot all be honoured while one node is out for repair.
@@ track-ai-infra-gpu-chargeback
== concepts
### Two different kinds of idle
Allocated against used separates two questions. Low use inside an allocation is the team's habit to fix: an open notebook holding a card overnight, or a job stuck waiting for data. Unallocated cards are the platform team's problem. Charging by allocation pushes teams to release what they are not using.

Be precise about "used". The utilisation figure from `nvidia-smi` means a kernel was running during the sample period, not that the chip was fully occupied, so a tiny workload can report a high number. Publish the definition with the report. Add the idle timeout with a warning and a way to save work, because killing a session that holds unsaved results costs more goodwill than the GPU hours save, and confirm that the notebook service really reads that setting.
== takeaways
### In production use
Start with showback: publish each team's figures for a few cycles before money moves, so attribution errors surface while they are cheap. Every job needs an owner label at submission; untagged usage becomes an argument. Compare trends rather than single days, and report the cost of the idle hours in the same units as the budget, which is what turns a ratio into a decision.
@@ track-ai-infra-inference-autoscaling
== concepts
### Why the floor and ceiling carry the design
An autoscaler reacts to what already happened. It notices a longer queue, asks for replicas, and each new one must be scheduled, pull its image and load model weights before serving anything. The floor of three is what absorbs the spike during that delay, so size it from the traffic you expect before new replicas can arrive.

The ceiling of eight matches the GPU quota: asking for more only creates Pending pods. On Kubernetes the horizontal autoscaler computes the wanted count from the ratio of the current metric to its target, so a per-replica queue of 30 against a target of 10 asks for roughly three times as many. Queue depth has to be published as a metric and exposed to the autoscaler; changing a word in a file does not create the signal. Scale down slowly, since removing a replica throws away a warm model that the next burst will need.
@@ track-aiml-class-imbalance
== concepts
### Recall needs a partner
In this file 18 of the 20 rows are not fraud, so a model that never flags anything scores 90 percent accuracy and zero recall. Switching the metric to recall exposes it. Recall alone can be gamed in the opposite direction: flag every transaction and recall is 100 percent. Report precision beside it, the share of flagged cases that really are fraud, and agree how many false alarms the reviewers can handle each day.

With only two fraud rows, any measured recall is 0, 50 or 100 percent, so it says very little. Real evaluations need enough rare cases in the test set for the number to be stable, a split that keeps the class ratio, and resampling or class weights applied to training data only. A resampled test set no longer describes the traffic the model will face.
@@ track-aiml-reproducible-training
== concepts
### Seeds are per library
A program can draw random numbers from several generators: Python's `random`, NumPy, and each machine learning framework have their own. A `seed: 42` line in a file does nothing until the code passes it to every one of them. In scikit-learn, that usually means setting `random_state` on the splitter and on the estimator.

A dataset name such as `churn-2026-03` is only a pin if nothing can rewrite it. Store a checksum or an immutable version identifier with the run, so a later correction to the file is detected. Pinning one library still leaves its dependencies free to move, so commit a full lock file or a container image digest.

Finally, test the claim. Train twice and compare predictions on a fixed sample. Parallel and GPU arithmetic can add in different orders and give slightly different results, so state the tolerance you accept rather than promising bit-identical output.
@@ track-aiml-overfitting-early-stop
== concepts
### Patience, and why the best epoch must be saved
Validation loss is noisy. Stopping at the first rise can end training just before a further improvement, so patience allows a number of epochs without a new best. With patience 2, training continues two epochs past the best one before stopping, which means the final weights are never the best ones. Keep a copy of the model from the best epoch and restore it at the end.

Hard-coding `epochs: 4` records what this log showed. With new data or a different learning rate the turning point moves, so on a real project it is better to set a generous maximum and let early stopping decide on each run.

Because the stopping point was chosen using the validation set, that set is no longer unseen. Quote final performance from a test set that played no part in the choice. Other remedies for the same symptom are more data, regularisation and a smaller model.
@@ track-aiml-target-leakage
== concepts
### Leakage is about time, not about column names
`cancellation_reason` is an easy case because the name gives it away. Harder ones look innocent: a support ticket count that includes the cancellation call, a balance overwritten when the account closed, or an average computed over a window that extends past the prediction date. Each is filled in or changed after the moment you claim to predict from.

The reliable test is to choose a prediction date and rebuild every feature using only rows that existed then. A database that keeps just the latest value cannot answer that, which is why feature pipelines keep history.

Leakage also hides in preprocessing. Fitting a scaler, an imputer or a feature selector on the whole dataset before splitting lets test rows influence training. Fit on the training part only and apply to the rest. After removing a leak, retrain and publish the lower score as the new baseline, with the reason.
@@ track-aiml-test-set-contamination
== concepts
### What exact matching misses
`grep -F -x -f train.csv test.csv` treats each training line as a fixed string and prints test lines that are identical to one of them. That is strict: a trailing space, Windows line endings in one file or a different ID column makes two copies of the same example look different. Normalise the files, or compare only the feature columns and label. If both files carry the same header line, it matches too and disappears from the output of the inverted command, so check the first line of `test_clean.csv`.

Related rows are a second kind of contamination. Several records from one customer, or frames from one video, let a model recognise the source rather than learn the pattern. Split by customer or by time so that whole groups stay on one side. Then rescore on the clean set and report the old and new figures together, with the number of rows removed.
@@ track-aiml-choose-a-threshold
== concepts
### The threshold depends on how common positives are
The cut at 0.6 catches every positive in this file with one false alarm. That is a property of these rows. A threshold chosen on a handful of examples sits exactly on the lowest positive score, so the next genuine case at 0.58 is missed; use enough validation data and leave a margin.

Precision also shifts with the share of positives in live traffic. If real positives become rarer while the model is unchanged, the same threshold produces a larger proportion of false alarms. Work out the daily alert count from expected volume and agree it with the people who must handle it.

A score of 0.6 is not automatically a 60 percent probability unless the model is calibrated. A retrained model can spread its scores differently, so the threshold belongs with the model version and should be rechecked and rolled back together with it.
@@ track-aiml-model-rollback
== concepts
### Changing the pointer is not the same as serving
Editing `model_version` records the intent. The serving process usually loads weights into memory at start, so it keeps answering with v7 until it is restarted or told to reload. Confirm the version from the running service, ideally a field in its response or a metric label, and watch the error rate come down before declaring the incident over.

A rollback can fail when more than the weights changed. If v7 shipped with new preprocessing, new input fields or a different threshold, v6 weights behind v7 code may be just as wrong. Version the model, its preprocessing and its configuration as one unit.

Blocking v7 matters because automated promotion will otherwise pick the newest candidate again. Make sure whatever promotes models actually reads that list.
== takeaways
### In production use
Keep the previous version deployable, not merely stored: confirm that its artefact still downloads and loads on the current serving image. Larger releases go to a small share of traffic first, with the rollback condition written down in advance, so the person on call follows a rule instead of debating it. Afterwards, save the inputs that v7 handled badly and add them to the evaluation set.
@@ track-aiml-alert-on-quality
== concepts
### What a jump in flagged share can mean
A rise from 2 percent to 40 percent does not prove the model broke. The traffic may have changed, an upstream field may have started arriving empty or in another unit, or there may be a real wave of events. The runbook should check the inputs and the release history before reaching for a rollback.

The `for: 30m` clause keeps the alert pending until the condition has held that long, which removes blips at the price of a half hour delay. An upper bound alone also misses the opposite failure: a model that stops flagging anything looks calm, so add a lower bound.

The expression needs the service to export that metric, and a ratio over very few requests swings wildly at night, so require a minimum volume. If the metric disappears, the expression returns nothing and stays silent; alert on its absence too. Then fire the alert once on purpose to prove it reaches a person.
@@ track-rhel-users-groups-shared-folder
== concepts
### Setgid gives the group, umask gives the write bit
The setgid bit makes new files take the group `webops`. It does not decide their permissions. Those come from the creating program and the user's umask: with a umask of `0022` a new file is mode 644, so a colleague in the group can read it but not edit it. Test as one user, then try to write as the other. If it fails, set a suitable umask for the team or add a default ACL with `setfacl -d -m g:webops:rwx /srv/web`.

Files moved in with `mv` keep their old group and mode, because nothing new is created; copy them or fix them with `chgrp`. In mode 2770, anyone in the group can also delete another member's files, since deletion is governed by the directory. Add the sticky bit (3770) if that is not wanted.

Group membership is read at login, so an existing SSH session or running service needs a fresh login or restart.
@@ track-rhel-read-journal-and-fix-service
== concepts
### 203/EXEC has more than one cause
The status means systemd could not execute the program in `ExecStart`. A missing execute bit is the case here. The same code appears when the path is wrong, when a script's first line names an interpreter that does not exist, or when the file has Windows line endings so the interpreter name ends in a carriage return. SELinux can also refuse execution of a file that carries the wrong label, typically one moved from a home directory; check with `ls -Z` and `restorecon`.

On a real host narrow the log with `journalctl -u report -b` for the current boot, and use `systemctl cat report` to see the unit file actually in force, including drop-ins. After editing a unit, run `systemctl daemon-reload`; changing only the script or its mode does not need it.

`enable --now` covers both the running state and the next boot, but check them separately afterwards with `systemctl is-active` and `is-enabled`. A service that starts and then exits reports success for the start and fails later.
@@ track-rhel-open-https-in-firewalld
== concepts
### A rule opens the path, not the service
Adding `https` allows TCP port 443 in one zone. It does not start a web server or give it a certificate. Before changing the firewall, confirm with `ss -tlnp` that something listens on 443 on an address other than loopback. The client's error helps: "connection refused" usually means the packet reached the host and nothing is listening, a port rejected by firewalld's default zone typically appears as "no route to host", and a zone that drops packets gives a timeout.

Zones are chosen per interface or source address. If the machine has two interfaces, `firewall-cmd --get-active-zones` shows which zone receives the traffic, and a rule added to the default zone may not be the one that applies.

`--reload` replaces the running rules with the permanent ones, so any temporary rule added earlier disappears. Look for such differences before reloading a busy server. Finally, test from another machine with `curl -v https://` and the server's name; a test on the host itself does not cross the firewall in the same way. Restrict the source with a rich rule or a separate zone if only known clients should reach the site, and remember that network firewalls or cloud security rules upstream can block 443 even when this host allows it.

@@ track-windows-new-starter-account
== concepts
### Why the order is password first, then enable
An account enabled while it still has no password, or a known default, can be used by anyone who guesses the user name. Setting the password while the account is disabled closes that gap. Outside a lab, do not type the temporary password as a literal in a script or ticket: prompt for it with `Read-Host -AsSecureString` or generate a random one per joiner, never a shared phrase such as the season and year.

Forcing a change at first sign-in has a catch: a new starter who only uses webmail or a VPN client may have no way to perform the change and simply sees a refused sign-in. Test the path they will really use.
@@ track-windows-share-permissions
== concepts
### Check what the user ends up with
The share permission `Change` allows reading, writing and deleting over the network, and NTFS `Modify` allows the same on the files, so the two layers now agree. Before removing `Everyone`, look for who else relied on it: a scanner, a backup account or another team may never have been listed by name. `Get-SmbOpenFile` and `Get-SmbSession` show who is connected right now, and the security log can show more over time if auditing is on.

A user added to `Eng-Staff` today keeps the old token until they sign out and in again, so a failed test just after the change does not always mean the permission is wrong.
@@ track-windows-dns-publish-app
== concepts
### Caching works against you in both directions
Clients and resolvers keep answers for the record's TTL. They also remember failures: if someone looked up `portal` before you created it, their machine may keep answering "does not exist" for a while. `Clear-DnsClientCache` clears one client, not the resolvers in between.

A CNAME may not share its name with other records, so it cannot replace a zone's own name. The alias also changes only the lookup. The browser still asks for `portal`, so the web server's certificate and host binding must include `portal`, or users reach the right machine and get a certificate warning.
== walkthrough
### Test against the server you changed
`Resolve-DnsName` uses the client's configured resolver and cache. To check the zone itself, add `-Server` with the domain controller's name, then repeat without it to see what users get. A difference between the two answers points at caching or forwarding, not at your record.
@@ track-windows-scheduled-automation
== concepts
### Registered is not the same as working
A task runs without your profile, mapped drives or current directory, so the script must use full paths. Running as `SYSTEM` gives broad rights on the local machine, so keep `C:\Scripts` writable only by administrators: anyone who can edit the file can run code as `SYSTEM`. On the network, `SYSTEM` authenticates as the computer account.

PowerShell's execution policy can stop an unsigned script, and the task then records a failure that you never see on screen. Start it once with `Start-ScheduledTask` and read `LastTaskResult`: 0 means the program exited successfully, and 267011 means the task has not run yet. Have the script write its own log, and do a first run that only lists what it would delete.
@@ track-windows-firewall-scoped-rule
== concepts
### How the rules combine
Windows Defender Firewall blocks inbound traffic that no rule allows, and an explicit block rule wins over an allow rule. Allow rules add up, so a narrow new rule does nothing to restrict a port while an older, wider rule still allows it. That is why closing the legacy rule is part of the task.

The `Domain` profile applies only when the machine can detect its domain on that connection. A server that falls back to `Public` after a network change silently stops matching your rule. `Get-NetConnectionProfile` shows which profile is in use. Test from a host inside `10.0.2.0/24` with `Test-NetConnection` and the port number, and from one outside, so that you have proved both the allow and the refusal.
@@ track-windows-domain-password-policy
== concepts
### The exceptions you may not be looking at
The default domain policy is not necessarily what applies to a given person. A fine-grained password policy assigned to a user or group takes precedence, so check `Get-ADFineGrainedPasswordPolicy` before telling an auditor that everyone has 14 characters.

Removing "never expires" from `svc-report` deserves care: if its password is already older than the maximum age, it can count as expired straight away, and whatever uses it stops signing in. Set a new password and update the service in an agreed window first. A group managed service account avoids the problem by having Windows rotate the secret.

A lockout threshold also lets someone lock accounts deliberately by sending wrong passwords, so alert on lockout events and keep a tested emergency administrator path.
@@ track-vmware-create-first-vm
== concepts
### What the size choices cost
Four gigabytes and two vCPUs are a reservation of nothing by default: hosts may promise more than they physically have, and the scheduler shares what exists. Oversized VMs make that sharing harder, because more virtual processors need physical cores to run on and memory the guest touches must come from somewhere.

A real VM also needs things this exercise skips: a port group for its network card, a guest operating system type so the right virtual hardware is chosen, and an installation source or template. A new empty VM powers on and then has nothing to boot. After creation, check which datastore and network it landed on, and that VMware Tools is installed once the guest is up.
@@ track-vmware-deploy-from-template
== concepts
### A copy is identical, including what should be unique
Deployment gives every VM the same disk contents. Hostname, IP settings and machine identity must differ, so real deployments apply a guest customisation specification or a first-boot tool such as cloud-init. Without that, two machines can claim the same name or address, and both misbehave.

The template is also a snapshot in time. Its packages age from the day it is sealed, so patch a freshly deployed machine or rebuild the template on a schedule. A version or build date in the template name tells you which machines came from an image that later turned out to have a flaw.
== walkthrough
### Before you hand it over
The annotation records the owner, but verify the machine as well: size as requested, connected to the right network, a unique name and address inside the guest, and present in backup and monitoring. A VM deployed from a standard build is not automatically in either.
@@ track-vmware-resize-a-vm
== concepts
### Shut down guest and power off are different buttons
In this lab `vc vm poweroff` stands for a clean guest shutdown. In real vSphere the two are separate operations: powering off cuts virtual power at once, while shutting down the guest asks the operating system through VMware Tools. PowerCLI names them `Stop-VM` and `Shutdown-VMGuest`. The guest shutdown returns before the machine is off, so wait for the powered-off state before editing.

After power on, check inside the guest that it sees 4 CPUs and about 8 GB, and that applications with fixed limits, such as a Java heap or a database buffer pool, were raised too. Otherwise the VM is bigger and the service is not.
@@ track-vmware-grow-storage
== concepts
### Growing a datastore depends on what is under it
The lab grows a datastore with one command. In a real estate the steps depend on the type. A VMFS datastore is grown by first enlarging the LUN on the array, or presenting another, and then expanding VMFS. An NFS datastore is grown on the storage system that exports it, and vCenter simply sees more space.

With thin disks, watch provisioned space as well as used space. Deleting files inside a guest does not necessarily return the blocks to the datastore; that depends on unmap support along the whole path.
== walkthrough
### Finish inside the guest
After adding the 200 GB disk, rescan in the guest, confirm the new device by its size, then partition, format and mount it, and add it to the boot configuration by UUID. Check the device name carefully before formatting: choosing the wrong one destroys existing data.
@@ track-vmware-least-privilege-access
== concepts
### A role does nothing until it is placed
In vCenter, access is the combination of a user or group, a role and an object in the inventory, optionally inherited by children. The same role at the top of the tree and on one folder grants very different reach.

Note what the last step does: setting `ops-night` to `Night Operator` replaces `Read Only` as its role. A newly created role holds almost no privileges, so on a real system add the specific ones the night shift needs, such as power operations and console access, and then sign in as that user to test one allowed and one refused action. Directory groups make the review easier, since removing a leaver is then one change.
@@ track-vmware-early-warning-alarms
== concepts
### Turn a percentage into time
A threshold is useful only if the time between warning and full is longer than the time needed to respond. A datastore growing 1 percent a week gives months at 75 percent; one absorbing a large snapshot can go from 75 to full in hours. Look at the growth rate, and at how long it takes to get more storage approved.

vCenter ships with built-in alarms, including datastore usage, so read what exists before adding a duplicate that sends two messages for one problem. An alarm that only turns an icon red is noticed by whoever happens to be looking: configure a notification to a monitored destination, then trigger it once to prove the message arrives. For host memory, a brief spike is normal, so require the condition to last.
@@ track-vmware-change-with-rollback
== concepts
### What the snapshot does to a running database
After a snapshot, new writes go to a separate delta file that grows with the change rate, and a busy database changes a lot. VMware's guidance is not to keep a single snapshot longer than 72 hours. Deleting it merges the delta back, which takes time and input/output on a large one, so do it outside the busiest period.

Reverting also rewinds what other systems have already seen: transactions acknowledged to clients after the snapshot disappear. Write the health check and the decision deadline before the change, so that you revert early, while little has been accepted. The older snapshot on this VM is worth a note to its owner.
@@ track-vmware-publish-standard-image
== concepts
### Generalise before you seal
The clone still carries the source server's identity and data. On Linux that means clearing `/etc/machine-id`, SSH host keys, logs, shell history, stored credentials and the network configuration; on Windows, running Sysprep. A monitoring server is a demanding source, because its agent identity and saved passwords would be copied into every deployment. Power the clone off the network, or change its settings, before first boot so it does not collide with `monitor-prod-01`.

The test deployment should check more than power state: it boots, gets its own name and address, accepts an authorised login and takes updates. Then retire the previous template version so people stop using it.
@@ track-openstack-volume-lifecycle
== concepts
### Delete is permanent, and guests name disks their own way
Cinder's delete removes the volume's data, with no recycle bin in the standard API. Check the name and ID, and take a backup if there is any doubt. Snapshots of the volume also block deletion until they are removed.

The device name shown in the attachment is not a promise about what the guest calls it, especially after reboots or with several volumes. Inside the guest, find the disk by size or serial under `/dev/disk/by-id`, make a filesystem only on a new empty one, and mount by UUID. Detaching a mounted disk can lose buffered writes and leave a stale mount that hangs later.
@@ track-openstack-readonly-auditor
== concepts
### Proving the refusal
A real run of these commands needs a password on the new account, set with `--password-prompt` at creation, plus the project and domain settings in the environment. An authentication failure then tells you nothing about the role.

Policy is enforced by each service separately, so one refused server stop proves that the compute service treats `reader` as read-only, not that every service in the cloud does. Test storage, network and image actions as well. `openstack role assignment list --user audit-reader --names` shows whether a group or an earlier grant gives the account more than you intended, since roles add up.
@@ track-openstack-heat-stack-lifecycle
== concepts
### On a real cloud the template travels with the command
The lab lets you create and update a stack by parameters alone. The real `openstack stack create` needs a template file given with `-t`. For an update, pass either `-t` again or `--existing` to reuse the stored template and the parameter values already set; otherwise values you leave out can fall back to the template's defaults.

Before changing an image, use `openstack stack update` with `--dry-run` to see which resources would be replaced. Replacing a server usually gives it a new ID and may give it a new address, and anything on its root disk is gone. Keep templates and parameter files in version control.
@@ track-openstack-capacity-and-quota-review
== concepts
### Compare like with like
Three hosts of 16 vCPUs give 48 physical-side vCPUs and 192 GiB, while each of the two idle projects alone may ask for 80 cores. Usable capacity is the physical figure adjusted by the CPU and RAM allocation ratios, minus what the hypervisors keep for themselves and minus the room needed to evacuate a failed host.

Quotas do not reserve anything. A project within its limit can still get "No valid host" when the cloud is full. Use `openstack quota show` with `--usage` to see consumption against the limit, and check for limits set to -1, which means unlimited. Agree each reduction with the owner, who may be waiting on a release that needs the headroom.
@@ track-baremetal-first-health-check
== concepts
### What each check can and cannot see
The BMC reads hardware independently of the operating system, so power and sensor faults show even on a machine that will not boot. In `ipmitool sensor` output, `ns` means no reading, which may be an empty socket or a failed sensor; compare with an identical healthy server rather than ignoring it. Also read `ipmitool sel list`, because a fault that has cleared leaves no trace in current readings.

`smartctl -H` sees one device. Behind a RAID controller the operating system may see a virtual disk, and the physical drives then need the controller's tool or a `-d` device type option. `free` and `nproc` report what the system sees: compare them with the purchase record, since a failed memory module can simply make the total smaller.
@@ track-baremetal-record-network-and-pci
== concepts
### Evidence from both ends
LLDP reports what the neighbouring switch announces. It needs the `lldpd` service running on the host, LLDP enabled on the switch port, and up to one advertisement interval before anything appears. It describes `eth0` only, so repeat it for every connected interface; bonded servers often go to two different switches.

The BMC port is separate. `ipmitool lan print` gives its address and MAC, but not its switch port; get that from the switch's MAC address table or the cabling record. Record MAC addresses next to port names, since interface names can change after a firmware update or a card swap. `lspci -nn` adds vendor and device IDs, which identify a card more precisely than its description.
@@ track-baremetal-firmware-update
== concepts
### Plan for the update that goes wrong
Read the release notes first: some versions require an intermediate step or refuse downgrade, so "go back to the old one" may not be possible. Update one server of a model, prove it through a reboot and a period of load, then continue in small groups, never both members of a redundant pair at once.

Firmware staged by the operating system is applied during the reboot, which can take noticeably longer than usual and may restart more than once. Keep the BMC console open and do not cut power because the screen looks idle. Afterwards compare the reported version with the target, and check that boot order and BIOS settings are as before. Server vendors often supply their own bundles; use the supported route for that model.

@@ track-baremetal-mirror-data-disks
== concepts
### Created is not the same as protected
A new mirror is usable at once, but the two disks are still being synchronised in the background. `/proc/mdstat` shows the progress, and until it finishes a disk failure may not be survivable. Watch for `[UU]` without a resync line.

The record command differs by family. Red Hat systems read `/etc/mdadm.conf`, while Debian and Ubuntu use `/etc/mdadm/mdadm.conf`. Redirecting with `>` replaces the file, which is safe on a new one and destroys existing array or monitoring settings otherwise. The array also needs a filesystem and a mount entry by UUID, which this exercise stops short of. Set up `mdadm` monitoring with a mail or alert destination, because a mirror running on one disk behaves normally and nobody notices until the second disk fails.
@@ track-baremetal-striped-mirror-with-spare
== concepts
### Which two failures you can survive
With the default layout on four disks, data is mirrored within two pairs and striped across them. One disk in each pair can fail; both disks of one pair cannot. So "RAID 10 survives two failures" is true only for the right two. `mdadm --detail` shows each member's role and set.

The spare holds nothing until it takes over. Rebuilding onto it reads the surviving partner of the failed disk from end to end, which is exactly when a latent bad sector appears, so run regular consistency checks. The rebuild also competes with the database for input and output. After it completes, the set has no spare: replace the dead drive, identify it by serial number before pulling it, and add the new disk so it becomes the spare.
@@ track-baremetal-vendor-support-bundle
== concepts
### Make the evidence datable and safe to send
Add the collection time, the host name and the BMC's own clock (`ipmitool sel time get`) at the top. Event timestamps come from the BMC, and if its clock is wrong the vendor cannot line them up with your operating system logs. `ipmitool sel elist` gives more readable event descriptions than the short list. Do not clear the log before the case is closed.

A full SMART report and FRU data contain serial numbers, which the vendor needs, but other additions such as system logs can include host names, addresses and user names. Review them against your company's rules. Vendors usually also accept or require their own collector, for example the BMC's built-in support archive, which includes controller data that these commands cannot see.
@@ track-baremetal-maas-recycle-node
== concepts
### What release does not clean up
Releasing powers the machine down and returns it to the pool, but the data on its disks stays unless erasing is requested. The release operation accepts `erase=true`, with options for secure or quick erase; a quick erase removes partition information and is not sanitisation. On the real CLI, machines are addressed by their system ID rather than by name, so read the list first.

Things outside MAAS also survive: DNS entries made by hand, monitoring checks, firewall rules naming the old address, BMC users created by the project and BIOS settings it changed. Commissioning proves the basic inventory and passes its selected tests; a quick run is not a burn-in. For a node with accelerators or many disks, add the hardware tests that would have caught the last fault.
@@ track-baremetal-handover-acceptance
== concepts
### One boot override is not a permanent order
`ipmitool chassis bootdev disk` normally sets an override for the next boot only. Afterwards the firmware goes back to its own boot order, so if that still lists the network first, the risk returns. Either set the persistent option (`options=persistent`) where the hardware honours it, or correct the boot order in BIOS or UEFI settings. Then reboot and confirm that the machine comes up from disk.

Note that the firmware update also needs that reboot before the new version is running, so the handover record should show the version read after restart. An acceptance record is most useful when it includes expected against found: CPU count, memory, disks, network links and firmware, with the name of who checked and when.
@@ track-datacenter-find-the-server
== concepts
### Which serial are you matching?
FRU data lists several serial numbers: board, chassis and product. They can differ, and registers commonly record the product or chassis serial (the service tag) rather than the board's, which changes when a system board is replaced. Check which field your register uses before concluding that a machine is missing.

Before anyone touches the server, confirm physically: read the label, and light the identification LED with `ipmitool chassis identify`, so the technician at a row of identical fronts and backs can see it. Also remember that free rack units are only one constraint. A 2U server needs two adjacent units, rails that suit the rack depth, power outlets and network ports.
@@ track-datacenter-bmc-event-log
== concepts
### Archive enough to be useful later
`sel list` gives compact entries; `sel elist` resolves sensor names, which makes the saved file readable by someone who does not have the server. Record the BMC's current time with it using `ipmitool sel time get`, so a wrong clock can be corrected for afterwards.

Check the archive before clearing: open it, see that it has lines and that the latest event is there, and copy it off the machine, because a file under `/root` disappears with the next reinstall. A full log may stop accepting new events on some controllers, so forward events to central monitoring rather than relying on someone reading the BMC. Keep the BMC network itself restricted, since it controls power.
@@ track-datacenter-cabling-audit
== concepts
### Two switches are necessary, not sufficient
LLDP tells you what a port is connected to now. It cannot show a link that is down, because a dead link receives no advertisements, so list expected interfaces that report nothing as findings too. LLDP can also be disabled on some switch ports.

Redundancy depends on more than cabling: the operating system needs a bond or team that fails over, and the switch ports must be in the right VLANs on both switches. A link that has never carried traffic may turn out to be wrongly configured at the moment it is needed. After correcting a cable, verify with LLDP again and, in a window, take one link down and confirm the service stays reachable.
@@ track-datacenter-place-a-new-server
== concepts
### Budget the power you can actually use
Spare watts on a sheet need two qualifications. With redundant A and B feeds, each feed must be able to carry the whole rack alone if the other fails, so the usable figure is not the sum of both. And circuits are normally loaded to a fraction of the breaker rating for continuous use, commonly 80 percent in North American practice.

Ask what the 1800 W figure is: a nameplate maximum overstates typical draw, while an average understates the peak. Use the vendor's sizing tool for the real configuration. Weight is the fourth limit, checked against the rack's rating and the floor. Also think about growth: choosing the rack with the most headroom now keeps the fullest racks from being pushed closer to their limits.
@@ track-datacenter-ups-runtime
== concepts
### Why the calculation is optimistic
The formula assumes that every watt-hour on the label is available at any load. Lead-acid batteries deliver less of their capacity when discharged quickly, and they lose capacity with age and heat, so a calculated 12 minutes is a margin that shrinks. Plan against the vendor's runtime chart and a periodic test under load.

Also check the assumption about ten minutes. The generator must start, stabilise and take the load through the transfer switch, and a failed first start uses up more. Shedding only helps if it happens automatically or someone can act within the first minutes; write down who does it and how. Agree in advance that the services marked low priority really are, since their owners may disagree during an outage.
@@ track-datacenter-rack-maintenance-precheck
== concepts
### What the spreadsheet does not show
A server with two supplies survives only if they are cabled to different feeds, so verify the outlets on site or in the PDU data, not just the count. The remaining feed must also carry the doubled load without tripping.

Majority rules apply per cluster: with two of three etcd members in this rack, losing it leaves one, and the cluster stops accepting writes. Moving a member is itself a change that needs planning, and it should finish and be verified healthy before the window, never during it. Look for dependencies with no cluster at all, such as the only DNS server, a licence server or the switch at the top of the rack. Record who can abort the work and how.
@@ track-datacenter-incident-timeline
== concepts
### When sorting by timestamp misleads
Plain `sort` works here because every line starts with the same ISO 8601 layout. Mixed time zones, local time across a daylight saving change, or one device with a drifting clock will place events in the wrong order. Convert to UTC and measure each source's offset before merging.

The first line in the file is the earliest thing that was logged, not proof of the cause. A sensor may poll only every few minutes, so the cooling fault may have started before its entry. Argue from the mechanism as well: a cooling alarm, then rising inlet temperature, then higher fan speed, throttling and shutdown form a chain. Finish with why the alarm on the first step did not lead to action.
@@ track-netapp-present-a-lun
== concepts
### The host still has work to do
After mapping, the Linux host must discover and log in to the target, or rescan an existing session with `iscsiadm -m session --rescan`. Production hosts reach a LUN over several paths, so enable multipathing and use the multipath device; partitioning one path's `/dev/sdX` directly causes trouble at the first failover. Put a filesystem on it only after confirming the size and serial match the LUN you created, and mount by UUID with the `_netdev` option so boot waits for the network.

Map each LUN to the right group only. Two hosts writing to an ordinary filesystem such as XFS or ext4 on one LUN will corrupt it; shared access needs a cluster filesystem. Watch the volume as well as the LUN, since snapshots also consume its space.
@@ track-netapp-snapshot-policy-and-restore
== concepts
### Restore less than the whole volume when you can
A volume restore is fast but blunt: every file returns to the old state and later snapshots are removed. If only a few files are wrong, copy them from the volume's `.snapshot` directory, or use a single file restore. A FlexClone of the snapshot lets you inspect the old data next to the current one before deciding.

A snapshot is a consistent picture of the blocks, not necessarily of the application. Quiesce a database first, or rely on its crash recovery knowingly. The counts also set how far back you can go: four hourly copies cover about four hours, which is no help for a problem noticed the next week. Snapshots on the same system are not a backup against losing the system.
@@ track-netapp-protect-with-snapmirror
== concepts
### Breaking the mirror is only part of a failover
Making the destination writable does not move any client. The destination SVM needs its own network interfaces, export rules or shares or LUN mappings, and names that clients can be pointed at. A drill that stops at `break` has not tested those, and they are what fails in a disaster.

The recovery point is the last completed transfer, so an hourly schedule can lose up to about an hour, more if transfers lag. Check the lag time before relying on it. On resync, the changes made on the destination since the break are discarded. After a real disaster, where those changes matter, you replicate them back in the reverse direction before returning users to the original site.
@@ track-netapp-move-a-lif-for-maintenance
== concepts
### Migration is for file protocols
NFS and SMB data LIFs can move to another port while clients keep the address; NFS clients usually ride through with a pause, while some SMB sessions reconnect. iSCSI and Fibre Channel LIFs do not migrate like this. SAN hosts rely on multipathing, so there you confirm that every host has a healthy second path before taking a port down.

The destination port must be in the same broadcast domain and VLAN as the home port, or the address moves to a network where clients cannot reach it. A link that shows up is not enough to prove that, which is why the mount test comes before the cable work. Afterwards check `is_home` is true for every LIF, not only the one you moved.
@@ track-netapp-lock-down-a-share
== concepts
### Two lists, and the order of changes
The share access list limits what can happen through this share name. The files underneath have their own NTFS or UNIX permissions, and a user needs both. Removing `Everyone` from the share does not fix permissive file permissions, which still apply to any other share or NFS export of the same data.

Grant the two groups before deleting `Everyone`, as the lab does, so legitimate users are never locked out. People already connected may hold the old access until they reconnect, and a user newly added to a group needs a new logon. Test with one account from each group and one outside both: payroll can write, an auditor can read and is refused a write, and the outsider is refused.
@@ track-netapp-recover-from-ransomware
== concepts
### Order matters more than speed
The right order of restoring and recording the verdict depends on the ONTAP release. What `clear-suspect` does to the protective snapshots differs between versions and between a true and a false positive, and NetApp's guidance for newer releases (9.16.1 and later) is to clear the suspect event before restoring, the reverse of this exercise. Read the recovery procedure for your release before running either command. Copy the volume with a clone first if the security team wants the encrypted files for analysis.

The protective snapshot is taken when the behaviour is detected, so some files may already be encrypted in it. Inspect it, and fall back to an earlier scheduled snapshot if needed, accepting more lost work. Detection is not prevention, and depending on the ONTAP release the feature may need a learning period before it is switched to active mode, so enable it on the neighbouring volume knowing when it becomes effective. Keep a locked or offline copy that an administrator's stolen credentials cannot delete.
@@ track-dellemc-grow-a-servers-storage
== concepts
### The server's side of the change
A rescan makes Linux notice the new size or device, but each layer above must be grown in turn: the multipath map, then any partition or LVM physical volume, then the logical volume and filesystem. `lsblk` after each step shows which layer is still the old size. XFS grows while mounted and cannot be shrunk.

Before expanding on a real array, check whether the volume is replicated, because remote replication can require both sides to be handled together. A thin 200 GB volume uses space only as data arrives, so the pool can run out later even though the request succeeded today. Record the new volume's identifier so it can be matched on the host by its unique ID, not by `/dev/sdX`.
@@ track-dellemc-limit-a-noisy-workload
== concepts
### What a limit does to the job being limited
A host I/O limit queues or delays operations above the ceiling. The reindex still runs, but longer, so work out whether it will still finish inside its window: the same number of operations at a lower rate takes proportionally more time. A job that now overlaps the morning peak has moved the problem rather than solved it.

Measure before choosing the number, and keep it above the 10000 IOPS the task requires. Latency has other causes too, such as path errors or a busy host, so confirm that the database improves when the reindex is throttled. A real limit can also be expressed in MB per second, which suits large sequential jobs better. Review or remove limits when the workload changes, since a forgotten ceiling looks like a slow array months later.

@@ track-dellemc-least-privilege-users
== concepts
### Monitoring accounts leak, so keep them harmless
A monitoring password sits in a tool's configuration, so assume it will eventually be copied. With the Monitor role the damage is limited to information, which still deserves protection. `StorageAdmin` in the same place could delete volumes.

Locking the contractor keeps the account and its history for the audit, where deletion would remove context. Before locking any account, check that no script or scheduled job signs in with it, and change shared passwords the person knew, since locking their own account does nothing about those. Real arrays also map roles to directory groups, which lets a leaver lose access when the directory account is disabled. Keep one tested emergency local administrator, stored securely, for the day the directory is unreachable. Review the refused-action log: a monitoring account attempting changes is worth investigating.
@@ track-dellemc-snapshot-lifetimes
== concepts
### A snapshot shares space until the data diverges
A new local snapshot costs little. Space is consumed as the source is overwritten, because the old versions must be kept for every snapshot that still refers to them. A busy database therefore makes even a short schedule expensive, and `manual_old` kept growing for as long as it existed. Watch pool usage, not only the number of copies.

Generations share one name and are renumbered as new ones arrive: generation 0 today is generation 1 after the next run. Read the list and creation times immediately before terminating or restoring, never from a note written yesterday. A lifetime is also a retention promise, so set it from how long it takes to notice a problem, not only from capacity. These snapshots live in the same array and do not replace backups.
@@ track-dellemc-srdf-split-for-testing
== concepts
### What you accept while the pair is split
During the split, the remote copy drifts further behind production with every write, and testers change it in their own direction. If the primary site is lost now, the best available copy is as old as the split and may contain test data. Before splitting, consider testing on a local snapshot of the remote side, where the array supports it, so replication keeps running.

The establish command discards everything written on R2 and resends what changed. Unmount the copy and stop the test hosts first; a filesystem whose blocks change underneath it will be corrupted or panic. Do not confuse establish with restore, which copies from R2 back to R1 and would put test data into production. Read the direction twice before confirming.
@@ track-dellemc-srdf-failover-drill
== concepts
### The array switches volumes, not applications
A failover makes R2 writable, but the hosts, clustering, DNS and application configuration at the recovery site decide whether anyone can work. A drill that only checks array state has proved the smallest part. Start the application on the recovery hosts, verify a known transaction, and time the whole thing against the recovery time objective.

Before failing over, stop the application and unmount the filesystems at the primary, then confirm the pair is consistent with nothing owed. Before failing back, stop the application at the recovery site too, so the last writes are included. After an unplanned failover with an asynchronous link, some recent transactions may be missing; say how many minutes of loss the design allows, and check it against what the business expects.
@@ track-dellemc-decommission-a-server
== concepts
### Start on the host, before the array
Removing the mapping while the operating system still has the device in use leaves hung input/output and stale paths. If `legacy01` still runs, unmount the filesystems, remove the multipath map and devices, then change the array. Shut it down if it is being scrapped.

Identify volume 0007 by its unique ID on both sides, and check that no other storage group contains it, since shared or cluster volumes can belong to several. Look for replication on it as well, which must be removed deliberately on both arrays. A snapshot named `final` deserves a question before you terminate it: it may be the copy the owner expects you to keep. Take a backup with an agreed retention first, because the volume's data cannot be recovered after deletion.
@@ track-commvault-first-backup-and-restore
== concepts
### What the incremental depends on
The incremental point is not usable alone: restoring it reads the full backup and the changes since. If the full is damaged or aged off, the incrementals based on it are worth little, which is why retention works on whole cycles. New fulls, or synthetic fulls assembled from existing data, keep the chain short and restores quick.

"Completed" means the job ran, not that the data is what you need. Check the size and file count against expectations, since a subclient pointing at the wrong folder succeeds perfectly. Restore to another location, open some files and compare them. For databases and mail systems, a file copy of running data may not be consistent; those need the application-aware agent. Record how long the restore took, because that is the number people ask for during an outage.
@@ track-commvault-schedule-a-new-server
== concepts
### A schedule is only the trigger
`0 1 * * *` means minute 0 of hour 1, every day of every month. Check which time zone the scheduler uses before promising an owner that backups run outside business hours, and spread start times so that every client does not hit the library at 01:00.

The task uses a Full every night, which is simple and costly. As data grows, the job may no longer finish within its window, and the usual answer is a weekly full or synthetic full with daily incrementals. Retention in the policy decides how many of those points survive. After the first run, check the next morning that the scheduled job really started on its own; a manual run proves the client works, not the schedule. Alert on "no successful backup in 24 hours", which catches disabled schedules as well as failures.
@@ track-commvault-backup-waiting-for-space
== concepts
### Waiting is a failure that has not been counted yet
The job holds its place and resumes when space appears, so dashboards that count only failures show nothing wrong. Alert on jobs waiting longer than a set time, and on library free space approaching the reserve, early enough to order capacity.

Deleting old backup data may not free space immediately. Aged data is removed by data aging and, with deduplication, blocks are pruned only when no job still references them. Deleting files by hand from the mount path can destroy every backup that shares those blocks. Before shortening retention to make room, confirm it against legal and business requirements. After the job completes, check whether other jobs that were waiting also finished and whether any missed their window and need to be run again.
@@ track-commvault-restore-an-older-version
== concepts
### Bounding the damage before picking a point
"The bad change was two days ago" is a claim worth checking. Silent corruption is often noticed late, so restore the candidate elsewhere and inspect it before declaring it clean. If it is not, step back again; this only works if retention reaches far enough.

Going back three days also loses the good work done since. Often the right repair is to recover just the damaged tables or files from the old point and merge them into the live system, which is why restoring out of place is the safer default. The test server must be able to read the data: same operating system family and application version. Treat it as holding production data, with the same access control, and remove the copy when you are finished.
@@ track-commvault-restore-from-the-second-copy
== concepts
### An extra copy is current only up to the last run
An auxiliary copy moves backups that already exist, on its own schedule. Points created since the last run are only on the primary, so losing the library now loses them. Monitor the backlog and know how old the newest copied point is.

Restoring from cloud storage differs from restoring from a local disk library. It is limited by download bandwidth, may incur retrieval or egress charges, and archive tiers need data to be recalled before it can be read. Time a restore of a realistic size. Also ask what else is needed if the whole site is gone: the backup server's own database, encryption keys and credentials for the bucket. A second copy that only the lost site can unlock does not help. Object lock or immutability protects it against deletion by an attacker.
@@ track-commvault-mediaagent-outage
== concepts
### What failover needs to work
The second MediaAgent must be able to reach the same data: with a disk library that means the mount path is shared or otherwise accessible to it, with permissions and network routes in place. It also needs enough capacity to carry both loads inside the backup window. Deduplication adds a dependency, since the database that indexes the blocks has to be available too.

Enabling failover during the incident gets jobs moving, but restarting MA-01's services does not explain why they stopped. Read its logs, check disk space and recent updates, and confirm it stays up. Then stop its services deliberately on a quiet day and watch a backup and a restore go through MA-02. Restores need a path as much as backups do.
@@ track-commvault-backup-before-a-change
== concepts
### Define the rollback, not just the backup
Two application servers that depend on each other should be backed up as close together as possible, with writes stopped if the data must match. Restoring one to 21:00 and the other to 22:00 can leave references that point at nothing. Databases behind them need their own consistent backup.

A restore into `/tmp/restore-test` shows the data can be read. It does not show that a whole server can be rebuilt, which also involves packages, configuration, permissions and service accounts. For an upgrade, a virtual machine snapshot may be the faster way back, with the backup as the second line. Write down the decision point, who calls it and how long the restore takes, so the change window includes time to roll back. Clean up the test copy afterwards.
@@ track-commvault-rebuild-a-dead-server
== concepts
### Data back is not service back
A restore returns the files you selected. The mail service also needs its software at a compatible version, its configuration, user accounts, certificates and DNS or MX records pointing at `mail02`. If only `/var/mail` was protected on the old server, the rest must be rebuilt by hand; this is the moment to widen the subclient content for the new one.

Restoring as another client also means checking ownership: files are recorded with numeric user IDs, which may belong to different accounts on a fresh install. Verify with a test user before opening the service. Say clearly which mail is missing, namely what arrived after the single recovery point. Some may still be queued at sending servers and will be delivered once the new one accepts it.
@@ track-nmap-choose-the-ports
== concepts
### The default list is chosen by popularity
The 1000 ports of a default scan are those most often found open, not ports 1 to 1000. Port 31337 sitting outside a quick scan is therefore unsurprising. `-p-` probes all 65535 TCP ports and is the honest choice when the question is "what is listening on this host", at the price of time, especially where a firewall silently drops probes.

Say which ports were scanned in every report, so "nothing found" has a defined meaning. All of this is still TCP; UDP needs its own scan. On a machine you administer, `ss -tulnp` answers the same question from inside, naming the process, and a difference between the two views tells you what the firewall is doing. Scan only hosts you are authorised to test.
@@ track-nmap-version-detection-disguise
== concepts
### What version detection really knows
`-sV` sends probes and compares the answers with a database of signatures. It is far better than guessing from the number, but the program chooses what it says. A banner can be edited, and Linux distributions often fix vulnerabilities without changing the upstream version number. So a version string starts an investigation; the package list on the host settles whether a flaw is patched.

Probing also touches the application: fragile devices can log errors or misbehave when sent unexpected data, so agree the scan first. `tcpwrapped` in the result means the connection was closed before any service data appeared, often by an access control list. An SSH server on port 80 is a finding even when it is fully patched, because it sidesteps the intent of the firewall rule.
@@ track-nmap-save-and-search-results
== concepts
### Keep a format you can still use next year
`-oG` is convenient for `grep`, and Nmap documents it as deprecated because it cannot hold everything, such as script output. `-oA sweep` writes the normal, grepable and XML files in one run: read the first, search the second and feed the third to other tools. A saved XML or normal file also records the command line and time.

Search carefully. `grep 3389/open` also matches `open|filtered` entries, and a port number without its state matches closed ports too. Compare against an earlier saved scan with `ndiff` on the XML files to see what appeared since last month, which is usually more interesting than the full list. Put the date in file names so one audit does not overwrite another.
@@ track-nmap-udp-services
== concepts
### Which script proves what
`snmp-info` sends an SNMPv3 request and reports the agent's engine details, such as vendor enterprise and uptime counters. That shows SNMP is there and leaks identification, but it does not by itself prove that the community `public` is accepted. To test that, on a device you are authorised to probe, `snmp-sysdescr` requests the system description with a community string, `public` unless told otherwise.

UDP results need care. A closed port normally returns an ICMP "port unreachable", and many systems rate limit those messages, which is why large UDP scans crawl. Silence gives `open|filtered`. Version detection helps because it sends protocol-specific payloads that a real service answers. Power supply and management cards are often old, so keep the scan narrow and gentle.
@@ track-nmap-hosts-that-ignore-ping
== concepts
### What discovery sends
From a privileged account on another network, `-sn` sends more than a ping: an ICMP echo and timestamp request plus TCP probes to ports 443 and 80. All can be dropped by a strict firewall while port 8443 stays open. On the same local network Nmap uses ARP instead, which a host cannot ignore and still communicate, so this problem mostly appears across routers.

`-PS8443` counts any TCP reply as proof of life, a reset included. `-Pn` assumes every target is up, which is fine for one known server and very slow over a large range of empty addresses. `--reason` shows the evidence behind each state. An inventory built only from ping sweeps will miss hosts like this, so compare it with DHCP leases, DNS and switch tables.
@@ track-nmap-scan-from-a-target-list
== concepts
### The preview is quiet, not invisible
`-sL` sends nothing to the targets, but it does look up their names in reverse DNS, so the DNS server sees the queries; add `-n` to suppress that. Use the resolved names as a second check: an address that resolves to something called infusion-pump or plc deserves a question even if it is not on the exclusion list.

An exclusion by address protects only that address. Devices that move by DHCP, or have a second interface, need every address listed, so confirm the list is current with its owner. Keep the port list, timing and source host exactly as approved, and save the two input files with the output. If anything looks wrong during the run, stop first and investigate afterwards.
@@ track-nmap-remote-access-hardening-review
== concepts
### Fix it where the setting is really decided
The script lists what the server offers, and the server and client then agree one choice from each list, so any weak entry remains available to a client that asks. On RHEL and its relatives the offered algorithms come from the system crypto policy, so editing `sshd_config` alone may not take effect; `sshd -T` prints what the daemon will actually use. Keep a working session open while restarting SSH.

For SMB, "enabled" only means the server will sign if the client asks. Protection against tampering needs "required", usually set by group policy on Windows. Check older devices first, such as scanners that copy files to the share. Rescan from the same place and attach both outputs, before and after, to the finding.
@@ track-wireshark-who-is-talking
== concepts
### Where the capture was taken limits the answer
A capture on a laptop sees that laptop's traffic and broadcasts, not the whole network. To find who is filling a link, capture at the link: a mirror port on the switch or a tap, or use flow records from the router. A mirror port that is oversubscribed drops packets, so totals can be low.

Check the time span as well as the bytes. A large total over an hour may be harmless while a smaller burst over two seconds saturates the link; the Conversations window shows duration and bits per second, and I/O graphs show when it happened. Captures contain real data and sometimes credentials, so collect only what you need, store it restricted and delete it when the question is answered.
@@ track-wireshark-connection-outcomes
== concepts
### A reset does not always come from the server
A reset means something answered. Usually it is the server with nothing listening on that port, but a firewall configured to reject can send one on the server's behalf. Comparing the TTL of the reset with that of other packets from the server, or capturing on the server too, shows who really sent it. A rejection can also arrive as an ICMP unreachable message, which a TCP-only filter hides.

For silence, repeated SYNs with growing gaps are the client's retransmissions. A client-side capture cannot tell whether the SYN was lost on the way or the SYN-ACK on the way back. Capture at the server: if the SYN arrives and an answer leaves, look at the return path.

@@ track-wireshark-find-retransmissions
== concepts
### Where you capture changes what loss looks like
A retransmission says that data had to be sent again, not where the first copy disappeared. In a capture taken at the client during a download, a segment lost upstream never appears: you see a gap, flagged as a previous segment not captured, then duplicate ACKs and the resend. At the sender's side both copies are visible. Capturing at both ends and comparing locates the loss.

Judge the count against the total. A handful of repeats in a large transfer is ordinary TCP behaviour, since it probes for the available bandwidth; a high percentage on one path is the finding. Also rule out the capture itself: a busy capture host or an oversubscribed mirror port drops packets and creates gaps that never happened. Then check interface error and drop counters along the suspect path.
@@ track-wireshark-follow-a-server-error
== concepts
### When you cannot read the body
On a real service the traffic is usually HTTPS, and Follow TCP Stream shows only ciphertext. Reading it needs session secrets from a client you control, for example through the `SSLKEYLOGFILE` variable that many clients support, or a capture behind the point where TLS is terminated. Often the faster source is the server's log at the timestamp of the failed request.

Also check who produced the 500. A proxy or load balancer can generate errors of its own, so look at response headers and compare with the application log. The missing `DB_HOST` setting points at deployment configuration: verify the running process's environment, since a variable set in your shell is not necessarily visible to the service. A followed stream can contain tokens and personal data, so trim what you paste into a ticket.
@@ track-wireshark-slow-server-or-network
== concepts
### Check what the subtraction assumes
The handshake shows the round trip at the start of the connection. A path that becomes congested later, or loses packets during the response, adds delay that this figure does not contain, so look for retransmissions and zero windows in the same stream before blaming the server.

`http.time` runs from the request to the response Wireshark pairs with it. For a large response, also check how long the body takes to finish arriving, since a quick first byte can be followed by a slow transfer. The capture location matters: taken near the client, the SYN to SYN-ACK delay is the network round trip; taken at the server, it is nearly zero and the following ACK shows the distance. One slow request is an example, so compare several before calling the service slow.
@@ track-wireshark-receiver-window-closed
== concepts
### Why the sender waits, and what it sends meanwhile
While the window is zero the sender may not transmit new data. It sends small window probes now and then, so that a lost window update cannot freeze the connection for ever. The connection is healthy in TCP terms: nothing is lost, it is simply paused.

The cause is on the receiving host, where the application is not reading fast enough: slow disk writes, a virus scanner inspecting each file, a process short of CPU, or an intentional rate limit. Correlate the stall's timestamps with disk latency and process activity on that host. A larger receive buffer only delays the zero window if the program is slower than the sender over the whole transfer. Note also Wireshark's "window full" flag, which marks the sender having filled the space advertised.
@@ track-wireshark-rogue-dhcp-server
== concepts
### From a MAC address to a socket on the wall
The switch's MAC address table says on which port `00:50:56:28:07:42` was learned; follow that through uplinks until you reach an access port. The first three octets identify the vendor, here VMware, which suggests a virtual machine on some host, so the search may end at a hypervisor and not at a box under a desk. Addresses can be changed, so treat that as a clue.

Offers may be relayed or forged, so compare the Ethernet source with the DHCP server identifier in the same packet. DHCP snooping must be enabled for the VLAN, with only the uplinks towards the approved server trusted, or legitimate offers are dropped as well. Clients keep a bad lease until renewal, so renew affected machines and check their gateway and DNS afterwards.
@@ track-wireshark-tls-version-rejected
== concepts
### Reading the offered version correctly
A Client Hello carries a version field and, in newer clients, a `supported_versions` extension. TLS 1.3 clients put 0x0303, which means 1.2, in the old field and list 1.3 in the extension. So check the extension before concluding that a client cannot do better. This till's field shows 1.0 and the server refuses it.

The fix may be in software, not hardware: the operating system or a library may support TLS 1.2 but have it disabled, or the application may pin an old protocol. After the change, capture again and confirm a Server Hello followed by a completed handshake, then run a real payment test, because a matching version does not guarantee a shared cipher suite or a trusted certificate chain.
@@ track-azure-resize-and-start
== concepts
### Stopped, deallocated and the sizes on offer
Azure distinguishes a VM stopped from inside the guest, which keeps its allocation and is still billed for compute, from a deallocated one. Deallocating also matters for resizing: if the wanted size is not available on the hardware currently holding the VM, the resize needs it deallocated first. `az vm list-vm-resize-options` shows what is offered. A dynamic public address can change after deallocation.

`Standard_B2ms` is a burstable size: it earns credits while idle and spends them under load. A report job that runs hot for hours can use them up and slow to the baseline, which looks like a broken server. Check the credit metric, or choose a general purpose size for steady load. After starting, confirm that the application came up, not only the machine.
@@ track-azure-data-disk-swap
== concepts
### The copy happens inside the guest
The lab swaps disks in Azure, but the data does not move by itself. On a real server, attach the new disk, identify it by its LUN under `/dev/disk/azure` rather than by `/dev/sdX`, create a filesystem, stop the database, copy with ownership preserved, mount the new disk at the old path and start the database. Verify the data before detaching the old disk, and unmount it first.

Put the mount in `/etc/fstab` by UUID, with `nofail`, so a missing disk does not stop the boot. Premium disks require a VM size that supports premium storage. Growing the existing disk and its filesystem is often a simpler alternative than replacing it, so check whether your disk and VM allow that before planning a copy. Take a snapshot before either route.
@@ track-azure-rule-priority
== concepts
### The rules below your own
Every network security group also has default rules with very high priority numbers: they allow traffic within the virtual network and from the Azure load balancer and deny other inbound traffic. That final deny is why a port with no rule of yours stays closed. A subnet and a network card can each have a group, and inbound traffic must be allowed by both, so a correct rule in one can still be overruled by the other. The effective security rules view shows the combined result.

The probe source depends on what is probing. Azure Load Balancer probes come from the platform address covered by the `AzureLoadBalancer` service tag, while other checkers come from their own subnet, as here. Existing connections may continue after a rule change, so test with a new one.
@@ track-azure-least-privilege
== concepts
### See every grant before you cut
On a real subscription, `az role assignment list` shows subscription-level assignments by default; add `--all` to include those on resource groups and resources, or your check after narrowing will seem to show the new grants missing. Assignments can also be inherited from a management group, or held through a group the user belongs to, and those survive deleting the direct one.

Changes are not instant: Azure documents that role assignment changes can take up to about ten minutes to take effect. Test the pipeline with a real deployment to `rg-app` and watch for steps that need something outside it, such as reading a shared network or registry. Grant that specific role on that one resource rather than restoring Contributor on the subscription.
@@ track-azure-vault-rotation
== concepts
### A new secret value is half a rotation
Setting `payment-api-key` in the vault does not tell the payment provider anything. The new key has to be issued by the provider and active there before the application reads it, and the old one revoked only after every instance has switched. Providers that allow two active keys make this free of downtime.

Passing a value on the command line leaves it in shell history; use `--file` for real secrets. Check how the application refers to the secret: a reference that includes a version stays on the old value until edited, and many applications cache values until restart. For the certificate, verify after import which certificate the site is actually serving, with its expiry date, from a client's side. A protected PFX also needs its password at import.
@@ track-azure-retire-server
== concepts
### The network interface is a leftover too
Deleting a VM in Azure removes the machine; unless delete options were set at creation, its disks, network interface and public address remain. A public address still attached to a leftover interface cannot be deleted, so on a real subscription remove or detach the interface first. Also remove DNS records pointing at the old address, because a released address can later be assigned to someone else.

Snapshot with the VM stopped, or the copy is only crash consistent, and include data disks, not just the OS disk. A lock exists because somebody was worried: ask who set it, and why, before removing it. Turn off monitoring and backup jobs for the server so they do not raise alerts for a machine that is meant to be gone.
@@ track-azure-cost-cleanup
== concepts
### Deallocation is not free of charge
A deallocated VM stops the compute charge, but its disks are still billed at their provisioned size, and so are many public addresses and every snapshot. Deleting a large disk after snapshotting it saves money because snapshot storage is cheaper, not because the data costs nothing. Give the snapshot an owner and a removal date.

"Unattached" does not always mean unused: a disk may be detached temporarily during maintenance or held for a restore. Check its tags and recent activity and ask. Test restoring a disk from the snapshot before relying on it. Then prevent the next pile with an owner tag required by policy and an automatic shutdown schedule on test machines.
@@ track-gcp-first-instance
== concepts
### What the short command decides for you
`instances create` with only a zone and machine type takes defaults for everything else: a boot disk from a default image, the `default` network, an ephemeral external address and the project's default service account. In a real project, state the network and subnet, consider `--no-address` for a cache that needs no internet exposure, and attach a service account with only what it needs.

Stopping releases the compute charge and, normally, the ephemeral external address, so the next start can give a different one. The disk and any reserved static address continue to be billed. Network tags deserve care: they select which firewall rules apply, so anyone who can edit tags can change what reaches the machine.
@@ track-gcp-bucket-housekeeping
== concepts
### gsutil, and what deletion really does
The lesson uses `gsutil`; Google now recommends `gcloud storage`, which has matching commands such as `gcloud storage ls` and `gcloud storage rm`. Learn to read both, as existing scripts are full of the older tool.

Whether a deleted object can be recovered depends on the bucket's soft delete policy and object versioning. New buckets commonly have soft delete with a seven day retention, during which deleted data is still stored and billed, but check the bucket rather than assuming. Before a recursive delete, list with `-r` to see everything underneath, and check access logs or ask the owner. A deleted bucket's name can be claimed by another project, so look for applications that still write to it.
@@ track-gcp-resize-instance
== concepts
### Plan the stop, and name the disk
Stopping `etl01` kills whatever it is running, and the ephemeral external address may change on restart. If the new machine type is unavailable in the zone at that moment, the start can fail, so keep the old type noted for going back.

The attached disk appears in the guest as a blank device. Attach it with `--device-name=etl-scratch` to get a predictable path under `/dev/disk/by-id/`, then format it once, mount it and add it to `/etc/fstab` with `nofail`. A disk attached this way is not automatically deleted with the instance, which protects data and also leaves leftovers. Check inside the guest that 4 vCPUs and 16 GB are visible and that the job's worker settings use them.
@@ track-gcp-firewall-priority
== concepts
### The whole order of precedence
VPC firewall priorities run from 0 to 65535, with 1000 as the default, and at equal priority a deny beats an allow. Below all your rules an implied rule denies ingress, so removing the leftover deny is not what opens 443; the existing allow does. Hierarchical and network firewall policies at organisation or project level can apply before or alongside these rules.

The two source ranges cover the health checks of many Google load balancers, not every type, so check the page for the kind you run. Without a target tag, a rule applies to every instance in the network. Test with a new connection from outside and watch the backend report healthy; rule logging can show which rule matched.
@@ track-gcp-least-privilege
== concepts
### The project policy is not the whole story
Roles are also inherited from the folder and organisation, and can be granted directly on a bucket or other resource. Removing `roles/editor` at the project leaves those in place. Google Groups add another layer.

`storage.objectViewer` granted on the project lets the reporter read objects in every bucket there. If it needs one bucket, bind the role on that bucket instead. Before removing editor, use the role recommender or audit logs to see what the account actually did, including rare monthly tasks. Add the narrow role, remove the broad one, then run the report, allowing a few minutes for the change to spread. Downloaded service account keys keep working, so review and remove unneeded ones.
@@ track-gcp-bucket-lockdown
== concepts
### What is closed, and what is still open
Public access prevention blocks grants to `allUsers` and `allAuthenticatedUsers`, the latter meaning anyone with any Google account. It does not revoke signed URLs, which carry their own authority until they expire, nor does it limit what a wide project role already allows. Review those separately.

Uniform bucket-level access turns off per-object ACLs, so check that no application relied on one. Invoices that were public may already have been copied or indexed; closing the bucket does not undo that. Check access logs if they were enabled, and involve whoever handles data incidents. Verify from an unauthenticated client that the object URL is now refused, remembering that a cached copy can be served for a while.
@@ track-gcp-retire-server
== concepts
### List what points at it
Disks are only part of what an instance leaves behind. A reserved static address stays and is billed until released. DNS records, firewall rules for its tag, instance groups, monitoring checks, snapshot schedules and its service account can all outlive it, and a role still granted to that account is an unused way in.

Snapshot with the instance stopped if the data must be consistent, since a snapshot of a busy disk resembles a power cut. Confirm the snapshot's status is ready, and ideally create a disk from it, before deleting the original. Stop the server for an agreed quiet period first: if someone complains, starting it again is far easier than rebuilding it.
@@ track-gcp-cost-cleanup
== concepts
### Deleting the front end is not deleting the load balancer
A forwarding rule is one piece. The target proxy, URL map, backend service, health check and any reserved address may remain, and a reserved but unused address still costs money. List those too and remove them in dependency order. A forwarding rule that looks like a demo may carry a real DNS name, so check its traffic metrics first.

Stopped development instances keep their disks and bills for them. An instance schedule can stop them each evening so the saving does not depend on memory. Snapshot storage is cheaper than a provisioned disk, but it grows with every forgotten archive: label `etl-2025-archive` with an owner and a removal date, and confirm it is ready before deleting the disk.

@@ track-shell-variables-and-quoting
== concepts
### Where quoting is still easy to get wrong
An unquoted `$file` is split on spaces, tabs and newlines, and each piece is then expanded as a filename pattern, so a value containing `*` can turn into a list of files. Quoting stops both. A file name that begins with a dash is a separate problem that quotes do not solve: write `cp -- "$file" /srv/archive/` so that it is not read as an option. In bash, keep a list of arguments in an array and expand it as `"${files[@]}"`.
@@ track-shell-summarise-many-logs
== concepts
### The empty cases that bite in real log directories
If no file matches, the pattern stays as the literal text `*.log`; `shopt -s nullglob` makes the loop run zero times. `grep -c` prints 0 for a file with no matches but exits with status 1, which stops a script running under `set -e` even though nothing is wrong. Real directories also hold rotated and compressed logs that `*.log` does not match, so say which period the report covers, or counts from two days will look comparable when they are not.
@@ track-shell-functions-and-return-codes
== concepts
### Limits of using the status as a counter
An exit status is a number from 0 to 255 and larger values wrap round, so a script that exits with exactly 256 failures reports success. For a gate, print the count and `exit 1` when it is above zero. Declare variables inside functions with `local` so they do not overwrite the caller's. Under `set -e`, prefer `missing=$((missing+1))` over `((missing++))`, because the latter returns a failure status when the old value is zero and can end the script.
@@ track-shell-dry-run-before-delete
== concepts
### Make the preview and the deletion use the same list
Between the plan and `--delete`, files can appear or change, so compare the two reports instead of assuming they match. Guard the directory variable with `"${dir:?}"`, which aborts when it is empty rather than expanding `"$dir"/*.tmp` to the root directory. Reject unknown arguments, so that a mistyped `--delte` produces an error and not a silent dry run that someone records as done. Use `rm --` and keep the quotes, and have scheduled cleanups log what they removed.
@@ track-shell-backup-with-rotation
== concepts
### What the verification does not prove
`tar -tzf` shows that the archive can be read through, not that it holds the right files or that they were consistent when copied. Files changing during the run make GNU tar report a warning with exit status 1, so decide explicitly what your script does with that. Write to a temporary name and rename only after verification, so a failed run cannot sit among the good copies and push one out. Lock the script against overlapping runs, for example with `flock`.
