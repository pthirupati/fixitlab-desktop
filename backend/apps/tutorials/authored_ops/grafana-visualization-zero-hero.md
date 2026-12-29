@@ grafana-visualization-zero-hero-m01-grafana-architecture-and-plugins
summary: How the Grafana server, its database, the query proxy and plugins fit together, and how to prove which part is broken.
minutes: 25
== overview
Grafana is a web application that draws graphs, tables and alerts from data that lives somewhere else. It stores no metrics or logs of its own. A panel asks a datasource such as Prometheus, Loki or a SQL database for data, and Grafana renders the answer. This split lets one screen combine systems that know nothing about each other, without copying data into a central store.

Knowing the split saves time during a fault. A blank graph can mean the browser, the Grafana server, the plugin that speaks to the backend, or the backend itself. Grafana's own database holds only the things you configure: users, organizations, dashboards, datasource settings, alert rules and annotations.

Grafana is a poor fit when you need to store or transform large volumes of data, produce exact financial reports, or give the public an interactive product. It reads and draws. Collection, retention and heavy aggregation belong to the systems behind it.
== how
One Go binary serves both the HTTP API and the React front end. The browser loads the dashboard JSON from the API, then sends the panel queries to `/api/ds/query`. The server looks up the datasource, decrypts its stored credentials, hands the request to the datasource plugin and returns the result as data frames, which are column-oriented tables that every panel type understands.

Plugins come in three main kinds: **panel** plugins draw, **datasource** plugins query, and **app** plugins bundle pages with panels and datasources. A datasource plugin with a backend part runs as a separate process started by the server and spoken to over gRPC, so a crash in it does not take Grafana down. Core datasources ship with the product.

Third-party plugins live in the plugins directory (`/var/lib/grafana/plugins` in Linux packages and the container image). Grafana checks each plugin's signature at startup and refuses unsigned ones unless the plugin ID is listed in `allow_loading_unsigned_plugins`. Plugins written with AngularJS no longer load since Grafana 12.

| What | Where it lives | Lost if the container is removed |
|---|---|---|
| Dashboards, users, alert rules | Grafana database (SQLite by default, or PostgreSQL/MySQL) | Yes, with SQLite and no volume |
| Installed plugins | plugins directory | Yes, without a volume or preinstall setting |
| Server settings | `grafana.ini`, `GF_` environment variables | No, if kept in your deployment files |
| Metrics and logs | the datasources | No |

> [!GOTCHA] Datasource passwords are encrypted with `secret_key` from the `[security]` section. A restored database on a server with a different `secret_key` shows the datasources but cannot decrypt their secrets.
== diagram flow | Path of one panel query
Browser :: loads dashboard JSON and sends the panel query to /api/ds/query
Grafana server :: checks the user's permission and decrypts datasource secrets
Datasource plugin :: translates the request into the backend's own protocol
Backend :: Prometheus, Loki or SQL returns rows or series
Panel plugin :: draws the returned data frames in the browser
== walkthrough
The first example proves the server and its database are alive. The second lists third-party plugins with their signature state. The third installs a plugin the way a container deployment should.
== example Check the server and its database
`/api/health` needs no login, so it works as a load balancer probe.
```bash
$ curl -s http://grafana.example.com:3000/api/health
{
  "database": "ok",
  "version": "12.4.0",
  "commit": "0000000"
}
```
== example List external plugins and their signatures
Core plugins are filtered out so only the added ones remain.
```bash
$ curl -s -u admin:$GF_PASS 'http://localhost:3000/api/plugins?core=0' | jq -r '.[] | [.id, .type, .signature, .info.version] | @tsv'
grafana-clock-panel	panel	valid	2.1.8
acme-rack-panel	panel	unsigned	0.3.0
```
== example Preinstall a plugin in Docker Compose
The named volume keeps the database and plugins. `GF_PLUGINS_PREINSTALL` installs the listed plugin at startup.
```yaml
services:
  grafana:
    image: grafana/grafana:12.4.0
    environment:
      GF_PLUGINS_PREINSTALL: grafana-clock-panel
      GF_SECURITY_SECRET_KEY: ${GRAFANA_SECRET_KEY}
    volumes:
      - grafana-data:/var/lib/grafana
    ports: ["3000:3000"]
volumes:
  grafana-data:
```
== fail Panel reports that the plugin is not found
cause: The dashboard refers to a panel type that is not installed on this server, or the plugin was refused at startup because it is unsigned or uses AngularJS.
fix: Install the plugin and restart Grafana. For an in-house unsigned plugin, list its exact ID in allow_loading_unsigned_plugins and sign it later. Replace Angular panels with a supported type.
check: grafana cli plugins ls
```output
installed plugins:
grafana-clock-panel @ 2.1.8
```
== fail All dashboards disappear after the container is recreated
cause: SQLite lived in the container's writable layer because no volume was mounted on /var/lib/grafana.
fix: Mount a volume or use an external PostgreSQL database, then restore dashboards from a backup or from provisioning files.
check: docker inspect grafana --format '{{json .Mounts}}'
```output
[]
```
== fail The login page loads but every datasource test fails after a restore
cause: The database was restored onto a server whose secret_key differs, so stored credentials cannot be decrypted.
fix: Configure the original secret_key and restart. If it is lost, re-enter each datasource secret.
check: docker logs grafana 2>&1 | grep -i decrypt
```output
logger=secrets ... level=error msg="Failed to decrypt secret" ...
```
== practice
Run Grafana with the compose file above. Create any dashboard, run `docker compose down` followed by `docker compose up -d`, and confirm the dashboard and the clock plugin are still there. Then remove the `volumes` entry under the service, repeat, and note exactly what disappears and what comes back. Success is being able to say which items came from the volume and which from environment variables.
== real
Teams usually run Grafana as a stateless container in front of a managed PostgreSQL database, with plugins pinned by version in the image or in deployment settings. That makes a second replica and an upgrade routine. The common upgrade surprise is a plugin nobody remembers installing that is not compatible with the new major version, so list plugins and check each one against the target release before upgrading, and try the upgrade on a copy of the database first.
== takeaways
- Grafana keeps configuration in its database and reads measurements from datasources at query time.
- A panel request passes through the browser, the server, a datasource plugin and the backend; test them in that order.
- Unsigned and AngularJS plugins are refused at load time, which shows up as a missing panel type.
- Back up the database together with `secret_key`, or restored credentials are unreadable.

> [!TIP] Before blaming a dashboard, run `/api/health`. A `database` value other than `ok` explains login and save errors that look unrelated.
== quiz
? A panel is empty. Which fact about Grafana's design narrows the search first?
+ Grafana queries the datasource at view time and keeps no copy of the metric data
- Grafana copies metrics into SQLite every minute and draws from that copy
- The browser connects straight to Prometheus using the stored password
- Panel plugins scrape targets and cache samples on the Grafana server
= The data is fetched live through the server, so the backend must hold it and be reachable.
? After moving the Grafana database to a new host, datasources are listed but cannot authenticate. What is the likely cause?
+ The new server has a different secret_key from the old one
- The new server has a newer copy of the Prometheus datasource plugin
- The dashboards were not provisioned again from their JSON files
- The plugins directory was mounted read-only on the new host
= Secrets in the database are encrypted with secret_key, so both must move together.
? Where does a query run when a datasource plugin has a backend component?
+ In a separate process that the Grafana server starts and talks to over gRPC
- In a web worker inside the viewer's browser tab
- Inside the panel plugin that draws the result
- In a scheduled job inside the Grafana database
= Backend plugins are separate processes, which also lets alerting query without a browser.
? An internal panel plugin is refused because it is unsigned. What is the narrowest way to load it?
+ Add its exact plugin ID to allow_loading_unsigned_plugins and restart
- Set the Grafana server to anonymous admin access
- Copy its files into the directory of a signed core plugin
- Grant the dashboard's viewers the server admin role
= The setting is a per-ID allow list; signature checking stays on for everything else.
? Why should two Grafana replicas not each use their own SQLite file?
+ Dashboards and users saved on one replica would be missing on the other
- SQLite cannot store dashboard JSON larger than a few kilobytes
- Each replica would scrape the targets twice and double every graph
- Panel plugins refuse to load when more than one replica runs
= Replicas must share one PostgreSQL or MySQL database to show the same state.
@@ grafana-visualization-zero-hero-m02-datasources-and-authentication
summary: Provision datasources as files, keep their credentials secret, and debug connection and token errors from the server's side.
minutes: 30
== overview
A datasource is a saved connection: a type, a URL, authentication settings and a few query options. Dashboards refer to it by `uid`, so the same dashboard JSON works on any server where a datasource with that `uid` exists.

Two separate authentications are involved and they are often confused. The first is how a person or script proves who they are to Grafana: a login form, an OAuth provider, LDAP, or a service account token for automation. The second is how Grafana proves itself to the backend: basic auth, a bearer header, TLS client certificates or cloud credentials. A working login says nothing about the second.

Configuring datasources by clicking is fine for trying something. For anything shared, provision them from files so a rebuilt server comes back identical and changes are reviewed. Do not use a datasource as a security boundary: by default, people who can query it can send any query it accepts, not only the ones drawn on their dashboards.
== how
Datasources use **proxy** access: the browser talks only to Grafana, and the Grafana server opens the connection to the backend. The URL is therefore resolved from the server's network, not from your laptop. `localhost` inside a Grafana container means that container.

Settings are split in two. `jsonData` holds non-secret options and can be read back through the API. `secureJsonData` holds passwords and tokens; it is encrypted in the database and never returned. The API only reports which secret fields are set, in `secureJsonFields`.

At startup Grafana reads YAML files from `provisioning/datasources`. Values may use environment variables such as `$PROM_TOKEN`, so the file can be committed without secrets; write a literal dollar sign as `$$`. A provisioned datasource is read-only in the UI unless `editable: true` is set.

| Caller | Credential to Grafana | Typical use |
|---|---|---|
| Person | Session cookie after form, OAuth, SAML (Enterprise) or LDAP login | Viewing and editing |
| Script or CI | Service account token in `Authorization: Bearer` | Provisioning through the API |
| Grafana to backend | `basicAuth`, custom header, TLS certificate in the datasource | Every panel query |

Service accounts replaced the old API keys. A token carries the service account's role, can expire, and can be revoked without touching a person's login.

> [!GOTCHA] A provisioning file that omits `uid` gets a random one on each fresh server. Dashboards exported from the old server then point at a datasource that does not exist.
== diagram map | Parts of a datasource | Datasource
uid :: stable identifier that dashboards and alerts reference
url :: resolved from the Grafana server's network in proxy mode
jsonData :: readable options such as the scrape interval
secureJsonData :: encrypted secrets that are never returned
type :: selects which plugin handles the query
== walkthrough
Provision a Prometheus datasource that sends a bearer token, check its health from the API, then use a service account token to confirm what was stored.
== example Provision a datasource with a secret header
Save as `provisioning/datasources/prometheus.yaml`. The token comes from the environment.
```yaml
apiVersion: 1
datasources:
  - name: Prometheus
    uid: prom-main
    type: prometheus
    access: proxy
    url: http://prometheus:9090
    isDefault: true
    jsonData:
      timeInterval: 30s
      httpHeaderName1: Authorization
    secureJsonData:
      httpHeaderValue1: Bearer $PROM_TOKEN
```
== example Run the health check
This is the same test as the Save & test button.
```bash
$ curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/datasources/uid/prom-main/health
{"message":"Successfully queried the Prometheus API.","status":"OK"}
```
== example Confirm the secret is write-only
```bash
$ curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/datasources/uid/prom-main | jq '{url, readOnly, jsonData, secureJsonFields}'
{
  "url": "http://prometheus:9090",
  "readOnly": true,
  "jsonData": {
    "httpHeaderName1": "Authorization",
    "timeInterval": "30s"
  },
  "secureJsonFields": {
    "httpHeaderValue1": true
  }
}
```
== fail Save and test reports connection refused to 127.0.0.1
cause: The URL says localhost, which the Grafana server resolves to itself instead of the host running Prometheus.
fix: Use the service name or address as seen from the Grafana server, for example http://prometheus:9090 on a shared Docker network.
check: docker exec grafana curl -sS http://localhost:9090/-/healthy
```output
curl: (7) Failed to connect to localhost port 9090 ... Connection refused
```
== fail Script gets 401 Unauthorized from the Grafana API
cause: The service account token is expired, revoked, mistyped or belongs to another Grafana instance.
fix: Create a new token on the service account, store it in the pipeline's secret store and check the Authorization header starts with "Bearer ".
check: curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/org
```output
{"message":"Invalid API key", ...}
```
== fail Backend rejects queries although the file contains the token
cause: PROM_TOKEN was not set in the Grafana server's environment, so the header value was provisioned without the token.
fix: Set the variable on the Grafana service and restart so provisioning runs again.
check: docker exec grafana sh -c 'test -n "$PROM_TOKEN" && echo set || echo missing'
```output
missing
```
== practice
Provision two datasources from one directory: Prometheus with `uid: prom-main` and a second Prometheus-type entry with `uid: prom-broken` pointing at an unused port. Restart Grafana and call the health endpoint for both. Success: the first returns `status: OK`, the second returns an error naming the address it tried, and neither file contains a literal secret.
== real
In most organizations people sign in through the company identity provider, automation uses one service account per pipeline with an expiry date, and datasources come from version control. The backend token given to Grafana should be read-only. Teams often discover too late that a SQL datasource was configured with an account that can write; anyone allowed to use Explore on it could then change data, so create a dedicated read-only database user for Grafana.
== takeaways
- In proxy mode the datasource URL is resolved by the Grafana server.
- Keep secrets in `secureJsonData`, fed from environment variables in provisioning files.
- Set an explicit `uid` so dashboards survive a rebuild.
- Scripts use service account tokens, which are separate from backend credentials.

> [!TIP] Name the datasource `uid` after its environment and role, such as `prom-prod`, so a dashboard JSON diff shows where it will query.
== quiz
? Prometheus runs in another container. Why does a datasource URL of http://localhost:9090 fail?
+ The Grafana server opens the connection, so localhost is the Grafana container
- The browser blocks requests to localhost from any web application
- Prometheus rejects connections that arrive without a session cookie
- Grafana rewrites localhost to the public hostname of the dashboard
= Proxy access means the server resolves the name.
? How can you tell from the API whether a secret header was stored?
+ secureJsonFields lists the field name with the value true
- jsonData shows the header value in base64
- The health endpoint prints the first characters of the token
- The datasource object returns it when you use a token with the Admin role
= Secret values are never returned to any role.
? A rebuilt server shows "datasource not found" on imported dashboards although a Prometheus datasource exists. Why?
+ The new datasource has a different uid from the one the dashboards reference
- The dashboards store the datasource password, which changed
- Imported dashboards must be saved by a server admin before querying
- The provisioning directory was read before the database was created
= References are by uid, not by name or URL.
? A CI job needs to push dashboards. Which credential fits?
+ A token of a service account with the role needed for that folder
- The admin user's password stored in the job definition
- The basic auth password of the Prometheus datasource
- A session cookie copied from an engineer's browser
= Service account tokens are scoped, revocable and not tied to a person.
? A provisioned header contains $PROM_TOKEN but the backend answers 401. What do you check first?
+ Whether the variable is set in the environment of the Grafana server process
- Whether the variable is set in the shell of the person viewing the dashboard
- Whether the dashboard defines a variable with the name PROM_TOKEN
- Whether the panel's time range covers the moment the token was made
= Provisioning expands variables from the server's environment at load time.
@@ grafana-visualization-zero-hero-m03-dashboard-design-and-variables
summary: Build one dashboard that serves many services by using chained variables, sound layout and provisioned JSON.
minutes: 30
== overview
A dashboard exists to answer a question quickly, such as "is checkout healthy, and if not, which instance". Good design puts the answer at the top (error rate, latency, traffic) and the explanation below (per instance, saturation, dependencies). A wall of forty equal graphs makes the reader do the analysis.

**Variables** are drop-downs at the top of a dashboard whose values are substituted into queries, titles and links. With `job` and `instance` variables, one dashboard replaces a copy per service, and a fix is made once.

Variables are not access control: a user who can see the dashboard can change the value in the URL and query datasources directly. They also do not help when two services expose different metrics; forcing both into one dashboard produces panels full of "No data". In that case keep a shared overview and link to separate detail dashboards.
== how
A dashboard is a JSON document holding the panels, their queries, the time settings and `templating.list`, the variable definitions. Each save creates a new version in the database. An explicit `uid` gives the dashboard a stable URL and lets links survive renames.

A **query** variable asks the datasource for its values, for example `label_values(up{job="$job"}, instance)`. Because it mentions `$job`, Grafana knows `instance` depends on `job`, resolves them in that order and refreshes the child when the parent changes. Other types are custom lists, datasource pickers, intervals, text boxes, constants and ad hoc filters.

Before a query is sent, Grafana replaces `$instance` with the selection. For Prometheus, a multi-value selection becomes a regex such as `web1|web2`, so the matcher must be `=~`, not `=`. A format can be forced with `${instance:regex}` or `${instance:csv}`.

| Built-in variable | Value | Use it for |
|---|---|---|
| `$__interval` | time range divided by the number of points | grouping samples |
| `$__rate_interval` | at least four scrape intervals, grows with zoom | Prometheus `rate()` |
| `$__range` | the whole selected range | totals in stat panels |
| `${__from}`, `${__to}` | range ends in milliseconds | data links |

The selected values appear in the URL as `var-job=api`, so a link reproduces the view.

> [!GOTCHA] `rate(x[$__interval])` draws gaps when you zoom in, because the window shrinks below two samples. `$__rate_interval` uses the datasource's scrape interval setting to prevent that.
== diagram layers | A dashboard read from the top
Health row :: request rate, error ratio and latency percentile as stat and time series panels
Breakdown row :: the same signals split by instance or route
Saturation row :: CPU, memory, connection pools and queue depth
Links :: data links to logs, traces and the service's runbook
== walkthrough
Check what a variable will offer, define chained variables in dashboard JSON, and load the file with a dashboard provider.
== example See the values the variable query returns
This is the Prometheus API behind `label_values(up{job="api"}, instance)`.
```bash
$ curl -sG http://localhost:9090/api/v1/label/instance/values --data-urlencode 'match[]=up{job="api"}'
{"status":"success","data":["api-1:8080","api-2:8080"]}
```
== example Chained variables and a panel that uses them
`refresh: 2` reloads the values when the time range changes.
```json
{
  "uid": "svc-overview",
  "title": "Service overview: $job",
  "templating": {"list": [
    {"name": "job", "type": "query", "datasource": {"uid": "prom-main"},
     "query": "label_values(up, job)", "refresh": 2},
    {"name": "instance", "type": "query", "datasource": {"uid": "prom-main"},
     "query": "label_values(up{job=\"$job\"}, instance)", "refresh": 2,
     "multi": true, "includeAll": true}
  ]},
  "panels": [
    {"type": "timeseries", "title": "Requests per second",
     "datasource": {"uid": "prom-main"},
     "gridPos": {"x": 0, "y": 0, "w": 24, "h": 8},
     "targets": [{"refId": "A", "legendFormat": "{{instance}}",
       "expr": "sum by (instance) (rate(http_requests_total{job=\"$job\", instance=~\"$instance\"}[$__rate_interval]))"}]}
  ]
}
```
== example Load dashboards from files
Save as `provisioning/dashboards/files.yaml` and put the JSON under the given path.
```yaml
apiVersion: 1
providers:
  - name: service-dashboards
    type: file
    folder: Services
    allowUiUpdates: false
    updateIntervalSeconds: 30
    options:
      path: /etc/grafana/dashboards
```
== fail Panel shows No data only when two instances are selected
cause: The matcher is instance="$instance", but a multi-value selection is interpolated as a regex that an equality matcher treats literally.
fix: Change the matcher to instance=~"$instance".
check: curl -sG http://localhost:9090/api/v1/query --data-urlencode 'query=up{instance="api-1:8080|api-2:8080"}'
```output
{"status":"success","data":{"resultType":"vector","result":[]}}
```
== fail Saving through the API returns version-mismatch
cause: The JSON being posted has an older version number than the stored dashboard, because somebody else saved in between.
fix: Fetch the current dashboard, reapply your change and post again. Set "overwrite": true only when you intend to discard the other edit.
check: curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/dashboards/uid/svc-overview | jq .dashboard.version
```output
7
```
== fail Edits to a provisioned dashboard cannot be saved
cause: The dashboard belongs to a file provider with allowUiUpdates set to false.
fix: Change the JSON file in version control. To experiment, save a copy under a new uid and copy the result back into the file.
check: curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/dashboards/uid/svc-overview | jq .meta.provisioned
```output
true
```
== practice
Provision the JSON above against a Prometheus that scrapes at least two instances of one job. Select one instance, then two, then All, and use the panel's query inspector to read the expression actually sent each time. Success: all three selections draw data, and the URL you copy reproduces the selection in another browser.
== real
Mature teams keep a small set of standard dashboards per service type, generated or reviewed as code, with the same row order everywhere so an on-call engineer does not relearn each one. The usual decay is hundreds of copied dashboards with stale queries. Folder ownership, a tag for reviewed dashboards and periodic deletion of unused ones keep the list searchable.
== takeaways
- Order panels from symptoms to causes so the first screen answers "is it broken".
- Chain variables by referencing the parent inside the child query.
- Use `=~` with multi-value variables and `$__rate_interval` with `rate()`.
- Provisioned JSON with a fixed `uid` makes dashboards reviewable and reproducible.

> [!TIP] Put the variable in the dashboard title, as in `Service overview: $job`, so screenshots pasted into an incident channel say what they show.
== quiz
? Why does the instance query mention $job?
+ So the instance list is filtered by the chosen job and refreshes when it changes
- So the job variable is hidden from viewers who lack edit rights
- So Prometheus records a new series for each dashboard view
- So both variables are stored in the datasource instead of the dashboard
= The reference creates a dependency between the two variables.
? A rate panel has gaps when zoomed to 15 minutes but not over 24 hours. Which change fixes it?
+ Replace $__interval in the range selector with $__rate_interval
- Set the variable to include an All option
- Raise the dashboard refresh from 30 seconds to 5 minutes
- Change the matcher on instance from =~ to =
= At short ranges the computed interval is too small to hold two samples.
? What does selecting two values send to Prometheus for =~"$instance"?
+ A single query whose matcher value joins the two with a pipe
- Two queries that Grafana merges after they return
- A query for the first value, with the second shown in the legend only
- A query that drops the instance matcher completely
= Multi-value selections are formatted as a regex alternation.
? How should a lasting change be made to a file-provisioned dashboard with UI updates disabled?
+ Edit the JSON file in the repository and let the provider reload it
- Ask a server admin to press Save in the browser
- Delete the dashboard in the UI and create it again with the same title
- Edit the row in the Grafana database while the server runs
= The file is the source of truth and would replace other changes.
? A team wants to stop viewers seeing another team's hosts. Why is a variable filter not enough?
+ A viewer can change the value in the URL or query the datasource by other means
- Variables are cleared whenever the browser tab is closed
- Query variables only work for users with the Admin role
- Grafana evaluates variables after the panel has been drawn
= Variables shape queries for convenience; restrictions need permissions or separate datasources.
@@ grafana-visualization-zero-hero-m04-panels-alerts-and-annotations
summary: Choose the right panel, write alert rules that handle missing data, and mark deploys on graphs with annotations.
minutes: 35
== overview
Three tools turn a dashboard from a picture into an operational aid. **Panels** present the data: time series for change over time, stat or gauge for a current value, table for many items with several attributes, state timeline for status changes, heatmap for distributions. **Alert rules** evaluate a query on a schedule and notify someone, whether or not a dashboard is open. **Annotations** mark moments, such as a deploy, on top of graphs so cause and effect line up.

Alert on symptoms that need action: failing requests, slow responses, a disk that will fill. Do not alert on every metric that has a graph; high CPU on a healthy batch worker pages someone for nothing. If your rules already live in Prometheus and feed Alertmanager, keeping them there is reasonable. Grafana-managed rules are most useful when the condition uses SQL, Loki or several datasources.
== how
A Grafana-managed rule is a small pipeline. Query `A` reads a datasource, a **reduce** expression turns each series into one number, and a **threshold** expression decides which series breach. Each series becomes its own alert instance with its own state.

Rules belong to an **evaluation group** that sets how often they run. An instance that breaches goes to Pending and becomes Alerting after the condition has held for the pending period (`for`). Two further settings decide what happens when the query returns nothing (`noDataState`) or fails (`execErrState`).

Firing alerts go to the built-in Alertmanager. A **notification policy** tree matches on labels and picks a **contact point** such as email, Slack or a webhook; policies also group alerts and control repeat intervals. Silences mute by label for a set time.

| Setting | Question it answers | Sensible start |
|---|---|---|
| Group interval | How often is it checked | 1m |
| `for` | How long must it stay bad | 5m for symptoms |
| `noDataState` | Silence from the datasource means what | `NoData`, or `Alerting` for heartbeats |
| `execErrState` | A failing query means what | `Error` |

Annotations come from the UI (Ctrl or Cmd click on a graph), the HTTP API, a datasource query defined in dashboard settings, or alert state changes. API annotations are stored in Grafana's database and matched to dashboards by tag.

> [!GOTCHA] A rule whose query returns no series when everything is fine, such as `up == 0`, enters No Data in the healthy state. Query `up` and put the comparison in the threshold expression.
== diagram flow | From query to notification
Query A :: reads series from the datasource
Reduce :: keeps one value per series, such as the last
Threshold :: marks the series that breach
Pending period :: waits until the breach has lasted long enough
Notification policy :: matches labels and picks a contact point
== walkthrough
Provision one alert rule, check its state through the rules API, then record a deploy as an annotation.
== example Provision an error ratio rule
Save under `provisioning/alerting/`. `__expr__` is the built-in expression datasource.
```yaml
apiVersion: 1
groups:
  - orgId: 1
    name: api-symptoms
    folder: Services
    interval: 1m
    rules:
      - uid: api-error-ratio
        title: API error ratio above 5 percent
        condition: C
        for: 5m
        noDataState: NoData
        execErrState: Error
        labels: {team: payments, severity: critical}
        annotations: {summary: "Errors on {{ $$labels.job }}"}
        data:
          - refId: A
            relativeTimeRange: {from: 600, to: 0}
            datasourceUid: prom-main
            model:
              refId: A
              instant: true
              expr: sum by (job) (rate(http_requests_total{code=~"5.."}[5m])) / sum by (job) (rate(http_requests_total[5m]))
          - refId: C
            datasourceUid: __expr__
            model:
              refId: C
              type: threshold
              expression: A
              conditions:
                - evaluator: {type: gt, params: [0.05]}
```
== example Read the rule state
```bash
$ curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/prometheus/grafana/api/v1/rules | jq -r '.data.groups[].rules[] | [.name, .state, .health] | @tsv'
API error ratio above 5 percent	inactive	ok
```
== example Mark a deploy from the pipeline
Time is in Unix milliseconds. A dashboard annotation query filtered on the tag `deploy` then draws the line.
```bash
$ curl -s -X POST http://localhost:3000/api/annotations -H "Authorization: Bearer $GRAFANA_TOKEN" -H 'Content-Type: application/json' -d "{\"time\": $(date +%s)000, \"tags\": [\"deploy\", \"api\"], \"text\": \"api 2.14.0 released\"}"
{"id":42,"message":"Annotation added"}
```
== fail Alert shows DatasourceNoData while the service is healthy
cause: The query filters with a comparison, so it returns an empty result whenever nothing breaches.
fix: Return the raw values from the query and compare in the threshold expression, or set noDataState to Normal if empty really means healthy.
check: curl -sG http://localhost:9090/api/v1/query --data-urlencode 'query=up == 0'
```output
{"status":"success","data":{"resultType":"vector","result":[]}}
```
== fail Rule is firing but nobody receives a notification
cause: The labels match a policy whose contact point is wrong, the default contact point is still the unconfigured email, or a silence matches.
fix: Trace the labels through the notification policy tree, use the contact point's test button and remove stale silences.
check: curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/v1/provisioning/policies | jq '{receiver, routes}'
```output
{
  "receiver": "grafana-default-email",
  "routes": null
}
```
== fail Deploy annotations are missing from the dashboard
cause: The annotation was stored, but the dashboard only shows its own annotations, not those matching the tag.
fix: In dashboard settings add an annotation query from the Grafana source, filtered by the tag deploy.
check: curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" 'http://localhost:3000/api/annotations?tags=deploy&limit=1' | jq -r '.[].text'
```output
api 2.14.0 released
```
== practice
Provision the rule with a threshold you can cross on a test service, set `for: 2m`, and drive errors. Watch the state move from Normal to Pending to Alerting and back. Add a deploy annotation just before the errors. Success: you receive one notification on a webhook or email contact point, and the annotation line sits before the spike.
== real
Teams route by a `team` label rather than listing people in rules, and require each paging alert to link a runbook in its annotations. Review meetings delete or downgrade alerts that nobody acted on. At scale, hundreds of rules evaluated on the same second load the datasource, so long-range calculations are moved into recording rules and the alert reads the precomputed series.
== takeaways
- Pick the panel by the question: trend, current value, list or distribution.
- Each series becomes a separate alert instance with its own state.
- Decide deliberately what no data and query errors should do.
- Notification policies route by labels; annotations are shown by tag or dashboard.

> [!TIP] Add `{{ $values.A.Value }}` to the rule's description annotation so the notification states the measured ratio, not only that a limit was crossed.
== quiz
? What does the pending period protect against?
+ Notifying on a breach that clears again within a short time
- Losing samples while the datasource restarts
- Sending the same alert to two contact points
- Evaluating the rule before the dashboard has loaded
= The instance must stay in breach for the whole period before it fires.
? A rule using up == 0 reports No Data on a healthy system. What is the best change?
+ Query up and test for a value below 1 in the threshold expression
- Shorten the evaluation interval to 10 seconds
- Raise the pending period to one hour
- Move the rule's panel to another dashboard folder
= The query should always return series; the threshold decides.
? One rule covers eight jobs and two of them breach. What happens?
+ Two alert instances fire, each carrying its own job label
- One alert fires that lists all eight jobs as failing
- The rule pauses until the eight jobs agree
- Only the job with the highest value is notified
= Instances are per label set.
? How does Grafana decide where a firing alert is sent?
+ The notification policy tree matches its labels and selects a contact point
- The dashboard's viewers are emailed in order of last visit
- The datasource configuration names a single recipient
- The panel title is matched against the contact point names
= Routing is label based, which is why rules need consistent labels.
? A pipeline posts deploy annotations but graphs show nothing. What is the likely reason?
+ The dashboard has no annotation query filtered on the deploy tag
- API annotations are only visible to the service account that made them
- Annotations appear only after the dashboard JSON is provisioned again
- The time field must be given as a formatted date string
= Organization annotations are displayed by dashboards that query for their tags.
@@ grafana-visualization-zero-hero-m05-explore-and-ad-hoc-queries
summary: Investigate with Explore: split views, query inspector and the data frames behind a graph, without editing any dashboard.
minutes: 35
== overview
Dashboards answer the questions someone predicted. An incident asks new ones: which route is slow, did it start before the deploy, what did that pod log at the same second. **Explore** is Grafana's scratch space for this: a query editor, the result, and history, with nothing saved to a dashboard.

The working method is to start broad and narrow by one dimension at a time. Begin with the symptom, split it by a label, follow the guilty value into logs or traces, then keep the useful query. Split view puts two datasources side by side with a shared time range.

Explore is not the place for something many people must watch or for alerting; turn those findings into a panel or rule. It also sends queries with no guard rails beyond the datasource's own limits, so an unfiltered query over 30 days can hurt a shared backend.
== how
Explore sends the same `/api/ds/query` request that panels use. Each query has a `refId`; the response holds **data frames**, each with a schema of typed fields and columns of values. A time series is a frame with a time field and a number field whose labels identify the series.

Prometheus queries in Explore can run as **range** (a graph over time), **instant** (one evaluation at the end of the range, shown as a table) or both. The range query is evaluated at each `step`, derived from the range and the maximum data points, so zooming changes the points and can hide a short spike.

The **query inspector** shows the exact request after variable substitution, the raw response, timing and the number of rows. It is the fastest way to settle whether the fault is the query or the drawing.

| Tool | Answers | When |
|---|---|---|
| Split view | Do two signals move together | correlating metrics and logs |
| Query history | What did I run an hour ago | rebuilding a timeline |
| Query inspector | What was actually sent and returned | empty or odd results |
| Drilldown apps | What labels and values exist | when you do not know the metric |
| Add to dashboard | Keep this query | after the finding |

Editing rights normally govern Explore: Viewers cannot use it unless given that permission. The URL carries the queries and range, so a link hands a colleague the same view.

> [!GOTCHA] A relative range such as "last 1 hour" in a shared Explore link moves with time. Switch to an absolute range before pasting it into an incident record.
== diagram flow | Narrowing during an investigation
Symptom :: error ratio or latency for the whole service
Split by label :: sum by route, instance or version
Pick the outlier :: keep only the label value that stands out
Pivot :: open logs or traces for the same time window
Record :: save the link with an absolute range
== walkthrough
The examples run the same requests Explore makes, so you can see what is inside a graph and reproduce it from a terminal.
== example Call the query API that Explore uses
```bash
$ curl -s -X POST http://localhost:3000/api/ds/query -H "Authorization: Bearer $GRAFANA_TOKEN" -H 'Content-Type: application/json' -d '{"from":"now-15m","to":"now","queries":[{"refId":"A","datasource":{"uid":"prom-main"},"instant":true,"expr":"sum by (route) (rate(http_requests_total{code=~\"5..\"}[5m]))"}]}' | jq -c '.results.A.frames[] | [.schema.fields[1].labels.route, .data.values[1][0]]'
["/cart",0.0033333333333333335]
["/pay",4.82]
```
== example Narrow the finding with PromQL
These two queries go in the two panes of a split view: the failing rate for the outlier route by version, and its latency.
```promql
sum by (version) (rate(http_requests_total{route="/pay", code=~"5.."}[5m]))

histogram_quantile(0.95,
  sum by (le, version) (rate(http_request_duration_seconds_bucket{route="/pay"}[5m])))
```
== example Confirm the split outside the graph
An instant query gives exact numbers to quote.
```bash
$ curl -sG http://localhost:9090/api/v1/query --data-urlencode 'query=sum by (version) (increase(http_requests_total{route="/pay",code=~"5.."}[15m]))' | jq -c '.data.result[] | [.metric.version, .value[1]]'
["2.13.4","2"]
["2.14.0","4337"]
```
== fail A spike visible in an alert is missing from the Explore graph
cause: Over a long range the step is larger than the spike, and each plotted point samples only its own lookback window.
fix: Zoom to the minutes around the alert, or use max_over_time over a subquery so short peaks are kept.
check: curl -sG http://localhost:9090/api/v1/query --data-urlencode 'query=max_over_time(sum(rate(http_requests_total{code=~"5.."}[1m]))[6h:30s])'
```output
{"status":"success","data":{"resultType":"vector","result":[{"metric":{},"value":[1767000000,"51.3"]}]}}
```
== fail Explore is not available to a colleague
cause: Their organization role is Viewer, which does not include Explore.
fix: Grant the Editor role on the organization if that is appropriate, or in Grafana Enterprise or Cloud grant only the explore permission through RBAC.
check: curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/org/users | jq -r '.[] | [.login, .role] | @tsv'
```output
ana	Editor
raj	Viewer
```
== fail Query fails with too many samples
cause: The expression loads more samples than Prometheus allows for one query, usually a broad selector over a long range.
fix: Add label matchers, shorten the range, or query a recording rule that already aggregates the data.
check: curl -sG http://localhost:9090/api/v1/query --data-urlencode 'query=count({__name__="http_requests_total"})'
```output
{"status":"success","data":{"resultType":"vector","result":[{"metric":{},"value":[1767000000,"48210"]}]}}
```
== practice
Pick a service with several instances. Generate errors on only one of them, then, starting from the total error rate in Explore, find that instance using nothing but `sum by` and matchers. Put its logs or a second metric in the other pane. Success: you produce one link with an absolute time range that shows the culprit, and the query inspector confirms the expression that drew it.
== real
During an incident the person investigating pastes Explore links into the channel, which turns guesses into checkable evidence. Afterwards, queries that proved useful are added to the service dashboard. Teams that skip this step repeat the same discovery next month. On shared backends, set query limits and timeouts, because ad hoc queries are the main source of expensive requests.
== takeaways
- Explore and panels use the same query API, so results can be reproduced and scripted.
- Split a symptom by one label at a time and follow the outlier.
- The query inspector separates a wrong query from a wrong visualization.
- Share findings with absolute time ranges.

> [!TIP] Turn on split view before pivoting to logs: the two panes can share the time picker, so zooming into the spike zooms the log window too.
== quiz
? What is the query inspector best for when a graph is empty?
+ Seeing the request after substitution and the raw response from the datasource
- Changing the datasource credentials without admin rights
- Making the datasource keep samples for a longer period
- Saving the query as an alert rule with a default threshold
= It shows whether nothing was returned or the result was drawn badly.
? Why can a 30 second spike vanish on a seven day graph?
+ The step between evaluations is much larger than the spike
- Grafana deletes high values when drawing long ranges
- Prometheus keeps seven days of data only as hourly averages
- Explore rounds every sample to the nearest whole number
= A range query is evaluated at discrete steps and can skip short events.
? Which query type gives one value per series for a table?
+ Instant
- Range
- Exemplar
- Streaming
= An instant query evaluates once at the end of the time range.
? A shared link showed an incident yesterday and shows nothing today. Why?
+ It kept a relative range, which now covers a different period
- Explore links expire when the author logs out
- The query history of the author was cleared
- Links only work for users in the same team
= Use absolute times in records.
? Errors rise for the whole service. What is the most informative next step?
+ Aggregate the error rate by a single label such as route or version
- Add every available label to the sum at once
- Increase the range to thirty days
- Switch the panel to a gauge
= One dimension at a time exposes the outlier without producing unreadable output.
@@ grafana-visualization-zero-hero-m06-loki-log-dashboards
summary: Put log volume, error breakdowns and raw lines from Loki on one dashboard without writing expensive queries.
minutes: 35
== overview
A log dashboard shows what metrics cannot: the message, the error text, the request that failed. With Loki as a datasource, one dashboard can hold graphs computed from logs and the matching lines underneath, both filtered by the same variables.

Design it as a funnel. Top: how many error lines, by service or level. Middle: which messages or status codes dominate. Bottom: a logs panel with the raw lines. A reader sees the size of the problem before reading text.

Do not use logs for numbers you can instrument as metrics. A request rate computed from log lines costs a scan of every byte on each refresh, while a Prometheus counter costs a few samples. Logs-derived graphs suit software you cannot instrument and questions that are asked occasionally.
== how
LogQL has two query families and Grafana picks the panel accordingly. A **log query**, `{namespace="shop"} |= "error"`, returns lines and feeds the Logs panel. A **metric query**, such as `count_over_time(...)`, returns series and feeds time series, stat or bar gauge panels.

The braces select streams through indexed labels, which is cheap. Filters and parsers after them run over the chunk data of those streams, so cost grows with selected bytes. Variables belong in the selector (`{app=~"$app"}`) to cut data before it is read.

| Grafana variable | Meaning in a LogQL range | Panel |
|---|---|---|
| `[$__auto]` | follows the query step, or the range for instant queries | time series, stat |
| `[$__interval]` | one step of the graph | time series |
| `[$__range]` | the whole time picker range | totals and top lists |

Loki variable queries list label values, for example `label_values({namespace="shop"}, app)`. The Logs panel options control order, wrapping and whether JSON is prettified, and it limits the number of lines per query (Line limit, 1000 by default), so it shows a sample of a large result, not all of it.

> [!GOTCHA] `sum by (user_id) (count_over_time(... | json [5m]))` creates one series per user. Loki stops such queries with a maximum series error; keep grouping labels to a handful of values.
== diagram layers | Log dashboard from summary to evidence
Volume :: error lines over time grouped by app
Breakdown :: top status codes or error types over the range
Raw lines :: logs panel filtered by the same variables
Links :: derived fields that open a trace or runbook
== walkthrough
Define the panel queries, then run them with `logcli` to see the data a panel receives.
== example Queries for the three rows
`$app` is a multi-value variable and `$search` a text box variable.
```logql
sum by (app) (count_over_time({namespace="shop", app=~"$app"} | logfmt | level="error" [$__auto]))

topk(5, sum by (status) (count_over_time({namespace="shop", app=~"$app"} | logfmt | status>=500 [$__range])))

{namespace="shop", app=~"$app"} |= "$search"
```
== example Run the breakdown from a terminal
`--quiet` hides request details. Replace Grafana variables with real values.
```bash
$ logcli instant-query --quiet 'sum by (status) (count_over_time({namespace="shop",app="checkout"} | logfmt | status>=500 [1h]))'
[
  {
    "metric": {
      "status": "502"
    },
    "value": [
      1767000000,
      "318"
    ]
  }
]
```
== example Read the newest matching lines
```bash
$ logcli query --quiet --no-labels --limit=2 --since=15m '{namespace="shop",app="checkout"} |= "upstream timeout"'
2026-12-29T10:14:07Z level=error status=502 msg="upstream timeout" trace_id=4bf92f3577b34da6a3ce929d0e0e4736
2026-12-29T10:13:59Z level=error status=502 msg="upstream timeout" trace_id=00f067aa0ba902b700f067aa0ba902b7
```
== fail Graph panel fails with maximum of series reached
cause: The query groups by a parsed field with many distinct values, exceeding max_query_series.
fix: Group by a bounded field such as status or level, wrap the query in topk, or add filters before aggregating.
check: logcli instant-query --quiet 'count(sum by (request_id) (count_over_time({app="checkout"} | logfmt [5m])))'
```output
Query failed: ... maximum of series (500) reached for a single query
```
== fail Logs panel is empty but logs exist
cause: The selector does not match any stream, often because the variable's All value or a label name differs from what the collector sends.
fix: List the real label names and values, correct the selector and set the variable's custom all value to .+ if needed.
check: logcli labels app
```output
checkout-api
payments-api
```
== fail Stat panel total changes with the width of the screen
cause: The range is [$__interval] and the panel reduces with last value, so it reports one step instead of the whole period.
fix: Use [$__range] with an instant query for totals.
check: logcli instant-query --quiet 'sum(count_over_time({app="checkout-api"} |= "error" [1h]))'
```output
[
  {
    "metric": {},
    "value": [
      1767000000,
      "1204"
    ]
  }
]
```
== practice
Build the three rows for one application sending logfmt or JSON logs. Trigger a burst of failing requests. Success: the volume panel rises, the breakdown names the status you caused, the logs panel shows those lines, and the query inspector reports how many bytes Loki processed for each panel.
== real
Platform teams offer one generic log dashboard with `namespace` and `app` variables that every team can use on day one. The expensive mistake is leaving it on a wall screen with a 24 hour range and 10 second refresh, which rescans the same bytes all day. Longer refresh intervals, shorter default ranges and recording rules for permanent counts keep the cost down.
== takeaways
- Log queries feed the Logs panel; metric queries feed graphs.
- Put variables in the stream selector so less data is read.
- Use `[$__auto]` for trends and `[$__range]` for totals.
- Group only by fields with few values.

> [!TIP] Add a text box variable inside a line filter; an empty box matches everything, so one logs panel doubles as a search tool.
== quiz
? Why place $app inside the braces instead of filtering on it after a parser?
+ Stream selection uses the index, so fewer chunks are read
- Parsers cannot run on lines that contain a variable
- Filters after a parser are applied only to the first 1000 lines
- The Logs panel ignores anything outside the braces
= Only the selector reduces the data Loki loads.
? A panel should show the number of errors in the selected period. Which range is correct?
+ [$__range] with an instant query
- [$__interval] reduced with the last value
- [1m] with the dashboard refresh set to one hour
- [$__rate_interval] with a range query
= The window then equals the picker range.
? Grouping by request_id fails. What is the reason?
+ Every distinct value becomes a series and the series limit is exceeded
- request_id is encrypted by the Logs panel
- Loki cannot parse identifiers that contain digits
- The time range is too short to contain the field
= Metric queries are bounded by max_query_series.
? The Logs panel shows exactly 1000 lines during a large incident. What does that mean?
+ The line limit was reached and more matching lines may exist
- Loki discarded every line after the first thousand at ingestion
- Only a thousand errors happened in that period
- The variable selected too few applications
= The panel fetches a limited sample; count with a metric query.
? When is a Prometheus counter a better source than a log query for a graph?
+ When the number is watched constantly and the application can be instrumented
- When the message text of each failure must be read
- When the software cannot be changed and only writes log files
- When the question is asked once during a review
= Counters are far cheaper to query repeatedly.
@@ grafana-visualization-zero-hero-m07-tempo-trace-correlation
summary: Wire Tempo to logs and metrics so one click moves from a slow graph to the trace and on to that request's logs.
minutes: 40
== overview
A trace records one request as a tree of **spans**, each with a service, an operation, a start time, a duration and attributes. It shows where the time went across services, which neither a metric nor a single log line can. Grafana Tempo stores traces in object storage and is queried with TraceQL.

The value comes from correlation: an exemplar on a latency graph opens a slow trace, a span opens the logs of that service for that moment, and a `trace_id` in a log line opens the trace. Each link is configuration on a datasource.

Tracing does not replace metrics. Traces are usually sampled, so counting them undercounts traffic. Nor is it useful until services propagate context (the W3C `traceparent` header); without that each service produces its own disconnected fragment.
== how
Applications instrumented with OpenTelemetry send spans over OTLP, directly or through a collector, to Tempo's distributor. Ingesters or block builders write them into blocks in object storage. Tempo serves its HTTP API on port 3200 by default. Trace lookup by ID is direct; TraceQL search reads the columns of the blocks in the time range.

Grafana creates the links from settings in three places, each naming the target datasource by `uid`.

| Link | Configured on | Setting | Needs |
|---|---|---|---|
| Metric to trace | Prometheus datasource | `exemplarTraceIdDestinations` | exemplars exposed and stored |
| Log to trace | Loki datasource | `derivedFields` | trace ID in the line or metadata |
| Trace to logs | Tempo datasource | `tracesToLogsV2` | span attributes mapped to Loki labels |
| Trace to metrics | Tempo datasource | `tracesToMetrics` | matching service labels |

Span attributes and Loki labels often use different names: OpenTelemetry has `service.name`, the log stream may have `service_name` or `app`. The tag mapping in `tracesToLogsV2` translates them. A small time shift around the span covers clock differences and log lines written slightly after the span ends.

> [!GOTCHA] Prometheus stores exemplars only when started with `--enable-feature=exemplar-storage`, and they are only scraped from the OpenMetrics or protobuf formats. Without that, the datasource setting draws no dots.
== diagram flow | Clicking from symptom to cause
Latency panel :: exemplar dot carries a trace_id
Tempo :: waterfall shows which span is slow
Span link :: builds a Loki query for that service and time
Loki :: log lines explain the failure
== walkthrough
Provision the Loki and Tempo datasources with links in both directions, then search Tempo with TraceQL and fetch a trace.
== example Link logs and traces in both directions
In provisioning files `$$` produces a literal dollar sign.
```yaml
apiVersion: 1
datasources:
  - name: Loki
    uid: loki-main
    type: loki
    url: http://loki:3100
    jsonData:
      derivedFields:
        - name: TraceID
          matcherRegex: 'trace_id=(\w+)'
          url: '$${__value.raw}'
          datasourceUid: tempo-main
  - name: Tempo
    uid: tempo-main
    type: tempo
    url: http://tempo:3200
    jsonData:
      tracesToLogsV2:
        datasourceUid: loki-main
        spanStartTimeShift: '-2m'
        spanEndTimeShift: '2m'
        filterByTraceID: true
        tags:
          - key: service.name
            value: service_name
```
== example Search for slow requests with TraceQL
```bash
$ curl -sG http://tempo:3200/api/search --data-urlencode 'q={ resource.service.name = "checkout" && duration > 2s }' --data-urlencode 'limit=1' | jq '.traces[0]'
{
  "traceID": "4bf92f3577b34da6a3ce929d0e0e4736",
  "rootServiceName": "gateway",
  "rootTraceName": "POST /pay",
  "startTimeUnixNano": "1767000000000000000",
  "durationMs": 3120
}
```
== example Confirm the trace can be fetched by ID
The count is the number of resource batches, roughly one per process that took part.
```bash
$ curl -s http://tempo:3200/api/traces/4bf92f3577b34da6a3ce929d0e0e4736 | jq '.batches | length'
3
```
== fail Log lines show no TraceID link
cause: The derived field regex does not match the line format, for example the log is JSON with "trace_id":"..." while the regex expects trace_id=.
fix: Adjust matcherRegex to the real format and test it in the datasource settings with a sample line.
check: logcli query --quiet --no-labels --limit=1 '{service_name="checkout"} |= "trace_id"'
```output
2026-12-29T10:14:07Z {"level":"error","trace_id":"4bf92f3577b34da6a3ce929d0e0e4736"}
```
== fail Logs for this span opens an empty result
cause: The mapped tag produces a label that does not exist in Loki, or filterByTraceID requires the ID in lines that do not log it.
fix: Map the span attribute to the label Loki really has, and disable filterByTraceID for services that do not log trace IDs.
check: logcli labels
```output
app
namespace
```
== fail A trace contains only one service
cause: The downstream call did not carry the traceparent header, so the next service started a new trace.
fix: Enable context propagation in the HTTP or messaging client and check that proxies do not strip the header.
check: curl -sG http://tempo:3200/api/search --data-urlencode 'q={ resource.service.name = "payments" }' | jq -r '.traces[0].rootServiceName'
```output
payments
```
== practice
Run two small instrumented services where one calls the other, logging the trace ID in each. Add an artificial one second delay in the callee. Success: from a log line you open the trace, the waterfall shows the delay in the callee, and the span's log link returns that service's lines for the same request.
== real
Teams standardise one field name for the trace ID and one service naming scheme across metrics, logs and traces, because every correlation link depends on those names agreeing. At volume they sample: tail sampling in a collector keeps slow and failed traces and a small share of the rest. The trade-off is that a particular healthy request may not be there to inspect.
== takeaways
- Correlation links are datasource settings that point at each other by `uid`.
- Attribute names and Loki label names must be mapped explicitly.
- Exemplars need to be exposed, stored and configured before dots appear.
- A one-service trace means context was not propagated.

> [!TIP] Test each direction with one known trace ID before announcing correlation to other teams; a link that returns nothing is quickly ignored.
== quiz
? Which setting turns a trace_id in a Loki log line into a link?
+ derivedFields on the Loki datasource
- tracesToLogsV2 on the Tempo datasource
- exemplarTraceIdDestinations on the Prometheus datasource
- an annotation query in the dashboard settings
= Derived fields extract a value from lines and link it to another datasource.
? Spans have service.name but streams are labelled app. What is needed?
+ A tag mapping in tracesToLogsV2 from service.name to app
- A second Tempo datasource dedicated to the app label
- A recording rule that copies spans into Loki
- A dashboard variable named service.name
= The mapping builds a selector with the label Loki knows.
? Exemplar dots never appear although traces exist. What is a likely cause?
+ Prometheus was not started with exemplar storage enabled
- Tempo keeps traces in object storage rather than memory
- The Loki datasource has no derived fields
- The dashboard uses a time series panel
= Exemplars are stored only with the feature flag and a compatible scrape format.
? Why should request rates not be computed by counting stored traces?
+ Sampling means only some requests are kept
- TraceQL cannot filter by service name
- Traces expire after one minute
- Spans have no timestamps
= Counts from sampled data are not the true traffic.
? Each service appears as its own root in Tempo. What is broken?
+ The trace context header is not passed between the services
- The Tempo URL in Grafana points at the wrong port
- The log lines lack a level field
- The Prometheus scrape interval is too long
= Propagation is what joins spans into one trace.
@@ grafana-visualization-zero-hero-m08-rbac-and-organization
summary: Give teams access through organization roles, teams and folder permissions, and check what an account can really do.
minutes: 35
== overview
Once several teams share one Grafana, you need to control who can see, change and administer what. The building blocks are organizations, organization roles, teams, folders and service accounts, plus fine-grained role-based access control in Grafana Enterprise and Cloud.

The usual design is one organization, a low default role, one team per group of people and one folder per team, with permissions on the folder. Separate **organizations** isolate users, datasources and dashboards completely; they suit unrelated tenants but make shared dashboards impossible, so do not use one per team by habit.

Folder permissions protect dashboards, not the data behind them. In open source Grafana, anyone in the organization can generally query any datasource in it. If data must be hidden, use a separate organization, separate datasource credentials that limit the data, or datasource permissions (Enterprise/Cloud).
== how
Every user has a role in each organization they belong to: **Viewer**, **Editor**, **Admin** or **None**. Separately, **Grafana server admin** manages the whole instance: organizations, global users and server settings.

Permissions are additive. A user gets the highest level from their organization role, their teams and any direct grant; there is no deny rule. To make a folder private, remove the default Viewer and Editor entries from it and then add the team.

| Folder level | Number in the API | Allows |
|---|---|---|
| View | 1 | open dashboards |
| Edit | 2 | change and create dashboards in it |
| Admin | 4 | also change the folder's permissions |

With OAuth, the role usually comes from the identity token through `role_attribute_path`, a JMESPath expression evaluated at each login. A role changed by hand in Grafana is then overwritten at the next login unless `skip_org_role_sync` is enabled. Automation uses service accounts with their own role and folder grants.

> [!GOTCHA] Adding a team with View to a folder restricts nothing while the folder still grants Editor to everyone with the Editor role. Grants only add.
== diagram layers | Access from widest to narrowest
Server admin :: manages all organizations and server settings
Organization role :: baseline for every resource in one organization
Team grant :: folder or dashboard level for a group
Direct grant :: exception for a single user or service account
== walkthrough
Create a team, restrict a folder to it and check effective permissions with a low-privilege token.
== example Create a team
```bash
$ curl -s -X POST http://localhost:3000/api/teams -H "Authorization: Bearer $GRAFANA_TOKEN" -H 'Content-Type: application/json' -d '{"name":"payments"}'
{"message":"Team created","teamId":4,"uid":"fe1xyz000payments"}
```
== example Replace a folder's permissions
The posted list replaces the existing one, so the default role entries disappear. Organization Admins keep access.
```bash
$ curl -s -X POST http://localhost:3000/api/folders/payments-folder/permissions -H "Authorization: Bearer $GRAFANA_TOKEN" -H 'Content-Type: application/json' -d '{"items":[{"teamId":4,"permission":2}]}'
{"message":"Folder permissions updated"}
```
== example Map identity provider groups to roles
In `grafana.ini`, people in neither group get Viewer.
```ini
[auth.generic_oauth]
enabled = true
client_id = grafana
client_secret = ${OAUTH_CLIENT_SECRET}
auth_url = https://id.example.com/authorize
token_url = https://id.example.com/token
api_url = https://id.example.com/userinfo
scopes = openid profile email groups
role_attribute_path = contains(groups[*], 'sre') && 'Admin' || contains(groups[*], 'developers') && 'Editor' || 'Viewer'
```
== fail A user still edits a folder after being removed from the team
cause: Their organization role is Editor and the folder still carries the default Editor grant.
fix: Lower their organization role or remove the role-based entry from the folder.
check: curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/folders/payments-folder/permissions | jq -c '.[] | [.role, .team, .permissionName]'
```output
["Editor","","Edit"]
[null,"payments","Edit"]
```
== fail A role set by hand reverts at the next login
cause: Role synchronisation from the OAuth provider overwrites it on every sign-in.
fix: Change the user's group in the identity provider, or set skip_org_role_sync = true if roles should be managed in Grafana.
check: grep -E 'role_attribute_path|skip_org_role_sync' /etc/grafana/grafana.ini
```output
role_attribute_path = contains(groups[*], 'sre') && 'Admin' || 'Viewer'
```
== fail Pipeline gets 403 when saving a dashboard
cause: The service account is a Viewer and has no Edit grant on the target folder.
fix: Grant Edit on that folder to the service account instead of making it an organization Admin.
check: curl -s -X POST http://localhost:3000/api/dashboards/db -H "Authorization: Bearer $CI_TOKEN" -H 'Content-Type: application/json' -d '{"folderUid":"payments-folder","dashboard":{"title":"probe"}}'
```output
{"message":"You'll need additional permissions to perform this action. Permissions needed: dashboards:create", ...}
```
== practice
Create two users with the Viewer role, two teams and two private folders. Grant each team Edit on its own folder. Success: each user can edit a dashboard in their folder and cannot open the other folder, verified by logging in as each. Then raise one user to Editor and explain why they still cannot see the other private folder.
== real
Organizations tie team membership to identity provider groups (team sync is an Enterprise and Cloud feature) so joiners and leavers are handled in one place. New users default to Viewer. The risk that grows quietly is service accounts with the Admin role and tokens without expiry, so review them on a schedule and give each pipeline only the folder it manages.
== takeaways
- Permissions only add; restrict by removing broad grants.
- Folders plus teams cover most multi-team needs within one organization.
- Folder permissions do not by themselves stop datasource queries.
- External role sync overwrites manual role changes.

> [!TIP] Test permissions with a real low-privilege login or token. What an Admin sees proves nothing about what a Viewer can do.
== quiz
? How do you make a folder visible only to one team?
+ Remove the default Viewer and Editor grants, then grant the team
- Add a deny entry for every other team
- Set the team's members to the organization role None on the folder
- Move the folder's dashboards into the General folder
= There are no deny rules, so broad grants must be removed.
? A Viewer is in a team with Edit on a folder. What can they do there?
+ Edit dashboards in that folder, because the highest grant applies
- Only view, because the organization role caps all grants
- Nothing, because the two levels conflict
- Change the server settings from within that folder
= Folder grants can raise access above the organization role.
? Which statement about folder permissions in open source Grafana is correct?
+ They control dashboards but do not limit what a datasource query can read
- They encrypt the datasource for users outside the team
- They filter query results to series owned by the team
- They stop alert rules in other folders from using the same datasource
= Data restrictions need other measures.
? When are separate organizations justified?
+ When tenants must not share users, datasources or dashboards
- When two squads of one company want different folder names
- When a dashboard needs more than one variable
- When a pipeline needs its own token
= Organizations are a full isolation boundary with no sharing.
? A manually promoted OAuth user drops back to Viewer each morning. Why?
+ The role expression is applied again at each login
- Session cookies store the old role for one week
- The team sync job deletes promoted users
- Folder permissions override the organization role downwards
= The provider is treated as the source of roles.
@@ grafana-visualization-zero-hero-m09-performance-and-scaling
summary: Find why dashboards load slowly, cut the query load they create, and run more than one Grafana replica correctly.
minutes: 40
== overview
"Grafana is slow" almost always means queries are slow or too numerous. The server mostly forwards requests; the datasource does the work and the browser draws the result. Improving performance starts with measuring which of the three takes the time.

Query load equals roughly panels times repeated copies times viewers, divided by the refresh interval. A dashboard with 30 panels, refreshing every 10 seconds, open on 20 screens, issues 60 queries a second from one page.

Scaling Grafana itself (more replicas, a larger database) helps with many users, many alert rules and rendering. It does nothing for a single expensive PromQL expression, which must be fixed at the source with better selectors or recording rules.
== how
The time for one panel is queueing in the browser, the Grafana server's permission check and proxying, the backend's execution and transfer, then rendering. The query inspector shows request time and data size; `[dataproxy] timeout` (30 seconds by default) bounds how long the server waits for a backend.

Grafana asks for about as many points as the panel is wide (`maxDataPoints`), which sets the step. A panel's **min interval** stops it asking for finer data than the scrape interval. Rows that are collapsed do not query until opened. Several panels can reuse one result through the **Dashboard** datasource.

For high availability, replicas share one PostgreSQL or MySQL database. Alerting needs extra settings, `ha_peers` or `ha_redis_address` under `[unified_alerting]`, so replicas coordinate notifications; without them each sends its own. Query caching is a Grafana Enterprise and Cloud feature.

| Symptom | Likely layer | Evidence |
|---|---|---|
| One panel slow, others fast | backend query | inspector request time |
| Browser freezes | too many series or points | rows returned |
| All pages slow, including menus | Grafana or its database | server metrics |
| Duplicate notifications | alerting HA not configured | peer metrics |

> [!GOTCHA] A repeated panel over a variable with "All" selected creates one panel, and one set of queries, per value. A list of 200 hosts turns one panel into 200.
== diagram flow | Where panel time is spent
Browser :: waits for a connection and later draws the series
Grafana :: authorizes and proxies the request
Backend :: reads and aggregates the samples
Transfer :: result size grows with series and points
== walkthrough
Read Grafana's own metrics to find slow datasource requests, enforce a minimum refresh, and configure two replicas.
== example Scrape Grafana's own metrics
```bash
$ curl -s http://grafana:3000/metrics | grep -E '^grafana_datasource_request_duration_seconds_(sum|count)' 
grafana_datasource_request_duration_seconds_sum{code="200",datasource="Prometheus",datasource_type="prometheus",...} 912.4
grafana_datasource_request_duration_seconds_count{code="200",datasource="Prometheus",datasource_type="prometheus",...} 1520
```
== example Precompute an expensive panel query
Load this as a Prometheus rule file and point the panel at the new series.
```yaml
groups:
  - name: dashboard-precompute
    interval: 30s
    rules:
      - record: job_route:http_requests:rate5m
        expr: sum by (job, route) (rate(http_requests_total[5m]))
```
== example Settings shared by two replicas
```ini
[database]
type = postgres
host = pg.example.com:5432
name = grafana
user = grafana
password = ${PG_PASSWORD}

[dashboards]
min_refresh_interval = 30s

[unified_alerting]
ha_listen_address = 0.0.0.0:9094
ha_advertise_address = ${POD_IP}:9094
ha_peers = grafana-0:9094,grafana-1:9094
```
== fail Panels fail after 30 seconds with a timeout
cause: The backend takes longer than the data proxy timeout.
fix: Make the query cheaper first. Raise the dataproxy timeout only for datasources that legitimately need it, and raise the backend and load balancer limits to match.
check: curl -s -o /dev/null -w '%{time_total}\n' -G http://prometheus:9090/api/v1/query_range --data-urlencode 'query=sum(rate(http_requests_total[5m]))' --data-urlencode "start=$(($(date +%s)-2592000))" --data-urlencode "end=$(date +%s)" --data-urlencode 'step=300'
```output
41.208
```
== fail Every alert notification arrives twice
cause: Two replicas evaluate and notify independently because they are not configured as a cluster.
fix: Set ha_peers or ha_redis_address on all replicas and open the peer port for both TCP and UDP.
check: curl -s http://grafana:3000/metrics | grep -E '^grafana_alerting_cluster_members|^alertmanager_cluster_members'
```output
grafana_alerting_cluster_members 1
```
== fail Login and saving become slow and logs report database is locked
cause: SQLite serialises writes and cannot keep up with sessions, alert state and annotations under load.
fix: Move to PostgreSQL or MySQL before adding users or replicas.
check: journalctl -u grafana-server | grep -c 'database is locked'
```output
214
```
== practice
Take your busiest dashboard and record, from the query inspector, the number of queries, total time and rows. Apply three changes: a longer refresh, collapsed rows for detail panels and one recording rule. Success: a written before and after showing fewer queries on load and a shorter time for the slowest panel.
== real
Large installations set a minimum refresh interval, watch Grafana's own request metrics and the datasource's query metrics, and review the heaviest dashboards each quarter. Wall screens are the frequent offender. Replicas are added for availability more than speed, and the shared database then needs backups and monitoring like any production database.
== takeaways
- Measure whether the time is in the query, the server or the browser.
- Load multiplies with panels, repeats, viewers and refresh rate.
- High availability needs a shared database and alerting peer settings.
- Recording rules make expensive dashboard queries cheap.

> [!TIP] Start with collapsed rows: they cost no configuration and stop detail queries from running for people who never open them.
== quiz
? Adding a second Grafana replica does not speed up one slow panel. Why?
+ The time is spent in the datasource executing the query
- Replicas only serve users with the Viewer role
- A panel always runs on the replica that created it
- The second replica disables browser caching
= Grafana replicas do not make backend queries faster.
? Which change most directly reduces load from a wall screen?
+ Lengthening the dashboard refresh interval
- Renaming the dashboard folder
- Enabling anonymous viewing
- Adding a second legend to each panel
= Query rate is inversely proportional to the interval.
? Two replicas send duplicate alerts. What is missing?
+ Alerting high availability settings so they coordinate
- A separate SQLite file for each replica
- A second contact point of the same type
- A longer pending period on every rule
= Peers or Redis let the replicas deduplicate notifications.
? A browser tab hangs on one panel although the query returns quickly. What is likely?
+ The result has far too many series or points to draw
- The data proxy timeout is too short
- The database is locked
- The service account token expired
= Rendering cost grows with the data returned.
? What does a panel's min interval setting do?
+ Stops the step from being finer than the value you set
- Delays the first query by that amount of time
- Caps how often a user may press refresh
- Sets how long results stay in the database
= It avoids requesting more points than the data has.
@@ grafana-visualization-zero-hero-m10-enterprise-observability-design
summary: Run Grafana as a managed platform: configuration as code, backups, upgrades and a clear split between platform and teams.
minutes: 45
== overview
At company scale Grafana is a platform used by many teams. The design questions are no longer about a panel but about ownership: who adds datasources, how dashboards are reviewed, how the service is recovered, and what happens when it is down during an outage it should explain.

A workable split: the platform team owns the server, authentication, datasources, shared dashboards and upgrades; product teams own their folders, alerts and service dashboards. Everything shared is defined in version control.

Do not centralise every dashboard change through the platform team, which only creates a queue. And do not let the monitoring system depend entirely on what it monitors: if Grafana, its database and Prometheus share one cluster with the application, a cluster failure removes your view and your alerts together.
== how
State lives in four places, and recovery needs all of them: the **database** (dashboards, users, rules, annotations), the **secret_key** that decrypts datasource secrets, **deployment configuration** including provisioning files and plugin versions, and the **datasources' own data**, which Grafana does not back up.

There are several ways to manage resources as code, and each object should have exactly one owner.

| Method | Good for | Watch out |
|---|---|---|
| File provisioning | datasources, baseline dashboards | files must reach every replica |
| Terraform `grafana` provider | folders, teams, permissions, datasources | UI edits show up as drift |
| Git Sync (Grafana 12 and later) | dashboards edited in the UI and reviewed as pull requests | check which resources your version supports |
| Manual UI | personal experiments | no review, no history outside Grafana |

External dead man's switch monitoring covers the platform itself: an always-firing alert is sent to an outside service that pages when the signal stops. Upgrades are rehearsed against a copy of the database, because a newer Grafana migrates the schema and an older one is not guaranteed to run on it.

> [!GOTCHA] Rolling back the container image after a failed upgrade is not enough. Restore the database backup taken before the upgrade as well.
== diagram map | Platform responsibilities | Grafana platform
Identity :: sign-in and group mapping from the company provider
Configuration as code :: datasources, folders and permissions in version control
State :: database backups plus secret_key held in a vault
Self monitoring :: Grafana metrics and an external dead man's switch
Team folders :: dashboards and alerts owned by product teams
== walkthrough
Manage a folder and dashboard with Terraform, back up the database, and define the heartbeat rule.
== example Define a team folder and dashboard in Terraform
```hcl
terraform {
  required_providers {
    grafana = { source = "grafana/grafana" }
  }
}

provider "grafana" {
  url  = "https://grafana.example.com"
  auth = var.grafana_token
}

variable "grafana_token" {
  sensitive = true
}

resource "grafana_folder" "payments" {
  title = "Payments"
}

resource "grafana_dashboard" "overview" {
  folder      = grafana_folder.payments.uid
  config_json = file("${path.module}/dashboards/overview.json")
}
```
== example Back up the database before an upgrade
```bash
$ pg_dump -h pg.example.com -U grafana -Fc -f grafana-pre-upgrade.dump grafana && pg_restore --list grafana-pre-upgrade.dump | grep -E 'TABLE DATA public (dashboard|alert_rule|data_source) '
4310; 0 16512 TABLE DATA public alert_rule grafana
4322; 0 16601 TABLE DATA public dashboard grafana
4324; 0 16620 TABLE DATA public data_source grafana
```
== example An always-firing heartbeat alert
Prometheus evaluates it and Alertmanager forwards it to an outside service on a short repeat interval.
```yaml
groups:
  - name: meta
    rules:
      - alert: Watchdog
        expr: vector(1)
        labels:
          severity: none
        annotations:
          summary: Alerting pipeline is alive
```
== fail Terraform wants to revert a dashboard someone improved
cause: The dashboard is owned by Terraform but was edited in the UI, so the stored JSON no longer matches the file.
fix: Copy the change into the JSON file and apply. Tell editors which folders are managed, or move those dashboards to a UI-friendly workflow.
check: terraform plan -detailed-exitcode
```output
  # grafana_dashboard.overview will be updated in-place
...
Plan: 0 to add, 1 to change, 0 to destroy.
```
== fail Restored instance cannot query any datasource
cause: The database was restored but the secret_key was not part of the recovery plan and the new server uses another value.
fix: Store secret_key in the secrets manager, restore it with the database and test recovery regularly.
check: curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/datasources/uid/prom-main/health
```output
{"message":"...","status":"ERROR"}
```
== fail Nobody was told that monitoring was down
cause: Alerting ran in the same environment that failed and nothing outside expected a signal from it.
fix: Send the heartbeat to an external dead man's switch and test it by stopping Alertmanager.
check: amtool alert query alertname=Watchdog --alertmanager.url=http://alertmanager:9093
```output
Alertname  Starts At                Summary                     State
Watchdog   2026-12-01 09:00:00 UTC  Alerting pipeline is alive  active
```
== practice
Write a one page recovery plan for your Grafana and then execute it: restore the database and `secret_key` into an empty instance with the same provisioning files. Success: a user can log in, open a dashboard with live data and see the alert rules. Record the time it took and every step that was missing from the plan.
== real
Platform teams publish a short contract: which folders are managed as code, how to request a datasource, upgrade windows and the availability target of Grafana itself. Some buy a hosted service and keep only the configuration as code, trading control and data locality for less operation. Either way, the recovery drill and the external heartbeat are what show the design works.
== takeaways
- Recovery needs the database, `secret_key` and deployment configuration together.
- Give each resource exactly one source of truth.
- Separate platform ownership from team ownership of folders.
- Monitor the monitoring from outside it.

> [!TIP] Mark managed folders in their names or descriptions so editors learn about the repository before Terraform or provisioning overwrites their work.
== quiz
? Which set is enough to rebuild Grafana with working datasources?
+ Database backup, secret_key and the deployment configuration
- Dashboard screenshots and the admin password
- The plugins directory and the browser bookmarks
- Prometheus data directory and Alertmanager silences
= Secrets are only usable with their key, and settings live outside the database.
? Why send an always-firing alert to an external service?
+ Its absence reveals that the alerting pipeline has stopped
- It warms the query cache for the dashboards
- It keeps the datasource token from expiring
- It tests that viewers can still log in
= Silence is otherwise indistinguishable from health.
? A dashboard is managed by both Terraform and UI edits. What goes wrong?
+ The next apply overwrites the UI changes
- Grafana creates two dashboards with one uid
- Terraform deletes the folder and its alerts
- The UI refuses to open the dashboard
= Two writers on one object cause drift and lost work.
? An upgrade fails and you redeploy the old image. What else may be required?
+ Restoring the database backup made before the upgrade
- Recreating every service account token
- Changing secret_key to a new value
- Deleting the provisioning directory
= Schema migrations are not designed to be undone by an older binary.
? Which arrangement keeps teams productive and the platform consistent?
+ Platform owns server and datasources, teams own their folders and alerts
- Platform edits each panel after a ticket from a team
- Each team runs its own unmanaged Grafana server
- All users receive the server admin role
= Clear ownership avoids both bottlenecks and sprawl.
