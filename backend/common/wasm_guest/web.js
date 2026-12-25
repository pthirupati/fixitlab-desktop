/* The Node globals that labs use and QuickJS does not have. Loaded by boot.js. */
(function (g) {
  'use strict';

  /* text encoding */
  const utf8 = (s) => {
    const out = [];
    for (const ch of String(s)) {
      let c = ch.codePointAt(0);
      if (c >= 0xd800 && c <= 0xdfff) c = 0xfffd;
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
      else if (c < 0x10000) out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      else out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    }
    return out;
  };
  const unutf8 = (b) => {
    let s = '';
    for (let i = 0; i < b.length;) {
      const a = b[i];
      let need = a < 0x80 ? 0 : a >= 0xc2 && a < 0xe0 ? 1 : a >= 0xe0 && a < 0xf0 ? 2 : a >= 0xf0 && a < 0xf5 ? 3 : -1;
      let c = need <= 0 ? a : a & (0x3f >> need);
      let j = i + 1;
      for (; need > 0 && j < b.length && (b[j] & 0xc0) === 0x80; j++, need--) c = (c << 6) | (b[j] & 63);
      s += need === 0 && c <= 0x10ffff ? String.fromCodePoint(c) : '\ufffd';
      i = j;
    }
    return s;
  };
  g.TextEncoder = g.TextEncoder || class TextEncoder { encode(s = '') { return Uint8Array.from(utf8(s)); } get encoding() { return 'utf-8'; } };
  const incomplete = (b) => { /* bytes at the end that start a character still to be completed */
    for (let k = 1; k <= Math.min(3, b.length); k++) {
      const a = b[b.length - k];
      if ((a & 0xc0) === 0x80) continue;
      const need = a >= 0xc2 && a < 0xe0 ? 2 : a >= 0xe0 && a < 0xf0 ? 3 : a >= 0xf0 && a < 0xf5 ? 4 : 1;
      return need > k ? k : 0;
    }
    return 0;
  };
  g.TextDecoder = g.TextDecoder || class TextDecoder {
    constructor(label = 'utf-8', options = {}) { this.fatal = !!options.fatal; this.ignoreBOM = !!options.ignoreBOM; this._held = []; this._begun = false; }
    get encoding() { return 'utf-8'; }
    decode(input, options = {}) {
      const view = !input ? [] : ArrayBuffer.isView(input) ? new Uint8Array(input.buffer, input.byteOffset, input.byteLength) : new Uint8Array(input);
      let all = this._held.concat(Array.from(view));
      const keep = options.stream ? incomplete(all) : 0;
      this._held = all.slice(all.length - keep);
      all = all.slice(0, all.length - keep);
      let text = unutf8(all);
      if (this.fatal && text.includes('\ufffd') && !all.some((x, i) => x === 0xef && all[i + 1] === 0xbf && all[i + 2] === 0xbd)) throw new TypeError('The encoded data was not valid for encoding utf-8');
      if (!this._begun && !this.ignoreBOM && text.charCodeAt(0) === 0xfeff) text = text.slice(1);
      this._begun = options.stream ? this._begun || all.length > 0 : false;
      return text;
    }
  };

  const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  const base64 = (b) => {
    let s = '';
    for (let i = 0; i < b.length; i += 3) {
      const n = (b[i] << 16) | ((b[i + 1] || 0) << 8) | (b[i + 2] || 0);
      s += B64[n >> 18] + B64[(n >> 12) & 63] + (i + 1 < b.length ? B64[(n >> 6) & 63] : '=') + (i + 2 < b.length ? B64[n & 63] : '=');
    }
    return s;
  };
  const unbase64 = (s) => {
    const out = [];
    let n = 0, bits = 0;
    for (const ch of String(s).replace(/-/g, '+').replace(/_/g, '/')) {
      if (ch === '=') break;
      const v = B64.indexOf(ch);
      if (v < 0) continue;
      n = ((n << 6) | v) & 0xffffff;
      bits += 6;
      if (bits >= 8) { bits -= 8; out.push((n >> bits) & 255); }
    }
    return out;
  };
  g.btoa = g.btoa || ((s) => base64([...String(s)].map((c) => { if (c.charCodeAt(0) > 255) throw new Error('Invalid character'); return c.charCodeAt(0); })));
  g.atob = g.atob || ((s) => String.fromCharCode(...unbase64(s)));

  /* Buffer */
  const enc = (e) => String(e || 'utf8').toLowerCase().replace('-', '');
  const bytes = (s, e) => {
    switch (enc(e)) {
      case 'base64': case 'base64url': return unbase64(s);
      case 'hex': { const out = []; for (let i = 0; i + 1 < s.length; i += 2) { const v = parseInt(s.slice(i, i + 2), 16); if (isNaN(v)) break; out.push(v); } return out; }
      case 'latin1': case 'binary': case 'ascii': return [...s].map((c) => c.charCodeAt(0) & 255);
      case 'utf16le': case 'ucs2': { const out = []; for (let i = 0; i < s.length; i++) out.push(s.charCodeAt(i) & 255, s.charCodeAt(i) >> 8); return out; }
      default: return utf8(s);
    }
  };
  class Buffer extends Uint8Array {
    static from(v, a, b) {
      if (typeof v === 'string') { const x = bytes(v, a); const out = new Buffer(x.length); out.set(x); return out; }
      if (v instanceof ArrayBuffer) return new Buffer(v, a || 0, b === undefined ? v.byteLength - (a || 0) : b);
      const src = v && v.type === 'Buffer' ? v.data : Array.from(v);
      const out = new Buffer(src.length); out.set(src); return out;
    }
    static alloc(n, fill, e) { const out = new Buffer(n); if (fill !== undefined) out.fill(fill, 0, n, e); return out; }
    static allocUnsafe(n) { return new Buffer(n); }
    static isBuffer(v) { return v instanceof Buffer; }
    static byteLength(v, e) { return typeof v === 'string' ? bytes(v, e).length : v.byteLength; }
    static concat(list, n) {
      const total = n === undefined ? list.reduce((t, x) => t + x.length, 0) : n;
      const out = new Buffer(total);
      let at = 0;
      for (const x of list) { if (at >= total) break; out.set(x.subarray(0, total - at), at); at += Math.min(x.length, total - at); }
      return out;
    }
    static compare(a, b) { for (let i = 0; i < Math.min(a.length, b.length); i++) if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1; return Math.sign(a.length - b.length); }
    toString(e, start = 0, end = this.length) {
      const b = Array.prototype.slice.call(this, start, end);
      switch (enc(e)) {
        case 'base64': return base64(b);
        case 'base64url': return base64(b).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
        case 'hex': return b.map((x) => x.toString(16).padStart(2, '0')).join('');
        case 'latin1': case 'binary': return String.fromCharCode(...b);
        case 'ascii': return String.fromCharCode(...b.map((x) => x & 127));
        case 'utf16le': case 'ucs2': { let s = ''; for (let i = 0; i + 1 < b.length; i += 2) s += String.fromCharCode(b[i] | (b[i + 1] << 8)); return s; }
        default: return unutf8(b);
      }
    }
    toJSON() { return { type: 'Buffer', data: Array.from(this) }; }
    slice(a, b) { return this.subarray(a, b); }
    equals(o) { return Buffer.compare(this, o) === 0; }
    fill(v, a = 0, b = this.length, e) {
      if (typeof v === 'string') { const x = bytes(v, e); for (let i = a; i < b; i++) this[i] = x.length ? x[(i - a) % x.length] : 0; return this; }
      return super.fill(v, a, b);
    }
    write(s, off = 0, len, e) {
      if (typeof off === 'string') { e = off; off = 0; }
      const x = bytes(s, e).slice(0, Math.min(len === undefined ? this.length - off : len, this.length - off));
      this.set(x, off); return x.length;
    }
    readUInt8(o = 0) { return this[o]; }
    readUInt16BE(o = 0) { return (this[o] << 8) | this[o + 1]; }
    readUInt32BE(o = 0) { return this[o] * 0x1000000 + ((this[o + 1] << 16) | (this[o + 2] << 8) | this[o + 3]); }
    writeUInt8(v, o = 0) { this[o] = v; return o + 1; }
    writeUInt16BE(v, o = 0) { this[o] = v >>> 8; this[o + 1] = v; return o + 2; }
    writeUInt32BE(v, o = 0) { this[o] = v >>> 24; this[o + 1] = v >>> 16; this[o + 2] = v >>> 8; this[o + 3] = v; return o + 4; }
  }
  g.Buffer = Buffer;

  /* URL, after the WHATWG standard for the parts learners meet */
  const SPECIAL = { 'http:': '80', 'https:': '443', 'ws:': '80', 'wss:': '443', 'ftp:': '21', 'file:': '' };
  const encodeSet = (s, set) => [...s].map((c) => {
    const n = c.codePointAt(0);
    return n <= 32 || n > 126 || set.includes(c) ? utf8(c).map((x) => '%' + x.toString(16).toUpperCase().padStart(2, '0')).join('') : c;
  }).join('');
  const ipv4 = (host) => {
    const parts = host.split('.');
    if (parts[parts.length - 1] === '') parts.pop();
    const num = (p) => (/^0x[0-9a-f]*$/i.test(p) ? parseInt(p.slice(2) || '0', 16) : /^0[0-7]+$/.test(p) ? parseInt(p, 8) : /^(0|[1-9]\d*)$/.test(p) ? Number(p) : NaN);
    if (!parts.length || !/^(0x[0-9a-f]*|\d+)$/i.test(parts[parts.length - 1])) return host;
    const n = parts.map(num);
    const last = n.pop();
    if (parts.length > 4 || n.some((x) => !(x <= 255)) || !(last < 256 ** (4 - n.length))) throw new TypeError('Invalid URL');
    let v = last;
    n.forEach((x, i) => { v += x * 256 ** (3 - i); });
    return [24, 16, 8, 0].map((s) => Math.floor(v / 2 ** s) % 256).join('.');
  };
  const hostname = (h, special) => {
    if (h.startsWith('[')) { if (!/^\[[0-9a-f:.]+\]$/i.test(h)) throw new TypeError('Invalid URL'); return h.toLowerCase(); }
    if (!special) return encodeSet(h, '');
    let d;
    try { d = decodeURIComponent(h).toLowerCase(); } catch (e) { throw new TypeError('Invalid URL'); }
    if (/[\u0000-\u0020#%/:<>?@[\\\]^|\u007f]/.test(d)) throw new TypeError('Invalid URL');
    return ipv4(d);
  };
  const dots = (path) => {
    const out = [];
    const parts = path.split('/').slice(1);
    parts.forEach((p, i) => {
      const low = p.toLowerCase().replace(/%2e/g, '.');
      if (low === '..') { out.pop(); if (i === parts.length - 1) out.push(''); } else if (low === '.') { if (i === parts.length - 1) out.push(''); } else out.push(encodeSet(p, '"<>`{}#?'));
    });
    return '/' + out.join('/');
  };
  class URLSearchParams {
    constructor(init = '') {
      this._l = [];
      this._url = null;
      if (typeof init === 'string') this._parse(init.replace(/^\?/, ''));
      else if (init && typeof init[Symbol.iterator] === 'function') for (const [k, v] of init) this._l.push([String(k), String(v)]);
      else for (const k of Object.keys(init || {})) this._l.push([k, String(init[k])]);
    }
    _parse(q) {
      const dec = (s) => unutf8(bytesOfForm(s));
      this._l = q.split('&').filter(Boolean).map((p) => { const i = p.indexOf('='); return i < 0 ? [dec(p), ''] : [dec(p.slice(0, i)), dec(p.slice(i + 1))]; });
    }
    toString() {
      const e = (s) => utf8(s).map((x) => (x === 32 ? '+' : /[A-Za-z0-9*\-._]/.test(String.fromCharCode(x)) ? String.fromCharCode(x) : '%' + x.toString(16).toUpperCase().padStart(2, '0'))).join('');
      return this._l.map(([k, v]) => e(k) + '=' + e(v)).join('&');
    }
    _changed() { if (this._url) { const s = this.toString(); this._url.query = s ? '?' + s : ''; } }
    get(k) { const x = this._l.find((p) => p[0] === String(k)); return x ? x[1] : null; }
    getAll(k) { return this._l.filter((p) => p[0] === String(k)).map((p) => p[1]); }
    has(k) { return this._l.some((p) => p[0] === String(k)); }
    append(k, v) { this._l.push([String(k), String(v)]); this._changed(); }
    set(k, v) { const i = this._l.findIndex((p) => p[0] === String(k)); this._l = this._l.filter((p, j) => p[0] !== String(k) || j === i); if (i < 0) this._l.push([String(k), String(v)]); else this._l[this._l.findIndex((p) => p[0] === String(k))][1] = String(v); this._changed(); }
    delete(k) { this._l = this._l.filter((p) => p[0] !== String(k)); this._changed(); }
    sort() { this._l.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0)); this._changed(); }
    forEach(f) { this._l.forEach(([k, v]) => f(v, k, this)); }
    get size() { return this._l.length; }
    *entries() { for (const p of this._l) yield [p[0], p[1]]; }
    *keys() { for (const p of this._l) yield p[0]; }
    *values() { for (const p of this._l) yield p[1]; }
    [Symbol.iterator]() { return this.entries(); }
  }
  const bytesOfForm = (s) => {
    const out = [];
    for (let i = 0; i < s.length; i++) {
      if (s[i] === '+') out.push(32);
      else if (s[i] === '%' && /^[0-9a-f]{2}$/i.test(s.slice(i + 1, i + 3))) { out.push(parseInt(s.slice(i + 1, i + 3), 16)); i += 2; }
      else { const c = String.fromCodePoint(s.codePointAt(i)); out.push(...utf8(c)); i += c.length - 1; }
    }
    return out;
  };
  class URL {
    constructor(input, base) {
      let s = String(input).replace(/^[\u0000-\u0020]+|[\u0000-\u0020]+$/g, '').replace(/[\t\n\r]/g, '');
      const b = base === undefined ? null : base instanceof URL ? base : new URL(base);
      let scheme = /^([A-Za-z][A-Za-z0-9+.-]*):/.exec(s);
      let protocol = scheme ? scheme[1].toLowerCase() + ':' : '';
      if (scheme) s = s.slice(scheme[0].length);
      const relative = !protocol || (b && protocol === b.protocol && protocol in SPECIAL && !/^[/\\]{2}/.test(s));
      if (relative && !b) throw Object.assign(new TypeError('Invalid URL'), { code: 'ERR_INVALID_URL' });
      if (relative) protocol = b.protocol;
      const special = protocol in SPECIAL;
      const hash = s.indexOf('#') < 0 ? '' : s.slice(s.indexOf('#'));
      s = s.slice(0, s.length - hash.length);
      let query = s.indexOf('?') < 0 ? '' : s.slice(s.indexOf('?'));
      s = s.slice(0, s.length - query.length);
      if (special) s = s.replace(/\\/g, '/');
      let user = '', pass = '', host = '', port = '', path = '', authority = null;
      if (relative && !s.startsWith('//')) {
        ({ username: user, password: pass, _host: host, port } = b);
        if (s.startsWith('/')) path = dots(s);
        else if (s) path = dots(b.pathname.slice(0, b.pathname.lastIndexOf('/') + 1) + s);
        else { path = b.pathname; if (!query) query = b.search; }
      } else if (special && protocol !== 'file:') {
        const rest = s.replace(/^\/*/, '');
        const cut = rest.indexOf('/');
        authority = cut < 0 ? rest : rest.slice(0, cut);
        path = dots(cut < 0 ? '/' : rest.slice(cut));
      } else if (s.startsWith('//')) {
        const cut = s.indexOf('/', 2);
        authority = cut < 0 ? s.slice(2) : s.slice(2, cut);
        path = cut < 0 ? (special ? '/' : '') : dots(s.slice(cut));
      } else path = s.startsWith('/') ? dots(s) : encodeSet(s, '').replace(/%20/g, ' ');
      if (authority !== null) {
        const at = authority.lastIndexOf('@');
        if (at >= 0) {
          const info = authority.slice(0, at);
          const colon = info.indexOf(':');
          user = encodeSet(colon < 0 ? info : info.slice(0, colon), '"#<>?`{}/:;=@[\\]^|');
          pass = colon < 0 ? '' : encodeSet(info.slice(colon + 1), '"#<>?`{}/:;=@[\\]^|');
          authority = authority.slice(at + 1);
        }
        const m = /^(\[[^\]]*\]|[^:]*)(?::(.*))?$/.exec(authority);
        if (!m || (m[2] && (!/^\d+$/.test(m[2]) || Number(m[2]) > 65535))) throw new TypeError('Invalid URL');
        host = hostname(m[1], special);
        port = m[2] ? String(Number(m[2])) : '';
        if (port === SPECIAL[protocol]) port = '';
        if (special && protocol !== 'file:' && !host) throw new TypeError('Invalid URL');
      }
      this.protocol = protocol;
      this.username = user;
      this.password = pass;
      this._host = host;
      this.port = port;
      this.pathname = path;
      this._authority = authority !== null || (relative && b._authority);
      this.query = query && query !== '?' ? '?' + encodeSet(query.slice(1), special ? '"#<>\'' : '"#<>') : '';
      this.hash = hash && hash !== '#' ? '#' + encodeSet(hash.slice(1), '"<>`') : '';
      this.searchParams = new URLSearchParams(this.query);
      this.searchParams._url = this;
    }
    static canParse(u, b) { try { new URL(u, b); return true; } catch (e) { return false; } }
    get hostname() { return this._host; }
    set hostname(v) { this._host = hostname(String(v), this.protocol in SPECIAL); }
    get host() { return this._host + (this.port ? ':' + this.port : ''); }
    get search() { return this.query; }
    set search(v) { const s = String(v).replace(/^\?/, ''); this.query = s ? '?' + s : ''; this.searchParams._parse(s); }
    get origin() { return this.protocol in SPECIAL && this.protocol !== 'file:' ? this.protocol + '//' + this.host : 'null'; }
    get href() {
      const auth = this.username || this.password ? this.username + (this.password ? ':' + this.password : '') + '@' : '';
      return this.protocol + (this._authority || this.protocol === 'file:' ? '//' + auth + this.host : '') + this.pathname + this.query + this.hash;
    }
    toString() { return this.href; }
    toJSON() { return this.href; }
  }
  g.URL = URL;
  g.URLSearchParams = URLSearchParams;

  /* AbortController */
  const abortError = () => Object.assign(new Error('This operation was aborted'), { name: 'AbortError', code: 20 });
  class AbortSignal {
    constructor() { this.aborted = false; this.reason = undefined; this.onabort = null; this._on = []; }
    addEventListener(type, fn, opts) { if (type === 'abort' && !this._on.some((l) => l.fn === fn)) this._on.push({ fn, once: !!(opts && opts.once) }); }
    removeEventListener(type, fn) { if (type === 'abort') this._on = this._on.filter((l) => l.fn !== fn); }
    throwIfAborted() { if (this.aborted) throw this.reason; }
    _abort(reason) {
      if (this.aborted) return;
      this.aborted = true;
      this.reason = reason === undefined ? abortError() : reason;
      const event = { type: 'abort', target: this };
      if (this.onabort) this.onabort(event);
      for (const l of this._on.slice()) { if (l.once) this.removeEventListener('abort', l.fn); typeof l.fn === 'function' ? l.fn.call(this, event) : l.fn.handleEvent(event); }
    }
    static abort(reason) { const s = new AbortSignal(); s._abort(reason); return s; }
    static timeout(ms) { const s = new AbortSignal(); g.setTimeout(() => s._abort(Object.assign(new Error('The operation was aborted due to timeout'), { name: 'TimeoutError' })), ms); return s; }
    static any(list) { const s = new AbortSignal(); for (const x of list) { if (x.aborted) { s._abort(x.reason); break; } x.addEventListener('abort', () => s._abort(x.reason), { once: true }); } return s; }
  }
  g.AbortSignal = AbortSignal;
  g.AbortController = class AbortController { constructor() { this.signal = new AbortSignal(); } abort(reason) { this.signal._abort(reason); } };

  /* localeCompare without ICU: punctuation, then digits, then letters; accents and case only break ties */
  const rank = (c) => (/\s/.test(c) ? 0 : /\p{L}/u.test(c) ? 3 : /\p{N}/u.test(c) ? 2 : 1);
  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const levels = (s, numeric) => {
    const base = s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
    const primary = (numeric ? base.match(/\d+|[^\d]/gu) : [...base]) || [];
    return { primary, accents: s.normalize('NFD').toLowerCase() };
  };
  String.prototype.localeCompare = function (other, locales, options) {
    const a = String(this), b = String(other), o = options || {};
    const x = levels(a, o.numeric), y = levels(b, o.numeric);
    for (let i = 0; i < Math.min(x.primary.length, y.primary.length); i++) {
      const p = x.primary[i], q = y.primary[i];
      if (p === q) continue;
      if (o.numeric && /^\d/.test(p) && /^\d/.test(q)) { if (Number(p) !== Number(q)) return cmp(Number(p), Number(q)); continue; }
      return cmp(rank(p[0]), rank(q[0])) || cmp(p, q);
    }
    if (x.primary.length !== y.primary.length) return cmp(x.primary.length, y.primary.length);
    if (o.sensitivity === 'base') return 0;
    if (x.accents !== y.accents) return cmp(x.accents, y.accents);
    if (o.sensitivity === 'accent') return 0;
    for (let i = 0; i < Math.min(a.length, b.length); i++) if (a[i] !== b[i]) return a[i] === a[i].toLowerCase() ? -1 : 1;
    return 0;
  };
})(globalThis);
