import { Loader2, CheckCircle2, AlertCircle } from '../ui/eagerIcons'

export function ProgressBar({ percent = 0, label }) {
  const pct = Math.max(0, Math.min(100, percent))
  return (
    <div role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100} aria-label={label || 'Progress'}>
      <div className="h-2 w-full rounded-full bg-white/10 overflow-hidden">
        <div className="h-full rounded-full bg-accent-cyan transition-[width] duration-500" style={{ width: `${pct}%` }} />
      </div>
      {label && <p className="mt-1.5 text-xs text-surface-400 truncate">{label}</p>}
    </div>
  )
}

export function Spinner({ className = '' }) {
  return <Loader2 size={16} className={`animate-spin ${className}`} />
}

export function Pill({ ok, children }) {
  return (
    <span className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full border ${
      ok ? 'text-emerald-300 border-emerald-400/30 bg-emerald-400/10' : 'text-amber-300 border-amber-400/30 bg-amber-400/10'}`}>
      {ok ? <CheckCircle2 size={12} /> : <AlertCircle size={12} />}{children}
    </span>
  )
}

export function Stat({ label, value }) {
  return (
    <div className="rounded-xl bg-white/[0.04] border border-white/10 px-3 py-2.5">
      <p className="text-[11px] uppercase tracking-wide text-surface-400 m-0">{label}</p>
      <p className="text-sm font-semibold text-white m-0 mt-0.5">{value}</p>
    </div>
  )
}

export function ChoiceCard({ selected, disabled, onClick, title, badge, children }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      disabled={disabled}
      onClick={onClick}
      className={`w-full text-left rounded-xl border px-4 py-3 transition-colors ${
        selected ? 'border-accent-cyan bg-accent-cyan/10' : 'border-white/10 bg-white/[0.03] hover:bg-white/[0.06]'
      } ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
    >
      <span className="flex items-center gap-2">
        <span className="text-sm font-semibold text-white">{title}</span>
        {badge && <span className="text-[10px] uppercase tracking-wide text-accent-cyan border border-accent-cyan/40 rounded px-1.5 py-0.5">{badge}</span>}
      </span>
      <span className="block text-xs text-surface-400 mt-1">{children}</span>
    </button>
  )
}
