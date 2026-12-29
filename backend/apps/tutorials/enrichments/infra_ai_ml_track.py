"""AI/ML track: production depth beyond the lesson walkthroughs."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-aiml-evaluate-classifier": Entry(
        explain="""Most classifiers output a score, not a yes or no. The **threshold** that turns the score into a decision is chosen by you, and precision and recall are properties of the model at that threshold.

#### The four outcomes
True positive, false positive, false negative, true negative. **Precision** = TP / (TP + FP). **Recall** = TP / (TP + FN). **F1** is their harmonic mean, useful for ranking but blind to the fact that the two errors rarely cost the same.

#### Choosing the threshold
Put a cost on each error. If a missed disk failure costs far more than an unnecessary replacement, accept lower precision. Sweep thresholds on validation data, plot precision against recall, and pick the operating point with the owner of the consequences. Alarm capacity also binds: if the team can check ten alarms a day, the threshold must respect that.

#### Trusting the number
A recall measured on 4 positives moves by 25 points when one case changes. Report counts beside percentages. Precision depends on how common the positive class is, so a figure measured on a balanced sample will overstate precision in a fleet where failures are rare. Break results down by disk model, site or customer group, since an average can hide a segment where the model does not work.

#### Over time
Labels arrive late: a disk predicted healthy only proves you wrong when it fails. Define the prediction window (for example "fails within 14 days") before counting anything.""",
        diagram="""score 0 ----------------|-------------------------- 1
                    threshold
 predicted negative  |  predicted positive
   TN and FN         |     TP and FP
 move left: recall up, false alarms up
 move right: precision usually up, misses up""",
        example="""**The same model on a real fleet.** On a test set with equal numbers of failed and healthy disks it catches 90 percent of failures and wrongly flags 5 percent of healthy ones. In production 1 percent of 10,000 disks fail.

Illustrative output (not captured from a live system):

```bash
$ python3 -c 'tp=0.90*100; fp=0.05*9900; print(tp, fp, round(tp/(tp+fp),2))'
90.0 495.0 0.15
```

Recall is still 90 percent, but precision is 0.15: about five and a half false alarms for each real one. On the balanced test set it looked like 0.95. Nothing about the model changed, only the proportion of positives. The operations team must now decide whether 585 checks to find 90 failures is worthwhile. Options are a higher threshold, a cheap second check (read SMART data again) before replacing, or restricting the model to disk models where it performs better.""",
        commands="""head -3 predictions.csv                                   # confirm column order before counting
awk -F, 'NR>1{c[$2","$3]++} END{for(k in c) print k, c[k]}' predictions.csv   # counts per (actual,predicted)
awk -F, 'NR>1 && $2==1 && $3==0' predictions.csv          # the misses: read them individually
pip install scikit-learn                                  # then use classification_report and confusion_matrix
python3 -c 'from sklearn.metrics import confusion_matrix as c; print(c([1,1,0,0],[1,0,1,0]))'   # rows actual, columns predicted
git log --oneline -3 -- metrics.txt                       # how the reported numbers changed""",
        failures=(
            ("Precision in production is far below the test figure", "Compare the positive rate in the test set and in production", "Evaluate on data with the production class balance"),
            ("Recall changes wildly between evaluations", "Count how many positive cases the figure rests on", "Collect more positives and report a confidence range with counts"),
            ("Alarms are ignored by the operations team", "Compare daily alarm volume with checking capacity", "Raise the threshold or rank alarms and act on the top ones"),
            ("A new disk model is rarely caught", "Break recall down by disk model", "Add its data to training and monitor that segment separately"),
        ),
        real="The metrics file is an artefact of the training pipeline, stored in the model registry with the threshold and the data version. CI fails a release that does not meet the agreed precision and recall. In service, predictions are logged with the model version, then joined weeks later with ticket data or SMART failures to compute live figures, which appear on the same Grafana dashboard as alarm volume. The hardware team owns the threshold decision, because they pay for both the unnecessary swap and the surprise outage.",
        quiz=(
            ("Recall stays at 90 percent but failures become rarer. What happens to precision?", "It falls", ("It rises", "It stays the same", "It becomes recall"), "False positives now outnumber true positives by more."),
            ("Who should set the decision threshold?", "The people who bear the cost of both kinds of error, with the data", ("The library default", "Whoever trained the model, alone", "The load balancer"), "It is a business trade-off."),
            ("What should accompany a recall percentage?", "The number of positive cases it is based on", ("The file size of the model", "The CPU temperature", "The author's name only"), "Small samples make percentages unstable."),
        ),
    ),
    "track-aiml-detect-data-drift": Entry(
        explain="""Drift is a change between the data a model learned from and the data it now sees. It comes in different kinds, with different evidence.

- **Data (covariate) drift:** the inputs change, for example customers become older on average.
- **Label (prior) drift:** the proportion of positives changes.
- **Concept drift:** the relationship changes, so the same input now means something else. Input monitoring may not show it; only outcomes do.

#### Measuring
Comparing means misses changes in spread or shape. Common measures compare distributions: the **Population Stability Index** over binned values, the Kolmogorov-Smirnov statistic for numeric features, and category frequencies (including new, unseen categories) for discrete ones. A common rule of thumb treats PSI under 0.1 as stable and above 0.25 as a large shift, but these are conventions to calibrate on your own data.

With large volumes, statistical tests flag tiny, harmless differences as significant, so judge the size of the change as well. Choose windows that respect seasonality: compare Monday with Mondays.

#### Acting
1. Check data quality first: units, nulls, defaults, a changed upstream schema.
2. Ask what happened in the world.
3. Measure whether performance actually suffered.
4. Then retrain, recalibrate the threshold, or do nothing and record why.

Automatic retraining on corrupted data teaches the model the corruption, so keep the validation and release gate in front of it.""",
        diagram="""training baseline (per feature histogram)
            |
live window -+-> compare (PSI / KS / categories) -> above limit?
                                                      | yes
              pipeline bug? -> fix pipeline           |
              real change?  -> check performance -> retrain -> gate""",
        example="""**A unit change that looks like drift.** A `disk_temp` feature averaged 36 and now averages 97 for one data centre. A model retrained on this would learn nonsense.

Illustrative output (not captured from a live system):

```bash
$ awk -F, 'NR>1{s[$1]+=$2; n[$1]++} END{for(k in s) printf "%s %.1f %d\\n", k, s[k]/n[k], n[k]}' temps.csv | sort
dc1 36.2 4000
dc2 97.1 3800
```

Only one site moved, and 97 is what 36 Celsius reads in Fahrenheit (36 x 9/5 + 32 = 96.8). The collector at dc2 was upgraded and changed units. Fix the collector, discard or convert the affected window, and add a range check so ingestion rejects impossible values. No retraining is needed. Had all sites shifted gradually during summer, the reading would be real, and the next step would be to check precision and recall on recent labelled cases.""",
        commands="""wc -l train_age.txt live_age.txt                        # is the live window big enough to judge
sort -n live_age.txt | awk '{a[NR]=$1} END{print "min="a[1], "median="a[int((NR+1)/2)], "max="a[NR]}'
awk '{s+=$1; q+=$1*$1} END{m=s/NR; printf "mean=%.1f sd=%.1f\\n", m, sqrt(q/NR-m*m)}' live_age.txt
grep -c -E '^(0|-1|)$' live_age.txt                     # suspicious default or empty values
cut -d, -f3 live.csv | sort | uniq -c | sort -nr        # category frequencies, including new ones
git log --since='2 days ago' --oneline -- pipelines/    # upstream changes near the shift""",
        failures=(
            ("A sharp jump in one feature overnight", "Compare units, nulls and schema with the previous day", "Repair the upstream pipeline and quarantine the bad window"),
            ("Drift alerts fire every weekend", "Compare with the same weekday in the baseline", "Use a seasonal baseline or a longer window"),
            ("Inputs look stable but accuracy falls", "Measure outcomes on recently labelled cases", "Treat it as concept drift and retrain with recent labels"),
            ("Retraining made the model worse", "Inspect the data window used for the retrain", "Validate data and require the release gate before promotion"),
        ),
        real="A scheduled job in the orchestrator computes per-feature statistics from the prediction log, exports them to Prometheus and alerts the model owner, not the infrastructure on-call, unless the pipeline itself failed. Baselines are stored with each model version in the registry so the comparison always matches what is serving. Data producers are the other half: schema checks or data contracts in their CI stop a renamed or rescaled column before it reaches the model. Incidents end with a new validation rule.",
        quiz=(
            ("Inputs are unchanged but their meaning has changed. What is this?", "Concept drift", ("Data drift", "A unit test failure", "Overfitting at training"), "Only outcomes reveal it."),
            ("One site's temperature reads about 97 instead of 36. Most likely cause?", "A change of units in collection", ("The model needs retraining", "The GPU is overheating", "The threshold is too low"), "96.8 F equals 36 C."),
            ("Why not retrain automatically on any drift alert?", "The new data may be broken and would be learned", ("Retraining is impossible", "Alerts delete the data", "Models cannot be updated"), "Check data quality and keep a gate."),
        ),
    ),
    "track-aiml-serving-latency-slo": Entry(
        explain="""A service level objective names a measure, a target and a window, for example "95 percent of successful requests answer within 300 ms, over 30 days". The **error budget** is what the target allows you to miss.

#### Measure it properly
Percentiles cannot be averaged across servers: the mean of two p95 values is not the fleet's p95. Collect **histograms** and compute the percentile from the combined buckets, as Prometheus `histogram_quantile` does. Measure where the user is (the gateway) as well as in the server, or queueing in front of the model stays invisible. Count errors and timeouts separately: a fast failure improves latency figures while the service gets worse.

#### Where latency comes from
Queueing, preprocessing, inference and postprocessing. Near saturation, queue time rises sharply, so a service at 90 percent capacity can be fine on average and terrible at the tail. **Batching** raises throughput by waiting briefly for more requests; the wait limit is a latency budget you are spending. Cold starts appear after scale-out, because models take time to load, so scale on queue depth early and keep a minimum replica count.

#### Alerting
Page on the **burn rate** of the error budget over a long and a short window together. That catches fast outages quickly and slow leaks eventually, without paging on one bad minute.""",
        diagram="""client -> gateway [measure here] -> queue -> batcher -> model on GPU
                                       ^ wait        ^ max wait
   latency = network + queue + preprocessing + inference + postprocessing
   SLO check: good requests / all requests over the window -> burn rate -> page""",
        example="""**The error budget in numbers.** The target is 99 percent of requests successful over 30 days, and traffic is 3 million requests a month. The budget is 30,000 failed requests.

Illustrative output (not captured from a live system):

```bash
$ python3 -c 'n=3_000_000; budget=n*0.01; rate=0.05; print(int(budget), round(rate/0.01,1), round(30/(rate/0.01),1))'
30000 5.0 6.0
```

A 5 percent error rate burns the budget at 5 times the sustainable rate, so it would be gone in 6 days. That deserves a page during the day, not a ticket for next sprint. A 20 percent rate would exhaust it in a day and a half: page at once and roll back. When the budget is spent, the agreed policy applies, typically pausing risky releases until reliability recovers. That agreement has to exist before the incident.""",
        commands="""grep -o 'latency_ms=[0-9]*' serving.log | cut -d= -f2 | sort -n | awk '{a[NR]=$1} END{i=int(NR*0.95); if (i<NR*0.95) i++; print a[i]}'   # nearest-rank p95
grep -c 'status=5' serving.log                          # server errors
curl -s localhost:8000/metrics | grep -E '_bucket|queue'   # latency histogram and queue depth, if exported
curl -sG prometheus:9090/api/v1/query --data-urlencode 'query=histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))'
kubectl get hpa; kubectl get pods -o wide               # did it scale, and are new pods Ready
hey -z 2m -c 50 http://model.example.com/health         # load test; use your predict endpoint and payload""",
        failures=(
            ("Server latency looks fine but users report slowness", "Compare gateway timings with server timings", "Measure at the edge and reduce queueing in front of the server"),
            ("Latency spikes right after each scale-out", "Correlate spikes with pod start and model load times", "Keep warm minimum replicas and mark pods ready only after the model loads"),
            ("p95 rises sharply at peak with low error rate", "Queue depth and concurrency against capacity", "Add replicas before saturation and bound the queue"),
            ("Dashboard p95 disagrees with the logs", "Check whether percentiles are averaged across instances", "Aggregate histogram buckets and then compute the percentile"),
        ),
        real="The SLO is agreed with the product owner and stored as alert rules in Git. Prometheus or a managed monitoring service computes burn rates, Alertmanager pages the model service's on-call, and the runbook starts with the last deployment, because a new model version is a release like any other: Argo Rollouts or a canary in KServe can compare its latency and errors and abort automatically. Capacity comes from load tests in CI, and GPU metrics explain whether the limit is compute, memory or something before the GPU.",
        quiz=(
            ("Why not average the p95 of several servers?", "The average of percentiles is not the percentile of all requests", ("Servers cannot report p95", "p95 is always zero", "Averages need a GPU"), "Combine histograms first."),
            ("A 99 percent success SLO sees 5 percent errors. What is the burn rate?", "5 times", ("0.5 times", "95 times", "1 times"), "The budget is 1 percent."),
            ("Why can fast errors make latency look better?", "Quick failures pull the latency figures down", ("Errors are slower than successes", "Failed requests use more GPU", "Percentiles exclude all errors by law"), "Track error rate beside latency."),
        ),
    ),
    "track-aiml-release-gate": Entry(
        explain="""A release gate is a written, automated decision rule between "trained" and "serving". Its value is that it was agreed before anyone had a candidate they wanted to ship.

#### What a useful gate checks
- **Quality** on a fixed evaluation set, against absolute floors and against the live model.
- **Important segments**, so an average cannot hide a regression for one group.
- **Operational limits:** latency, memory, model size.
- **Contract:** same input schema and output format, or a coordinated change.
- **Provenance:** training data version, code commit, artefact checksum, licence.

Allow for noise. With a few hundred positives, a difference of one point may be chance; set tolerances from how much the metric varies between runs.

#### Offline is not enough
After the gate, expose the model gradually. **Shadow** mode sends a copy of traffic and compares outputs without acting on them. A **canary** serves a small share and watches errors, latency and business measures. **Blue/green** switches all traffic with the old version still running.

#### Rollback
Know the trigger, the command and who may run it, and keep the previous artefact and its serving configuration. If the new model changed downstream data, rolling back the model does not undo those decisions, so plan how to identify them by model version.""",
        diagram="""candidate -> checksum -> gate (quality, segments, latency, schema)
                             | fail -> reject, record reason
                             v pass
                  approval -> shadow -> canary 5% -> 100%
                                          | breach -> rollback to previous version""",
        example="""**Passing offline, failing in canary.** v3 passes every offline rule. In a 5 percent canary its p95 latency is 410 ms against a 300 ms limit, because the model is larger than the old one and the evaluation never measured it under load.

Illustrative output (not captured from a live system):

```bash
$ cat canary.txt
version=v2 requests=19000 errors=0.2% p95_ms=240
version=v3 requests=1000 errors=0.2% p95_ms=410
$ cat /srv/models/active
v2
```

Stop the canary and record why. Then improve the gate: add a load test with production request sizes so latency is checked before traffic is involved. The accuracy gain is not lost; the team can quantise the model or add capacity and submit it again as v4. Confirm from the request log that traffic is back on v2, not only from the pointer file, since a running server may have the old pointer cached in memory.""",
        commands="""sha256sum -c model.sha256                             # the file deployed is the file that was tested
diff v1/metrics.txt v2/metrics.txt                    # what moved, metric by metric
git log --oneline -3 -- gate.txt                      # the rule was not edited to let this pass
kubectl get inferenceservice <name> -o yaml | grep -E 'storageUri|canaryTrafficPercent'   # KServe: what serves
kubectl rollout status deployment/model-server        # rollout finished or stuck
kubectl rollout undo deployment/model-server          # return to the previous revision
grep -o 'model_version=[^ ]*' serving.log | sort | uniq -c   # which versions answered real requests""",
        failures=(
            ("A gate is edited in the same change as the model", "Review the history of the gate file", "Require separate approval for changes to the gate"),
            ("Canary breaches latency although offline tests passed", "Compare load test conditions with production request sizes", "Add a realistic load test to the gate"),
            ("Deployed file differs from the evaluated one", "Verify the checksum of the served artefact", "Deploy by checksum or immutable version from the registry"),
            ("Rollback leaves bad decisions in downstream systems", "Query records written under the faulty model version", "Log model version with every decision and reprocess the affected ones"),
        ),
        real="The gate is a CI stage that reads metrics from the registry and writes the decision, checksum and approver back to it. The change record links to that entry. GitOps deploys only versions marked approved, using a service identity that people cannot use to push by hand. Canary analysis reads Prometheus, and an automatic abort covers errors and latency while business metrics are reviewed by the owner. Auditors ask who approved which model on what evidence, and this chain answers without anyone's memory.",
        quiz=(
            ("Why agree the gate before training the candidate?", "So the rule is not bent to fit a result someone wants", ("So training runs faster", "So rollback is unnecessary", "So the model is smaller"), "Rules set afterwards follow the outcome."),
            ("What does shadow mode do?", "Runs the candidate on copied traffic without using its answers", ("Serves every user with the candidate", "Trains the model on live data", "Deletes the old version"), "It reveals behaviour with no user impact."),
            ("What ties evaluation evidence to the deployed model?", "A checksum or immutable version", ("The file name alone", "The date of the meeting", "The GPU model"), "Names can be reused for different files."),
        ),
    ),
}
