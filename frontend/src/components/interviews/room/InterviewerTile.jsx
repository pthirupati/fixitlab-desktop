import { Volume2, Sparkles, Pencil, Mic } from 'lucide-react'
import { stageLabel, roundKindLabel } from '../../../hooks/interview/turnResponse'
import './room.css'

const BARS = [38, 64, 52, 80, 46, 70, 58, 88, 50, 66, 42, 74]

function initials(name) {
  if (!name) return 'AI'
  const p = name.trim().split(/\s+/)
  return ((p[0]?.[0] || '') + (p[1]?.[0] || '')).toUpperCase() || 'AI'
}

/**
 * The interviewer's video tile. Reuses the room's avatar/waveform CSS so it sits
 * in the existing grid, and adds: a state pill that distinguishes speaking /
 * listening / "writing notes" (thinking), the persona's role, and a round + stage
 * chip. Every text slot has a reserved height, so state changes do not shift layout.
 */
export default function InterviewerTile({
  name = 'Interviewer', title = '', roundTitle = '', phase = 'idle',
  stage = '', roundKind = '', planMinutesLeft = null, caption = '', live = true,
}) {
  const speaking = phase === 'interviewer_speaking'
  const thinking = phase === 'interviewer_thinking'
  const listening = phase === 'candidate_turn' || phase === 'candidate_speaking' || phase === 'candidate_thinking'
  const pill = speaking ? `${name} is speaking`
    : thinking ? `${name} is writing notes`
      : listening ? `${name} is listening` : 'Connected'
  const first = (name || 'Interviewer').split(' ')[0]
  const chips = [roundKindLabel(roundKind), stageLabel(stage)].filter(Boolean)
  if (planMinutesLeft != null) chips.push(`~${planMinutesLeft}m of questions left`)

  return (
    <div className="interview-stage-ai">
      <div className="interview-stage-ai-bg" aria-hidden />
      <div className="interview-stage-ai-center">
        <div className={`interview-avatar-wrap ${speaking ? 'is-speaking' : thinking ? 'is-thinking' : ''}`}>
          <span className="interview-avatar-ring interview-avatar-ring-1" aria-hidden />
          <span className="interview-avatar-ring interview-avatar-ring-2" aria-hidden />
          <div className="interview-avatar-core">
            <span className="interview-avatar-initials">{initials(name)}</span>
          </div>
        </div>
        <div className={`interview-waveform ${speaking ? 'is-active' : ''}`} aria-hidden>
          {BARS.map((h, i) => (
            <span key={i} className="interview-waveform-bar" style={{ '--h': `${h}%`, '--i': i }} />
          ))}
        </div>
        <p className="interview-stage-ai-name">{name}</p>
        <p className="interview-stage-ai-role min-h-[1.1rem]">{title}</p>
        <p className="interview-stage-ai-round min-h-[1.1rem]" data-testid="stage-chip">
          {chips.length ? chips.join(' · ') : roundTitle}
        </p>
      </div>

      <div
        className={`interview-status-pill ${speaking ? 'is-speaking' : listening ? 'is-listening' : thinking ? 'is-thinking' : ''}`}
        role="status"
        aria-label={pill}
      >
        {speaking ? <Volume2 size={12} />
          : thinking ? <Pencil size={12} className="rm-pen" />
            : listening ? <Mic size={12} /> : <Sparkles size={12} />}
        <span>{thinking ? (
          <span className="rm-notes">{first} is writing notes<span className="rm-notes-dots" aria-hidden><i /><i /><i /></span></span>
        ) : pill}</span>
      </div>

      <div className={`interview-freevoice-badge ${live ? 'is-live' : ''}`}>
        <span className="interview-live-dot-sm" aria-hidden />
        <span>Live call</span>
      </div>

      {caption && (
        <div className="interview-caption interview-caption-ai">
          <span className="interview-caption-name">{name}</span>
          <p className="interview-caption-text">{caption}</p>
        </div>
      )}
    </div>
  )
}
