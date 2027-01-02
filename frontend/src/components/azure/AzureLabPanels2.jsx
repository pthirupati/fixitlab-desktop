import { useState } from 'react'
import { Plus } from 'lucide-react'
import { azureApi } from '../../api/azure'
import { SimDataTable, SimStatusBadge } from '../sim/shared'
import {
  Field, Sel, Out, Panel, summarize, useExec, inp, EMPTY,
  VmsLab, NetworkingLab, NetWatcherLab, DisksLab, CostsLab,
} from './AzureLabPanels'

const SUB = '3fa85f64-5717-4562-b3fc-2c963f66afa6'
const CLOUD_SHELL = '(Cloud Shell, outside the VNet)'

// ── Storage ───────────────────────────────────────────────────────────────────────────────────────────────────
function StorageAccount({ sa, st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const vms = (st.vms || EMPTY).map((v) => v.name)
  const subnets = (st.vnets || EMPTY).flatMap((v) => (v.subnets || []).map((s) => `${v.name}/${s.name}`))
  const [subnet, setSubnet] = useState(subnets[0] || '')
  const [ip, setIp] = useState('')
  const [sas, setSas] = useState({ container: sa.blob_containers?.[0]?.name || '', perms: { r: true, l: true }, hours: '8', kind: 'user-delegation' })
  const [probe, setProbe] = useState({ source: CLOUD_SHELL, auth: 'entra', principal: '', sas: '', op: 'read' })
  const [out, setOut] = useState({ ok: true, text: '' })
  const [conn, setConn] = useState('')
  const rbacPrincipals = [...new Set((st.role_assignments || EMPTY).map((r) => r.principal))]
  const letters = Object.keys(sas.perms).filter((k) => sas.perms[k]).join('')
  const doProbe = async () => {
    const r = await ex((s) => azureApi.storageProbe(s, {
      account: sa.name, source_vm: probe.source === CLOUD_SHELL ? undefined : probe.source, auth: probe.auth,
      principal: probe.principal, sas: probe.sas || undefined, operation: probe.op,
    }))
    setOut(r?.result ? { ok: r.result.ok, text: `HTTP ${r.result.status} ${r.result.code}: ${r.result.message}${r.result.detail ? `\n${r.result.detail}` : ''}` } : summarize(r))
  }
  return (
    <Panel title={`${sa.name}  (${sa.sku})`}>
      <div className="grid md:grid-cols-2 gap-3">
        <div>
          <div className="text-xs font-semibold mb-1">Networking</div>
          <Field label="Public network access"><Sel value={sa.public_network_access || 'Enabled'} options={['Enabled', 'Disabled']} aria-label={`Public network access of ${sa.name}`} onChange={(v) => ex((s) => azureApi.updateStorage(s, sa.name, { public_network_access: v }), 'Updated')} /></Field>
          <Field label="Default action for selected networks" className="mt-1"><Sel value={sa.network_default_action || 'Allow'} options={['Allow', 'Deny']} aria-label={`Default action of ${sa.name}`} onChange={(v) => ex((s) => azureApi.updateStorage(s, sa.name, { network_default_action: v }), 'Updated')} /></Field>
          <ul className="text-xs mt-2 space-y-1" data-testid={`vnet-rules-${sa.name}`}>
            {(sa.vnet_rules || []).map((r) => (
              <li key={`${r.vnet}/${r.subnet}`} className="flex items-center gap-2">Virtual network rule <span className="font-mono">{r.vnet}/{r.subnet}</span>
                <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((s) => azureApi.storageNetworkRule(s, { account: sa.name, op: 'remove', vnet: r.vnet, subnet: r.subnet }), 'Rule removed')}>Remove</button></li>))}
            {(sa.ip_rules || []).map((r) => (
              <li key={r} className="flex items-center gap-2">IP rule <span className="font-mono">{r}</span>
                <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((s) => azureApi.storageNetworkRule(s, { account: sa.name, op: 'remove', ip: r }), 'Rule removed')}>Remove</button></li>))}
          </ul>
          <div className="flex gap-2 items-end mt-2 flex-wrap">
            <Field label="Add existing virtual network"><Sel value={subnet} onChange={setSubnet} options={subnets} aria-label={`Subnet to add to ${sa.name}`} /></Field>
            <button type="button" className="az-btn-sm" disabled={busy || !subnet} onClick={() => { const [vnet, sn] = subnet.split('/'); ex((s) => azureApi.storageNetworkRule(s, { account: sa.name, op: 'add', vnet, subnet: sn }), 'Rule added') }}><Plus size={11} /> Add network</button>
          </div>
          <div className="flex gap-2 items-end mt-2 flex-wrap">
            <Field label="Add IP or CIDR"><input className={`${inp} font-mono`} value={ip} aria-label={`IP rule for ${sa.name}`} onChange={(e) => setIp(e.target.value)} /></Field>
            <button type="button" className="az-btn-sm" disabled={busy || !ip} onClick={() => { ex((s) => azureApi.storageNetworkRule(s, { account: sa.name, op: 'add', ip }), 'Rule added'); setIp('') }}><Plus size={11} /> Add IP</button>
          </div>
          <div className="text-xs font-semibold mt-3 mb-1">Configuration</div>
          <label className="text-xs flex items-center gap-2"><input type="checkbox" aria-label={`Allow storage account key access on ${sa.name}`} checked={sa.allow_shared_key_access !== false} disabled={busy}
            onChange={(e) => ex((s) => azureApi.updateStorage(s, sa.name, { allow_shared_key_access: String(e.target.checked) }), 'Updated')} /> Allow storage account key access</label>
          <label className="text-xs flex items-center gap-2 mt-1"><input type="checkbox" aria-label={`Allow blob anonymous access on ${sa.name}`} checked={!!sa.allow_blob_public_access} disabled={busy}
            onChange={(e) => ex((s) => azureApi.updateStorage(s, sa.name, { allow_blob_public_access: String(e.target.checked) }), 'Updated')} /> Allow blob anonymous access</label>
          <button type="button" className="az-btn-sm az-btn-outline mt-2" onClick={() => setConn(`DefaultEndpointsProtocol=https;AccountName=${sa.name};AccountKey=lab-simulated-key;EndpointSuffix=core.windows.net`)}>Show connection string</button>
          {conn && <pre className="text-[11px] mt-1 break-all whitespace-pre-wrap" data-testid={`conn-${sa.name}`}>{conn}</pre>}
        </div>
        <div>
          <div className="text-xs font-semibold mb-1">Containers</div>
          <ul className="text-xs mb-2">{(sa.blob_containers || []).map((c) => <li key={c.name}>{c.name} (public access: {c.public_access})</li>)}</ul>
          <div className="text-xs font-semibold mb-1">Shared access signature</div>
          <div className="flex gap-2 items-end flex-wrap">
            <Field label="Container"><Sel value={sas.container} onChange={(v) => setSas({ ...sas, container: v })} options={(sa.blob_containers || []).map((c) => c.name)} aria-label={`SAS container on ${sa.name}`} /></Field>
            <Field label="Signing"><Sel value={sas.kind} onChange={(v) => setSas({ ...sas, kind: v })} options={[['user-delegation', 'User delegation key (Entra)'], ['service', 'Account key']]} aria-label={`SAS signing on ${sa.name}`} /></Field>
            <Field label="Valid for (hours)"><input className={`${inp} w-16`} value={sas.hours} aria-label={`SAS hours on ${sa.name}`} onChange={(e) => setSas({ ...sas, hours: e.target.value })} /></Field>
          </div>
          <div className="flex gap-3 text-xs mt-1 flex-wrap">{[['r', 'Read'], ['a', 'Add'], ['c', 'Create'], ['w', 'Write'], ['d', 'Delete'], ['l', 'List']].map(([k, label]) => (
            <label key={k} className="inline-flex items-center gap-1"><input type="checkbox" aria-label={`SAS permission ${label} on ${sa.name}`} checked={!!sas.perms[k]} onChange={(e) => setSas({ ...sas, perms: { ...sas.perms, [k]: e.target.checked } })} />{label}</label>))}</div>
          <button type="button" className="az-btn-sm mt-2" disabled={busy || !letters} onClick={() => ex((s) => azureApi.generateSas(s, { account: sa.name, container: sas.container, permissions: letters, expiry_hours: Number(sas.hours), kind: sas.kind }), 'SAS generated')}>Generate SAS</button>
          <ul className="text-[11px] mt-2 space-y-1" data-testid={`sas-list-${sa.name}`}>{(sa.sas_tokens || []).map((t) => (
            <li key={t.id} className="font-mono">{t.id}: {t.container} perms={t.permissions} expires {t.expiry} ({t.kind})</li>))}</ul>
          <div className="text-xs font-semibold mt-3 mb-1">Test access</div>
          <div className="flex gap-2 items-end flex-wrap">
            <Field label="Request comes from"><Sel value={probe.source} onChange={(v) => setProbe({ ...probe, source: v })} options={[CLOUD_SHELL, ...vms]} aria-label={`Test source for ${sa.name}`} /></Field>
            <Field label="Authorize with"><Sel value={probe.auth} onChange={(v) => setProbe({ ...probe, auth: v })} options={[['entra', 'Microsoft Entra'], ['sas', 'SAS'], ['key', 'Account key']]} aria-label={`Test auth for ${sa.name}`} /></Field>
            {probe.auth === 'entra' && <Field label="Principal"><input list={`pr-${sa.name}`} className={inp} value={probe.principal} aria-label={`Test principal for ${sa.name}`} onChange={(e) => setProbe({ ...probe, principal: e.target.value })} /><datalist id={`pr-${sa.name}`}>{rbacPrincipals.map((p) => <option key={p} value={p} />)}</datalist></Field>}
            {probe.auth === 'sas' && <Field label="SAS"><Sel value={probe.sas} onChange={(v) => setProbe({ ...probe, sas: v })} options={['', ...(sa.sas_tokens || []).map((t) => t.id)]} aria-label={`Test SAS for ${sa.name}`} /></Field>}
            <Field label="Operation"><Sel value={probe.op} onChange={(v) => setProbe({ ...probe, op: v })} options={['read', 'list', 'write', 'delete']} aria-label={`Test operation for ${sa.name}`} /></Field>
            <button type="button" className="az-btn-primary" disabled={busy} onClick={doProbe}>Test</button>
          </div>
          <Out text={out.text} ok={out.ok} testid={`probe-out-${sa.name}`} />
        </div>
      </div>
    </Panel>
  )
}
function StorageLab(props) {
  return (
    <div className="space-y-3">
      <h2 className="text-lg font-semibold">Storage accounts</h2>
      {(props.st.storage_accounts || EMPTY).map((sa) => <StorageAccount key={sa.name} sa={sa} {...props} />)}
    </div>
  )
}

// ── Key Vault ─────────────────────────────────────────────────────────────────────────────────────────────────
function VaultCard({ kv, st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const [pol, setPol] = useState({ principal: '', get: true, list: true })
  const [probe, setProbe] = useState({ principal: '', op: 'getSecret' })
  const [out, setOut] = useState({ ok: true, text: '' })
  const principals = [...new Set((st.role_assignments || EMPTY).map((r) => r.principal).concat((kv.access_policies || EMPTY).map((p) => p.principal)))]
  return (
    <Panel title={kv.name}>
      <div className="grid md:grid-cols-2 gap-3 text-xs">
        <div>
          <Field label="Permission model"><Sel value={kv.rbac_authorization ? 'rbac' : 'policy'} options={[['rbac', 'Azure role-based access control'], ['policy', 'Vault access policy']]} aria-label={`Permission model of ${kv.name}`}
            onChange={(v) => ex((s) => azureApi.updateKeyvault(s, kv.name, String(v === 'rbac')), 'Permission model updated')} /></Field>
          <div className="font-semibold mt-3 mb-1">Access policies {kv.rbac_authorization && <span className="text-amber-700 font-normal">(ignored: this vault uses Azure RBAC)</span>}</div>
          <ul className="space-y-1">{(kv.access_policies || []).map((p) => (
            <li key={p.principal} className="flex items-center gap-2"><span className="font-mono">{p.principal}</span> secrets: {p.secret_permissions.join(', ')}
              <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((s) => azureApi.kvDeletePolicy(s, kv.name, p.principal), 'Policy removed')}>Remove</button></li>))}</ul>
          <div className="flex gap-2 items-end mt-2 flex-wrap">
            <Field label="Principal"><input className={inp} value={pol.principal} aria-label={`Policy principal for ${kv.name}`} onChange={(e) => setPol({ ...pol, principal: e.target.value })} /></Field>
            <label className="inline-flex items-center gap-1"><input type="checkbox" checked={pol.get} aria-label="Secret permission get" onChange={(e) => setPol({ ...pol, get: e.target.checked })} />get</label>
            <label className="inline-flex items-center gap-1"><input type="checkbox" checked={pol.list} aria-label="Secret permission list" onChange={(e) => setPol({ ...pol, list: e.target.checked })} />list</label>
            <button type="button" className="az-btn-sm" disabled={busy || !pol.principal} onClick={() => ex((s) => azureApi.kvSetPolicy(s, kv.name, pol.principal, [pol.get && 'get', pol.list && 'list'].filter(Boolean)), 'Policy saved')}>Add policy</button>
          </div>
        </div>
        <div>
          <div className="font-semibold mb-1">Secrets</div>
          <ul className="mb-3">{(kv.secrets || []).map((s) => <li key={s.name} className="font-mono">{s.name}</li>)}</ul>
          <div className="font-semibold mb-1">Test access as an identity</div>
          <div className="flex gap-2 items-end flex-wrap">
            <Field label="Principal"><input list={`kvp-${kv.name}`} className={inp} value={probe.principal} aria-label={`Test principal for ${kv.name}`} onChange={(e) => setProbe({ ...probe, principal: e.target.value })} /><datalist id={`kvp-${kv.name}`}>{principals.map((p) => <option key={p} value={p} />)}</datalist></Field>
            <Field label="Operation"><Sel value={probe.op} onChange={(v) => setProbe({ ...probe, op: v })} options={[['getSecret', 'Get secret'], ['listSecrets', 'List secrets'], ['setSecret', 'Set secret']]} aria-label={`Test operation for ${kv.name}`} /></Field>
            <button type="button" className="az-btn-primary" disabled={busy || !probe.principal} onClick={async () => { const r = await ex((s) => azureApi.kvProbe(s, kv.name, probe.principal, probe.op)); setOut(r?.result ? { ok: r.result.ok, text: `HTTP ${r.result.status} ${r.result.code}: ${r.result.message}${r.result.detail ? `\n${r.result.detail}` : ''}` } : summarize(r)) }}>Test</button>
          </div>
          <Out text={out.text} ok={out.ok} testid={`kv-out-${kv.name}`} />
        </div>
      </div>
    </Panel>
  )
}
function KeyVaultLab(props) {
  return <div className="space-y-3"><h2 className="text-lg font-semibold">Key vaults</h2>{(props.st.key_vaults || EMPTY).map((kv) => <VaultCard key={kv.name} kv={kv} {...props} />)}</div>
}

// ── IAM ───────────────────────────────────────────────────────────────────────────────────────────────────────
function IamLab({ st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const roles = st.views?.roles || ['Reader', 'Contributor', 'Owner']
  const scopes = [[`/subscriptions/${SUB}`, 'Subscription']]
    .concat((st.resource_groups || EMPTY).map((g) => [`/subscriptions/${SUB}/resourceGroups/${g.name}`, `Resource group ${g.name}`]))
    .concat((st.vms || EMPTY).map((v) => [`/subscriptions/${SUB}/resourceGroups/${v.resource_group}/providers/Microsoft.Compute/virtualMachines/${v.name}`, `VM ${v.name}`]))
    .concat((st.storage_accounts || EMPTY).map((a) => [`/subscriptions/${SUB}/resourceGroups/${a.resource_group}/providers/Microsoft.Storage/storageAccounts/${a.name}`, `Storage ${a.name}`]))
    .concat((st.key_vaults || EMPTY).map((k) => [`/subscriptions/${SUB}/resourceGroups/${k.resource_group}/providers/Microsoft.KeyVault/vaults/${k.name}`, `Key vault ${k.name}`]))
  const [add, setAdd] = useState({ principal: '', role: 'Reader', scope: scopes[0][0] })
  const [chk, setChk] = useState({ principal: '', action: 'Microsoft.Compute/virtualMachines/restart/action', scope: scopes[0][0], data: false })
  const [out, setOut] = useState({ ok: true, text: '' })
  const principals = [...new Set((st.role_assignments || EMPTY).map((r) => r.principal))]
  return (
    <div className="space-y-3">
      <h2 className="text-lg font-semibold">Access control (IAM)</h2>
      <SimDataTable rowKey="id" columns={[
        { key: 'principal', label: 'Principal', sortable: true }, { key: 'role', label: 'Role', sortable: true },
        { key: 'scope', label: 'Scope', render: (r) => <span className="font-mono text-[11px] break-all">{r.scope.replace(`/subscriptions/${SUB}`, '/subscription')}</span> },
        { key: 'actions', label: '', render: (r) => <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((s) => azureApi.removeRoleAssignment(s, r.id), 'Role assignment removed')}>Remove</button> },
      ]} searchKeys={['principal', 'role', 'scope']} rows={st.role_assignments || EMPTY} pageSize={20} />
      <Panel title="Add role assignment">
        <div className="flex gap-2 items-end flex-wrap">
          <Field label="Principal"><input list="iam-principals" className={inp} value={add.principal} aria-label="Assignment principal" onChange={(e) => setAdd({ ...add, principal: e.target.value })} /></Field>
          <Field label="Role"><Sel value={add.role} onChange={(v) => setAdd({ ...add, role: v })} options={roles} aria-label="Assignment role" /></Field>
          <Field label="Scope"><Sel value={add.scope} onChange={(v) => setAdd({ ...add, scope: v })} options={scopes} aria-label="Assignment scope" /></Field>
          <button type="button" className="az-btn-primary" disabled={busy || !add.principal} onClick={() => ex((s) => azureApi.assignRole(s, add.principal, add.role, add.scope), 'Role assigned')}>Assign</button>
        </div>
        <datalist id="iam-principals">{principals.map((p) => <option key={p} value={p} />)}</datalist>
      </Panel>
      <Panel title="Check access">
        <div className="flex gap-2 items-end flex-wrap">
          <Field label="Principal"><input list="iam-principals" className={inp} value={chk.principal} aria-label="Check access principal" onChange={(e) => setChk({ ...chk, principal: e.target.value })} /></Field>
          <Field label="Action"><input className={`${inp} w-96 font-mono`} value={chk.action} aria-label="Check access action" onChange={(e) => setChk({ ...chk, action: e.target.value })} /></Field>
          <Field label="Scope"><Sel value={chk.scope} onChange={(v) => setChk({ ...chk, scope: v })} options={scopes} aria-label="Check access scope" /></Field>
          <label className="text-xs inline-flex items-center gap-1"><input type="checkbox" checked={chk.data} aria-label="Data action" onChange={(e) => setChk({ ...chk, data: e.target.checked })} />Data action</label>
          <button type="button" className="az-btn-primary" disabled={busy || !chk.principal} onClick={async () => setOut(summarize(await ex((s) => azureApi.checkAccess(s, chk))))}>Check access</button>
        </div>
        <Out text={out.text} ok={out.ok} testid="az-access-output" />
      </Panel>
    </div>
  )
}

// ── Apps ──────────────────────────────────────────────────────────────────────────────────────────────────────
function AppCard({ app, st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const [kv, setKv] = useState({ name: '', value: '' })
  const [out, setOut] = useState({ ok: true, text: '' })
  const health = st.views?.app_health?.[app.name]
  const isFn = app.kind === 'function'
  const show = async (p) => setOut(summarize(await p))
  return (
    <Panel title={`${app.name}  ${isFn ? '(Function App)' : '(App Service)'}`} actions={health && <SimStatusBadge status={health.status === 200 ? 'success' : 'error'} label={`${health.status} ${health.message}`} />}>
      <div className="text-xs text-slate-600 mb-2">{app.url} · {app.runtime}{isFn ? ` · deployed code: ${app.code_language}` : ` · container listens on ${app.container_port}`}{health?.queue_depth != null ? ` · queue invoices-in depth ${health.queue_depth}` : ''}</div>
      <table className="w-full text-xs mb-2" data-testid={`settings-${app.name}`}>
        <thead><tr className="text-left text-slate-500"><th>Application setting</th><th>Value</th><th /></tr></thead>
        <tbody>{(app.app_settings || []).map((s) => (
          <tr key={s.name} className="border-t border-slate-100"><td className="py-1 font-mono">{s.name}</td><td className="font-mono break-all">{s.value}</td>
            <td><button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => { setKv({ name: s.name, value: s.value }) }}>Edit</button>{' '}
              <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((x) => azureApi.setAppSettings(x, app.name, {}, [s.name]), 'Setting removed')}>Delete</button></td></tr>))}</tbody>
      </table>
      <div className="flex gap-2 items-end flex-wrap">
        <Field label="Name"><input className={`${inp} font-mono`} value={kv.name} aria-label={`Setting name for ${app.name}`} onChange={(e) => setKv({ ...kv, name: e.target.value })} /></Field>
        <Field label="Value"><input className={`${inp} font-mono w-80`} value={kv.value} aria-label={`Setting value for ${app.name}`} onChange={(e) => setKv({ ...kv, value: e.target.value })} /></Field>
        <button type="button" className="az-btn-sm" disabled={busy || !kv.name} onClick={() => { ex((x) => azureApi.setAppSettings(x, app.name, { [kv.name]: kv.value }), 'Setting saved'); setKv({ name: '', value: '' }) }}>Save setting</button>
      </div>
      <div className="flex gap-2 mt-3 flex-wrap items-center">
        {!isFn && <label className="text-xs inline-flex items-center gap-1"><input type="checkbox" aria-label={`HTTPS Only on ${app.name}`} checked={!!app.https_only} disabled={busy} onChange={(e) => ex((x) => azureApi.updateWebApp(x, app.name, { https_only: String(e.target.checked) }), 'Updated')} />HTTPS Only</label>}
        <button type="button" className="az-btn-sm" disabled={busy} onClick={() => ex((x) => azureApi.restartApp(x, app.name), 'Restarted')}>Restart</button>
        <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => show(ex((x) => azureApi.appLogs(x, app.name)))}>Log stream</button>
        <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => show(ex((x) => azureApi.appProbe(x, app.name, 'https')))}>Browse (https)</button>
        {!isFn && <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => show(ex((x) => azureApi.appProbe(x, app.name, 'http')))}>Browse (http)</button>}
      </div>
      <Out text={out.text} ok={out.ok} testid={`app-out-${app.name}`} />
    </Panel>
  )
}
function AppsLab({ st, sessionId, run, busy, functions }) {
  const apps = (functions ? st.function_apps : st.web_apps) || EMPTY
  const fixture = apps.filter((a) => a.lab_app)
  const rest = apps.filter((a) => !a.lab_app)
  return (
    <div className="space-y-3">
      <h2 className="text-lg font-semibold">{functions ? 'Function apps' : 'App Services'}</h2>
      {fixture.map((a) => <AppCard key={a.name} app={a} {...{ st, sessionId, run, busy }} />)}
      {rest.length > 0 && <SimDataTable rowKey="name" columns={[{ key: 'name', label: 'Name' }, { key: 'state', label: 'State' }, { key: 'runtime', label: 'Runtime' }]} rows={rest} />}
      {!functions && (st.sql_servers || EMPTY).length > 0 && (
        <Panel title="Azure SQL servers in this subscription">
          <SimDataTable rowKey="name" columns={[{ key: 'name', label: 'Name' }, { key: 'fqdn', label: 'Server name' }, { key: 'state', label: 'State' }]} rows={st.sql_servers} />
        </Panel>)}
    </div>
  )
}

// ── Monitor ───────────────────────────────────────────────────────────────────────────────────────────────────
function MonitorLab({ st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const mon = st.monitor || { alert_rules: [], action_groups: [] }
  const alerts = Object.fromEntries((st.views?.alerts || []).map((a) => [a.name, a]))
  const metrics = st.views?.metrics || {}
  const vms = (st.vms || EMPTY).map((v) => v.name)
  const [scopeVm, setScopeVm] = useState(vms[0] || '')
  const [th, setTh] = useState({})
  const [agPick, setAgPick] = useState({})
  const [rcv, setRcv] = useState({ name: '', address: '' })
  const last = (s) => s.split('/').pop()
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Monitor</h2>
      <Panel title="Metrics (average, last 5 minutes)">
        <SimDataTable rowKey="vm" columns={[{ key: 'vm', label: 'Virtual machine' }, { key: 'cpu', label: 'Percentage CPU' }, { key: 'memory', label: 'Memory used' }]}
          rows={Object.entries(metrics).map(([vm, m]) => ({ vm, cpu: m.cpu != null ? `${m.cpu}%` : 'no data', memory: m.memory != null ? `${m.memory}%` : 'n/a' }))} />
      </Panel>
      <h3 className="text-sm font-semibold">Alert rules</h3>
      {mon.alert_rules.map((r) => {
        const a = alerts[r.name]
        return (
          <Panel key={r.name} title={r.name} actions={a && <SimStatusBadge status={a.state === 'Fired' ? 'error' : a.state === 'Normal' ? 'success' : 'warning'} label={a.state} />}>
            <div className="text-xs space-y-1" data-testid={`alert-${r.name}`}>
              <div>Condition: avg {r.metric} {r.operator} <b>{r.threshold}</b> · severity {r.severity} · every {r.frequency}</div>
              <div>Scopes: {r.scopes.map(last).join(', ') || '(none)'} · Action groups: {r.action_groups.join(', ') || '(none)'}</div>
              {a && a.reason && <div className="text-slate-500">{a.reason}</div>}
              {a && a.state === 'Fired' && <div>Fired on {a.fired_on.join(', ')}; notified: {a.notified.join(', ') || 'nobody'}</div>}
            </div>
            <div className="flex gap-2 items-end flex-wrap mt-2">
              <label className="text-xs inline-flex items-center gap-1"><input type="checkbox" aria-label={`Enable rule ${r.name}`} checked={!!r.enabled} disabled={busy} onChange={(e) => ex((s) => azureApi.updateAlertRule(s, r.name, { enabled: String(e.target.checked) }), 'Rule updated')} />Enabled</label>
              <Field label="Operator"><Sel value={r.operator} onChange={(v) => ex((s) => azureApi.updateAlertRule(s, r.name, { operator: v }), 'Operator updated')} options={['GreaterThan', 'GreaterThanOrEqual', 'LessThan', 'LessThanOrEqual', 'Equals']} aria-label={`Operator of ${r.name}`} disabled={busy} /></Field>
              <Field label="Threshold"><input className={`${inp} w-20`} type="number" value={th[r.name] ?? r.threshold} aria-label={`Threshold of ${r.name}`} onChange={(e) => setTh({ ...th, [r.name]: e.target.value })} /></Field>
              <button type="button" className="az-btn-sm" disabled={busy} onClick={() => ex((s) => azureApi.updateAlertRule(s, r.name, { threshold: Number(th[r.name] ?? r.threshold) }), 'Threshold saved')}>Save threshold</button>
              <Field label="Scope"><Sel value={scopeVm} onChange={setScopeVm} options={vms} aria-label={`Scope VM for ${r.name}`} /></Field>
              <button type="button" className="az-btn-sm" disabled={busy || !scopeVm} onClick={() => ex((s) => azureApi.updateAlertRule(s, r.name, { add_scopes: [scopeVm] }), 'Scope added')}>Add scope</button>
              <button type="button" className="az-btn-sm az-btn-outline" disabled={busy || !scopeVm} onClick={() => ex((s) => azureApi.updateAlertRule(s, r.name, { remove_scopes: [scopeVm] }), 'Scope removed')}>Remove scope</button>
            </div>
            <div className="flex gap-2 items-end flex-wrap mt-2">
              <Field label="Action group"><Sel value={agPick[r.name] ?? (mon.action_groups[0]?.name || '')} onChange={(v) => setAgPick({ ...agPick, [r.name]: v })} options={mon.action_groups.map((g) => g.name)} aria-label={`Action group for ${r.name}`} /></Field>
              <button type="button" className="az-btn-sm" disabled={busy || !mon.action_groups.length} onClick={() => ex((s) => azureApi.updateAlertRule(s, r.name, { add_action_groups: [agPick[r.name] ?? mon.action_groups[0]?.name] }), 'Action group attached')}>Attach action group</button>
              <button type="button" className="az-btn-sm az-btn-outline" disabled={busy || !mon.action_groups.length} onClick={() => ex((s) => azureApi.updateAlertRule(s, r.name, { remove_action_groups: [agPick[r.name] ?? mon.action_groups[0]?.name] }), 'Action group detached')}>Detach action group</button>
            </div>
          </Panel>)
      })}
      <h3 className="text-sm font-semibold">Action groups</h3>
      {mon.action_groups.map((g) => (
        <Panel key={g.name} title={g.name}>
          <ul className="text-xs space-y-1" data-testid={`ag-${g.name}`}>{g.receivers.map((x) => (
            <li key={x.name} className="flex items-center gap-2">{x.type}: <span className="font-mono">{x.address}</span> {x.enabled ? '' : <SimStatusBadge status="warning" label="disabled" />}
              <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((s) => azureApi.updateActionGroup(s, g.name, { remove_receiver: x.name }), 'Receiver removed')}>Remove</button></li>))}</ul>
          <div className="flex gap-2 items-end mt-2 flex-wrap">
            <Field label="Receiver name"><input className={inp} value={rcv.name} aria-label={`Receiver name for ${g.name}`} onChange={(e) => setRcv({ ...rcv, name: e.target.value })} /></Field>
            <Field label="Email address"><input className={`${inp} w-64`} value={rcv.address} aria-label={`Receiver email for ${g.name}`} onChange={(e) => setRcv({ ...rcv, address: e.target.value })} /></Field>
            <button type="button" className="az-btn-sm" disabled={busy || !rcv.name || !rcv.address} onClick={() => { ex((s) => azureApi.updateActionGroup(s, g.name, { add_receiver: { name: rcv.name, type: 'email', address: rcv.address } }), 'Receiver added'); setRcv({ name: '', address: '' }) }}><Plus size={11} /> Add email receiver</button>
          </div>
        </Panel>))}
    </div>
  )
}

export const GRADED_NAV = [
  { key: 'netwatcher', label: 'Network Watcher' },
  { key: 'monitor', label: 'Monitor' },
  { key: 'costs', label: 'Cost analysis' },
]

/** Returns the page for a nav key when the session is a graded lab, else null (the default pages render). */
export function renderAzureLabPage({ nav, st, sessionId, run, busy }) {
  const props = { st, sessionId, run, busy }
  switch (nav) {
    case 'vms': return <VmsLab {...props} />
    case 'networking': return <NetworkingLab {...props} />
    case 'netwatcher': return <NetWatcherLab {...props} />
    case 'disks': return <DisksLab {...props} />
    case 'storage': return <StorageLab {...props} />
    case 'keyvault': return <KeyVaultLab {...props} />
    case 'iam': return <IamLab {...props} />
    case 'appservice': return <AppsLab {...props} />
    case 'functions': return <AppsLab {...props} functions />
    case 'monitor': return <MonitorLab {...props} />
    case 'costs': return <CostsLab {...props} />
    default: return null
  }
}
