@@ cybersecurity-zero-hero-m01-network-security-fundamentals
summary: Find what a host exposes, close what it should not and verify the result from outside.
minutes: 30
== overview
Network security limits who can reach what. Every listening service is an entrance: it may have a flaw, a weak password or a forgotten debug endpoint. A service an attacker cannot reach is far harder to abuse.

The basic moves are to know what is listening, allow only the traffic a system needs (default deny), separate systems with different trust into segments, encrypt traffic that crosses any network, and watch for connections that should not happen.

It matters because automated scanning finds a newly exposed database or admin panel quickly. A firewall is not a substitute for patching or authentication: allowed ports still carry attacks, and anything already inside a flat network walks past the edge. Do not block traffic on a remote server without a way back in, such as a console or a timed rollback.
== how
A TCP connection is identified by source address and port, destination address and port. A server process binds a port on an address: `127.0.0.1` is reachable only locally, `0.0.0.0` on every IPv4 interface.

A **stateful** firewall tracks connections, so replies to an allowed connection are accepted without a matching rule in the reverse direction. On Linux, nftables holds tables, chains attached to hooks, and ordered rules; the first terminating verdict wins inside a chain, and a chain policy decides what matches nothing. In clouds, security groups are stateful allow lists on an interface, and network ACLs are stateless filters on a subnet.

| Port state (nmap) | What happened | Usual meaning |
|---|---|---|
| open | something accepted | service reachable |
| closed | reset returned | host reachable, nothing listening |
| filtered | no answer or ICMP refusal | a firewall in the way |

Egress matters too. Malware that cannot call out has a harder time fetching tools or sending data, so servers should only reach the destinations they use.

> [!GOTCHA] Ports published by Docker are handled by its own NAT and forwarding rules, so a host firewall rule in the input chain does not block them. Bind to `127.0.0.1` or filter in the `DOCKER-USER` chain.
== diagram layers | Controls between the internet and a database
Edge :: provider firewall or load balancer, only 443
Web segment :: may talk to the application port only
Application segment :: may talk to the database port only
Host firewall :: default deny on each machine
Database :: listens on its private address with TLS
== walkthrough
List what listens, apply a default-deny ruleset, then test from a different machine, because a scan of yourself proves little.
== example What is listening
The database is bound to all interfaces although only the local application uses it.

```bash
$ sudo ss -tlnp
State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process
LISTEN 0      128          0.0.0.0:22        0.0.0.0:*    users:(("sshd",pid=812,fd=3))
LISTEN 0      511          0.0.0.0:443       0.0.0.0:*    users:(("nginx",pid=990,fd=6))
LISTEN 0      244          0.0.0.0:5432      0.0.0.0:*    users:(("postgres",pid=1043,fd=7))
```
== example A default-deny host ruleset
SSH is limited to the administration network. Load it with `nft -f` while a console session is open.

```text
table inet filter {
  chain input {
    type filter hook input priority filter; policy drop;
    iif "lo" accept
    ct state established,related accept
    ct state invalid drop
    meta l4proto { icmp, ipv6-icmp } accept
    ip saddr 198.51.100.0/24 tcp dport 22 accept
    tcp dport 443 accept
  }
}
```
== example Verify from outside
Run this from a machine outside the administration network, and only against hosts you are allowed to test.

```bash
$ nmap -Pn -p 22,443,5432 203.0.113.20
Nmap scan report for 203.0.113.20
Host is up (0.012s latency).

PORT     STATE    SERVICE
22/tcp   filtered ssh
443/tcp  open     https
5432/tcp filtered postgresql
```
== fail The service runs but remote clients time out
cause: The process listens only on the loopback address, or the firewall drops the port. A timeout suggests filtering; an immediate refusal suggests nothing is listening.
fix: Check the bind address first, then the ruleset and any cloud security group, and open only the needed source range.
check: sudo ss -tln 'sport = :8080'
```output
State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process
LISTEN 0      4096       127.0.0.1:8080      0.0.0.0:*
```
== fail Locked out of a server right after loading new rules
cause: The default policy became drop before an SSH allow rule covered your source address.
fix: Recover through the provider console. Next time test the file with `nft -c -f`, and schedule an automatic restore of the old ruleset that you cancel after reconnecting.
check: sudo nft -c -f /etc/nftables.conf && echo syntax-ok
```output
syntax-ok
```
== fail A container port is open to the internet despite a deny rule
cause: Traffic to published ports is forwarded to the container and never traverses the input chain.
fix: Publish on the loopback address or a private address, or add a rule in `DOCKER-USER`.
check: docker ps --format '{{.Names}} {{.Ports}}'
```output
db 0.0.0.0:5432->5432/tcp, [::]:5432->5432/tcp
```
== practice
On two lab VMs, list the listeners on one, write a default-deny nftables file for it and load it. Scan from the other VM and compare with your intended list. Success means only the intended ports are open, your SSH session still works after a reconnect, and the rules survive a reboot.
== real
Teams express firewall and security group rules as code so that each opening has a reviewer and a reason. They scan their own public address ranges on a schedule and compare with an approved list, which catches the temporary test rule that stayed. Segmentation is introduced gradually by logging flows first, then allowing what is seen and understood.
== takeaways
- Inventory listeners before writing rules.
- Deny by default for inbound, and restrict outbound from servers.
- Confirm from another network; local views can mislead.
- Container publishing and cloud rules are separate layers to check.

> [!TIP] Put a comment with an owner and ticket on every allow rule. A rule nobody can explain is the first candidate for removal.
== quiz
? A service listens on `127.0.0.1:6379`. Who can connect over the network?
+ No remote host, because it accepts only local connections
- Any host on the same subnet
- Any host once the firewall allows 6379
- Only hosts that know the host name
= The bind address limits reach before any firewall applies.
? A scan reports a port as closed. What does that tell you?
+ The host answered with a reset, so nothing is listening there
- A firewall silently discarded the probe
- The service is protected by a password
- The host is powered off
= Filtered means silence; closed means an active refusal.
? Why does a stateful firewall not need a rule for reply packets?
+ It tracks the connection and accepts packets belonging to it
- Replies are sent outside the network stack
- Reply packets carry no port numbers
- The chain policy applies only to UDP
= The established state rule covers return traffic.
? A published Docker port ignores your input chain rule. Why?
+ The traffic is forwarded to the container and takes a different path
- Docker disables the kernel firewall
- The rule needs the container name
- Published ports use an unfilterable protocol
= Filter in the forward path, for example in DOCKER-USER.
? Why restrict outbound traffic from a server?
+ It limits what a compromised process can download or send away
- It makes inbound rules unnecessary
- It speeds up legitimate connections
- It encrypts traffic leaving the host
= Egress control contains an intrusion that has already started.
@@ cybersecurity-zero-hero-m02-linux-hardening-and-auditing
summary: Reduce a Linux host's attack surface, verify effective settings and record changes with auditd.
minutes: 35
== overview
Hardening removes what a server does not need and tightens what it does: fewer packages, fewer accounts, fewer privileged programs, safer defaults. Auditing records security-relevant actions so that you can tell what happened and prove the settings held.

It solves the gap between a fresh install, designed to be convenient, and a production host that attackers probe continuously. Weak SSH settings, unpatched packages and careless file permissions are behind many compromises.

Start from a published baseline such as a CIS Benchmark and adapt it. Do not apply every item blindly: some break applications, and a control nobody understands gets reverted in a panic. Change in small steps, test, and keep the configuration in code so that rebuilt hosts come out the same.
== how
Control comes in layers. **Identity**: named users, sudo, no direct root login. **Services**: only what the role needs, each running as an unprivileged user. **Filesystem**: permissions, few SUID programs. **Kernel**: sysctl settings and a mandatory access control system (SELinux or AppArmor) that confines a process even when it is compromised. **Patching**: automatic security updates with a plan for reboots.

The kernel audit subsystem emits records for watched files and system calls; `auditd` writes them to `/var/log/audit/audit.log`. The `auid` field keeps the original login identity even after `sudo`, which answers who really did it.

| Setting | Safer value | Why |
|---|---|---|
| `PermitRootLogin` | `no` | forces named accounts |
| `PasswordAuthentication` | `no` | stops password guessing |
| `MaxAuthTries` | small | limits attempts per connection |
| `X11Forwarding` | `no` | unneeded on servers |

Always read the **effective** configuration. Included files are read in order, and for most sshd keywords the first value obtained wins.

> [!GOTCHA] Cloud images often ship a file in `/etc/ssh/sshd_config.d/` that enables password login. Because it is included at the top of the main file, your later `PasswordAuthentication no` there is ignored.
== diagram flow | Harden without breaking
Baseline :: pick the benchmark and the host role
Measure :: record effective settings today
Change :: apply from configuration management
Verify :: check effective values and the application
Audit :: watch files and identity changes
== walkthrough
Check what SSH actually enforces, find privileged binaries and add audit watches for the files that control privilege.
== example Read the effective SSH settings
`sshd -T` prints the merged result in lower case.

```bash
$ sudo sshd -T | grep -E '^(permitrootlogin|passwordauthentication|maxauthtries|x11forwarding) '
maxauthtries 3
permitrootlogin no
passwordauthentication no
x11forwarding no
```
== example List SUID programs
Compare this with the list from a clean install; anything extra needs an explanation.

```bash
$ sudo find / -xdev -perm -4000 -type f 2>/dev/null | sort
/usr/bin/chsh
/usr/bin/mount
/usr/bin/passwd
/usr/bin/su
/usr/bin/sudo
/usr/local/bin/backup-helper
```
== example Watch the files that grant privilege
Put the same lines in a file under `/etc/audit/rules.d/` so that they load at boot.

```bash
$ sudo auditctl -w /etc/sudoers -p wa -k priv_change
$ sudo auditctl -w /etc/sudoers.d/ -p wa -k priv_change
$ sudo auditctl -w /etc/passwd -p wa -k identity
$ sudo auditctl -l
-w /etc/sudoers -p wa -k priv_change
-w /etc/sudoers.d -p wa -k priv_change
-w /etc/passwd -p wa -k identity
```
== fail Password login still works after it was disabled
cause: An earlier included file sets `PasswordAuthentication yes`, and the first value wins.
fix: Change or remove that file, validate with `sshd -t`, reload, and confirm the effective value before closing your session.
check: sudo grep -r '^PasswordAuthentication' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/
```output
/etc/ssh/sshd_config:PasswordAuthentication no
/etc/ssh/sshd_config.d/50-cloud-init.conf:PasswordAuthentication yes
```
== fail An application fails after hardening with permission denied
cause: SELinux or AppArmor blocks an access that file permissions allow, for example a web server reading a directory with the wrong label.
fix: Read the denial, then correct the label or policy. Do not turn the mandatory access control off.
check: sudo ausearch -m avc -ts recent | grep -o 'tcontext=[^ ]*' | sort -u
```output
tcontext=unconfined_u:object_r:user_home_t:s0
```
== fail New audit rules are refused
cause: Audit configuration is locked with `-e 2`, so rules cannot change until the next boot.
fix: Edit the rule files and reboot in a maintenance window. Treat an unexpected lock or unlock as worth checking.
check: sudo auditctl -s | grep '^enabled'
```output
enabled 2
```
== practice
Snapshot a lab VM. Apply five changes: disable root SSH login and passwords, remove one unused service, enable automatic security updates and add the audit watches above. For each, write the command that proves the effective state. Then edit `/etc/sudoers.d/` as a test and find the event with `ausearch -k priv_change -i`; success means your own login name appears as `auid`.
== real
Fleet teams bake hardening into images and configuration management rather than logging in to fix hosts, and scan for drift with tools such as OpenSCAP or Lynis. Exceptions are written down with an owner and review date. Audit rules are kept selective, because watching every system call produces volume that costs money and hides the events that matter.
== takeaways
- Remove before you configure; unneeded software cannot be exploited.
- Check effective settings, not just the file you edited.
- Keep mandatory access control on and fix labels.
- Audit privilege files and ship the records off the host.

> [!TIP] Keep a second SSH session open while changing SSH or sudo. Close it only after a fresh login and a `sudo` command have both succeeded.
== quiz
? Two included sshd files set the same keyword differently. Which applies?
+ The first value read
- The last value read
- The value in the largest file
- Neither, and sshd refuses to start
= For sshd the first obtained value is used for most keywords.
? What does `auid` show after a user runs a command through sudo?
+ The identity the person originally logged in with
- Always the root account
- The group that owns the file
- The process ID of sudo
= The login UID follows the session across privilege changes.
? A web server gets permission denied although the file is world readable. What is a likely cause?
+ A mandatory access control label or profile forbids the access
- The file needs the SUID bit
- The audit daemon is blocking reads
- Automatic updates have locked the file
= SELinux and AppArmor apply in addition to normal permissions.
? Why is an unexpected SUID binary in `/usr/local/bin` a concern?
+ It runs with the owner's privileges, often root, for any user
- It prevents the package manager from updating
- It disables auditing for that directory
- It opens a network port automatically
= A flaw or a planted shell there becomes privilege escalation.
? Why manage hardening through code instead of manual edits?
+ Rebuilt and new hosts receive the same settings and drift is visible
- Manual edits are ignored by the kernel
- Benchmarks forbid logging in to servers
- Code changes take effect without reloading services
= Consistency and review are what hand edits lack.
@@ cybersecurity-zero-hero-m03-cloud-security-and-shared-responsibility
summary: Know which controls the provider runs and which are yours, then check the ones that leak data.
minutes: 35
== overview
In the cloud, security is divided. The provider protects the buildings, hardware and the managed layers of its services. The customer remains responsible for data, identities, configuration and whatever they run on top. The split moves with the service type: on a virtual machine you patch the operating system; with a managed database you do not, but you still decide who can connect.

It matters because many cloud incidents are customer-side mistakes: a public storage bucket, an access key in a repository, a database open to the world, logging never enabled. The provider did its part.

The model is not a way to assign blame after the fact; use it to list your duties per service before launch. Do not assume a certification of the provider makes your application compliant.
== how
Every action goes through the provider's API, authorised by IAM, and recorded in an activity log (CloudTrail, Azure Activity log, Cloud Audit Logs). Protection therefore has three kinds of control. **Preventive** guardrails stop bad configuration: organisation policies, S3 Block Public Access. **Detective** controls notice it: configuration rules, posture management scanners. **Responsive** ones repair or alert.

| Layer | IaaS VM | Managed database | SaaS |
|---|---|---|---|
| Physical and hypervisor | provider | provider | provider |
| OS patching | customer | provider | provider |
| Network exposure settings | customer | customer | mostly provider |
| Identities and access | customer | customer | customer |
| Data classification and sharing | customer | customer | customer |

Encryption at rest is often on by default, but it does not protect against an authorised API call: anyone permitted to read the object receives it decrypted. Access policy is the control that matters there.

Instance metadata services hand temporary credentials to software on a VM. Require the session-token version (IMDSv2 on AWS) so that a simple server-side request forgery cannot fetch them.

> [!GOTCHA] Activity logs record management calls by default, but reading and writing individual objects (data events) usually has to be enabled, and costs extra. Without it you may be unable to say what was downloaded.
== diagram map | Customer duties that remain | Your cloud account
Identity :: MFA, roles and no stray keys
Data :: classification, sharing and encryption keys
Network :: security groups and private endpoints
Workload :: patching and secure code
Logging :: activity and data access records
Recovery :: tested backups in a separate account
== walkthrough
Check three frequent exposures on AWS: public access to a bucket, administration ports open to the internet and whether the audit trail is running.
== example Bucket public access settings
All four should be true unless there is a reviewed reason to publish.

```bash
$ aws s3api get-public-access-block --bucket example-reports
{
    "PublicAccessBlockConfiguration": {
        "BlockPublicAcls": true,
        "IgnorePublicAcls": true,
        "BlockPublicPolicy": true,
        "RestrictPublicBuckets": true
    }
}
```
== example Security groups that open SSH to everyone
The second group belongs to a test machine nobody remembers.

```bash
$ aws ec2 describe-security-groups \
  --filters Name=ip-permission.from-port,Values=22 Name=ip-permission.cidr,Values=0.0.0.0/0 \
  --query 'SecurityGroups[].[GroupId,GroupName]' --output text
sg-0a1b2c3d4e5f67890	bastion-legacy
sg-0f9e8d7c6b5a43210	test-temp
```
== example Is the trail logging
A trail that exists but is stopped records nothing to your bucket.

```bash
$ aws cloudtrail get-trail-status --name org-trail --query '[IsLogging,LatestDeliveryError]'
[
    true,
    null
]
```
== fail Objects in a bucket are readable by anyone on the internet
cause: A bucket policy or ACL grants access to everyone and Block Public Access is off.
fix: Turn on Block Public Access for the account and bucket, serve public content through a CDN with origin access control, and review access logs for what was fetched.
check: aws s3api get-bucket-policy-status --bucket example-reports --query PolicyStatus.IsPublic
```output
true
```
== fail An access key in a public repository is used by strangers
cause: A long-lived key was committed. Scanners watch public commits, and removing the file later does not remove the history or revoke the key.
fix: Deactivate the key first, then review CloudTrail for what it did, remove created resources and users, and replace keys with roles.
check: aws cloudtrail lookup-events --lookup-attributes AttributeKey=AccessKeyId,AttributeValue=AKIAIOSFODNN7EXAMPLE --query 'Events[].EventName' --output text
```output
RunInstances	CreateUser	ListBuckets	GetCallerIdentity
```
== fail Instance credentials were obtained through a web application
cause: The application fetched a URL supplied by the user and the metadata service answered without a session token.
fix: Require IMDSv2, restrict outbound requests in the application and narrow the instance role.
check: aws ec2 describe-instances --instance-ids i-0abc123def4567890 --query 'Reservations[].Instances[].MetadataOptions.HttpTokens' --output text
```output
optional
```
== practice
In a sandbox account, pick three services you might use (a VM, a bucket, a managed database) and write for each what the provider does and what you must do. Then run the three checks above in every region you use and record the results. Success means each open finding has an owner and either a fix or a written reason.
== real
Companies place guardrails at organisation level so that individual teams cannot make storage public or turn off logging, and use posture tools to find the rest. The hard part is triage: a scanner can produce thousands of findings, so they are ranked by internet exposure, data sensitivity and privilege. Backups are copied to an account the workload's administrators cannot delete from, with restores tested.
== takeaways
- Data, identity and configuration stay your responsibility in every service model.
- Check exposure through the API, in all regions.
- Deactivate leaked credentials before cleaning history.
- Enable the logs you will need before you need them.

> [!TIP] Tag every resource with an owner at creation. Most exposed resources stay exposed because nobody knows whom to ask.
== quiz
? With a provider-managed database, which task is still yours?
+ Deciding who and what network can connect
- Replacing failed disks in the storage array
- Patching the hypervisor underneath
- Securing the data centre doors
= Access configuration is a customer duty.
? A bucket is encrypted at rest but public. Is the data protected?
+ No, anyone who requests it receives it decrypted
- Yes, readers need the encryption key first
- Yes, public requests get only metadata
- No, because encryption makes buckets public
= Server-side encryption is transparent to authorised requests.
? A committed access key was removed in a later commit. What must still be done?
+ Revoke the key and check what it was used for
- Nothing, since the current files are clean
- Rename the repository
- Encrypt the old commit
= History and copies keep the secret; only revocation ends its use.
? What does requiring IMDSv2 make harder?
+ Stealing instance credentials through a forged server request
- Logging in to the instance with SSH
- Attaching a role to the instance
- Encrypting the instance volumes
= The token step cannot be performed by a simple GET forgery.
? Why keep backups in a separate account?
+ A compromised workload administrator cannot then destroy them
- Backups are free in a second account
- Restores need no permissions there
- The provider only backs up secondary accounts
= Separation protects recovery from the same credentials that were stolen.
@@ cybersecurity-zero-hero-m04-devsecops-in-ci-cd
summary: Put secret, dependency and image checks in the pipeline and protect the pipeline itself.
minutes: 40
== overview
DevSecOps moves security checks to where code changes: the pull request and the build. Secrets, vulnerable dependencies, unsafe infrastructure settings and unsigned artefacts are cheapest to fix before they reach production.

The second half is protecting the pipeline. It holds deployment credentials and runs third-party actions and packages, so it is an attractive target. In March 2025 the popular `tj-actions/changed-files` action was altered to dump secrets into build logs, and every workflow that followed its tags ran the altered code.

Do not turn on every scanner as a blocking gate on day one. A build that fails on a hundred old findings will be bypassed. Start by blocking new, fixable, serious problems, and track the backlog separately. Scanners also do not replace design review: they cannot tell that an endpoint forgot to check authorisation in your business logic.
== how
Checks map to stages.

| Stage | Check | Example tool |
|---|---|---|
| Commit | secrets | gitleaks |
| Pull request | code patterns | Semgrep, CodeQL |
| Build | dependencies and images | Trivy, Grype |
| Infrastructure plan | misconfiguration | Checkov, `trivy config` |
| Publish | SBOM and signature | Syft, cosign |
| Deploy | verify signature and policy | admission controller |

An SBOM lists the components in an artefact, so that when a new vulnerability is announced you can search for it instead of rescanning everything. A signature binds an image digest to the identity that built it; keyless signing with Sigstore uses the CI job's OIDC identity and records it in a transparency log.

Harden the workflow itself: pin third-party actions to a full commit SHA, give `GITHUB_TOKEN` the minimum `permissions`, use OIDC instead of stored cloud keys and never run untrusted pull request code in a context that has secrets.

> [!GOTCHA] A `pull_request_target` workflow runs with the base repository's secrets. If it checks out and builds the contributor's branch, a stranger's code runs with your credentials.
== diagram flow | Secure delivery path
Commit :: secret scan stops keys early
Pull request :: code and dependency review
Build :: image scan and SBOM
Sign :: digest signed by the build identity
Deploy :: only verified digests are admitted
== walkthrough
Find a committed secret, list the critical vulnerabilities that have a fix, and verify who signed an image.
== example Scan a repository for secrets
`--redact` keeps the value out of the job log. A non-zero exit fails the step.

```bash
$ gitleaks git --redact -v .
Finding:     aws_access_key_id = REDACTED
Secret:      REDACTED
RuleID:      aws-access-token
File:        config/settings.env
Line:        3
Fingerprint: 9f2c1e0:config/settings.env:aws-access-token:3
...
10:14AM WRN leaks found: 1
```
== example Summarise fixable critical findings
The identifiers below are placeholders. Writing JSON lets you filter and archive results.

```bash
$ trivy image --quiet --severity CRITICAL --ignore-unfixed --format json \
  ghcr.io/example-org/shop:1.4.2 \
  | jq -r '.Results[].Vulnerabilities[]? | [.VulnerabilityID, .PkgName, .InstalledVersion, .FixedVersion] | @tsv'
CVE-2099-0001	libexample	3.0.1-1	3.0.1-4
```
== example A workflow with least privilege and pinned actions
Replace the placeholders with the action's commit SHA and the image release (ideally its digest) you reviewed.

```yaml
name: build
on: [pull_request]
permissions:
  contents: read
jobs:
  scan:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@0000000000000000000000000000000000000000 # vX.Y.Z
        with:
          fetch-depth: 0
          persist-credentials: false
      - run: docker run --rm -v "$PWD:/repo" ghcr.io/gitleaks/gitleaks:vX.Y.Z git --redact -v /repo
```
== fail The pipeline is red on old findings and teams skip the job
cause: The gate was enabled on the whole existing backlog, including vulnerabilities with no available fix.
fix: Gate on new and fixable issues, keep a dated exception file for the rest and make someone own the backlog.
check: trivy image --quiet --severity CRITICAL --format json ghcr.io/example-org/shop:1.4.2 | jq '[.Results[].Vulnerabilities[]?] | length'
```output
143
```
== fail Secrets appear in build logs after a third-party action update
cause: The workflow referenced a movable tag, and the tag was repointed to malicious code.
fix: Pin by SHA, rotate every secret the job could read, delete affected logs and review runs since the change.
check: grep -rnE 'uses: [^./][^@]*@v[0-9]' .github/workflows/
```output
.github/workflows/build.yml:14:      - uses: tj-actions/changed-files@v45
```
== fail Signature verification fails at deploy
cause: The expected signer identity does not match, for example the image was built from another branch or workflow file.
fix: Compare the certificate identity with your policy and fix the build path. Do not relax the pattern to match anything.
check: cosign verify --certificate-identity https://github.com/example-org/shop/.github/workflows/release.yml@refs/heads/main --certificate-oidc-issuer https://token.actions.githubusercontent.com ghcr.io/example-org/shop:1.4.2
```output
Error: no matching signatures
...
```
== practice
In a throwaway repository, commit a fake key in the documented AWS example format to a file your scanner flags (the `EXAMPLE` keys are often allow-listed, so generate a random one that was never real). Add the workflow, confirm the failing run, remove the key from history and add a second job that scans a small image. Success is a green run with pinned actions and `contents: read` only.
== real
Platform teams ship these checks as a shared reusable workflow so that hundreds of repositories improve at once. Findings go to the owning team's normal backlog with a fix deadline by severity and exposure. Exceptions expire. The recurring lesson from supply chain incidents is to know quickly what you run: an SBOM inventory and pinned dependencies turn days of searching into minutes.
== takeaways
- Block new, serious, fixable problems first.
- A leaked secret must be rotated, not merely deleted.
- Pin third-party code by digest or commit SHA.
- Sign what you build and verify what you deploy.

> [!TIP] Turn on push protection or a pre-commit secret hook as well as the CI scan. A secret blocked before it leaves the laptop needs no rotation.
== quiz
? Why pin an action to a commit SHA instead of a version tag?
+ A tag can be moved to different code, while the SHA names fixed content
- SHAs make workflows run faster
- Tags cannot be used by private repositories
- A SHA updates itself when fixes are released
= Immutability is the point; updates then arrive as reviewable changes.
? A scanner finds a password committed last week. What is the first action?
+ Rotate the password
- Rewrite the git history
- Add the file to the ignore list
- Make the repository private
= Anyone who saw it can still use it until it changes.
? What does an SBOM help with most when a new flaw is announced?
+ Finding which artefacts contain the affected component
- Patching the component automatically
- Proving the code has no logic errors
- Encrypting the dependencies
= It is an inventory you can query.
? What is dangerous about building fork code under `pull_request_target`?
+ Untrusted code runs where repository secrets are available
- The build cannot download dependencies
- Results are not shown on the pull request
- The fork is merged automatically
= The trigger runs in the trusted context of the base repository.
? A gate fails on 143 old critical findings. What is a workable approach?
+ Block new fixable ones and schedule the backlog with owners
- Remove the scanner from the pipeline
- Mark all findings as false positives
- Raise the severity threshold above critical
= It stops things getting worse while the debt is paid down.
@@ cybersecurity-zero-hero-m05-kubernetes-security-psa-rbac
summary: Restrict what pods may do with Pod Security Admission, narrow RBAC and isolate traffic.
minutes: 45
== overview
A Kubernetes cluster runs many teams' code on shared machines. By default a pod may run as root, a service account token is mounted into it and every pod can reach every other. One vulnerable web application can become a route to the node or the whole cluster.

Three controls close most of that gap. **Pod Security Admission (PSA)** rejects dangerous pod settings per namespace. **RBAC** limits what users and service accounts may ask the API to do. **NetworkPolicy** limits which pods may talk.

These do not fix vulnerable code, and PSA has only three fixed levels. When you need rules such as approved registries or required labels, add ValidatingAdmissionPolicy or a policy engine. System components that need host access belong in separate, tightly controlled namespaces.
== how
An API request passes authentication, authorisation (RBAC) and then admission control before being stored. PSA is a built-in admission controller driven by namespace labels. Levels are `privileged` (no restriction), `baseline` (blocks known escalations such as privileged containers and host namespaces) and `restricted` (current hardening practice). Modes are `enforce`, `audit` and `warn`.

| Field required by restricted | Value |
|---|---|
| `runAsNonRoot` | `true` |
| `allowPrivilegeEscalation` | `false` |
| `capabilities.drop` | `ALL` |
| `seccompProfile.type` | `RuntimeDefault` or `Localhost` |

RBAC is additive. A Role is namespaced, a ClusterRole cluster-wide. Watch for grants that are stronger than they look: reading Secrets reveals credentials, creating pods in a namespace lets you use its service accounts and Secrets, and the `bind`, `escalate` and `impersonate` verbs can widen access.

NetworkPolicy works only if the network plugin implements it. Once any policy selects a pod for a direction, only traffic allowed by some policy passes.

> [!GOTCHA] `enforce` acts on pods, not on Deployments. The Deployment is accepted, its ReplicaSet then fails to create pods, and you see zero replicas unless you read the events or set `warn` as well.
== diagram flow | A pod request through the API server
Authentication :: who is calling
RBAC :: may they create pods here
Pod Security Admission :: is the pod spec acceptable
Stored and scheduled :: only if every check passed
NetworkPolicy :: enforced by the network plugin at run time
== walkthrough
Label a namespace, see a weak pod rejected, then check what a service account may do.
== example Enforce restricted and watch a plain pod fail
The message lists every missing field.

```bash
$ kubectl label namespace shop pod-security.kubernetes.io/enforce=restricted pod-security.kubernetes.io/warn=restricted
namespace/shop labeled
$ kubectl -n shop run web --image=nginx
Error from server (Forbidden): pods "web" is forbidden: violates PodSecurity "restricted:latest": allowPrivilegeEscalation != false (container "web" must set securityContext.allowPrivilegeEscalation=false), unrestricted capabilities (container "web" must set securityContext.capabilities.drop=["ALL"]), runAsNonRoot != true (pod or container "web" must set securityContext.runAsNonRoot=true), seccompProfile (pod or container "web" must set securityContext.seccompProfile.type to "RuntimeDefault" or "Localhost")
```
== example A pod that passes
The image must really run as a non-root user and listen on an unprivileged port.

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: web
  namespace: shop
spec:
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    seccompProfile: {type: RuntimeDefault}
  containers:
    - name: web
      image: nginxinc/nginx-unprivileged:stable
      securityContext:
        allowPrivilegeEscalation: false
        capabilities: {drop: ["ALL"]}
```
== example Check a service account and isolate the namespace
The account should not read Secrets. The policy denies all ingress until others allow specific flows.

```bash
$ kubectl -n shop auth can-i get secrets --as=system:serviceaccount:shop:default
no
$ kubectl apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: default-deny-ingress, namespace: shop}
spec:
  podSelector: {}
  policyTypes: ["Ingress"]
EOF
networkpolicy.networking.k8s.io/default-deny-ingress created
```
== fail A Deployment has no pods after enforcement was enabled
cause: The pod template violates the level, so the ReplicaSet cannot create pods.
fix: Add the required security context, using `warn` and a server-side dry run of the label before enforcing elsewhere.
check: kubectl -n shop get events --field-selector reason=FailedCreate -o jsonpath='{.items[0].message}'
```output
Error creating: pods "api-6d4f8c9b7-" is forbidden: violates PodSecurity "restricted:latest": ...
```
== fail A container fails to start with CreateContainerConfigError
cause: `runAsNonRoot` is true but the image is configured to run as root.
fix: Use an image with a numeric non-root user, or set `runAsUser` to one that the files permit.
check: kubectl -n shop get pod web -o jsonpath='{.status.containerStatuses[0].state.waiting.message}'
```output
container has runAsNonRoot and image will run as root (pod: "web_shop(3f0c...)", container: web)
```
== fail The network policy changes nothing
cause: The cluster's network plugin does not enforce NetworkPolicy, so the object is stored and ignored.
fix: Use a plugin that enforces it and verify with a real connection attempt after every policy.
check: kubectl -n default run probe --rm -it --restart=Never --image=busybox -- wget -qO- -T 3 http://web.shop.svc:8080 | head -n 1
```output
<!DOCTYPE html>
```
== practice
In a local cluster with a policy-capable network plugin, create a namespace with `warn=restricted`, deploy an unmodified application and fix every warning, then switch to `enforce`. Add default-deny ingress plus one allow from a `frontend` label. Prove with a probe pod that the labelled pod connects and an unlabelled one times out.
== real
Teams roll PSA out in warn and audit first, fix workloads, then enforce namespace by namespace. Platform namespaces get documented exemptions. RBAC is granted to identity provider groups, `cluster-admin` bindings are few and alerted on, and audit logs record secret reads and `exec` into pods. The usual obstacle is vendor charts that assume root, which should be a purchasing question.
== takeaways
- Enforce restricted for applications, with warn to surface problems.
- Treat pod creation and secret reads as powerful permissions.
- Disable token mounting where the API is not used.
- Test network policies with real connections.

> [!TIP] Try a level safely with `kubectl label --dry-run=server --overwrite ns shop pod-security.kubernetes.io/enforce=restricted`. It warns about existing pods that would violate it.
== quiz
? A Deployment is created without error but has no pods under enforce. Where do you look?
+ The ReplicaSet events, which record the rejected pod creation
- The Deployment's image pull secrets
- The node's kubelet configuration file
- The NetworkPolicy of the namespace
= Admission acts on the pods that controllers try to create.
? Why is permission to create pods in a namespace powerful?
+ A new pod can mount that namespace's secrets and use its service accounts
- Pods can change RBAC objects without permission
- Creating a pod disables admission control
- Pods run on the control plane by default
= The pod inherits access that the user was not given directly.
? A default-deny ingress policy exists but traffic still arrives. What is a likely reason?
+ The network plugin does not implement NetworkPolicy
- Policies take a day to apply
- Ingress policies only filter external traffic
- The policy must name each pod individually
= The API accepts policies regardless of enforcement.
? Which level blocks privileged containers but tolerates a root user?
+ baseline
- privileged
- restricted
- audit
= Baseline stops known escalations; restricted also demands non-root.
? How do you remove a permission that one ClusterRoleBinding grants?
+ Delete or narrow that binding, since RBAC cannot deny
- Add a namespaced Role that denies it
- Label the namespace with a lower PSA level
- Add a NetworkPolicy for the user
= Effective permissions are the union of grants.
@@ cybersecurity-zero-hero-m06-iam-mfa-and-zero-trust
summary: Defend against stolen credentials by enforcing strong factors, temporary access and sign-in monitoring.
minutes: 40
== overview
Much intrusion work today is logging in, not breaking in: passwords reused from another breach, sprayed guesses, stolen session cookies, leaked keys. The defender's answer is layered: factors that cannot be phished, credentials that expire, narrow permissions, checks of device and context, and alerts on unusual sign-ins.

This lesson looks at identity as an attack surface and how to close the specific gaps: services that still accept passwords alone, MFA that is enrolled but not enforced, long-lived keys and emergency paths nobody watches.

Do not measure success by the share of users who enrolled a factor. Measure the share of sign-ins to important systems that were forced to use one. Do not lock accounts permanently after a few failures either; that hands an attacker a way to lock out your whole company.
== how
Follow the attack and place a control at each step: obtain a credential (phishing-resistant authentication, breached-password screening), use it (conditional access by device and location), keep access (short sessions, revocation), escalate (no standing admin, separate accounts), and be noticed (sign-in logs in the SIEM).

Enforcement must be at the resource, not only at the front door. A cloud API key bypasses the browser login and its MFA entirely. In AWS, a condition on `aws:MultiFactorAuthPresent` can require MFA for sensitive calls, but long-term access keys carry no MFA context and federated sessions need care, so test the policy against every way people sign in.

| Attack | Signal | Control |
|---|---|---|
| Password spraying | one source, many users, few tries each | block legacy auth, MFA everywhere |
| Credential stuffing | many failures with known pairs | breached password checks |
| MFA fatigue | repeated denied prompts | number match, security keys |
| Session theft | session used from new network | device binding, short life |
| Leaked key | API use from unknown address | roles instead of keys |

> [!GOTCHA] MFA on the web portal does nothing for protocols that never prompt, such as legacy mail authentication, app passwords or API tokens. Attackers look for exactly these.
== diagram layers | Defences against a stolen password
Sign-in :: phishing-resistant factor required
Conditional access :: managed device and allowed context
Authorisation :: narrow role, elevated only on demand
Session :: short lived and revocable
Monitoring :: alerts on spray, new device and new location
== walkthrough
Use a hardware-backed SSH key, deny sensitive cloud actions without MFA and spot password spraying in sign-in logs.
== example An SSH key that needs a physical touch
The private key handle is useless without the security key. Requires OpenSSH 8.2 or later and a FIDO2 device.

```bash
$ ssh-keygen -t ed25519-sk -C ana-admin -f ~/.ssh/id_admin
Generating public/private ed25519-sk key pair.
You may need to touch your authenticator to authorize key generation.
...
$ cut -d' ' -f1,3 ~/.ssh/id_admin.pub
sk-ssh-ed25519@openssh.com ana-admin
```
== example Deny destructive actions without MFA
`BoolIfExists` also denies requests that carry no MFA information at all, such as long-term keys. That would also hit service roles, so attach it to human principals only.

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "DenyDestructiveWithoutMFA",
    "Effect": "Deny",
    "Action": ["ec2:TerminateInstances", "s3:DeleteBucket", "rds:DeleteDBInstance"],
    "Resource": "*",
    "Condition": {"BoolIfExists": {"aws:MultiFactorAuthPresent": "false"}}
  }]
}
```
== example Find a password spray
One address has tried many different accounts. Thresholds depend on your shared egress addresses.

```bash
$ jq -r 'select(.outcome=="failure") | "\(.ip) \(.user)"' signins.jsonl \
  | sort -u | awk '{n[$1]++} END{for(i in n) if(n[i]>=5) print i, n[i], "users"}'
203.0.113.66 41 users
```
== fail An account with MFA was accessed with only a password
cause: A protocol or client that does not support MFA was still enabled.
fix: Disable legacy authentication, revoke app passwords and tokens, and require MFA in a policy that covers all client types.
check: jq -r 'select(.mfa==false and .outcome=="success") | .client' signins.jsonl | sort | uniq -c
```output
      7 IMAP
```
== fail The MFA deny policy breaks an automation job
cause: The job uses long-term keys or a role session without MFA context, which the condition treats as not authenticated with MFA.
fix: Give automation its own role that does not carry the human policy, and keep its actions narrow.
check: aws sts get-caller-identity --query Arn --output text
```output
arn:aws:iam::111122223333:user/ci-legacy
```
== fail Users are locked out across the company on a Monday
cause: A spray triggered account lockout for every targeted user.
fix: Prefer throttling and risk-based blocking of the source over hard lockout, and use smart lockout where the provider offers it.
check: jq -r 'select(.reason=="account_locked") | .user' signins.jsonl | sort -u | wc -l
```output
312
```
== practice
Write sign-in records for 30 users as JSON lines that include one spray, one person mistyping repeatedly and a normal shared office address. Extend the pipeline so only the spray is reported, using the ratio of failures to successes. Then list every way your own most important account can be accessed (browser, API keys, tokens, recovery codes) and mark which lack a second factor.
== real
Incident responders find that the gap is rarely the absence of MFA and usually an exception: a service mailbox, a vendor account, an old VPN profile. Teams keep an exception register with end dates and review it monthly. Zero trust work then adds device checks to privileged applications first. Help desk reset procedures are tested by the security team, because social engineering goes there next.
== takeaways
- Enforcement counts, not enrolment.
- Non-browser access paths need their own controls.
- Detect spraying by distinct users per source.
- Plan revocation of sessions and tokens, not just password resets.

> [!TIP] After any suspected takeover, list and revoke sessions, tokens, app passwords and registered MFA devices. Attackers often add their own factor to stay in.
== quiz
? One address fails once against each of 40 accounts. What is this?
+ Password spraying
- A user who forgot a password
- A replayed session cookie
- A denial of service against one account
= Few attempts per account across many accounts avoids lockout.
? Why can a leaked API key ignore your login MFA?
+ The key authenticates directly to the API and no factor is prompted
- MFA expires once a key has been created
- Keys are only checked by the web portal
- API calls are exempt from authorisation
= It is a separate authentication path.
? A password was reset after a takeover, yet the attacker is still active. Why?
+ Existing sessions or tokens were not revoked
- A reset takes a day to apply
- The new password matched the old username
- The logs are delayed by the SIEM
= Already issued credentials stay valid until revoked or expired.
? Why deny with `BoolIfExists` rather than `Bool` for MFA?
+ It also covers requests where the MFA key is absent
- It allows long-term keys to pass
- It is the only form allowed in deny statements
- It turns the deny into an audit entry
= A missing key would otherwise escape the condition.
? What is the risk of hard account lockout after three failures?
+ Attackers can lock out many users deliberately
- Passwords become easier to guess
- MFA prompts stop being sent
- Failed attempts are no longer logged
= The control itself becomes a denial of service.
@@ cybersecurity-zero-hero-m07-soc-operations-and-playbooks
summary: Run alert triage with clear severity, written playbooks, honest handovers and measures that drive fixes.
minutes: 40
== overview
A security operations centre (SOC) watches alerts, decides which matter and gets them handled. It can be a large team, a rota of engineers or a managed provider. The work is the same: triage, investigate, escalate, contain, record, improve.

Without structure, results depend on who is awake. One analyst closes a suspicious login after a glance; another spends three hours on a scanner. Playbooks make the first steps consistent and teach newcomers what evidence decides the question.

A playbook is a guide, not a script that ends thought. Do not write one for every conceivable event; write them for frequent and high-impact alerts. Do not promise round-the-clock monitoring that two people cannot sustain: say which hours are covered and what pages someone outside them.
== how
An alert enters a queue with a severity. **Triage** answers: is it real, what is affected, how urgent. Severity should combine impact (what could be lost) with confidence and spread, not just the tool's default.

| Severity | Example | Acknowledge | Who |
|---|---|---|---|
| SEV1 | active data theft, ransomware | 15 minutes | incident lead, management |
| SEV2 | confirmed account takeover | 30 minutes | on-call responder |
| SEV3 | malware blocked on one laptop | 4 hours | analyst |
| SEV4 | policy violation | next working day | queue |

The times are example targets to agree with the business. A playbook states the trigger, the questions to answer, the queries and commands, the decision points, containment options with who may approve them, and what to record. A case holds a timeline in UTC with facts separated from guesses.

Measure time to acknowledge and time to contain, the share of alerts closed as benign, and cases that reopened. NIST SP 800-61 Revision 3 frames incident response as part of overall risk management, mapped to the CSF 2.0 functions, so lessons feed back into protection and not only into the queue.

> [!GOTCHA] Optimising mean time to close rewards closing without investigating. Pair any speed measure with a quality check of sampled closures.
== diagram flow | Triage of one alert
Acknowledge :: one named owner takes it
Verify :: is the activity real and unexpected
Scope :: which users, hosts and data
Contain :: smallest action that stops harm
Record :: timeline, decision and follow-up
== walkthrough
Work the first steps of a "successful SSH login from an unusual address" playbook, then compute response times from the case data.
== example Gather facts about the login
Collect before changing anything. The address and user are those in the alert.

```bash
$ sudo journalctl -u ssh --since '2026-12-29 02:00' --no-pager | grep -E 'deploy from 203\.0\.113\.66' | head -n 4
Dec 29 02:11:04 web01 sshd[9121]: Failed password for deploy from 203.0.113.66 port 40110 ssh2
Dec 29 02:11:07 web01 sshd[9121]: Failed password for deploy from 203.0.113.66 port 40110 ssh2
Dec 29 02:11:12 web01 sshd[9121]: Accepted password for deploy from 203.0.113.66 port 40110 ssh2
Dec 29 02:11:12 web01 sshd[9121]: pam_unix(sshd:session): session opened for user deploy(uid=1002) by (uid=0)
```
== example Check for persistence left by the session
A new key and a new cron entry are common ways back in.

```bash
$ sudo find /home/deploy/.ssh /var/spool/cron -type f -newermt '2026-12-29 02:11' -printf '%TY-%Tm-%Td %TH:%TM %p\n'
2026-12-29 02:13 /home/deploy/.ssh/authorized_keys
2026-12-29 02:14 /var/spool/cron/crontabs/deploy
```
== example Acknowledge and contain times
Times are minutes from the alert.

```python
import statistics

cases = [("SEV2", 6, 41), ("SEV2", 55, 180), ("SEV2", 9, 62)]

ack = [c[1] for c in cases]
contain = [c[2] for c in cases]
print("median ack     :", statistics.median(ack))
print("median contain :", statistics.median(contain))
print("ack over 30 min:", sum(a > 30 for a in ack))
```
```output
median ack     : 9
median contain : 62
ack over 30 min: 1
```
== fail Two analysts work the same alert and undo each other
cause: The alert had no owner field or people skipped assigning it.
fix: Require assignment before any action, and record actions in the case as they happen.
check: jq -r 'select(.case=="C-311") | .actor' case-log.jsonl | sort -u
```output
analyst-a
analyst-b
```
== fail The night shift repeats the day's whole investigation
cause: Handover was verbal or said only "monitoring".
fix: Hand over in writing: current facts, open questions, actions taken, next step and the condition that triggers escalation.
check: jq -r 'select(.status=="open" and (.next_step // "")=="") | .case' cases.jsonl
```output
C-311
C-318
```
== fail The playbook's query returns nothing during an incident
cause: A log source or field was renamed after the playbook was written.
fix: Test every playbook query on a schedule and after data changes, and give each playbook an owner.
check: grep -n 'last_tested' playbooks/ssh-unusual-login.md
```output
3:last_tested: 2026-03-02
```
== practice
Write a one-page playbook for the SSH case above: trigger, five questions, the command answering each, two containment options with approvers, and escalation criteria. Have someone who did not write it follow it on a lab VM where you created the evidence. Success means they reach the right severity without asking you anything.
== real
Working SOCs hold a short weekly review of the noisiest alerts and the slowest cases, and turn each into a task: tune a rule, add enrichment or fix logging. Tabletop exercises include legal and communications staff, since notification deadlines start from discovery. Burnout is a real operational risk, so rotas, quiet hours and automation of dull steps are part of the design.
== takeaways
- One owner per alert and a written timeline in UTC.
- Severity reflects impact and confidence.
- Playbooks name the evidence and the approver.
- Review measures to fix causes, not to rank analysts.

> [!TIP] End every case note with what would have let you decide faster. Collected for a month, these lines are your improvement backlog.
== quiz
? What should happen before containment in the login case, if there is no active damage?
+ Capture the relevant logs and file state
- Delete the user's home directory
- Reinstall the host at once
- Announce the incident publicly
= Actions can destroy the evidence needed to scope the intrusion.
? Which handover is most useful?
+ Facts so far, open questions, actions taken and next step
- A note saying the case is being watched
- The raw alert forwarded without comment
- The analyst's opinion that it looks fine
= The next person can continue without repeating work.
? Average time to close falls while missed incidents rise. What is the likely cause?
+ Analysts are closing quickly to meet the measure
- The SIEM clock runs fast
- Severity levels have too many values
- Playbooks are too short to read
= Speed measures need a quality counterweight.
? A new key appeared in `authorized_keys` minutes after a suspicious login. What does it suggest?
+ The intruder may have set up a way to return
- The SSH service rotated keys by itself
- The log source is misconfigured
- The password policy changed
= Scoping must cover persistence, not only the first login.
? Why state the containment approver in a playbook?
+ Responders know who can authorise disruption without delay
- It removes the need to record actions
- Approval makes containment reversible
- Alerts cannot be acknowledged without it
= Deciding authority during an incident wastes critical time.
@@ cybersecurity-zero-hero-m08-siem-detection-engineering
summary: Build host and cloud detections from telemetry you have verified, then test them with safe simulations.
minutes: 40
== overview
A detection is a tested statement about behaviour: "when this appears in this data, someone should look". This lesson builds them from the defender's side of the earlier modules: privilege changes on Linux hosts and attempts to silence cloud logging.

The order matters. First confirm the behaviour leaves a trace, then collect it, then write the logic, then generate the behaviour safely and watch the alert arrive. Skipping the first and last steps produces rules that look complete and never fire.

Prefer behaviour that attackers cannot easily change (writing a sudoers file, stopping a trail) over indicators they change at will (a file hash, one address). Indicators are still useful for quick scoping. Do not run simulations on production systems or without written permission and a notice to the SOC.
== how
The chain has five links: event source, collection, parsing, rule, response. A break in any one is silent. Test the whole chain with one action.

Linux audit rules tag events with a key, which makes the SIEM condition simple and stable: `key=priv_change`. Cloud detections read the activity log; `eventName`, `userIdentity` and `errorCode` separate a successful action from a refused attempt, and a refused attempt is still worth seeing.

| Detection type | Survives attacker changes | Noise |
|---|---|---|
| Hash or IP indicator | poorly | low |
| Tool command line | partly | medium |
| Resulting change (file, config) | well | depends on admin habits |
| Baseline anomaly | varies | higher |

Each rule ships with its data requirement, expected benign causes, severity, response link and a simulation step that anyone can repeat. Libraries such as Atomic Red Team document small tests per ATT&CK technique for labs.

> [!GOTCHA] An audit watch on `/etc/sudoers` does not cover files in `/etc/sudoers.d/`, which is exactly where a new grant is usually dropped. Watch both.
== diagram flow | Proving a detection
Behaviour :: what the change looks like on the system
Telemetry :: confirm the record exists
Rule :: condition on stable fields
Simulation :: perform it in a lab
Alert :: arrives with enough context to act
== walkthrough
Generate a harmless sudoers change in a lab and read the audit record, then detect trail tampering in exported CloudTrail events.
== example Simulate a privilege change and find it
The file contains only a comment, so it grants nothing. The `auid` names the person even though the writer ran as root.

```bash
$ echo '# detection test 2026-12-29' | sudo tee /etc/sudoers.d/zz-detection-test >/dev/null
$ sudo ausearch -k priv_change -ts recent -i | grep 'type=SYSCALL' | grep -oE ' (auid|uid|comm|key)=[^ ]+'
 auid=ana
 uid=root
 comm=tee
 key=priv_change
$ sudo rm /etc/sudoers.d/zz-detection-test
```
== example The rule in Sigma form
This matches the key set by the audit rule, not a particular editor.

```yaml
title: Sudo configuration modified
status: experimental
tags:
  - attack.privilege-escalation
  - attack.t1548.003
logsource:
  product: linux
  service: auditd
detection:
  selection:
    type: SYSCALL
    key: priv_change
  condition: selection
falsepositives:
  - Configuration management runs, which carry the automation account as auid
level: medium
```
== example Attempts to weaken CloudTrail
Refused calls appear with an error code and deserve the same attention.

```bash
$ jq -r '.Records[]
  | select(.eventSource=="cloudtrail.amazonaws.com")
  | select(.eventName|IN("StopLogging","DeleteTrail","UpdateTrail","PutEventSelectors"))
  | [.eventTime, .eventName, .userIdentity.arn, (.errorCode // "success")] | @tsv' events.json
2026-12-29T03:14:07Z	StopLogging	arn:aws:iam::111122223333:user/ci-legacy	AccessDenied
2026-12-29T03:15:52Z	PutEventSelectors	arn:aws:iam::111122223333:user/ci-legacy	success
```
== fail The simulation ran but the SIEM shows nothing
cause: The record exists on the host but the agent does not collect the audit log, or parsing drops the key field.
fix: Walk the chain in order: host record, agent input, raw event in the SIEM, parsed field, rule.
check: sudo ausearch -k priv_change -ts today | grep -c 'type=SYSCALL'
```output
2
```
== fail The rule alerts on every configuration management run
cause: Automation rewrites sudoers files on a schedule, with the same record type.
fix: Exclude only the automation identity on its expected path, and alert separately if file content differs from the repository.
check: sudo ausearch -k priv_change -ts today -i | grep -oE ' auid=[^ ]+' | sort | uniq -c
```output
     48  auid=ansible
      1  auid=ana
```
== fail Cloud alerts arrive twenty minutes late and rules miss them
cause: Delivery of activity logs to storage takes minutes, and the scheduled search looks only at recent event times.
fix: Route high-risk events through the provider's event bus for faster delivery, and overlap the search window.
check: jq -r '.Records[0] | "\(.eventTime) \(.eventName)"' latest-delivery.json
```output
2026-12-29T03:14:07Z StopLogging
```
== practice
Pick one behaviour: creation of a new local user, or a new SSH authorised key. Write the audit rule, find the record, write the Sigma rule and a three-line runbook, then run the test again from a fresh shell. Success means you can show the raw record, the query result and a benign case the rule handles.
== real
Detection teams keep a test schedule that replays simulations and checks that the alert arrived, turning broken pipelines into tickets before an attacker finds them. New rules often come out of incidents and purple team exercises. Retiring rules is as important as adding them; a rule tied to a decommissioned system only costs attention.
== takeaways
- Verify the trace exists before writing logic.
- Detect the change made, not only the tool used.
- A rule is finished when a repeatable test fires it.
- Watch for attempts to disable logging, successful or not.

> [!TIP] Name test files and users with a clear `detection-test` marker and announce the time. The SOC can then confirm the alert without opening an incident.
== quiz
? Why match the audit key instead of the command name `vi`?
+ Any program that changes the watched file is then caught
- The audit log does not record command names
- Keys encrypt the record in transit
- Editors are not allowed to write sudoers files
= Behaviour is harder to sidestep than a tool name.
? A simulation produced a host record but no alert. What is the next step?
+ Check whether the raw event reached the SIEM
- Raise the rule severity
- Delete and recreate the audit watch
- Widen the rule to all audit events
= Follow the chain link by link.
? Why alert on a StopLogging call that was denied?
+ Someone tried to hide activity and holds some credential
- Denied calls still stop the trail briefly
- The provider bills for denied calls
- Denied calls are not recorded elsewhere in the account
= The attempt itself reveals intent and a compromised or misused identity.
? Which detection is easiest for an attacker to evade?
+ One matching the hash of a specific file
- One matching changes to sudoers files
- One matching stopped audit logging
- One matching creation of new local users
= Changing one byte changes the hash.
? Where should attack simulations be run?
+ In an authorised lab or agreed window with the SOC informed
- On production during peak load without notice
- On any host reachable from the laptop
- Only on the SIEM server itself
= Authorisation and notice keep testing from becoming an incident.
@@ cybersecurity-zero-hero-m09-incident-response-and-forensics
summary: Contain an intrusion while preserving evidence, build a timeline and recover to a trustworthy state.
minutes: 50
== overview
Incident response is the organised handling of a security event: prepare, detect, analyse, contain, remove the cause, recover and learn. Forensics is the careful collection and reading of evidence so that conclusions hold up.

The two pull against each other. Rebooting or reinstalling stops the bleeding and destroys what would tell you how they got in, what they took and where else they are. Deciding the order in advance avoids arguing about it at 3 a.m.

Full forensic imaging is not justified for every blocked phishing attachment. Scale effort to impact and to legal needs. When litigation, regulators or law enforcement may be involved, bring in counsel early and use trained examiners; a well-meant cleanup can spoil evidence.
== how
Collect the most volatile data first: memory, network connections and processes; then temporary files; then disks; then remote logs and backups, which change least. Every command run on a live host alters it a little, so record what you ran and when, send output off the machine, and hash every file you collect.

**Chain of custody** records who collected each item, when, from where, its hash and every handover.

| Containment | Keeps memory | Stops attacker | Note |
|---|---|---|---|
| Restrict security group | yes | new connections | tracked connections may persist |
| Unplug or isolate with EDR | yes | yes | EDR keeps a management path |
| Stop the VM | no | yes | disk preserved |
| Terminate the instance | no | yes | may delete the disk |

Scope before eradicating: if you clean one host while the intruder holds a stolen cloud key or a second server, they return. Then remove all footholds at once, rotate secrets the compromised system could read, and rebuild from known good images, not by deleting suspicious files. Watch closely after recovery.

> [!GOTCHA] Changing an AWS security group does not necessarily cut connections that are already tracked. An attacker's open session can survive the isolation you just applied.
== diagram flow | Handling a compromised server
Declare :: lead, severity and a private channel
Capture :: memory, connections, processes, disk snapshot
Contain :: cut access without destroying state
Scope and eradicate :: find every foothold, rotate secrets
Recover :: rebuild, restore, monitor, review
== walkthrough
Examine a suspicious process on a Linux host, preserve its program and the disk, and verify the collected files.
== example A process running from a deleted file
The program file was removed after start, but the kernel still holds it open.

```bash
$ sudo ls -l /proc/4412/exe
lrwxrwxrwx 1 www-data www-data 0 Dec 29 03:40 /proc/4412/exe -> '/tmp/.x/kworker (deleted)'
$ sudo ss -tnp | grep 'pid=4412'
ESTAB 0      0      10.0.2.15:48812 203.0.113.66:443 users:(("kworker",pid=4412,fd=3))
```
== example Preserve the program and record hashes
The destination is external evidence storage mounted for this case.

```bash
$ sudo cp /proc/4412/exe /mnt/evidence/C-311/pid4412.bin
$ cd /mnt/evidence/C-311 && sha256sum pid4412.bin processes.txt connections.txt | tee SHA256SUMS
3b7e...c91a  pid4412.bin
91f0...44de  processes.txt
c2a5...07bb  connections.txt
```
== example Snapshot the disk before changing it
Tag the snapshot with the case so that cleanup jobs leave it alone.

```bash
$ aws ec2 create-snapshot --volume-id vol-0abc123def4567890 --description "C-311 web01 before containment" \
  --tag-specifications 'ResourceType=snapshot,Tags=[{Key=case,Value=C-311}]' \
  --query '[SnapshotId,State]' --output text
snap-0123456789abcdef0	pending
```
== fail The attacker returns a day after cleanup
cause: A second foothold remained, such as a cron job, an added SSH key or a stolen access key.
fix: Re-scope using all evidence, search every host for the same indicators, rebuild affected systems and rotate every reachable secret together.
check: sudo grep -rl '203.0.113.66' /etc/cron* /var/spool/cron /etc/systemd/system
```output
/etc/systemd/system/sysupdate.service
```
== fail The logs for the period of the intrusion are gone
cause: Only local logs existed, and they were rotated away or erased.
fix: Look for copies in the SIEM, provider activity logs and backups; afterwards ship logs off the host with integrity protection.
check: sudo journalctl --list-boots
```output
 0 5d1c0f3a2b9e4c7d8f6a1b2c3d4e5f60 Tue 2026-12-29 03:58:02 UTC—Tue 2026-12-29 05:10:44 UTC
```
== fail Evidence is challenged because its handling is unclear
cause: No hashes or record of who held the files, or analysis was done on the original.
fix: Hash at collection, work on copies and keep the custody log. State honestly what was not recorded.
check: cd /mnt/evidence/C-311 && sha256sum -c SHA256SUMS
```output
pid4412.bin: OK
processes.txt: FAILED
connections.txt: OK
sha256sum: WARNING: 1 computed checksum did NOT match
```
== practice
On an isolated lab VM, start a harmless long-running program from `/tmp`, delete the file, and open a connection to a second lab VM. Respond as if it were hostile: capture process list and connections, recover the binary from `/proc`, snapshot the VM, then isolate it. Write a timeline in UTC with each command. Success means a colleague can reproduce your conclusions from the collected files alone.
== real
Prepared teams have response tooling and permissions ready, a contact list outside the company systems, a retainer with a forensic firm and rehearsed tabletop exercises. Notification clocks, such as the GDPR's 72 hours to the supervisory authority after becoming aware of a reportable personal data breach, make early legal involvement necessary. Blameless reviews produce the changes that prevent a repeat.
== takeaways
- Capture volatile evidence before actions that destroy it.
- Scope fully, then eradicate everything together.
- Hash, label and track each item collected.
- Rebuild from trusted images instead of cleaning in place.

> [!TIP] Prepare an empty timeline template with columns for UTC time, source, fact and who recorded it. Filling it from the first minute is far easier than reconstructing it.
== quiz
? Which should be captured first on a running compromised host?
+ Memory, connections and processes
- Last month's backups
- The package list
- The disk partition table
= Volatile data disappears on reboot or process exit.
? A malicious process's file was deleted. How can you still obtain it?
+ Copy it through the process's `/proc` exe link while it runs
- Restore it from the shell history
- Read it from the systemd journal
- Reboot so the file is recreated
= The kernel keeps the inode while the process holds it.
? Why hash evidence at collection time?
+ Later copies can be shown to be unchanged
- Hashing encrypts the files for transport
- It removes malware from the copy
- It records who collected the file
= Custody records say who; hashes show integrity.
? Why is cleaning one host before scoping a mistake?
+ Other footholds remain and the intruder learns they are detected
- Cleaning always destroys the hypervisor
- Logs stop once a host is cleaned
- Scoping is only possible on a dirty host
= Coordinated eradication avoids a game of chase.
? You isolated a VM by changing its security group but traffic continues. Why?
+ Already established tracked connections can persist
- Security groups apply only after reboot
- Outbound rules cannot be changed
- The snapshot keeps the network open
= Verify the isolation and close sessions by another means if needed.
@@ cybersecurity-zero-hero-m10-enterprise-compliance-programs
summary: Turn frameworks into owned controls with evidence collected continuously and exceptions that expire.
minutes: 40
== overview
A compliance programme shows customers, auditors and regulators that the organisation does what it says about security. Common targets are ISO/IEC 27001 (a certifiable management system), SOC 2 (an auditor's report against the Trust Services Criteria), PCI DSS (required where card data is handled) and laws such as the GDPR or HIPAA.

Without a programme, each audit is a scramble for screenshots, and every framework is treated as separate work although they ask for much the same things: access control, change management, logging, incident handling.

Compliance is not security. A passing report describes a scope and a period, and an attacker is not bound by either. Do not pursue a certification nobody asks for, and do not write policies describing practices you do not follow: the gap is itself a finding.
== how
Build one internal **control set** and map it to each framework. Every control has a statement, an owner, a frequency, the evidence that proves it and the systems in scope. Scope comes first: segmenting the card environment or limiting the certified service reduces work honestly.

| Framework | Output | Looks at |
|---|---|---|
| ISO/IEC 27001:2022 | certificate, surveillance audits | management system, risks, Annex A controls |
| SOC 2 Type I | report | control design at a date |
| SOC 2 Type II | report | operation over a period |
| PCI DSS 4.0.1 | assessment or self-assessment | cardholder data environment |

ISO 27001 requires a risk assessment and a Statement of Applicability saying which of the 93 Annex A controls apply and why.

Evidence is better generated than gathered: configuration checks on a schedule, ticket and pull request history, access review records. An auditor will pick samples from a full population, such as all production changes in the period, and expects the control to hold for each.

> [!GOTCHA] A control that passes today says nothing about last March. For a period-based audit, a month in which the check did not run is a gap you cannot fill afterwards.
== diagram map | One control set, many obligations | Internal controls
ISO 27001 :: management system and Annex A
SOC 2 :: trust services criteria
PCI DSS :: card data requirements
Privacy law :: rights, records and breach notice
Customer contracts :: specific security promises
== walkthrough
Define a control as data, test a population against it and read an automated cloud configuration result.
== example A control record with a test
Keeping controls in a repository gives history and review.

```yaml
id: CHG-01
statement: Every production change is reviewed by someone other than the author
owner: platform-lead
frequency: per change, verified monthly
maps_to: ["ISO27001 A.8.32", "SOC2 CC8.1"]
evidence: merged pull requests with reviewer
```
== example Test the whole population, not a sample
Each line is a merged production change for the month.

```bash
$ cat changes_2026_11.csv
pr,author,reviewer
801,ana,li
802,li,ana
803,sam,sam
804,ana,
$ awk -F, 'NR>1 && ($3=="" || $3==$2) {print "EXCEPTION pr=" $1; n++} END{print n+0, "of", NR-1, "changes failed"}' changes_2026_11.csv
EXCEPTION pr=803
EXCEPTION pr=804
2 of 4 changes failed
```
== example Continuous configuration results
AWS Config evaluates rules and reports each one's state.

```bash
$ aws configservice describe-compliance-by-config-rule \
  --config-rule-names s3-bucket-public-read-prohibited iam-user-mfa-enabled \
  --query 'ComplianceByConfigRules[].[ConfigRuleName,Compliance.ComplianceType]' --output text
s3-bucket-public-read-prohibited	COMPLIANT
iam-user-mfa-enabled	NON_COMPLIANT
```
== fail The auditor finds months with no evidence
cause: Evidence was produced by hand before audits, so periods without a reminder were never recorded.
fix: Schedule collection, alert when a job fails and store results with timestamps in protected storage. Disclose the past gap.
check: ls evidence/CHG-01/ | tail -n 3
```output
2026-07.csv
2026-08.csv
2026-11.csv
```
== fail Scope is much larger than expected
cause: Card or regulated data flows into general systems such as logs, tickets and analytics.
fix: Trace data flows, stop or mask the copies and segment the systems that must hold it.
check: grep -rlE '[0-9]{13,19}' /var/log/app/ | head -n 3
```output
/var/log/app/payments-2026-12-28.log
```
== fail Exceptions accumulate and never close
cause: Risk acceptances have no expiry or accountable approver.
fix: Require an owner, reason, compensating control and end date, and report expired ones to leadership.
check: awk -F, 'NR>1 && $3<"2026-12-29" {print $1, $3}' exceptions.csv
```output
EX-004 2026-03-31
EX-009 2026-09-30
```
== practice
Choose five controls (access review, MFA, backup restore, change review, log retention). For each, write the record in YAML, a script or command that produces evidence with a timestamp, and the framework references you are confident of after reading the source. Run the set twice a week apart. Success means a stranger can tell, from the files alone, whether each control operated.
== real
Mature programmes have a small compliance function that sets the control set and an engineering owner for each control. Checks run in pipelines and cloud accounts, and failures become ordinary tickets with deadlines. Customer questionnaires are answered from the same evidence. The persistent problem is scope creep from new products, so compliance review belongs in the launch checklist, not the audit month.
== takeaways
- One control set mapped to many frameworks avoids duplicate work.
- Scope deliberately and keep regulated data contained.
- Automate evidence and notice when collection stops.
- A report states what was tested over a period, not that you are secure.

> [!TIP] Before buying a compliance platform, run three controls by script for a quarter. You will know what evidence you actually have and what the tool must connect to.
== quiz
? What does a SOC 2 Type II report add over Type I?
+ Testing that controls operated over a period
- A certificate valid for three years
- A review of card data handling
- A guarantee that no breach occurred
= Type I addresses design at a point in time.
? What is the Statement of Applicability in ISO 27001?
+ The list of Annex A controls with whether and why they apply
- The auditor's opinion on operating effectiveness
- A customer contract describing uptime
- The incident report sent to a regulator
= It links the risk assessment to the chosen controls.
? Card numbers are found in application logs. What is the compliance effect?
+ The logging systems now fall into the cardholder data scope
- Nothing, because logs are not databases
- Only the developer who wrote the code is in scope
- The data becomes exempt once rotated
= Wherever the data flows, the requirements follow.
? A monthly control was skipped in September. What should you do?
+ Record the gap honestly, explain it and fix the schedule
- Create a September record dated back
- Delete the other months to stay consistent
- Remove the control from the set
= Fabricated evidence is far worse than a documented exception.
? Why define an owner for every control?
+ Someone is accountable for operating it and fixing failures
- Auditors only speak to control owners
- Owners can approve their own exceptions silently
- Frameworks count controls per employee
= Unowned controls decay without anyone noticing.
