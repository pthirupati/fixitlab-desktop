"""Synthetic interview-answer evaluation corpus (Linux, Kubernetes, Docker)."""

ITEMS = [
    # ------------------------------------------------------------------ LINUX
    {
        "id": "linux-oom-killer",
        "technology": "Linux",
        "topic": "linux",
        "round_type": "technical",
        "question": "A production Linux server's main database process keeps vanishing at random times. You suspect the kernel killed it for memory. How do you confirm and prevent it?",
        "expert": (
            "First I would prove it was the kernel and not a crash. I grep the kernel ring buffer or the journal, "
            "dmesg -T or journalctl -k, for 'Out of memory: Killed process'. That entry prints the victim, its "
            "resident size and the oom_score it earned. The killer picks whoever has the highest badness score, "
            "which mostly tracks memory use, so a big database is the obvious target. To fix it I look at who is "
            "really eating RAM with ps or smem, add capacity or cap the noisy neighbours with cgroup memory limits, "
            "and shield the database by lowering its oom_score_adj, for example -900 in the systemd unit. I'd also "
            "check swap and vm.overcommit_memory, then watch free -m and the kernel log under load to confirm no "
            "more kills."
        ),
        "expert_terse": (
            "Check dmesg or journalctl -k for the 'Killed process' line. Find the real memory hog, limit it with a cgroup, "
            "give the DB a negative oom_score_adj via systemd, add RAM or swap, then monitor."
        ),
        "expert_nonnative": (
            "I will first check the kernel log with dmesg or journalctl -k and search the message 'Out of memory, killed process'. "
            "If it is there, then the kernel OOM killer stop our database because memory is finished. Then I find which process use "
            "too much memory, with top or ps sorted by RSS. For prevention I add more memory, set memory limit by cgroup for other "
            "services, and put oom_score_adj negative for the database so it is protected. After this I watch the free memory again."
        ),
        "expert_typos": (
            "first check dmesg -T or journalctl -k for 'out of memry: killed process', thats the oom killer not a crash. "
            "then find whos eating ram with ps --sort=-rss, set a cgroup limt on the noisy stuff and put oom_score_adj "
            "to -900 on the db unit. maybe add swap or more ram adn keep an eye on free -m"
        ),
        "expert_cmd": (
            "dmesg -T | grep -i 'killed process'\n"
            "journalctl -k | grep -i oom\n"
            "ps aux --sort=-rss | head\n"
            "systemctl edit mydb  # [Service] OOMScoreAdjust=-900 MemoryMax=...\n"
            "sysctl vm.overcommit_memory; free -m"
        ),
        "good": (
            "I would check dmesg or the system journal for an out of memory message, which shows the kernel OOM killer ended the "
            "database. Then I'd find which processes use the most memory, add more RAM or swap, and lower the database's oom "
            "score so it is killed last. Afterwards I'd monitor memory usage to make sure it stays stable."
        ),
        "mediocre": (
            "I would look at the logs to see if the system ran out of memory and then add more RAM or reduce the memory the "
            "applications are using so the database is not killed."
        ),
        "weak": "Probably just restart the database whenever it dies and maybe reboot the server at night so it starts clean.",
        "wrong": (
            "That is a classic sign of disk inode exhaustion. The kernel's file system watchdog terminates processes when inodes run "
            "out, so I would run fsck on the data partition and increase the swappiness to zero to stop the watchdog killing the database."
        ),
        "offtopic": (
            "Honestly the best part of my week is the Friday team lunch. We usually go to the noodle place around the corner, "
            "and then I spend the weekend hiking with my dog. I really value a relaxed office where everyone gets along."
        ),
        "stuffing": (
            "dmesg journalctl oom-killer oom_score_adj oom_score cgroup memory.max swap overcommit_memory free vmstat rss smem "
            "top ps oom oom_score_adj cgroup swap dmesg"
        ),
        "filler": (
            "With Linux I would carefully analyse the situation, collaborate closely with the team and follow industry best practices. "
            "My priority is to deliver a robust, scalable and maintainable solution, communicate clearly with stakeholders, and "
            "continuously improve our Linux environment over time."
        ),
    },
    {
        "id": "linux-inode-exhaustion",
        "technology": "Linux",
        "topic": "linux",
        "round_type": "technical",
        "question": "Writes fail with 'No space left on device' on a Linux box, yet df -h shows plenty of free gigabytes. What do you check and how do you fix it?",
        "expert": (
            "That mismatch screams inode exhaustion. A filesystem like ext4 has a fixed number of inodes, one per file, and "
            "millions of tiny files, think session files or mail queue entries, can use them all while blocks stay free. I run df -i "
            "and see IUse% at 100. Then I hunt the directory with the huge file count, something like "
            "for d in /var/*; do echo $d $(find $d -xdev | wc -l); done, or du --inodes. I delete or archive the junk, "
            "using find with -delete rather than rm * because the glob will overflow. For the long term I fix the app that "
            "creates the files, add a cleanup cron or tmpfiles rule, or rebuild the filesystem with more inodes, or use XFS "
            "which allocates dynamically. Verify with df -i again."
        ),
        "expert_terse": (
            "Inode exhaustion. df -i confirms it, find the directory with millions of small files, purge it with find -delete, "
            "then add cleanup or reformat with more inodes or XFS."
        ),
        "expert_nonnative": (
            "This is probably the inodes are finished, not the disk blocks. I run df -i to see the inode usage, and if it is 100 percent "
            "I know. After that I search which folder have too many small files using find and count. I remove the old files with "
            "find -delete because rm star can fail with too many arguments. Later I fix the application and make a cleanup job, "
            "or create the filesystem with more inodes."
        ),
        "expert_typos": (
            "sounds like inode exhaustion not real space. run df -i, if iuse is 100% thats it. find the dir with tons of tiny files "
            "(sessions? mailq?), clear them with find -delete cuz rm * wil choke, then add a cleanup cron or move to xfs"
        ),
        "expert_cmd": (
            "df -h; df -i\n"
            "du --inodes -x / 2>/dev/null | sort -n | tail\n"
            "find /var/spool/foo -type f -mtime +7 -delete\n"
            "df -i"
        ),
        "good": (
            "I would suspect the filesystem ran out of inodes rather than blocks, so I run df -i to check inode usage. If it is full, "
            "I find the directory containing a huge number of small files and delete the old ones, then add a cleanup job so it "
            "does not happen again."
        ),
        "mediocre": (
            "It could be that the filesystem has run out of something other than space, so I would check the filesystem details "
            "and clean up old files that are not needed."
        ),
        "weak": "The df command must be wrong so I would just reboot the server and see if the error goes away.",
        "wrong": (
            "That means the swap partition is full. When swap fills, ext4 refuses writes even if df shows free space, so I would run swapoff "
            "and mkswap on the device again and then extend the logical volume with lvextend to give it more room."
        ),
        "offtopic": (
            "I think good engineering is really about trust between teammates. Last quarter we organised a board game night and it "
            "brought everybody closer. I am also planning a trip to the coast next month, so I'm excited."
        ),
        "stuffing": (
            "df -i inode IUse ext4 xfs find -delete du --inodes tmpfiles tune2fs mkfs.ext4 -N lsof rm sessions mailq inodes "
            "df find inode"
        ),
        "filler": (
            "When working with Linux I always take a structured approach: I assess the situation, work with colleagues and make "
            "sure we apply best practices. The aim is a reliable, scalable outcome that the whole organisation can trust "
            "and that supports our business goals."
        ),
    },
    {
        "id": "linux-deleted-open-file",
        "technology": "Linux",
        "topic": "linux",
        "round_type": "technical",
        "question": "Someone deleted a huge application log to free space, but df still reports the filesystem as 100% full. Why, and how do you reclaim the space?",
        "expert": (
            "On Linux, rm only removes the directory entry. If a process still has the file open, the inode and its data blocks "
            "stay allocated until the last file descriptor closes, so du won't show it but df will. I find the culprit with "
            "lsof +L1 or lsof | grep deleted, which lists open files with a link count of zero, along with the PID. "
            "The cleanest fix is to restart or reload the service so it reopens its log. If I can't restart, I truncate "
            "through the proc entry, for example : > /proc/PID/fd/N, which frees the blocks immediately. Longer term I set up "
            "logrotate with copytruncate or a postrotate signal. Then I recheck df -h to confirm the space came back."
        ),
        "expert_terse": (
            "A process still holds the deleted file open. lsof +L1 to find it, then restart the service or truncate /proc/PID/fd/N. "
            "Fix with proper logrotate afterwards, recheck df."
        ),
        "expert_nonnative": (
            "The file is deleted but one process is still keep it open, so the kernel cannot release the disk blocks. I use "
            "lsof with plus L1 to see deleted files that are still open and the PID. Then I restart the application so it close "
            "the file, or I can empty the file by writing to /proc/PID/fd and the number. After, I configure logrotate so this "
            "problem not come again, and I check df."
        ),
        "expert_typos": (
            "the file is deleted but a process still has it open so the blocks arent freed. lsof +L1 | grep deleted will show the pid. "
            "restart the svc or do : > /proc/<pid>/fd/<n> to truncate it. then fix logrotate (copytruncate) adn recheck df -h"
        ),
        "expert_cmd": (
            "lsof +L1\n"
            "lsof | grep '(deleted)'\n"
            ": > /proc/1234/fd/5\n"
            "systemctl restart myapp\n"
            "df -h"
        ),
        "good": (
            "Deleting the log only removes the name; a running process still has it open, so the space isn't freed. I'd use lsof to "
            "find the deleted file and its process, then restart the service or truncate the file descriptor, and confirm with df. "
            "I'd also configure log rotation."
        ),
        "mediocre": (
            "The space is probably still being held by the application that was writing to the log, so I would restart it and then "
            "check the disk usage again."
        ),
        "weak": "Maybe the disk just needs time to update. I would wait a while, or try deleting more files.",
        "wrong": (
            "That is because Linux moves deleted files into a hidden trash cache under /var/cache and only purges it on reboot. I would "
            "run sync and then clear the page cache with echo 3 > /proc/sys/vm/drop_caches, which empties the trash and frees the blocks."
        ),
        "offtopic": (
            "I really enjoy mentoring junior colleagues and celebrating small wins. On weekends I usually bake sourdough bread and "
            "catch up with friends, and I feel a positive team culture makes everybody more productive."
        ),
        "stuffing": (
            "lsof +L1 deleted inode file-descriptor /proc fd truncate logrotate copytruncate df du restart systemctl kill -HUP "
            "link-count lsof df logrotate"
        ),
        "filler": (
            "In a Linux environment I would first understand the business context, align with all stakeholders and then apply "
            "proven best practices. By staying proactive and collaborative we can deliver a scalable, resilient result "
            "that keeps our systems healthy."
        ),
    },
    {
        "id": "linux-load-iowait",
        "technology": "Linux",
        "topic": "linux",
        "round_type": "technical",
        "question": "A Linux server shows load average of 40 on 8 cores, yet CPU usage looks mostly idle and users report slowness. Walk me through your diagnosis.",
        "expert": (
            "Load average counts runnable tasks plus tasks in uninterruptible sleep, so a high load with idle CPU usually means "
            "processes are stuck waiting on I/O, often a slow disk or an unresponsive NFS mount. I begin with top or vmstat 1 and "
            "look at the wa column and the 'b' blocked count. Then iostat -x 1 shows per-device await and %util, so I can see whether a "
            "disk is saturated. ps -eo state,pid,wchan:20,cmd | awk '$1==\"D\"' lists the D-state tasks and what kernel function "
            "they sleep in, and iotop points at the heavy writer. If it's NFS I check mount health and server latency. Once I fix "
            "or throttle the culprit, say a runaway backup, I watch load fall back."
        ),
        "expert_terse": (
            "Load includes D-state tasks, so it's I/O wait. vmstat and iostat -x for await/util, ps for D processes, iotop for the culprit, "
            "check NFS or a failing disk, then throttle or fix it."
        ),
        "expert_nonnative": (
            "Load average is not only CPU, it also count process waiting for disk in D state. So I think the problem is I/O. "
            "I use vmstat and look the wa and b columns, then iostat -x to see await and util of the disks. I use iotop to find "
            "which process write too much, and I list the D state process with ps. Maybe the disk is slow or the NFS server not "
            "answer. After the fix I check the load again."
        ),
        "expert_typos": (
            "load includes procs in D state so idle cpu + high load = io wait prob. vmstat 1 (look at wa and b), iostat -x 1 for await and %util, "
            "iotop for the writer, ps for D state tasks. cehck nfs or a dying disk too. then throtle the culprit"
        ),
        "expert_cmd": (
            "uptime; vmstat 1 5\n"
            "iostat -x 1 5\n"
            "ps -eo state,pid,wchan:20,cmd | awk '$1==\"D\"'\n"
            "iotop -oPa\n"
            "mount | grep nfs; dmesg -T | tail"
        ),
        "good": (
            "High load with idle CPU suggests processes are waiting on disk or network storage. I'd run vmstat and iostat to look at I/O wait "
            "and device latency, and use iotop to find the process generating the I/O. Then I'd address the cause, like a slow disk or "
            "NFS problem, and watch the load drop."
        ),
        "mediocre": (
            "It is probably an I/O issue rather than CPU, so I would look at disk performance and see which processes are busy "
            "with the disk."
        ),
        "weak": "I would just add more CPU cores since the load number is so high compared with the cores.",
        "wrong": (
            "Load average that high with idle CPU means the scheduler is thrashing on context switches caused by too many network "
            "interfaces. I would disable hyperthreading and raise the nice value of every process to lower the load figure."
        ),
        "offtopic": (
            "What motivates me is being part of a friendly group where we laugh a lot. Last weekend I went to my cousin's wedding "
            "and we danced all night, so now I am a bit tired, but it was wonderful."
        ),
        "stuffing": (
            "uptime load vmstat iostat await %util iotop D-state uninterruptible iowait nfs top ps wchan blocked disk dmesg "
            "iostat vmstat iowait"
        ),
        "filler": (
            "Regarding Linux performance, I would methodically evaluate the situation, engage the right people and rely on best "
            "practices. My goal would be to ensure a robust and scalable platform while communicating transparently, learning "
            "from each incident and constantly improving."
        ),
    },
    {
        "id": "linux-file-permissions",
        "technology": "Linux",
        "topic": "linux",
        "round_type": "technical",
        "question": "A shared project directory must let everyone in the 'devs' group create files that other group members can edit. How do you configure permissions on it?",
        "expert": (
            "I would give the directory to the group, chgrp devs /srv/project, then grant the group read, write and execute with "
            "chmod 770 or 2770. The key piece is the setgid bit on the directory, chmod g+s, because then every new file inherits "
            "the devs group instead of the creator's primary group. New files are still created with the creator's umask, so "
            "I'd set umask 002 for those users, or use default ACLs with setfacl -d -m g:devs:rwx so the group always gets write "
            "access. To verify, I create a file as one user, check ls -l shows group devs with rw, and confirm another member "
            "can modify it."
        ),
        "expert_terse": (
            "chgrp devs, chmod 2770 for setgid so files inherit the group, umask 002 or a default ACL for group write, then test with two users."
        ),
        "expert_nonnative": (
            "I change the group of the folder to devs with chgrp and give permission rwx to group using chmod 770. Then I put the setgid "
            "bit with chmod g+s so new files get the same group. Also the umask must be 002 or I use default ACL by setfacl, "
            "so other members can edit. In the end I test it, I make a file with one user and edit with other user."
        ),
        "expert_typos": (
            "chgrp devs /srv/project then chmod 2770 so setgid is on and new files keep the devs group. need umask 002 or a defualt acl "
            "(setfacl -d -m g:devs:rwx) otherwise the files arent group writable. test it with two usrs"
        ),
        "expert_cmd": (
            "chgrp devs /srv/project\n"
            "chmod 2770 /srv/project\n"
            "setfacl -d -m g:devs:rwx /srv/project\n"
            "umask 002\n"
            "ls -ld /srv/project"
        ),
        "good": (
            "I would change the directory's group to devs and give the group read, write and execute with chmod. I'd also set the setgid "
            "bit so new files inherit the group, and make sure the umask allows group write. Then I'd test with two users."
        ),
        "mediocre": (
            "I would set the group ownership of the folder to devs and use chmod to give the group write permission "
            "so that everybody can edit."
        ),
        "weak": "Just run chmod 777 on the folder so that everyone can do whatever they want, that is easiest.",
        "wrong": (
            "You should add the sticky bit with chmod +t and make root the owner. The sticky bit makes every new file inherit "
            "the group, and chown -R root on the directory lets all users in devs edit the files."
        ),
        "offtopic": (
            "I like workplaces where people share ideas openly. Outside work I coach a youth football team on Saturdays, and "
            "I think leading by example matters. Also I recently tried a new coffee roaster downtown."
        ),
        "stuffing": (
            "chmod chown chgrp setgid 2770 umask 002 setfacl getfacl ACL ls -l group devs sticky rwx id usermod -aG "
            "chmod umask setgid"
        ),
        "filler": (
            "For a Linux permissions setup I would think carefully about the requirements, collaborate with the team and apply "
            "security best practices. We want a clean, maintainable and scalable approach that fits our organisation "
            "and reduces risk."
        ),
    },
    {
        "id": "linux-systemd-service-failed",
        "technology": "Linux",
        "topic": "linux",
        "round_type": "technical",
        "question": "After a deploy, your custom systemd service shows 'failed' and won't start. How do you find out why and get it running reliably?",
        "expert": (
            "I begin with systemctl status myapp to see the exit code or signal and the last log lines, then journalctl -u myapp "
            "-b --no-pager for the full output of the attempt. Common causes are a wrong ExecStart path, missing execute bit, "
            "a bad User or WorkingDirectory, an environment file that isn't readable, or the process crashing because a dependency "
            "isn't up yet. I run the exact ExecStart command by hand as the service user to reproduce it. After editing the unit "
            "I must run systemctl daemon-reload, then start it and check again. For reliability I add Restart=on-failure, proper "
            "After= and Requires= ordering, and enable it so it comes up on boot. systemd-analyze verify can lint the unit file."
        ),
        "expert_terse": (
            "systemctl status and journalctl -u for the error, run ExecStart manually as the service user, fix path or perms or deps, "
            "daemon-reload, add Restart=on-failure and enable."
        ),
        "expert_nonnative": (
            "First I look the status with systemctl status and read the logs by journalctl -u service name. Usually the problem is wrong "
            "path in ExecStart, wrong permission, or missing environment file. I try to run the same command manually with the same "
            "user to see the error. When I change the unit file, I must do daemon-reload and start again. For stable I set "
            "Restart on-failure and enable the service for boot."
        ),
        "expert_typos": (
            "systemctl status myapp then journalctl -u myapp -b to see the actual error. usualy its a bad ExecStart path, perms or missing env file. "
            "run the command by hand as the service user. after fixing the unit do daemon-reload, add Restart=on-failure and enable it"
        ),
        "expert_cmd": (
            "systemctl status myapp\n"
            "journalctl -u myapp -b --no-pager\n"
            "systemd-analyze verify /etc/systemd/system/myapp.service\n"
            "systemctl daemon-reload; systemctl restart myapp\n"
            "systemctl enable myapp"
        ),
        "good": (
            "I would check systemctl status and journalctl for the service to read the error. Then I'd try running the command manually "
            "to reproduce it, fix issues like paths or permissions, reload systemd with daemon-reload and restart. I'd add Restart "
            "settings so it recovers."
        ),
        "mediocre": (
            "I would look at the service logs to see the error message, fix whatever is wrong in the configuration and "
            "then try to start it again."
        ),
        "weak": "I would try restarting it a few times and if that does not work reinstall the application or reboot.",
        "wrong": (
            "Failed state in systemd is nearly always caused by the init.d runlevel scripts conflicting. I would edit /etc/inittab to set the "
            "default runlevel to 3 and run chkconfig on the service, which clears the failed state."
        ),
        "offtopic": (
            "Over the years I've learned that clear communication keeps everyone calm. This summer I'm planning to repaint my apartment and "
            "maybe adopt a cat, and I always enjoy chatting with teammates over tea in the kitchen."
        ),
        "stuffing": (
            "systemctl status journalctl -u daemon-reload ExecStart Restart=on-failure After Requires User WorkingDirectory "
            "EnvironmentFile enable systemd-analyze exit-code systemctl journalctl ExecStart"
        ),
        "filler": (
            "When a Linux service has trouble I would remain calm, gather the relevant stakeholders and apply well-established best "
            "practices. The objective is a robust, scalable and reliable service, delivered through strong teamwork and continuous "
            "improvement."
        ),
    },
    # ------------------------------------------------------------- KUBERNETES
    {
        "id": "k8s-crashloopbackoff",
        "technology": "Kubernetes",
        "topic": "kubernetes",
        "round_type": "technical",
        "question": "A pod is stuck in CrashLoopBackOff right after a new release. What steps do you take to find the cause and recover?",
        "expert": (
            "CrashLoopBackOff means the container starts, exits, and the kubelet is backing off between restarts. I begin with "
            "kubectl describe pod to read the last state, exit code and events; exit 137 hints at an OOM kill, 1 or 2 at an "
            "app error. Then kubectl logs --previous gets the output of the crashed instance, since the current one may be empty. "
            "I check recent changes: a bad image tag, a missing ConfigMap or Secret key, wrong command or args, a failing "
            "liveness probe, or a dependency that isn't reachable. If it's the release, I roll back with kubectl rollout undo "
            "deployment/x to restore service quickly, then fix forward and confirm the new pods go Ready."
        ),
        "expert_terse": (
            "describe pod for exit code and events, logs --previous for the crash output, check config, secrets, probes and image tag, "
            "rollout undo to recover, then fix and redeploy."
        ),
        "expert_nonnative": (
            "I first run kubectl describe pod and see the exit code and the events. Then I take the logs of the previous container "
            "with kubectl logs --previous, because the container is restart again and again. Often the reason is wrong config, "
            "missing secret, failing liveness probe or out of memory. To recover fast, I do rollout undo to the old version, "
            "and after that I fix the problem and deploy again."
        ),
        "expert_typos": (
            "kubectl describe pod to see exit code + events (137 = oomkilled), then kubectl logs --previous cuz current one is empty. "
            "check configmap/secret, the liveness probe and the image tag. rollout undo to get back up fast then fix forwrd"
        ),
        "expert_cmd": (
            "kubectl get pods\n"
            "kubectl describe pod web-7d9 \n"
            "kubectl logs web-7d9 --previous\n"
            "kubectl rollout undo deployment/web\n"
            "kubectl rollout status deployment/web"
        ),
        "good": (
            "I would run kubectl describe on the pod to see the exit code and events, and kubectl logs with --previous to read why the "
            "container crashed. Then I'd check config, secrets, probes and the image. If the release caused it I'd roll back "
            "the deployment and confirm pods are running."
        ),
        "mediocre": (
            "I would look at the pod logs and describe output to see what error the container is hitting, and then fix the "
            "configuration and redeploy."
        ),
        "weak": "Delete the pod and see if it comes back healthy, or just restart the whole cluster if it keeps happening.",
        "wrong": (
            "CrashLoopBackOff means the node ran out of IP addresses in the pod CIDR. I would expand the cluster network by editing the kube-proxy "
            "ConfigMap and increase the service CIDR range, then restart kube-proxy on every node."
        ),
        "offtopic": (
            "I love it when a team celebrates launches together. My weekend plan is a long bike ride and then trying a new Thai "
            "recipe. I believe a supportive manager makes a real difference to how people feel at work."
        ),
        "stuffing": (
            "kubectl describe logs --previous exit-code 137 OOMKilled liveness readiness probe configmap secret image rollout undo "
            "events kubelet backoff kubectl describe rollout"
        ),
        "filler": (
            "With Kubernetes I would analyse the issue methodically, align with the wider team and follow proven best practices. "
            "The goal is a resilient, scalable and well-governed platform, supported by clear communication and continuous "
            "improvement."
        ),
    },
    {
        "id": "k8s-pod-pending",
        "technology": "Kubernetes",
        "topic": "kubernetes",
        "round_type": "technical",
        "question": "You scale a deployment and several new pods stay in Pending state indefinitely. How do you determine why and what could the fixes be?",
        "expert": (
            "Pending means the scheduler hasn't placed the pod on any node, so I read the Events at the bottom of "
            "kubectl describe pod. It usually prints something like '0/5 nodes are available: 3 Insufficient cpu, 2 node(s) had "
            "untolerated taint'. Typical causes are resource requests larger than any node's free allocatable, taints without a "
            "matching toleration, nodeSelector or affinity rules nobody satisfies, or an unbound PersistentVolumeClaim. I compare "
            "requests against kubectl describe node and kubectl top nodes. Fixes: shrink requests, add nodes or let the cluster "
            "autoscaler do it, fix the toleration or selector, or provision the volume. Afterwards I watch kubectl get pods until "
            "they reach Running."
        ),
        "expert_terse": (
            "describe pod, read scheduler events: insufficient resources, taints, affinity, or unbound PVC. Adjust requests, add nodes, "
            "fix tolerations or storage, then confirm pods schedule."
        ),
        "expert_nonnative": (
            "Pending mean the scheduler cannot find a node for the pod. I check kubectl describe pod and read the events, it tell the reason, "
            "for example not enough CPU, taint on node, or the PVC not bound. Then I compare the requested resources with the free "
            "capacity on nodes. The fix can be reduce the requests, add one more node, add toleration, or create the storage. "
            "After that I check the pods are running."
        ),
        "expert_typos": (
            "pending = scheduler cant place it. kubectl describe pod and read the events at the bottom (insufficent cpu, untolerated taint, "
            "unbound pvc...). compare requests with kubectl describe node. fix: lower requests, add nodes/autoscaler, add toleration or fix the pvc"
        ),
        "expert_cmd": (
            "kubectl describe pod api-5c\n"
            "kubectl get events --sort-by=.lastTimestamp\n"
            "kubectl describe node | grep -A8 Allocated\n"
            "kubectl top nodes\n"
            "kubectl get pvc"
        ),
        "good": (
            "I'd run kubectl describe pod and read the scheduling events to see why no node fits, such as insufficient CPU or memory, "
            "taints or an unbound volume. Then I'd fix it by lowering requests, adding nodes, or correcting the toleration or storage, "
            "and verify the pods start."
        ),
        "mediocre": (
            "I would check the pod events to see why it can't be scheduled and probably the cluster doesn't have enough "
            "capacity, so I'd add more resources."
        ),
        "weak": "Pending is normal sometimes. I'd wait a bit and delete and recreate the deployment if nothing changes.",
        "wrong": (
            "Pending pods are caused by the container image being too large to pull over the pod network. I would raise the kubelet "
            "image-pull timeout and switch the container runtime to Docker, which stores images faster."
        ),
        "offtopic": (
            "I'm quite a social person and enjoy lively standups with jokes. Next month I'm visiting family abroad, and I plan to take "
            "lots of photos. Honestly a good team vibe is what I look for in a job."
        ),
        "stuffing": (
            "scheduler describe pod events Insufficient cpu memory taint toleration nodeSelector affinity PVC unbound allocatable "
            "requests cluster-autoscaler kubectl top nodes taint toleration"
        ),
        "filler": (
            "In Kubernetes environments I would take a thoughtful approach, bring the right stakeholders together and apply recognised "
            "best practices. I aim to provide a scalable, robust solution and keep improving through collaboration and "
            "clear ownership."
        ),
    },
    {
        "id": "k8s-service-no-endpoints",
        "technology": "Kubernetes",
        "topic": "kubernetes",
        "round_type": "technical",
        "question": "Your Service exists, the pods are Running, but requests to the Service name time out and kubectl shows no endpoints. How do you troubleshoot it?",
        "expert": (
            "A Service builds its endpoint list from pods that match its label selector and are Ready, so empty endpoints mean a "
            "mismatch or readiness failure. I run kubectl get endpoints svc-name, then compare kubectl describe svc selector with "
            "kubectl get pods --show-labels. A typo such as app=web versus app=webapp is the classic culprit. If labels match, I "
            "check the pods are actually Ready, since failing readiness probes remove them from endpoints. I also verify the "
            "targetPort equals the port the container listens on. To test, kubectl run a temporary curl pod and hit "
            "svc:port; after fixing the selector, the endpoints populate and the call succeeds."
        ),
        "expert_terse": (
            "Selector doesn't match pod labels or pods aren't Ready. Compare svc selector with --show-labels, check readiness probe and targetPort, "
            "verify endpoints fill and curl works."
        ),
        "expert_nonnative": (
            "When service have no endpoints, usually the selector of the service is not same like the labels of the pods. I check "
            "kubectl get endpoints, then I compare the selector in service and the labels in pods. Another reason is the pods are not "
            "ready because readiness probe fail, or the targetPort is wrong. I fix it and then test with a curl from a temporary pod."
        ),
        "expert_typos": (
            "no endpoints usualy means the selector doesnt match the pod labels or the pods arent Ready. kubectl get endpoints, compare "
            "svc selector w/ get pods --show-labels, check readiness probe and targetPort. then curl from a temp pod to confirm"
        ),
        "expert_cmd": (
            "kubectl get endpoints web\n"
            "kubectl describe svc web | grep -i selector\n"
            "kubectl get pods --show-labels\n"
            "kubectl get pods -o wide\n"
            "kubectl run t --rm -it --image=curlimages/curl -- curl -sv web:80"
        ),
        "good": (
            "I would check kubectl get endpoints and compare the Service's selector with the pod labels because a mismatch leaves it empty. "
            "I'd also verify the pods are Ready and the targetPort is right, then test connectivity from another pod."
        ),
        "mediocre": (
            "I would check that the service configuration lines up with the pods, like the labels and ports, since something "
            "must not be matching."
        ),
        "weak": "Probably a network problem. I would restart the pods and maybe the node and see if the service starts working.",
        "wrong": (
            "Empty endpoints mean the Ingress controller is misconfigured. I would edit the Ingress annotations to enable rewrite-target and "
            "reinstall nginx, because endpoints are generated by the Ingress rather than by the Service."
        ),
        "offtopic": (
            "I find that I do my best work after a good night's sleep and a walk in the park. I am also learning the guitar these "
            "days and my colleagues kindly listen to me practice during lunch breaks."
        ),
        "stuffing": (
            "kubectl get endpoints selector labels --show-labels readiness probe targetPort port ClusterIP kube-proxy EndpointSlice "
            "describe svc curl labels selector endpoints"
        ),
        "filler": (
            "For a Kubernetes networking problem I would carefully review the situation, partner with the relevant teams and follow "
            "best practices. The result should be a reliable, scalable service, achieved through clear communication and a "
            "culture of continuous improvement."
        ),
    },
    {
        "id": "k8s-zero-downtime-rollout",
        "technology": "Kubernetes",
        "topic": "kubernetes",
        "round_type": "technical",
        "question": "Design a deployment strategy so a customer-facing API on Kubernetes can be updated and nodes drained with no dropped requests. What settings matter?",
        "expert": (
            "I'd use a RollingUpdate with maxUnavailable 0 and maxSurge 1 or 25 percent, so new pods come up before old ones leave. "
            "A correct readinessProbe is essential, because traffic should only reach a pod once it can serve. For shutdown, I add "
            "a preStop sleep of a few seconds and set terminationGracePeriodSeconds above the longest request, with the app handling "
            "SIGTERM by finishing in-flight work, since endpoint removal and SIGTERM race each other. A PodDisruptionBudget "
            "with minAvailable protects against node drains, and topology spread or anti-affinity keeps replicas on separate nodes. "
            "I'd run at least three replicas and verify by load testing during kubectl rollout restart and a drain, watching for errors."
        ),
        "expert_terse": (
            "RollingUpdate maxUnavailable 0 with surge, solid readiness probe, preStop delay plus graceful SIGTERM handling and long enough grace period, "
            "PDB, spread replicas across nodes, test with load during rollout."
        ),
        "expert_nonnative": (
            "I configure the rolling update with maxUnavailable zero and maxSurge one, so new pod start before the old one stop. The readiness probe "
            "must be correct so traffic go only to ready pods. For graceful stop, I add preStop sleep and bigger terminationGracePeriod, and the "
            "app must handle SIGTERM. I also create PodDisruptionBudget for the node drain and spread the replicas on different nodes. "
            "Then I test under load."
        ),
        "expert_typos": (
            "rollingupdate w/ maxUnavailable 0 and maxsurge 1, a real readiness probe, prestop sleep + terminationGracePeriodSeconds longer "
            "than requests, app handles sigterm. add a PDB for drains and spread pods over nodes. then loadtest during a rollout adn drain"
        ),
        "expert_cmd": (
            "strategy: {type: RollingUpdate, rollingUpdate: {maxUnavailable: 0, maxSurge: 1}}\n"
            "readinessProbe: {httpGet: {path: /ready, port: 8080}}\n"
            "lifecycle: {preStop: {exec: {command: [sleep, '10']}}}\n"
            "terminationGracePeriodSeconds: 45\n"
            "kubectl create pdb api --selector=app=api --min-available=2"
        ),
        "good": (
            "I would use a rolling update with maxUnavailable set to zero, a readiness probe so only healthy pods get traffic, and a "
            "graceful shutdown with a termination grace period. I'd also add a PodDisruptionBudget and several replicas, and test the "
            "rollout under load."
        ),
        "mediocre": (
            "I would run multiple replicas and use a rolling update strategy with health checks so the service stays available "
            "while updating."
        ),
        "weak": "Just schedule the update at night when nobody is using the API and restart all the pods at once.",
        "wrong": (
            "The best approach is the Recreate strategy with a HorizontalPodAutoscaler, because Recreate keeps old pods alive until the new "
            "ones pass. I would also set restartPolicy to Never so pods never terminate during node drains."
        ),
        "offtopic": (
            "I'm a big believer in work-life balance. I usually spend evenings cooking with my family, and on Sundays I volunteer at "
            "the local animal shelter. A respectful office culture matters more to me than almost anything."
        ),
        "stuffing": (
            "RollingUpdate maxUnavailable maxSurge readinessProbe preStop terminationGracePeriodSeconds SIGTERM PodDisruptionBudget "
            "minAvailable anti-affinity topologySpread replicas drain rollout readinessProbe PDB"
        ),
        "filler": (
            "To achieve this in Kubernetes I would design a robust, highly available and scalable solution, working closely with the "
            "stakeholders and applying industry best practices. We should focus on reliability, clear processes and continuous "
            "improvement across the whole organisation."
        ),
    },
    {
        "id": "k8s-requests-limits",
        "technology": "Kubernetes",
        "topic": "kubernetes",
        "round_type": "technical",
        "question": "What is the difference between resource requests and limits in Kubernetes, and what happens when a container exceeds its memory limit versus its CPU limit?",
        "expert": (
            "A request is what the scheduler reserves for the pod: it places the pod only on a node with that much unreserved "
            "allocatable capacity, and CPU requests also become the relative cpu.shares weight under contention. A limit is a hard "
            "ceiling enforced by the kernel cgroup. Memory isn't compressible, so a container that goes past its memory limit "
            "gets OOMKilled, exit code 137, and restarts. CPU is compressible, so going over the CPU limit only gets the "
            "container throttled by the CFS quota, which shows as latency, not a kill. The relationship also sets the QoS class: "
            "equal requests and limits gives Guaranteed. I'd check with kubectl describe pod for OOMKilled and kubectl top pod."
        ),
        "expert_terse": (
            "Requests drive scheduling and CPU share; limits are cgroup caps. Over memory limit means OOMKilled (137), over CPU limit means throttling only. "
            "Equal values give Guaranteed QoS."
        ),
        "expert_nonnative": (
            "Request is the amount the scheduler reserve for the pod, so it decide which node can run it. Limit is the maximum the container can use. "
            "If container use more memory than the limit, it is killed with OOMKilled because memory cannot be shared back. If it use more CPU, "
            "it is only throttled, so it become slower but not killed. When request and limit are equal, the QoS is Guaranteed."
        ),
        "expert_typos": (
            "requests = what the scheduler reserves, limits = hard cap by cgroups. go over memory limit -> oomkilled (137) cuz memory cant be "
            "squeezed, go over cpu limit -> just thorttled. equal req and limit gives guaranteed qos. check describe pod + top"
        ),
        "expert_cmd": (
            "resources:\n"
            "  requests: {cpu: 250m, memory: 256Mi}\n"
            "  limits: {cpu: 500m, memory: 512Mi}\n"
            "kubectl describe pod x | grep -i -A3 'last state'\n"
            "kubectl top pod x"
        ),
        "good": (
            "Requests are what the scheduler uses to place the pod and reserve capacity, while limits are the maximum a container may use. "
            "If memory goes over the limit, the container is OOMKilled; if CPU goes over, it is throttled but not killed."
        ),
        "mediocre": (
            "Requests are the minimum resources a pod needs and limits are the maximum, and if you go over the limit "
            "something bad happens to the container."
        ),
        "weak": "They are basically the same thing, you just set some numbers so the pod has enough memory and CPU.",
        "wrong": (
            "Requests are the maximum a pod can burst to and limits are the guaranteed minimum. If a container exceeds its CPU limit it is "
            "evicted and rescheduled, while going over memory simply makes the node swap to disk."
        ),
        "offtopic": (
            "I like to keep a good rapport with my colleagues, and I always bring snacks to the Monday meeting. In my free time I'm "
            "building a small vegetable garden, and I think having fun at work is really important."
        ),
        "stuffing": (
            "requests limits cgroup OOMKilled 137 throttling CFS cpu.shares QoS Guaranteed Burstable BestEffort scheduler allocatable "
            "millicores memory limits requests throttling"
        ),
        "filler": (
            "In Kubernetes, resource management is important and I would approach it with care. I would collaborate with teams, follow "
            "best practices and make sure we deliver a scalable, efficient and robust platform that serves the business well."
        ),
    },
    {
        "id": "k8s-config-secret-update",
        "technology": "Kubernetes",
        "topic": "kubernetes",
        "round_type": "technical",
        "question": "You update a ConfigMap that a running deployment uses, but the app still shows the old values. Why does this happen and how do you make it pick up the change?",
        "expert": (
            "It depends how the ConfigMap is consumed. Values injected as environment variables are read once at container "
            "start, so they never change in a running pod. A ConfigMap mounted as a volume is updated eventually by the "
            "kubelet, typically within a minute or so, but only if it's not a subPath mount, and the application still has "
            "to re-read the file. So the reliable way is to trigger a new rollout: kubectl rollout restart deployment/app. "
            "For something repeatable I put a checksum of the ConfigMap in a pod template annotation, which Helm commonly does, "
            "so any content change creates new pods. Then I verify with kubectl exec printing the env or file and rollout status."
        ),
        "expert_terse": (
            "Env vars are fixed at start, and subPath mounts never refresh; volume mounts update slowly and need app reload. Do rollout restart, or hash "
            "the config into a pod annotation. Verify with exec."
        ),
        "expert_nonnative": (
            "If the ConfigMap is used as environment variable, the value is read only when the container start, so the pod not see the new one. "
            "If it is mounted as volume, kubelet update it after some time but not with subPath, and the app must read the file again. "
            "The simple solution is rollout restart of the deployment. Also we can put the checksum of ConfigMap in annotation, so "
            "pods restart automatic when config change."
        ),
        "expert_typos": (
            "env vars from a configmap are only read at container start so the old value sticks. volume mounts do refresh after a bit (not w/ subpath) "
            "but the app has to reload. easiest: kubectl rollout restart deploy/app, or put a checksum annotation in the pod tempalte"
        ),
        "expert_cmd": (
            "kubectl rollout restart deployment/app\n"
            "kubectl rollout status deployment/app\n"
            "kubectl exec deploy/app -- env | grep APP_\n"
            "# helm: checksum/config: {{ include (print $.Template.BasePath \"/cm.yaml\") . | sha256sum }}"
        ),
        "good": (
            "Environment variables from a ConfigMap are only loaded when the container starts, so the pod keeps old values. Mounted files may "
            "update after a delay but the app must re-read them. The simplest fix is a rollout restart of the deployment, then confirm "
            "the new values."
        ),
        "mediocre": (
            "The pods probably didn't reload the new configuration, so I would restart them so they use the updated "
            "ConfigMap values."
        ),
        "weak": "Maybe the cache is stale. I would wait for a few hours or recreate the entire cluster to be safe.",
        "wrong": (
            "ConfigMaps are immutable once created, so editing one silently writes to a shadow copy in etcd. To apply it you must run "
            "kubectl cordon on every node so the kubelet flushes the shadow copy into the pods."
        ),
        "offtopic": (
            "I'm looking forward to the company offsite where we usually do a team quiz. Personally I spend my weekends reading "
            "history books, and I find that good humour in the office really helps everyone get through busy weeks."
        ),
        "stuffing": (
            "configmap secret envFrom volumeMount subPath kubelet rollout restart checksum annotation helm reloader env "
            "deployment pod-template exec configmap rollout"
        ),
        "filler": (
            "With Kubernetes configuration I would adopt a careful, structured mindset, consult the relevant teammates and follow "
            "industry best practices. This ensures a reliable, scalable deployment and a smooth experience for everyone "
            "involved."
        ),
    },
    # ----------------------------------------------------------------- DOCKER
    {
        "id": "docker-multistage-image-size",
        "technology": "Docker",
        "topic": "docker",
        "round_type": "technical",
        "question": "Your Docker image for a compiled Go or Java service is over 1 GB. How would you shrink it and speed up builds?",
        "expert": (
            "The big win is a multi-stage build: compile in a fat builder image with the SDK and toolchain, then COPY only "
            "the finished binary or jar into a small runtime base such as distroless, alpine or scratch for a static Go binary. "
            "That drops compilers and build caches from the final image. Next I order Dockerfile layers so dependency files like "
            "go.mod or pom.xml are copied and downloaded before the source, so the layer cache survives code edits, and I add a "
            ".dockerignore to keep .git and node_modules out of the context. I'd combine cleanup in the same RUN layer. "
            "Finally docker images and docker history show the size per layer so I can confirm the reduction."
        ),
        "expert_terse": (
            "Multi-stage build: compile in builder, copy artifact to distroless/alpine/scratch. Copy dependency manifests first for caching, "
            ".dockerignore, clean in same RUN, check with docker history."
        ),
        "expert_nonnative": (
            "I use multi-stage build. In first stage I compile the code with all the tools, and in the last stage I copy only the binary into a "
            "small base image like alpine or distroless. Also I copy the dependency file first, so Docker can use cache when only source "
            "code change. I add .dockerignore too. To check the size, I use docker images and docker history."
        ),
        "expert_typos": (
            "multi stage build, compile in the builder then copy just the binary/jar into a distroless or alpine base. copy go.mod/pom first for "
            "layer caching, add a .dockerignore adn do cleanup in the same RUN. check w/ docker history"
        ),
        "expert_cmd": (
            "FROM golang:1.22 AS build\n"
            "COPY go.mod go.sum ./ && RUN go mod download\n"
            "COPY . . && RUN CGO_ENABLED=0 go build -o /app\n"
            "FROM gcr.io/distroless/static\n"
            "COPY --from=build /app /app\n"
            "docker history myimg"
        ),
        "good": (
            "I'd use a multi-stage build, compiling in one stage and copying only the final binary into a small base image like alpine or distroless. "
            "I'd also order layers for better caching, add a dockerignore, and check the final size with docker images."
        ),
        "mediocre": (
            "I would use a smaller base image and remove unnecessary files from the image so it ends up much smaller "
            "and builds faster."
        ),
        "weak": "Just compress the image with zip or delete some files inside the running container and commit it again.",
        "wrong": (
            "The size comes from Docker storing every container log inside the image. I would run docker image prune on the registry and set "
            "the --squash-logs flag, which strips the JVM and Go runtime out of the image at build time."
        ),
        "offtopic": (
            "What I appreciate most is a friendly workplace. At weekends I like to go fishing with my brother, and recently I started "
            "learning to paint. I also try to keep my desk tidy because it helps me feel relaxed."
        ),
        "stuffing": (
            "multi-stage FROM AS builder COPY --from distroless alpine scratch .dockerignore layer cache docker history RUN cleanup "
            "go.mod pom.xml docker images multi-stage layer"
        ),
        "filler": (
            "With Docker I would take a pragmatic approach, work with the team and apply best practices to deliver an efficient, "
            "scalable and maintainable solution. Continuous improvement and clear communication are the keys to success "
            "in any container strategy."
        ),
    },
    {
        "id": "docker-container-exits-immediately",
        "technology": "Docker",
        "topic": "docker",
        "round_type": "technical",
        "question": "You run a container and docker ps shows nothing; docker ps -a says it exited a second after starting. How do you find out why?",
        "expert": (
            "A container lives only as long as its main process, PID 1. So I look at docker ps -a for the exit code, then "
            "docker logs on that container id to see what the process printed before dying. Exit 0 usually means the command just "
            "finished, like a shell or a script with nothing to keep it alive, while 1 or 127 point to an error or a missing "
            "binary, and 137 to a kill. docker inspect shows the effective Entrypoint, Cmd and any config mistakes. To debug "
            "interactively I override the entrypoint, docker run -it --entrypoint sh image, and execute the command by hand. "
            "I fix the command so the app stays in the foreground, not daemonized, and rerun to confirm it stays Up."
        ),
        "expert_terse": (
            "Container ends when PID 1 ends. Check exit code in ps -a, docker logs, inspect entrypoint/cmd, run with --entrypoint sh to reproduce, "
            "make the app run in the foreground."
        ),
        "expert_nonnative": (
            "The container stop when the main process finish. So I use docker ps -a to see the exit code, then docker logs to see the message. "
            "I also do docker inspect to check the entrypoint and cmd. For testing, I start the container with shell using --entrypoint sh "
            "and run the command by myself. Often the application is running in background, so I must change it to foreground."
        ),
        "expert_typos": (
            "container dies when pid 1 exits. docker ps -a for the exit code, docker logs <id> for the output, docker inspect to check entrypoint/cmd. "
            "run it with --entrypoint sh to try the cmd by hnad. usualy the app daemonizes so it needs to run in the foregorund"
        ),
        "expert_cmd": (
            "docker ps -a\n"
            "docker logs <id>\n"
            "docker inspect <id> --format '{{.Config.Entrypoint}} {{.Config.Cmd}} {{.State.ExitCode}}'\n"
            "docker run -it --entrypoint sh myimage"
        ),
        "good": (
            "I'd run docker ps -a to see the exit code and docker logs to read the output. The container stops when its main process ends, so "
            "I'd check the entrypoint and command, try running it interactively with a shell, and make sure the app runs in the foreground."
        ),
        "mediocre": (
            "I would look at the container logs to see what went wrong and then fix the command so the container keeps "
            "running."
        ),
        "weak": "Try running it again with -d or reinstall Docker, sometimes containers just stop for no reason.",
        "wrong": (
            "Containers exit instantly when the Docker daemon runs out of file descriptors. I would raise the ulimit on the host and run "
            "docker network prune to release the stale bridges, which stops containers from shutting down."
        ),
        "offtopic": (
            "I'm a morning person so I like to start work early with a good coffee. On Sundays I take my kids to the swimming pool, "
            "and I think a cheerful team is the secret of any successful company."
        ),
        "stuffing": (
            "docker ps -a docker logs exit code 0 1 127 137 PID 1 ENTRYPOINT CMD docker inspect foreground daemon --entrypoint sh "
            "-it docker logs exit"
        ),
        "filler": (
            "When a Docker container misbehaves I would stay calm, review the situation thoroughly and work with colleagues using best "
            "practices. The goal is a stable, scalable and maintainable solution delivered with clear communication."
        ),
    },
    {
        "id": "docker-port-not-reachable",
        "technology": "Docker",
        "topic": "docker",
        "round_type": "technical",
        "question": "A web app runs in a container and works inside it, but curl to localhost:8080 on the Docker host gets connection refused. What do you check?",
        "expert": (
            "First, was the port actually published? docker ps should show 0.0.0.0:8080->3000/tcp; if the PORTS column is empty "
            "I forgot -p 8080:3000, since EXPOSE in the Dockerfile is only documentation. Next, which interface does the app "
            "bind inside the container? If it listens on 127.0.0.1 only, the forwarded traffic arriving on the container's "
            "bridge IP is refused, so it must bind 0.0.0.0. I confirm with docker exec and ss -ltn. Then I check that the "
            "container port in the mapping matches the app's real port, and that no host firewall or other process already owns "
            "8080 (ss -ltnp on the host). After fixing, curl localhost:8080 should return a response."
        ),
        "expert_terse": (
            "Check the port is published with -p (EXPOSE alone does nothing), make the app bind 0.0.0.0 not 127.0.0.1, confirm mapping matches the real port, "
            "check host conflicts and firewall."
        ),
        "expert_nonnative": (
            "First I check docker ps to see if the port is published, because EXPOSE in Dockerfile does not open the port to host, I need -p. "
            "Then I check the app inside the container, if it listen only on 127.0.0.1 then outside cannot connect, so I change it to 0.0.0.0. "
            "I also verify the port number in the mapping is correct and no other process use the port 8080 on the host."
        ),
        "expert_typos": (
            "check docker ps that the port is actualy published (-p 8080:3000), EXPOSE doesnt publish anything. then see if the app binds 127.0.0.1 "
            "inside, needs 0.0.0.0. docker exec + ss -ltn to check. also make sure the container port matchs and nothing else uses 8080 on host"
        ),
        "expert_cmd": (
            "docker ps --format '{{.Names}} {{.Ports}}'\n"
            "docker run -d -p 8080:3000 myapp\n"
            "docker exec web ss -ltn\n"
            "ss -ltnp | grep 8080\n"
            "curl -v localhost:8080"
        ),
        "good": (
            "I'd check with docker ps that the port is published using -p, since EXPOSE alone doesn't map it. Then I'd make sure the app listens "
            "on 0.0.0.0 inside the container instead of localhost and that the port numbers in the mapping match, then retest with curl."
        ),
        "mediocre": (
            "I would check the port mapping on the container and the application's network settings to be sure it is "
            "reachable from the host."
        ),
        "weak": "Maybe the firewall is the problem. I would turn the firewall off and restart Docker and hope it works.",
        "wrong": (
            "This happens because containers cannot use ports above 1024 unless run with --privileged. I would rebuild the image with the "
            "port set to 80 and add the --cap-drop=ALL flag so the kernel allows the connection."
        ),
        "offtopic": (
            "I think great teams eat lunch together. I recently moved to a new flat and I'm still decorating it, and at the weekend "
            "I plan to visit the farmers market. Having friendly neighbours at work and at home matters a lot to me."
        ),
        "stuffing": (
            "docker ps -p 8080:3000 EXPOSE publish 0.0.0.0 127.0.0.1 bind ss -ltnp docker exec iptables bridge port-mapping curl "
            "localhost docker -p bind"
        ),
        "filler": (
            "For Docker networking I would assess the situation carefully, involve the right colleagues and adhere to best practices. "
            "The outcome should be a robust, scalable and secure container setup supported by strong teamwork."
        ),
    },
    {
        "id": "docker-disk-space-cleanup",
        "technology": "Docker",
        "topic": "docker",
        "round_type": "technical",
        "question": "A build server's /var/lib/docker has filled the disk. How do you see what is using the space and clean it up safely?",
        "expert": (
            "I start with docker system df, or -v for detail, which breaks usage into images, containers, local volumes and build "
            "cache, so I know where to aim. Then I clean in order of safety. docker container prune removes stopped containers, "
            "docker image prune -a drops images no container uses, and docker builder prune clears the build cache. I'm "
            "careful with volumes: docker volume prune deletes anonymous volumes not attached to a container, which could hold "
            "data, so I list them first. A fat container log is another cause, so I check with du under containers and set "
            "log-driver json-file with max-size and max-file in daemon.json. I'd schedule a prune job and recheck df -h."
        ),
        "expert_terse": (
            "docker system df to see usage, then prune stopped containers, unused images and build cache; check volumes before pruning. "
            "Cap json-file log size in daemon.json and schedule cleanup."
        ),
        "expert_nonnative": (
            "First I use docker system df to see what use the disk, images, containers, volumes or build cache. Then I clean step by step: "
            "container prune, image prune with -a, and builder prune. I am careful with the volumes, because they can have important data, "
            "so I check them first. Also container logs can be very big, so I set max-size and max-file in daemon.json. At the end I check df -h."
        ),
        "expert_typos": (
            "docker system df first to see whats eating space (images, containers, volumes, build cache). then container prune, image prune -a, "
            "builder prune. be carefull w/ volume prune it can nuke data. also set max-size on the json-file logs in daemon.json and cron the pruning"
        ),
        "expert_cmd": (
            "docker system df -v\n"
            "docker container prune -f\n"
            "docker image prune -a -f --filter until=168h\n"
            "docker builder prune -f\n"
            "docker volume ls -f dangling=true"
        ),
        "good": (
            "I'd run docker system df to see usage by images, containers, volumes and cache, then use the prune commands to remove stopped "
            "containers, unused images and build cache. I'd be careful with volumes and also limit log sizes, then check the disk again."
        ),
        "mediocre": (
            "I would remove old unused images and stopped containers using the docker prune commands to free up "
            "space on the server."
        ),
        "weak": "Just delete everything inside /var/lib/docker with rm -rf and restart the server.",
        "wrong": (
            "The space is taken by the Docker swap file, which grows when containers use too much RAM. I would run docker swap reset and "
            "lower the --memory-swappiness flag on every container to shrink /var/lib/docker."
        ),
        "offtopic": (
            "I enjoy a calm office with plants and natural light. After work I usually go climbing with friends, and this autumn I'd "
            "love to take a pottery class. Feeling appreciated by teammates keeps me motivated."
        ),
        "stuffing": (
            "docker system df prune image prune -a container prune builder prune volume prune build cache dangling json-file max-size "
            "daemon.json overlay2 du docker prune df"
        ),
        "filler": (
            "When Docker storage becomes an issue I would calmly evaluate the situation, collaborate across teams and apply sound best "
            "practices, aiming for a scalable and dependable solution that supports our long term goals."
        ),
    },
    {
        "id": "docker-volumes-vs-bind-mounts",
        "technology": "Docker",
        "topic": "docker",
        "round_type": "technical",
        "question": "Explain the difference between a Docker named volume and a bind mount, and which you would use for database data versus live source-code editing.",
        "expert": (
            "A named volume is created and managed by Docker, stored under /var/lib/docker/volumes, independent of the host's "
            "directory layout, and it survives docker rm of the container. It's portable, easy to back up with docker volume "
            "commands, and on a fresh volume Docker copies the image's existing content into it. A bind mount maps a specific host "
            "path straight into the container, so edits on either side are instantly visible, but it depends on the host "
            "path existing and on file ownership and permissions matching. So for database data I'd choose a named volume for "
            "durability and portability, while for live code editing during development I'd bind-mount the source folder. "
            "I verify with docker inspect on the Mounts section."
        ),
        "expert_terse": (
            "Named volume is Docker-managed storage that outlives the container, good for database data. Bind mount maps a host path directly, ideal for "
            "live code in dev, but ties you to host paths and permissions."
        ),
        "expert_nonnative": (
            "Named volume is managed by Docker and stay in the Docker folder, so the data is still there after container is removed. Bind mount "
            "connect one folder from the host to the container, so when I change the file on host, the container see it immediately. "
            "For database I use named volume because it is safe and portable. For code editing in development I use bind mount. "
            "I can check with docker inspect."
        ),
        "expert_typos": (
            "named volume = docker manages it (/var/lib/docker/volumes), persists after rm, good for db data. bind mount = a host path mapped into "
            "the container, edits show up instanty so use it for live code in dev but perms/paths depend on the host. docker inspect shows the mounts"
        ),
        "expert_cmd": (
            "docker volume create pgdata\n"
            "docker run -d -v pgdata:/var/lib/postgresql/data postgres:16\n"
            "docker run -d -v \"$PWD\"/src:/app/src node-dev\n"
            "docker inspect -f '{{json .Mounts}}' <id>"
        ),
        "good": (
            "A named volume is managed by Docker and persists independently of the container, while a bind mount maps a specific host folder "
            "into the container. I'd use a named volume for database data and a bind mount for editing source code live in development."
        ),
        "mediocre": (
            "Volumes store data managed by Docker and bind mounts use a folder on the host, and they are both used to keep "
            "data outside the container."
        ),
        "weak": "They are the same thing really. I would just keep the database inside the container so it is simple.",
        "wrong": (
            "A bind mount is stored in memory as a tmpfs while a volume is a network share that Docker syncs to the registry. For a database "
            "I would use a bind mount for speed, and for source code I would use a volume pushed with docker push."
        ),
        "offtopic": (
            "I really like it when a team has an open door policy. At weekends I enjoy long road trips and listening to podcasts, and "
            "last month I tried surfing for the first time, which was hilarious."
        ),
        "stuffing": (
            "named volume bind mount -v --mount /var/lib/docker/volumes persist tmpfs docker volume create docker inspect Mounts "
            "permissions host path backup volume mount"
        ),
        "filler": (
            "In Docker storage decisions I would weigh the options thoughtfully, talk with stakeholders and follow best practices, "
            "so that we deliver a robust, scalable and maintainable approach that fits our organisation."
        ),
    },
    {
        "id": "docker-pid1-graceful-shutdown",
        "technology": "Docker",
        "topic": "docker",
        "round_type": "technical",
        "question": "Containers take exactly 10 seconds to stop on docker stop and in-flight requests are dropped. What is happening and how do you fix it?",
        "expert": (
            "docker stop sends SIGTERM to PID 1 and waits ten seconds by default, then sends SIGKILL. A ten second delay "
            "means the process never reacted to SIGTERM. Two typical reasons: the Dockerfile uses shell form, CMD npm start or "
            "CMD ./run.sh, so PID 1 is /bin/sh, which doesn't forward signals to the app; or the app is PID 1 but has no "
            "SIGTERM handler, and PID 1 gets no default signal behaviour in the kernel. The fix is exec form, CMD [\"node\", "
            "\"server.js\"], or 'exec' in the wrapper script, plus a handler that stops accepting connections and drains "
            "in-flight requests. I may add --init, which runs tini, to forward signals and reap zombies. I tune --stop-timeout "
            "and verify docker stop returns promptly with a clean exit code."
        ),
        "expert_terse": (
            "SIGTERM never reaches the app, then SIGKILL after 10s. Use exec-form CMD or exec in the script, add a SIGTERM handler that drains, "
            "use --init (tini), set stop-timeout, and verify."
        ),
        "expert_nonnative": (
            "Docker stop send SIGTERM to the PID 1 and wait 10 seconds, after this it send SIGKILL. So our application is not handling the signal. "
            "Maybe the Dockerfile use shell form, so shell is the PID 1 and it does not pass the signal to the app. I change to exec form, "
            "or use exec in the script. I also add signal handler in the code to finish current requests, and maybe use --init with tini."
        ),
        "expert_typos": (
            "docker stop sends sigterm to pid 1 then sigkill after 10s, so the app is ignoring it. probly shell form CMD so /bin/sh is pid1 and doesnt "
            "forward signals. switch to exec form [\"node\",\"server.js\"] or use exec in the script, add a sigterm handler to drain, try --init (tini)"
        ),
        "expert_cmd": (
            "CMD [\"node\", \"server.js\"]\n"
            "exec \"$@\"   # in entrypoint.sh\n"
            "docker run --init --stop-timeout 30 myapp\n"
            "time docker stop web\n"
            "docker inspect -f '{{.State.ExitCode}}' web"
        ),
        "good": (
            "docker stop sends SIGTERM and then SIGKILL after ten seconds, so the app isn't handling SIGTERM. Likely the CMD is in shell form so "
            "the signal doesn't reach the app. I'd switch to exec form, add a graceful shutdown handler, and test that docker stop returns quickly."
        ),
        "mediocre": (
            "The application is not shutting down properly when Docker asks it to stop, so it needs to handle the stop signal "
            "better in the container."
        ),
        "weak": "Just use docker kill instead of docker stop so it is faster, who cares about the requests.",
        "wrong": (
            "The ten second wait is the Docker network drain period that holds connections open. I would reduce the MTU on the bridge and set "
            "--restart=always, which forces the load balancer to close connections instantly during docker stop."
        ),
        "offtopic": (
            "I think the most important thing at work is having fun with colleagues. I am training for a half marathon this winter, "
            "and on Fridays our team plays table tennis, which is a great way to unwind."
        ),
        "stuffing": (
            "docker stop SIGTERM SIGKILL PID 1 exec-form shell-form CMD ENTRYPOINT tini --init stop-timeout graceful shutdown "
            "signal handler zombie docker stop SIGTERM"
        ),
        "filler": (
            "For container lifecycle issues in Docker I would remain methodical, collaborate with the team and apply recognised best "
            "practices. We want a reliable, scalable and resilient setup, built through clear communication and continuous learning."
        ),
    },
]
