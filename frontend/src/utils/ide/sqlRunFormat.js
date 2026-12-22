/** Render the server's per-statement SQL output the way the matching client prints it (mysql, psql, sqlite). */

const isNum = (v) => typeof v === 'number' && Number.isFinite(v)
const cell = (v) => (v === null || v === undefined ? 'NULL' : String(v))

/** The engines a lab can stand in for. `sqlite` is a real SQLite; the others are stand-ins and say so. */
export const DIALECTS = {
  mysql: { label: 'MySQL 8.0', prompt: 'mysql> ', cont: '    -> ', stand: true, tagline: 'MySQL 8.0 stand-in running on SQLite' },
  postgresql: { label: 'PostgreSQL 16', prompt: 'lab=# ', cont: 'lab-# ', stand: true, tagline: 'PostgreSQL 16 stand-in running on SQLite' },
  sqlite: { label: 'SQLite', prompt: 'sqlite> ', cont: '   ...> ', stand: false, tagline: 'Real SQLite (in-memory)' },
}

export function dialectInfo(dialect) {
  return DIALECTS[dialect] || DIALECTS.sqlite
}

function mysqlTable(columns, rows) {
  const w = columns.map((c, i) => Math.max(String(c).length, ...rows.map((r) => cell(r[i]).length)))
  const sep = '+' + w.map((n) => '-'.repeat(n + 2)).join('+') + '+'
  const line = (vals, numeric) => '| ' + vals.map((v, i) => (numeric && isNum(numeric[i]) ? cell(v).padStart(w[i]) : cell(v).padEnd(w[i]))).join(' | ') + ' |'
  return [sep, line(columns), sep, ...rows.map((r) => line(r, r)), sep]
}

function mysqlVertical(columns, rows) {
  const width = Math.max(...columns.map((c) => String(c).length))
  const out = []
  rows.forEach((r, k) => {
    out.push(`*************************** ${k + 1}. row ***************************`)
    columns.forEach((c, i) => out.push(`${String(c).padStart(width)}: ${cell(r[i])}`))
  })
  return out
}

function pgTable(columns, rows) {
  const w = columns.map((c, i) => Math.max(String(c).length, ...rows.map((r) => cell(r[i]).length)))
  const center = (s, n) => {
    const total = n - s.length
    const left = Math.floor(total / 2)
    return ' '.repeat(left) + s + ' '.repeat(total - left)
  }
  const head = ' ' + columns.map((c, i) => center(String(c), w[i])).join(' | ') + ' '
  const sep = w.map((n) => '-'.repeat(n + 2)).join('+')
  const body = rows.map((r) => ' ' + r.map((v, i) => (isNum(v) ? cell(v).padStart(w[i]) : cell(v).padEnd(w[i]))).join(' | ').trimEnd())
  return [head.trimEnd(), sep, ...body]
}

function pgVertical(columns, rows) {
  const width = Math.max(...columns.map((c) => String(c).length))
  const out = []
  rows.forEach((r, k) => {
    out.push(`-[ RECORD ${k + 1} ]` + '-'.repeat(Math.max(2, 16)))
    columns.forEach((c, i) => out.push(`${String(c).padEnd(width)} | ${cell(r[i])}`))
  })
  return out
}

function sqliteTable(columns, rows) {
  const widths = columns.map((c, i) => Math.max(String(c).length, ...rows.map((r) => cell(r[i]).length)))
  const fmt = (r) => r.map((v, i) => cell(v).padEnd(widths[i])).join('  ').trimEnd()
  return [fmt(columns), widths.map((w) => '-'.repeat(w)).join('  '), ...rows.map(fmt)]
}

/** Text of one statement's outcome, without the echoed SQL line. */
export function formatStatementBody(st, dialect = 'sqlite', opts = {}) {
  const lines = []
  const vertical = Boolean(st.vertical || opts.vertical)
  if (st.output !== undefined && st.output !== null) lines.push(...String(st.output).split('\n'))
  if (st.notices && st.notices.length) st.notices.forEach((n) => lines.push(...String(n).split('\n')))
  if (st.error) { lines.push(st.error); return lines }
  if (st.columns) {
    const rows = st.rows || []
    const n = rows.length
    const more = st.truncated ? ' (more rows not shown)' : ''
    if (dialect === 'mysql') {
      if (n === 0) lines.push('Empty set')
      else lines.push(...(vertical ? mysqlVertical(st.columns, rows) : mysqlTable(st.columns, rows)), `${n} row${n === 1 ? '' : 's'} in set${more}`)
      if (st.note) lines.push(`-- ${st.note}`)
    } else if (dialect === 'postgresql') {
      if (st.title) lines.push(st.title)
      lines.push(...(vertical && n ? pgVertical(st.columns, rows) : pgTable(st.columns, rows)), `(${n} row${n === 1 ? '' : 's'})${more}`)
    } else {
      lines.push(...sqliteTable(st.columns, rows), `(${n} row${n === 1 ? '' : 's'}${st.truncated ? ', more not shown' : ''})`)
    }
    return lines
  }
  if (st.shell) return lines
  if (dialect === 'mysql') lines.push(st.message || `Query OK, ${st.changes ?? 0} rows affected`)
  else if (dialect === 'postgresql') { if (st.message) lines.push(st.message); else if (st.tag) lines.push(st.tag) }
  else lines.push(`ok (total changes so far: ${st.changes ?? 0})`)
  return lines
}

export function formatStatement(st, dialect = 'sqlite', opts = {}) {
  const info = dialectInfo(dialect)
  const head = dialect === 'sqlite' ? `#${st.n}  ${st.sql}` : `${info.prompt}${st.sql}${dialect === 'mysql' && st.vertical ? '\\G' : ';'}`
  const body = formatStatementBody(st, dialect, opts)
  return [head, ...(dialect === 'sqlite' ? body.map((l) => '    ' + l) : body), ''].join('\n')
}

/** Render the server's per-statement SQL output as a plain-text log in the client's own style. */
export function formatSqlRun(res, dialect) {
  const d = dialect || (res && res.dialect) || 'sqlite'
  const stmts = (res && res.statements) || []
  if (!stmts.length) return (res && res.error) || '(no statements ran)'
  if (d === 'sqlite') {
    const lines = []
    for (const st of stmts) {
      lines.push(`#${st.n}  ${st.sql}`)
      if (st.error) { lines.push(`    ERROR  ${st.error}`); continue }
      if (st.columns) {
        const rows = st.rows || []
        const body = sqliteTable(st.columns, rows)
        body.slice(0, 2 + rows.length).forEach((l) => lines.push('    ' + l))
        lines.push(`    (${rows.length} row${rows.length === 1 ? '' : 's'}${st.truncated ? ', more not shown' : ''})`)
      } else {
        lines.push(`    ok (total changes so far: ${st.changes ?? 0})`)
      }
    }
    return lines.join('\n')
  }
  return stmts.map((st) => formatStatement(st, d)).join('\n').trimEnd()
}
