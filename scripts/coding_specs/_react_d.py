"""React labs 076-100."""


def add(lab):
    lab(76, "Security: harden every external link", """
Export default RichLinks({ links }) with links { href, label }. External http(s) links get target="_blank" and rel containing
"noopener" and "noreferrer". Links with any other scheme (javascript:, data:, vbscript:) are not rendered at all.
""", """
export default function RichLinks({ links }) {
  const safe = links.filter((l) => ⟦/^(https?:\\/\\/|\\/(?!\\/))/i.test(l.href)¦true⟧);
  return (
    <ul>
      {safe.map((l) => {
        const external = /^https?:/i.test(l.href);
        return (
          <li key={l.href}>
            <a href={l.href} ⟦{...(external ? { target: '_blank', rel: 'noopener noreferrer' } : {})}¦target={external ? '_blank' : undefined}⟧>{l.label}</a>
          </li>
        );
      })}
    </ul>
  );
}
""",
        ("drops script and data links", "const s = await render(<App links={[{ href: 'javascript:alert(1)', label: 'a' }, { href: 'data:text/html,1', label: 'b' }, { href: '/ok', label: 'c' }]} />); eq(s.getAllByRole('link').map((e) => e.props.href), ['/ok']);"),
        ("external links are isolated", "const s = await render(<App links={[{ href: 'https://x.example', label: 'x' }, { href: '/in', label: 'in' }]} />); const [x, inside] = s.getAllByRole('link'); eq([x.props.target, x.props.rel.split(' ').sort()], ['_blank', ['noopener', 'noreferrer']]); eq(inside.props.target, undefined);"))

    lab(77, "Performance: find wasted renders", """
Feed({ posts, onRender }) renders memoized Post rows. It passes each row a new style object and a new onLike function every time, so
memo never helps. Make "Refresh" (unrelated state) re-render no posts. onLike(id) increments that post's like count only.
""", """
import { memo, useState, useCallback } from 'react';

const STYLE = { padding: 4 };

const Post = memo(function Post({ post, likes, style, onLike, onRender }) {
  onRender(post.id);
  return <li style={style}>{post.title} ({likes})<button onClick={() => onLike(post.id)}>Like {post.title}</button></li>;
});

export default function Feed({ posts, onRender }) {
  const [likes, setLikes] = useState({});
  const [n, setN] = useState(0);
  const like = ⟦useCallback((id) => setLikes((l) => ({ ...l, [id]: (l[id] || 0) + 1 })), [])¦(id) => setLikes((l) => ({ ...l, [id]: (l[id] || 0) + 1 }))⟧;
  return (
    <div>
      <button onClick={() => setN(n + 1)}>Refresh</button>
      <p>{n}</p>
      <ul>
        {posts.map((p) => <Post key={p.id} post={p} likes={likes[p.id] || 0} style={⟦STYLE¦{ padding: 4 }⟧} onLike={like} onRender={onRender} />)}
      </ul>
    </div>
  );
}
""",
        ("refresh renders no posts", "const seen = []; const onRender = (id) => seen.push(id); const posts = [{ id: 1, title: 'a' }, { id: 2, title: 'b' }]; const s = await render(<App posts={posts} onRender={onRender} />); await click(s.getByText('Refresh')); eq(seen, [1, 2]);"),
        ("like renders one post", "const seen = []; const onRender = (id) => seen.push(id); const posts = [{ id: 1, title: 'a' }, { id: 2, title: 'b' }]; const s = await render(<App posts={posts} onRender={onRender} />); await click(s.getByRole('button', { name: /Like ?b/ })); eq(seen, [1, 2, 2]);"))

    lab(78, "Observability: show where it crashed", """
Export default Boundary({ children }) that, after a crash, renders <pre> with the error message on the first line followed by the
component names from React's componentStack, one per line, outermost last (for example "Leaf", "Panel", ...). Only your components:
skip host tags such as div.
""", """
import { Component } from 'react';

export default class Boundary extends Component {
  state = { error: null, names: [] };
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidCatch(error, info) {
    const names = ⟦[...info.componentStack.matchAll(/at (\\w+)/g)].map((m) => m[1]).filter((n) => /^[A-Z]/.test(n))¦[]⟧;
    this.setState({ names });
  }
  render() {
    const { error, names } = this.state;
    if (!error) return this.props.children;
    return <pre>{[error.message, ...names].join('\\n')}</pre>;
  }
}
""",
        ("names the path to the crash", "function Leaf() { throw new Error('nil id'); } function Panel() { return <div><Leaf /></div>; } const s = await render(<App><Panel /></App>); const lines = s.text().split('\\n'); eq(lines.slice(0, 3), ['nil id', 'Leaf', 'Panel']);"),
        ("healthy tree is untouched", "const s = await render(<App><p>ok</p></App>); eq(s.text(), 'ok'); function Bad() { throw new Error('x'); } const t = await render(<App><Bad /></App>); assert(!t.text().split('\\n').includes('div'));"))

    lab(79, "Context: provider with validation", """
Export FormProvider({ initial, children }), useField(name) returning [value, setValue], and default App({ initial, onSave }) with
inputs "Name" and "City" bound through useField and a "Save" button calling onSave with all values. useField for a name missing from
initial must throw an Error naming the field.
""", """
import { createContext, useContext, useState } from 'react';

const Form = createContext(null);

export function FormProvider({ initial, children }) {
  const [values, setValues] = useState(initial);
  return <Form.Provider value={{ values, setValues }}>{children}</Form.Provider>;
}

export function useField(name) {
  const { values, setValues } = useContext(Form);
  ⟦if (!(name in values)) throw new Error('unknown field ' + name);⟧
  return [values[name], (v) => setValues((all) => ⟦({ ...all, [name]: v })¦({ [name]: v })⟧)];
}

function Input({ name, label }) {
  const [value, set] = useField(name);
  return <label>{label}<input value={value} onChange={(e) => set(e.target.value)} /></label>;
}

function Save({ onSave }) {
  const { values } = useContext(Form);
  return <button onClick={() => onSave(values)}>Save</button>;
}

export default function App({ initial, onSave }) {
  return (
    <FormProvider initial={initial}>
      <Input name="name" label="Name" />
      <Input name="city" label="City" />
      <Save onSave={onSave} />
    </FormProvider>
  );
}
""",
        ("keeps both fields", "const got = []; const s = await render(<App initial={{ name: '', city: '' }} onSave={(v) => got.push(v)} />); await change(s.getByLabelText('Name'), 'Ada'); await change(s.getByLabelText('City'), 'York'); await click(s.getByText('Save')); eq(got, [{ name: 'Ada', city: 'York' }]);"),
        ("unknown field is named", "let message = ''; try { await render(<App initial={{ name: '' }} onSave={() => {}} />); } catch (e) { message = e.message; } assert(message.includes('city'), message);"))

    lab(80, "Testing: assert what a user sees, not the state", """
Export default Vote(): buttons "Up" and "Down", a <p> with "Score: N" that never goes below 0, a role="status" message
"Thanks for voting" after the first vote, and "Up" disabled at 10.
""", """
import { useState } from 'react';

export default function Vote() {
  const [score, setScore] = useState(0);
  const [voted, setVoted] = useState(false);
  const vote = (delta) => {
    setScore((s) => ⟦Math.max(0, Math.min(10, s + delta))¦s + delta⟧);
    ⟦setVoted(true);⟧
  };
  return (
    <div>
      <p>Score: {score}</p>
      <button disabled={⟦score >= 10¦false⟧} onClick={() => vote(1)}>Up</button>
      <button onClick={() => vote(-1)}>Down</button>
      {voted && <p role="status">Thanks for voting</p>}
    </div>
  );
}
""",
        ("floor and message", "const s = await render(<App />); eq(s.queryByRole('status'), null); await click(s.getByText('Down')); assert(s.getByText('Score: 0')); eq(s.text(s.getByRole('status')), 'Thanks for voting');"),
        ("ceiling", "const s = await render(<App />); for (let i = 0; i < 12; i++) await click(s.getByText('Up')); assert(s.getByText('Score: 10')); eq(s.getByText('Up').props.disabled, true);"))

    lab(81, "Components: named slots", """
Export Layout with three slot components Layout.Header, Layout.Aside and Layout.Body. Layout({ children }) places each slot's
content into <header>, <aside> and <main> in that order whatever order they are written in; it omits <aside> without an Aside.
Other children go into <main> after the Body content.
""", """
import { Children } from 'react';

const Header = ({ children }) => children;
const Aside = ({ children }) => children;
const Body = ({ children }) => children;

export default function Layout({ children }) {
  const all = Children.toArray(children);
  const pick = (type) => all.filter((c) => c.type === type);
  const aside = pick(Aside);
  const rest = all.filter((c) => ⟦c.type !== Header && c.type !== Aside && c.type !== Body¦c.type !== Header⟧);
  return (
    <div>
      <header>{pick(Header)}</header>
      ⟦{aside.length > 0 && <aside>{aside}</aside>}¦<aside>{aside}</aside>⟧
      <main>{pick(Body)}{rest}</main>
    </div>
  );
}

Layout.Header = Header;
Layout.Aside = Aside;
Layout.Body = Body;
""",
        ("orders the regions", "const L = App; const s = await render(<L><L.Body>b</L.Body>tail<L.Aside>a</L.Aside><L.Header>h</L.Header></L>); eq(s.all().filter((e) => ['header', 'aside', 'main'].includes(e.type)).map((e) => e.type + '=' + s.text(e)), ['header=h', 'aside=a', 'main=btail']);"),
        ("no aside without content", "const L = App; const s = await render(<L><L.Body>b</L.Body></L>); eq(s.all('aside').length, 0); eq(s.text(), 'b');"))

    lab(82, "State: select rows with shift-click", """
Export default Table({ rows }) with a checkbox per row (labelled with the row name) and "N selected". A shift-click selects every row
between the last clicked one and this one, using the new checked value.
""", """
import { useState, useRef } from 'react';

export default function Table({ rows }) {
  const [selected, setSelected] = useState(() => new Set());
  const last = useRef(null);
  const toggle = (index, shift) => {
    const checked = !selected.has(rows[index]);
    const from = shift && last.current !== null ? last.current : index;
    const next = new Set(selected);
    for (let i = ⟦Math.min(from, index); i <= Math.max(from, index)¦index; i <= index⟧; i++) {
      if (checked) next.add(rows[i]);
      else next.delete(rows[i]);
    }
    last.current = index;
    ⟦setSelected(next);⟧
  };
  return (
    <div>
      <p>{selected.size} selected</p>
      {rows.map((row, i) => (
        <label key={row}>
          <input type="checkbox" checked={selected.has(row)} onChange={() => {}} onClick={(e) => toggle(i, e.shiftKey)} />{row}
        </label>
      ))}
    </div>
  );
}
""",
        ("selects a range", "const s = await render(<App rows={['a', 'b', 'c', 'd']} />); const box = (n) => s.getByLabelText(n); await fire(box('b'), 'onClick', { shiftKey: false }); await fire(box('d'), 'onClick', { shiftKey: true }); assert(s.getByText('3 selected')); eq(['a', 'b', 'c', 'd'].map((n) => box(n).props.checked), [false, true, true, true]);"),
        ("shift can clear a range", "const s = await render(<App rows={['a', 'b', 'c']} />); const box = (n) => s.getByLabelText(n); await fire(box('a'), 'onClick', {}); await fire(box('c'), 'onClick', { shiftKey: true }); await fire(box('b'), 'onClick', {}); await fire(box('c'), 'onClick', { shiftKey: true }); assert(s.getByText('1 selected'));"))

    lab(83, "Effects: poll until a job finishes", """
Job({ check, interval = 1000 }) calls check() (a promise of { state }) immediately and then every `interval` ms, showing the state,
and stops polling once the state is "done" or "failed", or on unmount. Only one request is pending at a time.
""", """
import { useState, useEffect } from 'react';

export default function Job({ check, interval = 1000 }) {
  const [state, setState] = useState('queued');
  useEffect(() => {
    let timer;
    let stopped = false;
    const poll = async () => {
      const result = await check();
      if (stopped) return;
      setState(result.state);
      ⟦if (result.state !== 'done' && result.state !== 'failed') timer = setTimeout(poll, interval);¦timer = setTimeout(poll, interval);⟧
    };
    poll();
    return () => {
      ⟦stopped = true;
      clearTimeout(timer);⟧
    };
  }, [check, interval]);
  return <p>{state}</p>;
}
""",
        ("stops when done", "const states = ['running', 'running', 'done']; let n = 0; const check = async () => ({ state: states[Math.min(n++, 2)] }); const s = await render(<App check={check} interval={5} />); await waitFor(() => eq(s.text(), 'done')); await wait(40); eq(n, 3);"),
        ("stops on unmount", "let n = 0; const check = async () => { n++; return { state: 'running' }; }; const s = await render(<App check={check} interval={5} />); await wait(25); await s.unmount(); const seen = n; await wait(30); eq(n, seen); assert(seen > 1);"))

    lab(84, "Routing: redirect back after sign-in", """
Export default App(): paths "/login" and "/reports" held in state, starting at "/reports". Signed out, /reports shows the login page
(<h1>Sign in</h1>, a "Sign in" button) and remembers the target; signing in returns there (<h1>Reports</h1>) with a "Sign out" button.
""", """
import { useState } from 'react';

export default function App() {
  const [user, setUser] = useState(null);
  const [path, setPath] = useState('/reports');
  const [target, setTarget] = useState('/reports');

  if (path !== '/login' && !user) {
    setTarget(path);
    setPath('/login');
    return null;
  }
  if (path === '/login') {
    return (
      <div>
        <h1>Sign in</h1>
        <button onClick={() => { setUser({ name: 'ada' }); ⟦setPath(target);¦setPath('/login');⟧ }}>Sign in</button>
      </div>
    );
  }
  return (
    <div>
      <h1>Reports</h1>
      <button onClick={() => { ⟦setUser(null);⟧ }}>Sign out</button>
    </div>
  );
}
""",
        ("signs in and returns", "const s = await render(<App />); eq(s.text(s.getByRole('heading')), 'Sign in'); await click(s.getByRole('button', { name: 'Sign in' })); eq(s.text(s.getByRole('heading')), 'Reports');"),
        ("signing out guards again", "const s = await render(<App />); await click(s.getByRole('button')); await click(s.getByRole('button', { name: 'Sign out' })); eq(s.text(s.getByRole('heading')), 'Sign in');"))

    lab(85, "Forms: a multi-step wizard", """
Export default Wizard({ onFinish }): step 1 input "Name", step 2 input "Email", step 3 a summary "<name> <email>" with "Finish".
"Next" is disabled while the current field is empty, "Back" keeps what was typed, and Finish calls onFinish({ name, email }).
""", """
import { useState } from 'react';

export default function Wizard({ onFinish }) {
  const [step, setStep] = useState(0);
  const [data, setData] = useState({ name: '', email: '' });
  const field = ['name', 'email'][step];
  const label = ['Name', 'Email'][step];
  return (
    <div>
      {field ? (
        <label key={field}>{label}<input value={data[field]} onChange={(e) => setData(⟦{ ...data, [field]: e.target.value }¦{ [field]: e.target.value }⟧)} /></label>
      ) : (
        <p>{data.name} {data.email}</p>
      )}
      {step > 0 && <button onClick={() => setStep(⟦step - 1¦0⟧)}>Back</button>}
      {field
        ? <button disabled={⟦!data[field]¦false⟧} onClick={() => setStep(step + 1)}>Next</button>
        : <button onClick={() => onFinish(data)}>Finish</button>}
    </div>
  );
}
""",
        ("collects both values", "const got = []; const s = await render(<App onFinish={(v) => got.push(v)} />); eq(s.getByText('Next').props.disabled, true); await change(s.getByLabelText('Name'), 'Ada'); await click(s.getByText('Next')); await change(s.getByLabelText('Email'), 'a@x.io'); await click(s.getByText('Next')); await click(s.getByText('Finish')); eq(got, [{ name: 'Ada', email: 'a@x.io' }]);"),
        ("back keeps input", "const s = await render(<App onFinish={() => {}} />); await change(s.getByLabelText('Name'), 'Bo'); await click(s.getByText('Next')); await change(s.getByLabelText('Email'), 'b@x.io'); await click(s.getByText('Next')); await click(s.getByText('Back')); eq(s.getByLabelText('Email').props.value, 'b@x.io'); await click(s.getByText('Back')); eq(s.getByLabelText('Name').props.value, 'Bo');"))

    lab(86, "Accessibility: announce new messages", """
Export default Toasts({ controller }) where controller.subscribe(fn) calls fn(text) for each new message and returns an unsubscribe.
Keep a region <div role="status" aria-live="polite"> that is always in the page (even when empty), show the newest 3 messages, and give
each a "Dismiss <text>" button.
""", """
import { useState, useEffect, useRef } from 'react';

export default function Toasts({ controller }) {
  const [items, setItems] = useState([]);
  const id = useRef(0);
  useEffect(() => ⟦controller.subscribe((text) => setItems((all) => [...all, { id: ++id.current, text }].slice(-3)))¦undefined⟧, [controller]);
  return (
    <div role="status" ⟦aria-live="polite"⟧>
      {items.map((t) => (
        <p key={t.id}>{t.text}<button onClick={() => setItems((all) => ⟦all.filter((x) => x.id !== t.id)¦[]⟧)}>Dismiss {t.text}</button></p>
      ))}
    </div>
  );
}
""",
        ("region exists before messages", "const s = await render(<App controller={{ subscribe: () => () => {} }} />); eq(s.getByRole('status').props['aria-live'], 'polite');"),
        ("shows three and dismisses one", "let push, off = false; const controller = { subscribe: (f) => { push = f; return () => { off = true; }; } }; const s = await render(<App controller={controller} />); await act(() => ['a', 'b', 'c', 'd'].forEach((t) => push(t))); eq(s.all('p').length, 3); await click(s.getByRole('button', { name: /Dismiss ?c/ })); eq(s.all('p').length, 2); eq(s.queryByRole('button', { name: /Dismiss ?c/ }), null); await s.unmount(); eq(off, true);"))

    lab(87, "Performance: a Suspense resource cache", """
Export createResource(load) returning { read(key) } that throws the pending promise, throws the error, or returns the value, calling
load(key) once per key. The default App({ resource, id }) renders <User> inside <Suspense fallback> showing "Loading".
""", """
import { Suspense } from 'react';

export function createResource(load) {
  const cache = new Map();
  return {
    read(key) {
      let entry = ⟦cache.get(key)¦undefined⟧;
      if (!entry) {
        entry = { status: 'pending' };
        entry.promise = load(key).then(
          (value) => Object.assign(entry, { status: 'done', value }),
          (error) => Object.assign(entry, { status: 'failed', error }),
        );
        cache.set(key, entry);
      }
      ⟦if (entry.status === 'pending') throw entry.promise;
      if (entry.status === 'failed') throw entry.error;⟧
      return entry.value;
    },
  };
}

function User({ resource, id }) {
  return <p>{resource.read(id)}</p>;
}

export default function App({ resource, id }) {
  return <Suspense fallback={<p>Loading</p>}><User resource={resource} id={id} /></Suspense>;
}
""",
        ("suspends then shows", "let done; const resource = m.createResource(() => new Promise((r) => { done = r; })); const s = await render(<App resource={resource} id={1} />); eq(s.text(), 'Loading'); await act(() => done('Ada')); await waitFor(() => eq(s.text(), 'Ada'));"),
        ("loads each key once", "const calls = []; const resource = m.createResource(async (k) => { calls.push(k); return 'user ' + k; }); const s = await render(<App resource={resource} id={1} />); await waitFor(() => eq(s.text(), 'user 1')); await s.rerender(<App resource={resource} id={2} />); await waitFor(() => eq(s.text(), 'user 2')); await s.rerender(<App resource={resource} id={1} />); eq(s.text(), 'user 1'); eq(calls, [1, 2]);"))

    lab(88, "Error boundaries: retry a failing loader", """
Export default Loader({ load }): shows "Loading", then the data, or role="alert" with the error and a "Retry" button that calls load
again. After 3 failed attempts remove the button and show "Giving up".
""", """
import { useState, useEffect } from 'react';

export default function Loader({ load }) {
  const [attempt, setAttempt] = useState(1);
  const [result, setResult] = useState({});
  useEffect(() => {
    setResult({});
    load().then((data) => setResult({ data }), (e) => setResult({ error: e.message }));
  }, [⟦attempt¦⟧]);
  if (result.error) {
    return (
      <div>
        <p role="alert">{result.error}</p>
        {⟦attempt < 3¦true⟧ ? <button onClick={() => ⟦setAttempt(attempt + 1)¦setResult({})⟧}>Retry</button> : <p>Giving up</p>}
      </div>
    );
  }
  return <p>{result.data ?? 'Loading'}</p>;
}
""",
        ("recovers on retry", "let n = 0; const load = async () => { if (n++ < 1) throw new Error('503'); return 'ok'; }; const s = await render(<App load={load} />); await waitFor(() => eq(s.text(s.getByRole('alert')), '503')); await click(s.getByText('Retry')); await waitFor(() => eq(s.text(), 'ok')); eq(n, 2);"),
        ("gives up after three", "let n = 0; const load = async () => { n++; throw new Error('down'); }; const s = await render(<App load={load} />); await waitFor(() => assert(s.getByText('Retry'))); await click(s.getByText('Retry')); await waitFor(() => assert(s.getByText('Retry'))); await click(s.getByText('Retry')); await waitFor(() => assert(s.getByText('Giving up'))); eq(n, 3); eq(s.queryByText('Retry'), null);"))

    lab(89, "Context: rehydrate settings over defaults", """
Export SettingsProvider({ storage, children }), useSettings() returning [settings, update(patch)], and default App({ storage })
showing "size <size>, <theme>" with a "Bigger" button. Stored JSON under "settings" is merged over the defaults
{ size: 14, theme: "light" }; bad JSON is ignored. update saves the merged result.
""", """
import { createContext, useContext, useState } from 'react';

const DEFAULTS = { size: 14, theme: 'light' };
const Settings = createContext(null);

function load(storage) {
  ⟦try {
    return { ...DEFAULTS, ...JSON.parse(storage.getItem('settings') || '{}') };
  } catch {
    return DEFAULTS;
  }¦return JSON.parse(storage.getItem('settings'));⟧
}

export function SettingsProvider({ storage, children }) {
  const [settings, setSettings] = useState(() => load(storage));
  const update = (patch) => {
    const next = { ...settings, ...patch };
    setSettings(next);
    ⟦storage.setItem('settings', JSON.stringify(next));⟧
  };
  return <Settings.Provider value={[settings, update]}>{children}</Settings.Provider>;
}

export const useSettings = () => useContext(Settings);

function Panel() {
  const [s, update] = useSettings();
  return <div><p>size {s.size}, {s.theme}</p><button onClick={() => update({ size: s.size + 2 })}>Bigger</button></div>;
}

export default function App({ storage }) {
  return <SettingsProvider storage={storage}><Panel /></SettingsProvider>;
}
""",
        ("defaults fill gaps", "const data = { settings: '{\"theme\":\"dark\"}' }; const storage = { getItem: (k) => data[k] ?? null, setItem: (k, v) => { data[k] = v; } }; const s = await render(<App storage={storage} />); assert(s.getByText('size 14, dark')); await click(s.getByText('Bigger')); eq(JSON.parse(data.settings), { size: 16, theme: 'dark' });"),
        ("survives bad or missing data", "for (const raw of ['{oops', null]) { const s = await render(<App storage={{ getItem: () => raw, setItem() {} }} />); assert(s.getByText('size 14, light'), String(raw)); }"))

    lab(90, "Testing: write tests that catch a broken form", """
Export async function testLogin(Login, { render, change, click, assert }). Login takes onLogin. Your test must fail unless: submitting
an empty form does not call onLogin, and filling "User" and clicking "Go" calls it once with the typed value.
""", """
export async function testLogin(Login, { render, change, click, assert }) {
  ⟦const calls = [];
  const screen = await render(<Login onLogin={(v) => calls.push(v)} />);
  await click(screen.getByText('Go'));
  assert(calls.length === 0, 'an empty form must not submit');
  await change(screen.getByLabelText('User'), 'sam');
  await click(screen.getByText('Go'));
  assert(calls.length === 1 && calls[0] === 'sam', 'submits the typed value once');⟧
}
""",
        ("accepts a correct form", "const { useState } = React; function Login({ onLogin }) { const [u, set] = useState(''); return <form onSubmit={(e) => { e.preventDefault(); if (u) onLogin(u); }}><label>User<input value={u} onChange={(e) => set(e.target.value)} /></label><button>Go</button></form>; } await m.testLogin(Login, { render, change, click, assert });"),
        ("catches broken forms", "const { useState } = React; const make = (guard, send, times) => function L({ onLogin }) { const [u, set] = useState(''); return <form onSubmit={(e) => { e.preventDefault(); if (!guard || u) for (let i = 0; i < times; i++) onLogin(send ?? u); }}><label>User<input value={u} onChange={(e) => set(e.target.value)} /></label><button>Go</button></form>; }; const tools = { render, change, click, assert }; await rejects(m.testLogin(make(false, null, 1), tools)); await rejects(m.testLogin(make(true, 'fixed', 1), tools)); await rejects(m.testLogin(make(true, null, 2), tools));"))

    lab(91, "Components: a pagination control", """
Export default Pagination({ page, pages, onPage }): a <nav aria-label="Pagination"> with "Previous" and "Next" buttons (disabled at
the ends), one button per page number with aria-current="page" on the current one; clicking calls onPage(number).
""", """
export default function Pagination({ page, pages, onPage }) {
  const numbers = Array.from({ length: pages }, (_, i) => ⟦i + 1¦i⟧);
  return (
    <nav aria-label="Pagination">
      <button disabled={⟦page <= 1¦false⟧} onClick={() => onPage(page - 1)}>Previous</button>
      {numbers.map((n) => <button key={n} aria-current={⟦n === page ? 'page' : undefined¦undefined⟧} onClick={() => onPage(n)}>{n}</button>)}
      <button disabled={⟦page >= pages¦false⟧} onClick={() => onPage(page + 1)}>Next</button>
    </nav>
  );
}
""",
        ("marks the page and ends", "const s = await render(<App page={1} pages={3} onPage={() => {}} />); eq(s.getByRole('button', { name: '1' }).props['aria-current'], 'page'); eq(s.getByText('Previous').props.disabled, true); eq(s.getByText('Next').props.disabled, false); eq(s.getAllByRole('button').length, 5);"),
        ("reports the target page", "const got = []; const s = await render(<App page={3} pages={3} onPage={(n) => got.push(n)} />); await click(s.getByText('Next')); await click(s.getByText('Previous')); await click(s.getByRole('button', { name: '1' })); eq(got, [2, 1]);"))

    lab(92, "State: upsert into a normalized store", """
Export reducer(state, action) over { byId, order } with "upsert" { items } (merge fields into existing items, append new ids once) and
"remove" { id }. The default List({ initial }) shows the items in order using useReducer with an "Import" button that upserts
[{id:2,name:"Bo"},{id:3,name:"Cy"}].
""", """
import { useReducer } from 'react';

export function reducer(state, action) {
  if (action.type === 'upsert') {
    const byId = { ...state.byId };
    const order = [...state.order];
    for (const item of action.items) {
      ⟦if (!byId[item.id]) order.push(item.id);⟧
      byId[item.id] = ⟦{ ...byId[item.id], ...item }¦item⟧;
    }
    return { byId, order };
  }
  if (action.type === 'remove') {
    const { [action.id]: gone, ...byId } = state.byId;
    return { byId, order: ⟦state.order.filter((id) => id !== action.id)¦state.order⟧ };
  }
  return state;
}

export default function List({ initial = { byId: { 1: { id: 1, name: 'Al' }, 2: { id: 2, name: 'B', admin: true } }, order: [1, 2] } }) {
  const [state, dispatch] = useReducer(reducer, initial);
  return (
    <div>
      <button onClick={() => dispatch({ type: 'upsert', items: [{ id: 2, name: 'Bo' }, { id: 3, name: 'Cy' }] })}>Import</button>
      <ul>{state.order.map((id) => <li key={id}>{state.byId[id].name}</li>)}</ul>
    </div>
  );
}
""",
        ("imports without duplicates", "const s = await render(<App />); await click(s.getByText('Import')); await click(s.getByText('Import')); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['Al', 'Bo', 'Cy']); eq(warnings, []);"),
        ("merges and removes", "const start = { byId: { 2: { id: 2, admin: true } }, order: [2] }; const next = m.reducer(start, { type: 'upsert', items: [{ id: 2, name: 'Bo' }] }); eq(next.byId[2], { id: 2, admin: true, name: 'Bo' }); eq(start.byId[2].name, undefined); eq(m.reducer(next, { type: 'remove', id: 2 }), { byId: {}, order: [] });"))

    lab(93, "Effects: one listener, latest handler", """
Export useEvent(target, type, handler): subscribe once per target/type with target.on(type, fn) / target.off(type, fn) and always call
the newest handler. The default Counter({ bus }) counts "ping" events in steps of the number in its input "Step".
""", """
import { useState, useEffect, useRef } from 'react';

export function useEvent(target, type, handler) {
  const latest = useRef(handler);
  ⟦latest.current = handler;⟧
  useEffect(() => {
    const listener = (value) => ⟦latest.current(value)¦handler(value)⟧;
    target.on(type, listener);
    return () => target.off(type, listener);
  }, [target, type]);
}

export default function Counter({ bus }) {
  const [step, setStep] = useState(1);
  const [total, setTotal] = useState(0);
  useEvent(bus, 'ping', () => setTotal((t) => t + step));
  return (
    <div>
      <label htmlFor="s">Step</label>
      <input id="s" type="number" value={step} onChange={(e) => setStep(Number(e.target.value))} />
      <p>{total}</p>
    </div>
  );
}
""",
        ("uses the newest step", "const fns = new Set(); let ons = 0; const bus = { on: (t, f) => { ons++; fns.add(f); }, off: (t, f) => fns.delete(f) }; const s = await render(<App bus={bus} />); await change(s.getByLabelText('Step'), '5'); await act(() => fns.forEach((f) => f())); eq(s.text(s.all('p')[0]), '5'); eq(ons, 1);"),
        ("unsubscribes", "const fns = new Set(); const bus = { on: (t, f) => fns.add(f), off: (t, f) => fns.delete(f) }; const s = await render(<App bus={bus} />); eq(fns.size, 1); await s.unmount(); eq(fns.size, 0);"))

    lab(94, "Routing: build links from route patterns", """
Export buildPath(pattern, params, query) filling ":name" segments (URL-encoded, throwing for a missing one) and appending the query
without undefined values. Default UserLinks({ users }) renders <a href> to buildPath('/users/:id', { id }) with the name.
""", """
export function buildPath(pattern, params = {}, query = {}) {
  const path = pattern.replace(/:(\\w+)/g, (_, key) => {
    ⟦if (params[key] === undefined) throw new Error('missing ' + key);⟧
    return ⟦encodeURIComponent(params[key])¦params[key]⟧;
  });
  const search = new URLSearchParams(Object.entries(query).filter(([, v]) => ⟦v !== undefined¦true⟧)).toString();
  return search ? path + '?' + search : path;
}

export default function UserLinks({ users }) {
  return <ul>{users.map((u) => <li key={u.id}><a href={buildPath('/users/:id', { id: u.id })}>{u.name}</a></li>)}</ul>;
}
""",
        ("encodes parameters", "const s = await render(<App users={[{ id: 'a/b', name: 'x' }]} />); eq(s.getByRole('link').props.href, '/users/a%2Fb');"),
        ("query and missing values", "eq(m.buildPath('/s/:t', { t: 1 }, { q: 'a b', page: undefined }), '/s/1?q=a+b'); eq(m.buildPath('/s', {}, {}), '/s'); await rejects(async () => m.buildPath('/u/:id', {}), /missing id/);"))

    lab(95, "Forms: validate a booking range", """
Export default Booking({ onBook }) with date inputs "From" and "To" and a "Book" button. Show role="alert" "End must be after start"
when To is not after From, keep the button disabled unless both are set and valid, and call onBook(from, to, nights).
""", """
import { useState } from 'react';

export default function Booking({ onBook }) {
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const invalid = ⟦from && to && to <= from¦false⟧;
  const nights = ⟦from && to ? Math.round((Date.parse(to) - Date.parse(from)) / 86400000) : 0¦1⟧;
  return (
    <form onSubmit={(e) => { e.preventDefault(); onBook(from, to, nights); }}>
      <label>From<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
      <label>To<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
      {invalid && <p role="alert">End must be after start</p>}
      <button type="submit" disabled={⟦!from || !to || invalid¦false⟧}>Book</button>
    </form>
  );
}
""",
        ("rejects a backwards range", "const s = await render(<App onBook={() => {}} />); eq(s.getByRole('button').props.disabled, true); await change(s.getByLabelText('From'), '2027-03-10'); await change(s.getByLabelText('To'), '2027-03-10'); assert(s.getByRole('alert')); eq(s.getByRole('button').props.disabled, true);"),
        ("books the nights", "const got = []; const s = await render(<App onBook={(...v) => got.push(v)} />); await change(s.getByLabelText('From'), '2027-02-27'); await change(s.getByLabelText('To'), '2027-03-02'); await click(s.getByRole('button')); eq(got, [['2027-02-27', '2027-03-02', 3]]);"))

    lab(96, "Security: do not spread user data into elements", """
Export default Widget({ config }): a <div> with the text config.label. Only className, title, role and keys starting with "data-" or
"aria-" may be copied from config.attrs, and only string values; never event handlers or dangerouslySetInnerHTML.
""", """
const ALLOWED = /^(className|title|role)$|^(data|aria)-/;

export default function Widget({ config }) {
  const safe = ⟦Object.fromEntries(Object.entries(config.attrs || {}).filter(([k, v]) => ALLOWED.test(k) && typeof v === 'string'))¦config.attrs⟧;
  return <div {...safe}>{config.label}</div>;
}
""",
        ("blocks dangerous props", "const s = await render(<App config={{ label: 'hi', attrs: { dangerouslySetInnerHTML: { __html: '<script>' }, onClick: 'x', style: 'y' } }} />); const p = s.all('div')[0].props; eq(Object.keys(p), ['children']); eq(s.text(), 'hi');"),
        ("keeps safe ones", "const s = await render(<App config={{ label: 'a', attrs: { title: 't', 'data-id': '7', 'aria-label': 'L', role: 'note', 'data-x': {} } }} />); const { children, ...rest } = s.all('div')[0].props; eq(rest, { title: 't', 'data-id': '7', 'aria-label': 'L', role: 'note' });"))

    lab(97, "Performance: batch updates from a store", """
Export createStore() returning { get, subscribe, addMany(list) } that notifies listeners once per addMany call, not once per item, and
default Count({ store, onRender }) which reads it with useSyncExternalStore and shows "N items".
""", """
import { useSyncExternalStore } from 'react';

export function createStore() {
  let items = [];
  const listeners = new Set();
  return {
    get: () => items,
    subscribe: (l) => { listeners.add(l); return () => listeners.delete(l); },
    addMany(list) {
      ⟦items = [...items, ...list];
      listeners.forEach((l) => l());¦for (const x of list) {
        items = [...items, x];
        listeners.forEach((l) => l());
      }⟧
    },
  };
}

export default function Count({ store, onRender = () => {} }) {
  const items = ⟦useSyncExternalStore(store.subscribe, store.get)¦store.get()⟧;
  onRender(items.length);
  return <p>{items.length} items</p>;
}
""",
        ("notifies once per batch", "const store = m.createStore(); let n = 0; store.subscribe(() => n++); store.addMany([1, 2, 3]); eq([n, store.get().length], [1, 3]);"),
        ("component follows the store", "const store = m.createStore(); const seen = []; const s = await render(<App store={store} onRender={(c) => seen.push(c)} />); await act(() => store.addMany(['a', 'b'])); eq(s.text(), '2 items'); eq(seen, [0, 2]);"))

    lab(98, "Observability: rate web vitals", """
Export p75(values) (nearest-rank, null for none) and default Vitals({ source }): source.subscribe(fn) delivers LCP samples in ms;
show "LCP <p75> ms: good|needs improvement|poor" (good <= 2500, poor > 4000) or "No data". Unsubscribe on unmount.
""", """
import { useState, useEffect } from 'react';

export function p75(values) {
  if (!values.length) return null;
  const sorted = ⟦[...values].sort((a, b) => a - b)¦[...values].sort()⟧;
  return sorted[Math.ceil(sorted.length * 0.75) - 1];
}

export default function Vitals({ source }) {
  const [samples, setSamples] = useState([]);
  useEffect(() => ⟦source.subscribe((v) => setSamples((s) => [...s, v]))¦undefined⟧, [source]);
  const value = p75(samples);
  if (value === null) return <p>No data</p>;
  const rating = ⟦value <= 2500 ? 'good' : value > 4000 ? 'poor' : 'needs improvement'¦'good'⟧;
  return <p>LCP {value} ms: {rating}</p>;
}
""",
        ("sorts numerically", "eq(m.p75([900, 10000, 2000, 300]), 2000); eq(m.p75([]), null); eq(m.p75([5]), 5);"),
        ("rates live samples", "let push, off = false; const source = { subscribe: (f) => { push = f; return () => { off = true; }; } }; const s = await render(<App source={source} />); eq(s.text(), 'No data'); await act(() => push(1200)); eq(s.text(), 'LCP 1200 ms: good'); await act(() => [4500, 5000, 3000].forEach(push)); eq(s.text(), 'LCP 4500 ms: poor'); await s.unmount(); eq(off, true);"))

    lab(99, "Context: nearest provider wins", """
Export Level({ children }) and useDepth(): each Level provides one more than the level outside it (0 outside any). The default
Tree({ node }) renders { name, children? } recursively as "<depth>:<name>" paragraphs using only context for the depth.
""", """
import { createContext, useContext } from 'react';

const Depth = createContext(0);

export const useDepth = () => useContext(Depth);

export function Level({ children }) {
  return <Depth.Provider value={⟦useDepth() + 1¦1⟧}>{children}</Depth.Provider>;
}

function Name({ name }) {
  return <p>{useDepth()}:{name}</p>;
}

export default function Tree({ node }) {
  return (
    ⟦<Level>¦<>⟧
      <Name name={node.name} />
      {(node.children || []).map((c) => <Tree key={c.name} node={c} />)}
    ⟦</Level>¦</>⟧
  );
}
""",
        ("depth follows the tree", "const node = { name: 'a', children: [{ name: 'b', children: [{ name: 'c' }] }, { name: 'd' }] }; const s = await render(<App node={node} />); eq(s.all('p').map((p) => s.text(p)), ['1:a', '2:b', '3:c', '2:d']);"),
        ("works outside and nested by hand", "const Show = () => <p>{m.useDepth()}</p>; const s = await render(<div><Show /><m.Level><m.Level><Show /></m.Level></m.Level></div>); eq(s.all('p').map((p) => s.text(p)), ['0', '2']);"))

    lab(100, "Testing: write a mini test runner component", """
Export default Runner({ tests }) where tests is [{ name, run }] and run may return a promise. A "Run" button executes them in order
and lists "PASS name" or "FAIL name: message", then "<passed>/<total> passed". The button is disabled while running.
""", """
import { useState } from 'react';

export default function Runner({ tests }) {
  const [lines, setLines] = useState([]);
  const [summary, setSummary] = useState('');
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    const out = [];
    let passed = 0;
    for (const t of tests) {
      try {
        ⟦await t.run();¦t.run();⟧
        passed++;
        out.push('PASS ' + t.name);
      } catch (e) {
        ⟦out.push('FAIL ' + t.name + ': ' + e.message);⟧
      }
    }
    setLines(out);
    setSummary(passed + '/' + tests.length + ' passed');
    setBusy(false);
  };
  return (
    <div>
      <button disabled={⟦busy¦false⟧} onClick={run}>Run</button>
      <ul>{lines.map((l) => <li key={l}>{l}</li>)}</ul>
      <p>{summary}</p>
    </div>
  );
}
""",
        ("reports sync and async failures", "const tests = [{ name: 'a', run() {} }, { name: 'b', run: async () => { throw new Error('nope'); } }, { name: 'c', run() { throw new Error('bad'); } }]; const s = await render(<App tests={tests} />); await click(s.getByText('Run')); await waitFor(() => assert(s.getByText('1/3 passed'))); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['PASS a', 'FAIL b: nope', 'FAIL c: bad']);"),
        ("disabled while running", "let done; const s = await render(<App tests={[{ name: 'slow', run: () => new Promise((r) => { done = r; }) }]} />); await click(s.getByText('Run')); eq(s.getByText('Run').props.disabled, true); await act(() => done()); await waitFor(() => eq(s.getByText('Run').props.disabled, false));"))
