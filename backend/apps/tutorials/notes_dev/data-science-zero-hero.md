@@ 1 NumPy arrays and vectorization
== why
A NumPy array holds values of one type in contiguous memory, so arithmetic on the whole array runs in compiled code. Writing operations on arrays instead of Python loops is shorter and far faster.

```mermaid
flowchart LR
  a["shape (3, 4)"] --> op["a * b"]
  b["shape (4,) broadcast across rows"] --> op --> r["shape (3, 4)"]
```
== concepts
- **shape and ndim** — `shape` gives the length of each axis and `ndim` the number of axes; most array errors come from a shape that is not what you assumed.
- **dtype** — Every element shares one data type, such as `int64` or `float32`, which fixes memory use and how arithmetic rounds or overflows.
- **Broadcasting** — Shapes are aligned from the right, and two dimensions are compatible when they are equal or one of them is 1.
- **Boolean indexing** — `latency[latency > 50]` selects the elements where a condition holds and returns a copy, unlike a basic slice.
== example
```bash
$ python3 -c '
import numpy as np
latency = np.array([[12, 15, 11], [80, 95, 70]])
print(latency.shape, latency.dtype)
print(latency.mean(axis=1))
print(latency - latency.mean(axis=0))'
(2, 3) int64
[12.66666667 81.66666667]
[[-34.  -40.  -29.5]
 [ 34.   40.   29.5]]
```

`axis=1` averages across columns, giving one value per row.
== fail
**1. `ValueError: operands could not be broadcast together`.**

Shapes are incompatible. Compare them from the last dimension backwards.

**2. Integer results lose the fraction.**

The array is integer and you assigned into it. Use a float dtype.

**3. Changing a slice changes the original.**

Basic slices are views. Use `.copy()`.
== real
Vectorised code is the difference between a report that takes seconds and one that takes an hour.
== quiz
? mean(axis=1) on a 2x3 array returns how many values?
+ 2
- 3
- 6
- 1
= One per row.
? A basic slice of an array is?
+ A view sharing memory
- Always a copy
- A list
- Read only
= Writes affect the original.

@@ 2 Pandas dataframes and joins
== why
Real data is tables with names and mixed types. pandas provides them, with joins and grouping like SQL.

```mermaid
flowchart LR
  o["orders"] --> m{"merge on customer_id"}
  c["customers"] --> m --> g["groupby region"] --> s["sum"]
```
== concepts
- **Series and DataFrame** — A Series is one labelled column and a DataFrame is a set of columns sharing an index. Operations align on those labels.
- **Join types** — `inner` keeps matching keys only, `left` and `right` keep one side, and `outer` keeps everything, filling the gaps with missing values.
- **groupby** — Splits rows by key, applies a calculation to each group and combines the results. Missing keys are dropped unless `dropna=False`.
- **Selection with loc and iloc** — `loc` selects by label or boolean mask and `iloc` by integer position.
== example
```bash
$ cat join.py
import pandas as pd
o = pd.DataFrame({"customer_id": [1, 1, 2, 9], "amount": [10, 20, 5, 7]})
c = pd.DataFrame({"customer_id": [1, 2], "region": ["north", "south"]})
m = o.merge(c, on="customer_id", how="left", validate="many_to_one")
print(m.groupby("region", dropna=False)["amount"].sum())
$ python3 join.py
region
north    30
south     5
NaN       7
Name: amount, dtype: int64
```

The unmatched customer stays visible because of `how="left"` and `dropna=False`. With the defaults that 7 would vanish.
== fail
**1. Rows multiply after a merge.**

Duplicate keys on both sides. Use `validate=`.

**2. A change that does not stick, with `SettingWithCopyWarning` (pandas 2) or `ChainedAssignmentError` (pandas 3).**

Chained indexing. Use `df.loc[mask, "col"] = value`.

**3. Numbers concatenate as text.**

The column is strings. Convert with `pd.to_numeric`.
== real
Check row counts and totals before and after every join.
== quiz
? Which join keeps all orders?
+ how="left" with orders on the left
- inner
- how="right"
- cross only
= Left keeps every left row.
? What does validate="many_to_one" do?
+ Raises if the right keys are not unique
- Speeds up the join
- Drops unmatched rows
- Sorts the result
= It catches accidental duplication.

@@ 3 Matplotlib and visualization
== why
A plot shows shape, outliers and trends that summary numbers hide. Choose by question: line for change over time, bar for comparing categories, histogram for distribution, scatter for relationship.

```mermaid
flowchart LR
  q{"question"} --> t["over time: line"]
  q --> c["compare: bar"]
  q --> d["spread: histogram / box"]
  q --> r["relation: scatter"]
```
== concepts
- **Figure and Axes** — A Figure is the whole image and each Axes is one plot inside it; calling methods on an explicit `ax` avoids drawing on the wrong one.
- **Histogram bins** — The number of bins changes the story: too few hide structure and too many show noise, so try several.
- **Logarithmic scale** — A log axis shows ratios and keeps both small and very large values readable. Say so in the label, and note that zero cannot be plotted on it.
- **Colour and accessibility** — Do not rely on colour alone to separate series; vary markers or line styles and label directly where possible.
== example
```bash
$ cat plot.py
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
latency = [20, 22, 21, 25, 24, 180, 23]
fig, ax = plt.subplots()
ax.plot(range(1, 8), latency, marker="o")
ax.set_xlabel("day"); ax.set_ylabel("p95 latency (ms)")
ax.set_title("Checkout latency")
ax.set_ylim(bottom=0)
fig.savefig("latency.png", dpi=150)
$ python3 plot.py
```

The file shows one spike on day 6 that the mean (45 ms) would blur.
== fail
**1. A blank image.**

`show()` was called before `savefig`, or a different figure was saved.

**2. No display on a server.**

Use the Agg backend.

**3. A bar chart exaggerates a difference.**

The axis does not start at zero.
== real
Label units and the time range, so the chart can be read without you.
== quiz
? Best chart for a distribution?
+ Histogram
- Pie
- Line over time
- A single number
= It shows how values spread.
? Why start bar charts at zero?
+ Bar length represents the value
- Matplotlib requires it
- To save ink
- It hides outliers
= A cut axis distorts ratios.

@@ 4 Scikit-learn pipelines
== why
A model needs the same preparation at training and prediction time. A pipeline chains the steps and fits them only on training data, which prevents information leaking from the test set.

```mermaid
flowchart LR
  train --> fit["fit: scaler learns mean, model learns weights"]
  test --> tr["transform with training statistics"] --> pred["predict"]
  fit --> tr
```
== concepts
- **Estimators and transformers** — Estimators learn with `fit`; transformers also offer `transform`, and predictors offer `predict`.
- **ColumnTransformer** — Applies different preparation to different columns, such as scaling numbers and one-hot encoding categories, inside one pipeline.
- **Cross-validation** — Passing the whole pipeline to `cross_val_score` refits the preprocessing inside each fold, so the held-out part stays unseen.
- **Stratified split** — `stratify=y` keeps the class proportions similar in the training and test sets.
== example
```bash
$ cat model.py
from sklearn.datasets import load_breast_cancer
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression

X, y = load_breast_cancer(return_X_y=True)
Xtr, Xte, ytr, yte = train_test_split(X, y, random_state=0, stratify=y)
m = make_pipeline(StandardScaler(), LogisticRegression())
m.fit(Xtr, ytr)
print(round(m.score(Xte, yte), 2))
$ python3 model.py
```

It prints an accuracy above 0.9 on this well-behaved example dataset.
== fail
**1. `ConvergenceWarning`.**

Unscaled features or too few iterations.

**2. Great test score, poor in production.**

Preprocessing was fitted on all data, or a feature contains the answer.

**3. `NotFittedError`.**

Predict was called before fit.
== real
Save the whole pipeline, not just the model, so production applies identical steps.
== quiz
? Where should the scaler learn its statistics?
+ On the training data only
- On all data
- On the test data
- It needs none
= Otherwise test information leaks.
? Why persist the whole pipeline?
+ Production then prepares data the same way
- It is smaller
- Models cannot be saved alone
- To retrain automatically
= The preparation is part of the model.

@@ 5 Feature engineering
== why
Models learn from the columns you give them. Turning raw data into informative, available-at-prediction-time features often matters more than the choice of algorithm.

```mermaid
flowchart LR
  raw["timestamp, user, amount"] --> f1["hour, weekday"]
  raw --> f2["orders in previous 30 days"]
  raw --> f3["amount vs user's usual"]
  f1 & f2 & f3 --> model
```
== concepts
- **One-hot encoding** — Turns a category into one column per value, so a model does not read an artificial order into arbitrary codes.
- **Cyclical features** — Hour 23 and hour 0 are neighbours; encoding time of day as sine and cosine preserves that.
- **Target leakage** — A column that is derived from the outcome, or filled in after it, makes validation scores look far better than real performance.
- **Training and serving skew** — Computing a feature one way in the notebook and another way in production degrades predictions without raising any error.
== example
```bash
$ cat feat.py
import pandas as pd
d = pd.DataFrame({"user": ["a","a","a"], "ts": pd.to_datetime(["2026-03-01","2026-03-03","2026-03-09"]), "amount": [10, 12, 90]})
d = d.sort_values(["user","ts"])
d["weekday"] = d.ts.dt.day_name()
d["prior_mean"] = d.groupby("user")["amount"].transform(lambda s: s.shift().expanding().mean())
print(d[["weekday","amount","prior_mean"]].to_string(index=False))
$ python3 feat.py
  weekday  amount  prior_mean
   Sunday      10         NaN
  Tuesday      12        10.0
   Monday      90        11.0
```

`shift()` uses only earlier rows. Without it each row would include itself, which is leakage.
== fail
**1. A feature uses future information.**

Ask what was known at prediction time.

**2. Unknown category in production.**

Use an encoder set to ignore or group unknowns.

**3. Missing values crash training.**

Decide deliberately how to fill them, inside the pipeline.
== real
Document each feature's definition so training and serving compute it identically.
== quiz
? Why shift() before the expanding mean?
+ So a row only sees earlier values
- To sort the data
- To remove duplicates
- It speeds up pandas
= It prevents leakage.
? A feature is only known after the event you predict. Use it?
+ No
- Yes, it is accurate
- Only in training
- Only for large data
= It will not exist when predicting.

@@ 6 Model evaluation and bias
== why
Accuracy misleads when one class is rare. Precision asks how many flagged cases were right; recall asks how many real cases were found. Check the results per group too, because an average can hide a group that is served badly.

```mermaid
flowchart LR
  pred["predictions"] --> cm["confusion matrix"] --> p["precision = TP/(TP+FP)"]
  cm --> r["recall = TP/(TP+FN)"]
  pred --> grp["same metrics per group"]
```
== concepts
- **Confusion matrix** — Counts true positives, false positives, false negatives and true negatives, from which most classification metrics are derived.
- **F1 score** — The harmonic mean of precision and recall, which is low when either one is low.
- **Decision threshold** — Lowering it usually finds more real cases at the price of more false alarms; choose it on validation data, not on the test set.
- **Overfitting** — A model that memorises training noise scores well there and poorly on new data.
== example
```bash
$ python3 -c '
from sklearn.metrics import accuracy_score, precision_score, recall_score
y    = [0]*95 + [1]*5
pred = [0]*100
print(accuracy_score(y, pred), recall_score(y, pred), precision_score(y, pred, zero_division=0))'
0.95 0.0 0.0
```

A model that never flags anything is 95% accurate and useless.
== fail
**1. Test score much lower than training.**

Overfitting. Simplify or get more data.

**2. Scores vary a lot between splits.**

Small data. Use cross-validation.

**3. One group has far more false positives.**

Investigate data and threshold, and involve the people affected.
== real
Choose the threshold from the cost of each kind of error, not the default 0.5.
== quiz
? 95% negatives, model always says negative. Recall of positives?
+ 0
- 0.95
- 1
- 0.5
= It finds none of them.
? What does precision measure?
+ The share of flagged items that were correct
- The share of real cases found
- Training speed
- Data size
= It is about false alarms.

@@ 7 Experiment tracking
== why
After twenty runs nobody remembers which settings produced the good one. Record parameters, data version, code commit and metrics for every run.

```mermaid
flowchart LR
  run["training run"] --> log["params, metrics, data hash, commit, model file"] --> store[("tracking server")] --> cmp["compare and pick"]
```
== concepts
- **Run and experiment** — A run is one execution with its parameters, metrics and files; an experiment groups related runs for comparison.
- **Artifacts** — Files such as the model, plots and feature lists are stored with the run that produced them.
- **Model registry** — Gives a chosen model a name and numbered versions, so deployment refers to a specific version instead of a file path.
- **Environment capture** — Library versions affect results and whether a saved model loads at all, so record them next to the code commit.
== example
```bash
$ cat track.py
import mlflow
mlflow.set_experiment("churn")
with mlflow.start_run():
    mlflow.log_param("C", 0.5)
    mlflow.log_param("data_version", "2026-03-01")
    mlflow.log_metric("recall", 0.81)
$ pip install mlflow && python3 track.py
$ mlflow ui --port 5000
```

The values here are examples; in a real run they come from your training code. The UI lists runs and lets you sort by metric.
== fail
**1. The best model cannot be rebuilt.**

Data or code version was not recorded.

**2. Different results from identical code.**

Unset random seeds or changed data.

**3. Runs are recorded on one laptop.**

Use a shared tracking server.
== real
The record answers the auditor's question "what was this model trained on?".
== quiz
? Which is needed to reproduce a run?
+ Code commit, data version and parameters
- Only the accuracy
- The laptop's name
- The chart colours
= All inputs must be known.
? Why set random_state?
+ So splits and results are repeatable
- To improve accuracy
- To use the GPU
- To hide data
= Randomness is controlled.

@@ 8 Productionizing notebooks
== why
Notebooks are good for exploring and poor for running unattended: cells run out of order and state lingers. Move logic into functions and modules with tests, and run it from a script or scheduler.

```mermaid
flowchart LR
  nb["notebook exploration"] --> mod["functions in a package"] --> test["tests"] --> job["scheduled job or API"] --> mon["monitor inputs and outputs"]
```
== concepts
- **Entry point** — A script or function with explicit inputs and outputs that a scheduler can call without anyone opening an editor.
- **Input validation** — Checking columns, types, ranges and row counts at the start stops bad data before it becomes a confident wrong answer.
- **Safe reruns** — A job that overwrites its own output partition can be retried after a failure without duplicating results.
- **Batch and online serving** — Batch scoring writes predictions on a schedule; an online service answers per request and adds latency and availability requirements.
== example
```bash
$ jupyter nbconvert --to script analysis.ipynb
$ jupyter nbconvert --to notebook --execute analysis.ipynb --output checked.ipynb
```

The first makes a starting script to clean up; the second runs every cell top to bottom and fails if one errors, a quick test that the notebook does not depend on hidden state.
== fail
**1. Works for the author only.**

Cells run out of order. Restart and run all.

**2. Paths like /Users/name/data.csv.**

Make inputs parameters.

**3. The job succeeds with empty input.**

Validate row counts and fail loudly.
== real
Also watch for drift: inputs whose distribution moves away from training make predictions less reliable.
== quiz
? Why can a notebook give results that cannot be repeated?
+ Cells may have run in a different order
- Python is random
- Charts change data
- Files expire
= Hidden state.
? What is data drift?
+ Production inputs changing compared with training data
- Disk corruption
- A slow network
- A Git conflict
= The model meets data unlike what it learned.

@@ 9 Data governance
== why
Data has owners, permitted uses and legal limits. Governance records what exists, who may see it, how long it is kept and how personal data is protected.

```mermaid
flowchart LR
  src --> cls["classify: public, internal, personal"] --> acc["access by role"] --> mask["mask or pseudonymise"] --> use --> del["delete at retention end"]
```
== concepts
- **Data catalogue** — A searchable list of datasets with their meaning, owner and sensitivity.
- **Lineage** — The record of where data came from and which transformations and reports depend on it.
- **Data minimisation** — Collect and keep only what the stated purpose needs, which also limits the damage a leak can do.
- **Retention** — Each dataset has a period after which it is deleted or properly anonymised, including derived copies.
== example
```bash
$ python3 -c '
import hmac, hashlib
key = b"kept-in-a-secret-store"
print(hmac.new(key, b"dana@example.com", hashlib.sha256).hexdigest()[:16])'
```

A keyed hash lets you join records without the address. It is pseudonymisation, not anonymisation: whoever holds the key can link it back, so the data stays personal data.
== fail
**1. Production personal data copied to a laptop.**

Provide masked samples.

**2. Nobody knows where a field came from.**

Keep lineage.

**3. A deletion request cannot be met.**

Copies are untracked.
== real
A short data catalogue with owner and sensitivity per table is more useful than a long policy nobody reads.
== quiz
? Why a keyed hash and not a plain one?
+ Plain hashes of known values can be guessed
- It is shorter
- It anonymises fully
- Python requires it
= An attacker can hash candidate emails.
? Is pseudonymised data still personal data under GDPR?
+ Yes
- No
- Only outside the EU
- Only if printed
= It can be linked back with extra information.

@@ 10 Enterprise analytics platforms
== why
A company needs one trusted number for revenue, not five. Platforms move raw data into a warehouse or lakehouse, transform it in tested steps and serve it to dashboards and models.

```mermaid
flowchart LR
  apps["source systems"] --> ing["ingest"] --> raw["raw layer"] --> clean["cleaned"] --> marts["business tables"] --> bi["dashboards and ML"]
```
== concepts
- **Warehouse, lake and lakehouse** — A warehouse holds modelled tables, a lake holds raw files cheaply, and a lakehouse adds table features such as transactions on top of lake storage.
- **ELT** — Data is loaded in raw form and transformed inside the platform, where the transformations are versioned and tested.
- **Facts and dimensions** — Fact tables record events such as orders; dimension tables describe the customers, products and dates used to slice them.
- **Partitioning** — Storing a table in parts, commonly by date, lets a query that filters on that column skip the rest.
== example
A transformation is SQL plus a test:

```bash
$ cat daily_revenue.sql
SELECT order_date, SUM(amount_cents) AS revenue_cents
FROM orders WHERE status = 'paid' GROUP BY order_date;
$ sqlite3 wh.db "SELECT COUNT(*) FROM orders WHERE amount_cents IS NULL OR amount_cents < 0;"
0
```

Tools such as dbt run models and tests like this in dependency order.
== fail
**1. Two dashboards disagree.**

Each defines the metric itself. Define it once.

**2. A source change breaks reports silently.**

No contract or tests at ingestion.

**3. Query costs run away.**

Full scans. Partition and select only needed columns.
== real
Every important table has an owner, a freshness target and an alert when it is missed.
== quiz
? Where should a metric definition live?
+ In one shared, tested model
- In each dashboard
- In emails
- In a screenshot
= One source of truth.
? Why keep a raw layer?
+ Transformations can be rerun from the original data
- To show users
- It is smaller
- To avoid tests
= Fixes can be replayed.
