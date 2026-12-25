"""Distinct coding tasks for the academy JavaScript labs (see scripts/build_coding_labs.py)."""


def _lab(slug, title, fn, args, task, ref, cases, starter=None):
    return {
        "slug": f"academy-javascript-{slug}",
        "title": title,
        "task": task,
        "fn": fn,
        "starter": starter or f"function {fn}({args}) {{\n  // TODO\n}}\n",
        "ref": ref.strip() + "\n",
        "cases": cases,
    }


def _err(expr):
    """Expression that yields the message of the Error thrown by expr."""
    return f"(()=>{{try{{{expr};return 'no error';}}catch(e){{return e.message;}}}})()"


LABS = []

# learn-arrays
LABS += [
    _lab("011-learn-arrays-2", "Arrays: rotate a list by k places", "rotateList", "items, k",
         "Implement rotateList(items, k) returning a new array rotated to the right by k places.\n"
         "A negative k rotates to the left. k may be larger than the length. An empty array gives [].\n"
         "Do not change the input array.",
         r"""
function rotateList(items, k) {
  const n = items.length;
  if (!n) return [];
  const s = ((k % n) + n) % n;
  return items.slice(n - s).concat(items.slice(0, n - s));
}""",
         [["rotateList([1,2,3,4,5], 2)", "[4,5,1,2,3]"], ["rotateList([1,2,3,4], -1)", "[2,3,4,1]"],
          ["rotateList([1,2,3], 7)", "[3,1,2]"], ["rotateList([], 3)", "[]"],
          ["rotateList([1,2], 0)", "[1,2]"], ["rotateList([1,2,3], -5)", "[3,1,2]"],
          ["(()=>{const a=[1,2,3];rotateList(a,1);return a;})()", "[1,2,3]"]]),
    _lab("021-learn-arrays-3", "Arrays: second largest distinct value", "secondLargest", "nums",
         "Implement secondLargest(nums) returning the second largest distinct number in the array.\n"
         "Repeated values count once. Return null when there are fewer than two distinct values.\n"
         "Numbers may be negative. Do not change the input array.",
         r"""
function secondLargest(nums) {
  const d = [...new Set(nums)].sort((a, b) => b - a);
  return d.length > 1 ? d[1] : null;
}""",
         [["secondLargest([3,9,4,9])", "4"], ["secondLargest([10,2,30])", "10"], ["secondLargest([5,5,5])", "null"],
          ["secondLargest([])", "null"], ["secondLargest([-1,-7,-3])", "-3"], ["secondLargest([0,1])", "0"],
          ["(()=>{const a=[2,1,3];secondLargest(a);return a;})()", "[2,1,3]"]]),
    _lab("031-learn-arrays-4", "Arrays: zip columns of unequal length", "zipRows", "a, b",
         "Implement zipRows(a, b) returning an array of [a[i], b[i]] pairs.\n"
         "The result is as long as the longer input; a missing element is null.\n"
         "Existing values such as 0, false and '' must be kept as they are.",
         r"""
function zipRows(a, b) {
  return Array.from({ length: Math.max(a.length, b.length) }, (_, i) =>
    [i < a.length ? a[i] : null, i < b.length ? b[i] : null]);
}""",
         [["zipRows([1,2],['a','b'])", "[[1,'a'],[2,'b']]"], ["zipRows([1,2,3],['a'])", "[[1,'a'],[2,null],[3,null]]"],
          ["zipRows([],[true])", "[[null,true]]"], ["zipRows([],[])", "[]"],
          ["zipRows([0,false],['',0])", "[[0,''],[false,0]]"]]),
    _lab("041-learn-arrays-5", "Arrays: collapse sorted numbers into ranges", "summarizeRanges", "nums",
         "Implement summarizeRanges(nums) for a sorted array of distinct integers, returning range strings.\n"
         "A run of consecutive integers becomes 'first-last'; a single number becomes just that number as a string.\n"
         "An empty array gives [].",
         r"""
function summarizeRanges(nums) {
  const out = [];
  for (let i = 0; i < nums.length; i++) {
    const start = nums[i];
    while (nums[i + 1] === nums[i] + 1) i++;
    out.push(start === nums[i] ? String(start) : `${start}-${nums[i]}`);
  }
  return out;
}""",
         [["summarizeRanges([1,2,3,7,9,10])", "['1-3','7','9-10']"], ["summarizeRanges([])", "[]"],
          ["summarizeRanges([5])", "['5']"], ["summarizeRanges([0,1])", "['0-1']"],
          ["summarizeRanges([2,4,6])", "['2','4','6']"], ["summarizeRanges([-3,-2,-1,1])", "['-3--1','1']"]]),
    _lab("051-learn-arrays-6", "Arrays: partition by a predicate", "partitionBy", "items, predicate",
         "Implement partitionBy(items, predicate) returning [matches, rest].\n"
         "predicate(item, index) decides: truthy results go to matches, the others to rest. Keep the original order.\n"
         "Call predicate exactly once for each item.",
         r"""
function partitionBy(items, predicate) {
  const yes = [], no = [];
  items.forEach((x, i) => (predicate(x, i) ? yes : no).push(x));
  return [yes, no];
}""",
         [["partitionBy([1,2,3,4], n => n % 2 === 0)", "[[2,4],[1,3]]"], ["partitionBy([], Boolean)", "[[],[]]"],
          ["partitionBy([0,'a','',5], x => x)", "[['a',5],[0,'']]"],
          ["partitionBy(['a','b','c'], (x, i) => i > 0)", "[['b','c'],['a']]"],
          ["(()=>{let n=0;partitionBy([1,2,3], x => { n++; return x > 1; });return n;})()", "3"]]),
    _lab("061-learn-arrays-7", "Arrays: transpose a matrix", "transpose", "matrix",
         "Implement transpose(matrix) turning rows into columns.\n"
         "matrix is an array of rows. All rows must have the same length, otherwise throw Error('ragged matrix').\n"
         "An empty matrix gives [].",
         r"""
function transpose(matrix) {
  if (!matrix.length) return [];
  if (matrix.some(r => r.length !== matrix[0].length)) throw new Error('ragged matrix');
  return matrix[0].map((_, c) => matrix.map(r => r[c]));
}""",
         [["transpose([[1,2,3],[4,5,6]])", "[[1,4],[2,5],[3,6]]"], ["transpose([])", "[]"],
          ["transpose([[1],[2]])", "[[1,2]]"], ["transpose([[1,2]])", "[[1],[2]]"],
          [_err("transpose([[1,2],[3]])"), "'ragged matrix'"], [_err("transpose([[1],[2,3]])"), "'ragged matrix'"]]),
    _lab("071-learn-arrays-8", "Arrays: intersection keeping duplicate counts", "multisetIntersection", "a, b",
         "Implement multisetIntersection(a, b) returning the elements the two arrays share, respecting counts.\n"
         "A value appears as many times as the smaller of its counts in a and in b. Order follows a.\n"
         "Compare with strict equality, so 1 and '1' differ.",
         r"""
function multisetIntersection(a, b) {
  const left = new Map();
  for (const x of b) left.set(x, (left.get(x) || 0) + 1);
  return a.filter(x => {
    const n = left.get(x) || 0;
    if (n) left.set(x, n - 1);
    return n > 0;
  });
}""",
         [["multisetIntersection([1,2,2,3], [2,2,2,1])", "[1,2,2]"], ["multisetIntersection([4,4,4], [4])", "[4]"],
          ["multisetIntersection([], [1])", "[]"], ["multisetIntersection(['b','a','b'], ['a','b'])", "['b','a']"],
          ["multisetIntersection([1,'1'], ['1'])", "['1']"], ["multisetIntersection([1,2], [3])", "[]"]]),
    _lab("081-learn-arrays-9", "Arrays: longest increasing run", "longestRun", "nums",
         "Implement longestRun(nums) returning the longest contiguous slice in which each number is greater than the one before.\n"
         "If several slices share the longest length, return the first. An empty array gives [].",
         r"""
function longestRun(nums) {
  let best = [0, 0], start = 0;
  for (let i = 0; i < nums.length; i++) {
    if (i && nums[i] <= nums[i - 1]) start = i;
    if (i + 1 - start > best[1] - best[0]) best = [start, i + 1];
  }
  return nums.slice(best[0], best[1]);
}""",
         [["longestRun([1,3,5,2,4])", "[1,3,5]"], ["longestRun([])", "[]"], ["longestRun([7])", "[7]"],
          ["longestRun([2,2,2])", "[2]"], ["longestRun([1,2,1,2])", "[1,2]"],
          ["longestRun([9,1,2,3,4,0])", "[1,2,3,4]"], ["longestRun([3,2,1,5])", "[1,5]"]]),
    _lab("091-learn-arrays-10", "Arrays: split into pages", "pageOf", "items, page, size",
         "Implement pageOf(items, page, size) returning {items, page, totalPages} for a 1-based page number.\n"
         "totalPages is at least 1, even for an empty list. A page below 1 is treated as 1 and a page above\n"
         "totalPages as totalPages; the returned page is the corrected number.",
         r"""
function pageOf(items, page, size) {
  const totalPages = Math.max(1, Math.ceil(items.length / size));
  const p = Math.min(totalPages, Math.max(1, page));
  return { items: items.slice((p - 1) * size, p * size), page: p, totalPages };
}""",
         [["pageOf([1,2,3,4,5], 2, 2)", "{items:[3,4], page:2, totalPages:3}"],
          ["pageOf([1,2,3,4,5], 3, 2)", "{items:[5], page:3, totalPages:3}"],
          ["pageOf([], 1, 10)", "{items:[], page:1, totalPages:1}"],
          ["pageOf([1,2,3], 9, 2)", "{items:[3], page:2, totalPages:2}"],
          ["pageOf([1,2,3], 0, 2)", "{items:[1,2], page:1, totalPages:2}"],
          ["pageOf([1,2,3,4], 2, 2)", "{items:[3,4], page:2, totalPages:2}"]]),
]

# automation-testing
LABS += [
    _lab("017-automation-testing-2", "Testing: run a suite and report results", "runSuite", "tests",
         "Implement runSuite(tests) that runs an array of {name, fn} test objects and returns a report.\n"
         "Return {passed, failed, failures}: passed and failed are counts, failures is an array of {name, message}\n"
         "in run order. A test fails when fn throws; message is the thrown error's message. One failure must not\n"
         "stop the remaining tests.",
         r"""
function runSuite(tests) {
  const report = { passed: 0, failed: 0, failures: [] };
  for (const t of tests) {
    try { t.fn(); report.passed++; }
    catch (e) { report.failed++; report.failures.push({ name: t.name, message: e.message }); }
  }
  return report;
}""",
         [["runSuite([{name:'a',fn:()=>{}},{name:'b',fn:()=>{throw new Error('boom')}}])",
           "{passed:1, failed:1, failures:[{name:'b',message:'boom'}]}"],
          ["runSuite([])", "{passed:0, failed:0, failures:[]}"],
          ["runSuite([{name:'x',fn:()=>{throw new Error('1')}},{name:'y',fn:()=>{}}]).passed", "1"],
          ["runSuite([{name:'x',fn:()=>{throw new Error('1')}},{name:'y',fn:()=>{throw new TypeError('2')}}]).failures",
           "[{name:'x',message:'1'},{name:'y',message:'2'}]"],
          ["runSuite([{name:'f',fn:()=>false}]).passed", "1"]]),
    _lab("027-automation-testing-3", "Testing: record calls with a spy", "createSpy", "impl",
         "Implement createSpy(impl) returning a function that records how it is called.\n"
         "The spy forwards its arguments and `this` to impl (when given) and returns impl's result, or null when\n"
         "there is no impl. spy.calls is an array holding the argument array of every call, in order.\n"
         "The call must be recorded even if impl throws.",
         r"""
function createSpy(impl) {
  function spy(...args) {
    spy.calls.push(args);
    return impl ? impl.apply(this, args) : null;
  }
  spy.calls = [];
  return spy;
}""",
         [["(()=>{const s=createSpy((a,b)=>a+b);const r=s(2,3);return [r,s.calls];})()", "[5,[[2,3]]]"],
          ["(()=>{const s=createSpy();return [s('x'),s.calls];})()", "[null,[['x']]]"],
          ["createSpy().calls", "[]"],
          ["(()=>{const o={n:7,get:createSpy(function(){return this.n;})};return o.get();})()", "7"],
          ["(()=>{const s=createSpy(()=>{throw new Error('no')});try{s(1);}catch(e){}return s.calls;})()", "[[1]]"],
          ["(()=>{const a=createSpy(),b=createSpy();a(1);return b.calls.length;})()", "0"]]),
    _lab("037-automation-testing-4", "Testing: stub with queued return values", "stubSequence", "values",
         "Implement stubSequence(values) returning a stub function that yields the queued values one per call.\n"
         "Once the queue is used up it keeps returning the last value. A queued value that is an Error instance is\n"
         "thrown instead of returned. An empty array is a setup mistake: throw Error('no values') from stubSequence.\n"
         "Do not change the array passed in.",
         r"""
function stubSequence(values) {
  if (!values.length) throw new Error('no values');
  const queue = values.slice();
  let i = 0;
  return function () {
    const v = queue[Math.min(i++, queue.length - 1)];
    if (v instanceof Error) throw v;
    return v;
  };
}""",
         [["(()=>{const s=stubSequence([1,2]);return [s(),s(),s(),s()];})()", "[1,2,2,2]"],
          ["(()=>{const s=stubSequence([new Error('down'),'ok']);let m;try{s();}catch(e){m=e.message;}return [m,s()];})()",
           "['down','ok']"],
          [_err("stubSequence([])"), "'no values'"],
          ["(()=>{const a=[1,2];const s=stubSequence(a);s();s();return a;})()", "[1,2]"],
          ["(()=>{const s=stubSequence([0,false]);return [s(),s(),s()];})()", "[0,false,false]"]]),
    _lab("047-automation-testing-5", "Testing: expect a function to throw", "expectThrows", "fn, expected",
         "Implement expectThrows(fn, expected) that passes only when fn throws a matching error.\n"
         "Return the error's message when it matches. expected may be omitted (any error matches), a string\n"
         "(the message must contain it) or a RegExp (the message must match).\n"
         "If fn does not throw, throw Error('did not throw'). If the message does not match, throw\n"
         "Error('unexpected message: ' + message).",
         r"""
function expectThrows(fn, expected) {
  try { fn(); }
  catch (e) {
    const m = e.message;
    const ok = expected === undefined || (expected instanceof RegExp ? expected.test(m) : m.includes(expected));
    if (!ok) throw new Error('unexpected message: ' + m);
    return m;
  }
  throw new Error('did not throw');
}""",
         [["expectThrows(()=>{throw new Error('disk full')}, 'disk')", "'disk full'"],
          ["expectThrows(()=>{throw new Error('code 42')}, /\\d+/)", "'code 42'"],
          ["expectThrows(()=>{throw new Error('x')})", "'x'"],
          [_err("expectThrows(()=>1)"), "'did not throw'"],
          [_err("expectThrows(()=>{throw new Error('abc')}, 'zzz')"), "'unexpected message: abc'"],
          [_err("expectThrows(()=>{throw new Error('abc')}, /^b/)"), "'unexpected message: abc'"]]),
    _lab("057-automation-testing-6", "Testing: partial object matcher", "matchesSubset", "actual, expected",
         "Implement matchesSubset(actual, expected) returning true when actual contains everything in expected.\n"
         "For plain objects, every key of expected must exist in actual and match recursively; extra keys in actual\n"
         "are ignored. Arrays must have the same length and match element by element (with the same rule).\n"
         "Other values are compared with ===. null only matches null.",
         r"""
function matchesSubset(actual, expected) {
  if (expected === null || typeof expected !== 'object') return actual === expected;
  if (actual === null || typeof actual !== 'object') return false;
  if (Array.isArray(expected) !== Array.isArray(actual)) return false;
  if (Array.isArray(expected) && expected.length !== actual.length) return false;
  return Object.keys(expected).every(k =>
    Object.prototype.hasOwnProperty.call(actual, k) && matchesSubset(actual[k], expected[k]));
}""",
         [["matchesSubset({id:1,name:'a',at:5}, {id:1,name:'a'})", "true"],
          ["matchesSubset({id:1}, {id:1,name:'a'})", "false"],
          ["matchesSubset({u:{id:2,role:'x'}}, {u:{id:2}})", "true"],
          ["matchesSubset([1,2,3], [1,2])", "false"],
          ["matchesSubset([{a:1,b:2}], [{a:1}])", "true"],
          ["matchesSubset({a:null}, {a:{}})", "false"],
          ["matchesSubset({a:1}, {b:undefined})", "false"],
          ["matchesSubset({a:'1'}, {a:1})", "false"]]),
    _lab("067-automation-testing-7", "Testing: approximate number assertion", "assertClose", "actual, expected, tolerance",
         "Implement assertClose(actual, expected, tolerance) for comparing floating point results.\n"
         "tolerance defaults to 1e-9. Return true when the absolute difference is less than or equal to tolerance.\n"
         "Otherwise throw Error('expected ' + expected + ', got ' + actual). NaN or non-number arguments always throw\n"
         "that error. Two equal infinities are considered close.",
         r"""
function assertClose(actual, expected, tolerance = 1e-9) {
  const ok = typeof actual === 'number' && typeof expected === 'number' &&
    (actual === expected || Math.abs(actual - expected) <= tolerance);
  if (!ok) throw new Error('expected ' + expected + ', got ' + actual);
  return true;
}""",
         [["assertClose(0.1 + 0.2, 0.3)", "true"], ["assertClose(10, 10.5, 0.5)", "true"],
          [_err("assertClose(1, 1.1)"), "'expected 1.1, got 1'"],
          [_err("assertClose(NaN, NaN)"), "'expected NaN, got NaN'"],
          [_err("assertClose('1', 1)"), "'expected 1, got 1'"],
          ["assertClose(Infinity, Infinity)", "true"],
          [_err("assertClose(5, 3, 1)"), "'expected 3, got 5'"]]),
    _lab("077-automation-testing-8", "Testing: split test files into shards", "shardTests", "files, shardCount",
         "Implement shardTests(files, shardCount) that balances test files across parallel CI runners.\n"
         "files is an array of {name, seconds}. Take files from longest to shortest (ties: name ascending) and put\n"
         "each into the shard with the smallest total so far (ties: lowest index). Return an array of shardCount\n"
         "arrays of names, in the order assigned. Do not change the input.",
         r"""
function shardTests(files, shardCount) {
  const shards = Array.from({ length: shardCount }, () => ({ total: 0, names: [] }));
  const ordered = [...files].sort((a, b) => b.seconds - a.seconds || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  for (const f of ordered) {
    const s = shards.reduce((best, x) => (x.total < best.total ? x : best));
    s.total += f.seconds;
    s.names.push(f.name);
  }
  return shards.map(s => s.names);
}""",
         [["shardTests([{name:'a',seconds:5},{name:'b',seconds:9},{name:'c',seconds:3}], 2)", "[['b'],['a','c']]"],
          ["shardTests([], 3)", "[[],[],[]]"],
          ["shardTests([{name:'z',seconds:2},{name:'a',seconds:2}], 2)", "[['a'],['z']]"],
          ["shardTests([{name:'a',seconds:1}], 3)", "[['a'],[],[]]"],
          ["shardTests([{name:'a',seconds:4},{name:'b',seconds:3},{name:'c',seconds:3},{name:'d',seconds:2}], 2)",
           "[['a','d'],['b','c']]"],
          ["(()=>{const f=[{name:'a',seconds:1},{name:'b',seconds:2}];shardTests(f,1);return f[0].name;})()", "'a'"]]),
    _lab("087-automation-testing-9", "Testing: detect flaky tests from CI history", "findFlaky", "runs",
         "Implement findFlaky(runs) returning the names of tests that both passed and failed on the same commit.\n"
         "runs is an array of {test, commit, ok}. Results on different commits do not make a test flaky.\n"
         "Return each name once, sorted alphabetically.",
         r"""
function findFlaky(runs) {
  const seen = new Map();
  const flaky = new Set();
  for (const r of runs) {
    const key = JSON.stringify([r.test, r.commit]);
    if (seen.has(key) && seen.get(key) !== r.ok) flaky.add(r.test);
    seen.set(key, r.ok);
  }
  return [...flaky].sort();
}""",
         [["findFlaky([{test:'login',commit:'a1',ok:true},{test:'login',commit:'a1',ok:false}])", "['login']"],
          ["findFlaky([{test:'login',commit:'a1',ok:true},{test:'login',commit:'b2',ok:false}])", "[]"],
          ["findFlaky([])", "[]"],
          ["findFlaky([{test:'z',commit:'1',ok:false},{test:'a',commit:'1',ok:true},{test:'z',commit:'1',ok:true},{test:'a',commit:'1',ok:false}])",
           "['a','z']"],
          ["findFlaky([{test:'t',commit:'1',ok:false},{test:'t',commit:'1',ok:false}])", "[]"],
          ["findFlaky([{test:'t',commit:'1',ok:true},{test:'t',commit:'1',ok:false},{test:'t',commit:'1',ok:true}])", "['t']"]]),
    _lab("097-automation-testing-10", "Testing: controllable fake timer", "createFakeClock", "",
         "Implement createFakeClock() returning {now(), setTimeout(fn, ms), tick(ms)} for testing timer code.\n"
         "Time starts at 0. setTimeout schedules fn at now() + ms. tick(ms) moves time forward and runs every timer\n"
         "that falls due, ordered by due time and then by scheduling order. While a callback runs, now() equals its\n"
         "due time; timers it schedules also run in the same tick if they fall due. Afterwards now() is the old\n"
         "time plus ms. Do not use the real setTimeout.",
         r"""
function createFakeClock() {
  let time = 0, seq = 0;
  const queue = [];
  return {
    now: () => time,
    setTimeout(fn, ms) { queue.push({ at: time + ms, seq: seq++, fn }); },
    tick(ms) {
      const end = time + ms;
      for (;;) {
        queue.sort((a, b) => a.at - b.at || a.seq - b.seq);
        if (!queue.length || queue[0].at > end) break;
        const t = queue.shift();
        time = t.at;
        t.fn();
      }
      time = end;
    },
  };
}""",
         [["(()=>{const c=createFakeClock(),log=[];c.setTimeout(()=>log.push('b'),20);c.setTimeout(()=>log.push('a'),10);c.tick(25);return [log,c.now()];})()",
           "[['a','b'],25]"],
          ["(()=>{const c=createFakeClock(),log=[];c.setTimeout(()=>log.push(1),100);c.tick(99);const before=log.length;c.tick(1);return [before,log];})()",
           "[0,[1]]"],
          ["(()=>{const c=createFakeClock(),log=[];c.setTimeout(()=>{log.push(c.now());c.setTimeout(()=>log.push(c.now()),5);},10);c.tick(30);return log;})()",
           "[10,15]"],
          ["(()=>{const c=createFakeClock(),log=[];c.setTimeout(()=>log.push('x'),5);c.setTimeout(()=>log.push('y'),5);c.tick(5);c.tick(5);return log;})()",
           "['x','y']"],
          ["(()=>{const c=createFakeClock(),log=[];c.tick(50);c.setTimeout(()=>log.push(c.now()),10);c.tick(10);return log;})()",
           "[60]"]]),
]

# troubleshoot-modules (fix a broken implementation)
LABS += [
    _lab("014-troubleshoot-modules-2", "Modules: fix the load order resolver", "loadOrder", "",
         "Fix loadOrder(graph) so it returns module names with every dependency before the module that needs it.\n"
         "graph maps a name to an array of dependency names; a dependency missing from graph has no dependencies of\n"
         "its own. Visit the keys of graph in order and each dependency list in order; list every module once.\n"
         "A circular dependency must throw Error('cycle').",
         r"""
function loadOrder(graph) {
  const out = [], state = new Map();
  function visit(name) {
    if (state.get(name) === 'done') return;
    if (state.get(name) === 'busy') throw new Error('cycle');
    state.set(name, 'busy');
    (graph[name] || []).forEach(visit);
    state.set(name, 'done');
    out.push(name);
  }
  Object.keys(graph).forEach(visit);
  return out;
}""",
         [["loadOrder({app:['db','log'], db:['log'], log:[]})", "['log','db','app']"],
          ["loadOrder({a:['x']})", "['x','a']"], ["loadOrder({})", "[]"],
          [_err("loadOrder({a:['b'], b:['a']})"), "'cycle'"], [_err("loadOrder({a:['a']})"), "'cycle'"],
          ["loadOrder({a:['c'], b:['c'], c:[]})", "['c','a','b']"]],
         starter="""function loadOrder(graph) {
  const out = [];
  function visit(name) {
    out.push(name);
    (graph[name] || []).forEach(visit);
  }
  Object.keys(graph).forEach(visit);
  return out;
}
"""),
    _lab("024-troubleshoot-modules-3", "Modules: fix relative import resolution", "resolveImport", "",
         "Fix resolveImport(fromFile, specifier) so relative imports resolve to the right path.\n"
         "fromFile is a path such as 'src/ui/button.js'. A specifier starting with './' or '../' is resolved against\n"
         "the directory of fromFile, handling '.' and '..' segments. Any other specifier is a package name and is\n"
         "returned unchanged. If '..' would climb above the project root, throw Error('outside root').",
         r"""
function resolveImport(fromFile, specifier) {
  if (!specifier.startsWith('./') && !specifier.startsWith('../')) return specifier;
  const parts = fromFile.split('/').slice(0, -1);
  for (const seg of specifier.split('/')) {
    if (seg === '.' || seg === '') continue;
    if (seg === '..') {
      if (!parts.length) throw new Error('outside root');
      parts.pop();
    } else parts.push(seg);
  }
  return parts.join('/');
}""",
         [["resolveImport('src/ui/button.js', './icon.js')", "'src/ui/icon.js'"],
          ["resolveImport('src/ui/button.js', '../lib/a.js')", "'src/lib/a.js'"],
          ["resolveImport('src/a.js', 'react')", "'react'"],
          ["resolveImport('main.js', './util.js')", "'util.js'"],
          [_err("resolveImport('src/a.js', '../../x.js')"), "'outside root'"],
          ["resolveImport('a/b/c/d.js', '../.././e.js')", "'a/e.js'"]],
         starter="""function resolveImport(fromFile, specifier) {
  return fromFile + '/' + specifier.replace('./', '');
}
"""),
    _lab("034-troubleshoot-modules-4", "Modules: fix a registry that rebuilds singletons", "createRegistry", "",
         "Fix createRegistry() so each module factory runs only once and its result is shared.\n"
         "The registry has define(name, factory) and require(name). require runs factory(require) the first time and\n"
         "returns the cached export afterwards, even when the export is falsy. define of an existing name must throw\n"
         "Error('duplicate: ' + name); require of an unknown name must throw Error('missing: ' + name).",
         r"""
function createRegistry() {
  const factories = new Map(), cache = new Map();
  function require(name) {
    if (cache.has(name)) return cache.get(name);
    if (!factories.has(name)) throw new Error('missing: ' + name);
    const value = factories.get(name)(require);
    cache.set(name, value);
    return value;
  }
  return {
    define(name, factory) {
      if (factories.has(name)) throw new Error('duplicate: ' + name);
      factories.set(name, factory);
    },
    require,
  };
}""",
         [["(()=>{const r=createRegistry();let n=0;r.define('cfg',()=>({id:++n}));return [r.require('cfg')===r.require('cfg'),n];})()",
           "[true,1]"],
          ["(()=>{const r=createRegistry();let n=0;r.define('z',()=>{n++;return 0;});r.require('z');return [r.require('z'),n];})()",
           "[0,1]"],
          ["(()=>{const r=createRegistry();r.define('a',req=>req('b')+1);r.define('b',()=>1);return r.require('a');})()", "2"],
          [_err("createRegistry().require('db')"), "'missing: db'"],
          [_err("const r=createRegistry();r.define('a',()=>1);r.define('a',()=>2)"), "'duplicate: a'"]],
         starter="""function createRegistry() {
  const factories = {};
  function require(name) {
    return factories[name](require);
  }
  return {
    define(name, factory) { factories[name] = factory; },
    require,
  };
}
"""),
    _lab("044-troubleshoot-modules-5", "Modules: fix barrel re-export collisions", "mergeExports", "",
         "Fix mergeExports(modules) so a barrel file does not silently overwrite names.\n"
         "modules is an array of {name, exports} where exports is an object. Return one object with all exported\n"
         "names, skipping the key 'default' of every module. If two modules export the same name, throw\n"
         "Error('conflict: ' + key + ' (' + first + ', ' + second + ')') with the two module names.\n"
         "Do not change any input.",
         r"""
function mergeExports(modules) {
  const out = {}, owner = new Map();
  for (const m of modules) {
    for (const key of Object.keys(m.exports)) {
      if (key === 'default') continue;
      if (owner.has(key)) throw new Error('conflict: ' + key + ' (' + owner.get(key) + ', ' + m.name + ')');
      owner.set(key, m.name);
      out[key] = m.exports[key];
    }
  }
  return out;
}""",
         [["mergeExports([{name:'math',exports:{add:1,default:2}},{name:'str',exports:{trim:3,default:4}}])",
           "{add:1,trim:3}"],
          [_err("mergeExports([{name:'a',exports:{id:1}},{name:'b',exports:{id:2}}])"), "'conflict: id (a, b)'"],
          ["mergeExports([])", "{}"],
          [_err("mergeExports([{name:'x',exports:{v:0}},{name:'y',exports:{w:1}},{name:'z',exports:{v:0}}])"),
           "'conflict: v (x, z)'"],
          ["(()=>{const a={name:'a',exports:{p:1}};mergeExports([a,{name:'b',exports:{q:2}}]);return a.exports;})()", "{p:1}"]],
         starter="""function mergeExports(modules) {
  return Object.assign(...modules.map(m => m.exports));
}
"""),
    _lab("054-troubleshoot-modules-6", "Modules: fix semver caret matching", "satisfiesCaret", "",
         "Fix satisfiesCaret(version, range) so dependency ranges such as '^1.4.2' are checked correctly.\n"
         "Both are 'major.minor.patch' numbers, range with a leading '^'. The version must be at least the range\n"
         "version (compare each part as a number) and must keep the leftmost non-zero part unchanged: ^1.4.2 allows\n"
         "1.x.x, ^0.3.1 allows only 0.3.x, and ^0.0.4 allows only 0.0.4.",
         r"""
function satisfiesCaret(version, range) {
  const v = version.split('.').map(Number), r = range.slice(1).split('.').map(Number);
  let fixed = r.findIndex(n => n !== 0);
  if (fixed === -1) fixed = 2;
  for (let i = 0; i <= fixed; i++) if (v[i] !== r[i]) return false;
  for (let i = fixed + 1; i < 3; i++) if (v[i] !== r[i]) return v[i] > r[i];
  return true;
}""",
         [["satisfiesCaret('1.10.0', '^1.4.2')", "true"], ["satisfiesCaret('2.0.0', '^1.4.2')", "false"],
          ["satisfiesCaret('1.4.1', '^1.4.2')", "false"], ["satisfiesCaret('0.4.0', '^0.3.1')", "false"],
          ["satisfiesCaret('0.3.9', '^0.3.1')", "true"], ["satisfiesCaret('0.0.5', '^0.0.4')", "false"],
          ["satisfiesCaret('1.4.2', '^1.4.2')", "true"], ["satisfiesCaret('1.5.0', '^1.4.9')", "true"]],
         starter="""function satisfiesCaret(version, range) {
  return version >= range.slice(1) && version[0] === range[1];
}
"""),
    _lab("064-troubleshoot-modules-7", "Modules: fix the lazy loader that caches failures", "lazyModule", "",
         "Fix lazyModule(loader) so a failed load can be retried and a successful one is never repeated.\n"
         "lazyModule returns a get() function. get() calls loader() on first use and returns its result. If loader\n"
         "throws, the error must reach the caller and the next get() must try again. After one success, return the\n"
         "same value without calling loader again, even when that value is null.",
         r"""
function lazyModule(loader) {
  let loaded = false, value;
  return function get() {
    if (!loaded) {
      value = loader();
      loaded = true;
    }
    return value;
  };
}""",
         [["(()=>{let n=0;const get=lazyModule(()=>{n++;if(n===1)throw new Error('net');return 'ok';});let m;try{get();}catch(e){m=e.message;}return [m,get(),get(),n];})()",
           "['net','ok','ok',2]"],
          ["(()=>{let n=0;const get=lazyModule(()=>{n++;return null;});return [get(),get(),n];})()", "[null,null,1]"],
          ["(()=>{let n=0;lazyModule(()=>n++);return n;})()", "0"],
          ["(()=>{const get=lazyModule(()=>({}));return get()===get();})()", "true"],
          ["(()=>{let n=0;const get=lazyModule(()=>{n++;throw new Error('x'+n);});const out=[];for(let i=0;i<3;i++){try{get();}catch(e){out.push(e.message);}}return out;})()",
           "['x1','x2','x3']"]],
         starter="""function lazyModule(loader) {
  let started = false, value = null;
  return function get() {
    if (!started) {
      started = true;
      try { value = loader(); } catch (e) {}
    }
    return value;
  };
}
"""),
    _lab("074-troubleshoot-modules-8", "Modules: fix plugin teardown order", "createLifecycle", "",
         "Fix createLifecycle() so plugins are shut down in the reverse order of start-up and errors do not stop it.\n"
         "It returns {use(plugin), start(), stop()}; a plugin is {name, start, stop}. start() calls each start in\n"
         "registration order. stop() calls stop on started plugins in reverse order, keeps going when one throws,\n"
         "and returns the names of those that threw. A second stop() does nothing and returns [].",
         r"""
function createLifecycle() {
  const plugins = [], started = [];
  return {
    use(p) { plugins.push(p); },
    start() {
      for (const p of plugins) { p.start(); started.push(p); }
    },
    stop() {
      const failed = [];
      while (started.length) {
        const p = started.pop();
        try { p.stop(); } catch (e) { failed.push(p.name); }
      }
      return failed;
    },
  };
}""",
         [["(()=>{const log=[],l=createLifecycle();['db','web'].forEach(n=>l.use({name:n,start:()=>log.push('+'+n),stop:()=>log.push('-'+n)}));l.start();l.stop();return log;})()",
           "['+db','+web','-web','-db']"],
          ["(()=>{const log=[],l=createLifecycle();l.use({name:'a',start(){},stop(){log.push('a');}});l.use({name:'b',start(){},stop(){throw new Error('x');}});l.start();return [l.stop(),log];})()",
           "[['b'],['a']]"],
          ["(()=>{let n=0;const l=createLifecycle();l.use({name:'a',start(){},stop(){n++;}});l.start();l.stop();return [l.stop(),n];})()",
           "[[],1]"],
          ["(()=>{let n=0;const l=createLifecycle();l.use({name:'a',start(){},stop(){n++;}});return [l.stop(),n];})()", "[[],0]"],
          ["(()=>{const log=[],l=createLifecycle();l.use({name:'a',start(){},stop(){log.push('a');}});l.use({name:'b',start(){throw new Error('no');},stop(){log.push('b');}});try{l.start();}catch(e){}l.stop();return log;})()",
           "['a']"]],
         starter="""function createLifecycle() {
  const plugins = [];
  return {
    use(p) { plugins.push(p); },
    start() { plugins.forEach(p => p.start()); },
    stop() {
      plugins.forEach(p => p.stop());
      return [];
    },
  };
}
"""),
    _lab("084-troubleshoot-modules-9", "Modules: fix layered environment config", "loadConfig", "",
         "Fix loadConfig(defaults, env) so environment strings override defaults with the right types.\n"
         "Only keys present in defaults are read from env; extra env keys are ignored. Convert the env string to the\n"
         "type of the default: number (throw Error('bad number: ' + key) if empty or not a finite number), boolean\n"
         "('true' or '1' is true, anything else false) or string. An env value of undefined keeps the default.\n"
         "Do not change defaults.",
         r"""
function loadConfig(defaults, env) {
  const out = { ...defaults };
  for (const key of Object.keys(defaults)) {
    const raw = env[key];
    if (raw === undefined) continue;
    if (typeof defaults[key] === 'number') {
      const n = Number(raw);
      if (raw.trim() === '' || !Number.isFinite(n)) throw new Error('bad number: ' + key);
      out[key] = n;
    } else if (typeof defaults[key] === 'boolean') out[key] = raw === 'true' || raw === '1';
    else out[key] = raw;
  }
  return out;
}""",
         [["loadConfig({port:80, debug:false, host:'a'}, {port:'8080', debug:'false', PATH:'/bin'})",
           "{port:8080, debug:false, host:'a'}"],
          ["loadConfig({debug:false}, {debug:'1'})", "{debug:true}"],
          ["loadConfig({host:'localhost'}, {host:''})", "{host:''}"],
          [_err("loadConfig({port:80}, {port:'abc'})"), "'bad number: port'"],
          [_err("loadConfig({port:80}, {port:''})"), "'bad number: port'"],
          ["(()=>{const d={n:1};loadConfig(d,{n:'2'});return d.n;})()", "1"]],
         starter="""function loadConfig(defaults, env) {
  return Object.assign(defaults, env);
}
"""),
    _lab("094-troubleshoot-modules-10", "Modules: find unused exports", "unusedExports", "",
         "Fix unusedExports(modules) so it reports exports that no other module imports.\n"
         "modules maps a file name to {exports: [names], imports: [{from, name}]}. name '*' imports every export of\n"
         "that file. An import from the same file does not count. Return strings 'file:name' sorted alphabetically.",
         r"""
function unusedExports(modules) {
  const used = new Set();
  for (const [file, m] of Object.entries(modules)) {
    for (const { from, name } of m.imports) if (from !== file) used.add(from + ':' + name);
  }
  const out = [];
  for (const [file, m] of Object.entries(modules)) {
    for (const name of m.exports) if (!used.has(file + ':*') && !used.has(file + ':' + name)) out.push(file + ':' + name);
  }
  return out.sort();
}""",
         [["unusedExports({'a.js':{exports:['x','y'],imports:[]}, 'b.js':{exports:[],imports:[{from:'a.js',name:'x'}]}})",
           "['a.js:y']"],
          ["unusedExports({'u.js':{exports:['p','q'],imports:[]}, 'm.js':{exports:[],imports:[{from:'u.js',name:'*'}]}})", "[]"],
          ["unusedExports({'s.js':{exports:['z'],imports:[{from:'s.js',name:'z'}]}})", "['s.js:z']"],
          ["unusedExports({})", "[]"],
          ["unusedExports({'b.js':{exports:['run'],imports:[]}, 'a.js':{exports:['run'],imports:[{from:'b.js',name:'run'}]}})",
           "['a.js:run']"]],
         starter="""function unusedExports(modules) {
  const used = Object.values(modules).flatMap(m => m.imports.map(i => i.name));
  return Object.entries(modules).flatMap(([file, m]) =>
    m.exports.filter(n => !used.includes(n)).map(n => file + ':' + n));
}
"""),
]

# observability-bundling
LABS += [
    _lab("018-observability-bundling-2", "Bundling: content-hashed asset filenames", "hashedName", "path, hash",
         "Implement hashedName(path, hash) that inserts the first 8 characters of hash before the file extension.\n"
         "'js/app.min.js' with hash 'abcdef012345' gives 'js/app.min.abcdef01.js'. Only the last extension counts.\n"
         "A file without an extension, including a dotfile such as '.env', gets '.' + hash8 appended.\n"
         "Dots in directory names must be ignored.",
         r"""
function hashedName(path, hash) {
  const h = hash.slice(0, 8);
  const slash = path.lastIndexOf('/');
  const dot = path.lastIndexOf('.');
  if (dot <= slash + 1) return `${path}.${h}`;
  return `${path.slice(0, dot)}.${h}${path.slice(dot)}`;
}""",
         [["hashedName('js/app.min.js', 'abcdef012345')", "'js/app.min.abcdef01.js'"],
          ["hashedName('main.css', 'ff00ff00ff')", "'main.ff00ff00.css'"],
          ["hashedName('v1.2/LICENSE', '1234567890')", "'v1.2/LICENSE.12345678'"],
          ["hashedName('.env', 'abcdefgh99')", "'.env.abcdefgh'"],
          ["hashedName('cfg/.env', 'abcdefgh99')", "'cfg/.env.abcdefgh'"],
          ["hashedName('a.js', 'abc')", "'a.abc.js'"]]),
    _lab("028-observability-bundling-3", "Bundling: enforce size budgets", "checkBudgets", "assets, budgets",
         "Implement checkBudgets(assets, budgets) that reports bundles exceeding their size budget.\n"
         "assets is an array of {name, bytes}; budgets maps a file extension such as 'js' to a maximum number of\n"
         "kilobytes (1 KB = 1024 bytes). Return an array of {name, overBy} (overBy in bytes) for every asset above\n"
         "its budget, largest overBy first. Assets whose extension has no budget are ignored; equal to the budget is\n"
         "within it.",
         r"""
function checkBudgets(assets, budgets) {
  const out = [];
  for (const { name, bytes } of assets) {
    const ext = name.split('.').pop();
    if (!Object.prototype.hasOwnProperty.call(budgets, ext)) continue;
    const overBy = bytes - budgets[ext] * 1024;
    if (overBy > 0) out.push({ name, overBy });
  }
  return out.sort((a, b) => b.overBy - a.overBy);
}""",
         [["checkBudgets([{name:'app.js',bytes:3000},{name:'a.css',bytes:100}], {js:2, css:1})",
           "[{name:'app.js',overBy:952}]"],
          ["checkBudgets([{name:'a.js',bytes:1024}], {js:1})", "[]"],
          ["checkBudgets([{name:'a.png',bytes:999999}], {js:1})", "[]"],
          ["checkBudgets([{name:'a.js',bytes:1100},{name:'b.min.js',bytes:5000}], {js:1})",
           "[{name:'b.min.js',overBy:3976},{name:'a.js',overBy:76}]"],
          ["checkBudgets([], {js:1})", "[]"],
          ["checkBudgets([{name:'z.js',bytes:1}], {js:0})", "[{name:'z.js',overBy:1}]"]]),
    _lab("038-observability-bundling-4", "Observability: latency percentiles", "percentile", "samples, p",
         "Implement percentile(samples, p) using the nearest-rank method for latency dashboards.\n"
         "Sort the samples numerically and return the value at rank ceil(p / 100 * n), with rank at least 1.\n"
         "p is between 0 and 100. An empty list gives null. Do not reorder the input array.",
         r"""
function percentile(samples, p) {
  if (!samples.length) return null;
  const s = [...samples].sort((a, b) => a - b);
  return s[Math.max(1, Math.ceil((p * s.length) / 100)) - 1];
}""",
         [["percentile([120, 80, 95, 300, 101], 50)", "101"], ["percentile([1,2,3,4,5,6,7,8,9,10], 90)", "9"],
          ["percentile([1,2,3,4,5,6,7,8,9,10], 95)", "10"], ["percentile([], 50)", "null"],
          ["percentile([9, 100, 20], 0)", "9"], ["percentile([9, 100, 20], 100)", "100"],
          ["(()=>{const a=[3,1,2];percentile(a,50);return a;})()", "[3,1,2]"]]),
    _lab("048-observability-bundling-5", "Observability: structured log lines", "formatLogLine", "level, message, fields",
         "Implement formatLogLine(level, message, fields) producing one logfmt line.\n"
         "Output starts with level=<level> msg=<message>, followed by each field as key=value with keys sorted,\n"
         "separated by single spaces. A value (including the message) that is empty or contains a space, '=', '\"'\n"
         "or a newline is written with JSON.stringify; others are written as String(value). Skip fields whose value\n"
         "is undefined. fields may be omitted.",
         r"""
function formatLogLine(level, message, fields = {}) {
  const enc = v => {
    const s = String(v);
    return s === '' || /[ ="\n]/.test(s) ? JSON.stringify(s) : s;
  };
  const parts = [`level=${level}`, `msg=${enc(message)}`];
  for (const k of Object.keys(fields).sort()) {
    if (fields[k] !== undefined) parts.push(`${k}=${enc(fields[k])}`);
  }
  return parts.join(' ');
}""",
         [["formatLogLine('info', 'started', {port: 80, env: 'prod'})", "'level=info msg=started env=prod port=80'"],
          ["formatLogLine('error', 'db down')", "'level=error msg=\"db down\"'"],
          ["formatLogLine('warn', 'x', {q: 'a=b', e: ''})", "'level=warn msg=x e=\"\" q=\"a=b\"'"],
          ["formatLogLine('info', 'x', {a: undefined, b: null, c: false})", "'level=info msg=x b=null c=false'"],
          ["formatLogLine('info', 'say \"hi\"')", "'level=info msg=\"say \\\\\"hi\\\\\"\"'"],
          ["formatLogLine('info', 'x', {t: 'l1\\nl2'})", "'level=info msg=x t=\"l1\\\\nl2\"'"]]),
    _lab("058-observability-bundling-6", "Bundling: tree shake a module graph", "reachableModules", "graph, entries",
         "Implement reachableModules(graph, entries) returning the modules a bundle actually needs.\n"
         "graph maps a module to the modules it imports. Return {keep, drop}: keep holds every module reachable from\n"
         "the entries (the entries included), drop holds the remaining keys of graph; both sorted alphabetically.\n"
         "Import cycles must not loop forever. An entry or import missing from graph throws Error('unknown module: ' + name).",
         r"""
function reachableModules(graph, entries) {
  const seen = new Set();
  const stack = [...entries];
  while (stack.length) {
    const m = stack.pop();
    if (seen.has(m)) continue;
    if (!Object.prototype.hasOwnProperty.call(graph, m)) throw new Error('unknown module: ' + m);
    seen.add(m);
    stack.push(...graph[m]);
  }
  return { keep: [...seen].sort(), drop: Object.keys(graph).filter(m => !seen.has(m)).sort() };
}""",
         [["reachableModules({main:['a'], a:[], b:['a']}, ['main'])", "{keep:['a','main'], drop:['b']}"],
          ["reachableModules({x:['y'], y:['x'], z:[]}, ['x'])", "{keep:['x','y'], drop:['z']}"],
          ["reachableModules({a:[], b:[]}, [])", "{keep:[], drop:['a','b']}"],
          ["reachableModules({a:['c'], b:['c'], c:[]}, ['a','b'])", "{keep:['a','b','c'], drop:[]}"],
          [_err("reachableModules({a:['ghost']}, ['a'])"), "'unknown module: ghost'"],
          [_err("reachableModules({}, ['main'])"), "'unknown module: main'"]]),
    _lab("068-observability-bundling-7", "Bundling: map a stack trace position to source", "originalPosition", "mappings, line, column",
         "Implement originalPosition(mappings, line, column) that looks up a minified position in a source map.\n"
         "mappings is an array of {genLine, genColumn, source, line, column} in no particular order. Among entries on\n"
         "the same generated line with genColumn <= column, pick the one with the largest genColumn and return\n"
         "'source:line:column' from it. Return null when there is none.",
         r"""
function originalPosition(mappings, line, column) {
  let best = null;
  for (const m of mappings) {
    if (m.genLine === line && m.genColumn <= column && (!best || m.genColumn > best.genColumn)) best = m;
  }
  return best ? `${best.source}:${best.line}:${best.column}` : null;
}""",
         [["originalPosition([{genLine:1,genColumn:0,source:'a.ts',line:3,column:2},{genLine:1,genColumn:40,source:'b.ts',line:9,column:1}], 1, 55)",
           "'b.ts:9:1'"],
          ["originalPosition([{genLine:1,genColumn:40,source:'b',line:9,column:1},{genLine:1,genColumn:0,source:'a',line:3,column:2}], 1, 39)",
           "'a:3:2'"],
          ["originalPosition([{genLine:1,genColumn:10,source:'a',line:1,column:0}], 1, 9)", "null"],
          ["originalPosition([{genLine:1,genColumn:0,source:'a',line:1,column:0}], 2, 5)", "null"],
          ["originalPosition([{genLine:2,genColumn:7,source:'c',line:4,column:4}], 2, 7)", "'c:4:4'"]]),
    _lab("078-observability-bundling-8", "Observability: group errors by fingerprint", "groupErrors", "messages",
         "Implement groupErrors(messages) that folds similar error messages together for an alert digest.\n"
         "Build a fingerprint by replacing every single- or double-quoted substring with <str> and then every run of\n"
         "digits with <n>. Return an array of {fingerprint, count}, highest count first; ties keep the order in which\n"
         "the fingerprint first appeared.",
         r"""
function groupErrors(messages) {
  const counts = new Map();
  for (const m of messages) {
    const f = m.replace(/'[^']*'|"[^"]*"/g, '<str>').replace(/\d+/g, '<n>');
    counts.set(f, (counts.get(f) || 0) + 1);
  }
  return [...counts].map(([fingerprint, count]) => ({ fingerprint, count })).sort((a, b) => b.count - a.count);
}""",
         [["groupErrors(['user 41 not found', 'disk full', 'user 7 not found'])",
           "[{fingerprint:'user <n> not found',count:2},{fingerprint:'disk full',count:1}]"],
          ["groupErrors([])", "[]"],
          ["groupErrors([\"no key 'a1'\", 'no key \"zz\"'])", "[{fingerprint:'no key <str>',count:2}]"],
          ["groupErrors(['b', 'a'])", "[{fingerprint:'b',count:1},{fingerprint:'a',count:1}]"],
          ["groupErrors(['ip 10.0.0.1 port 80'])", "[{fingerprint:'ip <n>.<n>.<n>.<n> port <n>',count:1}]"]]),
    _lab("088-observability-bundling-9", "Observability: build a trace span tree", "buildSpanTree", "spans",
         "Implement buildSpanTree(spans) that nests flat tracing spans under their parents.\n"
         "spans is an array of {id, parentId, start}. Return the roots as nodes {id, children}, where children use the\n"
         "same shape. A span whose parentId is null or matches no span is a root. Siblings (and roots) are ordered by\n"
         "start ascending. A child may appear before its parent in the input.",
         r"""
function buildSpanTree(spans) {
  const sorted = [...spans].sort((a, b) => a.start - b.start);
  const nodes = new Map(sorted.map(s => [s.id, { id: s.id, children: [] }]));
  const roots = [];
  for (const s of sorted) {
    const parent = nodes.get(s.parentId);
    (parent ? parent.children : roots).push(nodes.get(s.id));
  }
  return roots;
}""",
         [["buildSpanTree([{id:'db',parentId:'req',start:5},{id:'req',parentId:null,start:0}])",
           "[{id:'req',children:[{id:'db',children:[]}]}]"],
          ["buildSpanTree([])", "[]"],
          ["buildSpanTree([{id:'b',parentId:'r',start:9},{id:'r',parentId:null,start:0},{id:'a',parentId:'r',start:3}])",
           "[{id:'r',children:[{id:'a',children:[]},{id:'b',children:[]}]}]"],
          ["buildSpanTree([{id:'o',parentId:'gone',start:2},{id:'r',parentId:null,start:1}])",
           "[{id:'r',children:[]},{id:'o',children:[]}]"],
          ["buildSpanTree([{id:'c',parentId:'b',start:2},{id:'b',parentId:'a',start:1},{id:'a',parentId:null,start:0}])",
           "[{id:'a',children:[{id:'b',children:[{id:'c',children:[]}]}]}]"]]),
    _lab("098-observability-bundling-10", "Observability: alert on error rate windows", "errorRateAlerts", "requests, windowSize, threshold",
         "Implement errorRateAlerts(requests, windowSize, threshold) over a stream of HTTP status codes.\n"
         "Split requests into consecutive windows of windowSize; ignore a final incomplete window. A window's error\n"
         "rate is the share of statuses >= 500. Return an array of {window, rate} (window index from 0, rate rounded\n"
         "to 2 decimals) for windows whose unrounded rate is strictly greater than threshold.",
         r"""
function errorRateAlerts(requests, windowSize, threshold) {
  const out = [];
  for (let i = 0; i + windowSize <= requests.length; i += windowSize) {
    const rate = requests.slice(i, i + windowSize).filter(s => s >= 500).length / windowSize;
    if (rate > threshold) out.push({ window: i / windowSize, rate: Math.round(rate * 100) / 100 });
  }
  return out;
}""",
         [["errorRateAlerts([200,500,503,200, 200,200,404,200], 4, 0.25)", "[{window:0,rate:0.5}]"],
          ["errorRateAlerts([500,200,200,200], 4, 0.25)", "[]"],
          ["errorRateAlerts([500,500,200], 3, 0.5)", "[{window:0,rate:0.67}]"],
          ["errorRateAlerts([200,200,500], 2, 0)", "[]"],
          ["errorRateAlerts([200,200,502,200], 2, 0.1)", "[{window:1,rate:0.5}]"],
          ["errorRateAlerts([], 5, 0)", "[]"],
          ["errorRateAlerts([404,499], 2, 0)", "[]"]]),
]

# production-dom (DOM ideas modelled as plain data)
LABS += [
    _lab("015-production-dom-2", "DOM: escape text for HTML", "escapeHtml", "text",
         "Implement escapeHtml(text) that makes user text safe to place inside HTML.\n"
         "Replace & with &amp;, < with &lt;, > with &gt;, double quote with &quot; and single quote with &#39;.\n"
         "null or undefined give ''. Other values are converted with String() first. Text that already contains\n"
         "an entity is escaped again.",
         r"""
function escapeHtml(text) {
  const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return text === null || text === undefined ? '' : String(text).replace(/[&<>"']/g, c => map[c]);
}""",
         [["escapeHtml('<b>Tom & Jo</b>')", "'&lt;b&gt;Tom &amp; Jo&lt;/b&gt;'"],
          ["escapeHtml(`\"it's\"`)", "'&quot;it&#39;s&quot;'"], ["escapeHtml('&amp;')", "'&amp;amp;'"],
          ["escapeHtml(null)", "''"], ["escapeHtml(undefined)", "''"], ["escapeHtml(0)", "'0'"],
          ["escapeHtml('<<>>')", "'&lt;&lt;&gt;&gt;'"]]),
    _lab("025-production-dom-3", "DOM: build a class attribute", "classNames", "...args",
         "Implement classNames(...args) that joins conditional CSS class names.\n"
         "Strings are used as they are, arrays are processed recursively, and for objects each key whose value is\n"
         "truthy is included. Falsy arguments are skipped. Split strings and keys on whitespace, remove duplicate\n"
         "class names keeping the first, and join with single spaces.",
         r"""
function classNames(...args) {
  const out = new Set();
  const add = a => {
    if (!a) return;
    if (typeof a === 'string') a.split(/\s+/).filter(Boolean).forEach(c => out.add(c));
    else if (Array.isArray(a)) a.forEach(add);
    else if (typeof a === 'object') Object.keys(a).filter(k => a[k]).forEach(add);
  };
  args.forEach(add);
  return [...out].join(' ');
}""",
         [["classNames('btn', {active: true, hidden: false}, 'lg')", "'btn active lg'"],
          ["classNames()", "''"], ["classNames(null, false, undefined, '', 0)", "''"],
          ["classNames(['a', ['b', {c: 1}]])", "'a b c'"], ["classNames('a  b', 'a', {b: true})", "'a b'"],
          ["classNames(' x ', {'y z': true})", "'x y z'"]]),
    _lab("035-production-dom-4", "DOM: render a data table to markup", "renderTable", "columns, rows",
         "Implement renderTable(columns, rows) returning an HTML table string with no extra whitespace.\n"
         "columns is an array of {key, title}. The shape is <table><thead><tr><th>..</th></tr></thead><tbody>\n"
         "<tr><td>..</td></tr></tbody></table> written on one line. Escape &, < and > in titles and cells.\n"
         "A missing or null cell is empty. With no rows, tbody holds one row with a single\n"
         "<td colspan=\"N\">No data</td>, where N is the number of columns.",
         r"""
function renderTable(columns, rows) {
  const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const head = columns.map(c => `<th>${esc(c.title)}</th>`).join('');
  const body = rows.length
    ? rows.map(r => `<tr>${columns.map(c => `<td>${esc(r[c.key])}</td>`).join('')}</tr>`).join('')
    : `<tr><td colspan="${columns.length}">No data</td></tr>`;
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}""",
         [["renderTable([{key:'n',title:'Name'}], [{n:'Ann'}])",
           "'<table><thead><tr><th>Name</th></tr></thead><tbody><tr><td>Ann</td></tr></tbody></table>'"],
          ["renderTable([{key:'a',title:'A'},{key:'b',title:'B'}], [])",
           "'<table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td colspan=\"2\">No data</td></tr></tbody></table>'"],
          ["renderTable([{key:'v',title:'a<b'}], [{v:'x & <y>'}])",
           "'<table><thead><tr><th>a&lt;b</th></tr></thead><tbody><tr><td>x &amp; &lt;y&gt;</td></tr></tbody></table>'"],
          ["renderTable([{key:'a',title:'A'},{key:'b',title:'B'}], [{a:0},{b:null,a:false}])",
           "'<table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>0</td><td></td></tr><tr><td>false</td><td></td></tr></tbody></table>'"],
          ["renderTable([{key:'b',title:'B'},{key:'a',title:'A'}], [{a:1,b:2,c:3}])",
           "'<table><thead><tr><th>B</th><th>A</th></tr></thead><tbody><tr><td>2</td><td>1</td></tr></tbody></table>'"]]),
    _lab("045-production-dom-5", "DOM: compute pagination buttons", "pageButtons", "current, total",
         "Implement pageButtons(current, total) listing what a pager should show.\n"
         "Always include page 1, page total, and the pages current-1, current, current+1 that lie in range, in\n"
         "ascending order without repeats. Where exactly one page is missing between two shown numbers, show that\n"
         "number; where more are missing, put the string '...'. total of 0 gives [].",
         r"""
function pageButtons(current, total) {
  if (total < 1) return [];
  const set = new Set([1, total, current - 1, current, current + 1]);
  const pages = [...set].filter(p => p >= 1 && p <= total).sort((a, b) => a - b);
  const out = [];
  pages.forEach((p, i) => {
    const gap = i ? p - pages[i - 1] : 1;
    if (gap === 2) out.push(p - 1);
    else if (gap > 2) out.push('...');
    out.push(p);
  });
  return out;
}""",
         [["pageButtons(5, 10)", "[1,'...',4,5,6,'...',10]"], ["pageButtons(1, 1)", "[1]"],
          ["pageButtons(1, 0)", "[]"], ["pageButtons(1, 8)", "[1,2,'...',8]"],
          ["pageButtons(4, 10)", "[1,2,3,4,5,'...',10]"], ["pageButtons(10, 10)", "[1,'...',9,10]"],
          ["pageButtons(3, 5)", "[1,2,3,4,5]"]]),
    _lab("055-production-dom-6", "DOM: parse an inline style string", "parseStyle", "text",
         "Implement parseStyle(text) turning a style attribute into an object with camelCase keys.\n"
         "Declarations are separated by ';' and split at their first ':'. Trim names and values. 'font-size' becomes\n"
         "fontSize and '-webkit-box-flex' becomes WebkitBoxFlex. Custom properties starting with '--' keep their name.\n"
         "Skip declarations with no ':' or with an empty name or value. A later duplicate wins.",
         r"""
function parseStyle(text) {
  const out = {};
  for (const decl of text.split(';')) {
    const i = decl.indexOf(':');
    if (i < 0) continue;
    let name = decl.slice(0, i).trim();
    const value = decl.slice(i + 1).trim();
    if (!name || !value) continue;
    if (!name.startsWith('--')) name = name.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
    out[name] = value;
  }
  return out;
}""",
         [["parseStyle('font-size: 12px; color:red;')", "{fontSize:'12px', color:'red'}"],
          ["parseStyle('')", "{}"], ["parseStyle('--main-gap: 4px')", "{'--main-gap':'4px'}"],
          ["parseStyle('background: url(http://x/a.png)')", "{background:'url(http://x/a.png)'}"],
          ["parseStyle('-webkit-box-flex: 1')", "{WebkitBoxFlex:'1'}"],
          ["parseStyle('color: red; broken; width: ; color: blue')", "{color:'blue'}"]]),
    _lab("065-production-dom-7", "DOM: event delegation by selector", "findDelegate", "path, selector",
         "Implement findDelegate(path, selector) to pick which element a delegated click handler applies to.\n"
         "path lists the clicked element first, then its ancestors, each as {tag, id, classes, data}. selector is one\n"
         "of 'tag', '#id', '.class' or '[data-name]' (data holds names without the data- prefix). Return the index of\n"
         "the first matching element, or -1. classes and data may be missing; tag comparison ignores case.",
         r"""
function findDelegate(path, selector) {
  const data = /^\[data-([\w-]+)\]$/.exec(selector);
  return path.findIndex(el => {
    if (selector[0] === '#') return el.id === selector.slice(1);
    if (selector[0] === '.') return (el.classes || []).includes(selector.slice(1));
    if (data) return Object.prototype.hasOwnProperty.call(el.data || {}, data[1]);
    return el.tag.toLowerCase() === selector.toLowerCase();
  });
}""",
         [["findDelegate([{tag:'SPAN'},{tag:'BUTTON',classes:['buy']},{tag:'DIV'}], '.buy')", "1"],
          ["findDelegate([{tag:'SPAN'},{tag:'LI',id:'row-2'}], '#row-2')", "1"],
          ["findDelegate([{tag:'A'},{tag:'DIV'}], 'a')", "0"],
          ["findDelegate([{tag:'I'},{tag:'DIV',data:{action:''}}], '[data-action]')", "1"],
          ["findDelegate([{tag:'DIV',classes:['buyer']}], '.buy')", "-1"],
          ["findDelegate([], 'div')", "-1"],
          ["findDelegate([{tag:'B'},{tag:'DIV'},{tag:'DIV'}], 'DIV')", "1"]]),
    _lab("075-production-dom-8", "DOM: plan keyed list updates", "reconcileKeys", "oldKeys, newKeys",
         "Implement reconcileKeys(oldKeys, newKeys) to plan the minimum element creation when a list re-renders.\n"
         "Keys are unique strings. Return {create, remove, reuse}: create is keys only in newKeys (new order),\n"
         "remove is keys only in oldKeys (old order), reuse is keys in both (new order). If newKeys contains a\n"
         "repeated key, throw Error('duplicate key: ' + key).",
         r"""
function reconcileKeys(oldKeys, newKeys) {
  const before = new Set(oldKeys), after = new Set();
  for (const k of newKeys) {
    if (after.has(k)) throw new Error('duplicate key: ' + k);
    after.add(k);
  }
  return {
    create: newKeys.filter(k => !before.has(k)),
    remove: oldKeys.filter(k => !after.has(k)),
    reuse: newKeys.filter(k => before.has(k)),
  };
}""",
         [["reconcileKeys(['a','b','c'], ['c','a','d'])", "{create:['d'], remove:['b'], reuse:['c','a']}"],
          ["reconcileKeys([], ['x'])", "{create:['x'], remove:[], reuse:[]}"],
          ["reconcileKeys(['x','y'], [])", "{create:[], remove:['x','y'], reuse:[]}"],
          [_err("reconcileKeys([], ['k','k'])"), "'duplicate key: k'"],
          [_err("reconcileKeys(['a'], ['a','b','a'])"), "'duplicate key: a'"],
          ["reconcileKeys(['1','2'], ['2','1'])", "{create:[], remove:[], reuse:['2','1']}"]]),
    _lab("085-production-dom-9", "DOM: windowing for a long list", "visibleRange", "scrollTop, viewport, rowHeight, count, overscan",
         "Implement visibleRange(scrollTop, viewport, rowHeight, count, overscan) for a virtualised list.\n"
         "Rows have equal height. Return {start, end, offset}: start is the first rendered row, end is one past the\n"
         "last, offset is start * rowHeight. Render every row that is at least partly visible, plus overscan rows on\n"
         "each side, clamped to 0..count. Clamp scrollTop to the range 0..max(0, count*rowHeight - viewport).\n"
         "A row that only touches the bottom edge is not visible. count 0 gives all zeros.",
         r"""
function visibleRange(scrollTop, viewport, rowHeight, count, overscan) {
  const top = Math.min(Math.max(0, scrollTop), Math.max(0, count * rowHeight - viewport));
  const start = Math.max(0, Math.floor(top / rowHeight) - overscan);
  const end = Math.min(count, Math.ceil((top + viewport) / rowHeight) + overscan);
  return { start: Math.min(start, end), end, offset: Math.min(start, end) * rowHeight };
}""",
         [["visibleRange(100, 100, 20, 100, 0)", "{start:5,end:10,offset:100}"],
          ["visibleRange(110, 100, 20, 100, 0)", "{start:5,end:11,offset:100}"],
          ["visibleRange(100, 100, 20, 100, 2)", "{start:3,end:12,offset:60}"],
          ["visibleRange(0, 100, 20, 0, 3)", "{start:0,end:0,offset:0}"],
          ["visibleRange(9999, 100, 20, 10, 0)", "{start:5,end:10,offset:100}"],
          ["visibleRange(-50, 60, 20, 10, 1)", "{start:0,end:4,offset:0}"]]),
    _lab("095-production-dom-10", "DOM: serialize element attributes", "renderTag", "tag, attrs, text",
         "Implement renderTag(tag, attrs, text) returning the markup for one element.\n"
         "Attributes are written in object order as name=\"value\", with & and double quote escaped. A value of true\n"
         "writes just the name; false, null and undefined omit the attribute. text has & and < escaped. The void tags\n"
         "br, hr, img, input, link and meta have no closing tag and ignore text. attrs and text may be omitted.",
         r"""
function renderTag(tag, attrs = {}, text = '') {
  let open = '<' + tag;
  for (const [name, v] of Object.entries(attrs)) {
    if (v === false || v === null || v === undefined) continue;
    open += v === true ? ' ' + name : ` ${name}="${String(v).replace(/&/g, '&amp;').replace(/"/g, '&quot;')}"`;
  }
  open += '>';
  if (['br', 'hr', 'img', 'input', 'link', 'meta'].includes(tag)) return open;
  return `${open}${String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;')}</${tag}>`;
}""",
         [["renderTag('a', {href:'/x?a=1&b=2'}, 'Go')", "'<a href=\"/x?a=1&amp;b=2\">Go</a>'"],
          ["renderTag('input', {type:'checkbox', checked:true, disabled:false}, 'no')", "'<input type=\"checkbox\" checked>'"],
          ["renderTag('p')", "'<p></p>'"],
          ["renderTag('div', {title:'say \"hi\"', id:null, tabindex:0}, 'a<b & c')",
           "'<div title=\"say &quot;hi&quot;\" tabindex=\"0\">a&lt;b &amp; c</div>'"],
          ["renderTag('br', {}, '')", "'<br>'"], ["renderTag('li', undefined, 0)", "'<li>0</li>'"]]),
]

# build-objects
LABS += [
    _lab("012-build-objects-2", "Objects: deep merge settings", "deepMerge", "base, override",
         "Implement deepMerge(base, override) returning a new object that combines two settings objects.\n"
         "When both values for a key are plain objects, merge them recursively. Otherwise the override value wins,\n"
         "including arrays (replaced, not concatenated) and null. An override value of undefined keeps the base\n"
         "value. Neither input may be changed, and changing nested objects of the result must not affect base.",
         r"""
function deepMerge(base, override) {
  const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const copy = v => Array.isArray(v) ? v.map(copy) : isObj(v) ? deepMerge(v, {}) : v;
  const out = {};
  for (const k of new Set([...Object.keys(base), ...Object.keys(override)])) {
    const a = base[k], b = override[k];
    out[k] = isObj(a) && isObj(b) ? deepMerge(a, b) : copy(b === undefined ? a : b);
  }
  return out;
}""",
         [["deepMerge({db:{host:'a',port:1},x:1}, {db:{port:2}})", "{db:{host:'a',port:2},x:1}"],
          ["deepMerge({tags:[1,2]}, {tags:[3]})", "{tags:[3]}"],
          ["deepMerge({a:{b:1}}, {a:null})", "{a:null}"],
          ["deepMerge({a:1}, {a:undefined, b:{c:2}})", "{a:1,b:{c:2}}"],
          ["deepMerge({a:5}, {a:{b:1}})", "{a:{b:1}}"],
          ["(()=>{const base={db:{port:1}};const r=deepMerge(base,{});r.db.port=9;return base.db.port;})()", "1"]]),
    _lab("022-build-objects-3", "Objects: read a nested value by path", "getPath", "obj, path, fallback",
         "Implement getPath(obj, path, fallback) reading a value by a path such as 'items[0].name'.\n"
         "Path parts are separated by '.' and array indexes may be written as [n]. Return fallback when any step is\n"
         "missing or when trying to read from null or undefined. A value that exists and is null, 0, false or '' must\n"
         "be returned as it is.",
         r"""
function getPath(obj, path, fallback) {
  let cur = obj;
  for (const key of path.replace(/\[(\d+)\]/g, '.$1').split('.')) {
    if (cur === null || cur === undefined || !Object.prototype.hasOwnProperty.call(cur, key)) return fallback;
    cur = cur[key];
  }
  return cur;
}""",
         [["getPath({items:[{name:'pen'}]}, 'items[0].name', '?')", "'pen'"],
          ["getPath({a:{}}, 'a.b.c', 'no')", "'no'"], ["getPath({a:null}, 'a', 'no')", "null"],
          ["getPath({a:null}, 'a.b', 'no')", "'no'"], ["getPath({a:{b:0}}, 'a.b', 5)", "0"],
          ["getPath({m:[[1,2],[3,4]]}, 'm[1][0]', -1)", "3"], ["getPath(null, 'x', 'd')", "'d'"]]),
    _lab("032-build-objects-4", "Objects: immutable update by path", "setPath", "obj, path, value",
         "Implement setPath(obj, path, value) returning a copy of obj with the value at a dot-separated path.\n"
         "Copy only the objects and arrays along the path; all other branches must be the same references as before.\n"
         "Create missing or non-object intermediate steps as plain objects. Existing arrays stay arrays.\n"
         "Never change the input.",
         r"""
function setPath(obj, path, value) {
  const [key, ...rest] = path.split('.');
  const copy = Array.isArray(obj) ? obj.slice() : { ...obj };
  if (!rest.length) copy[key] = value;
  else {
    const child = obj[key];
    copy[key] = setPath(child !== null && typeof child === 'object' ? child : {}, rest.join('.'), value);
  }
  return copy;
}""",
         [["setPath({a:{b:1},c:2}, 'a.b', 9)", "{a:{b:9},c:2}"],
          ["setPath({}, 'x.y.z', 1)", "{x:{y:{z:1}}}"],
          ["setPath({list:[{n:1},{n:2}]}, 'list.1.n', 5)", "{list:[{n:1},{n:5}]}"],
          ["setPath({a:5}, 'a.b', true)", "{a:{b:true}}"],
          ["(()=>{const o={a:{b:1},k:{}};const r=setPath(o,'a.b',2);return [o.a.b, r.k===o.k, r.a===o.a];})()",
           "[1,true,false]"],
          ["Array.isArray(setPath({l:[0]}, 'l.0', 1).l)", "true"]]),
    _lab("042-build-objects-5", "Objects: flatten nested keys", "flattenKeys", "obj",
         "Implement flattenKeys(obj) turning nested objects into one level with dot-separated keys.\n"
         "{a:{b:1}} becomes {'a.b':1}. Recurse only into non-empty plain objects; arrays, null, empty objects and\n"
         "primitives are kept as values.",
         r"""
function flattenKeys(obj, prefix = '', out = {}) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix + k;
    if (v !== null && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).length) flattenKeys(v, key + '.', out);
    else out[key] = v;
  }
  return out;
}""",
         [["flattenKeys({a:{b:1,c:{d:2}},e:3})", "{'a.b':1,'a.c.d':2,e:3}"], ["flattenKeys({})", "{}"],
          ["flattenKeys({a:[1,{b:2}]})", "{a:[1,{b:2}]}"], ["flattenKeys({a:{}, b:null})", "{a:{}, b:null}"],
          ["flattenKeys({x:{y:false}})", "{'x.y':false}"]]),
    _lab("052-build-objects-6", "Objects: diff two records", "diffObjects", "before, after",
         "Implement diffObjects(before, after) describing how a record changed, for an audit log.\n"
         "Return {added, removed, changed}: added maps new keys to their value, removed maps deleted keys to their old\n"
         "value, changed maps keys present in both with different values to [oldValue, newValue]. Compare values\n"
         "deeply by their JSON form; object key order inside values is the same in both inputs.",
         r"""
function diffObjects(before, after) {
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const added = {}, removed = {}, changed = {};
  for (const k of Object.keys(after)) {
    if (!has(before, k)) added[k] = after[k];
    else if (JSON.stringify(before[k]) !== JSON.stringify(after[k])) changed[k] = [before[k], after[k]];
  }
  for (const k of Object.keys(before)) if (!has(after, k)) removed[k] = before[k];
  return { added, removed, changed };
}""",
         [["diffObjects({a:1,b:2}, {b:3,c:4})", "{added:{c:4}, removed:{a:1}, changed:{b:[2,3]}}"],
          ["diffObjects({}, {})", "{added:{}, removed:{}, changed:{}}"],
          ["diffObjects({t:[1,2]}, {t:[1,2]}).changed", "{}"],
          ["diffObjects({t:{x:1}}, {t:{x:2}}).changed", "{t:[{x:1},{x:2}]}"],
          ["diffObjects({z:0}, {z:false}).changed", "{z:[0,false]}"],
          ["diffObjects({n:null}, {})", "{added:{}, removed:{n:null}, changed:{}}"]]),
    _lab("062-build-objects-7", "Objects: index records by a unique key", "indexByKey", "records, key",
         "Implement indexByKey(records, key) building a lookup object from records keyed by records[i][key].\n"
         "Values are the record objects themselves. A record without the key (missing, null or '') throws\n"
         "Error('missing ' + key). Two records with the same key value throw Error('duplicate ' + value).\n"
         "Keys such as 'constructor' or 'toString' must work like any other.",
         r"""
function indexByKey(records, key) {
  const out = {};
  for (const r of records) {
    const v = r[key];
    if (v === undefined || v === null || v === '') throw new Error('missing ' + key);
    if (Object.prototype.hasOwnProperty.call(out, v)) throw new Error('duplicate ' + v);
    out[v] = r;
  }
  return out;
}""",
         [["indexByKey([{id:'a',n:1},{id:'b',n:2}], 'id')", "{a:{id:'a',n:1}, b:{id:'b',n:2}}"],
          ["indexByKey([], 'id')", "{}"],
          [_err("indexByKey([{id:1},{id:1}], 'id')"), "'duplicate 1'"],
          [_err("indexByKey([{n:1}], 'sku')"), "'missing sku'"],
          ["Object.keys(indexByKey([{id:'constructor'},{id:0}], 'id')).sort()", "['0','constructor']"],
          ["(()=>{const r={id:'q'};return indexByKey([r],'id').q===r;})()", "true"]]),
    _lab("072-build-objects-8", "Objects: fill in missing defaults", "applyDefaults", "options, ...sources",
         "Implement applyDefaults(options, ...sources) returning a new object with gaps filled from the sources.\n"
         "A key is filled only when its value so far is undefined; earlier sources take priority over later ones.\n"
         "null, 0, false and '' count as set values. Keys that end up undefined are left out. Inputs are not changed.",
         r"""
function applyDefaults(options, ...sources) {
  const out = {};
  for (const src of [options, ...sources]) {
    for (const [k, v] of Object.entries(src)) if (out[k] === undefined && v !== undefined) out[k] = v;
  }
  return out;
}""",
         [["applyDefaults({port:0}, {port:80, host:'x'})", "{port:0, host:'x'}"],
          ["applyDefaults({a:undefined}, {a:1}, {a:2, b:3})", "{a:1, b:3}"],
          ["applyDefaults({a:null, b:false, c:''}, {a:1, b:true, c:'z'})", "{a:null, b:false, c:''}"],
          ["Object.keys(applyDefaults({u:undefined}))", "[]"],
          ["(()=>{const o={x:1};applyDefaults(o,{y:2});return o;})()", "{x:1}"]]),
    _lab("082-build-objects-9", "Objects: invert a role permission map", "invertPermissions", "roles",
         "Implement invertPermissions(roles) turning {role: [permission]} into {permission: [role]}.\n"
         "Each role list must be sorted alphabetically and contain no repeats, even if a role lists a permission\n"
         "twice. Roles with no permissions do not appear anywhere. Do not change the input.",
         r"""
function invertPermissions(roles) {
  const out = {};
  for (const role of Object.keys(roles).sort()) {
    for (const p of new Set(roles[role])) (out[p] = out[p] || []).push(role);
  }
  return out;
}""",
         [["invertPermissions({viewer:['read'], admin:['read','write']})", "{read:['admin','viewer'], write:['admin']}"],
          ["invertPermissions({})", "{}"], ["invertPermissions({guest:[]})", "{}"],
          ["invertPermissions({a:['x','x']})", "{x:['a']}"],
          ["invertPermissions({c:['p'], b:['p'], a:['q','p']})", "{p:['a','b','c'], q:['a']}"]]),
    _lab("092-build-objects-10", "Objects: deep freeze a constant tree", "deepFreeze", "value",
         "Implement deepFreeze(value) that freezes an object and everything nested inside it, then returns it.\n"
         "Objects and arrays at any depth must be frozen, including children of an object that was already frozen.\n"
         "Primitives and null are returned unchanged. Cycles must not cause infinite recursion.",
         r"""
function deepFreeze(value, seen = new Set()) {
  if (value === null || typeof value !== 'object' || seen.has(value)) return value;
  seen.add(value);
  Object.values(value).forEach(v => deepFreeze(v, seen));
  return Object.freeze(value);
}""",
         [["(()=>{const o=deepFreeze({a:{b:{c:1}}});return [Object.isFrozen(o),Object.isFrozen(o.a.b)];})()", "[true,true]"],
          ["(()=>{const o={list:[{n:1}]};deepFreeze(o);return [Object.isFrozen(o.list),Object.isFrozen(o.list[0])];})()",
           "[true,true]"],
          ["(()=>{const o=Object.freeze({in:{}});deepFreeze(o);return Object.isFrozen(o.in);})()", "true"],
          ["(()=>{const o={};o.self=o;return deepFreeze(o)===o && Object.isFrozen(o);})()", "true"],
          ["[deepFreeze(5), deepFreeze(null), deepFreeze('s')]", "[5,null,'s']"]]),
]

# security-fetch
LABS += [
    _lab("016-security-fetch-2", "Security: allow only same-site redirects", "safeRedirect", "target",
         "Implement safeRedirect(target) that blocks open redirects after login.\n"
         "Return target only if it is a string that starts with exactly one '/', contains no backslash and has no\n"
         "control characters or spaces (character code 32 or lower). Everything else, such as '//evil.com',\n"
         "'https://x' or 'javascript:alert(1)', returns '/'.",
         r"""
function safeRedirect(target) {
  const ok = typeof target === 'string' && target[0] === '/' && target[1] !== '/' &&
    !target.includes('\\') && ![...target].some(c => c.charCodeAt(0) <= 32);
  return ok ? target : '/';
}""",
         [["safeRedirect('/dashboard?tab=1')", "'/dashboard?tab=1'"], ["safeRedirect('//evil.com')", "'/'"],
          ["safeRedirect('https://evil.com')", "'/'"], ["safeRedirect('/\\\\evil.com')", "'/'"],
          ["safeRedirect('/\\t/evil.com')", "'/'"], ["safeRedirect('javascript:alert(1)')", "'/'"],
          ["safeRedirect(null)", "'/'"], ["safeRedirect('')", "'/'"], ["safeRedirect('/a/b')", "'/a/b'"]]),
    _lab("026-security-fetch-3", "Security: redact secrets before logging requests", "redactHeaders", "headers",
         "Implement redactHeaders(headers) returning a copy of request headers that is safe to log.\n"
         "Replace the value of authorization, cookie, set-cookie, x-api-key and proxy-authorization with\n"
         "'[REDACTED]', matching names without regard to case. For authorization values of the form '<scheme> <secret>'\n"
         "keep the scheme: 'Bearer [REDACTED]'. Keep original header names and do not change the input.",
         r"""
function redactHeaders(headers) {
  const secret = ['authorization', 'cookie', 'set-cookie', 'x-api-key', 'proxy-authorization'];
  const out = {};
  for (const [name, value] of Object.entries(headers)) {
    const n = name.toLowerCase();
    if (!secret.includes(n)) out[name] = value;
    else {
      const m = n === 'authorization' && /^(\S+) \S/.exec(value);
      out[name] = m ? `${m[1]} [REDACTED]` : '[REDACTED]';
    }
  }
  return out;
}""",
         [["redactHeaders({Authorization:'Bearer abc123', Accept:'*/*'})", "{Authorization:'Bearer [REDACTED]', Accept:'*/*'}"],
          ["redactHeaders({COOKIE:'sid=1; a=2'})", "{COOKIE:'[REDACTED]'}"],
          ["redactHeaders({authorization:'tokenonly'})", "{authorization:'[REDACTED]'}"],
          ["redactHeaders({'X-API-Key':'k', 'Set-Cookie':'a=b', 'Proxy-Authorization':'Basic zz'})",
           "{'X-API-Key':'[REDACTED]', 'Set-Cookie':'[REDACTED]', 'Proxy-Authorization':'[REDACTED]'}"],
          ["redactHeaders({})", "{}"],
          ["(()=>{const h={cookie:'x'};redactHeaders(h);return h.cookie;})()", "'x'"]]),
    _lab("036-security-fetch-4", "Security: CORS origin allow list", "isAllowedOrigin", "origin, allowList",
         "Implement isAllowedOrigin(origin, allowList) for a CORS check.\n"
         "An origin is 'scheme://host' with an optional ':port'. Each allow list entry is either an exact origin or a\n"
         "wildcard 'scheme://*.domain', which matches any subdomain (one or more labels) with the same scheme and no\n"
         "port, but not the bare domain. Compare without regard to case. A missing origin or 'null' is never allowed.",
         r"""
function isAllowedOrigin(origin, allowList) {
  if (!origin || origin === 'null') return false;
  const o = origin.toLowerCase();
  return allowList.some(entry => {
    const e = entry.toLowerCase();
    const at = e.indexOf('://*.');
    if (at < 0) return o === e;
    const scheme = e.slice(0, at + 3), suffix = e.slice(at + 4);
    if (!o.startsWith(scheme) || !o.endsWith(suffix)) return false;
    return /^[a-z0-9-]+(\.[a-z0-9-]+)*$/.test(o.slice(scheme.length, o.length - suffix.length));
  });
}""",
         [["isAllowedOrigin('https://app.example.com', ['https://*.example.com'])", "true"],
          ["isAllowedOrigin('https://example.com', ['https://*.example.com'])", "false"],
          ["isAllowedOrigin('https://evilexample.com', ['https://*.example.com'])", "false"],
          ["isAllowedOrigin('http://a.example.com', ['https://*.example.com'])", "false"],
          ["isAllowedOrigin('https://evil.com/.example.com', ['https://*.example.com'])", "false"],
          ["isAllowedOrigin('HTTPS://Shop.io', ['https://shop.io'])", "true"],
          ["isAllowedOrigin('null', ['null'])", "false"],
          ["isAllowedOrigin('http://localhost:3000', ['http://localhost'])", "false"],
          ["isAllowedOrigin('https://a.b.example.com', ['https://*.example.com'])", "true"]]),
    _lab("046-security-fetch-5", "Security: build API URLs with encoded parameters", "buildApiUrl", "base, segments, query",
         "Implement buildApiUrl(base, segments, query) without letting values change the URL structure.\n"
         "Remove trailing slashes from base, then append each segment with encodeURIComponent after a '/'. A segment\n"
         "equal to '', '.' or '..' throws Error('bad segment'). Append query keys in sorted order, encoding names and\n"
         "values; skip null and undefined values and repeat the key for each element of an array. Add '?' only if at\n"
         "least one pair is written. query may be omitted.",
         r"""
function buildApiUrl(base, segments, query = {}) {
  let url = base.replace(/\/+$/, '');
  for (const s of segments) {
    const text = String(s);
    if (text === '' || text === '.' || text === '..') throw new Error('bad segment');
    url += '/' + encodeURIComponent(text);
  }
  const pairs = [];
  for (const k of Object.keys(query).sort()) {
    for (const v of [].concat(query[k])) {
      if (v !== null && v !== undefined) pairs.push(encodeURIComponent(k) + '=' + encodeURIComponent(v));
    }
  }
  return pairs.length ? url + '?' + pairs.join('&') : url;
}""",
         [["buildApiUrl('https://api.x.io/v1/', ['users', 42], {q:'a b', page:2})", "'https://api.x.io/v1/users/42?page=2&q=a%20b'"],
          ["buildApiUrl('https://h', ['files', 'a/b?c'])", "'https://h/files/a%2Fb%3Fc'"],
          [_err("buildApiUrl('https://h', ['..', 'admin'])"), "'bad segment'"],
          ["buildApiUrl('https://h//', [], {a:null, b:undefined})", "'https://h'"],
          ["buildApiUrl('https://h', ['s'], {tag:['x','y'], 'a&b':'1=2'})", "'https://h/s?a%26b=1%3D2&tag=x&tag=y'"],
          ["buildApiUrl('https://h', [0], {n:0})", "'https://h/0?n=0'"]]),
    _lab("056-security-fetch-6", "Security: merge untrusted JSON without prototype pollution", "safeAssign", "target, source",
         "Implement safeAssign(target, source) that deep-copies parsed untrusted JSON into target and returns target.\n"
         "Skip the keys __proto__, constructor and prototype at every depth. Plain objects merge into an existing\n"
         "own plain object of the same key (or a new one); arrays and primitives replace the value, and objects inside\n"
         "arrays are cleaned in the same way.",
         r"""
function safeAssign(target, source) {
  const bad = ['__proto__', 'constructor', 'prototype'];
  const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const clean = v => Array.isArray(v) ? v.map(clean) : isObj(v) ? safeAssign({}, v) : v;
  for (const key of Object.keys(source)) {
    if (bad.includes(key)) continue;
    const v = source[key];
    if (isObj(v)) {
      const own = Object.prototype.hasOwnProperty.call(target, key) && isObj(target[key]);
      target[key] = safeAssign(own ? target[key] : {}, v);
    } else target[key] = clean(v);
  }
  return target;
}""",
         [["safeAssign({a:{x:1}}, JSON.parse('{\"a\":{\"y\":2}}'))", "{a:{x:1,y:2}}"],
          ["(()=>{safeAssign({}, JSON.parse('{\"__proto__\":{\"admin\":true}}'));return ({}).admin === true;})()", "false"],
          ["(()=>{safeAssign({}, JSON.parse('{\"constructor\":{\"prototype\":{\"pwn\":1}}}'));return ({}).pwn === 1;})()", "false"],
          ["Object.keys(safeAssign({}, JSON.parse('{\"prototype\":1,\"ok\":2}')))", "['ok']"],
          ["safeAssign({l:[1,2]}, {l:[3]})", "{l:[3]}"],
          ["Object.keys(safeAssign({}, JSON.parse('{\"l\":[{\"constructor\":1,\"n\":2}]}')).l[0])", "['n']"],
          ["(()=>{const t={};return safeAssign(t,{a:1})===t;})()", "true"]]),
    _lab("066-security-fetch-7", "Security: parse a Cookie header", "parseCookies", "header",
         "Implement parseCookies(header) turning a Cookie request header into an object.\n"
         "Pairs are separated by ';'. Split each at the first '=', trim both sides, strip one pair of surrounding\n"
         "double quotes from the value and decode it with decodeURIComponent, keeping the raw text if decoding fails.\n"
         "Skip pairs without '=' or with an empty name. If a name repeats, the first one wins. A missing header gives {}.",
         r"""
function parseCookies(header) {
  const out = {};
  for (const part of String(header || '').split(';')) {
    const i = part.indexOf('=');
    if (i < 0) continue;
    const name = part.slice(0, i).trim();
    if (!name || Object.prototype.hasOwnProperty.call(out, name)) continue;
    let value = part.slice(i + 1).trim().replace(/^"(.*)"$/, '$1');
    try { value = decodeURIComponent(value); } catch (e) { /* keep raw */ }
    out[name] = value;
  }
  return out;
}""",
         [["parseCookies('sid=abc; theme=dark')", "{sid:'abc', theme:'dark'}"],
          ["parseCookies('')", "{}"], ["parseCookies(undefined)", "{}"],
          ["parseCookies('t=a=b=c')", "{t:'a=b=c'}"],
          ["parseCookies('q=\"x%20y\"; bad=%E0%A4')", "{q:'x y', bad:'%E0%A4'}"],
          ["parseCookies('a=1; flag; =2; a=3')", "{a:'1'}"]]),
    _lab("076-security-fetch-8", "Security: check token claims", "checkClaims", "claims, now, expected",
         "Implement checkClaims(claims, now, expected) validating the claims of an already verified access token.\n"
         "now is in seconds; expected is {issuer, audience}. Return the first failing reason, or 'ok':\n"
         "'issuer' if claims.iss differs; 'audience' if claims.aud (a string or array) does not include the audience;\n"
         "'expired' if claims.exp is not a number or now >= exp; 'not yet valid' if claims.nbf is a number greater\n"
         "than now. Check in that order.",
         r"""
function checkClaims(claims, now, expected) {
  if (claims.iss !== expected.issuer) return 'issuer';
  const aud = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  if (!aud.includes(expected.audience)) return 'audience';
  if (typeof claims.exp !== 'number' || now >= claims.exp) return 'expired';
  if (typeof claims.nbf === 'number' && claims.nbf > now) return 'not yet valid';
  return 'ok';
}""",
         [["checkClaims({iss:'i',aud:'api',exp:200}, 100, {issuer:'i',audience:'api'})", "'ok'"],
          ["checkClaims({iss:'x',aud:'no',exp:1}, 100, {issuer:'i',audience:'api'})", "'issuer'"],
          ["checkClaims({iss:'i',aud:'api-admin',exp:200}, 100, {issuer:'i',audience:'api'})", "'audience'"],
          ["checkClaims({iss:'i',aud:['web','api'],exp:100}, 100, {issuer:'i',audience:'api'})", "'expired'"],
          ["checkClaims({iss:'i',aud:'api'}, 1, {issuer:'i',audience:'api'})", "'expired'"],
          ["checkClaims({iss:'i',aud:'api',exp:500,nbf:101}, 100, {issuer:'i',audience:'api'})", "'not yet valid'"],
          ["checkClaims({iss:'i',aud:['api'],exp:500,nbf:100}, 100, {issuer:'i',audience:'api'})", "'ok'"]]),
    _lab("086-security-fetch-9", "Security: compose a Content-Security-Policy", "buildCsp", "directives",
         "Implement buildCsp(directives) turning an object into a Content-Security-Policy header value.\n"
         "Each entry maps a directive name to an array of sources; write 'name source source' and join directives\n"
         "with '; ' in object order. Quote the keywords self, none, unsafe-inline, unsafe-eval and strict-dynamic,\n"
         "and nonce-... or sha256-... values, with single quotes. Remove repeated sources. A source containing ';',\n"
         "',' or whitespace throws Error('bad source'). An empty array writes 'none'.",
         r"""
function buildCsp(directives) {
  const keywords = ['self', 'none', 'unsafe-inline', 'unsafe-eval', 'strict-dynamic'];
  return Object.entries(directives).map(([name, sources]) => {
    const list = sources.map(s => {
      if (/[;,\s]/.test(s)) throw new Error('bad source');
      return keywords.includes(s) || /^(nonce|sha256)-/.test(s) ? `'${s}'` : s;
    });
    return `${name} ${list.length ? [...new Set(list)].join(' ') : "'none'"}`;
  }).join('; ');
}""",
         [["buildCsp({'default-src':['self'], 'img-src':['self','data:']})", "\"default-src 'self'; img-src 'self' data:\""],
          ["buildCsp({'object-src':[]})", "\"object-src 'none'\""],
          ["buildCsp({'script-src':['nonce-r4nd','sha256-abc=','https://cdn.io']})",
           "\"script-src 'nonce-r4nd' 'sha256-abc=' https://cdn.io\""],
          ["buildCsp({'style-src':['self','unsafe-inline','self']})", "\"style-src 'self' 'unsafe-inline'\""],
          [_err("buildCsp({'img-src':['a.com; script-src *']})"), "'bad source'"],
          ["buildCsp({})", "''"]]),
    _lab("096-security-fetch-10", "Security: sliding window rate limiter", "createRateLimiter", "limit, windowMs",
         "Implement createRateLimiter(limit, windowMs) returning a function allow(key, now).\n"
         "allow returns true if fewer than limit requests were accepted for key in the interval (now - windowMs, now],\n"
         "and records the request; otherwise it returns false and records nothing. Keys are independent. Calls arrive\n"
         "with non-decreasing now.",
         r"""
function createRateLimiter(limit, windowMs) {
  const hits = new Map();
  return function allow(key, now) {
    const recent = (hits.get(key) || []).filter(t => t > now - windowMs);
    const ok = recent.length < limit;
    if (ok) recent.push(now);
    hits.set(key, recent);
    return ok;
  };
}""",
         [["(()=>{const a=createRateLimiter(2,1000);return [a('u',0),a('u',10),a('u',20)];})()", "[true,true,false]"],
          ["(()=>{const a=createRateLimiter(1,100);return [a('u',0),a('u',99),a('u',100)];})()", "[true,false,true]"],
          ["(()=>{const a=createRateLimiter(1,100);return [a('u',0),a('u',50),a('u',101)];})()", "[true,false,true]"],
          ["(()=>{const a=createRateLimiter(1,1000);return [a('x',0),a('y',0),a('x',1)];})()", "[true,true,false]"],
          ["(()=>{const a=createRateLimiter(2,10);return [a('k',0),a('k',8),a('k',11),a('k',12),a('k',18)];})()",
           "[true,true,true,false,true]"],
          ["createRateLimiter(0,10)('u',0)", "false"]]),
]

# operate-async-await (asynchronous behaviour modelled synchronously)
LABS += [
    _lab("013-operate-async-await-2", "Async: drive a generator like await", "runSteps", "genFn, resolve",
         "Implement runSteps(genFn, resolve) that runs a generator the way await works, but synchronously.\n"
         "For each yielded value call resolve(value) and send its result back into the generator. If resolve throws,\n"
         "throw that error into the generator so that its try/catch can handle it. Return the generator's return\n"
         "value; an uncaught error must reach the caller.",
         r"""
function runSteps(genFn, resolve) {
  const gen = genFn();
  let step = gen.next();
  while (!step.done) {
    let value, failed = false;
    try { value = resolve(step.value); }
    catch (e) { value = e; failed = true; }
    step = failed ? gen.throw(value) : gen.next(value);
  }
  return step.value;
}""",
         [["runSteps(function*(){const a=yield 1;const b=yield a+1;return a+b;}, v => v*10)", "120"],
          ["runSteps(function*(){return 'now';}, v => v)", "'now'"],
          ["runSteps(function*(){try{yield 'x';}catch(e){return 'caught '+e.message;}}, ()=>{throw new Error('net')})",
           "'caught net'"],
          [_err("runSteps(function*(){yield 1;}, ()=>{throw new Error('boom')})"), "'boom'"],
          ["runSteps(function*(){let s=0;for(const n of [1,2,3]){s+=yield n;}return s;}, v => v*v)", "14"],
          ["runSteps(function*(){try{yield 'bad';}catch(e){}return yield 'good';}, v => {if(v==='bad')throw new Error(v);return v;})",
           "'good'"]]),
    _lab("023-operate-async-await-3", "Async: predict console output order", "executionOrder", "tasks",
         "Implement executionOrder(tasks) modelling the JavaScript event loop.\n"
         "tasks is an array of {type, label, then} where type is 'sync', 'micro' or 'macro' and then is an optional\n"
         "array of the same shape scheduled when that task runs. First run the given list: sync items run immediately\n"
         "in order, micro and macro items are queued. Then repeat: drain all microtasks, run one macrotask, and so on.\n"
         "A 'sync' child runs at once, inside its parent. Return the labels in execution order.",
         r"""
function executionOrder(tasks) {
  const out = [], micro = [], macro = [];
  const run = t => { out.push(t.label); (t.then || []).forEach(schedule); };
  const schedule = t => {
    if (t.type === 'sync') run(t);
    else (t.type === 'micro' ? micro : macro).push(t);
  };
  tasks.forEach(schedule);
  while (micro.length || macro.length) {
    if (micro.length) run(micro.shift());
    else run(macro.shift());
  }
  return out;
}""",
         [["executionOrder([{type:'macro',label:'timeout'},{type:'micro',label:'promise'},{type:'sync',label:'log'}])",
           "['log','promise','timeout']"],
          ["executionOrder([])", "[]"],
          ["executionOrder([{type:'macro',label:'t1',then:[{type:'micro',label:'p'}]},{type:'macro',label:'t2'}])",
           "['t1','p','t2']"],
          ["executionOrder([{type:'micro',label:'a',then:[{type:'micro',label:'c'}]},{type:'micro',label:'b'},{type:'macro',label:'m'}])",
           "['a','b','c','m']"],
          ["executionOrder([{type:'micro',label:'p',then:[{type:'sync',label:'inside'},{type:'macro',label:'later'}]},{type:'macro',label:'first'}])",
           "['p','inside','first','later']"]]),
    _lab("033-operate-async-await-4", "Async: summarize settled requests", "summarizeSettled", "results",
         "Implement summarizeSettled(results) for the output of Promise.allSettled.\n"
         "results holds {status:'fulfilled', value} or {status:'rejected', reason}. Return {ok, errors, allOk}:\n"
         "ok is the fulfilled values in order; errors is an array of {index, message} for rejections, where message\n"
         "is reason.message when reason has a string message and String(reason) otherwise; allOk is true when there\n"
         "are no rejections.",
         r"""
function summarizeSettled(results) {
  const ok = [], errors = [];
  results.forEach((r, index) => {
    if (r.status === 'fulfilled') ok.push(r.value);
    else {
      const x = r.reason;
      errors.push({ index, message: x && typeof x.message === 'string' ? x.message : String(x) });
    }
  });
  return { ok, errors, allOk: errors.length === 0 };
}""",
         [["summarizeSettled([{status:'fulfilled',value:1},{status:'rejected',reason:new Error('404')}])",
           "{ok:[1], errors:[{index:1,message:'404'}], allOk:false}"],
          ["summarizeSettled([])", "{ok:[], errors:[], allOk:true}"],
          ["summarizeSettled([{status:'rejected',reason:'timeout'}]).errors", "[{index:0,message:'timeout'}]"],
          ["summarizeSettled([{status:'rejected',reason:null}]).errors", "[{index:0,message:'null'}]"],
          ["summarizeSettled([{status:'fulfilled',value:0},{status:'fulfilled',value:null}])",
           "{ok:[0,null], errors:[], allOk:true}"]]),
    _lab("043-operate-async-await-5", "Async: schedule with a concurrency limit", "scheduleJobs", "durations, limit",
         "Implement scheduleJobs(durations, limit) simulating a promise pool that runs at most limit jobs at once.\n"
         "Jobs start in array order; as soon as a slot is free the next job starts. Return {finishOrder, totalTime}:\n"
         "finishOrder lists job indexes by finish time (ties: lower index first) and totalTime is when the last job\n"
         "ends. limit below 1 throws Error('bad limit'). No jobs gives [] and 0.",
         r"""
function scheduleJobs(durations, limit) {
  if (limit < 1) throw new Error('bad limit');
  const slots = new Array(limit).fill(0);
  const ends = durations.map((d, index) => {
    const slot = slots.indexOf(Math.min(...slots));
    slots[slot] += d;
    return { index, end: slots[slot] };
  });
  ends.sort((a, b) => a.end - b.end || a.index - b.index);
  return { finishOrder: ends.map(e => e.index), totalTime: ends.length ? ends[ends.length - 1].end : 0 };
}""",
         [["scheduleJobs([30,10,20,5], 2)", "{finishOrder:[1,0,2,3], totalTime:35}"],
          ["scheduleJobs([5,5,5], 1)", "{finishOrder:[0,1,2], totalTime:15}"],
          ["scheduleJobs([9,1,5], 10)", "{finishOrder:[1,2,0], totalTime:9}"],
          ["scheduleJobs([], 3)", "{finishOrder:[], totalTime:0}"],
          [_err("scheduleJobs([1], 0)"), "'bad limit'"],
          ["scheduleJobs([10,2,2,2], 2)", "{finishOrder:[1,2,3,0], totalTime:10}"]]),
    _lab("053-operate-async-await-6", "Async: plan retry delays with backoff", "backoffSchedule", "options",
         "Implement backoffSchedule(options) returning the delays (ms) to wait between request retries.\n"
         "options is {retries, baseMs, maxMs, deadlineMs}. Delay i (from 0) is baseMs * 2^i capped at maxMs.\n"
         "deadlineMs is optional: stop before a delay that would push the total waiting time above it (equal is\n"
         "allowed). retries of 0 gives [].",
         r"""
function backoffSchedule({ retries, baseMs, maxMs, deadlineMs = Infinity }) {
  const out = [];
  let total = 0;
  for (let i = 0; i < retries; i++) {
    const d = Math.min(maxMs, baseMs * 2 ** i);
    if (total + d > deadlineMs) break;
    total += d;
    out.push(d);
  }
  return out;
}""",
         [["backoffSchedule({retries:4, baseMs:100, maxMs:1000})", "[100,200,400,800]"],
          ["backoffSchedule({retries:5, baseMs:500, maxMs:1500})", "[500,1000,1500,1500,1500]"],
          ["backoffSchedule({retries:0, baseMs:1, maxMs:1})", "[]"],
          ["backoffSchedule({retries:10, baseMs:100, maxMs:9999, deadlineMs:700})", "[100,200,400]"],
          ["backoffSchedule({retries:3, baseMs:100, maxMs:9999, deadlineMs:50})", "[]"],
          ["backoffSchedule({retries:3, baseMs:100, maxMs:100, deadlineMs:0})", "[]"]]),
    _lab("063-operate-async-await-7", "Async: ignore stale responses", "createLatestOnly", "",
         "Implement createLatestOnly() to stop an old, slow response from overwriting a newer one.\n"
         "It returns {begin(), accept(id, data), value()}. begin() returns a new increasing id starting at 1.\n"
         "accept stores data and returns true only if id is the most recently begun request and it has not already\n"
         "been accepted; otherwise it returns false. value() returns the stored data, or null before any accept.",
         r"""
function createLatestOnly() {
  let last = 0, done = 0, data = null;
  return {
    begin: () => ++last,
    accept(id, next) {
      if (id !== last || id === done || id === 0) return false;
      done = id;
      data = next;
      return true;
    },
    value: () => data,
  };
}""",
         [["(()=>{const s=createLatestOnly();const a=s.begin(),b=s.begin();return [s.accept(b,'new'),s.accept(a,'old'),s.value()];})()",
           "[true,false,'new']"],
          ["createLatestOnly().value()", "null"],
          ["(()=>{const s=createLatestOnly();const a=s.begin();s.begin();return [s.accept(a,'x'),s.value()];})()", "[false,null]"],
          ["(()=>{const s=createLatestOnly();const a=s.begin();return [s.accept(a,1),s.accept(a,2),s.value()];})()", "[true,false,1]"],
          ["(()=>{const s=createLatestOnly();return [s.begin(),s.begin(),s.accept(0,'z')];})()", "[1,2,false]"],
          ["(()=>{const s=createLatestOnly();s.accept(s.begin(),'a');s.begin();return s.value();})()", "'a'"]]),
    _lab("073-operate-async-await-8", "Async: share in-flight requests", "createDeduper", "start",
         "Implement createDeduper(start) so that identical requests share one in-flight handle.\n"
         "It returns {get(key), settle(key)}. get(key) returns the handle already pending for key, or calls\n"
         "start(key), stores and returns its result. settle(key) marks that request finished so the next get starts a\n"
         "new one; it returns true if something was pending, else false. If start throws, nothing is stored.",
         r"""
function createDeduper(start) {
  const pending = new Map();
  return {
    get(key) {
      if (!pending.has(key)) pending.set(key, start(key));
      return pending.get(key);
    },
    settle: key => pending.delete(key),
  };
}""",
         [["(()=>{let n=0;const d=createDeduper(k=>({k,n:++n}));return [d.get('a')===d.get('a'),n];})()", "[true,1]"],
          ["(()=>{let n=0;const d=createDeduper(()=>++n);const a=d.get('x');d.settle('x');return [a,d.get('x')];})()", "[1,2]"],
          ["createDeduper(()=>1).settle('none')", "false"],
          ["(()=>{const d=createDeduper(k=>k+'!');return [d.get('a'),d.get('b'),d.settle('a'),d.settle('a')];})()",
           "['a!','b!',true,false]"],
          ["(()=>{let n=0;const d=createDeduper(()=>{if(++n===1)throw new Error('x');return n;});try{d.get('k');}catch(e){}return d.get('k');})()",
           "2"],
          ["(()=>{let n=0;const d=createDeduper(()=>{n++;return 0;});d.get('z');d.get('z');return n;})()", "1"]]),
    _lab("083-operate-async-await-9", "Async: follow cursor pagination", "collectPages", "fetchPage, maxPages",
         "Implement collectPages(fetchPage, maxPages) gathering all items from a cursor-paginated API.\n"
         "fetchPage(cursor) returns {items, next}. The first call uses cursor null; keep going while next is neither\n"
         "null nor undefined. Return all items in order. If more than maxPages calls would be needed, throw\n"
         "Error('too many pages'). A cursor that was already used throws Error('cursor loop').",
         r"""
function collectPages(fetchPage, maxPages) {
  const out = [], seen = new Set();
  let cursor = null, calls = 0;
  do {
    if (seen.has(cursor)) throw new Error('cursor loop');
    if (calls++ >= maxPages) throw new Error('too many pages');
    seen.add(cursor);
    const page = fetchPage(cursor);
    out.push(...page.items);
    cursor = page.next;
  } while (cursor !== null && cursor !== undefined);
  return out;
}""",
         [["collectPages(c => c === null ? {items:[1,2], next:'b'} : {items:[3], next:null}, 5)", "[1,2,3]"],
          ["collectPages(() => ({items:[]}), 1)", "[]"],
          ["collectPages(c => c === null ? {items:['a'], next:0} : {items:['b']}, 2)", "['a','b']"],
          [_err("collectPages(c => ({items:[], next:(c||0)+1}), 3)"), "'too many pages'"],
          [_err("collectPages(() => ({items:[1], next:'same'}), 10)"), "'cursor loop'"],
          ["(()=>{let n=0;try{collectPages(c=>{n++;return {items:[],next:(c||0)+1};},3);}catch(e){}return n;})()", "3"]]),
    _lab("093-operate-async-await-10", "Async: circuit breaker states", "createBreaker", "maxFailures, cooldownMs",
         "Implement createBreaker(maxFailures, cooldownMs) returning call(fn, now).\n"
         "While closed, call runs fn and returns its result; errors are rethrown and counted, and a success resets the\n"
         "count. After maxFailures consecutive failures the circuit opens: calls before openedAt + cooldownMs throw\n"
         "Error('circuit open') without running fn. At or after that time one trial runs: success closes the circuit,\n"
         "failure reopens it from that moment.",
         r"""
function createBreaker(maxFailures, cooldownMs) {
  let failures = 0, openedAt = null;
  return function call(fn, now) {
    if (openedAt !== null && now < openedAt + cooldownMs) throw new Error('circuit open');
    try {
      const value = fn();
      failures = 0;
      openedAt = null;
      return value;
    } catch (e) {
      failures++;
      if (openedAt !== null || failures >= maxFailures) openedAt = now;
      throw e;
    }
  };
}""",
         [["(()=>{const c=createBreaker(2,100),bad=()=>{throw new Error('down')},out=[];for(const t of [0,1,2]){try{c(bad,t);}catch(e){out.push(e.message);}}return out;})()",
           "['down','down','circuit open']"],
          ["createBreaker(1,10)(()=>7, 0)", "7"],
          ["(()=>{const c=createBreaker(1,100);try{c(()=>{throw new Error('x')},0);}catch(e){}return [c(()=>'up',100),c(()=>'still',101)];})()",
           "['up','still']"],
          ["(()=>{const c=createBreaker(2,100),bad=()=>{throw new Error('e')},out=[];const go=(f,t)=>{try{out.push(c(f,t));}catch(e){out.push(e.message);}};go(bad,0);go(()=>1,1);go(bad,2);go(()=>2,3);return out;})()",
           "['e',1,'e',2]"],
          ["(()=>{const c=createBreaker(2,100),bad=()=>{throw new Error('e')},out=[];const go=t=>{try{c(bad,t);}catch(e){out.push(e.message);}};go(0);go(0);go(150);go(200);go(250);return out;})()",
           "['e','e','e','circuit open','e']"],
          ["(()=>{const c=createBreaker(1,50);let n=0;try{c(()=>{throw new Error('e')},0);}catch(e){}try{c(()=>n++,49);}catch(e){}return n;})()",
           "0"]]),
]

# integration-performance
LABS += [
    _lab("020-integration-performance-2", "Performance: least recently used cache", "createLru", "capacity",
         "Implement createLru(capacity) returning {get(key), set(key, value), keys()} with O(1) get and set.\n"
         "get returns the value or null and marks the key as most recently used. set stores or replaces the value,\n"
         "marks it most recent, and evicts the least recently used key when the size would exceed capacity.\n"
         "keys() lists keys from least to most recently used.",
         r"""
function createLru(capacity) {
  const map = new Map();
  return {
    get(key) {
      if (!map.has(key)) return null;
      const v = map.get(key);
      map.delete(key);
      map.set(key, v);
      return v;
    },
    set(key, value) {
      map.delete(key);
      map.set(key, value);
      if (map.size > capacity) map.delete(map.keys().next().value);
    },
    keys: () => [...map.keys()],
  };
}""",
         [["(()=>{const c=createLru(2);c.set('a',1);c.set('b',2);c.get('a');c.set('c',3);return c.keys();})()", "['a','c']"],
          ["createLru(1).get('x')", "null"],
          ["(()=>{const c=createLru(2);c.set('a',1);c.set('b',2);c.set('a',9);return [c.keys(),c.get('a')];})()", "[['b','a'],9]"],
          ["(()=>{const c=createLru(1);c.set('a',1);c.set('b',2);return [c.get('a'),c.get('b')];})()", "[null,2]"],
          ["(()=>{const c=createLru(2);c.set('z',0);return c.get('z');})()", "0"],
          ["(()=>{const c=createLru(0);c.set('a',1);return c.keys();})()", "[]"]]),
    _lab("030-integration-performance-3", "Performance: join orders to customers", "joinOrders", "customers, orders",
         "Implement joinOrders(customers, orders) as an efficient left join of orders to customers.\n"
         "customers are {id, name}; orders are {id, customerId}. Return one {orderId, customer} per order, in order\n"
         "of orders, where customer is the name or null when unknown. It must stay fast for 50,000 of each: build a\n"
         "lookup instead of searching the customer list for every order.",
         r"""
function joinOrders(customers, orders) {
  const names = new Map(customers.map(c => [c.id, c.name]));
  return orders.map(o => ({ orderId: o.id, customer: names.has(o.customerId) ? names.get(o.customerId) : null }));
}""",
         [["joinOrders([{id:1,name:'Ann'}], [{id:'o1',customerId:1},{id:'o2',customerId:2}])",
           "[{orderId:'o1',customer:'Ann'},{orderId:'o2',customer:null}]"],
          ["joinOrders([], [])", "[]"],
          ["joinOrders([{id:'1',name:'S'}], [{id:1,customerId:1}])", "[{orderId:1,customer:null}]"],
          ["joinOrders([{id:2,name:'B'},{id:1,name:''}], [{id:5,customerId:1}])", "[{orderId:5,customer:''}]"],
          ["(()=>{let reads=0;const cs=Array.from({length:2000},(_,i)=>({get id(){reads++;return i;},name:'n'+i}));const os=Array.from({length:2000},(_,i)=>({id:i,customerId:1999-i}));const r=joinOrders(cs,os);return [r[0].customer, reads<=10000];})()",
           "['n1999',true]"]]),
    _lab("040-integration-performance-4", "Performance: top K without a full result", "topK", "items, k",
         "Implement topK(items, k) returning the names of the k highest scoring items.\n"
         "items are {name, score}. Order by score descending, ties by name ascending. If k is larger than the list,\n"
         "return all names; k of 0 or less gives []. Do not change the input array.",
         r"""
function topK(items, k) {
  return [...items]
    .sort((a, b) => b.score - a.score || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))
    .slice(0, Math.max(0, k))
    .map(i => i.name);
}""",
         [["topK([{name:'a',score:5},{name:'b',score:50},{name:'c',score:9}], 2)", "['b','c']"],
          ["topK([{name:'z',score:1},{name:'a',score:1}], 1)", "['a']"],
          ["topK([], 3)", "[]"], ["topK([{name:'a',score:1}], 0)", "[]"], ["topK([{name:'a',score:1}], -1)", "[]"],
          ["topK([{name:'n',score:-2},{name:'m',score:-1}], 9)", "['m','n']"],
          ["(()=>{const a=[{name:'x',score:1},{name:'y',score:2}];topK(a,1);return a[0].name;})()", "'x'"]]),
    _lab("050-integration-performance-5", "Performance: merge busy time intervals", "mergeIntervals", "intervals",
         "Implement mergeIntervals(intervals) that merges overlapping or touching [start, end] pairs.\n"
         "The input is in any order with start <= end. Return new pairs sorted by start. Do not change the input\n"
         "array or its pairs.",
         r"""
function mergeIntervals(intervals) {
  const out = [];
  for (const [s, e] of [...intervals].sort((a, b) => a[0] - b[0])) {
    const last = out[out.length - 1];
    if (last && s <= last[1]) last[1] = Math.max(last[1], e);
    else out.push([s, e]);
  }
  return out;
}""",
         [["mergeIntervals([[8,10],[1,3],[2,6]])", "[[1,6],[8,10]]"], ["mergeIntervals([])", "[]"],
          ["mergeIntervals([[1,2],[2,3]])", "[[1,3]]"], ["mergeIntervals([[1,10],[2,3],[4,5]])", "[[1,10]]"],
          ["mergeIntervals([[10,20],[2,3]])", "[[2,3],[10,20]]"],
          ["(()=>{const a=[[1,2],[2,9]];mergeIntervals(a);return a;})()", "[[1,2],[2,9]]"]]),
    _lab("060-integration-performance-6", "Performance: rolling average in one pass", "movingAverage", "values, size",
         "Implement movingAverage(values, size) returning the average of every full window of size values.\n"
         "Keep a running sum so the work does not grow with size. Round each average to 2 decimals. Return [] when\n"
         "size is larger than the list; a size below 1 throws Error('bad size').",
         r"""
function movingAverage(values, size) {
  if (size < 1) throw new Error('bad size');
  const out = [];
  let sum = 0;
  for (let i = 0; i < values.length; i++) {
    sum += values[i];
    if (i >= size) sum -= values[i - size];
    if (i >= size - 1) out.push(Math.round((sum / size) * 100) / 100);
  }
  return out;
}""",
         [["movingAverage([1,2,3,4,5], 2)", "[1.5,2.5,3.5,4.5]"], ["movingAverage([10,20,40], 3)", "[23.33]"],
          ["movingAverage([1,2], 3)", "[]"], ["movingAverage([4,8], 1)", "[4,8]"],
          [_err("movingAverage([1], 0)"), "'bad size'"], ["movingAverage([-3,3,-3,9], 2)", "[0,0,3]"]]),
    _lab("070-integration-performance-7", "Performance: batch writes by count and size", "batchBySize", "records, maxCount, maxBytes",
         "Implement batchBySize(records, maxCount, maxBytes) grouping records for a bulk API.\n"
         "records are {id, bytes}. Keep input order and put each record into the current batch unless that would\n"
         "exceed maxCount records or maxBytes total (equal is allowed). Return an array of id arrays. A single record\n"
         "larger than maxBytes throws Error('too large: ' + id).",
         r"""
function batchBySize(records, maxCount, maxBytes) {
  const out = [];
  let batch = [], size = 0;
  for (const r of records) {
    if (r.bytes > maxBytes) throw new Error('too large: ' + r.id);
    if (batch.length && (batch.length >= maxCount || size + r.bytes > maxBytes)) {
      out.push(batch);
      batch = [];
      size = 0;
    }
    batch.push(r.id);
    size += r.bytes;
  }
  if (batch.length) out.push(batch);
  return out;
}""",
         [["batchBySize([{id:'a',bytes:40},{id:'b',bytes:60},{id:'c',bytes:10}], 10, 100)", "[['a','b'],['c']]"],
          ["batchBySize([{id:1,bytes:1},{id:2,bytes:1},{id:3,bytes:1}], 2, 100)", "[[1,2],[3]]"],
          ["batchBySize([], 5, 5)", "[]"],
          ["batchBySize([{id:'x',bytes:100},{id:'y',bytes:100}], 5, 100)", "[['x'],['y']]"],
          [_err("batchBySize([{id:'big',bytes:101}], 5, 100)"), "'too large: big'"],
          ["batchBySize([{id:'a',bytes:9},{id:'b',bytes:2},{id:'c',bytes:8}], 9, 10)", "[['a'],['b','c']]"]]),
    _lab("080-integration-performance-8", "Performance: merge sorted event streams", "mergeStreams", "streams",
         "Implement mergeStreams(streams) merging several already sorted event arrays into one.\n"
         "Each event is {ts, id}. The result is ordered by ts; events with equal ts are ordered by stream index, then\n"
         "by position in their stream. An id already emitted (the same event delivered by two sources) is skipped.\n"
         "Do not change the input arrays.",
         r"""
function mergeStreams(streams) {
  const pos = streams.map(() => 0), seen = new Set(), out = [];
  for (;;) {
    let pick = -1;
    streams.forEach((s, i) => {
      if (pos[i] < s.length && (pick < 0 || s[pos[i]].ts < streams[pick][pos[pick]].ts)) pick = i;
    });
    if (pick < 0) return out;
    const event = streams[pick][pos[pick]++];
    if (!seen.has(event.id)) { seen.add(event.id); out.push(event); }
  }
}""",
         [["mergeStreams([[{ts:1,id:'a'},{ts:5,id:'c'}], [{ts:3,id:'b'}]]).map(e=>e.id)", "['a','b','c']"],
          ["mergeStreams([])", "[]"], ["mergeStreams([[],[]])", "[]"],
          ["mergeStreams([[{ts:2,id:'x'}], [{ts:2,id:'y'}]]).map(e=>e.id)", "['x','y']"],
          ["mergeStreams([[{ts:1,id:'a'},{ts:2,id:'b'}], [{ts:1,id:'a'},{ts:3,id:'c'}]]).map(e=>e.id)", "['a','b','c']"],
          ["(()=>{const s=[[{ts:1,id:'a'}]];mergeStreams(s);return s[0].length;})()", "1"]]),
    _lab("090-integration-performance-9", "Performance: prefix autocomplete index", "buildAutocomplete", "words",
         "Implement buildAutocomplete(words) returning suggest(prefix, limit).\n"
         "Matching ignores case; suggestions are returned with their original spelling, sorted by their lower case\n"
         "form, without repeats that differ only in case (keep the first given). limit defaults to 5. An empty prefix\n"
         "matches everything. Do the sorting once when the index is built.",
         r"""
function buildAutocomplete(words) {
  const byLower = new Map();
  for (const w of words) if (!byLower.has(w.toLowerCase())) byLower.set(w.toLowerCase(), w);
  const keys = [...byLower.keys()].sort();
  return function suggest(prefix, limit = 5) {
    const p = prefix.toLowerCase();
    let lo = 0, hi = keys.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (keys[mid] < p) lo = mid + 1;
      else hi = mid;
    }
    const out = [];
    while (lo < keys.length && out.length < limit && keys[lo].startsWith(p)) out.push(byLower.get(keys[lo++]));
    return out;
  };
}""",
         [["buildAutocomplete(['Node','npm','nginx','Redis'])('n')", "['nginx','Node','npm']"],
          ["buildAutocomplete(['Node','npm'])('NO')", "['Node']"],
          ["buildAutocomplete(['a','b'])('z')", "[]"],
          ["buildAutocomplete(['f','e','d','c','b','a'])('')", "['a','b','c','d','e']"],
          ["buildAutocomplete(['Git','git','GIT','gist'])('gi', 10)", "['gist','Git']"],
          ["buildAutocomplete(['aa','ab','ac'])('a', 2)", "['aa','ab']"]]),
    _lab("100-integration-performance-10", "Performance: constant time range totals", "createRangeSum", "values",
         "Implement createRangeSum(values) returning sum(from, to) for totals over index ranges.\n"
         "Precompute prefix totals once so that every query is O(1). sum includes both ends. Indexes are clamped to\n"
         "the array; if from is greater than to after clamping, or the array is empty, return 0. Changing the\n"
         "original array afterwards must not affect results.",
         r"""
function createRangeSum(values) {
  const prefix = [0];
  for (const v of values) prefix.push(prefix[prefix.length - 1] + v);
  return function sum(from, to) {
    const a = Math.max(0, from), b = Math.min(prefix.length - 2, to);
    return a > b ? 0 : prefix[b + 1] - prefix[a];
  };
}""",
         [["createRangeSum([3,1,4,1,5])(1,3)", "6"], ["createRangeSum([3,1,4])(0,0)", "3"],
          ["createRangeSum([])(0,5)", "0"], ["createRangeSum([1,2,3])(-10,10)", "6"],
          ["createRangeSum([1,2,3])(2,1)", "0"], ["createRangeSum([1,2,3])(5,9)", "0"],
          ["(()=>{const a=[1,2];const s=createRangeSum(a);a[0]=100;return s(0,1);})()", "3"]]),
]

# backup-forms
LABS += [
    _lab("019-backup-forms-2", "Forms: password policy feedback", "passwordIssues", "password, username",
         "Implement passwordIssues(password, username) returning the list of rules a new password breaks.\n"
         "Check in this order and add each message: 'too short' (fewer than 12 characters), 'needs a digit',\n"
         "'needs upper and lower case', 'contains username' (ignoring case; skip when username is empty or missing),\n"
         "'repeated characters' (the same character 4 or more times in a row). A good password gives [].",
         r"""
function passwordIssues(password, username) {
  const out = [];
  if (password.length < 12) out.push('too short');
  if (!/\d/.test(password)) out.push('needs a digit');
  if (!/[a-z]/.test(password) || !/[A-Z]/.test(password)) out.push('needs upper and lower case');
  if (username && password.toLowerCase().includes(username.toLowerCase())) out.push('contains username');
  if (/(.)\1{3}/.test(password)) out.push('repeated characters');
  return out;
}""",
         [["passwordIssues('Tr1cky-Horse-9', 'ann')", "[]"],
          ["passwordIssues('abc', 'ann')", "['too short','needs a digit','needs upper and lower case']"],
          ["passwordIssues('xxANNxx12345', 'ann')", "['contains username']"],
          ["passwordIssues('Aaaaaaaaaaa1', '')", "['repeated characters']"],
          ["passwordIssues('Abbbb1cdefgh')", "['repeated characters']"],
          ["passwordIssues('ALLCAPS12345', 'z')", "['needs upper and lower case']"],
          ["passwordIssues('Abbb1cdefghi', null)", "[]"]]),
    _lab("029-backup-forms-3", "Forms: fix the date field validator", "isValidDate", "",
         "Fix isValidDate(text) so that only real calendar dates in YYYY-MM-DD form are accepted.\n"
         "Require exactly four digits, two digits and two digits separated by '-'. The month must be 1-12 and the day\n"
         "must exist in that month, including the leap year rules (divisible by 4, except centuries not divisible\n"
         "by 400). Return true or false.",
         r"""
function isValidDate(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  if (!m) return false;
  const [y, mo, d] = m.slice(1).map(Number);
  const leap = (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0;
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return mo >= 1 && mo <= 12 && d >= 1 && d <= days[mo - 1];
}""",
         [["isValidDate('2025-02-28')", "true"], ["isValidDate('2025-02-29')", "false"],
          ["isValidDate('2024-02-29')", "true"], ["isValidDate('1900-02-29')", "false"],
          ["isValidDate('2000-02-29')", "true"], ["isValidDate('2025-04-31')", "false"],
          ["isValidDate('2025-13-01')", "false"], ["isValidDate('2025-1-5')", "false"],
          ["isValidDate('2025-01-00')", "false"], ["isValidDate(' 2025-01-01')", "false"]],
         starter="""function isValidDate(text) {
  return !isNaN(Date.parse(text));
}
"""),
    _lab("039-backup-forms-4", "Forms: normalize phone numbers", "normalizePhone", "input, countryCode",
         "Implement normalizePhone(input, countryCode) converting a typed phone number to +<digits> form.\n"
         "Ignore spaces, dots, dashes and parentheses. A number starting with '+' keeps its own country code; one\n"
         "starting with '00' has the 00 replaced by '+'; otherwise drop one leading '0' and prefix '+' + countryCode.\n"
         "Return null if any other character remains or the digit count after '+' is not between 8 and 15.",
         r"""
function normalizePhone(input, countryCode) {
  let s = input.replace(/[\s.()-]/g, '');
  if (s.startsWith('00')) s = '+' + s.slice(2);
  else if (!s.startsWith('+')) s = '+' + countryCode + s.replace(/^0/, '');
  return /^\+\d{8,15}$/.test(s) ? s : null;
}""",
         [["normalizePhone('(020) 7946-0958', '44')", "'+442079460958'"],
          ["normalizePhone('+1 415.555.0100', '44')", "'+14155550100'"],
          ["normalizePhone('0049 30 123456', '1')", "'+4930123456'"],
          ["normalizePhone('call me', '1')", "null"], ["normalizePhone('12345', '1')", "null"],
          ["normalizePhone('+1234567890123456', '1')", "null"], ["normalizePhone('98765 43210', '91')", "'+919876543210'"],
          ["normalizePhone('12+34567890', '1')", "null"]]),
    _lab("049-backup-forms-5", "Forms: validate fields against a schema", "validateForm", "schema, values",
         "Implement validateForm(schema, values) returning an object of error messages keyed by field name.\n"
         "Each schema entry is {required, minLength, pattern}; all are optional. A value that is missing or blank\n"
         "after trimming gives 'required' when required, and no error otherwise. Then check the trimmed value:\n"
         "'too short' if shorter than minLength, else 'invalid format' if the pattern (a RegExp) does not match.\n"
         "Fields not in the schema are ignored; a valid form gives {}.",
         r"""
function validateForm(schema, values) {
  const errors = {};
  for (const [name, rule] of Object.entries(schema)) {
    const v = String(values[name] ?? '').trim();
    if (!v) { if (rule.required) errors[name] = 'required'; }
    else if (rule.minLength && v.length < rule.minLength) errors[name] = 'too short';
    else if (rule.pattern && !rule.pattern.test(v)) errors[name] = 'invalid format';
  }
  return errors;
}""",
         [["validateForm({name:{required:true}, zip:{pattern:/^\\d{5}$/}}, {name:'  ', zip:'12a45'})",
           "{name:'required', zip:'invalid format'}"],
          ["validateForm({zip:{pattern:/^\\d{5}$/}}, {zip:' 12345 '})", "{}"],
          ["validateForm({nick:{minLength:3}}, {})", "{}"],
          ["validateForm({nick:{minLength:3, pattern:/^\\d+$/}}, {nick:'ab'})", "{nick:'too short'}"],
          ["validateForm({qty:{required:true}}, {qty:0, extra:''})", "{}"],
          ["validateForm({a:{required:true}}, {a:null})", "{a:'required'}"]]),
    _lab("059-backup-forms-6", "Forms: detect unsaved changes", "dirtyFields", "initial, current",
         "Implement dirtyFields(initial, current) listing the form fields a user has actually changed.\n"
         "Compare the union of field names. Treat undefined, null and '' as the same empty value, compare strings\n"
         "after trimming, and compare arrays (multi-select) without regard to order. Other values use ===.\n"
         "Return the names sorted alphabetically.",
         r"""
function dirtyFields(initial, current) {
  const norm = v => {
    if (v === undefined || v === null) return '';
    if (Array.isArray(v)) return JSON.stringify([...v].sort());
    return typeof v === 'string' ? v.trim() : v;
  };
  return [...new Set([...Object.keys(initial), ...Object.keys(current)])]
    .filter(k => norm(initial[k]) !== norm(current[k]))
    .sort();
}""",
         [["dirtyFields({name:'Ann', city:'Oslo'}, {name:'Ann ', city:'Rome'})", "['city']"],
          ["dirtyFields({a:null}, {a:'', b:undefined})", "[]"],
          ["dirtyFields({tags:['x','y']}, {tags:['y','x']})", "[]"],
          ["dirtyFields({tags:['x']}, {tags:['x','x']})", "['tags']"],
          ["dirtyFields({z:false, n:0}, {z:'', n:'0'})", "['n','z']"],
          ["dirtyFields({}, {new:'v'})", "['new']"]]),
    _lab("069-backup-forms-7", "Forms: back up and restore a draft", "restoreDraft", "raw, defaults, version",
         "Implement restoreDraft(raw, defaults, version) reading a saved form draft from storage.\n"
         "raw is a JSON string of {version, fields} (or null). Return a new object starting from defaults, taking a\n"
         "saved field only if defaults has that key and the saved value has the same typeof. Return a copy of\n"
         "defaults when raw is missing, is not valid JSON, is not an object, has another version or has no fields object.",
         r"""
function restoreDraft(raw, defaults, version) {
  const out = { ...defaults };
  let draft;
  try { draft = JSON.parse(raw); } catch (e) { return out; }
  if (!draft || draft.version !== version || !draft.fields || typeof draft.fields !== 'object') return out;
  for (const k of Object.keys(defaults)) {
    if (Object.prototype.hasOwnProperty.call(draft.fields, k) && typeof draft.fields[k] === typeof defaults[k]) {
      out[k] = draft.fields[k];
    }
  }
  return out;
}""",
         [["restoreDraft('{\"version\":2,\"fields\":{\"title\":\"Hi\",\"evil\":1}}', {title:'', count:0}, 2)",
           "{title:'Hi', count:0}"],
          ["restoreDraft(null, {a:'d'}, 1)", "{a:'d'}"],
          ["restoreDraft('{oops', {a:'d'}, 1)", "{a:'d'}"],
          ["restoreDraft('null', {a:'d'}, 1)", "{a:'d'}"],
          ["restoreDraft('{\"version\":1,\"fields\":{\"a\":\"old\"}}', {a:'d'}, 2)", "{a:'d'}"],
          ["restoreDraft('{\"version\":1,\"fields\":{\"n\":\"5\",\"ok\":false}}', {n:1, ok:true}, 1)", "{n:1, ok:false}"],
          ["(()=>{const d={a:'d'};const r=restoreDraft(null,d,1);return r===d;})()", "false"]]),
    _lab("079-backup-forms-8", "Forms: format a card number while typing", "formatCardNumber", "input",
         "Implement formatCardNumber(input) for an input mask.\n"
         "Remove every non-digit. Cards starting with 34 or 37 allow 15 digits grouped 4-6-5; all others allow 16\n"
         "digits grouped in fours. Extra digits are dropped. Join the groups that have digits with single spaces,\n"
         "with no trailing space.",
         r"""
function formatCardNumber(input) {
  let digits = input.replace(/\D/g, '');
  const sizes = /^3[47]/.test(digits) ? [4, 6, 5] : [4, 4, 4, 4];
  const groups = [];
  for (const n of sizes) {
    if (!digits) break;
    groups.push(digits.slice(0, n));
    digits = digits.slice(n);
  }
  return groups.join(' ');
}""",
         [["formatCardNumber('4111-1111 1111x1111')", "'4111 1111 1111 1111'"],
          ["formatCardNumber('371449635398431')", "'3714 496353 98431'"],
          ["formatCardNumber('41111')", "'4111 1'"], ["formatCardNumber('4111')", "'4111'"],
          ["formatCardNumber('')", "''"], ["formatCardNumber('411111111111111199')", "'4111 1111 1111 1111'"],
          ["formatCardNumber('34000000000000099')", "'3400 000000 00000'"]]),
    _lab("089-backup-forms-9", "Forms: parse submitted fields into nested data", "formToObject", "entries",
         "Implement formToObject(entries) turning [name, value] pairs from a form into nested data.\n"
         "'user.name' creates {user:{name}}. A name ending in '[]' collects its values into an array, even a single\n"
         "one. For other repeated names the last value wins. Parts equal to __proto__, constructor or prototype make\n"
         "the whole pair be ignored.",
         r"""
function formToObject(entries) {
  const out = {};
  for (const [name, value] of entries) {
    const list = name.endsWith('[]');
    const parts = (list ? name.slice(0, -2) : name).split('.');
    if (parts.some(p => ['__proto__', 'constructor', 'prototype'].includes(p))) continue;
    const last = parts.pop();
    let node = out;
    for (const p of parts) node = node[p] = node[p] || {};
    if (list) (node[last] = node[last] || []).push(value);
    else node[last] = value;
  }
  return out;
}""",
         [["formToObject([['user.name','Ann'],['user.age','30'],['tag[]','a'],['tag[]','b']])",
           "{user:{name:'Ann', age:'30'}, tag:['a','b']}"],
          ["formToObject([])", "{}"], ["formToObject([['ids[]','1']])", "{ids:['1']}"],
          ["formToObject([['a','1'],['a','2']])", "{a:'2'}"],
          ["formToObject([['a.b.c[]','x']])", "{a:{b:{c:['x']}}}"],
          ["(()=>{const r=formToObject([['__proto__.hacked','1'],['ok','y']]);return [({}).hacked === '1', Object.keys(r)];})()",
           "[false,['ok']]"]]),
    _lab("099-backup-forms-10", "Forms: multi-step wizard navigation", "wizardNext", "",
         "Fix wizardNext(state, action) so a multi-step form cannot skip past invalid steps.\n"
         "state is {step, valid} where valid is an array of booleans, one per step. action is {type:'next'},\n"
         "{type:'back'} or {type:'goto', step}. next advances only if the current step is valid and not last; back\n"
         "goes one step down but not below 0; goto is allowed to any earlier step, or forward only if every step\n"
         "before the target is valid and it is in range. Return a new state, or the same object when nothing changes.",
         r"""
function wizardNext(state, action) {
  const { step, valid } = state;
  let to = step;
  if (action.type === 'next' && valid[step] && step < valid.length - 1) to = step + 1;
  if (action.type === 'back' && step > 0) to = step - 1;
  if (action.type === 'goto') {
    const t = action.step;
    if (t >= 0 && t < valid.length && (t < step || valid.slice(0, t).every(Boolean))) to = t;
  }
  return to === step ? state : { step: to, valid };
}""",
         [["wizardNext({step:0, valid:[true,false,false]}, {type:'next'}).step", "1"],
          ["wizardNext({step:1, valid:[true,false,true]}, {type:'next'}).step", "1"],
          ["wizardNext({step:2, valid:[true,true,true]}, {type:'next'}).step", "2"],
          ["wizardNext({step:0, valid:[true,true]}, {type:'back'}).step", "0"],
          ["wizardNext({step:0, valid:[true,false,true]}, {type:'goto', step:2}).step", "0"],
          ["wizardNext({step:0, valid:[true,true,false]}, {type:'goto', step:2}).step", "2"],
          ["wizardNext({step:2, valid:[false,false,false]}, {type:'goto', step:0}).step", "0"],
          ["wizardNext({step:0, valid:[true,true]}, {type:'goto', step:5}).step", "0"],
          ["(()=>{const s={step:0,valid:[false,true]};return wizardNext(s,{type:'next'})===s;})()", "true"],
          ["(()=>{const s={step:0,valid:[true,true]};wizardNext(s,{type:'next'});return s.step;})()", "0"]],
         starter="""function wizardNext(state, action) {
  if (action.type === 'next') state.step += 1;
  if (action.type === 'back') state.step -= 1;
  if (action.type === 'goto') state.step = action.step;
  return state;
}
"""),
]
