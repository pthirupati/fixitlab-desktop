"""React labs outside the academy series."""


def add(lab):
    lab("react-lab-16", "Connectivity: an online status hook", """
Export useOnline(net) using useSyncExternalStore over net.isOnline() and net.subscribe(fn) (returns unsubscribe), and default
Banner({ net }) showing "Online" or role="alert" "You are offline".
""", """
import { useSyncExternalStore } from 'react';

export function useOnline(net) {
  return ⟦useSyncExternalStore(net.subscribe, net.isOnline)¦net.isOnline()⟧;
}

export default function Banner({ net }) {
  return useOnline(net) ? <p>Online</p> : <p role="alert">You are offline</p>;
}
""",
        ("follows the network", "let on = true; const fns = new Set(); const net = { isOnline: () => on, subscribe: (f) => { fns.add(f); return () => fns.delete(f); } }; const s = await render(<App net={net} />); eq(s.text(), 'Online'); await act(() => { on = false; fns.forEach((f) => f()); }); eq(s.text(s.getByRole('alert')), 'You are offline');"),
        ("unsubscribes", "const fns = new Set(); const net = { isOnline: () => true, subscribe: (f) => { fns.add(f); return () => fns.delete(f); } }; const s = await render(<App net={net} />); eq(fns.size, 1); await s.unmount(); eq(fns.size, 0);"))

    lab("react-lab-17", "Permissions: filter a navigation menu", """
Export default Nav({ items, permissions }) where items are { label, href, needs?, children? }. Render nested lists of links, showing an
item only if it needs nothing or the permission is held; a group with children disappears when none of them is visible.
""", """
function visible(items, permissions) {
  return items
    .filter((i) => ⟦!i.needs || permissions.includes(i.needs)¦true⟧)
    .map((i) => (i.children ? { ...i, children: visible(i.children, permissions) } : i))
    .filter((i) => ⟦!i.children || i.children.length > 0¦true⟧);
}

const List = ({ items }) => (
  <ul>
    {items.map((i) => (
      <li key={i.label}>
        {i.children ? <span>{i.label}</span> : <a href={i.href}>{i.label}</a>}
        {i.children && ⟦<List items={i.children} />¦null⟧}
      </li>
    ))}
  </ul>
);

export default function Nav({ items, permissions }) {
  return <nav><List items={visible(items, permissions)} /></nav>;
}
""",
        ("hides what is not allowed", "const items = [{ label: 'Home', href: '/' }, { label: 'Admin', children: [{ label: 'Users', href: '/u', needs: 'users' }] }, { label: 'Billing', href: '/b', needs: 'billing' }]; const s = await render(<App items={items} permissions={[]} />); eq(s.getAllByRole('link').map((e) => s.text(e)), ['Home']); eq(s.queryByText('Admin'), null);"),
        ("shows nested items", "const items = [{ label: 'Admin', children: [{ label: 'Users', href: '/u', needs: 'users' }, { label: 'Keys', href: '/k', needs: 'keys' }] }]; const s = await render(<App items={items} permissions={['users']} />); assert(s.getByText('Admin')); eq(s.getAllByRole('link').map((e) => e.props.href), ['/u']);"))

    lab("react-lab-18", "Performance: a stable callback that sees fresh state", """
Export useStableCallback(fn): returns a function whose identity never changes but which always calls the newest fn. Default
Sender({ onSend, onChild }) has an input "Message" and a memoized SendButton (calls onChild on render) that sends the current text.
""", """
import { memo, useCallback, useRef, useState } from 'react';

export function useStableCallback(fn) {
  const ref = useRef(fn);
  ⟦ref.current = fn;⟧
  return useCallback((...args) => ⟦ref.current(...args)¦fn(...args)⟧, []);
}

const SendButton = memo(function SendButton({ onClick, onChild }) {
  onChild();
  return <button onClick={onClick}>Send</button>;
});

export default function Sender({ onSend, onChild }) {
  const [text, setText] = useState('');
  const send = useStableCallback(() => onSend(text));
  return (
    <div>
      <label htmlFor="m">Message</label>
      <input id="m" value={text} onChange={(e) => setText(e.target.value)} />
      <SendButton onClick={send} onChild={onChild} />
    </div>
  );
}
""",
        ("sends the latest text", "const got = []; const s = await render(<App onSend={(t) => got.push(t)} onChild={() => {}} />); await change(s.getByLabelText('Message'), 'hi'); await click(s.getByText('Send')); eq(got, ['hi']);"),
        ("button renders once", "let n = 0; const onChild = () => n++; const s = await render(<App onSend={() => {}} onChild={onChild} />); await change(s.getByLabelText('Message'), 'a'); await change(s.getByLabelText('Message'), 'ab'); eq(n, 1);"))

    lab("react-lab-19", "Logging: wrap a reducer with change logging", """
Export withLogging(reducer, log): a reducer that calls log(action.type, prev, next) only when the state actually changed, and default
Toggle({ log }) using useReducer with it; buttons "On" and "Off" and the text "on" or "off".
""", """
import { useReducer } from 'react';

export const withLogging = (reducer, log) => (state, action) => {
  const next = reducer(state, action);
  ⟦if (next !== state) log(action.type, state, next);⟧
  return next;
};

const power = (state, action) => (action.type === 'on' ? true : action.type === 'off' ? false : state);

export default function Toggle({ log }) {
  const [on, dispatch] = useReducer(⟦withLogging(power, log)¦power⟧, false);
  return (
    <div>
      <p>{on ? 'on' : 'off'}</p>
      <button onClick={() => dispatch({ type: 'on' })}>On</button>
      <button onClick={() => dispatch({ type: 'off' })}>Off</button>
    </div>
  );
}
""",
        ("logs real changes", "const got = []; const s = await render(<App log={(...a) => got.push(a)} />); await click(s.getByText('On')); assert(s.getByText('on')); eq(got[got.length - 1], ['on', false, true]);"),
        ("skips no-ops", "const got = []; const r = m.withLogging((s, a) => (a.type === 'inc' ? s + 1 : s), (t) => got.push(t)); eq(r(1, { type: 'noop' }), 1); eq(r(1, { type: 'inc' }), 2); eq(got, ['inc']);"))

    lab("react-lab-20", "Backups: autosave a form draft", """
Export useDraft(storage, key, initial) returning [value, set, clear]: restores JSON from storage, saves 50 ms after the last change and
clear() removes it. Default Editor({ storage }) has an input "Title" and "Publish" which clears the draft and empties the field.
""", """
import { useState, useEffect } from 'react';

export function useDraft(storage, key, initial) {
  const [value, set] = useState(() => {
    const saved = storage.getItem(key);
    return saved === null ? initial : ⟦JSON.parse(saved)¦saved⟧;
  });
  useEffect(() => {
    if (value === initial) return undefined;
    const id = setTimeout(() => storage.setItem(key, JSON.stringify(value)), 50);
    ⟦return () => clearTimeout(id);⟧
  }, [value]);
  const clear = () => {
    ⟦storage.removeItem(key);⟧
    set(initial);
  };
  return [value, set, clear];
}

export default function Editor({ storage }) {
  const [title, setTitle, clear] = useDraft(storage, 'title', '');
  return (
    <div>
      <label htmlFor="t">Title</label>
      <input id="t" value={title} onChange={(e) => setTitle(e.target.value)} />
      <button onClick={clear}>Publish</button>
    </div>
  );
}
""",
        ("saves after a pause, once", "let writes = 0; const data = {}; const storage = { getItem: (k) => data[k] ?? null, setItem: (k, v) => { writes++; data[k] = v; }, removeItem: (k) => { delete data[k]; } }; const s = await render(<App storage={storage} />); await change(s.getByLabelText('Title'), 'a'); await change(s.getByLabelText('Title'), 'ab'); await wait(120); eq([writes, data.title], [1, '\"ab\"']);"),
        ("restores and clears", "const data = { title: '\"old\"' }; const storage = { getItem: (k) => data[k] ?? null, setItem: (k, v) => { data[k] = v; }, removeItem: (k) => { delete data[k]; } }; const s = await render(<App storage={storage} />); eq(s.getByLabelText('Title').props.value, 'old'); await click(s.getByText('Publish')); await wait(80); eq(s.getByLabelText('Title').props.value, ''); eq('title' in data, false);"))

    lab("react-lab-21", "Clustering: group nearby map markers", """
Export default Markers({ points, cell }) grouping points { x, y } by the grid cell floor(x/cell), floor(y/cell). Render one <li> per
group: "1 marker" alone or "<n> markers", sorted by size, largest first. Recompute only when points or cell change.
""", """
import { useMemo } from 'react';

export default function Markers({ points, cell }) {
  const groups = useMemo(() => {
    const map = new Map();
    for (const p of points) {
      const key = ⟦Math.floor(p.x / cell) + ',' + Math.floor(p.y / cell)¦p.x + ',' + p.y⟧;
      map.set(key, (map.get(key) || 0) + 1);
    }
    return [...map].sort((a, b) => ⟦b[1] - a[1]¦0⟧);
  }, [points, ⟦cell¦⟧]);
  return <ul>{groups.map(([key, n]) => <li key={key}>{n === 1 ? '1 marker' : n + ' markers'}</li>)}</ul>;
}
""",
        ("groups by cell", "const points = [{ x: 1, y: 1 }, { x: 25, y: 3 }, { x: 8, y: 9 }, { x: 29, y: 1 }, { x: 22, y: 8 }]; const s = await render(<App points={points} cell={10} />); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['3 markers', '2 markers']);"),
        ("zoom changes the grouping", "const points = [{ x: 1, y: 1 }, { x: 8, y: 8 }]; const s = await render(<App points={points} cell={10} />); eq(s.text(), '2 markers'); await s.rerender(<App points={points} cell={5} />); eq(s.getAllByRole('listitem').length, 2);"))

    lab("react-lab-22", "Networking: merge infinite scroll pages", """
Export default Feed({ fetchPage }) where fetchPage(cursor) resolves to { items: [{ id }], next } (next null at the end). Load the first
page on mount; "More" appends the next page without duplicate ids and disappears at the end. Ignore clicks while loading.
""", """
import { useState, useEffect, useRef } from 'react';

export default function Feed({ fetchPage }) {
  const [items, setItems] = useState([]);
  const [next, setNext] = useState(null);
  const busy = useRef(false);
  const load = async (cursor) => {
    ⟦if (busy.current) return;⟧
    busy.current = true;
    const page = await fetchPage(cursor);
    setItems((all) => ⟦[...all, ...page.items.filter((i) => !all.some((a) => a.id === i.id))]¦[...all, ...page.items]⟧);
    setNext(page.next);
    busy.current = false;
  };
  useEffect(() => { load(null); }, []);
  return (
    <div>
      <ul>{items.map((i) => <li key={i.id}>item {i.id}</li>)}</ul>
      {⟦next && <button onClick={() => load(next)}>More</button>¦<button onClick={() => load(next)}>More</button>⟧}
    </div>
  );
}
""",
        ("appends without duplicates", "const pages = { null: { items: [{ id: 1 }, { id: 2 }], next: 'b' }, b: { items: [{ id: 2 }, { id: 3 }], next: null } }; const s = await render(<App fetchPage={async (c) => pages[c]} />); await waitFor(() => assert(s.getByText('More'))); await click(s.getByText('More')); await waitFor(() => eq(s.getAllByRole('listitem').length, 3)); eq(s.queryByText('More'), null); eq(warnings, []);"),
        ("one request per page", "const calls = []; let done; const fetchPage = (c) => { calls.push(c); return c === null ? Promise.resolve({ items: [], next: 'b' }) : new Promise((r) => { done = r; }); }; const s = await render(<App fetchPage={fetchPage} />); await waitFor(() => assert(s.getByText('More'))); await click(s.getByText('More')); await click(s.getByText('More')); eq(calls, [null, 'b']); await act(() => done({ items: [], next: null }));"))

    lab("react-lab-23", "Storage: state persisted to storage", """
Export usePersisted(storage, key, initial) behaving like useState (including updater functions) and writing every new value as JSON; a
throwing setItem (quota) must not break the app. Default Visits({ storage }) shows "Visits: N" with an "Add" button.
""", """
import { useState, useEffect } from 'react';

export function usePersisted(storage, key, initial) {
  const [value, setValue] = useState(() => {
    const raw = storage.getItem(key);
    return raw === null ? initial : JSON.parse(raw);
  });
  useEffect(() => {
    ⟦try {
      storage.setItem(key, JSON.stringify(value));
    } catch {
      // storage is full or blocked: keep working in memory
    }¦storage.setItem(key, JSON.stringify(value));⟧
  }, [⟦value¦⟧]);
  return [value, setValue];
}

export default function Visits({ storage }) {
  const [n, setN] = usePersisted(storage, 'visits', 0);
  return <div><p>Visits: {n}</p><button onClick={() => setN(⟦(v) => v + 1¦n⟧)}>Add</button></div>;
}
""",
        ("persists updates", "const data = { visits: '4' }; const storage = { getItem: (k) => data[k] ?? null, setItem: (k, v) => { data[k] = v; } }; const s = await render(<App storage={storage} />); await click(s.getByText('Add')); assert(s.getByText('Visits: 5')); eq(data.visits, '5');"),
        ("survives a full disk", "const storage = { getItem: () => null, setItem: () => { throw new Error('QuotaExceededError'); } }; const s = await render(<App storage={storage} />); await click(s.getByText('Add')); assert(s.getByText('Visits: 1'));"))

    lab("react-lab-24", "Authentication: a sign-in state reducer", """
Export reducer over { status: 'out'|'pending'|'in', user, error } with actions start, success { user }, failure { error }, logout.
Default Auth({ login }) has a "Sign in" button: shows "Signing in", then "Hello <name>" with "Sign out", or the error in role="alert".
""", """
import { useReducer } from 'react';

const out = { status: 'out', user: null, error: null };

export function reducer(state, action) {
  switch (action.type) {
    case 'start':
      return { ...out, status: 'pending' };
    case 'success':
      return ⟦state.status === 'pending' ? { status: 'in', user: action.user, error: null } : state¦{ status: 'in', user: action.user, error: null }⟧;
    case 'failure':
      return ⟦{ ...out, error: action.error }¦state⟧;
    case 'logout':
      return ⟦out¦{ ...state, status: 'out' }⟧;
    default:
      return state;
  }
}

export default function Auth({ login }) {
  const [state, dispatch] = useReducer(reducer, out);
  const signIn = () => {
    dispatch({ type: 'start' });
    login().then((user) => dispatch({ type: 'success', user }), (e) => dispatch({ type: 'failure', error: e.message }));
  };
  if (state.status === 'pending') return <p>Signing in</p>;
  if (state.status === 'in') return <div><p>Hello {state.user.name}</p><button onClick={() => dispatch({ type: 'logout' })}>Sign out</button></div>;
  return <div>{state.error && <p role="alert">{state.error}</p>}<button onClick={signIn}>Sign in</button></div>;
}
""",
        ("signs in and out", "const s = await render(<App login={async () => ({ name: 'Ada' })} />); await click(s.getByText('Sign in')); await waitFor(() => assert(s.getByText('Hello Ada'))); await click(s.getByText('Sign out')); assert(s.getByText('Sign in'));"),
        ("failure and late success", "const s = await render(<App login={async () => { throw new Error('wrong password'); }} />); await click(s.getByText('Sign in')); await waitFor(() => eq(s.text(s.getByRole('alert')), 'wrong password')); const out = { status: 'out', user: null, error: null }; eq(m.reducer(out, { type: 'success', user: {} }), out); eq(m.reducer({ status: 'in', user: { name: 'a' }, error: null }, { type: 'logout' }).user, null);"))

    lab("react-lab-25", "Scheduling: an interval with a fresh callback", """
Export useInterval(callback, delay): run the newest callback every delay ms without restarting the interval when only the callback
changes; delay null pauses. Default Ticker({ delay, step, onTick }) calls onTick(step) through it.
""", """
import { useEffect, useRef } from 'react';

export function useInterval(callback, delay) {
  const saved = useRef(callback);
  useEffect(() => {
    ⟦saved.current = callback;⟧
  });
  useEffect(() => {
    ⟦if (delay === null) return undefined;⟧
    const id = setInterval(() => saved.current(), delay);
    return () => clearInterval(id);
  }, [delay]);
}

export default function Ticker({ delay, step, onTick }) {
  useInterval(() => onTick(step), delay);
  return <p>ticking by {step}</p>;
}
""",
        ("uses the newest step", "const got = []; const onTick = (s) => got.push(s); const s = await render(<App delay={10} step={1} onTick={onTick} />); await wait(35); await s.rerender(<App delay={10} step={2} onTick={onTick} />); await wait(35); assert(got.includes(1) && got.includes(2), String(got));"),
        ("null pauses", "let n = 0; const s = await render(<App delay={null} step={1} onTick={() => n++} />); await wait(30); eq(n, 0); await s.rerender(<App delay={5} step={1} onTick={() => n++} />); await wait(30); assert(n > 1); await s.unmount(); const seen = n; await wait(20); eq(n, seen);"))

    lab("react-lab-26", "Caching: a query cache with stale entries", """
Export createCache(fetcher, staleMs, now) and useQuery(cache, key): show cached data at once, and refetch in the background when it is
older than staleMs. Default View({ cache, id }) shows "Loading" or the data.
""", """
import { useState, useEffect } from 'react';

export function createCache(fetcher, staleMs, now = Date.now) {
  const entries = new Map();
  return {
    peek: (key) => entries.get(key),
    async load(key) {
      const hit = entries.get(key);
      if (hit && ⟦now() - hit.at < staleMs¦true⟧) return hit.data;
      const data = await fetcher(key);
      ⟦entries.set(key, { data, at: now() });⟧
      return data;
    },
  };
}

export function useQuery(cache, key) {
  const [, force] = useState(0);
  useEffect(() => {
    cache.load(key).then(() => force((n) => n + 1));
  }, [cache, key]);
  return ⟦cache.peek(key)?.data¦undefined⟧;
}

export default function View({ cache, id }) {
  const data = useQuery(cache, id);
  return <p>{data ?? 'Loading'}</p>;
}
""",
        ("caches fresh data", "let calls = 0; const cache = m.createCache(async (k) => { calls++; return k + ':' + calls; }, 1000, () => 0); const a = await render(<App cache={cache} id=\"x\" />); await waitFor(() => eq(a.text(), 'x:1')); const b = await render(<App cache={cache} id=\"x\" />); eq(b.text(), 'x:1'); await wait(10); eq(calls, 1);"),
        ("shows stale then refreshes", "let t = 0, calls = 0, done; const cache = m.createCache(() => (++calls === 1 ? Promise.resolve('old') : new Promise((r) => { done = r; })), 100, () => t); const a = await render(<App cache={cache} id=\"k\" />); await waitFor(() => eq(a.text(), 'old')); t = 500; const b = await render(<App cache={cache} id=\"k\" />); eq(b.text(), 'old'); await act(() => done('new')); await waitFor(() => eq(b.text(), 'new'));"))

    lab("react-lab-27", "Replication: swap temporary ids for server ids", """
Export default Comments({ save }) with input "Comment" and "Post". Show the comment at once with "(sending)", then replace its temporary
id with save(text)'s { id } and drop "(sending)". A failed save removes it and shows role="alert" "Could not post".
""", """
import { useState, useRef } from 'react';

export default function Comments({ save }) {
  const [list, setList] = useState([]);
  const [text, setText] = useState('');
  const [failed, setFailed] = useState(false);
  const temp = useRef(0);
  const post = async (e) => {
    e.preventDefault();
    const id = 'tmp' + ++temp.current;
    ⟦setList((l) => [...l, { id, text, pending: true }]);⟧
    setText('');
    setFailed(false);
    try {
      const saved = await save(text);
      setList((l) => l.map((c) => (c.id === id ? ⟦{ ...c, id: saved.id, pending: false }¦c⟧ : c)));
    } catch {
      ⟦setList((l) => l.filter((c) => c.id !== id));⟧
      setFailed(true);
    }
  };
  return (
    <form onSubmit={post}>
      <label htmlFor="c">Comment</label>
      <input id="c" value={text} onChange={(e) => setText(e.target.value)} />
      <button>Post</button>
      <ul>{list.map((c) => <li key={c.id} data-testid={c.id}>{c.text}{c.pending ? ' (sending)' : ''}</li>)}</ul>
      {failed && <p role="alert">Could not post</p>}
    </form>
  );
}
""",
        ("optimistic then confirmed", "let done; const s = await render(<App save={() => new Promise((r) => { done = r; })} />); await change(s.getByLabelText('Comment'), 'hi'); await click(s.getByText('Post')); eq(s.text(s.getByTestId('tmp1')), 'hi (sending)'); await act(() => done({ id: 's9' })); await waitFor(() => eq(s.text(s.getByTestId('s9')), 'hi'));"),
        ("failure is removed", "const s = await render(<App save={async () => { throw new Error('x'); }} />); await change(s.getByLabelText('Comment'), 'no'); await click(s.getByText('Post')); await waitFor(() => assert(s.getByRole('alert'))); eq(s.all('li').length, 0);"))

    lab("react-lab-28", "Connectivity: a reconnecting socket", """
Export default Live({ connect, baseDelay = 10 }) where connect(handlers) returns { close }. handlers.open() shows "connected";
handlers.drop() shows "reconnecting" and connects again after baseDelay * 2^(failures-1) ms. open resets the failure count. Close on
unmount.
""", """
import { useState, useEffect } from 'react';

export default function Live({ connect, baseDelay = 10 }) {
  const [status, setStatus] = useState('connecting');
  useEffect(() => {
    let socket, timer, failures = 0, stopped = false;
    const start = () => {
      socket = connect({
        open: () => {
          ⟦failures = 0;⟧
          setStatus('connected');
        },
        drop: () => {
          if (stopped) return;
          setStatus('reconnecting');
          failures++;
          timer = setTimeout(start, ⟦baseDelay * 2 ** (failures - 1)¦baseDelay⟧);
        },
      });
    };
    start();
    return () => {
      ⟦stopped = true;
      clearTimeout(timer);
      socket.close();⟧
    };
  }, [connect, baseDelay]);
  return <p>{status}</p>;
}
""",
        ("backs off and resets", "const times = []; let h; const connect = (x) => { h = x; times.push(Date.now()); return { close() {} }; }; const s = await render(<App connect={connect} baseDelay={60} />); await act(() => h.open()); eq(s.text(), 'connected'); await act(() => h.drop()); eq(s.text(), 'reconnecting'); await waitFor(() => eq(times.length, 2)); let mark = Date.now(); await act(() => h.drop()); await waitFor(() => eq(times.length, 3)); assert(times[2] - mark >= 90, 'second delay should double'); await act(() => h.open()); eq(s.text(), 'connected');"),
        ("closes and stops on unmount", "let h, n = 0, closed = 0; const connect = (x) => { h = x; n++; return { close: () => closed++ }; }; const s = await render(<App connect={connect} baseDelay={250} />); await act(() => h.drop()); await s.unmount(); await wait(500); eq([n, closed], [1, 1]);"))

    lab("react-lab-29", "Permissions: decide how each field renders", """
Export default Form({ fields, role }) where fields are { name, label, value, read: [roles], write: [roles] }. A role that can write gets
an enabled input, one that can only read gets a disabled input, anyone else sees no field at all.
""", """
function access(field, role) {
  if (field.write.includes(role)) return 'write';
  return ⟦field.read.includes(role) ? 'read' : 'none'¦'read'⟧;
}

export default function Form({ fields, role }) {
  return (
    <form>
      {fields.map((f) => {
        const mode = access(f, role);
        ⟦if (mode === 'none') return null;⟧
        return <label key={f.name}>{f.label}<input name={f.name} defaultValue={f.value} disabled={⟦mode !== 'write'¦false⟧} /></label>;
      })}
    </form>
  );
}
""",
        ("editor and viewer", "const fields = [{ name: 'n', label: 'Name', value: 'a', read: ['viewer'], write: ['admin'] }, { name: 's', label: 'Salary', value: '1', read: [], write: ['admin'] }]; const s = await render(<App fields={fields} role=\"viewer\" />); eq(s.all('input').length, 1); eq(s.getByLabelText('Name').props.disabled, true); await s.rerender(<App fields={fields} role=\"admin\" />); eq(s.all('input').map((i) => i.props.disabled), [false, false]);"),
        ("unknown role sees nothing", "const fields = [{ name: 'n', label: 'N', value: '', read: ['v'], write: ['a'] }]; const s = await render(<App fields={fields} role=\"guest\" />); eq(s.all('input').length, 0);"))

    lab("react-lab-30", "Performance: window a list with variable heights", """
Export default VirtualList({ rows, height }) where rows are { id, h }. Keep scroll position in state (onScroll gives
e.currentTarget.scrollTop, read it from e.target) and render only rows that intersect the window, inside a spacer of the total height,
each absolutely placed with style top.
""", """
import { useState } from 'react';

export default function VirtualList({ rows, height }) {
  const [top, setTop] = useState(0);
  let y = 0;
  const placed = rows.map((r) => {
    const at = y;
    ⟦y += r.h;⟧
    return { ...r, at };
  });
  const shown = placed.filter((r) => ⟦r.at + r.h > top && r.at < top + height¦true⟧);
  return (
    <div data-testid="scroller" style={{ height, overflow: 'auto' }} onScroll={(e) => setTop(⟦e.target.scrollTop¦0⟧)}>
      <div data-testid="spacer" style={{ height: y, position: 'relative' }}>
        {shown.map((r) => <div key={r.id} className="row" style={{ position: 'absolute', top: r.at }}>{r.id}</div>)}
      </div>
    </div>
  );
}
""",
        ("renders only the window", "const rows = Array.from({ length: 100 }, (_, i) => ({ id: i, h: i % 2 ? 30 : 10 })); const s = await render(<App rows={rows} height={50} />); const ids = () => s.all('div').filter((d) => d.props.className === 'row').map((d) => Number(s.text(d))); eq(ids(), [0, 1, 2]); eq(s.getByTestId('spacer').props.style.height, 2000);"),
        ("follows scrolling", "const rows = Array.from({ length: 100 }, (_, i) => ({ id: i, h: 20 })); const s = await render(<App rows={rows} height={40} />); const box = s.getByTestId('scroller'); await act(() => box.props.onScroll({ target: { scrollTop: 210 } })); const shown = s.all('div').filter((d) => d.props.className === 'row'); eq(shown.map((d) => Number(s.text(d))), [10, 11, 12]); eq(shown[0].props.style.top, 200);"))

    lab("react-lab-31", "Logging: count each page view once", """
Export default App({ page, track }) wrapped in <StrictMode> by the tests. Call track(page) exactly once per page shown, even though
StrictMode runs effects twice on mount. Remember the last page tracked in a ref.
""", """
import { useEffect, useRef } from 'react';

export default function App({ page, track }) {
  const last = useRef(null);
  useEffect(() => {
    ⟦if (last.current === page) return;
    last.current = page;⟧
    track(page);
  }, [⟦page, track¦⟧]);
  return <h1>{page}</h1>;
}
""",
        ("once under StrictMode", "const got = []; await render(<React.StrictMode><App page=\"home\" track={(p) => got.push(p)} /></React.StrictMode>); eq(got, ['home']);"),
        ("once per change", "const got = []; const track = (p) => got.push(p); const el = (p) => <React.StrictMode><App page={p} track={track} /></React.StrictMode>; const s = await render(el('a')); await s.rerender(el('a')); await s.rerender(el('b')); await s.rerender(el('a')); eq(got, ['a', 'b', 'a']);"))

    lab("react-lab-32", "Backups: delete with a time-limited undo", """
Export default Files({ names, remove, graceMs = 100 }). "Delete <name>" hides it and shows "Undo <name>". After graceMs call
remove(name) once; Undo cancels and shows the file again. Unmounting commits nothing.
""", """
import { useState, useRef, useEffect } from 'react';

export default function Files({ names, remove, graceMs = 100 }) {
  const [hidden, setHidden] = useState([]);
  const timers = useRef(new Map());
  useEffect(() => () => ⟦timers.current.forEach(clearTimeout)¦undefined⟧, []);
  const del = (name) => {
    setHidden((h) => [...h, name]);
    ⟦timers.current.set(name, setTimeout(() => remove(name), graceMs));¦remove(name);⟧
  };
  const undo = (name) => {
    ⟦clearTimeout(timers.current.get(name));⟧
    setHidden((h) => h.filter((n) => n !== name));
  };
  return (
    <ul>
      {names.map((n) => (
        <li key={n}>
          {hidden.includes(n)
            ? <button onClick={() => undo(n)}>Undo {n}</button>
            : <span>{n}<button onClick={() => del(n)}>Delete {n}</button></span>}
        </li>
      ))}
    </ul>
  );
}
""",
        ("commits after the grace period", "const gone = []; const s = await render(<App names={['a']} remove={(n) => gone.push(n)} graceMs={300} />); await click(s.getByRole('button', { name: /Delete ?a/ })); eq(gone, []); await wait(600); eq(gone, ['a']);"),
        ("undo and unmount cancel", "const gone = []; const s = await render(<App names={['a', 'b']} remove={(n) => gone.push(n)} graceMs={300} />); await click(s.getByRole('button', { name: /Delete ?a/ })); await click(s.getByRole('button', { name: /Undo ?a/ })); assert(s.getByRole('button', { name: /Delete ?a/ })); await click(s.getByRole('button', { name: /Delete ?b/ })); await s.unmount(); await wait(600); eq(gone, []);"))

    lab("react-lab-33", "Clustering: group chat messages by sender", """
Export default Chat({ messages }) with messages { id, from, text, at (minutes) }. Consecutive messages from one sender within 5 minutes
of the previous one form a group: a <section aria-label="<from>"> with the name once in <h3> and each text in <p>.
""", """
export default function Chat({ messages }) {
  const groups = [];
  let previous = null;
  for (const msg of messages) {
    if (⟦previous && previous.from === msg.from && msg.at - previous.at <= 5¦previous && previous.from === msg.from⟧) {
      groups[groups.length - 1].push(msg);
    } else groups.push([msg]);
    ⟦previous = msg;⟧
  }
  return (
    <div>
      {groups.map((g) => (
        <section key={⟦g[0].id¦g[0].from⟧} aria-label={g[0].from}>
          <h3>{g[0].from}</h3>
          {g.map((x) => <p key={x.id}>{x.text}</p>)}
        </section>
      ))}
    </div>
  );
}
""",
        ("groups consecutive messages", "const msgs = [{ id: 1, from: 'a', text: '1', at: 0 }, { id: 2, from: 'a', text: '2', at: 4 }, { id: 3, from: 'b', text: '3', at: 5 }, { id: 4, from: 'a', text: '4', at: 6 }]; const s = await render(<App messages={msgs} />); eq(s.all('section').map((x) => x.props['aria-label']), ['a', 'b', 'a']); eq(s.all('h3').length, 3); eq(warnings, []);"),
        ("a long pause starts a new group", "const msgs = [{ id: 1, from: 'a', text: '1', at: 0 }, { id: 2, from: 'a', text: '2', at: 4 }, { id: 3, from: 'a', text: '3', at: 9 }, { id: 4, from: 'a', text: '4', at: 20 }]; const s = await render(<App messages={msgs} />); eq(s.all('section').map((x) => x.findAll((n) => n.type === 'p').length), [3, 1]);"))

    lab("react-lab-34", "Networking: serialize filters into the URL", """
Export default Filters({ initialSearch, onChange }). Input "Query", checkbox "In stock", select "Sort" (price, name). Keep them in
sync with a query string: empty/false/default values are left out, and onChange receives the new string (e.g. "q=ink&stock=1").
""", """
import { useState } from 'react';

export default function Filters({ initialSearch = '', onChange }) {
  const [params, setParams] = useState(() => new URLSearchParams(initialSearch).toString());
  const read = new URLSearchParams(params);
  const set = (key, value) => {
    const next = new URLSearchParams(params);
    ⟦if (value) next.set(key, value);
    else next.delete(key);¦next.set(key, value);⟧
    setParams(next.toString());
    ⟦onChange(next.toString());⟧
  };
  return (
    <div>
      <label>Query<input value={read.get('q') || ''} onChange={(e) => set('q', e.target.value)} /></label>
      <label>In stock<input type="checkbox" checked={⟦read.get('stock') === '1'¦false⟧} onChange={(e) => set('stock', e.target.checked ? '1' : '')} /></label>
      <label htmlFor="sort">Sort</label>
      <select id="sort" value={read.get('sort') || 'price'} onChange={(e) => set('sort', e.target.value === 'price' ? '' : e.target.value)}>
        <option value="price">Price</option>
        <option value="name">Name</option>
      </select>
    </div>
  );
}
""",
        ("reads the initial string", "const s = await render(<App initialSearch=\"?q=a%20b&stock=1&sort=name\" onChange={() => {}} />); eq(s.getByLabelText('Query').props.value, 'a b'); eq(s.getByLabelText('In stock').props.checked, true); eq(s.getByLabelText('Sort').props.value, 'name');"),
        ("writes only what matters", "const got = []; const s = await render(<App onChange={(q) => got.push(q)} />); await change(s.getByLabelText('Query'), 'ink'); await click(s.getByLabelText('In stock')); await change(s.getByLabelText('Sort'), 'price'); await change(s.getByLabelText('Query'), ''); eq(got, ['q=ink', 'q=ink&stock=1', 'q=ink&stock=1', 'stock=1']);"))

    lab("react-lab-35", "Storage: persist only what is safe", """
Export default Session({ storage }) with inputs "Theme", "Token" and a "Save" button. Store only { theme } (never the token) under
"session", and restore the theme on mount, ignoring any token someone put in storage.
""", """
import { useState } from 'react';

export default function Session({ storage }) {
  const [theme, setTheme] = useState(() => JSON.parse(storage.getItem('session') || '{}').theme || '');
  const [token, setToken] = useState('');
  const save = () => storage.setItem('session', JSON.stringify(⟦{ theme }¦{ theme, token }⟧));
  return (
    <div>
      <label htmlFor="th">Theme</label>
      <input id="th" value={theme} onChange={(e) => setTheme(e.target.value)} />
      <label htmlFor="tk">Token</label>
      <input id="tk" type="password" value={token} onChange={(e) => setToken(e.target.value)} />
      <button onClick={save}>Save</button>
    </div>
  );
}
""",
        ("never writes the token", "const data = {}; const storage = { getItem: (k) => data[k] ?? null, setItem: (k, v) => { data[k] = v; } }; const s = await render(<App storage={storage} />); await change(s.getByLabelText('Theme'), 'dark'); await change(s.getByLabelText('Token'), 'abc123'); await click(s.getByText('Save')); eq(JSON.parse(data.session), { theme: 'dark' });"),
        ("restores the theme only", "const storage = { getItem: () => '{\"theme\":\"blue\",\"token\":\"evil\"}', setItem() {} }; const s = await render(<App storage={storage} />); eq(s.getByLabelText('Theme').props.value, 'blue'); eq(s.getByLabelText('Token').props.value, '');"))

    lab("react-lab-36", "Authentication: refresh an expired token once", """
Export createClient(send, refresh): client.get(url) calls send(url, token); on { status: 401 } it refreshes the token and retries once.
Concurrent 401s share one refresh. Default Profile({ client }) shows the body of get('/me').
""", """
import { useState, useEffect } from 'react';

export function createClient(send, refresh) {
  let token = 'old';
  let pending = null;
  return {
    async get(url) {
      let res = await send(url, token);
      if (res.status === 401) {
        ⟦pending = pending || refresh().finally(() => { pending = null; });
        token = await pending;¦token = await refresh();⟧
        res = ⟦await send(url, token)¦res⟧;
      }
      return res;
    },
  };
}

export default function Profile({ client }) {
  const [body, setBody] = useState('Loading');
  useEffect(() => {
    client.get('/me').then((r) => setBody(r.status === 200 ? r.body : 'Sign in again'));
  }, [client]);
  return <p>{body}</p>;
}
""",
        ("retries with the new token", "const send = async (u, t) => (t === 'new' ? { status: 200, body: 'Ada' } : { status: 401 }); const s = await render(<App client={m.createClient(send, async () => 'new')} />); await waitFor(() => eq(s.text(), 'Ada'));"),
        ("one refresh for many calls, one retry", "let refreshes = 0, sends = 0; const client = m.createClient(async (u, t) => { sends++; return t === 'new' ? { status: 200 } : { status: 401 }; }, async () => { refreshes++; return 'new'; }); await Promise.all([client.get('/a'), client.get('/b'), client.get('/c')]); eq([refreshes, sends], [1, 6]); const bad = m.createClient(async () => ({ status: 401 }), async () => 'x'); eq((await bad.get('/a')).status, 401);"))

    lab("react-lab-37", "Scheduling: coalesce updates into one frame", """
Export default Meter({ source, frame }). source.subscribe(fn) can emit many values; frame(cb) schedules cb for the next frame. Show the
latest value, updating at most once per frame: schedule a frame only when none is pending. Unsubscribe on unmount.
""", """
import { useState, useEffect } from 'react';

export default function Meter({ source, frame }) {
  const [value, setValue] = useState(0);
  useEffect(() => {
    let latest = 0;
    let scheduled = false;
    return source.subscribe((v) => {
      latest = v;
      ⟦if (scheduled) return;
      scheduled = true;⟧
      frame(() => {
        ⟦scheduled = false;⟧
        setValue(latest);
      });
    });
  }, [source, frame]);
  return <p>{value}</p>;
}
""",
        ("one frame per burst", "let push; const source = { subscribe: (f) => { push = f; return () => {}; } }; const queue = []; const frame = (cb) => queue.push(cb); const s = await render(<App source={source} frame={frame} />); await act(() => { push(1); push(2); push(3); }); eq(queue.length, 1); eq(s.text(), '0'); await act(() => queue.shift()()); eq(s.text(), '3');"),
        ("next burst schedules again", "let push; let off = false; const source = { subscribe: (f) => { push = f; return () => { off = true; }; } }; const queue = []; const s = await render(<App source={source} frame={(cb) => queue.push(cb)} />); await act(() => push(1)); await act(() => queue.shift()()); await act(() => push(7)); eq(queue.length, 1); await act(() => queue.shift()()); eq(s.text(), '7'); await s.unmount(); eq(off, true);"))

    lab("react-lab-38", "Caching: optimistic updates that roll back", """
Export default Star({ initial, save }): a button reading "Starred" or "Star" with aria-pressed. Flip at once, call save(next); when it
rejects, restore the previous value and show role="alert" "Not saved". Only the last click's failure may roll back.
""", """
import { useState, useRef } from 'react';

export default function Star({ initial = false, save }) {
  const [on, setOn] = useState(initial);
  const [error, setError] = useState(false);
  const latest = useRef(0);
  const toggle = async () => {
    const next = !on;
    const mine = ++latest.current;
    ⟦setOn(next);⟧
    setError(false);
    try {
      await save(next);
    } catch {
      if (⟦mine !== latest.current¦false⟧) return;
      ⟦setOn(!next);⟧
      setError(true);
    }
  };
  return (
    <div>
      <button aria-pressed={on} onClick={toggle}>{on ? 'Starred' : 'Star'}</button>
      {error && <p role="alert">Not saved</p>}
    </div>
  );
}
""",
        ("flips at once and rolls back", "let fail; const s = await render(<App save={() => new Promise((_, r) => { fail = r; })} />); await click(s.getByRole('button')); eq(s.getByRole('button').props['aria-pressed'], true); await act(() => fail(new Error('x'))); eq(s.getByRole('button').props['aria-pressed'], false); assert(s.getByRole('alert'));"),
        ("an old failure is ignored", "const rejects_ = []; const save = () => new Promise((ok, no) => rejects_.push(no)); const s = await render(<App save={save} />); await click(s.getByRole('button')); await click(s.getByRole('button')); await click(s.getByRole('button')); await act(() => rejects_[0](new Error('old'))); eq(s.getByRole('button').props['aria-pressed'], true); eq(s.queryByRole('alert'), null);"))

    lab("react-lab-39", "Replication: merge edits field by field", """
Export merge(base, mine, theirs) returning { value, conflicts }: take the side that changed each field; both changing it differently is
a conflict (keep mine). Default Review({ base, mine, theirs }) lists conflicts as <li> names, or "No conflicts".
""", """
export function merge(base, mine, theirs) {
  const value = {};
  const conflicts = [];
  for (const key of Object.keys({ ...base, ...mine, ...theirs })) {
    const iChanged = mine[key] !== base[key];
    const theyChanged = theirs[key] !== base[key];
    value[key] = ⟦iChanged ? mine[key] : theirs[key]¦theirs[key]⟧;
    ⟦if (iChanged && theyChanged && mine[key] !== theirs[key]) conflicts.push(key);⟧
  }
  return { value, conflicts };
}

export default function Review({ base, mine, theirs }) {
  const { conflicts } = merge(base, mine, theirs);
  ⟦if (!conflicts.length) return <p>No conflicts</p>;⟧
  return <ul>{conflicts.map((c) => <li key={c}>{c}</li>)}</ul>;
}
""",
        ("takes the changed side", "const r = m.merge({ a: 1, b: 1, c: 1 }, { a: 2, b: 1, c: 1 }, { a: 1, b: 3, c: 1 }); eq(r, { value: { a: 2, b: 3, c: 1 }, conflicts: [] }); const s = await render(<App base={{ a: 1 }} mine={{ a: 1 }} theirs={{ a: 2 }} />); eq(s.text(), 'No conflicts');"),
        ("lists conflicts", "const s = await render(<App base={{ t: 'x', n: 1, same: 0 }} mine={{ t: 'y', n: 2, same: 5 }} theirs={{ t: 'z', n: 1, same: 5 }} />); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['t']);"))

    lab("react-lab-40", "Connectivity: queue changes while offline", """
Export default Outbox({ online, send }): "Add" queues "note N". While online is true send queued notes in order one at a time and
remove each when send resolves; a failure keeps it and stops. Show "Queued: N".
""", """
import { useState, useEffect, useRef } from 'react';

export default function Outbox({ online, send }) {
  const [queue, setQueue] = useState([]);
  const count = useRef(0);
  const sending = useRef(false);
  useEffect(() => {
    if (⟦!online || !queue.length || sending.current¦!queue.length⟧) return;
    sending.current = true;
    send(queue[0]).then(() => {
      sending.current = false;
      ⟦setQueue((q) => q.slice(1));⟧
    }, () => {
      sending.current = false;
    });
  }, [online, queue, send]);
  return (
    <div>
      <button onClick={() => setQueue((q) => [...q, 'note ' + ++count.current])}>Add</button>
      <p>Queued: {queue.length}</p>
    </div>
  );
}
""",
        ("holds while offline, flushes in order", "const sent = []; const send = async (n) => sent.push(n); const s = await render(<App online={false} send={send} />); await click(s.getByText('Add')); await click(s.getByText('Add')); eq(sent, []); await s.rerender(<App online send={send} />); await waitFor(() => assert(s.getByText('Queued: 0'))); eq(sent, ['note 1', 'note 2']);"),
        ("keeps what failed", "let calls = 0; const send = async () => { calls++; throw new Error('x'); }; const s = await render(<App online send={send} />); await click(s.getByText('Add')); await wait(20); assert(s.getByText('Queued: 1')); eq(calls, 1);"))

    lab("react-lab-41", "Permissions: check abilities with wildcards", """
Export can(granted, needed) where grants look like "posts:read", "posts:*" or "*"; a grant starting with "!" denies and wins. Export
default Gate({ granted, need, children, fallback = null }) rendering children only when allowed.
""", """
const matches = (grant, needed) => grant === '*' || grant === needed || (grant.endsWith(':*') && needed.startsWith(⟦grant.slice(0, -1)¦grant.slice(0, -2)⟧));

export function can(granted, needed) {
  ⟦if (granted.some((g) => g.startsWith('!') && matches(g.slice(1), needed))) return false;⟧
  return granted.some((g) => matches(g, needed));
}

export default function Gate({ granted, need, children, fallback = null }) {
  return <>{can(granted, need) ? ⟦children¦fallback⟧ : fallback}</>;
}
""",
        ("wildcards", "eq([m.can(['posts:*'], 'posts:delete'), m.can(['posts:*'], 'postsX:delete'), m.can(['*'], 'a:b'), m.can(['posts:read'], 'posts:write')], [true, false, true, false]);"),
        ("deny wins and gate renders", "eq(m.can(['*', '!billing:*'], 'billing:read'), false); const s = await render(<App granted={['a:x']} need=\"a:x\" fallback={<i>no</i>}><b>yes</b></App>); eq(s.text(), 'yes'); await s.rerender(<App granted={[]} need=\"a:x\" fallback={<i>no</i>}><b>yes</b></App>); eq(s.text(), 'no');"))

    lab("react-lab-42", "Performance: measure with the Profiler", """
Export default Measured({ id, report, children }) wrapping children in React's Profiler. Call report(id, phase, duration) with phase
"mount" or "update" and a duration >= 0.
""", """
import { Profiler } from 'react';

export default function Measured({ id, report, children }) {
  return ⟦(
    <Profiler id={id} onRender={(name, phase, actual) => report(name, phase, actual)}>
      {children}
    </Profiler>
  )¦children⟧;
}
""",
        ("reports mount", "const got = []; const s = await render(<App id=\"list\" report={(...a) => got.push(a)}><p>x</p></App>); eq([got[0][0], got[0][1]], ['list', 'mount']); assert(got[0][2] >= 0); eq(s.text(), 'x');"),
        ("reports updates", "const got = []; const report = (...a) => got.push(a[1]); const s = await render(<App id=\"a\" report={report}><p>1</p></App>); await s.rerender(<App id=\"a\" report={report}><p>2</p></App>); eq(got, ['mount', 'update']);"))

    lab("react-lab-43", "Logging: buffer client logs and flush in batches", """
Export useLogger(send, size) returning log(line): collect lines and call send(batch) when size is reached, and send what is left when
the component unmounts. Default Clicker({ send }) logs "click N" on "Click" with size 3.
""", """
import { useRef, useEffect, useCallback } from 'react';

export function useLogger(send, size) {
  const buffer = useRef([]);
  const flush = useCallback(() => {
    if (!buffer.current.length) return;
    send(buffer.current);
    ⟦buffer.current = [];⟧
  }, [send]);
  useEffect(() => ⟦flush¦undefined⟧, [flush]);
  return (line) => {
    buffer.current.push(line);
    if (⟦buffer.current.length >= size¦true⟧) flush();
  };
}

export default function Clicker({ send }) {
  const log = useLogger(send, 3);
  const n = useRef(0);
  return <button onClick={() => log('click ' + ++n.current)}>Click</button>;
}
""",
        ("batches", "const got = []; const send = (b) => got.push(b.slice()); const s = await render(<App send={send} />); for (let i = 0; i < 4; i++) await click(s.getByText('Click')); eq(got, [['click 1', 'click 2', 'click 3']]);"),
        ("flushes the rest on unmount", "const got = []; const send = (b) => got.push(b.slice()); const s = await render(<App send={send} />); await click(s.getByText('Click')); eq(got, []); await s.unmount(); eq(got, [['click 1']]);"))

    lab("react-lab-44", "Backups: validate an imported settings file", """
Export default Import({ onImport }) with a textarea "Settings JSON" and "Import". Accept only an object with version 1, theme "light" or
"dark" and size an integer 10..24; call onImport with just those three keys, else show role="alert" with the reason.
""", """
import { useState } from 'react';

export function parse(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return { error: 'not JSON' };
  }
  ⟦if (!data || data.version !== 1) return { error: 'unsupported version' };
  if (!['light', 'dark'].includes(data.theme)) return { error: 'bad theme' };
  if (!Number.isInteger(data.size) || data.size < 10 || data.size > 24) return { error: 'bad size' };⟧
  return { value: ⟦{ version: 1, theme: data.theme, size: data.size }¦data⟧ };
}

export default function Import({ onImport }) {
  const [text, setText] = useState('');
  const [error, setError] = useState('');
  const run = () => {
    const result = parse(text);
    setError(result.error || '');
    if (result.value) onImport(result.value);
  };
  return (
    <div>
      <label htmlFor="j">Settings JSON</label>
      <textarea id="j" value={text} onChange={(e) => setText(e.target.value)} />
      <button onClick={run}>Import</button>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
""",
        ("accepts only known keys", "const got = []; const s = await render(<App onImport={(v) => got.push(v)} />); await change(s.getByLabelText('Settings JSON'), '{\"version\":1,\"theme\":\"dark\",\"size\":12,\"admin\":true}'); await click(s.getByText('Import')); eq(got, [{ version: 1, theme: 'dark', size: 12 }]);"),
        ("explains rejections", "const got = []; const s = await render(<App onImport={(v) => got.push(v)} />); for (const [text, why] of [['{', 'not JSON'], ['null', 'unsupported version'], ['{\"version\":1,\"theme\":\"red\"}', 'bad theme'], ['{\"version\":1,\"theme\":\"dark\",\"size\":99}', 'bad size']]) { await change(s.getByLabelText('Settings JSON'), text); await click(s.getByText('Import')); eq(s.text(s.getByRole('alert')), why); } eq(got, []);"))

    lab("react-lab-45", "Clustering: bucket an activity feed by day", """
Export default Activity({ events }) with events { id, at (ISO string), text }. Group by UTC day, newest day first and newest event first
inside a day: <h3>YYYY-MM-DD</h3> followed by a <ul>.
""", """
export default function Activity({ events }) {
  const days = new Map();
  for (const e of [...events].sort((a, b) => ⟦Date.parse(b.at) - Date.parse(a.at)¦0⟧)) {
    const day = ⟦new Date(e.at).toISOString().slice(0, 10)¦e.at.slice(0, 10)⟧;
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(e);
  }
  return (
    <div>
      {[...days].map(([day, list]) => (
        <section key={day}>
          <h3>{day}</h3>
          <ul>{list.map((e) => <li key={e.id}>{e.text}</li>)}</ul>
        </section>
      ))}
    </div>
  );
}
""",
        ("newest first", "const s = await render(<App events={[{ id: 1, at: '2027-01-01T10:00:00Z', text: 'a' }, { id: 2, at: '2027-01-02T09:00:00Z', text: 'b' }, { id: 3, at: '2027-01-01T12:00:00Z', text: 'c' }]} />); eq(s.all('h3').map((h) => s.text(h)), ['2027-01-02', '2027-01-01']); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['b', 'c', 'a']);"),
        ("uses the UTC day", "const s = await render(<App events={[{ id: 1, at: '2027-03-01T01:00:00+05:00', text: 'x' }]} />); eq(s.text(s.all('h3')[0]), '2027-02-28');"))

    lab("react-lab-46", "Networking: share identical in-flight requests", """
Export createDeduper(fetcher): get(key) returns the same promise while one is pending and starts afresh after it settles. Default
Pair({ get }) renders two <Name id="1"> components that each show get(id).
""", """
import { useState, useEffect } from 'react';

export function createDeduper(fetcher) {
  const pending = new Map();
  return (key) => {
    if (⟦pending.has(key)¦false⟧) return pending.get(key);
    const promise = fetcher(key).finally(() => ⟦pending.delete(key)¦null⟧);
    pending.set(key, promise);
    return promise;
  };
}

function Name({ id, get }) {
  const [name, setName] = useState('...');
  useEffect(() => {
    get(id).then(setName);
  }, [id, get]);
  return <p>{name}</p>;
}

export default function Pair({ get }) {
  return <div><Name id="1" get={get} /><Name id="1" get={get} /></div>;
}
""",
        ("one request for both", "let calls = 0; const get = m.createDeduper(async (id) => { calls++; return 'user ' + id; }); const s = await render(<App get={get} />); await waitFor(() => eq(s.getAllByText('user 1').length, 2)); eq(calls, 1);"),
        ("fetches again after settling", "let calls = 0; const get = m.createDeduper(async () => ++calls); const [a, b] = await Promise.all([get('k'), get('k')]); eq([a, b], [1, 1]); eq(await get('k'), 2); const bad = m.createDeduper(async () => { calls++; throw new Error('x'); }); await rejects(bad('k')); await rejects(bad('k')); eq(calls, 4);"))

    lab("react-lab-47", "Storage: sync state across tabs", """
Export useSynced(bus, key, initial): [value, set]. set publishes bus.post({ key, value }); messages for this key from other tabs
(bus.listen(fn) returns stop) update the value without posting again. Default Theme({ bus }) shows it with a "Dark" button.
""", """
import { useState, useEffect } from 'react';

export function useSynced(bus, key, initial) {
  const [value, setValue] = useState(initial);
  useEffect(() => ⟦bus.listen((msg) => {
    if (msg.key === key) setValue(msg.value);
  })¦undefined⟧, [bus, key]);
  const set = (next) => {
    setValue(next);
    ⟦bus.post({ key, value: next });⟧
  };
  return [value, set];
}

export default function Theme({ bus }) {
  const [theme, setTheme] = useSynced(bus, 'theme', 'light');
  return <div><p>{theme}</p><button onClick={() => setTheme('dark')}>Dark</button></div>;
}
""",
        ("posts local changes", "const sent = []; const bus = { post: (x) => sent.push(x), listen: () => () => {} }; const s = await render(<App bus={bus} />); await click(s.getByText('Dark')); eq(sent, [{ key: 'theme', value: 'dark' }]);"),
        ("applies remote ones without echo", "let emit, stopped = false; const sent = []; const bus = { post: (x) => sent.push(x), listen: (f) => { emit = f; return () => { stopped = true; }; } }; const s = await render(<App bus={bus} />); await act(() => emit({ key: 'other', value: 'x' })); eq(s.text(s.all('p')[0]), 'light'); await act(() => emit({ key: 'theme', value: 'blue' })); eq(s.text(s.all('p')[0]), 'blue'); eq(sent, []); await s.unmount(); eq(stopped, true);"))

    lab("react-lab-48", "Authentication: warn before the session expires", """
Export default Expiry({ expiresAt, now, warnMs, onExpire }). Check now() every 10 ms: within warnMs of expiry show role="alert"
"Session expires soon"; at or past expiry call onExpire once and show "Signed out".
""", """
import { useState, useEffect, useRef } from 'react';

export default function Expiry({ expiresAt, now, warnMs, onExpire }) {
  const [time, setTime] = useState(now);
  const fired = useRef(false);
  useEffect(() => {
    const id = setInterval(() => setTime(now()), 10);
    return () => clearInterval(id);
  }, [now]);
  const expired = time >= expiresAt;
  useEffect(() => {
    if (expired && ⟦!fired.current¦true⟧) {
      fired.current = true;
      onExpire();
    }
  });
  if (expired) return <p>Signed out</p>;
  return ⟦expiresAt - time <= warnMs ? <p role="alert">Session expires soon</p> : <p>Active</p>¦<p>Active</p>⟧;
}
""",
        ("warns then expires once", "let t = 0, fired = 0; const now = () => t; const s = await render(<App expiresAt={100} now={now} warnMs={30} onExpire={() => fired++} />); eq(s.text(), 'Active'); t = 80; await wait(30); eq(s.text(s.getByRole('alert')), 'Session expires soon'); t = 120; await wait(30); eq(s.text(), 'Signed out'); await s.rerender(<App expiresAt={100} now={now} warnMs={30} onExpire={() => fired++} />); eq(fired, 1);"),
        ("already expired", "let fired = 0; const s = await render(<App expiresAt={5} now={() => 9} warnMs={1} onExpire={() => fired++} />); eq(s.text(), 'Signed out'); await wait(30); eq(fired, 1);"))

    lab("react-lab-49", "Scheduling: mark updates as transitions", """
Export default Tabs({ load }) with buttons "Home" and "Reports". Reports renders a lazy component from load(). Use useTransition so the
current tab stays on screen (with "Loading..." beside the buttons) until the new one is ready, not the Suspense fallback.
""", """
import { lazy, Suspense, useState, useTransition, useMemo } from 'react';

export default function Tabs({ load }) {
  const [tab, setTab] = useState('home');
  const [pending, startTransition] = useTransition();
  const Reports = useMemo(() => lazy(load), [load]);
  const go = (next) => ⟦startTransition(() => setTab(next))¦setTab(next)⟧;
  return (
    <div>
      <button onClick={() => go('home')}>Home</button>
      <button onClick={() => go('reports')}>Reports</button>
      {⟦pending && <span>Loading...</span>⟧}
      <Suspense fallback={<p>Blank</p>}>
        {tab === 'home' ? <p>Welcome</p> : <Reports />}
      </Suspense>
    </div>
  );
}
""",
        ("keeps the old tab while loading", "let done; const load = () => new Promise((r) => { done = r; }); const s = await render(<App load={load} />); await click(s.getByText('Reports')); assert(s.getByText('Welcome')); assert(s.getByText('Loading...')); eq(s.queryByText('Blank'), null); await act(() => done({ default: () => <p>Numbers</p> })); await waitFor(() => assert(s.getByText('Numbers'))); eq(s.queryByText('Loading...'), null);"),
        ("home still works", "const s = await render(<App load={async () => ({ default: () => <p>R</p> })} />); await click(s.getByText('Reports')); await waitFor(() => assert(s.getByText('R'))); await click(s.getByText('Home')); assert(s.getByText('Welcome'));"))

    lab("react-lab-50", "Caching: invalidate queries by key prefix", """
Export createCache() with set(key, value), get(key), subscribe(fn) and invalidate(prefix) removing every key equal to it or starting
with prefix + "/". Default Count({ cache }) shows the number of entries and re-renders on change (useSyncExternalStore).
""", """
import { useSyncExternalStore } from 'react';

export function createCache() {
  let map = new Map();
  const listeners = new Set();
  const change = (next) => {
    map = next;
    ⟦listeners.forEach((l) => l());⟧
  };
  return {
    get: (key) => map.get(key),
    size: () => map.size,
    subscribe: (l) => { listeners.add(l); return () => listeners.delete(l); },
    set: (key, value) => change(new Map(map).set(key, value)),
    invalidate(prefix) {
      change(new Map([...map].filter(([k]) => ⟦k !== prefix && !k.startsWith(prefix + '/')¦!k.startsWith(prefix)⟧)));
    },
  };
}

export default function Count({ cache }) {
  return <p>{useSyncExternalStore(cache.subscribe, cache.size)} cached</p>;
}
""",
        ("respects the separator", "const c = m.createCache(); for (const k of ['user', 'user/1', 'users/1', 'post/1']) c.set(k, 1); c.invalidate('user'); eq(c.size(), 2); eq(c.get('users/1'), 1); eq(c.get('user/1'), undefined);"),
        ("component updates", "const c = m.createCache(); const s = await render(<App cache={c} />); await act(() => { c.set('a/1', 1); c.set('a/2', 2); }); eq(s.text(), '2 cached'); await act(() => c.invalidate('a')); eq(s.text(), '0 cached');"))

    lab("react-accessibility", "Accessibility: label icon-only buttons", """
Export default Player({ playing, onToggle, onMute }): two buttons showing only symbols. Give them accessible names "Play" or "Pause"
(by state) and "Mute", hide the symbols from screen readers with <span aria-hidden="true">, and call the handlers.
""", """
export default function Player({ playing, onToggle, onMute }) {
  return (
    <div>
      <button ⟦aria-label={playing ? 'Pause' : 'Play'} ⟧onClick={onToggle}>
        <span aria-hidden="true">{playing ? '⏸' : '▶'}</span>
      </button>
      <button ⟦aria-label="Mute" ⟧onClick={onMute}>
        <span ⟦aria-hidden="true"⟧>🔇</span>
      </button>
    </div>
  );
}
""",
        ("buttons have names", "const s = await render(<App playing={false} onToggle={() => {}} onMute={() => {}} />); assert(s.getByRole('button', { name: 'Play' })); assert(s.getByRole('button', { name: 'Mute' })); await s.rerender(<App playing onToggle={() => {}} onMute={() => {}} />); assert(s.getByRole('button', { name: 'Pause' }));"),
        ("symbols are hidden and clicks work", "let n = 0; const s = await render(<App onToggle={() => n++} onMute={() => n += 10} />); eq(s.all('span').map((x) => x.props['aria-hidden']), ['true', 'true']); await click(s.getByRole('button', { name: 'Play' })); await click(s.getByRole('button', { name: 'Mute' })); eq(n, 11);"))

    lab("react-context-stale", "Context: stop consumers reading a stale value", """
CounterProvider memoizes its context value on the wrong dependency, so consumers keep the first count. Export CounterProvider,
useCounter, and default App with "Add" and the text "Count N".
""", """
import { createContext, useContext, useState, useMemo } from 'react';

const Counter = createContext(null);

export function CounterProvider({ children }) {
  const [count, setCount] = useState(0);
  const value = useMemo(() => ({ count, add: () => setCount((c) => c + 1) }), [⟦count¦setCount⟧]);
  return <Counter.Provider value={value}>{children}</Counter.Provider>;
}

export const useCounter = () => useContext(Counter);

function View() {
  const { count, add } = useCounter();
  return <div><p>Count {count}</p><button onClick={add}>Add</button></div>;
}

export default function App() {
  return <CounterProvider><View /></CounterProvider>;
}
""",
        ("count updates", "const s = await render(<App />); await click(s.getByText('Add')); assert(s.getByText('Count 1'));"),
        ("keeps updating", "const s = await render(<App />); for (let i = 0; i < 3; i++) await click(s.getByText('Add')); assert(s.getByText('Count 3'));"))

    lab("react-effect-loop", "Effects: stop a state-syncing effect loop", """
FullName({ first, last, onRender }) copies props into state from an effect with an object dependency, rendering twice (or forever).
Compute the full name during render instead; each props change must render once.
""", """
export default function FullName({ first, last, onRender }) {
  ⟦const full = first + ' ' + last;¦const [full, setFull] = useState('');
  useEffect(() => { setFull(first + ' ' + last); }, [first, last]);⟧
  onRender(full);
  return <h1>{full}</h1>;
}
""",
        ("one render with the right name", "const seen = []; const s = await render(<App first=\"Ada\" last=\"King\" onRender={(f) => seen.push(f)} />); eq(seen, ['Ada King']); eq(s.text(), 'Ada King');"),
        ("one render per change", "const seen = []; const onRender = (f) => seen.push(f); const s = await render(<App first=\"a\" last=\"b\" onRender={onRender} />); await s.rerender(<App first=\"c\" last=\"b\" onRender={onRender} />); eq(seen, ['a b', 'c b']);"))

    lab("react-error-boundary", "Error boundaries: know which errors are caught", """
Export default Page({ parse }) with a button "Load". A boundary (export Boundary) shows "Render failed"; errors from the click handler
are not caught by it, so catch parse()'s error there and show role="alert" with its message. Data for which parse returns null must
make the boundary fire during render.
""", """
import { Component, useState } from 'react';

export class Boundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? <p>Render failed</p> : this.props.children;
  }
}

function Result({ data }) {
  return <p>{data.title}</p>;
}

function Loader({ parse }) {
  const [data, setData] = useState({ title: 'Nothing yet' });
  const [error, setError] = useState('');
  const load = () => {
    ⟦try {
      setData(parse());
    } catch (e) {
      setError(e.message);
    }¦setData(parse());⟧
  };
  return (
    <div>
      <button onClick={load}>Load</button>
      {error && <p role="alert">{error}</p>}
      <Result data={data} />
    </div>
  );
}

export default function Page({ parse }) {
  return ⟦<Boundary><Loader parse={parse} /></Boundary>¦<Loader parse={parse} />⟧;
}
""",
        ("handler errors are caught by hand", "const s = await render(<App parse={() => { throw new Error('bad file'); }} />); await click(s.getByText('Load')); eq(s.text(s.getByRole('alert')), 'bad file'); assert(s.getByText('Nothing yet'));"),
        ("render errors reach the boundary", "const s = await render(<App parse={() => null} />); await click(s.getByText('Load')); eq(s.text(), 'Render failed');"))

    lab("react-fetch-abort", "Effects: abort requests on change and unmount", """
Results({ query, search }) calls search(query, signal). Pass an AbortController signal, abort it when the query changes or the
component unmounts, and ignore the AbortError. Show the result, or "Error" for other failures.
""", """
import { useState, useEffect } from 'react';

export default function Results({ query, search }) {
  const [text, setText] = useState('Loading');
  useEffect(() => {
    const controller = new AbortController();
    search(query, ⟦controller.signal¦undefined⟧).then(setText, (e) => {
      ⟦if (e.name !== 'AbortError') setText('Error');¦setText('Error');⟧
    });
    return () => ⟦controller.abort()¦undefined⟧;
  }, [query, search]);
  return <p>{text}</p>;
}
""",
        ("aborts the old request", "const calls = []; const search = (q, signal) => new Promise((ok, no) => { calls.push({ q, signal, ok }); signal?.addEventListener('abort', () => no(Object.assign(new Error('aborted'), { name: 'AbortError' }))); }); const s = await render(<App query=\"a\" search={search} />); await s.rerender(<App query=\"b\" search={search} />); eq(calls[0].signal.aborted, true); eq(s.text(), 'Loading'); await act(() => calls[1].ok('B')); eq(s.text(), 'B'); await s.unmount(); eq(calls[1].signal.aborted, true);"),
        ("other errors show", "const s = await render(<App query=\"x\" search={async () => { throw new Error('500'); }} />); await waitFor(() => eq(s.text(), 'Error'));"))

    lab("react-fix-reducer-immutability", "Fix the mutating useReducer reducer", """
The todo list does not repaint because the reducer mutates state. Export reducer and default Todos({ initial }) with "Add" (adds
"task N") and a checkbox per task.
""", """
import { useReducer } from 'react';

export function reducer(todos, action) {
  switch (action.type) {
    case 'add':
      ⟦return [...todos, { id: todos.length + 1, done: false }];¦todos.push({ id: todos.length + 1, done: false });
      return todos;⟧
    case 'toggle':
      ⟦return todos.map((t) => (t.id === action.id ? { ...t, done: !t.done } : t));¦todos.find((t) => t.id === action.id).done = !todos.find((t) => t.id === action.id).done;
      return todos;⟧
    default:
      return todos;
  }
}

export default function Todos({ initial = [] }) {
  const [todos, dispatch] = useReducer(reducer, initial);
  return (
    <div>
      <button onClick={() => dispatch({ type: 'add' })}>Add</button>
      {todos.map((t) => <label key={t.id}><input type="checkbox" checked={t.done} onChange={() => dispatch({ type: 'toggle', id: t.id })} />task {t.id}</label>)}
    </div>
  );
}
""",
        ("add repaints", "const s = await render(<App />); await click(s.getByText('Add')); await click(s.getByText('Add')); eq(s.all('input').length, 2);"),
        ("toggle returns new objects", "const before = [{ id: 1, done: false }, { id: 2, done: false }]; const after = m.reducer(before, { type: 'toggle', id: 1 }); assert(after !== before && after[0] !== before[0] && after[1] === before[1]); eq(before[0].done, false); const s = await render(<App initial={before} />); await click(s.all('input')[0]); eq(s.all('input')[0].props.checked, true);"))

    lab("react-fix-stale-closure-updater", "Fix the stale-closure counter", """
AutoCounter({ delay }) should add 1 every delay ms, and its "+5 later" button adds 5 after delay. Both read a stale count. Use updater
functions.
""", """
import { useState, useEffect } from 'react';

export default function AutoCounter({ delay, auto = true }) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!auto) return undefined;
    const id = setInterval(() => setCount(⟦(c) => c + 1¦count + 1⟧), delay);
    return () => clearInterval(id);
  }, [delay, auto]);
  const later = () => setTimeout(() => setCount(⟦(c) => c + 5¦count + 5⟧), delay);
  return <div><p>{count}</p><button onClick={later}>+5 later</button></div>;
}
""",
        ("keeps counting", "const s = await render(<App delay={10} />); await wait(70); assert(Number(s.text(s.all('p')[0])) >= 3, s.text(s.all('p')[0]));"),
        ("delayed adds accumulate", "const s = await render(<App delay={15} auto={false} />); await click(s.getByText('+5 later')); await click(s.getByText('+5 later')); await wait(50); eq(s.text(s.all('p')[0]), '10');"))

    lab("react-form-controlled", "Forms: keep inputs controlled from the first render", """
Edit({ user }) receives user undefined first and then { name, admin }. Inputs "Name" and "Admin" must be controlled from the start
(never undefined values) and fill in when the user arrives.
""", """
import { useState, useEffect } from 'react';

export default function Edit({ user }) {
  const [name, setName] = useState(⟦user?.name ?? ''¦user?.name⟧);
  const [admin, setAdmin] = useState(⟦user?.admin ?? false¦user?.admin⟧);
  useEffect(() => {
    if (!user) return;
    ⟦setName(user.name ?? '');
    setAdmin(!!user.admin);⟧
  }, [user]);
  return (
    <form>
      <label>Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label>Admin<input type="checkbox" checked={admin} onChange={(e) => setAdmin(e.target.checked)} /></label>
    </form>
  );
}
""",
        ("controlled before data", "const s = await render(<App />); eq(s.getByLabelText('Name').props.value, ''); eq(s.getByLabelText('Admin').props.checked, false);"),
        ("fills in and stays editable", "const s = await render(<App />); await s.rerender(<App user={{ name: 'Ada', admin: true }} />); eq(s.getByLabelText('Name').props.value, 'Ada'); eq(s.getByLabelText('Admin').props.checked, true); await change(s.getByLabelText('Name'), 'Bo'); eq(s.getByLabelText('Name').props.value, 'Bo');"))

    lab("react-key-warning", "Components: fix duplicate and missing keys", """
Table({ rows }) warns about keys: rows { group, id, cells } repeat ids across groups, and cells have no key. Render a <table> with no
React warnings, keeping each row's input value with its row when rows are reordered.
""", """
export default function Table({ rows }) {
  return (
    <table>
      <tbody>
        {rows.map((r) => (
          <tr key={⟦r.group + ':' + r.id¦r.id⟧}>
            {r.cells.map((c, i) => <td ⟦key={i}⟧>{c}</td>)}
            <td><input defaultValue={r.group + r.id} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
""",
        ("no warnings", "await render(<App rows={[{ group: 'a', id: 1, cells: ['x', 'y'] }, { group: 'b', id: 1, cells: ['z'] }]} />); eq(warnings, []);"),
        ("renders all cells", "const rows = [{ group: 'a', id: 1, cells: ['x'] }, { group: 'b', id: 1, cells: ['z'] }]; const s = await render(<App rows={rows} />); await s.rerender(<App rows={[rows[1], rows[0]]} />); eq(s.all('td').length, 4); eq(s.all('input').map((i) => i.props.defaultValue), ['b1', 'a1']); eq(warnings, []);"))

    lab("react-lazy-suspense", "Components: lazy load a component once", """
Export lazyWithRetry(load): a React.lazy component whose loader retries load() once after a failure. Default App({ Widget }) renders it
in <Suspense fallback> "Loading widget".
""", """
import { lazy, Suspense } from 'react';

export function lazyWithRetry(load) {
  return lazy(() => ⟦load().catch(() => load())¦load()⟧);
}

export default function App({ Widget }) {
  return ⟦<Suspense fallback={<p>Loading widget</p>}><Widget /></Suspense>¦<Widget />⟧;
}
""",
        ("shows fallback then widget", "let done; const W = m.lazyWithRetry(() => new Promise((r) => { done = r; })); const s = await render(<App Widget={W} />); eq(s.text(), 'Loading widget'); await act(() => done({ default: () => <p>chart</p> })); await waitFor(() => eq(s.text(), 'chart'));"),
        ("retries once", "let n = 0; const W = m.lazyWithRetry(async () => { if (n++ === 0) throw new Error('chunk'); return { default: () => <p>ok</p> }; }); const s = await render(<App Widget={W} />); await waitFor(() => eq(s.text(), 'ok')); eq(n, 2);"))

    lab("react-memo-rerender", "Performance: make memo skip equal props", """
UserCard is memoized with a comparison that must treat users with the same id and name as equal and anything else as different.
Export areEqual and the default List({ users, onRender }).
""", """
import { memo } from 'react';

export function areEqual(a, b) {
  return ⟦a.user.id === b.user.id && a.user.name === b.user.name && a.onRender === b.onRender¦a.user.id === b.user.id⟧;
}

const UserCard = ⟦memo(function UserCard({ user, onRender }) {
  onRender(user.name);
  return <li>{user.name}</li>;
}, areEqual)¦memo(function UserCard({ user, onRender }) {
  onRender(user.name);
  return <li>{user.name}</li>;
})⟧;

export default function List({ users, onRender }) {
  return <ul>{users.map((u) => <UserCard key={u.id} user={u} onRender={onRender} />)}</ul>;
}
""",
        ("equal copies do not re-render", "const seen = []; const onRender = (n) => seen.push(n); const s = await render(<App users={[{ id: 1, name: 'a' }]} onRender={onRender} />); await s.rerender(<App users={[{ id: 1, name: 'a' }]} onRender={onRender} />); eq(seen, ['a']);"),
        ("a rename does", "const seen = []; const onRender = (n) => seen.push(n); const s = await render(<App users={[{ id: 1, name: 'a' }]} onRender={onRender} />); await s.rerender(<App users={[{ id: 1, name: 'b' }]} onRender={onRender} />); eq(seen, ['a', 'b']); eq(s.text(), 'b');"))

    lab("react-normalize-entities", "Normalize and denormalize entity state", """
Export normalize(posts) -> { posts: {id: {..., author: authorId}}, authors: {id: author}, order }, and default Posts({ data }) that
renders "<title> by <author name>" from the normalized data with a "Rename" button (first author becomes "Renamed") that must change
every post of that author.
""", """
import { useState, useMemo } from 'react';

export function normalize(list) {
  const posts = {};
  const authors = {};
  for (const p of list) {
    ⟦authors[p.author.id] = p.author;
    posts[p.id] = { ...p, author: p.author.id };⟧
  }
  return { posts, authors, order: list.map((p) => p.id) };
}

export default function Posts({ data }) {
  const initial = useMemo(() => normalize(data), [data]);
  const [state, setState] = useState(initial);
  const rename = () => {
    const id = state.posts[state.order[0]].author;
    setState({ ...state, authors: ⟦{ ...state.authors, [id]: { ...state.authors[id], name: 'Renamed' } }¦state.authors⟧ });
  };
  return (
    <div>
      <button onClick={rename}>Rename</button>
      {state.order.map((id) => <p key={id}>{state.posts[id].title} by {⟦state.authors[state.posts[id].author].name¦state.posts[id].author⟧}</p>)}
    </div>
  );
}
""",
        ("renders names", "const a = { id: 'u1', name: 'Ada' }; const n = m.normalize([{ id: 1, title: 'x', author: a }, { id: 2, title: 'y', author: a }]); eq(Object.keys(n.authors), ['u1']); eq(n.posts[2].author, 'u1');"),
        ("rename reaches every post", "const a = { id: 'u1', name: 'Ada' }; const s = await render(<App data={[{ id: 1, title: 'x', author: a }, { id: 2, title: 'y', author: a }]} />); await click(s.getByText('Rename')); eq(s.all('p').map((p) => s.text(p)), ['x by Renamed', 'y by Renamed']); eq(a.name, 'Ada');"))

    lab("react-router-guard", "Routing: render the right screen while auth loads", """
Export screenFor(auth, path) returning "spinner" while loading, "login" for a protected path ("/app...") without a user, "forbidden"
for "/app/admin..." without role admin, else "page". Default Guarded renders <p> with that word.
""", """
export function screenFor(auth, path) {
  ⟦if (auth.loading) return 'spinner';⟧
  if (path.startsWith('/app') && !auth.user) return 'login';
  if (path.startsWith('/app/admin') && ⟦auth.user.role !== 'admin'¦false⟧) return 'forbidden';
  return 'page';
}

export default function Guarded({ auth, path }) {
  return <p>{screenFor(auth, path)}</p>;
}
""",
        ("never flashes login while loading", "const s = await render(<App auth={{ loading: true, user: null }} path=\"/app\" />); eq(s.text(), 'spinner');"),
        ("roles", "const s = await render(<App auth={{ user: { role: 'dev' } }} path=\"/app/admin/users\" />); eq(s.text(), 'forbidden'); eq(m.screenFor({ user: { role: 'admin' } }, '/app/admin'), 'page'); eq(m.screenFor({ user: null }, '/app/x'), 'login'); eq(m.screenFor({ user: null }, '/about'), 'page');"))

    lab("react-select-visible-todos", "Build the visible-todos selector", """
Export visibleTodos(todos, filter) for "all", "active", "done" (input unchanged), and default Todos({ todos }) with a button per filter,
the current one aria-pressed, listing the titles. Compute with useMemo, do not store the filtered list in state.
""", """
import { useState, useMemo } from 'react';

export function visibleTodos(todos, filter) {
  ⟦if (filter === 'active') return todos.filter((t) => !t.done);
  if (filter === 'done') return todos.filter((t) => t.done);⟧
  return todos;
}

export default function Todos({ todos }) {
  const [filter, setFilter] = useState('all');
  const shown = useMemo(() => visibleTodos(todos, filter), [todos, ⟦filter¦⟧]);
  return (
    <div>
      {['all', 'active', 'done'].map((f) => <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>{f}</button>)}
      <ul>{shown.map((t) => <li key={t.title}>{t.title}</li>)}</ul>
    </div>
  );
}
""",
        ("filters", "const s = await render(<App todos={[{ title: 'a', done: true }, { title: 'b', done: false }]} />); await click(s.getByText('active')); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['b']); eq(s.getByText('active').props['aria-pressed'], true);"),
        ("done and new data", "const s = await render(<App todos={[{ title: 'a', done: true }]} />); await click(s.getByText('done')); await s.rerender(<App todos={[{ title: 'c', done: true }, { title: 'd', done: false }]} />); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['c']);"))

    lab("react-validate-signup-form", "Implement a signup form validator", """
Export validate({ email, password, confirm }) returning an object of messages (email: "Enter a valid email", password: "At least 8
characters with a number", confirm: "Passwords differ") and default Signup({ onSubmit }) showing each in role="alert" after submit and
calling onSubmit only when there are none.
""", """
import { useState } from 'react';

export function validate({ email, password, confirm }) {
  const errors = {};
  ⟦if (!/^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$/.test(email)) errors.email = 'Enter a valid email';
  if (password.length < 8 || !/\\d/.test(password)) errors.password = 'At least 8 characters with a number';
  if (confirm !== password) errors.confirm = 'Passwords differ';⟧
  return errors;
}

export default function Signup({ onSubmit }) {
  const [values, setValues] = useState({ email: '', password: '', confirm: '' });
  const [errors, setErrors] = useState({});
  const submit = (e) => {
    e.preventDefault();
    const found = validate(values);
    setErrors(found);
    if (⟦Object.keys(found).length === 0¦true⟧) onSubmit(values);
  };
  return (
    <form onSubmit={submit}>
      {['email', 'password', 'confirm'].map((name) => (
        <div key={name}>
          <label htmlFor={name}>{name}</label>
          <input id={name} value={values[name]} onChange={(e) => setValues({ ...values, [name]: e.target.value })} />
          {errors[name] && <p role="alert">{errors[name]}</p>}
        </div>
      ))}
      <button>Create account</button>
    </form>
  );
}
""",
        ("reports every problem", "const got = []; const s = await render(<App onSubmit={(v) => got.push(v)} />); await change(s.getByLabelText('confirm'), 'x'); await click(s.getByText('Create account')); eq(s.getAllByRole('alert').map((e) => s.text(e)), ['Enter a valid email', 'At least 8 characters with a number', 'Passwords differ']); eq(got, []);"),
        ("submits a valid form", "const got = []; const s = await render(<App onSubmit={(v) => got.push(v)} />); for (const [n, v] of [['email', 'a@b.io'], ['password', 'secret12'], ['confirm', 'secret12']]) await change(s.getByLabelText(n), v); await click(s.getByText('Create account')); eq(got.length, 1); eq(s.queryByRole('alert'), null);"))
