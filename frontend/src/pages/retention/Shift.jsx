import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { PageHeader } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { retentionApi } from '../../api/retention'
import { RetentionNav, useLoaded } from './shared'
import { takeTicket } from './takeTicket'

const STATUS = {
  waiting: 'Not started', working: 'In progress', paused: 'Paused', verified: 'Fixed, check passed',
  closed_unverified: 'Closed without a check', left: 'Lab stopped, not verified',
}
const said = (error) => toast.error(error?.response?.data?.error || 'That did not work')

function Handover({ title, note, record, testid }) {
  if (!note && !record?.length) return null
  return (
    <section className="glass-card p-4 text-sm space-y-2" data-testid={testid}>
      <h2 className="font-semibold text-surface-100">{title}</h2>
      {note && <p className="text-surface-200 whitespace-pre-wrap">{note}</p>}
      {record?.length > 0 && <ul className="text-xs text-surface-400 space-y-1">{record.map((line, i) => <li key={i}>{line}</li>)}</ul>}
    </section>
  )
}

function Ticket({ item, busy, onOpen, onClose }) {
  const done = item.status === 'verified' || item.status === 'closed_unverified'
  return (
    <li className="glass-card p-3 text-sm space-y-2" data-testid="shift-ticket">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p>
          <span className={`font-mono text-xs mr-2 ${item.priority <= '2' ? 'text-accent-red' : 'text-surface-400'}`}>P{item.priority}</span>
          <Link to={`/scenarios/${item.slug}`} className="text-surface-100 hover:text-accent-cyan">{item.title}</Link>
          <span className="text-surface-500 text-xs ml-2">{item.technology}{item.kind === 'page' && ' · paged'}{item.kind === 'returned' && ' · returned'}</span>
        </p>
        <span className="text-xs text-surface-400">{STATUS[item.status]}</span>
      </div>
      {item.reason && <p className="text-xs text-accent-amber">{item.reason}</p>}
      <div className="flex gap-2">
        {!done && (
          <button type="button" className="btn-primary text-xs" disabled={busy} onClick={() => onOpen(item)}>
            {item.status === 'waiting' ? 'Start work' : 'Go to the lab'}
          </button>
        )}
        {['working', 'paused', 'left'].includes(item.status) && (
          <button type="button" className="btn-secondary text-xs" disabled={busy} onClick={() => onClose(item)}>
            Close without checking
          </button>
        )}
        {item.status === 'verified' && <Link to={`/review/${item.session_id}`} className="text-xs text-accent-cyan">Review</Link>}
      </div>
    </li>
  )
}

export default function Shift() {
  usePageTitle('Shift mode', 'A queue of tickets, a pager and a handover')
  const navigate = useNavigate()
  const [data, reload, body] = useLoaded(retentionApi.shift, 'Your shift')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  const run = async (work) => {
    setBusy(true)
    try { await work(); await reload() } catch (error) { said(error) } finally { setBusy(false) }
  }
  const open = (item) => run(async () => {
    await takeTicket(item, navigate)
    if (!item.acked) await retentionApi.shiftAction('acknowledge', { key: item.key })
  })
  const close = (item) => run(() => retentionApi.shiftAction('close_unverified', { key: item.key }))
  const start = () => run(() => retentionApi.shiftAction('start'))
  const end = () => run(async () => {
    await retentionApi.shiftAction('end', { note })
    setNote('')
  })

  return (
    <div className="space-y-4 animate-fade-in">
      <PageHeader eyebrow="Practice like the job" title="Shift mode"
        subtitle="A queue of tickets from scored labs, a page while you work, and a handover at the end. Each ticket is its own modelled environment." />
      <RetentionNav here="/shift" />
      {body}
      {data && !data.active && (
        <>
          <Handover title="Your last handover" testid="last-handover" note={data.last?.handover} record={data.last?.record} />
          <div className="glass-card p-4 text-sm space-y-2">
            <p className="text-surface-300">
              Check your fixes before you call them done. A ticket closed without a check, or a fix that does not last
              through a reboot, can be raised again.
            </p>
            <button type="button" className="btn-primary text-sm" disabled={busy} onClick={start}>Start a shift</button>
          </div>
        </>
      )}
      {data?.active && (
        <>
          <Handover title="Handed over to you" testid="handover-in" note={data.shift.handover_in} record={data.shift.record_in} />
          {data.page && (
            <p role="alert" className="glass-card p-3 text-sm border border-accent-red text-accent-red" data-testid="shift-page-inline">
              Pager: P{data.page.priority} {data.page.title}
            </p>
          )}
          <ul className="space-y-2" aria-label="Ticket queue">
            {data.shift.items.map((item) => <Ticket key={item.key} item={item} busy={busy} onOpen={open} onClose={close} />)}
          </ul>
          <section className="glass-card p-4 text-sm space-y-2">
            <label className="block font-semibold text-surface-100" htmlFor="handover-note">Handover note</label>
            <textarea id="handover-note" className="input-field w-full text-sm" rows={4} maxLength={2000} value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="What is open, what you changed, what the next person should watch" />
            <button type="button" className="btn-secondary text-xs" disabled={busy || !note.trim()} onClick={end}>Hand over and end the shift</button>
          </section>
        </>
      )}
    </div>
  )
}
