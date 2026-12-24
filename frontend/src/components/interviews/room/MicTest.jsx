import { useEffect, useRef, useState } from 'react'
import { Loader2, Mic, Square } from 'lucide-react'
import { serverTranscribe } from '../../../hooks/useInterviewVoice'

const MAX_MS = 8000

/** Preflight check of the whole voice path: record a sentence, show what was heard. */
export default function MicTest({ stream, format, language = 'en' }) {
  const [state, setState] = useState('idle')       // idle | recording | working
  const [result, setResult] = useState(null)       // { ok, text }
  const recorderRef = useRef(null)
  const timerRef = useRef(null)

  useEffect(() => () => {
    clearTimeout(timerRef.current)
    const r = recorderRef.current
    recorderRef.current = null
    if (r && r.state !== 'inactive') r.stop()
  }, [])

  const stop = () => {
    clearTimeout(timerRef.current)
    if (recorderRef.current?.state === 'recording') recorderRef.current.stop()
  }

  const start = () => {
    setResult(null)
    try {
      const chunks = []
      const recorder = new MediaRecorder(new MediaStream(stream.getAudioTracks()))
      recorderRef.current = recorder
      recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data) }
      recorder.onstop = async () => {
        if (recorderRef.current !== recorder) return
        setState('working')
        try {
          const type = (recorder.mimeType || 'audio/webm').split(';')[0]
          const heard = await serverTranscribe(new Blob(chunks, { type }), type, '', language, format)
          const text = (heard?.transcript || '').trim()
          setResult(text
            ? { ok: true, text }
            : { ok: false, text: 'No speech was heard. Check the selected microphone and try again.' })
        } catch (err) {
          setResult({ ok: false, text: err?.message || 'The microphone test failed. Try again.' })
        }
        setState('idle')
      }
      recorder.start()
      setState('recording')
      timerRef.current = setTimeout(stop, MAX_MS)
    } catch {
      setResult({ ok: false, text: 'This microphone could not be recorded. Pick another one and try again.' })
    }
  }

  return (
    <div className="space-y-1.5" data-testid="mic-test">
      <button
        type="button"
        onClick={state === 'recording' ? stop : start}
        disabled={state === 'working'}
        className="btn-secondary text-xs inline-flex items-center gap-1"
      >
        {state === 'working' ? <Loader2 size={12} className="animate-spin" />
          : state === 'recording' ? <Square size={12} /> : <Mic size={12} />}
        {state === 'recording' ? 'Stop and check' : state === 'working' ? 'Checking…' : 'Test voice answer'}
      </button>
      <p className={`text-xs ${result ? (result.ok ? 'text-emerald-300' : 'text-amber-300') : 'text-surface-500'}`} role="status">
        {state === 'recording' ? 'Listening. Say a sentence, then press Stop.'
          : result ? (result.ok ? `Heard: "${result.text}"` : result.text)
            : 'Say a sentence to check that your answers will be understood. Speech is processed on this computer.'}
      </p>
    </div>
  )
}
