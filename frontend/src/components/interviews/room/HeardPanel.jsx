import { Ear } from 'lucide-react'
import './room.css'

/**
 * "What I heard": the interviewer's short paraphrase of each answer
 * (backend `answer_summary`). Lets the candidate see the interviewer understood
 * them, and spot a mis-transcription early. Renders nothing until the backend
 * supplies at least one summary, so a v1 engine looks exactly as before.
 */
export default function HeardPanel({ items = [], personaName = 'The interviewer' }) {
  const list = items.filter((i) => i?.summary)
  if (!list.length) return null
  const latest = list[list.length - 1]
  const earlier = list.slice(0, -1).reverse()
  return (
    <details className="rm-heard mx-3 mt-2 mb-1 rounded-md bg-surface-900/60 px-3 py-2 text-xs" open data-testid="heard-panel">
      <summary className="cursor-pointer select-none text-indigo-200 inline-flex items-center gap-1.5 font-medium">
        <Ear size={13} /> What I heard
      </summary>
      <p className="mt-1.5 text-surface-200 leading-snug" aria-live="polite">{latest.summary}</p>
      <p className="mt-1 text-[10px] text-surface-500">
        {personaName.split(' ')[0]}&apos;s summary of your last answer. If it is wrong, say so and I will correct it.
      </p>
      {earlier.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-[11px] text-surface-400">Earlier answers ({earlier.length})</summary>
          <ul className="mt-1 space-y-1 text-surface-300 list-disc pl-4">
            {earlier.map((i) => <li key={i.id}>{i.summary}</li>)}
          </ul>
        </details>
      )}
    </details>
  )
}
