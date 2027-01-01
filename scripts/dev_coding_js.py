"""JavaScript, Node.js and React topic labs.  Tests run as async functions; `m` is the learner's module.exports."""
from dev_coding_common import add

add("javascript", "js-iterator-paged-results", "medium", "Fetch Only the Pages You Need",
    ticket="The CMDB export script downloads every page before it looks at the first record.",
    task="Write the async generator records(fetchPage): call fetchPage(n) from n = 1; each returns {items, next} and next is null on the last page. Yield items one by one and fetch the next page only when the caller asks for more. Export it with module.exports = { records }.",
    starter="""
    async function* records(fetchPage) {
      const first = await fetchPage(1);
      yield first.items;
    }
    module.exports = { records };
    """,
    solution="""
    async function* records(fetchPage) {
      let n = 1;
      while (n !== null) {
        const page = await fetchPage(n);
        yield* page.items;
        n = page.next;
      }
    }
    module.exports = { records };
    """,
    prelude="""
    const calls = [];
    const pages = { 1: { items: ['a', 'b'], next: 2 }, 2: { items: [], next: 3 }, 3: { items: ['c'], next: null } };
    const fetchPage = async (n) => { calls.push(n); return pages[n]; };
    """,
    visible=[("all records in order", "const out = [];\nfor await (const r of m.records(fetchPage)) out.push(r);\neq(out, ['a', 'b', 'c']);")],
    hidden=[("lazy", "for await (const r of m.records(fetchPage)) break;\neq(calls, [1]);"), ("empty page in the middle", "const it = m.records(fetchPage);\nawait it.next(); await it.next(); await it.next();\neq(calls, [1, 2, 3]);")],
    hints=["A generator pauses at each yield. It fetches the next page only when the caller asks for more.", "yield* yields the elements of an array one by one.", "Loop while next is not null. Yield the items of each page before following the link.", "Fetch inside the loop, after the items of the previous page were consumed."],
    learn=["Async generators and lazy iteration"])

add("javascript", "js-abortcontroller-timeout", "medium", "Give Up on a Hung Health Check",
    ticket="One health check that never answers stalls the whole monitoring run.",
    task="Write checkWithTimeout(check, ms): create an AbortController, call check(signal), and abort the signal after ms. Resolve with the result; if time runs out reject with an Error whose message is 'timeout'. Always clear the timer. Export it.",
    starter="""
    async function checkWithTimeout(check, ms) {
      return check();
    }
    module.exports = { checkWithTimeout };
    """,
    solution="""
    async function checkWithTimeout(check, ms) {
      const controller = new AbortController();
      let timer;
      const limit = new Promise((_, reject) => {
        timer = setTimeout(() => { controller.abort(); reject(new Error('timeout')); }, ms);
      });
      try {
        return await Promise.race([check(controller.signal), limit]);
      } finally {
        clearTimeout(timer);
      }
    }
    module.exports = { checkWithTimeout };
    """,
    visible=[("fast check", "eq(await m.checkWithTimeout(async () => 'up', 500), 'up');")],
    hidden=[("slow check is aborted", "let signal;\nawait rejects(m.checkWithTimeout((s) => { signal = s; return new Promise(() => {}); }, 20), /timeout/);\nassert(signal.aborted, 'signal not aborted');"),
            ("a finished check is not aborted", "let signal;\nawait m.checkWithTimeout(async (s) => { signal = s; return 1; }, 10);\nawait new Promise((r) => setTimeout(r, 40));\nassert(signal.aborted === false, 'timer left running');"),
            ("errors pass through", "await rejects(m.checkWithTimeout(async () => { throw new Error('refused'); }, 100), /refused/);")],
    hints=["fetch accepts a signal; so does this check.", "Race the check against a promise that rejects on a timer.", "Abort in the timer callback. The request must be given the signal of that controller.", "clearTimeout in finally. Otherwise the timer stays pending after a fast reply."],
    learn=["AbortController", "Promise.race with cleanup"])

add("nodejs", "node-jwt-verify-hs256", "hard", "The API Trusts Any JWT",
    ticket="Changing the role inside a token gives admin rights on the internal API.",
    task="Write verify(token, secret, now) for HS256 JSON Web Tokens: check there are three parts, header.alg is HS256, the base64url HMAC-SHA256 of 'header.payload' equals the signature, and exp (seconds) is after now. Return the payload, or throw an Error. Export it.",
    starter="""
    function verify(token, secret, now) {
      return JSON.parse(Buffer.from(token.split('.')[1], 'base64').toString());
    }
    module.exports = { verify };
    """,
    solution="""
    const crypto = require('crypto');
    const url = (s) => s.replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
    const read = (s) => JSON.parse(Buffer.from(s.replace(/-/g, '+').replace(/_/g, '/'), 'base64').toString());

    function verify(token, secret, now) {
      const parts = token.split('.');
      if (parts.length !== 3) throw new Error('malformed');
      const [head, body, sig] = parts;
      if (read(head).alg !== 'HS256') throw new Error('algorithm');
      const want = url(crypto.createHmac('sha256', secret).update(head + '.' + body).digest('base64'));
      if (sig !== want) throw new Error('signature');
      const payload = read(body);
      if (!(payload.exp > now)) throw new Error('expired');
      return payload;
    }
    module.exports = { verify };
    """,
    prelude="""
    const c = require('crypto');
    const url = (s) => s.replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
    const part = (o) => url(Buffer.from(JSON.stringify(o)).toString('base64'));
    const make = (payload, secret = 's3cret-lab', alg = 'HS256') => {
      const head = part({ alg, typ: 'JWT' }) + '.' + part(payload);
      return head + '.' + url(c.createHmac('sha256', secret).update(head).digest('base64'));
    };
    const fails = (t) => { try { m.verify(t, 's3cret-lab', 1000); } catch (e) { return true; } return false; };
    """,
    visible=[("a good token", "eq(m.verify(make({ sub: 'kim', exp: 2000 }), 's3cret-lab', 1000).sub, 'kim');")],
    hidden=[("changed payload", "const [h, , s] = make({ sub: 'kim', exp: 2000 }).split('.');\nassert(fails(h + '.' + part({ sub: 'kim', role: 'admin', exp: 2000 }) + '.' + s));"),
            ("wrong key and none", "assert(fails(make({ exp: 2000 }, 'other')));\nassert(fails(part({ alg: 'none' }) + '.' + part({ exp: 2000 }) + '.'));"),
            ("expired or without exp", "assert(fails(make({ exp: 999 })));\nassert(fails(make({ sub: 'x' })));")],
    hints=["Decoding is not verifying. Anyone can write a payload, so check the signature first.", "Recompute the HMAC over the first two parts.", "base64url replaces + and / and drops the padding.", "Check alg, signature, then exp. Reject at the first check that fails, in that order."],
    learn=["Verifying a JWT"], limits="Write the check yourself to learn it; in production use a maintained JWT library.")

add("nodejs", "node-esm-named-exports", "easy", "Move the Config Module to ES Modules",
    ticket="The new service imports { loadConfig } and a default export from the config module, which still uses neither.",
    task="Rewrite the module with ES module syntax: a named export loadConfig(env) that returns {port, host} with port as a number (default 8080) and host default '0.0.0.0', and a default export with the object {loadConfig}.",
    starter="""
    function loadConfig(env) {
      return { port: env.PORT, host: env.HOST };
    }
    module.exports = loadConfig;
    """,
    solution="""
    export function loadConfig(env) {
      return { port: Number(env.PORT || 8080), host: env.HOST || '0.0.0.0' };
    }
    export default { loadConfig };
    """,
    visible=[("named export", "eq(m.loadConfig({ PORT: '9000', HOST: 'a' }), { port: 9000, host: 'a' });")],
    hidden=[("default export", "eq(m.default.loadConfig({}), { port: 8080, host: '0.0.0.0' });"), ("no CommonJS function export", "assert(typeof m !== 'function' && typeof m.loadConfig === 'function');")],
    hints=["ES modules use export, not module.exports.", "A module can have named exports and one default.", "Environment variables are strings. Convert them before using them as numbers or flags.", "export function loadConfig ... ; export default { loadConfig }."],
    learn=["Named and default exports"], limits="The sandbox compiles import and export to CommonJS; Node's module resolution rules (file extensions, package type) are not exercised.")

add("nodejs", "node-fastify-style-hooks", "medium", "Reject Requests Before They Reach the Handler",
    ticket="The internal API creates orders for requests with no API key and no quantity.",
    task="Write handle(request, handler): first an onRequest hook: no header 'x-api-key' equal to 'lab-key' gives {status: 401}. Then body validation: body.qty must be a positive integer, else {status: 400, field: 'qty'}. Only then await handler(body) and return {status: 201, data}. An error thrown by the handler gives {status: 500} without its message. Export it.",
    starter="""
    async function handle(request, handler) {
      return { status: 201, data: await handler(request.body) };
    }
    module.exports = { handle };
    """,
    solution="""
    async function handle(request, handler) {
      if ((request.headers || {})['x-api-key'] !== 'lab-key') return { status: 401 };
      const qty = (request.body || {}).qty;
      if (!Number.isInteger(qty) || qty < 1) return { status: 400, field: 'qty' };
      try {
        return { status: 201, data: await handler(request.body) };
      } catch (e) {
        return { status: 500 };
      }
    }
    module.exports = { handle };
    """,
    prelude="const req = (qty, key = 'lab-key') => ({ headers: { 'x-api-key': key }, body: { qty } });",
    visible=[("creates", "eq(await m.handle(req(2), async (b) => b.qty * 10), { status: 201, data: 20 });")],
    hidden=[("auth first", "let ran = 0;\neq(await m.handle(req(-1, 'no'), () => { ran++; }), { status: 401 });\neq(ran, 0);"),
            ("schema", "let ran = 0;\nfor (const q of [0, 1.5, '2', undefined]) eq(await m.handle(req(q), () => { ran++; }), { status: 400, field: 'qty' });\neq(ran, 0);"),
            ("errors are not leaked", "eq(await m.handle(req(1), async () => { throw new Error('db password'); }), { status: 500 });")],
    hints=["Order matters: who is it, is the body valid, then do the work.", "Return early from each check. A hook that has sent a reply must stop the chain.", "Number.isInteger rejects strings and fractions.", "Catch around the awaited handler. A rejected promise then becomes an error reply, not a crash."],
    learn=["Request hooks and schema validation"], limits="Fastify is not installed; the function follows its hook then validation then handler order.")

add("react", "react-server-component-data", "medium", "Keep the Database Row on the Server",
    ticket="The product page sends the whole database row, including the supplier cost, to the browser.",
    task="Write the async server component ProductPage({ id, db }): await db.find(id); when nothing is found render <p>Not found</p>; otherwise render <AddButton> with only the props id and name, inside <main> with an <h1> of the name. Export ProductPage as the default and AddButton as a named export.",
    starter="""
    export function AddButton(props) {
      return <button>Add {props.name}</button>;
    }

    export default async function ProductPage({ id, db }) {
      const row = await db.find(id);
      return <main><h1>{row.name}</h1><AddButton {...row} /></main>;
    }
    """,
    solution="""
    export function AddButton(props) {
      return <button>Add {props.name}</button>;
    }

    export default async function ProductPage({ id, db }) {
      const row = await db.find(id);
      if (!row) return <p>Not found</p>;
      return <main><h1>{row.name}</h1><AddButton id={row.id} name={row.name} /></main>;
    }
    """,
    prelude="""
    const row = { id: 7, name: 'Cable', cost: 2, supplier: 'x' };
    const db = { find: async (id) => (id === 7 ? row : null) };
    """,
    visible=[("renders the name", "const tree = await App({ id: 7, db });\nconst s = await render(tree);\nassert(s.getByRole('heading', { name: 'Cable' }));")],
    hidden=[("only two props cross to the client", "const tree = await App({ id: 7, db });\nconst button = [].concat(tree.props.children).find((c) => c.type === m.AddButton);\neq(Object.keys(button.props).sort(), ['id', 'name']);"),
            ("not found", "const tree = await App({ id: 1, db });\nconst s = await render(tree);\nassert(s.getByText('Not found'));")],
    hints=["A server component can await its data. No effect or state hook is needed on the server.", "Everything passed to a client component is sent to the browser.", "Pass the fields one by one, never the row.", "Handle a missing row before reading it. Render a not found message for it."],
    learn=["Server components and the client boundary"], limits="No server or bundler runs: the component is called on its own and its element tree inspected, as a server render would produce it.")

add("react", "react-query-cache", "hard", "Ten Widgets Send Ten Identical Requests",
    ticket="The dashboard calls the host list once per widget and never refreshes after a change.",
    task="Write createQueryCache(now) with fetch(key, fn, staleMs) and invalidate(key): concurrent fetches of one key share one call; a result is reused until staleMs have passed on now(); invalidate drops it; a failed call is not cached. Export it. App stays as it is.",
    starter="""
    export function createQueryCache(now) {
      return {
        fetch: (key, fn, staleMs) => fn(),
        invalidate: (key) => {},
      };
    }

    export default function App() {
      return <p>dashboard</p>;
    }
    """,
    solution="""
    export function createQueryCache(now) {
      const entries = new Map();
      return {
        fetch(key, fn, staleMs) {
          const hit = entries.get(key);
          if (hit && (hit.at === null || now() - hit.at < staleMs)) return hit.promise;
          const entry = { at: null };
          entry.promise = Promise.resolve().then(fn).then(
            (value) => { entry.at = now(); return value; },
            (error) => { if (entries.get(key) === entry) entries.delete(key); throw error; },
          );
          entries.set(key, entry);
          return entry.promise;
        },
        invalidate: (key) => { entries.delete(key); },
      };
    }

    export default function App() {
      return <p>dashboard</p>;
    }
    """,
    prelude="""
    let t = 0, calls = 0;
    const cache = m.createQueryCache(() => t);
    const load = async () => { calls++; return calls; };
    """,
    visible=[("concurrent calls share one request", "const [a, b] = await Promise.all([cache.fetch('hosts', load, 100), cache.fetch('hosts', load, 100)]);\neq([a, b, calls], [1, 1, 1]);")],
    hidden=[("fresh then stale", "await cache.fetch('h', load, 100); t = 99; eq(await cache.fetch('h', load, 100), 1); t = 100; eq(await cache.fetch('h', load, 100), 2);"),
            ("invalidate", "await cache.fetch('h', load, 100); cache.invalidate('h'); eq(await cache.fetch('h', load, 100), 2);"),
            ("errors are not cached", "await rejects(cache.fetch('e', async () => { throw new Error('boom'); }, 100), /boom/);\neq(await cache.fetch('e', load, 100), 1);")],
    hints=["Cache the promise, not only the value. Two callers who ask at once should share one request.", "A pending entry is never stale. Only a finished result can be too old to reuse.", "Stamp the time when the call succeeds. The age of the value starts when it arrived.", "Delete the entry when the call fails. The next caller can then try again."],
    learn=["What a server-state library caches"], limits="TanStack Query is not installed; you build the caching rules it applies.")
