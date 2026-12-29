reading: The React documentation at react.dev.

@@ 1 Components and JSX
== why
Building an interface by hand means writing instructions: find this node, change its text, add a row, remove that class. As a screen gains states, the number of transitions between them grows quickly, and one forgotten instruction leaves the page showing something that is no longer true.

React inverts the job. You write a function that describes what the screen should look like for the current data, and React works out which DOM changes are needed. That function is a component. Components nest, so a page is assembled from small parts that can each be read and tested alone.

JSX is the syntax for those descriptions. It looks like HTML inside JavaScript, but it is JavaScript: every tag becomes a function call that produces a plain object. Seeing that removes most of the mystery about what is and is not allowed inside it.

== inside
A build tool compiles `<h1 className="t">Hi</h1>` into a call from the JSX runtime that returns an object with a `type`, a `props` object and a `key`. This object is a React element. It is a description, not a DOM node, and creating one draws nothing.

A tag that starts with a lowercase letter is a built-in DOM element and `type` is the string. A capitalised tag refers to a variable in scope, so `type` is your function. React later calls that function with the props to obtain more elements, and repeats until only built-in elements remain.

| In HTML | In JSX |
|---|---|
| `class` | `className` |
| `for` | `htmlFor` |
| `onclick="save()"` | `onClick={save}` |
| `style="color: red"` | `style={{ color: 'red' }}` |
| `<br>` | `<br />`, every tag must close |

Curly braces hold any JavaScript expression. Statements such as `if` and `for` are not expressions, so conditions use `&&` or the ternary operator and lists use `map`. `false`, `null`, `undefined` and `true` render nothing, while the number `0` renders as "0".

Each item in a list needs a `key` that is stable and unique among its siblings, so React can tell which item is which after a change.

> **Key point:** A component must be pure during rendering: the same inputs give the same elements, with no changes to anything outside it. React may call it more than once, and in development Strict Mode does so deliberately to expose impurity.

== diagram
type: flow
title: From JSX to pixels
- Author: you write JSX in a component function
- Compile: each tag becomes a call that returns an element object
- Render: React calls components until only DOM element types remain
- Compare: the new element tree is matched against the previous one
- Commit: only the differences are applied to the real DOM
- Paint: the browser draws the result

== examples
### An element is just an object
Nothing is drawn here. The script inspects what JSX produced.

```jsx
function Greeting({ name }) {
  return <h1>Hello {name}</h1>;
}

const el = <Greeting name="Ira" />;
console.log(typeof el, typeof el.type, el.type === Greeting);
console.log(JSON.stringify(el.props));

const h = <h1 className="title">Hi</h1>;
console.log(h.type, JSON.stringify(h.props));
```

```output
object function true
{"name":"Ira"}
h1 {"className":"title","children":"Hi"}
```

### Composing components with lists and conditions
`renderToStaticMarkup` turns elements into an HTML string, which is handy for seeing the result without a browser.

```jsx
import { renderToStaticMarkup } from 'react-dom/server';

function Price({ cents }) {
  return <span className="price">{(cents / 100).toFixed(2)}</span>;
}

function Menu({ dishes }) {
  if (dishes.length === 0) return <p>Kitchen closed</p>;
  return (
    <ul>
      {dishes.map((d) => (
        <li key={d.id}>
          {d.name}: <Price cents={d.cents} />
          {d.vegan && <em> vegan</em>}
        </li>
      ))}
    </ul>
  );
}

console.log(renderToStaticMarkup(<Menu dishes={[{ id: 'a', name: 'Dal', cents: 650, vegan: true }, { id: 'b', name: 'Fish', cents: 1200 }]} />));
console.log(renderToStaticMarkup(<Menu dishes={[]} />));
```

```output
<ul><li>Dal: <span class="price">6.50</span><em> vegan</em></li><li>Fish: <span class="price">12.00</span></li></ul>
<p>Kitchen closed</p>
```

### The zero that appears on screen
An `&&` condition returns its left side when that side is falsy. For a length of zero, that value is rendered.

```jsx
import { renderToStaticMarkup } from 'react-dom/server';

const items = [];
console.log(renderToStaticMarkup(<div>{items.length && <p>Has items</p>}</div>));
console.log(renderToStaticMarkup(<div>{items.length > 0 && <p>Has items</p>}</div>));
console.log(renderToStaticMarkup(<p>{null}{false}{undefined}{true}</p>));
```

```output
<div>0</div>
<div></div>
<p></p>
```

== fail
**1. Each child in a list should have a unique "key" prop.**

Cause: A `map` produced elements without keys, or with duplicated ones.

Fix: Use a stable identifier from the data. An array index misleads React when items are inserted or reordered, and input values end up on the wrong row.

**2. Objects are not valid as a React child (found: object with keys {id, name}).**

Cause: A whole object or a `Date` was placed inside braces.

Fix: Render a field, such as `{user.name}`, or format the value as a string.

**3. A custom component renders as an unknown tag and does nothing**

Cause: Its name begins with a lowercase letter, so JSX treated it as a DOM element.

Fix: Capitalise the component and every reference to it.

**4. A component loses focus or state on every keystroke**

Cause: One component is defined inside another, so each render creates a new type and React remounts it.

Fix: Move the definition to the top level of the module and pass data as props.

== practice
Create a `Timetable` component from an array of sessions with `id`, `title`, `room` and `full`. Show a "Full" badge where relevant and a friendly message for an empty array. You are done when the console has no key warnings, the empty case shows no stray `0`, and reversing the array changes only the order.

== real
Codebases keep one component per responsibility and group files by feature. Fragments (`<>...</>`) avoid wrapper elements that break table or grid layouts. Teams lint with the React hooks plugin and accessibility rules from the start. Projects are created with a framework such as Next.js or React Router, or with Vite for a client-only app, which configure the JSX transform so there is no need to import React into every file. The React Compiler, where adopted, relies on components being pure, so purity is a practical requirement and not only style.

== quiz
? What does evaluating `<Card title="A" />` produce?
+ A plain object describing the type and props
- A DOM node attached to the page
- A string of HTML
- A running instance of Card
= React calls the component later, when it renders.
? `{cart.length && <Total />}` with an empty cart shows what?
+ The number 0
- Nothing
- The word false
- The Total component
= `&&` returns the left operand, and 0 is renderable.
? Why are array indexes risky as keys for a sortable list?
+ After reordering, React associates old state with a different item
- Indexes are not allowed by the JSX compiler
- They make the list render twice
- Keys must be strings
= Identity should follow the data, not the position.
? Why is defining a component inside another component a problem?
+ A new function type is created each render, so the child is remounted and loses state
- JSX cannot reference local functions
- The child cannot receive props
- It only works in production
= React compares element types by identity.
? Which is allowed inside JSX braces?
+ A ternary expression
- An if statement
- A for loop
- A variable declaration
= Braces take expressions that produce a value.

@@ 2 Props, state, and hooks
== why
A component needs two kinds of information. Props are what its parent tells it, and it must not change them. State is what it remembers itself, such as the text in a box or whether a panel is open, and changing it is how the screen changes.

An ordinary local variable cannot do that job. It is recreated on every call of the component, and assigning to it gives React no reason to call the function again. State is kept by React between renders, and setting it schedules a new render.

Hooks are the functions that give a component these abilities: `useState` for memory, `useEffect` for synchronising with something outside React, `useRef` for a value that persists without causing renders. Their rules look arbitrary until you see how React stores them.

== inside
For each component instance React keeps a list of hook records. On every render, the first `useState` call gets the first record, the second call gets the second, and so on. Names play no part. That is why hooks must be called at the top level, in the same order each time, never inside a condition or loop.

Each render sees its own snapshot. The `count` variable in one render never changes; calling `setCount` queues an update and React later runs the component again with the new value. Event handlers created in a render close over that render's values. An updater function, `setCount(c => c + 1)`, receives the latest queued value and so composes correctly.

React batches updates made in the same event, rendering once. It also skips the work when the new value is identical by `Object.is`, so mutating an array and setting it again changes nothing on screen.

| Hook | Holds | Changing it re-renders |
|---|---|---|
| `useState` | a value | yes |
| `useReducer` | a value updated by actions | yes |
| `useRef` | a mutable `current` | no |
| `useMemo` | a cached calculation | no |

`useEffect` runs after React has updated the DOM. Its dependency array lists the reactive values it uses. Before running again, and on unmount, React calls the cleanup the effect returned.

> **Key point:** If a value can be computed from props or state, compute it during rendering. Storing a copy in state and syncing it with an effect creates two sources of truth.

== diagram
type: flow
title: One update cycle
- Event: the user clicks and a handler calls a state setter
- Queue: React records the update and finishes the handler
- Render: the component runs again and reads the new state
- Commit: changed DOM nodes are updated
- Effects: cleanup for stale effects runs, then the new effects

== examples
These scripts use jsdom as a stand-in browser and `act` to make React finish its work before the next line.

### Snapshots and updater functions
Three calls using the current snapshot add one. Three updater functions add three.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act, useState } = require('react');
const { createRoot } = require('react-dom/client');

function Counter() {
  const [count, setCount] = useState(0);
  return (
    <div>
      <button id="same" onClick={() => { setCount(count + 1); setCount(count + 1); setCount(count + 1); }}>{count}</button>
      <button id="fn" onClick={() => { setCount((c) => c + 1); setCount((c) => c + 1); setCount((c) => c + 1); }}>fn</button>
    </div>
  );
}

const root = createRoot(document.getElementById('root'));
act(() => root.render(<Counter />));
const click = (id) => act(() => document.getElementById(id).click());
click('same');
console.log(document.getElementById('same').textContent);
click('fn');
console.log(document.getElementById('same').textContent);
```

```output
1
4
```

### When effects run and clean up
The effect subscribes to a room. Watch the order when the prop changes and when the component leaves.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act, useEffect } = require('react');
const { createRoot } = require('react-dom/client');

function Room({ id }) {
  useEffect(() => {
    console.log('join', id);
    return () => console.log('leave', id);
  }, [id]);
  console.log('render', id);
  return <p>{id}</p>;
}

const root = createRoot(document.getElementById('root'));
act(() => root.render(<Room id="red" />));
act(() => root.render(<Room id="red" />));
act(() => root.render(<Room id="blue" />));
act(() => root.unmount());
```

```output
render red
join red
render red
render blue
leave red
join blue
leave blue
```

== fail
**1. Too many re-renders. React limits the number of renders to prevent an infinite loop.**

Cause: A setter is called during rendering, often `onClick={setOpen(true)}` which calls it immediately.

Fix: Pass a function: `onClick={() => setOpen(true)}`.

**2. Rendered more hooks than during the previous render.**

Cause: A hook sits after an early return or inside a condition.

Fix: Call all hooks first and put the condition inside them or after them.

**3. An item is pushed to the array but the list does not update**

Cause: The existing array was mutated and passed to the setter, so React sees the same reference.

Fix: Create a new one: `setItems((list) => [...list, item])`.

**4. An interval always logs the starting count**

Cause: The effect ran once and its callback closed over the first render's value.

Fix: Use an updater function inside the interval, or add the value to the dependencies and clean up properly.

== practice
Build a stopwatch with start, stop and reset. Keep elapsed time in state and the interval id in a ref. It works when pressing start twice does not speed it up, unmounting leaves no timer running, and reset during a run behaves predictably.

== real
State is kept as close to its users as possible and lifted only when two components must share it. Complex transitions move into `useReducer`, where they can be tested as a pure function. Server data is handled by a query library or framework loader, not by hand written effects. Repeated logic becomes a custom hook such as `useOnlineStatus`. Strict Mode mounts, unmounts and mounts effects again in development, which quickly exposes a missing cleanup. The hooks lint rules are treated as errors.

== quiz
? count is 0 and a handler calls setCount(count + 1) twice. What renders next?
+ 1
- 2
- 0
- It throws
= Both calls use the same snapshot value of 0.
? Why must hooks be called in the same order on every render?
+ React matches them to stored state by call position
- JavaScript requires it
- Hooks are sorted alphabetically
- The compiler renames them
= A skipped call shifts every later hook onto the wrong record.
? Which change does not by itself cause a render?
+ Assigning ref.current
- Calling a state setter with a new value
- Dispatching to a reducer that returns a new object
- A parent re-rendering
= Refs are a mutable box React does not watch.
? When does an effect's cleanup run?
+ Before the effect runs again and when the component unmounts
- Only when the page closes
- Before every render
- Immediately after the effect
= It undoes the previous setup.
? You display the full name from firstName and lastName state. Best approach?
+ Compute it during rendering
- Keep fullName in state and update it in an effect
- Store it in a ref
- Set it from a timer
= Derived values need no storage.

@@ 3 Context and composition
== why
Some data is needed far down the tree: the signed in user, the colour theme, the language. Passing it through every layer forces components that do not care about it to accept and forward it, a chore called prop drilling that makes them harder to move and reuse.

React offers two answers. Composition means a component receives ready made elements, usually as `children`, so the data can be handed straight to whoever needs it without the middle layers knowing. Context lets a provider publish a value that any descendant can read directly.

Composition should be tried first. It keeps data flow visible in the code. Context is the right tool when many components at unpredictable depths need the same value.

== inside
`children` is an ordinary prop. In `<Card><Avatar user={user} /></Card>`, the `Avatar` element is created by the parent, which already has `user`; `Card` merely decides where to put it. Extra named slots, such as `header` or `footer`, are just more props holding elements.

`createContext(defaultValue)` creates a channel. In React 19 you render the context itself as the provider, `<Theme value="dark">`; earlier versions use `<Theme.Provider>`. `useContext(Theme)` walks up the tree to the nearest provider above the calling component. If there is none, it returns the default.

When a provider's value changes by `Object.is`, every component that reads that context renders again, even if a `memo` wrapper sits in between. A value written as an inline object, `value={{ user, logout }}`, is new on every render of the provider, so all consumers update every time.

| Approach | Good for | Cost |
|---|---|---|
| Plain props | a level or two | verbose when deep |
| Composition with children | layouts and containers | parent assembles more |
| Context | widely read, slowly changing data | all readers re-render |
| External store | frequent, fine grained updates | another dependency |

> **Key point:** Context transports a value; it does not manage it. The state still lives in some component's `useState` or `useReducer`, or in a store.

== diagram
type: layers
title: Where a theme value is looked up
- Root provider: supplies the light theme to the whole app
- Page layout: passes children through without reading the theme
- Sidebar provider: overrides the value with dark for its own subtree
- Button in the sidebar: reads the nearest provider and receives dark

== examples
### Slots instead of forwarding
`Layout` and `Panel` never learn that a user exists, yet the name appears inside them.

```jsx
import { renderToStaticMarkup } from 'react-dom/server';

const Panel = ({ title, children }) => (
  <section>
    <h2>{title}</h2>
    {children}
  </section>
);
const Layout = ({ aside, children }) => (
  <div>
    <aside>{aside}</aside>
    <main>{children}</main>
  </div>
);

const user = { name: 'Priya' };
console.log(renderToStaticMarkup(
  <Layout aside={<span>{user.name}</span>}>
    <Panel title="Inbox"><p>2 unread</p></Panel>
  </Layout>
));
```

```output
<div><aside><span>Priya</span></aside><main><section><h2>Inbox</h2><p>2 unread</p></section></main></div>
```

### Nearest provider wins
The same component reads different values depending on where it is rendered. The first has no provider and receives the default.

```jsx
import { createContext, useContext } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

const Theme = createContext('plain');
const Tag = () => <b>{useContext(Theme)}</b>;

console.log(renderToStaticMarkup(
  <>
    <Tag />
    <Theme value="light">
      <Tag />
      <Theme value="dark"><Tag /></Theme>
    </Theme>
  </>
));
```

```output
<b>plain</b><b>light</b><b>dark</b>
```

### Who renders when the value changes
`Middle` is memoised and reads nothing, so it is skipped. The reader inside it still updates.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act, createContext, memo, useContext, useState } = require('react');
const { createRoot } = require('react-dom/client');

const Count = createContext(0);
let setOutside;

function Reader() {
  const n = useContext(Count);
  console.log('Reader renders', n);
  return <p>{n}</p>;
}
const Middle = memo(function Middle() {
  console.log('Middle renders');
  return <Reader />;
});
function App() {
  const [n, setN] = useState(1);
  setOutside = setN;
  return <Count value={n}><Middle /></Count>;
}

act(() => createRoot(document.getElementById('root')).render(<App />));
console.log('--- update');
act(() => setOutside(2));
```

```output
Middle renders
Reader renders 1
--- update
Reader renders 2
```

== fail
**1. useContext returns the default although a provider exists**

Cause: The provider is rendered by the same component that reads it, or below it, so it is not above the reader. Duplicate copies of the module that creates the context cause the same symptom.

Fix: Move the reading into a child of the provider.

**2. TypeError: Cannot read properties of null (reading 'user')**

Cause: The context default is `null` and a component rendered outside the provider.

Fix: Write a `useSession` hook that throws a clear message when the value is `null`.

**3. Every consumer re-renders on unrelated changes**

Cause: The provider value is a fresh object each render, or one context holds unrelated data.

Fix: Memoise the value, and split fast changing and stable data into separate contexts.

**4. A reusable component cannot be used outside one screen**

Cause: It reads an application context for data it could have received as a prop.

Fix: Accept props, and let a thin wrapper connect it to context.

== practice
Build a `Tabs` component set: `Tabs`, `Tab` and `TabPanel`, sharing the selected id through a private context. It succeeds when two independent tab groups on one page do not affect each other, a `Tab` used outside `Tabs` throws an understandable error, and the consumer of the component passes no selection props to individual tabs.

== real
Applications typically provide theme, locale, session and query client at the root. Each context is wrapped in a provider component and a hook so the raw context object is never exported. Compound components such as menus and accordions use private context to share state among their parts. State that changes many times per second, like pointer position or a large editable grid, goes into an external store with selectors, so components update only when their slice changes.

== quiz
? Which component receives the context value?
+ Any descendant that calls useContext, taking the nearest provider above it
- Only direct children of the provider
- Every component in the app
- Only the component rendering the provider
= Depth does not matter, position in the tree does.
? Why can passing children avoid prop drilling?
+ The parent builds the element with its data, so layers in between only place it
- children are global variables
- React copies all props to children
- It creates a context automatically
= The wrapper never needs to know about the data.
? A memo wrapped component sits between a provider and a consumer. The value changes. What happens?
+ The consumer renders even if the middle component is skipped
- Neither renders
- Only the middle component renders
- The update is lost
= Context propagation passes through memoisation.
? `value={{ user }}` written inline causes what?
+ A new object each provider render, so all consumers render again
- A compile error
- The value never updates
- Consumers receive the default
= React compares the old and new value with Object.is, not by contents.
? What is the value when no provider exists above?
+ The default given to createContext
- undefined in all cases
- The last value used anywhere
- An error is thrown
= The default is the fallback.

@@ 4 Routing and data fetching
== why
A single page application loads once and then changes what it shows without asking the server for a new document. Users still expect the web to behave like the web: each screen has an address, the back button works, and a shared link opens the same thing. Routing provides that by mapping the URL to components.

Most routes need data. Fetching it brings states that a static page never had: waiting, failure, an empty result and stale results arriving after the user has moved on. Handling only the success case is the commonest reason an app feels unreliable.

React itself includes no router and no data layer. Frameworks and libraries such as Next.js, React Router and TanStack Query provide them, built from mechanisms you can understand on your own.

== inside
Client routing relies on the History API. Clicking an intercepted link calls `history.pushState`, which changes the address without a page load, and the router renders the matching component. Pressing back fires `popstate`. The web server must return the application for deep URLs, or a refresh on `/orders/7` gives a 404.

The URL is state. Path parameters identify a thing, query parameters describe a view of it, such as a filter or page. Keeping these in the URL, not in `useState`, makes the screen shareable.

Fetching inside an effect has a race: request A for user 1 and request B for user 2 are in flight, and A returns last. Without protection, the page shows the wrong user. The effect's cleanup runs before the next effect, so it can mark the old request as ignored or abort it.

| State | What to show |
|---|---|
| pending | a placeholder with the final layout |
| error | what failed and a retry control |
| empty | an explanation and a next action |
| success | the data |

Route loaders, offered by React Router and frameworks, start fetching when navigation begins, not after components mount, which avoids chains of requests where each level waits for its parent.

> **Key point:** An effect that fetches needs a cleanup. Without one, the result that is displayed depends on which response happened to arrive last.

== diagram
type: flow
title: Navigating to a product page
- Link click: the router cancels the full page load
- History update: the address bar shows the new path
- Match: the path pattern yields the product id parameter
- Fetch: data is requested by a loader or an effect with a signal
- Render: pending, error, empty or success is shown

== examples
### Routes and loaders with React Router
This needs the `react-router` package, so it is shown without output.

```jsx
import { createBrowserRouter, useLoaderData } from 'react-router';
import { RouterProvider } from 'react-router/dom';

async function productLoader({ params, request }) {
  const res = await fetch(`/api/products/${params.id}`, { signal: request.signal });
  if (!res.ok) throw new Response('Not found', { status: res.status });
  return res.json();
}

function Product() {
  const product = useLoaderData();
  return <h1>{product.name}</h1>;
}

const router = createBrowserRouter([
  { path: '/products/:id', loader: productLoader, Component: Product, errorElement: <p>Could not load</p> },
]);

export default () => <RouterProvider router={router} />;
```

### What a path pattern does
A few lines show how a pattern becomes parameters and how the query string is read with the standard URL class.

```js
function match(pattern, pathname) {
  const want = pattern.split('/');
  const got = pathname.split('/');
  if (want.length !== got.length) return null;
  const params = {};
  for (let i = 0; i < want.length; i++) {
    if (want[i].startsWith(':')) params[want[i].slice(1)] = decodeURIComponent(got[i]);
    else if (want[i] !== got[i]) return null;
  }
  return params;
}

const url = new URL('https://shop.test/products/blue%20mug?page=2');
console.log(JSON.stringify(match('/products/:id', url.pathname)), url.searchParams.get('page'));
console.log(match('/orders/:id', url.pathname));
```

```output
{"id":"blue mug"} 2
null
```

### Ignoring a stale response
The first user loads slowly. The selection changes before it arrives, and the cleanup stops the late answer from overwriting the newer one.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act, useEffect, useState } = require('react');
const { createRoot } = require('react-dom/client');

const load = (id) => new Promise((r) => setTimeout(() => r(`user ${id}`), id === 1 ? 60 : 10));

function User({ id }) {
  const [name, setName] = useState('loading');
  useEffect(() => {
    let current = true;
    load(id).then((value) => {
      if (current) setName(value);
      else console.log('ignored', value);
    });
    return () => { current = false; };
  }, [id]);
  return <p>{name}</p>;
}

(async () => {
  const root = createRoot(document.getElementById('root'));
  act(() => root.render(<User id={1} />));
  act(() => root.render(<User id={2} />));
  await act(() => new Promise((r) => setTimeout(r, 100)));
  console.log(document.body.textContent);
})();
```

```output
ignored user 1
user 2
```

== fail
**1. Refreshing a deep link gives a 404 from the server**

Cause: The server looks for a file at that path.

Fix: Configure it to serve `index.html` for application routes, while API and asset paths still behave normally.

**2. useNavigate() may be used only in the context of a <Router> component.**

Cause: A component using router hooks was rendered outside the router, often in a test.

Fix: Render it within a router, using a memory router in tests.

**3. The request repeats endlessly**

Cause: An effect depends on an object or function that is recreated each render and also sets state.

Fix: Depend on primitive values such as the id, or define the object inside the effect.

**4. Details of the previous item show under the new heading**

Cause: State from the earlier route was reused and not cleared when the parameter changed.

Fix: Give the component `key={id}` so it remounts, or track which id the data belongs to.

== practice
Build a list and detail view where the search term and page number live in the query string. It is right when a copied URL reproduces the screen, back and forward restore previous searches, an empty search result says so, and a simulated failure offers a retry that works.

== real
Teams rarely write fetch effects by hand. Loaders or TanStack Query provide caching, deduplication, cancellation and refetching. Routes are split into separate bundles with `lazy`. Errors are caught by route level error boundaries so that one broken panel does not blank the page. Server rendering frameworks fetch on the server and stream HTML to reduce waiting. Analytics and page titles are updated on navigation, and focus is moved to the new heading for screen reader users.

== quiz
? Why keep a filter in the query string?
+ Links, reload and back button restore the same view
- It hides the filter from users
- It makes rendering faster
- State hooks cannot hold strings
= The URL is shareable state.
? Two fetches are in flight and the older finishes last. What prevents wrong data?
+ The effect cleanup marking or aborting the earlier request
- React ordering responses automatically
- Using async functions
- A longer timeout
= Promises resolve in whatever order the network gives.
? What does history.pushState do?
+ Changes the URL without loading a new document
- Reloads the page
- Sends the URL to the server
- Clears component state
= The router then decides what to render.
? What advantage does a route loader have over fetching in an effect?
+ Fetching starts at navigation without waiting for the component to mount
- It removes the need for error handling
- It works without JavaScript in any app
- It never requires a network
= This avoids request waterfalls.
? A successful response returns an empty list. What should show?
+ A specific empty state
- The loading spinner
- The error message
- A blank area
= Empty is a normal result that deserves explanation.

@@ 5 Forms and validation
== why
Forms are where users give you something and where they are most easily lost: an error that appears too early, a message that does not say what is wrong, a button that submits twice. They are also where data enters your system, so what arrives has to be checked.

There are two goals that must not be confused. Validation in the browser helps the person, giving quick and specific feedback. Validation on the server protects the system, because anyone can send a request without your form. You need both.

React lets you either keep each field's value in state or leave it in the DOM and read it at submission. Choosing well keeps form code short.

== inside
A controlled input receives `value` from state and reports changes through `onChange`. State is the source of truth, so you can format as the user types or disable a button based on content. Every keystroke renders the component.

An uncontrolled input takes `defaultValue` and keeps its own value. You read it with `FormData` when the form is submitted. Fields need a `name` attribute to appear there.

| Aspect | Controlled | Uncontrolled |
|---|---|---|
| Value lives in | React state | the DOM |
| Set with | `value` and `onChange` | `defaultValue` |
| Read | from state | `FormData` or a ref |
| Suits | live formatting, dependent fields | simple submit forms |

React 19 also accepts a function as the `action` of a form. React runs it in a transition and passes it the `FormData`, and `useActionState` exposes the returned result and a pending flag, while `useFormStatus` tells a child button that submission is in progress.

The browser has built-in constraint validation: `required`, `type="email"`, `minLength`, `pattern`. It works without JavaScript, though its messages are hard to style. `noValidate` turns off the popups if you display your own.

> **Key point:** An input must not switch between uncontrolled and controlled. Give a controlled text field an empty string, never `undefined`, as its starting value.

== diagram
type: flow
title: Submitting a form
- Submit event: triggered by the button or the Enter key
- Collect: values come from state or from FormData
- Validate: return a map of field names to messages
- Show errors: mark invalid fields and move focus to the first one
- Send: disable resubmission while the request is pending
- Server reply: apply server side errors to the same fields

== examples
### Validation as a pure function
Keeping rules outside the component makes them testable and reusable on a Node server.

```js
function validate({ email = '', age = '' }) {
  const errors = {};
  if (!email.trim()) errors.email = 'Enter your email';
  else if (!/^[^\s@]+@[^\s@]+$/.test(email.trim())) errors.email = 'Email needs an @ and a domain';
  if (!/^\d+$/.test(age) || Number(age) < 18) errors.age = 'You must be 18 or over';
  return errors;
}

console.log(JSON.stringify(validate({ email: 'mo@site', age: '30' })));
console.log(JSON.stringify(validate({ email: 'mo', age: '17' })));
console.log(JSON.stringify(validate({})));
```

```output
{}
{"email":"Email needs an @ and a domain","age":"You must be 18 or over"}
{"email":"Enter your email","age":"You must be 18 or over"}
```

### Submitting an uncontrolled form
The values are read from the form when it is submitted. The first attempt fails and shows messages, the second passes.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act, useState } = require('react');
const { createRoot } = require('react-dom/client');

function Signup() {
  const [error, setError] = useState('');
  function onSubmit(e) {
    e.preventDefault();
    const data = new window.FormData(e.currentTarget);
    const name = data.get('name').trim();
    setError(name ? '' : 'Name is required');
    if (name) console.log('send', JSON.stringify({ name }));
  }
  return (
    <form onSubmit={onSubmit} noValidate>
      <input name="name" defaultValue="" aria-invalid={error !== ''} />
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

act(() => createRoot(document.getElementById('root')).render(<Signup />));
const form = document.querySelector('form');
const input = document.querySelector('input');
const submit = () => act(() => { form.dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true })); });

submit();
console.log(document.querySelector('[role=alert]').textContent, input.getAttribute('aria-invalid'));
input.value = '  Lin ';
submit();
console.log(document.querySelector('[role=alert]'), input.getAttribute('aria-invalid'));
```

```output
Name is required true
send {"name":"Lin"}
null false
```

### A form action with pending state
This React 19 pattern needs a real browser form submission, so it is not run here.

```jsx
import { useActionState } from 'react';

async function subscribe(previous, formData) {
  const res = await fetch('/api/subscribe', { method: 'POST', body: formData });
  return res.ok ? { done: true } : { error: (await res.json()).message };
}

export default function Newsletter() {
  const [state, action, pending] = useActionState(subscribe, {});
  return (
    <form action={action}>
      <label>Email <input type="email" name="email" required /></label>
      <button disabled={pending}>{pending ? 'Sending' : 'Subscribe'}</button>
      {state.error && <p role="alert">{state.error}</p>}
      {state.done && <p role="status">Subscribed</p>}
    </form>
  );
}
```

== fail
**1. A component is changing an uncontrolled input to be controlled.**

Cause: `value` started as `undefined`, typically before data loaded, and later became a string.

Fix: Use `value={name ?? ''}` or render the form after the data exists.

**2. Typing does nothing in the field**

Cause: `value` is set with no `onChange` that updates it. React warns that you provided a value prop without an onChange handler.

Fix: Add the handler, or use `defaultValue`.

**3. FormData.get returns null**

Cause: The input has no `name`, or it sits outside the form.

Fix: Name every field that should be submitted.

**4. The order is created twice**

Cause: The button stays active while the first request is pending.

Fix: Disable it during submission and have the server accept an idempotency key.

== practice
Build a booking form with name, date and number of guests. Show errors after submission, link each message to its field with `aria-describedby`, and focus the first invalid one. It passes when you can complete it with the keyboard alone, a past date is refused, typed values survive a failed submit and double clicking sends one request.

== real
Larger forms use React Hook Form, which relies mostly on uncontrolled inputs to limit rendering, combined with a schema library such as Zod so that rules are shared with the server. Server errors are returned per field with stable codes that the client turns into translated messages. Long forms save drafts. Passwords are never logged and `autocomplete` attributes are set so password managers work.

== quiz
? Where does an uncontrolled input keep its value?
+ In the DOM element
- In React state
- In a context
- In the server session
= You read it on submit or through a ref.
? Why validate on the server when the client already does?
+ Requests can be sent without using your form
- Browsers cannot run validation
- The server is faster
- React removes client checks in production
= Client checks are a convenience, not a guarantee.
? What is required for a field to appear in FormData?
+ A name attribute and membership of the form
- An id attribute
- A value prop
- A label
= FormData is keyed by name.
? Which starting value keeps a controlled text input controlled?
+ An empty string
- undefined
- null
- No value prop
= The other options make React treat it as uncontrolled.
? What does preventDefault do in onSubmit?
+ Stops the browser from navigating to submit the form itself
- Cancels validation
- Prevents state updates
- Disables the button
= Your code then handles the request.

@@ 6 Testing with RTL
== why
A component can render without errors and still be broken: the button does nothing, the error never appears, the list shows yesterday's data. Testing what a user can see and do catches those faults.

React Testing Library (RTL) is built around that idea. Its queries find elements the way a person or a screen reader would, by role, label and text, and it gives no easy access to component state or internal methods. Tests written this way survive refactoring, because renaming a hook or splitting a component changes nothing the user notices.

It also works as a mild accessibility check. If a test cannot find your button by its role and name, assistive technology will struggle as well.

== inside
RTL renders your component into a DOM, usually provided by jsdom under Vitest or Jest, using React's `createRoot`. Updates are wrapped in `act`, which makes React flush rendering and effects before the next line of the test runs.

Queries come in three families.

| Prefix | No match | Use for |
|---|---|---|
| `getBy` | throws | things that must be there now |
| `queryBy` | returns null | asserting something is absent |
| `findBy` | rejects after a timeout | things that appear later |

Prefer `getByRole` with a name, then label text, then visible text. `getByTestId` is the last resort.

`userEvent` imitates a real interaction: typing fires focus, key and input events in order, and a disabled button does not receive clicks. `fireEvent` dispatches one synthetic event and is lower level.

`findBy` and `waitFor` poll until a condition holds or time runs out, so there is no need for fixed sleeps. Network calls are best faked at the boundary, for instance with Mock Service Worker, so that your own fetching code still runs.

> **Key point:** Await every `userEvent` call and every `findBy`. A forgotten `await` lets the assertion run before the screen has changed, and the failure message will point at the wrong thing.

== diagram
type: flow
title: A behaviour test from start to finish
- Arrange: render the component with fake dependencies
- Find: locate controls by role and accessible name
- Act: type and click through userEvent
- Wait: findBy polls until the expected text appears
- Assert: check what the user would see and what was sent

== examples
### A test with Testing Library
This needs `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/user-event` and `@testing-library/jest-dom`, so no output is shown.

```jsx
import '@testing-library/jest-dom/vitest';
import { render, screen, cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { Invite } from './Invite.jsx';

afterEach(cleanup);

it('invites a colleague and confirms', async () => {
  const user = userEvent.setup();
  const send = vi.fn().mockResolvedValue(undefined);
  render(<Invite send={send} />);

  await user.type(screen.getByLabelText('Email'), 'kim@example.com');
  await user.click(screen.getByRole('button', { name: 'Invite' }));

  expect(await screen.findByRole('status')).toHaveTextContent('Invitation sent');
  expect(send).toHaveBeenCalledWith('kim@example.com');
});
```

### The same test by hand
Using only React and jsdom shows what the library automates: rendering inside `act`, setting an input the way a browser does, and waiting for async work.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const assert = require('node:assert');
const { act, useState } = require('react');
const { createRoot } = require('react-dom/client');

function Invite({ send }) {
  const [email, setEmail] = useState('');
  const [sent, setSent] = useState(false);
  async function onClick() {
    await send(email);
    setSent(true);
  }
  return (
    <>
      <input aria-label="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
      <button onClick={onClick}>Invite</button>
      {sent && <p role="status">Invitation sent</p>}
    </>
  );
}

function type(input, text) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  setter.call(input, text);
  input.dispatchEvent(new window.Event('input', { bubbles: true }));
}

(async () => {
  const calls = [];
  act(() => createRoot(document.getElementById('root')).render(<Invite send={async (e) => calls.push(e)} />));
  assert.strictEqual(document.querySelector('[role=status]'), null);
  act(() => type(document.querySelector('[aria-label=Email]'), 'kim@example.com'));
  await act(async () => document.querySelector('button').click());
  console.log(document.querySelector('[role=status]').textContent);
  console.log(calls.join());
})();
```

```output
Invitation sent
kim@example.com
```

== fail
**1. TestingLibraryElementError: Unable to find an accessible element with the role "button" and name**

Cause: The element is not a real button, its name differs, or it has not appeared yet.

Fix: Read the list of available roles in the error output, use semantic elements, and use `findBy` for later content.

**2. Warning that an update was not wrapped in act(...)**

Cause: State changed after the test stopped waiting, such as a request that resolves late.

Fix: Await the visible result of that update before the test ends.

**3. Invalid Chai property: toBeInTheDocument**

Cause: The DOM matchers were not registered with Vitest.

Fix: Import `@testing-library/jest-dom/vitest` in a setup file.

**4. Found multiple elements with the role**

Cause: Cleanup did not run between tests, or the page truly has several matches.

Fix: Call `cleanup` after each test if globals are disabled, or narrow with a name or `within`.

== practice
Test a login form: empty submission shows messages, wrong credentials show the server's error, success calls a callback once. Use only role and label queries. It is finished when renaming every internal state variable leaves the tests green and removing the error paragraph turns one red.

== real
Teams write component tests for behaviour with logic in it and skip trivial markup. A shared `render` helper wraps providers such as router, theme and query client, with a new query cache per test. Mock Service Worker defines API handlers reused in development. Real layout, focus order across pages and browser specific behaviour belong in Playwright tests, since jsdom performs no layout. CI runs component tests on every pull request.

== quiz
? Which query asserts that a message is not shown?
+ queryByText, expecting null
- getByText, expecting null
- findByText, expecting null
- getByRole with a timeout
= `getBy` throws before the assertion can run.
? Why prefer getByRole over getByTestId?
+ It reflects how users and assistive technology identify the element
- Test ids are not supported
- Role queries need no DOM
- It runs without rendering
= It also flags missing accessible names.
? What should you use for content that appears after a request?
+ await findBy...
- A fixed one second sleep
- getBy immediately
- queryBy once
= It polls until the content appears or times out.
? Why should a test not inspect component state?
+ Refactoring internals would break tests although behaviour is unchanged
- React forbids reading state anywhere
- State is always stale
- It makes tests run in the browser only
= Test the contract the user sees.
? What is the job of act?
+ Make React apply pending updates and effects before the test continues
- Mock the network
- Create the DOM
- Retry failing assertions
= Without it assertions can see an outdated screen.

@@ 7 Performance optimization
== why
An interface feels slow when it does not respond in time: typing lags, a click waits, a page stays blank. React is fast enough for most screens without any tuning, and adding memoisation everywhere makes code harder to read for no visible gain.

Performance work therefore starts with measurement. Find which interaction is slow and why: too much JavaScript downloaded, requests waiting on each other, one component doing expensive work, or thousands of elements in the DOM. Each has a different cure, and guessing usually picks the wrong one.

The part specific to React is rendering: understanding when components run again and how to stop work that changes nothing.

== inside
A component renders when its state changes, when its parent renders, or when a context it reads changes. A parent rendering re-renders all its children by default, whether or not their props differ. Rendering is not the same as updating the DOM: if the output matches, React commits nothing, though the function still ran.

`memo` wraps a component so that React skips it when every prop is identical by `Object.is`. Objects, arrays and functions created during the parent's render are new each time and defeat it. `useMemo` caches a computed value and `useCallback` caches a function, both until their dependencies change. The React Compiler can insert this memoisation automatically where a project enables it.

| Symptom | Likely remedy |
|---|---|
| Typing lags while a big list filters | `useDeferredValue` or `startTransition` |
| A child re-renders for no reason | move state down, or `memo` |
| Slow first load | split code with `lazy` and `Suspense` |
| Huge tables | virtualise the rows |

Often the best fix is structural. State kept in the component that uses it re-renders only that branch, and elements passed as `children` are not re-rendered when the wrapper's own state changes.

Transitions mark an update as less urgent, so React can keep input responsive and interrupt the slow rendering.

> **Key point:** `useMemo` and `memo` are optimisations, not guarantees. Code must be correct without them.

== diagram
type: flow
title: Investigating a slow interaction
- Reproduce: record the exact click or keystroke that lags
- Measure: use the React Profiler and the browser performance panel
- Locate: find the component or task taking the time
- Change structure first: move state down or pass children
- Memoise if needed: stabilise props for the expensive subtree
- Measure again: keep the change only if the numbers improve

== examples
The scripts count how often functions run, which is easier to reason about than timings.

### memo and the unstable prop
Both rows are memoised. One receives a new array each time, so its wrapper never helps.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act, memo, useState } = require('react');
const { createRoot } = require('react-dom/client');

const Row = memo(function Row({ label }) {
  console.log('render', label);
  return <li>{label}</li>;
});
const fixedTags = ['a'];
let bump;

function List() {
  const [n, setN] = useState(0);
  bump = () => setN(n + 1);
  return (
    <ul>
      <Row label="stable" tags={fixedTags} />
      <Row label="unstable" tags={['a']} />
    </ul>
  );
}

act(() => createRoot(document.getElementById('root')).render(<List />));
console.log('--- parent update');
act(() => bump());
```

```output
render stable
render unstable
--- parent update
render unstable
```

### Caching an expensive filter
The filter runs when its inputs change, not when an unrelated theme flips.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act, useMemo } = require('react');
const { createRoot } = require('react-dom/client');

const words = ['apple', 'banana', 'cherry'];

function Search({ query, theme }) {
  const matches = useMemo(() => {
    console.log('filtering for', query);
    return words.filter((w) => w.includes(query));
  }, [query]);
  return <p className={theme}>{matches.join(' ')}</p>;
}

const root = createRoot(document.getElementById('root'));
act(() => root.render(<Search query="an" theme="light" />));
act(() => root.render(<Search query="an" theme="dark" />));
act(() => root.render(<Search query="e" theme="dark" />));
console.log(document.body.textContent);
```

```output
filtering for an
filtering for e
apple cherry
```

### Loading a heavy view on demand
This needs a bundler to produce the separate file.

```jsx
import { lazy, Suspense, useState } from 'react';

const Report = lazy(() => import('./Report.jsx'));

export default function Dashboard() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Show report</button>
      {open && (
        <Suspense fallback={<p>Loading report</p>}>
          <Report />
        </Suspense>
      )}
    </>
  );
}
```

== fail
**1. memo has no effect**

Cause: A prop is an inline object, array or arrow function.

Fix: Move constants outside the component, or memoise the value the child receives.

**2. A memoised value is stale**

Cause: A dependency was left out of the array.

Fix: List every reactive value used inside, and obey the exhaustive-deps lint rule.

**3. A lazy component reloads and loses state on each render**

Cause: `lazy` was called inside a component, creating a new type every time.

Fix: Declare it at module top level.

**4. Scrolling a long table stutters**

Cause: Thousands of DOM nodes exist at once, which memoisation cannot fix.

Fix: Render only visible rows with a virtualisation library, or paginate.

== practice
Render 5,000 items with a text filter and profile typing. Apply one change at a time: move the input state, defer the filtered value, then virtualise. Record the Profiler numbers after each. You have succeeded when you can say which change helped and by how much, and have removed any change that did not.

== real
Teams track Core Web Vitals, including Interaction to Next Paint, from real users, not only from developer machines. Bundle size budgets fail CI when a dependency bloats a route. Profiling is done on a production build with CPU throttling, since development mode is much slower. Images are sized and lazy loaded, and data requests are started in parallel. Memoisation is added where a profile shows a need, or handled by the compiler.

== quiz
? A parent's state changes. Which children run again by default?
+ All of them, even with unchanged props
- Only those whose props changed
- None
- Only the first child
= Skipping requires memo or an unchanged element.
? Why does `memo` fail with `onSelect={() => pick(id)}`?
+ The function is new on every parent render
- memo ignores function props
- Arrow functions cannot be passed
- React compares functions by their source text
= Comparison is by identity.
? What is the first step for a reported slowness?
+ Measure the specific interaction
- Wrap every component in memo
- Rewrite state with context
- Upgrade the server
= Without a measurement you cannot tell what to fix.
? What does useDeferredValue help with?
+ Keeping input responsive while a heavy part updates slightly later
- Making network requests faster
- Reducing bundle size
- Caching across page reloads
= The urgent update renders first.
? Which helps a page whose initial JavaScript is too large?
+ Splitting rarely used views with lazy
- useCallback everywhere
- Keys on list items
- More state variables
= Less code is downloaded up front.

@@ 8 Accessibility
== why
People use your interface with a keyboard only, with a screen reader, with screen magnification, with voice control, or one handed on a train. An interface that needs a precise mouse and good eyesight shuts many of them out, and in many places that is also a legal problem.

Most of the work is not exotic. Native HTML elements already carry behaviour and meaning: a `button` can be focused, is activated by Enter and Space and announces itself as a button. Problems mostly arise when those elements are replaced with styled `div`s.

React adds its own responsibility. Because screens change without a page load, you must manage focus and announce updates that a browser would otherwise have handled.

== inside
The browser builds an accessibility tree alongside the DOM. Each node has a role, an accessible name, states such as expanded or checked, and a value. Screen readers and voice control use that tree, not your visual design. The name of a control comes from sources such as its label, its text content, or `aria-labelledby` and `aria-label`.

ARIA attributes change only what the tree reports. `role="button"` on a `div` announces a button but adds no focus and no keyboard handling. The first rule of ARIA is to use a native element where one exists.

| Need | Prefer | Avoid |
|---|---|---|
| An action | `button` | clickable `div` |
| Going somewhere | `a href` | button that sets the URL |
| Field caption | `label htmlFor` | placeholder only |
| Page regions | `nav`, `main`, headings | unlabelled `div`s |

In React, `aria-*` attributes are written as in HTML, while `for` becomes `htmlFor` and `tabindex` becomes `tabIndex`. The `useId` hook gives ids that are unique per component instance and match between server and client.

Live regions, such as `role="status"` and `role="alert"`, announce changes in their content. The region should be present before the text is inserted.

> **Key point:** An automated checker finds only part of the problems. Using the page with the keyboard and once with a screen reader finds what tools cannot.

== diagram
type: flow
title: Opening and closing a dialog
- Trigger: a real button that keyboard users can reach
- Open: focus moves into the dialog
- Contain: background content is inert while it is open
- Dismiss: Escape or a close button ends it
- Restore: focus returns to the button that opened it

== examples
### Native element against imitation
The markup shows what the browser is told. The first offers nothing to a keyboard or screen reader.

```jsx
import { renderToStaticMarkup } from 'react-dom/server';

console.log(renderToStaticMarkup(<div className="btn">Save</div>));
console.log(renderToStaticMarkup(<button type="button">Save</button>));
console.log(renderToStaticMarkup(<button type="button" aria-label="Close dialog" aria-expanded={false}>x</button>));
```

```output
<div class="btn">Save</div>
<button type="button">Save</button>
<button type="button" aria-label="Close dialog" aria-expanded="false">x</button>
```

### Connecting a field, its hint and its error
`useId` supplies ids, so two copies of the field never collide. The script checks the links rather than printing the generated ids.

```jsx
const { JSDOM } = require('jsdom');
const dom = new JSDOM('<div id="root"></div>');
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act, useId } = require('react');
const { createRoot } = require('react-dom/client');

function Field({ label, error }) {
  const id = useId();
  return (
    <p>
      <label htmlFor={id}>{label}</label>
      <input id={id} aria-invalid={Boolean(error)} aria-describedby={error ? `${id}-err` : undefined} />
      {error && <span id={`${id}-err`}>{error}</span>}
    </p>
  );
}

act(() => createRoot(document.getElementById('root')).render(
  <>
    <Field label="Email" error="Enter a valid email" />
    <Field label="City" />
  </>
));

for (const input of document.querySelectorAll('input')) {
  const describedBy = input.getAttribute('aria-describedby');
  console.log(input.labels[0].textContent, input.getAttribute('aria-invalid'),
    describedBy ? document.getElementById(describedBy).textContent : 'no description');
}
console.log(new Set([...document.querySelectorAll('input')].map((i) => i.id)).size);
```

```output
Email true Enter a valid email
City false no description
2
```

### A dialog that manages focus
The native `dialog` element with `showModal` handles much of the work. This runs in a browser; jsdom does not implement modal behaviour.

```jsx
import { useRef } from 'react';

export default function DeleteButton({ onConfirm }) {
  const dialog = useRef(null);
  return (
    <>
      <button type="button" onClick={() => dialog.current.showModal()}>Delete</button>
      <dialog ref={dialog} aria-labelledby="delete-title">
        <h2 id="delete-title">Delete this file?</h2>
        <form method="dialog">
          <button>Cancel</button>
          <button onClick={onConfirm}>Delete file</button>
        </form>
      </dialog>
    </>
  );
}
```

== fail
**1. A control cannot be reached with Tab**

Cause: It is a `div` with `onClick`.

Fix: Use a `button`. Adding `tabIndex` and key handlers to a `div` recreates, badly, what the element already does.

**2. A screen reader announces only "button"**

Cause: An icon button has no accessible name.

Fix: Add visually hidden text or `aria-label`.

**3. Focus jumps to the top after navigation or deletion**

Cause: The focused element was removed from the DOM.

Fix: Move focus deliberately to the new heading or the next item, using a ref.

**4. The success message is never read out**

Cause: The live region was added together with its text.

Fix: Keep an empty `role="status"` element rendered and change its content.

== practice
Take a small app with a menu, a form and a delete action, unplug the mouse and complete every task. Then run an accessibility audit and a screen reader. It passes when focus is always visible, every control has a sensible spoken name, errors are announced and focus lands somewhere useful after each action.

== real
Teams set a target, commonly WCAG 2.2 level AA, and lint with `eslint-plugin-jsx-a11y`. Automated checks with axe run in component and browser tests. Complex widgets such as comboboxes and menus come from well tested headless libraries, since their keyboard patterns are easy to get wrong. Design reviews check colour contrast and motion preferences, and `prefers-reduced-motion` is respected.

== quiz
? What does adding role="button" to a div provide?
+ Only the announced role, with no focus or keyboard behaviour
- Full button behaviour
- A focus style
- Form submission
= ARIA changes semantics, not behaviour.
? Why is a placeholder not a replacement for a label?
+ It disappears when typing and is not a dependable accessible name
- Placeholders are invisible to CSS
- React removes placeholders
- It prevents form submission
= People need the caption while the field is filled.
? After deleting the focused list item, what should happen?
+ Move focus to a logical nearby element
- Leave focus handling to the browser
- Reload the page
- Disable keyboard input
= Otherwise focus falls back to the document.
? What is useId for in forms?
+ Unique ids linking labels and descriptions per instance
- Database primary keys
- Keys for list items
- Encrypting field names
= List keys should come from data instead.
? An automated audit reports no issues. What follows?
+ Manual keyboard and screen reader checks are still needed
- The page is fully accessible
- Contrast no longer matters
- Focus order is guaranteed correct
= Tools cannot judge whether names and order make sense.

@@ 9 Security (XSS, CSP)
== why
A React application runs in the user's browser with their session. If an attacker can run a script inside it, they can read the screen and call your API as that user. This is cross-site scripting.

React prevents the most common route by escaping text. That creates a risk of its own: the belief that a React app cannot have XSS. It can, through raw HTML insertion, dangerous URLs, direct DOM writes, spreading untrusted objects into props and compromised dependencies.

Knowing exactly where the protection stops is the point of this lesson. Content Security Policy then adds a browser enforced limit for what slips through.

== inside
When React renders a string as a child or an ordinary attribute, it either sets it through DOM APIs that treat it as text or, on the server, escapes the special characters. A payload is displayed, not executed.

`dangerouslySetInnerHTML={{ __html: value }}` bypasses this and parses the value as markup. It is safe only when the value was sanitised by a tool such as DOMPurify, or produced entirely by your own trusted code.

| Input lands in | Protected by React | Your job |
|---|---|---|
| `{text}` | yes | nothing |
| `title={text}` | yes | nothing |
| `href={url}` | only `javascript:` URLs, in React 19 | allow list protocols |
| `dangerouslySetInnerHTML` | no | sanitise |
| `ref.current.innerHTML` | no | use `textContent` |
| `{...props}` from JSON | no | pick known fields |

Server rendering adds another sink: embedding state as JSON inside a `<script>` tag. A string containing `</script>` ends the tag early, so the `<` character must be encoded.

A Content Security Policy is an HTTP header listing permitted sources. A strict one allows scripts carrying a per-response nonce or matching hash, so injected inline code does not run.

> **Key point:** Anything in the client bundle is public, including values from environment variables inlined at build time. Secrets belong on the server.

== diagram
type: layers
title: Defences against injected script
- Input validation: reject data that is clearly not what the field expects
- Output encoding: React escapes text and attribute values
- Explicit checks: protocols for links and a sanitiser for rich text
- Content Security Policy: the browser refuses unapproved scripts
- Cookie flags and server checks: limit what a successful script can gain

== examples
### What escaping covers
The same hostile string is shown as text, as an attribute, and as raw HTML.

```jsx
import { renderToStaticMarkup } from 'react-dom/server';

const evil = '<img src=x onerror=alert(1)>';
console.log(renderToStaticMarkup(<p>{evil}</p>));
console.log(renderToStaticMarkup(<p title={'" onmouseover="x'}>hover</p>));
console.log(renderToStaticMarkup(<p dangerouslySetInnerHTML={{ __html: '<b>raw</b>' }} />));
```

```output
<p>&lt;img src=x onerror=alert(1)&gt;</p>
<p title="&quot; onmouseover=&quot;x">hover</p>
<p><b>raw</b></p>
```

### Links from users
A safe link component accepts only web and mail protocols and falls back to plain text.

```jsx
import { renderToStaticMarkup } from 'react-dom/server';

function SafeLink({ href, children }) {
  let url;
  try {
    url = new URL(href);
  } catch {
    return <span>{children}</span>;
  }
  if (!['https:', 'http:', 'mailto:'].includes(url.protocol)) return <span>{children}</span>;
  return <a href={url.href} rel="noopener noreferrer">{children}</a>;
}

for (const href of ['https://example.org/me', 'javascript:alert(1)', 'data:text/html,x', 'not a url']) {
  console.log(renderToStaticMarkup(<SafeLink href={href}>site</SafeLink>));
}
```

```output
<a href="https://example.org/me" rel="noopener noreferrer">site</a>
<span>site</span>
<span>site</span>
<span>site</span>
```

### Embedding state in server HTML
`JSON.stringify` alone leaves a closing script tag intact. Encoding `<` keeps the data identical after parsing.

```js
const state = { bio: '</script><script>steal()</script>' };

const unsafe = JSON.stringify(state);
const safe = JSON.stringify(state).replace(/</g, '\\u003c');

console.log(unsafe.includes('</script>'), safe.includes('</script>'));
console.log(safe);
console.log(JSON.parse(safe).bio === state.bio);
```

```output
true false
{"bio":"\u003c/script>\u003cscript>steal()\u003c/script>"}
true
```

== fail
**1. A rich text comment executes a script**

Cause: Stored HTML went straight into `dangerouslySetInnerHTML`.

Fix: Sanitise with DOMPurify immediately before rendering, with an allow list of tags.

**2. Refused to load the script because it violates the following Content Security Policy directive**

Cause: A script comes from a source the policy does not list. Some browser versions phrase it as "Loading the script violates the following Content Security Policy directive".

Fix: Decide whether that script belongs there, then add its source, hash or nonce. Do not widen to `*`.

**3. An API key is found in the built JavaScript**

Cause: A variable exposed to the client, such as one with the `VITE_` prefix, held a secret.

Fix: Revoke the key, and call the service through your server.

**4. A user sets arbitrary attributes on an element**

Cause: An object from an API was spread into props, so it could contain `dangerouslySetInnerHTML`.

Fix: Pass only the fields you name.

== practice
Build a profile page showing a name, a website link and a formatted biography, all from a mock API returning hostile values. Make each harmless. Then serve it with a CSP in report only mode. It is done when no payload runs, ordinary bold text still displays in the biography and the report log shows no violations from your own code.

== real
Teams forbid `dangerouslySetInnerHTML` through lint rules and permit it only in one reviewed component that sanitises. CSP is rolled out in report only mode, then enforced with nonces. Dependencies are audited, lockfiles committed and third party scripts kept to a minimum. Session tokens live in `HttpOnly` cookies rather than local storage, and every permission is checked again by the API, because hiding a button protects nothing.

== quiz
? Which of these does React escape for you?
+ A string rendered as a child
- The __html value of dangerouslySetInnerHTML
- A string assigned to ref.current.innerHTML
- A string passed to eval
= Only React's normal rendering path encodes.
? Why check protocols on user supplied links?
+ Schemes other than web and mail can carry code or deceptive content
- React cannot render links
- https links are slower
- Escaping changes the address
= A URL is executable context, not just text.
? Where may a secret API key safely be?
+ On the server only
- In a VITE_ environment variable
- In React state
- In local storage
= Everything shipped to the browser can be read.
? What does a CSP nonce achieve?
+ Only script tags carrying that response's value are allowed to run
- It encrypts the scripts
- It sanitises HTML
- It authenticates the user
= Injected markup does not know the value.
? The admin button is hidden for ordinary users. Is the action protected?
+ No, the server must check permission on every request
- Yes, they cannot see it
- Yes, if CSP is enabled
- Yes, in production builds
= Requests can be made without the interface.

@@ 10 Enterprise design systems
== why
When several teams build screens, each tends to create its own button. Soon there are five shades of blue, three dialog behaviours and an accessibility fix that must be applied in a dozen places. A design system ends that by providing shared decisions: design tokens for colour, spacing and type, a library of components built on them, and guidance on when to use each.

The difficulty is not writing a button. It is designing an interface that many teams can use without forking it, and changing it without breaking them. That is API design and release management as much as front-end work.

== inside
Tokens are named values stored once. They come in levels: a base token such as `blue-600` states what a colour is, a semantic token such as `color-action` states what it is for. Components use semantic tokens, so a theme or rebrand changes the mapping and not the components. In the browser they are commonly CSS custom properties, which cascade, so a theme can be switched on any subtree.

Components expose variants with a closed set of values, not arbitrary style props. They forward native attributes, so that test ids, `aria` attributes and event handlers work. In React 19 a function component receives `ref` as an ordinary prop; earlier versions need `forwardRef`.

| Extension mechanism | Flexibility | Consistency risk |
|---|---|---|
| Variant prop | low | low |
| `children` and slots | medium | low |
| `className` override | high | high |
| Copying the component | unlimited | total |

The library is published as a package with `react` as a peer dependency, so the application and the library share one copy. Semantic versioning tells consumers what an upgrade may break.

> **Key point:** A visual change can break consumers as surely as a renamed prop. Treat size and spacing changes as part of the public interface.

== diagram
type: layers
title: From decision to screen
- Base tokens: raw colours, sizes and fonts
- Semantic tokens: named by purpose and remapped by themes
- Primitive components: button, input and dialog with accessibility built in
- Patterns: form layouts and empty states composed from primitives
- Product screens: teams assemble patterns with their own data

== examples
### Generating CSS variables from tokens
One source of truth produces the stylesheet, and the semantic layer refers to base values by name.

```js
const base = { 'blue-600': '#2255cc', 'gray-900': '#111111', 'white': '#ffffff' };
const themes = {
  light: { 'color-action': 'blue-600', 'color-text': 'gray-900' },
  dark: { 'color-action': 'blue-600', 'color-text': 'white' },
};

for (const [name, map] of Object.entries(themes)) {
  const lines = Object.entries(map).map(([token, ref]) => {
    if (!(ref in base)) throw new Error(`unknown base token ${ref}`);
    return `  --${token}: ${base[ref]};`;
  });
  console.log(`[data-theme="${name}"] {\n${lines.join('\n')}\n}`);
}
```

```output
[data-theme="light"] {
  --color-action: #2255cc;
  --color-text: #111111;
}
[data-theme="dark"] {
  --color-action: #2255cc;
  --color-text: #ffffff;
}
```

### A button with a deliberate interface
Variants are limited, native attributes pass through, and an unsupported variant fails loudly.

```jsx
import { renderToStaticMarkup } from 'react-dom/server';

const variants = { primary: 'btn btn-primary', quiet: 'btn btn-quiet' };

function Button({ variant = 'primary', loading = false, children, ...rest }) {
  if (!(variant in variants)) throw new Error(`Button: unknown variant "${variant}"`);
  return (
    <button type="button" className={variants[variant]} aria-busy={loading || undefined} disabled={loading} {...rest}>
      {children}
    </button>
  );
}

console.log(renderToStaticMarkup(<Button data-testid="save">Save</Button>));
console.log(renderToStaticMarkup(<Button variant="quiet" loading>Saving</Button>));
try {
  renderToStaticMarkup(<Button variant="neon">No</Button>);
} catch (err) {
  console.log(err.message);
}
```

```output
<button type="button" class="btn btn-primary" data-testid="save">Save</button>
<button type="button" class="btn btn-quiet" aria-busy="true" disabled="">Saving</button>
Button: unknown variant "neon"
```

### Deprecating without breaking
An old prop name keeps working for a release and is translated to the new one, with a notice that appears once.

```js
const warned = new Set();
function warnOnce(message) {
  if (!warned.has(message)) {
    warned.add(message);
    console.log('deprecated:', message);
  }
}

function normaliseProps({ kind, variant, ...rest }) {
  if (kind !== undefined) warnOnce('use "variant" instead of "kind"');
  return { variant: variant ?? kind ?? 'primary', ...rest };
}

console.log(JSON.stringify(normaliseProps({ kind: 'quiet' })));
console.log(JSON.stringify(normaliseProps({ kind: 'quiet', variant: 'primary' })));
console.log(JSON.stringify(normaliseProps({})));
```

```output
deprecated: use "variant" instead of "kind"
{"variant":"quiet"}
{"variant":"primary"}
{"variant":"primary"}
```

== fail
**1. Invalid hook call. Hooks can only be called inside of the body of a function component.**

Cause: The application and the library load two copies of React, often because the library listed it as a normal dependency.

Fix: Declare `react` and `react-dom` in `peerDependencies` and exclude them from the library bundle.

**2. A minor upgrade changes every page layout**

Cause: Default spacing or size changed without being treated as breaking.

Fix: Run visual regression tests and release such changes as major versions with migration notes.

**3. Teams copy a component to change one detail**

Cause: The interface has no slot or variant for a legitimate need.

Fix: Collect these cases and add a supported extension point.

**4. The library's styles disappear in the built application**

Cause: The package declares `"sideEffects": false` and the bundler drops CSS imports.

Fix: List stylesheet files in the `sideEffects` array.

== practice
Create a three component library, `Button`, `TextField` and `Stack`, using only semantic tokens. Add a dark theme without editing component code, then rename one prop with a deprecation path. It is successful when the theme switches by changing one attribute, old usage still renders with a warning, and each component passes keyboard testing.

== real
Mature systems have a documented catalogue, commonly built with Storybook, where each state is visible and visual and accessibility tests run. Releases use changesets and changelogs, and codemods rewrite consumer code for breaking changes. A small core team reviews contributions, while product teams propose additions from real needs. Adoption is measured, for example by how many screens use library components, and unused variants are removed.

== quiz
? Why should components use semantic tokens instead of raw colours?
+ Themes can remap purposes without editing components
- Raw colours are not valid CSS
- It reduces the number of renders
- Semantic tokens are faster to paint
= The indirection is what makes theming possible.
? How should React appear in a component library's package file?
+ As a peer dependency
- As a bundled dependency
- Only as a development dependency with its code inlined
- Not mentioned at all
= The host application must supply the single copy.
? Why forward native attributes to the underlying element?
+ Consumers need handlers, aria attributes and test ids to work
- It validates props at runtime
- It prevents styling
- It is required for tokens
= A wrapper that swallows attributes gets forked.
? Which change deserves a major version?
+ Removing a prop that consumers use
- Adding an optional variant
- Fixing a typo in documentation
- Improving an internal helper
= Existing code would stop working.
? What is the risk of allowing any className override?
+ Visual consistency erodes and internal markup becomes a public contract
- The component cannot render
- Tokens stop existing
- React ignores the class
= Consumers start depending on internals.
