import { useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { gcpApi } from '../../api/gcp'
import { SimDataTable, SimStatusBadge } from '../sim/shared'

/* Service configuration and diagnostics for Cloud SQL, Secret Manager, Cloud Run, Cloud Functions, Pub/Sub, GKE,
   Cloud Armor, Cloud Logging, VPC peering, subnets and snapshots. Every control sends the same engine action the gcloud
   command does, and every panel renders the state the grader reads (the server stays authoritative). Probes ("Test ...")
   run server-side and record evidence the Console shows right under the button. */

const inp = 'w-full mt-1 border border-slate-300 rounded px-2 py-1.5 text-sm bg-white text-slate-900'
const small = 'border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900'
const csv = (v) => (Array.isArray(v) ? v.join(',') : v || '')
const act = (sessionId, name, payload) => gcpApi.action(sessionId, name, payload)

export const SERVICE_ROLES = {
  run: ['roles/run.invoker', 'roles/run.admin'],
  function: ['roles/cloudfunctions.invoker'],
  secret: ['roles/secretmanager.secretAccessor', 'roles/secretmanager.admin'],
  topic: ['roles/pubsub.publisher', 'roles/pubsub.subscriber'],
}
export const PUBSUB_AGENT = 'serviceAccount:service-2471903@gcp-sa-pubsub.iam.gserviceaccount.com'

function Card({ title, sub, testId, children }) {
  return (
    <section className="gcp-panel space-y-3 mb-3" data-testid={testId} aria-label={title}>
      <div>
        <h3 className="font-semibold text-sm">{title}</h3>
        {sub && <div className="text-xs text-slate-500">{sub}</div>}
      </div>
      {children}
    </section>
  )
}

function Result({ res, label = 'Result' }) {
  if (!res) return null
  const bad = res.ok === false || res.status >= 400 || res.verdict === 'FAILED' || res.granted === false || res.allowed === false
  const text = res.error || res.message || ''
  return (
    <div className="text-sm" aria-label={label} role="status">
      <SimStatusBadge status={bad ? 'error' : 'success'} label={bad ? 'FAILED' : 'OK'} />
      <pre className="whitespace-pre-wrap text-xs mt-1 bg-slate-50 border rounded p-2 text-slate-800">{text}</pre>
    </div>
  )
}

/* A probe button: runs a server-side check and keeps its output visible. */
function useProbe(sessionId, run) {
  const [res, setRes] = useState(null)
  const go = async (name, payload) => {
    const out = await run(async () => {
      try { return await act(sessionId, name, payload) } catch (e) { return { ok: false, error: e?.response?.data?.error || 'Request failed' } }
    })
    setRes(out)
  }
  return [res, go]
}

/* IAM bindings on a resource: list, remove, add. `scope` fields are merged into every payload. */
function Bindings({ rows, roles, action, scope, sessionId, busy, run, name, memberHint = 'serviceAccount:name@project.iam.gserviceaccount.com' }) {
  const [member, setMember] = useState('')
  const [role, setRole] = useState(roles[0])
  return (
    <div className="space-y-2">
      <SimDataTable columns={[
        { key: 'member', label: 'Principal' }, { key: 'role', label: 'Role' },
        { key: 'x', label: '', render: (r) => (
          <button type="button" className="gcp-btn-sm gcp-btn-outline" aria-label={`Remove ${r.member} ${r.role} from ${name}`} disabled={busy}
            onClick={() => run(() => act(sessionId, action, { ...scope, member: r.member, role: r.role, op: 'remove' }), 'Permission removed')}><Trash2 size={11} /> Remove</button>) },
      ]} searchKeys={['member', 'role']} rows={(rows || []).map((x, i) => ({ ...x, id: `${x.member}-${x.role}-${i}` }))} pageSize={5} emptyMessage="No resource-level permissions" />
      <div className="flex gap-2 flex-wrap items-end">
        <input aria-label={`Principal for ${name}`} className={`${small} flex-1 min-w-[220px]`} placeholder={memberHint} value={member} onChange={(e) => setMember(e.target.value)} />
        <select aria-label={`Role for ${name}`} className={small} value={role} onChange={(e) => setRole(e.target.value)}>
          {roles.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <button type="button" className="gcp-btn-sm" disabled={busy || !member.trim()} aria-label={`Grant access on ${name}`}
          onClick={() => { run(() => act(sessionId, action, { ...scope, member: member.trim(), role, op: 'add' }), 'Access granted'); setMember('') }}><Plus size={11} /> Grant access</button>
      </div>
    </div>
  )
}

/* ── Cloud SQL ─────────────────────────────────────────────────────────── */
function SqlCard({ db, st, sessionId, busy, run }) {
  const [nets, setNets] = useState(null)
  const [cfg, setCfg] = useState(null)
  const [src, setSrc] = useState('ip')
  const [ip, setIp] = useState(st.client_ip || '203.0.113.25')
  const [vm, setVm] = useState((st.instances || [])[0]?.name || '')
  const [res, probe] = useProbe(sessionId, run)
  const b = db.backups || {}
  const c = cfg || { backup: !!b.enabled, pitr: !!b.pitr, retained: b.retained, avail: db.availability, size: db.storage_gb, auto: !!db.auto_resize }
  const full = db.storage_used_gb >= db.storage_gb
  return (
    <Card title={`${db.name}`} testId={`gcp-sql-${db.name}`}
      sub={`${db.database_version} · ${db.tier} · ${db.availability === 'REGIONAL' ? 'High availability' : 'Single zone'} · public IP ${db.public_ip_enabled ? db.ip : 'off'} · private IP ${db.private_ip || 'none'}`}>
      <div className="flex gap-2 items-center text-sm flex-wrap">
        <SimStatusBadge status={db.state === 'RUNNABLE' ? 'success' : 'warning'} label={db.state} />
        <span>Storage {db.storage_used_gb} / {db.storage_gb} GB</span>
        {full && <SimStatusBadge status="error" label="Storage full: writes fail" />}
      </div>
      <div>
        <h4 className="text-sm font-semibold">Connections: authorized networks</h4>
        <div className="flex gap-2 items-end flex-wrap">
          <label className="text-sm flex-1 min-w-[260px]">Authorized networks (comma separated CIDRs)
            <input aria-label={`Authorized networks of ${db.name}`} className={inp} placeholder="203.0.113.0/24,34.72.1.10/32"
              value={nets ?? (db.authorized_networks || []).map((a) => a.value).join(',')} onChange={(e) => setNets(e.target.value)} />
          </label>
          <button type="button" className="gcp-btn-sm" disabled={busy || nets === null} aria-label={`Save authorized networks of ${db.name}`}
            onClick={() => { run(() => act(sessionId, 'sql_set_networks', { name: db.name, networks: nets }), 'Authorized networks saved'); setNets(null) }}>Save networks</button>
        </div>
      </div>
      <div>
        <h4 className="text-sm font-semibold">Backups, availability and storage</h4>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" aria-label="Automated backups" checked={c.backup} onChange={(e) => setCfg({ ...c, backup: e.target.checked })} /> Automated backups</label>
          <label className="flex items-center gap-2"><input type="checkbox" aria-label="Point-in-time recovery" checked={c.pitr} onChange={(e) => setCfg({ ...c, pitr: e.target.checked })} /> Point-in-time recovery</label>
          <label className="flex items-center gap-2"><input type="checkbox" aria-label="Automatic storage increase" checked={c.auto} onChange={(e) => setCfg({ ...c, auto: e.target.checked })} /> Automatic storage increase</label>
          <label>Retained backups<input aria-label="Retained backups" type="number" className={inp} value={c.retained} onChange={(e) => setCfg({ ...c, retained: e.target.value })} /></label>
          <label>Availability
            <select aria-label="Availability" className={inp} value={c.avail} onChange={(e) => setCfg({ ...c, avail: e.target.value })}>
              <option value="ZONAL">Single zone</option><option value="REGIONAL">High availability (regional)</option>
            </select>
          </label>
          <label>Storage capacity (GB)<input aria-label="Storage capacity" type="number" className={inp} value={c.size} onChange={(e) => setCfg({ ...c, size: e.target.value })} /></label>
        </div>
        <div className="flex gap-2 mt-2 flex-wrap">
          <button type="button" className="gcp-btn-primary" disabled={busy || !cfg} aria-label={`Save settings of ${db.name}`}
            onClick={() => { run(() => act(sessionId, 'sql_update', { name: db.name, backup_enabled: c.backup, pitr: c.pitr, retained_backups: Number(c.retained), availability: c.avail, storage_gb: Number(c.size), auto_resize: c.auto }), 'Instance updated'); setCfg(null) }}>Save settings</button>
          <button type="button" className="gcp-btn-sm" disabled={busy} aria-label={`Create backup of ${db.name}`}
            onClick={() => run(() => act(sessionId, 'sql_backup', { name: db.name }), 'Backup created')}>Create on-demand backup</button>
        </div>
        {(db.backup_runs || []).length > 0 && (
          <ul className="text-xs mt-2 list-disc ml-5">{db.backup_runs.map((r) => <li key={r.id}>Backup {r.id}: {r.type}, {r.status}</li>)}</ul>
        )}
      </div>
      <div>
        <h4 className="text-sm font-semibold">Test connection</h4>
        <div className="flex gap-2 items-end flex-wrap">
          <label className="text-sm">From
            <select aria-label="Connection source" className={inp} value={src} onChange={(e) => setSrc(e.target.value)}>
              <option value="ip">IP address</option><option value="vm">VM instance</option>
            </select>
          </label>
          {src === 'ip'
            ? <label className="text-sm">Source IP<input aria-label="Source IP address" className={inp} value={ip} onChange={(e) => setIp(e.target.value)} /></label>
            : (
              <label className="text-sm">VM
                <select aria-label="Source VM" className={inp} value={vm} onChange={(e) => setVm(e.target.value)}>
                  {(st.instances || []).map((i) => <option key={i.name} value={i.name}>{i.name}</option>)}
                </select>
              </label>
            )}
          <button type="button" className="gcp-btn-primary" disabled={busy} aria-label={`Test connection to ${db.name}`}
            onClick={() => probe('sql_probe', src === 'ip' ? { name: db.name, source_ip: ip } : { name: db.name, source_vm: vm })}>Test connection</button>
        </div>
        <Result res={res} label={`Connection test result for ${db.name}`} />
      </div>
    </Card>
  )
}

export function SqlOps({ st, sessionId, busy, run }) {
  return <div className="mt-4">{(st.cloud_sql_instances || []).map((db) => <SqlCard key={db.name} db={db} st={st} sessionId={sessionId} busy={busy} run={run} />)}</div>
}

/* ── Secret Manager ────────────────────────────────────────────────────── */
function SecretCard({ sec, sessionId, busy, run }) {
  const [who, setWho] = useState('')
  const [ver, setVer] = useState('latest')
  const [res, probe] = useProbe(sessionId, run)
  return (
    <Card title={sec.name} testId={`gcp-secret-${sec.name}`} sub="Versions, permissions and an access test">
      <SimDataTable columns={[
        { key: 'version', label: 'Version' }, { key: 'state', label: 'State', render: (v) => <SimStatusBadge status={v.state === 'ENABLED' ? 'success' : 'warning'} label={v.state} /> },
        { key: 'created', label: 'Created' },
        { key: 'x', label: '', render: (v) => (
          <div className="flex gap-1">
            {v.state !== 'ENABLED' && v.state !== 'DESTROYED' && <button type="button" className="gcp-btn-sm" aria-label={`Enable version ${v.version} of ${sec.name}`} disabled={busy} onClick={() => run(() => act(sessionId, 'secret_version', { secret: sec.name, version: v.version, op: 'enable' }), 'Version enabled')}>Enable</button>}
            {v.state === 'ENABLED' && <button type="button" className="gcp-btn-sm" aria-label={`Disable version ${v.version} of ${sec.name}`} disabled={busy} onClick={() => run(() => act(sessionId, 'secret_version', { secret: sec.name, version: v.version, op: 'disable' }), 'Version disabled')}>Disable</button>}
            {v.state !== 'DESTROYED' && <button type="button" className="gcp-btn-sm gcp-btn-outline" aria-label={`Destroy version ${v.version} of ${sec.name}`} disabled={busy} onClick={() => { if (window.confirm(`Destroy version ${v.version}? This cannot be undone.`)) run(() => act(sessionId, 'secret_version', { secret: sec.name, version: v.version, op: 'destroy' }), 'Version destroyed') }}>Destroy</button>}
          </div>) },
      ]} searchKeys={['version', 'state']} rows={(sec.versions || []).map((v) => ({ ...v, id: v.version }))} />
      <Bindings rows={sec.iam} roles={SERVICE_ROLES.secret} action="secret_iam" scope={{ secret: sec.name }} sessionId={sessionId} busy={busy} run={run} name={sec.name} />
      <div className="flex gap-2 items-end flex-wrap">
        <label className="text-sm flex-1 min-w-[220px]">Access as principal
          <input aria-label={`Access ${sec.name} as`} className={inp} placeholder="serviceAccount:app-runner@..." value={who} onChange={(e) => setWho(e.target.value)} />
        </label>
        <label className="text-sm">Version<input aria-label={`Version of ${sec.name}`} className={inp} value={ver} onChange={(e) => setVer(e.target.value)} /></label>
        <button type="button" className="gcp-btn-primary" disabled={busy} aria-label={`Access ${sec.name}`}
          onClick={() => probe('secret_access', { secret: sec.name, version: ver, ...(who.trim() ? { as_member: who.trim() } : {}) })}>Access version</button>
      </div>
      <Result res={res} label={`Access result for ${sec.name}`} />
    </Card>
  )
}

export function SecretOps({ st, sessionId, busy, run }) {
  return <div className="mt-4">{(st.secrets || []).map((s) => <SecretCard key={s.name} sec={s} sessionId={sessionId} busy={busy} run={run} />)}</div>
}

/* ── Cloud Run ─────────────────────────────────────────────────────────── */
function RunCard({ svc, sessionId, busy, run }) {
  const [split, setSplit] = useState(null)
  const [cfg, setCfg] = useState(null)
  const [caller, setCaller] = useState('anonymous')
  const [res, probe] = useProbe(sessionId, run)
  const revs = svc.revisions || []
  const pct = split || Object.fromEntries(revs.map((r) => [r.name, r.traffic_pct || 0]))
  const total = Object.values(pct).reduce((a, b) => a + Number(b || 0), 0)
  const c = cfg || { port: svc.container_port, mem: svc.memory_mb, ingress: svc.ingress, env: '' }
  const publicInvoker = (svc.iam || []).some((b) => b.member === 'allUsers' && b.role === 'roles/run.invoker')
  return (
    <Card title={svc.name} testId={`gcp-run-${svc.name}`} sub={`${svc.url} · ingress ${svc.ingress} · ${publicInvoker ? 'allows unauthenticated invocations' : 'requires authentication'}`}>
      <h4 className="text-sm font-semibold">Revisions and traffic</h4>
      <table className="text-sm w-full">
        <thead><tr className="text-left text-xs text-slate-500"><th>Revision</th><th>Image</th><th>Port</th><th>Memory</th><th>Traffic %</th></tr></thead>
        <tbody>
          {revs.map((r) => (
            <tr key={r.name}>
              <td>{r.name}</td><td className="text-xs">{r.image}</td><td>{r.container_port}</td><td>{r.memory_mb} MiB</td>
              <td><input aria-label={`Traffic % for ${r.name}`} type="number" min="0" max="100" className={`${small} w-20`} value={pct[r.name] ?? 0} onChange={(e) => setSplit({ ...pct, [r.name]: e.target.value })} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex gap-2 items-center flex-wrap">
        <button type="button" className="gcp-btn-sm" disabled={busy || !split || total !== 100} aria-label={`Apply traffic split of ${svc.name}`}
          onClick={() => { run(() => act(sessionId, 'run_set_traffic', { name: svc.name, traffic: Object.entries(pct).map(([revision, percent]) => ({ revision, percent: Number(percent) })) }), 'Traffic updated'); setSplit(null) }}>Apply traffic</button>
        <button type="button" className="gcp-btn-sm" disabled={busy} aria-label={`Send all traffic of ${svc.name} to the latest revision`}
          onClick={() => run(() => act(sessionId, 'run_set_traffic', { name: svc.name, traffic: [{ latest: true, percent: 100 }] }), 'Traffic updated')}>100% to latest</button>
        {split && total !== 100 && <span className="text-xs text-red-700">Percentages add up to {total}, they must add up to 100</span>}
      </div>
      <h4 className="text-sm font-semibold">Edit and deploy new revision</h4>
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-2 text-sm">
        <label>Container port<input aria-label={`Container port of ${svc.name}`} type="number" className={inp} value={c.port} onChange={(e) => setCfg({ ...c, port: e.target.value })} /></label>
        <label>Memory (MiB)<input aria-label={`Memory of ${svc.name}`} type="number" className={inp} value={c.mem} onChange={(e) => setCfg({ ...c, mem: e.target.value })} /></label>
        <label>Ingress
          <select aria-label={`Ingress of ${svc.name}`} className={inp} value={c.ingress} onChange={(e) => setCfg({ ...c, ingress: e.target.value })}>
            <option value="all">All</option><option value="internal-and-cloud-load-balancing">Internal and Cloud Load Balancing</option><option value="internal">Internal</option>
          </select>
        </label>
        <label>Env vars (K=V, ...)<input aria-label={`Environment variables of ${svc.name}`} className={inp} value={c.env} onChange={(e) => setCfg({ ...c, env: e.target.value })} /></label>
      </div>
      <button type="button" className="gcp-btn-primary" disabled={busy || !cfg} aria-label={`Deploy new revision of ${svc.name}`}
        onClick={() => { run(() => act(sessionId, 'run_update', { name: svc.name, container_port: Number(c.port), memory_mb: Number(c.mem), ingress: c.ingress, ...(c.env ? { env: c.env } : {}) }), 'New revision deployed'); setCfg(null) }}>Deploy</button>
      <h4 className="text-sm font-semibold">Permissions</h4>
      <Bindings rows={svc.iam} roles={SERVICE_ROLES.run} action="run_iam" scope={{ name: svc.name }} sessionId={sessionId} busy={busy} run={run} name={svc.name} memberHint="allUsers or user:name@example.com" />
      <div className="flex gap-2 items-end flex-wrap">
        <label className="text-sm">Test request as
          <select aria-label={`Caller for ${svc.name}`} className={inp} value={caller} onChange={(e) => setCaller(e.target.value)}>
            <option value="anonymous">Anonymous (the internet)</option><option value={`user:${'admin@fixitlab.io'}`}>Signed-in project admin</option>
          </select>
        </label>
        <button type="button" className="gcp-btn-primary" disabled={busy} aria-label={`Send test request to ${svc.name}`}
          onClick={() => probe('run_probe', { name: svc.name, as_member: caller })}>Send test request</button>
      </div>
      <Result res={res} label={`Test request result for ${svc.name}`} />
    </Card>
  )
}

export function RunOps({ st, sessionId, busy, run }) {
  return <div className="mt-4">{(st.cloud_run_services || []).map((s) => <RunCard key={s.name} svc={s} sessionId={sessionId} busy={busy} run={run} />)}</div>
}

/* ── Cloud Functions + Serverless VPC Access ───────────────────────────── */
function FnCard({ fn, st, sessionId, busy, run }) {
  const [cfg, setCfg] = useState(null)
  const [res, probe] = useProbe(sessionId, run)
  const c = cfg || { env: '', mem: fn.memory_mb, timeout: fn.timeout_s, conn: fn.vpc_connector || '' }
  const envText = Object.entries(fn.env || {}).map(([k, v]) => `${k}=${v}`).join(', ')
  return (
    <Card title={fn.name} testId={`gcp-fn-${fn.name}`} sub={`${fn.runtime} · ${fn.memory_mb} MiB · timeout ${fn.timeout_s}s · connector ${fn.vpc_connector || 'none'}`}>
      <div className="text-xs">Environment variables: {envText || 'none set'}</div>
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-2 text-sm">
        <label>Add or update env vars (K=V, ...)<input aria-label={`Environment variables of ${fn.name}`} className={inp} placeholder="DB_HOST=10.0.0.5,DB_USER=app" value={c.env} onChange={(e) => setCfg({ ...c, env: e.target.value })} /></label>
        <label>Memory (MiB)
          <select aria-label={`Memory of ${fn.name}`} className={inp} value={c.mem} onChange={(e) => setCfg({ ...c, mem: e.target.value })}>
            {[128, 256, 512, 1024, 2048, 4096, 8192].map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </label>
        <label>Timeout (s)<input aria-label={`Timeout of ${fn.name}`} type="number" className={inp} value={c.timeout} onChange={(e) => setCfg({ ...c, timeout: e.target.value })} /></label>
        <label>VPC connector
          <select aria-label={`VPC connector of ${fn.name}`} className={inp} value={c.conn} onChange={(e) => setCfg({ ...c, conn: e.target.value })}>
            <option value="">None</option>
            {(st.vpc_connectors || []).map((v) => <option key={v.name} value={v.name}>{v.name} ({v.network})</option>)}
          </select>
        </label>
      </div>
      <button type="button" className="gcp-btn-primary" disabled={busy || !cfg} aria-label={`Deploy ${fn.name}`}
        onClick={() => { run(() => act(sessionId, 'function_update', { name: fn.name, ...(c.env ? { env: c.env } : {}), memory_mb: Number(c.mem), timeout_s: Number(c.timeout), ...(c.conn ? { vpc_connector: c.conn } : { clear_vpc_connector: true }) }), 'Function deployed'); setCfg(null) }}>Deploy</button>
      <h4 className="text-sm font-semibold">Permissions</h4>
      <Bindings rows={fn.iam} roles={SERVICE_ROLES.function} action="function_iam" scope={{ name: fn.name }} sessionId={sessionId} busy={busy} run={run} name={fn.name} memberHint="allUsers or user:name@example.com" />
      <button type="button" className="gcp-btn-primary" disabled={busy} aria-label={`Test function ${fn.name}`} onClick={() => probe('function_probe', { name: fn.name })}>Test function</button>
      <Result res={res} label={`Test result for ${fn.name}`} />
    </Card>
  )
}

function ConnectorCard({ st, sessionId, busy, run }) {
  const [f, setF] = useState({ name: '', network: 'vpc-prod', ip_range: '10.8.0.0/28' })
  return (
    <Card title="Serverless VPC Access connectors" testId="gcp-vpc-connectors" sub="Lets Cloud Functions and Cloud Run reach private IPs in a VPC. Needs an unused /28 range.">
      <SimDataTable columns={[{ key: 'name', label: 'Name' }, { key: 'network', label: 'Network' }, { key: 'ip_range', label: 'IP range' }, { key: 'state', label: 'State' }]}
        searchKeys={['name']} rows={(st.vpc_connectors || []).map((v) => ({ ...v, id: v.name }))} emptyMessage="No connectors" />
      <div className="flex gap-2 items-end flex-wrap">
        <label className="text-sm">Name<input aria-label="Connector name" className={inp} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label className="text-sm">Network
          <select aria-label="Connector network" className={inp} value={f.network} onChange={(e) => setF({ ...f, network: e.target.value })}>
            {(st.networks || []).map((n) => <option key={n.name} value={n.name}>{n.name}</option>)}
          </select>
        </label>
        <label className="text-sm">IP range<input aria-label="Connector IP range" className={inp} value={f.ip_range} onChange={(e) => setF({ ...f, ip_range: e.target.value })} /></label>
        <button type="button" className="gcp-btn-primary" disabled={busy || !f.name.trim()} onClick={() => run(() => act(sessionId, 'create_vpc_connector', f), 'Connector created')}>Create connector</button>
      </div>
    </Card>
  )
}

export function FunctionOps({ st, sessionId, busy, run }) {
  return (
    <div className="mt-4">
      {(st.cloud_functions || []).map((f) => <FnCard key={f.name} fn={f} st={st} sessionId={sessionId} busy={busy} run={run} />)}
      <ConnectorCard st={st} sessionId={sessionId} busy={busy} run={run} />
    </div>
  )
}

/* ── Pub/Sub ───────────────────────────────────────────────────────────── */
function SubCard({ topic, sub, st, sessionId, busy, run }) {
  const [cfg, setCfg] = useState(null)
  const [res, probe] = useProbe(sessionId, run)
  const dl = sub.dead_letter || {}
  const c = cfg || { ack: sub.ack_deadline_s, dl: dl.topic || '', max: dl.max_attempts || 5 }
  return (
    <Card title={`Subscription ${sub.name}`} testId={`gcp-sub-${sub.name}`} sub={`topic ${topic.name} · ${sub.type} · ${sub.undelivered} undelivered`}>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-sm">
        <label>Acknowledgement deadline (s)<input aria-label={`Ack deadline of ${sub.name}`} type="number" className={inp} value={c.ack} onChange={(e) => setCfg({ ...c, ack: e.target.value })} /></label>
        <label>Dead-letter topic
          <select aria-label={`Dead-letter topic of ${sub.name}`} className={inp} value={c.dl} onChange={(e) => setCfg({ ...c, dl: e.target.value })}>
            <option value="">None</option>
            {(st.pubsub_topics || []).filter((t) => t.name !== topic.name).map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
          </select>
        </label>
        <label>Maximum delivery attempts<input aria-label={`Maximum delivery attempts of ${sub.name}`} type="number" className={inp} value={c.max} onChange={(e) => setCfg({ ...c, max: e.target.value })} /></label>
      </div>
      <div className="text-xs text-slate-600">Dead lettering publishes through the Pub/Sub service agent <code>{PUBSUB_AGENT}</code>: it needs roles/pubsub.publisher on the dead-letter topic and roles/pubsub.subscriber on this subscription.</div>
      <button type="button" className="gcp-btn-primary" disabled={busy || !cfg} aria-label={`Save subscription ${sub.name}`}
        onClick={() => { run(() => act(sessionId, 'pubsub_update_sub', { topic: topic.name, subscription: sub.name, ack_deadline_s: Number(c.ack), dead_letter_topic: c.dl, ...(c.dl ? { max_attempts: Number(c.max) } : {}) }), 'Subscription updated'); setCfg(null) }}>Save subscription</button>
      <h4 className="text-sm font-semibold">Subscription permissions</h4>
      <Bindings rows={sub.iam} roles={SERVICE_ROLES.topic} action="pubsub_iam" scope={{ topic: topic.name, subscription: sub.name, scope: 'subscription' }} sessionId={sessionId} busy={busy} run={run} name={sub.name} />
      <button type="button" className="gcp-btn-primary" disabled={busy} aria-label={`Check health of ${sub.name}`} onClick={() => probe('pubsub_probe', { topic: topic.name, subscription: sub.name })}>Check subscription health</button>
      <Result res={res} label={`Health result for ${sub.name}`} />
    </Card>
  )
}

export function PubsubOps({ st, sessionId, busy, run }) {
  return (
    <div className="mt-4">
      {(st.pubsub_topics || []).map((t) => (
        <div key={t.name}>
          <Card title={`Topic ${t.name} permissions`} testId={`gcp-topic-${t.name}`}>
            <Bindings rows={t.iam} roles={SERVICE_ROLES.topic} action="pubsub_iam" scope={{ topic: t.name, scope: 'topic' }} sessionId={sessionId} busy={busy} run={run} name={`topic ${t.name}`} />
          </Card>
          {(t.subscriptions || []).map((s) => <SubCard key={s.name} topic={t} sub={s} st={st} sessionId={sessionId} busy={busy} run={run} />)}
        </div>
      ))}
    </div>
  )
}

/* ── GKE ───────────────────────────────────────────────────────────────── */
function GkeCard({ cl, sessionId, busy, run }) {
  const [pool, setPool] = useState({})
  const [nets, setNets] = useState(null)
  const [cmd, setCmd] = useState('get pods')
  const [res, probe] = useProbe(sessionId, run)
  const m = cl.master_authorized_networks || {}
  const [mEnabled, setMEnabled] = useState(null)
  const sched = cl.schedule || {}
  return (
    <Card title={`Cluster ${cl.name}`} testId={`gcp-gke-${cl.name}`} sub={`control plane ${cl.version} · endpoint ${cl.endpoint} · ${sched.nodes ?? '?'} node(s)`}>
      {(cl.workloads || []).length > 0 && (
        <div className="text-sm">
          <h4 className="font-semibold">Workloads</h4>
          <div>{(cl.workloads || []).map((w) => `${w.name}: ${w.replicas} x ${w.cpu_m}m CPU`).join(' · ')}</div>
          <div className="mt-1"><SimStatusBadge status={sched.pending ? 'error' : 'success'} label={`${sched.running ?? 0} running, ${sched.pending ?? 0} pending`} /></div>
        </div>
      )}
      <h4 className="text-sm font-semibold">Node pools</h4>
      {(cl.node_pools || []).map((p) => {
        const c = pool[p.name] || { count: p.node_count, auto: !!p.autoscaling?.enabled, min: p.autoscaling?.min, max: p.autoscaling?.max, version: p.version }
        const set = (patch) => setPool({ ...pool, [p.name]: { ...c, ...patch } })
        return (
          <div key={p.name} className="border rounded p-2 space-y-2" data-testid={`gcp-pool-${p.name}`}>
            <div className="text-sm font-medium">{p.name} <span className="text-xs text-slate-500">{p.machine_type} · version {p.version}</span></div>
            <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 text-sm items-end">
              <label>Nodes<input aria-label={`Nodes of ${p.name}`} type="number" className={inp} value={c.count} onChange={(e) => set({ count: e.target.value })} /></label>
              <label className="flex items-center gap-2"><input type="checkbox" aria-label={`Autoscaling of ${p.name}`} checked={c.auto} onChange={(e) => set({ auto: e.target.checked })} /> Autoscaling</label>
              <label>Min<input aria-label={`Min nodes of ${p.name}`} type="number" className={inp} value={c.min} onChange={(e) => set({ min: e.target.value })} /></label>
              <label>Max<input aria-label={`Max nodes of ${p.name}`} type="number" className={inp} value={c.max} onChange={(e) => set({ max: e.target.value })} /></label>
              <label>Node version<input aria-label={`Node version of ${p.name}`} className={inp} value={c.version} onChange={(e) => set({ version: e.target.value })} /></label>
              <button type="button" className="gcp-btn-primary" disabled={busy || !pool[p.name]} aria-label={`Save node pool ${p.name}`}
                onClick={() => { run(() => act(sessionId, 'gke_update_pool', { cluster: cl.name, pool: p.name, node_count: Number(c.count), autoscale: c.auto, min: Number(c.min), max: Number(c.max), ...(c.version !== p.version ? { version: c.version } : {}) }), 'Node pool updated'); setPool({ ...pool, [p.name]: undefined }) }}>Save node pool</button>
            </div>
          </div>
        )
      })}
      <h4 className="text-sm font-semibold">Control plane authorized networks</h4>
      <div className="flex gap-2 items-end flex-wrap">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" aria-label={`Authorized networks enabled on ${cl.name}`} checked={mEnabled ?? !!m.enabled} onChange={(e) => setMEnabled(e.target.checked)} /> Enable control plane authorized networks</label>
        <label className="text-sm flex-1 min-w-[260px]">Authorized networks (comma separated CIDRs)
          <input aria-label={`Authorized networks of ${cl.name}`} className={inp} value={nets ?? csv(m.cidrs)} onChange={(e) => setNets(e.target.value)} />
        </label>
        <button type="button" className="gcp-btn-sm" disabled={busy || (nets === null && mEnabled === null)} aria-label={`Save authorized networks of ${cl.name}`}
          onClick={() => { run(() => act(sessionId, 'gke_master_networks', { cluster: cl.name, enabled: mEnabled ?? !!m.enabled, cidrs: nets ?? csv(m.cidrs) }), 'Authorized networks saved'); setNets(null); setMEnabled(null) }}>Save</button>
      </div>
      <h4 className="text-sm font-semibold">kubectl from the office network</h4>
      <div className="flex gap-2 items-end flex-wrap">
        <select aria-label={`kubectl command for ${cl.name}`} className={small} value={cmd} onChange={(e) => setCmd(e.target.value)}>
          <option value="get pods">kubectl get pods</option><option value="get nodes">kubectl get nodes</option><option value="cluster-info">kubectl cluster-info</option>
        </select>
        <button type="button" className="gcp-btn-primary" disabled={busy} aria-label={`Run kubectl on ${cl.name}`} onClick={() => probe('gke_kubectl', { cluster: cl.name, command: cmd })}>Run</button>
      </div>
      <Result res={res} label={`kubectl output for ${cl.name}`} />
    </Card>
  )
}

export function GkeOps({ st, sessionId, busy, run }) {
  return <div className="mt-4">{(st.gke_clusters || []).map((c) => <GkeCard key={c.name} cl={c} sessionId={sessionId} busy={busy} run={run} />)}</div>
}

/* ── Cloud Armor ───────────────────────────────────────────────────────── */
function ArmorCard({ pol, sessionId, busy, run }) {
  const [f, setF] = useState({ priority: '', action: 'allow', ranges: '' })
  const [ip, setIp] = useState('203.0.113.25')
  const [attack, setAttack] = useState(false)
  const [res, probe] = useProbe(sessionId, run)
  return (
    <Card title={`Policy ${pol.name}`} testId={`gcp-armor-${pol.name}`} sub={`attached to: ${(pol.attached_to || []).join(', ') || 'nothing'} · rules are evaluated from the lowest priority number`}>
      <SimDataTable columns={[
        { key: 'priority', label: 'Priority' }, { key: 'action', label: 'Action' }, { key: 'match', label: 'Match' }, { key: 'description', label: 'Description' },
        { key: 'x', label: '', render: (r) => r.priority === 2147483647 ? null : (
          <button type="button" className="gcp-btn-sm gcp-btn-outline" aria-label={`Delete rule ${r.priority} of ${pol.name}`} disabled={busy}
            onClick={() => run(() => act(sessionId, 'armor_delete_rule', { policy: pol.name, priority: r.priority }), 'Rule deleted')}><Trash2 size={11} /> Delete</button>) },
      ]} searchKeys={['match', 'action']} rows={(pol.rules || []).map((r) => ({ ...r, id: String(r.priority) }))} />
      <h4 className="text-sm font-semibold">Add rule</h4>
      <div className="flex gap-2 items-end flex-wrap">
        <label className="text-sm">Priority<input aria-label={`New rule priority for ${pol.name}`} type="number" className={`${inp} w-28`} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} /></label>
        <label className="text-sm">Action
          <select aria-label={`New rule action for ${pol.name}`} className={inp} value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })}>
            <option value="allow">allow</option><option value="deny(403)">deny(403)</option><option value="deny(404)">deny(404)</option><option value="deny(502)">deny(502)</option>
          </select>
        </label>
        <label className="text-sm flex-1 min-w-[220px]">Source IP ranges<input aria-label={`New rule source ranges for ${pol.name}`} className={inp} placeholder="203.0.113.0/24" value={f.ranges} onChange={(e) => setF({ ...f, ranges: e.target.value })} /></label>
        <button type="button" className="gcp-btn-primary" disabled={busy || !f.priority || !f.ranges} aria-label={`Add rule to ${pol.name}`}
          onClick={() => run(() => act(sessionId, 'armor_add_rule', { policy: pol.name, priority: Number(f.priority), action: f.action, src_ranges: f.ranges }), 'Rule added')}>Add rule</button>
      </div>
      <h4 className="text-sm font-semibold">Test a request</h4>
      <div className="flex gap-2 items-end flex-wrap">
        <label className="text-sm">Client IP<input aria-label={`Client IP for ${pol.name}`} className={inp} value={ip} onChange={(e) => setIp(e.target.value)} /></label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" aria-label={`SQL injection payload for ${pol.name}`} checked={attack} onChange={(e) => setAttack(e.target.checked)} /> SQL injection payload</label>
        <button type="button" className="gcp-btn-primary" disabled={busy} aria-label={`Test request through ${pol.name}`} onClick={() => probe('armor_probe', { policy: pol.name, ip, attack })}>Test request</button>
      </div>
      <Result res={res} label={`Test result for ${pol.name}`} />
    </Card>
  )
}

export function ArmorOps({ st, sessionId, busy, run }) {
  return <div className="mt-4">{(st.armor_policies || []).map((p) => <ArmorCard key={p.name} pol={p} sessionId={sessionId} busy={busy} run={run} />)}</div>
}

/* ── Logs Router: sinks, exclusions, test entry ────────────────────────── */
export function LogsRouter({ st, sessionId, busy, run }) {
  const [sev, setSev] = useState('ERROR')
  const [exFilter, setExFilter] = useState({})
  const [newEx, setNewEx] = useState({ name: '', filter: '' })
  const [res, probe] = useProbe(sessionId, run)
  const sinks = st.log_sinks || []
  const excl = st.log_exclusions || []
  return (
    <div className="space-y-3 mt-5" data-testid="gcp-logs-router">
      <h2 className="text-lg font-semibold">Logs Router</h2>
      <Card title="Sinks" sub="_Default stores logs in Cloud Logging; other sinks export matching entries. A sink writes with its own writer identity, which needs access to the destination.">
        <SimDataTable columns={[
          { key: 'name', label: 'Sink' }, { key: 'destination', label: 'Destination' }, { key: 'filter', label: 'Inclusion filter' },
          { key: 'writer_identity', label: 'Writer identity' },
          { key: 'disabled', label: 'State', render: (s) => <SimStatusBadge status={s.disabled ? 'warning' : 'success'} label={s.disabled ? 'Disabled' : 'Enabled'} /> },
          { key: 'x', label: '', render: (s) => (
            <button type="button" className="gcp-btn-sm" aria-label={`${s.disabled ? 'Enable' : 'Disable'} sink ${s.name}`} disabled={busy}
              onClick={() => run(() => act(sessionId, 'log_sink_update', { name: s.name, disabled: !s.disabled }), 'Sink updated')}>{s.disabled ? 'Enable' : 'Disable'}</button>) },
        ]} searchKeys={['name', 'destination']} rows={sinks.map((s) => ({ ...s, id: s.name }))} emptyMessage="No export sinks" />
      </Card>
      <Card title="_Default sink exclusions" sub="Entries matching an enabled exclusion are dropped before storage. Filter syntax here: severity>=ERROR, severity<=INFO, severity=DEBUG.">
        <SimDataTable columns={[
          { key: 'name', label: 'Exclusion' },
          { key: 'filter', label: 'Filter', render: (e) => (
            <input aria-label={`Filter of exclusion ${e.name}`} className={`${small} w-56`} value={exFilter[e.name] ?? e.filter} onChange={(ev) => setExFilter({ ...exFilter, [e.name]: ev.target.value })} />) },
          { key: 'x', label: '', render: (e) => (
            <div className="flex gap-1">
              <button type="button" className="gcp-btn-sm" aria-label={`Save exclusion ${e.name}`} disabled={busy || exFilter[e.name] === undefined}
                onClick={() => { run(() => act(sessionId, 'log_exclusion_update', { name: e.name, filter: exFilter[e.name] }), 'Exclusion saved'); setExFilter({ ...exFilter, [e.name]: undefined }) }}>Save</button>
              <button type="button" className="gcp-btn-sm" aria-label={`${e.disabled ? 'Enable' : 'Disable'} exclusion ${e.name}`} disabled={busy}
                onClick={() => run(() => act(sessionId, 'log_exclusion_update', { name: e.name, disabled: !e.disabled }), 'Exclusion updated')}>{e.disabled ? 'Enable' : 'Disable'}</button>
              <button type="button" className="gcp-btn-sm gcp-btn-outline" aria-label={`Delete exclusion ${e.name}`} disabled={busy}
                onClick={() => run(() => act(sessionId, 'log_exclusion_update', { name: e.name, delete: true }), 'Exclusion deleted')}><Trash2 size={11} /> Delete</button>
            </div>) },
        ]} searchKeys={['name', 'filter']} rows={excl.map((e) => ({ ...e, id: e.name }))} emptyMessage="No exclusions" />
        <div className="flex gap-2 items-end flex-wrap">
          <label className="text-sm">New exclusion name<input aria-label="New exclusion name" className={inp} value={newEx.name} onChange={(e) => setNewEx({ ...newEx, name: e.target.value })} /></label>
          <label className="text-sm">Filter<input aria-label="New exclusion filter" className={inp} placeholder="severity<=INFO" value={newEx.filter} onChange={(e) => setNewEx({ ...newEx, filter: e.target.value })} /></label>
          <button type="button" className="gcp-btn-sm" disabled={busy || !newEx.name || !newEx.filter}
            onClick={() => { run(() => act(sessionId, 'log_exclusion_update', newEx), 'Exclusion created'); setNewEx({ name: '', filter: '' }) }}>Create exclusion</button>
        </div>
      </Card>
      <Card title="Test log entry" sub="Writes one entry with the chosen severity and shows what the _Default sink and every export sink did with it.">
        <div className="flex gap-2 items-end flex-wrap">
          <label className="text-sm">Severity
            <select aria-label="Test log severity" className={inp} value={sev} onChange={(e) => setSev(e.target.value)}>
              {['DEBUG', 'INFO', 'NOTICE', 'WARNING', 'ERROR', 'CRITICAL'].map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <button type="button" className="gcp-btn-primary" disabled={busy} aria-label="Write test log entry" onClick={() => probe('log_write_test', { severity: sev })}>Write test entry</button>
        </div>
        <Result res={res} label="Test log result" />
      </Card>
    </div>
  )
}

/* ── VPC: peering, Private Google Access ───────────────────────────────── */
export function PeeringSection({ st, sessionId, busy, run }) {
  const nets = st.networks || []
  const [f, setF] = useState({ name: '', network: nets[0]?.name || '', peer: nets[1]?.name || '' })
  const rows = nets.flatMap((n) => (n.peerings || []).map((p) => {
    const back = (nets.find((x) => x.name === p.peer)?.peerings || []).some((q) => q.peer === n.name)
    return { id: `${n.name}-${p.name}`, name: p.name, network: n.name, peer: p.peer, state: back ? 'ACTIVE' : 'INACTIVE' }
  }))
  if (nets.length < 2 && !rows.length) return null
  return (
    <div className="space-y-3 mt-5" data-testid="gcp-peering">
      <h2 className="text-lg font-semibold">VPC network peering</h2>
      <p className="text-sm text-slate-600">A peering is active only when both networks have created their side. Firewalls of each network still apply.</p>
      <SimDataTable columns={[
        { key: 'name', label: 'Name' }, { key: 'network', label: 'Your VPC network' }, { key: 'peer', label: 'Peered network' },
        { key: 'state', label: 'Status', render: (r) => <SimStatusBadge status={r.state === 'ACTIVE' ? 'success' : 'warning'} label={r.state} /> },
        { key: 'x', label: '', render: (r) => (
          <button type="button" className="gcp-btn-sm gcp-btn-outline" aria-label={`Delete peering ${r.name}`} disabled={busy}
            onClick={() => run(() => act(sessionId, 'delete_peering', { network: r.network, name: r.name }), 'Peering deleted')}><Trash2 size={11} /> Delete</button>) },
      ]} searchKeys={['name', 'network', 'peer']} rows={rows} emptyMessage="No peerings" />
      <div className="flex gap-2 items-end flex-wrap">
        <label className="text-sm">Name<input aria-label="Peering name" className={inp} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label className="text-sm">Your VPC network
          <select aria-label="Peering network" className={inp} value={f.network} onChange={(e) => setF({ ...f, network: e.target.value })}>{nets.map((n) => <option key={n.name} value={n.name}>{n.name}</option>)}</select>
        </label>
        <label className="text-sm">Peered VPC network
          <select aria-label="Peered network" className={inp} value={f.peer} onChange={(e) => setF({ ...f, peer: e.target.value })}>{nets.map((n) => <option key={n.name} value={n.name}>{n.name}</option>)}</select>
        </label>
        <button type="button" className="gcp-btn-primary" disabled={busy || !f.name.trim()} onClick={() => run(() => act(sessionId, 'create_peering', f), 'Peering created')}>Create peering</button>
      </div>
    </div>
  )
}

export function SubnetAccessSection({ st, sessionId, busy, run }) {
  const rows = (st.networks || []).flatMap((n) => (n.subnets || []).map((s) => ({ ...s, network: n.name, id: `${n.name}/${s.name}` })))
  return (
    <div className="space-y-3 mt-5" data-testid="gcp-subnet-access">
      <h2 className="text-lg font-semibold">Subnet settings</h2>
      <SimDataTable columns={[
        { key: 'name', label: 'Subnet' }, { key: 'network', label: 'Network' }, { key: 'range', label: 'IP range' },
        { key: 'private_google_access', label: 'Private Google Access', render: (r) => (
          <button type="button" className="gcp-btn-sm" aria-label={`Private Google Access for ${r.name}: ${r.private_google_access ? 'on' : 'off'}`} disabled={busy}
            onClick={() => run(() => act(sessionId, 'update_subnet', { network: r.network, subnet: r.name, private_google_access: !r.private_google_access }), 'Subnet updated')}>
            {r.private_google_access ? 'On (click to turn off)' : 'Off (click to turn on)'}
          </button>) },
      ]} searchKeys={['name', 'network', 'range']} rows={rows} />
    </div>
  )
}

/* ── Disks from snapshots ──────────────────────────────────────────────── */
export function SnapshotRestore({ st, sessionId, busy, run }) {
  const [name, setName] = useState({})
  const snaps = st.snapshots || []
  if (!snaps.length) return null
  return (
    <div className="space-y-3 mt-4" data-testid="gcp-snapshot-restore">
      <h2 className="text-lg font-semibold">Create a disk from a snapshot</h2>
      <SimDataTable columns={[
        { key: 'name', label: 'Snapshot' }, { key: 'source_disk', label: 'Source disk' }, { key: 'created', label: 'Created' }, { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
        { key: 'x', label: 'New disk', render: (r) => (
          <div className="flex gap-1">
            <input aria-label={`New disk name from ${r.name}`} className={`${small} w-44`} placeholder="disk name" value={name[r.name] || ''} onChange={(e) => setName({ ...name, [r.name]: e.target.value })} />
            <button type="button" className="gcp-btn-sm" aria-label={`Create disk from ${r.name}`} disabled={busy || !(name[r.name] || '').trim()}
              onClick={() => { run(() => act(sessionId, 'create_disk_from_snapshot', { snapshot: r.name, name: name[r.name].trim() }), 'Disk created'); setName({ ...name, [r.name]: '' }) }}>Create disk</button>
          </div>) },
      ]} searchKeys={['name', 'source_disk']} rows={snaps.map((s) => ({ ...s, id: s.name }))} />
    </div>
  )
}
