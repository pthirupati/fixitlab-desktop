"""React coding labs: plain JavaScript models of React ideas (vdom objects, reducers, hook-like helpers)."""


def _lab(slug, title, fn, args, task, ref, cases):
    return {"slug": f"academy-react-{slug}", "title": title, "fn": fn, "task": task.strip(),
            "starter": f"function {fn}({args}) {{\n  // TODO\n}}", "ref": ref.strip() + "\n", "cases": cases}


_TESTING = [
    _lab("020-integration-testing-2", "Testing: read the text of a rendered tree", "textContent", "node",
         r"""
Implement textContent(node) returning the visible text of a virtual DOM tree, the way a test would read it.
A node is a string, a number, null, undefined, a boolean, an array of nodes, or an element { type, props }
whose children are in props.children (which may be missing; props may be missing too).
Strings are kept as they are and numbers (including 0) become text. null, undefined, true and false add nothing.
Arrays and element children are joined in order with no separator. An element with props.hidden === true
contributes nothing, including its descendants.
""", r"""
function textContent(node) {
  if (node === null || node === undefined || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textContent).join('');
  const props = node.props || {};
  if (props.hidden === true) return '';
  return textContent(props.children);
}
""", [
             ["textContent({type:'p',props:{children:['Hello, ',{type:'b',props:{children:'Ada'}}]}})", "'Hello, Ada'"],
             ["textContent({type:'span',props:{children:0}})", "'0'"],
             ["textContent([false,null,true,undefined,'a'])", "'a'"],
             ["textContent({type:'div',props:{children:['x',{type:'i',props:{hidden:true,children:'secret'}},'y']}})", "'xy'"],
             ["textContent({type:'br'})", "''"],
             ["textContent([[1,[2]],{type:'u',props:{children:[[' items']]}}])", "'12 items'"],
         ]),
    _lab("030-integration-testing-3", "Testing: query an element by role and name", "getByRole", "tree, role, name",
         r"""
Implement getByRole(tree, role, name) returning the single element in a virtual DOM tree with that role.
An element is { type, props }; props.children is a string, an element, an array of these, or missing.
An element's role is props.role when set; otherwise 'button' for type 'button', 'link' for type 'a' that has
props.href, 'heading' for h1 to h6, and no role for anything else.
Its accessible name is props['aria-label'] when set, otherwise all text inside it joined in order, trimmed.
When name is given (not undefined) only elements whose accessible name equals it match. The tree itself can match.
Return the matching element object. Throw new Error('not found') for no match and
new Error('multiple') for more than one.
""", r"""
function getByRole(tree, role, name) {
  const text = (n) => Array.isArray(n) ? n.map(text).join('')
    : (typeof n === 'string' || typeof n === 'number') ? String(n)
    : n && n.props ? text(n.props.children) : '';
  const found = [];
  const walk = (n) => {
    if (Array.isArray(n)) return n.forEach(walk);
    if (!n || typeof n !== 'object') return;
    const p = n.props || {};
    let r = p.role;
    if (!r) {
      if (n.type === 'button') r = 'button';
      else if (n.type === 'a' && p.href) r = 'link';
      else if (/^h[1-6]$/.test(n.type)) r = 'heading';
    }
    const label = p['aria-label'] !== undefined ? p['aria-label'] : text(p.children).trim();
    if (r === role && (name === undefined || label === name)) found.push(n);
    walk(p.children);
  };
  walk(tree);
  if (!found.length) throw new Error('not found');
  if (found.length > 1) throw new Error('multiple');
  return found[0];
}
""", [
             ["getByRole({type:'div',props:{children:[{type:'button',props:{id:'s',children:'Save'}},{type:'button',props:{id:'c',children:'Cancel'}}]}}, 'button', 'Save').props.id", "'s'"],
             ["getByRole({type:'nav',props:{children:[{type:'a',props:{children:'anchor'}},{type:'a',props:{href:'/h',children:' Home '}}]}}, 'link').props.href", "'/h'"],
             ["getByRole({type:'div',props:{children:{type:'button',props:{'aria-label':'Close',children:'x'}}}}, 'button', 'Close').props.children", "'x'"],
             ["(()=>{try{getByRole([{type:'h1',props:{children:'A'}},{type:'h2',props:{children:'B'}}],'heading');return 'none'}catch(e){return e.message}})()", "'multiple'"],
             ["(()=>{try{getByRole({type:'div',props:{children:'Save'}},'button','Save');return 'none'}catch(e){return e.message}})()", "'not found'"],
             ["getByRole({type:'div',props:{role:'alert',children:['Bad ',{type:'em',props:{children:'input'}}]}}, 'alert', 'Bad input').type", "'div'"],
         ]),
    _lab("040-integration-testing-4", "Testing: build a mock function", "createMockFn", "impl",
         r"""
Implement createMockFn(impl) returning a function that records how a test calls it.
Calling the mock appends the argument list (an array) to mock.calls and returns a value:
the next queued one-time value if there is one, otherwise impl(...args) if impl was given, otherwise null.
mock.returnOnce(value) queues one value (first queued is used first) and returns the mock so calls can be chained.
A queued value may be any value, including 0 or false; impl is not called when a queued value is used.
mock.calledWith(...args) returns true if any recorded call had the same number of arguments and each is ===.
mock.reset() empties mock.calls and the queue but keeps impl. Separate mocks share nothing.
""", r"""
function createMockFn(impl) {
  let queue = [];
  const mock = (...args) => {
    mock.calls.push(args);
    if (queue.length) return queue.shift();
    return impl ? impl(...args) : null;
  };
  mock.calls = [];
  mock.returnOnce = (v) => { queue.push(v); return mock; };
  mock.calledWith = (...args) => mock.calls.some((c) => c.length === args.length && c.every((x, i) => x === args[i]));
  mock.reset = () => { mock.calls = []; queue = []; };
  return mock;
}
""", [
             ["(()=>{const m=createMockFn((a,b)=>a+b); const r=m(2,3); return [r, m.calls]})()", "[5,[[2,3]]]"],
             ["(()=>{const m=createMockFn(()=>'impl').returnOnce(0).returnOnce(false); return [m(),m(),m()]})()", "[0,false,'impl']"],
             ["(()=>{let n=0; const m=createMockFn(()=>++n); m.returnOnce('q'); m(); return n})()", "0"],
             ["(()=>{const m=createMockFn(); m(1,2); return [m.calledWith(1,2), m.calledWith(1), m.calledWith(1,'2'), m()]})()", "[true,false,false,null]"],
             ["(()=>{const m=createMockFn(()=>7).returnOnce(1); m.reset(); return [m.calls.length, m()]})()", "[0,7]"],
             ["(()=>{const a=createMockFn(), b=createMockFn(); a(1); return [a.calls.length, b.calls.length]})()", "[1,0]"],
         ]),
    _lab("050-integration-testing-5", "Testing: write a fake timer clock", "createFakeClock", "",
         r"""
Implement createFakeClock() returning { now(), setTimeout(fn, ms), clearTimeout(id), tick(ms) } for tests.
Time starts at 0. setTimeout schedules fn at now() + ms (a missing or negative ms counts as 0) and returns a
unique numeric id. clearTimeout(id) cancels that timer; unknown ids are ignored.
tick(ms) advances time by ms and runs every timer that falls due up to and including the new time, ordered by
due time, then by creation order. While a callback runs, now() equals its due time. A timer created by a callback
also runs in the same tick if it falls due within it. Each timer runs once. After tick, now() is the old time + ms.
""", r"""
function createFakeClock() {
  let time = 0, next = 1;
  const timers = [];
  return {
    now: () => time,
    setTimeout(fn, ms) {
      const id = next++;
      timers.push({ id, fn, at: time + Math.max(0, ms || 0) });
      return id;
    },
    clearTimeout(id) {
      const i = timers.findIndex((t) => t.id === id);
      if (i >= 0) timers.splice(i, 1);
    },
    tick(ms) {
      const end = time + ms;
      for (;;) {
        const due = timers.filter((t) => t.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0];
        if (!due) break;
        timers.splice(timers.indexOf(due), 1);
        time = due.at;
        due.fn();
      }
      time = end;
    },
  };
}
""", [
             ["(()=>{const c=createFakeClock(), log=[]; c.setTimeout(()=>log.push('b'),20); c.setTimeout(()=>log.push('a'),10); c.tick(20); return log})()", "['a','b']"],
             ["(()=>{const c=createFakeClock(), log=[]; c.setTimeout(()=>log.push(c.now()),5); c.tick(4); const early=log.length; c.tick(10); return [early, log, c.now()]})()", "[0,[5],14]"],
             ["(()=>{const c=createFakeClock(), log=[]; const id=c.setTimeout(()=>log.push(1),1); c.setTimeout(()=>log.push(2),1); c.clearTimeout(id); c.clearTimeout(999); c.tick(1); c.tick(1); return log})()", "[2]"],
             ["(()=>{const c=createFakeClock(), log=[]; const again=()=>{log.push(c.now()); c.setTimeout(again,10)}; c.setTimeout(again,10); c.tick(35); return log})()", "[10,20,30]"],
             ["(()=>{const c=createFakeClock(), log=[]; c.setTimeout(()=>log.push('x')); c.setTimeout(()=>log.push('y'),-5); c.tick(0); return log})()", "['x','y']"],
             ["(()=>{const c=createFakeClock(), log=[]; c.setTimeout(()=>{log.push('first'); c.setTimeout(()=>log.push('nested'),0)},5); c.setTimeout(()=>log.push('second'),5); c.tick(5); return log})()", "['first','second','nested']"],
         ]),
    _lab("060-integration-testing-6", "Testing: fire a bubbling event on a tree", "fireEvent", "tree, testId, eventName",
         r"""
Implement fireEvent(tree, testId, eventName) that dispatches an event on a virtual DOM tree and lets it bubble.
An element is { type, props }; props.children is an element, an array, a string or missing.
The target is the first element (depth first) with props['data-testid'] === testId; throw new Error('no target')
if there is none. The handler prop is 'on' + eventName with the first letter upper-cased (click -> onClick).
Call that handler on the target and then on each ancestor up to the root, skipping elements that lack it.
Every handler receives the same event object { type: eventName, target: testId, stopped: false, stopPropagation() }.
After a handler calls stopPropagation() no further ancestors are called. An element with props.disabled === true
as the target receives nothing and nothing bubbles. Return the number of handlers called.
""", r"""
function fireEvent(tree, testId, eventName) {
  const find = (n, path) => {
    if (Array.isArray(n)) {
      for (const c of n) { const r = find(c, path); if (r) return r; }
      return null;
    }
    if (!n || typeof n !== 'object') return null;
    const here = [n, ...path];
    if (n.props && n.props['data-testid'] === testId) return here;
    return find(n.props && n.props.children, here);
  };
  const path = find(tree, []);
  if (!path) throw new Error('no target');
  if (path[0].props.disabled === true) return 0;
  const event = { type: eventName, target: testId, stopped: false, stopPropagation() { this.stopped = true; } };
  const key = 'on' + eventName.charAt(0).toUpperCase() + eventName.slice(1);
  let called = 0;
  for (const el of path) {
    const handler = el.props && el.props[key];
    if (handler) { handler(event); called++; }
    if (event.stopped) break;
  }
  return called;
}
""", [
             ["(()=>{const log=[]; const t={type:'div',props:{onClick:()=>log.push('div'),children:{type:'button',props:{'data-testid':'b',onClick:()=>log.push('btn')}}}}; const n=fireEvent(t,'b','click'); return [n,log]})()", "[2,['btn','div']]"],
             ["(()=>{const log=[]; const t={type:'form',props:{onClick:()=>log.push('form'),children:[{type:'i',props:{onClick:()=>log.push('sib')}},{type:'div',props:{children:{type:'b',props:{'data-testid':'x',onClick:e=>{log.push(e.target); e.stopPropagation()}}}}}]}}; const n=fireEvent(t,'x','click'); return [n,log]})()", "[1,['x']]"],
             ["(()=>{const log=[]; const t={type:'div',props:{onClick:()=>log.push(1),children:{type:'button',props:{'data-testid':'b',disabled:true,onClick:()=>log.push(2)}}}}; return [fireEvent(t,'b','click'),log]})()", "[0,[]]"],
             ["(()=>{const seen=[]; const h=e=>seen.push(e); const t={type:'div',props:{onChange:h,children:{type:'input',props:{'data-testid':'i',onChange:h}}}}; fireEvent(t,'i','change'); return [seen.length, seen[0]===seen[1], seen[0].type]})()", "[2,true,'change']"],
             ["(()=>{try{fireEvent({type:'div',props:{}},'zz','click'); return 'none'}catch(e){return e.message}})()", "'no target'"],
             ["fireEvent({type:'div',props:{'data-testid':'d',children:'hi'}},'d','keyDown')", "0"],
         ]),
    _lab("070-integration-testing-7", "Testing: serialize a tree for snapshots", "serializeSnapshot", "node",
         r"""
Implement serializeSnapshot(node) returning a stable multi-line string for snapshot tests.
node is an element { type, props }, a string or a number. Each element or text goes on its own line and children
are indented two more spaces than their parent. A text line is the string itself.
An element with no children is <type attrs />. An element with children is <type attrs>, the children lines,
then </type>. props.children may be a single node or a nested array; null, undefined and booleans are skipped.
attrs are all other props sorted by name, each ' name=VALUE' where VALUE is JSON.stringify(value), except that
a function prints as name={fn}; props whose value is undefined are omitted. Join lines with '\n' with no
trailing newline.
""", r"""
function serializeSnapshot(node) {
  const lines = [];
  const walk = (n, depth) => {
    if (Array.isArray(n)) return n.forEach((c) => walk(c, depth));
    if (n === null || n === undefined || typeof n === 'boolean') return;
    const pad = '  '.repeat(depth);
    if (typeof n !== 'object') { lines.push(pad + n); return; }
    const props = n.props || {};
    const attrs = Object.keys(props).filter((k) => k !== 'children' && props[k] !== undefined).sort()
      .map((k) => ' ' + k + '=' + (typeof props[k] === 'function' ? '{fn}' : JSON.stringify(props[k]))).join('');
    const kids = [props.children].flat(Infinity).filter((c) => c !== null && c !== undefined && typeof c !== 'boolean');
    if (!kids.length) { lines.push(pad + '<' + n.type + attrs + ' />'); return; }
    lines.push(pad + '<' + n.type + attrs + '>');
    kids.forEach((c) => walk(c, depth + 1));
    lines.push(pad + '</' + n.type + '>');
  };
  walk(node, 0);
  return lines.join('\n');
}
""", [
             ["serializeSnapshot({type:'ul',props:{id:'l',children:[{type:'li',props:{children:'a'}}]}})", r"""'<ul id="l">\n  <li>\n    a\n  </li>\n</ul>'"""],
             ["serializeSnapshot({type:'img',props:{src:'a.png',alt:'A'}})", r"""'<img alt="A" src="a.png" />'"""],
             ["serializeSnapshot({type:'button',props:{onClick:()=>1,disabled:false,title:undefined,size:2}})", "'<button disabled=false onClick={fn} size=2 />'"],
             ["serializeSnapshot({type:'p',props:{children:[false,null,undefined]}})", "'<p />'"],
             ["serializeSnapshot({type:'p',props:{children:[['n: ',[0]],true]}})", r"""'<p>\n  n: \n  0\n</p>'"""],
             ["serializeSnapshot('plain')", "'plain'"],
         ]),
    _lab("080-integration-testing-8", "Testing: mock an API with expected routes", "createFetchMock", "routes",
         r"""
Implement createFetchMock(routes) returning { request(method, url), calls(), pending() } to stand in for an API.
routes is an array of { method, url, status, body, times }. times is optional and means how often the route may
be used (default: unlimited). request matches the first route in order with the same method (compared without
regard to case), the same path, and uses left. The query string of the request url is ignored for matching.
It returns { ok, status, body } where status defaults to 200, ok is true for 200 to 299, and body defaults to null.
With no usable route return { ok: false, status: 404, body: null }. calls() returns the requests made so far as
'METHOD url' strings (method upper-cased, url unchanged), as a new array each time. pending() returns
'METHOD url' for every route that was never used, in route order. The routes passed in must not be modified.
""", r"""
function createFetchMock(routes) {
  const state = routes.map((r) => ({ route: r, used: 0 }));
  const log = [];
  return {
    request(method, url) {
      const m = method.toUpperCase();
      log.push(m + ' ' + url);
      const path = url.split('?')[0];
      const hit = state.find((s) => s.route.method.toUpperCase() === m && s.route.url === path
        && (s.route.times === undefined || s.used < s.route.times));
      if (!hit) return { ok: false, status: 404, body: null };
      hit.used++;
      const status = hit.route.status === undefined ? 200 : hit.route.status;
      return { ok: status >= 200 && status < 300, status, body: hit.route.body === undefined ? null : hit.route.body };
    },
    calls: () => log.slice(),
    pending: () => state.filter((s) => !s.used).map((s) => s.route.method.toUpperCase() + ' ' + s.route.url),
  };
}
""", [
             ["createFetchMock([{method:'GET',url:'/users',body:[1]}]).request('get','/users?page=2')", "{ok:true,status:200,body:[1]}"],
             ["(()=>{const m=createFetchMock([{method:'GET',url:'/job',status:503,times:1},{method:'GET',url:'/job',body:'done'}]); return [m.request('GET','/job'), m.request('GET','/job'), m.request('GET','/job').body]})()", "[{ok:false,status:503,body:null},{ok:true,status:200,body:'done'},'done']"],
             ["createFetchMock([{method:'GET',url:'/a'}]).request('POST','/a')", "{ok:false,status:404,body:null}"],
             ["(()=>{const m=createFetchMock([{method:'post',url:'/a',status:201},{method:'DELETE',url:'/a'}]); m.request('POST','/a'); return m.pending()})()", "['DELETE /a']"],
             ["(()=>{const m=createFetchMock([]); m.request('get','/x?q=1'); const c=m.calls(); c.push('junk'); return m.calls()})()", "['GET /x?q=1']"],
             ["(()=>{const r=[{method:'GET',url:'/a',times:1}]; const m=createFetchMock(r); m.request('GET','/a'); const again=createFetchMock(r).request('GET','/a').status; return [again, r[0].times, m.request('GET','/a').status]})()", "[200,1,404]"],
         ]),
    _lab("090-integration-testing-9", "Testing: report pass, fail and flaky results", "summarizeSuite", "attempts",
         r"""
Implement summarizeSuite(attempts) that reduces a CI log of test attempts (including retries) to a report.
attempts is an array of { name, ok, ms } in the order they ran; the same name appears once per attempt.
Return { passed, failed, flaky, totalMs, exitCode }. passed, failed and flaky are arrays of test names in order of
first appearance. A test whose last attempt is ok and every earlier one was ok is passed. A test whose last attempt
is ok but had an earlier failure is flaky (not also in passed). A test whose last attempt is not ok is failed.
totalMs is the sum of ms over all attempts. exitCode is 1 if anything failed or there were no attempts, else 0.
""", r"""
function summarizeSuite(attempts) {
  const byName = new Map();
  let totalMs = 0;
  for (const a of attempts) {
    totalMs += a.ms;
    if (!byName.has(a.name)) byName.set(a.name, []);
    byName.get(a.name).push(a.ok);
  }
  const passed = [], failed = [], flaky = [];
  for (const [name, oks] of byName) {
    if (!oks[oks.length - 1]) failed.push(name);
    else if (oks.includes(false)) flaky.push(name);
    else passed.push(name);
  }
  return { passed, failed, flaky, totalMs, exitCode: failed.length || !attempts.length ? 1 : 0 };
}
""", [
             ["summarizeSuite([{name:'login',ok:false,ms:5},{name:'cart',ok:true,ms:2},{name:'login',ok:true,ms:4}])", "{passed:['cart'],failed:[],flaky:['login'],totalMs:11,exitCode:0}"],
             ["summarizeSuite([])", "{passed:[],failed:[],flaky:[],totalMs:0,exitCode:1}"],
             ["summarizeSuite([{name:'a',ok:true,ms:1},{name:'a',ok:false,ms:1}])", "{passed:[],failed:['a'],flaky:[],totalMs:2,exitCode:1}"],
             ["summarizeSuite([{name:'b',ok:true,ms:3},{name:'a',ok:true,ms:3}]).passed", "['b','a']"],
             ["summarizeSuite([{name:'x',ok:false,ms:1},{name:'x',ok:false,ms:1},{name:'y',ok:true,ms:0}])", "{passed:['y'],failed:['x'],flaky:[],totalMs:2,exitCode:1}"],
         ]),
    _lab("100-integration-testing-10", "Testing: run a suite with setup and teardown", "runSuite", "suite",
         r"""
Implement runSuite(suite) that runs a small synchronous test suite the way a test runner does.
suite is { beforeAll, beforeEach, afterEach, afterAll, tests }; every hook is optional and tests is an array of
{ name, run, skip }. All functions take one shared context object, created empty by runSuite.
Order: beforeAll once, then for each test beforeEach, run, afterEach, and afterAll once at the end.
A test with skip true runs no hooks. If beforeEach or run throws, the test fails (run is not called when
beforeEach threw) and afterEach still runs. If afterEach throws, the test fails too; the first error wins.
If there is nothing to run (all tests skipped or none) do not call beforeAll or afterAll.
Return an array with, per test in order, { name, status } where status is 'passed', 'skipped' or
'failed: ' followed by the error message.
""", r"""
function runSuite(suite) {
  const ctx = {};
  const call = (f) => { if (f) f(ctx); };
  const active = suite.tests.some((t) => !t.skip);
  if (active) call(suite.beforeAll);
  const out = suite.tests.map((t) => {
    if (t.skip) return { name: t.name, status: 'skipped' };
    let error = null;
    try { call(suite.beforeEach); t.run(ctx); } catch (e) { error = e; }
    try { call(suite.afterEach); } catch (e) { error = error || e; }
    return { name: t.name, status: error ? 'failed: ' + error.message : 'passed' };
  });
  if (active) call(suite.afterAll);
  return out;
}
""", [
             ["(()=>{const log=[]; const r=runSuite({beforeAll:()=>log.push('BA'),beforeEach:()=>log.push('be'),afterEach:()=>log.push('ae'),afterAll:()=>log.push('AA'),tests:[{name:'one',run:()=>log.push('1')},{name:'two',run:()=>log.push('2')}]}); return [log.join(' '), r.map(x=>x.status)]})()", "['BA be 1 ae be 2 ae AA',['passed','passed']]"],
             ["(()=>{let cleaned=0; const r=runSuite({afterEach:()=>cleaned++,tests:[{name:'boom',run:()=>{throw new Error('nope')}},{name:'ok',run:()=>{}}]}); return [r, cleaned]})()", "[[{name:'boom',status:'failed: nope'},{name:'ok',status:'passed'}],2]"],
             ["(()=>{let ran=0, after=0; const r=runSuite({beforeEach:()=>{throw new Error('setup')},afterEach:()=>{after++; throw new Error('teardown')},tests:[{name:'t',run:()=>ran++}]}); return [r[0].status, ran, after]})()", "['failed: setup',0,1]"],
             ["(()=>{let hooks=0; const h=()=>hooks++; const r=runSuite({beforeAll:h,beforeEach:h,afterEach:h,afterAll:h,tests:[{name:'s',skip:true,run:h}]}); return [r[0].status, hooks]})()", "['skipped',0]"],
             ["runSuite({beforeAll:c=>{c.db=[]},beforeEach:c=>{c.db.push(1)},tests:[{name:'a',run:c=>{if(c.db.length!==1) throw new Error('n='+c.db.length)}},{name:'b',run:c=>{if(c.db.length!==1) throw new Error('n='+c.db.length)}}]}).map(x=>x.status)", "['passed','failed: n=2']"],
             ["runSuite({afterEach:()=>{throw new Error('leak')},tests:[{name:'a',run:()=>{}}]})", "[{name:'a',status:'failed: leak'}]"],
         ]),
]

_ROUTER = [
    _lab("014-troubleshoot-router-2", "Router: extract path parameters", "extractParams", "pattern, path",
         r"""
Implement extractParams(pattern, path) returning the parameters of path for a route pattern, or null if no match.
Both are '/'-separated; empty segments (leading, trailing or doubled slashes) are ignored.
A pattern segment ':name' matches exactly one path segment and stores it URL-decoded (decodeURIComponent) under
name. A final pattern segment '*' matches the remaining segments (possibly none) and stores them, decoded and
joined with '/', under '*'. Any other segment must be equal. Without '*' the segment counts must match.
""", r"""
function extractParams(pattern, path) {
  const parts = (s) => s.split('/').filter(Boolean);
  const want = parts(pattern), got = parts(path), params = {};
  for (let i = 0; i < want.length; i++) {
    if (want[i] === '*' && i === want.length - 1) {
      params['*'] = got.slice(i).map(decodeURIComponent).join('/');
      return params;
    }
    if (i >= got.length) return null;
    if (want[i][0] === ':') params[want[i].slice(1)] = decodeURIComponent(got[i]);
    else if (want[i] !== got[i]) return null;
  }
  return want.length === got.length ? params : null;
}
""", [
             ["extractParams('/users/:userId/posts/:postId', '/users/7/posts/42')", "{userId:'7',postId:'42'}"],
             ["extractParams('/users/:id', '/users/7/edit')", "null"],
             ["extractParams('/files/*', '/files/a/b%20c/d')", "{'*':'a/b c/d'}"],
             ["extractParams('/files/*', '/files')", "{'*':''}"],
             ["extractParams('/tag/:name/', 'tag/c%23')", "{name:'c#'}"],
             ["extractParams('/about', '/about/')", "{}"],
             ["extractParams('/users/:id', '/users/')", "null"],
         ]),
    _lab("024-troubleshoot-router-3", "Router: parse a query string", "parseQuery", "search",
         r"""
Implement parseQuery(search) turning a location.search string into a plain object.
A single leading '?' is optional. Pairs are separated by '&'; empty pairs are skipped. Each pair is split at the
first '=' only; a pair without '=' has the value ''. In both key and value '+' means a space, then apply
decodeURIComponent; if decoding a key or value throws, keep that text (with '+' already replaced) unchanged.
A key that appears once maps to a string; a repeated key maps to an array of its values in order.
Pairs with an empty key are ignored.
""", r"""
function parseQuery(search) {
  const decode = (s) => {
    const t = s.replace(/\+/g, ' ');
    try { return decodeURIComponent(t); } catch (e) { return t; }
  };
  const out = Object.create(null);
  for (const pair of search.replace(/^\?/, '').split('&')) {
    if (!pair) continue;
    const i = pair.indexOf('=');
    const key = decode(i < 0 ? pair : pair.slice(0, i));
    const value = decode(i < 0 ? '' : pair.slice(i + 1));
    if (!key) continue;
    if (!(key in out)) out[key] = value;
    else out[key] = [].concat(out[key], value);
  }
  return Object.assign({}, out);
}
""", [
             ["parseQuery('?q=react+router&page=2')", "{q:'react router',page:'2'}"],
             ["parseQuery('tag=a&tag=b&tag=c')", "{tag:['a','b','c']}"],
             ["parseQuery('?next=/a?x=1&flag&&')", "{next:'/a?x=1',flag:''}"],
             ["parseQuery('v=100%&w=%2B+%26')", "{v:'100%',w:'+ &'}"],
             ["parseQuery('')", "{}"],
             ["parseQuery('?=orphan&constructor=c')", "{constructor:'c'}"],
         ]),
    _lab("034-troubleshoot-router-4", "Router: pick the most specific route", "rankRoutes", "patterns, path",
         r"""
Implement rankRoutes(patterns, path) returning the best matching pattern from a list, or null if none match.
Patterns and paths are '/'-separated and empty segments are ignored. A segment ':x' matches any one segment,
a final '*' matches any remaining segments (including none), other segments must be equal.
When several patterns match, compare them segment by segment from the left: a static segment beats ':x', which
beats '*'. If one pattern runs out first while equal so far, the one that does not use '*' wins (so '/a' beats
'/a/*' for '/a'). If still tied, the earlier pattern in the list wins. The order of the list must not otherwise matter.
""", r"""
function rankRoutes(patterns, path) {
  const parts = (s) => s.split('/').filter(Boolean);
  const got = parts(path);
  const matches = (p) => {
    const w = parts(p);
    for (let i = 0; i < w.length; i++) {
      if (w[i] === '*' && i === w.length - 1) return true;
      if (i >= got.length || (w[i][0] !== ':' && w[i] !== got[i])) return false;
    }
    return w.length === got.length;
  };
  const score = (s) => s === undefined ? 1 : s === '*' ? 0 : s[0] === ':' ? 2 : 3;
  const compare = (a, b) => {
    const x = parts(a), y = parts(b);
    for (let i = 0; i < Math.max(x.length, y.length); i++) {
      const d = score(y[i]) - score(x[i]);
      if (d) return d;
    }
    return 0;
  };
  const found = patterns.filter(matches).sort(compare);
  return found.length ? found[0] : null;
}
""", [
             ["rankRoutes(['*','/users/:id','/users/new'], '/users/new')", "'/users/new'"],
             ["rankRoutes(['*','/users/new','/users/:id'], '/users/9')", "'/users/:id'"],
             ["rankRoutes(['/a/*','/a'], '/a')", "'/a'"],
             ["rankRoutes(['/:section/edit','/docs/:page'], '/docs/edit')", "'/docs/:page'"],
             ["rankRoutes(['/docs/*','/docs/:page'], '/docs/x')", "'/docs/:page'"],
             ["rankRoutes(['/a/:x','/a/:y'], '/a/1')", "'/a/:x'"],
             ["rankRoutes(['/a','/b/:id'], '/c')", "null"],
         ]),
    _lab("044-troubleshoot-router-5", "Router: resolve nested and index routes", "matchNested", "routes, path",
         r"""
Implement matchNested(routes, path) returning the ids of the route chain to render for path, outermost first.
A route is { id, path, index, children }. path is relative to its parent and may hold several segments ('a/b') or
':param' segments; a route without path and without index is a layout that consumes nothing; index: true marks
the default child that matches only when no segments are left. Empty segments are ignored.
Siblings are tried in array order; a route matches when its segments match the start of what is left and either
a child chain consumes the rest, or nothing is left and it has no matching child (then it ends the chain).
A layout consumes nothing itself, so it only matches through a child. When nothing is left and a route has an index child, the index child must be included.
A route with no full match is skipped so a later sibling can be tried. Return null when nothing matches.
""", r"""
function matchNested(routes, path) {
  const parts = (s) => (s || '').split('/').filter(Boolean);
  const walk = (list, left) => {
    for (const r of list) {
      if (r.index) {
        if (!left.length) return [r.id];
        continue;
      }
      const want = parts(r.path);
      if (want.length > left.length || !want.every((w, i) => w[0] === ':' || w === left[i])) continue;
      const rest = left.slice(want.length);
      const child = r.children ? walk(r.children, rest) : null;
      if (child) return [r.id, ...child];
      if (!rest.length && want.length) return [r.id];
    }
    return null;
  };
  return walk(routes, parts(path));
}
""", [
             ["matchNested([{id:'root',children:[{id:'home',index:true},{id:'users',path:'users',children:[{id:'list',index:true},{id:'one',path:':id'}]}]}], '/users/5')", "['root','users','one']"],
             ["matchNested([{id:'root',children:[{id:'home',index:true},{id:'users',path:'users',children:[{id:'list',index:true},{id:'one',path:':id'}]}]}], '/users/')", "['root','users','list']"],
             ["matchNested([{id:'root',children:[{id:'home',index:true}]}], '/')", "['root','home']"],
             ["matchNested([{id:'a',path:'shop',children:[{id:'cart',path:'cart'}]},{id:'b',path:'shop/:sku'}], '/shop/x1')", "['b']"],
             ["matchNested([{id:'a',path:'shop',children:[{id:'cart',path:'cart'}]}], '/shop')", "['a']"],
             ["matchNested([{id:'root',children:[{id:'users',path:'users'}]}], '/nope')", "null"],
         ]),
    _lab("054-troubleshoot-router-6", "Router: in-memory history stack", "createMemoryHistory", "initial",
         r"""
Implement createMemoryHistory(initial) returning { location(), length(), push(path), replace(path), go(n),
listen(fn) } like the history used by a test router. The stack starts as [initial].
push drops every entry after the current one, appends path and moves to it. replace overwrites the current entry.
go(n) moves by n entries, clamped to the ends of the stack; if the position does not change, nothing happens.
listen(fn) registers a listener and returns a function that removes it. After every push, replace and effective
go, each listener is called with (path, action) where action is 'PUSH', 'REPLACE' or 'POP'.
""", r"""
function createMemoryHistory(initial) {
  let stack = [initial], i = 0;
  let listeners = [];
  const emit = (action) => listeners.forEach((fn) => fn(stack[i], action));
  return {
    location: () => stack[i],
    length: () => stack.length,
    push(path) { stack = stack.slice(0, i + 1).concat(path); i++; emit('PUSH'); },
    replace(path) { stack[i] = path; emit('REPLACE'); },
    go(n) {
      const to = Math.min(stack.length - 1, Math.max(0, i + n));
      if (to !== i) { i = to; emit('POP'); }
    },
    listen(fn) {
      listeners = listeners.concat(fn);
      return () => { listeners = listeners.filter((l) => l !== fn); };
    },
  };
}
""", [
             ["(()=>{const h=createMemoryHistory('/'); h.push('/a'); h.push('/b'); h.go(-1); return [h.location(), h.length()]})()", "['/a',3]"],
             ["(()=>{const h=createMemoryHistory('/'); h.push('/a'); h.push('/b'); h.go(-2); h.push('/c'); h.go(1); return [h.location(), h.length()]})()", "['/c',2]"],
             ["(()=>{const h=createMemoryHistory('/login'); h.replace('/home'); h.go(-1); return [h.location(), h.length()]})()", "['/home',1]"],
             ["(()=>{const h=createMemoryHistory('/'), log=[]; h.listen((p,a)=>log.push(a+' '+p)); h.go(-1); h.push('/x'); h.replace('/y'); h.go(-99); h.go(0); return log})()", "['PUSH /x','REPLACE /y','POP /']"],
             ["(()=>{const h=createMemoryHistory('/'), log=[]; const off=h.listen(p=>log.push(p)); h.push('/1'); off(); h.push('/2'); return log})()", "['/1']"],
             ["(()=>{const h=createMemoryHistory('/'); h.push('/a'); h.go(-1); h.go(50); return h.location()})()", "'/a'"],
         ]),
    _lab("064-troubleshoot-router-7", "Router: resolve a relative link", "resolvePath", "to, from",
         r"""
Implement resolvePath(to, from) returning the absolute path a relative link points to.
from is the current absolute path. If to starts with '/', resolve to on its own; otherwise resolve it relative
to from, treating from as a directory (so 'edit' from '/users/5' is '/users/5/edit').
'.' means stay, '..' means remove the last segment (never going above the root), empty segments are ignored.
Anything from the first '?' or '#' in to is a suffix that is appended unchanged and is not split into segments.
If the path part of to is empty (for example '?tab=2'), keep the from path. The result starts with '/' and has
no trailing slash before the suffix, except that the root is '/'.
""", r"""
function resolvePath(to, from) {
  const at = to.search(/[?#]/);
  const path = at < 0 ? to : to.slice(0, at);
  const suffix = at < 0 ? '' : to.slice(at);
  const stack = path.startsWith('/') ? [] : from.split('/').filter(Boolean);
  for (const seg of path.split('/')) {
    if (seg === '' || seg === '.') continue;
    if (seg === '..') stack.pop();
    else stack.push(seg);
  }
  return '/' + stack.join('/') + suffix;
}
""", [
             ["resolvePath('../7/edit', '/users/5')", "'/users/7/edit'"],
             ["resolvePath('edit', '/users/5/')", "'/users/5/edit'"],
             ["resolvePath('/a/./b/', '/x/y')", "'/a/b'"],
             ["resolvePath('../../..', '/a')", "'/'"],
             ["resolvePath('?tab=2', '/settings')", "'/settings?tab=2'"],
             ["resolvePath('./new?back=../x#top', '/posts')", "'/posts/new?back=../x#top'"],
             ["resolvePath('.', '/')", "'/'"],
         ]),
    _lab("074-troubleshoot-router-8", "Router: detect redirect loops", "followRedirects", "redirects, path, limit",
         r"""
Implement followRedirects(redirects, path, limit) that follows a redirect table and reports where it ends.
redirects is a plain object mapping a path to its target. Starting at path, follow the table while the current
path is one of its own keys (inherited keys such as 'toString' do not count).
Return { status, path, chain } where chain lists every path visited, starting with the given one.
status is 'ok' when a path without a redirect is reached, 'loop' when the next target was already visited (the
repeated target is appended to chain), and 'too-many' when following the next redirect would exceed limit
redirects (limit defaults to 5). path in the result is the last entry of chain.
""", r"""
function followRedirects(redirects, path, limit = 5) {
  const chain = [path];
  let current = path;
  let status = 'ok';
  while (Object.prototype.hasOwnProperty.call(redirects, current)) {
    if (chain.length > limit) { status = 'too-many'; break; }
    const next = redirects[current];
    const seen = chain.includes(next);
    chain.push(next);
    current = next;
    if (seen) { status = 'loop'; break; }
  }
  return { status, path: current, chain };
}
""", [
             ["followRedirects({'/old':'/new','/new':'/v2'}, '/old')", "{status:'ok',path:'/v2',chain:['/old','/new','/v2']}"],
             ["followRedirects({'/a':'/b','/b':'/a'}, '/a')", "{status:'loop',path:'/a',chain:['/a','/b','/a']}"],
             ["followRedirects({'/x':'/x'}, '/x')", "{status:'loop',path:'/x',chain:['/x','/x']}"],
             ["followRedirects({'/1':'/2','/2':'/3','/3':'/4'}, '/1', 2)", "{status:'too-many',path:'/3',chain:['/1','/2','/3']}"],
             ["followRedirects({'/1':'/2','/2':'/3'}, '/1', 2).status", "'ok'"],
             ["followRedirects({}, 'toString')", "{status:'ok',path:'toString',chain:['toString']}"],
         ]),
    _lab("084-troubleshoot-router-9", "Router: protected route guard", "guardRoute", "route, user, location",
         r"""
Implement guardRoute(route, user, location) deciding whether a protected route may render.
route is { auth, roles, guestOnly }, all optional. user is null or { roles: [...] }. location is the requested path
including any query string.
If route.auth is true or route.roles is a non-empty array, a signed-out visitor gets
{ allow: false, redirect: '/login?returnTo=' + encodeURIComponent(location) }.
A signed-in user lacking every one of route.roles gets { allow: false, redirect: '/403' }.
If route.guestOnly is true and a user is signed in, return { allow: false, redirect: '/' }.
Otherwise return { allow: true, redirect: null }.
""", r"""
function guardRoute(route, user, location) {
  const needsRole = Array.isArray(route.roles) && route.roles.length > 0;
  if ((route.auth || needsRole) && !user) {
    return { allow: false, redirect: '/login?returnTo=' + encodeURIComponent(location) };
  }
  if (needsRole && !route.roles.some((r) => user.roles.includes(r))) return { allow: false, redirect: '/403' };
  if (route.guestOnly && user) return { allow: false, redirect: '/' };
  return { allow: true, redirect: null };
}
""", [
             ["guardRoute({auth:true}, null, '/billing?tab=a&x=1')", "{allow:false,redirect:'/login?returnTo=%2Fbilling%3Ftab%3Da%26x%3D1'}"],
             ["guardRoute({roles:['admin','owner']}, {roles:['owner']}, '/team')", "{allow:true,redirect:null}"],
             ["guardRoute({roles:['admin']}, {roles:['viewer']}, '/team')", "{allow:false,redirect:'/403'}"],
             ["guardRoute({roles:['admin']}, null, '/team').redirect", "'/login?returnTo=%2Fteam'"],
             ["guardRoute({guestOnly:true}, {roles:[]}, '/login')", "{allow:false,redirect:'/'}"],
             ["guardRoute({roles:[]}, null, '/pricing')", "{allow:true,redirect:null}"],
             ["guardRoute({auth:true}, {roles:[]}, '/me').allow", "true"],
         ]),
    _lab("094-troubleshoot-router-10", "Router: build a URL from a route pattern", "buildPath", "pattern, params, query",
         r"""
Implement buildPath(pattern, params, query) producing a link URL from a route pattern.
Each segment ':name' is replaced by encodeURIComponent(params[name]); a segment ':name?' is optional and removed
when params[name] is missing. A required parameter that is undefined, null or '' must throw
new Error('missing ' + name). 0 is a valid value. Static segments are kept. The result starts with '/' and has no
empty segments or trailing slash ('/' alone for the root).
query is optional: append '?' and its entries as key=value (both encoded with encodeURIComponent) joined by '&',
with keys sorted alphabetically. Skip values that are undefined, null or ''. An array value repeats the key once
per item in order. Add no '?' when nothing remains.
""", r"""
function buildPath(pattern, params = {}, query = {}) {
  const empty = (v) => v === undefined || v === null || v === '';
  const segments = [];
  for (const seg of pattern.split('/').filter(Boolean)) {
    if (seg[0] !== ':') { segments.push(seg); continue; }
    const optional = seg.endsWith('?');
    const name = seg.slice(1, optional ? -1 : undefined);
    if (empty(params[name])) {
      if (optional) continue;
      throw new Error('missing ' + name);
    }
    segments.push(encodeURIComponent(params[name]));
  }
  const pairs = [];
  for (const key of Object.keys(query).sort()) {
    for (const v of [].concat(query[key])) {
      if (!empty(v)) pairs.push(encodeURIComponent(key) + '=' + encodeURIComponent(v));
    }
  }
  return '/' + segments.join('/') + (pairs.length ? '?' + pairs.join('&') : '');
}
""", [
             ["buildPath('/users/:id/posts', {id:'a/b c'})", "'/users/a%2Fb%20c/posts'"],
             ["buildPath('/:lang?/docs/', {})", "'/docs'"],
             ["buildPath('/items/:id', {id:0})", "'/items/0'"],
             ["(()=>{try{buildPath('/users/:id', {id:''}); return 'none'}catch(e){return e.message}})()", "'missing id'"],
             ["buildPath('/s', {}, {q:'a&b', page:2, empty:'', none:null})", "'/s?page=2&q=a%26b'"],
             ["buildPath('/', {}, {tag:['x','y']})", "'/?tag=x&tag=y'"],
             ["buildPath('/a', {}, {v:undefined})", "'/a'"],
         ]),
]

_EFFECTS = [
    _lab("013-operate-effects-2", "Effects: detect changed dependencies", "depsChanged", "prevDeps, nextDeps",
         r"""
Implement depsChanged(prevDeps, nextDeps) deciding whether an effect must run again, following useEffect.
Return true when prevDeps is undefined or null (first render) or nextDeps is undefined or null (no array given).
Otherwise return true if the lengths differ or any position differs according to Object.is (so NaN equals NaN,
0 differs from -0, and two different objects with the same content differ). Two empty arrays give false.
""", r"""
function depsChanged(prevDeps, nextDeps) {
  if (!prevDeps || !nextDeps) return true;
  if (prevDeps.length !== nextDeps.length) return true;
  return nextDeps.some((d, i) => !Object.is(d, prevDeps[i]));
}
""", [
             ["depsChanged([1,'a'], [1,'a'])", "false"],
             ["depsChanged(undefined, [])", "true"],
             ["depsChanged([1], undefined)", "true"],
             ["depsChanged([], [])", "false"],
             ["depsChanged([NaN], [NaN])", "false"],
             ["depsChanged([0], [-0])", "true"],
             ["depsChanged([{}], [{}])", "true"],
             ["depsChanged([1], [1,2])", "true"],
         ]),
    _lab("023-operate-effects-3", "Effects: run setup and cleanup like useEffect", "createEffectSlot", "",
         r"""
Implement createEffectSlot() returning { run(effect, deps), unmount() }, one useEffect slot.
run is called once per render. It calls effect() on the first render, on every render when deps is undefined,
and otherwise only when deps differ from those of the last render (length or any item by Object.is).
effect() may return a cleanup function (any other return value is ignored). Before an effect runs again, call the
previous cleanup exactly once. When deps are unchanged do nothing.
unmount() calls the pending cleanup once; calling unmount() again does nothing, and so does run after unmount.
""", r"""
function createEffectSlot() {
  let deps, cleanup = null, started = false, dead = false;
  const clean = () => { const c = cleanup; cleanup = null; if (c) c(); };
  return {
    run(effect, next) {
      if (dead) return;
      const changed = !started || !next || !deps || next.length !== deps.length
        || next.some((d, i) => !Object.is(d, deps[i]));
      started = true;
      deps = next;
      if (!changed) return;
      clean();
      const result = effect();
      cleanup = typeof result === 'function' ? result : null;
    },
    unmount() { if (!dead) { dead = true; clean(); } },
  };
}
""", [
             ["(()=>{const log=[], s=createEffectSlot(); const fx=id=>()=>{log.push('on '+id); return ()=>log.push('off '+id)}; s.run(fx(1),[1]); s.run(fx(1),[1]); s.run(fx(2),[2]); s.unmount(); return log})()", "['on 1','off 1','on 2','off 2']"],
             ["(()=>{let n=0; const s=createEffectSlot(); s.run(()=>{n++},[]); s.run(()=>{n++},[]); s.run(()=>{n++},[]); return n})()", "1"],
             ["(()=>{const log=[], s=createEffectSlot(); const fx=()=>{log.push('run'); return ()=>log.push('clean')}; s.run(fx); s.run(fx); return log})()", "['run','clean','run']"],
             ["(()=>{let c=0; const s=createEffectSlot(); s.run(()=>()=>c++,[1]); s.unmount(); s.unmount(); return c})()", "1"],
             ["(()=>{let n=0; const s=createEffectSlot(); s.unmount(); s.run(()=>{n++},[1]); return n})()", "0"],
             ["(()=>{let n=0; const s=createEffectSlot(); s.run(()=>{n++; return 5},[1]); s.run(()=>{n++},[2]); s.unmount(); return n})()", "2"],
         ]),
    _lab("033-operate-effects-4", "Effects: debounce with injected timers", "createDebouncer", "fn, delay, timers",
         r"""
Implement createDebouncer(fn, delay, timers) returning { call(value), flush(), cancel() } for a search box.
timers is { setTimeout(callback, ms), clearTimeout(id) }; use only these (not the global ones).
call(value) cancels any scheduled run and schedules fn(value) after delay, so only the latest value is used.
flush() runs a pending call immediately (and cancels its timer); with nothing pending it does nothing.
cancel() drops a pending call. A pending call runs at most once, whether by timer or flush.
""", r"""
function createDebouncer(fn, delay, timers) {
  let id = null, pending = false, latest;
  const fire = () => {
    if (!pending) return;
    pending = false;
    fn(latest);
  };
  const cancel = () => {
    if (pending) timers.clearTimeout(id);
    pending = false;
  };
  return {
    call(value) {
      cancel();
      latest = value;
      pending = true;
      id = timers.setTimeout(fire, delay);
    },
    flush() {
      if (!pending) return;
      timers.clearTimeout(id);
      fire();
    },
    cancel,
  };
}
""", [
             ["(()=>{let q=[],n=0; const t={setTimeout:(f,ms)=>{q.push({id:++n,f,ms}); return n}, clearTimeout:id=>{q=q.filter(x=>x.id!==id)}}; const out=[]; const d=createDebouncer(v=>out.push(v),300,t); d.call('r'); d.call('re'); d.call('rea'); const waiting=q.map(x=>x.ms); q.forEach(x=>x.f()); return [waiting,out]})()", "[[300],['rea']]"],
             ["(()=>{let q=[],n=0; const t={setTimeout:(f)=>{q.push({id:++n,f}); return n}, clearTimeout:id=>{q=q.filter(x=>x.id!==id)}}; const out=[]; const d=createDebouncer(v=>out.push(v),10,t); d.call(1); d.flush(); d.flush(); return [out, q.length]})()", "[[1],0]"],
             ["(()=>{let q=[],n=0; const t={setTimeout:(f)=>{q.push({id:++n,f}); return n}, clearTimeout:id=>{q=q.filter(x=>x.id!==id)}}; const out=[]; const d=createDebouncer(v=>out.push(v),10,t); d.call(1); d.cancel(); d.flush(); return [out, q.length]})()", "[[],0]"],
             ["(()=>{let f; const t={setTimeout:(g)=>{f=g; return 1}, clearTimeout:()=>{}}; const out=[]; const d=createDebouncer(v=>out.push(v),10,t); d.call(0); f(); d.flush(); return out})()", "[0]"],
             ["(()=>{let q=[],n=0; const t={setTimeout:(f)=>{q.push({id:++n,f}); return n}, clearTimeout:id=>{q=q.filter(x=>x.id!==id)}}; const out=[]; const d=createDebouncer(v=>out.push(v),10,t); d.call('a'); q.shift().f(); d.call('b'); q.shift().f(); return out})()", "['a','b']"],
         ]),
    _lab("043-operate-effects-5", "Effects: throttle scroll updates", "createThrottle", "interval",
         r"""
Implement createThrottle(interval) returning { push(time, value), drain(time) } that limits how often a scroll
position is reported. time is a number in milliseconds that never decreases.
push(time, value): if nothing has been emitted yet, or time - lastEmitTime >= interval, emit now: return value,
remember time as lastEmitTime and discard any held value. Otherwise hold value (replacing an older held one)
and return null.
drain(time): if a value is held and time - lastEmitTime >= interval, return it, set lastEmitTime to time and
clear it; otherwise return null. Values are never null, but may be 0.
""", r"""
function createThrottle(interval) {
  let last = null, held = null;
  return {
    push(time, value) {
      if (last === null || time - last >= interval) {
        last = time;
        held = null;
        return value;
      }
      held = value;
      return null;
    },
    drain(time) {
      if (held === null || time - last < interval) return null;
      const value = held;
      held = null;
      last = time;
      return value;
    },
  };
}
""", [
             ["(()=>{const t=createThrottle(100); return [t.push(0,10), t.push(50,20), t.push(99,30), t.drain(100)]})()", "[10,null,null,30]"],
             ["(()=>{const t=createThrottle(100); t.push(0,1); return [t.push(100,2), t.push(150,3), t.push(210,4), t.drain(400)]})()", "[2,null,4,null]"],
             ["(()=>{const t=createThrottle(100); t.push(0,1); t.push(10,0); return [t.drain(50), t.drain(120), t.drain(500)]})()", "[null,0,null]"],
             ["(()=>{const t=createThrottle(100); t.push(0,1); t.push(10,2); t.drain(100); return [t.push(150,3), t.drain(200)]})()", "[null,3]"],
             ["createThrottle(1000).push(5,0)", "0"],
         ]),
    _lab("053-operate-effects-6", "Effects: ignore stale async responses", "createLatestOnly", "onData, onError",
         r"""
Implement createLatestOnly(onData, onError) returning { start(), cancel() } to stop race conditions in effects.
Each start() begins a new request and returns { resolve(data), reject(error), isStale() }.
Only the most recently started request may deliver: resolve calls onData(data) and reject calls onError(error).
Calls from an older request, or from any request after cancel(), are ignored. A request settles once: after
resolve or reject, further calls on it are ignored. isStale() is true once a newer request started or cancel()
ran. resolve and reject return true when they delivered and false otherwise.
""", r"""
function createLatestOnly(onData, onError) {
  let current = 0;
  return {
    start() {
      const mine = ++current;
      let settled = false;
      const deliver = (cb, value) => {
        if (settled || mine !== current) return false;
        settled = true;
        cb(value);
        return true;
      };
      return {
        resolve: (data) => deliver(onData, data),
        reject: (error) => deliver(onError, error),
        isStale: () => mine !== current,
      };
    },
    cancel() { current++; },
  };
}
""", [
             ["(()=>{const out=[]; const l=createLatestOnly(d=>out.push(d), e=>out.push('err '+e)); const a=l.start(), b=l.start(); b.resolve('new'); a.resolve('old'); return out})()", "['new']"],
             ["(()=>{const out=[]; const l=createLatestOnly(d=>out.push(d), e=>out.push('err '+e)); const a=l.start(); l.start(); return [a.reject('x'), a.isStale(), out]})()", "[false,true,[]]"],
             ["(()=>{const out=[]; const l=createLatestOnly(d=>out.push(d), e=>out.push('err '+e)); const a=l.start(); return [a.reject('500'), a.resolve('late'), a.isStale(), out]})()", "[true,false,false,['err 500']]"],
             ["(()=>{const out=[]; const l=createLatestOnly(d=>out.push(d), ()=>{}); const a=l.start(); l.cancel(); return [a.resolve(1), a.isStale(), out]})()", "[false,true,[]]"],
             ["(()=>{const out=[]; const l=createLatestOnly(d=>out.push(d), ()=>{}); l.start(); l.cancel(); const c=l.start(); c.resolve(2); return out})()", "[2]"],
         ]),
    _lab("063-operate-effects-7", "Effects: collect cleanups in a disposer", "createDisposer", "",
         r"""
Implement createDisposer() returning { add(cleanup), dispose(), size() } to tear down many subscriptions.
add(cleanup) registers a function and returns a function that runs that one cleanup early and unregisters it
(calling it twice, or after dispose, does nothing).
dispose() runs all still registered cleanups in reverse order of registration, each exactly once. If one throws,
keep going; dispose returns an array of the error messages in the order they happened (empty when all succeed).
A cleanup added after dispose() runs immediately and is not stored. size() is the number still registered.
""", r"""
function createDisposer() {
  let items = [], done = false;
  return {
    add(cleanup) {
      if (done) { cleanup(); return () => {}; }
      const item = { cleanup };
      items.push(item);
      return () => {
        const i = items.indexOf(item);
        if (i < 0) return;
        items.splice(i, 1);
        cleanup();
      };
    },
    dispose() {
      done = true;
      const errors = [];
      while (items.length) {
        try { items.pop().cleanup(); } catch (e) { errors.push(e.message); }
      }
      return errors;
    },
    size: () => items.length,
  };
}
""", [
             ["(()=>{const log=[], d=createDisposer(); d.add(()=>log.push('socket')); d.add(()=>log.push('timer')); const e=d.dispose(); d.dispose(); return [log,e,d.size()]})()", "[['timer','socket'],[],0]"],
             ["(()=>{const log=[], d=createDisposer(); d.add(()=>log.push(1)); d.add(()=>{throw new Error('b')}); d.add(()=>{throw new Error('c')}); return [d.dispose(), log]})()", "[['c','b'],[1]]"],
             ["(()=>{const log=[], d=createDisposer(); const off=d.add(()=>log.push('a')); d.add(()=>log.push('b')); off(); off(); const n=d.size(); d.dispose(); return [n,log]})()", "[1,['a','b']]"],
             ["(()=>{const log=[], d=createDisposer(); d.dispose(); d.add(()=>log.push('late')); return [log, d.size()]})()", "[['late'],0]"],
             ["(()=>{const log=[], d=createDisposer(); const off=d.add(()=>log.push('x')); d.dispose(); off(); return log})()", "['x']"],
         ]),
    _lab("073-operate-effects-8", "Effects: order cleanups and setups in a commit", "planCommit", "prev, next",
         r"""
Implement planCommit(prev, next) listing what React-like effect processing does when a commit is applied.
prev and next are arrays of { id, deps } describing mounted effects (ids are unique in each). deps is an array,
or null for an effect that runs after every render.
Return an array of strings. First all cleanups: 'cleanup ID' for every effect in prev that is absent from next
(unmounted) or present but must re-run, in prev order. Then all setups: 'setup ID' for every effect in next that
is new or must re-run, in next order. An existing effect must re-run when its new deps are null, or the lengths
differ, or any item differs by Object.is.
""", r"""
function planCommit(prev, next) {
  const changed = (a, b) => !a || !b || a.length !== b.length || b.some((d, i) => !Object.is(d, a[i]));
  const before = new Map(prev.map((e) => [e.id, e]));
  const after = new Map(next.map((e) => [e.id, e]));
  const cleanups = prev.filter((e) => !after.has(e.id) || changed(e.deps, after.get(e.id).deps));
  const setups = next.filter((e) => !before.has(e.id) || changed(before.get(e.id).deps, e.deps));
  return [...cleanups.map((e) => 'cleanup ' + e.id), ...setups.map((e) => 'setup ' + e.id)];
}
""", [
             ["planCommit([{id:'title',deps:['a']},{id:'chat',deps:[1]}], [{id:'title',deps:['b']},{id:'chat',deps:[1]}])", "['cleanup title','setup title']"],
             ["planCommit([], [{id:'a',deps:[]},{id:'b',deps:null}])", "['setup a','setup b']"],
             ["planCommit([{id:'a',deps:[]},{id:'b',deps:[]}], [])", "['cleanup a','cleanup b']"],
             ["planCommit([{id:'a',deps:[]},{id:'b',deps:null}], [{id:'a',deps:[]},{id:'b',deps:null}])", "['cleanup b','setup b']"],
             ["planCommit([{id:'old',deps:[]},{id:'keep',deps:[1]}], [{id:'new',deps:[]},{id:'keep',deps:[2]}])", "['cleanup old','cleanup keep','setup new','setup keep']"],
             ["planCommit([{id:'a',deps:[NaN]}], [{id:'a',deps:[NaN]}])", "[]"],
         ]),
    _lab("083-operate-effects-9", "Effects: poll until a job finishes", "createPoller", "check, delay, setTimer",
         r"""
Implement createPoller(check, delay, setTimer) returning { start(), stop(), status() } for a job status effect.
setTimer(callback, ms) schedules a callback; use only it for waiting. check() returns true when the job is done.
status() is 'idle' before start. start() sets 'running' and calls check() immediately; while it returns false,
schedule the next check after delay. When check returns true the status becomes 'done' and nothing more is
scheduled. If check throws, the status becomes 'error' and nothing more is scheduled.
stop() sets 'stopped' if running, and callbacks already scheduled must then do nothing. start() while running
does nothing; after 'done', 'error' or 'stopped' it starts a new run, and timers from the old run stay ignored.
""", r"""
function createPoller(check, delay, setTimer) {
  let status = 'idle', run = 0;
  const step = (mine) => {
    if (mine !== run || status !== 'running') return;
    let done;
    try { done = check(); } catch (e) { status = 'error'; return; }
    if (mine !== run || status !== 'running') return;
    if (done) status = 'done';
    else setTimer(() => step(mine), delay);
  };
  return {
    start() {
      if (status === 'running') return;
      status = 'running';
      step(++run);
    },
    stop() { if (status === 'running') status = 'stopped'; },
    status: () => status,
  };
}
""", [
             ["(()=>{const q=[]; let n=0; const p=createPoller(()=>++n===3, 50, (f,ms)=>q.push([f,ms])); p.start(); const delays=[]; while(q.length){const [f,ms]=q.shift(); delays.push(ms); f()} return [n, delays, p.status()]})()", "[3,[50,50],'done']"],
             ["(()=>{const q=[]; let n=0; const p=createPoller(()=>{n++; return false}, 5, f=>q.push(f)); const before=p.status(); p.start(); p.stop(); q.shift()(); return [before, n, q.length, p.status()]})()", "['idle',1,0,'stopped']"],
             ["(()=>{const q=[]; const p=createPoller(()=>{throw new Error('down')}, 5, f=>q.push(f)); p.start(); return [p.status(), q.length]})()", "['error',0]"],
             ["(()=>{const q=[]; let n=0; const p=createPoller(()=>{n++; return false}, 5, f=>q.push(f)); p.start(); p.start(); return [n, q.length]})()", "[1,1]"],
             ["(()=>{const q=[]; let n=0; const p=createPoller(()=>{n++; return false}, 5, f=>q.push(f)); p.start(); p.stop(); p.start(); q.shift()(); return [n, q.length, p.status()]})()", "[2,1,'running']"],
             ["(()=>{const p=createPoller(()=>true, 5, ()=>{}); p.stop(); const a=p.status(); p.start(); p.stop(); return [a, p.status()]})()", "['idle','done']"],
         ]),
    _lab("093-operate-effects-10", "Effects: keep one listener with the latest handler", "bindListener", "target, type",
         r"""
Implement bindListener(target, type) returning { update(handler), remove() }, the core of a useEventListener hook.
target has addEventListener(type, fn) and removeEventListener(type, fn).
The first update(handler) adds exactly one listener function to target. Later updates must not add or remove
anything: they only change which handler that listener calls, so events always reach the latest handler with the
same event argument. update(null) keeps the listener but events are ignored.
remove() removes the listener that was added (once; a second call does nothing). If nothing was added it does
nothing. An update after remove() adds a listener again.
""", r"""
function bindListener(target, type) {
  let current = null, listener = null;
  return {
    update(handler) {
      current = handler;
      if (listener) return;
      listener = (event) => { if (current) current(event); };
      target.addEventListener(type, listener);
    },
    remove() {
      if (!listener) return;
      target.removeEventListener(type, listener);
      listener = null;
    },
  };
}
""", [
             ["(()=>{const fns=[]; let adds=0; const t={addEventListener:(_,f)=>{adds++; fns.push(f)}, removeEventListener:(_,f)=>fns.splice(fns.indexOf(f),1)}; const out=[]; const b=bindListener(t,'resize'); b.update(e=>out.push('a'+e)); b.update(e=>out.push('b'+e)); fns.forEach(f=>f(1)); return [adds, out]})()", "[1,['b1']]"],
             ["(()=>{const log=[]; const t={addEventListener:(ty)=>log.push('add '+ty), removeEventListener:(ty)=>log.push('remove '+ty)}; const b=bindListener(t,'keydown'); b.remove(); b.update(()=>{}); b.remove(); b.remove(); return log})()", "['add keydown','remove keydown']"],
             ["(()=>{let f=null; const t={addEventListener:(_,g)=>{f=g}, removeEventListener:(_,g)=>{if(g===f) f=null}}; const b=bindListener(t,'x'); b.update(()=>{}); b.remove(); return f===null})()", "true"],
             ["(()=>{let f; const t={addEventListener:(_,g)=>{f=g}, removeEventListener:()=>{}}; let n=0; const b=bindListener(t,'x'); b.update(()=>n++); f(); b.update(null); f(); return n})()", "1"],
             ["(()=>{let adds=0; const t={addEventListener:()=>adds++, removeEventListener:()=>{}}; const b=bindListener(t,'x'); b.update(()=>{}); b.remove(); b.update(()=>{}); return adds})()", "2"],
         ]),
]

_STATE = [
    _lab("012-build-state-2", "State: todo list reducer", "todoReducer", "todos, action",
         r"""
Implement todoReducer(todos, action) as a pure reducer for a todo list of { id, text, done } items.
Actions: { type: 'add', text } appends an item with done false and id one higher than the largest existing id
(1 for an empty list), using the trimmed text; blank text changes nothing.
{ type: 'toggle', id } flips done. { type: 'remove', id } deletes the item. { type: 'clearDone' } removes done items.
Never mutate the input array or its items. When nothing changes (blank add, unknown id, no done items, unknown
type) return the very same array object.
""", r"""
function todoReducer(todos, action) {
  switch (action.type) {
    case 'add': {
      const text = action.text.trim();
      if (!text) return todos;
      const id = todos.reduce((m, t) => Math.max(m, t.id), 0) + 1;
      return [...todos, { id, text, done: false }];
    }
    case 'toggle':
      return todos.some((t) => t.id === action.id)
        ? todos.map((t) => (t.id === action.id ? { ...t, done: !t.done } : t)) : todos;
    case 'remove':
    case 'clearDone': {
      const next = todos.filter((t) => (action.type === 'remove' ? t.id !== action.id : !t.done));
      return next.length === todos.length ? todos : next;
    }
    default:
      return todos;
  }
}
""", [
             ["todoReducer([], {type:'add',text:'  ship it '})", "[{id:1,text:'ship it',done:false}]"],
             ["todoReducer([{id:5,text:'a',done:false},{id:2,text:'b',done:false}], {type:'add',text:'c'})[2].id", "6"],
             ["(()=>{const s=[{id:1,text:'a',done:false}]; const n=todoReducer(s,{type:'toggle',id:1}); return [n[0].done, s[0].done, n===s]})()", "[true,false,false]"],
             ["(()=>{const s=[{id:1,text:'a',done:false}]; return [todoReducer(s,{type:'toggle',id:9})===s, todoReducer(s,{type:'remove',id:9})===s, todoReducer(s,{type:'clearDone'})===s, todoReducer(s,{type:'add',text:'  '})===s, todoReducer(s,{type:'zz'})===s]})()", "[true,true,true,true,true]"],
             ["todoReducer([{id:1,text:'a',done:true},{id:2,text:'b',done:false}], {type:'clearDone'})", "[{id:2,text:'b',done:false}]"],
             ["todoReducer([{id:1,text:'a',done:false},{id:2,text:'b',done:false}], {type:'remove',id:1}).map(t=>t.id)", "[2]"],
         ]),
    _lab("022-build-state-3", "State: undo and redo history", "createUndoable", "initial, limit",
         r"""
Implement createUndoable(initial, limit) returning { get(), set(value), undo(), redo(), canUndo(), canRedo() }.
set(value) makes value the present, pushes the old present onto the past and empties the future. Setting a value
identical (Object.is) to the present does nothing at all. Keep at most limit past entries, dropping the oldest
(limit defaults to 100). undo() steps back and redo() steps forward; both do nothing when not possible.
get() returns the present. canUndo() and canRedo() return booleans.
""", r"""
function createUndoable(initial, limit = 100) {
  let past = [], present = initial, future = [];
  return {
    get: () => present,
    set(value) {
      if (Object.is(value, present)) return;
      past.push(present);
      while (past.length > limit) past.shift();
      present = value;
      future = [];
    },
    undo() {
      if (!past.length) return;
      future.push(present);
      present = past.pop();
    },
    redo() {
      if (!future.length) return;
      past.push(present);
      present = future.pop();
    },
    canUndo: () => past.length > 0,
    canRedo: () => future.length > 0,
  };
}
""", [
             ["(()=>{const h=createUndoable('a'); h.set('b'); h.set('c'); h.undo(); h.undo(); const x=h.get(); h.redo(); return [x, h.get()]})()", "['a','b']"],
             ["(()=>{const h=createUndoable(0); h.set(1); h.undo(); h.set(2); return [h.canRedo(), h.get(), h.canUndo()]})()", "[false,2,true]"],
             ["(()=>{const h=createUndoable(0); h.undo(); h.redo(); return [h.get(), h.canUndo(), h.canRedo()]})()", "[0,false,false]"],
             ["(()=>{const h=createUndoable(0,2); h.set(1); h.set(2); h.set(3); h.undo(); h.undo(); h.undo(); return [h.get(), h.canUndo()]})()", "[1,false]"],
             ["(()=>{const h=createUndoable(1); h.set(2); h.undo(); h.set(1); return [h.canRedo(), h.canUndo()]})()", "[true,false]"],
         ]),
    _lab("032-build-state-4", "State: slot-based useState", "createHooks", "",
         r"""
Implement createHooks() returning { useState(initial), render(component) } that stores state by call order.
render(component) resets the call position to the first slot, calls component() and returns its result.
Each useState call in a render takes the next slot and returns [value, setValue]. The slot is filled only the
first time: if initial is a function it is called then (and never again) and its result stored.
setValue(next) stores next, or next(currentValue) when next is a function, immediately; it does not render.
Setters keep working after later renders and the same slot returns the identical setter function every time.
Separate createHooks() instances share nothing.
""", r"""
function createHooks() {
  const slots = [];
  let position = 0;
  return {
    useState(initial) {
      const i = position++;
      if (!(i in slots)) {
        const slot = { value: typeof initial === 'function' ? initial() : initial };
        slot.set = (next) => { slot.value = typeof next === 'function' ? next(slot.value) : next; };
        slots[i] = slot;
      }
      return [slots[i].value, slots[i].set];
    },
    render(component) {
      position = 0;
      return component();
    },
  };
}
""", [
             ["(()=>{const h=createHooks(); let inc; const C=()=>{const [n,setN]=h.useState(0); const [s]=h.useState('x'); inc=()=>setN(v=>v+1); return n+s}; const a=h.render(C); inc(); inc(); return [a, h.render(C)]})()", "['0x','2x']"],
             ["(()=>{const h=createHooks(); let calls=0; const C=()=>h.useState(()=>{calls++; return 5})[0]; h.render(C); h.render(C); return [h.render(C), calls]})()", "[5,1]"],
             ["(()=>{const h=createHooks(); const C=()=>h.useState(1)[1]; const a=h.render(C), b=h.render(C); return a===b})()", "true"],
             ["(()=>{const h=createHooks(); let set; const C=()=>{const [v,s]=h.useState('a'); set=s; return v}; h.render(C); const first=set; h.render(C); first('b'); return h.render(C)})()", "'b'"],
             ["(()=>{const a=createHooks(), b=createHooks(); a.render(()=>a.useState(1)[1](9)); return [a.render(()=>a.useState(1)[0]), b.render(()=>b.useState(1)[0])]})()", "[9,1]"],
         ]),
    _lab("042-build-state-5", "State: apply a batch of queued updates", "reduceQueuedUpdates", "initial, queue",
         r"""
Implement reduceQueuedUpdates(initial, queue) computing how React processes the setState calls queued in one event.
queue is an array of updates applied in order. A function update receives the result so far and returns the next
state. A non-function update replaces the state with that value (objects are replaced, not merged; 0, null and
false are valid values).
Return { state, changed } where changed is false only when the final state is identical (Object.is) to initial,
meaning React can skip the re-render.
""", r"""
function reduceQueuedUpdates(initial, queue) {
  const state = queue.reduce((s, u) => (typeof u === 'function' ? u(s) : u), initial);
  return { state, changed: !Object.is(state, initial) };
}
""", [
             ["reduceQueuedUpdates(0, [n=>n+1, n=>n+1, n=>n+1])", "{state:3,changed:true}"],
             ["reduceQueuedUpdates(0, [1, 1, n=>n*10])", "{state:10,changed:true}"],
             ["reduceQueuedUpdates(4, [n=>n+1, n=>n-1])", "{state:4,changed:false}"],
             ["reduceQueuedUpdates('a', [null])", "{state:null,changed:true}"],
             ["reduceQueuedUpdates(5, [])", "{state:5,changed:false}"],
             ["reduceQueuedUpdates({a:1}, [{b:2}]).state", "{b:2}"],
             ["(()=>{const o={a:1}; return reduceQueuedUpdates(o, [s=>{return s}]).changed})()", "false"],
         ]),
    _lab("052-build-state-6", "State: immutable deep update", "setIn", "object, path, value",
         r"""
Implement setIn(object, path, value) returning a copy of nested state with one value replaced.
path is an array of keys (strings, or numbers for array indexes). Copy only the objects and arrays along the path;
every other branch must be the same reference as before, and the input must not be modified. Arrays stay arrays.
A missing (or non-object) step along the way is created: an array when the next key is a number, otherwise an
object. An empty path returns value. If the value at path is already identical (Object.is) and present, return
the original object itself.
""", r"""
function setIn(object, path, value) {
  if (!path.length) return value;
  const [key, ...rest] = path;
  const isObject = object !== null && typeof object === 'object';
  const present = isObject && Object.prototype.hasOwnProperty.call(object, key);
  let child = present ? object[key] : undefined;
  if (rest.length && (child === null || typeof child !== 'object')) child = typeof rest[0] === 'number' ? [] : {};
  const next = rest.length ? setIn(child, rest, value) : value;
  if (present && Object.is(next, object[key])) return object;
  const copy = Array.isArray(object) ? object.slice() : isObject ? { ...object } : typeof key === 'number' ? [] : {};
  copy[key] = next;
  return copy;
}
""", [
             ["setIn({user:{name:'a',age:1}}, ['user','name'], 'b')", "{user:{name:'b',age:1}}"],
             ["(()=>{const s={a:{x:1},b:{y:2},list:[{n:1},{n:2}]}; const n=setIn(s,['list',1,'n'],9); return [n.a===s.a, n.b===s.b, n.list[0]===s.list[0], n.list===s.list, s.list[1].n, n.list[1].n, Array.isArray(n.list)]})()", "[true,true,true,false,2,9,true]"],
             ["setIn({}, ['a',0,'b'], true)", "{a:[{b:true}]}"],
             ["(()=>{const s={a:{b:1}}; return setIn(s,['a','b'],1)===s})()", "true"],
             ["setIn({a:1}, [], 7)", "7"],
             ["setIn({a:null}, ['a','b'], 2)", "{a:{b:2}}"],
         ]),
    _lab("062-build-state-7", "State: shopping cart reducer with totals", "shoppingCartReducer", "state, action",
         r"""
Implement shoppingCartReducer(state, action) for a cart state { lines: [{ sku, price, qty }], count, total }.
Prices are integers in cents. Actions: { type: 'add', sku, price, qty } (qty defaults to 1) adds qty to the line
with that sku (keeping its original price) or appends a new line. { type: 'setQty', sku, qty } sets the quantity;
a quantity of 0 or less removes the line; an unknown sku changes nothing. { type: 'remove', sku } removes a line.
{ type: 'clear' } empties the cart. count is the sum of quantities and total the sum of price * qty, both
recomputed from the lines. Return a new state without mutating the old one; unknown types return state itself.
""", r"""
function shoppingCartReducer(state, action) {
  let lines = state.lines;
  const found = lines.some((l) => l.sku === action.sku);
  if (action.type === 'add') {
    const qty = action.qty === undefined ? 1 : action.qty;
    lines = found ? lines.map((l) => (l.sku === action.sku ? { ...l, qty: l.qty + qty } : l))
      : [...lines, { sku: action.sku, price: action.price, qty }];
  } else if (action.type === 'setQty') {
    if (!found) return state;
    lines = lines.map((l) => (l.sku === action.sku ? { ...l, qty: action.qty } : l)).filter((l) => l.qty > 0);
  } else if (action.type === 'remove') {
    lines = lines.filter((l) => l.sku !== action.sku);
  } else if (action.type === 'clear') {
    lines = [];
  } else {
    return state;
  }
  return {
    lines,
    count: lines.reduce((n, l) => n + l.qty, 0),
    total: lines.reduce((n, l) => n + l.price * l.qty, 0),
  };
}
""", [
             ["shoppingCartReducer({lines:[],count:0,total:0}, {type:'add',sku:'A',price:250})", "{lines:[{sku:'A',price:250,qty:1}],count:1,total:250}"],
             ["shoppingCartReducer({lines:[{sku:'A',price:250,qty:1}],count:1,total:250}, {type:'add',sku:'A',price:999,qty:2})", "{lines:[{sku:'A',price:250,qty:3}],count:3,total:750}"],
             ["shoppingCartReducer({lines:[{sku:'A',price:5,qty:2},{sku:'B',price:7,qty:1}],count:3,total:17}, {type:'setQty',sku:'A',qty:0})", "{lines:[{sku:'B',price:7,qty:1}],count:1,total:7}"],
             ["(()=>{const s={lines:[{sku:'A',price:5,qty:2}],count:2,total:10}; return [shoppingCartReducer(s,{type:'setQty',sku:'Z',qty:4})===s, shoppingCartReducer(s,{type:'??'})===s]})()", "[true,true]"],
             ["(()=>{const s={lines:[{sku:'A',price:5,qty:2}],count:2,total:10}; shoppingCartReducer(s,{type:'add',sku:'A',price:5}); return s.lines[0].qty})()", "2"],
             ["shoppingCartReducer({lines:[{sku:'A',price:5,qty:2}],count:2,total:10}, {type:'clear'})", "{lines:[],count:0,total:0}"],
             ["shoppingCartReducer({lines:[{sku:'A',price:5,qty:2},{sku:'B',price:7,qty:1}],count:3,total:17}, {type:'remove',sku:'B'}).total", "10"],
         ]),
    _lab("072-build-state-8", "State: request status state machine", "fetchReducer", "state, action",
         r"""
Implement fetchReducer(state, action) for a state { status, data, error, requestId }.
status is 'idle', 'loading', 'success' or 'error'. Actions:
{ type: 'start', requestId } goes to 'loading', stores requestId, keeps the old data and clears error.
{ type: 'success', requestId, data } goes to 'success' with data and error null.
{ type: 'failure', requestId, error } goes to 'error' with that error, keeping the old data.
success and failure are only accepted while 'loading' and with the current requestId; otherwise return state itself.
{ type: 'reset' } returns { status: 'idle', data: null, error: null, requestId: null }.
Unknown actions return state itself. Never mutate state.
""", r"""
function fetchReducer(state, action) {
  switch (action.type) {
    case 'start':
      return { status: 'loading', data: state.data, error: null, requestId: action.requestId };
    case 'success':
    case 'failure':
      if (state.status !== 'loading' || state.requestId !== action.requestId) return state;
      return action.type === 'success'
        ? { status: 'success', data: action.data, error: null, requestId: state.requestId }
        : { status: 'error', data: state.data, error: action.error, requestId: state.requestId };
    case 'reset':
      return { status: 'idle', data: null, error: null, requestId: null };
    default:
      return state;
  }
}
""", [
             ["fetchReducer({status:'idle',data:null,error:null,requestId:null}, {type:'start',requestId:1})", "{status:'loading',data:null,error:null,requestId:1}"],
             ["fetchReducer({status:'error',data:[1],error:'x',requestId:1}, {type:'start',requestId:2})", "{status:'loading',data:[1],error:null,requestId:2}"],
             ["(()=>{const s={status:'loading',data:null,error:null,requestId:2}; return fetchReducer(s,{type:'success',requestId:1,data:'stale'})===s})()", "true"],
             ["fetchReducer({status:'loading',data:'old',error:null,requestId:3}, {type:'failure',requestId:3,error:'503'})", "{status:'error',data:'old',error:'503',requestId:3}"],
             ["(()=>{const s={status:'success',data:1,error:null,requestId:3}; return fetchReducer(s,{type:'failure',requestId:3,error:'late'})===s})()", "true"],
             ["fetchReducer({status:'loading',data:null,error:null,requestId:3}, {type:'success',requestId:3,data:0})", "{status:'success',data:0,error:null,requestId:3}"],
             ["fetchReducer({status:'success',data:1,error:null,requestId:3}, {type:'reset'})", "{status:'idle',data:null,error:null,requestId:null}"],
         ]),
    _lab("082-build-state-9", "State: table row selection with shift-click", "selectRows", "state, ids, clicked, shiftKey",
         r"""
Implement selectRows(state, ids, clicked, shiftKey) returning the next selection state of a data table.
state is { selected: [id, ...], anchor: id or null }. ids is the list of row ids in display order.
A plain click toggles clicked in or out of the selection and makes it the anchor.
A shift-click with an anchor that is still in ids selects every row from the anchor to clicked (in either
direction, inclusive), keeping what was already selected, and leaves the anchor unchanged. A shift-click without a
usable anchor behaves like a plain click. A clicked id that is not in ids changes nothing (return state itself).
The returned selected array has no duplicates and follows the order of ids; do not mutate the input.
""", r"""
function selectRows(state, ids, clicked, shiftKey) {
  const to = ids.indexOf(clicked);
  if (to < 0) return state;
  const picked = new Set(state.selected);
  const from = ids.indexOf(state.anchor);
  let anchor = state.anchor;
  if (shiftKey && from >= 0) {
    for (let i = Math.min(from, to); i <= Math.max(from, to); i++) picked.add(ids[i]);
  } else {
    if (picked.has(clicked)) picked.delete(clicked);
    else picked.add(clicked);
    anchor = clicked;
  }
  return { selected: ids.filter((id) => picked.has(id)), anchor };
}
""", [
             ["selectRows({selected:['b'],anchor:'b'}, ['a','b','c','d','e'], 'd', true)", "{selected:['b','c','d'],anchor:'b'}"],
             ["selectRows({selected:['e'],anchor:'d'}, ['a','b','c','d','e'], 'b', true)", "{selected:['b','c','d','e'],anchor:'d'}"],
             ["selectRows({selected:['c'],anchor:'c'}, ['a','b','c'], 'a', false)", "{selected:['a','c'],anchor:'a'}"],
             ["selectRows({selected:['a','b'],anchor:'a'}, ['a','b'], 'b', false)", "{selected:['a'],anchor:'b'}"],
             ["selectRows({selected:[],anchor:'gone'}, ['a','b','c'], 'b', true)", "{selected:['b'],anchor:'b'}"],
             ["(()=>{const s={selected:[],anchor:null}; return selectRows(s, ['a'], 'z', false)===s})()", "true"],
         ]),
    _lab("092-build-state-10", "State: upsert into a normalized store", "upsertMany", "state, items",
         r"""
Implement upsertMany(state, items) merging API records into a normalized store { byId: {}, allIds: [] }.
Each item has an id. A new id is appended to allIds in the order first seen and stored as a copy of the item.
An existing id is shallow-merged: { ...old, ...item }. Several items with one id in the same call merge in order.
If an item changes nothing (every one of its fields is Object.is equal to the stored value) keep the stored
object reference. If nothing changes at all return state itself; if no id is new keep the same allIds array.
Never mutate the input.
""", r"""
function upsertMany(state, items) {
  let byId = state.byId, allIds = state.allIds;
  for (const item of items) {
    const old = Object.prototype.hasOwnProperty.call(byId, item.id) ? byId[item.id] : null;
    if (old && Object.keys(item).every((k) => k in old && Object.is(old[k], item[k]))) continue;
    if (byId === state.byId) byId = { ...byId };
    if (!old) allIds = [...allIds, item.id];
    byId[item.id] = { ...old, ...item };
  }
  return byId === state.byId ? state : { byId, allIds };
}
""", [
             ["upsertMany({byId:{},allIds:[]}, [{id:'u2',n:'B'},{id:'u1',n:'A'}])", "{byId:{u2:{id:'u2',n:'B'},u1:{id:'u1',n:'A'}},allIds:['u2','u1']}"],
             ["upsertMany({byId:{a:{id:'a',n:'x',age:3}},allIds:['a']}, [{id:'a',n:'y'}]).byId.a", "{id:'a',n:'y',age:3}"],
             ["(()=>{const s={byId:{a:{id:'a',n:'x'}},allIds:['a']}; return upsertMany(s,[{id:'a',n:'x'}])===s})()", "true"],
             ["(()=>{const s={byId:{a:{id:'a',n:1},b:{id:'b',n:2}},allIds:['a','b']}; const r=upsertMany(s,[{id:'a',n:9},{id:'b',n:2}]); return [r.allIds===s.allIds, r.byId.b===s.byId.b, s.byId.a.n, r.byId.a.n]})()", "[true,true,1,9]"],
             ["upsertMany({byId:{},allIds:[]}, [{id:'k',a:1},{id:'k',b:2}])", "{byId:{k:{id:'k',a:1,b:2}},allIds:['k']}"],
             ["(()=>{const s={byId:{},allIds:[]}; return [upsertMany(s,[])===s, s.allIds.length]})()", "[true,0]"],
         ]),
]

_FORMS = [
    _lab("015-production-forms-2", "Forms: validate values against a rule table", "validateForm", "values, rules",
         r"""
Implement validateForm(values, rules) returning { valid, errors } for a submit handler.
rules maps a field name to an array of rules checked in order; only the first failing rule's message is stored
in errors[field]. Each rule is { type, message, value }. Types: 'required' fails for undefined, null, false, an
empty array or a string that is blank after trimming (0 passes); 'minLength' and 'maxLength' compare the string
length with value; 'pattern' fails when the RegExp in value does not match; 'custom' calls value(fieldValue,
values) and fails when it returns false. All rules except 'required' and 'custom' are skipped when the field is
empty (undefined, null or ''). valid is true when errors has no keys.
""", r"""
function validateForm(values, rules) {
  const errors = {};
  for (const field of Object.keys(rules)) {
    const v = values[field];
    const empty = v === undefined || v === null || v === '';
    const failed = rules[field].find((r) => {
      if (r.type === 'required') {
        return v === undefined || v === null || v === false || (Array.isArray(v) && !v.length)
          || (typeof v === 'string' && !v.trim());
      }
      if (r.type === 'custom') return r.value(v, values) === false;
      if (empty) return false;
      if (r.type === 'minLength') return v.length < r.value;
      if (r.type === 'maxLength') return v.length > r.value;
      return v.search(r.value) < 0;
    });
    if (failed) errors[field] = failed.message;
  }
  return { valid: Object.keys(errors).length === 0, errors };
}
""", [
             ["validateForm({user:'  '}, {user:[{type:'required',message:'Enter a name'},{type:'minLength',value:3,message:'Too short'}]})", "{valid:false,errors:{user:'Enter a name'}}"],
             ["validateForm({qty:0,nick:''}, {qty:[{type:'required',message:'r'}],nick:[{type:'minLength',value:2,message:'m'},{type:'pattern',value:/^a/,message:'p'}]})", "{valid:true,errors:{}}"],
             ["validateForm({a:'ab',b:'abcdef'}, {a:[{type:'minLength',value:3,message:'min'}],b:[{type:'maxLength',value:5,message:'max'}]}).errors", "{a:'min',b:'max'}"],
             ["validateForm({pw:'abc',again:'abd'}, {again:[{type:'custom',value:(v,all)=>v===all.pw,message:'Passwords differ'}]}).errors", "{again:'Passwords differ'}"],
             ["validateForm({terms:false,tags:[]}, {terms:[{type:'required',message:'accept'}],tags:[{type:'required',message:'pick'}]}).errors", "{terms:'accept',tags:'pick'}"],
             ["(()=>{const r={zip:[{type:'pattern',value:/^\\d{5}$/g,message:'zip'}]}; return [validateForm({zip:'12345'},r).valid, validateForm({zip:'12345'},r).valid, validateForm({zip:'1234'},r).valid]})()", "[true,true,false]"],
         ]),
    _lab("025-production-forms-3", "Forms: track dirty and touched fields", "createFormState", "initialValues",
         r"""
Implement createFormState(initialValues) returning { change(name, value), blur(name), submit(), reset(), view() }.
view() returns { values, dirty, touched, submitted }. values is a copy of the current values; dirty and touched
are arrays of field names in the order of the initial values' keys.
A field is dirty while its value differs (Object.is) from the initial one, so typing the old value back makes it
clean. blur marks a field touched. submit() marks every field touched and sets submitted true.
reset() restores the initial values and clears touched and submitted. change and blur of a name that is not in
initialValues are ignored. The initialValues object must never be modified.
""", r"""
function createFormState(initialValues) {
  const initial = { ...initialValues };
  const names = Object.keys(initial);
  let values = { ...initial }, touched = new Set(), submitted = false;
  return {
    change(name, value) { if (names.includes(name)) values[name] = value; },
    blur(name) { if (names.includes(name)) touched.add(name); },
    submit() { names.forEach((n) => touched.add(n)); submitted = true; },
    reset() { values = { ...initial }; touched = new Set(); submitted = false; },
    view: () => ({
      values: { ...values },
      dirty: names.filter((n) => !Object.is(values[n], initial[n])),
      touched: names.filter((n) => touched.has(n)),
      submitted,
    }),
  };
}
""", [
             ["(()=>{const f=createFormState({name:'',age:1}); f.change('age',2); f.change('name','a'); f.blur('age'); return f.view()})()", "{values:{name:'a',age:2},dirty:['name','age'],touched:['age'],submitted:false}"],
             ["(()=>{const f=createFormState({name:'x'}); f.change('name','xy'); f.change('name','x'); return f.view().dirty})()", "[]"],
             ["(()=>{const f=createFormState({a:1,b:2}); f.blur('b'); f.submit(); return [f.view().touched, f.view().submitted]})()", "[['a','b'],true]"],
             ["(()=>{const init={a:1}; const f=createFormState(init); f.change('a',5); f.submit(); f.reset(); return [f.view(), init.a]})()", "[{values:{a:1},dirty:[],touched:[],submitted:false},1]"],
             ["(()=>{const f=createFormState({a:1}); f.change('zz',1); f.blur('zz'); return [f.view().values, f.view().touched]})()", "[{a:1},[]]"],
             ["(()=>{const f=createFormState({a:1}); f.view().values.a=99; return f.view().values.a})()", "1"],
         ]),
    _lab("035-production-forms-4", "Forms: read a change event by input type", "applyChange", "values, target",
         r"""
Implement applyChange(values, target) returning the next values object for a controlled form's onChange.
target is an input-like object { name, type, value, checked, options }.
For type 'checkbox': when values[name] is an array, add value to it if checked (no duplicates) or remove it if not;
otherwise store the boolean checked. For 'radio': store value only when checked, otherwise change nothing.
For 'number' and 'range': store '' when value is '', else Number(value).
For 'select-multiple': store the array of value for every entry of options with selected true.
For every other type store the string value. A target without a name changes nothing.
Return a new object for a change and the very same values object when nothing is applied; never mutate inputs.
""", r"""
function applyChange(values, target) {
  const { name, type, value, checked, options } = target;
  if (!name) return values;
  let next = value;
  if (type === 'checkbox') {
    const current = values[name];
    if (!Array.isArray(current)) next = checked;
    else if (!checked) next = current.filter((v) => v !== value);
    else next = current.includes(value) ? current : [...current, value];
  } else if (type === 'radio') {
    if (!checked) return values;
  } else if (type === 'number' || type === 'range') {
    next = value === '' ? '' : Number(value);
  } else if (type === 'select-multiple') {
    next = Array.from(options).filter((o) => o.selected).map((o) => o.value);
  }
  return { ...values, [name]: next };
}
""", [
             ["applyChange({age:''}, {name:'age',type:'number',value:'42'})", "{age:42}"],
             ["applyChange({age:3}, {name:'age',type:'number',value:''})", "{age:''}"],
             ["applyChange({news:false}, {name:'news',type:'checkbox',value:'on',checked:true})", "{news:true}"],
             ["(()=>{const v={tags:['a']}; const n=applyChange(v,{name:'tags',type:'checkbox',value:'b',checked:true}); const m=applyChange(n,{name:'tags',type:'checkbox',value:'a',checked:false}); return [v.tags, n.tags, m.tags, applyChange(n,{name:'tags',type:'checkbox',value:'b',checked:true}).tags]})()", "[['a'],['a','b'],['b'],['a','b']]"],
             ["(()=>{const v={plan:'free'}; return [applyChange(v,{name:'plan',type:'radio',value:'pro',checked:false})===v, applyChange(v,{name:'plan',type:'radio',value:'pro',checked:true}).plan]})()", "[true,'pro']"],
             ["applyChange({s:[]}, {name:'s',type:'select-multiple',value:'x',options:[{value:'x',selected:true},{value:'y',selected:false},{value:'z',selected:true}]})", "{s:['x','z']}"],
             ["(()=>{const v={a:'1'}; return [applyChange(v,{name:'',type:'text',value:'q'})===v, applyChange(v,{name:'a',type:'text',value:'007'}).a]})()", "[true,'007']"],
         ]),
    _lab("045-production-forms-5", "Forms: manage a dynamic field array", "fieldArrayReducer", "rows, action",
         r"""
Implement fieldArrayReducer(rows, action) for a repeatable group such as invoice lines.
rows is an array of { key, value }. key is a number used as the React key: it must stay with its row when rows
move and must never be reused within the array.
Actions: { type: 'append', value } adds a row whose key is one more than the largest key present (1 when empty).
{ type: 'update', key, value } replaces that row's value. { type: 'remove', key } deletes that row.
{ type: 'move', from, to } moves the row at index from to index to; if either index is outside the array, or they
are equal, nothing changes. Unknown keys and unknown types change nothing.
Never mutate rows; when nothing changes return rows itself; untouched row objects keep their identity.
""", r"""
function fieldArrayReducer(rows, action) {
  const known = rows.some((r) => r.key === action.key);
  switch (action.type) {
    case 'append':
      return [...rows, { key: rows.reduce((m, r) => Math.max(m, r.key), 0) + 1, value: action.value }];
    case 'update':
      return known ? rows.map((r) => (r.key === action.key ? { key: r.key, value: action.value } : r)) : rows;
    case 'remove':
      return known ? rows.filter((r) => r.key !== action.key) : rows;
    case 'move': {
      const { from, to } = action;
      const inside = (i) => i >= 0 && i < rows.length;
      if (!inside(from) || !inside(to) || from === to) return rows;
      const next = rows.slice();
      next.splice(to, 0, next.splice(from, 1)[0]);
      return next;
    }
    default:
      return rows;
  }
}
""", [
             ["fieldArrayReducer([{key:1,value:'a'},{key:4,value:'b'}], {type:'append',value:'c'})", "[{key:1,value:'a'},{key:4,value:'b'},{key:5,value:'c'}]"],
             ["fieldArrayReducer([], {type:'append',value:''})", "[{key:1,value:''}]"],
             ["fieldArrayReducer([{key:1,value:'a'},{key:2,value:'b'},{key:3,value:'c'}], {type:'move',from:0,to:2}).map(r=>r.key)", "[2,3,1]"],
             ["(()=>{const r=[{key:1,value:'a'},{key:2,value:'b'}]; const n=fieldArrayReducer(r,{type:'update',key:2,value:'z'}); return [n[0]===r[0], n[1].value, r[1].value]})()", "[true,'z','b']"],
             ["fieldArrayReducer([{key:1,value:'a'},{key:2,value:'b'}], {type:'remove',key:1})", "[{key:2,value:'b'}]"],
             ["(()=>{const r=[{key:1,value:'a'}]; return [{type:'remove',key:9},{type:'update',key:9,value:1},{type:'move',from:0,to:1},{type:'move',from:-1,to:0},{type:'x'}].map(a=>fieldArrayReducer(r,a)===r)})()", "[true,true,true,true,true]"],
         ]),
    _lab("055-production-forms-6", "Forms: block double submission", "createSubmitter", "send, onChange",
         r"""
Implement createSubmitter(send, onChange) returning { submit(values), state() } for a submit button.
send(values, done) starts a request and later calls done(error, result) (it may call it immediately).
state() returns { submitting, error, result }, initially { submitting: false, error: null, result: null }.
submit(values) returns false and does nothing while a submission is in flight; otherwise it sets submitting true,
clears error and result, calls send and returns true. done with a truthy error stores error and result null;
otherwise it stores result with error null. submitting becomes false. Only the first done call of a submission
counts. If send itself throws, treat it as done(theThrownError). Call onChange(state()) after every state change.
""", r"""
function createSubmitter(send, onChange) {
  let state = { submitting: false, error: null, result: null };
  const set = (next) => { state = next; onChange({ ...state }); };
  return {
    submit(values) {
      if (state.submitting) return false;
      set({ submitting: true, error: null, result: null });
      let settled = false;
      const done = (error, result) => {
        if (settled) return;
        settled = true;
        set({ submitting: false, error: error || null, result: error ? null : result });
      };
      try { send(values, done); } catch (e) { done(e); }
      return true;
    },
    state: () => ({ ...state }),
  };
}
""", [
             ["(()=>{let finish, sent=0; const s=createSubmitter((v,d)=>{sent++; finish=d}, ()=>{}); const a=s.submit({}), b=s.submit({}); finish(null,'ok'); return [a,b,sent,s.state()]})()", "[true,false,1,{submitting:false,error:null,result:'ok'}]"],
             ["(()=>{const seen=[]; const s=createSubmitter((v,d)=>d(null,v+1), x=>seen.push(x.submitting)); s.submit(1); return [seen, s.state().result]})()", "[[true,false],2]"],
             ["(()=>{let finish; const s=createSubmitter((v,d)=>{finish=d}, ()=>{}); s.submit(); finish('taken'); finish(null,'late'); return s.state()})()", "{submitting:false,error:'taken',result:null}"],
             ["(()=>{const s=createSubmitter(()=>{throw 'offline'}, ()=>{}); const ok=s.submit(); return [ok, s.state().error, s.state().submitting]})()", "[true,'offline',false]"],
             ["(()=>{let n=0; const s=createSubmitter((v,d)=>n++ ? d(null,'second') : d('first'), ()=>{}); s.submit(); s.submit(); return s.state()})()", "{submitting:false,error:null,result:'second'}"],
             ["(()=>{const ds=[]; const s=createSubmitter((v,d)=>ds.push(d), ()=>{}); s.submit(); ds[0](null,1); s.submit(); ds[0](null,'stale'); return s.state().submitting})()", "true"],
         ]),
    _lab("065-production-forms-7", "Forms: check a card number with Luhn", "isValidCardNumber", "input",
         r"""
Implement isValidCardNumber(input) validating a payment card field with the Luhn checksum.
input is a string. Spaces and '-' are allowed as separators and removed. Anything else that is not a digit makes
it invalid. The digit count must be 13 to 19. A number made only of zeros is invalid.
Luhn: starting from the rightmost digit, double every second digit (the second from the right, the fourth, ...);
if a doubled value exceeds 9 subtract 9; the sum of all digits must be divisible by 10. Return a boolean.
""", r"""
function isValidCardNumber(input) {
  const digits = input.replace(/[ -]/g, '');
  if (!/^\d{13,19}$/.test(digits) || /^0+$/.test(digits)) return false;
  let sum = 0;
  for (let i = 0; i < digits.length; i++) {
    let d = Number(digits[digits.length - 1 - i]);
    if (i % 2) { d *= 2; if (d > 9) d -= 9; }
    sum += d;
  }
  return sum % 10 === 0;
}
""", [
             ["isValidCardNumber('4111 1111 1111 1111')", "true"],
             ["isValidCardNumber('4111 1111 1111 1112')", "false"],
             ["isValidCardNumber('3782-822463-10005')", "true"],
             ["isValidCardNumber('4222222222222')", "true"],
             ["isValidCardNumber('0000000000000000')", "false"],
             ["isValidCardNumber('4111a111111111111')", "false"],
             ["isValidCardNumber('059')", "false"],
             ["isValidCardNumber('')", "false"],
         ]),
    _lab("075-production-forms-8", "Forms: format a phone number while typing", "formatPhone", "input",
         r"""
Implement formatPhone(input) formatting a US phone field as the user types.
Remove every non-digit. If more than 10 digits remain and the first is '1', drop that 1; then keep only the first
10 digits. Format by how many digits there are: none gives ''; 1 to 3 gives '(AAA' with no closing bracket
(so deleting characters works); 4 to 6 gives '(AAA) BBB'; 7 to 10 gives '(AAA) BBB-CCCC'.
Formatting an already formatted value returns it unchanged.
""", r"""
function formatPhone(input) {
  let d = input.replace(/\D/g, '');
  if (d.length > 10 && d[0] === '1') d = d.slice(1);
  d = d.slice(0, 10);
  if (!d) return '';
  if (d.length <= 3) return '(' + d;
  if (d.length <= 6) return '(' + d.slice(0, 3) + ') ' + d.slice(3);
  return '(' + d.slice(0, 3) + ') ' + d.slice(3, 6) + '-' + d.slice(6);
}
""", [
             ["formatPhone('4155550134')", "'(415) 555-0134'"],
             ["formatPhone('41')", "'(41'"],
             ["formatPhone('415')", "'(415'"],
             ["formatPhone('4155')", "'(415) 5'"],
             ["formatPhone('+1 (415) 555-0134')", "'(415) 555-0134'"],
             ["formatPhone('415555013499')", "'(415) 555-0134'"],
             ["formatPhone('abc')", "''"],
             ["formatPhone('(415) 555-0')", "'(415) 555-0'"],
         ]),
    _lab("085-production-forms-9", "Forms: multi-step wizard reducer", "wizardReducer", "state, action",
         r"""
Implement wizardReducer(state, action) for a multi-step signup form.
state is { step, data, done, errors, finished }: step is an index, data the collected values, done an array of
completed step indexes (sorted, unique), errors an object, finished a boolean. action.total is the step count.
{ type: 'next', values, errors, total }: if errors has any keys, stay, keep data and store those errors.
Otherwise merge values into data, clear errors, add the current step to done and move forward one step; on the
last step stay there and set finished true.
{ type: 'back' } goes back one step (not below 0), clearing errors and keeping data.
{ type: 'goTo', step } is allowed for a completed step or the first step not yet completed; other targets change
nothing. Once finished, every action returns state itself. Never mutate state.
""", r"""
function wizardReducer(state, action) {
  if (state.finished) return state;
  if (action.type === 'next') {
    const errors = action.errors || {};
    if (Object.keys(errors).length) return { ...state, errors };
    const last = state.step === action.total - 1;
    const done = state.done.includes(state.step) ? state.done : [...state.done, state.step].sort((a, b) => a - b);
    return { step: last ? state.step : state.step + 1, data: { ...state.data, ...action.values }, done,
      errors: {}, finished: last };
  }
  if (action.type === 'back') return state.step === 0 ? state : { ...state, step: state.step - 1, errors: {} };
  if (action.type === 'goTo') {
    let frontier = 0;
    while (state.done.includes(frontier)) frontier++;
    const ok = action.step >= 0 && (state.done.includes(action.step) || action.step === frontier);
    return ok ? { ...state, step: action.step, errors: {} } : state;
  }
  return state;
}
""", [
             ["wizardReducer({step:0,data:{},done:[],errors:{},finished:false}, {type:'next',values:{email:'a@b.co'},total:3})", "{step:1,data:{email:'a@b.co'},done:[0],errors:{},finished:false}"],
             ["wizardReducer({step:1,data:{a:1},done:[0],errors:{},finished:false}, {type:'next',values:{b:2},errors:{b:'bad'},total:3})", "{step:1,data:{a:1},done:[0],errors:{b:'bad'},finished:false}"],
             ["wizardReducer({step:2,data:{a:1},done:[0,1],errors:{},finished:false}, {type:'next',values:{c:3},total:3})", "{step:2,data:{a:1,c:3},done:[0,1,2],errors:{},finished:true}"],
             ["wizardReducer({step:2,data:{a:1},done:[0,1],errors:{x:'y'},finished:false}, {type:'back'})", "{step:1,data:{a:1},done:[0,1],errors:{},finished:false}"],
             ["(()=>{const s={step:0,data:{},done:[0,1],errors:{},finished:false}; return [wizardReducer(s,{type:'goTo',step:2}).step, wizardReducer(s,{type:'goTo',step:1}).step, wizardReducer(s,{type:'goTo',step:3})===s]})()", "[2,1,true]"],
             ["(()=>{const s={step:2,data:{},done:[0,1,2],errors:{},finished:true}; return wizardReducer(s,{type:'back'})===s})()", "true"],
             ["wizardReducer({step:0,data:{},done:[0,1],errors:{},finished:false}, {type:'next',values:{},total:3}).done", "[0,1]"],
         ]),
    _lab("095-production-forms-10", "Forms: validate a booking date range", "validateDateRange", "start, end, maxNights",
         r"""
Implement validateDateRange(start, end, maxNights) for a booking form with two date inputs.
start and end are strings in YYYY-MM-DD form (or '' when empty). Return { nights, errors } where errors may have
keys start and end. For each field: '' gives 'required'; anything that is not a real calendar date in that exact
form (for example 2025-02-29 or 2025-4-1) gives 'invalid'. When both are valid, an end not after start gives
errors.end = 'must be after start', and more than maxNights nights gives errors.end = 'too long'.
nights is the number of nights when there are no errors, otherwise null. Count with UTC so clock changes do not
matter.
""", r"""
function validateDateRange(start, end, maxNights) {
  const errors = {};
  const parse = (s, key) => {
    if (s === '') { errors[key] = 'required'; return null; }
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
    const t = m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : NaN;
    if (Number.isNaN(t) || new Date(t).toISOString().slice(0, 10) !== s) { errors[key] = 'invalid'; return null; }
    return t;
  };
  const a = parse(start, 'start'), b = parse(end, 'end');
  let nights = null;
  if (a !== null && b !== null) {
    const n = (b - a) / 86400000;
    if (n <= 0) errors.end = 'must be after start';
    else if (n > maxNights) errors.end = 'too long';
    else nights = n;
  }
  return { nights, errors };
}
""", [
             ["validateDateRange('2024-02-28', '2024-03-01', 14)", "{nights:2,errors:{}}"],
             ["validateDateRange('', '2025-04-1', 14)", "{nights:null,errors:{start:'required',end:'invalid'}}"],
             ["validateDateRange('2025-02-29', '2025-03-02', 14).errors", "{start:'invalid'}"],
             ["validateDateRange('2025-05-05', '2025-05-05', 14).errors", "{end:'must be after start'}"],
             ["validateDateRange('2025-05-01', '2025-05-09', 7)", "{nights:null,errors:{end:'too long'}}"],
             ["validateDateRange('2025-12-30', '2026-01-06', 7).nights", "7"],
         ]),
]

_A11Y = [
    _lab("016-security-accessibility-2", "Security: escape text for HTML", "escapeHtml", "value",
         r"""
Implement escapeHtml(value) for server-side rendering, so user data cannot become markup.
Replace & with &amp;, < with &lt;, > with &gt;, " with &quot; and ' with &#39;. Every occurrence is replaced and
existing entities are escaped again (so '&lt;' becomes '&amp;lt;'). null and undefined give ''. Other values are
first converted with String().
""", r"""
function escapeHtml(value) {
  if (value === null || value === undefined) return '';
  const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return String(value).replace(/[&<>"']/g, (c) => map[c]);
}
""", [
             ["escapeHtml('<img src=x onerror=\"a()\">')", "'&lt;img src=x onerror=&quot;a()&quot;&gt;'"],
             ["escapeHtml(\"Tom & Jerry's & co\")", "'Tom &amp; Jerry&#39;s &amp; co'"],
             ["escapeHtml('&lt;')", "'&amp;lt;'"],
             ["[escapeHtml(null), escapeHtml(undefined)]", "['','']"],
             ["[escapeHtml(0), escapeHtml(false)]", "['0','false']"],
             ["escapeHtml('a>b>c')", "'a&gt;b&gt;c'"],
         ]),
    _lab("026-security-accessibility-3", "Security: allow only safe link targets", "safeHref", "url",
         r"""
Implement safeHref(url) sanitizing a user-supplied link before it is put in href.
Return '#' for anything that is not a string or is empty after cleaning. Cleaning removes every character with a
code of 32 or less from the start and end, and removes tab and newline characters anywhere (browsers ignore them).
If the cleaned value starts with a scheme (letters, digits, '+', '.', '-' beginning with a letter, then ':'),
allow only http, https, mailto and tel, compared without regard to case; anything else returns '#'.
Values starting with '//' or containing a backslash return '#'. Everything else is a relative link and is allowed.
An allowed value is returned cleaned but otherwise unchanged.
""", r"""
function safeHref(url) {
  if (typeof url !== 'string') return '#';
  const clean = url.replace(/[\t\n\r]/g, '').replace(/^[\u0000-\u0020]+|[\u0000-\u0020]+$/g, '');
  if (!clean || clean.startsWith('//') || clean.includes('\\')) return '#';
  const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(clean);
  if (scheme && !['http', 'https', 'mailto', 'tel'].includes(scheme[1].toLowerCase())) return '#';
  return clean;
}
""", [
             ["safeHref('https://example.com/a?b=1')", "'https://example.com/a?b=1'"],
             ["safeHref('  JavaScript:alert(1)')", "'#'"],
             ["safeHref('java\\tscr\\nipt:alert(1)')", "'#'"],
             ["[safeHref('data:text/html,x'), safeHref('vbscript:x'), safeHref('\\u0001javascript:x')]", "['#','#','#']"],
             ["[safeHref('//evil.example'), safeHref('/\\\\evil.example')]", "['#','#']"],
             ["[safeHref('/docs/a:b'), safeHref('#top'), safeHref('page?x=1')]", "['/docs/a:b','#top','page?x=1']"],
             ["[safeHref('MAILTO:a@b.co'), safeHref(' tel:+15550100 ')]", "['MAILTO:a@b.co','tel:+15550100']"],
             ["[safeHref(null), safeHref('   ')]", "['#','#']"],
         ]),
    _lab("036-security-accessibility-4", "Accessibility: compute a contrast ratio", "contrastRatio", "foreground, background",
         r"""
Implement contrastRatio(foreground, background) returning the WCAG contrast ratio rounded to 2 decimals.
Colors are hex strings '#rgb' or '#rrggbb' in any case; '#abc' means '#aabbcc'. Throw new Error('bad color') for
anything else.
For each channel c = value / 255, use c / 12.92 if c <= 0.04045, else ((c + 0.055) / 1.055) ^ 2.4.
Luminance L = 0.2126 R + 0.7152 G + 0.0722 B. The ratio is (lighter L + 0.05) / (darker L + 0.05), so the order of
the arguments does not matter. Round with Math.round(ratio * 100) / 100.
""", r"""
function contrastRatio(foreground, background) {
  const luminance = (hex) => {
    const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(hex);
    if (!m) throw new Error('bad color');
    const full = m[1].length === 3 ? m[1].replace(/./g, '$&$&') : m[1];
    const [r, g, b] = [0, 2, 4].map((i) => {
      const c = parseInt(full.slice(i, i + 2), 16) / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const [low, high] = [luminance(foreground), luminance(background)].sort((a, b) => a - b);
  return Math.round(((high + 0.05) / (low + 0.05)) * 100) / 100;
}
""", [
             ["contrastRatio('#000', '#FFF')", "21"],
             ["contrastRatio('#ffffff', '#000000')", "21"],
             ["contrastRatio('#777777', '#ffffff')", "4.48"],
             ["contrastRatio('#00f', '#fff')", "8.59"],
             ["contrastRatio('#AbC', '#aabbcc')", "1"],
             ["['red','#12','#12345g'].map(c=>{try{contrastRatio(c,'#fff'); return 'ok'}catch(e){return e.message}})", "['bad color','bad color','bad color']"],
         ]),
    _lab("046-security-accessibility-5", "Accessibility: roving tabindex keyboard navigation", "nextFocusIndex", "items, current, key",
         r"""
Implement nextFocusIndex(items, current, key) returning the index to focus in a vertical menu.
items is an array of { disabled } and current is the focused index, or -1 when nothing is focused.
'ArrowDown' goes to the next enabled item and 'ArrowUp' to the previous one, both wrapping around the ends and
skipping disabled items. From -1, ArrowDown goes to the first enabled item and ArrowUp to the last.
'Home' goes to the first enabled item and 'End' to the last. Any other key returns current. If there is no
enabled item (or no items) return current.
""", r"""
function nextFocusIndex(items, current, key) {
  const enabled = items.map((it, i) => (it.disabled ? -1 : i)).filter((i) => i >= 0);
  if (!enabled.length) return current;
  const first = enabled[0], last = enabled[enabled.length - 1];
  if (key === 'Home') return first;
  if (key === 'End') return last;
  if (key === 'ArrowDown') {
    const next = enabled.find((i) => i > current);
    return next === undefined ? first : next;
  }
  if (key === 'ArrowUp') {
    const prev = enabled.filter((i) => i < current).pop();
    return prev === undefined ? last : prev;
  }
  return current;
}
""", [
             ["nextFocusIndex([{},{disabled:true},{}], 0, 'ArrowDown')", "2"],
             ["nextFocusIndex([{},{},{}], 2, 'ArrowDown')", "0"],
             ["nextFocusIndex([{disabled:true},{},{},{disabled:true}], 1, 'ArrowUp')", "2"],
             ["[nextFocusIndex([{disabled:true},{},{},{disabled:true}], 2, 'Home'), nextFocusIndex([{disabled:true},{},{},{disabled:true}], 1, 'End')]", "[1,2]"],
             ["[nextFocusIndex([{},{},{}], -1, 'ArrowDown'), nextFocusIndex([{},{},{}], -1, 'ArrowUp')]", "[0,2]"],
             ["[nextFocusIndex([{},{}], 1, 'a'), nextFocusIndex([{disabled:true}], 0, 'ArrowDown'), nextFocusIndex([], -1, 'End')]", "[1,0,-1]"],
         ]),
    _lab("056-security-accessibility-6", "Accessibility: audit a tree for missing names", "auditA11y", "tree",
         r"""
Implement auditA11y(tree) returning an array of problem strings for a virtual DOM tree, in depth-first order.
An element is { type, props }; props.children is a string, element, array or missing. Rules:
'img-alt' for an img whose props.alt is undefined (an empty alt is allowed for decorative images);
'button-name' for a button, and 'link-name' for an a, with no accessible name: a name is a non-blank
aria-label, or non-blank text inside it, or a non-empty alt of an img inside it;
'click-role' for a div or span with an onClick but no props.role.
An element with aria-hidden true (or 'true') is skipped with all its descendants. Each entry is 'RULE:ID' where
ID is props.id, or the element type when there is no id.
""", r"""
function auditA11y(tree) {
  const out = [];
  const hidden = (p) => p['aria-hidden'] === true || p['aria-hidden'] === 'true';
  const named = (n) => {
    if (Array.isArray(n)) return n.some(named);
    if (typeof n === 'string' || typeof n === 'number') return String(n).trim() !== '';
    if (!n || typeof n !== 'object') return false;
    const p = n.props || {};
    if (hidden(p)) return false;
    if (n.type === 'img') return !!p.alt;
    return named(p.children);
  };
  const walk = (n) => {
    if (Array.isArray(n)) return n.forEach(walk);
    if (!n || typeof n !== 'object') return;
    const p = n.props || {};
    if (hidden(p)) return;
    const report = (rule) => out.push(rule + ':' + (p.id || n.type));
    if (n.type === 'img' && p.alt === undefined) report('img-alt');
    const labelled = (p['aria-label'] || '').trim() !== '' || named(p.children);
    if (n.type === 'button' && !labelled) report('button-name');
    if (n.type === 'a' && !labelled) report('link-name');
    if ((n.type === 'div' || n.type === 'span') && p.onClick && !p.role) report('click-role');
    walk(p.children);
  };
  walk(tree);
  return out;
}
""", [
             ["auditA11y({type:'div',props:{children:[{type:'img',props:{id:'logo',src:'a'}},{type:'button',props:{children:{type:'i',props:{}}}}]}})", "['img-alt:logo','button-name:button']"],
             ["auditA11y([{type:'img',props:{alt:''}},{type:'button',props:{'aria-label':'Close'}},{type:'a',props:{children:{type:'img',props:{alt:'Home'}}}}])", "[]"],
             ["auditA11y({type:'a',props:{id:'x',children:{type:'img',props:{alt:''}}}})", "['link-name:x']"],
             ["auditA11y([{type:'div',props:{onClick:()=>1,children:'go'}},{type:'span',props:{role:'button',onClick:()=>1}}])", "['click-role:div']"],
             ["auditA11y({type:'div',props:{'aria-hidden':'true',children:{type:'img',props:{}}}})", "[]"],
             ["auditA11y({type:'button',props:{'aria-label':'  ',children:['  ',{type:'span',props:{'aria-hidden':true,children:'x'}}]}})", "['button-name:button']"],
         ]),
    _lab("066-security-accessibility-7", "Accessibility: find skipped heading levels", "headingProblems", "levels",
         r"""
Implement headingProblems(levels) checking the outline of a page from its heading levels (1 to 6) in order.
Return an array of { index, problem }, at most one per heading, in order:
'missing-h1' for the first heading when it is not level 1;
'extra-h1' for every level 1 after the first level 1;
'skipped-level' for a heading (other than the first) more than one level deeper than the heading before it.
Going back up any number of levels is fine. An empty list gives [{ index: -1, problem: 'missing-h1' }].
""", r"""
function headingProblems(levels) {
  if (!levels.length) return [{ index: -1, problem: 'missing-h1' }];
  const out = [];
  let seen = false;
  levels.forEach((level, index) => {
    if (index === 0 && level !== 1) out.push({ index, problem: 'missing-h1' });
    else if (level === 1 && seen) out.push({ index, problem: 'extra-h1' });
    else if (index > 0 && level - levels[index - 1] > 1) out.push({ index, problem: 'skipped-level' });
    if (level === 1) seen = true;
  });
  return out;
}
""", [
             ["headingProblems([1,2,4,2,3])", "[{index:2,problem:'skipped-level'}]"],
             ["headingProblems([2,3])", "[{index:0,problem:'missing-h1'}]"],
             ["headingProblems([1,2,1,3])", "[{index:2,problem:'extra-h1'},{index:3,problem:'skipped-level'}]"],
             ["headingProblems([1,2,3,4,2,3])", "[]"],
             ["headingProblems([])", "[{index:-1,problem:'missing-h1'}]"],
             ["headingProblems([3,1,1])", "[{index:0,problem:'missing-h1'},{index:2,problem:'extra-h1'}]"],
         ]),
    _lab("076-security-accessibility-8", "Security: harden external links", "linkProps", "href, origin, newTab",
         r"""
Implement linkProps(href, origin, newTab) returning the props for a link component.
origin is the site's own origin such as 'https://app.example.com'. A link is external when href starts with
'//' or with a 'http://' or 'https://' scheme (any case) and its origin differs from origin. Compare scheme and
host (with port) without regard to case; a '//' link takes the site's scheme. Relative links are internal.
Return { href } plus: target '_blank' when newTab is true; rel when the link is external or opens a new tab.
rel is 'noopener noreferrer' in both cases, with ' external' appended for external links.
Do not include target or rel keys otherwise. Beware of hosts that merely start with yours.
""", r"""
function linkProps(href, origin, newTab) {
  const split = (url) => /^([a-z]+):\/\/([^/?#]*)/i.exec(url);
  const own = split(origin);
  const full = href.startsWith('//') ? own[1] + ':' + href : href;
  const other = /^https?:\/\//i.test(full) ? split(full) : null;
  const external = !!other && other[0].toLowerCase() !== own[0].toLowerCase();
  const props = { href };
  if (newTab) props.target = '_blank';
  if (external || newTab) props.rel = 'noopener noreferrer' + (external ? ' external' : '');
  return props;
}
""", [
             ["linkProps('https://docs.other.io/a', 'https://app.example.com', true)", "{href:'https://docs.other.io/a',target:'_blank',rel:'noopener noreferrer external'}"],
             ["linkProps('/settings', 'https://app.example.com', false)", "{href:'/settings'}"],
             ["linkProps('HTTPS://APP.example.com/x?y=1', 'https://app.example.com', false)", "{href:'HTTPS://APP.example.com/x?y=1'}"],
             ["linkProps('https://app.example.com.evil.net/', 'https://app.example.com', false).rel", "'noopener noreferrer external'"],
             ["linkProps('//app.example.com/a', 'https://app.example.com', true)", "{href:'//app.example.com/a',target:'_blank',rel:'noopener noreferrer'}"],
             ["[linkProps('//cdn.example.net/f', 'https://app.example.com', false).rel, linkProps('http://app.example.com', 'https://app.example.com', false).rel]", "['noopener noreferrer external','noopener noreferrer external']"],
             ["linkProps('mailto:a@b.co', 'https://app.example.com', false)", "{href:'mailto:a@b.co'}"],
         ]),
    _lab("086-security-accessibility-9", "Accessibility: wire a field to its hint and error", "fieldA11yProps", "id, field",
         r"""
Implement fieldA11yProps(id, field) returning the props that connect a form input to its texts.
field is { label, hint, error, required }; only label is always present.
Return { label: { htmlFor: id }, input: {...}, hintId, errorId }. input always has id. It has
'aria-describedby' listing, space separated, id + '-hint' when there is a hint and then id + '-error' when there
is an error (omit the attribute when neither exists). With an error add 'aria-invalid': true. When required is
true add required: true and 'aria-required': true. Never add those keys otherwise.
hintId and errorId are the ids above or null. Empty strings count as no hint or error.
""", r"""
function fieldA11yProps(id, field) {
  const hintId = field.hint ? id + '-hint' : null;
  const errorId = field.error ? id + '-error' : null;
  const input = { id };
  const described = [hintId, errorId].filter(Boolean).join(' ');
  if (described) input['aria-describedby'] = described;
  if (errorId) input['aria-invalid'] = true;
  if (field.required === true) { input.required = true; input['aria-required'] = true; }
  return { label: { htmlFor: id }, input, hintId, errorId };
}
""", [
             ["fieldA11yProps('email', {label:'Email',hint:'Work address',error:'Required',required:true})", "{label:{htmlFor:'email'},input:{id:'email','aria-describedby':'email-hint email-error','aria-invalid':true,required:true,'aria-required':true},hintId:'email-hint',errorId:'email-error'}"],
             ["fieldA11yProps('n', {label:'Name'})", "{label:{htmlFor:'n'},input:{id:'n'},hintId:null,errorId:null}"],
             ["fieldA11yProps('p', {label:'P',hint:'8 chars'}).input", "{id:'p','aria-describedby':'p-hint'}"],
             ["fieldA11yProps('p', {label:'P',error:'Too short'}).input", "{id:'p','aria-describedby':'p-error','aria-invalid':true}"],
             ["fieldA11yProps('q', {label:'Q',hint:'',error:'',required:false})", "{label:{htmlFor:'q'},input:{id:'q'},hintId:null,errorId:null}"],
         ]),
    _lab("096-security-accessibility-10", "Security: filter props built from user data", "sanitizeProps", "props",
         r"""
Implement sanitizeProps(props) before spreading untrusted data (for example from a CMS) onto an element.
Return a new plain object; never modify the input. Drop: the keys dangerouslySetInnerHTML, ref, __proto__,
constructor and prototype; any key starting with 'on' in any case; any function value.
For the keys href, src, action and formAction (any case) drop the entry when the value, with all characters of
code 32 or less removed, starts with 'javascript:' in any case.
The value of style is kept only if it is a plain object, and then without properties whose string value contains
'url(' or 'expression(' in any case. All other entries are copied unchanged.
""", r"""
function sanitizeProps(props) {
  const blocked = ['dangerouslysetinnerhtml', 'ref', '__proto__', 'constructor', 'prototype'];
  const urls = ['href', 'src', 'action', 'formaction'];
  const out = {};
  for (const key of Object.keys(props)) {
    const k = key.toLowerCase();
    let value = props[key];
    if (blocked.includes(k) || k.startsWith('on') || typeof value === 'function') continue;
    if (urls.includes(k) && String(value).replace(/[\u0000-\u0020]/g, '').toLowerCase().startsWith('javascript:')) continue;
    if (k === 'style') {
      if (!value || typeof value !== 'object' || Array.isArray(value)) continue;
      value = Object.fromEntries(Object.entries(value).filter(([, v]) => !/url\(|expression\(/i.test(String(v))));
    }
    out[key] = value;
  }
  return out;
}
""", [
             ["sanitizeProps({id:'a',onClick:'x()',ONERROR:'y',dangerouslySetInnerHTML:{__html:'<b>'},title:'t'})", "{id:'a',title:'t'}"],
             ["sanitizeProps({href:' Java\\nScript:alert(1)',src:'/ok.png',formAction:'JAVASCRIPT:x'})", "{src:'/ok.png'}"],
             ["sanitizeProps({style:{color:'red',background:'URL(//e)',width:'Expression(1)',zIndex:2}})", "{style:{color:'red',zIndex:2}}"],
             ["[sanitizeProps({style:'color:red'}), sanitizeProps({ref:'r',render:()=>1,tabIndex:0})]", "[{},{tabIndex:0}]"],
             ["(()=>{const p={onClick:'a',style:{a:'url(x)'}}; sanitizeProps(p); return [p.onClick, p.style.a]})()", "['a','url(x)']"],
             ["(()=>{const r=sanitizeProps(JSON.parse('{\"__proto__\":{\"admin\":true},\"alt\":\"javascript: the guide\"}')); return [r.admin===true, Object.keys(r)]})()", "[false,['alt']]"],
         ]),
]

_CONTEXT = [
    _lab("019-backup-context-2", "Context: provider stack like createContext", "createContext", "defaultValue",
         r"""
Implement createContext(defaultValue) returning { provide(value, render), use() } modelling React context.
use() returns the value of the nearest enclosing provide call, or defaultValue outside any provider.
provide(value, render) makes value current while render() runs, returns what render returns, and then restores the
previous value, even if render throws (the error is re-thrown). Providing undefined or null is a real value and
does not fall back to the default. Separate contexts are independent.
""", r"""
function createContext(defaultValue) {
  const stack = [];
  return {
    provide(value, render) {
      stack.push(value);
      try { return render(); } finally { stack.pop(); }
    },
    use: () => (stack.length ? stack[stack.length - 1] : defaultValue),
  };
}
""", [
             ["(()=>{const T=createContext('light'); return [T.use(), T.provide('dark', ()=>T.use()), T.use()]})()", "['light','dark','light']"],
             ["(()=>{const T=createContext(0); const log=[]; T.provide(1, ()=>{log.push(T.use()); T.provide(2, ()=>log.push(T.use())); log.push(T.use())}); return log})()", "[1,2,1]"],
             ["(()=>{const T=createContext('d'); try{T.provide('x', ()=>{throw new Error('boom')})}catch(e){return [e.message, T.use()]} return 'no throw'})()", "['boom','d']"],
             ["createContext('d').provide(null, function(){return 1})", "1"],
             ["(()=>{const T=createContext('d'); return T.provide(null, ()=>T.use())})()", "null"],
             ["(()=>{const A=createContext('a'), B=createContext('b'); return A.provide('A', ()=>[A.use(), B.use()])})()", "['A','b']"],
         ]),
    _lab("029-backup-context-3", "Context: subscriptions that are safe during notify", "createObservable", "value",
         r"""
Implement createObservable(value) returning { get(), set(next), subscribe(listener) } as the store behind a context.
set(next) does nothing when next is identical (Object.is) to the current value. Otherwise it stores next and calls
every listener subscribed at that moment with (next, previous), in subscription order. Listeners added or removed
during a notification take effect from the next one. subscribe returns an unsubscribe function that removes only
that subscription (the same function subscribed twice counts twice) and is safe to call repeatedly.
A listener that throws must not stop the others; after all have run, set re-throws the first error.
""", r"""
function createObservable(value) {
  let current = value, subs = [];
  return {
    get: () => current,
    set(next) {
      if (Object.is(next, current)) return;
      const previous = current;
      current = next;
      let failed = false, first;
      for (const s of subs.slice()) {
        try { s.listener(next, previous); } catch (e) { if (!failed) { failed = true; first = e; } }
      }
      if (failed) throw first;
    },
    subscribe(listener) {
      const sub = { listener };
      subs.push(sub);
      return () => { subs = subs.filter((s) => s !== sub); };
    },
  };
}
""", [
             ["(()=>{const s=createObservable(1), log=[]; s.subscribe((n,p)=>log.push([n,p])); s.set(2); s.set(2); return [log, s.get()]})()", "[[[2,1]],2]"],
             ["(()=>{const s=createObservable(0), log=[]; let off=s.subscribe(()=>{log.push('a'); off()}); s.subscribe(()=>log.push('b')); s.set(1); s.set(2); return log})()", "['a','b','b']"],
             ["(()=>{const s=createObservable(0), log=[]; let added=false; s.subscribe(()=>{if(!added){added=true; s.subscribe(()=>log.push('new'))}}); s.set(1); const first=log.length; s.set(2); return [first, log]})()", "[0,['new']]"],
             ["(()=>{const s=createObservable(0); let n=0; const f=()=>n++; const off=s.subscribe(f); s.subscribe(f); off(); off(); s.set(1); return n})()", "1"],
             ["(()=>{const s=createObservable(0), log=[]; s.subscribe(()=>{throw new Error('one')}); s.subscribe(()=>{log.push('ran'); throw new Error('two')}); try{s.set(1)}catch(e){log.push(e.message)} return log})()", "['ran','one']"],
         ]),
    _lab("039-backup-context-4", "Context: migrate persisted state", "migrateState", "saved, migrations, version",
         r"""
Implement migrateState(saved, migrations, version) upgrading state restored from storage to the current version.
saved is a JSON string such as '{"version":1,"state":{...}}' or null. migrations maps a version number n to a
function that turns state of version n into state of version n + 1. version is the current version.
Return { state, status }. Apply migrations in sequence from the saved version up to version.
status is 'current' when the saved version equals version, 'migrated' when migrations ran, and otherwise state is
null with status: 'empty' (saved is null), 'corrupt' (not valid JSON, not an object, or version not an integer,
or no state key), 'newer' (saved version greater than version), 'missing' (a needed migration is absent) or
'failed' (a migration threw).
""", r"""
function migrateState(saved, migrations, version) {
  const fail = (status) => ({ state: null, status });
  if (saved === null) return fail('empty');
  let data;
  try { data = JSON.parse(saved); } catch (e) { return fail('corrupt'); }
  if (!data || typeof data !== 'object' || !Number.isInteger(data.version) || !('state' in data)) return fail('corrupt');
  if (data.version > version) return fail('newer');
  let state = data.state;
  for (let v = data.version; v < version; v++) {
    if (!migrations[v]) return fail('missing');
    try { state = migrations[v](state); } catch (e) { return fail('failed'); }
  }
  return { state, status: data.version === version ? 'current' : 'migrated' };
}
""", [
             ["migrateState('{\"version\":1,\"state\":{\"name\":\"a\"}}', {1:s=>({user:s.name}), 2:s=>({...s,theme:'dark'})}, 3)", "{state:{user:'a',theme:'dark'},status:'migrated'}"],
             ["migrateState('{\"version\":3,\"state\":[1]}', {}, 3)", "{state:[1],status:'current'}"],
             ["migrateState(null, {}, 1)", "{state:null,status:'empty'}"],
             ["['{oops', 'null', '{\"version\":\"1\",\"state\":1}', '{\"version\":1}'].map(s=>migrateState(s, {}, 1).status)", "['corrupt','corrupt','corrupt','corrupt']"],
             ["migrateState('{\"version\":5,\"state\":1}', {}, 3)", "{state:null,status:'newer'}"],
             ["migrateState('{\"version\":1,\"state\":1}', {1:s=>s}, 3)", "{state:null,status:'missing'}"],
             ["migrateState('{\"version\":1,\"state\":1}', {1:()=>{throw new Error('x')}}, 2)", "{state:null,status:'failed'}"],
         ]),
    _lab("049-backup-context-5", "Context: re-render only when a selected slice changes", "subscribeSelector", "store, selector, onChange, isEqual",
         r"""
Implement subscribeSelector(store, selector, onChange, isEqual) like a useContextSelector hook.
store has getState() and subscribe(listener) which returns an unsubscribe function; listeners get no arguments.
Read the initial selection immediately (do not call onChange for it). After each store notification compute
selector(store.getState()) and compare it with the last reported selection using isEqual (default Object.is).
Only when they differ, call onChange(next, previous) and remember next. Equal results must not replace the
remembered value. Return a function that unsubscribes from the store.
""", r"""
function subscribeSelector(store, selector, onChange, isEqual = Object.is) {
  let last = selector(store.getState());
  return store.subscribe(() => {
    const next = selector(store.getState());
    if (isEqual(last, next)) return;
    const previous = last;
    last = next;
    onChange(next, previous);
  });
}
""", [
             ["(()=>{let s={user:'a',n:0}, f; const store={getState:()=>s, subscribe:l=>{f=l; return ()=>{f=null}}}; const log=[]; subscribeSelector(store, x=>x.user, (n,p)=>log.push([n,p])); s={user:'a',n:1}; f(); s={user:'b',n:1}; f(); return log})()", "[['b','a']]"],
             ["(()=>{let s={n:1}, f; const store={getState:()=>s, subscribe:l=>{f=l; return ()=>{f=null}}}; const log=[]; const off=subscribeSelector(store, x=>x.n, v=>log.push(v)); f(); off(); return [log, f===null]})()", "[[],true]"],
             ["(()=>{let s=1, f; const store={getState:()=>s, subscribe:l=>{f=l; return ()=>{}}}; const log=[]; subscribeSelector(store, x=>x, (n,p)=>log.push([n,p]), (a,b)=>Math.abs(a-b)<5); for (const v of [3,4,7,9,12]) { s=v; f() } return log})()", "[[7,1],[12,7]]"],
             ["(()=>{let s=NaN, f; const store={getState:()=>s, subscribe:l=>{f=l; return ()=>{}}}; let calls=0; subscribeSelector(store, x=>x, ()=>calls++); f(); return calls})()", "0"],
             ["(()=>{let s={a:[1]}, f; const store={getState:()=>s, subscribe:l=>{f=l; return ()=>{}}}; let calls=0; const same=(a,b)=>a.length===b.length && a.every((v,i)=>v===b[i]); subscribeSelector(store, x=>x.a.map(v=>v*2), ()=>calls++, same); s={a:[1]}; f(); s={a:[2]}; f(); return calls})()", "1"],
         ]),
    _lab("059-backup-context-6", "Context: compose store middleware", "applyMiddleware", "reducer, initial, middlewares",
         r"""
Implement applyMiddleware(reducer, initial, middlewares) returning { getState(), dispatch(action) }.
Each middleware is (api) => (next) => (action) => result. api is { getState, dispatch } where dispatch goes through
the whole chain from the first middleware again. The first middleware in the array sees an action first; the last
one's next applies the action: state = reducer(state, action), and returns the action.
dispatch returns whatever the outermost middleware returns. With no middleware, dispatch just applies the action
and returns it. A middleware that does not call next stops the action from reaching the reducer.
""", r"""
function applyMiddleware(reducer, initial, middlewares) {
  let state = initial;
  let chain;
  const api = { getState: () => state, dispatch: (action) => chain(action) };
  const base = (action) => { state = reducer(state, action); return action; };
  chain = middlewares.map((m) => m(api)).reduceRight((next, wrap) => wrap(next), base);
  return api;
}
""", [
             ["(()=>{const log=[]; const mw=id=>()=>next=>a=>{log.push('in '+id); const r=next(a); log.push('out '+id); return r}; const s=applyMiddleware((n,a)=>n+a.by, 0, [mw(1),mw(2)]); s.dispatch({by:5}); return [log, s.getState()]})()", "[['in 1','in 2','out 2','out 1'],5]"],
             ["(()=>{const s=applyMiddleware((n,a)=>n+a, 1, []); return [s.dispatch(2), s.getState()]})()", "[2,3]"],
             ["(()=>{const thunk=api=>next=>a=>typeof a==='function'?a(api.dispatch, api.getState):next(a); const s=applyMiddleware((n,a)=>n+a.by, 0, [thunk]); const r=s.dispatch((d,g)=>{d({by:2}); d({by:g()}); return 'done'}); return [r, s.getState()]})()", "['done',4]"],
             ["(()=>{const block=()=>next=>a=>a.type==='no'?'blocked':next(a); const s=applyMiddleware((n)=>n+1, 0, [block]); return [s.dispatch({type:'no'}), s.getState(), s.dispatch({type:'yes'}).type, s.getState()]})()", "['blocked',0,'yes',1]"],
             ["(()=>{const seen=[]; const spy=()=>next=>a=>{seen.push(a); return next(a)}; const again=api=>next=>a=>{const r=next(a); if(a==='first') api.dispatch('second'); return r}; const s=applyMiddleware((l,a)=>[...l,a], [], [spy,again]); s.dispatch('first'); return [seen, s.getState()]})()", "[['first','second'],['first','second']]"],
         ]),
    _lab("069-backup-context-7", "Context: combine slice reducers", "combineReducers", "reducers",
         r"""
Implement combineReducers(reducers) returning a single (state, action) reducer for an app-wide context.
reducers maps a slice name to a (sliceState, action) reducer. The combined reducer calls each with state[name]
(undefined when state is missing that key, or when state itself is undefined, so the reducer's default applies)
and the action. It returns { name: result, ... } containing only the known slices.
If every slice result is identical (Object.is) to the old one and the old state has exactly the same set of keys,
return the old state object itself. If a slice reducer returns undefined, throw
new Error('undefined slice: ' + name). Never mutate state.
""", r"""
function combineReducers(reducers) {
  const names = Object.keys(reducers);
  return (state, action) => {
    const prev = state || {};
    const next = {};
    let changed = state === undefined || Object.keys(prev).length !== names.length;
    for (const name of names) {
      next[name] = reducers[name](prev[name], action);
      if (next[name] === undefined) throw new Error('undefined slice: ' + name);
      if (!Object.is(next[name], prev[name])) changed = true;
    }
    return changed ? next : state;
  };
}
""", [
             ["combineReducers({n:(s=0,a)=>a.type==='inc'?s+1:s, tags:(s=[])=>s})(undefined, {type:'@init'})", "{n:0,tags:[]}"],
             ["(()=>{const r=combineReducers({n:(s=0,a)=>a.type==='inc'?s+1:s, u:(s={})=>s}); const s={n:1,u:{}}; const t=r(s,{type:'inc'}); return [t.n, t.u===s.u, s.n, r(s,{type:'other'})===s]})()", "[2,true,1,true]"],
             ["combineReducers({a:(s=1)=>s})({a:5,stale:true}, {type:'x'})", "{a:5}"],
             ["combineReducers({a:(s=1)=>s,b:(s=2)=>s})({a:5}, {type:'x'})", "{a:5,b:2}"],
             ["(()=>{try{combineReducers({ok:(s=1)=>s, bad:()=>undefined})(undefined,{type:'x'}); return 'none'}catch(e){return e.message}})()", "'undefined slice: bad'"],
         ]),
    _lab("079-backup-context-8", "Context: transaction with rollback", "createTransactionalStore", "initial",
         r"""
Implement createTransactionalStore(initial) returning { get(), set(patch), transaction(fn), commits() }.
State is a plain object; set(patch) shallow-merges patch into a new state object. commits() is the number of
committed changes. Outside a transaction every set commits once.
transaction(fn) runs fn(). Sets inside are visible to get() at once but count as one commit when fn returns, and
only if any set was made; transaction returns fn's result. If fn throws, restore the state and change count from
before that transaction and re-throw. Transactions nest: an inner one that fails rolls back only its own changes
(the outer may catch the error and continue), and only the outermost one commits.
""", r"""
function createTransactionalStore(initial) {
  let state = initial, commits = 0, depth = 0, pending = 0;
  return {
    get: () => state,
    set(patch) {
      state = { ...state, ...patch };
      if (depth) pending++;
      else commits++;
    },
    transaction(fn) {
      const saved = state, count = pending;
      depth++;
      try {
        return fn();
      } catch (e) {
        state = saved;
        pending = count;
        throw e;
      } finally {
        depth--;
        if (!depth) {
          if (pending) commits++;
          pending = 0;
        }
      }
    },
    commits: () => commits,
  };
}
""", [
             ["(()=>{const s=createTransactionalStore({a:1,b:1}); const r=s.transaction(()=>{s.set({a:2}); s.set({b:s.get().a}); return 'ok'}); return [r, s.get(), s.commits()]})()", "['ok',{a:2,b:2},1]"],
             ["(()=>{const s=createTransactionalStore({a:1}); try{s.transaction(()=>{s.set({a:9}); throw new Error('no')})}catch(e){return [e.message, s.get(), s.commits()]} return 'none'})()", "['no',{a:1},0]"],
             ["(()=>{const s=createTransactionalStore({a:0,b:0}); s.transaction(()=>{s.set({a:1}); try{s.transaction(()=>{s.set({b:1}); throw new Error('x')})}catch(e){}}); return [s.get(), s.commits()]})()", "[{a:1,b:0},1]"],
             ["(()=>{const s=createTransactionalStore({a:0}); s.transaction(()=>{}); s.set({a:1}); s.set({a:2}); return s.commits()})()", "2"],
             ["(()=>{const s=createTransactionalStore({a:0}); s.transaction(()=>{s.transaction(()=>s.set({a:1})); if(s.commits()!==0) throw new Error('early')}); return s.commits()})()", "1"],
             ["(()=>{const s=createTransactionalStore({a:0}); try{s.transaction(()=>{s.transaction(()=>s.set({a:1})); throw new Error('late')})}catch(e){} s.set({a:5}); return [s.get().a, s.commits()]})()", "[5,1]"],
         ]),
    _lab("089-backup-context-9", "Context: rehydrate settings over defaults", "rehydrate", "defaults, savedJson",
         r"""
Implement rehydrate(defaults, savedJson) restoring saved user settings without trusting their shape.
Return a new object with exactly the keys of defaults. savedJson is a JSON string or null; if it is null, invalid
JSON or not a plain object, the result equals the defaults.
For each key take the saved value only when it has the same kind as the default: kinds are string, number,
boolean, array, plain object and null. When both are plain objects apply the same rules recursively (unless the
default object is empty, in which case take the saved object). Arrays are taken whole. A default of null accepts
any saved value. Keys that are not in defaults are dropped. Do not modify defaults or share its nested objects
or arrays with the result.
""", r"""
function rehydrate(defaults, savedJson) {
  const kind = (v) => (v === null ? 'null' : Array.isArray(v) ? 'array' : typeof v);
  const copy = (v) => (v && typeof v === 'object' ? JSON.parse(JSON.stringify(v)) : v);
  const merge = (base, saved) => {
    const out = {};
    for (const key of Object.keys(base)) {
      const d = base[key];
      const has = Object.prototype.hasOwnProperty.call(saved, key);
      const s = has ? saved[key] : undefined;
      if (has && d === null) out[key] = s;
      else if (kind(d) === 'object' && Object.keys(d).length) out[key] = merge(d, kind(s) === 'object' ? s : {});
      else out[key] = has && kind(s) === kind(d) ? s : copy(d);
    }
    return out;
  };
  let saved = null;
  try { saved = JSON.parse(savedJson); } catch (e) { saved = null; }
  return merge(defaults, kind(saved) === 'object' ? saved : {});
}
""", [
             ["rehydrate({theme:'light',size:14,beta:false}, '{\"theme\":\"dark\",\"size\":\"big\",\"extra\":1}')", "{theme:'dark',size:14,beta:false}"],
             ["rehydrate({a:1}, null)", "{a:1}"],
             ["['{bad', '[1]', '\"s\"', 'null'].map(s=>rehydrate({a:1}, s).a)", "[1,1,1,1]"],
             ["rehydrate({ui:{dense:false,cols:['a']},tags:[]}, '{\"ui\":{\"dense\":true,\"junk\":2},\"tags\":{\"x\":1}}')", "{ui:{dense:true,cols:['a']},tags:[]}"],
             ["rehydrate({user:null,filters:{}}, '{\"user\":{\"id\":7},\"filters\":{\"q\":\"x\"}}')", "{user:{id:7},filters:{q:'x'}}"],
             ["(()=>{const d={o:{n:1},l:[1]}; const r=rehydrate(d,null); r.o.n=2; r.l.push(2); return d})()", "{o:{n:1},l:[1]}"],
         ]),
    _lab("099-backup-context-10", "Context: find which provider a component reads", "readContext", "tree, targetId, name, fallback",
         r"""
Implement readContext(tree, targetId, name, fallback) telling what value a component would get from context.
tree is an element { type, props }; props.children is an element, an array, a string or missing.
A provider is an element with type 'Provider' and props { context, value, children }.
Find the element with props.id === targetId and return the value of the closest ancestor provider whose
props.context === name, or fallback when there is none. The target's own provider props do not count, and
providers that are siblings or in other branches must be ignored. A provided value of null, 0 or false is
returned as it is. If no element has that id, throw new Error('not found').
""", r"""
function readContext(tree, targetId, name, fallback) {
  let found = false, result;
  const walk = (node, value) => {
    if (found) return;
    if (Array.isArray(node)) return node.forEach((c) => walk(c, value));
    if (!node || typeof node !== 'object') return;
    const props = node.props || {};
    if (props.id === targetId) { found = true; result = value; return; }
    walk(props.children, node.type === 'Provider' && props.context === name ? props.value : value);
  };
  walk(tree, fallback);
  if (!found) throw new Error('not found');
  return result;
}
""", [
             ["readContext({type:'Provider',props:{context:'theme',value:'dark',children:{type:'div',props:{id:'t'}}}}, 't', 'theme', 'light')", "'dark'"],
             ["readContext({type:'div',props:{children:[{type:'Provider',props:{context:'theme',value:'dark',children:'x'}},{type:'b',props:{id:'t'}}]}}, 't', 'theme', 'light')", "'light'"],
             ["readContext({type:'Provider',props:{context:'n',value:1,children:{type:'Provider',props:{context:'n',value:0,children:{type:'Provider',props:{context:'other',value:9,children:{type:'i',props:{id:'t'}}}}}}}}, 't', 'n', 5)", "0"],
             ["readContext({type:'Provider',props:{id:'t',context:'n',value:1}}, 't', 'n', 'outside')", "'outside'"],
             ["readContext({type:'Provider',props:{context:'u',value:null,children:[[{type:'p',props:{id:'t'}}]]}}, 't', 'u', 'guest')", "null"],
             ["(()=>{try{readContext({type:'div',props:{}}, 'zz', 'n', 1); return 'none'}catch(e){return e.message}})()", "'not found'"],
         ]),
]

_ERRORS = [
    _lab("018-observability-error-boundaries-2", "Error boundaries: state with reset keys", "createBoundary", "onError",
         r"""
Implement createBoundary(onError) returning { capture(error, keys), update(keys), reset(), state() }.
state() returns { hasError, error }, initially { hasError: false, error: null }.
capture(error, keys) is called when a child throws: it stores the error, remembers keys (the resetKeys array at
that moment) and calls onError(error). While already in error, further captures are ignored.
update(keys) is called on each new render with the current resetKeys: if in error and keys differ from the
remembered ones (length or any item by Object.is) clear the error. reset() clears the error unconditionally.
keys may be omitted and then means an empty array.
""", r"""
function createBoundary(onError) {
  let error = null, has = false, saved = [];
  const clear = () => { has = false; error = null; };
  return {
    capture(err, keys = []) {
      if (has) return;
      has = true;
      error = err;
      saved = keys.slice();
      onError(err);
    },
    update(keys = []) {
      if (has && (keys.length !== saved.length || keys.some((k, i) => !Object.is(k, saved[i])))) clear();
    },
    reset: clear,
    state: () => ({ hasError: has, error }),
  };
}
""", [
             ["(()=>{const seen=[]; const b=createBoundary(e=>seen.push(e)); b.capture('boom',['u1']); b.capture('again',['u1']); return [b.state(), seen]})()", "[{hasError:true,error:'boom'},['boom']]"],
             ["(()=>{const b=createBoundary(()=>{}); b.capture('x',['u1',2]); b.update(['u1',2]); const a=b.state().hasError; b.update(['u2',2]); return [a, b.state()]})()", "[true,{hasError:false,error:null}]"],
             ["(()=>{const b=createBoundary(()=>{}); b.capture('x'); b.update(); const a=b.state().hasError; b.update([1]); return [a, b.state().hasError]})()", "[true,false]"],
             ["(()=>{let n=0; const b=createBoundary(()=>n++); b.capture('a'); b.reset(); b.capture('b'); return [n, b.state().error]})()", "[2,'b']"],
             ["(()=>{const b=createBoundary(()=>{}); b.capture(0,[NaN]); b.update([NaN]); return b.state()})()", "{hasError:true,error:0}"],
             ["(()=>{const keys=[1]; const b=createBoundary(()=>{}); b.capture('x',keys); keys[0]=2; b.update(keys); return b.state().hasError})()", "false"],
         ]),
    _lab("028-observability-error-boundaries-3", "Error boundaries: render the nearest fallback", "renderWithBoundaries", "node",
         r"""
Implement renderWithBoundaries(node) that renders a component tree to a string with error boundaries.
A node is a string, an array of nodes, or an object. { render } is a component: render() returns a node and may
throw. { boundary: true, fallback, children } is an error boundary: it renders children, and if anything inside
throws it renders fallback(error.message) instead (fallback returns a node).
Arrays are concatenated. An error is handled by the nearest enclosing boundary only, and the whole content of
that boundary is replaced (no partial output), while siblings outside it still render. If a fallback throws, the
next boundary outward handles that error. With no boundary the error propagates to the caller.
null renders as ''.
""", r"""
function renderWithBoundaries(node) {
  if (node === null) return '';
  if (typeof node === 'string') return node;
  if (Array.isArray(node)) return node.map(renderWithBoundaries).join('');
  if (node.boundary) {
    try {
      return renderWithBoundaries(node.children);
    } catch (error) {
      return renderWithBoundaries(node.fallback(error.message));
    }
  }
  return renderWithBoundaries(node.render());
}
""", [
             ["renderWithBoundaries(['<', {boundary:true, fallback:m=>'['+m+']', children:['ok ', {render:()=>{throw new Error('boom')}}]}, '>'])", "'<[boom]>'"],
             ["renderWithBoundaries({boundary:true, fallback:()=>'outer', children:['a', {boundary:true, fallback:()=>'inner', children:{render:()=>{throw new Error('x')}}}, 'b']})", "'ainnerb'"],
             ["renderWithBoundaries({boundary:true, fallback:m=>m, children:{boundary:true, fallback:()=>{throw new Error('fallback broke')}, children:{render:()=>{throw new Error('first')}}}})", "'fallback broke'"],
             ["(()=>{try{renderWithBoundaries(['a',{render:()=>{throw new Error('unhandled')}}]); return 'none'}catch(e){return e.message}})()", "'unhandled'"],
             ["renderWithBoundaries({render:()=>['x', null, {render:()=>'y'}]})", "'xy'"],
             ["renderWithBoundaries({boundary:true, fallback:()=>({render:()=>'retry'}), children:{render:()=>({render:()=>{throw new Error('deep')}})}})", "'retry'"],
         ]),
    _lab("038-observability-error-boundaries-4", "Observability: normalize anything thrown", "normalizeError", "thrown",
         r"""
Implement normalizeError(thrown) turning whatever was thrown into { name, message, causes } for logging.
An object with a string message (including Error instances) keeps its message and uses its name if that is a
non-empty string, else 'Error'. A string becomes { name: 'Error', message: the string }. null or undefined gives
message 'Unknown error'. Anything else gives message JSON.stringify(thrown), or String(thrown) if that fails or
returns undefined.
causes is the chain of thrown.cause values, each normalized to 'name: message', outermost first; stop after 5
entries and when a cause was already seen (cycles).
""", r"""
function normalizeError(thrown) {
  const describe = (v) => {
    if (v && typeof v === 'object' && typeof v.message === 'string') {
      return { name: typeof v.name === 'string' && v.name ? v.name : 'Error', message: v.message };
    }
    if (typeof v === 'string') return { name: 'Error', message: v };
    if (v === null || v === undefined) return { name: 'Error', message: 'Unknown error' };
    let text;
    try { text = JSON.stringify(v); } catch (e) { text = undefined; }
    return { name: 'Error', message: text === undefined ? String(v) : text };
  };
  const causes = [], seen = [thrown];
  let current = thrown;
  while (causes.length < 5 && current && current.cause !== undefined && current.cause !== null
    && !seen.includes(current.cause)) {
    current = current.cause;
    seen.push(current);
    const d = describe(current);
    causes.push(d.name + ': ' + d.message);
  }
  return { ...describe(thrown), causes };
}
""", [
             ["normalizeError(new TypeError('x is not a function'))", "{name:'TypeError',message:'x is not a function',causes:[]}"],
             ["[normalizeError('plain').message, normalizeError(null).message, normalizeError(undefined).message]", "['plain','Unknown error','Unknown error']"],
             ["[normalizeError({code:7}).message, normalizeError(42).message]", "['{\"code\":7}','42']"],
             ["normalizeError({message:'load failed',name:'',cause:{name:'HttpError',message:'500',cause:'socket'}})", "{name:'Error',message:'load failed',causes:['HttpError: 500','Error: socket']}"],
             ["(()=>{const a={message:'a'}, b={message:'b',cause:a}; a.cause=b; return normalizeError(a).causes})()", "['Error: b']"],
             ["(()=>{let e={message:'0'}; for(let i=1;i<9;i++) e={message:String(i),cause:e}; return normalizeError(e).causes.length})()", "5"],
             ["(()=>{const o={}; o.self=o; return normalizeError(o).message})()", "'[object Object]'"],
         ]),
    _lab("048-observability-error-boundaries-5", "Observability: deduplicate error reports", "createReporter", "send, windowMs",
         r"""
Implement createReporter(send, windowMs) returning { report(error, time), flush() } that avoids log floods.
error is { name, message }; two errors are the same when both fields match. time is in milliseconds and never
decreases.
report sends { name, message, count: 1 } immediately for an error not seen in the last windowMs, and returns true.
Repeats within windowMs of the last send are only counted, returning false. The first report at or after
windowMs from the last send sends again with count = 1 + the number of suppressed repeats.
flush() sends { name, message, count } with count = the suppressed number for every error that has suppressed
repeats, in the order the errors were first seen, then resets those counts to zero.
""", r"""
function createReporter(send, windowMs) {
  const seen = new Map();
  return {
    report(error, time) {
      const { name, message } = error;
      const key = JSON.stringify([name, message]);
      const entry = seen.get(key);
      if (entry && time - entry.sent < windowMs) { entry.suppressed++; return false; }
      send({ name, message, count: 1 + (entry ? entry.suppressed : 0) });
      seen.set(key, { name, message, sent: time, suppressed: 0 });
      return true;
    },
    flush() {
      for (const entry of seen.values()) {
        if (!entry.suppressed) continue;
        send({ name: entry.name, message: entry.message, count: entry.suppressed });
        entry.suppressed = 0;
      }
    },
  };
}
""", [
             ["(()=>{const out=[]; const r=createReporter(x=>out.push(x.count), 1000); const e={name:'E',message:'m'}; const res=[r.report(e,0), r.report(e,10), r.report(e,999), r.report(e,1000)]; return [res, out]})()", "[[true,false,false,true],[1,3]]"],
             ["(()=>{const out=[]; const r=createReporter(x=>out.push(x), 100); r.report({name:'a',message:'bc'},0); r.report({name:'ab',message:'c'},1); return out})()", "[{name:'a',message:'bc',count:1},{name:'ab',message:'c',count:1}]"],
             ["(()=>{const out=[]; const r=createReporter(x=>out.push(x.name+x.count), 100); const a={name:'A',message:''}, b={name:'B',message:''}; r.report(a,0); r.report(b,0); r.report(b,1); r.report(a,2); r.report(a,3); r.flush(); r.flush(); return out})()", "['A1','B1','A2','B1']"],
             ["(()=>{const out=[]; const r=createReporter(x=>out.push(x.count), 100); const e={name:'E',message:'m'}; r.report(e,0); r.report(e,1); r.flush(); r.report(e,200); return out})()", "[1,1,1]"],
             ["(()=>{const r=createReporter(()=>{}, 100); const e={name:'E',message:'m'}; r.report(e,0); r.report(e,90); return [r.report(e,100), r.report(e,150)]})()", "[true,false]"],
         ]),
    _lab("058-observability-error-boundaries-6", "Observability: redact secrets before logging", "redact", "value, keys",
         r"""
Implement redact(value, keys) returning a safe deep copy of an error context before it is sent to a log service.
keys is an array of sensitive names. Any object property whose name contains one of them, ignoring case, gets the
value '[REDACTED]' (whatever its type was). Other objects and arrays are copied recursively. A reference back to
an object that is currently being copied (a cycle) becomes '[Circular]'; the same object reached twice by
different paths is copied both times. Functions become '[Function]'. Primitives are unchanged.
Never modify the input.
""", r"""
function redact(value, keys) {
  const secret = keys.map((k) => k.toLowerCase());
  const path = new Set();
  const walk = (v) => {
    if (typeof v === 'function') return '[Function]';
    if (!v || typeof v !== 'object') return v;
    if (path.has(v)) return '[Circular]';
    path.add(v);
    const out = Array.isArray(v) ? v.map(walk) : {};
    if (!Array.isArray(v)) {
      for (const k of Object.keys(v)) {
        out[k] = secret.some((s) => k.toLowerCase().includes(s)) ? '[REDACTED]' : walk(v[k]);
      }
    }
    path.delete(v);
    return out;
  };
  return walk(value);
}
""", [
             ["redact({user:'ada',Password:'p',authToken:{v:1},n:3}, ['password','token'])", "{user:'ada',Password:'[REDACTED]',authToken:'[REDACTED]',n:3}"],
             ["redact([{headers:{Authorization:'Bearer x',accept:'json'}}], ['authorization'])", "[{headers:{Authorization:'[REDACTED]',accept:'json'}}]"],
             ["(()=>{const a={id:1}; a.self=a; return redact(a,[])})()", "{id:1,self:'[Circular]'}"],
             ["(()=>{const s={x:1}; return redact({a:s,b:[s]},['zzz'])})()", "{a:{x:1},b:[{x:1}]}"],
             ["redact({onRetry:()=>1,v:null}, [])", "{onRetry:'[Function]',v:null}"],
             ["(()=>{const o={pin:'1',deep:{pin:'2'}}; redact(o,['pin']); return o})()", "{pin:'1',deep:{pin:'2'}}"],
             ["redact('text', ['text'])", "'text'"],
         ]),
    _lab("068-observability-error-boundaries-7", "Observability: keep a breadcrumb trail", "createBreadcrumbs", "limit",
         r"""
Implement createBreadcrumbs(limit) returning { add(type, message, time), snapshot(), clear() }.
The trail records what the user did before a crash and keeps only the newest limit entries.
add stores { type, message, time, count: 1 }. If the newest stored entry has the same type and message, do not add
a new one: increase its count and set its time to the new time.
snapshot() returns the entries oldest first as independent copies, so later adds or edits to the returned data
do not affect each other. clear() empties the trail. A limit of 0 stores nothing.
""", r"""
function createBreadcrumbs(limit) {
  let entries = [];
  return {
    add(type, message, time) {
      const last = entries[entries.length - 1];
      if (last && last.type === type && last.message === message) {
        last.count++;
        last.time = time;
        return;
      }
      entries.push({ type, message, time, count: 1 });
      while (entries.length > limit) entries.shift();
    },
    snapshot: () => entries.map((e) => ({ ...e })),
    clear() { entries = []; },
  };
}
""", [
             ["(()=>{const b=createBreadcrumbs(3); b.add('click','save',1); b.add('click','save',5); b.add('nav','/a',6); return b.snapshot()})()", "[{type:'click',message:'save',time:5,count:2},{type:'nav',message:'/a',time:6,count:1}]"],
             ["(()=>{const b=createBreadcrumbs(2); ['a','b','c','d'].forEach((m,i)=>b.add('log',m,i)); return b.snapshot().map(e=>e.message)})()", "['c','d']"],
             ["(()=>{const b=createBreadcrumbs(5); b.add('a','x',1); b.add('b','x',2); b.add('a','x',3); return b.snapshot().map(e=>e.count)})()", "[1,1,1]"],
             ["(()=>{const b=createBreadcrumbs(5); b.add('a','x',1); const s=b.snapshot(); s[0].count=99; s.push(1); b.add('a','x',2); return [s[0].count, b.snapshot().length, b.snapshot()[0].count]})()", "[99,1,2]"],
             ["(()=>{const b=createBreadcrumbs(5); b.add('a','x',1); b.clear(); b.add('a','x',2); return b.snapshot()[0].count})()", "1"],
             ["(()=>{const b=createBreadcrumbs(0); b.add('a','x',1); b.add('a','x',2); return b.snapshot()})()", "[]"],
         ]),
    _lab("078-observability-error-boundaries-8", "Observability: build a component stack trace", "componentStack", "tree, id",
         r"""
Implement componentStack(tree, id) returning the component stack string shown in an error report.
tree is a node { name, id, children } where children is an array and may be missing. Find the first node (depth
first) with that id. The result lists that node first and then each ancestor up to the root, one per line as
'    in NAME' (four spaces), joined with '\n'. Names that start with a lower-case letter are host elements and are
left out, except when the failing node itself is one. A node with no name shows as 'Anonymous'.
Return '' when the id is not found.
""", r"""
function componentStack(tree, id) {
  const find = (node, above) => {
    const path = [node, ...above];
    if (node.id === id) return path;
    for (const child of node.children || []) {
      const found = find(child, path);
      if (found) return found;
    }
    return null;
  };
  const path = find(tree, []);
  if (!path) return '';
  return path.filter((n, i) => i === 0 || !/^[a-z]/.test(n.name || ''))
    .map((n) => '    in ' + (n.name || 'Anonymous')).join('\n');
}
""", [
             ["componentStack({name:'App',children:[{name:'main',children:[{name:'Cart',id:'c'}]}]}, 'c')", r"""'    in Cart\n    in App'"""],
             ["componentStack({name:'App',children:[{name:'List',children:[{name:'li',id:'x'}]}]}, 'x')", r"""'    in li\n    in List\n    in App'"""],
             ["componentStack({name:'App',children:[{name:'Nav'},{children:[{name:'Item',id:'i'}]}]}, 'i')", r"""'    in Item\n    in Anonymous\n    in App'"""],
             ["componentStack({name:'App',id:'root'}, 'root')", "'    in App'"],
             ["componentStack({name:'App',children:[]}, 'nope')", "''"],
         ]),
    _lab("088-observability-error-boundaries-9", "Error boundaries: retry a failing loader", "retry", "load, attempts, shouldRetry",
         r"""
Implement retry(load, attempts, shouldRetry) behind a 'Try again' fallback, for a synchronous loader.
Call load(attempt) with attempt 1, 2, ... until it returns, at most attempts times (attempts below 1 counts as 1).
After a failure call shouldRetry(error, attempt) when given; a false result stops retrying. It is not called
after the last allowed attempt.
Return { ok: true, value, attempts } on success, or { ok: false, error, attempts } with the last error's message,
where attempts is the number of calls made to load.
""", r"""
function retry(load, attempts, shouldRetry) {
  const max = Math.max(1, attempts);
  for (let n = 1; ; n++) {
    try {
      return { ok: true, value: load(n), attempts: n };
    } catch (e) {
      if (n >= max || (shouldRetry && !shouldRetry(e, n))) return { ok: false, error: e.message, attempts: n };
    }
  }
}
""", [
             ["retry(n=>{if(n<3) throw new Error('flaky'); return 'data'}, 5)", "{ok:true,value:'data',attempts:3}"],
             ["retry(n=>{throw new Error('down '+n)}, 3)", "{ok:false,error:'down 3',attempts:3}"],
             ["retry(()=>{throw new Error('401')}, 5, e=>e.message!=='401')", "{ok:false,error:'401',attempts:1}"],
             ["(()=>{const asked=[]; retry(()=>{throw new Error('x')}, 3, (e,n)=>{asked.push(n); return true}); return asked})()", "[1,2]"],
             ["retry(n=>n, 0)", "{ok:true,value:1,attempts:1}"],
             ["retry(()=>0, 2)", "{ok:true,value:0,attempts:1}"],
         ]),
    _lab("098-observability-error-boundaries-10", "Observability: rate web vitals at the 75th percentile", "summarizeVitals", "samples, thresholds",
         r"""
Implement summarizeVitals(samples, thresholds) for a performance dashboard.
samples is an array of { name, value }. thresholds maps a metric name to [good, poor].
Return an object with one entry per metric in thresholds: { p75, rating, count }.
p75 uses the nearest-rank method: sort that metric's values numerically and take the item at position
ceil(0.75 * count), counting from 1. rating is 'good' when p75 <= good, 'poor' when p75 > poor, otherwise
'needs-improvement'. A metric with no samples is { p75: null, rating: null, count: 0 }. Samples for unknown
names and values that are not finite numbers are ignored. Do not modify the input.
""", r"""
function summarizeVitals(samples, thresholds) {
  const out = {};
  for (const [name, [good, poor]] of Object.entries(thresholds)) {
    const values = samples.filter((s) => s.name === name && Number.isFinite(s.value)).map((s) => s.value)
      .sort((a, b) => a - b);
    if (!values.length) { out[name] = { p75: null, rating: null, count: 0 }; continue; }
    const p75 = values[Math.ceil(0.75 * values.length) - 1];
    out[name] = { p75, rating: p75 <= good ? 'good' : p75 > poor ? 'poor' : 'needs-improvement', count: values.length };
  }
  return out;
}
""", [
             ["summarizeVitals([{name:'LCP',value:900},{name:'LCP',value:10000},{name:'LCP',value:2000},{name:'LCP',value:3000}], {LCP:[2500,4000]})", "{LCP:{p75:3000,rating:'needs-improvement',count:4}}"],
             ["summarizeVitals([], {CLS:[0.1,0.25]})", "{CLS:{p75:null,rating:null,count:0}}"],
             ["summarizeVitals([{name:'INP',value:200}], {INP:[200,500]}).INP.rating", "'good'"],
             ["[500,501].map(v=>summarizeVitals([{name:'INP',value:v}], {INP:[200,500]}).INP.rating)", "['needs-improvement','poor']"],
             ["summarizeVitals([{name:'TTFB',value:NaN},{name:'TTFB',value:'5'},{name:'TTFB',value:100},{name:'other',value:1}], {TTFB:[800,1800]})", "{TTFB:{p75:100,rating:'good',count:1}}"],
             ["summarizeVitals([1,2,3,4,5].map(v=>({name:'m',value:v})), {m:[1,2]}).m", "{p75:4,rating:'poor',count:5}"],
         ]),
]

_PERF = [
    _lab("017-automation-performance-2", "Performance: memoized selector", "createSelector", "inputSelectors, combine",
         r"""
Implement createSelector(inputSelectors, combine) returning a memoized selector like the one in Reselect.
selector(state, ...args) calls every input selector with (state, ...args), in order, and then returns
combine(...results). combine must be called again only when at least one input result differs (Object.is) from
the previous call; otherwise return the previous output (the same reference). The input selectors run every time.
selector.recomputations() returns how often combine has run. Separate selectors have separate caches.
""", r"""
function createSelector(inputSelectors, combine) {
  let last = null, output, runs = 0;
  const selector = (...args) => {
    const inputs = inputSelectors.map((f) => f(...args));
    if (!last || inputs.some((v, i) => !Object.is(v, last[i]))) {
      output = combine(...inputs);
      last = inputs;
      runs++;
    }
    return output;
  };
  selector.recomputations = () => runs;
  return selector;
}
""", [
             ["(()=>{const s=createSelector([x=>x.items, x=>x.min], (items,min)=>items.filter(i=>i>=min)); const items=[1,5,9]; const a=s({items,min:5,t:1}), b=s({items,min:5,t:2}); return [a, a===b, s.recomputations()]})()", "[[5,9],true,1]"],
             ["(()=>{const s=createSelector([x=>x.n], n=>n*2); return [s({n:1}), s({n:2}), s({n:2}), s({n:1}), s.recomputations()]})()", "[2,4,4,2,3]"],
             ["(()=>{const s=createSelector([(st,id)=>st.byId[id]], u=>u.name); const st={byId:{a:{name:'A'},b:{name:'B'}}}; return [s(st,'a'), s(st,'b'), s(st,'b'), s.recomputations()]})()", "['A','B','B',2]"],
             ["(()=>{let reads=0; const s=createSelector([x=>{reads++; return x}], x=>x); s(1); s(1); return [reads, s.recomputations()]})()", "[2,1]"],
             ["(()=>{const a=createSelector([x=>x], x=>x+1), b=createSelector([x=>x], x=>x+2); a(NaN); a(NaN); return [a.recomputations(), b.recomputations(), b(1)]})()", "[1,0,3]"],
         ]),
    _lab("027-automation-performance-3", "Performance: window a long list", "visibleRange", "scrollTop, height, rowHeight, count, overscan",
         r"""
Implement visibleRange(scrollTop, height, rowHeight, count, overscan) for a virtualized list of equal rows.
Return { start, end, offsetY, totalHeight }. start is the first row index to render and end is one past the last.
Visible rows are those overlapping the viewport [scrollTop, scrollTop + height); a row that only touches an edge
is not visible. Then add overscan rows on each side and clamp to 0..count.
offsetY is start * rowHeight and totalHeight is count * rowHeight. scrollTop is first clamped to the range
0 .. max(0, totalHeight - height), as happens after the list shrinks. With count 0 everything is 0.
""", r"""
function visibleRange(scrollTop, height, rowHeight, count, overscan) {
  const totalHeight = count * rowHeight;
  const top = Math.min(Math.max(0, scrollTop), Math.max(0, totalHeight - height));
  const first = Math.floor(top / rowHeight);
  const last = Math.ceil((top + height) / rowHeight);
  const start = Math.max(0, Math.min(count, first - overscan));
  const end = Math.max(start, Math.min(count, last + overscan));
  return { start, end, offsetY: start * rowHeight, totalHeight };
}
""", [
             ["visibleRange(100, 100, 20, 1000, 0)", "{start:5,end:10,offsetY:100,totalHeight:20000}"],
             ["visibleRange(105, 100, 20, 1000, 2)", "{start:3,end:13,offsetY:60,totalHeight:20000}"],
             ["visibleRange(0, 90, 20, 1000, 3)", "{start:0,end:8,offsetY:0,totalHeight:20000}"],
             ["visibleRange(99999, 100, 20, 50, 1)", "{start:44,end:50,offsetY:880,totalHeight:1000}"],
             ["visibleRange(-30, 500, 20, 3, 0)", "{start:0,end:3,offsetY:0,totalHeight:60}"],
             ["visibleRange(40, 100, 20, 0, 5)", "{start:0,end:0,offsetY:0,totalHeight:0}"],
         ]),
    _lab("037-automation-performance-4", "Performance: keyed child reconciliation", "diffKeyed", "prevKeys, nextKeys",
         r"""
Implement diffKeyed(prevKeys, nextKeys) listing the DOM work needed to update a keyed list, as React does it.
Keys are unique strings in each array. Return { remove, insert, move }, arrays of keys.
remove: keys of prevKeys that are gone, in prevKeys order. insert: keys that are new, in nextKeys order.
move: among kept keys, walk nextKeys in order remembering the largest old index seen so far (lastIndex, starting
at -1); a kept key whose old index is smaller than lastIndex must move, otherwise lastIndex becomes its old index.
List moved keys in nextKeys order.
""", r"""
function diffKeyed(prevKeys, nextKeys) {
  const old = new Map(prevKeys.map((k, i) => [k, i]));
  const keep = new Set(nextKeys);
  const insert = [], move = [];
  let lastIndex = -1;
  for (const key of nextKeys) {
    if (!old.has(key)) insert.push(key);
    else if (old.get(key) < lastIndex) move.push(key);
    else lastIndex = old.get(key);
  }
  return { remove: prevKeys.filter((k) => !keep.has(k)), insert, move };
}
""", [
             ["diffKeyed(['a','b','c'], ['c','a','b'])", "{remove:[],insert:[],move:['a','b']}"],
             ["diffKeyed(['a','b','c'], ['a','b','c'])", "{remove:[],insert:[],move:[]}"],
             ["diffKeyed(['a','b','c','d'], ['b','x','d','y'])", "{remove:['a','c'],insert:['x','y'],move:[]}"],
             ["diffKeyed(['a','b'], ['z','a','b'])", "{remove:[],insert:['z'],move:[]}"],
             ["diffKeyed(['a','b','c','d'], ['d','c','b','a'])", "{remove:[],insert:[],move:['c','b','a']}"],
             ["diffKeyed([], ['a'])", "{remove:[],insert:['a'],move:[]}"],
             ["diffKeyed(['constructor'], [])", "{remove:['constructor'],insert:[],move:[]}"],
         ]),
    _lab("047-automation-performance-5", "Performance: least recently used cache", "createLRU", "capacity",
         r"""
Implement createLRU(capacity) returning { get(key), set(key, value), has(key), keys() } to bound a query cache.
get returns the stored value, or null when absent, and marks the key as most recently used.
set stores the value and marks the key as most recently used (also when overwriting); if the size then exceeds
capacity, drop the least recently used key. has reports presence without changing the order.
keys() returns the keys from least to most recently used. Keys are strings (any string, such as 'constructor',
must work) and a stored value of 0 or false is a normal value. A capacity of 0 stores nothing.
""", r"""
function createLRU(capacity) {
  const map = new Map();
  const touch = (key, value) => { map.delete(key); map.set(key, value); };
  return {
    get(key) {
      if (!map.has(key)) return null;
      const value = map.get(key);
      touch(key, value);
      return value;
    },
    set(key, value) {
      touch(key, value);
      if (map.size > capacity) map.delete(map.keys().next().value);
    },
    has: (key) => map.has(key),
    keys: () => [...map.keys()],
  };
}
""", [
             ["(()=>{const c=createLRU(2); c.set('a',1); c.set('b',2); c.get('a'); c.set('c',3); return c.keys()})()", "['a','c']"],
             ["(()=>{const c=createLRU(2); c.set('a',1); c.set('b',2); c.set('a',10); c.set('c',3); return [c.has('b'), c.get('a')]})()", "[false,10]"],
             ["(()=>{const c=createLRU(2); c.set('a',1); c.set('b',2); c.has('a'); c.set('c',3); return c.keys()})()", "['b','c']"],
             ["(()=>{const c=createLRU(3); c.set('constructor',0); return [c.get('constructor'), c.get('toString'), c.keys()]})()", "[0,null,['constructor']]"],
             ["(()=>{const c=createLRU(3); c.set('10',1); c.set('2',2); c.set('1',3); return c.keys()})()", "['10','2','1']"],
             ["(()=>{const c=createLRU(0); c.set('a',1); return [c.keys(), c.get('a')]})()", "[[],null]"],
         ]),
    _lab("057-automation-performance-6", "Performance: time-slice a long task list", "createScheduler", "budget",
         r"""
Implement createScheduler(budget) returning { add(cost, priority, id), runSlice(), pending() } like a render
scheduler that yields to the browser.
add queues a unit of work with a cost in milliseconds and a priority (a lower number is more urgent).
runSlice() runs one frame: repeatedly take the most urgent queued unit (ties in the order added) and, if its cost
fits in what is left of budget, run it; stop at the first unit that does not fit (do not skip ahead to smaller
ones). A unit whose cost exceeds the whole budget runs alone when it is first in a slice, so the queue cannot get
stuck. Return the ids run, in order. pending() returns how many units are still queued.
""", r"""
function createScheduler(budget) {
  const queue = [];
  let order = 0;
  return {
    add(cost, priority, id) { queue.push({ cost, priority, id, order: order++ }); },
    runSlice() {
      queue.sort((a, b) => a.priority - b.priority || a.order - b.order);
      const ran = [];
      let used = 0;
      while (queue.length && (used + queue[0].cost <= budget || !ran.length)) {
        used += queue[0].cost;
        ran.push(queue.shift().id);
      }
      return ran;
    },
    pending: () => queue.length,
  };
}
""", [
             ["(()=>{const s=createScheduler(10); s.add(4,2,'a'); s.add(4,1,'b'); s.add(4,2,'c'); return [s.runSlice(), s.pending(), s.runSlice()]})()", "[['b','a'],1,['c']]"],
             ["(()=>{const s=createScheduler(10); s.add(6,1,'a'); s.add(6,1,'b'); s.add(1,1,'c'); return [s.runSlice(), s.runSlice()]})()", "[['a'],['b','c']]"],
             ["(()=>{const s=createScheduler(5); s.add(50,1,'huge'); s.add(1,2,'small'); return [s.runSlice(), s.runSlice()]})()", "[['huge'],['small']]"],
             ["(()=>{const s=createScheduler(5); s.add(2,1,'a'); s.add(50,2,'huge'); return [s.runSlice(), s.runSlice()]})()", "[['a'],['huge']]"],
             ["(()=>{const s=createScheduler(10); s.add(5,3,'low'); s.add(5,1,'x'); s.runSlice(); s.add(10,0,'urgent'); return [s.runSlice(), s.pending()]})()", "[['urgent'],0]"],
             ["createScheduler(10).runSlice()", "[]"],
         ]),
    _lab("067-automation-performance-7", "Performance: compute a minimal prop patch", "diffProps", "prev, next",
         r"""
Implement diffProps(prev, next) returning the patch a renderer applies to a DOM node: { set, remove }.
set is an object of attributes to write: keys of next that are new or whose value differs (Object.is).
remove is an array, sorted alphabetically, of keys present in prev but missing from next or now undefined or null.
Ignore the keys 'children' and 'key'. The key 'style' is compared property by property: set.style holds only the
changed or added properties, and properties that disappeared are set to '' there. Omit set.style when no style
property changed. A style that is missing counts as {}; 'style' itself never appears in remove.
""", r"""
function diffProps(prev, next) {
  const set = {}, remove = [];
  const skip = ['children', 'key', 'style'];
  const gone = (v) => v === undefined || v === null;
  for (const k of Object.keys(next)) {
    if (!skip.includes(k) && !gone(next[k]) && !Object.is(prev[k], next[k])) set[k] = next[k];
  }
  for (const k of Object.keys(prev)) {
    if (!skip.includes(k) && !gone(prev[k]) && gone(next[k])) remove.push(k);
  }
  const a = prev.style || {}, b = next.style || {};
  const style = {};
  for (const k of Object.keys(b)) if (!Object.is(a[k], b[k])) style[k] = b[k];
  for (const k of Object.keys(a)) if (!(k in b)) style[k] = '';
  if (Object.keys(style).length) set.style = style;
  return { set, remove: remove.sort() };
}
""", [
             ["diffProps({id:'a',title:'t',tabIndex:0}, {id:'a',tabIndex:1,role:'tab'})", "{set:{tabIndex:1,role:'tab'},remove:['title']}"],
             ["diffProps({style:{color:'red',top:0}}, {style:{color:'red',left:1}})", "{set:{style:{left:1,top:''}},remove:[]}"],
             ["diffProps({style:{a:1},children:'x',key:'1'}, {style:{a:1},children:'y',key:'2'})", "{set:{},remove:[]}"],
             ["diffProps({z:1,b:2,a:3}, {z:null,b:undefined})", "{set:{},remove:['a','b','z']}"],
             ["diffProps({style:{m:1}}, {})", "{set:{style:{m:''}},remove:[]}"],
             ["diffProps({checked:false,v:NaN}, {checked:0,v:NaN})", "{set:{checked:0},remove:[]}"],
         ]),
    _lab("077-automation-performance-8", "Performance: find wasted renders", "findWastedRenders", "commits",
         r"""
Implement findWastedRenders(commits) analysing profiler data to decide what to memoize.
commits is an array of commits, each an array of { name, props, ms } for the components that rendered. A render
is wasted when the same component name rendered in an earlier commit and its props are shallow-equal to the props
of its most recent earlier render (same keys, each value Object.is equal). The first render is never wasted.
Return an array of { name, count, ms } for components with at least one wasted render, where ms is the total time
of the wasted renders, sorted by ms descending and then by name.
""", r"""
function findWastedRenders(commits) {
  const last = new Map(), totals = new Map();
  const same = (a, b) => Object.keys(a).length === Object.keys(b).length
    && Object.keys(a).every((k) => k in b && Object.is(a[k], b[k]));
  for (const commit of commits) {
    for (const { name, props, ms } of commit) {
      if (last.has(name) && same(last.get(name), props)) {
        const t = totals.get(name) || { name, count: 0, ms: 0 };
        t.count++;
        t.ms += ms;
        totals.set(name, t);
      }
      last.set(name, props);
    }
  }
  return [...totals.values()].sort((a, b) => b.ms - a.ms || (a.name < b.name ? -1 : 1));
}
""", [
             ["findWastedRenders([[{name:'Row',props:{id:1},ms:3},{name:'Nav',props:{},ms:1}],[{name:'Row',props:{id:1},ms:4},{name:'Nav',props:{},ms:2}]])", "[{name:'Row',count:1,ms:4},{name:'Nav',count:1,ms:2}]"],
             ["findWastedRenders([[{name:'A',props:{v:1},ms:1}],[{name:'A',props:{v:2},ms:1}],[{name:'A',props:{v:1},ms:1}]])", "[]"],
             ["findWastedRenders([[{name:'A',props:{s:{}},ms:1}],[{name:'A',props:{s:{}},ms:1}]])", "[]"],
             ["findWastedRenders([[{name:'B',props:{a:1},ms:2},{name:'A',props:{},ms:2}],[],[{name:'B',props:{a:1},ms:5},{name:'A',props:{},ms:5}],[{name:'B',props:{a:1},ms:1},{name:'A',props:{},ms:1}]])", "[{name:'A',count:2,ms:6},{name:'B',count:2,ms:6}]"],
             ["findWastedRenders([[{name:'C',props:{a:1},ms:1}],[{name:'C',props:{a:1,b:2},ms:1}]])", "[]"],
         ]),
    _lab("087-automation-performance-9", "Performance: Suspense-style resource cache", "createResource", "load",
         r"""
Implement createResource(load) returning { read(key), invalidate(key) } as used by a Suspense data cache.
load(key, resolve, reject) starts a request; it later calls resolve(value) or reject(error) (or calls one of them
immediately). read(key) starts the load only the first time for a key and then behaves by status: while pending it
throws { pending: true, key } (the very same object on every read of that request); after success it returns the
value; after failure it throws the error. Only the first resolve or reject counts.
invalidate(key) forgets the entry so the next read loads again; a late answer from the old request must not
affect the new entry. Different keys are independent.
""", r"""
function createResource(load) {
  const cache = new Map();
  return {
    read(key) {
      let entry = cache.get(key);
      if (!entry) {
        entry = { status: 'pending', value: null, signal: { pending: true, key } };
        cache.set(key, entry);
        const settle = (status) => (value) => {
          if (entry.status !== 'pending') return;
          entry.status = status;
          entry.value = value;
        };
        load(key, settle('ok'), settle('error'));
      }
      if (entry.status === 'pending') throw entry.signal;
      if (entry.status === 'error') throw entry.value;
      return entry.value;
    },
    invalidate(key) { cache.delete(key); },
  };
}
""", [
             ["(()=>{let done, loads=0; const r=createResource((k,res)=>{loads++; done=res}); let a,b; try{r.read('u')}catch(e){a=e} try{r.read('u')}catch(e){b=e} done('Ada'); return [a.pending, a.key, a===b, r.read('u'), loads]})()", "[true,'u',true,'Ada',1]"],
             ["createResource((k,res)=>res(k+'!')).read('now')", "'now!'"],
             ["(()=>{let ok, fail; const r=createResource((k,res,rej)=>{ok=res; fail=rej}); try{r.read(1)}catch(e){} fail('nope'); ok('late'); try{r.read(1); return 'returned'}catch(e){return e}})()", "'nope'"],
             ["(()=>{const rs=[]; const r=createResource((k,res)=>rs.push(res)); try{r.read('k')}catch(e){} r.invalidate('k'); try{r.read('k')}catch(e){} rs[0]('old'); let during; try{during=r.read('k')}catch(e){during=e.pending} rs[1]('new'); return [during, r.read('k'), rs.length]})()", "[true,'new',2]"],
             ["(()=>{let n=0; const r=createResource((k,res)=>res(++n)); return [r.read('a'), r.read('b'), r.read('a')]})()", "[1,2,1]"],
         ]),
    _lab("097-automation-performance-10", "Performance: batch store notifications", "createBatcher", "flush",
         r"""
Implement createBatcher(flush) returning { update(key, value), batch(fn) } so many updates cause one render.
flush(changes) receives a plain object of key to latest value.
Outside a batch, update calls flush immediately with { key: value }. Inside batch(fn), updates are collected and
flush is called once when the outermost batch ends, only if there is something to report; a later value for a key
replaces the earlier one and keys keep the order of their first update. batch returns fn's result.
If fn throws, the collected changes are still flushed and the error propagates, and the batcher keeps working.
An update made from inside flush is outside the batch and flushes at once.
""", r"""
function createBatcher(flush) {
  let depth = 0, changes = null;
  return {
    update(key, value) {
      if (!depth) { flush({ [key]: value }); return; }
      changes = changes || {};
      changes[key] = value;
    },
    batch(fn) {
      depth++;
      try {
        return fn();
      } finally {
        depth--;
        if (!depth && changes) {
          const out = changes;
          changes = null;
          flush(out);
        }
      }
    },
  };
}
""", [
             ["(()=>{const out=[]; const b=createBatcher(c=>out.push(c)); const r=b.batch(()=>{b.update('a',1); b.update('b',2); b.update('a',3); return 'r'}); return [r, out, Object.keys(out[0])]})()", "['r',[{a:3,b:2}],['a','b']]"],
             ["(()=>{const out=[]; const b=createBatcher(c=>out.push(c)); b.update('x',1); b.update('x',2); return out})()", "[{x:1},{x:2}]"],
             ["(()=>{const out=[]; const b=createBatcher(c=>out.push(c)); b.batch(()=>{b.batch(()=>b.update('a',1)); if(out.length) out.push('early'); b.update('b',2)}); b.batch(()=>{}); return out})()", "[{a:1,b:2}]"],
             ["(()=>{const out=[]; const b=createBatcher(c=>out.push(c)); try{b.batch(()=>{b.update('a',1); throw new Error('x')})}catch(e){out.push(e.message)} b.update('b',2); return out})()", "[{a:1},'x',{b:2}]"],
             ["(()=>{const out=[]; let b; b=createBatcher(c=>{out.push(c); if('a' in c) b.update('echo',c.a)}); b.batch(()=>b.update('a',5)); return out})()", "[{a:5},{echo:5}]"],
         ]),
]

_COMPONENTS = [
    _lab("011-learn-components-2", "Components: write createElement", "createElement", "type, config, ...children",
         r"""
Implement createElement(type, config, ...children) returning { type, key, props } like React's function.
config may be null or undefined. key is config.key converted to a string, or null when absent. props holds every
other entry of config. children are flattened to any depth and null, undefined, true and false are removed (0 and
'' are kept). If one child remains, props.children is that child; if several, the array; if none were left, keep
whatever config.children held, or omit props.children. Passed children override config.children.
Do not modify config.
""", r"""
function createElement(type, config, ...children) {
  const { key, ...props } = config || {};
  const kids = children.flat(Infinity).filter((c) => c !== null && c !== undefined && typeof c !== 'boolean');
  if (kids.length === 1) props.children = kids[0];
  else if (kids.length) props.children = kids;
  return { type, key: key === undefined ? null : String(key), props };
}
""", [
             ["createElement('a', {href:'/x',key:7}, 'Go')", "{type:'a',key:'7',props:{href:'/x',children:'Go'}}"],
             ["createElement('br', null)", "{type:'br',key:null,props:{}}"],
             ["createElement('ul', null, ['a',['b',false,null]], 'c').props.children", "['a','b','c']"],
             ["createElement('p', {}, 0, false).props", "{children:0}"],
             ["createElement('p', {children:'cfg'}).props.children", "'cfg'"],
             ["createElement('p', {children:'cfg'}, 'arg').props.children", "'arg'"],
             ["(()=>{const c={key:'k',id:1}; createElement('i',c,'x'); return c})()", "{key:'k',id:1}"],
         ]),
    _lab("021-learn-components-3", "Components: render elements to an HTML string", "renderToString", "node",
         r"""
Implement renderToString(node) rendering a virtual DOM tree to HTML.
A node is a string, number, null, undefined, boolean, array, or { type, props } with a tag name as type.
null, undefined and booleans render as ''. Text escapes &, < and >; attribute values also escape " as &quot;.
props.children is rendered inside the tag. className is written as class and htmlFor as for. Attributes keep
their order. A value of true writes just the name; false, null, undefined and functions are left out.
The void elements br, hr, img, input, link and meta are written as <tag ...> with no closing tag or children.
""", r"""
function renderToString(node) {
  if (node === null || node === undefined || typeof node === 'boolean') return '';
  if (Array.isArray(node)) return node.map(renderToString).join('');
  const escape = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  if (typeof node !== 'object') return escape(node);
  const { children, ...rest } = node.props || {};
  const names = { className: 'class', htmlFor: 'for' };
  let attrs = '';
  for (const [key, value] of Object.entries(rest)) {
    if (value === false || value === null || value === undefined || typeof value === 'function') continue;
    attrs += ' ' + (names[key] || key);
    if (value !== true) attrs += '="' + escape(value).replace(/"/g, '&quot;') + '"';
  }
  const open = '<' + node.type + attrs + '>';
  if (['br', 'hr', 'img', 'input', 'link', 'meta'].includes(node.type)) return open;
  return open + renderToString(children) + '</' + node.type + '>';
}
""", [
             ["renderToString({type:'div',props:{className:'card',children:[{type:'h2',props:{children:'Hi'}},' there']}})", "'<div class=\"card\"><h2>Hi</h2> there</div>'"],
             ["renderToString({type:'p',props:{title:'a \"b\" <c>',children:'1 < 2 & 3'}})", "'<p title=\"a &quot;b&quot; &lt;c&gt;\">1 &lt; 2 &amp; 3</p>'"],
             ["renderToString({type:'input',props:{disabled:true,hidden:false,value:0,onChange:()=>1}})", "'<input disabled value=\"0\">'"],
             ["renderToString({type:'label',props:{htmlFor:'n',children:[0,false,null]}})", "'<label for=\"n\">0</label>'"],
             ["renderToString([{type:'br',props:{}},{type:'span'}])", "'<br><span></span>'"],
             ["renderToString(null)", "''"],
         ]),
    _lab("031-learn-components-4", "Components: join conditional class names", "classNames", "...args",
         r"""
Implement classNames(...args) building a className string the way the popular helper does.
A non-empty string or a number other than 0 is added as it is. An array is processed recursively. A plain object
adds each key whose value is truthy, in key order. Everything else (false, null, undefined, true, '', 0) adds
nothing. A string may contain several space-separated names. The result lists each name once, in the order first
seen, separated by single spaces. A later object entry with a falsy value removes a name added earlier.
""", r"""
function classNames(...args) {
  const names = new Set();
  const add = (s) => String(s).split(/\s+/).filter(Boolean);
  const walk = (a) => {
    if (Array.isArray(a)) a.forEach(walk);
    else if (typeof a === 'string' || (typeof a === 'number' && a)) add(a).forEach((n) => names.add(n));
    else if (a && typeof a === 'object') {
      for (const key of Object.keys(a)) add(key).forEach((n) => (a[key] ? names.add(n) : names.delete(n)));
    }
  };
  args.forEach(walk);
  return [...names].join(' ');
}
""", [
             ["classNames('btn', {'btn-primary':true,'btn-disabled':0}, ['lg', null])", "'btn btn-primary lg'"],
             ["classNames('a b', 'b  c', 'a')", "'a b c'"],
             ["classNames('card active', {active:false})", "'card'"],
             ["classNames(0, false, undefined, true, '', 5)", "'5'"],
             ["classNames([['x',[{y:1,z:''}]]])", "'x y'"],
             ["classNames()", "''"],
         ]),
    _lab("041-learn-components-5", "Components: expand function components", "resolveTree", "node",
         r"""
Implement resolveTree(node) turning a tree that uses function components into one with only host elements.
An element is { type, props }. When type is a function, call type(props) and resolve its result (which may be
another component, a string, an array or null). When type is a string, return a new element with the same type and
a props copy whose children (if the key exists) are resolved. Arrays are resolved item by item and keep their
shape. Strings, numbers, null and booleans are returned unchanged. Missing props means {}.
Do not modify the input.
""", r"""
function resolveTree(node) {
  if (Array.isArray(node)) return node.map(resolveTree);
  if (!node || typeof node !== 'object') return node;
  const props = node.props || {};
  if (typeof node.type === 'function') return resolveTree(node.type(props));
  const next = { ...props };
  if ('children' in props) next.children = resolveTree(props.children);
  return { type: node.type, props: next };
}
""", [
             ["(()=>{const Hi=p=>({type:'b',props:{children:'Hi '+p.who}}); return resolveTree({type:'div',props:{children:[{type:Hi,props:{who:'Bo'}},'!']}})})()", "{type:'div',props:{children:[{type:'b',props:{children:'Hi Bo'}},'!']}}"],
             ["(()=>{const Inner=()=>'deep'; const Outer=()=>({type:Inner}); return resolveTree({type:Outer,props:{}})})()", "'deep'"],
             ["(()=>{const Box=p=>({type:'section',props:{children:p.children}}); const T=p=>({type:'h1',props:{children:p.t}}); return resolveTree({type:Box,props:{children:[{type:T,props:{t:'A'}}]}})})()", "{type:'section',props:{children:[{type:'h1',props:{children:'A'}}]}}"],
             ["resolveTree([{type:()=>null},0,false,{type:'i'}])", "[null,0,false,{type:'i',props:{}}]"],
             ["(()=>{const C=()=>['a','b']; const n={type:'ul',props:{id:'u',children:{type:C}}}; const r=resolveTree(n); return [r.props, typeof n.props.children.type]})()", "[{id:'u',children:['a','b']},'function']"],
         ]),
    _lab("051-learn-components-6", "Components: keyed list with an empty state", "UserList", "props",
         r"""
Implement UserList(props) returning the element tree of a user list component. props is { users, filter }.
users is an array of { id, name, active }. filter is optional; when given, keep users whose name contains it
(ignoring case and surrounding spaces in filter). Sort the kept users by name with localeCompare without changing
the input. Return { type: 'ul', props: { children: items } } where each item is
{ type: 'li', key: String(id), props: { className, children: name } } with className 'user' or 'user inactive'
(active false). When nobody is left return { type: 'p', props: { children: 'No users' } }, or
'No match for "FILTER"' (the trimmed filter) if a non-blank filter was given and there were users.
""", r"""
function UserList(props) {
  const query = (props.filter || '').trim();
  const kept = props.users.filter((u) => u.name.toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) => a.name.localeCompare(b.name));
  if (!kept.length) {
    const text = query && props.users.length ? 'No match for "' + query + '"' : 'No users';
    return { type: 'p', props: { children: text } };
  }
  return {
    type: 'ul',
    props: {
      children: kept.map((u) => ({
        type: 'li',
        key: String(u.id),
        props: { className: u.active === false ? 'user inactive' : 'user', children: u.name },
      })),
    },
  };
}
""", [
             ["UserList({users:[{id:2,name:'Zed',active:true},{id:1,name:'amy',active:false}]})", "{type:'ul',props:{children:[{type:'li',key:'1',props:{className:'user inactive',children:'amy'}},{type:'li',key:'2',props:{className:'user',children:'Zed'}}]}}"],
             ["UserList({users:[{id:1,name:'Ada',active:true},{id:2,name:'Bob',active:true}],filter:' aD '}).props.children.map(c=>c.key)", "['1']"],
             ["UserList({users:[]})", "{type:'p',props:{children:'No users'}}"],
             ["UserList({users:[{id:1,name:'Ada',active:true}],filter:'zz '}).props.children", "'No match for \"zz\"'"],
             ["UserList({users:[],filter:'zz'}).props.children", "'No users'"],
             ["(()=>{const u=[{id:1,name:'b',active:true},{id:2,name:'a',active:true}]; UserList({users:u,filter:'  '}); return u.map(x=>x.id)})()", "[1,2]"],
         ]),
    _lab("061-learn-components-7", "Components: merge props for a wrapper", "mergeProps", "base, extra",
         r"""
Implement mergeProps(base, extra) combining a component's own props with those passed in by its user.
Return a new object; do not modify either input. Keys in extra override base, except:
when extra[key] is undefined the base value stays;
className values are joined with a space (ignoring missing ones);
style objects are shallow merged with extra winning;
for keys matching 'on' followed by an upper-case letter where both values are functions, produce a function that
calls extra's handler first and then base's with the same arguments, skipping base's if the first argument is an
object with defaultPrevented true after extra's handler ran.
""", r"""
function mergeProps(base, extra) {
  const out = { ...base };
  for (const key of Object.keys(extra)) {
    const a = base[key], b = extra[key];
    if (b === undefined) continue;
    if (key === 'className') out[key] = [a, b].filter(Boolean).join(' ');
    else if (key === 'style') out[key] = { ...a, ...b };
    else if (/^on[A-Z]/.test(key) && typeof a === 'function' && typeof b === 'function') {
      out[key] = (...args) => {
        b(...args);
        if (!(args[0] && args[0].defaultPrevented)) a(...args);
      };
    } else out[key] = b;
  }
  return out;
}
""", [
             ["mergeProps({className:'btn',type:'button',style:{a:1,b:1}}, {className:'big',style:{b:2},type:undefined,id:'x'})", "{className:'btn big',type:'button',style:{a:1,b:2},id:'x'}"],
             ["(()=>{const log=[]; const m=mergeProps({onClick:e=>log.push('base '+e.n)}, {onClick:e=>log.push('user '+e.n)}); m.onClick({n:1}); return log})()", "['user 1','base 1']"],
             ["(()=>{const log=[]; const m=mergeProps({onClick:()=>log.push('base')}, {onClick:e=>{e.defaultPrevented=true; log.push('user')}}); m.onClick({defaultPrevented:false}); return log})()", "['user']"],
             ["(()=>{const f=()=>1, g=()=>2; return [mergeProps({onX:f},{}).onX===f, mergeProps({},{onX:g}).onX===g, mergeProps({once:f},{once:g}).once===g]})()", "[true,true,true]"],
             ["mergeProps({}, {className:'solo',title:null,n:0})", "{className:'solo',title:null,n:0}"],
             ["(()=>{const a={style:{x:1},className:'a'}; mergeProps(a,{style:{y:2},className:'b'}); return a})()", "{style:{x:1},className:'a'}"],
         ]),
    _lab("071-learn-components-8", "Components: normalize children with keys", "toChildArray", "children",
         r"""
Implement toChildArray(children) similar to React.Children.toArray.
Flatten nested arrays of any depth, dropping null, undefined and booleans. Strings and numbers stay as they are.
Every element (an object) is returned as a copy whose key shows its place: take its path of positions, counted in
the original arrays (dropped items still occupy a position), joined with ':'. A child with key null or undefined
gets '.PATH'; a child with its own key gets that path with the last position replaced by '$' + key.
A single non-array child is at position 0. Do not modify the input elements.
""", r"""
function toChildArray(children) {
  const out = [];
  const walk = (child, path) => {
    if (Array.isArray(child)) return child.forEach((c, i) => walk(c, [...path, i]));
    if (child === null || child === undefined || typeof child === 'boolean') return;
    if (typeof child !== 'object') { out.push(child); return; }
    const parts = path.slice();
    if (child.key !== null && child.key !== undefined) parts[parts.length - 1] = '$' + child.key;
    out.push({ ...child, key: '.' + parts.join(':') });
  };
  walk(children, Array.isArray(children) ? [] : [0]);
  return out;
}
""", [
             ["toChildArray(['a', null, {type:'b'}, [{type:'i',key:'x'}, false, 0]])", "['a',{type:'b',key:'.2'},{type:'i',key:'.3:$x'},0]"],
             ["toChildArray({type:'p'})", "[{type:'p',key:'.0'}]"],
             ["toChildArray([{type:'li',key:'7'},{type:'li',key:0}]).map(c=>c.key)", "['.$7','.$0']"],
             ["toChildArray([[[{type:'u'}]]])[0].key", "'.0:0:0'"],
             ["toChildArray([true, undefined, null])", "[]"],
             ["(()=>{const el={type:'a',key:'k'}; toChildArray([el]); return el.key})()", "'k'"],
         ]),
    _lab("081-learn-components-9", "Components: sort children into named slots", "pickSlots", "children, slots",
         r"""
Implement pickSlots(children, slots) for a compound component such as a Card with Header and Footer parts.
children is a node or an array (possibly nested); elements are { type, props }. slots maps a slot name to the
element type that fills it, for example { header: 'CardHeader' }.
Return an object with one entry per slot name plus rest. Each slot holds the first child whose type matches, or
null. Later children of the same type are ignored entirely. rest is a flat array, in order, of everything that
matches no slot (including strings and 0), leaving out null, undefined and booleans.
""", r"""
function pickSlots(children, slots) {
  const names = Object.keys(slots);
  const out = {};
  names.forEach((n) => { out[n] = null; });
  out.rest = [];
  for (const child of [children].flat(Infinity)) {
    if (child === null || child === undefined || typeof child === 'boolean') continue;
    const name = names.find((n) => child.type === slots[n]);
    if (name === undefined) out.rest.push(child);
    else if (out[name] === null) out[name] = child;
  }
  return out;
}
""", [
             ["pickSlots([{type:'Footer',props:{id:1}},'body',{type:'Header',props:{}}], {header:'Header',footer:'Footer'})", "{header:{type:'Header',props:{}},footer:{type:'Footer',props:{id:1}},rest:['body']}"],
             ["pickSlots(null, {header:'Header'})", "{header:null,rest:[]}"],
             ["pickSlots([{type:'H',props:{n:1}},{type:'H',props:{n:2}}], {h:'H'})", "{h:{type:'H',props:{n:1}},rest:[]}"],
             ["pickSlots([[0,false,[{type:'p',props:{}}]],''], {h:'H'}).rest", "[0,{type:'p',props:{}},'']"],
             ["(()=>{const Title=()=>null, Other=()=>null; const r=pickSlots([{type:Other},{type:Title}], {title:Title}); return [r.title.type===Title, r.rest.length]})()", "[true,1]"],
             ["pickSlots('only text', {h:'H'})", "{h:null,rest:['only text']}"],
         ]),
    _lab("091-learn-components-10", "Components: model a pagination control", "paginationItems", "current, total, siblings",
         r"""
Implement paginationItems(current, total, siblings) returning what a Pagination component should show.
Return an array of page numbers and the string '...'. Always show page 1, page total, and the pages from
current - siblings to current + siblings that exist (current is first clamped to 1..total). siblings defaults to 1.
Between two shown numbers: if exactly one page is missing show that page instead of an ellipsis; if more are
missing show one '...'. With total below 1 return [].
""", r"""
function paginationItems(current, total, siblings = 1) {
  if (total < 1) return [];
  const page = Math.min(total, Math.max(1, current));
  const shown = [];
  for (let p = 1; p <= total; p++) {
    if (p === 1 || p === total || Math.abs(p - page) <= siblings) shown.push(p);
  }
  const out = [];
  shown.forEach((p, i) => {
    const gap = i ? p - shown[i - 1] : 1;
    if (gap === 2) out.push(p - 1);
    else if (gap > 2) out.push('...');
    out.push(p);
  });
  return out;
}
""", [
             ["paginationItems(10, 20)", "[1,'...',9,10,11,'...',20]"],
             ["paginationItems(4, 20)", "[1,2,3,4,5,'...',20]"],
             ["paginationItems(1, 10, 2)", "[1,2,3,'...',10]"],
             ["paginationItems(99, 6)", "[1,'...',5,6]"],
             ["paginationItems(5, 9, 0)", "[1,'...',5,'...',9]"],
             ["[paginationItems(1,1), paginationItems(1,0), paginationItems(2,3)]", "[[1],[],[1,2,3]]"],
         ]),
]

LABS = (_TESTING + _ROUTER + _EFFECTS + _STATE + _FORMS + _A11Y + _CONTEXT + _ERRORS + _PERF + _COMPONENTS)


# ---------------------------------------------------------------- Repair labs: the starter runs but is wrong
import json
def _fix(slug, title, task, starter, ref, cases):
    """A lab whose starter is working-looking code with real defects. Expected values are Python values."""
    fn = starter.strip().split("function ", 1)[1].split("(")[0]
    return {"slug": slug, "title": title, "fn": fn, "task": task.strip(), "starter": starter.strip("\n"),
            "ref": ref.strip("\n") + "\n", "cases": [[c, json.dumps(v)] for c, v in cases]}


_R = "react-lab-"
# A promise-like object that settles synchronously, for cases about asynchronous code.
_DEFER = ("const defer=()=>{let ok,no,state; const cbs=[]; const run=([a,b])=>{const f=state[0]?a:b; if(f) f(state[1])}; "
          "const settle=(s,v)=>{if(state) return; state=[s,v]; cbs.splice(0).forEach(run)}; "
          "const p={then(a,b){const c=[a,b]; if(state) run(c); else cbs.push(c); return p}}; "
          "return {promise:p, resolve:v=>settle(true,v), reject:e=>settle(false,e)}}; ")

_REPAIRS = [
    _fix("react-accessibility", "Accessibility: label icon-only buttons",
         r"""
Fix iconButtonProps(button) so icon-only buttons are announced properly by screen readers.
button is { icon, label, pressed, disabled }. Return the props object for the <button>:
type 'button' always; 'aria-label' set to the trimmed label; 'aria-pressed' set to the boolean pressed only when pressed is a
boolean (it is a toggle); disabled: true only when disabled is truthy. Include no other keys.
Throw new Error('label required') when label is missing or blank: an icon name is never an acceptable label.
""", r"""
function iconButtonProps(button) {
  return { 'aria-label': button.icon, 'aria-pressed': button.pressed };
}
""", r"""
function iconButtonProps(button) {
  const label = String(button.label || '').trim();
  if (!label) throw new Error('label required');
  const props = { type: 'button', 'aria-label': label };
  if (typeof button.pressed === 'boolean') props['aria-pressed'] = button.pressed;
  if (button.disabled) props.disabled = true;
  return props;
}
""", [
             ("iconButtonProps({icon:'x', label:' Close dialog '})", {"type": "button", "aria-label": "Close dialog"}),
             ("iconButtonProps({icon:'star', label:'Favorite', pressed:false})", {"type": "button", "aria-label": "Favorite", "aria-pressed": False}),
             ("iconButtonProps({icon:'b', label:'Bold', pressed:true, disabled:1})", {"type": "button", "aria-label": "Bold", "aria-pressed": True, "disabled": True}),
             ("(()=>{try{iconButtonProps({icon:'trash'}); return 'accepted'}catch(e){return e.message}})()", "label required"),
             ("(()=>{try{iconButtonProps({icon:'trash', label:'   '}); return 'accepted'}catch(e){return e.message}})()", "label required"),
         ]),
    _fix("react-context-stale", "Context: stop consumers reading a stale value",
         r"""
Fix createValueMemo() which models the useMemo around a Provider value: const value = useMemo(factory, deps).
It returns memo(factory, deps). The first call runs factory. Later calls return the cached value only when deps has the same
length and every item is the same by Object.is as last time; otherwise run factory again and remember the new deps.
The value must be rebuilt when any dependency changes (not only the first), and the caller may reuse and mutate the deps array.
""", r"""
function createValueMemo() {
  let cached, last;
  return function memo(factory, deps) {
    if (!last || last[0] !== deps[0]) cached = factory();
    last = deps;
    return cached;
  };
}
""", r"""
function createValueMemo() {
  let cached, last;
  return function memo(factory, deps) {
    if (!last || last.length !== deps.length || deps.some((d, i) => !Object.is(d, last[i]))) cached = factory();
    last = deps.slice();
    return cached;
  };
}
""", [
             ("(()=>{const memo=createValueMemo(); const a=memo(()=>({theme:'light'}), ['user','light']); const b=memo(()=>({theme:'dark'}), ['user','dark']); return [a.theme, b.theme]})()", ["light", "dark"]),
             ("(()=>{const memo=createValueMemo(); const a=memo(()=>({}), [1,2]); return a===memo(()=>({}), [1,2])})()", True),
             ("(()=>{const memo=createValueMemo(); const d=[1]; memo(()=>'a', d); d[0]=2; return memo(()=>'b', d)})()", "b"),
             ("(()=>{const memo=createValueMemo(); memo(()=>1, [NaN]); return memo(()=>2, [NaN])})()", 1),
             ("(()=>{const memo=createValueMemo(); memo(()=>1, [0]); return [memo(()=>2, [-0]), memo(()=>3, [-0, 1]), memo(()=>4, [-0])]})()", [2, 3, 4]),
             ("(()=>{const memo=createValueMemo(); let n=0; memo(()=>++n, []); memo(()=>++n, []); return n})()", 1),
         ]),
    _fix("react-effect-loop", "Effects: stop a state-syncing effect loop",
         r"""
Fix syncSelection(state, items) which an effect calls on every change of items: setState(s => syncSelection(s, items)).
state is { selected: [ids] } and possibly other keys; items is an array of { id }. The result keeps only selected ids that still
exist in items, in their current order, and keeps the other keys. When nothing has to be removed you must return the very same
state object, so React bails out instead of rendering and running the effect again for ever. Do not modify the old state.
""", r"""
function syncSelection(state, items) {
  return { ...state, selected: state.selected.filter((id) => items.some((item) => item.id === id)) };
}
""", r"""
function syncSelection(state, items) {
  const ids = new Set(items.map((item) => item.id));
  const selected = state.selected.filter((id) => ids.has(id));
  return selected.length === state.selected.length ? state : { ...state, selected };
}
""", [
             ("(()=>{const s={selected:[1,2]}; return syncSelection(s,[{id:2},{id:1}])===s})()", True),
             ("syncSelection({selected:[3,1,2], page:4}, [{id:1},{id:3}])", {"selected": [3, 1], "page": 4}),
             ("(()=>{const s={selected:[1,9]}; const out=syncSelection(s,[{id:1}]); return [out===s, s.selected, out.selected]})()", [False, [1, 9], [1]]),
             ("(()=>{const s={selected:[]}; return syncSelection(s, [])===s})()", True),
             ("(()=>{let s={selected:['a','gone']}, renders=0; for(;renders<20;renders++){const n=syncSelection(s,[{id:'a'}]); if(n===s) break; s=n} return renders})()", 1),
         ]),
    _fix("react-error-boundary", "Error boundaries: know which errors are caught",
         r"""
Fix findCatchingBoundary(path, source) which explains where a crash ends up.
path lists the components from the root down to the one that failed: { name, boundary } (boundary true for error boundaries).
source says where the error was thrown: 'render', 'lifecycle', 'effect', 'event', 'async' or 'server'.
Boundaries catch only render, lifecycle and effect errors. The error is handled by the nearest boundary strictly above the
failing component (a boundary never catches its own error). Return that name, or null when nothing catches it.
""", r"""
function findCatchingBoundary(path, source) {
  const found = path.find((c) => c.boundary);
  return found ? found.name : null;
}
""", r"""
function findCatchingBoundary(path, source) {
  if (!['render', 'lifecycle', 'effect'].includes(source)) return null;
  for (let i = path.length - 2; i >= 0; i--) if (path[i].boundary) return path[i].name;
  return null;
}
""", [
             ("findCatchingBoundary([{name:'App',boundary:true},{name:'Page',boundary:true},{name:'Chart'}], 'render')", "Page"),
             ("findCatchingBoundary([{name:'App',boundary:true},{name:'Widget',boundary:true}], 'effect')", "App"),
             ("['event','async','server'].map(s=>findCatchingBoundary([{name:'App',boundary:true},{name:'Btn'}], s))", [None, None, None]),
             ("findCatchingBoundary([{name:'Root',boundary:true}], 'render')", None),
             ("findCatchingBoundary([{name:'App'},{name:'List'}], 'lifecycle')", None),
         ]),
    _fix("react-fetch-abort", "Effects: abort requests on change and unmount",
         r"""
Fix createRequestScope() which gives each effect an AbortSignal for its fetch.
It returns { start(key), unmount() }. start(key) returns a new signal and aborts the previous signal of the same key (other keys
are not affected). unmount() aborts every signal still current. A start() after unmount() returns an already aborted signal.
""", r"""
function createRequestScope() {
  const controller = new AbortController();
  return {
    start(key) { return controller.signal; },
    unmount() {},
  };
}
""", r"""
function createRequestScope() {
  const live = new Map();
  let gone = false;
  return {
    start(key) {
      if (live.has(key)) live.get(key).abort();
      const controller = new AbortController();
      if (gone) controller.abort();
      else live.set(key, controller);
      return controller.signal;
    },
    unmount() {
      gone = true;
      live.forEach((c) => c.abort());
      live.clear();
    },
  };
}
""", [
             ("(()=>{const s=createRequestScope(); const a=s.start('user'); const b=s.start('user'); return [a.aborted, b.aborted]})()", [True, False]),
             ("(()=>{const s=createRequestScope(); const a=s.start('user'); s.start('posts'); return a.aborted})()", False),
             ("(()=>{const s=createRequestScope(); const a=s.start('a'), b=s.start('b'); s.unmount(); return [a.aborted, b.aborted]})()", [True, True]),
             ("(()=>{const s=createRequestScope(); s.unmount(); return s.start('a').aborted})()", True),
             ("(()=>{const s=createRequestScope(); let n=0; s.start('a').addEventListener('abort',()=>n++); s.start('a'); s.start('a'); s.unmount(); return n})()", 1),
         ]),
    _fix("react-form-controlled", "Forms: keep inputs controlled from the first render",
         r"""
Fix controlledProps(fields, values) so React never warns about an input switching from uncontrolled to controlled.
fields is an array of { name, type } and values an object that may be partly filled (for example before data has loaded).
Return an object name -> props. type 'checkbox' gives { checked: boolean } (true only when the value is true).
'select-multiple' gives { value: array } (a copy of the array value, else []). Every other type gives { value: string }: '' for
undefined or null, otherwise String(value), so 0 stays '0'.
""", r"""
function controlledProps(fields, values) {
  const out = {};
  for (const f of fields) out[f.name] = { value: values[f.name] || undefined };
  return out;
}
""", r"""
function controlledProps(fields, values) {
  const out = {};
  for (const { name, type } of fields) {
    const v = values[name];
    if (type === 'checkbox') out[name] = { checked: v === true };
    else if (type === 'select-multiple') out[name] = { value: Array.isArray(v) ? v.slice() : [] };
    else out[name] = { value: v === undefined || v === null ? '' : String(v) };
  }
  return out;
}
""", [
             ("controlledProps([{name:'email',type:'email'},{name:'news',type:'checkbox'},{name:'tags',type:'select-multiple'}], {})", {"email": {"value": ""}, "news": {"checked": False}, "tags": {"value": []}}),
             ("controlledProps([{name:'qty',type:'number'}], {qty:0})", {"qty": {"value": "0"}}),
             ("controlledProps([{name:'n',type:'text'}], {n:null})", {"n": {"value": ""}}),
             ("controlledProps([{name:'ok',type:'checkbox'},{name:'s',type:'checkbox'}], {ok:true, s:'false'})", {"ok": {"checked": True}, "s": {"checked": False}}),
             ("(()=>{const v={t:['a']}; const out=controlledProps([{name:'t',type:'select-multiple'}], v); return [out.t.value, out.t.value===v.t]})()", [["a"], False]),
         ]),
    _fix("react-key-warning", "Components: diagnose list key problems",
         r"""
Fix keyWarnings(elements) which reproduces the development warnings for a rendered list.
elements is an array of { type, key } (key may be missing). Return an array of strings in element order:
'missing:<index>' when key is undefined or null, and 'duplicate:<key>' once for each key that appears more than once, reported
at its second appearance. Keys are compared as strings (1 and '1' are the same key). 0 and '' are real keys.
""", r"""
function keyWarnings(elements) {
  return elements.filter((e) => !e.key).map((e, i) => 'missing:' + i);
}
""", r"""
function keyWarnings(elements) {
  const seen = new Map();
  const out = [];
  elements.forEach((element, index) => {
    if (element.key === undefined || element.key === null) return out.push('missing:' + index);
    const key = String(element.key);
    const count = (seen.get(key) || 0) + 1;
    seen.set(key, count);
    if (count === 2) out.push('duplicate:' + key);
  });
  return out;
}
""", [
             ("keyWarnings([{type:'li',key:'a'},{type:'li'},{type:'li',key:'a'}])", ["missing:1", "duplicate:a"]),
             ("keyWarnings([{type:'li',key:0},{type:'li',key:''}])", []),
             ("keyWarnings([{key:1},{key:'1'},{key:1}])", ["duplicate:1"]),
             ("keyWarnings([{key:null},{key:undefined}])", ["missing:0", "missing:1"]),
             ("keyWarnings([{key:'constructor'},{key:'toString'}])", []),
         ]),
    _fix("react-lazy-suspense", "Components: lazy load a component once",
         r"""
Fix createLazy(load) which models React.lazy with Suspense.
load() returns a thenable resolving to { default: Component }. createLazy returns { preload(), read() }.
load must be called at most once, on the first preload() or read(). preload returns nothing. read(): while loading, throw the
load() thenable itself (Suspense waits on it); once resolved, return the default export; if it failed, throw the error every time.
""", r"""
function createLazy(load) {
  let component = null;
  return {
    preload() { load(); },
    read() {
      load().then((mod) => { component = mod.default; });
      return component;
    },
  };
}
""", r"""
function createLazy(load) {
  let promise = null, status = 'pending', result;
  const start = () => {
    if (promise) return;
    promise = load();
    promise.then((mod) => { status = 'done'; result = mod.default; }, (err) => { status = 'failed'; result = err; });
  };
  return {
    preload() { start(); },
    read() {
      start();
      if (status === 'done') return result;
      if (status === 'failed') throw result;
      throw promise;
    },
  };
}
""", [
             ("(()=>{" + _DEFER + "const d=defer(); let n=0; const l=createLazy(()=>{n++; return d.promise}); let thrown; try{l.read()}catch(e){thrown=e} try{l.read()}catch(e){} d.resolve({default:'Chart'}); return [thrown===d.promise, l.read(), n]})()", [True, "Chart", 1]),
             ("(()=>{" + _DEFER + "const d=defer(); let n=0; const l=createLazy(()=>{n++; return d.promise}); l.preload(); l.preload(); d.resolve({default:'X'}); return [l.read(), n]})()", ["X", 1]),
             ("(()=>{" + _DEFER + "const d=defer(); const l=createLazy(()=>d.promise); l.preload(); d.reject('chunk failed'); const out=[]; for(let i=0;i<2;i++){try{l.read()}catch(e){out.push(e)}} return out})()", ["chunk failed", "chunk failed"]),
             ("(()=>{let n=0; createLazy(()=>{n++; return {then(){}}}); return n})()", 0),
             ("(()=>{const l=createLazy(()=>({then(ok){ok({default:'Now'})}})); return l.read()})()", "Now"),
         ]),
    _fix("react-memo-rerender", "Performance: make memo skip equal props",
         r"""
Fix memo(component, areEqual) which models React.memo.
It returns a function of props. It calls component(props) on the first call and returns the cached output while props are equal
to the props of the last render. With no areEqual, props are equal when both have the same own keys and every value is the same
by Object.is (a shallow comparison, not identity of the props object). areEqual(previousProps, nextProps) returning true means
skip. When a render is skipped keep comparing against the props that were last rendered.
""", r"""
function memo(component, areEqual) {
  let props, output;
  return function (next) {
    if (props !== next) output = component(next);
    props = next;
    return output;
  };
}
""", r"""
function memo(component, areEqual) {
  const shallow = (a, b) => {
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length
      && keys.every((k) => Object.prototype.hasOwnProperty.call(b, k) && Object.is(a[k], b[k]));
  };
  let props, output;
  return function (next) {
    if (props === undefined || !(areEqual || shallow)(props, next)) {
      props = next;
      output = component(next);
    }
    return output;
  };
}
""", [
             ("(()=>{let n=0; const C=memo(p=>{n++; return p.name}); return [C({name:'a'}), C({name:'a'}), C({name:'b'}), n]})()", ["a", "a", "b", 2]),
             ("(()=>{let n=0; const C=memo(()=>++n); C({list:[1]}); C({list:[1]}); return n})()", 2),
             ("(()=>{let n=0; const C=memo(()=>++n); C({a:undefined}); C({b:undefined}); C({b:undefined, c:1}); return n})()", 3),
             ("(()=>{let n=0; const C=memo(()=>++n, (a,b)=>Math.abs(a.x-b.x)<10); return [C({x:0}), C({x:6}), C({x:12})]})()", [1, 1, 2]),
             ("(()=>{let n=0; const C=memo(()=>++n, ()=>false); const p={}; C(p); C(p); return n})()", 2),
         ]),
    _fix("react-router-guard", "Router: render the right screen while auth loads",
         r"""
Fix authScreen(auth, location) used by the wrapper around private pages.
auth is { status: 'loading' | 'authenticated' | 'anonymous' }. location is { pathname, search, hash } (search and hash may be '').
While loading return { render: 'spinner' } (redirecting now would log out a user who is signed in). When authenticated return
{ render: 'page' }. When anonymous return { render: 'redirect', to: '/login', state: { from } , replace: true } where from is
pathname + search + hash, except that from is '/' when pathname is '/login'. Treat any other status as anonymous.
""", r"""
function authScreen(auth, location) {
  if (auth.status === 'authenticated') return { render: 'page' };
  return { render: 'redirect', to: '/login', state: { from: location.pathname }, replace: false };
}
""", r"""
function authScreen(auth, location) {
  if (auth.status === 'loading') return { render: 'spinner' };
  if (auth.status === 'authenticated') return { render: 'page' };
  const from = location.pathname === '/login' ? '/' : location.pathname + location.search + location.hash;
  return { render: 'redirect', to: '/login', state: { from }, replace: true };
}
""", [
             ("authScreen({status:'loading'}, {pathname:'/billing', search:'', hash:''})", {"render": "spinner"}),
             ("authScreen({status:'anonymous'}, {pathname:'/reports', search:'?q=1', hash:'#top'})", {"render": "redirect", "to": "/login", "state": {"from": "/reports?q=1#top"}, "replace": True}),
             ("authScreen({status:'authenticated'}, {pathname:'/x', search:'', hash:''})", {"render": "page"}),
             ("authScreen({status:'anonymous'}, {pathname:'/login', search:'?x', hash:''}).state.from", "/"),
             ("authScreen({status:'expired'}, {pathname:'/a', search:'', hash:''}).render", "redirect"),
         ]),

    _fix(_R + "16", "Connectivity: an online status store",
         r"""
Fix createOnlineStore(target) for useSyncExternalStore.
target has addEventListener(type, fn), removeEventListener(type, fn) and navigator.onLine. Return { subscribe(listener),
getSnapshot() }. getSnapshot returns the current target.navigator.onLine. subscribe calls listener on every 'online' and 'offline'
event and returns an unsubscribe function that removes exactly the handlers it added.
""", r"""
function createOnlineStore(target) {
  const online = target.navigator.onLine;
  return {
    subscribe(listener) {
      target.addEventListener('online', listener);
      return () => {};
    },
    getSnapshot() { return online; },
  };
}
""", r"""
function createOnlineStore(target) {
  return {
    subscribe(listener) {
      const handler = () => listener();
      target.addEventListener('online', handler);
      target.addEventListener('offline', handler);
      return () => {
        target.removeEventListener('online', handler);
        target.removeEventListener('offline', handler);
      };
    },
    getSnapshot() { return target.navigator.onLine; },
  };
}
""", [
             ("(()=>{const t={navigator:{onLine:true}, addEventListener(){}, removeEventListener(){}}; const s=createOnlineStore(t); const a=s.getSnapshot(); t.navigator.onLine=false; return [a, s.getSnapshot()]})()", [True, False]),
             ("(()=>{const h={}; const t={navigator:{onLine:true}, addEventListener:(e,f)=>(h[e]=h[e]||new Set()).add(f), removeEventListener:(e,f)=>h[e]&&h[e].delete(f)}; let n=0; createOnlineStore(t).subscribe(()=>n++); ['online','offline'].forEach(e=>(h[e]||[]).forEach(f=>f())); return n})()", 2),
             ("(()=>{const h={}; const t={navigator:{onLine:true}, addEventListener:(e,f)=>(h[e]=h[e]||new Set()).add(f), removeEventListener:(e,f)=>h[e]&&h[e].delete(f)}; const off=createOnlineStore(t).subscribe(()=>{}); off(); return Object.values(h).map(s=>s.size)})()", [0, 0]),
             ("(()=>{const h={}; const t={navigator:{onLine:true}, addEventListener:(e,f)=>(h[e]=h[e]||new Set()).add(f), removeEventListener:(e,f)=>h[e]&&h[e].delete(f)}; const s=createOnlineStore(t); let a=0,b=0; const off=s.subscribe(()=>a++); s.subscribe(()=>b++); off(); (h.offline||[]).forEach(f=>f()); return [a,b]})()", [0, 1]),
             ("createOnlineStore({navigator:{onLine:false}}).getSnapshot()", False),
         ]),
    _fix(_R + "17", "Permissions: filter a navigation menu",
         r"""
Fix visibleMenu(items, permissions) for a sidebar that must not show links the user cannot open.
items is an array of { label, permission, children } (permission and children optional). An item is visible when it has no
permission or permissions includes it. A hidden item hides its whole subtree. An item that had children but has none visible is
hidden too. Return new objects with the same keys (children filtered the same way) and do not modify the input.
""", r"""
function visibleMenu(items, permissions) {
  return items.filter((item) => permissions.includes(item.permission));
}
""", r"""
function visibleMenu(items, permissions) {
  const out = [];
  for (const item of items) {
    if (item.permission && !permissions.includes(item.permission)) continue;
    if (!item.children) { out.push({ ...item }); continue; }
    const children = visibleMenu(item.children, permissions);
    if (children.length) out.push({ ...item, children });
  }
  return out;
}
""", [
             ("visibleMenu([{label:'Home'},{label:'Admin',children:[{label:'Users',permission:'users'},{label:'Keys',permission:'keys'}]}], ['keys'])", [{"label": "Home"}, {"label": "Admin", "children": [{"label": "Keys", "permission": "keys"}]}]),
             ("visibleMenu([{label:'Admin',children:[{label:'Users',permission:'users'}]}], [])", []),
             ("visibleMenu([{label:'Ops',permission:'ops',children:[{label:'Logs'}]}], [])", []),
             ("visibleMenu([{label:'A',children:[{label:'B',children:[{label:'C',permission:'c'}]}]}], ['x'])", []),
             ("(()=>{const m=[{label:'A',children:[{label:'B',permission:'b'},{label:'C'}]}]; visibleMenu(m,[]); return m[0].children.length})()", 2),
         ]),
    _fix(_R + "18", "Performance: a stable callback identity",
         r"""
Fix createStableCallback() which gives memoized children one function that always runs the latest handler.
It returns render(handler). Every call must return the very same wrapper function. Calling the wrapper calls the handler passed to
the most recent render with all the arguments and returns its result. When the latest handler is undefined or null the wrapper
returns undefined without failing.
""", r"""
function createStableCallback() {
  return function render(handler) {
    return (value) => handler(value);
  };
}
""", r"""
function createStableCallback() {
  let latest;
  const stable = (...args) => (latest ? latest(...args) : undefined);
  return function render(handler) {
    latest = handler;
    return stable;
  };
}
""", [
             ("(()=>{const render=createStableCallback(); const a=render(()=>1); const b=render(()=>2); return [a===b, a()]})()", [True, 2]),
             ("createStableCallback()((a,b,c)=>a+b+c)(1,2,3)", 6),
             ("(()=>{const render=createStableCallback(); const f=render(()=>1); render(null); return String(f())})()", "undefined"),
             ("(()=>{const r1=createStableCallback(), r2=createStableCallback(); const f=r1(()=>'one'); r2(()=>'two'); return f()})()", "one"),
             ("(()=>{const render=createStableCallback(); let seen=[]; const f=render(x=>seen.push('old'+x)); render(x=>seen.push('new'+x)); f(1); return seen})()", ["new1"]),
         ]),
    _fix(_R + "19", "Logging: wrap a reducer with change logging",
         r"""
Fix withLogging(reducer, log) used to debug state changes.
It returns a reducer with the same result as reducer(state, action). When the returned state is a different object from the input,
call log({ type: action.type, changed }) with the sorted top level keys whose values differ by Object.is, including added and
removed keys. When the same object is returned, log nothing. The wrapper must not call reducer twice or modify anything.
""", r"""
function withLogging(reducer, log) {
  return function (state, action) {
    log({ type: action.type, changed: Object.keys(state) });
    return reducer(state, action);
  };
}
""", r"""
function withLogging(reducer, log) {
  return function (state, action) {
    const next = reducer(state, action);
    if (next !== state) {
      const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
      const changed = [...new Set([...Object.keys(state), ...Object.keys(next)])]
        .filter((k) => !has(state, k) || !has(next, k) || !Object.is(state[k], next[k]))
        .sort();
      log({ type: action.type, changed });
    }
    return next;
  };
}
""", [
             ("(()=>{const out=[]; const r=withLogging((s,a)=>({...s, count:s.count+1}), e=>out.push(e)); return [r({count:1, name:'x'}, {type:'inc'}), out]})()", [{"count": 2, "name": "x"}, [{"type": "inc", "changed": ["count"]}]]),
             ("(()=>{const out=[]; withLogging(s=>s, e=>out.push(e))({a:1},{type:'noop'}); return out})()", []),
             ("(()=>{const out=[]; withLogging(()=>({z:1,b:2}), e=>out.push(e))({a:1,z:1},{type:'swap'}); return out[0].changed})()", ["a", "b"]),
             ("(()=>{const out=[]; withLogging(s=>({...s}), e=>out.push(e))({a:NaN},{type:'copy'}); return out[0].changed})()", []),
             ("(()=>{let n=0; withLogging(s=>{n++; return {}}, ()=>{})({},{type:'t'}); return n})()", 1),
         ]),
    _fix(_R + "20", "Backups: autosave and restore form drafts",
         r"""
Fix createDraftStore(storage, version, maxAgeMs, now) so a reload does not lose a half-written form.
storage has getItem, setItem, removeItem. It returns { save(id, values), restore(id), discard(id) }, using key 'draft:' + id.
save stores JSON { version, at: now(), values }. restore returns values, or null when there is no draft, the text is not valid
JSON, the version differs, or it is older than maxAgeMs; in those last three cases remove the stored item.
""", r"""
function createDraftStore(storage, version, maxAgeMs, now) {
  return {
    save(id, values) { storage.setItem(id, JSON.stringify(values)); },
    restore(id) { return JSON.parse(storage.getItem(id)); },
    discard(id) {},
  };
}
""", r"""
function createDraftStore(storage, version, maxAgeMs, now) {
  const key = (id) => 'draft:' + id;
  return {
    save(id, values) { storage.setItem(key(id), JSON.stringify({ version, at: now(), values })); },
    restore(id) {
      const raw = storage.getItem(key(id));
      if (raw === null || raw === undefined) return null;
      try {
        const draft = JSON.parse(raw);
        if (draft.version === version && now() - draft.at <= maxAgeMs) return draft.values;
      } catch (e) { /* corrupt draft */ }
      storage.removeItem(key(id));
      return null;
    },
    discard(id) { storage.removeItem(key(id)); },
  };
}
""", [
             ("(()=>{const m=new Map(), st={getItem:k=>m.has(k)?m.get(k):null, setItem:(k,v)=>m.set(k,v), removeItem:k=>m.delete(k)}; const d=createDraftStore(st,2,100,()=>50); d.save('post',{title:'Hi'}); return [d.restore('post'), [...m.keys()]]})()", [{"title": "Hi"}, ["draft:post"]]),
             ("(()=>{let t=0; const m=new Map(), st={getItem:k=>m.has(k)?m.get(k):null, setItem:(k,v)=>m.set(k,v), removeItem:k=>m.delete(k)}; const d=createDraftStore(st,1,100,()=>t); d.save('a',{n:1}); t=101; return [d.restore('a'), m.size]})()", [None, 0]),
             ("(()=>{const m=new Map(), st={getItem:k=>m.has(k)?m.get(k):null, setItem:(k,v)=>m.set(k,v), removeItem:k=>m.delete(k)}; createDraftStore(st,1,100,()=>0).save('a',{n:1}); return [createDraftStore(st,2,100,()=>0).restore('a'), m.size]})()", [None, 0]),
             ("(()=>{const m=new Map([['draft:a','{oops']]), st={getItem:k=>m.has(k)?m.get(k):null, removeItem:k=>m.delete(k)}; return [createDraftStore(st,1,100,()=>0).restore('a'), m.size]})()", [None, 0]),
             ("(()=>{const m=new Map(), st={getItem:k=>m.has(k)?m.get(k):null, setItem:(k,v)=>m.set(k,v), removeItem:k=>m.delete(k)}; const d=createDraftStore(st,1,100,()=>0); d.save('a',1); d.discard('a'); return [d.restore('a'), d.restore('zz')]})()", [None, None]),
         ]),
    _fix(_R + "21", "Clustering: group nearby map markers",
         r"""
Fix clusterMarkers(markers, cellSize) for a map component that would otherwise render thousands of pins.
markers is an array of { id, x, y }. Markers belong to the same grid cell when Math.floor(x / cellSize) and
Math.floor(y / cellSize) both match. Return one entry per non-empty cell, in the order its first marker appears:
{ key: 'cx:cy', count, x, y, ids } where x and y are the average position of its markers and ids keeps input order.
""", r"""
function clusterMarkers(markers, cellSize) {
  const cells = {};
  for (const m of markers) {
    const key = Math.round(m.x / cellSize) + ':' + Math.round(m.y / cellSize);
    cells[key] = cells[key] || { key, count: 0, x: m.x, y: m.y, ids: [] };
    cells[key].count++;
  }
  return Object.values(cells);
}
""", r"""
function clusterMarkers(markers, cellSize) {
  const cells = new Map();
  for (const m of markers) {
    const key = Math.floor(m.x / cellSize) + ':' + Math.floor(m.y / cellSize);
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push(m);
  }
  return [...cells].map(([key, list]) => ({
    key,
    count: list.length,
    x: list.reduce((s, m) => s + m.x, 0) / list.length,
    y: list.reduce((s, m) => s + m.y, 0) / list.length,
    ids: list.map((m) => m.id),
  }));
}
""", [
             ("clusterMarkers([{id:'a',x:1,y:1},{id:'b',x:9,y:3},{id:'c',x:11,y:1}], 10)", [{"key": "0:0", "count": 2, "x": 5, "y": 2, "ids": ["a", "b"]}, {"key": "1:0", "count": 1, "x": 11, "y": 1, "ids": ["c"]}]),
             ("clusterMarkers([{id:1,x:-1,y:0},{id:2,x:1,y:0}], 10).map(c=>c.key)", ["-1:0", "0:0"]),
             ("clusterMarkers([{id:1,x:25,y:25},{id:2,x:5,y:5},{id:3,x:21,y:29}], 10).map(c=>c.ids)", [[1, 3], [2]]),
             ("clusterMarkers([], 5)", []),
             ("clusterMarkers([{id:1,x:4,y:4}], 1)", [{"key": "4:4", "count": 1, "x": 4, "y": 4, "ids": [1]}]),
         ]),
    _fix(_R + "22", "Networking: merge infinite scroll pages",
         r"""
Fix mergePage(state, page) for an infinite list.
state is { items, cursor, done }. page is { requestedCursor, items, nextCursor }. A page whose requestedCursor differs from
state.cursor is stale or duplicated: return the same state object. Otherwise append the new items, replacing (in place) any item
whose id is already present, set cursor to nextCursor and done to true when nextCursor is null. Do not modify the old state.
""", r"""
function mergePage(state, page) {
  state.items.push(...page.items);
  return { items: state.items, cursor: page.nextCursor, done: false };
}
""", r"""
function mergePage(state, page) {
  if (page.requestedCursor !== state.cursor) return state;
  const items = state.items.slice();
  const at = new Map(items.map((item, i) => [item.id, i]));
  for (const item of page.items) {
    if (at.has(item.id)) items[at.get(item.id)] = item;
    else { at.set(item.id, items.length); items.push(item); }
  }
  return { items, cursor: page.nextCursor, done: page.nextCursor === null };
}
""", [
             ("mergePage({items:[{id:1,v:'a'},{id:2,v:'b'}],cursor:'p2',done:false}, {requestedCursor:'p2',items:[{id:2,v:'B'},{id:3,v:'c'}],nextCursor:'p3'})", {"items": [{"id": 1, "v": "a"}, {"id": 2, "v": "B"}, {"id": 3, "v": "c"}], "cursor": "p3", "done": False}),
             ("(()=>{const s={items:[],cursor:'p3',done:false}; return mergePage(s,{requestedCursor:'p2',items:[{id:9}],nextCursor:'p3'})===s})()", True),
             ("mergePage({items:[],cursor:null,done:false}, {requestedCursor:null,items:[{id:1}],nextCursor:null})", {"items": [{"id": 1}], "cursor": None, "done": True}),
             ("(()=>{const s={items:[{id:1}],cursor:'a',done:false}; mergePage(s,{requestedCursor:'a',items:[{id:2}],nextCursor:'b'}); return [s.items.length, s.cursor]})()", [1, "a"]),
             ("mergePage({items:[],cursor:0,done:false}, {requestedCursor:0,items:[{id:5,n:1},{id:5,n:2}],nextCursor:1}).items", [{"id": 5, "n": 2}]),
         ]),
    _fix(_R + "23", "Storage: state persisted to localStorage",
         r"""
Fix createStoredState(storage, key, initial) behind a useLocalStorage hook.
storage has getItem and setItem, and either may throw (private mode, quota). It returns { get(), set(update) }.
The first value is the parsed stored JSON, or initial when nothing is stored, it cannot be read or parsed. set accepts a value or
a function of the current value, keeps the new value in memory even when writing fails, stores it as JSON and returns true when
the write worked, false otherwise. Stored false, 0 and null must be restored, not replaced by initial.
""", r"""
function createStoredState(storage, key, initial) {
  let value = JSON.parse(storage.getItem(key)) || initial;
  return {
    get() { return value; },
    set(update) {
      storage.setItem(key, update);
      value = update;
      return true;
    },
  };
}
""", r"""
function createStoredState(storage, key, initial) {
  let value = initial;
  try {
    const raw = storage.getItem(key);
    if (raw !== null && raw !== undefined) value = JSON.parse(raw);
  } catch (e) { value = initial; }
  return {
    get() { return value; },
    set(update) {
      value = typeof update === 'function' ? update(value) : update;
      try {
        storage.setItem(key, JSON.stringify(value));
        return true;
      } catch (e) { return false; }
    },
  };
}
""", [
             ("[createStoredState({getItem:()=>'0'}, 'k', 5).get(), createStoredState({getItem:()=>'false'}, 'k', true).get(), createStoredState({getItem:()=>null}, 'k', 7).get()]", [0, False, 7]),
             ("(()=>{try{return createStoredState({getItem:()=>'{bad'}, 'k', 'dflt').get()}catch(e){return 'threw'}})()", "dflt"),
             ("(()=>{try{return createStoredState({getItem:()=>{throw new Error('denied')}}, 'k', 3).get()}catch(e){return 'threw'}})()", 3),
             ("(()=>{const m={}; const s=createStoredState({getItem:()=>null,setItem:(k,v)=>{m[k]=v}}, 'n', 1); const ok=s.set(v=>v+1); return [ok, s.get(), m.n]})()", [True, 2, "2"]),
             ("(()=>{const s=createStoredState({getItem:()=>null,setItem:()=>{throw new Error('quota')}}, 'n', []); try{return [s.set(['a']), s.get()]}catch(e){return 'threw'}})()", [False, ["a"]]),
         ]),
    _fix(_R + "24", "Authentication: a sign-in state reducer",
         r"""
Fix authReducer(state, action) for an auth context. State is { status, user, error, attempt }.
'login/start' sets status 'loading', error null and increments attempt. 'login/success' { attempt, user } and 'login/failure'
{ attempt, error } apply only when status is 'loading' and action.attempt equals state.attempt: success gives 'authenticated' with
user; failure gives 'anonymous', user null and the error. 'logout' gives 'anonymous' with user and error null and also increments
attempt, so a response still in flight is ignored. Otherwise return the same state.
""", r"""
function authReducer(state, action) {
  switch (action.type) {
    case 'login/start': return { ...state, status: 'loading' };
    case 'login/success': return { ...state, status: 'authenticated', user: action.user };
    case 'login/failure': return { ...state, error: action.error };
    case 'logout': return { ...state, status: 'anonymous' };
    default: return state;
  }
}
""", r"""
function authReducer(state, action) {
  const current = state.status === 'loading' && action.attempt === state.attempt;
  switch (action.type) {
    case 'login/start':
      return { ...state, status: 'loading', error: null, attempt: state.attempt + 1 };
    case 'login/success':
      return current ? { ...state, status: 'authenticated', user: action.user } : state;
    case 'login/failure':
      return current ? { ...state, status: 'anonymous', user: null, error: action.error } : state;
    case 'logout':
      return { status: 'anonymous', user: null, error: null, attempt: state.attempt + 1 };
    default:
      return state;
  }
}
""", [
             ("[{type:'login/start'},{type:'logout'},{type:'login/success',attempt:1,user:'eve'}].reduce(authReducer, {status:'anonymous',user:null,error:null,attempt:0})", {"status": "anonymous", "user": None, "error": None, "attempt": 2}),
             ("[{type:'login/start'},{type:'login/success',attempt:1,user:'ann'}].reduce(authReducer, {status:'anonymous',user:null,error:'old',attempt:0})", {"status": "authenticated", "user": "ann", "error": None, "attempt": 1}),
             ("[{type:'login/start'},{type:'login/failure',attempt:1,error:'bad password'}].reduce(authReducer, {status:'anonymous',user:null,error:null,attempt:0})", {"status": "anonymous", "user": None, "error": "bad password", "attempt": 1}),
             ("[{type:'login/start'},{type:'login/start'},{type:'login/failure',attempt:1,error:'x'}].reduce(authReducer, {status:'anonymous',user:null,error:null,attempt:0}).status", "loading"),
             ("(()=>{const s={status:'authenticated',user:'a',error:null,attempt:3}; return [authReducer(s,{type:'login/failure',attempt:3,error:'late'})===s, authReducer(s,{type:'other'})===s]})()", [True, True]),
         ]),
    _fix(_R + "25", "Scheduling: an interval that uses fresh callbacks",
         r"""
Fix createInterval(timers) behind a useInterval hook. timers has setInterval(fn, ms) returning an id and clearInterval(id).
It returns { update(callback, delay), stop() }, where update is called on every render. Each tick runs the callback from the
latest update. Restart the timer only when delay changes. A delay of null pauses (no timer); 0 is a valid delay.
stop clears the timer, and a later update starts again.
""", r"""
function createInterval(timers) {
  let id;
  return {
    update(callback, delay) { id = timers.setInterval(callback, delay); },
    stop() { timers.clearInterval(id); },
  };
}
""", r"""
function createInterval(timers) {
  let id = null, current = null, saved;
  const clear = () => {
    if (id !== null) timers.clearInterval(id);
    id = null;
    current = null;
  };
  return {
    update(callback, delay) {
      saved = callback;
      if (delay === current) return;
      clear();
      if (delay === null) return;
      current = delay;
      id = timers.setInterval(() => saved(), delay);
    },
    stop: clear,
  };
}
""", [
             ("(()=>{const live=new Map(); let n=0; const t={setInterval:(f,ms)=>{live.set(++n,f); return n}, clearInterval:id=>live.delete(id)}; const seen=[]; const i=createInterval(t); i.update(()=>seen.push('a'),100); i.update(()=>seen.push('b'),100); live.forEach(f=>f()); return [n, seen]})()", [1, ["b"]]),
             ("(()=>{const live=new Map(); let n=0; const t={setInterval:(f,ms)=>{live.set(++n,ms); return n}, clearInterval:id=>live.delete(id)}; const i=createInterval(t); i.update(()=>{},100); i.update(()=>{},200); return [...live.values()]})()", [200]),
             ("(()=>{const live=new Map(); let n=0; const t={setInterval:(f,ms)=>{live.set(++n,ms); return n}, clearInterval:id=>live.delete(id)}; const i=createInterval(t); i.update(()=>{},100); i.update(()=>{},null); const a=live.size; i.update(()=>{},null); i.update(()=>{},100); return [a, live.size, n]})()", [0, 1, 2]),
             ("(()=>{const live=new Map(); let n=0; const t={setInterval:(f,ms)=>{live.set(++n,ms); return n}, clearInterval:id=>live.delete(id)}; const i=createInterval(t); i.update(()=>{},0); i.update(()=>{},0); return [...live.values()]})()", [0]),
             ("(()=>{const live=new Map(); let n=0; const t={setInterval:(f,ms)=>{live.set(++n,ms); return n}, clearInterval:id=>live.delete(id)}; const i=createInterval(t); i.update(()=>{},50); i.stop(); const a=live.size; i.update(()=>{},50); return [a, live.size]})()", [0, 1]),
         ]),
    _fix(_R + "26", "Caching: a query cache with stale and unused entries",
         r"""
Fix createQueryCache(staleMs, cacheMs, now) modelling a data fetching library.
It returns { set(key, data), get(key), observe(key), gc() }. get returns { data, stale } or null; stale is true once staleMs have
passed since set. observe(key) marks a mounted component and returns a release function (calling it twice counts once).
gc() removes entries that have no observers and have been unobserved (or, if never observed, since set) for at least cacheMs,
and returns the removed keys sorted. Stale data is still returned until it is removed.
""", r"""
function createQueryCache(staleMs, cacheMs, now) {
  const entries = new Map();
  return {
    set(key, data) { entries.set(key, { data, at: now() }); },
    get(key) {
      const e = entries.get(key);
      return e && now() - e.at < staleMs ? { data: e.data, stale: false } : null;
    },
    observe(key) { return () => {}; },
    gc() {
      const removed = [...entries.keys()].filter((k) => now() - entries.get(k).at >= cacheMs);
      removed.forEach((k) => entries.delete(k));
      return removed;
    },
  };
}
""", r"""
function createQueryCache(staleMs, cacheMs, now) {
  const entries = new Map(), observers = new Map(), idleSince = new Map();
  return {
    set(key, data) {
      entries.set(key, { data, at: now() });
      if (!observers.get(key)) idleSince.set(key, now());
    },
    get(key) {
      const e = entries.get(key);
      return e ? { data: e.data, stale: now() - e.at >= staleMs } : null;
    },
    observe(key) {
      observers.set(key, (observers.get(key) || 0) + 1);
      let released = false;
      return () => {
        if (released) return;
        released = true;
        observers.set(key, observers.get(key) - 1);
        if (!observers.get(key)) idleSince.set(key, now());
      };
    },
    gc() {
      const removed = [...entries.keys()].filter((k) => !observers.get(k) && now() - idleSince.get(k) >= cacheMs).sort();
      removed.forEach((k) => entries.delete(k));
      return removed;
    },
  };
}
""", [
             ("(()=>{let t=0; const c=createQueryCache(10,100,()=>t); c.set('u',1); const a=c.get('u'); t=10; return [a, c.get('u'), c.get('x')]})()", [{"data": 1, "stale": False}, {"data": 1, "stale": True}, None]),
             ("(()=>{let t=0; const c=createQueryCache(10,100,()=>t); c.set('b',1); c.set('a',1); t=99; const x=c.gc(); t=100; return [x, c.gc()]})()", [[], ["a", "b"]]),
             ("(()=>{let t=0; const c=createQueryCache(10,100,()=>t); c.set('a',1); const off=c.observe('a'); t=500; const x=c.gc(); off(); t=599; const y=c.gc(); t=600; return [x, y, c.gc()]})()", [[], [], ["a"]]),
             ("(()=>{let t=0; const c=createQueryCache(10,100,()=>t); c.set('a',1); const one=c.observe('a'); c.observe('a'); one(); one(); t=1000; return c.gc()})()", []),
             ("(()=>{let t=0; const c=createQueryCache(10,100,()=>t); const off=c.observe('a'); c.set('a',1); t=200; off(); return [c.gc(), c.get('a').data]})()", [[], 1]),
         ]),
    _fix(_R + "27", "Replication: swap temporary ids for server ids",
         r"""
Fix confirmCreated(state, tempId, saved) for a list that shows new items before the server answers.
state is { byId, order, selectedId }. saved is the server item { id, ... }. Replace tempId with saved.id everywhere: byId holds
saved (the temporary entry is removed), order keeps the same position, and selectedId follows. If saved.id is already in order
(a live update delivered it first), just drop the temporary position and keep one occurrence. If tempId is not in byId return the
same state. Do not modify the old state.
""", r"""
function confirmCreated(state, tempId, saved) {
  return { ...state, byId: { ...state.byId, [saved.id]: saved }, order: [...state.order, saved.id] };
}
""", r"""
function confirmCreated(state, tempId, saved) {
  if (!Object.prototype.hasOwnProperty.call(state.byId, tempId)) return state;
  const byId = { ...state.byId, [saved.id]: saved };
  delete byId[tempId];
  const order = state.order.includes(saved.id)
    ? state.order.filter((id) => id !== tempId)
    : state.order.map((id) => (id === tempId ? saved.id : id));
  return { byId, order, selectedId: state.selectedId === tempId ? saved.id : state.selectedId };
}
""", [
             ("confirmCreated({byId:{a:{id:'a'},'tmp-1':{id:'tmp-1'},c:{id:'c'}},order:['a','tmp-1','c'],selectedId:'tmp-1'}, 'tmp-1', {id:'b',title:'T'})", {"byId": {"a": {"id": "a"}, "b": {"id": "b", "title": "T"}, "c": {"id": "c"}}, "order": ["a", "b", "c"], "selectedId": "b"}),
             ("confirmCreated({byId:{t:{id:'t'},s:{id:'s'}},order:['t','s'],selectedId:null}, 't', {id:'s',v:2})", {"byId": {"s": {"id": "s", "v": 2}}, "order": ["s"], "selectedId": None}),
             ("(()=>{const s={byId:{},order:[],selectedId:null}; return confirmCreated(s,'t',{id:'z'})===s})()", True),
             ("(()=>{const s={byId:{t:{id:'t'}},order:['t'],selectedId:'t'}; confirmCreated(s,'t',{id:'n'}); return [s.order, Object.keys(s.byId), s.selectedId]})()", [["t"], ["t"], "t"]),
             ("confirmCreated({byId:{t:{id:'t'},a:{id:'a'}},order:['t','a'],selectedId:'a'}, 't', {id:'n'}).selectedId", "a"),
         ]),
    _fix(_R + "28", "Connectivity: a reconnecting socket reducer",
         r"""
Fix socketReducer(state, action) for a live connection hook. State is { status, retries, delayMs }.
'connect' sets 'connecting'. 'open' sets 'open' and resets retries and delayMs to 0. 'close' { clean }: when clean, or the status
is 'closed', give status 'closed', retries 0, delayMs 0; otherwise, if retries is already 5 give 'failed' with delayMs 0, else
'waiting' with retries + 1 and delayMs = min(30000, 1000 * 2 ** (retries)) using the old retries. 'retry' moves only 'waiting' to
'connecting' (keeping retries). Anything else returns the same state.
""", r"""
function socketReducer(state, action) {
  if (action.type === 'open') return { ...state, status: 'open' };
  if (action.type === 'close') return { ...state, status: 'connecting', retries: state.retries + 1 };
  return { ...state, status: 'connecting' };
}
""", r"""
function socketReducer(state, action) {
  switch (action.type) {
    case 'connect':
      return { ...state, status: 'connecting' };
    case 'open':
      return { status: 'open', retries: 0, delayMs: 0 };
    case 'close':
      if (action.clean || state.status === 'closed') return { status: 'closed', retries: 0, delayMs: 0 };
      if (state.retries >= 5) return { status: 'failed', retries: state.retries, delayMs: 0 };
      return { status: 'waiting', retries: state.retries + 1, delayMs: Math.min(30000, 1000 * 2 ** state.retries) };
    case 'retry':
      return state.status === 'waiting' ? { ...state, status: 'connecting' } : state;
    default:
      return state;
  }
}
""", [
             ("socketReducer({status:'open',retries:0,delayMs:0}, {type:'close',clean:false})", {"status": "waiting", "retries": 1, "delayMs": 1000}),
             ("socketReducer({status:'connecting',retries:4,delayMs:8000}, {type:'close'})", {"status": "waiting", "retries": 5, "delayMs": 16000}),
             ("socketReducer({status:'connecting',retries:5,delayMs:16000}, {type:'close'})", {"status": "failed", "retries": 5, "delayMs": 0}),
             ("socketReducer({status:'open',retries:2,delayMs:2000}, {type:'close',clean:true})", {"status": "closed", "retries": 0, "delayMs": 0}),
             ("socketReducer({status:'connecting',retries:3,delayMs:4000}, {type:'open'})", {"status": "open", "retries": 0, "delayMs": 0}),
             ("(()=>{const s={status:'closed',retries:0,delayMs:0}; return [socketReducer(s,{type:'retry'})===s, socketReducer(s,{type:'ping'})===s, socketReducer(s,{type:'close'}).status]})()", [True, True, "closed"]),
         ]),
    _fix(_R + "29", "Permissions: decide how each form field renders",
         r"""
Fix fieldModes(fields, role, record) for a form shared by several roles.
fields is an array of { name, view, edit, lockedWhen }: view and edit are arrays of role names ('*' means everyone), and
lockedWhen is an optional array of record.status values. Return { name: mode } where mode is 'hidden' when the role may not view,
'edit' when it may view and edit and record.status is not locked, otherwise 'read'. A missing view or edit list means nobody.
The role 'owner' counts for this record when role.id equals record.ownerId; role is { id, name }.
""", r"""
function fieldModes(fields, role, record) {
  const out = {};
  for (const f of fields) out[f.name] = f.edit.includes(role.name) ? 'edit' : 'read';
  return out;
}
""", r"""
function fieldModes(fields, role, record) {
  const names = [role.name, '*'];
  if (role.id === record.ownerId) names.push('owner');
  const may = (list) => (list || []).some((n) => names.includes(n));
  const out = {};
  for (const f of fields) {
    if (!may(f.view)) out[f.name] = 'hidden';
    else out[f.name] = may(f.edit) && !(f.lockedWhen || []).includes(record.status) ? 'edit' : 'read';
  }
  return out;
}
""", [
             ("fieldModes([{name:'title',view:['*'],edit:['owner'],lockedWhen:['published']},{name:'salary',view:['hr'],edit:['hr']}], {id:7,name:'staff'}, {ownerId:7,status:'draft'})", {"title": "edit", "salary": "hidden"}),
             ("fieldModes([{name:'title',view:['*'],edit:['owner'],lockedWhen:['published']}], {id:7,name:'staff'}, {ownerId:7,status:'published'})", {"title": "read"}),
             ("fieldModes([{name:'title',view:['*'],edit:['owner']}], {id:8,name:'staff'}, {ownerId:7,status:'draft'})", {"title": "read"}),
             ("fieldModes([{name:'secret',edit:['admin']},{name:'note',view:['admin']}], {id:1,name:'admin'}, {ownerId:2})", {"secret": "hidden", "note": "read"}),
             ("fieldModes([], {id:1,name:'x'}, {})", {}),
         ]),
    _fix(_R + "30", "Performance: window a list with variable row heights",
         r"""
Fix variableWindow(heights, scrollTop, viewport, overscan) for a virtualized list with rows of different heights.
Return { start, end, offsetTop, totalHeight }. A row is visible when it overlaps the range from scrollTop (inclusive) to
scrollTop + viewport (exclusive). start and end are the first and last visible indexes widened by overscan and clamped to the
list; offsetTop is the top position of row start. If scrollTop is past the end, use the last row as visible. An empty list gives
{ start: 0, end: -1, offsetTop: 0, totalHeight: 0 }.
""", r"""
function variableWindow(heights, scrollTop, viewport, overscan) {
  const average = 40;
  const start = Math.floor(scrollTop / average);
  const end = start + Math.ceil(viewport / average);
  return { start, end, offsetTop: start * average, totalHeight: heights.length * average };
}
""", r"""
function variableWindow(heights, scrollTop, viewport, overscan) {
  const tops = [];
  let total = 0;
  for (const h of heights) { tops.push(total); total += h; }
  if (!heights.length) return { start: 0, end: -1, offsetTop: 0, totalHeight: 0 };
  let first = heights.findIndex((h, i) => tops[i] + h > scrollTop);
  if (first === -1) first = heights.length - 1;
  let last = first;
  while (last + 1 < heights.length && tops[last + 1] < scrollTop + viewport) last++;
  const start = Math.max(0, first - overscan);
  const end = Math.min(heights.length - 1, last + overscan);
  return { start, end, offsetTop: tops[start], totalHeight: total };
}
""", [
             ("variableWindow([20,100,30,50,10], 25, 100, 0)", {"start": 1, "end": 2, "offsetTop": 20, "totalHeight": 210}),
             ("variableWindow([20,100,30,50,10], 120, 30, 1)", {"start": 1, "end": 3, "offsetTop": 20, "totalHeight": 210}),
             ("variableWindow([10,10,10], 0, 20, 0)", {"start": 0, "end": 1, "offsetTop": 0, "totalHeight": 30}),
             ("variableWindow([10,10,10], 999, 20, 1)", {"start": 1, "end": 2, "offsetTop": 10, "totalHeight": 30}),
             ("variableWindow([], 0, 100, 2)", {"start": 0, "end": -1, "offsetTop": 0, "totalHeight": 0}),
         ]),
    _fix(_R + "31", "Logging: count page views once",
         r"""
Fix createPageViewTracker(send, now) called from an effect on every location change.
It returns track(path). Call send({ path, referrer }) where path is the given path without query string and hash, and referrer is
the previously sent path or null. Ignore a call whose cleaned path equals the last sent one if it happens less than 1000 ms after
the last call for it (Strict Mode runs effects twice). Returning to a path after visiting another one is a new view.
track returns true when it sent.
""", r"""
function createPageViewTracker(send, now) {
  const seen = new Set();
  return function track(path) {
    if (seen.has(path)) return false;
    seen.add(path);
    send({ path, referrer: null });
    return true;
  };
}
""", r"""
function createPageViewTracker(send, now) {
  let last = null, at = 0;
  return function track(raw) {
    const path = raw.split(/[?#]/)[0];
    const t = now();
    const repeat = path === last && t - at < 1000;
    at = t;
    if (repeat) return false;
    send({ path, referrer: last });
    last = path;
    return true;
  };
}
""", [
             ("(()=>{const out=[]; const track=createPageViewTracker(e=>out.push(e), ()=>0); return [track('/a'), track('/a'), track('/b?token=1#x'), track('/a'), out]})()", [True, False, True, True, [{"path": "/a", "referrer": None}, {"path": "/b", "referrer": "/a"}, {"path": "/a", "referrer": "/b"}]]),
             ("(()=>{let t=0; const track=createPageViewTracker(()=>{}, ()=>t); track('/a'); t=1000; return track('/a')})()", True),
             ("(()=>{let t=0; const track=createPageViewTracker(()=>{}, ()=>t); track('/a'); t=800; track('/a'); t=1600; return track('/a')})()", False),
             ("(()=>{const track=createPageViewTracker(()=>{}, ()=>0); track('/s?q=1'); return track('/s?q=2')})()", False),
             ("(()=>{let n=0; const track=createPageViewTracker(()=>n++, ()=>0); track('/'); track('/#top'); return n})()", 1),
         ]),
    _fix(_R + "32", "Backups: delete with a time-limited undo",
         r"""
Fix undoableDelete(state, action) so a mistaken delete can be taken back. State is { items, trash }.
{ type: 'delete', id, at } moves the item to trash as { item, index, at }; unknown ids change nothing.
{ type: 'undo', now, windowMs } restores the most recently trashed entry whose age (now - at) is at most windowMs, at its old index
(or the end if the list is shorter). { type: 'purge', now, windowMs } drops entries older than windowMs.
When nothing changes return the same state. Never modify the old state.
""", r"""
function undoableDelete(state, action) {
  if (action.type === 'delete') {
    return { items: state.items.filter((i) => i.id !== action.id), trash: state.trash };
  }
  return state;
}
""", r"""
function undoableDelete(state, action) {
  const { items, trash } = state;
  if (action.type === 'delete') {
    const index = items.findIndex((i) => i.id === action.id);
    if (index < 0) return state;
    return { items: items.filter((_, i) => i !== index), trash: [...trash, { item: items[index], index, at: action.at }] };
  }
  const alive = (e) => action.now - e.at <= action.windowMs;
  if (action.type === 'undo') {
    let n = trash.length - 1;
    while (n >= 0 && !alive(trash[n])) n--;
    if (n < 0) return state;
    const next = items.slice();
    next.splice(trash[n].index, 0, trash[n].item);
    return { items: next, trash: trash.filter((_, i) => i !== n) };
  }
  if (action.type === 'purge') {
    const kept = trash.filter(alive);
    return kept.length === trash.length ? state : { items, trash: kept };
  }
  return state;
}
""", [
             ("[{type:'delete',id:2,at:0},{type:'undo',now:5,windowMs:10}].reduce(undoableDelete, {items:[{id:1},{id:2},{id:3}],trash:[]})", {"items": [{"id": 1}, {"id": 2}, {"id": 3}], "trash": []}),
             ("undoableDelete({items:[{id:1},{id:2}],trash:[]}, {type:'delete',id:1,at:7})", {"items": [{"id": 2}], "trash": [{"item": {"id": 1}, "index": 0, "at": 7}]}),
             ("(()=>{const s=undoableDelete({items:[{id:1}],trash:[]}, {type:'delete',id:1,at:0}); return undoableDelete(s,{type:'undo',now:11,windowMs:10})===s})()", True),
             ("[{type:'delete',id:3,at:0},{type:'delete',id:1,at:1},{type:'delete',id:2,at:2},{type:'undo',now:3,windowMs:9},{type:'undo',now:3,windowMs:9},{type:'undo',now:3,windowMs:9}].reduce(undoableDelete, {items:[{id:1},{id:2},{id:3}],trash:[]}).items", [{"id": 1}, {"id": 2}, {"id": 3}]),
             ("[{type:'delete',id:1,at:0},{type:'delete',id:2,at:50},{type:'purge',now:60,windowMs:20}].reduce(undoableDelete, {items:[{id:1},{id:2}],trash:[]}).trash.map(e=>e.item.id)", [2]),
             ("(()=>{const s={items:[{id:1}],trash:[]}; return [undoableDelete(s,{type:'delete',id:9,at:0})===s, undoableDelete(s,{type:'purge',now:1,windowMs:1})===s]})()", [True, True]),
         ]),
    _fix(_R + "33", "Clustering: group chat messages by sender",
         r"""
Fix groupMessages(messages) for a chat view that shows the sender's name once per run of messages.
messages is sorted by time: { id, sender, at } with at in milliseconds. A message joins the previous group when it has the same
sender, comes at most 5 minutes (300000 ms) after the previous message, and is on the same UTC day. Return
[{ key, sender, ids }] where key is the id of the group's first message (so keys stay stable when messages are appended).
""", r"""
function groupMessages(messages) {
  const groups = {};
  for (const m of messages) {
    groups[m.sender] = groups[m.sender] || { key: m.sender, sender: m.sender, ids: [] };
    groups[m.sender].ids.push(m.id);
  }
  return Object.values(groups);
}
""", r"""
function groupMessages(messages) {
  const out = [];
  let previous = null;
  for (const m of messages) {
    const joins = previous && previous.sender === m.sender && m.at - previous.at <= 300000
      && Math.floor(m.at / 86400000) === Math.floor(previous.at / 86400000);
    if (joins) out[out.length - 1].ids.push(m.id);
    else out.push({ key: m.id, sender: m.sender, ids: [m.id] });
    previous = m;
  }
  return out;
}
""", [
             ("groupMessages([{id:1,sender:'a',at:0},{id:2,sender:'b',at:1},{id:3,sender:'a',at:2},{id:4,sender:'a',at:3}])", [{"key": 1, "sender": "a", "ids": [1]}, {"key": 2, "sender": "b", "ids": [2]}, {"key": 3, "sender": "a", "ids": [3, 4]}]),
             ("groupMessages([{id:1,sender:'a',at:0},{id:2,sender:'a',at:300000},{id:3,sender:'a',at:600000},{id:4,sender:'a',at:900001}]).map(g=>g.ids)", [[1, 2, 3], [4]]),
             ("groupMessages([{id:1,sender:'a',at:86399999},{id:2,sender:'a',at:86400000}]).length", 2),
             ("groupMessages([])", []),
             ("groupMessages([{id:'x',sender:'constructor',at:5}])", [{"key": "x", "sender": "constructor", "ids": ["x"]}]),
         ]),
    _fix(_R + "34", "Networking: serialize filters into the URL",
         r"""
Fix filtersToSearch(filters, defaults) which keeps a filter form and the address bar in sync.
Return a query string starting with '?', or '' when nothing differs from the defaults. Skip values that are undefined, null or ''
and values equal to the default (arrays are equal when they hold the same items in any order). Arrays repeat the key, items sorted.
Keys are in alphabetical order; keys and values are encoded with encodeURIComponent. false and 0 are real values.
""", r"""
function filtersToSearch(filters, defaults) {
  const parts = [];
  for (const [key, value] of Object.entries(filters)) {
    if (value) parts.push(key + '=' + value);
  }
  return '?' + parts.join('&');
}
""", r"""
function filtersToSearch(filters, defaults) {
  const normal = (v) => JSON.stringify(Array.isArray(v) ? v.map(String).sort() : v);
  const parts = [];
  for (const key of Object.keys(filters).sort()) {
    const value = filters[key];
    if (value === undefined || value === null || value === '' || normal(value) === normal(defaults[key])) continue;
    const list = Array.isArray(value) ? value.map(String).sort() : [value];
    for (const item of list) parts.push(encodeURIComponent(key) + '=' + encodeURIComponent(item));
  }
  return parts.length ? '?' + parts.join('&') : '';
}
""", [
             ("filtersToSearch({q:'a&b', page:1, tags:['z','a'], open:false}, {page:1, tags:[], open:true})", "?open=false&q=a%26b&tags=a&tags=z"),
             ("filtersToSearch({q:'', page:1}, {page:1})", ""),
             ("filtersToSearch({tags:['b','a']}, {tags:['a','b']})", ""),
             ("filtersToSearch({min:0, max:null, s:undefined}, {min:10})", "?min=0"),
             ("filtersToSearch({'sort by':'date desc'}, {})", "?sort%20by=date%20desc"),
             ("filtersToSearch({tags:[]}, {tags:['a']})", ""),
         ]),
    _fix(_R + "35", "Storage: persist only what is safe",
         r"""
Fix pickPersisted(state, paths) which chooses what a store writes to disk.
paths are dot separated, such as 'prefs.theme'. Return a new nested object holding only those paths that exist in state (a value of
false, 0 or null exists). At any depth inside a selected value, drop keys whose name contains 'password', 'token' or 'secret'
(any case), in objects and in objects inside arrays. The result must not share objects with state.
""", r"""
function pickPersisted(state, paths) {
  const out = {};
  for (const path of paths) {
    const key = path.split('.')[0];
    out[key] = state[key];
  }
  return out;
}
""", r"""
function pickPersisted(state, paths) {
  const clean = (v) => {
    if (Array.isArray(v)) return v.map(clean);
    if (v === null || typeof v !== 'object') return v;
    return Object.fromEntries(Object.entries(v)
      .filter(([k]) => !/password|token|secret/i.test(k))
      .map(([k, x]) => [k, clean(x)]));
  };
  const out = {};
  for (const path of paths) {
    const keys = path.split('.');
    if (keys.some((k) => /password|token|secret/i.test(k))) continue;
    let from = state, found = true;
    for (const k of keys) {
      if (from !== null && typeof from === 'object' && Object.prototype.hasOwnProperty.call(from, k)) from = from[k];
      else { found = false; break; }
    }
    if (!found) continue;
    let to = out;
    keys.slice(0, -1).forEach((k) => { to = to[k] = to[k] || {}; });
    to[keys[keys.length - 1]] = clean(from);
  }
  return out;
}
""", [
             ("pickPersisted({user:{name:'a',authToken:'t',accounts:[{id:1,Password:'p'}],nest:{clientSecret:'s',ok:0}}}, ['user'])", {"user": {"name": "a", "accounts": [{"id": 1}], "nest": {"ok": 0}}}),
             ("pickPersisted({prefs:{theme:'dark',beta:false},session:{id:1}}, ['prefs.theme','prefs.beta','prefs.none'])", {"prefs": {"theme": "dark", "beta": False}}),
             ("pickPersisted({auth:{token:'abc'}}, ['auth.token'])", {}),
             ("pickPersisted({a:null}, ['a','a.b','z.y'])", {"a": None}),
             ("(()=>{const s={cart:{items:[1]}}; const out=pickPersisted(s,['cart']); out.cart.items.push(2); return s.cart.items})()", [1]),
         ]),
    _fix(_R + "36", "Authentication: refresh an expired token once",
         r"""
Fix createRefresher(refresh) so that many requests failing with 401 cause only one token refresh.
refresh() returns a thenable resolving to a token string. It returns { run(onToken, onError), token() }.
While a refresh is in flight, further run calls only wait for it. When it settles call each waiter's onToken(token) or
onError(error) in the order they asked. The next run after it settled starts a new refresh. token() returns the last successful
token or null; a failure sets it back to null.
""", r"""
function createRefresher(refresh) {
  let token = null;
  return {
    run(onToken, onError) {
      refresh().then((value) => { token = value; onToken(value); });
    },
    token() { return token; },
  };
}
""", r"""
function createRefresher(refresh) {
  let token = null, waiting = null;
  return {
    run(onToken, onError) {
      if (waiting) { waiting.push([onToken, onError]); return; }
      waiting = [[onToken, onError]];
      const finish = (index, value) => {
        const list = waiting;
        waiting = null;
        list.forEach((handlers) => handlers[index](value));
      };
      refresh().then(
        (value) => { token = value; finish(0, value); },
        (error) => { token = null; finish(1, error); });
    },
    token() { return token; },
  };
}
""", [
             ("(()=>{" + _DEFER + "const d=defer(); let n=0; const r=createRefresher(()=>{n++; return d.promise}); const got=[]; r.run(t=>got.push('a'+t)); r.run(t=>got.push('b'+t)); d.resolve('T'); return [n, got, r.token()]})()", [1, ["aT", "bT"], "T"]),
             ("(()=>{" + _DEFER + "const d=defer(); const r=createRefresher(()=>d.promise); const got=[]; r.run(()=>got.push('ok'), e=>got.push('1'+e)); r.run(()=>{}, e=>got.push('2'+e)); d.reject('denied'); return [got, r.token()]})()", [["1denied", "2denied"], None]),
             ("(()=>{" + _DEFER + "let n=0; const ds=[]; const r=createRefresher(()=>{n++; const d=defer(); ds.push(d); return d.promise}); r.run(()=>{},()=>{}); ds[0].resolve('1'); r.run(()=>{},()=>{}); return n})()", 2),
             ("(()=>{let n=0; const r=createRefresher(()=>({then(ok){ok('t'+(++n))}})); const got=[]; r.run(t=>got.push(t)); r.run(t=>got.push(t)); return got})()", ["t1", "t2"]),
             ("(()=>{" + _DEFER + "const ds=[]; const r=createRefresher(()=>{const d=defer(); ds.push(d); return d.promise}); const got=[]; r.run(()=>r.run(t=>got.push(t),()=>{}), ()=>{}); ds[0].resolve('x'); if(ds[1]) ds[1].resolve('y'); return [ds.length, got]})()", [2, ["y"]]),
         ]),
    _fix(_R + "37", "Scheduling: coalesce updates into one frame",
         r"""
Fix createFrameBatcher(raf, cancel, render) for pointer and scroll updates.
raf(fn) schedules fn for the next frame and returns a positive id; cancel(id) cancels it. It returns { push(patch), dispose() }.
push merges the patch object into the pending one (later keys win) and schedules one frame if none is scheduled. In the frame,
call render(merged) and start afresh. A push during render goes to a new frame. dispose cancels the scheduled frame, drops pending
data and makes later pushes do nothing.
""", r"""
function createFrameBatcher(raf, cancel, render) {
  return {
    push(patch) { raf(() => render(patch)); },
    dispose() {},
  };
}
""", r"""
function createFrameBatcher(raf, cancel, render) {
  let pending = null, id = null, dead = false;
  return {
    push(patch) {
      if (dead) return;
      pending = { ...pending, ...patch };
      if (id !== null) return;
      id = raf(() => {
        const merged = pending;
        pending = null;
        id = null;
        render(merged);
      });
    },
    dispose() {
      dead = true;
      if (id !== null) cancel(id);
      id = null;
      pending = null;
    },
  };
}
""", [
             ("(()=>{const q=[]; const seen=[]; const b=createFrameBatcher(f=>q.push(f), ()=>{}, v=>seen.push(v)); b.push({x:1,y:1}); b.push({x:2}); const n=q.length; q[0](); return [n, seen]})()", [1, [{"x": 2, "y": 1}]]),
             ("(()=>{const q=[]; const seen=[]; const b=createFrameBatcher(f=>q.push(f), ()=>{}, v=>seen.push(v)); b.push({a:1}); q[0](); b.push({b:2}); q[1](); return seen})()", [{"a": 1}, {"b": 2}]),
             ("(()=>{const q=[]; const seen=[]; let b; b=createFrameBatcher(f=>q.push(f), ()=>{}, v=>{seen.push(v); if(v.a) b.push({c:3})}); b.push({a:1}); q[0](); if(q[1]) q[1](); return seen})()", [{"a": 1}, {"c": 3}]),
             ("(()=>{const q=[]; const cancelled=[]; const b=createFrameBatcher(f=>q.push(f), id=>cancelled.push(id), ()=>{}); b.push({a:1}); b.dispose(); b.push({a:2}); return [cancelled, q.length]})()", [[1], 1]),
             ("(()=>{const cancelled=[]; createFrameBatcher(()=>1, id=>cancelled.push(id), ()=>{}).dispose(); return cancelled})()", []),
         ]),
    _fix(_R + "38", "Caching: optimistic updates that can roll back",
         r"""
Fix createOptimistic(initial, apply) which shows changes before the server confirms them.
apply(state, change) returns the new state without modifying the old one. It returns { add(id, change), commit(id, serverState),
fail(id), view() }. view() is the confirmed state with every pending change applied in the order added. commit replaces the
confirmed state with serverState (or applies that change to the confirmed state when serverState is undefined) and removes it from
pending. fail just removes it. Unknown ids do nothing.
""", r"""
function createOptimistic(initial, apply) {
  let state = initial, backup = initial;
  return {
    add(id, change) { backup = state; state = apply(state, change); },
    commit(id, serverState) { state = serverState || state; },
    fail(id) { state = backup; },
    view() { return state; },
  };
}
""", r"""
function createOptimistic(initial, apply) {
  let base = initial;
  const pending = new Map();
  return {
    add(id, change) { pending.set(id, change); },
    commit(id, serverState) {
      if (!pending.has(id)) return;
      base = serverState === undefined ? apply(base, pending.get(id)) : serverState;
      pending.delete(id);
    },
    fail(id) { pending.delete(id); },
    view() { return [...pending.values()].reduce(apply, base); },
  };
}
""", [
             ("(()=>{const o=createOptimistic(0,(s,c)=>s+c); o.add('a',1); o.add('b',10); o.fail('a'); return o.view()})()", 10),
             ("(()=>{const o=createOptimistic(['x'],(s,c)=>[...s,c]); o.add(1,'a'); o.add(2,'b'); o.commit(2,['x','b']); return o.view()})()", ["x", "b", "a"]),
             ("(()=>{const o=createOptimistic(5,(s,c)=>s+c); o.add(1,1); o.add(2,2); o.commit(1); o.fail(2); return o.view()})()", 6),
             ("(()=>{const o=createOptimistic(9,(s,c)=>s+c); o.add(1,1); o.commit(1,0); return o.view()})()", 0),
             ("(()=>{const o=createOptimistic(1,(s,c)=>s*c); o.commit('zz',100); o.fail('zz'); o.add('a',3); o.add('b',4); return o.view()})()", 12),
         ]),
    _fix(_R + "39", "Replication: merge edits field by field",
         r"""
Fix mergeRecords(local, remote) for a document edited on two devices.
Each argument maps a field to { value, at, by }. Return a new object with every field of both. Where both have a field keep the
whole entry with the larger at; on equal at the one whose by sorts later as a string. The result must be the same whichever
argument comes first, and neither input may be modified. A value of null is a real edit (a deleted field), keep its entry.
""", r"""
function mergeRecords(local, remote) {
  return Object.assign(local, remote);
}
""", r"""
function mergeRecords(local, remote) {
  const out = { ...local };
  for (const [field, theirs] of Object.entries(remote)) {
    const mine = Object.prototype.hasOwnProperty.call(out, field) ? out[field] : null;
    if (!mine || theirs.at > mine.at || (theirs.at === mine.at && theirs.by > mine.by)) out[field] = theirs;
  }
  return out;
}
""", [
             ("mergeRecords({title:{value:'new',at:5,by:'a'}}, {title:{value:'old',at:3,by:'b'}, body:{value:'x',at:1,by:'b'}})", {"title": {"value": "new", "at": 5, "by": "a"}, "body": {"value": "x", "at": 1, "by": "b"}}),
             ("[mergeRecords({t:{value:1,at:2,by:'phone'}},{t:{value:2,at:2,by:'web'}}).t.value, mergeRecords({t:{value:2,at:2,by:'web'}},{t:{value:1,at:2,by:'phone'}}).t.value]", [2, 2]),
             ("mergeRecords({t:{value:'a',at:1,by:'a'}}, {t:{value:null,at:2,by:'a'}})", {"t": {"value": None, "at": 2, "by": "a"}}),
             ("(()=>{const l={a:{value:1,at:1,by:'x'}}; mergeRecords(l,{a:{value:2,at:9,by:'y'}, b:{value:3,at:1,by:'y'}}); return l})()", {"a": {"value": 1, "at": 1, "by": "x"}}),
             ("mergeRecords({}, {})", {}),
         ]),
    _fix(_R + "40", "Connectivity: queue changes while offline",
         r"""
Fix createOutbox(send) so edits made offline are delivered when the connection returns.
send(op) returns true when delivered and false (or throws) when it could not. It returns { push(op), setOnline(flag), pending() }.
The outbox starts online. Ops are { id, key, value }: a new op replaces a queued one with the same key (moving to the end).
While online, queued ops are sent in order; stop at the first failure and keep it and the rest. setOnline(true) flushes again.
pending() returns the queued ids.
""", r"""
function createOutbox(send) {
  let online = true;
  const queue = [];
  return {
    push(op) { if (online) send(op); else queue.push(op); },
    setOnline(flag) { online = flag; queue.forEach(send); },
    pending() { return queue.map((o) => o.id); },
  };
}
""", r"""
function createOutbox(send) {
  let online = true;
  let queue = [];
  const flush = () => {
    while (online && queue.length) {
      let ok = false;
      try { ok = send(queue[0]); } catch (e) { ok = false; }
      if (!ok) return;
      queue.shift();
    }
  };
  return {
    push(op) {
      queue = queue.filter((o) => o.key !== op.key);
      queue.push(op);
      flush();
    },
    setOnline(flag) { online = flag; flush(); },
    pending() { return queue.map((o) => o.id); },
  };
}
""", [
             ("(()=>{const sent=[]; const o=createOutbox(op=>{sent.push(op.id); return true}); o.setOnline(false); o.push({id:1,key:'a'}); o.push({id:2,key:'b'}); o.push({id:3,key:'a'}); const q=o.pending(); o.setOnline(true); return [q, sent, o.pending()]})()", [[2, 3], [2, 3], []]),
             ("(()=>{let up=false; const o=createOutbox(()=>up); o.push({id:1,key:'a'}); o.push({id:2,key:'b'}); const q=o.pending(); up=true; o.setOnline(true); return [q, o.pending()]})()", [[1, 2], []]),
             ("(()=>{const sent=[]; const o=createOutbox(op=>{sent.push(op.id); if(op.id===2) throw new Error('net'); return true}); o.setOnline(false); [1,2,3].forEach(id=>o.push({id,key:'k'+id})); o.setOnline(true); return [sent, o.pending()]})()", [[1, 2], [2, 3]]),
             ("(()=>{let n=0; const o=createOutbox(()=>{n++; return true}); o.setOnline(false); o.setOnline(true); return n})()", 0),
             ("(()=>{const sent=[]; const o=createOutbox(op=>{sent.push(op.id); return true}); o.push({id:'x',key:'a'}); return [sent, o.pending()]})()", [["x"], []]),
         ]),
    _fix(_R + "41", "Permissions: check abilities with wildcards",
         r"""
Fix createAbility(rules) behind a useCan() hook. rules is an ordered array of { action, subject, inverted, where }.
It returns can(action, subject, item). A rule matches when action equals the asked one or is 'manage' (any action), subject equals
or is 'all', and every key of where (if present) equals the same key of item. A rule with where never matches when item is not
given, except that for a permission check without an item an allow rule with where does count (the user may act on some).
The last matching rule decides: allowed unless it is inverted. No match means false.
""", r"""
function createAbility(rules) {
  return function can(action, subject, item) {
    return rules.some((r) => r.action === action && r.subject === subject);
  };
}
""", r"""
function createAbility(rules) {
  return function can(action, subject, item) {
    let allowed = false;
    for (const r of rules) {
      if (r.action !== action && r.action !== 'manage') continue;
      if (r.subject !== subject && r.subject !== 'all') continue;
      if (r.where) {
        if (item === undefined) {
          if (r.inverted) continue;
        } else if (!Object.keys(r.where).every((k) => item[k] === r.where[k])) continue;
      }
      allowed = !r.inverted;
    }
    return allowed;
  };
}
""", [
             ("(()=>{const can=createAbility([{action:'manage',subject:'all'},{action:'delete',subject:'Post',inverted:true}]); return [can('read','Post'), can('delete','Post'), can('delete','User')]})()", [True, False, True]),
             ("(()=>{const can=createAbility([{action:'edit',subject:'Post',where:{ownerId:1}}]); return [can('edit','Post',{ownerId:1}), can('edit','Post',{ownerId:2}), can('edit','Post')]})()", [True, False, True]),
             ("(()=>{const can=createAbility([{action:'read',subject:'Doc'},{action:'read',subject:'Doc',where:{secret:true},inverted:true}]); return [can('read','Doc'), can('read','Doc',{secret:true}), can('read','Doc',{secret:false})]})()", [True, False, True]),
             ("(()=>{const can=createAbility([{action:'read',subject:'A',inverted:true},{action:'read',subject:'A'}]); return can('read','A')})()", True),
             ("createAbility([])('read','A')", False),
         ]),
    _fix(_R + "42", "Performance: rank components by self render time",
         r"""
Fix selfTimes(commit, top) to read a profiler recording. commit is a tree { name, duration, children } where duration includes the
children. The self time of a node is duration minus the durations of its direct children (never below 0). Add up self time and the
number of renders per component name. Return the top entries { name, selfMs, renders } by selfMs, highest first, ties by name.
selfMs is rounded to 2 decimals after summing.
""", r"""
function selfTimes(commit, top) {
  const out = [];
  const walk = (node) => {
    out.push({ name: node.name, selfMs: node.duration, renders: 1 });
    (node.children || []).forEach(walk);
  };
  walk(commit);
  return out.sort((a, b) => b.selfMs - a.selfMs).slice(0, top);
}
""", r"""
function selfTimes(commit, top) {
  const totals = new Map();
  const walk = (node) => {
    const children = node.children || [];
    const own = Math.max(0, node.duration - children.reduce((s, c) => s + c.duration, 0));
    const entry = totals.get(node.name) || { selfMs: 0, renders: 0 };
    entry.selfMs += own;
    entry.renders++;
    totals.set(node.name, entry);
    children.forEach(walk);
  };
  walk(commit);
  return [...totals]
    .map(([name, e]) => ({ name, selfMs: Math.round(e.selfMs * 100) / 100, renders: e.renders }))
    .sort((a, b) => b.selfMs - a.selfMs || (a.name < b.name ? -1 : 1))
    .slice(0, top);
}
""", [
             ("selfTimes({name:'App',duration:30,children:[{name:'Row',duration:10},{name:'Row',duration:12}]}, 2)", [{"name": "Row", "selfMs": 22, "renders": 2}, {"name": "App", "selfMs": 8, "renders": 1}]),
             ("selfTimes({name:'A',duration:1,children:[{name:'B',duration:3}]}, 5)", [{"name": "B", "selfMs": 3, "renders": 1}, {"name": "A", "selfMs": 0, "renders": 1}]),
             ("selfTimes({name:'Z',duration:2,children:[{name:'Y',duration:1}]}, 2).map(e=>e.name)", ["Y", "Z"]),
             ("selfTimes({name:'L',duration:0.3,children:[{name:'M',duration:0.1}]}, 1)", [{"name": "L", "selfMs": 0.2, "renders": 1}]),
             ("selfTimes({name:'T',duration:9,children:[{name:'T',duration:4,children:[{name:'T',duration:1}]}]}, 3)", [{"name": "T", "selfMs": 9, "renders": 3}]),
         ]),
    _fix(_R + "43", "Logging: buffer client logs and flush in batches",
         r"""
Fix createLogBuffer(send, size, capacity) used to ship browser logs.
It returns { log(entry), flush(), dropped() }. log queues an entry and flushes when size entries are queued. flush sends the oldest
entries, at most size at a time, with send(batch) until the queue is empty; if send returns false or throws, keep that batch and
everything after it and stop. When the queue exceeds capacity, discard the oldest entries and count them. flush on an empty queue
sends nothing and it returns the number of entries delivered.
""", r"""
function createLogBuffer(send, size, capacity) {
  const queue = [];
  return {
    log(entry) {
      queue.push(entry);
      send(queue);
    },
    flush() { return queue.length; },
    dropped() { return 0; },
  };
}
""", r"""
function createLogBuffer(send, size, capacity) {
  const queue = [];
  let lost = 0;
  const flush = () => {
    let delivered = 0;
    while (queue.length) {
      const batch = queue.slice(0, size);
      let ok;
      try { ok = send(batch) !== false; } catch (e) { ok = false; }
      if (!ok) break;
      queue.splice(0, batch.length);
      delivered += batch.length;
    }
    return delivered;
  };
  return {
    log(entry) {
      queue.push(entry);
      while (queue.length > capacity) { queue.shift(); lost++; }
      if (queue.length >= size) flush();
    },
    flush,
    dropped() { return lost; },
  };
}
""", [
             ("(()=>{const sent=[]; const b=createLogBuffer(x=>{sent.push(x.slice())}, 2, 10); b.log(1); b.log(2); b.log(3); const first=sent.length; const n=b.flush(); return [first, sent, n, b.flush()]})()", [1, [[1, 2], [3]], 1, 0]),
             ("(()=>{let up=false; const sent=[]; const b=createLogBuffer(x=>{if(up) sent.push(x.slice()); return up}, 2, 3); [1,2,3,4,5].forEach(n=>b.log(n)); const d=b.dropped(); up=true; return [d, b.flush(), sent]})()", [2, 3, [[3, 4], [5]]]),
             ("(()=>{const b=createLogBuffer(()=>{throw new Error('net')}, 1, 5); try{b.log('a'); return b.flush()}catch(e){return 'threw'}})()", 0),
             ("(()=>{let n=0; const b=createLogBuffer(()=>{n++}, 3, 9); b.flush(); b.log(1); return n})()", 0),
             ("(()=>{let calls=0; const b=createLogBuffer(()=>{calls++; return calls===1}, 2, 9); b.log(1); b.log(2); b.log(3); b.log(4); return [calls, b.flush()]})()", [2, 0]),
         ]),
    _fix(_R + "44", "Backups: validate an imported settings file",
         r"""
Fix importSettings(text, current) for a 'restore from backup' button.
text is the file content, expected to be JSON { format: 'settings', version: 1, data: {...} }. current holds the settings and
defines the allowed keys and their types. Return { ok: false, error: 'parse' } for invalid JSON, 'format' when format, version or
a plain object data is wrong. Otherwise return { ok: true, settings, skipped }: settings is current overridden by each data key
that exists in current with the same type (typeof, and arrays only match arrays); skipped lists the other data keys, sorted.
""", r"""
function importSettings(text, current) {
  const file = JSON.parse(text);
  return { ok: true, settings: Object.assign(current, file.data), skipped: [] };
}
""", r"""
function importSettings(text, current) {
  let file;
  try { file = JSON.parse(text); } catch (e) { return { ok: false, error: 'parse' }; }
  const plain = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
  if (!plain(file) || file.format !== 'settings' || file.version !== 1 || !plain(file.data)) return { ok: false, error: 'format' };
  const kind = (v) => (Array.isArray(v) ? 'array' : v === null ? 'null' : typeof v);
  const settings = { ...current };
  const skipped = [];
  for (const [key, value] of Object.entries(file.data)) {
    if (Object.prototype.hasOwnProperty.call(current, key) && kind(current[key]) === kind(value)) settings[key] = value;
    else skipped.push(key);
  }
  return { ok: true, settings, skipped: skipped.sort() };
}
""", [
             ("importSettings('{\"format\":\"settings\",\"version\":1,\"data\":{\"theme\":\"dark\",\"size\":\"big\",\"admin\":true}}', {theme:'light',size:12})", {"ok": True, "settings": {"theme": "dark", "size": 12}, "skipped": ["admin", "size"]}),
             ("(()=>{try{return importSettings('{nope', {})}catch(e){return 'threw'}})()", {"ok": False, "error": "parse"}),
             ("['null','[]','{\"format\":\"other\",\"version\":1,\"data\":{}}','{\"format\":\"settings\",\"version\":2,\"data\":{}}','{\"format\":\"settings\",\"version\":1,\"data\":[]}'].map(t=>{try{return importSettings(t,{}).error}catch(e){return 'threw'}})", ["format"] * 5),
             ("(()=>{const c={tags:['a'],on:false}; const r=importSettings('{\"format\":\"settings\",\"version\":1,\"data\":{\"tags\":{},\"on\":true}}', c); return [r.settings, r.skipped, c.on]})()", [{"tags": ["a"], "on": True}, ["tags"], False]),
             ("importSettings('{\"format\":\"settings\",\"version\":1,\"data\":{\"__proto__\":{},\"toString\":\"x\"}}', {a:1}).skipped", ["__proto__", "toString"]),
         ]),
    _fix(_R + "45", "Clustering: bucket an activity feed by day",
         r"""
Fix groupByDay(events, now, offsetMinutes) for a feed with headings.
events is { id, at } (at in epoch milliseconds, any order); offsetMinutes is the viewer's offset from UTC (330 for India, -300 for
New York in winter). Group by the viewer's calendar day, newest day and newest event first. Return [{ label, ids }] where label is
'Today', 'Yesterday' or the date as 'YYYY-MM-DD'. Do not modify the input.
""", r"""
function groupByDay(events, now, offsetMinutes) {
  return events.map((e) => ({
    label: now - e.at < 86400000 ? 'Today' : new Date(e.at).toISOString().slice(0, 10),
    ids: [e.id],
  }));
}
""", r"""
function groupByDay(events, now, offsetMinutes) {
  const day = (ms) => Math.floor((ms + offsetMinutes * 60000) / 86400000);
  const today = day(now);
  const out = [];
  let current = null;
  for (const e of [...events].sort((a, b) => b.at - a.at)) {
    const d = day(e.at);
    if (d !== current) {
      current = d;
      const label = d === today ? 'Today' : d === today - 1 ? 'Yesterday' : new Date(d * 86400000).toISOString().slice(0, 10);
      out.push({ label, ids: [] });
    }
    out[out.length - 1].ids.push(e.id);
  }
  return out;
}
""", [
             ("groupByDay([{id:'old',at:Date.UTC(2026,0,1,12)},{id:'y',at:Date.UTC(2026,0,9,23)},{id:'t1',at:Date.UTC(2026,0,10,1)},{id:'t2',at:Date.UTC(2026,0,10,2)}], Date.UTC(2026,0,10,3), 0)",
              [{"label": "Today", "ids": ["t2", "t1"]}, {"label": "Yesterday", "ids": ["y"]}, {"label": "2026-01-01", "ids": ["old"]}]),
             ("groupByDay([{id:1,at:Date.UTC(2026,0,9,20)}], Date.UTC(2026,0,10,3), 330)[0].label", "Today"),
             ("groupByDay([{id:1,at:Date.UTC(2026,0,10,2)}], Date.UTC(2026,0,10,12), -300)[0].label", "Yesterday"),
             ("groupByDay([{id:1,at:Date.UTC(2025,11,31,22)}], Date.UTC(2026,0,10), 180)[0].label", "2026-01-01"),
             ("(()=>{const ev=[{id:1,at:1},{id:2,at:2}]; groupByDay(ev, 10, 0); return [ev[0].id, groupByDay([], 0, 0)]})()", [1, []]),
         ]),
    _fix(_R + "46", "Networking: share identical in-flight requests",
         r"""
Fix createDeduper(fetcher) so that components asking for the same data at once make one request.
fetcher(key) returns a thenable. It returns { request(key, onData, onError), inFlight() }. While a key is loading, further requests
only subscribe; request returns an unsubscribe function for that subscription. When the thenable settles, call the handlers of the
remaining subscribers in order and forget the key (success or failure), so the next request fetches again. inFlight() lists
loading keys.
""", r"""
function createDeduper(fetcher) {
  const cache = {};
  return {
    request(key, onData, onError) {
      cache[key] = cache[key] || fetcher(key);
      cache[key].then(onData);
      return () => {};
    },
    inFlight() { return Object.keys(cache); },
  };
}
""", r"""
function createDeduper(fetcher) {
  const loading = new Map();
  return {
    request(key, onData, onError) {
      const subscriber = [onData, onError];
      let subscribers = loading.get(key);
      const first = !subscribers;
      if (first) loading.set(key, (subscribers = new Set()));
      subscribers.add(subscriber);
      if (first) {
        const finish = (index, value) => {
          loading.delete(key);
          subscribers.forEach((s) => s[index] && s[index](value));
        };
        fetcher(key).then((data) => finish(0, data), (error) => finish(1, error));
      }
      return () => subscribers.delete(subscriber);
    },
    inFlight() { return [...loading.keys()]; },
  };
}
""", [
             ("(()=>{" + _DEFER + "const d=defer(); let n=0; const x=createDeduper(()=>{n++; return d.promise}); const got=[]; x.request('u',v=>got.push('a'+v)); x.request('u',v=>got.push('b'+v)); const f=x.inFlight(); d.resolve(1); return [n, f, got, x.inFlight()]})()", [1, ["u"], ["a1", "b1"], []]),
             ("(()=>{" + _DEFER + "const d=defer(); const x=createDeduper(()=>d.promise); const got=[]; const off=x.request('u',()=>got.push('a')); x.request('u',()=>got.push('b')); off(); d.resolve(1); return got})()", ["b"]),
             ("(()=>{" + _DEFER + "const d=defer(); const x=createDeduper(()=>d.promise); const got=[]; x.request('u',()=>got.push('ok'),e=>got.push(e)); d.reject('500'); return [got, x.inFlight()]})()", [["500"], []]),
             ("(()=>{let n=0; const x=createDeduper(k=>({then(ok){ok(k+(++n))}})); const got=[]; x.request('k',v=>got.push(v)); x.request('k',v=>got.push(v)); return got})()", ["k1", "k2"]),
             ("(()=>{let n=0; const x=createDeduper(()=>{n++; return {then(){}}}); x.request('a',()=>{}); x.request('b',()=>{}); x.request('constructor',()=>{}); return [n, x.inFlight()]})()", [3, ["a", "b", "constructor"]]),
         ]),
    _fix(_R + "47", "Storage: sync state across browser tabs",
         r"""
Fix applyStorageEvent(state, event, key) used by the 'storage' event listener of a hook. state is the current value of the hook
and key its storage key. event is { key, newValue } as the browser sends it. Ignore other keys (return state). key null means
storage was cleared, and newValue null means the item was removed: both return undefined converted to null. Otherwise parse
newValue as JSON; when parsing fails keep state. When the parsed value is deeply equal to state, return the same state object so
nothing re-renders.
""", r"""
function applyStorageEvent(state, event, key) {
  return JSON.parse(event.newValue);
}
""", r"""
function applyStorageEvent(state, event, key) {
  if (event.key !== null && event.key !== key) return state;
  if (event.key === null || event.newValue === null) return null;
  let next;
  try { next = JSON.parse(event.newValue); } catch (e) { return state; }
  const same = (a, b) => a === b || (!!a && !!b && typeof a === 'object' && typeof b === 'object'
    && Array.isArray(a) === Array.isArray(b) && Object.keys(a).length === Object.keys(b).length
    && Object.keys(a).every((k) => Object.prototype.hasOwnProperty.call(b, k) && same(a[k], b[k])));
  return same(state, next) ? state : next;
}
""", [
             ("(()=>{const s={a:1}; return applyStorageEvent(s, {key:'other',newValue:'{\"a\":2}'}, 'prefs')===s})()", True),
             ("applyStorageEvent({a:1}, {key:'prefs',newValue:'{\"a\":2}'}, 'prefs')", {"a": 2}),
             ("(()=>{const s={a:1,b:[2]}; return applyStorageEvent(s, {key:'p',newValue:'{\"b\":[2],\"a\":1}'}, 'p')===s})()", True),
             ("[applyStorageEvent(1, {key:'p',newValue:null}, 'p'), applyStorageEvent(1, {key:null,newValue:null}, 'p')]", [None, None]),
             ("(()=>{try{return applyStorageEvent('keep', {key:'p',newValue:'{x'}, 'p')}catch(e){return 'threw'}})()", "keep"),
         ]),
    _fix(_R + "48", "Authentication: warn before the session expires",
         r"""
Fix sessionStatus(session, now) for a banner in the app shell. session is null or { expiresAt, lastActiveAt, idleMs, warnMs }
(milliseconds). The session ends at the earlier of expiresAt and lastActiveAt + idleMs. Return { state, secondsLeft, reason }:
state 'signed-out' (secondsLeft 0, reason null) for null; 'expired' with secondsLeft 0 once now reaches the end; 'warning' when
warnMs or less remain; otherwise 'active'. secondsLeft rounds up. reason is 'idle' when the idle limit ends the session first,
otherwise 'absolute'.
""", r"""
function sessionStatus(session, now) {
  const left = session.expiresAt - now;
  return { state: left < 0 ? 'expired' : 'active', secondsLeft: left / 1000, reason: 'absolute' };
}
""", r"""
function sessionStatus(session, now) {
  if (!session) return { state: 'signed-out', secondsLeft: 0, reason: null };
  const idleEnd = session.lastActiveAt + session.idleMs;
  const end = Math.min(session.expiresAt, idleEnd);
  const reason = idleEnd < session.expiresAt ? 'idle' : 'absolute';
  const left = end - now;
  if (left <= 0) return { state: 'expired', secondsLeft: 0, reason };
  return { state: left <= session.warnMs ? 'warning' : 'active', secondsLeft: Math.ceil(left / 1000), reason };
}
""", [
             ("sessionStatus({expiresAt:100000,lastActiveAt:0,idleMs:30000,warnMs:10000}, 20500)", {"state": "warning", "secondsLeft": 10, "reason": "idle"}),
             ("sessionStatus({expiresAt:100000,lastActiveAt:0,idleMs:500000,warnMs:10000}, 1)", {"state": "active", "secondsLeft": 100, "reason": "absolute"}),
             ("sessionStatus({expiresAt:5000,lastActiveAt:0,idleMs:9000,warnMs:100}, 5000)", {"state": "expired", "secondsLeft": 0, "reason": "absolute"}),
             ("sessionStatus(null, 5)", {"state": "signed-out", "secondsLeft": 0, "reason": None}),
             ("[19999,20000].map(t=>sessionStatus({expiresAt:100000,lastActiveAt:0,idleMs:30000,warnMs:10000}, t).state)", ["active", "warning"]),
         ]),
    _fix(_R + "49", "Scheduling: process updates by priority lane",
         r"""
Fix processUpdates(base, queue, lane) modelling how urgent updates render before transitions.
queue is an ordered array of { lane, apply } where apply(state) returns a new state and a smaller lane number is more urgent.
Render only updates with lane <= the given lane, but keep order correct: return { state, base, queue } where state applies the
included updates in order to base; the returned queue starts at the first skipped update and holds it and everything after it
(updates already applied after it are kept with lane 0 so they replay); the returned base is the state before the first skipped
update. With nothing skipped, base equals state and queue is empty.
""", r"""
function processUpdates(base, queue, lane) {
  const state = queue.filter((u) => u.lane <= lane).reduce((s, u) => u.apply(s), base);
  return { state, base: state, queue: queue.filter((u) => u.lane > lane) };
}
""", r"""
function processUpdates(base, queue, lane) {
  let state = base, newBase = base, skipped = false;
  const rest = [];
  for (const update of queue) {
    if (update.lane > lane) {
      if (!skipped) { skipped = true; newBase = state; }
      rest.push(update);
    } else {
      state = update.apply(state);
      if (skipped) rest.push({ lane: 0, apply: update.apply });
    }
  }
  return { state, base: skipped ? newBase : state, queue: rest };
}
""", [
             ("(()=>{const add=c=>s=>s+c; const q=[{lane:1,apply:add('A')},{lane:2,apply:add('B')},{lane:1,apply:add('C')},{lane:2,apply:add('D')}]; const a=processUpdates('',q,1); const b=processUpdates(a.base,a.queue,2); return [a.state, a.base, b.state]})()", ["AC", "A", "ABCD"]),
             ("(()=>{const r=processUpdates(1,[{lane:1,apply:n=>n*2},{lane:1,apply:n=>n+1}],1); return [r.state, r.base, r.queue.length]})()", [3, 3, 0]),
             ("(()=>{const r=processUpdates(5,[{lane:3,apply:n=>n+1},{lane:1,apply:n=>n*10}],1); return [r.state, r.base, r.queue.map(u=>u.lane)]})()", [50, 5, [3, 0]]),
             ("(()=>{const r=processUpdates(5,[{lane:3,apply:n=>n+1},{lane:1,apply:n=>n*10}],1); return processUpdates(r.base,r.queue,3).state})()", 60),
             ("processUpdates(7, [], 1)", {"state": 7, "base": 7, "queue": []}),
         ]),
    _fix(_R + "50", "Caching: invalidate queries by key prefix",
         r"""
Fix matchQueries(keys, filter, exact) for invalidating a query cache after a mutation.
keys are arrays such as ['todos', { page: 1, status: 'open' }]. filter is such an array too. With exact false a key matches when it
has at least as many parts as filter and each filter part matches: objects match when every property of the filter part matches in
the key part (which may have more), recursively; arrays and primitives must be equal. With exact true the key must be deeply equal
to filter, ignoring property order. Return the matching keys in order.
""", r"""
function matchQueries(keys, filter, exact) {
  const wanted = JSON.stringify(filter).slice(0, -1);
  return keys.filter((key) => JSON.stringify(key).startsWith(wanted));
}
""", r"""
function matchQueries(keys, filter, exact) {
  const isObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
  const equal = (a, b) => {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
    return Object.keys(a).length === Object.keys(b).length
      && Object.keys(a).every((k) => Object.prototype.hasOwnProperty.call(b, k) && equal(a[k], b[k]));
  };
  const partial = (part, want) => (isObject(want)
    ? isObject(part) && Object.keys(want).every((k) => Object.prototype.hasOwnProperty.call(part, k) && partial(part[k], want[k]))
    : equal(part, want));
  return keys.filter((key) => (exact
    ? equal(key, filter)
    : key.length >= filter.length && filter.every((want, i) => partial(key[i], want))));
}
""", [
             ("matchQueries([['todos',{page:1,status:'open'}],['todos',{status:'done'}],['todos-archive']], ['todos',{status:'open'}], false)", [["todos", {"page": 1, "status": "open"}]]),
             ("matchQueries([['user',1],['user',12],['user',1,'posts']], ['user',1], false)", [["user", 1], ["user", 1, "posts"]]),
             ("matchQueries([['t',{a:1,b:2}],['t',{a:1,b:2},'x'],['t',{a:1}]], ['t',{b:2,a:1}], true)", [["t", {"a": 1, "b": 2}]]),
             ("matchQueries([['x',{f:{k:1,z:2}}],['x',{f:{k:2}}],['x']], ['x',{f:{k:1}}], false)", [["x", {"f": {"k": 1, "z": 2}}]]),
             ("matchQueries([['a'],['b']], [], false)", [["a"], ["b"]]),
         ]),
]

LABS = LABS + _REPAIRS
