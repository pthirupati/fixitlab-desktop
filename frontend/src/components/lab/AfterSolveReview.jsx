import { useState } from 'react'
import { labApi } from '../../api/labs'

/** After a solve: the commands this run took, to compare with the solution below. */
export default function AfterSolveReview({ sessionId }) {
  const [commands, setCommands] = useState(null)
  const [failed, setFailed] = useState(false)

  const load = async (event) => {
    if (!event.currentTarget.open || commands) return
    setFailed(false)
    try {
      const data = await labApi.getCommandHistory(sessionId)
      const rows = Array.isArray(data) ? data : data?.commands || []
      setCommands(rows.map((r) => (typeof r === 'string' ? r : r.command)).filter(Boolean))
    } catch {
      setFailed(true)
    }
  }

  return (
    <details onToggle={load} className="border-t border-surface-800 pt-4">
      <summary className="cursor-pointer text-xs font-semibold text-surface-200 uppercase">Review your commands</summary>
      {failed && <p role="alert" className="text-xs text-surface-400 mt-2">The commands could not be loaded.</p>}
      {commands && (commands.length === 0 ? (
        <p className="text-xs text-surface-400 mt-2">No terminal commands were recorded for this lab.</p>
      ) : (
        <>
          <p className="text-xs text-surface-400 mt-2">
            {commands.length} command{commands.length === 1 ? '' : 's'}. Which of them moved you forward, and which would you skip next time?
          </p>
          <pre tabIndex={0} aria-label="Your commands" className="mt-1 max-h-40 overflow-auto rounded bg-surface-950 p-2 text-[11px] text-surface-300">{commands.join('\n')}</pre>
        </>
      ))}
    </details>
  )
}
