"""Grafana: eight lessons on panels, variables and alert rules for a billing service."""
from __future__ import annotations

from apps.vmware_sim import monitoring_labs as model

from .base import task
from .rest_delivery_kit import L, step


def _on(key: str) -> dict:
    return {"consoles": ((key, key),)}


def _graf(test, why: str):
    """`test(grafana objects, what they evaluate to)` is true."""
    def check(env):
        view = model.GD({"mon": next(iter(env.consoles.values())).mon()})
        try:
            return bool(test(view["mon"]["grafana"], view["g"])), why
        except (KeyError, IndexError, TypeError, AttributeError, ValueError, StopIteration):
            return False, why
    return check


def _panel(graf: dict, pid: int) -> dict:
    board = next(d for d in graf["dashboards"] if d["uid"] == "billing")
    return next(p for p in board["panels"] if p["id"] == pid)


def _shown(view: dict, pid: int) -> dict:
    return view["dashboards"]["billing"]["panels"][str(pid)]


def _rule(graf: dict, uid: str) -> dict:
    return next(r for r in graf["alert_rules"] if r["uid"] == uid)


def _alerting(view: dict, uid: str) -> set:
    return {i["labels"].get("instance") for i in view["rules"][uid]["instances"] if i["state"] == "Alerting"}


def _get(kind: str, uid: str, title: str, say: str, how: str, sid: str = "read"):
    return step(sid, title, say, f"grafana get {kind} {uid}", rf"grafana\s+get\s+{kind}\s+{uid}", how=how)


B1 = L(
    "grafana-why-is-this-panel-empty", "Grafana", "beginner", "A panel that says No data",
    "Read a dashboard, run its query yourself and fix the typo in it.",
    simple="A panel is a query plus a way of drawing the answer. No data means the query returned nothing.",
    analogy="A search that finds nothing because the name is misspelt.",
    why="An empty panel looks like a quiet system, so real trouble can sit behind it.",
    words=["dashboard | a page of panels", "panel | one graph or number", "datasource | where the query is sent",
           "label matcher | the filter inside the braces"],
    diagram="flowchart LR\n  panel --> query[\"PromQL\"] --> ds[\"datasource\"] --> prom[\"Prometheus\"] --> answer[\"series or nothing\"]",
    parts=["panel query | asks the question | wrong or empty graph", "datasource | carries it | every panel fails",
           "labels | select the series | a typo returns nothing"],
    failures=["One panel empty | run its query directly | fix the selector", "All panels empty | test the datasource | fix its address",
              "Empty after a rename | label values changed | update the query"],
    real="Copy the panel query into Explore first: it separates a bad query from bad drawing.",
    **_on("delivery-graf-board"),
    steps=[
        _get("dashboard", "billing", "Read the dashboard", "Find the query of Request rate.", "Look at the job name."),
        step("try", "Run the correct query", "Check that the service does report.", "prom query 'sum(rate(http_requests_total{job=\"billing\"}[5m]))'",
             r"prom\s+query\s+.*billing", how="A number comes back."),
        task("fix", "Fix the panel", "Correct the job name in the billing dashboard.",
             _graf(lambda graf, view: 'job="billing"' in _panel(graf, 1)["expr"] and _shown(view, 1)["status"] == "ok",
                   "Request rate still has no data."),
             ["grafana replace dashboard billing biling billing"], ["grafana replace dashboard UID OLD NEW"]),
    ],
    ask=("What does No data tell you?", "The query returned no series", ["The service is healthy", "Grafana is down", "The value is zero"],
         "Zero is data; no data is not."),
)

_MAPPINGS = '[{"type":"value","value":0,"text":"DOWN"},{"type":"value","value":1,"text":"UP"}]'

B2 = L(
    "grafana-show-words-instead-of-numbers", "Grafana", "beginner", "Show UP and DOWN, not 1 and 0",
    "Add value mappings so a status panel reads like a status.",
    simple="A value mapping tells a panel which words to show for particular numbers.",
    analogy="A traffic light instead of a table of voltages.",
    why="During an incident people read words and colours faster than they decode numbers.",
    words=["value mapping | number to text", "stat panel | a big single value", "up | 1 when a scrape works", "series | one line of data"],
    diagram="flowchart LR\n  one[\"up = 1\"] --> map[\"mapping\"] --> u[\"UP\"]\n  zero[\"up = 0\"] --> map --> d[\"DOWN\"]",
    parts=["query | supplies the numbers | nothing to show", "mapping | translates them | readers guess", "panel type | how it is drawn | hard to scan"],
    failures=["Number still shown | the value does not equal the mapped one | check the value", "Every copy says UP while one is dead | dead copy not scraped | add an absence check",
              "Mapping lost | dashboard overwritten by provisioning | edit the source file"],
    real="Never rely on colour alone: keep the word, so everyone can read the panel.",
    **_on("delivery-graf-board"),
    steps=[
        _get("dashboard", "billing", "Read the dashboard", "Copies up is the second panel.", "It queries up."),
        step("values", "See the raw values", "What numbers arrive?", "prom query 'up{job=\"billing\"}'", r"prom\s+query\s+.*up", how="1 for each."),
        task("map", "Map the values", "On the second panel (panels.1) set mappings: 0 is DOWN, 1 is UP.",
             _graf(lambda graf, view: {(str(m["value"]), m["text"]) for m in _panel(graf, 2)["mappings"]} == {("0", "DOWN"), ("1", "UP")}
                   and {r["display"] for r in _shown(view, 2)["rows"]} == {"UP"}, "The panel should read UP for both copies, with 0 mapped to DOWN."),
             [f"grafana set dashboard billing panels.1.mappings='{_MAPPINGS}'"],
             ["A list of objects with type value, value and text."]),
        _get("dashboard", "billing", "Check the model", "See what was saved.", "mappings is in panel 2.", sid="again"),
    ],
    ask=("Why keep the words as well as colours?", "Some readers cannot tell the colours apart",
         ["Colours cost more", "Words load faster", "Alerts need words"], "Do not carry meaning by colour alone."),
)

_VARS = ('[{"name":"instance","type":"query","query":"label_values(http_requests_total, instance)",'
         '"current":"billing-2:8080"}]')

I1 = L(
    "grafana-one-panel-any-copy", "Grafana", "intermediate", "One panel for every copy",
    "Replace a hard coded instance with a dashboard variable.",
    simple="A variable is a drop-down at the top of a dashboard. Queries use its value in place of a fixed name.",
    analogy="A form letter with a blank for the name.",
    why="Hard coded names mean one dashboard per server, each drifting from the others.",
    words=["variable | a chosen value used in queries", "label_values | all values of a label", "interpolation | putting the value into the query",
           "hard coded | written in literally"],
    diagram="flowchart LR\n  lv[\"label_values\"] --> drop[\"drop-down\"] --> expr[\"instance=$instance\"] --> panel",
    parts=["variable query | fills the list | empty drop-down", "$name in expr | uses the choice | the panel never changes",
           "current value | what is shown | confusing default"],
    failures=["Empty list | run the label query | fix the metric or label", "Panel ignores the choice | is $name in the query | replace the fixed value",
              "All selected breaks it | equals cannot match several | use =~"],
    real="Chain variables, such as environment then instance, so lists stay short.",
    **_on("delivery-graf-board"),
    steps=[
        _get("dashboard", "billing", "Find the fixed name", "Look at panel 3.", "billing-1:8080 is written in."),
        task("variable", "Add the variable", "Add a query variable called instance that lists the instance label of http_requests_total.",
             _graf(lambda graf, view: view["dashboards"]["billing"]["variables"]["instance"]["options"] == ["billing-1:8080", "billing-2:8080"],
                   "The variable should offer both billing instances."),
             [f"grafana set dashboard billing templating='{_VARS}'"], ["templating is a list; query is label_values(metric, label)."]),
        task("use", "Use it in the panel", "Replace the fixed instance in the query with $instance.",
             _graf(lambda graf, view: 'instance="$instance"' in _panel(graf, 3)["expr"] and _shown(view, 3)["status"] == "ok",
                   "Panel 3 should filter on $instance and show data."),
             ["grafana replace dashboard billing billing-1:8080 '$instance'"], ["Quote '$instance' so it stays literal."]),
    ],
    ask=("Where does a query variable get its list?", "From a query against the datasource",
         ["From a file on the browser", "You must type each value", "From alert rules"], "New instances appear by themselves."),
)

I2 = L(
    "grafana-alert-threshold-units", "Grafana", "intermediate", "An alert that can never fire",
    "Fix a threshold written as a percentage against a ratio, and give it a pending period.",
    simple="A ratio runs from 0 to 1. A threshold of 5 against it means 500 percent, which never happens.",
    analogy="A speed limit written in metres per second and read as miles per hour.",
    why="A silent alert rule is worse than none, because people believe they are covered.",
    words=["ratio | part divided by whole, 0 to 1", "threshold | the line that triggers", "pending period | how long before firing",
           "alert instance | one firing series"],
    diagram="flowchart LR\n  q[\"ratio per copy\"] --> t{\"> threshold?\"} -->|yes| p[\"Pending\"] -->|for elapsed| a[\"Alerting\"]",
    parts=["query | computes the ratio | wrong signal", "threshold | decides | never or always fires", "for | ignores blips | noisy pages"],
    failures=["Never fires | compare query values with the threshold | fix the units", "Fires instantly on spikes | for is 0 | set a pending period",
              "Fires for healthy copies | threshold too low | base it on normal values"],
    real="Test a new rule by checking what it would have done during a past incident.",
    **_on("delivery-graf-threshold"),
    steps=[
        _get("alert_rule", "errors", "Read the rule", "Look at threshold and for.", "value 5, for 0s."),
        step("values", "See the real values", "How large is the ratio?",
             "prom query 'sum by (instance) (rate(http_requests_total{job=\"billing\",code=\"500\"}[5m])) / sum by (instance) (rate(http_requests_total{job=\"billing\"}[5m]))'",
             r"prom\s+query\s+.*code.*", how="0.002 and 0.12."),
        task("fix", "Fix the rule", "Use 0.05 for 5 percent and a pending period of 5m.",
             _graf(lambda graf, view: float(_rule(graf, "errors")["threshold"]["value"]) == 0.05 and _rule(graf, "errors")["for"] == "5m"
                   and view["rules"]["errors"]["instances"], "The threshold should be 0.05, for 5m, and catch the failing copy."),
             ["grafana set alert_rule errors threshold.value=0.05 for=5m"], ["grafana set alert_rule errors name=value ..."]),
        task("wait", "Let it fire", "Wait six minutes and confirm only billing-2 alerts.",
             _graf(lambda graf, view: _alerting(view, "errors") == {"billing-2:8080"}, "billing-2 should be Alerting."),
             ["prom wait 6"], ["prom wait 6"]),
    ],
    ask=("A rule compares a 0 to 1 ratio with 5. What happens?", "It never fires", ["It always fires", "It errors", "It fires at 5 percent"],
         "No value can exceed it."),
)

A1 = L(
    "grafana-rate-window-too-short", "Grafana", "advanced", "Empty because the window is too small",
    "Find a rate window shorter than two scrapes and replace it with the built-in rate interval.",
    simple="rate needs at least two samples. With a scrape every 30 seconds, a 30 second window often holds only one.",
    analogy="You cannot measure speed from a single photograph.",
    why="Panels that are empty or full of gaps get ignored, including on the day they matter.",
    words=["scrape interval | time between samples", "range window | the time rate looks back", "$__rate_interval | a safe window Grafana works out",
           "gap | a stretch with no value"],
    diagram="flowchart LR\n  s[\"samples every 30s\"] --> w30[\"[30s]: one sample\"] --> none\n  s --> wri[\"[$__rate_interval]\"] --> value",
    parts=["window | how much is read | no result", "datasource interval | tells Grafana the spacing | the automatic value is wrong",
           "rate | needs two points | nothing to compare"],
    failures=["Empty rate panel | compare window with scrape interval | use $__rate_interval", "Works zoomed out only | window tied to zoom | set a minimum",
              "Too smooth | window very long | shorten it"],
    real="Set the datasource scrape interval correctly; the automatic window depends on it.",
    **_on("delivery-graf-board"),
    steps=[
        _get("dashboard", "billing", "Read panel 4", "Note the window in brackets.", "[30s]."),
        step("source", "Check the scrape spacing", "What does the datasource declare?", "grafana get datasource prom-main",
             r"grafana\s+get\s+datasource\s+prom-main", how="timeInterval 30s."),
        task("window", "Use a safe window", "Replace [30s] with the built-in rate interval.",
             _graf(lambda graf, view: "$__rate_interval" in _panel(graf, 4)["expr"] and _shown(view, 4)["series"] == 2,
                   "Panel 4 should show both copies."),
             ["grafana replace dashboard billing '[30s]' '[$__rate_interval]'"], ["Quote both texts."]),
    ],
    ask=("Scrapes are every 60 seconds. Which window is too short for rate?", "1 minute", ["5 minutes", "10 minutes", "15 minutes"],
         "It cannot be relied on to hold two samples."),
)

A2 = L(
    "grafana-alert-message-says-no-value", "Grafana", "advanced", "An alert that does not say what broke",
    "Fix an alert message that refers to a label the series does not have.",
    simple="Alert messages can include labels of the failing series. A label that does not exist shows as <no value>.",
    analogy="A delivery note with the address line blank.",
    why="Whoever is woken should know which thing is broken without opening five pages.",
    words=["annotation | human text on an alert", "template | text with blanks filled in", "label | what identifies the series",
           "runbook | written steps for this alert"],
    diagram="flowchart LR\n  series[\"labels: instance\"] --> tpl[\"{{ $labels.instance }}\"] --> msg[\"High errors on billing-2\"]",
    parts=["labels | identify the source | nothing to insert", "template | builds the message | <no value>", "annotation | carries help | responders guess"],
    failures=["<no value> in messages | list the series labels | use one that exists", "Label gone | the query aggregated it away | keep it in sum by",
              "Message too vague | only the rule name | add value and link"],
    real="Include what is wrong, where, how bad and a link to the runbook.",
    **_on("delivery-graf-message"),
    steps=[
        _get("alert_rule", "errors", "Read the rule", "Which label does the summary use?", "$labels.host."),
        step("labels", "See the labels that exist", "Run the grouped query.",
             "prom query 'sum by (instance) (rate(http_requests_total{job=\"billing\",code=\"500\"}[5m]))'", r"prom\s+query\s+.*instance",
             how="The label is instance."),
        task("message", "Fix the message", "Use the instance label in the summary.",
             _graf(lambda graf, view: any("billing-2:8080" in i["annotations"]["summary"] and "<no value>" not in i["annotations"]["summary"]
                                          for i in view["rules"]["errors"]["instances"]), "The summary still does not name the failing copy."),
             ["grafana replace alert_rule errors labels.host labels.instance"], ["Replace labels.host with labels.instance."]),
    ],
    ask=("The query is sum(...) with no by clause. Can the message use $labels.instance?", "No, that label has been aggregated away",
         ["Yes always", "Only for critical alerts", "Only in email"], "Keep labels you want to mention."),
)

P1 = L(
    "grafana-average-hides-the-broken-copy", "Grafana", "production", "Green while one copy is failing",
    "An overall error ratio sits just under the limit: alert per copy instead.",
    simple="Adding all copies together lets healthy, busy ones dilute a broken one.",
    analogy="A class average looks fine while one pupil is failing every subject.",
    why="One in two users can be hitting errors while the alert stays green.",
    words=["aggregation | combining series", "dilution | a large healthy share hides a small bad one", "by (instance) | keep copies apart",
           "blast radius | how many users are affected"],
    diagram="flowchart LR\n  a[\"billing-1: 0.2%\"] --> sum[\"overall 4.9%\"] --> green\n  b[\"billing-2: 12%\"] --> sum\n  b --> per[\"per copy: Alerting\"]",
    parts=["grouping | sets what can alert | faults averaged out", "threshold | the limit | near misses hide", "pending period | filters blips | noise"],
    failures=["Users complain, alert green | split by instance | alert per copy", "Too many alerts per copy | hundreds of copies | group notifications",
              "Low traffic copy flaps | tiny denominators | require a minimum rate"],
    real="Keep an overall service alert and a per-copy one: they answer different questions.",
    **_on("delivery-graf-average"),
    steps=[
        _get("alert_rule", "errors", "Read the rule", "How is the ratio grouped?", "Not at all."),
        step("split", "Split the ratio by copy", "Look behind the average.",
             "prom query 'sum by (instance) (rate(http_requests_total{job=\"billing\",code=\"500\"}[5m])) / sum by (instance) (rate(http_requests_total{job=\"billing\"}[5m]))'",
             r"prom\s+query\s+.*by.*instance", how="One copy is at 12 percent."),
        task("group", "Alert per copy", "Make both sums in the rule keep the instance label.",
             _graf(lambda graf, view: _rule(graf, "errors")["expr"].count("by (instance)") == 2 and view["rules"]["errors"]["instances"]
                   and float(_rule(graf, "errors")["threshold"]["value"]) == 0.05, "Both sums need by (instance); keep the threshold."),
             ["grafana replace alert_rule errors 'sum(rate(' 'sum by (instance) (rate('"], ["Replace sum(rate( with sum by (instance) (rate(."]),
        task("wait", "Let it fire", "After six minutes it should alert for billing-2 only.",
             _graf(lambda graf, view: _alerting(view, "errors") == {"billing-2:8080"}, "billing-2 should be Alerting."),
             ["prom wait 6"], ["prom wait 6"]),
    ],
    ask=("Why did the overall ratio stay below 5 percent?", "The busier healthy copy diluted the failing one",
         ["Grafana rounds down", "Errors are not counted", "The window was too long"], "Averages hide outliers."),
)

P2 = L(
    "grafana-alert-points-the-wrong-way", "Grafana", "production", "Firing on the healthy disk",
    "A free-space alert uses the wrong comparison: it pages for the roomy disk and ignores the full one.",
    simple="Free space is bad when it is low, so the rule must fire below the line, not above it.",
    analogy="A fuel warning that lights up when the tank is full.",
    why="People learn to ignore an alert that fires on healthy systems, and the real problem goes unseen.",
    words=["free ratio | free space divided by size", "gt | greater than", "lt | less than", "false positive | an alert with nothing wrong"],
    diagram="flowchart LR\n  d1[\"db-1: 20% free\"] --> q{\"< 25%?\"} -->|yes| fire\n  d2[\"db-2: 60% free\"] --> q2{\"< 25%?\"} -->|no| quiet",
    parts=["measure | free or used | the line means the opposite", "comparison | which side fires | healthy hosts page", "threshold | the line | too late or noisy"],
    failures=["Fires on healthy hosts | is the measure free or used | match the comparison", "Silent while full | same cause | test with a known full host",
              "Ignored alert | too many false ones | fix or delete it"],
    real="Review every alert that fired and needed no action; it is a bug in the rule.",
    **_on("delivery-graf-disk"),
    steps=[
        _get("alert_rule", "disk", "Read the rule", "Free ratio compared how?", "gt 0.25."),
        step("free", "Read the real values", "Which disk is filling?",
             "prom query 'node_filesystem_avail_bytes{mountpoint=\"/var\"} / node_filesystem_size_bytes{mountpoint=\"/var\"}'",
             r"prom\s+query\s+.*node_filesystem", how="db-1 0.2, db-2 0.6."),
        task("flip", "Point it the right way", "Fire when the free ratio is below 0.25.",
             _graf(lambda graf, view: _rule(graf, "disk")["threshold"]["type"] == "lt"
                   and float(_rule(graf, "disk")["threshold"]["value"]) == 0.25 and _alerting(view, "disk") == {"db-1:9100"},
                   "Only db-1 should be Alerting, with type lt."),
             ["grafana set alert_rule disk threshold.type=lt"], ["threshold.type is gt or lt."]),
        _get("alert_rule", "disk", "Confirm", "Read the saved rule.", "type lt.", sid="confirm"),
    ],
    ask=("For a free-space ratio, which comparison warns correctly?", "Less than", ["Greater than", "Equal to", "Not equal to"],
         "Low free space is the problem."),
)

LESSONS: tuple = (B1, B2, I1, I2, A1, A2, P1, P2)
ANSWER_ONLY: tuple = ()
