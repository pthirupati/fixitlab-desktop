import { useState } from 'react'
import { Link } from 'react-router-dom'
import InfoPage, { Card, Email } from './InfoPage'
import { desktopApi, errMsg } from '../api'
import { useConnectivity } from '../ConnectionBadge'
import { useAppVersion } from '../useAppVersion'
import { GENERAL_EMAIL, MAIL_REQUESTS, SUPPORT_EMAIL, formatDiagnostics, requestMailto } from '../support'

const TROUBLESHOOTING = [
  ['A lab will not start', 'Choose the built-in simulator as the lab runtime in Settings & Updates. If you want container labs, check that Docker is running.'],
  ['A page stays on "Loading"', 'Use View, then Reload. If it still does, quit FixItLab and open it again. Your progress is stored on this computer and is kept.'],
  ['The terminal does not respond', 'Click inside the terminal first. If it shows disconnected, stop the lab and start it again.'],
  ['The interview cannot hear me', 'Allow the microphone for FixItLab in your system privacy settings, then join the round again and turn the microphone on.'],
  ['An update did not install', 'Your previous version keeps working. Check your connection and free disk space, then try again from Settings & Updates.'],
  ['Labs or tutorials look incomplete after an update', 'Content is updated in the background after a new version first starts. Wait for the banner to finish.'],
]

export default function Support() {
  const version = useAppVersion()
  const conn = useConnectivity()
  const [report, setReport] = useState('')
  const [note, setNote] = useState('')

  const collect = async () => {
    setNote('')
    try {
      const text = formatDiagnostics(await desktopApi.diagnostics(), conn.online)
      setReport(text)
      return text
    } catch (e) {
      setNote(`Could not collect diagnostic info: ${errMsg(e)}`)
      return null
    }
  }

  const copy = async () => {
    const text = await collect()
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      setNote('Copied. Paste it into your email.')
    } catch {
      setNote('Could not copy automatically. Select the text below and copy it.')
    }
  }

  // The app window asks where to save a downloaded file.
  const save = async () => {
    const text = await collect()
    if (!text) return
    const url = URL.createObjectURL(new Blob([`${text}\n`], { type: 'text/plain' }))
    const link = Object.assign(document.createElement('a'), { href: url, download: 'fixitlab-diagnostics.txt' })
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    setNote('Choose where to save the file, then attach it to your email.')
  }

  return (
    <InfoPage title="Support" subtitle="Help with problems, questions and privacy requests.">
      <Card title="Write to us">
        <p>Email <Email address={SUPPORT_EMAIL} subject={`FixItLab Desktop ${version}: technical issue`.replace('  ', ' ')} />.
          Each button opens your mail app with the questions already filled in. Nothing is sent until you send it.</p>
        <div className="flex flex-wrap gap-2 pt-1">
          {MAIL_REQUESTS.map((r, i) => (
            <a key={r.key} className={`${i === 0 ? 'btn-primary !text-white' : 'btn-secondary !text-surface-100'} text-sm !no-underline`}
              target="_blank" rel="noreferrer" href={requestMailto(r, version)}>{r.label}</a>
          ))}
        </div>
      </Card>
      <Card title="Diagnostic info">
        <p>
          It helps us find the cause: app version, operating system, lab runtime, online state, how long the last start
          took and recent error lines from the local logs, with tokens, passwords, email addresses and your user folder
          name removed. Nothing is sent unless you attach or paste it, so read it first.
        </p>
        <div className="flex flex-wrap gap-2 pt-1">
          <button type="button" className="btn-secondary text-sm" onClick={copy}>Copy diagnostic info</button>
          <button type="button" className="btn-secondary text-sm" onClick={save}>Save to a file</button>
        </div>
        <p role="status" className="text-surface-400">{note}</p>
        {report && (
          <textarea readOnly aria-label="Diagnostic info" value={report} rows={10}
            className="w-full rounded-lg bg-black/30 border border-white/10 p-3 text-xs font-mono text-surface-300" />
        )}
      </Card>
      <Card title="Troubleshooting">
        {TROUBLESHOOTING.map(([problem, fix]) => (
          <details key={problem}>
            <summary className="cursor-pointer text-white">{problem}</summary>
            <p className="pt-1">{fix}</p>
          </details>
        ))}
      </Card>
      <Card title="Other contacts">
        <p>General enquiries, ideas and privacy requests: <Email address={GENERAL_EMAIL} subject="FixItLab Desktop enquiry" /></p>
      </Card>
      <Card title="Before you write">
        <ul>
          <li>Check the <Link to="/faq">FAQ</Link>.</li>
          <li>Install the latest version from <Link to="/desktop">Settings &amp; Updates</Link>.</li>
        </ul>
      </Card>
    </InfoPage>
  )
}
