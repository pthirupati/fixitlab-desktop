/* Loads the learner's module fresh for every test, runs the test as an async function and prints one verdict line. */
(function () {
  'use strict';
  var job = __FIXIT_JOB;
  var realProcess = process;
  var realSetTimeout = setTimeout, realClearTimeout = clearTimeout;
  var realSetInterval = setInterval, realClearInterval = clearInterval;
  var vendor = globalThis.__fixitVendor;
  var TEST_MS = 3000;

  var compile = function (code) {
    return vendor.transform(code, { transforms: ['jsx', 'imports'], jsxRuntime: 'automatic', production: true }).code;
  };
  var show = function (v) {
    if (typeof v === 'string') return v;
    if (v instanceof Error) return v.name + ': ' + v.message;
    try { var s = JSON.stringify(v); return s === undefined ? String(v) : s; } catch (e) { return String(v); }
  };
  var deep = function (a, b) {
    if (Object.is(a, b)) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    if (a instanceof Map || a instanceof Set) return b instanceof a.constructor && a.size === b.size && deep(Array.from(a), Array.from(b));
    if (a instanceof Date) return b instanceof Date && a.getTime() === b.getTime();
    var keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every(function (k) {
      return Object.prototype.hasOwnProperty.call(b, k) && deep(a[k], b[k]);
    });
  };
  var assert = function (c, m) { if (!c) throw new Error(m || 'assertion failed'); };
  var eq = function (got, want, label) {
    if (!deep(got, want)) throw new Error((label ? label + ': ' : '') + 'expected ' + show(want) + ' but got ' + show(got));
  };
  var rejects = async function (promise, pattern) {
    try { await (typeof promise === 'function' ? promise() : promise); }
    catch (e) {
      if (pattern && !pattern.test(String(e && (e.code || '') + ' ' + e.message))) throw new Error('wrong error: ' + show(e));
      return e;
    }
    throw new Error('expected an error, but it succeeded');
  };

  var logs = [];
  var logBytes = 0;
  var record = function () {
    if (logBytes > 15000) return;
    var line = Array.prototype.map.call(arguments, show).join(' ');
    logBytes += line.length + 1;
    logs.push(line);
  };

  /* Timers the learner or a test starts are cleared when its test ends. */
  var timers = function () {
    var once = new Set(), every = new Set();
    return {
      setTimeout: function (fn, ms) {
        var args = Array.prototype.slice.call(arguments, 2);
        var id = realSetTimeout(function () { once.delete(id); fn.apply(null, args); }, ms || 0);
        once.add(id);
        return id;
      },
      clearTimeout: function (id) { if (once.delete(id)) realClearTimeout(id); },
      setInterval: function (fn, ms) {
        var args = Array.prototype.slice.call(arguments, 2);
        var id = realSetInterval(function () { fn.apply(null, args); }, ms || 1);
        every.add(id);
        return id;
      },
      clearInterval: function (id) { if (every.delete(id)) realClearInterval(id); },
      clearAll: function () {
        once.forEach(function (id) { realClearTimeout(id); });
        every.forEach(function (id) { realClearInterval(id); });
        once.clear(); every.clear();
      },
    };
  };

  var makeScope = function () {
    var t = timers();
    var consoleShim = { log: record, info: record, warn: record, error: record, debug: record, trace: record, table: record };
    var warnings = [];
    var node = globalThis.__fixitNode(t);
    var processShim = node.process;
    var modules = node.modules;
    var extra = { wait: function (ms) { return new Promise(function (r) { t.setTimeout(r, ms || 0); }); } };
    extra.request = node.request;
    var react = null;
    if (job.framework === 'react') {
      react = globalThis.__fixitReact(t, warnings);
      Object.assign(modules, react.modules);
      Object.assign(extra, react.helpers);
    }
    var require = function (name) {
      var key = String(name).replace(/^node:/, '');
      if (Object.prototype.hasOwnProperty.call(modules, key)) return modules[key];
      var err = new Error("Cannot find module '" + name + "' (not available in FixItLab's sandbox)");
      err.code = 'MODULE_NOT_FOUND';
      throw err;
    };
    return { t: t, console: consoleShim, warnings: warnings, require: require, process: processShim, extra: extra,
      modules: modules, react: react };
  };

  var PARAMS = ['require', 'console', 'process', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'setImmediate'];
  var args = function (s) {
    var immediate = function (fn) {
      var rest = Array.prototype.slice.call(arguments, 1);
      return s.t.setTimeout.apply(null, [fn, 0].concat(rest));
    };
    return [s.require, s.console, s.process, s.t.setTimeout, s.t.clearTimeout, s.t.setInterval, s.t.clearInterval, immediate];
  };

  var runTest = async function (test, userJs) {
    var s = makeScope();
    var previousError = console.error, previousWarn = console.warn;
    if (s.react) {
      // React reports missing keys and similar problems through the global console.
      console.error = console.warn = function () {
        var text = Array.prototype.map.call(arguments, show).join(' ');
        s.warnings.push(text);
        record('Warning: ' + text.slice(0, 300));
      };
    }
    var guard;
    try {
      var work = (async function () {
        var module = { exports: {} };
        new Function(PARAMS.concat('module', 'exports').join(','), userJs)
          .apply(null, args(s).concat(module, module.exports));
        var scope = Object.assign({ assert: assert, eq: eq, rejects: rejects, m: module.exports, App: module.exports.default,
          warnings: s.warnings, logs: logs }, s.extra);
        ['fs', 'path', 'events', 'http', 'stream', 'util', 'crypto'].forEach(function (n) { scope[n] = s.modules[n]; });
        if (s.react) scope.React = s.modules.react;
        var names = Object.keys(scope);
        var testJs = compile('__run = async function () {\n' + test.code + '\n};');
        var fn = new Function(PARAMS.concat(names).join(','), 'var __run;\n' + testJs + '\nreturn __run;')
          .apply(null, args(s).concat(names.map(function (n) { return scope[n]; })));
        await fn();
      })();
      await Promise.race([work, new Promise(function (_, reject) {
        guard = realSetTimeout(function () { reject(new Error('timed out: a promise never settled or a callback was never called')); }, TEST_MS);
      })]);
      return { name: test.name, passed: true, hidden: test.hidden, message: '' };
    } catch (e) {
      return { name: test.name, passed: false, hidden: test.hidden, message: String(e && e.message ? e.message : e).slice(0, 600) };
    } finally {
      realClearTimeout(guard);
      try { if (s.react) s.react.cleanup(); } catch (e) { /* an unmount error must not hide the result */ }
      s.t.clearAll();
      console.error = previousError;
      console.warn = previousWarn;
    }
  };

  var main = async function () {
    if (realProcess.on) {
      // A rejection nobody handles must fail the test that waits for it, not end the whole run.
      realProcess.on('unhandledRejection', function () {});
      realProcess.on('uncaughtException', function (e) { record('Uncaught ' + show(e)); });
    }
    var compileError = null, userJs = '';
    try {
      userJs = compile(job.source);
      new Function(userJs);
    } catch (e) { compileError = String(e && e.message ? e.message : e); }
    var results = [];
    for (var i = 0; i < job.tests.length; i++) {
      var test = job.tests[i];
      results.push(compileError !== null
        ? { name: test.name, passed: false, hidden: test.hidden, message: 'solution failed to load' }
        : await runTest(test, userJs));
    }
    var out = (logs.length ? logs.join('\n') + '\n' : '') + '\n' + job.prefix
      + JSON.stringify({ compile_error: compileError, results: results });
    var done = function () { realProcess.exit(0); };
    realProcess.stdout.write(out, done);
    realSetTimeout(done, 500);
  };
  main();
})();
