import { useState } from 'react'
import { ChevronRight, Globe, Box, Network, Settings as Cog } from 'lucide-react'
import { useOS } from '../store'
import { Dialog, useCtxMenu, NotSimButton, MenuBar } from '../ui'
import { pressable } from '../../../../utils/a11y'

// ── DNS Manager ─────────────────────────────────────────────────────────────
const DNS_RECORDS = [
  ['(same as parent folder)', 'Start of Authority (SOA)', '[42], server01.lab.local., hostmaster.lab.local.'],
  ['(same as parent folder)', 'Name Server (NS)', 'server01.lab.local.'],
  ['(same as parent folder)', 'Host (A)', '192.168.10.50'],
  ['_gc._tcp.Default-First-Site-Name._sites', 'Service Location (SRV)', '[0][100][3268] server01.lab.local.'],
  ['_kerberos._tcp', 'Service Location (SRV)', '[0][100][88] server01.lab.local.'],
  ['_ldap._tcp', 'Service Location (SRV)', '[0][100][389] server01.lab.local.'],
  ['dc01', 'Host (A)', '192.168.10.10'],
  ['server01', 'Host (A)', '192.168.10.50'],
  ['server02', 'Host (A)', '192.168.10.51'],
  ['web01', 'Host (A)', '192.168.10.60'],
  ['db01', 'Host (A)', '192.168.10.70'],
  ['mail', 'Host (A)', '192.168.10.20'],
  ['api', 'Alias (CNAME)', 'web01.lab.local.'],
  ['ftp', 'Alias (CNAME)', 'server02.lab.local.'],
  ['vpn', 'Host (A)', '192.168.10.40'],
  ['@', 'Mail Exchanger (MX)', '[10] mail.lab.local.'],
]

export function DNSManager() {
  const labAction = useOS((s) => s.labAction)
  const dnsRecords = useOS((s) => s.dnsRecords)
  const [sel, setSel] = useState('lab.local')
  const [expand, setExpand] = useState({ SERVER01: true, fwd: true })
  const [busy, setBusy] = useState(false)
  const live = (dnsRecords || []).filter((r) => (r.zone || 'lab.local') === sel)
  const rows = live.length
    ? live.map((r) => [r.name, r.type === 'A' ? 'Host (A)' : r.type === 'CNAME' ? 'Alias (CNAME)' : r.type, r.data])
    : (sel === 'lab.local' ? DNS_RECORDS : [['(same as parent folder)', 'Start of Authority (SOA)', `[1], server01.lab.local.`], ['(same as parent folder)', 'Name Server (NS)', 'server01.lab.local.']])

  const addRecord = async () => {
    if (!labAction || busy) return
    setBusy(true)
    try {
      await labAction('dns_add_record', {
        zone: sel,
        name: `host-${Date.now().toString(36).slice(-3)}`,
        type: 'A',
        data: '192.168.10.120',
      })
    } finally { setBusy(false) }
  }

  const deleteRecord = async (name) => {
    if (!labAction || busy || !name || name.startsWith('(') || name.startsWith('_')) return
    setBusy(true)
    try {
      await labAction('dns_delete_record', { name, zone: sel })
    } finally { setBusy(false) }
  }

  return (
    <div className="winos-app">
      <div className="winos-toolbar">
        <MenuBar menus={['File', 'Action', 'View', 'Help']} />
        <span style={{ flex: 1 }} />
        <button type="button" className="winos-btn primary" disabled={busy || !labAction} onClick={addRecord}>New Host (A)…</button>
      </div>
      {!live.length && sel === 'lab.local' && <div style={{ fontSize: '0.75rem', color: '#8a6d00', padding: '2px 8px' }}>Sample entries: this lab's server reports none of its own.</div>}
      <div className="winos-split">
        <div className="winos-tree" style={{ width: 250 }}>
          <div className="winos-tree-row" style={{ fontWeight: 600 }}><Globe size={13} /> DNS</div>
          <div className="winos-tree-row" style={{ paddingLeft: 22 }} {...pressable(() => setExpand((x) => ({ ...x, SERVER01: !x.SERVER01 })))}><ChevronRight size={12} style={{ transform: expand.SERVER01 ? 'rotate(90deg)' : '' }} />SERVER01</div>
          {expand.SERVER01 && <>
            <div className="winos-tree-row" style={{ paddingLeft: 44 }} {...pressable(() => setExpand((x) => ({ ...x, fwd: !x.fwd })))}><ChevronRight size={12} style={{ transform: expand.fwd ? 'rotate(90deg)' : '' }} />Forward Lookup Zones</div>
            {expand.fwd && ['_msdcs.lab.local', 'lab.local', 'lab.internal'].map((z) => (
              <div key={z} className={`winos-tree-row ${sel === z ? 'sel' : ''}`} style={{ paddingLeft: 66 }} {...pressable(() => setSel(z))}>{z}</div>
            ))}
            <div className="winos-tree-row" style={{ paddingLeft: 44 }}><ChevronRight size={12} />Reverse Lookup Zones</div>
            <div className="winos-tree-row" style={{ paddingLeft: 44 }}><ChevronRight size={12} />Conditional Forwarders</div>
          </>}
        </div>
        <div className="winos-main">
          <table className="winos-table">
            <thead><tr><th>Name</th><th>Type</th><th>Data</th><th /></tr></thead>
            <tbody>{rows.map((r, i) => (
              <tr key={i}>
                <td>{r[0]}</td>
                <td>{r[1]}</td>
                <td>{r[2]}</td>
                <td>
                  {live.length > 0 && !String(r[0]).startsWith('(') && !String(r[0]).startsWith('_') && (
                    <button type="button" className="winos-btn" disabled={busy} onClick={() => deleteRecord(r[0])}>Delete</button>
                  )}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </div>
      <div className="winos-status"><span>{sel}</span><span>{rows.length} record(s)</span></div>
    </div>
  )
}

// ── Hyper-V Manager ──────────────────────────────────────────────────────────
const FALLBACK_VMS = [
  { name: 'DC01', state: 'Running', cpu: 12, mem: 4096, uptime: '2.14:23:11', status: 'Operating normally' },
  { name: 'WEB01', state: 'Running', cpu: 8, mem: 2048, uptime: '2.14:23:11', status: 'Operating normally' },
  { name: 'DEV-WIN', state: 'Off', cpu: 0, mem: 0, uptime: '', status: 'Off' },
]

export function HyperV() {
  const hypervVms = useOS((s) => s.hypervVms)
  const labAction = useOS((s) => s.labAction)
  const [sel, setSel] = useState('')
  const [settings, setSettings] = useState(null)
  const [busy, setBusy] = useState(false)
  const [consoleMsg, setConsoleMsg] = useState('')
  const [showNet, setShowNet] = useState(false)
  const VMS = (hypervVms && hypervVms.length) ? hypervVms : FALLBACK_VMS
  const cur = VMS.find((v) => v.name === (sel || VMS[0]?.name)) || VMS[0]

  const act = async (action, name, extra = {}) => {
    if (!labAction || busy) return
    setBusy(true)
    try {
      const res = await labAction(action, { name, ...extra })
      if (action === 'hyperv_connect' && res?.message) setConsoleMsg(res.message)
    } finally { setBusy(false) }
  }

  return (
    <div className="winos-app">
      <div className="winos-toolbar">
        <MenuBar menus={['File', 'Action', 'View', 'Help']} />
        <button type="button" className="winos-btn" style={{ marginLeft: 'auto' }} disabled={busy}
          onClick={() => setShowNet((v) => !v)}>Virtual Switch Manager…</button>
        <button type="button" className="winos-btn" disabled={busy || !labAction}
          onClick={() => act('hyperv_create', `NEW-VM-${Date.now().toString(36).slice(-3).toUpperCase()}`)}>
          New…
        </button>
      </div>
      {!hypervVms?.length && <div style={{ fontSize: '0.75rem', color: '#8a6d00', padding: '2px 8px' }}>Sample entries: this lab's server reports none of its own.</div>}
      <div className="winos-split">
        <div className="winos-tree" style={{ width: 150 }}>
          <div className="winos-tree-row sel"><Box size={13} /> SERVER01</div>
        </div>
        <div className="winos-main" style={{ display: 'flex', flexDirection: 'column' }}>
          {showNet && (
            <div style={{ padding: 10, borderBottom: '1px solid #ddd', fontSize: 12 }}>
              <div style={{ fontWeight: 600, marginBottom: 6 }}>Virtual switches</div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8 }}>
                {['External', 'Internal', 'Private'].map((t) => (
                  <button key={t} type="button" className="winos-btn" disabled={busy || !labAction}
                    onClick={() => act('hyperv_create_vswitch', `Lab-${t}-${Date.now().toString(36).slice(-3)}`, { type: t, name: `Lab-${t}-${Date.now().toString(36).slice(-3)}` })}>
                    New {t}
                  </button>
                ))}
              </div>
              <p style={{ color: '#666', margin: 0 }}>Use Settings → Network Adapter to attach a VM to a switch. Create VHDX via New VM or disk actions.</p>
            </div>
          )}
          {consoleMsg && (
            <div style={{ padding: '8px 12px', background: '#1a1a2e', color: '#9fef00', fontFamily: 'Consolas, monospace', fontSize: 12 }}>
              {consoleMsg}
              <button type="button" className="winos-btn" style={{ marginLeft: 12 }} onClick={() => setConsoleMsg('')}>Close</button>
            </div>
          )}
          <div style={{ flex: 1, overflow: 'auto' }}>
            <table className="winos-table">
              <thead><tr><th>Name</th><th>State</th><th>CPU Usage</th><th>Assigned Memory</th><th>Uptime</th><th>Status</th></tr></thead>
              <tbody>{VMS.map((v) => (
                <tr key={v.name} className={(sel || VMS[0]?.name) === v.name ? 'sel' : ''} {...pressable(() => setSel(v.name), { onDoubleClick: () => setSettings(v), role: null })}>
                  <td>{v.name}</td>
                  <td><span className={`winos-badge ${v.state === 'Running' ? 'ok' : v.state === 'Off' ? 'err' : 'warn'}`}>{v.state}</span></td>
                  <td>{v.state === 'Running' ? `${v.cpu}%` : ''}</td><td>{v.mem ? `${v.mem} MB` : ''}</td><td>{v.uptime}</td><td>{v.status}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          {cur && (
            <div style={{ borderTop: '2px solid #ccc', padding: 12, fontSize: 12 }}>
              <div style={{ fontWeight: 600, marginBottom: 6 }}>{cur.name}</div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <button type="button" className="winos-btn" disabled={busy || !labAction}
                  onClick={() => act('hyperv_connect', cur.name)}>Connect</button>
                <button type="button" className="winos-btn" onClick={() => setSettings(cur)}>Settings…</button>
                <button type="button" className="winos-btn" disabled={busy || cur.state === 'Running'}
                  onClick={() => act('hyperv_start', cur.name)}>Start</button>
                <button type="button" className="winos-btn" disabled={busy || cur.state !== 'Running'}
                  onClick={() => act('hyperv_stop', cur.name)}>Turn Off…</button>
                <button type="button" className="winos-btn" disabled={busy}
                  onClick={() => act('hyperv_checkpoint', cur.name)}>Checkpoint</button>
                <button type="button" className="winos-btn" disabled={busy || !labAction}
                  onClick={() => act('hyperv_create_vhdx', '', { path: `C:\\Hyper-V\\${cur.name}-data.vhdx`, attached_to: cur.name, size_gb: 40 })}>
                  New VHDX…
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
      {settings && <VMSettings vm={settings} onClose={() => setSettings(null)} onApply={async (patch) => {
        await act('hyperv_apply_settings', settings.name, patch)
        setSettings(null)
      }} busy={busy} />}
    </div>
  )
}

function VMSettings({ vm, onClose, onApply, busy }) {
  const [tab, setTab] = useState('Memory')
  const [mem, setMem] = useState(vm.memory_startup_mb || vm.mem || 2048)
  const [cpus, setCpus] = useState(vm.processors || 2)
  const [vswitch, setVswitch] = useState(vm.vswitch || 'Default Switch')
  const [name, setName] = useState(vm.name)
  return (
    <Dialog title={`Settings for ${vm.name} on SERVER01`} onClose={onClose} width={580}
      footer={
        <>
          <button className="winos-btn primary" disabled={busy} onClick={() => onApply?.({ memory_mb: Number(mem), processors: Number(cpus), vswitch, new_name: name !== vm.name ? name : undefined })}>OK</button>
          <button className="winos-btn" onClick={onClose}>Cancel</button>
          <button className="winos-btn" disabled={busy} onClick={() => onApply?.({ memory_mb: Number(mem), processors: Number(cpus), vswitch, new_name: name !== vm.name ? name : undefined })}>Apply</button>
        </>
      }>
      <div style={{ display: 'flex', gap: 12, minHeight: 280 }}>
        <div style={{ width: 170, flex: 'none', fontSize: 12, borderRight: '1px solid #eee' }}>
          <div style={{ fontWeight: 600, padding: '4px 6px' }}>Hardware</div>
          {['Add Hardware', 'Firmware', 'Security', 'Memory', 'Processor', 'SCSI Controller', 'Network Adapter'].map((h) => (
            <div key={h} className={`winos-tree-row ${tab === h ? 'sel' : ''}`} style={{ paddingLeft: 16 }} {...pressable(() => setTab(h))}>{h}</div>
          ))}
          <div style={{ fontWeight: 600, padding: '4px 6px' }}>Management</div>
          {['Name', 'Integration Services', 'Checkpoints', 'Automatic Start Action', 'Automatic Stop Action'].map((h) => (
            <div key={h} className={`winos-tree-row ${tab === h ? 'sel' : ''}`} style={{ paddingLeft: 16 }} {...pressable(() => setTab(h))}>{h}</div>
          ))}
        </div>
        <div style={{ flex: 1, fontSize: 12.5 }}>
          {tab === 'Memory' && <div className="winos-grid2">
            <span>RAM:</span><span><input aria-label="RAM" className="winos-input" value={mem} onChange={(e) => setMem(e.target.value)} style={{ width: 90 }} /> MB</span>
            <span>Dynamic Memory:</span><label><input type="checkbox" /> Enable Dynamic Memory</label>
            <span>Minimum RAM:</span><span><input aria-label="Minimum RAM" className="winos-input" defaultValue={512} style={{ width: 90 }} /> MB</span>
            <span>Maximum RAM:</span><span><input aria-label="Maximum RAM" className="winos-input" defaultValue={1048576} style={{ width: 110 }} /> MB</span>
          </div>}
          {tab === 'Processor' && <div className="winos-grid2">
            <span>Number of virtual processors:</span><input aria-label="Number of virtual processors" className="winos-input" type="number" value={cpus} min={1} max={8} style={{ width: 70 }} onChange={(e) => setCpus(e.target.value)} />
            <span>Virtual machine reserve (%):</span><input aria-label="Virtual machine reserve (%)" className="winos-input" defaultValue={0} style={{ width: 70 }} />
            <span>Virtual machine limit (%):</span><input aria-label="Virtual machine limit (%)" className="winos-input" defaultValue={100} style={{ width: 70 }} />
          </div>}
          {tab === 'Network Adapter' && <div className="winos-grid2">
            <span>Virtual switch:</span>
            <select aria-label="Virtual switch" className="winos-input" value={vswitch} onChange={(e) => setVswitch(e.target.value)}>
              <option>External Switch</option><option>Internal Switch</option><option>Private Switch</option><option>Default Switch</option>
            </select>
            <span>VLAN ID:</span><label><input type="checkbox" /> Enable virtual LAN identification</label>
            <span>VHDX:</span><span className="font-mono" style={{ fontSize: '0.75rem' }}>{vm.vhd_path || '—'}</span>
          </div>}
          {tab === 'Firmware' && <div><div style={{ marginBottom: 6 }}>Boot order:</div><ol style={{ paddingLeft: 20 }}><li>Hard Drive</li><li>DVD Drive</li><li>Network Adapter</li></ol><label style={{ marginTop: 8, display: 'block' }}><input type="checkbox" defaultChecked /> Enable Secure Boot</label></div>}
          {tab === 'Integration Services' && ['Operating system shutdown', 'Time synchronization', 'Data Exchange', 'Heartbeat', 'Backup (volume shadow copy)', 'Guest services'].map((s) => (
            <label key={s} style={{ display: 'block', padding: '2px 0' }}><input type="checkbox" defaultChecked={s !== 'Guest services'} /> {s}</label>
          ))}
          {tab === 'Name' && <div className="winos-grid2"><span>Name:</span><input aria-label="Name" className="winos-input" value={name} onChange={(e) => setName(e.target.value)} /><span>Notes:</span><textarea aria-label="Notes" className="winos-input" rows={3} /></div>}
          {['Add Hardware', 'Security', 'SCSI Controller', 'Checkpoints', 'Automatic Start Action', 'Automatic Stop Action'].includes(tab) && (
            <div style={{ color: '#555' }}>{tab === 'Automatic Start Action' ? <><label style={{ display: 'block' }}><input type="radio" name="sa" /> Nothing</label><label style={{ display: 'block' }}><input type="radio" name="sa" defaultChecked /> Automatically start if it was running when the service stopped</label><label style={{ display: 'block' }}><input type="radio" name="sa" /> Always start this virtual machine automatically</label></> : `${tab} settings for ${vm.name}.`}</div>
          )}
        </div>
      </div>
    </Dialog>
  )
}

// ── Computer Management ──────────────────────────────────────────────────────
export function ComputerManagement() {
  const os = useOS()
  const launch = (app, title, props = {}) => os.openApp(app, props, { title })
  return (
    <div className="winos-app">
      <div className="winos-toolbar"><MenuBar menus={['File', 'Action', 'View', 'Help']} /></div>
      <div className="winos-split">
        <div className="winos-tree" style={{ width: 260 }}>
          <div className="winos-tree-row" style={{ fontWeight: 600 }}>🖥️ Computer Management (Local)</div>
          <div className="winos-tree-row" style={{ paddingLeft: 22, fontWeight: 600 }}>System Tools</div>
          {[['Task Scheduler', 'TaskScheduler'], ['Event Viewer', 'EventViewer'], ['Local Users and Groups', 'ADUC'], ['Performance', 'TaskManager'], ['Device Manager', 'DeviceManager']].map(([l, a]) => (
            <div key={l} className="winos-tree-row" style={{ paddingLeft: 44 }} {...pressable(() => launch(a, l))}>{l}</div>
          ))}
          <div className="winos-tree-row" style={{ paddingLeft: 22, fontWeight: 600 }}>Storage</div>
          <div className="winos-tree-row" style={{ paddingLeft: 44 }} {...pressable(() => launch('DiskManagement', 'Disk Management'))}>Disk Management</div>
          <div className="winos-tree-row" style={{ paddingLeft: 22, fontWeight: 600 }}>Services and Applications</div>
          <div className="winos-tree-row" style={{ paddingLeft: 44 }} {...pressable(() => launch('Services', 'Services'))}>Services</div>
        </div>
        <div className="winos-main" style={{ padding: 16 }}>
          <div className="winos-card"><div className="winos-card-h">Shared Folders · Shares</div>
            <table className="winos-table"><thead><tr><th>Share Name</th><th>Folder Path</th><th># Client Connections</th></tr></thead>
              <tbody>{[['ADMIN$', 'C:\\Windows', 1], ['C$', 'C:\\', 0], ['D$', 'D:\\', 0], ['IPC$', '', 3], ['NETLOGON', 'C:\\Windows\\SYSVOL\\sysvol\\lab.local\\SCRIPTS', 0], ['SYSVOL', 'C:\\Windows\\SYSVOL\\sysvol', 0], ['IT', 'D:\\Data\\Shares\\IT', 5], ['Finance', 'D:\\Data\\Shares\\Finance', 2]].map((r) => (
                <tr key={r[0]}><td>{r[0]}</td><td>{r[1]}</td><td>{r[2]}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Network Connections (ncpa.cpl) ───────────────────────────────────────────
export function NetworkConnections() {
  const os = useOS()
  const ctx = useCtxMenu()
  const [props, setProps] = useState(null)

  const toggleAdapter = (a) => {
    const enable = a.status === 'Disabled' || a.status === 'Disconnected'
    os.setAdapter(a.id, { status: enable ? 'Connected' : 'Disabled' })
    if (os.labAction) {
      os.labAction(enable ? 'enable_adapter' : 'disable_adapter', { adapter_id: a.id, name: a.name })
    }
  }

  const adapterCtx = (a) => (e) => {
    e.preventDefault()
    ctx.open(e.clientX, e.clientY, [
      { label: 'Status' },
      { sep: true },
      {
        label: (a.status === 'Disabled' || a.status === 'Disconnected') ? 'Enable' : 'Disable',
        onClick: () => toggleAdapter(a),
      },
      { label: 'Properties', onClick: () => setProps(a) },
    ])
  }

  return (
    <div className="winos-app">
      <div className="winos-toolbar"><Network size={14} /> <span style={{ fontSize: 12 }}>Network Connections</span></div>
      <div className="winos-main" style={{ padding: 16, display: 'flex', gap: 18, flexWrap: 'wrap' }}>
        {os.adapters.map((a) => (
          <div key={a.id} style={{ width: 160, textAlign: 'center', cursor: 'default' }}
            {...pressable(undefined, { onDoubleClick: () => setProps(a) })} onContextMenu={adapterCtx(a)}>
            <div style={{ fontSize: 40 }}>{a.status === 'Connected' ? '🖧' : '🚫'}</div>
            <div style={{ fontSize: 12, fontWeight: 600 }}>{a.name}</div>
            <div style={{ fontSize: '0.75rem', color: '#666' }}>{a.status}<br />{a.desc}</div>
          </div>
        ))}
      </div>
      {props && <AdapterProps adapter={props} onClose={() => setProps(null)} />}
    </div>
  )
}

function AdapterProps({ adapter, onClose }) {
  const os = useOS()
  const [ipv4, setIpv4] = useState(false)
  const [form, setForm] = useState(adapter)
  const items = ['Client for Microsoft Networks', 'File and Printer Sharing for Microsoft Networks', 'QoS Packet Scheduler', 'Internet Protocol Version 4 (TCP/IPv4)', 'Microsoft LLDP Protocol Driver', 'Internet Protocol Version 6 (TCP/IPv6)']
  if (ipv4) {
    return (
      <Dialog title="Internet Protocol Version 4 (TCP/IPv4) Properties" onClose={() => setIpv4(false)} width={440}
        footer={<><button className="winos-btn primary" onClick={() => {
          const patch = { ipv4: form.ipv4, mask: form.mask, gateway: form.gateway, dns: form.dns, dhcp: form.dhcp }
          os.setAdapter(adapter.id, patch)
          if (os.labAction) {
            os.labAction('set_adapter_ip', {
              adapter_id: adapter.id,
              dhcp: !!form.dhcp,
              ipv4: form.ipv4,
              mask: form.mask,
              gw: form.gateway,
              dns: form.dns,
            })
          }
          setIpv4(false)
        }}>OK</button><button className="winos-btn" onClick={() => setIpv4(false)}>Cancel</button></>}>
        <div style={{ fontSize: 12.5 }}>
          <label style={{ display: 'block' }}><input type="radio" checked={form.dhcp} onChange={() => setForm((f) => ({ ...f, dhcp: true }))} /> Obtain an IP address automatically</label>
          <label style={{ display: 'block', marginBottom: 6 }}><input type="radio" checked={!form.dhcp} onChange={() => setForm((f) => ({ ...f, dhcp: false }))} /> Use the following IP address:</label>
          <div className="winos-grid2" style={{ marginLeft: 22, opacity: form.dhcp ? 0.5 : 1 }}>
            <span>IP address:</span><input aria-label="IP address" className="winos-input" value={form.ipv4} disabled={form.dhcp} onChange={(e) => setForm((f) => ({ ...f, ipv4: e.target.value }))} />
            <span>Subnet mask:</span><input aria-label="Subnet mask" className="winos-input" value={form.mask} disabled={form.dhcp} onChange={(e) => setForm((f) => ({ ...f, mask: e.target.value }))} />
            <span>Default gateway:</span><input aria-label="Default gateway" className="winos-input" value={form.gateway} disabled={form.dhcp} onChange={(e) => setForm((f) => ({ ...f, gateway: e.target.value }))} />
          </div>
          <label style={{ display: 'block', marginTop: 10 }}><input type="radio" checked={!form.dhcp} readOnly /> Use the following DNS server addresses:</label>
          <div className="winos-grid2" style={{ marginLeft: 22 }}>
            <span>Preferred DNS:</span><input aria-label="Preferred DNS" className="winos-input" value={form.dns[0] || ''} onChange={(e) => setForm((f) => ({ ...f, dns: [e.target.value, f.dns[1] || ''] }))} />
            <span>Alternate DNS:</span><input aria-label="Alternate DNS" className="winos-input" value={form.dns[1] || ''} onChange={(e) => setForm((f) => ({ ...f, dns: [f.dns[0] || '', e.target.value] }))} />
          </div>
        </div>
      </Dialog>
    )
  }
  return (
    <Dialog title={`${adapter.name} Properties`} onClose={onClose} width={420}
      footer={<><button className="winos-btn primary" onClick={onClose}>OK</button><button className="winos-btn" onClick={onClose}>Cancel</button></>}>
      <div style={{ fontSize: 12.5 }}>
        <div style={{ marginBottom: 6 }}>Connect using: <b>{adapter.desc}</b></div>
        <div style={{ marginBottom: 6 }}>This connection uses the following items:</div>
        <div style={{ border: '1px solid #ddd', height: 150, overflow: 'auto' }}>
          {items.map((it) => (
            <div key={it} className="winos-tree-row" {...pressable(undefined, { onDoubleClick: () => it.includes('IPv4') && setIpv4(true) })}>
              <input aria-label={it} type="checkbox" defaultChecked /> {it}
            </div>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
          <NotSimButton what="Installing network components">Install…</NotSimButton><NotSimButton what="Uninstalling network components">Uninstall</NotSimButton>
          <button className="winos-btn" onClick={() => setIpv4(true)}>Properties</button>
        </div>
      </div>
    </Dialog>
  )
}

// ── Task Scheduler ───────────────────────────────────────────────────────────
export function TaskScheduler() {
  const os = useOS()
  const [sel, setSel] = useState(null)
  const [wizard, setWizard] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState({ name: 'New Task', description: '', trigger: 'Daily', action: 'Start a program', program: 'powershell.exe' })
  const cur = os.scheduledTasks.find((t) => t.name === sel)
  const finish = () => {
    const name = (form.name || 'New Task').trim()
    const task = {
      name,
      status: 'Ready',
      triggers: `At 12:00 AM — ${form.trigger}`,
      nextRun: 'Soon',
      lastRun: 'Never',
      result: '0x0',
      author: 'lab\\Administrator',
      program: form.program,
    }
    os.addScheduledTask(task)
    if (os.labAction) {
      os.labAction('create_scheduled_task', {
        name, description: form.description, trigger: form.trigger,
        task_action: form.action, program: form.program,
      })
    }
    setWizard(false)
    setSel(name)
  }
  const runTask = async () => {
    if (!cur || busy) return
    setBusy(true)
    try {
      os.setScheduledTask(cur.name, { lastRun: 'Just now', result: '0x0', status: 'Ready' })
      if (os.labAction) await os.labAction('run_scheduled_task', { name: cur.name })
    } finally { setBusy(false) }
  }
  const toggleDisable = async () => {
    if (!cur || busy) return
    const disabled = cur.status !== 'Disabled'
    const status = disabled ? 'Disabled' : 'Ready'
    setBusy(true)
    try {
      os.setScheduledTask(cur.name, { status })
      if (os.labAction) await os.labAction('set_scheduled_task_status', { name: cur.name, status })
    } finally { setBusy(false) }
  }
  const deleteTask = async () => {
    if (!cur || busy) return
    setBusy(true)
    try {
      os.removeScheduledTask(cur.name)
      if (os.labAction) await os.labAction('delete_scheduled_task', { name: cur.name })
      setSel(null)
    } finally { setBusy(false) }
  }
  return (
    <div className="winos-app">
      <div className="winos-toolbar">
        <MenuBar menus={['File', 'Action', 'View', 'Help']} />
        <span style={{ flex: 1 }} />
        <button className="winos-btn" disabled={!cur || busy} onClick={runTask}>Run</button>
        <button className="winos-btn" disabled={!cur || busy} onClick={toggleDisable}>{cur?.status === 'Disabled' ? 'Enable' : 'Disable'}</button>
        <button className="winos-btn" disabled={!cur || busy} onClick={deleteTask}>Delete</button>
        <button className="winos-btn" onClick={() => { setForm({ name: 'New Task', description: '', trigger: 'Daily', action: 'Start a program', program: 'powershell.exe' }); setWizard(true) }}>Create Basic Task…</button>
      </div>
      <div className="winos-split">
        <div className="winos-tree" style={{ width: 220 }}>
          <div className="winos-tree-row" style={{ fontWeight: 600 }}>🕑 Task Scheduler (Local)</div>
          <div className="winos-tree-row sel" style={{ paddingLeft: 22 }}>Task Scheduler Library</div>
          <div className="winos-tree-row" style={{ paddingLeft: 44 }}>Microsoft</div>
          <div className="winos-tree-row" style={{ paddingLeft: 66 }}>Windows</div>
        </div>
        <div className="winos-main">
          <table className="winos-table">
            <thead><tr><th>Name</th><th>Status</th><th>Triggers</th><th>Next Run Time</th><th>Last Run Time</th><th>Last Run Result</th></tr></thead>
            <tbody>{os.scheduledTasks.map((t) => (
              <tr key={t.name} className={sel === t.name ? 'sel' : ''} {...pressable(() => setSel(t.name), { role: null })}>
                <td>{t.name}</td><td>{t.status}</td><td>{t.triggers}</td><td>{t.nextRun}</td><td>{t.lastRun}</td>
                <td>The operation completed successfully. ({t.result})</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </div>
      <div className="winos-status"><span>{os.scheduledTasks.length} task(s)</span><span>{cur ? cur.name : ''}</span></div>
      {wizard && <Dialog title="Create Basic Task Wizard" onClose={() => setWizard(false)}
        footer={<><button className="winos-btn primary" onClick={finish}>Finish</button><button className="winos-btn" onClick={() => setWizard(false)}>Cancel</button></>}>
        <div className="winos-grid2" style={{ fontSize: 12.5 }}>
          <span>Name:</span><input aria-label="Name" className="winos-input" value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
          <span>Description:</span><textarea aria-label="Description" className="winos-input" rows={2} value={form.description} onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))} />
          <span>Trigger:</span><select aria-label="Trigger" className="winos-input" value={form.trigger} onChange={(e) => setForm((f) => ({ ...f, trigger: e.target.value }))}>
            {['Daily', 'Weekly', 'Monthly', 'One time', 'When the computer starts', 'When I log on'].map((o) => <option key={o}>{o}</option>)}
          </select>
          <span>Action:</span><select aria-label="Action" className="winos-input" value={form.action} onChange={(e) => setForm((f) => ({ ...f, action: e.target.value }))}>
            {['Start a program', 'Send an e-mail', 'Display a message'].map((o) => <option key={o}>{o}</option>)}
          </select>
          <span>Program/script:</span><input aria-label="Program/script" className="winos-input" value={form.program} onChange={(e) => setForm((f) => ({ ...f, program: e.target.value }))} />
        </div>
      </Dialog>}
    </div>
  )
}

// ── Settings (minimal real) ─────────────────────────────────────────────────
export function SettingsApp() {
  const os = useOS()
  const [page, setPage] = useState('System')
  const [deviceName, setDeviceName] = useState(os.computer.name)
  const [domainInput, setDomainInput] = useState(os.computer.domain || 'lab.local')
  const [updChecking, setUpdChecking] = useState(false)
  const [updBusy, setUpdBusy] = useState('')
  const pages = ['System', 'Network & Internet', 'Personalization', 'Apps', 'Accounts', 'Update & Security']
  const pendingUpdates = os.updates.filter((u) => {
    const st = String(u.status || '')
    return st.includes('Pending') || st.includes('Failed') || st.includes('Downloading')
  })
  const applyRename = () => {
    const name = (deviceName || '').trim()
    if (!name || name === os.computer.name) return
    os.setComputerName(name)
    if (os.labAction) os.labAction('rename_computer', { name })
  }
  const joinDomain = async () => {
    const domain = (domainInput || '').trim()
    if (!domain || !os.labAction) return
    await os.labAction('join_domain', { domain })
  }
  const leaveDomain = async () => {
    if (!os.labAction) return
    await os.labAction('leave_domain', {})
  }
  const checkUpdates = async () => {
    setUpdChecking(true)
    try {
      if (os.labAction) await os.labAction('check_updates', {})
    } finally {
      setTimeout(() => setUpdChecking(false), 900)
    }
  }
  const installUpdate = async (u) => {
    if (!os.labAction || updBusy) return
    const failed = String(u.status || '').includes('Failed')
    setUpdBusy(u.kb)
    try {
      await os.labAction(failed ? 'retry_update' : 'install_update', { kb: u.kb })
      os.setUpdateStatus(u.kb, 'Successfully installed')
    } finally {
      setUpdBusy('')
    }
  }
  return (
    <div className="winos-app">
      <div className="winos-split">
        <div className="winos-tree" style={{ width: 220 }}>
          <div style={{ padding: 12, fontWeight: 600 }}><Cog size={16} style={{ verticalAlign: 'middle' }} /> Settings</div>
          {pages.map((p) => <div key={p} className={`winos-tree-row ${page === p ? 'sel' : ''}`} style={{ padding: '8px 12px' }} {...pressable(() => setPage(p))}>{p}</div>)}
        </div>
        <div className="winos-main" style={{ padding: 20 }}>
          <h2 style={{ fontWeight: 600, fontSize: 18 }}>{page}</h2>
          {page === 'System' && <div className="winos-grid2" style={{ marginTop: 12 }}>
            <span>Device name</span>
            <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <input aria-label="Device name" className="winos-input" value={deviceName} onChange={(e) => setDeviceName(e.target.value)} style={{ width: 180 }} />
              <button type="button" className="winos-btn" onClick={applyRename} disabled={!deviceName.trim() || deviceName.trim() === os.computer.name}>Rename</button>
            </div>
            <span>Domain / Workgroup</span>
            <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
              <input aria-label="Domain / Workgroup" className="winos-input" value={domainInput} onChange={(e) => setDomainInput(e.target.value)} style={{ width: 180 }} />
              <button type="button" className="winos-btn primary" disabled={!os.labAction || !domainInput.trim()} onClick={joinDomain}>Join domain</button>
              <button type="button" className="winos-btn" disabled={!os.labAction} onClick={leaveDomain}>Leave domain</button>
            </div>
            <span>Edition</span><span>{os.computer.edition}</span>
            <span>Version</span><span>21H2 (Build {os.computer.build})</span>
            <span>Processor</span><span>{os.computer.cpu}</span>
            <span>Installed RAM</span><span>{os.computer.ramGB}.0 GB</span>
          </div>}
          {page === 'Update & Security' && (
            <div style={{ marginTop: 12 }}>
              <div style={{ color: pendingUpdates.length ? '#9d5d00' : '#107c10', fontWeight: 600 }}>
                {updChecking ? 'Checking for updates…' : (pendingUpdates.length ? `${pendingUpdates.length} update(s) available` : "You're up to date")}
              </div>
              <div style={{ color: '#666', fontSize: 12 }}>Last checked: Today</div>
              <button type="button" className="winos-btn primary" style={{ marginTop: 10 }} disabled={updChecking} onClick={checkUpdates}>Check for updates</button>
              <table className="winos-table" style={{ marginTop: 12 }}>
                <thead><tr><th>KB</th><th>Title</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {os.updates.map((u) => {
                    const failed = String(u.status || '').includes('Failed')
                    const pending = String(u.status || '').includes('Pending') || String(u.status || '').includes('Downloading')
                    return (
                      <tr key={u.kb}>
                        <td>{u.kb}</td>
                        <td>{u.title}</td>
                        <td>{u.status}</td>
                        <td>
                          {(failed || pending) && (
                            <button type="button" className="winos-btn" disabled={!!updBusy || !os.labAction}
                              onClick={() => installUpdate(u)}>
                              {updBusy === u.kb ? '…' : (failed ? 'Retry' : 'Install')}
                            </button>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {page === 'Network & Internet' && <div style={{ marginTop: 12 }}>{os.adapters.map((a) => <div key={a.id} style={{ marginBottom: 8 }}><b>{a.name}</b> — {a.status} — {a.ipv4 || 'No IPv4'}</div>)}</div>}
          {['Personalization', 'Apps', 'Accounts'].includes(page) && <div style={{ marginTop: 12, color: '#555' }}>{page === 'Apps' ? `${os.programs.length} apps installed.` : `${page} options for this server.`}</div>}
        </div>
      </div>
    </div>
  )
}
