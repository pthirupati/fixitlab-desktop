reading: The Node.js API reference and learning guides at nodejs.org.

@@ 1 Node runtime and npm
== why
A browser gives JavaScript a page to manipulate. A server needs something else: files, sockets, processes and signals. Node.js takes the V8 engine that compiles and runs JavaScript and attaches it to a C library, libuv, that talks to the operating system. The language stays the same; the surroundings change completely. There is no `window` and no `document`, but there is `process`, `Buffer` and a module system that reads from disk.

npm solves the second problem every project meets: other people have already written most of what you need, and you must fetch their code in a way that another machine can repeat exactly. Understanding both halves matters because the confusing failures of a first month ("it works on my laptop", "it installed a different version in CI") come from the boundary between your code, the runtime version and the dependency tree.

== inside
When you run `node app.js`, the C++ startup code creates a V8 isolate (one heap, one call stack), builds the built-in objects, initialises a libuv event loop, and then loads your file. Your code runs to the end on one thread. If it left work pending (a timer, an open socket, a file read), the process stays alive and the loop delivers results as they arrive. When nothing is pending, the process exits by itself.

Calls such as `fs.readFile` cross from JavaScript into C++ bindings. libuv then chooses how to wait. Network sockets use the kernel's readiness notification (epoll, kqueue or IOCP). File system work, DNS lookups through `dns.lookup`, and some CPU-heavy crypto and zlib functions go to a small thread pool, four threads by default, adjustable with `UV_THREADPOOL_SIZE`.

| Piece | Written in | Job |
|---|---|---|
| V8 | C++ | Parses, compiles and runs JavaScript, collects garbage |
| libuv | C | Event loop, thread pool, sockets, files, timers |
| Node core modules | JavaScript and C++ | `fs`, `http`, `path` and the rest of the standard library |
| npm | JavaScript | Resolves, downloads and records dependencies |

npm reads `package.json`, which states ranges such as `^4.2.0`, and records the exact version it picked, with an integrity hash, in `package-lock.json`. A caret allows changes that do not alter the leftmost non-zero number; a tilde allows only patch changes when a minor number is given.

> **Note:** `npm install` may update the lock file. `npm ci` deletes `node_modules` and installs exactly what the lock file says, failing if it disagrees with `package.json`. Use `ci` in pipelines.

== diagram
type: layers
title: What sits between your script and the operating system
- Your code: JavaScript files plus packages from node_modules
- Core modules: fs, http, crypto and friends expose a JavaScript API
- Bindings: C++ glue converts JavaScript values into native calls
- V8 and libuv: one runs the code, the other waits for input and output
- Operating system: kernel sockets, files, processes and signals

== examples
### Asking the runtime what it is
The same language, different globals. This is a quick way to check where a piece of shared code is running.
```js
console.log(typeof window);
console.log(typeof process.versions.v8);
console.log(typeof globalThis.fetch);
const major = Number(process.versions.node.split('.')[0]);
console.log(major >= 18 ? 'modern runtime' : 'old runtime');
```
```output
undefined
string
function
modern runtime
```

### Work that leaves the main thread
`pbkdf2` is deliberately slow. The asynchronous form runs on the thread pool, so the script keeps going and the callbacks run afterwards.
```js
const crypto = require('node:crypto');

let finished = 0;
for (let i = 0; i < 2; i++) {
  crypto.pbkdf2('secret', 'salt', 50000, 32, 'sha256', (err, key) => {
    if (err) throw err;
    finished++;
    console.log(`hash ${finished} of 2 ready, ${key.length} bytes`);
  });
}
console.log('both hashes requested');
```
```output
both hashes requested
hash 1 of 2 ready, 32 bytes
hash 2 of 2 ready, 32 bytes
```

### How a caret range chooses a version
This is a simplified picture of what npm does for one caret range on plain `x.y.z` versions (no prereleases). Real npm uses the `semver` package.
```js
const parse = (v) => v.split('.').map(Number);
const compare = (a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2];

function satisfiesCaret(version, base) {
  const v = parse(version), b = parse(base);
  if (compare(v, b) < 0) return false;
  if (b[0] > 0) return v[0] === b[0];
  if (b[1] > 0) return v[0] === 0 && v[1] === b[1];
  return compare(v, b) === 0;
}

const published = ['1.4.0', '1.9.2', '2.0.0', '0.3.1', '0.4.0'];
for (const base of ['1.4.0', '0.3.0']) {
  const ok = published.filter((v) => satisfiesCaret(v, base));
  console.log(`^${base} -> ${ok.join(', ')}`);
}
```
```output
^1.4.0 -> 1.4.0, 1.9.2
^0.3.0 -> 0.3.1
```

== fail
**1. `Error: Cannot find module 'express'`**
Cause: The package is not in any `node_modules` directory on the path Node searches, usually because dependencies were never installed or the script is run from a copy without them.
Fix: Run `npm install express` in the project that owns the script, confirm it appears under `dependencies`, and run `npm ci` on other machines.

**2. `npm error code ERESOLVE` with "unable to resolve dependency tree"**
Cause: Two packages declare peer dependency ranges that no single version satisfies.
Fix: Read which two packages the report names and move one to a compatible release. `--legacy-peer-deps` only hides the conflict and can fail at run time.

**3. `npm ci` refuses because package.json and package-lock.json are not in sync**
Cause: Someone edited `package.json` by hand, or committed it without the updated lock file.
Fix: Run `npm install` locally, review the lock file change and commit both files together.

**4. Code works locally but throws a syntax error on the server**
Cause: The server runs an older Node release that does not understand newer syntax.
Fix: Pin the version in a `.nvmrc` or container image tag, declare it under `engines` in `package.json`, and print `node --version` in the deploy log.

== practice
Create an empty folder, run `npm init -y`, then install one small package with a caret range. Open `package-lock.json` and find the resolved URL and `integrity` value. Delete `node_modules`, run `npm ci`, and confirm the installed version is the same. Then change the range in `package.json` by hand and run `npm ci` again. You have succeeded when you can explain, from the error, which file is now out of date.

== real
Teams pin the Node major version in three places that must agree: the developer version manager, the CI image and the production container. Lock files are committed and CI installs with `npm ci`. Upgrades arrive as small automated pull requests so that one change can be tested and reverted on its own. Production images usually install with `npm ci --omit=dev` to leave test and build tools out, which shrinks the image and the attack surface. Teams also review new dependencies before adding them, because an install script in any package in the tree runs with the permissions of whoever installs it.

== quiz
? A script starts a timer of five seconds and has no other code. Why does the process not exit at once?
+ The timer is pending work registered with the event loop, which keeps the process alive
- V8 keeps running until garbage collection has finished
- Node waits for standard input to close before exiting
- npm holds the process open while it checks the lock file
= The process exits when the loop has nothing left that could call back; a scheduled timer counts.

? Which work is typically handled by the libuv thread pool rather than kernel socket notification?
+ Reading a file with the asynchronous fs API
- Accepting a TCP connection
- Running a for loop in your handler
- Evaluating a resolved promise callback
= File operations have no portable readiness notification, so libuv runs them on pool threads.

? package.json says `^0.3.0`. Which newer release can be installed by that range?
+ 0.3.7
- 0.4.0
- 1.0.0
- 0.2.9
= Below 1.0.0 the caret locks the minor number, so only later 0.3.x releases match.

? What is the main reason to use `npm ci` in a pipeline?
+ It installs exactly the locked versions and fails if the two files disagree
- It upgrades every dependency to the newest version before testing
- It skips integrity checks to make installs faster
- It installs packages globally so later jobs can share them
= Repeatability is the point; a silent update during CI would test different code from what was reviewed.

? Which is available in Node but not in a standard web page?
+ process.argv
- setTimeout
- JSON.parse
- Promise.all
= The first belongs to the host environment; the others exist in both.

@@ 2 Modules, ESM, and package.json
== why
One file cannot hold a whole program, so Node needs rules for splitting code and connecting the pieces. It has two sets of rules. CommonJS (`require` and `module.exports`) came first and loads files one at a time while the program runs. ECMAScript modules (`import` and `export`) are the language standard, shared with browsers, and are analysed before any code executes.

You will meet both, often in the same `node_modules` folder. Knowing which system a file belongs to, and what `package.json` says about it, turns a family of baffling startup errors into a two-minute fix.

== inside
CommonJS wraps each file in a function that receives `exports`, `require`, `module`, `__filename` and `__dirname`. The first `require` of a resolved filename creates a module object, puts it in `require.cache`, and runs the wrapper. Later calls return the cached `module.exports`. Because the entry is cached before the code finishes, two files that require each other do not loop forever; one of them sees a half-filled object.

ESM loads in three stages. First the loader parses every file reachable through static `import` statements. Then it links each imported name to the variable in the exporting module. Only then does it evaluate, dependencies first. The link is a live binding: the importer reads the exporter's variable, not a copy taken at import time.

| Question | CommonJS | ESM |
|---|---|---|
| When are dependencies found | While code runs | Before code runs |
| File extension in relative paths | Optional | Required |
| `__dirname` | Provided | Use `import.meta.dirname` (Node 20.11 or later) |
| Top-level `await` | No | Yes |
| What an importer gets | The exports object | Live bindings |

Node decides the system from the extension: `.mjs` is ESM, `.cjs` is CommonJS, and `.js` follows the `type` field of the nearest `package.json` (`"module"` or `"commonjs"`). The `exports` field then controls which files of a package outsiders may import.

> **Note:** Node 22.12 and later can `require()` an ES module, provided that module graph contains no top-level `await`. Older releases throw `ERR_REQUIRE_ESM`.

== diagram
type: flow
title: How an ES module graph is loaded
- Resolve: turn each specifier into a full URL using paths and package.json
- Parse: read the source and list its static imports and exports
- Link: connect every imported name to a variable in the exporter
- Evaluate: run module bodies, dependencies before dependents, once each

== examples
### The CommonJS cache
The example writes a small module to a temporary folder so that everything fits in one script. The body runs only once.
```js
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mod-'));
const file = path.join(dir, 'counter.js');
fs.writeFileSync(file, "console.log('loading counter'); exports.count = 0;");

const a = require(file);
const b = require(file);
a.count = 5;
console.log(b.count);
console.log(a === b);
```
```output
loading counter
5
true
```

### A circular require returns a partial object
The second file asks for the first one while the first is still running.
```js
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cyc-'));
const write = (name, src) => fs.writeFileSync(path.join(dir, name), src);
write('a.js', "exports.first = 1; require('./b.js'); exports.second = 2;");
write('b.js', "const a = require('./a.js'); console.log('b sees', Object.keys(a).join(','));");

const a = require(path.join(dir, 'a.js'));
console.log('finally', Object.keys(a).join(','));
```
```output
b sees first
finally first,second
```

### ESM bindings are live
A `data:` URL stands in for a second file. The imported name changes when the exporting module changes it.
```js
const url = 'data:text/javascript,export let n = 0; export function inc() { n++; }';
const ns = await import(url);
console.log(ns.n);
ns.inc();
console.log(ns.n);
try {
  ns.n = 100;
} catch (e) {
  console.log(e.constructor.name);
}
```
```output
0
1
TypeError
```

== fail
**1. `SyntaxError: Cannot use import statement outside a module`**
Cause: A `.js` file uses `import`, but Node is treating it as CommonJS. This happens when the nearest `package.json` says `"type": "commonjs"`, and in releases without automatic syntax detection when it has no `type` field at all.
Fix: Add `"type": "module"` to `package.json`, or rename the file to `.mjs`.

**2. `ReferenceError: require is not defined in ES module scope, you can use import instead`**
Cause: The project was switched to ESM but some files still call `require`.
Fix: Replace the calls with `import`, or rename those files to `.cjs`. When you need `require` inside ESM, create one with `createRequire(import.meta.url)` from `node:module`.

**3. `Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/app/util' imported from /app/main.js`**
Cause: ESM does not guess extensions or directory index files in relative imports.
Fix: Write the full relative path, such as `./util.js` or `./util/index.js`.

**4. `Error [ERR_PACKAGE_PATH_NOT_EXPORTED]`**
Cause: You imported an internal file of a package whose `exports` field does not list that path.
Fix: Import one of the documented entry points. Reaching into private files breaks on upgrade anyway.

== practice
Make a folder with `"type": "module"`, a `math.js` that exports two functions and a `main.js` that imports them. Run it. Then remove the extension from the import path and read the error. Next, add an `exports` field to a tiny local package that exposes only `.`, and try to import a second file from it. You are done when each of the three errors in this lesson has appeared at least once and you have removed it.

== real
New services usually choose ESM, while large existing codebases migrate file by file using `.cjs` and `.mjs` to mark exceptions. Libraries that must serve both kinds of consumer publish conditional `exports` with `import` and `require` entries, and are careful that the two builds do not each keep their own copy of shared state, a problem known as the dual package hazard. Teams also check circular imports with lint rules, because a cycle that works today can break when someone adds a line that reads a value during loading.

== quiz
? What decides how Node interprets a file ending in `.js`?
+ The `type` field in the nearest parent package.json
- Whether the first line of the file starts with a comment
- The order in which the file was required
- The `main` field of the root project only
= The closest package.json wins, so a subfolder can differ from the project root.

? Module A requires B, and B requires A while A is still loading. What does B receive?
+ A's exports object as filled so far
- An error naming the cycle
- A second, fresh copy of A
- The value undefined
= The module is cached before it finishes, so the partial object is returned.

? An ES module imports `count` from another module that later increments it. What does the importer see?
+ The new value, because the import is a live binding
- The old value, because imports are copied
- A TypeError on the next read
- A promise that resolves to the new value
= The name refers to the exporter's variable; only the exporter may assign it.

? Why can bundlers remove unused ESM exports more reliably than CommonJS ones?
+ Imports and exports are static and can be analysed without running the code
- ES modules are compiled to machine code before shipping
- CommonJS files cannot be read by tools
- ESM forbids functions that are never called
= `require` can be called with a computed string inside a condition, which tools cannot predict.

? In a relative ESM import under Node, which specifier is valid?
+ './routes/users.js'
- './routes/users'
- './routes'
- 'routes/users.js'
= The extension is mandatory, and a path without a leading dot is treated as a package name.

@@ 3 HTTP servers and Express
== why
An HTTP server is a program that waits on a port, reads a request written in a defined text or binary format, and writes a response. Node ships this in `node:http`, so no separate web server is required to get started. What the core module does not give you is routing, body parsing or a place to put shared behaviour. Express adds those in a thin layer.

It is worth learning the raw module first. Every framework on Node, Express included, is a function that receives the same two objects. Once you have seen them bare, framework behaviour stops looking like magic, and you can debug the cases where the framework gets out of the way.

== inside
`server.listen` asks the kernel for a listening socket, and libuv watches it. When bytes arrive, Node feeds them to llhttp, a parser written for this purpose. Once the request line and headers are complete, the server emits `request` with an `IncomingMessage` and a `ServerResponse`. The body has not necessarily arrived: the request object is a readable stream, and you consume it in chunks.

The response is a writable stream. Headers are sent with the first write or with `end()`. After that they cannot change. With HTTP/1.1 the connection stays open for the next request by default, so the socket outlives the individual request.

| You want | Core module | Express |
|---|---|---|
| Match method and path | Compare `req.method` and `req.url` | `app.get('/items/:id', ...)` |
| Read a JSON body | Collect chunks, then `JSON.parse` | `express.json()` then `req.body` |
| Send JSON | Set header, `JSON.stringify`, `end` | `res.json(value)` |
| Shared behaviour | Wrap functions yourself | `app.use(...)` |

An Express application is itself a function with the signature `(req, res, next)`, so `http.createServer(app)` works. `app.listen` is a shortcut for exactly that.

> **Note:** `req.url` contains only the path and query string, such as `/search?q=node`. To parse it, give `new URL(req.url, base)` any base address.

== diagram
type: flow
title: One request through a Node server
- Kernel socket: connection and bytes arrive on the listening port
- libuv: the event loop is told the socket is readable
- llhttp parser: bytes become a method, a path and headers
- request event: your handler receives the request and response objects
- Handler: reads the body stream, decides status and headers
- Response: bytes are written back and the socket may be reused

== examples
### The smallest useful server
One handler, two outcomes. Port 0 asks the operating system for any free port.
```js
import http from 'node:http';

const server = http.createServer((req, res) => {
  const { pathname } = new URL(req.url, 'http://local');
  const found = pathname === '/health';
  res.writeHead(found ? 200 : 404, { 'Content-Type': 'text/plain' });
  res.end(found ? 'ok' : 'no such page');
});

server.listen(0, async () => {
  const base = `http://127.0.0.1:${server.address().port}`;
  for (const path of ['/health', '/missing']) {
    const r = await fetch(base + path);
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
200 ok
404 no such page
```

### Reading a body by hand
The body is a stream. Collect the chunks before parsing, and guard against bad input.
```js
import http from 'node:http';

const server = http.createServer(async (req, res) => {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  try {
    const { a, b } = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    res.end(JSON.stringify({ sum: a + b }));
  } catch {
    res.statusCode = 400;
    res.end('bad json');
  }
});

server.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}`;
  for (const body of ['{"a":2,"b":3}', '{a:2}']) {
    const r = await fetch(url, { method: 'POST', body });
    console.log(r.status, await r.text());
  }
  server.close();
});
```
```output
200 {"sum":5}
400 bad json
```

### The same job with Express on top
The parsing moves into `express.json()`, and the app plugs into the core server.
```js
import http from 'node:http';
import express from 'express';

const app = express();
app.post('/sum', express.json(), (req, res) => {
  res.json({ sum: req.body.a + req.body.b });
});

const server = http.createServer(app).listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}/sum`;
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ a: 2, b: 3 }),
  });
  console.log(r.status, await r.text());
  server.close();
});
```
```output
200 {"sum":5}
```

== fail
**1. `Error: listen EADDRINUSE: address already in use :::3000`**
Cause: Another process, often an earlier copy of your server, still holds the port.
Fix: Find it with `lsof -i :3000` on macOS or Linux and stop your own stale process, or start on a different port taken from `process.env.PORT`.

**2. `Error [ERR_HTTP_HEADERS_SENT]: Cannot set headers after they are sent to the client`**
Cause: A handler responded twice, typically because an `if` branch sends an error and then falls through to the success line.
Fix: Write `return res.status(400).json(...)` so the function stops.

**3. The request hangs until the client gives up**
Cause: A code path neither ends the response nor passes control on.
Fix: Check every branch ends with `res.end`, `res.json` or `next`, and set a server timeout as a safety net.

**4. `req.body` is `undefined` in Express**
Cause: No body parser ran, or the client did not send a matching `Content-Type`.
Fix: Register `express.json()` before the route and send `Content-Type: application/json`.

== practice
Extend the first example with a `POST /echo` route that returns the body it was given, using only `node:http`. Add a limit that answers 413 once more than 1000 bytes have arrived. Then write the same two routes in Express using `express.json({ limit: '1kb' })`. It works when both versions give identical status codes for a small body, a large body and an unknown path.

== real
Node servers rarely face the internet alone. A load balancer or reverse proxy terminates TLS, serves static assets and applies connection limits, then forwards to the Node process over plain HTTP. Services read the port from the environment, expose a health route for the orchestrator, log one line per request with status and duration, and set `server.requestTimeout`, `headersTimeout` and `keepAliveTimeout` deliberately. The keep-alive value is usually set longer than the proxy's idle timeout, so the proxy does not reuse a connection that Node has just closed.

== quiz
? When the `request` event fires, what is guaranteed to be complete?
+ The request line and headers
- The whole request body
- Authentication of the client
- The response headers
= The body streams in afterwards, which is why it must be read in chunks.

? What is an Express application, from the point of view of `node:http`?
+ A request handler function that can be passed to createServer
- A separate server process that Node forwards requests to
- A subclass that replaces the HTTP parser
- A configuration file read at startup
= Express adds routing around the same request and response objects.

? A handler sends a 404 and then continues to a line that sends 200. What happens?
+ The client gets the 404 and Node reports that headers were already sent
- The client gets the 200 because the last call wins
- Both responses are merged into one
- The client receives two separate responses
= Headers leave with the first response; a later attempt throws.

? Why should a body be collected with a size limit?
+ A client could stream an enormous body and exhaust memory
- Node cannot parse JSON longer than one chunk
- HTTP forbids bodies above 64 bytes
- The parser stops the server after large requests
= Buffering unbounded input is a simple way to crash a process.

? `req.url` for `http://host:8080/a/b?x=1` is what?
+ /a/b?x=1
- http://host:8080/a/b?x=1
- /a/b
- host:8080/a/b
= The host travels in the Host header, not in this property.

@@ 4 Async patterns and error handling
== why
A server spends most of its life waiting: for a database, for another service, for a disk. Node's answer is to start the operation, return immediately, and resume when the result is ready. Callbacks did this first, promises gave the result a value you can pass around, and `async`/`await` made the code read top to bottom again.

Errors travel differently in each style. A `try` block does not catch a failure that happens after the function has already returned, and a rejected promise that nobody handles will, by default, end the whole process. Most production crashes in Node are one of these two facts meeting each other.

== inside
An `async` function always returns a promise. At each `await` it suspends, remembers its local variables, and returns control to the caller. When the awaited promise settles, a microtask is queued to resume it. Microtasks run as soon as the current piece of synchronous code finishes, before the event loop moves on to timers or input. `throw` inside an async function rejects its promise; `await` on a rejected promise throws at that line, so `try/catch` works again.

| Combinator | Settles when | On failure |
|---|---|---|
| `Promise.all` | Every input fulfils | Rejects at the first rejection |
| `Promise.allSettled` | Every input settles | Never rejects; reports each |
| `Promise.race` | The first input settles | Takes that outcome |
| `Promise.any` | The first input fulfils | `AggregateError` if all reject |

None of these cancel the losers. Cancellation is a separate mechanism: an `AbortController` creates a signal, you pass it to an operation that supports it, and calling `abort()` asks that operation to stop. `AbortSignal.timeout(ms)` builds a signal that aborts by itself.

> **Note:** Separate two kinds of failure. An operational error (a refused connection, bad user input) is expected and should be handled. A programmer error (reading a property of `undefined`) means the code is wrong; log it, let the process exit, and let the supervisor restart a clean one.

== diagram
type: flow
title: What happens at an await
- Call: the async function starts running synchronously
- Await: it reaches an await and returns a pending promise to its caller
- Other work: the caller and the event loop keep going
- Settle: the awaited operation fulfils or rejects
- Resume: a microtask continues the function with a value or a thrown error

== examples
### Why try/catch misses a callback error
The `try` block has finished before the timer callback runs, so the error must be handled inside the callback or turned into a promise.
```js
import { setTimeout as sleep } from 'node:timers/promises';

async function fails() {
  await sleep(5);
  throw new Error('lookup failed');
}

try {
  fails().catch((e) => console.log('caught later:', e.message));
  console.log('try block finished');
} catch {
  console.log('never printed');
}
```
```output
try block finished
caught later: lookup failed
```

### One failure or all the results
The choice of combinator decides whether partial success is visible.
```js
const ok = (v) => Promise.resolve(v);
const bad = (m) => Promise.reject(new Error(m));

(async () => {
  try {
    await Promise.all([ok('a'), bad('b down'), ok('c')]);
  } catch (e) {
    console.log('all:', e.message);
  }
  const results = await Promise.allSettled([ok('a'), bad('b down'), ok('c')]);
  for (const r of results) {
    console.log(r.status, r.status === 'fulfilled' ? r.value : r.reason.message);
  }
})();
```
```output
all: b down
fulfilled a
rejected b down
fulfilled c
```

### Giving a slow call a deadline
The signal aborts after 20 ms. The timer rejects with an `AbortError` whose `cause` explains why.
```js
import { setTimeout as sleep } from 'node:timers/promises';

async function slowQuery(signal) {
  await sleep(1000, undefined, { signal });
  return 'rows';
}

(async () => {
  try {
    console.log(await slowQuery(AbortSignal.timeout(20)));
  } catch (e) {
    console.log(e.name, e.cause.name);
  }
})();
```
```output
AbortError TimeoutError
```

== fail
**1. The process exits with `ERR_UNHANDLED_REJECTION` or prints an uncaught error from a promise**
Cause: A promise rejected and no handler was attached, often because a function was called without `await` or `.catch`.
Fix: Await it, return it, or attach `.catch`. A lint rule for floating promises finds these before they run.

**2. `TypeError: Cannot read properties of undefined` right after a database call**
Cause: The `await` was omitted, so the code is using the promise object instead of the value.
Fix: Add `await`. TypeScript reports this as a type mismatch.

**3. Ten requests take ten times as long as one**
Cause: `await` inside a `for` loop runs independent calls one after another.
Fix: Start them together and await `Promise.all`, with a concurrency cap when the target cannot take them all at once.

**4. `array.forEach(async ...)` finishes before the work does**
Cause: `forEach` ignores the returned promises.
Fix: Use `for...of` with `await` for sequential work, or `await Promise.all(array.map(...))` for parallel work.

== practice
Write `fetchWithRetry(fn, attempts)` that calls an async function, retries on rejection with a short growing delay, and throws the last error when attempts run out. Test it with a function that fails twice and then succeeds, counting the calls. It is correct when three attempts succeed, two attempts throw the second error, and no unhandled rejection is printed.

== real
Services put a deadline on every outbound call, pass the incoming request's signal downward so that abandoned work stops, and retry only operations that are safe to repeat, with backoff and jitter. Process-level handlers for `uncaughtException` and `unhandledRejection` are used to log and then exit, not to carry on, since the program's state is unknown. Error classes carry a status code and a stable machine-readable code, and the original failure is preserved with `new Error('message', { cause })`.

== quiz
? A function is declared `async` and returns the number 5. What does the caller get?
+ A promise that fulfils with 5
- The number 5 immediately
- A callback that receives 5
- undefined until the next tick
= Async functions always wrap the result in a promise.

? Three calls are passed to `Promise.all` and the second rejects. What happens to the other two?
+ They keep running, but their results are ignored by that all call
- They are cancelled automatically
- They are retried once
- They are converted to rejections
= Promises have no built-in cancellation.

? Which failure is best handled by exiting and restarting the process?
+ A bug that reads a property of undefined in an unexpected place
- A user submitting an invalid email address
- A remote service returning 503
- A requested file that does not exist
= It signals broken program logic, so the current state cannot be trusted.

? Why is `await` inside a loop sometimes correct?
+ When each step depends on the previous one or the target must not be flooded
- It is never correct
- Because it runs the iterations on several threads
- Because it prevents rejections
= Sequential execution is a choice; it is only a mistake when the calls are independent.

? What does passing a signal to an operation achieve?
+ It lets the caller ask that operation to stop early
- It makes the operation run faster
- It catches every error the operation throws
- It moves the operation to another process
= Abort signals are a cooperative cancellation channel.

@@ 5 File I/O and streams
== why
Reading a whole file with `readFile` is fine for a configuration file and ruinous for a four gigabyte log: the content must fit in memory before you see the first line. Streams process data in pieces, so memory use depends on the chunk size and not on the size of the input. The same interface covers files, sockets, HTTP requests, compression and child process output, which means the parts can be connected like pipes in a shell.

== inside
A readable stream pulls data from a source into an internal buffer. A writable stream accepts chunks, keeps the ones it has not yet processed, and passes them to its destination one at a time. Each stream has a `highWaterMark`, the amount of buffered data at which it asks the producer to stop.

`write()` returns `false` when the buffer has reached that mark. This is backpressure. Nothing is lost if you ignore it; the data simply accumulates in memory. A well-behaved producer waits for the `drain` event before writing more. `pipeline()` does this for you, and also destroys every stream if one of them fails.

| Stream type | Direction | Example |
|---|---|---|
| Readable | Produces data | `fs.createReadStream`, an incoming request |
| Writable | Consumes data | `fs.createWriteStream`, a server response |
| Duplex | Both, independently | A TCP socket |
| Transform | Output derived from input | `zlib.createGzip` |

Chunks are `Buffer` objects unless you set an encoding or use object mode. A chunk boundary can fall in the middle of a line or a multi-byte character, so never assume a chunk is a complete record.

> **Note:** Use `node:fs/promises` for one-off reads and writes, streams for large or open-ended data, and keep the `Sync` variants for startup code and scripts. A synchronous read inside a request handler stalls every other request.

== diagram
type: flow
title: Backpressure between a fast source and a slow destination
- Source: a readable stream produces the next chunk
- write call: the chunk is added to the destination buffer
- Buffer full: write returns false once highWaterMark is reached
- Pause: the producer stops reading from the source
- drain: the destination has emptied its buffer
- Resume: reading starts again from where it stopped

== examples
### Write, then read line by line
`readline` turns a byte stream into lines, holding only a little at a time.
```js
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');

const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'io-')), 'app.log');
fs.writeFileSync(file, 'INFO start\nERROR disk full\nINFO retry\nERROR timeout\n');

(async () => {
  const lines = readline.createInterface({ input: fs.createReadStream(file), crlfDelay: Infinity });
  let errors = 0;
  for await (const line of lines) {
    if (line.startsWith('ERROR')) console.log(++errors, line.slice(6));
  }
})();
```
```output
1 disk full
2 timeout
```

### Watching backpressure happen
The destination is slow and has a tiny limit of four bytes.
```js
const { Writable } = require('node:stream');

const slow = new Writable({
  highWaterMark: 4,
  write(chunk, encoding, callback) {
    setImmediate(callback);
  },
});

console.log(slow.write('ab'));
console.log(slow.write('cd'));
console.log(slow.writableLength);
slow.once('drain', () => {
  console.log('drained', slow.writableLength);
  slow.end();
});
```
```output
true
false
4
drained 0
```

### A pipeline with a transform that respects lines
The source splits a word across two chunks. The transform keeps the unfinished tail until the next chunk arrives.
```js
import { Readable, Transform, Writable } from 'node:stream';
import { pipeline } from 'node:stream/promises';

let tail = '';
const shoutLines = new Transform({
  transform(chunk, enc, done) {
    const parts = (tail + chunk).split('\n');
    tail = parts.pop();
    for (const p of parts) this.push(p.toUpperCase() + '\n');
    done();
  },
  flush(done) {
    done(null, tail.toUpperCase());
  },
});

let out = '';
const sink = new Writable({ write(c, e, done) { out += c; done(); } });

(async () => {
  await pipeline(Readable.from(['alpha\nbr', 'avo\ncharlie']), shoutLines, sink);
  console.log(out);
})();
```
```output
ALPHA
BRAVO
CHARLIE
```

== fail
**1. `ENOENT: no such file or directory, open 'data.csv'`**
Cause: A relative path is resolved against the current working directory, not the folder holding the script.
Fix: Build paths with `path.join(__dirname, 'data.csv')`, or `import.meta.dirname` in ES modules.

**2. `Error [ERR_STREAM_WRITE_AFTER_END]: write after end`**
Cause: Code wrote to a stream after calling `end()`, usually from a late callback.
Fix: Call `end()` once, after the last producer has finished; awaiting `pipeline` or `finished` makes the order explicit.

**3. `EMFILE: too many open files`**
Cause: Thousands of files were opened at once, exceeding the process descriptor limit.
Fix: Process them with limited concurrency and make sure every handle is closed.

**4. A failed download leaves the output stream open**
Cause: `source.pipe(dest)` does not forward errors or close the destination when the source fails.
Fix: Use `pipeline` from `node:stream/promises`, which destroys all streams and rejects.

== practice
Generate a text file with 100000 lines, then write a script that gzips it with `pipeline(createReadStream, zlib.createGzip(), createWriteStream)` and another that counts lines from the compressed file through `createGunzip`. Confirm the count matches. To see the difference streaming makes, print `process.memoryUsage().rss` in your version and in a `readFileSync` version; the streaming one should grow far less as the file gets bigger.

== real
Upload and export endpoints stream directly between the request or response and object storage, so a large file never sits in the server's memory. Log processors read compressed archives through transform chains. Services that write files safely write to a temporary name in the same directory and then `rename` it over the target, so readers never see a half-written file.

== quiz
? What does a `false` return value from `write()` mean?
+ The buffer is at its limit and the producer should wait for drain
- The chunk was rejected and must be sent again
- The stream has been closed permanently
- The destination file does not exist
= The chunk is still accepted; the value is advice to slow down.

? Why can a chunk not be treated as one line of a file?
+ Chunks are cut by size and arrival, not by newline characters
- Streams remove newline characters
- Each chunk is always exactly one byte
- Files are read backwards
= Keep the unfinished part and join it with the next chunk.

? What does `pipeline` add over `pipe`?
+ It propagates errors and cleans up every stream in the chain
- It loads the whole input first so nothing is lost
- It runs each stage on its own thread
- It compresses data automatically
= Error handling and destruction are the important differences.

? Where is `readFileSync` most acceptable?
+ Reading configuration once during startup
- Inside a handler that serves many users
- Inside a loop that processes uploads
- In a timer that fires every millisecond
= Nothing else is waiting yet at startup.

? Why write to a temporary file and then rename it?
+ Readers see either the old file or the complete new one
- Renaming makes the write faster on every disk
- Temporary files are never subject to permissions
- It avoids the need to close the file
= A rename within one filesystem replaces the name in a single step.

@@ 6 Testing with Jest
== why
A test is a small program that runs your code with chosen inputs and complains when the result differs from what you expect. The value is not the first run; it is the hundredth, when a change in one file quietly breaks behaviour elsewhere. Jest is a widely used runner that finds test files, runs them in parallel, provides assertions and lets you replace dependencies with controllable stand-ins.

This lesson looks under the surface: why a variable set in one test file is invisible in another, why `jest.mock` works even when it is written below the import, and what fake timers actually fake. Those three questions explain most surprising results.

== inside
Jest first builds a map of files and their imports, then hands test files to a pool of worker processes. Each test file gets its own `vm` context, which has separate globals and a separate module registry. A module required by two test files is therefore evaluated twice, and state does not leak between files, although it does leak between tests in the same file.

Source code passes through a transformer (by default Babel) before it runs. That is where the `jest.mock` calls are hoisted above the `require` calls, so the replacement is registered before anything asks for the real module.

| Tool | Replaces | Undo with |
|---|---|---|
| `jest.fn()` | Nothing; creates a recording function | Not needed |
| `jest.spyOn(obj, 'name')` | One method on an existing object | `jest.restoreAllMocks()` |
| `jest.mock('path')` | A whole module in this file's registry | `jest.unmock('path')` |
| `jest.useFakeTimers()` | Timer functions and the clock | `jest.useRealTimers()` |

Hoisting depends on the Babel transform and CommonJS style loading. Native ES modules in Jest still require Node's `--experimental-vm-modules` flag, and there you use `jest.unstable_mockModule` followed by a dynamic import.

> **Note:** A test that never fails is not evidence. Break the code on purpose once and confirm the test goes red.

== diagram
type: flow
title: How Jest runs one test file
- Discover: match filenames such as anything ending in .test.js
- Assign: send the file to a free worker process
- Sandbox: create a fresh vm context with its own module registry
- Transform: compile the source and hoist mock declarations
- Collect: run describe blocks to register tests without executing them
- Execute: run hooks and tests in order and record results

== examples
### A real Jest test
This needs Jest installed (`npm install -D jest`), so no output is shown here. Save it as `price.test.js` and run `npx jest`.
```js
const total = (items, rate) => items.reduce((s, i) => s + i.price * i.qty, 0) * (1 + rate);

describe('total', () => {
  test('adds tax to the sum of lines', () => {
    expect(total([{ price: 10, qty: 2 }], 0.1)).toBeCloseTo(22);
  });

  test('is zero for an empty basket', () => {
    expect(total([], 0.1)).toBe(0);
  });
});
```

### The sandbox idea, built from node:vm
Each context has its own globals, which is why one test file cannot see another's.
```js
const vm = require('node:vm');

const source = 'globalThis.seen = (globalThis.seen || 0) + 1; seen';
const fileA = vm.createContext({});
const fileB = vm.createContext({});

console.log(vm.runInContext(source, fileA));
console.log(vm.runInContext(source, fileA));
console.log(vm.runInContext(source, fileB));
```
```output
1
2
1
```

### Controlling time
Node's own `mock.timers` shows the same principle as Jest's fake timers: the timer function is replaced, and you move the clock yourself.
```js
const { mock } = require('node:test');

mock.timers.enable({ apis: ['setTimeout'] });
const send = mock.fn();
const remind = () => setTimeout(send, 60_000, 'renew');

remind();
mock.timers.tick(59_999);
console.log(send.mock.callCount());
mock.timers.tick(1);
console.log(send.mock.callCount(), send.mock.calls[0].arguments[0]);
mock.timers.reset();
```
```output
0
1 renew
```

== fail
**1. `thrown: "Exceeded timeout of 5000 ms for a test.`**
Cause: A promise never settled, or a `done` callback was declared and not called.
Fix: Return or await the promise, remove unused `done` parameters, and check that fake timers are advanced.

**2. `Jest did not exit one second after the test run has completed.`**
Cause: A server, database pool or interval was left open.
Fix: Close it in `afterAll`. Run with `--detectOpenHandles` to find which one.

**3. A test passes although the assertion is wrong**
Cause: `expect(promise).rejects.toThrow()` was not awaited, so the test ended first.
Fix: Write `await expect(...).rejects.toThrow()`.

**4. Tests pass alone and fail together**
Cause: Shared state: a mock that keeps its calls, or a module-level cache.
Fix: Reset in `afterEach` (`jest.restoreAllMocks()`, `jest.clearAllMocks()`) or use `jest.isolateModules`.

== practice
Write a `debounce(fn, ms)` function and test it with fake timers: three quick calls followed by waiting should invoke `fn` once with the last arguments. Then delete the `clearTimeout` line and confirm the test fails with a call count of three. A test that stays green after that deletion is not testing the behaviour.

== real
CI runs the suite on each pull request with `--ci`, which stops new snapshots from being written silently, and often with `--maxWorkers` set to suit the runner. Teams mock at the edges of their system, such as the payment provider or the mail sender, and keep their own modules real. Coverage reports are used to find untested branches, not as a score to maximise. Some projects choose Node's built-in `node:test` to avoid a transform step altogether.

== quiz
? Why does a module-level counter reset between two test files?
+ Each file runs with its own module registry
- Jest rewrites the counter to zero after every test
- Counters cannot be declared at module level
- Workers share memory and clear it
= The module is evaluated again in each sandbox.

? How can `jest.mock` written after a `require` still affect it?
+ The transform hoists the mock call above the require
- Node reads the whole file twice
- The real module is loaded and then patched by the operating system
- require is asynchronous in test files
= Hoisting happens at compile time, before execution.

? What does advancing fake timers do?
+ Runs callbacks that are due according to the simulated clock
- Makes the CPU execute code faster
- Skips all asynchronous code
- Deletes pending callbacks
= Time is simulated, so a minute can pass instantly and deterministically.

? A `describe` block has code outside any test. When does it run?
+ During collection, before any test executes
- After the last test
- Only when a test fails
- Once before every assertion
= Setup belongs in hooks, not loose in the block.

? Which is the best candidate for a mock?
+ A third party API that charges money per call
- The pure function under test
- Array.prototype.map
- The assertion library
= Replace slow, costly or unpredictable boundaries, not the logic you want to check.

@@ 7 Environment and configuration
== why
The same build of a program must run on a laptop, in CI and in production, each with different database addresses and credentials. Putting those values in the source forces a code change per environment and puts secrets into version history. Environment variables are the convention: the parent process supplies a set of name and value pairs, and the program reads them when it starts.

== inside
When an operating system starts a process it hands over a block of strings. Node exposes that block as `process.env`. Two properties follow. Every value is a string, so `"false"` is a truthy value and `"3000"` is not a number. And the block is a copy: changing `process.env` affects your process and the children it spawns, never the shell that launched it.

Node can read a file of variables itself. `node --env-file=.env app.js` loads it before your code runs, `process.loadEnvFile()` does so from code, and `util.parseEnv` parses text into an object. With `--env-file`, a variable already present in the environment takes precedence over the file.

| Source | Wins over | Typical use |
|---|---|---|
| Real environment variable | Env file and defaults | Production, set by the platform |
| `.env` file | Defaults | Local development, never committed |
| Default in code | Nothing | Safe values such as a port |

Good configuration code reads all variables in one place, converts and validates them, and fails immediately with a message naming what is wrong. The rest of the program imports the typed object and never touches `process.env`.

> **Note:** Environment variables are not a vault. Any code in the process can read them, and careless logging can print them.

== diagram
type: flow
title: From raw strings to a trusted config object
- Platform: the shell, container or secret manager sets variables
- Env file: local values fill in anything not already set
- Loader: one module reads process.env
- Validate: convert types and reject missing or malformed values
- Freeze: export an object that cannot be changed by accident
- Application: every other module imports that object

== examples
### Everything is a string
Three bugs in three lines.
```js
process.env.PORT = 3000;
process.env.DEBUG = 'false';

console.log(typeof process.env.PORT);
console.log(process.env.PORT + 1);
console.log(process.env.DEBUG ? 'debug on' : 'debug off');
console.log(process.env.DEBUG === 'true' ? 'debug on' : 'debug off');
```
```output
string
30001
debug on
debug off
```

### Parsing an env file without a library
The parser handles comments and quotes.
```js
const { parseEnv } = require('node:util');

const file = `# local settings
PORT=4000
GREETING="hello world"
`;

const parsed = parseEnv(file);
console.log(JSON.stringify(parsed));

const env = { PORT: '8080' };
const merged = { ...parsed, ...env };
console.log(merged.PORT, merged.GREETING);
```
```output
{"GREETING":"hello world","PORT":"4000"}
8080 hello world
```

### A loader that fails loudly
All problems are collected, so one deploy reveals every missing value.
```js
function loadConfig(env) {
  const errors = [];
  const port = Number(env.PORT ?? '3000');
  if (!Number.isInteger(port) || port < 1 || port > 65535) errors.push('PORT must be 1-65535');
  if (!env.DATABASE_URL) errors.push('DATABASE_URL is required');
  if (errors.length) throw new Error(errors.join('; '));
  return Object.freeze({ port, databaseUrl: env.DATABASE_URL });
}

try {
  loadConfig({ PORT: 'eighty' });
} catch (e) {
  console.log(e.message);
}
const config = loadConfig({ DATABASE_URL: 'postgres://db/app' });
console.log(config.port, Object.isFrozen(config));
```
```output
PORT must be 1-65535; DATABASE_URL is required
3000 true
```

== fail
**1. `node: .env: not found`**
Cause: `--env-file` points to a file that does not exist, common in containers that do not ship `.env`.
Fix: In production rely on real variables. Where the file is optional, Node 22.9 and later offers `--env-file-if-exists`.

**2. A feature flag set to `false` behaves as enabled**
Cause: A non-empty string is truthy.
Fix: Compare with the exact string `'true'`, or validate with a schema that converts explicitly.

**3. `TypeError: Invalid URL` at the first request rather than at boot**
Cause: The address was never checked at startup.
Fix: Run `new URL(value)` in the loader so a bad value stops the deploy.

**4. A secret appears in the repository history**
Cause: `.env` was committed before it was ignored.
Fix: Rotate the secret first, since removing the file does not revoke it, then add `.env` to `.gitignore` and commit a `.env.example` with names only.

== practice
Write `config.js` for a service needing a port, a database URL, a log level restricted to `debug`, `info` or `error`, and an optional request timeout in milliseconds. Call it with several fake environment objects. It passes when an empty object reports every required name at once and a valid object returns numbers as numbers.

== real
Platforms inject variables from a secret manager at deploy time; some mount secrets as files instead, which lets them rotate without a restart if the program rereads them. One artifact is promoted from staging to production, with only configuration differing. Services log which settings were loaded by name, masking values that are sensitive.

== quiz
? `process.env.MAX` is `"10"`. What is `process.env.MAX + 5`?
+ The string "105"
- The number 15
- NaN
- A TypeError
= Values are strings, so plus concatenates.

? A variable is set both in the real environment and in a file loaded with `--env-file`. Which applies?
+ The real environment value
- The file value
- Whichever is longer
- Both, joined by a comma
= This lets a deployment override local defaults.

? Why validate configuration at startup?
+ A bad deploy fails immediately with a clear message
- It makes environment variables numeric automatically
- It encrypts the values in memory
- It stops children from inheriting variables
= Failing early is far easier to diagnose than a failure hours later.

? A child process changes one of its environment variables. What does the parent see?
+ No change
- The new value
- The variable removed
- An exit signal
= Each process has its own copy.

? What should you do first after a secret is pushed to a shared repository?
+ Revoke or rotate the secret
- Delete the file in a new commit
- Rename the variable
- Add the file to .gitignore
= Anything published must be assumed copied.

@@ 8 Security middleware
== why
A server accepts input from strangers. Some will send huge bodies, try thousands of passwords, or craft keys that change how your objects behave. Security middleware is code that runs before your route handlers and applies the same protective rules to every request, so that safety does not depend on each developer remembering it in each route.

It is a layer, not a cure. Headers and rate limits do nothing about a query that concatenates user input or a route that forgets to check who owns a record.

== inside
Middleware works because every request passes along one chain. A function early in the chain can reject (respond and stop), annotate (set a header) or transform, and then call `next()`. Order is therefore part of the security design: a limiter registered after the body parser does nothing to protect the parser.

| Threat | Defence | Common package |
|---|---|---|
| Oversized bodies | Parser size limit | Built into `express.json` |
| Password guessing | Rate limit per client and account | `express-rate-limit` |
| Browser-side attacks | Response headers such as CSP and HSTS | `helmet` |
| Cross-origin reads | Explicit CORS allow list | `cors` |
| Malformed input | Schema validation | `zod` |

A fixed-window rate limiter keeps a counter and a reset time per key. Each request increments the counter; above the maximum it receives 429. Its weakness is that a burst on both sides of a window boundary doubles the allowance, and counters held in one process are not shared with other instances.

Prototype pollution is specific to JavaScript. `JSON.parse` creates an ordinary own property called `__proto__`; a naive deep merge then follows it into `Object.prototype` and changes every object in the process.

> **Note:** Behind a proxy, `req.ip` is the proxy's address unless you configure `trust proxy` to match your real topology. Trusting all forwarded headers lets a client choose its own address.

== diagram
type: layers
title: Defences in the order a request meets them
- Network edge: proxy or load balancer handles TLS and connection floods
- Security headers: applied to every response
- Rate limit: cheap rejection before any expensive work
- Body parser: enforces size and content type
- Authentication: establishes who is calling
- Validation and authorisation: checks the data and the right to act

== examples
### Headers on every response
This is the idea behind `helmet`, reduced to two headers.
```js
import express from 'express';
const app = express();
app.disable('x-powered-by');
app.use((req, res, next) => {
  res.set('X-Content-Type-Options', 'nosniff');
  res.set('Content-Security-Policy', "default-src 'self'");
  next();
});
app.get('/', (req, res) => res.send('ok'));

const server = app.listen(0, async () => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/`);
  for (const h of ['x-content-type-options', 'content-security-policy', 'x-powered-by']) {
    console.log(h, '=', r.headers.get(h));
  }
  server.close();
});
```
```output
x-content-type-options = nosniff
content-security-policy = default-src 'self'
x-powered-by = null
```

### A small rate limiter
Three attempts per window. The clock is injected so that the behaviour is testable.
```js
function limiter(max, windowMs, now = Date.now) {
  const hits = new Map();
  return (key) => {
    const t = now();
    let entry = hits.get(key);
    if (!entry || t >= entry.reset) entry = { count: 0, reset: t + windowMs };
    entry.count++;
    hits.set(key, entry);
    return entry.count <= max;
  };
}

let clock = 0;
const allow = limiter(3, 1000, () => clock);
console.log([1, 2, 3, 4].map(() => allow('1.2.3.4')).join(' '));
console.log(allow('5.6.7.8'));
clock = 1000;
console.log(allow('1.2.3.4'));
```
```output
true true true false
true
true
```

### Prototype pollution and its fix
The attack is one line of JSON.
```js
function merge(target, source, safe) {
  for (const key of Object.keys(source)) {
    if (safe && ['__proto__', 'constructor', 'prototype'].includes(key)) continue;
    const value = source[key];
    if (value && typeof value === 'object') {
      target[key] = merge(target[key] || {}, value, safe);
    } else {
      target[key] = value;
    }
  }
  return target;
}

const attack = JSON.parse('{"__proto__": {"isAdmin": true}}');
merge({}, attack, true);
console.log({}.isAdmin);
merge({}, attack, false);
console.log({}.isAdmin);
delete Object.prototype.isAdmin;
```
```output
undefined
true
```

== fail
**1. `PayloadTooLargeError: request entity too large`**
Cause: The body exceeded the parser limit, 100kb by default for `express.json`.
Fix: Return the 413 to the client. Raise the limit only on the route that truly needs it.

**2. The browser reports that the request has been blocked by CORS policy**
Cause: The response lacks an `Access-Control-Allow-Origin` header matching the page, or the preflight `OPTIONS` request failed.
Fix: Allow the exact origins you control and let the preflight through. CORS restricts browsers only; it is not authentication.

**3. Every user is rate limited at the same moment**
Cause: All requests appear to come from the proxy address.
Fix: Set `app.set('trust proxy', 1)` for exactly one proxy hop, or whatever matches your setup.

**4. Inline scripts stop running after adding a content security policy**
Cause: The policy forbids them, which is its purpose.
Fix: Move scripts into files or use nonces; try `Content-Security-Policy-Report-Only` before enforcing.

== practice
Add the limiter above as Express middleware on a `POST /login` route, answering 429 with a `Retry-After` header. Send five requests and record the statuses. It works when the first three reach your handler, the rest do not, and a request to another route is unaffected.

== real
Large deployments keep rate counters in a shared store such as Redis so that all instances agree, and apply separate limits to login, password reset and general traffic. Dependencies are scanned for known vulnerabilities in CI. Security headers are frequently set at the edge proxy as well, and teams test their policy in report mode before enforcing it.

== quiz
? Why should a rate limiter run before an expensive handler?
+ Rejected requests then cost almost nothing
- It makes the handler run faster
- Express requires it to be first
- It validates the request body
= The limiter exists to protect resources, so it must come before them.

? Does a strict CORS policy stop a script using curl from calling your API?
+ No, CORS is enforced by browsers
- Yes, the server refuses all other clients
- Yes, but only over HTTPS
- Only if the body is JSON
= Authentication is needed to restrict who can call.

? What makes prototype pollution dangerous?
+ A change to Object.prototype appears on unrelated objects
- It deletes files on disk
- It crashes V8 immediately
- It only affects the object that was merged
= Code checking a property such as isAdmin can be fooled.

? Limiter counters live in memory on three instances. What follows?
+ A client may get roughly three times the intended allowance
- The limit becomes three times stricter
- The counters synchronise automatically
- Requests are rejected on all instances at once
= Each process counts only what it sees.

? Which header tells browsers not to guess a content type?
+ X-Content-Type-Options with the value nosniff
- Content-Length
- Accept-Encoding
- Retry-After
= It stops a file declared as text from being run as script.

@@ 9 Performance and clustering
== why
One Node process runs your JavaScript on one thread. For work that mostly waits, that thread can juggle thousands of connections. Two situations break the arrangement: a calculation that keeps the thread busy, which delays every other request, and a machine with many cores, of which a single process uses roughly one for JavaScript. Clustering addresses the second and worker threads the first. Choosing the wrong one wastes effort.

== inside
The `cluster` module starts copies of your program as child processes. The primary process accepts connections and, on every platform except Windows by default, hands them to workers in turn. Workers share nothing: each has its own heap, so an in-memory session or cache exists separately in each. They talk to the primary by message passing.

Worker threads run inside one process. Each has its own V8 isolate and event loop, and data is copied between them with a structured clone, or shared through a `SharedArrayBuffer`. They start faster and use less memory than processes, but a fatal fault can take the whole process down.

| Problem | Tool | Why |
|---|---|---|
| Many concurrent requests on a multi-core host | Cluster or several containers | More event loops |
| Long CPU calculation inside a request | Worker thread pool | Keeps the main loop free |
| Running another program | `child_process` | Separate executable |
| Slow database calls | Better queries and indexes | Node is only waiting |

Measure before changing anything. `monitorEventLoopDelay` from `node:perf_hooks` reports how late the loop runs, and `node --cpu-prof` writes a profile showing where the time went.

> **Note:** If your orchestrator already runs one container per core, adding cluster inside each container adds complexity with little benefit.

== diagram
type: map
title: Ways to use more than one core
center: Node workload
- Cluster: several processes share one listening port
- Worker threads: parallel JavaScript inside one process
- Child processes: run external programs or isolated scripts
- Replicas: the platform runs many single-process containers
- Thread pool: libuv already runs some native work in parallel

== examples
### A busy loop delays a timer
The timer asks for 10 ms, but cannot fire while the loop is occupied for 100 ms.
```js
const start = Date.now();
setTimeout(() => {
  const waited = Date.now() - start;
  console.log(waited >= 100 ? 'timer was delayed' : 'timer was on time');
}, 10);

while (Date.now() - start < 100) {}
console.log('loop finished');
```
```output
loop finished
timer was delayed
```

### Moving the calculation to a worker thread
The main thread stays free and receives a message with the result.
```js
const { Worker } = require('node:worker_threads');

const code = `
const { parentPort, workerData } = require('node:worker_threads');
let count = 0;
for (let n = 2; n <= workerData; n++) {
  let prime = true;
  for (let d = 2; d * d <= n; d++) if (n % d === 0) { prime = false; break; }
  if (prime) count++;
}
parentPort.postMessage(count);
`;

const worker = new Worker(code, { eval: true, workerData: 100000 });
worker.on('message', (count) => console.log('primes:', count));
console.log('main thread still free');
```
```output
main thread still free
primes: 9592
```

### A tiny cluster
The primary starts two workers and waits for both reports. Replies are sorted because arrival order varies.
```js
const cluster = require('node:cluster');

if (cluster.isPrimary) {
  const seen = [];
  for (const name of ['a', 'b']) {
    cluster.fork({ NAME: name }).on('message', (m) => {
      seen.push(m);
      if (seen.length === 2) console.log(seen.sort().join(' | '));
    });
  }
} else {
  process.send(`worker ${process.env.NAME} ready`, () => process.exit(0));
}
```
```output
worker a ready | worker b ready
```

== fail
**1. `FATAL ERROR: Reached heap limit Allocation failed - JavaScript heap out of memory`**
Cause: Live objects outgrew the V8 heap, through a leak or by loading too much at once.
Fix: Stream large data and compare heap snapshots to find the leak. `--max-old-space-size` raises the limit but does not cure a leak.

**2. Users are logged out at random after enabling cluster**
Cause: Sessions are stored in one worker's memory and the next request reaches another.
Fix: Keep session state in a shared store or in a signed token.

**3. Latency spikes on all routes when one report is generated**
Cause: Synchronous CPU work such as a large `JSON.parse` or a `Sync` function blocks the loop.
Fix: Break the work up, move it to a worker pool, or run it as a background job.

**4. Creating a worker per request makes things slower**
Cause: Starting an isolate costs time and memory.
Fix: Keep a fixed pool sized near the core count and queue tasks.

== practice
Build an HTTP server with `/fast` and `/slow`, where `/slow` runs the prime count synchronously for a large limit. Request `/slow` and then immediately time `/fast`. Move the calculation to a worker and time again. The change worked when `/fast` no longer waits for `/slow`.

== real
Teams watch event loop delay, heap size and tail latency (p95 and p99), since an average hides stalls. Load tests run against a production-like setup before and after a change. Most containerised services run one process per container and scale the number of containers, keeping every process stateless so any of them can serve any request.

== quiz
? Which problem does cluster not solve?
+ One request that takes ten seconds of CPU
- Using several cores for many requests
- Keeping serving when one worker crashes
- Sharing one listening port
= That request still occupies its worker for ten seconds.

? How do two cluster workers share an in-memory counter?
+ They cannot directly; they need messages or an external store
- The primary mirrors variables automatically
- Global variables are shared between processes
- By using the same module path
= Each process has a separate heap.

? What is a sign of a blocked event loop?
+ Unrelated quick routes become slow at the same moment
- Only database queries become slow
- The server uses no CPU
- Connections are refused immediately
= Nothing can run while one synchronous task holds the thread.

? When is a worker thread the better choice over a new process?
+ Parallel computation that needs to exchange data cheaply with the main program
- Running a shell script
- Surviving a native crash in the task
- Deploying to another machine
= Threads are lighter and can share memory.

? Before optimising, what should you do?
+ Measure to find where time is actually spent
- Add more workers than cores
- Replace all async code with sync code
- Increase the heap limit
= Guesses about bottlenecks are often wrong.

@@ 10 Production deployment
== why
Deployment is the act of putting a new version in front of users without dropping the requests they are making. The code is the same as on your laptop; the expectations are not. A production process is started by a machine, stopped by a machine, moved between hosts, and watched by monitoring. It must start predictably, say when it is ready, and leave cleanly when told to.

== inside
To replace a version, an orchestrator starts new instances, waits for them to report ready, stops sending traffic to old ones, and sends them `SIGTERM`. If an instance has not exited after a grace period, it is killed with `SIGKILL`, which cannot be caught.

A Node process that receives `SIGTERM` and has no handler ends at once, cutting off requests in flight. With a handler, you call `server.close()`: no new connections are accepted, idle keep-alive connections are closed, and the callback runs when the active requests have finished. Then you close database pools and let the process exit.

| Probe | Question | Failing it means |
|---|---|---|
| Liveness | Is the process stuck? | Restart it |
| Readiness | Can it serve traffic now? | Stop routing to it |
| Startup | Has it finished booting? | Hold the other probes |

In a container your command should be `node server.js` in exec form. Wrapped in a shell or `npm start`, the signal may not reach Node. A process running as PID 1 also gets no default signal actions from the kernel, so handle signals yourself or add a small init such as `docker run --init`.

> **Note:** A liveness check that queries the database turns a database outage into a restart loop. Keep liveness local.

== diagram
type: flow
title: A rolling replacement without dropped requests
- Start: the new instance boots and loads configuration
- Ready: its readiness check begins to succeed
- Shift: traffic is routed to the new instance
- Signal: the old instance receives SIGTERM
- Drain: it finishes active requests and closes connections
- Exit: it ends with code 0 before the grace period expires

== examples
### Handling the signal
The script signals itself. The interval stands for open work that would otherwise keep the process alive.
```js
const work = setInterval(() => {}, 1000);

process.once('SIGTERM', (signal) => {
  console.log('received', signal);
  clearInterval(work);
});
process.on('exit', (code) => console.log('exit code', code));

console.log('running');
process.kill(process.pid, 'SIGTERM');
```
```output
running
received SIGTERM
exit code 0
```

### Draining an in-flight request
`close` is called while a request is still being handled, and the response still arrives. The lines are printed after both sides finish, so the order is stable.
```js
import http from 'node:http';

const server = http.createServer((req, res) => {
  console.log('request started');
  server.close();
  console.log('still listening?', server.listening);
  setTimeout(() => res.end('done'), 30);
});
const closed = new Promise((resolve) => server.on('close', resolve));

server.listen(0, async () => {
  const url = `http://127.0.0.1:${server.address().port}`;
  const r = await fetch(url, { headers: { Connection: 'close' } });
  console.log('client got', await r.text());
  await closed;
  console.log('server closed');
});
```
```output
request started
still listening? false
client got done
server closed
```

### A container image
This needs Docker, so it has no output here. The first stage installs only production dependencies; the last one runs as a non-root user.
```dockerfile
FROM node:22-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production
COPY --from=deps /app/node_modules ./node_modules
COPY . .
USER node
CMD ["node", "server.js"]
```

== fail
**1. Every deploy produces a burst of 502 errors**
Cause: Old instances exit while the load balancer is still sending them requests, or new ones receive traffic before listening.
Fix: Add a readiness check, fail it as soon as shutdown begins, and close the server after a short delay.

**2. The container takes the full grace period to stop and then is killed**
Cause: `SIGTERM` never reaches Node, or something keeps the event loop alive.
Fix: Use the exec form of `CMD`, close pools and intervals, and force an exit with an unreferenced timer as a last resort.

**3. `Error: listen EACCES: permission denied 0.0.0.0:80`**
Cause: The non-root user is not allowed to bind a low port on that host.
Fix: Listen on a high port such as 3000 and map it at the proxy or container level.

**4. The service is unreachable although it logs that it is listening**
Cause: It was bound to `127.0.0.1`, which is only reachable inside the container.
Fix: Bind to `0.0.0.0` or leave the host argument out.

== practice
Add `/healthz` and `/readyz` to a small server, with a `SIGTERM` handler that makes `/readyz` return 503, waits two seconds, then closes. Run it, start a slow request, send `kill -TERM` to its process id. It passes when the slow request completes, readiness turns 503 first, and the process exits with status 0.

== real
Releases are automated from a tagged build: test, build one image, push it, roll it out gradually, watch error rate and latency, and roll back by redeploying the previous image. Database changes are made in steps that both old and new code can live with, since both run during a rollout. Logs go to standard output as structured lines and the platform collects them.

== quiz
? What happens to a Node process with no SIGTERM handler when it receives that signal?
+ It terminates without finishing active requests
- It ignores the signal
- It waits for all requests and then exits
- It restarts itself
= Graceful behaviour has to be written.

? What does `server.close()` do?
+ Stops accepting new connections and calls back when active ones finish
- Kills every active request immediately
- Exits the process with code 1
- Restarts the listening socket
= It drains rather than aborts.

? A readiness check fails. What should the platform do?
+ Stop sending traffic to that instance
- Delete the deployment
- Restart the database
- Double the number of requests
= Readiness is about routing; liveness is about restarting.

? Why avoid `CMD npm start` in a container?
+ Signals may not be passed through to the Node process
- npm cannot read package.json in containers
- It disables networking
- It prevents environment variables
= The intermediate process can swallow or delay SIGTERM.

? Why must a schema change suit both old and new code?
+ Both versions run at the same time during a rolling release
- Databases reject new columns
- Node caches the schema on disk
- Containers share one process
= Removing something the old version reads would break it mid-rollout.
