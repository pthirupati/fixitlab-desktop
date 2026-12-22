import { useEffect, useState } from 'react'
import { RotateCcw, RefreshCw, Save, Trash2 } from 'lucide-react'
import { Btn, Card, Empty, Mono, Pill, areaCls, toneFor } from './ui'

function Workload({ o, act, busy }) {
  return (
    <div className="space-y-2" data-testid="workload">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Pill tone={toneFor(o.health)} testId="workload-health">{o.health}</Pill>
        <span>{o.ready}/{o.desired} ready</span><span className="text-slate-500">revision {o.revision}</span>
        {o.kind === 'Deployment' && (
          <span className="ml-auto flex gap-1">
            <Btn testId="rollout-restart" disabled={busy} title="kubectl rollout restart" onClick={() => act('rollout_restart', { namespace: o.namespace, name: o.name }, 'Restarted')}><RefreshCw size={12} /> Restart</Btn>
            <Btn testId="rollout-undo" disabled={busy || !o.can_undo} title="kubectl rollout undo" onClick={() => act('rollout_undo', { namespace: o.namespace, name: o.name }, 'Rolled back')}><RotateCcw size={12} /> Undo rollout</Btn>
          </span>
        )}
      </div>
      {o.reason && o.health !== 'Healthy' && <p className="rounded border border-red-200 bg-red-50 px-2 py-1 text-xs text-red-800" role="alert">{o.reason}</p>}
      {(o.errors || []).map((e) => <p key={e} className="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-900" data-testid="service-error">Serving traffic with errors: {e}</p>)}
      {o.pods.length > 0 && (
        <table className="w-full text-xs" data-testid="pod-table">
          <thead><tr className="text-left text-slate-500"><th className="py-1">Pod</th><th>Status</th><th>Image</th><th>Message</th></tr></thead>
          <tbody>
            {o.pods.map((p) => (
              <tr key={p.name} className="border-t align-top" style={{ borderColor: '#eaeef2' }}>
                <td className="py-1"><Mono>{p.name}</Mono></td><td><Pill tone={toneFor(p.status)}>{p.status}</Pill></td>
                <td><Mono className="break-all">{p.image.split('/').slice(-1)[0]}</Mono></td><td className="text-slate-600">{p.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

function ServiceView({ o }) {
  return (
    <div className="space-y-2 text-xs" data-testid="service-view">
      <p>Selector: {Object.keys(o.selector || {}).length ? Object.entries(o.selector).map(([k, v]) => <Mono key={k} className="mr-1">{k}={v}</Mono>) : <span className="text-slate-500">none</span>}</p>
      <p>Endpoints: {(o.endpoints || []).filter((e) => e.ready).length === 0
        ? <span className="text-red-700" data-testid="no-endpoints">none: no ready pod carries every label of the selector</span>
        : (o.endpoints || []).filter((e) => e.ready).map((e) => <span key={e.name} className="mr-2"><Mono>{e.name}</Mono> ({e.ready} ready)</span>)}</p>
      {(o.published || []).length > 0 && <p className="text-slate-500">Published on the lab ingress as {o.published.join(', ')}</p>}
    </div>
  )
}

/** A kubectl-like view of the cluster: objects, workload health with pods and events, live edits. */
export default function ClusterPanel({ view, act, busy }) {
  const objs = view.cluster.objects.filter((o) => !['GitRepository', 'Kustomization', 'HelmRepository', 'HelmRelease', 'ImageRepository', 'ImagePolicy', 'ImageUpdateAutomation'].includes(o.kind) || o.namespace !== 'flux-system')
  const [key, setKey] = useState(objs.find((o) => o.kind === 'Deployment')?.key || objs[0]?.key)
  const [draft, setDraft] = useState(null)
  const o = objs.find((x) => x.key === key) || objs[0]
  useEffect(() => { setDraft(null) }, [o?.key, o?.yaml])

  if (!o) return <Card><Empty>The cluster has no objects in this lab yet.</Empty></Card>
  const grouped = objs.reduce((acc, x) => { (acc[x.namespace] ||= []).push(x); return acc }, {})
  return (
    <div className="grid grid-cols-1 lg:grid-cols-[280px_minmax(0,1fr)] gap-3 h-full min-h-0" data-testid="cluster-panel">
      <Card title="Objects" className="min-h-0 overflow-auto">
        {Object.entries(grouped).map(([ns, list]) => (
          <div key={ns} className="mb-2">
            <h3 className="text-[11px] uppercase tracking-wide text-slate-500 mb-1">namespace {ns === '-' ? '(cluster)' : ns}</h3>
            <ul className="space-y-0.5">
              {list.map((x) => (
                <li key={x.key}>
                  <button type="button" data-testid={`obj-${x.key}`} onClick={() => setKey(x.key)}
                    className={`w-full text-left rounded px-2 py-1 text-xs flex items-center gap-1.5 ${x.key === o.key ? 'bg-sky-50 font-semibold text-sky-900' : 'hover:bg-slate-50'}`}>
                    <span className="text-slate-400">{x.kind}</span><span className="truncate">{x.name}</span>
                    {x.health && <span className="ml-auto"><Pill tone={toneFor(x.health)}>{x.health}</Pill></span>}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </Card>
      <div className="min-w-0 min-h-0 overflow-auto space-y-3">
        <Card title={<span><Mono>{o.kind}/{o.name}</Mono> <span className="text-slate-500 font-normal">in {o.namespace === '-' ? 'cluster scope' : o.namespace}</span></span>}>
          {(o.kind === 'Deployment' || o.kind === 'Job') && <Workload o={o} act={act} busy={busy} />}
          {o.kind === 'Service' && <ServiceView o={o} />}
          {o.status && (
            <p className={`rounded border px-2 py-1 text-xs ${o.status.ready === false ? 'border-red-200 bg-red-50 text-red-800' : 'border-emerald-200 bg-emerald-50 text-emerald-900'}`} data-testid="object-status">
              Status: {o.status.message || (o.status.ready ? 'ready' : 'not ready')}</p>
          )}
          {!['Deployment', 'Job', 'Service'].includes(o.kind) && !o.status && <p className="text-xs text-slate-600">No runtime status for this kind.</p>}
        </Card>
        <Card title="Live manifest" right={o.editable && (
          <span className="flex gap-1">
            <Btn tone="primary" testId="apply-live" disabled={busy || draft === null || draft === o.yaml} title="kubectl edit"
              onClick={() => act('edit_live', { namespace: o.namespace === '-' ? 'default' : o.namespace, kind: o.kind, name: o.name, yaml: draft }, 'Live object edited')}><Save size={12} /> Apply to cluster</Btn>
            {o.kind !== 'Namespace' && (
              <Btn tone="danger" testId="delete-object" disabled={busy} title="kubectl delete"
                onClick={() => { if (window.confirm(`Delete ${o.kind} ${o.name}? A controller that owns it may recreate it.`)) act('delete_object', { namespace: o.namespace === '-' ? 'default' : o.namespace, kind: o.kind, name: o.name }, 'Object deleted') }}><Trash2 size={12} /> Delete</Btn>
            )}
          </span>
        )}>
          <textarea aria-label="Live manifest" data-testid="live-yaml" rows={14} readOnly={!o.editable} spellCheck={false} className={`${areaCls} h-72`}
            value={draft ?? o.yaml} onChange={(e) => setDraft(e.target.value)} />
          <p className="mt-1 text-[11px] text-slate-500">Editing live objects is allowed, as with kubectl edit. If a GitOps controller owns the object it may put it back.</p>
        </Card>
        {(view.cluster.events || []).length > 0 && (
          <Card title="Events">
            <ul className="text-xs space-y-1" data-testid="cluster-events">
              {view.cluster.events.map((e, i) => <li key={i} className={e.type === 'Warning' ? 'text-amber-800' : 'text-slate-700'}><Mono>{e.at}</Mono> {e.reason} {e.object}: {e.message}</li>)}
            </ul>
          </Card>
        )}
      </div>
    </div>
  )
}
