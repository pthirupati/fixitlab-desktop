import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Sparkles } from 'lucide-react'
import { desktopApi } from '../../../desktop/api'

/** Says whether follow-up questions come from the local model, and how to switch that on. */
export default function SmartInterviewerCard({ language }) {
  const [status, setStatus] = useState(null)

  useEffect(() => {
    let alive = true
    desktopApi.ollamaStatus().then((s) => { if (alive) setStatus(s) }).catch(() => {})
    return () => { alive = false }
  }, [])

  if (!status) return null
  const model = status.selected_model
  const on = !!status.running && !!model && (status.models || []).some((m) => m === model || m === `${model}:latest`)
  let text
  if (language !== 'en') {
    text = 'Hindi and Telugu interviews use prepared questions and follow-ups. A local AI model adds its own follow-ups in English interviews.'
  } else if (on) {
    text = `Smarter interviewer is on: follow-up questions are written by ${model} on this computer.`
  } else {
    text = 'Follow-up questions are prepared ones. For follow-ups based on what you actually said, set up the free local AI (Ollama).'
  }
  return (
    <p className="text-xs text-surface-400 flex items-start gap-1.5" data-testid="smart-interviewer">
      <Sparkles size={13} className={`mt-0.5 shrink-0 ${on && language === 'en' ? 'text-emerald-300' : 'text-indigo-300'}`} />
      <span>
        {text}{' '}
        {!on && language === 'en' && <Link to="/desktop" className="text-indigo-300 underline">Open AI settings</Link>}
      </span>
    </p>
  )
}
