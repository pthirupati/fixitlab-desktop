import { useEffect, useState } from 'react'
import { desktopApi, errMsg } from './api'

/** Settings > Erase my data. Carried out at the next start, so it can be taken back until then. */
export default function EraseSection() {
  const [typed, setTyped] = useState('')
  const [workspaces, setWorkspaces] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    Promise.resolve(desktopApi.erasePending?.())
      .then((d) => { if (alive) setPending(Boolean(d?.pending)) })
      .catch(() => {})
    return () => { alive = false }
  }, [])

  const send = async (body) => {
    setError('')
    try {
      const d = await desktopApi.erase(body)
      setPending(Boolean(d?.pending))
      setTyped('')
    } catch (e) {
      setError(errMsg(e))
    }
  }

  return (
    <section className="glass-card rounded-2xl p-5 mb-5 space-y-3" aria-labelledby="erase-title">
      <h2 id="erase-title" className="text-lg font-semibold m-0 text-white">Erase my data</h2>
      <p className="text-sm text-surface-400 m-0">
        Removes your progress, notes, interview transcripts and resume, terminal history, logs, the copies of
        the database and the automatic backups, also from a folder you chose for them (if it is connected).
        Backups you exported yourself contain your transcripts, unencrypted, and are yours to delete.
        Downloaded models stay; remove them under Disk space.
      </p>
      {pending ? (
        <div className="text-sm text-amber-300 space-y-2" role="status">
          <p className="m-0">Your data will be erased when you next open FixItLab. Quit the app to finish.</p>
          <button type="button" className="btn-secondary text-sm" onClick={() => send({ cancel: true })}>Keep my data</button>
        </div>
      ) : (
        <div className="space-y-2 text-sm">
          <label className="flex items-center gap-2 text-surface-300">
            <input type="checkbox" checked={workspaces} onChange={(e) => setWorkspaces(e.target.checked)} />
            Also delete my workspace folders
          </label>
          <label className="block text-surface-300">
            Type ERASE to confirm
            <input className="input-field block mt-1" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </label>
          <button
            type="button"
            className="btn-secondary text-sm"
            disabled={typed !== 'ERASE'}
            onClick={() => send({ confirm: typed, workspaces })}
          >
            Erase on next start
          </button>
        </div>
      )}
      {error && <p className="text-sm text-red-400 m-0" role="alert">{error}</p>}
    </section>
  )
}
