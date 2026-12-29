@@ 1 Node runtime and npm
== why
Node.js is the V8 JavaScript engine plus a set of system libraries for files, networking and processes. npm ships with it and installs packages into your project. Knowing which Node version runs your code, and exactly which packages were installed, explains most "it works on my machine" reports. The same language is used as in the browser, but the globals differ: there is no window or document, and there is a process object.
== concepts
- **LTS release** — A long-term support line that receives fixes for years; production should run a supported one.
- **package.json** — Lists the project's name, scripts, dependencies and the version ranges it accepts.
- **package-lock.json** — Records the exact version of every installed package, including indirect ones.
- **npm ci** — Deletes `node_modules` and installs precisely what the lockfile says.
- **Scripts and npx** — `npm run name` runs a command from `package.json` with local binaries on the path; `npx` runs a package's binary.
== example
A new project is created and given a start script.

```bash
$ mkdir probe && cd probe
$ npm init -y
$ npm pkg set scripts.start="node index.js"
$ echo 'console.log(process.version, process.platform, process.arch)' > index.js
$ npm start

> probe@1.0.0 start
> node index.js

v24.12.0 linux x64
```

The two `>` lines are npm naming the script it runs; the last line is your program reporting the runtime it actually got, which is worth checking in any environment.
== fail
**1. `npm ci` stops because package.json and the lockfile are not in sync.**

Someone edited dependencies without updating the lockfile. Run `npm install`, commit both files, and keep `npm ci` in the pipeline.

**2. `npm warn EBADENGINE Unsupported engine`.**

A package declares an `engines.node` range that excludes your version. Switch to a supported Node release, or choose a package version that supports yours.

**3. `EACCES: permission denied` on `npm install -g`.**

Global packages are being written to a system directory. Use a Node version manager so the prefix is in your home folder, rather than running npm with `sudo`.
== real
Repositories pin the Node major version in `engines` and in a version-manager file so laptops, CI and containers match. Lockfile changes are reviewed because they change what code ships.
== quiz
? Which command installs exactly what the lockfile records?
+ npm ci
- npm update
- npm init
= It also fails if the two files disagree.
? What is stored in `node_modules`?
+ The installed packages
- The Node binary's source
- Environment variables
= It is rebuilt from the lockfile and is not committed.
? Where does `npm run` find locally installed commands?
+ node_modules/.bin
- /usr/sbin
- package-lock.json
= npm adds it to PATH for the script.

@@ 2 Modules, ESM, and package.json
== why
Node has two module systems: CommonJS, with `require`, and ECMAScript modules, with `import`. The file extension and the `type` field in `package.json` decide how each file is read. Getting this wrong produces errors at startup that look mysterious until you know the rule. Most published packages now have to consider both kinds of caller, so you will meet the two systems side by side in real projects.

```mermaid
flowchart TD
  f["file"] --> e{"extension"}
  e -- ".mjs" --> esm["ES module"]
  e -- ".cjs" --> cjs["CommonJS"]
  e -- ".js" --> t{"nearest package.json type"}
  t -- "module" --> esm
  t -- "commonjs" --> cjs
```
== concepts
- **type field** — `"module"` makes `.js` files ES modules; `"commonjs"` makes them CommonJS.
- **Full specifiers** — Relative ESM imports need the file extension, as in `./math.js`.
- **exports field** — Declares which paths of a package others may import.
- **require of ESM** — Current LTS releases can `require()` an ES module that has no top-level await.
- **import.meta.dirname** — The ESM replacement for `__dirname`.
== example
A local package exposes one public entry and keeps its helper private.

```js
// package.json: {"name":"units","type":"module","exports":"./index.js"}
// index.js
export const toKiB = (bytes) => bytes / 1024;
// check.js
import { toKiB } from 'units';
console.log(toKiB(4096), import.meta.filename.endsWith('check.js'));
```

```bash
$ node check.js
4 true
```

A package can import itself by name once it has `exports`, so this proves the public entry resolves. Importing `units/internal.js` would fail because it is not exported.
== fail
**1. `ReferenceError: require is not defined in ES module scope`.**

The file is treated as ESM. Use `import`, call `createRequire(import.meta.url)`, or rename the file to `.cjs`.

**2. `ERR_MODULE_NOT_FOUND` for `./utils`.**

ESM does not guess extensions or directory indexes for relative paths. Write `./utils.js` or `./utils/index.js`.

**3. `ERR_PACKAGE_PATH_NOT_EXPORTED`.**

The import reaches a file that the package's `exports` map does not list. Use the documented entry point, or add the subpath to your own package.
== real
Library authors treat `exports` as their public API so internal files can be moved freely. Application teams migrating to ESM convert leaf modules first and check scripts and test tooling along the way.
== quiz
? With `"type": "module"`, how is `tool.cjs` read?
+ As CommonJS
- As an ES module
- As JSON
= The explicit extension wins over `type`.
? Which relative import works in ESM?
+ import x from './x.js'
- import x from './x'
- import x from 'x.js'
= The extension is required, and a bare name means a package.
? What does `exports` control?
+ Which package paths can be imported
- Which variables are global
- Which Node version runs
= Unlisted paths are blocked.

@@ 3 HTTP servers and Express
== why
The built-in `node:http` module already serves requests: you get a request stream and a response stream, and everything else is up to you. Seeing that level first makes it clear what a framework such as Express adds, namely routing, body parsing and a middleware chain. It also explains error messages from frameworks, because underneath them every request and response is still one of these two objects.
== concepts
- **createServer** — Takes a callback that runs once per request.
- **Response head** — Status and headers must be set before the body is written.
- **Ending the response** — `res.end()` finishes it; without that the client keeps waiting.
- **Request body stream** — Arrives in chunks that you collect, or let a parser collect.
- **Express layer** — `express()` is itself a request callback with routing built on top.
== example
A dependency-free server reports health and rejects everything else.

```js
// health.mjs
import http from 'node:http';
http.createServer((req, res) => {
  if (req.method === 'GET' && req.url === '/healthz') {
    res.writeHead(200, { 'Content-Type': 'text/plain' });
    return res.end('ok\n');
  }
  res.writeHead(404).end();
}).listen(8080);
```

```bash
$ curl -s -w '%{http_code}\n' http://localhost:8080/healthz
ok
200
$ curl -s -w '%{http_code}\n' http://localhost:8080/admin
404
```

The routing here is a hand-written `if`; once there are many paths and parameters, Express replaces it with `app.get(path, handler)`.
== fail
**1. `Error: listen EADDRINUSE: address already in use :::8080`.**

Another process owns the port, often an earlier copy of this server. Find it with `lsof -i :8080` and stop it, or choose a different port.

**2. `ERR_HTTP_HEADERS_SENT`.**

The code responds twice, usually because a `return` is missing after the first reply. Return immediately after sending.

**3. The server is unreachable from outside its container.**

It was told to listen on `127.0.0.1`, which only accepts local connections. Listen on `0.0.0.0` inside the container and restrict exposure with the network.
== real
Small health and metrics endpoints are often written with `node:http` to avoid dependencies, while product APIs use a framework. Both sit behind a reverse proxy or load balancer that terminates TLS.
== quiz
? What happens if a handler never calls `res.end()` or an equivalent?
+ The request stays open
- Node replies 200 automatically
- The server restarts
= Nothing else completes the response.
? Where does `req.url` point for `GET /healthz?x=1`?
+ /healthz?x=1
- /healthz only
- The full https address
= It holds path and query string.
? What does Express add over `node:http`?
+ Routing and middleware
- A JavaScript engine
- The TCP stack
= It builds on the same server.

@@ 4 Async patterns and error handling
== why
Almost every Node operation that touches the network or disk is asynchronous. Promises with `async` and `await` keep that readable, but errors follow different paths in promises, callbacks and event emitters. A failure that nobody catches can terminate the whole process and every request in it. The patterns here decide what happens when a dependency is slow or broken, which is when a service's design is really tested.
== concepts
- **await** — Pauses the async function, not the thread, until the promise settles.
- **Promise.all** — Runs operations together and rejects as soon as one fails.
- **Promise.allSettled** — Waits for all and reports each outcome.
- **error event** — An emitter such as a socket throws if `error` fires with no listener.
- **AbortSignal.timeout** — Produces a signal that cancels a `fetch` or other operation after a delay.
== example
Three checks run together and a slow or failing one does not hide the others.

```js
// checks.mjs
import { setTimeout as sleep } from 'node:timers/promises';
const checks = [
  sleep(20, 'dns ok'),
  Promise.reject(new Error('db refused')),
  sleep(10, 'cache ok'),
];
for (const r of await Promise.allSettled(checks)) {
  console.log(r.status, r.value ?? r.reason.message);
}
```

```bash
$ node checks.mjs
fulfilled dns ok
rejected db refused
fulfilled cache ok
```

Results keep the order of the input array, not the order of completion, and the rejection is data rather than a crash.
== fail
**1. The process exits with a stack trace after a background task.**

A promise rejected with no handler, which Node treats as fatal by default. `await` it, or attach `.catch` where it is started.

**2. `try/catch` does not catch the error.**

The function was called without `await`, or the failure arrives in a later callback. Await the promise inside the `try`, and use the promise version of the API.

**3. A loop with `forEach(async ...)` finishes before the work does.**

`forEach` ignores returned promises. Use `for...of` with `await` for sequence, or `Promise.all` over `map` for concurrency.
== real
Services set timeouts on every outbound call so one stuck dependency cannot pile up requests. Unexpected errors are logged and the process is allowed to restart under a supervisor rather than continue in an unknown state.
== quiz
? Which waits for every promise even if some reject?
+ Promise.allSettled
- Promise.all
- Promise.race
= It never rejects on an individual failure.
? What does `await` block?
+ Only the current async function
- The whole event loop
- All other processes
= Other callbacks keep running.
? An emitter fires `error` with no listener. What happens?
+ The error is thrown
- It is ignored
- The event is queued
= Always listen for `error`.

@@ 5 File I/O and streams
== why
Reading a whole file into memory is simple and fine for small ones. Streams process data piece by piece, so a program with little memory can handle a file of many gigabytes. Backpressure makes a fast reader wait for a slow writer instead of buffering everything. Log processing, uploads and exports are typical jobs where the difference decides whether a process survives or is killed for using too much memory.

```mermaid
flowchart LR
  r["readable"] --> t["transform"] --> w["writable"]
  w -. "backpressure" .-> r
```
== concepts
- **fs/promises** — Promise-based file functions such as `readFile`, `writeFile` and `readdir`.
- **Stream kinds** — Readable, writable, duplex and transform.
- **pipeline** — Connects streams, propagates errors and cleans up all of them.
- **highWaterMark** — The buffer level at which a stream signals that it wants a pause.
- **Path safety** — `path.resolve` and `path.relative` check that a user-supplied name stays inside a directory.
== example
A log file is compressed without loading it into memory.

```js
// gz.mjs
import { createReadStream, createWriteStream } from 'node:fs';
import { stat } from 'node:fs/promises';
import { pipeline } from 'node:stream/promises';
import { createGzip } from 'node:zlib';

await pipeline(createReadStream('app.log'), createGzip(), createWriteStream('app.log.gz'));
console.log((await stat('app.log.gz')).size < (await stat('app.log')).size);
```

```bash
$ yes 'GET /healthz 200' | head -n 100000 > app.log
$ node gz.mjs
true
$ gzip -dc app.log.gz | wc -l
100000
```

The decompressed line count matches the input, and memory use would stay similar for a file a hundred times larger.
== fail
**1. `ENOENT: no such file or directory, open 'config.json'`.**

Relative paths resolve from the current working directory, not from the script. Build the path from `import.meta.dirname`.

**2. `JavaScript heap out of memory` while processing an export.**

The code uses `readFile` or collects every chunk into an array. Process the file as a stream and write results as you go.

**3. `EMFILE: too many open files`.**

Thousands of files were opened at once with `Promise.all`. Limit concurrency to a small batch and close handles.
== real
Upload handlers, log shippers and data exports pipe directly between disk, compression and object storage. `pipeline` is preferred over `.pipe()` because it reports errors from every stage.
== quiz
? What does backpressure do?
+ Slows the producer when the consumer falls behind
- Encrypts the data
- Deletes old chunks
= It keeps buffers bounded.
? Why use `pipeline` instead of chaining `.pipe()`?
+ It handles errors and cleanup for all streams
- It runs on multiple threads
- It skips buffering entirely
= `.pipe()` does not forward errors.
? What is a relative path resolved against?
+ The current working directory
- The script's directory
- The home directory
= Starting from elsewhere changes the result.

@@ 6 Testing with Jest
== why
Jest is a test runner with assertions, mocks and coverage in one package. Tests let you change code and learn within seconds whether behaviour moved. The most useful ones check what a function returns or does for given inputs, including the awkward inputs, rather than how it is written inside. Jest works with CommonJS out of the box, while native ES modules still need extra configuration that is worth knowing about before you start.
== concepts
- **test and expect** — A named case and a matcher such as `toBe`, `toEqual` or `toThrow`.
- **toBe versus toEqual** — Identity for primitives against recursive value comparison for objects.
- **Async tests** — Return or await the promise, using `resolves` and `rejects` matchers.
- **Mocks** — `jest.fn()` records calls so you can check what a collaborator received.
- **Fake timers** — `jest.useFakeTimers()` advances time without waiting.
== example
A CommonJS function that parses sizes is tested for good and bad input.

```js
// size.js
module.exports = (text) => {
  const m = /^(\d+)(KB|MB)$/.exec(text);
  if (!m) throw new RangeError(`bad size: ${text}`);
  return Number(m[1]) * (m[2] === 'MB' ? 1024 : 1);
};
// size.test.js
const toKb = require('./size');
test('converts megabytes', () => expect(toKb('2MB')).toBe(2048));
test('rejects junk', () => expect(() => toKb('big')).toThrow(RangeError));
```

```text
$ npx jest
PASS ./size.test.js
  ✓ converts megabytes (1 ms)
  ✓ rejects junk (6 ms)

Test Suites: 1 passed, 1 total
Tests:       2 passed, 2 total
```

Timings vary. The error case passes a function to `expect`, so Jest can call it and catch the throw.
== fail
**1. A test of async code passes although the code is broken.**

The promise was neither returned nor awaited, so the test ended first. Await the assertion, as in `await expect(p).rejects.toThrow()`.

**2. `Cannot use import statement outside a module`.**

Jest's default loading is CommonJS. Configure a transform such as `babel-jest`, or run native ESM with `NODE_OPTIONS=--experimental-vm-modules`.

**3. `Jest did not exit one second after the test run has completed`.**

A server, timer or database connection is still open. Close it in `afterAll`; `--detectOpenHandles` helps find it.
== real
CI runs the suite on each pull request and blocks merging on failure. Teams write a test that reproduces a bug before fixing it so it cannot return unnoticed.
== quiz
? Which matcher compares two objects by value?
+ toEqual
- toBe
- toHaveBeenCalled
= `toBe` checks identity.
? How do you assert that a function throws?
+ expect(() => fn()).toThrow()
- expect(fn()).toThrow()
- expect(fn).toBe(Error)
= Jest must be the one to call it.
? What does `jest.fn()` give you?
+ A mock that records its calls
- A new test file
- A coverage report
= Arguments can be asserted afterwards.

@@ 7 Environment and configuration
== why
The same build should run on a laptop, in staging and in production, with differences supplied from outside as environment variables. Read them once at startup, convert and validate them, and fail immediately when something is missing. That turns a mid-request surprise into a clear boot error. Keeping these values out of the code also means a password can be changed without editing, reviewing and rebuilding the application.
== concepts
- **process.env** — An object of strings inherited from the parent process.
- **--env-file** — A Node flag that loads variables from a file without a package.
- **Precedence** — A variable already set in the environment wins over the env file.
- **NODE_ENV** — A convention many libraries read; `production` enables their production behaviour.
- **Config module** — One file that reads, validates and exports settings for the rest of the code.
== example
A config module refuses to start without a database URL.

```js
// config.mjs
const required = (name) => {
  if (!process.env[name]) throw new Error(`missing ${name}`);
  return process.env[name];
};
export const config = { db: required('DATABASE_URL'), port: Number(process.env.PORT ?? 3000) };
console.log(config.port, typeof process.env.PORT);
```

```bash
$ printf 'DATABASE_URL=postgres://localhost/app\nPORT=4000\n' > .env
$ node --env-file=.env config.mjs
4000 string
$ PORT=5000 node --env-file=.env config.mjs
5000 string
```

The shell value overrode the file, and the variable is a string until the module converts it.
== fail
**1. A flag set to `false` still behaves as enabled.**

Any non-empty string is truthy. Compare explicitly, as in `process.env.DEBUG === 'true'`.

**2. `node: .env: not found`.**

The path given to `--env-file` does not exist, which is normal in production where no file is shipped. Use `--env-file-if-exists` when the file is optional.

**3. A password ends up in Git history.**

The `.env` file was committed. Add it to `.gitignore`, commit a sample with empty values, and rotate the exposed secret, since deleting the file does not remove history.
== real
Production values come from the orchestrator or a secrets manager, not from files in the image. Startup logs list which settings were loaded while masking their values.
== quiz
? What type is every value in `process.env`?
+ String
- Number when it looks like one
- Boolean
= Convert explicitly.
? A variable is set in both the shell and the `--env-file`. Which wins?
+ The shell environment
- The file
- Neither, Node errors
= Existing environment values take precedence.
? Why validate configuration at startup?
+ To fail before serving traffic
- To encrypt the values
- To speed up requests
= The error appears at deploy time.

@@ 8 Security middleware
== why
Security middleware applies defences to every request in one place: safe response headers, limits on how often and how much a client may send, and control over which web origins may call you. It reduces common risks but does not replace authorisation checks or input validation in your own code. Apply it early, since retrofitting limits after clients have come to depend on unrestricted access is awkward and often breaks them.
== concepts
- **helmet** — Sets protective headers such as `Content-Security-Policy` and `Strict-Transport-Security`.
- **Rate limiting** — Caps requests per client in a time window and answers `429`.
- **CORS** — Tells browsers which origins may read responses; it does not stop non-browser clients.
- **Body size limit** — `express.json({ limit })` rejects oversized payloads with `413`.
- **Dependency audit** — `npm audit` reports installed packages with known vulnerabilities.
== example
A login route allows three attempts per minute from each address.

```js
import express from 'express';
import helmet from 'helmet';
import { rateLimit } from 'express-rate-limit';

const app = express();
app.use(helmet());
app.post('/login', rateLimit({ windowMs: 60_000, limit: 3 }), (req, res) => res.sendStatus(401));
app.listen(3000);
```

```bash
$ for i in 1 2 3 4; do curl -s -o /dev/null -w '%{http_code} ' -X POST http://localhost:3000/login; done
401 401 401 429
```

The fourth attempt is stopped before the handler runs, and every response also carries helmet's headers.
== fail
**1. All users share one rate limit behind a load balancer.**

Every request appears to come from the proxy's address. Set `app.set('trust proxy', 1)` for exactly the number of proxies in front of you.

**2. The browser reports a CORS error although curl works.**

The server sends no `Access-Control-Allow-Origin` for that site, or the preflight fails. Configure the `cors` package with an explicit origin list.

**3. Limits reset randomly and allow too many tries.**

Counters live in each process's memory. Use a shared store such as Redis when running several instances.
== real
Teams put shared middleware in an internal package so every service starts with the same baseline. Edge gateways often add a second layer of rate limiting in front.
== quiz
? Which status indicates too many requests?
+ 429
- 413
- 403
= Rate limiters reply with it.
? Who enforces CORS?
+ The browser
- The database
- curl
= Other clients ignore it.
? What does a body limit protect against?
+ Memory exhaustion from huge payloads
- Weak TLS
- SQL injection
= Oversized requests are refused early.

@@ 9 Performance and clustering
== why
One Node process runs your JavaScript on one main thread, so a single instance uses about one CPU core for that code. Clustering runs several processes sharing a port; worker threads move heavy computation off the main thread. Measure first, because a slow database query is not fixed by more processes. Adding processes also adds memory use and database connections, so the right number is something you test rather than assume from the core count.
== concepts
- **cluster** — A primary process forks workers that share the listening socket.
- **worker_threads** — Threads inside one process for CPU-bound work, communicating by messages.
- **availableParallelism** — `os.availableParallelism()` suggests how many parallel workers make sense.
- **Separate memory** — Cluster workers do not share variables, so shared state needs an external store.
- **CPU profile** — `node --cpu-prof` records where time went.
== example
Four workers answer on one port and report which process served.

```js
// web.mjs
import cluster from 'node:cluster';
import http from 'node:http';

if (cluster.isPrimary) {
  for (let i = 0; i < 4; i++) cluster.fork();
  cluster.on('exit', (w) => { console.log('worker died', w.process.pid); cluster.fork(); });
} else {
  http.createServer((req, res) => res.end(`${process.pid}\n`)).listen(3000);
}
```

```bash
$ for i in 1 2 3; do curl -s http://localhost:3000; done
41822
41823
41824
```

Process ids differ per run. Different ids show connections being spread across workers, and the `exit` handler replaces any that crash.
== fail
**1. Users are logged out at random after clustering.**

Sessions were kept in process memory and the next request reaches another worker. Store them in Redis or a database.

**2. A scheduled job runs four times.**

Every worker starts the same timer. Run scheduling in one dedicated process.

**3. Clustering inside containers uses too much memory.**

Each worker is a full Node process, and the container already has a small CPU limit. Run one process per container and let the orchestrator scale replicas.
== real
On virtual machines, clustering or a process manager uses all cores; on Kubernetes, replicas usually do that job. Image resizing and report generation go to worker threads or a separate service.
== quiz
? Do cluster workers share JavaScript variables?
+ No, each has its own memory
- Yes, all of them
- Only global ones
= They are separate processes.
? Which suits a CPU-heavy calculation inside a server?
+ Worker threads
- A larger setTimeout
- More await keywords
= The main thread stays free.
? What should precede adding processes?
+ Measuring where the time goes
- Removing error handling
- Upgrading npm
= The bottleneck may be elsewhere.

@@ 10 Production deployment
== why
Production Node needs more than `node app.js` in a terminal. Something must restart it, send it traffic only when ready, and stop it without cutting off requests in flight. A container image with locked dependencies and a clean shutdown handler covers most of that. Each of these is cheap to add at the start and painful to discover missing during the first busy release.
== concepts
- **Production install** — `npm ci --omit=dev` leaves test and build tools out.
- **SIGTERM** — The signal orchestrators send to ask a process to stop.
- **server.close** — Stops accepting connections and calls back once active ones finish.
- **Readiness** — A check that says whether this instance should receive traffic now.
- **Non-root user** — Official Node images include a `node` user to run the app.
== example
The image and the shutdown handler work together.

```text
FROM node:24-slim
WORKDIR /app
COPY package*.json ./
RUN npm ci --omit=dev
COPY . .
USER node
CMD ["node", "server.js"]
```

```js
// at the end of server.js
process.on('SIGTERM', () => {
  console.log('draining');
  server.close(() => process.exit(0));
});
```

```bash
$ docker stop api && docker logs api
api
draining
```

`docker stop` sends SIGTERM first, and the log line shows the application received it and drained rather than being killed.
== fail
**1. Deployments drop requests and containers take ten seconds to stop.**

The process is started through a shell or `npm start` and does not get or handle SIGTERM. Run `node` directly in exec form and add the handler.

**2. `Cannot find module` only in production.**

A package needed at runtime is listed under `devDependencies`. Move it to `dependencies`.

**3. The container restarts with exit code 137.**

It was killed, commonly for exceeding the memory limit. Check the platform's reason, look for leaks, and size the limit and `--max-old-space-size` together.
== real
Pipelines build one image, scan it and promote that same image through environments. Rolling updates rely on readiness checks and graceful shutdown to stay invisible to users.
== quiz
? Which signal does `docker stop` send first by default?
+ SIGTERM
- SIGKILL
- SIGHUP
= SIGKILL follows only after a grace period.
? What does `--omit=dev` do?
+ Skips devDependencies
- Removes the lockfile
- Disables logging
= The image stays smaller.
? Why run the container as `node` instead of root?
+ To limit damage if the app is compromised
- To open more ports below 1024
- To speed up startup
= Least privilege.
