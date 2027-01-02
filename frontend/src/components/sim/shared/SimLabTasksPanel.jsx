import { CheckCircle2 } from 'lucide-react'

/** Live task list for the lab (EscBash-style progress + KodeKloud-style per-task checks). Every item is a real
 *  assertion over the simulator state, so it turns green by itself as the infrastructure reaches that state. */
export default function SimLabTasksPanel({ lab, title, onCollapse, accent = '#0f6d5c', testPrefix = 'na', border = '#d7e8e4', ink = '#0f2b26', footer = null }) {
  const done = lab?.done || 0
  const total = lab?.total || 0
  const pct = total ? Math.round((done / total) * 100) : 0
  const r = 26
  const c = 2 * Math.PI * r
  return (
    <aside className="w-[220px] xl:w-[290px] shrink-0 border-l bg-white overflow-y-auto" style={{ borderColor: border }} aria-label="Lab tasks" data-testid={`${testPrefix}-lab-tasks`}>
      <div className="p-4 border-b" style={{ borderColor: border }}>
        <div className="flex items-start justify-between gap-2">
          <h2 className="text-sm font-semibold leading-snug" style={{ color: ink }}>{title || 'Lab tasks'}</h2>
          <button type="button" className="text-slate-500 hover:text-slate-800 text-lg leading-none" aria-label="Hide lab tasks" onClick={onCollapse}>×</button>
        </div>
        <div className="flex items-center gap-3 mt-3">
          <svg width="64" height="64" viewBox="0 0 64 64" role="img" aria-label={`${pct}% of tasks complete`}>
            <circle cx="32" cy="32" r={r} fill="none" stroke="#e2e8f0" strokeWidth="6" />
            <circle cx="32" cy="32" r={r} fill="none" stroke={accent} strokeWidth="6" strokeLinecap="round"
              strokeDasharray={c} strokeDashoffset={c * (1 - pct / 100)} transform="rotate(-90 32 32)" />
            <text x="32" y="36" textAnchor="middle" fontSize="13" fontWeight="700" fill={ink}>{pct}%</text>
          </svg>
          <div className="text-xs text-slate-600">
            <div><strong className="text-slate-900" data-testid={`${testPrefix}-tasks-count`}>{done}/{total}</strong> tasks done</div>
            <div className="mt-0.5">{done === total && total > 0 ? 'All tasks complete — press Check to finish the lab.' : 'Checks read the live state of the lab as you work.'}</div>
          </div>
        </div>
      </div>
      <ol className="p-3 pb-10 space-y-2">
        {(lab?.tasks || []).map((t, i) => (
          <li key={t.id} data-testid={`${testPrefix}-task-${t.id}`} data-done={t.done ? 'true' : 'false'}
            className={`rounded border px-3 py-2 text-sm ${t.done ? 'border-emerald-200 bg-emerald-50' : 'border-slate-200'}`}>
            <div className="flex items-start gap-2">
              {t.done ? <CheckCircle2 size={15} className="mt-0.5 shrink-0" color={accent} aria-label="done" />
                : <span className="mt-0.5 w-[15px] h-[15px] shrink-0 rounded-full border-2 border-slate-300" aria-label="not done" />}
              <div>
                <div className="text-[11px] uppercase tracking-wide text-slate-500">Task {i + 1}</div>
                <div className={t.done ? 'text-slate-800' : 'text-slate-900'}>{t.text}</div>
                {!t.done && t.detail && <div className="text-[11px] text-slate-500 mt-1">Still to do: {t.detail}</div>}
                {!t.done && t.do && (
                  <details className="mt-1" data-testid={`${testPrefix}-hint-${t.id}`}>
                    <summary className="text-[11px] cursor-pointer" style={{ color: accent }}>Hint</summary>
                    <div className="text-[11px] text-slate-600 mt-1">{t.do}</div>
                  </details>
                )}
              </div>
            </div>
          </li>
        ))}
      </ol>
      {footer && <div className="px-3 pb-3">{footer}</div>}
    </aside>
  )
}
