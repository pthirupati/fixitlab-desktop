@@ siem-engineering-zero-hero-m01-log-ingestion-pipelines
summary: Move events from hosts to a SIEM without losing them: agents, buffers, transport and proof of delivery.
minutes: 30
== overview
A SIEM can only detect what reaches it. The ingestion pipeline is everything between the moment a program writes an event and the moment that event is searchable: a collector on or near the source, a transport, a buffer, a parsing stage and an index.

The problem it solves is that security evidence lives on the machine that may be attacked. If `auth.log` exists only on `web01`, an intruder with root can edit it, and a rebuilt instance takes it with it. Shipping events off the host within seconds puts a copy out of reach and lets you compare hosts.

It matters because pipeline failures are quiet. A dead forwarder raises no error in the SIEM; the dashboard simply shows fewer events, and every rule that depends on that host silently stops working.

Do not ingest everything by reflex. Debug logs, load balancer health checks and verbose flow records can dominate volume and cost while supporting no detection or investigation. Decide per source what question it answers, and keep bulk data with no live use in cheaper object storage.
== how
Events pass through five stages.

1. **Source**: the kernel, `journald`, an application file, a cloud audit API.
2. **Collector**: rsyslog, Elastic Agent, Fluent Bit, Vector, or an OpenTelemetry Collector. It tails files or receives messages and remembers its read position (a checkpoint or cursor) on disk.
3. **Transport**: syslog over TCP or TLS, HTTPS bulk requests, or a message queue protocol.
4. **Buffer**: an in-memory or disk queue in the collector, or a broker such as Kafka, that absorbs outages downstream.
5. **Indexer**: parses, timestamps and stores the event.

Delivery guarantees come from state. A file collector that records its offset only after the destination acknowledges gives at-least-once delivery, so duplicates can appear after a restart. UDP syslog has no acknowledgement and drops datagrams under load without telling anyone. Plain TCP confirms that bytes reached the peer's socket, not that the message was written to disk; rsyslog offers RELP when that difference matters.

Every event carries at least two times: when it happened and when it was indexed. The gap between them is ingestion lag, the single most useful health number for a pipeline.

| Transport | Acknowledged | Encrypted | Typical use |
|---|---|---|---|
| Syslog UDP 514 | no | no | old network gear only |
| Syslog TCP | socket level | no | trusted segment |
| Syslog TLS 6514 | socket level | yes | Linux hosts, appliances |
| RELP | application level | optional TLS | rsyslog to rsyslog |
| HTTPS bulk | per request | yes | agents, cloud exports |

> [!GOTCHA] A scheduled rule that searches "the last 5 minutes" by event time never sees an event that arrives 7 minutes late. Either search by ingest time or overlap the window by more than your worst normal lag.
== diagram flow | Path of one authentication event
sshd :: writes the failure to the journal and auth.log
rsyslog on web01 :: reads it and queues it on disk if needed
TLS 6514 :: encrypted stream to the collector
Collector :: files the message per host and forwards it
SIEM indexer :: parses, timestamps and stores it
== walkthrough
The examples configure an rsyslog client that survives a collector outage, validate the file, and then prove delivery end to end with a marked test event.
== example Forward over TLS with a disk-assisted queue
The `queue.filename` setting is what lets the in-memory queue spill to disk. `resumeRetryCount="-1"` retries for ever instead of discarding.

```text
# /etc/rsyslog.d/60-siem.conf
global(workDirectory="/var/spool/rsyslog"
       DefaultNetstreamDriverCAFile="/etc/pki/rsyslog/ca.pem")

action(type="omfwd" target="logs.example.internal" port="6514" protocol="tcp"
       StreamDriver="gtls" StreamDriverMode="1"
       StreamDriverAuthMode="x509/name"
       StreamDriverPermittedPeers="logs.example.internal"
       queue.type="LinkedList" queue.filename="siem_fwd"
       queue.maxDiskSpace="1g" queue.saveOnShutdown="on"
       action.resumeRetryCount="-1")
```
== example Validate, restart and send a marker
Check the syntax before restarting, then send one event you can search for. The TLS driver comes from a separate package (`rsyslog-gnutls` on most distributions).

```bash
$ sudo rsyslogd -N1
rsyslogd: version 8.2112.0, config validation run (level 1), master config /etc/rsyslog.conf
rsyslogd: End of config validation run. Bye.
$ sudo systemctl restart rsyslog
$ logger -p authpriv.notice -t pipecheck "marker 7f3a from web01"
```
== example Confirm arrival on the collector
The collector here writes one file per sending host and facility.

```bash
$ sudo grep 'marker 7f3a' /var/log/remote/web01/authpriv.log
Dec 29 10:15:02 web01 pipecheck: marker 7f3a from web01
```
== fail Events stop after the collector certificate was renewed
cause: The new certificate does not list `logs.example.internal` in its subject alternative names, or is signed by a CA the client does not trust. With `x509/name` authentication rsyslog refuses the peer and queues.
fix: Reissue the certificate with the right name and chain, or distribute the new CA before rotating. The queued events are sent once the handshake succeeds, provided the queue did not fill.
check: openssl s_client -connect logs.example.internal:6514 -CAfile /etc/pki/rsyslog/ca.pem -verify_hostname logs.example.internal </dev/null 2>/dev/null | grep 'Verify return code'
```output
Verify return code: 62 (hostname mismatch)
```
== fail One busy host loses events during traffic peaks
cause: It forwards over UDP, and the collector's socket receive buffer overflows. The kernel drops the datagrams and neither side logs a message.
fix: Move the source to TCP or TLS. Where the device only speaks UDP, place a relay on the same segment and raise the receive buffer on it.
check: netstat -su | grep 'receive buffer errors'
```output
    48211 receive buffer errors
```
== fail A rebuilt agent re-sends weeks of old log lines
cause: The collector's checkpoint directory was on the ephemeral disk or was deleted, so it started reading every file from the beginning.
fix: Keep the state directory on persistent storage, and give events a stable ID derived from source, file and offset so that replays overwrite instead of duplicating.
check: sudo ls /var/spool/rsyslog
```output
imjournal.state
```
== practice
Set up two Linux machines or VMs. Forward `authpriv` from one to the other with the disk queue above (plain TCP is acceptable if you have no CA). Stop rsyslog on the collector, send ten numbered `logger` markers from the client, wait a minute and start the collector again. You have succeeded when `grep -c` on the collector returns 10 and you can point to the queue files that appeared under `/var/spool/rsyslog` during the outage, if the queue was forced to disk (set `queue.size` small to see it).
== real
Teams keep a source inventory: every host, appliance and cloud account, its collector, its expected events per hour and an owner. A scheduled check compares it with what arrived, because absence is the failure that matters. A broker between collectors and indexers is common above a few thousand events per second, since it lets the SIEM be upgraded without touching hosts. The usual trouble at scale is a single source that suddenly logs 50 times more, filling shared queues and delaying everyone else's authentication events.
== takeaways
- Get security events off the source host quickly; the local copy is not trustworthy after a compromise.
- At-least-once delivery needs a checkpoint plus acknowledgement, and it can produce duplicates.
- Monitor lag and silence per source, not only total volume.
- Test the pipeline with a unique marker, and test it again with the destination down.

> [!TIP] Keep a cron job that sends a marker from each critical host and an alert that fires when a marker is missing. It tests collector, network, parser and search in one step.
== quiz
? A forwarder was offline for 20 minutes and then delivered its queue. A 5-minute rule keyed on event time did not fire. Why?
+ The late events had timestamps outside every window the rule had already searched
- Queued events are delivered without their original timestamp fields
- The SIEM discards any event older than its own newest event
- Rules ignore events that arrived through a disk queue
= The rule only looked back 5 minutes by event time. Search by ingest time or widen the overlap.
? Which setting lets rsyslog's action queue use disk when the collector is unreachable?
+ Giving the queue a file name with queue.filename
- Setting protocol to tcp on the forwarding action
- Setting StreamDriverMode to 1 on the action
- Loading the imtcp module on the client host
= A queue becomes disk assisted when it has a file name; the other settings concern transport.
? A firewall sends UDP syslog and the SIEM is missing events during scans. What is the most likely explanation?
+ Datagrams are being dropped with no retransmission or error to the sender
- The firewall stops logging when it receives no acknowledgement
- UDP syslog messages are rejected when they arrive out of order
- The indexer only accepts UDP events once per second
= UDP has no delivery feedback, so overflowing buffers lose messages silently.
? After a collector restart some events appear twice. What does this indicate?
+ At-least-once delivery, where the checkpoint trailed what had already been sent
- An attacker replaying traffic against the collector port
- A parser that splits each event into two documents
- Clock drift between the client and the collector
= Re-reading from the last saved position resends a few events; stable IDs make that harmless.
? What is the best test that a newly onboarded host is really covered?
+ Generate a unique event on it and find that event in a SIEM search
- Confirm the agent service reports active on the host
- Check that the collector port is open from the host
- Verify the host appears in the asset database
= Only an end-to-end search proves collection, transport, parsing and indexing together.
@@ siem-engineering-zero-hero-m02-normalization-and-parsing
summary: Turn raw lines and vendor JSON into consistent fields so one detection works across every source.
minutes: 30
== overview
Ingestion delivers text. Detection needs fields. Parsing extracts values such as a user name and an address from a raw record; normalization gives the same meaning the same field name and type no matter which product produced it.

Without normalization every rule is written once per vendor. A search for failed logins would have to know that sshd says `Failed password for`, a VPN appliance sends `"result":"DENY"` and Windows records event ID 4625. Add a fourth source and every rule needs another branch.

Common schemas exist so you do not invent your own: Elastic Common Schema (ECS), the Open Cybersecurity Schema Framework (OCSF) and Splunk's Common Information Model (CIM). Choose the one your platform and content libraries already use.

Do not normalize every field of every source. Map what detections, joins and investigations use, keep the original message untouched, and leave rarely used vendor fields in their own namespace.
== how
Parsing happens at one of two points. **Schema on write** parses before indexing, in an Elasticsearch ingest pipeline, a Vector or OpenTelemetry transform, or a Splunk index-time setting. Searches are fast and types are enforced, but a parsing mistake is baked into stored documents. **Schema on read** stores the raw event and extracts fields at search time, the usual Splunk approach. Fixes apply to old data, at the price of CPU on every search.

A parser does four jobs in order: break the stream into events (multi-line stack traces belong together), extract fields, set the timestamp with an explicit format and zone, and map names and values to the schema. Value mapping is often forgotten: `DENY`, `Failed` and `4625` all need to become the same outcome.

Types matter as much as names. An address stored as an IP type answers `203.0.113.0/24`; stored as text it does not. A port stored as a string sorts `1000` before `22`.

| Meaning | ECS field | sshd text | VPN JSON |
|---|---|---|---|
| Account | `user.name` | `for admin` | `login` |
| Client address | `source.ip` | `from 203.0.113.7` | `peer` |
| Result | `event.outcome` | `Failed password` | `result` |
| Action | `event.category` | authentication | authentication |

In OCSF the same two events are both class Authentication (`class_uid` 3002), with the account and endpoint in defined objects.

> [!GOTCHA] Classic BSD syslog timestamps carry no year and no time zone. A parser that assumes UTC for a host running in local time shifts its events by hours, and correlation with other sources quietly fails.
== diagram flow | Parsing stages for one record
Raw line :: original message, kept as event.original or message
Extract :: grok, dissect, key-value or JSON decoding
Type and time :: convert ports, addresses and timestamps
Map :: rename to schema fields and translate values
Index :: documents that rules can query uniformly
== walkthrough
First test a grok pattern against a real line with the Elasticsearch simulate API, which stores nothing. Then map two different vendors onto the same fields with a small script.
== example Simulate a grok parser for sshd
The optional group handles both known and unknown accounts.

```bash
$ curl -s -H 'Content-Type: application/json' \
  'http://localhost:9200/_ingest/pipeline/_simulate?filter_path=docs.doc._source' -d '{
  "pipeline": {"processors": [
    {"grok": {"field": "message", "patterns": [
      "Failed password for (invalid user )?%{USERNAME:user.name} from %{IP:source.ip} port %{NUMBER:source.port:int} ssh2"]}},
    {"set": {"field": "event.outcome", "value": "failure"}}
  ]},
  "docs": [{"_source": {"message": "Failed password for invalid user admin from 203.0.113.7 port 51422 ssh2"}}]
}'
{"docs":[{"doc":{"_source":{"source":{"port":51422,"ip":"203.0.113.7"},"message":"Failed password for invalid user admin from 203.0.113.7 port 51422 ssh2","event":{"outcome":"failure"},"user":{"name":"admin"}}}}]}
```
== example Map two vendors to one shape
The script reads a VPN record and a Windows 4625 record and prints the same keys for both.

```python
import json

records = [
    {"src": "vpn", "login": "ALICE@example.com", "peer": "198.51.100.4", "result": "DENY"},
    {"src": "win", "EventID": 4625, "TargetUserName": "alice", "IpAddress": "198.51.100.4"},
]

for r in records:
    if r["src"] == "vpn":
        user, ip = r["login"], r["peer"]
        outcome = "failure" if r["result"] == "DENY" else "success"
    else:
        user, ip = r["TargetUserName"], r["IpAddress"]
        outcome = "failure" if r["EventID"] == 4625 else "success"
    print(json.dumps({"user.name": user.split("@")[0].lower(),
                      "source.ip": ip, "event.outcome": outcome}))
```
```output
{"user.name": "alice", "source.ip": "198.51.100.4", "event.outcome": "failure"}
{"user.name": "alice", "source.ip": "198.51.100.4", "event.outcome": "failure"}
```
== fail Grok processor rejects some events
cause: The line has a variant the pattern does not cover, for example `Failed publickey for`, so no pattern matches and the whole document fails indexing.
fix: Add a second pattern for the variant, and add an `on_failure` handler that keeps the raw document and tags it instead of rejecting it.
check: curl -s 'http://localhost:9200/_nodes/stats/ingest?filter_path=nodes.*.ingest.pipelines.sshd.failed'
```output
{"nodes":{"b1XtqkR2QnG0":{"ingest":{"pipelines":{"sshd":{"failed":1284}}}}}}
```
== fail CIDR search on source address returns an error or nothing
cause: The index mapped `source.ip` as `keyword` or `text` through dynamic mapping, so it is compared as a string.
fix: Define an index template that maps it as `ip` before data arrives, then roll over or reindex. An existing field type cannot be changed in place.
check: curl -s 'http://localhost:9200/logs-auth/_mapping/field/source.ip?filter_path=*.mappings.*.mapping'
```output
{"logs-auth":{"mappings":{"source.ip":{"mapping":{"ip":{"type":"text","fields":{"keyword":{"type":"keyword","ignore_above":256}}}}}}}}}
```
== fail Events from one site appear five hours in the future or past
cause: The source writes local time without an offset and the parser assumed UTC.
fix: Prefer RFC 3339 timestamps with offsets at the source; otherwise set the time zone per source in the date processor or parser settings.
check: timedatectl show -p Timezone
```output
Timezone=America/New_York
```
== practice
Collect twenty real lines from your own `auth.log` or `journalctl -u ssh`, including an accepted key login and an invalid user. Write grok patterns in a `_simulate` request until all twenty produce `user.name`, `source.ip` and `event.outcome`. Success means no document in the response contains an error, and accepted logins show `success`.
== real
Detection teams treat parsers as code: each source has sample events checked into a repository and a test that runs them through the parser on every change. Vendor upgrades rename fields without warning, so they also alert on a rising share of unparsed events and on important fields that become empty. The recurring trade-off is flexibility against speed: many shops parse the two dozen fields that rules need at write time and leave the rest to search time.
== takeaways
- Parsing extracts values; normalization makes names, types and values agree across sources.
- Keep the original message so a parser bug can be repaired and evidence shown.
- Map outcome values, not just field names.
- Set the time zone explicitly for every source that omits it.

> [!TIP] Before writing a rule against a field, aggregate that field by log source. A source that is missing from the result is a source the rule cannot see.
== quiz
? A failed-login rule works for Linux but never matches VPN events that are indexed. What should you check first?
+ Whether VPN events populate the same outcome field with the same value
- Whether the VPN appliance uses a newer TLS version
- Whether the rule runs more often than the VPN logs arrive
- Whether VPN events are stored in a separate disk tier
= The events exist, so the likely gap is that field names or values differ from what the rule expects.
? What is the main advantage of schema on read?
+ A corrected extraction also applies to events already stored
- Searches use less CPU than with indexed fields
- Field types are enforced at the moment of ingestion
- Raw events no longer need to be retained
= Extraction runs at search time, so old raw data benefits from the fix.
? Why keep the raw message after parsing it?
+ It allows reparsing and shows exactly what the source reported
- It makes aggregations on parsed fields run faster
- It is required for the index to assign a timestamp
- It prevents duplicate documents from being created
= The original is your fallback when a parser turns out to be wrong.
? A port field sorts 1000 before 22. What happened?
+ The value was indexed as a string instead of a number
- The parser swapped the source and destination ports
- The index applies reverse ordering to network fields
- The grok pattern matched only the first digit
= Lexicographic order of strings produces that result; convert the type at parse time.
? An ingest pipeline has no on_failure handler and a line matches no grok pattern. What happens?
+ Indexing that document fails, so the event is missing unless the sender keeps it
- The document is indexed with all parsed fields set to empty strings
- The pipeline is disabled for every later document
- Elasticsearch infers a pattern from earlier matching events
= A processor error rejects the document; handle failures so evidence is not lost.
@@ siem-engineering-zero-hero-m03-correlation-rules
summary: Combine events by entity, count and order so the SIEM reports behaviour instead of single lines.
minutes: 35
== overview
One failed login is noise. Forty failures from one address against twelve accounts, followed by a success, is an incident. A correlation rule states that relationship: which events, joined on which entity, within how much time, in what order and above what threshold.

It solves the problem that attacks are sequences of individually ordinary actions. It also compresses work, because an analyst receives one alert with the whole story instead of forty-one rows.

Correlation costs memory and patience. The engine must keep state for every entity inside the window, and a rule with a join on a high-cardinality field over 24 hours can starve other searches. Do not correlate when a single event is already conclusive, such as an audit log being disabled: alert on it directly and immediately.
== how
Four patterns cover most rules.

| Pattern | Question | Example |
|---|---|---|
| Threshold | how many in a window | 20 failures per source in 5 minutes |
| Distinct count | how many different things | one source, 10 accounts |
| Sequence | A then B | failures, then a success |
| Absence | A without B | admin change with no approved ticket |

Every rule needs a **group key** (source address, user, host) and a **window**. Scheduled engines rerun a search over a time range; streaming engines update state as each event arrives. Scheduled rules are simple and tolerate late data if the range overlaps. Streaming rules react in seconds but must decide how long to wait for stragglers.

The group key decides what you can see. Grouping failures by user finds guessing against one account. Password spraying tries one password on many accounts, so only grouping by source and counting distinct users reveals it. Attackers who rotate addresses evade that too, which is why some rules group by target application or network provider.

Vendor-neutral Sigma expresses these as correlation rules of type `event_count`, `value_count`, `temporal` or `temporal_ordered` that refer to base detection rules. Elastic offers EQL sequences, and Splunk uses `stats`, `streamstats` or `tstats`. Not every Sigma backend supports every correlation type.

> [!GOTCHA] Fixed, back-to-back windows split an attack in two: ten failures at 10:04 and ten at 10:06 never reach a threshold of twenty per five-minute bucket. Use sliding windows or overlapping schedules.
== diagram flow | Brute force followed by success
Base events :: normalized authentication results
Group by source :: all attempts from one address
Window :: 5 minutes of state
Threshold :: at least 5 failures
Sequence :: a later success from the same source
== walkthrough
The first example declares the logic in Sigma. The second runs the same logic over sample events so you can see exactly which condition fires. The third runs it as an EQL sequence against indexed data.
== example A Sigma ordered correlation
Three YAML documents in one file: two base rules and the correlation that joins them by name.

```yaml
title: Authentication failure
name: auth_failure
logsource:
  category: authentication
detection:
  selection:
    event.outcome: failure
  condition: selection
---
title: Authentication success
name: auth_success
logsource:
  category: authentication
detection:
  selection:
    event.outcome: success
  condition: selection
---
title: Many failures from one source
name: many_failures
correlation:
  type: event_count
  rules:
    - auth_failure
  group-by:
    - source.ip
  timespan: 5m
  condition:
    gte: 5
---
title: Success after repeated failures
correlation:
  type: temporal_ordered
  rules:
    - many_failures
    - auth_success
  group-by:
    - source.ip
  timespan: 10m
level: high
```
== example Evaluate the sliding window by hand
Times are seconds. The second source fails slowly and never has five failures inside 300 seconds.

```python
from collections import defaultdict, deque

events = [(t, "203.0.113.7", "failure") for t in (0, 20, 40, 60, 80)]
events += [(t, "198.51.100.9", "failure") for t in (0, 200, 400, 600, 800)]
events += [(95, "203.0.113.7", "success"), (810, "198.51.100.9", "success")]

fails = defaultdict(deque)
for t, ip, outcome in sorted(events):
    q = fails[ip]
    while q and t - q[0] > 300:
        q.popleft()
    if outcome == "failure":
        q.append(t)
    elif len(q) >= 5:
        print(f"ALERT t={t} source={ip} failures={len(q)}")
    else:
        print(f"ok    t={t} source={ip} failures={len(q)}")
```
```output
ALERT t=95 source=203.0.113.7 failures=5
ok    t=810 source=198.51.100.9 failures=2
```
== example The same idea as an EQL sequence
`with runs=5` requires five consecutive matches of the first step.

```bash
$ curl -s -H 'Content-Type: application/json' \
  'http://localhost:9200/logs-auth/_eql/search?filter_path=hits.total,hits.sequences.join_keys' -d '{
  "query": "sequence by source.ip with maxspan=10m [authentication where event.outcome == \"failure\"] with runs=5 [authentication where event.outcome == \"success\"]"
}'
{"hits":{"total":{"value":1,"relation":"eq"},"sequences":[{"join_keys":["203.0.113.7"]}]}}
```
== fail The rule never fires although the events are visible in search
cause: The group key is empty or spelled differently in one of the sources, so failures and the success land in different groups.
fix: Normalize the key, and add a data quality check that the field is present on every authentication event.
check: curl -s -H 'Content-Type: application/json' 'http://localhost:9200/logs-auth/_count' -d '{"query":{"bool":{"must_not":{"exists":{"field":"source.ip"}}}}}'
```output
{"count":5231,"_shards":{"total":1,"successful":1,"skipped":0,"failed":0}}
```
== fail One alert per login attempt floods the queue
cause: An overlapping schedule re-evaluates the same events, and each run raises a new alert.
fix: Suppress by group key for at least the window length, and attach later matches to the open alert.
check: grep -E '^alert.suppress' savedsearches.conf
```output
alert.suppress = 0
```
== fail The NAT gateway triggers the brute force rule every morning
cause: Hundreds of users share one egress address, so their typos add up under a single group key.
fix: Require several distinct accounts and a high failure ratio, or group by source and user for internal egress addresses. Do not exclude the address outright.
check: curl -s -H 'Content-Type: application/json' 'http://localhost:9200/logs-auth/_search?size=0&filter_path=aggregations' -d '{"query":{"term":{"source.ip":"192.0.2.10"}},"aggs":{"users":{"cardinality":{"field":"user.name"}}}}'
```output
{"aggregations":{"users":{"value":412}}}
```
== practice
Extend the Python script with a spray detector: group by source, keep failures from the last 600 seconds, and alert when they cover 8 or more distinct users. Add test data with 8 users from one address and 1 user with 20 failures from another. Success means only the first address raises the spray alert.
== real
Mature teams prefer a few correlations that explain themselves to many thresholds. Every alert carries the group key, the counts and the raw event IDs so the analyst does not have to rebuild the query. Some platforms score entities instead: each weak signal adds risk to a user or host, and an alert opens when the total crosses a line. That reduces volume but makes the reason harder to explain, and scores need decay or long-lived servers accumulate them for ever.
== takeaways
- A correlation is a group key, a window, an order and a threshold; state each explicitly.
- Guessing and spraying need different keys and different counts.
- Sliding windows avoid the boundary gap of fixed buckets.
- Suppress repeats by entity or overlapping schedules will multiply alerts.

> [!TIP] Write the alert title first, for example "Source X failed for N accounts and then signed in as Y". If the rule cannot fill in X, N and Y, it is not collecting what the analyst needs.
== quiz
? Which grouping detects one password tried once against 200 accounts from a single address?
+ Group by source address and count distinct user names
- Group by user name and count failures per account
- Group by host name and count successful logins
- Group by user name and count distinct source addresses
= Each account sees one failure, so only the per-source distinct count stands out.
? A threshold of 20 failures per fixed 5-minute bucket misses an attack of 30 failures. How?
+ The attempts straddled a boundary and neither bucket reached 20
- Fixed buckets only count the first failure of each user
- The threshold applies to the total of all sources together
- Failures expire from a bucket after one minute
= Splitting 30 attempts across two buckets keeps each below 20.
? Why should disabling an audit log not wait for a correlation?
+ The single event is already significant and delay only helps the attacker
- Correlation engines cannot read audit subsystem events
- Audit events have no field that could be used as a group key
- Sequences are limited to authentication data
= Correlate weak signals; alert immediately on conclusive ones.
? In the script, why does 198.51.100.9 not alert on its success?
+ Failures older than 300 seconds had been removed, leaving only two
- Its success arrived before any of its failures
- The deque stores at most two entries per address
- The second address is excluded by the group key
= Only events at 600 and 800 are still inside the window at 810.
? An overlapping scheduled rule raises the same alert three times. What is the right fix?
+ Suppress repeat alerts for the same group key over the window
- Shorten the search range so that runs never overlap at all
- Raise the threshold until only one run can reach it
- Run the rule once per day over the whole day
= Overlap protects against late data; suppression handles the duplicates it creates.
@@ siem-engineering-zero-hero-m04-mitre-attandck-mapping
summary: Tag detections with ATT&CK techniques, keep the IDs current and report coverage honestly.
minutes: 30
== overview
MITRE ATT&CK is a public catalogue of adversary behaviour. Tactics are the goals (Initial Access, Credential Access, Exfiltration); techniques and sub-techniques are the ways of reaching them, with IDs such as T1110 (Brute Force) and T1110.003 (Password Spraying).

Mapping a detection to a technique gives teams a shared vocabulary. You can ask which behaviours you would notice, which you would miss, and which to build next based on the groups that target your industry.

It is not a compliance score. A coloured cell says that some rule relates to a technique, not that the rule catches its common variants, that the needed logs are collected, or that anyone tested it. Do not set a goal of covering every technique: many are unobservable with your telemetry, and some are normal administration that would only produce noise.
== how
The Enterprise matrix is published as STIX 2.1 JSON. Each technique is an `attack-pattern` object with an external ID and `kill_chain_phases` naming its tactics. One technique can serve several tactics. Defender guidance hangs off detection strategies and analytics, which describe what to look for and which log data it needs.

The catalogue changes, usually twice a year, so record the version with every mapping. Version 19 (April 2026) split the old Defense Evasion tactic into **Stealth** (TA0005) and **Defense Impairment** (TA0112), and revoked a number of techniques in favour of new IDs. For example Clear Windows Event Logs moved from T1070.001 to T1685.005, and Impair Defenses (T1562) gave way to Disable or Modify Tools (T1685). Rules still tagged with revoked IDs drop off coverage views without any error.

| Coverage level | Meaning |
|---|---|
| 0 | data needed for the technique is not collected |
| 1 | data collected, no detection |
| 2 | detection exists, never exercised |
| 3 | detection fired in a controlled test |

ATT&CK Navigator displays these scores from a JSON layer file that you can generate from your rule repository, so the picture cannot drift from the rules.

> [!GOTCHA] Tagging a parent technique such as T1059 because one rule watches PowerShell paints the whole interpreter family as covered. Map to the sub-technique the rule can actually see.
== diagram flow | From rule to coverage view
Detection rule :: carries technique IDs and ATT&CK version
Data check :: the log source it needs is arriving
Test result :: last controlled run that made it fire
Export script :: turns rule metadata into a layer
Navigator :: shows gaps to prioritise
== walkthrough
Look up a technique in the STIX data, follow a revocation to its replacement, and write a layer file that scores two techniques honestly.
== example Read a technique from the STIX bundle
Download `enterprise-attack.json` from the `mitre-attack/attack-stix-data` repository first.

```bash
$ jq -c '.objects[] | select(.type=="attack-pattern")
    | select(.external_references[0].external_id=="T1110")
    | {name, tactics: [.kill_chain_phases[].phase_name]}' enterprise-attack.json
{"name":"Brute Force","tactics":["credential-access"]}
```
== example Follow a revoked ID to its replacement
Revoked objects stay in the bundle and a `revoked-by` relationship points at the successor.

```bash
$ jq -r --arg old T1070.001 '
    (.objects | map(select(.type=="attack-pattern")) | INDEX(.id)) as $t
    | .objects[] | select(.type=="relationship" and .relationship_type=="revoked-by")
    | select($t[.source_ref].external_references[0].external_id == $old)
    | "\($old) -> \($t[.target_ref].external_references[0].external_id)"' enterprise-attack.json
T1070.001 -> T1685.005
```
== example A Navigator layer with evidence in the comment
Upload this file in Navigator. The score uses the four levels from the table.

```json
{
  "name": "SOC coverage 2026-Q4",
  "domain": "enterprise-attack",
  "versions": {"attack": "19", "navigator": "5.1.0", "layer": "4.5"},
  "gradient": {"colors": ["#ffffff", "#2e7d32"], "minValue": 0, "maxValue": 3},
  "techniques": [
    {"techniqueID": "T1110.003", "score": 3, "comment": "spray rule, tested 2026-12-01"},
    {"techniqueID": "T1685.005", "score": 2, "comment": "Security 1102, not yet exercised"}
  ]
}
```
== fail Coverage dropped after the ATT&CK data was updated
cause: Rules still carry IDs that the new version revoked, so they no longer match any active technique.
fix: Run a lookup of every tag against the new bundle, replace revoked IDs with their successors, and review each one, because a successor can have a wider or narrower scope.
check: grep -rhoE 'attack\.t(1070\.001|1562(\.[0-9]{3})?)' rules/
```output
attack.t1070.001
attack.t1562.001
```
== fail A technique shows as covered but a real incident was missed
cause: The mapping recorded that a rule exists, not that its log source was present on the affected hosts.
fix: Score data availability per platform, and lower the score where the sensor is missing.
check: jq -r '.[] | select(.sysmon==false) | .host' inventory.json
```output
db02
build01
```
== fail The layer file loads with cells missing
cause: A technique ID is mistyped or belongs to a different domain such as Mobile or ICS.
fix: Validate every ID against the bundle for the same domain and version before publishing the layer.
check: jq -r '.objects[] | select(.type=="attack-pattern") | .external_references[0].external_id' enterprise-attack.json | grep -cx 'T1110.009'
```output
0
```
== practice
Take five rules (your own or from the public Sigma repository). For each, write the technique or sub-technique it can actually observe, the log source needed and a score from the table. Generate a Navigator layer from that list with a script. You have succeeded when the layer loads and you can justify every 3 with a dated test.
== real
Programmes that use ATT&CK well start from a short threat profile: perhaps twenty techniques seen against organisations like theirs, plus those that precede ransomware. They review that list quarterly and re-run safe tests from a library such as Atomic Red Team in a lab. Programmes that use it badly chase a green heatmap, tag loosely and report percentages that nobody can act on. Version upgrades need planned effort, since dashboards, rule tags and ticket fields all hold old IDs.
== takeaways
- A mapping is a claim about observable behaviour; record the data source and test behind it.
- Prefer sub-techniques and store the ATT&CK version with the tag.
- Version 19 replaced Defense Evasion with Stealth and Defense Impairment and reissued several IDs.
- Generate layers from rule metadata instead of colouring them by hand.

> [!TIP] Keep the ID lookup from the second example in CI. A pull request that introduces a revoked technique ID should fail with the replacement in the message.
== quiz
? A single rule watches encoded PowerShell. Which tag is most accurate?
+ T1059.001, the PowerShell sub-technique
- T1059, the parent for every interpreter
- TA0002, the Execution tactic as a whole
- Every sub-technique listed under T1059
= The rule sees one interpreter, so claim only that sub-technique.
? What happens to rules tagged T1070.001 after moving to ATT&CK v19 data?
+ They reference a revoked technique and need the successor T1685.005
- They are automatically rewritten by the Navigator tool
- They stop executing in the SIEM until the tag is removed
- They move to the Exfiltration tactic with the same ID
= Tags are metadata: the rules run, but coverage lookups no longer match them.
? Which evidence justifies the highest coverage score for a technique?
+ The detection fired during a controlled test on a covered platform
- A rule with the technique tag is enabled in production
- The vendor states that its content pack covers the tactic
- The required log source is being collected
= Only a test shows that data, parser and logic work together.
? Why is covering every technique a poor goal?
+ Many are unobservable or ordinary activity, so effort and noise grow without benefit
- ATT&CK forbids mapping more than one rule to each technique
- Navigator cannot display a fully scored matrix
- Techniques outside the threat profile are removed each release
= Prioritise what matters to your threats and what your data can show.
? Where did the old Defense Evasion ID TA0005 go in version 19?
+ It is now the Stealth tactic, while Defense Impairment received TA0112
- It was deleted and both new tactics received new numbers
- It now names Defense Impairment, and Stealth is TA0112
- It was merged into Persistence
= Stealth kept TA0005, so dashboards filtering on that ID now show only part of the former tactic.
@@ siem-engineering-zero-hero-m05-use-cases-and-detection-engineering
summary: Build detections like software: a written use case, a versioned rule, test events and a response path.
minutes: 35
== overview
A use case says what bad outcome you want to notice and what someone will do about it. Detection engineering is the discipline of turning use cases into rules that are reviewed, tested, deployed and eventually retired.

It replaces the habit of saving an ad hoc search as an alert. Such alerts have no owner, no explanation and no test; when a parser changes they stop matching and nobody learns of it.

A good use case names the threat, the data required, the logic, the expected false positives, the severity and the first response step. If there is no action for the analyst, make it a dashboard or a hunting query instead of an alert. Do not buy or import hundreds of rules at once: each enabled rule is a promise to investigate what it produces.
== how
The lifecycle runs idea, data check, build, test, deploy, measure, retire.

Rules live in a Git repository. Sigma is a YAML format that describes detection logic independently of the SIEM; `sigma-cli`, built on pySigma, converts it into a backend's query language. Backends are installed as plugins (`sigma plugin install splunk`). A processing pipeline maps generic field names to yours. Conversion is not proof of correctness: a field name that does not exist converts cleanly and matches nothing.

Testing therefore needs events. Keep for each rule at least one event that must match and one similar event that must not. Capture them from a lab, with personal data removed. Run the tests on every change and after parser upgrades.

Deployment should be automated through the SIEM's API so production equals the repository. New rules run first in a silent mode that records matches without paging, which shows real volume before anyone is woken.

| Artefact | Question it answers |
|---|---|
| Use case text | why does this exist |
| Rule YAML | what exactly matches |
| Test events | does it still work |
| Runbook link | what do I do now |
| Metrics | is it worth keeping |

> [!GOTCHA] A rule with no matches in ninety days is either guarding a rare event or is broken. Only a replayed test event tells the two apart.
== diagram flow | Detection as code pipeline
Use case :: threat, data, response agreed
Pull request :: rule, test events and runbook together
CI :: converts the rule and runs the tests
Silent mode :: counts matches on live data
Production :: alerts analysts and is measured
== walkthrough
The use case is "an account is added to the local Administrators group outside provisioning". The examples write the rule, convert it and test it against events.
== example The rule
Matching the group by SID works on any display language. The filter names the one account allowed to do this routinely.

```yaml
title: Member added to local Administrators outside provisioning
id: 6d2f3a10-9c1e-4e57-9b36-2f0a4a7c1b55
status: experimental
description: A security group change grants local admin rights.
tags:
  - attack.persistence
  - attack.t1098
logsource:
  product: windows
  service: security
detection:
  selection:
    EventID: 4732
    TargetSid: 'S-1-5-32-544'
  filter_provisioning:
    SubjectUserName: 'svc-provision'
  condition: selection and not filter_provisioning
falsepositives:
  - Helpdesk adding temporary rights during an approved ticket
level: high
```
== example Convert it for the SIEM
`--without-pipeline` keeps the field names as written, which is right only if your events use them.

```bash
$ sigma convert --without-pipeline -t splunk rules/local_admin_added.yml
...
EventID=4732 TargetSid="S-1-5-32-544" NOT SubjectUserName="svc-provision"
```
== example Test must-match and must-not-match events
The jq filter mirrors the rule logic and labels each fixture.

```bash
$ cat tests/local_admin.jsonl
{"case":"helpdesk","EventID":4732,"TargetSid":"S-1-5-32-544","SubjectUserName":"j.doe"}
{"case":"automation","EventID":4732,"TargetSid":"S-1-5-32-544","SubjectUserName":"svc-provision"}
{"case":"users group","EventID":4732,"TargetSid":"S-1-5-32-545","SubjectUserName":"j.doe"}
$ jq -r '"\(.case): \(.EventID==4732 and .TargetSid=="S-1-5-32-544" and .SubjectUserName!="svc-provision")"' tests/local_admin.jsonl
helpdesk: true
automation: false
users group: false
```
== fail sigma convert reports an unknown target
cause: The backend plugin for that SIEM is not installed in this environment, which often happens in a fresh CI runner.
fix: Install the plugin as a pinned step of the pipeline, and pin the sigma-cli version so conversions stay reproducible.
check: sigma plugin list
== fail The converted query returns nothing although matching events exist
cause: Field names differ in the SIEM, for example `winlog.event_data.TargetSid` instead of `TargetSid`.
fix: Apply or write a processing pipeline that maps the names, and add a test that runs the converted query against indexed fixtures.
check: curl -s -H 'Content-Type: application/json' 'http://localhost:9200/logs-windows/_count' -d '{"query":{"exists":{"field":"TargetSid"}}}'
```output
{"count":0,"_shards":{"total":1,"successful":1,"skipped":0,"failed":0}}
```
== fail The rule was correct in review but disappeared from production
cause: Someone edited or disabled it in the console and the change was never recorded, or a content update overwrote it.
fix: Deploy from the repository on a schedule, restrict console editing, and report drift between the two.
check: diff <(yq -r '.id' rules/*.yml | grep -v '^---' | sort) <(sort deployed_ids.txt)
```output
2d1
< 6d2f3a10-9c1e-4e57-9b36-2f0a4a7c1b55
```
== practice
Write a use case and Sigma rule for a new entry in a Linux user's `authorized_keys` file, using file events from auditd or your endpoint agent. Commit one matching and two non-matching fixtures (a read of the file, and an edit of `known_hosts`). Success means the conversion runs without error and your test prints true, false, false.
== real
Small teams get far with a repository, a conversion job and a handful of fixtures. Larger ones add a catalogue that records owner, last test date, alert volume and true positive rate per rule, and hold a monthly review to retire or rework the worst. The difficulty is rarely the query language; it is keeping data dependencies visible, so that an application team removing a log field learns that it feeds a detection.
== takeaways
- Start from a harm and a response, not from a query that is easy to write.
- Version the rule, its test events and its runbook together.
- Conversion success does not prove the fields exist.
- Run new rules silently until their volume is understood.

> [!TIP] Put the first three triage steps inside the rule description. The person reading the alert at night will not search a wiki for them.
== quiz
? A converted rule runs without errors but never matches known test activity. What is most likely?
+ The query uses field names that the indexed events do not have
- The backend plugin silently removed the condition
- Sigma rules only match events older than one day
- The rule level is too low for the search to run
= A missing field is not a syntax error, so nothing warns you.
? Which belongs in a use case but not in the query itself?
+ What the analyst should do when it fires
- The event ID that selects the records
- The group identifier being compared
- The account excluded by the filter
= Response guidance explains how to act; the other items are match logic.
? Why keep a must-not-match fixture?
+ It catches changes that broaden the rule and create noise
- It proves the SIEM is receiving events at all
- It is needed for sigma-cli to perform a conversion
- It increases the severity assigned to real matches
= Positive tests catch silence; negative tests catch over-matching.
? What is silent mode used for?
+ Measuring a new rule on live data before analysts receive its alerts
- Hiding alerts about privileged users from the SOC
- Running a rule without reading any events
- Converting a rule without installing a backend
= It reveals real volume and obvious false positives safely.
? A rule has not fired in three months. What should you do?
+ Replay its test event and confirm the alert still appears
- Delete it, because unused rules only add cost
- Lower its conditions until it starts matching
- Raise its severity so the next match is noticed
= Silence is ambiguous until a known event proves the chain works.
@@ siem-engineering-zero-hero-m06-false-positive-tuning
summary: Measure which alerts waste analyst time and narrow them without creating blind spots.
minutes: 30
== overview
A false positive is an alert where the rule matched but nothing needed doing. A small number is normal. A flood trains people to close alerts without reading them, and the real one goes with the rest.

Tuning is the controlled process of reducing that waste: measure per rule, find what the noisy alerts have in common, make the narrowest change that removes them, and verify that the attack the rule was built for is still caught.

It is worth separating three outcomes. A **true positive** needs response. A **benign true positive** did what the rule describes, such as an approved scanner probing hosts. A **false positive** did not. Each calls for a different fix.

Do not tune by disabling a rule that covers a severe risk, and do not exclude an entire subnet or the word `admin` to make a queue shorter.
== how
Tuning needs closure data. Every closed alert records a disposition, the rule, the main entities and a short reason. From that you compute **precision** per rule (true positives divided by all closed alerts) and the analyst minutes each rule consumes.

Noise is usually concentrated: a few rules, and within a rule a few entities. Group closed false alerts by host, user, process and parent process to find the repeating combination.

Then pick the weakest tool that works.

| Method | Effect | Risk |
|---|---|---|
| Fix parser or data | removes wrong matches | low |
| Tighten logic | needs more conditions to match | may miss variants |
| Scoped exception | skips one known combination | attacker can imitate it |
| Suppression | one alert per entity per period | hides repeat activity |
| Lower severity | still recorded, no page | may be ignored |

An exception should match several attributes at once (this script, run by this account, on this host), carry an owner, a ticket and an expiry date, and live in version control. Suppression and exceptions are different: suppression limits repeats of an alert you still want; an exception says you do not want it.

> [!GOTCHA] An exclusion on a process file name alone, such as `backup.exe`, lets anyone who renames their tool to `backup.exe` pass unnoticed. Include the full path, the signer or hash, and the account.
== diagram flow | One tuning cycle
Closed alerts :: dispositions with reasons
Rank rules :: precision and hours spent
Find pattern :: repeating entity combination
Narrow change :: logic or scoped exception with expiry
Regression test :: attack fixture must still match
== walkthrough
Compute precision from an export of closed alerts, find the entity behind the noisiest rule, and apply suppression without hiding the rule.
== example Precision per rule
The export has one row per closed alert. `tp` means action was needed.

```bash
$ cat closed.csv
rule,disposition,host
encoded_powershell,fp,mgmt01
encoded_powershell,fp,mgmt01
encoded_powershell,fp,mgmt01
encoded_powershell,tp,hr-07
new_local_admin,tp,db02
new_local_admin,fp,mgmt01
$ awk -F, 'NR>1{n[$1]++; if($2=="tp") t[$1]++} END{for(r in n) printf "%s %d %.2f\n", r, n[r], t[r]/n[r]}' closed.csv | sort -k3n
encoded_powershell 4 0.25
new_local_admin 2 0.50
```
== example Which entity produces the noise
Three of the four alerts of the worst rule come from the same management host.

```bash
$ awk -F, '$1=="encoded_powershell" && $2=="fp"{print $3}' closed.csv | sort | uniq -c
      3 mgmt01
```
== example Suppress repeats in Splunk
These settings keep one alert per host for four hours; the search and its matches are unchanged.

```text
# savedsearches.conf
[Encoded PowerShell]
alert.suppress = 1
alert.suppress.fields = host
alert.suppress.period = 4h
```
== fail A real intrusion was excluded by an old exception
cause: A broad exception added during a migration never expired, and an attacker later used the same excluded host.
fix: Give every exception an expiry and owner, scope it to the process and account as well as the host, and review expiring entries weekly.
check: awk -F, -v today=2026-12-29 'NR>1 && $4<today' exceptions.csv
```output
encoded_powershell,mgmt01,CHG-1042,2026-06-30
```
== fail Precision looks excellent but analysts complain of noise
cause: Alerts are bulk closed as true positive, or benign activity is recorded that way because no other choice exists.
fix: Offer benign true positive as its own disposition, require a reason, and audit a sample of closures each month.
check: cut -d, -f2 closed_december.csv | sort | uniq -c
```output
      2 fp
    611 tp
```
== fail The tuned rule no longer matches the attack simulation
cause: A new condition assumed an attribute the malicious case does not have, such as requiring an interactive logon.
fix: Revert, run the fixtures before merging any tuning change, and add the missed case as a permanent test.
check: ./run_tests.sh encoded_powershell
```output
FAIL attack_fixture: expected match, got none
```
== practice
Create a CSV of thirty closed alerts across three rules with invented dispositions, hosts and parent processes. Compute precision and find the most common false combination. Write one exception that names at least three attributes and an expiry, then show with a second script that it removes the false rows and keeps every true one.
== real
SOCs often review the five rules that consumed most analyst time each week. A useful target is time saved without lost coverage, not a particular precision figure: a critical rule that is right one time in ten may still be worth it, while a low severity rule at that rate is not. Fixes outside the SIEM are often best, such as signing the administration scripts or moving scanners to a documented source address.
== takeaways
- Measure by rule and by entity before changing anything.
- Separate benign true positives from genuine false matches.
- Scope exceptions on several attributes, with owner and expiry.
- Re-run the attack fixtures after every tuning change.

> [!TIP] Make the closure form require one sentence of "why this was benign". Those sentences usually name the exception condition for you.
== quiz
? An approved vulnerability scanner triggers a port scan rule. What is the best classification and fix?
+ Benign true positive, with a narrow exception for the scanner's address and schedule
- False positive, fixed by disabling the port scan rule
- True positive, escalated as an incident each time
- False positive, fixed by dropping all traffic logs from its subnet
= The rule worked correctly; only that known activity needs to be excluded.
? Which exception is safest?
+ Script path, service account and host together, expiring in 90 days
- Any process whose file name matches the script
- Every alert from the management subnet
- All activity by accounts containing the letters svc
= More required attributes are harder to imitate, and expiry forces review.
? How does alert suppression differ from an exception?
+ Suppression limits repeat notifications while the behaviour is still detected
- Suppression deletes the matching events from the index
- Suppression applies only to authentication rules
- Suppression permanently removes the entity from the search
= It throttles alerts rather than declaring the activity acceptable.
? A rule has precision 0.1 but detects deletion of backups. What is a reasonable action?
+ Study the false cases and narrow the logic while keeping the rule active
- Disable it because nine in ten alerts are wasted
- Suppress all its alerts for thirty days
- Lower it to informational and never review it
= The impact of a miss is high, so improve it rather than remove it.
? Why record a reason when closing an alert?
+ It shows the shared pattern that the next tuning change should target
- It increases the rule precision automatically
- It is needed for the SIEM to index the alert
- It prevents the same alert from firing again
= Dispositions without reasons tell you which rules are noisy but not why.
@@ siem-engineering-zero-hero-m07-soar-automation
summary: Automate enrichment and reversible containment with guardrails, approvals and a full audit trail.
minutes: 35
== overview
SOAR (security orchestration, automation and response) runs playbooks: programs that take an alert, gather context from other systems, decide, act and record what happened. Products include Splunk SOAR, Cortex XSOAR, Tines and Shuffle, and many teams write small services of their own.

The value is in the repetitive first ten minutes: who is this user, is the address known bad, what else did the host do, is there an open ticket. A playbook does that in seconds and the same way every time.

Automation also repeats mistakes at machine speed. Do not automate an action whose wrong execution you cannot quickly undo, such as deleting mailboxes or wiping a laptop, and do not automate a process that humans cannot yet describe step by step. Anyone able to trigger your alert may be able to trigger your response.
== how
A playbook has a trigger, enrichment steps, a decision, actions and a record. Engines persist the state of each run so that a restart resumes instead of repeating.

**Idempotency** matters because alerts are redelivered: blocking the same address twice must be harmless. Use the alert ID as a key and check current state before acting.

Classify actions by risk.

| Tier | Example | Approval |
|---|---|---|
| Read only | reputation lookup, recent logins | none |
| Reversible | block address for 1 hour, revoke sessions | automatic with limits |
| Disruptive | isolate server, disable account | human approves |
| Destructive | delete data, reimage | not automated |

Guardrails include an allow list of assets never to be blocked (gateways, resolvers, the collector), a rate limit such as at most five isolations per hour, a time limit on every block, and a manual stop switch. The credentials of the automation platform are among the most powerful in the company: scope each integration to the exact calls it needs and log every use.

Failure handling must be explicit. If enrichment times out, continue and mark the case as incomplete; if a containment call fails, say so loudly rather than showing a green run.

> [!GOTCHA] Attackers control many alert fields, such as user names, file names and email subjects. Passing them into a shell command or a query string unescaped turns the response system into a way in.
== diagram flow | Guarded containment playbook
Alert :: carries ID, source address and user
Enrich :: reputation, asset role, recent activity
Guardrails :: allow list, rate limit, duplicate check
Act :: time-limited block, or ask for approval
Record :: ticket with inputs, decision and result
== walkthrough
Write the decision logic so it can be tested without touching anything, then apply a block that expires on its own, and deactivate a leaked access key in a reversible way.
== example Decision logic with guardrails
The function only decides. Parsing the address with `ipaddress` rejects anything that is not one.

```python
import ipaddress

NEVER_BLOCK = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "192.0.2.10/32")]

def decide(raw_ip, score):
    try:
        ip = ipaddress.ip_address(raw_ip)
    except ValueError:
        return "reject: not an address"
    if any(ip in net for net in NEVER_BLOCK):
        return "escalate: protected address"
    return "block 1h" if score >= 80 else "ticket only"

for raw, score in [("203.0.113.7", 95), ("192.0.2.10", 99),
                   ("198.51.100.4", 40), ("203.0.113.7; id", 95)]:
    print(f"{raw!r} -> {decide(raw, score)}")
```
```output
'203.0.113.7' -> block 1h
'192.0.2.10' -> escalate: protected address
'198.51.100.4' -> ticket only
'203.0.113.7; id' -> reject: not an address
```
== example A block that removes itself
An nftables set with timeouts means a forgotten block cannot last for ever. A rule in the input chain must reference the set for it to drop traffic.

```bash
$ sudo nft add set inet filter soar_block '{ type ipv4_addr; flags timeout; }'
$ sudo nft add rule inet filter input ip saddr @soar_block drop
$ sudo nft add element inet filter soar_block '{ 203.0.113.7 timeout 1h }'
$ sudo nft list set inet filter soar_block
table inet filter {
	set soar_block {
		type ipv4_addr
		flags timeout
		elements = { 203.0.113.7 timeout 1h expires 59m55s }
	}
}
```
== example Deactivate a leaked key instead of deleting it
An inactive key stops working but can be restored, and its history stays available for the investigation.

```bash
$ aws iam update-access-key --user-name ci-legacy --access-key-id AKIAIOSFODNN7EXAMPLE --status Inactive
$ aws iam list-access-keys --user-name ci-legacy --query 'AccessKeyMetadata[].[AccessKeyId,Status]' --output text
AKIAIOSFODNN7EXAMPLE	Inactive
```
== fail The playbook reports success but the attacker is still connected
cause: The set was populated but no rule references it, or established connections were accepted by an earlier rule.
fix: Verify the effect rather than the API response, place the drop before the established-state accept, and close existing sessions where needed.
check: sudo nft list chain inet filter input
```output
table inet filter {
	chain input {
		type filter hook input priority filter; policy accept;
		ct state established,related accept
		ip saddr @soar_block drop
	}
}
```
== fail Hundreds of accounts are disabled within minutes
cause: A faulty detection update produced mass alerts and the playbook had no rate limit or approval step.
fix: Add a circuit breaker that stops automatic containment above a threshold, require approval for account disabling, and keep a tested bulk rollback.
check: grep -c 'action=disable_user' soar-audit.log
```output
317
```
== fail Actions run twice for one alert
cause: The SIEM retried its webhook after a timeout and the playbook did not remember the alert ID.
fix: Store processed IDs, respond to the webhook quickly, and make each action check the current state first.
check: grep -c 'alert_id=a-10482 ' soar-audit.log
```output
2
```
== practice
Extend the decision script so that it also takes an alert ID, ignores an ID it has already handled, and refuses to block more than three distinct addresses per run. Feed it a list containing a duplicate and five bad addresses. Success is three blocks, one "duplicate" and two "rate limited" lines.
== real
Good programmes begin with enrichment only and measure minutes saved. Containment is added for a few well understood cases, first as a button an analyst presses, then automatically once months of presses were all correct. Playbooks break when an integrated API changes, so they are tested on a schedule with synthetic alerts, and someone owns each one.
== takeaways
- Automate context gathering first; it is safe and saves the most time.
- Make containment reversible, time limited and idempotent.
- Treat alert fields as hostile input.
- Protect and audit the automation platform's own credentials.

> [!TIP] Add a dry-run flag that every action honours. It lets you replay last month's alerts through a new playbook and read what it would have done.
== quiz
? Which action is the best candidate for full automation?
+ Looking up the reputation of an address and attaching it to the case
- Wiping a laptop that matched a malware signature
- Disabling a domain administrator after one failed login
- Deleting every email with a similar subject line
= It is read only, frequent and harmless if wrong.
? Why put a timeout on an automated address block?
+ A mistaken or forgotten block is removed without anyone acting
- Firewalls reject set elements that have no expiry
- It stops the alert from being raised a second time
- Attackers cannot change their address before it expires
= Expiry bounds the damage of a wrong decision.
? A playbook builds a shell command from the alert's user name. What is the risk?
+ A crafted name could run commands on the automation server
- Long names would make the alert fail to index
- The command would be logged twice in the audit trail
- User names are case sensitive on some systems
= Alert data is attacker influenced; use APIs with parameters and validate input.
? What does idempotency protect against?
+ Redelivered alerts causing the same change or ticket to be created again
- Enrichment services returning outdated reputation data
- Analysts approving an action without reading it
- Credentials of the platform being stolen
= Processing the same alert twice should have the effect of processing it once.
? An enrichment service is down when an alert arrives. What should happen?
+ Continue the run and mark the case so the missing context is visible
- Discard the alert until the service is available again
- Treat the missing score as proof that the address is safe
- Block the address because it could not be checked
= Failure must be visible and must not silently bias the decision.
@@ siem-engineering-zero-hero-m08-retention-and-compliance
summary: Decide how long each log is kept, in which tier, and prove it has not been altered or lost.
minutes: 30
== overview
Retention answers two questions: how far back can an investigator look, and what do law and contracts require you to keep or to delete. Intrusions are often found months after they start, so a two-week window leaves the first stages invisible.

Keeping everything searchable on fast disk is unaffordable at volume, and keeping personal data without a reason breaks privacy principles such as the GDPR's storage limitation. Retention policy balances investigation, obligation, cost and privacy, per log class.

Do not copy a number from another company. Ask which rules apply to you. PCI DSS 4.0, requirement 10.5.1, asks for at least 12 months of audit log history with the latest three months immediately available, for systems in its scope. Other regimes set their own periods or only require that you set one and follow it.
== how
Data moves through tiers as it ages: **hot** for ingestion and frequent search, **warm** for occasional search, **cold or frozen** on cheaper or object storage, and finally **archive** or deletion. Elasticsearch drives this with index lifecycle management (ILM), which rolls an index over by size or age and then applies phases; `min_age` for later phases counts from rollover. Splunk ages buckets from hot to warm, cold and frozen, and frozen data is deleted unless you archive it.

Integrity needs controls separate from the SIEM administrators. Export to object storage with a write-once lock (S3 Object Lock in compliance mode prevents deletion or shortened retention until the date passes, even by the root user), keep the bucket in a separate account and record checksums.

| Log class | Hot | Total kept | Reason |
|---|---|---|---|
| Authentication, admin audit | 90 days | 12+ months | investigations, audits |
| Endpoint telemetry | 30 days | 6 to 12 months | hunting, volume |
| Firewall flow | 14 days | 90 days | very high volume |
| Application debug | none | days | rarely evidence |

The table is an illustration to argue about, not a standard. A legal hold overrides deletion for the data it names.

> [!GOTCHA] An archive that has never been restored is an assumption. Format changes, lost encryption keys and missing index settings are discovered during an incident unless you practise retrieval.
== diagram layers | Retention tiers
Hot :: fast disk, detections and daily triage
Warm :: read only, slower hardware
Cold or frozen :: object storage backed, occasional search
Locked archive :: write once copy with checksums
Deletion :: documented end of life, unless on legal hold
== walkthrough
Size the storage first, express the policy as ILM, then prove that archived files are intact.
== example Size the tiers
200 GB of raw logs a day, assumed to occupy the same size per copy once indexed. Measure your own ratio before buying.

```python
daily_gb = 200
tiers = [("hot", 30, 2), ("warm", 60, 2), ("archive", 365, 1)]

for name, days, copies in tiers:
    ratio = 0.15 if name == "archive" else 1.0
    print(f"{name:8}{daily_gb * days * copies * ratio / 1000:7.2f} TB")
```
```output
hot       12.00 TB
warm      24.00 TB
archive   10.95 TB
```
== example An ILM policy for authentication logs
Attach it through the index template of the data stream.

```bash
$ curl -s -X PUT -H 'Content-Type: application/json' http://localhost:9200/_ilm/policy/auth-logs -d '{
  "policy": {"phases": {
    "hot":    {"actions": {"rollover": {"max_primary_shard_size": "50gb", "max_age": "1d"}}},
    "warm":   {"min_age": "30d", "actions": {"forcemerge": {"max_num_segments": 1}}},
    "delete": {"min_age": "365d", "actions": {"delete": {}}}
  }}}'
{"acknowledged":true}
```
== example Verify an archive against its manifest
The manifest was written at export time and stored under the same lock.

```bash
$ sha256sum -c manifest-2026-11.sha256
auth-2026-11-01.json.gz: OK
auth-2026-11-02.json.gz: OK
auth-2026-11-03.json.gz: OK
```
== fail Old indices are never moved or deleted
cause: The index template does not name the lifecycle policy, or rollover cannot happen because of a missing write alias or data stream.
fix: Set `index.lifecycle.name` in the template, use a data stream, and watch for indices stuck in an error step.
check: curl -s 'http://localhost:9200/logs-auth/_ilm/explain?filter_path=indices.*.managed'
```output
{"indices":{".ds-logs-auth-2026.06.01-000001":{"managed":false}}}
```
== fail Deleting an archived object is refused when privacy cleanup runs
cause: The object is under a compliance mode retention date, which no principal can lift before it expires.
fix: Choose retention periods before writing, use governance mode where authorised early deletion must be possible, and keep personal fields out of the locked copy where you can.
check: aws s3api get-object-retention --bucket example-log-archive --key auth/2026-11-01.json.gz
```output
{
    "Retention": {
        "Mode": "COMPLIANCE",
        "RetainUntilDate": "2027-11-02T00:00:00+00:00"
    }
}
```
== fail A restored archive fails its checksum
cause: The file was truncated during export or rewritten afterwards.
fix: Compare with the previous object version, re-export from a surviving copy, and verify checksums at write time and on a schedule.
check: sha256sum -c --quiet manifest-2026-11.sha256
```output
auth-2026-11-02.json.gz: FAILED
sha256sum: WARNING: 1 computed checksum did NOT match
```
== practice
Write a retention table for four log sources you know, with a reason for every number. Create the matching ILM policy on a test cluster with very short ages (minutes), add `indices.lifecycle.poll_interval` of one minute, and watch `_ilm/explain` move an index through phases until it is deleted.
== real
Policy is agreed between security, legal, privacy and whoever pays the storage bill, and reviewed yearly. Auditors commonly ask to see an event from many months back, so teams rehearse that request. The expensive surprise is volume growth: a new source can double storage and force shorter retention for everything unless each class has its own budget.
== takeaways
- Retention is set per log class, with a written reason for each period.
- Keep an integrity protected copy outside the reach of SIEM administrators.
- Verify and restore archives on a schedule.
- Compliance lock cannot be undone, so decide before writing.

> [!TIP] For each tier write down the time it takes to get an answer from it. "Kept for a year" means little if a restore takes three days during an incident.
== quiz
? Under PCI DSS 4.0 requirement 10.5.1, what must be available for in-scope audit logs?
+ At least 12 months of history, the latest three months immediately
- Three months of history, the latest month immediately
- Seven years of history, all of it immediately
- Twelve months of history, none of it needing to be immediate
= The requirement names both the total period and the readily available part.
? Why keep archives in a separate account with object lock?
+ An intruder or administrator of the SIEM cannot then alter or erase the copy
- Object lock makes searches of the archive much faster
- Separate accounts remove the need for checksums
- Locked objects take less storage space
= Integrity depends on separating who can write from who can destroy.
? In ILM, what does a warm phase min_age of 30d count from once an index has rolled over?
+ The time of rollover
- The time the policy was created
- The timestamp of its oldest document
- The time the cluster was started
= Ages of later phases are measured from rollover.
? A compliance mode object must be removed early. What can be done?
+ Nothing until the retention date; plan periods before writing
- The account root user can override the lock
- An administrator can switch it to governance mode first
- Deleting the bucket removes the locked objects
= Compliance mode cannot be shortened or bypassed by any user.
? What shows that a log archive is usable?
+ A recent restore that was searched and matched its checksums
- A lifecycle policy that reports acknowledged
- A monthly increase in the size of the bucket
- An entry in the retention policy document
= Only retrieving the data proves it can be retrieved.
@@ siem-engineering-zero-hero-m09-high-volume-scaling
summary: Size ingestion, buffering and indexing for peak load and find the stage that limits throughput.
minutes: 40
== overview
A SIEM that keeps up on a quiet day can fall hours behind during exactly the event you bought it for: scans, outages and attacks all multiply log volume. Scaling means designing for the peak, absorbing bursts and degrading in a planned order.

The unit of work is events per second (EPS) and bytes per second. Both matter, because parsing cost follows event count while disk and network follow bytes.

Before adding hardware, reduce needless data: drop health check noise, stop logging the same event twice, and remove fields nobody queries. Do not add a broker or a second cluster to a deployment that handles a few hundred events per second; the extra moving parts fail more often than the load would.
== how
A large pipeline is collectors, a broker, parsers and an indexing cluster, each scaled separately.

In **Kafka**, a topic is split into partitions and each partition is read by one consumer in a group, so the partition count caps parallelism. The broker keeps data for its retention period whether or not it was read, which covers an indexer outage only if retention exceeds the outage plus catch-up time. **Lag** is the difference between the newest offset and the consumer's committed offset.

In **Elasticsearch**, writes go to primary shards and are copied to replicas. Each node has a write thread pool with a bounded queue; when it fills, requests are rejected with status 429 and the client must retry with backoff. Elastic's guidance is to aim for shards of roughly 10 to 50 GB: thousands of tiny shards waste heap, huge ones recover slowly.

| Symptom | Likely limit | Lever |
|---|---|---|
| Broker lag grows | parser CPU | more consumers, simpler grok |
| 429 rejections | indexing I/O | more hot nodes, bigger batches |
| One partition lags | skewed key | change partition key |
| Searches slow ingestion | shared nodes | separate tiers, limit searches |

Expensive grok with many alternatives is often the first bottleneck; `dissect` is cheaper for fixed layouts.

> [!GOTCHA] Keying messages by source host keeps each host's events ordered but sends all of a very chatty firewall to one partition, so adding consumers does not help it.
== diagram flow | Buffered ingestion at scale
Collectors :: batch and compress near the source
Kafka topic :: partitioned, retains data for replay
Parser group :: one consumer per partition at most
Hot data nodes :: index primaries and replicas
Alerting :: watches lag and rejections
== walkthrough
Calculate the requirement, then look at the two places that show backlog: consumer lag and indexing rejections.
== example Turn EPS into bytes, consumers and partitions
The per consumer rate comes from a load test of your own parser.

```python
import math

avg_eps, event_bytes, peak_factor, per_consumer_eps = 20_000, 800, 3, 4_000

peak_eps = avg_eps * peak_factor
print(f"daily raw  : {avg_eps * event_bytes * 86400 / 1e9:.0f} GB")
print(f"peak rate  : {peak_eps} EPS, {peak_eps * event_bytes / 1e6:.0f} MB/s")
print(f"consumers  : {math.ceil(peak_eps / per_consumer_eps)}")
```
```output
daily raw  : 1382 GB
peak rate  : 60000 EPS, 48 MB/s
consumers  : 15
```
== example Read consumer lag
Partition 2 is far behind the others, which points at skew rather than general shortage.

```bash
$ kafka-consumer-groups.sh --bootstrap-server kafka01:9092 --describe --group siem-parsers
GROUP        TOPIC    PARTITION CURRENT-OFFSET LOG-END-OFFSET LAG     CONSUMER-ID    HOST          CLIENT-ID
siem-parsers raw-logs 0         8812004        8812310        306     parser-1-9f1c  /10.0.4.11    parser-1
siem-parsers raw-logs 1         8790112        8790391        279     parser-2-2b7a  /10.0.4.12    parser-2
siem-parsers raw-logs 2         11023876       13440001       2416125 parser-3-77de  /10.0.4.13    parser-3
```
== example Look for rejected writes
A rising `rejected` count means clients are being pushed back.

```bash
$ curl -s 'http://localhost:9200/_cat/thread_pool/write?v&h=node_name,active,queue,rejected'
node_name active queue rejected
hot-1          8    12        0
hot-2          8  9874    15422
hot-3          8     9        0
```
== fail Indexing returns es_rejected_execution_exception
cause: One node's write queue is full, often because it holds more of the active write shards than its peers.
fix: Balance primaries across hot nodes, send larger bulk requests from fewer threads, honour 429 with exponential backoff, then add capacity.
check: curl -s 'http://localhost:9200/_cat/shards/.ds-logs-*?v&h=node,prirep,state' | grep -c '^hot-2'
```output
19
```
== fail Events disappeared after a weekend indexer outage
cause: Topic retention was shorter than the outage, so Kafka removed segments the consumers had not read.
fix: Set retention from the longest outage you plan to survive plus catch-up time, and alert while the margin is shrinking.
check: kafka-configs.sh --bootstrap-server kafka01:9092 --describe --entity-type topics --entity-name raw-logs
```output
Dynamic configs for topic raw-logs are:
  retention.ms=43200000 sensitive=false synonyms={DYNAMIC_TOPIC_CONFIG:retention.ms=43200000, DEFAULT_CONFIG:log.retention.hours=168}
```
== fail Adding parser instances does not increase throughput
cause: The group already has as many consumers as partitions, so extra instances sit idle.
fix: Increase the partition count, bearing in mind that key to partition assignment changes, or make each parser faster.
check: kafka-topics.sh --bootstrap-server kafka01:9092 --describe --topic raw-logs | head -n 1
```output
Topic: raw-logs	TopicId: Qm1Zc0pXT8a9x2hKb4n7Lw	PartitionCount: 3	ReplicationFactor: 3	Configs: retention.ms=43200000
```
== practice
Using the sizing script, enter your own numbers (or 5,000 EPS of 600 bytes with a factor of 4) and decide partitions, replication and retention hours for a 24-hour indexer outage. Show the disk the broker needs as daily bytes times retention days times replication. Success is a one-page calculation someone else can check, with every assumed number marked.
== real
Large SOCs publish a degradation order: authentication, admin audit and endpoint alerts are never delayed; flow and debug streams are sampled or diverted to object storage first. Separate topics per priority make that possible. Load tests replay captured events at twice peak before upgrades. Cost pressure is constant, so teams report volume by source owner to make noisy producers visible.
== takeaways
- Design for peak and for catch-up after an outage, not the daily average.
- Partitions limit parser parallelism and keys decide balance.
- 429 is backpressure to honour, not an error to ignore.
- Protect high value sources with their own lane.

> [!TIP] Graph "seconds behind" rather than message count for lag. An analyst can act on "authentication detections are 40 minutes late".
== quiz
? A topic has 6 partitions and 10 parsers in one group. How many parsers receive data?
+ Six, and four stay idle
- Ten, sharing every partition equally
- One, chosen as the group leader
- Three, because replicas use the rest
= A partition is assigned to at most one consumer in a group.
? Only one partition shows large lag. What does that suggest?
+ A hot key or a slow consumer for that partition, not overall shortage
- The broker retention is configured too long
- The indexing cluster has stopped accepting writes
- All parsers are running out of CPU together
= A general shortage would raise lag on every partition.
? How should a shipper react to HTTP 429 from a bulk request?
+ Keep the events and retry them after an increasing delay
- Drop the batch and continue with newer events
- Retry immediately on more parallel connections
- Treat the events as successfully indexed
= The cluster is asking for less pressure; retrying harder makes it worse.
? Indexers may be down for 24 hours. What must the broker retention cover?
+ The outage plus the time needed to work through the backlog
- Only the average time between two consumer polls
- The hot tier retention of the SIEM
- One hour, since producers will buffer the rest
= Unread data is deleted when retention passes regardless of consumers.
? Why is daily average EPS a poor sizing basis?
+ Bursts during attacks and outages can be several times higher
- Averages cannot be converted into bytes per second
- Brokers only accept configuration in peak units
- Indexers store events only during peak hours
= The system must work at the moments when volume is highest.
@@ siem-engineering-zero-hero-m10-enterprise-siem-architecture
summary: Design a multi-site SIEM with clear data placement, access boundaries, self-monitoring and cost ownership.
minutes: 40
== overview
An enterprise SIEM serves several regions, business units and legal regimes. The design questions change from "how do I parse this" to where data lives, who may see it, what happens when a component fails, and who pays for each gigabyte.

The goal is a platform where detections apply everywhere, data stays where law requires, and a blind spot is noticed by the system before an attacker benefits from it.

Centralizing everything is simplest to search and often the wrong answer: transfer costs and residency rules push toward regional storage with federated search. Do not build federation across five regions for one team in one country. Also resist running two SIEMs indefinitely during a migration; split detections end up owned by nobody.
== how
Three common shapes exist.

| Shape | Data | Strength | Weakness |
|---|---|---|---|
| Central | one cluster | simple rules and search | transfer cost, residency |
| Federated | per region, searched together | data stays local | slower, partial results |
| Tiered | SIEM for detections, data lake for bulk | cheaper retention | two query surfaces |

In Elasticsearch, cross-cluster search addresses a remote index as `eu:logs-auth-*`; Splunk uses distributed or federated search. A detection that runs centrally over remote data must report which regions answered, or an unreachable region looks like a quiet one.

Access control follows data classes. Analysts see security events; fields with personal content may be masked outside the region; platform administrators should not be able to erase the audit trail of their own actions. Some fine grained controls, such as document and field level security in Elasticsearch, depend on the licence tier.

The SIEM must monitor itself: ingestion per source against an expected baseline, parser failure rate, detection run failures, and scheduled searches that are skipped. These alerts need a path that does not depend on the SIEM being healthy.

> [!GOTCHA] A federated search that skips an unavailable remote cluster can return a successful, smaller result. A rule built on it reports no threat where it simply did not look.
== diagram map | Enterprise SIEM responsibilities | SIEM platform
Source inventory :: every feed has an owner and expected rate
Regional storage :: data kept where policy requires
Detection catalogue :: one repository deployed everywhere
Access model :: roles by data class and region
Self monitoring :: independent alerts on gaps and failures
Cost reporting :: volume charged back to producers
== walkthrough
Check that every region answers, find sources that have gone quiet, and give a regional analyst only regional data.
== example Are all remote clusters reachable
The US cluster is disconnected, so global rules are currently partial.

```bash
$ curl -s 'http://localhost:9200/_remote/info?filter_path=*.connected'
{"eu":{"connected":true},"us":{"connected":false}}
```
== example Compare the inventory with what arrived
`minutes_ago` comes from a query for the newest event per source.

```python
inventory = {"dc01": 5, "vpn01": 15, "fw-eu": 5, "okta": 60}
minutes_ago = {"dc01": 2, "vpn01": 190, "okta": 12}

for source, allowed in inventory.items():
    seen = minutes_ago.get(source)
    if seen is None:
        print(f"MISSING {source}: never seen in window")
    elif seen > allowed:
        print(f"SILENT  {source}: {seen} min, limit {allowed}")
```
```output
SILENT  vpn01: 190 min, limit 15
MISSING fw-eu: never seen in window
```
== example A role limited to one region's indices
Index patterns are the simplest boundary and work without document level rules.

```bash
$ curl -s -X PUT -H 'Content-Type: application/json' http://localhost:9200/_security/role/soc_eu -d '{
  "indices": [{"names": ["logs-*-eu"], "privileges": ["read", "view_index_metadata"]}]
}'
{"role":{"created":true}}
```
== fail Global detections miss activity in one region
cause: The remote cluster was unreachable or set to be skipped, and nothing alerted on the partial result.
fix: Monitor remote connectivity and result metadata, alert when a region is skipped, and rerun the rule over the gap after recovery.
check: curl -s 'http://localhost:9200/_cluster/settings?filter_path=**.us.skip_unavailable'
```output
{"persistent":{"cluster":{"remote":{"us":{"skip_unavailable":"true"}}}}}
```
== fail An analyst gets a security exception searching another region
cause: The role grants only the local index pattern. This is correct if the boundary is intended and wrong if the analyst covers both.
fix: Grant access through a separate, time limited role with an approval record instead of widening the base role.
check: curl -s -u ana 'http://localhost:9200/logs-auth-us/_count?filter_path=error.type'
```output
{"error":{"type":"security_exception"}}
```
== fail Storage budget is exhausted mid-quarter
cause: A team enabled verbose logging and no per source quota or volume alert existed.
fix: Alert on day over day growth per source, agree quotas with owners, and route excess to cheap storage instead of the hot tier.
check: curl -s 'http://localhost:9200/_cat/indices/.ds-logs-*?h=index,store.size&s=store.size:desc' | head -n 2
```output
.ds-logs-app.checkout-default-2026.12.28-000412 310.4gb
.ds-logs-system.auth-default-2026.12.28-000101   18.2gb
```
== practice
Design a SIEM for a company with sites in the EU, the US and India and write it on two pages: where each log class is stored, how a rule runs across regions, three roles and what each cannot do, four self-monitoring alerts, and what still works if the central cluster is down for a day. Verify it by walking one stolen-credential incident through your design and naming where every piece of evidence is found.
== real
Architecture decisions are recorded with their reasons because they outlive the people who made them. Migrations run detections in both platforms only for a bounded period, comparing alerts rule by rule before switching. The durable problems are organisational: sources without owners, teams that change log formats without notice, and costs that nobody can attribute. A source contract that states fields, volume and a contact addresses all three.
== takeaways
- Decide data placement from law, cost and query needs before choosing a product shape.
- Treat partial federated results as a failure to be reported.
- Watch the platform from outside the platform.
- Give every source an owner, an expected rate and a budget.

> [!TIP] Once a quarter, stop one collector in each region deliberately and time how long it takes for someone to notice.
== quiz
? A global rule returns no matches while one remote cluster is down and skipped. What is the correct reading?
+ The result is incomplete and says nothing about the missing region
- The missing region had no suspicious activity
- The rule has been automatically replayed on the remote
- The central cluster holds a copy of the remote events
= Absence of results from data never searched is not evidence.
? What is the main reason to keep logs in their region and search them remotely?
+ Residency rules and transfer cost make central copies difficult
- Remote search is always faster than searching locally
- Detection rules cannot be shared by two clusters
- Regional storage removes the need for retention policies
= Federation trades some speed and reliability for data placement.
? Why should pipeline health alerts not rely only on the SIEM?
+ If the SIEM is failing it may be unable to report its own failure
- SIEM alerts cannot contain numeric thresholds
- Health metrics are not allowed in security indices
- Analysts are not permitted to see platform errors
= An independent channel covers the failure of the platform itself.
? A source disappears from the arrival list entirely. How is that found?
+ By comparing results against an inventory of expected sources
- By alerting on the newest event of each source that did send
- By waiting for parser failures to increase
- By checking the total event count once a month
= A query over received data cannot list what never arrived.
? Which change best controls uncontrolled log growth?
+ Per source volume alerts and quotas with a named owner
- A shorter retention period applied to all log classes
- Removing replicas from the hot tier
- Disabling parsing for the largest source
= It targets the producer of the growth without weakening everything else.
