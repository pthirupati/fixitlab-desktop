"""Track lessons: Prometheus, Grafana, OpenTelemetry and service mesh, checked by the engines behind their labs."""
from __future__ import annotations

from ._kit import cat, lesson, run, task
from .util import all_tasks, engine_task

_REC = "/etc/prometheus/rules/recording.yml"
_AL = "/etc/prometheus/rules/alerts.yml"
_AM = "/etc/alertmanager/alertmanager.yml"

# --------------------------------------------------------------------------- Prometheus
PROM_HIST = lesson(
    "prometheus-histogram-latency", "Prometheus", "intermediate", "Percentile latency from histograms",
    "Repair a p99 recording rule and put the alert threshold in the right unit.",
    simple="A histogram counts requests in buckets of increasing duration. histogram_quantile estimates a percentile from those buckets.",
    analogy="Sorting parcels into weight bins and asking under which weight 99 of 100 fall.",
    why="Averages hide the slow requests users complain about.",
    words={"le": "the upper bound of a bucket", "p99": "99 percent were faster", "recording rule": "a query saved as a new series",
           "rate": "per-second increase of a counter"},
    diagram="flowchart LR\n  app[\"app buckets le=0.1, 0.5, 1\"] --> prom[\"Prometheus\"] --> rec[\"sum by (job, le) then histogram_quantile\"] --> al[\"ApiLatencyHigh\"] --> am[\"Alertmanager\"] --> slack[\"team-slack\"]",
    parts=[("bucket series", "raw distribution", "no percentiles"), ("le label", "orders the buckets", "the quantile returns nothing"),
           ("alert threshold", "defines too slow", "silence or noise")],
    failures=[("Quantile returns no data", "was le aggregated away?", "sum by (job, le)"), ("Alert never fires", "compare units", "seconds, not milliseconds"),
              ("Rule change ignored", "was it reloaded?", "prom reload")],
    real="Choose bucket bounds near your latency objective, or the estimate is coarse.",
    consoles=(("monitoring", "prom-histogram-quantile-p99"),),
    steps=[
        cat(_REC, "sum by (job) throws away le.", "Read the recording rule"),
        task("record", "Keep the le label", "Aggregate by job and le, then reload.", engine_task("monitoring", "record"),
             [f"sed -i 's/by (job))/by (job, le))/' {_REC}", "prom reload"], ["histogram_quantile needs le.", "prom reload"]),
        run("query", "Query it", "Read the recorded p99.", ["prom query 'job:request_latency_seconds:p99_5m'"], [r"prom\s+query"], how="A value in seconds."),
        task("alert", "Fix the threshold", "The rule compares seconds with 800. Use 0.8, reload and wait 6 minutes.", all_tasks("monitoring"),
             [f"sed -i 's/> 800/> 0.8/' {_AL}", "prom reload", "prom wait 6"], ["800 ms is 0.8 s.", "prom wait 6"]),
    ],
    ask=("Which label must survive aggregation for histogram_quantile?", "le", ["instance", "pod", "status"], "le holds each bucket's upper bound."),
)

PROM_GROUPING = lesson(
    "prometheus-alert-grouping", "Prometheus", "production", "One incident, one page",
    "Fix Alertmanager grouping and the repeat interval so on-call is not flooded.",
    simple="Alertmanager collects alerts that belong together into one notification and limits how often it repeats.",
    analogy="One phone call about a fire, not one per smoke detector.",
    why="A flood of pages makes people miss the one that matters.",
    words={"group_by": "labels that define one notification", "repeat_interval": "how often a still-firing group is sent again",
           "receiver": "where notifications go"},
    diagram="flowchart LR\n  prom[\"Prometheus alerts\"] --> am[\"Alertmanager\"]\n  am --> g[\"group_by alertname\"] --> s[\"silences and inhibition\"] --> r[\"receiver\"] --> oncall[\"on call\"]",
    parts=[("grouping", "bundles related alerts", "an alert storm"), ("routing", "picks the receiver", "wrong team"), ("repeat_interval", "reminders", "pages every minute or never again")],
    failures=[("Many pages for one cause", "group_by is '...'", "group by alertname"), ("Pages every minute", "repeat_interval", "set hours"),
              ("Config rejected", "read the reload error", "fix the YAML")],
    real="Keep configuration in Git and check it with amtool check-config in the pipeline.",
    consoles=(("monitoring", "prom-alertmanager-grouping-storm"),),
    steps=[
        cat(_AM, "group_by: ['...'] means every label, so nothing is grouped.", "Read the routing"),
        run("alerts", "See the storm", "List active alerts.", ["prom alerts"], [r"prom\s+alerts"], how="One per CPU per node."),
        task("group", "Group by alert name", "Set group_by to [alertname] and repeat_interval to 4h, then reload Alertmanager.", all_tasks("monitoring"),
             [f"sed -i \"s/group_by: \\['\\.\\.\\.'\\]/group_by: [alertname]/\" {_AM}", f"sed -i 's/repeat_interval: 1m/repeat_interval: 4h/' {_AM}", "prom reload-am"],
             ["group_by: [alertname]", "prom reload-am"]),
        run("after", "Read it back", "Confirm the saved routing.", [f"grep -E 'group_by|repeat_interval' {_AM}"], [r"grep\s+.*group_by"], how="One group per alert type."),
    ],
    ask=("What does group_by: ['...'] do?", "Groups by every label, so each alert is its own notification",
         ["Groups everything together", "Disables alerts", "Silences them"], "Use a short list of labels that identify an incident."),
)

# --------------------------------------------------------------------------- Grafana
GRAF_NODATA = lesson(
    "grafana-nodata-hides-outage", "Grafana", "advanced", "When no data means the service is gone",
    "Make an alert rule treat a vanished series as a problem.",
    simple="An alert rule must say what to do when its query returns nothing. Silence is the wrong default for a heartbeat.",
    analogy="A guard who reports nothing because he never arrived.",
    why="The worst outage removes the very metric you alert on.",
    words={"no data state": "what the rule does when the query is empty", "pending period": "how long a condition must hold", "alert rule": "query, condition and labels"},
    diagram="flowchart LR\n  host[\"node-2 down\"] -. no series .-> ds[\"Prometheus\"] --> rule[\"Grafana rule\"] --> nd{\"no data state\"} -->|Alerting| cp[\"contact point\"]",
    parts=[("query", "reads the metric", "nothing to judge"), ("no data state", "decides on emptiness", "outage hidden"), ("policy", "routes the alert", "nobody told")],
    failures=[("Host down, no alert", "check the no data state", "set Alerting"), ("Flapping", "no pending period", "add one"), ("Alert to nobody", "read the policy", "match labels")],
    real="Also alert on up == 0 for every target, independent of application metrics.",
    consoles=(("monitoring", "graf-nodata-hides-outage"),),
    steps=[
        run("read", "Read the rule", "Look at no_data_state.", ["grafana get alert_rule rule-node2-load"], [r"grafana\s+get\s+alert_rule"], how="It stays quiet on no data."),
        run("targets", "Check the target", "Is node-2 answering?", ["prom targets"], [r"prom\s+targets"], how="It is down."),
        task("fix", "Alert on silence", "Set no_data_state to Alerting and let 6 minutes pass.", all_tasks("monitoring"),
             ["grafana set alert_rule rule-node2-load no_data_state=Alerting", "prom wait 6"], ["grafana set alert_rule UID no_data_state=Alerting"]),
        run("after", "Read it back", "Confirm the rule.", ["grafana get alert_rule rule-node2-load"], [r"grafana\s+get\s+alert_rule"], how="Alerting."),
    ],
    ask=("A heartbeat query returns nothing. What should the rule usually do?", "Alert", ["Resolve", "Delete itself", "Show zero"], "Absence is the symptom."),
)

GRAF_POLICY = lesson(
    "grafana-notification-policy", "Grafana", "production", "Route alerts to the right team",
    "Repair a notification policy tree and its mute timing.",
    simple="A notification policy is a tree of label matchers that decides which contact point receives each alert.",
    analogy="A mail room sorting by department code.",
    why="A correct alert sent to the wrong channel, or muted, is a missed incident.",
    words={"policy": "routing tree", "matcher": "label condition", "mute timing": "scheduled quiet hours", "contact point": "a destination"},
    diagram="flowchart TB\n  a[\"alert labels\"] --> root[\"default policy\"]\n  root --> db[\"team=db\"]\n  root --> web[\"web route\"]\n  root --> low[\"low priority, muted overnight\"]",
    parts=[("root policy", "catches the rest", "alerts vanish"), ("child routes", "per team", "wrong people"), ("mute timing", "quiet hours", "critical alerts muted")],
    failures=[("Database alerts go to web", "read matchers", "match team=db"), ("Critical page muted", "which route has the mute?", "move it to the low priority route"),
              ("Policy refused", "unknown contact point", "create it first")],
    real="Test a routing change with a labelled test alert before relying on it.",
    consoles=(("monitoring", "graf-policy-mute-timing"),),
    steps=[
        run("read", "Read the tree", "Look at routes, matchers and mute timings.", ["grafana get policy root"], [r"grafana\s+get\s+policy"], how="Note which route is muted."),
        task("fix", "Repair the routes", "Route 0 must match team=db, route 1 must not be muted, route 2 takes the overnight mute.", all_tasks("monitoring"),
             ["grafana set policy root 'routes.0.object_matchers=[[\"team\",\"=\",\"db\"]]' routes.1.mute_time_intervals=[] 'routes.2.mute_time_intervals=[\"overnight\"]'"],
             ["Indexes start at 0.", "Values are JSON."]),
        run("after", "Read it back", "Verify the tree.", ["grafana get policy root"], [r"grafana\s+get\s+policy"], how="Team, then mute, where intended."),
    ],
    ask=("Where do alerts go that match no child route?", "The default policy's contact point", ["Nowhere", "Every contact point", "The first child"],
         "The root catches everything else."),
)

# --------------------------------------------------------------------------- OpenTelemetry
_COL = "collector.yaml"

OTEL_PORTS = lesson(
    "otel-receiver-ports", "OpenTelemetry", "beginner", "How telemetry reaches the Collector",
    "Fix the OTLP receiver so every service can deliver.",
    simple="Applications send traces and metrics with OTLP to the Collector: gRPC on port 4317, HTTP on 4318.",
    analogy="Two letter boxes on one building, each for a different kind of envelope.",
    why="Instrumentation is useless if nothing arrives.",
    words={"OTLP": "the OpenTelemetry protocol", "receiver": "the Collector's listening side", "exporter": "sends data onward", "SDK": "library inside the application"},
    diagram="flowchart LR\n  s1[\"services with SDK\"] -->|\"gRPC 4317\"| col[\"Collector\"]\n  s2[\"frontend\"] -->|\"HTTP 4318\"| col\n  col --> tempo[\"Tempo\"]\n  col --> prom[\"Prometheus\"]",
    parts=[("receiver endpoint", "address and port to listen on", "connection refused"), ("SDK environment", "where the app sends", "data is lost"), ("pipeline", "joins receiver to exporter", "data received and dropped")],
    failures=[("connection refused", "receiver bound to localhost", "bind 0.0.0.0 in a container"), ("Protocol error", "gRPC sent to 4318", "use the port for the protocol"),
              ("Edit had no effect", "was it applied?", "kubectl apply -f")],
    real="Restrict who can reach the receiver with network policy, and use TLS across networks.",
    consoles=(("otel", "otel-otlp-receiver-wrong-port"),), cwd="/root/otel",
    steps=[
        cat(_COL, "localhost refuses other pods, and HTTP is not on 4318.", "Read the Collector config"),
        task("receiver", "Fix the receiver", "Listen on 0.0.0.0:4317 and 0.0.0.0:4318, then apply.", engine_task("otel", "grpc_ok", "http_ok"),
             [f"sed -i 's/localhost:4317/0.0.0.0:4317/' {_COL}", f"sed -i 's/0.0.0.0:4319/0.0.0.0:4318/' {_COL}", f"kubectl apply -f {_COL}"],
             ["Two endpoint lines are wrong.", "kubectl apply -f collector.yaml"]),
        task("client", "Fix the client", "payment speaks gRPC but points at 4318. Correct services.yaml and apply it.", all_tasks("otel"),
             ["sed -i '/payment:/,/inventory:/ s/otel-collector:4318/otel-collector:4317/' services.yaml", "kubectl apply -f services.yaml"],
             ["OTEL_EXPORTER_OTLP_ENDPOINT under payment."]),
        run("check", "Read what is deployed", "Confirm the endpoints.", [f"grep endpoint {_COL}"], [r"grep\s+endpoint"], how="4317 and 4318 on all interfaces."),
    ],
    ask=("Which port is the default for OTLP over gRPC?", "4317", ["4318", "9090", "14250"], "4318 is OTLP over HTTP."),
)

OTEL_PII = lesson(
    "otel-redact-personal-data", "OpenTelemetry", "advanced", "Keep personal data out of telemetry",
    "Add a processor to the pipelines so e-mail addresses are never stored.",
    simple="Processors change data on its way through the Collector. One that exists but is not in a pipeline does nothing.",
    analogy="A shredder in the corner does not help if the post never passes it.",
    why="Traces and logs are copied widely and kept for months.",
    words={"processor": "a step between receive and export", "pipeline": "the ordered list of components for one signal", "attributes": "key and value on a span or log"},
    diagram="flowchart LR\n  r[\"otlp\"] --> m[\"memory_limiter\"] --> a[\"attributes/pii delete user.email\"] --> b[\"batch\"] --> e[\"Tempo and Loki\"]",
    parts=[("definition", "says what to delete", "nothing to run"), ("pipeline entry", "actually runs it", "data passes untouched"), ("order", "redact before batching and export", "leaks")],
    failures=[("Data still stored", "is the processor listed under service.pipelines?", "add it"), ("Only traces cleaned", "logs are another pipeline", "add it there too"),
              ("Startup error", "name mismatch", "use the exact name")],
    real="Best is not to record it in the application; the Collector is the second line of defence.",
    consoles=(("otel", "otel-attributes-processor-leaks-pii"),), cwd="/root/otel",
    steps=[
        cat(_COL, "attributes/pii is defined but no pipeline lists it.", "Read the config"),
        task("traces", "Clean the traces", "Add attributes/pii to the traces pipeline and apply.", engine_task("otel", "traces_clean"),
             ["sed -i '/traces:/,/exporters: \\[otlp\\/tempo\\]/ s|memory_limiter, batch|memory_limiter, attributes/pii, batch|' collector.yaml", f"kubectl apply -f {_COL}"],
             ["processors: [memory_limiter, attributes/pii, batch]"]),
        task("logs", "Clean the logs", "Do the same for the logs pipeline.", engine_task("otel", "logs_clean"),
             ["sed -i '/logs:/,/exporters: \\[otlphttp\\/loki\\]/ s|memory_limiter, batch|memory_limiter, attributes/pii, batch|' collector.yaml", f"kubectl apply -f {_COL}"],
             ["Logs have their own pipeline."]),
        run("check", "Review the pipelines", "Both list the processor.", [f"grep processors {_COL}"], [r"grep\s+processors"], how="Metrics carry no e-mail here."),
    ],
    ask=("A processor is defined under processors: but in no pipeline. What happens?", "Nothing, it is not used", ["It runs for all signals", "The Collector crashes", "It runs for traces only"],
         "Only pipelines activate components."),
)

OTEL_ROLLOUT = lesson(
    "otel-collector-production-config", "OpenTelemetry", "production", "A Collector that survives the deploy",
    "Repair an invalid configuration and roll it out with limits in place.",
    simple="The Collector refuses to start on a wrong configuration, so validate before you apply.",
    analogy="Checking a plug before switching the mains on.",
    why="When the Collector is down you are blind exactly while something else breaks.",
    words={"memory_limiter": "refuses data before memory runs out", "batch": "groups data for efficient export", "debug exporter": "prints telemetry for troubleshooting"},
    diagram="flowchart LR\n  edit[\"edit\"] --> val[\"otelcol validate\"] --> apply[\"kubectl apply\"] --> pod[\"Collector pod\"] --> back[\"Tempo, Prometheus, Loki\"]",
    parts=[("validate", "catches mistakes early", "crash loop"), ("memory_limiter", "protects the process", "out-of-memory kills"), ("exporters", "deliver", "data dropped")],
    failures=[("unknown type: logging", "the exporter was removed", "use debug"), ("check_interval must be greater than zero", "memory_limiter", "set it, for example 1s"),
              ("references processor which is not configured", "pipeline names", "define it or remove it")],
    real="Run the Collector with more than one replica and watch its own metrics for refused and failed data.",
    consoles=(("otel", "otel-collector-config-yaml-invalid"),), cwd="/root/otel",
    steps=[
        run("validate", "Validate first", "Read every error.", ["otelcol validate --config=./collector.yaml"], [r"otelcol\s+validate"], ok_codes=(0, 1),
            how="Fix them one at a time."),
        task("fix", "Repair the file", "Replace the logging exporter with debug, give memory_limiter a check_interval, give batch timeout a unit, remove the undefined processor and use otlphttp/loki.",
             engine_task("otel", "validates"),
             ["sed -i 's/  logging:/  debug:/' collector.yaml", "sed -i 's/otlp\\/tempo, logging\\]/otlp\\/tempo, debug]/' collector.yaml",
              "sed -i 's/limit_mib: 400/check_interval: 1s\\n    limit_mib: 400/' collector.yaml", "sed -i 's/timeout: 5$/timeout: 5s/' collector.yaml",
              "sed -i 's/ attributes\\/redact,//' collector.yaml", "sed -i 's/\\[otlp\\/loki\\]/[otlphttp\\/loki]/' collector.yaml", f"kubectl apply -f {_COL}"],
             ["Five separate faults.", "kubectl apply -f collector.yaml"]),
        run("again", "Validate again", "Prove it is valid.", ["otelcol validate --config=./collector.yaml"], [r"otelcol\s+validate"], how="No errors."),
        run("pods", "Check the pod", "It should be running.", ["kubectl get pods"], [r"kubectl\s+get\s+pods"], how="Running, not restarting."),
    ],
    ask=("What should memory_limiter be in a pipeline?", "The first processor", ["The last", "An exporter", "A receiver"], "It can refuse data before other work is done."),
)

# --------------------------------------------------------------------------- Service mesh
def _has_sidecar(deployment: str, namespace: str):
    def check(env):
        output, _ = env.consoles["mesh"].run(f"kubectl get pods -n {namespace}")
        rows = [line.split() for line in output.splitlines() if line.startswith(deployment)]
        return bool(rows) and all(r[1] == "2/2" for r in rows), f"{deployment} has no sidecar yet."
    return check

MESH_SIDECAR = lesson(
    "mesh-sidecar-injection", "Service mesh", "beginner", "The sidecar is the mesh",
    "Find why pods are outside the mesh and bring them in.",
    simple="A service mesh puts a small proxy beside each application container. Policies and encryption are applied by that proxy.",
    analogy="Every employee gets a badge reader at their own door.",
    why="A security policy does nothing for a pod without a proxy.",
    words={"sidecar": "the proxy container in the pod", "injection": "adding it when the pod is created", "control plane": "istiod, which configures proxies", "data plane": "the proxies"},
    diagram="flowchart LR\n  istiod[\"istiod\"] -. config .-> p1 & p2\n  subgraph pod1\n  a1[\"productpage\"] --- p1[\"proxy\"]\n  end\n  subgraph pod2\n  a2[\"reviews\"] --- p2[\"proxy\"]\n  end\n  p1 -->|mTLS| p2",
    parts=[("namespace label", "asks for injection", "no sidecars"), ("sidecar", "enforces policy", "policy ignored"), ("restart", "recreates pods", "old pods stay outside")],
    failures=[("READY 1/1", "no sidecar", "label the namespace and restart"), ("Label is set but still 1/1", "pods are old", "kubectl rollout restart"),
              ("Policy not enforced", "istioctl analyze", "fix the reported object")],
    real="Injection is decided at pod creation, so plan the restart.",
    consoles=(("mesh", "mesh-sidecar-not-injected"),), cwd="/root/mesh",
    steps=[
        run("look", "Look", "Count containers and read the findings.", ["kubectl get pods -n shop", "istioctl analyze -n shop"],
            [r"kubectl\s+get\s+pods", r"istioctl\s+analyze"], ok_codes=(0, 1), how="1/1 and a namespace label problem."),
        task("label", "Label the namespace", "Set istio-injection=enabled on shop.", engine_task("mesh", "label"),
             ["kubectl label namespace shop istio-injection=enabled --overwrite"], ["kubectl label namespace NAME key=value --overwrite"]),
        task("restart", "Recreate the pods", "Restart the deployments in shop.", all_tasks("mesh"),
             ["kubectl rollout restart deployment -n shop"], ["kubectl rollout restart deployment -n shop"]),
        run("after", "Look again", "Now each pod has two containers.", ["kubectl get pods -n shop"], [r"kubectl\s+get\s+pods"], how="2/2."),
    ],
    ask=("You label a namespace but pods stay 1/1. Why?", "Injection happens only when a pod is created", ["The label is wrong by design", "Sidecars need a reboot", "istiod only runs nightly"],
         "Restart the workloads."),
)

MESH_MTLS = lesson(
    "mesh-strict-mtls", "Service mesh", "advanced", "Make mTLS really strict",
    "Find the narrower policy that reopens plaintext and remove it.",
    simple="PeerAuthentication says whether a workload accepts plaintext. A policy selecting one workload beats the namespace policy.",
    analogy="A locked building with one window left open by a note on that room.",
    why="Auditors test what is accepted, not what you intended.",
    words={"mTLS": "both sides prove identity and encrypt", "STRICT": "mTLS only", "PERMISSIVE": "both accepted, for migration", "PeerAuthentication": "the policy object"},
    diagram="flowchart TB\n  mesh[\"mesh policy\"] --> ns[\"namespace policy\"] --> wl[\"workload selector policy\"] --> port[\"port level\"]\n  port --> eff[\"effective mode\"]",
    parts=[("namespace policy", "default for all workloads", "plaintext accepted"), ("workload policy", "exception", "quietly weakens security"), ("sidecar", "speaks mTLS", "client is rejected")],
    failures=[("Plaintext still accepted", "kubectl get peerauthentication -A", "remove the override"), ("Caller gets reset", "it has no sidecar", "inject and restart it"),
              ("Conflicting policies", "istioctl analyze", "keep one per workload")],
    real="Migrate in PERMISSIVE, watch for plaintext traffic, then switch to STRICT and delete the exceptions.",
    consoles=(("mesh", "mesh-peerauth-permissive-expected-strict"),), cwd="/root/mesh",
    steps=[
        run("policies", "List policies", "Which objects apply?", ["kubectl get peerauthentication -A", "kubectl get pods -n shop"],
            [r"kubectl\s+get\s+peerauthentication", r"kubectl\s+get\s+pods"], how="A selector policy for payments; report-runner has no sidecar."),
        task("inject", "Prepare the caller first", "Restart report-runner so it gets a sidecar.", _has_sidecar("report-runner", "shop"),
             ["kubectl rollout restart deployment/report-runner -n shop"], ["Do this before tightening."]),
        task("strict", "Remove the exception", "Delete the payments-migration policy.", all_tasks("mesh"),
             ["kubectl delete peerauthentication payments-migration -n shop"], ["kubectl delete peerauthentication NAME -n shop"]),
        run("after", "Analyze", "No contradictions remain.", ["istioctl analyze -n shop"], [r"istioctl\s+analyze"], ok_codes=(0, 1), how="Read any remaining finding."),
    ],
    ask=("A namespace is STRICT and a workload policy says PERMISSIVE. Which applies to that workload?", "The workload policy", ["The namespace policy", "Both", "Neither"],
         "The most specific policy wins."),
)

MESH_BREAKER = lesson(
    "mesh-circuit-breaker", "Service mesh", "production", "Size a circuit breaker",
    "Let normal load through while still shedding a flood.",
    simple="A connection pool limit stops a slow service from being buried. Too small a limit rejects normal traffic.",
    analogy="A door counter: set to one, the shop is empty and the queue is angry.",
    why="Limits protect the system only when they match real load.",
    words={"DestinationRule": "traffic policy for a destination", "maxConnections": "open connections allowed", "UO": "response flag: upstream overflow"},
    diagram="flowchart LR\n  c[\"callers\"] --> px[\"proxy: connection pool\"]\n  px -->|within limit| r[\"reviews x3\"]\n  px -->|overflow| f[\"503 UO\"]",
    parts=[("connection pool", "bounds concurrency", "a slow service drags everyone down"), ("pending queue", "short wait", "immediate rejection"), ("replicas", "capacity", "limits hide lack of capacity")],
    failures=[("503 UO at normal load", "limits below real concurrency", "measure and raise"), ("No shedding in a flood", "limits removed", "keep them finite"), ("Change ignored", "not applied", "kubectl apply")],
    real="Set limits from measured peak concurrency with headroom, and alert on overflow counts.",
    consoles=(("mesh", "mesh-circuitbreaker-maxconns-too-low"),), cwd="/root/mesh",
    steps=[
        cat("breaker.yaml", "One connection and one pending request.", "Read the limits"),
        task("raise", "Raise the limits", "Allow 40 connections and 40 pending requests, then apply.", all_tasks("mesh"),
             ["sed -i 's/maxConnections: 1$/maxConnections: 40/' breaker.yaml", "sed -i 's/http1MaxPendingRequests: 1$/http1MaxPendingRequests: 40/' breaker.yaml",
              "kubectl apply -f breaker.yaml"], ["Normal peak is 20 concurrent calls; a flood is 500.", "kubectl apply -f breaker.yaml"]),
        run("after", "Read what is applied", "Check the live object.", ["kubectl get destinationrule reviews -n shop -o yaml"], [r"kubectl\s+get\s+destinationrule"],
            how="Finite limits, above peak."),
    ],
    ask=("Why not remove the limits entirely?", "A flood would overwhelm the service and cascade", ["YAML requires them", "It breaks mTLS", "Pods would restart"],
         "Shedding early is the point."),
)

LESSONS = (PROM_HIST, PROM_GROUPING, GRAF_NODATA, GRAF_POLICY, OTEL_PORTS, OTEL_PII, OTEL_ROLLOUT, MESH_SIDECAR, MESH_MTLS, MESH_BREAKER)
