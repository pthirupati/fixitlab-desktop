import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useAwsStore, scoped } from '../../store/awsStore'
import { Badge, Breadcrumb, Button, EmptyState, IDCopy, Modal, Tabs } from '../../ui/primitives'
import { BASE } from '../../layout/serviceNav'
import { pressable } from '../../../../utils/a11y'

const PROTO_LABEL = { '-1': 'All', all: 'All', '6': 'TCP (6)', tcp: 'TCP (6)', '17': 'UDP (17)', udp: 'UDP (17)', '1': 'ICMP (1)' }
const protoLabel = (p) => PROTO_LABEL[String(p).toLowerCase()] || String(p)

function Shell({ crumbs, title, badge, children }) {
  return (
    <div>
      <Breadcrumb items={crumbs} />
      <div className="aws-page" style={{ paddingTop: 0 }}>
        <h1 style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16 }}>{title} {badge}</h1>
        {children}
      </div>
    </div>
  )
}

// ---------- Network ACL detail: entries, add / edit / delete, subnet associations ----------
function AclEntryForm({ aclId, initial, onDone }) {
  const createEntry = useAwsStore((s) => s.createNaclEntry)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const [f, setF] = useState(() => ({
    rule: initial?.rule ?? 120, direction: initial?.direction ?? 'inbound', protocol: initial?.protocol ?? '6', action: initial?.action ?? 'allow',
    cidr: initial?.cidr ?? '', from: initial?.from ?? 22, to: initial?.to ?? 22,
  }))
  const set = (patch) => setF((x) => ({ ...x, ...patch }))
  const save = () => {
    const rule = Number(f.rule)
    if (!Number.isInteger(rule) || rule < 1 || rule > 32766) { pushFlash('error', 'Rule number must be between 1 and 32766 (32767 is the default deny).'); return }
    if (!/^\d{1,3}(\.\d{1,3}){3}\/\d{1,2}$/.test(f.cidr.trim())) { pushFlash('error', 'Enter a CIDR block such as 198.51.100.0/24.'); return }
    const all = f.protocol === '-1'
    const res = createEntry(aclId, {
      rule, protocol: f.protocol, action: f.action, cidr: f.cidr.trim(),
      from: all ? 0 : Number(f.from), to: all ? 65535 : Number(f.to), egress: f.direction === 'outbound',
    })
    if (res?.ok === false) return
    pushFlash('info', `Saving ${f.direction} rule ${rule}...`)
    onDone()
  }
  return (
    <Modal title={initial ? `Edit ${initial.direction} rule ${initial.rule}` : 'Add network ACL rule'} onClose={onDone}
      footer={<><Button onClick={onDone}>Cancel</Button><Button variant="primary" onClick={save} data-testid="aws-acl-save">Save rule</Button></>}>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
        <div><label className="aws-label">Rule number</label>
          <input aria-label="Rule number" className="aws-input" type="number" value={f.rule} onChange={(e) => set({ rule: e.target.value })} disabled={Boolean(initial)} data-testid="aws-acl-rule" /></div>
        <div><label className="aws-label">Direction</label>
          <select aria-label="Direction" className="aws-select" value={f.direction} onChange={(e) => set({ direction: e.target.value })} disabled={Boolean(initial)} data-testid="aws-acl-direction">
            <option value="inbound">Inbound</option><option value="outbound">Outbound</option></select></div>
        <div><label className="aws-label">Protocol</label>
          <select aria-label="Protocol" className="aws-select" value={f.protocol} onChange={(e) => set({ protocol: e.target.value })} data-testid="aws-acl-protocol">
            <option value="6">TCP (6)</option><option value="17">UDP (17)</option><option value="-1">All traffic</option></select></div>
        <div><label className="aws-label">Rule action</label>
          <select aria-label="Rule action" className="aws-select" value={f.action} onChange={(e) => set({ action: e.target.value })} data-testid="aws-acl-action">
            <option value="allow">Allow</option><option value="deny">Deny</option></select></div>
        <div><label className="aws-label">Port range from</label>
          <input aria-label="Port range from" className="aws-input" type="number" value={f.from} disabled={f.protocol === '-1'} onChange={(e) => set({ from: e.target.value })} data-testid="aws-acl-from" /></div>
        <div><label className="aws-label">Port range to</label>
          <input aria-label="Port range to" className="aws-input" type="number" value={f.to} disabled={f.protocol === '-1'} onChange={(e) => set({ to: e.target.value })} data-testid="aws-acl-to" /></div>
      </div>
      <label className="aws-label" style={{ marginTop: 12 }}>{f.direction === 'inbound' ? 'Source' : 'Destination'} CIDR</label>
      <input aria-label={f.direction === 'inbound' ? 'Source CIDR' : 'Destination CIDR'} className="aws-input" placeholder="198.51.100.0/24" value={f.cidr} onChange={(e) => set({ cidr: e.target.value })} data-testid="aws-acl-cidr" />
      <div className="aws-hint" style={{ marginTop: 8 }}>
        Network ACLs are stateless and evaluated in rule-number order: the first rule that matches decides, and the default rule (*) denies everything else.
        Saving a rule with an existing number replaces it.
      </div>
    </Modal>
  )
}

export function NetworkAclDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const acl = useAwsStore((s) => (s.networkAcls || []).find((a) => a.id === id))
  const deleteEntry = useAwsStore((s) => s.deleteNaclEntry)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const [tab, setTab] = useState('inbound')
  const [form, setForm] = useState(null)
  if (!acl) {
    return <div className="aws-page"><EmptyState title="Network ACL not found" action={<Button onClick={() => navigate(`${BASE}/vpc/network-acls`)}>Back to network ACLs</Button>} /></div>
  }
  const rows = acl[tab] || []
  return (
    <Shell crumbs={[{ label: 'VPC', onClick: () => navigate(`${BASE}/vpc/home`) }, { label: 'Network ACLs', onClick: () => navigate(`${BASE}/vpc/network-acls`) }, { label: acl.id }]}
      title={acl.name || acl.id} badge={acl.default ? <Badge state="available">Default</Badge> : null}>
      <div className="aws-card" style={{ marginBottom: 16 }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 16 }}>
          <div className="aws-kv"><span className="k">Network ACL ID</span><span className="v"><IDCopy value={acl.id} /></span></div>
          <div className="aws-kv"><span className="k">VPC</span><span className="v"><IDCopy value={acl.vpcId} /></span></div>
          <div className="aws-kv"><span className="k">Associated subnets</span><span className="v" data-testid="aws-acl-subnets">{(acl.associations || []).join(', ') || 'none'}</span></div>
        </div>
      </div>
      <Tabs tabs={[{ key: 'inbound', label: `Inbound rules (${(acl.inbound || []).length})` }, { key: 'outbound', label: `Outbound rules (${(acl.outbound || []).length})` }]}
        active={tab} onChange={setTab} />
      <div className="aws-card" style={{ marginTop: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div className="aws-section-label">{tab === 'inbound' ? 'Inbound' : 'Outbound'} rules, evaluated lowest number first</div>
          <Button variant="primary" onClick={() => setForm({ direction: tab })} data-testid="aws-acl-add">Add rule</Button>
        </div>
        <table className="aws-table" style={{ marginTop: 8 }} data-testid="aws-acl-entries">
          <thead><tr><th>Rule</th><th>Protocol</th><th>Port range</th><th>{tab === 'inbound' ? 'Source' : 'Destination'}</th><th>Allow / Deny</th><th /></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.rule} data-testid={`aws-acl-${tab}-${r.rule}`}>
                <td>{r.rule === 32767 ? '*' : r.rule}</td>
                <td>{protoLabel(r.protocol)}</td>
                <td>{String(r.protocol) === '-1' ? 'All' : (r.from === r.to ? r.from : `${r.from}-${r.to}`)}</td>
                <td className="aws-mono">{r.cidr}</td>
                <td><Badge state={r.action === 'allow' ? 'available' : 'stopped'}>{r.action === 'allow' ? 'Allow' : 'Deny'}</Badge></td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  {r.rule !== 32767 && (
                    <>
                      <Button variant="link" onClick={() => setForm({ ...r, direction: tab })}>Edit</Button>
                      <Button variant="link" data-testid={`aws-acl-delete-${tab}-${r.rule}`} onClick={() => {
                        const res = deleteEntry(acl.id, r.rule, tab === 'outbound')
                        if (res?.ok !== false) pushFlash('info', `Deleting ${tab} rule ${r.rule}...`)
                      }}>Delete</Button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {form && <AclEntryForm aclId={acl.id} initial={form.rule ? form : null} onDone={() => setForm(null)} />}
    </Shell>
  )
}

// ---------- Route table detail: routes (with explicit targets) and subnet associations ----------
export function RouteTableDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const region = useAwsStore((s) => s.region)
  const rtb = useAwsStore((s) => (s.routeTables || []).find((r) => r.id === id))
  const igws = scoped(useAwsStore((s) => s.internetGateways), region)
  const nats = scoped(useAwsStore((s) => s.natGateways) || [], region)
  const subnets = scoped(useAwsStore((s) => s.subnets), region)
  const peerings = scoped(useAwsStore((s) => s.vpcPeeringConnections) || [], region)
  const transits = scoped(useAwsStore((s) => s.transitGateways) || [], region)
  const createRoute = useAwsStore((s) => s.createRoute)
  const associate = useAwsStore((s) => s.associateRouteTable)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const [dest, setDest] = useState('0.0.0.0/0')
  const [target, setTarget] = useState('')
  const [assocSubnet, setAssocSubnet] = useState('')
  if (!rtb) {
    return <div className="aws-page"><EmptyState title="Route table not found" action={<Button onClick={() => navigate(`${BASE}/vpc/route-tables`)}>Back to route tables</Button>} /></div>
  }
  const targets = [
    ...igws.map((g) => ({ id: g.id, label: `Internet Gateway: ${g.id} (${g.state})` })),
    ...nats.map((n) => ({ id: n.id, label: `NAT Gateway: ${n.id} (${n.state}) in ${n.subnetId}` })),
    ...peerings.map((p) => ({ id: p.id, label: `Peering Connection: ${p.id} (${p.status})` })),
    ...transits.map((t) => ({ id: t.id, label: `Transit Gateway: ${t.id} (${t.state}) ${t.name || ''}` })),
  ]
  const status = (r) => {
    if (r.target === 'local') return 'active'
    if (r.target.startsWith('nat-')) { const n = nats.find((x) => x.id === r.target); return n && n.state === 'available' ? 'active' : 'blackhole' }
    if (r.target.startsWith('igw-')) { const g = igws.find((x) => x.id === r.target); return g && g.state === 'attached' ? 'active' : 'blackhole' }
    if (r.target.startsWith('pcx-')) return peerings.find((x) => x.id === r.target)?.status === 'active' ? 'active' : 'blackhole'
    if (r.target.startsWith('tgw-')) return transits.find((x) => x.id === r.target)?.state === 'available' ? 'active' : 'blackhole'
    return 'active'
  }
  const addRoute = () => {
    if (!/^\d{1,3}(\.\d{1,3}){3}\/\d{1,2}$/.test(dest.trim())) { pushFlash('error', 'Enter a destination CIDR such as 0.0.0.0/0.'); return }
    if (!target) { pushFlash('error', 'Choose a target for the route.'); return }
    const res = createRoute(rtb.id, { dest: dest.trim(), target })
    if (res?.ok === false) return
    pushFlash('info', `Adding route ${dest} to ${target}...`)
  }
  const free = subnets.filter((s) => s.vpcId === rtb.vpcId && !(rtb.associations || []).includes(s.id))
  return (
    <Shell crumbs={[{ label: 'VPC', onClick: () => navigate(`${BASE}/vpc/home`) }, { label: 'Route tables', onClick: () => navigate(`${BASE}/vpc/route-tables`) }, { label: rtb.id }]}
      title={rtb.name || rtb.id} badge={rtb.main ? <Badge state="available">Main</Badge> : null}>
      <div className="aws-card" style={{ marginBottom: 16 }}>
        <div className="aws-section-label">Routes</div>
        <table className="aws-table" style={{ marginTop: 8 }} data-testid="aws-rtb-routes">
          <thead><tr><th>Destination</th><th>Target</th><th>Status</th></tr></thead>
          <tbody>
            {(rtb.routes || []).map((r) => (
              <tr key={r.dest} data-testid={`aws-rtb-route-${r.dest}`}>
                <td className="aws-mono">{r.dest}</td><td className="aws-mono">{r.target}</td>
                <td><Badge state={status(r) === 'active' ? 'available' : 'stopped'}>{status(r)}</Badge></td>
              </tr>
            ))}
          </tbody>
        </table>
        <div style={{ display: 'flex', gap: 8, marginTop: 12, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <div><label className="aws-label">Destination</label>
            <input aria-label="Destination" className="aws-input" style={{ width: 160 }} value={dest} onChange={(e) => setDest(e.target.value)} data-testid="aws-rtb-dest" /></div>
          <div><label className="aws-label">Target</label>
            <select aria-label="Target" className="aws-select" style={{ minWidth: 340 }} value={target} onChange={(e) => setTarget(e.target.value)} data-testid="aws-rtb-target">
              <option value="">Select a target</option>
              {targets.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
            </select></div>
          <Button variant="primary" onClick={addRoute} data-testid="aws-rtb-add-route">Save route</Button>
        </div>
        <div className="aws-hint" style={{ marginTop: 8 }}>Saving a route to an existing destination replaces it. The most specific matching route wins.</div>
      </div>
      <div className="aws-card">
        <div className="aws-section-label">Subnet associations</div>
        <table className="aws-table" style={{ marginTop: 8 }}>
          <thead><tr><th>Subnet</th><th>CIDR</th><th>Auto-assign public IP</th></tr></thead>
          <tbody>
            {(rtb.associations || []).map((sid) => {
              const sn = subnets.find((x) => x.id === sid)
              return <tr key={sid}><td className="aws-mono">{sid}{sn?.name ? ` (${sn.name})` : ''}</td><td>{sn?.cidr || '—'}</td><td>{sn?.mapPublicIp ? 'Yes' : 'No'}</td></tr>
            })}
            {!(rtb.associations || []).length && <tr><td colSpan={3} className="aws-hint">No explicit associations (the main route table serves subnets that have none).</td></tr>}
          </tbody>
        </table>
        <div style={{ display: 'flex', gap: 8, marginTop: 12, alignItems: 'flex-end' }}>
          <select aria-label="Subnet to associate" className="aws-select" style={{ minWidth: 300 }} value={assocSubnet} onChange={(e) => setAssocSubnet(e.target.value)}>
            <option value="">Select a subnet to associate</option>
            {free.map((s) => <option key={s.id} value={s.id}>{s.id} {s.name ? `(${s.name})` : ''} {s.cidr}</option>)}
          </select>
          <Button disabled={!assocSubnet} onClick={() => { const res = associate(rtb.id, assocSubnet); if (res?.ok !== false) { pushFlash('info', `Associating ${assocSubnet}...`); setAssocSubnet('') } }}>Associate subnet</Button>
        </div>
      </div>
    </Shell>
  )
}

// ---------- Reachability Analyzer ----------
export function ReachabilityAnalyzer() {
  const region = useAwsStore((s) => s.region)
  const instances = scoped(useAwsStore((s) => s.instances), region).filter((i) => i.state !== 'terminated')
  const dbs = (useAwsStore((s) => s.genericResources)?.rds?.databases || [])
  const labCall = useAwsStore((s) => s.labCall)
  const analyses = useAwsStore((s) => s.labExtras)?.reachAnalyses || []
  const [source, setSource] = useState('internet')
  const [destination, setDestination] = useState('')
  const [port, setPort] = useState(443)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [shown, setShown] = useState(null)
  const analyze = async () => {
    setBusy(true); setError('')
    const res = await labCall('analyze_reachability', { source, destination, port: Number(port), protocol: 'tcp' })
    setBusy(false)
    if (!res.ok) { setError(res.error); return }
    setShown(res.data.analysis)
  }
  const result = shown || analyses[analyses.length - 1]
  return (
    <Shell crumbs={[{ label: 'VPC' }, { label: 'Reachability Analyzer' }]} title="Reachability Analyzer">
      <div className="aws-card" style={{ marginBottom: 16 }} data-testid="aws-reach-form">
        <div className="aws-hint" style={{ marginBottom: 12 }}>
          Traces the path between two endpoints through route tables, gateways, network ACLs and security groups, and names the component that blocks it.
          This lab version models TCP in a single VPC.
        </div>
        <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <div><label className="aws-label">Source</label>
            <select aria-label="Source" className="aws-select" style={{ minWidth: 260 }} value={source} onChange={(e) => setSource(e.target.value)} data-testid="aws-reach-source">
              <option value="internet">Internet gateway (traffic from the internet)</option>
              {instances.map((i) => <option key={i.id} value={i.id}>{i.name || i.id} ({i.id})</option>)}
            </select></div>
          <div><label className="aws-label">Destination</label>
            <select aria-label="Destination" className="aws-select" style={{ minWidth: 260 }} value={destination} onChange={(e) => setDestination(e.target.value)} data-testid="aws-reach-destination">
              <option value="">Select a destination</option>
              {source !== 'internet' && <option value="internet">Internet (outbound)</option>}
              {instances.map((i) => <option key={i.id} value={i.id}>{i.name || i.id} ({i.id})</option>)}
              {dbs.map((d) => <option key={d.id} value={d.id}>RDS: {d.name}</option>)}
            </select></div>
          <div><label className="aws-label">Destination port</label>
            <input aria-label="Destination port" className="aws-input" style={{ width: 90 }} type="number" value={port} onChange={(e) => setPort(e.target.value)} data-testid="aws-reach-port" /></div>
          <Button variant="primary" loading={busy} disabled={!destination} onClick={analyze} data-testid="aws-reach-run">Analyze path</Button>
        </div>
        {error && <div className="aws-field-error" data-testid="aws-reach-error">{error}</div>}
      </div>
      {result && (
        <div className="aws-card" data-testid="aws-reach-result" style={{ marginBottom: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Badge state={result.reachable ? 'available' : 'stopped'}>{result.reachable ? 'Reachable' : 'Not reachable'}</Badge>
            <strong>{result.source === 'internet' ? 'Internet' : result.source} to {result.destination} on {result.protocol}/{result.port}</strong>
          </div>
          <div style={{ margin: '10px 0' }} data-testid="aws-reach-explanation">{result.explanation}</div>
          <table className="aws-table">
            <thead><tr><th>Component</th><th>ID</th><th>Result</th><th>Detail</th></tr></thead>
            <tbody>
              {(result.hops || []).map((h, i) => (
                <tr key={i}><td>{h.component}</td><td className="aws-mono">{h.id}</td>
                  <td><Badge state={h.ok ? 'available' : 'stopped'}>{h.ok ? 'pass' : 'blocked'}</Badge></td><td>{h.detail}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {analyses.length > 0 && (
        <div className="aws-card">
          <div className="aws-section-label">Previous analyses</div>
          <table className="aws-table" style={{ marginTop: 6 }}>
            <thead><tr><th>ID</th><th>Path</th><th>Result</th></tr></thead>
            <tbody>
              {[...analyses].reverse().map((a) => (
                <tr key={a.id} style={{ cursor: 'pointer' }} {...pressable(() => setShown(a), { role: null })}>
                  <td className="aws-mono">{a.id}</td><td>{a.source} to {a.destination}:{a.port}</td><td>{a.reachable ? 'Reachable' : 'Not reachable'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Shell>
  )
}
