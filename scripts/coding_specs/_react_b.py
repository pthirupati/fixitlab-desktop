"""React labs 026-050."""


def add(lab):
    lab(26, "Security: only safe link targets", """
UserLink({ href, children }) shows a link a user typed. Only http:, https: and mailto: URLs and same-site paths starting with a single
"/" may become an <a href>. Anything else renders the children in a <span>. External http(s) links also get
rel="noopener noreferrer" and target="_blank".
""", """
export default function UserLink({ href, children }) {
  const value = href.trim();
  const local = ⟦value.startsWith('/') && !value.startsWith('//')¦value.startsWith('/')⟧;
  const external = /^https?:\\/\\//i.test(value);
  const safe = ⟦local || external || /^mailto:/i.test(value)¦!value.startsWith('javascript:')⟧;
  if (!safe) return <span>{children}</span>;
  const extra = external ? ⟦{ target: '_blank', rel: 'noopener noreferrer' }¦{}⟧ : {};
  return <a href={value} {...extra}>{children}</a>;
}
""",
        ("blocks script URLs", "for (const href of ['javascript:alert(1)', ' JaVaScRiPt:alert(1)', 'data:text/html,x', '//evil.example/x']) { const s = await render(<App href={href}>x</App>); eq(s.all('a').length, 0, href); eq(s.text(), 'x'); }"),
        ("allows web, mail and local links", "for (const href of ['mailto:a@b.io', '/home']) { const s = await render(<App href={href}>x</App>); eq(s.all('a')[0].props.href, href); eq(s.all('a')[0].props.target, undefined); } const s = await render(<App href=\"https://example.com\">x</App>); eq(s.all('a')[0].props.rel, 'noopener noreferrer'); eq(s.all('a')[0].props.target, '_blank');"))

    lab(27, "Performance: keep callbacks stable", """
Picker({ items, onItem }) lists a memoized Item button per item plus a "Refresh" button that updates unrelated state. Clicking an
item calls onItem(name). Give Item a stable handler (useCallback) so Refresh re-renders no items. onItem(name) is also called by
each Item's render via props.onRender for the tests.
""", """
import { memo, useState, useCallback } from 'react';

const Item = memo(function Item({ name, onPick, onRender }) {
  onRender(name);
  return <button onClick={() => onPick(name)}>{name}</button>;
});

export default function Picker({ items, onItem, onRender }) {
  const [n, setN] = useState(0);
  const pick = ⟦useCallback((name) => onItem(name), [onItem])¦(name) => onItem(name)⟧;
  return (
    <div>
      <button onClick={() => setN(n + 1)}>Refresh</button>
      <p>{n}</p>
      {items.map((i) => <Item key={i} name={i} onPick={pick} onRender={onRender} />)}
    </div>
  );
}
""",
        ("refresh does not re-render items", "const seen = []; const onRender = (x) => seen.push(x), onItem = () => {}; const s = await render(<App items={['a', 'b']} onItem={onItem} onRender={onRender} />); await click(s.getByText('Refresh')); await click(s.getByText('Refresh')); eq(seen, ['a', 'b']);"),
        ("still reports picks", "const picked = []; const s = await render(<App items={['a', 'b']} onItem={(x) => picked.push(x)} onRender={() => {}} />); await click(s.getByText('b')); eq(picked, ['b']);"))

    lab(28, "Error boundaries: isolate each widget", """
Export default Dashboard({ widgets }) where each widget is { id, title, Component }. Wrap every widget in its own error boundary so
a crash shows role="alert" text "<title> is unavailable" while the others keep working. Errors in event handlers are not caught by
boundaries: the SaveButton({ save }) export must catch a throwing save() itself and show its message in role="alert".
""", """
import { Component, useState } from 'react';

class Guard extends Component {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? <p role="alert">{this.props.title} is unavailable</p> : this.props.children;
  }
}

export function SaveButton({ save }) {
  const [error, setError] = useState('');
  const onClick = () => {
    ⟦try {
      save();
      setError('');
    } catch (e) {
      setError(e.message);
    }¦save();⟧
  };
  return (
    <div>
      <button onClick={onClick}>Save</button>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

export default function Dashboard({ widgets }) {
  return (
    <div>
      {widgets.map(({ id, title, Component: Widget }) => (
        ⟦<Guard key={id} title={title}><Widget /></Guard>¦<Widget key={id} />⟧
      ))}
    </div>
  );
}
""",
        ("one crash stays contained", "const Bad = () => { throw new Error('x'); }; const Good = () => <p>chart</p>; const s = await render(<App widgets={[{ id: 1, title: 'CPU', Component: Bad }, { id: 2, title: 'Disk', Component: Good }]} />); eq(s.text(s.getByRole('alert')), 'CPU is unavailable'); assert(s.getByText('chart'));"),
        ("handler errors are caught by hand", "const s = await render(<m.SaveButton save={() => { throw new Error('disk full'); }} />); await click(s.getByText('Save')); eq(s.text(s.getByRole('alert')), 'disk full');"))

    lab(29, "Context: avoid a stale value", """
The LocaleProvider keeps the locale in state but consumers never update. Export LocaleProvider, useLocale and a default App with a
"Switch" button (en <-> fr) and a memoized Greeting that shows "Hello" or "Bonjour". Fix the provider value.
""", """
import { createContext, useContext, useState, useMemo, memo } from 'react';

const Locale = createContext({ locale: 'en', toggle() {} });

export function LocaleProvider({ children }) {
  const [locale, setLocale] = useState('en');
  const value = useMemo(
    () => ({ locale, toggle: () => setLocale((l) => (l === 'en' ? 'fr' : 'en')) }),
    [⟦locale¦⟧],
  );
  return <Locale.Provider value={value}>{children}</Locale.Provider>;
}

export const useLocale = () => useContext(Locale);

const Greeting = memo(function Greeting() {
  return <p>{useLocale().locale === 'en' ? 'Hello' : 'Bonjour'}</p>;
});

function Switch() {
  return <button onClick={useLocale().toggle}>Switch</button>;
}

export default function App() {
  return <LocaleProvider><Greeting /><Switch /></LocaleProvider>;
}
""",
        ("switches", "const s = await render(<App />); await click(s.getByText('Switch')); assert(s.getByText('Bonjour'));"),
        ("and back", "const s = await render(<App />); await click(s.getByText('Switch')); await click(s.getByText('Switch')); assert(s.getByText('Hello')); await click(s.getByText('Switch')); assert(s.getByText('Bonjour'));"))

    lab(30, "Testing: query by role and name", """
This Toolbar renders icon buttons that tests (and screen readers) cannot name. Export default Toolbar({ onAction }) with a
<nav aria-label="Formatting">, and three buttons showing only the symbols B, I and U but named "Bold", "Italic" and "Underline"
with aria-label. Each calls onAction with its name in lower case and toggles aria-pressed.
""", """
import { useState } from 'react';

const TOOLS = [['B', 'Bold'], ['I', 'Italic'], ['U', 'Underline']];

export default function Toolbar({ onAction }) {
  const [on, setOn] = useState({});
  const press = (name) => {
    setOn((o) => ({ ...o, [name]: !o[name] }));
    onAction(name.toLowerCase());
  };
  return (
    <nav ⟦aria-label="Formatting"⟧>
      {TOOLS.map(([symbol, name]) => (
        <button key={name} ⟦aria-label={name} aria-pressed={!!on[name]} ⟧onClick={() => press(name)}>{symbol}</button>
      ))}
    </nav>
  );
}
""",
        ("buttons are named", "const s = await render(<App onAction={() => {}} />); assert(s.getByRole('navigation', { name: 'Formatting' })); for (const name of ['Bold', 'Italic', 'Underline']) eq(s.getByRole('button', { name }).props['aria-pressed'], false);"),
        ("pressed state and actions", "const got = []; const s = await render(<App onAction={(a) => got.push(a)} />); await click(s.getByRole('button', { name: 'Italic' })); eq(s.getByRole('button', { name: 'Italic' }).props['aria-pressed'], true); eq(s.getByRole('button', { name: 'Bold' }).props['aria-pressed'], false); eq(got, ['italic']);"))

    lab(31, "Components: conditional class names", """
Export default Alert({ kind = 'info', dismissible, children }): a <div> with className "alert alert-<kind>" plus " dismissible" when
dismissible, role="alert" for kind "error" and role="status" otherwise. A dismissible alert has a "Close" button that removes it.
""", """
import { useState } from 'react';

export default function Alert({ kind = 'info', dismissible, children }) {
  const [gone, setGone] = useState(false);
  if (gone) return null;
  const className = ⟦['alert', 'alert-' + kind, dismissible && 'dismissible'].filter(Boolean).join(' ')¦'alert'⟧;
  return (
    <div className={className} role={⟦kind === 'error' ? 'alert' : 'status'¦'status'⟧}>
      {children}
      {dismissible && <button onClick={() => ⟦setGone(true)¦null⟧}>Close</button>}
    </div>
  );
}
""",
        ("classes and roles", "const s = await render(<App kind=\"error\">bad</App>); eq(s.getByRole('alert').props.className, 'alert alert-error'); const t = await render(<App dismissible>hi</App>); eq(t.getByRole('status').props.className, 'alert alert-info dismissible');"),
        ("closes", "const s = await render(<App dismissible>hi</App>); await click(s.getByText('Close')); eq(s.text(), '');"))

    lab(32, "State: several hooks, updated safely", """
Likes shows "N likes" and buttons "Like" (adds 1), "Like x3" (adds 3 by calling the single-like function three times) and a
checkbox "Mute" that hides the count. Make "Like x3" add three.
""", """
import { useState } from 'react';

export default function Likes() {
  const [likes, setLikes] = useState(0);
  const [muted, setMuted] = useState(false);
  const like = () => setLikes(⟦(n) => n + 1¦likes + 1⟧);
  const triple = () => { like(); like(); like(); };
  return (
    <div>
      {!muted && <p>{likes} likes</p>}
      <button onClick={like}>Like</button>
      <button onClick={triple}>Like x3</button>
      <label><input type="checkbox" checked={muted} onChange={(e) => setMuted(⟦e.target.checked¦false⟧)} />Mute</label>
    </div>
  );
}
""",
        ("triple adds three", "const s = await render(<App />); await click(s.getByText('Like x3')); assert(s.getByText('3 likes')); await click(s.getByText('Like')); assert(s.getByText('4 likes'));"),
        ("mute hides and restores", "const s = await render(<App />); await click(s.getByText('Like')); await click(s.getByRole('checkbox', { name: 'Mute' })); eq(s.queryByText('1 likes'), null); await click(s.getByRole('checkbox', { name: 'Mute' })); assert(s.getByText('1 likes'));"))

    lab(33, "Effects: debounce a search", """
Autocomplete({ search, delay = 300 }) has an input labelled "City". It calls search(text) (returning a promise of names) only after
the user stops typing for `delay` ms, never for text shorter than 2 characters, and lists the results in <li> elements.
""", """
import { useState, useEffect } from 'react';

export default function Autocomplete({ search, delay = 300 }) {
  const [text, setText] = useState('');
  const [names, setNames] = useState([]);
  useEffect(() => {
    if (text.length < 2) {
      setNames([]);
      return undefined;
    }
    ⟦const id = setTimeout(() => search(text).then(setNames), delay);
    return () => clearTimeout(id);¦search(text).then(setNames);⟧
  }, [text, delay, search]);
  return (
    <div>
      <label htmlFor="c">City</label>
      <input id="c" value={text} onChange={(e) => setText(e.target.value)} />
      <ul>{names.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}
""",
        ("waits for a pause", "const calls = []; const search = async (q) => { calls.push(q); return ['Oslo']; }; const s = await render(<App search={search} delay={30} />); for (const t of ['o', 'os', 'osl']) await change(s.getByLabelText('City'), t); eq(calls, []); await waitFor(() => assert(s.getByText('Oslo'))); eq(calls, ['osl']);"),
        ("short text clears", "const search = async () => ['Bern']; const s = await render(<App search={search} delay={5} />); await change(s.getByLabelText('City'), 'be'); await waitFor(() => assert(s.getByText('Bern'))); await change(s.getByLabelText('City'), 'b'); eq(s.queryByText('Bern'), null);"))

    lab(34, "Routing: pick the most specific route", """
Export default Routes({ path, routes }) where routes is [{ pattern, element }]. Render the element of the matching route. ":x"
matches one segment, a final "*" matches the rest. When several match, static segments beat parameters, and parameters beat "*".
Render "404" when none matches.
""", """
const parts = (p) => p.split('/').filter(Boolean);

function score(pattern, path) {
  const want = parts(pattern);
  const got = parts(path);
  let total = 0;
  for (let i = 0; i < want.length; i++) {
    if (want[i] === '*') return total + 1;
    if (i >= got.length) return -1;
    if (want[i].startsWith(':')) total += 10;
    else if (want[i] === got[i]) total += ⟦100¦10⟧;
    else return -1;
  }
  return want.length === got.length ? total + 5 : -1;
}

export default function Routes({ path, routes }) {
  const ranked = routes
    .map((r) => ({ r, s: score(r.pattern, path) }))
    .filter((x) => x.s >= 0)
    ⟦.sort((a, b) => b.s - a.s)¦⟧;
  return ranked.length ? ranked[0].r.element : <p>404</p>;
}
""",
        ("static wins over parameter", "const routes = [{ pattern: '/files/*', element: <p>any</p> }, { pattern: '/files/:id', element: <p>one</p> }, { pattern: '/files/new', element: <p>new</p> }]; const s = await render(<App path=\"/files/new\" routes={routes} />); eq(s.text(), 'new');"),
        ("parameter beats wildcard", "const routes = [{ pattern: '/files/*', element: <p>any</p> }, { pattern: '/files/:id', element: <p>one</p> }]; const s = await render(<App path=\"/files/7\" routes={routes} />); eq(s.text(), 'one'); await s.rerender(<App path=\"/files/7/raw\" routes={routes} />); eq(s.text(), 'any'); await s.rerender(<App path=\"/nope\" routes={routes} />); eq(s.text(), '404');"))

    lab(35, "Forms: one handler for many input types", """
Prefs({ onSave }) has a text input "Nickname", a number input "Age", a checkbox "Newsletter" and a <select> labelled "Plan"
(free, pro). Use one change handler keyed by the input's name. "Save" calls onSave with { nickname, age (a number),
newsletter (boolean), plan }.
""", """
import { useState } from 'react';

export default function Prefs({ onSave }) {
  const [form, setForm] = useState({ nickname: '', age: 0, newsletter: false, plan: 'free' });
  const change = (e) => {
    const { name, type, value, checked } = e.target;
    const next = ⟦type === 'checkbox' ? checked : type === 'number' ? Number(value) : value¦value⟧;
    setForm((f) => ({ ...f, [name]: next }));
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSave(form); }}>
      <label>Nickname<input name="nickname" value={form.nickname} onChange={change} /></label>
      <label htmlFor="age">Age</label>
      <input id="age" name="age" type="number" value={form.age} onChange={change} />
      <label htmlFor="news">Newsletter</label>
      <input id="news" name="newsletter" type="checkbox" checked={form.newsletter} onChange={change} />
      <label htmlFor="plan">Plan</label>
      <select id="plan" name="plan" value={form.plan} onChange={change}>
        <option value="free">Free</option>
        <option value="pro">Pro</option>
      </select>
      <button type="submit">Save</button>
    </form>
  );
}
""",
        ("saves typed values", "const got = []; const s = await render(<App onSave={(v) => got.push(v)} />); await change(s.getByLabelText('Nickname'), 'ace'); await change(s.getByLabelText('Age'), '41'); await click(s.getByLabelText('Newsletter')); await change(s.getByLabelText('Plan'), 'pro'); await click(s.getByText('Save')); eq(got, [{ nickname: 'ace', age: 41, newsletter: true, plan: 'pro' }]);"),
        ("checkbox can be unchecked", "const got = []; const s = await render(<App onSave={(v) => got.push(v)} />); await click(s.getByLabelText('Newsletter')); await click(s.getByLabelText('Newsletter')); await click(s.getByText('Save')); eq(got[0].newsletter, false);"))

    lab(36, "Accessibility: announce a progress bar", """
Export default Upload({ done, total }): a <div role="progressbar"> with aria-valuemin 0, aria-valuemax 100, aria-valuenow the rounded
percentage (never above 100, 0 when total is 0), aria-label "Upload", and visible text "N%". When complete also render
<p role="status">Upload complete</p>.
""", """
export default function Upload({ done, total }) {
  const percent = ⟦total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0¦done / total⟧;
  return (
    <div>
      <div role="progressbar" aria-label="Upload" ⟦aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}⟧>{percent}%</div>
      ⟦{percent === 100 && <p role="status">Upload complete</p>}⟧
    </div>
  );
}
""",
        ("exposes the value", "const s = await render(<App done={1} total={3} />); const bar = s.getByRole('progressbar', { name: 'Upload' }); eq([bar.props['aria-valuemin'], bar.props['aria-valuemax'], bar.props['aria-valuenow']], [0, 100, 33]); eq(s.queryByRole('status'), null);"),
        ("handles zero and complete", "const s = await render(<App done={0} total={0} />); eq(s.text(), '0%'); await s.rerender(<App done={12} total={10} />); eq(s.text(s.getByRole('progressbar')), '100%'); eq(s.text(s.getByRole('status')), 'Upload complete');"))

    lab(37, "Performance: keys that keep state with the row", """
Checklist({ items }) renders one Row per item with its own "done" checkbox state. When items are reordered or one is removed, each
checkbox must stay with its item. Fix the keys.
""", """
import { useState } from 'react';

function Row({ item }) {
  const [done, setDone] = useState(false);
  return (
    <li>
      <label><input type="checkbox" checked={done} onChange={(e) => setDone(e.target.checked)} />{item.label}</label>
    </li>
  );
}

export default function Checklist({ items }) {
  return <ul>{items.map((item, index) => <Row key={⟦item.id¦index⟧} item={item} />)}</ul>;
}
""",
        ("state follows the item", "const a = { id: 'a', label: 'A' }, b = { id: 'b', label: 'B' }; const s = await render(<App items={[a, b]} />); await click(s.getByLabelText('A')); await s.rerender(<App items={[b, a]} />); eq(s.getByLabelText('A').props.checked, true); eq(s.getByLabelText('B').props.checked, false);"),
        ("removal keeps state", "const a = { id: 'a', label: 'A' }, b = { id: 'b', label: 'B' }; const s = await render(<App items={[a, b]} />); await click(s.getByLabelText('B')); await s.rerender(<App items={[b]} />); eq(s.getByLabelText('B').props.checked, true);"))

    lab(38, "Observability: report render errors", """
Export default Reporter({ report, children }), an error boundary that calls report({ message, stack }) where stack is the component
stack React gives componentDidCatch, and renders "Something went wrong". Anything thrown that is not an Error is reported with its
String() value.
""", """
import { Component } from 'react';

export default class Reporter extends Component {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error, info) {
    ⟦const message = error instanceof Error ? error.message : String(error);
    this.props.report({ message, stack: info.componentStack });⟧
  }
  render() {
    return this.state.failed ? <p>Something went wrong</p> : this.props.children;
  }
}
""",
        ("reports message and stack", "const got = []; const Broken = () => { throw new Error('kaput'); }; const s = await render(<App report={(r) => got.push(r)}><Broken /></App>); eq(s.text(), 'Something went wrong'); eq(got.length, 1); eq(got[0].message, 'kaput'); assert(typeof got[0].stack === 'string' && got[0].stack.includes('at '), 'stack should be the component stack');"),
        ("handles non-errors", "const got = []; const Odd = () => { throw 'plain text'; }; await render(<App report={(r) => got.push(r)}><Odd /></App>); eq(got[0].message, 'plain text');"))

    lab(39, "State: restore a saved draft", """
Note({ storage }) is a textarea labelled "Note". It starts with storage.getItem('note') (or ''), saves every change with
storage.setItem('note', text), and has a "Clear" button that empties it and calls storage.removeItem('note'). Read storage only once.
""", """
import { useState } from 'react';

export default function Note({ storage }) {
  const [text, setText] = useState(⟦() => storage.getItem('note') || ''¦''⟧);
  const edit = (value) => {
    setText(value);
    ⟦storage.setItem('note', value);⟧
  };
  const clear = () => {
    setText('');
    ⟦storage.removeItem('note');⟧
  };
  return (
    <div>
      <label htmlFor="n">Note</label>
      <textarea id="n" value={text} onChange={(e) => edit(e.target.value)} />
      <button onClick={clear}>Clear</button>
    </div>
  );
}
""",
        ("restores and saves", "const data = { note: 'hi' }; let reads = 0; const storage = { getItem: (k) => { reads++; return data[k] ?? null; }, setItem: (k, v) => { data[k] = v; }, removeItem: (k) => { delete data[k]; } }; const s = await render(<App storage={storage} />); eq(s.getByLabelText('Note').props.value, 'hi'); await change(s.getByLabelText('Note'), 'hello'); eq(data.note, 'hello'); eq(reads, 1);"),
        ("clears", "const data = { note: 'x' }; const storage = { getItem: (k) => data[k] ?? null, setItem: (k, v) => { data[k] = v; }, removeItem: (k) => { delete data[k]; } }; const s = await render(<App storage={storage} />); await click(s.getByText('Clear')); eq(s.getByLabelText('Note').props.value, ''); eq('note' in data, false);"))

    lab(40, "Testing: write a test for async loading", """
Export async function testProfile(Profile, { render, waitFor, assert }). Profile takes a `load` prop returning a promise of a name.
Your test must render it with your own load function and fail unless it first shows "Loading", then the loaded name, and shows
"Failed" when load rejects.
""", """
export async function testProfile(Profile, { render, waitFor, assert }) {
  ⟦let resolve;
  const ok = await render(<Profile load={() => new Promise((r) => { resolve = r; })} />);
  assert(ok.queryByText('Loading'), 'shows Loading first');
  resolve('Grace');
  await waitFor(() => assert(ok.queryByText('Grace'), 'shows the name'), 200);
  const bad = await render(<Profile load={() => Promise.reject(new Error('down'))} />);
  await waitFor(() => assert(bad.queryByText('Failed'), 'shows Failed'), 200);⟧
}
""",
        ("accepts a correct component", "const { useState, useEffect } = React; function Profile({ load }) { const [t, set] = useState('Loading'); useEffect(() => { load().then(set, () => set('Failed')); }, []); return <p>{t}</p>; } await m.testProfile(Profile, { render, waitFor, assert });"),
        ("rejects broken components", "const { useState, useEffect } = React; const make = (first, ok, bad) => function P({ load }) { const [t, set] = useState(first); useEffect(() => { load().then((n) => set(ok ?? n), () => set(bad)); }, []); return <p>{t}</p>; }; const tools = { render, waitFor, assert }; await rejects(m.testProfile(make('', null, 'Failed'), tools)); await rejects(m.testProfile(make('Loading', 'x', 'Failed'), tools)); await rejects(m.testProfile(make('Loading', null, 'Loading'), tools));"))

    lab(41, "Components: compound tabs", """
Export default Tabs({ tabs }) where tabs is [{ id, label, content }]. Buttons with role="tab" and aria-selected show each label; only
the selected tab's content is rendered inside <div role="tabpanel">. The first tab starts selected.
""", """
import { useState } from 'react';

export default function Tabs({ tabs }) {
  const [active, setActive] = useState(⟦tabs[0].id¦null⟧);
  const current = tabs.find((t) => t.id === active);
  return (
    <div>
      <div role="tablist">
        {tabs.map((t) => (
          <button key={t.id} role="tab" aria-selected={⟦t.id === active¦false⟧} onClick={() => ⟦setActive(t.id)¦null⟧}>{t.label}</button>
        ))}
      </div>
      <div role="tabpanel">{current && current.content}</div>
    </div>
  );
}
""",
        ("first tab is selected", "const tabs = [{ id: 'a', label: 'One', content: 'first' }, { id: 'b', label: 'Two', content: 'second' }]; const s = await render(<App tabs={tabs} />); eq(s.getByRole('tab', { name: 'One' }).props['aria-selected'], true); eq(s.text(s.getByRole('tabpanel')), 'first');"),
        ("switching", "const tabs = [{ id: 'a', label: 'One', content: 'first' }, { id: 'b', label: 'Two', content: 'second' }]; const s = await render(<App tabs={tabs} />); await click(s.getByRole('tab', { name: 'Two' })); eq(s.text(s.getByRole('tabpanel')), 'second'); eq(s.getByRole('tab', { name: 'One' }).props['aria-selected'], false);"))

    lab(42, "State: derive, do not duplicate", """
Basket({ products }) lists each product { id, name, price } with an "Add <name>" button. It shows "Items: N" and "Total: X" (two
decimals). The total is currently kept in separate state and drifts after "Empty". Keep only the list of added ids in state.
""", """
import { useState } from 'react';

export default function Basket({ products }) {
  const [ids, setIds] = useState([]);
  const total = ⟦ids.reduce((sum, id) => sum + products.find((p) => p.id === id).price, 0)¦0⟧;
  return (
    <div>
      {products.map((p) => <button key={p.id} onClick={() => setIds([...ids, p.id])}>Add {p.name}</button>)}
      <button onClick={() => setIds([])}>Empty</button>
      <p>Items: {ids.length}</p>
      <p>Total: {total.toFixed(2)}</p>
    </div>
  );
}
""",
        ("adds up", "const products = [{ id: 1, name: 'pen', price: 1.1 }, { id: 2, name: 'pad', price: 2.2 }]; const s = await render(<App products={products} />); await click(s.getByRole('button', { name: /pen/ })); await click(s.getByRole('button', { name: /pad/ })); assert(s.getByText('Total: 3.30'));"),
        ("empty resets and prices are live", "const s = await render(<App products={[{ id: 1, name: 'pen', price: 1 }]} />); await click(s.getByRole('button', { name: /pen/ })); await s.rerender(<App products={[{ id: 1, name: 'pen', price: 4 }]} />); assert(s.getByText('Total: 4.00')); await click(s.getByText('Empty')); assert(s.getByText('Total: 0.00'));"))

    lab(43, "Effects: listen to a shared event source", """
Export a custom hook useWindowWidth(win) returning win.innerWidth and updating on "resize" (win has addEventListener and
removeEventListener), and a default component Layout({ win }) showing "mobile" below 600, else "desktop". Remove the exact
listener that was added.
""", """
import { useState, useEffect } from 'react';

export function useWindowWidth(win) {
  const [width, setWidth] = useState(win.innerWidth);
  useEffect(() => {
    const onResize = () => setWidth(win.innerWidth);
    win.addEventListener('resize', onResize);
    ⟦return () => win.removeEventListener('resize', onResize);⟧
  }, [win]);
  return width;
}

export default function Layout({ win }) {
  return <p>{⟦useWindowWidth(win) < 600 ? 'mobile' : 'desktop'¦'desktop'⟧}</p>;
}
""",
        ("follows resize", "const fns = new Set(); const win = { innerWidth: 500, addEventListener: (t, f) => fns.add(f), removeEventListener: (t, f) => fns.delete(f) }; const s = await render(<App win={win} />); eq(s.text(), 'mobile'); await act(() => { win.innerWidth = 900; fns.forEach((f) => f()); }); eq(s.text(), 'desktop');"),
        ("cleans up", "const fns = new Set(); const win = { innerWidth: 800, addEventListener: (t, f) => fns.add(f), removeEventListener: (t, f) => fns.delete(f) }; const s = await render(<App win={win} />); eq(fns.size, 1); await s.unmount(); eq(fns.size, 0);"))

    lab(44, "Routing: nested layout with an active link", """
Export default App({ initial = '/settings/profile' }). A sidebar <nav> has links "Profile" and "Billing" under /settings; the active
one has aria-current="page". The layout always shows <h1>Settings</h1> and the matching page heading <h2> ("Your profile" or
"Invoices") and /settings alone redirects to profile.
""", """
import { useState } from 'react';

const PAGES = { '/settings/profile': ['Profile', 'Your profile'], '/settings/billing': ['Billing', 'Invoices'] };

export default function App({ initial = '/settings/profile' }) {
  const [path, setPath] = useState(initial);
  const current = ⟦path === '/settings' ? '/settings/profile' : path¦path⟧;
  return (
    <div>
      <h1>Settings</h1>
      <nav>
        {Object.entries(PAGES).map(([to, [label]]) => (
          <a key={to} href={to} aria-current={⟦to === current ? 'page' : undefined¦undefined⟧} onClick={(e) => { e.preventDefault(); setPath(to); }}>{label}</a>
        ))}
      </nav>
      {PAGES[current] && <h2>{PAGES[current][1]}</h2>}
    </div>
  );
}
""",
        ("marks the active link", "const s = await render(<App />); eq(s.getByRole('link', { name: 'Profile' }).props['aria-current'], 'page'); await click(s.getByRole('link', { name: 'Billing' })); eq(s.getByRole('link', { name: 'Billing' }).props['aria-current'], 'page'); eq(s.getByRole('link', { name: 'Profile' }).props['aria-current'], undefined); assert(s.getByText('Invoices'));"),
        ("redirects the bare path", "const s = await render(<App initial=\"/settings\" />); assert(s.getByText('Your profile')); eq(s.getByRole('link', { name: 'Profile' }).props['aria-current'], 'page');"))

    lab(45, "Forms: a list of fields that grows", """
Invite({ onSend }) has email inputs labelled "Email 1", "Email 2"..., buttons "Add another" (max 3) and "Remove <n>" (never remove the
last one), and "Send" which calls onSend with the non-empty trimmed values.
""", """
import { useState, useRef } from 'react';

export default function Invite({ onSend }) {
  const next = useRef(1);
  const [fields, setFields] = useState([{ id: 0, value: '' }]);
  const set = (id, value) => setFields((f) => f.map((x) => (x.id === id ? { ...x, value } : x)));
  const add = () => ⟦setFields((f) => (f.length >= 3 ? f : [...f, { id: next.current++, value: '' }]))¦undefined⟧;
  const remove = (id) => setFields((f) => ⟦(f.length === 1 ? f : f.filter((x) => x.id !== id))¦f⟧);
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSend(⟦fields.map((x) => x.value.trim()).filter(Boolean)¦fields⟧); }}>
      {fields.map((f, i) => (
        <div key={f.id}>
          <label htmlFor={'e' + f.id}>Email {i + 1}</label>
          <input id={'e' + f.id} value={f.value} onChange={(e) => set(f.id, e.target.value)} />
          <button type="button" onClick={() => remove(f.id)}>Remove {i + 1}</button>
        </div>
      ))}
      <button type="button" onClick={add}>Add another</button>
      <button type="submit">Send</button>
    </form>
  );
}
""",
        ("adds up to three", "const got = []; const s = await render(<App onSend={(v) => got.push(v)} />); for (let i = 0; i < 5; i++) await click(s.getByText('Add another')); eq(s.all('input').length, 3); await change(s.getByLabelText('Email 1'), ' a@x.io '); await change(s.getByLabelText('Email 3'), 'c@x.io'); await click(s.getByText('Send')); eq(got, [['a@x.io', 'c@x.io']]);"),
        ("removes the right one", "const s = await render(<App onSend={() => {}} />); await click(s.getByText('Add another')); await change(s.getByLabelText('Email 1'), 'one'); await change(s.getByLabelText('Email 2'), 'two'); await click(s.getByRole('button', { name: /Remove\\s*1/ })); eq(s.getByLabelText('Email 1').props.value, 'two'); await click(s.getByRole('button', { name: /Remove\\s*1/ })); eq(s.all('input').length, 1);"))

    lab(46, "Accessibility: arrow keys in a menu", """
Export default Menu({ items, onSelect }): a <ul role="menu"> of <li role="menuitem">. Exactly one item has tabIndex 0 (the active one),
the others -1. ArrowDown/ArrowUp move with wrap-around, Home/End jump, Enter calls onSelect(item). Handle onKeyDown on the <ul> and
call preventDefault for those keys.
""", """
import { useState } from 'react';

export default function Menu({ items, onSelect }) {
  const [active, setActive] = useState(0);
  const onKeyDown = (e) => {
    const last = items.length - 1;
    const moves = {
      ArrowDown: ⟦active === last ? 0 : active + 1¦active + 1⟧,
      ArrowUp: ⟦active === 0 ? last : active - 1¦active - 1⟧,
      Home: 0,
      End: last,
    };
    if (e.key in moves) {
      ⟦e.preventDefault();⟧
      setActive(moves[e.key]);
    } else if (e.key === 'Enter') ⟦onSelect(items[active])¦null⟧;
  };
  return (
    <ul role="menu" onKeyDown={onKeyDown}>
      {items.map((item, i) => <li key={item} role="menuitem" tabIndex={⟦i === active ? 0 : -1¦0⟧}>{item}</li>)}
    </ul>
  );
}
""",
        ("moves and wraps", "const s = await render(<App items={['a', 'b', 'c']} onSelect={() => {}} />); const menu = s.getByRole('menu'); const active = () => s.getAllByRole('menuitem').filter((e) => e.props.tabIndex === 0).map((e) => s.text(e)); eq(active(), ['a']); const ev = await fire(menu, 'onKeyDown', { key: 'ArrowUp' }); assert(ev.defaultPrevented); eq(active(), ['c']); await fire(menu, 'onKeyDown', { key: 'ArrowDown' }); eq(active(), ['a']);"),
        ("home, end and enter", "const got = []; const s = await render(<App items={['a', 'b', 'c']} onSelect={(x) => got.push(x)} />); const menu = s.getByRole('menu'); await fire(menu, 'onKeyDown', { key: 'End' }); await fire(menu, 'onKeyDown', { key: 'Enter' }); await fire(menu, 'onKeyDown', { key: 'Home' }); await fire(menu, 'onKeyDown', { key: 'Enter' }); eq(got, ['c', 'a']);"))

    lab(47, "Performance: keep typing responsive", """
Filterable({ items, onListRender }) has an input "Filter" and a slow list component. Pass useDeferredValue(query) to a memoized
List so the input updates first. List calls onListRender(query) on every render and shows the matching items.
""", """
import { memo, useState, useDeferredValue } from 'react';

const List = ⟦memo(¦⟧function List({ items, query, onListRender }) {
  onListRender(query);
  return <ul>{items.filter((i) => i.includes(query)).map((i) => <li key={i}>{i}</li>)}</ul>;
}⟦)¦⟧;

export default function Filterable({ items, onListRender }) {
  const [query, setQuery] = useState('');
  const [hover, setHover] = useState(false);
  const deferred = ⟦useDeferredValue(query)¦query⟧;
  return (
    <div onMouseEnter={() => setHover(true)}>
      <label htmlFor="f">Filter</label>
      <input id="f" value={query} onChange={(e) => setQuery(e.target.value)} />
      <p>{hover ? 'hovering' : 'idle'}</p>
      <List items={items} query={deferred} onListRender={onListRender} />
    </div>
  );
}
""",
        ("unrelated updates skip the list", "const seen = []; const onListRender = (q) => seen.push(q); const items = ['ant', 'bee']; const s = await render(<App items={items} onListRender={onListRender} />); await fire(s.all('div')[0], 'onMouseEnter'); assert(s.getByText('hovering')); eq(seen, ['']);"),
        ("filters", "const s = await render(<App items={['ant', 'bee']} onListRender={() => {}} />); await change(s.getByLabelText('Filter'), 'be'); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['bee']);"))

    lab(48, "Observability: record what the user did", """
Export default Tracker({ track, children }). It provides context so that the exported TrackedButton({ name, onClick, children }) calls
track('click', name) before its own onClick, and Tracker calls track('view', page) once on mount and again when the `page` prop
changes.
""", """
import { createContext, useContext, useEffect } from 'react';

const Track = createContext(() => {});

export default function Tracker({ track, page, children }) {
  useEffect(() => {
    ⟦track('view', page);⟧
  }, [⟦page¦track⟧]);
  return <Track.Provider value={⟦track¦() => {}⟧}>{children}</Track.Provider>;
}

export function TrackedButton({ name, onClick, children }) {
  const track = useContext(Track);
  return (
    <button onClick={() => {
      ⟦track('click', name);⟧
      if (onClick) onClick();
    }}>{children}</button>
  );
}
""",
        ("views once per page", "const got = []; const track = (...a) => got.push(a.join(':')); const s = await render(<App track={track} page=\"home\" />); await s.rerender(<App track={track} page=\"home\" />); await s.rerender(<App track={track} page=\"cart\" />); eq(got, ['view:home', 'view:cart']);"),
        ("clicks are tracked in order", "const got = []; const s = await render(<App track={(...a) => got.push(a.join(':'))} page=\"p\"><m.TrackedButton name=\"buy\" onClick={() => got.push('clicked')}>Buy</m.TrackedButton></App>); await click(s.getByText('Buy')); eq(got.slice(1), ['click:buy', 'clicked']);"))

    lab(49, "Context: re-render only the consumer that needs it", """
Export default App({ onRender }) with a Provider of two contexts: a count and a setter. The IncButton (name "IncButton") only needs
the setter and Display ("Display") only the count; each calls onRender(name) when it renders. Clicking "+" must not re-render IncButton.
""", """
import { createContext, useContext, useState, memo } from 'react';

const Count = createContext(0);
const SetCount = createContext(() => {});

const IncButton = memo(function IncButton({ onRender }) {
  onRender('IncButton');
  const set = useContext(SetCount);
  return <button onClick={() => set((n) => n + 1)}>+</button>;
});

const Display = memo(function Display({ onRender }) {
  onRender('Display');
  return <p>Count {⟦useContext(Count)¦0⟧}</p>;
});

export default function App({ onRender }) {
  const [count, setCount] = useState(0);
  return (
    <SetCount.Provider value={⟦setCount¦(f) => setCount(f)⟧}>
      <Count.Provider value={count}>
        <IncButton onRender={onRender} />
        <Display onRender={onRender} />
      </Count.Provider>
    </SetCount.Provider>
  );
}
""",
        ("only the display updates", "const seen = []; const onRender = (n) => seen.push(n); const s = await render(<App onRender={onRender} />); await click(s.getByText('+')); await click(s.getByText('+')); assert(s.getByText('Count 2')); eq(seen.filter((n) => n === 'IncButton').length, 1);"),
        ("display renders per change", "const seen = []; const onRender = (n) => seen.push(n); const s = await render(<App onRender={onRender} />); await click(s.getByText('+')); eq(seen.filter((n) => n === 'Display').length, 2);"))

    lab(50, "Testing: fake a server for a component", """
Export function makeFakeApi(routes) returning { fetch(url), calls }: fetch resolves to { ok, status, json() } from routes[url]
(404 and ok false when missing) and records each url in calls. The default component Users({ api }) loads "/users" through
api.fetch and lists the names, or shows "Error <status>".
""", """
import { useState, useEffect } from 'react';

export function makeFakeApi(routes) {
  const calls = [];
  return {
    calls,
    async fetch(url) {
      ⟦calls.push(url);
      const found = Object.prototype.hasOwnProperty.call(routes, url);
      return { ok: found, status: found ? 200 : 404, json: async () => routes[url] };⟧
    },
  };
}

export default function Users({ api }) {
  const [state, setState] = useState({ users: null, error: null });
  useEffect(() => {
    api.fetch('/users').then(async (res) => {
      ⟦if (!res.ok) return setState({ users: null, error: res.status });
      setState({ users: await res.json(), error: null });⟧
    });
  }, [api]);
  if (state.error) return <p>Error {state.error}</p>;
  return <ul>{(state.users || []).map((u) => <li key={u.name}>{u.name}</li>)}</ul>;
}
""",
        ("lists from the fake", "const api = m.makeFakeApi({ '/users': [{ name: 'Ada' }] }); const s = await render(<App api={api} />); await waitFor(() => assert(s.getByText('Ada'))); eq(api.calls, ['/users']);"),
        ("missing route is a 404", "const s = await render(<App api={m.makeFakeApi({})} />); await waitFor(() => eq(s.text(), 'Error 404'));"))
