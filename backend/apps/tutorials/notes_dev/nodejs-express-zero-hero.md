@@ 1 Event loop and modules
== why
This course builds a food-ordering service, and its speed depends on the event loop: the mechanism that runs your callbacks one at a time as timers fire and I/O completes. Knowing the order, and how modules load once and are cached, explains surprising output and shared state. A kitchen display, a payment callback and a customer refreshing their order all share that one thread.

```mermaid
flowchart LR
  s["run synchronous code"] --> m["microtasks"] --> t["timers"] --> p["poll I/O"] --> c["check: setImmediate"] --> t
```
== concepts
- **Phases** — The loop cycles through timers, I/O polling, `setImmediate` callbacks and close events.
- **Microtasks** — Promise callbacks run as soon as the current operation finishes, before the loop moves on.
- **nextTick queue** — `process.nextTick` callbacks in CommonJS code run before promise callbacks.
- **Module cache** — A module's body runs on first load; later imports get the same instance.
- **libuv thread pool** — Some work, including file system calls, runs on background threads.
== example
A CommonJS script records the order in which an order's callbacks run inside an I/O callback.

```js
// order.cjs
require('node:fs').readFile(__filename, () => {
  setTimeout(() => console.log('reminder timer'), 0);
  setImmediate(() => console.log('notify kitchen'));
  Promise.resolve().then(() => console.log('save audit'));
  process.nextTick(() => console.log('validate'));
  console.log('received');
});
```

```bash
$ node order.cjs
received
validate
save audit
notify kitchen
reminder timer
```

Synchronous code ran first, then the two queues, and after an I/O callback `setImmediate` always precedes a zero-delay timer.
== fail
**1. An order total is shared between customers.**

A variable declared at module level holds per-request data, and the cached module keeps it for everyone. Keep request state in local variables or on `req`.

**2. Timers fire late under load.**

A long synchronous loop keeps the loop from reaching the timers phase. Split the work into batches or give it to a worker thread.

**3. `ERR_REQUIRE_ASYNC_MODULE`.**

CommonJS code called `require` on an ES module that uses top-level await. Load it with `await import()` instead.
== real
Engineers watch event loop delay as a health signal: when it climbs, every endpoint slows together. Connection pools and clients are deliberately created once in a module and reused.
== quiz
? Inside an I/O callback, which runs first?
+ setImmediate
- setTimeout with 0 ms
- Whichever was written first
= The check phase comes right after polling.
? How many times does an imported module's body run in one process, normally?
+ Once
- Once per request
- Once per importing file
= The result is cached.
? Where do promise callbacks run?
+ In the microtask queue, before the next loop phase
- In the close phase
- On a new thread
= They run when the current operation completes.

@@ 2 Express routing
== why
Routing connects a method and path to the code that handles it. In an ordering service, routers let menu, order and admin endpoints live in separate files with their own prefixes. Express 5 also tightened path syntax, so patterns copied from older tutorials can fail at startup. Good routing also gives each team member a predictable place to add a new endpoint without touching unrelated code.
== concepts
- **Router** — A mountable group of routes, attached with `app.use(prefix, router)`.
- **Route parameter** — `:orderId` in a path appears as the string `req.params.orderId`.
- **Order matters** — The first matching route that responds wins.
- **app.route** — Chains several methods on one path.
- **Named wildcard** — Express 5 requires `/*splat`; optional parts use braces, as in `/report{.:format}`.
== example
Order routes are nested under a restaurant and need the parent's parameter.

```js
import express from 'express';
const app = express();
const orders = express.Router({ mergeParams: true });

orders.get('/:orderId', (req, res) => res.json(req.params));
app.use('/restaurants/:restaurantId/orders', orders);
app.listen(3000);
```

```bash
$ curl -s http://localhost:3000/restaurants/9/orders/314
{"restaurantId":"9","orderId":"314"}
```

`mergeParams` is what carries `restaurantId` into the child router, and both values are strings that still need conversion.
== fail
**1. Startup fails with `Missing parameter name`.**

A path uses a bare `*`, which Express 5 no longer accepts. Name it, `/*splat`, or `/{*splat}` if the root path must match too.

**2. `/orders/summary` returns "order not found".**

`/orders/:orderId` was registered first and captured the word `summary`. Declare the literal route before the parameter route.

**3. `Cannot POST /orders` with status 404.**

No route matches that method and full path, often a missing or doubled router prefix. Join the `app.use` prefix with the router path and compare it with the request.
== real
Services keep one router file per resource and mount a version prefix such as `/v1` in a single place. Reviewers check route order whenever a literal path is added beside a parameter.
== quiz
? Which option lets a child router read parent parameters?
+ mergeParams
- strict
- caseSensitive
= Without it they are not visible.
? What is the type of `req.params.orderId`?
+ String
- Number
- Object
= Parameters come from the URL text.
? How is a catch-all written in Express 5?
+ '/*splat'
- '/*'
- '/**'
= Wildcards must have names.

@@ 3 Middleware patterns
== why
Middleware are functions that run in sequence between the request arriving and the response leaving. Each can read or change the request, answer it, or pass it on. An ordering service uses them for cross-cutting jobs such as request ids, timing, parsing and permission checks, so handlers hold only business logic. Because they run for many routes, a small mistake in one has a wide effect on the whole service.
== concepts
- **next** — Calling `next()` moves to the following middleware; not calling it means you must respond.
- **Scope** — Middleware can be global, per router or listed on a single route.
- **Factory** — A function that returns middleware, so it can be configured.
- **res.locals** — A per-request place to pass values to later steps.
- **finish event** — `res.on('finish')` runs after the response has been handed off, useful for logging.
== example
A request logger and a configurable role check guard a refund route.

```js
const log = (req, res, next) => {
  res.on('finish', () => console.log(req.method, req.originalUrl, res.statusCode));
  next();
};
const requireRole = (role) => (req, res, next) =>
  req.get('x-role') === role ? next() : res.sendStatus(403);

app.use(log);
app.post('/orders/:id/refund', requireRole('manager'), (req, res) => res.sendStatus(202));
```

```bash
$ curl -s -X POST -H 'x-role: cook' http://localhost:3000/orders/5/refund
Forbidden
# server log
POST /orders/5/refund 403
```

The header stands in for real authentication in this demonstration. The logger still recorded the rejected request because it was registered first.
== fail
**1. Requests to one route hang.**

A middleware returns without calling `next` or responding. Cover every branch, including the early exits.

**2. The logger never prints for some endpoints.**

It was registered after those routes, which already ended the response. Register global middleware before the routes.

**3. After `app.use(requireRole)` every request hangs.**

The factory itself was mounted, so Express calls it with the request and it merely returns a function without calling `next`. Mount the result instead: `requireRole('manager')`.
== real
Teams publish their logging, correlation id and auth middleware as a shared internal package. The registration order in the app file is treated as behaviour and covered by tests.
== quiz
? What must a middleware do if it does not respond?
+ Call next()
- Return true
- Close the server
= Otherwise the request stalls.
? Why write middleware as a factory?
+ To configure it per use
- To make it run first
- To avoid parameters
= Each call produces a tailored function.
? When does the `finish` listener run?
+ After the response has been sent off
- Before routing
- When the server starts
= The final status code is known by then.

@@ 4 Error handling
== why
An error handler is middleware with four parameters that turns failures into consistent responses. It gives callers a predictable body and keeps stack traces and database details in the logs. In Express 5 rejected async handlers reach it without wrappers, which removes a whole class of hanging requests. Customers placing an order need to know whether to retry, change something or give up, and the status code is how you tell them.
== concepts
- **Signature** — `(err, req, res, next)`; Express recognises it by having four arguments.
- **next(err)** — Skips ordinary middleware and jumps to error handlers.
- **Operational errors** — Expected failures such as "item sold out" that deserve a specific status.
- **Programmer errors** — Bugs that should be logged and reported as a generic 500.
- **headersSent** — If a response already started, delegate with `next(err)`.
== example
A domain error carries its own status and the final handler hides everything else.

```js
class SoldOut extends Error { status = 409; expose = true; }

app.post('/orders', async (req, res) => { throw new SoldOut('pad thai is sold out'); });

app.use((err, req, res, next) => {
  if (res.headersSent) return next(err);
  console.error(err);
  res.status(err.status ?? 500).json({ error: err.expose ? err.message : 'internal error' });
});
```

```bash
$ curl -s -w ' %{http_code}\n' -X POST http://localhost:3000/orders
{"error":"pad thai is sold out"} 409
```

The thrown error travelled from the async handler to the last middleware, which chose both the status and what the caller may see.
== fail
**1. Errors return an HTML page instead of JSON.**

The handler has only three parameters, or was registered before the routes, so the built-in handler answers. Declare four parameters and add it last.

**2. An error thrown inside `setTimeout` crashes the service.**

It happens outside the promise chain Express watches. Use promise-based APIs that you await, or catch and call `next(err)`.

**3. Customers see SQL text in responses.**

The handler sends `err.message` for every error. Expose messages only for errors you created on purpose.
== real
Each 500 is logged with a request id that the response also returns, so a support agent can find the trace. Alerts count 5xx separately from expected 4xx outcomes.
== quiz
? How does Express identify an error handler?
+ By its four parameters
- By its name
- By being first
= Arity is the signal.
? What should the caller see for an unexpected bug?
+ A generic 500 message
- The stack trace
- A 200 with details
= Internal detail stays in logs.
? Which status suits an item that just sold out?
+ 409
- 500
- 301
= The request conflicts with current state.

@@ 5 Authentication JWT
== why
After a customer signs in, the service needs to recognise later requests without asking for the password again. A signed JWT can carry the user id and role, and one middleware verifies it. Passwords themselves are stored only as slow salted hashes. Tokens suit mobile clients well, but they need a clear plan for expiry, refresh and the loss of a phone.
== concepts
- **jwt.sign** — Creates a token from claims, a key and options such as `expiresIn`.
- **jwt.verify** — Checks signature and expiry and returns the claims, or throws.
- **Bearer header** — The token travels as `Authorization: Bearer <token>`.
- **Password hashing** — `bcrypt` or `scrypt` makes guessing stolen hashes expensive.
- **Ownership check** — A valid token proves identity, not permission to read a given order.
== example
The `jsonwebtoken` package issues a short token and rejects a changed one.

```js
// token.mjs
import jwt from 'jsonwebtoken';
const key = 'demo-only-secret-change-me-please-32';
const token = jwt.sign({ sub: 'cust-77' }, key, { algorithm: 'HS256', expiresIn: '15m' });

console.log(jwt.verify(token, key, { algorithms: ['HS256'] }).sub);
try { jwt.verify(token.slice(0, -4) + 'AAAA', key, { algorithms: ['HS256'] }); }
catch (e) { console.log(e.name, e.message); }
```

```bash
$ node token.mjs
cust-77
JsonWebTokenError invalid signature
```

Changing four characters of the signature is enough for verification to fail, so the claims cannot be trusted without this call.
== fail
**1. Customers can read each other's orders.**

The route trusts the order id in the URL after verifying the token. Query with both the order id and the `sub` claim.

**2. `TokenExpiredError: jwt expired` turns into a 500.**

The verification error is not mapped. Catch it in the auth middleware and reply `401` so the client can refresh.

**3. Sign-out does not sign out.**

The token remains valid until expiry. Keep lifetimes short and revoke the refresh token, or check a deny list for sensitive actions.
== real
Mobile ordering apps keep a short access token and a refresh token that the server can revoke. Signing keys come from a secrets store and are rotated on a schedule.
== quiz
? What does `jwt.decode` alone prove?
+ Nothing about authenticity
- The signature is valid
- The token is unexpired
= It only reads the contents.
? Where is a bearer token normally sent?
+ The Authorization header
- The URL path
- The Server header
= URLs are widely logged.
? How should passwords be stored?
+ As salted slow hashes
- Encrypted with the JWT key
- As plain text in a private table
= Hashing is one-way and costly to attack.

@@ 6 Database drivers
== why
A driver sends SQL from Node to the database and returns rows as objects. With PostgreSQL's `pg` package you use a pool, pass values as parameters and hold one client for a transaction. These details decide whether the ordering service stays correct when many customers order at once. An order that is half saved means a customer charged for food the kitchen never sees, so this layer deserves care.
== concepts
- **Pool** — Reuses a limited number of connections, ten by default in `pg`.
- **Placeholders** — `$1`, `$2` receive values from an array, never by string joining.
- **pool.query** — Runs a single statement on any free client.
- **Dedicated client** — `pool.connect()` is needed so `BEGIN` and `COMMIT` use the same connection.
- **Error codes** — `23505` is PostgreSQL's unique violation.
== example
An order and its line are written together or not at all.

```js
const client = await pool.connect();
try {
  await client.query('BEGIN');
  const { rows } = await client.query(
    'INSERT INTO orders (customer_id) VALUES ($1) RETURNING id', [77]);
  await client.query('INSERT INTO order_lines (order_id, sku, qty) VALUES ($1, $2, $3)',
    [rows[0].id, 'PADTHAI', 2]);
  await client.query('COMMIT');
  console.log('order', rows[0].id);
} catch (err) {
  await client.query('ROLLBACK');
  throw err;
} finally {
  client.release();
}
```

```bash
$ node place-order.mjs
order 1
```

On an empty table the first id is 1. The `finally` block returns the connection whether the insert worked or not.
== fail
**1. The service freezes after about ten failed orders.**

An error path skips `client.release()` and the pool runs dry. Release in `finally` and set `connectionTimeoutMillis`, which otherwise waits indefinitely.

**2. A rolled-back order leaves its lines behind.**

`BEGIN` and the inserts went through `pool.query`, possibly on different connections. Use one checked-out client.

**3. `invalid input syntax for type integer`.**

A raw URL parameter reached a numeric column. Validate it first and answer `400`.
== real
Teams size the pool from the database's connection limit divided among replicas. Schema changes go through migration tools, not hand-run SQL.
== quiz
? Why use `$1` placeholders?
+ Values cannot be interpreted as SQL
- They make queries shorter
- They open a transaction
= This prevents injection.
? Where must a transaction's statements run?
+ On one client
- On any pooled connection
- In separate processes
= A transaction belongs to a connection.
? What returns a client to the pool?
+ client.release()
- client.query('COMMIT')
- pool.query()
= Commit ends the transaction only.

@@ 7 Testing with Jest
== why
Testing the ordering service means checking its business rules quickly and its database behaviour honestly. Jest runs pure functions such as pricing in milliseconds and can replace a payment client with a mock, so you can simulate a declined card without calling any provider. Fast feedback on pricing, discounts and failure handling lets you change checkout code without placing real test orders by hand.
== concepts
- **Dependency injection** — Pass collaborators in as arguments so tests can substitute them.
- **mockResolvedValue** — Makes a mock return a fulfilled promise.
- **mockRejectedValue** — Makes it fail, to test the unhappy path.
- **test.each** — Runs one test body over a table of inputs.
- **Coverage** — `--coverage` shows which lines ran, not whether the assertions are good.
== example
Checkout is tested with a payment gateway that declines.

```js
// checkout.test.js
const checkout = async (pay, total) => {
  try { await pay(total); return 'CONFIRMED'; }
  catch { return 'PAYMENT_FAILED'; }
};

test('marks the order failed when the card is declined', async () => {
  const pay = jest.fn().mockRejectedValue(new Error('declined'));
  await expect(checkout(pay, 1800)).resolves.toBe('PAYMENT_FAILED');
  expect(pay).toHaveBeenCalledWith(1800);
});
```

```text
$ npx jest checkout
PASS ./checkout.test.js
  ✓ marks the order failed when the card is declined (3 ms)
```

Summary lines are omitted here. The test checks both the outcome and that the gateway was asked for the right amount.
== fail
**1. A test passes alone and fails in the full run.**

Tests share database rows or module state. Create data per test and clean it up, or reset between cases.

**2. Mock call counts keep growing.**

Calls accumulate across tests. Enable `clearMocks` in the Jest configuration or call `jest.clearAllMocks()` in `beforeEach`.

**3. `Exceeded timeout of 5000 ms for a test`.**

A promise never settles, such as a real network call that should have been mocked. Replace the collaborator and check that every mock resolves or rejects.
== real
Money calculations get table-driven tests with rounding and zero cases. A smaller set of tests runs against a real throwaway database in CI to catch SQL mistakes that mocks cannot.
== quiz
? How do you simulate a failing async dependency?
+ jest.fn().mockRejectedValue(...)
- jest.fn().mockReturnThis()
- test.skip
= The returned promise rejects.
? What does high coverage not guarantee?
+ That the assertions check the right behaviour
- That lines were executed
- That tests ran
= Execution is not verification.
? Why inject the payment function?
+ So a test can substitute it
- So payments run faster
- So Jest can be removed
= The code does not reach the real provider.

@@ 8 Performance profiling
== why
When order pages slow down, a profile replaces guessing with evidence. Event loop delay shows whether the main thread is blocked, and a CPU profile shows which functions consumed it. If both look idle while requests are slow, the time is being spent waiting on a database or another service. Change one thing at a time and measure again, or you will not know which change helped.
== concepts
- **monitorEventLoopDelay** — A histogram from `node:perf_hooks` of how late the loop runs, in nanoseconds.
- **--cpu-prof** — Writes a `.cpuprofile` file that Chrome DevTools can open.
- **Self time** — Time in a function itself, excluding what it calls.
- **Heap snapshot** — A record of live objects, compared over time to find leaks.
- **Baseline** — The same load and data before and after a change.
== example
A blocking receipt calculation is made visible by the delay monitor.

```js
// lag.mjs
import { monitorEventLoopDelay } from 'node:perf_hooks';
import { setTimeout as sleep } from 'node:timers/promises';
const h = monitorEventLoopDelay({ resolution: 10 });
h.enable();
await sleep(100);
const end = Date.now() + 300;
while (Date.now() < end) {}        // stands in for heavy work
await sleep(100);
h.disable();
console.log('max delay ms', Math.round(h.max / 1e6));
```

```text
$ node lag.mjs
max delay ms 301
```

The exact figure varies by a few milliseconds, and it matches the length of the busy loop: nothing else could run during that time.
== fail
**1. The profile file is never written.**

The process was killed before exiting normally. Stop it in a way that lets it exit, for example with a SIGINT handler that calls `process.exit()`.

**2. The profile shows mostly idle time.**

The service is waiting, not computing. Time the database and HTTP calls, or trace them.

**3. Memory climbs until `Reached heap limit`.**

Something retains objects, often an unbounded in-memory cache. Compare two heap snapshots and add size limits or expiry.
== real
Teams export event loop delay as a metric and alert on sustained rises. Profiles are taken on a staging copy under replayed load before and after a fix.
== quiz
? High event loop delay suggests what?
+ Synchronous work is blocking the thread
- The database has too many indexes
- TLS certificates expired
= Callbacks cannot run on time.
? What opens a `.cpuprofile` file?
+ Chrome DevTools
- npm audit
- psql
= It shows the call tree and timings.
? Slow requests with an idle CPU point to what?
+ Waiting on external I/O
- Too many worker threads computing
- A syntax error
= Time passes outside your JavaScript.

@@ 9 Security best practices
== why
An ordering API handles accounts, addresses and money, so every input is hostile until validated. The most damaging mistakes are usually plain: trusting a price sent by the client, missing ownership checks, secrets in code and outdated packages. Good practice is a short list applied consistently. Attackers probe new endpoints quickly, often with scripts, so the checks must be present from the first deployment.
== concepts
- **Schema validation** — Accept only the expected fields and types, for example with `zod`.
- **Server-side truth** — Prices, roles and totals are looked up, never taken from the request.
- **Mass assignment** — Copying the whole body into a record lets a caller set fields such as `paid`.
- **Secure cookie flags** — `HttpOnly`, `Secure` and `SameSite` limit how cookies can be read and sent.
- **Audit and update** — `npm audit` finds known vulnerable dependencies.
== example
A strict schema rejects a customer who tries to set the price.

```js
import { z } from 'zod';
const OrderLine = z.strictObject({ sku: z.string().max(20), qty: z.int().min(1).max(20) });

const result = OrderLine.safeParse({ sku: 'PADTHAI', qty: 2, unitPrice: 1 });
console.log(result.success, result.error.issues[0].code, result.error.issues[0].keys);
```

```text
$ node validate.mjs
false unrecognized_keys [ 'unitPrice' ]
```

This uses Zod 4. The extra field is reported instead of silently flowing into the database, and the price comes from the menu table.
== fail
**1. Orders are placed for negative quantities.**

Only the presence of fields is checked. Enforce type and range in the schema and again with a database constraint.

**2. Staff-only actions work for customers.**

The UI hides the button but the route does not check the role. Authorise on the server for each action.

**3. An API key is found in a public repository.**

It was written into source. Revoke and reissue it, load it from the environment, and add secret scanning.
== real
Security review focuses on new routes: who may call them, what they accept and what they return. Dependency updates arrive as small, regular pull requests.
== quiz
? Where should an item's price come from?
+ The server's own data
- The request body
- A query parameter
= Clients can send anything.
? What is mass assignment?
+ Saving caller-supplied fields that should not be settable
- Creating many orders at once
- Assigning tickets to staff
= Allow-list the fields.
? Which cookie flag hides it from page JavaScript?
+ HttpOnly
- SameSite
- Path
= Scripts cannot read it.

@@ 10 Enterprise Node services
== why
At company scale the ordering service is one of many, run by people who did not write it. It needs uniform logs, health endpoints, safe shutdown, timeouts on every dependency and a clear owner. These make failures visible and contained instead of spreading from one slow service to all of them. The aim is that anyone on call can understand a failing order flow at three in the morning without reading the source first.

```mermaid
flowchart LR
  lb["load balancer"] --> o["order service"]
  o --> db["database"]
  o --> pay["payment service (timeout)"]
  o --> q["kitchen queue"]
```
== concepts
- **Liveness and readiness** — Whether to restart the process, versus whether to send it traffic.
- **Structured logging** — JSON lines with a request id, for example from `pino`.
- **Timeouts and retries** — Bounded waits, with retries only for safe or idempotent calls.
- **Backoff with jitter** — Spread retries so clients do not return in a single wave.
- **Service template** — A starting project with these defaults built in.
== example
A call to the payment service gives up after a deadline.

```js
try {
  const r = await fetch('http://localhost:9999/charge', {
    method: 'POST', signal: AbortSignal.timeout(2000),
  });
  console.log(r.status);
} catch (err) {
  console.log(err.name);
}
```

```text
$ node charge.mjs      # against a server that accepts and never replies
TimeoutError
```

The request ends after two seconds, so the order can be marked pending instead of holding a connection indefinitely. A charge should carry an idempotency key before anyone retries it.
== fail
**1. One slow dependency takes down the whole site.**

Calls wait with no short deadline and requests accumulate. Set timeouts and stop calling a failing dependency for a while with a circuit breaker.

**2. All instances restart when the database blips.**

The liveness check queries the database. Keep liveness about the process and put dependency checks in readiness, carefully.

**3. Nobody can follow one order across services.**

Each logs its own format without a shared id. Propagate a trace or correlation id on calls and queue messages.
== real
On-call teams keep a runbook per service listing dependencies, dashboards and rollback steps. Releases are rolled out gradually and reverted automatically when error rates rise.
== quiz
? What should a liveness check decide?
+ Whether the process needs restarting
- Whether the database is fast
- Whether users are logged in
= External outages are not fixed by restarts.
? When is retrying a payment safe?
+ When the call is idempotent
- Always
- When it returned no response
= Otherwise the customer may be charged twice.
? Why add jitter to backoff?
+ To avoid synchronised retries
- To encrypt requests
- To shorten logs
= Clients spread out their attempts.
