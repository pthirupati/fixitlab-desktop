@@ 1 App Router and pages
== why
Next.js is a React framework that handles routing, server rendering and the build. In the App Router, folders under `app/` become URL segments and special files give each segment its page, shared layout, loading state and error screen. The folder tree is therefore the site map. Knowing these file names lets you open an unfamiliar project and find the code behind any URL in a few seconds.

```mermaid
flowchart TD
  a["app/layout.tsx"] --> h["page.tsx → /"]
  a --> b["blog/[slug]/page.tsx → /blog/:slug"]
```
== concepts
- **page file** — `page.tsx` makes a segment publicly reachable.
- **layout file** — `layout.tsx` wraps its children and stays mounted while you move between them.
- **Dynamic segment** — A folder such as `[slug]` captures part of the URL.
- **Async params** — `params` is a promise and must be awaited.
- **Link** — `next/link` navigates on the client without a full page load.
== example
One dynamic page serves every trail guide.

```tsx
// app/trails/[name]/page.tsx
import { Suspense } from 'react'

export default function Page({ params }: PageProps<'/trails/[name]'>) {
  return (
    <Suspense fallback={<p>Loading</p>}>
      {params.then(({ name }) => <h1>Trail: {name}</h1>)}
    </Suspense>
  )
}
```

```bash
$ npm run dev
$ curl -s http://localhost:3000/trails/ridgeway | grep -o 'ridgeway' | head -n 1
ridgeway
```

The name from the URL reaches the server-rendered output. The `Suspense` boundary is there because, with Cache Components, a value known only at request time must sit inside one.
== fail
**1. A new folder returns 404.**

It contains components but no `page.tsx`. Add the page file; other files in the folder are not routable by themselves.

**2. `params.name` is undefined or produces a sync access error.**

`params` is a promise, and Next.js 16 removed the older synchronous access. Await it, or unwrap it as shown.

**3. State in the header resets on every navigation.**

The header is rendered inside each page instead of a layout. Move it to `layout.tsx` so it persists.
== real
Product teams divide ownership by route folder, so a feature's page, loading and error files travel together. Route groups such as `(marketing)` organise folders without changing URLs.
== quiz
? Which file makes a route reachable as a page?
+ page.tsx
- layout.tsx
- helper.tsx
= Without it there is no page at that path.
? What URL does `app/blog/[slug]/page.tsx` serve?
+ /blog/anything
- /blog/[slug] literally only
- /slug
= The bracket folder is a parameter.
? What happens to a layout when moving between its child pages?
+ It stays mounted
- It is rebuilt from scratch each time
- It is skipped
= Only the changing part re-renders.

@@ 2 Server vs client components
== why
Components in the App Router are Server Components unless marked otherwise. They run on the server, can read data directly and send no JavaScript for themselves. Interactive parts need Client Components. Putting the boundary low in the tree keeps the browser download small and keeps secrets on the server. Deciding where each piece runs is the main design question of the App Router.
== concepts
- **use client** — A directive at the top of a file that starts the client part of the tree.
- **Server-only abilities** — Database calls, private environment variables and reading files.
- **Client-only abilities** — State, effects, event handlers and browser APIs.
- **Serializable props** — Data passed from server to client must be serializable; ordinary functions are not.
- **Hydration** — React attaches behaviour in the browser to HTML rendered on the server.
== example
A server page passes a number to a small interactive button.

```tsx
// app/add-button.tsx
'use client'
import { useState } from 'react'
export function AddButton({ start }: { start: number }) {
  const [n, setN] = useState(start)
  console.log('button render', n)
  return <button onClick={() => setN(n + 1)}>In basket: {n}</button>
}
// app/page.tsx
import { AddButton } from './add-button'
export default function Page() {
  console.log('page render')
  return <AddButton start={0} />
}
```

```text
server terminal:  page render, button render 0
browser console:  button render 0   (then 1 after a click)
```

This is what a direct visit shows, ignoring development-only repeats. The page code never runs in the browser, while the Client Component is pre-rendered on the server and then runs again in the browser.
== fail
**1. The build says `useState` only works in a Client Component.**

A hook was used in a file without the directive. Add `'use client'` to the smallest component that needs it.

**2. Hydration failed because the server HTML did not match the client.**

The first render differs, for example through `Date.now()`, `Math.random()` or reading `window`. Render the same value first and update it in an effect.

**3. An error says functions cannot be passed to Client Components.**

A server component passed a callback as a prop. Pass data, define the handler on the client, or pass a Server Function marked `'use server'`.
== real
Teams keep pages and data loading on the server and isolate widgets such as filters and menus as client islands. A server-only module uses `import 'server-only'` so an accidental client import fails the build.
== quiz
? What is the default component type under `app/`?
+ Server Component
- Client Component
- Static HTML file
= The directive opts into the client.
? Which needs a Client Component?
+ An onClick handler
- Reading a database
- Using a private API key
= Events exist in the browser.
? Can a Server Component be passed as `children` to a Client Component?
+ Yes
- No, never
- Only in development
= It is rendered on the server and handed over as content.

@@ 3 Data fetching and caching
== why
Server Components can await data directly. With Cache Components (`cacheComponents: true`), nothing is cached unless you say so: `use cache` marks reusable results, and uncached or per-request work streams behind a `Suspense` fallback. That makes freshness a visible decision in the code. Projects without that setting follow the older caching model, so check the configuration before reasoning about stale data.
== concepts
- **use cache** — Caches the return value of an async function or component, keyed by its arguments.
- **cacheLife** — Sets how long an entry is considered fresh, using profiles such as `'hours'`.
- **cacheTag** — Labels entries so they can be invalidated by name.
- **updateTag** — In a Server Action, expires a tag so the user sees their own change at once.
- **revalidateTag** — With a profile such as `'max'`, serves stale content while refreshing in the background.
== example
A menu query is cached per city.

```tsx
// app/menu/page.tsx
import { Suspense } from 'react'
import { cacheLife, cacheTag } from 'next/cache'

async function getMenu(city: string) {
  'use cache'
  cacheLife('hours')
  cacheTag('menu')
  console.log('query', city)
  return city === 'york' ? ['soup'] : ['salad']
}
async function Menu({ q }: { q: Promise<{ city?: string }> }) {
  const { city = 'york' } = await q
  return <p>{(await getMenu(city)).join()}</p>
}
export default function Page({ searchParams }: PageProps<'/menu'>) {
  return <Suspense fallback={<p>Loading</p>}><Menu q={searchParams} /></Suspense>
}
```

```text
$ next build && next start
# request /menu?city=leeds twice, server log:
query leeds
```

On one self-hosted server the second request is answered from the in-memory entry, so the query is logged once. On serverless instances that memory may not survive between requests.
== fail
**1. Data stays old after an edit.**

The mutation did not invalidate the cached entry. Call `updateTag('menu')` in the Server Action after writing.

**2. The dev overlay reports a blocking route.**

Uncached data or a request API is read outside `Suspense`. Wrap that component, or cache the access if it can be shared.

**3. A cached function cannot call `cookies()`.**

Request data may not be read inside a normal `use cache` scope. Read it outside and pass the needed value as an argument.
== real
Teams tag cached reads by entity, such as `product-42`, and invalidate from the code that writes. Older projects without Cache Components follow a different model, so check the config before reasoning about caching.
== quiz
? What forms part of a `use cache` key?
+ The function's arguments
- The user's screen size
- The file's modified time on the client
= Different inputs get separate entries.
? Which gives read-your-own-writes in a Server Action?
+ updateTag
- cacheLife
- Suspense
= It expires the tag immediately.
? What should wrap an uncached per-request read?
+ A Suspense boundary
- A use client directive
- A layout group
= The fallback ships while data loads.

@@ 4 API routes and middleware
== why
A `route.ts` file exposes an HTTP endpoint for webhooks, mobile clients and other callers. `proxy.ts`, which was called middleware before Next.js 16, runs before a request reaches a route and suits redirects, rewrites and header changes. It is a first filter, not the place for business logic. Keep shared rules in ordinary modules so that both kinds of entry point can call the same code.

```mermaid
flowchart LR
  r["request"] --> p["proxy.ts (matcher)"] --> h["route.ts or page"]
```
== concepts
- **Route Handler** — Exports functions named after methods, such as `GET` and `POST`.
- **Web APIs** — Handlers use the standard `Request` and `Response` objects.
- **One per segment** — A folder cannot have both `route.ts` and `page.tsx` for the same path.
- **matcher** — Limits which paths the proxy runs on.
- **Server Actions** — Functions called from your own UI, so forms often need no hand-written endpoint.
== example
A subscribe endpoint validates input, and the proxy stamps API responses.

```ts
// app/api/subscribe/route.ts
export async function POST(request: Request) {
  const { email } = await request.json()
  if (!email?.includes('@')) return Response.json({ error: 'bad email' }, { status: 422 })
  return Response.json({ email }, { status: 201 })
}
// proxy.ts
import { NextResponse } from 'next/server'
export function proxy() {
  const res = NextResponse.next()
  res.headers.set('x-api-version', '1')
  return res
}
export const config = { matcher: '/api/:path*' }
```

```bash
$ curl -s -w ' %{http_code} %header{x-api-version}\n' -d '{"email":"nope"}' http://localhost:3000/api/subscribe
{"error":"bad email"} 422 1
```

The status came from the handler and the header from the proxy, showing both ran.
== fail
**1. The proxy redirects CSS and images.**

With no matcher it runs on every request. Restrict it, excluding `_next/static`, `_next/image` and public assets.

**2. The request returns 405.**

The route file does not export that method. Export a function with the matching uppercase name.

**3. An upgraded app's `middleware.ts` draws a deprecation warning.**

The convention was renamed. Run the `middleware-to-proxy` codemod, and note that `proxy` runs on Node.js only.
== real
Teams use Route Handlers for payment webhooks, where they verify the signature against the raw body. Calls from their own forms usually go through Server Actions.
== quiz
? Which file defines an HTTP endpoint in the App Router?
+ route.ts
- api.config
- page.tsx
= It exports method functions.
? What is the Next.js 16 name for middleware?
+ Proxy
- Gateway
- Interceptor
= The file is `proxy.ts`.
? What does the matcher control?
+ Which paths the proxy runs for
- Which database is used
- Which components hydrate
= Other requests skip it.

@@ 5 Authentication patterns
== why
Authentication in Next.js spans pages, Server Actions and Route Handlers, and each is a separate door. The reliable pattern verifies the session next to the data it protects. A redirect in the proxy improves the experience but cannot be the only check. Every entry point that reads or changes private data has to answer who is asking and whether they are allowed.
== concepts
- **Session cookie** — Set `httpOnly` so page scripts cannot read it.
- **Data access layer** — Server-only functions that verify the user before returning data.
- **Server Actions are public** — Anyone can send their POST request, so each must check authorisation.
- **Optimistic check** — The proxy looks only at the cookie to redirect signed-out visitors early.
- **Minimal data** — Return only the fields the screen needs.
== example
Every read of invoices goes through one guarded function.

```ts
// lib/dal.ts
import 'server-only'
import { cookies } from 'next/headers'
import { findSession, invoicesFor } from './db'

export async function getInvoices() {
  const token = (await cookies()).get('session')?.value
  const session = token ? await findSession(token) : null
  if (!session) return null
  return invoicesFor(session.userId)
}
// app/api/invoices/route.ts
import { getInvoices } from '@/lib/dal'
export async function GET() {
  const data = await getInvoices()
  return data ? Response.json(data) : new Response(null, { status: 401 })
}
```

```bash
$ curl -s -o /dev/null -w '%{http_code}\n' http://localhost:3000/api/invoices
401
```

Without a session cookie nothing is queried. A page calling the same function gets the same protection.
== fail
**1. A signed-out user can still call a delete action.**

Only the page that showed the button was protected. Check the session and ownership inside the action.

**2. `Cookies can only be modified in a Server Action or Route Handler`.**

Code tried to set a cookie while rendering. Move the login or logout write into one of those.

**3. Protection is bypassed after a route is moved.**

The proxy matcher no longer covers the new path. Rely on the check in the data layer, which moves with the data.
== real
Most teams use a maintained authentication library or an external identity provider rather than writing password handling. Reviews look for any new action or handler that skips the access layer.
== quiz
? Where should the authoritative check live?
+ Close to the data access
- Only in the proxy
- In client-side state
= Every entry point then passes through it.
? Why check inside a Server Action?
+ It can be invoked directly by a request
- It runs in the browser
- It cannot read cookies
= It is a public endpoint.
? Which cookie attribute blocks JavaScript access?
+ httpOnly
- maxAge
- path
= Scripts cannot read such cookies.

@@ 6 Deployment and edge
== why
A Next.js app can run on a managed platform, as a Node.js server or in a container. Where it runs affects caching, environment variables and which features work. "Edge" means a restricted JavaScript runtime close to users; it lacks Node APIs, and most application rendering uses the Node.js runtime. Decide the target early, because a feature that relies on the server, such as request-time rendering, rules out a purely static export.
== concepts
- **next build and next start** — Produce and serve the production build.
- **standalone output** — A traced server folder that includes only needed files.
- **Public variables** — `NEXT_PUBLIC_` values are inlined into browser code at build time.
- **Edge runtime** — No filesystem access or most Node modules, and no incremental regeneration.
- **Node.js requirement** — Next.js 16 needs version 20.9 or newer.
== example
With `output: 'standalone'` in the config, the app is started without the full `node_modules`.

```bash
$ npx next build
$ cp -r public .next/standalone/
$ cp -r .next/static .next/standalone/.next/
$ PORT=8080 HOSTNAME=0.0.0.0 node .next/standalone/server.js
$ curl -sI http://localhost:8080/ | head -n 1
HTTP/1.1 200 OK
```

The two copies are required because static assets and `public` are not placed in the standalone folder for you; the last commands run from a second terminal once the server is up.
== fail
**1. The deployed page has no styles and assets return 404.**

`.next/static` was not copied beside the standalone server. Add the copy steps to the image build.

**2. Staging values appear in production browser code.**

`NEXT_PUBLIC_` variables were fixed when the image was built. Build per environment, or read server-side values at request time.

**3. A module cannot be found or `fs` fails in edge code.**

The code or a dependency needs Node APIs. Use the Node.js runtime for that work.
== real
Self-hosted teams put a CDN and reverse proxy in front and configure a shared cache handler when running several instances. Managed platforms provide much of that wiring.
== quiz
? When is a `NEXT_PUBLIC_` value fixed?
+ At build time
- On each request
- When the browser restarts
= It is inlined into the bundle.
? Which is unavailable in the Edge runtime?
+ Reading the filesystem
- fetch
- URL
= It offers a subset of APIs.
? What must be copied next to a standalone server?
+ public and .next/static
- The test folder
- package-lock.json only
= They are not included automatically.

@@ 7 SEO and performance
== why
Search engines and social previews read the HTML head, and people judge a site by how fast it becomes usable. Next.js gives typed metadata, image and font optimisation and pre-rendering. Core Web Vitals measure loading, responsiveness and visual stability so improvements can be checked. Both are easier to build in from the start than to recover after traffic and search ranking have dropped.
== concepts
- **generateMetadata** — Builds title and description for a route from its data.
- **sitemap and robots files** — `sitemap.ts` and `robots.ts` generate those documents.
- **next/image** — Resizes images and reserves space when given dimensions.
- **next/font** — Self-hosts fonts and reduces layout shift.
- **Core Web Vitals** — LCP for loading, INP for responsiveness, CLS for stability.
== example
A product route derives its title from cached data.

```tsx
// app/gear/[id]/page.tsx
import { getProduct } from '@/lib/products'   // uses 'use cache'

export async function generateStaticParams() {
  return [{ id: 'boots' }]
}
export async function generateMetadata({ params }: PageProps<'/gear/[id]'>) {
  const product = await getProduct((await params).id)
  return { title: product.name, description: product.summary }
}
export default async function Page({ params }: PageProps<'/gear/[id]'>) {
  const product = await getProduct((await params).id)
  return <h1>{product.name}</h1>
}
```

```bash
$ curl -s http://localhost:3000/gear/boots | grep -o '<title>[^<]*</title>'
<title>Trail Boots</title>
```

The sample product is named Trail Boots, and its title is in the served HTML, so a crawler need not run JavaScript to see it.
== fail
**1. `Image with src ... is missing required "width" property`.**

A remote or string source has no dimensions. Supply `width` and `height`, or use `fill` inside a sized container.

**2. Social previews use a relative or wrong image URL.**

No base address is configured. Set `metadataBase` in the root metadata.

**3. The largest image appears late.**

The hero is lazy loaded like any other image. Load it eagerly or preload it, and give a correct `sizes` value.
== real
Teams watch field data for Web Vitals rather than trusting one laboratory run. A review of new third-party scripts is often the cheapest performance control.
== quiz
? Which function sets a title from route data?
+ generateMetadata
- generateStaticParams
- useState
= It returns the metadata object.
? What does CLS measure?
+ Unexpected layout movement
- Server memory
- Database latency
= It reflects visual stability.
? Why give images dimensions?
+ To reserve space before they load
- To encrypt them
- To disable resizing
= Content below does not jump.

@@ 8 Testing and CI
== why
A Next.js app needs tests at two levels: fast unit tests for logic and synchronous components, and browser tests for flows that cross server and client. The official guidance favours end-to-end tests for async Server Components, which unit runners do not yet fully support. CI also type-checks, lints and builds. A green pipeline should mean that the important journeys, such as sign-in and checkout, still work.
== concepts
- **Unit test** — Vitest or Jest checks a function or component in isolation.
- **End-to-end test** — Playwright drives a real browser against the running app.
- **Production server** — Browser tests should run against `next build` output.
- **Separate linting** — Next.js 16 removed `next lint`, and the build no longer lints.
- **typegen** — `next typegen` creates route types before `tsc` runs.
== example
A browser test covers the newsletter form end to end.

```ts
// e2e/subscribe.spec.ts
import { test, expect } from '@playwright/test'

test('visitor can subscribe', async ({ page }) => {
  await page.goto('http://localhost:3000/newsletter')
  await page.getByLabel('Email').fill('reader@example.com')
  await page.getByRole('button', { name: 'Subscribe' }).click()
  await expect(page.getByText('Check your inbox')).toBeVisible()
})
```

```text
$ npx playwright test
Running 1 test using 1 worker
  1 passed (3.4s)
```

Timing varies and browser projects change the count. Locating by label and role tests what a user sees, not class names.
== fail
**1. Tests pass locally in dev but fail after deployment.**

Development behaves differently, especially for caching. Run end-to-end tests against a production build.

**2. CI is green although lint errors exist.**

The pipeline relied on `next build` to lint. Add an explicit ESLint step.

**3. Browser tests are flaky.**

They sleep for fixed periods or share data. Use Playwright's retrying assertions and create unique test data.
== real
Pull requests run typegen, `tsc`, ESLint, unit tests and a build, then browser tests on a preview deployment. Traces from failed runs are kept as artifacts.
== quiz
? Which suits an async Server Component flow?
+ An end-to-end test
- A snapshot of CSS
- No test
= Unit runners have limited support for them.
? Does `next build` run ESLint in Next.js 16?
+ No
- Yes, always
- Only on Fridays
= Lint is a separate step.
? Why avoid fixed sleeps in browser tests?
+ They are slow and still flaky
- Browsers forbid them
- They break TypeScript
= Wait for the condition instead.

@@ 9 Observability
== why
A Next.js app fails in two places, the server and the visitor's browser, and each needs its own signals. Instrumentation hooks capture server errors and traces; web vitals reporting captures what users experience. Without them a production error is often just a generic screen and a support message. Set it up before the first release, so there is a baseline to compare against when something changes.
== concepts
- **instrumentation.ts** — A root file whose `register` function runs when a server instance starts.
- **onRequestError** — An export there that receives server errors with route context.
- **Error digest** — Production hides server error messages from the client and gives an id to match with logs.
- **OpenTelemetry** — `@vercel/otel` or the OpenTelemetry SDK records spans.
- **useReportWebVitals** — A hook that reports browser performance metrics.
== example
Server errors are written as one structured line.

```ts
// instrumentation.ts
import type { Instrumentation } from 'next'

export const onRequestError: Instrumentation.onRequestError = async (err, request, context) => {
  console.error(JSON.stringify({
    message: (err as Error).message,
    path: request.path,
    route: context.routePath,
    type: context.routeType,
  }))
}
```

```text
# after a request to a handler that throws 'stock service down'
{"message":"stock service down","path":"/api/stock/9","route":"/api/stock/[id]","type":"route"}
```

The line separates the concrete URL from the route pattern, which is what you group by when counting failures.
== fail
**1. The hook is never called.**

The file is inside `app/` or misnamed. Place `instrumentation.ts` in the project root, or in `src` if used.

**2. Users report an error that shows only a digest.**

The real message is withheld from the browser on purpose. Search server logs for that digest.

**3. Errors caught in your own code never appear.**

A `try/catch` swallowed them. Log there, or rethrow so the framework and error boundary see them.
== real
Teams send server errors to a tracking service from `onRequestError` and dashboard vitals by route. Alerts follow error rate and latency after each release.
== quiz
? Which export receives server request errors?
+ onRequestError
- generateMetadata
- loading
= It lives in the instrumentation file.
? Why does the client get only a digest?
+ To avoid leaking server details
- To save database space
- Because logging is off
= The id links to the server log.
? What reports browser performance metrics?
+ useReportWebVitals
- cacheTag
- next typegen
= It passes each metric to your callback.

@@ 10 Enterprise Next.js platforms
== why
When many teams share one web property, a single large app slows releases and blurs ownership. A platform approach provides shared components, a common data access pattern and, where justified, several Next.js apps behind one domain that deploy independently while looking like one site to visitors. The extra deployments bring real costs, so start with one well-organised application and split only when teams block each other.

```mermaid
flowchart LR
  u["visitor"] --> m["main app"]
  m -- "/help/*" --> h["help app (own deploys)"]
```
== concepts
- **Multi-zones** — Separate apps each serve a set of paths on one domain.
- **rewrites** — The routing app forwards a path to another app without changing the URL.
- **assetPrefix** — Keeps each zone's static files from colliding.
- **Version skew** — Old browser code meeting a new server during a rollout; a `deploymentId` helps detect it.
- **Shared packages** — A monorepo holds the design system and common libraries.
== example
The main app hands the help section to another team's deployment.

```js
// main app: next.config.js
module.exports = {
  async rewrites() {
    return [
      { source: '/help', destination: `${process.env.HELP_URL}/help` },
      { source: '/help/:path+', destination: `${process.env.HELP_URL}/help/:path+` },
      { source: '/help-static/:path+', destination: `${process.env.HELP_URL}/help-static/:path+` },
    ]
  },
}
// help app: next.config.js
module.exports = { assetPrefix: '/help-static' }
```

```bash
$ curl -s -o /dev/null -w '%{http_code} %{url_effective}\n' http://localhost:3000/help/returns
200 http://localhost:3000/help/returns
```

With `HELP_URL` pointing at the help app, the visitor's URL is unchanged while the other app produced the page.
== fail
**1. The second app's pages load without scripts or styles.**

Its asset requests go to the main app. Set a unique `assetPrefix` and forward that prefix too.

**2. Server Actions fail right after a deployment or across instances.**

Builds or instances disagree about action keys or versions. Set a consistent `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY` and a deployment id.

**3. Moving between zones feels like a full reload.**

It is one: client navigation does not cross applications. Group pages visited together in the same zone and link across with a normal anchor.
== real
A platform team owns templates, the routing layer and the upgrade path, and product teams own zones. Zones are introduced when release independence is worth the duplicated runtime.
== quiz
? What keeps zone assets from colliding?
+ assetPrefix
- generateMetadata
- cacheLife
= Each app serves files under its own prefix.
? What does a rewrite do to the browser's URL?
+ Leaves it unchanged
- Changes it to the destination
- Removes the path
= A redirect would change it.
? When are multiple zones justified?
+ When teams need independent releases of separate areas
- For every new page
- To avoid writing tests
= They add operational cost.
