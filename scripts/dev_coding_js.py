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
    hints=["A generator pauses at each yield.", "yield* yields the elements of an array one by one.", "Loop while next is not null.", "Fetch inside the loop, after the items of the previous page were consumed."],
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
    hints=["fetch accepts a signal; so does this check.", "Race the check against a promise that rejects on a timer.", "Abort in the timer callback.", "clearTimeout in finally."],
    learn=["AbortController", "Promise.race with cleanup"])





