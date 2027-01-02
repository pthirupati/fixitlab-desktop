import { useState } from 'react'
import { Flag, X } from 'lucide-react'
import { useModalA11y } from './ConfirmModal'
import { desktopApi } from '../desktop/api'
import { SUPPORT_EMAIL, mailtoUrl } from '../desktop/support'

export const ISSUES_URL = 'https://github.com/pthirupati/fixitlab-desktop/issues/new'
const MAX_URL = 7000 // longer addresses are refused by GitHub
const MAX_MAIL = 1800 // mail programs cut or refuse longer addresses

export function reportText({ scenario, session, info }) {
  return [
    `Lab: ${scenario?.title || 'unknown'} (${scenario?.slug || 'unknown'})`,
    `Lab runtime: ${session?.provider || 'unknown'}`,
    `FixItLab version: ${info?.version || 'unknown'}`,
    `Operating system: ${info?.os || 'unknown'}`,
    '',
    'What I did:',
    '',
    'What happened:',
    '',
    'What I expected:',
    '',
  ].join('\n')
}

export function issueUrl(title, body) {
  let text = body
  const url = () => `${ISSUES_URL}?title=${encodeURIComponent(title)}&body=${encodeURIComponent(text)}`
  while (url().length > MAX_URL && text.length > 100) text = `${text.slice(0, Math.floor(text.length * 0.8))}\n(shortened)`
  return url()
}

export function reportMailto(slug, body) {
  const url = (text) => mailtoUrl(SUPPORT_EMAIL, `FixItLab lab problem: ${slug}`, text)
  let text = body
  while (url(text).length > MAX_MAIL && text.length > 100) {
    text = `${text.slice(0, Math.floor(text.length * 0.8))}\n(shortened: attach the saved report file)`
  }
  return url(text)
}

/** Prepares a report about this lab. Nothing is sent: the learner saves, copies, emails or posts it. */
export default function ReportProblem({ scenario, session }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [info, setInfo] = useState(null)
  const [status, setStatus] = useState('')
  const panel = useModalA11y(open, () => setOpen(false))

  const show = () => {
    setStatus('')
    setText(reportText({ scenario, session }))
    setOpen(true)
    Promise.resolve().then(() => desktopApi.diagnostics()).then((d) => {
      setInfo(d)
      // Only fill in the details if the learner has not started writing.
      setText((now) => (now === reportText({ scenario, session }) ? reportText({ scenario, session, info: d }) : now))
    }).catch(() => {})
  }

  const addErrors = () => setText((now) => `${now}\nRecent errors (secrets removed):\n${(info?.recent_errors ?? []).join('\n')}\n`)

  const copy = () => navigator.clipboard.writeText(text)
    .then(() => setStatus('Copied.'))
    .catch(() => setStatus('Could not copy. Select the text and copy it by hand.'))

  const save = () => {
    const url = URL.createObjectURL(new Blob([`${text}\n`], { type: 'text/plain' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `fixitlab-report-${scenario.slug}.txt`
    a.click()
    URL.revokeObjectURL(url)
    setStatus(`Saved as fixitlab-report-${scenario.slug}.txt.`)
  }

  if (!scenario?.slug) return null
  return (
    <>
      <button type="button" onClick={show}
        className="fixed bottom-1 right-1 z-[95] flex items-center gap-1 rounded border border-surface-700 bg-surface-950/90 px-2 py-0.5 text-2xs text-surface-300 hover:text-white">
        <Flag size={10} aria-hidden="true" /> Report a problem with this lab
      </button>
      {open && (
        <div className="fixed inset-0 z-[110] flex items-center justify-center bg-black/60 p-4">
          <div ref={panel} role="dialog" aria-modal="true" aria-labelledby="report-title" data-own-keys
            className="w-full max-w-xl rounded-xl border border-surface-700 bg-surface-900 p-5 text-left">
            <div className="flex items-center justify-between gap-3">
              <h2 id="report-title" className="m-0 text-base font-semibold text-white">Report a problem with this lab</h2>
              <button type="button" aria-label="Close" onClick={() => setOpen(false)} className="p-2 text-surface-400 hover:text-white"><X size={16} /></button>
            </div>
            <p className="text-sm text-surface-400">
              Nothing is sent from the app. Check the text, then save it to a file or email it to {SUPPORT_EMAIL}. A GitHub
              issue is also possible, and is public.
            </p>
            <textarea aria-label="Report text" value={text} onChange={(e) => setText(e.target.value)} rows={12}
              className="input-field w-full font-mono text-xs" />
            <div className="flex flex-wrap gap-2 mt-3">
              <button type="button" className="btn-primary text-sm" onClick={save}>Save to file</button>
              <a className="btn-secondary text-sm" target="_blank" rel="noopener noreferrer" href={reportMailto(scenario.slug, text)}>Email support</a>
              <button type="button" className="btn-secondary text-sm" onClick={copy}>Copy text</button>
              <a className="btn-secondary text-sm" target="_blank" rel="noopener noreferrer"
                href={issueUrl(`Lab problem: ${scenario.slug}`, text)}>Open as GitHub issue</a>
              {info?.recent_errors?.length > 0 && (
                <button type="button" className="btn-secondary text-sm" onClick={addErrors}>Add recent errors</button>
              )}
            </div>
            <p role="status" className="text-sm text-emerald-300 mb-0">{status}</p>
          </div>
        </div>
      )}
    </>
  )
}
