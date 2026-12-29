reading: The Node.js API reference at nodejs.org and the Express documentation at expressjs.com.

@@ 1 Event loop and modules
== why
This course builds one service from start to finish: a parcel tracking API. Before the first route, two decisions shape everything that follows. The first is how work is scheduled, because a tracking service spends its time waiting for carriers and databases. The second is how the code is divided into files, so that the service can be started in production and loaded in a test without opening a network port by accident.

The event loop is Node's scheduler. It lets one thread keep many parcels' lookups in progress at once, provided no single handler hogs that thread.

== inside
Node runs your synchronous code first. After that the loop cycles through phases: expired timers, pending system callbacks, polling for input and output, `setImmediate` callbacks (the check phase) and close callbacks. Between individual callbacks Node empties two priority queues, first `process.nextTick`, then promise continuations.

| Queue or phase | Fed by | When it runs |
|---|---|---|
| nextTick queue | `process.nextTick` | Right after the current operation |
| Promise microtasks | `then`, `await` | After the nextTick queue |
| Timers | `setTimeout`, `setInterval` | When the delay has elapsed |
| Poll | Sockets and file operations | When data is ready |
| Check | `setImmediate` | After poll |

For module layout, the rule that pays off is to separate building the application from starting it. `app.js` creates the Express application and exports it. `server.js` imports it, reads the port and calls `listen`. Tests import `app.js` and listen on a free port of their own.

> **Note:** In the main script, whether `setTimeout(fn, 0)` or `setImmediate(fn)` runs first is not guaranteed. Inside an input or output callback, `setImmediate` always runs first.

== diagram
type: flow
title: One turn around the event loop
- Timers: run callbacks whose delay has passed
- Pending: run certain deferred system callbacks
- Poll: collect finished input and output and run their callbacks
- Check: run setImmediate callbacks
- Close: run close handlers such as a socket closing
- Repeat: continue while anything is still pending

== examples
### Predicting the order
Read the script, write your guess, then compare.
```js
console.log('sync start');
setTimeout(() => console.log('timeout'), 0);
Promise.resolve().then(() => console.log('promise'));
process.nextTick(() => console.log('nextTick'));
console.log('sync end');
```
```output
sync start
sync end
nextTick
promise
timeout
```

### Inside an input callback
Reading a file puts you in the poll phase, so the check phase comes next.
```js
const fs = require('node:fs');

fs.readFile(__filename, () => {
  setTimeout(() => console.log('timeout'), 0);
  setImmediate(() => console.log('immediate'));
});
```
```output
immediate
timeout
```

### Splitting the app from the server
Here both halves sit in one script so it can run, with comments showing where each would live. The store is loaded once because modules are cached.
```js
import express from 'express';

// app.js
function createApp(parcels) {
  const app = express();
  app.get('/parcels/:code', (req, res) => {
    const status = parcels.get(req.params.code);
    if (!status) return res.status(404).json({ error: 'unknown parcel' });
    res.json({ code: req.params.code, status });
  });
  return app;
}

// server.js (or a test)
const app = createApp(new Map([['PK1', 'in transit']]));
const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  for (const code of ['PK1', 'PK2']) {
    const r = await fetch(`${base}/parcels/${code}`);
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
200 {"code":"PK1","status":"in transit"}
404 {"error":"unknown parcel"}
```

== fail
**1. A `nextTick` loop freezes the server**
Cause: A function schedules itself with `process.nextTick` forever, and that queue is drained completely before the loop advances.
Fix: Use `setImmediate` for repeated background work so that input and output can run in between.

**2. `Error: listen EADDRINUSE` as soon as tests start**
Cause: Importing the application module also calls `listen` on a fixed port.
Fix: Export the app without listening and keep `listen` in `server.js`.

**3. `TypeError: createApp is not a function`**
Cause: The export and the import disagree, for example `module.exports = createApp` imported with braces.
Fix: Match them: `module.exports = { createApp }` with `const { createApp } = require('./app')`.

**4. A circular require leaves an import as an empty object**
Cause: `routes.js` requires `app.js`, which requires `routes.js`.
Fix: Pass dependencies in as arguments, so the router never needs to import the app.

== practice
Create `app.js`, `server.js` and `store.js` for the parcel service. `createApp` must receive the store. Then write a throwaway script that imports `createApp`, passes a different store and calls it on port 0. It works when no file except `server.js` calls `listen` and both entry points run without port conflicts.

== real
Services pass their dependencies (store, logger, clock, carrier client) into a factory, which makes tests trivial and keeps startup order explicit. Production entry points also register signal handlers and report unhandled errors. Teams watch event loop delay as a health metric, since a rising value means some synchronous work has crept into a request path.

== quiz
? Which runs first after the current synchronous code finishes?
+ A process.nextTick callback
- A zero delay timeout
- A setImmediate callback
- A file read callback
= The nextTick queue is processed before promises and before any loop phase.

? Why export the app without calling listen?
+ Tests and other entry points can start it on their own port
- Express cannot listen from a module
- listen may only be called once per machine
- It makes routes faster
= Construction and startup are separate concerns.

? Inside a file read callback, which fires first?
+ setImmediate
- setTimeout with zero delay
- Whichever was registered first
- They fire together
= The check phase follows poll directly; timers wait for the next turn.

? What stops one slow synchronous handler from delaying others?
+ Nothing; it delays them all
- The event loop preempts it after a time slice
- Express runs each request on a new thread
- Promises move it to another core
= There is no preemption of JavaScript on the main thread.

? A module is required by three route files. How often does its top-level code run?
+ Once
- Three times
- Once per request
- Never until a route is called
= The first load is cached and reused.

@@ 2 Express routing
== why
The parcel service needs addresses: list parcels, fetch one, record a scan. Routing is the table that connects a method and a path to the function that handles it. Kept in one file it soon becomes unreadable, so Express offers routers, small self-contained route tables that are mounted under a prefix.

== inside
An Express application holds a stack of layers, in registration order. Each layer has a path pattern and, for routes, a method. For every request Express walks the stack from the top, skipping layers that do not match, and runs the first that does. If that handler calls `next()`, the walk continues from there. If nothing responds, the final handler answers 404.

A router is such a stack of its own. Mounting it with `app.use('/parcels', router)` strips the prefix before the router sees the path.

| Syntax in Express 5 | Matches | Value |
|---|---|---|
| `/parcels/:code` | One segment | `req.params.code` |
| `/files/*splat` | One or more segments | Array of segments |
| `/report{.:format}` | With or without the extension | `req.params.format` if present |
| `/report/:year/:month` | Two segments | Two named values |

Express 5 compiles paths with a newer version of `path-to-regexp`. A bare `*`, a `?` suffix and inline regular expression groups that worked in Express 4 are no longer accepted.

> **Note:** A router does not see parameters from its parent path unless it is created with `express.Router({ mergeParams: true })`.

== diagram
type: flow
title: Matching a request against the layer stack
- Request: method and path arrive
- App stack: layers are checked in registration order
- Mount: a prefix match hands over to the router with the prefix removed
- Route: method and pattern must both match
- Handler: responds or calls next
- Final handler: answers 404 when nothing responded

== examples
### A router for parcels
The router owns the paths below `/parcels` and knows nothing about the prefix.
```js
import express from 'express';
const parcels = express.Router();
parcels.get('/', (req, res) => res.json(['PK1', 'PK2']));
parcels.get('/:code', (req, res) => res.json({ code: req.params.code }));

const app = express();
app.use('/parcels', parcels);

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  for (const path of ['/parcels', '/parcels/PK9', '/parcel']) {
    const r = await fetch(base + path);
    console.log(path, r.status, r.ok ? await r.text() : 'not found');
  }
  server.close();
});
```
```output
/parcels 200 ["PK1","PK2"]
/parcels/PK9 200 {"code":"PK9"}
/parcel 404 not found
```

### Order decides the winner
A specific path must be registered before a parameter that would also match it.
```js
const express = require('express');
const app = express();
app.get('/parcels/:code', (req, res) => res.send(`parcel ${req.params.code}`));
app.get('/parcels/stats', (req, res) => res.send('statistics'));
app.get('/v2/parcels/stats', (req, res) => res.send('statistics'));
app.get('/v2/parcels/:code', (req, res) => res.send(`parcel ${req.params.code}`));

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  console.log(await (await fetch(`${base}/parcels/stats`)).text());
  console.log(await (await fetch(`${base}/v2/parcels/stats`)).text());
  server.close();
});
```
```output
parcel stats
statistics
```

### Nested resources and optional parts
Scans belong to a parcel, so the child router merges the parent's parameter.
```js
import express from 'express';
const scans = express.Router({ mergeParams: true });
scans.post('/', (req, res) => res.status(201).json({ parcel: req.params.code }));

const app = express();
app.use('/parcels/:code/scans', scans);
app.get('/labels/*splat', (req, res) => res.json(req.params.splat));
app.get('/manifest{.:format}', (req, res) => res.send(req.params.format || 'html'));

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  const show = async (path, method = 'GET') => {
    const r = await fetch(base + path, { method });
    console.log(r.status, await r.text());
  };
  await show('/parcels/PK1/scans', 'POST');
  await show('/labels/2026/12/PK1.pdf');
  await show('/manifest');
  await show('/manifest.csv');
  server.close();
});
```
```output
201 {"parcel":"PK1"}
200 ["2026","12","PK1.pdf"]
200 html
200 csv
```

== fail
**1. `TypeError: Missing parameter name` when the app starts**
Cause: A path written for Express 4, such as `app.get('*', ...)`, is not valid in Express 5.
Fix: Name the wildcard: `/*splat`, or `/{*splat}` if it must match the root too.

**2. `req.params.code` is `undefined` inside a child router**
Cause: The parameter is in the mount path and the router does not merge parent parameters.
Fix: Create it with `express.Router({ mergeParams: true })`.

**3. `/parcels/stats` returns a parcel called stats**
Cause: The parameter route was registered first.
Fix: Register literal paths before parameterised ones.

**4. `TypeError: argument handler must be a function`**
Cause: A handler import is `undefined`, usually a misspelled export name.
Fix: Log the import and check it matches the module's exports.

== practice
Build a router with list, fetch, create and delete for parcels over a `Map`, plus the nested scans router. Add a `/parcels/stats` route. It is right when stats returns counts, an unknown code returns 404, and deleting twice gives 204 then 404.

== real
Projects group files by feature: each feature folder holds a router, its handlers and its data access. A version prefix such as `/api/v1` is applied once, at mount time. Unmatched requests are caught by a final middleware that returns the same JSON error shape as everything else, and route patterns (not raw URLs) are used as labels in metrics so that each parcel code does not become its own series.

== quiz
? A router is mounted at `/parcels`. A request arrives for `/parcels/PK1`. What path does the router match?
+ /PK1
- /parcels/PK1
- PK1 without a slash
- /
= The mount prefix is removed.

? Two routes both match a request and the first sends a response. What happens to the second?
+ It does not run
- It runs after the response
- It overrides the first
- Express throws at startup
= Matching continues only if next is called.

? In Express 5, what does a named wildcard give you in `req.params`?
+ An array of path segments
- A single string containing the whole URL
- A regular expression object
- Nothing, wildcards are removed
= Join the array if you need the original text.

? Which option lets a child router read a parameter from its mount path?
+ mergeParams
- strict
- caseSensitive
- nested
= Without it the child gets only its own parameters.

? A request matches a path but no registered method. What does Express send by default?
+ 404
- 500
- 200 with an empty body
- 302
= There is no automatic 405; you add it yourself if you want it.

@@ 3 Middleware patterns
== why
Every parcel request needs the same chores: an id for the logs, a timing measurement, a check of the caller's key, a parsed body. Copying those lines into each handler guarantees that one handler will forget one. Middleware lets you write each chore once, as a function with a single job, and arrange them in the order the service requires.

== inside
A middleware receives `req`, `res` and `next`. It has three honest choices: respond and stop, call `next()` to pass control on, or call `next(error)` to jump to error handling. Code after `next()` runs immediately, when the downstream synchronous part returns, not when the response has been sent. To act on the finished response, listen for the `finish` event on `res`.

| Level | Registered with | Applies to |
|---|---|---|
| Application | `app.use` | Every request below the path |
| Router | `router.use` | Requests reaching that router |
| Route | `app.get(path, a, b, handler)` | One method and path |
| Error | A function with four parameters | Errors passed along the chain |

A factory, a function that returns middleware, is how you configure one: `requireKey(keys)`, `express.json({ limit: '10kb' })`. Data for later steps goes on `res.locals`, which lives exactly as long as one request.

> **Note:** Express decides whether a function is an error handler by counting its declared parameters. An error handler must list all four, even if it never uses `next`.

== diagram
type: layers
title: The parcel service request pipeline
- Request id: tag the request so every log line can be joined
- Timing: start a clock and report when the response finishes
- API key: reject unknown callers before doing any work
- JSON parser: read the body for routes that need it
- Route handler: the business logic
- Error handler: one place that turns errors into responses

== examples
### Order of execution
The log shows the chain going in and coming back.
```js
import express from 'express';
const app = express();
const step = (name) => (req, res, next) => {
  console.log('in', name);
  next();
  console.log('out', name);
};
app.use(step('id'), step('auth'));
app.get('/', (req, res) => {
  console.log('handler');
  res.send('ok');
});

const server = app.listen(0, async () => {
  await (await fetch(`http://127.0.0.1:${server.address().port}/`)).text();
  server.close();
});
```
```output
in id
in auth
handler
out auth
out id
```

### A configurable key check
The factory receives the allowed keys and remembers the caller for later steps.
```js
import express from 'express';

const requireKey = (keys) => (req, res, next) => {
  const carrier = keys.get(req.get('x-api-key'));
  if (!carrier) return res.status(401).json({ error: 'unknown key' });
  res.locals.carrier = carrier;
  next();
};

const app = express();
app.post('/scans', requireKey(new Map([['k-north', 'north']])), (req, res) => {
  res.status(201).json({ scannedBy: res.locals.carrier });
});

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/scans`;
  for (const key of ['k-north', 'wrong']) {
    const r = await fetch(url, { method: 'POST', headers: { 'x-api-key': key } });
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
201 {"scannedBy":"north"}
401 {"error":"unknown key"}
```

### Logging what actually happened
The status is only known once the response has finished.
```js
import express from 'express';
const app = express();
let logged;
const done = new Promise((resolve) => (logged = resolve));

app.use((req, res, next) => {
  res.on('finish', () => {
    console.log(req.method, req.originalUrl, res.statusCode);
    logged();
  });
  next();
});
app.delete('/parcels/:code', (req, res) => res.sendStatus(204));

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/parcels/PK1`;
  await fetch(url, { method: 'DELETE' });
  await done;
  server.close();
});
```
```output
DELETE /parcels/PK1 204
```

== fail
**1. Requests hang with no response and no error**
Cause: A middleware neither responded nor called `next`.
Fix: Check each branch, including early `if` paths, ends in one of the two.

**2. `Error [ERR_HTTP_HEADERS_SENT]`**
Cause: A middleware called `next()` after sending a response, so a later handler sent another.
Fix: Write `return res.status(...)...` and do not call `next` after responding.

**3. `TypeError: app.use() requires a middleware function`**
Cause: A factory was passed without being called, or a called middleware was passed as its result.
Fix: Use `app.use(express.json())` for factories and `app.use(logger)` for plain middleware.

**4. The logged status is always 200**
Cause: The log line runs right after `next()`, before the response is decided.
Fix: Log from the `finish` event.

== practice
Write `requestId`, which reuses an incoming `X-Request-Id` header or creates one with `crypto.randomUUID()`, stores it in `res.locals` and sets it on the response. Mount it first. You have it when a supplied id is echoed back, a missing one is generated, and a 401 from the key check still carries the header.

== real
A production chain typically holds request id, structured logging, security headers, rate limiting, authentication, body parsing, routes, a not-found handler and the error handler. Teams keep each in its own file with its own test, pass configuration through factories, and avoid middleware that queries the database for every request when only a few routes need the result.

== quiz
? When does code placed after `next()` run?
+ When the downstream call returns, which may be before the response is sent
- Only after the client has received the response
- Never
- Before the downstream middleware
= next is an ordinary function call; asynchronous work inside it is not awaited.

? How does Express recognise an error handler?
+ By its four declared parameters
- By its function name
- By being registered first
- By returning a promise
= The arity is the signal.

? Where should per-request data such as the caller identity live?
+ res.locals
- A module-level variable
- process.env
- app.locals
= Module variables and app.locals are shared by all requests.

? Why place the key check before the JSON parser?
+ Unauthorised bodies are never read or parsed
- Parsers cannot run after authentication
- It changes the response format
- Express requires headers to be parsed last
= Cheap rejection comes first.

? What does `app.use(requireKey)` do if `requireKey` is a factory?
+ Registers the factory itself as middleware, so requests misbehave
- Calls the factory with the allowed keys automatically
- Skips authentication safely
- Raises a compile error
= Express will pass req, res and next to the factory, which is not what it expects.

@@ 4 Error handling
== why
The parcel service will meet missing parcels, malformed input, carrier timeouts and plain bugs. Without a plan, each is handled differently in each route: some leak stack traces, some return 200 with an error message, some never answer. A single error path gives clients a predictable shape and gives operators the detail they need in the logs.

== inside
When a handler throws, or in Express 5 returns a promise that rejects, Express skips the remaining normal middleware and looks for the next error handler, the four-parameter kind. Calling `next(err)` does the same explicitly. Errors thrown later, inside a callback such as a timer, happen outside the handler's call and promise, so Express cannot see them.

If no handler of yours responds, the built-in one uses `err.status` or `err.statusCode`, defaults to 500, and includes the stack trace unless `NODE_ENV` is `production`.

| Kind | Example | Status | Tell the client |
|---|---|---|---|
| Invalid input | Missing code | 400 | What to fix |
| Missing thing | Unknown parcel | 404 | That it is absent |
| Conflict | Duplicate scan | 409 | Why it clashes |
| Dependency failure | Carrier timeout | 502 or 504 | That it can be retried |
| Bug | Undefined property | 500 | Nothing internal |

A small class holding a status and a stable code lets handlers simply throw, leaving formatting to one function.

> **Note:** If headers have already been sent, for instance halfway through streaming a report, an error handler cannot send a new status. Call `next(err)` and Express closes the connection.

== diagram
type: flow
title: The route an error takes
- Throw: a handler throws or a returned promise rejects
- Capture: Express passes the error to next
- Skip: ordinary middleware is bypassed
- Classify: the error handler reads status and code
- Log: full detail is recorded on the server
- Respond: the client receives a safe, consistent body

== examples
### Rejections are caught in Express 5
No `try` block and no wrapper function is needed.
```js
import express from 'express';
const app = express();
app.get('/parcels/:code', async (req, res) => {
  throw new Error(`carrier lookup failed for ${req.params.code}`);
});
app.use((err, req, res, next) => {
  res.status(502).json({ error: err.message });
});

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/parcels/PK1`);
  console.log(r.status, await r.text());
  server.close();
});
```
```output
502 {"error":"carrier lookup failed for PK1"}
```

### One error class, one formatter
Known errors reveal their message; unknown ones do not.
```js
import express from 'express';

class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    Object.assign(this, { status, code });
  }
}

const app = express();
app.get('/known', () => {
  throw new ApiError(404, 'parcel_not_found', 'No parcel with that code');
});
app.get('/bug', () => {
  const parcel = undefined;
  return parcel.status;
});
app.use((err, req, res, next) => {
  const known = err instanceof ApiError;
  res.status(known ? err.status : 500).json({
    code: known ? err.code : 'internal_error',
    message: known ? err.message : 'Something went wrong',
  });
});

const server = app.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  for (const path of ['/known', '/bug']) {
    const r = await fetch(base + path);
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
404 {"code":"parcel_not_found","message":"No parcel with that code"}
500 {"code":"internal_error","message":"Something went wrong"}
```

### Turning a carrier timeout into a 504
The original failure is kept as `cause` for the logs while the client sees a short answer.
```js
import express from 'express';
import { setTimeout as sleep } from 'node:timers/promises';

async function askCarrier(signal) {
  await sleep(1000, undefined, { signal });
}

const app = express();
app.get('/eta', async (req, res) => {
  try {
    await askCarrier(AbortSignal.timeout(20));
    res.send('tomorrow');
  } catch (cause) {
    throw Object.assign(new Error('Carrier did not answer', { cause }), { status: 504 });
  }
});
app.use((err, req, res, next) => {
  console.log('log:', err.message, '<-', err.cause.name);
  res.status(err.status).send(err.message);
});

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/eta`);
  console.log(r.status, await r.text());
  server.close();
});
```
```output
log: Carrier did not answer <- AbortError
504 Carrier did not answer
```

== fail
**1. The process crashes with the error thrown inside `setTimeout` or an event callback**
Cause: The throw happens after the handler returned, so nothing is waiting to catch it.
Fix: Wrap the callback in a promise and await it, or catch inside it and call `next(err)`.

**2. Your error handler never runs**
Cause: It declares three parameters, or it was registered before the routes.
Fix: Declare `(err, req, res, next)` and register it last.

**3. Responses expose file paths and stack frames**
Cause: The default handler is in use with `NODE_ENV` unset.
Fix: Set `NODE_ENV=production` and provide your own handler.

**4. A missing parcel returns 500**
Cause: The lookup returned `undefined` and the next line read a property of it.
Fix: Check for absence and throw a 404 error explicitly.

== practice
Add `ApiError` to the service with a JSON shape of `code`, `message` and `requestId`. Make unknown routes produce the same shape. Force a bug in one handler. It passes when every failure has that shape, the 500 response says nothing about internals, and the server log contains the stack.

== real
Errors are logged once, at the boundary, with request id, route and cause chain, and sent to an error tracker that groups repeats. Error codes are documented as part of the API because clients branch on them. Alerts are tied to the rate of 5xx responses, while 4xx are watched for sudden changes that point to a broken client.

== quiz
? Which failure will Express 5 forward to the error handler without extra code?
+ A rejected promise returned by an async route handler
- A throw inside a setTimeout callback that nobody awaits
- An error event from an unrelated stream with no listener
- A rejection from a promise the handler started but did not await or return
= Express only sees what is thrown or what the returned promise reports.

? Why should a bug return a generic message?
+ Internal details can help an attacker and mean nothing to the client
- Error messages cannot be serialised
- Status 500 forbids a body
- Clients ignore bodies on errors
= Keep detail in the logs.

? Where must the error handler be registered?
+ After the routes it should cover
- Before all routes
- In the listen callback
- On the process object
= Express searches forward in the stack from where the error happened.

? What should happen if an error occurs after half the response was sent?
+ Delegate to next(err) so the connection is closed
- Send a new 500 status
- Restart the server
- Ignore it
= The status line has already gone.

? What does the `cause` option preserve?
+ The underlying error that led to the new one
- The HTTP status of the response
- The request body
- The retry count
= It keeps the chain for diagnosis.

@@ 5 Authentication JWT
== why
Carrier staff sign in once and then post scans all day. The server could look up a session on every request, or it could hand out a signed statement: "this is user 17, a courier, valid until five o'clock". A JSON Web Token is that statement. Any instance holding the key can check it without a database, which suits a service that runs as several copies.

The price is that a token stays valid until it expires, even if the account is disabled a minute after issue.

== inside
A token is three base64url parts joined by dots: header, payload and signature. The header names the algorithm. The payload holds claims such as `sub` (who), `exp` (expiry in seconds since 1970), `iss` and `aud`. The signature is computed over the first two parts. With HS256 it is an HMAC using a shared secret; with RS256 or ES256 it is made with a private key and checked with a public one.

| Check | Question | If skipped |
|---|---|---|
| Signature | Was it made with our key? | Anyone can invent a user |
| Algorithm | Is it the one we expect? | Algorithm confusion attacks |
| `exp` | Is it still current? | Stolen tokens live forever |
| `aud` and `iss` | Was it meant for us? | A token from another service is accepted |

Encoding is not encryption. Anyone who holds the token can read the payload.

> **Note:** Use a maintained library in real services. The code below shows the mechanism so that you know what the library is checking.

== diagram
type: flow
title: Life of an access token
- Login: the client sends credentials once
- Issue: the server signs claims with a short expiry
- Send: each request carries the token in the Authorization header
- Verify: signature and claims are checked
- Attach: the identity is stored for later steps
- Renew: a longer-lived refresh token obtains a new access token

== examples
### Signing and reading a token
The same inputs always give the same token, so the output is stable.
```js
const { createHmac } = require('node:crypto');

const b64 = (obj) => Buffer.from(JSON.stringify(obj)).toString('base64url');

function sign(payload, secret) {
  const body = `${b64({ alg: 'HS256', typ: 'JWT' })}.${b64(payload)}`;
  return `${body}.${createHmac('sha256', secret).update(body).digest('base64url')}`;
}

const token = sign({ sub: '17', role: 'courier' }, 'demo-secret');
console.log(token.split('.').length);
console.log(Buffer.from(token.split('.')[1], 'base64url').toString());
```
```output
3
{"sub":"17","role":"courier"}
```

### Verifying properly
The comparison takes constant time, the algorithm is fixed by the server and expiry is checked.
```js
const { createHmac, timingSafeEqual } = require('node:crypto');

const b64 = (obj) => Buffer.from(JSON.stringify(obj)).toString('base64url');
const mac = (body, secret) => createHmac('sha256', secret).update(body).digest();
const sign = (p, s) => {
  const body = `${b64({ alg: 'HS256' })}.${b64(p)}`;
  return `${body}.${mac(body, s).toString('base64url')}`;
};

function verify(token, secret, nowSeconds) {
  const [h, p, sig] = token.split('.');
  const expected = mac(`${h}.${p}`, secret);
  const given = Buffer.from(sig || '', 'base64url');
  if (given.length !== expected.length || !timingSafeEqual(given, expected)) throw new Error('bad signature');
  const claims = JSON.parse(Buffer.from(p, 'base64url'));
  if (claims.exp <= nowSeconds) throw new Error('expired');
  return claims;
}

const token = sign({ sub: '17', role: 'courier', exp: 2000 }, 'demo-secret');
console.log(verify(token, 'demo-secret', 1000).sub);

const [h, , s] = token.split('.');
const forged = `${h}.${b64({ sub: '17', role: 'admin', exp: 2000 })}.${s}`;
for (const [t, now] of [[forged, 1000], [token, 3000]]) {
  try {
    verify(t, 'demo-secret', now);
  } catch (e) {
    console.log(e.message);
  }
}
```
```output
17
bad signature
expired
```

### The same with a library, in middleware
This needs `npm install jsonwebtoken`, so there is no output block. The `algorithms` list is stated explicitly.
```js
const jwt = require('jsonwebtoken');

function authenticate(req, res, next) {
  const [scheme, token] = (req.get('authorization') || '').split(' ');
  if (scheme !== 'Bearer' || !token) return res.status(401).json({ error: 'missing token' });
  try {
    res.locals.user = jwt.verify(token, process.env.JWT_SECRET, {
      algorithms: ['HS256'],
      audience: 'parcel-api',
    });
    next();
  } catch (err) {
    res.status(401).json({ error: err.name === 'TokenExpiredError' ? 'token expired' : 'invalid token' });
  }
}
```

== fail
**1. `JsonWebTokenError: invalid signature`**
Cause: The verifying key differs from the signing key, often because one environment has a different secret.
Fix: Check both sides load the same value, without stray quotes or newlines.

**2. `TokenExpiredError: jwt expired` sooner or later than planned**
Cause: `exp` was set in milliseconds or the server clocks disagree.
Fix: Use seconds, let the library set it with `expiresIn`, keep clocks synchronised.

**3. `JsonWebTokenError: jwt malformed`**
Cause: The whole header value, including the word Bearer, was passed to `verify`.
Fix: Split the header and pass only the token.

**4. `Error: secretOrPrivateKey must have a value`**
Cause: The environment variable is not set when signing.
Fix: Validate configuration at startup.

== practice
Add `/login` (with a hard-coded user and a `crypto.scrypt` password hash) and protect `POST /scans`, allowing only the courier role. Try no token, a modified payload, an expired token and a customer's token. It is correct when these give 401, 401, 401 and 403.

== real
Access tokens live for minutes; refresh tokens are stored server side so they can be revoked and are rotated on each use. Browser clients usually receive tokens in `HttpOnly`, `Secure` cookies, which keeps scripts from reading them but calls for CSRF protection. Services with several verifiers use asymmetric keys, publish the public ones and include a key id so that keys can be rotated.

== quiz
? Who can read the payload of a signed JWT?
+ Anyone who has the token
- Only the server with the secret
- Only the user it names
- Nobody, it is encrypted
= Signing protects integrity, not secrecy.

? A user is banned. Their token expires in one hour. With stateless verification, what happens?
+ The token keeps working until it expires
- It stops at once
- The signature becomes invalid
- The library looks up the ban
= Revocation needs server-side state.

? Why pass an explicit algorithms list?
+ The server, not the token, decides which algorithm is acceptable
- It makes signing faster
- Without it tokens cannot expire
- It encrypts the header
= Trusting the token header enables confusion attacks.

? Which status fits a valid token whose user lacks permission?
+ 403
- 401
- 404 always
- 500
= 401 means identity is missing or invalid; 403 means identity is known and not allowed.

? What is the role of a refresh token?
+ To obtain new short-lived access tokens without logging in again
- To replace the signature
- To store the password safely
- To encrypt request bodies
= It can be long-lived because the server can revoke it.

@@ 6 Database drivers
== why
The parcel data must survive a restart. A driver is the library that speaks a database's network protocol: it opens connections, sends queries and converts rows into JavaScript values. Using one well comes down to three habits: reuse connections, never build queries by joining strings, and group related writes into transactions.

== inside
Opening a connection means a TCP handshake, usually TLS, and authentication. Doing that for each request is slow and the database has a fixed connection limit. A pool keeps a few connections open, lends one per query, and queues callers when all are busy.

A parameterised query sends the SQL text and the values separately. The database parses the statement with placeholders, then binds the values as data, so a value can never change the meaning of the statement.

| Operation | PostgreSQL with `pg` | Note |
|---|---|---|
| Placeholder | `$1`, `$2` | MySQL drivers use `?` |
| One-off query | `pool.query(text, values)` | Borrows and returns for you |
| Transaction | `pool.connect()` then `client.query` | Must use one connection |
| Return a connection | `client.release()` | In a `finally` block |

A transaction belongs to a connection. Sending `BEGIN` through `pool.query` and the inserts through further `pool.query` calls may use three different connections.

> **Note:** Placeholders stand for values only. Table and column names cannot be parameterised; choose them from a fixed list in code.

== diagram
type: flow
title: A query through a connection pool
- Request: a handler asks the pool to run a query
- Borrow: an idle connection is taken or the caller waits
- Send: SQL text and values travel separately
- Execute: the database plans and runs the statement
- Rows: results are converted to JavaScript objects
- Release: the connection returns to the pool

== examples
### Why string building is dangerous
No database is needed to see the statement change shape.
```js
const code = "PK1' OR '1'='1";
const unsafe = `SELECT * FROM parcels WHERE code = '${code}'`;
const safe = { text: 'SELECT * FROM parcels WHERE code = $1', values: [code] };

console.log(unsafe);
console.log(safe.text);
console.log(safe.values.length);
```
```output
SELECT * FROM parcels WHERE code = 'PK1' OR '1'='1'
SELECT * FROM parcels WHERE code = $1
1
```

### A pool in miniature
Two connections, three callers. The third waits for a release.
```js
function createPool(size) {
  const idle = Array.from({ length: size }, (_, i) => `conn${i + 1}`);
  const waiting = [];
  return {
    acquire: () => new Promise((resolve) => (idle.length ? resolve(idle.shift()) : waiting.push(resolve))),
    release: (c) => (waiting.length ? waiting.shift()(c) : idle.push(c)),
  };
}

const pool = createPool(2);
async function query(name, ms) {
  const conn = await pool.acquire();
  console.log(name, 'got', conn);
  await new Promise((r) => setTimeout(r, ms));
  pool.release(conn);
}

Promise.all([query('a', 40), query('b', 10), query('c', 10)]).then(() => console.log('all done'));
```
```output
a got conn1
b got conn2
c got conn2
all done
```

### A transaction with pg
This needs `npm install pg` and a running PostgreSQL, so it has no output block. Both writes happen or neither does.
```js
const { Pool } = require('pg');
const pool = new Pool({ connectionString: process.env.DATABASE_URL, max: 10 });

async function recordScan(code, location) {
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    const { rowCount } = await client.query(
      'UPDATE parcels SET last_location = $2 WHERE code = $1', [code, location]);
    if (rowCount === 0) throw Object.assign(new Error('unknown parcel'), { status: 404 });
    await client.query('INSERT INTO scans (code, location) VALUES ($1, $2)', [code, location]);
    await client.query('COMMIT');
  } catch (err) {
    await client.query('ROLLBACK');
    throw err;
  } finally {
    client.release();
  }
}
```

== fail
**1. `connect ECONNREFUSED 127.0.0.1:5432`**
Cause: No database is listening at that address. In containers, `localhost` means the container itself.
Fix: Start the database and use its service hostname.

**2. `password authentication failed for user "parcel"`**
Cause: The credentials in the connection string do not match the database role.
Fix: Check the variable in the running process and URL-encode special characters in the password.

**3. `sorry, too many clients already`**
Cause: Pool sizes multiplied by the number of instances exceed the server limit, or a new pool is created per request.
Fix: Create one pool per process and size it against the total, or put a connection pooler in front.

**4. The service stops answering after a few errors**
Cause: A connection borrowed with `pool.connect` was never released on the failure path.
Fix: Release in `finally`, and set a connection timeout so exhaustion surfaces as an error.

== practice
Replace the in-memory store with a repository object exposing `find(code)` and `recordScan(code, location)`. Write an in-memory implementation and a `pg` one with the same methods. Routes must not change when you swap them. It is done when the same request script passes against both.

== real
Schema changes are versioned migration files applied by the deploy pipeline. Queries have statement timeouts, slow ones are logged, and indexes are chosen from real query plans. Some teams use a query builder or ORM for routine work and drop to SQL for complex reports; either way the parameter and transaction rules still apply.

== quiz
? Why does a parameterised query stop SQL injection?
+ Values are bound as data after the statement text is fixed
- The driver deletes quotation marks
- The database rejects long strings
- Values are encrypted before sending
= The input can never become part of the syntax.

? Why must a transaction use a single client from the pool?
+ Transaction state belongs to one database connection
- The pool allows one query per process
- COMMIT only works on the first connection opened
- Clients are faster than pools
= Another connection knows nothing about your BEGIN.

? Ten instances each have a pool of 20 and the database allows 100 connections. What happens under load?
+ Some connection attempts are refused
- The database raises its limit
- The pools share one set of connections
- Queries become faster
= The product, 200, exceeds the limit.

? Which part of a query cannot be supplied through a placeholder?
+ A column name in ORDER BY
- A string compared in WHERE
- A number in LIMIT
- A date being inserted
= Identifiers are syntax, so pick them from an allow list.

? Where does releasing a borrowed connection belong?
+ In a finally block
- Only after a successful COMMIT
- In the error handler middleware
- Never, the pool reclaims it on response
= It must happen on success and failure alike.

@@ 7 Testing with Jest
== why
The parcel service now has routes, authentication and a database. Checking it by hand after each change takes longer every week and misses things. Automated tests at the HTTP level exercise the real middleware chain: the same parsing, authentication and error handling a client meets. Because the app is built by a factory, tests can give it a fake store and a fixed clock.

== inside
Jest runs each test file in its own environment, and hooks frame each test: `beforeAll` and `afterAll` once per file, `beforeEach` and `afterEach` around every test. An HTTP test starts the app on a free port (or lets the `supertest` library do that), sends a request and asserts on status and body.

| Level | What is real | What it catches |
|---|---|---|
| Unit | One function | Logic mistakes |
| Integration | App, middleware, fake store | Wiring and contract mistakes |
| End to end | Deployed service and database | Configuration and SQL mistakes |

Most value for effort in an API comes from the middle row: fast enough to run constantly, realistic enough to catch a route registered in the wrong order.

Keep tests independent. Each should create the data it needs, so that running one alone gives the same result as running them all.

> **Note:** Assert on what a client can observe (status, body, headers, stored effects), not on which internal function was called. Refactoring should not break the suite.

== diagram
type: flow
title: An integration test of one route
- Arrange: build the app with a fake store and test keys
- Act: send a real HTTP request to it
- Chain: middleware, router and handler all run
- Assert response: check status and body
- Assert effect: inspect the fake store
- Clean up: close the server and discard state

== examples
### Jest with supertest
This needs `npm install -D jest supertest`, so there is no output block. `createApp` is the factory from earlier in the course.
```js
const request = require('supertest');
const { createApp } = require('./app');

describe('POST /parcels/:code/scans', () => {
  let store, app;
  beforeEach(() => {
    store = new Map([['PK1', { scans: [] }]]);
    app = createApp({ store, keys: new Map([['test-key', 'north']]) });
  });

  test('records a scan', async () => {
    await request(app)
      .post('/parcels/PK1/scans')
      .set('x-api-key', 'test-key')
      .send({ location: 'Leeds' })
      .expect(201);
    expect(store.get('PK1').scans).toEqual(['Leeds']);
  });

  test('rejects a caller without a key', async () => {
    await request(app).post('/parcels/PK1/scans').send({ location: 'Leeds' }).expect(401);
  });
});
```

### The same checks with only Node
`assert` throws on a mismatch, so each line that prints has passed.
```js
import assert from 'node:assert/strict';
import express from 'express';

function createApp(store) {
  const app = express();
  app.post('/parcels/:code/scans', express.json(), (req, res) => {
    const parcel = store.get(req.params.code);
    if (!parcel) return res.sendStatus(404);
    parcel.push(req.body.location);
    res.sendStatus(201);
  });
  return app;
}

async function test(name, fn) {
  const store = new Map([['PK1', []]]);
  const server = createApp(store).listen(0);
  await new Promise((r) => server.once('listening', r));
  const post = (code) =>
    fetch(`http://127.0.0.1:${server.address().port}/parcels/${code}/scans`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: '{"location":"Leeds"}',
    });
  try {
    await fn({ post, store });
    console.log('pass', name);
  } catch (e) {
    console.log('FAIL', name, e.actual, '!==', e.expected);
  } finally {
    server.close();
  }
}

(async () => {
  await test('records a scan', async ({ post, store }) => {
    assert.equal((await post('PK1')).status, 201);
    assert.deepEqual(store.get('PK1'), ['Leeds']);
  });
  await test('unknown parcel', async ({ post }) => {
    assert.equal((await post('NOPE')).status, 404);
  });
  await test('deliberately wrong expectation', async ({ post }) => {
    assert.equal((await post('PK1')).status, 200);
  });
})();
```
```output
pass records a scan
pass unknown parcel
FAIL deliberately wrong expectation 201 !== 200
```

### Replacing the carrier and the clock
Passing dependencies in removes the need for module mocking.
```js
import assert from 'node:assert/strict';

const makeEta = ({ carrier, now }) => async (code) => {
  const days = await carrier.daysLeft(code);
  return new Date(now() + days * 86_400_000).toISOString().slice(0, 10);
};

const calls = [];
const eta = makeEta({
  carrier: { daysLeft: async (code) => (calls.push(code), 3) },
  now: () => Date.UTC(2026, 0, 30),
});

eta('PK1').then((date) => {
  assert.deepEqual(calls, ['PK1']);
  console.log(date);
});
```
```output
2026-02-02
```

== fail
**1. `Jest did not exit one second after the test run has completed.`**
Cause: The tests imported a module that opens a database pool or calls `listen`.
Fix: Keep startup out of `app.js`, and close pools in `afterAll`.

**2. `Cannot log after tests are done. Did you forget to wait for something async in your test?`**
Cause: A request or promise was not awaited.
Fix: Await every `request(app)` chain.

**3. `expect` on the response passes even for a 500**
Cause: The test checks only that a body exists, or the request was never sent because the chain was not awaited.
Fix: Assert the exact status first.

**4. `SyntaxError: Cannot use import statement outside a module`**
Cause: Jest is running ES module syntax without a transform or ESM support.
Fix: Configure Babel, or enable Jest's ESM mode with `--experimental-vm-modules`.

== practice
Cover one route completely: success, missing key, unknown parcel, missing body field. Then remove the authentication middleware from that route. The suite is doing its job if at least one test turns red for exactly that change.

== real
Pull requests run unit and integration tests with fakes, then a smaller set against a disposable database container to prove the SQL. Test data is built by helper functions, not copied fixtures. Flaky tests are treated as defects, since a suite people rerun until it passes protects nothing.

== quiz
? Why build the app with a factory for testing?
+ Each test can supply its own dependencies and fresh state
- Jest refuses to load plain modules
- It removes the need for assertions
- Factories run faster than modules
= Isolation comes from constructing what you need.

? What does an HTTP level test cover that a handler unit test misses?
+ Middleware order, routing and parsing
- Arithmetic inside a helper
- The JavaScript engine version
- Code formatting
= The request passes through the real chain.

? Why assert the status before the body?
+ A wrong status explains a wrong body immediately
- Bodies cannot be read otherwise
- supertest requires that order
- Status is the only thing clients see
= It gives the clearest failure.

? A test passes alone but fails after another one. Likely reason?
+ Shared mutable state between tests
- Jest runs tests in random machine code
- HTTP ports are numbered alphabetically
- The assertion library caches results
= Reset or rebuild state per test.

? Which is the best thing to fake in integration tests?
+ The external carrier API
- Express itself
- The router under test
- JSON parsing
= Fake the boundary you do not control.

@@ 8 Performance profiling
== why
Customers complain that tracking pages are slow. Guessing at the cause wastes days, because the slow part is rarely where intuition says. Profiling is measuring: where the time goes, how long the event loop stalls, how much memory is held. Only then is a change worth making, and only a second measurement shows that it helped.

== inside
The V8 CPU profiler samples the call stack at short intervals. Functions that appear in many samples are where the processor spent its time. Run `node --cpu-prof server.js`, stop the process normally, and open the `.cpuprofile` file in Chrome DevTools. For a live process, `node --inspect` lets DevTools attach.

A CPU profile does not show time spent waiting. If a request takes 800 ms and the profile is nearly idle, the time is in a database or a remote call, and you need timing around those calls.

| Symptom | Measure | Likely cause |
|---|---|---|
| High CPU, all routes slow | CPU profile | Synchronous computation |
| Low CPU, one route slow | Timings per dependency call | Slow query or too many queries |
| Memory rising steadily | Heap snapshots | Unbounded cache or leaked listeners |
| Periodic stalls | Event loop delay | Large serialisation or garbage collection |

> **Note:** Report percentiles. An average of 50 ms can hide one request in a hundred taking three seconds.

== diagram
type: flow
title: The measure and change cycle
- Baseline: load the service and record latency percentiles
- Locate: decide whether time is CPU, waiting or memory
- Profile: capture the matching evidence
- Change: fix one thing
- Compare: run the same load again
- Keep or revert: judge by the numbers

== examples
### Why percentiles
Nineteen fast requests and one slow one.
```js
const times = [...Array(19).fill(20), 3000];
const sorted = [...times].sort((a, b) => a - b);
const percentile = (p) => sorted[Math.ceil((p / 100) * sorted.length) - 1];

console.log('mean', times.reduce((a, b) => a + b) / times.length);
console.log('p50', percentile(50));
console.log('p95', percentile(95));
console.log('p99', percentile(99));
```
```output
mean 169
p50 20
p95 20
p99 3000
```

### Finding the N plus one query
A counting store shows the problem without a database.
```js
let queries = 0;
const db = {
  parcels: async () => (queries++, ['PK1', 'PK2', 'PK3']),
  scans: async (code) => (queries++, [code]),
  scansFor: async (codes) => (queries++, codes.map((c) => [c])),
};

(async () => {
  for (const code of await db.parcels()) await db.scans(code);
  console.log('one by one:', queries);

  queries = 0;
  await db.scansFor(await db.parcels());
  console.log('batched:', queries);
})();
```
```output
one by one: 4
batched: 2
```

### Fixing a hot function
A linear search inside a loop grows with the square of the input. Counting comparisons proves the improvement without unreliable timings.
```js
const parcels = Array.from({ length: 1000 }, (_, i) => ({ code: `PK${i}` }));
const scans = parcels.map((p) => ({ code: p.code }));

let steps = 0;
for (const s of scans) parcels.find((p) => (steps++, p.code === s.code));
console.log('search:', steps);

steps = 0;
const byCode = new Map(parcels.map((p) => (steps++, [p.code, p])));
for (const s of scans) (steps++, byCode.get(s.code));
console.log('map:', steps);
```
```output
search: 500500
map: 2000
```

== fail
**1. The profile file is never written**
Cause: The process was killed by a signal with no handler, so it did not exit normally.
Fix: Handle `SIGINT` or `SIGTERM`, close the server and let the process end.

**2. `Starting inspector on 127.0.0.1:9229 failed: address already in use`**
Cause: Another inspected process holds the port.
Fix: Stop it or pass `--inspect=9230`.

**3. A benchmark shows huge gains that production does not**
Cause: It ran on a laptop, with tiny data, before the engine had warmed up.
Fix: Test with realistic data volume and concurrency, and discard the warm-up period.

**4. Memory keeps climbing and `MaxListenersExceededWarning` appears**
Cause: A listener is added to a shared emitter on each request and never removed.
Fix: Use `once`, or remove the listener when the response closes.

== practice
Add an endpoint that lists parcels with their scans, seeded with a few thousand items, deliberately using `find` in a loop. Profile it with `--cpu-prof` under repeated requests, locate the function, replace it with a `Map` and profile again. Success means the function no longer dominates and the p99 latency has fallen.

== real
Services export request duration histograms, event loop delay and heap use to a metrics system and alert on percentiles. Distributed tracing shows which downstream call dominates a slow request. Profiles are taken from one instance in production for a short window when a problem only appears under real traffic.

== quiz
? A request is slow but CPU use is near zero. Where should you look?
+ Calls the service is waiting on
- Tight loops in the handler
- JSON serialisation
- Garbage collection
= A sampling CPU profiler sees little while the process waits.

? What does a sampling profiler record?
+ Which functions are on the stack at regular moments
- Every line executed with exact timing
- Network packets
- Database query plans
= Frequency of appearance estimates time spent.

? Why is the mean a poor latency target?
+ A few very slow requests can hide or distort it
- It cannot be computed for HTTP
- It is always lower than p50
- It ignores fast requests
= Percentiles describe what users experience.

? What is the N plus one pattern?
+ One query for a list, then another for each item
- A loop with an off-by-one error
- One extra connection per pool
- Retrying a failed query once
= Fetch related rows in one batch.

? After a fix, what proves it worked?
+ The same load test showing better numbers
- The code looking cleaner
- A single fast manual request
- A smaller file size
= Compare like with like.

@@ 9 Security best practices
== why
A parcel record holds a name and a home address. Someone who can guess tracking codes, inject into a query or read another carrier's data causes real harm to real people. Security is a set of habits applied at each boundary: check what comes in, check who is asking for what, limit how often, and reveal as little as necessary.

== inside
Authentication says who the caller is. Authorisation says whether that caller may act on this particular record, and it must be checked against the record itself. Leaving it out is the classic broken object level authorisation flaw: change the code in the URL and read someone else's parcel.

| Boundary | Rule | Tool |
|---|---|---|
| Input | Accept only the expected shape | Schema validation such as `zod` |
| Object access | Compare owner with caller | Code in the handler or query |
| Output | Send listed fields only | Explicit mapping |
| Secrets | Hash passwords with a slow salted function | `crypto.scrypt`, argon2, bcrypt |
| Identifiers | Make them unguessable | `crypto.randomBytes` |

Passing `req.body` straight into an update is mass assignment: a client adds `"carrier": "mine"` or `"paid": true` and your code writes it.

> **Note:** Answering 404 rather than 403 for another tenant's record avoids confirming that it exists. Choose one behaviour and apply it everywhere.

== diagram
type: layers
title: Checks between a request and a record
- Transport: HTTPS protects data on the way
- Rate limit: slows guessing and abuse
- Authentication: identifies the caller
- Validation: rejects unexpected input
- Authorisation: confirms this caller may touch this record
- Output filter: returns only public fields

== examples
### Validation that drops extra fields
By default a `zod` object schema removes unknown keys; `strictObject` rejects them.
```js
const { z } = require('zod');
const Scan = z.object({ location: z.string().min(2).max(40) });

const good = Scan.safeParse({ location: 'Leeds', paid: true });
console.log(good.success, JSON.stringify(good.data));
console.log(Scan.safeParse({ location: 5 }).success);
console.log(z.strictObject({ location: z.string() }).safeParse({ location: 'x', paid: true }).success);
```
```output
true {"location":"Leeds"}
false
false
```

### Object level authorisation
The caller's carrier must match the record. Internal fields never leave the server.
```js
import express from 'express';
const parcels = new Map([['PK1', { carrier: 'north', status: 'sent', homeAddress: '1 Elm St' }]]);

const app = express();
app.use((req, res, next) => {
  res.locals.carrier = req.get('x-carrier'); // stands in for a verified token
  next();
});
app.get('/parcels/:code', (req, res) => {
  const p = parcels.get(req.params.code);
  if (!p || p.carrier !== res.locals.carrier) return res.status(404).json({ error: 'not found' });
  res.json({ code: req.params.code, status: p.status });
});

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/parcels/PK1`;
  for (const carrier of ['north', 'south']) {
    const r = await fetch(url, { headers: { 'x-carrier': carrier } });
    console.log(carrier, r.status, await r.text());
  }
  server.close();
});
```
```output
north 200 {"code":"PK1","status":"sent"}
south 404 {"error":"not found"}
```

### Storing passwords
A random salt per user and a deliberately slow function. The salt differs each run, so only the verification results are printed.
```js
const { scryptSync, randomBytes, timingSafeEqual } = require('node:crypto');

function hash(password) {
  const salt = randomBytes(16);
  return `${salt.toString('hex')}:${scryptSync(password, salt, 32).toString('hex')}`;
}

function check(password, stored) {
  const [salt, key] = stored.split(':');
  const actual = scryptSync(password, Buffer.from(salt, 'hex'), 32);
  return timingSafeEqual(actual, Buffer.from(key, 'hex'));
}

const stored = hash('correct horse');
console.log(check('correct horse', stored));
console.log(check('wrong', stored));
console.log(hash('correct horse') === stored);
```
```output
true
false
false
```

== fail
**1. One customer can read another's parcel by editing the URL**
Cause: The handler looks up by code only.
Fix: Include the owner in the query condition and test with two different users.

**2. `npm audit` reports vulnerabilities**
Cause: A dependency, often an indirect one, has a published advisory.
Fix: Read the advisory to see whether your use is affected, update the parent package, and verify with tests before trusting `npm audit fix`.

**3. A query with `?status=a&status=b` crashes with `TypeError: req.query.status.toUpperCase is not a function`**
Cause: A repeated parameter produces an array, not a string.
Fix: Validate query parameters with a schema.

**4. Secrets show up in logs**
Cause: Whole request headers or bodies are logged.
Fix: Log chosen fields and redact authorisation headers and cookies.

== practice
Create two carriers with one parcel each. Write a script that, using carrier A's credentials, tries to read, update and delete carrier B's parcel, and sends extra fields on update. It passes when all three are refused and no extra field is stored.

== real
Teams run dependency and secret scanning on each change, review authorisation in code review as its own item, and write tests that act as the wrong user. Credentials come from a secret manager and rotate. Database accounts used by the service hold only the privileges it needs, so that a flaw in one place cannot drop tables.

== quiz
? What is the difference between authentication and authorisation?
+ The first establishes identity, the second decides what that identity may do
- They are two names for the same check
- The first is for browsers, the second for servers
- The first encrypts data, the second signs it
= A logged in user still must not reach other users' records.

? What is mass assignment?
+ Copying all client fields into a stored object
- Updating many rows in one query
- Assigning one variable to another
- Giving every user the same role
= List the writable fields explicitly.

? Why use a slow hash for passwords?
+ It makes guessing many candidates expensive for an attacker
- It saves storage space
- Fast hashes cannot be salted
- It allows passwords to be decrypted later
= Speed helps whoever steals the database.

? What does a per-user salt achieve?
+ Equal passwords produce different stored values
- It hides the username
- It removes the need for HTTPS
- It makes passwords longer for the user
= Precomputed tables become useless.

? A tracking code is sequential. What is the risk?
+ Others can guess valid codes
- The database rejects it
- Express cannot route it
- It cannot be indexed
= Use random identifiers and still check ownership.

@@ 10 Enterprise Node services
== why
The parcel service now matters to other teams. Their integrations break if a field is renamed; on-call engineers need to know what it is doing at three in the morning; a retried request must not record a scan twice. A service in an organisation is judged by how it behaves when things go wrong and when it changes, not only by its features.

== inside
Four properties cover most of the difference. Observability: structured logs, metrics and traces joined by a request id. Resilience: deadlines on every outbound call, retries only for safe operations, and a circuit breaker so a failing dependency is not hammered. Idempotency: a client sends a key with a write, and a repeat with the same key returns the first result without doing it again. Contracts: a documented, versioned API whose changes are additive where possible.

| Concern | Mechanism | Signal that it works |
|---|---|---|
| Duplicate writes | Idempotency key stored with the result | Retries change nothing |
| Failing dependency | Circuit breaker | Fast failure, then recovery |
| Deploys | Readiness and graceful shutdown | No error spike |
| Debugging | Request id across services | One search shows the whole path |

A circuit breaker has three states. Closed passes calls through and counts failures. Open rejects immediately. Half-open lets a trial call through after a cooling period to see whether the dependency has recovered.

> **Note:** An idempotency record kept in memory is lost on restart and invisible to other instances. Real services keep it in shared storage with a unique constraint.

== diagram
type: map
title: What surrounds the business logic
center: Parcel service
- Contract: versioned and documented endpoints
- Idempotency: repeated writes have one effect
- Resilience: deadlines, retries and circuit breaking
- Observability: logs, metrics and traces
- Lifecycle: readiness checks and graceful shutdown
- Security: identity, authorisation and audit trail

== examples
### Idempotent scan recording
The second request with the same key is answered from the stored result.
```js
import express from 'express';
const app = express();
const results = new Map();
let scans = 0;

app.post('/scans', (req, res) => {
  const key = req.get('idempotency-key');
  if (!key) return res.status(400).json({ error: 'Idempotency-Key required' });
  if (!results.has(key)) results.set(key, { scan: ++scans });
  res.status(201).json(results.get(key));
});

const server = app.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/scans`;
  for (const key of ['abc', 'abc', 'def']) {
    const r = await fetch(url, { method: 'POST', headers: { 'idempotency-key': key } });
    console.log(key, r.status, await r.text());
  }
  server.close();
});
```
```output
abc 201 {"scan":1}
abc 201 {"scan":1}
def 201 {"scan":2}
```

### A circuit breaker
The clock is passed in, so the three states can be shown without waiting.
```js
function breaker(fn, { limit, coolMs, now }) {
  let failures = 0, openedAt = null;
  return async (...args) => {
    if (openedAt !== null && now() - openedAt < coolMs) throw new Error('circuit open');
    try {
      const value = await fn(...args);
      failures = 0;
      openedAt = null;
      return value;
    } catch (e) {
      if (++failures >= limit) openedAt = now();
      throw e;
    }
  };
}

let time = 0, up = false, calls = 0;
const carrier = async () => {
  calls++;
  if (!up) throw new Error('carrier down');
  return 'ok';
};
const call = breaker(carrier, { limit: 2, coolMs: 100, now: () => time });
const attempt = () => call().then(console.log, (e) => console.log(e.message));

(async () => {
  await attempt();
  await attempt();
  await attempt();
  time = 150;
  up = true;
  await attempt();
  console.log('real calls:', calls);
})();
```
```output
carrier down
carrier down
circuit open
ok
real calls: 3
```

### Structured logs that can be searched
One JSON object per line, with the request id on every line.
```js
const logger = (base) => (level, msg, extra = {}) =>
  console.log(JSON.stringify({ level, msg, ...base, ...extra }));

const log = logger({ service: 'parcel-api', requestId: 'r-42' });
log('info', 'scan received', { code: 'PK1' });
log('error', 'carrier timeout', { ms: 2000 });
```
```output
{"level":"info","msg":"scan received","service":"parcel-api","requestId":"r-42","code":"PK1"}
{"level":"error","msg":"carrier timeout","service":"parcel-api","requestId":"r-42","ms":2000}
```

== fail
**1. A network blip leaves two identical scans**
Cause: The client retried a write whose response was lost.
Fix: Require an idempotency key and enforce uniqueness in storage.

**2. One slow carrier makes the whole service unresponsive**
Cause: Calls have no deadline, so requests pile up holding connections and memory.
Fix: Set a timeout on every call and add a breaker.

**3. Integrations break after a release**
Cause: A response field was renamed or removed.
Fix: Add new fields alongside old ones, announce deprecation and remove only in a new version.

**4. Retries make an outage worse**
Cause: Every client retries immediately, multiplying load.
Fix: Use exponential backoff with jitter and a retry cap.

== practice
Extend the service with idempotent scan creation, a breaker around the carrier client, JSON logs with a request id and a readiness route. Then simulate the carrier failing. It is complete when clients get quick errors, the log shows the breaker opening, readiness stays healthy and service resumes without a restart.

== real
Organisations standardise these pieces in a shared template or internal package so that each new service starts with them. Service level objectives state targets such as availability and latency, and the remaining error budget guides how fast to ship. Every service has a named owner, a runbook for its alerts and a rollback procedure that has been rehearsed.

== quiz
? A client repeats a POST with the same idempotency key. What should the server do?
+ Return the original result without repeating the action
- Perform the action again
- Return 404
- Delete the earlier result
= The key makes retries safe.

? What does an open circuit breaker do?
+ Fails calls immediately without contacting the dependency
- Retries each call ten times
- Queues every call until recovery
- Restarts the dependency
= It protects both sides.

? Which API change is safest for existing clients?
+ Adding an optional response field
- Renaming a field
- Changing a number to a string
- Making an optional input required
= Additive changes do not break well behaved readers.

? Should a dependency outage make the liveness check fail?
+ No, restarting the service would not fix the dependency
- Yes, always
- Yes, if the dependency is a database
- Only on the first failure
= Liveness is about whether this process is broken.

? Why add jitter to retry delays?
+ So that many clients do not retry at the same instant
- To make delays shorter
- To guarantee success
- To keep logs ordered
= Spreading retries avoids synchronised waves.
