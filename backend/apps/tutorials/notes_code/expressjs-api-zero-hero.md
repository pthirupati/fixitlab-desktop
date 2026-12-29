reading: The Express documentation at expressjs.com and the Node.js API reference at nodejs.org.

@@ 1 Express app structure
== why
An API is a promise made to other programs. This course designs one for an invoicing product, using Express 5, and treats every response as part of that promise. Structure comes first because it decides where each kind of decision lives: what a URL looks like, which rules apply to it and where business logic sits. When those are mixed into one file, a change to a pricing rule risks breaking an HTTP header.

Express imposes almost no layout of its own. That freedom is useful and is also why two Express projects can look nothing alike.

== inside
An application object holds settings, a router and a few helpers. `express.Router()` creates further routers, and `app.use(path, router)` mounts them, so the whole API becomes a tree. Each request walks the tree once. Settings are inherited by the request and response objects, which is why `app.set('json spaces', 2)` changes every `res.json` in that app.

| Layer | Knows about | Must not know about |
|---|---|---|
| Router | Paths, methods, middleware | SQL |
| Handler | Request and response shape | How data is stored |
| Service | Business rules | `req` and `res` |
| Repository | Queries and storage | HTTP status codes |

The test for the service layer is simple: could a command line script call it? If it needs a fake request object, HTTP has leaked inward.

Version 5 requires Node 18 or later. It forwards rejected promises to the error handler and changed the path syntax, so examples written for version 4 need care.

> **Note:** `app.locals` is shared by every request for the life of the app. `res.locals` belongs to one request. Putting a user into the first is a data leak waiting for two simultaneous callers.

== diagram
type: layers
title: Layers of an invoicing API
- Composition root: builds dependencies and mounts routers
- Router: maps method and path to a handler
- Handler: translates HTTP into a function call and back
- Service: applies invoicing rules
- Repository: reads and writes invoices

== examples
### A service that knows nothing about HTTP
The handler is a thin translator. The rule that an invoice needs at least one line lives in the service.
```js
import express from 'express';

const invoiceService = {
  total(lines) {
    if (!lines.length) throw Object.assign(new Error('no lines'), { status: 422 });
    return lines.reduce((sum, l) => sum + l.pence * l.qty, 0);
  },
};

console.log(invoiceService.total([{ pence: 250, qty: 4 }]));

const app = express();
app.post('/invoices/preview', express.json(), (req, res) => {
  res.json({ totalPence: invoiceService.total(req.body.lines) });
});
app.use((err, req, res, next) => res.status(err.status || 500).json({ error: err.message }));

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/invoices/preview`;
  for (const lines of [[{ pence: 99, qty: 3 }], []]) {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ lines }),
    });
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
1000
200 {"totalPence":297}
422 {"error":"no lines"}
```

### Mounting a versioned tree
`req.baseUrl` shows where a router was mounted, so the router itself never hard-codes the version.
```js
import express from 'express';

function invoicesRouter() {
  const r = express.Router();
  r.get('/', (req, res) => res.json({ mountedAt: req.baseUrl, path: req.path }));
  return r;
}

const v1 = express.Router();
v1.use('/invoices', invoicesRouter());

const app = express();
app.use('/api/v1', v1);

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/api/v1/invoices`);
  console.log(await r.text());
  server.close();
});
```
```output
{"mountedAt":"/api/v1/invoices","path":"/"}
```

### Settings change the wire format
One app setting affects every JSON response it sends.
```js
import express from 'express';
const app = express();
app.set('json replacer', (key, value) => (key === 'internalNote' ? undefined : value));
app.set('json spaces', 2);
app.get('/', (req, res) => res.json({ id: 'inv_1', internalNote: 'late payer' }));

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/`);
  console.log(await r.text());
  server.close();
});
```
```output
{
  "id": "inv_1"
}
```

== fail
**1. `TypeError: argument handler must be a function`**
Cause: A routes file exports nothing, or exports an object where a router was expected.
Fix: End the file with `module.exports = router` and import it without braces.

**2. Every route answers 404 after moving to routers**
Cause: The prefix is repeated, once at mount and again inside the router, producing `/invoices/invoices`.
Fix: Inside a router, write paths relative to the mount point.

**3. One customer occasionally sees another's data**
Cause: Request state was kept in a module variable or `app.locals` and overwritten across an `await`.
Fix: Keep it in `res.locals` or pass it as arguments.

**4. Importing the app in a test starts a second server**
Cause: `listen` is called in the module that defines the app.
Fix: Export a factory and call `listen` only in the entry file.

== practice
Sketch the folder tree for invoices and customers, then write the invoice router, service and in-memory repository. Call the service from a plain script with no Express loaded. The structure passes if that script runs and no file below the handler layer mentions `req`, `res` or a status number it sends directly.

== real
Teams usually organise by feature, one folder per resource with its router, schema, service and tests, plus a small shared folder for cross-cutting middleware. A single composition root builds the database pool and clients and hands them to each feature, so a reader can see every dependency of the process in one file.

== quiz
? Which layer should decide that a paid invoice cannot be deleted?
+ The service
- The router path pattern
- The repository connection code
- The body parser
= It is a business rule that must hold however the action is triggered.

? What does `req.baseUrl` contain inside a mounted router?
+ The path prefix at which the router was mounted
- The server hostname
- The full query string
- The first route parameter
= It lets a router build links without knowing where it lives.

? Why is `app.locals` unsafe for the current user?
+ It is shared by all requests
- It is cleared after each response
- It only accepts strings
- It is sent to the client automatically
= Concurrent requests would overwrite each other.

? What is the composition root?
+ The one place where dependencies are created and connected
- The first route registered
- The folder holding middleware
- The database primary key
= Everything else receives what it needs.

? Which Express 5 change affects async handlers?
+ A rejected promise is passed to the error handler
- Handlers must be synchronous
- Promises are cancelled after 5 seconds
- Responses are sent when the promise resolves to a value
= Returning a value still sends nothing; you must respond.

@@ 2 Routing and route params
== why
URLs are the most visible and longest lived part of an API. Clients hard-code them, so renaming one later is expensive. A good scheme names things, not actions, uses the path to identify a resource and the query string to shape the answer, and rejects nonsense before any handler has to think about it.

== inside
Express 5 turns each route path into a matcher using `path-to-regexp`. Matched segments appear in `req.params`, already percent-decoded, always as strings (wildcards as arrays of strings). The object has no prototype, so a parameter name can never collide with a built-in property.

Matching is, by default, case-insensitive and tolerant of a trailing slash. Both are settings on a router: `caseSensitive` and `strict`.

`router.param(name, fn)` runs `fn` once per request before any route that captures that name. It is the natural place to validate an identifier and load the record. `router.route(path)` groups several methods for one path.

| Part of URL | Use for | Example |
|---|---|---|
| Path segment | Identity and hierarchy | `/customers/42/invoices` |
| Query string | Filtering, sorting, paging | `?status=open&sort=-due` |
| Header | Metadata about the exchange | `Accept`, `If-Match` |
| Body | The representation being written | JSON document |

In Express 5 the query is parsed by the simple parser: `a=1&a=2` gives an array, and bracket syntax such as `filter[status]=open` stays a literal key unless you set `app.set('query parser', 'extended')`.

> **Note:** Every parameter and query value is untrusted text. `req.params.id + 1` concatenates.

== diagram
type: flow
title: Resolving a parameterised request
- Match: the path pattern captures segments
- Decode: percent escapes are turned back into characters
- Param callback: validate the value and load the record
- Reject: answer 404 early when it cannot exist
- Handler: works with a loaded object

== examples
### What arrives in params and query
The bracket key is not expanded by the default parser.
```js
import express from 'express';
const app = express();
app.get('/customers/:name/invoices', (req, res) => {
  res.json({ params: req.params, query: req.query });
});

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  const r = await fetch(`${base}/customers/Ann%20Lee/invoices?tag=a&tag=b&filter[status]=open`);
  console.log(await r.text());
  server.close();
});
```
```output
{"params":{"name":"Ann Lee"},"query":{"tag":["a","b"],"filter[status]":"open"}}
```

### Loading a record once with router.param
Both routes receive a validated, loaded invoice.
```js
import express from 'express';
const invoices = new Map([[7, { id: 7, status: 'open' }]]);
const router = express.Router();

router.param('id', (req, res, next, raw) => {
  const invoice = /^\d+$/.test(raw) ? invoices.get(Number(raw)) : undefined;
  if (!invoice) return res.status(404).json({ error: 'no such invoice' });
  res.locals.invoice = invoice;
  next();
});
router.route('/:id')
  .get((req, res) => res.json(res.locals.invoice))
  .delete((req, res) => {
    invoices.delete(res.locals.invoice.id);
    res.sendStatus(204);
  });

const app = express();
app.use('/invoices', router);

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}/invoices`;
  for (const [method, id] of [['GET', '7'], ['GET', '7abc'], ['DELETE', '7'], ['GET', '7']]) {
    const r = await fetch(`${base}/${id}`, { method });
    console.log(method, id, r.status);
  }
  server.close();
});
```
```output
GET 7 200
GET 7abc 404
DELETE 7 204
GET 7 404
```

### A safe sort parameter
Only listed fields may be sorted; a leading minus reverses.
```js
function parseSort(value = 'id') {
  if (typeof value !== 'string') return null;
  const descending = value.startsWith('-');
  const field = descending ? value.slice(1) : value;
  return ['id', 'due', 'total'].includes(field) ? { field, descending } : null;
}

console.log(JSON.stringify(parseSort('-due')));
console.log(JSON.stringify(parseSort(undefined)));
console.log(parseSort('password'));
console.log(parseSort(['due', 'id']));
```
```output
{"field":"due","descending":true}
{"field":"id","descending":false}
null
null
```

== fail
**1. `TypeError: Missing parameter name` from a path containing `?` or `*`**
Cause: Express 4 optional and wildcard syntax is rejected by version 5.
Fix: Use braces for optional parts, `/invoices{.:ext}`, and name wildcards, `/*splat`.

**2. `req.query.page = 1` has no effect or throws**
Cause: `req.query` is a read-only getter in Express 5.
Fix: Put parsed values on `res.locals` instead of rewriting the query.

**3. Looking up `req.params.id` in a Map finds nothing**
Cause: The key is a number and the parameter is a string.
Fix: Validate the format, then convert explicitly.

**4. `/Invoices` and `/invoices/` both work although documented as one URL**
Cause: Case and trailing slash are tolerated by default.
Fix: Create routers with `{ caseSensitive: true, strict: true }` if exactness matters.

== practice
Design routes for invoices belonging to customers, including listing, one invoice, and marking one as sent. Implement `router.param` for both ids. It is right when an invoice requested under the wrong customer returns 404, a non-numeric id never reaches a handler, and an unknown sort field returns 400.

== real
Public APIs usually use opaque identifiers with a type prefix, such as `inv_` followed by random characters, so ids cannot be enumerated and are easy to recognise in logs. Nesting is kept shallow: once an invoice has a global id, `/invoices/{id}` is enough. Sorting and filtering are restricted to indexed fields.

== quiz
? What type is `req.params.id` for `/invoices/42` with path `/invoices/:id`?
+ String
- Number
- Array
- Depends on the client header
= Express does not infer types.

? Where does a filter such as only open invoices belong?
+ In the query string
- In a new verb in the path such as /getOpenInvoices
- In a GET request body
- In the Host header
= It shapes a collection without naming a new resource.

? How often does a `router.param` callback run when two routes in the request chain use that parameter?
+ Once for the request
- Once per route
- Once per application start
- Twice
= Its result is shared by the later handlers.

? With default settings, what does `?a[b]=1` produce in Express 5?
+ A key literally named a[b]
- A nested object with b inside a
- A 400 response
- An array with one item
= Nested parsing needs the extended query parser.

? Why prefer opaque random ids in a public API?
+ Clients cannot guess or count other records from them
- They make routes match faster
- Express cannot decode numbers
- They remove the need for authorisation
= Ownership checks are still required.

@@ 3 Middleware chain patterns
== why
An invoicing API applies rules that differ by route: anyone may read the price list, signed-in users may read invoices, only accountants may void one, and writes are limited more tightly than reads. Encoding those differences as small composable middleware keeps the rules visible on the route line itself, where a reviewer can check them.

== inside
Every route accepts any number of functions, or arrays of them. They run left to right, and each either ends the response or calls `next`. Two special forms of `next` matter here. `next('route')` abandons the remaining handlers of the current route and continues with the next matching route. `next('router')` leaves the current router altogether.

In Express 5 a middleware may be an `async` function. A rejection becomes `next(error)`. Success still requires you to call `next()`; returning is not enough.

| Pattern | Shape | Use |
|---|---|---|
| Factory | `requireRole('accountant')` | Configurable rule |
| Array | `const write = [auth, limit, json]` | Reusable stack |
| Conditional wrapper | `unless(path, fn)` | Skip for a few routes |
| Loader | Fetches and stores on `res.locals` | Share a record |
| Around | Sets a listener, then `next()` | Timing and audit |

Scope matters. `app.use(express.json())` parses bodies for every route, including the webhook that needs the raw bytes. Attaching parsers to the routes that need them avoids that.

> **Note:** Middleware added with `router.use` runs for every request entering the router, even ones that will end in 404 there.

== diagram
type: flow
title: Choosing how to continue
- next: go to the following function in the stack
- next route: skip the rest of this route and try the next match
- next router: leave this router entirely
- next with error: jump to error handlers
- respond: end the chain here

== examples
### Skipping to another route
A cached answer is served by the first route; everyone else falls through.
```js
const express = require('express');
const app = express();

app.get('/rates',
  (req, res, next) => (req.query.fresh ? next('route') : next()),
  (req, res) => res.send('cached rates'));
app.get('/rates', (req, res) => res.send('recalculated rates'));

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}/rates`;
  console.log(await (await fetch(base)).text());
  console.log(await (await fetch(`${base}?fresh=1`)).text());
  server.close();
});
```
```output
cached rates
recalculated rates
```

### Rules that read like a policy
Arrays group what writes always need.
```js
import express from 'express';

const signedIn = (req, res, next) => {
  const role = req.get('x-role'); // stands in for real authentication
  if (!role) return res.sendStatus(401);
  res.locals.role = role;
  next();
};
const requireRole = (role) => (req, res, next) =>
  res.locals.role === role ? next() : res.sendStatus(403);

const accountantOnly = [signedIn, requireRole('accountant')];
const app = express();
app.get('/invoices', signedIn, (req, res) => res.send('list'));
app.post('/invoices/:id/void', accountantOnly, (req, res) => res.send('voided'));

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  for (const role of [null, 'clerk', 'accountant']) {
    const headers = role ? { 'x-role': role } : {};
    const a = await fetch(`${base}/invoices`, { headers });
    const b = await fetch(`${base}/invoices/1/void`, { method: 'POST', headers });
    console.log(String(role), a.status, b.status);
  }
  server.close();
});
```
```output
null 401 401
clerk 200 403
accountant 200 200
```

### Keeping raw bytes for a webhook
A payment provider signs the exact bytes, so this route uses a raw parser while the rest use JSON.
```js
import express from 'express';
import { createHmac } from 'node:crypto';
const app = express();

app.post('/webhooks/payments', express.raw({ type: 'application/json' }), (req, res) => {
  const expected = createHmac('sha256', 'whsec').update(req.body).digest('hex');
  res.sendStatus(req.get('x-signature') === expected ? 200 : 400);
});
app.use(express.json());

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/webhooks/payments`;
  const body = '{"paid": true}';
  const good = createHmac('sha256', 'whsec').update(body).digest('hex');
  for (const signature of [good, 'forged']) {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-signature': signature },
      body,
    });
    console.log(r.status);
  }
  server.close();
});
```
```output
200
400
```

In production compare signatures with `timingSafeEqual`, and follow the provider's documented scheme, which often includes a timestamp.

== fail
**1. An async middleware finishes but the request hangs**
Cause: It awaited a lookup and returned without calling `next`.
Fix: Call `next()` after the await; only errors are forwarded automatically.

**2. A webhook signature never matches**
Cause: A global JSON parser consumed the body first, and re-serialising it changes spacing and key order.
Fix: Mount the raw route before the global parser.

**3. A public route started returning 401**
Cause: An authentication middleware was added with `router.use` above it.
Fix: Register public routes first or attach the check per route.

**4. `next() called` twice and `ERR_HTTP_HEADERS_SENT`**
Cause: A branch calls `next` and then continues to another `next` or response.
Fix: Return immediately: `return next()`.

== practice
Define a `write` stack containing authentication, a per-user rate limit and a JSON parser, and apply it to create, update and void. Add an audit middleware that records who did what once the response finishes, only for successful writes. Verify that a rejected request leaves no audit entry.

== real
Mature codebases expose a handful of named stacks so that each route states its policy in one word, and a test walks the route table to assert that no write route lacks authentication. Ordering decisions are commented where they are made, since moving one line can silently open a route.

== quiz
? What does `next('route')` do?
+ Skips the remaining handlers of the current route
- Restarts the route from the first handler
- Redirects the client
- Sends a 404 immediately
= Matching continues with later routes.

? Why mount a webhook's raw parser before `express.json()`?
+ A body stream can be read once and the signature needs the original bytes
- Raw parsers are faster
- JSON parsers reject webhooks
- Express sorts parsers alphabetically
= Parsed and re-serialised JSON is not byte identical.

? An async middleware resolves without calling next or responding. Result?
+ The request stays open
- Express calls next for it
- A 200 is sent
- The error handler runs
= Only rejection is handled for you.

? What does `requireRole('accountant')` return?
+ A middleware function
- A boolean
- A promise of the user
- A router
= The factory captures the role for later requests.

? Which status should a signed-in clerk get on an accountant-only route?
+ 403
- 401
- 400
- 409
= Identity is known; permission is missing.

@@ 4 Body parsing and validation
== why
The body of a write is the riskiest input an API receives: it is large, structured and about to be stored. Parsing turns bytes into a value. Validation decides whether that value is acceptable. Skipping the second step means the database, or a customer's printed invoice, becomes the first thing to notice that a quantity was `-3`.

== inside
`express.json()` reads the request only when the `Content-Type` matches `application/json`. Otherwise it does nothing and, in Express 5, `req.body` stays `undefined`. It inflates compressed bodies, stops at `limit` (100kb by default) and in `strict` mode accepts only objects and arrays. Failures are errors carrying `status` and `type` properties.

| `err.type` | Status | Meaning |
|---|---|---|
| `entity.parse.failed` | 400 | Not valid JSON |
| `entity.too.large` | 413 | Over the limit |
| `encoding.unsupported` | 415 | Unknown compression |
| `charset.unsupported` | 415 | Unknown character set |

Validation is a second, separate layer. A schema library such as `zod` describes the shape once and returns either clean data or a list of problems with their paths. Parse into a new value and use that, never the raw body.

Distinguish three checks: syntax (is it JSON), shape (are the fields and types right) and meaning (does this customer exist, is the due date after the issue date). The last often needs the database and belongs in the service.

> **Note:** Represent money as an integer number of the smallest unit. Binary floating point cannot hold most decimal fractions exactly.

== diagram
type: flow
title: From bytes to trusted data
- Content type: decide whether this parser applies
- Size: stop reading beyond the limit
- Parse: turn text into a value
- Schema: check shape, types and ranges
- Rules: check meaning against stored data
- Use: hand the clean value to the service

== examples
### What the parser does with bad requests
The error handler exposes the machine-readable type.
```js
import express from 'express';
const app = express();
app.post('/invoices', express.json({ limit: '60b' }), (req, res) => {
  res.json({ body: req.body === undefined ? 'undefined' : req.body });
});
app.use((err, req, res, next) => res.status(err.status).json({ type: err.type }));

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/invoices`;
  const send = async (body, type) => {
    const r = await fetch(url, { method: 'POST', headers: { 'content-type': type }, body });
    console.log(r.status, await r.text());
  };
  await send('{"a":1}', 'application/json');
  await send('{"a":1}', 'text/plain');
  await send('{a:1}', 'application/json');
  await send(JSON.stringify({ note: 'x'.repeat(80) }), 'application/json');
  server.close();
});
```
```output
200 {"body":{"a":1}}
200 {"body":"undefined"}
400 {"type":"entity.parse.failed"}
413 {"type":"entity.too.large"}
```

### A schema with field paths
Every problem is reported at once, so a client can fix the form in one pass.
```js
const { z } = require('zod');

const Invoice = z.strictObject({
  customerId: z.string().startsWith('cus_'),
  lines: z.array(z.strictObject({
    description: z.string().min(1),
    qty: z.int().positive(),
    pence: z.int().nonnegative(),
  })).min(1),
});

const result = Invoice.safeParse({
  customerId: '42',
  lines: [{ description: 'Audit', qty: -3, pence: 9.5 }],
});
console.log(result.success);
for (const issue of result.error.issues) console.log(issue.path.join('.'), issue.code);
```
```output
false
customerId invalid_format
lines.0.qty too_small
lines.0.pence invalid_type
```

The issue codes above are those of Zod 4; Zod 3 names some of them differently.

### Validation as middleware
One factory turns any schema into a guard that leaves clean data on `res.locals`.
```js
import express from 'express';
import { z } from 'zod';

const validate = (schema) => (req, res, next) => {
  const result = schema.safeParse(req.body);
  if (!result.success) {
    return res.status(422).json({ fields: result.error.issues.map((i) => i.path.join('.')) });
  }
  res.locals.input = result.data;
  next();
};

const app = express();
const Payment = z.object({ pence: z.int().positive() });
app.post('/payments', express.json(), validate(Payment), (req, res) => {
  res.status(201).json(res.locals.input);
});

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/payments`;
  for (const body of ['{"pence":500,"approved":true}', '{"pence":"500"}']) {
    const r = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body });
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
201 {"pence":500}
422 {"fields":["pence"]}
```

== fail
**1. `TypeError: Cannot destructure property 'lines' of 'req.body' as it is undefined`**
Cause: The request had no matching content type, or no parser is mounted on the route.
Fix: Respond 415 when `req.is('application/json')` is false, and validate the body before destructuring.

**2. `SyntaxError: Unexpected token` shown to clients as an HTML page**
Cause: The parse error reached the default handler.
Fix: Handle `entity.parse.failed` and answer with your JSON error shape.

**3. `PayloadTooLargeError` on a legitimate bulk import**
Cause: The default limit is too small for that one endpoint.
Fix: Give that route its own parser with a higher limit instead of raising it globally.

**4. Totals are off by a penny**
Cause: Prices were added as decimal fractions.
Fix: Store and compute in integer pence and format only for display.

== practice
Write schemas for creating and partially updating an invoice. The update schema must allow any subset but reject unknown fields and `status`. Add a rule that the due date is not before the issue date. It passes when each bad input names the exact field and no unknown key is ever stored.

== real
The same schemas are often used to generate or check the OpenAPI description, so documentation and behaviour cannot drift apart. Limits are set per route, uploads go straight to object storage through signed URLs, and validation failures are counted by field to find confusing parts of the contract.

== quiz
? A JSON parser is mounted and the client sends `text/plain`. What is `req.body` in Express 5?
+ undefined
- An empty object
- The raw string
- null
= The parser skips content types it does not match.

? Which status suits well-formed JSON that breaks a field rule?
+ 422 (or 400, applied consistently)
- 413
- 415
- 500
= The syntax is fine; the content is not acceptable.

? Why use the schema output rather than `req.body`?
+ Unknown fields are removed or rejected and types are known
- req.body is read-only
- The output is encrypted
- It skips the size limit
= Downstream code then relies on a checked shape.

? Why store money as integers of pence?
+ Binary floating point cannot represent many decimal fractions exactly
- JSON cannot hold decimals
- Integers are sorted and decimals are not
- Databases reject fractions
= Small errors accumulate in sums.

? Where should the check that a customer exists live?
+ In the service, which can query storage
- In the JSON parser options
- In the Content-Type header
- In the route path
= Meaning checks need data, not only shape.

@@ 5 Error handling middleware
== why
To a client program, an error response is as much part of the API as a success. It has to decide whether to fix its request, ask the user, retry later or give up, and it can only do that if the status is honest and the body is consistent. Error handling middleware is the single place where internal failures are translated into that public language.

== inside
An error handler takes four parameters. Once any code calls `next(err)`, Express walks forward looking only for functions of that arity. A handler may respond or pass the error on with `next(err)`, so handlers can be chained: one to translate library errors, one to log, one to respond. Routers may have their own, which run before the application's.

RFC 9457 defines a standard body for HTTP errors, with the media type `application/problem+json` and the members `type`, `title`, `status`, `detail` and `instance`, plus any extensions you add.

| Situation | Status | Client should |
|---|---|---|
| Malformed or invalid request | 400 or 422 | Change the request |
| Not signed in | 401 | Authenticate |
| Not allowed | 403 | Stop |
| Stale version | 412 | Fetch again, then retry |
| State conflict | 409 | Resolve the conflict |
| Too many requests | 429 | Wait, honouring `Retry-After` |
| Server fault | 500 | Retry later if safe |

> **Note:** If `res.headersSent` is true, the status can no longer change. Pass the error to `next` and let Express tear the connection down, so the client does not mistake a truncated body for a complete one.

== diagram
type: flow
title: A chain of error handlers
- Source: parser, route or service raises an error
- Translate: map library errors to domain errors
- Record: log with request id and stack
- Present: build a problem document
- Fallback: anything unrecognised becomes a plain 500

== examples
### Problem details for domain errors
Each error type has a stable identifier that clients can branch on.
```js
import express from 'express';
const app = express();

class Problem extends Error {
  constructor(status, slug, title, extra = {}) {
    super(title);
    this.body = { type: `https://api.example.com/problems/${slug}`, title, status, ...extra };
  }
}

app.post('/invoices/:id/void', (req, res) => {
  throw new Problem(409, 'invoice-paid', 'A paid invoice cannot be voided', { invoiceId: req.params.id });
});
app.use((err, req, res, next) => {
  res.status(err.body.status).type('application/problem+json').send(JSON.stringify(err.body));
});

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/invoices/9/void`, { method: 'POST' });
  console.log(r.status, r.headers.get('content-type'));
  const body = await r.json();
  console.log(body.type);
  console.log(body.title, body.invoiceId);
  server.close();
});
```
```output
409 application/problem+json; charset=utf-8
https://api.example.com/problems/invoice-paid
A paid invoice cannot be voided 9
```

### Translate first, respond second
A storage error code becomes a conflict. Everything unknown stays private.
```js
import express from 'express';
const app = express();

app.post('/customers/:email', async (req) => {
  if (req.params.email === 'taken') throw Object.assign(new Error('duplicate key'), { code: '23505' });
  throw new Error('connection string postgres://admin:pw@db');
});

app.use((err, req, res, next) => {
  if (err.code === '23505') return next({ status: 409, title: 'Already exists', cause: err });
  next(err);
});
app.use((err, req, res, next) => {
  const status = err.status || 500;
  console.log('log:', (err.cause || err).message.split(' ')[0]);
  res.status(status).json({ status, title: status === 500 ? 'Internal error' : err.title });
});

const server = app.listen(0, async () => {
  for (const email of ['taken', 'new']) {
    const r = await fetch(`http://127.0.0.1:${server.address().port}/customers/${email}`, { method: 'POST' });
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
log: duplicate
409 {"status":409,"title":"Already exists"}
log: connection
500 {"status":500,"title":"Internal error"}
```

The code `23505` is PostgreSQL's unique violation.

### Unmatched routes use the same format
A final ordinary middleware turns a miss into your own 404.
```js
import express from 'express';
const app = express();
app.use((req, res) => {
  res.status(404).json({ status: 404, title: 'No route', method: req.method, path: req.path });
});

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/invoice`, { method: 'PUT' });
  console.log(r.status, await r.text());
  server.close();
});
```
```output
404 {"status":404,"title":"No route","method":"PUT","path":"/invoice"}
```

== fail
**1. `TypeError: res.status is not a function` inside the error handler**
Cause: Only three parameters were declared, so Express treats it as normal middleware and the names are shifted.
Fix: Declare all four parameters.

**2. Validation errors come back as 500**
Cause: The handler ignores `err.status` set by libraries.
Fix: Honour it for 4xx values and default the rest to 500.

**3. `RangeError` or `TypeError` mentioning an invalid status code**
Cause: `res.status` received something that is not an integer from 100 to 999, such as a string error code.
Fix: Map internal codes to numeric statuses explicitly.

**4. The handler itself throws and the client gets HTML**
Cause: It assumed every error has a particular property.
Fix: Treat the input as unknown, with defaults for each field.

== practice
List every failure your invoice routes can produce and give each a problem type. Implement the translator and presenter as two handlers. Then throw a string, `throw 'oops'`, and confirm the client still receives a well-formed 500. Document the types in a table a client developer could use.

== real
Problem types are published with the API documentation and never reused for a different meaning. The response carries the request id in `instance` or an extension member so that a support ticket leads straight to the log line. Teams alert on 5xx rate and review any 500 as a bug, including the ones that turn out to deserve a 4xx.

== quiz
? A client sends a change based on an outdated version and you use conditional requests. Which status?
+ 412 Precondition Failed
- 401
- 404
- 301
= The If-Match condition did not hold.

? Which content type does RFC 9457 define for JSON problem documents?
+ application/problem+json
- application/error
- text/problem
- application/json-error
= Clients can recognise it regardless of status.

? How does Express know that a function handles errors?
+ It declares four parameters
- It is named errorHandler
- It is registered with app.error
- It returns a status
= There is no separate registration method.

? Why should an error handler call `next(err)` when headers were already sent?
+ Express can then close the connection so the truncation is visible
- It resends the headers
- It retries the route
- It converts the response to JSON
= A new status is impossible by then.

? What should a 500 body contain?
+ A generic title and a reference the client can quote
- The stack trace
- The database connection string
- The full request headers
= Detail belongs in your logs.

@@ 6 Authentication and sessions
== why
An invoicing product has people using a browser and programs using keys, and each needs a way to prove identity on every request, because HTTP itself remembers nothing. A session does that for browsers: after login the server issues a hard-to-guess value in a cookie and looks it up next time. Unlike a self-contained token, a server-side session can be ended the moment an account is disabled.

== inside
After verifying a password, the server creates a random session id, stores `id -> { userId, expiry }`, and sends `Set-Cookie`. The browser returns the cookie automatically. Each request looks up the record.

| Cookie attribute | Effect |
|---|---|
| `HttpOnly` | Page scripts cannot read it |
| `Secure` | Sent only over HTTPS |
| `SameSite=Lax` | Not sent on most cross-site requests |
| `Max-Age` | Lifetime in seconds |
| `Path` | Which URLs receive it |

Because browsers attach cookies on their own, another site can try to make a logged-in user's browser send a request. This is cross-site request forgery. `SameSite` blocks much of it; a CSRF token or a check of the `Origin` header covers more. API keys in an `Authorization` header are not attached automatically and do not share this risk.

The session id must change at login. Keeping the id from before login allows session fixation, where an attacker plants an id and waits for the victim to authenticate it.

> **Note:** The usual library is `express-session`. Its default in-memory store is meant for development only: it leaks memory and is not shared between processes.

== diagram
type: flow
title: A browser session from login to logout
- Login: verify the password against a salted slow hash
- Create: generate a fresh random id and store the session
- Cookie: send the id with protective attributes
- Request: the browser returns it and the server looks it up
- Authorise: check what this user may do
- Logout: delete the server record and expire the cookie

== examples
### The cookie that Express sends
`res.cookie` takes milliseconds for `maxAge`; the header carries seconds. The `Expires` date is left out of the printout because it changes.
```js
import express from 'express';
const app = express();
app.post('/login', (req, res) => {
  res.cookie('sid', 'abc123', { httpOnly: true, secure: true, sameSite: 'lax', maxAge: 3_600_000 });
  res.sendStatus(204);
});

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/login`, { method: 'POST' });
  const parts = r.headers.getSetCookie()[0].split('; ');
  console.log(parts.filter((p) => !p.startsWith('Expires')).join(' | '));
  server.close();
});
```
```output
sid=abc123 | Max-Age=3600 | Path=/ | HttpOnly | Secure | SameSite=Lax
```

### A complete session cycle
The store is a Map so that revocation is visible.
```js
import express from 'express';
import { randomBytes } from 'node:crypto';
const sessions = new Map();
const app = express();

const readSid = (req) => /(?:^|; )sid=([a-f0-9]+)/.exec(req.get('cookie') || '')?.[1];
app.post('/login', (req, res) => {
  const sid = randomBytes(32).toString('hex');
  sessions.set(sid, { user: 'dana' });
  res.cookie('sid', sid, { httpOnly: true }).sendStatus(204);
});
app.get('/me', (req, res) => {
  const session = sessions.get(readSid(req));
  res.status(session ? 200 : 401).send(session ? session.user : 'sign in');
});
app.post('/logout', (req, res) => {
  sessions.delete(readSid(req));
  res.clearCookie('sid').sendStatus(204);
});

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  const login = await fetch(`${base}/login`, { method: 'POST' });
  const cookie = login.headers.getSetCookie()[0].split(';')[0];
  const me = async () => {
    const r = await fetch(`${base}/me`, { headers: { cookie } });
    console.log(r.status, await r.text());
  };
  await me();
  await fetch(`${base}/logout`, { method: 'POST', headers: { cookie } });
  await me();
  server.close();
});
```
```output
200 dana
401 sign in
```

### The same with express-session
This needs `express-session` and a shared store such as `connect-redis`, so no output is shown. `regenerate` issues a new id at login.
```js
const session = require('express-session');

app.use(session({
  secret: process.env.SESSION_SECRET,
  resave: false,
  saveUninitialized: false,
  store: redisStore, // created elsewhere from a Redis client
  cookie: { httpOnly: true, secure: true, sameSite: 'lax', maxAge: 3_600_000 },
}));

app.post('/login', async (req, res, next) => {
  const user = await verifyPassword(req.body);
  if (!user) return res.sendStatus(401);
  req.session.regenerate((err) => {
    if (err) return next(err);
    req.session.userId = user.id;
    res.sendStatus(204);
  });
});
```

== fail
**1. Login succeeds but the next request is unauthenticated**
Cause: A `Secure` cookie over plain HTTP, or behind a proxy that terminates TLS without `trust proxy` set, so the cookie is never set.
Fix: Use HTTPS and configure `app.set('trust proxy', 1)` to match your proxy.

**2. `Warning: connect.session() MemoryStore is not designed for a production environment`**
Cause: No store was configured.
Fix: Provide a shared store backed by Redis or a database.

**3. The browser does not send the cookie from your front end on another origin**
Cause: `fetch` omits credentials across origins by default.
Fix: Use `credentials: 'include'`, allow that exact origin with `Access-Control-Allow-Credentials: true`, and choose `SameSite` deliberately.

**4. Logout leaves the old cookie usable**
Cause: Only the browser cookie was cleared.
Fix: Delete the server-side record too.

== practice
Add expiry to the session example: each record stores an expiry time, `/me` rejects and deletes expired ones, and a clock function is injected so you can test it. Then add a "sign out everywhere" route. It works when two cookies for one user both stop working after it.

== real
Products commonly use cookie sessions for the web interface and hashed API keys for integrations, with the key shown once at creation. Sessions have both an idle and an absolute lifetime, are listed for the user to revoke, and sensitive actions such as changing bank details require the password or a second factor again.

== quiz
? What does `HttpOnly` protect against?
+ Page scripts reading the cookie
- The cookie travelling over HTTP
- Requests from other sites
- Database theft
= Secure and SameSite address the other two transport and origin concerns.

? Why issue a new session id at login?
+ To defeat session fixation
- To shorten the cookie
- To refresh the password hash
- To enable caching
= An id known before login must not become authenticated.

? Why are cookie sessions exposed to CSRF while bearer headers are not?
+ Browsers attach cookies automatically
- Cookies are unencrypted and headers are encrypted
- Headers cannot be stolen
- Cookies are stored on the server
= Another site can trigger the request but cannot add your header.

? How do you end a server-side session immediately?
+ Delete its record from the store
- Wait for the client to forget it
- Change the response status
- Rename the cookie in code
= The next lookup then fails.

? `res.cookie` is given `maxAge: 60000`. What lifetime results?
+ 60 seconds
- 60000 seconds
- 60 milliseconds
- The browser session only
= Express takes milliseconds and writes seconds.

@@ 7 REST API design
== why
Two APIs can expose the same invoices and feel completely different to use. In a well-designed one a developer can guess the next URL, knows whether a call is safe to repeat, and pages through ten thousand records without missing any. REST gives the vocabulary: resources identified by URLs, a small set of methods with defined meanings, and representations exchanged between them.

== inside
The method semantics come from the HTTP specification, and infrastructure relies on them: caches store GET responses, clients retry idempotent requests.

| Method | Safe | Idempotent | Typical success |
|---|---|---|---|
| GET | Yes | Yes | 200 |
| POST | No | No | 201 with `Location` |
| PUT | No | Yes | 200 or 204 |
| PATCH | No | Not guaranteed | 200 |
| DELETE | No | Yes | 204 |

Idempotent describes the effect on the server, not the response: a second DELETE may answer 404 and still be idempotent.

Paging by offset (`?page=3`) shifts when rows are inserted, so items repeat or vanish. Cursor paging says "after this item" and stays stable. Conditional requests use an `ETag`: a client revalidates with `If-None-Match` and receives 304 with no body, or protects an update with `If-Match` and receives 412 if someone else changed the record. Express generates weak ETags for `res.send` by default, but checking `If-Match` is your job.

> **Note:** Actions that are not plain updates, such as sending an invoice, are usually modelled as a sub-resource: `POST /invoices/{id}/deliveries`. It keeps history and reads naturally.

== diagram
type: map
title: Decisions in one resource design
center: Invoice resource
- Identity: a stable URL per invoice
- Methods: each with its HTTP meaning
- Representation: named fields with clear units
- Collections: filtering, sorting and cursor paging
- Concurrency: ETag with If-Match
- Evolution: additive changes and versioning

== examples
### Create, then follow the Location header
The server tells the client where the new resource lives.
```js
import express from 'express';
const invoices = [];
const app = express();
app.post('/invoices', express.json(), (req, res) => {
  const invoice = { id: `inv_${invoices.length + 1}`, pence: req.body.pence };
  invoices.push(invoice);
  res.status(201).location(`/invoices/${invoice.id}`).json(invoice);
});
app.get('/invoices/:id', (req, res) => {
  const found = invoices.find((i) => i.id === req.params.id);
  found ? res.json(found) : res.sendStatus(404);
});

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  const made = await fetch(`${base}/invoices`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: '{"pence":1200}',
  });
  console.log(made.status, made.headers.get('location'));
  console.log(await (await fetch(base + made.headers.get('location'))).text());
  server.close();
});
```
```output
201 /invoices/inv_1
{"id":"inv_1","pence":1200}
```

### Cursor paging that survives inserts
A new item arrives between the two page requests and nothing is repeated.
```js
let ids = [50, 40, 30, 20, 10]; // newest first

function page(after, limit = 2) {
  const rest = after === undefined ? ids : ids.filter((id) => id < after);
  const data = rest.slice(0, limit);
  return { data, next: rest.length > limit ? data[data.length - 1] : null };
}

const first = page();
ids = [60, ...ids];
const second = page(first.next);
console.log(JSON.stringify(first));
console.log(JSON.stringify(second));
console.log('offset page 2 would be', JSON.stringify(ids.slice(2, 4)));
```
```output
{"data":[50,40],"next":40}
{"data":[30,20],"next":20}
offset page 2 would be [40,30]
```

### Revalidating with an ETag
`node:http` is used here because `fetch` adds `Cache-Control: no-cache` when you set conditional headers yourself, which makes Express skip the 304.
```js
import express from 'express';
import http from 'node:http';
const app = express();
app.get('/invoices/1', (req, res) => res.json({ id: 1, status: 'open' }));

const server = app.listen(0, () => {
  const url = `http://127.0.0.1:${server.address().port}/invoices/1`;
  const get = (headers) => new Promise((resolve) => {
    http.get(url, { headers, agent: false }, (res) => {
      let body = '';
      res.on('data', (c) => (body += c));
      res.on('end', () => resolve({ status: res.statusCode, etag: res.headers.etag, body }));
    });
  });
  (async () => {
    const first = await get({});
    console.log(first.status, first.etag.startsWith('W/'), first.body.length);
    const second = await get({ 'if-none-match': first.etag });
    console.log(second.status, second.body.length);
    server.close();
  })();
});
```
```output
200 true 24
304 0
```

== fail
**1. A retried POST creates two invoices**
Cause: POST is not idempotent and the first response was lost.
Fix: Accept an `Idempotency-Key` header and return the stored result for a repeat.

**2. Two editors overwrite each other**
Cause: Updates are applied without checking the version the editor saw.
Fix: Require `If-Match` with the current ETag and answer 412 when it differs, or 428 when it is missing.

**3. Records appear twice while paging**
Cause: Offset paging over data that is changing.
Fix: Page by a unique ordered key and return an opaque cursor.

**4. A crawler or prefetcher deletes data**
Cause: A state change was exposed as GET.
Fix: Use POST or DELETE; GET must be safe.

== practice
Write the endpoint table for invoices, payments and customers: method, URL, success status, error statuses and whether a retry is safe. Then implement `PUT` with `If-Match` on a version number. Two clients reading version 1 and both writing must produce one success and one 412.

== real
Larger organisations keep a written API style guide covering naming, timestamps in RFC 3339 form, money representation, paging and error shape, and lint OpenAPI files against it in CI. Versions are introduced rarely; old ones get a published retirement date and usage is measured before removal.

== quiz
? Which method is idempotent but not safe?
+ DELETE
- GET
- POST
- None can be
= Repeating it leaves the same state, yet it changes state.

? Why does cursor paging avoid repeats when rows are inserted?
+ It asks for items after a specific key, not after a count
- It locks the table
- It loads all rows first
- It disables inserts during paging
= New rows do not shift the position of a key.

? What does 304 Not Modified tell the client?
+ Its cached representation is still current
- The update was rejected
- The resource was deleted
- It must log in again
= The server sends no body.

? What should accompany a 201 response?
+ A Location header pointing at the new resource
- A Retry-After header
- A redirect status as well
- An empty Content-Type
= The client learns the identity of what it created.

? Which URL best models sending an invoice by email?
+ POST /invoices/{id}/deliveries
- GET /sendInvoice?id=1
- DELETE /invoices/{id}/unsent
- POST /invoiceSender/run
= The delivery is a thing that can be listed later.

@@ 8 Testing with supertest
== why
An API's behaviour is its statuses, headers and bodies, so the most direct test sends requests and checks those. `supertest` is a library that does this against an Express app without you choosing a port or managing the server. Tests written this way survive internal refactoring and fail when the contract changes, which is exactly when you want to hear about it.

== inside
`request(app)` accepts an Express app (or any request handler or server). If the server is not listening, supertest binds it to an ephemeral port, sends a real HTTP request and closes it afterwards. The chain is lazy: nothing is sent until you `await` it or call `.end`. `request.agent(app)` keeps cookies between calls, which is how session flows are tested.

| Call | Checks or sets |
|---|---|
| `.set(name, value)` | A request header |
| `.send(object)` | A JSON body |
| `.query(object)` | Query string values |
| `.expect(201)` | Status |
| `.expect('Content-Type', /json/)` | A response header |
| `agent` | Cookies across requests |

supertest supplies requests and simple expectations. The runner (Jest, Mocha or `node:test`) supplies structure and richer assertions.

> **Note:** Assert on the status explicitly in every case. A test that only inspects `res.body.items` can pass against an error response whose body happens to satisfy it.

== diagram
type: flow
title: What happens in request(app)
- Wrap: supertest creates a server around the app
- Listen: it binds a free local port
- Send: the chained request goes over real HTTP
- Handle: the whole middleware stack runs
- Assert: expectations are checked in order
- Close: the temporary server is shut down

== examples
### A contract test with supertest
This needs `npm install -D supertest` and a runner, so there is no output block.
```js
const test = require('node:test');
const assert = require('node:assert/strict');
const request = require('supertest');
const { createApp } = require('../app');

test('creating an invoice', async (t) => {
  const app = createApp({ invoices: new Map() });

  await t.test('returns 201 and a location', async () => {
    const res = await request(app)
      .post('/invoices')
      .send({ lines: [{ pence: 100, qty: 1 }] })
      .expect(201)
      .expect('Content-Type', /json/);
    assert.match(res.headers.location, /^\/invoices\//);
  });

  await t.test('rejects an empty invoice', async () => {
    await request(app).post('/invoices').send({ lines: [] }).expect(422);
  });
});
```

### The idea in twenty lines
A small helper of the same kind makes clear there is no magic.
```js
import express from 'express';
import assert from 'node:assert/strict';

async function call(app, method, path, body) {
  const server = app.listen(0);
  await new Promise((r) => server.once('listening', r));
  try {
    const res = await fetch(`http://127.0.0.1:${server.address().port}${path}`, {
      method,
      headers: body && { 'content-type': 'application/json' },
      body: body && JSON.stringify(body),
    });
    return { status: res.status, body: await res.json() };
  } finally {
    server.close();
  }
}

const app = express();
app.post('/invoices', express.json(), (req, res) => {
  if (!req.body.lines.length) return res.status(422).json({ title: 'no lines' });
  res.status(201).json({ id: 'inv_1' });
});

(async () => {
  const ok = await call(app, 'POST', '/invoices', { lines: [1] });
  assert.deepEqual(ok, { status: 201, body: { id: 'inv_1' } });
  const bad = await call(app, 'POST', '/invoices', { lines: [] });
  assert.equal(bad.status, 422);
  console.log('2 checks passed');
})();
```
```output
2 checks passed
```

### Sweeping the authorisation matrix
A table of cases is easier to review than many copied tests.
```js
import express from 'express';
const app = express();
app.delete('/invoices/:id', (req, res) => {
  const role = req.get('x-role');
  if (!role) return res.sendStatus(401);
  res.sendStatus(role === 'admin' ? 204 : 403);
});

const cases = [[undefined, 401], ['clerk', 403], ['admin', 204]];

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/invoices/1`;
  for (const [role, expected] of cases) {
    const headers = role ? { 'x-role': role } : {};
    const { status } = await fetch(url, { method: 'DELETE', headers });
    console.log(status === expected ? 'ok' : 'FAIL', role ?? 'anonymous', status);
  }
  server.close();
});
```
```output
ok anonymous 401
ok clerk 403
ok admin 204
```

== fail
**1. `Error: expected 201 "Created", got 415 "Unsupported Media Type"`**
Cause: The body was sent as a string without the content type the route requires.
Fix: Pass an object to `.send`, or set the header explicitly.

**2. A test passes even though the route is broken**
Cause: The request chain was not awaited or returned, so the test ended first.
Fix: `await` every chain.

**3. Session tests always receive 401**
Cause: Each `request(app)` call starts with no cookies, or the cookie is `Secure` while the test uses HTTP.
Fix: Use one `request.agent(app)` and configure secure cookies per environment.

**4. The test run hangs at the end**
Cause: The app module opened a database connection or started an interval on import.
Fix: Create those in the entry file and close them in a teardown hook.

== practice
Write a table-driven test for one route covering every status it can return, including 415 and 413. Then change the success status in the handler. Exactly the success cases should fail, with a message that shows expected and actual values.

== real
Contract tests run on every change, often alongside a check that responses match the OpenAPI schema. A smaller set runs against a real database in a container. Some teams add consumer-driven contract tests, where each client publishes the fields it relies on and the provider verifies them before release.

== quiz
? Do you need to call `app.listen` before `request(app)`?
+ No, supertest binds an ephemeral port itself
- Yes, always on port 3000
- Only for GET requests
- Only when using node:test
= It accepts the app directly.

? When is a supertest request actually sent?
+ When the chain is awaited or ended
- As soon as get or post is called
- When the file is imported
- After all tests are defined
= The chain collects settings first.

? What is `request.agent` for?
+ Keeping cookies across several requests
- Running tests in parallel
- Mocking the database
- Faking the clock
= It behaves like one client session.

? Why test through HTTP rather than call the handler with fake objects?
+ Routing, parsing and error handling are exercised as in production
- Handlers cannot be imported
- It is the only way to check arithmetic
- Fake objects are not allowed in Node
= Mocks of req and res tend to drift from reality.

? Which assertion is most important to make first?
+ The status code
- The response time
- The header order
- The server port
= It frames everything else.

@@ 9 Production hardening
== why
An API that behaves well in development can fail quickly in public. Clients are slow or hostile, payloads are unexpected, and the process is restarted in the middle of work. Hardening means setting explicit limits everywhere a resource could be exhausted, and removing the defaults that reveal more than necessary.

== inside
Each limit protects one resource. Without it, the default is often "as much as the client wants".

| Resource | Setting | Where |
|---|---|---|
| Body size | `limit` | Body parser |
| Header arrival | `server.headersTimeout` | HTTP server |
| Whole request | `server.requestTimeout` | HTTP server |
| Idle connections | `server.keepAliveTimeout` | HTTP server |
| Requests per client | Rate limiter | Middleware or gateway |
| Page size | Maximum `limit` value | Your query validation |

`app.listen` returns the Node `http.Server`, so those timeouts are set on the return value. Set `NODE_ENV=production`, which makes the default error handler omit stack traces and lets Express cache view templates. Disable the `X-Powered-By` header. Configure `trust proxy` with the exact number of hops or addresses, since `req.ip` and `req.secure` depend on it.

In Express 5, `app.listen` reports a startup failure such as a busy port to its callback as an argument, so check it.

> **Note:** A limit that is never tested is a guess. Send the oversized request and confirm the status.

== diagram
type: layers
title: Limits from the outside in
- Gateway: TLS, connection caps and coarse rate limits
- Server timeouts: cut off slow or silent clients
- Parser limits: cap bytes held in memory
- Validation caps: bound array lengths and page sizes
- Dependency deadlines: stop waiting on slow backends
- Pool size: bound concurrent database work

== examples
### Checking a startup failure
The second server asks for a port that is already taken. The callback receives the error.
```js
const express = require('express');
const app = express();

const first = app.listen(0, () => {
  app.listen(first.address().port, (error) => {
    console.log(error ? error.code : 'listening');
    first.close();
  });
});
```
```output
EADDRINUSE
```

### Capping what a client may ask for
A huge page size is clamped and nonsense is rejected.
```js
import express from 'express';
const app = express();
app.disable('x-powered-by');

app.get('/invoices', (req, res) => {
  const raw = req.query.limit ?? '20';
  if (typeof raw !== 'string' || !/^\d{1,6}$/.test(raw) || raw === '0') {
    return res.status(400).json({ error: 'limit must be a positive integer' });
  }
  res.json({ limit: Math.min(Number(raw), 100) });
});

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}/invoices`;
  for (const q of ['', '?limit=500', '?limit=-1', '?limit=1&limit=2']) {
    const r = await fetch(base + q);
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
200 {"limit":20}
200 {"limit":100}
400 {"error":"limit must be a positive integer"}
400 {"error":"limit must be a positive integer"}
```

### A request deadline for slow handlers
The middleware answers 503 if the handler is too slow, and the handler checks before replying late.
```js
import express from 'express';
const app = express();

const deadline = (ms) => (req, res, next) => {
  const timer = setTimeout(() => res.status(503).json({ error: 'timed out' }), ms);
  res.on('close', () => clearTimeout(timer));
  next();
};

app.get('/report', deadline(20), (req, res) => {
  setTimeout(() => {
    if (res.headersSent) return console.log('late result dropped');
    res.send('report');
  }, 60);
});

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/report`);
  console.log(r.status, await r.text());
  setTimeout(() => server.close(), 80);
});
```
```output
503 {"error":"timed out"}
late result dropped
```

This stops the client waiting, not the work. Pass an abort signal to the slow operation to stop that too.

== fail
**1. Clients see `502` from the proxy now and then on idle connections**
Cause: Node closed a keep-alive connection just as the proxy reused it.
Fix: Set `keepAliveTimeout` longer than the proxy's idle timeout, and keep `headersTimeout` above it.

**2. Stack traces appear in public responses**
Cause: `NODE_ENV` is not `production` and the default error handler answered.
Fix: Set it in the deployment and supply your own handler.

**3. `ERR_ERL_UNEXPECTED_X_FORWARDED_FOR` or wrong client addresses with a rate limiter**
Cause: A proxy adds `X-Forwarded-For` but `trust proxy` is not configured.
Fix: Set it to match the real number of proxies.

**4. Memory grows during large exports**
Cause: The whole result set is serialised in one response.
Fix: Page the export or stream it, and run very large ones as background jobs.

== practice
Write a `harden(server, app)` function that applies your limits, then a script that attacks each one: an oversized body, a page size of a million, a repeated parameter and a slow handler. Record the status for each. It passes when the process stays up and every answer is a deliberate 4xx or 503.

== real
A gateway usually enforces coarse limits while the service enforces business limits it alone understands, such as invoices per batch. Limits are documented for clients and returned in headers where useful. Dependency updates and a vulnerability scan run on a schedule, and Express itself is upgraded promptly when security releases appear.

== quiz
? Where is `requestTimeout` configured for an Express app?
+ On the HTTP server returned by app.listen
- With app.set on the application
- Inside express.json options
- In package.json
= Express uses Node's server underneath.

? Why clamp a page size on the server?
+ A client could otherwise request enough rows to exhaust resources
- HTTP limits responses to 100 items
- JSON arrays have a maximum length of 100
- Clients cannot send numbers
= Never rely on the client to be reasonable.

? A deadline middleware answers 503. What happens to the handler's work?
+ It continues unless it is cancelled separately
- It is killed by Express
- It restarts from the beginning
- It moves to another process
= Responding does not abort running code.

? What does `NODE_ENV=production` change in the default error handler?
+ The response omits the stack trace
- Errors are no longer logged anywhere
- All errors become 200
- Requests are retried
= The status is still derived from the error.

? Which setting affects what `req.ip` returns behind a proxy?
+ trust proxy
- json spaces
- case sensitive routing
- strict routing
= It decides whether forwarded headers are believed.

@@ 10 Enterprise Node APIs
== why
When dozens of teams publish APIs, inconsistency becomes a cost: each client learns a new error shape, paging style and authentication scheme. An enterprise API is one that fits a shared set of rules, can be discovered from its description, changes without surprising anyone and can be traced when it misbehaves. Much of that is agreement, supported by a little code.

== inside
The API description, usually OpenAPI, is the shared artifact. It drives documentation, client generation, mocks and automated compatibility checks. A change is breaking if a client that worked before could now fail.

| Change | Breaking |
|---|---|
| New optional request field | No |
| New response field | No, if clients ignore unknown fields |
| New required request field | Yes |
| Removing or renaming a response field | Yes |
| Tighter validation | Yes |
| New enum value in a response | Often |

A gateway typically handles TLS, coarse authentication, quotas and routing. The service still authorises each object, because only it knows ownership. Trace context travels in the W3C `traceparent` header, which carries a version, a 32 hex digit trace id, a 16 hex digit parent id and flags, so a request can be followed across services.

Retirement is a process: announce, mark responses (the `Sunset` header gives the date a resource stops responding), measure remaining callers, contact them, then remove.

> **Note:** Tenant isolation must be enforced in the data access layer, so that no route can forget it.

== diagram
type: map
title: Platform concerns around an API
center: Invoicing API
- Description: OpenAPI as the reviewed contract
- Gateway: identity, quotas and routing
- Tenancy: every query scoped to one organisation
- Tracing: context propagated between services
- Lifecycle: versioning, deprecation and retirement
- Governance: shared style rules checked in CI

== examples
### Scoping every query to a tenant
The repository is created for one tenant, so a handler cannot ask for another's data.
```js
const rows = [
  { tenant: 'acme', id: 'inv_1' },
  { tenant: 'globex', id: 'inv_2' },
];

const repoFor = (tenant) => Object.freeze({
  list: () => rows.filter((r) => r.tenant === tenant).map((r) => r.id),
  find: (id) => rows.find((r) => r.tenant === tenant && r.id === id),
});

const acme = repoFor('acme');
console.log(acme.list().join());
console.log(acme.find('inv_2'));
```
```output
inv_1
undefined
```

### Propagating trace context
The service keeps the trace id, makes a new span id and passes both onward. A fixed id replaces the random one here.
```js
import express from 'express';
const app = express();

app.get('/invoices', (req, res) => {
  const match = /^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$/.exec(req.get('traceparent') || '');
  if (!match) return res.status(200).json({ trace: null });
  const [, traceId, parentId, flags] = match;
  res.json({ trace: traceId, parent: parentId, outgoing: `00-${traceId}-b7ad6b7169203331-${flags}` });
});

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/invoices`;
  const traceparent = '00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01';
  const { outgoing } = await (await fetch(url, { headers: { traceparent } })).json();
  console.log(outgoing);
  console.log(await (await fetch(url)).text());
  server.close();
});
```
```output
00-4bf92f3577b34da6a3ce929d0e0e4736-b7ad6b7169203331-01
{"trace":null}
```

In real services use an OpenTelemetry library, which does this for you.

### Detecting a breaking change
A tiny comparison of two response schemas shows what a CI check does.
```js
const before = { id: 'string', total: 'number', status: 'string' };
const after = { id: 'string', total: 'string', currency: 'string' };

for (const [field, type] of Object.entries(before)) {
  if (!(field in after)) console.log('BREAKING removed', field);
  else if (after[field] !== type) console.log('BREAKING retyped', field);
}
for (const field of Object.keys(after)) {
  if (!(field in before)) console.log('added', field);
}
```
```output
BREAKING retyped total
BREAKING removed status
added currency
```

== fail
**1. Documentation says one thing and the API does another**
Cause: The description is written by hand and never verified.
Fix: Validate requests and responses against it in tests, or generate it from the schemas the code uses.

**2. A tenant sees another tenant's invoice through a new endpoint**
Cause: Each query adds the tenant filter itself and one forgot.
Fix: Give handlers only a repository already bound to the tenant.

**3. A small release breaks a partner integration**
Cause: Validation became stricter or an enum gained a value.
Fix: Run a compatibility diff in CI and treat both as versioned changes.

**4. A trace stops at your service**
Cause: Outgoing calls do not forward `traceparent`.
Fix: Instrument the HTTP client with the tracing library so propagation is automatic.

== practice
Write an OpenAPI description for two invoice operations, then deliberately make three changes: one additive and two breaking. State for each which client would fail and how. Implement a `Sunset` header on the old endpoint and a log line counting which caller still uses it.

== real
A platform team provides a service template with authentication, problem responses, logging, tracing and health routes already wired, plus a lint ruleset for API descriptions. New APIs get a design review before code. A service catalogue records owner, on-call rota and consumers, which is what makes retiring a version possible at all.

== quiz
? Which change can break a client that worked before?
+ Making an optional request field required
- Adding an optional response field
- Adding a new endpoint
- Improving response time
= Old requests would now be rejected.

? Why must the service authorise even behind a gateway?
+ Only the service knows who owns each record
- Gateways cannot use HTTPS
- The gateway forgets the user
- Services cannot trust HTTP
= Coarse checks at the edge do not cover object access.

? What stays the same as a request crosses services under W3C trace context?
+ The trace id
- The parent span id
- The server port
- The response body
= Each hop creates its own span within one trace.

? What is the purpose of the Sunset header?
+ To state when a resource is expected to stop responding
- To set a cache lifetime
- To close idle connections
- To schedule server restarts
= It gives clients a machine-readable date.

? Where is tenant isolation safest?
+ In the data access layer, applied to every query
- In the front end
- In each route, remembered by the author
- In the documentation
= A structural rule cannot be skipped by accident.
