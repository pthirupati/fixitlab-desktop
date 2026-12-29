reading: The Next.js documentation at nextjs.org/docs and the React documentation at react.dev.

@@ 1 App Router and pages
== why
React draws components but says nothing about URLs, server rendering or how code reaches the browser. Next.js answers those questions. Its App Router turns a folder tree into the site's routes: you create a file in the right place and a page exists, already rendered on the server, with shared layouts around it. This course follows an online course catalogue and describes Next.js 16; older releases differ in places that matter.

== inside
Inside the `app` directory every folder is a segment of the URL. A folder becomes reachable only when it contains `page.tsx` (or `route.ts` for a non-HTML endpoint), so components and helpers can sit beside pages without being exposed.

For a request, Next.js finds the matching segments and nests their special files. The root layout wraps everything and must render `html` and `body`. Each deeper layout wraps its children and stays mounted while you navigate between them, keeping its state.

| File | Role |
|---|---|
| `page.tsx` | The content unique to a route |
| `layout.tsx` | Shared frame that persists across navigation |
| `loading.tsx` | Fallback shown while the segment streams |
| `error.tsx` | Boundary for errors below; must be a Client Component |
| `not-found.tsx` | Shown when `notFound()` is called |

Folder names carry meaning. `[slug]` captures one segment, `[...path]` captures one or more, `[[...path]]` also matches none, `(marketing)` groups routes without appearing in the URL, and `_components` is never routed.

> **Note:** In Next.js 16 `params` and `searchParams` are promises. You must `await` them (or unwrap them with React's `use`); synchronous access has been removed.

== diagram
type: layers
title: How files nest around a page
- Root layout: html, body and site navigation
- Segment layout: a frame for one section
- Error boundary: catches failures below it
- Suspense boundary: shows the loading file while waiting
- Page: the content for the exact URL

== examples
### A dynamic course page
This needs a Next.js 16 project, so it has no output block. The file is `app/courses/[slug]/page.tsx`.
```tsx
import { notFound } from 'next/navigation';
import { findCourse } from '@/lib/courses';

export default async function CoursePage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const course = await findCourse(slug);
  if (!course) notFound();
  return <h1>{course.title}</h1>;
}
```

### How folders become URL patterns
This imitates the naming rules so you can see them act. It is not Next's own router.
```js
function toRoute(file) {
  const parts = file.split('/').slice(1);
  const last = parts.pop();
  if (last !== 'page.tsx' && last !== 'route.ts') return null;
  if (parts.some((p) => p.startsWith('_'))) return null;
  const visible = parts.filter((p) => !/^\(.*\)$/.test(p));
  return '/' + visible.join('/');
}

for (const file of [
  'app/page.tsx',
  'app/(marketing)/pricing/page.tsx',
  'app/courses/[slug]/page.tsx',
  'app/courses/_components/page.tsx',
  'app/courses/card.tsx',
]) {
  console.log(file, '->', toRoute(file));
}
```
```output
app/page.tsx -> /
app/(marketing)/pricing/page.tsx -> /pricing
app/courses/[slug]/page.tsx -> /courses/[slug]
app/courses/_components/page.tsx -> null
app/courses/card.tsx -> null
```

### Nesting layouts around a page
Layouts are ordinary components that receive `children`. React renders the nest to HTML here without Next.
```jsx
import { renderToStaticMarkup } from 'react-dom/server';

const RootLayout = ({ children }) => <body><nav>Catalogue</nav>{children}</body>;
const CoursesLayout = ({ children }) => <section><aside>Filters</aside>{children}</section>;
const Page = () => <h1>All courses</h1>;

console.log(renderToStaticMarkup(
  <RootLayout><CoursesLayout><Page /></CoursesLayout></RootLayout>
));
```
```output
<body><nav>Catalogue</nav><section><aside>Filters</aside><h1>All courses</h1></section></body>
```

== fail
**1. A new folder gives a 404**
Cause: It has no `page.tsx`, or the file is named something else such as `Page.tsx` or `index.tsx`.
Fix: Use the exact filename `page.tsx` with a default export.

**2. `params.slug` is `undefined`, with a warning that params is a Promise**
Cause: Code written for an older version reads the property synchronously.
Fix: Make the component `async` and `await params`.

**3. `NextRouter was not mounted`**
Cause: An App Router component imports `useRouter` from `next/router`.
Fix: Import it from `next/navigation`.

**4. A build error about a conflicting route and page**
Cause: `route.ts` and `page.tsx` exist in the same segment, or two route groups resolve to one URL.
Fix: Move the handler under a different path such as `app/api/`, or rename one group's segment.

== practice
Build a catalogue with a home page, `/courses`, `/courses/[slug]` and a layout shared by the last two. Put a text input in that layout. It works when typed text survives moving between courses, and an unknown slug shows your `not-found` page.

== real
Large sites group by product area with route groups, each having its own layout, and keep domain code outside `app` so that routing files stay small. `loading` and `error` files are placed where a failure should be contained, so that a broken recommendations panel does not take down the whole page.

== quiz
? Which file makes a folder reachable as a page?
+ page.tsx
- layout.tsx
- index.tsx
- loading.tsx
= The other files only decorate segments that have a page below.

? What happens to a shared layout when navigating between two of its pages?
+ It stays mounted and keeps its state
- It is recreated from nothing
- The browser reloads the document
- It is removed from the page
= Only the changing segment is replaced.

? What URL does `app/(shop)/cart/page.tsx` serve?
+ /cart
- /shop/cart
- /(shop)/cart
- /cart/page
= Parentheses group files without adding a segment.

? In Next.js 16, how do you read a dynamic parameter in a server page?
+ Await the params promise
- Read params.slug directly
- Use process.env
- Parse window.location
= The synchronous form was removed.

? Why must an error.tsx file be a Client Component?
+ Error boundaries rely on client side React behaviour such as resetting
- Errors only happen in browsers
- Server files cannot export functions
- It needs access to the database
= It catches errors and offers a retry in the browser.

@@ 2 Server vs client components
== why
Sending a whole page's JavaScript to the browser is wasteful when most of it only displays text. Server Components run on the server and send their result, not their code. Client Components are the familiar kind with state, effects and event handlers. Deciding which is which controls both how much the visitor downloads and which code may safely touch secrets.

== inside
In the App Router every component is a Server Component unless it is imported into a module that begins with `"use client"`. That directive marks a boundary: that file and everything it imports join the browser bundle.

On the server, React renders the tree into a compact description called the RSC payload. Server Components appear in it as their rendered output; Client Components appear as references to their code plus the props they were given. For the first load Next.js also produces HTML from it. In the browser React then hydrates the client parts, attaching event handlers to existing markup. Note that Client Components are rendered on the server too, for that initial HTML.

| Capability | Server Component | Client Component |
|---|---|---|
| `await` data directly | Yes | No |
| `useState`, `useEffect` | No | Yes |
| Event handlers | No | Yes |
| Read secrets | Yes | No |
| Adds to browser bundle | No | Yes |

Props crossing the boundary must be serialisable. Plain functions cannot cross, with the exception of Server Functions marked `"use server"`. A Client Component cannot import a Server Component, but it can receive one as `children`.

> **Note:** Add `import 'server-only'` to a module holding secrets, and an accidental client import fails at build time.

== diagram
type: flow
title: From component tree to interactive page
- Server render: Server Components run and fetch data
- Payload: their output and client references are serialised
- HTML: the first response is produced for fast display
- Download: the browser fetches JavaScript for client parts only
- Hydrate: React attaches behaviour to the existing markup

== examples
### Keeping the client part small
This needs a Next.js project, so it has no output block. Only the button is a Client Component; the course list stays on the server.
```tsx
// app/courses/save-button.tsx
'use client';
import { useState } from 'react';

export function SaveButton() {
  const [saved, setSaved] = useState(false);
  return <button onClick={() => setSaved(!saved)}>{saved ? 'Saved' : 'Save'}</button>;
}

// app/courses/page.tsx (a separate file, no directive)
import { SaveButton } from './save-button';
import { listCourses } from '@/lib/courses';

export default async function Page() {
  const courses = await listCourses();
  return courses.map((c) => (
    <article key={c.id}>
      <h2>{c.title}</h2>
      <SaveButton />
    </article>
  ));
}
```

### Server HTML has no behaviour
Rendering on the server produces markup; the click handler is not part of it, which is why hydration is needed.
```jsx
import { renderToString } from 'react-dom/server';

function Save() {
  return <button onClick={() => console.log('saved')}>Save</button>;
}

console.log(renderToString(<Save />));
```
```output
<button>Save</button>
```

### What can cross the boundary
JSON is a stricter cousin of the real serialiser (which also handles dates, maps and promises), but it shows the main trap: functions vanish.
```js
const props = {
  title: 'Networking',
  tags: ['tcp', 'http'],
  format: (n) => `${n} hours`,
};

console.log(JSON.stringify(props));
const functions = Object.entries(props)
  .filter(([, value]) => typeof value === 'function')
  .map(([key]) => key);
console.log('cannot send:', functions.join());
```
```output
{"title":"Networking","tags":["tcp","http"]}
cannot send: format
```

== fail
**1. `Functions cannot be passed directly to Client Components unless you explicitly expose it by marking it with "use server"`**
Cause: A Server Component passed a callback as a prop.
Fix: Define the handler inside the Client Component, or pass a Server Function.

**2. An error saying a component needs `useState` but no parent is marked with `"use client"`**
Cause: A hook is used in a Server Component.
Fix: Move the interactive part into its own file that starts with `"use client"`.

**3. `Module not found: Can't resolve 'fs'`**
Cause: A module using Node APIs was imported, perhaps indirectly, by client code.
Fix: Follow the import chain to the boundary and keep server code out of it.

**4. `Hydration failed because the server rendered HTML didn't match the client`**
Cause: The output depends on something that differs, such as `Date.now()`, `window` or invalid HTML nesting.
Fix: Render the same first output on both sides and read browser-only values in an effect.

== practice
Take a page that has `"use client"` at the top and push the directive down to the smallest interactive pieces. Compare the JavaScript requested in the browser network panel before and after. It is done when data fetching happens on the server and only the widgets are client files.

== real
Teams place the boundary at leaves: a filter control, a menu, a chart. Context providers are wrapped in a small client file that accepts `children`, so the pages inside remain server rendered. Data access modules are marked server-only, and reviews treat a new `"use client"` high in the tree as something to question.

== quiz
? What does `"use client"` do to the files imported by that module?
+ Includes them in the client bundle
- Runs them only on the server
- Deletes them from the build
- Turns them into API routes
= The directive marks an entry point into browser code.

? Are Client Components rendered on the server for the first load?
+ Yes, to produce the initial HTML
- No, never
- Only in development
- Only if they have no state
= They then hydrate in the browser.

? How can a Server Component appear inside a Client Component?
+ By being passed to it as children from a server parent
- By importing it from the client file
- By adding use server to it
- It is impossible
= The server renders it first and the client receives the result.

? Which prop can a Server Component pass to a Client Component?
+ An array of strings
- An arbitrary arrow function
- A database connection
- A class instance with methods
= Props must be serialisable.

? Where can a secret API key be read safely?
+ In a Server Component or server-only module
- In a Client Component effect
- In any file under app
- In browser localStorage
= Client code is visible to every visitor.

@@ 3 Data fetching and caching
== why
The catalogue's course list changes a few times a day but is read thousands of times an hour. Rebuilding it for each visitor wastes database work and slows the page; never rebuilding it shows stale prices. Caching stores a result and reuses it, and the difficult part is saying how long it may be reused and what should throw it away. Next.js defaults here changed between releases, so always check the version you run.

== inside
In the App Router you fetch where you render: an `async` Server Component simply awaits. In Next.js 15 and later `fetch` results are not cached by default, a reversal of version 14.

Next.js 16 adds an explicit model, enabled with `cacheComponents: true` in the config (with it, `partialPrefetching` is also recommended). Putting `'use cache'` in a function or component caches its output. Arguments and captured values form the cache key. `cacheLife` sets the duration and `cacheTag` names the entry. Anything uncached that depends on the request must sit inside `<Suspense>`; the rest is prerendered into a static shell and the dynamic parts stream in.

| Call | Where | Effect |
|---|---|---|
| `cacheLife('hours')` | Inside `use cache` | Time based freshness |
| `cacheTag('courses')` | Inside `use cache` | Label for invalidation |
| `revalidateTag('courses', 'max')` | Server Action or Route Handler | Serve stale while refreshing |
| `updateTag('courses')` | Server Action only | Expire now, so the writer sees the change |
| `revalidatePath('/courses')` | Server Action or Route Handler | Invalidate by path |

> **Note:** By default the runtime cache is in memory in one instance. On serverless platforms it may not survive between requests; `'use cache: remote'` uses a shared handler.

== diagram
type: flow
title: Life of a cached entry
- Lookup: key from the function and its arguments
- Miss: run the function and store the result with its tags
- Fresh: serve the stored value
- Stale: serve the old value while refreshing in the background
- Invalidated: a tag or path call marks it
- Expired: the next request waits for a new value

== examples
### Cached list and a mutation
This needs Next.js 16 with `cacheComponents` enabled, so there is no output block.
```tsx
// lib/courses.ts
import { cacheLife, cacheTag } from 'next/cache';

export async function listCourses() {
  'use cache';
  cacheLife('hours');
  cacheTag('courses');
  return db.course.findMany();
}

// app/admin/actions.ts
'use server';
import { updateTag } from 'next/cache';

export async function renameCourse(id: string, title: string) {
  await requireAdmin();
  await db.course.update({ where: { id }, data: { title } });
  updateTag('courses');
}
```

### A tag cache in plain JavaScript
The mechanism in miniature: results are stored by key and can be dropped by tag.
```js
const store = new Map();
let runs = 0;

async function cached(key, tags, fn) {
  if (!store.has(key)) store.set(key, { value: await fn(), tags });
  return store.get(key).value;
}
const invalidate = (tag) => {
  for (const [key, entry] of store) if (entry.tags.includes(tag)) store.delete(key);
};

const load = () => cached('courses', ['courses'], async () => `list v${++runs}`);

(async () => {
  console.log(await load());
  console.log(await load());
  invalidate('courses');
  console.log(await load());
})();
```
```output
list v1
list v1
list v2
```

### Stale while revalidate
The reader who finds a stale entry is not made to wait. The clock is controlled by hand.
```js
let now = 0, version = 0, entry = null;
const load = async () => `v${++version}`;
const refresh = async () => { entry = { value: await load(), at: now }; };

async function read(maxAge) {
  if (!entry) await refresh();
  else if (now - entry.at >= maxAge) {
    const stale = entry.value;
    refresh();
    return `${stale} (stale)`;
  }
  return entry.value;
}

(async () => {
  console.log(await read(60));
  now = 30;
  console.log(await read(60));
  now = 90;
  console.log(await read(60));
  console.log(await read(60));
})();
```
```output
v1
v1
v1 (stale)
v2
```

== fail
**1. A "blocking route" message in development with Cache Components**
Cause: Uncached data or a request API such as `cookies()` is read outside a `<Suspense>` boundary.
Fix: Wrap that component in `<Suspense>`, or cache the data with `'use cache'` if it can be shared.

**2. A saved change does not appear**
Cause: The page serves a cached entry that nothing invalidated.
Fix: Tag the read and call `updateTag` in the Server Action that writes.

**3. One user sees data belonging to another**
Cause: A cached function reads user data through a closure or global that is not part of its key.
Fix: Pass the user id as an argument, and do not cache what must never be shared.

**4. A TypeScript error on `revalidateTag('courses')`**
Cause: Next.js 16 requires a second argument giving a cache life profile.
Fix: Use `revalidateTag('courses', 'max')`, or `updateTag` inside a Server Action.

== practice
Cache the course list for hours with a tag, show the time it was generated, and add an admin form that renames a course. Run a production build, since development behaves differently. It works when reloads keep the same timestamp and saving the form changes both title and timestamp.

== real
Teams write a short table for each kind of data: how stale it may be and which event invalidates it. Product text is cached with tags fired by the content system; prices get shorter lives; basket contents are not cached. A CDN in front adds another layer that must agree with these rules.

== quiz
? In Next.js 15 and later, is a plain `fetch` in a Server Component cached by default?
+ No
- Yes, forever
- Yes, for one hour
- Only for POST requests
= Version 14 cached by default; that changed.

? What becomes part of a `use cache` entry's key?
+ The function's arguments and captured values
- The visitor's IP address automatically
- The time of day
- The name of the CSS file
= Different inputs create separate entries.

? After a user edits their own item, which call shows the change at once?
+ updateTag in the Server Action
- revalidateTag with max
- A longer cacheLife
- Restarting the browser
= revalidateTag may serve the stale value once.

? What does stale-while-revalidate trade?
+ A briefly old answer for a fast one
- Accuracy for security
- Memory for bandwidth only
- Speed for guaranteed freshness
= Refreshing happens behind the response.

? Why place cookie reading inside Suspense under Cache Components?
+ The rest of the page can be prerendered while that part streams
- Cookies cannot be read otherwise in React
- It caches the cookie
- It encrypts the value
= The boundary separates static from per-request content.

@@ 4 API routes and middleware
== why
Not every request wants a page. A payment provider posts a webhook, a mobile app asks for JSON, and some requests should be redirected before any page is considered. Route Handlers serve the first kind. The proxy file, called middleware before Next.js 16, serves the second. Knowing which to use, and what neither should do, avoids a common source of security holes.

== inside
A `route.ts` file exports functions named for HTTP methods: `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `HEAD`, `OPTIONS`. Each receives a standard `Request` and returns a standard `Response`. A method you do not export gets 405.

A single `proxy.ts` at the project root (or in `src`) runs before routes are rendered. It can redirect, rewrite, change headers or answer directly. A `config.matcher` limits which paths it sees; without one it runs on every request, static files included.

| Need | Use |
|---|---|
| JSON for external clients | Route Handler |
| Webhook from another service | Route Handler |
| Form submission from your own UI | Server Function (`"use server"`) |
| Redirect by cookie or locale | Proxy |
| Data for a Server Component | Call the function directly |

The order is: `headers` and `redirects` from the config, then proxy, then rewrites and the file system routes. In version 16 proxy runs on the Node.js runtime and this cannot be configured.

> **Note:** A Server Function is a POST to the page that uses it. A matcher that skips that path skips the function too, so always check permission inside the function.

== diagram
type: flow
title: A request passing through Next.js 16
- Config: header and redirect rules apply
- Proxy: may redirect, rewrite or respond
- Route match: a file system route is selected
- Handler or page: your code runs
- Response: headers and body go back

== examples
### A Route Handler
Running this handler requires a Next.js project and a data module, so no output is shown. The file is `app/api/courses/route.ts`.
```ts
import { z } from 'zod';
import { createCourse, listCourses } from '@/lib/courses';
import { getUser } from '@/lib/session';

export async function GET() {
  return Response.json(await listCourses());
}

export async function POST(request: Request) {
  const user = await getUser();
  if (user?.role !== 'admin') return new Response(null, { status: 403 });
  const body = z.object({ title: z.string().min(1) }).safeParse(await request.json().catch(() => null));
  if (!body.success) return Response.json({ error: 'title required' }, { status: 400 });
  return Response.json(await createCourse(body.data), { status: 201 });
}
```

### Handlers are functions on web standards
Because they take a `Request` and return a `Response`, the logic can be exercised with plain Node.
```js
const route = {
  async POST(request) {
    const body = await request.json().catch(() => null);
    if (!body?.title) return Response.json({ error: 'title required' }, { status: 400 });
    return Response.json({ title: body.title }, { status: 201 });
  },
};

async function handle(method, body) {
  if (!route[method]) return console.log(method, 405);
  const res = await route[method](new Request('http://x/api/courses', { method, body }));
  console.log(method, res.status, await res.text());
}

(async () => {
  await handle('POST', '{"title":"DNS"}');
  await handle('POST', 'oops');
  await handle('DELETE');
})();
```
```output
POST 201 {"title":"DNS"}
POST 400 {"error":"title required"}
DELETE 405
```

### The decision a proxy makes
The logic is shown in plain JavaScript. In a project it lives in `proxy.ts` with `NextResponse.redirect` and a matcher of `['/account/:path*']`.
```js
const matches = (path) => path === '/account' || path.startsWith('/account/');

function proxy({ path, cookies }) {
  if (!matches(path)) return 'pass (not matched)';
  if (!cookies.session) return `redirect /login?next=${encodeURIComponent(path)}`;
  return 'pass';
}

console.log(proxy({ path: '/courses', cookies: {} }));
console.log(proxy({ path: '/account/orders', cookies: {} }));
console.log(proxy({ path: '/account', cookies: { session: 'x' } }));
console.log(proxy({ path: '/accounting', cookies: {} }));
```
```output
pass (not matched)
redirect /login?next=%2Faccount%2Forders
pass
pass (not matched)
```

== fail
**1. The page loses its styles after adding a proxy**
Cause: With no matcher the proxy also redirects requests for CSS and JavaScript files.
Fix: Set a matcher that targets your pages or excludes `_next/static`, `_next/image` and public files.

**2. A redirect loop, reported by the browser as `ERR_TOO_MANY_REDIRECTS`**
Cause: The proxy also matches the login page it redirects to.
Fix: Exclude the destination from the rule.

**3. A `middleware.ts` deprecation warning after upgrading**
Cause: Version 16 renamed the convention.
Fix: Rename the file to `proxy.ts` and the function to `proxy`. If you depend on the edge runtime, note that proxy does not support it and keep the old file for now.

**4. A Server Component's fetch to its own `/api` route fails during build**
Cause: No server is listening while pages are prerendered.
Fix: Call the underlying function directly instead of going through HTTP.

== practice
Add `GET` and `POST` handlers for courses and a proxy that redirects signed-out visitors from `/account`. Test with `curl`, including a POST without a session. It passes when the handler itself refuses that POST even after you delete the proxy.

== real
Webhook handlers verify a signature over the raw text from `request.text()` before parsing, and record event ids to ignore repeats. Proxy stays thin: redirects, locale selection and quick cookie checks. Real authorisation lives next to the data.

== quiz
? What is proxy.ts in Next.js 16?
+ The renamed middleware file that runs before routes
- A database connection pool
- A client side router
- A CSS preprocessor
= The behaviour is largely the same with a new name.

? What status results from calling a method a route file does not export?
+ 405
- 404
- 200
- 500
= The path exists but not that method.

? Why is a proxy check alone not enough for authorisation?
+ Matchers can miss paths, including Server Function calls
- Proxy cannot read cookies
- Proxy runs after the page
- Redirects are ignored by browsers
= Verify where the data is accessed.

? How should a Server Component get data your own API also exposes?
+ Call the shared function directly
- Fetch its own route over HTTP
- Read it from window
- Use a redirect
= It avoids a pointless network hop that fails at build.

? What does a matcher do?
+ Limits which paths the proxy runs on
- Validates request bodies
- Selects the database
- Names the layout
= It is analysed at build time, so it must be constant.

@@ 5 Authentication patterns
== why
The catalogue has visitors, students and administrators. The application must remember who someone is between requests and refuse what they may not do. In a framework where code runs in several places (proxy, pages, Server Functions, Route Handlers), the risk is checking in one and forgetting another.

== inside
After a login the server sets an `HttpOnly` cookie. It can carry a signed or encrypted token that describes the session, or an opaque id looked up in a database. Cookies are read with `await cookies()`. They can only be written where a response is still open: a Server Action or a Route Handler, not during page rendering.

The recommended shape is a data access layer: a few server-only functions that read the session, check permission and return only the fields the caller may see. Every page, action and handler goes through them. React's `cache` function lets several components in one request share a single session lookup.

| Place | Good for | Not sufficient for |
|---|---|---|
| Proxy | Fast redirect of signed-out visitors | Final authorisation |
| Layout | Showing navigation by role | Protecting pages (it does not rerender on every navigation) |
| Page | Gating that screen | Protecting its Server Functions |
| Data layer | Deciding access to records | Nothing: this is the real check |

A Server Function is a public endpoint. Anyone can send its POST request with any arguments.

> **Note:** Most projects should use a maintained authentication library. The code below explains what such a library does with cookies.

== diagram
type: flow
title: One protected action
- Cookie: the browser sends the session
- Verify: signature and expiry are checked
- Identify: the user and role are determined
- Authorise: the data layer checks this record
- Act: the change is made
- Return: only permitted fields go to the client

== examples
### Signing a session value
A value the server signed can be trusted when it returns; a changed one is rejected.
```js
const { createHmac, timingSafeEqual } = require('node:crypto');
const secret = 'demo-only-secret';
const mac = (data) => createHmac('sha256', secret).update(data).digest('base64url');

const seal = (session) => {
  const data = Buffer.from(JSON.stringify(session)).toString('base64url');
  return `${data}.${mac(data)}`;
};
function open(cookie, now) {
  const [data, sig = ''] = cookie.split('.');
  const good = Buffer.from(mac(data));
  if (sig.length !== good.length || !timingSafeEqual(Buffer.from(sig), good)) return null;
  const session = JSON.parse(Buffer.from(data, 'base64url'));
  return session.expires > now ? session : null;
}

const cookie = seal({ user: 'ravi', role: 'student', expires: 100 });
console.log(open(cookie, 50)?.user);
console.log(open('x' + cookie, 50));
console.log(open(cookie, 100));
```
```output
ravi
null
null
```

### One place that decides
The check receives the record, so ownership is part of the answer.
```js
const orders = [{ id: 'o1', owner: 'ravi', total: 40, cardFingerprint: 'fp_9' }];

function getOrder(session, id) {
  if (!session) return { status: 401 };
  const order = orders.find((o) => o.id === id);
  if (!order || (order.owner !== session.user && session.role !== 'admin')) return { status: 404 };
  return { status: 200, data: { id: order.id, total: order.total } };
}

for (const session of [null, { user: 'mei' }, { user: 'ravi' }, { user: 'sam', role: 'admin' }]) {
  console.log(JSON.stringify(getOrder(session, 'o1')));
}
```
```output
{"status":401}
{"status":404}
{"status":200,"data":{"id":"o1","total":40}}
{"status":200,"data":{"id":"o1","total":40}}
```

### The same idea in Next.js
This needs a Next.js project, so there is no output block.
```ts
import 'server-only';
import { cache } from 'react';
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';

export const verifySession = cache(async () => {
  const token = (await cookies()).get('session')?.value;
  const session = token ? await decrypt(token) : null;
  if (!session) redirect('/login');
  return session;
});

export async function cancelEnrolment(courseId: string) {
  'use server';
  const session = await verifySession();
  await db.enrolment.deleteMany({ where: { courseId, userId: session.userId } });
}
```

== fail
**1. `Cookies can only be modified in a Server Action or Route Handler`**
Cause: Code tried to set or delete a cookie while rendering a page.
Fix: Do it in the action or handler that performs the login or logout.

**2. `redirect()` seems to be ignored inside `try`**
Cause: `redirect` works by throwing, and the `catch` swallowed it.
Fix: Call it outside the `try` block, or rethrow.

**3. A normal user can run an admin action**
Cause: The button was hidden but the Server Function did not check the role.
Fix: Verify inside the function, every time.

**4. Password hashes appear in the page source**
Cause: A whole database record was passed to a Client Component.
Fix: Return a small object with only the needed fields from the data layer.

== practice
Implement login, logout and an orders page using a data layer. Then call the cancel action while signed in as another user, for example by replaying the request with their cookie changed. It passes when the data layer refuses and nothing in the response contains internal fields.

== real
Sessions are short and renewable, with server-side records where instant revocation matters. Login and password reset are rate limited. Audit logs record who changed what. Teams review every exported Server Function as they would a public API route.

== quiz
? Where can Next.js code set a cookie?
+ In a Server Action or Route Handler
- While rendering any Server Component
- In a CSS file
- In generateMetadata
= Headers must still be open.

? Who can call an exported Server Function that the client uses?
+ Anyone able to send the HTTP request
- Only your own button
- Only signed-in users automatically
- Only the server itself
= Treat it as a public endpoint.

? Why is a layout check weak protection?
+ Layouts do not rerender on each navigation between their pages
- Layouts cannot read cookies
- Layouts run only in the browser
- Layouts are cached forever
= Check in the data layer.

? What does signing a cookie guarantee?
+ The server can detect changes to its content
- The content is secret
- The cookie cannot be copied
- The user's password is correct
= Signing is not encryption, and a stolen cookie still works.

? Why should a data layer return selected fields?
+ Whatever reaches a Client Component is visible to the browser
- Large objects cannot be typed
- Databases require it
- It makes cookies smaller
= Sensitive columns must never be sent.

@@ 6 Deployment and edge
== why
`next dev` is a tool for writing code; it compiles on demand and behaves differently from production. Deploying means building once and choosing where the output runs: a Node server, a container, static files or a hosting platform. The choice decides which features work and who operates the caches.

== inside
`next build` compiles the app, prerenders what it can and writes `.next`. In version 16 it uses Turbopack by default and no longer runs a linter. `next start` serves the result. With `output: 'standalone'` the build also traces the files actually needed and produces a small folder with its own `server.js`; you copy `public` and `.next/static` into it yourself.

| Target | Server features | You operate |
|---|---|---|
| Node server or container | All | Scaling, caches, TLS |
| Static export (`output: 'export'`) | No server rendering on demand, no proxy | Only file hosting |
| Platform adapter or managed host | Depends on the platform | Little |

"Edge" means running a small runtime in many locations near users. It offers web standard APIs, not all of Node, so libraries needing files or raw sockets fail there. A route can opt in with `export const runtime = 'edge'`, but Cache Components needs the Node.js runtime, and proxy in version 16 is Node only. Being near the user helps little if the database is far away.

> **Note:** Variables prefixed `NEXT_PUBLIC_` are written into the browser bundle at build time. Changing them later has no effect without a rebuild.

== diagram
type: flow
title: From source to running instances
- Build: compile and prerender once
- Package: standalone output goes into an image
- Configure: runtime variables are supplied per environment
- Release: new instances start and pass health checks
- Cache: static assets are served from a CDN
- Skew handling: old browser tabs meet the new version

== examples
### A container for standalone output
This needs Docker and a Next.js project, so there is no output block. Set `output: 'standalone'` in the config first.
```dockerfile
FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public
USER node
CMD ["node", "server.js"]
```

### Build time versus run time
The first value is frozen when the "build" happens; the second is read each time the server code runs.
```js
process.env.NEXT_PUBLIC_API = 'https://staging.example.com';
process.env.DB_HOST = 'staging-db';

const bakedIn = process.env.NEXT_PUBLIC_API; // stands for build-time replacement
const serverRead = () => process.env.DB_HOST;

process.env.NEXT_PUBLIC_API = 'https://www.example.com';
process.env.DB_HOST = 'prod-db';

console.log(bakedIn);
console.log(serverRead());
```
```output
https://staging.example.com
prod-db
```

A server page that is prerendered also reads its variables at build time. Call `await connection()` first when the value must be read per request.

### Web APIs that work in both runtimes
Code limited to standard APIs can move between Node and edge environments.
```js
const data = new TextEncoder().encode('course-42');

crypto.subtle.digest('SHA-256', data).then((hash) => {
  console.log(hash.byteLength);
  console.log(new URL('/courses/42?ref=x', 'https://example.com').pathname);
  console.log(btoa('course-42'));
});
```
```output
32
/courses/42
Y291cnNlLTQy
```

== fail
**1. Styles and scripts return 404 from the standalone server**
Cause: `.next/static` and `public` were not copied beside `server.js`.
Fix: Copy both, or serve them from a CDN.

**2. Production still calls the staging API from the browser**
Cause: The public variable was set only at run time.
Fix: Build with the right value, or have the server pass it to the client at request time so one image serves all environments.

**3. An edge route fails because a Node module is not supported**
Cause: A dependency needs Node APIs.
Fix: Remove the edge runtime setting or use a library built on web APIs.

**4. Server Actions fail with a message about not finding the action after a deploy or across instances**
Cause: Old tabs or different builds refer to action ids the server does not have.
Fix: Build one image and run it everywhere, set `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY` consistently, and configure a deployment id so that stale clients reload.

== practice
Build the catalogue with standalone output, run it in a container and load it with the browser's network panel open. Change a server variable and restart, then change a public one. It is complete when you can say which change needed a rebuild and why, and all assets return 200.

== real
Teams build one artifact per commit, deploy it to a preview environment, then promote it. Static assets go to a CDN and are retained for previous releases so open tabs keep working. Running several instances means sharing the cache through a cache handler, or each instance will hold its own version of the truth.

== quiz
? When is a `NEXT_PUBLIC_` variable fixed into client code?
+ At build time
- On each request
- When the browser loads
- Never, it stays dynamic
= The text is substituted during compilation.

? What does standalone output not include by default?
+ The public folder and static assets
- A server entry file
- Required node modules
- Compiled pages
= Copy them next to the server.

? Which feature is unavailable in a static export?
+ Proxy
- Client Components
- CSS
- Links between pages
= There is no server to run it.

? Why might an edge deployment not speed up a page?
+ It still has to reach a distant database
- Edge servers cannot use HTTPS
- Browsers ignore them
- They do not run JavaScript
= Latency to data often dominates.

? What runtime does proxy use in Next.js 16?
+ Node.js
- Edge only
- Deno
- The browser
= The runtime option is not available in proxy files.

@@ 7 SEO and performance
== why
A course nobody can find is not taken. Search engines and link previews read the HTML you return: the title, the description, the headings. Visitors judge speed within seconds. Next.js can deliver meaningful HTML from the server and has tools for images, fonts and metadata, but none of them help if they are used carelessly.

== inside
Export a `metadata` object, or an async `generateMetadata` function, from a page or layout and Next.js writes the tags. Child segments override fields from parents. The override is shallow: a child that sets `openGraph` replaces the parent's whole object. `sitemap.ts` and `robots.ts` in `app` generate those files.

Google's Core Web Vitals describe the experience.

| Metric | Measures | Good | Common cause when poor |
|---|---|---|---|
| LCP | Time to the largest visible content | 2.5 s or less | Slow server, large hero image |
| INP | Delay responding to interaction | 200 ms or less | Heavy client JavaScript |
| CLS | Unexpected layout movement | 0.1 or less | Images or ads without reserved space |

They are assessed at the 75th percentile of real visits. `next/image` requires dimensions (or `fill`), which reserves space, and serves resized modern formats. `next/font` self-hosts fonts at build time, removing a request to another origin. `next/link` prefetches routes.

> **Note:** A laboratory score on a fast laptop is not your users' experience. Measure in the field as well.

== diagram
type: flow
title: What happens before a visitor sees content
- Request: the browser asks for the page
- Response: server work determines the first byte
- Head: metadata, styles and fonts are discovered
- Paint: the largest element appears
- Hydrate: scripts attach behaviour
- Interact: input should answer quickly

== examples
### Per course metadata
Tags and canonical links are produced by the framework, so this one is shown without printed output.
```tsx
import type { Metadata } from 'next';
import Image from 'next/image';

type Props = { params: Promise<{ slug: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const course = await getCourse((await params).slug);
  return {
    title: course.title,
    description: course.summary,
    alternates: { canonical: `/courses/${course.slug}` },
  };
}

export default async function Page({ params }: Props) {
  const course = await getCourse((await params).slug);
  return <Image src={course.cover} alt={course.title} width={1200} height={630} preload />;
}
```

The `preload` prop is for the Next.js 16 `Image` component; earlier versions use `priority`.

### The shallow override trap
Object spread behaves the way metadata merging does at the top level.
```js
const layout = { title: 'Catalogue', openGraph: { siteName: 'Learnly', type: 'website' } };
const page = { openGraph: { title: 'Linux basics' } };

console.log(JSON.stringify({ ...layout, ...page }));
console.log(JSON.stringify({ ...layout, openGraph: { ...layout.openGraph, ...page.openGraph } }));
```
```output
{"title":"Catalogue","openGraph":{"title":"Linux basics"}}
{"title":"Catalogue","openGraph":{"siteName":"Learnly","type":"website","title":"Linux basics"}}
```

### Judging field data
Take the 75th percentile and compare it with the threshold.
```js
const p75 = (values) => [...values].sort((a, b) => a - b)[Math.ceil(values.length * 0.75) - 1];
const good = { LCP: 2500, INP: 200, CLS: 0.1 };
const samples = {
  LCP: [1800, 2100, 2300, 4200],
  INP: [90, 150, 260, 300],
  CLS: [0.01, 0.02, 0.05, 0.3],
};

for (const [name, values] of Object.entries(samples)) {
  const v = p75(values);
  console.log(name, v, v <= good[name] ? 'good' : 'needs work');
}
```
```output
LCP 2300 good
INP 260 needs work
CLS 0.05 good
```

== fail
**1. `You are attempting to export "metadata" from a component marked with "use client"`**
Cause: Metadata is resolved on the server.
Fix: Remove the directive from the page and move interactivity into a child component.

**2. An error that the hostname is not configured under `images` in your next config**
Cause: A remote image host has not been allowed.
Fix: Add a narrow entry to `images.remotePatterns`.

**3. Link previews show no image**
Cause: The image URL is relative and no `metadataBase` is set, or a page's `openGraph` replaced the parent's.
Fix: Set `metadataBase` in the root layout and repeat or spread the shared fields.

**4. The page jumps as it loads**
Cause: Content appears with no reserved space, often a fallback much smaller than the final block.
Fix: Give images dimensions and make skeletons the same size as their content.

== practice
Add titles, descriptions, canonical URLs, a sitemap and a robots file to the catalogue. Run Lighthouse on a production build with throttling, record LCP and CLS, fix the largest problem and run again. It is done when the HTML source of a course page contains its title and description and the chosen metric improved.

== real
Sites collect vitals from real visitors and watch them per page type after each release. Budgets for client JavaScript are checked in CI. Third-party tags are the usual offenders, so they are loaded with `next/script` using a later strategy and reviewed periodically.

== quiz
? Which metric reflects how quickly the page responds to a click?
+ INP
- LCP
- CLS
- TTL
= Interaction to Next Paint measures input response.

? A child page sets `openGraph.title` only. What happens to the parent's `openGraph.siteName`?
+ It is lost for that page
- It is merged automatically
- The build fails
- It moves to the title
= Nested objects are replaced, not deep merged.

? Why does giving an image dimensions help?
+ The browser reserves space and the layout does not jump
- It encrypts the image
- It removes the need to download it
- It makes text bold
= That lowers layout shift.

? Where can `metadata` be exported?
+ From a server layout or page
- From any Client Component
- From a CSS module
- From proxy.ts
= It is evaluated on the server.

? Which percentile do Core Web Vitals assessments use?
+ 75th
- 50th
- 100th
- 10th
= Most visits, not just the typical one, must be good.

@@ 8 Testing and CI
== why
A Next.js app mixes pure functions, server code, interactive components and whole routes. No single kind of test covers them well. A sensible set checks logic quickly, checks widgets in a simulated browser and checks a few important journeys in a real one, and a pipeline runs them so that a broken change cannot reach users unnoticed.

== inside
Business rules should live in plain modules that tests import directly. Server Functions can be tested by calling them with the framework parts (session, cache calls) replaced. Client Components are rendered with Testing Library in a DOM environment. Asynchronous Server Components are not well supported by unit test runners, so the Next.js documentation recommends end-to-end tests for them.

| Layer | Tool | Speed | Proves |
|---|---|---|---|
| Logic | Vitest or Jest | Milliseconds | Rules are right |
| Component | Testing Library | Fast | The widget responds to a user |
| End to end | Playwright | Seconds | A journey works in a built app |
| Static | `tsc`, ESLint | Fast | Types and common mistakes |

A pipeline installs from the lock file, checks types and lint, runs tests, builds, then runs end-to-end tests against `next start`. Version 16 removed `next lint`, and `next build` no longer lints, so the linter needs its own step. `next typegen` creates route types for a type check without a full build.

> **Note:** Test the production build. Caching and prerendering behave differently under `next dev`.

== diagram
type: flow
title: Pipeline for one change
- Install: exact versions from the lock file
- Static checks: types and lint
- Unit and component: fast feedback
- Build: fails on prerender and type errors
- End to end: drive the built app in a browser
- Deploy: only when every step passed

== examples
### Separating a rule from its action
The action is a thin wrapper, so the rule can be tested with a fake repository.
```js
import assert from 'node:assert/strict';

async function enrol({ user, courseId }, repo) {
  if (!user) return { ok: false, reason: 'signin' };
  if (await repo.isEnrolled(user, courseId)) return { ok: false, reason: 'duplicate' };
  await repo.add(user, courseId);
  return { ok: true };
}

const rows = new Set();
const repo = {
  isEnrolled: async (u, c) => rows.has(`${u}:${c}`),
  add: async (u, c) => rows.add(`${u}:${c}`),
};

(async () => {
  assert.deepEqual(await enrol({ courseId: 'c1' }, repo), { ok: false, reason: 'signin' });
  assert.deepEqual(await enrol({ user: 'ravi', courseId: 'c1' }, repo), { ok: true });
  assert.equal((await enrol({ user: 'ravi', courseId: 'c1' }, repo)).reason, 'duplicate');
  console.log('rows:', rows.size);
})();
```
```output
rows: 1
```

### Testing what a user would see
A server rendered check of a component's two states, without any test runner.
```jsx
import { renderToStaticMarkup } from 'react-dom/server';

function Seats({ left }) {
  return <p>{left > 0 ? `${left} seats left` : 'Sold out'}</p>;
}

for (const left of [3, 0]) console.log(renderToStaticMarkup(<Seats left={left} />));
```
```output
<p>3 seats left</p>
<p>Sold out</p>
```

### An end-to-end test and its workflow step
This needs Playwright and a running build, so there is no output block.
```ts
import { test, expect } from '@playwright/test';

test('a student can find and open a course', async ({ page }) => {
  await page.goto('/courses');
  await page.getByRole('searchbox').fill('linux');
  await page.getByRole('link', { name: 'Linux basics' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Linux basics');
});
```

== fail
**1. `Error: Objects are not valid as a React child (found: [object Promise])` in a component test**
Cause: An async Server Component was rendered like a normal component.
Fix: Cover it end to end, and unit test the functions it calls.

**2. `SyntaxError: Cannot use import statement outside a module` under Jest**
Cause: TypeScript or ES module source is not being transformed.
Fix: Use the `next/jest` configuration helper or a runner with native support such as Vitest.

**3. End-to-end tests pass locally and time out in CI**
Cause: The tests started before the server was ready, or relied on fixed waits.
Fix: Let Playwright's `webServer` option start and await the app, and assert on visible states.

**4. CI fails on `next lint`**
Cause: The command no longer exists in version 16.
Fix: Run ESLint (or Biome) directly.

== practice
Add one test at each layer for enrolment: the rule, the button and the full journey. Then introduce a bug in the rule and confirm that the fastest test is the one that fails first. The pipeline is correct when a failing step prevents the deploy step from running.

== real
Teams cache the package store and `.next/cache` between runs to shorten builds, seed a disposable database for end-to-end tests, keep the screenshot and trace of failures as artifacts, and require the checks before merging. Preview deployments let a person review what the tests cannot judge.

== quiz
? How should async Server Components mainly be tested today?
+ With end-to-end tests
- With shallow rendering only
- They cannot be tested
- With CSS snapshots
= Unit runners do not support them well.

? Why run end-to-end tests against a production build?
+ Caching and rendering differ from the development server
- Development servers cannot serve HTTP
- Playwright only reads minified code
- It skips the need for data
= Test what users will get.

? Which step catches lint problems in Next.js 16?
+ A separate linter step
- next build
- next start
- The browser
= The built-in command was removed.

? Where should a pricing rule live to be easy to test?
+ In a plain module without framework imports
- Inside a page component
- In proxy.ts
- In a CSS file
= It can then be called directly.

? What does `npm ci` contribute in a pipeline?
+ A repeatable install from the lock file
- Automatic test generation
- A faster browser
- Deployment
= Every run tests the same dependency tree.

@@ 9 Observability
== why
A visitor reports a blank page. The server said nothing useful, the browser is on their phone, and you cannot reproduce it. Observability is building the application so that it can explain itself afterwards: logs that say what happened, metrics that say how often, traces that say where the time went, and error reports that join the browser to the server.

== inside
A file named `instrumentation.ts` at the project root (or in `src`) may export `register`, called once when a server instance starts, which is where tracing and error reporting are initialised. It may also export `onRequestError`, called when the server captures an error while handling a request, with details about the request and the route.

In production, errors thrown in Server Components reach the browser with the message removed and a `digest` instead. The same digest is in the server log, which is how you connect a user's screenshot to the cause.

| Signal | Answers | In Next.js |
|---|---|---|
| Logs | What happened | Structured lines from server code |
| Metrics | How often and how slow | Exporter or platform |
| Traces | Where time went | OpenTelemetry spans |
| Browser vitals | What users felt | `useReportWebVitals` |

Next.js creates OpenTelemetry spans for requests, rendering and `fetch` calls once an SDK is registered, for example with the `@vercel/otel` package or the Node SDK.

> **Note:** `register` runs in each runtime that starts. Guard Node-only setup with `process.env.NEXT_RUNTIME === 'nodejs'`.

== diagram
type: map
title: Signals leaving one application
center: Next.js server
- Startup hook: register initialises tools
- Error hook: onRequestError reports failures
- Spans: request, render and fetch timing
- Logs: structured lines with identifiers
- Browser: vitals and client errors
- Backend: storage, dashboards and alerts

== examples
### The instrumentation file
Both hooks are invoked by the Next.js server itself; nothing here can be run on its own.
```ts
export async function register() {
  if (process.env.NEXT_RUNTIME === 'nodejs') {
    const { registerOTel } = await import('@vercel/otel');
    registerOTel('course-catalogue');
  }
}

export async function onRequestError(
  err: unknown,
  request: { path: string; method: string },
  context: { routePath: string; routeType: string },
) {
  console.error(JSON.stringify({
    msg: err instanceof Error ? err.message : String(err),
    digest: (err as { digest?: string }).digest,
    method: request.method,
    route: context.routePath,
    type: context.routeType,
  }));
}
```

### Spans in miniature
A span has a name, a depth below its parent and a duration. A fake clock keeps the numbers fixed.
```js
let clock = 0;
const spans = [];

function span(name, level, work) {
  const s = { name, level, start: clock };
  spans.push(s);
  work(level + 1);
  s.ms = clock - s.start;
}

span('GET /courses', 0, (l) => {
  span('render', l, (l2) => {
    span('db courses', l2, () => (clock += 120));
    span('fetch reviews', l2, () => (clock += 480));
  });
  clock += 10;
});

for (const s of spans) console.log(`${'  '.repeat(s.level)}${s.name} ${s.ms}ms`);
```
```output
GET /courses 610ms
  render 600ms
    db courses 120ms
    fetch reviews 480ms
```

The reviews call accounts for most of the time, so it is the thing to cache, run in parallel or stream behind `<Suspense>`.

== fail
**1. No spans or errors arrive from production**
Cause: `instrumentation.ts` is in the wrong folder, such as inside `app`.
Fix: Place it at the root or in `src`, beside `app`.

**2. A build or runtime error that a Node module is unavailable in the edge runtime**
Cause: `register` imports a Node-only SDK unconditionally.
Fix: Import it dynamically inside the `NEXT_RUNTIME` check.

**3. The browser shows a generic error with only a digest**
Cause: Production hides server error messages by design.
Fix: Search the server logs for that digest, and show it to users as a support reference.

**4. The monitoring bill grows very quickly**
Cause: Metric labels include user ids or full URLs, or every trace is kept.
Fix: Label with route patterns and sample traces.

== practice
Add the instrumentation file, throw an error deliberately in a Server Component, and run a production build. Locate the log line using the digest shown in the browser. You have succeeded when the line includes the route pattern and you never had to guess which request it was.

== real
Teams alert on symptoms users notice (error rate, slow percentiles, failed checkouts) rather than on CPU alone. Releases are marked on dashboards so a change in a graph can be tied to a deploy. Personal data is stripped before logs leave the server.

== quiz
? When is `register` in instrumentation.ts called?
+ Once when a server instance starts
- On every request
- When a user clicks
- Only during tests
= It is the place for one-time setup.

? What is the purpose of an error digest?
+ To link the sanitised browser error to the server log
- To encrypt the database
- To retry the request
- To compress the response
= The message itself is withheld from the client.

? Which signal shows where time was spent within one request?
+ A trace
- A counter metric
- A sitemap
- A build log
= Spans show nesting and duration.

? Which hook reports Web Vitals from the browser?
+ useReportWebVitals
- useEffectEvent
- generateMetadata
- register
= It runs in a Client Component.

? Why label metrics with route patterns instead of full URLs?
+ Each distinct label value creates a new series
- URLs cannot be stored as text
- Patterns are encrypted
- Metrics forbid slashes
= Unbounded labels make storage explode.

@@ 10 Enterprise Next.js platforms
== why
One team can hold a whole Next.js app in their heads. Twenty teams cannot: builds slow down, a release waits for the slowest contributor, and each area invents its own way to authenticate and log. A platform gives teams independence where it is safe and uniformity where it matters.

== inside
There are two main ways to split. A monorepo keeps several apps and shared packages together, so a change to the design system is tested against every consumer. Multi-zones serve one domain from several independently deployed Next.js apps, each owning a set of paths; rewrites route requests to the right one, and each zone uses an `assetPrefix` so their static files do not collide. Navigating between zones is a full page load, so group pages that users move between often.

| Concern | Shared by the platform | Owned by the team |
|---|---|---|
| Sign in | Session verification library | Their authorisation rules |
| Look | Design system package | Page composition |
| Delivery | Pipeline template | Release timing |
| Telemetry | Instrumentation preset | Their alerts |

Several instances of one app need shared behaviour: a cache handler for cached data, the same Server Actions encryption key, and a plan for version skew. Server Actions compare the request's origin with the host, so a proxy in front may require `experimental.serverActions.allowedOrigins`. Their request body is limited to 1MB unless configured.

> **Note:** A shared package is an API. Version it and announce breaking changes as you would for an external one.

== diagram
type: map
title: One domain served by several teams
center: Edge router
- Marketing zone: public pages
- Catalogue zone: browsing and search
- Account zone: orders and settings
- Shared packages: design system and authentication
- Shared services: cache, identity and telemetry

== examples
### Zone routing configuration
Rewrites only take effect inside a running Next.js app, which is why nothing is printed here. The front app forwards one path prefix to another deployment.
```ts
import type { NextConfig } from 'next';

const config: NextConfig = {
  async rewrites() {
    return [
      { source: '/account', destination: `${process.env.ACCOUNT_URL}/account` },
      { source: '/account/:path+', destination: `${process.env.ACCOUNT_URL}/account/:path+` },
      { source: '/account-static/:path+', destination: `${process.env.ACCOUNT_URL}/account-static/:path+` },
    ];
  },
};

export default config;
```

### Who owns a path
The longest matching prefix wins, and a prefix only matches whole segments.
```js
const zones = [
  { prefix: '/', team: 'marketing' },
  { prefix: '/courses', team: 'catalogue' },
  { prefix: '/account', team: 'accounts' },
];

const owner = (path) => zones
  .filter((z) => z.prefix === '/' || path === z.prefix || path.startsWith(z.prefix + '/'))
  .sort((a, b) => b.prefix.length - a.prefix.length)[0].team;

for (const path of ['/', '/courses/linux', '/account', '/accounting']) {
  console.log(path, owner(path));
}
```
```output
/ marketing
/courses/linux catalogue
/account accounts
/accounting marketing
```

### A guard that every team reuses
The platform wraps actions so that authentication and audit logging cannot be skipped by forgetting them.
```js
const audit = [];
const guarded = (role, action) => async (session, input) => {
  if (session?.role !== role) return { ok: false };
  const result = await action(session, input);
  audit.push(`${session.user} ${action.name} ${input}`);
  return { ok: true, result };
};

const publishCourse = guarded('editor', async function publish(session, id) {
  return `${id} published`;
});

(async () => {
  console.log(JSON.stringify(await publishCourse({ user: 'mei', role: 'editor' }, 'c7')));
  console.log(JSON.stringify(await publishCourse({ user: 'ravi', role: 'student' }, 'c7')));
  console.log(audit.join());
})();
```
```output
{"ok":true,"result":"c7 published"}
{"ok":false}
mei publish c7
```

== fail
**1. Assets from one zone return 404 through the main domain**
Cause: No `assetPrefix`, or the front app does not forward that prefix.
Fix: Give each zone a unique prefix and add a rewrite for it.

**2. `Invalid Server Actions request` behind a company proxy**
Cause: The Origin and forwarded Host do not match.
Fix: Fix the proxy headers, or list the trusted origin in `allowedOrigins`.

**3. `Body exceeded 1 MB limit` when uploading through an action**
Cause: The default Server Actions body limit.
Fix: Upload directly to object storage with a signed URL, or raise `bodySizeLimit` with care.

**4. Two instances show different content for one page**
Cause: Each holds its own cache and only one received the revalidation.
Fix: Configure a shared cache handler so invalidation reaches all of them.

== practice
Split the catalogue into a main app and an account zone in a monorepo, with a shared package for session checks. Deploy or run both and navigate between them. It works when assets load from each zone, the session is recognised in both, and changing the shared package triggers tests in both.

== real
Platform teams publish a template that new apps start from, track framework upgrades centrally and run codemods across repositories. Ownership is recorded per route so that alerts reach the right people. Upgrades are rolled out zone by zone, which limits the effect of a surprising change.

== quiz
? What happens when a user navigates from one zone to another?
+ A full page load
- An instant client transition with shared state
- A server restart
- The session is deleted
= They are separate applications.

? Why does each zone need an asset prefix?
+ So static files from different builds do not collide on one domain
- To encrypt JavaScript
- To speed up the database
- To enable Server Components
= Each build produces its own files.

? What is the main benefit of a monorepo for a shared design system?
+ Changes can be tested against all consumers together
- Apps no longer need builds
- It removes network requests
- Teams cannot change it
= Breakage is visible in the same change.

? Several instances behind a load balancer invalidate a tag. What is needed for all to see it?
+ A shared cache mechanism
- A larger browser cache
- A second domain
- More layouts
= In-memory caches are private to an instance.

? Where should the platform put a rule that every action must be audited?
+ In a wrapper that all actions are built with
- In a wiki page alone
- In each developer's memory
- In a CSS class
= Structure enforces what documentation cannot.
