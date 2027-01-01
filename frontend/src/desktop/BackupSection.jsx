import { useRef, useState } from 'react'
import { desktopApi, errMsg } from './api'

export default function BackupSection() {
  const input = useRef(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null) // {error: bool, text}

  const run = async (fn) => {
    setBusy(true); setMessage(null)
    try { setMessage({ text: await fn() }) } catch (e) { setMessage({ error: true, text: errMsg(e) }) } finally { setBusy(false) }
  }

  const exportBackup = () => run(async () => {
    const data = await desktopApi.exportBackup()
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `fixitlab-backup-${new Date().toISOString().slice(0, 10)}.json`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    return 'Choose where to save the backup file.'
  })

  const restore = (file) => run(async () => {
    let data
    try { data = JSON.parse(await file.text()) } catch { throw new Error('This is not a FixItLab backup file.') }
    const r = await desktopApi.restoreBackup(data)
    return `Restored ${r.scenarios} labs, ${r.tutorials} tutorials, ${r.achievements} achievements, `
      + `${r.bookmarks} bookmarks, ${r.notes} notes, ${r.lab_sessions} lab sessions, ${r.interviews} interviews, `
      + `${r.certificates} certificates, ${r.projects || 0} projects and ${r.workspaces || 0} workspaces.${r.skipped ? ` ${r.skipped} items could not be matched and were skipped.` : ''}`
  })

  return (
    <section className="glass-card rounded-2xl p-5 mb-5" aria-labelledby="backup-title">
      <h2 id="backup-title" className="text-lg font-semibold mt-0 mb-2 text-white">Backup &amp; restore</h2>
      <p className="text-sm text-surface-400 mt-0">
        Save your solved labs, scores, lab history, projects, tickets, workspace folders, tutorials, your interview
        setup, transcripts and reports, certificates, achievements, bookmarks, notes and preferences to a file.
        Restoring adds to what is here and never lowers your progress. Resume files and recorded video are not
        included, and very large workspaces are only partly included. The file is not encrypted and holds what you typed
        in lab terminals, so keep it private.
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn-secondary text-sm" disabled={busy} onClick={exportBackup}>Export backup</button>
        <button type="button" className="btn-secondary text-sm" disabled={busy} onClick={() => input.current.click()}>Restore from backup</button>
        <input ref={input} type="file" accept="application/json,.json" className="hidden" aria-label="Backup file"
          onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) restore(file) }} />
      </div>
      {message && <p role={message.error ? 'alert' : 'status'} className={`text-sm mb-0 ${message.error ? 'text-amber-300' : 'text-emerald-300'}`}>{message.text}</p>}
    </section>
  )
}
