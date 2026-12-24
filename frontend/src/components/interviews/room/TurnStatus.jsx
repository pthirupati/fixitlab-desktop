import { Mic, Volume2, Pencil, Hand, RotateCcw, SkipForward, MessageCircleQuestion, Check } from 'lucide-react'
import { useStoreValue } from '../../../hooks/interview/interimStore'
import { InterimLine } from './LiveCaptions'
import MicLevelMeter from './MicLevelMeter'
import './room.css'

function Countdown({ store }) {
  const c = useStoreValue(store)
  const frac = c && c.total > 0 ? Math.max(0, Math.min(1, c.remaining / c.total)) : 0
  return (
    <div className="rm-countdown" aria-hidden>
      {c ? <span style={{ transform: `scaleX(${frac})` }} /> : null}
    </div>
  )
}

/**
 * Turn-taking strip: whose turn it is, a clear end-of-turn indicator (a draining
 * bar while the silence window runs), "I'm still thinking", and the gentle
 * silence ladder (nudge, then repeat / rephrase / move on). Fixed min-height.
 */
export default function TurnStatus({
  phase, personaName = 'The interviewer', countdownStore, interimStore, mode = 'hands_free',
  canInterrupt = false, held = false, silencePrompt = 'none', askMode = false, pttActive = false,
  onHold, onRelease, onRepeat, onRephrase, onMoveOn, onDone, stream = null,
}) {
  const first = (personaName || 'The interviewer').split(' ')[0]
  let pillClass = 'is-wait'
  let icon = <Mic size={12} />
  let text = 'Ready when you are'
  if (phase === 'interviewer_speaking') {
    pillClass = 'is-them'; icon = <Volume2 size={12} />
    text = mode === 'push_to_talk'
      ? `${first} is speaking. Hold Space to jump in.`
      : canInterrupt ? `${first} is speaking. Just start talking to jump in.` : `${first} is speaking.`
  } else if (phase === 'interviewer_thinking') {
    pillClass = 'is-them'; icon = <Pencil size={12} className="rm-pen" />
    text = `${first} is writing notes…`
  } else if (phase === 'transcribing') {
    pillClass = 'is-them'; icon = <Pencil size={12} className="rm-pen" />
    text = 'Got it. Turning your answer into text…'
  } else if (phase === 'candidate_thinking') {
    pillClass = 'is-wait'; icon = <Hand size={12} />
    text = 'Take your time. I will wait until you tell me you are ready.'
  } else if (phase === 'candidate_speaking') {
    pillClass = 'is-you'; icon = <Mic size={12} />
    text = askMode ? 'Go ahead, ask your question.' : 'Go ahead. I am listening.'
  } else if (phase === 'candidate_turn') {
    pillClass = 'is-you'; icon = <Mic size={12} />
    text = mode === 'push_to_talk'
      ? (pttActive ? 'Recording. Release Space when you are done.' : 'Hold Space (or the Talk button) to answer.')
      : (askMode ? 'Go ahead, ask your question.' : 'Your turn. Answer naturally, then pause.')
  } else if (mode === 'push_to_talk') {
    text = 'Push-to-talk: hold Space to answer.'
  }
  const listening = phase === 'candidate_turn' || phase === 'candidate_speaking' || phase === 'candidate_thinking'

  return (
    <div className="rm-status px-4 pb-1 pt-1" data-testid="turn-status">
      <div className="flex flex-wrap items-center gap-2 min-h-[1.75rem]">
        <span className={`rm-turn-pill ${pillClass}`}>
          <span className="rm-dot" aria-hidden />{icon}
          <span role="status" aria-live="polite">{text}</span>
        </span>
        {listening && stream && <span className="w-24 shrink-0"><MicLevelMeter stream={stream} /></span>}
        {listening && interimStore && (
          <InterimLine store={interimStore} max={60} className="text-[11px] italic text-surface-400 truncate max-w-[40ch]" />
        )}
        <span className="flex-1" />
        {listening && mode === 'hands_free' && onDone && (
          <button
            type="button" onClick={onDone}
            className="text-[11px] px-2 py-1 rounded-md border border-emerald-500/40 text-emerald-200 hover:border-emerald-400 inline-flex items-center gap-1"
          >
            <Check size={12} /> Done answering
          </button>
        )}
        {listening && !held && mode === 'hands_free' && (
          <button
            type="button" onClick={onHold}
            className="text-[11px] px-2 py-1 rounded-md border border-surface-700 text-surface-300 hover:text-white hover:border-surface-500 inline-flex items-center gap-1"
            title="Pause the end-of-answer detection while you think"
          >
            <Hand size={12} /> I&apos;m still thinking
          </button>
        )}
        {listening && held && (
          <button
            type="button" onClick={onRelease}
            className="text-[11px] px-2 py-1 rounded-md bg-emerald-500/20 border border-emerald-500/40 text-emerald-200 inline-flex items-center gap-1"
          >
            I&apos;m ready, carry on
          </button>
        )}
      </div>
      <Countdown store={countdownStore} />
      <div className="min-h-[1.75rem] pt-1 flex flex-wrap items-center gap-2" aria-live="polite">
        {silencePrompt === 'nudge' && (
          <p className="text-[11px] text-amber-300">No rush. Take your time, I am here when you are ready.</p>
        )}
        {silencePrompt === 'offer' && (
          <>
            <p className="text-[11px] text-amber-300">Would it help if I&hellip;</p>
            <button type="button" onClick={onRepeat} className="text-[11px] px-2 py-0.5 rounded-md border border-surface-600 text-surface-200 hover:text-white inline-flex items-center gap-1">
              <RotateCcw size={11} /> repeated the question
            </button>
            <button type="button" onClick={onRephrase} className="text-[11px] px-2 py-0.5 rounded-md border border-surface-600 text-surface-200 hover:text-white inline-flex items-center gap-1">
              <MessageCircleQuestion size={11} /> asked it another way
            </button>
            <button type="button" onClick={onMoveOn} className="text-[11px] px-2 py-0.5 rounded-md border border-surface-600 text-surface-200 hover:text-white inline-flex items-center gap-1">
              <SkipForward size={11} /> moved on
            </button>
          </>
        )}
      </div>
    </div>
  )
}
