"""Node.js server-side coding tasks, one per academy lab (read by scripts/build_coding_labs.py)."""
import json

LABS = []


def J(value):
    return json.dumps(value)


def E(body):
    """Run `body` (statements ending in a return) and report a thrown error as 'error:<message>'."""
    return "(()=>{try{" + body + "}catch(e){return 'error:'+e.message}})()"


def lab(slug, title, signature, task, ref, cases):
    fn = signature.split("(")[0]
    LABS.append({
        "slug": "academy-nodejs-" + slug,
        "title": "Node: " + title,
        "fn": fn,
        "task": task,
        "starter": "function " + signature + " {\n  // TODO\n}",
        "ref": ref.strip("\n"),
        "cases": [[c, J(v)] for c, v in cases],
    })


# ---------------------------------------------------------------- Harden / automation-security
lab("017-automation-security-2", "block path traversal in a file server", "safeJoinPath(root, userPath)",
"""Implement safeJoinPath(root, userPath) to resolve a requested file inside a static root without allowing traversal.
root is an absolute POSIX path with no trailing slash (for example '/srv/public'). userPath is the URL-encoded path from the request.
Decode userPath once with decodeURIComponent; if decoding fails, or the decoded text contains a NUL character, return null.
Then treat it as relative to root (leading slashes are ignored), split on '/', drop empty and '.' segments, and let '..' remove the previous segment.
If '..' would climb above root at any point, return null. Otherwise return root plus '/' plus the remaining segments joined by '/', or root itself when nothing remains.
Do not use any modules.""",
r"""
function safeJoinPath(root, userPath) {
  let decoded;
  try { decoded = decodeURIComponent(userPath); } catch (e) { return null; }
  if (decoded.includes('\0')) return null;
  const out = [];
  for (const seg of decoded.split('/')) {
    if (seg === '' || seg === '.') continue;
    if (seg === '..') { if (!out.length) return null; out.pop(); } else out.push(seg);
  }
  return out.length ? root + '/' + out.join('/') : root;
}""",
[("safeJoinPath('/srv/public','css/app.css')", "/srv/public/css/app.css"),
 ("safeJoinPath('/srv/public','../etc/passwd')", None),
 ("safeJoinPath('/srv/public','%2e%2e%2fsecret')", None),
 ("safeJoinPath('/srv/public','/a/./b/../c')", "/srv/public/a/c"),
 ("safeJoinPath('/srv/public','a/../..')", None),
 ("safeJoinPath('/srv/public','%E0%A4%A')", None),
 ("safeJoinPath('/srv/public','x%00.png')", None),
 ("safeJoinPath('/srv/public','//')", "/srv/public"),
 ("safeJoinPath('/srv/public','..notes/a')", "/srv/public/..notes/a")])

lab("027-automation-security-3", "quote arguments for a shell command", "shellCommand(argv)",
"""Implement shellCommand(argv) to turn an argument array into one POSIX shell command line that cannot be injected.
Join the arguments with single spaces. An argument made only of the characters A-Z a-z 0-9 _ . / : = @ - (at least one of them) stays as it is.
Every other argument, including the empty string, is wrapped in single quotes, and each single quote inside it is written as '\\'' (close quote, backslash quote, open quote).
Throw Error('invalid argument') if argv is empty, or if any element is not a string or contains a NUL character.""",
r"""
function shellCommand(argv) {
  if (!argv.length || argv.some(a => typeof a !== 'string' || a.includes('\0'))) throw new Error('invalid argument');
  return argv.map(a => /^[A-Za-z0-9_.\/:=@-]+$/.test(a) ? a : "'" + a.split("'").join("'\\''") + "'").join(' ');
}""",
[("shellCommand(['tar','-czf','out.tgz','my dir'])", "tar -czf out.tgz 'my dir'"),
 ("shellCommand(['echo','$(rm -rf /)'])", "echo '$(rm -rf /)'"),
 ("shellCommand(['echo',\"it's\"])", "echo 'it'\\''s'"),
 ("shellCommand(['grep',''])", "grep ''"),
 ("shellCommand(['ls','a;b','*.js'])", "ls 'a;b' '*.js'"),
 (E("return shellCommand([])"), "error:invalid argument"),
 (E("return shellCommand(['cat',5])"), "error:invalid argument"),
 (E("return shellCommand(['cat','a\\u0000b'])"), "error:invalid argument")])

lab("037-automation-security-4", "stop open redirects after login", "safeRedirect(target, allowedHosts)",
"""Implement safeRedirect(target, allowedHosts) to choose a redirect location that cannot send users to an untrusted site.
Return target unchanged when it is a local path: it starts with a single '/', the second character is neither '/' nor '\\', and it contains no '\\', CR or LF anywhere.
Return target unchanged when it parses with new URL(target), its protocol is 'https:', it has no username or password, and its hostname is exactly one of allowedHosts.
In every other case (including non-strings and unparsable values) return '/'.""",
r"""
function safeRedirect(target, allowedHosts) {
  if (typeof target !== 'string' || /[\\\r\n]/.test(target)) return '/';
  if (target.startsWith('/')) return target.startsWith('//') ? '/' : target;
  try {
    const u = new URL(target);
    if (u.protocol === 'https:' && !u.username && !u.password && allowedHosts.includes(u.hostname)) return target;
  } catch (e) { return '/'; }
  return '/';
}""",
[("safeRedirect('/account?tab=1', ['app.example.com'])", "/account?tab=1"),
 ("safeRedirect('//evil.test/x', ['app.example.com'])", "/"),
 ("safeRedirect('/\\\\evil.test', ['app.example.com'])", "/"),
 ("safeRedirect('https://app.example.com/home', ['app.example.com'])", "https://app.example.com/home"),
 ("safeRedirect('https://app.example.com.evil.test/', ['app.example.com'])", "/"),
 ("safeRedirect('https://app.example.com@evil.test/', ['app.example.com'])", "/"),
 ("safeRedirect('http://app.example.com/', ['app.example.com'])", "/"),
 ("safeRedirect('javascript:alert(1)', ['app.example.com'])", "/"),
 ("safeRedirect(undefined, ['app.example.com'])", "/")])

lab("047-automation-security-5", "merge request JSON without prototype pollution", "safeMerge(target, source)",
"""Implement safeMerge(target, source) to deep-merge untrusted JSON into a settings object and return a new object.
For each own key of source, in order: skip the keys '__proto__', 'constructor' and 'prototype' at every depth.
When both the existing value and the new value are plain objects (not null, not arrays), merge them recursively; otherwise the new value replaces the old one.
A plain object that has no existing object to merge into must still be copied through the same key filtering.
Neither target nor source may be modified, and Object.prototype must stay untouched.""",
r"""
function safeMerge(target, source) {
  const plain = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const out = { ...target };
  for (const key of Object.keys(source)) {
    if (['__proto__', 'constructor', 'prototype'].includes(key)) continue;
    const value = source[key];
    if (plain(value)) out[key] = safeMerge(Object.prototype.hasOwnProperty.call(out, key) && plain(out[key]) ? out[key] : {}, value);
    else out[key] = value;
  }
  return out;
}""",
[("safeMerge({a:1,db:{host:'x'}}, {db:{port:5}})", {"a": 1, "db": {"host": "x", "port": 5}}),
 ("(()=>{const r=safeMerge({}, JSON.parse('{\"__proto__\":{\"admin\":true}}'));return [({}).admin===true, r.admin===true, Object.keys(r).length]})()", [False, False, 0]),
 ("safeMerge({}, JSON.parse('{\"a\":{\"constructor\":{\"prototype\":{\"x\":1}},\"b\":2}}'))", {"a": {"b": 2}}),
 ("safeMerge({list:[1,2]}, {list:[3]})", {"list": [3]}),
 ("safeMerge({a:{b:1}}, {a:null})", {"a": None}),
 ("(()=>{const t={a:{b:1}};const s={a:{c:2}};safeMerge(t,s);return [t,s]})()", [{"a": {"b": 1}}, {"a": {"c": 2}}])])

lab("057-automation-security-6", "block internal addresses for outbound webhooks", "isBlockedAddress(ip)",
"""Implement isBlockedAddress(ip) to guard an outbound webhook sender against server-side request forgery.
ip is the resolved address as a string. A valid IPv4 address is exactly four decimal parts 0-255 with no leading zeros (the single digit 0 is allowed).
Return true for anything that is not a valid IPv4 address or the exceptions below (fail closed).
Return true for IPv4 in 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12 and 192.168.0.0/16, and for any first part of 224 or higher; otherwise false.
The one exception: an IPv4-mapped IPv6 string '::ffff:a.b.c.d' (prefix in any letter case) is judged by its IPv4 part. All other IPv6 strings return true.""",
r"""
function isBlockedAddress(ip) {
  const text = String(ip).replace(/^::ffff:/i, '');
  const parts = text.split('.');
  if (parts.length !== 4 || !parts.every(p => /^(0|[1-9]\d{0,2})$/.test(p) && Number(p) <= 255)) return true;
  const [a, b] = parts.map(Number);
  return a === 0 || a === 10 || a === 127 || a >= 224 || (a === 100 && b >= 64 && b <= 127) ||
    (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
}""",
[("isBlockedAddress('169.254.169.254')", True),
 ("isBlockedAddress('93.184.216.34')", False),
 ("['10.1.2.3','172.31.0.1','172.32.0.1','192.168.1.1','192.169.1.1'].map(isBlockedAddress)", [True, True, False, True, False]),
 ("['100.63.0.1','100.64.0.1','127.8.8.8','0.1.2.3','224.0.0.1'].map(isBlockedAddress)", [False, True, True, True, True]),
 ("['127.1','0177.0.0.1','8.8.8.256','example.com',''].map(isBlockedAddress)", [True, True, True, True, True]),
 ("['::1','::ffff:127.0.0.1','::FFFF:8.8.8.8','2001:db8::1'].map(isBlockedAddress)", [True, True, False, True])])

lab("067-automation-security-7", "check API token scopes with wildcards", "missingScopes(required, granted)",
"""Implement missingScopes(required, granted) to return the scopes a token still lacks for an API route.
Scopes are colon-separated strings such as 'repo:read'. A granted scope covers a required one when they are equal, when the granted scope is '*',
or when the granted scope ends in ':*' and the required scope starts with the text before the '*' (so 'repo:*' covers 'repo:read' and 'repo:hooks:write' but not 'repo' or 'repository:read').
A '*' anywhere else has no special meaning, and a required scope containing '*' is only covered by an identical grant or by a wildcard rule above.
Return the uncovered required scopes in their original order without duplicates (an empty array means access is allowed).""",
r"""
function missingScopes(required, granted) {
  const covers = (g, r) => g === r || g === '*' || (g.endsWith(':*') && r.startsWith(g.slice(0, -1)));
  return [...new Set(required)].filter(r => !granted.some(g => covers(g, r)));
}""",
[("missingScopes(['repo:read','user:write'], ['repo:*'])", ["user:write"]),
 ("missingScopes(['repo:hooks:write'], ['repo:*'])", []),
 ("missingScopes(['repo','repository:read'], ['repo:*'])", ["repo", "repository:read"]),
 ("missingScopes(['a:b','c'], ['*'])", []),
 ("missingScopes(['x:y','x:y'], [])", ["x:y"]),
 ("missingScopes(['repo:read'], ['repo:re*','*:read'])", ["repo:read"]),
 ("missingScopes([], [])", [])])

lab("077-automation-security-8", "build a hardened session cookie", "sessionCookie(name, value, options)",
"""Implement sessionCookie(name, value, options) to build a Set-Cookie header value with safe defaults.
name must be one or more of A-Z a-z 0-9 _ - and otherwise throw Error('invalid name'). The value is encoded with encodeURIComponent.
options (may be omitted) has maxAge (seconds), sameSite ('Strict', 'Lax' or 'None', default 'Lax'), path (default '/') and secure (default true).
Return the parts joined by '; ' in exactly this order: name=value, Max-Age=<n> (only when maxAge is given), Path=<path>, HttpOnly, Secure (only when secure), SameSite=<value>.
Throw Error('invalid maxAge') unless maxAge is a non-negative integer, Error('invalid sameSite') for any other sameSite, Error('invalid path') if path contains ';', CR or LF,
and Error('SameSite=None requires Secure') for that combination. A name starting with '__Host-' additionally requires secure and path '/', else throw Error('invalid __Host- cookie').""",
r"""
function sessionCookie(name, value, options) {
  const { maxAge, sameSite = 'Lax', path = '/', secure = true } = options || {};
  if (!/^[A-Za-z0-9_-]+$/.test(name)) throw new Error('invalid name');
  if (maxAge !== undefined && !(Number.isInteger(maxAge) && maxAge >= 0)) throw new Error('invalid maxAge');
  if (!['Strict', 'Lax', 'None'].includes(sameSite)) throw new Error('invalid sameSite');
  if (/[;\r\n]/.test(path)) throw new Error('invalid path');
  if (sameSite === 'None' && !secure) throw new Error('SameSite=None requires Secure');
  if (name.startsWith('__Host-') && (!secure || path !== '/')) throw new Error('invalid __Host- cookie');
  const parts = [name + '=' + encodeURIComponent(value)];
  if (maxAge !== undefined) parts.push('Max-Age=' + maxAge);
  parts.push('Path=' + path, 'HttpOnly');
  if (secure) parts.push('Secure');
  parts.push('SameSite=' + sameSite);
  return parts.join('; ');
}""",
[("sessionCookie('sid','a b;c')", "sid=a%20b%3Bc; Path=/; HttpOnly; Secure; SameSite=Lax"),
 ("sessionCookie('sid','1',{maxAge:0,sameSite:'Strict',path:'/app',secure:false})", "sid=1; Max-Age=0; Path=/app; HttpOnly; SameSite=Strict"),
 (E("return sessionCookie('a=b','1')"), "error:invalid name"),
 (E("return sessionCookie('a','1',{maxAge:1.5})"), "error:invalid maxAge"),
 (E("return sessionCookie('a','1',{sameSite:'none'})"), "error:invalid sameSite"),
 (E("return sessionCookie('a','1',{path:'/;Domain=x'})"), "error:invalid path"),
 (E("return sessionCookie('a','1',{sameSite:'None',secure:false})"), "error:SameSite=None requires Secure"),
 (E("return sessionCookie('__Host-id','1',{path:'/x'})"), "error:invalid __Host- cookie")])

lab("087-automation-security-9", "verify a webhook timestamp and replay id", "createReplayGuard(toleranceSec)",
"""Implement createReplayGuard(toleranceSec) to reject stale or repeated webhook deliveries (signature checking happens elsewhere).
It returns a function accept(deliveryId, timestampSec, nowSec) that returns one of these strings, checked in this order:
'invalid' when deliveryId is not a non-empty string or timestampSec is not a finite number;
'stale' when timestampSec differs from nowSec by more than toleranceSec in either direction (exactly toleranceSec is allowed);
'replay' when the same deliveryId was already accepted and is still remembered;
'ok' otherwise, after remembering it.
To keep memory bounded, at the start of every call forget each remembered id whose timestamp is older than nowSec - toleranceSec.
accept must also have a method accept.size() returning how many ids are remembered. Rejected deliveries are never remembered.""",
r"""
function createReplayGuard(toleranceSec) {
  const seen = new Map();
  function accept(id, ts, now) {
    for (const [key, t] of seen) if (t < now - toleranceSec) seen.delete(key);
    if (typeof id !== 'string' || !id || !Number.isFinite(ts)) return 'invalid';
    if (Math.abs(now - ts) > toleranceSec) return 'stale';
    if (seen.has(id)) return 'replay';
    seen.set(id, ts);
    return 'ok';
  }
  accept.size = () => seen.size;
  return accept;
}""",
[("(()=>{const a=createReplayGuard(300);return [a('d1',1000,1000),a('d1',1000,1001)]})()", ["ok", "replay"]),
 ("(()=>{const a=createReplayGuard(300);return [a('a',700,1000),a('b',699,1000),a('c',1301,1000),a('d',1300,1000)]})()", ["ok", "stale", "stale", "ok"]),
 ("(()=>{const a=createReplayGuard(60);return [a('',1,1),a(7,1,1),a('x','1',1),a('x',NaN,1),a.size()]})()", ["invalid", "invalid", "invalid", "invalid", 0]),
 ("(()=>{const a=createReplayGuard(10);a('a',100,100);a('b',105,105);const r=a('c',112,112);return [r,a.size()]})()", ["ok", 2]),
 ("(()=>{const a=createReplayGuard(10);a('a',100,100);return [a('a',100,111),a.size()]})()", ["stale", 0]),
 ("(()=>{const a=createReplayGuard(10);return [a('a',0,100),a('a',100,100)]})()", ["stale", "ok"])])

lab("097-automation-security-10", "validate child process arguments", "buildGitLogArgs(options)",
"""Implement buildGitLogArgs(options) to build the argument array for execFile('git', args) from user input without option injection.
options is {branch, limit, file}. branch is required: it must match A-Z a-z 0-9 . _ / - only, must not start with '-' or '/', and must not contain '..'; otherwise throw Error('invalid branch').
limit is optional (default 20) and must be an integer from 1 to 500, otherwise throw Error('invalid limit').
file is optional: when present it must be a non-empty relative path with no NUL character and no '..' segment, and must not start with '/'; otherwise throw Error('invalid file').
Return ['log', '--max-count=<limit>', <branch>, '--'] followed by file when given (the '--' is always present).
Any other key in options must throw Error('unknown option: <key>'), checked before the other rules.""",
r"""
function buildGitLogArgs(options) {
  for (const key of Object.keys(options)) if (!['branch', 'limit', 'file'].includes(key)) throw new Error('unknown option: ' + key);
  const { branch, limit = 20, file } = options;
  if (typeof branch !== 'string' || !/^[A-Za-z0-9._\/-]+$/.test(branch) || /^[-\/]/.test(branch) || branch.includes('..')) throw new Error('invalid branch');
  if (!Number.isInteger(limit) || limit < 1 || limit > 500) throw new Error('invalid limit');
  const args = ['log', '--max-count=' + limit, branch, '--'];
  if (file !== undefined) {
    if (typeof file !== 'string' || !file || file.startsWith('/') || file.includes('\0') || file.split('/').includes('..')) throw new Error('invalid file');
    args.push(file);
  }
  return args;
}""",
[("buildGitLogArgs({branch:'release/1.2'})", ["log", "--max-count=20", "release/1.2", "--"]),
 ("buildGitLogArgs({branch:'main',limit:5,file:'-rf'})", ["log", "--max-count=5", "main", "--", "-rf"]),
 (E("return buildGitLogArgs({branch:'--output=/etc/x'})"), "error:invalid branch"),
 (E("return buildGitLogArgs({branch:'a..b'})"), "error:invalid branch"),
 (E("return buildGitLogArgs({branch:'main',limit:'5'})"), "error:invalid limit"),
 (E("return buildGitLogArgs({branch:'main',limit:501})"), "error:invalid limit"),
 (E("return buildGitLogArgs({branch:'main',file:'a/../../x'})"), "error:invalid file"),
 (E("return buildGitLogArgs({branch:'main',exec:'sh'})"), "error:unknown option: exec")])

# ---------------------------------------------------------------- Build / operate-env-config
lab("013-operate-env-config-2", "parse a boolean feature flag", "envBool(raw, fallback)",
"""Implement envBool(raw, fallback) to read a boolean environment variable strictly.
raw is a string or undefined. After trimming and lower-casing: '1', 'true', 'yes' and 'on' give true; '0', 'false', 'no' and 'off' give false.
When raw is undefined or blank, return fallback. Any other text must throw Error('invalid boolean: <raw>') using the original, untrimmed raw, so that typos do not silently disable a feature.""",
r"""
function envBool(raw, fallback) {
  const v = (raw === undefined ? '' : raw).trim().toLowerCase();
  if (v === '') return fallback;
  if (['1', 'true', 'yes', 'on'].includes(v)) return true;
  if (['0', 'false', 'no', 'off'].includes(v)) return false;
  throw new Error('invalid boolean: ' + raw);
}""",
[("envBool('false', true)", False),
 ("[' YES ','On','1','TRUE'].map(v=>envBool(v,false))", [True, True, True, True]),
 ("['0','no','OFF'].map(v=>envBool(v,true))", [False, False, False]),
 ("[envBool(undefined,true), envBool('   ',false)]", [True, False]),
 (E("return envBool('ture', false)"), "error:invalid boolean: ture"),
 (E("return envBool(' 2 ', false)"), "error:invalid boolean:  2 ")])

lab("023-operate-env-config-3", "parse the contents of a .env file", "parseDotenv(text)",
"""Implement parseDotenv(text) to turn the contents of a .env file into an object of strings.
Process lines split on '\\n' (a trailing '\\r' is removed). Trim each line; skip blank lines and lines starting with '#'. A leading 'export ' is ignored.
A valid line is KEY=VALUE where KEY matches [A-Za-z_][A-Za-z0-9_]* (spaces around '=' are allowed); skip lines that are not valid. Only the first '=' separates.
A value starting with a double quote ends at the next double quote and turns the two characters \\n into a newline. A value starting with a single quote ends at the next single quote and is taken literally.
An unquoted value ends before the first '#' that follows whitespace, then is trimmed. A later duplicate key wins.""",
r"""
function parseDotenv(text) {
  const out = {};
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const m = line.replace(/^export\s+/, '').match(/^([A-Za-z_]\w*)\s*=\s*(.*)$/);
    if (!m) continue;
    let value = m[2], q;
    if ((q = value.match(/^"([^"]*)"/))) value = q[1].split('\\n').join('\n');
    else if ((q = value.match(/^'([^']*)'/))) value = q[1];
    else value = value.split(/\s#/)[0].trim();
    out[m[1]] = value;
  }
  return out;
}""",
[("parseDotenv('PORT=3000\\n# note\\nexport NAME = api ')", {"PORT": "3000", "NAME": "api"}),
 ("parseDotenv('URL=postgres://h/db?x=1&y=2')", {"URL": "postgres://h/db?x=1&y=2"}),
 ("parseDotenv('A=abc # comment\\nB=abc#tag\\nC=\"x # y\" # z')", {"A": "abc", "B": "abc#tag", "C": "x # y"}),
 ("parseDotenv('K=\"l1\\\\nl2\"\\r\\nL=\\'l1\\\\nl2\\'')", {"K": "l1\nl2", "L": "l1\\nl2"}),
 ("parseDotenv('1BAD=x\\nnoequals\\nE=\\nD=1\\nD=2')", {"E": "", "D": "2"}),
 ("parseDotenv('')", {})])

lab("033-operate-env-config-4", "parse a timeout like 1h30m", "parseDurationMs(text)",
"""Implement parseDurationMs(text) to convert a duration setting such as '1h30m' or '250ms' into milliseconds.
The units are 'd', 'h', 'm', 's' and 'ms'. The string is one or more <non-negative integer><unit> pairs with nothing between or around them,
and units must appear from largest to smallest with each unit used at most once. A string that is only digits means milliseconds.
Anything else (empty string, unknown unit, wrong order, repeated unit, decimals, spaces) throws Error('invalid duration').""",
r"""
function parseDurationMs(text) {
  if (/^\d+$/.test(text)) return Number(text);
  const m = String(text).match(/^(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+)s)?(?:(\d+)ms)?$/);
  if (!text || !m) throw new Error('invalid duration');
  return [86400000, 3600000, 60000, 1000, 1].reduce((t, unit, i) => t + Number(m[i + 1] || 0) * unit, 0);
}""",
[("parseDurationMs('1h30m')", 5400000),
 ("parseDurationMs('250ms')", 250),
 ("parseDurationMs('2d3h4m5s6ms')", 183845006),
 ("parseDurationMs('1500')", 1500),
 ("parseDurationMs('5m10ms')", 300010),
 (E("return parseDurationMs('30m1h')"), "error:invalid duration"),
 (E("return parseDurationMs('1.5s')"), "error:invalid duration"),
 (E("return parseDurationMs('')"), "error:invalid duration"),
 (E("return parseDurationMs('1s1s')"), "error:invalid duration")])

lab("043-operate-env-config-5", "parse a size limit like 10mb", "parseByteSize(value)",
"""Implement parseByteSize(value) to convert an upload limit setting into a whole number of bytes.
A number input must be a non-negative integer and is returned as is. A string is <number><optional spaces><optional unit>, where number is digits with an optional decimal part
and unit is b, kb, mb or gb in any letter case (1kb = 1024 bytes; no unit means bytes). Leading and trailing whitespace is ignored.
Round the result down to an integer. Everything else (negative, unknown unit, missing number, non-integer number input, other types) returns null.""",
r"""
function parseByteSize(value) {
  if (typeof value === 'number') return Number.isInteger(value) && value >= 0 ? value : null;
  if (typeof value !== 'string') return null;
  const m = value.trim().match(/^(\d+(?:\.\d+)?)\s*(b|kb|mb|gb)?$/i);
  if (!m) return null;
  const units = { b: 1, kb: 1024, mb: 1048576, gb: 1073741824 };
  return Math.floor(Number(m[1]) * units[(m[2] || 'b').toLowerCase()]);
}""",
[("parseByteSize('10mb')", 10485760),
 ("parseByteSize(' 1.5 KB ')", 1536),
 ("[parseByteSize('512'), parseByteSize(2048), parseByteSize('1GB'), parseByteSize('7b')]", [512, 2048, 1073741824, 7]),
 ("parseByteSize('0.3kb')", 307),
 ("['-1kb','10tb','mb','1.kb',''].map(parseByteSize)", [None, None, None, None, None]),
 ("[parseByteSize(-1), parseByteSize(1.5), parseByteSize(null)]", [None, None, None])])

lab("053-operate-env-config-6", "fail fast on missing variables", "requireEnv(env, names)",
"""Implement requireEnv(env, names) to check all required variables at startup and report every problem at once.
A variable is missing when it is not an own property of env, or its value is not a string, or it is blank after trimming.
If any are missing, throw Error('missing env: A, B') listing the missing names sorted alphabetically without duplicates.
Otherwise return a new frozen object containing only the requested names with their trimmed values.""",
r"""
function requireEnv(env, names) {
  const bad = names.filter(n => !Object.prototype.hasOwnProperty.call(env, n) || typeof env[n] !== 'string' || !env[n].trim());
  if (bad.length) throw new Error('missing env: ' + [...new Set(bad)].sort().join(', '));
  const out = {};
  for (const n of names) out[n] = env[n].trim();
  return Object.freeze(out);
}""",
[("requireEnv({HOST:' db ', KEY:'k', EXTRA:'1'}, ['HOST','KEY'])", {"HOST": "db", "KEY": "k"}),
 (E("return requireEnv({B:'  '}, ['C','B','A','C'])"), "error:missing env: A, B, C"),
 (E("return requireEnv({}, ['constructor'])"), "error:missing env: constructor"),
 (E("return requireEnv({N:5}, ['N'])"), "error:missing env: N"),
 ("Object.isFrozen(requireEnv({A:'1'}, ['A']))", True),
 ("requireEnv({}, [])", {})])

lab("063-operate-env-config-7", "expand variable references with defaults", "expandEnvRefs(template, env)",
"""Implement expandEnvRefs(template, env) to substitute variable references inside a config string.
'${NAME}' is replaced by env[NAME]; if NAME is not an own property of env, throw Error('undefined variable: NAME').
'${NAME:-default}' uses the default when NAME is missing or set to the empty string. The default is literal text up to the next '}' and may be empty.
'$$' produces a single '$' (so '$${X}' stays the literal text '${X}'). NAME matches [A-Za-z_][A-Za-z0-9_]*. Any other '$' is left unchanged.
Substituted values are inserted as-is and are not expanded again.""",
r"""
function expandEnvRefs(template, env) {
  return template.replace(/\$\$|\$\{([A-Za-z_]\w*)(?::-([^}]*))?\}/g, (whole, name, fallback) => {
    if (whole === '$$') return '$';
    const has = Object.prototype.hasOwnProperty.call(env, name);
    if (fallback !== undefined) return has && env[name] !== '' ? env[name] : fallback;
    if (!has) throw new Error('undefined variable: ' + name);
    return env[name];
  });
}""",
[("expandEnvRefs('redis://${HOST}:${PORT:-6379}', {HOST:'cache'})", "redis://cache:6379"),
 ("expandEnvRefs('[${A}][${A:-d}][${B:-}]', {A:''})", "[][d][]"),
 ("expandEnvRefs('cost $$5 $${X} $y', {})", "cost $5 ${X} $y"),
 ("expandEnvRefs('${A}', {A:'${B}', B:'no'})", "${B}"),
 ("expandEnvRefs('${P}', {P:'a$&b'})", "a$&b"),
 (E("return expandEnvRefs('x=${NOPE}', {})"), "error:undefined variable: NOPE")])

lab("073-operate-env-config-8", "nest prefixed variables into config", "nestEnv(env, prefix)",
"""Implement nestEnv(env, prefix) to turn variables such as APP__DB__HOST into a nested config object.
Only keys starting with prefix + '__' are used. The rest of the key is split on '__' and every segment is lower-cased; skip the key if any segment is empty.
Convert values: 'true' and 'false' become booleans, a value matching -?digits with an optional decimal part and no leading zeros (such as '0', '-3', '2.5') becomes a number, and everything else stays a string.
Process keys in sorted order. If a key needs an object where a plain value was already stored, or would overwrite an object with a plain value, throw Error('conflicting key: <full env key>').""",
r"""
function nestEnv(env, prefix) {
  const out = {};
  for (const key of Object.keys(env).sort()) {
    if (!key.startsWith(prefix + '__')) continue;
    const path = key.slice(prefix.length + 2).split('__').map(s => s.toLowerCase());
    if (path.includes('')) continue;
    let node = out;
    for (const seg of path.slice(0, -1)) {
      if (node[seg] === undefined) node[seg] = {};
      else if (typeof node[seg] !== 'object') throw new Error('conflicting key: ' + key);
      node = node[seg];
    }
    const leaf = path[path.length - 1], v = env[key];
    if (node[leaf] !== undefined && typeof node[leaf] === 'object') throw new Error('conflicting key: ' + key);
    node[leaf] = v === 'true' ? true : v === 'false' ? false : /^-?(0|[1-9]\d*)(\.\d+)?$/.test(v) ? Number(v) : v;
  }
  return out;
}""",
[("nestEnv({APP__DB__HOST:'pg', APP__DB__PORT:'5432', APP__DEBUG:'false', PATH:'/bin'}, 'APP')", {"db": {"host": "pg", "port": 5432}, "debug": False}),
 ("nestEnv({APP__ZIP:'00501', APP__R:'-2.5', APP__E:'', APP__Z:'0'}, 'APP')", {"zip": "00501", "r": -2.5, "e": "", "z": 0}),
 ("nestEnv({APPX__A:'1', APP_B:'2', APP__C____D:'3'}, 'APP')", {}),
 (E("return nestEnv({APP__DB:'x', APP__DB__HOST:'y'}, 'APP')"), "error:conflicting key: APP__DB__HOST"),
 (E("return nestEnv({APP__A__B:'1', APP__a:'2'}, 'APP')"), "error:conflicting key: APP__a"),
 ("nestEnv({SVC__ON:'true'}, 'SVC')", {"on": True})])

lab("083-operate-env-config-9", "normalize the PORT setting", "listenTarget(value, fallback)",
"""Implement listenTarget(value, fallback) to decide what a server should pass to listen() from the PORT variable.
When value is undefined or an empty string, return {port: fallback}.
A string of digits only from 0 to 65535 returns {port: number}. A string of digits above 65535 throws Error('port out of range').
A string starting with '/' is a unix socket and returns {path: value}; a string starting with '\\\\.\\pipe\\' (a Windows named pipe) does the same.
Anything else (such as '80abc', '-1', '3000.5') throws Error('invalid port').""",
r"""
function listenTarget(value, fallback) {
  if (value === undefined || value === '') return { port: fallback };
  if (/^\d+$/.test(value)) {
    const port = Number(value);
    if (port > 65535) throw new Error('port out of range');
    return { port };
  }
  if (value.startsWith('/') || value.startsWith('\\\\.\\pipe\\')) return { path: value };
  throw new Error('invalid port');
}""",
[("listenTarget('8080', 3000)", {"port": 8080}),
 ("[listenTarget(undefined,3000), listenTarget('',3001), listenTarget('0',3000)]", [{"port": 3000}, {"port": 3001}, {"port": 0}]),
 ("listenTarget('/tmp/app.sock', 3000)", {"path": "/tmp/app.sock"}),
 ("listenTarget(String.raw`\\\\.\\pipe\\api`, 1).path.length", 12),
 (E("return listenTarget('65536', 1)"), "error:port out of range"),
 (E("return listenTarget('80abc', 1)"), "error:invalid port"),
 (E("return listenTarget('-1', 1)"), "error:invalid port")])

lab("093-operate-env-config-10", "read database settings from DATABASE_URL", "databaseConfig(url)",
"""Implement databaseConfig(url) to turn a DATABASE_URL into client settings using the global URL class.
Accept only the protocols 'postgres:', 'postgresql:' and 'mysql:'. Return {client, host, port, database, user, password, ssl}.
client is 'pg' for both postgres protocols and 'mysql2' for mysql. port is the URL port as a number, else 5432 for pg or 3306 for mysql2.
database is the path without its leading '/'. database, user and password are percent-decoded; user and password are '' when absent.
ssl is true only when the query parameter sslmode is 'require', 'verify-ca' or 'verify-full'.
Throw Error('unsupported protocol') for other protocols, Error('missing database') when the database name is empty, and Error('invalid url') when the URL cannot be parsed.""",
r"""
function databaseConfig(url) {
  let u;
  try { u = new URL(url); } catch (e) { throw new Error('invalid url'); }
  if (!['postgres:', 'postgresql:', 'mysql:'].includes(u.protocol)) throw new Error('unsupported protocol');
  const client = u.protocol === 'mysql:' ? 'mysql2' : 'pg';
  const database = decodeURIComponent(u.pathname.slice(1));
  if (!database) throw new Error('missing database');
  return { client, host: u.hostname, port: u.port ? Number(u.port) : client === 'pg' ? 5432 : 3306, database,
    user: decodeURIComponent(u.username), password: decodeURIComponent(u.password),
    ssl: ['require', 'verify-ca', 'verify-full'].includes(u.searchParams.get('sslmode')) };
}""",
[("databaseConfig('postgres://app:p%40ss@db.local:6543/orders?sslmode=require')", {"client": "pg", "host": "db.local", "port": 6543, "database": "orders", "user": "app", "password": "p@ss", "ssl": True}),
 ("databaseConfig('mysql://db/shop')", {"client": "mysql2", "host": "db", "port": 3306, "database": "shop", "user": "", "password": "", "ssl": False}),
 ("(()=>{const c=databaseConfig('postgresql://u@h/my%20db?sslmode=disable');return [c.port,c.database,c.ssl]})()", [5432, "my db", False]),
 (E("return databaseConfig('http://h/db')"), "error:unsupported protocol"),
 (E("return databaseConfig('postgres://h/')"), "error:missing database"),
 (E("return databaseConfig('not a url')"), "error:invalid url")])

# ---------------------------------------------------------------- Optimize / observability-testing
lab("018-observability-testing-2", "compute latency percentiles", "latencyPercentiles(samples, points)",
"""Implement latencyPercentiles(samples, points) to report request latency percentiles with the nearest-rank method.
samples is an array of millisecond values in any order (do not modify it); ignore entries that are not finite numbers or are negative.
points is an array such as [50, 95, 99]; each value is greater than 0 and at most 100.
Return an object with a key 'p<point>' for each point whose value is the sample at rank ceil(point / 100 * n) (1-based) of the ascending sorted samples.
When no valid samples remain, every value is null.""",
r"""
function latencyPercentiles(samples, points) {
  const s = samples.filter(x => Number.isFinite(x) && x >= 0).sort((a, b) => a - b);
  const out = {};
  for (const p of points) out['p' + p] = s.length ? s[Math.ceil(p * s.length / 100) - 1] : null;
  return out;
}""",
[("latencyPercentiles([120,5,9,300,11], [50,95])", {"p50": 11, "p95": 300}),
 ("latencyPercentiles([10,9,8,7,6,5,4,3,2,1], [50,90,99,100])", {"p50": 5, "p90": 9, "p99": 10, "p100": 10}),
 ("latencyPercentiles([42], [1,99])", {"p1": 42, "p99": 42}),
 ("latencyPercentiles([NaN,-4,'7',null,3], [50])", {"p50": 3}),
 ("latencyPercentiles([], [50,99])", {"p50": None, "p99": None}),
 ("(()=>{const s=[3,1,2];latencyPercentiles(s,[50]);return s})()", [3, 1, 2])])

lab("028-observability-testing-3", "write a spy test double", "createSpy(impl)",
"""Implement createSpy(impl) to build a test spy that records how a function was used.
It returns a function that forwards its arguments and `this` to impl (if impl is omitted it returns null) and returns impl's result.
The spy has a calls array; each entry is {args, result} for a call that returned, or {args, error} (the error message) for a call that threw. The error must still be thrown to the caller.
It also has calledWith(...expected), true when some call had exactly those arguments compared with Object.is one by one and the same count,
and reset(), which empties calls.""",
r"""
function createSpy(impl) {
  function spy(...args) {
    try {
      const result = impl ? impl.apply(this, args) : null;
      spy.calls.push({ args, result });
      return result;
    } catch (e) {
      spy.calls.push({ args, error: e.message });
      throw e;
    }
  }
  spy.calls = [];
  spy.calledWith = (...exp) => spy.calls.some(c => c.args.length === exp.length && exp.every((v, i) => Object.is(v, c.args[i])));
  spy.reset = () => { spy.calls.length = 0; };
  return spy;
}""",
[("(()=>{const s=createSpy((a,b)=>a+b);const r=s(2,3);return [r,s.calls]})()", [5, [{"args": [2, 3], "result": 5}]]),
 ("(()=>{const s=createSpy();return [s(1),s.calls.length]})()", [None, 1]),
 ("(()=>{const s=createSpy(()=>{throw new Error('boom')});let m;try{s('x')}catch(e){m=e.message}return [m,s.calls]})()", ["boom", [{"args": ["x"], "error": "boom"}]]),
 ("(()=>{const o={n:7,f:createSpy(function(){return this.n})};return o.f()})()", 7),
 ("(()=>{const s=createSpy();s(1,2);s(NaN);return [s.calledWith(1,2),s.calledWith(1),s.calledWith(1,2,3),s.calledWith(NaN),s.calledWith('1',2)]})()", [True, False, False, True, False]),
 ("(()=>{const s=createSpy();s(1);s.reset();return [s.calls.length,s.calledWith(1)]})()", [0, False])])

lab("038-observability-testing-4", "collect a cumulative histogram", "createHistogram(bounds)",
"""Implement createHistogram(bounds) to collect request durations in Prometheus-style cumulative buckets.
bounds is an array of finite numbers that must be non-empty and strictly increasing, otherwise throw Error('invalid buckets').
Return an object with observe(value) and snapshot(). observe ignores values that are not finite numbers.
snapshot() returns {buckets, count, sum}: buckets is an array of {le, count} for every bound plus a final {le: '+Inf', count};
each count is the number of observations less than or equal to that bound. sum is the total of observed values. snapshot must return a fresh copy each time.""",
r"""
function createHistogram(bounds) {
  if (!bounds.length || !bounds.every((b, i) => Number.isFinite(b) && (i === 0 || b > bounds[i - 1]))) throw new Error('invalid buckets');
  const values = [];
  return {
    observe(v) { if (Number.isFinite(v)) values.push(v); },
    snapshot() {
      const buckets = bounds.map(le => ({ le, count: values.filter(v => v <= le).length }));
      buckets.push({ le: '+Inf', count: values.length });
      return { buckets, count: values.length, sum: values.reduce((a, b) => a + b, 0) };
    },
  };
}""",
[("(()=>{const h=createHistogram([10,100]);[5,10,50,500].forEach(v=>h.observe(v));return h.snapshot()})()", {"buckets": [{"le": 10, "count": 2}, {"le": 100, "count": 3}, {"le": "+Inf", "count": 4}], "count": 4, "sum": 565}),
 ("createHistogram([1]).snapshot()", {"buckets": [{"le": 1, "count": 0}, {"le": "+Inf", "count": 0}], "count": 0, "sum": 0}),
 ("(()=>{const h=createHistogram([1]);h.observe(NaN);h.observe('2');h.observe(Infinity);return h.snapshot().count})()", 0),
 (E("createHistogram([5,5]);return 'ok'"), "error:invalid buckets"),
 (E("createHistogram([]);return 'ok'"), "error:invalid buckets"),
 ("(()=>{const h=createHistogram([1]);const a=h.snapshot();h.observe(0);return [a.count,h.snapshot().count]})()", [0, 1])])

lab("048-observability-testing-5", "render a counter for a metrics endpoint", "renderCounter(name, help, samples)",
"""Implement renderCounter(name, help, samples) to produce Prometheus text exposition for one counter.
name must match [a-zA-Z_:][a-zA-Z0-9_:]*, otherwise throw Error('invalid metric name'). samples is an array of {labels, value}; labels is optional.
The output is '# HELP name help\\n# TYPE name counter\\n' followed by one line per sample: name{k="v",...} value and a newline.
Label names are sorted alphabetically; with no labels omit the braces. In label values escape backslash as \\\\, double quote as \\" and newline as \\n.
In help escape only backslash and newline. A sample whose value is not a finite number >= 0 throws Error('invalid counter value').""",
r"""
function renderCounter(name, help, samples) {
  if (!/^[a-zA-Z_:][a-zA-Z0-9_:]*$/.test(name)) throw new Error('invalid metric name');
  const esc = s => String(s).replace(/\\/g, '\\\\').replace(/\n/g, '\\n');
  let out = '# HELP ' + name + ' ' + esc(help) + '\n# TYPE ' + name + ' counter\n';
  for (const { labels = {}, value } of samples) {
    if (!Number.isFinite(value) || value < 0) throw new Error('invalid counter value');
    const l = Object.keys(labels).sort().map(k => k + '="' + esc(labels[k]).replace(/"/g, '\\"') + '"').join(',');
    out += name + (l ? '{' + l + '}' : '') + ' ' + value + '\n';
  }
  return out;
}""",
[("renderCounter('http_requests_total','Requests',[{labels:{status:'200',method:'GET'},value:3}])", '# HELP http_requests_total Requests\n# TYPE http_requests_total counter\nhttp_requests_total{method="GET",status="200"} 3\n'),
 ("renderCounter('up','U',[{value:1}])", "# HELP up U\n# TYPE up counter\nup 1\n"),
 ("renderCounter('e','a\\nb \"q\"',[{labels:{p:'C:\\\\x \"y\"\\n'},value:0}])", '# HELP e a\\nb "q"\n# TYPE e counter\ne{p="C:\\\\x \\"y\\"\\n"} 0\n'),
 ("renderCounter('n','none',[])", "# HELP n none\n# TYPE n counter\n"),
 (E("return renderCounter('1bad','h',[])"), "error:invalid metric name"),
 (E("return renderCounter('ok','h',[{value:-1}])"), "error:invalid counter value")])

lab("058-observability-testing-6", "fake timers for deterministic tests", "createFakeTimers()",
"""Implement createFakeTimers() to control time in tests without real timers.
It returns {setTimeout(fn, ms), clearTimeout(id), tick(ms), now()}. Time starts at 0.
setTimeout schedules fn at now() + ms (a negative ms counts as 0) and returns a numeric id. clearTimeout cancels a pending timer and ignores unknown ids.
tick(ms) advances time by ms, running every due timer (due time <= new time) in order of due time, ties in scheduling order.
While a callback runs, now() equals its due time; timers it schedules that fall inside the same tick also run. After tick, now() is the old time plus ms.""",
r"""
function createFakeTimers() {
  let time = 0, seq = 0;
  const pending = new Map();
  return {
    now: () => time,
    setTimeout(fn, ms) { pending.set(++seq, { at: time + Math.max(0, ms), fn }); return seq; },
    clearTimeout(id) { pending.delete(id); },
    tick(ms) {
      const end = time + ms;
      for (;;) {
        let next = null;
        for (const [id, t] of pending) if (t.at <= end && (!next || t.at < next[1].at)) next = [id, t];
        if (!next) break;
        pending.delete(next[0]);
        time = next[1].at;
        next[1].fn();
      }
      time = end;
    },
  };
}""",
[("(()=>{const c=createFakeTimers(),log=[];c.setTimeout(()=>log.push(['b',c.now()]),20);c.setTimeout(()=>log.push(['a',c.now()]),10);c.tick(30);return [log,c.now()]})()", [[["a", 10], ["b", 20]], 30]),
 ("(()=>{const c=createFakeTimers(),log=[];c.setTimeout(()=>log.push(1),10);c.tick(9);const n=log.length;c.tick(1);return [n,log]})()", [0, [1]]),
 ("(()=>{const c=createFakeTimers(),log=[];const id=c.setTimeout(()=>log.push('x'),5);c.clearTimeout(id);c.clearTimeout(999);c.tick(10);return log})()", []),
 ("(()=>{const c=createFakeTimers(),log=[];const f=()=>{log.push(c.now());c.setTimeout(f,10)};c.setTimeout(f,10);c.tick(35);return log})()", [10, 20, 30]),
 ("(()=>{const c=createFakeTimers(),log=[];c.setTimeout(()=>log.push('first'),5);c.setTimeout(()=>log.push('second'),5);c.setTimeout(()=>log.push('neg'),-3);c.tick(5);return log})()", ["neg", "first", "second"])])

lab("068-observability-testing-7", "report the first mismatching response field", "firstMismatch(actual, expected)",
"""Implement firstMismatch(actual, expected) for API response assertions that only check the fields you care about.
Every key of an expected object must match the same key in actual; extra keys in actual are ignored. Arrays must have the same length and match element by element.
Other values are compared with Object.is. A string '<any>' in expected matches any value as long as the key exists (even null).
Return null when everything matches. Otherwise return the path of the first mismatch, walking expected keys in their order: object keys as '.key', array items as '[i]', starting from '$'
(for example '$.items[1].id'). A type or length difference is reported at the path of that value itself, and a missing key at the path of that key.""",
r"""
function firstMismatch(actual, expected) {
  const walk = (a, e, path) => {
    if (e === '<any>') return null;
    if (Array.isArray(e)) {
      if (!Array.isArray(a) || a.length !== e.length) return path;
      for (let i = 0; i < e.length; i++) { const r = walk(a[i], e[i], path + '[' + i + ']'); if (r) return r; }
      return null;
    }
    if (e !== null && typeof e === 'object') {
      if (a === null || typeof a !== 'object' || Array.isArray(a)) return path;
      for (const k of Object.keys(e)) {
        const p = path + '.' + k;
        if (!Object.prototype.hasOwnProperty.call(a, k)) return p;
        const r = walk(a[k], e[k], p);
        if (r) return r;
      }
      return null;
    }
    return Object.is(a, e) ? null : path;
  };
  return walk(actual, expected, '$');
}""",
[("firstMismatch({id:7,items:[{id:1},{id:3,x:0}],ts:123}, {items:[{id:1},{id:2}]})", "$.items[1].id"),
 ("firstMismatch({a:1,b:2}, {a:1})", None),
 ("firstMismatch({a:null}, {a:'<any>'})", None),
 ("firstMismatch({}, {a:'<any>'})", "$.a"),
 ("firstMismatch({t:[1,2,3]}, {t:[1,2]})", "$.t"),
 ("[firstMismatch({a:[]},{a:{}}), firstMismatch({a:{}},{a:[]}), firstMismatch({a:null},{a:{}})]", ["$.a", "$.a", "$.a"]),
 ("[firstMismatch('200', 200), firstMismatch(5, 5)]", ["$", None])])

lab("078-observability-testing-8", "parse the W3C traceparent header", "parseTraceparent(header)",
"""Implement parseTraceparent(header) to continue a distributed trace from an incoming request.
The format is version-traceid-parentid-flags in lower-case hex with lengths 2, 32, 16 and 2, separated by '-'. Surrounding whitespace is ignored.
Return {traceId, parentId, sampled} where sampled is true when the lowest bit of flags is 1.
Return null when header is not a string, the format is wrong (including upper-case hex), traceid or parentid is all zeros, or version is 'ff'.
For version '00' nothing may follow flags; a higher version may have extra text after flags only if it starts with '-'.""",
r"""
function parseTraceparent(header) {
  if (typeof header !== 'string') return null;
  const m = header.trim().match(/^([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?$/);
  if (!m || m[1] === 'ff' || /^0+$/.test(m[2]) || /^0+$/.test(m[3]) || (m[1] === '00' && m[5] !== undefined)) return null;
  return { traceId: m[2], parentId: m[3], sampled: (parseInt(m[4], 16) & 1) === 1 };
}""",
[("parseTraceparent('00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01')", {"traceId": "4bf92f3577b34da6a3ce929d0e0e4736", "parentId": "00f067aa0ba902b7", "sampled": True}),
 ("parseTraceparent(' 00-'+'a'.repeat(32)+'-'+'b'.repeat(16)+'-02 ').sampled", False),
 ("parseTraceparent('00-'+'0'.repeat(32)+'-'+'b'.repeat(16)+'-01')", None),
 ("parseTraceparent('00-'+'a'.repeat(32)+'-'+'0'.repeat(16)+'-01')", None),
 ("parseTraceparent('00-'+'A'.repeat(32)+'-'+'b'.repeat(16)+'-01')", None),
 ("['ff-','00-','01-'].map((v,i)=>parseTraceparent(v+'a'.repeat(32)+'-'+'b'.repeat(16)+'-03'+(i?'-extra':''))!==null)", [False, False, True]),
 ("[parseTraceparent(undefined), parseTraceparent('garbage')]", [None, None])])

lab("088-observability-testing-9", "measure event loop lag from ticks", "loopLagReport(ticks, intervalMs, thresholdMs)",
"""Implement loopLagReport(ticks, intervalMs, thresholdMs) to analyse event loop delay from the timestamps of a repeating timer.
ticks is an ascending array of millisecond timestamps. For each consecutive pair the lag is (difference - intervalMs), never below 0.
Return {samples, maxLag, meanLag, blocked}: samples is the number of pairs, maxLag the largest lag, meanLag the average lag rounded to 2 decimals,
and blocked an array of {at, lag} (at is the later timestamp) for every lag strictly greater than thresholdMs, in order.
With fewer than two ticks return zeros and an empty array.""",
r"""
function loopLagReport(ticks, intervalMs, thresholdMs) {
  const lags = ticks.slice(1).map((t, i) => ({ at: t, lag: Math.max(0, t - ticks[i] - intervalMs) }));
  const n = lags.length;
  return { samples: n, maxLag: Math.max(0, ...lags.map(l => l.lag)),
    meanLag: n ? Math.round(lags.reduce((s, l) => s + l.lag, 0) / n * 100) / 100 : 0,
    blocked: lags.filter(l => l.lag > thresholdMs) };
}""",
[("loopLagReport([0,100,350,450], 100, 50)", {"samples": 3, "maxLag": 150, "meanLag": 50, "blocked": [{"at": 350, "lag": 150}]}),
 ("loopLagReport([0,90,190], 100, 0)", {"samples": 2, "maxLag": 0, "meanLag": 0, "blocked": []}),
 ("loopLagReport([0,110], 100, 10)", {"samples": 1, "maxLag": 10, "meanLag": 10, "blocked": []}),
 ("loopLagReport([0,101,201,301], 100, 0).meanLag", 0.33),
 ("loopLagReport([5], 100, 1)", {"samples": 0, "maxLag": 0, "meanLag": 0, "blocked": []}),
 ("loopLagReport([], 100, 1).samples", 0)])

lab("098-observability-testing-10", "summarize TAP test output in CI", "summarizeTap(output)",
"""Implement summarizeTap(output) to summarize the text a TAP test runner prints so a CI step can decide the result.
Only lines that start (at column 0) with 'ok' or 'not ok' followed by a space or end of line are test points; indented subtest lines are ignored.
After the status may come a number, then ' - ' and a description; a directive '# SKIP' or '# TODO' (any letter case) may end the line.
Return {passed, failed, skipped, todo, failures, ok}: a SKIP or TODO point counts only in skipped or todo, whether ok or not ok.
failures lists the descriptions of real failures ('' when none is given). A plan line '1..N' at column 0 gives the expected count.
ok is true only when failed is 0, a plan exists, and N equals the number of test points.""",
r"""
function summarizeTap(output) {
  const r = { passed: 0, failed: 0, skipped: 0, todo: 0, failures: [] };
  let plan = null, points = 0;
  for (const line of output.split(/\r?\n/)) {
    const p = line.match(/^1\.\.(\d+)/);
    if (p) { plan = Number(p[1]); continue; }
    const m = line.match(/^(not ok|ok)(?: |$)\s*(.*)$/);
    if (!m) continue;
    points++;
    const d = m[2].match(/#\s*(skip|todo)\b.*$/i);
    if (d) r[d[1].toLowerCase() === 'skip' ? 'skipped' : 'todo']++;
    else if (m[1] === 'ok') r.passed++;
    else { r.failed++; r.failures.push(m[2].replace(/^\d+\s*/, '').replace(/^-\s*/, '').trim()); }
  }
  r.ok = r.failed === 0 && plan !== null && plan === points;
  return r;
}""",
[("summarizeTap('TAP version 13\\nok 1 - boots\\nnot ok 2 - saves user\\n1..2')", {"passed": 1, "failed": 1, "skipped": 0, "todo": 0, "failures": ["saves user"], "ok": False}),
 ("summarizeTap('1..3\\nok 1\\nok 2 - db # SKIP no db\\nnot ok 3 - later # todo\\n')", {"passed": 1, "failed": 0, "skipped": 1, "todo": 1, "failures": [], "ok": True}),
 ("summarizeTap('ok 1 - a\\n    not ok 1 - inner\\n1..1').ok", True),
 ("summarizeTap('ok 1 - a\\n1..2').ok", False),
 ("summarizeTap('ok 1 - a').ok", False),
 ("summarizeTap('not ok\\nokay then\\n1..1')", {"passed": 0, "failed": 1, "skipped": 0, "todo": 0, "failures": [""], "ok": False})])

# ---------------------------------------------------------------- Fix / troubleshoot-logging
lab("014-troubleshoot-logging-2", "filter messages by log level", "levelFilter(minLevel)",
"""Implement levelFilter(minLevel) to fix a logger that prints debug noise in production.
The levels from least to most severe are trace, debug, info, warn, error, fatal. minLevel is matched case-insensitively and may also be 'silent'.
An undefined, empty or unknown minLevel behaves as 'info'.
Return a function (level) that is true when a message at that level must be written: its severity is at least minLevel.
It returns false for every level when minLevel is 'silent', and false for unknown message levels (message levels are also case-insensitive).""",
r"""
function levelFilter(minLevel) {
  const levels = ['trace', 'debug', 'info', 'warn', 'error', 'fatal', 'silent'];
  let min = levels.indexOf(String(minLevel).toLowerCase());
  if (min < 0) min = 2;
  return level => {
    const i = levels.indexOf(String(level).toLowerCase());
    return i >= 0 && i < 6 && i >= min;
  };
}""",
[("['debug','info','error'].map(levelFilter('info'))", [False, True, True]),
 ("['trace','warn','fatal'].map(levelFilter('TRACE'))", [True, True, True]),
 ("['info','warn','ERROR'].map(levelFilter('warn'))", [False, True, True]),
 ("['fatal','silent'].map(levelFilter('silent'))", [False, False]),
 ("['debug','info'].map(levelFilter(undefined))", [False, True]),
 ("['debug','info'].map(levelFilter('verbose'))", [False, True]),
 ("['loud','silent'].map(levelFilter('trace'))", [False, False])])

lab("024-troubleshoot-logging-3", "redact secrets before logging", "redactFields(value, keys)",
"""Implement redactFields(value, keys) to stop passwords and tokens from reaching the logs.
Return a deep copy of value (made of objects, arrays and primitives) in which every object property whose name is in keys, compared case-insensitively, has the value '[REDACTED]',
at any depth and also inside arrays, whatever the original value type. null stays null when it is not under a redacted name.
The input must not be modified.""",
r"""
function redactFields(value, keys) {
  const hidden = new Set(keys.map(k => k.toLowerCase()));
  const walk = v => {
    if (Array.isArray(v)) return v.map(walk);
    if (v === null || typeof v !== 'object') return v;
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, hidden.has(k.toLowerCase()) ? '[REDACTED]' : walk(x)]));
  };
  return walk(value);
}""",
[("redactFields({user:'a', password:'p', nested:{Token:'t'}}, ['password','token'])", {"user": "a", "password": "[REDACTED]", "nested": {"Token": "[REDACTED]"}}),
 ("redactFields([{Authorization:'Bearer x'},[{authorization:null}]], ['authorization'])", [{"Authorization": "[REDACTED]"}, [{"authorization": "[REDACTED]"}]]),
 ("redactFields({card:{n:1}, ok:null, list:[null,2]}, ['card'])", {"card": "[REDACTED]", "ok": None, "list": [None, 2]}),
 ("(()=>{const i={a:{password:'p'}};redactFields(i,['password']);return i})()", {"a": {"password": "p"}}),
 ("redactFields('password', ['password'])", "password"),
 ("redactFields({passwordHint:'h'}, ['password'])", {"passwordHint": "h"})])

lab("034-troubleshoot-logging-4", "serialize errors with their causes", "serializeError(err)",
"""Implement serializeError(err) to fix error logs that show only {}.
For an Error instance return {name, message, stack} where stack is the first 3 lines of err.stack (lines split on '\\n'; use [] when there is no stack).
Also copy code when err has a code property that is not undefined. When err.cause is not undefined add cause, serialized with the same rules;
if a cause was already serialized earlier in the chain, use the string '[Circular]' instead.
A value that is not an Error (thrown strings, numbers, objects) becomes {name: 'NonError', message: String(value), stack: []}.""",
r"""
function serializeError(err) {
  const seen = new Set();
  const walk = e => {
    if (!(e instanceof Error)) return { name: 'NonError', message: String(e), stack: [] };
    if (seen.has(e)) return '[Circular]';
    seen.add(e);
    const out = { name: e.name, message: e.message, stack: e.stack ? e.stack.split('\n').slice(0, 3) : [] };
    if (e.code !== undefined) out.code = e.code;
    if (e.cause !== undefined) out.cause = walk(e.cause);
    return out;
  };
  return walk(err);
}""",
[("(()=>{const e=new TypeError('bad');e.stack='l1\\nl2\\nl3\\nl4';return serializeError(e)})()", {"name": "TypeError", "message": "bad", "stack": ["l1", "l2", "l3"]}),
 ("(()=>{const a=new Error('connect');a.code='ECONNREFUSED';a.stack='';const b=new Error('query',{cause:a});b.stack='s';return serializeError(b)})()", {"name": "Error", "message": "query", "stack": ["s"], "cause": {"name": "Error", "message": "connect", "stack": [], "code": "ECONNREFUSED"}}),
 ("serializeError('oops')", {"name": "NonError", "message": "oops", "stack": []}),
 ("(()=>{const e=new Error('x',{cause:'timeout'});e.stack='s';return serializeError(e).cause})()", {"name": "NonError", "message": "timeout", "stack": []}),
 ("(()=>{const a=new Error('a'),b=new Error('b');a.cause=b;b.cause=a;return serializeError(a).cause.cause})()", "[Circular]"),
 ("Object.keys(serializeError(new Error('m'))).sort()", ["message", "name", "stack"])])

lab("044-troubleshoot-logging-5", "parse an access log line", "parseAccessLog(line)",
"""Implement parseAccessLog(line) to parse one line of an access log in common format, optionally followed by a duration.
Format: <ip> <ident> <user> [<time>] "<METHOD> <url> HTTP/<version>" <status> <bytes> and optionally a final integer duration in milliseconds, separated by single spaces.
Return {ip, user, time, method, path, query, status, bytes, durationMs}. user is null when it is '-'. time is the text between the brackets.
path is the url before the first '?', query is the text after it ('' when none). status and bytes are numbers, and bytes '-' means 0. durationMs is null when absent.
Return null for a line that does not match this format.""",
r"""
function parseAccessLog(line) {
  const m = line.match(/^(\S+) \S+ (\S+) \[([^\]]+)\] "([A-Z]+) (\S+) HTTP\/[\d.]+" (\d{3}) (\d+|-)(?: (\d+))?$/);
  if (!m) return null;
  const at = m[5].indexOf('?');
  return { ip: m[1], user: m[2] === '-' ? null : m[2], time: m[3], method: m[4],
    path: at < 0 ? m[5] : m[5].slice(0, at), query: at < 0 ? '' : m[5].slice(at + 1),
    status: Number(m[6]), bytes: m[7] === '-' ? 0 : Number(m[7]), durationMs: m[8] === undefined ? null : Number(m[8]) };
}""",
[("parseAccessLog('10.0.0.5 - alice [12/Mar/2025:10:00:01 +0000] \"GET /api/users?page=2 HTTP/1.1\" 200 532 18')", {"ip": "10.0.0.5", "user": "alice", "time": "12/Mar/2025:10:00:01 +0000", "method": "GET", "path": "/api/users", "query": "page=2", "status": 200, "bytes": 532, "durationMs": 18}),
 ("parseAccessLog('::1 - - [t] \"POST /x HTTP/2.0\" 204 -')", {"ip": "::1", "user": None, "time": "t", "method": "POST", "path": "/x", "query": "", "status": 204, "bytes": 0, "durationMs": None}),
 ("parseAccessLog('1.1.1.1 - - [t] \"GET /a?b=1?c HTTP/1.1\" 404 0').query", "b=1?c"),
 ("parseAccessLog('random text')", None),
 ("parseAccessLog('1.1.1.1 - - [t] \"GET /a HTTP/1.1\" 2000 1')", None),
 ("parseAccessLog('1.1.1.1 - - [t] \"-\" 400 0')", None)])

lab("054-troubleshoot-logging-6", "bind request context with child loggers", "createLogger(sink, bindings)",
"""Implement createLogger(sink, bindings) so that every log line of a request carries its context.
It returns {info(msg, fields), error(msg, fields), child(moreBindings)}. bindings and fields are optional objects.
info and error call sink once with a plain object {level, ...bindings, ...fields, msg}, where level is 'info' or 'error'.
fields override bindings with the same name, but neither may override level or msg.
child returns a new logger whose bindings are the parent's merged with moreBindings (child wins). Creating a child or logging must never change the parent's bindings,
and later changes to a bindings object passed in must not affect an existing logger.""",
r"""
function createLogger(sink, bindings) {
  const base = { ...bindings };
  const write = level => (msg, fields) => sink({ level, ...base, ...fields, ...{ level, msg } });
  return { info: write('info'), error: write('error'), child: more => createLogger(sink, { ...base, ...more }) };
}""",
[("(()=>{const out=[];createLogger(o=>out.push(o),{service:'api'}).info('up',{port:80});return out})()", [{"level": "info", "service": "api", "port": 80, "msg": "up"}]),
 ("(()=>{const out=[];const root=createLogger(o=>out.push(o),{s:1});root.child({reqId:'r1',s:2}).error('fail');root.info('ok');return out})()", [{"level": "error", "s": 2, "reqId": "r1", "msg": "fail"}, {"level": "info", "s": 1, "msg": "ok"}]),
 ("(()=>{const out=[];createLogger(o=>out.push(o),{level:'x',msg:'y'}).info('real',{level:'debug',msg:'fake'});return out[0]})()", {"level": "info", "msg": "real"}),
 ("(()=>{const out=[],b={u:'a'};const l=createLogger(o=>out.push(o),b);b.u='changed';l.info('m');return out[0].u})()", "a"),
 ("(()=>{const out=[];createLogger(o=>out.push(o)).child({a:1}).child({b:2}).info('m',{a:3});return out[0]})()", {"level": "info", "a": 3, "b": 2, "msg": "m"})])

lab("064-troubleshoot-logging-7", "stringify log payloads that would crash", "safeStringify(value)",
"""Implement safeStringify(value) to fix a logger that crashes the process on circular or BigInt data.
Return a JSON string like JSON.stringify, with these differences: an object or array that appears inside itself (is one of its own ancestors) is written as "[Circular]";
a BigInt is written as its decimal digits in a string; a function is written as "[Function]".
An object referenced twice without forming a cycle must be written in full both times. Normal JSON rules still apply otherwise (undefined properties are omitted, toJSON is honoured).""",
r"""
function safeStringify(value) {
  const stack = [];
  return JSON.stringify(value, function (key, v) {
    if (typeof v === 'bigint') return v.toString();
    if (typeof v === 'function') return '[Function]';
    if (v === null || typeof v !== 'object') return v;
    while (stack.length && stack[stack.length - 1][0] !== this) stack.pop();
    const original = this[key];
    if (stack.some(([copy, src]) => src === original || copy === v)) return '[Circular]';
    stack.push([v, original]);
    return v;
  });
}""",
[("(()=>{const o={a:1};o.self=o;return safeStringify(o)})()", '{"a":1,"self":"[Circular]"}'),
 ("(()=>{const s={x:1};return safeStringify({p:s,q:s,r:[s]})})()", '{"p":{"x":1},"q":{"x":1},"r":[{"x":1}]}'),
 ("safeStringify({id:12345678901234567890n, fn:()=>1, u:undefined})", '{"id":"12345678901234567890","fn":"[Function]"}'),
 ("(()=>{const a=[1,{}];a[1].back=a;return safeStringify(a)})()", '[1,{"back":"[Circular]"}]'),
 ("safeStringify({d:new Date(0), n:null})", '{"d":"1970-01-01T00:00:00.000Z","n":null}'),
 ("(()=>{const a={},b={a};a.b=b;return safeStringify([a,b])})()", '[{"b":{"a":"[Circular]"}},{"a":{"b":"[Circular]"}}]')])

lab("074-troubleshoot-logging-8", "join multi-line stack traces into events", "groupLogEvents(lines)",
"""Implement groupLogEvents(lines) to rebuild log events that a shipper split line by line.
A line starts a new event when it begins with an ISO date and time such as '2025-03-12T10:00:00' (YYYY-MM-DDTHH:MM:SS).
Any other line that begins with whitespace, or with 'Caused by:', or matches an error header such as 'TypeError: message' (a word ending in 'Error' followed by ':'), continues the current event.
Any other non-blank line is its own event and also becomes the current event. Blank lines are ignored.
A continuation with no current event starts one. Return an array of strings, the lines of each event joined with '\\n'.""",
r"""
function groupLogEvents(lines) {
  const events = [];
  for (const line of lines) {
    if (!line.trim()) continue;
    const cont = !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d/.test(line) && /^(\s|Caused by:|\w*Error:)/.test(line);
    if (cont && events.length) events[events.length - 1] += '\n' + line;
    else events.push(line);
  }
  return events;
}""",
[("groupLogEvents(['2025-03-12T10:00:00Z boom','TypeError: x','    at f (a.js:1)','2025-03-12T10:00:01Z ok'])", ["2025-03-12T10:00:00Z boom\nTypeError: x\n    at f (a.js:1)", "2025-03-12T10:00:01Z ok"]),
 ("groupLogEvents(['Error: a','  at x','Caused by: Error: b','  at y'])", ["Error: a\n  at x\nCaused by: Error: b\n  at y"]),
 ("groupLogEvents(['server listening','ready','  port 3000'])", ["server listening", "ready\n  port 3000"]),
 ("groupLogEvents(['','   ','2025-01-01T00:00:00 a','','  b'])", ["2025-01-01T00:00:00 a\n  b"]),
 ("groupLogEvents(['  orphan'])", ["  orphan"]),
 ("groupLogEvents([])", [])])

lab("084-troubleshoot-logging-9", "find the most frequent errors in NDJSON logs", "topErrors(ndjson, limit)",
"""Implement topErrors(ndjson, limit) to triage an incident from newline-delimited JSON logs.
Count entries whose level is 'error' or 'fatal' and whose msg is a string. Skip blank lines, lines that are not valid JSON and JSON that is not an object.
Group messages after replacing every run of digits with '#', so that 'user 12 failed' and 'user 9 failed' are the same group.
Return at most limit entries {msg, count} sorted by count descending, ties by msg ascending (plain string comparison).""",
r"""
function topErrors(ndjson, limit) {
  const counts = new Map();
  for (const line of ndjson.split('\n')) {
    let e;
    try { e = JSON.parse(line); } catch (x) { continue; }
    if (!e || !['error', 'fatal'].includes(e.level) || typeof e.msg !== 'string') continue;
    const msg = e.msg.replace(/\d+/g, '#');
    counts.set(msg, (counts.get(msg) || 0) + 1);
  }
  return [...counts].map(([msg, count]) => ({ msg, count }))
    .sort((a, b) => b.count - a.count || (a.msg < b.msg ? -1 : 1)).slice(0, limit);
}""",
[("topErrors(['{\"level\":\"error\",\"msg\":\"user 12 failed\"}','{\"level\":\"fatal\",\"msg\":\"user 9 failed\"}','{\"level\":\"info\",\"msg\":\"user 1 failed\"}'].join('\\n'), 5)", [{"msg": "user # failed", "count": 2}]),
 ("topErrors(['b','a','c','c'].map(m=>JSON.stringify({level:'error',msg:m})).join('\\n'), 2)", [{"msg": "c", "count": 2}, {"msg": "a", "count": 1}]),
 ("topErrors('garbage\\nnull\\n5\\n\\n{\"level\":\"error\",\"msg\":\"x\"}\\n{bad', 3)", [{"msg": "x", "count": 1}]),
 ("topErrors('{\"level\":\"error\"}\\n{\"level\":\"error\",\"msg\":7}', 3)", []),
 ("topErrors('', 3)", []),
 ("topErrors('{\"level\":\"error\",\"msg\":\"m\"}', 0)", [])])

lab("094-troubleshoot-logging-10", "collapse repeated log messages", "createDedupLogger(sink, windowMs)",
"""Implement createDedupLogger(sink, windowMs) to stop a crash loop from flooding the log with one message.
It returns {log(message, nowMs), flush()}. Calls arrive with non-decreasing nowMs.
The first message is written with sink(message) and opens a window. A later identical message less than windowMs after the window opened is not written, only counted.
When a different message arrives, or the same one arrives windowMs or more after the window opened, first write sink('<message> (repeated N times)') for the previous message if N > 0,
then write the new message and open a new window.
flush() writes the pending repeat summary if any and resets the state, so that the next message is written normally.""",
r"""
function createDedupLogger(sink, windowMs) {
  let last = null, start = 0, repeats = 0;
  const flush = () => {
    if (repeats > 0) sink(last + ' (repeated ' + repeats + ' times)');
    last = null;
    repeats = 0;
  };
  return {
    flush,
    log(message, now) {
      if (message === last && now - start < windowMs) { repeats++; return; }
      flush();
      last = message;
      start = now;
      sink(message);
    },
  };
}""",
[("(()=>{const o=[];const l=createDedupLogger(m=>o.push(m),1000);l.log('down',0);l.log('down',10);l.log('down',20);l.log('up',30);return o})()", ["down", "down (repeated 2 times)", "up"]),
 ("(()=>{const o=[];const l=createDedupLogger(m=>o.push(m),100);l.log('a',0);l.log('a',99);l.log('a',100);return o})()", ["a", "a (repeated 1 times)", "a"]),
 ("(()=>{const o=[];const l=createDedupLogger(m=>o.push(m),100);l.log('a',0);l.log('a',60);l.log('a',120);l.flush();return o})()", ["a", "a (repeated 1 times)", "a"]),
 ("(()=>{const o=[];const l=createDedupLogger(m=>o.push(m),100);l.log('a',0);l.log('a',1);l.flush();l.flush();l.log('a',2);return o})()", ["a", "a (repeated 1 times)", "a"]),
 ("(()=>{const o=[];const l=createDedupLogger(m=>o.push(m),100);l.flush();l.log('x',0);l.log('y',1);l.log('x',2);return o})()", ["x", "y", "x"])])

# ---------------------------------------------------------------- Build / build-middleware
lab("012-build-middleware-2", "run an onion-style middleware chain", "runChain(middlewares, ctx)",
"""Implement runChain(middlewares, ctx) to execute Koa-style middleware synchronously.
Each middleware is called as mw(ctx, next). Calling next() runs the following middleware and returns after it (and everything it calls) has finished, giving back its return value.
Calling next() in the last middleware does nothing and returns undefined. A middleware that does not call next() stops the chain.
Calling next() more than once from the same middleware must throw Error('next() called multiple times').
runChain returns ctx. Errors thrown by middleware propagate so that an outer middleware can catch them around next().""",
r"""
function runChain(middlewares, ctx) {
  const dispatch = i => {
    const mw = middlewares[i];
    if (!mw) return undefined;
    let called = false;
    return mw(ctx, () => {
      if (called) throw new Error('next() called multiple times');
      called = true;
      return dispatch(i + 1);
    });
  };
  dispatch(0);
  return ctx;
}""",
[("runChain([(c,n)=>{c.log.push(1);n();c.log.push(4)},(c,n)=>{c.log.push(2);n();c.log.push(3)}], {log:[]}).log", [1, 2, 3, 4]),
 ("runChain([(c)=>{c.a=1},(c)=>{c.b=1}], {})", {"a": 1}),
 (E("runChain([(c,n)=>{n();n()}], {});return 'ok'"), "error:next() called multiple times"),
 ("runChain([(c,n)=>{try{n()}catch(e){c.caught=e.message}},()=>{throw new Error('db')}], {})", {"caught": "db"}),
 ("runChain([(c,n)=>{c.got=n()},()=>'body'], {})", {"got": "body"}),
 ("runChain([], {x:2})", {"x": 2})])

lab("022-build-middleware-3", "route errors to error-handling middleware", "runPipeline(stack, req)",
"""Implement runPipeline(stack, req) to mimic how Express passes errors through a middleware stack.
A normal middleware is (req, res, next); an error handler has four parameters (err, req, res, next). Tell them apart by function.length.
Start with res = {statusCode: 200, body: null} and the first item. next() continues with the next normal middleware; next(err) with a truthy err, or a middleware that throws, switches to the next error handler.
While there is an error, normal middleware are skipped; while there is none, error handlers are skipped. An error handler calling next() without an argument clears the error.
A middleware that does not call next ends the run. Return res. If the end of the stack is reached with an error, set statusCode 500 and body to the error's message;
if reached without one, set statusCode 404 and body 'Not Found'.""",
r"""
function runPipeline(stack, req) {
  const res = { statusCode: 200, body: null };
  const run = (i, err) => {
    while (i < stack.length && (stack[i].length === 4) !== !!err) i++;
    if (i >= stack.length) {
      res.statusCode = err ? 500 : 404;
      res.body = err ? err.message : 'Not Found';
      return;
    }
    const next = e => run(i + 1, e);
    try {
      if (err) stack[i](err, req, res, next);
      else stack[i](req, res, next);
    } catch (e) { run(i + 1, e); }
  };
  run(0, null);
  return res;
}""",
[("runPipeline([(q,s,n)=>n(new Error('boom')),(q,s,n)=>{s.body='skipped'},(e,q,s,n)=>{s.statusCode=502;s.body=e.message}], {})", {"statusCode": 502, "body": "boom"}),
 ("runPipeline([(e,q,s,n)=>{s.body='no'},(q,s,n)=>{s.body='hi '+q.user}], {user:'bo'})", {"statusCode": 200, "body": "hi bo"}),
 ("runPipeline([(q,s,n)=>{throw new Error('crash')}], {})", {"statusCode": 500, "body": "crash"}),
 ("runPipeline([(q,s,n)=>n()], {})", {"statusCode": 404, "body": "Not Found"}),
 ("runPipeline([(q,s,n)=>n(new Error('a')),(e,q,s,n)=>n(),(q,s,n)=>{s.body='recovered'}], {})", {"statusCode": 200, "body": "recovered"}),
 ("runPipeline([(q,s,n)=>n(new Error('a')),(e,q,s,n)=>n(new Error('b'))], {})", {"statusCode": 500, "body": "b"})])

lab("032-build-middleware-4", "propagate a request id", "requestId(generate)",
"""Implement requestId(generate) to create middleware (req, res, next) that tags each request for tracing.
Read req.headers['x-request-id']. Keep it only if it is a string of 1 to 64 characters from A-Z a-z 0-9 _ -; otherwise use generate().
generate must only be called when a new id is needed. Store the id in req.id, call res.setHeader('X-Request-Id', id), then call next() exactly once.""",
r"""
function requestId(generate) {
  return (req, res, next) => {
    const incoming = req.headers['x-request-id'];
    const id = typeof incoming === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(incoming) ? incoming : generate();
    req.id = id;
    res.setHeader('X-Request-Id', id);
    next();
  };
}""",
[("(()=>{const req={headers:{'x-request-id':'abc-1'}},h={};let n=0;requestId(()=>'new')(req,{setHeader:(k,v)=>h[k]=v},()=>n++);return [req.id,h,n]})()", ["abc-1", {"X-Request-Id": "abc-1"}, 1]),
 ("(()=>{const req={headers:{}};requestId(()=>'gen1')(req,{setHeader(){}},()=>{});return req.id})()", "gen1"),
 ("['a b','x\\r\\ny','a'.repeat(65),'', ['q']].map(v=>{const req={headers:{'x-request-id':v}};requestId(()=>'g')(req,{setHeader(){}},()=>{});return req.id})", ["g", "g", "g", "g", "g"]),
 ("(()=>{let calls=0;requestId(()=>{calls++;return 'z'})({headers:{'x-request-id':'a'.repeat(64)}},{setHeader(){}},()=>{});return calls})()", 0),
 ("(()=>{let i=0;const mw=requestId(()=>'id'+(++i));return [0,1].map(()=>{const r={headers:{}};mw(r,{setHeader(){}},()=>{});return r.id})})()", ["id1", "id2"])])

lab("042-build-middleware-5", "answer CORS preflight requests", "cors(options)",
"""Implement cors(options) to create middleware (req, res, next) enforcing a CORS allow list. options is {origins, methods}, both arrays of strings.
res offers setHeader(name, value), end() and a writable statusCode. req has method and headers.
If req.headers.origin is missing or not in origins, set no headers: call next(), even for OPTIONS.
Otherwise set Access-Control-Allow-Origin to the request origin and Vary to 'Origin'.
A preflight is an OPTIONS request with an access-control-request-method header: also set Access-Control-Allow-Methods to methods joined with ', ', set statusCode 204, call end() and do not call next.
Every other allowed request calls next().""",
r"""
function cors(options) {
  return (req, res, next) => {
    const origin = req.headers.origin;
    if (!options.origins.includes(origin)) return next();
    res.setHeader('Access-Control-Allow-Origin', origin);
    res.setHeader('Vary', 'Origin');
    if (req.method === 'OPTIONS' && req.headers['access-control-request-method']) {
      res.setHeader('Access-Control-Allow-Methods', options.methods.join(', '));
      res.statusCode = 204;
      return res.end();
    }
    return next();
  };
}""",
[("(()=>{const h={};let e=0,n=0;const res={statusCode:200,setHeader:(k,v)=>h[k]=v,end:()=>e++};cors({origins:['https://a.io'],methods:['GET','PUT']})({method:'OPTIONS',headers:{origin:'https://a.io','access-control-request-method':'PUT'}},res,()=>n++);return [res.statusCode,e,n,h]})()", [204, 1, 0, {"Access-Control-Allow-Origin": "https://a.io", "Vary": "Origin", "Access-Control-Allow-Methods": "GET, PUT"}]),
 ("(()=>{const h={};let n=0;cors({origins:['https://a.io'],methods:['GET']})({method:'GET',headers:{origin:'https://a.io'}},{setHeader:(k,v)=>h[k]=v,end(){}},()=>n++);return [n,h]})()", [1, {"Access-Control-Allow-Origin": "https://a.io", "Vary": "Origin"}]),
 ("(()=>{const h={};let n=0;cors({origins:['https://a.io'],methods:['GET']})({method:'OPTIONS',headers:{origin:'https://evil.io','access-control-request-method':'GET'}},{setHeader:(k,v)=>h[k]=v,end(){}},()=>n++);return [n,h]})()", [1, {}]),
 ("(()=>{let n=0;cors({origins:['https://a.io'],methods:[]})({method:'GET',headers:{}},{setHeader(){throw new Error('x')},end(){}},()=>n++);return n})()", 1),
 ("(()=>{let n=0,e=0;cors({origins:['o'],methods:['GET']})({method:'OPTIONS',headers:{origin:'o'}},{setHeader(){},end:()=>e++},()=>n++);return [n,e]})()", [1, 0])])

lab("052-build-middleware-6", "limit requests per client", "rateLimit(options)",
"""Implement rateLimit(options) to create fixed-window rate limiting middleware (req, res, next). options is {limit, windowMs, now} where now() returns milliseconds.
Count requests separately for each req.ip. A client's window starts with its first request and a new window starts with the first request made windowMs or more after the window start.
On every request set header X-RateLimit-Remaining to the number of requests still allowed (never below 0) using res.setHeader.
While the count is within limit call next(). Otherwise set res.statusCode = 429, set header Retry-After to the seconds left in the window rounded up, call res.end('Too Many Requests') and do not call next.""",
r"""
function rateLimit({ limit, windowMs, now }) {
  const clients = new Map();
  return (req, res, next) => {
    const t = now();
    let c = clients.get(req.ip);
    if (!c || t - c.start >= windowMs) clients.set(req.ip, (c = { start: t, count: 0 }));
    c.count++;
    res.setHeader('X-RateLimit-Remaining', Math.max(0, limit - c.count));
    if (c.count <= limit) return next();
    res.statusCode = 429;
    res.setHeader('Retry-After', Math.ceil((c.start + windowMs - t) / 1000));
    return res.end('Too Many Requests');
  };
}""",
[("(()=>{let t=0;const mw=rateLimit({limit:2,windowMs:10000,now:()=>t});return [0,1,2].map(()=>{const h={},res={statusCode:200,setHeader:(k,v)=>h[k]=v,end(){}};let n=false;mw({ip:'a'},res,()=>n=true);return [n,res.statusCode,h['X-RateLimit-Remaining']]})})()", [[True, 200, 1], [True, 200, 0], [False, 429, 0]]),
 ("(()=>{let t=0;const mw=rateLimit({limit:1,windowMs:10000,now:()=>t});const hit=()=>{const h={};let body=null;mw({ip:'a'},{setHeader:(k,v)=>h[k]=v,end:b=>body=b},()=>{});return [h['Retry-After']||0,body]};hit();t=2500;return hit()})()", [8, "Too Many Requests"]),
 ("(()=>{let t=0;const mw=rateLimit({limit:1,windowMs:100,now:()=>t});let n=0;const hit=()=>mw({ip:'a'},{setHeader(){},end(){}},()=>n++);hit();t=99;hit();t=100;hit();return n})()", 2),
 ("(()=>{const mw=rateLimit({limit:1,windowMs:100,now:()=>0});let n=0;for(const ip of ['a','b','a','c'])mw({ip},{setHeader(){},end(){}},()=>n++);return n})()", 3),
 ("(()=>{let t=50;const mw=rateLimit({limit:1,windowMs:100,now:()=>t});let n=0;const hit=()=>mw({ip:'a'},{setHeader(){},end(){}},()=>n++);hit();t=149;hit();const a=n;t=150;hit();return [a,n]})()", [1, 2])])

lab("062-build-middleware-7", "protect a route with basic authentication", "basicAuth(users)",
"""Implement basicAuth(users) to create middleware (req, res, next) for HTTP Basic authentication. users is an object mapping user names to passwords.
The header req.headers.authorization must be 'Basic <base64 of user:password>'; the scheme is case-insensitive. Decode with Buffer as UTF-8.
The user name ends at the first ':' (the password may contain ':'). Only own properties of users are valid accounts.
On success set req.user to the user name and call next(). Otherwise set res.statusCode = 401, call res.setHeader('WWW-Authenticate', 'Basic realm="api"'), call res.end() and do not call next.""",
r"""
function basicAuth(users) {
  return (req, res, next) => {
    const m = /^basic\s+([A-Za-z0-9+\/=]+)$/i.exec(req.headers.authorization || '');
    if (m) {
      const text = Buffer.from(m[1], 'base64').toString('utf8');
      const at = text.indexOf(':');
      const user = text.slice(0, at);
      if (at >= 0 && Object.prototype.hasOwnProperty.call(users, user) && users[user] === text.slice(at + 1)) {
        req.user = user;
        return next();
      }
    }
    res.statusCode = 401;
    res.setHeader('WWW-Authenticate', 'Basic realm="api"');
    return res.end();
  };
}""",
[("(()=>{const req={headers:{authorization:'Basic '+Buffer.from('ann:s3c:ret').toString('base64')}};let n=0;basicAuth({ann:'s3c:ret'})(req,{setHeader(){},end(){}},()=>n++);return [req.user,n]})()", ["ann", 1]),
 ("(()=>{const h={},res={setHeader:(k,v)=>h[k]=v,end(){}};let n=0;basicAuth({ann:'p'})({headers:{}},res,()=>n++);return [res.statusCode,h,n]})()", [401, {"WWW-Authenticate": "Basic realm=\"api\""}, 0]),
 ("['ann:bad','bob:p','annp','constructor:x',':p'].map(c=>{const res={setHeader(){},end(){}};basicAuth({ann:'p'})({headers:{authorization:'Basic '+Buffer.from(c).toString('base64')}},res,()=>{});return res.statusCode||200})", [401, 401, 401, 401, 401]),
 ("(()=>{let n=0;basicAuth({ann:'p'})({headers:{authorization:'bAsIc '+Buffer.from('ann:p').toString('base64')}},{setHeader(){},end(){}},()=>n++);return n})()", 1),
 ("(()=>{const res={setHeader(){},end(){}};basicAuth({ann:'p'})({headers:{authorization:'Bearer '+Buffer.from('ann:p').toString('base64')}},res,()=>{});return res.statusCode})()", 401)])

lab("072-build-middleware-8", "parse a JSON request body with a size limit", "jsonBody(maxBytes)",
"""Implement jsonBody(maxBytes) to create middleware (req, res, next) that parses req.rawBody (a Buffer) into req.body.
If rawBody is empty, set req.body = {} and call next(), whatever the content type.
Otherwise check in this order: the content-type header, ignoring parameters such as charset and letter case, must be 'application/json' or end with '+json', else status 415;
rawBody.length must be at most maxBytes, else status 413; the UTF-8 text must parse as JSON and give an object or array, else status 400.
On failure set res.statusCode, call res.end() and do not call next. On success set req.body and call next().""",
r"""
function jsonBody(maxBytes) {
  return (req, res, next) => {
    const fail = code => { res.statusCode = code; res.end(); };
    if (!req.rawBody.length) { req.body = {}; return next(); }
    const type = (req.headers['content-type'] || '').split(';')[0].trim().toLowerCase();
    if (type !== 'application/json' && !type.endsWith('+json')) return fail(415);
    if (req.rawBody.length > maxBytes) return fail(413);
    let body;
    try { body = JSON.parse(req.rawBody.toString('utf8')); } catch (e) { return fail(400); }
    if (body === null || typeof body !== 'object') return fail(400);
    req.body = body;
    return next();
  };
}""",
[("(()=>{const req={headers:{'content-type':'Application/JSON; charset=utf-8'},rawBody:Buffer.from('{\"a\":1}')};let n=0;jsonBody(100)(req,{end(){}},()=>n++);return [req.body,n]})()", [{"a": 1}, 1]),
 ("(()=>{const req={headers:{},rawBody:Buffer.alloc(0)};jsonBody(10)(req,{end(){}},()=>{});return req.body})()", {}),
 ("['text/plain',undefined].map(t=>{const res={end(){}};jsonBody(100)({headers:{'content-type':t},rawBody:Buffer.from('{}')},res,()=>{});return res.statusCode})", [415, 415]),
 ("[['\"\\u00e9\\u00e9\"',5],['{bad',100],['5',100],['null',100]].map(([b,max])=>{const res={end(){}};let n=0;jsonBody(max)({headers:{'content-type':'application/json'},rawBody:Buffer.from(b)},res,()=>n++);return [res.statusCode,n]})", [[413, 0], [400, 0], [400, 0], [400, 0]]),
 ("(()=>{const req={headers:{'content-type':'application/problem+json'},rawBody:Buffer.from('[1]')};jsonBody(3)(req,{end(){}},()=>{});return req.body})()", [1])])

lab("082-build-middleware-9", "answer conditional GET with 304", "conditionalGet(getEtag)",
"""Implement conditionalGet(getEtag) to create middleware (req, res, next) that avoids resending unchanged resources.
getEtag(req) returns the current entity tag such as '"v1"' or 'W/"v1"', or null when the resource has none.
When there is no tag, call next(). Otherwise call res.setHeader('ETag', tag).
For GET and HEAD requests with an if-none-match header, which holds '*' or a comma-separated list of tags, respond 304 when the header is '*' or any listed tag matches the current tag
using weak comparison (ignore a leading 'W/' on both sides): set res.statusCode = 304, call res.end() and do not call next. Otherwise call next().""",
r"""
function conditionalGet(getEtag) {
  return (req, res, next) => {
    const tag = getEtag(req);
    if (tag === null) return next();
    res.setHeader('ETag', tag);
    const header = req.headers['if-none-match'];
    const strip = t => t.trim().replace(/^W\//, '');
    if ((req.method === 'GET' || req.method === 'HEAD') && header &&
        (header.trim() === '*' || header.split(',').some(t => strip(t) === strip(tag)))) {
      res.statusCode = 304;
      return res.end();
    }
    return next();
  };
}""",
[("(()=>{const h={},res={statusCode:200,setHeader:(k,v)=>h[k]=v,end(){}};let n=0;conditionalGet(()=>'\"v2\"')({method:'GET',headers:{'if-none-match':'\"v1\", W/\"v2\"'}},res,()=>n++);return [res.statusCode,n,h.ETag]})()", [304, 0, "\"v2\""]),
 ("['GET','HEAD','POST'].map(method=>{const res={statusCode:200,setHeader(){},end(){}};conditionalGet(()=>'W/\"a\"')({method,headers:{'if-none-match':'\"a\"'}},res,()=>{});return res.statusCode})", [304, 304, 200]),
 ("(()=>{let n=0;const res={statusCode:200,setHeader(){},end(){}};conditionalGet(()=>'\"new\"')({method:'GET',headers:{'if-none-match':'\"old\"'}},res,()=>n++);return [res.statusCode,n]})()", [200, 1]),
 ("(()=>{const res={statusCode:200,setHeader(){},end(){}};conditionalGet(()=>'\"x\"')({method:'GET',headers:{'if-none-match':'*'}},res,()=>{});return res.statusCode})()", 304),
 ("(()=>{let n=0,s=0;conditionalGet(()=>null)({method:'GET',headers:{'if-none-match':'*'}},{setHeader:()=>s++,end(){}},()=>n++);return [n,s]})()", [1, 0])])

lab("092-build-middleware-10", "validate request bodies against a schema", "validateBody(schema)",
"""Implement validateBody(schema) to create middleware (req, res, next) that rejects bad input before the handler runs.
schema maps field names to {type, required}, where type is 'string', 'number', 'boolean' or 'array'. A number must be finite.
Collect errors in schema order: '<field> is required' when a required field is undefined or null (or, for strings, blank after trimming);
'<field> must be <type>' when a present value has the wrong type (optional fields that are undefined or null are fine).
After those add '<key> is not allowed' for every key of req.body that is not in schema, in body order.
If there are errors set res.statusCode = 400 and call res.end(JSON.stringify({errors})). Otherwise call next(). A req.body that is not a plain object is treated as {}.""",
r"""
function validateBody(schema) {
  return (req, res, next) => {
    const body = req.body && typeof req.body === 'object' && !Array.isArray(req.body) ? req.body : {};
    const errors = [];
    for (const [field, rule] of Object.entries(schema)) {
      const v = Object.prototype.hasOwnProperty.call(body, field) ? body[field] : undefined;
      const missing = v === undefined || v === null || (rule.type === 'string' && typeof v === 'string' && !v.trim());
      if (missing && rule.required) errors.push(field + ' is required');
      else if (v !== undefined && v !== null) {
        const ok = rule.type === 'array' ? Array.isArray(v) : rule.type === 'number' ? Number.isFinite(v) : typeof v === rule.type;
        if (!ok) errors.push(field + ' must be ' + rule.type);
      }
    }
    for (const key of Object.keys(body)) if (!Object.prototype.hasOwnProperty.call(schema, key)) errors.push(key + ' is not allowed');
    if (!errors.length) return next();
    res.statusCode = 400;
    return res.end(JSON.stringify({ errors }));
  };
}""",
[("(()=>{let out;const res={end:b=>out=b};validateBody({name:{type:'string',required:true},age:{type:'number'}})({body:{age:'3',admin:true}},res,()=>{});return [res.statusCode,JSON.parse(out).errors]})()", [400, ["name is required", "age must be number", "admin is not allowed"]]),
 ("(()=>{let n=0;validateBody({a:{type:'boolean',required:true},t:{type:'array'}})({body:{a:false,t:null}},{end(){}},()=>n++);return n})()", 1),
 ("(()=>{let out;validateBody({s:{type:'string',required:true},n:{type:'number',required:true}})({body:{s:'  ',n:0}},{end:b=>out=b},()=>{});return JSON.parse(out).errors})()", ["s is required"]),
 ("(()=>{let out;validateBody({n:{type:'number'},l:{type:'array'}})({body:{n:Infinity,l:{}}},{end:b=>out=b},()=>{});return JSON.parse(out).errors})()", ["n must be number", "l must be array"]),
 ("(()=>{let out;validateBody({constructor:{type:'string',required:true}})({body:null},{end:b=>out=b},()=>{});return JSON.parse(out).errors})()", ["constructor is required"])])

# ---------------------------------------------------------------- Learn / learn-express
lab("011-learn-express-2", "match a route pattern and extract params", "matchRoute(pattern, path)",
"""Implement matchRoute(pattern, path) to match a URL path against an Express-style pattern such as '/users/:id'.
Ignore anything from '?' in path. Split both on '/' ignoring empty segments, so leading, trailing and doubled slashes do not matter.
A ':name' segment matches any one segment and stores it, URL-decoded with decodeURIComponent, under name. A final '*' segment matches the rest (zero or more segments) and stores them joined with '/', decoded, under '*'.
Other segments must match exactly. Return the params object, or null when the path does not match or a value cannot be decoded.""",
r"""
function matchRoute(pattern, path) {
  const split = s => s.split('/').filter(Boolean);
  const want = split(pattern), got = split(path.split('?')[0]);
  const star = want[want.length - 1] === '*';
  if (star) want.pop();
  if (star ? got.length < want.length : got.length !== want.length) return null;
  const params = {};
  try {
    for (let i = 0; i < want.length; i++) {
      if (want[i].startsWith(':')) params[want[i].slice(1)] = decodeURIComponent(got[i]);
      else if (want[i] !== got[i]) return null;
    }
    if (star) params['*'] = decodeURIComponent(got.slice(want.length).join('/'));
  } catch (e) { return null; }
  return params;
}""",
[("matchRoute('/users/:id/posts/:postId', '/users/42/posts/7?draft=1')", {"id": "42", "postId": "7"}),
 ("matchRoute('/health', '/health/')", {}),
 ("matchRoute('/users/:id', '/users')", None),
 ("matchRoute('/users/:id', '/users/1/extra')", None),
 ("matchRoute('/files/*', '/files/a/b%20c.txt')", {"*": "a/b c.txt"}),
 ("[matchRoute('/files/*','/files'), matchRoute('/files/*','/other/x')]", [{"*": ""}, None]),
 ("[matchRoute('/u/:n','/u/a%2Fb'), matchRoute('/u/:n','/u/%zz')]", [{"n": "a/b"}, None])])

lab("021-learn-express-3", "parse a query string", "parseQuery(url)",
"""Implement parseQuery(url) to build req.query from a request URL.
Use the text after the first '?' (ignore a '#' fragment); with no '?' return {}. Split on '&' and skip empty pieces.
Each piece splits at its first '=' into key and value; without '=' the value is ''. In both, '+' means space and percent escapes are decoded;
if decoding a piece fails, keep its undecoded text (with '+' already replaced). Skip pieces whose key is empty, or is '__proto__'.
A key that appears once maps to a string; a repeated key maps to an array of its values in order.""",
r"""
function parseQuery(url) {
  const out = {};
  const q = url.split('#')[0];
  const at = q.indexOf('?');
  if (at < 0) return out;
  const decode = s => { const t = s.replace(/\+/g, ' '); try { return decodeURIComponent(t); } catch (e) { return t; } };
  for (const piece of q.slice(at + 1).split('&')) {
    const eq = piece.indexOf('=');
    const key = decode(eq < 0 ? piece : piece.slice(0, eq));
    if (!key || key === '__proto__') continue;
    const value = eq < 0 ? '' : decode(piece.slice(eq + 1));
    if (!Object.prototype.hasOwnProperty.call(out, key)) out[key] = value;
    else out[key] = [].concat(out[key], value);
  }
  return out;
}""",
[("parseQuery('/search?q=node+js&tag=a&tag=b')", {"q": "node js", "tag": ["a", "b"]}),
 ("parseQuery('/x')", {}),
 ("parseQuery('/x?flag&&e=&=v&eq=a=b#frag')", {"flag": "", "e": "", "eq": "a=b"}),
 ("parseQuery('/x?a%20b=%26%3D&bad=%E0+x')", {"a b": "&=", "bad": "%E0 x"}),
 ("parseQuery('/x?constructor=1&__proto__=2')", {"constructor": "1"}),
 ("parseQuery('/x?n=1&n=2&n=3').n", ["1", "2", "3"])])

lab("031-learn-express-4", "build a tiny router with 404 and 405", "createRouter()",
"""Implement createRouter() to register handlers and dispatch requests like a minimal Express router.
It returns {get(path, handler), post(path, handler), delete(path, handler), handle(method, path)}. The registration methods return the router so calls can be chained.
Paths match exactly, except that one trailing '/' on a request path is ignored (but '/' stays '/'); method matching is case-insensitive and any query string is ignored.
handle returns {status: 200, body: handler()} for a match, using the first handler registered for that method and path.
A path registered only for other methods returns {status: 405, allow} where allow is the registered methods, upper-case, unique and sorted. A HEAD request uses the GET handler but has body ''.
An unknown path returns {status: 404}.""",
r"""
function createRouter() {
  const routes = [];
  const router = {};
  for (const method of ['get', 'post', 'delete']) {
    router[method] = (path, handler) => { routes.push({ method: method.toUpperCase(), path, handler }); return router; };
  }
  router.handle = (method, url) => {
    let path = url.split('?')[0];
    if (path.length > 1 && path.endsWith('/')) path = path.slice(0, -1);
    const m = method.toUpperCase();
    const here = routes.filter(r => r.path === path);
    if (!here.length) return { status: 404 };
    const hit = here.find(r => r.method === (m === 'HEAD' ? 'GET' : m));
    if (!hit) return { status: 405, allow: [...new Set(here.map(r => r.method))].sort() };
    return { status: 200, body: m === 'HEAD' ? '' : hit.handler() };
  };
  return router;
}""",
[("createRouter().get('/a',()=>'A').post('/a',()=>'P').handle('post','/a?x=1')", {"status": 200, "body": "P"}),
 ("createRouter().post('/a',()=>1).delete('/a',()=>2).post('/a',()=>3).handle('GET','/a')", {"status": 405, "allow": ["DELETE", "POST"]}),
 ("createRouter().get('/a',()=>1).handle('GET','/b')", {"status": 404}),
 ("createRouter().get('/a',()=>'body').handle('HEAD','/a/')", {"status": 200, "body": ""}),
 ("createRouter().get('/',()=>'home').handle('GET','/').body", "home"),
 ("createRouter().get('/a',()=>'first').get('/a',()=>'second').handle('get','/a').body", "first")])

lab("041-learn-express-5", "implement the response helper chain", "createResponse()",
"""Implement createResponse() to model the Express res object for handler tests.
It returns an object with statusCode (200), headers ({} with lower-case names), body (null) and finished (false), plus methods.
status(code) sets statusCode and returns the object. set(name, value) stores String(value) under the lower-cased name and returns the object.
send(body) stores body and sets finished; if no content-type is set, a string body gets 'text/html; charset=utf-8'.
json(value) sets content-type to 'application/json; charset=utf-8' unless one is set, then sends JSON.stringify(value).
redirect(url) sets statusCode 302, sets location, and sends ''. Calling send, json or redirect after finishing must throw Error('headers already sent') without changing anything.""",
r"""
function createResponse() {
  const res = { statusCode: 200, headers: {}, body: null, finished: false };
  const guard = () => { if (res.finished) throw new Error('headers already sent'); };
  res.status = code => { res.statusCode = code; return res; };
  res.set = (name, value) => { res.headers[name.toLowerCase()] = String(value); return res; };
  res.send = body => {
    guard();
    if (typeof body === 'string' && !res.headers['content-type']) res.set('content-type', 'text/html; charset=utf-8');
    res.body = body;
    res.finished = true;
    return res;
  };
  res.json = value => {
    guard();
    if (!res.headers['content-type']) res.set('content-type', 'application/json; charset=utf-8');
    return res.send(JSON.stringify(value));
  };
  res.redirect = url => { guard(); res.statusCode = 302; res.set('location', url); return res.send(''); };
  return res;
}""",
[("(()=>{const r=createResponse().status(201).set('X-Id',7).json({ok:true});return [r.statusCode,r.headers,r.body,r.finished]})()", [201, {"x-id": "7", "content-type": "application/json; charset=utf-8"}, "{\"ok\":true}", True]),
 ("createResponse().send('<p>').headers['content-type']", "text/html; charset=utf-8"),
 ("createResponse().set('Content-Type','text/plain').send('a').headers", {"content-type": "text/plain"}),
 ("(()=>{const r=createResponse();r.redirect('/login');return [r.statusCode,r.headers.location,r.body]})()", [302, "/login", ""]),
 ("(()=>{const r=createResponse().json(1);let m;try{r.redirect('/x')}catch(e){m=e.message}return [m,r.statusCode,r.body]})()", ["headers already sent", 200, "1"]),
 ("(()=>{const r=createResponse();return [r.statusCode,r.body,r.finished]})()", [200, None, False])])

lab("051-learn-express-6", "strip a mount prefix like app.use", "mountUrl(mountPath, url)",
"""Implement mountUrl(mountPath, url) to compute what a sub-application sees when it is mounted with app.use(mountPath, sub).
url may include a query string. mountPath starts with '/' and may end with '/' (ignore that trailing slash; '/' mounts everything).
The mount matches only at a segment boundary: the path part of url equals mountPath or starts with mountPath followed by '/'. Matching is case-insensitive.
When it matches return {baseUrl, url}: baseUrl is the matched part exactly as written in the request ('' for '/'), and url is the remainder, always starting with '/', with the query string kept.
When it does not match return null.""",
r"""
function mountUrl(mountPath, url) {
  const mount = mountPath.replace(/\/+$/, '');
  const at = url.indexOf('?');
  const path = at < 0 ? url : url.slice(0, at);
  const query = at < 0 ? '' : url.slice(at);
  if (path.slice(0, mount.length).toLowerCase() !== mount.toLowerCase()) return null;
  const rest = path.slice(mount.length);
  if (rest && !rest.startsWith('/')) return null;
  return { baseUrl: path.slice(0, mount.length), url: (rest || '/') + query };
}""",
[("mountUrl('/api', '/api/users?x=1')", {"baseUrl": "/api", "url": "/users?x=1"}),
 ("mountUrl('/api', '/apiv2/users')", None),
 ("mountUrl('/api/', '/API')", {"baseUrl": "/API", "url": "/"}),
 ("mountUrl('/api', '/api?next=/x')", {"baseUrl": "/api", "url": "/?next=/x"}),
 ("mountUrl('/', '/a/b')", {"baseUrl": "", "url": "/a/b"}),
 ("mountUrl('/a/b', '/a')", None),
 ("mountUrl('/a', '/x?/a')", None)])

lab("061-learn-express-7", "read cookies from the request header", "parseCookies(header)",
"""Implement parseCookies(header) to build req.cookies from the Cookie request header.
header may be undefined, which gives {}. Split on ';'. Each piece splits at its first '=' into name and value, both trimmed; skip pieces without '=' or with an empty name.
If the value is wrapped in double quotes remove them. Then decode it with decodeURIComponent, keeping the undecoded value if that fails. Names are not decoded.
The first occurrence of a name wins. A cookie called 'toString' or 'constructor' must work like any other name.""",
r"""
function parseCookies(header) {
  const out = {};
  for (const piece of (header || '').split(';')) {
    const at = piece.indexOf('=');
    if (at < 0) continue;
    const name = piece.slice(0, at).trim();
    let value = piece.slice(at + 1).trim();
    if (!name || Object.prototype.hasOwnProperty.call(out, name)) continue;
    if (value.length > 1 && value.startsWith('"') && value.endsWith('"')) value = value.slice(1, -1);
    try { value = decodeURIComponent(value); } catch (e) { /* keep raw */ }
    out[name] = value;
  }
  return out;
}""",
[("parseCookies('sid=abc; theme=dark')", {"sid": "abc", "theme": "dark"}),
 ("parseCookies(undefined)", {}),
 ("parseCookies('a=\"x y\"; b=c%3Dd; t=k=v==')", {"a": "x y", "b": "c=d", "t": "k=v=="}),
 ("parseCookies('bad=%E0; junk; =novalue; e=')", {"bad": "%E0", "e": ""}),
 ("parseCookies('id=1; id=2')", {"id": "1"}),
 ("parseCookies('toString=1; constructor=2')", {"toString": "1", "constructor": "2"})])

lab("071-learn-express-8", "negotiate the response content type", "negotiateType(accept, offered)",
"""Implement negotiateType(accept, offered) to choose a response format from the Accept header.
offered is a list of media types such as ['application/json', 'text/html'] in server preference order. An undefined or blank accept returns offered[0].
accept is a comma-separated list of ranges ('type/sub', 'type/*' or '*/*'), each with optional parameters; q defaults to 1.
For each offered type, its quality is the q of the most specific matching range (exact beats 'type/*' beats '*/*'); with no match or q=0 it is not acceptable.
Return the acceptable offered type with the highest quality, ties going to the earlier offered one, or null if none is acceptable. Matching is case-insensitive.""",
r"""
function negotiateType(accept, offered) {
  if (!accept || !accept.trim()) return offered[0];
  const ranges = accept.split(',').map(part => {
    const [range, ...params] = part.split(';').map(s => s.trim().toLowerCase());
    const q = params.find(p => p.startsWith('q='));
    return { range, q: q ? Number(q.slice(2)) : 1 };
  });
  let best = null, bestQ = 0;
  for (const type of offered) {
    const t = type.toLowerCase();
    const hit = [t, t.split('/')[0] + '/*', '*/*'].map(c => ranges.find(r => r.range === c)).find(Boolean);
    if (hit && hit.q > bestQ) { best = type; bestQ = hit.q; }
  }
  return best;
}""",
[("negotiateType('text/html,application/json;q=0.9', ['application/json','text/html'])", "text/html"),
 ("negotiateType(undefined, ['application/json','text/html'])", "application/json"),
 ("negotiateType('*/*', ['text/csv','text/html'])", "text/csv"),
 ("negotiateType('text/*;q=0.5, text/html;q=0, */*;q=0.1', ['text/html','application/json','text/plain'])", "text/plain"),
 ("negotiateType('image/png', ['application/json'])", None),
 ("negotiateType('APPLICATION/JSON; charset=utf-8; q=0.2', ['text/html','application/json'])", "application/json")])

lab("081-learn-express-9", "parse a raw HTTP request head", "parseRequestHead(raw)",
"""Implement parseRequestHead(raw) to see what Node's HTTP server does before your handler runs.
raw is the request text; lines end with '\\r\\n' and the head ends at the first empty line (everything after it is ignored).
The first line is 'METHOD target HTTP/1.0' or 'HTTP/1.1' with single spaces and an upper-case method. Each header line is 'Name: value'; the name has no spaces and the value is trimmed.
Return {method, url, version, headers} with version '1.0' or '1.1' and header names lower-cased. Repeated headers are joined with ', ' (for 'cookie' with '; '); for 'host' and 'content-length' the first one is kept.
Return null if there is no empty line, the request line is wrong, or a header line is invalid.""",
r"""
function parseRequestHead(raw) {
  const end = raw.indexOf('\r\n\r\n');
  if (end < 0) return null;
  const [first, ...lines] = raw.slice(0, end).split('\r\n');
  const m = first.match(/^([A-Z]+) (\S+) HTTP\/(1\.[01])$/);
  if (!m) return null;
  const headers = {};
  for (const line of lines) {
    const h = line.match(/^([^\s:]+):(.*)$/);
    if (!h) return null;
    const name = h[1].toLowerCase(), value = h[2].trim();
    if (!Object.prototype.hasOwnProperty.call(headers, name)) headers[name] = value;
    else if (name !== 'host' && name !== 'content-length') headers[name] += (name === 'cookie' ? '; ' : ', ') + value;
  }
  return { method: m[1], url: m[2], version: m[3], headers };
}""",
[("parseRequestHead('GET /a?b=1 HTTP/1.1\\r\\nHost: x.io\\r\\nAccept: */*\\r\\n\\r\\n')", {"method": "GET", "url": "/a?b=1", "version": "1.1", "headers": {"host": "x.io", "accept": "*/*"}}),
 ("parseRequestHead('POST / HTTP/1.0\\r\\nCookie: a=1\\r\\ncookie: b=2\\r\\nX-A: 1\\r\\nx-a: 2\\r\\nHost: h1\\r\\nHost: h2\\r\\n\\r\\nbody: no').headers", {"cookie": "a=1; b=2", "x-a": "1, 2", "host": "h1"}),
 ("parseRequestHead('GET / HTTP/1.1\\r\\nHost: x')", None),
 ("parseRequestHead('get / HTTP/1.1\\r\\n\\r\\n')", None),
 ("parseRequestHead('GET / HTTP/1.1\\r\\nBad Name: 1\\r\\n\\r\\n')", None),
 ("parseRequestHead('GET / HTTP/1.1\\r\\n\\r\\n').headers", {})])

lab("091-learn-express-10", "find the real client IP behind proxies", "clientIp(req, trustedProxies)",
"""Implement clientIp(req, trustedProxies) to get the caller's address for logging and rate limiting without trusting spoofed headers.
req has socket.remoteAddress and headers['x-forwarded-for'] (a comma-separated string, possibly absent). trustedProxies is an array of addresses.
First strip a leading '::ffff:' from every address and trim entries; ignore empty header entries.
If the socket address is not trusted, return it (the header is ignored). Otherwise walk the header from right to left and return the first address that is not trusted.
If every header entry is trusted return the leftmost one, and if there is no entry return the socket address.""",
r"""
function clientIp(req, trustedProxies) {
  const clean = a => a.trim().replace(/^::ffff:/i, '');
  const trusted = new Set(trustedProxies.map(clean));
  const remote = clean(req.socket.remoteAddress);
  if (!trusted.has(remote)) return remote;
  const chain = (req.headers['x-forwarded-for'] || '').split(',').map(clean).filter(Boolean);
  for (let i = chain.length - 1; i >= 0; i--) if (!trusted.has(chain[i])) return chain[i];
  return chain.length ? chain[0] : remote;
}""",
[("clientIp({socket:{remoteAddress:'10.0.0.1'},headers:{'x-forwarded-for':'6.6.6.6, 203.0.113.9, 10.0.0.2'}}, ['10.0.0.1','10.0.0.2'])", "203.0.113.9"),
 ("clientIp({socket:{remoteAddress:'198.51.100.7'},headers:{'x-forwarded-for':'1.2.3.4'}}, ['10.0.0.1'])", "198.51.100.7"),
 ("clientIp({socket:{remoteAddress:'::ffff:10.0.0.1'},headers:{'x-forwarded-for':'::ffff:8.8.8.8'}}, ['10.0.0.1'])", "8.8.8.8"),
 ("clientIp({socket:{remoteAddress:'10.0.0.1'},headers:{}}, ['10.0.0.1'])", "10.0.0.1"),
 ("clientIp({socket:{remoteAddress:'10.0.0.1'},headers:{'x-forwarded-for':'10.0.0.3, 10.0.0.2'}}, ['10.0.0.1','10.0.0.2','10.0.0.3'])", "10.0.0.3"),
 ("clientIp({socket:{remoteAddress:'10.0.0.1'},headers:{'x-forwarded-for':'5.5.5.5, ,'}}, ['10.0.0.1'])", "5.5.5.5")])

# ---------------------------------------------------------------- Project / production-streams
lab("015-production-streams-2", "split stream chunks into complete lines", "createLineSplitter()",
"""Implement createLineSplitter() to turn arbitrary text chunks from a stream into whole lines.
It returns {push(chunk), end()}. push appends the chunk and returns an array of the lines completed by it, without their '\\n' or '\\r\\n' terminators (empty lines are included).
A partial line is kept for the next push, even when the chunk boundary falls between '\\r' and '\\n'.
end() returns an array with the remaining partial line, or [] when nothing is left, and resets the splitter.""",
r"""
function createLineSplitter() {
  let rest = '';
  const clean = l => l.endsWith('\r') ? l.slice(0, -1) : l;
  return {
    push(chunk) {
      const parts = (rest + chunk).split('\n');
      rest = parts.pop();
      return parts.map(clean);
    },
    end() {
      const out = rest ? [clean(rest)] : [];
      rest = '';
      return out;
    },
  };
}""",
[("(()=>{const s=createLineSplitter();return [s.push('a\\nbb'),s.push('b\\nc'),s.end()]})()", [["a"], ["bbb"], ["c"]]),
 ("(()=>{const s=createLineSplitter();return [s.push('x\\r'),s.push('\\ny\\r\\n'),s.end()]})()", [[], ["x", "y"], []]),
 ("createLineSplitter().push('\\n\\n')", ["", ""]),
 ("(()=>{const s=createLineSplitter();return [s.push('ab'),s.push(''),s.push('cd'),s.end(),s.end()]})()", [[], [], [], ["abcd"], []]),
 ("(()=>{const s=createLineSplitter();s.push('old');s.end();return s.push('new\\n')})()", ["new"])])

lab("025-production-streams-3", "parse NDJSON arriving in chunks", "parseNdjson(chunks)",
"""Implement parseNdjson(chunks) to import newline-delimited JSON that arrives split at arbitrary points.
chunks is an array of strings; records are separated by '\\n' and may span several chunks. The last record may lack a newline.
Return {records, errors}: records holds the parsed values in order; errors holds {line} for every non-blank line that is not valid JSON, where line is its 1-based line number (blank lines are skipped but still counted).
One bad line must not stop the import.""",
r"""
function parseNdjson(chunks) {
  const records = [], errors = [];
  chunks.join('').split('\n').forEach((text, i) => {
    if (!text.trim()) return;
    try { records.push(JSON.parse(text)); } catch (e) { errors.push({ line: i + 1 }); }
  });
  return { records, errors };
}""",
[("parseNdjson(['{\"a\":1}\\n{\"b\"', ':2}\\n'])", {"records": [{"a": 1}, {"b": 2}], "errors": []}),
 ("parseNdjson(['1\\nnope\\n\\n', '3\\n{'])", {"records": [1, 3], "errors": [{"line": 2}, {"line": 5}]}),
 ("parseNdjson(['[1,', '2]'])", {"records": [[1, 2]], "errors": []}),
 ("parseNdjson(['{\"s\":\"a\\\\nb\"}\\r\\n'])", {"records": [{"s": "a\nb"}], "errors": []}),
 ("parseNdjson([])", {"records": [], "errors": []}),
 ("parseNdjson(['nul', 'l\\nfalse'])", {"records": [None, False], "errors": []})])

lab("035-production-streams-4", "re-chunk buffers into fixed-size parts", "rechunk(buffers, size)",
"""Implement rechunk(buffers, size) to prepare a stream for multipart upload in equal parts.
buffers is an array of Buffer objects of any lengths. Return an array of Buffers where every part has exactly size bytes except the last, which holds the remainder.
Bytes keep their order, no empty Buffer is returned, and empty input gives []. size is a positive integer; otherwise throw Error('invalid size').""",
r"""
function rechunk(buffers, size) {
  if (!Number.isInteger(size) || size <= 0) throw new Error('invalid size');
  const all = Buffer.concat(buffers);
  const out = [];
  for (let i = 0; i < all.length; i += size) out.push(all.subarray(i, i + size));
  return out;
}""",
[("rechunk([Buffer.from('abc'),Buffer.from('defgh')], 3).map(String)", ["abc", "def", "gh"]),
 ("rechunk([Buffer.from('a'),Buffer.alloc(0),Buffer.from('b'),Buffer.from('c'),Buffer.from('d')], 2).map(String)", ["ab", "cd"]),
 ("rechunk([Buffer.from('hi')], 10).map(String)", ["hi"]),
 ("[rechunk([], 4), rechunk([Buffer.alloc(0)], 4)].map(a=>a.length)", [0, 0]),
 ("rechunk([Buffer.from([0,255,128,1])], 3).map(b=>[Buffer.isBuffer(b), ...b])", [[True, 0, 255, 128], [True, 1]]),
 (E("return rechunk([], 0).length"), "error:invalid size"),
 (E("return rechunk([], 1.5).length"), "error:invalid size")])

lab("045-production-streams-5", "decode UTF-8 split across chunks", "decodeUtf8(buffers)",
"""Implement decodeUtf8(buffers) to fix garbled characters when multi-byte UTF-8 is split between stream chunks.
buffers is an array of Buffer objects. Return an array with one string per input chunk containing the characters that became complete with that chunk ('' if none),
followed by one extra final string for whatever is left at the end (incomplete bytes become the replacement character U+FFFD, otherwise it is '').
Joining the result must give the same text as decoding all bytes at once. The global TextDecoder with {stream: true} may be used.""",
r"""
function decodeUtf8(buffers) {
  const decoder = new TextDecoder('utf-8');
  const out = buffers.map(b => decoder.decode(b, { stream: true }));
  out.push(decoder.decode());
  return out;
}""",
[("decodeUtf8([Buffer.from([0x63,0xc3]), Buffer.from([0xa9,0x21])])", ["c", "é!", ""]),
 ("(()=>{const b=Buffer.from('€');return decodeUtf8([b.subarray(0,1),b.subarray(1,2),b.subarray(2)])})()", ["", "", "€", ""]),
 ("decodeUtf8([Buffer.from([0x41,0xe2,0x82])])", ["A", "�"]),
 ("decodeUtf8([])", [""]),
 ("(()=>{const b=Buffer.from('a😀b');const parts=[];for(const x of b)parts.push(Buffer.from([x]));const r=decodeUtf8(parts);return [r.join(''),r.length]})()", ["a😀b", 7])])

lab("055-production-streams-6", "model writable backpressure", "createWritableBuffer(highWaterMark)",
"""Implement createWritableBuffer(highWaterMark) to model how a Node writable stream signals backpressure.
It returns {write(chunk), consume(n), onDrain(fn), length()}. Chunks are strings and length() is the number of characters waiting.
write adds the chunk and returns true only if the waiting length is still strictly below highWaterMark; once it returns false a drain is needed.
consume(n) removes up to n characters from the front, in write order, and returns them as one string.
When a drain is needed and consume leaves the buffer completely empty, call each registered listener once, in registration order, and clear the need. Without a previous false from write, no drain is emitted.""",
r"""
function createWritableBuffer(highWaterMark) {
  let data = '', needDrain = false;
  const listeners = [];
  return {
    length: () => data.length,
    onDrain: fn => { listeners.push(fn); },
    write(chunk) {
      data += chunk;
      const ok = data.length < highWaterMark;
      if (!ok) needDrain = true;
      return ok;
    },
    consume(n) {
      const out = data.slice(0, n);
      data = data.slice(out.length);
      if (needDrain && data === '') { needDrain = false; listeners.forEach(fn => fn()); }
      return out;
    },
  };
}""",
[("(()=>{const w=createWritableBuffer(5);return [w.write('ab'),w.write('cde'),w.length()]})()", [True, False, 5]),
 ("(()=>{const w=createWritableBuffer(4),log=[];w.onDrain(()=>log.push('d1'));w.onDrain(()=>log.push('d2'));w.write('abcdef');const a=w.consume(4);const mid=log.length;const b=w.consume(10);return [a,mid,b,log]})()", ["abcd", 0, "ef", ["d1", "d2"]]),
 ("(()=>{const w=createWritableBuffer(10);let n=0;w.onDrain(()=>n++);w.write('abc');w.consume(3);return n})()", 0),
 ("(()=>{const w=createWritableBuffer(2);let n=0;w.onDrain(()=>n++);w.write('ab');w.consume(2);w.consume(2);w.write('a');w.consume(1);return n})()", 1),
 ("(()=>{const w=createWritableBuffer(3);w.write('ab');w.write('cd');return [w.consume(3),w.length(),w.write('e')]})()", ["abc", 1, True])])

lab("065-production-streams-7", "decode length-prefixed frames", "createFrameDecoder(maxLength)",
"""Implement createFrameDecoder(maxLength) to read messages from a TCP stream where each frame is a 4-byte big-endian length followed by that many payload bytes.
It returns {push(buffer)}. push accepts any Buffer slice (a header or payload may be split anywhere, and one buffer may hold many frames) and returns an array of the payloads completed by it, each decoded as a UTF-8 string.
A zero length frame gives ''. If a header announces more than maxLength bytes, throw Error('frame too large') as soon as the header is complete.""",
r"""
function createFrameDecoder(maxLength) {
  let buf = Buffer.alloc(0);
  return {
    push(chunk) {
      buf = Buffer.concat([buf, chunk]);
      const out = [];
      while (buf.length >= 4) {
        const len = buf.readUInt32BE(0);
        if (len > maxLength) throw new Error('frame too large');
        if (buf.length < 4 + len) break;
        out.push(buf.toString('utf8', 4, 4 + len));
        buf = buf.subarray(4 + len);
      }
      return out;
    },
  };
}""",
[("createFrameDecoder(100).push(Buffer.from([0,0,0,2,104,105,0,0,0,0,0,0,0,1,33]))", ["hi", "", "!"]),
 ("(()=>{const d=createFrameDecoder(100);const b=Buffer.from([0,0,0,3,97,98,99]);return [...b].map(x=>d.push(Buffer.from([x])).join(''))})()", ["", "", "", "", "", "", "abc"]),
 ("(()=>{const d=createFrameDecoder(10);return [d.push(Buffer.from([0,0])),d.push(Buffer.from([0,1,120,0])),d.push(Buffer.from([0,0,1,121]))]})()", [[], ["x"], ["y"]]),
 (E("return createFrameDecoder(4).push(Buffer.from([0,0,0,5]))"), "error:frame too large"),
 ("createFrameDecoder(2).push(Buffer.from([0,0,0,2,0xc3,0xa9]))", ["é"])])

lab("075-production-streams-8", "parse a server-sent events stream", "parseSse(chunks)",
"""Implement parseSse(chunks) to read events from a text/event-stream response delivered in arbitrary string chunks.
Lines end with '\\n' or '\\r\\n'. A blank line dispatches the current event; anything not followed by a blank line is discarded.
Each line is 'field: value' (one space after the colon is removed; a line without ':' is a field with empty value). Lines starting with ':' are comments.
'data' lines are joined with '\\n'; 'event' sets the type (default 'message'); 'id' sets the last event id, which persists for later events; other fields are ignored.
Return an array of {event, data, id} (id is '' until one is seen). A blank line with no data lines dispatches nothing but resets the event type.""",
r"""
function parseSse(chunks) {
  const lines = chunks.join('').split('\n');
  lines.pop();
  const out = [];
  let data = [], type = '', id = '';
  for (const raw of lines) {
    const line = raw.replace(/\r$/, '');
    if (line === '') {
      if (data.length) out.push({ event: type || 'message', data: data.join('\n'), id });
      data = [];
      type = '';
      continue;
    }
    if (line.startsWith(':')) continue;
    const at = line.indexOf(':');
    const field = at < 0 ? line : line.slice(0, at);
    const value = at < 0 ? '' : line.slice(at + 1).replace(/^ /, '');
    if (field === 'data') data.push(value);
    else if (field === 'event') type = value;
    else if (field === 'id') id = value;
  }
  return out;
}""",
[("parseSse(['data: hel', 'lo\\n\\nevent: tick\\ndata: 1\\n\\n'])", [{"event": "message", "data": "hello", "id": ""}, {"event": "tick", "data": "1", "id": ""}]),
 ("parseSse([': ping\\r\\nid: 7\\r\\ndata: a\\r\\ndata:  b\\r\\n\\r\\ndata\\r\\n\\r\\n'])", [{"event": "message", "data": "a\n b", "id": "7"}, {"event": "message", "data": "", "id": "7"}]),
 ("parseSse(['event: x\\n\\ndata: y\\n\\n'])", [{"event": "message", "data": "y", "id": ""}]),
 ("parseSse(['data: unfinished\\n'])", []),
 ("parseSse(['retry: 10\\nfoo: bar\\ndata:{\"a\":1}\\n\\n'])", [{"event": "message", "data": "{\"a\":1}", "id": ""}])])

lab("085-production-streams-9", "encode HTTP chunked transfer encoding", "encodeChunked(chunks, trailers)",
"""Implement encodeChunked(chunks, trailers) to produce an HTTP/1.1 chunked response body and return it as a string.
chunks is an array of strings. For each non-empty chunk write its length in UTF-8 bytes as lower-case hexadecimal, '\\r\\n', the chunk, '\\r\\n'. Empty chunks are skipped, because a zero size would end the body early.
Finish with '0\\r\\n', then one 'Name: value\\r\\n' line per entry of the optional trailers object in its key order, then '\\r\\n'.""",
r"""
function encodeChunked(chunks, trailers) {
  let out = '';
  for (const c of chunks) if (c.length) out += Buffer.byteLength(c).toString(16) + '\r\n' + c + '\r\n';
  out += '0\r\n';
  for (const [k, v] of Object.entries(trailers || {})) out += k + ': ' + v + '\r\n';
  return out + '\r\n';
}""",
[("encodeChunked(['Wiki','pedia'])", "4\r\nWiki\r\n5\r\npedia\r\n0\r\n\r\n"),
 ("encodeChunked([])", "0\r\n\r\n"),
 ("encodeChunked(['', 'a', ''])", "1\r\na\r\n0\r\n\r\n"),
 ("encodeChunked(['é€'])", "5\r\né€\r\n0\r\n\r\n"),
 ("encodeChunked(['x'.repeat(26)]).split('\\r\\n')[0]", "1a"),
 ("encodeChunked(['ok'], {'X-Checksum':'abc','X-Rows':2})", "2\r\nok\r\n0\r\nX-Checksum: abc\r\nX-Rows: 2\r\n\r\n")])

lab("095-production-streams-10", "parse CSV rows from stream chunks", "parseCsvChunks(chunks)",
"""Implement parseCsvChunks(chunks) to import a CSV upload that is delivered in arbitrary string chunks.
Return an array of rows, each an array of strings. Fields are separated by ',' and rows by '\\n' or '\\r\\n'.
A field that starts with '"' is quoted: it may contain commas and newlines, and '""' means one quote; chunk boundaries can fall anywhere, including between the two quotes.
A final row without a newline is included; a final newline does not add an empty row; a blank line in the middle is the row [''].
Throw Error('unterminated quote') if the input ends inside a quoted field.""",
r"""
function parseCsvChunks(chunks) {
  const text = chunks.join('');
  const rows = [];
  let row = [], field = '', quoted = false, started = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (c === '"') quoted = false;
      else field += c;
      continue;
    }
    if (c === '"' && field === '') { quoted = true; started = true; }
    else if (c === ',') { row.push(field); field = ''; started = true; }
    else if (c === '\n' || (c === '\r' && text[i + 1] === '\n')) {
      if (c === '\r') i++;
      row.push(field);
      rows.push(row);
      row = []; field = ''; started = false;
    } else { field += c; started = true; }
  }
  if (quoted) throw new Error('unterminated quote');
  if (started) { row.push(field); rows.push(row); }
  return rows;
}""",
[("parseCsvChunks(['id,na','me\\n1,\"Doe, J\"\\n'])", [["id", "name"], ["1", "Doe, J"]]),
 ("parseCsvChunks(['\"say \"', '\"hi\"\"\",2'])", [["say \"hi\"", "2"]]),
 ("parseCsvChunks(['\"l1\\nl2\",x\\r', '\\ny,'])", [["l1\nl2", "x"], ["y", ""]]),
 ("parseCsvChunks(['a\\n\\nb\\n'])", [["a"], [""], ["b"]]),
 ("[parseCsvChunks([]), parseCsvChunks(['\"\"'])]", [[], [[""]]]),
 (E("return parseCsvChunks(['a,\"oops'])"), "error:unterminated quote")])

# ---------------------------------------------------------------- Project / integration-deployment
lab("020-integration-deployment-2", "aggregate dependency health checks", "healthReport(checks)",
"""Implement healthReport(checks) to build the response of a readiness endpoint.
checks is an array of {name, critical, run}. Call every run() in order, even after a failure. A check passes when run() returns anything except false; it fails when it returns false or throws.
Return {status, code, failing}: status is 'down' with code 503 if any critical check fails, else 'degraded' with code 200 if any other check fails, else 'ok' with code 200.
failing lists {name, error} for failed checks in order, where error is the thrown message, or 'check returned false'.""",
r"""
function healthReport(checks) {
  const failing = [];
  let critical = false;
  for (const c of checks) {
    let error = null;
    try { if (c.run() === false) error = 'check returned false'; } catch (e) { error = e.message; }
    if (error !== null) {
      failing.push({ name: c.name, error });
      if (c.critical) critical = true;
    }
  }
  return { status: critical ? 'down' : failing.length ? 'degraded' : 'ok', code: critical ? 503 : 200, failing };
}""",
[("healthReport([{name:'db',critical:true,run:()=>{throw new Error('ECONNREFUSED')}},{name:'cache',critical:false,run:()=>false}])", {"status": "down", "code": 503, "failing": [{"name": "db", "error": "ECONNREFUSED"}, {"name": "cache", "error": "check returned false"}]}),
 ("healthReport([{name:'db',critical:true,run:()=>true},{name:'mail',critical:false,run:()=>false}])", {"status": "degraded", "code": 200, "failing": [{"name": "mail", "error": "check returned false"}]}),
 ("healthReport([{name:'a',critical:true,run:()=>{}}, {name:'b',critical:true,run:()=>0}])", {"status": "ok", "code": 200, "failing": []}),
 ("healthReport([])", {"status": "ok", "code": 200, "failing": []}),
 ("(()=>{const log=[];healthReport([{name:'a',critical:true,run:()=>{log.push('a');return false}},{name:'b',critical:false,run:()=>{log.push('b')}}]);return log})()", ["a", "b"])])

lab("030-integration-deployment-3", "drain requests during graceful shutdown", "createDrainController(onClosed)",
"""Implement createDrainController(onClosed) to track in-flight requests so that a deploy does not kill them.
It returns {start(), shutdown(), forceClose(), state()}.
start() is called when a request arrives: while running it returns a done() function, after shutdown it returns null. Calling one done() twice must count only once.
shutdown() stops accepting new requests; onClosed(abandoned) is called with 0 as soon as nothing is in flight (immediately if already idle).
forceClose() is the deadline: it stops accepting and, if not already closed, calls onClosed with the number of requests still in flight. onClosed is called exactly once overall.
state() returns {phase, inFlight} where phase is 'running', 'draining' or 'closed'.""",
r"""
function createDrainController(onClosed) {
  let phase = 'running', inFlight = 0;
  const close = () => { if (phase !== 'closed') { phase = 'closed'; onClosed(inFlight); } };
  return {
    state: () => ({ phase, inFlight }),
    start() {
      if (phase !== 'running') return null;
      inFlight++;
      let finished = false;
      return () => {
        if (finished) return;
        finished = true;
        inFlight--;
        if (phase === 'draining' && inFlight === 0) close();
      };
    },
    shutdown() {
      if (phase !== 'running') return;
      phase = 'draining';
      if (inFlight === 0) close();
    },
    forceClose: close,
  };
}""",
[("(()=>{const log=[];const c=createDrainController(n=>log.push(n));const a=c.start(),b=c.start();c.shutdown();const r=c.start();a();const mid=c.state();b();return [r,mid,c.state().phase,log]})()", [None, {"phase": "draining", "inFlight": 1}, "closed", [0]]),
 ("(()=>{const log=[];const c=createDrainController(n=>log.push(n));c.shutdown();c.shutdown();c.forceClose();return [log,c.state().phase]})()", [[0], "closed"]),
 ("(()=>{const c=createDrainController(()=>{});const a=c.start();c.start();a();a();return c.state()})()", {"phase": "running", "inFlight": 1}),
 ("(()=>{const log=[];const c=createDrainController(n=>log.push(n));const a=c.start();c.start();c.shutdown();c.forceClose();a();return [log,c.start()]})()", [[2], None]),
 ("(()=>{const log=[];const c=createDrainController(n=>log.push(n));c.start()();return [log,c.state().phase]})()", [[], "running"])])

lab("040-integration-deployment-4", "compare semantic versions for releases", "compareSemver(a, b)",
"""Implement compareSemver(a, b) to order release versions according to semantic versioning; return -1, 0 or 1.
A version is MAJOR.MINOR.PATCH with an optional leading 'v', an optional '-prerelease' of dot-separated identifiers, and an optional '+build' that is ignored.
Compare the three numbers numerically. A prerelease is lower than the same version without one. Compare prerelease identifiers left to right: numeric ones numerically,
others by ASCII order, numeric is always lower than text, and when all shared identifiers are equal the shorter list is lower.
Throw Error('invalid version') if either input is not of this form (numbers without leading zeros).""",
r"""
function compareSemver(a, b) {
  const parse = v => {
    const m = /^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?$/.exec(v);
    if (!m) throw new Error('invalid version');
    return { core: [+m[1], +m[2], +m[3]], pre: m[4] ? m[4].split('.') : [] };
  };
  const x = parse(a), y = parse(b);
  const cmp = (p, q) => p < q ? -1 : p > q ? 1 : 0;
  for (let i = 0; i < 3; i++) if (x.core[i] !== y.core[i]) return cmp(x.core[i], y.core[i]);
  if (!x.pre.length || !y.pre.length) return cmp(y.pre.length ? 1 : 0, x.pre.length ? 1 : 0);
  for (let i = 0; i < Math.min(x.pre.length, y.pre.length); i++) {
    const p = x.pre[i], q = y.pre[i];
    if (p === q) continue;
    const pn = /^\d+$/.test(p), qn = /^\d+$/.test(q);
    if (pn && qn) return cmp(+p, +q);
    if (pn !== qn) return pn ? -1 : 1;
    return cmp(p, q);
  }
  return cmp(x.pre.length, y.pre.length);
}""",
[("compareSemver('v1.10.0', '1.9.3')", 1),
 ("compareSemver('2.0.0-rc.1', '2.0.0')", -1),
 ("[compareSemver('1.0.0+b1','1.0.0+b2'), compareSemver('1.0.0','1.0.0-alpha')]", [0, 1]),
 ("[compareSemver('1.0.0-rc.2','1.0.0-rc.10'), compareSemver('1.0.0-alpha','1.0.0-alpha.1'), compareSemver('1.0.0-1','1.0.0-a'), compareSemver('1.0.0-beta','1.0.0-alpha')]", [-1, -1, -1, 1]),
 (E("return compareSemver('1.2','1.2.0')"), "error:invalid version"),
 (E("return compareSemver('1.2.0','01.2.0')"), "error:invalid version")])

lab("050-integration-deployment-5", "check the Node version against engines", "satisfiesEngine(version, range)",
"""Implement satisfiesEngine(version, range) to fail a deploy early when the Node version does not match package.json engines.
version is 'MAJOR.MINOR.PATCH' with an optional leading 'v'. range is one or more alternatives separated by '||'; each alternative is comparators separated by spaces that must all hold.
A comparator is an operator (>=, >, <=, <, =, ^ or nothing) followed directly by 1 to 3 numbers separated by dots; missing parts count as 0.
'^X.Y.Z' means >= X.Y.Z and < (X+1).0.0 (majors are 1 or higher). A bare version or '=' matches only the parts written ('18' matches every 18.x.y, '18.2' every 18.2.x). '*' matches anything.
Return true or false.""",
r"""
function satisfiesEngine(version, range) {
  const v = version.replace(/^v/, '').split('.').map(Number);
  const cmp = (a, b) => { for (let i = 0; i < 3; i++) if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1; return 0; };
  const test = c => {
    if (c === '*') return true;
    const [, op = '', num] = /^(>=|<=|>|<|=|\^)?(.+)$/.exec(c);
    const parts = num.split('.').map(Number);
    const full = [parts[0], parts[1] || 0, parts[2] || 0];
    if (op === '^') return cmp(v, full) >= 0 && v[0] === full[0];
    if (op === '' || op === '=') return parts.every((p, i) => p === v[i]);
    const r = cmp(v, full);
    return op === '>=' ? r >= 0 : op === '>' ? r > 0 : op === '<=' ? r <= 0 : r < 0;
  };
  return range.split('||').some(alt => alt.trim().split(/\s+/).every(test));
}""",
[("satisfiesEngine('v20.11.0', '>=18 <21')", True),
 ("['16.20.0','18.0.0','20.9.9','21.0.0'].map(v=>satisfiesEngine(v,'>=18 <21'))", [False, True, True, False]),
 ("['18.19.0','19.0.0','22.3.0','22.2.9'].map(v=>satisfiesEngine(v,'^18.12.0 || ^22.3'))", [True, False, True, False]),
 ("[satisfiesEngine('18.2.5','18'), satisfiesEngine('18.2.5','18.2'), satisfiesEngine('18.3.0','=18.2'), satisfiesEngine('1.2.3','*')]", [True, True, False, True]),
 ("[satisfiesEngine('20.0.0','>20'), satisfiesEngine('20.0.1','>20'), satisfiesEngine('20.0.0','<=20')]", [False, True, True])])

lab("060-integration-deployment-6", "plan a rolling restart in batches", "planRollout(instances, options)",
"""Implement planRollout(instances, options) to order a rolling deploy without dropping below capacity.
instances is an array of {id, healthy}. options is {maxUnavailable, minHealthy}. Unhealthy instances cannot reduce capacity, so they all go first together as one batch (when there are any), in input order.
The healthy ones follow in input order in batches of size min(maxUnavailable, H - minHealthy), where H is the total number of instances (every earlier batch is assumed to come back healthy).
Return an array of batches of ids. If there are healthy instances but that batch size is less than 1, throw Error('rollout blocked'). No instances gives [].""",
r"""
function planRollout(instances, { maxUnavailable, minHealthy }) {
  const sick = instances.filter(i => !i.healthy).map(i => i.id);
  const well = instances.filter(i => i.healthy).map(i => i.id);
  const size = Math.min(maxUnavailable, instances.length - minHealthy);
  if (well.length && size < 1) throw new Error('rollout blocked');
  const out = sick.length ? [sick] : [];
  for (let i = 0; i < well.length; i += size) out.push(well.slice(i, i + size));
  return out;
}""",
[("planRollout([{id:'a',healthy:true},{id:'b',healthy:false},{id:'c',healthy:true},{id:'d',healthy:true}], {maxUnavailable:2,minHealthy:2})", [["b"], ["a", "c"], ["d"]]),
 ("planRollout(['a','b','c'].map(id=>({id,healthy:true})), {maxUnavailable:3,minHealthy:2})", [["a"], ["b"], ["c"]]),
 ("planRollout([], {maxUnavailable:1,minHealthy:1})", []),
 (E("return planRollout([{id:'a',healthy:true}], {maxUnavailable:1,minHealthy:1})"), "error:rollout blocked"),
 ("planRollout([{id:'x',healthy:false},{id:'y',healthy:false}], {maxUnavailable:0,minHealthy:2})", [["x", "y"]]),
 (E("return planRollout([{id:'a',healthy:true},{id:'b',healthy:true}], {maxUnavailable:0,minHealthy:0})"), "error:rollout blocked")])

lab("070-integration-deployment-7", "honour the Retry-After header", "retryAfterMs(response, nowMs)",
"""Implement retryAfterMs(response, nowMs) to decide how long an integration client should wait before calling an API again.
response is {status, headers} with lower-case header names. Return null when the status is not 429 or 503 (no retry).
Read headers['retry-after']: a value of digits only is seconds; otherwise try it as an HTTP date with Date.parse and wait until then (never below 0).
Cap the wait at 60000. If the header is missing or unparsable (for example '-5' or '1.5'), return 1000. Only strings containing letters are tried as dates.""",
r"""
function retryAfterMs(response, nowMs) {
  if (response.status !== 429 && response.status !== 503) return null;
  const raw = String(response.headers['retry-after'] ?? '').trim();
  let wait = 1000;
  if (/^\d+$/.test(raw)) wait = Number(raw) * 1000;
  else if (/[A-Za-z]/.test(raw) && !Number.isNaN(Date.parse(raw))) wait = Math.max(0, Date.parse(raw) - nowMs);
  return Math.min(wait, 60000);
}""",
[("retryAfterMs({status:429,headers:{'retry-after':'7'}}, 0)", 7000),
 ("retryAfterMs({status:500,headers:{'retry-after':'7'}}, 0)", None),
 ("retryAfterMs({status:503,headers:{'retry-after':'Wed, 21 Oct 2015 07:28:00 GMT'}}, Date.UTC(2015,9,21,7,27,30))", 30000),
 ("retryAfterMs({status:503,headers:{'retry-after':'Wed, 21 Oct 2015 07:28:00 GMT'}}, Date.UTC(2016,0,1))", 0),
 ("[retryAfterMs({status:429,headers:{}},0), retryAfterMs({status:429,headers:{'retry-after':'-5'}},0), retryAfterMs({status:429,headers:{'retry-after':'1.5'}},0), retryAfterMs({status:429,headers:{'retry-after':'soon'}},0)]", [1000, 1000, 1000, 1000]),
 ("[retryAfterMs({status:429,headers:{'retry-after':'3600'}},0), retryAfterMs({status:429,headers:{'retry-after':'0'}},0)]", [60000, 0])])

lab("080-integration-deployment-8", "protect an integration with a circuit breaker", "createCircuitBreaker(options)",
"""Implement createCircuitBreaker(options) to stop calling a failing downstream service. options is {threshold, resetMs, now} where now() returns milliseconds.
It returns {call(fn), state()}. state() is 'closed', 'open' or 'half-open'.
While closed, call returns fn()'s result; an exception is rethrown and counted, a success resets the count, and threshold consecutive failures open the circuit.
While open, call throws Error('circuit open') without calling fn. Once resetMs has passed since opening, state() reports 'half-open' and the next call is a trial:
success closes the circuit and resets the count; failure opens it again for another full resetMs. The trial's error is rethrown.""",
r"""
function createCircuitBreaker({ threshold, resetMs, now }) {
  let failures = 0, openedAt = null;
  const state = () => openedAt === null ? 'closed' : now() - openedAt >= resetMs ? 'half-open' : 'open';
  return {
    state,
    call(fn) {
      const before = state();
      if (before === 'open') throw new Error('circuit open');
      try {
        const result = fn();
        failures = 0;
        openedAt = null;
        return result;
      } catch (e) {
        failures++;
        if (before === 'half-open' || failures >= threshold) openedAt = now();
        throw e;
      }
    },
  };
}""",
[("(()=>{let t=0,n=0;const b=createCircuitBreaker({threshold:2,resetMs:100,now:()=>t});const run=f=>{try{return b.call(f)}catch(e){return e.message}};const bad=()=>{n++;throw new Error('down')};return [run(bad),run(bad),run(bad),b.state(),n]})()", ["down", "down", "circuit open", "open", 2]),
 ("(()=>{const b=createCircuitBreaker({threshold:2,resetMs:100,now:()=>0});const bad=()=>{try{b.call(()=>{throw new Error('x')})}catch(e){}};bad();b.call(()=>1);bad();return b.state()})()", "closed"),
 ("(()=>{let t=0;const b=createCircuitBreaker({threshold:1,resetMs:100,now:()=>t});try{b.call(()=>{throw new Error('x')})}catch(e){}t=99;const a=b.state();t=100;const c=b.state();const r=b.call(()=>'ok');return [a,c,r,b.state()]})()", ["open", "half-open", "ok", "closed"]),
 ("(()=>{let t=0;const b=createCircuitBreaker({threshold:3,resetMs:100,now:()=>t});const bad=()=>{try{b.call(()=>{throw new Error('x')});return 'ran'}catch(e){return e.message}};bad();bad();bad();t=150;const r=bad();t=249;const s=b.state();t=250;return [r,s,b.state()]})()", ["x", "open", "half-open"]),
 ("createCircuitBreaker({threshold:1,resetMs:1,now:()=>0}).call(()=>42)", 42)])

lab("090-integration-deployment-9", "judge a canary release from metrics", "canaryVerdict(baseline, canary, limits)",
"""Implement canaryVerdict(baseline, canary, limits) to decide what a deploy pipeline does with a canary.
baseline and canary are {requests, errors, p95Ms}. limits is {minRequests, maxErrorRateDelta, maxLatencyRatio}.
Return {action, reasons}. If canary.requests is below minRequests (or is 0) return action 'wait' with reasons [].
Otherwise add 'error-rate' when canary errors/requests minus baseline errors/requests is greater than maxErrorRateDelta (a baseline with 0 requests has rate 0),
then add 'latency' when baseline.p95Ms is above 0 and canary.p95Ms / baseline.p95Ms is greater than maxLatencyRatio.
action is 'rollback' when there is at least one reason, else 'promote'.""",
r"""
function canaryVerdict(baseline, canary, limits) {
  if (!canary.requests || canary.requests < limits.minRequests) return { action: 'wait', reasons: [] };
  const rate = m => m.requests ? m.errors / m.requests : 0;
  const reasons = [];
  if (rate(canary) - rate(baseline) > limits.maxErrorRateDelta) reasons.push('error-rate');
  if (baseline.p95Ms > 0 && canary.p95Ms / baseline.p95Ms > limits.maxLatencyRatio) reasons.push('latency');
  return { action: reasons.length ? 'rollback' : 'promote', reasons };
}""",
[("canaryVerdict({requests:1000,errors:10,p95Ms:100},{requests:200,errors:10,p95Ms:110},{minRequests:100,maxErrorRateDelta:0.01,maxLatencyRatio:1.2})", {"action": "rollback", "reasons": ["error-rate"]}),
 ("canaryVerdict({requests:1000,errors:10,p95Ms:100},{requests:200,errors:2,p95Ms:120},{minRequests:100,maxErrorRateDelta:0.01,maxLatencyRatio:1.2})", {"action": "promote", "reasons": []}),
 ("canaryVerdict({requests:100,errors:0,p95Ms:50},{requests:99,errors:99,p95Ms:900},{minRequests:100,maxErrorRateDelta:0,maxLatencyRatio:1})", {"action": "wait", "reasons": []}),
 ("canaryVerdict({requests:0,errors:0,p95Ms:0},{requests:10,errors:5,p95Ms:900},{minRequests:0,maxErrorRateDelta:0.1,maxLatencyRatio:1})", {"action": "rollback", "reasons": ["error-rate"]}),
 ("canaryVerdict({requests:100,errors:0,p95Ms:100},{requests:100,errors:5,p95Ms:300},{minRequests:1,maxErrorRateDelta:0.01,maxLatencyRatio:2}).reasons", ["error-rate", "latency"]),
 ("canaryVerdict({requests:5,errors:0,p95Ms:1},{requests:0,errors:0,p95Ms:1},{minRequests:0,maxErrorRateDelta:0,maxLatencyRatio:1}).action", "wait")])

lab("100-integration-deployment-10", "order service startup by dependencies", "startupOrder(services)",
"""Implement startupOrder(services) to start an application's components after the things they depend on.
services is an object mapping a service name to an array of names it depends on. Return an array of all names where each appears after its dependencies.
When several services are ready at the same time, the alphabetically smallest is started first.
Throw Error('unknown dependency: <name>') when a dependency is not a key of services (check this first, scanning services in alphabetical order and their dependencies in listed order),
and Error('dependency cycle') when no valid order exists. Duplicate dependencies count once.""",
r"""
function startupOrder(services) {
  const names = Object.keys(services).sort();
  for (const n of names) for (const d of services[n]) {
    if (!Object.prototype.hasOwnProperty.call(services, d)) throw new Error('unknown dependency: ' + d);
  }
  const done = new Set();
  while (done.size < names.length) {
    const next = names.find(n => !done.has(n) && services[n].every(d => done.has(d)));
    if (next === undefined) throw new Error('dependency cycle');
    done.add(next);
  }
  return [...done];
}""",
[("startupOrder({api:['db','cache'], db:[], cache:[], web:['api']})", ["cache", "db", "api", "web"]),
 ("startupOrder({z:[], a:['z'], m:[]})", ["m", "z", "a"]),
 ("startupOrder({b:['a','a'], a:[]})", ["a", "b"]),
 ("startupOrder({})", []),
 (E("return startupOrder({a:['b'], b:['a'], c:['nope']})"), "error:unknown dependency: nope"),
 (E("return startupOrder({a:['b'], b:['a']})"), "error:dependency cycle"),
 (E("return startupOrder({a:['a']})"), "error:dependency cycle")])

# ---------------------------------------------------------------- Fix / backup-database
lab("019-backup-database-2", "build a parameterized WHERE clause", "buildWhere(filters, allowed)",
"""Implement buildWhere(filters, allowed) to replace string-concatenated SQL with PostgreSQL placeholders.
filters is an object; allowed is the array of column names that may be queried. Process filter keys in their order; a key not in allowed throws Error('unknown column: <key>').
undefined values are skipped. null gives 'col IS NULL'. An array gives 'col IN ($1, $2)' with one value per element; an empty array gives 'FALSE'. Other values give 'col = $n'.
Placeholders are numbered from $1 across the whole clause. Return {text, values}: text is 'WHERE ' plus the conditions joined by ' AND ', or '' when there are none.""",
r"""
function buildWhere(filters, allowed) {
  const parts = [], values = [];
  const add = v => '$' + values.push(v);
  for (const [key, v] of Object.entries(filters)) {
    if (!allowed.includes(key)) throw new Error('unknown column: ' + key);
    if (v === undefined) continue;
    if (v === null) parts.push(key + ' IS NULL');
    else if (Array.isArray(v)) parts.push(v.length ? key + ' IN (' + v.map(add).join(', ') + ')' : 'FALSE');
    else parts.push(key + ' = ' + add(v));
  }
  return { text: parts.length ? 'WHERE ' + parts.join(' AND ') : '', values };
}""",
[("buildWhere({status:'open', owner:[3,4], deleted_at:null}, ['status','owner','deleted_at'])", {"text": "WHERE status = $1 AND owner IN ($2, $3) AND deleted_at IS NULL", "values": ["open", 3, 4]}),
 ("buildWhere({}, ['a'])", {"text": "", "values": []}),
 ("buildWhere({a:[], b:0, c:undefined}, ['a','b','c'])", {"text": "WHERE FALSE AND b = $1", "values": [0]}),
 ("buildWhere({name:\"x' OR 1=1 --\"}, ['name'])", {"text": "WHERE name = $1", "values": ["x' OR 1=1 --"]}),
 (E("return buildWhere({'1=1; DROP TABLE t':1}, ['a'])"), "error:unknown column: 1=1; DROP TABLE t")])

lab("029-backup-database-3", "generate an upsert statement", "buildUpsert(table, row, conflictKeys)",
"""Implement buildUpsert(table, row, conflictKeys) to make a PostgreSQL restore script safe to run twice.
Return {text, values}. Columns are the keys of row in order. text is:
INSERT INTO table (c1, c2) VALUES ($1, $2) ON CONFLICT (k1, k2) DO UPDATE SET c2 = EXCLUDED.c2
where SET lists every non-conflict column, separated by ', '. When every column is a conflict key end with 'DO NOTHING' instead.
table and all column names must match [a-z_][a-z0-9_]*, else throw Error('invalid identifier: <name>') (table first, then columns in order).
Throw Error('missing conflict key: <key>') when a conflict key is not a column of row, and Error('no conflict keys') when conflictKeys is empty.""",
r"""
function buildUpsert(table, row, conflictKeys) {
  const cols = Object.keys(row);
  for (const name of [table, ...cols]) if (!/^[a-z_][a-z0-9_]*$/.test(name)) throw new Error('invalid identifier: ' + name);
  if (!conflictKeys.length) throw new Error('no conflict keys');
  for (const k of conflictKeys) if (!cols.includes(k)) throw new Error('missing conflict key: ' + k);
  const sets = cols.filter(c => !conflictKeys.includes(c)).map(c => c + ' = EXCLUDED.' + c);
  const text = 'INSERT INTO ' + table + ' (' + cols.join(', ') + ') VALUES (' + cols.map((c, i) => '$' + (i + 1)).join(', ') +
    ') ON CONFLICT (' + conflictKeys.join(', ') + ') DO ' + (sets.length ? 'UPDATE SET ' + sets.join(', ') : 'NOTHING');
  return { text, values: cols.map(c => row[c]) };
}""",
[("buildUpsert('users', {id:1, email:'a@b.c', name:'A'}, ['id'])", {"text": "INSERT INTO users (id, email, name) VALUES ($1, $2, $3) ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email, name = EXCLUDED.name", "values": [1, "a@b.c", "A"]}),
 ("buildUpsert('tags', {post_id:2, tag:'x'}, ['post_id','tag']).text", "INSERT INTO tags (post_id, tag) VALUES ($1, $2) ON CONFLICT (post_id, tag) DO NOTHING"),
 (E("return buildUpsert('users;--', {id:1}, ['id'])"), "error:invalid identifier: users;--"),
 (E("return buildUpsert('t', {'a b':1}, ['a b'])"), "error:invalid identifier: a b"),
 (E("return buildUpsert('t', {a:1}, ['id'])"), "error:missing conflict key: id"),
 (E("return buildUpsert('t', {a:1}, [])"), "error:no conflict keys")])

lab("039-backup-database-4", "roll back a failed transaction", "withTransaction(client, work)",
"""Implement withTransaction(client, work) so that a failed data migration never leaves partial writes.
client has query(sql) and release(). Run query('BEGIN'), then work(client), then query('COMMIT'), and return what work returned.
If BEGIN succeeded and work or COMMIT throws, run query('ROLLBACK') and rethrow the original error, even when ROLLBACK itself throws.
client.release() must be called exactly once in every path, including when BEGIN fails (in which case work, COMMIT and ROLLBACK are not run).
Everything is synchronous.""",
r"""
function withTransaction(client, work) {
  try {
    client.query('BEGIN');
    try {
      const result = work(client);
      client.query('COMMIT');
      return result;
    } catch (e) {
      try { client.query('ROLLBACK'); } catch (ignored) { /* keep the original error */ }
      throw e;
    }
  } finally {
    client.release();
  }
}""",
[("(()=>{const log=[];const c={query:s=>log.push(s),release:()=>log.push('release')};const r=withTransaction(c,cl=>{cl.query('UPDATE');return 5});return [r,log]})()", [5, ["BEGIN", "UPDATE", "COMMIT", "release"]]),
 ("(()=>{const log=[];const c={query:s=>log.push(s),release:()=>log.push('release')};try{withTransaction(c,()=>{throw new Error('dup')})}catch(e){log.push(e.message)}return log})()", ["BEGIN", "ROLLBACK", "release", "dup"]),
 ("(()=>{const log=[];const c={query:s=>{log.push(s);if(s==='COMMIT')throw new Error('serialize')},release:()=>log.push('release')};try{withTransaction(c,()=>1)}catch(e){log.push(e.message)}return log})()", ["BEGIN", "COMMIT", "ROLLBACK", "release", "serialize"]),
 ("(()=>{const log=[];const c={query:s=>{log.push(s);if(s==='ROLLBACK')throw new Error('gone')},release:()=>log.push('release')};try{withTransaction(c,()=>{throw new Error('first')})}catch(e){log.push(e.message)}return log})()", ["BEGIN", "ROLLBACK", "release", "first"]),
 ("(()=>{const log=[];const c={query:s=>{log.push(s);throw new Error('no conn')},release:()=>log.push('release')};try{withTransaction(c,()=>log.push('work'))}catch(e){log.push(e.message)}return log})()", ["BEGIN", "release", "no conn"])])

lab("049-backup-database-5", "apply a backup retention policy", "backupsToDelete(names, keepDaily, keepMonthly)",
"""Implement backupsToDelete(names, keepDaily, keepMonthly) to prune old database dumps safely.
Dump files are named '<db>_YYYY-MM-DD.sql.gz'; db may contain underscores. Names that do not match this pattern are never deleted.
For each db separately keep: the keepDaily newest dumps, and also the newest dump of each of the keepMonthly newest months that have any dump (the two sets may overlap).
Return the names to delete, sorted alphabetically. The input order does not matter.""",
r"""
function backupsToDelete(names, keepDaily, keepMonthly) {
  const groups = new Map();
  for (const name of names) {
    const m = /^(.+)_(\d{4}-\d\d)-(\d\d)\.sql\.gz$/.exec(name);
    if (!m) continue;
    if (!groups.has(m[1])) groups.set(m[1], []);
    groups.get(m[1]).push({ name, month: m[2], date: m[2] + '-' + m[3] });
  }
  const out = [];
  for (const list of groups.values()) {
    list.sort((a, b) => b.date.localeCompare(a.date));
    const keep = new Set(list.slice(0, keepDaily).map(x => x.name));
    const months = new Set();
    for (const x of list) {
      if (months.size >= keepMonthly) break;
      if (!months.has(x.month)) { months.add(x.month); keep.add(x.name); }
    }
    for (const x of list) if (!keep.has(x.name)) out.push(x.name);
  }
  return out.sort();
}""",
[("backupsToDelete(['app_2025-03-03.sql.gz','app_2025-03-02.sql.gz','app_2025-03-01.sql.gz','app_2025-02-28.sql.gz','app_2025-01-15.sql.gz','notes.txt'], 1, 2)", ["app_2025-01-15.sql.gz", "app_2025-03-01.sql.gz", "app_2025-03-02.sql.gz"]),
 ("backupsToDelete(['a_2025-01-01.sql.gz','a_2025-01-02.sql.gz','b_c_2024-01-01.sql.gz'], 1, 0)", ["a_2025-01-01.sql.gz"]),
 ("backupsToDelete(['x_2024-12-31.sql.gz','x_2025-01-01.sql.gz','x_2025-01-02.sql.gz'], 0, 2)", ["x_2025-01-01.sql.gz"]),
 ("backupsToDelete(['a_2025-01-01.sql.gz','a_2025-02-01.sql.gz'], 5, 0)", []),
 ("backupsToDelete(['old.sql.gz','a_2020-1-1.sql.gz','a_2020-01-01.sql'], 0, 0)", []),
 ("backupsToDelete(['a_2025-01-01.sql.gz','a_2025-02-01.sql.gz'], 0, 0).length", 2)])

lab("059-backup-database-6", "plan a point-in-time restore", "planRestore(backups, targetTime)",
"""Implement planRestore(backups, targetTime) to pick the files needed to restore a database to a moment in time.
backups is an unordered array of {id, type, time, base}: type is 'full' or 'incremental', time is a number, and base (incrementals only) is the id of the backup it builds on.
Choose the newest backup with time <= targetTime whose chain is complete: following base links must reach a full backup through existing backups that are each older than the one built on them.
Return the ids from the full backup to the chosen one, in restore order. If an incremental has a broken chain, fall back to the next newest candidate. Return [] when none is usable.""",
r"""
function planRestore(backups, targetTime) {
  const byId = new Map(backups.map(b => [b.id, b]));
  const chain = b => {
    const ids = [];
    let cur = b;
    while (cur) {
      ids.unshift(cur.id);
      if (cur.type === 'full') return ids;
      const parent = byId.get(cur.base);
      if (!parent || parent.time >= cur.time) return null;
      cur = parent;
    }
    return null;
  };
  for (const b of backups.filter(x => x.time <= targetTime).sort((a, c) => c.time - a.time)) {
    const ids = chain(b);
    if (ids) return ids;
  }
  return [];
}""",
[("planRestore([{id:'f1',type:'full',time:10},{id:'i1',type:'incremental',time:20,base:'f1'},{id:'i2',type:'incremental',time:30,base:'i1'}], 25)", ["f1", "i1"]),
 ("planRestore([{id:'i2',type:'incremental',time:30,base:'i1'},{id:'f1',type:'full',time:10},{id:'i1',type:'incremental',time:20,base:'f1'}], 99)", ["f1", "i1", "i2"]),
 ("planRestore([{id:'f1',type:'full',time:10},{id:'i9',type:'incremental',time:40,base:'lost'},{id:'i1',type:'incremental',time:20,base:'f1'}], 50)", ["f1", "i1"]),
 ("planRestore([{id:'f1',type:'full',time:10}], 9)", []),
 ("planRestore([{id:'a',type:'incremental',time:5,base:'b'},{id:'b',type:'incremental',time:6,base:'a'}], 10)", []),
 ("planRestore([{id:'f1',type:'full',time:10},{id:'f2',type:'full',time:30},{id:'i1',type:'incremental',time:40,base:'f1'}], 35)", ["f2"])])

lab("069-backup-database-7", "split bulk inserts under the parameter limit", "batchInserts(table, columns, rows, maxParams)",
"""Implement batchInserts(table, columns, rows, maxParams) to restore many rows without exceeding the database parameter limit.
rows is an array of objects. Each statement may use at most maxParams parameters, so it holds floor(maxParams / columns.length) rows; if that is 0 throw Error('too many columns').
Return an array of {text, values}: text is 'INSERT INTO table (a, b) VALUES ($1, $2), ($3, $4)' with numbering restarting at $1 in every statement,
and values holds the row values in column order. A property a row does not have becomes null. No rows gives [].
table and columns are trusted identifiers.""",
r"""
function batchInserts(table, columns, rows, maxParams) {
  const per = Math.floor(maxParams / columns.length);
  if (per === 0) throw new Error('too many columns');
  const out = [];
  for (let i = 0; i < rows.length; i += per) {
    const values = [];
    const tuples = rows.slice(i, i + per).map(row => '(' + columns.map(c => '$' + values.push(row[c] ?? null)).join(', ') + ')');
    out.push({ text: 'INSERT INTO ' + table + ' (' + columns.join(', ') + ') VALUES ' + tuples.join(', '), values });
  }
  return out;
}""",
[("batchInserts('t', ['a','b'], [{a:1,b:2},{a:3,b:4},{a:5,b:6}], 4)", [{"text": "INSERT INTO t (a, b) VALUES ($1, $2), ($3, $4)", "values": [1, 2, 3, 4]}, {"text": "INSERT INTO t (a, b) VALUES ($1, $2)", "values": [5, 6]}]),
 ("batchInserts('t', ['a'], [], 10)", []),
 ("batchInserts('t', ['a','b'], [{b:0}], 100)", [{"text": "INSERT INTO t (a, b) VALUES ($1, $2)", "values": [None, 0]}]),
 ("batchInserts('t', ['a','b','c'], [{a:1},{a:2}], 5).length", 2),
 (E("return batchInserts('t', ['a','b','c'], [{a:1}], 2)"), "error:too many columns"),
 ("batchInserts('t', ['a','b'], [{a:false,b:''}], 2)[0].values", [False, ""])])

# SIMULATED-CREDENTIAL: the URL in this statement is the shape to mask, not a login.
lab("079-backup-database-8", "mask passwords in connection strings", "maskConnectionString(text)",
"""Implement maskConnectionString(text) to keep database passwords out of backup job logs.
text is a log line that may contain connection strings of the forms scheme://user:password@host... (any scheme) and key/value forms such as 'password=secret'.
In URLs replace only the password with '***' (the password is everything between the first ':' after '://' and the last '@' before the next whitespace or '/').
URLs without a password stay unchanged.
For key/value forms, replace the value of password= or pwd= (any letter case) with '***'; the value runs to the next whitespace, ';' or '&'.
All occurrences in the line must be masked, and everything else must stay unchanged.""",
r"""
function maskConnectionString(text) {
  return text
    .replace(/(\b[A-Za-z][A-Za-z0-9+.-]*:\/\/[^\s\/:@]*:)[^\s\/]*@/g, '$1***@')
    .replace(/\b((?:password|pwd)=)[^\s;&]+/gi, '$1***');
}""",
[("maskConnectionString('dumping postgres://admin:s3cret@db:5432/app now')", "dumping postgres://admin:***@db:5432/app now"),
 ("maskConnectionString('redis://:hunter2@cache mongodb://u:p@ss@m/db')", "redis://:***@cache mongodb://u:***@m/db"),
 ("maskConnectionString('mysql://root@localhost:3306/x')", "mysql://root@localhost:3306/x"),
 ("maskConnectionString('Server=db;PWD=abc123;Database=a')", "Server=db;PWD=***;Database=a"),
 ("maskConnectionString('?user=a&password=x%21y&ssl=1')", "?user=a&password=***&ssl=1"),
 ("maskConnectionString('http://host:8080/path@v1')", "http://host:8080/path@v1")])

lab("089-backup-database-9", "work out which migrations to run", "pendingMigrations(files, applied)",
"""Implement pendingMigrations(files, applied) to choose the database migrations to run after restoring a backup.
files is an array of {name, checksum} where name looks like '<number>_<description>.sql'; other names are ignored. applied is an array of {name, checksum} already recorded in the database.
Order migrations by their number compared numerically ('10_x.sql' comes after '9_x.sql').
Check in this order: two files with the same number throw Error('duplicate version: <n>'); an applied migration with no file throws Error('missing migration: <name>');
an applied one whose checksum differs from the file throws Error('checksum mismatch: <name>'); a file not applied whose number is lower than the highest applied number throws Error('out of order: <name>').
For the last three, report the lowest numbered offender. Return the names still to run, in order.""",
r"""
function pendingMigrations(files, applied) {
  const num = n => Number(n.split('_')[0]);
  const list = files.filter(f => /^\d+_.+\.sql$/.test(f.name)).sort((a, b) => num(a.name) - num(b.name));
  list.forEach((f, i) => { if (i && num(f.name) === num(list[i - 1].name)) throw new Error('duplicate version: ' + num(f.name)); });
  const byName = new Map(list.map(f => [f.name, f]));
  const done = [...applied].sort((a, b) => num(a.name) - num(b.name));
  for (const a of done) if (!byName.has(a.name)) throw new Error('missing migration: ' + a.name);
  for (const a of done) if (byName.get(a.name).checksum !== a.checksum) throw new Error('checksum mismatch: ' + a.name);
  const top = done.length ? num(done[done.length - 1].name) : -Infinity;
  const names = new Set(done.map(a => a.name));
  const pending = list.filter(f => !names.has(f.name));
  for (const f of pending) if (num(f.name) < top) throw new Error('out of order: ' + f.name);
  return pending.map(f => f.name);
}""",
[("pendingMigrations([{name:'10_idx.sql',checksum:'c'},{name:'9_col.sql',checksum:'b'},{name:'1_init.sql',checksum:'a'},{name:'README.md',checksum:'z'}], [{name:'1_init.sql',checksum:'a'}])", ["9_col.sql", "10_idx.sql"]),
 ("pendingMigrations([{name:'1_a.sql',checksum:'a'}], [{name:'1_a.sql',checksum:'a'}])", []),
 (E("return pendingMigrations([{name:'2_a.sql',checksum:'a'},{name:'02_b.sql',checksum:'b'}], [])"), "error:duplicate version: 2"),
 (E("return pendingMigrations([], [{name:'3_x.sql',checksum:'a'},{name:'2_y.sql',checksum:'a'}])"), "error:missing migration: 2_y.sql"),
 (E("return pendingMigrations([{name:'1_a.sql',checksum:'new'}], [{name:'1_a.sql',checksum:'old'}])"), "error:checksum mismatch: 1_a.sql"),
 (E("return pendingMigrations([{name:'1_a.sql',checksum:'a'},{name:'2_b.sql',checksum:'b'}], [{name:'2_b.sql',checksum:'b'}])"), "error:out of order: 1_a.sql")])

lab("099-backup-database-10", "verify a backup against its manifest", "verifyManifest(manifest, files)",
"""Implement verifyManifest(manifest, files) to prove that an uploaded backup is complete before the old one is deleted.
manifest is an array of {path, size, sha256}; files is an array of the same shape describing what is actually in storage.
Return {ok, missing, corrupted, unexpected}, each list holding paths sorted alphabetically. missing: in the manifest but not in storage.
corrupted: present but size differs or sha256 differs (compare hashes case-insensitively). unexpected: in storage but not in the manifest.
ok is true only when all three lists are empty and the manifest is not empty.""",
r"""
function verifyManifest(manifest, files) {
  const stored = new Map(files.map(f => [f.path, f]));
  const listed = new Set(manifest.map(m => m.path));
  const missing = [], corrupted = [];
  for (const m of manifest) {
    const f = stored.get(m.path);
    if (!f) missing.push(m.path);
    else if (f.size !== m.size || f.sha256.toLowerCase() !== m.sha256.toLowerCase()) corrupted.push(m.path);
  }
  const unexpected = files.filter(f => !listed.has(f.path)).map(f => f.path);
  missing.sort(); corrupted.sort(); unexpected.sort();
  return { ok: manifest.length > 0 && !missing.length && !corrupted.length && !unexpected.length, missing, corrupted, unexpected };
}""",
[("verifyManifest([{path:'b',size:2,sha256:'bb'},{path:'a',size:1,sha256:'aa'},{path:'c',size:3,sha256:'cc'}], [{path:'a',size:1,sha256:'AA'},{path:'c',size:4,sha256:'cc'},{path:'tmp',size:0,sha256:'e'}])", {"ok": False, "missing": ["b"], "corrupted": ["c"], "unexpected": ["tmp"]}),
 ("verifyManifest([{path:'a',size:1,sha256:'ab'}], [{path:'a',size:1,sha256:'AB'}])", {"ok": True, "missing": [], "corrupted": [], "unexpected": []}),
 ("verifyManifest([], []).ok", False),
 ("verifyManifest([{path:'a',size:1,sha256:'ab'}], [{path:'a',size:1,sha256:'ac'}]).corrupted", ["a"]),
 ("verifyManifest([{path:'z',size:1,sha256:'1'},{path:'m',size:1,sha256:'1'}], []).missing", ["m", "z"]),
 ("verifyManifest([{path:'a',size:1,sha256:'1'}], [{path:'a',size:1,sha256:'1'},{path:'b',size:1,sha256:'1'}]).ok", False)])

# ---------------------------------------------------------------- Harden / security-workers
lab("016-security-workers-2", "queue jobs by priority", "createJobQueue(maxSize)",
"""Implement createJobQueue(maxSize) to feed workers by priority while refusing to grow without bound.
It returns {push(job), pop(), size()}. A job is {id, priority} where priority is a number and higher runs first.
push returns false without adding when the queue already holds maxSize jobs or already holds a job with the same id; otherwise it adds the job and returns true.
pop removes and returns the job with the highest priority, the earliest pushed among equals, or null when empty. After a job is popped its id may be pushed again.""",
r"""
function createJobQueue(maxSize) {
  const jobs = [];
  return {
    size: () => jobs.length,
    push(job) {
      if (jobs.length >= maxSize || jobs.some(j => j.id === job.id)) return false;
      jobs.push(job);
      return true;
    },
    pop() {
      if (!jobs.length) return null;
      let best = 0;
      for (let i = 1; i < jobs.length; i++) if (jobs[i].priority > jobs[best].priority) best = i;
      return jobs.splice(best, 1)[0];
    },
  };
}""",
[("(()=>{const q=createJobQueue(10);q.push({id:'a',priority:1});q.push({id:'b',priority:5});q.push({id:'c',priority:5});return [q.pop().id,q.pop().id,q.pop().id,q.pop()]})()", ["b", "c", "a", None]),
 ("(()=>{const q=createJobQueue(2);return [q.push({id:1,priority:0}),q.push({id:2,priority:0}),q.push({id:3,priority:9}),q.size()]})()", [True, True, False, 2]),
 ("(()=>{const q=createJobQueue(5);q.push({id:'x',priority:1});const r=q.push({id:'x',priority:2});q.pop();return [r,q.push({id:'x',priority:2}),q.size()]})()", [False, True, 1]),
 ("(()=>{const q=createJobQueue(0);return [q.push({id:1,priority:1}),q.pop()]})()", [False, None]),
 ("(()=>{const q=createJobQueue(3);q.push({id:1,priority:-5});q.push({id:2,priority:-1});return q.pop()})()", {"id": 2, "priority": -1})])

lab("026-security-workers-3", "decide between retry and dead letter", "nextJobAction(job, error, options)",
"""Implement nextJobAction(job, error, options) to stop a poison message from being retried for ever.
job is {id, attempts} where attempts counts the runs made so far including the one that just failed. error is {name, message}. options is {maxAttempts, baseMs, maxMs, fatal}, where fatal lists error names that can never succeed.
Return {action: 'dead-letter', reason: 'fatal'} when error.name is in fatal; else {action: 'dead-letter', reason: 'exhausted'} when attempts >= maxAttempts;
else {action: 'retry', delayMs} where delayMs is baseMs doubled for every attempt after the first, capped at maxMs.""",
r"""
function nextJobAction(job, error, options) {
  if (options.fatal.includes(error.name)) return { action: 'dead-letter', reason: 'fatal' };
  if (job.attempts >= options.maxAttempts) return { action: 'dead-letter', reason: 'exhausted' };
  return { action: 'retry', delayMs: Math.min(options.maxMs, options.baseMs * 2 ** (job.attempts - 1)) };
}""",
[("nextJobAction({id:1,attempts:3}, {name:'Error'}, {maxAttempts:5,baseMs:100,maxMs:10000,fatal:[]})", {"action": "retry", "delayMs": 400}),
 ("nextJobAction({id:1,attempts:1}, {name:'Error'}, {maxAttempts:5,baseMs:100,maxMs:10000,fatal:[]}).delayMs", 100),
 ("nextJobAction({id:1,attempts:9}, {name:'Error'}, {maxAttempts:20,baseMs:100,maxMs:5000,fatal:[]}).delayMs", 5000),
 ("nextJobAction({id:1,attempts:5}, {name:'Error'}, {maxAttempts:5,baseMs:1,maxMs:9,fatal:[]})", {"action": "dead-letter", "reason": "exhausted"}),
 ("nextJobAction({id:1,attempts:1}, {name:'ValidationError'}, {maxAttempts:5,baseMs:1,maxMs:9,fatal:['ValidationError']})", {"action": "dead-letter", "reason": "fatal"}),
 ("nextJobAction({id:1,attempts:5}, {name:'X'}, {maxAttempts:5,baseMs:1,maxMs:9,fatal:['X']}).reason", "fatal")])

lab("036-security-workers-4", "lease jobs with a visibility timeout", "createLeaseQueue(jobs, leaseMs)",
"""Implement createLeaseQueue(jobs, leaseMs) so that a job held by a crashed worker is handed out again, and a late worker cannot acknowledge it.
jobs is an array of job ids. It returns {claim(worker, now), ack(jobId, token, now), remaining()}.
claim returns {jobId, token} for the first job (in the original order) that is not completed and has no unexpired lease, or null. A lease expires at claim time + leaseMs (at that instant it is expired).
token is a number that is new for every claim, starting at 1.
ack returns true and completes the job only if token belongs to the job's latest claim and that lease has not expired; otherwise false. remaining() counts jobs not completed. worker is informational only.""",
r"""
function createLeaseQueue(jobs, leaseMs) {
  const items = jobs.map(id => ({ id, done: false, token: 0, until: -Infinity }));
  let next = 0;
  return {
    remaining: () => items.filter(i => !i.done).length,
    claim(worker, now) {
      const item = items.find(i => !i.done && now >= i.until);
      if (!item) return null;
      item.token = ++next;
      item.until = now + leaseMs;
      return { jobId: item.id, token: item.token };
    },
    ack(jobId, token, now) {
      const item = items.find(i => i.id === jobId);
      if (!item || item.done || item.token !== token || now >= item.until) return false;
      item.done = true;
      return true;
    },
  };
}""",
[("(()=>{const q=createLeaseQueue(['a','b'],100);return [q.claim('w1',0),q.claim('w2',10),q.claim('w3',20)]})()", [{"jobId": "a", "token": 1}, {"jobId": "b", "token": 2}, None]),
 ("(()=>{const q=createLeaseQueue(['a'],100);const x=q.claim('w1',0);const y=q.claim('w2',100);return [y,q.ack('a',x.token,101),q.ack('a',y.token,101),q.remaining()]})()", [{"jobId": "a", "token": 2}, False, True, 0]),
 ("(()=>{const q=createLeaseQueue(['a'],100);const x=q.claim('w',0);return [q.ack('a',x.token,100),q.ack('a',x.token,99),q.ack('a',x.token,99)]})()", [False, True, False]),
 ("(()=>{const q=createLeaseQueue(['a'],50);return [q.ack('a',0,0),q.ack('zz',1,0),q.remaining()]})()", [False, False, 1]),
 ("(()=>{const q=createLeaseQueue(['a','b'],10);const x=q.claim('w',0);q.ack('a',x.token,1);return [q.claim('w',2).jobId,q.claim('w',3),q.claim('w',12).jobId]})()", ["b", None, "b"])])

lab("046-security-workers-5", "run a job only once per idempotency key", "createIdempotentRunner(ttlMs, now)",
"""Implement createIdempotentRunner(ttlMs, now) so that a redelivered message does not charge a customer twice.
It returns run(key, payload, fn). The first call for a key runs fn(payload), stores the result and returns {replayed: false, result}.
A later call with the same key less than ttlMs after it was stored returns {replayed: true, result} without calling fn; at ttlMs or later the entry is expired and fn runs again.
Reusing a live key with a different payload (compare JSON.stringify of the payloads) throws Error('idempotency key reuse').
When fn throws, nothing is stored and the error propagates, so the job can be retried. now() returns milliseconds.""",
r"""
function createIdempotentRunner(ttlMs, now) {
  const store = new Map();
  return (key, payload, fn) => {
    const print = JSON.stringify(payload);
    const hit = store.get(key);
    if (hit && now() - hit.at < ttlMs) {
      if (hit.print !== print) throw new Error('idempotency key reuse');
      return { replayed: true, result: hit.result };
    }
    const result = fn(payload);
    store.set(key, { at: now(), print, result });
    return { replayed: false, result };
  };
}""",
[("(()=>{let n=0;const run=createIdempotentRunner(1000,()=>0);const f=p=>p.amt+(n++);return [run('k',{amt:5},f),run('k',{amt:5},f),n]})()", [{"replayed": False, "result": 5}, {"replayed": True, "result": 5}, 1]),
 (E("const run=createIdempotentRunner(10,()=>0);run('k',1,x=>x);return run('k',2,x=>x)"), "error:idempotency key reuse"),
 ("(()=>{let t=0,n=0;const run=createIdempotentRunner(100,()=>t);const f=()=>++n;run('k',1,f);t=99;const a=run('k',1,f);t=100;const b=run('k',2,f);return [a.result,b.replayed,b.result]})()", [1, False, 2]),
 ("(()=>{const run=createIdempotentRunner(100,()=>0);let m;try{run('k',1,()=>{throw new Error('gw')})}catch(e){m=e.message}return [m,run('k',1,()=>'ok')]})()", ["gw", {"replayed": False, "result": "ok"}]),
 ("(()=>{const run=createIdempotentRunner(100,()=>0);run('a',1,()=>'A');return run('b',1,()=>'B').result})()", "B")])

lab("056-security-workers-6", "validate messages sent between workers", "handleMessage(raw, handlers)",
"""Implement handleMessage(raw, handlers) to dispatch messages from an untrusted queue to registered worker handlers.
raw is a string. Return {ok: false, error} with these errors, checked in order: 'too large' when raw.length > 1024; 'bad json' when it does not parse;
'bad shape' unless it is a plain object with a string type and an integer version equal to 1; 'unknown type' unless type is an own property of handlers whose value is a function.
Otherwise call handlers[type](data) with the message's data property (null when absent) and return {ok: true, result}.
If the handler throws, return {ok: false, error: 'handler failed'} and do not leak its message.""",
r"""
function handleMessage(raw, handlers) {
  const fail = error => ({ ok: false, error });
  if (raw.length > 1024) return fail('too large');
  let m;
  try { m = JSON.parse(raw); } catch (e) { return fail('bad json'); }
  if (!m || typeof m !== 'object' || Array.isArray(m) || typeof m.type !== 'string' || m.version !== 1) return fail('bad shape');
  if (!Object.prototype.hasOwnProperty.call(handlers, m.type) || typeof handlers[m.type] !== 'function') return fail('unknown type');
  try { return { ok: true, result: handlers[m.type](m.data === undefined ? null : m.data) }; } catch (e) { return fail('handler failed'); }
}""",
[("handleMessage('{\"type\":\"sum\",\"version\":1,\"data\":[2,3]}', {sum:d=>d[0]+d[1]})", {"ok": True, "result": 5}),
 ("handleMessage('{\"type\":\"ping\",\"version\":1}', {ping:d=>d})", {"ok": True, "result": None}),
 ("['{', 'null', '[]', '{\"type\":1,\"version\":1}', '{\"type\":\"a\",\"version\":\"1\"}'].map(r=>handleMessage(r,{a:()=>1}).error)", ["bad json", "bad shape", "bad shape", "bad shape", "bad shape"]),
 ("['constructor','toString','__proto__','x'].map(t=>handleMessage(JSON.stringify({type:t,version:1}),{x:5}).error)", ["unknown type", "unknown type", "unknown type", "unknown type"]),
 ("handleMessage('x'.repeat(1025), {}).error", "too large"),
 ("handleMessage('{\"type\":\"a\",\"version\":1}', {a:()=>{throw new Error('secret dsn')}})", {"ok": False, "error": "handler failed"})])

lab("066-security-workers-7", "pick a worker with rendezvous hashing", "pickWorker(key, workers)",
"""Implement pickWorker(key, workers) so that a key keeps its worker when other workers join or leave.
Use rendezvous hashing: for each worker compute the 32-bit FNV-1a hash of the string worker + ':' + key (over its character codes), and return the worker with the highest unsigned hash;
ties go to the alphabetically smaller worker. FNV-1a starts at 2166136261 and for each code does hash = Math.imul(hash XOR code, 16777619) >>> 0.
Return null when workers is empty. The order of workers must not affect the result.""",
r"""
function pickWorker(key, workers) {
  const hash = s => {
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619) >>> 0;
    return h;
  };
  let best = null, bestHash = -1;
  for (const w of [...workers].sort()) {
    const h = hash(w + ':' + key);
    if (h > bestHash) { best = w; bestHash = h; }
  }
  return best;
}""",
[])

lab("076-security-workers-8", "detect a worker crash loop", "createRestartPolicy(maxRestarts, windowMs)",
"""Implement createRestartPolicy(maxRestarts, windowMs) to decide whether a supervisor should respawn an exited worker.
It returns onExit(event) where event is {code, signal, at}. Return 'stop' for a clean exit (code 0) or a deliberate one (signal 'SIGTERM' or 'SIGINT'); these do not count as crashes.
Otherwise it is a crash: forget crashes that happened windowMs or more before at, and if fewer than maxRestarts restarts remain recorded inside the window record this one and return 'restart'.
Else return 'give-up'. Once 'give-up' has been returned, every later crash also returns 'give-up'.""",
r"""
function createRestartPolicy(maxRestarts, windowMs) {
  let restarts = [], dead = false;
  return ({ code, signal, at }) => {
    if (code === 0 || signal === 'SIGTERM' || signal === 'SIGINT') return 'stop';
    if (dead) return 'give-up';
    restarts = restarts.filter(t => at - t < windowMs);
    if (restarts.length < maxRestarts) { restarts.push(at); return 'restart'; }
    dead = true;
    return 'give-up';
  };
}""",
[("(()=>{const f=createRestartPolicy(2,1000);return [0,10,20].map(at=>f({code:1,signal:null,at}))})()", ["restart", "restart", "give-up"]),
 ("(()=>{const f=createRestartPolicy(1,1000);return [f({code:0,at:0}),f({code:null,signal:'SIGTERM',at:1}),f({code:null,signal:'SIGINT',at:2}),f({code:null,signal:'SIGKILL',at:3})]})()", ["stop", "stop", "stop", "restart"]),
 ("(()=>{const f=createRestartPolicy(1,1000);return [f({code:1,at:0}),f({code:1,at:1000}),f({code:1,at:2000})]})()", ["restart", "restart", "restart"]),
 ("(()=>{const f=createRestartPolicy(1,100);return [f({code:1,at:0}),f({code:1,at:50}),f({code:1,at:5000}),f({code:0,at:5001})]})()", ["restart", "give-up", "give-up", "stop"]),
 ("createRestartPolicy(0,100)({code:2,at:0})", "give-up")])

lab("086-security-workers-9", "simulate a concurrency-limited worker pool", "scheduleTasks(tasks, concurrency)",
"""Implement scheduleTasks(tasks, concurrency) to predict how a fixed pool of workers processes a backlog.
tasks is an array of {id, ms}. Workers are numbered from 0. Tasks start in array order, each on the worker that becomes free earliest (ties: lowest number), starting when that worker is free (the first ones at time 0).
Return {runs, totalMs}: runs is an array in task order of {id, worker, start, end}, and totalMs is the latest end (0 with no tasks).
concurrency must be a positive integer, otherwise throw Error('invalid concurrency').""",
r"""
function scheduleTasks(tasks, concurrency) {
  if (!Number.isInteger(concurrency) || concurrency < 1) throw new Error('invalid concurrency');
  const free = new Array(concurrency).fill(0);
  const runs = tasks.map(({ id, ms }) => {
    const worker = free.indexOf(Math.min(...free));
    const start = free[worker];
    free[worker] = start + ms;
    return { id, worker, start, end: start + ms };
  });
  return { runs, totalMs: Math.max(0, ...runs.map(r => r.end)) };
}""",
[("scheduleTasks([{id:'a',ms:30},{id:'b',ms:10},{id:'c',ms:5}], 2)", {"runs": [{"id": "a", "worker": 0, "start": 0, "end": 30}, {"id": "b", "worker": 1, "start": 0, "end": 10}, {"id": "c", "worker": 1, "start": 10, "end": 15}], "totalMs": 30}),
 ("scheduleTasks([{id:1,ms:4},{id:2,ms:4}], 1).totalMs", 8),
 ("scheduleTasks([{id:1,ms:5},{id:2,ms:5},{id:3,ms:1}], 2).runs[2]", {"id": 3, "worker": 0, "start": 5, "end": 6}),
 ("scheduleTasks([], 3)", {"runs": [], "totalMs": 0}),
 ("scheduleTasks([{id:1,ms:2}], 8).runs[0].worker", 0),
 (E("return scheduleTasks([], 0)"), "error:invalid concurrency"),
 (E("return scheduleTasks([], 1.5)"), "error:invalid concurrency")])

lab("096-security-workers-10", "give worker processes a minimal environment", "workerEnv(parentEnv, allow, extra)",
"""Implement workerEnv(parentEnv, allow, extra) to build the env for child_process.fork so that workers do not inherit every secret.
Copy from parentEnv only the variables selected by allow: an entry is an exact name, or a prefix when it ends with '*' (such as 'APP_*').
Never copy a name matching /SECRET|TOKEN|PASSWORD|PRIVATE/i through a prefix entry; such a variable is copied only when its exact name is listed.
Drop NODE_OPTIONS from parentEnv even if allowed. Then apply the optional extra object on top: its values are converted with String(), and a null or undefined value removes the variable.
Return a new object; do not modify the inputs.""",
r"""
function workerEnv(parentEnv, allow, extra) {
  const out = {};
  for (const [name, value] of Object.entries(parentEnv)) {
    if (name === 'NODE_OPTIONS') continue;
    const exact = allow.includes(name);
    const prefix = allow.some(a => a.endsWith('*') && name.startsWith(a.slice(0, -1)));
    if (exact || (prefix && !/SECRET|TOKEN|PASSWORD|PRIVATE/i.test(name))) out[name] = value;
  }
  for (const [name, value] of Object.entries(extra || {})) {
    if (value === null || value === undefined) delete out[name];
    else out[name] = String(value);
  }
  return out;
}""",
[("workerEnv({PATH:'/bin', APP_MODE:'x', APP_API_TOKEN:'t', AWS_KEY:'k'}, ['PATH','APP_*'])", {"PATH": "/bin", "APP_MODE": "x"}),
 ("workerEnv({DB_PASSWORD:'p', db_secret:'s'}, ['DB_PASSWORD','db_*'])", {"DB_PASSWORD": "p"}),
 ("workerEnv({NODE_OPTIONS:'--inspect', NODE_ENV:'production'}, ['NODE_*','NODE_OPTIONS'])", {"NODE_ENV": "production"}),
 ("workerEnv({A:'1',B:'2'}, ['A','B'], {A:null, C:3, B:undefined})", {"C": "3"}),
 ("(()=>{const p={A:'1'};const r=workerEnv(p,['*'],{A:'2'});return [p.A,r.A]})()", ["1", "2"]),
 ("workerEnv({A:'1'}, [])", {})])


# Expected values for rendezvous hashing are computed here so the table holds no hand-typed hashes.
def _fnv(text):
    h = 2166136261
    for ch in text:
        h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
    return h


def _pick(key, workers):
    return max(sorted(workers), key=lambda w: _fnv(w + ":" + key)) if workers else None


_W = ["w1", "w2", "w3", "w4"]
_KEYS = ["user:1", "user:2", "user:3", "order:77", "order:78", "session:abc"]
next(x for x in LABS if x["fn"] == "pickWorker")["cases"] = [
    ["pickWorker('user:1', ['w1','w2','w3','w4'])", J(_pick("user:1", _W))],
    ["%s.map(k=>pickWorker(k, ['w1','w2','w3','w4']))" % J(_KEYS), J([_pick(k, _W) for k in _KEYS])],
    ["%s.map(k=>pickWorker(k, ['w4','w2','w3','w1']))" % J(_KEYS), J([_pick(k, _W) for k in _KEYS])],
    ["%s.map(k=>pickWorker(k, ['w1','w3']))" % J(_KEYS), J([_pick(k, ["w1", "w3"]) for k in _KEYS])],
    ["pickWorker('anything', ['solo'])", J("solo")],
    ["pickWorker('k', [])", J(None)],
]


# ---------------------------------------------------------------- Repair labs: the starter runs but is wrong
def fix(slug, title, task, starter, ref, cases):
    """A lab whose starter is working-looking code with real defects."""
    fn = starter.strip().split("function ", 1)[1].split("(")[0]
    LABS.append({"slug": slug, "title": "Node: " + title, "fn": fn, "task": task.strip(),
                 "starter": starter.strip("\n"), "ref": ref.strip("\n"), "cases": [[c, J(v)] for c, v in cases]})


fix("node-cluster-workers", "size the worker pool for cluster mode",
r"""
Fix clusterWorkerCount(env, cpus, memoryMb) so cluster mode uses the machine without exhausting it.
env.WEB_CONCURRENCY, when it is a string of digits with a value of 1 or more, is used as is and nothing else is considered.
Otherwise (unset, empty, '0' or not a plain number) start from cpus, cap it at the number of 256 MB workers that fit in memoryMb
(round down), and never return less than 1.
""", r"""
function clusterWorkerCount(env, cpus, memoryMb) {
  return parseInt(env.WEB_CONCURRENCY) || 1;
}
""", r"""
function clusterWorkerCount(env, cpus, memoryMb) {
  const raw = env.WEB_CONCURRENCY;
  if (/^\d+$/.test(raw || '') && Number(raw) >= 1) return Number(raw);
  return Math.max(1, Math.min(cpus, Math.floor(memoryMb / 256)));
}
""", [
    ("clusterWorkerCount({}, 8, 8192)", 8),
    ("clusterWorkerCount({WEB_CONCURRENCY:'3'}, 8, 8192)", 3),
    ("clusterWorkerCount({WEB_CONCURRENCY:'12'}, 2, 512)", 12),
    ("clusterWorkerCount({}, 16, 1100)", 4),
    ("clusterWorkerCount({WEB_CONCURRENCY:'0'}, 4, 4096)", 4),
    ("clusterWorkerCount({WEB_CONCURRENCY:'2abc'}, 4, 4096)", 4),
    ("clusterWorkerCount({}, 4, 100)", 1),
])

fix("node-cors-blocked", "send CORS headers on actual requests from the SPA",
r"""
Fix corsHeaders(origin, allowed) so the browser accepts credentialed responses from your API.
origin is the request Origin header (may be undefined). allowed is an array of exact origins such as 'https://app.example.com'
or wildcard entries such as 'https://*.example.com', which match exactly one subdomain label with the same scheme.
For an allowed origin return {'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Credentials': 'true', 'Vary': 'Origin'}.
For anything else (including a missing origin) return {'Vary': 'Origin'}. A literal '*' must never be sent.
""", r"""
function corsHeaders(origin, allowed) {
  const ok = allowed.some((a) => origin && origin.includes(a.replace('https://*.', '')));
  return ok ? { 'Access-Control-Allow-Origin': '*' } : {};
}
""", r"""
function corsHeaders(origin, allowed) {
  const match = (rule) => {
    if (!rule.includes('*.')) return rule === origin;
    const [scheme, suffix] = rule.split('*.');
    if (!origin.startsWith(scheme) || !origin.endsWith('.' + suffix)) return false;
    return /^[a-z0-9-]+$/i.test(origin.slice(scheme.length, -(suffix.length + 1)));
  };
  if (!origin || !allowed.some(match)) return { Vary: 'Origin' };
  return { 'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Credentials': 'true', Vary: 'Origin' };
}
""", [
    ("corsHeaders('https://app.example.com', ['https://app.example.com'])",
     {"Access-Control-Allow-Origin": "https://app.example.com", "Access-Control-Allow-Credentials": "true", "Vary": "Origin"}),
    ("corsHeaders('https://evil.test', ['https://app.example.com'])", {"Vary": "Origin"}),
    ("corsHeaders('https://example.com.evil.test', ['https://*.example.com'])", {"Vary": "Origin"}),
    ("corsHeaders('https://a.example.com', ['https://*.example.com'])['Access-Control-Allow-Origin']", "https://a.example.com"),
    ("corsHeaders('https://a.b.example.com', ['https://*.example.com'])", {"Vary": "Origin"}),
    ("corsHeaders('http://a.example.com', ['https://*.example.com'])", {"Vary": "Origin"}),
    ("corsHeaders(undefined, ['https://app.example.com'])", {"Vary": "Origin"}),
])

fix("node-env-port", "bind where the container health check can reach",
r"""
Fix startServer(server, env) so the app listens on the port and interface the platform expects.
server.listen(port, host) returns true when it bound and false when the port is taken.
host is env.HOST, or '0.0.0.0' when unset (never default to localhost: the health check comes from outside the container).
When env.PORT is a non-empty string the platform chose the port: try only Number(env.PORT) and throw Error('port in use') if it is taken.
When PORT is unset or empty, try 3000, 3001, ... up to 3009 and throw Error('no free port') if all are taken.
Return {host, port} of the successful bind.
""", r"""
function startServer(server, env) {
  server.listen(3000, 'localhost');
  return { host: 'localhost', port: 3000 };
}
""", r"""
function startServer(server, env) {
  const host = env.HOST || '0.0.0.0';
  if (env.PORT) {
    const port = Number(env.PORT);
    if (!server.listen(port, host)) throw new Error('port in use');
    return { host, port };
  }
  for (let port = 3000; port <= 3009; port++) {
    if (server.listen(port, host)) return { host, port };
  }
  throw new Error('no free port');
}
""", [
    ("startServer({listen:()=>true}, {PORT:'8080'})", {"host": "0.0.0.0", "port": 8080}),
    ("startServer({listen:()=>true}, {})", {"host": "0.0.0.0", "port": 3000}),
    ("startServer({listen:(p)=>p===3002}, {PORT:''})", {"host": "0.0.0.0", "port": 3002}),
    (E("return startServer({listen:(p)=>p===3000}, {PORT:'8080'})"), "error:port in use"),
    (E("return startServer({listen:()=>false}, {})"), "error:no free port"),
    ("(()=>{const seen=[]; startServer({listen:(p,h)=>{seen.push([p,h]);return true}}, {HOST:'::', PORT:'5000'}); return seen})()", [[5000, "::"]]),
])

fix("node-graceful-shutdown", "run shutdown hooks in order, once",
r"""
Fix createShutdownManager() so SIGTERM closes resources safely.
It returns {register(name, fn), shutdown()}. register adds a synchronous cleanup hook.
shutdown() runs the hooks in reverse registration order (the last opened resource closes first). A hook that throws must not stop
the remaining ones. It returns {closed: [names that succeeded, in run order], failed: [[name, error message], ...]}.
Calling shutdown() again must not run any hook and returns the same result object as the first call.
register() after shutdown has started throws Error('shutting down').
""", r"""
function createShutdownManager() {
  const hooks = [];
  return {
    register(name, fn) { hooks.push({ name, fn }); },
    shutdown() {
      const closed = [];
      for (const h of hooks) { h.fn(); closed.push(h.name); }
      return { closed, failed: [] };
    },
  };
}
""", r"""
function createShutdownManager() {
  const hooks = [];
  let result = null;
  return {
    register(name, fn) {
      if (result) throw new Error('shutting down');
      hooks.push({ name, fn });
    },
    shutdown() {
      if (result) return result;
      result = { closed: [], failed: [] };
      for (const h of hooks.slice().reverse()) {
        try { h.fn(); result.closed.push(h.name); } catch (e) { result.failed.push([h.name, e.message]); }
      }
      return result;
    },
  };
}
""", [
    ("(()=>{const m=createShutdownManager(); m.register('db',()=>{}); m.register('http',()=>{}); return m.shutdown()})()", {"closed": ["http", "db"], "failed": []}),
    ("(()=>{const m=createShutdownManager(); m.register('a',()=>{}); m.register('b',()=>{throw new Error('boom')}); m.register('c',()=>{}); return m.shutdown()})()", {"closed": ["c", "a"], "failed": [["b", "boom"]]}),
    ("(()=>{let n=0; const m=createShutdownManager(); m.register('a',()=>{n++}); const x=m.shutdown(), y=m.shutdown(); return [n, x===y]})()", [1, True]),
    ("(()=>{const m=createShutdownManager(); m.shutdown(); try{m.register('z',()=>{}); return 'accepted'}catch(e){return e.message}})()", "shutting down"),
    ("(()=>{const m=createShutdownManager(); return m.shutdown()})()", {"closed": [], "failed": []}),
])

fix("node-json-body-limit", "enforce the body size limit in bytes",
r"""
Fix createBodyCollector(limitBytes, contentLength) used by the JSON parser so large valid payloads pass and oversized ones stop early.
The limit counts UTF-8 bytes, not characters, and a body of exactly limitBytes is allowed.
contentLength is the Content-Length header string or undefined. It returns {push(chunk), end()} where chunk is a string.
push returns true while the body is acceptable and false once it is too large; if contentLength already exceeds the limit the very
first push returns false. Once rejected, stay rejected and keep nothing.
end() returns {status: 413} when rejected, {status: 400} when the joined text is not valid JSON, otherwise {status: 200, body}.
""", r"""
function createBodyCollector(limitBytes, contentLength) {
  let text = '';
  return {
    push(chunk) { text += chunk; return text.length < limitBytes; },
    end() { return { status: 200, body: JSON.parse(text) }; },
  };
}
""", r"""
function createBodyCollector(limitBytes, contentLength) {
  let parts = [];
  let size = 0;
  let rejected = contentLength !== undefined && Number(contentLength) > limitBytes;
  return {
    push(chunk) {
      size += Buffer.byteLength(chunk, 'utf8');
      if (size > limitBytes) rejected = true;
      if (rejected) parts = [];
      else parts.push(chunk);
      return !rejected;
    },
    end() {
      if (rejected) return { status: 413 };
      try { return { status: 200, body: JSON.parse(parts.join('')) }; } catch (e) { return { status: 400 }; }
    },
  };
}
""", [
    ("(()=>{const c=createBodyCollector(7); const ok=c.push('{\"a\":1}'); return [ok, c.end()]})()", [True, {"status": 200, "body": {"a": 1}}]),
    ("(()=>{const c=createBodyCollector(8); const ok=c.push('\"\\u20ac\\u20ac\\u20ac\"'); return [ok, c.end()]})()", [False, {"status": 413}]),
    ("(()=>{const c=createBodyCollector(100, '5000'); return [c.push('{'), c.end()]})()", [False, {"status": 413}]),
    ("(()=>{const c=createBodyCollector(5); return [c.push('[1,2,'), c.push('3]'), c.push(''), c.end().status]})()", [True, False, False, 413]),
    ("(()=>{const c=createBodyCollector(50); c.push('{\"a\":'); return c.end()})()", {"status": 400}),
    ("(()=>{const c=createBodyCollector(50, '9'); c.push('[1,'); c.push('2]'); return c.end()})()", {"status": 200, "body": [1, 2]}),
])

fix("node-logging-structure", "emit one structured line per request",
r"""
Fix requestLogLine(req, res, startMs, endMs) so request logs can be searched.
Return a single-line JSON string with exactly these keys: level, method, path, status, durationMs, requestId.
level is 'error' for status 500 and above, 'warn' for 400 to 499, otherwise 'info'. path is req.url without the query string
(query strings carry tokens). durationMs is endMs - startMs rounded to the nearest integer.
requestId is req.headers['x-request-id'], or null when absent.
""", r"""
function requestLogLine(req, res, startMs, endMs) {
  return req.method + ' ' + req.url + ' ' + res.statusCode + ' ' + (endMs - startMs) + 'ms';
}
""", r"""
function requestLogLine(req, res, startMs, endMs) {
  const status = res.statusCode;
  return JSON.stringify({
    level: status >= 500 ? 'error' : status >= 400 ? 'warn' : 'info',
    method: req.method,
    path: req.url.split('?')[0],
    status,
    durationMs: Math.round(endMs - startMs),
    requestId: req.headers['x-request-id'] || null,
  });
}
""", [
    (E("return JSON.parse(requestLogLine({method:'GET',url:'/a?token=s3cret',headers:{'x-request-id':'r1'}}, {statusCode:200}, 100, 112.6))"),
     {"level": "info", "method": "GET", "path": "/a", "status": 200, "durationMs": 13, "requestId": "r1"}),
    (E("return JSON.parse(requestLogLine({method:'POST',url:'/x',headers:{}}, {statusCode:404}, 0, 5)).level"), "warn"),
    (E("return JSON.parse(requestLogLine({method:'GET',url:'/x',headers:{}}, {statusCode:503}, 0, 5)).level"), "error"),
    (E("return JSON.parse(requestLogLine({method:'GET',url:'/x',headers:{}}, {statusCode:302}, 0, 5)).requestId"), None),
    ("requestLogLine({method:'GET',url:'/a\\nb',headers:{}}, {statusCode:200}, 0, 1).split('\\n').length + (requestLogLine({method:'GET',url:'/q',headers:{}}, {statusCode:200}, 0, 1)[0]==='{' ? 0 : 10)", 1),
])

# A small stand-in for events.EventEmitter, so the cases need no modules.
EM = ("(()=>{const emitter=()=>{const m={}; const list=n=>m[n]||(m[n]=[]); const e={"
      "on(n,f){list(n).push(f); return e}, addListener(n,f){return e.on(n,f)}, prependListener(n,f){list(n).unshift(f); return e}, "
      "once(n,f){const w=(...a)=>{e.removeListener(n,w); f(...a)}; w.listener=f; return e.on(n,w)}, "
      "removeListener(n,f){const l=list(n); const i=l.findIndex(x=>x===f||x.listener===f); if(i>=0) l.splice(i,1); return e}, "
      "off(n,f){return e.removeListener(n,f)}, removeAllListeners(n){m[n]=[]; return e}, listenerCount(n){return list(n).length}, "
      "emit(n,...a){const l=list(n).slice(); if(!l.length && n==='error') throw a[0]; l.forEach(f=>f(...a)); return l.length>0}}; "
      "return e}; ")


fix("node-memory-leak", "stop leaking listeners while waiting for an event",
r"""
Fix waitForEvent(emitter, name, done) so repeated waits do not pile up listeners.
emitter has the Node EventEmitter methods (on, once, removeListener, emit, listenerCount). done(err, value) must be called exactly once: with (null, value) on the first name event, or with
(error) on the first 'error' event, whichever happens first. After either outcome both listeners you added are removed.
Return a cancel() function that removes both listeners and guarantees done is never called afterwards.
Listeners added by other code must stay.
""", r"""
function waitForEvent(emitter, name, done) {
  emitter.on(name, (value) => done(null, value));
  emitter.on('error', (err) => done(err));
  return () => emitter.removeAllListeners(name);
}
""", r"""
function waitForEvent(emitter, name, done) {
  const cancel = () => {
    emitter.removeListener(name, onValue);
    emitter.removeListener('error', onError);
  };
  function onValue(value) { cancel(); done(null, value); }
  function onError(err) { cancel(); done(err); }
  emitter.on(name, onValue);
  emitter.on('error', onError);
  return cancel;
}
""", [
    (EM + "const e=emitter(), got=[]; waitForEvent(e,'ready',(err,v)=>got.push(v)); e.emit('ready',1); e.emit('ready',2); return [got, e.listenerCount('ready'), e.listenerCount('error')]})()", [[1], 0, 0]),
    (EM + "const e=emitter(), got=[]; e.on('error',()=>{}); waitForEvent(e,'ready',(err,v)=>got.push(err?err.message:v)); e.emit('error',new Error('down')); e.emit('ready',1); return [got, e.listenerCount('ready'), e.listenerCount('error')]})()", [["down"], 0, 1]),
    (EM + "const e=emitter(); let n=0; const c=waitForEvent(e,'ready',()=>n++); c(); e.emit('ready',1); return [n, e.listenerCount('ready'), e.listenerCount('error')]})()", [0, 0, 0]),
    (EM + "const e=emitter(); e.on('ready',()=>{}); waitForEvent(e,'ready',()=>{})(); return e.listenerCount('ready')})()", 1),
    (EM + "const e=emitter(); for(let i=0;i<50;i++){waitForEvent(e,'tick',()=>{}); e.emit('tick',i)} return e.listenerCount('error')})()", 0),
])

fix("node-rate-limit", "allow bursts with a token bucket limiter",
r"""
Fix createTokenBucket(capacity, refillPerSecond, now) so clients can burst but not exceed the sustained rate.
now() returns milliseconds. It returns take(key), one independent bucket per key. A new bucket is full (capacity tokens).
Tokens refill continuously at refillPerSecond and never exceed capacity. When at least one token is available take consumes one and
returns {ok: true, retryAfter: 0}. Otherwise it consumes nothing and returns {ok: false, retryAfter: whole seconds, rounded up,
until one token will be available}.
""", r"""
function createTokenBucket(capacity, refillPerSecond, now) {
  let tokens = capacity;
  return function take(key) {
    if (tokens > 0) { tokens--; return { ok: true, retryAfter: 0 }; }
    return { ok: false, retryAfter: 1 };
  };
}
""", r"""
function createTokenBucket(capacity, refillPerSecond, now) {
  const buckets = new Map();
  return function take(key) {
    const t = now();
    const b = buckets.get(key) || { tokens: capacity, at: t };
    b.tokens = Math.min(capacity, b.tokens + ((t - b.at) / 1000) * refillPerSecond);
    b.at = t;
    buckets.set(key, b);
    if (b.tokens >= 1) { b.tokens -= 1; return { ok: true, retryAfter: 0 }; }
    return { ok: false, retryAfter: Math.ceil((1 - b.tokens) / refillPerSecond) };
  };
}
""", [
    ("(()=>{let t=0; const take=createTokenBucket(2,1,()=>t); const a=[take('a').ok, take('a').ok, take('a')]; t=1000; return [...a, take('a').ok]})()", [True, True, {"ok": False, "retryAfter": 1}, True]),
    ("(()=>{const take=createTokenBucket(1,1,()=>0); take('a'); return take('b').ok})()", True),
    ("(()=>{let t=0; const take=createTokenBucket(1,0.25,()=>t); take('a'); const x=take('a').retryAfter; t=2000; return [x, take('a').retryAfter]})()", [4, 2]),
    ("(()=>{let t=0; const take=createTokenBucket(3,10,()=>t); take('a'); t=60000; return [1,2,3,4].map(()=>take('a').ok)})()", [True, True, True, False]),
    ("(()=>{let t=0; const take=createTokenBucket(1,1,()=>t); take('a'); const out=[]; for(t=250;t<=1000;t+=250) out.push(take('a').ok); return out})()", [False, False, False, True]),
])

fix("node-stream-backpressure", "pause the producer until drain",
r"""
Fix pump(chunks, sink, done) so a slow destination is not flooded.
chunks is an array. sink.write(chunk) queues the chunk and returns false when its buffer is full; sink.once('drain', fn) calls fn
when there is room again. After a write returns false, write nothing more until drain fires, then continue with the next chunk
(the refused chunk was already queued, so never write it twice). When every chunk has been written and no drain is outstanding,
call sink.end() once and then done(number of chunks).
""", r"""
function pump(chunks, sink, done) {
  for (const chunk of chunks) sink.write(chunk);
  sink.end();
  done(chunks.length);
}
""", r"""
function pump(chunks, sink, done) {
  let i = 0;
  (function next() {
    while (i < chunks.length) {
      if (!sink.write(chunks[i++])) return sink.once('drain', next);
    }
    sink.end();
    done(chunks.length);
  })();
}
""", [
    ("(()=>{const log=[]; let wake=null; pump(['a','b','c'], {write:c=>{log.push(c); return c!=='b'}, once:(e,f)=>{wake=f}, end:()=>log.push('end')}, n=>log.push(n)); const before=log.slice(); wake(); return [before, log]})()", [["a", "b"], ["a", "b", "c", "end", 3]]),
    ("(()=>{const log=[]; pump([1,2], {write:c=>{log.push(c); return true}, once:()=>{}, end:()=>log.push('end')}, n=>log.push('done:'+n)); return log})()", [1, 2, "end", "done:2"]),
    ("(()=>{const log=[], q=[]; pump(['x','y'], {write:c=>{log.push(c); return false}, once:(e,f)=>q.push(e, f), end:()=>log.push('end')}, ()=>{}); const a=log.slice(); q[1](); const b=log.slice(); q[3](); return [a, b, log, q[0]]})()", [["x"], ["x", "y"], ["x", "y", "end"], "drain"]),
    ("(()=>{let waiting=[], n=0, ended=0; pump([1,2,3,4,5], {write:()=>{n++; return false}, once:(e,f)=>waiting.push(f), end:()=>ended++}, ()=>{}); while(waiting.length) waiting.shift()(); return [n, ended]})()", [5, 1]),
    ("(()=>{const log=[]; pump([], {write:()=>true, once:()=>{}, end:()=>log.push('end')}, n=>log.push(n)); return log})()", ["end", 0]),
])

fix("node-unhandled-rejection", "report only rejections that stay unhandled",
r"""
Fix createRejectionTracker(report) used with the process 'unhandledRejection' and 'rejectionHandled' events.
It returns {unhandled(reason, promise), handled(promise), flush()}. unhandled records the promise with its reason; handled removes
it, because a handler was attached later. flush(), run once per tick, calls report(message) for each rejection still recorded, in
the order first seen, then forgets them so none is reported twice. message is reason.message for an Error and String(reason) for
anything else (including undefined). flush returns the number reported; if it is greater than 0 the caller will exit.
""", r"""
function createRejectionTracker(report) {
  return {
    unhandled(reason, promise) { report(reason.message); },
    handled(promise) {},
    flush() { return 0; },
  };
}
""", r"""
function createRejectionTracker(report) {
  const pending = new Map();
  return {
    unhandled(reason, promise) { pending.set(promise, reason); },
    handled(promise) { pending.delete(promise); },
    flush() {
      const reasons = [...pending.values()];
      pending.clear();
      reasons.forEach((r) => report(r instanceof Error ? r.message : String(r)));
      return reasons.length;
    },
  };
}
""", [
    ("(()=>{const seen=[], a={}, b={}; const t=createRejectionTracker(m=>seen.push(m)); t.unhandled(new Error('db'), a); t.unhandled('nope', b); t.handled(a); return [t.flush(), seen]})()", [1, ["nope"]]),
    ("(()=>{const seen=[]; const t=createRejectionTracker(m=>seen.push(m)); t.unhandled(new Error('x'), {}); const before=seen.length; return [before, t.flush(), t.flush(), seen]})()", [0, 1, 0, ["x"]]),
    ("(()=>{const seen=[]; const t=createRejectionTracker(m=>seen.push(m)); t.unhandled(undefined, {}); t.unhandled(42, {}); t.flush(); return seen})()", ["undefined", "42"]),
    ("(()=>{const t=createRejectionTracker(()=>{}); t.handled({}); return t.flush()})()", 0),
    ("(()=>{const seen=[], p={}, q={}; const t=createRejectionTracker(m=>seen.push(m)); t.unhandled(new Error('first'), p); t.unhandled(new Error('second'), q); t.flush(); return seen})()", ["first", "second"]),
])


N = "nodejs-lab-"

fix(N + "16", "space out reconnect attempts with backoff",
r"""
Fix backoffDelay(attempt, options, random) so reconnecting clients do not hammer a recovering server.
options is {baseMs, maxMs, retries}. attempt starts at 1. Return null once attempt is greater than retries.
The ceiling is baseMs doubled for every attempt after the first, capped at maxMs. Apply full jitter: return
Math.floor(random() * ceiling) where random() is in [0, 1).
""", r"""
function backoffDelay(attempt, options, random) {
  return options.baseMs * attempt;
}
""", r"""
function backoffDelay(attempt, options, random) {
  if (attempt > options.retries) return null;
  const ceiling = Math.min(options.maxMs, options.baseMs * 2 ** (attempt - 1));
  return Math.floor(random() * ceiling);
}
""", [
    ("[1,2,3,4].map(a=>backoffDelay(a,{baseMs:100,maxMs:10000,retries:5},()=>0.5))", [50, 100, 200, 400]),
    ("backoffDelay(10,{baseMs:100,maxMs:3000,retries:20},()=>0.999)", 2997),
    ("backoffDelay(6,{baseMs:100,maxMs:3000,retries:5},()=>0.5)", None),
    ("backoffDelay(5,{baseMs:100,maxMs:3000,retries:5},()=>0)", 0),
    ("backoffDelay(3,{baseMs:7,maxMs:1000,retries:3},()=>0.33)", 9),
])

fix(N + "17", "resolve inherited role permissions",
r"""
Fix effectivePermissions(roles, names) for a role hierarchy.
roles maps a role name to {grants?: [permission], inherits?: [role name]}. names lists the user's roles.
Return the sorted, duplicate-free permissions granted by those roles and everything they inherit, at any depth.
Unknown role names grant nothing. Cycles in the hierarchy must not loop. A role named like an Object method
(for example 'constructor') that is not in roles is unknown.
""", r"""
function effectivePermissions(roles, names) {
  const out = [];
  for (const n of names) out.push(...(roles[n].grants || []));
  return out;
}
""", r"""
function effectivePermissions(roles, names) {
  const seen = new Set();
  const out = new Set();
  const visit = (n) => {
    if (seen.has(n) || !Object.prototype.hasOwnProperty.call(roles, n)) return;
    seen.add(n);
    (roles[n].grants || []).forEach((g) => out.add(g));
    (roles[n].inherits || []).forEach(visit);
  };
  names.forEach(visit);
  return [...out].sort();
}
""", [
    ("effectivePermissions({viewer:{grants:['read']},editor:{grants:['write'],inherits:['viewer']}}, ['editor'])", ["read", "write"]),
    ("effectivePermissions({a:{grants:['x'],inherits:['b']},b:{grants:['y'],inherits:['a']}}, ['a'])", ["x", "y"]),
    ("effectivePermissions({a:{grants:['z','a']},b:{grants:['a']}}, ['a','b'])", ["a", "z"]),
    ("effectivePermissions({}, ['ghost','constructor'])", []),
    ("effectivePermissions({top:{inherits:['mid']},mid:{inherits:['low','missing']},low:{grants:['deep']}}, ['top'])", ["deep"]),
])

fix(N + "18", "memoize an expensive call without key collisions",
r"""
Fix memoize(fn, maxEntries) used to cache an expensive pure function of primitive arguments.
Calls with the same arguments (compared by value and type, so 1 and '1' differ, and ('a,b') differs from ('a','b')) reuse the
stored result, including falsy results. Keep at most maxEntries results: when full, evict the least recently used one
(a cache hit counts as a use). If fn throws, nothing is cached.
""", r"""
function memoize(fn, maxEntries) {
  const cache = {};
  return function (...args) {
    const key = args.join(',');
    if (!cache[key]) cache[key] = fn(...args);
    return cache[key];
  };
}
""", r"""
function memoize(fn, maxEntries) {
  const cache = new Map();
  return function (...args) {
    const key = JSON.stringify(args.map((a) => [typeof a, String(a)]));
    if (cache.has(key)) {
      const hit = cache.get(key);
      cache.delete(key);
      cache.set(key, hit);
      return hit;
    }
    const value = fn(...args);
    cache.set(key, value);
    if (cache.size > maxEntries) cache.delete(cache.keys().next().value);
    return value;
  };
}
""", [
    ("(()=>{let n=0; const f=memoize((...a)=>{n++; return a.length}, 10); return [f('a,b'), f('a','b'), f(1), f('1'), n]})()", [1, 2, 1, 1, 4]),
    ("(()=>{let n=0; const f=memoize(()=>{n++; return 0}, 10); f(5); f(5); return n})()", 1),
    ("(()=>{const calls=[]; const f=memoize(x=>{calls.push(x); return x}, 2); f(1); f(2); f(1); f(3); f(1); f(2); return calls})()", [1, 2, 3, 2]),
    ("(()=>{let n=0; const f=memoize(()=>{n++; if(n===1) throw new Error('x'); return 'ok'}, 2); try{f(1)}catch(e){} return [f(1), f(1), n]})()", ["ok", "ok", 2]),
    ("(()=>{let n=0; const f=memoize(x=>{n++; return String(x)}, 5); return [f(null), f('null'), f(undefined), n]})()", ["null", "null", "undefined", 3]),
])

fix(N + "19", "stop forged lines in text logs",
r"""
Fix logSafe(value, maxLength) used before writing user input into a line-based log.
Convert value with String(). Replace each backslash with two backslashes, then write newline as \n, carriage return as \r,
tab as \t (two characters each), and every other control character (code 0 to 31, and 127 to 159) as \x followed by two lowercase
hex digits. If the result is longer than maxLength, cut it to maxLength characters and append '...[truncated]'.
""", r"""
function logSafe(value, maxLength) {
  return String(value).replace('\n', ' ');
}
""", r"""
function logSafe(value, maxLength) {
  const named = { '\n': '\\n', '\r': '\\r', '\t': '\\t', '\\': '\\\\' };
  const text = String(value).replace(/[\x00-\x1f\x7f-\x9f\\]/g,
    (c) => named[c] || '\\x' + c.charCodeAt(0).toString(16).padStart(2, '0'));
  return text.length > maxLength ? text.slice(0, maxLength) + '...[truncated]' : text;
}
""", [
    ("logSafe('bob\\nadmin logged in\\r\\nx', 100)", "bob\\nadmin logged in\\r\\nx"),
    ("logSafe('\\u001b[31mred\\u0007', 100)", "\\x1b[31mred\\x07"),
    ("logSafe('a\\\\nb', 100)", "a\\\\nb"),
    ("logSafe('abcdefgh', 5)", "abcde...[truncated]"),
    ("[logSafe(null, 10), logSafe('12345', 5), logSafe('\\t\\u009b\\u007f', 50)]", ["null", "12345", "\\t\\x9b\\x7f"]),
])

fix(N + "20", "select files for an incremental backup",
r"""
Fix diffManifest(previous, current) so incremental backups miss nothing.
Both arguments map a path to {size, mtime, sha}. Return {added, changed, deleted, bytes}: added paths exist only in current,
deleted only in previous, and changed exist in both with a different sha (a different mtime or size alone is not a change).
Each list is sorted. bytes is the total current size of the added and changed files.
""", r"""
function diffManifest(previous, current) {
  const changed = Object.keys(current).filter((p) => previous[p] && previous[p].mtime !== current[p].mtime);
  return { added: [], changed, deleted: [], bytes: 0 };
}
""", r"""
function diffManifest(previous, current) {
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const added = Object.keys(current).filter((p) => !has(previous, p)).sort();
  const changed = Object.keys(current).filter((p) => has(previous, p) && previous[p].sha !== current[p].sha).sort();
  const deleted = Object.keys(previous).filter((p) => !has(current, p)).sort();
  const bytes = [...added, ...changed].reduce((n, p) => n + current[p].size, 0);
  return { added, changed, deleted, bytes };
}
""", [
    ("diffManifest({a:{size:1,mtime:1,sha:'x'},b:{size:2,mtime:1,sha:'y'},c:{size:3,mtime:1,sha:'z'}}, {a:{size:1,mtime:9,sha:'x'},b:{size:5,mtime:1,sha:'q'},d:{size:7,mtime:1,sha:'w'}})", {"added": ["d"], "changed": ["b"], "deleted": ["c"], "bytes": 12}),
    ("diffManifest({}, {z:{size:4,mtime:1,sha:'1'},a:{size:6,mtime:1,sha:'2'}})", {"added": ["a", "z"], "changed": [], "deleted": [], "bytes": 10}),
    ("diffManifest({b:{size:1,mtime:1,sha:'1'},a:{size:1,mtime:1,sha:'1'}}, {})", {"added": [], "changed": [], "deleted": ["a", "b"], "bytes": 0}),
    ("diffManifest({}, {})", {"added": [], "changed": [], "deleted": [], "bytes": 0}),
    ("diffManifest({constructor:{size:1,mtime:1,sha:'1'}}, {toString:{size:2,mtime:1,sha:'2'}})", {"added": ["toString"], "changed": [], "deleted": ["constructor"], "bytes": 2}),
])

fix(N + "21", "aggregate metrics from cluster workers",
r"""
Fix createMetricsAggregator() in the primary process of a clustered app.
It returns {onMessage(workerId, message), onExit(workerId), totals()}. Workers periodically send
{type: 'metrics', requests, errors}, where the numbers are running totals for that worker process. Messages of any other type are
ignored. totals() returns {requests, errors, workers}: the sum over all workers, including the last values reported by workers that
have exited, and workers = the number of live workers that have reported. A worker id can be reused after it exits.
""", r"""
function createMetricsAggregator() {
  let requests = 0, errors = 0, workers = 0;
  return {
    onMessage(workerId, message) { requests += message.requests; errors += message.errors; workers++; },
    onExit(workerId) {},
    totals() { return { requests, errors, workers }; },
  };
}
""", r"""
function createMetricsAggregator() {
  const live = new Map();
  let requests = 0, errors = 0;
  return {
    onMessage(workerId, message) {
      if (message && message.type === 'metrics') live.set(workerId, message);
    },
    onExit(workerId) {
      const last = live.get(workerId);
      if (last) { requests += last.requests; errors += last.errors; live.delete(workerId); }
    },
    totals() {
      let r = requests, e = errors;
      for (const m of live.values()) { r += m.requests; e += m.errors; }
      return { requests: r, errors: e, workers: live.size };
    },
  };
}
""", [
    ("(()=>{const a=createMetricsAggregator(); a.onMessage(1,{type:'metrics',requests:5,errors:1}); a.onMessage(1,{type:'metrics',requests:9,errors:1}); a.onMessage(2,{type:'metrics',requests:3,errors:0}); return a.totals()})()", {"requests": 12, "errors": 1, "workers": 2}),
    ("(()=>{const a=createMetricsAggregator(); a.onMessage(1,{type:'metrics',requests:4,errors:2}); a.onExit(1); return a.totals()})()", {"requests": 4, "errors": 2, "workers": 0}),
    ("(()=>{const a=createMetricsAggregator(); a.onMessage(1,{type:'metrics',requests:4,errors:0}); a.onExit(1); a.onExit(1); a.onMessage(1,{type:'metrics',requests:1,errors:1}); return a.totals()})()", {"requests": 5, "errors": 1, "workers": 1}),
    ("(()=>{const a=createMetricsAggregator(); a.onMessage(1,{type:'online'}); a.onExit(7); return a.totals()})()", {"requests": 0, "errors": 0, "workers": 0}),
    ("(()=>{const a=createMetricsAggregator(); return a.totals()})()", {"requests": 0, "errors": 0, "workers": 0}),
])

fix(N + "22", "split a Host header into name and port",
r"""
Fix parseHost(header, defaultPort) so virtual host routing works for every client.
header is the Host header. Return {host, port}. host is lowercased, with one trailing dot removed. IPv6 literals are written in
brackets, '[::1]:8080', and host is returned without brackets. port is a number; defaultPort when none is given.
Return null for a missing or empty header, an empty host, unbalanced brackets, an unbracketed address with more than one colon,
or a port that is not 1 to 5 digits in the range 1 to 65535.
""", r"""
function parseHost(header, defaultPort) {
  const [host, port] = header.split(':');
  return { host, port: Number(port) || defaultPort };
}
""", r"""
function parseHost(header, defaultPort) {
  const m = /^(?:\[([^\[\]]+)\]|([^\[\]:]+))(?::(\d{1,5}))?$/.exec(header || '');
  if (!m) return null;
  let host = (m[1] || m[2]).toLowerCase();
  if (host.endsWith('.')) host = host.slice(0, -1);
  const port = m[3] === undefined ? defaultPort : Number(m[3]);
  if (!host || port < 1 || port > 65535) return null;
  return { host, port };
}
""", [
    ("parseHost('[::1]:8080', 80)", {"host": "::1", "port": 8080}),
    ("parseHost('API.Example.COM.', 443)", {"host": "api.example.com", "port": 443}),
    ("parseHost('localhost:3000', 80)", {"host": "localhost", "port": 3000}),
    ("[parseHost('', 80), parseHost(undefined, 80), parseHost(':80', 80), parseHost('.', 80)]", [None, None, None, None]),
    ("[parseHost('::1', 80), parseHost('[::1', 80), parseHost('a:0', 80), parseHost('a:65536', 80), parseHost('a:8x', 80), parseHost('a:', 80)]", [None, None, None, None, None, None]),
])

fix(N + "23", "migrate stored records to the new schema",
r"""
Fix migrateRecords(records) so a storage migration can safely be run twice.
Old records are {id, name, tags} where name is 'First Last...' and tags is a comma separated string (may be missing).
New records are {id, firstName, lastName, tags: [...], version: 2}: firstName is the first word of the trimmed name, lastName the
remaining words joined by one space (or ''), tags trimmed with empty ones removed.
Records that already have version 2 are returned unchanged. Do not modify the input.
""", r"""
function migrateRecords(records) {
  return records.map((r) => {
    const [firstName, lastName] = r.name.split(' ');
    r.tags = r.tags.split(',');
    return { id: r.id, firstName, lastName, tags: r.tags, version: 2 };
  });
}
""", r"""
function migrateRecords(records) {
  return records.map((r) => {
    if (r.version === 2) return r;
    const [firstName, ...rest] = r.name.trim().split(/\s+/);
    const tags = String(r.tags || '').split(',').map((t) => t.trim()).filter(Boolean);
    return { id: r.id, firstName, lastName: rest.join(' '), tags, version: 2 };
  });
}
""", [
    (E("return migrateRecords([{id:1,name:'  Ada  King Lovelace ',tags:'a, b,,c '}])"), [{"id": 1, "firstName": "Ada", "lastName": "King Lovelace", "tags": ["a", "b", "c"], "version": 2}]),
    (E("return migrateRecords([{id:2,name:'Prince'}])"), [{"id": 2, "firstName": "Prince", "lastName": "", "tags": [], "version": 2}]),
    (E("return migrateRecords(migrateRecords([{id:3,name:'A B',tags:''}]))"), [{"id": 3, "firstName": "A", "lastName": "B", "tags": [], "version": 2}]),
    (E("const input=[{id:4,name:'C D',tags:'x'}]; migrateRecords(input); return input"), [{"id": 4, "name": "C D", "tags": "x"}]),
    (E("return migrateRecords([])"), []),
])

# Records whether each call to the comparison got two Buffers of the same length.
SPY = ("(()=>{const calls=[]; const eq=(a,b)=>{const same=Buffer.isBuffer(a)&&Buffer.isBuffer(b)&&a.length===b.length; "
       "calls.push(same); if(!same) throw new RangeError('lengths differ'); return a.every((x,i)=>x===b[i])}; ")


fix(N + "24", "compare API keys in constant time",
r"""
Fix safeEqual(provided, expected, timingSafeEqual) used to check API keys.
timingSafeEqual behaves like crypto.timingSafeEqual: it takes two Buffers and throws when their lengths differ.
Return true only when both keys are strings with identical UTF-8 bytes; anything else (undefined, numbers, arrays) returns false
without calling timingSafeEqual. For two strings never compare them with == or ===: call timingSafeEqual exactly once on Buffers of
equal length, even when the key lengths differ (compare the expected key with itself and return false), so timing reveals nothing
about how much matched.
""", r"""
function safeEqual(provided, expected, timingSafeEqual) {
  return provided == expected;
}
""", r"""
function safeEqual(provided, expected, timingSafeEqual) {
  if (typeof provided !== 'string' || typeof expected !== 'string') return false;
  const a = Buffer.from(provided, 'utf8');
  const b = Buffer.from(expected, 'utf8');
  if (a.length !== b.length) {
    timingSafeEqual(b, b);
    return false;
  }
  return timingSafeEqual(a, b);
}
""", [
    (SPY + "return [safeEqual('sk_123','sk_123',eq), calls]})()", [True, [True]]),
    (SPY + "return [safeEqual('sk_124','sk_123',eq), calls]})()", [False, [True]]),
    (SPY + "return [safeEqual('sk_1','sk_123',eq), calls]})()", [False, [True]]),
    (SPY + "return [safeEqual(undefined,undefined,eq), safeEqual(5,'5',eq), safeEqual(['k'],'k',eq), calls]})()", [False, False, False, []]),
    (SPY + "return [safeEqual('\\u00e9','e',eq), safeEqual('','',eq), calls.length]})()", [False, True, 2]),
])

fix(N + "25", "match a cron schedule against a time",
r"""
Fix cronMatches(expression, time) for a job scheduler.
expression has five space separated fields: minute hour day-of-month month day-of-week. time is {minute, hour, day, month, weekday}
(month 1-12, weekday 0-6, Sunday 0). A field is '*', a number, a range 'a-b', a step '*/n' or 'a-b/n', or a comma list of these.
Steps count from the start of the range; for '*' that is the field minimum (0 for minute, hour and weekday, 1 for day and month).
All fields must match, except that when both day-of-month and day-of-week are restricted (not '*') either one matching is enough.
""", r"""
function cronMatches(expression, time) {
  const fields = expression.split(' ');
  const values = [time.minute, time.hour, time.day, time.month, time.weekday];
  return fields.every((f, i) => f === '*' || Number(f) === values[i]);
}
""", r"""
function cronMatches(expression, time) {
  const fields = expression.trim().split(/\s+/);
  const values = [time.minute, time.hour, time.day, time.month, time.weekday];
  const limits = [[0, 59], [0, 23], [1, 31], [1, 12], [0, 6]];
  const hit = fields.map((field, i) => field.split(',').some((part) => {
    const [range, step = '1'] = part.split('/');
    const [lo, hi] = range === '*' ? limits[i] : range.split('-').map(Number).concat(range.includes('-') ? [] : [Number(range)]);
    return values[i] >= lo && values[i] <= hi && (values[i] - lo) % Number(step) === 0;
  }));
  const eitherDay = fields[2] !== '*' && fields[4] !== '*';
  return hit[0] && hit[1] && hit[3] && (eitherDay ? hit[2] || hit[4] : hit[2] && hit[4]);
}
""", [
    ("cronMatches('*/15 9-17 * * 1-5', {minute:30,hour:9,day:3,month:5,weekday:2})", True),
    ("cronMatches('*/15 9-17 * * 1-5', {minute:31,hour:9,day:3,month:5,weekday:2})", False),
    ("cronMatches('0 0 1 * 0', {minute:0,hour:0,day:8,month:2,weekday:0})", True),
    ("cronMatches('0 0 */2 * *', {minute:0,hour:0,day:3,month:2,weekday:4})", True),
    ("cronMatches('0 0 1 * *', {minute:0,hour:0,day:2,month:2,weekday:1})", False),
    ("[10,13,16,19].map(m=>cronMatches('5,10-19/3 * * * *', {minute:m,hour:1,day:1,month:1,weekday:1}))", [True, True, True, True]),
    ("cronMatches('5,10-19/3 * * * *', {minute:11,hour:1,day:1,month:1,weekday:1})", False),
])

fix(N + "26", "serve stale values while revalidating",
r"""
Fix createSwrCache(load, ttlMs, staleMs, now) so cache expiry does not stall requests.
It returns get(key). load(key, done) starts a refresh and later calls done(value) (it may call it immediately).
get returns {value, state}: 'fresh' when the entry is younger than ttlMs; 'stale' when it is at most ttlMs + staleMs old, in which
case the old value is returned and one refresh is started in the background; 'miss' when there is no usable entry, in which case
value is the loaded value if load answered immediately and otherwise null. Never start a second load for a key while one is
running. A loaded value is timestamped when done is called.
""", r"""
function createSwrCache(load, ttlMs, staleMs, now) {
  const cache = new Map();
  return function get(key) {
    if (!cache.has(key)) load(key, (value) => cache.set(key, { value, at: now() }));
    const e = cache.get(key);
    return e ? { value: e.value, state: 'fresh' } : { value: null, state: 'miss' };
  };
}
""", r"""
function createSwrCache(load, ttlMs, staleMs, now) {
  const cache = new Map();
  const running = new Set();
  const refresh = (key) => {
    if (running.has(key)) return;
    running.add(key);
    load(key, (value) => { running.delete(key); cache.set(key, { value, at: now() }); });
  };
  return function get(key) {
    const e = cache.get(key);
    const age = e ? now() - e.at : Infinity;
    if (age < ttlMs) return { value: e.value, state: 'fresh' };
    if (age <= ttlMs + staleMs) {
      const value = e.value;
      refresh(key);
      return { value, state: 'stale' };
    }
    refresh(key);
    const loaded = cache.get(key);
    return { value: loaded && loaded !== e ? loaded.value : null, state: 'miss' };
  };
}
""", [
    ("(()=>{let t=0,n=0; const get=createSwrCache((k,done)=>done(k+(++n)), 10, 20, ()=>t); const a=get('a'); t=5; const b=get('a'); t=15; const c=get('a'); return [a,b,c,get('a')]})()",
     [{"value": "a1", "state": "miss"}, {"value": "a1", "state": "fresh"}, {"value": "a1", "state": "stale"}, {"value": "a2", "state": "fresh"}]),
    ("(()=>{let n=0; const get=createSwrCache(()=>n++, 10, 20, ()=>0); const a=get('a'); get('a'); return [a, n]})()", [{"value": None, "state": "miss"}, 1]),
    ("(()=>{let t=0; const q=[]; const get=createSwrCache((k,done)=>q.push(done), 10, 20, ()=>t); get('a'); q[0]('v1'); t=12; const x=get('a'); const y=get('a'); return [x.value, y.state, q.length]})()", ["v1", "stale", 2]),
    ("(()=>{let t=0; const q=[]; const get=createSwrCache((k,done)=>q.push(done), 10, 20, ()=>t); get('a'); q[0]('v1'); t=31; return get('a')})()", {"value": None, "state": "miss"}),
    ("(()=>{let t=0; const get=createSwrCache((k,done)=>done(k.toUpperCase()), 10, 20, ()=>t); get('a'); t=30; return [get('a').state, get('b').value]})()", ["stale", "B"]),
])

fix(N + "27", "route reads to a healthy replica",
r"""
Fix createReplicaPicker(maxLagMs) so reads never go to a badly lagging database replica.
It returns pick(replicas, options). replicas is an array of {name, healthy, lagMs}; lagMs is null when unknown.
A replica is eligible when healthy is true and lagMs is a number not above maxLagMs. Rotate over the eligible replicas
(round robin across calls, in array order). When options.requireFresh is true, or nothing is eligible, return 'primary' without
advancing the rotation. Otherwise return the replica name.
""", r"""
function createReplicaPicker(maxLagMs) {
  return function pick(replicas, options) {
    return replicas[0].name;
  };
}
""", r"""
function createReplicaPicker(maxLagMs) {
  let turn = 0;
  return function pick(replicas, options) {
    const ok = replicas.filter((r) => r.healthy && typeof r.lagMs === 'number' && r.lagMs <= maxLagMs);
    if ((options && options.requireFresh) || !ok.length) return 'primary';
    return ok[turn++ % ok.length].name;
  };
}
""", [
    ("(()=>{const pick=createReplicaPicker(100), r=[{name:'a',healthy:true,lagMs:10},{name:'b',healthy:true,lagMs:500},{name:'c',healthy:true,lagMs:100}]; return [pick(r),pick(r),pick(r)]})()", ["a", "c", "a"]),
    ("createReplicaPicker(100)([{name:'a',healthy:false,lagMs:0},{name:'b',healthy:true,lagMs:null}])", "primary"),
    ("createReplicaPicker(100)([])", "primary"),
    ("(()=>{const pick=createReplicaPicker(5), r=[{name:'a',healthy:true,lagMs:0},{name:'b',healthy:true,lagMs:0}]; return [pick(r), pick(r,{requireFresh:true}), pick(r)]})()", ["a", "primary", "b"]),
    ("createReplicaPicker(0)([{name:'a',healthy:true,lagMs:1},{name:'b',healthy:true,lagMs:0}])", "b"),
])

fix(N + "28", "lend pooled connections without leaking them",
r"""
Fix createPool(create, size) for database connections.
It returns {acquire(cb), release(conn, broken), stats()}. acquire calls cb(conn) at once with an idle connection, or with a new one
from create() while fewer than size exist; otherwise cb waits its turn (first come, first served).
release hands the connection to the oldest waiter, or keeps it idle. When broken is true the connection is destroyed
(call conn.close()) and, if someone is waiting, a replacement is created for them. Releasing a connection that is not currently
lent out does nothing. stats() returns {total, idle, waiting}.
""", r"""
function createPool(create, size) {
  const idle = [];
  return {
    acquire(cb) { cb(idle.pop() || create()); },
    release(conn, broken) { idle.push(conn); },
    stats() { return { total: idle.length, idle: idle.length, waiting: 0 }; },
  };
}
""", r"""
function createPool(create, size) {
  const idle = [], waiting = [], lent = new Set();
  let total = 0;
  const lend = (conn, cb) => { lent.add(conn); cb(conn); };
  const fresh = (cb) => { total++; lend(create(), cb); };
  return {
    acquire(cb) {
      if (idle.length) lend(idle.pop(), cb);
      else if (total < size) fresh(cb);
      else waiting.push(cb);
    },
    release(conn, broken) {
      if (!lent.delete(conn)) return;
      if (broken) {
        conn.close();
        total--;
        if (waiting.length) fresh(waiting.shift());
      } else if (waiting.length) lend(conn, waiting.shift());
      else idle.push(conn);
    },
    stats() { return { total, idle: idle.length, waiting: waiting.length }; },
  };
}
""", [
    ("(()=>{let n=0; const got=[]; const p=createPool(()=>({id:++n,close(){}}), 2); const use=c=>got.push(c.id); p.acquire(use); p.acquire(use); p.acquire(use); return [got, p.stats()]})()", [[1, 2], {"total": 2, "idle": 0, "waiting": 1}]),
    ("(()=>{let n=0; const got=[]; const p=createPool(()=>({id:++n,close(){}}), 1); let held; p.acquire(c=>held=c); p.acquire(c=>got.push('x'+c.id)); p.acquire(c=>got.push('y'+c.id)); p.release(held); return [got, p.stats().waiting]})()", [["x1"], 1]),
    ("(()=>{let n=0, closed=[]; const got=[]; const p=createPool(()=>{const id=++n; return {id, close(){closed.push(id)}}}, 1); let held; p.acquire(c=>held=c); p.acquire(c=>got.push(c.id)); p.release(held, true); return [closed, got, p.stats().total]})()", [[1], [2], 1]),
    ("(()=>{const p=createPool(()=>({close(){}}), 3); let held; p.acquire(c=>held=c); p.release(held); p.release(held); return p.stats()})()", {"total": 1, "idle": 1, "waiting": 0}),
    ("(()=>{const p=createPool(()=>({close(){}}), 3); let held; p.acquire(c=>held=c); p.release(held, true); return p.stats()})()", {"total": 0, "idle": 0, "waiting": 0}),
])

fix(N + "29", "check POSIX file permission bits",
r"""
Fix canAccess(stat, user, want) to predict whether a process may access a file before trying.
stat is {mode, uid, gid} (mode as in fs.stat, for example 0o100640). user is {uid, gids: [...]}. want is a string made of 'r', 'w', 'x'.
Exactly one class applies: owner bits if user.uid equals stat.uid, else group bits if stat.gid is in user.gids, else other bits.
Every requested permission must be present in that class. uid 0 may always read and write, and may execute only if at least one of
the three execute bits is set.
""", r"""
function canAccess(stat, user, want) {
  if (user.uid === 0) return true;
  const bits = (stat.mode >> 6) | (stat.mode >> 3) | stat.mode;
  return want.includes('r') ? !!(bits & 4) : !!(bits & 2);
}
""", r"""
function canAccess(stat, user, want) {
  const need = [...want].reduce((n, c) => n | { r: 4, w: 2, x: 1 }[c], 0);
  if (user.uid === 0) return !(need & 1) || (stat.mode & 0o111) !== 0;
  const shift = user.uid === stat.uid ? 6 : user.gids.includes(stat.gid) ? 3 : 0;
  return ((stat.mode >> shift) & need) === need;
}
""", [
    ("[canAccess({mode:0o100640,uid:10,gid:20}, {uid:11,gids:[20]}, 'r'), canAccess({mode:0o100640,uid:10,gid:20}, {uid:11,gids:[20]}, 'rw')]", [True, False]),
    ("canAccess({mode:0o100044,uid:10,gid:20}, {uid:10,gids:[20]}, 'r')", False),
    ("canAccess({mode:0o100604,uid:10,gid:20}, {uid:11,gids:[20]}, 'r')", False),
    ("[canAccess({mode:0o100600,uid:1,gid:1}, {uid:0,gids:[0]}, 'rw'), canAccess({mode:0o100600,uid:1,gid:1}, {uid:0,gids:[0]}, 'x'), canAccess({mode:0o100601,uid:1,gid:1}, {uid:0,gids:[0]}, 'x')]", [True, False, True]),
    ("[canAccess({mode:0o100751,uid:1,gid:2}, {uid:9,gids:[]}, 'x'), canAccess({mode:0o100751,uid:1,gid:2}, {uid:9,gids:[3,2]}, 'rx'), canAccess({mode:0o100751,uid:1,gid:2}, {uid:9,gids:[]}, 'r')]", [True, True, False]),
])

fix(N + "30", "batch lookups to remove N+1 queries",
r"""
Fix createBatchLoader(fetchMany) so a page of items does not issue one query per item.
It returns {load(key, cb), dispatch()}. load only queues; nothing is fetched until dispatch().
dispatch() calls fetchMany(keys) once with the queued keys, each key once, in first-requested order; it returns an array of rows
{id, ...} in any order, possibly missing some. Then every callback is called, in load order, with its row or null.
The queue is emptied before the callbacks run, so a callback may call load again for the next batch. dispatch with nothing queued
does not call fetchMany.
""", r"""
function createBatchLoader(fetchMany) {
  return {
    load(key, cb) { cb(fetchMany([key])[0]); },
    dispatch() {},
  };
}
""", r"""
function createBatchLoader(fetchMany) {
  let queue = [];
  return {
    load(key, cb) { queue.push([key, cb]); },
    dispatch() {
      if (!queue.length) return;
      const batch = queue;
      queue = [];
      const rows = new Map(fetchMany([...new Set(batch.map(([k]) => k))]).map((r) => [r.id, r]));
      batch.forEach(([k, cb]) => cb(rows.get(k) || null));
    },
  };
}
""", [
    ("(()=>{const calls=[], got=[]; const l=createBatchLoader(keys=>{calls.push(keys); return keys.slice().reverse().map(id=>({id}))}); [3,1,3].forEach(k=>l.load(k,r=>got.push(r.id))); l.dispatch(); return [calls, got]})()", [[[3, 1]], [3, 1, 3]]),
    ("(()=>{const got=[]; const l=createBatchLoader(()=>[{id:2}]); l.load(1,r=>got.push(r)); l.load(2,r=>got.push(r)); l.dispatch(); return got})()", [None, {"id": 2}]),
    ("(()=>{let n=0; const l=createBatchLoader(()=>{n++; return []}); l.dispatch(); return n})()", 0),
    ("(()=>{let n=0; const l=createBatchLoader(()=>{n++; return []}); l.load(1,()=>{}); return n})()", 0),
    ("(()=>{const calls=[]; const l=createBatchLoader(k=>{calls.push(k); return k.map(id=>({id}))}); l.load(1,()=>l.load(2,()=>{})); l.dispatch(); l.dispatch(); l.dispatch(); return calls})()", [[1], [2]]),
])

fix(N + "31", "sample request logs without losing errors",
r"""
Fix createSampler(rate) so high-traffic logs stay affordable and still useful.
It returns shouldLog(entry) with entry = {traceId, status, durationMs}. Always log when status is 500 or more, or durationMs is at
least 1000. Otherwise the decision must be the same for every entry of one trace: take the first 8 hex characters of traceId as a
number, divide by 0x100000000 and log when the result is below rate. A traceId shorter than 8 characters or not hex is logged only
when rate is 1.
""", r"""
function createSampler(rate) {
  let n = 0;
  return function shouldLog(entry) {
    n++;
    return n % Math.round(1 / rate) === 0;
  };
}
""", r"""
function createSampler(rate) {
  return function shouldLog(entry) {
    if (entry.status >= 500 || entry.durationMs >= 1000) return true;
    const head = String(entry.traceId).slice(0, 8);
    if (!/^[0-9a-f]{8}$/i.test(head)) return rate >= 1;
    return parseInt(head, 16) / 0x100000000 < rate;
  };
}
""", [
    ("(()=>{const s=createSampler(0.5); return ['10000000aa','f0000000aa','10000000bb','7fffffff','80000000'].map(traceId=>s({traceId,status:200,durationMs:1}))})()", [True, False, True, True, False]),
    ("(()=>{const s=createSampler(0); return [s({traceId:'00000000',status:503,durationMs:1}), s({traceId:'00000000',status:200,durationMs:1000}), s({traceId:'00000000',status:499,durationMs:999})]})()", [True, True, False]),
    ("(()=>{const s=createSampler(1); return [s({traceId:'ffffffff',status:200,durationMs:1}), s({traceId:'zz',status:200,durationMs:1})]})()", [True, True]),
    ("createSampler(0.99)({traceId:'1234',status:200,durationMs:1})", False),
    ("(()=>{const s=createSampler(0.25); const e={traceId:'3fffffff0000',status:200,durationMs:5}; return [s(e), s(e), s(e)]})()", [True, True, True]),
])

fix(N + "32", "detect missed and failed backups",
r"""
Fix backupGaps(runs, everyMs, graceMs, nowMs) used by the backup monitor.
runs is an unordered array of {at, ok, bytes}. A run is good only when ok is true and bytes is greater than 0.
A gap is any stretch between two consecutive good runs, or between the last good run and nowMs, longer than everyMs + graceMs.
Return an array of {from, to} in time order (to is nowMs for the final one). With no good run at all return
[{from: null, to: nowMs}].
""", r"""
function backupGaps(runs, everyMs, graceMs, nowMs) {
  const gaps = [];
  for (let i = 1; i < runs.length; i++) {
    if (runs[i].at - runs[i - 1].at > everyMs) gaps.push({ from: runs[i - 1].at, to: runs[i].at });
  }
  return gaps;
}
""", r"""
function backupGaps(runs, everyMs, graceMs, nowMs) {
  const good = runs.filter((r) => r.ok && r.bytes > 0).map((r) => r.at).sort((a, b) => a - b);
  if (!good.length) return [{ from: null, to: nowMs }];
  const points = [...good, nowMs];
  const gaps = [];
  for (let i = 1; i < points.length; i++) {
    if (points[i] - points[i - 1] > everyMs + graceMs) gaps.push({ from: points[i - 1], to: points[i] });
  }
  return gaps;
}
""", [
    ("backupGaps([{at:300,ok:true,bytes:5},{at:100,ok:true,bytes:5},{at:200,ok:false,bytes:5}], 100, 10, 350)", [{"from": 100, "to": 300}]),
    ("backupGaps([{at:100,ok:true,bytes:5}], 100, 10, 500)", [{"from": 100, "to": 500}]),
    ("backupGaps([{at:100,ok:true,bytes:5},{at:205,ok:true,bytes:5}], 100, 10, 250)", []),
    ("backupGaps([{at:100,ok:true,bytes:0}], 100, 10, 120)", [{"from": None, "to": 120}]),
    ("backupGaps([], 1, 0, 9)", [{"from": None, "to": 9}]),
    ("backupGaps([{at:9,ok:true,bytes:1},{at:1000,ok:true,bytes:1},{at:90,ok:true,bytes:1}], 100, 0, 2000).map(g=>g.from)", [90, 1000]),
])

fix(N + "33", "balance connections by least load",
r"""
Fix createBalancer(workers) which hands long-lived WebSocket connections to cluster workers.
workers is an array of ids. It returns {connect(), close(id), drain(id), counts()}. connect() picks the worker with the fewest open
connections (ties: earliest in the array), counts the new connection and returns its id, or null when none is available.
close(id) records that one connection on that worker ended; the count never goes below 0.
drain(id) stops new connections to that worker (existing ones stay counted). counts() returns {id: open connections}.
""", r"""
function createBalancer(workers) {
  let next = 0;
  return {
    connect() { return workers[next++ % workers.length]; },
    close(id) {},
    drain(id) {},
    counts() { return {}; },
  };
}
""", r"""
function createBalancer(workers) {
  const open = new Map(workers.map((w) => [w, 0]));
  const draining = new Set();
  return {
    connect() {
      let best = null;
      for (const w of workers) {
        if (!draining.has(w) && (best === null || open.get(w) < open.get(best))) best = w;
      }
      if (best !== null) open.set(best, open.get(best) + 1);
      return best;
    },
    close(id) { if (open.get(id) > 0) open.set(id, open.get(id) - 1); },
    drain(id) { draining.add(id); },
    counts() { return Object.fromEntries(open); },
  };
}
""", [
    ("(()=>{const b=createBalancer(['a','b']); const x=[b.connect(),b.connect(),b.connect()]; b.close('b'); return [x, b.connect(), b.counts()]})()", [["a", "b", "a"], "b", {"a": 2, "b": 1}]),
    ("(()=>{const b=createBalancer(['a','b']); b.connect(); b.drain('b'); return [b.connect(), b.connect(), b.counts()]})()", ["a", "a", {"a": 3, "b": 0}]),
    ("(()=>{const b=createBalancer(['a']); b.drain('a'); return b.connect()})()", None),
    ("(()=>{const b=createBalancer(['a','b']); b.close('a'); b.close('zzz'); return b.counts()})()", {"a": 0, "b": 0}),
    ("createBalancer([]).connect()", None),
])

fix(N + "34", "build request URLs without injection",
r"""
Fix buildUrl(base, segments, query) used to call an upstream service with user supplied values.
base has no trailing slash. Each entry of segments is one path segment: encode it with encodeURIComponent, and throw
Error('bad segment') for '', '.' or '..'. query is an object: skip keys whose value is undefined or null, repeat the key for each
item of an array value, encode keys and values with encodeURIComponent, and order keys alphabetically. Omit '?' when no parameter
remains.
""", r"""
function buildUrl(base, segments, query) {
  const q = Object.keys(query).map((k) => k + '=' + query[k]).join('&');
  return base + '/' + segments.join('/') + '?' + q;
}
""", r"""
function buildUrl(base, segments, query) {
  const path = segments.map((s) => {
    const text = String(s);
    if (text === '' || text === '.' || text === '..') throw new Error('bad segment');
    return '/' + encodeURIComponent(text);
  }).join('');
  const pairs = [];
  for (const key of Object.keys(query).sort()) {
    for (const value of [].concat(query[key])) {
      if (value !== undefined && value !== null) pairs.push(encodeURIComponent(key) + '=' + encodeURIComponent(value));
    }
  }
  return base + path + (pairs.length ? '?' + pairs.join('&') : '');
}
""", [
    ("buildUrl('http://api', ['users','a/b'], {q:'x&admin=1', limit:5})", "http://api/users/a%2Fb?limit=5&q=x%26admin%3D1"),
    ("buildUrl('http://api', ['items'], {})", "http://api/items"),
    ("buildUrl('http://api', [], {tag:['b','a'], skip:null, no:undefined})", "http://api?tag=b&tag=a"),
    (E("return buildUrl('http://api', ['users','..'], {})"), "error:bad segment"),
    (E("return buildUrl('http://api', [''], {})"), "error:bad segment"),
    ("buildUrl('http://api', [0], {'a b':0, empty:''})", "http://api/0?a%20b=0&empty="),
])

fix(N + "35", "write files atomically",
r"""
Fix atomicWrite(fs, path, data) so a crash never leaves a half-written config file.
fs offers writeFileSync(path, data), fsyncSync(path), renameSync(from, to) and unlinkSync(path), each of which may throw.
Write data to path + '.tmp', fsync the temporary file, then rename it over path, in that order. The target must never be written
directly. If any step throws, remove the temporary file (ignore an error from that removal) and rethrow the original error.
Return true on success.
""", r"""
function atomicWrite(fs, path, data) {
  fs.writeFileSync(path, data);
  return true;
}
""", r"""
function atomicWrite(fs, path, data) {
  const tmp = path + '.tmp';
  try {
    fs.writeFileSync(tmp, data);
    fs.fsyncSync(tmp);
    fs.renameSync(tmp, path);
  } catch (err) {
    try { fs.unlinkSync(tmp); } catch (ignored) {}
    throw err;
  }
  return true;
}
""", [
    ("(()=>{const log=[]; const fs={writeFileSync:(p,d)=>log.push('write '+p+' '+d), fsyncSync:p=>log.push('fsync '+p), renameSync:(a,b)=>log.push('rename '+a+' '+b), unlinkSync:p=>log.push('unlink '+p)}; return [atomicWrite(fs,'/c.json','{}'), log]})()", [True, ["write /c.json.tmp {}", "fsync /c.json.tmp", "rename /c.json.tmp /c.json"]]),
    ("(()=>{const log=[]; const fs={writeFileSync:()=>{throw new Error('disk full')}, fsyncSync:()=>{}, renameSync:()=>log.push('rename'), unlinkSync:p=>log.push('unlink '+p)}; try{atomicWrite(fs,'a','x')}catch(e){log.push(e.message)} return log})()", ["unlink a.tmp", "disk full"]),
    ("(()=>{const log=[]; const fs={writeFileSync:()=>{}, fsyncSync:()=>{throw new Error('EIO')}, renameSync:()=>log.push('rename'), unlinkSync:()=>log.push('unlink')}; try{atomicWrite(fs,'a','x')}catch(e){log.push(e.message)} return log})()", ["unlink", "EIO"]),
    ("(()=>{const fs={writeFileSync:()=>{}, fsyncSync:()=>{}, renameSync:()=>{throw new Error('EXDEV')}, unlinkSync:()=>{throw new Error('ENOENT')}}; try{atomicWrite(fs,'a','x'); return 'ok'}catch(e){return e.message}})()", "EXDEV"),
    ("(()=>{const files={a:'old'}; const fs={writeFileSync:(p,d)=>{files[p]=d}, fsyncSync:()=>{}, renameSync:(a,b)=>{files[b]=files[a]; delete files[a]}, unlinkSync:p=>{delete files[p]}}; atomicWrite(fs,'a','new'); return files})()", {"a": "new"}),
])

fix(N + "36", "validate the claims of a signed token",
r"""
Fix checkClaims(claims, options) which runs after the token signature has been verified.
options is {issuer, audience, now, skew}; times are in seconds. Return 'ok' or the first failing reason, checked in this order:
'issuer' when claims.iss differs; 'audience' when claims.aud (a string or an array of strings) does not include options.audience
exactly; 'expired' when claims.exp is not a number or now >= exp + skew; 'not yet valid' when claims.nbf is present and
now + skew < nbf.
""", r"""
function checkClaims(claims, options) {
  if (claims.exp < options.now) return 'expired';
  if (claims.aud && !claims.aud.includes(options.audience)) return 'audience';
  return 'ok';
}
""", r"""
function checkClaims(claims, options) {
  const { issuer, audience, now, skew } = options;
  if (claims.iss !== issuer) return 'issuer';
  if (![].concat(claims.aud).includes(audience)) return 'audience';
  if (typeof claims.exp !== 'number' || now >= claims.exp + skew) return 'expired';
  if (claims.nbf !== undefined && now + skew < claims.nbf) return 'not yet valid';
  return 'ok';
}
""", [
    ("checkClaims({iss:'evil',aud:'api',exp:200}, {issuer:'auth',audience:'api',now:100,skew:0})", "issuer"),
    ("checkClaims({iss:'auth',aud:'api-admin',exp:200}, {issuer:'auth',audience:'api',now:100,skew:0})", "audience"),
    ("checkClaims({iss:'auth',exp:200}, {issuer:'auth',audience:'api',now:100,skew:0})", "audience"),
    ("['x', {iss:'auth',aud:['web','api']}, {iss:'auth',aud:'api',exp:'999'}].slice(1).map(c=>checkClaims(c, {issuer:'auth',audience:'api',now:100,skew:0}))", ["expired", "expired"]),
    ("[99,100,129,130].map(now=>checkClaims({iss:'a',aud:'b',exp:100}, {issuer:'a',audience:'b',now,skew:30}))", ["ok", "ok", "ok", "expired"]),
    ("[69,70].map(now=>checkClaims({iss:'a',aud:['b'],exp:500,nbf:100}, {issuer:'a',audience:'b',now,skew:30}))", ["not yet valid", "ok"]),
])

fix(N + "37", "schedule runs without drift",
r"""
Fix nextRun(startMs, intervalMs, nowMs, lastRunMs) for a periodic job that must stay on its grid.
Runs belong at startMs, startMs + intervalMs, startMs + 2 * intervalMs, and so on. lastRunMs is the grid time of the last run or null.
Return {at, missed}. at is the first grid time that is not before nowMs and is after lastRunMs. missed is the number of grid
times after lastRunMs (from startMs when null) that are before nowMs, which will not be run.
""", r"""
function nextRun(startMs, intervalMs, nowMs, lastRunMs) {
  return { at: nowMs + intervalMs, missed: 0 };
}
""", r"""
function nextRun(startMs, intervalMs, nowMs, lastRunMs) {
  const first = lastRunMs === null ? 0 : (lastRunMs - startMs) / intervalMs + 1;
  const due = Math.max(0, Math.ceil((nowMs - startMs) / intervalMs));
  const slot = Math.max(first, due);
  return { at: startMs + slot * intervalMs, missed: slot - first };
}
""", [
    ("nextRun(1000, 100, 1234, 1000)", {"at": 1300, "missed": 2}),
    ("nextRun(1000, 100, 500, null)", {"at": 1000, "missed": 0}),
    ("nextRun(1000, 100, 1200, 1100)", {"at": 1200, "missed": 0}),
    ("nextRun(1000, 100, 1200, 1200)", {"at": 1300, "missed": 0}),
    ("nextRun(0, 60, 601, null)", {"at": 660, "missed": 11}),
])

fix(N + "38", "honour Cache-Control freshness",
r"""
Fix freshnessSeconds(header, shared) used by an HTTP cache.
header is a Cache-Control value (may be undefined); directive names are case insensitive, separated by commas with optional
spaces. Return 0 when there is no-store or no-cache, or when shared is true and there is private.
Otherwise for a shared cache s-maxage wins over max-age; a private cache ignores s-maxage. Return the chosen value when it is a
string of digits (optionally in double quotes), else 0.
""", r"""
function freshnessSeconds(header, shared) {
  const m = /max-age=(\d+)/.exec(header);
  return m ? Number(m[1]) : 0;
}
""", r"""
function freshnessSeconds(header, shared) {
  const d = {};
  for (const part of String(header || '').split(',')) {
    const [name, value = ''] = part.trim().split('=');
    d[name.trim().toLowerCase()] = value.trim().replace(/^"(.*)"$/, '$1');
  }
  if ('no-store' in d || 'no-cache' in d || (shared && 'private' in d)) return 0;
  const value = shared && 's-maxage' in d ? d['s-maxage'] : d['max-age'];
  return /^\d+$/.test(value || '') ? Number(value) : 0;
}
""", [
    ("[freshnessSeconds('public, max-age=60, s-maxage=600', true), freshnessSeconds('public, max-age=60, s-maxage=600', false)]", [600, 60]),
    ("freshnessSeconds('max-age=60, no-store', false)", 0),
    ("[freshnessSeconds('private, max-age=30', true), freshnessSeconds('private, max-age=30', false)]", [0, 30]),
    ("freshnessSeconds('No-Cache, Max-Age=100', false)", 0),
    ("[freshnessSeconds('s-maxage=5', false), freshnessSeconds(undefined, true), freshnessSeconds('max-age=abc', false)]", [0, 0, 0]),
    ("[freshnessSeconds('MAX-AGE=\"15\"', false), freshnessSeconds('max-age=-1', false)]", [15, 0]),
])

fix(N + "39", "apply a replication log in order",
r"""
Fix createReplica() which applies change events that can arrive out of order or twice.
It returns {receive(event), get(key), applied()}. event is {seq, op, key, value}; seq starts at 1 and op is 'set' or 'delete'.
Apply events strictly in seq order: hold later ones until the gap is filled, and ignore any seq already applied or already held
(the first copy wins). receive returns the number of events applied by that call. get returns the value or null.
applied() returns the highest seq applied (0 at first).
""", r"""
function createReplica() {
  const data = new Map();
  let last = 0;
  return {
    receive(event) {
      if (event.op === 'set') data.set(event.key, event.value); else data.delete(event.key);
      last = event.seq;
      return 1;
    },
    get(key) { return data.get(key) || null; },
    applied() { return last; },
  };
}
""", r"""
function createReplica() {
  const data = new Map(), held = new Map();
  let last = 0;
  return {
    receive(event) {
      if (event.seq <= last || held.has(event.seq)) return 0;
      held.set(event.seq, event);
      let count = 0;
      while (held.has(last + 1)) {
        const e = held.get(++last);
        held.delete(last);
        if (e.op === 'set') data.set(e.key, e.value); else data.delete(e.key);
        count++;
      }
      return count;
    },
    get(key) { return data.has(key) ? data.get(key) : null; },
    applied() { return last; },
  };
}
""", [
    ("(()=>{const r=createReplica(); const a=r.receive({seq:2,op:'set',key:'k',value:'new'}); const b=r.receive({seq:1,op:'set',key:'k',value:'old'}); return [a,b,r.get('k'),r.applied()]})()", [0, 2, "new", 2]),
    ("(()=>{const r=createReplica(); r.receive({seq:1,op:'set',key:'k',value:1}); const n=r.receive({seq:1,op:'set',key:'k',value:2}); return [n, r.get('k')]})()", [0, 1]),
    ("(()=>{const r=createReplica(); r.receive({seq:2,op:'delete',key:'k'}); r.receive({seq:2,op:'set',key:'k',value:'dup'}); r.receive({seq:1,op:'set',key:'k',value:'x'}); return r.get('k')})()", None),
    ("(()=>{const r=createReplica(); r.receive({seq:1,op:'set',key:'zero',value:0}); return [r.get('zero'), r.get('none')]})()", [0, None]),
    ("(()=>{const r=createReplica(); r.receive({seq:3,op:'set',key:'c',value:3}); return [r.applied(), r.get('c')]})()", [0, None]),
])

fix(N + "40", "drop dead connections with heartbeats",
r"""
Fix createHeartbeat() which finds sockets that silently disappeared.
It returns {add(id, socket), pong(id), tick(), size()}. On every tick(), for each socket in the order added: if it has not answered
the ping from the previous tick, call socket.terminate() and forget it; otherwise call socket.ping() and wait for a new answer.
A newly added socket counts as answered. pong(id) for an unknown id does nothing.
tick() returns the ids terminated by that call.
""", r"""
function createHeartbeat() {
  const sockets = new Map();
  return {
    add(id, socket) { sockets.set(id, socket); },
    pong(id) {},
    tick() { for (const s of sockets.values()) s.ping(); return []; },
    size() { return sockets.size; },
  };
}
""", r"""
function createHeartbeat() {
  const sockets = new Map();
  return {
    add(id, socket) { sockets.set(id, { socket, alive: true }); },
    pong(id) { const s = sockets.get(id); if (s) s.alive = true; },
    tick() {
      const dead = [];
      for (const [id, s] of sockets) {
        if (!s.alive) { s.socket.terminate(); sockets.delete(id); dead.push(id); continue; }
        s.alive = false;
        s.socket.ping();
      }
      return dead;
    },
    size() { return sockets.size; },
  };
}
""", [
    ("(()=>{const h=createHeartbeat(), s={ping(){},terminate(){}}; h.add('a',s); h.add('b',s); const x=h.tick(); h.pong('a'); return [x, h.tick(), h.size()]})()", [[], ["b"], 1]),
    ("(()=>{let pings=0, kills=0; const h=createHeartbeat(); h.add(1,{ping:()=>pings++, terminate:()=>kills++}); h.tick(); h.tick(); h.tick(); return [pings, kills, h.size()]})()", [1, 1, 0]),
    ("(()=>{const h=createHeartbeat(); h.add('a',{ping(){},terminate(){}}); for(let i=0;i<5;i++){h.tick(); h.pong('a')} return h.size()})()", 1),
    ("(()=>{const h=createHeartbeat(); h.pong('ghost'); return [h.tick(), h.size()]})()", [[], 0]),
    ("(()=>{const h=createHeartbeat(); h.add('a',{ping(){},terminate(){}}); h.tick(); h.add('b',{ping(){},terminate(){}}); return h.tick()})()", ["a"]),
])

fix(N + "41", "evaluate allow and deny policies",
r"""
Fix isAllowed(policies, user, action, resource) for the API authorization layer.
policies is an array of {effect: 'allow' | 'deny', roles: [...], actions: [...], resource}. user is {id, roles}.
A policy applies when it shares a role with the user, its actions contain the action or '*', and its resource pattern matches.
Patterns are '/' separated: '*' matches exactly one segment, a final '**' matches the rest (one or more segments), and ':self'
matches only the user id. Any applying deny wins; otherwise at least one allow is required.
""", r"""
function isAllowed(policies, user, action, resource) {
  const p = policies.find((x) => resource.startsWith(x.resource.replace('*', '')));
  return !!p && p.effect === 'allow';
}
""", r"""
function isAllowed(policies, user, action, resource) {
  const parts = resource.split('/');
  const matches = (pattern) => {
    const want = pattern.split('/');
    const rest = want[want.length - 1] === '**';
    if (rest) want.pop();
    if (rest ? parts.length <= want.length : parts.length !== want.length) return false;
    return want.every((w, i) => w === '*' || (w === ':self' ? parts[i] === String(user.id) : w === parts[i]));
  };
  const applying = policies.filter((p) => p.roles.some((r) => user.roles.includes(r))
    && (p.actions.includes(action) || p.actions.includes('*')) && matches(p.resource));
  return applying.some((p) => p.effect === 'allow') && !applying.some((p) => p.effect === 'deny');
}
""", [
    ("['users/u1/keys','users/u2/keys'].map(r=>isAllowed([{effect:'allow',roles:['any'],actions:['read'],resource:'users/:self/keys'}], {id:'u1',roles:['any']}, 'read', r))", [True, False]),
    ("isAllowed([{effect:'allow',roles:['dev'],actions:['*'],resource:'repos/**'},{effect:'deny',roles:['dev'],actions:['delete'],resource:'repos/prod'}], {id:'u1',roles:['dev']}, 'delete', 'repos/prod')", False),
    ("['a/b','a/b/c','a'].map(r=>isAllowed([{effect:'allow',roles:['r'],actions:['read'],resource:'a/*'}], {id:1,roles:['r']}, 'read', r))", [True, False, False]),
    ("['a/b','a/b/c','a','ab/c'].map(r=>isAllowed([{effect:'allow',roles:['r'],actions:['read'],resource:'a/**'}], {id:1,roles:['r']}, 'read', r))", [True, True, False, False]),
    ("[isAllowed([], {id:1,roles:['r']}, 'read', 'a'), isAllowed([{effect:'allow',roles:['admin'],actions:['read'],resource:'a'}], {id:1,roles:['r']}, 'read', 'a'), isAllowed([{effect:'allow',roles:['r'],actions:['read'],resource:'a'}], {id:1,roles:['r']}, 'write', 'a')]", [False, False, False]),
])

fix(N + "42", "find the slowest endpoints",
r"""
Fix slowestRoutes(requests, top) for a performance report.
requests is an array of {method, path, ms}. Group by 'METHOD route', where route is the path without its query string and with
every all-digit segment or UUID segment replaced by ':id'. For each group compute count and avgMs (rounded to 1 decimal).
Return the top groups by average time, highest first, ties by route name, as {route, count, avgMs}.
""", r"""
function slowestRoutes(requests, top) {
  return requests.sort((a, b) => b.ms - a.ms).slice(0, top)
    .map((r) => ({ route: r.method + ' ' + r.path, count: 1, avgMs: r.ms }));
}
""", r"""
function slowestRoutes(requests, top) {
  const groups = new Map();
  const isId = /^(\d+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i;
  for (const r of requests) {
    const path = r.path.split('?')[0].split('/').map((s) => (isId.test(s) ? ':id' : s)).join('/');
    const key = r.method + ' ' + path;
    const g = groups.get(key) || { total: 0, count: 0 };
    g.total += r.ms;
    g.count++;
    groups.set(key, g);
  }
  return [...groups]
    .map(([route, g]) => ({ route, count: g.count, avgMs: Math.round((g.total / g.count) * 10) / 10 }))
    .sort((a, b) => b.avgMs - a.avgMs || (a.route < b.route ? -1 : 1))
    .slice(0, top);
}
""", [
    ("slowestRoutes([{method:'GET',path:'/u/1?x=2',ms:10},{method:'GET',path:'/u/22',ms:30},{method:'GET',path:'/health',ms:5}], 2)", [{"route": "GET /u/:id", "count": 2, "avgMs": 20}, {"route": "GET /health", "count": 1, "avgMs": 5}]),
    ("slowestRoutes([{method:'GET',path:'/o/123e4567-e89b-12d3-a456-426614174000/items/9',ms:4},{method:'GET',path:'/o/v2',ms:1}], 5).map(g=>g.route)", ["GET /o/:id/items/:id", "GET /o/v2"]),
    ("slowestRoutes([{method:'B',path:'/a',ms:1},{method:'A',path:'/a',ms:1}], 9).map(g=>g.route)", ["A /a", "B /a"]),
    ("slowestRoutes([{method:'GET',path:'/a',ms:1},{method:'GET',path:'/a',ms:1},{method:'GET',path:'/a',ms:2}], 1)[0].avgMs", 1.3),
    ("slowestRoutes([], 3)", []),
])

fix(N + "43", "plan log file rotation",
r"""
Fix rotationPlan(files, base, keep) which renames log files when the current one is full.
files is a directory listing. Rotated files are base + '.' + n with n a positive integer; everything else is left alone.
Return an ordered array of actions that never overwrites a file: ['delete', name] for every rotated file whose number would reach
keep + 1 or more (highest number first), then ['rename', from, to] shifting each remaining one up by one (highest number first),
then ['rename', base, base + '.1'] when base exists. With keep 0, delete the base file instead of renaming it.
""", r"""
function rotationPlan(files, base, keep) {
  return files.filter((f) => f.startsWith(base)).sort().map((f, i) => ['rename', f, base + '.' + (i + 1)]);
}
""", r"""
function rotationPlan(files, base, keep) {
  const numbers = files
    .filter((f) => f.startsWith(base + '.') && /^[1-9]\d*$/.test(f.slice(base.length + 1)))
    .map((f) => Number(f.slice(base.length + 1)))
    .sort((a, b) => b - a);
  const plan = numbers.filter((n) => n >= keep).map((n) => ['delete', base + '.' + n]);
  numbers.filter((n) => n < keep).forEach((n) => plan.push(['rename', base + '.' + n, base + '.' + (n + 1)]));
  if (files.includes(base)) plan.push(keep > 0 ? ['rename', base, base + '.1'] : ['delete', base]);
  return plan;
}
""", [
    ("rotationPlan(['app.log','app.log.1','app.log.2','app.log.3','app.log.bak','db.log'], 'app.log', 3)",
     [["delete", "app.log.3"], ["rename", "app.log.2", "app.log.3"], ["rename", "app.log.1", "app.log.2"], ["rename", "app.log", "app.log.1"]]),
    ("rotationPlan(['a.2','a.10','a.9'], 'a', 10)", [["delete", "a.10"], ["rename", "a.9", "a.10"], ["rename", "a.2", "a.3"]]),
    ("rotationPlan(['a','a.1'], 'a', 0)", [["delete", "a.1"], ["delete", "a"]]),
    ("rotationPlan([], 'a', 3)", []),
    ("rotationPlan(['a','a.01','a.1.gz'], 'a', 2)", [["rename", "a", "a.1"]]),
])

fix(N + "44", "snapshot state without shared references",
r"""
Fix createSnapshotStore() used to back up in-memory state before risky operations.
It returns {save(name, state), restore(name), names()}. A snapshot must be a deep copy: later changes to the saved object, or to a
restored one, must not affect the snapshot. Dates stay Dates, Maps stay Maps and Sets stay Sets.
restore of an unknown name returns null. names() lists snapshot names oldest first; saving an existing name moves it to the end.
""", r"""
function createSnapshotStore() {
  const store = {};
  return {
    save(name, state) { store[name] = { ...state }; },
    restore(name) { return store[name] || null; },
    names() { return Object.keys(store); },
  };
}
""", r"""
function createSnapshotStore() {
  const store = new Map();
  return {
    save(name, state) {
      store.delete(name);
      store.set(name, structuredClone(state));
    },
    restore(name) { return store.has(name) ? structuredClone(store.get(name)) : null; },
    names() { return [...store.keys()]; },
  };
}
""", [
    ("(()=>{const s=createSnapshotStore(), live={user:{tags:['a']}}; s.save('one', live); live.user.tags.push('b'); return s.restore('one')})()", {"user": {"tags": ["a"]}}),
    ("(()=>{const s=createSnapshotStore(); s.save('x',{n:[1]}); s.restore('x').n.push(2); return s.restore('x')})()", {"n": [1]}),
    ("(()=>{const s=createSnapshotStore(); s.save('x',{at:new Date(0), m:new Map([['k',1]]), s:new Set([1])}); const r=s.restore('x'); return [r.at instanceof Date && r.at.getTime(), r.m.get('k'), r.s.has(1)]})()", [0, 1, True]),
    ("(()=>{const s=createSnapshotStore(); s.save('a',{}); s.save('b',{}); s.save('a',{}); return [s.names(), s.restore('zz'), s.restore('constructor')]})()", [["b", "a"], None, None]),
    ("(()=>{const s=createSnapshotStore(); s.save('10',{}); s.save('2',{}); return s.names()})()", ["10", "2"]),
])

fix(N + "45", "keep one leader with expiring leases",
r"""
Fix createLeaderLease(ttlMs, now) so only one instance runs the scheduled jobs.
It returns {acquire(id), release(id), leader()}. A lease expires at the moment now() reaches the last acquire time plus ttlMs.
acquire(id) succeeds when there is no live leader, or id is already the leader (which renews the lease); it returns
{leader: true, term}. Otherwise {leader: false, term}. term is a fencing number that starts at 0 and grows by 1 every time
leadership is newly taken (not on renewal). release(id) ends the lease only when id is the current live leader and returns whether
it did. leader() returns the live leader id or null.
""", r"""
function createLeaderLease(ttlMs, now) {
  let owner = null;
  return {
    acquire(id) {
      if (!owner) owner = id;
      return { leader: owner === id, term: 1 };
    },
    release(id) { owner = null; return true; },
    leader() { return owner; },
  };
}
""", r"""
function createLeaderLease(ttlMs, now) {
  let owner = null, until = 0, term = 0;
  const live = () => (owner !== null && now() < until ? owner : null);
  return {
    acquire(id) {
      const current = live();
      if (current !== null && current !== id) return { leader: false, term };
      if (current === null) { owner = id; term++; }
      until = now() + ttlMs;
      return { leader: true, term };
    },
    release(id) {
      if (live() !== id) return false;
      owner = null;
      return true;
    },
    leader: live,
  };
}
""", [
    ("(()=>{let t=0; const l=createLeaderLease(10,()=>t); const a=l.acquire('a'), b=l.acquire('b'); t=10; return [a, b, l.leader(), l.acquire('b')]})()",
     [{"leader": True, "term": 1}, {"leader": False, "term": 1}, None, {"leader": True, "term": 2}]),
    ("(()=>{let t=0; const l=createLeaderLease(10,()=>t); l.acquire('a'); t=8; const r=l.acquire('a'); t=17; return [r, l.leader()]})()", [{"leader": True, "term": 1}, "a"]),
    ("(()=>{const l=createLeaderLease(10,()=>0); l.acquire('a'); return [l.release('b'), l.leader(), l.release('a'), l.leader()]})()", [False, "a", True, None]),
    ("(()=>{let t=0; const l=createLeaderLease(5,()=>t); l.acquire('a'); t=5; return [l.release('a'), l.acquire('a').term]})()", [False, 2]),
    ("createLeaderLease(5,()=>0).leader()", None),
])

fix(N + "46", "cache DNS answers and rotate addresses",
r"""
Fix createDnsCache(resolve, now) used by an outbound HTTP client.
It returns lookup(host). resolve(host) returns {addresses: [...], ttl} (ttl in seconds) and may throw. now() is in milliseconds.
Host names are case insensitive. While an answer is within its ttl do not resolve again; return its addresses in turn (round robin,
starting with the first; a new answer starts again at its first address). After expiry resolve again; if that throws or returns no
addresses, keep serving the old answer. With no old answer return null.
""", r"""
function createDnsCache(resolve, now) {
  const cache = {};
  return function lookup(host) {
    if (!cache[host]) cache[host] = resolve(host);
    return cache[host].addresses[0];
  };
}
""", r"""
function createDnsCache(resolve, now) {
  const cache = new Map();
  return function lookup(host) {
    const name = host.toLowerCase();
    let entry = cache.get(name);
    if (!entry || now() >= entry.until) {
      try {
        const answer = resolve(name);
        if (answer.addresses.length) {
          entry = { addresses: answer.addresses, until: now() + answer.ttl * 1000, turn: 0 };
          cache.set(name, entry);
        }
      } catch (err) { /* keep the stale answer */ }
    }
    return entry ? entry.addresses[entry.turn++ % entry.addresses.length] : null;
  };
}
""", [
    ("(()=>{let n=0; const look=createDnsCache(()=>{n++; return {addresses:['10.0.0.1','10.0.0.2'],ttl:60}}, ()=>0); return [look('a.test'), look('A.TEST'), look('a.test'), n]})()", ["10.0.0.1", "10.0.0.2", "10.0.0.1", 1]),
    ("(()=>{let t=0,n=0; const look=createDnsCache(()=>({addresses:['ip'+(++n)],ttl:1}), ()=>t); const a=look('h'); t=999; const b=look('h'); t=1000; return [a, b, look('h')]})()", ["ip1", "ip1", "ip2"]),
    (E("let t=0,n=0; const look=createDnsCache(()=>{if(n++) throw new Error('SERVFAIL'); return {addresses:['x'],ttl:1}}, ()=>t); look('h'); t=5000; return look('h')"), "x"),
    (E("return createDnsCache(()=>{throw new Error('NXDOMAIN')}, ()=>0)('nope')"), None),
    (E("return createDnsCache(()=>({addresses:[],ttl:60}), ()=>0)('empty')"), None),
])

fix(N + "47", "plan the parts of a multipart upload",
r"""
Fix planParts(size, partSize, maxParts) for uploading a large object to storage.
All numbers are bytes (or a count for maxParts). The part size starts at partSize but is never below 5242880 (5 MiB). If that
needs more than maxParts parts, raise it to the smallest whole number of MiB (1048576) that fits in maxParts.
Return an array of {part, start, end}: part numbers from 1, end exclusive, covering exactly 0..size; only the last part may be
smaller. A size of 0 returns one empty part.
""", r"""
function planParts(size, partSize, maxParts) {
  const parts = [];
  for (let start = 0; start < size; start += partSize) parts.push({ part: parts.length, start, end: start + partSize });
  return parts;
}
""", r"""
function planParts(size, partSize, maxParts) {
  const MiB = 1048576;
  let step = Math.max(partSize, 5 * MiB);
  if (Math.ceil(size / step) > maxParts) step = Math.ceil(size / maxParts / MiB) * MiB;
  const parts = [];
  for (let start = 0; start < size || !parts.length; start += step) {
    parts.push({ part: parts.length + 1, start, end: Math.min(size, start + step) });
  }
  return parts;
}
""", [
    ("planParts(12582912, 5242880, 10000)", [{"part": 1, "start": 0, "end": 5242880}, {"part": 2, "start": 5242880, "end": 10485760}, {"part": 3, "start": 10485760, "end": 12582912}]),
    ("planParts(100, 10, 10)", [{"part": 1, "start": 0, "end": 100}]),
    ("planParts(0, 5242880, 10)", [{"part": 1, "start": 0, "end": 0}]),
    ("(()=>{const p=planParts(104857600, 5242880, 3); return [p.length, p[0].end, p[2].end]})()", [3, 35651584, 104857600]),
    ("planParts(10485760, 1, 10000).length", 2),
])

fix(N + "48", "lock out repeated failed logins",
r"""
Fix createLoginGuard(maxFailures, windowMs, lockMs, now) to slow down password guessing.
It returns {check(user), fail(user), succeed(user)}. User names are compared ignoring case and surrounding spaces.
When a user collects maxFailures failures within windowMs (a failure windowMs old or older no longer counts), the account is locked
for lockMs from that failure. check returns {allowed, retryInMs}: while locked {allowed: false, retryInMs: time left}, otherwise
{allowed: true, retryInMs: 0}. Failures reported while locked do not extend the lock. succeed clears the user's failures.
After a lock ends counting starts from zero.
""", r"""
function createLoginGuard(maxFailures, windowMs, lockMs, now) {
  let failures = 0;
  return {
    check(user) { return { allowed: failures < maxFailures, retryInMs: 0 }; },
    fail(user) { failures++; },
    succeed(user) {},
  };
}
""", r"""
function createLoginGuard(maxFailures, windowMs, lockMs, now) {
  const users = new Map();
  const state = (user) => {
    const key = user.trim().toLowerCase();
    let s = users.get(key);
    if (!s) users.set(key, (s = { failures: [], until: 0 }));
    return s;
  };
  return {
    check(user) {
      const left = state(user).until - now();
      return left > 0 ? { allowed: false, retryInMs: left } : { allowed: true, retryInMs: 0 };
    },
    fail(user) {
      const s = state(user), t = now();
      if (t < s.until) return;
      s.failures = s.failures.filter((at) => t - at < windowMs);
      s.failures.push(t);
      if (s.failures.length >= maxFailures) { s.until = t + lockMs; s.failures = []; }
    },
    succeed(user) { state(user).failures = []; },
  };
}
""", [
    ("(()=>{let t=0; const g=createLoginGuard(3,1000,5000,()=>t); g.fail('bob'); g.fail(' Bob '); g.fail('BOB'); t=1000; return [g.check('bob'), g.check('amy')]})()", [{"allowed": False, "retryInMs": 4000}, {"allowed": True, "retryInMs": 0}]),
    ("(()=>{let t=0; const g=createLoginGuard(2,100,500,()=>t); g.fail('a'); t=100; g.fail('a'); return g.check('a').allowed})()", True),
    ("(()=>{let t=0; const g=createLoginGuard(1,100,500,()=>t); g.fail('a'); t=400; g.fail('a'); t=500; return g.check('a')})()", {"allowed": True, "retryInMs": 0}),
    ("(()=>{const g=createLoginGuard(2,100,500,()=>0); g.fail('a'); g.succeed('a'); g.fail('a'); return g.check('a').allowed})()", True),
    ("(()=>{let t=0; const g=createLoginGuard(2,10000,100,()=>t); g.fail('a'); g.fail('a'); t=100; g.fail('a'); return g.check('a').allowed})()", True),
])

fix(N + "49", "never overlap runs of a scheduled job",
r"""
Fix createJobRunner(job) driven by a timer, where a slow run must not pile up.
job(done) starts work and calls done(err) when finished (maybe immediately). It returns {trigger(), stats()}.
trigger() while idle starts the job and returns 'started'. While a run is active it returns 'queued', and any number of such
triggers cause exactly one follow-up run, started when the current one finishes. A job that fails, throws synchronously or calls
done twice must not wedge or double start the runner. stats() returns {runs, failures, running}.
""", r"""
function createJobRunner(job) {
  let runs = 0;
  return {
    trigger() { runs++; job(() => {}); return 'started'; },
    stats() { return { runs, failures: 0, running: false }; },
  };
}
""", r"""
function createJobRunner(job) {
  let running = false, queued = false, runs = 0, failures = 0;
  const start = () => {
    running = true;
    runs++;
    let finished = false;
    const done = (err) => {
      if (finished) return;
      finished = true;
      running = false;
      if (err) failures++;
      if (queued) { queued = false; start(); }
    };
    try { job(done); } catch (err) { done(err); }
  };
  return {
    trigger() {
      if (running) { queued = true; return 'queued'; }
      start();
      return 'started';
    },
    stats() { return { runs, failures, running }; },
  };
}
""", [
    ("(()=>{const q=[]; const r=createJobRunner(done=>q.push(done)); const a=[r.trigger(), r.trigger(), r.trigger()]; q[0](); const mid=r.stats(); q[1](); return [a, mid.runs, r.stats()]})()", [["started", "queued", "queued"], 2, {"runs": 2, "failures": 0, "running": False}]),
    ("(()=>{const r=createJobRunner(()=>{throw new Error('x')}); r.trigger(); r.trigger(); return r.stats()})()", {"runs": 2, "failures": 2, "running": False}),
    ("(()=>{const r=createJobRunner(done=>done(new Error('y'))); r.trigger(); return r.stats()})()", {"runs": 1, "failures": 1, "running": False}),
    ("(()=>{const q=[]; const r=createJobRunner(done=>q.push(done)); r.trigger(); r.trigger(); q[0](); q[0](); return r.stats()})()", {"runs": 2, "failures": 0, "running": True}),
    ("(()=>{const r=createJobRunner(done=>done()); return [r.trigger(), r.trigger(), r.stats().runs]})()", ["started", "started", 2]),
])

fix(N + "50", "build cache keys that never mix users",
r"""
Fix cacheKey(req, vary) for a response cache.
req is {method, path, query, headers}; query is the raw query string without '?', headers have lowercase names. vary lists header
names (any case) that change the response. Return null for methods other than GET and HEAD, and for a request with an
authorization or cookie header that vary does not list (never share a private response).
Otherwise return JSON.stringify([method, path, params, headers]) where params are the query pairs split on '&', empty ones dropped,
sorted as strings, and headers are [lowercase name, value or null] pairs sorted by name.
""", r"""
function cacheKey(req, vary) {
  return req.path;
}
""", r"""
function cacheKey(req, vary) {
  if (req.method !== 'GET' && req.method !== 'HEAD') return null;
  const names = vary.map((n) => n.toLowerCase()).sort();
  if (['authorization', 'cookie'].some((h) => req.headers[h] !== undefined && !names.includes(h))) return null;
  const params = req.query.split('&').filter(Boolean).sort();
  const headers = names.map((n) => [n, req.headers[n] === undefined ? null : req.headers[n]]);
  return JSON.stringify([req.method, req.path, params, headers]);
}
""", [
    ("cacheKey({method:'GET',path:'/p',query:'b=2&a=1&',headers:{'accept':'json'}}, ['Accept'])", "[\"GET\",\"/p\",[\"a=1\",\"b=2\"],[[\"accept\",\"json\"]]]"),
    ("cacheKey({method:'POST',path:'/p',query:'',headers:{}}, [])", None),
    ("[cacheKey({method:'GET',path:'/me',query:'',headers:{authorization:'t1'}}, []), cacheKey({method:'GET',path:'/me',query:'',headers:{cookie:'s=1'}}, ['Authorization'])]", [None, None]),
    ("cacheKey({method:'GET',path:'/me',query:'',headers:{authorization:'t1'}}, ['Authorization']) === cacheKey({method:'GET',path:'/me',query:'',headers:{authorization:'t2'}}, ['Authorization'])", False),
    ("cacheKey({method:'HEAD',path:'/p',query:'',headers:{}}, ['x-b','X-A'])", "[\"HEAD\",\"/p\",[],[[\"x-a\",null],[\"x-b\",null]]]"),
])
