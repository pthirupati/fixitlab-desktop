"""React labs 051-075."""


def add(lab):
    lab(51, "Components: keyed list with an empty state", """
Export default Inbox({ messages, onOpen }) where messages are { id, subject, read }. Render "No messages" when empty, else a heading
"N unread" and a <ul> where each <li> holds a button with the subject; unread ones have className "unread". Clicking calls onOpen(id).
""", """
export default function Inbox({ messages, onOpen }) {
  ⟦if (!messages.length) return <p>No messages</p>;⟧
  const unread = ⟦messages.filter((m) => !m.read).length¦messages.length⟧;
  return (
    <div>
      <h2>{unread} unread</h2>
      <ul>
        {messages.map((m) => (
          <li ⟦key={m.id} ⟧className={m.read ? undefined : 'unread'}>
            <button onClick={() => ⟦onOpen(m.id)¦onOpen()⟧}>{m.subject}</button>
          </li>
        ))}
      </ul>
    </div>
  );
}
""",
        ("counts unread", "const s = await render(<App messages={[{ id: 1, subject: 'a', read: true }, { id: 2, subject: 'b' }]} onOpen={() => {}} />); eq(s.text(s.getByRole('heading')), '1 unread'); eq(s.getAllByRole('listitem').map((e) => e.props.className), [undefined, 'unread']); eq(warnings, []);"),
        ("opens and handles empty", "const got = []; const s = await render(<App messages={[{ id: 7, subject: 'hi' }]} onOpen={(id) => got.push(id)} />); await click(s.getByText('hi')); eq(got, [7]); await s.rerender(<App messages={[]} onOpen={() => {}} />); eq(s.text(), 'No messages');"))

    lab(52, "State: immutable deep update", """
Settings shows nested state { user: { name, prefs: { dark, mail } } } given by the `initial` prop, with checkboxes "Dark" and "Mail"
and calls onChange(state) after each change. The update mutates the old object, so memoized parts do not refresh. Return new objects
on the path that changed and keep the others.
""", """
import { useState } from 'react';

export default function Settings({ initial, onChange }) {
  const [state, setState] = useState(initial);
  const set = (key, value) => {
    ⟦const next = { ...state, user: { ...state.user, prefs: { ...state.user.prefs, [key]: value } } };¦state.user.prefs[key] = value;
    const next = state;⟧
    setState(next);
    onChange(next);
  };
  return (
    <div>
      <label><input type="checkbox" checked={state.user.prefs.dark} onChange={(e) => set('dark', e.target.checked)} />Dark</label>
      <label><input type="checkbox" checked={state.user.prefs.mail} onChange={(e) => set('mail', e.target.checked)} />Mail</label>
    </div>
  );
}
""",
        ("updates the checkbox", "const initial = { user: { name: 'a', prefs: { dark: false, mail: true } } }; const s = await render(<App initial={initial} onChange={() => {}} />); await click(s.getByLabelText('Dark')); eq(s.getByLabelText('Dark').props.checked, true);"),
        ("does not mutate", "const initial = { user: { name: 'a', prefs: { dark: false, mail: true } } }; const got = []; const s = await render(<App initial={initial} onChange={(v) => got.push(v)} />); await click(s.getByLabelText('Mail')); eq(initial.user.prefs.mail, true); assert(got[0] !== initial && got[0].user !== initial.user); eq(got[0].user.prefs, { dark: false, mail: false });"))

    lab(53, "Effects: ignore stale responses", """
Weather({ city, fetchTemp }) shows "<city>: <t>°" from fetchTemp(city). A slow answer for an earlier city must never replace the
current one.
""", """
import { useState, useEffect } from 'react';

export default function Weather({ city, fetchTemp }) {
  const [result, setResult] = useState(null);
  useEffect(() => {
    let current = true;
    setResult(null);
    fetchTemp(city).then((t) => {
      ⟦if (current) setResult(city + ': ' + t + '°');¦setResult(city + ': ' + t + '°');⟧
    });
    return () => {
      ⟦current = false;⟧
    };
  }, [city, fetchTemp]);
  return <p>{result ?? 'Loading'}</p>;
}
""",
        ("shows the temperature", "const fetchTemp = async () => 12; const s = await render(<App city=\"Oslo\" fetchTemp={fetchTemp} />); await waitFor(() => eq(s.text(), 'Oslo: 12°'));"),
        ("late answer is dropped", "const waiting = {}; const fetchTemp = (c) => new Promise((r) => { waiting[c] = r; }); const s = await render(<App city=\"Slow\" fetchTemp={fetchTemp} />); await s.rerender(<App city=\"Fast\" fetchTemp={fetchTemp} />); await act(() => waiting.Fast(20)); await act(() => waiting.Slow(1)); eq(s.text(), 'Fast: 20°');"))

    lab(54, "Routing: history with back and forward", """
Export a hook useHistory(initial) returning { path, push(p), back(), forward(), canBack, canForward }, and a default component
Browser showing the path in <p>, buttons "Docs" and "Blog" that push "/docs" and "/blog", and "Back"/"Forward" (disabled when not
possible). Pushing after going back drops the forward entries.
""", """
import { useState } from 'react';

export function useHistory(initial) {
  const [{ stack, at }, set] = useState({ stack: [initial], at: 0 });
  return {
    path: stack[at],
    push: (p) => set((h) => ⟦({ stack: [...h.stack.slice(0, h.at + 1), p], at: h.at + 1 })¦({ stack: [...h.stack, p], at: h.at + 1 })⟧),
    back: () => set((h) => ({ ...h, at: ⟦Math.max(0, h.at - 1)¦h.at⟧ })),
    forward: () => set((h) => ({ ...h, at: ⟦Math.min(h.stack.length - 1, h.at + 1)¦h.at⟧ })),
    canBack: at > 0,
    canForward: at < stack.length - 1,
  };
}

export default function Browser() {
  const h = useHistory('/');
  return (
    <div>
      <p>{h.path}</p>
      <button onClick={() => h.push('/docs')}>Docs</button>
      <button onClick={() => h.push('/blog')}>Blog</button>
      <button disabled={!h.canBack} onClick={h.back}>Back</button>
      <button disabled={!h.canForward} onClick={h.forward}>Forward</button>
    </div>
  );
}
""",
        ("back and forward", "const s = await render(<App />); const path = () => s.text(s.all('p')[0]); await click(s.getByText('Docs')); await click(s.getByText('Back')); eq(path(), '/'); await click(s.getByText('Forward')); eq(path(), '/docs');"),
        ("push drops the forward stack", "const s = await render(<App />); await click(s.getByText('Docs')); await click(s.getByText('Back')); await click(s.getByText('Blog')); eq(s.getByText('Forward').props.disabled, true); await click(s.getByText('Back')); eq(s.text(s.all('p')[0]), '/');"))

    lab(55, "Forms: block double submission", """
Export a custom hook useSubmit(send) returning { submit(value), pending }: while a send is in flight further submits are ignored even
when clicked in the same tick (use a ref). The default component Order({ send }) has a button "Order" using it.
""", """
import { useState, useRef } from 'react';

export function useSubmit(send) {
  const busy = useRef(false);
  const [pending, setPending] = useState(false);
  const submit = async (value) => {
    ⟦if (busy.current) return;
    busy.current = true;⟧
    setPending(true);
    try {
      await send(value);
    } finally {
      ⟦busy.current = false;⟧
      setPending(false);
    }
  };
  return { submit, pending };
}

export default function Order({ send }) {
  const { submit, pending } = useSubmit(send);
  return <button disabled={pending} onClick={() => submit('order')}>Order</button>;
}
""",
        ("one send for two clicks in a tick", "let calls = 0, done; const send = () => { calls++; return new Promise((r) => { done = r; }); }; const s = await render(<App send={send} />); const b = s.getByRole('button'); await act(() => { b.props.onClick(); b.props.onClick(); }); eq(calls, 1); await act(() => done());"),
        ("can send again afterwards", "let calls = 0; const send = async () => { calls++; }; const s = await render(<App send={send} />); await click(s.getByRole('button')); await click(s.getByRole('button')); eq(calls, 2); eq(s.getByRole('button').props.disabled, false);"))

    lab(56, "Accessibility: wire a field to its help and error", """
Export default Field({ label, hint, error }) with a unique id from useId: <label htmlFor>, <input id>, a hint <p> and, when error is set,
an <p role="alert">. The input has aria-invalid and aria-describedby listing the hint id and, when present, the error id.
""", """
import { useId } from 'react';

export default function Field({ label, hint, error }) {
  const id = ⟦useId()¦'field'⟧;
  const hintId = id + '-hint';
  const errorId = id + '-error';
  return (
    <div>
      <label htmlFor={id}>{label}</label>
      <input id={id} aria-invalid={⟦!!error¦false⟧} aria-describedby={⟦error ? hintId + ' ' + errorId : hintId¦hintId⟧} />
      <p id={hintId}>{hint}</p>
      {error && <p id={errorId} role="alert">{error}</p>}
    </div>
  );
}
""",
        ("describes the error", "const s = await render(<App label=\"Zip\" hint=\"5 digits\" error=\"Too short\" />); const input = s.getByLabelText('Zip'); eq(input.props['aria-invalid'], true); const ids = input.props['aria-describedby'].split(' '); eq(ids.map((id) => s.text(s.all('p').find((p) => p.props.id === id))), ['5 digits', 'Too short']);"),
        ("two fields get different ids", "const s = await render(<div><App label=\"A\" hint=\"h\" /><App label=\"B\" hint=\"h\" /></div>); const [a, b] = s.all('input'); assert(a.props.id !== b.props.id); eq(a.props['aria-invalid'], false); eq(a.props['aria-describedby'].split(' ').length, 1);"))

    lab(57, "Performance: load a panel lazily with Suspense", """
Export default App({ load }): a button "Open report"; when clicked it renders React.lazy(load) inside <Suspense> with fallback
"Loading report". load is () => Promise<{ default: Component }>. The lazy component must be created once, not on each render.
""", """
import { lazy, Suspense, useState, useMemo } from 'react';

export default function App({ load }) {
  const [open, setOpen] = useState(false);
  const Report = ⟦useMemo(() => lazy(load), [load])¦null⟧;
  return (
    <div>
      <button onClick={() => setOpen(true)}>Open report</button>
      {open && (
        ⟦<Suspense fallback={<p>Loading report</p>}><Report /></Suspense>¦<Report />⟧
      )}
    </div>
  );
}
""",
        ("shows the fallback then the report", "let done; const load = () => new Promise((r) => { done = r; }); const s = await render(<App load={load} />); await click(s.getByText('Open report')); assert(s.getByText('Loading report')); await act(() => done({ default: () => <p>Revenue</p> })); await waitFor(() => assert(s.getByText('Revenue')));"),
        ("loads only when opened, once", "let calls = 0; const load = async () => { calls++; return { default: () => <p>R</p> }; }; const s = await render(<App load={load} />); eq(calls, 0); await click(s.getByText('Open report')); await waitFor(() => assert(s.getByText('R'))); await click(s.getByText('Open report')); eq(calls, 1);"))

    lab(58, "Observability: never log secrets from state", """
Export a hook useLoggedReducer(reducer, initial, log) that behaves like useReducer and calls log({ action, state }) after each
action with every key named password, token or secret (at any depth) replaced by "[redacted]". The default component Login uses it:
inputs "Password" and a button "Send". The real state is never altered.
""", """
import { useReducer, useEffect, useRef } from 'react';

const SECRET = /^(password|token|secret)$/i;

export function redact(value) {
  ⟦if (Array.isArray(value)) return value.map(redact);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, SECRET.test(k) ? '[redacted]' : redact(v)]));
  }⟧
  return value;
}

export function useLoggedReducer(reducer, initial, log) {
  const last = useRef(null);
  const [state, dispatch] = useReducer(reducer, initial);
  useEffect(() => {
    if (!last.current) return;
    log({ action: redact(last.current), state: redact(state) });
    last.current = null;
  }, [state, log]);
  return [state, (action) => {
    ⟦last.current = action;⟧
    dispatch(action);
  }];
}

export default function Login({ log }) {
  const [state, dispatch] = useLoggedReducer((s, a) => ({ ...s, [a.field]: a.password ?? a.value, sent: a.field === 'sent' }), { password: '', sent: false }, log);
  return (
    <div>
      <label htmlFor="p">Password</label>
      <input id="p" value={state.password} onChange={(e) => dispatch({ field: 'password', password: e.target.value })} />
      <button onClick={() => dispatch({ field: 'sent', value: true })}>Send</button>
    </div>
  );
}
""",
        ("logs without the secret", "const got = []; const log = (e) => got.push(e); const s = await render(<App log={log} />); await change(s.getByLabelText('Password'), 'hunter2'); eq(s.getByLabelText('Password').props.value, 'hunter2'); eq(got.length, 1); assert(!JSON.stringify(got).includes('hunter2'), 'secret was logged');"),
        ("redact is deep", "eq(m.redact({ a: [{ token: 't', keep: 1 }], Secret: { x: 1 } }), { a: [{ token: '[redacted]', keep: 1 }], Secret: '[redacted]' });"))

    lab(59, "Context: a store with selectors", """
Export createStore(reducer, initial) returning { getState, dispatch, subscribe }, a StoreProvider({ store }) and useSelector(select)
built on useSyncExternalStore so a component re-renders only when its selected value changes. The default App shows two counters
"A: n" and "B: n" (components calling props.onRender) with buttons "+A" and "+B".
""", """
import { createContext, useContext, useSyncExternalStore } from 'react';

const Store = createContext(null);

export function createStore(reducer, initial) {
  let state = initial;
  const listeners = new Set();
  return {
    getState: () => state,
    dispatch(action) {
      state = reducer(state, action);
      ⟦listeners.forEach((l) => l());⟧
    },
    subscribe(l) {
      listeners.add(l);
      return () => listeners.delete(l);
    },
  };
}

export const StoreProvider = ({ store, children }) => <Store.Provider value={store}>{children}</Store.Provider>;

export function useSelector(select) {
  const store = useContext(Store);
  return ⟦useSyncExternalStore(store.subscribe, () => select(store.getState()))¦select(store.getState())⟧;
}

function Counter({ name, onRender }) {
  const value = useSelector((s) => s[name]);
  const store = useContext(Store);
  onRender(name);
  return <div><p>{name.toUpperCase()}: {value}</p><button onClick={() => store.dispatch({ type: name })}>+{name.toUpperCase()}</button></div>;
}

export default function App({ store, onRender = () => {} }) {
  return (
    <StoreProvider store={store}>
      <Counter name="a" onRender={onRender} />
      <Counter name="b" onRender={onRender} />
    </StoreProvider>
  );
}
""",
        ("updates from the store", "const store = m.createStore((s, a) => ({ ...s, [a.type]: s[a.type] + 1 }), { a: 0, b: 0 }); const s = await render(<App store={store} />); await click(s.getByText('+A')); assert(s.getByText('A: 1')); await act(() => store.dispatch({ type: 'b' })); assert(s.getByText('B: 1'));"),
        ("only the changed counter renders", "const store = m.createStore((s, a) => ({ ...s, [a.type]: s[a.type] + 1 }), { a: 0, b: 0 }); const seen = []; const s = await render(<App store={store} onRender={(n) => seen.push(n)} />); await click(s.getByText('+A')); eq(seen, ['a', 'b', 'a']);"))

    lab(60, "Testing: check that events bubble correctly", """
Export default Row({ onOpen, onDelete }): a <div> that calls onOpen when clicked, containing a "Delete" button that calls onDelete
and must not also open the row, and an "Info" button that should open the row like any other click inside it.
""", """
export default function Row({ onOpen, onDelete }) {
  return (
    <div onClick={onOpen}>
      <span>report.pdf</span>
      <button onClick={(e) => {
        ⟦e.stopPropagation();⟧
        onDelete();
      }}>Delete</button>
      <button>Info</button>
    </div>
  );
}
""",
        ("delete does not open", "const got = []; const s = await render(<App onOpen={() => got.push('open')} onDelete={() => got.push('delete')} />); await click(s.getByText('Delete')); eq(got, ['delete']);"),
        ("other clicks open", "const got = []; const s = await render(<App onOpen={() => got.push('open')} onDelete={() => {}} />); await click(s.getByText('Info')); await click(s.getByText('report.pdf')); eq(got, ['open', 'open']);"))

    lab(61, "Components: a wrapper that passes props through", """
Export default Button({ variant = 'primary', className, children, ...rest }): a <button> with type "button" unless overridden,
className "btn btn-<variant>" plus any given className, and every other prop (onClick, disabled, aria-*) passed to the element.
""", """
export default function Button({ variant = 'primary', className, children, ...rest }) {
  const classes = ⟦['btn', 'btn-' + variant, className].filter(Boolean).join(' ')¦'btn btn-' + variant⟧;
  return <button type="button" ⟦{...rest} ⟧className={classes}>{children}</button>;
}
""",
        ("merges classes", "const s = await render(<App className=\"wide\" variant=\"ghost\">Go</App>); eq(s.getByRole('button').props.className, 'btn btn-ghost wide'); eq(s.getByRole('button').props.type, 'button');"),
        ("forwards props", "let n = 0; const s = await render(<App onClick={() => n++} aria-label=\"Save\" type=\"submit\">S</App>); await click(s.getByRole('button', { name: 'Save' })); eq(n, 1); eq(s.getByRole('button').props.type, 'submit');"))

    lab(62, "State: a shopping cart reducer", """
Export reducer(items, action) for actions add {item:{id,name,price}}, decrement {id}, remove {id}; items carry qty. The default
component Cart({ products }) uses useReducer, has "Add <name>" buttons, lists "<name> x<qty>" rows with "Less <name>" and shows
"Total: <sum>". Quantity 0 removes the row.
""", """
import { useReducer } from 'react';

export function reducer(items, action) {
  switch (action.type) {
    case 'add': {
      const found = items.some((i) => i.id === action.item.id);
      ⟦return found
        ? items.map((i) => (i.id === action.item.id ? { ...i, qty: i.qty + 1 } : i))
        : [...items, { ...action.item, qty: 1 }];⟧
    }
    case 'decrement':
      ⟦return items.map((i) => (i.id === action.id ? { ...i, qty: i.qty - 1 } : i)).filter((i) => i.qty > 0);⟧
    case 'remove':
      return items.filter((i) => i.id !== action.id);
    default:
      return items;
  }
}

export default function Cart({ products }) {
  const [items, dispatch] = useReducer(reducer, []);
  return (
    <div>
      {products.map((p) => <button key={p.id} onClick={() => dispatch({ type: 'add', item: p })}>Add {p.name}</button>)}
      <ul>
        {items.map((i) => <li key={i.id}>{i.name} x{i.qty}<button onClick={() => dispatch({ type: 'decrement', id: i.id })}>Less {i.name}</button></li>)}
      </ul>
      <p>Total: {⟦items.reduce((t, i) => t + i.price * i.qty, 0)¦items.length⟧}</p>
    </div>
  );
}
""",
        ("quantities and total", "const s = await render(<App products={[{ id: 1, name: 'tea', price: 3 }, { id: 2, name: 'cup', price: 5 }]} />); const add = (n) => click(s.getByRole('button', { name: new RegExp('^Add ?' + n) })); await add('tea'); await add('tea'); await add('cup'); eq(s.getAllByRole('listitem').length, 2); assert(s.getByText('Total: 11'));"),
        ("decrement removes and does not mutate", "const one = [{ id: 1, qty: 1, price: 2 }]; eq(m.reducer(one, { type: 'decrement', id: 1 }), []); eq(one[0].qty, 1); const two = m.reducer(one, { type: 'add', item: { id: 1, price: 2 } }); eq([one[0].qty, two[0].qty], [1, 2]);"))

    lab(63, "Effects: clean up everything you start", """
Chat({ room, connect }) calls connect(room) which returns { onMessage(fn) -> off, close() }. It lists received messages. On room
change or unmount it must stop listening, close the old connection and clear the old messages.
""", """
import { useState, useEffect } from 'react';

export default function Chat({ room, connect }) {
  const [messages, setMessages] = useState([]);
  useEffect(() => {
    ⟦setMessages([]);⟧
    const conn = connect(room);
    const off = conn.onMessage((m) => setMessages((all) => [...all, m]));
    ⟦return () => {
      off();
      conn.close();
    };⟧
  }, [room, connect]);
  return <ul>{messages.map((m, i) => <li key={i}>{m}</li>)}</ul>;
}
""",
        ("lists messages", "let emit; const connect = () => ({ onMessage: (f) => { emit = f; return () => {}; }, close() {} }); const s = await render(<App room=\"a\" connect={connect} />); await act(() => { emit('hi'); emit('yo'); }); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['hi', 'yo']);"),
        ("closes the old room", "const log = []; const emit = {}; const connect = (room) => ({ onMessage: (f) => { emit[room] = f; return () => log.push('off ' + room); }, close: () => log.push('close ' + room) }); const s = await render(<App room=\"a\" connect={connect} />); await act(() => emit.a('old')); await s.rerender(<App room=\"b\" connect={connect} />); eq(log, ['off a', 'close a']); eq(s.getAllByRole('listitem').length, 0); await s.unmount(); eq(log.slice(2), ['off b', 'close b']);"))

    lab(64, "Routing: guard a protected page", """
Export default Guard({ user, loading, path, navigate, children }). While loading show "Checking session" and do nothing. With no
user call navigate('/login?next=<encoded path>') from an effect and render nothing. With a user render the children.
""", """
import { useEffect } from 'react';

export default function Guard({ user, loading, path, navigate, children }) {
  useEffect(() => {
    ⟦if (!loading && !user) navigate('/login?next=' + encodeURIComponent(path));¦if (!user) navigate('/login');⟧
  }, [user, loading, path, navigate]);
  if (loading) return <p>Checking session</p>;
  ⟦if (!user) return null;⟧
  return children;
}
""",
        ("waits while loading", "const got = []; const s = await render(<App loading path=\"/a\" navigate={(u) => got.push(u)}><p>secret</p></App>); eq(s.text(), 'Checking session'); eq(got, []);"),
        ("redirects or renders", "const got = []; const navigate = (u) => got.push(u); const s = await render(<App path=\"/a b\" navigate={navigate}><p>secret</p></App>); eq(s.queryByText('secret'), null); eq(got, ['/login?next=%2Fa%20b']); await s.rerender(<App path=\"/a b\" user={{ id: 1 }} navigate={navigate}><p>secret</p></App>); eq(s.text(), 'secret'); eq(got.length, 1);"))

    lab(65, "Forms: validate while typing, complain after leaving", """
CardNumber: an input labelled "Card number". Show the digits grouped in fours. After the input loses focus (onBlur) show
role="alert" "Invalid card number" unless the 16 digits pass the Luhn check. Typing hides the message until the next blur.
""", """
import { useState } from 'react';

const luhn = (digits) => {
  let sum = 0;
  for (let i = 0; i < digits.length; i++) {
    let n = Number(digits[digits.length - 1 - i]);
    if (i % 2 === 1) n = ⟦n * 2 > 9 ? n * 2 - 9 : n * 2¦n * 2⟧;
    sum += n;
  }
  return sum % 10 === 0;
};

export default function CardNumber() {
  const [digits, setDigits] = useState('');
  const [touched, setTouched] = useState(false);
  const valid = digits.length === 16 && luhn(digits);
  return (
    <div>
      <label htmlFor="card">Card number</label>
      <input
        id="card"
        value={⟦digits.replace(/(.{4})(?=.)/g, '$1 ')¦digits⟧}
        onChange={(e) => {
          setDigits(e.target.value.replace(/\\D/g, '').slice(0, 16));
          ⟦setTouched(false);⟧
        }}
        onBlur={() => ⟦setTouched(true)¦null⟧}
      />
      {touched && !valid && <p role="alert">Invalid card number</p>}
    </div>
  );
}
""",
        ("groups digits", "const s = await render(<App />); await change(s.getByLabelText('Card number'), '4539-1488 0343 646799'); eq(s.getByLabelText('Card number').props.value, '4539 1488 0343 6467');"),
        ("complains only after blur", "const s = await render(<App />); const input = () => s.getByLabelText('Card number'); await change(input(), '1234567812345678'); eq(s.queryByRole('alert'), null); await fire(input(), 'onBlur'); assert(s.queryByRole('alert')); await change(input(), '4539148803436467'); eq(s.queryByRole('alert'), null); await fire(input(), 'onBlur'); eq(s.queryByRole('alert'), null);"))

    lab(66, "Accessibility: a correct heading outline", """
Export Section({ title, children }) and default Page({ sections }) where sections are { title, children?: [sections] }. Page renders
<h1>Guide</h1> and nested sections whose heading level is one deeper than their parent (h2, h3, ... never beyond h6), using context
rather than passing a level prop.
""", """
import { createContext, useContext } from 'react';

const Level = createContext(1);

export function Section({ title, children }) {
  const level = ⟦Math.min(useContext(Level) + 1, 6)¦2⟧;
  const Heading = 'h' + level;
  return (
    <section>
      <Heading>{title}</Heading>
      ⟦<Level.Provider value={level}>{children}</Level.Provider>¦{children}⟧
    </section>
  );
}

const tree = (list) => list.map((s) => <Section key={s.title} title={s.title}>{tree(s.children || [])}</Section>);

export default function Page({ sections }) {
  return <main><h1>Guide</h1>{tree(sections)}</main>;
}
""",
        ("levels follow nesting", "const s = await render(<App sections={[{ title: 'a', children: [{ title: 'b', children: [{ title: 'c' }] }] }, { title: 'd' }]} />); eq(s.getAllByRole('heading').map((h) => h.type + ':' + s.text(h)), ['h1:Guide', 'h2:a', 'h3:b', 'h4:c', 'h2:d']);"),
        ("stops at h6", "let node = { title: 'x6' }; for (let i = 5; i > 0; i--) node = { title: 'x' + i, children: [node] }; const s = await render(<App sections={[node]} />); eq(s.getAllByRole('heading').slice(-2).map((h) => h.type), ['h6', 'h6']);"))

    lab(67, "Performance: split state so typing stays cheap", """
Dashboard({ rows, onRowRender }) has a filter-free comment box "Comment" and a list of memoized rows. The comment state sits at the
top, so every keystroke re-renders the whole page. Move it into its own CommentBox component.
""", """
import { useState } from 'react';

function Table({ rows, onRowRender }) {
  return <ul>{rows.map((r) => { onRowRender(r); return <li key={r}>{r}</li>; })}</ul>;
}

function CommentBox() {
  const [text, setText] = useState('');
  return (
    <div>
      <label htmlFor="c">Comment</label>
      <input id="c" value={text} onChange={(e) => setText(e.target.value)} />
      <p>{text.length} characters</p>
    </div>
  );
}

export default function Dashboard({ rows, onRowRender }) {
  ⟦return (
    <div>
      <CommentBox />
      <Table rows={rows} onRowRender={onRowRender} />
    </div>
  );¦const [text, setText] = useState('');
  return (
    <div>
      <label htmlFor="c">Comment</label>
      <input id="c" value={text} onChange={(e) => setText(e.target.value)} />
      <p>{text.length} characters</p>
      <Table rows={rows} onRowRender={onRowRender} />
    </div>
  );⟧
}
""",
        ("typing renders no rows", "const seen = []; const onRowRender = (r) => seen.push(r); const s = await render(<App rows={['a', 'b']} onRowRender={onRowRender} />); await change(s.getByLabelText('Comment'), 'hey'); eq(seen, ['a', 'b']); assert(s.getByText('3 characters'));"),
        ("rows still update", "const seen = []; const s = await render(<App rows={['a']} onRowRender={(r) => seen.push(r)} />); await s.rerender(<App rows={['z']} onRowRender={(r) => seen.push(r)} />); eq(seen, ['a', 'z']);"))

    lab(68, "Observability: keep a breadcrumb trail", """
Export useBreadcrumbs(limit) returning { trail, add(text) } that keeps only the newest `limit` entries (functional updates, so two
adds in one event both count), and a default App({ limit }) with buttons "Cart" (adds "cart") and "Pay" (adds "pay" then "confirm"),
listing the trail in <li> elements.
""", """
import { useState, useCallback } from 'react';

export function useBreadcrumbs(limit) {
  const [trail, setTrail] = useState([]);
  const add = useCallback((text) => {
    setTrail((t) => ⟦[...t, text].slice(-limit)¦[...trail, text]⟧);
  }, [limit, trail]);
  return { trail, add };
}

export default function App({ limit = 3 }) {
  const { trail, add } = useBreadcrumbs(limit);
  return (
    <div>
      <button onClick={() => add('cart')}>Cart</button>
      <button onClick={() => { add('pay'); add('confirm'); }}>Pay</button>
      <ol>{trail.map((t, i) => <li key={i}>{t}</li>)}</ol>
    </div>
  );
}
""",
        ("both adds count", "const s = await render(<App />); await click(s.getByText('Pay')); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['pay', 'confirm']);"),
        ("keeps only the newest", "const s = await render(<App limit={2} />); await click(s.getByText('Cart')); await click(s.getByText('Pay')); eq(s.getAllByRole('listitem').map((e) => s.text(e)), ['pay', 'confirm']);"))

    lab(69, "Context: combine providers without a pyramid", """
Export compose(...providers) returning a component that nests its children inside the providers, first one outermost, and a default
App that uses it with ThemeProvider and UserProvider so that <Hello /> shows "<user> (<theme>)". Each provider takes only children.
""", """
import { createContext, useContext } from 'react';

const Theme = createContext('none');
const User = createContext('nobody');

export const ThemeProvider = ({ children }) => <Theme.Provider value="dark">{children}</Theme.Provider>;
export const UserProvider = ({ children }) => <User.Provider value="ada">{children}</User.Provider>;

export function compose(...providers) {
  return function Providers({ children }) {
    return ⟦providers.reduceRight((inner, Provider) => <Provider>{inner}</Provider>, children)¦children⟧;
  };
}

function Hello() {
  return <p>{useContext(User)} ({useContext(Theme)})</p>;
}

const Providers = compose(⟦ThemeProvider, UserProvider⟧);

export default function App() {
  return <Providers><Hello /></Providers>;
}
""",
        ("consumers see both", "const s = await render(<App />); eq(s.text(), 'ada (dark)');"),
        ("order is outermost first", "const A = ({ children }) => <div data-testid=\"a\">{children}</div>; const B = ({ children }) => <span data-testid=\"b\">{children}</span>; const C = m.compose(A, B); const s = await render(<C><i>x</i></C>); eq(s.getByTestId('a').children[0].type, B); eq(s.text(), 'x');"))

    lab(70, "Testing: make time a dependency", """
Export default Countdown({ seconds, schedule, onDone }) showing "N s". schedule(fn, ms) returns a cancel function, so tests can drive
time. Each second schedule one tick; at 0 show "Done" and call onDone exactly once. Cancel on unmount.
""", """
import { useState, useEffect } from 'react';

export default function Countdown({ seconds, schedule, onDone }) {
  const [left, setLeft] = useState(seconds);
  useEffect(() => {
    if (left <= 0) {
      ⟦onDone();⟧
      return undefined;
    }
    ⟦return schedule(() => setLeft((n) => n - 1), 1000);⟧
  }, [left]);
  return <p>{left > 0 ? left + ' s' : 'Done'}</p>;
}
""",
        ("counts down with the fake clock", "const queue = []; const schedule = (fn) => { queue.push(fn); return () => {}; }; let done = 0; const s = await render(<App seconds={2} schedule={schedule} onDone={() => done++} />); eq(s.text(), '2 s'); await act(() => queue.shift()()); eq(s.text(), '1 s'); await act(() => queue.shift()()); eq(s.text(), 'Done'); eq(done, 1);"),
        ("cancels on unmount", "let cancelled = 0; const s = await render(<App seconds={5} schedule={() => () => cancelled++} onDone={() => {}} />); await s.unmount(); eq(cancelled, 1);"))

    lab(71, "Components: render children with keys", """
Export default Toolbar({ children }): wrap every child in <li> inside <ul role="toolbar">, skipping null/false children, using
React.Children.toArray so each has a key. With no real children render nothing.
""", """
import { Children } from 'react';

export default function Toolbar({ children }) {
  const items = ⟦Children.toArray(children)¦[].concat(children)⟧;
  ⟦if (items.length === 0) return null;⟧
  return <ul role="toolbar">{items.map((child) => <li key={child.key}>{child}</li>)}</ul>;
}
""",
        ("wraps real children", "const s = await render(<App><button>a</button>{false}{null}<button>b</button></App>); eq(s.getAllByRole('listitem').length, 2); eq(warnings, []);"),
        ("renders nothing when empty", "const s = await render(<App>{false}{null}</App>); eq(s.toJSON(), null); const t = await render(<App />); eq(t.toJSON(), null);"))

    lab(72, "State: a request status machine", """
Export reducer(state, action) with states idle, loading, success, error: "start" goes to loading from any non-loading state,
"resolve"/"reject" only apply while loading, "reset" returns to idle. Default Fetcher({ load }) shows a "Load" button, "Loading",
the data, or the error with a "Retry" button.
""", """
import { useReducer } from 'react';

const idle = { status: 'idle', data: null, error: null };

export function reducer(state, action) {
  switch (action.type) {
    case 'start':
      ⟦return state.status === 'loading' ? state : { ...idle, status: 'loading' };⟧
    case 'resolve':
      return ⟦state.status === 'loading' ? { ...idle, status: 'success', data: action.data } : state¦{ ...idle, status: 'success', data: action.data }⟧;
    case 'reject':
      return ⟦state.status === 'loading' ? { ...idle, status: 'error', error: action.error } : state¦{ ...idle, status: 'error', error: action.error }⟧;
    case 'reset':
      return idle;
    default:
      return state;
  }
}

export default function Fetcher({ load }) {
  const [state, dispatch] = useReducer(reducer, idle);
  const run = () => {
    dispatch({ type: 'start' });
    load().then((data) => dispatch({ type: 'resolve', data }), (e) => dispatch({ type: 'reject', error: e.message }));
  };
  if (state.status === 'loading') return <p>Loading</p>;
  if (state.status === 'success') return <p>{state.data}</p>;
  if (state.status === 'error') return <div><p role="alert">{state.error}</p><button onClick={run}>Retry</button></div>;
  return <button onClick={run}>Load</button>;
}
""",
        ("illegal transitions are ignored", "const idle = { status: 'idle', data: null, error: null }; eq(m.reducer(idle, { type: 'resolve', data: 1 }), idle); eq(m.reducer(idle, { type: 'reject', error: 'x' }), idle); eq(m.reducer(idle, { type: 'start' }).status, 'loading');"),
        ("retry after an error", "let n = 0; const load = async () => { if (n++ === 0) throw new Error('timeout'); return 'rows'; }; const s = await render(<App load={load} />); await click(s.getByText('Load')); await waitFor(() => eq(s.text(s.getByRole('alert')), 'timeout')); await click(s.getByText('Retry')); await waitFor(() => eq(s.text(), 'rows'));"))

    lab(73, "Effects: know the order of cleanup and setup", """
Export useLifecycle(id, log) that logs "start <id>" in an effect and "stop <id>" in its cleanup, and logs "layout <id>" from a
useLayoutEffect. The default component Probe({ id, log }) uses it and renders the id. The hook currently runs on every render.
""", """
import { useEffect, useLayoutEffect } from 'react';

export function useLifecycle(id, log) {
  useEffect(() => {
    log('start ' + id);
    ⟦return () => log('stop ' + id);⟧
  }, ⟦[id]¦undefined⟧);
  ⟦useLayoutEffect(() => {
    log('layout ' + id);
  }, [id]);⟧
}

export default function Probe({ id, log }) {
  useLifecycle(id, log);
  return <p>{id}</p>;
}
""",
        ("order on change", "const got = []; const log = (x) => got.push(x); const s = await render(<App id=\"a\" log={log} />); await s.rerender(<App id=\"b\" log={log} />); eq(got, ['layout a', 'start a', 'layout b', 'stop a', 'start b']);"),
        ("same id does nothing", "const got = []; const log = (x) => got.push(x); const s = await render(<App id=\"a\" log={log} />); await s.rerender(<App id=\"a\" log={log} />); await s.unmount(); eq(got, ['layout a', 'start a', 'stop a']);"))

    lab(74, "Routing: detect redirect loops", """
Export default Redirect({ path, rules, children }) where rules maps a path to another. Follow the rules to the final path and render
children(finalPath). If a path repeats, render role="alert" "Redirect loop: a -> b -> a" instead.
""", """
export default function Redirect({ path, rules, children }) {
  const seen = [path];
  let current = path;
  while (Object.prototype.hasOwnProperty.call(rules, current)) {
    current = rules[current];
    ⟦if (seen.includes(current)) return <p role="alert">Redirect loop: {[...seen, current].join(' -> ')}</p>;
    seen.push(current);¦seen.push(current);
    if (seen.length > 50) break;⟧
  }
  return ⟦children(current)¦children(path)⟧;
}
""",
        ("follows a chain", "const s = await render(<App path=\"/old\" rules={{ '/old': '/new', '/new': '/home' }}>{(p) => <p>at {p}</p>}</App>); eq(s.text(), 'at /home');"),
        ("reports the loop", "const s = await render(<App path=\"/a\" rules={{ '/a': '/b', '/b': '/a' }}>{() => null}</App>); eq(s.text(s.getByRole('alert')), 'Redirect loop: /a -> /b -> /a');"))

    lab(75, "Forms: format a phone number while typing", """
Export default Phone({ onChange }): input labelled "Phone" showing up to 10 digits as "(555) 123-4567" (partial input formatted as
far as it goes) and calling onChange with the digits only. Deleting back to nothing gives an empty field.
""", """
import { useState } from 'react';

export function format(d) {
  ⟦if (d.length === 0) return '';
  if (d.length <= 3) return '(' + d;
  if (d.length <= 6) return '(' + d.slice(0, 3) + ') ' + d.slice(3);
  return '(' + d.slice(0, 3) + ') ' + d.slice(3, 6) + '-' + d.slice(6);⟧
}

export default function Phone({ onChange }) {
  const [digits, setDigits] = useState('');
  const edit = (e) => {
    const next = ⟦e.target.value.replace(/\\D/g, '').slice(0, 10)¦e.target.value⟧;
    setDigits(next);
    onChange(next);
  };
  return (
    <div>
      <label htmlFor="ph">Phone</label>
      <input id="ph" value={format(digits)} onChange={edit} />
    </div>
  );
}
""",
        ("formats", "const got = []; const s = await render(<App onChange={(d) => got.push(d)} />); await change(s.getByLabelText('Phone'), '555123456789'); eq(s.getByLabelText('Phone').props.value, '(555) 123-4567'); eq(got, ['5551234567']);"),
        ("partial and empty", "eq([m.format(''), m.format('55'), m.format('5551'), m.format('5551234')], ['', '(55', '(555) 1', '(555) 123-4']);"))
