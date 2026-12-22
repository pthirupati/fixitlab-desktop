import { Fragment, useEffect, useState } from 'react'
import { FileDiff, FolderTree, Layers, RefreshCw, RotateCcw, RotateCw, Save, ShieldAlert } from 'lucide-react'
import { Btn, Card, Empty, Mono, Pill, areaCls, toneFor } from './ui'

function Resources({ app, act }) {
  const [openDiff, setOpenDiff] = useState(null)
  return (
    <table className="w-full text-xs" data-testid="argo-resources">
      <thead><tr className="text-left text-slate-500"><th className="py-1">Resource</th><th>Namespace</th><th>Sync</th><th>Health</th><th /></tr></thead>
      <tbody>
        {app.resources.map((r) => (
          <Fragment key={r.key}>
            <tr className="border-t align-top" style={{ borderColor: '#eaeef2' }}>
              <td className="py-1"><span className="text-slate-400">{r.kind}</span> <strong>{r.name}</strong>{r.message && <div className="text-slate-500">{r.message}</div>}</td>
              <td>{r.namespace}</td>
              <td><Pill tone={toneFor(r.sync)}>{r.prune ? 'requires pruning' : r.sync}</Pill></td>
              <td><Pill tone={toneFor(r.health)}>{r.health || '-'}</Pill></td>
              <td className="text-right">{r.diff && (
                <Btn testId={`diff-${r.kind}-${r.name}`} onClick={() => { setOpenDiff(openDiff === r.key ? null : r.key); act('argo_diff', { name: app.name }, null) }}><FileDiff size={12} /> Diff</Btn>
              )}</td>
            </tr>
            {openDiff === r.key && r.diff && (
              <tr><td colSpan={5}>
                <pre className="rounded bg-[#0d1117] text-[11px] p-2 overflow-auto font-mono" data-testid="argo-diff">
                  {r.diff.split('\n').map((l, i) => <div key={i} className={l.startsWith('+') ? 'text-emerald-300' : l.startsWith('-') ? 'text-red-300' : 'text-slate-300'}>{l}</div>)}
                </pre>
              </td></tr>
            )}
          </Fragment>
        ))}
      </tbody>
    </table>
  )
}

function Projects({ view, act, busy }) {
  const projects = view.argo?.projects || []
  const [name, setName] = useState(projects[0]?.name)
  const [yaml, setYaml] = useState(null)
  const proj = projects.find((p) => p.name === name) || projects[0]
  useEffect(() => { setYaml(null) }, [proj?.name, proj?.yaml])
  if (!proj) return <Card><Empty>No projects.</Empty></Card>
  const spec = proj.spec || {}
  return (
    <div className="space-y-3" data-testid="argo-projects">
      <div className="flex gap-2" role="tablist">
        {projects.map((p) => (
          <button key={p.name} type="button" role="tab" aria-selected={p.name === proj.name} data-testid={`project-${p.name}`} onClick={() => setName(p.name)}
            className={`rounded-md border px-3 py-1 text-xs ${p.name === proj.name ? 'border-sky-400 bg-sky-50 font-semibold' : 'border-[#d0d7de] bg-white'}`}>{p.name} <span className="text-slate-500">({p.apps.length} app{p.apps.length === 1 ? '' : 's'})</span></button>
        ))}
      </div>
      <Card title={`Project ${proj.name}`}>
        {proj.builtin ? <p className="text-xs text-slate-600">The default project allows every repository, destination and resource kind.</p> : (
          <dl className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs text-slate-700">
            <div><dt className="text-slate-500">Source repositories</dt><dd>{(spec.sourceRepos || []).map((r) => <div key={r}><Mono>{r}</Mono></div>)}</dd></div>
            <div><dt className="text-slate-500">Destinations</dt><dd>{(spec.destinations || []).map((d, i) => <div key={i}><Mono>{d.server || d.name} / {d.namespace}</Mono></div>)}</dd></div>
            <div><dt className="text-slate-500">Cluster resource whitelist</dt><dd>{(spec.clusterResourceWhitelist || []).length ? spec.clusterResourceWhitelist.map((w, i) => <Mono key={i} className="mr-1">{w.group || 'core'}:{w.kind}</Mono>) : <span className="text-slate-500">none: no cluster-scoped resources</span>}</dd></div>
            <div><dt className="text-slate-500">Sync windows</dt><dd>{(spec.syncWindows || []).length ? spec.syncWindows.map((w, i) => <div key={i} data-testid="sync-window"><Pill tone={w.kind === 'deny' ? 'red' : 'green'}>{w.kind}</Pill> <Mono>{w.schedule}</Mono> for {w.duration}{w.manualSync ? ', manual sync allowed' : ', manual sync blocked'}</div>) : <span className="text-slate-500">none</span>}</dd></div>
          </dl>
        )}
        <p className="mt-2 text-xs text-slate-500">Applications: {proj.apps.join(', ') || 'none'}</p>
      </Card>
      {!proj.builtin && (
        <Card title="Project manifest" right={<Btn tone="primary" testId="project-save" disabled={busy || yaml === null || yaml === proj.yaml}
          onClick={() => act('argo_edit_object', { kind: 'AppProject', name: proj.name, yaml }, 'Project updated')}><Save size={12} /> Save project</Btn>}>
          <textarea aria-label="Project manifest" data-testid="project-yaml" rows={14} spellCheck={false} className={`${areaCls} h-64`} value={yaml ?? proj.yaml} onChange={(e) => setYaml(e.target.value)} />
        </Card>
      )}
    </div>
  )
}

function AppSets({ view, act, busy }) {
  const sets = view.argo?.appsets || []
  const [yaml, setYaml] = useState({})
  if (!sets.length) return <Card><Empty>No ApplicationSets.</Empty></Card>
  return (
    <div className="space-y-3" data-testid="argo-appsets">
      {sets.map((a) => (
        <Card key={a.name} title={`ApplicationSet ${a.name}`} right={<Btn tone="primary" testId={`appset-save-${a.name}`} disabled={busy || yaml[a.name] === undefined || yaml[a.name] === a.yaml}
          onClick={() => act('argo_edit_object', { kind: 'ApplicationSet', name: a.name, yaml: yaml[a.name] }, 'ApplicationSet updated')}><Save size={12} /> Save</Btn>}>
          <p className={`rounded border px-2 py-1 text-xs mb-2 ${a.status?.ready === false ? 'border-red-200 bg-red-50 text-red-800' : 'border-emerald-200 bg-emerald-50 text-emerald-900'}`} data-testid={`appset-status-${a.name}`}>
            {a.status?.message || 'not evaluated yet'}</p>
          <p className="text-xs text-slate-600 mb-2">Generated applications: {a.apps.length ? a.apps.map((n) => <Mono key={n} className="mr-2">{n}</Mono>) : 'none'}</p>
          <textarea aria-label={`ApplicationSet ${a.name} manifest`} rows={12} spellCheck={false} className={`${areaCls} h-56`} value={yaml[a.name] ?? a.yaml} onChange={(e) => setYaml({ ...yaml, [a.name]: e.target.value })} />
          <p className="mt-1 text-[11px] text-slate-500">If a parent application applies this object from Git, edit it in Git: a live edit is put back.</p>
        </Card>
      ))}
    </div>
  )
}

/** Argo CD: applications, their sync and health, diffs, manual sync, rollback, spec editing, history; projects and ApplicationSets. */
export default function ArgoPanel({ view, act, busy }) {
  const [section, setSection] = useState('apps')
  const hasProjects = (view.argo?.projects || []).length > 1
  const hasSets = (view.argo?.appsets || []).length > 0
  return (
    <div className="space-y-3 max-w-5xl">
      {(hasProjects || hasSets) && (
        <div className="flex gap-1 text-xs" role="tablist" aria-label="Argo CD sections">
          {[['apps', 'Applications', Layers], ['projects', 'Projects', FolderTree], ...(hasSets ? [['appsets', 'ApplicationSets', Layers]] : [])].map(([id, label, Icon]) => (
            <button key={id} type="button" role="tab" aria-selected={section === id} data-testid={`argo-section-${id}`} onClick={() => setSection(id)}
              className={`inline-flex items-center gap-1 rounded-md border px-3 py-1 ${section === id ? 'border-sky-400 bg-sky-50 font-semibold' : 'border-[#d0d7de] bg-white'}`}><Icon size={12} /> {label}</button>
          ))}
        </div>
      )}
      {view.argo?.rbac && <p className="text-[11px] text-slate-500" data-testid="argo-rbac-banner"><ShieldAlert size={11} className="inline" /> RBAC is enforced for <Mono>{view.argo.rbac_user?.sub}</Mono> ({(view.argo.rbac_user?.groups || []).join(', ') || 'no groups'}); permissions come from the argocd-rbac-cm ConfigMap.</p>}
      {section === 'projects' ? <Projects view={view} act={act} busy={busy} /> : section === 'appsets' ? <AppSets view={view} act={act} busy={busy} /> : <Applications view={view} act={act} busy={busy} />}
    </div>
  )
}

function Applications({ view, act, busy }) {
  const apps = view.argo?.apps || []
  const [name, setName] = useState(apps[0]?.name)
  const [prune, setPrune] = useState(false)
  const [yaml, setYaml] = useState(null)
  const app = apps.find((a) => a.name === name) || apps[0]
  useEffect(() => { setYaml(null) }, [app?.name, app?.yaml])
  if (!app) return <Card><Empty>No applications.</Empty></Card>
  const cond = app.conditions?.[0]
  return (
    <div className="space-y-3" data-testid="argo-panel">
      {apps.length > 1 && (
        <div className="flex gap-2" role="tablist">
          {apps.map((a) => (
            <button key={a.name} type="button" role="tab" aria-selected={a.name === app.name} data-testid={`app-${a.name}`} onClick={() => setName(a.name)}
              className={`rounded-md border px-3 py-1 text-xs ${a.name === app.name ? 'border-sky-400 bg-sky-50 font-semibold' : 'border-[#d0d7de] bg-white'}`}>
              {a.name} <Pill tone={toneFor(a.sync)}>{a.sync}</Pill> <Pill tone={toneFor(a.health)}>{a.health}</Pill>
            </button>
          ))}
        </div>
      )}
      <Card>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-base font-semibold">{app.name}</h2>
          <Pill tone={toneFor(app.sync)} testId="app-sync">{app.sync}</Pill><Pill tone={toneFor(app.health)} testId="app-health">{app.health}</Pill>
          <span className="text-xs text-slate-500">revision <Mono>{app.revision || '-'}</Mono> · project {app.project}{app.owner ? ` · created by ${app.owner.startsWith('appset:') ? `ApplicationSet ${app.owner.slice(7)}` : 'a parent application'}` : ''}</span>
          <span className="ml-auto flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1 text-xs"><input type="checkbox" checked={prune} onChange={(e) => setPrune(e.target.checked)} /> Prune</label>
            <Btn testId="argo-refresh" disabled={busy} onClick={() => act('argo_refresh', { name: app.name }, 'Refreshed')}><RefreshCw size={12} /> Refresh</Btn>
            <Btn tone="primary" testId="argo-sync" disabled={busy} onClick={() => act('argo_sync', { name: app.name, prune }, null)}><RotateCw size={12} /> Sync</Btn>
          </span>
        </div>
        <dl className="mt-2 grid grid-cols-1 md:grid-cols-3 gap-2 text-xs text-slate-700">
          <div><dt className="text-slate-500">Source</dt><dd><Mono>{app.spec.source.path}</Mono> @ <Mono>{app.spec.source.targetRevision}</Mono></dd></div>
          <div><dt className="text-slate-500">Destination</dt><dd>namespace <Mono>{app.spec.destination.namespace}</Mono></dd></div>
          <div><dt className="text-slate-500">Sync policy</dt><dd>{app.auto ? `automated${app.auto.prune ? ', prune' : ''}${app.auto.selfHeal ? ', self-heal' : ''}` : 'manual'}{app.options.length ? ` (${app.options.join(', ')})` : ''}</dd></div>
        </dl>
        {cond && <p className="mt-2 rounded border border-red-200 bg-red-50 px-2 py-1 text-xs text-red-800" role="alert" data-testid="argo-condition"><strong>{cond.type}:</strong> {cond.message}</p>}
        {app.blocked && <p className="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-xs text-amber-900" data-testid="argo-blocked"><strong>Automated sync is blocked:</strong> {app.blocked}</p>}
        {(app.ignore || []).length > 0 && <p className="mt-2 text-xs text-slate-600" data-testid="argo-ignore">Ignoring differences: {app.ignore.map((r, i) => <Mono key={i} className="mr-2">{r.kind || 'any kind'} {(r.jsonPointers || []).join(', ')}</Mono>)}</p>}
        {app.op && (
          <p className={`mt-2 rounded border px-2 py-1 text-xs ${app.op.phase === 'Succeeded' ? 'border-emerald-200 bg-emerald-50 text-emerald-900' : 'border-red-200 bg-red-50 text-red-800'}`} data-testid="argo-op">
            <strong>Last sync ({app.op.trigger}) {app.op.phase}</strong> at {app.op.at}: {app.op.message}
            {(app.op.hooks || []).map((h) => <span key={h.name} className="block text-[11px]">hook {h.phase}/{h.name}: {h.result}{h.message ? ` (${h.message})` : ''}</span>)}
          </p>
        )}
      </Card>
      <Card title="Resources"><Resources app={app} act={act} /></Card>
      <Card title="Application manifest" right={<Btn tone="primary" testId="argo-save-app" disabled={busy || yaml === null || yaml === app.yaml} onClick={() => act('argo_edit_app', { name: app.name, yaml }, 'Application updated')}><Save size={12} /> Save application</Btn>}>
        <textarea aria-label="Application manifest" data-testid="argo-yaml" rows={14} spellCheck={false} className={`${areaCls} h-64`} value={yaml ?? app.yaml} onChange={(e) => setYaml(e.target.value)} />
      </Card>
      <Card title="History">
        {app.history.length === 0 ? <Empty>No sync operations yet.</Empty> : (
          <table className="w-full text-xs" data-testid="argo-history">
            <thead><tr className="text-left text-slate-500"><th className="py-1">#</th><th>When</th><th>Trigger</th><th>Revision</th><th>Result</th><th>Changed</th><th /></tr></thead>
            <tbody>
              {app.history.map((h) => (
                <Fragment key={h.id}>
                  <tr className="border-t align-top" style={{ borderColor: '#eaeef2' }}>
                    <td className="py-1">{h.id}</td><td>{h.at}</td><td>{h.trigger}</td><td><Mono>{(h.revision || '').slice(0, 7)}</Mono></td>
                    <td><Pill tone={toneFor(h.phase)}>{h.phase}</Pill></td><td>{(h.changes || []).join(', ') || '-'}{h.message && h.phase !== 'Succeeded' ? <div className="text-slate-500">{h.message}</div> : null}</td>
                    <td className="text-right">{h.phase === 'Succeeded' && <Btn testId={`rollback-${h.id}`} disabled={busy} title="Deploy the manifests of this revision (refused while automated sync is on)"
                      onClick={() => act('argo_rollback', { name: app.name, id: h.id }, null)}><RotateCcw size={12} /> Rollback</Btn>}</td>
                  </tr>
                  {h.diff && <tr><td /><td colSpan={6}><pre className="rounded bg-slate-50 p-1.5 text-[11px] font-mono overflow-auto">{h.diff}</pre></td></tr>}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  )
}
