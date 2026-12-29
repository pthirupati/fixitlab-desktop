import { useCallback, useEffect, useRef, useState } from 'react'
import { desktopApi, waitForJob, openExternal, errMsg } from './api'
import { ProgressBar, Spinner, Pill } from './ui'

/**
 * Walks the user to a working local model, one action at a time:
 *   not installed -> Install (or open download page) -> not running -> Start
 *   -> model missing -> Download (progress) -> ready.
 * Used by both the setup wizard and the Settings page. `onReady(model)` fires once ready.
 */
export default function OllamaPanel({ recommendedModel, onReady }) {
  const [st, setSt] = useState(null)
  const [busy, setBusy] = useState('')
  const [job, setJob] = useState(null)
  const [error, setError] = useState('')
  const alive = useRef(true)
  const model = recommendedModel || st?.selected_model || st?.recommended_model || ''

  const refresh = useCallback(async () => {
    try {
      const s = await desktopApi.ollamaStatus()
      if (alive.current) setSt(s)
      return s
    } catch (e) {
      if (alive.current) setError(errMsg(e))
      return null
    }
  }, [])

  useEffect(() => { alive.current = true; refresh(); return () => { alive.current = false } }, [refresh])

  const listed = (st?.models || []).find((m) => m === model || m === `${model}:latest`)
  // The same weights under another tag count as installed; that tag is then the name to use.
  const installedAs = listed || st?.installed_as?.[model]
  const readyName = listed ? model : installedAs
  const ready = !!st && st.running && !!installedAs
  useEffect(() => { if (ready) onReady?.(readyName) }, [ready, readyName, onReady])

  const run = async (name, start) => {
    setError(''); setBusy(name); setJob(null)
    try {
      const j = await start()
      if (j?.id) await waitForJob(j.id, (s) => alive.current && setJob(s))
      await refresh()
    } catch (e) {
      if (alive.current) setError(errMsg(e, 'That did not work. You can continue without it and retry later in Settings.'))
    } finally {
      if (alive.current) { setBusy(''); setJob(null) }
    }
  }

  if (!st) return <p className="text-sm text-surface-400 flex items-center gap-2"><Spinner /> Checking for Ollama…</p>

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Pill ok={st.installed}>{st.installed ? 'Ollama installed' : 'Ollama not installed'}</Pill>
        <Pill ok={st.running}>{st.running ? 'Running' : 'Not running'}</Pill>
        {model && (
          <Pill ok={ready}>
            {ready ? `${model} ready` : installedAs ? `${model} downloaded` : `${model} not downloaded`}
          </Pill>
        )}
      </div>

      {!st.installed && (
        <div className="flex flex-wrap gap-2">
          {st.can_auto_install && (
            <button className="btn-primary text-sm" disabled={!!busy} onClick={() => run('install', desktopApi.ollamaInstall)}>
              Install Ollama automatically
            </button>
          )}
          <button className="btn-secondary text-sm" onClick={() => openExternal(st.download_page)}>Open download page</button>
          <button className="btn-secondary text-sm" disabled={!!busy} onClick={refresh}>I installed it, re-check</button>
        </div>
      )}
      {st.installed && !st.running && (
        <button className="btn-primary text-sm" disabled={!!busy} onClick={() => run('start', desktopApi.ollamaStart)}>
          {busy === 'start' ? 'Starting…' : 'Start Ollama'}
        </button>
      )}
      {st.running && model && !installedAs && (
        <button className="btn-primary text-sm" disabled={!!busy} onClick={() => run('pull', () => desktopApi.ollamaPull(model))}>
          Download {model}
        </button>
      )}

      {model.startsWith('gemma') && (
        <p className="text-xs text-surface-400 m-0">
          Gemma is provided under and subject to Google&apos;s Gemma Terms of Use. Downloading it means you accept them.{' '}
          <button type="button" className="text-indigo-300 underline" onClick={() => openExternal('https://ai.google.dev/gemma/terms')}>
            Read the terms
          </button>
        </p>
      )}

      {busy && (
        <ProgressBar
          percent={job?.percent ?? 0}
          label={job?.message || (busy === 'install' ? 'Installing Ollama…' : busy === 'pull' ? 'Downloading model…' : 'Working…')}
        />
      )}
      {busy === 'pull' && job?.id && (
        <button className="btn-secondary text-sm" onClick={() => desktopApi.cancelJob(job.id).catch((e) => setError(errMsg(e)))}>Cancel download</button>
      )}
      {error && <p role="alert" className="text-sm text-amber-300 m-0">{error}</p>}
    </div>
  )
}
