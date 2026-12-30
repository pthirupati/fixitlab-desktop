/* The parts of Node that labs use, held in memory: files live in a Map and servers listen on a network that never
   leaves this program. The same code runs on Node and on QuickJS, so a lab behaves the same on every computer. */
(function (g) {
  'use strict';
  g.__fixitNode = function (timers) {
    /* An error thrown by a listener is reported, not left as a rejected promise (which would end a QuickJS run). */
    var later = function (fn) {
      Promise.resolve().then(function () {
        try { fn(); } catch (e) { g.console.error('Uncaught ' + (e && e.message ? e.message : e)); }
      });
    };
    var mkerr = function (code, message, extra) { return Object.assign(new Error(code + ': ' + message), { code: code }, extra); };

    /* ---- path (posix) ---- */
    var normalize = function (p) {
      var abs = p.charAt(0) === '/', trail = p.length > 1 && p.charAt(p.length - 1) === '/', out = [];
      p.split('/').forEach(function (part) {
        if (!part || part === '.') return;
        if (part === '..' && out.length && out[out.length - 1] !== '..') out.pop();
        else if (part !== '..' || !abs) out.push(part);
      });
      var s = out.join('/');
      if (!s && !abs) s = '.';
      return (abs ? '/' : '') + s + (trail && s && s !== '.' ? '/' : '');
    };
    var path = {
      sep: '/', delimiter: ':',
      normalize: normalize,
      isAbsolute: function (p) { return String(p).charAt(0) === '/'; },
      join: function () {
        var parts = Array.prototype.filter.call(arguments, function (x) {
          if (typeof x !== 'string') throw new TypeError('The "path" argument must be of type string');
          return x !== '';
        });
        return parts.length ? normalize(parts.join('/')) : '.';
      },
      resolve: function () {
        var out = '';
        for (var i = arguments.length - 1; i >= 0 && out.charAt(0) !== '/'; i--) if (arguments[i]) out = arguments[i] + (out ? '/' + out : '');
        if (out.charAt(0) !== '/') out = '/app' + (out ? '/' + out : '');
        var n = normalize(out);
        return n.length > 1 ? n.replace(/\/$/, '') : n;
      },
      relative: function (from, to) {
        var a = path.resolve(from).split('/').filter(Boolean), b = path.resolve(to).split('/').filter(Boolean), i = 0;
        while (i < a.length && i < b.length && a[i] === b[i]) i++;
        return a.slice(i).map(function () { return '..'; }).concat(b.slice(i)).join('/');
      },
      dirname: function (p) {
        var s = String(p).replace(/(.)\/+$/, '$1'), i = s.lastIndexOf('/');
        return i < 0 ? '.' : i === 0 ? '/' : s.slice(0, i);
      },
      basename: function (p, ext) {
        var b = String(p).replace(/\/+$/, '').split('/').pop();
        return ext && b !== ext && b.slice(-ext.length) === ext ? b.slice(0, -ext.length) : b;
      },
      extname: function (p) {
        var b = path.basename(p), i = b.lastIndexOf('.');
        return i > 0 ? b.slice(i) : '';
      },
      parse: function (p) {
        var base = path.basename(p), ext = path.extname(p), dir = String(p).indexOf('/') < 0 ? '' : path.dirname(p);
        return { root: path.isAbsolute(p) ? '/' : '', dir: dir, base: base, ext: ext, name: ext ? base.slice(0, -ext.length) : base };
      },
      format: function (o) {
        var base = o.base || (o.name || '') + (o.ext || ''), dir = o.dir || o.root || '';
        return dir ? (dir === o.root ? dir + base : dir + '/' + base) : base;
      },
    };
    path.posix = path;

    /* ---- events ---- */
    function EventEmitter() { this._events = new Map(); this._max = 10; }
    var bag = function (e) { if (!e._events) { e._events = new Map(); e._max = 10; } return e._events; };
    var add = function (self, name, fn, prepend, once) {
      if (typeof fn !== 'function') throw new TypeError('The "listener" argument must be of type function');
      var map = bag(self);
      if (map.has('newListener')) self.emit('newListener', name, fn);
      var list = (map.get(name) || []).slice();
      list[prepend ? 'unshift' : 'push']({ fn: fn, once: once });
      map.set(name, list);
      if (self._max > 0 && list.length === self._max + 1) {
        g.console.warn('MaxListenersExceededWarning: ' + list.length + ' "' + String(name) + '" listeners added');
      }
      return self;
    };
    Object.assign(EventEmitter.prototype, {
      on: function (n, f) { return add(this, n, f, false, false); },
      addListener: function (n, f) { return add(this, n, f, false, false); },
      prependListener: function (n, f) { return add(this, n, f, true, false); },
      once: function (n, f) { return add(this, n, f, false, true); },
      prependOnceListener: function (n, f) { return add(this, n, f, true, true); },
      off: function (n, f) { return this.removeListener(n, f); },
      removeListener: function (n, f) {
        var list = (bag(this).get(n) || []).slice();
        for (var i = list.length - 1; i >= 0; i--) {
          if (list[i].fn === f) {
            list.splice(i, 1);
            if (list.length) bag(this).set(n, list); else bag(this).delete(n);
            break;
          }
        }
        return this;
      },
      removeAllListeners: function (n) { if (n === undefined) bag(this).clear(); else bag(this).delete(n); return this; },
      emit: function (n) {
        var list = bag(this).get(n), rest = Array.prototype.slice.call(arguments, 1), self = this;
        if (!list) {
          if (n === 'error') throw rest[0] instanceof Error ? rest[0] : mkerr('ERR_UNHANDLED_ERROR', 'Unhandled error. ' + rest[0]);
          return false;
        }
        list.forEach(function (l) { if (l.once) self.removeListener(n, l.fn); l.fn.apply(self, rest); });
        return true;
      },
      listeners: function (n) { return (bag(this).get(n) || []).map(function (l) { return l.fn; }); },
      rawListeners: function (n) { return this.listeners(n); },
      listenerCount: function (n) { return (bag(this).get(n) || []).length; },
      eventNames: function () { return Array.from(bag(this).keys()); },
      setMaxListeners: function (n) { bag(this); this._max = n; return this; },
      getMaxListeners: function () { bag(this); return this._max; },
    });
    EventEmitter.EventEmitter = EventEmitter;
    EventEmitter.once = function (emitter, name, options) {
      return new Promise(function (resolve, reject) {
        var signal = options && options.signal;
        var done = function () { emitter.removeListener('error', fail); resolve(Array.prototype.slice.call(arguments)); };
        var fail = function (e) { emitter.removeListener(name, done); reject(e); };
        if (signal && signal.aborted) return reject(Object.assign(new Error('The operation was aborted'), { name: 'AbortError' }));
        emitter.once(name, done);
        if (name !== 'error') emitter.once('error', fail);
        if (signal) signal.addEventListener('abort', function () {
          emitter.removeListener(name, done); emitter.removeListener('error', fail);
          reject(Object.assign(new Error('The operation was aborted'), { name: 'AbortError' }));
        }, { once: true });
      });
    };
    var inherit = function (Child, Parent) {
      Object.setPrototypeOf(Child.prototype, Parent.prototype);
      Object.setPrototypeOf(Child, Parent);
    };

    /* ---- streams ---- */
    var size = function (s, chunk) { return s.objectMode ? 1 : chunk.length; };
    var toChunk = function (s, chunk, enc) {
      if (s.objectMode) return chunk;
      if (typeof chunk === 'string') return Buffer.from(chunk, enc);
      if (chunk instanceof Uint8Array) return Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
      throw Object.assign(new TypeError('The "chunk" argument must be of type string or Buffer'), { code: 'ERR_INVALID_ARG_TYPE' });
    };
    var initRead = function (s, o) {
      s.objectMode = !!(o.objectMode || o.readableObjectMode);
      s.readableHighWaterMark = o.readableHighWaterMark !== undefined ? o.readableHighWaterMark
        : o.highWaterMark !== undefined ? o.highWaterMark : s.objectMode ? 16 : 16384;
      s._rq = []; s.readableLength = 0; s.readableFlowing = null; s.readableEnded = false;
      s._eof = false; s._pulling = false; s._enc = o.encoding || null; s._rObject = s.objectMode;
      if (o.read) s._read = o.read;
    };
    function Stream() { EventEmitter.call(this); }
    inherit(Stream, EventEmitter);
    function Readable(o) { Stream.call(this); initRead(this, o || {}); this.destroyed = false; }
    inherit(Readable, Stream);
    var flow = function (s) {
      if (s._flowQueued) return;
      s._flowQueued = true;
      later(function () {
        s._flowQueued = false;
        while (s.readableFlowing && s._rq.length && !s.destroyed) {
          var chunk = s._rq.shift();
          s.readableLength -= s._rObject ? 1 : chunk.length;
          s.emit('data', s._enc && !s._rObject ? chunk.toString(s._enc) : chunk);
        }
        finishRead(s);
        if (s.readableFlowing && !s._eof && !s.destroyed) pull(s);
      });
    };
    var finishRead = function (s) {
      if (s._eof && !s._rq.length && !s.readableEnded && s.readableFlowing) {
        s.readableEnded = true;
        later(function () { s.emit('end'); if (s.writableFinished === undefined || s.writableFinished) s.emit('close'); });
      }
    };
    var pull = function (s) {
      if (s._pulling || s._eof || s.destroyed || !s._read || s.readableLength >= s.readableHighWaterMark && s.readableLength > 0) return;
      s._pulling = true;
      later(function () {
        if (s.destroyed || s._eof) { s._pulling = false; return; }
        var before = s._pushes || 0;
        try { s._read(s.readableHighWaterMark); } catch (e) { s.destroy(e); }
        s._pulling = false;
        if (s.readableFlowing && (s._pushes || 0) > before) pull(s);
      });
    };
    Object.assign(Readable.prototype, {
      push: function (chunk, enc) {
        this._pushes = (this._pushes || 0) + 1;
        if (chunk === null) {
          this._eof = true;
          if (this.readableFlowing) flow(this); else this.emit('readable');
          return false;
        }
        if (this._eof) { this.destroy(mkerr('ERR_STREAM_PUSH_AFTER_EOF', 'stream.push() after EOF')); return false; }
        var c = this._rObject ? chunk : toChunk({ objectMode: false }, chunk, enc);
        this._rq.push(c);
        this.readableLength += this._rObject ? 1 : c.length;
        if (this.readableFlowing) flow(this); else if (this.listenerCount('readable')) this.emit('readable');
        return this.readableLength < this.readableHighWaterMark;
      },
      read: function () {
        if (!this._rq.length) {
          if (this._eof && !this.readableEnded) { this.readableFlowing = true; finishRead(this); this.readableFlowing = false; }
          else pull(this);
          return null;
        }
        var chunk;
        if (this._rObject) { chunk = this._rq.shift(); this.readableLength--; }
        else { chunk = Buffer.concat(this._rq.splice(0)); this.readableLength = 0; }
        pull(this);
        return this._enc && !this._rObject ? chunk.toString(this._enc) : chunk;
      },
      on: function (name, fn) {
        add(this, name, fn, false, false);
        if (name === 'data' && this.readableFlowing !== false) this.resume();
        if (name === 'readable') { pull(this); if (this._rq.length || this._eof) { var s = this; later(function () { s.emit('readable'); }); } }
        return this;
      },
      resume: function () { this.readableFlowing = true; flow(this); pull(this); return this; },
      pause: function () { this.readableFlowing = false; return this; },
      isPaused: function () { return this.readableFlowing === false; },
      setEncoding: function (e) { this._enc = e; return this; },
      pipe: function (dest, options) {
        var src = this;
        src.on('data', function (chunk) {
          if (dest.write(chunk) === false) { src.pause(); dest.once('drain', function () { src.resume(); }); }
        });
        if (!options || options.end !== false) src.on('end', function () { dest.end(); });
        dest.emit('pipe', src);
        return dest;
      },
      destroy: function (err) {
        if (this.destroyed) return this;
        this.destroyed = true;
        var s = this;
        later(function () { if (err) s.emit('error', err); s.emit('close'); });
        return this;
      },
    });
    Readable.prototype.addListener = Readable.prototype.on;
    Readable.prototype[Symbol.asyncIterator] = function () {
      var s = this, items = [], wake = null, done = false, error = null;
      var poke = function () { if (wake) { var w = wake; wake = null; w(); } };
      s.on('error', function (e) { error = e; poke(); });
      s.on('end', function () { done = true; poke(); });
      s.on('data', function (c) { items.push(c); poke(); });
      return {
        next: async function () {
          for (;;) {
            if (items.length) return { value: items.shift(), done: false };
            if (error) throw error;
            if (done) return { value: undefined, done: true };
            await new Promise(function (r) { wake = r; });
          }
        },
        return: async function () { s.destroy(); return { value: undefined, done: true }; },
        [Symbol.asyncIterator]: function () { return this; },
      };
    };
    Readable.from = function (iterable, o) {
      var it = typeof iterable === 'string' || Buffer.isBuffer(iterable) ? [iterable][Symbol.iterator]()
        : iterable[Symbol.asyncIterator] ? iterable[Symbol.asyncIterator]() : iterable[Symbol.iterator]();
      var busy = false;
      var r = new Readable(Object.assign({ objectMode: true }, o));
      r._read = function () {
        if (busy) return;
        busy = true;
        Promise.resolve(it.next()).then(function (x) {
          return x.done ? x : Promise.resolve(x.value).then(function (v) { return { value: v, done: false }; });
        }).then(function (x) {
          busy = false;
          if (x.done) r.push(null); else { r.push(x.value); if (r.readableFlowing) pull(r); }
        }, function (e) { r.destroy(e); });
      };
      return r;
    };

    var initWrite = function (s, o) {
      s._wObject = !!(o.objectMode || o.writableObjectMode);
      s.writableHighWaterMark = o.writableHighWaterMark !== undefined ? o.writableHighWaterMark
        : o.highWaterMark !== undefined ? o.highWaterMark : s._wObject ? 16 : 16384;
      s._wq = []; s.writableLength = 0; s._writing = false; s.writableEnded = false; s.writableFinished = false;
      s.writableNeedDrain = false; s._decode = o.decodeStrings !== false; s._defaultEnc = o.defaultEncoding || 'utf8';
      if (o.write) s._write = o.write;
      if (o.final) s._final = o.final;
    };
    function Writable(o) { Stream.call(this); initWrite(this, o || {}); this.destroyed = false; }
    inherit(Writable, Stream);
    var drainWrites = function (s) {
      if (s._writing || s.destroyed) return;
      var next = s._wq.shift();
      if (!next) {
        if (s.writableNeedDrain && !s.writableEnded) { s.writableNeedDrain = false; s.emit('drain'); }
        if (s.writableEnded && !s.writableFinished && !s._finishing) {
          s._finishing = true;
          var fin = function (err, last) {
            if (err) return s.destroy(err);
            if (last !== undefined && last !== null) s.push(last);
            s.writableFinished = true;
            later(function () { s.emit('finish'); if (s._onFinished) s._onFinished(); });
          };
          if (s._final) s._final(fin); else fin();
        }
        return;
      }
      s._writing = true;
      var called = false;
      var done = function (err) {
        if (called) return;
        called = true;
        later(function () {
          s._writing = false;
          s.writableLength -= s._wObject ? 1 : next.chunk.length;
          if (next.cb) next.cb(err || null);
          if (err) return s.destroy(err);
          drainWrites(s);
        });
      };
      try { s._write(next.chunk, next.enc, done); } catch (e) { done(e); }
    };
    var writableMethods = {
      write: function (chunk, enc, cb) {
        if (typeof enc === 'function') { cb = enc; enc = undefined; }
        if (this.writableEnded) {
          var e = mkerr('ERR_STREAM_WRITE_AFTER_END', 'write after end'), self = this;
          later(function () { if (cb) cb(e); self.emit('error', e); });
          return false;
        }
        if (chunk === null) throw Object.assign(new TypeError('May not write null values to stream'), { code: 'ERR_STREAM_NULL_VALUES' });
        var c = this._wObject || (typeof chunk === 'string' && !this._decode) ? chunk : toChunk({ objectMode: false }, chunk, enc || this._defaultEnc);
        this.writableLength += this._wObject ? 1 : c.length;
        this._wq.push({ chunk: c, enc: this._wObject || typeof c === 'string' ? enc || this._defaultEnc : 'buffer', cb: cb });
        var ok = this.writableLength < this.writableHighWaterMark;
        if (!ok) this.writableNeedDrain = true;
        var s = this;
        later(function () { drainWrites(s); });
        return ok;
      },
      end: function (chunk, enc, cb) {
        if (typeof chunk === 'function') { cb = chunk; chunk = undefined; }
        else if (typeof enc === 'function') { cb = enc; enc = undefined; }
        if (chunk !== undefined && chunk !== null) this.write(chunk, enc);
        if (cb) this.once('finish', cb);
        this.writableEnded = true;
        var s = this;
        later(function () { drainWrites(s); });
        return this;
      },
    };
    Object.assign(Writable.prototype, writableMethods, {
      _write: function (c, e, cb) { cb(mkerr('ERR_METHOD_NOT_IMPLEMENTED', 'The _write() method is not implemented')); },
      destroy: Readable.prototype.destroy,
    });

    function Duplex(o) { Readable.call(this, o || {}); initWrite(this, o || {}); }
    inherit(Duplex, Readable);
    Object.assign(Duplex.prototype, writableMethods);

    function Transform(o) {
      o = o || {};
      Duplex.call(this, o);
      if (o.transform) this._transform = o.transform;
      if (o.flush) this._flush = o.flush;
    }
    inherit(Transform, Duplex);
    Transform.prototype._write = function (chunk, enc, cb) {
      var s = this;
      this._transform(chunk, enc, function (err, out) {
        if (out !== undefined && out !== null) s.push(out);
        cb(err);
      });
    };
    Transform.prototype._final = function (cb) {
      var s = this;
      var finish = function (err, out) {
        if (err) return cb(err);
        if (out !== undefined && out !== null) s.push(out);
        s.push(null);
        cb();
      };
      if (this._flush) this._flush(finish); else finish();
    };
    function PassThrough(o) { Transform.call(this, o); }
    inherit(PassThrough, Transform);
    PassThrough.prototype._transform = function (c, e, cb) { cb(null, c); };

    var pipeline = function () {
      var streams = Array.prototype.slice.call(arguments);
      var cb = typeof streams[streams.length - 1] === 'function' && !streams[streams.length - 1].on ? streams.pop() : function () {};
      streams = streams.map(function (s) { return s && s.on ? s : Readable.from(s); });
      var finished = false;
      var end = function (err) {
        if (finished) return;
        finished = true;
        if (err) streams.forEach(function (s) { s.destroy(); });
        cb(err || undefined);
      };
      streams.forEach(function (s) { s.on('error', end); });
      for (var i = 0; i + 1 < streams.length; i++) streams[i].pipe(streams[i + 1]);
      var last = streams[streams.length - 1];
      if (last.write) last.on('finish', function () { end(); }); else last.on('end', function () { end(); });
      return last;
    };
    var finishedStream = function (s, cb) {
      var done = false;
      var end = function (e) { if (!done) { done = true; cb(e); } };
      s.on('error', end);
      s.on(s.write ? 'finish' : 'end', function () { end(); });
    };
    var promised = function (fn) {
      return function () {
        var list = Array.prototype.slice.call(arguments);
        return new Promise(function (res, rej) {
          fn.apply(null, list.concat(function (e, v) { if (e) rej(e); else res(v); }));
        });
      };
    };
    Object.assign(Stream, { Stream: Stream, Readable: Readable, Writable: Writable, Duplex: Duplex, Transform: Transform,
      PassThrough: PassThrough, pipeline: pipeline, finished: finishedStream });
    Stream.promises = { pipeline: promised(pipeline), finished: promised(finishedStream) };

    /* ---- fs ---- */
    var files = new Map(), dirs = new Set(['/', '/app', '/tmp']);
    var full = function (p) {
      if (typeof p !== 'string') throw Object.assign(new TypeError('The "path" argument must be of type string'), { code: 'ERR_INVALID_ARG_TYPE' });
      return path.resolve(p);
    };
    var no = function (code, syscall, p) {
      var text = { ENOENT: 'no such file or directory', EEXIST: 'file already exists', EISDIR: 'illegal operation on a directory',
        ENOTDIR: 'not a directory', ENOTEMPTY: 'directory not empty' }[code];
      return mkerr(code, text + ", " + syscall + " '" + p + "'", { syscall: syscall, path: p });
    };
    var parentOk = function (f, p, call) {
      var d = path.dirname(f);
      if (files.has(d)) throw no('ENOTDIR', call, p);
      if (!dirs.has(d)) throw no('ENOENT', call, p);
    };
    var encodingOf = function (o) { return typeof o === 'string' ? o : o && o.encoding; };
    var stat = function (f, p) {
      var isFile = files.has(f);
      if (!isFile && !dirs.has(f)) throw no('ENOENT', 'stat', p);
      var entry = isFile ? files.get(f) : { data: { length: 0 }, mtime: 0, mode: 493 };
      return { isFile: function () { return isFile; }, isDirectory: function () { return !isFile; }, isSymbolicLink: function () { return false; },
        size: entry.data.length, mode: (isFile ? 32768 : 16384) | entry.mode, mtimeMs: entry.mtime, mtime: new Date(entry.mtime) };
    };
    var children = function (f) {
      var prefix = f === '/' ? '/' : f + '/';
      var names = [];
      files.forEach(function (_, k) { if (k.indexOf(prefix) === 0 && k.slice(prefix.length).indexOf('/') < 0) names.push(k.slice(prefix.length)); });
      dirs.forEach(function (k) { if (k !== f && k.indexOf(prefix) === 0 && k.slice(prefix.length).indexOf('/') < 0) names.push(k.slice(prefix.length)); });
      return names.sort();
    };
    var fsSync = {
      existsSync: function (p) { try { var f = full(p); return files.has(f) || dirs.has(f); } catch (e) { return false; } },
      accessSync: function (p) { stat(full(p), p); },
      readFileSync: function (p, o) {
        var f = full(p);
        if (dirs.has(f)) throw no('EISDIR', 'read', p);
        if (!files.has(f)) throw no('ENOENT', 'open', p);
        var data = Buffer.from(files.get(f).data), e = encodingOf(o);
        return e ? data.toString(e) : data;
      },
      writeFileSync: function (p, data, o) {
        var f = full(p), flag = (o && o.flag) || 'w';
        if (dirs.has(f)) throw no('EISDIR', 'open', p);
        parentOk(f, p, 'open');
        if (flag.indexOf('x') >= 0 && files.has(f)) throw no('EEXIST', 'open', p);
        var bytes = typeof data === 'string' ? Buffer.from(data, encodingOf(o) || 'utf8') : Buffer.from(data);
        if (flag.charAt(0) === 'a' && files.has(f)) bytes = Buffer.concat([files.get(f).data, bytes]);
        files.set(f, { data: bytes, mtime: Date.now(), mode: files.has(f) ? files.get(f).mode : (o && o.mode !== undefined ? o.mode : 420) });
      },
      appendFileSync: function (p, data, o) { fsSync.writeFileSync(p, data, Object.assign({}, typeof o === 'string' ? { encoding: o } : o, { flag: 'a' })); },
      mkdirSync: function (p, o) {
        var f = full(p), recursive = o && o.recursive;
        if (files.has(f)) throw no('EEXIST', 'mkdir', p);
        if (dirs.has(f)) { if (recursive) return undefined; throw no('EEXIST', 'mkdir', p); }
        if (recursive) {
          var parts = f.split('/').filter(Boolean), at = '';
          parts.forEach(function (part) { at += '/' + part; if (files.has(at)) throw no('ENOTDIR', 'mkdir', p); dirs.add(at); });
          return f;
        }
        parentOk(f, p, 'mkdir');
        dirs.add(f);
        return undefined;
      },
      readdirSync: function (p, o) {
        var f = full(p);
        if (files.has(f)) throw no('ENOTDIR', 'scandir', p);
        if (!dirs.has(f)) throw no('ENOENT', 'scandir', p);
        var names = children(f);
        if (o && o.recursive) {
          names.slice().forEach(function (n) {
            if (dirs.has(path.join(f, n))) fsSync.readdirSync(path.join(f, n), { recursive: true }).forEach(function (c) { names.push(n + '/' + c); });
          });
        }
        if (o && o.withFileTypes) {
          return names.map(function (n) { var s = stat(path.join(f, n), n); return { name: n, parentPath: f, isFile: s.isFile, isDirectory: s.isDirectory }; });
        }
        return names;
      },
      statSync: function (p) { return stat(full(p), p); },
      lstatSync: function (p) { return stat(full(p), p); },
      chmodSync: function (p, mode) { var f = full(p); stat(f, p); if (files.has(f)) files.get(f).mode = mode; },
      utimesSync: function (p, atime, mtime) { var f = full(p); stat(f, p); if (files.has(f)) files.get(f).mtime = +new Date(mtime); },
      unlinkSync: function (p) {
        var f = full(p);
        if (dirs.has(f)) throw no('EISDIR', 'unlink', p);
        if (!files.delete(f)) throw no('ENOENT', 'unlink', p);
      },
      rmdirSync: function (p) {
        var f = full(p);
        if (!dirs.has(f)) throw no(files.has(f) ? 'ENOTDIR' : 'ENOENT', 'rmdir', p);
        if (children(f).length) throw no('ENOTEMPTY', 'rmdir', p);
        dirs.delete(f);
      },
      rmSync: function (p, o) {
        var f = full(p);
        if (files.delete(f)) return;
        if (!dirs.has(f)) { if (o && o.force) return; throw no('ENOENT', 'rm', p); }
        if (!(o && o.recursive)) throw no('EISDIR', 'rm', p);
        files.forEach(function (_, k) { if (k.indexOf(f + '/') === 0) files.delete(k); });
        dirs.forEach(function (k) { if (k === f || k.indexOf(f + '/') === 0) dirs.delete(k); });
      },
      renameSync: function (from, to) {
        var a = full(from), b = full(to);
        parentOk(b, to, 'rename');
        if (files.has(a)) {
          if (dirs.has(b)) throw no('EISDIR', 'rename', to);
          files.set(b, files.get(a));
          if (a !== b) files.delete(a);
          return;
        }
        if (!dirs.has(a)) throw no('ENOENT', 'rename', from);
        if (files.has(b)) throw no('ENOTDIR', 'rename', to);
        Array.from(files.keys()).forEach(function (k) { if (k.indexOf(a + '/') === 0) { files.set(b + k.slice(a.length), files.get(k)); files.delete(k); } });
        Array.from(dirs).forEach(function (k) { if (k === a || k.indexOf(a + '/') === 0) { dirs.delete(k); dirs.add(b + k.slice(a.length)); } });
      },
      copyFileSync: function (from, to) { fsSync.writeFileSync(to, fsSync.readFileSync(from)); },
    };
    var fsPromises = {}, fs = Object.assign({ constants: { F_OK: 0, R_OK: 4, W_OK: 2, X_OK: 1 } }, fsSync);
    Object.keys(fsSync).forEach(function (name) {
      if (name === 'existsSync') return;
      var short = name.slice(0, -4);
      fsPromises[short] = function () {
        var list = arguments;
        return new Promise(function (resolve, reject) {
          timers.setTimeout(function () { try { resolve(fsSync[name].apply(null, list)); } catch (e) { reject(e); } }, 0);
        });
      };
      fs[short] = function () {
        var list = Array.prototype.slice.call(arguments), cb = list.pop();
        if (typeof cb !== 'function') throw Object.assign(new TypeError('The "cb" argument must be of type function'), { code: 'ERR_INVALID_ARG_TYPE' });
        fsPromises[short].apply(null, list).then(function (v) { cb(null, v); }, function (e) { cb(e); });
      };
    });
    fs.promises = fsPromises;
    fs.createReadStream = function (p, o) {
      o = o || {};
      var sent = false, offset = o.start || 0, data = null;
      var r = new Readable({ highWaterMark: o.highWaterMark || 65536, encoding: typeof o === 'string' ? o : o.encoding });
      r._read = function () {
        if (sent) return;
        try { if (data === null) data = fsSync.readFileSync(p); } catch (e) { sent = true; r.destroy(e); return; }
        var stop = o.end !== undefined ? Math.min(data.length, o.end + 1) : data.length;
        if (offset < stop) { var next = Math.min(stop, offset + r.readableHighWaterMark); r.push(data.subarray(offset, next)); offset = next; }
        if (offset >= stop) { sent = true; r.push(null); }
      };
      return r;
    };
    fs.createWriteStream = function (p, o) {
      o = o || {};
      var opened = false;
      var open = function () { if (!opened) { fsSync.writeFileSync(p, '', { flag: o.flags || 'w' }); opened = true; } };
      return new Writable({
        write: function (c, e, cb) { try { open(); fsSync.appendFileSync(p, c); cb(); } catch (err) { cb(err); } },
        final: function (cb) { try { open(); cb(); } catch (err) { cb(err); } },
      });
    };

    /* ---- util ---- */
    var format = function (f) {
      var list = Array.prototype.slice.call(arguments, 1), text = String(f);
      if (typeof f !== 'string') { list.unshift(f); text = ''; }
      text = text.replace(/%([sdijoO%])/g, function (m, c) {
        if (c === '%') return '%';
        if (!list.length) return m;
        var a = list.shift();
        if (c === 's') return typeof a === 'string' ? a : JSON.stringify(a);
        if (c === 'd' || c === 'i') return String(c === 'i' ? parseInt(a, 10) : Number(a));
        return JSON.stringify(a);
      });
      return [text].concat(list.map(function (a) { return typeof a === 'string' ? a : JSON.stringify(a); })).filter(function (x, i) { return i || x; }).join(' ');
    };
    var util = {
      format: format,
      inspect: function (v) { try { return JSON.stringify(v); } catch (e) { return '[Circular]'; } },
      promisify: function (fn) {
        return function () {
          var self = this, list = Array.prototype.slice.call(arguments);
          return new Promise(function (res, rej) {
            fn.apply(self, list.concat(function (e, v) { if (e) rej(e); else res(v); }));
          });
        };
      },
      callbackify: function (fn) {
        return function () {
          var list = Array.prototype.slice.call(arguments), cb = list.pop();
          fn.apply(this, list).then(function (v) { cb(null, v); }, function (e) { cb(e); });
        };
      },
      inherits: inherit,
      isDeepStrictEqual: function (a, b) { return JSON.stringify(a) === JSON.stringify(b); },
    };

    /* ---- crypto (SHA-256, HMAC, constant-time compare) ---- */
    var K = [];
    var H0 = [];
    (function () {
      var n = 2;
      while (K.length < 64) {
        var prime = true;
        for (var d = 2; d * d <= n; d++) if (n % d === 0) { prime = false; break; }
        if (prime) {
          if (H0.length < 8) H0.push((Math.pow(n, 0.5) % 1 * 4294967296) >>> 0);
          K.push((Math.pow(n, 1 / 3) % 1 * 4294967296) >>> 0);
        }
        n++;
      }
    })();
    var sha256 = function (msg) {
      var len = msg.length, total = Math.ceil((len + 9) / 64) * 64, data = new Uint8Array(total), view = new DataView(data.buffer);
      data.set(msg); data[len] = 128;
      view.setUint32(total - 8, Math.floor(len / 536870912)); view.setUint32(total - 4, (len * 8) >>> 0);
      var h = H0.slice(), w = new Array(64);
      var rot = function (x, n) { return (x >>> n) | (x << (32 - n)); };
      for (var off = 0; off < total; off += 64) {
        for (var i = 0; i < 64; i++) {
          w[i] = i < 16 ? view.getUint32(off + i * 4)
            : (w[i - 16] + (rot(w[i - 15], 7) ^ rot(w[i - 15], 18) ^ (w[i - 15] >>> 3)) + w[i - 7] + (rot(w[i - 2], 17) ^ rot(w[i - 2], 19) ^ (w[i - 2] >>> 10))) >>> 0;
        }
        var a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], gg = h[6], hh = h[7];
        for (var j = 0; j < 64; j++) {
          var t1 = (hh + (rot(e, 6) ^ rot(e, 11) ^ rot(e, 25)) + ((e & f) ^ (~e & gg)) + K[j] + w[j]) >>> 0;
          var t2 = ((rot(a, 2) ^ rot(a, 13) ^ rot(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
          hh = gg; gg = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
        }
        [a, b, c, d, e, f, gg, hh].forEach(function (v, k) { h[k] = (h[k] + v) >>> 0; });
      }
      var out = Buffer.alloc(32);
      h.forEach(function (v, k) { out.writeUInt32BE(v, k * 4); });
      return out;
    };
    var asBytes = function (v, e) { return typeof v === 'string' ? Buffer.from(v, e) : Buffer.from(v); };
    var hasher = function (finish) {
      var parts = [];
      var self = {
        update: function (v, e) { parts.push(asBytes(v, e)); return self; },
        digest: function (e) { var d = finish(Buffer.concat(parts)); return e ? d.toString(e) : d; },
      };
      return self;
    };
    var only256 = function (alg) { if (String(alg).toLowerCase().replace('-', '') !== 'sha256') throw new Error('Digest method not supported in the sandbox: ' + alg + ' (use sha256)'); };
    var counter = 0;
    var crypto = {
      createHash: function (alg) { only256(alg); return hasher(sha256); },
      createHmac: function (alg, key) {
        only256(alg);
        var k = asBytes(key);
        if (k.length > 64) k = sha256(k);
        var pad = function (x) { var p = Buffer.alloc(64, x); for (var i = 0; i < k.length; i++) p[i] ^= k[i]; return p; };
        return hasher(function (msg) { return sha256(Buffer.concat([pad(0x5c), sha256(Buffer.concat([pad(0x36), msg]))])); });
      },
      timingSafeEqual: function (a, b) {
        if (a.length !== b.length) throw Object.assign(new RangeError('Input buffers must have the same byte length'), { code: 'ERR_CRYPTO_TIMING_SAFE_EQUAL_LENGTH' });
        var diff = 0;
        for (var i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
        return diff === 0;
      },
      randomBytes: function (n) { var b = Buffer.alloc(n); for (var i = 0; i < n; i++) b[i] = Math.floor(Math.random() * 256); return b; },
      randomUUID: function () { return '00000000-0000-4000-8000-' + String(++counter + 100000000000).slice(-12); },
    };

    /* ---- http over an in-memory network ---- */
    var ports = new Map(), nextPort = 40000;
    var STATUS = { 200: 'OK', 201: 'Created', 202: 'Accepted', 204: 'No Content', 206: 'Partial Content', 301: 'Moved Permanently',
      302: 'Found', 303: 'See Other', 304: 'Not Modified', 307: 'Temporary Redirect', 400: 'Bad Request', 401: 'Unauthorized',
      403: 'Forbidden', 404: 'Not Found', 405: 'Method Not Allowed', 406: 'Not Acceptable', 408: 'Request Timeout', 409: 'Conflict',
      412: 'Precondition Failed', 413: 'Payload Too Large', 415: 'Unsupported Media Type', 422: 'Unprocessable Entity',
      429: 'Too Many Requests', 500: 'Internal Server Error', 502: 'Bad Gateway', 503: 'Service Unavailable', 504: 'Gateway Timeout' };
    function IncomingMessage() { Readable.call(this, {}); this.headers = {}; this.httpVersion = '1.1'; this.complete = false; }
    inherit(IncomingMessage, Readable);
    function ServerResponse(send) {
      Writable.call(this, {});
      this.statusCode = 200; this.statusMessage = undefined; this.headersSent = false; this._headers = new Map();
      this._send = send;
    }
    inherit(ServerResponse, Writable);
    var sent = function () { return mkerr('ERR_HTTP_HEADERS_SENT', 'Cannot set headers after they are sent to the client'); };
    Object.assign(ServerResponse.prototype, {
      setHeader: function (n, v) {
        if (this.headersSent) throw sent();
        if (v === undefined) throw Object.assign(new TypeError('Invalid value "undefined" for header "' + n + '"'), { code: 'ERR_HTTP_INVALID_HEADER_VALUE' });
        if (/[\r\n]/.test(Array.isArray(v) ? v.join('') : String(v))) throw Object.assign(new TypeError('Invalid character in header content ["' + n + '"]'), { code: 'ERR_INVALID_CHAR' });
        this._headers.set(String(n).toLowerCase(), v);
        return this;
      },
      appendHeader: function (n, v) { var old = this.getHeader(n); return this.setHeader(n, old === undefined ? v : [].concat(old, v)); },
      getHeader: function (n) { return this._headers.get(String(n).toLowerCase()); },
      getHeaders: function () { return Object.fromEntries(this._headers); },
      hasHeader: function (n) { return this._headers.has(String(n).toLowerCase()); },
      removeHeader: function (n) { if (this.headersSent) throw sent(); this._headers.delete(String(n).toLowerCase()); },
      writeHead: function (status, message, headers) {
        if (this.headersSent) throw sent();
        if (typeof message !== 'string') { headers = message; message = undefined; }
        this.statusCode = status;
        this.statusMessage = message;
        var self = this;
        Object.keys(headers || {}).forEach(function (n) { self.setHeader(n, headers[n]); });
        this.headersSent = true;
        return this;
      },
      flushHeaders: function () { this.headersSent = true; },
      write: function (chunk, enc, cb) { this.headersSent = true; return writableMethods.write.call(this, chunk, enc, cb); },
      end: function (chunk, enc, cb) {
        if (this.writableEnded) return this;
        if (typeof chunk !== 'function' && chunk !== undefined && chunk !== null && !this.headersSent && !this._headers.has('content-length')) {
          this._headers.set('content-length', typeof chunk === 'string' ? Buffer.byteLength(chunk, typeof enc === 'string' ? enc : 'utf8') : chunk.length);
        }
        writableMethods.end.call(this, chunk, enc, cb);
        this.headersSent = true;
        return this;
      },
      /* Each chunk reaches the client as it is written, so streaming responses work. */
      _write: function (c, e, cb) { this._send.data(this, c); cb(); },
      _final: function (cb) { var s = this; cb(); later(function () { s._send.done(s); }); },
    });
    function Server(options, handler) {
      Stream.call(this);
      this.listening = false; this._port = null; this._host = null; this.connections = 0;
      if (typeof options === 'function') handler = options;
      if (handler) this.on('request', handler);
    }
    inherit(Server, Stream);
    Object.assign(Server.prototype, {
      listen: function (port, host, cb) {
        var self = this;
        if (port && typeof port === 'object') { cb = host; host = port.host; port = port.port; }
        if (typeof port === 'function') { cb = port; port = 0; }
        if (typeof host === 'function') { cb = host; host = undefined; }
        port = port === undefined || port === null ? 0 : Number(port);
        if (!(port >= 0 && port < 65536 && Math.floor(port) === port)) throw Object.assign(new RangeError('options.port should be >= 0 and < 65536'), { code: 'ERR_SOCKET_BAD_PORT' });
        if (port === 0) port = nextPort++;
        if (cb) this.once('listening', cb);
        later(function () {
          if (ports.has(port)) return self.emit('error', mkerr('EADDRINUSE', 'address already in use :::' + port, { port: port }));
          ports.set(port, self);
          self._port = port; self._host = host || '::'; self.listening = true;
          self.emit('listening');
        });
        return this;
      },
      address: function () { return this.listening ? { port: this._port, address: this._host, family: this._host.indexOf(':') >= 0 ? 'IPv6' : 'IPv4' } : null; },
      close: function (cb) {
        var self = this;
        if (!this.listening) {
          if (cb) later(function () { cb(mkerr('ERR_SERVER_NOT_RUNNING', 'Server is not running.')); });
          return this;
        }
        ports.delete(this._port);
        this.listening = false;
        if (cb) this.once('close', cb);
        var check = function () { if (self.connections === 0) self.emit('close'); else timers.setTimeout(check, 2); };
        later(check);
        return this;
      },
      setTimeout: function () { return this; },
    });
    var parseTarget = function (input, options) {
      var o = {};
      if (typeof input === 'string' || (input && input.href)) {
        var u = new URL(String(input));
        o = { protocol: u.protocol, host: u.hostname, port: Number(u.port || 80), path: u.pathname + u.search };
      } else o = Object.assign({}, input);
      return Object.assign(o, options);
    };
    var ClientRequest = function (o, cb) {
      var chunks = [], req = new Writable({
        write: function (c, e, done) { chunks.push(c); done(); },
      });
      var headers = {};
      Object.keys(o.headers || {}).forEach(function (n) { headers[n.toLowerCase()] = o.headers[n]; });
      req.method = String(o.method || 'GET').toUpperCase();
      req.path = o.path || '/';
      req.setHeader = function (n, v) { headers[n.toLowerCase()] = v; };
      req.getHeader = function (n) { return headers[n.toLowerCase()]; };
      req.setTimeout = function (ms, fn) {
        var id = timers.setTimeout(function () { if (fn) fn(); req.emit('timeout'); }, ms);
        req.once('response', function () { timers.clearTimeout(id); });
        req.once('close', function () { timers.clearTimeout(id); });
        return req;
      };
      req.abort = function () { req.destroy(); };
      if (cb) req.once('response', cb);
      req.once('finish', function () {
        if (req.destroyed) return;
        var port = Number(o.port || 80), server = ports.get(port);
        if (!server) {
          req.emit('error', mkerr('ECONNREFUSED', 'connect ECONNREFUSED 127.0.0.1:' + port, { port: port }));
          return;
        }
        var body = Buffer.concat(chunks.map(function (c) { return Buffer.from(c); }));
        var incoming = new IncomingMessage();
        incoming.method = req.method; incoming.url = req.path;
        incoming.headers = Object.assign({ host: (o.host || o.hostname || 'localhost') + ':' + port }, headers);
        if (body.length && incoming.headers['content-length'] === undefined) incoming.headers['content-length'] = String(body.length);
        incoming.socket = { remoteAddress: o.remoteAddress || '127.0.0.1', encrypted: false };
        server.connections++;
        var reply = null, over = false;
        var head = function (res) {
          if (reply || req.destroyed) return;
          reply = new IncomingMessage();
          reply.statusCode = res.statusCode;
          reply.statusMessage = res.statusMessage || STATUS[res.statusCode] || '';
          res._headers.forEach(function (v, n) { reply.headers[n] = n === 'set-cookie' ? [].concat(v) : String(Array.isArray(v) ? v.join(', ') : v); });
          req.emit('response', reply);
        };
        var bodiless = function (res) { return req.method === 'HEAD' || res.statusCode === 204 || res.statusCode === 304; };
        var response = new ServerResponse({
          data: function (res, chunk) {
            head(res);
            if (reply && !req.destroyed && !bodiless(res)) reply.push(chunk);
          },
          done: function (res) {
            if (over) return;
            over = true;
            server.connections--;
            head(res);
            if (reply && !req.destroyed) { reply.complete = true; reply.push(null); }
            res.emit('close');
          },
        });
        /* A client that goes away closes the response the server is still writing. */
        var abandon = req.destroy;
        req.destroy = function (err) {
          if (!over) {
            over = true;
            server.connections--;
            response.destroyed = true;
            later(function () { incoming.emit('aborted'); response.emit('close'); });
          }
          return abandon.call(req, err);
        };
        response.req = incoming;
        try { server.emit('request', incoming, response); }
        catch (e) { server.connections--; g.console.error('Uncaught ' + e.message); req.emit('error', mkerr('ECONNRESET', 'socket hang up')); return; }
        if (body.length) incoming.push(body);
        incoming.complete = true;
        incoming.push(null);
      });
      return req;
    };
    var http = {
      STATUS_CODES: STATUS, Server: Server, IncomingMessage: IncomingMessage, ServerResponse: ServerResponse,
      METHODS: ['DELETE', 'GET', 'HEAD', 'OPTIONS', 'PATCH', 'POST', 'PUT'],
      createServer: function (options, handler) { return new Server(options, handler); },
      request: function (input, options, cb) {
        if (typeof options === 'function') { cb = options; options = undefined; }
        return ClientRequest(parseTarget(input, options), cb);
      },
      get: function (input, options, cb) { var r = http.request(input, options, cb); r.end(); return r; },
    };
    /* For tests: one request in, the whole response out. */
    var request = async function (server, o) {
      o = o || {};
      var port = typeof server === 'number' ? server : null;
      if (port === null) {
        if (!server || typeof server.listen !== 'function') throw new Error('expected an http.Server (export it, do not only call listen)');
        if (!server.listening) await new Promise(function (res, rej) { server.once('error', rej); server.listen(0, res); });
        port = server.address().port;
      }
      return new Promise(function (resolve, reject) {
        var req = http.request({ port: port, path: o.path || '/', method: o.method || 'GET', headers: o.headers, remoteAddress: o.ip }, function (res) {
          var parts = [];
          res.on('data', function (c) { parts.push(c); });
          res.on('end', function () {
            var text = Buffer.concat(parts).toString();
            resolve({ status: res.statusCode, headers: res.headers, body: text, json: function () { return JSON.parse(text); } });
          });
        });
        req.on('error', reject);
        req.end(o.body === undefined ? undefined : typeof o.body === 'string' || Buffer.isBuffer(o.body) ? o.body : JSON.stringify(o.body));
      });
    };

    var started = Date.now();
    var processShim = new EventEmitter();
    Object.assign(processShim, {
      env: {}, argv: ['node', '/app/app.js'], platform: 'linux', arch: 'x64', pid: 100, version: 'v22.0.0', versions: { node: '22.0.0' },
      exitCode: 0,
      cwd: function () { return '/app'; },
      uptime: function () { return (Date.now() - started) / 1000; },
      nextTick: function (fn) { var rest = Array.prototype.slice.call(arguments, 1); later(function () { fn.apply(null, rest); }); },
      exit: function (code) { processShim.exitCode = code || 0; processShim.emit('exit', processShim.exitCode); throw mkerr('ERR_EXIT', 'process.exit(' + processShim.exitCode + ') was called'); },
      hrtime: { bigint: function () { return BigInt(Date.now()) * 1000000n; } },
      memoryUsage: function () { return { rss: 0, heapTotal: 0, heapUsed: 0, external: 0 }; },
      stdout: { write: function (s) { g.console.log(String(s).replace(/\n$/, '')); return true; } },
    });
    processShim.stderr = processShim.stdout;
    EventEmitter.call(processShim);

    var os = { EOL: '\n', availableParallelism: function () { return 4; }, cpus: function () { return [{}, {}, {}, {}]; }, tmpdir: function () { return '/tmp'; },
      hostname: function () { return 'lab'; }, platform: function () { return 'linux'; } };

    return {
      process: processShim,
      modules: { fs: fs, 'fs/promises': fsPromises, path: path, events: EventEmitter, stream: Stream, 'stream/promises': Stream.promises,
        http: http, util: util, crypto: crypto, os: os, url: { URL: URL, URLSearchParams: URLSearchParams }, buffer: { Buffer: Buffer },
        process: processShim, timers: timers, 'timers/promises': { setTimeout: function (ms, v) { return new Promise(function (r) { timers.setTimeout(function () { r(v); }, ms); }); } } },
      request: request,
    };
  };
})(globalThis);
