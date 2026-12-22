import { useInterimText } from '../../../hooks/interview/interimStore'

/**
 * The candidate's live caption (interim speech-to-text). Subscribes to the
 * interim store directly so each recognised word re-renders only this node.
 * aria-live is polite + non-atomic: interim text changes per word and an
 * assertive region would make a screen reader talk over the candidate.
 */
export function CandidateCaption({ store, active, name = 'You' }) {
  const text = useInterimText(store)
  if (!active || !text) return null
  return (
    <div className="interview-caption interview-caption-candidate">
      <span className="interview-caption-name">{name}</span>
      <p className="interview-caption-text" aria-live="polite" aria-atomic="false">{text}</p>
    </div>
  )
}

/** One-line echo of what is being captured (admin host view and the status line). */
export function InterimLine({ store, max = 80, className = '' }) {
  const text = useInterimText(store)
  if (!text) return null
  const shown = text.length > max ? `…${text.slice(-max)}` : text
  return <span className={className}>&ldquo;{shown}&rdquo;</span>
}
