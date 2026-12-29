@@ 1 Components and JSX
== why
A React component is a function that returns a description of UI. JSX is the HTML-like syntax for that description, compiled to JavaScript calls. React compares the new description with the previous one and updates only the DOM that differs, so you describe what should be shown rather than how to change it. Components can be nested and reused, so a page becomes a tree of small functions that each own one piece of the screen.

```mermaid
flowchart LR
  r["render: call components"] --> d["diff with previous tree"] --> c["commit DOM changes"]
```
== concepts
- **Component names** — must start with a capital letter; lowercase tags are treated as HTML elements.
- **JSX expressions** — braces embed JavaScript values; attributes use names such as `className` and `htmlFor`.
- **Single root** — return one element, or wrap siblings in a fragment `<>...</>`.
- **Keys** — a stable identifier per list item so React can match items between renders.
- **Purity** — rendering should not change outside variables or perform requests.
== example
Render a list from data.

```jsx
import { createRoot } from 'react-dom/client';

function StockList({ items }) {
  return (
    <ul>
      {items.map((item) => (
        <li key={item.sku}>{item.name}: {item.qty > 0 ? item.qty : 'sold out'}</li>
      ))}
    </ul>
  );
}
createRoot(document.getElementById('root')).render(
  <StockList items={[{ sku: 'A1', name: 'Lamp', qty: 0 }]} />
);
```

```html
<div id="root"><ul><li>Lamp: sold out</li></ul></div>
```

The `key` guides React and does not appear in the DOM.
== fail
**1. A stray `0` appears on the page.**

`{count && <Badge />}` evaluates to `0`, which React renders. Write `count > 0 && <Badge />`.

**2. Warning: `Each child in a list should have a unique "key" prop`.**

The mapped element has no key. Use an ID from the data; an array index breaks item state when the list is reordered or filtered.

**3. An input loses focus after every keystroke.**

A component is defined inside another component, so React sees a new type each render and remounts it. Move the definition to the top level.
== real
Screens are composed from small components mapped to design elements. The React DevTools component tree is how developers find which one produced a piece of the page.
== quiz
? Why capitalise a component name?
+ JSX treats lowercase names as DOM tags
- React sorts components alphabetically
- It is only a style rule
= `<button />` is HTML, `<Button />` is your component.
? What makes a good list key?
+ A stable ID from the data
- Math.random()
- The render count
= Keys must persist across renders.
? What does JSX compile to?
+ JavaScript function calls
- HTML files
- CSS rules
= The browser never sees JSX.

@@ 2 Props, state, and hooks
== why
Props are inputs passed by a parent; state is data a component remembers between renders. Updating state asks React to render again, and each render sees its own fixed snapshot of props and state. Hooks such as `useState`, `useRef` and `useEffect` attach these abilities to function components. Most React bugs come from misunderstanding when those values change, so the render model is worth learning precisely.
== concepts
- **Immutability** — replace objects and arrays in state instead of mutating them.
- **Updater function** — `setN(n => n + 1)` computes from the latest queued value.
- **useEffect** — synchronises with something outside React and can return a cleanup.
- **Rules of Hooks** — call them at the top level of a component or custom hook, not in conditions or loops.
- **Derived values** — compute them during render rather than storing a second copy in state.
== example
Two ways to add two.

```jsx
function Counter() {
  const [n, setN] = useState(0);
  return (
    <>
      <button onClick={() => { setN(n + 1); setN(n + 1); }}>A: {n}</button>
      <button onClick={() => { setN((v) => v + 1); setN((v) => v + 1); }}>B</button>
    </>
  );
}
```

```
start          A: 0
click A once   A: 1
click B once   A: 3
```

Button A reads the same snapshot twice; the updater form in B chains the two changes.
== fail
**1. Pushing to an array in state does not update the screen.**

The reference is unchanged, so React sees no new value. Set `[...items, next]`.

**2. `Too many re-renders`.**

A setter runs during render, often because `onClick={setOpen(true)}` calls immediately. Pass a function, `onClick={() => setOpen(true)}`.

**3. A chat connects twice in development.**

Strict Mode runs effects an extra time to expose missing cleanup. Return a function that disconnects instead of trying to block the second run.
== real
State is placed in the lowest component that needs it and lifted only when siblings share it. The hooks lint plugin is kept on to catch ordering and dependency mistakes.
== quiz
? After `setN(n + 1)`, what is `n` on the next line?
+ The old value
- The new value
- undefined
= The new value appears in the next render.
? When is an effect cleanup run?
+ Before the effect re-runs and on unmount
- Only on page reload
- Before the first render
= It undoes the previous setup.
? Should a filtered list be kept in state?
+ No, compute it from items and the filter
- Yes, always
- Only in class components
= Duplicated state drifts.

@@ 3 Context and composition
== why
Passing a prop through many layers that do not use it is tedious. Composition often solves this: pass ready-made elements as `children` so intermediate components need no data. Context is for values many distant components read, such as theme, locale or the signed-in user. Choosing between the two affects how reusable a component is and how much of the tree renders when a value changes.

```mermaid
flowchart TD
  p["provider: value"] --> l["layout: passes children"] --> c["consumer: useContext"]
```
== concepts
- **children** — the elements nested inside a component's tags.
- **createContext** — creates a channel with a default used when no provider is above.
- **Provider** — React 19 lets you render `<ThemeContext value={v}>`; older code uses `<ThemeContext.Provider>`.
- **useContext** — reads the nearest provider's value and re-renders when it changes.
- **Custom hook** — wraps `useContext` and can throw a clear error if the provider is missing.
== example
A theme read deep in the tree.

```jsx
import { createContext, useContext } from 'react';
const Theme = createContext('light');

const Card = ({ children }) => <section>{children}</section>;
const Label = () => <span>theme is {useContext(Theme)}</span>;

export default function App() {
  return (
    <>
      <Theme value="dark"><Card><Label /></Card></Theme>
      <Label />
    </>
  );
}
```

```html
<section><span>theme is dark</span></section><span>theme is light</span>
```

`Card` never mentions the theme, and the second label falls back to the default.
== fail
**1. A consumer shows the default value.**

It renders outside the provider, or the provider is in the same component that calls `useContext`. Move the provider higher in the tree.

**2. Every consumer re-renders on any parent update.**

The provider value is a new object each render. Memoise it, or split rarely and often changing values into separate contexts.

**3. A component cannot be reused in another screen.**

It reaches into several contexts for its data. Pass that data as props and keep context reading in a wrapper.
== real
Applications put theme, session and localisation providers near the root. Frequently changing server data usually goes to a data library instead of one large context.
== quiz
? What does `useContext` return with no provider above?
+ The default from createContext
- An error always
- null always
= The default is the fallback.
? What often avoids prop drilling without context?
+ Passing elements as children
- Global variables
- Copying state into each level
= Intermediate components then need no data.
? Which provider is read when several are nested?
+ The nearest one above
- The outermost
- The first created
= Inner providers override outer ones.

@@ 4 Routing and data fetching
== why
A router maps URLs to components so views can be linked and bookmarked without full page loads. Data for a view arrives asynchronously, so there are loading, error, empty and success states to show. Route loaders or a data library handle caching and races better than hand-written effects. These concerns decide whether users see a clear screen on a slow or failing network, or a blank page and stale results.
== concepts
- **Route parameters** — a path such as `/orders/:id` exposes `id` to the view.
- **Loader** — in React Router's data APIs, a function that fetches before the route renders.
- **Race condition** — an older response arriving after a newer one and overwriting it.
- **Server-state library** — tools such as TanStack Query cache, deduplicate and refetch.
- **History fallback** — the server must return `index.html` for client-side paths.
== example
A route with a loader in React Router.

```jsx
import { createBrowserRouter, RouterProvider, useLoaderData } from 'react-router';

const router = createBrowserRouter([{
  path: '/orders/:id',
  loader: async ({ params }) => {
    const res = await fetch(`/api/orders/${params.id}`);
    if (!res.ok) throw new Response('Not found', { status: res.status });
    return res.json();
  },
  Component: () => <h1>Order {useLoaderData().id}</h1>,
  ErrorBoundary: () => <p>Could not load the order.</p>,
}]);
export default () => <RouterProvider router={router} />;
```

```
/orders/7    ->  <h1>Order 7</h1>
/orders/999  ->  <p>Could not load the order.</p>   (API answers 404)
```

The thrown response is routed to the error element instead of crashing the app.
== fail
**1. Reloading `/orders/7` gives the server's 404.**

The web server looks for a file at that path. Configure it to serve `index.html` for unknown non-asset routes.

**2. Fast typing shows results for an earlier search.**

Responses return out of order. Abort the previous request in the effect cleanup with `AbortController`, or let a query library key results by search term.

**3. A request loop hammers the API.**

An effect depends on an object recreated each render and sets state. Depend on primitive values such as the ID, or create the object inside the effect.
== real
Teams standardise one way to fetch, with shared loading and error components. The URL holds filters and page numbers so a view can be shared.
== quiz
? Why does a deep link 404 on reload?
+ The server has no fallback to index.html
- React removes the route
- Loaders disable reload
= Routing happens in the browser after the app loads.
? What prevents stale search results?
+ Cancelling or ignoring superseded requests
- Using a longer spinner
- Adding more state variables
= Only the latest request should win.
? Where do shareable filters belong?
+ In the URL
- In a ref
- In component memory only
= Links then restore the view.

@@ 5 Forms and validation
== why
In a controlled input React state is the source of truth; an uncontrolled input keeps its own value and you read it on submit. React 19 also accepts a function as a form's `action`, with hooks for pending and returned state. Whatever the style, the server must validate again. Forms are also where users notice lost input, double submissions and unclear messages first, so their states deserve explicit handling.
== concepts
- **Controlled input** — `value` plus `onChange`; every keystroke updates state.
- **Uncontrolled input** — `defaultValue` with values read from `FormData`.
- **useActionState** — returns the action's last result, a wrapped action and a pending flag.
- **Error association** — `aria-describedby` and `aria-invalid` tie a message to its field.
- **Form libraries** — tools such as React Hook Form reduce re-renders and boilerplate in large forms.
== example
A form that returns a validation message.

```jsx
import { useActionState } from 'react';

async function subscribe(previous, formData) {
  const email = formData.get('email');
  return email.includes('@') ? 'Subscribed' : 'Enter a valid email';
}
export default function Signup() {
  const [message, action, pending] = useActionState(subscribe, '');
  return (
    <form action={action}>
      <label>Email <input name="email" /></label>
      <button disabled={pending}>Join</button>
      <p role="status">{message}</p>
    </form>
  );
}
```

```
submit "ana"              ->  Enter a valid email
submit "ana@example.com"  ->  Subscribed
```

React resets uncontrolled fields after a successful action run, so return the submitted value and use it as `defaultValue` if it should stay.
== fail
**1. Warning: a component is changing an uncontrolled input to be controlled.**

The value started as `undefined`. Initialise it with an empty string.

**2. The input ignores typing.**

It has `value` but no `onChange` updating that state. Add the handler or switch to `defaultValue`.

**3. One click creates two orders.**

The button stayed enabled during the request. Disable it while pending and make the endpoint reject duplicates with an idempotency key.
== real
Products share validation rules as a schema used by both client and server where possible. Errors keep the user's input and move focus to the first invalid field.
== quiz
? What holds the value of a controlled input?
+ React state
- The DOM alone
- A cookie
= State drives what is displayed.
? What does the third value from `useActionState` report?
+ Whether the action is pending
- The field count
- The HTTP status
= It is useful for disabling submit.
? How is a text error linked to its input?
+ aria-describedby
- key
- htmlFor on the error
= Screen readers then read the message with the field.

@@ 6 Testing with RTL
== why
React Testing Library renders components into a DOM and queries them the way a person would, by role, label and text. Tests that avoid internal state and class names survive refactoring. A role query that cannot find your button is also a hint that assistive technology cannot either. Such tests run quickly without a real browser, so they can cover error and permission cases that are tedious to click through by hand.
== concepts
- **screen** — queries the rendered document.
- **getBy, queryBy, findBy** — throw if absent, return `null` if absent, or wait asynchronously.
- **user-event** — simulates typing and clicking with realistic event sequences.
- **Role and name** — `getByRole('button', { name: /save/i })` is the preferred query.
- **Network mocking** — fake the server at the boundary, for example with Mock Service Worker.
== example
Test what the user sees after a click.

```jsx
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test } from 'vitest';
import Like from './Like';

test('counts a like', async () => {
  const user = userEvent.setup();
  render(<Like />);
  await user.click(screen.getByRole('button', { name: /like/i }));
  expect(screen.getByRole('status').textContent).toBe('1 like');
});
```

```
$ npx vitest run Like
      Tests  1 passed (1)
```

The component under test renders a button and a `role="status"` element, and the configuration uses a DOM environment.
== fail
**1. `Unable to find an accessible element with the role "button"`.**

The control is a `div`, or its name differs from the query. Read the roles printed in the error and fix the markup or the query.

**2. The text appears in the browser but `getByText` fails.**

It arrives after an asynchronous step. Use `await screen.findByText(...)` rather than a fixed delay.

**3. Elements from a previous test are found.**

Automatic cleanup needs a global `afterEach`. In Vitest without globals, call `cleanup` from a setup file.
== real
Component tests cover forms, permissions and error states; a few browser tests cover whole journeys. A reported bug is reproduced as a user-level test first.
== quiz
? Which query asserts that something is absent?
+ queryByText
- getByText
- findByText
= It returns null instead of throwing.
? Which query is preferred for a button?
+ getByRole with a name
- querySelector by class
- getByTestId
= It matches how users find it.
? What does `findBy` do?
+ Waits for the element and returns a promise
- Searches the source files
- Renders the component
= It retries until found or timed out.

@@ 7 Performance optimization
== why
When a component renders, its children render too by default. That is usually cheap; slowness comes from expensive calculations, very long lists and large bundles. Measure with the React Profiler first. React Compiler can add memoisation automatically at build time, and manual tools remain for specific cases. An optimisation without a measurement adds code to maintain and may not change anything a user can perceive.
== concepts
- **memo** — skips a child when its props are unchanged by shallow comparison.
- **useMemo and useCallback** — keep a computed value or function identity between renders.
- **React Compiler** — a build-time tool that memoises components and values for you.
- **lazy and Suspense** — load a component's code when first rendered.
- **useDeferredValue** — lets urgent input update before a slow view catches up.
== example
Code splitting a heavy chart, then reading the build output.

```jsx
import { lazy, Suspense, useState } from 'react';
const Report = lazy(() => import('./Report'));

export default function Dashboard() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Show report</button>
      {open && <Suspense fallback={<p>Loading</p>}><Report /></Suspense>}
    </>
  );
}
```

```
$ npx vite build
dist/assets/index-<hash>.js
dist/assets/Report-<hash>.js
```

The report is a separate file, requested only after the click; sizes and hashes are omitted here.
== fail
**1. `memo` has no effect.**

The parent passes a new object or function every render, so shallow comparison fails. Stabilise that prop, or enable the compiler and remove the guesswork.

**2. Typing lags beside a list of thousands of rows.**

Every keystroke re-renders all rows. Keep the input state local, defer the filter value and virtualise the list so only visible rows exist.

**3. The page reloads its chunk and flickers on each render.**

`lazy()` was called inside a component, creating a new component type every time. Declare it at module top level.
== real
Teams set bundle budgets and profile production-like builds, because development mode is much slower. Field metrics such as Interaction to Next Paint decide what is worth fixing.
== quiz
? How does `memo` compare props?
+ Shallowly, by identity for each prop
- By deep equality
- By JSON string
= New objects count as changed.
? What does `lazy` reduce?
+ Code downloaded up front
- Number of components written
- Server latency
= The chunk loads on demand.
? What should come first?
+ Profiling to find the slow part
- Memoising everything by hand
- Rewriting in another framework
= Guessing often optimises the wrong thing.

@@ 8 Accessibility
== why
React renders ordinary HTML, so native elements and labels matter first. Single-page apps add their own problems: a route change does not announce a new page, and custom dialogs or menus must manage focus. These need deliberate code that a static site would get from the browser. Plan for keyboard and screen reader use while building, since retrofitting focus behaviour into finished widgets often means rewriting them.
== concepts
- **useId** — generates IDs that stay consistent between server and client, for label and description links.
- **Focus management** — move focus into an opened dialog and back to its trigger when closed.
- **Live region** — an element with `role="status"` or `aria-live` whose updates are announced.
- **Native dialog** — `showModal()` makes the rest of the page inert and handles Escape.
- **jsx-a11y** — lint rules for common mistakes in JSX.
== example
A modal built on the native element.

```jsx
import { useId, useRef } from 'react';

export default function DeleteDialog() {
  const ref = useRef(null);
  const titleId = useId();
  return (
    <>
      <button onClick={() => ref.current.showModal()}>Delete</button>
      <dialog ref={ref} aria-labelledby={titleId}>
        <h2 id={titleId}>Delete this order?</h2>
        <form method="dialog"><button>Cancel</button></form>
      </dialog>
    </>
  );
}
```

```
Screen reader on open: "Delete this order?, dialog" then the focused "Cancel" button
Pressing Escape: dialog closes, focus returns to "Delete"
```

Exact announcement wording varies between screen readers.
== fail
**1. Keyboard focus moves behind an open modal.**

It is a positioned `div` with no focus handling. Use `dialog` with `showModal()` or a tested dialog primitive.

**2. Navigation between views is silent.**

Only the DOM changed. Update the document title and move focus to the new view's main heading, given `tabIndex={-1}`.

**3. Clicking a label focuses the wrong repeated field.**

Each instance used the same hardcoded ID. Build IDs from `useId`.
== real
Teams adopt headless component libraries for menus, comboboxes and tabs because keyboard behaviour is hard to write correctly. Releases are spot-checked with a screen reader.
== quiz
? Why use `useId` for label links?
+ It gives each instance a unique, hydration-safe ID
- It creates list keys
- It styles the label
= It is not meant for keys.
? What should happen when a modal closes?
+ Focus returns to what opened it
- Focus goes to the page top
- The page reloads
= Users keep their place.
? How is a status message announced?
+ Update text inside a live region
- Change its colour
- Re-mount the whole app
= Assistive technology watches live regions.

@@ 9 Security (XSS, CSP)
== why
React escapes text it renders, which blocks the most common injection. It does not protect HTML you inject deliberately, unsafe URL schemes, or secrets placed in the bundle. Anything shipped to the browser is public, and authorisation must be enforced by the server. Third-party packages run with the same privileges as your own code, so a compromised dependency is part of this threat model too.
== concepts
- **Automatic escaping** — strings in `{}` become text nodes, not markup.
- **dangerouslySetInnerHTML** — inserts raw HTML and requires sanitising first.
- **URL validation** — accept only expected schemes for user-supplied `href` values.
- **Public environment variables** — build variables such as Vite's `VITE_` ones are embedded in the output.
- **CSP** — a header restricting script sources, which a bundled app can usually satisfy without inline script.
== example
Escaped versus sanitised rendering of the same input.

```jsx
import DOMPurify from 'dompurify';
const input = '<img src=x onerror="alert(1)">';

export const Safe = () => <p>{input}</p>;
export const Rich = () => (
  <div dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(input) }} />
);
```

```html
<p>&lt;img src=x onerror="alert(1)"&gt;</p>
<div><img src="x"></div>
```

The first shows the characters; the second keeps the image but the sanitiser removed the event handler.
== fail
**1. Markdown comments execute script.**

The converter's HTML was injected unsanitised. Run it through DOMPurify after conversion, or use a renderer that does not emit raw HTML.

**2. An API key is found in the downloaded JavaScript.**

It was put in a client build variable. Revoke it, move the call to your server and keep the secret there.

**3. Hiding the admin button did not stop admin actions.**

The endpoint trusted the client. Check the user's permission on the server for every request; the hidden button is only convenience.
== real
Code review treats each use of raw HTML as something to justify. Pipelines scan dependencies and built files for secrets, and the CSP is rolled out in report-only mode first.
== quiz
? Does React escape `{userText}`?
+ Yes
- No
- Only in production
= It is rendered as text.
? Are `VITE_` variables secret?
+ No, they are in the shipped bundle
- Yes, encrypted
- Only in Chrome
= Anyone can read built files.
? Where must authorisation be enforced?
+ On the server
- In a React route guard only
- In local storage
= Client code can be changed by the user.

@@ 10 Enterprise design systems
== why
A design system gives many teams the same tested components, tokens and usage rules. A button then behaves and looks the same everywhere, and an accessibility fix ships once. The cost is that it is a product: it has users, versions, documentation and a way to request changes. It works well when product teams can get what they need through the shared path more easily than by copying and editing it.

```mermaid
flowchart LR
  t["tokens"] --> c["component package"] --> a["product apps"]
  a -->|requests| c
```
== concepts
- **Component API** — a small set of props with named variants instead of arbitrary style overrides.
- **Peer dependency** — the library declares React as a peer so apps do not load a second copy.
- **Stories** — isolated examples of each state, commonly in Storybook.
- **Semantic versioning** — breaking changes raise the major version.
- **Deprecation** — keep old props working with a warning before removal.
== example
The package manifest of a component library and a check in an app.

```json
{
  "name": "@acme/ui",
  "version": "4.1.0",
  "exports": { ".": "./dist/index.js", "./styles.css": "./dist/styles.css" },
  "peerDependencies": { "react": "^19.0.0", "react-dom": "^19.0.0" }
}
```

```
$ npm ls react
shop-web@1.0.0
├─┬ @acme/ui@4.1.0
│ └── react@19.2.0 deduped
└── react@19.2.0
```

`deduped` shows both use one React installation; your version numbers will differ.
== fail
**1. `Invalid hook call` after installing the library.**

Two copies of React are bundled, typically because the library listed it under `dependencies` or was linked locally. Make it a peer dependency and dedupe.

**2. Teams override internal class names and break on upgrade.**

The component offers no supported way to meet their need. Add a variant or slot prop, and treat internal markup as private.

**3. An upgrade silently changes layouts.**

A visual change shipped as a patch. Run visual regression tests on stories and describe such changes in a major release with a codemod where practical.
== real
A small core team owns the library and reviews contributions from product teams. Adoption is measured by how many screens still use one-off copies.
== quiz
? Why is React a peer dependency of a component library?
+ The app should supply a single copy
- To make React optional at runtime
- To shrink the source code
= Hooks fail with duplicate Reacts.
? Removing a prop requires which release type?
+ Major
- Patch
- Minor
= Consumers' code would break.
? What do stories document?
+ Each component state in isolation
- Database schemas
- Deployment logs
= They also serve visual tests.
