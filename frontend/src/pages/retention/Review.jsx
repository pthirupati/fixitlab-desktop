import { useCallback } from 'react'
import { Link, useParams } from 'react-router-dom'
import { PageHeader } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { retentionApi } from '../../api/retention'
import { RetentionNav, useLoaded } from './shared'

const KINDS = { change: 'changed', look: 'looked', change_control: 'change record', other: '' }

function Card({ title, children, testid }) {
  return (
    <section className="glass-card p-4 text-sm space-y-2" data-testid={testid}>
      <h2 className="font-semibold text-surface-100">{title}</h2>
      {children}
    </section>
  )
}

const Code = ({ children }) => <code className="font-mono text-xs text-surface-200 whitespace-pre-wrap break-all">{children}</code>

function List({ items, empty }) {
  if (!items.length) return <p className="text-surface-400">{empty}</p>
  return <ul className="space-y-1">{items.map((item, i) => <li key={i}>{item}</li>)}</ul>
}

function Body({ data }) {
  const { reference } = data
  const recorded = data.yours_total > 0
  return (
    <>
      <p className="text-xs text-surface-400">
        {data.hints_used} hint{data.hints_used === 1 ? '' : 's'} used
        {data.checks_recorded && `, ${data.failed_checks.length} failed check${data.failed_checks.length === 1 ? '' : 's'} before passing`}
        {data.seconds != null && `, ${Math.floor(data.seconds / 60)}m ${data.seconds % 60}s in the lab`}
        {recorded && `, ${data.looks} command${data.looks === 1 ? '' : 's'} that only looked and ${data.changes} that changed something`}
        .
      </p>
      <div className="grid gap-3 lg:grid-cols-2">
        <Card title="The reference path" testid="review-reference">
          {reference.commands.length > 0 ? (
            <pre className="font-mono text-xs bg-surface-950 rounded p-3 overflow-x-auto whitespace-pre-wrap">{reference.commands.join('\n')}</pre>
          ) : <p className="text-surface-400">This lab has no command-line reference. The written solution is below.</p>}
          {reference.note && <p className="text-xs text-surface-400">{reference.note}</p>}
          {reference.explanation && (
            <details>
              <summary className="cursor-pointer text-xs text-surface-400">Written solution</summary>
              <pre className="mt-2 text-xs text-surface-300 whitespace-pre-wrap">{reference.explanation}</pre>
            </details>
          )}
        </Card>
        <Card title="What you did" testid="review-yours">
          {!recorded ? <p className="text-surface-400">No commands or console actions are on record for this run.</p> : (
            <ol className="space-y-1 max-h-96 overflow-y-auto">
              {data.yours.map((entry, i) => (
                <li key={i} className="flex gap-2 justify-between">
                  <Code>{entry.text}</Code>
                  <span className="text-xs text-surface-500 shrink-0">{KINDS[entry.kind]}</span>
                </li>
              ))}
            </ol>
          )}
          {data.yours_total > data.yours.length && <p className="text-xs text-surface-400">{data.yours_total - data.yours.length} more not shown.</p>}
        </Card>
      </div>
      {recorded && (
        <>
          <Card title="Changes the reference does not make" testid="review-extra">
            <p className="text-xs text-surface-400">Some may be a valid other way. Ask of each whether you needed it. Looking around is not counted.</p>
            <List empty={reference.commands.length ? 'None.' : 'Not compared: there is no command-line reference.'}
              items={data.extra_changes.map((c, i) => <Code key={i}>{c}</Code>)} />
            {data.repeats.length > 0 && (
              <p className="text-xs text-surface-400">
                Repeated: {data.repeats.map((r) => `${r.command} (${r.times} times)`).join(', ')}
              </p>
            )}
          </Card>
          <Card title="What you put at risk" testid="review-risk">
            <List empty="Nothing in the recorded commands matched the risky patterns checked for."
              items={data.risky.map((r, i) => (
                <span key={i}><Code>{r.command}</Code> : {r.why} <span className="text-surface-400">{r.put_back ? 'You put it back later.' : 'No later command put it back.'}</span></span>
              ))} />
          </Card>
          {data.unused_reference.length > 0 && (
            <Card title="Reference steps you did not use">
              <List empty="None." items={data.unused_reference.map((c, i) => <Code key={i}>{c}</Code>)} />
            </Card>
          )}
        </>
      )}
      {(data.company_incidents.length > 0 || data.refused_without_change.length > 0) && (
        <Card title="Also on record">
          {data.refused_without_change.length > 0 && <p>Refused for lack of an approved change: {data.refused_without_change.join(', ')}.</p>}
          {data.company_incidents.length > 0 && (
            <>
              <p className="text-xs text-surface-400">Company incidents opened while this lab was open. They may not be caused by this lab.</p>
              <List items={data.company_incidents.map((t) => `${t.number} ${t.title}`)} />
            </>
          )}
        </Card>
      )}
    </>
  )
}

export default function Review() {
  usePageTitle('After-pass review', 'Your commands beside the reference solution')
  const { sessionId } = useParams()
  const load = useCallback(() => retentionApi.review(sessionId), [sessionId])
  const [data, , body] = useLoaded(load, 'The review')
  return (
    <div className="space-y-4 animate-fade-in">
      <PageHeader eyebrow="After the pass" title={data ? data.scenario.title : 'Review'}
        subtitle="The reference solution beside what was recorded from your run." />
      <RetentionNav here="/review" />
      {body}
      {data && <Body data={data} />}
      {data && <Link to={`/session-replay/${sessionId}`} className="text-xs text-accent-cyan">Replay the session</Link>}
    </div>
  )
}
