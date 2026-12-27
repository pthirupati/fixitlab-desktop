import { useEffect, useState } from 'react'
import { AlertTriangle, Plus, Trash2, Globe, Lock } from 'lucide-react'
import { gcpApi } from '../../api/gcp'
import { SimDataTable, SimModal, SimStatusBadge } from '../sim/shared'
import { capLines } from '../../utils/capLines'

/* Console pages and dialogs for the graded GCP labs: firewall edit, SSH (incl. IAP), VM scheduling and service
   account, disk attach/resize, bucket access control, routes, Cloud NAT, health checks, Connectivity Tests,
   monitoring and logging. Every call goes through gcpApi so the server stays authoritative. */

export const GCP_ROLES = [
  'roles/owner', 'roles/editor', 'roles/viewer', 'roles/compute.admin', 'roles/compute.instanceAdmin.v1',
  'roles/compute.networkAdmin', 'roles/storage.admin', 'roles/storage.objectAdmin', 'roles/storage.objectViewer',
  'roles/cloudsql.client', 'roles/logging.logWriter', 'roles/monitoring.metricWriter', 'roles/iap.tunnelResourceAccessor',
  'roles/storage.objectCreator', 'roles/secretmanager.secretAccessor', 'roles/secretmanager.admin', 'roles/run.invoker',
  'roles/pubsub.publisher', 'roles/pubsub.subscriber', 'roles/logging.configWriter', 'roles/container.viewer',
]

const splitList = (v) => String(v || '').split(/[\s,]+/).map((t) => t.trim()).filter(Boolean)
const lbl = 'block text-sm mt-3'
const inp = 'w-full mt-1 border border-slate-300 rounded px-2 py-1.5 bg-white text-slate-900'
const Footer = ({ onClose, onOk, busy, okLabel, disabled }) => (
  <>
    <button type="button" className="text-sm px-3" onClick={onClose}>Cancel</button>
    <button type="button" className="gcp-btn-primary" disabled={busy || disabled} onClick={onOk}>{okLabel}</button>
  </>
)

/* ── firewall rule: create or edit ─────────────────────────────────────── */
export function FirewallRuleModal({ open, onClose, sessionId, run, busy, rule, network, networks = [] }) {
  const [f, setF] = useState({})
  useEffect(() => {
    if (!open) return
    setF(rule ? {
      name: rule.name, direction: rule.direction || 'INGRESS', priority: rule.priority, action: rule.action,
      protocols: rule.protocols, ranges: ((rule.direction === 'EGRESS' ? rule.destination_ranges : rule.source_ranges) || []).join(' '),
      tags: (rule.target_tags || []).join(' '), disabled: !!rule.disabled,
    } : { name: 'allow-rule', network, direction: 'INGRESS', priority: 1000, action: 'ALLOW', protocols: 'tcp:22', ranges: '', tags: 'web', disabled: false })
  }, [open, rule, network])
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))
  const submit = () => {
    const ranges = splitList(f.ranges)
    const key = f.direction === 'EGRESS' ? 'destination_ranges' : 'source_ranges'
    const body = { priority: Number(f.priority), action: f.action, protocols: f.protocols, target_tags: splitList(f.tags), disabled: !!f.disabled, [key]: ranges }
    if (rule) run(() => gcpApi.updateFirewallRule(sessionId, rule.name, body), 'Firewall rule updated')
    else run(() => gcpApi.createFirewallRule(sessionId, { name: f.name, direction: f.direction, network: f.network || network, ...body, [key]: ranges.length ? ranges : ['0.0.0.0/0'] }), 'Firewall rule created')
    onClose()
  }
  return (
    <SimModal shellClass="gcp-shell" open={open} onClose={onClose} title={rule ? `Edit firewall rule — ${rule.name}` : 'Create firewall rule'}
      footer={<Footer onClose={onClose} onOk={submit} busy={busy} okLabel={rule ? 'Save' : 'Create'} />}>
      {!rule && <label className="block text-sm">Name<input aria-label="Rule name" className={inp} value={f.name || ''} onChange={set('name')} /></label>}
      {!rule && networks.length > 1 && (
        <label className={lbl}>Network
          <select aria-label="Network" className={inp} value={f.network || network || ''} onChange={set('network')}>
            {networks.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
      )}
      {!rule && (
        <label className={lbl}>Direction of traffic
          <select aria-label="Direction" className={inp} value={f.direction || 'INGRESS'} onChange={set('direction')}>
            <option value="INGRESS">Ingress</option><option value="EGRESS">Egress</option>
          </select>
        </label>
      )}
      <label className={lbl}>Action on match
        <select aria-label="Action" className={inp} value={f.action || 'ALLOW'} onChange={set('action')}>
          <option value="ALLOW">Allow</option><option value="DENY">Deny</option>
        </select>
      </label>
      <label className={lbl}>Priority <span className="text-slate-500">(0-65535, lower number is evaluated first)</span>
        <input aria-label="Priority" type="number" className={inp} value={f.priority ?? ''} onChange={set('priority')} />
      </label>
      <label className={lbl}>Protocols and ports <span className="text-slate-500">(tcp:22, tcp:80,443, all)</span>
        <input aria-label="Protocols and ports" className={`${inp} font-mono text-xs`} value={f.protocols || ''} onChange={set('protocols')} />
      </label>
      <label className={lbl}>{f.direction === 'EGRESS' ? 'Destination IPv4 ranges' : 'Source IPv4 ranges'} <span className="text-slate-500">(space/comma separated)</span>
        <input aria-label="IP ranges" className={`${inp} font-mono text-xs`} value={f.ranges || ''} onChange={set('ranges')} placeholder="203.0.113.0/24" />
      </label>
      <label className={lbl}>Target tags <span className="text-slate-500">(empty = all instances in the network)</span>
        <input aria-label="Target tags" className={`${inp} font-mono text-xs`} value={f.tags || ''} onChange={set('tags')} placeholder="web" />
      </label>
      <label className="flex items-center gap-2 text-sm mt-3">
        <input aria-label="Disable rule" type="checkbox" checked={!!f.disabled} onChange={set('disabled')} /> Disable rule
      </label>
    </SimModal>
  )
}

/* ── SSH (browser) ─────────────────────────────────────────────────────── */
export function SshModal({ open, onClose, sessionId, instance, st, busy, run }) {
  const [cmd, setCmd] = useState('hostname')
  const [iap, setIap] = useState(false)
  const [who, setWho] = useState('')
  const [out, setOut] = useState([])
  const users = Array.from(new Set((st?.iam_bindings || []).map((b) => b.member).filter((m) => m.startsWith('user:'))))
  useEffect(() => { if (open) { setOut([]); setIap(false); setWho(users.includes(`user:${st?.session?.user}`) ? `user:${st.session.user}` : users[0] || '') } }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  const connect = async () => {
    const res = await run(async () => {
      try {
        return await gcpApi.sshExec(sessionId, instance.name, cmd, { viaIap: iap, asMember: who })
      } catch (e) {
        return { ok: false, error: e?.response?.data?.error || 'SSH failed' }
      }
    })
    const text = res?.ok === false ? `ERROR: ${res.error}` : (res?.stdout || res?.message || '')
    setOut((p) => capLines([...p, `$ ${cmd}`, text]))
  }
  return (
    <SimModal shellClass="gcp-shell" open={open} onClose={onClose} title={`SSH-in-browser — ${instance?.name || ''}`} width="max-w-2xl"
      footer={<Footer onClose={onClose} onOk={connect} busy={busy} okLabel="Run command" disabled={!cmd.trim()} />}>
      <p className="text-xs text-slate-500 mb-2">External IP: <span className="font-mono">{instance?.external_ip || 'none'}</span> · Status: {instance?.status}</p>
      <label className="flex items-center gap-2 text-sm">
        <input aria-label="Use IAP tunnel" type="checkbox" checked={iap} onChange={(e) => setIap(e.target.checked)} />
        Use IAP tunnel (--tunnel-through-iap)
      </label>
      <label className={lbl}>Connect as
        <select aria-label="Connect as" className={inp} value={who} onChange={(e) => setWho(e.target.value)}>
          {users.map((u) => <option key={u} value={u}>{u}</option>)}
        </select>
      </label>
      <label className={lbl}>Command
        <input aria-label="Command" className={`${inp} font-mono text-xs`} value={cmd} onChange={(e) => setCmd(e.target.value)} placeholder="lsblk" />
      </label>
      <pre aria-label="SSH output" className="mt-3 bg-black text-green-300 text-xs rounded p-2 min-h-[90px] max-h-[220px] overflow-auto whitespace-pre-wrap">{out.join('\n')}</pre>
    </SimModal>
  )
}

/* ── instance scheduling + service account ─────────────────────────────── */
const SCOPE_MODES = {
  default: ['devstorage.read_only', 'logging.write', 'monitoring.write', 'servicecontrol', 'service.management.readonly', 'trace.append'],
  full: ['cloud-platform'],
}

export function InstanceConfigModal({ open, onClose, sessionId, instance, st, busy, run }) {
  const [model, setModel] = useState('STANDARD')
  const [restart, setRestart] = useState(true)
  const [maint, setMaint] = useState('MIGRATE')
  const [sa, setSa] = useState('')
  const [mode, setMode] = useState('default')
  const [custom, setCustom] = useState({ 'devstorage.read_only': true, 'logging.write': false, 'monitoring.write': false })
  useEffect(() => {
    if (!open || !instance) return
    const sch = instance.scheduling || {}
    setModel(sch.provisioning_model || 'STANDARD'); setRestart(!!sch.automatic_restart); setMaint(sch.on_host_maintenance || 'MIGRATE')
    setSa(instance.service_account || '')
    const sc = instance.scopes || []
    setMode(sc.includes('cloud-platform') ? 'full' : sc.length === SCOPE_MODES.default.length ? 'default' : 'custom')
    setCustom({ 'devstorage.read_only': sc.includes('devstorage.read_only'), 'logging.write': sc.includes('logging.write'), 'monitoring.write': sc.includes('monitoring.write') })
  }, [open, instance])
  const stopped = instance?.status === 'TERMINATED'
  const saveSched = () => { run(() => gcpApi.setScheduling(sessionId, instance.name, { provisioning_model: model, automatic_restart: restart, on_host_maintenance: maint }), 'Availability policy updated'); onClose() }
  const saveSa = () => {
    const scopes = mode === 'custom' ? Object.keys(custom).filter((k) => custom[k]) : SCOPE_MODES[mode]
    run(() => gcpApi.setServiceAccount(sessionId, instance.name, { service_account: sa, scopes }), 'Service account updated'); onClose()
  }
  return (
    <SimModal shellClass="gcp-shell" open={open} onClose={onClose} title={`Availability and identity — ${instance?.name || ''}`} width="max-w-xl"
      footer={<button type="button" className="text-sm px-3" onClick={onClose}>Close</button>}>
      {!stopped && <div className="gcp-banner mb-3"><AlertTriangle size={13} /> Stop the instance to change its provisioning model, service account or access scopes.</div>}
      <h3 className="font-semibold text-sm">Availability policies</h3>
      <label className={lbl}>VM provisioning model
        <select aria-label="Provisioning model" className={inp} value={model} onChange={(e) => setModel(e.target.value)}>
          <option value="STANDARD">Standard</option><option value="SPOT">Spot</option>
        </select>
      </label>
      <label className="flex items-center gap-2 text-sm mt-3"><input aria-label="Automatic restart" type="checkbox" checked={restart} onChange={(e) => setRestart(e.target.checked)} /> Automatic restart (restart on failure)</label>
      <label className={lbl}>On host maintenance
        <select aria-label="On host maintenance" className={inp} value={maint} onChange={(e) => setMaint(e.target.value)}>
          <option value="MIGRATE">Migrate VM instance</option><option value="TERMINATE">Terminate VM instance</option>
        </select>
      </label>
      <button type="button" className="gcp-btn-primary mt-3" disabled={busy} onClick={saveSched}>Save availability policy</button>
      <h3 className="font-semibold text-sm mt-6 pt-3 border-t">Identity and API access</h3>
      <label className={lbl}>Service account
        <select aria-label="Service account" className={inp} value={sa} onChange={(e) => setSa(e.target.value)}>
          {(st?.service_accounts || []).map((s) => <option key={s.email} value={s.email}>{s.email}</option>)}
        </select>
      </label>
      <label className={lbl}>Access scopes
        <select aria-label="Access scopes" className={inp} value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="default">Allow default access</option>
          <option value="full">Allow full access to all Cloud APIs</option>
          <option value="custom">Set access for each API</option>
        </select>
      </label>
      {mode === 'custom' && Object.keys(custom).map((k) => (
        <label key={k} className="flex items-center gap-2 text-sm mt-2">
          <input aria-label={`Scope ${k}`} type="checkbox" checked={custom[k]} onChange={(e) => setCustom((p) => ({ ...p, [k]: e.target.checked }))} /> {k}
        </label>
      ))}
      <button type="button" className="gcp-btn-primary mt-3" disabled={busy} onClick={saveSa}>Save identity</button>
    </SimModal>
  )
}

/* ── disks ─────────────────────────────────────────────────────────────── */
export function AttachDiskModal({ open, onClose, sessionId, disk, instances, busy, run }) {
  const [vm, setVm] = useState('')
  const [mode, setMode] = useState('rw')
  const [dev, setDev] = useState('')
  useEffect(() => { if (open) { setVm(instances[0]?.name || ''); setMode('rw'); setDev(disk || '') } }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <SimModal shellClass="gcp-shell" open={open} onClose={onClose} title={`Attach existing disk — ${disk || ''}`}
      footer={<Footer onClose={onClose} busy={busy} disabled={!vm} okLabel="Attach"
        onOk={() => { run(() => gcpApi.attachDisk(sessionId, vm, disk, { mode, deviceName: dev }), 'Disk attached'); onClose() }} />}>
      <label className="block text-sm">Instance
        <select aria-label="Instance" className={inp} value={vm} onChange={(e) => setVm(e.target.value)}>
          {instances.map((i) => <option key={i.name} value={i.name}>{i.name} ({i.zone})</option>)}
        </select>
      </label>
      <label className={lbl}>Mode
        <select aria-label="Disk mode" className={inp} value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="rw">Read/write</option><option value="ro">Read-only</option>
        </select>
      </label>
      <label className={lbl}>Device name <span className="text-slate-500">(shows as /dev/disk/by-id/google-NAME)</span>
        <input aria-label="Device name" className={`${inp} font-mono text-xs`} value={dev} onChange={(e) => setDev(e.target.value)} />
      </label>
    </SimModal>
  )
}

export function ResizeDiskModal({ open, onClose, sessionId, disk, busy, run }) {
  const [size, setSize] = useState(100)
  useEffect(() => { if (open && disk) setSize(disk.size_gb * 2) }, [open, disk])
  return (
    <SimModal shellClass="gcp-shell" open={open} onClose={onClose} title={`Resize disk — ${disk?.name || ''}`}
      footer={<Footer onClose={onClose} busy={busy} okLabel="Resize"
        onOk={() => { run(() => gcpApi.resizeDisk(sessionId, disk.name, Number(size)), 'Disk resized'); onClose() }} />}>
      <p className="text-xs text-slate-500">Current size {disk?.size_gb} GB. A persistent disk can only grow. After resizing, grow the filesystem inside the VM.</p>
      <label className={lbl}>New size (GB)
        <input aria-label="New size (GB)" type="number" className={inp} value={size} onChange={(e) => setSize(e.target.value)} />
      </label>
    </SimModal>
  )
}

/* ── Cloud Storage bucket card with access control ─────────────────────── */
export function BucketCard({ b, sessionId, busy, run }) {
  const [member, setMember] = useState('')
  const [role, setRole] = useState('roles/storage.objectViewer')
  const exposed = (b.public_via || []).length > 0
  return (
    <div className="border border-slate-200 rounded-lg p-3 bg-white mb-2" data-testid={`gcp-bucket-${b.name}`}>
      <div className="flex justify-between items-center mb-2 gap-2 flex-wrap">
        <div>
          <div className="font-semibold text-sm">gs://{b.name}</div>
          <div className="text-xs text-slate-500">{b.location} · {b.storage_class}</div>
        </div>
        <span className={`text-xs font-semibold px-2 py-1 rounded ${exposed ? 'bg-red-100 text-red-800' : 'bg-emerald-100 text-emerald-800'}`}>
          {exposed ? <><Globe size={12} className="inline mr-1" />Public to the internet</> : <><Lock size={12} className="inline mr-1" />Not public</>}
        </span>
      </div>
      {exposed && <ul className="text-xs text-red-700 mb-2 list-disc ml-5">{b.public_via.map((w) => <li key={w}>{w}</li>)}</ul>}
      <div className="flex gap-2 flex-wrap text-xs mb-2">
        <button type="button" className="gcp-btn-sm gcp-btn-outline" disabled={busy}
          onClick={() => run(() => gcpApi.setBucketUniformAccess(sessionId, b.name, !b.uniform_access), 'Access control updated')}>
          Access control: {b.uniform_access ? 'Uniform (click for fine-grained)' : 'Fine-grained (click for uniform)'}
        </button>
        <button type="button" className="gcp-btn-sm gcp-btn-outline" disabled={busy}
          onClick={() => run(() => gcpApi.setBucketPublicAccessPrevention(sessionId, b.name, b.public_access_prevention === 'enforced' ? 'inherited' : 'enforced'), 'Public access prevention updated')}>
          Public access prevention: {b.public_access_prevention === 'enforced' ? 'Enforced (click to remove)' : 'Not enforced (click to enforce)'}
        </button>
      </div>
      <SimDataTable columns={[
        { key: 'member', label: 'Principal' }, { key: 'role', label: 'Role' },
        { key: 'x', label: '', render: (r) => (
          <button type="button" className="gcp-btn-sm gcp-btn-outline" aria-label={`Remove ${r.member} ${r.role}`} disabled={busy}
            onClick={() => run(() => gcpApi.removeBucketIam(sessionId, b.name, r.member, r.role), 'Permission removed')}><Trash2 size={11} /> Remove</button>) },
      ]} searchKeys={['member', 'role']} rows={(b.iam || []).map((x, i) => ({ ...x, id: `${x.member}-${x.role}-${i}` }))} pageSize={5} emptyMessage="No bucket-level permissions" />
      <div className="flex gap-2 mt-2 flex-wrap items-end">
        <input aria-label="Bucket principal" className="border border-slate-300 rounded px-2 py-1 text-xs flex-1 min-w-[200px] bg-white text-slate-900" placeholder="serviceAccount:name@project.iam.gserviceaccount.com" value={member} onChange={(e) => setMember(e.target.value)} />
        <select aria-label="Bucket role" className="border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900" value={role} onChange={(e) => setRole(e.target.value)}>
          {GCP_ROLES.filter((r) => r.startsWith('roles/storage')).map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <button type="button" className="gcp-btn-sm" disabled={busy || !member.trim()}
          onClick={() => { run(() => gcpApi.addBucketIam(sessionId, b.name, member.trim(), role), 'Access granted'); setMember('') }}><Plus size={11} /> Grant access</button>
      </div>
      <div className="mt-3">
        <SimDataTable columns={[{ key: 'name', label: 'Object' }, { key: 'size_kb', label: 'Size', render: (r) => `${r.size_kb} KB` }]}
          searchKeys={['name']} rows={(b.objects || []).map((o) => ({ ...o, id: o.name }))} pageSize={5} />
      </div>
    </div>
  )
}

/* ── routes ────────────────────────────────────────────────────────────── */
export function RoutesSection({ st, sessionId, busy, run }) {
  const [open, setOpen] = useState(false)
  const [f, setF] = useState({ name: 'route-new', dest: '0.0.0.0/0', next_hop: 'default-internet-gateway', priority: 1000, tags: '' })
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.value }))
  return (
    <div>
      <div className="flex justify-between items-center mb-2">
        <h2 className="text-lg font-semibold">Routes</h2>
        <button type="button" className="gcp-btn-sm" onClick={() => setOpen(true)}><Plus size={11} /> Create route</button>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Name' }, { key: 'dest', label: 'Destination' }, { key: 'next_hop', label: 'Next hop' },
        { key: 'priority', label: 'Priority', sortable: true }, { key: 'tags', label: 'Network tags', render: (r) => (r.tags || []).join(', ') || 'all' },
        { key: 'x', label: '', render: (r) => !r.system && (
          <button type="button" className="gcp-btn-sm gcp-btn-outline" aria-label={`Delete route ${r.name}`} disabled={busy}
            onClick={() => run(() => gcpApi.deleteRoute(sessionId, r.name), 'Route deleted')}>Delete</button>) },
      ]} searchKeys={['name', 'dest', 'next_hop', 'priority']} rows={(st.routes || []).map((r) => ({ ...r, id: r.name }))} />
      {(st.vpn_tunnels || []).length > 0 && (
        <p className="text-xs text-slate-600 mt-2">VPN tunnels: {st.vpn_tunnels.map((t) => `${t.name} is ${t.status}`).join(', ')}</p>
      )}
      <SimModal shellClass="gcp-shell" open={open} onClose={() => setOpen(false)} title="Create route"
        footer={<Footer onClose={() => setOpen(false)} busy={busy} okLabel="Create"
          onOk={() => { run(() => gcpApi.createRoute(sessionId, { ...f, priority: Number(f.priority), tags: splitList(f.tags) }), 'Route created'); setOpen(false) }} />}>
        <label className="block text-sm">Name<input aria-label="Route name" className={inp} value={f.name} onChange={set('name')} /></label>
        <label className={lbl}>Destination IP range<input aria-label="Destination range" className={inp} value={f.dest} onChange={set('dest')} /></label>
        <label className={lbl}>Next hop<input aria-label="Next hop" className={inp} value={f.next_hop} onChange={set('next_hop')} /></label>
        <label className={lbl}>Priority<input aria-label="Route priority" type="number" className={inp} value={f.priority} onChange={set('priority')} /></label>
        <label className={lbl}>Instance tags (empty = all)<input aria-label="Route tags" className={inp} value={f.tags} onChange={set('tags')} /></label>
      </SimModal>
    </div>
  )
}

/* ── Cloud NAT ─────────────────────────────────────────────────────────── */
export function NatPage({ st, sessionId, busy, run }) {
  const routers = st.routers || []
  const networks = st.networks || []
  const [r, setR] = useState({ name: 'router-uc1', region: 'us-central1', network: networks[0]?.name || 'vpc-prod' })
  const [n, setN] = useState({ router: '', name: 'nat-uc1', all: true, subnet: '' })
  return (
    <div className="space-y-5">
      <h2 className="text-lg font-semibold">Cloud NAT</h2>
      <p className="text-sm text-slate-600">A VM without an external IP reaches the internet only through a Cloud NAT gateway on a Cloud Router in its region and VPC.</p>
      <SimDataTable columns={[
        { key: 'name', label: 'Router' }, { key: 'region', label: 'Region' }, { key: 'network', label: 'Network' },
        { key: 'nats', label: 'NAT gateways', render: (x) => (x.nats || []).map((g) => `${g.name} (${g.source_subnet_ip_ranges_to_nat === 'ALL_SUBNETWORKS_ALL_IP_RANGES' ? 'all subnets' : (g.subnets || []).join(', ')})`).join('; ') || 'none' },
      ]} searchKeys={['name', 'region', 'network']} rows={routers.map((x) => ({ ...x, id: x.name }))} emptyMessage="No Cloud Routers" />
      <div className="gcp-panel space-y-2">
        <h3 className="font-semibold text-sm">Create Cloud Router</h3>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <label className="text-sm">Name<input aria-label="Router name" className={inp} value={r.name} onChange={(e) => setR({ ...r, name: e.target.value })} /></label>
          <label className="text-sm">Region<input aria-label="Router region" className={inp} value={r.region} onChange={(e) => setR({ ...r, region: e.target.value })} /></label>
          <label className="text-sm">Network
            <select aria-label="Router network" className={inp} value={r.network} onChange={(e) => setR({ ...r, network: e.target.value })}>
              {networks.map((x) => <option key={x.name} value={x.name}>{x.name}</option>)}
            </select>
          </label>
        </div>
        <button type="button" className="gcp-btn-primary" disabled={busy || !r.name.trim()} onClick={() => run(() => gcpApi.createRouter(sessionId, r), 'Cloud Router created')}>Create router</button>
      </div>
      <div className="gcp-panel space-y-2">
        <h3 className="font-semibold text-sm">Create NAT gateway</h3>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <label className="text-sm">Cloud Router
            <select aria-label="NAT router" className={inp} value={n.router} onChange={(e) => setN({ ...n, router: e.target.value })}>
              <option value="">Select a router</option>
              {routers.map((x) => <option key={x.name} value={x.name}>{x.name} ({x.region})</option>)}
            </select>
          </label>
          <label className="text-sm">Gateway name<input aria-label="NAT name" className={inp} value={n.name} onChange={(e) => setN({ ...n, name: e.target.value })} /></label>
          <label className="text-sm">Source subnets
            <select aria-label="NAT source" className={inp} value={n.all ? 'all' : n.subnet} onChange={(e) => setN(e.target.value === 'all' ? { ...n, all: true } : { ...n, all: false, subnet: e.target.value })}>
              <option value="all">All subnets in the region</option>
              {networks.flatMap((x) => (x.subnets || []).map((s) => <option key={s.name} value={s.name}>{s.name}</option>))}
            </select>
          </label>
        </div>
        <p className="text-xs text-slate-500">NAT IP addresses: automatic (Google-allocated).</p>
        <button type="button" className="gcp-btn-primary" disabled={busy || !n.router || !n.name.trim()}
          onClick={() => run(() => gcpApi.createNat(sessionId, { router: n.router, name: n.name, subnets: n.all ? [] : [n.subnet] }), 'NAT gateway created')}>Create NAT gateway</button>
      </div>
    </div>
  )
}

/* ── Connectivity Tests ────────────────────────────────────────────────── */
export function ConnectivityPage({ st, sessionId, busy, run }) {
  const [f, setF] = useState({ kind: 'ip', source_ip: st.client_ip || '203.0.113.25', source_instance: '', destination_ip: '', destination_port: 22 })
  const [last, setLast] = useState(null)
  const tests = (st.evidence || []).filter((e) => e.kind === 'connectivity_test').slice().reverse()
  const go = async () => {
    const body = { destination_ip: f.destination_ip, destination_port: Number(f.destination_port) }
    if (f.kind === 'vm') body.source_instance = f.source_instance
    else body.source_ip = f.source_ip
    const res = await run(async () => {
      try {
        return await gcpApi.connectivityTest(sessionId, body)
      } catch (e) {
        return { ok: false, error: e?.response?.data?.error || 'Test failed' }
      }
    })
    setLast(res)
  }
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Connectivity Tests</h2>
      <p className="text-sm text-slate-600">Trace a probe through the VPC firewall, routes and NAT and read the verdict.</p>
      <div className="gcp-panel space-y-2">
        <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
          <label className="text-sm">Source
            <select aria-label="Source type" className={inp} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              <option value="ip">IP address</option><option value="vm">VM instance</option>
            </select>
          </label>
          {f.kind === 'ip'
            ? <label className="text-sm">Source IP address<input aria-label="Source IP address" className={inp} value={f.source_ip} onChange={(e) => setF({ ...f, source_ip: e.target.value })} /></label>
            : (
              <label className="text-sm">Source instance
                <select aria-label="Source instance" className={inp} value={f.source_instance} onChange={(e) => setF({ ...f, source_instance: e.target.value })}>
                  <option value="">Select</option>
                  {(st.instances || []).map((i) => <option key={i.name} value={i.name}>{i.name}</option>)}
                </select>
              </label>
            )}
          <label className="text-sm">Destination IP address<input aria-label="Destination IP address" className={inp} value={f.destination_ip} onChange={(e) => setF({ ...f, destination_ip: e.target.value })} placeholder="10.128.0.4" /></label>
          <label className="text-sm">Destination port<input aria-label="Destination port" type="number" className={inp} value={f.destination_port} onChange={(e) => setF({ ...f, destination_port: e.target.value })} /></label>
        </div>
        <button type="button" className="gcp-btn-primary" disabled={busy || !f.destination_ip.trim() || (f.kind === 'vm' && !f.source_instance)} onClick={go}>Run test</button>
      </div>
      {last?.ok && (
        <div className="gcp-panel" aria-label="Test result">
          <SimStatusBadge status={last.verdict === 'REACHABLE' ? 'success' : 'error'} label={last.verdict} />
          <ul className="text-sm mt-2 list-disc ml-5">{(last.trace || []).map((t) => <li key={t}>{t}</li>)}</ul>
        </div>
      )}
      <SimDataTable columns={[
        { key: 'seq', label: '#' }, { key: 'source', label: 'Source' }, { key: 'destination_ip', label: 'Destination' }, { key: 'port', label: 'Port' },
        { key: 'verdict', label: 'Result', render: (r) => <SimStatusBadge status={r.verdict === 'REACHABLE' ? 'success' : 'error'} label={r.verdict} /> },
      ]} searchKeys={['source', 'destination_ip', 'verdict']} rows={tests.map((t) => ({ ...t, id: String(t.seq) }))} emptyMessage="No tests run yet" />
    </div>
  )
}

/* ── Monitoring ────────────────────────────────────────────────────────── */
export function MonitoringPage({ st, sessionId, busy, run }) {
  const policies = st.alert_policies || []
  const channels = st.notification_channels || []
  const [ch, setCh] = useState({ name: 'oncall-email', email: '' })
  const [edit, setEdit] = useState(null)
  const startEdit = (p) => setEdit({ name: p.name, enabled: !!p.enabled, threshold: Math.round(p.threshold * 100), duration: Math.round(p.duration_s / 60), channels: p.channels || [] })
  return (
    <div className="space-y-5">
      <h2 className="text-lg font-semibold">Alerting</h2>
      <SimDataTable columns={[
        { key: 'name', label: 'Policy' }, { key: 'enabled', label: 'State', render: (p) => <SimStatusBadge status={p.enabled ? 'success' : 'error'} label={p.enabled ? 'Enabled' : 'Disabled'} /> },
        { key: 'cond', label: 'Condition', render: (p) => `${p.metric.split('/').slice(-2).join('/')} > ${Math.round(p.threshold * 100)}% for ${Math.round(p.duration_s / 60)} min` },
        { key: 'channels', label: 'Notifies', render: (p) => (p.channels || []).join(', ') || 'nobody' },
        { key: 'x', label: '', render: (p) => <button type="button" className="gcp-btn-sm" aria-label={`Edit policy ${p.name}`} onClick={() => startEdit(p)}>Edit</button> },
      ]} searchKeys={['name']} rows={policies.map((p) => ({ ...p, id: p.name }))} emptyMessage="No alert policies" />
      {policies.map((p) => (
        <div key={p.name} className="gcp-panel">
          <h3 className="font-semibold text-sm mb-1">Replay of recorded incidents against {p.name}</h3>
          <ul className="text-sm space-y-1">
            {(p.evaluation || []).map((e) => (
              <li key={e.incident} data-testid={`gcp-replay-${e.incident}`}>
                <SimStatusBadge status={e.fires ? 'success' : 'warning'} label={e.fires ? 'would page' : 'silent'} /> <strong>{e.incident}</strong>: {e.why}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <h2 className="text-lg font-semibold">Notification channels</h2>
      <SimDataTable columns={[{ key: 'name', label: 'Name' }, { key: 'type', label: 'Type' }, { key: 'address', label: 'Address' }]}
        searchKeys={['name', 'address']} rows={channels.map((c) => ({ ...c, id: c.name }))} emptyMessage="No notification channels" />
      <div className="gcp-panel flex gap-2 flex-wrap items-end">
        <label className="text-sm">Display name<input aria-label="Channel name" className={inp} value={ch.name} onChange={(e) => setCh({ ...ch, name: e.target.value })} /></label>
        <label className="text-sm">Email address<input aria-label="Channel email" className={inp} value={ch.email} onChange={(e) => setCh({ ...ch, email: e.target.value })} placeholder="oncall@fixitlab.io" /></label>
        <button type="button" className="gcp-btn-primary" disabled={busy || !ch.email.includes('@')} onClick={() => run(() => gcpApi.createNotificationChannel(sessionId, ch.name, ch.email), 'Channel created')}>Add email channel</button>
      </div>
      <SimModal shellClass="gcp-shell" open={!!edit} onClose={() => setEdit(null)} title={`Edit alert policy — ${edit?.name || ''}`}
        footer={<Footer onClose={() => setEdit(null)} busy={busy} okLabel="Save policy"
          onOk={() => { run(() => gcpApi.updateAlertPolicy(sessionId, edit.name, { enabled: edit.enabled, threshold: Number(edit.threshold), duration_min: Number(edit.duration), channels: edit.channels }), 'Policy updated'); setEdit(null) }} />}>
        {edit && (
          <>
            <label className="flex items-center gap-2 text-sm"><input aria-label="Policy enabled" type="checkbox" checked={edit.enabled} onChange={(e) => setEdit({ ...edit, enabled: e.target.checked })} /> Enabled</label>
            <label className={lbl}>Threshold (% CPU utilization)<input aria-label="Threshold percent" type="number" className={inp} value={edit.threshold} onChange={(e) => setEdit({ ...edit, threshold: e.target.value })} /></label>
            <label className={lbl}>Retest window (minutes above the threshold)<input aria-label="Duration minutes" type="number" className={inp} value={edit.duration} onChange={(e) => setEdit({ ...edit, duration: e.target.value })} /></label>
            <fieldset className="mt-3 text-sm"><legend>Notification channels</legend>
              {channels.map((c) => (
                <label key={c.name} className="flex items-center gap-2 mt-1">
                  <input aria-label={`Channel ${c.name}`} type="checkbox" checked={edit.channels.includes(c.name)}
                    onChange={(e) => setEdit({ ...edit, channels: e.target.checked ? [...edit.channels, c.name] : edit.channels.filter((x) => x !== c.name) })} /> {c.name} ({c.address})
                </label>
              ))}
              {!channels.length && <p className="text-xs text-slate-500">Create a channel first.</p>}
            </fieldset>
          </>
        )}
      </SimModal>
    </div>
  )
}

/* ── Logging ───────────────────────────────────────────────────────────── */
export function LoggingPage({ st }) {
  const rows = (st.log_entries || []).map((e) => ({ ...e, id: String(e.seq) }))
  return (
    <div className="space-y-3">
      <h2 className="text-lg font-semibold">Logs Explorer</h2>
      <p className="text-sm text-slate-600">Entries appear when a VM's service account holds roles/logging.logWriter and its access scopes allow logging.</p>
      <SimDataTable columns={[{ key: 'seq', label: '#' }, { key: 'instance', label: 'Resource' }, { key: 'severity', label: 'Severity' }, { key: 'message', label: 'Message' }]}
        searchKeys={['instance', 'message']} rows={rows} emptyMessage="No log entries" />
    </div>
  )
}

/* ── load balancing: health checks and backend health ──────────────────── */
export function HealthChecksSection({ st, sessionId, busy, run }) {
  const [edit, setEdit] = useState(null)
  const hcs = st.health_checks || []
  const lbs = st.http_load_balancers || []
  if (!hcs.length) return null
  return (
    <div className="space-y-3 mt-5">
      <h2 className="text-lg font-semibold">Health checks</h2>
      <SimDataTable columns={[
        { key: 'name', label: 'Name' }, { key: 'protocol', label: 'Protocol' }, { key: 'port', label: 'Port' }, { key: 'path', label: 'Request path' },
        { key: 'x', label: '', render: (h) => <button type="button" className="gcp-btn-sm" aria-label={`Edit health check ${h.name}`} onClick={() => setEdit({ name: h.name, port: h.port, path: h.path })}>Edit</button> },
      ]} searchKeys={['name']} rows={hcs.map((h) => ({ ...h, id: h.name }))} />
      {lbs.map((lb) => (lb.backend_health || []).length > 0 && (
        <div key={lb.name} className="gcp-panel" data-testid={`gcp-lb-health-${lb.name}`}>
          <h3 className="font-semibold text-sm mb-1">{lb.name} backend health: {lb.backend_health.filter((h) => h.healthy).length}/{lb.backend_health.length} healthy</h3>
          <ul className="text-sm space-y-1">
            {lb.backend_health.map((h) => <li key={h.instance}><SimStatusBadge status={h.healthy ? 'success' : 'error'} label={h.healthy ? 'HEALTHY' : 'UNHEALTHY'} /> {h.instance}: {h.reason}</li>)}
          </ul>
        </div>
      ))}
      <SimModal shellClass="gcp-shell" open={!!edit} onClose={() => setEdit(null)} title={`Edit health check — ${edit?.name || ''}`}
        footer={<Footer onClose={() => setEdit(null)} busy={busy} okLabel="Save"
          onOk={() => { run(() => gcpApi.updateHealthCheck(sessionId, edit.name, { port: Number(edit.port), path: edit.path }), 'Health check updated'); setEdit(null) }} />}>
        {edit && (
          <>
            <label className="block text-sm">Port<input aria-label="Health check port" type="number" className={inp} value={edit.port} onChange={(e) => setEdit({ ...edit, port: e.target.value })} /></label>
            <label className={lbl}>Request path<input aria-label="Health check path" className={inp} value={edit.path || ''} onChange={(e) => setEdit({ ...edit, path: e.target.value })} /></label>
          </>
        )}
      </SimModal>
    </div>
  )
}
