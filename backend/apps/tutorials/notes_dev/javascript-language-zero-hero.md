@@ 1 Syntax, types, and variables
== why
JavaScript is dynamically typed: values have types, variables do not. There are seven primitive types (string, number, bigint, boolean, undefined, symbol, null) and everything else is an object. `const` and `let` declare block-scoped bindings. Knowing where values are converted automatically prevents a large share of everyday bugs. The language runs in browsers, servers and build scripts, so these fundamentals apply to every later module in the course.
== concepts
- **const and let** — `const` cannot be reassigned, though an object it holds can still change; `let` can be reassigned.
- **Temporal dead zone** — a `let` or `const` binding cannot be read before its declaration line runs.
- **=== versus ==** — strict equality compares without conversion; loose equality converts operand types first.
- **Falsy values** — `false`, `0`, `-0`, `0n`, `""`, `null`, `undefined` and `NaN`.
- **Floating point** — `number` is a 64-bit float, so many decimals are approximate and integers are exact only up to `Number.MAX_SAFE_INTEGER`.
== example
Probe a few surprising values in Node.

```
$ node
> typeof null
'object'
> 0.1 + 0.2
0.30000000000000004
> '5' + 1
'51'
> '5' - 1
4
> Number('12px')
NaN
```

`+` joins strings while `-` converts to numbers, and `typeof null` is a long-standing quirk of the language.
== fail
**1. A total reads `100200` instead of `300`.**

Form values are strings, so `+` concatenated them. Convert with `Number(value)` at the boundary and reject `NaN`.

**2. `ReferenceError: Cannot access 'total' before initialization`.**

A `let` or `const` was used above its declaration in the same scope, often because an inner declaration shadows an outer name. Move the declaration up or rename the inner one.

**3. A valid quantity of `0` is replaced by the default.**

The code used `qty || 1`, and `0` is falsy. Use `qty ?? 1`, which substitutes only for `null` and `undefined`.
== real
Teams default to `const`, forbid `==` through linting and convert external input once, where it enters. Money is handled in integer minor units or a decimal library rather than floats.
== quiz
? What is `typeof []`?
+ 'object'
- 'array'
- 'list'
= Use `Array.isArray()` to detect arrays.
? What does `0 ?? 5` evaluate to?
+ 0
- 5
- undefined
= `??` falls back only on null or undefined.
? Can you push to a `const` array?
+ Yes, only reassignment is forbidden
- No, const freezes contents
- Only once
= `const` fixes the binding, not the value.

@@ 2 Functions, scope, and closures
== why
Functions are values that can be stored, passed and returned. A function keeps access to the variables of the scope where it was written, even after that scope has finished; this is a closure. Closures provide private state and power callbacks, while `this` follows a different rule based on how a function is called. Understanding these two rules explains most surprising values seen inside event handlers, timers and loops.
== concepts
- **Lexical scope** — name lookup follows the nesting in the source code, not the chain of callers.
- **Closure** — a function together with the surrounding bindings it refers to; it sees their current values.
- **Arrow functions** — have no own `this` or `arguments`, taking both from the enclosing scope.
- **this** — for a normal function it depends on the call: `obj.f()` passes `obj`, a bare `f()` does not.
- **Default and rest parameters** — `function f(a = 1, ...others)` handle missing and extra arguments.
== example
Each call to the factory creates its own private counter.

```js
function makeCounter() {
  let count = 0;
  return () => ++count;
}
const a = makeCounter();
const b = makeCounter();
console.log(a(), a(), b());
for (var i = 0; i < 3; i++) setTimeout(() => console.log('var', i));
for (let j = 0; j < 3; j++) setTimeout(() => console.log('let', j));
```

```
1 2 1
var 3
var 3
var 3
let 0
let 1
let 2
```

`var` gives all callbacks one shared binding; `let` creates a fresh one per iteration.
== fail
**1. `TypeError: Cannot read properties of undefined` inside a method used as a callback.**

Passing `user.save` detaches it from `user`, so `this` is lost. Pass `() => user.save()` or `user.save.bind(user)`.

**2. A timer keeps printing an old value.**

The closure captured a `const` copied from state at setup time. Read the current value from the object that holds it when the callback runs, or recreate the timer when it changes.

**3. Memory grows as listeners are added.**

Each listener closes over large data and is never removed. Remove it with `removeEventListener` or an `AbortSignal` when the view closes.
== real
Closures appear in event handlers, middleware factories, memoisation and module-private state. Debuggers list captured variables under a "Closure" scope, which helps explain stale values.
== quiz
? What does a closure retain?
+ Access to variables from its defining scope
- A frozen copy of all globals
- The caller's local variables
= Scope is lexical and live.
? Where does an arrow function get `this`?
+ From the enclosing scope
- From the object it is called on
- It is always window
= Arrows do not bind their own `this`.
? Why does the `var` loop log 3 three times?
+ All callbacks share one `i`, read after the loop ends
- Timers run in reverse
- `var` increments twice
= The callbacks run once the loop has finished.

@@ 3 Objects, arrays, and prototypes
== why
Objects hold keyed properties and arrays are objects with numeric keys and a `length`. Each object links to a prototype, and a missing property is looked up along that chain; `class` syntax is a readable layer over this. Variables hold references, so two names can point at one object. Nearly all application data takes these shapes, so copying and lookup behaviour decides whether one change leaks into another part of the program.

```mermaid
flowchart LR
  i["instance"] --> p["Class.prototype"] --> o["Object.prototype"] --> n["null"]
```
== concepts
- **Reference semantics** — assigning or passing an object shares it; no copy is made.
- **Shallow copy** — spread `{...obj}` copies one level; nested objects stay shared.
- **Prototype chain** — property lookup continues to the prototype until found or `null`.
- **Array methods** — `map`, `filter` and `reduce` return results; `push`, `splice` and `sort` change the array.
- **Map and Set** — collections that accept any key type and keep insertion order.
== example
Copy an order and change the copy.

```js
const order = { id: 7, ship: { city: 'Pune' } };
const shallow = { ...order };
const deep = structuredClone(order);
shallow.ship.city = 'Goa';
console.log(order.ship.city, deep.ship.city);
console.log([10, 9, 1].sort(), [10, 9, 1].toSorted((a, b) => a - b));
```

```
Goa Pune
[ 1, 10, 9 ] [ 1, 9, 10 ]
```

The spread shared `ship`; `structuredClone` did not. Default sorting compares values as strings.
== fail
**1. Editing a draft also changes the saved record.**

The draft is a shallow copy and the edit touched a nested object. Copy each level you change, or use `structuredClone` for plain data.

**2. Prices sort as 1, 10, 9.**

`sort()` without a comparator converts to strings. Pass `(a, b) => a - b`, and use `toSorted` when the original must not change.

**3. A lookup table says `constructor` already exists.**

A plain object inherits keys from `Object.prototype`. Check with `Object.hasOwn(obj, key)`, or use a `Map` for keys that come from users.
== real
Data from APIs is reshaped with array methods, and state is usually updated by creating new objects so changes are detectable. Untrusted keys are kept out of plain objects to avoid prototype pollution.
== quiz
? What does `{...a}` copy?
+ Own enumerable properties, one level deep
- The whole object graph
- Only the prototype
= Nested objects remain shared.
? Which method mutates the array?
+ splice
- map
- filter
= `splice` removes or inserts in place.
? Where is a missing property searched next?
+ On the object's prototype
- In global variables
- In local storage
= The chain is followed until null.

@@ 4 Async: promises and async/await
== why
JavaScript runs your code on one thread and hands waiting work, such as network calls, to the runtime. A promise represents a result that arrives later. `await` pauses only the current async function. Microtasks such as promise reactions run before the next timer or input event. Getting this ordering wrong produces results that are missing, stale or out of sequence, often only when the network is slow.

```mermaid
flowchart LR
  s["current script"] --> m["all microtasks"] --> t["next task: timer, I/O, event"] --> m
```
== concepts
- **Promise states** — pending, then fulfilled or rejected once; it never changes again.
- **async function** — always returns a promise; a thrown error becomes a rejection.
- **Promise.all** — waits for all and rejects on the first failure; `allSettled` reports every outcome.
- **Microtask queue** — promise callbacks run after the current script and before timers.
- **Cancellation** — promises cannot be cancelled by themselves; pass an `AbortSignal` to the operation.
== example
Order of execution across the three kinds of work.

```js
console.log('A');
setTimeout(() => console.log('D'), 0);
(async () => {
  await null;
  console.log('C');
})();
console.log('B');
```

```
A
B
C
D
```

The code after `await` is a microtask, so it runs after the synchronous lines and before the zero-delay timer.
== fail
**1. The function returns before the work is done.**

`array.forEach(async ...)` ignores the returned promises. Use `for...of` with `await` for sequence, or `await Promise.all(array.map(...))` for concurrency.

**2. Node exits with an unhandled rejection.**

A promise failed and nothing awaited it or attached `catch`. Await every promise inside `try`, or handle it where it is started.

**3. A page load takes the sum of all request times.**

Independent requests are awaited one by one. Start them together and await them with `Promise.all`, limiting the number if the server cannot take them all at once.
== real
Services wrap every external call with a timeout and decide which failures are retried. Lint rules for floating promises catch forgotten `await` before production does.
== quiz
? Which runs first, a resolved `.then` callback or `setTimeout(fn, 0)`?
+ The then callback
- The timer
- They run in parallel
= Microtasks drain before the next task.
? What does an async function return?
+ A promise
- The raw value immediately
- A generator
= Returned values are wrapped.
? One of three calls fails under `Promise.all`. What happens?
+ The combined promise rejects, the others keep running
- The others are cancelled
- It fulfils with two results
= Rejection does not abort work already started.

@@ 5 Modules ESM and bundlers
== why
ES modules give each file its own scope with explicit `import` and `export`. Browsers and Node load them directly. A bundler such as Vite, Rollup, webpack or esbuild follows the import graph to combine, minify and split files, removing exports nothing uses when it can prove that is safe. The module format also decides how paths are written, so mixing the older CommonJS style with ES modules is a common source of errors.
== concepts
- **Named and default exports** — named imports must match the export name; a default import may be named freely.
- **Live bindings** — an import reflects later changes made by the exporting module and cannot be reassigned by the importer.
- **Dynamic import** — `import()` returns a promise and lets a bundler split code into separate chunks.
- **ESM in Node** — files ending `.mjs`, or `.js` under `"type": "module"`, are ES modules.
- **Tree shaking** — dropping unused exports, hindered by modules with import-time side effects.
== example
Two modules run directly by Node.

```js
// counter.mjs
export let count = 0;
export function increment() { count++; }

// main.mjs
import { count, increment } from './counter.mjs';
increment();
console.log(count);
```

```
$ node main.mjs
1
```

The importer sees 1 because the binding is live; writing `count = 5` in `main.mjs` would throw a `TypeError`.
== fail
**1. `SyntaxError: Cannot use import statement outside a module`.**

Node or the browser is treating the file as a classic script. Set `"type": "module"` or use `.mjs`; in HTML use `<script type="module">`.

**2. `ERR_MODULE_NOT_FOUND` for `./utils`.**

Node's ESM resolver does not guess extensions. Write `./utils.js` in full.

**3. Two modules import each other and one value is not initialised.**

The cycle makes one module evaluate before the other has defined its binding. Move the shared piece into a third module that imports neither.
== real
Applications use a bundler with route-level dynamic imports to keep the first download small. Bundle analysis is run when a single import drags in a whole library.
== quiz
? What does `import()` return?
+ A promise for the module namespace
- The default export synchronously
- A file path
= It loads on demand.
? How does Node treat `.js` with `"type": "module"`?
+ As an ES module
- As CommonJS
- As JSON
= The package field selects the format.
? What helps a bundler remove unused code?
+ Static imports from side-effect-free modules
- Building import paths from user input
- One giant default object
= Static structure can be analysed.

@@ 6 DOM manipulation and events
== why
The DOM is the live object tree of the page. Scripts query it, change it and react to events. An event travels down to its target and then, for most types, bubbles back up, so one listener on a parent can serve many children, including ones added later. Selecting, updating and listening are the three operations behind menus, filters, dialogs and nearly every other interactive control on a page.

```mermaid
flowchart TD
  d["document"] -->|capture| l["ul"] --> t["button: target"]
  t -->|bubble| l
```
== concepts
- **querySelector** — returns the first match or `null`; `querySelectorAll` returns a static list.
- **textContent** — sets plain text safely; `innerHTML` parses its value as markup.
- **addEventListener** — attaches a handler with options such as `once`, `passive` and `signal`.
- **Delegation** — handle events on an ancestor and find the source with `event.target.closest()`.
- **preventDefault and stopPropagation** — the first cancels the browser's action, the second stops further travel.
== example
One listener manages every delete button in a list.

```js
const list = document.querySelector('#todos');
list.addEventListener('click', (event) => {
  const button = event.target.closest('button[data-id]');
  if (!button) return;
  console.log('delete', button.dataset.id);
  button.closest('li').remove();
});
```

```
(click the second item's button)
delete 2
```

`dataset.id` reads the `data-id` attribute, always as a string, and items added later need no new listener.
== fail
**1. `TypeError: Cannot read properties of null` on startup.**

The script ran before the element existed. Load it with `type="module"` or `defer`, which both run after parsing.

**2. One click fires the action three times.**

The listener is added again on every render, using a new function each time. Attach it once, or pass `{ signal }` and abort before re-attaching.

**3. The form reloads the page and the request is lost.**

The submit handler did not cancel the default. Call `event.preventDefault()` first, then send the data yourself.
== real
Frameworks manage most DOM updates, but delegation, focus handling and third-party widgets still use these APIs. The Elements panel's Event Listeners tab shows what is attached to a node.
== quiz
? Which sets user text without parsing HTML?
+ textContent
- innerHTML
- insertAdjacentHTML
= The value is treated as characters only.
? Why does delegation work for new items?
+ Their events bubble to the ancestor with the listener
- Listeners are copied to new nodes
- The DOM rescans handlers
= The handler lives on the parent.
? What does `preventDefault()` do on submit?
+ Stops the browser's navigation
- Stops bubbling
- Removes the listener
= The default action is cancelled.

@@ 7 Fetch API and HTTP clients
== why
`fetch` sends HTTP requests from browsers and Node and returns a promise for a `Response`. The promise rejects when no response arrives, not when the server answers 404 or 500, so code must check the status. Reading the body is a second asynchronous step. It also supports streaming and cancellation, which matter when responses are large or the user leaves before the answer arrives.
== concepts
- **response.ok** — true for status codes 200 to 299.
- **Body methods** — `json()` and `text()` consume the stream once.
- **Request options** — `method`, `headers` and `body`; objects must be serialised with `JSON.stringify`.
- **AbortSignal.timeout** — rejects the request after a set time, since you should not wait indefinitely.
- **credentials** — controls cookies; cross-origin requests omit them unless set to `include` and the server allows it.
== example
A helper that turns HTTP errors into exceptions.

```js
async function getJSON(url) {
  const res = await fetch(url, { signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

getJSON('https://api.github.com/repos/nodejs/no-such-repo')
  .catch((err) => console.log(err.message));
```

```
HTTP 404
```

Without the `ok` check the code would have parsed the error body and carried on as if it were data.
== fail
**1. `SyntaxError: Unexpected token '<'` from `res.json()`.**

The server returned an HTML error or login page. Check `res.ok` and the `Content-Type`, and log the text of the body to see what arrived.

**2. The server receives `[object Object]`.**

An object was passed as `body` directly. Send `JSON.stringify(data)` with a `Content-Type: application/json` header.

**3. `TypeError: Body is unusable` or "body stream already read".**

The body was consumed twice, typically by logging `text()` and then calling `json()`. Read it once and parse the string, or call `res.clone()` first.
== real
Teams wrap `fetch` in one client module for base URL, auth headers, timeouts and error mapping. Retries are limited to operations that are safe to repeat.
== quiz
? Does `fetch` reject on a 500 response?
+ No
- Yes
- Only for POST
= Check `ok` or `status` yourself.
? How do you send a JSON body?
+ Stringify it and set the content type
- Pass the object as body
- Put it in the URL
= `fetch` does not serialise objects.
? What does `AbortSignal.timeout(3000)` do?
+ Aborts the request after 3 seconds
- Delays it 3 seconds
- Retries 3000 times
= The promise rejects with a timeout error.

@@ 8 Testing with Vitest/Jest
== why
A test runner executes small checks and reports which behaviour broke. Vitest and Jest share a similar `test` and `expect` style; Vitest reuses the Vite toolchain and handles ES modules and TypeScript directly, while Jest often needs extra configuration for them. Good tests assert results, not internal steps. Tests also document what a function is meant to do, and they let you refactor with evidence instead of hope.
== concepts
- **toBe and toEqual** — `toBe` checks identity; `toEqual` compares structure recursively.
- **Async assertions** — `await expect(promise).rejects.toThrow()` must be awaited.
- **Test doubles** — `vi.fn()` in Vitest and `jest.fn()` in Jest record calls and fake returns.
- **Fake timers** — let a test advance time instead of sleeping.
- **Isolation** — each test sets up its own data so order does not matter.
== example
Two tests for a price function, run once.

```js
import { test, expect } from 'vitest';
const total = (items) => items.reduce((sum, i) => sum + i.price * i.qty, 0);

test('adds line totals', () => {
  expect(total([{ price: 5, qty: 2 }, { price: 1, qty: 3 }])).toBe(13);
});
test('empty cart is zero', () => {
  expect(total([])).toBe(0);
});
```

```
$ npx vitest run
 Test Files  1 passed (1)
      Tests  2 passed (2)
```

`run` executes once and exits, while plain `vitest` in a terminal keeps watching for changes.
== fail
**1. A test passes although the promise rejects the wrong way.**

The assertion was not awaited or returned, so the test ended first. Await every `resolves` and `rejects` expectation.

**2. `expected { a: 1 } to be { a: 1 }` fails.**

`toBe` compares references. Use `toEqual`, or `toStrictEqual` when `undefined` properties and class types matter.

**3. Tests pass alone and fail together.**

A mock, timer or shared array carries over between tests. Reset in `beforeEach` or `afterEach`, for example with `vi.restoreAllMocks()` for spies, and create fresh data per test.
== real
Unit tests run on every push, with a smaller set of integration tests around real boundaries. A bug fix usually starts with a test that fails for the reported input.
== quiz
? Which matcher compares object contents?
+ toEqual
- toBe
- toBeDefined
= `toBe` uses identity.
? What does `vi.fn()` create?
+ A mock function that records calls
- A new test file
- A real HTTP server
= You can assert how it was called.
? Why await `expect(p).rejects`?
+ Otherwise the test may finish before the check
- It makes the code faster
- It is required for numbers
= The assertion itself is asynchronous.

@@ 9 Security (XSS, CORS, CSP)
== why
Browser code runs with the user's session, so injected script can act as that user. XSS is the injection; CSP limits what injected code can do. CORS is different: it lets a server permit other origins to read its responses. It does not authenticate anyone or protect an API from non-browser clients. Treat every value from a URL, form, message or third-party API as untrusted until your code has checked it.
== concepts
- **Origin** — scheme, host and port together; the same-origin policy separates them.
- **DOM XSS** — untrusted data reaching sinks such as `innerHTML`, `eval` or a `javascript:` URL.
- **Preflight** — an `OPTIONS` request the browser sends before cross-origin requests that are not "simple".
- **HttpOnly cookies** — hidden from `document.cookie`, which limits theft by script.
- **CSP connect-src** — restricts where scripts may send requests.
== example
Check how an API answers a cross-origin preflight.

```bash
$ curl -si -X OPTIONS https://api.shop.example/orders \
    -H 'Origin: https://app.shop.example' \
    -H 'Access-Control-Request-Method: DELETE'
HTTP/2 204
access-control-allow-origin: https://app.shop.example
access-control-allow-methods: GET, POST, DELETE
access-control-allow-credentials: true
vary: Origin
```

The server names the one allowed origin and method; `curl` itself is never restricted by these headers.
== fail
**1. `blocked by CORS policy` in the console, but the request works in curl.**

The response lacks a matching `Access-Control-Allow-Origin`. Fix it on the API or proxy both under one origin; a client-side header cannot grant permission.

**2. Credentialed requests fail although the API sends `*`.**

Browsers reject the wildcard when cookies are included. Echo an origin from an explicit allowlist, send `Access-Control-Allow-Credentials: true` and add `Vary: Origin`.

**3. A profile link runs script when clicked.**

A user saved a `javascript:` URL as their website. Parse with `new URL()` and accept only `http:` and `https:` before putting it in `href`.
== real
Reviews look for dangerous sinks and for APIs that reflect any origin with credentials. State-changing requests also need CSRF defences such as SameSite cookies and tokens, which CORS does not replace.
== quiz
? Who enforces CORS?
+ The browser
- The DNS server
- curl
= Servers send headers; browsers apply them.
? Which pair has the same origin?
+ https://a.test/x and https://a.test/y
- http://a.test and https://a.test
- https://a.test and https://a.test:8443
= Path does not count; scheme and port do.
? What does an HttpOnly cookie prevent?
+ Scripts reading its value
- The browser sending it
- All CSRF
= It is still attached to requests.

@@ 10 Enterprise JS codebases
== why
In a codebase shared by many developers, the problems are consistency, safe change and reproducible builds more than syntax. A pinned runtime, a committed lockfile, automated linting and tests, and clear module boundaries let a change be reviewed on its merits. Dependencies are part of your code and need the same care. These practices matter most months later, when someone who did not write the module has to change it under time pressure.

```mermaid
flowchart LR
  c["commit"] --> i["npm ci"] --> l["lint"] --> t["test"] --> b["build"]
```
== concepts
- **Lockfile** — records exact dependency versions and integrity hashes.
- **npm ci** — installs strictly from the lockfile and fails if it disagrees with `package.json`.
- **Workspaces** — several packages in one repository linked by the package manager.
- **Static checks** — ESLint for mistakes and a formatter for style, run by machines rather than reviewers.
- **engines and version files** — state which Node versions are supported.
== example
The same steps a pipeline runs, started locally.

```json
{
  "engines": { "node": ">=22" },
  "workspaces": ["packages/*"],
  "scripts": { "lint": "eslint .", "test": "vitest run" }
}
```

```bash
$ npm ci
$ npm run lint && npm test
$ npm ls zod --depth=0 --workspaces
$ npm audit --omit=dev
```

`&&` stops at the first failure; `npm ls` shows which version each workspace really uses, and `npm audit` lists known advisories in runtime dependencies.
== fail
**1. It builds on one laptop and fails in CI.**

CI ran a different Node version or resolved newer packages. Commit the lockfile, use `npm ci` and pin Node through a version file.

**2. A deleted internal function breaks another team at runtime.**

Consumers imported a deep file path that was never meant to be public. Declare the `exports` field so only supported entry points resolve.

**3. A compromised package runs code during install.**

Install scripts execute with your permissions. Review new dependencies, delay very fresh releases, and disable scripts where the project allows it with `--ignore-scripts`.
== real
Platform teams publish shared lint and build configurations and automate dependency updates as small pull requests. Ownership files route each change to the people responsible for that module.
== quiz
? What does `npm ci` do when the lockfile and manifest disagree?
+ Fails
- Updates the lockfile
- Ignores the lockfile
= It never rewrites the lockfile.
? What does the `exports` field control?
+ Which package paths consumers can import
- Which files git tracks
- The Node version
= It defines the public surface.
? Why commit the lockfile?
+ Everyone installs the same dependency tree
- It shrinks node_modules
- It replaces package.json
= Builds become reproducible.
