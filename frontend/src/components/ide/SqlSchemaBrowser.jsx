import { useState } from 'react'
import { ChevronDown, ChevronRight, Database, KeyRound, RefreshCw, Table2, Eye, ListTree } from 'lucide-react'
import { dialectInfo } from '../../utils/ide/sqlRunFormat'

/**
 * Database navigator for a SQL lab: the tables, views, columns and indexes of the lab database (read-only fixture, optionally with your
 * script applied), like the tree in DBeaver / pgAdmin / MySQL Workbench. Clicking a table previews its first rows in the SQL console.
 */
export default function SqlSchemaBrowser({ schema, loading, error, dialect = 'sqlite', onRefresh, onPreview, includeSolution, onToggleSolution }) {
  const info = dialectInfo(dialect)
  const [open, setOpen] = useState({})
  const toggle = (name) => setOpen((o) => ({ ...o, [name]: !o[name] }))
  return (
    <div className="border-t border-white/10 mt-2 pt-1 text-[12px]" data-testid="sql-schema-browser">
      <div className="flex items-center justify-between px-2 py-1 text-[11px] uppercase tracking-wide text-[var(--vsc-muted)]">
        <span className="inline-flex items-center gap-1"><Database size={12} /> Database · {info.label}</span>
        <button type="button" onClick={onRefresh} className="p-0.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center text-[var(--vsc-muted)]" title="Refresh schema" aria-label="Refresh database schema">
          <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
        </button>
      </div>
      <label className="flex items-center gap-1 px-2 pb-1 text-[11px] text-[var(--vsc-muted)] cursor-pointer">
        <input type="checkbox" checked={Boolean(includeSolution)} onChange={(e) => onToggleSolution && onToggleSolution(e.target.checked)} />
        show the state after my solution.sql
      </label>
      {error && <p className="px-2 text-red-300 m-0">{error}</p>}
      {!error && !schema && <p className="px-2 text-[var(--vsc-muted)] m-0">{loading ? 'Loading schema…' : 'No schema loaded.'}</p>}
      {schema && schema.length === 0 && <p className="px-2 text-[var(--vsc-muted)] m-0">No tables or views yet.</p>}
      <ul className="list-none m-0 p-0">
        {(schema || []).map((t) => (
          <li key={t.name}>
            <div className="flex items-center gap-1 px-1 py-0.5 hover:bg-white/5">
              <button type="button" onClick={() => toggle(t.name)} className="p-0.5 text-[var(--vsc-muted)]" aria-label={`${open[t.name] ? 'Collapse' : 'Expand'} ${t.name}`}>
                {open[t.name] ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              </button>
              {t.kind === 'view' ? <Eye size={12} className="text-violet-300" /> : <Table2 size={12} className="text-cyan-300" />}
              <button type="button" onClick={() => onPreview && onPreview(t.name)} className="flex-1 text-left truncate" title={`Preview ${t.name}`}>
                {t.name}
              </button>
              {t.rows !== null && t.rows !== undefined && <span className="text-[10px] text-[var(--vsc-muted)]">{t.rows}</span>}
            </div>
            {open[t.name] && (
              <ul className="list-none m-0 pl-7 pr-1 pb-1 text-[11px]">
                {t.columns.map((c) => (
                  <li key={c.name} className="flex items-center gap-1 text-[var(--vsc-text)]">
                    {c.pk ? <KeyRound size={10} className="text-amber-300" /> : <span className="w-[10px]" />}
                    <span className="truncate">{c.name}</span>
                    <span className="ml-auto text-[var(--vsc-muted)] truncate">{c.type || ''}{c.notnull ? ' · not null' : ''}</span>
                  </li>
                ))}
                {(t.indexes || []).map((i) => (
                  <li key={i.name} className="flex items-center gap-1 text-[var(--vsc-muted)]">
                    <ListTree size={10} /> <span className="truncate">{i.name}</span>
                    <span className="ml-auto truncate">{i.unique ? 'unique ' : ''}({i.columns.join(', ')})</span>
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
