"""More Data science lessons, on service telemetry."""
from __future__ import annotations

from .rest_delivery_kit import L, SQLITE, after, defined, every, rows, sqlite, step, task

_DB = (("delivery-telemetry", "delivery-telemetry"),)
_Q = sqlite


def _seen(check, fragment: str, name: str):
    return after(check, (SQLITE + fragment, name))


RATES = L(
    "data-science-rates-not-counts", "Data science", "beginner", "Compare rates, not counts",
    "The service with the most errors is not the least reliable one.",
    simple="A rate divides a count by how many chances there were. It makes big and small groups comparable.",
    analogy="More accidents on the motorway than on your drive, but it carries far more cars.",
    why="Ranking by raw counts sends people to fix the wrong thing.",
    words=["count | how many", "rate | count divided by total", "denominator | the total you divide by"],
    diagram="flowchart LR\n  c[\"errors\"] --> r[\"errors / requests\"]\n  t[\"requests\"] --> r --> v[\"view error_rate\"]",
    parts=["numerator | the events | nothing to measure", "denominator | the exposure | busy looks bad", "view | one definition | two different rates"],
    failures=["Rate is 0 | integer division | multiply by 100.0 first", "Rates above 100% | wrong denominator | check what each row counts", "Small group swings wildly | few samples | show the count too"],
    real="Publish the count next to the rate so readers can judge its weight.",
    steps=[
        step("counts", "Count the errors", "Total errors per service.", _Q("SELECT service, SUM(errors) AS errors FROM daily GROUP BY service"), SQLITE + r"SUM\(errors\)",
             how="search has far more."),
        step("totals", "Add the denominator", "Total requests and errors.", _Q("SELECT service, SUM(requests) AS requests, SUM(errors) AS errors FROM daily GROUP BY service"),
             SQLITE + r"SUM\(requests\)", how="search also has far more traffic."),
        task("rate", "Publish the rate", "Create view error_rate(service, pct): errors as a percentage of requests, to one decimal.",
             every(rows("SELECT service, pct FROM error_rate ORDER BY service", [("billing", 5.0), ("search", 1.0)], "error_rate should say billing 5.0 and search 1.0."),
                   defined("error_rate", r"daily", why="error_rate must be calculated from the daily table.")),
             [_Q("CREATE VIEW error_rate AS SELECT service, ROUND(100.0 * SUM(errors) / SUM(requests), 1) AS pct FROM daily GROUP BY service")],
             ["ROUND(100.0 * SUM(errors) / SUM(requests), 1)"]),
        task("worst", "Name the least reliable", "Create table worst(service) with the service that has the highest rate.",
             _seen(rows("SELECT service FROM worst", [("billing",)], "worst should hold the one service with the highest rate."), "error_rate", "a query of error_rate"),
             [_Q("CREATE TABLE worst AS SELECT service FROM error_rate ORDER BY pct DESC LIMIT 1")], ["ORDER BY pct DESC LIMIT 1"]),
    ],
    ask=("Service A: 10 errors in 100. Service B: 50 in 10000. Which fails more often?", "A", ["B", "Equal", "Cannot tell"], "10% against 0.5%."),
    consoles=_DB,
)

MEDIAN = L(
    "data-science-median-and-mean", "Data science", "beginner", "Median or mean?",
    "One slow request drags the average far from the typical experience.",
    simple="The mean adds everything and divides. The median is the middle value, so a single extreme barely moves it.",
    analogy="One millionaire in a cafe raises the average wealth, not the typical one.",
    why="Latency is skewed; the mean can describe nobody.",
    words=["mean | sum over count", "median | the middle value", "skew | a long tail on one side"],
    diagram="flowchart LR\n  d[\"20 21 22 23 900\"] --> mean[\"mean 197\"]\n  d --> median[\"median 22\"]",
    parts=["ordering | finds the middle | no median", "mean | sensitive to the tail | tail hidden in neither", "max | shows the extreme | surprises"],
    failures=["Mean far above median | a long tail | look at the max", "Median ignores an outage | it is robust by design | report a high percentile too", "Even count | two middle values | average them"],
    real="Report median and a high percentile together.",
    steps=[
        step("mean", "The averages", "Mean and max per service.", _Q("SELECT service, COUNT(*), AVG(ms), MAX(ms) FROM timings GROUP BY service"), SQLITE + r"AVG\(ms\)",
             how="search averages almost the same as billing."),
        step("sorted", "Look at the values", "Sort the search timings.", _Q("SELECT ms FROM timings WHERE service = 'search' ORDER BY ms"), SQLITE + "ORDER BY ms",
             how="Typically about 22 ms, once 900."),
        task("median", "Publish the medians", "Create view medians(service, median).",
             every(rows("SELECT service, median FROM medians ORDER BY service", [("billing", 200), ("search", 22)], "medians should say billing 200 and search 22."),
                   defined("medians", r"timings", why="medians must be calculated from timings.")),
             [_Q("CREATE VIEW medians AS SELECT service, AVG(ms) AS median FROM (SELECT service, ms, ROW_NUMBER() OVER (PARTITION BY service ORDER BY ms) AS r, "
                 "COUNT(*) OVER (PARTITION BY service) AS n FROM timings) WHERE r IN ((n + 1) / 2, (n + 2) / 2) GROUP BY service")],
             ["Number the rows per service and keep the middle one or two."]),
        step("read", "Read them", "Compare with the means.", _Q("SELECT * FROM medians"), SQLITE + r"FROM medians", how="search 22, billing 200."),
    ],
    ask=("Values 1, 2, 3, 4, 500. What is the median?", "3", ["102", "500", "2"], "The middle of the sorted list."),
    consoles=_DB,
)

HISTOGRAM = L(
    "data-science-histogram-buckets", "Data science", "intermediate", "See the shape with buckets",
    "Group timings into bands and find two populations.",
    simple="A histogram counts values that fall in each range, showing the shape that one number hides.",
    analogy="Sorting parcels onto small, medium and large shelves.",
    why="Two peaks mean two behaviours, which need two explanations.",
    words=["bucket | a value range", "distribution | how values spread", "bimodal | two peaks"],
    diagram="flowchart LR\n  v[\"timings\"] --> c[\"CASE ranges\"] --> g[\"GROUP BY bucket\"] --> h[\"histogram\"]",
    parts=["range | where the data lies | arbitrary buckets", "CASE | assigns a band | raw values only", "counts | the shape | guesses from a mean"],
    failures=["Everything in one bucket | boundaries too wide | use the range", "Counts do not add up | a gap between bounds | use ELSE", "Shape changes with bounds | few samples | say how many"],
    real="Monitoring systems store latency as buckets for exactly this reason.",
    steps=[
        step("range", "Find the range", "Smallest and largest timing.", _Q("SELECT MIN(ms), MAX(ms), COUNT(*) FROM timings"), SQLITE + r"MIN\(ms\)", how="20 to 900, ten values."),
        task("hist", "Build the histogram", "Create hist(bucket, n): fast below 50 ms, ok below 500, slow otherwise.",
             _seen(rows("SELECT bucket, n FROM hist ORDER BY bucket", [("fast", 4), ("ok", 5), ("slow", 1)], "hist should count fast 4, ok 5, slow 1."), "timings", "a query of timings"),
             [_Q("CREATE TABLE hist AS SELECT CASE WHEN ms < 50 THEN 'fast' WHEN ms < 500 THEN 'ok' ELSE 'slow' END AS bucket, COUNT(*) AS n FROM timings GROUP BY bucket")],
             ["CASE WHEN ms < 50 THEN 'fast' ..."]),
        step("read", "Read the shape", "Largest band first.", _Q("SELECT * FROM hist ORDER BY n DESC"), SQLITE + r"FROM hist ORDER BY n", how="ok, fast, slow."),
        step("share", "As shares", "Percent of requests per band.", _Q("SELECT bucket, 100.0 * n / SUM(n) OVER () AS pct FROM hist"), SQLITE + r"OVER \(\)", how="The three add to 100."),
    ],
    ask=("A histogram with two separate peaks suggests?", "Two different kinds of behaviour", ["A broken database", "Too few buckets", "A perfect service"],
         "Split the data and explain each."),
    consoles=_DB,
)

JOINING = L(
    "data-science-join-two-sources", "Data science", "intermediate", "Join sources without losing data",
    "Add team names to the numbers, and catch the service that has no owner.",
    simple="Data from two places is matched on a shared key. A left join keeps records that have no match, so you can see them.",
    analogy="Matching receipts to a bank statement and circling the unmatched.",
    why="An inner join silently removes exactly the unregistered things.",
    words=["key | the shared column", "coverage | how much matched", "COALESCE | a stand-in for NULL"],
    diagram="flowchart LR\n  d[\"daily\"] -->|LEFT JOIN| o[\"owners\"] --> r[\"report\"]\n  o -.->|missing| u[\"unowned\"]",
    parts=["join key | matches records | wrong pairs", "left join | keeps all facts | silent loss", "placeholder | makes gaps visible | blank cells ignored"],
    failures=["Totals shrank after a join | unmatched rows dropped | use LEFT JOIN", "Totals grew | duplicate keys on the other side | make the key unique", "Keys do not match | spelling or case | normalise both"],
    real="Always compare the total before and after a join.",
    steps=[
        step("owners", "Read the owners", "Who owns what?", _Q("SELECT * FROM owners"), SQLITE + "FROM owners", how="Only search is registered."),
        step("inner", "An inner join", "Errors with team.", _Q("SELECT d.service, o.team, SUM(d.errors) FROM daily d JOIN owners o ON o.service = d.service GROUP BY d.service"),
             SQLITE + "JOIN owners", how="billing has vanished."),
        task("report", "Keep every service", "Create view service_report(service, team, errors), with unowned where there is no team.",
             every(rows("SELECT service, team, errors FROM service_report ORDER BY service", [("billing", "unowned", 50), ("search", "discovery", 132)],
                        "service_report needs both services, billing marked unowned."),
                   defined("service_report", r"left\s+join", why="service_report should keep unmatched services with a LEFT JOIN.")),
             [_Q("CREATE VIEW service_report AS SELECT d.service, COALESCE(o.team, 'unowned') AS team, SUM(d.errors) AS errors FROM daily d "
                 "LEFT JOIN owners o ON o.service = d.service GROUP BY d.service")], ["COALESCE(o.team, 'unowned')"]),
        task("fix", "Fix the source", "billing belongs to payments. Register it.",
             rows("SELECT team FROM owners WHERE service = 'billing'", [("payments",)], "owners has no payments entry for billing."),
             [_Q("INSERT INTO owners (service, team) VALUES ('billing','payments')")], ["INSERT INTO owners"]),
    ],
    ask=("After a join the error total drops. First suspect?", "Rows with no match were removed", ["SUM is wrong", "The disk is full", "Too many indexes"],
         "Count unmatched keys."),
    consoles=_DB,
)

BASELINE = L(
    "data-science-baseline-anomaly", "Data science", "advanced", "Flag anomalies against a baseline",
    "Learn normal traffic from earlier days and flag what is far from it.",
    simple="A baseline describes normal from past data. A value is unusual when it is far from its own group's baseline.",
    analogy="A fever is measured against your normal temperature.",
    why="One fixed threshold is too high for small services and too low for large ones.",
    words=["baseline | normal behaviour", "anomaly | far from normal", "training window | the days used to learn"],
    diagram="flowchart LR\n  past[\"days 1-8\"] --> b[\"baseline per service\"] --> cmp{\"> 3 x baseline?\"} --> a[\"anomalies\"]",
    parts=["window | defines normal | the spike becomes normal", "per group | fair comparison | small services never flagged", "rule | decides | eyeballing"],
    failures=["Nothing flagged | the spike is in the baseline | exclude recent days", "Everything flagged | threshold too low | raise it", "New service flagged | no history | require a minimum"],
    real="Weekly seasonality needs a baseline per weekday.",
    steps=[
        step("raw", "Look at the series", "search by day.", _Q("SELECT * FROM daily WHERE service = 'search' ORDER BY day"), SQLITE + "ORDER BY day", how="Day 9 stands out."),
        task("base", "Learn normal", "Create view baseline(service, mean_requests) from days 1 to 8 only.",
             every(rows("SELECT service, mean_requests FROM baseline ORDER BY service", [("billing", 100), ("search", 1000)], "baseline should be billing 100 and search 1000."),
                   defined("baseline", r"daily", r"day", why="baseline must average the earlier days of daily.")),
             [_Q("CREATE VIEW baseline AS SELECT service, AVG(requests) AS mean_requests FROM daily WHERE day <= 8 GROUP BY service")], ["WHERE day <= 8"]),
        task("flag", "Flag the spikes", "Create anomalies(service, day) for days above three times that service's baseline.",
             _seen(rows("SELECT service, day FROM anomalies", [("search", 9)], "anomalies should hold the single unusual day."), "JOIN baseline", "a join with the baseline"),
             [_Q("CREATE TABLE anomalies AS SELECT d.service, d.day FROM daily d JOIN baseline b ON b.service = d.service WHERE d.requests > 3 * b.mean_requests")],
             ["JOIN baseline and compare with 3 * mean_requests."]),
        step("rate", "Is it an incident?", "Check the error rate that day.", _Q("SELECT 1.0 * errors / requests FROM daily WHERE service = 'search' AND day = 9"),
             SQLITE + "day = 9", how="Still 1%: unusual traffic, healthy service."),
    ],
    ask=("Why exclude recent days from the baseline?", "The anomaly would raise its own threshold", ["To run faster", "SQL cannot average them", "They are always wrong"],
         "Learn from the past, judge the present."),
    consoles=_DB,
)

SPLIT = L(
    "data-science-split-by-time", "Data science", "advanced", "Split training and test data by time",
    "Hold back the latest days so the test resembles the future.",
    simple="A model is trained on one part of the data and judged on a part it never saw. For time series, the unseen part is the later one.",
    analogy="Revising from old exam papers and sitting this year's.",
    why="A random split lets the model peek at the future and look better than it is.",
    words=["training set | used to learn", "test set | used to judge", "leakage | test information in training"],
    diagram="flowchart LR\n  d1[\"days 1-7: train\"] --> m[\"model\"] --> d2[\"days 8-10: test\"]",
    parts=["cut date | separates them | mixed periods", "train table | what it learns | nothing to fit", "test table | honest score | flattering score"],
    failures=["Score drops in production | leakage | split by time", "Test too small | cut too late | hold back more", "Counts do not add up | rows lost at the boundary | use <= and >"],
    real="Fit scaling and averages on the training rows only.",
    steps=[
        step("span", "How much data?", "First day, last day and rows.", _Q("SELECT MIN(day), MAX(day), COUNT(*) FROM daily"), SQLITE + r"MIN\(day\)", how="Days 1 to 10, 20 rows."),
        task("train", "Training rows", "Create train with days 1 to 7.",
             rows("SELECT COUNT(*), MAX(day) FROM train", [(14, 7)], "train should hold 14 rows ending at day 7."),
             [_Q("CREATE TABLE train AS SELECT * FROM daily WHERE day <= 7")], ["WHERE day <= 7"]),
        task("test", "Test rows", "Create test with the remaining days.",
             rows("SELECT COUNT(*), MIN(day) FROM test", [(6, 8)], "test should hold 6 rows starting at day 8."),
             [_Q("CREATE TABLE test AS SELECT * FROM daily WHERE day > 7")], ["WHERE day > 7"]),
        step("leak", "Check for overlap", "No row may be in both.", _Q("SELECT COUNT(*) FROM train t JOIN test s ON s.service = t.service AND s.day = t.day"),
             SQLITE + "JOIN test", how="0."),
    ],
    ask=("For forecasting, which split is honest?", "Train on the past, test on later data", ["Random rows", "Test on the training set", "Train on the newest only"],
         "That is how the model will be used."),
    consoles=_DB,
)

PRECISION = L(
    "data-science-precision-and-recall", "Data science", "production", "Accuracy is not enough",
    "Score an alerting model and decide whether it may ship.",
    simple="Precision asks how many alarms were right. Recall asks how many real problems were caught.",
    analogy="A smoke alarm: false alarms against missed fires.",
    why="A model can be accurate and still miss half of what matters.",
    words=["true positive | caught", "false negative | missed", "precision | right among flagged", "recall | caught among real"],
    diagram="flowchart LR\n  p[\"predictions\"] --> m[\"confusion matrix\"] --> pr[\"precision\"]\n  m --> re[\"recall\"] --> gate{\"recall >= 0.8?\"}",
    parts=["matrix | the four outcomes | one blurred number", "recall | cost of misses | silent failures", "release rule | decides in advance | moving the goalposts"],
    failures=["High accuracy, useless model | rare positives | read recall", "Precision 1.0 | it almost never alarms | check recall", "Integer division gives 0 | both sides integers | multiply by 1.0"],
    real="Choose the threshold from the cost of each kind of mistake.",
    steps=[
        step("matrix", "The four outcomes", "Count actual against predicted.", _Q("SELECT actual, predicted, COUNT(*) FROM scores GROUP BY actual, predicted"),
             SQLITE + "GROUP BY actual", how="Three problems were missed."),
        step("accuracy", "Accuracy", "Share of correct answers.", _Q("SELECT AVG(actual = predicted) FROM scores"), SQLITE + r"AVG\(actual", how="About 0.67."),
        task("metrics", "Compute both", "Create metrics(precision, recall) for the positive class.",
             _seen(rows("SELECT precision, recall FROM metrics", [(0.75, 0.5)], "metrics should hold precision and recall of the positives."), "FROM scores", "a query of scores"),
             [_Q("CREATE TABLE metrics AS SELECT 1.0 * SUM(actual = 1 AND predicted = 1) / SUM(predicted = 1) AS precision, "
                 "1.0 * SUM(actual = 1 AND predicted = 1) / SUM(actual = 1) AS recall FROM scores")], ["SUM of a condition counts the rows."]),
        task("verdict", "Apply the gate", "The release needs recall of at least 0.8. Create verdict(decision) holding ship or hold.",
             _seen(rows("SELECT decision FROM verdict", [("hold",)], "Compare the recall with 0.8 and record the decision."), "FROM metrics", "a query of metrics"),
             [_Q("CREATE TABLE verdict AS SELECT CASE WHEN recall >= 0.8 THEN 'ship' ELSE 'hold' END AS decision FROM metrics")], ["CASE on recall FROM metrics"]),
    ],
    ask=("Missed outages are very costly. Which number matters most?", "Recall", ["Accuracy", "Precision", "Row count"], "It measures what was caught."),
    consoles=_DB,
)

DRIFT = L(
    "data-science-population-drift", "Data science", "production", "Has the population moved?",
    "Compare the mix of live traffic with the training data.",
    simple="A model learnt one mix of cases. If live traffic has a different mix, its quality can change without any code change.",
    analogy="A shop stocked for winter when summer arrives.",
    why="Drift is silent: nothing crashes.",
    words=["share | part of the total", "drift | the mix changed", "monitoring | compare regularly"],
    diagram="flowchart LR\n  tr[\"training mix\"] --> d{\"difference > 20 points?\"}\n  lv[\"live mix\"] --> d --> r[\"review and retrain\"]",
    parts=["reference mix | what was learnt | nothing to compare", "live mix | what arrives | blind", "threshold | when to act | endless debate"],
    failures=["Alert every day | threshold too small | allow normal variation", "No alert, poor quality | a feature not monitored | add it", "Shares exceed 100 | not partitioned by source | partition the total"],
    real="Store the training mix with the model version.",
    steps=[
        step("raw", "Read the counts", "Users per region and source.", _Q("SELECT * FROM sessions"), SQLITE + "FROM sessions", how="Totals differ, so compare shares."),
        task("shares", "Turn counts into shares", "Create view shares(source, region, share) in percent within each source.",
             rows("SELECT source, region, ROUND(share) FROM shares ORDER BY source, region",
                  [("live", "amer", 15), ("live", "apac", 40), ("live", "emea", 45), ("train", "amer", 40), ("train", "apac", 10), ("train", "emea", 50)],
                  "shares should give each region's percentage within its source."),
             [_Q("CREATE VIEW shares AS SELECT source, region, 100.0 * users / SUM(users) OVER (PARTITION BY source) AS share FROM sessions")],
             ["SUM(users) OVER (PARTITION BY source)"]),
        task("drift", "List what moved", "Create drift(region): regions whose share moved more than 20 points.",
             _seen(rows("SELECT region FROM drift ORDER BY region", [("amer",), ("apac",)], "drift should hold the regions that moved over 20 points."),
                   "JOIN shares", "a comparison of the shares"),
             [_Q("CREATE TABLE drift AS SELECT l.region FROM shares l JOIN shares t ON t.region = l.region AND t.source = 'train' "
                 "WHERE l.source = 'live' AND ABS(l.share - t.share) > 20")], ["Join shares to itself, live against train."]),
        step("read", "Report", "Read the result.", _Q("SELECT * FROM drift"), SQLITE + "FROM drift", how="amer and apac."),
    ],
    ask=("What should drift lead to first?", "Checking quality on recent labelled data", ["Deleting the model", "Ignoring it", "Raising the threshold"],
         "Drift is a warning, not a verdict."),
    consoles=_DB,
)

LESSONS = (RATES, MEDIAN, HISTOGRAM, JOINING, BASELINE, SPLIT, PRECISION, DRIFT)
ANSWER_ONLY = (
    ("data-science-rates-not-counts", "worst", [_Q("CREATE TABLE worst AS SELECT 'billing' AS service")]),
    ("data-science-histogram-buckets", "hist", [_Q("CREATE TABLE hist (bucket TEXT, n INTEGER); INSERT INTO hist VALUES ('fast',4),('ok',5),('slow',1)")]),
    ("data-science-baseline-anomaly", "flag", [_Q("CREATE TABLE anomalies AS SELECT 'search' AS service, 9 AS day")]),
    ("data-science-precision-and-recall", "metrics", [_Q("CREATE TABLE metrics AS SELECT 0.75 AS precision, 0.5 AS recall")]),
    ("data-science-precision-and-recall", "verdict", [_Q("CREATE TABLE verdict AS SELECT 'hold' AS decision")]),
)
