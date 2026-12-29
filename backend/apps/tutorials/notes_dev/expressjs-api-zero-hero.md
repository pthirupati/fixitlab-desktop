@@ 1 Express app structure
== why
This course builds a bookshop REST API with Express 5. A good layout separates the application (routes and middleware) from the process that listens on a port, and separates HTTP handling from business logic. Tests can then import the app without opening a port, and files stay small enough to review. Express itself imposes no layout, so this structure is a decision your team makes and then keeps consistently.

```mermaid
flowchart LR
  s["server.js: listen"] --> a["app.js: middleware"] --> r["routes/books.js"] --> v["services/catalog.js"]
```
== concepts
- **app versus server** — `app.js` exports the configured application; `server.js` calls `listen`.
- **Routers per resource** — Each resource has its own file and mount path.
- **Service layer** — Functions that know business rules and nothing about `req` or `res`.
- **Factory** — `createApp(deps)` builds an app around the dependencies it is given.
- **Express 5 baseline** — It requires Node.js 18 or newer.
== example
The factory receives the catalogue so callers decide what backs it.

```js
// app.js
import express from 'express';
export function createApp({ catalog }) {
  const app = express();
  app.disable('x-powered-by');
  app.get('/books', (req, res) => res.json(catalog.all()));
  return app;
}
// server.js
import { createApp } from './app.js';
const catalog = { all: () => [{ id: 1, title: 'Dune' }] };
createApp({ catalog }).listen(3000, (err) => { if (err) throw err; console.log('listening on 3000'); });
```

```bash
$ node server.js
listening on 3000
$ curl -s http://localhost:3000/books
[{"id":1,"title":"Dune"}]
```

Both files run as ES modules (`"type": "module"`). In Express 5 a startup error such as a busy port arrives in the `listen` callback, hence the check.
== fail
**1. Tests fail because the port is already in use.**

Importing the app also starts listening. Move `listen` into its own entry file.

**2. The log says it is listening, but nothing is.**

The callback ignores its error argument, which Express 5 passes for failures such as `EADDRINUSE`. Check it and throw.

**3. Changing storage means editing every route.**

Handlers call the database directly. Put queries behind a service and inject it.
== real
Teams agree on one folder layout across repositories so anyone can find a route quickly. The factory also lets a staging build plug in fake third-party clients.
== quiz
? Why keep `listen` out of `app.js`?
+ The app can be imported without binding a port
- Express forbids it
- Routes would stop working
= Tests and tools reuse the app.
? What should a service function not depend on?
+ req and res
- Its arguments
- Return values
= That keeps it usable outside HTTP.
? What does `app.disable('x-powered-by')` do?
+ Stops advertising Express in a header
- Turns off HTTPS
- Disables JSON
= Less information is leaked.

@@ 2 Routing and route params
== why
A bookshop API needs URLs for a collection, one book and the things belonging to a book. Route parameters capture the variable parts and the query string carries filtering and paging. Handling both as untrusted text prevents many strange bugs. Express also matches routes in the order they are declared, which affects how specific and general paths should be arranged.
== concepts
- **Path parameter** — Identifies a resource, as in `/books/:isbn`.
- **Query string** — Refines a collection, as in `?author=le-guin&page=2`.
- **router.param** — Runs a loader once for any route containing that parameter.
- **Query parser** — Express 5 uses the simple parser, so bracket syntax does not build nested objects.
- **Wildcard array** — A `/*path` wildcard gives an array of segments.
== example
A loader finds the book once for all routes that name it.

```js
const books = new Map([['9780441013593', { title: 'Dune', stock: 3 }]]);
const router = express.Router();

router.param('isbn', (req, res, next, isbn) => {
  req.book = books.get(isbn);
  return req.book ? next() : res.status(404).json({ error: 'unknown isbn' });
});
router.get('/:isbn', (req, res) => res.json(req.book));
router.get('/:isbn/stock', (req, res) => res.json({ stock: req.book.stock, q: req.query }));
app.use('/books', router);
```

```bash
$ curl -s 'http://localhost:3000/books/9780441013593/stock?store=leeds'
{"stock":3,"q":{"store":"leeds"}}
$ curl -s http://localhost:3000/books/123
{"error":"unknown isbn"}
```

Neither route repeats the lookup, and the unknown ISBN never reaches a handler.
== fail
**1. `req.query.filter` is undefined for `?filter[genre]=sf`.**

The simple parser keeps the key literally as `filter[genre]`. Use flat parameters, or set `app.set('query parser', 'extended')` deliberately.

**2. A search crashes with `toLowerCase is not a function`.**

The client repeated `?author=`, so the value is an array. Check the type or validate with a schema.

**3. An optional segment like `/:format?` throws at startup.**

Express 5 removed the question mark syntax. Write `/books{/:format}`.
== real
API guidelines settle whether filters live in the query and identity in the path, so clients can predict URLs. Loaders also centralise tenant checks on the fetched record.
== quiz
? Where does a page number belong?
+ The query string
- A request header named Path
- The HTTP method
= It refines the collection.
? What does `router.param` help with?
+ Shared loading for a named parameter
- Parsing JSON bodies
- Starting the server
= It runs before matching handlers.
? What can `req.query.author` be when the key is repeated?
+ An array
- Always a string
- A number
= Validate before using string methods.

@@ 3 Middleware chain patterns
== why
Every bookshop request passes through a chain, and the order of that chain is the design. Cheap rejections go first, parsing comes before validation, and authentication before anything that reads private data. Small middleware that each do one job can be reordered and tested on their own. Seeing the chain clearly also makes it easier to explain why a request was rejected and at which step.
== concepts
- **Declaration order** — Express runs matching middleware in the order registered.
- **Arrays** — A route accepts a list of middleware, convenient for reusable stacks.
- **next('route')** — Skips the remaining handlers of the current route and tries the next one.
- **next('router')** — Leaves the current router entirely.
- **Async middleware** — A rejected promise goes to error handling in Express 5.
== example
Members get a discounted price through `next('route')`.

```js
const onlyMembers = (req, res, next) => (req.get('x-member') ? next() : next('route'));

app.get('/price', onlyMembers, (req, res) => res.json({ price: 8, plan: 'member' }));
app.get('/price', (req, res) => res.json({ price: 10, plan: 'standard' }));
```

```bash
$ curl -s -H 'x-member: 1' http://localhost:3000/price
{"price":8,"plan":"member"}
$ curl -s http://localhost:3000/price
{"price":10,"plan":"standard"}
```

The header is only a demonstration switch. The same path has two definitions, and the first one steps aside when its condition fails.
== fail
**1. Unauthenticated users reach an admin route.**

The route was declared above `app.use(authenticate)`. Mount the guard first, or list it on the router that holds admin routes.

**2. The response is sent, then the next handler throws headers-sent.**

A middleware responds and also calls `next`. Use `return res...` so only one happens.

**3. `next('route')` does nothing inside `app.use`.**

It only works in handlers attached with `app.METHOD` or `router.METHOD`. Restructure as a route stack or use a router and `next('router')`.
== real
Teams define named stacks such as public, member and admin and apply them to routers. A new endpoint then inherits the right protections from where it is mounted.
== quiz
? What decides which middleware runs first?
+ Registration order
- File name
- Function length
= The chain follows declaration.
? What does `next('route')` skip?
+ The rest of the current route's handlers
- The whole application
- Only the error handler
= Matching continues with the next route.
? Which should come before validating a JSON body?
+ Parsing it
- Sending the response
- The 404 handler
= There is nothing to validate until parsed.

@@ 4 Body parsing and validation
== why
The body of a request is just bytes until a parser turns it into an object, and an object is still unproven until validated. Parsing with a size limit and checking a schema at the edge means the rest of the bookshop code can rely on types, ranges and required fields. Skipping this step tends to surface later as a confusing database error or a stored record with nonsense in it.
== concepts
- **express.json** — Parses bodies whose content type is JSON; the default limit is 100kb.
- **express.urlencoded** — Parses HTML form posts; `extended` is `false` by default in Express 5.
- **undefined body** — Without a matching parser `req.body` is `undefined`.
- **Coercion** — Converting text to numbers on purpose, mainly for query and form values.
- **Error list** — Report every invalid field with its path.
== example
Zod checks a new book and reports two problems at once.

```js
import { z } from 'zod';
const NewBook = z.object({ title: z.string().min(1), priceCents: z.int().positive() });

app.post('/books', express.json({ limit: '10kb' }), (req, res) => {
  const parsed = NewBook.safeParse(req.body);
  if (!parsed.success) {
    return res.status(400).json({ fields: parsed.error.issues.map((i) => i.path.join('.')) });
  }
  res.status(201).json(parsed.data);
});
```

```bash
$ curl -s -H 'Content-Type: application/json' -d '{"title":"","priceCents":"5"}' http://localhost:3000/books
{"fields":["title","priceCents"]}
```

The string `"5"` was refused rather than guessed at, and unknown extra properties would be stripped from `parsed.data`.
== fail
**1. A form post arrives as `undefined`.**

Only the JSON parser is mounted. Add `express.urlencoded()` for that route.

**2. `413 Payload Too Large` on a legitimate import.**

The body exceeds the parser limit. Raise it on that route only, not for the whole app.

**3. Malformed JSON produces an HTML error page.**

The parser raises an error of type `entity.parse.failed`. Handle it in your error middleware and return a `400` in your own format.
== real
Schemas are often shared to generate API documentation and client types. Validating at the edge keeps defensive checks out of the business layer.
== quiz
? What is `req.body` in Express 5 when no parser ran?
+ undefined
- {}
- An empty string
= Code must not assume an object.
? Which status fits an over-limit body?
+ 413
- 204
- 409
= The parser rejects it before your handler.
? Why validate after parsing?
+ Valid syntax does not mean acceptable data
- Parsing is optional
- To compress the response
= Types and ranges still need checking.

@@ 5 Error handling middleware
== why
A REST API should fail in one shape. A single error handler at the end of the chain can produce the standard problem details format for validation faults, missing books and unexpected crashes alike, so client developers write their error handling once. It also stops internal details, such as file paths and query text, from reaching partners who consume the API.
== concepts
- **Catch-all 404** — A final ordinary middleware for requests nothing else handled.
- **Problem details** — `application/problem+json` with fields such as `type`, `title` and `status` (RFC 9457).
- **Default handler** — Express's built-in one omits the stack trace when `NODE_ENV` is `production`.
- **Layered handlers** — One may log and call `next(err)`; the last one responds.
- **err.status** — Parser errors already carry a suitable status code.
== example
Unknown paths and thrown errors end in the same format.

```js
app.use((req, res, next) => next(Object.assign(new Error('Not Found'), { status: 404 })));

app.use((err, req, res, next) => {
  if (res.headersSent) return next(err);
  const status = err.status ?? 500;
  res.status(status).type('application/problem+json').send(JSON.stringify({
    title: status < 500 ? err.message : 'Internal Server Error', status,
  }));
});
```

```bash
$ curl -s -i http://localhost:3000/magazines | grep -E '^(HTTP|Content-Type|\{)'
HTTP/1.1 404 Not Found
Content-Type: application/problem+json; charset=utf-8
{"title":"Not Found","status":404}
```

The path was never defined, yet the client receives the same structure it would for any other failure.
== fail
**1. Unknown URLs return HTML saying `Cannot GET`.**

No catch-all is mounted, so Express's final handler answers. Add one after all routes.

**2. Some errors never reach your handler.**

They occur in an event emitter or a detached promise the request does not await. Await it, or forward with `next(err)`.

**3. A half-sent export ends with a second error.**

The handler tried to set a status after streaming began. Check `res.headersSent` and delegate so the connection is closed.
== real
Client teams map `status` and a stable `type` value to user messages. Server logs keep the full stack alongside the request id.
== quiz
? Where does the catch-all 404 go?
+ After all routes
- Before the body parser
- Inside each router only
= It runs when nothing else responded.
? What content type does RFC 9457 define for JSON?
+ application/problem+json
- text/error
- application/x-fail
= It is the standard media type.
? What does the default handler hide in production?
+ The stack trace
- The status code
- The method
= It reveals less to callers.

@@ 6 Authentication and sessions
== why
The bookshop's web front end can use server-side sessions: after login the server keeps the user's data and the browser holds only an opaque signed id in a cookie. Revoking access is then immediate, because deleting the stored session ends it, which self-contained tokens cannot do on their own. The trade-off is that every request needs a lookup in the session store, which therefore has to be fast and highly available.
== concepts
- **express-session** — Middleware providing `req.session`, persisted in a store.
- **Session store** — A shared backend such as Redis; the default memory store is for development only.
- **Session fixation** — An attacker plants an id before login; regenerating the id defeats it.
- **Cookie settings** — `httpOnly`, `secure` and `sameSite` protect the id.
- **CSRF** — Browsers attach cookies automatically, so state-changing requests need protection.
== example
Login issues a fresh session and a later request recognises it.

```js
app.use(session({ secret: process.env.SESSION_SECRET, resave: false, saveUninitialized: false,
  cookie: { httpOnly: true, sameSite: 'lax' } }));

app.post('/login', (req, res, next) => req.session.regenerate((err) => {
  if (err) return next(err);
  req.session.userId = 42;       // after checking the password
  res.sendStatus(204);
}));
app.get('/me', (req, res) => req.session.userId ? res.json({ userId: req.session.userId }) : res.sendStatus(401));
```

```bash
$ curl -s -c jar -X POST http://localhost:3000/login
$ curl -s -b jar http://localhost:3000/me
{"userId":42}
```

The cookie jar plays the browser's part; the cookie holds only an id, not the user number. Add `secure: true` when serving over HTTPS.
== fail
**1. No cookie is set in production.**

`secure` is true but Express sees plain HTTP from the proxy. Set `trust proxy` so it honours `X-Forwarded-Proto`.

**2. Users are logged out on every deploy.**

Sessions live in the default memory store. Configure a shared persistent store.

**3. A warning says MemoryStore is not designed for production.**

It leaks memory and cannot span processes. The fix is the same kind of external store, not suppressing the message.
== real
Browser applications commonly use sessions while machine clients use tokens. Support can end a stolen session by deleting it from the store.
== quiz
? What does the session cookie contain?
+ A signed session id
- The password
- The whole user record
= Data stays on the server.
? Why regenerate the session at login?
+ To prevent session fixation
- To speed up queries
- To clear the body parser
= A pre-planted id becomes useless.
? Which attack exploits automatic cookie sending?
+ CSRF
- Path traversal
- Buffer overflow
= Another site triggers a request with your cookie.

@@ 7 REST API design
== why
REST design is choosing resources, methods and status codes so that clients can guess how the bookshop behaves. Plural nouns, consistent pagination and clear create and update rules matter more than cleverness, and they are hard to change once others depend on them. Good design also decides how errors and empty results look, so that a client can handle them without special cases for each endpoint.
== concepts
- **Resource naming** — Nouns such as `/books` and `/books/7/reviews`, not verbs in paths.
- **Create** — `POST` to the collection returns `201` with a `Location` header.
- **Replace and patch** — `PUT` sends a full representation; `PATCH` sends changes.
- **Pagination** — A limit with a maximum plus a cursor for the next page.
- **Delete** — `204 No Content` when there is nothing to return.
== example
A list endpoint caps the page size and offers the next cursor.

```js
const books = Array.from({ length: 5 }, (_, i) => ({ id: i + 1 }));

app.get('/books', (req, res) => {
  const limit = Math.min(Number(req.query.limit) || 20, 50);
  const after = Number(req.query.after) || 0;
  const items = books.filter((b) => b.id > after).slice(0, limit);
  const more = items.length && items.at(-1).id < books.at(-1).id;
  res.json({ items, next: more ? items.at(-1).id : null });
});
```

```bash
$ curl -s 'http://localhost:3000/books?limit=2&after=2'
{"items":[{"id":3},{"id":4}],"next":5}
```

`next` is the last id returned, so the client passes it back as `after` to continue without overlap.
== fail
**1. Paging skips or repeats books.**

Offsets shift when rows are inserted or removed between requests. Page by a stable sorted key.

**2. One request returns the entire catalogue.**

There is no upper bound on the limit. Clamp it on the server.

**3. Clients cannot tell a validation error from a missing book.**

Every failure is `400`. Use `404` for absent resources and `409` for conflicts such as a duplicate ISBN.
== real
Teams write down conventions for paging, sorting and errors once and reuse them for every resource. Breaking changes get a new version while the old one is retired on a published date.
== quiz
? What should a successful create return?
+ 201 with a Location header
- 302 to the home page
- 204 always
= The client learns where the resource is.
? Which path follows REST naming?
+ POST /books
- POST /createBook
- GET /deleteBook?id=1
= The method carries the verb.
? Why cap the page limit?
+ To protect the server and client from huge responses
- To hide books
- To avoid JSON
= Unbounded queries do not scale.

@@ 8 Testing with supertest
== why
Supertest sends real HTTP requests to an Express app from inside a test, without you starting a server. It exercises routing, parsers, guards and error handling together, which is where an API usually breaks, while still running quickly enough for every commit. You can run these tests in continuous integration without reserving ports or waiting for a server to start.
== concepts
- **request(app)** — Binds the app to a temporary port for that call.
- **expect** — Asserts status, headers or body in the chain.
- **request.agent** — Keeps cookies between calls, for session flows.
- **send and set** — Supply the body and request headers.
- **Fresh app per test** — A factory gives each test its own data.
== example
Jest and supertest check creation and rejection.

```js
// books.test.cjs
const express = require('express');
const request = require('supertest');

const app = express();
app.post('/books', express.json(), (req, res) =>
  req.body?.title ? res.status(201).json({ id: 1, ...req.body }) : res.sendStatus(400));

test('creates a book', async () => {
  const res = await request(app).post('/books').send({ title: 'Emma' }).expect(201);
  expect(res.body).toEqual({ id: 1, title: 'Emma' });
});
test('requires a title', () => request(app).post('/books').send({}).expect(400));
```

```text
$ npx jest books
PASS ./books.test.cjs
  ✓ creates a book (24 ms)
  ✓ requires a title (5 ms)
```

Summary lines and exact timings are left out. In your project, import the app from its factory rather than defining it in the test.
== fail
**1. A test passes even though the status is wrong.**

The request chain was not awaited or returned, so the assertion ran after the test ended. Add `await` or `return`.

**2. The login test works but the next call gets 401.**

Each `request(app)` starts without cookies. Use one `request.agent(app)` for both calls.

**3. `expected 201 "Created", got 415` or `400` when posting.**

The body was sent with the wrong content type, for example a pre-built string. Pass an object to `send`, or set the `Content-Type` header.
== real
Each endpoint gets tests for success, bad input and missing permission. A failing request from a bug report is turned into a test before the fix.
== quiz
? Do you need to call `app.listen` for supertest?
+ No
- Yes, on port 80
- Only for POST
= It binds a temporary port itself.
? What keeps cookies across requests?
+ request.agent(app)
- request(app).keep()
- express.static
= The agent stores them.
? What must an async test do with the request chain?
+ Await or return it
- Call it twice
- Wrap it in setTimeout
= Otherwise failures may be missed.

@@ 9 Production hardening
== why
Hardening closes the gap between an API that works and one that survives the internet: it sets production mode, trusts exactly the proxies in front of it, limits abuse, sends protective headers and stops cleanly. Each setting is small, and each omission tends to appear as an incident. Work through them before the first public release rather than after someone else discovers the gap.
== concepts
- **NODE_ENV=production** — Enables view caching and terser error output in Express.
- **trust proxy** — Tells Express which forwarded headers to believe for client address and protocol.
- **Server timeouts** — `requestTimeout` and `headersTimeout` bound slow clients.
- **Compression and TLS** — Usually handled by the reverse proxy in front.
- **Supported versions** — Keep Express and Node on releases that still receive security fixes.
== example
Trusting one proxy changes which address the app sees.

```js
app.set('trust proxy', 1);
app.get('/whoami', (req, res) => res.json({ ip: req.ip, secure: req.secure }));
```

```bash
$ curl -s -H 'X-Forwarded-For: 203.0.113.9' -H 'X-Forwarded-Proto: https' http://localhost:3000/whoami
{"ip":"203.0.113.9","secure":true}
```

Here curl imitates the load balancer. This is safe only if clients cannot reach Express directly, because otherwise anyone can send these headers.
== fail
**1. Attackers bypass the IP rate limit.**

`trust proxy` is `true`, so a forged `X-Forwarded-For` is believed. Set the exact hop count or the proxy's address range.

**2. Error responses show file paths.**

The service runs without `NODE_ENV=production` and uses the default handler. Set the variable and use your own handler.

**3. Connections pile up from very slow senders.**

Nothing bounds how long a request may take to arrive. Configure the proxy's timeouts and the Node server's `requestTimeout`.
== real
A release checklist confirms headers, limits, secrets and health checks before an API is exposed. External scans run regularly against the public address.
== quiz
? Why not set `trust proxy` to true casually?
+ Clients could spoof their address
- It disables routing
- It blocks all requests
= Forwarded headers are client-controllable.
? Which environment variable switches Express to production behaviour?
+ NODE_ENV
- EXPRESS_MODE
- PORT
= Set it to production.
? Who commonly terminates TLS?
+ A reverse proxy or load balancer
- The JSON parser
- The test runner
= The app receives the forwarded request.

@@ 10 Enterprise Node APIs
== why
An enterprise bookshop API serves partners as well as your own apps. It needs a published contract, per-client identity and quotas, versioning, and protection against duplicate writes. Much of this is shared platform work, so the Express code stays focused on books and orders. It must also keep old integrations working while the product changes underneath them, often for years at a time.

```mermaid
flowchart LR
  p["partners"] --> g["API gateway: keys, quotas"] --> v1["/v1 router"] --> s["services"]
  g --> v2["/v2 router"] --> s
```
== concepts
- **Versioned routers** — `/v1` and `/v2` mounted side by side over shared services.
- **Idempotency key** — A client-chosen id that makes a repeated order return the first result.
- **API gateway** — Central place for keys, quotas and access logs.
- **Contract testing** — Verifies that responses still match what consumers expect.
- **Audit log** — A record of who changed what and when.
== example
Orders repeated with the same key are not created twice.

```js
const seen = new Map();   // use a database with a unique key in real systems
let nextId = 1;
app.post('/v1/orders', (req, res) => {
  const key = req.get('Idempotency-Key');
  if (!key) return res.status(400).json({ error: 'Idempotency-Key required' });
  if (!seen.has(key)) seen.set(key, { orderId: nextId++ });
  res.status(201).json(seen.get(key));
});
```

```bash
$ curl -s -X POST -H 'Idempotency-Key: a1' http://localhost:3000/v1/orders
{"orderId":1}
$ curl -s -X POST -H 'Idempotency-Key: a1' http://localhost:3000/v1/orders
{"orderId":1}
```

The retry received the original order number. A real store also scopes keys per client and compares the request body.
== fail
**1. Duplicate orders appear despite idempotency keys.**

Keys are held in one instance's memory and the retry lands elsewhere. Store them in the shared database under a unique constraint.

**2. A v2 change alters v1 responses.**

Both versions return the service object directly. Give each version its own response mapping and test it.

**3. One partner's batch job starves the others.**

Limits are global. Apply quotas per client identity at the gateway.
== real
Partner APIs have an owner, a changelog and a support path. Retirement of an old version is driven by usage figures per client, followed by direct notice.
== quiz
? What does an idempotency key protect against?
+ Duplicate effects from retries
- SQL injection
- Expired certificates
= The same key yields the same result.
? Why map responses per version?
+ So internal changes do not alter old contracts
- To make JSON smaller
- To skip testing
= Versions stay stable independently.
? Where are per-partner quotas best applied?
+ At the gateway by client identity
- In the browser
- In package.json
= It sees every call before the app.
