import { useCallback, useEffect, useMemo, useState } from 'react'
import { Play, RefreshCw, Plus, FolderGit2, GitCommit, Pencil, ChevronRight, AlertTriangle } from 'lucide-react'
import { awxApi } from '../../api/awx'
import { SimDataTable, SimStatusBadge, SimModal, SimTerminalLog } from '../sim/shared'
import { Field, Check, Footer, inputCls, btnGhost, toYaml } from './awxUi'
import { AccessView, InventorySources, NotificationsView, SchedulesView, TerminalView, WorkflowsView } from './AwxGradedExtras'

/* Controller pages for graded Ansible/AWX labs. Every control here maps to one engine action; the state it edits is the same
   state the lab's checklist reads, so nothing on these pages is decorative. */

// ───────────────────────────── Projects ─────────────────────────────

function ProjectEditor({ project, creds, onClose, run, sessionId, busy }) {
  const [f, setF] = useState({
    name: project.name, scm_url: project.scm_url || '', scm_branch: project.scm_branch || '', scm_credential_id: project.scm_credential_id || '',
    scm_update_on_launch: !!project.scm_update_on_launch,
  })
  const scmCreds = creds.filter((c) => c.kind === 'Source Control')
  return (
    <SimModal light open onClose={onClose} title={`Edit project — ${project.name}`}
      footer={<Footer onCancel={onClose} busy={busy} testId="awx-project-save" onSave={() => {
        run(() => awxApi.action(sessionId, 'project_update', { project_id: project.id, ...f, scm_credential_id: f.scm_credential_id || null }), 'Project saved')
        onClose()
      }} />}>
      <Field label="Name"><input className={inputCls} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
      <Field label="Source control URL"><input className={inputCls} data-testid="awx-project-url" value={f.scm_url} onChange={(e) => setF({ ...f, scm_url: e.target.value })} /></Field>
      <Field label="Source control branch/tag/commit" hint="Blank uses the repository's default branch.">
        <input className={inputCls} data-testid="awx-project-branch" value={f.scm_branch} onChange={(e) => setF({ ...f, scm_branch: e.target.value })} />
      </Field>
      <Check label="Update revision on job launch" checked={f.scm_update_on_launch} onChange={(v) => setF({ ...f, scm_update_on_launch: v })} testId="awx-project-update-on-launch" />
      <p className="text-[11px] text-slate-500 -mt-0.5 mb-3">Fetches the branch head before every job that uses this project, so a job never runs a stale checkout.</p>
      <Field label="Source control credential">
        <select className={inputCls} data-testid="awx-project-cred" value={f.scm_credential_id} onChange={(e) => setF({ ...f, scm_credential_id: e.target.value ? Number(e.target.value) : '' })}>
          <option value="">(none)</option>
          {scmCreds.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </Field>
    </SimModal>
  )
}

function ProjectFiles({ project, run, sessionId, busy }) {
  const names = Object.keys(project.files || {}).sort()
  const [path, setPath] = useState(names[0] || '')
  const [text, setText] = useState(project.files?.[names[0]] || '')
  const [msg, setMsg] = useState('')
  useEffect(() => {
    const first = names.includes(path) ? path : names[0] || ''
    setPath(first)
    setText(project.files?.[first] || '')
    // reload when the checkout changes (new sync), not on every keystroke
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.revision, project.id])
  if (!names.length) return <div className="text-xs text-slate-500">No checkout yet — sync the project to fetch its files.</div>
  return (
    <div className="space-y-2" data-testid="awx-project-files">
      <div className="flex items-center gap-2 flex-wrap">
        <select className="border border-slate-300 rounded px-2 py-1 text-xs bg-white" value={path} data-testid="awx-file-select"
          onChange={(e) => { setPath(e.target.value); setText(project.files[e.target.value] || ''); setMsg('') }}>
          {names.map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
        <button type="button" className="awx-btn-launch text-[11px] py-1 px-2 flex items-center gap-1" disabled={busy || text === project.files[path]} data-testid="awx-file-commit"
          onClick={() => run(() => awxApi.action(sessionId, 'project_commit_file', { project_id: project.id, path, content: text }), 'Committed').then((r) => setMsg(r?.message || ''))}>
          <GitCommit size={12} /> Commit &amp; push to {project.scm_branch || 'default branch'}
        </button>
        {msg && <span className="text-[11px] text-slate-600">{msg}</span>}
      </div>
      <textarea className="w-full h-64 font-mono text-xs border border-slate-300 rounded p-2 bg-white text-slate-900" spellCheck={false}
        value={text} onChange={(e) => setText(e.target.value)} data-testid="awx-file-editor" aria-label={`Edit ${path}`} />
      <p className="text-[11px] text-slate-500">Stand-in for a git push from your workstation. A job runs the last SYNCED checkout, so sync the project after committing.</p>
    </div>
  )
}

function ProjectsView({ inv, run, busy, sessionId }) {
  const [edit, setEdit] = useState(null)
  const [open, setOpen] = useState(null)
  const projects = inv.projects || []
  return (
    <div className="space-y-3" data-testid="awx-projects">
      <h2 className="text-lg font-semibold">Projects</h2>
      {projects.map((p) => (
        <div key={p.id} className="awx-widget space-y-2" data-testid={`awx-project-${p.id}`}>
          <div className="flex justify-between items-start gap-3 flex-wrap">
            <div className="min-w-0">
              <div className="font-medium flex items-center gap-2"><FolderGit2 size={15} /> {p.name} <SimStatusBadge status={p.status === 'pending' ? 'disabled' : p.status} label={p.status} /></div>
              <div className="text-xs text-slate-600 mt-1 break-all">URL: <span className="font-mono" data-testid={`awx-project-${p.id}-url`}>{p.scm_url || '(none)'}</span></div>
              <div className="text-xs text-slate-600">Branch: <span className="font-mono">{p.scm_branch || '(default)'}</span> · Credential: {(inv.credentials || []).find((c) => c.id === p.scm_credential_id)?.name || '(none)'}</div>
              <div className="text-xs text-slate-600">Revision: <span className="font-mono">{p.revision || 'never synced'}</span>
                {p.remote_rev && p.remote_rev !== p.revision && <span className="ml-2 text-amber-700" data-testid={`awx-project-${p.id}-stale`}>(repository head is {p.remote_rev} — out of date)</span>}
              </div>
              <div className="text-xs text-slate-600">Playbooks: {(p.playbooks || []).join(', ') || 'none found'}</div>
              {p.scm_update_on_launch && <div className="text-xs text-emerald-700" data-testid={`awx-project-${p.id}-uol`}>Updates revision on job launch</div>}
              {(p.roles_installed || []).length + (p.collections || []).length > 0 && (
                <div className="text-xs text-slate-600" data-testid={`awx-project-${p.id}-galaxy`}>
                  Galaxy: {[...(p.roles_installed || []).map((r) => `role ${r.replace(',', ' ')}`), ...(p.collections || []).map((c) => `collection ${c}`)].join(', ')}
                </div>
              )}
              {p.last_error && p.status !== 'successful' && <pre className="mt-1 text-[11px] text-red-700 bg-red-50 border border-red-200 rounded p-2 whitespace-pre-wrap" data-testid={`awx-project-${p.id}-error`}>{p.last_error}</pre>}
            </div>
            <div className="flex gap-1.5">
              <button type="button" className={`${btnGhost} flex items-center gap-1`} onClick={() => setEdit(p)} data-testid={`awx-project-${p.id}-edit`}><Pencil size={12} /> Edit</button>
              <button type="button" className="awx-btn-launch flex items-center gap-1 !text-xs" disabled={busy} data-testid={`awx-project-${p.id}-sync`}
                onClick={() => run(() => awxApi.syncProject(sessionId, p.id), 'Project synced')}><RefreshCw size={12} /> Sync</button>
              <button type="button" className={btnGhost} onClick={() => setOpen(open === p.id ? null : p.id)} data-testid={`awx-project-${p.id}-files`}>
                {open === p.id ? 'Hide files' : 'Files'}
              </button>
            </div>
          </div>
          {open === p.id && <ProjectFiles project={p} run={run} sessionId={sessionId} busy={busy} />}
          {open === p.id && (p.sync_log || []).length > 0 && <SimTerminalLog lines={p.sync_log} title="Last project update" />}
        </div>
      ))}
      {edit && <ProjectEditor project={edit} creds={inv.credentials || []} onClose={() => setEdit(null)} run={run} sessionId={sessionId} busy={busy} />}
    </div>
  )
}

// ───────────────────────────── Inventories ─────────────────────────────

function VarsModal({ title, initial, onClose, onSave, busy, testId }) {
  const [text, setText] = useState(initial)
  return (
    <SimModal light open onClose={onClose} title={title} footer={<Footer onCancel={onClose} busy={busy} testId={testId} onSave={() => { onSave(text); onClose() }} />}>
      <Field label="Variables (YAML or JSON)">
        <textarea className={`${inputCls} font-mono h-40`} value={text} onChange={(e) => setText(e.target.value)} data-testid="awx-vars-text" spellCheck={false} />
      </Field>
    </SimModal>
  )
}

function ChildrenModal({ group, all, busy, onClose, onSave }) {
  const [sel, setSel] = useState(group.children || [])
  return (
    <SimModal light open onClose={onClose} title={`Child groups — ${group.name}`} footer={<Footer onCancel={onClose} busy={busy} testId="awx-children-save" onSave={() => { onSave(sel); onClose() }} />}>
      <p className="text-xs text-slate-600 mb-2">Members of a child group are also members of {group.name}, and inherit its variables (a child's own variables win).</p>
      <div className="flex flex-wrap gap-3" data-testid="awx-children-options">
        {all.filter((g) => g !== group.name).map((g) => (
          <label key={g} className="flex items-center gap-1 text-sm">
            <input type="checkbox" className="!w-4 !h-4 shrink-0 !p-0" style={{ appearance: 'auto', colorScheme: 'light', accentColor: '#EE0000' }} checked={sel.includes(g)} data-testid={`awx-child-${g}`}
              onChange={(e) => setSel(e.target.checked ? [...sel, g] : sel.filter((x) => x !== g))} /> {g}
          </label>
        ))}
        {all.length < 2 && <span className="text-xs text-slate-500">There are no other groups.</span>}
      </div>
    </SimModal>
  )
}

function HostEditor({ host, inv, onClose, run, sessionId, busy }) {
  const invObj = (inv.inventories || []).find((i) => i.name === host.inventory) || {}
  const groups = Object.keys(invObj.groups || {})
  const [name, setName] = useState(host.name)
  const [vars, setVars] = useState(toYaml(host.vars))
  const [sel, setSel] = useState(host.groups || [])
  return (
    <SimModal light open onClose={onClose} title={`Edit host — ${host.name}`}
      footer={<Footer onCancel={onClose} busy={busy} testId="awx-host-save" onSave={() => {
        run(() => awxApi.action(sessionId, 'host_save', { host_id: host.id, name, variables: vars, groups: sel }), 'Host saved')
        onClose()
      }} />}>
      <Field label="Name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} data-testid="awx-host-name" /></Field>
      <Field label="Groups" hint="Plays target groups by name; a host in no group is only matched by its own name or 'all'.">
        <div className="flex flex-wrap gap-3 mt-1" data-testid="awx-host-groups">
          {groups.map((g) => (
            <label key={g} className="flex items-center gap-1 text-sm">
              <input type="checkbox" className="!w-4 !h-4 shrink-0 !p-0" style={{ appearance: 'auto', colorScheme: 'light', accentColor: '#EE0000' }} checked={sel.includes(g)} data-testid={`awx-host-group-${g}`}
                onChange={(e) => setSel(e.target.checked ? [...sel, g] : sel.filter((x) => x !== g))} /> {g}
            </label>
          ))}
          {!groups.length && <span className="text-xs text-slate-500">This inventory has no groups.</span>}
        </div>
      </Field>
      <Field label="Variables (YAML or JSON)"><textarea className={`${inputCls} font-mono h-28`} value={vars} onChange={(e) => setVars(e.target.value)} data-testid="awx-host-vars" spellCheck={false} /></Field>
    </SimModal>
  )
}

function InventoriesView({ inv, run, busy, sessionId, hostsOnly }) {
  const inventories = inv.inventories || []
  const [sel, setSel] = useState(inventories[0]?.id || null)
  const cur = inventories.find((i) => i.id === sel) || inventories[0]
  const [hostEdit, setHostEdit] = useState(null)
  const [varsEdit, setVarsEdit] = useState(null)
  const [kidsEdit, setKidsEdit] = useState(null)
  const [groupName, setGroupName] = useState('')
  const [hostName, setHostName] = useState('')
  const hosts = (inv.hosts || []).filter((h) => !cur || h.inventory === cur.name)
  const groups = cur?.groups || {}
  return (
    <div className="space-y-3" data-testid="awx-inventories">
      <div className="flex items-center gap-3 flex-wrap">
        <h2 className="text-lg font-semibold">{hostsOnly ? 'Hosts' : 'Inventories'}</h2>
        <select className="border border-slate-300 rounded px-2 py-1 text-sm bg-white" value={cur?.id || ''} onChange={(e) => setSel(Number(e.target.value))} data-testid="awx-inventory-select">
          {inventories.map((i) => <option key={i.id} value={i.id}>{i.name} ({i.hosts} hosts)</option>)}
        </select>
        {cur && !hostsOnly && <button type="button" className={btnGhost} data-testid="awx-inventory-vars" onClick={() => setVarsEdit({ kind: 'inv', initial: toYaml(cur.variables) })}>Inventory variables</button>}
      </div>
      {cur && !hostsOnly && (
        <div className="awx-widget">
          <div className="flex items-center justify-between gap-2 mb-2">
            <h3 className="font-semibold text-sm">Groups</h3>
            <div className="flex gap-2">
              <input className="border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900" placeholder="new group name" value={groupName} onChange={(e) => setGroupName(e.target.value)} data-testid="awx-group-name" aria-label="New group name" />
              <button type="button" className="awx-btn-launch !text-xs flex items-center gap-1" disabled={busy || !groupName.trim()} data-testid="awx-group-create"
                onClick={() => { run(() => awxApi.action(sessionId, 'group_save', { inventory_id: cur.id, name: groupName.trim() }), 'Group created'); setGroupName('') }}><Plus size={12} /> Add group</button>
            </div>
          </div>
          <table className="w-full text-sm" data-testid="awx-groups-table">
            <thead><tr className="text-left text-[11px] uppercase text-slate-500"><th>Group</th><th>Child groups</th><th>Hosts</th><th>Variables</th><th /></tr></thead>
            <tbody>
              {Object.entries(groups).map(([g, spec]) => (
                <tr key={g} className="border-t border-slate-100" data-testid={`awx-group-${g}`}>
                  <td className="py-1 font-mono">{g}</td>
                  <td className="font-mono text-xs" data-testid={`awx-group-${g}-kids`}>{(spec.children || []).join(', ') || <span className="text-slate-400">none</span>}</td>
                  <td>{hosts.filter((h) => (h.groups || []).includes(g)).map((h) => h.name).join(', ') || <span className="text-slate-400">none</span>}</td>
                  <td className="font-mono text-xs">{toYaml(spec.vars) || '—'}</td>
                  <td className="text-right whitespace-nowrap">
                    <button type="button" className={btnGhost} onClick={() => setVarsEdit({ kind: 'group', name: g, initial: toYaml(spec.vars) })}>Variables</button>{' '}
                    <button type="button" className={btnGhost} data-testid={`awx-group-${g}-children`} onClick={() => setKidsEdit({ name: g, children: spec.children || [] })}>Children</button>{' '}
                    <button type="button" className={btnGhost} disabled={busy} data-testid={`awx-group-${g}-delete`}
                      onClick={() => run(() => awxApi.action(sessionId, 'group_delete', { inventory_id: cur.id, name: g }), 'Group deleted')}>Delete</button>
                  </td>
                </tr>
              ))}
              {!Object.keys(groups).length && <tr><td colSpan={5} className="text-slate-500 py-2">No groups.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      <div className="awx-widget">
        <div className="flex items-center justify-between gap-2 mb-2">
          <h3 className="font-semibold text-sm">Hosts{cur ? ` in ${cur.name}` : ''}</h3>
          {cur && (
            <div className="flex gap-2">
              <input className="border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900" placeholder="new host name" value={hostName} onChange={(e) => setHostName(e.target.value)} data-testid="awx-new-host-name" aria-label="New host name" />
              <button type="button" className="awx-btn-launch !text-xs flex items-center gap-1" disabled={busy || !hostName.trim()} data-testid="awx-host-create"
                onClick={() => { run(() => awxApi.action(sessionId, 'host_create', { inventory: cur.name, name: hostName.trim() }), 'Host created'); setHostName('') }}><Plus size={12} /> Add host</button>
            </div>
          )}
        </div>
        <table className="w-full text-sm" data-testid="awx-hosts-table">
          <thead><tr className="text-left text-[11px] uppercase text-slate-500"><th>Host</th><th>Groups</th><th>Variables</th><th>Enabled</th><th /></tr></thead>
          <tbody>
            {hosts.map((h) => (
              <tr key={h.id} className="border-t border-slate-100" data-testid={`awx-host-${h.name}`}>
                <td className="py-1 font-mono">{h.name}</td>
                <td>{(h.groups || []).join(', ') || <span className="text-amber-700">no group</span>}</td>
                <td className="font-mono text-xs">{toYaml(h.vars) || '—'}</td>
                <td><button type="button" className={btnGhost} disabled={busy} onClick={() => run(() => awxApi.toggleHost(sessionId, h.id), 'Host updated')}>{h.enabled !== false ? 'Enabled' : 'Disabled'}</button></td>
                <td className="text-right"><button type="button" className={btnGhost} onClick={() => setHostEdit(h)} data-testid={`awx-host-${h.name}-edit`}>Edit</button></td>
              </tr>
            ))}
            {!hosts.length && <tr><td colSpan={5} className="text-slate-500 py-2">No hosts.</td></tr>}
          </tbody>
        </table>
      </div>
      {cur && !hostsOnly && <InventorySources inv={inv} cur={cur} run={run} busy={busy} sessionId={sessionId} />}
      {kidsEdit && (
        <ChildrenModal group={kidsEdit} all={Object.keys(groups)} busy={busy} onClose={() => setKidsEdit(null)}
          onSave={(children) => run(() => awxApi.action(sessionId, 'group_save', { inventory_id: cur.id, name: kidsEdit.name, children }), 'Group saved')} />
      )}
      {hostEdit && <HostEditor host={hostEdit} inv={inv} onClose={() => setHostEdit(null)} run={run} sessionId={sessionId} busy={busy} />}
      {varsEdit && (
        <VarsModal title={varsEdit.kind === 'inv' ? `Variables — ${cur.name}` : `Group variables — ${varsEdit.name}`} initial={varsEdit.initial} busy={busy}
          testId="awx-vars-save" onClose={() => setVarsEdit(null)}
          onSave={(text) => run(() => (varsEdit.kind === 'inv'
            ? awxApi.action(sessionId, 'inventory_variables', { inventory_id: cur.id, variables: text })
            : awxApi.action(sessionId, 'group_save', { inventory_id: cur.id, name: varsEdit.name, variables: text })), 'Variables saved')} />
      )}
    </div>
  )
}

// ───────────────────────────── Credentials ─────────────────────────────

function CredentialModal({ cred, onClose, run, sessionId, busy }) {
  const [f, setF] = useState({ name: cred?.name || '', kind: cred?.kind || 'Machine', username: cred?.username || '', vault_id: cred?.vault_id || '',
    password: '', become_password: '', vault_password: '' })
  return (
    <SimModal light open onClose={onClose} title={cred ? `Edit credential — ${cred.name}` : 'Create credential'}
      footer={<Footer onCancel={onClose} busy={busy} testId="awx-cred-save" onSave={() => {
        run(() => awxApi.action(sessionId, 'credential_save', { credential_id: cred?.id, ...f }), 'Credential saved')
        onClose()
      }} />}>
      <Field label="Name"><input className={inputCls} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="awx-cred-name" /></Field>
      <Field label="Credential type">
        <select className={inputCls} value={f.kind} disabled={!!cred} onChange={(e) => setF({ ...f, kind: e.target.value })} data-testid="awx-cred-kind">
          {['Machine', 'Vault', 'Source Control'].map((k) => <option key={k}>{k}</option>)}
        </select>
      </Field>
      {f.kind !== 'Vault' && <Field label="Username"><input className={inputCls} value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} data-testid="awx-cred-username" /></Field>}
      {f.kind === 'Machine' && <>
        <Field label="Password" hint={cred?.secrets_set?.includes('password') ? 'A password is set. Leave blank to keep it.' : ''}>
          <input type="password" className={inputCls} value={f.password} autoComplete="new-password" onChange={(e) => setF({ ...f, password: e.target.value })} data-testid="awx-cred-password" />
        </Field>
        <Field label="Privilege escalation password" hint={cred?.secrets_set?.includes('become_password') ? 'A privilege escalation password is set. Leave blank to keep it.' : 'Needed when sudo asks for a password.'}>
          <input type="password" className={inputCls} value={f.become_password} autoComplete="new-password" onChange={(e) => setF({ ...f, become_password: e.target.value })} data-testid="awx-cred-become" />
        </Field>
      </>}
      {f.kind === 'Vault' && <>
        <Field label="Vault identifier"><input className={inputCls} value={f.vault_id} onChange={(e) => setF({ ...f, vault_id: e.target.value })} data-testid="awx-cred-vault-id" /></Field>
        <Field label="Vault password" hint={cred?.secrets_set?.includes('vault_password') ? 'A vault password is set. Leave blank to keep it.' : ''}>
          <input type="password" className={inputCls} value={f.vault_password} autoComplete="new-password" onChange={(e) => setF({ ...f, vault_password: e.target.value })} data-testid="awx-cred-vault-password" />
        </Field>
      </>}
      <p className="text-[11px] text-slate-500">Secrets are write-only: the console never shows a stored password, key or token.</p>
    </SimModal>
  )
}

function CredentialsView({ inv, run, busy, sessionId }) {
  const [modal, setModal] = useState(null)
  return (
    <div className="space-y-3" data-testid="awx-credentials">
      <div className="flex justify-between items-center">
        <h2 className="text-lg font-semibold">Credentials</h2>
        <button type="button" className="awx-btn-launch flex items-center gap-1" onClick={() => setModal({})} data-testid="awx-cred-create"><Plus size={14} /> Add credential</button>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'kind', label: 'Type', sortable: true },
        { key: 'username', label: 'Username / Vault ID', render: (c) => c.username || c.vault_id || '—' },
        { key: 'secrets_set', label: 'Secrets stored', render: (c) => (c.secrets_set || []).join(', ') || (c.kind === 'Machine' ? 'SSH key' : '—') },
        { key: 'actions', label: '', render: (c) => <button type="button" className={btnGhost} onClick={(e) => { e.stopPropagation(); setModal(c) }} data-testid={`awx-cred-${c.id}-edit`}>Edit</button> },
      ]} rows={inv.credentials || []} searchKeys={['name', 'kind']} />
      {modal && <CredentialModal cred={modal.id ? modal : null} onClose={() => setModal(null)} run={run} sessionId={sessionId} busy={busy} />}
    </div>
  )
}

// ───────────────────────────── Job templates ─────────────────────────────

const PROMPTS = [['limit', 'ask_limit_on_launch', 'Limit'], ['job_tags', 'ask_tags_on_launch', 'Job tags'], ['skip_tags', 'ask_skip_tags_on_launch', 'Skip tags'],
  ['extra_vars', 'ask_variables_on_launch', 'Variables'], ['job_type', 'ask_job_type_on_launch', 'Job type'], ['diff_mode', 'ask_diff_mode_on_launch', 'Show changes']]

function SurveyEditor({ spec, onChange }) {
  const questions = spec?.spec || []
  const set = (i, patch) => onChange({ ...(spec || {}), spec: questions.map((q, j) => (j === i ? { ...q, ...patch } : q)) })
  return (
    <div className="border border-slate-200 rounded p-2 space-y-2" data-testid="awx-survey-editor">
      {questions.map((q, i) => (
        <div key={i} className="grid grid-cols-2 md:grid-cols-5 gap-2 items-end border-b border-slate-100 pb-2" data-testid={`awx-survey-q-${i}`}>
          <label className="text-xs">Question<input className={inputCls} value={q.question_name || ''} onChange={(e) => set(i, { question_name: e.target.value })} data-testid={`awx-survey-q-${i}-name`} /></label>
          <label className="text-xs">Variable<input className={inputCls} value={q.variable || ''} onChange={(e) => set(i, { variable: e.target.value })} data-testid={`awx-survey-q-${i}-var`} /></label>
          <label className="text-xs">Type
            <select className={inputCls} value={q.type || 'text'} onChange={(e) => set(i, { type: e.target.value })} data-testid={`awx-survey-q-${i}-type`}>
              {['text', 'textarea', 'password', 'integer', 'float', 'multiplechoice'].map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
          <label className="text-xs">Default<input className={inputCls} value={q.default ?? ''} onChange={(e) => set(i, { default: e.target.value })} data-testid={`awx-survey-q-${i}-default`} /></label>
          <label className="text-xs">Min / Max
            <span className="flex gap-1">
              <input className={inputCls} value={q.min ?? ''} onChange={(e) => set(i, { min: e.target.value })} placeholder="min" data-testid={`awx-survey-q-${i}-min`} />
              <input className={inputCls} value={q.max ?? ''} onChange={(e) => set(i, { max: e.target.value })} placeholder="max" data-testid={`awx-survey-q-${i}-max`} />
            </span>
          </label>
          <span className="flex items-center gap-3 text-xs col-span-2 md:col-span-5">
            <label className="flex items-center gap-1"><input type="checkbox" className="!w-4 !h-4 shrink-0 !p-0" style={{ appearance: 'auto', colorScheme: 'light', accentColor: '#EE0000' }} checked={!!q.required} onChange={(e) => set(i, { required: e.target.checked })} data-testid={`awx-survey-q-${i}-required`} /> Required</label>
            <button type="button" className={btnGhost} onClick={() => onChange({ ...(spec || {}), spec: questions.filter((_, j) => j !== i) })}>Remove</button>
          </span>
        </div>
      ))}
      <button type="button" className={btnGhost} data-testid="awx-survey-add"
        onClick={() => onChange({ ...(spec || {}), name: spec?.name || '', description: spec?.description || '', spec: [...questions, { question_name: '', variable: '', type: 'text', required: false, default: '' }] })}>
        + Add question
      </button>
    </div>
  )
}

function TemplateModal({ jt, inv, onClose, run, sessionId, busy }) {
  const [f, setF] = useState(() => ({
    name: jt?.name || '', project_id: jt?.project_id || '', playbook: jt?.playbook || '', inventory_id: jt?.inventory_id || '', credential_id: jt?.credential_id || '',
    vault_credential_ids: jt?.vault_credential_ids || [], become_enabled: !!jt?.become_enabled, job_type: jt?.job_type || 'run', diff_mode: !!jt?.diff_mode,
    limit: jt?.limit || '', job_tags: jt?.job_tags || '', skip_tags: jt?.skip_tags || '', verbosity: jt?.verbosity || 0, extra_vars: jt?.extra_vars || '',
    survey_enabled: !!jt?.survey_enabled, survey_spec: jt?.survey_spec || {},
    ...Object.fromEntries(PROMPTS.map(([, flag]) => [flag, !!jt?.[flag]])),
  }))
  const [notify, setNotify] = useState(() => ({ started: jt?.notifications?.started || [], success: jt?.notifications?.success || [], error: jt?.notifications?.error || [] }))
  const notifTemplates = inv.notification_templates || []
  const project = (inv.projects || []).find((p) => p.id === Number(f.project_id))
  const machine = (inv.credentials || []).filter((c) => c.kind === 'Machine')
  const vaults = (inv.credentials || []).filter((c) => c.kind === 'Vault')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  return (
    <SimModal light open onClose={onClose} width="max-w-4xl" title={jt ? `Edit job template — ${jt.name}` : 'Create job template'}
      footer={<Footer onCancel={onClose} busy={busy} testId="awx-jt-save" onSave={() => {
        const payload = { ...f, template_id: jt?.id, project_id: f.project_id || null, inventory_id: f.inventory_id || null, credential_id: f.credential_id || null,
          verbosity: Number(f.verbosity) || 0 }
        run(() => awxApi.action(sessionId, 'template_save', payload), 'Job template saved').then(async (r) => {
          if (r?.ok && jt?.id && notifTemplates.length) await run(() => awxApi.action(sessionId, 'template_notifications', { template_id: jt.id, ...notify }), 'Notifications saved')
          if (r?.ok) onClose()
        })
      }} />}>
      <div className="grid md:grid-cols-2 gap-x-4">
        <Field label="Name"><input className={inputCls} value={f.name} onChange={set('name')} data-testid="awx-jt-name" /></Field>
        <Field label="Job type">
          <select className={inputCls} value={f.job_type} onChange={set('job_type')} data-testid="awx-jt-job-type"><option value="run">Run</option><option value="check">Check</option></select>
        </Field>
        <Field label="Inventory">
          <select className={inputCls} value={f.inventory_id} onChange={(e) => setF({ ...f, inventory_id: e.target.value ? Number(e.target.value) : '' })} data-testid="awx-jt-inventory">
            <option value="">(none)</option>{(inv.inventories || []).map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
          </select>
        </Field>
        <Field label="Project">
          <select className={inputCls} value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value ? Number(e.target.value) : '', playbook: '' })} data-testid="awx-jt-project">
            <option value="">(none)</option>{(inv.projects || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </Field>
        <Field label="Playbook" hint={project && !(project.playbooks || []).length ? 'This project lists no playbooks: sync it, and make sure its YAML parses.' : ''}>
          <select className={inputCls} value={f.playbook} onChange={set('playbook')} data-testid="awx-jt-playbook">
            <option value="">(choose)</option>
            {f.playbook && !(project?.playbooks || []).includes(f.playbook) && <option value={f.playbook}>{f.playbook} (not in project)</option>}
            {(project?.playbooks || []).map((p) => <option key={p}>{p}</option>)}
          </select>
        </Field>
        <Field label="Machine credential">
          <select className={inputCls} value={f.credential_id} onChange={(e) => setF({ ...f, credential_id: e.target.value ? Number(e.target.value) : '' })} data-testid="awx-jt-credential">
            <option value="">(none)</option>{machine.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Field>
        <Field label="Vault credentials" hint="Hold Ctrl/Cmd to select several.">
          <select multiple className={`${inputCls} h-20`} value={f.vault_credential_ids.map(String)} data-testid="awx-jt-vault"
            onChange={(e) => setF({ ...f, vault_credential_ids: Array.from(e.target.selectedOptions).map((o) => Number(o.value)) })}>
            {vaults.map((c) => <option key={c.id} value={c.id}>{c.name} (id: {c.vault_id || 'default'})</option>)}
          </select>
        </Field>
        <Field label="Limit"><input className={inputCls} value={f.limit} onChange={set('limit')} data-testid="awx-jt-limit" placeholder="host pattern, e.g. web*:!web03" /></Field>
        <Field label="Job tags"><input className={inputCls} value={f.job_tags} onChange={set('job_tags')} data-testid="awx-jt-tags" placeholder="comma separated" /></Field>
        <Field label="Skip tags"><input className={inputCls} value={f.skip_tags} onChange={set('skip_tags')} data-testid="awx-jt-skip-tags" placeholder="comma separated" /></Field>
        <Field label="Verbosity">
          <select className={inputCls} value={f.verbosity} onChange={set('verbosity')} data-testid="awx-jt-verbosity">{[0, 1, 2, 3].map((v) => <option key={v} value={v}>{v}</option>)}</select>
        </Field>
      </div>
      <Field label="Extra variables (YAML or JSON)"><textarea className={`${inputCls} font-mono h-20`} value={f.extra_vars} onChange={set('extra_vars')} data-testid="awx-jt-extra-vars" spellCheck={false} /></Field>
      <div className="grid md:grid-cols-2 gap-x-4">
        <div>
          <div className="text-sm text-slate-700 mb-1">Options</div>
          <Check label="Privilege escalation (become)" checked={f.become_enabled} onChange={(v) => setF({ ...f, become_enabled: v })} testId="awx-jt-become" />
          <Check label="Show changes (--diff)" checked={f.diff_mode} onChange={(v) => setF({ ...f, diff_mode: v })} testId="awx-jt-diff" />
        </div>
        <div>
          <div className="text-sm text-slate-700 mb-1">Prompt on launch</div>
          <div className="grid grid-cols-2">
            {PROMPTS.map(([, flag, label]) => <Check key={flag} label={label} checked={f[flag]} onChange={(v) => setF({ ...f, [flag]: v })} testId={`awx-jt-${flag}`} />)}
          </div>
        </div>
      </div>
      {jt?.id && notifTemplates.length > 0 && (
        <div className="mt-3" data-testid="awx-jt-notifications">
          <div className="text-sm text-slate-700 mb-1">Notifications</div>
          <div className="grid grid-cols-3 gap-3">
            {[['started', 'Start'], ['success', 'Success'], ['error', 'Failure']].map(([ev, label]) => (
              <label key={ev} className="text-xs">{label}
                <select multiple className={`${inputCls} h-16`} value={notify[ev].map(String)} data-testid={`awx-jt-notify-${ev}`}
                  onChange={(e) => setNotify({ ...notify, [ev]: Array.from(e.target.selectedOptions).map((o) => Number(o.value)) })}>
                  {notifTemplates.map((n) => <option key={n.id} value={n.id}>{n.name} ({n.type})</option>)}
                </select>
              </label>
            ))}
          </div>
        </div>
      )}
      <div className="mt-3">
        <Check label="Enable survey" checked={f.survey_enabled} onChange={(v) => setF({ ...f, survey_enabled: v })} testId="awx-jt-survey-enabled" />
        {f.survey_enabled && <SurveyEditor spec={f.survey_spec} onChange={(s) => setF({ ...f, survey_spec: s })} />}
      </div>
    </SimModal>
  )
}

function LaunchModal({ jt, inv, onClose, run, sessionId, busy, onLaunched }) {
  const questions = jt.survey_enabled ? (jt.survey_spec?.spec || []) : []
  const [f, setF] = useState({ limit: jt.limit || '', job_tags: jt.job_tags || '', skip_tags: jt.skip_tags || '', extra_vars: jt.extra_vars || '',
    job_type: jt.job_type || 'run', diff_mode: !!jt.diff_mode })
  const [answers, setAnswers] = useState(() => Object.fromEntries(questions.map((q) => [q.variable, q.default ?? ''])))
  const asked = PROMPTS.filter(([, flag]) => jt[flag])
  const project = (inv.projects || []).find((p) => p.id === jt.project_id)
  return (
    <SimModal light open onClose={onClose} title={`Launch — ${jt.name}`}
      footer={<Footer onCancel={onClose} busy={busy} label="Launch" testId="awx-launch-confirm" onSave={() => {
        const payload = { template_id: jt.id }
        asked.forEach(([key]) => { payload[key] = f[key] })
        if (questions.length) payload.survey = answers
        run(() => awxApi.launchTemplate(sessionId, jt.id, payload), 'Job launched').then((r) => { if (r?.job_id) onLaunched(r.job_id) })
        onClose()
      }} />}>
      {project && project.out_of_date && (
        <div className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded px-2 py-1 mb-3 flex items-center gap-1">
          <AlertTriangle size={12} /> Project {project.name} is behind its repository ({project.revision} vs {project.remote_rev}); the job runs the synced checkout.
        </div>
      )}
      {!asked.length && !questions.length && <p className="text-sm text-slate-600" data-testid="awx-launch-noprompts">This template does not allow prompting for anything at launch. It runs with the saved settings.</p>}
      {asked.some(([k]) => k === 'limit') && <Field label="Limit"><input className={inputCls} value={f.limit} onChange={(e) => setF({ ...f, limit: e.target.value })} data-testid="awx-launch-limit" /></Field>}
      {asked.some(([k]) => k === 'job_tags') && <Field label="Job tags"><input className={inputCls} value={f.job_tags} onChange={(e) => setF({ ...f, job_tags: e.target.value })} data-testid="awx-launch-tags" /></Field>}
      {asked.some(([k]) => k === 'skip_tags') && <Field label="Skip tags"><input className={inputCls} value={f.skip_tags} onChange={(e) => setF({ ...f, skip_tags: e.target.value })} data-testid="awx-launch-skip-tags" /></Field>}
      {asked.some(([k]) => k === 'job_type') && (
        <Field label="Job type"><select className={inputCls} value={f.job_type} onChange={(e) => setF({ ...f, job_type: e.target.value })} data-testid="awx-launch-job-type"><option value="run">Run</option><option value="check">Check</option></select></Field>
      )}
      {asked.some(([k]) => k === 'diff_mode') && <Check label="Show changes (--diff)" checked={f.diff_mode} onChange={(v) => setF({ ...f, diff_mode: v })} testId="awx-launch-diff" />}
      {asked.some(([k]) => k === 'extra_vars') && <Field label="Extra variables"><textarea className={`${inputCls} font-mono h-20`} value={f.extra_vars} onChange={(e) => setF({ ...f, extra_vars: e.target.value })} data-testid="awx-launch-extra-vars" /></Field>}
      {questions.map((q) => (
        <Field key={q.variable} label={`${q.question_name || q.variable}${q.required ? ' *' : ''}`} hint={`variable: ${q.variable} · type: ${q.type || 'text'}`}>
          {q.type === 'multiplechoice' ? (
            <select className={inputCls} value={answers[q.variable] ?? ''} onChange={(e) => setAnswers({ ...answers, [q.variable]: e.target.value })} data-testid={`awx-survey-answer-${q.variable}`}>
              {(Array.isArray(q.choices) ? q.choices : String(q.choices || '').split('\n')).map((c) => <option key={c}>{c}</option>)}
            </select>
          ) : (
            <input className={inputCls} type={q.type === 'password' ? 'password' : 'text'} value={answers[q.variable] ?? ''}
              onChange={(e) => setAnswers({ ...answers, [q.variable]: e.target.value })} data-testid={`awx-survey-answer-${q.variable}`} />
          )}
        </Field>
      ))}
    </SimModal>
  )
}

function TemplatesView({ inv, run, busy, sessionId, onLaunched }) {
  const [edit, setEdit] = useState(null)
  const [launch, setLaunch] = useState(null)
  return (
    <div className="space-y-3" data-testid="awx-templates">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold">Job Templates</h2>
        <button type="button" className="awx-btn-launch flex items-center gap-1" onClick={() => setEdit({})} data-testid="awx-jt-create"><Plus size={14} /> Create template</button>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'playbook', label: 'Playbook', sortable: true },
        { key: 'inventory', label: 'Inventory', render: (t) => t.inventory || <span className="text-amber-700">missing</span> },
        { key: 'status', label: 'Last run', render: (t) => <SimStatusBadge status={t.status === 'never' ? 'disabled' : t.status} label={t.status} /> },
        { key: 'actions', label: '', render: (t) => (
          <div className="flex gap-1" onClick={(e) => e.stopPropagation()}>
            <button type="button" className="awx-btn-launch !text-xs min-h-[32px] inline-flex items-center gap-1" onClick={() => setLaunch(t)} aria-label={`Launch ${t.name}`} data-testid={`awx-jt-${t.id}-launch`}><Play size={12} /> Launch</button>
            <button type="button" className={btnGhost} onClick={() => setEdit(t)} aria-label={`Edit ${t.name}`} data-testid={`awx-jt-${t.id}-edit`}><Pencil size={12} /></button>
          </div>
        ) },
      ]} rows={inv.job_templates || []} searchKeys={['name', 'playbook']} />
      {edit && <TemplateModal jt={edit.id ? edit : null} inv={inv} onClose={() => setEdit(null)} run={run} sessionId={sessionId} busy={busy} />}
      {launch && <LaunchModal jt={launch} inv={inv} onClose={() => setLaunch(null)} run={run} sessionId={sessionId} busy={busy} onLaunched={onLaunched} />}
    </div>
  )
}

// ───────────────────────────── Jobs ─────────────────────────────

function RecapTable({ recap }) {
  const rows = Object.entries(recap || {})
  if (!rows.length) return <p className="text-xs text-slate-500" data-testid="awx-recap-empty">No hosts ran: the recap is empty.</p>
  return (
    <table className="w-full text-xs" data-testid="awx-recap">
      <thead><tr className="text-left uppercase text-slate-500"><th>Host</th><th>ok</th><th>changed</th><th>unreachable</th><th>failed</th><th>skipped</th></tr></thead>
      <tbody>
        {rows.map(([h, r]) => (
          <tr key={h} className="border-t border-slate-100" data-testid={`awx-recap-${h}`}>
            <td className="font-mono py-0.5">{h}</td><td>{r.ok}</td><td className="text-amber-700">{r.changed}</td>
            <td className={r.unreachable ? 'text-red-700 font-semibold' : ''}>{r.unreachable}</td><td className={r.failed ? 'text-red-700 font-semibold' : ''}>{r.failed}</td><td>{r.skipped}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function JobsView({ inv, run, busy, sessionId, selected, setSelected }) {
  const jobs = inv.jobs || []
  const job = jobs.find((j) => j.id === selected)
  return (
    <div className="space-y-3" data-testid="awx-jobs">
      <h2 className="text-lg font-semibold">Jobs</h2>
      <SimDataTable columns={[
        { key: 'id', label: 'ID', sortable: true },
        { key: 'name', label: 'Job', sortable: true },
        { key: 'status', label: 'Status', sortable: true, render: (r) => <SimStatusBadge status={r.status} /> },
        { key: 'mode', label: 'Mode', render: (r) => (r.check_mode ? 'check' : 'run') },
        { key: 'started', label: 'Started' },
      ]} rows={jobs} searchKeys={['name', 'status']} onRowClick={(j) => setSelected(j.id)} />
      {job && (
        <div className="awx-widget space-y-3" data-testid="awx-job-detail">
          <div className="flex justify-between items-center flex-wrap gap-2">
            <h3 className="font-semibold">{job.name} <span className="text-xs text-slate-400 font-mono">#{job.id}</span></h3>
            <div className="flex items-center gap-2">
              <SimStatusBadge status={job.status} />
              <button type="button" className="awx-btn-launch text-[11px] py-1 px-2 flex items-center gap-1" disabled={busy} data-testid="awx-job-relaunch"
                onClick={() => run(() => awxApi.relaunchJob(sessionId, job.id), 'Job relaunched').then((r) => { if (r?.job_id) setSelected(r.job_id) })}>
                <RefreshCw size={12} /> Relaunch
              </button>
            </div>
          </div>
          <dl className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
            {[['Playbook', job.playbook], ['Inventory', job.inventory], ['Project revision', job.project_revision || '—'], ['Limit', job.limit || '—'],
              ['Job tags', job.job_tags || '—'], ['Skip tags', job.skip_tags || '—'], ['Mode', `${job.check_mode ? 'check' : 'run'}${job.diff_mode ? ' + diff' : ''}`],
              ['Credential', job.machine_credential || '(none)'],
              ['Launched by', job.launched_by ? `${job.launched_by.type} ${job.launched_by.name}` : 'manual launch'],
              ['Extra variables', Object.keys(job.extra_vars || {}).length ? JSON.stringify(job.extra_vars) : '—'],
              ['Project updated on launch', job.updated_on_launch ? 'yes' : 'no']].map(([k, v]) => (
              <div key={k}><dt className="text-slate-500">{k}</dt><dd className="font-mono break-all">{v}</dd></div>
            ))}
          </dl>
          {(job.ignored_fields || []).length > 0 && (
            <div className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded px-2 py-1" data-testid="awx-job-ignored">
              Ignored at launch (the template does not prompt for them): {job.ignored_fields.join(', ')}
            </div>
          )}
          {['successful', 'failed'].includes(job.status) && <RecapTable recap={job.recap} />}
          <SimTerminalLog lines={job.stdout || []} title={`Output — ${job.name} (${job.status})`} />
        </div>
      )}
    </div>
  )
}

// ───────────────────────────── Dashboard ─────────────────────────────

function DashboardView({ inv, setNav }) {
  const cards = [['projects', 'Projects', (inv.projects || []).length], ['inventories', 'Inventories', (inv.inventories || []).length],
    ['hosts', 'Hosts', (inv.hosts || []).length], ['job-templates', 'Job templates', (inv.job_templates || []).length], ['jobs', 'Jobs', (inv.jobs || []).length]]
  return (
    <div className="space-y-3" data-testid="awx-dashboard">
      <h2 className="text-lg font-semibold">Dashboard</h2>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        {cards.map(([key, label, n]) => (
          <button key={key} type="button" className="awx-widget text-center hover:border-red-300" onClick={() => setNav(key)}>
            <div className="text-2xl font-bold text-[#EE0000]">{n}</div><div className="text-[10px] text-slate-500 uppercase mt-1">{label}</div>
          </button>
        ))}
      </div>
      <div className="awx-widget text-sm text-slate-600 flex items-center gap-1">
        <ChevronRight size={14} /> Work through the lab checklist on the right. Projects, Inventories, Credentials and Job Templates are the pages you will use.
      </div>
      <SimDataTable columns={[
        { key: 'id', label: 'Recent job' }, { key: 'name', label: 'Template' }, { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status} /> },
      ]} rows={(inv.jobs || []).slice(0, 5)} searchKeys={['name']} onRowClick={() => setNav('jobs')} />
    </div>
  )
}

export const GRADED_NAVS = ['dashboard', 'projects', 'inventories', 'hosts', 'credentials', 'job-templates', 'templates', 'jobs', 'schedules',
  'workflow-templates', 'notifications', 'users', 'teams', 'access', 'terminal']

export default function AwxGradedView({ nav, inv, run: baseRun, refresh, busy, sessionId, setNav }) {
  const [selectedJob, setSelectedJob] = useState(null)
  // A refused action (a failed project sync, a rejected launch) still changes controller state (status, last error), so reload it.
  const run = useCallback(async (fn, msg) => {
    const r = await baseRun(fn, msg)
    if (!r || r.ok === false) await refresh?.()
    return r
  }, [baseRun, refresh])
  const common = useMemo(() => ({ inv, run, busy, sessionId }), [inv, run, busy, sessionId])
  if (nav === 'projects') return <ProjectsView {...common} />
  if (nav === 'inventories') return <InventoriesView {...common} />
  if (nav === 'hosts') return <InventoriesView {...common} hostsOnly />
  if (nav === 'credentials') return <CredentialsView {...common} />
  if (nav === 'job-templates' || nav === 'templates') return <TemplatesView {...common} onLaunched={(id) => { setSelectedJob(id); setNav('jobs') }} />
  if (nav === 'jobs') return <JobsView {...common} selected={selectedJob} setSelected={setSelectedJob} />
  if (nav === 'schedules') return <SchedulesView {...common} />
  if (nav === 'workflow-templates') return <WorkflowsView {...common} />
  if (nav === 'notifications') return <NotificationsView {...common} />
  if (nav === 'users' || nav === 'teams' || nav === 'access') return <AccessView {...common} mode={nav} onLaunched={(id) => { setSelectedJob(id); setNav('jobs') }} />
  if (nav === 'terminal') return <TerminalView {...common} refresh={refresh} />
  return <DashboardView inv={inv} setNav={setNav} />
}
