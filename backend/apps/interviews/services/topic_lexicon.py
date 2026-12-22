"""Technology lexicon for the offline interview engine.

One place that knows, for every technology the interview studio can be run for:

* how a free-text technology / skill name maps to a canonical **topic** key
  (``resolve_topic("React") -> "javascript"``),
* the **vocabulary** an on-topic answer uses (feeds the depth / relevance scorer),
* the **concepts** a good answer to a question about the topic should cover.

Concepts are the unit of grading: each has ``triggers`` (words in the QUESTION that
make the concept relevant) and ``aliases`` (words/phrases in the ANSWER that show
the candidate covered it).  ``question_signals`` turns a question into the list of
concept names it should be graded against; ``concept_coverage`` reports which of
those an answer covered, weighting a concept the candidate actually *explained*
above one that was merely listed (keyword stuffing).

Pure data + pure functions.  No Django, no network, no randomness.
"""

from __future__ import annotations

import re
from functools import lru_cache

# --------------------------------------------------------------------------- #
# technology / skill name -> topic
# --------------------------------------------------------------------------- #
# Longest alias wins, matched on word boundaries so "java" does not fire inside
# "javascript" and "go" does not fire inside "gold".
_TOPIC_ALIASES: dict[str, tuple[str, ...]] = {
    "kubernetes": ("kubernetes", "k8s", "kubectl", "helm", "openshift", "eks", "gke", "aks", "kustomize"),
    "docker": ("docker", "container", "containers", "containerd", "podman", "compose", "dockerfile"),
    "nginx": ("nginx", "apache", "httpd", "haproxy", "load balancer", "reverse proxy"),
    "linux": ("linux", "rhel", "red hat", "redhat", "ubuntu", "centos", "debian", "bash", "shell", "shell script",
              "shell scripting", "unix", "systemd", "bare metal", "baremetal", "sysadmin"),
    "monitoring": ("prometheus", "grafana", "datadog", "splunk", "elk", "elasticsearch", "monitoring",
                   "observability", "nagios", "zabbix", "new relic", "loki"),
    "aws": ("aws", "amazon web services", "ec2", "s3", "azure", "gcp", "google cloud", "cloud", "lambda"),
    "terraform": ("terraform", "opentofu", "tofu", "pulumi", "cloudformation", "infrastructure as code"),
    "ansible": ("ansible", "puppet", "chef", "saltstack", "configuration management"),
    "ci_cd": ("jenkins", "ci/cd", "cicd", "gitlab ci", "github actions", "argocd", "argo cd", "circleci",
              "devops", "git", "github", "gitlab", "flux", "pipeline"),
    "python": ("python", "django", "flask", "fastapi", "celery", "pandas", "numpy"),
    "security": ("security", "cybersecurity", "devsecops", "vault", "pentest", "owasp", "siem", "iam"),
    "database": ("database", "databases", "sql", "postgres", "postgresql", "mysql", "mariadb", "sqlite", "mongodb",
                 "redis", "kafka", "oracle", "dba", "nosql", "cassandra", "dynamodb"),
    "networking": ("networking", "network", "tcp/ip", "tcp", "dns", "firewall", "vpn", "routing", "wireshark",
                   "nmap", "bgp", "cisco", "switching", "vlan"),
    "java": ("java", "jvm", "spring", "spring boot", "maven", "gradle", "kotlin", "scala", "hibernate", "tomcat"),
    "javascript": ("javascript", "js", "typescript", "react", "react.js", "reactjs", "node", "node.js", "nodejs",
                   "vue", "angular", "html", "css", "frontend", "front-end", "next.js", "nextjs", "redux"),
    "vmware": ("vmware", "vsphere", "esxi", "vcenter", "vsan", "nsx", "vmotion", "hypervisor", "virtualization"),
    "windows": ("windows", "windows server", "active directory", "powershell", "iis", "group policy",
                "microsoft", "exchange", "sccm", "hyper-v"),
    "data_ml": ("machine learning", "ml", "ai", "ai/ml", "ai-ml", "data science", "data-science", "deep learning",
                "prompt engineering", "llm", "gpu", "pytorch", "tensorflow", "mlops", "data engineering"),
}

_ALIAS_TO_TOPIC: list[tuple[str, str]] = sorted(
    ((alias, topic) for topic, aliases in _TOPIC_ALIASES.items() for alias in aliases),
    key=lambda p: -len(p[0]),
)

TOPIC_LABELS = {
    "kubernetes": "Kubernetes", "docker": "Docker", "nginx": "nginx", "linux": "Linux",
    "monitoring": "monitoring", "aws": "cloud", "terraform": "Terraform", "ci_cd": "CI/CD",
    "python": "Python", "ansible": "Ansible", "security": "security", "database": "databases",
    "networking": "networking", "java": "Java", "javascript": "JavaScript/React", "vmware": "VMware",
    "windows": "Windows", "data_ml": "ML/data",
}


def _word_re(alias: str) -> re.Pattern:
    return re.compile(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])")


_ALIAS_RES = [(_word_re(a), t) for a, t in _ALIAS_TO_TOPIC]


def resolve_topic(name: str | None) -> str | None:
    """Map a technology / skill name onto a canonical topic key, or ``None``."""
    low = (name or "").strip().lower()
    if not low:
        return None
    for rx, topic in _ALIAS_RES:
        if rx.search(low):
            return topic
    return None


# --------------------------------------------------------------------------- #
# concepts: (name, question-side triggers, answer-side aliases)
# --------------------------------------------------------------------------- #
Concept = tuple[str, tuple[str, ...], tuple[str, ...]]

CONCEPTS: dict[str, list[Concept]] = {
    "kubernetes": [
        ("pod events from kubectl describe", ("crashloop", "stuck", "pending", "pod", "fail", "debug"),
         ("kubectl describe", "describe pod", "describe the pod", "read the events", "pod events", "events")),
        ("logs of the previous container", ("crashloop", "crash", "restart", "debug", "exit"),
         ("--previous", "previous logs", "previous container", "kubectl logs", "container logs", "check the logs", "read the logs")),
        ("exit code and OOMKilled", ("crashloop", "oomkilled", "oom", "memory", "killed"),
         ("exit code", "oomkilled", "oom killed", "137", "out of memory")),
        ("liveness and readiness probes", ("probe", "liveness", "readiness", "crashloop", "rollout", "zero-downtime", "healthy"),
         ("liveness", "readiness", "startup probe", "probe")),
        ("resource requests and limits", ("oom", "memory", "cpu", "evict", "noisy", "schedul", "starve", "limit"),
         ("memory limit", "resource limit", "requests and limits", "limits", "resource requests", "request and limit", "quota")),
        ("rolling update strategy", ("rollout", "zero-downtime", "deploy", "rolling"),
         ("rollingupdate", "rolling update", "maxunavailable", "maxsurge", "rolling")),
        ("automatic rollback trigger", ("rollback", "rollout", "abort", "undo", "canary"),
         ("rollout undo", "rollback", "roll back", "abort", "canary", "argo rollouts", "revert")),
        ("graceful shutdown and draining", ("zero-downtime", "rollout", "drain", "downtime"),
         ("prestop", "grace period", "terminationgraceperiod", "drain", "connection draining", "graceful")),
        ("configmaps and secrets", ("crashloop", "config", "secret", "environment"),
         ("configmap", "secret", "env var", "environment variable", "mounted config")),
        ("scheduling constraints", ("schedul", "noisy", "tenant", "node", "starve", "autoscal", "pending"),
         ("taint", "toleration", "affinity", "priorityclass", "node selector", "resource quota", "limit range", "cluster autoscaler")),
        ("deployment vs statefulset", ("deployment", "statefulset", "difference"),
         ("stable identity", "persistent volume", "ordered", "stateful", "replica set", "stateless", "headless service")),
        ("verification after the fix", ("debug", "crashloop", "rollout", "verify"),
         ("kubectl get pods", "kubectl rollout status", "verify", "watch", "confirm", "restarts stop", "stays stable")),
        ("etcd and control plane recovery", ("etcd", "control plane", "master", "corrupt", "recovery"),
         ("etcd snapshot", "etcdctl", "snapshot restore", "quorum", "restore", "member")),
        ("multi-cluster identity and failover", ("multi-cluster", "multi-region", "regulated", "platform", "failover"),
         ("federation", "service mesh", "oidc", "workload identity", "global load balancer", "failover", "gitops", "policy")),
    ],
    "docker": [
        ("image vs container and layers", ("image", "container", "layer", "difference"),
         ("read-only layer", "layers", "layer cache", "writable layer", "union filesystem", "immutable", "instance of an image")),
        ("small production images", ("small", "image", "production"),
         ("multi-stage", "distroless", "alpine", "slim", "dockerignore", "minimal base", "no build tools")),
        ("container exit diagnosis", ("exit", "start", "no logs", "immediately"),
         ("docker logs", "docker inspect", "exit code", "entrypoint", "cmd", "docker run -it", "docker ps -a")),
        ("secrets kept out of layers", ("secret", "layer", "baked"),
         ("build secret", "buildkit", "--secret", "runtime secret", "vault", "env at runtime", "never copy")),
        ("memory leak containment", ("leak", "memory", "long-running"),
         ("docker stats", "memory limit", "--memory", "oom", "restart policy", "cgroup", "heap")),
        ("scan sign and gate images", ("scan", "sign", "vulnerable", "pipeline", "supply"),
         ("trivy", "cosign", "sbom", "admission", "policy", "block the build", "signature")),
        ("registry auth network isolation", ("pull", "registry", "auth", "hosts"),
         ("docker login", "credential", "dns", "proxy", "tls", "rate limit", "mirror")),
    ],
    "nginx": [
        ("reverse proxy and upstream", ("reverse proxy", "upstream", "nginx"),
         ("proxy_pass", "upstream", "backend servers", "forward requests", "load balanc")),
        ("graceful config reload", ("reload", "config", "dropping"),
         ("nginx -t", "nginx -s reload", "sighup", "graceful", "test the config", "worker processes")),
        ("diagnose 502 with error logs", ("502", "intermittent", "load", "deploy"),
         ("error log", "upstream prematurely", "keepalive", "timeout", "worker_connections", "upstream health")),
        ("rate limiting", ("rate-limit", "rate limit", "burst", "client"),
         ("limit_req", "burst", "nodelay", "limit_conn", "leaky bucket", "zone")),
        ("tls and mutual tls", ("tls", "mutual", "termination", "certificate"),
         ("ssl_certificate", "ssl_verify_client", "proxy_ssl", "client certificate", "handshake", "cipher", "ocsp")),
        ("canary and weighted traffic", ("canary", "blue/green", "weight", "edge"),
         ("split_clients", "weight", "upstream weight", "mirror", "canary", "abort")),
    ],
    "linux": [
        ("process memory inspection", ("memory", "process", "eating"),
         ("ps aux", "top", "htop", "smem", "/proc", "rss", "--sort=-%mem", "free -m")),
        ("load average vs cpu", ("load average", "cpu", "utilisation", "utilization", "load"),
         ("run queue", "runnable", "uninterruptible", "iowait", "blocked", "d state", "vmstat")),
        ("disk io investigation", ("load", "disk", "io", "d state", "uninterruptible", "write", "space"),
         ("iostat", "iotop", "await", "disk utilisation", "disk utilization", "nfs", "dmesg", "i/o wait", "io wait")),
        ("inodes and deleted open files", ("no space", "disk", "df"),
         ("df -i", "inode", "lsof", "deleted file", "open file", "du -sh", "reserved blocks")),
        ("file descriptor leak", ("file descriptor", "descriptor", "leak"),
         ("lsof", "/proc/", "ulimit", "fd count", "limits.conf", "file descriptors")),
        ("kernel tracing", ("freeze", "kernel", "trace", "intermittent"),
         ("strace", "perf", "ftrace", "ebpf", "dmesg", "sar", "kernel log", "bpftrace")),
        ("fleet patching and rollback", ("fleet", "patch", "hardening", "package", "rollback"),
         ("canary", "staged", "snapshot", "repo pinning", "rollback", "ansible", "kpatch", "reboot window")),
        ("cgroups and resource control", ("cgroup", "latency", "kernel upgrade"),
         ("cgroup", "systemd slice", "cpu.max", "memory.high", "throttl", "psi")),
    ],
    "monitoring": [
        ("metric types", ("counter", "gauge", "histogram", "prometheus"),
         ("counter", "gauge", "histogram", "summary", "monotonic", "bucket", "rate(")),
        ("sli slo sla distinction", ("sli", "slo", "sla", "difference", "define"),
         ("service level indicator", "service level objective", "error budget", "contract", "target", "penalty", "user-facing")),
        ("alerting on symptoms, not causes", ("alert", "noise", "page", "drowning", "on-call"),
         ("symptom", "user impact", "burn rate", "actionable", "deduplicate", "runbook", "severity", "silence")),
        ("cardinality control", ("cardinality", "oom", "labels", "explod"),
         ("high cardinality", "label", "relabel", "drop", "limit series", "metric_relabel", "topk", "tsdb")),
        ("burn rate alerting", ("burn", "error budget", "slo", "multi-window"),
         ("burn rate", "multi-window", "error budget", "fast burn", "slow burn", "window")),
        ("dashboards and tracing", ("dashboard", "trace", "observability", "signal"),
         ("distributed trac", "opentelemetry", "span", "log correlation", "red method", "use method", "golden signals")),
    ],
    "aws": [
        ("security group vs nacl", ("security group", "nacl", "difference"),
         ("stateful", "stateless", "instance level", "subnet level", "allow rules", "deny rules", "ephemeral")),
        ("managed vs self-managed trade-off", ("managed", "ec2", "yourself"),
         ("operational overhead", "patching", "managed service", "rds", "cost", "lock-in", "control")),
        ("asg health and cycling", ("auto scaling", "unhealthy", "cycling"),
         ("health check", "grace period", "launch template", "user data", "elb", "target group", "cloudwatch", "activity history")),
        ("iam least privilege audit", ("iam", "audit", "who can", "roles"),
         ("access analyzer", "least privilege", "cloudtrail", "policy simulator", "scp", "permission boundary", "credential report")),
        ("cross-region failover", ("failover", "cross-region", "rto", "region", "active-active"),
         ("route 53", "health check", "replication", "pilot light", "warm standby", "rpo", "global table", "aurora global")),
        ("cost investigation", ("cost", "bill", "jumped"),
         ("cost explorer", "tags", "budgets", "right-siz", "data transfer", "nat gateway", "reserved", "savings plan")),
        ("landing zone and blast radius", ("landing zone", "multi-account", "blast"),
         ("organizations", "control tower", "scp", "separate accounts", "guardrail", "sso", "account")),
    ],
    "terraform": [
        ("state file purpose and risk", ("state", "lost", "dangerous"),
         ("remote state", "state locking", "resource mapping", "backend", "versioned", "s3", "terraform state")),
        ("plan vs apply", ("plan", "apply", "review"),
         ("terraform plan", "dry run", "diff", "preview", "reviewed", "approval", "speculative")),
        ("state lock recovery", ("lock", "locked", "holder"),
         ("force-unlock", "dynamodb", "lock id", "verify no run", "stale lock", "force unlock")),
        ("drift detection", ("drift", "reconcil"),
         ("terraform refresh", "plan -refresh-only", "terraform import", "drift detection", "state rm", "moved block")),
        ("module structure", ("modules", "structure", "microservices", "teams"),
         ("module", "versioned module", "registry", "workspace", "root module", "separate state")),
        ("testing changes before prod", ("test", "production", "before"),
         ("terratest", "tflint", "validate", "staging", "sentinel", "conftest", "policy as code", "ephemeral")),
    ],
    "ci_cd": [
        ("ci vs cd boundary", ("ci", "cd", "line", "belongs"),
         ("continuous integration", "continuous delivery", "continuous deployment", "build and test", "release", "artifact")),
        ("secrets out of logs", ("secret", "log", "pipeline"),
         ("mask", "vault", "secret store", "oidc", "short-lived", "redact", "credentials")),
        ("pipeline speed", ("slow", "30+", "minutes", "pipeline"),
         ("cache", "parallel", "test splitting", "incremental", "selective", "affected", "shard")),
        ("automatic rollback", ("rollback", "roll back", "spike", "abort", "progressive"),
         ("error rate", "canary", "automatic rollback", "feature flag", "metric", "slo", "abort", "analysis")),
        ("supply chain hardening", ("supply", "signing", "provenance"),
         ("sign", "provenance", "slsa", "sbom", "pinned", "policy gate", "attestation")),
    ],
    "python": [
        ("list vs generator", ("list", "generator", "difference"),
         ("lazy", "yield", "iterator", "memory", "one at a time", "exhausted")),
        ("dependency pinning", ("dependencies", "prod matches", "manage"),
         ("requirements", "lock file", "pip-tools", "poetry", "virtualenv", "pinned", "hash", "docker image")),
        ("memory leak diagnosis", ("leak", "memory", "hours"),
         ("tracemalloc", "snapshot", "objgraph", "gc", "reference cycle", "weakref", "unbounded", "cache", "heap", "memray")),
        ("profiling a slow endpoint", ("profil", "slow", "django", "endpoint"),
         ("cprofile", "py-spy", "n+1", "select_related", "prefetch", "query count", "flame graph", "django debug toolbar", "profiler")),
        ("gil and concurrency", ("thread", "gil", "throughput", "concurrency"),
         ("gil", "multiprocessing", "asyncio", "thread pool", "i/o bound", "cpu bound", "lock", "process pool")),
        ("backpressure and queues", ("burst", "stream", "back-pressure", "backpressure", "dropping"),
         ("bounded queue", "backpressure", "batch", "consumer", "retry", "dead letter", "rate limit")),
        ("scaling from 100 to 1k rps", ("rps", "falls apart", "1k"),
         ("connection pool", "workers", "gunicorn", "async", "cache", "database", "profile", "load test")),
    ],
    "ansible": [
        ("idempotency", ("idempoten", "playbook"),
         ("idempotent", "same result", "changed", "desired state", "state module", "rerun", "re-run")),
        ("secrets handling", ("secret", "vault"),
         ("ansible-vault", "lookup", "no_log", "external secret", "encrypted")),
        ("partial failure recovery", ("partial", "fails", "hosts", "recover"),
         ("--limit", "retry file", "serial", "max_fail_percentage", "check mode", "rescue", "block")),
        ("role testing", ("test", "role", "ci"),
         ("molecule", "ansible-lint", "check mode", "diff", "container", "vagrant")),
    ],
    "security": [
        ("least privilege", ("least privilege", "service account"),
         ("minimal permissions", "scoped", "rbac", "need to know", "role", "short-lived", "deny by default")),
        ("cve response", ("cve", "dependency", "vulnerab"),
         ("severity", "exploitab", "patch", "mitigat", "sbom", "scanner", "upgrade", "reachable")),
        ("detecting lateral movement", ("lateral", "credential", "leaked", "leak"),
         ("rotate", "revoke", "audit log", "cloudtrail", "unusual", "baseline", "network segmentation", "siem")),
        ("incident response phases", ("incident", "escape", "contain"),
         ("contain", "isolate", "forensic", "preserve", "eradicat", "recover", "post-incident", "timeline")),
        ("defence in depth", ("defence", "defense", "single leaked", "token"),
         ("layers", "short-lived", "mfa", "segmentation", "encryption", "audit", "scoped token")),
    ],
    "database": [
        ("primary vs replica", ("primary", "replica", "read"),
         ("read scaling", "replication", "failover", "lag", "read-only", "async", "synchronous")),
        ("trusted backups", ("backup", "trust"),
         ("restore test", "pitr", "point in time", "verify", "checksum", "wal", "retention", "restore")),
        ("zero-downtime migration", ("migration", "zero-downtime", "500gb", "schema", "cutover"),
         ("expand and contract", "online", "backfill", "batches", "concurrently", "pt-online", "gh-ost", "shadow", "dual write")),
        ("replication lag diagnosis", ("replication", "lag"),
         ("long transaction", "write load", "replay", "pg_stat_replication", "network", "single thread", "wal")),
        ("query plan analysis", ("query", "slow", "fast in staging", "plan", "prod"),
         ("explain", "explain analyze", "query plan", "index scan", "seq scan", "sequential scan", "pg_stat_statements", "slow query log")),
        ("statistics and bloat", ("query", "slow", "prod", "autovacuum", "bloat"),
         ("statistics", "analyze", "vacuum", "dead tuples", "bloat", "autovacuum", "cardinality estimate")),
        ("locks and contention", ("lock", "hot table", "block", "contention"),
         ("pg_stat_activity", "lock wait", "blocking", "deadlock", "long running", "isolation level", "pg_locks")),
        ("missing index", ("slow", "query", "index"),
         ("index", "composite index", "covering index", "b-tree", "missing index", "create index")),
        ("split-brain and consistency", ("split-brain", "multi-region", "data loss"),
         ("quorum", "consensus", "fencing", "synchronous replication", "raft", "leader election", "rpo")),
    ],
    "networking": [
        ("layer by layer request path", ("layer", "curl", "url"),
         ("dns", "tcp handshake", "tls", "http", "arp", "routing", "syn", "three-way")),
        ("refused vs timeout", ("refused", "timeout"),
         ("rst", "no listener", "firewall drop", "silently dropped", "reject", "filtered", "port closed")),
        ("isolating reachability", ("unreachable", "subnet", "dns resolves", "packet loss", "isolate"),
         ("traceroute", "mtr", "tcpdump", "security group", "route table", "nacl", "mtu", "ping", "netcat")),
        ("segmentation", ("segmentation", "east-west", "north-south", "tier"),
         ("vlan", "microsegmentation", "firewall rules", "zero trust", "acl", "security group", "network policy")),
        ("overlapping cidr hybrid", ("cidr", "overlapping", "hybrid", "asymmetric"),
         ("nat", "transit gateway", "bgp", "vpn", "route table", "asymmetric", "private link")),
    ],
    "java": [
        ("gc logging and pause analysis", ("garbage", "gc", "pause"),
         ("-xlog:gc", "gc log", "-xx:+printgc", "pause time", "full gc", "gc pause", "gceasy", "jstat")),
        ("heap dump and leak analysis", ("garbage", "gc", "heap", "leak", "memory", "diagnos"),
         ("heap dump", "jmap", "jcmd", "eclipse mat", "mat", "dominator", "retained", "old generation", "visualvm")),
        ("collector and heap tuning", ("garbage", "gc", "pause", "tuning", "latency"),
         ("g1", "zgc", "shenandoah", "-xmx", "heap size", "young generation", "pause target", "region size", "parallel gc")),
        ("verifying with latency metrics", ("pause", "diagnos", "tuning", "latency", "production"),
         ("p99", "latency", "throughput", "load test", "metrics", "before and after", "verify")),
        ("thread dump and contention", ("thread", "deadlock", "blocked", "hang", "pool"),
         ("jstack", "thread dump", "blocked", "deadlock", "synchronized", "lock contention", "thread pool", "executor")),
        ("jvm basics", ("jvm", "classloader", "memory model", "difference", "jdk"),
         ("bytecode", "jit", "heap", "stack", "metaspace", "classloader", "garbage collector", "jre")),
        ("spring and dependency injection", ("spring", "bean", "injection", "transaction"),
         ("dependency injection", "ioc", "bean", "autowired", "@transactional", "proxy", "application context")),
        ("collections and concurrency", ("hashmap", "concurrent", "thread-safe", "synchronization"),
         ("concurrenthashmap", "synchronized", "volatile", "atomic", "happens-before", "executor", "immutable")),
        ("jdbc and n+1", ("hibernate", "orm", "n+1", "database", "slow endpoint"),
         ("n+1", "fetch join", "lazy", "batch size", "connection pool", "hikari", "index", "query log")),
    ],
    "javascript": [
        ("profiling the render", ("freez", "slow", "re-render", "typing", "debug", "search box", "jank"),
         ("react devtools", "profiler", "performance tab", "flame", "trace", "chrome devtools", "performance panel")),
        ("finding the blocking work on the main thread", ("freez", "typing", "keystroke", "slow", "blocks"),
         ("event loop", "main thread", "synchronous", "long task", "blocking", "expensive", "re-render", "filter")),
        ("debouncing and deferring work", ("typing", "search", "keystroke", "input"),
         ("debounce", "throttle", "usedeferredvalue", "starttransition", "web worker", "defer", "idle callback")),
        ("memoisation and avoiding re-renders", ("re-render", "render", "react", "slow", "freez", "list"),
         ("usememo", "react.memo", "usecallback", "memoi", "key prop", "avoid re-render", "state colocation", "pure component")),
        ("list virtualisation", ("list", "large", "thousand", "scroll", "freez"),
         ("virtualiz", "virtualis", "windowing", "react-window", "pagination", "infinite scroll", "lazy load")),
        ("measuring the fix", ("freez", "debug", "fix", "slow", "performance"),
         ("re-profile", "frame time", "16ms", "sixteen milliseconds", "lighthouse", "web vitals", "measure", "verify")),
        ("event loop and promises", ("event loop", "async", "promise", "callback", "await"),
         ("call stack", "microtask", "macrotask", "promise", "async/await", "callback queue", "single-threaded", "settimeout")),
        ("closures and scope", ("closure", "scope", "hoisting", "this"),
         ("lexical scope", "closure", "hoisting", "let", "const", "var", "binding", "arrow function")),
        ("state management and effects", ("state", "hook", "effect", "redux", "component"),
         ("usestate", "useeffect", "dependency array", "context", "redux", "reducer", "lifting state", "cleanup")),
        ("security of frontend code", ("xss", "csrf", "cors", "security", "token"),
         ("xss", "escape", "sanitize", "csp", "csrf", "httponly", "samesite", "cors")),
        ("node service reliability", ("node", "server", "express", "backend", "memory"),
         ("cluster", "worker threads", "event loop lag", "heap snapshot", "backpressure", "stream", "pm2")),
    ],
    "vmware": [
        ("vm performance counters", ("slow", "performance", "latency", "vm", "contention"),
         ("esxtop", "cpu ready", "co-stop", "ballooning", "swapping", "latency counters", "datastore latency", "%rdy", "performance chart")),
        ("ha and drs behaviour", ("ha", "drs", "failover", "host failure", "cluster", "balanc"),
         ("vsphere ha", "admission control", "heartbeat", "datastore heartbeat", "restart priority", "affinity rule", "drs", "isolation response")),
        ("vmotion prerequisites", ("vmotion", "migrate", "migration", "live"),
         ("shared storage", "vmkernel", "compatible cpu", "evc", "network", "vmotion network", "svmotion", "storage vmotion")),
        ("snapshot risks", ("snapshot", "delta", "consolidat"),
         ("delta disk", "consolidat", "vmdk chain", "performance impact", "datastore space", "remove snapshot", "not a backup")),
        ("storage and datastore troubleshooting", ("datastore", "storage", "vmfs", "latency", "apd", "pdl", "space"),
         ("vmfs", "multipath", "apd", "pdl", "esxcli", "vmkfstools", "queue depth", "thin provision", "san")),
        ("host patching and lifecycle", ("patch", "upgrade", "update", "host", "maintenance", "lifecycle"),
         ("maintenance mode", "vsphere lifecycle manager", "vlcm", "baseline", "image profile", "evacuate", "rolling", "esxi version")),
        ("network virtualisation", ("vswitch", "dvs", "distributed switch", "nsx", "vlan", "network", "port group"),
         ("vswitch", "distributed switch", "port group", "vlan", "uplink", "teaming", "nsx", "mtu", "vmkernel")),
        ("vm provisioning and templates", ("template", "clone", "provision", "golden", "image"),
         ("template", "content library", "customization spec", "clone", "golden image", "automation", "powercli")),
    ],
    "windows": [
        ("event logs first", ("troubleshoot", "service", "fail", "crash", "boot", "slow", "event"),
         ("event viewer", "event log", "get-winevent", "event id", "system log", "application log", "reliability monitor")),
        ("active directory authentication", ("active directory", "domain", "login", "authenticat", "kerberos", "replication", "ad"),
         ("kerberos", "dcdiag", "repadmin", "domain controller", "dns", "time sync", "secure channel", "ntlm", "sysvol")),
        ("group policy troubleshooting", ("group policy", "gpo", "policy", "not applying"),
         ("gpresult", "gpupdate", "rsop", "inheritance", "ou", "security filtering", "link order", "wmi filter")),
        ("performance analysis", ("slow", "performance", "cpu", "memory", "disk", "high"),
         ("resource monitor", "performance monitor", "perfmon", "task manager", "process explorer", "wpr", "counters", "get-counter")),
        ("powershell automation", ("powershell", "script", "automate", "bulk"),
         ("get-", "set-", "pipeline", "invoke-command", "remoting", "pssession", "csv", "foreach-object", "module")),
        ("patching and recovery", ("patch", "update", "wsus", "recovery", "backup", "restore", "boot"),
         ("wsus", "windows update", "safe mode", "system restore", "bcdedit", "dism", "sfc", "vss", "backup", "rollback")),
        ("iis and service health", ("iis", "web", "app pool", "http", "service"),
         ("app pool", "iis logs", "failed request tracing", "binding", "w3wp", "recycle", "event log", "http error")),
    ],
    "data_ml": [
        ("data quality and leakage", ("data", "leak", "train", "dataset", "quality"),
         ("data leakage", "train test split", "validation set", "missing values", "label quality", "drift", "distribution")),
        ("evaluation metrics", ("metric", "evaluat", "accuracy", "imbalanc", "model"),
         ("precision", "recall", "f1", "auc", "confusion matrix", "baseline", "cross-validation", "holdout")),
        ("overfitting", ("overfit", "generaliz", "variance"),
         ("regularization", "early stopping", "dropout", "cross-validation", "more data", "simpler model", "validation loss")),
        ("model monitoring in production", ("production", "monitor", "deploy", "drift", "serving"),
         ("data drift", "concept drift", "monitoring", "retrain", "shadow", "canary", "latency", "feature store")),
        ("prompt and llm reliability", ("prompt", "llm", "hallucinat", "rag", "guardrail"),
         ("retrieval", "grounding", "evaluation set", "temperature", "guardrail", "few-shot", "structured output", "citations")),
    ],
}

# Topic-independent concepts for troubleshooting / design style questions.
GENERIC_CONCEPTS: list[Concept] = [
    ("forming and testing a hypothesis", ("debug", "diagnos", "investigat", "root cause", "troubleshoot", "walk me through"),
     ("hypothesis", "root cause", "isolate", "narrow down", "bisect", "reproduce", "rule out")),
    ("checking logs and metrics first", ("debug", "diagnos", "investigat", "troubleshoot", "incident", "slow", "fail"),
     ("logs", "metrics", "monitoring", "dashboard", "trace", "alert", "error rate")),
    ("verifying the fix", ("fix", "resolve", "debug", "incident", "change", "rollout"),
     ("verify", "confirm", "validate", "watch", "monitor after", "regression test", "smoke test")),
    ("rollback plan", ("risky", "change", "deploy", "rollout", "migrat", "production"),
     ("rollback", "roll back", "revert", "backup", "feature flag", "canary", "undo")),
    ("monitoring and alerting", ("monitor", "alert", "observab", "detect"),
     ("alert", "dashboard", "slo", "threshold", "metric", "page", "on-call")),
    ("capacity and failure modes", ("design", "scale", "100x", "load", "ha", "high availability", "failure"),
     ("replica", "redundan", "failover", "load balanc", "capacity", "bottleneck", "single point of failure", "cache", "queue")),
    ("backup and restore", ("backup", "restore", "recover", "disaster", "dr"),
     ("backup", "restore", "snapshot", "rpo", "rto", "retention", "test the restore")),
]

# Terms that say "this is a real technical answer" even when no concept matched.
_EXTRA_VOCAB: dict[str, str] = {
    "java": "java jvm jdk jre heap garbage collector gc thread threads classloader bytecode spring bean maven gradle "
            "hibernate jdbc servlet tomcat junit stacktrace exception synchronized volatile executor g1 zgc metaspace "
            "jmap jcmd jstack profiler",
    "javascript": "javascript typescript react component components hook hooks state props render rerender dom node npm "
                  "webpack vite browser event loop promise async await closure callback debounce memo redux css html "
                  "frontend bundle profiler devtools",
    "vmware": "vmware vsphere esxi vcenter vmotion drs ha datastore vmfs vmdk snapshot cluster host vm vswitch nsx vsan "
              "esxtop hypervisor cpu ready ballooning storage",
    "windows": "windows server active directory domain controller gpo group policy powershell registry event viewer iis "
               "service dns dhcp wsus patch kerberos ntfs",
    "data_ml": "model training dataset feature overfit validation metric precision recall embedding inference pipeline "
               "notebook gpu llm prompt retrieval",
}


# --------------------------------------------------------------------------- #
# derived structures
# --------------------------------------------------------------------------- #
_TOKEN = re.compile(r"[a-z0-9][a-z0-9_.+\-/#]*")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall((text or "").lower())


def _build_vocab() -> frozenset[str]:
    vocab: set[str] = set()
    for topic, concepts in CONCEPTS.items():
        for _name, trig, aliases in concepts:
            for phrase in aliases:
                for tok in _tokens(phrase):
                    if len(tok) > 2:
                        vocab.add(tok)
    for words in _EXTRA_VOCAB.values():
        vocab.update(words.split())
    for aliases in _TOPIC_ALIASES.values():
        for a in aliases:
            # Single-token technology names only ("kubernetes", "nginx"): the words inside
            # multi-word aliases ("infrastructure as code", "load balancer") are ordinary
            # English and made a buzzword wall look technical.
            toks = _tokens(a)
            if len(toks) == 1 and len(toks[0]) > 2:
                vocab.add(toks[0])
    # Generic English that shows up in aliases but carries no technical signal.
    vocab -= {"the", "and", "for", "not", "one", "all", "any", "new", "use", "can", "see", "now", "app", "rule",
              "read", "set", "get", "test", "clone", "image", "list", "state", "events", "event", "check",
              "model", "data", "version", "better", "restart", "plan", "script", "restore", "watch", "limit",
              "limits", "stable", "ordered", "weight", "layers", "layer", "policy", "role", "token", "target",
              "contract", "penalty", "manage", "verify", "confirm", "validate", "release", "build", "cost",
              "tags", "account", "retry", "batch", "lazy", "diff", "filter", "defer", "window", "windows",
              "domain", "cloud", "network", "service", "secret", "scoped"}
    return frozenset(vocab)


DOMAIN_VOCAB: frozenset[str] = _build_vocab()


def _normalize_for_match(text: str) -> str:
    return " " + re.sub(r"\s+", " ", (text or "").lower()) + " "


def _alias_re(alias: str) -> re.Pattern:
    a = alias.lower().strip()
    # aliases that start/end with punctuation (e.g. "--previous", "rate(") match literally.
    left = r"(?<![a-z0-9])" if a[:1].isalnum() else ""
    right = r"(?![a-z0-9])" if a[-1:].isalnum() else ""
    # Prefix-style aliases ("distributed trac", "virtualiz", "balanc", "memoi") end with a
    # fragment on purpose: allow the word to continue.
    if a.endswith(("trac", "virtualiz", "virtualis", "balanc", "memoi", "mitigat", "exploitab", "vulnerab",
                   "radicat", "redundan", "idempoten", "authenticat", "generaliz", "hallucinat", "compar")):
        right = ""
    return re.compile(left + re.escape(a) + right)


_CONCEPT_BY_NAME: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {}
_ALIAS_RE_CACHE: dict[str, re.Pattern] = {}
for _topic, _lst in list(CONCEPTS.items()) + [("generic", GENERIC_CONCEPTS)]:
    for _name, _trig, _al in _lst:
        _CONCEPT_BY_NAME.setdefault(_name, (_topic, _trig, _al))
        for _a in _al:
            _ALIAS_RE_CACHE.setdefault(_a, _alias_re(_a))


_WEAK_TOPIC_ALIASES = frozenset({"cloud", "container", "containers", "pipeline", "network", "microsoft", "git", "node", "shell"})
_TOPIC_ALIAS_RES: dict[str, list[tuple[str, float, re.Pattern]]] = {
    topic: [(a, 0.5 if a in _WEAK_TOPIC_ALIASES else 1.5, _word_re(a)) for a in aliases if len(a) >= 3]
    for topic, aliases in _TOPIC_ALIASES.items()
}


@lru_cache(maxsize=512)
def _detect_topic_cached(low: str) -> str | None:
    best, best_score = None, 0.0
    for topic, entries in _TOPIC_ALIAS_RES.items():
        score = 0.0
        for alias, weight, rx in entries:
            if alias in low and rx.search(low):
                score += weight
        for _name, _trig, concept_aliases in CONCEPTS.get(topic, []):
            for al in concept_aliases:
                if len(al) >= 4 and al in low and _ALIAS_RE_CACHE[al].search(low):
                    score += 0.5
                    break
        if score > best_score:
            best, best_score = topic, score
    return best if best_score >= 1.0 else None


def detect_topic(text: str) -> str | None:
    """Best-matching topic for free text, using concept aliases + topic names.

    Used for *what the candidate is talking about* — a topic needs two distinct
    signals (or one explicit technology name) so a stray common word cannot flip it.
    """
    low = _normalize_for_match(text)
    if not low.strip():
        return None
    return _detect_topic_cached(low)


# --------------------------------------------------------------------------- #
# question -> signals; answer -> coverage
# --------------------------------------------------------------------------- #
def question_signals(question_text: str, topic: str | None = None, limit: int = 5) -> list[str]:
    """Concept names a good answer to ``question_text`` should cover.

    Triggers are matched against the question; the topic's concepts that fire are
    ranked by how many of their triggers fired.  Without a topic (or without any
    trigger) generic troubleshooting concepts are used only when the question is a
    troubleshooting / design style question; behavioural questions get ``[]``.
    """
    low = _normalize_for_match(question_text)
    if not low.strip():
        return []
    topic = topic if topic in CONCEPTS else (detect_topic(question_text) if topic is None else None)
    scored: list[tuple[int, int, str]] = []
    pool = CONCEPTS.get(topic or "", [])
    for idx, (name, trig, _al) in enumerate(pool):
        n = sum(1 for t in trig if t in low)
        if n:
            scored.append((n, -idx, name))
    scored.sort(reverse=True)
    out = [name for _n, _i, name in scored[:limit]]
    if len(out) < 3:
        gen = []
        for name, trig, _al in GENERIC_CONCEPTS:
            n = sum(1 for t in trig if t in low)
            if n:
                gen.append((n, name))
        gen.sort(key=lambda p: -p[0])
        for _n, name in gen:
            if name not in out and len(out) < max(3, min(limit, 4)):
                out.append(name)
    return out[:limit]


def _aliases_for(signal: str) -> tuple[str, ...]:
    entry = _CONCEPT_BY_NAME.get(signal)
    if entry:
        return entry[2]
    # Raw keyword (admin-authored ``expected_keywords``): add the legacy synonym table.
    from apps.interviews.services.interview_ai import _KEYWORD_SYNONYMS

    kw = (signal or "").strip().lower()
    out = [kw] if kw else []
    out += _KEYWORD_SYNONYMS.get(kw, [])
    for base, syns in _KEYWORD_SYNONYMS.items():
        if kw in syns:
            out.append(base)
    return tuple(dict.fromkeys(out))


_LIST_RUN = re.compile(r"([a-z0-9_.\-/]+\s*(?:,|/|\bor\b|\band\b)\s*){3,}")
_FUNCTION_WORDS = frozenset(
    "a an the and or but if then than that this these those there here of in on at to for from by with without "
    "about into over under is are was were be been being have has had do does did i you he she it we they my your "
    "our their what which who when where why how because so as not no can will would could should may might must "
    "first next finally also just only very more most some any each every both either".split()
)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;\n])\s+|\n+", text or "") if s.strip()]


# A real command has a flag, a call, or a CLI followed by a sub-command; merely naming "docker"
# or "git" in a list of tools is not a command.
_CMD_LIKE = re.compile(
    r"\s-{1,2}\w|\w\(|\b(kubectl|docker|git|systemctl|journalctl|esxcli|esxtop)\s+"
    r"(get|describe|logs|run|ps|inspect|exec|rollout|apply|delete|status|commit|push|pull|restart|stop|start|top|"
    r"namespace|storage|network|system|show)\b|\bexplain analyze\b|\b(get|set)-\w+"
)


def concept_coverage(answer: str, signals: list[str]) -> dict:
    """Which of ``signals`` the answer covered, and how convincingly.

    Per concept the strength grows with how many of its aliases the candidate used
    inside real clauses (0.6 for one, 1.0 once ``need`` distinct aliases are
    present, ``need`` = up to 3) and is 0.3 for a bare mention inside a list of
    terms - so a keyword dump cannot buy full coverage.
    ``covered`` = strength >= 0.6, ``listed_only`` = 0 < strength < 0.6.
    """
    text = answer or ""
    if not signals:
        return {"covered": [], "missing": [], "listed_only": [], "rate": 0.0, "weighted_rate": 0.0}
    sentences = _sentences(text) or [text]
    prepared = []
    for sent in sentences:
        low = _normalize_for_match(sent)
        toks = _tokens(sent)
        fw = sum(1 for t in toks if t in _FUNCTION_WORDS)
        ratio = fw / max(len(toks), 1)
        enumerated = bool(_LIST_RUN.search(low)) and ratio < 0.22
        bare = len(toks) >= 5 and ratio < 0.12
        listy = (enumerated or bare) and not _CMD_LIKE.search(low)
        prepared.append((low, listy))
    covered, listed_only, missing, strengths = [], [], [], []
    for sig in signals:
        res = [(_ALIAS_RE_CACHE.get(a) or _alias_re(a)) for a in _aliases_for(sig)]
        hits_clause: set[int] = set()
        hits_any: set[int] = set()
        for low, listy in prepared:
            for i, r in enumerate(res):
                if r.search(low):
                    hits_any.add(i)
                    if not listy:
                        hits_clause.add(i)
        if hits_clause:
            need = min(3, max(1, len(res) // 2))
            strength = max(0.6, min(1.0, len(hits_clause) / need))
        elif hits_any:
            strength = 0.3
        else:
            strength = 0.0
        strengths.append(strength)
        (covered if strength >= 0.6 else listed_only if strength > 0 else missing).append(sig)
    n = len(signals)
    return {
        "covered": covered,
        "listed_only": listed_only,
        "missing": missing,
        "rate": round((len(covered) + len(listed_only)) / n, 3),
        "weighted_rate": round(sum(strengths) / n, 3),
    }


# --------------------------------------------------------------------------- #
# key phrase: the most informative thing the candidate actually said
# --------------------------------------------------------------------------- #
_GENERIC_ALIASES = frozenset(
    "logs log metrics metric cache verify confirm watch alert alerts rollback revert backup restore monitor monitoring "
    "dashboard retry batch queue limit limits events event heap stack index error rate timeout pipeline policy role "
    "token layers worker workers drain graceful stateful stateless rolling lazy trace latency throughput memory "
    "network kernel sign mask scoped canary replica replication restart reboot signature window page database "
    "cost target contract bucket".split()
) | {"sixteen milliseconds", "one at a time", "read the events", "roll back", "check the logs", "read the logs",
     "pod events", "container logs", "same result", "desired state", "user impact", "need to know"}
_ALL_ALIASES: list[tuple[str, re.Pattern]] = []
for _al, _rx in _ALIAS_RE_CACHE.items():
    if (
        len(_al) >= 4
        and _al not in _GENERIC_ALIASES
        and not _al.endswith(("trac", "virtualiz", "balanc", "memoi"))
        and any(t in DOMAIN_VOCAB for t in _tokens(_al))
    ):
        _ALL_ALIASES.append((_al, _rx))
_ALL_ALIASES.sort(key=lambda p: p[0])


@lru_cache(maxsize=512)
def _matched_aliases(low: str) -> tuple[tuple[str, int], ...]:
    """Every (alias, first position) present in the normalised text.  Cached because the
    scorer asks several questions about the same answer (depth, concrete evidence,
    domain hits, key phrase); a cheap substring test precedes the boundary regex so the
    ~700 aliases cost about a millisecond instead of ~25."""
    out = []
    for alias, rx in _ALL_ALIASES:
        if alias not in low:
            continue
        m = rx.search(low)
        if m:
            out.append((alias, m.start()))
    return tuple(out)


def key_phrases(answer: str, limit: int = 4) -> list[str]:
    """Technical phrases the answer contains, most informative first."""
    low = _normalize_for_match(answer)
    scored: list[tuple[float, str]] = []
    for alias, start in _matched_aliases(low):
        words = len(alias.split())
        score = words * 2 + len(alias) / 12 + (1.5 if re.search(r"[-/_.()\d]", alias) else 0) - start / 4000
        scored.append((score, alias))
    scored.sort(key=lambda p: (-p[0], p[1]))
    return [a for _s, a in scored[:limit]]


def key_phrase(answer: str) -> str | None:
    """The most informative technical phrase the answer contains, e.g.
    ``"logs --previous"`` or ``"heap dump"``; ``None`` if nothing specific."""
    top = key_phrases(answer, 1)
    return top[0] if top else None


def distinct_alias_hits(text: str) -> int:
    """How many distinct (non-generic) concept aliases the text contains."""
    return len(_matched_aliases(_normalize_for_match(text)))


# --------------------------------------------------------------------------- #
# behavioural themes
# --------------------------------------------------------------------------- #
# A behavioural / opinion question ("tell me about a disagreement...", "what excites you about SRE?")
# shares few words with a perfectly good answer, so lexical overlap alone cannot call an answer
# off-topic (it used to: "I love on-call automation and reducing toil" scored 0.9 for "What excites
# you about SRE?").  Each theme lists question-side triggers and answer-side STEMS (prefix match);
# an answer is only judged off-topic for a themed question when it contains none of the stems AND
# shares no word with the question.  Questions with no theme are never gated.
BEHAVIORAL_THEMES: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
    ("conflict", ("disagree", "conflict", "push back", "pushback", "argu", "tension", "clash", "difficult"),
     ("disagre", "conflict", "argu", "tension", "different opinion", "different view", "push", "compromis", "agree",
      "align", "resolv", "discuss", "mediat", "escalat", "listen", "perspective", "misunderstand", "concern", "debate",
      "talked", "convinc", "decid")),
    ("mistake", ("mistake", "failure", "failed", "wrong", "owned", "regret", "went wrong"),
     ("mistake", "fault", "owned", "blame", "postmortem", "root cause", "lesson", "learn", "fix", "rolled back",
      "apolog", "responsib", "fail", "error", "wrong", "prevent", "broke", "outage", "caused")),
    ("pressure", ("pressure", "deadline", "urgent", "incident", "on-call", "outage", "stress", "tight", "fixed something"),
     ("pressure", "deadline", "urgent", "incident", "outage", "on-call", "on call", "escalat", "prioriti", "stakeholder",
      "triage", "rollback", "rolled", "calm", "communicat", "timeline", "scope", "deliver", "ship", "fix", "restor",
      "page", "alert", "stress", "fast", "quick")),
    ("leadership", ("lead", "led ", "mentor", "influence", "direction", "authority", "ownership"),
     ("lead", "led ", "mentor", "coach", "influenc", "convinc", "propos", "buy-in", "align", "delegat", "taught",
      "guid", "vision", "stakeholder", "own", "organis", "organiz", "team", "initiative")),
    ("motivation", ("excit", "driving", "your search", "motivat", "two years", "goal", "culture", "offer", "ideal",
                    "recharge", "got you", "hooked", "enjoy", "proud"),
     ("love", "enjoy", "excit", "passion", "interest", "motivat", "learn", "grow", "career", "goal", "cultur", "team",
      "opportunit", "challeng", "impact", "compensation", "salary", "pay", "remote", "flexib", "mentor", "mission",
      "product", "curious", "fun", "problem", "automat", "build", "craft", "satisf", "reward", "people", "life",
      "balance", "stability", "money", "tech", "stack", "role", "work")),
    ("experience", ("project", "your role", "background", "achievement", "accomplish", "responsib", "recent role",
                    "typical week", "day to day", "experience so far", "yourself"),
     ("project", "built", "led", "ship", "deliver", "responsib", "owned", "design", "implement", "team", "result",
      "impact", "achiev", "improv", "reduc", "manag", "work", "year", "engineer", "develop", "support", "run",
      "operat", "deploy", "maintain", "company", "role")),
    ("feedback", ("feedback", "weakness", "strength", "improve", "learn from"),
     ("feedback", "learn", "improv", "practic", "weakness", "strength", "mentor", "course", "read", "skill", "grow",
      "chang", "better", "work on")),
    ("process", ("escalat", "triage", "postmortem", "itil", "emergency", " sla", "vendor", "stakeholder", "p1",
                 "blameless", "change"),
     ("escalat", "triage", "prioriti", "severity", "sla", "on-call", "postmortem", "blameless", "change", "approv",
      "rollback", "vendor", "stakeholder", "communicat", "incident", "runbook", "owner", "process", "ticket", "update")),
]
_THEME_ANSWER_RES = {
    name: re.compile("|".join(r"(?<![a-z0-9])" + re.escape(stem) for stem in stems))
    for name, _trig, stems in BEHAVIORAL_THEMES
}


def behavioral_theme(question_text: str) -> str | None:
    low = " " + re.sub(r"\s+", " ", (question_text or "").lower()) + " "
    best, best_n = None, 0
    for name, triggers, _stems in BEHAVIORAL_THEMES:
        n = sum(1 for t in triggers if t in low)
        if n > best_n:
            best, best_n = name, n
    return best


def theme_covered(theme: str | None, answer_text: str) -> bool:
    """Does the answer contain anything that belongs to the question's behavioural theme?"""
    if not theme:
        return True
    rx = _THEME_ANSWER_RES.get(theme)
    return bool(rx and rx.search((answer_text or "").lower()))
