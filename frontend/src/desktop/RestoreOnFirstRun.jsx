import { useEffect, useRef, useState } from 'react'
import { desktopApi, errMsg } from './api'

/** Bring progress back while setting up: from a backup file, or the newest automatic backup on this computer. */
export default function RestoreOnFirstRun() {
  const input = useRef(null)
  const [latest, setLatest] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null) // {error: bool, text}

  useEffect(() => {
    Promise.resolve().then(() => desktopApi.backups()).then((d) => setLatest(d?.files?.[0] ?? null)).catch(() => {})
  }, [])

  const run = async (fn) => {
    setBusy(true); setMessage(null)
    try {
      const r = await fn()
      setMessage({ text: `Restored ${r.scenarios} labs, ${r.tutorials} tutorials and ${r.certificates || 0} certificates.` })
    } catch (e) {
      setMessage({ error: true, text: errMsg(e) })
    } finally { setBusy(false) }
  }

  const fromFile = (file) => run(async () => {
    let data
    try { data = JSON.parse(await file.text()) } catch { throw new Error('This is not a FixItLab backup file.') }
    return desktopApi.restoreBackup(data)
  })

  return (
    <div className="mt-4 text-sm text-surface-400">
      <p className="m-0">Used FixItLab before?</p>
      <div className="flex flex-wrap gap-2 mt-2">
        <button type="button" className="btn-secondary text-xs" disabled={busy} onClick={() => input.current.click()}>Restore from a backup file</button>
        {latest && (
          <button type="button" className="btn-secondary text-xs" disabled={busy}
            onClick={() => run(() => desktopApi.backupAction({ action: 'restore-file', name: latest.name }))}>
            Restore automatic backup of {new Date(latest.created).toLocaleDateString()}
          </button>
        )}
      </div>
      <input ref={input} type="file" accept="application/json,.json" className="hidden" aria-label="Backup file"
        onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) fromFile(file) }} />
      {message && <p role={message.error ? 'alert' : 'status'} className={`mb-0 ${message.error ? 'text-amber-300' : 'text-emerald-300'}`}>{message.text}</p>}
    </div>
  )
}
