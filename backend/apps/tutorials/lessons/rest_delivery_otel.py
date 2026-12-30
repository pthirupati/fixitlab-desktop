"""OpenTelemetry: eight lessons on the path from a service, through the Collector, to the backends."""
from __future__ import annotations

from apps.vmware_sim import otel_labs, otel_sim

from .base import task
from .rest_delivery_kit import L, after, step
from .track_kit import has_text

_D = "/root/otel"
_C = f"{_D}/collector.yaml"
_ALL = {"frontend", "checkout", "payment", "inventory"}


def _on(key: str) -> dict:
    return {"consoles": ((key, key),), "cwd": _D}


def _telemetry(test, why: str):
    """`test(result)` of running the deployed configuration is true."""
    def check(env):
        console = next(iter(env.consoles.values()))
        state = console.engine._ensure(console.sid)["state"]  # noqa: SLF001
        res = otel_labs.run_state(state)
        try:
            return res.status == "running" and bool(test(res)), why
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            return False, why
    return check


def _services(res, signal: str, backend: str) -> set:
    return {item["res"].get("service.name") for item in res.visible(signal, backend)}


def _summary(how: str, sid: str = "summary", title: str = "See what was stored"):
    return step(sid, title, "Ask the backends what they received.", "backend summary", r"backend\s+summary", how=how)


def _cat(how: str, name: str = "collector.yaml"):
    return step("read", "Read the file", "Read it before changing it.", f"cat {name}", rf"cat\s+{name}".replace(".", r"\."), how=how)


def _apply_task(sid: str, title: str, say: str, check, commands: list, hints: list):
    return task(sid, title, say, check, [*commands, "kubectl apply -f collector.yaml"], hints)


B1 = L(
    "otel-traces-go-only-to-debug", "OpenTelemetry", "beginner", "The traces that went nowhere",
    "Follow the pipeline from receiver to exporter and send traces to the trace store.",
    simple="The Collector receives telemetry, processes it and exports it. A pipeline lists which parts each signal goes through.",
    analogy="A sorting office: mail arrives, is sorted, and leaves on the trucks named for that route.",
    why="Declaring a destination is not enough; if no pipeline names it, nothing is sent there.",
    words=["signal | traces, metrics or logs", "receiver | how data comes in", "exporter | where it goes out",
           "pipeline | receivers, processors and exporters for one signal"],
    diagram="flowchart LR\n  svc[\"services\"] --> r[\"otlp receiver\"] --> p[\"processors\"] --> e[\"exporters\"] --> tempo[\"Tempo\"]",
    parts=["receiver | accepts data | services cannot send", "pipeline | connects the parts | declared parts do nothing",
           "exporter | delivers | data stays in the Collector"],
    failures=["Backend empty | is the exporter listed in the pipeline | add it", "Change has no effect | was it applied | kubectl apply",
              "Debug shows data but the store does not | only debug is listed | add the real exporter"],
    real="The debug exporter is useful beside a real exporter, never instead of one.",
    **_on("delivery-otel-debug"),
    steps=[
        _summary("spans_stored is 0."),
        _cat("Look at the traces pipeline under service."),
        _apply_task("export", "Export the traces", "Add otlp/tempo to the traces exporters and apply.",
                    _telemetry(lambda res: _services(res, "traces", "tempo") >= _ALL, "Tempo does not have spans from all four services."),
                    ["sed -i 's|exporters: \\[debug\\]|exporters: [debug, otlp/tempo]|' collector.yaml"],
                    ["The exporter is already declared; list it in the pipeline."]),
        step("traces", "Look at the traces", "They should be there now.", "backend traces", r"backend\s+traces", how="One row per request."),
    ],
    ask=("An exporter is declared but not used by any pipeline. What does it receive?", "Nothing",
         ["Everything", "Only traces", "Only errors"], "Only pipelines move data."),
)

B2 = L(
    "otel-give-the-service-a-name", "OpenTelemetry", "beginner", "Who is unknown_service?",
    "Find a service that reports without a name and set it.",
    simple="Every piece of telemetry says which service sent it, in the resource attribute service.name.",
    analogy="A return address on a letter.",
    why="Unnamed services cannot be searched, graphed or alerted on.",
    words=["service.name | the name a service reports", "resource | facts about the sender", "environment variable | a setting given at start",
           "SDK | the library that creates telemetry"],
    diagram="flowchart LR\n  env[\"OTEL_SERVICE_NAME\"] --> sdk[\"SDK\"] --> spans[\"spans with service.name\"] --> store",
    parts=["service name | identifies the sender | unknown_service", "deployment settings | supply it | each release loses it",
           "backend | groups by it | one service looks like another"],
    failures=["unknown_service in the list | OTEL_SERVICE_NAME missing | set it", "Two services share a name | copied settings | give each its own",
              "Old name still shown | old data remains | look at new data"],
    real="Set service.name from the deployment's own labels so it cannot be forgotten.",
    **_on("delivery-otel-name"),
    steps=[
        step("find", "Find the odd one", "Which service name looks wrong?", "backend traces", r"backend\s+traces", how="unknown_service:python3."),
        step("settings", "Read the settings", "Which service has no name?", "cat services.yaml", r"cat\s+services\.yaml", how="checkout."),
        task("name", "Name it", "Set OTEL_SERVICE_NAME=checkout on the checkout deployment.",
             _telemetry(lambda res: _services(res, "traces", "tempo") == _ALL, "The store should show exactly the four named services."),
             ["kubectl set env deploy/checkout OTEL_SERVICE_NAME=checkout"], ["kubectl set env deploy/NAME KEY=value"]),
        step("again", "Look again", "All four are named.", "backend traces --service checkout", r"backend\s+traces\s+--service\s+checkout",
             how="Rows appear for checkout."),
    ],
    ask=("Where is service.name stored?", "In the resource attributes of the telemetry",
         ["In each log message text", "In the Collector's name", "In the backend's URL"], "It describes the producer, not one event."),
)


def _environment(res) -> bool:
    items = res.visible("traces") + res.visible("logs")
    return bool(items) and all(item["res"].get("deployment.environment") == "prod" for item in items)


I1 = L(
    "otel-stamp-the-environment", "OpenTelemetry", "intermediate", "Stamp every record with its environment",
    "Correct a resource processor and put it into the pipelines.",
    simple="A processor changes data on its way through. The resource processor adds facts about the sender.",
    analogy="A post office stamping the branch name on every parcel.",
    why="Without the environment, a staging error and a production error look the same.",
    words=["processor | changes data in flight", "upsert | add or overwrite", "attribute | a name and value", "order | processors run as listed"],
    diagram="flowchart LR\n  r[\"receive\"] --> ml[\"memory_limiter\"] --> res[\"resource\"] --> b[\"batch\"] --> x[\"export\"]",
    parts=["processor definition | what to change | nothing to run", "pipeline list | runs it | defined but idle",
           "value | what is written | wrong label everywhere"],
    failures=["Attribute missing | is the processor in that pipeline | list it", "Wrong value | read the definition | fix and apply",
              "Missing on logs only | each pipeline has its own list | add it there too"],
    real="Keep memory_limiter first and batch last; put enrichment between them.",
    **_on("delivery-otel-environment"),
    steps=[
        _cat("A resource processor exists. Which pipelines use it?"),
        task("value", "Correct the value", "This is production: change staging to prod.",
             has_text(_C, r"value: prod$", why="The resource processor should write prod."),
             ["sed -i 's/value: staging/value: prod/' collector.yaml"], ["sed -i 's/old/new/' collector.yaml"]),
        _apply_task("wire", "Use it everywhere", "Put resource between memory_limiter and batch in every pipeline, then apply.",
                    _telemetry(_environment, "Not every span and log record carries deployment.environment=prod."),
                    ["sed -i 's/\\[memory_limiter, batch\\]/[memory_limiter, resource, batch]/' collector.yaml"],
                    ["processors: [memory_limiter, resource, batch]"]),
        step("check", "Check one trace", "Read the store.", "backend logs --severity ERROR", r"backend\s+logs", how="The errors are listed."),
    ],
    ask=("A processor is defined but not listed in a pipeline. What happens?", "It never runs",
         ["It runs on everything", "The Collector stops", "It runs last"], "Definitions are only a menu."),
)


def _quarter(res) -> bool:
    kept = [r for r in otel_sim.request_view(res, "tempo") if r.kept]
    return 5 <= len(kept) <= 30 and all(r.complete for r in kept)


I2 = L(
    "otel-keep-a-quarter-of-the-traces", "OpenTelemetry", "intermediate", "Keep fewer traces, but whole ones",
    "Sample at the first service and let the others follow its decision.",
    simple="Head sampling decides at the start of a request whether to record it. The choice travels with the request.",
    analogy="Choosing which parcels to track at the counter, then tracking those at every depot.",
    why="Storing every trace is costly; storing random halves of traces is useless.",
    words=["sampling | recording only some requests", "head sampling | decided at the start", "parent based | follow the caller's choice",
           "ratio | the share kept, 0 to 1"],
    diagram="flowchart LR\n  fe[\"frontend: 25%\"] -->|decision| ck[\"checkout follows\"] --> pay[\"payment follows\"]",
    parts=["root sampler | chooses | everything is stored", "parent based | keeps traces whole | broken traces",
           "propagation | carries the choice | services decide alone"],
    failures=["Traces with missing parts | services sample separately | use parentbased", "No change | set on the wrong service | set it at the entry point",
              "Errors missing | head sampling cannot know outcomes | use tail sampling for those"],
    real="Compute request rates from metrics, not from sampled traces.",
    **_on("delivery-otel-sampling"),
    steps=[
        _summary("All requests are stored."),
        task("sample", "Sample at the front", "On frontend set OTEL_TRACES_SAMPLER=parentbased_traceidratio and OTEL_TRACES_SAMPLER_ARG=0.25.",
             _telemetry(_quarter, "About a quarter of the requests should be stored, each as a whole trace."),
             ["kubectl set env deploy/frontend OTEL_TRACES_SAMPLER=parentbased_traceidratio OTEL_TRACES_SAMPLER_ARG=0.25"],
             ["Two variables on one set env command."]),
        step("after", "Compare", "Count the stored traces again.", "backend summary", r"backend\s+summary", how="Far fewer."),
    ],
    ask=("Why set the ratio on the first service only?", "The others follow its decision, so traces stay whole",
         ["Others cannot sample", "It saves a restart", "The Collector requires it"], "The default sampler is parent based."),
)


def _span_metrics(res) -> bool:
    names = {item["name"] for item in res.visible("metrics")}
    return any("calls" in name for name in names) and _services(res, "traces", "tempo") >= _ALL


A1 = L(
    "otel-metrics-from-spans", "OpenTelemetry", "advanced", "Get request metrics from traces",
    "Join the traces pipeline to the metrics pipeline with the spanmetrics connector.",
    simple="A connector is the end of one pipeline and the start of another. spanmetrics counts spans and reports the counts as metrics.",
    analogy="A turnstile that lets people through and counts them.",
    why="You get request, error and duration numbers for every service without changing its code.",
    words=["connector | exporter of one pipeline, receiver of another", "spanmetrics | turns spans into metrics",
           "RED | rate, errors, duration", "dimension | a label on those metrics"],
    diagram="flowchart LR\n  t[\"traces pipeline\"] --> sm((\"spanmetrics\")) --> m[\"metrics pipeline\"] --> prom[\"Prometheus\"]\n  t --> tempo[\"Tempo\"]",
    parts=["traces exporter list | feeds the connector | nothing is counted", "metrics receiver list | takes its output | the config is rejected",
           "original exporter | keeps traces | traces disappear"],
    failures=["Collector will not start | used on one side only | use it as exporter and receiver", "Traces gone | exporter list replaced | keep otlp/tempo",
              "Numbers too low | sampled before counting | count before sampling"],
    real="Count before tail sampling, or the metrics only describe the traces you kept.",
    **_on("delivery-otel-spanmetrics"),
    steps=[
        _cat("The connector is declared but unused."),
        task("out", "Feed the connector", "Add spanmetrics to the traces exporters, keeping otlp/tempo.",
             has_text(_C, r"exporters: \[otlp/tempo, spanmetrics\]", why="The traces pipeline should export to Tempo and spanmetrics."),
             ["sed -i 's|exporters: \\[otlp/tempo\\]|exporters: [otlp/tempo, spanmetrics]|' collector.yaml"], ["exporters is a list."]),
        step("half", "Validate the half-done file", "See what the Collector says about a connector used on one side.",
             "otelcol validate --config collector.yaml", r"otelcol\s+validate", how="It refuses: not used in any receiver pipeline.", ok_codes=(1,)),
        _apply_task("in", "Receive from the connector", "Add spanmetrics to the metrics receivers (next to otlp) and apply.",
                    _telemetry(_span_metrics, "Prometheus has no call counts from spans yet."),
                    ["sed -i '/^    metrics:/,/exporters:/ s|receivers: \\[otlp\\]|receivers: [otlp, spanmetrics]|' collector.yaml"],
                    ["Only the metrics pipeline changes."]),
        step("query", "Read the metrics", "Find the call counter.", "backend metrics calls", r"backend\s+metrics\s+calls", how="One series per span name."),
    ],
    ask=("What must be true of a connector?", "It is used as an exporter in one pipeline and a receiver in another",
         ["It is listed as a processor", "It has an endpoint", "It is first in the file"], "It joins two pipelines."),
)

_LOGS = ("    logs:", "      receivers: [otlp]", "      processors: [memory_limiter, batch]", "      exporters: [otlphttp/loki]")

A2 = L(
    "otel-from-error-log-to-trace", "OpenTelemetry", "advanced", "From an error message to the failing call",
    "Add the missing logs pipeline, then follow one error log to its trace.",
    simple="A log written during a request can carry that request's trace id. With it you jump from the message to the whole call path.",
    analogy="An order number on a complaint lets you pull up the whole order.",
    why="A log says what went wrong in one service; the trace shows where it started.",
    words=["trace id | one id for a whole request", "span | one step of it", "correlation | joining signals by id", "severity | how serious a log is"],
    diagram="flowchart LR\n  log[\"ERROR log with trace id\"] --> trace[\"trace\"] --> span[\"the span that failed first\"]",
    parts=["logs pipeline | delivers logs | no logs at all", "trace id in logs | the link | search by timestamp and hope",
           "traces | the path | the cause stays hidden"],
    failures=["No logs stored | is there a logs pipeline | add it", "Logs without trace id | the SDK does not inject it | enable log correlation",
              "Trace not found | it was sampled out | keep error traces"],
    real="Show the trace id in error pages and tickets, so support can hand engineers the exact request.",
    **_on("delivery-otel-logs"),
    steps=[
        _summary("logs_stored is 0."),
        _apply_task("pipeline", "Add the logs pipeline", "Append a logs pipeline (otlp in, otlphttp/loki out) at the end of collector.yaml and apply.",
                    _telemetry(lambda res: _services(res, "logs", "loki") >= _ALL, "Loki does not have logs from every service."),
                    [f"echo '{line}' >> collector.yaml" for line in _LOGS], ["It is one more block under service.pipelines, indented four spaces."]),
        step("errors", "List the errors", "Each has a trace id.", "backend logs --severity ERROR", r"backend\s+logs\s+--severity",
             how="Copy the start of one TRACE value."),
        step("trace", "Follow one into the traces", "List the failed traces and open one with backend trace ID.", "backend traces --status error",
             r"backend\s+traces\s+--status\s+error", how="The deepest ERROR span is in payment."),
        task("cause", "Record the origin", "Write the service where the errors start to /root/root-cause.txt.",
             after(has_text("/root/root-cause.txt", r"^payment$", why="Name the service whose span fails first."),
                   (r"backend\s+traces?\s+.*", "a trace search")),
             ["echo 'payment' > /root/root-cause.txt"], ["Look for the service furthest down the call chain with an error."]),
    ],
    ask=("Which service is usually the cause when a whole chain shows errors?", "The one deepest in the chain that failed first",
         ["The one the user called", "The busiest one", "The Collector"], "Errors travel back up to callers."),
)

P1 = L(
    "otel-read-the-export-failure", "OpenTelemetry", "production", "Healthy pod, empty store",
    "The Collector runs but drops every span: read its log and fix the exporter.",
    simple="A running Collector can still fail to deliver. Its own log says which exporter failed and why.",
    analogy="A courier who turns up for work every day but has the wrong address.",
    why="Pod health checks stay green while all traces are being thrown away.",
    words=["export failure | delivery refused", "gRPC port | 4317 by default", "HTTP port | 4318 by default", "dropped items | data lost for good"],
    diagram="flowchart LR\n  col[\"Collector\"] -->|\"otlp (gRPC) to :4318\"| x[\"refused\"]\n  col -->|\"otlp (gRPC) to :4317\"| ok[\"Tempo\"]",
    parts=["exporter type | chooses the protocol | protocol mismatch", "endpoint | host and port | connection refused",
           "own logs | explain failures | you guess"],
    failures=["Store empty, pod fine | kubectl logs deploy/otel-collector | fix the named exporter", "connection refused | wrong port or host | check the protocol's port",
              "Certificate error | private CA | trust it, do not disable checks"],
    real="Alert on the Collector's failed-send counters, not only on whether the pod runs.",
    **_on("delivery-otel-export"),
    steps=[
        step("pod", "Check the pod", "It looks fine.", "kubectl get pods", r"kubectl\s+get\s+pods", how="Running, 1/1."),
        step("log", "Read its log", "Find the failing exporter.", "kubectl logs deploy/otel-collector", r"kubectl\s+logs\s+.*otel-collector",
             how="Exporting failed for otlp/tempo."),
        _apply_task("port", "Fix the endpoint", "The otlp exporter speaks gRPC: point it at port 4317 and apply.",
                    _telemetry(lambda res: _services(res, "traces", "tempo") >= _ALL, "Traces still do not arrive in Tempo."),
                    ["sed -i 's/tempo:4318/tempo:4317/' collector.yaml"], ["otlp is gRPC; otlphttp is HTTP."]),
        step("verify", "Verify", "Count what is stored.", "backend summary", r"backend\s+summary", how="spans_stored is above zero."),
    ],
    ask=("Which exporter speaks OTLP over HTTP?", "otlphttp", ["otlp", "debug", "prometheus"], "otlp is the gRPC one."),
)

P2 = L(
    "otel-collector-will-not-start", "OpenTelemetry", "production", "One bad line, no telemetry at all",
    "A change left the Collector restarting: validate, fix and then apply.",
    simple="The Collector refuses a configuration with any error and will not start. Validate before you deploy.",
    analogy="A spell check before the letter is sent to everyone.",
    why="While it restarts, traces, metrics and logs from every service are lost.",
    words=["CrashLoopBackOff | keeps starting and failing", "validate | check without running", "configured | defined in its section",
           "rollback | return to the last good file"],
    diagram="flowchart LR\n  edit --> v{\"otelcol validate\"}\n  v -->|fails| edit\n  v -->|passes| apply --> run[\"running\"]",
    parts=["validation | finds errors early | the outage finds them", "component definitions | what pipelines may name | reference to nothing",
           "apply | rolls it out | the fix is never live"],
    failures=["CrashLoopBackOff after a change | otelcol validate | fix the named reference", "Validates but no data | wiring is wrong | check pipelines",
              "Cannot find the fault | compare with the last good file | roll back first"],
    real="Run the validation in the pipeline that deploys the configuration, so a bad file never reaches the cluster.",
    **_on("delivery-otel-crash"),
    steps=[
        step("pod", "Check the pod", "What state is it in?", "kubectl get pods", r"kubectl\s+get\s+pods", how="CrashLoopBackOff."),
        step("validate", "Validate the file", "Let the Collector name the problem.", "otelcol validate --config collector.yaml",
             r"otelcol\s+validate", how="A processor is referenced but not configured.", ok_codes=(1,)),
        _apply_task("fix", "Fix and apply", "Remove the reference to the processor that does not exist, then apply.",
                    _telemetry(lambda res: _services(res, "traces", "tempo") >= _ALL, "The Collector is not delivering traces yet."),
                    ["sed -i 's/memory_limiter, resource, batch/memory_limiter, batch/' collector.yaml",
                     "otelcol validate --config collector.yaml"],
                    ["Either define it or stop listing it."]),
        step("healthy", "Confirm", "The pod should be running.", "kubectl get pods", r"kubectl\s+get\s+pods", how="Running."),
    ],
    ask=("When should configuration be validated?", "Before it is applied", ["After users complain", "Only at first install", "Never, apply checks it"],
         "apply accepts the file; the Collector then fails to start."),
)

LESSONS: tuple = (B1, B2, I1, I2, A1, A2, P1, P2)
ANSWER_ONLY: tuple = ()
