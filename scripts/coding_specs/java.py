"""Java-ecosystem coding tasks (written in JavaScript) for scripts/build_coding_labs.py."""
import re

LABS = []


def lab(slug, title, task, ref, cases):
    """The first function in ref is the one the learner writes."""
    fn, args = re.search(r"function (\w+)\((.*?)\)", ref).groups()
    LABS.append({"slug": "academy-java-" + slug, "title": title, "task": task.strip(), "fn": fn,
                 "starter": f"function {fn}({args}) {{\n  // TODO\n}}\n", "ref": ref.strip() + "\n",
                 "cases": [list(c) for c in cases]})


def err(call):
    """Expression yielding the thrown error message, or 'no error'."""
    return "(()=>{try{%s;return 'no error';}catch(e){return e.message;}})()" % call


# ---------------------------------------------------------------- Harden / security-jdbc

lab("016-security-jdbc-2", "JDBC: escape user text for a LIKE pattern", r"""
Implement escapeLike(term) that makes user input safe to embed in a SQL LIKE pattern using backslash as the escape character.
Put a backslash before every backslash, percent sign and underscore; leave all other characters unchanged (quotes are
handled by the bound parameter). Then wrap the result in % on both sides for a "contains" search.
An empty string, null or undefined must throw Error('empty search term') so a blank box never matches every row.
""", r"""
function escapeLike(term) {
  if (term === null || term === undefined || term === '') throw new Error('empty search term');
  return '%' + String(term).replace(/[\\%_]/g, c => '\\' + c) + '%';
}
""", [
    ("escapeLike('50%_off')", r"'%50\\%\\_off%'"),
    ("escapeLike('smith')", "'%smith%'"),
    (r"escapeLike('a\\b')", r"'%a\\\\b%'"),
    ("escapeLike(\"o'hara\")", "\"%o'hara%\""),
    ("escapeLike('%%')", r"'%\\%\\%%'"),
    (err("escapeLike('')"), "'empty search term'"),
    (err("escapeLike(null)"), "'empty search term'"),
])

lab("026-security-jdbc-3", "JDBC: build a parameterised IN clause", r"""
Implement inClause(column, values) returning {sql, params} for a PreparedStatement.
sql is "column IN (?, ?, ?)" with one ? per value and params is a copy of values in the same order.
column must be a plain identifier, optionally qualified once (letters, digits, underscore, not starting with a digit, at most
one dot), otherwise throw Error('invalid column'). values must be an array; for an empty array return {sql: '1 = 0', params: []}
(IN () is a syntax error). More than 1000 values throws Error('too many values').
""", r"""
function inClause(column, values) {
  const id = '[A-Za-z_][A-Za-z0-9_]*';
  if (!new RegExp('^' + id + '(\\.' + id + ')?$').test(column)) throw new Error('invalid column');
  if (values.length === 0) return { sql: '1 = 0', params: [] };
  if (values.length > 1000) throw new Error('too many values');
  return { sql: column + ' IN (' + values.map(() => '?').join(', ') + ')', params: values.slice() };
}
""", [
    ("inClause('id', [1, 2, 3])", "{sql: 'id IN (?, ?, ?)', params: [1, 2, 3]}"),
    ("inClause('u.status', [\"x' OR 1=1 --\"])", "{sql: 'u.status IN (?)', params: [\"x' OR 1=1 --\"]}"),
    ("inClause('id', [])", "{sql: '1 = 0', params: []}"),
    (err("inClause('id; DROP TABLE t', [1])"), "'invalid column'"),
    (err("inClause('a.b.c', [1])"), "'invalid column'"),
    (err("inClause('1id', [1])"), "'invalid column'"),
    (err("inClause('id', Array(1001).fill(1))"), "'too many values'"),
    ("inClause('id', Array(1000).fill(7)).params.length", "1000"),
])

lab("036-security-jdbc-4", "JDBC: whitelist a dynamic ORDER BY", r"""
Implement orderByClause(sort, allowed) for a sort parameter that cannot be bound with ?.
sort is a comma-separated string such as "name,-created": a leading - means DESC, otherwise ASC. allowed is an object mapping
public field names to real column names. Return "ORDER BY col ASC, col2 DESC" using the mapped columns.
Trim spaces around each item and skip empty items. If a field appears twice only its first occurrence counts.
A field that is not an own property of allowed throws Error('unknown sort field: <field>').
If sort is missing or has no items, return ''.
""", r"""
function orderByClause(sort, allowed) {
  const seen = new Set();
  const parts = [];
  for (const raw of String(sort || '').split(',')) {
    let item = raw.trim();
    if (!item) continue;
    const desc = item[0] === '-';
    if (desc) item = item.slice(1);
    if (!Object.prototype.hasOwnProperty.call(allowed, item)) throw new Error('unknown sort field: ' + item);
    if (seen.has(item)) continue;
    seen.add(item);
    parts.push(allowed[item] + (desc ? ' DESC' : ' ASC'));
  }
  return parts.length ? 'ORDER BY ' + parts.join(', ') : '';
}
""", [
    ("orderByClause('name,-created', {name: 'full_name', created: 'created_at'})", "'ORDER BY full_name ASC, created_at DESC'"),
    ("orderByClause(' -id , ,id', {id: 'u.id'})", "'ORDER BY u.id DESC'"),
    ("orderByClause('', {id: 'id'})", "''"),
    ("orderByClause(undefined, {id: 'id'})", "''"),
    (err("orderByClause('password', {id: 'id'})"), "'unknown sort field: password'"),
    (err("orderByClause('constructor', {id: 'id'})"), "'unknown sort field: constructor'"),
    (err("orderByClause('id desc; drop table t', {id: 'id'})"), "'unknown sort field: id desc; drop table t'"),
])

lab("046-security-jdbc-5", "JDBC: turn named parameters into placeholders", r"""
Implement toPositional(sql, params), a small NamedParameterJdbcTemplate.
Replace every :name (name starts with a letter or underscore, then letters, digits, underscores) with ? and return
{sql, args} where args holds params[name] in order of appearance (a name used twice is added twice).
Text inside single-quoted SQL literals is left untouched ('' is an escaped quote inside a literal), and the PostgreSQL cast
operator :: is not a parameter. A name that is not an own property of params throws Error('missing parameter: <name>').
""", r"""
function toPositional(sql, params) {
  const args = [];
  const out = sql.replace(/'(?:[^']|'')*'|::|:([A-Za-z_]\w*)/g, (match, name) => {
    if (!name) return match;
    if (!Object.prototype.hasOwnProperty.call(params, name)) throw new Error('missing parameter: ' + name);
    args.push(params[name]);
    return '?';
  });
  return { sql: out, args };
}
""", [
    ("toPositional('SELECT * FROM u WHERE id = :id', {id: 7})", "{sql: 'SELECT * FROM u WHERE id = ?', args: [7]}"),
    ("toPositional('a = :x OR b = :x AND c = :y', {x: 1, y: null})", "{sql: 'a = ? OR b = ? AND c = ?', args: [1, 1, null]}"),
    ("toPositional(\"note = 'at :noon' AND id = :id\", {id: 2})", "{sql: \"note = 'at :noon' AND id = ?\", args: [2]}"),
    ("toPositional(\"v = 'it''s :x' AND k = :k\", {k: 3})", "{sql: \"v = 'it''s :x' AND k = ?\", args: [3]}"),
    ("toPositional('SELECT ts::date FROM t WHERE d = :d::date', {d: 'x'})", "{sql: 'SELECT ts::date FROM t WHERE d = ?::date', args: ['x']}"),
    (err("toPositional('id = :id', {})"), "'missing parameter: id'"),
])

lab("056-security-jdbc-6", "JDBC: redact credentials from a connection URL", r"""
Implement redactJdbcUrl(url) so a JDBC URL can be written to logs.
Replace secrets with ****:
1. the password in user:password@ directly after // (keep the user name);
2. the value of any parameter whose name, ignoring case, is password, pwd, secret, token or sslpassword. Parameters start
   after ?, & or ; and end before the next & or ; (or the end of the string).
Everything else is returned unchanged. A string that does not start with "jdbc:" throws Error('not a jdbc url').
""", r"""
function redactJdbcUrl(url) {
  if (!url.startsWith('jdbc:')) throw new Error('not a jdbc url');
  return url
    .replace(/(\/\/[^/:@?;]+:)[^/?;]*@/, '$1****@')
    .replace(/([?&;](?:password|pwd|secret|token|sslpassword)=)[^&;]*/gi, '$1****');
}
""", [
    ("redactJdbcUrl('jdbc:postgresql://db:5432/app?user=svc&password=hunter2&ssl=true')", "'jdbc:postgresql://db:5432/app?user=svc&password=****&ssl=true'"),
    ("redactJdbcUrl('jdbc:mysql://root:s3cr3t@db/shop')", "'jdbc:mysql://root:****@db/shop'"),
    ("redactJdbcUrl('jdbc:sqlserver://h:1433;databaseName=x;Password=Pa55;encrypt=true')", "'jdbc:sqlserver://h:1433;databaseName=x;Password=****;encrypt=true'"),
    ("redactJdbcUrl('jdbc:postgresql://h/d?PWD=a&token=b&sslpassword=c')", "'jdbc:postgresql://h/d?PWD=****&token=****&sslpassword=****'"),
    ("redactJdbcUrl('jdbc:postgresql://db:5432/app')", "'jdbc:postgresql://db:5432/app'"),
    ("redactJdbcUrl('jdbc:mysql://a:p@ss@db/x')", "'jdbc:mysql://a:****@db/x'"),
    (err("redactJdbcUrl('http://x')"), "'not a jdbc url'"),
])

lab("066-security-jdbc-7", "JDBC: force verified TLS on a PostgreSQL URL", r"""
Implement requireSsl(url) for a PostgreSQL JDBC URL.
The result must contain exactly one sslmode parameter with the value verify-full, placed last. Remove every existing sslmode
and ssl parameter and any sslfactory parameter (they can disable certificate checks); names are compared ignoring case.
Keep all other parameters in their original order, joined with &, and drop empty ones.
A URL that does not start with "jdbc:postgresql://" throws Error('not a postgresql url').
""", r"""
function requireSsl(url) {
  if (!url.startsWith('jdbc:postgresql://')) throw new Error('not a postgresql url');
  const q = url.indexOf('?');
  const base = q < 0 ? url : url.slice(0, q);
  const kept = (q < 0 ? '' : url.slice(q + 1)).split('&')
    .filter(p => p && !['ssl', 'sslmode', 'sslfactory'].includes(p.split('=')[0].toLowerCase()));
  return base + '?' + kept.concat('sslmode=verify-full').join('&');
}
""", [
    ("requireSsl('jdbc:postgresql://db/app?sslmode=disable&user=a')", "'jdbc:postgresql://db/app?user=a&sslmode=verify-full'"),
    ("requireSsl('jdbc:postgresql://db/app')", "'jdbc:postgresql://db/app?sslmode=verify-full'"),
    ("requireSsl('jdbc:postgresql://db/app?SSL=false&sslfactory=org.postgresql.ssl.NonValidatingFactory')", "'jdbc:postgresql://db/app?sslmode=verify-full'"),
    ("requireSsl('jdbc:postgresql://db/app?a=1&&sslmode=require&b=2&sslMode=allow')", "'jdbc:postgresql://db/app?a=1&b=2&sslmode=verify-full'"),
    ("requireSsl('jdbc:postgresql://db/app?sslrootcert=/ca.pem')", "'jdbc:postgresql://db/app?sslrootcert=/ca.pem&sslmode=verify-full'"),
    (err("requireSsl('jdbc:mysql://db/app')"), "'not a postgresql url'"),
])

lab("076-security-jdbc-8", "JDBC: check placeholder count before execute", r"""
Implement countPlaceholders(sql) returning how many ? bind markers a PreparedStatement would see.
A ? does not count inside a single-quoted literal ('' escapes a quote), inside a double-quoted identifier, inside a line
comment (-- up to end of line) or inside a block comment (/* ... */). Quotes or comment openers that appear inside another of
these regions are ordinary text. An unterminated literal, identifier or block comment throws Error('unterminated');
a line comment may end at the end of the string.
""", r"""
function countPlaceholders(sql) {
  let count = 0;
  let i = 0;
  while (i < sql.length) {
    const c = sql[i];
    if (c === "'" || c === '"') {
      const end = sql.indexOf(c, i + 1);
      if (end < 0) throw new Error('unterminated');
      i = end + 1;
    } else if (sql.startsWith('--', i)) {
      const end = sql.indexOf('\n', i);
      i = end < 0 ? sql.length : end + 1;
    } else if (sql.startsWith('/*', i)) {
      const end = sql.indexOf('*/', i + 2);
      if (end < 0) throw new Error('unterminated');
      i = end + 2;
    } else {
      if (c === '?') count += 1;
      i += 1;
    }
  }
  return count;
}
""", [
    ("countPlaceholders('SELECT * FROM t WHERE a = ? AND b = ?')", "2"),
    ("countPlaceholders(\"a = '?' AND b = ? AND c = 'it''s ?'\")", "1"),
    ("countPlaceholders('SELECT \"odd?col\" FROM t WHERE x = ?')", "1"),
    (r"countPlaceholders('a = ? -- why?\nAND b = ?')", "2"),
    ("countPlaceholders('/* ? \\' */ a = ?')", "1"),
    (r"""countPlaceholders("x = '--' AND y = ? -- don't ?")""", "1"),
    (err(r"""countPlaceholders("a = 'oops ?")"""), "'unterminated'"),
    (err("countPlaceholders('a = ? /* open')"), "'unterminated'"),
])

lab("086-security-jdbc-9", "JDBC: safe UPDATE statement builder", r"""
Implement buildUpdate(table, changes, where) returning {sql, params} for a PreparedStatement.
changes and where are plain objects of column to value; the sql is "UPDATE t SET a = ?, b = ? WHERE c = ? AND d = ?" with
columns in object key order, and params holds the SET values then the WHERE values. A null in where becomes "col IS NULL"
and adds no parameter (a null in changes is bound normally).
The table and every column must match [A-Za-z_][A-Za-z0-9_]*, otherwise throw Error('invalid identifier').
Empty changes throws Error('nothing to update'). Empty or missing where throws Error('refusing unbounded update').
""", r"""
function buildUpdate(table, changes, where) {
  const ident = name => {
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) throw new Error('invalid identifier');
    return name;
  };
  const sets = Object.keys(changes);
  if (!sets.length) throw new Error('nothing to update');
  const conds = Object.keys(where || {});
  if (!conds.length) throw new Error('refusing unbounded update');
  const params = sets.map(k => changes[k]);
  const clauses = conds.map(k => {
    if (where[k] === null) return ident(k) + ' IS NULL';
    params.push(where[k]);
    return ident(k) + ' = ?';
  });
  return { sql: 'UPDATE ' + ident(table) + ' SET ' + sets.map(k => ident(k) + ' = ?').join(', ') + ' WHERE ' + clauses.join(' AND '), params };
}
""", [
    ("buildUpdate('users', {name: 'Ann', active: false}, {id: 5})", "{sql: 'UPDATE users SET name = ?, active = ? WHERE id = ?', params: ['Ann', false, 5]}"),
    ("buildUpdate('t', {a: null}, {deleted_at: null, tenant: 'x'})", "{sql: 'UPDATE t SET a = ? WHERE deleted_at IS NULL AND tenant = ?', params: [null, 'x']}"),
    (err("buildUpdate('t', {a: 1}, {})"), "'refusing unbounded update'"),
    (err("buildUpdate('t', {a: 1})"), "'refusing unbounded update'"),
    (err("buildUpdate('t', {}, {id: 1})"), "'nothing to update'"),
    (err("buildUpdate('t', {'a = 1, admin': true}, {id: 1})"), "'invalid identifier'"),
    (err("buildUpdate('t; --', {a: 1}, {id: 1})"), "'invalid identifier'"),
    (err("buildUpdate('t', {a: 1}, {'1=1 OR id': 1})"), "'invalid identifier'"),
])

lab("096-security-jdbc-10", "JDBC: audit database grants for an app account", r"""
Implement auditGrants(statements) that reviews the GRANT statements given to an application database user.
Each string looks like "GRANT <privileges> ON <object> TO <role>" (any letter case, optional trailing ; and options).
Return an array of findings in input order, each {line, issue} where line is the 1-based position. For one statement report,
in this order, every issue that applies:
'all privileges' (the privilege list contains ALL), 'ddl privilege' (contains DROP, ALTER, CREATE or TRUNCATE),
'wildcard object' (the object contains *), 'public role' (the role is PUBLIC), 'grant option' (contains WITH GRANT OPTION).
Privileges are comma separated; statements that are not GRANTs are ignored.
""", r"""
function auditGrants(statements) {
  const findings = [];
  statements.forEach((text, i) => {
    const m = /^\s*GRANT\s+(.+?)\s+ON\s+(.+?)\s+TO\s+([^\s;]+)/i.exec(text);
    if (!m) return;
    const privs = m[1].split(',').map(p => p.trim().toUpperCase().split(/\s+/)[0]);
    const add = issue => findings.push({ line: i + 1, issue });
    if (privs.includes('ALL')) add('all privileges');
    if (privs.some(p => ['DROP', 'ALTER', 'CREATE', 'TRUNCATE'].includes(p))) add('ddl privilege');
    if (m[2].includes('*')) add('wildcard object');
    if (m[3].toUpperCase() === 'PUBLIC') add('public role');
    if (/\bWITH\s+GRANT\s+OPTION\b/i.test(text)) add('grant option');
  });
  return findings;
}
""", [
    ("auditGrants(['GRANT ALL PRIVILEGES ON *.* TO app WITH GRANT OPTION'])", "[{line: 1, issue: 'all privileges'}, {line: 1, issue: 'wildcard object'}, {line: 1, issue: 'grant option'}]"),
    ("auditGrants(['GRANT SELECT, INSERT ON shop.orders TO app;'])", "[]"),
    ("auditGrants(['REVOKE ALL ON t FROM app', 'grant select, drop on t to app'])", "[{line: 2, issue: 'ddl privilege'}]"),
    ("auditGrants(['GRANT SELECT ON TABLE users TO PUBLIC;'])", "[{line: 1, issue: 'public role'}]"),
    ("auditGrants(['GRANT SELECT ON created_drop TO alter_user'])", "[]"),
    ("auditGrants(['GRANT TRUNCATE ON shop.* TO public'])", "[{line: 1, issue: 'ddl privilege'}, {line: 1, issue: 'wildcard object'}, {line: 1, issue: 'public role'}]"),
    ("auditGrants([])", "[]"),
])

# ---------------------------------------------------------------- Project / integration-packaging

lab("020-integration-packaging-2", "Packaging: split a JAR file name", r"""
Implement parseJarName(file) returning {artifact, version, classifier} for names like artifact-version[-classifier].jar.
The version starts at the first hyphen that is followed by a digit; everything before it is the artifact (which may contain
hyphens). The version is digits and dots, optionally followed by one qualifier among -SNAPSHOT, -RELEASE, -M<n> or -RC<n>.
Whatever follows (after a hyphen) is the classifier, or null if there is none.
Return null if the name does not end in .jar or does not match this shape.
""", r"""
function parseJarName(file) {
  const m = /^(.+?)-(\d+(?:\.\d+)*(?:-(?:SNAPSHOT|RELEASE|M\d+|RC\d+))?)(?:-([A-Za-z][\w.-]*))?\.jar$/.exec(file);
  return m ? { artifact: m[1], version: m[2], classifier: m[3] || null } : null;
}
""", [
    ("parseJarName('commons-lang3-3.12.0.jar')", "{artifact: 'commons-lang3', version: '3.12.0', classifier: null}"),
    ("parseJarName('app-1.0-SNAPSHOT-sources.jar')", "{artifact: 'app', version: '1.0-SNAPSHOT', classifier: 'sources'}"),
    ("parseJarName('netty-transport-native-epoll-4.1.100-linux-x86_64.jar')", "{artifact: 'netty-transport-native-epoll', version: '4.1.100', classifier: 'linux-x86_64'}"),
    ("parseJarName('spring-core-6.0.0-RC2.jar')", "{artifact: 'spring-core', version: '6.0.0-RC2', classifier: null}"),
    ("parseJarName('tools.jar')", "null"),
    ("parseJarName('lib-2.0.war')", "null"),
    ("parseJarName('log4j-1.2-api-2.20.0.jar')", "{artifact: 'log4j', version: '1.2', classifier: 'api-2.20.0'}"),
])

lab("030-integration-packaging-3", "Packaging: write a manifest with 72-byte lines", r"""
Implement formatManifest(attributes) that renders a JAR MANIFEST.MF main section from an object (ASCII values).
The first line is always "Manifest-Version: 1.0"; a Manifest-Version key in the input is ignored. Then one "Name: value"
header per key in object order. No line may exceed 72 characters: cut a longer header after 72 characters and put the rest on
continuation lines that start with one space (the space counts towards the 72).
End every line with \r\n and add one more \r\n after the last line. A value containing \r or \n throws Error('invalid value').
""", r"""
function formatManifest(attributes) {
  const lines = ['Manifest-Version: 1.0'];
  for (const [name, value] of Object.entries(attributes)) {
    if (name === 'Manifest-Version') continue;
    if (/[\r\n]/.test(value)) throw new Error('invalid value');
    let header = name + ': ' + value;
    lines.push(header.slice(0, 72));
    header = header.slice(72);
    while (header) {
      lines.push(' ' + header.slice(0, 71));
      header = header.slice(71);
    }
  }
  return lines.join('\r\n') + '\r\n\r\n';
}
""", [
    ("formatManifest({'Main-Class': 'com.acme.App'})", r"'Manifest-Version: 1.0\r\nMain-Class: com.acme.App\r\n\r\n'"),
    ("formatManifest({})", r"'Manifest-Version: 1.0\r\n\r\n'"),
    ("formatManifest({'Manifest-Version': '9', A: 'b'})", r"'Manifest-Version: 1.0\r\nA: b\r\n\r\n'"),
    (r"formatManifest({K: 'x'.repeat(69)}).split('\r\n').map(l => l.length)", "[21, 72, 0, 0]"),
    (r"formatManifest({K: 'x'.repeat(70)}).split('\r\n').map(l => l.length)", "[21, 72, 2, 0, 0]"),
    (r"formatManifest({'Class-Path': 'a'.repeat(200)}).split('\r\n').map(l => l.length)", "[21, 72, 72, 70, 0, 0]"),
    (err(r"formatManifest({A: 'x\ny'})"), "'invalid value'"),
])

lab("040-integration-packaging-4", "Packaging: read a JAR manifest", r"""
Implement parseManifest(text) returning {main, sections} from MANIFEST.MF content.
Lines end with \n or \r\n. A line starting with a single space continues the previous header value (remove that one space
and append). A blank line ends a section; extra blank lines are ignored. Each header is "Name: value".
main is an object of the first section's headers. sections is an object keyed by each later section's Name header, whose value
is that section's other headers. A header line without ": " that is not a continuation throws Error('bad line <n>') with the
1-based line number.
""", r"""
function parseManifest(text) {
  const blocks = [];
  let current = null;
  let last = null;
  text.split(/\r?\n/).forEach((line, i) => {
    if (line === '') { current = null; last = null; return; }
    if (line[0] === ' ' && last !== null) { current[last] += line.slice(1); return; }
    const at = line.indexOf(': ');
    if (at < 1) throw new Error('bad line ' + (i + 1));
    if (!current) { current = {}; blocks.push(current); }
    last = line.slice(0, at);
    current[last] = line.slice(at + 2);
  });
  const sections = {};
  for (const block of blocks.slice(1)) {
    const { Name, ...rest } = block;
    sections[Name] = rest;
  }
  return { main: blocks[0] || {}, sections };
}
""", [
    (r"parseManifest('Manifest-Version: 1.0\nMain-Class: a.B\n')", "{main: {'Manifest-Version': '1.0', 'Main-Class': 'a.B'}, sections: {}}"),
    (r"parseManifest('Class-Path: lib/a.jar li\r\n b/b.jar\r\n\r\n').main", "{'Class-Path': 'lib/a.jar lib/b.jar'}"),
    (r"parseManifest('V: 1\n\nName: com/x/\nSealed: true\n\n\nName: com/y/\nSealed: false\n').sections", "{'com/x/': {Sealed: 'true'}, 'com/y/': {Sealed: 'false'}}"),
    (r"parseManifest('K: a: b\n').main", "{K: 'a: b'}"),
    ("parseManifest('')", "{main: {}, sections: {}}"),
    (err(r"parseManifest('V: 1\ngarbage\n')"), "'bad line 2'"),
])

lab("050-integration-packaging-5", "Packaging: Maven repository path of an artifact", r"""
Implement repositoryPath(coord) returning the path of an artifact relative to a Maven repository root.
coord is {groupId, artifactId, version, classifier?, packaging?}. The path is
group/with/slashes/artifactId/dirVersion/artifactId-version[-classifier].ext
packaging defaults to jar; maven-plugin, ejb and bundle are stored with extension jar; other values are used as the extension.
For a timestamped snapshot version such as 1.2-20240102.030405-7 the directory is 1.2-SNAPSHOT while the file name keeps the
timestamped version. If groupId, artifactId or version is missing throw Error('incomplete coordinates').
""", r"""
function repositoryPath(coord) {
  const { groupId, artifactId, version, classifier, packaging = 'jar' } = coord;
  if (!groupId || !artifactId || !version) throw new Error('incomplete coordinates');
  const ext = ['maven-plugin', 'ejb', 'bundle'].includes(packaging) ? 'jar' : packaging;
  const dir = version.replace(/-\d{8}\.\d{6}-\d+$/, '-SNAPSHOT');
  const file = artifactId + '-' + version + (classifier ? '-' + classifier : '') + '.' + ext;
  return [...groupId.split('.'), artifactId, dir, file].join('/');
}
""", [
    ("repositoryPath({groupId: 'org.apache.commons', artifactId: 'commons-io', version: '2.15.0'})", "'org/apache/commons/commons-io/2.15.0/commons-io-2.15.0.jar'"),
    ("repositoryPath({groupId: 'com.acme', artifactId: 'web', version: '1.0', packaging: 'war'})", "'com/acme/web/1.0/web-1.0.war'"),
    ("repositoryPath({groupId: 'a', artifactId: 'p', version: '3', packaging: 'maven-plugin', classifier: 'tests'})", "'a/p/3/p-3-tests.jar'"),
    ("repositoryPath({groupId: 'a.b', artifactId: 'c', version: '1.2-20240102.030405-7'})", "'a/b/c/1.2-SNAPSHOT/c-1.2-20240102.030405-7.jar'"),
    ("repositoryPath({groupId: 'a', artifactId: 'c', version: '1.0-SNAPSHOT', packaging: 'pom'})", "'a/c/1.0-SNAPSHOT/c-1.0-SNAPSHOT.pom'"),
    (err("repositoryPath({groupId: 'a', artifactId: 'c'})"), "'incomplete coordinates'"),
])

lab("060-integration-packaging-6", "Shade: detect duplicate classes across JARs", r"""
Implement duplicateClasses(jars) that finds classes packaged by more than one dependency before building an uber JAR.
jars is an object mapping a JAR name to an array of its entry paths. Only entries ending in .class count; ignore
module-info.class (at any depth) and anything under META-INF/. Return an array of {class, jars} for every class found in at
least two different JARs, where class is the dotted name without .class (keep $ for inner classes) and jars is the sorted list
of JAR names. Sort the result by class. A path listed twice in one JAR counts once.
""", r"""
function duplicateClasses(jars) {
  const owners = new Map();
  for (const [jar, entries] of Object.entries(jars)) {
    for (const path of entries) {
      if (!path.endsWith('.class') || path.startsWith('META-INF/') || /(^|\/)module-info\.class$/.test(path)) continue;
      const name = path.slice(0, -6).split('/').join('.');
      if (!owners.has(name)) owners.set(name, new Set());
      owners.get(name).add(jar);
    }
  }
  return [...owners].filter(([, s]) => s.size > 1).map(([name, s]) => ({ class: name, jars: [...s].sort() }))
    .sort((a, b) => (a.class < b.class ? -1 : 1));
}
""", [
    ("duplicateClasses({'b.jar': ['x/Y.class'], 'a.jar': ['x/Y.class', 'x/Z.class']})", "[{class: 'x.Y', jars: ['a.jar', 'b.jar']}]"),
    ("duplicateClasses({a: ['module-info.class', 'META-INF/versions/9/q/R.class'], b: ['module-info.class', 'META-INF/versions/9/q/R.class']})", "[]"),
    ("duplicateClasses({a: ['app.properties'], b: ['app.properties']})", "[]"),
    ("duplicateClasses({a: ['x/Y.class', 'x/Y.class']})", "[]"),
    ("duplicateClasses({c: ['b/B$1.class', 'a/A.class'], d: ['a/A.class', 'b/B$1.class'], e: ['a/A.class']})", "[{class: 'a.A', jars: ['c', 'd', 'e']}, {class: 'b.B$1', jars: ['c', 'd']}]"),
    ("duplicateClasses({})", "[]"),
])

lab("070-integration-packaging-7", "Shade: apply package relocation rules", r"""
Implement relocate(className, rules) as the shade plugin does when renaming packages.
rules is an array of {pattern, shadedPattern, excludes?} with dotted package names. A rule matches when className equals
pattern or starts with pattern followed by a dot (so com.google does not match com.googlecode.X). Among matching rules the one
with the longest pattern wins. excludes is a list of exact class names, or prefixes written as "some.package.*", that must not
be moved; if the winning rule excludes the class, return it unchanged. Otherwise replace the matched prefix with shadedPattern.
With no matching rule return className.
""", r"""
function relocate(className, rules) {
  const hits = rules.filter(r => className === r.pattern || className.startsWith(r.pattern + '.'))
    .sort((a, b) => b.pattern.length - a.pattern.length);
  if (!hits.length) return className;
  const rule = hits[0];
  const skip = (rule.excludes || []).some(e => (e.endsWith('.*') ? className.startsWith(e.slice(0, -1)) : className === e));
  return skip ? className : rule.shadedPattern + className.slice(rule.pattern.length);
}
""", [
    ("relocate('com.google.common.base.Joiner', [{pattern: 'com.google', shadedPattern: 'shaded.google'}])", "'shaded.google.common.base.Joiner'"),
    ("relocate('com.googlecode.Foo', [{pattern: 'com.google', shadedPattern: 's'}])", "'com.googlecode.Foo'"),
    ("relocate('org.a.b.C', [{pattern: 'org.a', shadedPattern: 'x'}, {pattern: 'org.a.b', shadedPattern: 'y'}])", "'y.C'"),
    ("relocate('org.slf4j.Logger', [{pattern: 'org.slf4j', shadedPattern: 's', excludes: ['org.slf4j.Logger']}])", "'org.slf4j.Logger'"),
    ("relocate('io.n.api.X', [{pattern: 'io.n', shadedPattern: 's', excludes: ['io.n.api.*']}])", "'io.n.api.X'"),
    ("relocate('io.n.apix.X', [{pattern: 'io.n', shadedPattern: 's', excludes: ['io.n.api.*']}])", "'s.apix.X'"),
    ("relocate('a.B', [])", "'a.B'"),
])

lab("080-integration-packaging-8", "Packaging: pick the class in a multi-release JAR", r"""
Implement resolveEntry(entries, path, javaVersion) returning which entry of a multi-release JAR the JVM loads.
entries is the list of all entry names. Versioned copies live at META-INF/versions/<n>/<path>. When javaVersion is 9 or newer
and the manifest entry "META-INF/MANIFEST.MF:Multi-Release=true" is present in entries, return the versioned entry with the
highest n such that 9 <= n <= javaVersion. Otherwise, or when no such copy exists, return path if it is in entries, else null.
""", r"""
function resolveEntry(entries, path, javaVersion) {
  if (javaVersion >= 9 && entries.includes('META-INF/MANIFEST.MF:Multi-Release=true')) {
    for (let n = javaVersion; n >= 9; n -= 1) {
      const candidate = 'META-INF/versions/' + n + '/' + path;
      if (entries.includes(candidate)) return candidate;
    }
  }
  return entries.includes(path) ? path : null;
}
""", [
    ("resolveEntry(['META-INF/MANIFEST.MF:Multi-Release=true', 'a/B.class', 'META-INF/versions/11/a/B.class', 'META-INF/versions/17/a/B.class'], 'a/B.class', 15)", "'META-INF/versions/11/a/B.class'"),
    ("resolveEntry(['META-INF/MANIFEST.MF:Multi-Release=true', 'a/B.class', 'META-INF/versions/9/a/B.class', 'META-INF/versions/17/a/B.class'], 'a/B.class', 21)", "'META-INF/versions/17/a/B.class'"),
    ("resolveEntry(['a/B.class', 'META-INF/versions/11/a/B.class'], 'a/B.class', 17)", "'a/B.class'"),
    ("resolveEntry(['META-INF/MANIFEST.MF:Multi-Release=true', 'a/B.class', 'META-INF/versions/8/a/B.class'], 'a/B.class', 17)", "'a/B.class'"),
    ("resolveEntry(['META-INF/MANIFEST.MF:Multi-Release=true', 'META-INF/versions/11/a/New.class'], 'a/New.class', 8)", "null"),
    ("resolveEntry(['META-INF/MANIFEST.MF:Multi-Release=true', 'META-INF/versions/11/a/New.class'], 'a/New.class', 11)", "'META-INF/versions/11/a/New.class'"),
])

lab("090-integration-packaging-9", "Shade: merge META-INF/services files", r"""
Implement mergeServices(files) that combines ServiceLoader registrations from several JARs.
files is an array of {path, content} in classpath order. Only paths starting with "META-INF/services/" count; the rest of the
path is the service interface name. In each content, lines are separated by \n or \r\n, everything from # to the end of a line
is a comment, and surrounding whitespace is trimmed; empty lines are dropped. Return an object mapping each service name to its
implementations in first-seen order without duplicates. A service with no implementations is left out.
""", r"""
function mergeServices(files) {
  const out = {};
  for (const { path, content } of files) {
    if (!path.startsWith('META-INF/services/')) continue;
    const service = path.slice('META-INF/services/'.length);
    for (const line of content.split(/\r?\n/)) {
      const impl = line.split('#')[0].trim();
      if (!impl) continue;
      out[service] = out[service] || [];
      if (!out[service].includes(impl)) out[service].push(impl);
    }
  }
  return out;
}
""", [
    (r"mergeServices([{path: 'META-INF/services/java.sql.Driver', content: 'a.D1\n'}, {path: 'META-INF/services/java.sql.Driver', content: 'b.D2'}])", "{'java.sql.Driver': ['a.D1', 'b.D2']}"),
    (r"mergeServices([{path: 'META-INF/services/s.I', content: '# header\r\n  x.A  # note\r\n\r\nx.B\r\nx.A\r\n'}])", "{'s.I': ['x.A', 'x.B']}"),
    (r"mergeServices([{path: 'META-INF/MANIFEST.MF', content: 'x.A'}])", "{}"),
    (r"mergeServices([{path: 'META-INF/services/s.I', content: '#only\n\n'}])", "{}"),
    (r"mergeServices([{path: 'META-INF/services/p', content: 'z'}, {path: 'META-INF/services/q', content: 'y'}, {path: 'META-INF/services/p', content: 'a\nz'}])", "{p: ['z', 'a'], q: ['y']}"),
])

lab("100-integration-packaging-10", "Spring Boot: assign JAR entries to image layers", r"""
Implement layerEntries(entries) that groups the files of an executable Spring Boot JAR into container image layers.
Return {dependencies, loader, snapshotDependencies, application}, each a list in input order. Rules, applied to each entry:
names ending in / are skipped; BOOT-INF/lib/ files whose name contains SNAPSHOT go to snapshotDependencies; other
BOOT-INF/lib/ files go to dependencies; files under org/springframework/boot/loader/ go to loader; everything else (classes,
resources, META-INF) goes to application.
""", r"""
function layerEntries(entries) {
  const out = { dependencies: [], loader: [], snapshotDependencies: [], application: [] };
  for (const name of entries) {
    if (name.endsWith('/')) continue;
    if (name.startsWith('BOOT-INF/lib/')) (name.includes('SNAPSHOT') ? out.snapshotDependencies : out.dependencies).push(name);
    else if (name.startsWith('org/springframework/boot/loader/')) out.loader.push(name);
    else out.application.push(name);
  }
  return out;
}
""", [
    ("layerEntries(['BOOT-INF/lib/a-1.jar', 'BOOT-INF/classes/App.class', 'org/springframework/boot/loader/L.class'])", "{dependencies: ['BOOT-INF/lib/a-1.jar'], loader: ['org/springframework/boot/loader/L.class'], snapshotDependencies: [], application: ['BOOT-INF/classes/App.class']}"),
    ("layerEntries(['BOOT-INF/lib/core-2.0-SNAPSHOT.jar']).snapshotDependencies", "['BOOT-INF/lib/core-2.0-SNAPSHOT.jar']"),
    ("layerEntries(['BOOT-INF/', 'BOOT-INF/lib/'])", "{dependencies: [], loader: [], snapshotDependencies: [], application: []}"),
    ("layerEntries(['BOOT-INF/classes/SNAPSHOT.txt', 'META-INF/MANIFEST.MF']).application", "['BOOT-INF/classes/SNAPSHOT.txt', 'META-INF/MANIFEST.MF']"),
    ("layerEntries([])", "{dependencies: [], loader: [], snapshotDependencies: [], application: []}"),
])

# ---------------------------------------------------------------- Fix / troubleshoot-junit

lab("014-troubleshoot-junit-2", "JUnit: assertEquals for doubles with a delta", r"""
Implement assertEqualsDelta(expected, actual, delta) with JUnit 5 semantics for doubles.
Return true when the values are equal. If delta is NaN or negative throw Error('invalid delta') (checked first).
Two NaN values are equal, and so are two infinities of the same sign. Otherwise the values are equal when
|expected - actual| <= delta. When they are not equal throw Error('expected: <E> but was: <A>') with the numbers
converted by String().
""", r"""
function assertEqualsDelta(expected, actual, delta) {
  if (Number.isNaN(delta) || delta < 0) throw new Error('invalid delta');
  if (Object.is(expected, actual) || expected === actual || Math.abs(expected - actual) <= delta) return true;
  throw new Error('expected: <' + expected + '> but was: <' + actual + '>');
}
""", [
    ("assertEqualsDelta(0.3, 0.1 + 0.2, 1e-9)", "true"),
    ("assertEqualsDelta(NaN, NaN, 0)", "true"),
    ("assertEqualsDelta(Infinity, Infinity, 0.1)", "true"),
    ("assertEqualsDelta(10, 10.5, 0.5)", "true"),
    (err("assertEqualsDelta(1, 2, 0.5)"), "'expected: <1> but was: <2>'"),
    (err("assertEqualsDelta(Infinity, -Infinity, 1)"), "'expected: <Infinity> but was: <-Infinity>'"),
    (err("assertEqualsDelta(NaN, 1, 100)"), "'expected: <NaN> but was: <1>'"),
    (err("assertEqualsDelta(1, 1, -1)"), "'invalid delta'"),
])

lab("024-troubleshoot-junit-3", "JUnit: report the first difference between objects", r"""
Implement firstDifference(expected, actual) for a failing deep-equality assertion on JSON-like values.
Return null when they are structurally equal, otherwise the path of the first difference, starting with "$". Arrays add [i],
object fields add .key. Arrays are compared index by index; if all shared indexes match but lengths differ, the path is the
array path followed by .length. For objects, visit the union of keys in sorted order; a key present on only one side is a
difference at that key. Key order does not matter. Differing types (including array versus object, or null versus object)
differ at the current path.
""", r"""
function firstDifference(expected, actual) {
  const kind = v => (v === null ? 'null' : Array.isArray(v) ? 'array' : typeof v);
  function walk(e, a, path) {
    if (kind(e) !== kind(a)) return path;
    if (kind(e) === 'array') {
      for (let i = 0; i < Math.min(e.length, a.length); i += 1) {
        const found = walk(e[i], a[i], path + '[' + i + ']');
        if (found) return found;
      }
      return e.length === a.length ? null : path + '.length';
    }
    if (kind(e) === 'object') {
      for (const key of [...new Set([...Object.keys(e), ...Object.keys(a)])].sort()) {
        if (!(Object.hasOwn(e, key) && Object.hasOwn(a, key))) return path + '.' + key;
        const found = walk(e[key], a[key], path + '.' + key);
        if (found) return found;
      }
      return null;
    }
    return Object.is(e, a) ? null : path;
  }
  return walk(expected, actual, '$');
}
""", [
    ("firstDifference({user: {roles: ['a', 'b']}}, {user: {roles: ['a', 'c']}})", "'$.user.roles[1]'"),
    ("firstDifference({a: 1, b: [2]}, {b: [2], a: 1})", "null"),
    ("firstDifference([1, 2], [1, 2, 3])", "'$.length'"),
    ("firstDifference({z: 1, a: 1}, {z: 2, a: 2})", "'$.a'"),
    ("firstDifference({a: 1}, {a: 1, b: null})", "'$.b'"),
    ("firstDifference({a: []}, {a: {}})", "'$.a'"),
    ("firstDifference(null, {})", "'$'"),
    ("firstDifference('1', 1)", "'$'"),
])

lab("034-troubleshoot-junit-4", "JUnit: implement assertThrows", r"""
Implement assertThrows(expectedType, executable) like JUnit 5.
Call executable(). If it throws an instance of expectedType (subclasses count) return the thrown object itself.
If it throws something else, throw Error('unexpected exception type: expected <X> but was <Y>') where X is expectedType.name
and Y is the thrown value's constructor name. If it throws nothing, throw
Error('expected <X> to be thrown, but nothing was thrown').
""", r"""
function assertThrows(expectedType, executable) {
  try {
    executable();
  } catch (e) {
    if (e instanceof expectedType) return e;
    throw new Error('unexpected exception type: expected <' + expectedType.name + '> but was <' + e.constructor.name + '>');
  }
  throw new Error('expected <' + expectedType.name + '> to be thrown, but nothing was thrown');
}
""", [
    ("assertThrows(TypeError, () => { throw new TypeError('boom'); }).message", "'boom'"),
    ("assertThrows(Error, () => { throw new RangeError('r'); }).name", "'RangeError'"),
    ("(() => { const x = new SyntaxError('s'); return assertThrows(SyntaxError, () => { throw x; }) === x; })()", "true"),
    (err("assertThrows(TypeError, () => { throw new RangeError('r'); })"), "'unexpected exception type: expected <TypeError> but was <RangeError>'"),
    (err("assertThrows(TypeError, () => 1)"), "'expected <TypeError> to be thrown, but nothing was thrown'"),
    (err("assertThrows(Error, () => {})"), "'expected <Error> to be thrown, but nothing was thrown'"),
])

lab("044-troubleshoot-junit-5", "JUnit: trace the lifecycle callback order", r"""
Implement lifecycleTrace(testClass) returning the order in which JUnit 5 calls the methods of a test class.
testClass is {beforeAll: [], beforeEach: [], tests: [{name, disabled?, fails?}], afterEach: [], afterAll: []} (callback lists
hold method names; missing lists are empty). beforeAll methods run once first and afterAll once last. For each enabled test, in
order: all beforeEach, the test, all afterEach (afterEach also runs when the test fails). Disabled tests are skipped entirely.
If there is no enabled test, return an empty array (not even beforeAll runs).
""", r"""
function lifecycleTrace(testClass) {
  const { beforeAll = [], beforeEach = [], tests = [], afterEach = [], afterAll = [] } = testClass;
  const enabled = tests.filter(t => !t.disabled);
  if (!enabled.length) return [];
  const trace = [...beforeAll];
  for (const t of enabled) trace.push(...beforeEach, t.name, ...afterEach);
  return trace.concat(afterAll);
}
""", [
    ("lifecycleTrace({beforeAll: ['db'], beforeEach: ['tx'], tests: [{name: 't1'}, {name: 't2'}], afterEach: ['rollback'], afterAll: ['stop']})", "['db', 'tx', 't1', 'rollback', 'tx', 't2', 'rollback', 'stop']"),
    ("lifecycleTrace({beforeEach: ['a', 'b'], tests: [{name: 't', fails: true}], afterEach: ['c']})", "['a', 'b', 't', 'c']"),
    ("lifecycleTrace({beforeEach: ['s'], tests: [{name: 'x', disabled: true}, {name: 'y'}]})", "['s', 'y']"),
    ("lifecycleTrace({beforeAll: ['db'], tests: [{name: 'x', disabled: true}], afterAll: ['stop']})", "[]"),
    ("lifecycleTrace({tests: [{name: 'only'}]})", "['only']"),
])

lab("054-troubleshoot-junit-6", "Surefire: summarise a test run with reruns", r"""
Implement surefireSummary(attempts) for a build that reruns failing tests.
attempts is a list of {test, status} in execution order, status being 'pass', 'fail', 'error' or 'skip'. Group by test.
A test with any 'pass' and any 'fail' or 'error' is flaky. Otherwise its last attempt decides: passed, failures, errors or
skipped. Return {run, passed, failures, errors, skipped, flaky, success} where run is the number of distinct tests, the counts
are tests per category, and success is true when failures and errors are both 0.
""", r"""
function surefireSummary(attempts) {
  const byTest = new Map();
  for (const a of attempts) {
    if (!byTest.has(a.test)) byTest.set(a.test, []);
    byTest.get(a.test).push(a.status);
  }
  const s = { run: byTest.size, passed: 0, failures: 0, errors: 0, skipped: 0, flaky: 0 };
  const key = { pass: 'passed', fail: 'failures', error: 'errors', skip: 'skipped' };
  for (const statuses of byTest.values()) {
    const flaky = statuses.includes('pass') && (statuses.includes('fail') || statuses.includes('error'));
    s[flaky ? 'flaky' : key[statuses[statuses.length - 1]]] += 1;
  }
  s.success = s.failures === 0 && s.errors === 0;
  return s;
}
""", [
    ("surefireSummary([{test: 'a', status: 'pass'}, {test: 'b', status: 'fail'}, {test: 'b', status: 'pass'}, {test: 'c', status: 'skip'}])", "{run: 3, passed: 1, failures: 0, errors: 0, skipped: 1, flaky: 1, success: true}"),
    ("surefireSummary([{test: 'a', status: 'fail'}, {test: 'a', status: 'fail'}])", "{run: 1, passed: 0, failures: 1, errors: 0, skipped: 0, flaky: 0, success: false}"),
    ("surefireSummary([{test: 'a', status: 'fail'}, {test: 'a', status: 'error'}])", "{run: 1, passed: 0, failures: 0, errors: 1, skipped: 0, flaky: 0, success: false}"),
    ("surefireSummary([])", "{run: 0, passed: 0, failures: 0, errors: 0, skipped: 0, flaky: 0, success: true}"),
    ("surefireSummary([{test: 'a', status: 'error'}, {test: 'a', status: 'pass'}]).flaky", "1"),
])

lab("064-troubleshoot-junit-7", "JUnit: format parameterized test display names", r"""
Implement displayName(template, index, args) for a @ParameterizedTest name pattern.
Replace {index} with index, {arguments} with all args joined by ", ", and {0}, {1}, ... with that argument. Arguments are
formatted as follows: null becomes null, strings are used as they are, arrays become [a, b] with the same rules applied to
their items, other values use String(). A placeholder number with no matching argument is left as written. Replacement is done
in one pass, so braces that come from an argument are not expanded again.
""", r"""
function displayName(template, index, args) {
  const show = v => (Array.isArray(v) ? '[' + v.map(show).join(', ') + ']' : String(v));
  return template.replace(/\{(index|arguments|\d+)\}/g, (match, key) => {
    if (key === 'index') return String(index);
    if (key === 'arguments') return args.map(show).join(', ');
    return Number(key) < args.length ? show(args[Number(key)]) : match;
  });
}
""", [
    ("displayName('[{index}] {0} + {1}', 2, [1, 3])", "'[2] 1 + 3'"),
    ("displayName('{arguments}', 1, ['a', null, [1, [2, 'x']]])", "'a, null, [1, [2, x]]'"),
    ("displayName('{0}{0} {2}', 1, ['z'])", "'zz {2}'"),
    ("displayName('v={0} w={1}', 1, ['{1}', 'real'])", "'v={1} w=real'"),
    ("displayName('plain {name}', 4, [true])", "'plain {name}'"),
])

lab("074-troubleshoot-junit-8", "JUnit: find order-dependent tests", r"""
Implement orderDependentTests(runs) to diagnose tests that only fail after certain other tests.
runs is a list of executions, each an ordered list of {name, passed}. A test is a suspect if it passed in at least one run and
failed in at least one run. For each suspect, its polluters are the tests that ran before it in every run where it failed and
never ran before it in a run where it passed. Return an array of {test, polluters} sorted by test name, with polluters sorted.
A suspect with no polluter is still listed with an empty array.
""", r"""
function orderDependentTests(runs) {
  const seen = new Map();
  for (const run of runs) {
    run.forEach((t, i) => {
      if (!seen.has(t.name)) seen.set(t.name, { pass: [], fail: [] });
      seen.get(t.name)[t.passed ? 'pass' : 'fail'].push(run.slice(0, i).map(x => x.name));
    });
  }
  return [...seen].filter(([, v]) => v.pass.length && v.fail.length).map(([test, v]) => ({
    test,
    polluters: [...new Set(v.fail[0])]
      .filter(p => v.fail.every(b => b.includes(p)) && !v.pass.some(b => b.includes(p))).sort(),
  })).sort((a, b) => (a.test < b.test ? -1 : 1));
}
""", [
    ("orderDependentTests([[{name: 'a', passed: true}, {name: 'b', passed: true}], [{name: 'b', passed: true}, {name: 'a', passed: false}]])", "[{test: 'a', polluters: ['b']}]"),
    ("orderDependentTests([[{name: 'x', passed: true}], [{name: 'x', passed: true}]])", "[]"),
    ("orderDependentTests([[{name: 'x', passed: false}], [{name: 'x', passed: false}]])", "[]"),
    ("orderDependentTests([[{name: 'p', passed: true}, {name: 'q', passed: true}, {name: 't', passed: false}], [{name: 'q', passed: true}, {name: 't', passed: true}, {name: 'p', passed: true}]])", "[{test: 't', polluters: ['p']}]"),
    ("orderDependentTests([[{name: 'z', passed: false}], [{name: 'z', passed: true}]])", "[{test: 'z', polluters: []}]"),
    ("orderDependentTests([[{name: 'p', passed: true}, {name: 'm', passed: false}, {name: 'c', passed: false}], [{name: 'm', passed: true}, {name: 'c', passed: true}, {name: 'p', passed: true}]])", "[{test: 'c', polluters: ['p']}, {test: 'm', polluters: ['p']}]"),
])

lab("084-troubleshoot-junit-9", "JUnit: select tests by tag filters", r"""
Implement selectTests(tests, include, exclude) like Surefire groups and excludedGroups.
tests is a list of {name, classTags, tags} (either tag list may be missing). A method carries both its own and its class tags.
A test is selected when include is empty or it has at least one included tag, and it has no excluded tag (exclusion wins).
Tag names are trimmed and compared case-sensitively. include and exclude are comma-separated strings that may be empty or
missing. Return the selected test names in input order.
""", r"""
function selectTests(tests, include, exclude) {
  const list = s => (s || '').split(',').map(x => x.trim()).filter(Boolean);
  const inc = list(include);
  const exc = list(exclude);
  return tests.filter(t => {
    const tags = [...(t.classTags || []), ...(t.tags || [])].map(x => x.trim());
    return (!inc.length || inc.some(x => tags.includes(x))) && !exc.some(x => tags.includes(x));
  }).map(t => t.name);
}
""", [
    ("selectTests([{name: 'a', tags: ['fast']}, {name: 'b', classTags: ['it'], tags: ['fast']}, {name: 'c'}], 'fast', 'it')", "['a']"),
    ("selectTests([{name: 'a', tags: ['x']}, {name: 'b'}], '', '')", "['a', 'b']"),
    ("selectTests([{name: 'a', classTags: ['db']}, {name: 'b'}], 'db')", "['a']"),
    ("selectTests([{name: 'a', tags: ['slow']}, {name: 'b'}], undefined, 'slow')", "['b']"),
    ("selectTests([{name: 'a', tags: ['Fast']}, {name: 'b', tags: ['fast']}], ' smoke , fast ', '')", "['b']"),
])

lab("094-troubleshoot-junit-10", "JUnit: implement assertAll", r"""
Implement assertAll(heading, executables) like JUnit 5: run every executable even after some fail.
If none throws, return the number of executables run. Otherwise throw an Error whose message is
"<heading> (<n> failures)" (use "1 failure" for one), followed by one line "\n\t<message>" for each thrown error in order.
Errors thrown by executables that are not Error objects are reported using String(value).
""", r"""
function assertAll(heading, executables) {
  const failures = [];
  for (const run of executables) {
    try {
      run();
    } catch (e) {
      failures.push(e instanceof Error ? e.message : String(e));
    }
  }
  if (!failures.length) return executables.length;
  const noun = failures.length === 1 ? 'failure' : 'failures';
  throw new Error(heading + ' (' + failures.length + ' ' + noun + ')' + failures.map(m => '\n\t' + m).join(''));
}
""", [
    (err("assertAll('user', [() => { throw new Error('name'); }, () => 1, () => { throw new Error('age'); }])"), r"'user (2 failures)\n\tname\n\tage'"),
    ("assertAll('ok', [() => 1, () => 2])", "2"),
    ("assertAll('none', [])", "0"),
    (err("assertAll('h', [() => { throw 'plain'; }])"), r"'h (1 failure)\n\tplain'"),
    ("(() => { let n = 0; try { assertAll('h', [() => { throw new Error('a'); }, () => { n += 1; }, () => { n += 1; }]); } catch (e) {} return n; })()", "2"),
])

# ---------------------------------------------------------------- Fix / backup-rest-api

lab("019-backup-rest-api-2", "REST client: decide the retry delay", r"""
Implement retryDelayMs(method, status, attempt, retryAfter) for a backup API client.
Return the milliseconds to wait before retrying, or null for no retry. attempt is 1 for the first failed call; return null once
attempt >= 5. Retry only status 429, 502, 503 and 504. 429 may be retried for any method; 502, 503 and 504 only for idempotent
methods (GET, HEAD, PUT, DELETE, OPTIONS, any case). If retryAfter is a string of digits, wait that many seconds; otherwise
wait 500 * 2^(attempt-1). Never wait more than 30000.
""", r"""
function retryDelayMs(method, status, attempt, retryAfter) {
  if (attempt >= 5 || ![429, 502, 503, 504].includes(status)) return null;
  if (status !== 429 && !['GET', 'HEAD', 'PUT', 'DELETE', 'OPTIONS'].includes(method.toUpperCase())) return null;
  const ms = /^\d+$/.test(retryAfter || '') ? Number(retryAfter) * 1000 : 500 * 2 ** (attempt - 1);
  return Math.min(ms, 30000);
}
""", [
    ("retryDelayMs('GET', 503, 1)", "500"),
    ("retryDelayMs('get', 502, 4)", "4000"),
    ("retryDelayMs('POST', 503, 1)", "null"),
    ("retryDelayMs('POST', 429, 2, '7')", "7000"),
    ("retryDelayMs('PUT', 504, 2, '120')", "30000"),
    ("retryDelayMs('GET', 503, 5)", "null"),
    ("retryDelayMs('GET', 500, 1)", "null"),
    ("retryDelayMs('DELETE', 503, 3, 'Wed, 21 Oct 2026 07:28:00 GMT')", "2000"),
])

lab("029-backup-rest-api-3", "REST client: resume a ranged backup download", r"""
Implement nextRange(contentRange, chunkSize) for downloading a large backup in pieces.
contentRange is the Content-Range of the last 206 response, "bytes <start>-<end>/<total>". Return the next Range header value
"bytes=<from>-<to>", where from is end + 1 and to is min(from + chunkSize - 1, total - 1). Return null when the file is
complete (end = total - 1). Throw Error('bad content-range') if the header does not match that form, or start > end, or
end >= total (a total of * is not accepted).
""", r"""
function nextRange(contentRange, chunkSize) {
  const m = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(contentRange);
  if (!m) throw new Error('bad content-range');
  const [start, end, total] = m.slice(1).map(Number);
  if (start > end || end >= total) throw new Error('bad content-range');
  if (end === total - 1) return null;
  return 'bytes=' + (end + 1) + '-' + Math.min(end + chunkSize, total - 1);
}
""", [
    ("nextRange('bytes 0-999/5000', 1000)", "'bytes=1000-1999'"),
    ("nextRange('bytes 4000-4499/5000', 1000)", "'bytes=4500-4999'"),
    ("nextRange('bytes 4000-4999/5000', 1000)", "null"),
    ("nextRange('bytes 0-0/1', 10)", "null"),
    ("nextRange('bytes 0-9/100', 1)", "'bytes=10-10'"),
    (err("nextRange('bytes 0-9/*', 10)"), "'bad content-range'"),
    (err("nextRange('bytes 9-0/100', 10)"), "'bad content-range'"),
    (err("nextRange('bytes 0-100/100', 10)"), "'bad content-range'"),
])

lab("039-backup-rest-api-4", "REST: negotiate the response content type", r"""
Implement negotiate(accept, available) as a Spring controller does for the Accept header.
available is the server's list of media types in preference order. accept is comma-separated media ranges, each optionally with
;q=<number> (default 1). For each available type, its quality comes from the most specific matching range: exact type, then
type/*, then */*. Return the available type with the highest quality above 0, the earlier one on a tie. If nothing is
acceptable return null (the server answers 406). An empty or missing accept means */*.
""", r"""
function negotiate(accept, available) {
  const ranges = (accept || '*/*').split(',').map(part => {
    const [type, ...params] = part.split(';').map(s => s.trim());
    const q = params.find(p => p.startsWith('q='));
    return { type, q: q ? Number(q.slice(2)) : 1 };
  });
  let best = null;
  let bestQ = 0;
  for (const media of available) {
    const names = [media, media.split('/')[0] + '/*', '*/*'];
    let q = 0;
    for (const name of names) {
      const hit = ranges.find(r => r.type === name);
      if (hit) { q = hit.q; break; }
    }
    if (q > bestQ) { best = media; bestQ = q; }
  }
  return best;
}
""", [
    ("negotiate('application/xml;q=0.5, application/json', ['application/xml', 'application/json'])", "'application/json'"),
    ("negotiate('', ['application/json', 'text/csv'])", "'application/json'"),
    ("negotiate('text/*, */*;q=0.1', ['application/json', 'text/csv'])", "'text/csv'"),
    ("negotiate('application/json;q=0, */*', ['application/json', 'text/plain'])", "'text/plain'"),
    ("negotiate('image/png', ['application/json'])", "null"),
    ("negotiate('*/*;q=0.8, text/html;q=0.2', ['text/html', 'application/json'])", "'application/json'"),
])

lab("049-backup-rest-api-5", "REST client: follow pagination Link headers", r"""
Implement parseLinks(header) returning an object from rel name to URL for an HTTP Link header.
The header is a list such as <https://api/x?page=2>; rel="next", <...>; rel="last". URLs are inside angle brackets and may
contain commas and semicolons. rel may be quoted or not, may follow other parameters, and may name several space-separated
relations (each gets the URL). Entries without rel are ignored; if a relation repeats the first one wins. An empty or missing
header gives {}.
""", r"""
function parseLinks(header) {
  const out = {};
  const re = /<([^>]*)>((?:\s*;\s*[^=;,\s]+(?:=(?:"[^"]*"|[^;,]*))?)*)/g;
  let m;
  while ((m = re.exec(header || ''))) {
    const rel = /;\s*rel=(?:"([^"]*)"|([^;,\s]+))/i.exec(m[2]);
    if (!rel) continue;
    for (const name of (rel[1] || rel[2] || '').split(/\s+/).filter(Boolean)) {
      if (!(name in out)) out[name] = m[1];
    }
  }
  return out;
}
""", [
    ("parseLinks('<https://a/b?page=2>; rel=\"next\", <https://a/b?page=9>; rel=\"last\"')", "{next: 'https://a/b?page=2', last: 'https://a/b?page=9'}"),
    ("parseLinks('<https://a/b?ids=1,2;v=3>; rel=next')", "{next: 'https://a/b?ids=1,2;v=3'}"),
    ("parseLinks('<u1>; title=\"a, b\"; rel=\"prev first\"')", "{prev: 'u1', first: 'u1'}"),
    ("parseLinks('<u1>; title=\"x\", <u2>; rel=\"next\", <u3>; rel=\"next\"')", "{next: 'u2'}"),
    ("parseLinks('')", "{}"),
    ("parseLinks(undefined)", "{}"),
])

lab("059-backup-rest-api-6", "REST: evaluate ETag preconditions", r"""
Implement checkPreconditions(method, headers, etag) returning the status a resource should answer before doing any work.
etag is the current strong ETag including its quotes, or null if the resource does not exist. headers may hold 'if-match' and
'if-none-match', each either * or a comma-separated list of ETags. Check If-Match first: it fails with 412 unless the resource
exists and the value is * or lists the exact etag (a W/ weak tag never matches). Then If-None-Match: it matches if the resource
exists and the value is * or lists the etag, ignoring a W/ prefix; a match gives 304 for GET and HEAD and 412 for other
methods. Otherwise return 200.
""", r"""
function checkPreconditions(method, headers, etag) {
  const list = v => v.split(',').map(s => s.trim());
  const ifMatch = headers['if-match'];
  if (ifMatch !== undefined && !(etag !== null && (ifMatch === '*' || list(ifMatch).includes(etag)))) return 412;
  const none = headers['if-none-match'];
  if (none !== undefined && etag !== null && (none === '*' || list(none).some(t => t.replace(/^W\//, '') === etag))) {
    return method === 'GET' || method === 'HEAD' ? 304 : 412;
  }
  return 200;
}
""", [
    ("checkPreconditions('GET', {'if-none-match': '\"v1\", \"v2\"'}, '\"v2\"')", "304"),
    ("checkPreconditions('GET', {'if-none-match': 'W/\"v1\"'}, '\"v1\"')", "304"),
    ("checkPreconditions('PUT', {'if-match': '\"v1\"'}, '\"v2\"')", "412"),
    ("checkPreconditions('PUT', {'if-match': 'W/\"v2\"'}, '\"v2\"')", "412"),
    ("checkPreconditions('PUT', {'if-none-match': '*'}, '\"v2\"')", "412"),
    ("checkPreconditions('PUT', {'if-none-match': '*'}, null)", "200"),
    ("checkPreconditions('DELETE', {'if-match': '*'}, null)", "412"),
    ("checkPreconditions('PUT', {'if-match': '\"a\", \"b\"'}, '\"b\"')", "200"),
    ("checkPreconditions('GET', {}, '\"v\"')", "200"),
])

lab("069-backup-rest-api-7", "REST: map exceptions to problem details", r"""
Implement problemDetail(error, path) like a Spring @ControllerAdvice.
error is {type, message, fields?, cause?}. Status by type: MethodArgumentNotValidException 400, AccessDeniedException 403,
NoSuchElementException 404, OptimisticLockingFailureException 409, anything else 500. If the type is
CompletionException or ExecutionException and there is a cause, classify the cause instead (repeat while wrapped).
Return {status, title, detail, instance} where title is Bad Request, Forbidden, Not Found, Conflict or Internal Server Error,
instance is path and detail is the message, except for status 500 where detail is 'Unexpected error' (never leak it).
For 400 also add errors: fields (or [] if missing).
""", r"""
function problemDetail(error, path) {
  let e = error;
  while (['CompletionException', 'ExecutionException'].includes(e.type) && e.cause) e = e.cause;
  const table = {
    MethodArgumentNotValidException: [400, 'Bad Request'],
    AccessDeniedException: [403, 'Forbidden'],
    NoSuchElementException: [404, 'Not Found'],
    OptimisticLockingFailureException: [409, 'Conflict'],
  };
  const [status, title] = Object.hasOwn(table, e.type) ? table[e.type] : [500, 'Internal Server Error'];
  const body = { status, title, detail: status === 500 ? 'Unexpected error' : e.message, instance: path };
  if (status === 400) body.errors = e.fields || [];
  return body;
}
""", [
    ("problemDetail({type: 'NoSuchElementException', message: 'backup 7 not found'}, '/backups/7')", "{status: 404, title: 'Not Found', detail: 'backup 7 not found', instance: '/backups/7'}"),
    ("problemDetail({type: 'SQLException', message: 'password authentication failed'}, '/b')", "{status: 500, title: 'Internal Server Error', detail: 'Unexpected error', instance: '/b'}"),
    ("problemDetail({type: 'MethodArgumentNotValidException', message: 'invalid', fields: ['name']}, '/b')", "{status: 400, title: 'Bad Request', detail: 'invalid', instance: '/b', errors: ['name']}"),
    ("problemDetail({type: 'MethodArgumentNotValidException', message: 'x'}, '/b').errors", "[]"),
    ("problemDetail({type: 'CompletionException', message: 'w', cause: {type: 'ExecutionException', message: 'w', cause: {type: 'OptimisticLockingFailureException', message: 'stale'}}}, '/b')", "{status: 409, title: 'Conflict', detail: 'stale', instance: '/b'}"),
    ("problemDetail({type: 'AccessDeniedException', message: 'no'}, '/c').status", "403"),
    ("problemDetail({type: 'CompletionException', message: 'boom'}, '/c').status", "500"),
])

lab("079-backup-rest-api-8", "REST: route requests to path templates", r"""
Implement matchRoute(routes, method, path) like Spring request mapping.
routes is a list of {method, template, handler}; template segments are literals or {name}, which matches one non-empty segment.
Ignore a query string and a single trailing slash on the path. Among templates matching the path and method, the one with the
most literal segments wins (earlier route on a tie). Return {handler, params} with params decoded by decodeURIComponent.
If some template matches the path but none has the method, return {status: 405}; if no template matches return {status: 404}.
""", r"""
function matchRoute(routes, method, path) {
  const split = p => p.split('?')[0].replace(/(.)\/$/, '$1').split('/');
  const parts = split(path);
  const matches = [];
  for (const r of routes) {
    const tpl = split(r.template);
    if (tpl.length !== parts.length) continue;
    const params = {};
    let literals = 0;
    const ok = tpl.every((seg, i) => {
      const v = /^\{(\w+)\}$/.exec(seg);
      if (v) {
        if (parts[i] === '') return false;
        params[v[1]] = decodeURIComponent(parts[i]);
        return true;
      }
      literals += 1;
      return seg === parts[i];
    });
    if (ok) matches.push({ r, params, literals });
  }
  if (!matches.length) return { status: 404 };
  const usable = matches.filter(m => m.r.method === method).sort((a, b) => b.literals - a.literals);
  return usable.length ? { handler: usable[0].r.handler, params: usable[0].params } : { status: 405 };
}
""", [
    ("matchRoute([{method: 'GET', template: '/backups/{id}', handler: 'get'}], 'GET', '/backups/42')", "{handler: 'get', params: {id: '42'}}"),
    ("matchRoute([{method: 'GET', template: '/backups/{id}', handler: 'get'}, {method: 'GET', template: '/backups/latest', handler: 'latest'}], 'GET', '/backups/latest')", "{handler: 'latest', params: {}}"),
    ("matchRoute([{method: 'GET', template: '/b/{id}/files/{name}', handler: 'f'}], 'GET', '/b/1/files/a%20b.txt/?x=1')", "{handler: 'f', params: {id: '1', name: 'a b.txt'}}"),
    ("matchRoute([{method: 'GET', template: '/b/{id}', handler: 'g'}], 'DELETE', '/b/1')", "{status: 405}"),
    ("matchRoute([{method: 'GET', template: '/b/{id}', handler: 'g'}], 'GET', '/b/')", "{status: 404}"),
    ("matchRoute([{method: 'GET', template: '/b/{id}', handler: 'g'}], 'GET', '/b/1/2')", "{status: 404}"),
])

lab("089-backup-rest-api-9", "REST: handle Idempotency-Key replays", r"""
Implement applyIdempotent(requests) simulating POST /backups with an Idempotency-Key header.
requests is a list of {key, body} where body is a string and key may be missing. Return one response per request, in order.
Without a key: create a new backup, {status: 201, id}. With a new key: create and remember it, {status: 201, id}. With a known
key and the same body: {status: 200, id} with the original id and nothing created. With a known key and a different body:
{status: 422, id: null}. ids are numbered 1, 2, 3, ... per created backup.
""", r"""
function applyIdempotent(requests) {
  const seen = new Map();
  let next = 1;
  return requests.map(({ key, body }) => {
    if (key && seen.has(key)) {
      const first = seen.get(key);
      return first.body === body ? { status: 200, id: first.id } : { status: 422, id: null };
    }
    const id = next;
    next += 1;
    if (key) seen.set(key, { body, id });
    return { status: 201, id };
  });
}
""", [
    ("applyIdempotent([{key: 'a', body: 'db1'}, {key: 'a', body: 'db1'}])", "[{status: 201, id: 1}, {status: 200, id: 1}]"),
    ("applyIdempotent([{key: 'a', body: 'db1'}, {key: 'a', body: 'db2'}, {key: 'a', body: 'db1'}])", "[{status: 201, id: 1}, {status: 422, id: null}, {status: 200, id: 1}]"),
    ("applyIdempotent([{body: 'x'}, {body: 'x'}])", "[{status: 201, id: 1}, {status: 201, id: 2}]"),
    ("applyIdempotent([{key: 'a', body: 'x'}, {key: 'b', body: 'x'}, {key: 'a', body: 'y'}, {body: 'x'}])", "[{status: 201, id: 1}, {status: 201, id: 2}, {status: 422, id: null}, {status: 201, id: 3}]"),
    ("applyIdempotent([])", "[]"),
])

lab("099-backup-rest-api-10", "Backup API: choose snapshots to prune", r"""
Implement backupsToDelete(backups, keepDaily, keepMonthly) for a retention job.
backups is a list of {id, date: 'YYYY-MM-DD', status}. Only status 'SUCCESS' backups can be kept by a rule. Keep the newest
successful backup of each of the keepDaily most recent days that have one, and the newest successful backup of each of the
keepMonthly most recent months that have one (date decides newest; on the same date the higher numeric id is newer). A backup
kept by either rule stays. Every other successful backup is deleted. Failed backups are deleted only if their date is older
than the newest successful backup. Return the ids to delete in ascending numeric order.
""", r"""
function backupsToDelete(backups, keepDaily, keepMonthly) {
  const good = backups.filter(b => b.status === 'SUCCESS')
    .sort((a, b) => (a.date === b.date ? b.id - a.id : a.date < b.date ? 1 : -1));
  const keep = new Set();
  for (const [len, limit] of [[10, keepDaily], [7, keepMonthly]]) {
    const periods = new Set();
    for (const b of good) {
      const period = b.date.slice(0, len);
      if (!periods.has(period) && periods.size < limit) {
        periods.add(period);
        keep.add(b.id);
      }
    }
  }
  return backups.filter(b => (b.status === 'SUCCESS' ? !keep.has(b.id) : good.length && b.date < good[0].date))
    .map(b => b.id).sort((a, b) => a - b);
}
""", [
    ("backupsToDelete([{id: 1, date: '2026-03-01', status: 'SUCCESS'}, {id: 2, date: '2026-03-02', status: 'SUCCESS'}, {id: 3, date: '2026-03-03', status: 'SUCCESS'}], 2, 0)", "[1]"),
    ("backupsToDelete([{id: 1, date: '2026-01-31', status: 'SUCCESS'}, {id: 2, date: '2026-02-27', status: 'SUCCESS'}, {id: 3, date: '2026-02-28', status: 'SUCCESS'}, {id: 4, date: '2026-03-01', status: 'SUCCESS'}], 1, 3)", "[2]"),
    ("backupsToDelete([{id: 10, date: '2026-03-03', status: 'SUCCESS'}, {id: 9, date: '2026-03-03', status: 'SUCCESS'}], 5, 0)", "[9]"),
    ("backupsToDelete([{id: 1, date: '2026-03-01', status: 'FAILED'}, {id: 2, date: '2026-03-02', status: 'SUCCESS'}, {id: 3, date: '2026-03-03', status: 'FAILED'}], 1, 0)", "[1]"),
    ("backupsToDelete([{id: 1, date: '2026-03-01', status: 'FAILED'}], 1, 1)", "[]"),
    ("backupsToDelete([{id: 2, date: '2026-03-02', status: 'SUCCESS'}, {id: 10, date: '2026-03-01', status: 'SUCCESS'}], 0, 0)", "[2, 10]"),
])

# ---------------------------------------------------------------- Build / operate-spring-boot

lab("013-operate-spring-boot-2", "Spring: resolve property placeholders", r"""
Implement resolvePlaceholders(value, props) like Spring's ${...} resolution.
Replace each ${key} with props[key], resolving placeholders inside that property value too. ${key:default} uses the default
(the text after the first colon, possibly empty) when key is not in props; a default may itself contain placeholders such as
${a:${b:x}}. A key that is missing and has no default throws Error('unresolved: <key>'). A property that refers back to itself,
directly or indirectly, throws Error('circular: <key>') with the key being re-entered.
""", r"""
function resolvePlaceholders(value, props) {
  function resolve(text, stack) {
    let out = '';
    let i = 0;
    while (i < text.length) {
      if (!text.startsWith('${', i)) { out += text[i]; i += 1; continue; }
      let depth = 1;
      let j = i + 2;
      while (j < text.length && depth) {
        if (text.startsWith('${', j)) { depth += 1; j += 2; continue; }
        if (text[j] === '}') depth -= 1;
        j += 1;
      }
      const inner = text.slice(i + 2, j - 1);
      const colon = inner.indexOf(':');
      const key = colon < 0 ? inner : inner.slice(0, colon);
      if (Object.hasOwn(props, key)) {
        if (stack.includes(key)) throw new Error('circular: ' + key);
        out += resolve(String(props[key]), stack.concat(key));
      } else if (colon >= 0) {
        out += resolve(inner.slice(colon + 1), stack);
      } else {
        throw new Error('unresolved: ' + key);
      }
      i = j;
    }
    return out;
  }
  return resolve(value, []);
}
""", [
    ("resolvePlaceholders('jdbc://${db.host}:${db.port:5432}', {'db.host': 'pg'})", "'jdbc://pg:5432'"),
    ("resolvePlaceholders('${url}', {url: 'http://${host}', host: 'a'})", "'http://a'"),
    ("resolvePlaceholders('${a:${b:x}}', {})", "'x'"),
    ("resolvePlaceholders('${a:${b:x}}-', {b: 'y'})", "'y-'"),
    ("resolvePlaceholders('[${k:}] ${u:http://h}', {})", "'[] http://h'"),
    ("resolvePlaceholders('${n} ${n}', {n: 1})", "'1 1'"),
    (err("resolvePlaceholders('${missing}', {})"), "'unresolved: missing'"),
    (err("resolvePlaceholders('${a}', {a: '${b}', b: '${a}'})"), "'circular: a'"),
])

lab("023-operate-spring-boot-3", "Spring Boot: property name to environment variable", r"""
Implement envVarName(property) using Spring Boot relaxed binding rules.
A list index such as servers[0] becomes _0_ (without a trailing underscore at the end of the name). Dots become underscores,
dashes are removed, and the result is upper-cased. Underscores already in the name are kept. camelCase letters are not split.
An empty string throws Error('empty property').
""", r"""
function envVarName(property) {
  if (!property) throw new Error('empty property');
  return property.replace(/\[(\d+)\]/g, '.$1').replace(/-/g, '').replace(/\./g, '_').toUpperCase();
}
""", [
    ("envVarName('spring.datasource.url')", "'SPRING_DATASOURCE_URL'"),
    ("envVarName('spring.main.log-startup-info')", "'SPRING_MAIN_LOGSTARTUPINFO'"),
    ("envVarName('my.servers[0].host-name')", "'MY_SERVERS_0_HOSTNAME'"),
    ("envVarName('my.ports[12]')", "'MY_PORTS_12'"),
    ("envVarName('app.maxPool_size')", "'APP_MAXPOOL_SIZE'"),
    ("envVarName('grid[1][2].v')", "'GRID_1_2_V'"),
    (err("envVarName('')"), "'empty property'"),
])

lab("033-operate-spring-boot-4", "Spring Boot: merge profile-specific configuration", r"""
Implement effectiveConfig(documents, activeProfiles) like layered application-{profile} files.
documents is a list of {profile, props}; profile is null for the default documents. Start with all default documents in order,
then for each active profile in the order given apply that profile's documents in order. Later values override earlier ones
per key. If activeProfiles is empty, use the profile 'default'. Return a new flat object and do not modify the input.
""", r"""
function effectiveConfig(documents, activeProfiles) {
  const out = {};
  const profiles = activeProfiles.length ? activeProfiles : ['default'];
  for (const profile of [null, ...profiles]) {
    for (const d of documents) if (d.profile === profile) Object.assign(out, d.props);
  }
  return out;
}
""", [
    ("effectiveConfig([{profile: 'prod', props: {db: 'p'}}, {profile: null, props: {db: 'h2', port: 8080}}], ['prod'])", "{db: 'p', port: 8080}"),
    ("effectiveConfig([{profile: 'a', props: {x: 'a'}}, {profile: 'b', props: {x: 'b'}}], ['b', 'a'])", "{x: 'a'}"),
    ("effectiveConfig([{profile: 'default', props: {x: 1}}, {profile: 'dev', props: {x: 2}}], [])", "{x: 1}"),
    ("effectiveConfig([{profile: 'default', props: {x: 1}}, {profile: null, props: {y: 2}}], ['dev'])", "{y: 2}"),
    ("(() => { const d = [{profile: null, props: {a: 1}}, {profile: 'q', props: {a: 2}}]; effectiveConfig(d, ['q']); return d[0].props.a; })()", "1"),
])

lab("043-operate-spring-boot-5", "Spring Boot: bind flat properties to an object", r"""
Implement bindProperties(props, prefix) like @ConfigurationProperties.
Take the keys of props that start with prefix + '.' and build a nested object from the rest of each key: dots create nested
objects, name[0] creates array entries, and dashed segments are converted to camelCase (max-size becomes maxSize). Values are
kept as given. Keys outside the prefix are ignored; if none match return {}.
""", r"""
function bindProperties(props, prefix) {
  const out = {};
  for (const [key, value] of Object.entries(props)) {
    if (!key.startsWith(prefix + '.')) continue;
    const path = key.slice(prefix.length + 1).replace(/\[(\d+)\]/g, '.$1').split('.')
      .map(s => s.replace(/-([a-z0-9])/g, (_, c) => c.toUpperCase()));
    let node = out;
    path.forEach((seg, i) => {
      if (i === path.length - 1) { node[seg] = value; return; }
      if (!(seg in node)) node[seg] = /^\d+$/.test(path[i + 1]) ? [] : {};
      node = node[seg];
    });
  }
  return out;
}
""", [
    ("bindProperties({'app.pool.max-size': '10', 'app.name': 'x', 'other.name': 'y'}, 'app')", "{pool: {maxSize: '10'}, name: 'x'}"),
    ("bindProperties({'app.hosts[0]': 'a', 'app.hosts[1]': 'b'}, 'app')", "{hosts: ['a', 'b']}"),
    ("bindProperties({'q.nodes[0].host-name': 'a', 'q.nodes[1].host-name': 'b', 'q.nodes[0].port': 1}, 'q')", "{nodes: [{hostName: 'a', port: 1}, {hostName: 'b'}]}"),
    ("bindProperties({'application.x': 1, 'app': 2}, 'app')", "{}"),
    ("bindProperties({'a.b.c.d': true}, 'a.b')", "{c: {d: true}}"),
])

lab("053-operate-spring-boot-6", "Actuator: aggregate component health", r"""
Implement aggregateHealth(components) like the Actuator health endpoint.
components maps a name to a status: DOWN, OUT_OF_SERVICE, UP, UNKNOWN or a custom string. The overall status is the first of
DOWN, OUT_OF_SERVICE, UP, UNKNOWN that appears among the components; custom statuses are ignored for this; if none appears it is
UNKNOWN. Return {status, http, failing} where http is 503 for DOWN and OUT_OF_SERVICE and 200 otherwise, and failing is the
sorted names of components that are DOWN or OUT_OF_SERVICE.
""", r"""
function aggregateHealth(components) {
  const values = Object.values(components);
  const status = ['DOWN', 'OUT_OF_SERVICE', 'UP', 'UNKNOWN'].find(s => values.includes(s)) || 'UNKNOWN';
  const bad = ['DOWN', 'OUT_OF_SERVICE'];
  return {
    status,
    http: bad.includes(status) ? 503 : 200,
    failing: Object.keys(components).filter(n => bad.includes(components[n])).sort(),
  };
}
""", [
    ("aggregateHealth({db: 'DOWN', disk: 'UP', redis: 'OUT_OF_SERVICE'})", "{status: 'DOWN', http: 503, failing: ['db', 'redis']}"),
    ("aggregateHealth({a: 'UP', b: 'UNKNOWN'})", "{status: 'UP', http: 200, failing: []}"),
    ("aggregateHealth({a: 'UP', mq: 'OUT_OF_SERVICE'})", "{status: 'OUT_OF_SERVICE', http: 503, failing: ['mq']}"),
    ("aggregateHealth({})", "{status: 'UNKNOWN', http: 200, failing: []}"),
    ("aggregateHealth({a: 'DEGRADED'})", "{status: 'UNKNOWN', http: 200, failing: []}"),
    ("aggregateHealth({a: 'DEGRADED', b: 'UP'}).status", "'UP'"),
])

lab("063-operate-spring-boot-7", "Actuator: compute exposed web endpoints", r"""
Implement exposedEndpoints(available, include, exclude) for management.endpoints.web.exposure.
available is a list of endpoint ids. include and exclude are comma-separated strings; * means all, names are trimmed and
compared ignoring case. When include is missing or empty it is 'health'. exclude wins over include. Return the URL paths
'/actuator/<id>' for exposed ids, in the order of available.
""", r"""
function exposedEndpoints(available, include, exclude) {
  const list = s => (s || '').split(',').map(x => x.trim().toLowerCase()).filter(Boolean);
  const inc = list(include).length ? list(include) : ['health'];
  const exc = list(exclude);
  const has = (set, id) => set.includes('*') || set.includes(id.toLowerCase());
  return available.filter(id => has(inc, id) && !has(exc, id)).map(id => '/actuator/' + id);
}
""", [
    ("exposedEndpoints(['health', 'info', 'env'], 'health, info')", "['/actuator/health', '/actuator/info']"),
    ("exposedEndpoints(['env', 'health'])", "['/actuator/health']"),
    ("exposedEndpoints(['health', 'env', 'heapdump'], '*', 'ENV,heapdump')", "['/actuator/health']"),
    ("exposedEndpoints(['health', 'info'], '*', '*')", "[]"),
    ("exposedEndpoints(['info', 'threadDump'], 'threaddump', '')", "['/actuator/threadDump']"),
    ("exposedEndpoints(['info'], '')", "[]"),
])

lab("073-operate-spring-boot-8", "Spring: choose the bean to autowire", r"""
Implement resolveBean(beans, type, injectionName, qualifier) like Spring autowiring by type.
beans is a list of {name, types: [...], primary?}. Candidates are beans whose types include type. If qualifier is given, only
the candidate with that name qualifies; none means error. Otherwise: a single candidate wins; else the single primary one;
else, if no candidate is primary, the candidate named injectionName. Return the bean name. Errors: no candidate throws
Error('NoSuchBeanDefinitionException'); several that cannot be narrowed (including two primaries) throw
Error('NoUniqueBeanDefinitionException').
""", r"""
function resolveBean(beans, type, injectionName, qualifier) {
  let found = beans.filter(b => b.types.includes(type));
  if (qualifier) found = found.filter(b => b.name === qualifier);
  if (!found.length) throw new Error('NoSuchBeanDefinitionException');
  if (found.length === 1) return found[0].name;
  const primary = found.filter(b => b.primary);
  if (primary.length === 1) return primary[0].name;
  if (!primary.length && found.some(b => b.name === injectionName)) return injectionName;
  throw new Error('NoUniqueBeanDefinitionException');
}
""", [
    ("resolveBean([{name: 'hikari', types: ['DataSource'], primary: true}, {name: 'readOnly', types: ['DataSource']}], 'DataSource', 'readOnly')", "'hikari'"),
    ("resolveBean([{name: 'a', types: ['T']}, {name: 'b', types: ['T']}], 'T', 'b')", "'b'"),
    ("resolveBean([{name: 'a', types: ['T'], primary: true}, {name: 'b', types: ['T']}], 'T', 'a', 'b')", "'b'"),
    ("resolveBean([{name: 'only', types: ['X', 'T']}], 'T', 'zzz')", "'only'"),
    (err("resolveBean([{name: 'a', types: ['T']}], 'U', 'a')"), "'NoSuchBeanDefinitionException'"),
    (err("resolveBean([{name: 'a', types: ['T']}], 'T', 'a', 'nope')"), "'NoSuchBeanDefinitionException'"),
    (err("resolveBean([{name: 'a', types: ['T']}, {name: 'b', types: ['T']}], 'T', 'c')"), "'NoUniqueBeanDefinitionException'"),
    (err("resolveBean([{name: 'a', types: ['T'], primary: true}, {name: 'b', types: ['T'], primary: true}], 'T', 'a')"), "'NoUniqueBeanDefinitionException'"),
])

lab("083-operate-spring-boot-9", "Spring Boot: parse a Duration property", r"""
Implement durationMillis(value) for Spring Boot duration settings.
Accept an integer (milliseconds) or an integer followed by a unit: ns, us, ms, s, m, h or d (case-insensitive, no spaces,
optional leading + or -). Also accept the ISO form PT#H#M#S with at least one of H, M, S (integers, case-insensitive).
Return milliseconds; results from ns and us are truncated toward zero. Surrounding whitespace is ignored. Anything else throws
Error('invalid duration').
""", r"""
function durationMillis(value) {
  const s = String(value).trim().toLowerCase();
  const simple = /^([+-]?\d+)(ns|us|ms|s|m|h|d)?$/.exec(s);
  if (simple) {
    const factor = { ns: 1e-6, us: 1e-3, ms: 1, s: 1000, m: 60000, h: 3600000, d: 86400000 }[simple[2] || 'ms'];
    return Math.trunc(Number(simple[1]) * factor) + 0;
  }
  const iso = /^pt(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/.exec(s);
  if (iso && s !== 'pt') return (Number(iso[1] || 0) * 3600 + Number(iso[2] || 0) * 60 + Number(iso[3] || 0)) * 1000;
  throw new Error('invalid duration');
}
""", [
    ("durationMillis('30s')", "30000"),
    ("durationMillis('500')", "500"),
    ("durationMillis(' 2H ')", "7200000"),
    ("durationMillis('1500us')", "1"),
    ("durationMillis('-5m')", "-300000"),
    ("durationMillis('PT1H30M')", "5400000"),
    ("durationMillis('pt45s')", "45000"),
    ("durationMillis('1d')", "86400000"),
    (err("durationMillis('PT')"), "'invalid duration'"),
    (err("durationMillis('1.5s')"), "'invalid duration'"),
    (err("durationMillis('10 s')"), "'invalid duration'"),
])

lab("093-operate-spring-boot-10", "Spring Boot: evaluate @ConditionalOnProperty", r"""
Implement conditionMatches(props, condition) for @ConditionalOnProperty.
condition is {prefix?, name, havingValue?, matchIfMissing?} where name is a string or an array. Each full key is prefix + '.' +
name (just name when there is no prefix). All names must match. A missing key matches only if matchIfMissing is true. A present
key matches, when havingValue is a non-empty string, if it equals havingValue ignoring case; otherwise if its value is not
"false" ignoring case (an empty value matches). Values may be booleans or numbers; compare their String() form.
""", r"""
function conditionMatches(props, condition) {
  const { prefix, name, havingValue, matchIfMissing = false } = condition;
  return [].concat(name).every(n => {
    const key = prefix ? prefix + '.' + n : n;
    if (!Object.hasOwn(props, key)) return matchIfMissing;
    const v = String(props[key]).toLowerCase();
    return havingValue ? v === havingValue.toLowerCase() : v !== 'false';
  });
}
""", [
    ("conditionMatches({'cache.enabled': 'TRUE'}, {prefix: 'cache', name: 'enabled', havingValue: 'true'})", "true"),
    ("conditionMatches({}, {name: 'x'})", "false"),
    ("conditionMatches({}, {name: 'x', matchIfMissing: true})", "true"),
    ("conditionMatches({'f': false}, {name: 'f', matchIfMissing: true})", "false"),
    ("conditionMatches({'f': ''}, {name: 'f'})", "true"),
    ("conditionMatches({'f': 'no'}, {name: 'f'})", "true"),
    ("conditionMatches({'p.a': '1', 'p.b': 'false'}, {prefix: 'p', name: ['a', 'b']})", "false"),
    ("conditionMatches({'p.a': '1'}, {prefix: 'p', name: ['a', 'b'], matchIfMissing: true})", "true"),
    ("conditionMatches({'mode': 'fast'}, {name: 'mode', havingValue: 'safe'})", "false"),
])

# ---------------------------------------------------------------- Learn / learn-maven

lab("011-learn-maven-2", "Maven: compare version strings", r"""
Implement compareVersions(a, b) returning -1, 0 or 1 for simple Maven versions.
A version is dot-separated numbers with an optional -qualifier. Compare the numbers numerically, treating missing parts as 0
(1.0 equals 1.0.0). If the numbers are equal, rank the qualifier: alpha < beta < rc < SNAPSHOT < none (release),
ignoring case.
""", r"""
function compareVersions(a, b) {
  const rank = { alpha: 0, beta: 1, rc: 2, snapshot: 3, '': 4 };
  const parse = v => {
    const [nums, q = ''] = v.split('-');
    return { nums: nums.split('.').map(Number), q: rank[q.toLowerCase()] };
  };
  const x = parse(a);
  const y = parse(b);
  for (let i = 0; i < Math.max(x.nums.length, y.nums.length); i += 1) {
    const diff = (x.nums[i] || 0) - (y.nums[i] || 0);
    if (diff) return Math.sign(diff);
  }
  return Math.sign(x.q - y.q);
}
""", [
    ("compareVersions('1.10.0', '1.9.3')", "1"),
    ("compareVersions('1.0', '1.0.0')", "0"),
    ("compareVersions('2.0-SNAPSHOT', '2.0')", "-1"),
    ("compareVersions('2.0-rc', '2.0-SNAPSHOT')", "-1"),
    ("compareVersions('2.0-beta', '2.0-ALPHA')", "1"),
    ("compareVersions('1.0.1-alpha', '1.0')", "1"),
    ("compareVersions('1.2', '1.2.1')", "-1"),
])

lab("021-learn-maven-3", "Maven: scope of a transitive dependency", r"""
Implement transitiveScope(direct, transitive) using Maven's scope table.
direct is the scope of your dependency (compile, provided, runtime or test); transitive is the scope that dependency declares
for its own dependency. provided and test transitive dependencies are not inherited (return null). For a compile transitive the
result is direct itself. For a runtime transitive the result is runtime when direct is compile, otherwise direct.
A missing scope (undefined or empty) means compile.
""", r"""
function transitiveScope(direct, transitive) {
  const d = direct || 'compile';
  const t = transitive || 'compile';
  if (t === 'provided' || t === 'test') return null;
  if (t === 'runtime' && d === 'compile') return 'runtime';
  return d;
}
""", [
    ("transitiveScope('test', 'compile')", "'test'"),
    ("transitiveScope('compile', 'runtime')", "'runtime'"),
    ("transitiveScope('provided', 'runtime')", "'provided'"),
    ("transitiveScope('compile', 'test')", "null"),
    ("transitiveScope('runtime', 'provided')", "null"),
    ("transitiveScope('', undefined)", "'compile'"),
    ("transitiveScope('runtime', 'compile')", "'runtime'"),
])

lab("031-learn-maven-4", "Maven: nearest-wins dependency mediation", r"""
Implement mediate(dependencies) returning the version Maven selects for each artifact.
dependencies is the list of your direct dependencies as {ga, version, deps?} where ga is "group:artifact" and deps lists that
dependency's own dependencies in the same shape. The declaration at the smallest depth wins; at equal depth the first one in
declaration order wins. Dependencies of a losing declaration are not considered. Return an object from ga to version.
""", r"""
function mediate(dependencies) {
  const chosen = {};
  let level = dependencies;
  while (level.length) {
    const next = [];
    for (const d of level) {
      if (Object.hasOwn(chosen, d.ga)) continue;
      chosen[d.ga] = d.version;
      next.push(...(d.deps || []));
    }
    level = next;
  }
  return chosen;
}
""", [
    ("mediate([{ga: 'a:a', version: '1', deps: [{ga: 'c:c', version: '1.0'}]}, {ga: 'c:c', version: '2.0'}])", "{'a:a': '1', 'c:c': '2.0'}"),
    ("mediate([{ga: 'a:a', version: '1', deps: [{ga: 'c:c', version: '1.0'}]}, {ga: 'b:b', version: '1', deps: [{ga: 'c:c', version: '3.0'}]}])", "{'a:a': '1', 'b:b': '1', 'c:c': '1.0'}"),
    ("mediate([{ga: 'x:x', version: '1', deps: [{ga: 'y:y', version: '1', deps: [{ga: 'z:z', version: 'deep'}]}]}, {ga: 'w:w', version: '1', deps: [{ga: 'z:z', version: 'near'}]}])['z:z']", "'near'"),
    ("mediate([{ga: 'a:a', version: '1'}, {ga: 'b:b', version: '1', deps: [{ga: 'a:a', version: '9', deps: [{ga: 'n:n', version: '1'}]}]}])", "{'a:a': '1', 'b:b': '1'}"),
    ("mediate([])", "{}"),
])

lab("041-learn-maven-5", "Maven: phases run by a lifecycle command", r"""
Implement phasesToRun(args) for a command such as ['clean', 'package'].
The default lifecycle, in order, is: validate, compile, test, package, verify, install, deploy. The clean lifecycle is:
pre-clean, clean, post-clean. Each argument runs its lifecycle from the first phase up to and including the named phase, and the
results are concatenated in argument order. An unknown phase throws Error('unknown phase: <name>').
""", r"""
function phasesToRun(args) {
  const lifecycles = [['validate', 'compile', 'test', 'package', 'verify', 'install', 'deploy'], ['pre-clean', 'clean', 'post-clean']];
  return args.flatMap(name => {
    const cycle = lifecycles.find(c => c.includes(name));
    if (!cycle) throw new Error('unknown phase: ' + name);
    return cycle.slice(0, cycle.indexOf(name) + 1);
  });
}
""", [
    ("phasesToRun(['clean', 'test'])", "['pre-clean', 'clean', 'validate', 'compile', 'test']"),
    ("phasesToRun(['package'])", "['validate', 'compile', 'test', 'package']"),
    ("phasesToRun(['deploy']).length", "7"),
    ("phasesToRun([])", "[]"),
    ("phasesToRun(['compile', 'compile'])", "['validate', 'compile', 'validate', 'compile']"),
    (err("phasesToRun(['clean', 'build'])"), "'unknown phase: build'"),
])

lab("051-learn-maven-6", "Maven: check a version against a range", r"""
Implement inVersionRange(version, range) for Maven range notation.
Versions are dot-separated numbers (missing parts are 0). range is [a,b], (a,b), [a,b), (a,b] where either bound may be empty
for unbounded, or [a] meaning exactly a. Square brackets include the bound, parentheses exclude it. A range without brackets is
a soft requirement and accepts any version.
""", r"""
function inVersionRange(version, range) {
  const cmp = (a, b) => {
    const x = a.split('.').map(Number);
    const y = b.split('.').map(Number);
    for (let i = 0; i < Math.max(x.length, y.length); i += 1) {
      const d = (x[i] || 0) - (y[i] || 0);
      if (d) return Math.sign(d);
    }
    return 0;
  };
  const m = /^([[(])(.*)([\])])$/.exec(range.trim());
  if (!m) return true;
  const bounds = m[2].split(',').map(s => s.trim());
  if (bounds.length === 1) return cmp(version, bounds[0]) === 0;
  const [lo, hi] = bounds;
  if (lo && cmp(version, lo) < (m[1] === '[' ? 0 : 1)) return false;
  if (hi && cmp(version, hi) > (m[3] === ']' ? 0 : -1)) return false;
  return true;
}
""", [
    ("inVersionRange('1.5', '[1.0,2.0)')", "true"),
    ("inVersionRange('2.0', '[1.0,2.0)')", "false"),
    ("inVersionRange('1.0', '(1.0,2.0]')", "false"),
    ("inVersionRange('2.0.0', '(1.0,2.0]')", "true"),
    ("inVersionRange('9.1', '[1.5,)')", "true"),
    ("inVersionRange('1.10', '(,1.9]')", "false"),
    ("inVersionRange('1.0.0', '[1.0]')", "true"),
    ("inVersionRange('1.1', '[1.0]')", "false"),
    ("inVersionRange('3.0', '1.0')", "true"),
])

lab("061-learn-maven-7", "Maven: apply dependencyManagement", r"""
Implement applyManagement(dependencies, managed) returning the effective dependency list.
Both are lists of {ga, version?, scope?}. For each dependency, a missing version or scope is filled from the managed entry with
the same ga; values declared on the dependency win. A missing scope after that is 'compile'. A dependency that still has no
version throws Error('missing version: <ga>'). Entries only in managed are not added. Return new {ga, version, scope} objects
in dependency order.
""", r"""
function applyManagement(dependencies, managed) {
  return dependencies.map(d => {
    const m = managed.find(x => x.ga === d.ga) || {};
    const version = d.version || m.version;
    if (!version) throw new Error('missing version: ' + d.ga);
    return { ga: d.ga, version, scope: d.scope || m.scope || 'compile' };
  });
}
""", [
    ("applyManagement([{ga: 'o:junit'}], [{ga: 'o:junit', version: '5.10', scope: 'test'}])", "[{ga: 'o:junit', version: '5.10', scope: 'test'}]"),
    ("applyManagement([{ga: 'a:b', version: '2', scope: 'runtime'}], [{ga: 'a:b', version: '1', scope: 'test'}])", "[{ga: 'a:b', version: '2', scope: 'runtime'}]"),
    ("applyManagement([{ga: 'a:b', version: '2'}], [{ga: 'c:d', version: '1'}])", "[{ga: 'a:b', version: '2', scope: 'compile'}]"),
    ("applyManagement([], [{ga: 'c:d', version: '1'}])", "[]"),
    (err("applyManagement([{ga: 'x:y'}], [{ga: 'x:y', scope: 'test'}])"), "'missing version: x:y'"),
])

lab("071-learn-maven-8", "Maven: parse a plugin goal from the command line", r"""
Implement parseGoal(arg) for direct plugin invocations.
Accept prefix:goal, groupId:artifactId:goal or groupId:artifactId:version:goal, each optionally followed by @executionId.
Return {groupId, artifactId, version, goal, executionId}. For the prefix form, groupId is 'org.apache.maven.plugins' and
artifactId is 'maven-<prefix>-plugin'. Missing version and executionId are null. An argument with no colon is a lifecycle phase:
return null. Empty parts or more than four parts throw Error('invalid goal').
""", r"""
function parseGoal(arg) {
  if (!arg.includes(':')) return null;
  const at = arg.indexOf('@');
  const parts = (at < 0 ? arg : arg.slice(0, at)).split(':');
  const executionId = at < 0 ? null : arg.slice(at + 1);
  if (parts.length > 4 || parts.some(p => !p) || executionId === '') throw new Error('invalid goal');
  const goal = parts.pop();
  if (parts.length === 1) return { groupId: 'org.apache.maven.plugins', artifactId: 'maven-' + parts[0] + '-plugin', version: null, goal, executionId };
  return { groupId: parts[0], artifactId: parts[1], version: parts[2] || null, goal, executionId };
}
""", [
    ("parseGoal('dependency:tree')", "{groupId: 'org.apache.maven.plugins', artifactId: 'maven-dependency-plugin', version: null, goal: 'tree', executionId: null}"),
    ("parseGoal('org.flywaydb:flyway-maven-plugin:migrate')", "{groupId: 'org.flywaydb', artifactId: 'flyway-maven-plugin', version: null, goal: 'migrate', executionId: null}"),
    ("parseGoal('g:a:1.2:run@nightly')", "{groupId: 'g', artifactId: 'a', version: '1.2', goal: 'run', executionId: 'nightly'}"),
    ("parseGoal('package')", "null"),
    (err("parseGoal('a::b')"), "'invalid goal'"),
    (err("parseGoal('a:b:c:d:e')"), "'invalid goal'"),
    (err("parseGoal('help:system@')"), "'invalid goal'"),
])

lab("081-learn-maven-9", "Maven: prune a dependency tree with exclusions", r"""
Implement applyExclusions(node) for one declared dependency and its <exclusions>.
node is {ga, exclusions?, deps?}; deps are the transitive dependencies in the same shape. An exclusion is "group:artifact" where
either side may be *. A node's exclusions apply to everything below it (not to itself), together with those inherited from above.
An excluded node is removed with its whole subtree. Return the remaining ga strings in depth-first order, starting with node.ga.
""", r"""
function applyExclusions(node) {
  const out = [];
  function walk(n, excluded) {
    out.push(n.ga);
    const all = excluded.concat(n.exclusions || []);
    for (const child of n.deps || []) {
      const [g, a] = child.ga.split(':');
      const hit = all.some(x => {
        const [xg, xa] = x.split(':');
        return (xg === '*' || xg === g) && (xa === '*' || xa === a);
      });
      if (!hit) walk(child, all);
    }
  }
  walk(node, []);
  return out;
}
""", [
    ("applyExclusions({ga: 's:web', exclusions: ['log:logback'], deps: [{ga: 's:core'}, {ga: 'log:logback', deps: [{ga: 'log:api'}]}]})", "['s:web', 's:core']"),
    ("applyExclusions({ga: 'a:a', exclusions: ['x:z'], deps: [{ga: 'b:b', deps: [{ga: 'x:z'}, {ga: 'x:y'}]}]})", "['a:a', 'b:b', 'x:y']"),
    ("applyExclusions({ga: 'a:a', exclusions: ['*:*'], deps: [{ga: 'b:b'}]})", "['a:a']"),
    ("applyExclusions({ga: 'a:a', deps: [{ga: 'b:b', exclusions: ['c:*'], deps: [{ga: 'c:one'}]}, {ga: 'c:two'}]})", "['a:a', 'b:b', 'c:two']"),
    ("applyExclusions({ga: 'g:n', exclusions: ['*:n'], deps: [{ga: 'h:n'}, {ga: 'h:m'}]})", "['g:n', 'h:m']"),
    ("applyExclusions({ga: 'solo:x'})", "['solo:x']"),
])

lab("091-learn-maven-10", "Maven: choose the deployment repository", r"""
Implement deployTarget(version, distribution, existing) for mvn deploy.
distribution is {repository, snapshotRepository?} holding URLs. A version ending in -SNAPSHOT goes to snapshotRepository, or
repository when there is none; any other version goes to repository. existing is a list of versions already released: deploying
a non-snapshot version found there throws Error('release already exists'). Snapshots may be redeployed. A version containing
"SNAPSHOT" anywhere other than as the -SNAPSHOT suffix throws Error('bad version').
""", r"""
function deployTarget(version, distribution, existing) {
  const snapshot = version.endsWith('-SNAPSHOT');
  if (!snapshot && version.includes('SNAPSHOT')) throw new Error('bad version');
  if (!snapshot && existing.includes(version)) throw new Error('release already exists');
  return (snapshot && distribution.snapshotRepository) || distribution.repository;
}
""", [
    ("deployTarget('1.0-SNAPSHOT', {repository: 'rel', snapshotRepository: 'snap'}, [])", "'snap'"),
    ("deployTarget('1.0', {repository: 'rel', snapshotRepository: 'snap'}, ['0.9'])", "'rel'"),
    ("deployTarget('2.0-SNAPSHOT', {repository: 'rel'}, [])", "'rel'"),
    ("deployTarget('1.0-SNAPSHOT', {repository: 'r', snapshotRepository: 's'}, ['1.0-SNAPSHOT'])", "'s'"),
    (err("deployTarget('1.0', {repository: 'r'}, ['1.0'])"), "'release already exists'"),
    (err("deployTarget('1.0-SNAPSHOT-2', {repository: 'r'}, [])"), "'bad version'"),
])

# ---------------------------------------------------------------- Optimize / automation-jvm-memory

lab("017-automation-jvm-memory-2", "JVM: parse memory size options", r"""
Implement parseMemory(option) returning the number of bytes of a JVM size such as -Xmx512m.
Accept an optional prefix -Xmx, -Xms, -Xss or -Xmn (or any -XX:Name= prefix), then digits and an optional unit k, m, g or t in
either case (powers of 1024). No unit means bytes. Anything else, including decimals and units like MB, throws
Error('invalid size: <option>').
""", r"""
function parseMemory(option) {
  const m = /^(?:-X(?:mx|ms|ss|mn)|-XX:\w+=)?(\d+)([kmgt]?)$/i.exec(option);
  if (!m) throw new Error('invalid size: ' + option);
  return Number(m[1]) * 1024 ** ' kmgt'.indexOf(m[2].toLowerCase() || ' ');
}
""", [
    ("parseMemory('-Xmx512m')", "536870912"),
    ("parseMemory('2G')", "2147483648"),
    ("parseMemory('-Xss256k')", "262144"),
    ("parseMemory('-XX:MaxMetaspaceSize=1g')", "1073741824"),
    ("parseMemory('4096')", "4096"),
    (err("parseMemory('-Xmx1.5g')"), "'invalid size: -Xmx1.5g'"),
    (err("parseMemory('-Xmx2GB')"), "'invalid size: -Xmx2GB'"),
    (err("parseMemory('-Xmx')"), "'invalid size: -Xmx'"),
])

lab("027-automation-jvm-memory-3", "JVM: size the heap for a container", r"""
Implement containerJvmFlags(limitMb, nonHeapMb) that returns the flags for a service in a container.
Reserve nonHeapMb for metaspace, threads and buffers. The heap is the smaller of floor(limitMb * 0.75) and limitMb - nonHeapMb.
If the heap would be under 128 throw Error('container too small'). Return ['-Xms<h>m', '-Xmx<h>m', '-XX:+<gc>'] where gc is
UseG1GC when the heap is at least 2048, otherwise UseSerialGC; when the heap is 32768 or more use UseZGC.
""", r"""
function containerJvmFlags(limitMb, nonHeapMb) {
  const heap = Math.min(Math.floor(limitMb * 0.75), limitMb - nonHeapMb);
  if (heap < 128) throw new Error('container too small');
  const gc = heap >= 32768 ? 'UseZGC' : heap >= 2048 ? 'UseG1GC' : 'UseSerialGC';
  return ['-Xms' + heap + 'm', '-Xmx' + heap + 'm', '-XX:+' + gc];
}
""", [
    ("containerJvmFlags(4096, 512)", "['-Xms3072m', '-Xmx3072m', '-XX:+UseG1GC']"),
    ("containerJvmFlags(1024, 500)", "['-Xms524m', '-Xmx524m', '-XX:+UseSerialGC']"),
    ("containerJvmFlags(2731, 100)[2]", "'-XX:+UseG1GC'"),
    ("containerJvmFlags(2730, 100)[2]", "'-XX:+UseSerialGC'"),
    ("containerJvmFlags(65536, 1024)", "['-Xms49152m', '-Xmx49152m', '-XX:+UseZGC']"),
    ("containerJvmFlags(428, 300)[1]", "'-Xmx128m'"),
    (err("containerJvmFlags(400, 300)"), "'container too small'"),
])

lab("037-automation-jvm-memory-4", "GC log: parse a pause line", r"""
Implement parseGcPause(line) for unified GC logging lines such as
"[12.345s][info][gc] GC(7) Pause Young (Normal) (G1 Evacuation Pause) 512M->128M(1024M) 8.512ms".
Return {time, id, type, before, after, total, ms}: time is the uptime in seconds, id the GC number, type the word after Pause
(Young, Full, Remark, Cleanup), the three sizes in megabytes (K, M or G suffix, 1024 based), ms the pause. Numbers are numbers.
Return null for any line without "Pause" followed by sizes and a duration (for example concurrent cycle lines).
""", r"""
function parseGcPause(line) {
  const m = /^\[([\d.]+)s\].*GC\((\d+)\) Pause (\w+).*?\s(\d+)([KMG])->(\d+)([KMG])\((\d+)([KMG])\) ([\d.]+)ms$/.exec(line);
  if (!m) return null;
  const mb = (n, u) => Number(n) * { K: 1 / 1024, M: 1, G: 1024 }[u];
  return { time: Number(m[1]), id: Number(m[2]), type: m[3], before: mb(m[4], m[5]), after: mb(m[6], m[7]), total: mb(m[8], m[9]), ms: Number(m[10]) };
}
""", [
    ("parseGcPause('[12.345s][info][gc] GC(7) Pause Young (Normal) (G1 Evacuation Pause) 512M->128M(1024M) 8.512ms')", "{time: 12.345, id: 7, type: 'Young', before: 512, after: 128, total: 1024, ms: 8.512}"),
    ("parseGcPause('[99.000s][info][gc] GC(40) Pause Full (System.gc()) 2G->1G(4G) 350.000ms')", "{time: 99, id: 40, type: 'Full', before: 2048, after: 1024, total: 4096, ms: 350}"),
    ("parseGcPause('[1.000s][info][gc] GC(0) Pause Remark 2048K->1024K(8M) 1.500ms')", "{time: 1, id: 0, type: 'Remark', before: 2, after: 1, total: 8, ms: 1.5}"),
    ("parseGcPause('[5.000s][info][gc] GC(3) Concurrent Mark Cycle 12.000ms')", "null"),
    ("parseGcPause('[0.010s][info][gc] Using G1')", "null"),
])

lab("047-automation-jvm-memory-5", "GC: compute pause overhead and breaches", r"""
Implement gcReport(pauses, uptimeSeconds, maxPauseMs) from a list of pause durations in milliseconds.
Return {count, totalMs, maxMs, p95Ms, throughput, breaches}. totalMs is the sum; p95Ms is the nearest-rank 95th percentile
(sorted ascending, element ceil(0.95 * n) counting from 1); throughput is the percentage of time not paused,
100 * (1 - totalMs / (uptimeSeconds * 1000)), rounded to 2 decimals; breaches counts pauses strictly above maxPauseMs.
With no pauses the pause numbers are 0 and throughput is 100.
""", r"""
function gcReport(pauses, uptimeSeconds, maxPauseMs) {
  const s = pauses.slice().sort((a, b) => a - b);
  const total = s.reduce((a, b) => a + b, 0);
  return {
    count: s.length,
    totalMs: total,
    maxMs: s.length ? s[s.length - 1] : 0,
    p95Ms: s.length ? s[Math.ceil(95 * s.length / 100) - 1] : 0,
    throughput: Math.round((100 - total / (uptimeSeconds * 10)) * 100) / 100,
    breaches: s.filter(p => p > maxPauseMs).length,
  };
}
""", [
    ("gcReport([10, 200, 30], 60, 100)", "{count: 3, totalMs: 240, maxMs: 200, p95Ms: 200, throughput: 99.6, breaches: 1}"),
    ("gcReport([], 10, 100)", "{count: 0, totalMs: 0, maxMs: 0, p95Ms: 0, throughput: 100, breaches: 0}"),
    ("gcReport(Array.from({length: 20}, (_, i) => 20 - i), 100, 20).p95Ms", "19"),
    ("gcReport([100, 100], 3, 100)", "{count: 2, totalMs: 200, maxMs: 100, p95Ms: 100, throughput: 93.33, breaches: 0}"),
    ("gcReport([9, 80, 1000], 10, 50).maxMs", "1000"),
])

lab("057-automation-jvm-memory-6", "JVM: detect a heap leak from post-GC usage", r"""
Implement heapTrend(samples, maxHeapMb) where samples are old-generation megabytes measured after each full GC, oldest first.
Return 'insufficient' with fewer than 4 samples. Return 'critical' if the last sample is at least 90 percent of maxHeapMb.
Otherwise return 'leak' when no sample is lower than the one before it and the last is at least 20 percent higher than the
first; else 'stable'.
""", r"""
function heapTrend(samples, maxHeapMb) {
  if (samples.length < 4) return 'insufficient';
  const last = samples[samples.length - 1];
  if (last * 10 >= maxHeapMb * 9) return 'critical';
  const rising = samples.every((v, i) => i === 0 || v >= samples[i - 1]);
  return rising && last * 10 >= samples[0] * 12 ? 'leak' : 'stable';
}
""", [
    ("heapTrend([100, 120, 130, 160], 1000)", "'leak'"),
    ("heapTrend([100, 300, 120, 160], 1000)", "'stable'"),
    ("heapTrend([100, 100, 100, 119], 1000)", "'stable'"),
    ("heapTrend([100, 100, 110, 120], 1000)", "'leak'"),
    ("heapTrend([950, 940, 930, 900], 1000)", "'critical'"),
    ("heapTrend([100, 200, 990], 1000)", "'insufficient'"),
])

lab("067-automation-jvm-memory-7", "JVM: derive generation sizes from ratios", r"""
Implement generationSizes(heapMb, newRatio, survivorRatio) returning {young, old, eden, survivor} in megabytes.
young is floor(heapMb / (newRatio + 1)) and old is the rest of the heap. Each of the two survivor spaces is
floor(young / (survivorRatio + 2)) and eden is young minus both survivors. All three arguments must be positive integers,
otherwise throw Error('invalid argument').
""", r"""
function generationSizes(heapMb, newRatio, survivorRatio) {
  if (![heapMb, newRatio, survivorRatio].every(n => Number.isInteger(n) && n > 0)) throw new Error('invalid argument');
  const young = Math.floor(heapMb / (newRatio + 1));
  const survivor = Math.floor(young / (survivorRatio + 2));
  return { young, old: heapMb - young, eden: young - 2 * survivor, survivor };
}
""", [
    ("generationSizes(3000, 2, 8)", "{young: 1000, old: 2000, eden: 800, survivor: 100}"),
    ("generationSizes(1024, 2, 8)", "{young: 341, old: 683, eden: 273, survivor: 34}"),
    ("generationSizes(512, 1, 6)", "{young: 256, old: 256, eden: 192, survivor: 32}"),
    ("generationSizes(100, 3, 30)", "{young: 25, old: 75, eden: 25, survivor: 0}"),
    (err("generationSizes(1024, 0, 8)"), "'invalid argument'"),
    (err("generationSizes(1024.5, 2, 8)"), "'invalid argument'"),
])

lab("077-automation-jvm-memory-8", "JVM: top classes from a jmap histogram", r"""
Implement topClasses(histogram, n) for the text printed by jmap -histo.
Data rows look like "   1:         12345       987654  [B (java.base@17)": rank, instance count, bytes, class name, optional
module in parentheses. Ignore header, separator and Total lines. Convert array descriptors to source form: [B byte[],
[C char[], [I int[], [J long[], [Lcom.x.Y; com.x.Y[], with one [] per leading bracket. Return the n rows with the most bytes
as {name, instances, bytes}, largest first, ties ordered by name.
""", r"""
function topClasses(histogram, n) {
  const prim = { B: 'byte', C: 'char', I: 'int', J: 'long', Z: 'boolean', S: 'short', F: 'float', D: 'double' };
  const readable = name => {
    const m = /^(\[+)(.+)$/.exec(name);
    if (!m) return name;
    const base = m[2].startsWith('L') ? m[2].slice(1, -1) : prim[m[2]];
    return base + '[]'.repeat(m[1].length);
  };
  const rows = [];
  for (const line of histogram.split('\n')) {
    const m = /^\s*\d+:\s+(\d+)\s+(\d+)\s+(\S+)/.exec(line);
    if (m) rows.push({ name: readable(m[3]), instances: Number(m[1]), bytes: Number(m[2]) });
  }
  return rows.sort((a, b) => b.bytes - a.bytes || (a.name < b.name ? -1 : 1)).slice(0, n);
}
""", [
    (r"topClasses(' num     #instances         #bytes  class name\n----\n   1:  10  400  java.lang.String (java.base@17)\n   2:  5  900  [B (java.base@17)\nTotal  15  1300', 2)", "[{name: 'byte[]', instances: 5, bytes: 900}, {name: 'java.lang.String', instances: 10, bytes: 400}]"),
    (r"topClasses('1: 1 50 [Ljava.lang.Object;\n2: 1 40 [[I', 5).map(r => r.name)", "['java.lang.Object[]', 'int[][]']"),
    (r"topClasses('1: 2 10 b.B\n2: 3 10 a.A\n3: 1 99 c.C', 2).map(r => r.name)", "['c.C', 'a.A']"),
    ("topClasses('Total 0 0', 3)", "[]"),
    (r"topClasses('1: 7 9 [J\n2: 1 100 x.Y', 1)", "[{name: 'x.Y', instances: 1, bytes: 100}]"),
])

lab("087-automation-jvm-memory-9", "JVM: resolve the effective command-line flags", r"""
Implement effectiveFlags(args) for a JVM argument list that may repeat options.
Return an object. -XX:+Name sets Name to true and -XX:-Name to false; -XX:Name=value sets Name to the value string;
-Xmx<v>, -Xms<v> and -Xss<v> set MaxHeapSize, InitialHeapSize and ThreadStackSize to <v>. -Dkey=value sets key
"-Dkey" to value (-Dkey alone gives ''). Later arguments override earlier ones. Parsing stops at the first argument that does
not start with - (the main class) or at -jar; other options are ignored.
""", r"""
function effectiveFlags(args) {
  const out = {};
  const short = { mx: 'MaxHeapSize', ms: 'InitialHeapSize', ss: 'ThreadStackSize' };
  for (const a of args) {
    if (a === '-jar' || a[0] !== '-') break;
    let m;
    if ((m = /^-XX:([+-])(\w+)$/.exec(a))) out[m[2]] = m[1] === '+';
    else if ((m = /^-XX:(\w+)=(.*)$/.exec(a))) out[m[1]] = m[2];
    else if ((m = /^-X(mx|ms|ss)(.+)$/.exec(a))) out[short[m[1]]] = m[2];
    else if ((m = /^-D([^=]+)(?:=(.*))?$/.exec(a))) out['-D' + m[1]] = m[2] || '';
  }
  return out;
}
""", [
    ("effectiveFlags(['-Xmx1g', '-XX:+UseG1GC', '-XX:MaxHeapSize=2g'])", "{MaxHeapSize: '2g', UseG1GC: true}"),
    ("effectiveFlags(['-XX:+UseStringDeduplication', '-XX:-UseStringDeduplication'])", "{UseStringDeduplication: false}"),
    ("effectiveFlags(['-Dapp.url=a=b', '-Ddebug', '-Xss1m'])", "{'-Dapp.url': 'a=b', '-Ddebug': '', ThreadStackSize: '1m'}"),
    ("effectiveFlags(['-Xms1g', '-jar', 'app.jar', '-Xmx9g'])", "{InitialHeapSize: '1g'}"),
    ("effectiveFlags(['-server', 'com.acme.Main', '-Dx=1'])", "{}"),
])

lab("097-automation-jvm-memory-10", "JVM: budget the number of platform threads", r"""
Implement maxThreads(config) for a container memory budget, all values in megabytes except stackKb.
config is {limit, heap, metaspace, codeCache, direct, stackKb, headroomPercent}. Headroom is that percentage of limit. The
memory left is limit - heap - metaspace - codeCache - direct - headroom. Return how many whole thread stacks of stackKb fit in
it (1 MB = 1024 KB). Defaults when a field is missing: metaspace 256, codeCache 240, direct = heap (the JVM default limit),
stackKb 1024, headroomPercent 10. If the remainder is negative return 0.
""", r"""
function maxThreads(config) {
  const { limit, heap, metaspace = 256, codeCache = 240, direct = heap, stackKb = 1024, headroomPercent = 10 } = config;
  const left = limit - heap - metaspace - codeCache - direct - limit * headroomPercent / 100;
  return left <= 0 ? 0 : Math.floor(left * 1024 / stackKb);
}
""", [
    ("maxThreads({limit: 4096, heap: 2048, direct: 256})", "886"),
    ("maxThreads({limit: 4096, heap: 1024})", "1142"),
    ("maxThreads({limit: 2000, heap: 1000, metaspace: 100, codeCache: 100, direct: 100, stackKb: 512, headroomPercent: 0})", "1400"),
    ("maxThreads({limit: 1024, heap: 800})", "0"),
    ("maxThreads({limit: 1000, heap: 500, direct: 0, metaspace: 0, codeCache: 0, stackKb: 2048, headroomPercent: 25})", "125"),
])

# ---------------------------------------------------------------- Build / build-gradle

lab("012-build-gradle-2", "Gradle: order tasks by their dependencies", r"""
Implement taskOrder(tasks, requested, excluded) like building the Gradle task graph.
tasks maps a task name to the list of tasks it depends on. Return the execution order for the requested tasks: each task after
all its dependencies, visiting requested tasks in the given order and dependencies in their listed order, each task once.
A task in excluded (as with -x, may be missing) is not run, and neither are dependencies reached only through it.
An unknown task throws Error('unknown task: <name>'); a cycle throws Error('circular dependency').
""", r"""
function taskOrder(tasks, requested, excluded) {
  const skip = new Set(excluded || []);
  const done = new Set();
  const active = new Set();
  const order = [];
  function visit(name) {
    if (skip.has(name) || done.has(name)) return;
    if (!Object.hasOwn(tasks, name)) throw new Error('unknown task: ' + name);
    if (active.has(name)) throw new Error('circular dependency');
    active.add(name);
    tasks[name].forEach(visit);
    active.delete(name);
    done.add(name);
    order.push(name);
  }
  requested.forEach(visit);
  return order;
}
""", [
    ("taskOrder({compile: [], test: ['compile'], jar: ['compile'], build: ['jar', 'test']}, ['build'])", "['compile', 'jar', 'test', 'build']"),
    ("taskOrder({compile: [], tc: [], test: ['compile', 'tc'], jar: ['compile'], build: ['jar', 'test']}, ['build'], ['test'])", "['compile', 'jar', 'build']"),
    ("taskOrder({clean: [], a: [], b: ['a']}, ['clean', 'b', 'a'])", "['clean', 'a', 'b']"),
    (err("taskOrder({a: []}, ['z'])"), "'unknown task: z'"),
    (err("taskOrder({a: ['b'], b: ['a']}, ['a'])"), "'circular dependency'"),
    ("taskOrder({a: []}, ['a'], ['a'])", "[]"),
])

lab("022-build-gradle-3", "Gradle: expand abbreviated task names", r"""
Implement resolveTaskName(input, tasks) for Gradle's camel-case abbreviations (cJ for compileJava).
An exact task name wins. Otherwise split both names before each capital letter; a task matches when it has at least as many
parts as the input and each input part is a prefix of the corresponding task part (case-sensitive). Return the single match.
No match throws Error('not found'); several throw Error('ambiguous: a, b') listing the matches sorted.
""", r"""
function resolveTaskName(input, tasks) {
  if (tasks.includes(input)) return input;
  const split = s => s.split(/(?=[A-Z])/);
  const want = split(input);
  const hits = tasks.filter(t => {
    const parts = split(t);
    return parts.length >= want.length && want.every((w, i) => parts[i].startsWith(w));
  });
  if (!hits.length) throw new Error('not found');
  if (hits.length > 1) throw new Error('ambiguous: ' + hits.sort().join(', '));
  return hits[0];
}
""", [
    ("resolveTaskName('cJ', ['compileJava', 'compileTestJava', 'classes'])", "'compileJava'"),
    ("resolveTaskName('test', ['testClasses', 'test'])", "'test'"),
    ("resolveTaskName('compTJ', ['compileJava', 'compileTestJava'])", "'compileTestJava'"),
    ("resolveTaskName('chec', ['check', 'jar'])", "'check'"),
    (err("resolveTaskName('c', ['compileJava', 'clean'])"), "'ambiguous: clean, compileJava'"),
    (err("resolveTaskName('cj', ['compileJava'])"), "'not found'"),
])

lab("032-build-gradle-4", "Gradle: parse dependency declarations", r"""
Implement parseDependency(line) for Groovy or Kotlin DSL declarations.
Accept: configuration 'group:artifact[:version][:classifier][@ext]' with single or double quotes, with or without parentheses
around the string, surrounding spaces allowed. Return {configuration, group, name, version, classifier, ext}: missing version
and classifier are null, missing ext is 'jar'. A project dependency such as implementation project(':core') returns
{configuration, project: ':core'}. Anything else returns null.
""", r"""
function parseDependency(line) {
  const text = line.trim();
  const p = /^(\w+)[\s(]+project\(\s*['"]([^'"]+)['"]\s*\)\s*\)?$/.exec(text);
  if (p) return { configuration: p[1], project: p[2] };
  const m = /^(\w+)(?:\s+|\s*\(\s*)(['"])([^'"]+)\2\s*\)?$/.exec(text);
  if (!m) return null;
  const [coords, ext = 'jar'] = m[3].split('@');
  const parts = coords.split(':');
  if (parts.length < 2 || parts.length > 4 || !parts[0] || !parts[1]) return null;
  return { configuration: m[1], group: parts[0], name: parts[1], version: parts[2] || null, classifier: parts[3] || null, ext };
}
""", [
    ("parseDependency(\"implementation 'com.google.guava:guava:33.0'\")", "{configuration: 'implementation', group: 'com.google.guava', name: 'guava', version: '33.0', classifier: null, ext: 'jar'}"),
    ("parseDependency('  testImplementation(\"org.x:y:1:tests@zip\") ')", "{configuration: 'testImplementation', group: 'org.x', name: 'y', version: '1', classifier: 'tests', ext: 'zip'}"),
    ("parseDependency(\"api 'org.slf4j:slf4j-api'\").version", "null"),
    ("parseDependency(\"implementation project(':libs:core')\")", "{configuration: 'implementation', project: ':libs:core'}"),
    ("parseDependency('api(project(\":core\"))')", "{configuration: 'api', project: ':core'}"),
    ("parseDependency(\"implementation 'justname'\")", "null"),
    ("parseDependency('apply plugin: \\'java\\'')", "null"),
])

lab("042-build-gradle-5", "Gradle: resolve a version conflict", r"""
Implement resolveVersion(requests) for all the requested versions of one module.
Each request is {version, strictly?, force?}; versions are dot-separated numbers. If any request has force: true, the first
forced version wins. Otherwise, if any has strictly: true, they must all name the same version (else throw
Error('conflicting strict versions')); that version wins, but if some request asks for a higher version throw
Error('strict version violated'). Otherwise the highest version wins (numeric comparison, missing parts are 0).
""", r"""
function resolveVersion(requests) {
  const cmp = (a, b) => {
    const x = a.split('.').map(Number);
    const y = b.split('.').map(Number);
    for (let i = 0; i < Math.max(x.length, y.length); i += 1) {
      const d = (x[i] || 0) - (y[i] || 0);
      if (d) return d;
    }
    return 0;
  };
  const forced = requests.find(r => r.force);
  if (forced) return forced.version;
  const highest = requests.map(r => r.version).reduce((a, b) => (cmp(b, a) > 0 ? b : a));
  const strict = requests.filter(r => r.strictly);
  if (!strict.length) return highest;
  if (strict.some(r => cmp(r.version, strict[0].version) !== 0)) throw new Error('conflicting strict versions');
  if (cmp(highest, strict[0].version) > 0) throw new Error('strict version violated');
  return strict[0].version;
}
""", [
    ("resolveVersion([{version: '1.9'}, {version: '1.10'}, {version: '1.2'}])", "'1.10'"),
    ("resolveVersion([{version: '2.0'}, {version: '1.0', force: true}, {version: '1.5', force: true}])", "'1.0'"),
    ("resolveVersion([{version: '1.5', strictly: true}, {version: '1.4'}])", "'1.5'"),
    (err("resolveVersion([{version: '1.5', strictly: true}, {version: '1.6'}])"), "'strict version violated'"),
    (err("resolveVersion([{version: '1.5', strictly: true}, {version: '1.4', strictly: true}])"), "'conflicting strict versions'"),
    ("resolveVersion([{version: '3'}])", "'3'"),
])

lab("052-build-gradle-6", "Gradle: list projects from settings includes", r"""
Implement includedProjects(settings) returning every project path declared by settings.gradle text.
Look at lines starting (after spaces) with include, in either form: include 'a', ':b:c' or include("a", "b"). includeBuild lines
and lines starting with // are ignored. Normalise each path to start with a colon. Including a nested path also creates its
parents (:libs:core creates :libs). Return the unique paths sorted, without the root ':'.
""", r"""
function includedProjects(settings) {
  const paths = new Set();
  for (const line of settings.split('\n')) {
    const m = /^\s*include(?=[\s(])(.*)$/.exec(line);
    if (!m) continue;
    for (const q of m[1].matchAll(/['"]([^'"]+)['"]/g)) {
      const parts = q[1].split(':').filter(Boolean);
      parts.forEach((_, i) => paths.add(':' + parts.slice(0, i + 1).join(':')));
    }
  }
  return [...paths].sort();
}
""", [
    (r"includedProjects('rootProject.name = \"x\"\ninclude \'app\', \':libs:core\'')", "[':app', ':libs', ':libs:core']"),
    (r"includedProjects('include(\"web\", \"api\")\ninclude(\"api\")')", "[':api', ':web']"),
    (r"includedProjects('// include \'old\'\nincludeBuild(\'../plugins\')')", "[]"),
    (r"includedProjects('  include \':a:b:c\'')", "[':a', ':a:b', ':a:b:c']"),
    ("includedProjects('')", "[]"),
])

lab("062-build-gradle-7", "Gradle: explain why a task is not up to date", r"""
Implement upToDateCheck(previous, current) comparing two task snapshots.
A snapshot is {inputs: {file: hash}, outputs: {file: hash}}; previous is null on the first run. Return the string
'UP-TO-DATE' if nothing changed, otherwise an array of reasons: with no previous run ['no history']; else, for inputs then
outputs, each sorted by file name: 'input added: f', 'input removed: f', 'input changed: f' (and likewise 'output ...').
""", r"""
function upToDateCheck(previous, current) {
  if (!previous) return ['no history'];
  const reasons = [];
  for (const [key, label] of [['inputs', 'input'], ['outputs', 'output']]) {
    const a = previous[key];
    const b = current[key];
    for (const f of [...new Set([...Object.keys(a), ...Object.keys(b)])].sort()) {
      if (!(f in a)) reasons.push(label + ' added: ' + f);
      else if (!(f in b)) reasons.push(label + ' removed: ' + f);
      else if (a[f] !== b[f]) reasons.push(label + ' changed: ' + f);
    }
  }
  return reasons.length ? reasons : 'UP-TO-DATE';
}
""", [
    ("upToDateCheck({inputs: {'A.java': '1'}, outputs: {'A.class': 'x'}}, {inputs: {'A.java': '2', 'B.java': '3'}, outputs: {'A.class': 'x'}})", "['input changed: A.java', 'input added: B.java']"),
    ("upToDateCheck({inputs: {a: '1'}, outputs: {o: '2'}}, {inputs: {a: '1'}, outputs: {o: '2'}})", "'UP-TO-DATE'"),
    ("upToDateCheck(null, {inputs: {}, outputs: {}})", "['no history']"),
    ("upToDateCheck({inputs: {a: '1'}, outputs: {o: '2'}}, {inputs: {a: '1'}, outputs: {}})", "['output removed: o']"),
    ("upToDateCheck({inputs: {z: '1'}, outputs: {b: '1'}}, {inputs: {}, outputs: {b: '2', a: '1'}})", "['input removed: z', 'output added: a', 'output changed: b']"),
])

lab("072-build-gradle-8", "Gradle: look up a property by precedence", r"""
Implement gradleProperty(name, sources) with Gradle's precedence.
sources is {commandLine, systemProps, env, userHome, project}, each an object that may be missing. In order of priority:
commandLine[name] (-P), systemProps['org.gradle.project.' + name], env['ORG_GRADLE_PROJECT_' + name],
userHome[name], project[name]. Exception: for names starting with 'org.gradle.' the order is commandLine, systemProps[name],
userHome, project (env is not consulted). Return {value, from} with from the source key, or null if unset.
An empty string is a set value.
""", r"""
function gradleProperty(name, sources) {
  const own = name.startsWith('org.gradle.');
  const order = own
    ? [['commandLine', name], ['systemProps', name], ['userHome', name], ['project', name]]
    : [['commandLine', name], ['systemProps', 'org.gradle.project.' + name], ['env', 'ORG_GRADLE_PROJECT_' + name], ['userHome', name], ['project', name]];
  for (const [from, key] of order) {
    const bag = sources[from];
    if (bag && Object.hasOwn(bag, key)) return { value: bag[key], from };
  }
  return null;
}
""", [
    ("gradleProperty('release', {project: {release: 'p'}, userHome: {release: 'u'}})", "{value: 'u', from: 'userHome'}"),
    ("gradleProperty('v', {env: {ORG_GRADLE_PROJECT_v: 'e'}, systemProps: {'org.gradle.project.v': 's'}, userHome: {v: 'u'}})", "{value: 's', from: 'systemProps'}"),
    ("gradleProperty('v', {commandLine: {v: ''}, project: {v: 'p'}})", "{value: '', from: 'commandLine'}"),
    ("gradleProperty('org.gradle.jvmargs', {env: {'ORG_GRADLE_PROJECT_org.gradle.jvmargs': 'e'}, project: {'org.gradle.jvmargs': '-Xmx1g'}})", "{value: '-Xmx1g', from: 'project'}"),
    ("gradleProperty('org.gradle.parallel', {systemProps: {'org.gradle.parallel': 'false'}, userHome: {'org.gradle.parallel': 'true'}}).from", "'systemProps'"),
    ("gradleProperty('nope', {project: {}})", "null"),
])

lab("082-build-gradle-9", "Gradle: api versus implementation classpaths", r"""
Implement consumerClasspath(modules, root, kind) for the classpath seen by project root.
modules maps a module name to a list of {name, scope} with scope api, implementation, compileOnly or runtimeOnly.
The root's own dependencies: kind 'compile' includes api, implementation and compileOnly; kind 'runtime' includes api,
implementation and runtimeOnly. Beyond the first level, 'compile' follows only api edges and 'runtime' follows api,
implementation and runtimeOnly. Modules absent from the map have no dependencies. Return the reachable names sorted, without
root.
""", r"""
function consumerClasspath(modules, root, kind) {
  const first = kind === 'compile' ? ['api', 'implementation', 'compileOnly'] : ['api', 'implementation', 'runtimeOnly'];
  const next = kind === 'compile' ? ['api'] : ['api', 'implementation', 'runtimeOnly'];
  const seen = new Set();
  const queue = (modules[root] || []).filter(d => first.includes(d.scope)).map(d => d.name);
  while (queue.length) {
    const name = queue.shift();
    if (seen.has(name) || name === root) continue;
    seen.add(name);
    for (const d of modules[name] || []) if (next.includes(d.scope)) queue.push(d.name);
  }
  return [...seen].sort();
}
""", [
    ("consumerClasspath({app: [{name: 'lib', scope: 'implementation'}], lib: [{name: 'pub', scope: 'api'}, {name: 'priv', scope: 'implementation'}]}, 'app', 'compile')", "['lib', 'pub']"),
    ("consumerClasspath({app: [{name: 'lib', scope: 'implementation'}], lib: [{name: 'pub', scope: 'api'}, {name: 'priv', scope: 'implementation'}]}, 'app', 'runtime')", "['lib', 'priv', 'pub']"),
    ("consumerClasspath({app: [{name: 'lombok', scope: 'compileOnly'}, {name: 'driver', scope: 'runtimeOnly'}]}, 'app', 'compile')", "['lombok']"),
    ("consumerClasspath({app: [{name: 'l', scope: 'api'}], l: [{name: 'c', scope: 'compileOnly'}, {name: 'r', scope: 'runtimeOnly'}]}, 'app', 'runtime')", "['l', 'r']"),
    ("consumerClasspath({a: [{name: 'b', scope: 'api'}], b: [{name: 'a', scope: 'api'}]}, 'a', 'compile')", "['b']"),
    ("consumerClasspath({}, 'x', 'runtime')", "[]"),
])

lab("092-build-gradle-10", "Gradle: summarise task outcomes from build output", r"""
Implement buildOutcomes(log) for plain console output.
Task lines look like "> Task :app:test FAILED"; the outcome is the word after the path, one of UP-TO-DATE, FROM-CACHE, SKIPPED,
NO-SOURCE or FAILED, and no word means executed. Return {executed, avoided, failed, result}: executed counts tasks that ran
(including failed ones); avoided counts UP-TO-DATE and FROM-CACHE; failed lists the failed task paths in order; result is
'SUCCESS' or 'FAILED' from the "BUILD SUCCESSFUL" or "BUILD FAILED" line, or 'UNKNOWN' if neither appears.
SKIPPED and NO-SOURCE count in neither number. Other lines are ignored.
""", r"""
function buildOutcomes(log) {
  const out = { executed: 0, avoided: 0, failed: [], result: 'UNKNOWN' };
  for (const line of log.split(/\r?\n/)) {
    if (line.startsWith('BUILD SUCCESSFUL')) out.result = 'SUCCESS';
    else if (line.startsWith('BUILD FAILED')) out.result = 'FAILED';
    const m = /^> Task (\S+)(?: (\S+))?$/.exec(line);
    if (!m) continue;
    if (m[2] === 'UP-TO-DATE' || m[2] === 'FROM-CACHE') out.avoided += 1;
    else if (!m[2] || m[2] === 'FAILED') out.executed += 1;
    if (m[2] === 'FAILED') out.failed.push(m[1]);
  }
  return out;
}
""", [
    (r"buildOutcomes('> Task :compileJava UP-TO-DATE\n> Task :test FAILED\n\nBUILD FAILED in 3s')", "{executed: 1, avoided: 1, failed: [':test'], result: 'FAILED'}"),
    (r"buildOutcomes('> Task :a\n> Task :b FROM-CACHE\n> Task :c NO-SOURCE\n> Task :d SKIPPED\nBUILD SUCCESSFUL in 1s')", "{executed: 1, avoided: 1, failed: [], result: 'SUCCESS'}"),
    ("buildOutcomes('')", "{executed: 0, avoided: 0, failed: [], result: 'UNKNOWN'}"),
    (r"buildOutcomes('> Task :x FAILED\r\n> Task :y FAILED\r\n').failed", "[':x', ':y']"),
    (r"buildOutcomes('> Configure project :\nwarning: > Task :z\n> Task :z').executed", "1"),
])

# ---------------------------------------------------------------- Project / production-logging

lab("015-production-logging-2", "Logback: effective level of a logger", r"""
Implement isEnabled(levels, logger, level) using logger hierarchy.
levels maps logger names to TRACE, DEBUG, INFO, WARN, ERROR or OFF, with the key ROOT for the root logger (DEBUG if absent).
The effective level of a logger is its own entry, else that of the nearest ancestor by dot-separated name, else ROOT.
Return true if an event of the given level is enabled (level is at least the effective level); OFF disables everything.
""", r"""
function isEnabled(levels, logger, level) {
  const order = ['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR', 'OFF'];
  const parts = logger.split('.');
  let effective = levels.ROOT || 'DEBUG';
  for (let i = parts.length; i > 0; i -= 1) {
    const name = parts.slice(0, i).join('.');
    if (Object.hasOwn(levels, name)) { effective = levels[name]; break; }
  }
  return order.indexOf(level) >= order.indexOf(effective);
}
""", [
    ("isEnabled({ROOT: 'WARN', 'com.acme': 'DEBUG'}, 'com.acme.db.Repo', 'DEBUG')", "true"),
    ("isEnabled({ROOT: 'WARN', 'com.acme': 'DEBUG'}, 'com.acmex.Repo', 'INFO')", "false"),
    ("isEnabled({'a': 'TRACE', 'a.b': 'ERROR'}, 'a.b.c', 'WARN')", "false"),
    ("isEnabled({}, 'x', 'TRACE')", "false"),
    ("isEnabled({}, 'x', 'DEBUG')", "true"),
    ("isEnabled({ROOT: 'INFO', noisy: 'OFF'}, 'noisy.lib', 'ERROR')", "false"),
    ("isEnabled({ROOT: 'ERROR'}, 'x', 'ERROR')", "true"),
])

lab("025-production-logging-3", "Logging: render a layout pattern", r"""
Implement formatPattern(pattern, event) for a subset of Logback conversion words.
event is {time, level, logger, thread, msg}. Support %d (event.time), %level (also %p), %logger (also %c), %thread (also %t),
%msg (also %m), %n (newline) and %% (a percent sign). A minimum width may precede the word: %5level pads on the left,
%-5level pads on the right; values longer than the width are not cut. %logger{n} and %c{n} keep only the last n dot-separated
parts. Other text is copied unchanged.
""", r"""
function formatPattern(pattern, event) {
  return pattern.replace(/%%|%(-?)(\d*)(logger|level|thread|msg|d|p|c|t|m|n)(?:\{(\d+)\})?/g, (all, left, width, word, keep) => {
    if (all === '%%') return '%';
    let v;
    if (word === 'n') v = '\n';
    else if (word === 'd') v = event.time;
    else if (word === 'level' || word === 'p') v = event.level;
    else if (word === 'thread' || word === 't') v = event.thread;
    else if (word === 'msg' || word === 'm') v = event.msg;
    else v = keep ? event.logger.split('.').slice(-Number(keep)).join('.') : event.logger;
    const w = Number(width || 0);
    return left ? String(v).padEnd(w) : String(v).padStart(w);
  });
}
""", [
    (r"formatPattern('%d [%t] %-5level %logger{1} - %msg%n', {time: '10:00', level: 'INFO', logger: 'com.acme.Api', thread: 'main', msg: 'up'})", r"'10:00 [main] INFO  Api - up\n'"),
    ("formatPattern('[%5p]', {level: 'WARN'})", "'[ WARN]'"),
    ("formatPattern('%c{2}|%c', {logger: 'a.b.C'})", "'b.C|a.b.C'"),
    ("formatPattern('100%% %m', {msg: '%d done'})", "'100% %d done'"),
    ("formatPattern('%-3level|%thread', {level: 'ERROR', thread: 'w-1'})", "'ERROR|w-1'"),
    ("formatPattern('plain', {})", "'plain'"),
])

lab("035-production-logging-4", "SLF4J: fill {} placeholders", r"""
Implement formatMessage(template, args) like SLF4J's MessageFormatter, returning {message, error}.
If the last argument is an Error, remove it from the arguments and return its message as error, otherwise error is null.
Each {} takes the next remaining argument; placeholders without an argument stay as {} and unused arguments are ignored.
\{} is a literal {} that consumes nothing (the backslash is removed). null prints as null and arrays as [a, b].
An argument's own braces are not expanded.
""", r"""
function formatMessage(template, args) {
  const rest = args.slice();
  const last = rest[rest.length - 1];
  const error = last instanceof Error ? rest.pop().message : null;
  const show = v => (Array.isArray(v) ? '[' + v.map(show).join(', ') + ']' : String(v));
  let i = 0;
  const message = template.replace(/\\\{\}|\{\}/g, m => {
    if (m !== '{}') return '{}';
    if (i >= rest.length) return m;
    i += 1;
    return show(rest[i - 1]);
  });
  return { message, error };
}
""", [
    ("formatMessage('user {} from {}', ['ann', '10.0.0.1'])", "{message: 'user ann from 10.0.0.1', error: null}"),
    ("formatMessage('failed {}', ['job', new Error('boom')])", "{message: 'failed job', error: 'boom'}"),
    ("formatMessage('a {} b {}', [1])", "{message: 'a 1 b {}', error: null}"),
    (r"formatMessage('set \\{} = {}', [5])", "{message: 'set {} = 5', error: null}"),
    ("formatMessage('{} {}', [null, [1, [2]]]).message", "'null [1, [2]]'"),
    ("formatMessage('{} {}', ['{}', 'x', 'unused']).message", "'{} x'"),
    ("formatMessage('oops', [new Error('e')])", "{message: 'oops', error: 'e'}"),
])

lab("045-production-logging-5", "Logs: extract the root cause of a stack trace", r"""
Implement rootCause(trace) for a Java stack trace string.
The first line is "ExceptionClass: message" (the message is optional); each later "Caused by: ..." line has the same form.
The root cause is the last Caused by, or the first line if there is none. Return {type, message, at} where type is the class
name, message is the text after the first ": " (or ''), and at is the text of the first stack frame line ("at ...", without
"at ") that follows the root cause line, or null if it has none. "Suppressed:" lines do not count as causes.
""", r"""
function rootCause(trace) {
  const lines = trace.split(/\r?\n/);
  let index = 0;
  lines.forEach((line, i) => { if (line.startsWith('Caused by: ')) index = i; });
  const head = lines[index].replace(/^Caused by: /, '');
  const colon = head.indexOf(': ');
  let at = null;
  for (const line of lines.slice(index + 1)) {
    const m = /^\s*at (.+)$/.exec(line);
    if (m) { at = m[1]; break; }
  }
  return { type: colon < 0 ? head : head.slice(0, colon), message: colon < 0 ? '' : head.slice(colon + 2), at };
}
""", [
    (r"rootCause('java.lang.RuntimeException: wrap\n\tat a.A.run(A.java:1)\nCaused by: java.net.ConnectException: refused\n\tat b.B.open(B.java:9)\n\tat a.A.run(A.java:1)')", "{type: 'java.net.ConnectException', message: 'refused', at: 'b.B.open(B.java:9)'}"),
    (r"rootCause('java.lang.NullPointerException\n\tat a.A.f(A.java:3)')", "{type: 'java.lang.NullPointerException', message: '', at: 'a.A.f(A.java:3)'}"),
    (r"rootCause('x.E: one\nCaused by: y.F: two\nCaused by: z.G: key: value')", "{type: 'z.G', message: 'key: value', at: null}"),
    (r"rootCause('x.E: m\n\tat p.P(P.java:1)\n\tSuppressed: q.Q: no\n\t\tat r.R(R.java:2)').type", "'x.E'"),
    (r"rootCause('x.E: m\n\t... 3 more')", "{type: 'x.E', message: 'm', at: null}"),
])

lab("055-production-logging-6", "Logging: collapse repeated messages", r"""
Implement collapseRepeats(events) to stop a log storm.
events is a list of {ts, level, msg} in time order, ts in seconds. An event is a repeat of the current group if it has the same
level and msg and its ts is within 60 seconds of the group's first event. Only consecutive events group together. Output one
line per group: "<level> <msg>" for a single event, "<level> <msg> (repeated <n> times)" for n > 1 events in total.
""", r"""
function collapseRepeats(events) {
  const groups = [];
  for (const e of events) {
    const g = groups[groups.length - 1];
    if (g && g.level === e.level && g.msg === e.msg && e.ts - g.ts <= 60) g.n += 1;
    else groups.push({ ...e, n: 1 });
  }
  return groups.map(g => g.level + ' ' + g.msg + (g.n > 1 ? ' (repeated ' + g.n + ' times)' : ''));
}
""", [
    ("collapseRepeats([{ts: 0, level: 'WARN', msg: 'slow'}, {ts: 5, level: 'WARN', msg: 'slow'}, {ts: 9, level: 'INFO', msg: 'ok'}])", "['WARN slow (repeated 2 times)', 'INFO ok']"),
    ("collapseRepeats([{ts: 0, level: 'E', msg: 'x'}, {ts: 60, level: 'E', msg: 'x'}, {ts: 61, level: 'E', msg: 'x'}])", "['E x (repeated 2 times)', 'E x']"),
    ("collapseRepeats([{ts: 0, level: 'E', msg: 'a'}, {ts: 1, level: 'E', msg: 'b'}, {ts: 2, level: 'E', msg: 'a'}])", "['E a', 'E b', 'E a']"),
    ("collapseRepeats([{ts: 0, level: 'W', msg: 'a'}, {ts: 1, level: 'E', msg: 'a'}])", "['W a', 'E a']"),
    ("collapseRepeats([])", "[]"),
])

lab("065-production-logging-7", "Logging: plan a fixed-window log rollover", r"""
Implement rolloverPlan(files, maxIndex) for a size-triggered fixed window policy.
files is the list of existing file names among app.log and app.<i>.log.gz. Return the ordered list of operations for one
rollover: first "delete app.<i>.log.gz" for every existing i that is maxIndex or higher, in ascending order; then
"rename app.<i>.log.gz app.<i+1>.log.gz" for each existing i below maxIndex, from highest to lowest; then
"compress app.log app.1.log.gz" if app.log exists. Other file names are ignored.
""", r"""
function rolloverPlan(files, maxIndex) {
  const idx = files.map(f => /^app\.(\d+)\.log\.gz$/.exec(f)).filter(Boolean).map(m => Number(m[1])).sort((a, b) => a - b);
  const name = i => 'app.' + i + '.log.gz';
  const ops = idx.filter(i => i >= maxIndex).map(i => 'delete ' + name(i));
  for (const i of idx.filter(i => i < maxIndex).reverse()) ops.push('rename ' + name(i) + ' ' + name(i + 1));
  if (files.includes('app.log')) ops.push('compress app.log ' + name(1));
  return ops;
}
""", [
    ("rolloverPlan(['app.log', 'app.1.log.gz', 'app.2.log.gz', 'app.3.log.gz'], 3)", "['delete app.3.log.gz', 'rename app.2.log.gz app.3.log.gz', 'rename app.1.log.gz app.2.log.gz', 'compress app.log app.1.log.gz']"),
    ("rolloverPlan(['app.log'], 5)", "['compress app.log app.1.log.gz']"),
    ("rolloverPlan(['app.10.log.gz', 'app.2.log.gz', 'app.4.log.gz'], 3)", "['delete app.4.log.gz', 'delete app.10.log.gz', 'rename app.2.log.gz app.3.log.gz']"),
    ("rolloverPlan(['gc.log', 'app.log.bak'], 3)", "[]"),
    ("rolloverPlan(['app.1.log.gz', 'app.log'], 1)", "['delete app.1.log.gz', 'compress app.log app.1.log.gz']"),
])

lab("075-production-logging-8", "Logging: emit a structured JSON record", r"""
Implement toJsonLog(event) returning one JSON string for a log shipper.
event is {ts, level, logger, msg, mdc?, error?} where error is {type, message, stack: [..]}. Keys, in this order:
"@timestamp" (ts), "log.level" (lower case), "log.logger", "message"; then each mdc entry in sorted key order under
"labels.<key>" with its value converted to a string (skip null and undefined values); then, if error is present, "error.type",
"error.message" and "error.stack_trace" (the stack lines joined with newlines). Return the compact JSON.stringify output.
""", r"""
function toJsonLog(event) {
  const out = { '@timestamp': event.ts, 'log.level': event.level.toLowerCase(), 'log.logger': event.logger, message: event.msg };
  for (const key of Object.keys(event.mdc || {}).sort()) {
    const v = event.mdc[key];
    if (v !== null && v !== undefined) out['labels.' + key] = String(v);
  }
  if (event.error) {
    out['error.type'] = event.error.type;
    out['error.message'] = event.error.message;
    out['error.stack_trace'] = event.error.stack.join('\n');
  }
  return JSON.stringify(out);
}
""", [
    ("toJsonLog({ts: 't1', level: 'INFO', logger: 'a.B', msg: 'hi'})", "'{\"@timestamp\":\"t1\",\"log.level\":\"info\",\"log.logger\":\"a.B\",\"message\":\"hi\"}'"),
    ("Object.keys(JSON.parse(toJsonLog({ts: 't', level: 'WARN', logger: 'l', msg: 'm', mdc: {traceId: 'x', orderId: 7, user: null}})))", "['@timestamp', 'log.level', 'log.logger', 'message', 'labels.orderId', 'labels.traceId']"),
    ("JSON.parse(toJsonLog({ts: 't', level: 'WARN', logger: 'l', msg: 'm', mdc: {n: 0}}))['labels.n']", "'0'"),
    ("JSON.parse(toJsonLog({ts: 't', level: 'ERROR', logger: 'l', msg: 'm', error: {type: 'E', message: 'bad', stack: ['at a', 'at b']}}))['error.stack_trace']", r"'at a\nat b'"),
    (r"toJsonLog({ts: 't', level: 'INFO', logger: 'l', msg: 'two\nlines'}).split('\n').length", "1"),
])

lab("085-production-logging-9", "Logback: find the appenders that receive an event", r"""
Implement appendersFor(config, logger) applying appender additivity.
config maps logger names (plus ROOT) to {appenders?: [], additivity?: boolean}. Starting at the logger itself and walking up its
dot-separated ancestors and finally ROOT, collect the appenders of every configured logger. After processing a logger whose
additivity is false, stop. An appender attached at two levels receives the event twice, so keep duplicates, in walk order.
additivity defaults to true; unconfigured names contribute nothing.
""", r"""
function appendersFor(config, logger) {
  const parts = logger.split('.');
  const chain = parts.map((_, i) => parts.slice(0, parts.length - i).join('.')).concat('ROOT');
  const out = [];
  for (const name of chain) {
    if (!Object.hasOwn(config, name)) continue;
    out.push(...(config[name].appenders || []));
    if (config[name].additivity === false) break;
  }
  return out;
}
""", [
    ("appendersFor({ROOT: {appenders: ['console']}, 'com.acme': {appenders: ['file']}}, 'com.acme.Api')", "['file', 'console']"),
    ("appendersFor({ROOT: {appenders: ['console']}, audit: {appenders: ['auditFile'], additivity: false}}, 'audit.Login')", "['auditFile']"),
    ("appendersFor({ROOT: {appenders: ['c']}, a: {appenders: ['c']}}, 'a.b')", "['c', 'c']"),
    ("appendersFor({ROOT: {appenders: ['r']}, 'a': {appenders: ['x'], additivity: false}, 'a.b': {appenders: ['y']}}, 'a.b.c')", "['y', 'x']"),
    ("appendersFor({ROOT: {appenders: ['r']}, q: {additivity: false}}, 'q')", "[]"),
    ("appendersFor({}, 'z')", "[]"),
])

lab("095-production-logging-10", "Logs: group multi-line entries into events", r"""
Implement groupEvents(lines) so stack traces stay attached to their log line.
A new event starts with a line beginning "YYYY-MM-DD HH:MM:SS " followed by a level (TRACE, DEBUG, INFO, WARN, ERROR) and the
message. Every other line is a continuation of the current event; continuations before the first event are dropped.
Return {time, level, message, extra} per event where time is the date and time text, message is the rest of the first line
(spaces after the level removed), and extra is the array of continuation lines.
""", r"""
function groupEvents(lines) {
  const events = [];
  for (const line of lines) {
    const m = /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (TRACE|DEBUG|INFO|WARN|ERROR)\b\s*(.*)$/.exec(line);
    if (m) events.push({ time: m[1], level: m[2], message: m[3], extra: [] });
    else if (events.length) events[events.length - 1].extra.push(line);
  }
  return events;
}
""", [
    ("groupEvents(['2026-01-02 10:00:00 ERROR boom', 'java.io.IOException: x', '\\tat a.B', '2026-01-02 10:00:01 INFO  ok'])", "[{time: '2026-01-02 10:00:00', level: 'ERROR', message: 'boom', extra: ['java.io.IOException: x', '\\tat a.B']}, {time: '2026-01-02 10:00:01', level: 'INFO', message: 'ok', extra: []}]"),
    ("groupEvents(['\\tat orphan', '2026-01-02 10:00:00 WARN w'])", "[{time: '2026-01-02 10:00:00', level: 'WARN', message: 'w', extra: []}]"),
    ("groupEvents(['2026-01-02 10:00:00 INFO a', '2026-01-02 is a date', '2026-01-02 10:00:00 INFORMATION b']).length", "1"),
    ("groupEvents(['2026-01-02 10:00:00 DEBUG'])[0].message", "''"),
    ("groupEvents([])", "[]"),
])

# ---------------------------------------------------------------- Harden / observability-security

lab("018-observability-security-2", "Observability: redact sensitive HTTP headers", r"""
Implement redactHeaders(headers) for request logging, returning a new object and leaving the input unchanged.
Header names are matched ignoring case. For Authorization and Proxy-Authorization keep the scheme word and hide the rest
("Bearer ***"), or "***" if there is no space. For Cookie keep the cookie names: "a=1; b=2" becomes "a=***; b=***".
For Set-Cookie hide only the first value and keep the attributes: "id=abc; Path=/" becomes "id=***; Path=/". X-Api-Key and
X-Auth-Token become "***". Other headers are unchanged. Keys keep their original spelling.
""", r"""
function redactHeaders(headers) {
  const out = {};
  for (const [name, value] of Object.entries(headers)) {
    const key = name.toLowerCase();
    let v = value;
    if (key === 'authorization' || key === 'proxy-authorization') v = value.includes(' ') ? value.split(' ')[0] + ' ***' : '***';
    else if (key === 'cookie') v = value.split(';').map(c => c.trim().split('=')[0] + '=***').join('; ');
    else if (key === 'set-cookie') v = value.replace(/=[^;]*/, '=***');
    else if (key === 'x-api-key' || key === 'x-auth-token') v = '***';
    out[name] = v;
  }
  return out;
}
""", [
    ("redactHeaders({Authorization: 'Bearer eyJ.abc', Accept: 'application/json'})", "{Authorization: 'Bearer ***', Accept: 'application/json'}"),
    ("redactHeaders({authorization: 'rawtoken'})", "{authorization: '***'}"),
    ("redactHeaders({Cookie: 'JSESSIONID=1; theme=dark'})", "{Cookie: 'JSESSIONID=***; theme=***'}"),
    ("redactHeaders({'Set-Cookie': 'id=abc; Path=/; Max-Age=60'})", "{'Set-Cookie': 'id=***; Path=/; Max-Age=60'}"),
    ("redactHeaders({'X-API-KEY': 'k', 'x-auth-token': 't', 'Proxy-Authorization': 'Basic dXNlcg=='})", "{'X-API-KEY': '***', 'x-auth-token': '***', 'Proxy-Authorization': 'Basic ***'}"),
    ("(() => { const h = {Authorization: 'Bearer z'}; redactHeaders(h); return h.Authorization; })()", "'Bearer z'"),
])

lab("028-observability-security-3", "Observability: redact secret fields in a payload", r"""
Implement redactFields(value) that returns a deep copy of a JSON-like value with secrets hidden.
In any object, a key is secret if, after lower-casing and removing - and _, it contains password, secret, token, apikey or
credential. The value of a secret key becomes "***" whatever its type, except null which stays null. Arrays and nested objects
are processed at any depth. Primitives are returned unchanged and the input must not be modified.
""", r"""
function redactFields(value) {
  if (Array.isArray(value)) return value.map(redactFields);
  if (value === null || typeof value !== 'object') return value;
  const out = {};
  for (const [key, v] of Object.entries(value)) {
    const secret = /password|secret|token|apikey|credential/.test(key.toLowerCase().replace(/[-_]/g, ''));
    out[key] = secret ? (v === null ? null : '***') : redactFields(v);
  }
  return out;
}
""", [
    ("redactFields({user: 'a', password: 'p', nested: {API_Key: 'k', n: 1}})", "{user: 'a', password: '***', nested: {API_Key: '***', n: 1}}"),
    ("redactFields({items: [{clientSecret: 's'}, {id: 2}]})", "{items: [{clientSecret: '***'}, {id: 2}]}"),
    ("redactFields({credentials: {user: 'u'}, refresh_token: null})", "{credentials: '***', refresh_token: null}"),
    ("redactFields([1, 'password', null])", "[1, 'password', null]"),
    ("(() => { const x = {token: 't'}; redactFields(x); return x.token; })()", "'t'"),
])

lab("038-observability-security-4", "PCI: mask card numbers in log messages", r"""
Implement maskCards(message) that masks payment card numbers in free text.
A candidate is a run of 13 to 19 digits, optionally with single spaces or hyphens between digits, not directly adjacent to
other digits. Only candidates that pass the Luhn check are masked: replace every digit except the last four with *, keeping
separators in place. Everything else is unchanged.
""", r"""
function maskCards(message) {
  const luhn = digits => {
    let sum = 0;
    [...digits].reverse().forEach((c, i) => {
      let n = Number(c);
      if (i % 2) { n *= 2; if (n > 9) n -= 9; }
      sum += n;
    });
    return sum % 10 === 0;
  };
  return message.replace(/\d(?:[ -]?\d)*/g, run => {
    const digits = run.replace(/[ -]/g, '');
    if (digits.length < 13 || digits.length > 19 || !luhn(digits)) return run;
    let left = digits.length - 4;
    return run.replace(/\d/g, d => (left-- > 0 ? '*' : d));
  });
}
""", [
    ("maskCards('paid with 4111111111111111 ok')", "'paid with ************1111 ok'"),
    ("maskCards('card 4111-1111-1111-1111.')", "'card ****-****-****-1111.'"),
    ("maskCards('order 4111111111111112')", "'order 4111111111111112'"),
    ("maskCards('amex 3782 822463 10005 end')", "'amex **** ****** *0005 end'"),
    ("maskCards('tel 123456789012 and 41111111111111111111')", "'tel 123456789012 and 41111111111111111111'"),
    ("maskCards('a 4222222222222 b')", "'a *********2222 b'"),
    ("maskCards('no digits')", "'no digits'"),
])

lab("048-observability-security-5", "Logging: neutralise log injection in user input", r"""
Implement sanitizeForLog(input, maxLength) so user text cannot forge log lines.
Convert the input with String(). Replace carriage return with the two characters \r, newline with \n and tab with \t; every
other control character (codes 0-31, 127, and the separators U+2028 and U+2029) becomes \u followed by four lower-case hex
digits. Then, if the result is longer than maxLength, cut it to maxLength characters and append "...[truncated]".
""", r"""
function sanitizeForLog(input, maxLength) {
  const named = { '\r': '\\r', '\n': '\\n', '\t': '\\t' };
  const clean = String(input).replace(/[\x00-\x1f\x7f\u2028\u2029]/g,
    c => named[c] || '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
  return clean.length > maxLength ? clean.slice(0, maxLength) + '...[truncated]' : clean;
}
""", [
    (r"sanitizeForLog('bob\nERROR fake', 100)", r"'bob\\nERROR fake'"),
    (r"sanitizeForLog('a\r\tb', 100)", r"'a\\r\\tb'"),
    (r"sanitizeForLog('\x1b[31m\x00\x7f', 100)", r"'\\u001b[31m\\u0000\\u007f'"),
    (r"sanitizeForLog('x\u2028y', 100)", r"'x\\u2028y'"),
    ("sanitizeForLog('abcdef', 4)", "'abcd...[truncated]'"),
    ("sanitizeForLog('abcd', 4)", "'abcd'"),
    ("sanitizeForLog(null, 10)", "'null'"),
])

lab("058-observability-security-6", "Security: detect JNDI lookup payloads in logs", r"""
Implement isJndiAttempt(text) to flag Log4Shell probes, including obfuscated ones.
First repeatedly simplify the innermost ${...} lookups that have no nested braces: ${lower:x} and ${upper:x} become x, and
${anything:-x} becomes x (x is what follows the first ":-"). Stop when nothing changes. Then return true if the text contains
"${jndi:" ignoring case, otherwise false.
""", r"""
function isJndiAttempt(text) {
  let previous;
  let current = String(text);
  do {
    previous = current;
    current = current.replace(/\$\{([^{}]*)\}/g, (all, body) => {
      const fallback = body.indexOf(':-');
      if (fallback >= 0) return body.slice(fallback + 2);
      const m = /^(?:lower|upper):(.*)$/i.exec(body);
      return m ? m[1] : all;
    });
  } while (current !== previous);
  return /\$\{jndi:/i.test(current);
}
""", [
    ("isJndiAttempt('${jndi:ldap://evil/a}')", "true"),
    ("isJndiAttempt('${${lower:j}ndi:ldap://e}')", "true"),
    ("isJndiAttempt('x ${${::-j}${::-n}${::-d}${::-i}:rmi://e}')", "true"),
    ("isJndiAttempt('${${env:NOPE:-J}NDI:dns://e}')", "true"),
    ("isJndiAttempt('the jndi: lookup is disabled')", "false"),
    ("isJndiAttempt('user ${lower:JNDI} logged in')", "false"),
    ("isJndiAttempt('price ${amount}')", "false"),
])

lab("068-observability-security-7", "Actuator: audit management settings", r"""
Implement auditManagement(props) returning the list of risky Spring Boot management settings.
props is a flat object. Check in this order and add the code when true:
'exposes-all': management.endpoints.web.exposure.include contains * ;
'sensitive-exposed': that include list names env, heapdump, shutdown or threaddump;
'env-values-shown': management.endpoint.env.show-values is ALWAYS (any case);
'health-details-public': management.endpoint.health.show-details is always (any case);
'shutdown-enabled': management.endpoint.shutdown.enabled is true;
'shared-port': anything was found above and management.server.port is missing or equals server.port (default 8080).
Values may be strings, numbers or booleans.
""", r"""
function auditManagement(props) {
  const get = k => (Object.hasOwn(props, k) ? String(props[k]).toLowerCase() : null);
  const include = (get('management.endpoints.web.exposure.include') || '').split(',').map(s => s.trim());
  const found = [];
  if (include.includes('*')) found.push('exposes-all');
  if (include.some(x => ['env', 'heapdump', 'shutdown', 'threaddump'].includes(x))) found.push('sensitive-exposed');
  if (get('management.endpoint.env.show-values') === 'always') found.push('env-values-shown');
  if (get('management.endpoint.health.show-details') === 'always') found.push('health-details-public');
  if (get('management.endpoint.shutdown.enabled') === 'true') found.push('shutdown-enabled');
  const port = get('management.server.port');
  if (found.length && (port === null || port === (get('server.port') || '8080'))) found.push('shared-port');
  return found;
}
""", [
    ("auditManagement({'management.endpoints.web.exposure.include': '*'})", "['exposes-all', 'shared-port']"),
    ("auditManagement({'management.endpoints.web.exposure.include': 'health, heapdump', 'management.server.port': 9001})", "['sensitive-exposed']"),
    ("auditManagement({'management.endpoint.env.show-values': 'ALWAYS', 'management.endpoint.health.show-details': 'Always', 'management.endpoint.shutdown.enabled': true, 'server.port': 80, 'management.server.port': '80'})", "['env-values-shown', 'health-details-public', 'shutdown-enabled', 'shared-port']"),
    ("auditManagement({'management.endpoints.web.exposure.include': 'health,info'})", "[]"),
    ("auditManagement({})", "[]"),
    ("auditManagement({'management.endpoint.shutdown.enabled': 'true', 'management.server.port': 8080})", "['shutdown-enabled', 'shared-port']"),
])

lab("078-observability-security-8", "Micrometer: keep metric tags low-cardinality", r"""
Implement safeTags(tags) that cleans metric tags before they reach the registry.
tags is an object of name to value. Drop tags named (ignoring case) userid, email, sessionid, requestid or traceid. For the
others: in a tag named uri, strip the query string, then replace every path segment that is all digits with {id} and every UUID
segment with {uuid}; in every tag, a value that looks like an email (something@something.something, no spaces) becomes
"redacted"; an empty value becomes "none". Return a new object.
""", r"""
function safeTags(tags) {
  const banned = ['userid', 'email', 'sessionid', 'requestid', 'traceid'];
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const out = {};
  for (const [name, raw] of Object.entries(tags)) {
    if (banned.includes(name.toLowerCase())) continue;
    let value = String(raw);
    if (name === 'uri') {
      value = value.split('?')[0].split('/').map(s => (/^\d+$/.test(s) ? '{id}' : uuid.test(s) ? '{uuid}' : s)).join('/');
    }
    if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) value = 'redacted';
    out[name] = value || 'none';
  }
  return out;
}
""", [
    ("safeTags({uri: '/users/42/orders?token=x', userId: '42', method: 'GET'})", "{uri: '/users/{id}/orders', method: 'GET'}"),
    ("safeTags({uri: '/f/123e4567-e89b-12d3-a456-426614174000/v2'})", "{uri: '/f/{uuid}/v2'}"),
    ("safeTags({EMAIL: 'a@b.com', TraceId: 'z', owner: 'ann@corp.io'})", "{owner: 'redacted'}"),
    ("safeTags({outcome: '', status: 200})", "{outcome: 'none', status: '200'}"),
    ("safeTags({code: '404', uri: '/a'})", "{code: '404', uri: '/a'}"),
])

lab("088-observability-security-9", "Tracing: validate a traceparent header", r"""
Implement parseTraceparent(header) for the W3C Trace Context header "version-traceid-parentid-flags".
All fields are lower-case hex: version 2 characters, trace id 32, parent id 16, flags 2. Return null when the header is missing
or malformed, when the version is ff, when the trace id or parent id is all zeros, or when version 00 has extra fields
(higher versions may have extra "-..." fields, which are ignored). Otherwise return {traceId, parentId, sampled} where sampled
is true if the lowest flag bit is set.
""", r"""
function parseTraceparent(header) {
  const m = /^([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?$/.exec(header || '');
  if (!m || m[1] === 'ff' || /^0+$/.test(m[2]) || /^0+$/.test(m[3]) || (m[1] === '00' && m[5])) return null;
  return { traceId: m[2], parentId: m[3], sampled: (parseInt(m[4], 16) & 1) === 1 };
}
""", [
    ("parseTraceparent('00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01')", "{traceId: '4bf92f3577b34da6a3ce929d0e0e4736', parentId: '00f067aa0ba902b7', sampled: true}"),
    ("parseTraceparent('00-' + 'a'.repeat(32) + '-' + 'b'.repeat(16) + '-02').sampled", "false"),
    ("parseTraceparent('00-' + '0'.repeat(32) + '-' + 'b'.repeat(16) + '-01')", "null"),
    ("parseTraceparent('00-' + 'a'.repeat(32) + '-' + '0'.repeat(16) + '-01')", "null"),
    ("parseTraceparent('ff-' + 'a'.repeat(32) + '-' + 'b'.repeat(16) + '-01')", "null"),
    ("parseTraceparent('00-' + 'A'.repeat(32) + '-' + 'b'.repeat(16) + '-01')", "null"),
    ("parseTraceparent('00-' + 'a'.repeat(32) + '-' + 'b'.repeat(16) + '-01-x')", "null"),
    ("parseTraceparent('01-' + 'a'.repeat(32) + '-' + 'b'.repeat(16) + '-03-x').sampled", "true"),
    ("parseTraceparent(undefined)", "null"),
])

lab("098-observability-security-10", "Security events: detect brute-force logins", r"""
Implement bruteForceAlerts(events, threshold, windowSeconds) over authentication log events.
events are {ts, ip, user, ok} in time order (ts in seconds). Raise an alert when an ip reaches threshold failed logins within
windowSeconds (the failures with ts greater than current ts - windowSeconds). A successful login from that ip clears its
failures. Each ip alerts at most once. Return alerts in the order raised as {ip, ts, users} where users is the sorted unique
user names among the failures in the window.
""", r"""
function bruteForceAlerts(events, threshold, windowSeconds) {
  const fails = new Map();
  const alerted = new Set();
  const out = [];
  for (const e of events) {
    if (e.ok) { fails.delete(e.ip); continue; }
    const list = (fails.get(e.ip) || []).filter(f => f.ts > e.ts - windowSeconds);
    list.push(e);
    fails.set(e.ip, list);
    if (list.length >= threshold && !alerted.has(e.ip)) {
      alerted.add(e.ip);
      out.push({ ip: e.ip, ts: e.ts, users: [...new Set(list.map(f => f.user))].sort() });
    }
  }
  return out;
}
""", [
    ("bruteForceAlerts([{ts: 1, ip: 'a', user: 'root', ok: false}, {ts: 2, ip: 'a', user: 'admin', ok: false}, {ts: 3, ip: 'a', user: 'root', ok: false}], 3, 60)", "[{ip: 'a', ts: 3, users: ['admin', 'root']}]"),
    ("bruteForceAlerts([{ts: 0, ip: 'a', user: 'u', ok: false}, {ts: 60, ip: 'a', user: 'u', ok: false}], 2, 60)", "[]"),
    ("bruteForceAlerts([{ts: 1, ip: 'a', user: 'u', ok: false}, {ts: 2, ip: 'a', user: 'u', ok: true}, {ts: 3, ip: 'a', user: 'u', ok: false}], 2, 60)", "[]"),
    ("bruteForceAlerts([{ts: 1, ip: 'a', user: 'u', ok: false}, {ts: 2, ip: 'b', user: 'u', ok: false}], 2, 60)", "[]"),
    ("bruteForceAlerts([1, 2, 3, 4].map(t => ({ts: t, ip: 'z', user: 'u' + t, ok: false})), 2, 10).length", "1"),
    ("bruteForceAlerts([{ts: 1, ip: 'b', user: 'x', ok: false}, {ts: 2, ip: 'a', user: 'y', ok: false}, {ts: 3, ip: 'a', user: 'y', ok: false}, {ts: 4, ip: 'b', user: 'x', ok: false}], 2, 100).map(r => r.ip)", "['a', 'b']"),
])
