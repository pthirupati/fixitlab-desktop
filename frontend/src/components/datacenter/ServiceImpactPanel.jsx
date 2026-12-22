import { AlertTriangle, CheckCircle2, XCircle } from 'lucide-react'

const TONE = {
  up: { label: 'Healthy', cls: 'text-emerald-300 border-emerald-500/40 bg-emerald-500/10', Icon: CheckCircle2 },
  degraded: { label: 'Degraded', cls: 'text-amber-300 border-amber-500/40 bg-amber-500/10', Icon: AlertTriangle },
  down: { label: 'Down', cls: 'text-red-300 border-red-500/40 bg-red-500/10', Icon: XCircle },
}

/** Compact status chip: "Services 4/6", coloured by the worst service. Toggles the panel. */
export function ServiceImpactChip({ impact, onClick, className = '' }) {
  if (!impact?.total) return null
  const worst = impact.services.some((s) => s.status === 'down') ? 'down' : impact.services.some((s) => s.status === 'degraded') ? 'degraded' : 'up'
  const tone = TONE[worst]
  return (
    <button type="button" data-testid="dc-service-chip" onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${tone.cls} ${className}`}
      title="Customer-facing services derived from what is happening on the floor">
      <tone.Icon size={12} /> Services {impact.healthy}/{impact.total}
    </button>
  )
}

/** What a NOC actually watches: services and customers, not just components. Read-only; never part of a lab grade. */
export default function ServiceImpactPanel({ impact, onClose }) {
  if (!impact?.services) return null
  return (
    <section data-testid="dc-service-impact" aria-label="Service impact"
      className="mx-4 my-2 rounded-lg border border-slate-700 bg-slate-900/90 p-3 text-slate-200">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Customer impact <span className="ml-2 text-[11px] font-normal text-slate-400">{impact.healthy}/{impact.total} services healthy · {impact.sim_minutes} simulated min</span></h2>
        {onClose && <button type="button" onClick={onClose} aria-label="Hide service impact" className="text-slate-400 hover:text-white">×</button>}
      </div>
      <ul className="mt-2 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
        {impact.services.map((s) => {
          const tone = TONE[s.status] || TONE.up
          const pct = Math.min(100, s.budget_used_pct || 0)
          return (
            <li key={s.id} data-testid={`dc-service-${s.id}`} data-status={s.status} className="rounded border border-slate-700 p-2">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-xs font-semibold">{s.name}</div>
                  <div className="text-[11px] text-slate-400">{s.customer} · SLA {s.sla_pct}%</div>
                </div>
                <span className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-semibold ${tone.cls}`}><tone.Icon size={11} />{tone.label}</span>
              </div>
              {s.reasons.length > 0 && <div className="mt-1 text-[11px] text-slate-300">{s.reasons.join(' · ')}</div>}
              <div className="mt-2" aria-label={`Downtime budget ${pct}% used`}>
                <div className="h-1.5 w-full overflow-hidden rounded bg-slate-700">
                  <div className={`h-full ${s.sla_breached ? 'bg-red-500' : pct > 50 ? 'bg-amber-400' : 'bg-emerald-500'}`} style={{ width: `${pct}%` }} />
                </div>
                <div className="mt-0.5 text-[10px] text-slate-400">
                  {s.sla_breached ? 'SLA breached' : `Downtime budget ${pct}% used`} ({s.down_minutes} of {s.budget_minutes} min per 30 days)
                </div>
              </div>
            </li>
          )
        })}
      </ul>
      <p className="mt-2 text-[10px] text-slate-500">{impact.note}</p>
    </section>
  )
}
