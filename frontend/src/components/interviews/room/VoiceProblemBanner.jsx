import { AlertTriangle, Keyboard, RefreshCw, Settings2 } from 'lucide-react'

/** Clear failure + recovery for mic / permission / STT problems. The interview keeps going in Type mode. */
export default function VoiceProblemBanner({ problem, onRetry, onType, onDevice, onDismiss }) {
  if (!problem) return null
  const has = (a) => problem.actions.includes(a)
  return (
    <div className="mx-4 mb-1 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-100" role="alert" data-testid="voice-problem">
      <p className="font-medium flex items-center gap-1.5"><AlertTriangle size={13} /> {problem.title}</p>
      <p className="mt-0.5 text-amber-100/90">{problem.message}</p>
      <div className="mt-1.5 flex flex-wrap gap-2">
        {has('retry') && (
          <button type="button" onClick={onRetry} className="px-2 py-1 rounded-md bg-amber-400/20 hover:bg-amber-400/30 inline-flex items-center gap-1">
            <RefreshCw size={12} /> Retry voice
          </button>
        )}
        {has('device') && (
          <button type="button" onClick={onDevice} className="px-2 py-1 rounded-md bg-amber-400/20 hover:bg-amber-400/30 inline-flex items-center gap-1">
            <Settings2 size={12} /> Choose microphone
          </button>
        )}
        {has('type') && (
          <button type="button" onClick={onType} className="px-2 py-1 rounded-md bg-amber-400/20 hover:bg-amber-400/30 inline-flex items-center gap-1">
            <Keyboard size={12} /> Type instead
          </button>
        )}
        <button type="button" onClick={onDismiss} className="px-2 py-1 text-amber-200/70 hover:text-amber-100">Dismiss</button>
      </div>
    </div>
  )
}
