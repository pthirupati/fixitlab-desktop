import { useState } from 'react'
import { KeyRound, Lock, Server, Trash2 } from 'lucide-react'
import { Btn, Card, Empty, Field, Mono, Pill, areaCls, inputCls } from './ui'

function Secrets({ view, act, busy }) {
  const envs = Object.keys(view.settings.environments)
  const [name, setName] = useState('')
  const [value, setValue] = useState('')
  const [scope, setScope] = useState('repository')
  return (
    <Card title={<span className="inline-flex items-center gap-1.5"><KeyRound size={14} /> Secrets</span>}>
      <p className="text-xs text-slate-600 mb-2">Repository secrets are readable by every workflow. Environment secrets are readable only by jobs that name that environment. Values are never shown.</p>
      <table className="w-full text-xs mb-3" data-testid="secrets-table">
        <thead><tr className="text-left text-slate-500"><th className="py-1">Name</th><th>Scope</th><th>Updated</th><th /></tr></thead>
        <tbody>
          {view.settings.secrets.map((s) => (
            <tr key={`${s.scope}:${s.name}`} className="border-t" style={{ borderColor: '#eaeef2' }}>
              <td className="py-1.5"><Mono>{s.name}</Mono></td><td><Pill tone={s.scope === 'repository' ? 'slate' : 'blue'}>{s.scope}</Pill></td><td className="text-slate-500">{s.updated}</td>
              <td className="text-right"><Btn tone="danger" disabled={busy} testId={`delete-secret-${s.name}`} onClick={() => act('delete_secret', { name: s.name, scope: s.scope }, 'Secret deleted')}><Trash2 size={12} /></Btn></td>
            </tr>
          ))}
          {view.settings.secrets.length === 0 && <tr><td colSpan={4}><Empty>No secrets.</Empty></td></tr>}
        </tbody>
      </table>
      <div className="grid grid-cols-1 md:grid-cols-[1fr_2fr_1fr_auto] gap-2 items-end">
        <Field label="Name"><input className={inputCls} data-testid="secret-name" value={name} onChange={(e) => setName(e.target.value.toUpperCase())} placeholder="MY_SECRET" /></Field>
        <Field label="Value"><input className={inputCls} data-testid="secret-value" type="password" autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} /></Field>
        <Field label="Scope">
          <select className={inputCls} data-testid="secret-scope" value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="repository">repository</option>
            {envs.map((e) => <option key={e} value={`environment:${e}`}>environment: {e}</option>)}
          </select>
        </Field>
        <Btn tone="primary" testId="save-secret" disabled={busy || !name || !value} onClick={async () => { const r = await act('set_secret', { name, value, scope }, 'Secret saved'); if (r && r.ok !== false) setValue('') }}>Add / update secret</Btn>
      </div>
    </Card>
  )
}

function Variables({ view, act, busy }) {
  const [name, setName] = useState('')
  const [value, setValue] = useState('')
  return (
    <Card title="Variables">
      <ul className="text-xs mb-2 space-y-1">
        {view.settings.variables.map((v) => <li key={`${v.scope}:${v.name}`}><Mono>{v.name}</Mono> = <Mono>{v.value}</Mono> <span className="text-slate-400">({v.scope})</span></li>)}
        {view.settings.variables.length === 0 && <li className="text-slate-500">No variables.</li>}
      </ul>
      <div className="flex gap-2">
        <input aria-label="Variable name" className={inputCls} placeholder="NAME" value={name} onChange={(e) => setName(e.target.value.toUpperCase())} />
        <input aria-label="Variable value" className={inputCls} placeholder="value" value={value} onChange={(e) => setValue(e.target.value)} />
        <Btn disabled={busy || !name} onClick={() => act('set_variable', { name, value, scope: 'repository' }, 'Variable saved')}>Save</Btn>
      </div>
    </Card>
  )
}

function Permissions({ view, act, busy }) {
  const mode = view.settings.workflow_permissions
  return (
    <Card title={<span className="inline-flex items-center gap-1.5"><Lock size={14} /> Actions: default GITHUB_TOKEN permissions</span>}>
      <div className="flex items-center gap-2 text-xs">
        <select aria-label="Default workflow permissions" data-testid="workflow-permissions" className="rounded border border-[#d0d7de] bg-white px-2 py-1" value={mode} onChange={(e) => act('set_workflow_permissions', { mode: e.target.value }, 'Permissions updated')} disabled={busy}>
          <option value="read">Read repository contents and packages</option>
          <option value="write">Read and write permissions</option>
        </select>
        <span className="text-slate-500">Workflows can narrow this with a <Mono>permissions:</Mono> block. A block removes every permission it does not list.</span>
      </div>
    </Card>
  )
}

function EnvironmentEditor({ name, env, act, busy }) {
  const [reviewers, setReviewers] = useState(null)
  const [branches, setBranches] = useState(null)
  const [self, setSelf] = useState(null)
  const revText = reviewers ?? (env.reviewers || []).join(', ')
  const brText = branches ?? (env.branches || []).join('\n')
  const selfVal = self ?? !!env.prevent_self_review
  const dirty = reviewers !== null || branches !== null || self !== null
  return (
    <li className="rounded border border-[#eaeef2] p-2" data-testid={`environment-${name}`}>
      <div className="flex flex-wrap items-center gap-2">
        <strong>{name}</strong>{env.url ? <span className="text-slate-500">{env.url}</span> : null}
        {(env.reviewers || []).length ? <Pill tone="amber">required reviewers: {env.reviewers.join(', ')}</Pill> : <Pill>no required reviewers</Pill>}
        <Pill tone={(env.branches || []).length ? 'blue' : 'slate'}>{(env.branches || []).length ? `deployment branches: ${env.branches.join(', ')}` : 'all branches may deploy'}</Pill>
      </div>
      <div className="mt-2 grid gap-2 md:grid-cols-3">
        <Field label="Required reviewers (comma separated)"><input aria-label={`Required reviewers of ${name}`} data-testid={`env-reviewers-${name}`} className={inputCls} value={revText} onChange={(e) => setReviewers(e.target.value)} /></Field>
        <Field label="Deployment branches and tags (one pattern per line; empty = all)"><textarea aria-label={`Deployment branches of ${name}`} data-testid={`env-branches-${name}`} rows={2} className={areaCls} value={brText} onChange={(e) => setBranches(e.target.value)} /></Field>
        <label className="flex items-center gap-2 text-xs self-end"><input type="checkbox" checked={selfVal} onChange={(e) => setSelf(e.target.checked)} /> Prevent self-review</label>
      </div>
      <div className="mt-2"><Btn tone="primary" testId={`save-env-${name}`} disabled={busy || !dirty}
        onClick={async () => {
          const r = await act('set_environment', { name, reviewers: revText.split(',').map((x) => x.trim()).filter(Boolean), branches: brText.split('\n').map((x) => x.trim()).filter(Boolean), prevent_self_review: selfVal }, 'Environment saved')
          if (r && r.ok !== false) { setReviewers(null); setBranches(null); setSelf(null) }
        }}>Save protection rules</Btn></div>
    </li>
  )
}

function Environments({ view, act, busy }) {
  const envs = Object.entries(view.settings.environments)
  return (
    <Card title="Environments">
      {envs.length === 0 ? <Empty>No environments.</Empty> : (
        <ul className="text-xs space-y-2" data-testid="environments">
          {envs.map(([n, e]) => <EnvironmentEditor key={n} name={n} env={e} act={act} busy={busy} />)}
        </ul>
      )}
    </Card>
  )
}

function Runners({ view }) {
  const runners = view.settings.runners || []
  return (
    <Card title={<span className="inline-flex items-center gap-1.5"><Server size={14} /> Runners</span>}>
      <p className="text-xs text-slate-600 mb-2">GitHub-hosted runners (<Mono>ubuntu-latest</Mono>, <Mono>windows-latest</Mono>, <Mono>macos-latest</Mono>) are always available. A job with <Mono>self-hosted</Mono> in <Mono>runs-on</Mono> runs on a registered runner that has every label it lists.</p>
      {runners.length === 0 ? <Empty>No self-hosted runners are registered.</Empty> : (
        <table className="w-full text-xs" data-testid="runners-table">
          <thead><tr className="text-left text-slate-500"><th className="py-1">Name</th><th>Status</th><th>Labels</th></tr></thead>
          <tbody>
            {runners.map((r) => (
              <tr key={r.name} className="border-t" style={{ borderColor: '#eaeef2' }}>
                <td className="py-1.5"><Mono>{r.name}</Mono></td><td><Pill tone={r.status === 'online' ? 'green' : 'red'}>{r.status}</Pill></td>
                <td className="flex flex-wrap gap-1 py-1">{r.labels.map((l) => <Pill key={l}>{l}</Pill>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}

function Protection({ view, act, busy }) {
  const branches = Object.keys(view.settings.branch_protection)
  const [branch, setBranch] = useState(branches[0] || view.repo.default_branch)
  const cur = view.settings.branch_protection[branch] || { required_checks: [], required_reviews: 0, dismiss_stale_reviews: false }
  const [checks, setChecks] = useState(null)
  const [reviews, setReviews] = useState(null)
  const [stale, setStale] = useState(null)
  const checksText = checks ?? (cur.required_checks || []).join('\n')
  const reviewsVal = reviews ?? cur.required_reviews
  const staleVal = stale ?? !!cur.dismiss_stale_reviews
  return (
    <Card title="Branch protection rule" right={<select aria-label="Protected branch" className="rounded border border-[#d0d7de] bg-white px-1 py-0.5 text-xs" value={branch} onChange={(e) => { setBranch(e.target.value); setChecks(null); setReviews(null); setStale(null) }}>
      {Object.keys(view.repo.branches).map((b) => <option key={b} value={b}>{b}</option>)}</select>}>
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Required status checks (one name per line)">
          <textarea aria-label="Required status checks" data-testid="required-checks" rows={3} className={areaCls} value={checksText} onChange={(e) => setChecks(e.target.value)} />
        </Field>
        <div className="space-y-2">
          <Field label="Required approving reviews">
            <input aria-label="Required approving reviews" data-testid="required-reviews" type="number" min={0} max={6} className={inputCls} value={reviewsVal} onChange={(e) => setReviews(Number(e.target.value))} />
          </Field>
          <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={staleVal} onChange={(e) => setStale(e.target.checked)} /> Dismiss stale approvals when new commits are pushed</label>
        </div>
      </div>
      <p className="mt-2 text-[11px] text-slate-500">A check is named after the job's <Mono>name:</Mono> in the workflow, or its id when it has none. A required check that no job reports stays "Expected" forever.</p>
      <div className="mt-2"><Btn tone="primary" testId="save-protection" disabled={busy} onClick={() => act('set_branch_protection', { branch, required_checks: checksText.split('\n').map((s) => s.trim()).filter(Boolean), required_reviews: Number(reviewsVal) || 0, dismiss_stale_reviews: staleVal }, 'Branch protection saved')}>Save rule</Btn></div>
    </Card>
  )
}

/** Repository settings: secrets, variables, token permissions, environments and branch protection. */
export default function SettingsPanel({ view, act, busy }) {
  return (
    <div className="space-y-3 max-w-4xl" data-testid="settings-panel">
      <Secrets view={view} act={act} busy={busy} />
      <Variables view={view} act={act} busy={busy} />
      <Permissions view={view} act={act} busy={busy} />
      <Runners view={view} />
      <Environments view={view} act={act} busy={busy} />
      <Protection key={Object.keys(view.settings.branch_protection).join(',')} view={view} act={act} busy={busy} />
    </div>
  )
}
