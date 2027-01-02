import { useState } from 'react'
import { Plus } from 'lucide-react'
import { azureApi } from '../../api/azure'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'

/* Pages for graded Azure labs (state.graded): VMs with stopped vs deallocated, networking (NSGs, subnets, peering, route
   tables), Network Watcher, disks, storage firewall + SAS, Key Vault, IAM, App Service / Functions, Monitor and cost.
   Every control sends the same engine action the az CLI uses, so portal, Cloud Shell and grader share one state. */

const inp = 'border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900'
const SIZES = [
  ['Standard_B1s', 1, 1], ['Standard_B2s', 2, 4], ['Standard_B2ms', 2, 8], ['Standard_D2s_v5', 2, 8],
  ['Standard_D4s_v5', 4, 16], ['Standard_D8s_v5', 8, 32], ['Standard_E2s_v5', 2, 16], ['Standard_E4s_v5', 4, 32], ['Standard_F2s_v2', 2, 4],
]
const ENDPOINTS = ['Microsoft.Storage', 'Microsoft.KeyVault', 'Microsoft.Sql']
const EMPTY = Object.freeze([])
const errRes = (e) => ({ ok: false, error: e?.response?.data?.error || 'Request failed' })

function Field({ label, children, className = '' }) {
  return <label className={`block text-[11px] text-slate-600 ${className}`}>{label}<div className="mt-0.5">{children}</div></label>
}
function Sel({ value, onChange, options, ...rest }) {
  return (
    <select className={inp} value={value} onChange={(e) => onChange(e.target.value)} {...rest}>
      {options.map((o) => (Array.isArray(o) ? <option key={o[0]} value={o[0]}>{o[1]}</option> : <option key={o} value={o}>{o || '(none)'}</option>))}
    </select>
  )
}
function Out({ text, ok, testid }) {
  if (!text) return null
  return <pre data-testid={testid} className={`mt-2 text-[11px] whitespace-pre-wrap rounded p-2 border ${ok ? 'bg-emerald-50 border-emerald-200 text-emerald-900' : 'bg-red-50 border-red-200 text-red-900'}`}>{text}</pre>
}
function Panel({ title, children, actions }) {
  return (
    <div className="az-panel mb-3">
      <div className="flex items-center justify-between mb-2 flex-wrap gap-2">
        <div className="font-semibold text-sm">{title}</div>
        <div className="flex gap-2 flex-wrap">{actions}</div>
      </div>
      {children}
    </div>
  )
}

function useExec(sessionId, run) {
  return (fn, msg) => run(() => fn(sessionId).catch(errRes), msg)
}
const summarize = (res) => {
  if (!res) return { ok: false, text: 'Request failed' }
  if (res.ok === false) return { ok: false, text: `ERROR: ${res.error || 'failed'}` }
  const chain = res.result?.evaluated ? `\n${res.result.evaluated.map((e) => `  ${e.layer} NSG ${e.nsg}: ${e.rule} -> ${e.access}`).join('\n')}` : ''
  const steps = res.result?.steps ? `\n${res.result.steps.map((s) => `  ${s}`).join('\n')}` : ''
  const detail = res.result?.detail ? `\n${res.result.detail}` : ''
  const logs = res.result?.logs && !res.message?.includes(res.result.logs[0] || '\u0000') ? `\n${res.result.logs.join('\n')}` : ''
  const rows = res.routes ? `\n${res.routes.map((r) => `  ${r.source} ${r.state} ${r.prefix} -> ${r.next_hop_type}${r.next_hop_ip ? ` ${r.next_hop_ip}` : ''}${r.name ? ` (${r.name})` : ''}`).join('\n')}` : ''
  return { ok: true, text: `${res.message || 'OK'}${chain}${steps}${detail}${logs}${rows}` }
}

// ── Virtual machines ──────────────────────────────────────────────────────────────────────────────────────────
function VmsLab({ st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const [sizeVm, setSizeVm] = useState(null)
  const [size, setSize] = useState('')
  const vms = st.vms || EMPTY
  const metrics = st.views?.metrics || {}
  const bill = Object.fromEntries((st.views?.billing?.items || []).filter((i) => i.type === 'Virtual machine compute').map((i) => [i.resource, i.monthly]))
  const badge = (p) => (p === 'running' ? <SimStatusBadge status="success" label="Running" />
    : p === 'stopped' ? <SimStatusBadge status="warning" label="Stopped (still billed)" />
      : <SimStatusBadge status="error" label="Stopped (deallocated)" />)
  return (
    <div className="space-y-3">
      <h2 className="text-lg font-semibold">Virtual machines</h2>
      <SimDataTable rowKey="name" columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'power_state', label: 'Status', render: (r) => badge(r.power_state) },
        { key: 'size', label: 'Size', sortable: true },
        { key: 'zone', label: 'Zone', render: (r) => r.zone || '—' },
        { key: 'private_ip', label: 'Private IP' },
        { key: 'public_ip', label: 'Public IP', render: (r) => r.public_ip || '—' },
        { key: 'cpu', label: 'CPU', render: (r) => (metrics[r.name]?.cpu != null ? `${metrics[r.name].cpu}%` : '—') },
        { key: 'cost', label: 'Compute / month', render: (r) => `$${(bill[r.name] ?? 0).toFixed(2)}` },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            {r.power_state !== 'running' && <button type="button" className="az-btn-sm" disabled={busy} onClick={() => ex((s) => azureApi.startVm(s, r.name), 'Started')}>Start</button>}
            {r.power_state === 'running' && <button type="button" className="az-btn-sm" disabled={busy} onClick={() => ex((s) => azureApi.restartVm(s, r.name), 'Restarted')}>Restart</button>}
            {r.power_state !== 'deallocated' && <button type="button" className="az-btn-sm" disabled={busy} title="Releases the compute: billing stops" onClick={() => ex((s) => azureApi.deallocateVm(s, r.name), 'Deallocated')}>Stop (deallocate)</button>}
            {r.power_state === 'running' && <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} title="Shuts the OS down from inside the guest: compute stays allocated and billed" onClick={() => ex((s) => azureApi.stopVm(s, r.name), 'OS shut down')}>OS shutdown</button>}
            <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => { setSizeVm(r); setSize(r.size) }}>Size</button>
          </div>
        ) },
      ]} searchKeys={['name', 'power_state', 'size']} rows={vms} />
      <p className="text-xs text-slate-500">Stopped (still billed) means the OS is off but the compute is allocated. Only Stopped (deallocated) releases it and stops compute billing.</p>
      <SimModal shellClass="az-shell" open={!!sizeVm} onClose={() => setSizeVm(null)} title={`${sizeVm?.name || ''} — Size`}
        footer={<><button type="button" className="text-sm px-3" onClick={() => setSizeVm(null)}>Cancel</button>
          <button type="button" className="az-btn-primary" disabled={busy} onClick={() => { ex((s) => azureApi.resizeVm(s, sizeVm.name, size), 'Resized'); setSizeVm(null) }}>Resize</button></>}>
        <p className="text-xs mb-2">Current: <span className="font-mono">{sizeVm?.size}</span>. A running VM restarts to apply the new size.</p>
        <Sel value={size} onChange={setSize} options={SIZES.map(([n, c, m]) => [n, `${n} (${c} vCPU, ${m} GiB)`])} aria-label="New size" />
      </SimModal>
    </div>
  )
}

// ── Networking ────────────────────────────────────────────────────────────────────────────────────────────────
function RuleForm({ initial, onSubmit, onCancel, isNew }) {
  const [f, setF] = useState(initial)
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }))
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2">
        <Field label="Name"><input className={`${inp} w-full`} value={f.name} disabled={!isNew} onChange={(e) => set('name')(e.target.value)} aria-label="Rule name" /></Field>
        <Field label="Priority (100 to 4096, lower runs first)"><input className={`${inp} w-full`} type="number" value={f.priority} onChange={(e) => set('priority')(e.target.value)} aria-label="Rule priority" /></Field>
        <Field label="Direction"><Sel value={f.direction || 'Inbound'} onChange={set('direction')} options={['Inbound', 'Outbound']} aria-label="Rule direction" disabled={!isNew} /></Field>
        <Field label="Source (*, tag, IP or CIDR)"><input className={`${inp} w-full font-mono`} value={f.source} onChange={(e) => set('source')(e.target.value)} aria-label="Rule source" /></Field>
        <Field label="Destination (*, tag, IP or CIDR)"><input className={`${inp} w-full font-mono`} value={f.destination || '*'} onChange={(e) => set('destination')(e.target.value)} aria-label="Rule destination" /></Field>
        <Field label="Destination ports (80, 80,443, 1000-2000, *)"><input className={`${inp} w-full font-mono`} value={f.destination_port} onChange={(e) => set('destination_port')(e.target.value)} aria-label="Rule ports" /></Field>
        <Field label="Protocol"><Sel value={f.protocol} onChange={set('protocol')} options={['TCP', 'UDP', 'ICMP', '*']} aria-label="Rule protocol" /></Field>
        <Field label="Action"><Sel value={f.access} onChange={set('access')} options={['Allow', 'Deny']} aria-label="Rule action" /></Field>
      </div>
      <div className="flex justify-end gap-2">
        <button type="button" className="text-sm px-3" onClick={onCancel}>Cancel</button>
        <button type="button" className="az-btn-primary" onClick={() => onSubmit(f)}>{isNew ? 'Add' : 'Save'}</button>
      </div>
    </div>
  )
}

function NetworkingLab({ st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const [ruleModal, setRuleModal] = useState(null) // {nsg, rule|null}
  const [peer, setPeer] = useState({ vnet: '', name: '', remote: '' })
  const [route, setRoute] = useState({ rt: '', name: '', prefix: '', type: 'VirtualAppliance', ip: '' })
  const [newRt, setNewRt] = useState('')
  const nsgs = st.nsgs || EMPTY
  const nsgNames = ['', ...nsgs.map((n) => n.name)]
  const rts = st.route_tables || EMPTY
  const vnets = st.vnets || EMPTY
  const vms = st.vms || EMPTY

  const saveRule = (f) => {
    const { nsg, rule } = ruleModal
    const fields = { priority: Number(f.priority), access: f.access, protocol: f.protocol, source: f.source, destination: f.destination || '*', destination_port: f.destination_port }
    if (rule) ex((s) => azureApi.updateNsgRule(s, nsg, rule.name, fields), 'Rule updated')
    else ex((s) => azureApi.addNsgRule(s, nsg, { name: f.name, direction: f.direction || 'Inbound', ...fields }), 'Rule added')
    setRuleModal(null)
  }
  const toggleEp = (vn, sn, ep) => {
    const cur = sn.service_endpoints || []
    const next = cur.includes(ep) ? cur.filter((x) => x !== ep) : [...cur, ep]
    ex((s) => azureApi.updateSubnet(s, { vnet: vn.name, subnet: sn.name, service_endpoints: next }), 'Service endpoints updated')
  }
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Virtual networks</h2>
      {vnets.map((vn) => (
        <Panel key={vn.name} title={`${vn.name}  ${vn.address_space}`}>
          <table className="w-full text-xs mb-3">
            <thead><tr className="text-left text-slate-500"><th>Subnet</th><th>Prefix</th><th>NSG</th><th>Route table</th><th>Service endpoints</th></tr></thead>
            <tbody>
              {(vn.subnets || []).map((sn) => (
                <tr key={sn.name} className="border-t border-slate-100" data-testid={`subnet-${sn.name}`}>
                  <td className="py-1 font-mono">{sn.name}</td>
                  <td className="font-mono">{sn.address_prefix}</td>
                  <td><Sel value={sn.nsg || ''} options={nsgNames} aria-label={`NSG of ${sn.name}`} onChange={(v) => ex((s) => azureApi.associateNsg(s, { vnet: vn.name, subnet: sn.name, nsg_name: v }), 'NSG association updated')} /></td>
                  <td><Sel value={sn.route_table || ''} options={['', ...rts.map((r) => r.name)]} aria-label={`Route table of ${sn.name}`} onChange={(v) => ex((s) => azureApi.updateSubnet(s, { vnet: vn.name, subnet: sn.name, route_table: v }), 'Route table updated')} /></td>
                  <td className="space-x-2">{ENDPOINTS.map((ep) => (
                    <label key={ep} className="inline-flex items-center gap-1"><input type="checkbox" aria-label={`${ep} endpoint on ${sn.name}`} checked={(sn.service_endpoints || []).includes(ep)} disabled={busy} onChange={() => toggleEp(vn, sn, ep)} />{ep.replace('Microsoft.', '')}</label>
                  ))}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="text-xs font-semibold mb-1">Peerings</div>
          <table className="w-full text-xs">
            <thead><tr className="text-left text-slate-500"><th>Name</th><th>Remote virtual network</th><th>Peering state</th><th /></tr></thead>
            <tbody>
              {(vn.peerings || []).map((p) => (
                <tr key={p.name} className="border-t border-slate-100" data-testid={`peering-${vn.name}-${p.name}`}>
                  <td className="py-1 font-mono">{p.name}</td><td>{p.remote_vnet}</td>
                  <td><SimStatusBadge status={p.state === 'Connected' ? 'success' : 'warning'} label={p.state} /></td>
                  <td><button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((s) => azureApi.deletePeering(s, vn.name, p.name), 'Peering deleted')}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex gap-2 items-end mt-2 flex-wrap">
            <Field label="New peering name"><input className={inp} value={peer.vnet === vn.name ? peer.name : ''} placeholder="peer-a-to-b" aria-label={`New peering name on ${vn.name}`} onChange={(e) => setPeer({ vnet: vn.name, name: e.target.value, remote: peer.vnet === vn.name ? peer.remote : '' })} /></Field>
            <Field label="Remote virtual network"><Sel value={peer.vnet === vn.name ? peer.remote : ''} options={['', ...vnets.filter((v) => v.name !== vn.name).map((v) => v.name)]} aria-label={`Remote network for ${vn.name}`} onChange={(v) => setPeer({ vnet: vn.name, name: peer.vnet === vn.name ? peer.name : '', remote: v })} /></Field>
            <button type="button" className="az-btn-sm" disabled={busy || peer.vnet !== vn.name || !peer.name || !peer.remote}
              onClick={() => ex((s) => azureApi.createPeering(s, { vnet: vn.name, name: peer.name, remote_vnet: peer.remote }), 'Peering created')}><Plus size={11} /> Add peering</button>
          </div>
        </Panel>
      ))}

      <h2 className="text-lg font-semibold">Route tables</h2>
      {rts.map((rt) => (
        <Panel key={rt.name} title={rt.name}>
          <table className="w-full text-xs">
            <thead><tr className="text-left text-slate-500"><th>Route</th><th>Address prefix</th><th>Next hop type</th><th>Next hop IP</th><th /></tr></thead>
            <tbody>
              {rt.routes.map((r) => (
                <tr key={r.name} className="border-t border-slate-100" data-testid={`route-${rt.name}-${r.name}`}>
                  <td className="py-1 font-mono">{r.name}</td><td className="font-mono">{r.prefix}</td><td>{r.next_hop_type}</td><td className="font-mono">{r.next_hop_ip || '—'}</td>
                  <td><button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((s) => azureApi.deleteRoute(s, rt.name, r.name), 'Route deleted')}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex gap-2 items-end mt-2 flex-wrap">
            <Field label="Route name"><input className={inp} aria-label={`Route name for ${rt.name}`} value={route.rt === rt.name ? route.name : ''} onChange={(e) => setRoute({ ...route, rt: rt.name, name: e.target.value })} /></Field>
            <Field label="Prefix"><input className={`${inp} font-mono`} aria-label={`Route prefix for ${rt.name}`} value={route.rt === rt.name ? route.prefix : ''} onChange={(e) => setRoute({ ...route, rt: rt.name, prefix: e.target.value })} /></Field>
            <Field label="Next hop type"><Sel value={route.type} onChange={(v) => setRoute({ ...route, rt: rt.name, type: v })} options={['VirtualAppliance', 'None', 'Internet', 'VnetLocal', 'VirtualNetworkGateway']} aria-label={`Next hop type for ${rt.name}`} /></Field>
            <Field label="Next hop IP"><input className={`${inp} font-mono`} aria-label={`Next hop IP for ${rt.name}`} value={route.rt === rt.name ? route.ip : ''} onChange={(e) => setRoute({ ...route, rt: rt.name, ip: e.target.value })} /></Field>
            <button type="button" className="az-btn-sm" disabled={busy || route.rt !== rt.name || !route.name || !route.prefix}
              onClick={() => ex((s) => azureApi.addRoute(s, { route_table: rt.name, name: route.name, prefix: route.prefix, next_hop_type: route.type, next_hop_ip: route.ip }), 'Route added')}><Plus size={11} /> Add route</button>
          </div>
        </Panel>
      ))}
      <div className="flex gap-2 items-end">
        <Field label="New route table"><input className={inp} value={newRt} aria-label="New route table name" onChange={(e) => setNewRt(e.target.value)} /></Field>
        <button type="button" className="az-btn-sm" disabled={busy || !newRt} onClick={() => { ex((s) => azureApi.createRouteTable(s, newRt), 'Route table created'); setNewRt('') }}><Plus size={11} /> Create</button>
      </div>

      <h2 className="text-lg font-semibold">Network security groups</h2>
      {nsgs.map((nsg) => (
        <Panel key={nsg.name} title={nsg.name} actions={
          <button type="button" className="az-btn-sm" onClick={() => setRuleModal({ nsg: nsg.name, rule: null })}><Plus size={11} /> Add security rule</button>}>
          <div className="overflow-x-auto"><table className="w-full text-xs [&_th]:pr-3 [&_td]:pr-3 [&_th]:whitespace-nowrap">
            <thead><tr className="text-left text-slate-500"><th>Priority</th><th>Name</th><th>Direction</th><th>Protocol</th><th>Source</th><th>Destination</th><th>Destination ports</th><th>Action</th><th /></tr></thead>
            <tbody>
              {[...(nsg.rules || [])].sort((a, b) => (a.direction === b.direction ? a.priority - b.priority : a.direction < b.direction ? 1 : -1)).map((r) => (
                <tr key={`${r.direction}-${r.name}`} className={`border-t border-slate-100 ${r.system ? 'text-slate-400' : ''}`} data-testid={`rule-${nsg.name}-${r.name}`}>
                  <td className="py-1 font-mono">{r.priority}</td><td>{r.name}</td><td>{r.direction}</td><td>{r.protocol}</td>
                  <td className="font-mono">{r.source || '*'}</td><td className="font-mono">{r.destination || '*'}</td><td className="font-mono">{r.destination_port}</td>
                  <td><SimStatusBadge status={r.access === 'Allow' ? 'success' : 'error'} label={r.access} /></td>
                  <td className="space-x-1 whitespace-nowrap">{!r.system && <>
                    <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => setRuleModal({ nsg: nsg.name, rule: r })}>Edit</button>
                    <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => ex((s) => azureApi.removeNsgRule(s, nsg.name, r.name), 'Rule removed')}>Delete</button></>}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
        </Panel>
      ))}
      <Panel title="Network interface NSGs (applied after the subnet NSG for inbound traffic)">
        <table className="w-full text-xs"><tbody>
          {vms.map((v) => (
            <tr key={v.name} className="border-t border-slate-100"><td className="py-1 font-mono">{v.name}-nic</td><td>{v.name}</td>
              <td><Sel value={v.nic_nsg || ''} options={nsgNames} aria-label={`NIC NSG of ${v.name}`} onChange={(val) => ex((s) => azureApi.associateNsg(s, { vm_name: v.name, nsg_name: val }), 'NIC NSG updated')} /></td></tr>
          ))}
        </tbody></table>
      </Panel>
      <SimModal shellClass="az-shell" open={!!ruleModal} onClose={() => setRuleModal(null)} title={ruleModal?.rule ? `Edit rule ${ruleModal.rule.name}` : `Add security rule — ${ruleModal?.nsg || ''}`}>
        {ruleModal && <RuleForm key={`${ruleModal.nsg}-${ruleModal.rule?.name || 'new'}`} isNew={!ruleModal.rule} onCancel={() => setRuleModal(null)} onSubmit={saveRule}
          initial={ruleModal.rule ? { ...ruleModal.rule, priority: ruleModal.rule.priority } : { name: 'AllowRule', direction: 'Inbound', priority: 200, source: '*', destination: '*', destination_port: '22', protocol: 'TCP', access: 'Allow' }} />}
      </SimModal>
    </div>
  )
}

// ── Network Watcher ───────────────────────────────────────────────────────────────────────────────────────────
function NetWatcherLab({ st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const vms = (st.vms || EMPTY).map((v) => v.name)
  const [flow, setFlow] = useState({ vm: vms[0] || '', direction: 'Inbound', protocol: 'TCP', remote: '203.0.113.25', port: '22' })
  const [conn, setConn] = useState({ src: vms[0] || '', dest: vms[1] || '', port: '443' })
  const [hop, setHop] = useState({ vm: vms[0] || '', dest: '10.0.1.4' })
  const [effVm, setEffVm] = useState(vms[0] || '')
  const [out, setOut] = useState({ ok: true, text: '' })
  const show = async (p) => { const r = await p; setOut(summarize(r)) }
  const recent = [...(st.az_evidence || EMPTY)].filter((e) => ['ip_flow', 'connectivity', 'next_hop', 'effective_routes'].includes(e.kind)).slice(-6).reverse()
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Network Watcher</h2>
      <Panel title="IP flow verify">
        <div className="flex gap-2 items-end flex-wrap">
          <Field label="Virtual machine"><Sel value={flow.vm} onChange={(v) => setFlow({ ...flow, vm: v })} options={vms} aria-label="IP flow VM" /></Field>
          <Field label="Direction"><Sel value={flow.direction} onChange={(v) => setFlow({ ...flow, direction: v })} options={['Inbound', 'Outbound']} aria-label="IP flow direction" /></Field>
          <Field label="Protocol"><Sel value={flow.protocol} onChange={(v) => setFlow({ ...flow, protocol: v })} options={['TCP', 'UDP']} aria-label="IP flow protocol" /></Field>
          <Field label="Remote IP"><input className={`${inp} font-mono`} value={flow.remote} aria-label="IP flow remote IP" onChange={(e) => setFlow({ ...flow, remote: e.target.value })} /></Field>
          <Field label="Local port"><input className={`${inp} w-20`} value={flow.port} aria-label="IP flow port" onChange={(e) => setFlow({ ...flow, port: e.target.value })} /></Field>
          <button type="button" className="az-btn-primary" disabled={busy} onClick={() => show(ex((s) => azureApi.ipFlowVerify(s, { vm_name: flow.vm, direction: flow.direction, protocol: flow.protocol, remote_ip: flow.remote, local_port: flow.port })))}>Check</button>
        </div>
      </Panel>
      <Panel title="Connection troubleshoot">
        <div className="flex gap-2 items-end flex-wrap">
          <Field label="Source VM"><Sel value={conn.src} onChange={(v) => setConn({ ...conn, src: v })} options={vms} aria-label="Connection source VM" /></Field>
          <Field label="Destination (VM or IP)"><input className={`${inp} font-mono`} value={conn.dest} aria-label="Connection destination" onChange={(e) => setConn({ ...conn, dest: e.target.value })} /></Field>
          <Field label="Destination port"><input className={`${inp} w-20`} value={conn.port} aria-label="Connection port" onChange={(e) => setConn({ ...conn, port: e.target.value })} /></Field>
          <button type="button" className="az-btn-primary" disabled={busy} onClick={() => show(ex((s) => azureApi.testConnectivity(s, { source_vm: conn.src, dest: conn.dest, port: conn.port })))}>Check</button>
        </div>
      </Panel>
      <Panel title="Next hop">
        <div className="flex gap-2 items-end flex-wrap">
          <Field label="Virtual machine"><Sel value={hop.vm} onChange={(v) => setHop({ ...hop, vm: v })} options={vms} aria-label="Next hop VM" /></Field>
          <Field label="Destination IP"><input className={`${inp} font-mono`} value={hop.dest} aria-label="Next hop destination" onChange={(e) => setHop({ ...hop, dest: e.target.value })} /></Field>
          <button type="button" className="az-btn-primary" disabled={busy} onClick={() => show(ex((s) => azureApi.nextHop(s, hop.vm, hop.dest)))}>Next hop</button>
        </div>
      </Panel>
      <Panel title="Effective routes">
        <div className="flex gap-2 items-end flex-wrap">
          <Field label="Network interface of"><Sel value={effVm} onChange={setEffVm} options={vms} aria-label="Effective routes VM" /></Field>
          <button type="button" className="az-btn-primary" disabled={busy} onClick={() => show(ex((s) => azureApi.effectiveRoutes(s, effVm)))}>Show effective routes</button>
        </div>
      </Panel>
      <Out text={out.text} ok={out.ok} testid="az-watcher-output" />
      {recent.length > 0 && (
        <Panel title="Recent diagnostics">
          <ul className="text-xs space-y-1">{recent.map((e) => <li key={e.seq} className="font-mono">{e.kind}: {e.vm || e.src} {e.access || (e.reachable === undefined ? '' : (e.reachable ? 'reachable' : 'unreachable'))} {e.rule || e.reason || ''}</li>)}</ul>
        </Panel>
      )}
    </div>
  )
}

// ── Disks ─────────────────────────────────────────────────────────────────────────────────────────────────────
function DisksLab({ st, sessionId, run, busy }) {
  const ex = useExec(sessionId, run)
  const disks = st.disks || EMPTY
  const vms = (st.vms || EMPTY).map((v) => v.name)
  const snaps = st.snapshots || EMPTY
  const [attach, setAttach] = useState(null)
  const [af, setAf] = useState({ vm: vms[0] || '', lun: '', caching: 'None' })
  const [resize, setResize] = useState(null)
  const [newSize, setNewSize] = useState('')
  const [snapName, setSnapName] = useState({})
  const [cf, setCf] = useState({ name: '', snapshot: '', zone: '', sku: 'Standard_SSD_LRS', size: '' })
  const vmOf = (name) => (st.vms || EMPTY).find((v) => v.name === name)
  return (
    <div className="space-y-3">
      <h2 className="text-lg font-semibold">Disks</h2>
      <SimDataTable rowKey="name" columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GiB` },
        { key: 'sku', label: 'SKU' },
        { key: 'zone', label: 'Zone', render: (r) => r.zone || '—' },
        { key: 'state', label: 'State', render: (r) => (
          <div className="flex flex-col gap-1 items-start">
            <SimStatusBadge status={r.state === 'Attached' ? 'success' : 'warning'} label={r.state} />
            {r.lock && <SimStatusBadge status="warning" label={`Lock: ${r.lock}`} />}
          </div>) },
        { key: 'attached_to', label: 'Attached to', render: (r) => (r.attached_to ? `${r.attached_to}${vmOf(r.attached_to)?.data_disk_luns?.[r.name] ? ` (LUN ${vmOf(r.attached_to).data_disk_luns[r.name].lun}, cache ${vmOf(r.attached_to).data_disk_luns[r.name].caching})` : ''}` : '—') },
        { key: 'tags', label: 'Tags', render: (r) => Object.entries(r.tags || {}).map(([k, v]) => `${k}=${v}`).join(', ') || '—' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            {r.state === 'Unattached' && <button type="button" className="az-btn-sm" disabled={busy} onClick={() => { setAttach(r); setAf({ vm: vms[0] || '', lun: '', caching: 'None' }) }}>Attach</button>}
            {r.state === 'Attached' && !r.os_disk && <button type="button" className="az-btn-sm" disabled={busy} onClick={() => ex((s) => azureApi.detachDisk(s, r.name), 'Detached')}>Detach</button>}
            <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} onClick={() => { setResize(r); setNewSize(String(r.size_gb)) }}>Resize</button>
            {r.state === 'Unattached' && <button type="button" className="az-btn-sm az-btn-outline" disabled={busy} title={r.lock ? `Locked: ${r.lock}` : 'Delete this disk (snapshots are kept)'} onClick={() => { if (window.confirm(`Delete disk ${r.name}? This cannot be undone.`)) ex((s) => azureApi.deleteDisk(s, r.name), 'Disk deleted') }}>Delete</button>}
          </div>) },
      ]} searchKeys={['name', 'state', 'attached_to']} rows={disks} />
      <Panel title="Snapshots">
        <SimDataTable rowKey="name" columns={[{ key: 'name', label: 'Name' }, { key: 'source_disk', label: 'Source disk' }, { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GiB` }, { key: 'created', label: 'Created' }]} rows={snaps} emptyMessage="No snapshots" />
        <div className="flex gap-2 items-end mt-2 flex-wrap">
          <Field label="Snapshot a disk"><Sel value={snapName.disk || ''} onChange={(v) => setSnapName({ ...snapName, disk: v })} options={['', ...disks.map((d) => d.name)]} aria-label="Disk to snapshot" /></Field>
          <Field label="Snapshot name"><input className={inp} value={snapName.name || ''} aria-label="Snapshot name" onChange={(e) => setSnapName({ ...snapName, name: e.target.value })} /></Field>
          <button type="button" className="az-btn-sm" disabled={busy || !snapName.disk || !snapName.name} onClick={() => ex((s) => azureApi.snapshotDisk(s, snapName.disk, snapName.name), 'Snapshot created')}>Create snapshot</button>
        </div>
      </Panel>
      <Panel title="Create disk from a snapshot or blank">
        <div className="flex gap-2 items-end flex-wrap">
          <Field label="Disk name"><input className={inp} value={cf.name} aria-label="New disk name" onChange={(e) => setCf({ ...cf, name: e.target.value })} /></Field>
          <Field label="Source snapshot"><Sel value={cf.snapshot} onChange={(v) => setCf({ ...cf, snapshot: v })} options={['', ...snaps.map((s) => s.name)]} aria-label="Source snapshot" /></Field>
          <Field label="Availability zone"><Sel value={cf.zone} onChange={(v) => setCf({ ...cf, zone: v })} options={['', '1', '2', '3']} aria-label="Disk zone" /></Field>
          <Field label="Size GiB (blank only)"><input className={`${inp} w-20`} value={cf.size} aria-label="New disk size" onChange={(e) => setCf({ ...cf, size: e.target.value })} /></Field>
          <button type="button" className="az-btn-sm" disabled={busy || !cf.name || (!cf.snapshot && !cf.size)}
            onClick={() => ex((s) => azureApi.createDisk(s, cf.name, cf.size ? Number(cf.size) : undefined, cf.sku, { source_snapshot: cf.snapshot || undefined, zone: cf.zone || undefined }), 'Disk created')}><Plus size={11} /> Create disk</button>
        </div>
      </Panel>
      <SimModal shellClass="az-shell" open={!!attach} onClose={() => setAttach(null)} title={`Attach disk — ${attach?.name || ''}`}
        footer={<><button type="button" className="text-sm px-3" onClick={() => setAttach(null)}>Cancel</button>
          <button type="button" className="az-btn-primary" disabled={busy || !af.vm} onClick={() => { ex((s) => azureApi.attachDisk(s, af.vm, attach.name, { lun: af.lun || undefined, caching: af.caching }), 'Attached'); setAttach(null) }}>Attach</button></>}>
        <div className="space-y-2">
          <Field label="Virtual machine"><Sel value={af.vm} onChange={(v) => setAf({ ...af, vm: v })} options={vms} aria-label="Attach to VM" /></Field>
          <Field label="LUN (blank = next free)"><input className={`${inp} w-24`} value={af.lun} aria-label="LUN" onChange={(e) => setAf({ ...af, lun: e.target.value })} /></Field>
          <Field label="Host caching"><Sel value={af.caching} onChange={(v) => setAf({ ...af, caching: v })} options={['None', 'ReadOnly', 'ReadWrite']} aria-label="Host caching" /></Field>
        </div>
      </SimModal>
      <SimModal shellClass="az-shell" open={!!resize} onClose={() => setResize(null)} title={`Resize disk — ${resize?.name || ''}`}
        footer={<><button type="button" className="text-sm px-3" onClick={() => setResize(null)}>Cancel</button>
          <button type="button" className="az-btn-primary" disabled={busy} onClick={() => { ex((s) => azureApi.resizeDisk(s, resize.name, Number(newSize)), 'Disk resized'); setResize(null) }}>Resize</button></>}>
        <p className="text-xs mb-2">Disks can only grow. An OS disk can be resized only while its VM is deallocated.</p>
        <Field label="New size (GiB)"><input className={`${inp} w-28`} type="number" value={newSize} aria-label="New disk size GiB" onChange={(e) => setNewSize(e.target.value)} /></Field>
      </SimModal>
    </div>
  )
}

// ── Cost ──────────────────────────────────────────────────────────────────────────────────────────────────────
function CostsLab({ st }) {
  const b = st.views?.billing || { items: [], total: 0 }
  return (
    <div className="space-y-3">
      <h2 className="text-lg font-semibold">Cost analysis (estimate)</h2>
      <SimDataTable rowKey="resource" columns={[
        { key: 'resource', label: 'Resource', sortable: true }, { key: 'type', label: 'Type' }, { key: 'state', label: 'State' },
        { key: 'monthly', label: 'Monthly estimate', render: (r) => `$${r.monthly.toFixed(2)}` }]} rows={b.items} pageSize={25} />
      <div className="text-sm font-semibold" data-testid="az-cost-total">Total estimate: ${b.total.toFixed(2)} / month</div>
      <p className="text-xs text-slate-500">{b.note} Compute stops billing only when a VM is deallocated; disks and static public IPs always bill.</p>
    </div>
  )
}

export { Field, Sel, Out, Panel, summarize, useExec, inp, EMPTY, errRes, VmsLab, NetworkingLab, NetWatcherLab, DisksLab, CostsLab }
