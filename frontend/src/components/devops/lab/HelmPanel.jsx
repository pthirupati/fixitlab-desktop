import { useState } from 'react'
import { History, RotateCcw } from 'lucide-react'
import { Btn, Card, Empty, Mono, Pill } from './ui'

const tone = (status) => ({ deployed: 'green', superseded: 'slate', failed: 'red', uninstalled: 'slate' }[status] || 'amber')

/** Helm releases of the cluster: status, revision history with the reason of each revision, rollback, and the values of the current revision. */
export default function HelmPanel({ view, act, busy }) {
  const releases = view.helm || []
  const [name, setName] = useState(releases[0] ? `${releases[0].namespace}/${releases[0].name}` : '')
  const rel = releases.find((r) => `${r.namespace}/${r.name}` === name) || releases[0]
  if (!rel) return <Card><Empty>No Helm releases in this cluster.</Empty></Card>
  const current = rel.history[0]
  return (
    <div className="space-y-3 max-w-4xl" data-testid="helm-panel">
      {releases.length > 1 && (
        <select aria-label="Helm release" className="rounded border border-[#d0d7de] bg-white px-2 py-1 text-xs" value={`${rel.namespace}/${rel.name}`} onChange={(e) => setName(e.target.value)}>
          {releases.map((r) => <option key={`${r.namespace}/${r.name}`} value={`${r.namespace}/${r.name}`}>{r.namespace}/{r.name}</option>)}
        </select>
      )}
      <Card>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-base font-semibold">{rel.name}</h2>
          <Pill tone={tone(rel.status)} testId="helm-status">{rel.status}</Pill>
          <span className="text-xs text-slate-500">namespace <Mono>{rel.namespace}</Mono> · revision {current.revision} · chart <Mono>{current.chart}</Mono></span>
          <span className="ml-auto"><Btn testId="helm-rollback" disabled={busy || rel.history.length < 2} title="helm rollback (to the previous revision)"
            onClick={() => act('helm_rollback', { namespace: rel.namespace, name: rel.name }, 'Rolled back')}><RotateCcw size={12} /> Roll back to the previous revision</Btn></span>
        </div>
      </Card>
      <Card title={<span className="inline-flex items-center gap-1.5"><History size={14} /> History</span>}>
        <table className="w-full text-xs" data-testid="helm-history">
          <thead><tr className="text-left text-slate-500"><th className="py-1">Revision</th><th>Status</th><th>Chart</th><th>Description</th><th /></tr></thead>
          <tbody>
            {rel.history.map((h) => (
              <tr key={h.revision} className="border-t align-top" style={{ borderColor: '#eaeef2' }}>
                <td className="py-1">{h.revision}</td><td><Pill tone={tone(h.status)}>{h.status}</Pill></td><td><Mono>{h.chart}</Mono></td><td className="text-slate-700">{h.description}</td>
                <td className="text-right"><Btn testId={`helm-rollback-${h.revision}`} disabled={busy || h.revision === current.revision} onClick={() => act('helm_rollback', { namespace: rel.namespace, name: rel.name, revision: h.revision }, 'Rolled back')}>Roll back here</Btn></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card title="Values of the current revision">
        <pre className="rounded bg-slate-50 p-2 text-[11px] font-mono overflow-auto max-h-64" data-testid="helm-values">{JSON.stringify(rel.values, null, 2)}</pre>
      </Card>
    </div>
  )
}
