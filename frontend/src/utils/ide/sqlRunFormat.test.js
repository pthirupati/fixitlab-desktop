import { describe, expect, it } from 'vitest'
import { formatSqlRun, formatStatement, dialectInfo } from './sqlRunFormat'

describe('formatSqlRun (sqlite)', () => {
  it('renders a result table, NULLs and the row count', () => {
    const out = formatSqlRun({ statements: [{ n: 1, sql: 'SELECT id, name FROM t', columns: ['id', 'name'], rows: [[1, 'a'], [2, null]] }] })
    expect(out).toContain('#1  SELECT id, name FROM t')
    expect(out).toContain('NULL')
    expect(out).toContain('(2 rows)')
  })
  it('shows the first error and says when rows were cut', () => {
    const out = formatSqlRun({ statements: [{ n: 1, sql: 'SELECT 1', columns: ['1'], rows: [[1]], truncated: true }, { n: 2, sql: 'oops', error: 'OperationalError: near "oops"' }] })
    expect(out).toContain('(1 row, more not shown)')
    expect(out).toContain('ERROR  OperationalError')
  })
  it('falls back to the server error when nothing ran', () => {
    expect(formatSqlRun({ error: 'sandbox offline', statements: [] })).toBe('sandbox offline')
  })
})

describe('formatSqlRun (mysql client style)', () => {
  const res = {
    dialect: 'mysql',
    statements: [
      { n: 1, sql: 'SELECT id, name FROM t', columns: ['id', 'name'], rows: [[1, 'bob'], [22, null]] },
      { n: 2, sql: 'SELECT 1 FROM t WHERE 0', columns: ['1'], rows: [] },
      { n: 3, sql: 'SET GLOBAL max_connections = 500', changes: 0, message: 'Query OK, 0 rows affected' },
      { n: 4, sql: 'SHOW REPLICA STATUS', vertical: true, columns: ['Source_Host', 'Last_Errno'], rows: [['db1', 1062]] },
      { n: 5, sql: 'SELCT 1', error: "ERROR 1064 (42000): You have an error in your SQL syntax near 'SELCT 1' at line 1" },
    ],
  }
  const out = formatSqlRun(res)
  it('draws +---+ tables with right-aligned numbers and "N rows in set"', () => {
    expect(out).toContain('mysql> SELECT id, name FROM t;')
    expect(out).toMatch(/\+----\+------\+\n\| id \| name \|/)
    expect(out).toContain('|  1 | bob  |')
    expect(out).toContain('| 22 | NULL |')
    expect(out).toContain('2 rows in set')
    expect(out).toContain('Empty set')
  })
  it('prints Query OK lines, vertical (\\G) output and the engine error verbatim', () => {
    expect(out).toContain('Query OK, 0 rows affected')
    expect(out).toContain('*************************** 1. row ***************************')
    expect(out).toContain('Source_Host: db1')
    expect(out).toContain('mysql> SHOW REPLICA STATUS\\G')
    expect(out).toContain("ERROR 1064 (42000): You have an error in your SQL syntax near 'SELCT 1' at line 1")
  })
})

describe('formatSqlRun (psql style)', () => {
  const res = {
    dialect: 'postgresql',
    statements: [
      { n: 1, sql: 'SELECT id, name FROM t', columns: ['id', 'name'], rows: [[1, 'bob'], [22, 'al']] },
      { n: 2, sql: 'INSERT INTO t VALUES (3)', changes: 1, tag: 'INSERT 0 1' },
      { n: 3, sql: 'VACUUM t', changes: 0, tag: 'VACUUM', notices: ['WARNING:  5000 dead row versions cannot be removed yet'] },
      { n: 4, sql: '\\! tail -n 1 /var/log/postgresql/postgresql-16-main.log', changes: 0, shell: true, output: 'LOG:  database system is ready' },
      { n: 5, sql: 'SELECT * FROM nope', error: 'ERROR:  relation "nope" does not exist' },
    ],
  }
  const out = formatSqlRun(res)
  it('draws the aligned psql table with a row count footer', () => {
    expect(out).toContain('lab=# SELECT id, name FROM t;')
    expect(out).toMatch(/ id \| name\n----\+------\n {2}1 \| bob/)
    expect(out).toContain('(2 rows)')
  })
  it('shows command tags, notices, shell output and the engine error', () => {
    expect(out).toContain('INSERT 0 1')
    expect(out).toContain('WARNING:  5000 dead row versions cannot be removed yet')
    expect(out).toContain('LOG:  database system is ready')
    expect(out).toContain('ERROR:  relation "nope" does not exist')
  })
})

describe('dialectInfo', () => {
  it('knows the stand-ins and defaults to sqlite', () => {
    expect(dialectInfo('mysql').stand).toBe(true)
    expect(dialectInfo('postgresql').prompt).toBe('lab=# ')
    expect(dialectInfo('nope').label).toBe('SQLite')
    expect(formatStatement({ n: 1, sql: 'SELECT 1', columns: ['1'], rows: [[1]] }, 'sqlite')).toContain('#1  SELECT 1')
  })
})
