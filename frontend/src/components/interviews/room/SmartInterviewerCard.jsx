import { useCallback, useEffect, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { desktopApi } from '../../../desktop/api'
import OllamaPanel from '../../../desktop/OllamaPanel'

const MODELS = [
  {
    id: 'gemma3:4b',
    label: 'Gemma 3, 4B (3.3 GB). English, Hindi and Telugu; needs 8 GB of memory or more. Downloading it means you accept the Gemma Terms of Use.',
  },
  { id: 'qwen2.5:1.5b', label: 'Qwen 2.5, 1.5B (1 GB). Smaller computers; English interviews only.' },
]

/** Says who writes the interviewer's replies, and turns the free local model on or off right here. */
export default function SmartInterviewerCard({ language }) {
  const [status, setStatus] = useState(null)
  const [mode, setMode] = useState('auto')
  const [open, setOpen] = useState(false)
  const [choice, setChoice] = useState(MODELS[0].id)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [s, cfg] = await Promise.all([desktopApi.ollamaStatus(), desktopApi.getSetup?.() ?? {}])
      setStatus(s)
      setMode(cfg?.interview_llm || 'auto')
    } catch { /* not the desktop app, or the server is busy: the interview works without it */ }
  }, [])

  useEffect(() => { load() }, [load])

  const save = useCallback(async (patch) => {
    setError('')
    try {
      await desktopApi.saveSetup(patch)
      setOpen(false)
      await load()
    } catch {
      setError('That setting could not be saved.')
    }
  }, [load])

  const ready = useCallback((model) => save({ interview_llm: 'ollama', ollama_model: model }), [save])

  if (!status) return null
  const model = status.selected_model
  const installed = !!status.running && !!model && (status.models || []).some((m) => m === model || m === `${model}:latest`)
  const on = installed && mode !== 'builtin'
  const text = on
    ? `Smarter interviewer is on: ${model}, running on this computer, reacts to what you say and writes its own follow-up questions.`
    : 'The interviewer uses prepared questions and follow-ups. Turn on the free local model for replies based on what you actually say, in English, Hindi or Telugu. Nothing leaves this computer.'
  const weak = on && language !== 'en' && model.startsWith('qwen2.5:1.5b')
  return (
    <div className="text-xs text-surface-400 space-y-2" data-testid="smart-interviewer">
      <p className="flex items-start gap-1.5">
        <Sparkles size={13} className={`mt-0.5 shrink-0 ${on ? 'text-emerald-300' : 'text-indigo-300'}`} />
        <span>
          {text}{' '}
          {on
            ? <button type="button" className="text-indigo-300 underline" onClick={() => save({ interview_llm: 'builtin' })}>Turn off</button>
            : !open && (
              <button type="button" className="text-indigo-300 underline" onClick={() => (installed ? ready(model) : setOpen(true))}>
                Turn on smarter interviewer
              </button>
            )}
        </span>
      </p>
      {weak && <p className="text-amber-300">This small model is weak in Hindi and Telugu. Gemma 3 does better.</p>}
      {open && !on && (
        <div className="space-y-2 rounded-lg border border-surface-700 px-3 py-2">
          <fieldset className="space-y-1">
            <legend className="text-surface-300">Choose a model</legend>
            {MODELS.map((m) => (
              <label key={m.id} className="flex items-start gap-1.5">
                <input type="radio" name="interview-model" checked={choice === m.id} onChange={() => setChoice(m.id)} />
                <span>{m.label}</span>
              </label>
            ))}
          </fieldset>
          <OllamaPanel key={choice} recommendedModel={choice} onReady={ready} />
        </div>
      )}
      {error && <p className="text-amber-300" role="alert">{error}</p>}
    </div>
  )
}
