"""React labs 001-025."""


def add(lab):
    # 001-010
    lab(1, "Components: greet with props", """
Export a default component Greeting that renders <h1>Hello, {name}</h1>. When no name prop is given it greets "friend".
""", """
export default function Greeting({ name⟦ = 'friend'⟧ }) {
  return ⟦<h1>Hello, {name}</h1>⟧;
}
""",
        ("greets by name", "const s = await render(<App name=\"Ada\" />); eq(s.getByRole('heading').props.children.join(''), 'Hello, Ada');"),
        ("has a default", "const s = await render(<App />); eq(s.text(), 'Hello, friend');"))

    lab(2, "State: a counter with useState", """
Export a default component Counter. It shows "Count: N" in a <p>, starting at the prop `start` (default 0), with a button
"Add one" and a button "Reset" that returns to `start`.
""", """
import { useState } from 'react';

export default function Counter({ start = 0 }) {
  const [count, setCount] = useState(⟦start¦0⟧);
  return (
    <div>
      <p>Count: {count}</p>
      <button onClick={⟦() => setCount((c) => c + 1)¦undefined⟧}>Add one</button>
      <button onClick={⟦() => setCount(start)¦undefined⟧}>Reset</button>
    </div>
  );
}
""",
        ("counts up", "const s = await render(<App />); await click(s.getByText('Add one')); await click(s.getByText('Add one')); assert(s.getByText('Count: 2'));"),
        ("starts at start and resets", "const s = await render(<App start={5} />); assert(s.getByText('Count: 5')); await click(s.getByText('Add one')); await click(s.getByText('Reset')); assert(s.getByText('Count: 5'));"))

    lab(3, "Effects: subscribe and clean up with useEffect", """
Export a default component Status that takes a `source` object with subscribe(listener) returning an unsubscribe function.
It shows "offline" until the source calls the listener with a new text, then shows that text. It must subscribe in an effect,
unsubscribe on unmount, and resubscribe when `source` changes.
""", """
import { useState, useEffect } from 'react';

export default function Status({ source }) {
  const [text, setText] = useState('offline');
  useEffect(() => {
    ⟦return source.subscribe(setText);⟧
  }, [⟦source⟧]);
  return <p>{text}</p>;
}
""",
        ("shows what the source sends", "let push; const source = { subscribe(f) { push = f; return () => {}; } }; const s = await render(<App source={source} />); eq(s.text(), 'offline'); await act(() => push('online')); eq(s.text(), 'online');"),
        ("unsubscribes on change and unmount", "let live = 0; const make = () => ({ subscribe() { live++; return () => { live--; }; } }); const s = await render(<App source={make()} />); eq(live, 1); await s.rerender(<App source={make()} />); eq(live, 1); await s.unmount(); eq(live, 0);"))

    lab(4, "Routing: render the page for the current path", """
Export a default component Router with a prop `initialPath` (default "/"). It renders a <nav> with two links, Home (href "/")
and About (href "/about"). Clicking a link calls preventDefault and shows that page without a reload. "/" shows the heading
"Home", "/about" shows "About us", anything else shows "Not found".
""", """
import { useState } from 'react';

const PAGES = { '/': 'Home', '/about': 'About us' };

export default function Router({ initialPath = '/' }) {
  const [path, setPath] = useState(initialPath);
  const go = (to) => (event) => {
    ⟦event.preventDefault();
    setPath(to);⟧
  };
  return (
    <div>
      <nav>
        <a href="/" onClick={go('/')}>Home</a>
        <a href="/about" onClick={go('/about')}>About</a>
      </nav>
      <h1>{⟦PAGES[path] || 'Not found'¦'Home'⟧}</h1>
    </div>
  );
}
""",
        ("navigates on click", "const s = await render(<App />); const e = await click(s.getByRole('link', { name: 'About' })); assert(e.defaultPrevented, 'the link must not reload the page'); eq(s.text(s.getByRole('heading')), 'About us'); await click(s.getByRole('link', { name: 'Home' })); eq(s.text(s.getByRole('heading')), 'Home');"),
        ("unknown paths", "const s = await render(<App initialPath=\"/nope\" />); eq(s.text(s.getByRole('heading')), 'Not found');"))

    lab(5, "Forms: a controlled sign-up input", """
Export a default component Signup with a prop onSubmit. It has a labelled input "Email" kept in state, and a submit button
"Sign up" that is disabled until the value contains "@". Submitting the form calls preventDefault and onSubmit(email trimmed).
""", """
import { useState } from 'react';

export default function Signup({ onSubmit }) {
  const [email, setEmail] = useState('');
  const submit = (event) => {
    ⟦event.preventDefault();
    onSubmit(email.trim());⟧
  };
  return (
    <form onSubmit={submit}>
      <label htmlFor="email">Email</label>
      <input id="email" value={email} onChange={⟦(e) => setEmail(e.target.value)¦() => {}⟧} />
      <button type="submit" disabled={⟦!email.includes('@')¦false⟧}>Sign up</button>
    </form>
  );
}
""",
        ("enables when the value looks like an email", "const s = await render(<App onSubmit={() => {}} />); eq(s.getByRole('button').props.disabled, true); await change(s.getByLabelText('Email'), 'a@b.io'); eq(s.getByRole('button').props.disabled, false); eq(s.getByLabelText('Email').props.value, 'a@b.io');"),
        ("submits the trimmed value", "const got = []; const s = await render(<App onSubmit={(v) => got.push(v)} />); await change(s.getByLabelText('Email'), '  a@b.io '); await click(s.getByRole('button')); eq(got, ['a@b.io']);"))

    lab(6, "Accessibility: a disclosure that screen readers understand", """
Export a default component Disclosure with props title and children. A button showing the title has aria-expanded
("true"/"false" booleans) and aria-controls="panel". The panel is a <div id="panel"> with the children, rendered only while open.
""", """
import { useState } from 'react';

export default function Disclosure({ title, children }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button ⟦aria-expanded={open} aria-controls="panel" ⟧onClick={() => setOpen((o) => !o)}>{title}</button>
      ⟦{open && <div id="panel">{children}</div>}¦<div id="panel">{children}</div>⟧
    </div>
  );
}
""",
        ("starts closed", "const s = await render(<App title=\"More\">secret</App>); eq(s.getByRole('button').props['aria-expanded'], false); eq(s.queryByText('secret'), null);"),
        ("opens and closes", "const s = await render(<App title=\"More\">secret</App>); await click(s.getByRole('button', { name: 'More' })); eq(s.getByRole('button').props['aria-expanded'], true); eq(s.getByRole('button').props['aria-controls'], 'panel'); assert(s.getByText('secret')); await click(s.getByRole('button')); eq(s.queryByText('secret'), null);"))

    lab(7, "Performance: skip re-renders with memo", """
Export a component Row (wrapped in React.memo) that calls props.onRender(label) each time it renders and shows the label in an <li>,
and a default component Board with props items and onRender: a button "Tick" updates a counter shown as "Ticks: N" above a <ul>
of Rows. Ticking must not re-render any Row.
""", """
import { memo, useState, useCallback } from 'react';

export const Row = ⟦memo(¦⟧function Row({ label, onRender }) {
  onRender(label);
  return <li>{label}</li>;
}⟦)¦⟧;

export default function Board({ items, onRender }) {
  const [ticks, setTicks] = useState(0);
  return (
    <div>
      <button onClick={() => setTicks(ticks + 1)}>Tick</button>
      <p>Ticks: {ticks}</p>
      <ul>{items.map((item) => <Row key={item} label={item} onRender={onRender} />)}</ul>
    </div>
  );
}
""",
        ("ticking keeps rows", "const seen = []; const onRender = (x) => seen.push(x); const items = ['a', 'b']; const s = await render(<App items={items} onRender={onRender} />); await click(s.getByText('Tick')); await click(s.getByText('Tick')); assert(s.getByText('Ticks: 2')); eq(seen, ['a', 'b']);"),
        ("new items still render", "const seen = []; const onRender = (x) => seen.push(x); const s = await render(<App items={['a']} onRender={onRender} />); await s.rerender(<App items={['a', 'c']} onRender={onRender} />); eq(seen, ['a', 'c']);"))

    lab(8, "Error boundaries: catch a render crash", """
Export a class ErrorBoundary (also the default export) with props fallback and children. It renders its children until one of them
throws while rendering, then renders <p role="alert">{fallback}</p>. It calls props.onError(error.message) once if given.
""", """
import { Component } from 'react';

export class ErrorBoundary extends Component {
  state = { failed: false };
  ⟦static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error) {
    if (this.props.onError) this.props.onError(error.message);
  }⟧

  render() {
    ⟦if (this.state.failed) return <p role="alert">{this.props.fallback}</p>;⟧
    return this.props.children;
  }
}

export default ErrorBoundary;
""",
        ("passes children through", "const s = await render(<App fallback=\"x\"><p>fine</p></App>); eq(s.text(), 'fine');"),
        ("shows the fallback and reports", "const Bomb = () => { throw new Error('boom'); }; const got = []; const s = await render(<App fallback=\"Something broke\" onError={(m) => got.push(m)}><Bomb /></App>); eq(s.text(s.getByRole('alert')), 'Something broke'); eq(got, ['boom']);"))

    lab(9, "Context: share a theme without prop drilling", """
Create a context for a theme. Export ThemeProvider (keeps "light" or "dark" in state, starting light), a hook useTheme() that
returns { theme, toggle }, and a default component App: a ThemeProvider around a Toolbar whose button reads "Theme: light" and
toggles the theme. useTheme() outside a provider must throw an Error whose message mentions "ThemeProvider".
""", """
import { createContext, useContext, useState } from 'react';

const ThemeContext = createContext(null);

export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState('light');
  const toggle = () => setTheme((t) => (t === 'light' ? 'dark' : 'light'));
  return <ThemeContext.Provider value={⟦{ theme, toggle }¦null⟧}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const value = useContext(ThemeContext);
  ⟦if (!value) throw new Error('useTheme must be used inside ThemeProvider');⟧
  return value;
}

function Toolbar() {
  const { theme, toggle } = useTheme();
  return <button onClick={toggle}>Theme: {theme}</button>;
}

export default function App() {
  return <ThemeProvider><Toolbar /></ThemeProvider>;
}
""",
        ("toggles", "const s = await render(<App />); await click(s.getByRole('button')); eq(s.text(), 'Theme: dark'); await click(s.getByRole('button')); eq(s.text(), 'Theme: light');"),
        ("requires the provider", "const Lone = () => { m.useTheme(); return null; }; let message = ''; try { await render(<Lone />); } catch (e) { message = e.message; } assert(/ThemeProvider/.test(message), 'expected a clear error, got: ' + message);"))

    lab(10, "Testing: write a test that catches a broken counter", """
Export async function testCounter(Counter, { render, click, assert }). Render <Counter />, and fail (with assert) unless it starts
at "Count: 0", shows "Count: 2" after clicking "Add" twice, and "Count: 0" after clicking "Reset". The checks run your test
against a correct counter and against broken ones.
""", """
export async function testCounter(Counter, { render, click, assert }) {
  const screen = await render(<Counter />);
  ⟦assert(screen.queryByText('Count: 0'), 'starts at 0');
  await click(screen.getByText('Add'));
  await click(screen.getByText('Add'));
  assert(screen.queryByText('Count: 2'), 'adds one per click');
  await click(screen.getByText('Reset'));
  assert(screen.queryByText('Count: 0'), 'reset goes back to 0');⟧
}
""",
        ("passes a correct counter and catches a stuck one", "const { useState } = React; const make = (step, back) => function C() { const [n, set] = useState(0); return <div><p>Count: {n}</p><button onClick={() => set(n + step)}>Add</button><button onClick={() => set(back ?? n)}>Reset</button></div>; }; const tools = { render, click, assert }; await m.testCounter(make(1, 0), tools); await rejects(m.testCounter(make(0, 0), tools));"),
        ("catches a double step and a dead reset", "const { useState } = React; const make = (first, step, back) => function C() { const [n, set] = useState(first); return <div><p>Count: {n}</p><button onClick={() => set(n + step)}>Add</button><button onClick={() => set(back ?? n)}>Reset</button></div>; }; const tools = { render, click, assert }; await rejects(m.testCounter(make(0, 2, 0), tools)); await rejects(m.testCounter(make(0, 1), tools)); await rejects(m.testCounter(make(1, 1, 0), tools));"))

    # 011-025
    lab(11, "Components: render a list with stable keys", """
Export a default component PeopleList({ people }) rendering a <ul> with one <li> per person showing their name, keyed by
person.id. With an empty list render <p>No people yet</p> instead. React must not warn about keys.
""", """
export default function PeopleList({ people }) {
  ⟦if (people.length === 0) return <p>No people yet</p>;⟧
  return <ul>{people.map((p) => <li ⟦key={p.id}⟧>{p.name}</li>)}</ul>;
}
""",
        ("lists names with keys", "const s = await render(<App people={[{ id: 1, name: 'Ada' }, { id: 2, name: 'Lin' }]} />); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['Ada', 'Lin']); eq(warnings, []);"),
        ("empty state", "const s = await render(<App people={[]} />); eq(s.text(), 'No people yet'); eq(s.queryByRole('list'), null);"))

    lab(12, "State: a todo list without mutation", """
Export a default component Todos. A labelled input "New todo" and an "Add" submit button append the trimmed text to a list and
clear the input; blank text adds nothing. Each <li> has a button "Remove <text>" that removes it.
""", """
import { useState } from 'react';

export default function Todos() {
  const [items, setItems] = useState([]);
  const [text, setText] = useState('');
  const add = (e) => {
    e.preventDefault();
    const value = text.trim();
    if (!value) return;
    ⟦setItems((list) => [...list, value]);⟧
    setText('');
  };
  const remove = (index) => ⟦setItems((list) => list.filter((_, i) => i !== index))¦undefined⟧;
  return (
    <form onSubmit={add}>
      <label htmlFor="todo">New todo</label>
      <input id="todo" value={text} onChange={(e) => setText(e.target.value)} />
      <button type="submit">Add</button>
      <ul>
        {items.map((item, i) => (
          <li key={item + i}>{item}<button type="button" onClick={() => remove(i)}>Remove {item}</button></li>
        ))}
      </ul>
    </form>
  );
}
""",
        ("adds and clears", "const s = await render(<App />); const input = () => s.getByLabelText('New todo'); await change(input(), ' milk '); await click(s.getByText('Add')); await change(input(), '   '); await click(s.getByText('Add')); eq(s.getAllByRole('listitem').length, 1); eq(input().props.value, '   ');"),
        ("removes one", "const s = await render(<App />); for (const t of ['a', 'b', 'c']) { await change(s.getByLabelText('New todo'), t); await click(s.getByText('Add')); } await click(s.getByRole('button', { name: /Remove\\s*b/ })); eq(s.getAllByRole('listitem').length, 2); eq(s.queryByRole('button', { name: /Remove\\s*b/ }), null);"))

    lab(13, "Effects: fix missing dependencies", """
Profile({ id, load }) must show the name returned by load(id) (a promise of { name }) and load again whenever id changes.
While loading it shows "Loading". Fix the effect.
""", """
import { useState, useEffect } from 'react';

export default function Profile({ id, load }) {
  const [name, setName] = useState(null);
  useEffect(() => {
    setName(null);
    load(id).then((user) => setName(user.name));
  }, [⟦id, load¦⟧]);
  return <p>{name ?? 'Loading'}</p>;
}
""",
        ("loads for the id", "const load = async (id) => ({ name: 'user ' + id }); const s = await render(<App id={1} load={load} />); await waitFor(() => eq(s.text(), 'user 1'));"),
        ("reloads when the id changes", "const load = async (id) => ({ name: 'user ' + id }); const s = await render(<App id={1} load={load} />); await s.rerender(<App id={2} load={load} />); await waitFor(() => eq(s.text(), 'user 2'));"))

    lab(14, "Routing: read URL parameters", """
Export matchPath(pattern, path) returning an object of the ":name" segments, or null when the path does not match, and a default
component Page({ path }) that shows "User <id>" for "/users/:id", "Post <slug> by <id>" for "/users/:id/posts/:slug" and
"Not found" otherwise. Parameter values are URL-decoded.
""", """
export function matchPath(pattern, path) {
  const want = pattern.split('/').filter(Boolean);
  const got = path.split('/').filter(Boolean);
  ⟦if (want.length !== got.length) return null;
  const params = {};
  for (let i = 0; i < want.length; i++) {
    if (want[i].startsWith(':')) params[want[i].slice(1)] = decodeURIComponent(got[i]);
    else if (want[i] !== got[i]) return null;
  }
  return params;⟧
}

export default function Page({ path }) {
  const post = matchPath('/users/:id/posts/:slug', path);
  if (post) return <h1>Post {post.slug} by {post.id}</h1>;
  const user = matchPath('/users/:id', path);
  if (user) return <h1>User {user.id}</h1>;
  return <h1>Not found</h1>;
}
""",
        ("user page", "const s = await render(<App path=\"/users/42\" />); eq(s.text(), 'User 42'); eq(m.matchPath('/a/:x', '/b/1'), null);"),
        ("nested, decoded and unknown", "const s = await render(<App path=\"/users/7/posts/hello%20world\" />); eq(s.text(), 'Post hello world by 7'); await s.rerender(<App path=\"/users\" />); eq(s.text(), 'Not found'); eq(m.matchPath('/users/:id', '/users/1/extra'), null);"))

    lab(15, "Forms: show validation errors", """
Export a default component Login({ onLogin }) with labelled inputs "Username" and "Password" and a "Log in" button. On submit,
show "Username is required" and/or "Password must be 8 characters" in elements with role="alert"; only when both are valid call
onLogin({ username, password }). Errors appear only after a submit.
""", """
import { useState } from 'react';

export default function Login({ onLogin }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState([]);
  const submit = (e) => {
    e.preventDefault();
    const found = [];
    ⟦if (!username.trim()) found.push('Username is required');
    if (password.length < 8) found.push('Password must be 8 characters');⟧
    setErrors(found);
    if (found.length === 0) onLogin({ username, password });
  };
  return (
    <form onSubmit={submit}>
      <label htmlFor="u">Username</label>
      <input id="u" value={username} onChange={(e) => setUsername(e.target.value)} />
      <label htmlFor="p">Password</label>
      <input id="p" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
      <button type="submit">Log in</button>
      ⟦{errors.map((m) => <p key={m} role="alert">{m}</p>)}⟧
    </form>
  );
}
""",
        ("shows both errors after submit", "const got = []; const s = await render(<App onLogin={(v) => got.push(v)} />); eq(s.getAllByRole('alert').length, 0); await click(s.getByText('Log in')); eq(s.getAllByRole('alert').length, 2); eq(got, []);"),
        ("logs in when valid", "const got = []; const s = await render(<App onLogin={(v) => got.push(v)} />); await change(s.getByLabelText('Username'), 'ada'); await change(s.getByLabelText('Password'), 'longenough'); await click(s.getByText('Log in')); eq(got, [{ username: 'ada', password: 'longenough' }]); eq(s.getAllByRole('alert').length, 0);"))

    lab(16, "Security: never inject user HTML", """
Comment({ text }) renders a comment written by a stranger. It currently uses dangerouslySetInnerHTML, which runs their markup.
Render the text as text inside <p>, keeping line breaks as separate <br /> elements.
""", """
import { Fragment } from 'react';

export default function Comment({ text }) {
  return ⟦(
    <p>
      {text.split('\\n').map((line, i) => <Fragment key={i}>{i > 0 && <br />}{line}</Fragment>)}
    </p>
  )¦<p dangerouslySetInnerHTML={{ __html: text.replace(/\\n/g, '<br/>') }} />⟧;
}
""",
        ("markup stays text", "const s = await render(<App text={'<img src=x onerror=alert(1)>'} />); eq(s.text(), '<img src=x onerror=alert(1)>'); eq(s.all('p')[0].props.dangerouslySetInnerHTML, undefined);"),
        ("keeps line breaks", "const s = await render(<App text={'one\\ntwo\\nthree'} />); eq(s.all('br').length, 2); eq(s.text(), 'onetwothree');"))

    lab(17, "Performance: memoize an expensive filter", """
Catalog({ products, filter }) shows the names of products whose name contains the typed query. Also has a "Theme" button that
toggles state. `filter(products, query)` is expensive: call it again only when products or the query change (useMemo).
""", """
import { useState, useMemo } from 'react';

export default function Catalog({ products, filter }) {
  const [query, setQuery] = useState('');
  const [dark, setDark] = useState(false);
  const shown = ⟦useMemo(() => filter(products, query), [products, query, filter])¦filter(products, query)⟧;
  return (
    <div className={dark ? 'dark' : 'light'}>
      <label htmlFor="q">Search</label>
      <input id="q" value={query} onChange={(e) => setQuery(e.target.value)} />
      <button onClick={() => setDark(!dark)}>Theme</button>
      <ul>{shown.map((p) => <li key={p}>{p}</li>)}</ul>
    </div>
  );
}
""",
        ("theme does not refilter", "let calls = 0; const filter = (list, q) => { calls++; return list.filter((x) => x.includes(q)); }; const s = await render(<App products={['pen', 'ink']} filter={filter} />); await click(s.getByText('Theme')); await click(s.getByText('Theme')); eq(calls, 1);"),
        ("typing does refilter", "let calls = 0; const filter = (list, q) => { calls++; return list.filter((x) => x.includes(q)); }; const s = await render(<App products={['pen', 'ink']} filter={filter} />); await change(s.getByLabelText('Search'), 'in'); eq(calls, 2); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['ink']);"))

    lab(18, "Error boundaries: reset when the input changes", """
Export a default class Boundary with props resetKey and children. After a child throws it shows a button "Try again" that clears
the error. It also clears the error by itself when resetKey changes.
""", """
import { Component } from 'react';

export default class Boundary extends Component {
  state = { error: null };
  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidUpdate(prev) {
    ⟦if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });⟧
  }

  render() {
    if (!this.state.error) return this.props.children;
    return <button onClick={⟦() => this.setState({ error: null })¦undefined⟧}>Try again</button>;
  }
}
""",
        ("retries on click", "let bad = true; const Child = () => { if (bad) throw new Error('x'); return <p>ok</p>; }; const s = await render(<App resetKey={1}><Child /></App>); assert(s.getByText('Try again')); bad = false; await click(s.getByText('Try again')); eq(s.text(), 'ok');"),
        ("resets when resetKey changes", "const Child = ({ id }) => { if (id === 1) throw new Error('x'); return <p>user {id}</p>; }; const s = await render(<App resetKey={1}><Child id={1} /></App>); await s.rerender(<App resetKey={2}><Child id={2} /></App>); eq(s.text(), 'user 2');"))

    lab(19, "Context: a cart shared by distant components", """
Export CartProvider, and a default component Shop: CartProvider around a Badge showing "Cart: N" and two ProductButtons named
"Add pen" and "Add ink". The provider keeps the list of added items in state and offers { items, add } through context.
""", """
import { createContext, useContext, useState } from 'react';

const Cart = createContext({ items: [], add: () => {} });

export function CartProvider({ children }) {
  const [items, setItems] = useState([]);
  const add = (name) => ⟦setItems((list) => [...list, name])¦items.push(name)⟧;
  return <Cart.Provider value={{ items, add }}>{children}</Cart.Provider>;
}

function Badge() {
  const { items } = ⟦useContext(Cart)¦{ items: [] }⟧;
  return <p>Cart: {items.length}</p>;
}

function ProductButton({ name }) {
  const { add } = useContext(Cart);
  return <button onClick={() => add(name)}>Add {name}</button>;
}

export default function Shop() {
  return (
    <CartProvider>
      <Badge />
      <ProductButton name="pen" />
      <ProductButton name="ink" />
    </CartProvider>
  );
}
""",
        ("badge follows the buttons", "const s = await render(<App />); const [pen, ink] = s.getAllByRole('button'); await click(pen); await click(ink); await click(pen); eq(s.text(s.all('p')[0]), 'Cart: 3');"),
        ("each provider has its own cart", "const a = await render(<App />); const b = await render(<App />); await click(a.getAllByRole('button')[0]); eq(a.text(a.all('p')[0]), 'Cart: 1'); eq(b.text(b.all('p')[0]), 'Cart: 0');"))

    lab(20, "Testing: make a component findable by role and label", """
The tests of this Newsletter component cannot find anything because it is built from bare divs. Use a <form>, an <h2> "Newsletter",
an input labelled "Email address", a checkbox labelled "Weekly digest" and a submit <button> "Subscribe" that calls
onSubscribe(email, weekly).
""", """
import { useState } from 'react';

export default function Newsletter({ onSubscribe }) {
  const [email, setEmail] = useState('');
  const [weekly, setWeekly] = useState(false);
  const submit = (e) => {
    e.preventDefault();
    onSubscribe(email, weekly);
  };
  return ⟦(
    <form onSubmit={submit}>
      <h2>Newsletter</h2>
      <label htmlFor="mail">Email address</label>
      <input id="mail" value={email} onChange={(e) => setEmail(e.target.value)} />
      <label><input type="checkbox" checked={weekly} onChange={(e) => setWeekly(e.target.checked)} />Weekly digest</label>
      <button type="submit">Subscribe</button>
    </form>
  )¦(
    <div>
      <div>Newsletter</div>
      <div onClick={submit}>Subscribe</div>
    </div>
  )⟧;
}
""",
        ("queries work", "const s = await render(<App onSubscribe={() => {}} />); assert(s.getByRole('heading', { name: 'Newsletter' })); assert(s.getByLabelText('Email address')); assert(s.getByRole('checkbox', { name: 'Weekly digest' })); assert(s.getByRole('button', { name: 'Subscribe' }));"),
        ("submits both values", "const got = []; const s = await render(<App onSubscribe={(...v) => got.push(v)} />); await change(s.getByLabelText('Email address'), 'a@b.io'); await click(s.getByRole('checkbox')); await click(s.getByRole('button')); eq(got, [['a@b.io', true]]);"))

    lab(21, "Components: compose with children", """
Export Card({ title, children, footer }) as the default export: a <section> with an <h2> title, the children inside a <div>,
and a <footer> only when a footer prop is given.
""", """
export default function Card({ title, children, footer }) {
  return (
    <section>
      <h2>{title}</h2>
      <div>⟦{children}⟧</div>
      ⟦{footer && <footer>{footer}</footer>}⟧
    </section>
  );
}
""",
        ("renders title and children", "const s = await render(<App title=\"T\"><p>body</p></App>); eq(s.text(s.getByRole('heading')), 'T'); assert(s.getByText('body')); eq(s.all('footer').length, 0);"),
        ("renders the footer when given", "const s = await render(<App title=\"T\" footer={<a href=\"/x\">more</a>}>b</App>); eq(s.all('footer').length, 1); assert(s.getByRole('link', { name: 'more' }));"))

    lab(22, "State: undo and redo with useReducer", """
Export reducer(state, action) over { past, present, future } with actions {type:'set', value}, {type:'undo'} and {type:'redo'},
and a default component Editor: a textarea-like input labelled "Text" plus "Undo" and "Redo" buttons that are disabled when
there is nothing to undo or redo. A new value clears the redo list.
""", """
import { useReducer } from 'react';

export function reducer(state, action) {
  const { past, present, future } = state;
  switch (action.type) {
    case 'set':
      ⟦return { past: [...past, present], present: action.value, future: [] };⟧
    case 'undo':
      ⟦if (!past.length) return state;
      return { past: past.slice(0, -1), present: past[past.length - 1], future: [present, ...future] };⟧
    case 'redo':
      ⟦if (!future.length) return state;
      return { past: [...past, present], present: future[0], future: future.slice(1) };⟧
    default:
      return state;
  }
}

export default function Editor() {
  const [state, dispatch] = useReducer(reducer, { past: [], present: '', future: [] });
  return (
    <div>
      <label htmlFor="t">Text</label>
      <input id="t" value={state.present} onChange={(e) => dispatch({ type: 'set', value: e.target.value })} />
      <button disabled={!state.past.length} onClick={() => dispatch({ type: 'undo' })}>Undo</button>
      <button disabled={!state.future.length} onClick={() => dispatch({ type: 'redo' })}>Redo</button>
    </div>
  );
}
""",
        ("undo and redo", "const s = await render(<App />); const t = () => s.getByLabelText('Text'); await change(t(), 'a'); await change(t(), 'ab'); await click(s.getByText('Undo')); eq(t().props.value, 'a'); await click(s.getByText('Redo')); eq(t().props.value, 'ab');"),
        ("buttons and branching", "const s = await render(<App />); eq(s.getByText('Undo').props.disabled, true); await change(s.getByLabelText('Text'), 'a'); await click(s.getByText('Undo')); await change(s.getByLabelText('Text'), 'z'); eq(s.getByText('Redo').props.disabled, true); eq(m.reducer({ past: [], present: 1, future: [] }, { type: 'undo' }).present, 1);"))

    lab(23, "Effects: a timer that stops", """
Stopwatch counts seconds in a <p> ("0s"). "Start" begins counting with setInterval every `step` ms (prop, default 1000) and
"Stop" pauses. The interval must be cleared on stop and unmount, and only one may run.
""", """
import { useState, useEffect } from 'react';

export default function Stopwatch({ step = 1000 }) {
  const [running, setRunning] = useState(false);
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!running) return undefined;
    const id = setInterval(() => setSeconds(⟦(s) => s + 1¦seconds + 1⟧), step);
    ⟦return () => clearInterval(id);⟧
  }, [running, step]);
  return (
    <div>
      <p>{seconds}s</p>
      <button onClick={() => setRunning(true)}>Start</button>
      <button onClick={() => setRunning(false)}>Stop</button>
    </div>
  );
}
""",
        ("keeps counting", "const s = await render(<App step={10} />); await click(s.getByText('Start')); await wait(80); const n = parseInt(s.text(s.all('p')[0]), 10); assert(n >= 3, 'counted only ' + n);"),
        ("stop really stops", "const s = await render(<App step={10} />); await click(s.getByText('Start')); await click(s.getByText('Start')); await wait(30); await click(s.getByText('Stop')); const frozen = s.text(s.all('p')[0]); await wait(60); eq(s.text(s.all('p')[0]), frozen);"))

    lab(24, "Routing: keep the search query in the URL", """
Search({ history }) reads ?q= from history.location.search into an input labelled "Search" and writes changes back with
history.replace('?q=...') (URL-encoded; an empty query writes history.replace('')). The history object also has
subscribe(listener) that returns an unsubscribe function: when it fires, the input must follow the new location.
""", """
import { useState, useEffect } from 'react';

const read = (history) => new URLSearchParams(history.location.search).get('q') || '';

export default function Search({ history }) {
  const [q, setQ] = useState(() => read(history));
  useEffect(() => ⟦history.subscribe(() => setQ(read(history)))¦undefined⟧, [history]);
  const update = (value) => {
    setQ(value);
    ⟦history.replace(value ? '?' + new URLSearchParams({ q: value }) : '');⟧
  };
  return (
    <div>
      <label htmlFor="s">Search</label>
      <input id="s" value={q} onChange={(e) => update(e.target.value)} />
    </div>
  );
}
""",
        ("writes the query", "const writes = []; const history = { location: { search: '?q=old' }, replace: (u) => writes.push(u), subscribe: () => () => {} }; const s = await render(<App history={history} />); eq(s.getByLabelText('Search').props.value, 'old'); await change(s.getByLabelText('Search'), 'a b&c'); await change(s.getByLabelText('Search'), ''); eq(writes, ['?q=a+b%26c', '']);"),
        ("follows back and forward", "let fire; let off = false; const history = { location: { search: '?q=one' }, replace() {}, subscribe: (f) => { fire = f; return () => { off = true; }; } }; const s = await render(<App history={history} />); history.location = { search: '?q=two' }; await act(() => fire()); eq(s.getByLabelText('Search').props.value, 'two'); await s.unmount(); eq(off, true);"))

    lab(25, "Forms: submit once", """
Pay({ submit }) has a button "Pay". submit() returns a promise. While it is pending the button is disabled and reads "Paying...";
extra clicks must not call submit again. When it resolves show <p>Paid</p>; when it rejects show the message in role="alert" and
allow another try.
""", """
import { useState } from 'react';

export default function Pay({ submit }) {
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState('');
  const pay = async () => {
    setStatus('busy');
    setError('');
    try {
      await submit();
      setStatus('done');
    } catch (e) {
      ⟦setError(e.message);
      setStatus('idle');⟧
    }
  };
  if (status === 'done') return <p>Paid</p>;
  return (
    <div>
      <button disabled={⟦status === 'busy'¦false⟧} onClick={pay}>{status === 'busy' ? 'Paying...' : 'Pay'}</button>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
""",
        ("ignores double clicks", "let calls = 0, done; const s = await render(<App submit={() => { calls++; return new Promise((r) => { done = r; }); }} />); await click(s.getByRole('button')); await click(s.getByRole('button')); eq(calls, 1); eq(s.getByRole('button').props.disabled, true); await act(() => done()); eq(s.text(), 'Paid');"),
        ("recovers from an error", "const s = await render(<App submit={async () => { throw new Error('card declined'); }} />); await click(s.getByRole('button')); await waitFor(() => eq(s.text(s.getByRole('alert')), 'card declined')); eq(s.getByRole('button').props.disabled, false);"))
