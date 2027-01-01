import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { jiraApi } from '../api/jira'
import { PageHeader } from '../components/design'
import LoadFailed from '../components/LoadFailed'
import { usePageTitle } from '../hooks/usePageTitle'

const TEAMS = [
  ['', 'Everyone on the ticket'], ['storage', 'Storage Team'], ['network', 'Network Team'], ['backup', 'Backup Team'],
  ['database', 'Database Team'], ['application', 'Application Team'], ['security', 'Security Team'],
]

/**
 * A Teams-style channel for each open ticket (simulated: nothing is sent to Microsoft Teams). Messages are the
 * ticket's comments, so the same operations teams answer and the same changes happen in the lab as on the ticket.
 */
export default function TeamChat() {
  usePageTitle('Team chat')
  const [channels, setChannels] = useState(null)
  const [failed, setFailed] = useState(false)
  const [key, setKey] = useState('')
  const [issue, setIssue] = useState(null)
  const [team, setTeam] = useState('')
  const [text, setText] = useState('')
  const [notice, setNotice] = useState('')
  const [sending, setSending] = useState(false)
  const timer = useRef(0)
  const shown = useRef('')

  const loadChannels = useCallback(() => {
    setFailed(false)
    jiraApi.getBoard()
      .then((res) => {
        const columns = res.data?.columns || {}
        const open = ['In Progress', 'To Do', 'On Hold'].flatMap((name) => columns[name] || [])
        setChannels(open)
        setKey((k) => k || open[0]?.key || '')
      })
      .catch(() => setFailed(true))
  }, [])
  useEffect(() => { loadChannels() }, [loadChannels])

  const loadIssue = useCallback((which) => jiraApi.getIssue(which)
    .then((res) => { if (shown.current === which) setIssue(res.data) })
    .catch(() => { if (shown.current === which) setNotice('Could not load the messages.') }), [])

  useEffect(() => {
    shown.current = key
    setIssue(null)
    setNotice('')
    if (key) loadIssue(key)
    return () => clearTimeout(timer.current)
  }, [key, loadIssue])

  const send = async (e) => {
    e.preventDefault()
    const message = text.trim()
    if (!message || sending) return
    setSending(true)
    setNotice('')
    try {
      const res = await jiraApi.addComment(key, team ? `@${team} team ${message}` : message)
      if (shown.current !== key) return
      setIssue(res.data)
      setText('')
      const reply = res.data?.team_reply
      if (reply?.scheduled) {
        setNotice(`${reply.pending_author} is working on it.`)
        clearTimeout(timer.current)
        // One look when the reply is due, instead of polling.
        timer.current = setTimeout(() => { setNotice(''); loadIssue(key) }, (reply.delay_seconds + 2) * 1000)
      }
    } catch (err) {
      setNotice(err.response?.data?.error || 'Could not send the message.')
    } finally {
      setSending(false)
    }
  }

  if (failed) return <LoadFailed what="Team chat" onRetry={loadChannels} />
  const messages = issue ? [...issue.comments].reverse() : []

  return (
    <div className="max-w-5xl mx-auto space-y-4">
      <PageHeader title="Team chat" subtitle="Ask the operations teams for help on a ticket. Simulated: the teams are bots and nothing leaves this computer." />
      {channels === null ? <p className="text-surface-400">Loading…</p> : channels.length === 0 ? (
        <p className="text-surface-400">There are no open tickets. Start a lab and its ticket appears here as a channel.</p>
      ) : (
        <div className="grid md:grid-cols-[16rem,1fr] gap-4">
          <nav aria-label="Channels">
            <ul className="list-none p-0 m-0 space-y-1">
              {channels.map((c) => (
                <li key={c.key}>
                  <button type="button" aria-current={c.key === key ? 'true' : undefined} onClick={() => setKey(c.key)}
                    className={`w-full text-left rounded-lg px-3 py-2 text-sm ${c.key === key ? 'bg-indigo-500/20 text-white' : 'text-surface-300 hover:bg-white/5'}`}>
                    # {c.key}
                    <span className="block text-xs text-surface-500 truncate">{c.summary}</span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          <section aria-label="Messages" className="glass-card rounded-2xl p-4 space-y-3 min-w-0">
            {issue && <Link to={`/jira/${issue.issue_key}`} className="text-xs text-accent-cyan hover:underline">Open ticket {issue.issue_key}</Link>}
            {/* Focusable so the history can be scrolled with the keyboard. */}
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
            <ol className="list-none p-0 m-0 space-y-3 max-h-[50vh] overflow-auto" tabIndex={0} aria-live="polite">
              {messages.map((m) => (
                <li key={`${m.created_at}-${m.author}`}>
                  <p className="text-xs text-surface-500 m-0">{m.author} · {new Date(m.created_at).toLocaleString()}</p>
                  <p className="text-sm text-surface-200 m-0 whitespace-pre-wrap break-words">{m.text}</p>
                </li>
              ))}
              {issue && messages.length === 0 && <li className="text-sm text-surface-500">No messages yet.</li>}
            </ol>
            <p role="status" className="text-xs text-surface-400 m-0">{notice}</p>
            <form onSubmit={send} className="flex flex-wrap gap-2">
              <select aria-label="Team to ask" className="input-field !w-auto !py-2 text-sm" value={team} onChange={(e) => setTeam(e.target.value)}>
                {TEAMS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
              <input aria-label="Message" className="input-field flex-1 min-w-[200px] !py-2 text-sm" maxLength={4000} value={text}
                onChange={(e) => setText(e.target.value)} />
              <button type="submit" className="btn-primary text-sm" disabled={!text.trim() || sending || !issue}>Send</button>
            </form>
          </section>
        </div>
      )}
    </div>
  )
}
