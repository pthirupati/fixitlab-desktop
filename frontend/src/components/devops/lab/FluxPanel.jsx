import { useState } from 'react'
import { Pause, Play, RefreshCw } from 'lucide-react'
import { Btn, Card, Empty, Mono, Pill } from './ui'

const KINDS = [
  ['GitRepository', 'Sources (GitRepository)'],
  ['Kustomization', 'Kustomizations'],
  ['HelmRepository', 'Helm repositories'],
  ['HelmRelease', 'Helm releases'],
  ['ImageRepository', 'Image repositories'],
  ['ImagePolicy', 'Image policies'],
  ['ImageUpdateAutomation', 'Image update automations'],
]

function Row({ r, act, busy }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <tr className="border-t align-top" style={{ borderColor: '#eaeef2' }} data-testid={`flux-${r.kind}-${r.name}`}>
        <td className="py-1.5"><button type="button" className="font-semibold text-sky-800 hover:underline" onClick={() => setOpen(!open)} aria-expanded={open}>{r.name}</button>
          {r.suspended && <> <Pill tone="amber">suspended</Pill></>}</td>
        <td><Pill tone={r.suspended ? 'amber' : r.ready ? 'green' : r.ready === false ? 'red' : 'slate'}>{r.suspended ? 'Suspended' : r.ready ? 'Ready' : r.ready === false ? 'Not ready' : 'Unknown'}</Pill></td>
        <td className="text-slate-700 break-words">{r.message}{r.latest && <div><Mono>{r.latest}</Mono></div>}{r.depends.length > 0 && <div className="text-slate-500">depends on {r.depends.join(', ')}</div>}</td>
        <td className="text-right whitespace-nowrap">
          <Btn testId={`reconcile-${r.kind}-${r.name}`} disabled={busy} onClick={() => act('flux_reconcile', { kind: r.kind, name: r.name }, null)}><RefreshCw size={12} /> Reconcile</Btn>{' '}
          {r.suspended
            ? <Btn testId={`resume-${r.kind}-${r.name}`} disabled={busy} onClick={() => act('flux_resume', { kind: r.kind, name: r.name }, 'Resumed')}><Play size={12} /> Resume</Btn>
            : <Btn testId={`suspend-${r.kind}-${r.name}`} disabled={busy} onClick={() => act('flux_suspend', { kind: r.kind, name: r.name }, 'Suspended')}><Pause size={12} /> Suspend</Btn>}
        </td>
      </tr>
      {open && <tr><td colSpan={4}><pre className="rounded bg-slate-50 p-2 text-[11px] font-mono overflow-auto" data-testid="flux-yaml">{r.yaml}</pre></td></tr>}
    </>
  )
}

/** Flux: sources, kustomizations and image automation with their live status. */
export default function FluxPanel({ view, act, busy }) {
  const flux = view.flux || {}
  return (
    <div className="space-y-3 max-w-5xl" data-testid="flux-panel">
      <p className="text-xs text-slate-600">Flux applies <Mono>clusters/prod</Mono> from the flux-system repository; every other object here is created from Git, so a change made only on the cluster is reverted by the root Kustomization.</p>
      {KINDS.map(([kind, title]) => (
        <Card key={kind} title={title}>
          {(flux[kind] || []).length === 0 ? <Empty>None.</Empty> : (
            <table className="w-full text-xs">
              <thead><tr className="text-left text-slate-500"><th className="py-1">Name</th><th>Status</th><th>Message</th><th /></tr></thead>
              <tbody>{flux[kind].map((r) => <Row key={r.name} r={r} act={act} busy={busy} />)}</tbody>
            </table>
          )}
        </Card>
      ))}
    </div>
  )
}
