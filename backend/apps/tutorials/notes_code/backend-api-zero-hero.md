reading: RFC 9110 (HTTP Semantics), the OpenAPI Specification at spec.openapis.org, and the OWASP API Security Top 10.

@@ 1 HTTP, REST, and OpenAPI
== why
Services written in different languages, by different teams, need an agreement about how to talk. HTTP supplies the transport and a shared vocabulary of methods and status codes. **REST** is a style for using that vocabulary: model your domain as resources with addresses, and act on them with standard methods. **OpenAPI** writes the agreement down in a form tools can read.

The benefit is that generic machinery understands your traffic. A cache knows a `GET` can be reused. A client library knows a `PUT` may be retried. A monitoring system knows that a 503 is your fault and a 404 is probably not. An API that answers everything with `200` and an error message inside the body loses all of this.

== inside
An HTTP request is a method, a target, headers and an optional body. A response is a status code, headers and a body. The protocol is stateless: each request must carry what the server needs to understand it.

Two properties of methods matter most. A method is **safe** if it is not meant to change state, and **idempotent** if sending it twice has the same intended effect as once. Networks fail after the server has acted but before the client hears back, so whether a retry is harmless depends on idempotency. `POST` is not idempotent, which is why payment APIs accept an **idempotency key** header and store the first result against it.

Caching and concurrency use validators. The server labels a representation with an `ETag`. A later `GET` with `If-None-Match` receives `304` with no body if nothing changed. An update with `If-Match` receives `412` if someone else changed the resource first, which prevents silent overwrites.

| Method | Safe | Idempotent | Typical success |
|---|---|---|---|
| GET | yes | yes | 200 |
| POST | no | no | 201 with `Location` |
| PUT | no | yes | 200 or 204 |
| PATCH | no | not guaranteed | 200 |
| DELETE | no | yes | 204 |

> **Note:** Idempotent refers to the effect on the server, not the reply. A second `DELETE` may answer 404 and the method is still idempotent.

== diagram
type: flow
title: A safe update with an ETag
- Read: the client fetches the resource and keeps its ETag.
- Edit: it prepares a change based on that version.
- Conditional write: the update is sent with If-Match.
- Compare: the server checks the current ETag against it.
- Outcome: apply and return a new tag, or answer 412.

== examples
### Retrying a POST safely
The server remembers the outcome under the client's key, so a repeat creates nothing.

```python
payments = []
seen = {}

def create_payment(key, amount):
    if key in seen:
        stored_amount, response = seen[key]
        if stored_amount != amount:
            return 422, "key reused with different body"
        return response
    payments.append(amount)
    response = (201, f"/payments/{len(payments)}")
    seen[key] = (amount, response)
    return response

print(create_payment("k1", 50))
print(create_payment("k1", 50))
print(create_payment("k1", 75))
print(create_payment("k2", 50))
print("charges:", payments)
```

```output
(201, '/payments/1')
(201, '/payments/1')
(422, 'key reused with different body')
(201, '/payments/2')
charges: [50, 50]
```

### ETags on a real request cycle
Two clients read the same version; only the first write wins.

```python
import hashlib
from fastapi import FastAPI, Header, Response
from fastapi.testclient import TestClient

app = FastAPI()
doc = {"title": "Plan"}

def etag():
    return '"' + hashlib.sha256(doc["title"].encode()).hexdigest()[:8] + '"'

@app.get("/doc")
def read(response: Response, if_none_match: str | None = Header(None)):
    if if_none_match == etag():
        return Response(status_code=304)
    response.headers["ETag"] = etag()
    return doc

@app.put("/doc")
def write(body: dict, if_match: str | None = Header(None)):
    if if_match is None:
        return Response(status_code=428)
    if if_match != etag():
        return Response(status_code=412)
    doc.update(body)
    return Response(status_code=204)

c = TestClient(app)
tag = c.get("/doc").headers["ETag"]
print(c.get("/doc", headers={"If-None-Match": tag}).status_code)
print(c.put("/doc", json={"title": "A"}, headers={"If-Match": tag}).status_code)
print(c.put("/doc", json={"title": "B"}, headers={"If-Match": tag}).status_code)
print(c.put("/doc", json={"title": "B"}).status_code, c.get("/doc").json())
```

```output
304
204
412
428 {'title': 'A'}
```

== fail
**1. 415 Unsupported Media Type**

Cause: The body was sent without the `Content-Type` the server requires, often a JSON string posted as `text/plain` or form data.

Fix: Set `Content-Type: application/json` and check the client is not overriding it.

**2. 405 Method Not Allowed**

Cause: The path exists but not for that method, for example `POST /users/5` where only `GET` and `PUT` are defined.

Fix: Read the `Allow` header in the response, which lists the accepted methods, and post new items to the collection.

**3. A customer is charged twice after a timeout**

Cause: The client retried a `POST` whose first attempt had already succeeded.

Fix: Require an idempotency key on operations with side effects and store it with a unique constraint.

**4. Monitoring shows no errors while users report failures**

Cause: The API returns `200` with `{"error": ...}` in the body.

Fix: Use 4xx for caller mistakes and 5xx for server faults, with a consistent error document.

== practice
Design an API for library loans on paper: list the resources, and for each operation give method, path, success status, error statuses and whether a retry is safe. Then write it as an OpenAPI file and load it into a viewer. It passes when no path contains a verb such as `create`, lending an already loaned copy has a defined 409 response, and a colleague can write a client from the file alone.

== real
Companies publish a style guide covering naming, pagination (usually cursor based for large or changing collections), error format (often RFC 9457 problem details) and how versions are introduced. Many design the OpenAPI document first and review it before any code exists. Gateways and load balancers rely on correct method semantics to decide which failed requests they may resend to another instance.

== quiz
? A client times out on a `PUT` and retries. Why is this usually acceptable?
+ PUT is defined as idempotent, so repeating it leaves the same state
- PUT never changes data
- Servers ignore the second request automatically
- HTTP guarantees delivery once
= The method's semantics promise a repeatable effect.

? What does a 412 response tell the client?
+ Its precondition failed, typically because the resource changed
- The body was too large
- It must log in again
- The server is overloaded
= Fetch the current version and reapply the change.

? Which status best fits creating a new order?
+ 201 with a Location header
- 200 with an empty body
- 302
- 204 with the order in the body
= It states that a resource now exists and where.

? Why is cursor pagination preferred for a feed that receives new items constantly?
+ Offsets shift as rows are inserted, causing repeats or gaps
- Offsets are not valid in URLs
- Cursors make responses smaller than one item
- OpenAPI cannot describe offsets
= A cursor anchors the next page to a specific item.

? What is the main value of an OpenAPI document beyond reading it?
+ Tools can generate clients, validate traffic and detect breaking changes
- It encrypts requests
- It replaces the server implementation in production
- It guarantees low latency
= It is a machine-readable contract.

@@ 2 Node.js and Express.js
== why
Node.js runs JavaScript on the server. Its strength is handling many connections that are mostly waiting, which describes a typical API that sits between clients and a database. **Express** is a small layer over Node's HTTP module that adds routing and a chain of functions, called middleware, that each request passes through.

Express makes few decisions for you. Validation, error format and project structure are yours, which is why two Express codebases can look nothing alike. Understanding the chain is what keeps one of them maintainable.

== inside
Node executes your JavaScript on a single thread driven by an event loop. Input and output are handed to the operating system or a small internal thread pool, and a callback or promise continues your code when they complete. A long synchronous computation therefore delays every other request.

Express keeps an ordered stack of layers. For each request it walks the stack and runs those whose path and method match. A middleware receives `req`, `res` and `next`. It must do exactly one of two things: end the response, or call `next()`. Calling `next(err)` skips ordinary middleware and jumps to **error handlers**, recognised by having four parameters.

`express.json()` is middleware that reads the body and sets `req.body`. It only acts when the content type is JSON. In Express 5, a rejected promise from an `async` handler is passed to the error handler automatically; in Express 4 it is not, so you catch and call `next(err)` yourself.

| Call | Effect |
|---|---|
| `app.use(fn)` | runs for every method under a path prefix |
| `app.get(path, fn)` | runs for one method and exact route pattern |
| `next()` | continue to the next matching layer |
| `next(err)` | go to error handling |
| `express.Router()` | a mountable group of routes |

> **Warning:** Order is the configuration. A route registered above `express.json()` sees no parsed body, and an error handler registered above the routes never catches their errors.

== diagram
type: flow
title: The middleware stack for one request
- Logger: records the method and path then calls next.
- Body parser: turns JSON bytes into an object.
- Auth: rejects early or attaches the user.
- Route handler: does the work and sends a response.
- Error handler: formats anything passed to next with an error.

== examples
### Order and early exit
The server picks a free port, serves three requests and closes.

```js
const express = require('express');
const app = express();
const log = [];

app.use((req, res, next) => { log.push(`${req.method} ${req.path}`); next(); });
app.use(express.json());

const auth = (req, res, next) =>
  req.get('x-key') === 'k1' ? next() : res.status(401).json({ error: 'no key' });

app.post('/notes', auth, (req, res) => res.status(201).json({ text: req.body.text }));

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}`;
  const post = async (path, headers) => {
    const r = await fetch(url + path, {
      method: 'POST',
      headers: { 'content-type': 'application/json', ...headers },
      body: JSON.stringify({ text: 'hi' }),
    });
    console.log(r.status, (r.headers.get('content-type') || '').split(';')[0]);
  };
  await post('/notes', {});
  await post('/notes', { 'x-key': 'k1' });
  await post('/missing', {});
  console.log(log);
  server.close();
});
```

```output
401 application/json
201 application/json
404 text/html
[ 'POST /notes', 'POST /notes', 'POST /missing' ]
```

### Central error handling for async routes
A wrapper forwards rejected promises, which works the same on either major version.

```js
const express = require('express');
const app = express();

class NotFound extends Error { status = 404; }
const wrap = (fn) => (req, res, next) => fn(req, res, next).catch(next);

app.get('/items/:id', wrap(async (req, res) => {
  const items = { 1: 'lamp' };
  if (req.params.id === 'boom') throw new Error('db password is hunter2');
  if (!items[req.params.id]) throw new NotFound('item not found');
  res.json({ name: items[req.params.id] });
}));

app.use((err, req, res, next) => {
  const status = err.status || 500;
  res.status(status).json({ error: status < 500 ? err.message : 'internal error' });
});

const server = app.listen(0, async () => {
  for (const id of ['1', '2', 'boom']) {
    const r = await fetch(`http://127.0.0.1:${server.address().port}/items/${id}`);
    console.log(r.status, await r.text());
  }
  server.close();
});
```

```output
200 {"name":"lamp"}
404 {"error":"item not found"}
500 {"error":"internal error"}
```

== fail
**1. Error [ERR_HTTP_HEADERS_SENT]: Cannot set headers after they are sent to the client**

Cause: A handler sent a response and kept going, then sent another, usually a missing `return` inside an `if`.

Fix: Write `return res.status(404).json(...)` so execution stops.

**2. TypeError: Cannot read properties of undefined (reading 'name')**

Cause: `req.body` is undefined because no body parser ran or the request lacked the JSON content type.

Fix: Register `express.json()` before the routes and validate that a body exists.

**3. Error: listen EADDRINUSE: address already in use :::3000**

Cause: Another process is already listening on that port.

Fix: Stop it or read the port from `process.env.PORT`.

**4. A request hangs until the client gives up**

Cause: A middleware neither responded nor called `next()`.

Fix: Check every branch, including error branches in callbacks.

== practice
Build a router for `/v1/tasks` with validation middleware, a not-found handler returning JSON and one error handler. Add an endpoint that loops for two seconds and time a second request while it runs. The exercise is done when unknown routes answer in your error format, no handler contains a `try` block, and you can explain why the second request waited.

== real
Express services normally add security headers, a request size limit, structured logging with a request id and a schema validation library. They run as several processes or containers to use more than one core, set `NODE_ENV=production`, and handle `SIGTERM` by calling `server.close()` so open requests finish. CPU-heavy work is moved to worker threads or a job queue, and dependencies are audited since a small app can pull in many packages.

== quiz
? How does Express recognise an error-handling middleware?
+ It declares four parameters
- Its name starts with error
- It is registered first
- It returns a promise
= The signature with `err` marks it.

? A middleware does not call `next()` and sends nothing. What happens?
+ The request stays open until something times out
- Express sends 404
- The next middleware runs anyway
- The process exits
= The chain only advances when told to.

? Why does a long synchronous loop in one handler slow all users?
+ JavaScript runs on one thread, so the event loop cannot proceed
- Express locks the router
- HTTP allows one connection at a time
- The body parser must finish first
= Nothing else executes until the loop returns.

? What does `next(err)` do?
+ Skips to error handlers
- Retries the current route
- Sends a 400 immediately
- Runs the following normal middleware with the error attached
= Ordinary layers are bypassed.

? Why should 500 responses hide the error message?
+ Internal details can reveal secrets or structure to callers
- Clients cannot parse strings
- HTTP forbids bodies on 500
- It makes logging unnecessary
= Log the detail on the server and return a generic text.

@@ 3 Python FastAPI services
== why
A backend made of several services lives or dies at the boundaries between them. A Python service is often the one that calls others: it receives a request, fetches data from two dependencies and combines the answers. The framework handles the incoming side well. The outgoing side is where outages spread.

If one dependency becomes slow and you wait without limit, your service becomes slow, then your callers do. This lesson treats a FastAPI application as one node in that graph: how to structure it so business rules do not depend on the web layer, and how to call other services defensively.

== inside
Separate three layers. **Routes** translate HTTP into function calls and results back into status codes. A **service layer** holds the rules and knows nothing about HTTP. **Adapters** talk to databases and other APIs behind a small interface. The rules can then be tested with fake adapters and reused by a queue worker.

For outbound calls, four controls matter. A **timeout** bounds each wait. A **retry** with growing delays handles brief faults, but only for idempotent operations, and only a few times, since retries multiply across layers: three attempts at each of three levels can mean 27 calls at the bottom. A **circuit breaker** stops calling a dependency that keeps failing and tries again after a pause. A **fallback** decides what to return when the call cannot succeed: a cached value, a partial result or a clear 503.

Domain errors should be your own exception types, mapped to status codes in one place.

| Failure | Reasonable response |
|---|---|
| dependency times out | 504, or degrade the result |
| dependency returns 500 | retry if idempotent, then 502 or fallback |
| dependency returns 404 | translate into your domain meaning |
| circuit open | fail at once with 503 |
| your own bug | 500 and an alert |

> **Warning:** HTTPX applies a default timeout of five seconds, while some other clients wait indefinitely. State the limit explicitly and choose it from what your own caller will tolerate.

== diagram
type: layers
title: Inside one service
- Route: parses the request and chooses the status code.
- Service: applies business rules using plain objects.
- Port: an interface naming what the rules need.
- Adapter: implements it over HTTP or SQL with timeouts.
- Dependency: another service that may be slow or down.

== examples
### Retry, then translate the failure
A mock transport plays a dependency that fails twice, so no network is needed.

```python
import httpx

calls = []

def handler(request):
    calls.append(request.url.path)
    if len(calls) < 3:
        return httpx.Response(503)
    return httpx.Response(200, json={"rate": 11.2})

client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://rates", timeout=2.0)

def get_rate(code, attempts=3):
    for attempt in range(1, attempts + 1):
        response = client.get(f"/rates/{code}")
        if response.status_code < 500:
            response.raise_for_status()
            return response.json()["rate"]
        print("attempt", attempt, "got", response.status_code)
    raise RuntimeError("rates unavailable")

print(get_rate("NOK"))
print(len(calls), calls[0])
```

```output
attempt 1 got 503
attempt 2 got 503
11.2
3 /rates/NOK
```

A production version waits between attempts with a random component so that many clients do not retry in step.

### A circuit breaker protecting a route
After two failures the dependency is no longer called.

```python
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

class Breaker:
    def __init__(self, limit):
        self.limit, self.failures, self.calls = limit, 0, 0

    def fetch(self):
        if self.failures >= self.limit:
            raise HTTPException(503, "circuit open")
        self.calls += 1
        try:
            raise TimeoutError
        except TimeoutError:
            self.failures += 1
            raise HTTPException(504, "upstream timeout")

breaker = Breaker(limit=2)
app = FastAPI()

@app.get("/quote")
def quote(b: Breaker = Depends(lambda: breaker)):
    return b.fetch()

client = TestClient(app)
for _ in range(4):
    r = client.get("/quote")
    print(r.status_code, r.json()["detail"])
print("upstream calls:", breaker.calls)
```

```output
504 upstream timeout
504 upstream timeout
503 circuit open
503 circuit open
upstream calls: 2
```

This minimal breaker never closes again; a real one allows a trial request after a cooling period.

== fail
**1. httpx.ReadTimeout on calls that used to succeed**

Cause: The dependency has become slower than your limit, often under load.

Fix: Check its latency before raising the limit, catch `httpx.TimeoutException` and return a deliberate status.

**2. httpx.ConnectError: [Errno 111] Connection refused**

Cause: Nothing listens at that address. In containers, `localhost` refers to the calling container itself.

Fix: Use the dependency's service name and port, taken from configuration.

**3. A brief fault downstream turns into a long outage**

Cause: Every layer retries immediately, multiplying traffic on a struggling service.

Fix: Retry in one layer only, with backoff and jitter, and cap the total time.

**4. Sockets pile up and latency climbs**

Cause: A new HTTP client is created for every request, so connections are never reused.

Fix: Create one client at startup, inject it and close it at shutdown.

== practice
Build a price service that calls a fake currency service through an adapter class. Give it a timeout, two retries for GET and a cached fallback. Test with a mock transport that hangs, errors and recovers. It works when the rules have tests that import no web framework, a dead dependency yields an answer marked as stale, and total waiting never exceeds your stated budget.

== real
Mature services propagate a deadline, so each hop knows how much time remains rather than applying its own full timeout. Resilience is often provided partly by a service mesh, but the application still has to decide what a partial answer means to the user. Teams define the contract with each dependency, watch its error rate and latency on their own dashboards, and rehearse failures by injecting delay in a test environment.

== quiz
? Why should the business layer not import the web framework?
+ The rules can then be tested and reused outside HTTP
- Python forbids circular thinking between layers
- It makes the database faster
- FastAPI cannot call other modules
= Workers and scripts can call the same functions.

? Three layers each try a failing call three times. How many calls can reach the bottom?
+ 27
- 9
- 3
- 6
= Attempts multiply at each level.

? Which request is safe to retry automatically?
+ A GET for a product
- A POST that sends money with no idempotency key
- Any request that returned 400
- A request the client cancelled on purpose
= Reads have no side effect to duplicate.

? What does an open circuit breaker do?
+ Fails immediately without calling the dependency
- Retries faster
- Sends traffic to the client
- Restarts the dependency
= It protects both sides while the fault lasts.

? Why add randomness to retry delays?
+ So that many clients do not hit the service at the same instant again
- To make tests nondeterministic
- Because timeouts require it
- To skip authentication
= Synchronised retries form waves of load.

@@ 4 Django ORM and admin
== why
In a system with several services, one of them usually owns the core records: customers, orders, inventory. Django is a common choice for that role because it gives a data model, migrations and a staff interface together, so support and operations staff can work on data from the first week.

The architectural questions go beyond syntax. Where do invariants live so that no path can break them? How do two concurrent requests avoid corrupting a balance? How do other services learn that something changed, without reading your tables? What may an operator do through the back office that the API forbids?

== inside
The ORM implements the **active record** pattern: an object represents a row and knows how to save itself. That is convenient, and it tempts you to put rules where only some writers pass. Bulk `update()`, a second service or a manual query all skip Python methods. Rules that must always hold belong in **database constraints**: unique, check and foreign key.

Concurrency needs care. Reading a value, changing it in Python and saving it is a race: two requests read 10, both write 9, one sale is lost. Either let the database do the arithmetic with an `F()` expression inside a conditional update, or lock the row with `select_for_update()` inside `transaction.atomic()`.

Other services should not query your database, or every column becomes a public contract. Publish events instead. Writing the event to an **outbox** table in the same transaction as the change guarantees that both happen or neither does; a relay sends it afterwards.

The admin writes directly through the models. It does not run your API's serializers, so put shared rules in a service function both call.

| Rule must hold for | Put it in |
|---|---|
| every writer, including scripts | a database constraint |
| every Django code path that uses it | a service function |
| one input channel | form or serializer validation |
| concurrent writers | conditional update or row lock |

> **Note:** `full_clean()` is not called by `save()`. Model validators run for forms and the admin, not for a plain `objects.create()`.

== diagram
type: flow
title: Changing owned data and telling others
- Request: asks to reserve stock.
- Transaction: opens around the whole change.
- Conditional update: succeeds only if enough stock remains.
- Outbox row: records the event in the same transaction.
- Commit: both become visible together.
- Relay: reads the outbox and publishes to other services.

== examples
### The lost update and its fix
Two stale objects stand in for two concurrent requests.

```python
import django
from django.conf import settings
settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
django.setup()
from django.db import connection, models
from django.db.models import F

class Stock(models.Model):
    units = models.IntegerField()
    class Meta:
        app_label = "inventory"

with connection.schema_editor() as editor:
    editor.create_model(Stock)

pk = Stock.objects.create(units=10).pk
a, b = Stock.objects.get(pk=pk), Stock.objects.get(pk=pk)
for request in (a, b):
    request.units -= 1
    request.save()
print("read then save:", Stock.objects.get(pk=pk).units)

def reserve(pk, n):
    return Stock.objects.filter(pk=pk, units__gte=n).update(units=F("units") - n) == 1

Stock.objects.filter(pk=pk).update(units=10)
print(reserve(pk, 1), reserve(pk, 1), reserve(pk, 20))
print("conditional update:", Stock.objects.get(pk=pk).units)
```

```output
read then save: 9
True True False
conditional update: 8
```

### Constraint and outbox in one transaction
The check constraint vetoes the second change, and its event disappears with it.

```python
import django
from django.conf import settings
settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
django.setup()
from django.db import IntegrityError, connection, models, transaction

class Account(models.Model):
    balance = models.IntegerField()
    class Meta:
        app_label = "bank"
        constraints = [models.CheckConstraint(condition=models.Q(balance__gte=0), name="no_overdraft")]

class Outbox(models.Model):
    event = models.CharField(max_length=100)
    class Meta:
        app_label = "bank"

with connection.schema_editor() as editor:
    editor.create_model(Account)
    editor.create_model(Outbox)
acct = Account.objects.create(balance=50)

def withdraw(amount):
    try:
        with transaction.atomic():
            Outbox.objects.create(event=f"withdrew {amount}")
            acct_row = Account.objects.get(pk=acct.pk)
            acct_row.balance -= amount
            acct_row.save()
        return "ok"
    except IntegrityError:
        return "refused"

print(withdraw(30), withdraw(30))
print(Account.objects.get(pk=acct.pk).balance)
print([o.event for o in Outbox.objects.all()])
```

```output
ok refused
20
['withdrew 30']
```

The constraint stops an overdraft, but the read-then-save here would still need a lock or `F()` under real concurrency.

== fail
**1. django.db.utils.IntegrityError: CHECK constraint failed: no_overdraft**

Cause: A write violates a database rule. This is SQLite's wording; PostgreSQL reports that the new row violates the check constraint.

Fix: Keep the constraint, catch the error outside the `atomic` block and answer with a 409.

**2. django.db.transaction.TransactionManagementError: select_for_update cannot be used outside of a transaction.**

Cause: A locking query was evaluated in autocommit mode, where the lock would be released at once.

Fix: Wrap the read and the write in `with transaction.atomic():`.

**3. An error occurred in the current transaction. You can't execute queries until the end of the 'atomic' block.**

Cause: An `IntegrityError` was caught inside the atomic block and queries continued on a broken transaction.

Fix: Put the `try` around the `atomic` block, or nest a second block around the risky statement.

**4. An operator edits an order in the admin and no other system hears of it**

Cause: The event is published by the API view, which the admin never calls.

Fix: Move change and event into a service function and have `ModelAdmin.save_model` use it.

== practice
Model seats for an event with a unique constraint on seat and event, and a booking function that writes an outbox row. Call it twice for one seat. You are done when the second booking returns a conflict, the outbox holds exactly one event, the same outcome occurs through the admin, and a relay script can mark events as sent without sending one it already marked.

== real
The back office is treated as production software: access through single sign-on, read-only fields for money and identifiers, custom actions that call service functions, and an audit trail of who changed what. Outbox relays deliver at least once, so consumers record processed event ids. Reporting load is moved to a replica, and teams that need another service to read this data give it an API or a published event stream, not database credentials.

== quiz
? Which protects a rule against a script that bypasses your Django models?
+ A database constraint
- A serializer validator
- A `clean()` method
- A required field in an admin form
= Only the database sees every writer.

? Two requests read stock 5 and each save 4. What went wrong?
+ A read-modify-write race lost one update
- The ORM cached the database
- Transactions were too long
- The column type was wrong
= Compute in the database or lock the row.

? What does the outbox pattern guarantee?
+ The data change and the record of its event commit together
- Events are delivered exactly once
- Consumers never fail
- No relay process is needed
= Publishing happens later and may repeat.

? Why should other services not read your tables directly?
+ Your schema would become a contract you cannot change freely
- Databases allow only one client
- The ORM encrypts rows
- Migrations would stop working entirely
= An API or event hides internal structure.

? Does `Model.objects.create()` run field validators?
+ No, only explicit validation such as `full_clean()` or a form does
- Yes, always
- Only when DEBUG is true
- Only for integer fields
= `save` writes without calling validation.

@@ 5 Authentication and JWT
== why
In a single application, a session in the database is enough to remember who someone is. With many services, asking a central store on every hop adds a dependency to every request. A **JSON Web Token** carries signed claims that each service can check on its own.

That independence is also the cost. A token that verifies locally cannot easily be withdrawn before it expires. Choosing between sessions and tokens is choosing between instant revocation and independent verification, and many systems combine them: short-lived tokens for calls, long-lived revocable sessions for getting new ones.

== inside
A token is `header.payload.signature`, each part base64url encoded. The header names the algorithm and often a key id, `kid`. The payload holds claims: `sub` (subject), `iss` (issuer), `aud` (intended recipient), `exp` (expiry) and whatever you add.

With **HS256** one shared secret both signs and verifies, so every verifier could also forge. With **RS256** or **ES256** the issuer signs with a private key and services verify with the public one, fetched from the issuer's key set and selected by `kid`. That is the right shape for many services.

A verifier must check the signature with an algorithm it chose in advance, then expiry, issuer and audience. Audience stops a token issued for one service being replayed against another.

For longer logins, issue a **refresh token**: a random value stored server side, exchanged for a new access token. Rotate it on each use. If an already used one appears again, someone has a copy, so revoke the whole family.

| Approach | Revocation | Verification cost |
|---|---|---|
| server session | immediate | a lookup per request |
| short access token | at expiry | local signature check |
| token plus deny list | immediate | lookup again |
| rotating refresh token | at next refresh | only when refreshing |

> **Warning:** The payload is encoded, not encrypted. Never put passwords, keys or private data in it.

== diagram
type: flow
title: Issuing, using and renewing tokens
- Login: credentials are checked once by the issuer.
- Issue: a short access token and a stored refresh token are returned.
- Call: services verify the access token with the issuer's public key.
- Expiry: the client presents the refresh token.
- Rotate: the old one is retired and a new pair issued.
- Reuse: a retired token appearing again revokes the family.

== examples
### Anyone can read the claims
Decoding the middle part needs no key, and editing it breaks the signature.

```python
import base64
import json
import jwt

KEY = "shared-secret-for-the-lesson-0123456789"
token = jwt.encode({"sub": "u7", "role": "viewer"}, KEY, algorithm="HS256")

def part(segment):
    return json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))

header, payload, signature = token.split(".")
print(part(header)["alg"], part(payload))

forged_body = base64.urlsafe_b64encode(json.dumps({"sub": "u7", "role": "admin"}).encode()).rstrip(b"=").decode()
try:
    jwt.decode(f"{header}.{forged_body}.{signature}", KEY, algorithms=["HS256"])
except jwt.InvalidSignatureError as exc:
    print(exc)
```

```output
HS256 {'sub': 'u7', 'role': 'viewer'}
Signature verification failed
```

### Refresh rotation with reuse detection
A stolen token that was already exchanged takes the whole login down.

```python
current = {}
family_of = {}
counter = 0

def issue(family):
    global counter
    counter += 1
    token = f"r{counter}"
    family_of[token] = family
    current[family] = token
    return token

def refresh(token):
    family = family_of.get(token)
    if family is None or family not in current:
        return "rejected"
    if current[family] != token:
        del current[family]
        return "reuse detected, family revoked"
    return issue(family)

first = issue("laptop")
second = refresh(first)
print(second)
print(refresh(first))
print(refresh(second))
```

```output
r2
reuse detected, family revoked
rejected
```

Real tokens are long random strings stored as hashes; counters are used here so the output is stable.

== fail
**1. jwt.exceptions.InvalidAudienceError: Audience doesn't match**

Cause: The token was issued for a different service, or the verifier expects another value.

Fix: Request a token for the correct audience. Do not turn the check off.

**2. jwt.exceptions.DecodeError: Not enough segments**

Cause: The string passed in is not a token, commonly the whole `Bearer ...` header value or an opaque session id.

Fix: Split off the scheme first and confirm what the issuer returns.

**3. Every service fails to verify right after a key rotation**

Cause: Verifiers cached the old key set and the new `kid` is unknown.

Fix: Publish the new key before signing with it, refetch on an unknown `kid` and keep the old key until its tokens expire.

**4. A dismissed employee still has access for hours**

Cause: Access tokens are long lived and nothing checks revocation.

Fix: Shorten their life, revoke refresh tokens at once, and add a deny list for high-risk operations.

== practice
Write an issuer with RS256 or ES256 keys (this needs the `cryptography` package) and two services with different audiences. Implement refresh with rotation in a database table. It is correct when a token for service A is refused by B, neither service holds the private key, replaying an old refresh token logs the user out, and rotating the signing key causes no failed requests.

== real
Few teams write an issuer; they run or buy an identity provider speaking OpenID Connect and configure services with its issuer address and audience. Gateways may validate tokens early, and services verify again and then apply their own authorization, since a valid identity says nothing about which invoice it may read. Service-to-service calls use their own credentials or mutual TLS rather than forwarding a user's token everywhere.

== quiz
? Why does RS256 suit many services better than a shared HS256 secret?
+ Verifiers hold only the public key and so cannot create tokens
- It makes tokens shorter
- It encrypts the payload
- It removes the need for expiry
= Signing ability stays with the issuer.

? What problem does the audience claim solve?
+ A token meant for one service being accepted by another
- Clock differences
- Payload secrecy
- Password strength
= Each verifier accepts only tokens addressed to it.

? A refresh token that was already exchanged is presented again. What should happen?
+ Revoke the family, since two parties hold it
- Issue another pair
- Ignore it silently and keep the family
- Extend the access token
= Reuse is evidence of theft or a serious client fault.

? What is the price of verifying tokens locally?
+ A token stays valid until expiry unless extra checks are added
- Each request needs the password
- Services cannot run in parallel
- Signatures cannot be checked
= No central lookup means no instant withdrawal.

? Where may a user's home address safely go?
+ Not in the token payload, fetch it from the owning service
- In the payload, since it is base64
- In the header
- In the signature
= Encoded claims are readable by anyone holding the token.

@@ 6 Database integration patterns
== why
Application code and databases fail in ways neither does alone. A service opens too many connections, holds a transaction while calling a payment provider, or writes to the database and then crashes before publishing the message that should have followed.

These problems recur in every language, and so do the answers: connection pooling, short transactions, optimistic concurrency, safe schema evolution and idempotent consumers. Learning them as patterns lets you recognise them behind any ORM.

== inside
A connection is costly: a TCP handshake, authentication and, in PostgreSQL, a server process. A **pool** keeps a fixed number open and lends them out. When all are busy, callers wait, then fail. The right size is usually small; the database has limited CPU and disk, and more concurrent queries than it can run merely queue inside it.

A **transaction** groups statements atomically. Its isolation level decides what concurrent transactions see; PostgreSQL defaults to read committed, where two reads in one transaction can return different data.

**Optimistic locking** assumes conflicts are rare: each row has a version, and an update names the version it read. Zero rows affected means someone else was first. **Pessimistic locking** takes the row lock up front with `SELECT ... FOR UPDATE`, better when conflicts are frequent.

Schema changes follow **expand and contract**: add the new structure, write both, backfill, move reads, then remove the old.

| Pattern | Solves | Cost |
|---|---|---|
| pool | connection setup and limits | callers may wait |
| version column | lost updates | retry on conflict |
| row lock | heavy contention | blocking, deadlock risk |
| outbox | write and publish together | a relay to run |
| read replica | read load | stale reads |

> **Warning:** Never hold a transaction open across a network call to another system. Locks and a connection are held for as long as that system takes to answer.

== diagram
type: flow
title: Optimistic concurrency between two writers
- Read: both writers load the row at version 3.
- First write: updates where version is 3 and sets 4.
- Second write: tries the same condition.
- Zero rows: the database reports that nothing matched.
- Resolve: reload, reapply or report a conflict.

== examples
### A version column in plain SQL
The second update changes nothing because the version has moved.

```sql
CREATE TABLE doc (id INTEGER PRIMARY KEY, body TEXT, version INTEGER NOT NULL);
INSERT INTO doc VALUES (1, 'draft', 3);

UPDATE doc SET body = 'edit by ana', version = version + 1 WHERE id = 1 AND version = 3;
SELECT changes();
UPDATE doc SET body = 'edit by ben', version = version + 1 WHERE id = 1 AND version = 3;
SELECT changes();
SELECT body, version FROM doc;
```

```output
1
0
edit by ana|4
```

### A pool running out
With one connection and no overflow, a second borrower waits and then fails.

```python
from sqlalchemy import create_engine, text
from sqlalchemy.exc import TimeoutError
from sqlalchemy.pool import QueuePool

engine = create_engine("sqlite://", poolclass=QueuePool, pool_size=1,
                       max_overflow=0, pool_timeout=0.1)

first = engine.connect()
print(first.execute(text("SELECT 1")).scalar())
try:
    engine.connect()
except TimeoutError:
    print("pool exhausted")
first.close()
with engine.connect() as second:
    print(second.execute(text("SELECT 2")).scalar())
```

```output
1
pool exhausted
2
```

== fail
**1. ERROR: deadlock detected**

Cause: Two transactions each hold a lock the other needs, typically by updating the same rows in opposite order.

Fix: Lock rows in a consistent order, such as ascending id, keep transactions short and retry the one the database aborted.

**2. ERROR: could not serialize access due to concurrent update**

Cause: Under repeatable read or serializable isolation, PostgreSQL aborted a transaction that would conflict.

Fix: Retry the whole transaction from the start, a documented requirement of those levels.

**3. FATAL: remaining connection slots are reserved**

Cause: The combined pools of all instances exceed the server limit.

Fix: Budget connections across instances, shrink pools or place a pooler in front.

**4. A user saves a change and the next page shows the old value**

Cause: The read went to a replica that has not yet received the write.

Fix: Read your own writes from the primary for a short period, or for that request path.

== practice
Create an `inventory` table with a version column and write an update function that retries on conflict. Run twenty concurrent decrements from threads against PostgreSQL. It passes when the final quantity is exactly twenty lower, conflicts are counted and logged, no retry loop is unbounded, and a version of the code without the condition visibly loses updates.

== real
Operations teams monitor pool wait time, transaction duration and replication lag, and set `statement_timeout` so a runaway query cannot occupy a connection for ever. Migrations are reviewed for locking behaviour and rehearsed on a copy of realistic size. Backups are considered working only after a restore has been tested, and each service owns its schema so that changes need no cross-team lockstep release.

== quiz
? An optimistic update affects zero rows. What does that mean?
+ The row changed since it was read, or no longer exists
- The database is down
- The update succeeded with identical data
- The pool is full
= The condition on version no longer matched.

? Why is a very large pool often harmful?
+ The database can only execute so many queries at once and the rest contend
- Pools cannot exceed ten
- It disables transactions
- Each connection duplicates the data
= Extra concurrency adds overhead without throughput.

? What should you do after PostgreSQL reports a serialization failure?
+ Retry the entire transaction
- Retry only the last statement
- Ignore it, the data was saved
- Lower the pool size to zero
= The transaction was aborted as a whole.

? Which is the riskiest thing to do inside a transaction?
+ Call an external payment API
- Run two inserts
- Read by primary key
- Update one row
= Locks stay held while waiting on another system.

? Where does expand and contract remove the old column?
+ Last, after no running code reads or writes it
- First, to force migration
- At the same moment the new one is added
- Never, columns cannot be dropped
= Earlier removal would break code still in service.

@@ 7 Caching and message queues
== why
Two tools relieve a busy backend. A **cache** answers repeated questions without recomputing them. A **message queue** accepts work now and performs it later, so a spike is absorbed and a slow or broken consumer does not stop the producer.

Both trade consistency for resilience. Cached data can be stale. Queued work has not happened yet. A design is only finished when you can say how stale is acceptable and what happens to a message that keeps failing.

== inside
The usual pattern is **cache-aside**: read the cache; on a miss, read the source, store the value with a time to live, return it. On writes, delete the key. Deleting is safer than updating, since two concurrent writers can otherwise leave the older value behind.

When a popular key expires, many requests miss together and all hit the database. Guard against this **stampede** with a short lock, and spread expiry times with a little randomness.

A queue gives each message to one consumer in a group; publish/subscribe copies it to every subscriber. Delivery is normally **at least once**: the broker keeps a message until it is acknowledged, so a consumer that crashes after working but before acknowledging receives it again. Consumers therefore deduplicate by message id. A message that always fails is moved to a **dead letter queue** after a number of attempts so it cannot block the rest.

Redis Streams show the whole model: `XADD` appends, `XREADGROUP` delivers and records the entry as pending, `XACK` removes it from the pending list.

| Choice | Behaviour | Good for |
|---|---|---|
| list with blocking pop | removed on read | work you can afford to lose |
| stream with consumer group | pending until acknowledged | jobs that must complete |
| pub/sub | no storage | live notifications |
| dead letter queue | parks failures | later inspection |

> **Note:** Redis pub/sub does not keep messages. A subscriber that is offline when something is published never receives it.

== diagram
type: flow
title: A job with acknowledgement
- Produce: the message is appended with an id.
- Deliver: one consumer in the group receives it as pending.
- Process: the consumer does the work, skipping known ids.
- Acknowledge: success removes it from the pending list.
- Recover: unacknowledged entries are claimed by another consumer.
- Dead letter: repeated failure parks the message for a person.

== examples
### Cache-aside and invalidation
The source is consulted only after a miss or a write.

```python
import redis

r = redis.Redis(decode_responses=True)
r.flushdb()
database = {"p1": "100"}

def get_price(pid):
    cached = r.get(f"price:{pid}")
    if cached is not None:
        return cached, "hit"
    value = database[pid]
    r.set(f"price:{pid}", value, ex=60)
    return value, "miss"

def set_price(pid, value):
    database[pid] = value
    r.delete(f"price:{pid}")

print(get_price("p1"))
print(get_price("p1"))
set_price("p1", "120")
print(get_price("p1"))
print(r.ttl("price:p1") > 0)
```

```output
('100', 'miss')
('100', 'hit')
('120', 'miss')
True
```

### A consumer that dies before acknowledging
The entry stays pending and a second worker claims it.

```redis
FLUSHALL
XGROUP CREATE orders billing $ MKSTREAM
XADD orders 1-1 order 42
XREADGROUP GROUP billing worker-a COUNT 1 STREAMS orders >
XPENDING orders billing
XCLAIM orders billing worker-b 0 1-1
XACK orders billing 1-1
XPENDING orders billing
```

```output
OK
OK
"1-1"
1) 1) "orders"
   2) 1) 1) "1-1"
         2) 1) "order"
            2) "42"
1) (integer) 1
2) "1-1"
3) "1-1"
4) 1) 1) "worker-a"
      2) "1"
1) 1) "1-1"
   2) 1) "order"
      2) "42"
(integer) 1
1) (integer) 0
2) (nil)
3) (nil)
4) (nil)
```

== fail
**1. NOGROUP No such key 'orders' or consumer group 'billing' in XREADGROUP with GROUP option**

Cause: The group was never created, or the stream was deleted or lost on restart.

Fix: Run `XGROUP CREATE ... MKSTREAM` at startup and tolerate the `BUSYGROUP` error if it exists.

**2. WRONGTYPE Operation against a key holding the wrong kind of value**

Cause: One key name is used for two data structures, such as a string cache and a list queue.

Fix: Namespace keys by purpose, for example `cache:` and `queue:`.

**3. The database collapses each time a popular key expires**

Cause: Hundreds of requests miss simultaneously and recompute the same value.

Fix: Take a lock with `SET key value NX EX seconds`, recompute in one place and serve the previous value meanwhile.

**4. A queue stops progressing although workers are running**

Cause: A malformed message fails and is redelivered for ever ahead of the others.

Fix: Count attempts and move it to a dead letter queue with the error recorded.

== practice
Build a producer and consumer on a Redis stream that stores processed ids in a set. Kill the consumer between doing the work and acknowledging. Success means the restarted system completes every job, the interrupted one takes effect only once, a deliberately broken message lands in a dead letter stream after three tries and the rest keep flowing.

== real
Teams watch hit rate, evictions and memory on caches, and backlog, consumer lag and dead letter count on queues. A cache is configured with a memory limit and an eviction policy, and the system is expected to survive its loss, only slower. Brokers holding important jobs need persistence and replication, or a different product such as RabbitMQ or Kafka chosen for its durability and ordering guarantees. Someone owns the dead letter queue and has a way to replay it.

== quiz
? Why delete a cached key after a write rather than overwrite it?
+ Concurrent writers could otherwise leave an older value cached
- Redis cannot overwrite keys
- Deleting refills it instantly
- It avoids touching the database
= The next read loads whatever the source currently holds.

? What does at-least-once delivery require of a consumer?
+ Handling the same message twice without a double effect
- Acknowledging before processing
- Running as a single thread
- Never crashing
= Redelivery is normal after failures.

? A subscriber was offline during a Redis pub/sub publish. What does it get later?
+ Nothing
- The message on reconnect
- Only the last message
- All messages from a dead letter queue
= Pub/sub has no retention.

? What is a dead letter queue for?
+ Setting aside messages that keep failing so others continue
- Storing successful messages for audit
- Speeding up producers
- Replacing acknowledgements
= It isolates poison messages for inspection.

? After `XREADGROUP` and before `XACK`, where is the entry?
+ In the group's pending list, assigned to that consumer
- Deleted from the stream
- Back at the end of the stream
- Only in the consumer's memory
= It can be inspected and claimed by others.

@@ 8 Observability and tracing
== why
When a request crosses five services and fails, the question is where. Logging into each machine and reading files does not scale. **Observability** means a system emits enough about itself that you can answer new questions without deploying new code.

Three signals do most of the work. **Logs** describe individual events. **Metrics** are numbers over time, cheap to keep and good for alerts. **Traces** follow one request through every service and show where its time went.

== inside
A trace has an id shared by everything that happens for one request. Each unit of work is a **span** with its own id, a parent span id, a name, start and end times and attributes. The spans form a tree.

The context crosses service boundaries in headers. The W3C standard header is `traceparent`, written `version-traceid-parentid-flags`: two hex digits, thirty two, sixteen and two. A service reads it, creates a child span with the same trace id and sends its own span id onward. OpenTelemetry libraries do this for common frameworks.

Metrics come mainly as counters (only go up), gauges (go up and down) and histograms (counts in buckets, from which percentiles are estimated). Each distinct combination of label values is a separate time series, so a label such as user id creates millions of series and can overwhelm the store.

Tracing every request is often too expensive, so systems **sample**, deciding at the start or after seeing the whole trace.

| Signal | Answers | Weakness |
|---|---|---|
| metric | is something wrong, how much | no individual detail |
| trace | where in the call path | usually sampled |
| log | what exactly happened | large volume |

> **Warning:** Averages hide pain. If 99 requests take 10 ms and one takes 5 s, the mean is about 60 ms and describes nobody. Watch the 95th and 99th percentiles.

== diagram
type: flow
title: Trace context across services
- Edge: creates a trace id and the root span.
- Header: traceparent carries trace id and current span id.
- Service: opens a child span under that parent.
- Next hop: the new span id is sent downstream.
- Collector: gathers spans and rebuilds the tree.

== examples
### Propagating traceparent
Span ids are fixed here so the output is repeatable; real ones are random.

```python
def parse(header):
    version, trace_id, parent_id, flags = header.split("-")
    assert (len(trace_id), len(parent_id)) == (32, 16)
    return trace_id, parent_id

def handle(service, header, span_id, spans):
    trace_id, parent_id = parse(header)
    spans.append((service, span_id, parent_id))
    return f"00-{trace_id}-{span_id}-01"

spans = []
incoming = "00-" + "a" * 32 + "-" + "1" * 16 + "-01"
to_orders = handle("gateway", incoming, "2" * 16, spans)
to_stock = handle("orders", to_orders, "3" * 16, spans)
handle("stock", to_stock, "4" * 16, spans)

for name, span, parent in spans:
    print(name, span[:4], "parent", parent[:4])
print(parse(to_stock)[0] == "a" * 32)
```

```output
gateway 2222 parent 1111
orders 3333 parent 2222
stock 4444 parent 3333
True
```

### Percentiles and self time
The slow span is found by subtracting children from parents.

```python
latencies = [10] * 98 + [900, 2000]
ordered = sorted(latencies)
pick = lambda p: ordered[(len(ordered) * p + 99) // 100 - 1]
print("mean", sum(latencies) / len(latencies))
print("p50", pick(50), "p99", pick(99))

spans = {"request": (None, 900), "auth": ("request", 20), "query": ("request", 850), "render": ("request", 10)}
for name, (_, total) in spans.items():
    children = sum(ms for parent, ms in spans.values() if parent == name)
    print(name, total - children)
```

```output
mean 38.8
p50 10 p99 900
request 20
auth 20
query 850
render 10
```

The subtraction assumes children run one after another; overlapping children need their time ranges merged.

== fail
**1. Each service shows its own separate traces**

Cause: The context header is not forwarded, often because a custom HTTP client or queue message is not instrumented.

Fix: Inject `traceparent` into outgoing calls and message headers and extract it on receipt.

**2. The metrics database runs out of memory**

Cause: A label holds unbounded values such as user id, email or the raw URL with ids in it.

Fix: Label by route template and status class, and put identifiers in logs or span attributes.

**3. The failing request cannot be found in the tracing tool**

Cause: Head sampling discarded it before anyone knew it would fail.

Fix: Keep errors and slow traces with tail sampling in a collector, or raise the rate for that route.

**4. A token appears in the log search**

Cause: Whole headers or bodies are logged.

Fix: Log an allow list of fields, redact at the source and rotate the exposed credential.

== practice
Instrument two small services with OpenTelemetry and view a trace in a local backend such as Jaeger. Add artificial delay to one database call. You have succeeded when a single trace shows both services with correct parentage, the delayed span is obvious at a glance, every log line carries the trace id, and a dashboard shows request rate, errors and p95 per route.

== real
Teams agree on **service level objectives**, for instance that a stated share of requests succeed within a time limit, and alert when the remaining error budget is being consumed quickly, rather than on every CPU spike. Dashboards start with rate, errors and duration per service. Retention differs by signal: metrics for months, traces and detailed logs for days, because cost grows with volume. Every alert links to a runbook describing the first checks.

== quiz
? Which part of `traceparent` stays the same across all services?
+ The trace id
- The parent span id
- Nothing, the header is rebuilt entirely
- The span's start time
= Each hop replaces only the span id it passes on.

? Why is a user id a poor metric label?
+ Every value creates a new time series
- Labels must be numeric
- Metrics cannot be filtered
- It slows the network
= Cardinality grows without bound.

? Which signal is best for triggering an alert on rising failures?
+ A metric such as error rate
- A single debug log line
- One sampled trace
- A code comment
= Metrics are complete and cheap to evaluate over time.

? The mean latency is fine but users complain. What should you check?
+ High percentiles
- The number of log files
- The minimum latency
- The trace id length
= A slow minority disappears into an average.

? What can tail sampling do that head sampling cannot?
+ Keep traces chosen by their outcome, such as errors
- Create trace ids
- Remove the need for propagation
- Store every trace at no cost
= The decision is made after the spans are seen.

@@ 9 Load testing and scaling
== why
A service that is fast for one user can fail at a thousand. **Load testing** finds out before customers do: how many requests per second it sustains, what breaks first and how it behaves past the limit.

Scaling without measurement is guessing. Doubling application servers achieves nothing if the database is the constraint, and may make it worse by opening more connections.

== inside
Three quantities are tied together by **Little's law**: average requests in progress equals arrival rate multiplied by average time each spends in the system. At 200 requests per second and 0.25 s each, about 50 are in flight. If your workers allow only 40, a queue forms.

As utilisation approaches capacity, waiting time rises sharply rather than linearly. A system at 90 percent busy has far longer queues than one at 70, so headroom is not waste.

Test types differ in purpose. A **load** test holds the expected traffic. A **stress** test raises it until failure. A **soak** test runs for hours to expose leaks. A **spike** test jumps suddenly.

The generator matters. A **closed** model, a fixed number of virtual users who wait for each reply, slows down when the server does and hides trouble. An **open** model sends at a set arrival rate regardless, which is how the public behaves. Tools such as k6, Locust and wrk2 can be used, with different models.

| Symptom at the limit | Likely constraint |
|---|---|
| CPU pinned on app servers | computation, add instances |
| app idle, latency high | waiting on database or dependency |
| errors after a long run | leak of memory or connections |
| throughput flat as instances added | shared bottleneck |

> **Note:** Protect the service from overload as well as measuring it. Rejecting excess requests with 429 or 503 keeps the accepted ones fast; unlimited queues make all of them slow.

== diagram
type: flow
title: A measurement loop
- Target: state the traffic and latency goal.
- Generate: apply load at a controlled arrival rate.
- Observe: record percentiles, errors and resource use.
- Locate: find the resource that saturated first.
- Change: fix one thing only.
- Repeat: run the same test and compare.

== examples
### Watching a queue form
A small simulation with one worker that needs 100 ms per request.

```python
def simulate(arrival_gap_ms, service_ms=100, requests=50):
    free_at, waits = 0, []
    for i in range(requests):
        arrived = i * arrival_gap_ms
        start = max(arrived, free_at)
        free_at = start + service_ms
        waits.append(free_at - arrived)
    return waits[0], waits[-1]

for gap in (200, 100, 90, 50):
    first, last = simulate(gap)
    print(f"{1000 // gap:2d} req/s  first {first} ms  last {last} ms")

print("in flight at 200 req/s, 250 ms:", 200 * 0.25)
```

```output
 5 req/s  first 100 ms  last 100 ms
10 req/s  first 100 ms  last 100 ms
11 req/s  first 100 ms  last 590 ms
20 req/s  first 100 ms  last 2550 ms
in flight at 200 req/s, 250 ms: 50.0
```

Real arrivals are irregular, so queues appear before the nominal limit; this even spacing is the friendliest case.

### A token bucket rate limiter
Time is passed in explicitly, which makes the behaviour testable.

```python
class Bucket:
    def __init__(self, capacity, per_second):
        self.capacity, self.rate = capacity, per_second
        self.tokens, self.last = capacity, 0.0

    def allow(self, now):
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens >= 1:
            self.tokens -= 1
            return 200
        return 429

bucket = Bucket(capacity=3, per_second=1)
print([bucket.allow(0.0) for _ in range(5)])
print([bucket.allow(2.0) for _ in range(3)])
```

```output
[200, 200, 200, 429, 429]
[200, 200, 429]
```

== fail
**1. socket: too many open files**

Cause: The load generator or server reached the per-process file descriptor limit, since each connection uses one.

Fix: Raise the limit with `ulimit -n`, reuse connections and check for leaked ones.

**2. connect: cannot assign requested address**

Cause: The generator exhausted its local ports by opening a new connection for every request.

Fix: Enable keep-alive or spread the load over more generator machines.

**3. The test reports good latency while users saw timeouts**

Cause: A closed model slowed its own sending when the server stalled, so few slow samples were recorded.

Fix: Use an arrival-rate executor and include timed-out requests in the results.

**4. Results are excellent but production is slow**

Cause: The test hit one cached URL against a nearly empty database.

Fix: Use realistic data volumes, a varied mix of requests and the production topology.

== practice
Take an endpoint that runs a query and load test it at rising arrival rates until p95 exceeds 500 ms. Record throughput, latency and database CPU at each step. Add an index or cache and repeat identically. You are finished when you can name the first saturated resource, show the before and after curves and state the rate you would be willing to promise.

== real
Teams run a short load test in the pipeline to catch regressions and larger ones before major events, against an environment sized like production or a controlled slice of production itself. Autoscaling is configured with a minimum that survives a sudden spike, since new instances take time to start. Capacity plans keep headroom for the loss of a zone, and load shedding prioritises important operations such as checkout over recommendations.

== quiz
? A service handles 100 requests per second with 0.5 s each. How many are in flight on average?
+ 50
- 200
- 100
- 0.005
= Little's law multiplies rate by time.

? Why can a closed-model test understate latency problems?
+ Waiting users send less, easing the load exactly when the server struggles
- It cannot measure time
- It only sends GET requests
- It runs on one thread always
= Public arrivals do not pause for your server.

? Adding application instances leaves throughput unchanged. What does this suggest?
+ A shared component is the bottleneck
- The load balancer is too fast
- The instances need smaller CPUs
- The test is too long
= Capacity is limited elsewhere, often the database.

? What does a soak test reveal that a short test misses?
+ Gradual leaks of memory or connections
- Syntax errors
- The maximum instant spike
- Missing documentation
= Some faults need hours to accumulate.

? Why reject requests with 429 under overload?
+ So that accepted requests still finish in reasonable time
- To increase database load
- Because queues are free
- To disable retries everywhere
= Bounded admission prevents collapse for everyone.

@@ 10 Enterprise API governance
== why
In a large organisation, APIs outlive the teams that wrote them, and callers are often unknown to the owner. A renamed field that seemed harmless can stop another department's billing run.

**Governance** is the set of rules and checks that keep that from happening: how APIs are designed, what counts as a breaking change, how versions are retired, who owns each one and who may call it. Good governance is mostly automated; a committee that reviews every change by hand becomes the thing teams work around.

== inside
Start with a **catalogue**: every API, its owner, its specification, its consumers and its lifecycle state. You cannot retire what you cannot find.

**Compatibility** is judged from the caller's side and differs by direction. In requests, adding an optional field is safe; adding a required one or narrowing allowed values breaks callers. In responses, adding a field is usually safe if clients ignore unknown fields; removing or renaming one breaks them. New enum values in a response can break a client with an exhaustive switch.

**Versioning** is the exit route for unavoidable breaks: a new version runs beside the old while consumers move. Retirement is announced with the standard `Deprecation` and `Sunset` response headers (RFC 9745 and RFC 8594), which say when an API was deprecated and when it stops working, and backed by usage data showing who still calls.

Rules are enforced in the pipeline: a linter checks the specification against the style guide, and a diff tool rejects breaking changes.

| Change | Breaking |
|---|---|
| new optional request field | no |
| new required request field | yes |
| remove response field | yes |
| new endpoint | no |
| tighten a length limit on input | yes |
| change a field's type | yes |

> **Note:** Callers come to depend on behaviour you never promised, such as ordering or error wording. Document what is guaranteed, and test consumers' expectations with contract tests.

== diagram
type: flow
title: Life of an API version
- Design: the specification is reviewed before code.
- Publish: the catalogue records owner and consumers.
- Enforce: the pipeline blocks breaking changes.
- Deprecate: headers and notices announce the successor.
- Migrate: usage per consumer is tracked and chased.
- Retire: the old version is switched off on the announced date.

== examples
### Classifying a schema change
Request and response rules run in opposite directions.

```python
def breaking(old, new, direction):
    problems = []
    for name, (kind, required) in old.items():
        if name not in new:
            if direction == "response":
                problems.append(f"removed {name}")
        elif new[name][0] != kind:
            problems.append(f"type changed {name}")
    for name, (_, required) in new.items():
        was_required = old.get(name, ("", False))[1]
        if direction == "request" and required and not was_required:
            problems.append(f"newly required {name}")
    return problems

old = {"id": ("int", True), "total": ("int", True), "memo": ("str", False)}
new = {"id": ("str", True), "total": ("int", True), "currency": ("str", True)}

print("response:", breaking(old, new, "response"))
print("request:", breaking(old, new, "request"))
```

```output
response: ['type changed id', 'removed memo']
request: ['type changed id', 'newly required currency']
```

This is a teaching model: real tools also examine nested schemas, enums, constraints and optional response fields that stop being guaranteed.

### Announcing a sunset and counting stragglers
The old route keeps working while the headers warn and usage is recorded.

```python
from collections import Counter
from fastapi import FastAPI, Header, Response
from fastapi.testclient import TestClient

app = FastAPI()
usage = Counter()

@app.get("/v1/orders", deprecated=True)
def v1(response: Response, x_client: str = Header("unknown")):
    usage[x_client] += 1
    response.headers["Deprecation"] = "@1767225600"
    response.headers["Sunset"] = "Wed, 30 Jun 2027 00:00:00 GMT"
    response.headers["Link"] = '</v2/orders>; rel="successor-version"'
    return []

client = TestClient(app)
for name in ("billing", "reports", "billing"):
    r = client.get("/v1/orders", headers={"X-Client": name})
print(r.status_code, r.headers["sunset"])
print(r.headers["link"])
print(sorted(usage.items()))
```

```output
200 Wed, 30 Jun 2027 00:00:00 GMT
</v2/orders>; rel="successor-version"
[('billing', 2), ('reports', 1)]
```

A real platform identifies consumers from their credentials, not from a header they choose.

== fail
**1. 410 Gone reports from a consumer nobody knew about**

Cause: The version was removed on the announced date without checking traffic by caller.

Fix: Require authenticated client identity, review usage before retiring and contact remaining owners directly.

**2. A "non-breaking" release stops a partner's parser**

Cause: The client rejects unknown response fields or new enum values.

Fix: State in the contract that consumers must tolerate additions, and confirm it with contract tests.

**3. 429 Too Many Requests for a team that has always worked**

Cause: A new quota was applied without reviewing current volumes.

Fix: Measure first, set limits per consumer, send `Retry-After` and give notice.

**4. The specification says one thing and the service does another**

Cause: The document is maintained by hand and drifts.

Fix: Generate it from code or validate responses against it in tests, and fail the build on a difference.

== practice
Write a one-page API standard with five rules that a machine can check, then apply a specification linter to two existing services and add a breaking-change diff to their pipeline. It works when a pull request that removes a response field fails with a message naming the field, an exception requires a recorded approver, and each API in your catalogue names an owning team and its consumers.

== real
Platform groups supply templates, shared gateway policy and self-service registration so that following the rules is the easiest path. Security classification decides which APIs may leave the internal network and what must be logged for audit. Major versions are rare and expensive, so designs favour extension. Retirement often includes brief scheduled outages of the old version, announced ahead, to surface consumers who ignored every notice before the final date.

== quiz
? Which of these edits to a published contract would make a previously valid request fail?
+ Making an optional request field required
- Adding a new endpoint
- Adding an optional query parameter
- Adding a response field that clients may ignore
= Requests that were valid yesterday would fail.

? What does the `Sunset` header communicate?
+ When the resource is expected to stop working
- When the response should be cached until
- The server's time zone
- That the request failed
= It lets clients plan a migration.

? Why keep a list of consumers for each API?
+ Owners can tell who is affected before changing or retiring it
- HTTP requires it
- It removes the need for authentication
- It makes responses faster
= Unknown callers are the main retirement risk.

? Why can adding an enum value to a response be risky?
+ A client may treat the set as closed and fail on the new value
- Enums cannot be extended in JSON
- Servers reject their own output
- It changes the HTTP method
= Consumers must be written to handle unknown values.

? How is a style guide best enforced across many teams?
+ Automated checks on the specification in every pipeline
- A yearly manual audit only
- Asking each developer to memorise it
- Blocking all new APIs
= Fast, consistent feedback scales where manual review does not.
