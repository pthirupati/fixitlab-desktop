import { useCallback, useEffect, useState } from 'react'
import { desktopApi, errMsg } from './api'

const when = (iso) => new Date(iso).toLocaleString()

/** Weekly backup files and the copies of the database the app keeps, with restore. */
export default function AutoBackupSection() {
  const [info, setInfo] = useState(null)
  const [folder, setFolder] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null) // {error: bool, text}

  const show = useCallback((data) => { setInfo(data); setFolder(data.folder || '') }, [])

  useEffect(() => {
    Promise.resolve().then(() => desktopApi.backups()).then(show).catch(() => {})
  }, [show])

  const act = async (body, done) => {
    setBusy(true); setMessage(null)
    try {
      const data = await desktopApi.backupAction(body)
      if (data.files) show(data)
      setMessage({ text: done })
    } catch (e) {
      setMessage({ error: true, text: errMsg(e) })
    } finally { setBusy(false) }
  }

  const confirmAct = (question, body, done) => { if (window.confirm(question)) act(body, done) }

  if (!info?.files) return null
  return (
    <section className="glass-card rounded-2xl p-5 mb-5" aria-labelledby="auto-backup-title">
      <h2 id="auto-backup-title" className="text-lg font-semibold mt-0 mb-2 text-white">Automatic backups</h2>
      <label className="flex items-center gap-2 text-sm text-surface-300">
        <input type="checkbox" checked={info.enabled} disabled={busy}
          onChange={(e) => act({ action: 'settings', enabled: e.target.checked }, 'Saved.')} />
        Write a backup file once a week
      </label>
      <div className="flex flex-wrap items-end gap-2 mt-3">
        <label className="text-sm text-surface-400 flex-1 min-w-[240px]">
          Folder (leave empty for {info.default_folder})
          <input className="input-field w-full mt-1" value={folder} onChange={(e) => setFolder(e.target.value)} />
        </label>
        <label className="text-sm text-surface-400">
          Keep
          <select className="input-field block mt-1" value={info.keep} disabled={busy}
            onChange={(e) => act({ action: 'settings', keep: Number(e.target.value) }, 'Saved.')}>
            {[...new Set([3, 5, 10, 20, info.keep])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <button type="button" className="btn-secondary text-sm" disabled={busy}
          onClick={() => act({ action: 'settings', folder }, 'Folder saved.')}>Save folder</button>
        <button type="button" className="btn-secondary text-sm" disabled={busy}
          onClick={() => act({ action: 'now' }, 'Backup written.')}>Back up now</button>
      </div>

      <ul className="list-none p-0 mt-3 mb-0 space-y-1 text-sm text-surface-300">
        {info.files.map((f) => (
          <li key={f.name} className="flex items-center justify-between gap-3">
            <span>{when(f.created)}</span>
            <button type="button" className="btn-secondary text-xs" disabled={busy}
              aria-label={`Restore backup of ${when(f.created)}`}
              onClick={() => confirmAct('Add the progress in this backup to what is here?', { action: 'restore-file', name: f.name }, 'Backup restored.')}>
              Restore
            </button>
          </li>
        ))}
      </ul>

      {info.copies.length > 0 && (
        <>
          <h3 className="text-sm font-semibold text-white mt-4 mb-1">Copies of the database</h3>
          <p className="text-sm text-surface-400 mt-0">
            Made before each upgrade and each replacement. Going back to one replaces your current data; the current
            data is kept as a new copy.
          </p>
          <ul className="list-none p-0 m-0 space-y-1 text-sm text-surface-300">
            {info.copies.map((c) => (
              <li key={c.name} className="flex items-center justify-between gap-3">
                <span>{when(c.created)} ({c.name})</span>
                <button type="button" className="btn-secondary text-xs" disabled={busy}
                  aria-label={`Go back to ${c.name}`}
                  onClick={() => confirmAct('Replace your data with this copy the next time FixItLab starts?', { action: 'restore-copy', name: c.name }, 'Quit and reopen FixItLab to finish.')}>
                  Go back to this
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {info.pending && (
        <p role="status" className="text-sm text-amber-300 mb-0">
          {info.pending} will replace your data when FixItLab next starts.{' '}
          <button type="button" className="underline" disabled={busy} onClick={() => act({ action: 'cancel-restore' }, 'Cancelled.')}>Cancel</button>
        </p>
      )}
      {message && <p role={message.error ? 'alert' : 'status'} className={`text-sm mb-0 ${message.error ? 'text-amber-300' : 'text-emerald-300'}`}>{message.text}</p>}
    </section>
  )
}
