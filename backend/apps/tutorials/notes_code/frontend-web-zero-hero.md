reading: MDN Web Docs, the React documentation at react.dev, the TypeScript Handbook and the Next.js documentation.

@@ 1 HTML semantics and accessibility
== why
A frontend developer mostly generates HTML, whatever framework sits on top. React components, templates and design systems all end as elements in the DOM, and that is where a user with a keyboard or a screen reader meets your work. A framework does not fix a `div` pretending to be a button; it repeats it on every screen.

In an application the hard problems are dynamic. A single-page app changes the content without a page load, so nothing tells a screen reader that a new view appeared. A dialog opens and focus stays behind it. A form fails and the message is only red text. Static markup rules are necessary, and an application also has to manage focus and announcements.

== inside
The browser exposes an accessibility tree derived from the DOM, with a role, a name and states for each node. Assistive technology reads it and sends actions back.

Focus is the second half. Exactly one element is focused at a time. Tab moves through focusable elements in DOM order. `tabindex="0"` adds an element to that order, `tabindex="-1"` allows focus only from script, and positive values override the order and are almost always a mistake. When the focused element is removed, focus falls back to `body`, so a keyboard user starts again at the top.

Changes that happen away from focus are announced through live regions: an element with `aria-live="polite"` (or `role="status"`) whose content changes is read out. The region must already exist before the text is put into it.

| Situation in an app | What to manage |
|---|---|
| route change | set the title and move focus to the new heading |
| dialog opens | use `dialog.showModal()`, return focus on close |
| item deleted | move focus to a neighbour and announce it |
| async save | announce the result in a status region |
| field error | `aria-invalid` and `aria-describedby` on the input |

> **Rule:** Never remove a focus outline without providing another visible indicator. `:focus-visible` lets you style it for keyboard use.

== diagram
type: flow
title: Handling a client-side route change
- Click: the user follows a link handled by the router
- Render: the new view replaces the old DOM
- Title: document.title is updated to name the view
- Focus: script focuses the main heading so reading starts there
- Announce: the screen reader speaks the newly focused heading

== examples
### A modal dialog from the platform
`showModal` moves focus inside, makes the rest of the page inert and restores focus on close in current browsers.

```html
<!DOCTYPE html>
<button id="open">Delete account</button>
<dialog id="d" aria-labelledby="t">
  <h2 id="t">Delete account?</h2>
  <button id="cancel">Cancel</button>
</dialog>
<script>
const open = document.getElementById("open");
const d = document.getElementById("d");
open.focus();
d.showModal();
console.log(d.open, document.activeElement.id);
open.focus();
console.log("after trying the page:", document.activeElement.id);
d.close();
console.log(d.open, document.activeElement.id);
</script>
```

```output
true cancel
after trying the page: cancel
false open
```

### Keeping focus when content is removed
```html
<!DOCTYPE html>
<ul id="list">
  <li><button>Remove A</button></li>
  <li><button>Remove B</button></li>
  <li><button>Remove C</button></li>
</ul>
<p role="status" id="status"></p>
<script>
function remove(button) {
  const li = button.closest("li");
  const next = li.nextElementSibling || li.previousElementSibling;
  li.remove();
  next?.querySelector("button").focus();
  document.getElementById("status").textContent = button.textContent.replace("Remove", "Removed");
}
const second = document.querySelectorAll("button")[1];
second.focus();
second.closest("li").remove();
console.log(document.activeElement.tagName);
const last = document.querySelectorAll("button")[1];
last.focus();
remove(last);
console.log(document.activeElement.textContent);
console.log(document.getElementById("status").textContent);
</script>
```

The first removal is careless and drops focus on `body`. The second moves it to a neighbour.

```output
BODY
Remove A
Removed C
```

== fail
**1. Lighthouse reports `Form elements do not have associated labels`**

Cause: A placeholder is used instead of a label.

Fix: Add a `label` with `htmlFor` in JSX or `for` in HTML, or wrap the input in the label.

**2. After navigating in a single-page app, the screen reader says nothing**

Cause: No page load occurred, so nothing was announced.

Fix: Update the title and focus the new view's heading (give it `tabindex="-1"`).

**3. A toast message is never read**

Cause: The live region was created together with its text.

Fix: Render an empty `role="status"` container from the start and change only its content.

== practice
Build a list with add and remove buttons and a delete confirmation dialog. Use it with keyboard and screen reader only. It passes when focus is never lost to the top of the page and each change is announced once.

== real
Teams centralise focus handling in router and dialog components, often using accessible primitive libraries for menus and comboboxes. `eslint-plugin-jsx-a11y` catches markup errors while typing, axe runs in component and end-to-end tests, and manual checks cover the flows that matter.

== quiz
? Where does focus go when the focused element is removed?
+ To the document body
- To the next button automatically
- It stays on the removed node visibly
- To the address bar
= Scripts must choose a sensible new target.

? What is `tabindex="-1"` for?
+ Allowing script to focus an element that Tab should skip
- Putting an element first in the tab order
- Disabling clicks
- Hiding it from screen readers
= It is often used on headings and containers.

? When does a live region reliably announce?
+ When it already exists and its content then changes
- When it is inserted already containing the text
- Only when it receives focus
- Only after a page reload
= Assistive tools watch existing regions for changes.

? What does `showModal` add over `show`?
+ The rest of the page becomes inert and the dialog is in the top layer
- A loading spinner
- Form validation
- Persistence across reloads
= `show` opens a non-modal dialog.

? Why are positive `tabindex` values harmful?
+ They create an order that differs from the document and is hard to maintain
- Browsers ignore elements with them
- They remove the element's role
- They only work in forms
= Fix the DOM order instead.

@@ 2 CSS layout, flex, and grid
== why
Application interfaces are nested layouts: a shell with a sidebar and a scrolling content area, a toolbar inside that, a list of rows, each row with an icon, text and actions. Choosing the right layout tool at each level keeps the CSS short. Choosing wrong produces fixed heights, magic numbers and scroll bars in odd places.

Three ideas carry most app layouts. Grid for the two-dimensional shell. Flexbox for one-dimensional groups. And an understanding of which box is allowed to scroll, which is the part tutorials usually skip.

== inside
Layout resolves sizes from two directions. Widths normally come down from the parent: a block fills its container. Heights normally come up from content: a box is as tall as what it holds. That is why `height: 100%` often does nothing, since the parent has no definite height to take a percentage of.

For a region to scroll, its height must be limited and `overflow` set. In a column flex layout, the item with `flex: 1` still refuses to be smaller than its content because of the automatic minimum size. `min-height: 0` removes that, and then `overflow: auto` has something to do.

| Need | Tool |
|---|---|
| page or app shell | grid with rows and columns |
| row of controls | flex with `gap` |
| equal card grid | `repeat(auto-fill, minmax())` |
| one region scrolls, header stays | `min-height: 0` plus `overflow: auto` |
| element over another | grid cell stacking or `position: absolute` |

`position: sticky` keeps an element within its nearest scrolling ancestor once it reaches the given offset. `z-index` only compares elements inside the same stacking context, which properties such as `opacity` below 1 and `transform` create.

> **Watch out:** A huge `z-index` cannot lift an element out of its parent's stacking context. Render overlays near the top of the document, or use the top layer (`dialog`, popover).

== diagram
type: layers
title: Layout layers of a typical application screen
- Viewport: the shell is exactly as tall as the window
- Shell grid: header row and a body row split into sidebar and content
- Scroll region: one constrained box with overflow auto
- Component flex: rows of controls sized by their content
- Overlay: dialogs and menus rendered above everything else

== examples
### Making only the content scroll
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
#app { display: flex; flex-direction: column; height: 400px; }
header { height: 50px; flex: none; }
main { flex: 1; overflow: auto; }
#content { height: 1000px; }
</style>
<div id="app"><header></header><main><div id="content"></div></main></div>
<script>
const main = document.querySelector("main");
console.log(main.clientHeight, main.scrollHeight);
main.style.overflow = "visible";
console.log(main.clientHeight);
main.style.minHeight = "0";
console.log(main.clientHeight);
</script>
```

With `overflow` other than visible the automatic minimum is zero. Make it visible and the item grows to its content until `min-height: 0` is set.

```output
350 1000
1000
350
```

### A sticky header inside a scroller
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
#box { height: 100px; overflow: auto; }
h3 { position: sticky; top: 0; margin: 0; height: 20px; }
.row { height: 300px; }
</style>
<div id="box"><div style="height:30px"></div><h3>Today</h3><div class="row"></div></div>
<script>
const box = document.getElementById("box");
const topOf = () => document.querySelector("h3").getBoundingClientRect().top;
console.log(topOf());
box.scrollTop = 200;
console.log(topOf());
</script>
```

```output
30
0
```

### Stacking contexts beat z-index
```html
<!DOCTYPE html>
<style>
body { margin: 0; }
div { position: absolute; top: 0; left: 0; width: 100px; height: 100px; }
#card { z-index: 1; }
#menu { z-index: 9999; }
#banner { z-index: 2; }
</style>
<div id="card"><div id="menu"></div></div>
<div id="banner"></div>
<script>
console.log(document.elementFromPoint(50, 50).id);
document.getElementById("card").style.zIndex = "auto";
console.log(document.elementFromPoint(50, 50).id);
</script>
```

The menu is trapped inside the card's context until the card stops creating one.

```output
banner
menu
```

== fail
**1. `height: 100%` has no effect**

Cause: No ancestor gives a definite height.

Fix: Make the parent a flex or grid container with a known height and let the child stretch, or use `min-height: 100dvh` on the outer shell.

**2. The whole page scrolls when only the panel should**

Cause: A flex or grid item kept its content-based minimum size.

Fix: Set `min-height: 0` (or `minmax(0, 1fr)` in grid) on each level down to the scroller.

**3. A sticky header does not stick**

Cause: An ancestor with `overflow: hidden` became the scrolling container, or the parent is no taller than the header.

Fix: Remove that overflow or move the sticky element so its parent spans the scrolled content.

== practice
Build a mail-style screen: fixed header, sidebar, message list that scrolls and a detail pane that scrolls separately. It works when the document itself never scrolls and both panes do at any window height.

== real
Component libraries provide stack, inline and grid primitives and a single app shell, so individual screens rarely write layout from scratch. Visual regression tests at several widths catch overflow, and overlays are rendered through portals or the native top layer.

== quiz
? Why does `flex: 1` alone often fail to create a scrolling panel?
+ The item's minimum size is its content, so it grows instead of scrolling
- Flex items cannot have overflow
- `flex: 1` sets a fixed height
- Scrolling requires `position: fixed`
= `min-height: 0` lets the item shrink.

? What does a percentage height need?
+ A containing block with a definite height
- A width in pixels
- `display: inline`
- A `z-index`
= Otherwise it behaves as auto.

? Which creates a new stacking context?
+ `opacity: 0.9`
- `color: red`
- `margin: 10px`
- `width: 50%`
= Opacity below 1 groups the element and its children.

? Sticky positioning is relative to what?
+ The nearest scrolling ancestor, within the parent's bounds
- Always the viewport regardless of ancestors
- The body element's padding
- The previous sibling
= Both the scroller and the parent limit it.

? Which tool suits a header, sidebar and content shell?
+ Grid
- Inline-block with negative margins
- A table
- Floats
= It is a two-dimensional layout.

@@ 3 JavaScript ES6+ fundamentals
== why
Every framework is JavaScript, and most confusing frontend bugs are language behaviour showing through: a value that changed because two variables point to one object, a callback that sees an old variable, a log that prints in an unexpected order.

ES2015 and later editions added the tools used daily: `let` and `const`, arrow functions, destructuring, spread, modules, promises, `async`/`await`, optional chaining and many array methods. Knowing the syntax is easy. Knowing what is copied, what is shared and when code runs is what matters.

== inside
Variables hold primitive values (number, string, boolean, `null`, `undefined`, symbol, bigint) or references to objects. Assigning an object copies the reference. `const` stops reassignment of the name, not mutation of the object. Spread (`{...a}`) copies one level only.

A function keeps access to the variables of the scope where it was created. That is a closure. `let` in a loop creates a new binding per iteration; `var` has one per function.

JavaScript runs one task at a time on the main thread. The event loop takes a task (a click, a timer), runs it to completion, then runs all queued microtasks (promise reactions), and only then may render and take the next task.

| Code | Queued as |
|---|---|
| synchronous statements | run now |
| `promise.then`, code after `await` | microtask |
| `setTimeout`, events | task |
| `requestAnimationFrame` | before the next render |

`??` supplies a default only for `null` or `undefined`, while `||` also replaces `0` and the empty string.

> **Watch out:** A long loop blocks everything: no clicks, no paint. `await` on an already resolved value does not let the browser render.

== diagram
type: flow
title: One turn of the event loop
- Task: one queued task such as a click handler starts
- Run: its synchronous code executes to completion
- Microtasks: all promise continuations run, including ones they add
- Render: the browser may update style, layout and paint
- Next: the loop takes the following task

== examples
### Order of execution
```js
console.log("A");
setTimeout(() => console.log("timeout"), 0);
Promise.resolve().then(() => console.log("then"));
(async () => {
  console.log("B");
  await null;
  console.log("after await");
})();
console.log("C");
```

```output
A
B
C
then
after await
timeout
```

### Shallow copies and immutable updates
UI libraries detect change by comparing references, so updates create new objects along the changed path.

```js
const state = { user: { name: "Ana", tags: ["a"] }, count: 0 };
const copy = { ...state };
copy.user.name = "Bo";
console.log(state.user.name, copy === state, copy.user === state.user);

const next = { ...state, user: { ...state.user, tags: [...state.user.tags, "b"] } };
console.log(state.user.tags.length, next.user.tags.length, next.user === state.user);
console.log(state.count || 10, state.count ?? 10, state.user.address?.city);
```

```output
Bo false true
1 2 false
10 0 undefined
```

### Running requests together and handling failure
`allSettled` reports each result, where `all` would reject on the first failure.

```js
const load = (name, ok) => new Promise((resolve, reject) =>
  queueMicrotask(() => (ok ? resolve(name + " loaded") : reject(new Error(name + " failed")))));

const results = await Promise.allSettled([load("user", true), load("orders", false)]);
for (const r of results) console.log(r.status, r.value ?? r.reason.message);

try {
  await Promise.all([load("user", true), load("orders", false)]);
} catch (error) {
  console.log("caught:", error.message);
}
```

```output
fulfilled user loaded
rejected orders failed
caught: orders failed
```

== fail
**1. `TypeError: Cannot read properties of undefined (reading 'name')`**

Cause: Data had not arrived or a level of the object is missing.

Fix: Render a loading state until data exists, and use `?.` where absence is legitimate, not to hide a bug.

**2. `TypeError: Assignment to constant variable.`**

Cause: A `const` name was reassigned.

Fix: Use `let` if it must change; otherwise create a new name.

**3. A `try`/`catch` does not catch a rejected request**

Cause: The promise was not awaited inside the `try`, so it rejected later.

Fix: `await` it there, or attach `.catch`.

== practice
Write `debounce(fn, ms)` and a function that adds an item to a nested cart without mutating the original. Test that the old cart is unchanged and that several rapid calls run the function once. Success is both assertions passing.

== real
Production code uses ES modules bundled and split by route, `AbortController` to cancel stale requests, and a global `unhandledrejection` handler that reports to monitoring. Long work is split into chunks or moved to a Web Worker to keep input responsive. `fetch` only rejects on network failure, so wrappers check `response.ok`.

== quiz
? What prints first: a `setTimeout(..., 0)` callback or a resolved promise's `then`?
+ The promise callback
- The timeout callback
- They run simultaneously
- It varies randomly by run
= Microtasks run before the next task.

? What does `const` guarantee?
+ The binding cannot be reassigned
- The object cannot change
- The value is copied deeply
- The variable is global
= Properties of the object stay writable.

? `const b = { ...a }` where `a.list` is an array. What is `b.list`?
+ The same array as `a.list`
- A deep copy
- An empty array
- `undefined`
= Spread is shallow.

? What does `0 ?? 5` produce?
+ 0
- 5
- null
- false
= Only null and undefined trigger the right side.

? A `fetch` receives a 404. What happens to the promise?
+ It resolves with `ok` set to false
- It rejects
- It stays pending
- It retries
= HTTP errors are still responses.

@@ 4 TypeScript types and tooling
== why
JavaScript reports a wrong property name or a missing argument when that line runs, perhaps in a user's browser. TypeScript reports it while you type. It adds a type layer that describes what values look like, checks the program against it and then removes it.

The payoff grows with the size of the codebase: renaming is safe, editors complete accurately, and function signatures document themselves. The limit is equally important: types are erased. TypeScript cannot check what a server actually sends.

== inside
TypeScript is structural: a value fits a type if it has the required shape, whatever it was declared as. The checker narrows types as it follows your code, so after `if (typeof x === "string")` the variable is a string inside that block.

A union such as `A | B` means one of several. Adding a shared literal field creates a discriminated union, and a `switch` on it narrows to the matching member. `never` represents no possible value, which lets the compiler prove that every case was handled.

| Feature | Use |
|---|---|
| `strict` | turns on null checks and no implicit `any` |
| `unknown` | a value that must be checked before use |
| `any` | turns checking off for that value |
| generics | keep the relationship between input and output types |
| `tsc --noEmit` | type check only |

Fast build tools such as Vite and esbuild strip types without checking them. The check has to be a separate step.

> **Watch out:** `as User` is an assertion, not a conversion. It tells the compiler to trust you and does nothing at run time.

== diagram
type: flow
title: Two paths from a TypeScript file
- Source: annotated code is written and saved
- Check: tsc or the editor analyses types and reports errors
- Strip: the bundler removes annotations without checking
- Run: the browser executes plain JavaScript
- Guard: run-time validation checks data from outside

== examples
### Discriminated unions narrow safely
```ts
type Load =
  | { state: "loading" }
  | { state: "error"; message: string }
  | { state: "ok"; items: string[] };

function view(r: Load): string {
  switch (r.state) {
    case "loading": return "Loading";
    case "error": return "Failed: " + r.message;
    case "ok": return r.items.join(", ");
  }
}

console.log(view({ state: "error", message: "timeout" }));
console.log(view({ state: "ok", items: ["pen", "ink"] }));
```

```output
Failed: timeout
pen, ink
```

### What the checker catches
Nothing runs here, because compilation fails.

```ts
interface Product { name: string; price: number }
const p: Product = { name: "Pen", price: 2 };
const label: string = p.price;
console.log(p.title);
```

```output
main.ts(3,7): error TS2322: Type 'number' is not assignable to type 'string'.
main.ts(4,15): error TS2339: Property 'title' does not exist on type 'Product'.
```

### Validating data at the boundary
A type guard connects a run-time check to the static type.

```ts
interface User { id: number; name: string }

function isUser(v: unknown): v is User {
  return typeof v === "object" && v !== null &&
    "id" in v && typeof v.id === "number" &&
    "name" in v && typeof v.name === "string";
}

for (const text of ['{"id":1,"name":"Ana"}', '{"id":"1"}']) {
  const data: unknown = JSON.parse(text);
  console.log(isUser(data) ? `user ${data.name}` : "rejected");
}
```

```output
user Ana
rejected
```

== fail
**1. `TS18047: 'el' is possibly 'null'.`**

Cause: A lookup such as `querySelector` can return null.

Fix: Check before use. Reserve the `!` operator for cases you can prove.

**2. `TS7006: Parameter 'item' implicitly has an 'any' type.`**

Cause: Strict mode has nothing to infer the parameter from.

Fix: Annotate it or type the containing function.

**3. The build succeeds but the app fails on a missing field**

Cause: The bundler never checked types, or the server data did not match the declared interface.

Fix: Run `tsc --noEmit` in CI and validate external data.

== practice
Turn on `strict` for a small module, replace each `any` with a real type or `unknown` plus a guard, and model a loading state as a union. Done when `tsc --noEmit` is clean without assertions and adding a new state causes a compile error where it is unhandled.

== real
Teams run type checking and linting in CI, generate API types from an OpenAPI or GraphQL schema so client and server cannot drift, and validate untrusted input with a schema library that derives the static type. Migration of old code proceeds file by file with `allowJs`.

== quiz
? What happens to types at run time?
+ They are removed
- They validate every assignment
- They throw on mismatch
- They are stored as metadata on objects
= Only JavaScript runs.

? How does `unknown` differ from `any`?
+ It must be narrowed before it can be used
- It can never hold objects
- It disables checking
- It is only for errors
= `any` lets everything through.

? What does `data as User` do?
+ Changes only what the compiler believes
- Converts the object
- Throws if fields are missing
- Copies the object
= No run-time effect.

? Why add `never` in a switch default?
+ So an unhandled new union member becomes a compile error
- To make the function faster
- To allow any value
- To silence warnings
= Only an exhausted type is assignable to never.

? A Vite build succeeds despite type errors. Why?
+ It strips types without checking them
- Errors are only warnings in TypeScript
- Production mode disables types by law
- The editor fixed them
= Run the checker separately.

@@ 5 React components and hooks
== why
Updating a page by hand means remembering every place that depends on a piece of data. React replaces that with a rule: describe what the screen should look like for the current state, and let the library work out the DOM changes.

A component is a function from props and state to a description of UI. Hooks let such functions keep state and synchronise with things outside React. Most React bugs come from not knowing when the function runs and which values it sees.

== inside
Rendering means React calls your component and receives elements, plain objects describing the output. It compares them with the previous result and then commits the differences to the DOM. Rendering should be pure: same inputs, same output, no side effects.

A component re-renders when its state changes, its parent re-renders or a context it reads changes. Hooks are stored in a list on the component instance and matched by call order, which is why they must not be called conditionally.

| Hook | Purpose |
|---|---|
| `useState` | value that triggers a re-render when set |
| `useRef` | mutable box that does not re-render |
| `useEffect` | synchronise with an external system after commit |
| `useMemo` | cache a computed value between renders |
| `useContext` | read a value from a provider above |

Each render has its own constants. A handler or effect sees the values of the render that created it. Setting state does not change the variable in the current run; it schedules a new render. A function update, `setN(n => n + 1)`, receives the latest value.

Element identity decides whether state is kept: same type at the same position and key keeps it.

> **Rule:** If something can be computed from props or state, compute it during render. Do not copy it into state with an effect.

== diagram
type: flow
title: From state change to screen
- Trigger: a setter schedules an update
- Render: React calls the component with the new state
- Reconcile: new elements are compared with the old by type and key
- Commit: only the changed DOM nodes are updated
- Effects: cleanup of old effects runs, then the new effects

== examples
### A component is a function of its props
```tsx
import { renderToStaticMarkup } from "react-dom/server";

function Cart({ items }: { items: string[] }) {
  if (items.length === 0) return <p>Empty cart</p>;
  return (
    <ul>
      {items.map(item => <li key={item}>{item}</li>)}
    </ul>
  );
}

console.log(renderToStaticMarkup(<Cart items={[]} />));
console.log(renderToStaticMarkup(<Cart items={["pen", "ink"]} />));
```

```output
<p>Empty cart</p>
<ul><li>pen</li><li>ink</li></ul>
```

### State updates and the render's snapshot
jsdom supplies a DOM so that the component can really update.

```tsx
import { act, useState } from "react";
const { JSDOM } = require("jsdom");
const dom = new JSDOM("<div id='root'></div>");
Object.assign(globalThis, { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true });
const { createRoot } = require("react-dom/client");

let api: { stale: () => void; fresh: () => void };

function Counter() {
  const [n, setN] = useState(0);
  api = {
    stale: () => { setN(n + 1); setN(n + 1); },
    fresh: () => { setN(c => c + 1); setN(c => c + 1); },
  };
  console.log("render", n);
  return <b>{n}</b>;
}

const root = createRoot(document.getElementById("root"));
act(() => root.render(<Counter />));
act(() => api.stale());
act(() => api.fresh());
console.log(document.getElementById("root")!.innerHTML);
```

Both stale calls ask for 1. The two updates in one event are batched into one render.

```output
render 0
render 1
render 3
<b>3</b>
```

### How hooks remember by call order
This tiny model is not React, but shows why order matters.

```js
const slots = [];
let cursor = 0;

function useState(initial) {
  const i = cursor++;
  if (!(i in slots)) slots[i] = initial;
  return [slots[i], v => { slots[i] = v; }];
}

function render(showName) {
  cursor = 0;
  const out = [];
  if (showName) out.push("name=" + useState("Ana")[0]);
  out.push("count=" + useState(0)[0]);
  return out.join(" ");
}

console.log(render(true));
console.log(render(false));
```

Skipping the first hook makes the second read the first one's slot.

```output
name=Ana count=0
count=Ana
```

== fail
**1. `Warning: Each child in a list should have a unique "key" prop.`**

Cause: Elements from `map` lack keys, so React matches them by position.

Fix: Use a stable id from the data. An array index breaks state when items are reordered.

**2. `Too many re-renders. React limits the number of renders to prevent an infinite loop.`**

Cause: A setter is called during render, often `onClick={setOpen(true)}`.

Fix: Pass a function: `onClick={() => setOpen(true)}`.

**3. `Rendered fewer hooks than expected. This may be caused by an accidental early return statement.`**

Cause: A hook is after a condition or early return.

Fix: Call all hooks at the top level, then branch.

== practice
Build a searchable list: one state for the query, filtered results computed during render, and a fetch in an effect that ignores outdated responses in its cleanup. It passes when typing quickly never shows results for an older query.

== real
Applications keep server data in a data-fetching library or framework loader and not in hand-written effects. Error boundaries contain crashes, `eslint-plugin-react-hooks` enforces the hook rules, and the React profiler guides memoisation, which is added where measurement shows a cost.

== quiz
? After `setN(n + 1)`, what is `n` on the next line?
+ Still the old value
- The new value
- `undefined`
- The function itself
= The variable belongs to the current render.

? Why must hooks not be conditional?
+ React matches them by the order of calls
- Conditions are not allowed in components
- They would run on the server twice
- TypeScript forbids it
= A skipped call shifts every later slot.

? What does changing a ref's `current` do?
+ Stores the value without re-rendering
- Re-renders the component
- Re-runs all effects
- Updates the parent
= Use state for anything shown.

? When does an effect's cleanup run?
+ Before the effect re-runs and on unmount
- Only when the page closes
- Before every render even if dependencies are unchanged
- Never in production
= It undoes the previous synchronisation.

? What preserves a component's state between renders?
+ The same type at the same position with the same key
- The same variable name
- Having `useMemo`
- Being defined in the same file
= Changing the key resets it.

@@ 6 State management patterns
== why
State is the data that changes while the app runs: what is typed, which tab is open, the items fetched from the server. The difficulty is not storing it. It is deciding where it lives, so that everything showing it agrees and unrelated parts do not redraw or interfere.

The usual failures are duplicated state that drifts apart, and a global store that holds everything until no one can tell what changes what. Good state design is mostly subtraction: keep the minimum, derive the rest, and place it as close to its users as possible.

== inside
It helps to sort state by kind, because each has a different owner.

| Kind | Example | Good home |
|---|---|---|
| local UI | menu open | `useState` in the component |
| shared UI | selected rows | lift to the nearest common parent |
| URL | page, filters, sort | query string |
| server cache | list of orders | a query library or framework loader |
| app wide | theme, session user | context or a small store |

A reducer expresses changes as a pure function `(state, action) => newState`. Components dispatch actions describing what happened, and all transition logic is in one testable place.

An external store is an object with `getState` and `subscribe`. React reads it through `useSyncExternalStore`, which needs a snapshot that returns the same reference until something actually changes. Selectors let a component subscribe to only its slice.

Context passes a value down without props. When that value changes, every consumer re-renders, so a single context holding everything scales poorly. An object literal created during render is a new value each time.

> **Tip:** Before adding state, ask whether it can be calculated from state you already have. A total, a filtered list and "is valid" usually can.

== diagram
type: flow
title: One-way data flow with a store
- Event: the user does something in the interface
- Action: a plain description of what happened is dispatched
- Reducer: a pure function returns the next state
- Notify: the store tells its subscribers
- Render: components read their slice and update

== examples
### A reducer for a cart
```js
function cart(state, action) {
  switch (action.type) {
    case "add": {
      const qty = (state[action.id] ?? 0) + 1;
      return { ...state, [action.id]: qty };
    }
    case "remove": {
      const { [action.id]: _, ...rest } = state;
      return rest;
    }
    default:
      return state;
  }
}

const actions = [{ type: "add", id: "pen" }, { type: "add", id: "pen" },
  { type: "add", id: "ink" }, { type: "remove", id: "ink" }];
let state = {};
for (const a of actions) {
  state = cart(state, a);
  console.log(a.type, a.id, JSON.stringify(state));
}
console.log(cart(state, { type: "noop" }) === state);
```

```output
add pen {"pen":1}
add pen {"pen":2}
add ink {"pen":2,"ink":1}
remove ink {"pen":2}
true
```

### A store with selective subscriptions
Listeners are called only when their selected value changes.

```js
function createStore(initial) {
  let state = initial;
  const subs = new Set();
  return {
    set(patch) {
      const prev = state;
      state = { ...state, ...patch };
      subs.forEach(s => s(state, prev));
    },
    watch(select, cb) {
      const sub = (next, prev) => { if (select(next) !== select(prev)) cb(select(next)); };
      subs.add(sub);
      return () => subs.delete(sub);
    },
  };
}

const store = createStore({ theme: "light", count: 0 });
const stop = store.watch(s => s.theme, v => console.log("theme ->", v));
store.watch(s => s.count, v => console.log("count ->", v));
store.set({ count: 1 });
store.set({ count: 1 });
store.set({ theme: "dark" });
stop();
store.set({ theme: "light", count: 2 });
```

```output
count -> 1
theme -> dark
count -> 2
```

### Keeping filters in the URL
The URL makes a view shareable and survives reload.

```js
const url = new URL("https://app.example/orders?status=open&page=3");
const read = u => ({
  status: u.searchParams.get("status") ?? "all",
  page: Number(u.searchParams.get("page") ?? 1),
});
console.log(JSON.stringify(read(url)));
url.searchParams.set("status", "paid");
url.searchParams.delete("page");
console.log(url.search);
console.log(JSON.stringify(read(url)));
```

Changing a filter also resets the page, a rule worth keeping in one function.

```output
{"status":"open","page":3}
?status=paid
{"status":"paid","page":1}
```

== fail
**1. The screen does not update after changing an array**

Cause: The array was mutated with `push`, so the reference React compares is the same.

Fix: Create a new array, for example `setItems([...items, item])`.

**2. `The result of getSnapshot should be cached to avoid an infinite loop`**

Cause: The snapshot function passed to `useSyncExternalStore` returns a new object on each call.

Fix: Return the stored reference, or select primitives and memoise derived objects.

**3. Two parts of the screen show different counts**

Cause: The same fact is stored twice, often server data copied into local state.

Fix: Keep one source and derive or subscribe everywhere else.

== practice
Take a screen with a filterable list and list every piece of state with its kind. Move filters to the URL, remove derived values from state and put transitions in a reducer with tests. It works when a copied link reproduces the view and the reducer tests need no rendering.

== real
Many applications find that once server data is handled by a query library (caching, retries, invalidation after writes) and navigation state by the URL, little global state remains. That remainder sits in context or a small store. Reducers are unit tested and devtools record actions for debugging.

== quiz
? Where should the current page number of a shareable search go?
+ The URL
- A global store only
- A ref
- A module variable
= It must survive reload and be linkable.

? Why should a reducer be pure?
+ The same state and action must always give the same result
- React requires it to be asynchronous
- Pure functions can mutate the state safely
- It lets the reducer fetch data
= Side effects belong outside.

? A context value is `{user, theme}` created inline. What happens when the provider re-renders?
+ Every consumer re-renders because the object is new
- Only consumers of changed fields re-render
- No consumer re-renders
- The context resets to its default
= Comparison is by reference.

? Which should usually not be stored in state?
+ A total computable from the items
- The text in an input
- Which dialog is open
- The selected tab
= Derive it during render.

? Why does mutating state break updates?
+ The reference is unchanged, so no change is detected
- JavaScript freezes state objects
- The setter throws on arrays
- Mutation only works in production
= Produce a new object.

@@ 7 Next.js routing and SSR
== why
A plain single-page app sends an almost empty HTML file and builds everything in the browser. The user waits for JavaScript to download, run and then fetch data, and crawlers and link previews may see nothing. Server rendering sends HTML that already contains the content.

Next.js is a React framework that provides file-based routing, server rendering, static generation and data fetching. This lesson describes its App Router. The framework is not available in this course's runner, so the Next.js files are shown without output, and the mechanisms are demonstrated with plain React and JavaScript.

== inside
In the App Router, folders under `app/` form URL segments. `page.tsx` makes a segment reachable, `layout.tsx` wraps it and its children and keeps its state across navigations, and `[id]` is a dynamic segment.

Components are Server Components by default. They run on the server, can read databases and secrets, and send no component code to the browser. A file that starts with `"use client"` marks the boundary where components that need state, effects or event handlers begin. They are still pre-rendered to HTML, then hydrated: React attaches behaviour to the existing markup.

| Strategy | HTML produced | Suits |
|---|---|---|
| static | at build time | marketing and documentation |
| revalidated | at build, refreshed later | catalogues |
| dynamic | on each request | per-user pages |
| client only | in the browser | widgets behind a login |

Caching defaults have changed between major versions, so read the documentation for the version you run rather than relying on memory.

> **Watch out:** Hydration requires the first client render to match the server's HTML. Values such as the current time or `window.innerWidth` will differ.

== diagram
type: flow
title: A server-rendered request
- Request: the browser asks for a URL
- Match: the router maps segments to layouts and a page
- Render: server components fetch data and produce HTML
- Show: the browser paints the content immediately
- Hydrate: client components become interactive

== examples
### Server rendering is rendering to a string
```tsx
import { renderToString } from "react-dom/server";

function Page({ product }: { product: { name: string; price: number } }) {
  return (
    <main>
      <h1>{product.name}</h1>
      <button onClick={() => alert("added")}>Add</button>
    </main>
  );
}

console.log(renderToString(<Page product={{ name: "Lamp", price: 30 }} />));
```

The handler is not in the HTML, which is why hydration is needed.

```output
<main><h1>Lamp</h1><button>Add</button></main>
```

### How a file path becomes a route
A simplified matcher shows the idea of dynamic segments.

```js
const routes = ["/", "/blog", "/blog/new", "/blog/[slug]"];

function match(path) {
  const parts = path.split("/").filter(Boolean);
  const candidates = routes.filter(r => {
    const want = r.split("/").filter(Boolean);
    return want.length === parts.length && want.every((w, i) => w.startsWith("[") || w === parts[i]);
  });
  candidates.sort((a, b) => a.split("[").length - b.split("[").length);
  return candidates[0] ?? "404";
}

for (const p of ["/", "/blog/new", "/blog/hello", "/shop"]) console.log(p, "->", match(p));
```

The static route wins over the dynamic one.

```output
/ -> /
/blog/new -> /blog/new
/blog/hello -> /blog/[slug]
/shop -> 404
```

The same page in Next.js (needs the framework; `params` is a promise in Next.js 15 and later):

```tsx
// app/blog/[slug]/page.tsx
import { notFound } from "next/navigation";

export default async function Post({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const res = await fetch(`https://api.example.com/posts/${slug}`);
  if (!res.ok) notFound();
  const post = await res.json();
  return <article><h1>{post.title}</h1></article>;
}
```

== fail
**1. `Hydration failed because the server rendered HTML didn't match the client.`**

Cause: The first client render differs: dates, random values, `window` checks or invalid nesting. (Wording varies between versions.)

Fix: Render the same initial output on both sides and update browser-only values in an effect.

**2. `ReferenceError: window is not defined`**

Cause: Browser globals were used in code that runs on the server.

Fix: Move the access into an effect or an event handler in a client component.

**3. An error says event handlers cannot be passed to Client Component props**

Cause: A server component tried to pass a function across the boundary.

Fix: Define the handler inside a client component, or use a Server Function marked `"use server"`.

== practice
Create a list page and a detail page with a dynamic segment, a shared layout and a like button as the only client component. Disable JavaScript and reload. It passes when content is readable without scripts and the button works with them.

== real
Teams keep client components small and near the leaves to limit JavaScript, add `loading.tsx` and `error.tsx` for streaming and failures, and set per-route caching deliberately. Server code that touches secrets is kept in modules that cannot be imported by the client, and every server function checks authorisation itself.

== quiz
? Which needs `"use client"`?
+ A component with `useState` and a click handler
- A component that reads a database
- A layout with only static text
- A component that formats a date on the server
= State and events require the browser.

? What is hydration?
+ Attaching React behaviour to server-rendered HTML
- Fetching data before the build
- Caching pages on a CDN
- Converting JSX to CSS
= The markup exists; React makes it interactive.

? Which file makes `/about` reachable?
+ `app/about/page.tsx`
- `app/about.tsx`
- `app/about/layout.tsx` alone
- `app/page/about.tsx`
= A page file defines the route.

? Why does a layout keep its state between sibling pages?
+ It stays mounted while only the child segment changes
- It is stored in cookies
- It is rendered only at build time
- React copies state into the URL
= The same element position is preserved.

? A page shows user-specific data. Which strategy fits?
+ Dynamic rendering per request
- Fully static at build
- A single cached page for all users
- Prerendering with placeholder data for one account
= Sharing one result would leak data.

@@ 8 Testing and performance
== why
A frontend changes constantly, and every change can break something nobody retried by hand. Tests keep behaviour checked. Performance work keeps the app usable on ordinary phones and networks, not only on the developer's laptop.

Both are about measuring what users experience. A test that checks internal component state breaks on every refactor and misses real breakage. A performance fix chosen by guess often optimises something that took no time.

== inside
Tests differ in how much they run. Unit tests check functions and reducers. Component tests render into a DOM and interact as a user would, finding elements by role and accessible name. End-to-end tests drive a real browser against a running system; they are the most realistic and the slowest.

Performance is commonly described by Core Web Vitals, measured at the 75th percentile of real visits.

| Metric | Measures | Good |
|---|---|---|
| LCP | when the largest content appears | 2.5 s or less |
| INP | delay from interaction to next paint | 200 ms or less |
| CLS | unexpected layout movement | 0.1 or less |

Lab tools (Lighthouse, the Performance panel) are repeatable and useful for diagnosis. Field data shows what real devices get. A main-thread task over 50 ms is called a long task and delays input.

> **Tip:** Wait for what the user would see, never for a fixed number of milliseconds. Fixed sleeps make tests both slow and flaky.

== diagram
type: layers
title: A practical test mix
- Static checks: types and lint run on every keystroke
- Unit tests: many fast checks of pure logic
- Component tests: behaviour through roles and labels
- End-to-end tests: a few critical journeys in a real browser
- Field monitoring: errors and web vitals from real users

== examples
### A behaviour test without a framework
The test uses the button's name and the visible status, not internals.

```html
<!DOCTYPE html>
<div id="app"></div>
<script>
document.getElementById("app").innerHTML =
  '<button type="button">Add to cart</button><p role="status">0 items</p>';
let n = 0;
document.querySelector("button").onclick = () =>
  document.querySelector("[role=status]").textContent = `${++n} item${n === 1 ? "" : "s"}`;

const byButtonName = name => [...document.querySelectorAll("button")].find(b => b.textContent === name);
function expect(actual, wanted) {
  console.log(actual === wanted ? "pass" : `FAIL expected ${wanted}, got ${actual}`);
}
const status = () => document.querySelector("[role=status]").textContent;
byButtonName("Add to cart").click();
expect(status(), "1 item");
byButtonName("Add to cart").click();
expect(status(), "2 item");
</script>
```

The second assertion is wrong on purpose, to show a useful failure message.

```output
pass
FAIL expected 2 item, got 2 items
```

### Virtualising a long list
Only the visible rows need to exist. This computes which ones.

```js
function visible(scrollTop, viewport, rowHeight, total, overscan = 2) {
  const first = Math.max(0, Math.floor(scrollTop / rowHeight) - overscan);
  const last = Math.min(total - 1, Math.ceil((scrollTop + viewport) / rowHeight) - 1 + overscan);
  return { first, last, rendered: last - first + 1, offset: first * rowHeight };
}

for (const top of [0, 4000, 399600]) console.log(JSON.stringify(visible(top, 400, 40, 10000)));
```

Ten thousand rows cost at most fourteen DOM rows.

```output
{"first":0,"last":11,"rendered":12,"offset":0}
{"first":98,"last":111,"rendered":14,"offset":3920}
{"first":9988,"last":9999,"rendered":12,"offset":399520}
```

The same behaviour test with Testing Library (needs that library and a test runner):

```tsx
render(<Cart />);
await userEvent.click(screen.getByRole("button", { name: "Add to cart" }));
expect(screen.getByRole("status")).toHaveTextContent("1 item");
```

== fail
**1. `TestingLibraryElementError: Unable to find an element with the text`**

Cause: The element appears after an async step, or the text is split across elements.

Fix: Use `findByRole`, which waits, and query by role and name.

**2. A test passes alone and fails in the suite**

Cause: Shared state, mocks or timers leak between tests.

Fix: Reset them after each test and create fresh data per test.

**3. Lighthouse is green but users report sluggish clicks**

Cause: A lab load does not exercise interactions, so INP problems are missed.

Fix: Collect web vitals in the field and record a performance profile of the slow interaction.

== practice
Write one component test and one end-to-end test for your most important flow, then profile it with CPU throttling. Done when the tests fail if you break the flow, contain no fixed sleeps, and you have reduced the longest task you found.

== real
CI runs types, lint and tests on each change, with a few end-to-end journeys against a preview deployment. Bundle size budgets fail builds that grow too much. Real user monitoring reports web vitals and errors by release, so regressions are tied to a version.

== quiz
? Which query is most resilient to refactoring?
+ By role and accessible name
- By CSS class
- By component internal state
- By DOM position
= It follows what users perceive.

? What does INP measure?
+ How quickly the page responds visually to interactions
- How long images take to download
- How much layout shifts
- Total JavaScript size
= It reflects input responsiveness.

? Why avoid fixed sleeps in tests?
+ They are slow when too long and flaky when too short
- They are not valid JavaScript
- They disable assertions
- Browsers ignore timers in tests
= Wait for a condition.

? What does virtualisation reduce?
+ The number of DOM nodes rendered
- The size of the data on the server
- The number of network protocols
- The need for keys
= Only the visible range is mounted.

? Which data tells you what real users experience?
+ Field measurements
- A single local Lighthouse run
- The unit test report
- The bundle's line count
= Devices and networks vary widely.

@@ 9 Security (XSS, CSP, auth)
== why
Everything sent to the browser is in the user's hands. They can read the code, change variables, skip your checks and call your API directly. A frontend therefore cannot enforce permissions. It can, however, lose a user's session if it lets an attacker run script, or let another site act on the user's behalf.

The three threats to understand are cross-site scripting (your page runs someone else's code), cross-site request forgery (another site makes the browser send an authenticated request) and weak token handling.

== inside
Frameworks such as React escape text inserted through JSX. The risks remain in the escape hatches: `dangerouslySetInnerHTML`, `href` values from users, and direct DOM writes. Content Security Policy limits which scripts run if something slips through.

Authentication proves who the user is; authorisation decides what they may do, and only the server can decide that.

| Credential storage | Script can read it | Sent automatically | Main risk |
|---|---|---|---|
| `localStorage` token | yes | no | theft by XSS |
| `HttpOnly` cookie | no | yes | CSRF unless protected |
| memory variable | yes, while the page lives | no | lost on reload |

A common choice for browser apps is a session cookie with `HttpOnly`, `Secure` and `SameSite`, plus a CSRF token for state-changing requests. CORS is not a defence against forgery: it controls which origins may read responses, and some requests are sent without a preflight.

A JWT payload is base64url encoded, not encrypted. Anyone holding it can read it, and only verifying the signature on the server tells you it is genuine.

> **Rule:** No secret belongs in frontend code or in build variables that are bundled into it.

== diagram
type: flow
title: A protected state-changing request
- Login: the server sets an HttpOnly session cookie
- Page: the app obtains a CSRF token from its own origin
- Request: the browser attaches the cookie and the app adds the token
- Verify: the server checks session, token and origin
- Authorise: the server checks this user may do this action

== examples
### Anyone can read a token's payload
```js
const b64 = o => Buffer.from(JSON.stringify(o)).toString("base64url");
const token = [b64({ alg: "HS256" }), b64({ sub: "ana", role: "user" }), "signature"].join(".");

const payload = JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString());
console.log(payload.sub, payload.role);

const forged = token.split(".");
forged[1] = b64({ sub: "ana", role: "admin" });
console.log(JSON.parse(Buffer.from(forged[1], "base64url").toString()).role);
```

Editing it is equally easy. Without signature verification the server would believe `admin`.

```output
ana user
admin
```

### Verifying the signature
```js
const { createHmac, timingSafeEqual } = require("node:crypto");
const secret = "demo-only-secret";
const sign = body => createHmac("sha256", secret).update(body).digest("base64url");

function verify(token) {
  const [body, mac = ""] = token.split(".");
  const expected = Buffer.from(sign(body));
  const given = Buffer.from(mac);
  return expected.length === given.length && timingSafeEqual(expected, given);
}

const unsigned = "user-ana";
const token = "user-ana." + sign("user-ana");
console.log(verify(token));
console.log(verify(token.replace("ana", "bob")));
console.log(verify(unsigned));
```

This is a teaching model; use a maintained session or token library in real systems.

```output
true
false
false
```

### React escapes text by default
```tsx
import { renderToStaticMarkup } from "react-dom/server";

const input = '<img src=x onerror="steal()">';
console.log(renderToStaticMarkup(<p>{input}</p>));
console.log(renderToStaticMarkup(<p dangerouslySetInnerHTML={{ __html: input }} />));
```

The first is inert text. The second is a working attack.

```output
<p>&lt;img src=x onerror=&quot;steal()&quot;&gt;</p>
<p><img src=x onerror="steal()"></p>
```

== fail
**1. `has been blocked by CORS policy: No 'Access-Control-Allow-Origin' header is present on the requested resource.`**

Cause: The API does not allow the page's origin to read the response.

Fix: Configure the server to allow your specific origin. Do not disable browser security or reflect any origin with credentials.

**2. The login cookie is not sent to the API**

Cause: Cross-origin `fetch` omits credentials by default, or the cookie's `SameSite` or `Secure` attributes exclude the request.

Fix: Use `credentials: "include"`, allow credentials on the server, and set cookie attributes to match your deployment.

**3. A hidden admin button is bypassed**

Cause: Only the interface enforced the rule.

Fix: Check permission on every endpoint.

== practice
Review an app for `dangerouslySetInnerHTML`, user-controlled URLs, tokens in storage and endpoints without authorisation checks. Call one protected endpoint with `curl` as the wrong user. It passes when the server refuses it and each finding has a fix or a written reason.

== real
Companies delegate login to an identity provider using OpenID Connect, for browser apps with the authorization code flow and PKCE, often keeping tokens on a backend-for-frontend and giving the browser only a cookie. CI scans dependencies and secrets, and CSP reports are monitored.

== quiz
? What does `HttpOnly` prevent?
+ Page script reading the cookie
- The browser sending the cookie
- Forged requests from other sites
- The cookie travelling over HTTP
= `Secure` handles transport, `SameSite` helps with forgery.

? Where must authorisation be enforced?
+ On the server
- In the router
- In a React context
- In the build configuration
= Clients can be modified.

? Is a JWT payload secret?
+ No, it is only encoded
- Yes, it is encrypted by default
- Yes, unless it has expired
- Only the signature is readable
= Do not put secrets in it.

? What does CORS control?
+ Which origins may read cross-origin responses
- Which users are logged in
- Whether scripts are escaped
- Password strength
= It is a relaxation of the same-origin policy.

? Why is an API key in a bundled environment variable unsafe?
+ It is shipped to every visitor
- Bundlers encrypt it with a weak key
- It expires on each build
- Environment variables are public on the server too
= Keep it on the server and proxy the call.

@@ 10 Enterprise design systems
== why
When many teams build screens, each invents its own button, spacing and date picker. Users meet inconsistent behaviour, accessibility bugs are fixed five times, and a brand change touches every repository. A design system is the shared alternative: tokens, components, guidelines and the process for changing them.

The components are the visible part. The harder part is the product around them: versioning, documentation, contribution and support. A library that teams cannot upgrade, or cannot bend for a reasonable need, gets forked or ignored.

== inside
It is layered. Tokens hold decisions. Primitives implement behaviour and accessibility. Composed components combine them. Patterns describe how to use them in a task.

A good component API exposes intent (`variant="danger"`) instead of raw style values, passes through standard attributes and refs, and prefers composition (children and slots) to dozens of boolean props. Ten independent booleans allow over a thousand combinations that nobody has tested.

| Change | Version bump under semantic versioning |
|---|---|
| fix a bug without changing the API | patch |
| add an optional prop or component | minor |
| remove or rename a prop, change defaults | major |

Packages declare React as a peer dependency, so the application supplies one copy. Two copies break hooks and context. Publishing ES modules with accurate `sideEffects` metadata lets bundlers drop unused components.

> **Note:** A visual change can be breaking even when no type changes, because layouts depend on size and spacing.

== diagram
type: layers
title: Layers of a design system
- Tokens: named colours, spacing, type and motion values
- Primitives: accessible behaviour such as focus and keyboard handling
- Components: buttons, fields and dialogs with a small API
- Patterns: guidance for forms, empty states and errors
- Governance: versioning, contribution, documentation and support

== examples
### A constrained component API
Variants map to class names and standard attributes pass through.

```tsx
import { renderToStaticMarkup } from "react-dom/server";
import type { ButtonHTMLAttributes } from "react";

type Props = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "danger" };

function Button({ variant = "primary", type = "button", ...rest }: Props) {
  return <button {...rest} type={type} className={`btn btn-${variant}`} />;
}

console.log(renderToStaticMarkup(<Button>Save</Button>));
console.log(renderToStaticMarkup(<Button variant="danger" disabled aria-describedby="why">Delete</Button>));
```

The default `type="button"` prevents accidental form submission everywhere at once.

```output
<button type="button" class="btn btn-primary">Save</button>
<button disabled="" aria-describedby="why" type="button" class="btn btn-danger">Delete</button>
```

### Theming through custom properties
A product changes the brand without editing the component.

```html
<!DOCTYPE html>
<style>
.btn { background: var(--btn-bg, rgb(30, 64, 175)); border-radius: var(--radius, 6px); }
[data-brand="kids"] { --btn-bg: rgb(190, 24, 93); --radius: 999px; }
</style>
<button class="btn" id="a">Buy</button>
<div data-brand="kids"><button class="btn" id="b">Buy</button></div>
<script>
for (const id of ["a", "b"]) {
  const s = getComputedStyle(document.getElementById(id));
  console.log(id, s.backgroundColor, s.borderTopLeftRadius);
}
</script>
```

```output
a rgb(30, 64, 175) 6px
b rgb(190, 24, 93) 999px
```

### Deciding the next version from a change list
```js
function nextVersion(version, changes) {
  const [major, minor, patch] = version.split(".").map(Number);
  if (changes.includes("breaking")) return `${major + 1}.0.0`;
  if (changes.includes("feature")) return `${major}.${minor + 1}.0`;
  return `${major}.${minor}.${patch + 1}`;
}

console.log(nextVersion("2.4.1", ["fix"]));
console.log(nextVersion("2.4.1", ["fix", "feature"]));
console.log(nextVersion("2.4.1", ["feature", "breaking"]));
```

```output
2.4.2
2.5.0
3.0.0
```

== fail
**1. `Invalid hook call. Hooks can only be called inside of the body of a function component.`**

Cause: The library bundled or installed a second copy of React.

Fix: Make React a peer dependency and exclude it from the library bundle.

**2. Teams override component styles with deep selectors that break on upgrade**

Cause: There is no supported way to customise, so internals became the API.

Fix: Offer documented variants, slots or custom properties.

**3. Importing one button pulls in the whole library**

Cause: The package format or side effects stop unused code being removed.

Fix: Ship ES modules, mark side-effect files correctly and check the result with a bundle analyser.

== practice
Build a `Field` component that wires label, input, hint and error with generated ids (`useId`), and write its documentation with do and do not examples. Done when a consumer cannot produce an unlabelled field and a screen reader reads the error with the input.

== real
A small core team owns the system and accepts contributions through a proposal process. Every component has a live example, accessibility notes and visual regression tests. Releases include changelogs and codemods for breaking changes, and adoption is measured by scanning repositories for component versions.

== quiz
? Why should React be a peer dependency of a component library?
+ So the app and library share one instance
- So the library can run without React
- To reduce type checking time
- To allow two versions side by side
= Duplicate copies break hooks.

? Which API is easiest to keep consistent?
+ `variant="danger"`
- `color="#ff0000"`
- `isRed isBold isBig`
- A raw `style` string
= Intent can be restyled centrally.

? Removing a prop requires which release?
+ Major
- Minor
- Patch
- None if it was rarely used
= Consumers' code would break.

? What is the problem with many boolean props?
+ They create many untested and contradictory combinations
- React limits the number of props
- Booleans cannot be typed
- They disable tree shaking
= Prefer a variant or composition.

? What makes a design system more than a component library?
+ Shared decisions, guidance and a process for change
- A larger number of components
- Using CSS-in-JS
- A separate repository
= The process keeps it usable over time.
