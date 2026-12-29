@course
title: Forward Deployed Engineering: Zero to Hero
topic: FDE
summary: Working inside a customer's environment, from discovery and data contracts to release gates and handover.
reading: the Google SRE book chapters on service level objectives and release engineering, and the OWASP Top 10 for LLM Applications if the work involves models.

@@ 1 Discovery: finding the real problem
== why
A forward deployed engineer builds with a customer, inside their systems and constraints. The first request is usually a solution ("we need a chatbot") and not the problem. Discovery turns it into a measurable outcome before anything is built.

```mermaid
flowchart LR
  ask["stated request"] --> who["who does the work today?"] --> now["how long, how often, what errors?"] --> goal["measurable target"] --> scope["smallest first slice"]
```

Skipping this produces a demo that nobody uses.
== concepts
| Question | What you are after | Warning sign |
|---|---|---|
| Who feels the pain? | the daily user | only managers in the room |
| What happens today? | baseline numbers | "it takes forever" with no count |
| What would success change? | one or two metrics | a feature list |
| What must not happen? | hard constraints | security asked last |
== example
Turn a vague request into a baseline using the customer's own export.

```bash
$ head -3 tickets.csv
id,opened,closed,category
101,2026-03-02,2026-03-09,billing
102,2026-03-02,2026-03-03,access
$ python3 - <<'EOF'
import csv, datetime as dt, statistics as st
d = lambda s: dt.date.fromisoformat(s)
days = {}
for r in csv.DictReader(open("tickets.csv")):
    if r["closed"]:
        days.setdefault(r["category"], []).append((d(r["closed"]) - d(r["opened"])).days)
for cat, v in sorted(days.items()):
    print(cat, len(v), st.median(v))
EOF
access 1 1
billing 1 7
```

With real volume this shows where the time goes. Note that open tickets are excluded, which flatters the result; say so when you report it.
== flow
```mermaid
sequenceDiagram
  participant F as engineer
  participant U as daily user
  participant S as sponsor
  F->>U: watch the task being done
  F->>F: measure a baseline from data
  F->>S: propose one metric and a first slice
  S-->>F: agree or correct
  F->>S: write it down
```
== fail
**1. The pilot works and nobody adopts it.**

It solved the sponsor's idea, not the user's task. Shadow the users before designing.

**2. Success cannot be shown at the review.**

No baseline was taken. Measure before the first change, even roughly.

**3. Scope grows every week.**

Nothing was written down. Keep a one-page statement of outcome, scope and exclusions, and treat additions as a decision.
== real
A typical first week: sit with users, collect a data sample under the customer's access rules, and return with a one-page problem statement that both sides sign.
== quiz
? A customer asks for a chatbot. What comes first?
+ Find out which task is slow or failing and measure it
- Choose a model
- Build a demo interface
- Estimate GPU cost
= The request names a solution; discovery finds the problem it should solve.
? Why take a baseline before building?
+ Without it, improvement cannot be shown
- It is required by the programming language
- It replaces user interviews
- It makes the data smaller
= The review compares new numbers with the old ones.

@@ 2 Data contracts
== why
Customer integrations usually break because data changes: a column is renamed, a date format differs, empty strings appear. A data contract states what the producer promises (fields, types, required values, freshness) and your code checks it at the boundary, so bad data is rejected with a reason instead of being silently wrong.

```mermaid
flowchart LR
  src["customer export"] --> chk{"matches contract?"}
  chk -- yes --> load["load"]
  chk -- no --> q["quarantine with reason"] --> owner["producer fixes"]
```
== concepts
| Rule | Example | Action on failure |
|---|---|---|
| Required field | `account_id` present | quarantine the row |
| Type and format | ISO date | quarantine the row |
| Uniqueness | no duplicate key in a batch | stop the batch |
| Volume and freshness | not less than half of yesterday | stop and alert |
== example
```bash
$ cat contract.py
import csv, datetime as dt, sys
good, bad, seen = 0, [], set()
for n, r in enumerate(csv.DictReader(open(sys.argv[1])), start=2):
    try:
        key = r["account_id"].strip()
        if not key: raise ValueError("empty account_id")
        if key in seen: raise ValueError("duplicate account_id")
        dt.date.fromisoformat(r["signup"])
        seen.add(key); good += 1
    except (KeyError, ValueError) as e:
        bad.append((n, str(e)))
print(f"accepted={good} rejected={len(bad)}")
for n, why in bad: print(f"line {n}: {why}")
$ cat accounts.csv
account_id,signup
A1,2026-01-04
,2026-01-05
A1,2026-01-06
$ python3 contract.py accounts.csv
accepted=1 rejected=2
line 3: empty account_id
line 4: duplicate account_id
```
== flow
```mermaid
sequenceDiagram
  participant P as producer
  participant G as contract check
  participant T as target
  P->>G: nightly file
  G->>T: accepted rows
  G-->>P: rejected lines and reasons
```
== fail
**1. Totals are lower than the customer expects and nothing errored.**

Rows were skipped silently. Count and report every rejection, and compare input count with accepted plus rejected.

**2. Dates are a month off.**

Day and month were swapped by guessing the format. Require one format and reject others.

**3. A field disappears after a vendor upgrade.**

Check the header against the contract before reading rows, and fail the whole batch if it differs.
== real
The contract lives in version control, the producer's team reviews changes to it, and the rejection report goes to someone who can fix the source.
== quiz
? A file arrives with an unexpected header. Best response?
+ Fail the batch and report it
- Guess the columns by position
- Load what matches and say nothing
- Delete the previous data
= Guessing turns a visible failure into wrong data.
? Input rows 1000, accepted 940. What must the report explain?
+ The 60 rejected rows and why
- Nothing, 94% is good
- The server's memory use
- The model version
= Every input row should be accounted for.

@@ 3 Reconciliation and safe loading
== why
"The load succeeded" does not mean the target is right. Reconciliation compares source and target by count, by totals and by key. Safe loading makes running the same batch twice harmless, because a retry will happen.

```mermaid
flowchart LR
  s["source"] --> l["load with upsert on business key"] --> t["target"]
  s --> r{"counts, sums and keys match?"}
  t --> r
  r -- no --> diff["list the differing keys"]
```
== concepts
| Term | Meaning | Why |
|---|---|---|
| Idempotent load | same input, same result | retries are safe |
| Business key | identifier from the domain | matches rows across systems |
| Watermark | how far you have loaded | incremental loads |
| Late data | rows arriving after their period | re-read an overlap window |
== example
```bash
$ sqlite3 wh.db "CREATE TABLE IF NOT EXISTS payments(id TEXT PRIMARY KEY, amount_cents INT)"
$ sqlite3 wh.db "INSERT INTO payments VALUES('p1',500),('p2',700) ON CONFLICT(id) DO UPDATE SET amount_cents=excluded.amount_cents"
$ sqlite3 wh.db "INSERT INTO payments VALUES('p1',500),('p2',700) ON CONFLICT(id) DO UPDATE SET amount_cents=excluded.amount_cents"
$ sqlite3 wh.db "SELECT COUNT(*), SUM(amount_cents) FROM payments"
2|1200
```

The batch ran twice and the totals did not double. Money is stored as whole cents, not floating point.
== flow
```mermaid
sequenceDiagram
  participant J as load job
  participant S as source
  participant T as target
  J->>S: read rows since watermark minus overlap
  J->>T: upsert by key
  J->>S: ask for count and sum
  J->>T: ask for count and sum
  J->>J: advance watermark only if they match
```
== fail
**1. Figures double after a failed job is rerun.**

The load appends. Upsert on a key, or replace the whole period in one transaction.

**2. A few records are missing each day.**

The watermark used event time and late rows arrived. Re-read an overlap window and rely on the key to remove repeats.

**3. Sums differ by a cent or two.**

Floating point was used for money. Use integer minor units or a decimal type.
== real
A daily reconciliation report with differing keys earns trust faster than any dashboard, because the customer can check it against their own system.
== quiz
? What makes a rerun safe?
+ Upserting on a business key
- Appending every time
- Running at night
- Using more threads
= The same key is updated instead of inserted again.
? When should the watermark advance?
+ After the data is loaded and checked
- Before reading
- Once a week regardless
- Never
= Advancing early loses rows if the load fails.

@@ 4 Integrating with fragile services
== why
Customer APIs have rate limits, slow hours and odd errors. A client needs a timeout on every call, retries with increasing delay only for errors that can succeed later, and a way to stop hammering a service that is down.

```mermaid
flowchart LR
  call["call"] --> res{"result"}
  res -- "2xx" --> ok["done"]
  res -- "429 / 503 / timeout" --> wait["wait longer each time, with jitter"] --> call
  res -- "400 / 401 / 403" --> stop["do not retry, report"]
```
== concepts
| Response | Retry? | Action |
|---|---|---|
| 429 | yes | honour `Retry-After` |
| 500, 502, 503, 504 | yes, limited | backoff |
| 400, 422 | no | fix the request |
| 401, 403 | no | fix credentials or access |
| timeout on a write | only if idempotent | send an idempotency key |
== example
```bash
$ cat client.py
import random, time, urllib.request, urllib.error

RETRY = {429, 500, 502, 503, 504}

def get(url, attempts=4):
    for n in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in RETRY or n == attempts - 1:
                raise
            after = e.headers.get("Retry-After")
            delay = float(after) if after and after.isdigit() else 2 ** n + random.random()
            print(f"{e.code}: retrying in {delay:.1f}s")
            time.sleep(delay)
$ python3 -c 'import client; client.get("http://localhost:9000/limited")'
429: retrying in 2.0s
```

The second line of defence is the timeout: without it one hung connection can stall the whole job.
== flow
```mermaid
sequenceDiagram
  participant C as client
  participant A as customer API
  C->>A: GET
  A-->>C: 429 Retry-After 2
  C->>C: wait 2s
  C->>A: GET
  A-->>C: 200
```
== fail
**1. The integration hangs overnight.**

A call has no timeout. Set one on every request and a deadline on the whole job.

**2. A customer's service falls over when it recovers.**

All clients retried together. Add random jitter and cap the number of attempts.

**3. An order is created twice after a timeout.**

The first request had succeeded. Use an idempotency key, or look up the result before retrying.
== real
Agree the call rate with the system owner before a backfill, and log each retry, so you can show what your code did when their service misbehaved.
== quiz
? Which error should not be retried?
+ 400 Bad Request
- 429 Too Many Requests
- 503 Service Unavailable
- A read timeout on a GET
= The same bad request will fail again.
? Why add jitter to backoff?
+ So many clients do not retry at the same instant
- To make logs shorter
- To avoid timeouts entirely
- To encrypt the request
= Randomness spreads the retries.

@@ 5 Release gates and evaluation
== why
"It looked good in the demo" is not evidence. A release gate is a list of measurable conditions, agreed beforehand, that a version must meet on recent, representative data. For features that use a model, the evaluation set is the test suite.

```mermaid
flowchart LR
  build["new version"] --> ev["run evaluation set"] --> g{"meets every blocking criterion?"}
  g -- no --> fix["fix, do not ship"]
  g -- yes --> canary["release to a few users"] --> watch["watch, then widen"]
```
== concepts
| Criterion type | Example | Blocking? |
|---|---|---|
| Quality | correct answer on at least 90 of 100 cases | yes |
| Safety | no document shown to a user without access | yes, zero tolerance |
| Latency | p95 under 3 s | yes |
| Cost | under the agreed amount per request | often a condition |
== example
```bash
$ cat gate.py
import json, sys
r = json.load(open(sys.argv[1]))
checks = {"accuracy": r["correct"] / r["total"] >= 0.90,
          "acl_leaks": r["acl_leaks"] == 0,
          "p95_s": r["p95_s"] <= 3.0}
for name, ok in checks.items(): print(f"{name:10} {'PASS' if ok else 'FAIL'}")
sys.exit(0 if all(checks.values()) else 1)
$ echo '{"correct": 92, "total": 100, "acl_leaks": 1, "p95_s": 2.1}' > run.json
$ python3 gate.py run.json; echo "exit=$?"
accuracy   PASS
acl_leaks  FAIL
p95_s      PASS
exit=1
```

The non-zero exit stops a pipeline. Good accuracy does not compensate for a leak.
== flow
```mermaid
sequenceDiagram
  participant CI as pipeline
  participant E as evaluation
  participant C as customer owner
  CI->>E: run cases against the build
  E-->>CI: results and exit code
  CI->>C: report
  C-->>CI: sign off or reject
```
== fail
**1. The score is high but users complain.**

The evaluation set does not look like real traffic. Add recent real cases, with permission, including the ugly ones.

**2. A fix for one case breaks three others.**

Nothing reruns the old cases. Run the full set on every change.

**3. Acceptance is argued at the last meeting.**

Criteria were not agreed early. Write them down before building.
== real
The gate and its latest run are attached to the change request, so the customer's approver can see what was tested without reading code.
== quiz
? Accuracy passes and one access-control leak is found. Ship?
+ No, a zero-tolerance criterion failed
- Yes, accuracy is high
- Yes, with a footnote
- Only at night
= Blocking criteria are not averaged against each other.
? What should an evaluation set resemble?
+ Recent real traffic, including hard cases
- The demo script
- Random text
- Only cases that already pass
= The set stands in for what users will actually send.

@@ 6 Operating and handing over
== why
The engagement ends; the system stays. Handover means the customer's team can deploy it, see whether it is healthy, roll it back and fix the common failures without you.

```mermaid
flowchart LR
  run["runbook"] --> team["customer team"]
  dash["dashboard and alerts"] --> team
  repo["code, config, pipeline"] --> team
  team --> drill{"can they restore it in a drill?"}
  drill -- yes --> done["handover complete"]
```
== concepts
| Item | Must answer | Test it by |
|---|---|---|
| Runbook | what to do for each alert | a newcomer follows it |
| Rollback | how to return to the last version | doing it once |
| Access | who holds which credential | removing yours |
| Ownership | who is paged | one test page |
== example
A readiness check that the runbook can point to:

```bash
$ cat health.sh
#!/usr/bin/env bash
set -euo pipefail
curl -fsS --max-time 5 http://localhost:8080/healthz >/dev/null && echo "api ok"
last=$(sqlite3 wh.db "SELECT CAST((julianday('now') - julianday(max(loaded_at))) * 24 AS INT) FROM loads")
[ "$last" -le 25 ] && echo "data fresh (${last}h)" || { echo "data stale (${last}h)"; exit 1; }
$ ./health.sh
api ok
data stale (49h)
```

The service answers, yet the data is two days old: a process check alone would have reported it healthy.
== flow
```mermaid
sequenceDiagram
  participant A as alert
  participant O as customer on-call
  participant R as runbook
  A->>O: data stale
  O->>R: open the matching entry
  R-->>O: check the load job, rerun safely
  O->>O: confirm with health check
```
== fail
**1. The customer calls you months later for a routine restart.**

The runbook was never tested by them. Have their engineer run it while you watch.

**2. The system stops when your account is disabled.**

A job runs under a personal credential. Move everything to service accounts they own.

**3. Alerts are ignored.**

Too many, with no action. Keep alerts that need a person, each with a first step.
== real
The last weeks are spent with their team doing the deployments and drills themselves, with the engineer only answering questions.
== quiz
? What shows handover is complete?
+ Their team can deploy, roll back and fix a fault without you
- A slide deck was presented
- The code was emailed
- The contract end date passed
= The capability, not the documents, is what was handed over.
? Why check data freshness and not only that the process is running?
+ A running service can still serve old data
- Processes cannot be checked
- Freshness replaces backups
- It reduces cost
= Health should reflect what users depend on.
