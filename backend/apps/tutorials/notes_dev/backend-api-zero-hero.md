@@ 1 HTTP, REST, and OpenAPI
== why
An API is a contract carried over HTTP: a method says what the caller intends, a URL names a resource, and a status code says what happened. OpenAPI writes that contract down in a file that tools can read, so documentation, client code and tests come from one source instead of from guesses about what the server does. When a mobile app and a server disagree, the raw request and response usually settle which side broke the agreement.

```mermaid
flowchart LR
  c["client"] -- "method + URL + headers + body" --> s["server"] -- "status + headers + body" --> c
```
== concepts
- **Safe and idempotent methods** — GET is safe (it asks for no change). PUT and DELETE are idempotent, so repeating them leaves the same state; POST promises neither.
- **Status classes** — 2xx means success, 4xx means the caller must change the request, 5xx means the server failed.
- **Content negotiation** — `Content-Type` names the format being sent and `Accept` names the format wanted back.
- **OpenAPI document** — A YAML or JSON file listing paths, operations, parameters, schemas and responses.
- **Conditional request** — The server returns an `ETag`; sending it back in `If-None-Match` gets a bodyless `304 Not Modified` if nothing changed.
== example
A small OpenAPI file describes one operation, including the failure a client has to handle.

```yaml
openapi: 3.1.0
info: {title: Parcel API, version: 1.0.0}
paths:
  /parcels/{id}:
    get:
      parameters:
        - {name: id, in: path, required: true, schema: {type: integer}}
      responses:
        "200": {description: The parcel}
        "404": {description: No parcel with that id}
```

```bash
$ curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8000/parcels/999999
404
```

The `-w` format prints only the status, which confirms the server returns the code the document promises for a missing parcel.
== fail
**1. Clients treat errors as success.**

The handler returns `200` with `{"error": "..."}` in the body, so retries, alerts and proxies see a healthy request. Return a 4xx or 5xx status and keep the body for the detail.

**2. A retried POST creates two orders.**

The first response was lost and the client sent the request again. Accept a client-generated idempotency key, store it under a unique constraint, and return the original result when it repeats.

**3. Generated clients break although the server works.**

The OpenAPI file was edited by hand and drifted from the code. Generate it from the code, or test real responses against the document in CI.
== real
Teams review the OpenAPI change before writing the handler, so frontend and backend agree on field names and errors early. Support engineers read the status code first to decide whether a ticket is a caller mistake or a server fault.
== quiz
? Which method is defined as idempotent?
+ PUT
- POST
- PATCH
= Sending the same PUT twice leaves the resource in the same state.
? What does `304 Not Modified` tell the client?
+ Its cached copy is still current
- The update was rejected
- The resource moved permanently
= It answers a conditional request and carries no body.
? A request body is valid JSON but the caller is not logged in. Which status fits?
+ 401
- 400
- 500
= 401 means authentication is missing or invalid.

@@ 2 Node.js and Express.js
== why
Node.js runs JavaScript on a server, and Express is a thin layer over its HTTP module that maps requests to functions. For backend work the pair suits I/O-heavy APIs: one process can wait on many database calls at once, as long as no handler hogs the single JavaScript thread. It also has a very large package ecosystem, so choosing and limiting dependencies becomes part of the backend engineer's job.
== concepts
- **Application object** — `express()` returns a function that handles requests; `listen` starts an HTTP server for it.
- **Handler** — A function receiving `req` and `res`; it must send a response or pass control on with `next`.
- **Body parser** — `express.json()` reads a JSON request body into `req.body`.
- **Promise-aware handlers** — In Express 5 a rejected promise from an async handler goes to the error handler automatically.
- **Non-blocking I/O** — While one request awaits the database, the same thread serves others.
== example
A service exposes one write endpoint for support tickets, kept in memory for the demonstration.

```js
// server.mjs
import express from 'express';
const app = express();
const tickets = [];
app.use(express.json());
app.post('/tickets', (req, res) => {
  const ticket = { id: tickets.length + 1, subject: req.body?.subject };
  if (!ticket.subject) return res.status(422).json({ error: 'subject is required' });
  tickets.push(ticket);
  res.status(201).location(`/tickets/${ticket.id}`).json(ticket);
});
app.listen(3000);
```

```bash
$ curl -s -w ' %{http_code}\n' -H 'Content-Type: application/json' -d '{"subject":"VPN down"}' http://localhost:3000/tickets
{"id":1,"subject":"VPN down"} 201
```

The response shows the stored object and the `201` status; `-i` would also reveal the `Location` header.
== fail
**1. `req.body` is `undefined`.**

No parser ran for this content type. Register `express.json()` before the route and have the client send `Content-Type: application/json`.

**2. The request hangs until the client times out.**

A code path returns without calling `res.send`, `res.json` or `next`. Make every branch end the response.

**3. All users slow down when one report is requested.**

The handler does heavy synchronous computation, so nothing else runs meanwhile. Move it to a worker thread or a background job.
== real
Product teams often use Express as a backend-for-frontend that gathers data from several internal services and shapes it for one screen. The same language on both sides lets them share validation rules.
== quiz
? What parses a JSON request body in Express?
+ express.json()
- express.static()
- express.Router()
= It fills `req.body` when the content type matches.
? An async Express 5 handler throws. What happens?
+ The error reaches the error-handling middleware
- The request is retried
- The route is removed
= Express 5 forwards rejected promises to `next`.
? Why can one Node process serve many waiting requests?
+ I/O does not block the JavaScript thread
- Each request gets a new process
- Express compiles routes to threads
= The event loop resumes a handler when its I/O completes.

@@ 3 Python FastAPI services
== why
FastAPI builds an API from Python type hints: the same annotation validates input, converts types and appears in the generated OpenAPI document. That removes much hand-written checking. It runs on an ASGI server such as Uvicorn, so handlers may be `async` or ordinary functions. It is a common choice when the service sits next to data science or automation code that is already written in Python.
== concepts
- **Path operation** — A function decorated with a method and path, such as `@app.get("/rooms/{room_id}")`.
- **Pydantic model** — A class declaring body fields and types; invalid input is rejected before the handler runs.
- **Response model** — Declares the output shape and filters out fields that must not leave the server.
- **Dependency injection** — `Depends` supplies shared things such as a database session or the current user.
- **def versus async def** — Plain `def` handlers run in a thread pool; `async def` handlers run on the event loop itself.
== example
A meeting-room service validates a path parameter with nothing but its type.

```python
# main.py
from fastapi import FastAPI
app = FastAPI()

@app.get("/rooms/{room_id}")
def read_room(room_id: int):
    return {"room_id": room_id, "seats": 8}
```

```bash
$ fastapi dev main.py
$ curl -s http://127.0.0.1:8000/rooms/12
{"room_id":12,"seats":8}
$ curl -s http://127.0.0.1:8000/rooms/blue
{"detail":[{"type":"int_parsing","loc":["path","room_id"],"msg":"Input should be a valid integer, unable to parse string as an integer","input":"blue"}]}
```

The second reply is a `422`, and `loc` points to the exact input that failed. Interactive documentation is served at `/docs`.
== fail
**1. Latency spikes across every endpoint.**

An `async def` handler calls blocking code such as `time.sleep` or a synchronous database driver, freezing the event loop. Use an async library, or declare that handler with plain `def`.

**2. Password hashes appear in responses.**

The handler returns the database object and no output shape limits it. Set `response_model` to a schema without secret fields.

**3. `POST` returns 422 with `Field required`.**

The client's field names or nesting differ from the model. Read `loc` in the error and compare it with the schema at `/docs`.
== real
Data and platform teams use FastAPI to put a typed HTTP face on Python logic such as model scoring or automation scripts. The generated document lets other teams call it without reading the source.
== quiz
? What status does FastAPI return for a failed type validation?
+ 422
- 201
- 302
= The body lists each invalid input with its location.
? Where does a plain `def` path operation run?
+ In a thread pool
- On the event loop directly
- In the database
= That keeps blocking calls away from the loop.
? What does `response_model` do with an extra field in the returned object?
+ Removes it from the output
- Raises 404
- Adds it to the request model
= Output is filtered to the declared shape.

@@ 4 Django ORM and admin
== why
Django's ORM maps Python classes to tables and records schema changes as migrations in version control. Its admin generates a working back-office screen from the same models. Backend teams get data access and internal tooling quickly, but must watch the SQL the ORM writes on their behalf. It suits applications built around relational records with many relationships, such as bookings, catalogues or account management, where staff also need to edit data.
== concepts
- **Model** — A subclass of `models.Model`; each field becomes a column.
- **Migration** — A generated file describing a schema change, applied in order by `migrate`.
- **Lazy QuerySet** — Building a filter runs nothing; SQL executes when results are used.
- **Related-object loading** — `select_related` joins foreign keys; `prefetch_related` loads many-valued relations in a separate query.
- **ModelAdmin** — A class that chooses the columns, search fields and filters of an admin page.
== example
A library app adds a loan model and exposes it to staff.

```python
# models.py
class Loan(models.Model):
    title = models.CharField(max_length=200)
    returned = models.BooleanField(default=False)

# admin.py
@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    list_display = ["title", "returned"]
    list_filter = ["returned"]
```

```bash
$ python manage.py makemigrations library
Migrations for 'library':
  library/migrations/0001_initial.py
    + Create model Loan
$ python manage.py sqlmigrate library 0001
```

The first command writes the migration without touching the database; `sqlmigrate` prints the SQL so it can be reviewed before `migrate` runs it.
== fail
**1. A list page issues hundreds of queries.**

Each row touches a related object, the N+1 pattern. Add `select_related` or `prefetch_related` to the queryset, or `list_select_related` on the admin class.

**2. `no such column` or `column does not exist`.**

The code has a field that the database lacks. Run `showmigrations`, then create and apply the missing migration in that environment.

**3. `makemigrations` says it is impossible to add a non-nullable field without a default.**

Existing rows would have no value. Give a default, or add it as nullable, fill the data, then tighten the column in a later migration.
== real
The admin often becomes the support team's tool for looking up and correcting records, so permissions are set per group. Migration files are reviewed like code because they change production tables.
== quiz
? When does a QuerySet hit the database?
+ When its results are evaluated
- When `filter()` is written
- When the model is imported
= QuerySets are lazy.
? Which method joins a ForeignKey in the same SQL query?
+ select_related
- prefetch_related
- values_list
= The other issues an additional query.
? What applies migration files to the database?
+ migrate
- makemigrations
- collectstatic
= makemigrations only generates the files.

@@ 5 Authentication and JWT
== why
Authentication establishes who is calling. A JSON Web Token carries signed claims, so a service can check identity with a key instead of looking up a session on every request. The cost is that an issued token stays valid until it expires unless you add a revocation check. Authorisation, deciding what that caller may do, is a separate check that the token alone does not perform for you.

```mermaid
flowchart LR
  u["client"] -- "credentials" --> a["auth service"] -- "signed JWT" --> u
  u -- "Authorization: Bearer" --> api["API verifies signature and claims"]
```
== concepts
- **Three parts** — Header, payload and signature, each base64url encoded and joined with dots.
- **Signed, not secret** — Anyone holding a normal JWT can read its payload; the signature only prevents tampering.
- **Registered claims** — `iss`, `aud`, `sub` and `exp` say who issued it, for whom, about whom and until when.
- **Symmetric or asymmetric** — HS256 shares one secret; RS256 signs with a private key and verifies with a public one.
- **Refresh token** — A longer-lived, revocable credential used to obtain new short access tokens.
== example
Decoding a payload shows why secrets never belong in it.

```bash
$ python3 - <<'EOF'
import base64, json
part = "eyJzdWIiOiI0MiIsInJvbGUiOiJidWlsZGVyIn0"
print(json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))))
EOF
{'sub': '42', 'role': 'builder'}
```

No key was needed to read the claims, so decoding is never proof of identity; only verifying the signature is.
== fail
**1. Forged tokens are accepted.**

The code decodes without verifying, or lets the token header pick the algorithm. Verify with a library and pass an explicit allow-list of algorithms.

**2. Every token suddenly fails as expired or not yet valid.**

The clocks of issuer and verifier disagree. Synchronise them with NTP and allow only a few seconds of leeway.

**3. A token for one service works on another.**

Both trust the same key and neither checks the audience. Set `aud` when issuing and require it when verifying.
== real
Companies usually let an identity provider issue tokens through OpenID Connect, and APIs verify them with published public keys. Key rotation is planned in advance, with the `kid` header selecting the right key.
== quiz
? What can someone do with a stolen, unexpired access token?
+ Use it as the user until it expires
- Nothing without the password
- Only read the payload
= A bearer token is accepted from whoever presents it.
? Which key verifies an RS256 signature?
+ The public key
- The private key
- The user's password
= Only signing needs the private key.
? Why keep access tokens short-lived?
+ To limit how long a leaked token works
- To make payloads smaller
- To avoid verifying signatures
= Expiry bounds the damage.

@@ 6 Database integration patterns
== why
Most API bugs that lose or duplicate data sit between the handler and the database. A few patterns cover the common risks: reuse connections through a pool, wrap related writes in a transaction, let the database enforce uniqueness, and page through large results instead of returning them whole. They matter more than the choice of framework, because a concurrency mistake here corrupts stored data that a redeploy will not repair.
== concepts
- **Connection pool** — A bounded set of open connections that requests borrow and return.
- **Transaction** — A group of statements that all commit or all roll back.
- **Parameterised query** — Values travel separately from SQL text, which blocks injection.
- **Keyset pagination** — Ask for rows after the last seen key, instead of skipping rows with `OFFSET`.
- **Transactional outbox** — Write the change and an event row in one transaction; a relay publishes the event afterwards.
== example
Stock is moved between two warehouses so that a failure leaves neither side changed.

```sql
BEGIN;
UPDATE stock SET qty = qty - 5 WHERE warehouse = 'east' AND sku = 'A1' AND qty >= 5;
UPDATE stock SET qty = qty + 5 WHERE warehouse = 'west' AND sku = 'A1';
COMMIT;
```

```text
BEGIN
UPDATE 1
UPDATE 1
COMMIT
```

This is PostgreSQL output. `UPDATE 0` on the first statement would mean too little stock, and the application must then issue `ROLLBACK` instead of continuing.
== fail
**1. Requests hang once traffic rises.**

Connections are borrowed and not returned, often on an error path, so the pool empties. Release in a `finally` block or context manager and set an acquisition timeout.

**2. Two users claim the same username.**

The code checks for it and then inserts, and both checks pass. Add a unique constraint and turn the violation into `409 Conflict`.

**3. Page 5,000 of a listing takes seconds.**

`OFFSET` still reads and discards every skipped row. Filter on an indexed key: `WHERE id > :last_id ORDER BY id LIMIT 50`.
== real
Services multiply pool size by replica count and compare it with the database's connection limit before scaling out. Where that limit is tight, a pooler such as PgBouncer sits in between.
== quiz
? What makes a transfer of two updates all-or-nothing?
+ A transaction
- An index
- A connection pool
= Commit or rollback applies to both.
? Which protects against SQL injection?
+ Parameterised queries
- Longer pool timeouts
- Keyset pagination
= Input is never parsed as SQL.
? What problem does the outbox pattern solve?
+ Saving data but losing the matching event
- Slow full-table scans
- Weak passwords
= Both are written atomically, then relayed.

@@ 7 Caching and message queues
== why
A cache answers repeated reads without repeating the work; a queue lets an API accept a task now and finish it later. Both make responses faster and both add a second copy of the truth, so you have to decide how stale data may be and what happens when a message arrives twice. Introduce either one only when a measured problem justifies the extra moving part and the operational work that comes with it.

```mermaid
flowchart LR
  api["API"] --> cache["cache"]
  api --> db["database"]
  api --> q["queue"] --> w["worker"]
```
== concepts
- **Cache-aside** — Read the cache; on a miss read the database and store the result with an expiry.
- **Invalidation** — Delete or update the cached entry when the source changes.
- **Acknowledgement** — A worker confirms a message only after the work is done.
- **At-least-once delivery** — A message may be redelivered, so consumers must tolerate duplicates.
- **Dead-letter queue** — A holding place for messages that keep failing.
== example
A product lookup is cached in Redis for one minute.

```bash
$ redis-cli SET product:7 '{"price":450}' EX 60
OK
$ redis-cli GET product:7
"{\"price\":450}"
$ redis-cli TTL product:7
(integer) 57
$ redis-cli DEL product:7
(integer) 1
```

`TTL` counts down the remaining seconds, and the `DEL` is what a price update would do so the next read fetches fresh data.
== fail
**1. Users see old prices after an update.**

The write path changes the database and leaves the cache entry. Delete the key after committing and keep an expiry as a backstop.

**2. The database is flattened when a popular key expires.**

Many requests miss at the same moment and all recompute it. Let one caller rebuild under a short lock, and add random jitter to expiry times.

**3. Customers receive two receipt emails.**

The worker finished but died before acknowledging, so the broker redelivered. Record processed message ids and skip those already handled.
== real
APIs push email, image resizing and report generation to workers and reply `202 Accepted` with a status URL. Operators watch queue depth and the age of the oldest message to know whether workers keep up.
== quiz
? In cache-aside, what happens on a miss?
+ Read the source, then fill the cache
- Return 404
- Wait for the cache to refresh itself
= The application populates the cache.
? When should a worker acknowledge a message?
+ After the work succeeds
- Before reading it
- When it is published
= Early acknowledgement loses work on a crash.
? Which status means the task was accepted but not finished?
+ 202
- 204
- 409
= Processing continues after the response.

@@ 8 Observability and tracing
== why
Once one request passes through several services, a single log file cannot explain why it was slow. Metrics show that something is wrong, logs record individual events, and traces follow one request across processes. A shared trace id ties the three together. Without them, teams tend to blame each other's services, since nobody can show where the time in a failed request was actually spent.
== concepts
- **Span** — One timed operation, with a name, start, duration and attributes.
- **Trace** — The tree of spans produced by a single request.
- **Context propagation** — The W3C `traceparent` header carries the trace id to the next service.
- **Structured log** — Each entry is fields, such as JSON, that can be filtered rather than searched as prose.
- **RED metrics** — Request rate, error rate and duration for each endpoint.
== example
A FastAPI service is started with OpenTelemetry's zero-code agent, printing spans to the console.

```bash
$ pip install opentelemetry-distro opentelemetry-exporter-otlp
$ opentelemetry-bootstrap -a install
$ opentelemetry-instrument --traces_exporter console --metrics_exporter none \
    --service_name billing uvicorn main:app
$ curl -s -H 'traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01' http://127.0.0.1:8000/invoices/3
```

The printed server span has `"trace_id": "0x4bf92f3577b34da6a3ce929d0e0e4736"` and parent id `0x00f067aa0ba902b7`, proving the service joined the caller's trace instead of starting a new one.
== fail
**1. Traces stop at a service boundary.**

The outgoing call or queue message does not carry the context. Instrument the client library, or inject `traceparent` into message headers yourself.

**2. The metrics store runs out of memory.**

A label holds user ids or raw URLs, creating a series per value. Label by route template and put identifiers on spans and logs.

**3. Averages look fine while users complain.**

A mean hides the slow tail. Record histograms and alert on p95 or p99 latency per endpoint.
== real
On-call engineers start from an alert on error rate or latency, open an example trace and find which span took the time. Services return or log the trace id so a support ticket can be matched to it.
== quiz
? What does `traceparent` carry?
+ Trace id, parent span id and flags
- The user's password
- The response body
= It is how the next service joins the trace.
? Which signal best shows where time went inside one request?
+ A trace
- A request counter
- A health check
= Spans show each step's duration.
? Which is a risky metric label?
+ user_id
- method
- route template
= Unbounded values explode series count.

@@ 9 Load testing and scaling
== why
A load test tells you how many requests a service handles before latency or errors become unacceptable, and which part gives out first. Without one, capacity is a guess. Scaling then means fixing that bottleneck or adding copies, which only helps if the copies do not share the limit. Run it before users do the experiment for you, and repeat it whenever data volume or traffic shape changes substantially.
== concepts
- **Latency percentile** — p95 is the time within which 95 percent of requests finished.
- **Virtual user** — A simulated client that loops through a script.
- **Threshold** — A pass or fail rule on a metric, so a test can gate a release.
- **Horizontal scaling** — Running more instances behind a load balancer.
- **Statelessness** — Session and file data live outside the instance, so any instance can serve any request.
== example
A k6 script holds 50 virtual users on a search endpoint and fails if the tail is slow.

```js
// search.js
import http from 'k6/http';
import { sleep } from 'k6';
export const options = {
  vus: 50, duration: '2m',
  thresholds: { http_req_duration: ['p(95)<300'], http_req_failed: ['rate<0.01'] },
};
export default function () {
  http.get('https://staging.example.com/search?q=lamp');
  sleep(1);
}
```

```text
$ k6 run search.js            # summary abridged; numbers depend on the system
    http_req_duration
    ✗ 'p(95)<300' p(95)=812.4ms
    http_req_failed
    ✓ 'rate<0.01' rate=0.00%
```

Nothing errored, but the p95 threshold was crossed, so k6 exits non-zero and the pipeline stops.
== fail
**1. The test looks excellent but production is slow.**

It ran against a tiny dataset or hit one cached URL. Use realistic data volume and vary the parameters.

**2. Adding instances makes errors worse.**

They share a database and each opens its own pool, exhausting connections. Lower per-instance pool size, pool centrally, or fix the query first.

**3. The load generator itself is the limit.**

Its CPU or network is saturated, so the measured latency includes its own delay. Watch the generator and distribute the load if needed.
== real
Teams run a short load test before peak events and after risky changes, on an environment sized like production. The result sets autoscaling limits and a known ceiling for incident planning.
== quiz
? What does p95 latency of 300 ms mean?
+ 95 percent of requests took 300 ms or less
- The average was 300 ms
- Only 95 requests succeeded
= The slowest 5 percent took longer.
? What must be true to add instances freely?
+ No request depends on one instance's local state
- Each has its own database copy
- The service is written in one language
= Any instance must be able to serve any request.
? Why set thresholds in a load test?
+ To turn results into pass or fail
- To raise server capacity
- To hide errors
= A pipeline can act on the exit code.

@@ 10 Enterprise API governance
== why
With dozens of teams publishing APIs, inconsistency becomes a cost: every consumer learns different errors, pagination and login rules, and a careless change breaks someone unknown. Governance is the small set of shared rules, automated checks and lifecycle steps that keep APIs predictable without a committee reviewing every commit. The goal is that a developer who has integrated with one of your APIs can guess correctly how the next one behaves.
== concepts
- **Style guide** — Agreed naming, error format, pagination and authentication rules.
- **Linting** — A tool such as Spectral checks OpenAPI files against those rules in CI.
- **Breaking change** — Removing a field, adding a required input or changing a type that clients rely on.
- **Problem details** — RFC 9457 defines a standard `application/problem+json` error body.
- **Deprecation headers** — `Deprecation` (RFC 9745) and `Sunset` (RFC 8594) announce that an endpoint is going away and when.
== example
An old endpoint keeps working but now announces its retirement.

```js
app.get('/v1/invoices', (req, res, next) => {
  res.set('Deprecation', '@1798761600');               // 2027-01-01 00:00 UTC
  res.set('Sunset', 'Thu, 01 Jul 2027 00:00:00 GMT');
  res.set('Link', '</v2/invoices>; rel="successor-version"');
  next();
}, listInvoices);
```

```bash
$ curl -sI http://localhost:3000/v1/invoices | grep -Ei '^(deprecation|sunset|link)'
Deprecation: @1798761600
Sunset: Thu, 01 Jul 2027 00:00:00 GMT
Link: </v2/invoices>; rel="successor-version"
```

Clients and gateways can log these headers and find their remaining v1 calls before the shutdown date.
== fail
**1. A harmless-looking rename breaks a partner.**

A field name is part of the contract. Compare the new OpenAPI file with the released one in CI and ship renames as an added field followed by deprecation of the old.

**2. Nobody knows who calls the old version.**

Clients are anonymous at the gateway. Require an application identity per consumer and record usage by version.

**3. Teams route around the standards.**

Rules live in a long document and are enforced late by hand. Encode them as lint rules and provide a service template that already passes.
== real
A platform group usually owns the gateway, the API catalogue and the lint ruleset, while product teams own their contracts. Exceptions are recorded with an owner and a date rather than silently tolerated.
== quiz
? Which change breaks existing clients?
+ Making a new request field required
- Adding an optional response field
- Improving a description
= Old requests would now be rejected.
? What does the `Sunset` header give?
+ The date the resource is expected to stop working
- The token expiry
- The cache lifetime
= It is defined by RFC 8594.
? Where should style rules be enforced?
+ In CI on the API description
- Only in a yearly audit
- In each client
= Early automated feedback is cheap.
