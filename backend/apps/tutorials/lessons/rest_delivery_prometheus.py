"""Prometheus: eight lessons on scraping, querying, recording and alerting for a billing service."""
from __future__ import annotations

from apps.vmware_sim import monitoring_labs as model

from ._kit import write
from .base import task
from .rest_delivery_kit import L, after, step
from .track_kit import has_text

_PY = "/etc/prometheus/prometheus.yml"
_AL = "/etc/prometheus/rules/alerts.yml"
_RC = "/etc/prometheus/rules/recording.yml"


def _on(key: str) -> dict:
    return {"consoles": ((key, key),)}


def _state(env) -> dict:
    return {"mon": next(iter(env.consoles.values())).mon()}


def _loaded(test, why: str):
    """The files on disk are what Prometheus runs, and `test(state, derived view)` is true."""
    def check(env):
        state = _state(env)
        ok, reason = model.files_loaded(state)
        if not ok:
            return False, reason
        try:
            return bool(test(state, model.D(state))), why
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            return False, why
    return check


def _up(job: str, count: int):
    def test(state, d):
        found = model.targets(d, job)
        return len(found) == count and all(t["health"] == "up" for t in found)
    return test


def _firing(name: str, *instances: str):
    def test(state, d):
        got = {a["labels"].get("instance") for a in model.alerts(d, name) if a["state"] == "firing"}
        return got == set(instances)
    return test


def _q(sid, title, say, expr, seen, how):
    return step(sid, title, say, f"prom query '{expr}'", r"prom\s+query\s+.*" + seen, how=how)


B1 = L(
    "prometheus-add-a-missing-target", "Prometheus", "beginner", "Is everything being watched?",
    "List what Prometheus scrapes, find the copy it does not know about and add it.",
    simple="Prometheus collects numbers by visiting addresses, called targets, on a timer. What is not listed is not measured.",
    analogy="A night guard with a list of rooms: a room left off the list is never checked.",
    why="A service copy that is not scraped can fail for days without any graph or alert noticing.",
    words=["target | one address Prometheus scrapes", "job | a named group of targets", "scrape | one visit to read the metrics",
           "up | 1 when the last scrape worked, 0 when it did not"],
    diagram="flowchart LR\n  p[\"Prometheus\"] -->|scrape| a[\"billing-1\"]\n  p -. not listed .-> b[\"billing-2\"]",
    parts=["static_configs | the list of addresses | copies go unwatched", "reload | applies an edited file | the old list stays",
           "up | shows scrape health | a dead target looks like no data"],
    failures=["A service is missing from graphs | prom targets | add it to the job", "Edit has no effect | was it reloaded | prom reload",
              "Target down | read its last error | fix the address or the service"],
    real="Use service discovery where addresses change often, so new copies are picked up without editing a file.",
    **_on("delivery-prom-one-target"),
    steps=[
        step("targets", "List the targets", "Which billing copies are scraped?", "prom targets", r"prom\s+targets",
             how="Only billing-1."),
        _q("up", "Ask for up", "One series per target.", "up", "up", "billing-2 is not there at all, not even as 0."),
        task("add", "Add the second copy", "Add billing-2:8080 to the billing job and reload.",
             _loaded(_up("billing", 2), "Both billing copies should be scraped and up."),
             [f"sed -i 's/billing-1:8080/billing-1:8080, billing-2:8080/' {_PY}", "prom reload"],
             ["The targets list is comma separated.", "prom reload applies the file."]),
        step("again", "Confirm", "Both should be up.", "prom targets", r"prom\s+targets", how="health: up for each."),
    ],
    ask=("A target that was never configured shows what value of up?", "Nothing: there is no series",
         ["0", "1", "-1"], "up exists only for targets Prometheus knows."),
)

B2 = L(
    "prometheus-find-the-failing-copy", "Prometheus", "beginner", "Filter, rate and group",
    "Use labels to find which copy of a service returns errors.",
    simple="Each number carries labels such as instance and code. rate() turns an ever growing count into a per-second speed.",
    analogy="A car's odometer only grows; the speedometer tells you what is happening now.",
    why="Averaged over all copies, one broken copy can hide behind the healthy ones.",
    words=["label | a name and value attached to a series", "counter | a number that only goes up", "rate | how fast a counter grows",
           "sum by | add series together, keeping some labels"],
    diagram="flowchart LR\n  c[\"counter\"] --> r[\"rate over 5m\"] --> s[\"sum by instance\"] --> who[\"which copy\"]",
    parts=["selector | picks series | you read the wrong numbers", "rate | gives speed | a raw total means nothing",
           "grouping | compares copies | one bad copy is averaged away"],
    failures=["Huge numbers that never fall | it is a counter | wrap it in rate()", "Empty result | check the label value | code is a string",
              "rate returns nothing | window too short | use at least four scrape intervals"],
    real="Start wide, then add one label at a time until the problem stands out.",
    **_on("delivery-prom-billing"),
    steps=[
        _q("raw", "Look at the raw counter", "Only failed requests.", 'http_requests_total{code="500"}', "http_requests_total",
           "Large totals, not yet useful."),
        _q("rate", "Turn it into a rate", "Errors per second for each copy.",
           'sum by (instance) (rate(http_requests_total{code="500"}[5m]))', r"rate\(", "One copy is far above the other."),
        task("name", "Name the failing copy", "Write that copy's instance value to /root/culprit.txt.",
             after(has_text("/root/culprit.txt", r"^billing-2:8080$", why="Write the instance with the high error rate."),
                   (r"prom\s+query\s+.*rate\(.*", "a rate query")),
             ["echo 'billing-2:8080' > /root/culprit.txt"], ["The instance label looks like host:port."]),
    ],
    ask=("Why apply rate() before sum()?", "Each counter's resets must be handled on its own series",
         ["sum is not allowed on counters at all", "rate only works on one label", "It makes the query shorter"],
         "Summing first hides restarts and produces false spikes."),
)

_REC = ("groups:", "  - name: billing", "    rules:", "      - record: job:http_requests:rate5m",
        "        expr: sum by (job) (rate(http_requests_total[5m]))")

I1 = L(
    "prometheus-record-a-busy-query", "Prometheus", "intermediate", "Save a query as its own series",
    "Write a recording rule so dashboards read one ready-made number.",
    simple="A recording rule runs a query on a timer and stores the answer under a new name.",
    analogy="Cooking rice once for the week instead of from scratch for every meal.",
    why="Heavy queries repeated by many dashboards slow Prometheus down and give slightly different answers.",
    words=["recording rule | a stored query result", "rule group | rules evaluated together", "evaluation interval | how often rules run",
           "level:metric:operation | the usual naming pattern"],
    diagram="flowchart LR\n  raw[\"many series\"] --> rule[\"recording rule\"] --> one[\"job:http_requests:rate5m\"] --> dash[\"dashboards\"]",
    parts=["record | the new series name | nothing is stored", "expr | what is computed | a wrong number is saved",
           "rule_files | loads the file | the rule is ignored"],
    failures=["New name returns nothing | was it reloaded | prom reload", "Reload refused | read the message | fix the YAML",
              "History starts today | rules do not backfill | expect data only from now"],
    real="Name rules so readers can tell the labels kept and the function used.",
    **_on("delivery-prom-billing"),
    steps=[
        _q("slow", "Run the query by hand", "This is what dashboards ask today.", "sum by (job) (rate(http_requests_total[5m]))",
           r"sum\s+by", "One number for billing."),
        task("record", "Write the recording rule", f"Write {_RC} with job:http_requests:rate5m, then reload.",
             _loaded(lambda state, d: model.running_rule(state, "job:http_requests:rate5m").get("kind") == "record"
                     and any(r["metric"].get("job") == "billing" for r in model.instant(state, "job:http_requests:rate5m", d)),
                     "The recorded series does not exist for billing yet."),
             [*write(_RC, *_REC), "prom reload"], ["groups, name, rules, record, expr.", "Then prom reload."]),
        _q("use", "Query the new name", "Ask for the stored series.", "job:http_requests:rate5m", "job:http", "The same number."),
    ],
    ask=("When is a recording rule worth adding?", "When a costly query is used often",
         ["For every metric", "Only for counters that reset", "Never, queries are free"], "It trades a little storage for speed."),
)

_ERR = ('sum by (instance) (rate(http_requests_total{job="billing",code="500"}[5m])) / '
        'sum by (instance) (rate(http_requests_total{job="billing"}[5m])) > 0.05')
_ERR_RULE = ("groups:", "  - name: billing", "    rules:", "      - alert: BillingErrors", f"        expr: {_ERR}",
             "        for: 5m", "        labels:", "          severity: critical")


def _rule_loaded(name: str, *needs: str):
    def test(state, d):
        rule = model.running_rule(state, name)
        return rule.get("kind") == "alert" and rule.get("for") not in (None, "0s") and all(n in rule["expr"] for n in needs)
    return test


I2 = L(
    "prometheus-alert-on-error-ratio", "Prometheus", "intermediate", "Alert on a ratio, after it persists",
    "Write an alert for the share of failed requests and watch it go from pending to firing.",
    simple="An alert rule is a query that returns something only when there is a problem. for makes it wait before firing.",
    analogy="A smoke detector that ignores one puff but not five minutes of smoke.",
    why="Alerting on a raw error count pages at busy times and stays silent when traffic is low.",
    words=["ratio | failures divided by all requests", "for | how long it must stay true", "pending | true but not long enough",
           "firing | true long enough to notify"],
    diagram="stateDiagram-v2\n  [*] --> inactive\n  inactive --> pending: expr returns a series\n  pending --> firing: for elapsed\n  pending --> inactive: recovered",
    parts=["expr | says what is wrong | the wrong thing pages", "for | filters blips | every spike wakes someone",
           "labels | decide routing | it reaches no one useful"],
    failures=["Never fires | run the expr as a query | fix selectors", "Fires on tiny traffic | no minimum load | require a request rate too",
              "Stays pending | wait longer than for | check the clock"],
    real="Page on what users feel, such as errors and latency, and keep causes such as CPU for dashboards.",
    **_on("delivery-prom-billing"),
    steps=[
        task("rule", "Write the alert", f"Write {_AL}: BillingErrors when more than 5 percent of a billing copy's requests are 500, for 5m, severity critical. Reload.",
             _loaded(_rule_loaded("BillingErrors", "500", "billing"), "BillingErrors with a for period is not loaded."),
             [*write(_AL, *_ERR_RULE), "prom reload"], ["Divide the 500 rate by the total rate, by instance.", "> 0.05 is 5 percent."]),
        step("pending", "Look at the alert", "It is true but young.", "prom alerts", r"prom\s+alerts", how="state: pending."),
        task("fire", "Let the time pass", "Wait six minutes and check it fires for the failing copy only.",
             _loaded(_firing("BillingErrors", "billing-2:8080"), "BillingErrors should be firing for billing-2 only."),
             ["prom wait 6"], ["prom wait MINUTES moves the clock."]),
    ],
    ask=("The condition clears for one evaluation during the for period. What happens?", "The wait starts again from zero",
         ["It fires anyway", "It fires sooner", "The rule is deleted"], "for needs the condition to hold without a break."),
)

_RELABEL = ("    relabel_configs:", "      - source_labels: [__address__]", '        regex: "([^:]+):.*"', "        target_label: host")

A1 = L(
    "prometheus-relabel-a-host-label", "Prometheus", "advanced", "Shape labels before they are stored",
    "Use relabelling to add a host label without the port to every billing series.",
    simple="Before scraping, Prometheus has a draft set of labels for each target. Relabel rules can copy, change or drop them.",
    analogy="A mail room writing the department on each envelope before it is filed.",
    why="Consistent labels are what let you join one system's metrics with another's.",
    words=["relabel_configs | rules run on target labels", "__address__ | the address about to be scraped", "regex | a pattern whose groups can be reused",
           "target_label | the label to write"],
    diagram="flowchart LR\n  addr[\"__address__ billing-1:8080\"] --> re[\"regex\"] --> host[\"host = billing-1\"] --> series",
    parts=["source_labels | the input | nothing matches", "regex | picks the part | wrong value or none", "target_label | the result | no new label"],
    failures=["Label missing | does the regex match the whole value | it is anchored at both ends", "Target disappeared | a keep or drop rule | check the action",
              "Old series lack the label | relabelling is not retroactive | expect it from now"],
    real="Use metric_relabel_configs, which runs after the scrape, to drop costly series.",
    **_on("delivery-prom-billing"),
    steps=[
        _q("before", "Look at today's labels", "Which labels do billing targets have?", 'up{job="billing"}', "up", "instance includes the port."),
        task("relabel", "Add the host label", "Append relabel_configs to the billing job (the last block of the file) and reload.",
             _loaded(lambda state, d: {t["labels"].get("host") for t in model.targets(d, "billing")} == {"billing-1", "billing-2"},
                     "Each billing target needs a host label without the port."),
             [f"echo '{line}' >> {_PY}" for line in _RELABEL] + ["prom reload"],
             ["source_labels [__address__], a regex with one group, target_label host."]),
        _q("after", "Check the series", "Group by the new label.", "sum by (host) (rate(http_requests_total[5m]))", r"host", "One line per host."),
    ],
    ask=("Prometheus relabel regexes are matched how?", "Against the whole value, anchored at both ends",
         ["Against any substring", "Only from the start", "Case insensitively"], "A partial pattern silently matches nothing."),
)

_GONE = ("groups:", "  - name: presence", "    rules:", "      - alert: LedgerMissing", '        expr: absent(up{job="ledger"})',
         "        for: 2m", "        labels:", "          severity: critical")
_LEDGER = ("  - job_name: ledger", "    static_configs:", "      - targets: [ledger-1:8080]")

A2 = L(
    "prometheus-alert-when-a-metric-is-absent", "Prometheus", "advanced", "Silence is not health",
    "Alert when a whole job stops reporting, then bring the job back.",
    simple="up == 0 needs a target to exist. absent() returns a result when there is no series at all.",
    analogy="A register that only marks pupils who answer will not notice a class that was never listed.",
    why="A removed or renamed job takes its alerts with it, and everything looks calm.",
    words=["absent | returns 1 when nothing matches", "up == 0 | target known but failing", "no data | the query has no series",
           "dead man's switch | an alert that must always be present"],
    diagram="flowchart LR\n  cfg[\"job removed\"] --> none[\"no series\"] --> quiet[\"up == 0 never true\"]\n  none --> absent[\"absent() fires\"]",
    parts=["absent rule | notices missing data | outages go unseen", "job name | must match exactly | the alert fires for ever",
           "for | rides over restarts | every deploy pages"],
    failures=["No alert although the service is gone | query up for the job | add an absent rule",
              "absent fires while healthy | check the label values | they must match the job", "Alert stays after the fix | wait one evaluation | query again"],
    real="Add absent() for the few signals you cannot afford to lose, not for every series.",
    **_on("delivery-prom-no-ledger"),
    steps=[
        _q("nothing", "Ask for the ledger", "Is it reporting?", 'up{job="ledger"}', "ledger", "An empty result."),
        task("rule", "Alert on absence", f"Write {_AL}: LedgerMissing on absent(up) for job ledger, for 2m. Reload.",
             _loaded(_rule_loaded("LedgerMissing", "absent", "ledger"), "LedgerMissing is not loaded."),
             [*write(_AL, *_GONE), "prom reload"], ["absent(up{job=\"ledger\"})"]),
        task("fire", "Wait for it", "Let three minutes pass.",
             _loaded(lambda state, d: any(a["state"] == "firing" for a in model.alerts(d, "LedgerMissing")), "It is not firing yet."),
             ["prom wait 3"], ["prom wait 3"]),
        task("restore", "Restore the job", "Add the ledger job (target ledger-1:8080) to the end of the configuration and reload.",
             _loaded(lambda state, d: _up("ledger", 1)(state, d) and not model.alerts(d, "LedgerMissing")
                     and bool(model.running_rule(state, "LedgerMissing")), "The ledger should be scraped and the alert resolved, rule kept."),
             [f"echo '{line}' >> {_PY}" for line in _LEDGER] + ["prom reload"], ["A new job_name block under scrape_configs."]),
    ],
    ask=("Why does up == 0 miss a deleted job?", "There is no series left to equal 0",
         ["up is never 0", "Deleted jobs report 1", "Alerts stop at reload"], "A comparison over nothing returns nothing."),
)

P1 = L(
    "prometheus-reload-was-rejected", "Prometheus", "production", "The change that never took effect",
    "A new target was added to the file but never appeared: find why the reload is refused.",
    simple="Prometheus checks a new configuration before using it. If it is wrong, it keeps running the old one.",
    analogy="A form returned for one mistake: until it is accepted, the old details stay on record.",
    why="The file looks right, people believe it is live, and the new service is unmonitored.",
    words=["reload | ask Prometheus to read its files again", "validation | checking before applying",
           "running config | what is actually in use", "promtool | the real tool that checks files"],
    diagram="flowchart LR\n  file[\"edited file\"] --> check{\"valid?\"}\n  check -->|yes| run[\"running config\"]\n  check -->|no| old[\"old config stays\"]",
    parts=["file on disk | what you intend | nothing changes", "validator | protects the running server | a typo breaks monitoring",
           "reload status | says which won | you assume success"],
    failures=["New target absent | prom reload and read the reply | fix the named field", "Indentation error | the message gives a place | use spaces",
              "Restart instead of reload | a bad file stops the server | validate first"],
    real="Run promtool check config in the pipeline and alert on prometheus_config_last_reload_successful.",
    **_on("delivery-prom-rejected"),
    steps=[
        step("targets", "Compare with the file", "The file lists two billing copies. What is scraped?", "prom targets", r"prom\s+targets",
             how="Only one."),
        step("reload", "Reload and read the answer", "Do not ignore the message.", "prom reload", r"prom\s+reload",
             how="It names a field that does not exist."),
        task("fix", "Fix and reload", "Correct the misspelt field and reload.",
             _loaded(_up("billing", 2), "Both billing copies should be running and up."),
             [f"sed -i 's/scrape_intervall/scrape_interval/' {_PY}", "prom reload"], ["One letter too many."]),
    ],
    ask=("A reload fails. What is Prometheus doing now?", "Running the previous good configuration",
         ["Stopped", "Running half of the new file", "Scraping nothing"], "That is safe, and easy to miss."),
)

_DISK = ("groups:", "  - name: capacity", "    rules:", "      - alert: VarFillsSoon",
         '        expr: predict_linear(node_filesystem_avail_bytes{mountpoint="/var"}[1h], 4 * 3600) < 0',
         "        for: 5m", "        labels:", "          severity: warning")

P2 = L(
    "prometheus-warn-before-the-disk-is-full", "Prometheus", "production", "Warn hours before the disk is full",
    "Predict from the trend instead of waiting for a fixed percentage.",
    simple="predict_linear continues the recent line into the future and says where it will be.",
    analogy="Seeing the fuel needle drop fast and knowing you will not reach the next town.",
    why="20 percent free is calm on a quiet disk and an emergency on one filling quickly.",
    words=["predict_linear | extend the recent trend", "range vector | the samples over a time window", "capacity alert | warns before a limit",
           "slope | change per second"],
    diagram="flowchart LR\n  past[\"last 1h\"] --> line[\"trend\"] --> future[\"in 4h\"] --> q{\"below 0?\"}\n  q -->|yes| warn",
    parts=["window | how much history | noise drives the guess", "horizon | how far ahead | no time left to act",
           "for | ignores short bursts | a backup job pages"],
    failures=["Alerts on a one-off copy | window too short | lengthen it", "Misses a sudden fill | prediction needs a trend | keep a low-space alert too",
              "Fires for every mount | no selector | name the mount or filter types"],
    real="Choose the horizon from how long it takes someone to respond and add space.",
    **_on("delivery-prom-disk"),
    steps=[
        _q("now", "Read the free space", "Is it low yet?",
           'node_filesystem_avail_bytes{mountpoint="/var"} / node_filesystem_size_bytes{mountpoint="/var"}', "size_bytes", "0.2: a fifth is free."),
        _q("later", "Predict four hours ahead", "Continue the trend.",
           'predict_linear(node_filesystem_avail_bytes{mountpoint="/var"}[1h], 4 * 3600)', "predict_linear", "Below zero: it will be full."),
        task("rule", "Write the capacity alert", f"Write {_AL}: VarFillsSoon on that prediction below 0, for 5m. Reload.",
             _loaded(_rule_loaded("VarFillsSoon", "predict_linear", "/var"), "VarFillsSoon is not loaded."),
             [*write(_AL, *_DISK), "prom reload"], ["predict_linear(metric[1h], 4 * 3600) < 0"]),
        task("fire", "Wait and confirm", "After six minutes it should fire for db-1.",
             _loaded(_firing("VarFillsSoon", "db-1:9100"), "VarFillsSoon is not firing for db-1."),
             ["prom wait 6"], ["prom wait 6"]),
    ],
    ask=("Why is a fixed 90 percent alert not enough?", "It ignores how fast the disk is filling",
         ["Percentages are not stored", "Disks cannot reach 90", "It can only run daily"], "Speed decides how much time you have."),
)

LESSONS: tuple = (B1, B2, I1, I2, A1, A2, P1, P2)
ANSWER_ONLY: tuple = ()
