import { useCallback, useEffect, useRef, useState } from 'react'
import { desktopApi, waitForJob, openExternal, errMsg } from './api'
import { ProgressBar, Spinner, Pill } from './ui'
import { SLOW_GEMMA } from './localModels'

export const gigabytes = (bytes) => `${(bytes / 1e9).toFixed(1)} GB`

/**
 * One button to a working local model: the server (unless there already is an Ollama) and the model are
 * downloaded in the background, and carried on after a restart. No account and no other window.
 * Used by Settings and the interview lobby. `onReady(model)` fires once ready.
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

  const run = useCallback(async (name, start) => {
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
  }, [refresh])

  // A setup already under way (started by the first-run wizard, or before a restart): show its progress.
  const followed = useRef('')
  const running = st?.setup?.job?.state === 'running' ? st.setup.job : null
  useEffect(() => {
    if (!running || followed.current === running.id) return
    followed.current = running.id
    run('setup', () => Promise.resolve(running))
  }, [running, run])

  const setup = () => run('setup', async () => {
    const started = await desktopApi.ollamaSetup(model)
    followed.current = started?.id
    return started
  })
  const replaceOldApp = () => run('replace', async () => {
    const result = await desktopApi.removeFromAllDownloads(['tool:ollama'])
    if (result.failed?.length) throw new Error(result.failed[0].error)
    return desktopApi.ollamaSetup(model)
  })

  const plan = st?.setup?.plan
  const total = plan ? (plan.server_bytes || 0) + (st.setup.model_bytes?.[model] || 0) : 0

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

      {!ready && !installedAs && model && plan?.possible !== false && st.can_auto_install !== false && (
        <div className="space-y-1">
          <button className="btn-primary text-sm" disabled={!!busy} onClick={setup}>
            {st.installed ? `Download ${model}` : 'Set up local AI'}
          </button>
          <p className="text-xs text-surface-400 m-0">
            Free, with no account or key.{total ? ` Downloads about ${gigabytes(total)} and carries on if you close the app.` : ''}
          </p>
        </div>
      )}
      {!ready && plan?.reason && <p className="text-xs text-amber-300 m-0">{plan.reason}</p>}
      {!st.installed && st.can_auto_install === false && (
        <div className="flex flex-wrap gap-2">
          <button className="btn-secondary text-sm" onClick={() => openExternal(st.download_page)}>Open download page</button>
          <button className="btn-secondary text-sm" disabled={!!busy} onClick={refresh}>I installed it, re-check</button>
        </div>
      )}
      {st.installed && !st.running && (
        <button className="btn-primary text-sm" disabled={!!busy} onClick={() => run('start', desktopApi.ollamaStart)}>
          {busy === 'start' ? 'Starting…' : 'Start Ollama'}
        </button>
      )}
      {st.old_app && (
        <div className="space-y-1">
          <p className="text-xs text-surface-400 m-0">
            An earlier version of FixItLab installed the full Ollama application, which asks you to sign in.
            FixItLab no longer needs it. Downloaded models are kept.
          </p>
          <button className="btn-secondary text-sm" disabled={!!busy} onClick={replaceOldApp}>Replace it (removes the old application)</button>
        </div>
      )}

      {model.startsWith('gemma') && st.gpu === '' && <p className="text-xs text-amber-300 m-0">{SLOW_GEMMA}</p>}
      {model.startsWith('gemma') && (
        <p className="text-xs text-surface-400 m-0">
          Gemma is provided under and subject to Google&apos;s Gemma Terms of Use. Downloading it means you accept them.{' '}
          <button type="button" className="text-indigo-300 underline" onClick={() => openExternal('https://ai.google.dev/gemma/terms')}>
            Read the terms
          </button>
        </p>
      )}

      {busy && (
        <ProgressBar percent={job?.percent ?? 0} label={job?.message || (busy === 'setup' ? 'Setting up local AI…' : 'Working…')} />
      )}
      {busy === 'setup' && job?.id && (
        <button className="btn-secondary text-sm" onClick={() => desktopApi.cancelJob(job.id).catch((e) => setError(errMsg(e)))}>Cancel download</button>
      )}
      {error && <p role="alert" className="text-sm text-amber-300 m-0">{error}</p>}
      {!busy && st.setup?.pending && (
        <p className="text-xs text-surface-400 m-0">Setup is not finished. It is tried again by itself; choose the built-in engine to stop it.</p>
      )}
    </div>
  )
}
