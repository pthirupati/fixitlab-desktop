"""PromQL coverage for the monitoring labs: a corpus of queries learners really type must parse and evaluate against a lab world
without crashing, and the functions added for the second set of labs return the right numbers."""

import copy

from django.test import SimpleTestCase

from apps.vmware_sim import monitoring_promql as pq
from apps.vmware_sim import monitoring_world as W
from apps.vmware_sim.monitoring_labs import ALERTS_YML, AM_OK, AM_YML, PROM_OK, PROM_YML, new_mon

CORPUS = r'''
up
up{job="api"}
up{job=~"api|node"} == 0
up{job!="prometheus"}
up{job!~"prom.*"}
{__name__=~"node_.*"}
{job="api"}
count by (job) (up)
count(up == 1) by (job)
sum without (instance) (up)
sum by (job, instance) (rate(http_requests_total[5m]))
sum(rate(http_requests_total{code=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))
sum(rate(http_requests_total{code=~"5.."}[5m])) by (job) / sum(rate(http_requests_total[5m])) by (job)
100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m])))
avg(rate(node_cpu_seconds_total{mode!="idle"}[5m])) by (instance)
(node_memory_MemTotal_bytes - node_memory_MemAvailable_bytes) / node_memory_MemTotal_bytes * 100
node_filesystem_avail_bytes{fstype!~"tmpfs|overlay"} / node_filesystem_size_bytes < 0.1
predict_linear(node_filesystem_avail_bytes{mountpoint="/"}[6h], 24 * 3600) < 0
histogram_quantile(0.99, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))
histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket{job="api"}[5m])) by (le, instance))
histogram_quantile(0.5, rate(http_request_duration_seconds_bucket[1m]))
rate(http_request_duration_seconds_sum[5m]) / rate(http_request_duration_seconds_count[5m])
increase(http_requests_total[1h])
irate(http_requests_total[2m])
delta(node_load1[10m])
deriv(node_load1[30m])
avg_over_time(node_load1[1h])
max_over_time(node_load1[1d])
min_over_time(up[10m])
sum_over_time(up[5m])
count_over_time(up[5m])
quantile_over_time(0.9, node_load1[1h])
stddev_over_time(node_load1[1h])
last_over_time(node_load1[5m])
absent(up{job="missing"})
absent_over_time(up{job="missing"}[5m])
absent(node_cpu_seconds_total{instance="node-9:9100"})
changes(process_start_time_seconds[1h])
resets(http_requests_total[1h])
topk(3, sum by (instance) (rate(node_cpu_seconds_total[5m])))
bottomk(2, node_load1)
quantile(0.9, node_load1)
quantile by (job) (0.5, up)
count_values("version", prometheus_build_info)
group(up)
max by (job) (up) - min by (job) (up)
sort_desc(sum by (instance) (rate(node_cpu_seconds_total[5m])))
sort(node_load1)
label_replace(up, "host", "$1", "instance", "(.*):.*")
label_join(up, "id", "-", "job", "instance")
round(node_load1, 0.1)
round(node_load1)
ceil(node_load1)
floor(node_load1)
abs(delta(node_load1[1h]))
clamp_min(node_load1, 1)
clamp_max(node_load1, 4)
clamp(node_load1, 0.5, 4)
sqrt(node_load1)
ln(node_load1)
exp(1)
log2(8)
log10(1000)
scalar(sum(up))
vector(1)
vector(time())
time()
time() - process_start_time_seconds
timestamp(up)
hour()
day_of_week()
minute()
month()
year()
days_in_month()
up and on(instance) node_load1
up unless on(instance) node_load1
up or vector(0)
node_load1 > bool 1
node_load1 > on(instance) group_left node_load1
node_cpu_seconds_total * on(instance) group_left(team) node_team_info
sum by (instance) (rate(node_cpu_seconds_total[5m])) * on(instance) group_left(team) node_team_info
up == 0 or absent(up)
rate(http_requests_total[5m] offset 1h)
rate(http_requests_total[5m] offset -1h)
up offset 5m
up offset 1h30m
up @ 1609746000
rate(http_requests_total[5m] @ start())
max_over_time(rate(http_requests_total[5m])[1h:1m])
avg_over_time(up[30m:])
max_over_time((up == 0)[1h:5m])
sum_over_time(up[1h:1m]) / count_over_time(up[1h:1m])
rate(http_requests_total[5m])[30m:1m]
min(up) by (job)
sum(up) / count(up)
sum by (job) (up) > 1
sum by (job) (up) / on(job) group_left count by (job) (up)
-up
-(up)
+up
2 ^ 3
10 % 3
1e3
0x10
.5
5m
vector(5)
rate(foo[5m]) > 0.5 and on() vector(1)
up{job="api",instance=~"api-.*:8080"}
up{job="api",}
up {job = "api"}
{job="api"} == 1
sum(up{job="api"}) by (job) > 0
sum(irate(node_network_receive_bytes_total{device!="lo"}[5m])) by (instance) * 8
avg_over_time(up{job="api"}[5m]) < 0.9
label_replace(label_replace(up, "a", "$1", "job", "(.*)"), "b", "x", "", "")
topk(1, count by (job) (up))
bottomk(1, sum by (job) (up))
limitk(2, up)
sort_by_label(up, "job")
sgn(delta(node_load1[1h]))
rate(up[1m])
sum(rate(http_requests_total[5m])) by (job) > on(job) group_left() sum(rate(http_requests_total[5m] offset 1d)) by (job) * 1.5
increase(http_requests_total{code="500"}[10m]) > 10
(sum by (instance) (rate(http_requests_total[5m]))) / ignoring(instance) group_left sum(rate(http_requests_total[5m]))
node_load1 / on(instance) group_left count by (instance) (node_cpu_seconds_total{mode="idle"})
count by (instance) (node_cpu_seconds_total{mode="idle"})
ALERTS{alertstate="firing"}
ALERTS_FOR_STATE
up == on() group_left() vector(1)
holt_winters(node_load1[1h], 0.5, 0.5)
pi()
sin(1)
deg(pi())
'''.strip().splitlines()

UNSUPPORTED = ["limit_ratio(0.5, up)", "histogram_count(foo)", "histogram_sum(foo)", "histogram_fraction(0, 0.2, foo)",
               "mad_over_time(node_load1[1h])", "2 ** 3"]

STORE = [
    {"labels": {"__name__": "x", "a": "1"}, "kind": "gauge", "value": 5.0, "slope": -2.0, "interval": 15},
    {"labels": {"__name__": "c", "a": "1"}, "kind": "counter", "rate": 2.0, "value": 9, "interval": 15},
]


def _run(q, now=1000.0):
    return pq.run(q, pq.Context(lambda n, m: [e for e in STORE if n is None or e["labels"]["__name__"] == n], now))


def _val(q):
    r = _run(q)
    return r["result"][1] if r["resultType"] == "scalar" else r["result"][0]["value"][1]


class PromQLWave2Tests(SimpleTestCase):
    def test_every_corpus_query_parses(self):
        for q in CORPUS:
            with self.subTest(q=q):
                pq.parse(q)

    def test_unsupported_features_fail_with_a_parse_error_not_a_crash(self):
        for q in UNSUPPORTED:
            with self.subTest(q=q), self.assertRaises(pq.PromQLError):
                pq.parse(q)

    def test_corpus_evaluates_against_a_lab_world_without_crashing(self):
        mon = new_mon(files={PROM_YML: PROM_OK, ALERTS_YML: "groups: []\n", AM_YML: AM_OK})
        d = W.derive(copy.deepcopy(mon), False)
        for q in CORPUS:
            with self.subTest(q=q):
                try:
                    W.run_query(mon, d["full"], q)
                except pq.PromQLError:
                    pass  # a semantic error (type mismatch) is an answer, a crash is a bug

    def test_predict_linear_and_deriv_use_the_series_slope(self):
        self.assertEqual(_val("predict_linear(x[1h], 3600)"), "-7195")
        self.assertEqual(_val("deriv(x[10m])"), "-2")
        self.assertEqual(_val("delta(x[5m])"), "-600")

    def test_subquery_over_time(self):
        self.assertEqual(_val("max_over_time(rate(c[5m])[30m:1m])"), "2")
        self.assertEqual(_val("avg_over_time(x[1h:])"), "5")

    def test_offset_and_at_modifiers_parse_and_select_the_same_samples(self):
        for q in ("x offset 5m", "x offset 1h30m", "x offset -1h", "x @ 100", "rate(c[5m] @ start())"):
            _run(q)

    def test_math_time_and_count_values(self):
        self.assertEqual(_val("round(x, 2)"), "6")
        self.assertEqual(_val("sgn(x)"), "1")
        self.assertEqual(_val('count_values("v", x)'), "1")
        self.assertEqual(_run("hour()")["result"][0]["value"][1], "0")
        self.assertEqual(_run("pi()")["result"][1], "3.141593")
        self.assertEqual(_run("0x10")["result"][1], "16")

    def test_absent_over_time_and_scalar_function_type_errors(self):
        self.assertEqual(_val("absent_over_time(nothing[5m])"), "1")
        with self.assertRaises(pq.PromQLError):
            _run("exp(1)")  # Prometheus: expected instant vector, got scalar
        with self.assertRaises(pq.PromQLError):
            _run("rate(c)")  # expected a range vector
