import { Clock, Timer } from 'lucide-react'
import { useRunner } from './MonitoringLabWorkbench'

/** The lab's virtual clock. `for:` / pending periods, silences and mute timings only move when the learner waits, so every
 *  console of a graded monitoring lab carries the same Wait control. */
export default function LabClockBar({ state, sessionId, onReload, light = false }) {
  const { run, msg, busy } = useRunner(sessionId, onReload)
  const clock = state?.mon_view?.clock
  if (!clock) return null
  return (
    <div className={`flex flex-wrap items-center gap-3 mb-3 text-xs ${light ? 'text-gray-700' : 'text-[#8a93b2]'}`} data-testid="lab-clock-bar">
      <span className="flex items-center gap-1 font-semibold"><Clock size={13} /> <span data-testid="lab-clock">{clock}</span></span>
      <span>Alerts only move from pending to firing when time passes.</span>
      <span className="flex items-center gap-1 ml-auto"><Timer size={13} />
        {[[5, '5 min'], [15, '15 min'], [60, '1 hour']].map(([m, label]) => (
          <button key={m} type="button" className={light ? 'px-2 py-1 rounded border border-gray-300 bg-white text-gray-800 hover:bg-gray-50' : 'mon-btn'} disabled={busy}
            data-testid={`lab-wait-${m}`} onClick={() => run('mon_advance', { minutes: m })}>Wait {label}</button>
        ))}
      </span>
      {msg && !msg.ok && <span className="text-red-500">{msg.text}</span>}
    </div>
  )
}
