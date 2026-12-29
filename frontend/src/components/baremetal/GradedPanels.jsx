import { useEffect, useRef, useState } from 'react'
import { baremetalApi } from '../../api/baremetal'

/**
 * Controls for the graded bare-metal labs (the physical model in baremetal_physical.py): power configuration,
 * hardware / DC-Ops work orders, serial console, network and storage editors, a remote ipmitool console, and the
 * VLAN / DHCP / dynamic-range editors. Every control here sends one engine action and shows the engine's answer;
 * nothing decides an outcome in the browser.
 */

const POWER_TYPES = ['ipmi', 'redfish', 'amt', 'manual', 'virsh', 'webhook']
const PRIV_LEVELS = [['ADMIN', 'Administrator'], ['OPERATOR', 'Operator'], ['USER', 'User']]
const BOND_MODES = ['balance-rr', 'active-backup', 'balance-xor', 'broadcast', '802.3ad', 'balance-tlb', 'balance-alb']
const TEST_SCRIPTS = ['smartctl-validate', 'memtester', 'stress-ng-cpu-short', 'fio', 'internet-connectivity', 'gpu-sanity']
const DEFAULT_TESTS = ['smartctl-validate', 'memtester', 'stress-ng-cpu-short']
const WORK_KINDS = [
  ['replace_dimm', 'Replace a DIMM'], ['replace_disk', 'Replace a disk'], ['replace_fan', 'Replace a fan'], ['reseat_gpu', 'Reseat a GPU'],
  ['clear_airflow', 'Clear an airflow obstruction'], ['restore_bmc_link', 'Re-seat the BMC management cable'],
]

function Field({ label, children, wide }) {
  return (
    <label className="maas-label" style={wide ? { gridColumn: '1 / -1' } : undefined}>
      {label}
      {children}
    </label>
  )
}

/** Machine > Configuration: MAAS power parameters plus the Check power button. */
export function PowerConfigCard({ machine, busy, onAction }) {
  const pp = machine.power_params
  const [form, setForm] = useState(() => ({
    power_type: pp?.power_type || 'ipmi',
    power_address: pp?.power_address || '',
    power_user: pp?.power_user || '',
    power_pass: '',
    power_driver: pp?.power_driver || 'LAN_2_0',
    privilege_level: pp?.privilege_level || 'ADMIN',
  }))
  if (!pp) return null
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  const check = machine.power_check
  return (
    <div className="maas-card" data-testid="bm-power-config">
      <div className="maas-card-head">Power configuration</div>
      <div className="maas-card-body maas-form-grid">
        <Field label="Power type">
          <select className="maas-select" aria-label="Power type" value={form.power_type} onChange={(e) => set('power_type', e.target.value)}>
            {POWER_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </Field>
        <Field label="BMC address">
          <input className="maas-input" aria-label="BMC address" value={form.power_address} onChange={(e) => set('power_address', e.target.value)} placeholder="10.20.0.101" />
        </Field>
        <Field label="BMC user">
          <input className="maas-input" aria-label="BMC user" value={form.power_user} onChange={(e) => set('power_user', e.target.value)} />
        </Field>
        <Field label={`BMC password${pp.power_pass_set ? ' (set, leave empty to keep)' : ''}`}>
          <input className="maas-input" type="password" aria-label="BMC password" autoComplete="off" value={form.power_pass} onChange={(e) => set('power_pass', e.target.value)} />
        </Field>
        {form.power_type === 'ipmi' && (
          <>
            <Field label="Power driver">
              <select className="maas-select" aria-label="Power driver" value={form.power_driver} onChange={(e) => set('power_driver', e.target.value)}>
                <option value="LAN_2_0">LAN_2_0 (IPMI 2.0 / RMCP+)</option>
                <option value="LAN">LAN (IPMI 1.5)</option>
              </select>
            </Field>
            <Field label="Privilege level">
              <select className="maas-select" aria-label="Privilege level" value={form.privilege_level} onChange={(e) => set('privilege_level', e.target.value)}>
                {PRIV_LEVELS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </Field>
          </>
        )}
      </div>
      <div className="maas-dialog-foot" style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        <button type="button" className="maas-btn maas-btn-positive" disabled={busy} onClick={() => onAction('setPower', form)}>
          Save power configuration
        </button>
        <button type="button" className="maas-btn" disabled={busy} onClick={() => onAction('checkPower')}>
          Check power
        </button>
        {check && (
          <span data-testid="bm-power-check" className={check.ok ? 'maas-health-ok' : 'maas-health-down'} style={{ fontSize: '0.8rem' }}>
            {check.ok ? 'Power OK' : `Power check failed: ${check.message}`}
          </span>
        )}
      </div>
    </div>
  )
}

/** Machine > Hardware: the inventory MAAS knows, and DC-Ops work orders (a human replaces parts). */
export function HardwarePanel({ machine, busy, onAction }) {
  const hw = machine.hw
  const [kind, setKind] = useState('replace_dimm')
  const [component, setComponent] = useState('')
  const [note, setNote] = useState('')
  if (!hw) return <div className="maas-empty">No hardware inventory for this machine.</div>
  const hint = { replace_dimm: 'slot, e.g. B2', replace_disk: 'disk, e.g. sdb', replace_fan: 'fan, e.g. FAN2', reseat_gpu: 'GPU slot, e.g. GPU0' }[kind] || 'no component needed'
  const orders = machine.work_orders || []
  return (
    <div data-testid="bm-hardware">
      <div className="maas-card">
        <div className="maas-card-head">Memory (DIMMs)</div>
        <div className="maas-table-wrap" style={{ maxHeight: 'none', border: 'none' }}>
          <table className="maas-table">
            <thead><tr><th className="no-sort">Slot</th><th className="no-sort">Size</th><th className="no-sort">Part</th></tr></thead>
            <tbody>
              {hw.dimms.map((d) => <tr key={d.slot}><td className="mono">DIMM_{d.slot}</td><td>{d.size_gb} GiB</td><td className="mono">{d.part}</td></tr>)}
            </tbody>
          </table>
        </div>
      </div>
      <div className="maas-card">
        <div className="maas-card-head">Disks and fans</div>
        <div className="maas-card-body" style={{ fontSize: '0.8rem' }}>
          <div>{hw.disks.map((d) => `${d.name} (${d.type} ${d.size_gb} GB, ${d.model})`).join(' · ')}</div>
          <div style={{ marginTop: 6 }}>{hw.fans.map((f) => f.id).join(', ')} · health is reported by the BMC and the hardware tests, not by MAAS inventory</div>
        </div>
      </div>
      <div className="maas-card">
        <div className="maas-card-head">DC-Ops work order</div>
        <div className="maas-card-body">
          <p style={{ margin: '0 0 8px', fontSize: '0.8rem', color: '#555' }}>
            DC-Ops only works on a machine that is marked Broken and powered off. A repair changes the hardware, so the machine must be commissioned again.
          </p>
          <div className="maas-form-grid">
            <Field label="Work">
              <select className="maas-select" aria-label="Work order type" value={kind} onChange={(e) => setKind(e.target.value)}>
                {WORK_KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </Field>
            <Field label={`Component (${hint})`}>
              <input className="maas-input" aria-label="Work order component" value={component} onChange={(e) => setComponent(e.target.value)} />
            </Field>
            <Field label="Note" wide>
              <input className="maas-input" aria-label="Work order note" value={note} onChange={(e) => setNote(e.target.value)} />
            </Field>
          </div>
          <div className="maas-dialog-foot">
            <button type="button" className="maas-btn maas-btn-positive" disabled={busy} onClick={() => onAction('workOrder', { kind, component, note })}>
              Open work order
            </button>
          </div>
          {orders.length > 0 && (
            <ul style={{ margin: '8px 0 0', paddingLeft: 18, fontSize: '0.8rem' }}>
              {orders.map((o) => <li key={o.id}>{o.id}: {o.kind.replace('_', ' ')} {o.component} ({o.status})</li>)}
            </ul>
          )}
        </div>
      </div>
    </div>
  )
}

/** Machine > Console: what the serial-over-LAN console shows at the moment. */
export function ConsolePanel({ machine, busy, onAction }) {
  const [lines, setLines] = useState(null)
  const open = async () => {
    const res = await onAction('consoleOpen')
    setLines(res?.console || [res?.error || 'No console output'])
  }
  return (
    <div className="maas-card" data-testid="bm-console">
      <div className="maas-card-head" style={{ display: 'flex', alignItems: 'center' }}>
        <span>Serial-over-LAN console</span>
        <div className="maas-toolbar-spacer" />
        <button type="button" className="maas-btn maas-btn-sm" disabled={busy} onClick={open}>Refresh console</button>
      </div>
      <pre className="maas-log mono" style={{ margin: 0, minHeight: 120, whiteSpace: 'pre-wrap' }}>
        {lines ? lines.join('\n') : `Press Refresh console to read ${machine.hostname}'s screen.`}
      </pre>
    </div>
  )
}

/** Machine > Tests: choose the scripts, then run them. */
export function TestPicker({ busy, onRun }) {
  const [sel, setSel] = useState(DEFAULT_TESTS)
  const toggle = (t) => setSel((s) => (s.includes(t) ? s.filter((x) => x !== t) : [...s, t]))
  return (
    <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
      {TEST_SCRIPTS.map((t) => (
        <label key={t} style={{ fontSize: '0.75rem', display: 'flex', gap: 4, alignItems: 'center' }}>
          <input type="checkbox" checked={sel.includes(t)} onChange={() => toggle(t)} aria-label={`Test ${t}`} />
          {t}
        </label>
      ))}
      <button type="button" className="maas-btn maas-btn-sm" disabled={busy || !sel.length} onClick={() => onRun(sel)}>
        Test hardware
      </button>
    </div>
  )
}

/** Network tab extras: bond editor, VLAN interface editor, per-interface IP editor, switch-port (LLDP) view. */
export function NetworkEditor({ machine, vlans, busy, onAction }) {
  const ifaces = machine.interfaces || []
  const physical = ifaces.filter((i) => !i.bond_members && !i.parent && !i.bond)
  const [members, setMembers] = useState(['eth0', 'eth1'])
  const [mode, setMode] = useState('balance-rr')
  const [lacp, setLacp] = useState('fast')
  const [xmit, setXmit] = useState('layer2')
  const [parent, setParent] = useState('')
  const [vlan, setVlan] = useState('')
  const [ipMode, setIpMode] = useState('static')
  const [ip, setIp] = useState('')
  const [edit, setEdit] = useState({ iface: '', vlan: '', ip_mode: 'auto', ip: '' })
  const toggle = (n) => setMembers((m) => (m.includes(n) ? m.filter((x) => x !== n) : [...m, n]))
  const parents = ifaces.filter((i) => !i.parent)
  const sw = machine.hw?.switch || {}
  return (
    <div data-testid="bm-network-editor">
      {Object.keys(sw).length > 0 && (
        <div className="maas-card">
          <div className="maas-card-head">Switch ports (LLDP)</div>
          <div className="maas-card-body" style={{ fontSize: '0.8rem' }}>
            {Object.entries(sw).map(([n, s]) => <div key={n}><span className="mono">{n}</span> connects to {s.port}: {s.mode === 'lacp' ? 'port-channel member (LACP active)' : 'access port'}, VLANs {s.vlans.join(', ')}</div>)}
          </div>
        </div>
      )}
      <div className="maas-card">
        <div className="maas-card-head">Create bond</div>
        <div className="maas-card-body maas-form-grid">
          <Field label="Members" wide>
            <span style={{ display: 'flex', gap: 10 }}>
              {physical.map((i) => (
                <label key={i.name} style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                  <input type="checkbox" checked={members.includes(i.name)} onChange={() => toggle(i.name)} aria-label={`Bond member ${i.name}`} />{i.name}
                </label>
              ))}
            </span>
          </Field>
          <Field label="Bond mode">
            <select className="maas-select" aria-label="Bond mode" value={mode} onChange={(e) => setMode(e.target.value)}>
              {BOND_MODES.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </Field>
          <Field label="LACP rate">
            <select className="maas-select" aria-label="LACP rate" value={lacp} onChange={(e) => setLacp(e.target.value)}>
              <option value="fast">fast</option><option value="slow">slow</option>
            </select>
          </Field>
          <Field label="Transmit hash policy">
            <select className="maas-select" aria-label="Transmit hash policy" value={xmit} onChange={(e) => setXmit(e.target.value)}>
              <option value="layer2">layer2</option><option value="layer2+3">layer2+3</option><option value="layer3+4">layer3+4</option>
            </select>
          </Field>
        </div>
        <div className="maas-dialog-foot">
          <button type="button" className="maas-btn maas-btn-positive" disabled={busy || members.length < 2}
            onClick={() => onAction('createBond', { interfaces: members, name: 'bond0', mode, lacp_rate: lacp, xmit_hash: xmit })}>
            Create bond
          </button>
        </div>
      </div>
      <div className="maas-card">
        <div className="maas-card-head">Add VLAN interface</div>
        <div className="maas-card-body maas-form-grid">
          <Field label="Parent">
            <select className="maas-select" aria-label="VLAN parent" value={parent} onChange={(e) => setParent(e.target.value)}>
              <option value="">(choose)</option>
              {parents.map((i) => <option key={i.name} value={i.name}>{i.name}</option>)}
            </select>
          </Field>
          <Field label="VLAN">
            <select className="maas-select" aria-label="VLAN" value={vlan} onChange={(e) => setVlan(e.target.value)}>
              <option value="">(choose)</option>
              {vlans.map((v) => <option key={v.name} value={v.name}>{v.name} (vid {v.vid})</option>)}
            </select>
          </Field>
          <Field label="IP mode">
            <select className="maas-select" aria-label="VLAN IP mode" value={ipMode} onChange={(e) => setIpMode(e.target.value)}>
              <option value="static">static</option><option value="auto">auto</option><option value="unconfigured">unconfigured</option>
            </select>
          </Field>
          <Field label="IP address">
            <input className="maas-input" aria-label="VLAN IP address" value={ip} onChange={(e) => setIp(e.target.value)} placeholder="10.30.0.21" />
          </Field>
        </div>
        <div className="maas-dialog-foot">
          <button type="button" className="maas-btn maas-btn-positive" disabled={busy || !parent || !vlan}
            onClick={() => onAction('vlanIface', { parent, vlan, ip_mode: ipMode, ip })}>
            Add VLAN interface
          </button>
        </div>
      </div>
      <div className="maas-card">
        <div className="maas-card-head">Edit interface</div>
        <div className="maas-card-body maas-form-grid">
          <Field label="Interface">
            <select className="maas-select" aria-label="Edit interface" value={edit.iface} onChange={(e) => setEdit({ ...edit, iface: e.target.value })}>
              <option value="">(choose)</option>
              {ifaces.map((i) => <option key={i.name} value={i.name}>{i.name}</option>)}
            </select>
          </Field>
          <Field label="New VLAN">
            <select className="maas-select" aria-label="Edit VLAN" value={edit.vlan} onChange={(e) => setEdit({ ...edit, vlan: e.target.value })}>
              <option value="">(unchanged)</option>
              {vlans.map((v) => <option key={v.name} value={v.name}>{v.name}</option>)}
            </select>
          </Field>
          <Field label="IP mode">
            <select className="maas-select" aria-label="Edit IP mode" value={edit.ip_mode} onChange={(e) => setEdit({ ...edit, ip_mode: e.target.value })}>
              <option value="auto">auto</option><option value="static">static</option><option value="dhcp">dhcp</option><option value="unconfigured">unconfigured</option>
            </select>
          </Field>
          <Field label="IP address">
            <input className="maas-input" aria-label="Edit IP address" value={edit.ip} onChange={(e) => setEdit({ ...edit, ip: e.target.value })} />
          </Field>
        </div>
        <div className="maas-dialog-foot">
          <button type="button" className="maas-btn" disabled={busy || !edit.iface} onClick={() => onAction('ifaceEdit', edit)}>Save interface</button>
        </div>
      </div>
    </div>
  )
}

/** Storage tab extras: RAID builder and format-and-mount. */
export function StorageEditor({ machine, busy, onAction }) {
  const disks = machine.hw?.disks || []
  const cfg = machine.storage_cfg || {}
  const raids = cfg.raids || []
  const [level, setLevel] = useState('10')
  const [picked, setPicked] = useState([])
  const [dev, setDev] = useState('')
  const [fs, setFs] = useState('ext4')
  const [mount, setMount] = useState('/data')
  const used = new Set(raids.flatMap((r) => r.devices))
  const free = disks.filter((d) => d.name !== cfg.boot_disk && !used.has(d.name))
  const targets = [...free.map((d) => d.name), ...raids.map((r) => r.name)]
  const toggle = (n) => setPicked((p) => (p.includes(n) ? p.filter((x) => x !== n) : [...p, n]))
  return (
    <div data-testid="bm-storage-editor">
      <div className="maas-card">
        <div className="maas-card-head">Create RAID</div>
        <div className="maas-card-body maas-form-grid">
          <Field label="RAID level">
            <select className="maas-select" aria-label="RAID level" value={level} onChange={(e) => setLevel(e.target.value)}>
              {['0', '1', '5', '6', '10'].map((l) => <option key={l} value={l}>RAID {l}</option>)}
            </select>
          </Field>
          <Field label="Members" wide>
            <span style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              {free.map((d) => (
                <label key={d.name} style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                  <input type="checkbox" checked={picked.includes(d.name)} onChange={() => toggle(d.name)} aria-label={`RAID member ${d.name}`} />{d.name}
                </label>
              ))}
            </span>
          </Field>
        </div>
        <div className="maas-dialog-foot">
          <button type="button" className="maas-btn maas-btn-positive" disabled={busy || picked.length < 2}
            onClick={() => onAction('storageOp', { op: 'create_raid', level: Number(level), devices: picked })}>
            Create RAID
          </button>
        </div>
      </div>
      <div className="maas-card">
        <div className="maas-card-head">Format and mount</div>
        <div className="maas-card-body maas-form-grid">
          <Field label="Device">
            <select className="maas-select" aria-label="Format device" value={dev} onChange={(e) => setDev(e.target.value)}>
              <option value="">(choose)</option>
              {targets.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </Field>
          <Field label="Filesystem">
            <select className="maas-select" aria-label="Filesystem" value={fs} onChange={(e) => setFs(e.target.value)}>
              {['ext4', 'xfs', 'btrfs'].map((f) => <option key={f} value={f}>{f}</option>)}
            </select>
          </Field>
          <Field label="Mount point">
            <input className="maas-input" aria-label="Mount point" value={mount} onChange={(e) => setMount(e.target.value)} />
          </Field>
        </div>
        <div className="maas-dialog-foot">
          <button type="button" className="maas-btn maas-btn-positive" disabled={busy || !dev}
            onClick={() => onAction('storageOp', { op: 'format', device: dev, fs, mount })}>
            Format and mount
          </button>
        </div>
        {Object.keys(cfg.mounts || {}).length > 0 && (
          <div className="maas-card-body" style={{ fontSize: '0.8rem' }}>
            Mounts: {Object.entries(cfg.mounts).map(([mp, d]) => `${mp} on ${d}`).join(' · ')}
          </div>
        )}
      </div>
    </div>
  )
}

/** Deployed machine: ping from the region controller to prove the network the deployment built. */
export function VerifyNetwork({ machine, busy, onAction }) {
  const [ip, setIp] = useState('')
  const [out, setOut] = useState('')
  if (machine.status !== 'Deployed' || !machine.deployed) return null
  const probe = async () => {
    const res = await onAction('probe', { ip })
    setOut(res?.output || res?.error || '')
  }
  return (
    <div className="maas-card" data-testid="bm-verify-network">
      <div className="maas-card-head">Verify network</div>
      <div className="maas-card-body" style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        <input className="maas-input" aria-label="Address to ping" placeholder="10.30.0.21" value={ip} onChange={(e) => setIp(e.target.value)} style={{ maxWidth: 200 }} />
        <button type="button" className="maas-btn" disabled={busy} onClick={probe}>Ping from region controller</button>
        {out && <span className="mono" style={{ fontSize: '0.8rem' }}>{out}</span>}
      </div>
    </div>
  )
}

/** IPMI page: a typed ipmitool console aimed at one machine's BMC. */
export function IpmiConsole({ sessionId, machines, onRefresh }) {
  const targets = machines.filter((m) => m.bmc || m.power_params)
  const [mid, setMid] = useState(targets[0]?.id ?? '')
  const [cmd, setCmd] = useState('')
  const [history, setHistory] = useState([])
  const endRef = useRef(null)
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [history])
  if (!targets.length) return null
  const target = targets.find((m) => String(m.id) === String(mid)) || targets[0]
  const send = async () => {
    const command = cmd.trim()
    if (!command) return
    setCmd('')
    let out
    try {
      const res = await baremetalApi.ipmitool(sessionId, target.id, command)
      out = res?.output ?? res?.error ?? ''
    } catch (e) {
      out = e?.response?.data?.error || 'ipmitool failed'
    }
    setHistory((h) => [...h.slice(-40), { host: target.hostname, command, out }])
    onRefresh?.()
  }
  return (
    <div className="maas-card" data-testid="bm-ipmi-console">
      <div className="maas-card-head" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span>ipmitool console (run from the MAAS region host)</span>
        <div className="maas-toolbar-spacer" />
        <select className="maas-select" style={{ width: 'auto' }} aria-label="Target BMC" value={target.id} onChange={(e) => setMid(e.target.value)}>
          {targets.map((m) => <option key={m.id} value={m.id}>{m.hostname}</option>)}
        </select>
      </div>
      <pre className="maas-log mono" style={{ margin: 0, minHeight: 160, maxHeight: 320, overflow: 'auto', whiteSpace: 'pre-wrap' }}>
        {history.length === 0 && 'Type an ipmitool command, for example: ipmitool -I lanplus -H <bmc address> -U <user> -P <password> chassis power status\n'}
        {history.map((h, i) => <div key={i}>{`$ ${h.command}\n${h.out}\n`}</div>)}
        <div ref={endRef} />
      </pre>
      <div className="maas-dialog-foot" style={{ display: 'flex', gap: 8 }}>
        <input className="maas-input mono" aria-label="ipmitool command" style={{ flex: 1 }} value={cmd} placeholder="ipmitool ..."
          onChange={(e) => setCmd(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') send() }} />
        <button type="button" className="maas-btn maas-btn-positive" onClick={send}>Run</button>
      </div>
    </div>
  )
}

/** Subnets page: per-VLAN DHCP and relay, and the dynamic ranges of each subnet. */
export function VlanDhcpCards({ state, busy, sessionId, run }) {
  const vlans = state?.maas?.vlans || []
  const subnets = state?.maas?.subnets || []
  const racks = (state?.maas?.controllers || []).filter((c) => c.type === 'rack')
  const [relay, setRelay] = useState({})
  const [range, setRange] = useState({})
  if (!vlans.length) return null
  return (
    <div data-testid="bm-vlans">
      <div className="maas-card">
        <div className="maas-card-head">VLANs</div>
        <div className="maas-table-wrap" style={{ maxHeight: 'none', border: 'none' }}>
          <table className="maas-table">
            <thead>
              <tr><th className="no-sort">VLAN</th><th className="no-sort">VID</th><th className="no-sort">DHCP</th><th className="no-sort">Rack</th><th className="no-sort">Relay to</th><th className="no-sort">Actions</th></tr>
            </thead>
            <tbody>
              {vlans.map((v) => (
                <tr key={v.name} data-testid={`bm-vlan-${v.name}`}>
                  <td className="mono">{v.name}</td>
                  <td>{v.vid}</td>
                  <td className={v.dhcp_on ? 'maas-health-ok' : 'maas-health-down'}>{v.dhcp_on ? 'enabled' : 'disabled'}</td>
                  <td>{v.primary_rack || '-'}</td>
                  <td>{v.relay_vlan || '-'}</td>
                  <td style={{ minWidth: 430 }}>
                    <div className="maas-toolbar" style={{ margin: 0, flexWrap: 'nowrap', alignItems: 'center' }}>
                      {!v.dhcp_on && (
                        <button type="button" className="maas-btn maas-btn-sm" disabled={busy}
                          onClick={() => run(() => baremetalApi.vlanConfigure(sessionId, { vlan: v.name, dhcp_on: true, primary_rack: racks[0]?.name || 'rack-1' }), `DHCP enabled on ${v.name}`)}>
                          Enable DHCP on {racks[0]?.name || 'rack-1'}
                        </button>
                      )}
                      {v.dhcp_on && (
                        <button type="button" className="maas-btn maas-btn-sm" disabled={busy}
                          onClick={() => run(() => baremetalApi.vlanConfigure(sessionId, { vlan: v.name, dhcp_on: false }), `DHCP disabled on ${v.name}`)}>
                          Disable DHCP
                        </button>
                      )}
                      {!v.dhcp_on && (
                        <>
                          <select className="maas-select" style={{ width: 'auto' }} aria-label={`Relay target for ${v.name}`} value={relay[v.name] || ''} onChange={(e) => setRelay({ ...relay, [v.name]: e.target.value })}>
                            <option value="">(no relay)</option>
                            {vlans.filter((o) => o.name !== v.name).map((o) => <option key={o.name} value={o.name}>{o.name}</option>)}
                          </select>
                          <button type="button" className="maas-btn maas-btn-sm" disabled={busy}
                            onClick={() => run(() => baremetalApi.vlanConfigure(sessionId, { vlan: v.name, relay_vlan: relay[v.name] || '' }), 'Relay updated')}>
                            Set relay
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="maas-card">
        <div className="maas-card-head">Subnets and dynamic ranges</div>
        <div className="maas-card-body">
          {subnets.map((s) => (
            <div key={s.cidr} data-testid={`bm-subnet-${s.cidr}`} style={{ marginBottom: 12 }}>
              <div><strong className="mono">{s.cidr}</strong> · VLAN {s.vlan} · gateway {s.gateway}</div>
              <div style={{ fontSize: '0.8rem', color: '#555' }}>
                {(s.ranges || []).length ? s.ranges.map((r) => `${r.type} ${r.start} - ${r.end}`).join(' · ') : 'No dynamic range'}
              </div>
              <div className="maas-toolbar" style={{ margin: '4px 0 0' }}>
                <input className="maas-input" aria-label={`Range start for ${s.cidr}`} placeholder="start" style={{ maxWidth: 150 }}
                  value={range[s.cidr]?.start || ''} onChange={(e) => setRange({ ...range, [s.cidr]: { ...range[s.cidr], start: e.target.value } })} />
                <input className="maas-input" aria-label={`Range end for ${s.cidr}`} placeholder="end" style={{ maxWidth: 150 }}
                  value={range[s.cidr]?.end || ''} onChange={(e) => setRange({ ...range, [s.cidr]: { ...range[s.cidr], end: e.target.value } })} />
                <button type="button" className="maas-btn maas-btn-sm" disabled={busy}
                  onClick={() => run(() => baremetalApi.subnetRange(sessionId, { cidr: s.cidr, op: 'add', start: range[s.cidr]?.start, end: range[s.cidr]?.end }), 'Dynamic range added')}>
                  Add dynamic range
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
