@@ 1 HTML semantics and accessibility
== why
Before a page ships it has to work for people using a keyboard, a screen reader or a zoomed display. Native HTML elements carry roles, focus behaviour and keyboard handling that browsers expose in the accessibility tree. Auditing that tree is part of shipping, not an optional polish step. Checking it while you build is far cheaper than retrofitting it after complaints arrive.

```mermaid
flowchart LR
  h["HTML"] --> d["DOM"] --> a["accessibility tree"] --> at["screen reader"]
```
== concepts
- **Accessible name** — The text assistive technology announces for a control, from its label, content or `aria-label`.
- **Landmarks** — `header`, `nav`, `main` and `footer` let users jump between regions.
- **Focus order** — The sequence Tab follows, normally source order.
- **Contrast** — WCAG 2.2 level AA asks for 4.5:1 for normal text and 3:1 for large text.
- **DevTools Accessibility pane** — In Chrome's Elements panel, shows an element's role and computed name.
== example
A sign-up form is checked in the browser console after building it with native elements.

```html
<html lang="en">
<main>
  <h1>Join the newsletter</h1>
  <form>
    <label for="email">Email</label>
    <input id="email" type="email" autocomplete="email" required>
    <button>Subscribe</button>
  </form>
</main>
```

```bash
> document.querySelector('#email').labels[0].textContent
'Email'
> document.querySelector('form').checkValidity()
false
```

The input has a label, and the empty required field makes the form invalid without any custom script; tabbing reaches the input then the button.
== fail
**1. A Lighthouse audit reports `Buttons do not have an accessible name`.**

An icon-only button contains just an SVG. Add visually hidden text or `aria-label="Close"`, then check the computed name in the Accessibility pane.

**2. A menu cannot be operated with the keyboard.**

It is built from `div` elements with click handlers, which are not focusable and ignore Enter. Use `button` elements and links, which provide this behaviour natively.

**3. Focus disappears when a dialog closes or opens.**

A hand-made overlay does not move or restore focus. Use `<dialog>` with `showModal()`, which makes the rest of the page inert, and confirm focus returns to the control that opened it.
== real
Teams run automated checks in CI and still do a keyboard-only and screen reader pass before releases, because tools catch only part of the problems. Accessibility defects are tracked like any other bug.
== quiz
? What gives a text input its accessible name most reliably?
+ An associated label element
- A placeholder only
- A nearby paragraph
= Placeholders vanish on input and are a weak substitute for a label.
? Which element should trigger an in-page action?
+ button
- div
- span
= It is focusable and responds to Enter and Space.
? Does a passing automated audit prove a page is accessible?
+ No, manual testing is still needed
- Yes
- Only on mobile
= Tools cannot judge whether names and flows make sense.

@@ 2 CSS layout, flex, and grid
== why
A shipped layout has to survive long words, small phones, large monitors and content nobody planned for. Flexbox arranges items along one axis and grid controls rows and columns together. Browser DevTools draw both as overlays, which turns layout debugging from guessing into reading. Choose the method by the shape of the content, then verify it at several different widths and zoom levels.
== concepts
- **Flex container** — Lays children along a main axis; `gap`, `justify-content` and `align-items` control spacing.
- **Grid tracks** — Columns and rows sized with units such as `fr` and functions such as `minmax()`.
- **Viewport meta** — `width=device-width, initial-scale=1` stops phones rendering a shrunken desktop page.
- **Automatic minimum size** — Flex and grid items default to not shrinking below their content.
- **Layout shift** — Content moving after it appears, often from images without reserved space.
== example
A card list adapts its column count without media queries.

```css
.cards {
  display: grid;
  gap: 1rem;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 16rem), 1fr));
}
img { max-width: 100%; height: auto; }
```

```bash
> getComputedStyle(document.querySelector('.cards')).gridTemplateColumns
'328px 328px 328px'
```

At a 1016px wide container the browser fits three 328px tracks around two 16px gaps; in the Elements panel the `grid` badge shows the same lines on the page.
== fail
**1. The page scrolls sideways on a phone.**

One element is wider than the viewport. Run `[...document.querySelectorAll('*')].filter(e => e.getBoundingClientRect().right > innerWidth)` to find it, then replace the fixed width with a maximum.

**2. A long URL stretches a flex item instead of wrapping.**

The item's automatic minimum width equals its content. Set `min-width: 0` on the item and `overflow-wrap: anywhere` on the text.

**3. Content jumps down as images load.**

The browser does not know their size in advance. Put `width` and `height` attributes on each `img`, or set `aspect-ratio`, so space is reserved.
== real
Developers check layouts with the device toolbar, real phones and 200% zoom before merging. Screenshot comparisons in CI catch unintended shifts.
== quiz
? Which tool suits a layout needing aligned rows and columns?
+ Grid
- Floats
- Tables for all page structure
= Grid sizes both dimensions together.
? What lets a flex item shrink below its content width?
+ min-width: 0
- z-index: 1
- position: static
= It overrides the automatic minimum.
? Why set width and height on images?
+ To reserve space and avoid layout shift
- To compress the file
- To add alt text
= The browser derives the aspect ratio before the file arrives.

@@ 3 JavaScript ES6+ fundamentals
== why
Modern JavaScript ships to browsers as ES modules, which declare their dependencies explicitly and load deferred. Promises and `async` functions handle network requests. Knowing how to watch both in the Console, Sources and Network panels is what lets you fix a page that works locally and fails when served. Small differences between your machine and the server, such as paths and headers, are where deployments usually break.

```mermaid
flowchart LR
  h["index.html"] --> m["main.js (module)"] --> a["api.js"] --> f["fetch /api"]
```
== concepts
- **ES module** — A file with `import` and `export`, loaded with `type="module"`.
- **fetch** — Returns a promise that rejects on network failure, not on HTTP error statuses.
- **async and await** — Sequential-looking code over promises; errors are caught with `try`/`catch`.
- **Optional chaining and nullish coalescing** — `?.` and `??` handle missing values without treating 0 or an empty string as missing.
- **Breakpoint** — A pause set in the Sources panel to inspect variables while code runs.
== example
A module loads a list and reports HTTP errors properly.

```javascript
// api.js
export async function getItems() {
  const res = await fetch('/api/items');
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}
// main.js
import { getItems } from './api.js';
getItems()
  .then(items => console.log(items.length, items[0]?.name ?? 'none'))
  .catch(err => console.error(err.message));
```

```bash
$ python3 -m http.server 8000
"GET /api/items HTTP/1.1" 404 -
# browser console
HTTP 404
```

The static server has no API, and the explicit `res.ok` check turns that into a clear message instead of a JSON parse error.
== fail
**1. `Uncaught SyntaxError: Cannot use import statement outside a module`.**

The script tag lacks `type="module"`. Add it, and serve the page over HTTP, because modules do not load from `file://` URLs.

**2. The module request returns 404 only after deployment.**

The import omits the extension or differs in letter case from the file, which a case-insensitive laptop tolerated. Use the exact path, including `.js`, and check the Network panel.

**3. A list renders empty although the data arrives.**

`forEach` with an `async` callback does not wait for the promises. Use `for...of` with `await`, or `Promise.all` over `map`.
== real
Developers debug with breakpoints and the Network panel rather than scattered logging, and source maps let them read original files in production builds.
== quiz
? Does `fetch` reject when the server returns 500?
+ No, check res.ok or res.status
- Yes
- Only for POST
= It rejects only when no response can be obtained.
? What does `count ?? 10` return when count is 0?
+ 0
- 10
- undefined
= Only null and undefined trigger the fallback.
? What is required to use `import` in a browser script?
+ type="module" on the script tag
- A jQuery include
- A .ts extension
= Classic scripts cannot contain import declarations.

@@ 4 TypeScript types and tooling
== why
TypeScript checks your assumptions before code reaches users, such as a misspelled property or a value that may be undefined. Types are erased from the output, so they do not validate data at runtime. In a shipping pipeline, type checking is its own step that can fail the build. It also documents intent, so an editor can warn a colleague before they misuse your function.
== concepts
- **tsc --noEmit** — Type checks the project without writing files.
- **strict** — A group of checks, including strict null checking, set in `tsconfig.json`.
- **Narrowing** — A condition that lets the compiler treat a value as a more specific type.
- **unknown** — A safe type for external data that must be checked before use.
- **Transpiling** — Tools such as Vite strip types quickly without checking them.
== example
A project adds a type check script and finds a bug.

```json
{ "compilerOptions": { "strict": true, "target": "ES2022", "module": "ESNext", "moduleResolution": "bundler", "noEmit": true }, "include": ["src"] }
```

```bash
$ npm install --save-dev typescript
$ cat src/total.ts
const prices: number[] = [5, 9];
const first: number = prices.find(p => p > 10);
$ npx tsc --pretty false
src/total.ts(2,7): error TS2322: Type 'number | undefined' is not assignable to type 'number'.
  Type 'undefined' is not assignable to type 'number'.
```

The compiler points out that `find` may return nothing, a case that would otherwise surface as a blank total in the browser.
== fail
**1. The build succeeds although the editor shows type errors.**

The bundler only removes types. Add `tsc --noEmit` to the build script or CI so errors stop the pipeline.

**2. `Property 'name' does not exist on type 'unknown'`.**

The value from an API or `catch` has not been checked. Validate it with a type guard or a schema library before use, rather than casting with `as`.

**3. `error TS2307: Cannot find module` for a path alias or package.**

The alias exists in the bundler but not in `tsconfig.json`, or the package has no type declarations. Add `paths` to match, install the `@types` package or write a small declaration file.
== real
Teams keep `strict` on and treat `any` as something to justify in review. Response types are often generated from the API schema so frontend and backend stay in step.
== quiz
? Do TypeScript types validate JSON received at runtime?
+ No, they are erased before execution
- Yes, always
- Only with strict enabled
= Runtime checks need real code.
? What does `tsc --noEmit` do?
+ Reports type errors without producing output files
- Deletes compiled files
- Runs the tests
= It is the checking half of the compiler.
? Which type forces a check before use?
+ unknown
- any
- object literal
= any switches checking off instead.

@@ 5 React components and hooks
== why
React describes the interface as components that return markup from their data; hooks add state and effects. Shipping it means producing an optimised production build, which behaves differently from the development server in speed and warnings, and checking re-renders with React Developer Tools. You ship static files, so the server needs nothing special unless you render on it.
== concepts
- **Component** — A function returning JSX; its name starts with a capital letter.
- **useState** — Holds a value whose update schedules a re-render.
- **useEffect** — Synchronises with something outside React and can return a cleanup.
- **key** — A stable identity for list items so React matches them between renders.
- **Profiler** — A React Developer Tools tab showing which components rendered and how long they took.
== example
A search box component is built with Vite for production.

```javascript
import { useState } from 'react';
export function Search({ items }) {
  const [q, setQ] = useState('');
  const found = items.filter(i => i.name.includes(q));
  return (<>
    <label>Search <input value={q} onChange={e => setQ(e.target.value)} /></label>
    <ul>{found.map(i => <li key={i.id}>{i.name}</li>)}</ul>
  </>);
}
```

```bash
$ npm run build
✓ 34 modules transformed.
dist/index.html                  0.46 kB │ gzip:  0.30 kB
dist/assets/index-Bv3k9QaT.js   190.11 kB │ gzip: 60.02 kB
$ npm run preview
  ➜  Local:   http://localhost:4173/
```

Sizes and hashes vary; `preview` serves the built files so you test what will actually be deployed.
== fail
**1. `Too many re-renders` appears as soon as the page loads.**

A state setter runs during render, often from `onClick={setOpen(true)}`. Pass a function, `onClick={() => setOpen(true)}`.

**2. An effect's request runs twice in development.**

Strict Mode mounts, cleans up and mounts again to expose missing cleanup. Return a cleanup that aborts the request with an `AbortController`; production mounts once.

**3. Typed text jumps to the wrong row after sorting a list.**

The list uses the array index as `key`, so component state follows the position. Use an id from the data.
== real
Components are kept small with derived values calculated during render instead of copied into state. Performance work starts from a Profiler recording, not from adding memoisation everywhere.
== quiz
? What should the key of a list item be?
+ A stable id from the data
- Math.random()
- The array index in all cases
= Stable identity lets React reuse the right element.
? Where should a filtered list derived from props be computed?
+ During render
- In an effect that sets state
- In the HTML file
= Extra state can fall out of step.
? Why test with the preview of a production build?
+ Development behaviour and bundle differ from what ships
- The dev server cannot render JSX
- It skips the browser
= Minification and environment settings only apply to the build.

@@ 6 State management patterns
== why
Every piece of state needs one owner. Values used by one component stay local; shared values move up or into context; server data belongs in a cache that can refetch; and filters or page numbers belong in the URL so links and the back button work. Choosing the owner matters more than choosing a library. Duplicated copies of one value are the most common source of screens that disagree with each other.

```mermaid
flowchart TD
  s["a piece of state"] --> u["shareable by link? URL"]
  s --> v["from the server? query cache"]
  s --> l["one component? useState"]
```
== concepts
- **Lifting state** — Moving it to the closest common parent of the components that need it.
- **useReducer** — Keeps related transitions in one function driven by actions.
- **Context** — Passes a value deep into the tree; every consumer re-renders when the value changes.
- **URL state** — Query parameters read and written with `URLSearchParams`.
- **Immutability** — Updates create new objects so React detects the change.
== example
A filter is kept in the address bar so it survives reload and can be shared.

```javascript
const params = new URLSearchParams(location.search);
params.set('status', 'open');
params.set('page', '2');
history.pushState(null, '', `?${params}`);
console.log(location.search);
addEventListener('popstate', () => render(new URLSearchParams(location.search)));
```

```bash
?status=open&page=2
```

`pushState` changes the URL without reloading, and the `popstate` listener (calling your own `render` function) redraws when the user presses Back.
== fail
**1. The screen does not update after `items.push(x); setItems(items)`.**

The array is the same object, so React sees no change. Create a new one with `setItems([...items, x])`.

**2. Typing in one field makes the whole app lag.**

Fast-changing state sits in a context read by many components. Keep it local, split the context or use a store with selectors.

**3. A list shows stale data after saving.**

Server data was copied into local state and never refreshed. Treat the server as the source, using a query library that invalidates after mutations, or refetch after the write succeeds.
== real
Mature apps use a small amount of global client state, a server cache such as TanStack Query and the router for navigational state. Browser storage is read defensively because it may be missing or outdated.
== quiz
? Where should a shareable search filter live?
+ In the URL
- In a module variable
- In a CSS class
= A copied link then reproduces the view.
? What happens to context consumers when the provided value changes?
+ They re-render
- Nothing
- Only the provider re-renders
= Large frequently changing values are therefore costly.
? Why create a new array rather than mutate the old one?
+ React compares references to detect change
- Mutation throws in all browsers
- It reduces bundle size
= The same reference looks unchanged.

@@ 7 Next.js routing and SSR
== why
Next.js maps folders to routes and can produce HTML on the server, so content appears before JavaScript runs. Pages may be generated at build time or rendered per request. The build output tells you which you got, which affects speed, cost and freshness. Decide per page according to how fresh the data must be and whether it is personal to one user.

```mermaid
flowchart LR
  r["request"] --> s["static HTML from cache"]
  r --> d["dynamic render on server"] --> h["hydrate in browser"]
```
== concepts
- **App Router** — `app/blog/[slug]/page.tsx` defines the route `/blog/:slug`.
- **Server Component** — The default; runs only on the server and can read data directly.
- **Client Component** — Marked with `'use client'` when it needs state, effects or event handlers.
- **Hydration** — React attaches behaviour to server-rendered HTML.
- **NEXT_PUBLIC_** — The prefix that inlines an environment variable into browser code.
== example
A dynamic post page is added and the production build is inspected.

```tsx
// app/blog/[slug]/page.tsx
export default async function Page({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const res = await fetch(`https://example.com/api/posts/${slug}`, { cache: 'no-store' });
  const post = await res.json();
  return <article><h1>{post.title}</h1></article>;
}
```

```bash
$ npx next build
Route (app)
┌ ○ /
└ ƒ /blog/[slug]

○  (Static)   prerendered as static content
ƒ  (Dynamic)  server-rendered on demand
```

The home page was generated once, while the post route renders on each request because of `no-store`.
== fail
**1. `Hydration failed because the server rendered HTML didn't match the client`.**

Render output depends on something that differs, such as `Date.now()`, `window` or local storage. Render the same content first and read browser-only values in an effect.

**2. A build error says a component needs `useState` and only works in a Client Component.**

A hook is used in a Server Component. Add `'use client'` to the smallest interactive component rather than the whole page.

**3. A secret or undefined value shows up in the browser.**

Variables without `NEXT_PUBLIC_` are undefined in client code, and those with it are visible to everyone. Keep secrets in server code and only expose public settings.
== real
Marketing and documentation pages are prerendered or revalidated periodically, while account pages render per request. Teams read the build route table in review to catch a page that became dynamic by accident.
== quiz
? Which file defines the route /pricing in the App Router?
+ app/pricing/page.tsx
- app/pricing.css
- public/pricing.tsx
= A folder with a page file creates the segment.
? When is 'use client' needed?
+ When the component uses state, effects or event handlers
- For every component
- Only for images
= Server Components cannot be interactive.
? Is a NEXT_PUBLIC_ variable secret?
+ No, it is included in the browser bundle
- Yes
- Only in production
= Anyone can read it in the delivered JavaScript.

@@ 8 Testing and performance
== why
Tests show the page still does what users need after a change; performance measurement shows it does so quickly. Unit and component tests are fast, browser tests cover real journeys, and Core Web Vitals describe loading, responsiveness and visual stability as users feel them. Measure the production build, because development servers are slower and unrepresentative of what visitors receive.
== concepts
- **Component test** — Renders a component and queries it by role and name.
- **End-to-end test** — Drives a real browser, for example with Playwright.
- **LCP** — Largest Contentful Paint; good is 2.5 seconds or less.
- **INP** — Interaction to Next Paint; good is 200 milliseconds or less.
- **CLS** — Cumulative Layout Shift; good is 0.1 or less.
== example
A browser test covers subscription and Lighthouse measures the built page.

```javascript
import { test, expect } from '@playwright/test';
test('user can subscribe', async ({ page }) => {
  await page.goto('http://localhost:4173/');
  await page.getByLabel('Email').fill('a@example.com');
  await page.getByRole('button', { name: 'Subscribe' }).click();
  await expect(page.getByRole('status')).toHaveText('Thanks');
});
```

```bash
$ npx playwright test
  1 passed (2.1s)
$ npx lighthouse http://localhost:4173/ --only-categories=performance --view
```

The test uses what a user sees, and the opened report lists LCP and CLS with suggestions; lab runs cannot measure INP from real interactions.
== fail
**1. A browser test passes locally and fails now and then in CI.**

It relies on fixed sleeps or shared data. Use web-first assertions that wait for a condition, isolate test data and open the Playwright trace from the failed run.

**2. LCP is several seconds although the server is fast.**

The hero image is large, lazy-loaded or discovered late. Serve a correctly sized modern format, remove `loading="lazy"` from it and set `fetchpriority="high"`.

**3. Clicks feel delayed.**

Long tasks block the main thread. Record in the Performance panel, find tasks over 50 ms, then split the work, defer it or move it to a web worker.
== real
CI runs tests on each pull request with a bundle size or Lighthouse budget. Field data from real visitors is checked because a developer laptop hides slow devices and networks.
== quiz
? Which metric measures visual stability?
+ CLS
- LCP
- TTFB
= It scores unexpected movement of content.
? Why query elements by role and label in tests?
+ It matches how users find them and survives markup refactors
- It is the only method browsers allow
- It disables animations
= Class names change more often than meaning.
? What is wrong with fixed sleeps in browser tests?
+ They are either too short sometimes or wastefully long
- They are a syntax error
- They skip assertions
= Waiting for a condition adapts to actual timing.

@@ 9 Security (XSS, CSP, auth)
== why
Everything sent to the browser can be read and changed by its user, and any injected script runs with the page's privileges. Cross-site scripting is prevented by treating data as text, limited by a Content Security Policy, and its damage reduced by keeping session tokens out of reach of JavaScript. Assume every input is hostile, including data already stored in your own database.

```mermaid
flowchart LR
  u["attacker input"] --> t["rendered as text: harmless"]
  u --> h["rendered as HTML: script runs"]
```
== concepts
- **Cross-site scripting** — Untrusted data executed as code in another user's page.
- **Content Security Policy** — A response header restricting where scripts and other resources may come from.
- **HttpOnly, Secure, SameSite** — Cookie attributes that block script access, require HTTPS and limit cross-site sending.
- **CSRF** — A forged request that rides on the browser's stored cookies.
- **Server authorisation** — Hiding a button is not access control; the server must check every request.
== example
The response headers of a deployed site are checked, and safe text insertion is compared with HTML insertion.

```bash
$ curl -sI https://app.example.com/ | grep -iE 'content-security|set-cookie'
content-security-policy: default-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'
set-cookie: session=8c1f; Path=/; HttpOnly; Secure; SameSite=Lax
# browser console
> box.textContent = '<img src=x onerror=alert(1)>'
> box.children.length
0
```

The policy allows only same-origin scripts, the cookie is hidden from JavaScript and `textContent` created no element from the hostile string.
== fail
**1. A comment containing markup executes in other visitors' browsers.**

It was inserted with `innerHTML` or `dangerouslySetInnerHTML`. Render it as text, or if rich text is required sanitise it with a maintained library such as DOMPurify.

**2. After adding a CSP the console reports `Executing inline script violates the following Content Security Policy directive`.**

The page relies on inline scripts the policy forbids (older Chrome versions word the message `Refused to execute inline script`). Move them to files or add a per-response nonce; do not fall back to `'unsafe-inline'`. Trial changes with `Content-Security-Policy-Report-Only`.

**3. Stolen session tokens follow a script injection.**

Tokens were kept in `localStorage`, which any script on the page can read. Keep the session in an `HttpOnly` cookie, protect state-changing requests against CSRF and expire sessions server side.
== real
Teams set security headers at the server or CDN, review every raw HTML use and audit dependencies with `npm audit`. Authentication is usually delegated to a proven identity provider.
== quiz
? Which property inserts a string without parsing it as HTML?
+ textContent
- innerHTML
- outerHTML
= The string becomes a text node.
? What does HttpOnly prevent?
+ JavaScript reading the cookie
- The cookie being sent over the network
- All cross-site scripting
= Injected script can still act in the page but cannot copy the token.
? Where must permissions be enforced?
+ On the server
- Only in the React component
- In CSS
= Client code can be modified by the user.

@@ 10 Enterprise design systems
== why
A design system gives many teams the same tokens, components and accessibility behaviour, delivered as versioned packages. It only helps if changes are documented and predictable. Without versioning, one colour tweak or renamed prop can break several products at once. It is a product with users, and those users are your colleagues, so support and migration notes matter.

```mermaid
flowchart LR
  t["tokens"] --> c["components"] --> p["package @acme/ui"] --> a["product apps"]
```
== concepts
- **Design token** — A named value such as `--color-action` used instead of a literal colour.
- **Semantic naming** — Tokens describe purpose, so themes can change values without changing components.
- **Peer dependency** — The host app supplies React, avoiding two copies in one bundle.
- **Semantic versioning** — Major versions break, minor add features, patch fix bugs.
- **Component catalogue** — A tool such as Storybook showing each component and state.
== example
A button uses tokens with a dark theme, and the package is inspected before publishing.

```css
:root { --color-action: #0b5fff; --color-on-action: #fff; }
[data-theme="dark"] { --color-action: #8ab4ff; --color-on-action: #000; }
.ds-button { background: var(--color-action); color: var(--color-on-action); }
```

```bash
$ npm version minor
v2.4.0
$ npm pack --dry-run
npm notice name: @acme/ui
npm notice version: 2.4.0
npm notice total files: 14
```

The dry run lists exactly what would be published; output is trimmed to the summary lines, and source tests or secrets should not appear among the files.
== fail
**1. An app crashes with `Invalid hook call` after installing the library.**

React was bundled or installed twice. Declare it in `peerDependencies`, mark it external in the library build and check with `npm ls react`.

**2. Components appear unstyled in a consuming app.**

The CSS was not imported, not listed in the package's `files` or removed by tree shaking. Export the stylesheet and list CSS in `sideEffects`.

**3. A minor update breaks several screens.**

A prop was removed or renamed without a major version. Deprecate first with a warning, ship the removal in a major release and publish migration notes.
== real
A small team maintains the system and takes contributions from product teams, with visual and accessibility checks on each change. Adoption is tracked so old versions can be retired.
== quiz
? Why should components reference tokens instead of hex values?
+ Themes and brand changes then happen in one place
- Browsers render variables faster
- Hex values are invalid in React
= Components stay unchanged when values change.
? Which release type may remove a prop?
+ Major
- Patch
- Minor
= Removal breaks consumers.
? Why is React a peer dependency of a UI library?
+ So the application provides a single copy
- So React is never needed
- To hide it from users
= Two copies break hooks and add weight.
