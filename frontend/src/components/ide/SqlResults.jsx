import { AlertTriangle, CheckCircle2 } from 'lucide-react'
import { dialectInfo, formatSqlRun, formatStatementBody } from '../../utils/ide/sqlRunFormat'

const cellText = (v) => (v === null || v === undefined ? null : String(v))

/**
 * Results of a SQL run or console command: a DBeaver-style result grid per statement (or the client's own text layout, mysql / psql
 * style, when `view="text"`). Errors show the engine's message verbatim; notices and shell output keep their line breaks.
 */
export default function SqlResults({ statements = [], dialect = 'sqlite', view = 'grid', emptyText = '' }) {
  const info = dialectInfo(dialect)
  if (!statements.length) return <p className="text-[var(--vsc-muted)] m-0">{emptyText}</p>
  if (view === 'text') {
    return <pre className="text-[var(--vsc-text)] whitespace-pre-wrap break-words m-0" data-testid="sql-results-text">{formatSqlRun({ statements, dialect }, dialect)}</pre>
  }
  return (
    <div className="space-y-3 font-mono text-[12px]" data-testid="sql-results-grid">
      {statements.map((st, idx) => {
        const body = formatStatementBody({ ...st, columns: undefined, rows: undefined, error: undefined, output: st.output, notices: st.notices }, dialect)
        const hasRows = Array.isArray(st.columns)
        const rows = st.rows || []
        return (
          <section key={`${st.n}-${idx}`} className="rounded border border-white/10 bg-black/20">
            <header className="px-2 py-1 border-b border-white/10 text-[11px] text-cyan-300 flex gap-2 items-start break-all">
              <span className="text-[var(--vsc-muted)] shrink-0">{dialect === 'sqlite' ? `#${st.n}` : info.prompt.trim()}</span>
              <span>{st.sql}{dialect === 'mysql' && st.vertical ? '\\G' : ''}</span>
            </header>
            {st.error && (
              <p className="m-0 px-2 py-1.5 text-red-300 whitespace-pre-wrap flex gap-1.5" role="alert">
                <AlertTriangle size={12} className="mt-0.5 shrink-0" /> {st.error}
              </p>
            )}
            {!st.error && st.output !== undefined && st.output !== null && (
              <pre className="m-0 px-2 py-1.5 whitespace-pre-wrap text-[var(--vsc-text)]">{String(st.output) || '(no output)'}</pre>
            )}
            {st.notices && st.notices.length > 0 && (
              <pre className="m-0 px-2 py-1 whitespace-pre-wrap text-amber-300/90">{st.notices.join('\n')}</pre>
            )}
            {!st.error && hasRows && (
              rows.length === 0 ? (
                <p className="m-0 px-2 py-1.5 text-[var(--vsc-muted)]">{dialect === 'mysql' ? 'Empty set' : '(0 rows)'}</p>
              ) : st.vertical ? (
                <pre className="m-0 px-2 py-1.5 whitespace-pre text-[var(--vsc-text)] overflow-x-auto">{formatStatementBody(st, dialect).join('\n')}</pre>
              ) : (
                <div className="overflow-auto max-h-64">
                  <table className="min-w-full border-collapse">
                    <thead>
                      <tr>
                        <th className="sticky top-0 bg-[#1b2433] text-[var(--vsc-muted)] text-right px-2 py-1 border-b border-white/10 w-8">#</th>
                        {st.columns.map((c, i) => (
                          <th key={i} className="sticky top-0 bg-[#1b2433] text-left px-2 py-1 border-b border-white/10 font-semibold text-cyan-200 whitespace-nowrap">{c}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((r, ri) => (
                        <tr key={ri} className={ri % 2 ? 'bg-white/[0.03]' : ''}>
                          <td className="px-2 py-0.5 text-right text-[var(--vsc-muted)]">{ri + 1}</td>
                          {r.map((v, ci) => (
                            <td key={ci} className={`px-2 py-0.5 whitespace-nowrap ${typeof v === 'number' ? 'text-right text-emerald-200' : ''}`}>
                              {cellText(v) === null ? <span className="italic text-[var(--vsc-muted)]">NULL</span> : cellText(v)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            )}
            {!st.error && hasRows && rows.length > 0 && (
              <p className="m-0 px-2 py-1 text-[11px] text-[var(--vsc-muted)] border-t border-white/10">
                {dialect === 'postgresql' ? `(${rows.length} row${rows.length === 1 ? '' : 's'})` : `${rows.length} row${rows.length === 1 ? '' : 's'}${dialect === 'mysql' ? ' in set' : ''}`}
                {st.truncated ? ' (more rows not shown)' : ''}
                {st.note ? ` · ${st.note}` : ''}
              </p>
            )}
            {!st.error && !hasRows && !st.shell && body.length > 0 && (
              <p className="m-0 px-2 py-1.5 text-emerald-300 flex items-center gap-1.5"><CheckCircle2 size={12} /> {body.filter((l) => l && !(st.notices || []).includes(l)).slice(-1)[0] || 'OK'}</p>
            )}
          </section>
        )
      })}
    </div>
  )
}
