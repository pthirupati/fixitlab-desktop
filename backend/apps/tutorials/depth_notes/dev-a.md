@@ ansible-automation-zero-hero-m01-inventory-and-ad-hoc-commands
== concepts
### How it works: from command to module result
For each selected host Ansible works out the connection variables, wraps the module and its arguments into a small Python program, copies it to a temporary directory on the target (under `~/.ansible/tmp` by default), runs it with the target's Python interpreter, reads the JSON it prints and removes the files. The `raw` module skips all of that and sends a plain SSH command, which is why it works on a host that has no Python yet.

Turning on pipelining (`pipelining = True` under `[ssh_connection]` in `ansible.cfg`) feeds the module to Python over the open SSH session instead of copying files, which saves round trips. With privilege escalation it needs `requiretty` to be disabled in the target's sudoers.
== walkthrough
### A second example: preview a pattern before running it
Before anything that restarts or removes, ask Ansible who the pattern selects. `--list-hosts` resolves the pattern and connects to nothing.

Illustrative output (not captured from a live system):

```bash
$ ansible 'prod:!db' -i inventory.ini --list-hosts
  hosts (2):
    web-01
    web-02
```

Then test reach with `ansible prod -i inventory.ini -m ansible.builtin.ping`. This is not an ICMP ping: a `pong` proves SSH login and a usable Python. A host that answers ICMP but fails here has a login or interpreter problem. If the error says Python was not found, install it once with `-m ansible.builtin.raw`, or point `ansible_python_interpreter` at the correct path.

@@ ansible-automation-zero-hero-m02-playbooks-tasks-and-handlers
== concepts
### How it works: the order inside one play
Ansible runs a play in fixed stages: `pre_tasks`, then roles, then `tasks`, then `post_tasks`. Notified handlers are flushed at the end of `pre_tasks`, again after roles and tasks, and again after `post_tasks`. Templating happens on the control node, separately for each host, so the target only receives finished arguments.

A handler can also carry `listen: restart web stack`. Every handler listening on that topic runs when a task notifies it, which lets a task trigger a group of actions without naming each one.
== walkthrough
### Worked decision: where to validate a configuration
`validate:` runs a command against the new file before it is moved into place; `%s` stands for the temporary file. That suits a complete file such as sudoers (`validate: /usr/sbin/visudo -cf %s`). It does not suit a snippet in `conf.d`, because `nginx -t -c` expects a whole configuration. For snippets, test the assembled configuration in a handler that runs before the reload:

```yaml
  handlers:
    - name: Test nginx
      ansible.builtin.command: nginx -t
      changed_when: false
      listen: nginx changed
    - name: Reload nginx
      ansible.builtin.service: {name: nginx, state: reloaded}
      listen: nginx changed
```

The template task then uses `notify: nginx changed`. Handlers run in definition order, so a failed test stops the reload and the running server keeps its old configuration. The bad file is still on disk, so fix it before anything restarts nginx.

@@ ansible-automation-zero-hero-m03-roles-and-directory-layout
== concepts
### How it works: when a role's content is loaded
Roles listed under `roles:` are imported at parse time, so their tasks become part of the play and run before the play's `tasks`. Their defaults and vars are also visible to the rest of the play. A role listed twice with identical parameters runs only once unless `meta/main.yml` sets `allow_duplicates: true`.

Tags behave differently too. A tag on `import_role` is inherited by every task inside. A tag on `include_role` applies to the include itself, so `--tags` can run the include and then skip its contents; use `apply:` to pass the tag down.
== walkthrough
### A second example: refuse bad role input early
An argument specification in `meta/argument_specs.yml` makes the role check its inputs before the first task runs.

```yaml
argument_specs:
  main:
    short_description: Install and configure nginx
    options:
      nginx_port:
        type: int
        default: 80
      nginx_server_names:
        type: list
        elements: str
        required: true
```

A caller who forgets `nginx_server_names` now fails at the start with a message naming the missing argument, instead of halfway through with half a server configured. The file doubles as documentation of the role's interface: reviewers see every supported option, its type and its default in one place, and `ansible-doc -t role` can display it.

@@ ansible-automation-zero-hero-m04-variables-facts-and-templates
== concepts
### How it works: precedence and lazy templating
Sources are layered, lowest first: role defaults, inventory group variables (`all`, then parent groups, then child groups), host variables, facts, play variables, role `vars`, task variables, `set_fact` and registered values, and finally `-e` extra variables, which always win. Two groups at the same depth merge in alphabetical order unless `ansible_group_priority` says otherwise.

Variables are templated when they are used, not when they are defined. A variable defined as a `lookup()` is evaluated again at each use, so a randomly generated password written that way changes between tasks. Freeze it with `set_fact`.
== walkthrough
### A second example: find where a value comes from
Do not guess which file won. Ask for the merged inventory view of one host:

Illustrative output (not captured from a live system):

```bash
$ ansible-inventory -i inventory.ini --host web-01
{
    "ansible_host": "10.0.1.11",
    "nginx_port": 8080
}
```

In this example `group_vars/web.yml` sets `nginx_port: 8080`.

This view covers inventory sources only, not role or play variables. For the value a task will actually see, run `-m ansible.builtin.debug -a "var=nginx_port"` against the host, or add a `debug` task at the point in the play that matters. If `-e` was passed by a wrapper script or a controller survey, no file edit will change the result.

@@ ansible-automation-zero-hero-m05-vault-secrets-and-dynamic-inventory
== concepts
### How it works: decryption and inventory plugins at run time
Vault encrypts with AES256 using a key derived from your password. Files stay encrypted on disk; the control node decrypts them in memory when it loads them and sends plain values to the tasks that use them. A file encrypted with a vault ID records the label in its header, for example `$ANSIBLE_VAULT;1.2;AES256;prod`, so Ansible knows which password to try first.

A dynamic inventory is rebuilt by calling the cloud API on every run. For large accounts enable the plugin's cache (`cache: true` with a `cache_plugin` and `cache_timeout`), and remember that a cached list can include machines that were just terminated.
== walkthrough
### A second example: separate passwords and a usable host address
```bash
ansible-vault encrypt_string --vault-id prod@prompt --name vault_db_password
ansible-playbook -i demo.aws_ec2.yml web.yml --vault-id prod@~/.vault_prod
ansible-vault rekey group_vars/web/vault.yml
```

The last command changes the password on a file without leaving a decrypted copy behind. Rotating the vault password does not rotate the secret itself: anyone who had the old password and a clone of the repository can still read the old value in history.

For instances reachable only on private addresses, tell the plugin what to connect to:

```yaml
filters:
  instance-state-name: running
compose:
  ansible_host: private_ip_address
```

The control node needs the collection and its Python library (`boto3` for AWS), plus credentials with read access to the instance list.

@@ ansible-automation-zero-hero-m06-conditionals-loops-and-blocks
== concepts
### How it works: how conditions attach to tasks
`when` is evaluated separately for every host, and with `loop` for every item. A `when` on a `block` is not checked once for the block: it is copied to each task inside. If the first task changes the variable being tested, the remaining tasks are skipped. Inside `rescue`, `ansible_failed_task` and `ansible_failed_result` describe what broke. `rescue` handles failed tasks; it does not catch an unreachable host or a task that is written incorrectly.
== walkthrough
### A second example: retry, report and still fail
```yaml
- block:
    - name: Upgrade application
      ansible.builtin.command: /opt/app/upgrade.sh
    - name: Wait for health
      ansible.builtin.uri: {url: "http://localhost:8080/healthz"}
      register: health
      until: health.status == 200
      retries: 12
      delay: 5
  rescue:
    - ansible.builtin.command: /opt/app/rollback.sh
    - ansible.builtin.fail:
        msg: "{{ ansible_failed_task.name }} failed; host was rolled back"
```

The health task polls for about a minute before giving up, which covers a slow start without a fixed sleep. The final `fail` keeps the recap honest: the host shows as failed even though it was returned to the old version.

For package lists, pass the list to the module (`name: [curl, rsync]`) instead of looping. That makes one package transaction rather than one per item.

@@ ansible-automation-zero-hero-m07-roles-from-galaxy-and-collections
== concepts
### How it works: where installed content lives
A collection installs into `ansible_collections/<namespace>/<name>/` under a collections path. At run time Ansible searches the configured paths in order and uses the first copy it finds, so an old copy in your home directory can hide a newer one elsewhere. `ansible-galaxy collection install` does nothing when an installed version already satisfies the requirement; `--upgrade` asks for a newer one. Installing a collection does not install the Python libraries or system tools its modules import.
== walkthrough
### Worked decision: keep the dependencies inside the project
Installing with `-p ./collections` only helps if Ansible also looks there. Add it to the project's `ansible.cfg`:

```ini
[defaults]
collections_path = ./collections
roles_path = ./roles
```

Each project then carries its own versions, and upgrading one does not silently change another. Commit `requirements.yml`, not the downloaded directory.

For a network without internet access, fetch the artefacts on a connected machine with `ansible-galaxy collection download -r requirements.yml -p ./offline`, copy the directory across and install from it. The alternative is a private hub listed under `[galaxy]` `server_list`, which costs a service to run but gives one reviewed source for every team.

Note also that exact pins (`1.5.4`) are reproducible but miss fixes until someone edits the file; a range accepts fixes but two builds on different days can differ.

@@ ansible-automation-zero-hero-m08-awx---automation-controller-intro
== concepts
### How it works inside a controller
The web service accepts the launch request and records a job in PostgreSQL. A dispatcher picks an instance with spare capacity, which starts an execution environment container and runs the playbook through `ansible-runner`, streaming events back to the database. Capacity is counted in forks: a job consumes roughly the smaller of its forks and its host count, plus one. Stored credentials are encrypted in the database with the installation's secret key, so a database backup without that key cannot recover them.
== walkthrough
### A second example: why your extra variables were ignored
A launch request may carry variables:

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"extra_vars": {"service": "nginx"}}' \
  https://awx.example.com/api/v2/job_templates/7/launch/
```

The job can start and still run with the default value. The template accepts variables at launch only when **Prompt on launch** is enabled for variables, or when a survey defines them; otherwise the response lists them under `ignored_fields`. This is deliberate: extra variables override everything, so letting any user pass them would let someone with launch permission change what the playbook does.

For a restart template, prefer a survey with a fixed list of service names over a free text field, and set a limit so it cannot run against the whole inventory by accident.

@@ ansible-automation-zero-hero-m09-ci-pipelines-with-ansible-lint
== concepts
### How it works: layers of a playbook pipeline
Each stage catches a different class of error at a different cost. The syntax check parses only. `ansible-lint` reads the files and applies rules without contacting hosts. A Molecule run creates a throwaway instance, converges it, runs it a second time to check idempotence, runs verification and destroys it. Settings live in a `.ansible-lint` file, so the laptop and the pipeline apply the same profile and the same documented exceptions.
== walkthrough
### A second example: a pinned lint job with visible exceptions
```yaml
# .ansible-lint
profile: production
warn_list:
  - experimental
exclude_paths:
  - collections/
```

```bash
pip install -r requirements-ci.txt
ansible-galaxy collection install -r requirements.yml
ansible-lint
```

Install the collections before linting. Without them the linter cannot resolve module names and reports unknown modules that work fine on your laptop.

When a rule is wrong for one task, silence it on that line with a reason, for example `# noqa: no-changed-when` after a command that only reads state. A global `skip_list` entry hides the same mistake everywhere, including in code written next month. For an existing repository with hundreds of findings, start at `profile: basic`, make the job blocking, then raise the profile in small pull requests.

@@ ansible-automation-zero-hero-m10-large-scale-rollout-patterns
== concepts
### How it works: batches, strategies and throttles
`serial` cuts the host list into batches and runs the whole play, handlers included, on one batch before starting the next. Within a batch the `linear` strategy keeps hosts in step; `free` lets each host run ahead as fast as it can, which speeds uneven fleets but makes output harder to follow. `throttle` on a single task limits how many hosts run it at once, useful for calls to a fragile API without lowering `forks` for everything else. If every host in a batch fails, the play ends even with no threshold set.
== walkthrough
### Worked decision: reading the batch plan
With 40 web hosts, `serial: [1, "10%", "50%"]` gives batches of 1, 4, 20 and the remaining 15. The single host is the canary; nothing else is touched if it fails its health check.

`max_fail_percentage` is measured per batch. With batches of 20 and a value of 10, two failures are exactly 10 percent and the play continues; the third stops it. With `0`, one failure stops the run.

A health check that only asks the new process for HTTP 200 can pass while error rates climb. Add a `pause` or a metrics query between the canary and the large batches, and make sure the load balancer drain and restore steps are delegated, so a host is never upgraded while still receiving traffic.

@@ data-science-zero-hero-m01-numpy-arrays-and-vectorization
== concepts
### How it works: buffer, dtype, shape and strides
An array is one block of memory plus a description of how to read it. The `dtype` says how many bytes each element takes, `shape` gives the length of each axis, and `strides` says how many bytes to step to reach the next element along each axis. An `int64` array of shape `(2, 3)` in the default row order has strides `(24, 8)`.

Because the description is separate from the data, slicing and `.T` can return a new view by changing shape and strides without copying anything. That is why they are cheap, and why writing through a view changes the original. Vectorised functions loop over the buffer in compiled code, avoiding the creation and type checking of one Python object per element.
== walkthrough
### A second example: broadcasting and silent overflow

Illustrative output (not captured from a live system):

```bash
$ python3 -c '
import numpy as np
x = np.array([1, 4, 9])
y = np.array([2, 7])
print(np.abs(x[:, None] - y[None, :]))
a = np.array([120], dtype=np.int8)
print(a + 10)'
[[1 6]
 [2 3]
 [7 2]]
[-126]
```

The shapes `(3, 1)` and `(1, 2)` expand to a `(3, 2)` table of every pairwise difference. The same trick on two arrays of 100,000 elements asks for ten billion results and fails with a memory error, so process in chunks. The last line wrapped around because `int8` stops at 127, with no exception. Choose a small dtype to save memory only when you know the range of the values.

@@ data-science-zero-hero-m02-pandas-dataframes-and-joins
== concepts
### How it works: columns, labels and alignment
A DataFrame holds its columns as typed arrays that share one index. Numeric columns are processed in compiled code, while a column of arbitrary Python objects is slow and memory hungry.

The index takes part in arithmetic: adding two Series matches values by label, not by position. Two frames that were filtered differently can therefore produce missing values where labels do not meet, even when both have the same length. Use `reset_index(drop=True)` only when position really is what you mean. Under pandas 3 Copy-on-Write is the rule, so an object derived from a DataFrame behaves as a copy and changing it does not change the parent.
== walkthrough
### A second example: audit a join before trusting it
`indicator=True` adds a `_merge` column saying where each row came from.

Illustrative output (not captured from a live system):

```bash
$ cat audit.py
import pandas as pd
o = pd.DataFrame({"customer_id": [1, 1, 2, 9], "amount": [10, 20, 5, 7]})
c = pd.DataFrame({"customer_id": [1, 2], "region": ["north", "south"]})
m = o.merge(c, on="customer_id", how="left", indicator=True)
print(len(o), len(m), m["amount"].sum())
print(m.loc[m["_merge"] == "left_only", "customer_id"].tolist())
$ python3 audit.py
4 4 42
[9]
```

Row count and total match the input, and the one unmatched customer is named. That list is what you send to the owner of the customer table. If the merge instead raises `You are trying to merge on int64 and object columns`, one side stored the identifier as text; convert it deliberately and check for leading zeros first.

@@ data-science-zero-hero-m03-matplotlib-and-visualization
== concepts
### How it works: a tree of drawn objects
A Figure contains Axes, and each Axes contains the lines, bars, ticks and text that you add. Calls such as `ax.plot` only create those objects; pixels are produced when the figure is rendered by a backend, on screen or in `savefig`. PNG stores pixels at the chosen `dpi`, while SVG and PDF keep shapes that stay sharp at any size but become large with hundreds of thousands of points.

`pyplot` keeps every figure it created until you close it. A script that draws one chart per customer should call `plt.close(fig)` after saving, or memory grows and Matplotlib warns that too many figures are open.
== walkthrough
### A second example: the same data, two questions
```python
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
latency = [20, 22, 21, 25, 24, 180, 23]
fig, (left, right) = plt.subplots(1, 2, figsize=(9, 3), layout="constrained")
left.plot(range(1, 8), latency, marker="o")
left.set(title="When did it happen?", xlabel="day", ylabel="ms")
right.hist(latency, bins=16)
right.set(title="What is typical?", xlabel="ms", ylabel="days")
fig.savefig("latency_two_views.svg")
plt.close(fig)
```

The line shows the date of the spike. The histogram shows six days bunched in the twenties and one far away, which explains why the median (23 ms) describes a normal day and the mean (45 ms) describes no day at all. `layout="constrained"` stops the titles and labels of neighbouring panels from overlapping.

@@ data-science-zero-hero-m04-scikit-learn-pipelines
== concepts
### How it works: what fit and predict call
`Pipeline.fit` calls `fit_transform` on each transformer in turn, passing the result to the next, then `fit` on the final estimator. `predict` calls only `transform` on the transformers, so the means and categories learned in training are reused and never recalculated from new data.

Each step has a name, and its settings are addressed as `step__parameter`. `make_pipeline` names steps after the lower-cased class, for example `logisticregression__C`. This lets a search tune preprocessing and model together while every fold stays clean.
== walkthrough
### A second example: mixed columns, tuning and saving
```python
import joblib
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

prep = ColumnTransformer([
    ("num", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), ["age", "spend"]),
    ("cat", OneHotEncoder(handle_unknown="ignore"), ["plan"]),
])
model = make_pipeline(prep, LogisticRegression(max_iter=1000))
search = GridSearchCV(model, {"logisticregression__C": [0.1, 1, 10]}, cv=5)
search.fit(X_train, y_train)   # your DataFrame and labels
joblib.dump(search.best_estimator_, "churn.joblib")
```

`handle_unknown="ignore"` encodes a plan never seen in training as all zeros instead of raising in production. Load a saved model only from a source you trust, because unpickling can execute code, and load it with the same scikit-learn version that wrote it.
== pitfalls
### Troubleshooting: feature names do not match at prediction time
A model fitted on a DataFrame records the column names it saw. Passing a plain array later produces a warning about missing feature names, and renamed or missing columns raise an error from `ColumnTransformer`. Build the prediction input as a DataFrame with the same column names and types, and test that path with a single hand-written row before connecting the live service.

@@ data-science-zero-hero-m05-feature-engineering
== concepts
### How it works: features are computed as of a moment
Every training row represents a decision made at some time, and each of its features may use only what was recorded before that time. For history-based features this means joining on the latest value before the event, and for data that changes over time it means testing on a later period than you trained on, not on randomly mixed rows.

Transformations that learn from data, such as imputation values, category frequencies or averages of the target per category, are part of the model. Fit them on training rows only; scikit-learn's `TargetEncoder` additionally cross-fits during `fit_transform` so a row does not encode its own label.
== walkthrough
### A second example: encode the hour as a circle

Illustrative output (not captured from a live system):

```bash
$ python3 -c '
import math
for h in (0, 6, 12, 23):
    a = 2 * math.pi * h / 24
    print(f"{h:2d} {math.sin(a):5.2f} {math.cos(a):5.2f}")'
 0  0.00  1.00
 6  1.00  0.00
12  0.00 -1.00
23 -0.26  0.97
```

Hour 23 lands next to hour 0, while 12 sits on the opposite side. Both columns are needed: sine alone gives hours 0 and 12 the same value. This helps linear and distance-based models most. Tree models can split a raw hour into ranges, so compare both on validation data instead of assuming the encoding helps.

@@ data-science-zero-hero-m06-model-evaluation-and-bias
== concepts
### How it works: scores first, decisions second
Most classifiers produce a score or probability, and a threshold turns it into a yes or no. For binary probability models `predict` cuts at 0.5, which reflects nothing about your costs. ROC AUC and precision-recall curves judge the ranking across all thresholds; with rare positives the precision-recall view is more revealing, because a small false positive rate can still mean mostly false alarms.

Fairness measures can pull against each other. When groups have different base rates, a model generally cannot give both equally calibrated scores and equal error rates, so someone has to decide which matters for this use and record why.
== walkthrough
### Worked decision: choose a threshold from costs
A fraud model scores 1,000 payments, 50 of them fraudulent. A missed fraud costs 100 units and a false alarm costs 5.

| Threshold | Found | False alarms | Missed | Precision | Recall | Cost |
|---|---|---|---|---|---|---|
| 0.5 | 30 | 20 | 20 | 0.60 | 0.60 | 2,100 |
| 0.2 | 45 | 135 | 5 | 0.25 | 0.90 | 1,175 |

The lower threshold looks worse on precision and is much cheaper. It also creates 180 reviews instead of 50, so check that the review team can absorb them. Pick the threshold on validation data, confirm it once on the test set, and repeat the table per customer group.

@@ data-science-zero-hero-m07-experiment-tracking
== concepts
### How it works: tracking client, metadata store and artifacts
The library in your training script sends records to whatever the tracking URI points at, which you set with `MLFLOW_TRACKING_URI` or `mlflow.set_tracking_uri`. Small structured values (parameters, metrics, tags) go to a backend store, and large files go to an artifact store such as a shared directory or object storage. Parameters are written once per run; logging a different value for the same name is rejected. Metrics can be logged repeatedly with a step, which gives a training curve.
== walkthrough
### A second example: make a run reproducible
```python
import hashlib, subprocess
import mlflow

digest = hashlib.sha256(open("train.csv", "rb").read()).hexdigest()
commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
with mlflow.start_run(run_name="baseline"):
    mlflow.set_tags({"git_commit": commit, "data_sha256": digest})
    mlflow.log_params({"C": 0.5, "seed": 0})
    mlflow.log_artifact("requirements.txt")
```

A date in the file name does not prove the contents, but a hash does. A commit id is only honest when the working tree is clean, so have the training job refuse to run with uncommitted changes, or record that it did.

When a model is promoted, register it and give the version an alias. Serving code that loads `models:/churn@champion` picks up a new champion without a code change, and rolling back means moving the alias to the previous version.

@@ data-science-zero-hero-m08-productionizing-notebooks
== concepts
### How it works: why hidden state bites
A notebook file is JSON holding cells and their saved outputs, while the variables live in a separate kernel process. Deleting a cell does not delete what it defined, so the notebook can keep working on a value that no code in it creates any more. A scheduled run starts with an empty kernel or interpreter and exposes this. Saved outputs can also contain customer rows, so clear them before committing with `jupyter nbconvert --clear-output --inplace analysis.ipynb`.
== walkthrough
### A second example: a job that fails loudly
```python
# score.py
import sys
import pandas as pd

def validate(df):
    missing = {"customer_id", "tenure"} - set(df.columns)
    if missing:
        sys.exit(f"missing columns: {sorted(missing)}")
    if df.empty:
        sys.exit("input has no rows")

df = pd.read_csv(sys.argv[1])
validate(df)
print(f"validated {len(df)} rows")
```

Illustrative output (not captured from a live system):

```bash
$ python3 score.py header_only.csv; echo "exit=$?"
input has no rows
exit=1
```

The non-zero exit status is what a scheduler reads; a message alone would leave the task marked successful. When the job writes results, write to a temporary file and rename it with `os.replace`, so readers never see half a file and a retry overwrites cleanly. Log the input row count and the output path, so a later question can be answered from the job log.

@@ data-science-zero-hero-m09-data-governance
== concepts
### How it works: from classification to enforcement
A policy takes effect only where a system checks it. Columns are tagged by sensitivity in the catalogue; access rules, masking views or column permissions in the database use those tags; and audit logs record who read what. Lineage then tells you which downstream tables inherit the tag, because a copy of an email column is as sensitive as the original.
== walkthrough
### Worked decision: what may the analyst see?
An analyst needs spend per region and must link orders from the same person, but does not need to know who anyone is. Publish a view and grant access to the view only:

```sql
CREATE VIEW analytics.orders_masked AS
SELECT customer_token, region, order_date, amount_cents
FROM core.orders;
```

`customer_token` is the keyed hash from above, computed during loading. A plain SHA-256 of an email would not do: addresses are guessable, so anyone can hash a list of candidates and match them. Keep the key away from analysts, and plan rotation, because a new key produces new tokens that no longer join to old rows.

Small groups still identify people. A region with one large customer reveals that customer's spend, so suppress results below a minimum group size. For deletion requests, lineage must list every derived table, export and backup policy that holds the person's rows.

@@ data-science-zero-hero-m10-enterprise-analytics-platforms
== concepts
### How it works: layers and columnar storage
Raw data lands unchanged, staging models clean names and types, and mart models hold the business tables that dashboards read. Keeping the raw copy means a wrong transformation can be fixed and replayed.

Analytical engines store data by column, so a query reads only the columns it names, and they keep statistics such as minimum and maximum per block or partition to skip data that cannot match. This is why `SELECT *` over years of history costs far more than two columns for one month.
== walkthrough
### A second example: late data and safe rebuilds
Orders can arrive or change status days after their date, so appending only yesterday's rows drifts from the truth. Rebuild a recent window as one transaction:

```sql
BEGIN;
DELETE FROM daily_revenue WHERE order_date >= date('now', '-3 day');
INSERT INTO daily_revenue
SELECT order_date, SUM(amount_cents) FROM orders
WHERE status = 'paid' AND order_date >= date('now', '-3 day')
GROUP BY order_date;
COMMIT;
```

Running it twice gives the same table, so a failed schedule can simply be retried. The window is a trade-off: wider catches later corrections and scans more data. Run a periodic full rebuild and compare totals to find changes the window missed.

@@ devsecops-zero-hero-m01-shift-left-security-culture
== concepts
### How it works: controls at each stage of a change
The same change passes several checkpoints, each with a different reach. A threat model shapes the design; editor hints and pre-commit hooks catch mistakes on the laptop; CI checks are the ones nobody can skip locally; admission rules guard deployment; monitoring watches what runs. Put a check at the earliest point where it has enough information, and enforce it at a point the author cannot bypass. A pre-commit hook can be skipped with `git commit --no-verify`, so it is a convenience, not a control.
== walkthrough
### A second example: a threat model in fifteen minutes
A team is adding "export my invoices" to a web application. Draw the path: browser, API, job queue, object storage, emailed link. Each arrow that crosses a trust boundary gets STRIDE questions.

| Threat | Question here | Decision |
|---|---|---|
| Spoofing | Who may request an export? | Require a signed-in session |
| Tampering | Can the account id be changed in the request? | Take it from the session, never the body |
| Information disclosure | Can someone guess or forward the link? | Short expiry, login before download |
| Denial of service | Can one user queue thousands? | One pending export per account |

The output is four tickets and two test cases, not a document. The second row is the valuable one: no scanner knows that one customer must not receive another's invoices, so write it as an automated test.

@@ devsecops-zero-hero-m02-sast-in-ci-pipelines
== concepts
### How it works: from source text to a finding
The analyser parses files into a syntax tree and matches rules against its structure, so spacing and variable names do not matter as they would with a text search. Taint rules go further and follow data from a source, such as a request parameter, to a sink, such as a query, and stop when a recognised sanitiser is on the path. Where the tool cannot follow the flow, for instance through reflection or another service, it either stays silent or guesses.
== walkthrough
### A second example: a rule for your own mistake
When a review finds the same error twice, encode it.

```yaml
# rules.yml
rules:
  - id: sql-percent-format
    languages: [python]
    severity: ERROR
    message: Pass values as query parameters, not with % formatting
    pattern: $CUR.execute($QUERY % $VALUE)
```

```bash
semgrep --config rules.yml --error .
semgrep --config rules.yml --error --baseline-commit origin/main .
```

`--error` makes findings fail the job. The second command reports only findings that are new compared with the given commit, which lets a large old repository start blocking today. This rule misses a query built into a variable first and executed on the next line; a taint rule covers that case, at the cost of more tuning.

@@ devsecops-zero-hero-m03-dependency-and-sca-scanning
== concepts
### How it works: resolve, then match
A scanner first needs the exact set of installed packages. A lock file gives that; a list of loose ranges has to be resolved, and may resolve differently tomorrow. Each name and version is then compared with the affected ranges in advisory databases. The match says a vulnerable version is present, not that your code calls the vulnerable function. Some tools, such as Go's `govulncheck`, also analyse whether it is reachable.
== walkthrough
### Worked decision: a flaw in a dependency of a dependency
An npm scan flags a package you never listed. Find who brings it in:

```bash
npm ls vulnerable-package
npm explain vulnerable-package
```

In order of preference: upgrade the direct dependency to a release that already requires the fixed version; if none exists, force the version in `package.json` and run the tests:

```json
{ "overrides": { "vulnerable-package": "2.4.1" } }
```

The package name and version here are placeholders. An override can hand the parent a version its author never tested, so note it with a removal condition. If there is no fix at all, record why the path is not exploitable, or disable the feature, and set a review date. With `pip-audit` the matching tool is `--ignore-vuln <ID>`, committed with a comment, never a disabled job.

@@ devsecops-zero-hero-m04-container-image-scanning
== concepts
### How it works: reading layers and package databases
The scanner unpacks the image layers and reads what is recorded inside, such as the distribution's package database and application lock files. It does not need to run the image. Distributions often fix a flaw by patching their own package without moving to the upstream version number, so a good scanner compares against the distribution's advisories rather than the upstream release. A file deleted in a later layer still exists in the earlier one, so a key copied and then removed can still be extracted.
== walkthrough
### A second example: shrink the image, then record the rest
```dockerfile
FROM golang:1.23 AS build
WORKDIR /src
COPY . .
RUN CGO_ENABLED=0 go build -o /app .

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /app /app
ENTRYPOINT ["/app"]
```

The compiler and shell never reach the final image, so their advisories disappear with them. The price is that you cannot `exec` a shell to debug; use an ephemeral debug container instead.

For a finding you accept, put it in `.trivyignore` with an end date, so it returns on its own:

```text
# Not reachable: we never parse untrusted XML. Owner: shop team
CVE-2024-00000 exp:2027-03-01
```

The identifier above is a placeholder. Rebuild with `docker build --pull` so a newer base image is actually fetched.

@@ devsecops-zero-hero-m05-secrets-detection-in-git
== concepts
### How it works: scanning history, not just files
Git stores every committed version of a file. Editing or deleting the file adds a new commit and leaves the old content reachable, so a secret scanner walks the patches of past commits as well as the current tree. In CI, scanning only the commits of the pull request is quick; a periodic full scan catches what was committed before the check existed or matched a newly added rule.
== walkthrough
### Worked decision: a cloud key was pushed an hour ago
Treat it as used. Deactivate it first, then find out what it did.

```bash
aws iam update-access-key --user-name deploy-bot --access-key-id <KEY_ID> --status Inactive
git log --all --oneline -- deploy/env.sh
gitleaks detect --source . --log-opts="origin/main..HEAD" --redact
```

Create the replacement and update consumers, review the audit log for calls made with the old key, and only then decide about history. Rewriting with `git filter-repo` forces every collaborator to re-clone and does not reach forks, so for a revoked key it is often not worth the disruption. It is worth it when the leaked item cannot be revoked, such as personal data.

Making the key inactive rather than deleting it lets you reactivate briefly if an unknown production consumer breaks, which should be a deliberate and time-limited choice.

@@ devsecops-zero-hero-m06-dast-and-penetration-testing
== concepts
### How it works: crawl, observe, attack
A dynamic scanner first has to discover requests, by following links, running a browser for JavaScript applications, or importing an API description. Passive rules then inspect the traffic, and an active scan replays each request with altered parameters and judges the responses. Anything not discovered is not tested, so coverage of the crawl matters more than the number of rules. For APIs, ZAP's `zap-api-scan.py` takes an OpenAPI file and skips guesswork.
== walkthrough
### A second example: test access control with two users
Create two test accounts and ask the second for the first one's record.

Illustrative output (not captured from a live system):

```bash
$ curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer $TOKEN_A" https://staging.example.com/api/invoices/1001
200
$ curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer $TOKEN_B" https://staging.example.com/api/invoices/1001
200
```

Here the second line is the bug. User B should receive 403 or 404. A scanner sees two successful responses and reports nothing, because it does not know who owns invoice 1001. Keep this as an integration test for every endpoint that takes an identifier, including update and delete, which are often protected less carefully than read.

@@ devsecops-zero-hero-m07-sbom-and-supply-chain
== concepts
### How it works: digest, signature and attestation
The image digest is a hash of its manifest, which in turn lists the hashes of the content, so it identifies exactly one build. A signature binds an identity to that digest. An attestation is a signed statement about it, such as its SBOM or how it was built, stored alongside the image in the registry. The deployer checks who signed and what was claimed before admitting the image.
== walkthrough
### A second example: attach the SBOM as a signed claim
```bash
cosign attest --yes --type cyclonedx --predicate sbom.json registry.example.com/shop@sha256:<digest>
cosign verify-attestation --type cyclonedx \
  --certificate-identity-regexp '^https://github.com/acme/shop/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  registry.example.com/shop@sha256:<digest>
```

A loose file in a build artifact can be swapped; an attestation is tied to the digest and the signer. In GitHub Actions, keyless signing needs `permissions: id-token: write`, and its absence is the usual reason the step fails.
== takeaways
### In production: answering "are we affected?"
Store every release's SBOM where it can be searched, keyed by digest, and record which digests are running. When a library is announced as vulnerable, join the two and you have the list of services and owners without rebuilding or rescanning anything. Keep SBOMs for releases that customers still run, not only the latest.

@@ devsecops-zero-hero-m08-policy-as-code-opa
== concepts
### How it works: the same language, two input shapes
OPA holds rules and data, receives an input document and returns the values the rules produce. In a CI check with Conftest, `input` is the file itself. Under Gatekeeper the rule lives in a `ConstraintTemplate` and the object arrives as `input.review.object`, so a policy copied between the two silently matches nothing until the path is changed. A `Constraint` chooses which objects it covers and whether to `deny`, `warn` or `dryrun`.
== walkthrough
### A second example: test the policy before trusting it
```rego
package main

test_root_container_is_denied if {
  count(deny) == 1 with input as {
    "kind": "Deployment",
    "spec": {"template": {"spec": {"containers": [{"name": "web"}]}}}
  }
}

test_non_root_is_allowed if {
  count(deny) == 0 with input as {
    "kind": "Deployment",
    "spec": {"template": {"spec": {"containers": [
      {"name": "web", "securityContext": {"runAsNonRoot": true}}]}}}
  }
}
```

Run these with `conftest verify` (or `opa test .`). The second test matters as much as the first: a rule that denies everything also passes the first. Add a case for each exemption and for `initContainers`, which the earlier rule does not inspect at all.

By default Gatekeeper's webhook fails open when it is unreachable, so watch its availability and its audit results.

@@ devsecops-zero-hero-m09-runtime-security-falco
== concepts
### How it works: driver, engine and outputs
A driver in the kernel, usually the modern eBPF probe or a kernel module, records system calls and passes them to the Falco process. The engine adds context such as container and Kubernetes names, evaluates every event against the loaded rules and writes matches to stdout, a file, HTTP or gRPC, from where a forwarder such as Falcosidekick can route them. Under very heavy load events can be dropped, and Falco reports that, which you should alert on too.
== walkthrough
### A second example: write and check a local rule
Put additions in `/etc/falco/falco_rules.local.yaml` so an upgrade does not overwrite them.

```yaml
- rule: Package manager run in container
  desc: Containers are rebuilt, not patched in place
  condition: spawned_process and container and proc.name in (apt, apt-get, apk, dnf, yum)
  output: Package manager in container (user=%user.name container=%container.name command=%proc.cmdline)
  priority: WARNING
  tags: [container, drift]
```

```bash
falco --validate /etc/falco/falco_rules.local.yaml
```

`spawned_process` and `container` are macros from the default ruleset. If validation is run without that ruleset loaded first, pass it with an earlier `--validate` argument or the macros are reported as undefined. Then trigger the rule once on purpose in a test namespace; a rule never seen firing is an assumption.

@@ devsecops-zero-hero-m10-enterprise-devsecops-programs
== concepts
### How it works: a loop, not a gate
Inventory says what exists, pipeline controls produce findings, ownership data routes each one to a team, a deadline follows from severity and exposure, and measures of age and coverage go back to the people who set priorities. A broken link shows up as a specific symptom: unknown owners mean unassigned findings, and a missing inventory means coverage figures that only describe the repositories somebody remembered.
== walkthrough
### Worked decision: which finding first?
| Finding | CVSS | Exposure | Known exploited | Order |
|---|---|---|---|---|
| Library in an internal batch job | 9.8 | No inbound traffic | No | Second |
| Library in the public login service | 7.5 | Internet | Yes | First |
| Test-only dependency | 9.1 | Not shipped | No | Third |

Sorting by CVSS alone would fix the login service last. Exposure and evidence of exploitation change the order, so the SLA should be written in those terms, for example "internet facing and known exploited: days, not weeks".

Report the age of open items and the share fixed within the limit, per team. A falling count of findings can simply mean a scanner stopped running, so show coverage next to it: repositories scanned this week out of repositories in the inventory.

@@ git-cicd-zero-hero-m01-git-objects-branches-and-remotes
== concepts
### How it works: what is inside .git
Objects are compressed and stored under `.git/objects`, first as individual files and later gathered into packfiles, where similar content is stored as deltas to save space. The model is still snapshots; deltas are only a storage detail. A branch is a small reference holding a commit ID, either a file under `.git/refs/heads` or a line in `packed-refs`, and `HEAD` normally holds the text `ref: refs/heads/main`. Committing writes new objects and then moves that one reference.
== walkthrough
### A second example: content decides the name

Illustrative output (not captured from a live system):

```bash
$ echo 'hello' | git hash-object --stdin
ce013625030ba8dba906f756967f9e9ca394464a
```

Every SHA-1 repository on any machine gives this ID for that content, because the hash covers only the object type, size and bytes. Neither the file name nor the date is included; names live in trees. Consequently a renamed file costs no new blob, and changing an old commit's message changes its ID and the ID of every commit after it, since each records its parent. That is the reason amending a pushed commit forces others to reconcile their history.

@@ git-cicd-zero-hero-m02-merge-vs-rebase-workflows
== concepts
### How it works: three versions of every file
A merge compares the merge base with both tips. A change made on one side only is taken automatically; different changes to the same lines are a conflict for you to decide. Rebase runs the same comparison once per replayed commit, using that commit's parent as the base, which is why one branch can stop several times. Both can finish without conflicts and still produce code that does not work, so run the tests afterwards.
== walkthrough
### Worked decision: a branch built on another branch
You built `discount-ui` on top of `discount-api`, and the API branch was then squash-merged into `main`. Git does not recognise the squashed commit as your earlier ones, so a plain `git rebase main` replays the API commits and conflicts with their own content. Move only your commits:

```bash
git rebase --onto main discount-api discount-ui
```

This reads as: take the commits after `discount-api` up to `discount-ui` and replay them on `main`. Do it before deleting the old branch name, or note its tip commit first, because the command needs that point.

To back out a change that is already shared, use `git revert <commit>`, which adds a new commit and rewrites nothing. A merge commit needs `-m 1` to say which parent is the mainline.

@@ git-cicd-zero-hero-m03-pull-requests-and-code-review
== concepts
### How it works: the diff and the checks
The pull request view shows what the head branch added since the merge base, the same as `git diff main...HEAD` with three dots, so later changes on `main` do not appear as yours. Checks are attached to a specific commit ID, and a new push starts again. A green result therefore describes that commit tested against the base as it was then, not necessarily against today's `main`; a merge queue closes the gap by testing the combined result before merging.
== walkthrough
### A second example: owners for sensitive paths
```text
# .github/CODEOWNERS
*                    @acme/shop-developers
/payments/           @acme/payments
/.github/workflows/  @acme/platform
/.github/CODEOWNERS  @acme/platform
```

The last matching pattern wins, so put the general rule first. The file only requests reviews; approval is enforced when branch protection requires review from code owners. Protect the workflow directory and the CODEOWNERS file itself, or a single pull request can weaken the checks that are meant to review it.

As a reviewer, read the tests first to learn what the author believes the change does, then look for what they did not test: empty input, a failure halfway, and two requests at once.

@@ git-cicd-zero-hero-m04-github-actions---gitlab-ci-basics
== concepts
### How it works: events, jobs and ordering
An event makes the service read the workflow file at the relevant commit and queue its jobs. A runner that matches takes a job, prepares a workspace, runs the steps and reports the result. GitHub Actions jobs run in parallel unless `needs` orders them. GitLab jobs in one stage run in parallel and the next stage waits. Because each job may land on a different machine, files move between jobs only through artifacts or caches.
== walkthrough
### A second example: build once, test what was built
```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make dist
      - uses: actions/upload-artifact@v4
        with: {name: dist, path: dist/}
  smoke:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with: {name: dist, path: dist/}
      - run: ./dist/app --version
```

`make dist` stands for your own build command. The second job has no checkout on purpose: it can only see what the first one published, which proves the package is self-contained. If the downloaded file is not executable, restore the bit with `chmod +x`, or pack it in a tar file first, because artifact upload does not preserve permissions.

@@ git-cicd-zero-hero-m05-build-matrices-and-caching
== concepts
### How it works: keys, immutability and scope
The matrix is expanded into separate jobs before anything runs, each with its own machine. A cache is an archive stored under a key. In GitHub Actions an existing key is never overwritten: an exact hit restores it and nothing new is saved, while a miss restores the closest `restore-keys` match and saves under the new key when the job succeeds. A branch can read caches from itself and the default branch, not from sibling branches.
== walkthrough
### A second example: a key that changes when it should
```yaml
- uses: actions/cache@v4
  with:
    path: ~/.cache/pip
    key: pip-${{ runner.os }}-${{ matrix.python }}-${{ hashFiles('requirements.txt') }}
    restore-keys: |
      pip-${{ runner.os }}-${{ matrix.python }}-
```

Operating system and interpreter version are part of the key because compiled wheels differ between them. The lock file hash creates a new entry when dependencies change, and the prefix means that new entry starts from the previous downloads. Cache the download directory and not an installed environment, which can carry removed packages forward. Never cache anything holding credentials, since other workflows in the repository may be able to restore it.

@@ git-cicd-zero-hero-m06-artifact-promotion-and-environments
== concepts
### How it works: the registry's view of a release
Pushing an image uploads its layers and a manifest; the digest is the hash of that manifest. A tag is a pointer in the registry to a digest. Promotion therefore needs no rebuild: another tag or a deployment record points at the same digest. For multi-architecture images the digest you pin should be that of the index, so each node still picks its own platform.
== walkthrough
### A second example: promote and be able to prove it
```bash
docker buildx imagetools create -t registry.example.com/shop:production \
  registry.example.com/shop@sha256:<digest>
```

This adds a tag to the existing manifest in the registry without pulling or rebuilding. In GitHub Actions, attach the deploy job to an `environment:` configured with required reviewers, so that the approval and the person are recorded, and pass the digest from the build job as an output rather than typing it.

Label images at build time with `org.opencontainers.image.revision=<commit>`. When an incident starts, you can then go from the running pod's image digest to the source commit without searching chat history. The `production` tag is for humans; the deployment manifest keeps the digest.

@@ git-cicd-zero-hero-m07-deployment-strategies-blue-green-canary
== concepts
### How it works: a rolling update step by step
Changing the pod template makes a Deployment create a new ReplicaSet and scale it up while the old one shrinks. By default both `maxSurge` and `maxUnavailable` are 25 percent: with 10 replicas, up to 13 pods may exist and at least 8 stay available, because surge rounds up and unavailability rounds down. New pods count only once they are ready. If progress stops for `progressDeadlineSeconds` (600 by default), the rollout is marked failed but is not undone for you.
== walkthrough
### A second example: blue/green with a Service selector
Run `shop-blue` and `shop-green` as two Deployments labelled with `track`. The Service chooses one.

```bash
kubectl rollout status deployment/shop-green
kubectl patch service shop -p '{"spec":{"selector":{"app":"shop","track":"green"}}}'
```

Test green through its own temporary Service before patching. Rollback is the same patch with `blue`, so keep blue running until you are satisfied. Connections already open to blue pods continue until they close, and both versions share the database, so blue/green does not remove the need for compatible schema changes. Likewise `kubectl rollout undo` restores the pod template only, not data or a separately edited ConfigMap.

@@ git-cicd-zero-hero-m08-secrets-in-ci-and-oidc-to-cloud
== concepts
### How it works: the token exchange
The job asks the CI service for a signed JSON Web Token describing itself. It sends that token to the cloud's token service, which verifies the signature against the registered identity provider, checks the audience and subject against the role's trust policy and returns temporary credentials. No secret is stored on either side. GitLab offers the same pattern through the `id_tokens` keyword.
== walkthrough
### A second example: the trust condition that does the work
```json
"Condition": {
  "StringEquals": {
    "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
    "token.actions.githubusercontent.com:sub": "repo:acme/shop:environment:production"
  }
}
```

The subject's form depends on how the job runs: a job with an `environment` names the environment, while a branch build without one names the ref, as in `repo:acme/shop:ref:refs/heads/main`. Repositories created on github.com after 15 July 2026 also carry numeric IDs by default, in the form `repo:acme@<owner-id>/shop@<repo-id>:environment:production`, so write the condition from the subject your repository really sends. If you move a job into an environment, the old condition stops matching. A wildcard such as `repo:acme/*` lets any repository in the organisation assume the role, so avoid it. Protect the environment itself with required reviewers and a branch restriction, otherwise any branch can declare `environment: production`.

@@ git-cicd-zero-hero-m09-quality-gates:-lint-test-sast
== concepts
### How it works: from exit code to blocked merge
The tool exits non-zero, the job fails, the result is posted on the commit, and the branch rule refuses the merge. Each link can break quietly: `|| true` or `continue-on-error` hides the exit code, and a rule that does not list the check blocks nothing. In GitHub, a job skipped by an `if:` condition reports success, whereas a whole workflow skipped by a path filter leaves a required check pending.
== walkthrough
### Worked decision: one required check for many jobs
Listing every job in branch protection breaks whenever jobs are renamed. Require a single summary job:

```yaml
  gate:
    if: always()
    needs: [lint, test, sast]
    runs-on: ubuntu-latest
    steps:
      - run: exit 1
        if: contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled')
```

`if: always()` is essential. Without it a failed dependency would skip `gate`, and a skipped job counts as passing. Before relying on any gate, open a pull request with a deliberate lint error and confirm that the merge button is disabled.

@@ git-cicd-zero-hero-m10-release-engineering-at-scale
== concepts
### How it works: deriving a version from history
`git describe` walks back from the current commit to the nearest reachable tag and appends the number of commits since and an abbreviated ID. It needs history: CI checkouts are often shallow (`actions/checkout` fetches one commit by default), and the command then finds no tag. Set `fetch-depth: 0` for release jobs.
== walkthrough
### A second example: fix an old release without shipping new features
Version 2.3.0 is in production and `main` already holds unfinished work. Branch from the tag and bring over only the fix:

```bash
git switch -c release/2.3 v2.3.0
git cherry-pick -x <fix-commit>
git tag -a v2.3.1 -m "Release 2.3.1"
git push origin release/2.3 v2.3.1
```

`-x` records the original commit ID in the message, so you can later verify which fixes reached which branch. Fix on `main` first and copy backwards; fixing only the release branch brings the bug back in the next minor release.

A feature flag offers the other choice: ship the code dark and enable it for a percentage of users, chosen by a stable hash of the user ID so the same person does not flip between behaviours.

@@ gitlab-cicd-zero-hero-m01-gitlab-project-structure
== concepts
### How it works: inheritance from group to project
A project sits in a tree of groups, and membership, CI/CD variables, runners and many settings flow downwards. A role granted on a group applies to every subgroup and project inside it, and can be raised lower down but not reduced there. For variables with the same name, the project's value overrides the group's, and a nearer subgroup overrides a parent. A variable marked protected is given only to pipelines on protected branches and tags.
== walkthrough
### Worked decision: lay out groups for two teams
A company has a payments team and a search team sharing one platform pipeline. A workable tree is:

```text
acme/
  platform/ci-templates     shared pipeline files
  payments/shop             group "payments": its developers
  payments/ledger
  search/indexer            group "search": its developers
```

Add people to `payments` or `search`, never to each project. Put a registry mirror address as a variable on `acme`, the payments sandbox key on `payments`, and the production key on `shop` as protected and masked.

Then check the failure case. A job on a feature branch that reads the protected key receives an empty value, and a script often reports that as a confusing authentication error. Either run that job only on protected refs with `rules`, or give branches a separate, harmless credential. Masking only hides the value in job logs; anyone who can edit the pipeline on a permitted branch can still use it.

@@ gitlab-cicd-zero-hero-m02-.gitlab-ci.yml-pipelines
== concepts
### How it works: the pipeline is built before it runs
When an event arrives, GitLab reads the file, merges everything it `include`s, evaluates `workflow` and job `rules`, and creates the set of jobs. Only then do runners pick them up. A `rules` condition therefore cannot depend on something an earlier job produced. By default a job downloads artifacts from all jobs in earlier stages; with `needs` it receives them only from the jobs it names, and `dependencies: []` downloads none.
== walkthrough
### A second example: stop duplicate pipelines
A branch with an open merge request can create both a branch pipeline and a merge request pipeline for one push. Decide at the top of the file which one exists:

```yaml
workflow:
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH && $CI_OPEN_MERGE_REQUESTS
      when: never
    - if: $CI_COMMIT_BRANCH
    - if: $CI_COMMIT_TAG
```

Branches without a merge request still get a pipeline, branches with one get only the merge request pipeline, and tags are kept by the last line. Forgetting that line is a common cause of releases that silently stop building.

Keep the two kinds of file transfer apart: `artifacts` carry build results to later jobs, `cache` only speeds up downloads and may be absent. A deploy that relies on the cache will eventually run without it.

@@ gitlab-cicd-zero-hero-m03-runners-and-executor-types
== concepts
### How it works: the runner asks for work
The runner process polls GitLab over HTTPS for jobs it is allowed to take, so it needs outbound access only and no open inbound port. For each job the executor prepares an environment, fetches the repository and artifacts, runs the script, streams the log back and uploads results. With the Docker executor a helper container does the Git and artifact work while your image runs the script, so each job starts from a clean container.
== walkthrough
### A second example: capacity and isolation in config.toml
```toml
concurrent = 8

[[runners]]
  name = "build-01"
  url = "https://gitlab.example.com"
  executor = "docker"
  limit = 6
  [runners.docker]
    image = "alpine:latest"
    privileged = false
```

`concurrent` caps jobs across the whole process; `limit` caps this one `[[runners]]` entry. Eight jobs that each need four CPU cores on an eight-core host will not finish sooner, they will time out, so size from measured job usage.

Keep `privileged = false` on the general runner. If one project must build images with Docker-in-Docker, give it a separate runner, preferably on a disposable virtual machine, because a privileged container can gain control of its host. When a job stays pending, read the message on the job page, then check the runner's tags, whether it accepts untagged jobs, and whether it is restricted to protected refs.

@@ gitlab-cicd-zero-hero-m04-environments-and-deployments
== concepts
### How it works: environment names tie things together
When a job with `environment` runs, GitLab creates the environment if needed and records a deployment with its commit. The name then selects which CI/CD variables apply, because a variable can be scoped to `production` or to `review/*`, and it is what protection rules attach to. A typo such as `prodution` silently creates a new, unprotected environment without the scoped variables.
== walkthrough
### Worked decision: one deploy script, two targets
```yaml
.deploy:
  script: [./deploy.sh]          # reads DEPLOY_HOST
deploy_staging:
  extends: .deploy
  environment: {name: staging}
  resource_group: staging
deploy_production:
  extends: .deploy
  environment: {name: production}
  resource_group: production
  rules:
    - if: $CI_COMMIT_TAG
      when: manual
```

Define `DEPLOY_HOST` twice in the project settings, once scoped to each environment. The script then has no conditionals, and a staging job cannot read the production value.

For rollback, open the environment page and re-run or roll back to an earlier deployment. That executes the old job with the old commit, so it works only if its artifacts or image still exist. Set artifact expiry and registry cleanup with that in mind, and treat database changes separately.
== pitfalls
### Troubleshooting: the variable is empty only in one job
A deploy job runs but the environment-scoped value is blank. Compare the job's `environment: name` with the variable's scope character for character, and check whether the variable is marked protected while the job runs on an unprotected branch or tag. Print only whether it is set, with `test -n "$DEPLOY_HOST" || echo "DEPLOY_HOST is empty"`, rather than printing the value into the log.

@@ gitlab-cicd-zero-hero-m05-container-registry-integration
== concepts
### How it works: credentials that live as long as the job
For every job GitLab issues a token and exposes it as the registry password. It acts with the permissions of the user who started the pipeline and stops working when the job ends, so copying it elsewhere is of little use. Pulling another project's image with it also requires that project to allow your project in its job token settings. Each job's Docker daemon starts empty, so layer caching has to come from the registry.
== walkthrough
### A second example: reuse layers and release without rebuilding
```yaml
script:
  - echo "$CI_REGISTRY_PASSWORD" | docker login -u "$CI_REGISTRY_USER" --password-stdin "$CI_REGISTRY"
  - docker build --cache-from "$CI_REGISTRY_IMAGE:latest" --build-arg BUILDKIT_INLINE_CACHE=1
      -t "$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA" .
  - docker push "$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA"
```

The build argument writes cache metadata into the image so a later `--cache-from` can use it. For a release, do not build again. In the tag pipeline, add the version tag to the image already tested:

```bash
docker buildx imagetools create -t "$CI_REGISTRY_IMAGE:$CI_COMMIT_TAG" "$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA"
```

Write the cleanup policy so that commit tags expire while version tags match the keep pattern. Test the patterns carefully: a deleted image makes both rollback and the next node restart fail.
== pitfalls
### Troubleshooting: every build starts from nothing
If `--cache-from` seems to have no effect, check that the referenced tag exists and was built with inline cache metadata, and that early Dockerfile lines such as `COPY . .` do not invalidate later layers on every commit.

@@ gitlab-cicd-zero-hero-m06-security-scanning-and-compliance
== concepts
### How it works: scanners report, rules decide
An included template adds ordinary jobs that run analyser images and save JSON reports under `artifacts:reports`. GitLab parses them and, on tiers that support it, compares the merge request's findings with the target branch. The job succeeding means the scanner ran, not that the code is clean. Blocking is a separate choice, made by an approval policy or by your own job.
== walkthrough
### A second example: a simple gate of your own
```yaml
stages: [test, gate]
sast_gate:
  stage: gate
  image: alpine:latest
  needs: [{job: semgrep-sast, artifacts: true}]
  script:
    - apk add --no-cache jq
    - jq -e '[.vulnerabilities[] | select(.severity == "Critical")] | length == 0' gl-sast-report.json
```

`jq -e` exits non-zero when the expression is false, which fails the job. It counts all critical findings, old ones included, so clear or triage the backlog first. The job name `semgrep-sast` must match the analyser that actually runs for your language.

A gate written in the project's own file can also be removed there. When the control must hold against the project's developers, enforce it from outside with a group-level policy, and require approval for changes to the pipeline file.
== pitfalls
### Troubleshooting: the gate cannot find the report
`jq` reporting that `gl-sast-report.json` does not exist means the artifact never arrived. Either the analyser job had a different name, its rules skipped it in this pipeline type, or it ran in the same stage without a `needs` link. Open the scan job first and confirm that it uploaded the report before changing the gate.

@@ gitlab-cicd-zero-hero-m07-merge-trains-and-review-apps
== concepts
### How it works: testing the future state of main
If requests A, B and C join a train, A is tested as main plus A, B as main plus A plus B, and C as all three, in parallel. When A passes it merges, and the others have already been tested against it. When B fails it leaves the train and C's pipeline restarts without it. Trains need merged results pipelines, so jobs must run for `merge_request_event`.
== walkthrough
### A second example: follow one review app through its life
Opening a merge request creates the environment `review/<branch-slug>` and deploys to it. Each push updates the same environment. Merging the request or deleting the branch triggers the `on_stop` job, and `auto_stop_in` catches the ones nobody merges or closes. Budget for it: twenty open requests mean twenty copies of the application, so give review deployments small resource limits and a shared, masked test database or a throwaway one.
== pitfalls
### Troubleshooting: the stop job that cannot run
The stop job fails with a checkout error after the branch is deleted, and the environment stays up. The ref it wants to clone no longer exists. Set `GIT_STRATEGY: none` on the stop job and make the teardown depend only on variables and tools present in the image. Also keep the deploy and stop jobs under the same `rules`; if the stop job is not added to the pipeline, `on_stop` has nothing to call and GitLab cannot clean up.

@@ gitlab-cicd-zero-hero-m08-multi-project-pipelines
== concepts
### How it works: a trigger creates a separate pipeline
The trigger job asks GitLab to create a pipeline in the other project as the same user, who therefore needs permission to run it there. That pipeline reads its own project's file, variables and runners. Variables set on the trigger job are passed down, and in the downstream pipeline `CI_PIPELINE_SOURCE` is `pipeline`, which its rules can test.
== walkthrough
### A second example: the receiving side
```yaml
# in acme/payments/shop
rebuild_for_library:
  script:
    - test -n "$LIB_VERSION" || { echo "LIB_VERSION is empty"; exit 1; }
    - ./build.sh "$LIB_VERSION"
  rules:
    - if: $CI_PIPELINE_SOURCE == "pipeline" && $LIB_VERSION
```

If the downstream file has no job whose rules accept a triggered pipeline, the upstream job fails with a message that the downstream pipeline cannot be created, which looks like a permissions problem but is not. Check the downstream `workflow` and job rules first.

Also note that the earlier trigger passes `$CI_COMMIT_TAG`, which is empty on a branch pipeline. Restrict the upstream trigger job to tag pipelines so it does not start rebuilds with no version. The `test -n` line turns that mistake into a clear failure.
== pitfalls
### Troubleshooting: the downstream build uses the wrong code
`branch: main` in a trigger means the downstream pipeline builds whatever `main` holds at that moment, not the version that was compatible when the library was tagged. Re-running an old upstream job can therefore produce a different result. Pass the exact version as a variable, have the downstream record it in its artifact, and pin its dependency file to it.

@@ gitlab-cicd-zero-hero-m09-geo-and-disaster-recovery
== concepts
### How it works: what is copied, and what is not
A Geo secondary keeps a read-only streaming copy of the PostgreSQL database and then fetches repositories and stored files as the primary records changes. The two can lag independently, so a project row may exist on the secondary before its latest commits do. Data kept in external object storage follows that storage's own replication settings, which must be planned alongside Geo.
== walkthrough
### A second example: back up, then prove the restore
Illustrative output (not captured from a live system):

```bash
$ sudo ls /var/opt/gitlab/backups
1767000000_2026_12_29_18.7.0-ee_gitlab_backup.tar
```

The name carries the version you need on the restore host. Save the configuration separately with `sudo gitlab-ctl backup-etc`. On a test server of the same version and edition, copy back the secrets and configuration, then:

```bash
sudo gitlab-ctl stop puma
sudo gitlab-ctl stop sidekiq
sudo gitlab-backup restore BACKUP=1767000000_2026_12_29_18.7.0-ee
sudo gitlab-ctl reconfigure
sudo gitlab-ctl restart
sudo gitlab-rake gitlab:doctor:secrets
```

The last command verifies that encrypted values can be decrypted. Time the whole run: that is your realistic recovery time. For a Geo failover the promotion command on the secondary is `sudo gitlab-ctl geo promote`, after the old primary has been made unable to accept writes.
== takeaways
### In production
Write the recovery steps where they remain readable if this GitLab instance is down.

@@ gitlab-cicd-zero-hero-m10-enterprise-self-managed-ops
== concepts
### How it works: one request, several services
A web request passes through NGINX to Workhorse and Puma, which read PostgreSQL and Redis and ask Gitaly for repository data. A push also queues work in Redis that Sidekiq executes later, including creating pipelines. That split explains the symptoms: a slow Gitaly makes pages and clones slow, while a backed-up Sidekiq leaves the site responsive but pipelines and merge request updates late.
== walkthrough
### A second example: check before and after an upgrade
Illustrative output (not captured from a live system):

```bash
$ sudo gitlab-ctl status
run: gitaly: (pid 2101) 86400s; run: log: (pid 1001) 90000s
run: puma: (pid 2201) 86400s; run: log: (pid 1002) 90000s
run: sidekiq: (pid 2301) 86400s; run: log: (pid 1003) 90000s
```

The listing is shortened. Before moving past a required stop, confirm that batched background migrations have finished:

```bash
sudo gitlab-psql -c "SELECT job_class_name, table_name, status FROM batched_background_migrations WHERE status NOT IN (3, 6);"
```

Any row returned means wait, because upgrading now can fail or leave data half converted.
== pitfalls
### Troubleshooting: 502 after a restart or upgrade
A 502 in the first minutes is often Puma still booting. If it persists, look at `sudo gitlab-ctl status` for a service whose uptime keeps resetting to a few seconds, then read `sudo gitlab-ctl tail puma` and `sudo gitlab-ctl tail gitlab-workhorse`. Check free memory and disk: a full disk stops PostgreSQL and Gitaly, and an out-of-memory kill appears in the kernel log rather than in GitLab's own logs.
== takeaways
### In production
Keep a dated record of each upgrade: the version before and after, how long migrations took and what had to be restarted. It turns the next maintenance window from a guess into an estimate, and helps decide whether a problem began with the upgrade.

@@ jenkins-cicd-zero-hero-m01-controller-and-agent-model
== concepts
### How it works: where a pipeline really executes
An agent runs a Java process that keeps a two-way channel open to the controller. The Groovy of a pipeline is evaluated on the controller, and only steps such as `sh` start processes on the agent. A loop that parses a large log in Groovy therefore loads the controller even though the job has an agent label, while the same work in a shell script loads the agent. Shell steps are designed to keep running and be picked up again if the controller restarts.
== walkthrough
### A second example: connect an inbound agent
Create the node in the UI with a remote root directory and a label, then on the agent machine run the command Jenkins shows, which has this shape:

```bash
curl -sO https://ci.example.com/jnlpJars/agent.jar
java -jar agent.jar -url https://ci.example.com/ -secret @secret-file -name build-02 -webSocket -workDir /var/lib/jenkins-agent
```

Inbound suits an agent behind NAT or a firewall, since it opens the connection outwards, over the same HTTPS port with `-webSocket`. SSH launching suits machines the controller can reach and can restart by itself. Run the agent under its own unprivileged account and keep the secret in a file rather than on the command line, where other users of the machine could read it from the process list.

@@ jenkins-cicd-zero-hero-m02-declarative-pipelines
== concepts
### How it works: a resumable program on the controller
Jenkins compiles the Jenkinsfile into a program whose state is saved as it runs, so a build can wait for hours or survive a controller restart. The price is that local variables must be serialisable; holding an object such as a regular expression matcher across a step raises `NotSerializableException`. Declarative syntax is checked as a whole before execution, so a structural mistake fails the run before any stage starts.
== walkthrough
### A second example: lint first, and wait without blocking
```bash
curl -s -u "$USER:$TOKEN" -X POST -F "jenkinsfile=<Jenkinsfile" https://ci.example.com/pipeline-model-converter/validate
```

For an approval, give the pipeline `agent none` and put an agent on each working stage:

```groovy
stage('Approve') {
  agent none
  options { timeout(time: 2, unit: 'HOURS') }
  input { message 'Deploy to production?' }
  steps { echo 'approved' }
}
```

With a single top-level agent, a pipeline waiting for a person keeps an executor busy, and a few forgotten approvals can stall everyone. The stage timeout aborts the wait. Because stages may then run on different machines, pass built files with `stash` or an artifact repository instead of assuming the workspace is still there.
== takeaways
### In production
Set a timeout on every pipeline so a hung step releases its executor.

@@ jenkins-cicd-zero-hero-m03-shared-libraries
== concepts
### How it works: fetched at the start of each build
When a pipeline names a library, the controller checks it out at the requested version for that build and compiles it alongside the Jenkinsfile. Files in `vars/` become global variables named after the file. A trusted global library runs with the controller's full privileges, so write access to its repository is effectively administrator access to Jenkins and deserves the same review rules.
== walkthrough
### A second example: change the library without breaking jobs
Work on a branch, then point one pilot job at it:

```groovy
@Library('ci-lib@fix-docker-tag') _
```

This works only if the library's configuration allows the default version to be overridden. Validate inputs in the step so callers get a useful message:

```groovy
// vars/standardBuild.groovy
def call(Map cfg = [:]) {
  if (!cfg.image) { error 'standardBuild: "image" is required' }
  sh 'make test'
  withEnv(["IMAGE=${cfg.image}"]) {
    sh 'docker build -t "$IMAGE" .'
  }
}
```

Passing the value through the environment keeps the shell script single quoted, so a caller's string is not pasted into the command text. Release with a new tag (`v3`) when behaviour changes, and move an existing tag only for compatible fixes.
== pitfalls
### Troubleshooting: the old library code keeps running
A rebuild still behaves like last week's version when the job pins a tag or commit that was not moved. The top of the console log shows which revision of the library was checked out; read it before debugging the Groovy, and check for a second library of the same name configured on a folder.

@@ jenkins-cicd-zero-hero-m04-credentials-and-secrets
== concepts
### How it works: encrypted at rest, plain during a step
Secrets are stored in Jenkins' XML files encrypted with keys kept in `JENKINS_HOME/secrets`. When a binding block starts, the value is decrypted and offered to the processes of that block as an environment variable or a temporary file, then removed afterwards. Any command running inside the block can read it, including build tools and third-party scripts, so keep the block as small as the one command that needs it.
== walkthrough
### A second example: a file credential with a narrow scope
```groovy
stage('Deploy staging') {
  steps {
    withCredentials([file(credentialsId: 'kubeconfig-staging', variable: 'KUBECONFIG')]) {
      sh 'kubectl apply -f k8s/'
    }
  }
}
```

`KUBECONFIG` holds the path of a temporary copy, which `kubectl` reads by itself. Store the credential in the team's folder, not globally, so other teams' jobs cannot request the ID, and give the service account in that file rights only in the staging namespace.

If a secret was interpolated with double quotes, Jenkins prints a warning in the build log. Fix the quoting, then rotate the value, because the old console output still exists in the build history.

@@ jenkins-cicd-zero-hero-m05-multibranch-and-pr-builds
== concepts
### How it works: indexing creates the jobs
The branch source asks the Git host for branches and pull requests, triggered by webhooks or a periodic scan, and creates a job for each one containing a Jenkinsfile. For a pull request it can build the head commit alone or merged with the current target; the merged form is closer to what `main` will become. For contributors who are not trusted, the Jenkinsfile is taken from the target branch, so their pull request cannot rewrite the pipeline.
== walkthrough
### A second example: different work for pull requests and main
```groovy
options { disableConcurrentBuilds(abortPrevious: true) }
stages {
  stage('Test') { steps { sh 'make test' } }
  stage('Preview') {
    when { changeRequest target: 'main' }
    steps { sh './preview.sh' }
  }
  stage('Publish') {
    when { branch 'main' }
    steps { sh './publish.sh' }
  }
}
```

A second push cancels the older run of that branch or pull request, saving executors. The two scripts are your own. Remember that the tests themselves still execute the contributor's code, so keep credentials out of the stages that run for pull requests.
== pitfalls
### Troubleshooting: the pull request status never turns green
The Git host waits for a check that Jenkins does not report under that name, or the webhook never arrived. Check the repository's webhook delivery log, then the multibranch project's scan log, which says for each branch whether it was found and why it was skipped. Required check names must match exactly what the plugin publishes.

@@ jenkins-cicd-zero-hero-m06-docker-and-kubernetes-agents
== concepts
### How it works: a pod per build
The Kubernetes plugin asks the cluster for a pod built from the template, waits for its `jnlp` container to connect back as a temporary agent, runs the steps and deletes the pod. All containers in the pod share the workspace, and `container('name')` chooses which one executes a step. Each build pays for scheduling and image pulls, which is the trade against always having a clean machine.
== walkthrough
### A second example: a pod with limits
```groovy
agent {
  kubernetes {
    yaml '''
      spec:
        containers:
        - name: python
          image: python:3.12-slim
          command: ["sleep"]
          args: ["infinity"]
          resources:
            requests: {cpu: "500m", memory: "512Mi"}
            limits: {memory: "1Gi"}
    '''
  }
}
stages {
  stage('Test') {
    steps { container('python') { sh 'pip install -r requirements.txt && pytest -q' } }
  }
}
```

The `sleep` keeps the container alive so steps can be run in it. A build killed with exit code 137 has usually hit its memory limit. Without requests the scheduler packs pods too tightly and builds become slow and erratic.
== pitfalls
### Troubleshooting: the agent pod appears and disappears repeatedly
The build stays queued while pods are created and deleted. The `jnlp` container cannot connect back to the controller: read its log before the pod is removed. Typical causes are a Jenkins URL that is not resolvable from inside the cluster, a network policy blocking the connection, or an overridden `jnlp` container whose command replaces the agent's own start-up.

@@ jenkins-cicd-zero-hero-m07-quality-gates-and-artifacts
== concepts
### How it works: build result and what changes it
Each run carries one result that can only get worse: success, unstable, failure or aborted. A non-zero shell exit fails the step; `junit` reading failed tests marks the run unstable and lets later stages continue unless you add `options { skipStagesAfterUnstable() }`. Archived files are copied back to the controller, which is convenient for small reports and expensive for large binaries.
== walkthrough
### A second example: a pipe that hides a failure
`sh 'make test | tee test.log'` succeeds even when the tests fail, because the pipeline's exit status is that of `tee`. Use bash with `pipefail`:

```groovy
stage('Test') {
  steps {
    sh '''#!/bin/bash
      set -euo pipefail
      make test | tee test.log
    '''
  }
  post {
    always {
      archiveArtifacts artifacts: 'test.log', allowEmptyArchive: true
      junit 'reports/*.xml'
    }
  }
}
```

Publishing inside `post { always }` keeps the evidence when the step fails, which is when you need it. Do not set `allowEmptyResults` for tests: a missing report should be noticed.
== pitfalls
### Troubleshooting: "No test report files were found"
The tests may not have run at all, or wrote their XML elsewhere. The pattern is relative to the workspace of the agent running that stage, so a report produced in a container directory that is not mounted, or in a subfolder, is not seen. List the files with `sh 'ls -R reports'` in the same stage and correct the path.

@@ jenkins-cicd-zero-hero-m08-backup-and-ha-controllers
== concepts
### How it works: a controller is its home directory
Jenkins keeps configuration as XML files, job and build records as directories and secrets as key files under one path, and holds much of it in memory while running. That is why two controllers cannot safely share a home, and why a copy taken during heavy writing can be inconsistent. Workspaces and caches can be rebuilt and need no backup; configuration, secrets and the build history you care about do.
== walkthrough
### Worked decision: keep the key apart from the archive
The archive above holds both encrypted credentials and the key to them. To reduce what a stolen backup gives away, leave out the key file:

```bash
tar --exclude=workspace --exclude=caches --exclude=secrets/master.key -czf jenkins-home.tgz -C /var/lib/jenkins .
```

Store `secrets/master.key` once, in a password manager or secrets vault, since it does not change in normal operation. A restore then needs two things, and the drill must include both. The other files in `secrets/` stay in the archive.

For recovery time, compare the two routes: unpacking a large home restores history but carries old problems with it; rebuilding from an image, a plugin list and Configuration as Code is clean and repeatable but loses build records unless they were saved separately.

@@ jenkins-cicd-zero-hero-m09-plugin-security
== concepts
### How it works: plugins run inside the controller
A plugin is code loaded into the controller's Java process with access to everything it has, including stored credentials. There is no per-plugin permission boundary, and the script sandbox restricts pipeline scripts, not plugins. Installing one is closer to adding a library to a privileged server than installing a browser extension.
== walkthrough
### A second example: check a plugin list before upgrading
```bash
jenkins-plugin-cli --plugin-file plugins.txt --no-download --available-updates
```

It lists newer releases and, by default, known security warnings for the plugins you asked for. Run it inside the same image version you deploy, since compatible plugin releases depend on the core version. Then build the image from a pinned list:

```dockerfile
FROM jenkins/jenkins:<lts-version>-jdk21
COPY plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt
```

Fill in the exact release you tested. Deploy it to a staging controller, run a few representative pipelines and only then promote. If an advisory has no fixed version, decide whether to disable the plugin, restrict who can reach the affected feature, or replace it, and write the decision down with a review date.
== pitfalls
### Troubleshooting: the controller will not start after an update
The log names a plugin that requires a newer Jenkins core or a missing dependency. Go back to the previous image together with a backup of the plugin directory, then upgrade the set as a whole. Mixing manual UI updates with an image-built list is a common cause, because the two sources disagree about versions.

@@ jenkins-cicd-zero-hero-m10-enterprise-jenkins-ops
== concepts
### How it works: what one controller has to carry
Scheduling, the web interface, pipeline execution state, plugins and configuration all live in one Java process. Adding agents raises build capacity but not controller capacity: more jobs mean more heap use, more disk writes and a longer queue of work for that process. When one controller becomes slow or risky to change, organisations split by team or domain and manage the controllers from the same code.
== walkthrough
### A second example: retention as code
```groovy
options {
  buildDiscarder(logRotator(numToKeepStr: '30', artifactNumToKeepStr: '5'))
  timeout(time: 30, unit: 'MINUTES')
}
```

Putting this in the shared library's pipeline makes it the default for every team, and stops both unlimited history and hung builds. Releases that auditors need should be exported to an artifact repository, not protected by keeping every build.
== pitfalls
### Troubleshooting: the queue grows while agents look idle
Read the `why` text of a queued item first. Common causes are a label that only an offline node has, a `lock` or disabled concurrent builds holding the job, or a controller too busy to schedule. In the last case check heap and disk on the controller and look at the thread dump page for many threads blocked on the same operation, which often points at one plugin or a slow network filesystem under `JENKINS_HOME`.
== takeaways
### In production
Give each folder a named owning team.

@@ mysql-dba-zero-hero-m01-installation-and-mysql-client
== concepts
### How it works: one server process, one session per connection
`mysqld` owns the data directory and serves every connection with its own session, normally on its own thread. Each session has its own settings, open transaction and temporary tables, while the storage engine's caches and logs are shared by all. At start-up the server reads option files in a fixed order, so a later file overrides an earlier one, which explains many "my setting is ignored" reports.
== walkthrough
### A second example: find where a setting came from
```sql
SELECT v.VARIABLE_NAME, g.VARIABLE_VALUE, v.VARIABLE_SOURCE, v.VARIABLE_PATH
FROM performance_schema.variables_info v
JOIN performance_schema.global_variables g USING (VARIABLE_NAME)
WHERE v.VARIABLE_NAME IN ('max_connections', 'bind_address');
```

`VARIABLE_SOURCE` says whether the value is compiled in, came from a named option file, was set at run time or was saved with `SET PERSIST`, and `VARIABLE_PATH` names the file.

A value changed with `SET GLOBAL` disappears at the next restart, and existing sessions keep their old session copy of many variables, so reconnect before judging the effect. Use `SET PERSIST` when the change should survive, and record it, because a persisted value overrides what someone later edits in `my.cnf`.

@@ mysql-dba-zero-hero-m02-schemas-engines-and-charset
== concepts
### How it works: pages, keys and comparisons
InnoDB stores each table as a B-tree of 16 KB pages ordered by the primary key. A random key such as a text UUID scatters inserts across the tree, splitting pages and widening every secondary index, because each of those carries the key. The collation is used whenever strings are compared or sorted, including by unique indexes, so it decides what counts as a duplicate.
== walkthrough
### A second example: collation decides what is unique
With the default `utf8mb4_0900_ai_ci`, the unique index on `email` treats `Dana@example.com` and `dana@example.com` as the same value, and also ignores accents. That is usually right for email and wrong for case-sensitive tokens. Choose per column:

```sql
ALTER TABLE customers ADD COLUMN api_token VARCHAR(64)
  CHARACTER SET ascii COLLATE ascii_bin UNIQUE;
```

To fix an old table that cannot hold emoji, `ALTER TABLE t CONVERT TO CHARACTER SET utf8mb4` rewrites it. Plan it like any rebuild: it takes time and space, and long indexed columns can then exceed the key length limit. The client connection must use `utf8mb4` too, or text is converted on the way in and damaged before the table sees it.

@@ mysql-dba-zero-hero-m03-indexes-and-query-optimization
== concepts
### How it works: two B-tree lookups
A secondary index is a separate B-tree sorted by its columns, with the primary key stored in each entry. MySQL walks to the first matching entry, reads forward, and for each one looks up the full row in the clustered index. When many rows match, those repeated lookups can cost more than one sequential scan, so the optimizer may rightly ignore the index. A covering index avoids the second step.
== walkthrough
### A second example: let the index do the sorting
```sql
EXPLAIN SELECT created_at FROM orders
WHERE customer_id = 42 ORDER BY created_at DESC LIMIT 10;
```

With the index on `(customer_id, created_at)`, the entries for one customer are already in date order. MySQL reads ten of them backwards and stops; `Extra` shows `Using index` and no `Using filesort`.

Change the condition to `customer_id IN (42, 43)` and the combined rows are no longer in one order, so a sort returns. Change it to a range such as `customer_id > 42` and `created_at` can no longer narrow or order the result. Test with realistic data volumes: on a table with a hundred rows the plan tells you nothing about production.

@@ mysql-dba-zero-hero-m04-replication:-async-and-semi-sync
== concepts
### How it works: three jobs on two servers
The source has a thread that streams binary log events to each replica. On the replica a receiver (I/O) thread writes them to the relay log, and applier (SQL) threads execute them. Semi-synchronous replication adds an acknowledgement after the event reaches a replica's relay log. It does not mean the replica has applied it, so a read there can still be behind.
== walkthrough
### A second example: enable semi-sync and verify it
```sql
-- on the source
INSTALL PLUGIN rpl_semi_sync_source SONAME 'semisync_source.so';
SET PERSIST rpl_semi_sync_source_enabled = ON;
-- on the replica
INSTALL PLUGIN rpl_semi_sync_replica SONAME 'semisync_replica.so';
SET PERSIST rpl_semi_sync_replica_enabled = ON;
STOP REPLICA IO_THREAD; START REPLICA IO_THREAD;
```

Illustrative output (not captured from a live system):

```bash
$ mysql -N -e "SHOW GLOBAL STATUS LIKE 'Rpl_semi_sync_source_status'"
Rpl_semi_sync_source_status	ON
```

`OFF` means the source has fallen back to asynchronous, by default after 10 seconds without an acknowledgement. Alert on it, because commits keep succeeding and nothing else looks wrong.
== pitfalls
### Troubleshooting: the replica stops after the source purged logs
The receiver reports that required binary logs have been purged. The replica was offline longer than the retention period, so the missing transactions cannot be fetched. Rebuild it from a fresh backup, and set retention longer than the longest outage you expect to survive.

@@ mysql-dba-zero-hero-m05-backups-with-mysqldump-and-binlog
== concepts
### How it works: a snapshot plus an ordered change stream
`--single-transaction` opens a repeatable-read transaction and reads every InnoDB table as of that moment, while writes continue. The binary log holds committed changes in order, each at a numbered position. Recovery loads the snapshot and then replays events from the snapshot's position up to just before the unwanted one.
== walkthrough
### A second example: locate the mistake in the log
Row events are encoded, so decode them while looking:

```bash
mysqlbinlog --base64-output=DECODE-ROWS --verbose binlog.000007 | grep -B8 -m1 'DELETE FROM `shop`.`orders`'
```

Illustrative output (not captured from a live system):

```bash
$ mysqlbinlog --base64-output=DECODE-ROWS --verbose binlog.000007 | grep -E '^# at|DELETE FROM' | head -2
# at 48213
### DELETE FROM `shop`.`orders`
```

Then replay with `--stop-position` set to the position where that transaction starts, which is earlier than the row event itself; read upwards to its GTID or `BEGIN`. A position is exact, whereas a stop time can include or miss statements committed within the same second.

@@ mysql-dba-zero-hero-m06-users-grants-and-least-privilege
== concepts
### How it works: authenticate, then check each statement
At connection time the server picks the single account row that matches the user name and client host, preferring the most specific host, and verifies the password for that row. Afterwards each statement is checked against global, schema, table and column grants plus active roles. `SELECT USER(), CURRENT_USER()` shows both what you claimed and which account actually matched.
== walkthrough
### A second example: a reporting account that cannot do harm
```sql
CREATE USER 'report'@'10.0.%' IDENTIFIED BY 'change-me'
  REQUIRE SSL
  FAILED_LOGIN_ATTEMPTS 5 PASSWORD_LOCK_TIME 1;
GRANT SELECT (id, customer_id, created_at) ON shop.orders TO 'report'@'10.0.%';
```

Illustrative output (not captured from a live system):

```bash
$ mysql -N -e "SHOW GRANTS FOR 'report'@'10.0.%'"
GRANT USAGE ON *.* TO `report`@`10.0.%`
GRANT SELECT (`created_at`, `customer_id`, `id`) ON `shop`.`orders` TO `report`@`10.0.%`
```

With column grants, `SELECT *` fails for this account, which is the intent. `USAGE` means no privilege beyond connecting. For many columns a view is easier to maintain than a long list. Point heavy reports at a replica so they cannot slow the source.
== pitfalls
### Troubleshooting: access denied although the grant exists
You granted rights to `'shop_app'@'10.0.%'`, but the connection matched a different account row, for example one for a specific host name. Run `SELECT CURRENT_USER()` from the failing client and compare it with `SHOW GRANTS` for exactly that account.

@@ mysql-dba-zero-hero-m07-innodb-tuning-and-buffer-pool
== concepts
### How it works: changes go to the log first
A change modifies pages in the buffer pool and records itself in the redo log; the data files are updated later. After a crash the server replays the redo log. The pool keeps a list ordered by use, and new pages enter part way down, so that one large table scan does not immediately push out the pages your application reads all day.
== walkthrough
### A second example: measure the miss rate over an interval
Illustrative output (not captured from a live system):

```bash
$ mysql -N -e "SHOW GLOBAL STATUS WHERE Variable_name IN ('Innodb_buffer_pool_read_requests','Innodb_buffer_pool_reads')"
Innodb_buffer_pool_read_requests	2000000000
Innodb_buffer_pool_reads	4000000
```

That is 0.2 percent since start-up. Counters accumulate from the last restart, so sample twice, a few minutes apart under normal load, and divide the differences: a problem that started today is invisible in a month-long average.

If misses are high, check whether a query is scanning far more than it returns before buying memory. Resizing the pool online works in chunks, and the server rounds your value to a multiple of the chunk size times the number of instances, so read the variable back.

@@ mysql-dba-zero-hero-m08-proxysql-and-connection-routing
== concepts
### How it works: the path of one query
The application connects to ProxySQL (port 6033 by default) as if it were MySQL. ProxySQL authenticates it against `mysql_users`, matches the query against the rules to choose a hostgroup, takes an idle backend connection from the pool and relays the result. A transaction can be pinned to the hostgroup where it began with the user's `transaction_persistent` setting, so its reads see its own writes.
== walkthrough
### A second example: follow a promotion and protect readers
```sql
INSERT INTO mysql_replication_hostgroups (writer_hostgroup, reader_hostgroup, comment)
VALUES (10, 20, 'shop');
UPDATE mysql_servers SET max_replication_lag = 5 WHERE hostgroup_id = 20;
LOAD MYSQL SERVERS TO RUNTIME; SAVE MYSQL SERVERS TO DISK;

SELECT hostgroup, count_star, digest_text
FROM stats_mysql_query_digest ORDER BY sum_time DESC LIMIT 5;
```

The monitor watches `read_only`: a writable server moves to group 10 and a read-only one to 20. It needs a monitoring account configured on the backends. A replica more than five seconds behind is temporarily taken out of rotation. ProxySQL does not promote anything itself; a failover tool or a person does that. Two writable servers would both be treated as writers, so keep replicas `super_read_only`.

@@ mysql-dba-zero-hero-m09-monitoring-with-performance_schema
== concepts
### How it works: in-memory instruments and summaries
Instrumentation points in the server emit timing events, and configurable consumers keep the current ones, a short history and running summaries in memory. The summaries by statement digest are what `sys` ranks. Nothing is written to disk, so a restart clears the totals; a monitoring system must sample them regularly to show trends.
== walkthrough
### A second example: find who holds the metadata lock
Illustrative output (not captured from a live system):

```bash
$ mysql -e "SELECT waiting_pid, blocking_pid, waiting_query FROM sys.schema_table_lock_waits LIMIT 1"
+-------------+--------------+----------------------------------------+
| waiting_pid | blocking_pid | waiting_query                          |
+-------------+--------------+----------------------------------------+
|          91 |           57 | ALTER TABLE orders ADD COLUMN note ... |
+-------------+--------------+----------------------------------------+
```

Session 57 is often idle with an open transaction, holding the lock after a finished `SELECT`. Ending or committing it releases the queue. Before running schema changes, set a short `lock_wait_timeout` in that session, so the `ALTER` gives up and lets other queries through instead of blocking them for hours.
== pitfalls
### Troubleshooting: the statement summary looks empty or short
Totals start again at every restart, and they can be cleared by truncating the summary table. Check the server's uptime before concluding that a query is rare, and compare two samples taken during the busy period.

@@ mysql-dba-zero-hero-m10-galera---group-replication-intro
== concepts
### How it works: agree on order, then certify
A node executes a transaction locally, and at commit sends its set of changed row keys to the group. The group delivers these in the same order everywhere, and every member runs the same test against earlier, concurrent changes, so all reach the same accept or reject decision. Applying on other members happens after that, so a read elsewhere can briefly be stale unless you ask for stronger consistency.
== walkthrough
### Worked decision: check health and suitability
Illustrative output (not captured from a live system):

```bash
$ mysql -N -e "SELECT member_host, member_state, member_role FROM performance_schema.replication_group_members"
db1	ONLINE	PRIMARY
db2	ONLINE	SECONDARY
db3	ONLINE	SECONDARY
```

Three members tolerate one failure; five tolerate two. A group spread over two sites does not survive losing the site that holds the majority, so place a third member elsewhere.

Before adopting it, check the application: every table needs a primary key, tables must be InnoDB, large bulk transactions are a poor fit, and commits pay the network round trip. If occasional loss of the last transactions is acceptable, plain replication with a tested failover is simpler to operate.

@@ opentelemetry-zero-hero-m01-signals-spans-and-context
== concepts
### How it works: context in the process, headers between processes
Inside a service the SDK keeps the current span in a context that follows the running request, so a new span finds its parent without being told. Before an outgoing call a propagator writes that identity into headers, and the receiving side reads it back. Each service exports only its own spans, independently and possibly out of order. The backend assembles the tree afterwards from the shared trace ID and parent span IDs, so one missing exporter leaves a hole.
== walkthrough
### A second example: carry context through a queue
No library knows where your own message format keeps headers, so propagate by hand when instrumentation does not cover the client.

```python
from opentelemetry import trace
from opentelemetry.propagate import inject, extract
tracer = trace.get_tracer("shop")

def publish(queue, order):
    with tracer.start_as_current_span("send orders", kind=trace.SpanKind.PRODUCER):
        headers = {}
        inject(headers)
        queue.put({"headers": headers, "body": order})

def consume(message):
    ctx = extract(message["headers"])
    with tracer.start_as_current_span("process orders", context=ctx, kind=trace.SpanKind.CONSUMER):
        handle(message["body"])
```

The queue object and `handle` are your own code. For a worker that processes many messages in one batch, a single parent is wrong; give the batch span links to each message's context instead.

@@ opentelemetry-zero-hero-m02-instrumenting-an-application
== concepts
### How it works: API, SDK and batch export
Your code and libraries call the API, which is deliberately empty by itself. The SDK, configured once at start-up, supplies a tracer provider that samples spans, a processor that queues finished ones and an exporter that sends them. Zero-code instrumentation performs that set-up for you and wraps library functions before your application imports them, which is why the process is started through `opentelemetry-instrument`.
== walkthrough
### A second example: record a failure you handle yourself
An exception that leaves a `with` span block is recorded and marks the span as an error. One that you catch is invisible unless you say so:

```python
from opentelemetry.trace import Status, StatusCode

with tracer.start_as_current_span("charge_card") as span:
    try:
        gateway.charge(order)
    except TimeoutError as exc:
        span.record_exception(exc)
        span.set_status(Status(StatusCode.ERROR, "payment timeout"))
        queue_for_retry(order)
```

`gateway` and `queue_for_retry` are your code. Without those two calls the trace shows a successful, slow charge. With pre-forking servers such as Gunicorn, initialise the SDK in each worker after the fork (the `post_fork` hook), because the batch processor's background thread does not survive forking.

@@ opentelemetry-zero-hero-m03-the-collector-pipeline
== concepts
### How it works: order inside a pipeline
Data flows from the receivers through the processors in the listed order and is then handed to every exporter. When `memory_limiter` is over its limit it refuses new data, and a well-behaved sender retries, which pushes back pressure to the source instead of letting the process die. Each exporter has its own sending queue and retry settings, held in memory unless you configure persistent storage.
== walkthrough
### A second example: drop noise and remove a secret
```yaml
processors:
  filter/health:
    error_mode: ignore
    trace_conditions:
      - 'span.attributes["url.path"] == "/healthz"'
  attributes/scrub:
    actions:
      - {key: http.request.header.authorization, action: delete}
service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [memory_limiter, filter/health, attributes/scrub, batch]
      exporters: [otlp]
```

Merge this into the full file; both processors ship in the contrib distribution. `trace_conditions` needs a recent release; older ones use the `traces.span` form, which is now deprecated. Filtering before batching avoids work on spans you discard. Check the attribute names your SDK really emits with the `debug` exporter at `verbosity: detailed`, since a rule for the wrong name silently does nothing. Removing secrets here is a safety net; the better fix is not recording them.

@@ opentelemetry-zero-hero-m04-sampling
== concepts
### How it works: where each decision is made
A ratio sampler derives its choice from the trace ID, so the result is repeatable, and records it in the `sampled` flag of `traceparent`, which parent-based samplers downstream obey. A tail sampler instead buffers spans by trace ID, waits `decision_wait` after first seeing a trace, evaluates its policies and then forwards or discards the whole buffer. Spans arriving much later may be treated separately.
== walkthrough
### Worked decision: size and route a tail sampling tier
At 500 new traces per second and a 10 second wait, about 5,000 traces are in memory at once. At 20 spans of roughly 1 KB each that is around 100 MB before overhead, and it doubles if traffic or the wait doubles. The limit on buffered traces is `num_traces` (50,000 by default); if it is too small, traces are evicted before a decision.

With more than one sampling Collector, add a first tier that routes by trace ID:

```yaml
exporters:
  loadbalancing:
    routing_key: traceID
    protocol:
      otlp:
        tls: {insecure: true}
    resolver:
      dns: {hostname: otel-sampler-headless}
```

Scaling the second tier moves some trace IDs to another member, so expect a few split traces during changes.

@@ opentelemetry-zero-hero-m05-metrics-and-log-correlation
== concepts
### How it works: aggregate first, then export
A measurement does not leave the process by itself. The SDK adds it to a running total for that combination of attribute values and exports the totals periodically (every 60 seconds by default). The number of series is the product of the attribute values, so five routes, four status classes and three regions give 60, while adding a user ID gives one per user. Exemplars can attach a sample trace ID to a metric bucket.
== walkthrough
### A second example: buckets that match seconds
The default histogram boundaries run from 0 to 10,000 and suit milliseconds. Recording seconds puts nearly every request in the lowest buckets, so percentiles are meaningless. Set a view when building the provider:

```python
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.view import View, ExplicitBucketHistogramAggregation

view = View(instrument_name="shop.checkout.duration",
            aggregation=ExplicitBucketHistogramAggregation(
                [0.05, 0.1, 0.25, 0.5, 1, 2, 5]))
provider = MeterProvider(metric_readers=[reader], views=[view])
```

`reader` is your configured metric reader. Put a boundary exactly at your objective, for example 0.5, so "share of requests under half a second" is a direct count and not an estimate between two edges.

@@ opentelemetry-zero-hero-m06-finding-why-telemetry-is-missing
== concepts
### How it works: every hop can drop quietly
Telemetry is designed never to break the application, so failures are logged and the data is discarded. In the SDK, finished spans wait in a bounded queue (2,048 by default); when export cannot keep up, new ones are dropped. A Collector exporter retries for a limited time and also has a bounded queue. That is why counters of refused and failed data matter more than the absence of errors in the application.
== walkthrough
### A second example: the endpoint that looks right
An application uses OTLP over HTTP and nothing arrives. Two variables behave differently:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318
export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://otel-collector:4318/v1/traces
```

With the general variable the SDK appends `/v1/traces` itself. The signal-specific one is used exactly as written, so leaving the path off gives 404, and adding the path to the general one produces it twice. Pointing an HTTP exporter at port 4317 fails as well.

To separate the application from the pipeline, send known-good traffic with `telemetrygen traces --otlp-insecure --otlp-endpoint otel-collector:4317 --traces 5`. If those appear in the backend, the fault is in the application's configuration or sampling.

@@ postgresql-dba-zero-hero-m01-installation-and-psql-essentials
== concepts
### How it works: processes and shared memory
The main server process accepts a connection and forks a backend dedicated to it. All backends share a buffer cache and coordinate through shared memory, while background processes write checkpoints, flush the write-ahead log and run autovacuum. Because each session is a process, a crash or a runaway query is visible in the operating system with its own PID, the same one `pg_stat_activity` shows.
== walkthrough
### A second example: why a new pg_hba.conf line is ignored
Rules in `pg_hba.conf` are read top to bottom and the first one matching the connection type, database, user and address decides. A broad earlier line shadows a later, more specific one, and there is no fall-through after a failed password.

```sql
SHOW hba_file;
SELECT line_number, type, database, user_name, address, auth_method, error
FROM pg_hba_file_rules ORDER BY line_number;
SELECT pg_reload_conf();
```

The view parses the file as it is on disk, so a non-empty `error` column shows a typo before you reload. Put narrow rules above general ones, prefer `scram-sha-256` to `trust`, and test with `psql -h` from the client's machine, since a local socket connection matches different rules from a TCP one.

@@ postgresql-dba-zero-hero-m02-schemas-types-and-constraints
== concepts
### How it works: constraints are checked by the server
Primary key and unique constraints are enforced by a unique B-tree index, which is what makes two concurrent inserts of the same value safe: one waits and then fails. A `SELECT` followed by an `INSERT` in application code cannot give that guarantee. In a unique column, NULLs are distinct from each other by default; PostgreSQL 15 adds `UNIQUE NULLS NOT DISTINCT` when only one should be allowed.
== walkthrough
### A second example: no double bookings
"Two reservations of one room must not overlap" cannot be written as a unique constraint. An exclusion constraint can:

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE TABLE bookings (
  room_id int NOT NULL,
  during  tstzrange NOT NULL,
  EXCLUDE USING gist (room_id WITH =, during WITH &&)
);
INSERT INTO bookings VALUES (1, '[2027-03-01 10:00+00, 2027-03-01 11:00+00)');
INSERT INTO bookings VALUES (1, '[2027-03-01 10:30+00, 2027-03-01 12:00+00)');
```

The second insert fails with `conflicting key value violates exclusion constraint`. The `[)` bounds include the start and exclude the end, so a meeting starting at 11:00 is allowed. The rule holds for every client, including scripts that never heard of it.

@@ postgresql-dba-zero-hero-m03-indexes-and-explain-plans
== concepts
### How it works: the planner estimates, then chooses
For each query the planner considers several ways to run it, estimates their cost from table sizes and the column statistics gathered by `ANALYZE` (visible in `pg_stats`), and picks the cheapest. A sequential scan reads pages in order, while an index scan jumps around the table, which the settings price higher. So the best plan changes as data grows or as the value searched for becomes common.
== walkthrough
### A second example: index only the rows you ask for
A worker repeatedly fetches the oldest unprocessed orders, which are a tiny share of the table. Assume the table has a `processed_at` column.

```sql
CREATE INDEX CONCURRENTLY orders_pending_idx
  ON orders (created_at) WHERE processed_at IS NULL;

EXPLAIN (ANALYZE, BUFFERS)
SELECT id FROM orders WHERE processed_at IS NULL ORDER BY created_at LIMIT 10;
```

The partial index stays small, returns rows already in order and is not touched by updates to old, processed orders that were never in it. The query's condition must imply the index condition, or the index cannot be used. `BUFFERS` shows how many pages were read, a steadier measure than timing on a busy machine.

@@ postgresql-dba-zero-hero-m04-transactions-mvcc-and-locks
== concepts
### How it works: row versions and snapshots
Each row version records the transaction that created it and the one that deleted or replaced it. A snapshot says which transactions count as committed, so each reader picks the version visible to it without locking. An `UPDATE` writes a new version and leaves the old one for snapshots that may still need it, to be cleaned up later by vacuum.
== walkthrough
### A second example: the lost update
Two sessions read a balance of 100, each subtracts 30 in application code and writes 70. One withdrawal vanished, with no error under Read Committed. Three fixes:

```sql
UPDATE accounts SET balance = balance - 30 WHERE id = 1 AND balance >= 30;

BEGIN;
SELECT balance FROM accounts WHERE id = 1 FOR UPDATE;
-- decide in the application, then UPDATE
COMMIT;
```

The first is best when the rule fits one statement; check that one row was updated. `FOR UPDATE` makes the second session wait for the first. The third option is `REPEATABLE READ` or `SERIALIZABLE`, where the loser receives a serialization error (SQLSTATE `40001`) and the application must retry the whole transaction. Without retry code, stronger isolation just turns silent errors into failed requests.

@@ postgresql-dba-zero-hero-m05-replication-and-streaming-standby
== concepts
### How it works: positions in the log
A sender process on the primary streams WAL records to a receiver on the standby, which writes them to disk and a startup process replays them. Every record has a log sequence number (LSN). Comparing the primary's current LSN with the standby's sent, flushed and replayed positions shows where a delay is: network, standby disk or replay.
== walkthrough
### A second example: measure lag in bytes and bound slot growth
```sql
SELECT application_name,
       pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)) AS behind
FROM pg_stat_replication;

ALTER SYSTEM SET max_slot_wal_keep_size = '50GB';
SELECT pg_reload_conf();
```

Bytes are more informative than a time lag on an idle system. The limit is a deliberate choice: an abandoned slot can no longer fill the primary's disk, but a standby that falls further behind loses its slot and must be rebuilt or fed from an archive. Size it from your WAL rate and the longest outage you want to survive.

With synchronous replication and only one standby, losing that standby makes commits wait. Two candidates with `synchronous_standby_names = 'ANY 1 (s1, s2)'` avoid that.

@@ postgresql-dba-zero-hero-m06-backups-with-pg_dump-and-pitr
== concepts
### How it works: base copy plus replay
A base backup taken from a running server is internally inconsistent on its own, since pages change while being copied. Replaying the WAL generated during and after the copy makes it consistent, and continuing to replay moves it forward to the chosen target. That requires an unbroken chain of WAL segments from the start of the backup.
== walkthrough
### A second example: check that the chain is being archived
Illustrative output (not captured from a live system):

```bash
$ psql -At -c "SELECT archived_count, failed_count, last_archived_wal FROM pg_stat_archiver;"
5821|0|0000000100000012000000BD
```

A rising `failed_count` or a `last_archived_wal` that stops changing means the recovery window has stopped advancing, and WAL is piling up on the primary. A typical local example is `archive_command = 'test ! -f /mnt/archive/%f && cp %p /mnt/archive/%f'`; the test refuses to overwrite an existing file. Production setups copy off the machine and usually use a dedicated backup tool.

When recovery reaches the target it pauses by default. Inspect the data, then run `SELECT pg_wal_replay_resume();` to finish, or set an earlier target and restore again.

@@ postgresql-dba-zero-hero-m07-connection-pooling-and-pgbouncer
== concepts
### How it works: many clients, few backends
PgBouncer is a lightweight single process that speaks the PostgreSQL protocol on both sides. It authenticates the client, and in transaction mode attaches an idle server connection when a transaction begins and detaches it at commit or rollback. When none is free the client waits in a queue, which protects the database from a burst that it would otherwise try to run all at once.
== walkthrough
### Worked decision: size the pools
Three services each use their own database user against one database, with `default_pool_size = 20`. That is three pools, up to 60 server connections, regardless of whether there are 30 or 300 application instances. Keep the total below `max_connections` with room for replication, monitoring and administrators.

Then watch `cl_waiting` and `maxwait` in `SHOW POOLS`. If clients wait while the database CPU is low, look for transactions held open during HTTP calls before enlarging the pool. If CPU is already saturated, a bigger pool makes every query slower.

Code that uses `LISTEN`, session advisory locks or temporary tables kept across transactions needs session mode, or its own direct connection.

@@ postgresql-dba-zero-hero-m08-vacuum-bloat-and-autovacuum-tuning
== concepts
### How it works: what one vacuum pass does
Vacuum scans the pages not already marked all-visible, collects dead row locations, removes the matching index entries, then frees the space in the table and updates the free space and visibility maps. New rows can reuse that space. It may only remove versions that no snapshot anywhere can still see, so one old transaction holds back cleanup in every table of the database.
== walkthrough
### A second example: calculate when autovacuum starts
The threshold is `autovacuum_vacuum_threshold` (50) plus the scale factor (0.2) times the estimated row count. A 10 million row table is therefore vacuumed after about 2,000,050 dead rows. For a heavily updated table that is hours of accumulated bloat:

```sql
ALTER TABLE sessions SET (
  autovacuum_vacuum_scale_factor = 0.01,
  autovacuum_vacuum_threshold = 1000,
  fillfactor = 80
);
```

The lower values trigger smaller, more frequent passes. `fillfactor` leaves free space in newly written pages so an update can often stay on the same page; if no indexed column changed, index entries then need no update at all. The price is a somewhat larger table.

@@ postgresql-dba-zero-hero-m09-monitoring-with-pg_stat-views
== concepts
### How it works: live state and accumulated counters
Two kinds of information look alike. `pg_stat_activity` is a picture of this instant: who is running or waiting now. Views such as `pg_stat_user_tables` and `pg_stat_statements` are running totals since the last reset. Use the first during an incident and samples of the second to see trends and compare before with after.
== walkthrough
### A second example: what is everyone waiting for?
```sql
SELECT wait_event_type, wait_event, state, count(*)
FROM pg_stat_activity
WHERE backend_type = 'client backend'
GROUP BY 1, 2, 3 ORDER BY 4 DESC;
```

Read it by state. An `idle` session waiting on `ClientRead` is normal. Many `active` sessions on a `Lock` event point to one blocker; `IO` events point to storage or a query reading far too much. Active rows with no wait event are running on CPU, and more of them than there are cores means the server is saturated.

To find indexes that only cost writes, list those with `idx_scan = 0` in `pg_stat_user_indexes`, after checking how long the counters have been collecting and whether a standby uses them.

@@ postgresql-dba-zero-hero-m10-high-availability-patroni-patterns
== concepts
### How it works: the leader lock and its expiry
Each Patroni loop checks its local PostgreSQL and the shared store. The leader renews a key with a time to live; replicas watch it. If the key expires, eligible replicas compete, those too far behind are excluded (`maximum_lag_on_failover`) and one promotes. A leader that cannot renew must demote itself before others take over, which is what prevents two primaries.
== walkthrough
### A second example: route clients to the current leader
```text
listen postgres_primary
    bind *:5000
    option httpchk GET /primary
    http-check expect status 200
    server node1 10.0.0.11:5432 check port 8008
    server node2 10.0.0.12:5432 check port 8008
    server node3 10.0.0.13:5432 check port 8008
```

Only the leader answers `/primary` with 200, so HAProxy follows a failover without a configuration change. Existing connections break, and applications must reconnect and retry.

With the default timing (`ttl` 30 seconds, `loop_wait` 10) expect tens of seconds without writes after a crash. Shortening it recovers faster but turns brief network pauses into failovers. Before maintenance on the store, `patronictl pause` stops automatic actions.

@@ python-devops-zero-hero-m01-python-syntax-and-virtual-environments
== concepts
### How it works: finding the interpreter and the packages
The command you type is resolved through `PATH`, and the interpreter that starts then builds `sys.path`, the list of places `import` searches. A virtual environment has a `pyvenv.cfg` file that makes its interpreter use the environment's own `site-packages`. Activation is only a convenience that puts `.venv/bin` first on `PATH`; running `.venv/bin/python` directly gives the same isolation.
== walkthrough
### A second example: it works in my shell but not from cron
A scheduled job does not run your shell's activation, so `python hosts.py` uses whatever interpreter cron's short `PATH` finds. Name both paths in full:

```text
*/15 * * * * cd /opt/hostcheck && /opt/hostcheck/.venv/bin/python hosts.py >> hostcheck.log 2>&1
```

The `cd` matters because relative file names are resolved from the job's working directory, not the script's folder. Redirecting both streams keeps the traceback that explains a failure.

To rebuild on another machine, create a fresh environment and run `python -m pip install -r requirements.txt`. A `pip freeze` file lists indirect packages too, which makes it repeatable but harder to edit by hand, so many projects keep the short list of direct dependencies separately and generate the frozen one.

@@ python-devops-zero-hero-m02-files-json-and-subprocess
== concepts
### How it works: processes without a shell
Given a list, `subprocess.run` starts the program directly and hands it each element as one argument, so spaces and semicolons have no special meaning. The child gets its own standard output and error streams; `capture_output=True` collects both in memory until it exits, which suits small results. For gigabytes of output, write to a file or read line by line with `Popen`.
== walkthrough
### A second example: report why a command failed
```python
import subprocess, sys

def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30).stdout
    except FileNotFoundError:
        sys.exit(f"{cmd[0]} is not installed or not on PATH")
    except subprocess.TimeoutExpired:
        sys.exit(f"{cmd[0]} did not finish within 30 s")
    except subprocess.CalledProcessError as err:
        sys.exit(f"{cmd[0]} exited {err.returncode}: {err.stderr.strip()}")

print(run(["systemctl", "is-active", "nginx"]))
```

The default exception text omits standard error, which is usually where the reason is. `systemctl is-active` also shows that a non-zero code is sometimes an answer and not a fault: it exits non-zero for an inactive service. For such commands use `check=False` and inspect `returncode` yourself.
== pitfalls
### Troubleshooting: `JSONDecodeError` from command output
The tool printed a warning or a banner before the JSON, or printed nothing because it failed. Print the return code and `repr` of the first characters of standard output before changing the parsing.

@@ python-devops-zero-hero-m03-requests-apis-and-retries
== concepts
### How it works: adapters, connections and attempts
A `Session` passes each request to a transport adapter, which keeps a pool of open connections per host and applies the retry policy. A retry happens inside one `get` call, so your code sees only the final response or exception. Because a request can succeed on the server while the reply is lost, repeating it is safe only when doing it twice has the same effect as once.
== walkthrough
### Worked decision: retrying a POST
Creating a ticket times out. Did it get created? Blindly retrying can open two. If the API accepts an idempotency key, generate one per logical action and reuse it on every attempt:

```python
import time, uuid, requests

headers = {"Idempotency-Key": str(uuid.uuid4())}
for attempt in range(3):
    try:
        r = requests.post(url, json=ticket, headers=headers, timeout=(3, 10))
        r.raise_for_status()
        break
    except (requests.ConnectionError, requests.Timeout):
        if attempt == 2:
            raise
        time.sleep(2 ** attempt)
```

`url` and `ticket` are yours, and the header name is whatever your API documents; without server support it does nothing. Then search for an existing ticket before creating another. The tuple sets separate connect and read timeouts.
== pitfalls
### Troubleshooting: certificate verification fails behind a company proxy
Do not switch verification off. Point `verify` at the organisation's CA bundle, or set `REQUESTS_CA_BUNDLE`, so the connection is still checked.

@@ python-devops-zero-hero-m04-boto3-and-cloud-automation
== concepts
### How it works: from method call to API request
A client method is turned into a signed HTTPS request to the service's endpoint in one region. The library retries throttling and some server errors, then raises `ClientError` with the service's error code. List operations return one page and a token; a paginator follows the token for you.
== walkthrough
### A second example: a change that defaults to doing nothing
```python
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ec2 = boto3.client("ec2", region_name="eu-west-1",
                   config=Config(retries={"max_attempts": 10, "mode": "standard"}))

def stop(instance_id, apply=False):
    try:
        ec2.stop_instances(InstanceIds=[instance_id], DryRun=not apply)
    except ClientError as e:
        if e.response["Error"]["Code"] == "DryRunOperation":
            print(f"would stop {instance_id}")
            return
        raise
    print(f"stopping {instance_id}")
```

`DryRunOperation` means the call would have been allowed, while `UnauthorizedOperation` means it would not. Print the account first with `boto3.client("sts").get_caller_identity()`, so nobody runs a clean-up against production believing it is the sandbox.
== pitfalls
### Troubleshooting: the script acts on the wrong account
An exported `AWS_PROFILE` or access key from earlier work is still set. Run `aws sts get-caller-identity` in the same shell, unset what you did not intend, and have destructive scripts compare the account ID with an expected value and stop when it differs. Name the profile explicitly in scheduled jobs.

@@ python-devops-zero-hero-m05-fabric---paramiko-for-remote-ops
== concepts
### How it works: one connection, separate channels
SSH authenticates once per connection and then runs each command on its own channel. Every `run` therefore starts in a fresh remote shell: a `cd` or an exported variable in one call is gone in the next. Combine them in one command or use `with c.cd("/opt/app"):`, which prefixes the following commands.
== walkthrough
### A second example: several hosts at once
```python
from fabric import ThreadingGroup
from fabric.exceptions import GroupException

group = ThreadingGroup("web-01", "web-02", "web-03", connect_timeout=5)
try:
    results = group.run("uptime -p", hide=True)
except GroupException as exc:
    results = exc.result
for conn, result in results.items():
    ok = not isinstance(result, BaseException)
    print(conn.host, result.stdout.strip() if ok else f"ERROR {result!r}")
```

One unreachable host raises `GroupException` after all have finished, and its `result` holds both the successes and the errors, so handle it or lose the good results. Parallel runs are fine for reading state. For restarts, loop over hosts one at a time and check health in between, or a single command takes down every server together.

@@ python-devops-zero-hero-m06-fastapi-microservices
== concepts
### How it works: from request to your function
Uvicorn receives the HTTP request and passes it to the application, which matches method and path, resolves dependencies and validates parameters and body against the type hints before your function runs. An `async def` function runs on the event loop; a plain `def` runs in a thread pool, so blocking calls there do not stall other requests.
== walkthrough
### A second example: validation and an API key
Add these to `main.py`, keeping the `app` and `hosts` defined above.

```python
import os, secrets
from fastapi import Depends
from fastapi.security import APIKeyHeader
from pydantic import Field

key_header = APIKeyHeader(name="X-API-Key")

def require_key(key: str = Depends(key_header)):
    if not secrets.compare_digest(key.encode(), os.environ["API_KEY"].encode()):
        raise HTTPException(401, "bad key")

class CheckedHost(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9-]+$")
    disk_pct: int = Field(ge=0, le=100)

@app.put("/checked-hosts", dependencies=[Depends(require_key)])
def put_checked(h: CheckedHost):
    hosts[h.name] = h.disk_pct
    return {"ok": True}
```

A request with `disk_pct` of 400 is rejected with 422 before your code runs. `compare_digest` avoids leaking the key through timing. A shared key is the minimum; it identifies no individual, so use per-user tokens when actions must be audited.
== pitfalls
### Troubleshooting: it works locally but not from another machine
Uvicorn listens on `127.0.0.1` by default. Start it with `--host 0.0.0.0` when clients are elsewhere, for instance inside a container, and only after authentication is in place. A connection refused at that stage is a binding or firewall matter; a 401 or 422 means the request did reach your application.

@@ python-devops-zero-hero-m07-testing-with-pytest
== concepts
### How it works: collection, fixtures and assertions
pytest first imports the test files and collects the tests, then for each test builds the fixtures its parameter names ask for, runs it and tears them down. It rewrites `assert` statements in test modules so a failure shows both sides of the comparison. Fixtures are rebuilt per test unless you give them a wider scope, which is why state does not normally leak.
== walkthrough
### A second example: test the failure path without breaking anything
```python
# service.py
import subprocess

def reload_service(name):
    try:
        subprocess.run(["systemctl", "reload", name], check=True)
        return True
    except subprocess.CalledProcessError:
        return False

# test_service.py
import subprocess
from service import reload_service

def test_failed_reload_is_reported(monkeypatch):
    calls = []
    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        raise subprocess.CalledProcessError(1, cmd)
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert reload_service("nginx") is False
    assert calls == [["systemctl", "reload", "nginx"]]
```

The test runs on a machine without systemd and checks the exact command. Keep a few integration tests on a disposable host too, because a fake agrees with whatever you believed about the real tool.
== pitfalls
### Troubleshooting: the fake has no effect
The test patches one name while the code holds another. If the module did `from subprocess import run`, patching `subprocess.run` leaves its own `run` reference untouched; patch `service.run` instead. Patch where the name is looked up, and assert that the fake was called, so a test cannot pass while the real command ran.

@@ python-devops-zero-hero-m08-packaging-and-docker-for-python-apps
== concepts
### How it works: from source tree to running process
The build backend reads `pyproject.toml` and produces a wheel, a zip archive of the package and its metadata. Installing it copies the files into `site-packages` and creates the `opstool` launcher from the `[project.scripts]` entry. The image adds the interpreter and system libraries around that. Your source directory is not involved at run time, so a module missing from the wheel is missing in production.
== walkthrough
### A second example: why `docker stop` takes ten seconds
In a container your program is process 1, and Linux does not apply the default "terminate" action for signals to process 1. A Python loop with no handler ignores `SIGTERM` and is killed when the grace period ends, possibly mid-write.

```python
import signal, sys

def shutdown(signum, frame):
    sys.exit(0)

signal.signal(signal.SIGTERM, shutdown)
```

`sys.exit` raises `SystemExit`, so `finally` blocks and context managers run. Alternatively start the container with `docker run --init` to put a small init process in front. Also inspect the wheel with `python -m zipfile -l dist/*.whl` when the installed command cannot import a module.

@@ python-devops-zero-hero-m09-async-io-for-high-throughput-tools
== concepts
### How it works: cooperative switching
A task runs until it reaches an `await` that has to wait, then hands control back to the event loop, which resumes another task that is ready. Nothing interrupts a task in between, so one long computation or blocking call freezes all the others. For CPU-heavy steps use a process pool through `loop.run_in_executor`.
== walkthrough
### A second example: keep the results when some checks fail
```python
import asyncio

async def probe(sem, host):
    async with sem:
        try:
            async with asyncio.timeout(2):
                _, writer = await asyncio.open_connection(host, 443)
            writer.close()
            await writer.wait_closed()
            return host, "ok"
        except OSError as exc:
            return host, type(exc).__name__

async def main(hosts):
    sem = asyncio.Semaphore(50)
    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(probe(sem, h)) for h in hosts]
    return [t.result() for t in tasks]

print(asyncio.run(main(["example.com", "nonexistent.invalid"])))
```

Each probe turns its own expected errors into a result, because an exception escaping one task makes a `TaskGroup` cancel the others. A `TimeoutError` is a subclass of `OSError`, so both are caught.
== pitfalls
### Troubleshooting: the tool exits before the work is done
A task created with `asyncio.create_task` and never awaited is cancelled when `main` returns, and if nothing keeps a reference to it, it can even disappear earlier. Keep the task objects and await them, or create them inside a `TaskGroup`, which waits for all of them and surfaces their exceptions.

@@ python-devops-zero-hero-m10-building-internal-platform-clis
== concepts
### How it works: parse, act, report
The parser turns the argument list into typed values and exits with status 2 on a usage error before any of your code acts. The program then does its work and reports through two channels that callers treat differently: standard output for data, standard error for messages, plus the exit status for success or failure.
== walkthrough
### A second example: subcommands with consistent behaviour
```python
import argparse, sys

def cmd_list(args):
    print("1.4\n1.5")

def cmd_prune(args):
    print(f"keep={args.keep} apply={args.apply}", file=sys.stderr)

parser = argparse.ArgumentParser(prog="release")
sub = parser.add_subparsers(required=True)
sub.add_parser("list", help="show releases").set_defaults(func=cmd_list)
prune = sub.add_parser("prune", help="remove old releases")
prune.add_argument("--keep", type=int, default=3)
prune.add_argument("--apply", action="store_true")
prune.set_defaults(func=cmd_prune)
args = parser.parse_args()
try:
    args.func(args)
except KeyboardInterrupt:
    sys.exit(130)
```

The command bodies here are stubs. Each subcommand sets its own function, so adding one does not grow a chain of `if` statements. Make destructive commands require `--apply` everywhere; an exception to that habit is where accidents happen.
== pitfalls
### Troubleshooting: the confirmation prompt hangs in the pipeline
An interactive "are you sure?" waits for input that never comes in CI, or fails with `EOFError`. Check `sys.stdin.isatty()`: ask a person when there is a terminal, and otherwise require an explicit `--yes` flag, exiting with a clear message when it is missing. Never treat the absence of an answer as consent.

@@ service-mesh-zero-hero-m02-routing-and-canary-releases
== concepts
### How it works: configuration pushed to every caller
The control plane watches Services, pods and the mesh objects, turns them into proxy configuration and pushes it to the sidecars. When an application calls `reviews`, its own proxy intercepts the request, matches the route, picks a subset by weight and then one pod in it. The weight applies per request, so one user can see both versions on successive page loads.
== walkthrough
### A second example: send only testers to the new version
```yaml
  http:
  - match:
    - headers:
        x-canary: {exact: "true"}
    route:
    - {destination: {host: reviews, subset: v2}}
  - route:
    - {destination: {host: reviews, subset: v1}}
```

Rules are tried in order and the first match wins, so the specific rule goes above the catch-all. This replaces the `http` section of the earlier VirtualService.

The header has to arrive at the proxy that applies the rule. If a browser sets it at the edge but the frontend does not copy it onto its own call to `reviews`, the test silently lands on `v1`. Use this stage to check behaviour, then weights to check load, since a few testers will not show a memory leak.

@@ service-mesh-zero-hero-m03-timeouts-retries-and-circuit-breaking
== concepts
### How it works: enforced by the calling proxy
The caller's proxy starts a timer for the whole request and, within it, one for each try. When a try fails in a way listed in `retryOn`, it chooses an endpoint again and resends. Connection pool limits and outlier detection are also tracked by each proxy separately, so ten callers with a limit of 100 connections can together open 1,000.
== walkthrough
### Worked decision: check the arithmetic
`attempts: 2` means two retries, so up to three tries. At 800 ms each that is 2.4 s, but the route timeout is 2 s: the third try gets only about 400 ms. Either lower `perTryTimeout` to about 600 ms or accept that the last try rarely helps.

Then add a limit so that a slow service fails fast instead of collecting a queue:

```yaml
  trafficPolicy:
    connectionPool:
      tcp: {maxConnections: 100}
      http: {http1MaxPendingRequests: 50}
```

Merge it beside `outlierDetection` in the same DestinationRule. Requests over the limit get an immediate 503, which the caller must handle, for example by showing a page without ratings. Load test to find the numbers; guessed limits cause their own outage at the first busy hour.

@@ service-mesh-zero-hero-m04-mutual-tls-and-authorisation
== concepts
### How it works: identity in the handshake
istiod acts as a certificate authority and issues each proxy a short-lived certificate naming its service account, renewed automatically. During the TLS handshake both proxies present theirs, so the receiver knows the caller's identity without trusting its IP address. Authorisation is evaluated at the receiving proxy: `DENY` policies are checked before `ALLOW` policies.
== walkthrough
### A second example: deny by default in one namespace
```yaml
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata: {name: allow-nothing, namespace: shop}
spec: {}
```

An ALLOW policy with no rules matches nothing, so every request to workloads in `shop` is refused unless another ALLOW policy permits it. Before applying it, list who really calls whom from telemetry, including the ingress gateway and metric scrapers, and write those rules first.

Two workloads sharing one service account have the same identity and cannot be told apart, so give each service its own account. These policies are enforced by the proxy; a pod that bypasses it is not covered, which is why NetworkPolicy remains a useful second layer.

@@ service-mesh-zero-hero-m05-observability-and-debugging
== concepts
### How it works: two reports of every request
Both the calling and the receiving proxy record each request, with labels for source, destination, response code and response flags, distinguished by the `reporter` label. Comparing them is diagnostic: errors in the source report with no matching destination report mean the request never arrived.
== walkthrough
### A second example: turn on access logs and query the failures
```yaml
apiVersion: telemetry.istio.io/v1
kind: Telemetry
metadata: {name: access-log, namespace: shop}
spec:
  accessLogging:
  - providers: [{name: envoy}]
```

With Prometheus scraping the mesh, this shows which edges fail and how:

```text
sum by (source_workload, destination_workload, response_code, response_flags) (
  rate(istio_requests_total{reporter="source", response_code=~"5..",
       destination_workload_namespace="shop"}[5m]))
```

Use `reporter="source"` here because timeouts, overflow and missing upstreams are decided in the caller's proxy and never reach the destination's numbers. A flag of `-` with a 500 usually means the application itself returned the error.

@@ service-mesh-zero-hero-m06-upgrades-and-production-rollout
== concepts
### How it works: two control planes, one mesh
Each revision is a separate istiod with its own sidecar injector. A namespace label decides which injector handles new pods, and the proxy then connects to that revision. Both share the same root of trust, so workloads on old and new proxies still talk with mutual TLS. Proxies older than the control plane are supported within a limited version skew, which is why you finish the migration and do not leave it half done.
== walkthrough
### A second example: move by tag and finish cleanly
Labelling every namespace with a version number means relabelling at each upgrade. A revision tag adds one indirection:

```bash
istioctl tag set prod-stable --revision canary --overwrite
kubectl label namespace shop istio-injection- istio.io/rev=prod-stable --overwrite
kubectl rollout restart deployment -n shop
```

Next time, move the tag to the new revision and restart namespaces in order. To roll back, point the tag at the old revision and restart again.

Before removing the old control plane, confirm `istioctl proxy-status` shows nothing connected to it, including gateways and StatefulSets that were not restarted, then run `istioctl uninstall --revision <old-revision>`.

@@ ansible-inventories-and-ad-hoc-commands
== concepts
### How it works: from pattern to result
```mermaid
flowchart LR
  inv["inventory file: hosts, groups, variables"] --> pat["host pattern selects hosts"]
  cmd["ansible command: module and arguments"] --> pat
  pat --> ssh["control node connects over SSH"]
  ssh --> run["module runs on each host"]
  run --> res["ok, changed, failed or unreachable per host"]
```

The inventory and the pattern decide where a command goes before the module decides what it does, so a wrong target is a selection mistake that no module setting will catch. Each host reports its own result, which means one unreachable machine does not tell you anything about the others: read the whole output before concluding that a change is everywhere.

@@ ansible-roles-variables-and-templates
== concepts
### How it works: how a role turns variables into files
```mermaid
flowchart TD
  def["defaults: low priority values"] --> merge["final variables for one host"]
  inv["inventory and group variables"] --> merge
  extra["vars in the play, role vars, -e"] --> merge
  merge --> tpl["template rendered on the control node"]
  tpl --> file["file written on the target"]
  file -->|"only if content changed"| handler["handler restarts or reloads the service"]
```

Values are resolved per host before the template is rendered, which is why one role can produce a different file on each server without any change to the role. The handler hangs off the change and not off the task running, so a second run with the same values leaves the service undisturbed.

@@ owasp-top-10-web-app-security
== concepts
### How it works: where each check belongs on a request
```mermaid
flowchart LR
  user["browser or API client"] --> tls["TLS: protects data in transit (A02)"]
  tls --> auth["authentication: who is this? (A07)"]
  auth --> authz["authorisation: may they do this to this object? (A01)"]
  authz --> input["validation and parameterised queries (A03)"]
  input --> data["database and outbound calls (A10 SSRF)"]
  authz -.-> log["security logging and alerting (A09)"]
  input -.-> log
```

The categories are easier to remember as places on a request path than as a ranked list. A check in an earlier box cannot replace a later one: a signed-in user with a well-formed request can still ask for someone else's record, so authorisation has to be decided on the server for every object.

@@ data-wrangling-python-standard-library
== concepts
### How it works: the pipeline from file to report
```mermaid
flowchart LR
  csv["CSV file: every value is text"] --> read["csv.DictReader yields one row at a time"]
  read --> clean["clean: convert types, handle blanks, normalise labels"]
  clean -->|"row rejected"| bad["count and record the reason"]
  clean --> group["group with defaultdict or Counter"]
  group --> stats["sum, mean, median per group"]
  stats --> out["write tidy CSV"]
```

Cleaning sits between reading and grouping because a stray space or a different capital letter would otherwise create a second group that looks real. Keeping a count of rejected rows lets you check that rows read equals rows used plus rows rejected, so nothing disappears unnoticed.

@@ from-data-to-dashboard-aggregation-chart-choice
== concepts
### How it works: from raw rows to a chart
```mermaid
flowchart TD
  q["question the reader must answer"] --> grain["choose the grain: what one row means"]
  raw["raw rows"] --> agg["aggregate to that grain"]
  grain --> agg
  agg --> kind["chart type follows the comparison"]
  kind --> line["trend over time: line"]
  kind --> bar["categories: bar"]
  agg --> check["check totals against the source"]
  check --> layout["layout: headline first, detail below"]
```

The question comes before the data because it fixes the grain, and the grain cannot be made finer again once rows are summed. Checking the aggregated total against the source before drawing catches dropped or duplicated rows while they are still easy to find, instead of after someone has acted on the chart.

@@ infrastructure-as-code-basics
== concepts
### How it works: the plan and apply loop
```mermaid
flowchart LR
  code["configuration in Git: desired state"] --> plan["plan: compare"]
  state["state: what the tool manages"] --> plan
  real["real resources in the provider"] -->|"refresh"| plan
  plan --> review["review the proposed changes"]
  review --> apply["apply"]
  apply --> real
  apply --> state
```

The tool needs all three inputs: the code says what you want, the state remembers which real objects are yours, and the refresh shows what is there now. A manual change in the console appears in the next plan as drift, and reviewing that plan is the last moment to notice that a resource would be replaced or destroyed.

@@ git-everyday-workflow-add-commit-branch-merge
== concepts
### How it works: where a change lives
```mermaid
flowchart LR
  wd["working directory: files you edit"] -->|"git add"| stage["staging area: next commit"]
  stage -->|"git commit"| branch["current branch: new commit"]
  branch -->|"git switch"| wd
  branch -->|"git merge, run on main"| main["main includes the work"]
```

The staging step exists so that one commit can hold one logical change even when you have edited several unrelated things. A merge moves or adds to the branch you are standing on and leaves the other branch where it was, so checking the current branch first prevents merging in the wrong direction.

@@ git-undoing-mistakes-reset-revert-reflog
== concepts
### How it works: choosing the undo
```mermaid
flowchart TD
  start["what do you want to undo?"] --> q{"already pushed and shared?"}
  q -->|"yes"| revert["git revert: new commit that cancels it"]
  q -->|"no, a commit"| reset["git reset: move the branch back"]
  q -->|"no, uncommitted edits"| restore["git restore: discard or unstage"]
  reset --> lost{"went too far?"}
  lost -->|"yes"| reflog["git reflog, then branch or reset to the old position"]
```

The first question is whether anyone else has the commit, because moving a shared branch backwards makes their history disagree with yours. The reflog can bring back commits you had made, but it holds nothing for edits that were never committed or staged, so pause before any command that discards working files.

@@ mysql-joins-and-indexes-explained
== concepts
### How it works: how a join uses an index
```mermaid
flowchart LR
  where["WHERE narrows the first table"] --> outer["read matching customers"]
  outer -->|"for each customer id"| idx["look up id in index on orders.customer_id"]
  idx --> row["fetch the matching order rows"]
  row --> result["combined result rows"]
  outer -.->|"no match, LEFT JOIN"| nulls["keep customer, order columns NULL"]
```

A join repeats the lookup on the second table once for every row kept from the first, so an index on the joined column matters more as the first table grows. MySQL chooses which table goes first, and may use other methods such as a hash join when no index helps, so confirm the real order with EXPLAIN.

@@ nodejs-async-and-building-an-http-api
== concepts
### How it works: one thread, many requests
```mermaid
sequenceDiagram
  participant C as "client"
  participant N as "Node thread"
  participant D as "database or disk"
  C->>N: "request A"
  N->>D: "start query for A"
  C->>N: "request B while A waits"
  N-->>C: "response B"
  D-->>N: "result for A is ready"
  N-->>C: "response A"
```

Waiting is handed off, so the single JavaScript thread is free to serve B while A's query is still running. Calculation is not handed off: a long loop or a synchronous file read blocks every client at once, which is why slow endpoints and frozen servers have different causes and different fixes.

@@ postgresql-querying-data-select-where-join-group-by
== concepts
### How it works: the logical order of a query
```mermaid
flowchart LR
  a["FROM and JOIN: build rows"] --> b["WHERE: filter rows"]
  b --> c["GROUP BY: form groups"]
  c --> d["HAVING: filter groups"]
  d --> e["SELECT: compute columns"]
  e --> f["ORDER BY: sort"]
  f --> g["LIMIT: cut"]
```

Each step sees only what the previous one produced, which explains why WHERE cannot use an aggregate or a column alias defined in SELECT. This is the logical order that defines the result; the planner may execute the work differently, for instance by using an index to filter while reading, as long as the answer is the same.

@@ postgresql-window-functions-and-ctes
== concepts
### How it works: rows stay, a window looks across them
```mermaid
flowchart TD
  rows["rows after WHERE and GROUP BY"] --> part["PARTITION BY: split into groups"]
  part --> ord["ORDER BY inside each partition"]
  ord --> frame["frame: which rows this row can see"]
  frame --> value["value added to every row"]
  value --> cte["wrap in a CTE"]
  cte --> filt["outer WHERE rn = 1 keeps the top row"]
```

Window functions are computed after WHERE has run, so a rank cannot be filtered in the same query level. Computing it in a CTE and filtering outside is the standard answer for top-N-per-group, and the step keeps each intermediate result easy to inspect on its own.

@@ postgresql-transactions-and-acid
== concepts
### How it works: the life of a transaction
```mermaid
flowchart LR
  begin["BEGIN"] --> work["statements see their snapshot and own changes"]
  work -->|"error"| failed["aborted: further statements refused"]
  failed --> rb["ROLLBACK or ROLLBACK TO SAVEPOINT"]
  work -->|"COMMIT"| wal["commit record flushed to the log"]
  wal --> visible["changes visible to others and durable"]
```

Nothing becomes visible to other sessions until the commit, which is what lets them never observe a half-finished transfer. After an error PostgreSQL refuses the remaining statements instead of carrying on, so application code must roll back before reusing the connection, and with default settings durability comes from the log reaching disk before COMMIT returns.

@@ python-data-structures-lists-dicts-sets
== concepts
### How it works: choosing by the question you ask
```mermaid
flowchart TD
  q["what will you do with the values?"] --> order{"keep order or duplicates?"}
  order -->|"yes"| lst["list: access by position"]
  order -->|"no"| key{"look up a value by a name or id?"}
  key -->|"yes"| dct["dict: key to value"]
  key -->|"no, only membership"| st["set: unique items"]
```

The choice follows from the operation you repeat most. Testing membership in a list compares items one by one, while a set or dictionary jumps to the answer by hashing, a difference that is invisible with ten items and dominant when the test sits inside a loop over thousands; hashing is also why keys and set members must be immutable values.

@@ python-files-exceptions-and-modules
== concepts
### How it works: which blocks run
```mermaid
flowchart TD
  t["try: open and parse"] -->|"no exception"| e["else: use the result"]
  t -->|"expected exception"| x["except: handle it"]
  t -->|"other exception"| f
  e --> f["finally: always runs"]
  x --> f
  f --> n{"exception still unhandled?"}
  n -->|"yes"| up["passed up to the caller"]
  n -->|"no"| go["program continues"]
```

Catching only the exceptions you know how to handle lets the unexpected ones travel upwards with their traceback, instead of being turned into a wrong but quiet result. Putting follow-up work in else keeps the try block small, so an error there is not mistaken for a failure to read the file.

@@ react-hooks-effects-and-data-fetching
== concepts
### How it works: the effect lifecycle
```mermaid
flowchart TD
  r["render: compute UI from props and state"] --> c["React commits to the screen"]
  c --> eff["effect runs: start fetch or subscribe"]
  eff --> upd["state update or new props"]
  upd --> r2["render again and commit"]
  r2 --> dep{"a dependency changed?"}
  dep -->|"yes"| clean["cleanup of the old effect"]
  clean --> eff
  dep -->|"no"| wait["keep the current effect"]
```

Each effect belongs to the values of one render, so its cleanup has to cancel or ignore the work started for the old values. Without that, a slow response for a previous search can arrive last and overwrite the newer result, a bug that only appears on uneven networks.

@@ sqlite-transactions-constraints-and-performance
== concepts
### How it works: a write in WAL mode
```mermaid
flowchart LR
  w["writer: BEGIN, changes, COMMIT"] --> wal["appended to the -wal file"]
  r["readers"] --> db["database file"]
  r --> wal
  wal -->|"checkpoint"| db
  w2["second writer"] -.->|"waits or gets SQLITE_BUSY"| wal
```

Appending changes to a separate file lets readers keep a consistent view while one writer works. There is still only one writer at a time, so keep write transactions short and set a busy timeout; grouping many inserts into one transaction is fast because they share one commit.

