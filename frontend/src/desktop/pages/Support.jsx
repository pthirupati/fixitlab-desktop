import { useState } from 'react'
import { Link } from 'react-router-dom'
import InfoPage, { Card, Email } from './InfoPage'
import { desktopApi, errMsg } from '../api'
import { useConnectivity } from '../ConnectionBadge'
import { useAppVersion } from '../useAppVersion'
import { GENERAL_EMAIL, PRIVACY_EMAIL, SUPPORT_EMAIL, formatDiagnostics, mailtoUrl } from '../support'

export default function Support() {
  const version = useAppVersion()
  const conn = useConnectivity()
  const [report, setReport] = useState('')
  const [note, setNote] = useState('')

  const copy = async () => {
    setNote('')
    let text
    try {
      text = formatDiagnostics(await desktopApi.diagnostics(), conn.online)
    } catch (e) {
      setNote(`Could not collect diagnostic info: ${errMsg(e)}`)
      return
    }
    setReport(text)
    try {
      await navigator.clipboard.writeText(text)
      setNote('Copied. Paste it into your email.')
    } catch {
      setNote('Could not copy automatically. Select the text below and copy it.')
    }
  }

  const subject = `FixItLab Desktop ${version}: technical issue`.replace('  ', ' ')
  const body = 'What happened:\n\nWhat I expected:\n\nLab or page:\n\nDiagnostic info (paste here):\n'

  return (
    <InfoPage title="Support" subtitle="Help with problems, questions and privacy requests.">
      <Card title="Technical issues">
        <p>Email <Email address={SUPPORT_EMAIL} subject={subject} />.</p>
        <p>
          Diagnostic info helps us find the cause. It contains the app version, operating system, lab runtime, online
          state and recent error lines from the local log, with tokens, passwords, email addresses and your user folder
          name removed. Nothing is sent unless you paste it into a message, so read it first.
        </p>
        <div className="flex flex-wrap gap-2 pt-1">
          <button type="button" className="btn-secondary text-sm" onClick={copy}>Copy diagnostic info</button>
          <a className="btn-primary text-sm !text-white" target="_blank" rel="noreferrer"
            href={mailtoUrl(SUPPORT_EMAIL, subject, body)}>Email support</a>
        </div>
        <p role="status" className="text-surface-400">{note}</p>
        {report && (
          <textarea readOnly aria-label="Diagnostic info" value={report} rows={10}
            className="w-full rounded-lg bg-black/30 border border-white/10 p-3 text-xs font-mono text-surface-300" />
        )}
      </Card>
      <Card title="Other contacts">
        <p>General enquiries: <Email address={GENERAL_EMAIL} subject="FixItLab Desktop enquiry" /></p>
        <p>Privacy: <Email address={PRIVACY_EMAIL} subject="FixItLab Desktop privacy request" /></p>
      </Card>
      <Card title="Before you write">
        <ul>
          <li>Check the <Link to="/faq">FAQ</Link>.</li>
          <li>Install the latest version from <Link to="/desktop">Settings &amp; Updates</Link>.</li>
          <li>If a lab will not start, switch the lab runtime to Built-in simulator in Settings.</li>
        </ul>
      </Card>
    </InfoPage>
  )
}
