import { useEffect, useMemo, useState } from 'react'
import { Ban, ChevronDown, ChevronRight, Package, Play, RotateCw, ShieldCheck, Trash2 } from 'lucide-react'
import { Btn, Card, Empty, Field, Mono, Pill, StatusIcon, inputCls, toneFor } from './ui'

function lineClass(l) {
  if (/##\[error\]|^Error|error:|failed|FAIL /i.test(l)) return 'text-red-300'
  if (/##\[warning\]/i.test(l)) return 'text-amber-300'
  if (l.startsWith('##[group]')) return 'text-sky-300 font-semibold'
  if (l.startsWith('+ ')) return 'text-slate-400'
  return 'text-slate-200'
}

function Step({ step, open, toggle }) {
  return (
    <div className="border-t border-slate-700">
      <button type="button" onClick={toggle} className="w-full flex items-center gap-2 px-3 py-1.5 text-left text-xs text-slate-100 hover:bg-slate-800" aria-expanded={open}>
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        <StatusIcon conclusion={step.conclusion} size={12} />
        <span className="truncate">{step.name}</span>
      </button>
      {open && (
        <pre className="px-4 pb-2 text-[11px] leading-snug whitespace-pre-wrap break-words font-mono" data-testid="step-log">
          {step.lines.length === 0 ? <span className="text-slate-500">No log output.</span>
            : step.lines.map((l, i) => <div key={i} className={lineClass(l)}>{l}</div>)}
        </pre>
      )}
    </div>
  )
}

/** The "Run workflow" control of GitHub: a workflow, a branch and the inputs the workflow declares for a manual run. */
function RunWorkflow({ view, act, busy }) {
  const workflows = view.repo.workflows || {}
  const dispatchable = Object.entries(workflows).filter(([, w]) => w.dispatch)
  const files = Object.keys(workflows).length ? Object.keys(workflows) : Object.keys(view.repo.branches[view.repo.default_branch]?.files || {}).filter((p) => p.startsWith('.github/workflows/'))
  const [path, setPath] = useState(dispatchable[0]?.[0] || files[0] || '')
  const [branch, setBranch] = useState(view.repo.default_branch)
  const [values, setValues] = useState({})
  const wf = workflows[path]
  const inputs = wf?.inputs || {}
  const canRun = !!path && (wf ? wf.dispatch : true)
  const run = () => act('run_workflow', { path, branch, ...(Object.keys(inputs).length ? { inputs: values } : {}) }, 'Workflow started')
  return (
    <Card title={<span className="inline-flex items-center gap-1.5"><Play size={14} /> Run workflow</span>}>
      <div className="space-y-2 text-xs" data-testid="run-workflow-form">
        <Field label="Workflow">
          <select aria-label="Workflow" className={inputCls} value={path} onChange={(e) => { setPath(e.target.value); setValues({}) }}>
            {files.map((w) => <option key={w} value={w}>{workflows[w]?.name || w.replace('.github/workflows/', '')}{workflows[w] && !workflows[w].dispatch ? ' (no manual trigger)' : ''}</option>)}
          </select>
        </Field>
        <Field label="Use workflow from">
          <select aria-label="Branch to run on" className={inputCls} value={branch} onChange={(e) => setBranch(e.target.value)}>
            {Object.keys(view.repo.branches).map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
        </Field>
        {Object.entries(inputs).map(([name, spec]) => (
          <Field key={name} label={<span>{name}{spec.required ? ' *' : ''} <span className="font-normal text-slate-500">{spec.description}</span></span>}>
            {spec.type === 'choice' ? (
              <select aria-label={`Input ${name}`} className={inputCls} value={values[name] ?? spec.default ?? ''} onChange={(e) => setValues({ ...values, [name]: e.target.value })}>
                {(spec.options || []).map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : spec.type === 'boolean' ? (
              <label className="flex items-center gap-2"><input aria-label={`Input ${name}`} type="checkbox" checked={!!(values[name] ?? spec.default)} onChange={(e) => setValues({ ...values, [name]: e.target.checked })} /> {name}</label>
            ) : (
              <input aria-label={`Input ${name}`} data-testid={`dispatch-input-${name}`} className={inputCls} value={values[name] ?? ''} placeholder={spec.default ? `default: ${spec.default}` : ''}
                onChange={(e) => setValues({ ...values, [name]: e.target.value })} />
            )}
          </Field>
        ))}
        {!canRun && <p className="text-amber-700">This workflow has no <Mono>workflow_dispatch</Mono> trigger, so it cannot be run by hand.</p>}
        <Btn tone="primary" testId="run-workflow" disabled={busy || !canRun} onClick={run}><Play size={12} /> Run workflow</Btn>
      </div>
    </Card>
  )
}

function Artifacts({ run }) {
  const arts = run.artifacts || []
  if (!arts.length) return null
  return (
    <Card title={<span className="inline-flex items-center gap-1.5"><Package size={14} /> Artifacts</span>}>
      <ul className="text-xs space-y-1" data-testid="artifacts">
        {arts.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center gap-2">
            <strong>{a.name}</strong><span className="text-slate-500">{a.size} bytes</span>
            <span className="text-slate-600 truncate" title={a.files.join(', ')}>{a.files.slice(0, 4).join(', ')}{a.files.length > 4 ? ` +${a.files.length - 4}` : ''}</span>
            {a.expired && <Pill tone="amber">expired</Pill>}
          </li>
        ))}
      </ul>
    </Card>
  )
}

function JobBlock({ j, open, setOpen }) {
  const matrix = Object.entries(j.matrix || {})
  return (
    <div className="rounded-md overflow-hidden bg-[#0d1117]" data-testid={`job-${j.id}`}>
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 bg-[#161b22] text-slate-100 text-xs">
        <StatusIcon status={j.status} conclusion={j.conclusion} />
        <strong>{j.name}</strong>
        {matrix.length > 0 && <Pill tone="slate">{matrix.map(([k, v]) => `${k}: ${String(v)}`).join(', ')}</Pill>}
        {j.environment && <Pill tone="blue">environment: {j.environment}</Pill>}
        {j.runner && <Pill tone="slate">runner: {j.runner}</Pill>}
        {j.needs.length > 0 && <span className="text-slate-400">needs {j.needs.join(', ')}</span>}
        <span className="ml-auto text-slate-400">{j.conclusion || j.status}</span>
      </div>
      {j.note && <p className="px-3 py-2 text-xs text-amber-200 border-t border-slate-700" data-testid="job-note">{j.note}</p>}
      {j.steps.map((s, i) => <Step key={i} step={s} open={!!open[`${j.id}:${i}`]} toggle={() => setOpen((o) => ({ ...o, [`${j.id}:${i}`]: !o[`${j.id}:${i}`] }))} />)}
      {j.steps.length === 0 && !j.note && <p className="px-3 py-2 text-xs text-slate-500 border-t border-slate-700">{j.status === 'queued' ? 'Waiting for the jobs it needs.' : j.conclusion === 'cancelled' ? 'Cancelled.' : 'Nothing ran.'}</p>}
    </div>
  )
}

/** Workflow runs, job logs (with matrix legs, runners and artifacts), re-run, cancel, deployment review and manual runs with inputs. */
export default function ActionsPanel({ view, act, busy }) {
  const runs = view.runs
  const [selected, setSelected] = useState(runs[0]?.id)
  const [open, setOpen] = useState({})
  const run = runs.find((r) => r.id === selected) || runs[0]
  const grouped = useMemo(() => runs, [runs])

  useEffect(() => { if (runs.length && !runs.some((r) => r.id === selected)) setSelected(runs[0].id) }, [runs, selected])
  // A failed step is the one worth reading first.
  useEffect(() => {
    if (!run) return
    const next = {}
    run.jobs.forEach((j) => j.steps.forEach((s, i) => { if (s.conclusion === 'failure') next[`${j.id}:${i}`] = true }))
    setOpen(next)
  }, [run?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const cancellable = run && ['waiting', 'queued', 'pending', 'in_progress'].includes(run.status)
  return (
    <div className="grid grid-cols-1 lg:grid-cols-[300px_minmax(0,1fr)] gap-3 h-full min-h-0" data-testid="actions-panel">
      <div className="flex flex-col gap-3 min-h-0 overflow-auto">
        <Card title="Workflow runs">
          {runs.length === 0 ? <Empty>No runs yet.</Empty> : (
            <ul className="space-y-1" data-testid="run-list">
              {grouped.map((r) => (
                <li key={r.id}>
                  <button type="button" data-testid={`run-${r.id}`} onClick={() => setSelected(r.id)}
                    className={`w-full text-left rounded px-2 py-1.5 border text-xs ${r.id === run?.id ? 'border-sky-300 bg-sky-50' : 'border-transparent hover:bg-slate-50'}`}>
                    <div className="flex items-center gap-1.5"><StatusIcon status={r.status} conclusion={r.conclusion} />
                      <span className="font-semibold truncate">{r.workflow}</span><span className="text-slate-500">#{r.number}{r.attempt > 1 ? `.${r.attempt}` : ''}</span></div>
                    <div className="text-slate-600 truncate pl-5">{r.message}</div>
                    <div className="text-slate-400 pl-5"><Mono>{r.sha}</Mono> on {r.ref_type === 'tag' ? `tag ${r.branch}` : r.branch} · {r.event}</div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <RunWorkflow view={view} act={act} busy={busy} />
      </div>

      <div className="min-w-0 min-h-0 overflow-auto space-y-3">
        {!run ? <Card><Empty>Select a run.</Empty></Card> : (
          <>
            <Card>
              <div className="flex flex-wrap items-center gap-2">
                <StatusIcon status={run.status} conclusion={run.conclusion} size={18} />
                <h2 className="text-sm font-semibold">{run.workflow} <span className="text-slate-500">#{run.number}</span></h2>
                <Pill tone={toneFor(run.conclusion || run.status)} testId="run-status">{run.conclusion || run.status}</Pill>
                {run.logs_deleted && <Pill tone="amber">logs deleted</Pill>}
                <span className="ml-auto flex gap-1">
                  {cancellable && <Btn tone="danger" testId="cancel-run" disabled={busy} onClick={() => act('cancel_run', { run_id: run.id }, 'Run cancelled')}><Ban size={12} /> Cancel workflow</Btn>}
                  <Btn testId="rerun" disabled={busy} onClick={() => act('rerun', { run_id: run.id }, 'Re-run started')}><RotateCw size={12} /> Re-run all jobs</Btn>
                  <Btn tone="danger" testId="delete-logs" disabled={busy || run.status !== 'completed' || run.logs_deleted}
                    title="Permanently delete the logs of this run" onClick={() => { if (window.confirm(`Delete the logs of run #${run.number}? This cannot be undone.`)) act('delete_run_logs', { run_id: run.id }, 'Logs deleted') }}>
                    <Trash2 size={12} /> Delete logs
                  </Btn>
                </span>
              </div>
              <p className="mt-1 text-xs text-slate-600">{run.message} · <Mono>{run.sha}</Mono> on {run.ref_type === 'tag' ? `tag ${run.branch}` : run.branch} · triggered by {run.event} from {run.actor} at {run.created}</p>
              {run.concurrency && <p className="mt-1 text-xs text-slate-500">Concurrency group <Mono>{run.concurrency}</Mono>{run.status === 'pending' ? ': pending behind a run that is still active.' : ''}{run.cancelled_by ? ` Cancelled by ${run.cancelled_by}.` : ''}</p>}
              {run.inputs && Object.keys(run.inputs).length > 0 && <p className="mt-1 text-xs text-slate-600" data-testid="run-inputs">Inputs: {Object.entries(run.inputs).map(([k, v]) => `${k}=${String(v)}`).join(', ')}</p>}
              {run.invalid && <p className="mt-2 rounded border border-red-200 bg-red-50 px-2 py-1 text-xs text-red-800" role="alert">{run.invalid}</p>}
            </Card>
            {run.jobs.filter((j) => j.waiting_for).map((j) => (
              <Card key={j.id} title={<span className="inline-flex items-center gap-1.5"><ShieldCheck size={14} /> Review pending deployments</span>}>
                <p className="text-xs text-slate-700">Job <strong>{j.name}</strong> is waiting for a required reviewer to approve the deployment to <strong>{j.waiting_for}</strong>.</p>
                <div className="mt-2"><Btn tone="primary" testId="approve-deployment" disabled={busy} onClick={() => act('approve_deployment', { run_id: run.id, environment: j.waiting_for }, 'Deployment approved')}>
                  Approve and deploy to {j.waiting_for}</Btn></div>
              </Card>
            ))}
            <Artifacts run={run} />
            {run.jobs.map((j) => <JobBlock key={j.id} j={j} open={open} setOpen={setOpen} />)}
          </>
        )}
      </div>
    </div>
  )
}
