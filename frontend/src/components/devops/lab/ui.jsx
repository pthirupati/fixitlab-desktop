import { CheckCircle2, XCircle, Clock, MinusCircle, Loader2, Ban } from 'lucide-react'

export const INK = '#1f2328'
export const MUTED = '#656d76'
export const LINE = '#d0d7de'

/** Conclusion / status glyph used by runs, jobs, steps and checks. */
export function StatusIcon({ status, conclusion, size = 14 }) {
  const v = conclusion || status
  if (v === 'success') return <CheckCircle2 size={size} className="text-emerald-600 shrink-0" aria-label="success" />
  if (v === 'failure' || v === 'startup_failure') return <XCircle size={size} className="text-red-600 shrink-0" aria-label="failed" />
  if (v === 'waiting') return <Clock size={size} className="text-amber-600 shrink-0" aria-label="waiting for review" />
  if (v === 'skipped') return <MinusCircle size={size} className="text-slate-400 shrink-0" aria-label="skipped" />
  if (v === 'cancelled') return <Ban size={size} className="text-slate-500 shrink-0" aria-label="cancelled" />
  if (v === 'pending') return <Clock size={size} className="text-slate-500 shrink-0" aria-label="pending: waiting for a concurrent run" />
  return <Loader2 size={size} className="text-slate-400 shrink-0" aria-label={v || 'queued'} />
}

const TONES = {
  green: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  red: 'bg-red-50 text-red-800 border-red-200',
  amber: 'bg-amber-50 text-amber-900 border-amber-200',
  slate: 'bg-slate-100 text-slate-700 border-slate-200',
  blue: 'bg-sky-50 text-sky-800 border-sky-200',
}

export function Pill({ tone = 'slate', children, testId }) {
  return <span data-testid={testId} className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${TONES[tone] || TONES.slate}`}>{children}</span>
}

export function toneFor(v) {
  if (['Synced', 'Healthy', 'success', 'Succeeded', true, 'Running'].includes(v)) return 'green'
  if (['OutOfSync', 'Progressing', 'waiting', 'Unknown', 'Pending', 'pending', 'queued', 'failed-to-sync'].includes(v)) return 'amber'
  if (['Degraded', 'Missing', 'failure', 'Failed', false, 'startup_failure', 'failed', 'ImagePullBackOff', 'CrashLoopBackOff', 'Unhealthy', 'CreateContainerConfigError', 'FailedMount'].includes(v)) return 'red'
  return 'slate'
}

export function Btn({ children, onClick, disabled, tone = 'default', testId, title, type = 'button' }) {
  const cls = tone === 'primary'
    ? 'bg-[#1f883d] text-white border-[#1a7f37] hover:bg-[#1a7f37]'
    : tone === 'danger'
      ? 'bg-white text-red-700 border-red-300 hover:bg-red-50'
      : 'bg-[#f6f8fa] text-[#24292f] border-[#d0d7de] hover:bg-[#eaeef2]'
  return (
    <button type={type} title={title} data-testid={testId} disabled={disabled} onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-md border px-3 py-1 text-xs font-medium disabled:opacity-50 disabled:cursor-not-allowed ${cls}`}>
      {children}
    </button>
  )
}

export function Card({ title, right, children, className = '' }) {
  return (
    <section className={`rounded-md border bg-white ${className}`} style={{ borderColor: LINE }}>
      {(title || right) && (
        <header className="flex items-center justify-between gap-2 px-3 py-2 border-b text-sm font-semibold" style={{ borderColor: LINE, color: INK }}>
          <span>{title}</span>{right}
        </header>
      )}
      <div className="p-3">{children}</div>
    </section>
  )
}

export function Mono({ children, className = '' }) {
  return <code className={`font-mono text-[11px] ${className}`}>{children}</code>
}

export function Field({ label, children }) {
  return (
    <label className="block text-xs font-medium text-slate-600">
      {label}
      <div className="mt-1">{children}</div>
    </label>
  )
}

export const inputCls = 'w-full rounded-md border border-[#d0d7de] bg-white px-2 py-1 text-xs text-[#1f2328] focus:outline-none focus:ring-2 focus:ring-sky-300'
export const areaCls = `${inputCls} font-mono leading-relaxed resize-none`

export function Empty({ children }) {
  return <p className="text-xs text-slate-500 py-2">{children}</p>
}
