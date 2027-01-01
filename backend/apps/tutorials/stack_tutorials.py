"""Written courses for the five grouped stacks (platform-ops, k8s-platform, web-identity, sec-engineering, hpc-storage).

One course per stack, one lesson per tool family; each stack's labs name their course in `linked_tutorial`.
Commands are the real tools' own; no output is reproduced here.
"""
from __future__ import annotations

from .quiz_bank import PASS_SCORE
from .track_tutorials import question, table

# course slug -> (topic, course title, lessons)
# lesson: (title, lab, idea, commands, failures ((symptom, check, fix) x3), extra quiz ((q, right, wrong x3, why) x2))
COURSES = {
    "platform-ops-zero-hero": ("Platform Operations", "Messaging and CI: zero to hero", (
        ("Kafka: lag and replication", "msg-kafka-consumer-lag",
         "A topic is split into partitions. Each partition is an append-only log with one leader and some followers; the followers that are caught up form the in-sync replica set (ISR). A consumer group shares the partitions among its members and records how far it has read as an offset. Lag is the log end offset minus that committed offset. A group cannot use more active consumers than there are partitions.",
         "kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group orders\nkafka-topics.sh --bootstrap-server localhost:9092 --describe --under-replicated-partitions",
         (("Lag grows steadily", "Describe the group: members, partitions and lag per partition", "Start or repair consumers, up to one per partition"),
          ("Partitions are under-replicated", "Describe under-replicated partitions and find the broker missing from the ISR", "Bring that broker back and let it catch up"),
          ("Producers with acks=all fail while a broker is down", "Compare the ISR size with min.insync.replicas", "Restore replicas rather than lowering the minimum")),
         (("What is consumer lag?", "Log end offset minus the committed offset", "The number of brokers that are down", "The size of a message in bytes", "The time a producer waits before sending", "It counts what is written but not yet processed."),
          ("What happens to a sixth consumer in a group reading a five-partition topic?", "It is idle until another member leaves", "It reads the same messages as the others", "It creates a sixth partition", "It becomes the partition leader", "A partition is read by one member of a group at a time."))),
        ("RabbitMQ: permissions and dead letters", "msg-rabbit-access-refused",
         "Publishers send to an exchange, which routes to queues through bindings. Users are granted permissions per virtual host as three regular expressions: configure, write and read. A message that is rejected without requeue, or expires, is sent to the queue's dead-letter exchange if it has one; without that, a poison message is redelivered for ever or lost.",
         "rabbitmqctl list_permissions -p /shop\nrabbitmqctl list_queues -p /shop name messages messages_unacknowledged consumers\nrabbitmqctl list_bindings -p /shop",
         (("ACCESS_REFUSED when a service connects or publishes", "Read the broker log and list the user's permissions on that vhost", "Grant only the configure, write and read patterns the service needs"),
          ("One message is redelivered endlessly", "Watch the redelivered flag and the consumer's error", "Reject without requeue into a dead-letter queue and inspect it there"),
          ("Published messages vanish", "List the bindings of the exchange", "Bind the queue with the routing key the publisher uses")),
         (("In which three parts are RabbitMQ permissions granted?", "configure, write and read", "create, read and delete", "admin, user and guest", "publish, ack and nack", "Each is a regular expression over resource names in one vhost."),
          ("Where should a message that can never be processed go?", "A dead-letter queue", "Back to the head of its queue", "A larger queue", "The default vhost", "It stops blocking others and stays available for inspection."))),
        ("GitLab CI pipelines", "ci-gitlab-needs-order",
         "A pipeline is jobs grouped in stages. Stages run in order; `needs` lets a job start as soon as the jobs it names finish, and then it receives their artifacts. A runner picks a job only when its tags match the job's tags. A job with no matching runner stays pending, which is a scheduling problem and not a script failure.",
         "glab ci lint\nglab ci view\ngitlab-runner list\ngitlab-runner verify",
         (("A job stays pending (stuck)", "Compare the job's tags with the online runners' tags", "Fix the tag on the job or register a runner that has it"),
          ("A later job cannot find a build output", "Check artifacts on the producer and needs or dependencies on the consumer", "Publish the file as an artifact and declare the dependency"),
          ("A job runs before the one it depends on", "Read stages and needs together", "Name the producer in needs, or put it in an earlier stage")),
         (("What does needs change?", "A job starts when the named jobs finish, not when the whole stage does", "It installs system packages", "It adds a manual approval", "It retries the job", "It turns the stage order into a dependency graph."),
          ("Why can a valid job stay pending for ever?", "No online runner matches its tags", "Its script has a syntax error", "Its artifacts are too large", "The branch is protected from reading", "Only a matching runner can take it."))),
        ("Jenkins agents and credentials", "ci-jenkins-secret-in-file",
         "The controller schedules builds; agents run them. A stage asks for an agent by label, and waits while no online agent has it. Secrets belong in the credentials store and are bound to variables only for the steps that need them. A secret written into the Jenkinsfile or a repository must be treated as leaked: remove it and rotate it.",
         "java -jar jenkins-cli.jar list-credentials system::system::jenkins\njava -jar jenkins-cli.jar console my-job\ngit log -p -S 'token' -- Jenkinsfile",
         (("Still waiting to schedule task", "Compare the label in the Jenkinsfile with the agents that are online", "Bring the agent online or use a label that exists"),
          ("A token is visible in the repository or console log", "Search the history and the build log", "Move it to a credential, use withCredentials and rotate the old token"),
          ("The credential is not found", "Check the id and the scope or folder it is stored in", "Use the exact id in a scope the job can see")),
         (("After removing a secret from a file, what is still required?", "Rotate it, because history and logs keep it", "Nothing", "Rename the file", "Restart the agent", "Anyone who saw the old value can still use it."),
          ("What selects the agent for a stage?", "Its label", "The job name", "The Git branch", "The controller's hostname", "Labels describe what an agent can do."))),
    )),
    "k8s-platform-zero-hero": ("Kubernetes Platform", "Kubernetes platform: add-ons, Cilium and OpenShift", (
        ("Operators and custom resources", "addon-crd-missing-claim",
         "A CustomResourceDefinition adds a new kind to the API; a controller (operator) watches objects of that kind and makes the cluster match them. Applying an object before its CRD exists is rejected. An object that exists but is ignored usually means the controller is not running, lacks RBAC, or does not watch that namespace or class.",
         "kubectl get crd\nkubectl api-resources | grep -i <kind>\nkubectl describe <kind> <name>\nkubectl logs -n <addon-ns> deploy/<controller>",
         (("no matches for kind", "kubectl get crd", "Install the add-on's CRDs, then apply the object"),
          ("The object is accepted but nothing happens", "Read its status and events, then the controller log", "Start the controller or correct the reference it cannot resolve"),
          ("The controller logs forbidden", "kubectl auth can-i --as with its service account", "Grant the missing verb on that resource to its role")),
         (("What does a CRD do on its own?", "Adds a kind to the API; it performs no action", "Runs a pod", "Schedules nodes", "Creates a service", "The controller does the work."),
          ("Where does an operator report what it did?", "The object's status and events", "The node's dmesg", "The kubeconfig", "The image registry", "Status is the controller's answer."))),
        ("Autoscaling and backup: KEDA, Karpenter, Velero", "addon-keda-not-scaling",
         "KEDA turns an external measure, such as queue length, into a horizontal pod autoscaler through a ScaledObject. Karpenter adds nodes for pods that cannot be scheduled, inside the limits of a NodePool. Velero backs up API objects and volumes to object storage; a backup is only useful once a restore has been checked.",
         "kubectl describe scaledobject <name>\nkubectl get hpa\nkubectl get nodepool -o yaml\nvelero backup get\nvelero restore describe <name> --details",
         (("The workload does not scale on its queue", "Describe the ScaledObject: trigger errors and target name", "Correct the target, trigger address or authentication"),
          ("Pods stay Pending although Karpenter runs", "Read the pod events and the NodePool limits", "Raise the limit or reduce requests"),
          ("A restore finishes with missing objects", "velero restore describe with details", "Include the namespace or resources in the backup and restore again")),
         (("What does a ScaledObject create?", "A HorizontalPodAutoscaler driven by an external measure", "A new node", "A backup schedule", "A network policy", "KEDA manages the autoscaler for you."),
          ("When is a backup proven?", "When a restore from it has been checked", "When it shows Completed", "When it is scheduled", "When it is in object storage", "Completed says it was written, not that it is usable."))),
        ("Cilium network policy", "cil-egress-dns",
         "Cilium enforces policy with eBPF by pod identity taken from labels, not by IP address. Once any policy selects a pod for a direction, everything not allowed in that direction is dropped. An egress policy therefore has to allow DNS as well as the real destination, or names stop resolving.",
         "kubectl get ciliumnetworkpolicy -A\ncilium status\nhubble observe --verdict DROPPED --namespace <ns>",
         (("Names stop resolving after an egress policy", "hubble observe for drops to kube-dns", "Allow egress to kube-dns on port 53"),
          ("A permitted client is still dropped", "Compare the policy's label selectors with the pod labels", "Match the labels the pods really carry"),
          ("The connection times out on one port only", "Read toPorts and the service's target port", "Allow the port the container listens on")),
         (("What does Cilium base identity on?", "Pod labels", "Pod IP addresses", "Node names", "DNS suffixes", "IPs change; labels describe the workload."),
          ("What happens to unlisted traffic once a policy selects a pod for egress?", "It is dropped", "It is logged and allowed", "It is rate limited", "Nothing changes", "Selection switches that direction to default deny."))),
        ("OpenShift: SCCs, quota and rollouts", "ocp-scc-anyuid",
         "OpenShift admits a pod through a Security Context Constraint. The default, restricted-v2, runs containers with an arbitrary non-root user id, so images that insist on a fixed user or root fail. A ResourceQuota caps what a project may request. Prefer fixing the image to granting a wider SCC.",
         "oc describe pod <pod>\noc get pod <pod> -o jsonpath='{.metadata.annotations.openshift\\.io/scc}'\noc describe quota -n <project>\noc rollout status deploy/<name>\noc rollout undo deploy/<name>",
         (("Permission denied writing inside the container", "Check which SCC admitted the pod and the file ownership in the image", "Make the path group-writable, or grant a narrow SCC to one service account"),
          ("exceeded quota when creating pods", "oc describe quota", "Lower requests or raise the quota deliberately"),
          ("A rollout stalls on new pods that fail", "oc rollout status and the new pod's logs", "Undo the rollout, fix the image or settings and deploy again")),
         (("Which user id does restricted-v2 give a container?", "An arbitrary non-root id from the project's range", "Always 0", "Always 1000", "The id written in the image", "Images must not depend on a fixed user."),
          ("Who should receive an extra SCC?", "Only the service account that needs it", "Every authenticated user", "The default service account of all projects", "The cluster administrators", "Keep the exception as small as possible."))),
    )),
    "web-identity-zero-hero": ("Web and Identity", "Web, TLS, Vault and identity", (
        ("Reverse proxies and health checks", "web-nginx-502-upstream",
         "A reverse proxy answers the client and opens its own connection to a backend. 502 means it got no valid answer from the backend; 503 in HAProxy usually means no server is healthy. Health checks decide which servers receive traffic, so a wrong check path takes healthy servers out.",
         "nginx -t\ntail -n 50 /var/log/nginx/error.log\nss -ltnp\ncurl -i http://127.0.0.1:8080/health\nhaproxy -c -f /etc/haproxy/haproxy.cfg",
         (("502 Bad Gateway", "The proxy error log and whether the upstream port is listening", "Start the backend or point the upstream at the right address"),
          ("503 with all servers DOWN", "Compare the check path and expected status with what the backend returns", "Correct the health check"),
          ("A config change has no effect", "nginx -t, then reload", "Fix the syntax and reload the service")),
         (("What does 502 from a proxy say?", "The backend gave no valid response", "The client certificate expired", "The page does not exist", "The request was too large", "The proxy itself is up."),
          ("Why test the configuration before reloading?", "A broken file is reported without disturbing the running service", "It is faster", "It restarts the backend", "It renews certificates", "Check first, then apply."))),
        ("TLS certificates", "web-tls-certificate-expired",
         "A server presents its certificate and the intermediates; the client checks dates, the name in the subject alternative names, and a chain up to a root it trusts. The private key must match the certificate. Renewal is not finished until the server has loaded the new file.",
         "openssl x509 -in server.crt -noout -subject -enddate -ext subjectAltName\nopenssl s_client -connect host:443 -servername host -showcerts </dev/null\nopenssl verify -CAfile ca.crt -untrusted intermediate.crt server.crt",
         (("certificate has expired", "openssl x509 -enddate on the file being served", "Issue a new certificate, install it and reload"),
          ("unable to get local issuer certificate", "See which certificates s_client receives", "Serve the intermediate together with the leaf"),
          ("Name mismatch", "Read subjectAltName", "Issue a certificate that lists the host name used")),
         (("Which field must contain the host name a client uses?", "Subject alternative name", "Serial number", "Issuer", "Key usage", "Modern clients ignore the common name."),
          ("A renewed file is in place but the old certificate is still served. Why?", "The server has not reloaded it", "Certificates are cached in DNS", "The old one cannot be replaced", "The root must be renewed", "The process keeps the old one in memory."))),
        ("Vault: seal and policies", "web-vault-sealed-and-policy",
         "Vault starts sealed: its data is encrypted and unreadable until enough unseal key shares are given. After that, a token's policies decide which paths it may use; anything not granted is denied. In the KV version 2 engine the policy path includes data/.",
         "vault status\nvault operator unseal\nvault token lookup\nvault policy read app\nvault kv get secret/app",
         (("Vault is sealed", "vault status", "Unseal with the required number of key shares"),
          ("permission denied on a secret that exists", "Compare the token's policy paths with the KV v2 API path", "Grant read on secret/data/<name>"),
          ("A token stops working", "vault token lookup for its expiry", "Issue a new token and renew it before it expires")),
         (("What can a sealed Vault do?", "Report its status, but not serve secrets", "Serve reads only", "Create new tokens", "Rotate certificates", "Its encryption key is not in memory."),
          ("What is denied by default?", "Every path no policy grants", "Only writes", "Only deletes", "Nothing", "Policies are allow lists."))),
        ("Kerberos, directories and single sign-on", "idm-kerberos-clock-skew",
         "Kerberos issues time-limited tickets, so clocks must agree (five minutes by default). A service proves itself with keys in a keytab, which must match the current key version. Leavers must be removed from groups as well as disabled. In single sign-on the identity provider only redirects to addresses registered exactly.",
         "timedatectl\nchronyc tracking\nklist -k /etc/krb5.keytab\nkvno host/app01\nldapsearch -x -b dc=example,dc=com uid=alex memberOf",
         (("Clock skew too great", "timedatectl and chronyc tracking", "Restore time synchronisation"),
          ("Keytab key version no longer accepted", "Compare klist -k with kvno", "Export a new keytab for the current key"),
          ("redirect_uri mismatch at sign-in", "Compare the address sent with the registered one", "Register the exact address the application uses")),
         (("Why does Kerberos care about clocks?", "Tickets are valid only for a time window", "Keys are derived from the date", "DNS needs it", "Passwords expire hourly", "This limits replay of stolen messages."),
          ("What must happen when a person leaves?", "Disable the account and remove its group memberships", "Delete their files only", "Change the domain name", "Restart the directory", "Memberships grant access wherever they are trusted."))),
    )),
    "sec-engineering-zero-hero": ("Security Engineering", "Detection engineering and policy as code", (
        ("Writing Sigma detections", "det-encoded-powershell",
         "A Sigma rule describes log events in a vendor-neutral YAML file: the log source, named selections and a condition that combines them. A good rule matches the behaviour, not one exact command line, and is checked against both malicious and ordinary events before it is enabled.",
         "sigma check rule.yml\nsigma convert -t splunk -p sysmon rule.yml",
         (("The rule misses a real attack", "Compare field names and values with a sample event", "Use modifiers such as contains and cover the short forms of a switch"),
          ("The rule fires on normal administration", "Review the matched events", "Add a narrow filter and use condition: selection and not filter"),
          ("The rule never fires", "Check logsource category and product", "Point it at the events that actually carry the fields")),
         (("What does condition: selection and not filter do?", "Matches the selection except what the filter describes", "Matches either", "Disables the rule", "Matches only the filter", "Filters remove known good cases."),
          ("What should a rule be tested against?", "Both malicious and benign events", "Only the attack", "Only the rule syntax", "Production alerts after release", "Silence on normal activity matters as much as the hit."))),
        ("Process behaviour: parents, LSASS and noise", "det-office-child-shell",
         "Attacks often show as unusual relationships: an office program starting a shell, or an unexpected process opening LSASS memory. Process creation and process access events carry the parent, the target and the access rights. Exclude by exact path, never by name alone, because names are easy to copy.",
         "sigma check rules/\nsigma list targets",
         (("Renamed tools slip past", "Look at what the rule keys on", "Match behaviour and original file name, not only the file name"),
          ("Security software floods the LSASS rule", "Group the alerts by source image", "Filter the known products by full path"),
          ("A child shell is missed", "Check the ParentImage values", "Match the end of the path for each office program")),
         (("Why filter by full path?", "A file name alone can be imitated", "Paths are shorter", "Names are case sensitive", "It runs faster", "Attackers name tools after trusted ones."),
          ("What is LSASS holding?", "Credential material of signed-in users", "The event log", "DNS records", "Scheduled tasks", "That is why reading it is a warning sign."))),
        ("Admission policies", "pol-no-root-pods",
         "Policy as code checks resources before they are accepted. A policy says which objects it applies to, what must be true and whether a violation is only reported (audit) or refused (enforce). Start in audit, read the report, then enforce. A policy that is too broad blocks the system's own workloads.",
         "kubectl get clusterpolicy\nkubectl get policyreport -A\nkubectl apply --dry-run=server -f pod.yaml",
         (("Every deployment is refused", "Read the refusal message and the policy's match block", "Narrow the match or correct the condition"),
          ("A forbidden pod is still admitted", "Check the enforcement action and the kinds matched", "Set enforce and include the kind"),
          ("Existing pods violate the new rule", "Read the policy report", "Fix the workloads; admission does not restart what already runs")),
         (("What is audit mode for?", "To see violations before blocking anything", "To delete violating pods", "To speed admission up", "To encrypt reports", "It shows the impact safely."),
          ("What happens to running pods when an enforcing policy is added?", "They keep running and appear in reports", "They are deleted", "They are restarted", "They are patched", "Admission acts on requests."))),
        ("Resource limits and trusted registries", "pol-required-limits",
         "Two common guardrails: every container declares requests and limits, and images come only from registries you trust. Apply the rule to init containers too, and match the registry as a prefix ending in a slash so a look-alike host cannot pass.",
         "kubectl get pods -A -o jsonpath='{..image}'\nkubectl describe pod <pod>\nkubectl apply --dry-run=server -f deploy.yaml",
         (("A pod without limits is admitted", "Check whether the rule covers all containers", "Require limits on containers and init containers"),
          ("An untrusted image passes", "Look at the pattern used for the registry", "Anchor it at the start and include the slash"),
          ("A good image is refused", "Compare the full image name with the allowed prefix", "Use the fully qualified name or add the registry")),
         (("Why end the registry prefix with a slash?", "So a host that merely starts the same does not match", "Registries require it", "It pins the tag", "It enables TLS", "registry.example.com.evil.test would otherwise pass."),
          ("What do limits protect?", "Other workloads on the node", "The image registry", "The API schema", "DNS", "One container cannot take everything."))),
    )),
    "hpc-storage-zero-hero": ("HPC and Storage", "Slurm, InfiniBand, Ceph and ZFS", (
        ("Slurm: drained nodes and pending jobs", "hpc-slurm-drained-node",
         "Slurm's controller allocates nodes to jobs; slurmd runs them. A drained node takes no new work and records a reason. A pending job shows why in the REASON column: resources, priority, or a limit of the partition or account.",
         "squeue -o '%i %j %T %r'\nsinfo -R\nscontrol show node <node>\nscontrol update NodeName=<node> State=RESUME",
         (("A node is drained", "sinfo -R for the reason", "Fix the cause, then resume; leave failed hardware drained"),
          ("A job is pending with a limit reason", "scontrol show job and the partition limits", "Ask for less or use a partition that allows it"),
          ("A resumed node drains again", "Read the slurmd log", "Repair the underlying fault before resuming")),
         (("Which command lists why nodes are unavailable?", "sinfo -R", "squeue -u", "sacct -j", "sbatch --test", "It prints the recorded reasons."),
          ("Should a node waiting for a replacement GPU be resumed?", "No, keep it drained", "Yes, immediately", "Yes, if jobs are waiting", "Only at night", "Jobs placed on it would fail."))),
        ("InfiniBand fabric", "hpc-ib-no-subnet-manager",
         "An InfiniBand fabric needs a subnet manager to give ports their addresses and routes; without one, links sit in the Initialising state. A healthy port is Active and LinkUp at the expected rate. Error counters that keep rising point to a cable or port.",
         "ibstat\nsystemctl status opensm\niblinkinfo\nperfquery",
         (("Ports stay Initializing", "Check that a subnet manager is running", "Start opensm, or the switch's manager"),
          ("A link runs below its rate", "iblinkinfo for width and speed", "Reseat or replace the cable, or correct the port setting"),
          ("Symbol error counters rise", "perfquery twice and compare", "Replace the cable or port that accumulates errors")),
         (("What does a subnet manager do?", "Assigns addresses and computes routes", "Schedules jobs", "Encrypts traffic", "Stores data", "The fabric is not usable without it."),
          ("Which state means a port is ready for traffic?", "Active", "Initializing", "Down", "Polling", "Armed and Initializing are not there yet."))),
        ("Ceph health and quotas", "sto-ceph-osds-down",
         "Ceph stores objects in placement groups spread over OSDs, normally with three copies. A down OSD leaves groups degraded until it returns or is marked out and the data is copied elsewhere. Pools can carry quotas; a full quota stops writes while the cluster itself is healthy.",
         "ceph -s\nceph health detail\nceph osd tree\nceph osd pool get-quota <pool>\nsystemctl status ceph-osd@<id>",
         (("HEALTH_WARN with degraded placement groups", "ceph osd tree for down OSDs", "Restart the daemon, or replace a failed disk"),
          ("Writes fail on one pool only", "Read the pool quota and usage", "Free space or raise the quota"),
          ("A restarted OSD goes down again", "The daemon log and the disk's health", "Replace the disk instead of restarting repeatedly")),
         (("What do degraded placement groups mean?", "Some objects have fewer copies than configured", "All data is lost", "The monitors are down", "The network is encrypted", "The data is still there, with less redundancy."),
          ("Where do you look first?", "ceph health detail", "The client's browser", "The switch console", "The BIOS", "It names what is wrong."))),
        ("ZFS mirrors, snapshots and quotas", "sto-zfs-degraded-mirror",
         "A ZFS pool is built from virtual devices; a mirror survives the loss of one side. Replacing a disk starts a resilver. Snapshots are read-only points in time on the same pool, so they are not backups. A rollback discards everything written after the snapshot.",
         "zpool status -v\nzpool replace <pool> <old> <new>\nzfs list -t snapshot\nzfs get quota,used <dataset>\nzfs rollback <dataset>@<snapshot>",
         (("Pool state DEGRADED", "zpool status for the faulted device", "Replace it and wait for the resilver to finish"),
          ("Disk quota exceeded", "zfs get quota,used and list snapshots", "Remove data or snapshots, or raise the quota"),
          ("Files deleted by mistake", "Look for an earlier snapshot", "Copy them from .zfs/snapshot, or roll back knowing later changes are lost")),
         (("Is a snapshot a backup?", "No, it lives on the same pool", "Yes, always", "Only on mirrors", "Only if compressed", "Losing the pool loses both."),
          ("What does a resilver do?", "Rebuilds data onto the new device", "Deletes snapshots", "Changes quotas", "Exports the pool", "Redundancy returns when it finishes."))),
    )),
}


def _quiz(title: str, failures, extra) -> dict:
    questions = [question(q, right, wrong, why) for q, right, *wrong, why in extra]
    fixes = [fix for _, _, fix in failures]
    for i, (symptom, check, fix) in enumerate(failures):
        questions.append(question(f"{symptom}. What is the right fix?", fix, [f for j, f in enumerate(fixes) if j != i]
                                  + ["Reinstall the operating system and try again"], f"Check first: {check}."))
    return {"title": f"{title}: check your understanding", "pass_score": PASS_SCORE, "questions": questions[:5]}


def _sections(title: str, lab: str, idea: str, commands: str, failures, extra) -> list[dict]:
    rows = [
        ("Overview", f"{idea}"),
        ("Commands to know", f"Read before you change anything.\n\n```bash\n{commands}\n```"),
        ("Common pitfalls & fixes", table(("Symptom", "How to check", "Fix"), failures)),
        ("Practice & assess", "Open the linked lab. Find the evidence for the fault first, change one thing, and check "
                              f"the result with the same command. The lab is graded on the state you leave behind.\n\n"
                              f"Lab: `{lab}`"),
    ]
    out = [{"heading": heading, "body": body} for heading, body in rows]
    out[-1]["quiz_json"] = _quiz(title, failures, extra)
    return out


def build_stack_specs() -> list[dict]:
    """Tutorial specs for the seeder, in the shape of the lesson-track ones."""
    specs = []
    for course, (topic, course_title, lessons) in COURSES.items():
        for number, (title, lab, idea, commands, failures, extra) in enumerate(lessons, 1):
            specs.append({
                "slug": f"{course}-m{number:02d}",
                "title": title,
                "summary": idea.split(". ")[0] + ".",
                "topic": topic,
                "difficulty": "intermediate",
                "level_track": "intermediate",
                "estimated_minutes": 20,
                "playground_slug": "",
                "scenario_slug": lab,
                "order": 1900 + len(specs),
                "course_slug": course,
                "course_title": course_title,
                "module_order": number,
                "seo_title": title,
                "seo_description": idea[:320],
                "seo_keywords": f"{topic.lower()}, tutorial",
                "sections": _sections(title, lab, idea, commands, failures, extra),
            })
    return specs
