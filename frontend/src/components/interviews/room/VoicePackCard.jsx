import { useCallback, useEffect, useState } from 'react'
import { CheckCircle2, Download, Loader2 } from 'lucide-react'
import api from '../../../api/client'

const mb = (bytes) => `${Math.round(bytes / 1e6)} MB`
const NAMES = { en: 'English', hi: 'Hindi', te: 'Telugu' }

/**
 * The interviewer's voice (and Hindi/Telugu speech recognition) is downloaded once and then works offline.
 * `onStatus(ready)` tells the lobby whether the chosen language is fully installed.
 */
export default function VoicePackCard({ language, onStatus }) {
  const [status, setStatus] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const { data } = await api.get('/interviews/speech/status/', { params: { language } })
      setStatus(data)
      setError('')
    } catch {
      setError('The voice status could not be read.')
    }
  }, [language])

  useEffect(() => { setStatus(null); load() }, [load])
  useEffect(() => { if (status?.language === language) onStatus?.(status.ready) }, [status, language, onStatus])

  const active = !!status?.download?.active
  useEffect(() => {
    if (!active) return undefined
    const id = setInterval(load, 1500)
    return () => clearInterval(id)
  }, [active, load])

  const start = async () => {
    setError('')
    try {
      const { data } = await api.post('/interviews/speech/download/', { language })
      setStatus(data)
    } catch {
      setError('The download could not be started.')
    }
  }

  if (!status) {
    return <p className="text-xs text-surface-500" role="status">{error || 'Checking the interviewer voice…'}</p>
  }
  if (status.ready) {
    return (
      <p className="text-xs text-emerald-300 flex items-center gap-1.5" data-testid="voice-pack-ready">
        <CheckCircle2 size={13} /> {NAMES[language]} voice is installed and works offline.
      </p>
    )
  }
  const { done, total } = status.download
  const problem = error || (!active && status.download.error)
  return (
    <div className="rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-3 py-2 text-xs text-indigo-100 space-y-1.5" data-testid="voice-pack">
      <p>
        {language === 'en'
          ? 'Get the natural interviewer voice. Without it you hear the voice you already have, or your computer\'s system voice.'
          : `${NAMES[language]} needs a one-time download for the interviewer voice and for understanding your answers.`}
        {' '}It is {mb(status.download_bytes)}, stays on this computer and works offline afterwards.
      </p>
      <p className="text-surface-400">
        The interviewer&apos;s voice is computer-generated. The voice models are free but come with their own licences
        {language === 'en' && ' (the English voice is CC BY 4.0, trained on the SYSPIN recordings of the Indian Institute of Science)'}
        {language === 'hi' && ' (the Hindi voice forbids harmful or deceptive use, under BigScience Open RAIL-M)'};
        downloading means you accept them.
      </p>
      {active ? (
        <div role="status">
          <progress className="w-full" value={done} max={total || 1} aria-label="Voice download progress" />
          <p className="text-surface-400">{mb(done)} of {mb(total)}{status.download.language !== language ? ' (another language is downloading)' : ''}</p>
        </div>
      ) : (
        <button type="button" onClick={start} className="btn-secondary text-xs inline-flex items-center gap-1">
          <Download size={12} /> Download {NAMES[language]} voice
        </button>
      )}
      {problem && <p className="text-amber-300" role="alert">{problem}</p>}
      {active && <p className="text-surface-500"><Loader2 size={11} className="inline animate-spin mr-1" />You can set up your microphone meanwhile.</p>}
    </div>
  )
}
