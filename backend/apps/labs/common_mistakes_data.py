"""Common mistakes and their solutions, per technology and fault family. Parsed by common_mistakes.py.

`@technology` starts a technology, `# Family title | pattern` a family, each following line is `mistake => fix`.
The first family of a technology whose pattern is `*` is its general entry, used when no family matches.
"""

DATA = r"""
@linux rhel-linux
# Linux changes in general | *
Changing several things at once, then not knowing which one fixed it => change one thing, re-run the failing command, then go on
Fixing the running system but not the persistent configuration => check what will be read at the next boot (systemctl enable, /etc/fstab, --permanent)
# File permissions and ACLs | permission|chmod|chown|acl|umask|sticky|setgid|suid|shared[- ]dir
Running chmod -R 777 to make the error go away => find the exact user and bit that is missing with namei -l and ls -l, then grant only that
Forgetting execute permission on a parent directory => every directory on the path needs x for the user
Setting an ACL but no default ACL => use setfacl -d as well so new files inherit it
# systemd services | systemd|service|unit|daemon|restart|timer
Editing a unit file and restarting without systemctl daemon-reload => reload first, or systemd keeps the old definition
Starting a service but never enabling it => use systemctl enable --now so it survives a reboot
Reading only systemctl status => journalctl -u <unit> -b holds the actual error line
# Disk space and inodes | disk|space|inode|full|log[- ]?rotat|quota
Deleting a log that a process still holds open => the space is not freed; truncate it, or restart or signal the process (lsof +L1 finds them)
Checking only df -h => df -i shows inode exhaustion, which also reports "No space left on device"
Removing files by hand but leaving the cause => add or fix the logrotate rule so it does not fill again
# LVM and filesystem growth | lvm|volume group|logical volume|extend|resize|pvcreate|swap
Extending the logical volume but not the filesystem => use lvextend -r, or follow with xfs_growfs or resize2fs
Using resize2fs on XFS => XFS grows with xfs_growfs on the mount point and cannot shrink
Forgetting pvcreate and vgextend for the new disk => the volume group has no free extents until the disk is added
# Mounts and fstab | fstab|mount|nfs|autofs|uuid
Rebooting with an untested fstab line => run mount -a first; a bad line can stop the boot
Using /dev/sdX names => use UUID= or LABEL=, device names change between boots
Omitting _netdev or nofail for network filesystems => the boot waits or fails when the server is away
# Networking and DNS | network|dns|resolv|route|interface|nmcli|gateway|ping
Editing /etc/resolv.conf directly => NetworkManager overwrites it; set ipv4.dns with nmcli and re-activate the connection
Changing the connection profile but not applying it => run nmcli con up after nmcli con mod
Testing only with ping => separate the layers: ip route for routing, dig for names, ss -ltnp and curl for the service
# Firewall | firewall|iptables|nft|port blocked|zone
Adding a rule without --permanent, or with it and no reload => use --permanent and then firewall-cmd --reload
Opening the port in the wrong zone => check firewall-cmd --get-active-zones first
# SELinux | selinux|context|avc|restorecon|semanage|boolean
Turning SELinux off instead of fixing the label => read ausearch -m avc, then use semanage fcontext plus restorecon, or the right boolean
Using chcon for a permanent fix => chcon is lost on relabel; record the rule with semanage fcontext
# Scheduled jobs | cron|at job|scheduled|anacron
Assuming cron has your shell's PATH => use absolute paths or set PATH in the crontab
Discarding output => log stdout and stderr so a silent failure can be seen
Putting a user column in a user crontab, or leaving it out of /etc/cron.d => only system crontabs have the user field
# Users, sudo and passwords | user|group|sudo|passw|account|chage|locked|login
Using usermod -G without -a => it replaces all supplementary groups; use usermod -aG
Editing sudoers without visudo -c => a syntax error locks sudo for everyone
Unlocking a password but not an expired account => check chage -l and faillock as well
# SSH access | ssh|authorized_keys|sshd|key
Loose modes on ~/.ssh => the directory must be 700 and authorized_keys 600, owned by the user
Restarting sshd without testing => run sshd -t first and keep the current session open
# Boot and kernel | boot|grub|initramfs|kernel|mbr|rescue|module
Editing grub.cfg by hand => change /etc/default/grub or use grubby, then regenerate
Updating the kernel without a fallback => confirm the previous entry still boots before removing it
Loading a module with modprobe only => add it under /etc/modules-load.d to keep it
# Processes and performance | process|cpu|memory|load|oom|performance|zombie|runaway|limit
Killing with -9 first => send TERM and give the process time to clean up
Raising a limit with ulimit in your shell => services take limits from the unit (LimitNOFILE=), not your session
# Packages and repositories | dnf|package|repo|rpm|subscription|yum|apt|module stream
Forcing with rpm --nodeps => resolve the dependency through dnf so the database stays consistent
Disabling gpgcheck to get past a signature error => import the right key and fix the repo definition
# Time synchronisation | time|chrony|ntp|clock
Setting the clock by hand while chrony is running => fix the server line, restart chronyd and check chronyc sources
# Certificates and TLS | certificate|tls|ssl|https
Replacing the certificate without the intermediate chain => serve the full chain and reload the service
Leaving a key world readable => private keys need mode 600 and the right owner

@shell-script
# Shell scripting | *
Testing only the happy path => try an empty argument, a missing file and a name with spaces
Not checking exit status => use set -euo pipefail or test each command that can fail
# Quoting and word splitting | quot|space|glob|split|variable|expansion|array
Writing $var unquoted => use "$var" and "$@" so spaces and globs do not split values
Looping over $(ls) => use a glob or while IFS= read -r
# Exit codes and error handling | exit|error|status|trap|cleanup|temp|signal|errexit
Ending with a command that succeeds after a failure => save $? or exit explicitly with a non-zero code
Creating temporary files with fixed names => use mktemp and remove it from a trap on EXIT
# Arguments and options | argument|option|getopts|flag|usage|args
Using $1 without checking it => validate the count and print usage to standard error with a non-zero exit
Forgetting shift after getopts => shift $((OPTIND-1)) before reading positional arguments
# Loops and text processing | loop|pipe|read|parse|csv|count|sort|awk|sed|log
Setting a variable inside a pipeline loop and reading it outside => the loop runs in a subshell; redirect into the loop instead
Parsing fields with cut on repeated spaces => use awk, which collapses runs of blanks
# Scheduled and safe automation | cron|schedul|lock|delete|purge|dry|idempot|secret|backup
Deleting with a possibly empty variable => use "${dir:?}" and offer a dry run
Allowing two copies to run => take a lock with flock or mkdir and release it on exit

@docker
# Containers in general | *
Changing a running container and expecting it to persist => change the image or compose file and recreate
Looking only at docker ps => docker ps -a, docker logs and docker inspect show why it stopped
# Dockerfile and build | build|dockerfile|layer|cache|multi|image size|context|stage
Copying the whole context before installing dependencies => copy the manifest first so the cache is reused
Using the latest tag => pin a version or digest
Leaving secrets or build tools in the final layer => use build secrets and a multi-stage build
# Ports and networking | port|network|publish|bind|dns|resolve|connect|gateway
Listening on 127.0.0.1 inside the container => bind 0.0.0.0, then publish the port
Using the default bridge and expecting name resolution => put services on a user-defined network
Confusing host:container order in -p => the host port is on the left
# Volumes and data | volume|data|mount|persist|database|backup
Storing data in the container layer => use a named volume or it is lost on removal
Bind mounting over a directory the image populated => the host content hides it; check ownership and UID
# Health, restarts and resources | health|restart|oom|memory|cpu|limit|exit|crash|loop
Raising limits without reading why it exited => check docker inspect for OOMKilled and the exit code
Using depends_on alone for startup order => add a healthcheck and condition: service_healthy
# Container security | root|privileged|secur|secret|capabilit|socket|exposed|user
Running as root or --privileged to fix a permission error => set USER, fix ownership and add only the needed capability
Mounting the Docker socket into a container => that is root on the host; remove it or proxy it with limits
# Registry and daemon | registry|push|pull|login|daemon|tag|log driver|disk
Pushing without retagging for the registry => tag as registry/repo:version first
Leaving logs unbounded => set max-size and max-file in the logging options

@kubernetes
# Kubernetes changes in general | *
Editing a pod instead of its controller => change the Deployment or StatefulSet; a new pod replaces your edit
Skipping events => kubectl describe and kubectl get events usually name the cause
# Pods not starting | crash|image|pull|command|loop|pending|oom|init|probe|ready
Reading current logs of a crash loop only => use kubectl logs --previous
Making a liveness probe check a dependency => that restarts healthy pods; use readiness for dependencies
Setting requests larger than any node has free => check kubectl describe node before raising them
# Services and ingress | service|endpoint|ingress|port|selector|dns|network ?polic|gateway
Selector labels that do not match the pods => compare kubectl get endpoints with the pod labels
Mixing up port and targetPort => targetPort is what the container listens on
Adding a deny policy and forgetting DNS => allow egress to kube-dns on port 53
# Configuration and secrets | configmap|secret|env|config
Updating a ConfigMap and expecting env vars to change => restart the workload with kubectl rollout restart
Treating base64 as encryption => restrict Secrets with RBAC and encrypt at rest
# RBAC and security | rbac|forbidden|role|serviceaccount|token|securitycontext|root|admission|quota
Granting cluster-admin to silence a Forbidden error => read the verb, resource and namespace in the message and grant just that
Binding the role in the wrong namespace => RoleBinding applies only where it is created
# Storage | volume|pvc|claim|storage ?class|persistent
Deleting a claim to make it bind => check the reclaim policy first, the data may go with it
Requesting an access mode the class cannot give => ReadWriteOnce volumes cannot be shared across nodes
# Rollouts and scaling | rollout|rolling|rollback|scale|hpa|autoscal|replica|disruption|helm|upgrade
Autoscaling on CPU with no requests set => the HPA needs requests to compute utilisation
Fixing a bad release by hand => use rollout undo or helm rollback, then correct the source
# Nodes and scheduling | node|taint|toleration|affinity|drain|cordon|kubelet|schedul
Draining without checking disruption budgets => the drain blocks; check kubectl get pdb
Leaving a node cordoned after maintenance => uncordon it and confirm pods land

@ansible
# Ansible in general | *
Running against every host to test => use --check --diff and --limit first
Fixing the host by hand => put the change in the playbook or the next run reverts or duplicates it
# Idempotency and modules | idempot|command|shell|changed|append|duplicate|restart|handler
Using shell where a module exists => modules report change correctly; else set changed_when or creates
Appending with >> in a task => use lineinfile or blockinfile so reruns do not duplicate
Restarting a service in every run => notify a handler instead
# Variables and templates | variable|template|jinja|fact|default|precedence|condition|when|loop
Expecting group_vars to beat extra vars => extra vars have the highest precedence
Comparing a string fact to a number => convert with | int
# Inventory and connections | inventory|host|connect|ssh|unreachable|become|privilege|connection
Reading UNREACHABLE as a task error => fix user, key, address or port before looking at tasks
Forgetting become => privileged tasks need become: true
# Roles and dependencies | role|galaxy|collection|dependency|requirement|include|import
Installing without pinned versions => pin them in requirements.yml
Mixing include and import when tags matter => import is static and inherits tags, include is dynamic
# Vault and secrets | vault|secret|password|no_log|credential
Committing plain secrets => encrypt with ansible-vault and add no_log to tasks that handle them
# Errors and rolling updates | error|fail|rolling|serial|block|rescue|ignore|retry|health
Using ignore_errors to get a green run => state the real failure with failed_when, or handle it in rescue
Updating all hosts at once => use serial and max_fail_percentage with a health check
# Automation controller | awx|tower|job template|controller|project|workflow|schedule|survey
Changing the playbook but not syncing the project => sync before launching
Picking the wrong inventory or credential on the template => check both on the job template

@terraform
# Terraform in general | *
Applying without reading the plan => look for destroy and replace before approving
Changing resources in the console => import or revert so state and code agree
# State and backends | state|backend|lock|import|unmanaged|hand|drift
Creating a resource that already exists => write the block and use terraform import
Force-unlocking while another run is active => confirm no run holds the lock first
# Refactoring and addresses | moved|rename|module|refactor|count|for_each|keyed|address
Renaming without a moved block => Terraform destroys and recreates; declare the move
Using count over a list that changes => removing an item shifts every index; use for_each with stable keys
# Variables, outputs and types | variable|output|type|local|validation|interpolat|tfvars
Editing defaults when a tfvars file overrides them => check which value wins with terraform plan
Printing secrets in outputs => mark them sensitive
# Network exposure and encryption | public|open|internet|ssh|encrypt|kms|bucket|secur|acl
Leaving 0.0.0.0/0 while adding a narrower rule => remove the wide rule, rules add up
Turning on encryption without checking replacement => some attributes force a new resource; read the plan
# Lifecycle and protection | destroy|lifecycle|prevent|replace|delete|version|retention|backup
Relying on backups you never enabled => set retention and versioning in code, and prevent_destroy on data
# Cost and sizing | cost|size|instance|undersized|tag
Resizing outside Terraform => the next apply reverts it; change the code

@aws
# AWS changes in general | *
Fixing in the wrong Region or account => check aws sts get-caller-identity and --region first
# IAM and access | iam|role|policy|accessdenied|permission|assume|credential|user
Adding AdministratorAccess to clear AccessDenied => add the action and resource named in the error
Forgetting an explicit Deny wins => look for denies in SCPs, boundaries and resource policies
# VPC networking | vpc|security group|nacl|route|internet|subnet|ssh|port|endpoint|nat
Opening a security group but not the network ACL => ACLs are stateless and need both directions
Adding a public IP without a route to an internet gateway => the subnet route table must send 0.0.0.0/0 there
# S3 and storage | s3|bucket|object|volume|ebs|snapshot|lifecycle|encrypt
Removing a public ACL but leaving a public bucket policy => turn on Block Public Access
Snapshotting after a risky change => take it before
# Compute and load balancing | ec2|instance|auto ?scal|asg|load balanc|target|health|launch
Editing instances in an Auto Scaling group => change the launch template and refresh
Ignoring the health check path => unhealthy targets are usually the wrong path, port or security group
# Databases | rds|database|dynamo|aurora|replica
Treating Multi-AZ as a backup => it copies mistakes; keep automated backups and point-in-time recovery
# Serverless and messaging | lambda|function|queue|sqs|sns|api gateway|messages|integration|event
Visibility timeout shorter than the function timeout => messages are processed twice; make it longer
Having no dead-letter queue => poison messages retry forever
# Monitoring and cost | cloudwatch|alarm|log|cost|billed|budget|trail
Deleting unattached resources without checking owners => confirm by tag and snapshot first
# Containers on AWS | eks|ecs|pod|node|fargate
Looking only at pods when they are Pending => check node capacity, taints and the node group limits

@azure
# Azure changes in general | *
Working in the wrong subscription => check az account show before changing anything
# Virtual network and NSGs | nsg|network|subnet|route|peer|outbound|internet|ssh|private endpoint|dns
Adding an Allow with a higher priority number than the Deny => lower numbers are evaluated first
Peering in one direction only => create and check both peerings
# Identity and access | role|rbac|identity|owner|access|account|entra|group|key vault|secret
Granting Owner at subscription scope => grant the narrow role at the resource or group scope
Giving management-plane access and expecting data access => blob and secret reads need data roles
# Storage accounts | storage|blob|anonymous|key|sas|https|tls
Sharing account keys => use a managed identity or a short-lived SAS
# Compute and disks | vm|disk|cpu|stopped|deallocat|size|image|availability
Stopping the VM from inside the guest => it stays billed until deallocated
Deleting a VM and leaving disks and IPs => remove or keep them deliberately
# Load balancing and apps | load balanc|app service|container|probe|health|https|web
Health probe on a path that needs sign-in => the backend is marked down; probe an open health path
# Monitoring, backup and governance | alert|monitor|backup|policy|lock|tag|cost|diagnostic
Creating an alert with no action group => nobody is told

@gcp
# Google Cloud changes in general | *
Acting on the wrong project => check gcloud config get-value project
# VPC and firewall | firewall|vpc|subnet|ssh|route|nat|private|reach|internet|tag
Writing a rule for a tag or service account the VM does not have => check the target against the instance
Expecting private VMs to reach the internet without Cloud NAT => add NAT, or Private Google Access for Google APIs
# IAM and service accounts | iam|account|role|contractor|key|permission|identity
Using the default service account with Editor => attach a dedicated account with only the needed roles
Downloading keys for workloads => use attached identities
# Storage | bucket|object|storage|public|lifecycle
Removing allUsers from objects but not the bucket binding => check the bucket IAM policy and enforce public access prevention
# Compute and disks | vm|disk|snapshot|instance|undersized|machine|image|render
Resizing the disk and not the filesystem => grow the partition and filesystem inside the guest
# GKE | gke|cluster|pod|node|kube
Changing node settings on existing nodes by hand => update the node pool
# Databases | sql|database|replica|backup
Authorising 0.0.0.0/0 to reach Cloud SQL => use private IP or the Auth Proxy
# Monitoring and billing | alert|monitor|log|cost|budget|queue|export
Alerting on one instance when the group scales => alert on the group metric

@openstack
# OpenStack changes in general | *
Sourcing the wrong project's credentials => check openstack token issue and OS_PROJECT_NAME
# Compute scheduling | server|flavor|hypervisor|nova|compute|instance|host|launch|valid host
Retrying a failed launch unchanged => read the fault with server show and check free capacity and service state
# Networking | network|router|floating|subnet|port|neutron|public|address
Assigning a floating IP when the router has no external gateway => set the gateway and attach the subnet first
# Security groups and keys | security group|rule|key|ssh|leaked
Opening all ports from 0.0.0.0/0 => limit port and source; delete leaked key pairs
# Volumes and images | volume|cinder|snapshot|glance|image|attach|full
Deleting a volume or server before snapshotting it => snapshot first
# Identity and quotas | keystone|user|role|project|quota|domain
Raising quota without cleaning up orphans => find unused volumes and addresses first
# Heat stacks | heat|stack|template
Editing resources a stack owns => update the stack instead

@vmware
# vSphere changes in general | *
Making a change on the wrong VM or host => confirm the object and its recent tasks and events first
# Hosts and clusters | host|maintenance|disconnected|ha|cluster|reconnect
Rebooting a host with VMs still on it => enter maintenance mode and migrate first
# DRS and resources | drs|resource|cpu|memory|reservation|pool|ballooning|contention
Large reservations that block HA admission => reserve only what must be guaranteed
# Datastores and snapshots | datastore|snapshot|storage|consolidat|disk|full
Keeping snapshots as backups => delete or consolidate them; they grow until the datastore fills
Deleting delta files by hand => use the snapshot manager
# Networking | network|port ?group|adapter|nic|vlan|vswitch|vmotion
Connecting the adapter but leaving the wrong port group or VLAN => check both
# VM configuration and tools | tools|firmware|uefi|bios|power|iso|hardware|option
Changing firmware type on an installed guest => it may not boot; match what it was installed with
# Accounts, time and services | account|permission|rights|ssh|ntp|service|daemon|lockdown|alarm
Granting Administrator at the root => assign a narrow role on the object that needs it
Leaving SSH and the shell enabled after troubleshooting => stop them and set the policy to manual

@windows
# Windows administration in general | *
Changing settings before reading Event Viewer => Get-WinEvent usually names the failing component
# Active Directory and accounts | account|user|password|lockout|domain|group|kerberos|expired|locked
Unlocking without finding the source of bad passwords => find the caller computer in the security log or it locks again
Granting by adding to Domain Admins => use a role group with only the needed rights
# DNS and DHCP | dns|dhcp|scope|forwarder|lease|resolve
Fixing the server record but not clearing caches => clear the server and client DNS caches
Changing a scope without renewing a client => test with ipconfig /renew
# Services and tasks | service|task|scheduled|startup
Starting a service but leaving start type Manual or Disabled => set it to Automatic
Running a task as a person's account => use a service account and check "Log on as a batch job"
# Firewall, antivirus and hardening | firewall|antivirus|defender|inbound|policy|audit|secur
Disabling the firewall to test and leaving it off => add the specific rule
# File shares and permissions | share|ntfs|permission|access|print|profile
Checking share permissions only => effective access is the more restrictive of share and NTFS
# Time, updates and system | time|ntp|update|disk|full|registry|patch|boot
Ignoring clock skew => Kerberos fails beyond five minutes

@networking
# Network troubleshooting in general | *
Changing before looking => capture show output first so you can compare and roll back
Forgetting to save => copy running-config startup-config
# VLANs and trunks | vlan|trunk|switchport|access port|native|etherchannel|channel
Leaving a VLAN off the allowed list => check show interfaces trunk
Mismatched native VLAN or channel settings on the two ends => configure both ends the same
Using switchport trunk allowed vlan without "add" => it replaces the list
# OSPF | ospf|adjacency|neighbor|area
Mismatched area, timers, MTU or authentication => compare show ip ospf interface on both ends
Leaving passive-interface on a link that needs a neighbour => no hellos are sent
# BGP | bgp|peer|autonomous|prefix
Wrong remote AS or update source => check show bgp neighbors for the state and reason
Expecting a network statement to create a route => the exact prefix must already be in the table
# Static routing and gateways | route|static|gateway|default|hsrp|vrrp|standby
Adding the forward route only => the far side needs a route back
# DHCP | dhcp|helper|lease|pool
No ip helper-address on the client's gateway => broadcasts do not cross routers
# ACLs, NAT and firewall | acl|access-list|firewall|nat|filter|permit|deny|vpn|tunnel
Forgetting the implicit deny => add explicit permits, specific entries first
Applying the ACL in the wrong direction => verify with the hit counters
# DNS, NTP and management | dns|ntp|time|ssh|snmp|syslog|management
Leaving telnet enabled after adding SSH => transport input ssh on the vty lines
# Links and interfaces | interface|down|shut|duplex|mtu|link|cable|uplink
Missing an administratively down port => no shutdown, then confirm line protocol up

@nmap
# Scanning and reporting | *
Recording what you expect rather than what a scan showed => record only results from your own scan output
# Host and port discovery | host|ping|discover|port|sweep|asset|unapproved
Concluding a host is down because it ignores ping => use -Pn
Scanning only the default 1000 ports => use -p- when a service is expected on an odd port
# Service and version detection | version|service|banner|odd port|console|web|http
Trusting the port number => use -sV to see what really listens
# UDP services | udp|snmp|community|dns|ntp
Running a TCP scan for a UDP service => use -sU, and read open|filtered as unconfirmed
# NSE checks | script|anonymous|tls|certificate|authentication|default|expired|vulnerab
Running intrusive scripts without permission => run the named safe script against the authorised target only
# Filtering and firewalls | filter|firewall|closed|decoy|timing
Treating filtered as closed => filtered means no answer got back; say so in the report

@wireshark
# Capture analysis | *
Answering from one packet => follow the whole stream before concluding
Mixing up capture and display filter syntax => display filters use ip.addr == x, capture filters use host x
# DNS and DHCP | dns|dhcp|resolver|lease|name
Looking only at queries => compare responses by rcode and timing, and look for queries with no answer
# TCP behaviour | tcp|reset|retransmi|window|zero|handshake|syn|refused|slow|upload|download
Calling every retransmission packet loss => check for zero window and who stops acknowledging
Mixing up which side reset => check the source address of the RST
# TLS and certificates | tls|certificate|version|cipher|alert
Ignoring the TLS alert => it names why the handshake failed
# LAN problems | arp|duplicate|lan|storm|icmp|mtu|route
Filtering by IP only for ARP faults => compare the MAC addresses claiming the address
# HTTP and application | http|request|server|page|application|data
Blaming the network for a slow response => measure http.time against the TCP round trip

@security
# Hardening in general | *
Removing access without checking who depends on it => verify the legitimate use still works after the change
# Passwords and login protection | password|login|guess|ban|fail2ban|lockout|mfa|brute
Banning with no allow list => exclude your management addresses
Storing passwords with a fast hash => use a slow salted hash such as scrypt, bcrypt or argon2
# Privilege and file permissions | sudo|setuid|privilege|permission|writable|root|capabilit|free
Allowing sudo to an editor or interpreter => that is a root shell; grant exact commands or sudoedit
Fixing one world-writable file and not its directory => check the whole path
# Network exposure | firewall|port|world|exposed|open|bind|reachable|ssh
Adding a restrictive rule while the broad one remains => delete the broad rule
# TLS and certificates | tls|ssl|certificate|https|cipher|weak
Leaving old protocol versions enabled => allow TLS 1.2 and 1.3 only and test the service
# Injection and web code | injection|sql|xss|script|path|traversal|ssrf|deserial|input|command
Blocking bad characters => use parameterised queries, argument lists and output encoding
# Secrets and data access | secret|key|token|grant|database|cloud|credential
Deleting a leaked secret from the file only => rotate it, history still has it
# Auditing and integrity | audit|log|integrity|kernel|container|protection
Adding audit rules that are lost at reboot => put them under /etc/audit/rules.d and load them

@soc
# Investigation and detection work | *
Closing on the first matching line => build the timeline and record the evidence that supports it
# Log parsing and fields | pars|field|log|source|ingest|format|timestamp|time
Comparing timestamps in different time zones => normalise to UTC first
# Detection rules | rule|detect|fires|threshold|brute|beacon|tunnel|travel|never
Matching one literal string => match behaviour, then test with both attack and benign samples
# Noise and suppression | suppress|false|noise|tier|allow|exception
Suppressing by rule name => scope the suppression to host, user and time, and give it an end date
# Triage and response | incident|triage|contain|block|isolat|phishing|ransom|evidence|order|response
Wiping or rebooting before collecting evidence => isolate first, then collect
Blocking an address without checking what else uses it => confirm it is not a shared or internal service
# Privileged changes | privileged|group|key|change|account|cloud|delete
Treating an admin action as normal without a change record => confirm with the owner

@devsecops-supplychain
# Supply chain gates | *
Making a gate pass by ignoring its exit code => the gate must fail the job
# Dependencies | depend|pin|package|install|lock|typosquat|registry|resolve|version
Pinning a version without a hash or lock file => commit the lock file and install from it
Adding a public index next to the private one => internal names can be taken over
# Images and base layers | image|base|layer|dockerfile|tag|root
Pinning a tag only => pin the digest
# Scanning | scan|vulnerab|cve|trivy|severity|ignore
Ignoring a finding for ever => give every exception a reason and expiry
# Signing, provenance and SBOM | sign|cosign|provenance|attest|sbom|slsa|verify
Signing without verifying at deploy => enforce verification at admission with the expected identity
# Secrets and cloud identity | secret|token|oidc|lived|credential|key
Trusting every branch in an OIDC condition => restrict the subject to the repository and ref
# Pipeline and runtime policy | pipeline|workflow|admission|policy|privileged|runtime|untrusted|detection
Running untrusted pull request code with secrets => separate the jobs and grant least permissions

@devops
# Delivery pipelines | *
Fixing by re-running until green => find which step is non-deterministic
# Build, test and dependencies | build|test|cache|dependency|matrix|artifact
Caching without the lock file in the key => stale dependencies are restored
# Release and rollback | release|deploy|rollback|traffic|health|balancer|blue|canary|migration
Shifting traffic before readiness passes => gate on a health check
Having no tested rollback => keep the previous artifact and practise the switch
# Infrastructure state | terraform|state|lock|plan|apply|approval
Applying a different plan from the one reviewed => apply the saved plan file
# Secrets and permissions | secret|password|token|credential|permission
Printing secrets in job output => use masked secrets and least privilege
# Registry and versions | registry|tag|version|image
Overwriting a released tag => publish a new immutable tag
# Monitoring and alerting | alert|monitor|log|nobody|hang|timeout
Jobs without timeouts or alerts => set a timeout and notify an owner

@gitops
# GitOps changes | *
Fixing the cluster by hand => commit the change; the controller reverts manual edits
# Sync and health | sync|health|stuck|failed|order|wave|hook|depend
Forcing a sync repeatedly => read the failing resource's event and order dependencies with sync waves or dependsOn
# Sources and tracking | source|branch|tag|path|repository|revision|webhook
Tracking a moving branch in production => pin a tag or revision
# Drift, pruning and deletion | prune|delet|drift|manual|behind|ignore|self
Enabling prune without protecting stateful objects => annotate them or set a deletion policy
# Secrets | secret|encrypt|sops|seal
Committing a plain Secret => encrypt it and rotate anything already pushed
# Helm and overlays | helm|overlay|kustomize|values|chart|image
Editing the base for one environment => change that environment's overlay or values

@prometheus
# Monitoring configuration | *
Reloading without validating => run promtool check config or check rules first
# Scrape targets | target|scrape|exporter|port|path|down|job|discover
Scraping the application port instead of the metrics endpoint => check the Targets page error and metrics_path
# Alert rules | alert|rule|for|threshold|pending|fire
No for: clause on noisy signals => require the condition to hold before paging
Using a raw counter => use rate() or increase() over a window
# PromQL and recording rules | recording|query|promql|sum|aggregat|rate|histogram
Summing before rate => take rate first, then sum
Dropping le in a histogram_quantile => keep le in the by clause
# Alertmanager routing | route|alertmanager|receiver|silence|inhibit|webhook|group
Child route ordered after a broader one => the first match wins unless continue is set
# Labels, relabelling and cardinality | label|relabel|cardinality|memory|limit|series
Labelling with IDs or addresses => series explode; drop the label
# TLS and authentication | tls|certificate|auth|secur
Skipping certificate verification => configure the CA instead

@grafana
# Dashboards in general | *
Editing a provisioned object in the UI => change the provisioning source or it is overwritten
# Data sources | data ?source|connection|url|proxy|tls|auth
Using localhost from the Grafana server => give an address the server can reach
# Panels and queries | panel|query|metric|empty|threshold|unit|variable|library
Hard-coding an instance => use a dashboard variable
Wrong unit => set the unit so thresholds mean what they say
# Alerting | alert|pending|no ?data|severity|evaluation
Treating no data as OK => set the no-data and error states deliberately
# Contact points and policies | contact|notification|policy|mute|slack|webhook|page|route|team
Creating a contact point that no policy routes to => check the policy tree matchers and order
Leaving a mute timing that covers working hours => check its time zone
# Access | folder|permission|team|access|key|token
Giving Admin to share a dashboard => grant Viewer on the folder

@opentelemetry
# Collector pipelines in general | *
Defining a component but not adding it to a pipeline => it does nothing until listed under service
# Receivers and endpoints | receiver|port|endpoint|localhost|otlp|connect|refused
Using 4317 for HTTP or 4318 for gRPC => match protocol and port
Binding to localhost in a container => bind an address clients can reach
# Processors | processor|batch|memory|limiter|sampl|filter|transform
Putting memory_limiter late => it must be first; batch goes near the end
# Exporters and back ends | export|backend|tempo|prometheus|tls|header|auth
Ignoring exporter errors in the collector log => they say whether it is TLS, auth or address
# Sensitive data | address|customer|email|pii|redact|attribute|stored
Deleting PII in the back end => remove or hash it in the collector before export
# Context and instrumentation | context|trace|span|propagat|service name|resource
Missing service.name or propagation headers => traces arrive broken or unnamed
# Health and reliability | health|queue|retry|drop|ready
Disabling retry and queue => data is lost during a short outage

@service-mesh
# Mesh configuration | *
Applying config without analysing it => run istioctl analyze or linkerd check
# Sidecar injection | sidecar|inject|proxy|plaintext
Labelling the namespace and not restarting pods => injection happens at pod creation
# Routing and subsets | route|virtualservice|destinationrule|subset|canary|weight|shadow|header|match
Referring to a subset no DestinationRule defines => requests return 503
Putting the catch-all route first => specific matches must come before it
# mTLS and authorisation | mtls|tls|policy|deny|authori|audit|identity
Switching to STRICT while clients have no sidecar => use PERMISSIVE during migration
An ALLOW policy that omits legitimate callers => everything not listed is denied
# Gateways | gateway|ingress|egress|host|shop
Host names that differ between Gateway and VirtualService => they must match
# Resilience | retry|timeout|circuit|outlier|chaos|fault|fail
Stacking retries at several layers => set an overall timeout and retry idempotent calls only

@gpu
# GPU node troubleshooting | *
Restarting the job before checking the node => start with nvidia-smi, dmesg and XID messages
# Driver and CUDA | driver|cuda|module|version|mismatch|toolkit|kernel
Installing a CUDA build newer than the driver supports => check the compatibility before upgrading
Updating the kernel without rebuilding the module => confirm dkms status
# Containers and Kubernetes | container|docker|runtime|kubernetes|device plugin|cdi
Installing the toolkit without configuring the runtime => run nvidia-ctk runtime configure and restart the runtime
# Memory and serving | memory|oom|batch|vllm|triton|serving|model|load|utilisation|token
Setting memory fraction to use everything => leave headroom for the KV cache growth and other processes
Loading the wrong model path or revision => check the server log at startup
# Multi-GPU and fabric | nccl|nvlink|fabric|multi|interconnect|pcie|infiniband|topology
Running training while Fabric Manager is down => check the service and rerun a bandwidth test
# Thermals, power and ECC | thermal|power|temperature|fan|ecc|xid|throttl|dcgm|error
Returning a GPU with uncorrectable errors to service => drain, run diagnostics and replace

@ai-infra
# AI infrastructure in general | *
Changing production nodes without draining them => drain, fix, verify, then return to the pool
# Provisioning and images | pxe|maas|lxd|packer|image|commission|deploy|kernel|hwe
Rebuilding repeatedly without reading the commissioning log => the failed script names the cause
# BMC and hardware | bmc|ipmi|fan|thermal|dimm|disk|power|hardware|quarantine
Returning a node before the fault clears => check sensors and the event log
# Networking and addresses | nic|address|network|duplicate|nfs|vlan|storage
Reusing an address held by stale records => find the owner before assigning
# Model serving | vllm|triton|serving|model|cache|load|llm|render
Sizing on GPU count alone => compute memory for weights plus KV cache
# Scheduling and cluster | slurm|kube|operator|queue|pool|job|hpc|node
Oversubscribing a pool => match requests to real GPU resources
# Automation and access | awx|ansible|automation|password|locked|account|secur
Sharing one admin BMC account => use per-role accounts and rotate leaked ones

@baremetal
# Server lifecycle | *
Power cycling as the first step => read the system event log and sensors first
# Out-of-band management | bmc|ipmi|password|privilege|user|lan
Changing BMC network settings remotely without a second path => verify before closing the session
# Boot and provisioning | pxe|boot|commission|maas|kernel|image|deploy|firmware
Leaving the boot order on network => set it back after provisioning
# Disks and RAID | disk|raid|storage|ceph|smart|erase|data|pool
Pulling a disk without identifying it => light the locate LED and confirm the serial
Releasing a machine without erasing => wipe before reassigning
# Thermal and power | fan|thermal|temperature|power|psu
Ignoring a single failed fan => fix it before the others compensate and fail
# Network interfaces | nic|network|vlan|address|link|bond
Fixing the OS config when the switch port is wrong => check link and VLAN on both ends

@datacenter
# Data hall work | *
Acting on a name without verifying the unit => match asset tag, rack and U position first
# Power | power|pdu|ups|supply|breaker|tripped|circuit|feed
Resetting a breaker without reducing load => find why it tripped
Putting both supplies on one feed => split A and B
# Cooling | cooling|thermal|temperature|airflow|crac|hot|fan
Leaving blanking panels out => hot air recirculates
# Cabling and network | cabl|fiber|switch|port|link|network|unreachable|lan
Replacing hardware before reseating and checking the patch record => trace the path end to end
# Server parts | dimm|memory|disk|idrac|bios|part|swap|replace|gpu
Swapping parts without ESD protection or power isolation => follow the service procedure and record the serial
# Storage and applications | storage|lun|nfs|app|service|node
Declaring done when the hardware is green => verify the application that depends on it

@netapp
# ONTAP administration | *
Working on the wrong SVM or volume => confirm with the show command and give -vserver explicitly
# Capacity and snapshots | full|space|grow|snapshot|autodelete|autosize|aggr|capacity
Deleting snapshots blindly to make room => SnapMirror base snapshots are needed; use autodelete or grow
# NFS and SMB access | nfs|smb|cifs|export|mount|share|access|permission
Changing permissions when the export policy rejects the client => check the matching rule first
# SAN and LUNs | lun|igroup|iscsi|fc|initiator|map
Mapping to the wrong initiator or an offline volume => check the IQN and the volume state
# Replication and protection | snapmirror|mirror|dr|backup|vault|break|resync|site
Resyncing in the wrong direction => that overwrites the newer data; confirm source and destination
# Availability and performance | node|takeover|giveback|failover|degraded|disk|qos|down
Forcing giveback while a fault remains => clear the cause first

@dellemc
# Storage administration | *
Changing masking or mappings without recording the current state => list it first
# Host connectivity | host|lun|iscsi|initiator|mapping|zoning|path|multipath|masking|esxi
Presenting a volume before the initiator is registered => register, map, then rescan
Accepting a single path => confirm all expected paths
# Capacity | capacity|pool|thin|srp|full|provision|domain
Overcommitting thin pools without alerts => set thresholds and expand early
# Snapshots, replication and backup | snapshot|snapvx|replica|srdf|copy|backup|data domain|retention
Restoring over production to test => link a copy to a test host instead
# Hardware and alerts | idrac|drive|hardware|alert|fan|maintenance|firmware
Updating firmware without health checks => confirm redundancy first

@commvault
# Backup administration | *
Re-running a failed job without reading its log => the failure reason is in the job details
# MediaAgent, libraries and dedupe | library|mediaagent|ddb|disk|media|tape|mount path|space
Deleting files in the disk library by hand => age data through the software
# Policies and retention | policy|retention|aux|copy|schedule|plan|expired|forever
Extending retention without capacity => check space; aged data needs both days and cycles
# Clients and agents | client|subclient|agent|discovery|install|vmware|database
Excluding too much in subclient filters => verify content with a preview
# Restore | restore|recover|point in time|overwrite
Never testing restores => restore to an alternate location and compare
# CommServe and reporting | commserve|alert|report|service|cloud
Protecting clients but not the CommServe database => schedule its DR backup

@peoplesoft
# PeopleSoft administration | *
Bouncing everything at once => identify the failing domain first
# Process Scheduler and reports | process|scheduler|report|queue|run control|recurrence|nvision|distribution
Re-queuing without checking the server definition => confirm the server is up and runs that category
# Application and web domains | domain|web|jvm|heap|server|tuxedo|sign
Changing configuration without restarting the domain => apply and bounce it
# Security | user|permission|role|row|security|profile
Granting a broad permission list => add only the needed list and test as that user
# Integration Broker | integration|routing|message|node|gateway|broker|sync
Activating the service but not the routing or queue => check all three
# Database and tablespace | tablespace|database|query|sql|datafile|full
Letting autoextend hide growth => monitor and purge
# Approvals and configuration | workflow|approval|setid|control|business unit|tree
Changing setup for one business unit at the SetID level => check which units share it

@mysql database
# MySQL operations | *
Running UPDATE or DELETE without testing the WHERE => SELECT with the same condition first, inside a transaction
# Indexes and slow queries | index|slow|explain|query|scan|performance|page
Wrapping an indexed column in a function => the index is not used; compare the bare column to a range
Indexing columns in the wrong order => equality columns first, then range
# Joins, grouping and counting | join|group|count|report|sum|duplicate|null|distinct
Joining two one-to-many tables then summing => rows multiply; aggregate first
Using COUNT(column) when you mean rows => NULLs are not counted
Filtering an outer joined table in WHERE => it becomes an inner join; move it to ON
# Dates and time | date|time|month|day|dst|between|week
Using BETWEEN up to the last day => use >= start and < next start
# Transactions and locking | lock|transaction|deadlock|isolation|connection|kill
Holding transactions open while the application waits => commit early and take locks in one order
# Users and privileges | grant|privilege|user|password|secur
GRANT ALL on *.* => grant the needed privileges on the schema and limit the host
# Replication, backup and configuration | replica|backup|restore|binlog|config|variable|charset
Skipping replication errors => fix the cause or rebuild the replica
Setting a variable at runtime only => persist it in the configuration

@postgresql
# PostgreSQL operations | *
Testing fixes directly on data => wrap them in BEGIN and check before COMMIT
# Indexes and plans | index|slow|explain|query|vacuum|analy|performance|bloat
Judging a plan without ANALYZE => use EXPLAIN ANALYZE and refresh statistics
Creating an index on a busy table without CONCURRENTLY => writes block
# Joins, aggregation and NULLs | join|group|count|null|distinct|window|report
Using NOT IN with a subquery that returns NULL => use NOT EXISTS
# Dates and time zones | date|time|zone|month|between
Using timestamp without time zone for events => use timestamptz and half-open ranges
# Roles and access | role|grant|privilege|password|hba|login|owner
Granting on existing tables only => set default privileges for future ones
Editing pg_hba.conf without reload => rules apply in order, then reload
# Connections and locks | connection|lock|deadlock|idle|transaction|kill
Terminating backends repeatedly => fix the idle-in-transaction source and set a timeout
# WAL, replication and backup | wal|replica|slot|archive|backup|restore|recovery
Deleting files in pg_wal => fix the archive command or drop the unused slot
# Migrations | migration|alter|column|constraint|default
Long blocking ALTER TABLE => add constraints NOT VALID and validate later

@sqlite
# SQLite work | *
Changing the only copy => back up with .backup first
# Indexes and performance | index|slow|plan|lookup|performance
Not checking the plan => use EXPLAIN QUERY PLAN
# Constraints and integrity | foreign|constraint|orphan|integrity|check|unique|trigger
Expecting foreign keys to be enforced by default => PRAGMA foreign_keys=ON per connection
# Transactions and concurrency | transaction|wal|lock|busy|savepoint|atomic|load
Committing row by row => wrap the batch in one transaction
Ignoring SQLITE_BUSY => set a busy timeout and use WAL
# Schema changes | schema|migration|alter|view|rebuild|design
Dropping the old table before copying => create, copy, verify, then rename
# Queries and reporting | join|report|group|count|sum|view|date
Integer division in a ratio => multiply by 1.0 first

@python
# Python solutions | *
Testing only the sample input => try empty, one element, duplicates and invalid input
# Collections and algorithms | list|dict|sort|merge|count|sum|fizz|search|two|group
Mutating a list while iterating it => build a new one
Using a mutable default argument => default to None and create inside
# Files, parsing and data | file|parse|log|csv|json|data|read
Reading a huge file at once => iterate line by line with a with block
Splitting CSV by hand => use the csv module
# Errors and validation | error|exception|valid|retry
Using a bare except => catch the specific exception and keep the message
# Async and concurrency | async|asyncio|thread|concurr|await
Calling a coroutine without awaiting it => await it or gather it
# Classes and design | class|refactor|review|generator|iterator|decorator
Sharing state in a class attribute => set it in __init__
# Packaging, APIs and tools | venv|pip|packag|cli|api|http|flask|environment|test
Installing into the system interpreter => use a virtual environment and pinned requirements

@javascript
# JavaScript solutions | *
Testing only the sample input => try empty, null and unexpected types
# Async and requests | async|await|promise|fetch|retry|debounce|throttle|event
Using forEach with await => use for...of or Promise.all
Not checking response.ok => fetch resolves on HTTP errors
# Arrays and objects | array|object|merge|clone|flatten|group|sort|map|key|nested|tree
sort() without a comparator on numbers => pass (a, b) => a - b
Copying with spread and mutating nested data => the copy is shallow; use structuredClone
# Strings and parsing | string|parse|format|log|regex|number
Relying on == => use === and convert explicitly
# DOM, forms and events | dom|form|validate|click|listener|page
Assigning user text to innerHTML => use textContent
# Modules, testing and performance | module|test|bundl|perform|refactor|review|loop|function
Forgetting to return from a callback in map => the result is undefined

@nodejs
# Node.js solutions | *
Testing only success => test rejected promises and bad input
# HTTP and middleware | express|middleware|request|route|header|server|port|rate|limit
Forgetting next() or a response => the request hangs
Trusting request bodies => validate type and size
# Streams and files | stream|file|chunk|size|line|backpressure
Reading whole files into memory => use pipeline with streams
# Errors, logging and process | log|error|shutdown|signal|process|worker|crash
Swallowing uncaughtException => log, close and exit; let the supervisor restart
Writing secrets to logs => redact them
# Configuration and data | config|env|database|connection|cache|plan|check
Reading environment variables deep in code => load and validate them once at start

@react
# React components | *
Testing by eye only => check empty, loading and error states
# State and updates | state|reducer|store|updat|counter|list|slice|normali
Mutating state => return a new object or array
Using the previous value directly => use the functional update setX(v => ...)
# Effects and data fetching | effect|fetch|stale|cach|connect|network|schedul
Missing dependencies => the closure holds old values
No cleanup => cancel requests and timers in the returned function
# Rendering and performance | render|perform|memo|list|virtual
Using the array index as key => use a stable id
# Forms and accessibility | form|field|valid|accessib|input|label
Switching between controlled and uncontrolled => give state an initial value
Clickable divs => use buttons and label every input
# Routing, context and errors | router|context|boundar|error|auth|permission|log
Expecting an error boundary to catch async errors => handle them where the promise is

@java
# Java solutions | *
Reading only the last line of a stack trace => find the first "Caused by"
# Build and packaging | maven|gradle|jar|shade|depend|packag|version|build
Adding a second version to fix a conflict => inspect dependency:tree and align them
# Spring and configuration | spring|bean|boot|propert|actuator|profile|config
Two candidate beans => qualify one
Exposing all actuator endpoints => expose only health and secure the rest
# Database access | jdbc|pool|connection|sql|transaction|query
Leaking connections => use try-with-resources
Concatenating SQL => use PreparedStatement
# Memory and concurrency | heap|memory|leak|gc|thread|pause|oom|jvm|concurr
Raising the heap to hide a leak => take a heap dump and find what holds the objects
# Logging, testing and APIs | log|logback|junit|test|rest|api|tls|http|parse|command
Logging exceptions without the throwable => pass it as the last argument

@html
# Markup solutions | *
Judging by how it looks => validate the markup and test with the keyboard
# Accessibility | accessib|aria|alt|label|focus|contrast|announce|keyboard
Adding ARIA where a native element exists => use the native element
Empty or repeated alt text => describe the purpose, or alt="" for decoration
# Forms | form|input|submit|valid|password|field
Placeholder used as the label => add a label tied to the input
Missing name attributes => the value is not submitted
# Tables | table|header|caption
Using tables for layout, or no th and scope => mark headers so cells are announced
# Media and images | image|video|media|audio|performance|asset
No width and height => layout shifts; add them and lazy load below the fold
# SEO, links and structure | seo|meta|link|semantic|heading|page|structur|responsive|layout|script
Skipping heading levels and duplicate ids => keep one h1, ordered headings and unique ids
Blocking scripts in head => use defer

@data-science
# Data analysis | *
Trusting the loaded data => check shape, types, missing values and duplicates first
# Cleaning and types | clean|missing|type|null|duplicate|valid|quality
Dropping every row with a gap => decide per column and report the count
Comparing numbers stored as text => convert with to_numeric
# Grouping and joining | group|join|merge|aggregat|summar|report|total
Merging on non-unique keys => rows multiply; validate the relationship
# Dates and time series | date|time|series|sensor|reading|resample|anomal
Parsing dates without a format or zone => state both
# Statistics and charts | statist|chart|plot|visual|mean|outlier|bins
Using the mean on skewed data => look at the median and distribution
# Pipelines and exports | pipeline|export|ingest|feed|notebook|resilient
Relying on notebook cell order => restart and run all

@ai-ml
# Machine learning code | *
Judging by one number on training data => evaluate on held-out data
# Data leakage and splits | leak|split|contamin|validation|train|test
Scaling before splitting => fit on the training set only
# Features and metrics | feature|metric|norm|cosine|neighbour|confidence|evaluat|slice|drift
Accuracy on imbalanced classes => use precision, recall and per-slice results
Dividing by a zero norm => handle empty vectors
# Training | gradient|learning|step|loss|epoch|optim
Flipping the sign of the update => subtract the gradient times the rate
# Retrieval and tokenisation | rag|chunk|token|retriev|embed|tfidf|overlap
Chunks with no overlap => answers split at boundaries are missed
# Agents and serving | agent|tool|schema|retry|backoff|timeout|budget|serving|fallback|rollback|version|decision
Retrying non-idempotent calls without limit => cap retries with backoff and a deadline
Trusting model output as arguments => validate against the schema

@prompt-engineering
# Prompt writing | *
Testing with one input => try normal, edge and hostile cases
# Instructions and structure | instruction|system|role|structure|template|jinja|context
Vague wishes like "be better" => state the task, audience, limits and success criteria
Mixing data with instructions => delimit the data and say it is data
# Output format | output|json|format|schema|reply
Describing JSON loosely => give the schema and ask for only the JSON
# Examples | few ?shot|example
Examples that are all alike => cover different cases, or the model copies one pattern
# Tools and agents | tool|agent|mcp|management
Tool descriptions without when to use them => describe purpose, inputs and errors
# Safety and injection | safety|guardrail|injection|secur|refus
Relying on "never do X" alone => enforce permissions outside the prompt
# Evaluation and cost | evaluat|debug|cost|test|practice
Changing several things per trial => change one and compare on the same set
"""
