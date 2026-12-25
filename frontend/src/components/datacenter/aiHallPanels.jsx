// Side panel of the AI datacenter: alarms, cases, devices, parts store, plant and one device in detail.
// Every action works here as well as in the 3D view, so the floor is usable without WebGL.
import { useState } from 'react'
import { BuildPanel } from './aiHallBuild'

const HOT_SWAP = ['drive', 'psu', 'fan', 'sfp', 'tapedrive', 'cma']
export const KIND_LABEL = {
  gpu: 'GPUs', cpu: 'CPUs', dimm: 'Memory (DIMMs)', drive: 'Drives', controller: 'Controllers', nic: 'Network adapters',
  sfp: 'Transceivers', tapedrive: 'Tape drives', psu: 'Power supplies', fan: 'Fans', board: 'System board', rail: 'Rails',
  cma: 'Cable management arm', heatsink: 'CPU heatsinks', gpubase: 'GPU baseboard', nvswitch: 'NVSwitches', pcisw: 'PCIe switch',
  bmcmod: 'BMC module', dpu: 'DPU', cable: 'cable',
}
const CONSUMABLE = ['drive', 'psu', 'fan', 'sfp', 'cma']
/** "vendor:kind:model" shelf keys, as the engine keeps them. */
export const spareKey = (vendor, kind, label) => `${vendor}:${kind}:${label}`
export const spareName = (key) => {
  const [vendor, kind, ...rest] = key.split(':')
  return kind === 'cable' ? `${rest.join(':')} cable` : `${vendor} ${rest.join(':')}`
}
const STATUS_LABEL = { up: 'Running', off: 'Powered off', 'no-power': 'No power', 'post-failed': 'POST failed' }
const CASE_STEPS = [
  ['diagnosed', 'Diagnose and collect the support bundle'], ['case', 'Open the case with the right vendor'],
  ['received', 'Receive the replacement at the loading dock'], ['replaced', 'Drain, power down and swap the part'],
  ['verified', 'Power up and verify'], ['returned', 'Return the defective part'], ['closed', 'Close the case'],
]

export function CaseCard({ ticket, act, busy }) {
  const step = (op) => act('aihall_ticket', { op, ticket: ticket.id })
  const s = ticket.steps
  return (
    <div className="aih-selected" data-testid={`aih-case-${ticket.id}`}>
      <b>{ticket.id}</b> · {ticket.vendor} · {ticket.device} {ticket.slot}
      <br /><em>{ticket.status === 'triage' ? `${ticket.vendor} is reviewing the case` : ticket.status === 'shipped' ? `In transit, arrives in ${ticket.eta_seconds} s` : ticket.status === 'at-dock' ? 'Waiting at the loading dock' : ticket.status}</em>
      <ol className="aih-steps">
        {CASE_STEPS.map(([key, label]) => <li key={key} className={s[key] ? 'done' : ''}>{label}</li>)}
      </ol>
      {ticket.status !== 'closed' && (
        <div className="aih-row">
          {ticket.status === 'at-dock' && <button type="button" disabled={busy} onClick={() => step('receive')}>Receive delivery</button>}
          <button type="button" disabled={busy || s.verified} onClick={() => step('verify')}>Verify repair</button>
          <button type="button" disabled={busy || s.returned} onClick={() => step('return')}>Return old part</button>
          <button type="button" disabled={busy} onClick={() => step('close')}>Close case</button>
        </div>
      )}
      <details><summary>History</summary>{ticket.history.map((h) => <div key={h}>{h}</div>)}</details>
    </div>
  )
}

function OpenCase({ hall, device, part, act, busy }) {
  const [vendor, setVendor] = useState('')
  if (hall.tickets.some((t) => t.device === device.id && t.part === part.id && t.status !== 'closed')) return <p className="aih-hint">A case is open for this part.</p>
  return (
    <div className="aih-row">
      <select aria-label="Vendor" value={vendor} onChange={(e) => setVendor(e.target.value)}>
        <option value="">Vendor support…</option>
        {Object.entries(hall.portals).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select>
      <button type="button" disabled={busy || !vendor} onClick={() => act('aihall_ticket', { op: 'open', device: device.id, part: part.id, vendor })}>Open case</button>
    </div>
  )
}

export function DeviceDetail({ hall, device, selection, select, view, setView, act, busy }) {
  const part = device.parts.find((p) => p.id === selection.part)
  const cable = device.cables.find((c) => c.id === selection.cable)
  const power = (op) => act('aihall_power', { server: device.id, op })
  const node = device.kind === 'gpu' || device.kind === 'compute'
  const railed = device.parts.some((p) => p.kind === 'rail')
  const cabled = device.cables.filter((c) => c.connected).length
  return (
    <section aria-label={`Device ${device.id}`}>
      <button type="button" className="aih-link" onClick={() => { select(null); setView('walk') }}>&larr; All devices</button>
      <h3>{device.id} <small>{device.vendor} {device.model}</small></h3>
      <p>Rack {device.rack} U{device.u} · mgmt {device.os_ip}{device.bmc_ip && ` · BMC ${device.bmc_ip}`}</p>
      <p data-testid="aih-status">
        <b className={`aih-badge ${device.status}`}>{STATUS_LABEL[device.status]}</b> {device.watts} W
        {device.gpu_temp != null && ` · GPU ${device.gpu_temp} °C`}{device.throttling && ' · throttling'}{device.drained && ' · drained'}
        {device.racked === false && ' · out of the rack'}{device.identify && ' · ID light on'}
      </p>
      <div className="aih-row">
        <button type="button" aria-pressed={view === 'service'} onClick={() => setView('service')}>Pull out on lift</button>
        <button type="button" aria-pressed={view === 'rear'} onClick={() => setView('rear')}>Look at rear</button>
        <button type="button" aria-pressed={view === 'walk'} onClick={() => setView('walk')}>Step back</button>
      </div>
      <div className="aih-row">
        {device.power === 'on'
          ? <button type="button" disabled={busy} onClick={() => power('off')}>Power off</button>
          : <button type="button" disabled={busy} onClick={() => power('on')}>Power on</button>}
        <button type="button" disabled={busy} onClick={() => power('cycle')}>Power cycle</button>
        <button type="button" disabled={busy} onClick={() => act('aihall_lid', { server: device.id, open: !device.lid_open })}>
          {device.lid_open ? 'Close lid' : 'Open lid'}
        </button>
      </div>
      <div className="aih-row">
        {node && (
          <button type="button" disabled={busy} onClick={() => act('aihall_exec', { line: `scontrol update nodename=${device.id} state=${device.drained ? 'resume' : 'drain'}`, host: 'workstation' })}>
            {device.drained ? 'Resume node' : 'Drain node'}
          </button>
        )}
        <button type="button" disabled={busy} onClick={() => act('aihall_esd', { on: !hall.esd })} aria-pressed={hall.esd}>ESD strap {hall.esd ? 'on' : 'off'}</button>
        <button type="button" disabled={busy} onClick={() => act('aihall_diag', { server: device.id })}>{device.diag ? 'Bundle collected' : 'Collect support bundle'}</button>
      </div>

      <div className="aih-row">
        <button type="button" disabled={busy} onClick={() => act('aihall_cable', { server: device.id, cable: 'all', connected: cabled === 0 })}>
          {cabled === 0 ? 'Reconnect all rear cables' : 'Unplug all rear cables'}
        </button>
        {railed && (
          <button type="button" disabled={busy} onClick={() => act('aihall_rack', { server: device.id, racked: device.racked === false })}>
            {device.racked === false ? 'Rack and latch' : 'Take out of the rack'}
          </button>
        )}
        {device.bmc_configured === false && (
          <button type="button" disabled={busy} onClick={() => act('aihall_bmc', { server: device.id })}>
            Set BMC address {device.bmc_ip}
          </button>
        )}
      </div>

      {part && (
        <div className="aih-selected" data-testid="aih-selected">
          <b>{part.slot}</b> · {part.label}
          <br />{part.present ? `Serial ${part.serial} · ${part.health === 'ok' ? 'healthy' : 'FAILED'}` : 'Slot is empty'}
          {part.pn && <><br />Part number {part.pn}</>}
          <br /><em>{HOT_SWAP.includes(part.kind) ? 'Hot-swappable'
            : part.kind === 'rail' ? 'Needs: powered off, all cables out, chassis out of the rack'
              : 'Needs: powered off, all cords out, lid open, ESD strap'}</em>
          {!part.present && <SparePicker hall={hall} device={device} part={part} act={act} busy={busy} />}
          <div className="aih-row">
            {part.present
              ? <button type="button" disabled={busy} onClick={() => act('aihall_part', { server: device.id, part: part.id, op: 'remove' })}>Remove {part.slot}</button>
              : <button type="button" disabled={busy} onClick={() => act('aihall_part', { server: device.id, part: part.id, op: 'install' })}>Install spare in {part.slot}</button>}
          </div>
          {(!part.present ? hall.returns?.some((r) => r.device === device.id && r.part === part.id) : part.health !== 'ok') &&
            <OpenCase key={part.id} hall={hall} device={device} part={part} act={act} busy={busy} />}
        </div>
      )}
      {cable && (
        <div className="aih-selected" data-testid="aih-selected">
          <b>{cable.port}</b> {cable.type} cable to {cable.to} {cable.to_port} · {!cable.connected ? 'UNPLUGGED' : cable.link ? 'link up' : 'connected, no link'}
          {cable.type !== 'power' && cable.to !== 'carrier' && <Repatch key={cable.id} hall={hall} device={device} cable={cable} act={act} busy={busy} />}
          <div className="aih-row">
            <button type="button" disabled={busy} onClick={() => act('aihall_cable', { server: device.id, cable: cable.id, connected: !cable.connected })}>
              {cable.connected ? `Unplug ${cable.port}` : `Plug in ${cable.port}`}
            </button>
          </div>
        </div>
      )}
      <Paperwork hall={hall} device={device} act={act} busy={busy} />
      {hall.tickets.filter((t) => t.device === device.id && t.status !== 'closed').map((t) => <CaseCard key={t.id} ticket={t} act={act} busy={busy} />)}

      {Object.keys(KIND_LABEL).filter((kind) => device.parts.some((p) => p.kind === kind)).map((kind) => (
        <div key={kind} className="aih-group">
          <span>{KIND_LABEL[kind]}</span>
          <div>
            {device.parts.filter((p) => p.kind === kind).map((p) => (
              <button type="button" key={p.id} aria-pressed={selection.part === p.id}
                className={!p.present ? 'empty' : p.health !== 'ok' ? 'bad' : ''}
                title={!p.present ? 'empty slot' : p.health}
                onClick={() => select({ device: device.id, part: p.id })}>{p.slot}</button>
            ))}
          </div>
        </div>
      ))}
      <div className="aih-group">
        <span>Cables (rear)</span>
        <div>
          {device.cables.map((c) => (
            <button type="button" key={c.id} aria-pressed={selection.cable === c.id} className={c.link ? '' : 'bad'}
              title={`${c.type} to ${c.to} ${c.to_port}`} onClick={() => select({ device: device.id, cable: c.id })}>
              {c.type === 'power' ? `${c.port} cord` : c.port}
            </button>
          ))}
        </div>
      </div>
      <details><summary>Event log</summary>{device.sel.map((e) => <div key={e.id}>{e.severity}: {e.message}</div>)}</details>
    </section>
  )
}

/** Fit a spare. The shelf may hold look-alikes for other machines: only the right model goes in. */
function SparePicker({ hall, device, part, act, busy }) {
  const wanted = spareKey(device.vendor, part.kind, part.label)
  const shelf = Object.entries(hall.stock).filter(([k, n]) => n > 0 && k.split(':')[1] === part.kind)
  const [pick, setPick] = useState('')
  const price = hall.order_price?.[part.kind]
  return (
    <>
      <br />Matching spares in store: {hall.stock[wanted] || 0}
      <div className="aih-row">
        {shelf.length > 0 && (
          <>
            <select aria-label="Spare from the shelf" value={pick} onChange={(e) => setPick(e.target.value)}>
              <option value="">Spares on the shelf…</option>
              {shelf.map(([k, n]) => <option key={k} value={k}>{spareName(k)} · {hall.part_numbers?.[k]} ×{n}</option>)}
            </select>
            <button type="button" disabled={busy || !pick} onClick={() => act('aihall_part', { server: device.id, part: part.id, op: 'install', spare: pick })}>Fit selected</button>
          </>
        )}
        {CONSUMABLE.includes(part.kind) && price && (
          <button type="button" disabled={busy} onClick={() => act('aihall_order', { key: wanted })}>Order one ({price} coins)</button>
        )}
      </div>
    </>
  )
}

/** Move a data cable to another free port, or pull a new one from stock. */
function Repatch({ hall, device, cable, act, busy }) {
  const [target, setTarget] = useState('')
  const taken = new Set(hall.devices.flatMap((d) => d.cables.filter((c) => c.connected).map((c) => `${c.to} ${c.to_port}`)))
  const free = hall.devices.filter((d) => d.id !== device.id && (cable.type === 'infiniband') === (d.id === 'leaf-ib-01'))
    .flatMap((d) => (d.ports || []).map((port) => `${d.id} ${port}`)).filter((key) => !taken.has(key))
  const key = `any:cable:${cable.type}`
  return (
    <div className="aih-row">
      <select aria-label="Patch to port" value={target} onChange={(e) => setTarget(e.target.value)}>
        <option value="">Move to port…</option>
        {free.map((f) => <option key={f} value={f}>{f}</option>)}
      </select>
      <button type="button" disabled={busy || !target} onClick={() => {
        const [to, port] = target.split(' ')
        act('aihall_cable', { server: device.id, cable: cable.id, to, to_port: port })
        setTarget('')
      }}>Patch</button>
      {!cable.connected && (
        <button type="button" disabled={busy} onClick={() => act('aihall_cable', { server: device.id, cable: cable.id, op: 'replace' })}>
          Replace cable ({hall.stock[key] || 0} in store)
        </button>
      )}
    </div>
  )
}

/** Change record, lockout tag and CMDB: the paperwork of a hands-on job. */
function Paperwork({ hall, device, act, busy }) {
  const pending = (hall.cmdb || []).filter((c) => c.device === device.id && !c.recorded)
  const corded = device.cables.some((c) => c.type === 'power' && c.connected)
  return (
    <div className="aih-row" data-testid="aih-paperwork">
      <button type="button" disabled={busy} onClick={() => act('aihall_change', { server: device.id, op: device.change === 'open' ? 'close' : 'open' })}>
        {device.change === 'open' ? 'Close change' : 'Open change'}
      </button>
      <button type="button" disabled={busy || (!device.loto && (device.power === 'on' || corded))} aria-pressed={Boolean(device.loto)}
        onClick={() => act('aihall_loto', { server: device.id, on: !device.loto })}>
        {device.loto ? 'Remove lockout tag' : 'Apply lockout tag'}
      </button>
      {pending.length > 0 && (
        <button type="button" disabled={busy} onClick={() => act('aihall_cmdb', { server: device.id })}>Record in CMDB ({pending.length})</button>
      )}
    </div>
  )
}

function PlantList({ hall, act, busy, selection }) {
  const plant = [
    { id: 'UTILITY', on: hall.utility }, { id: 'GENERATOR', on: hall.generator_ok },
    ...hall.ups.map((u) => ({ id: u.id, on: u.online })), ...hall.cracs.map((u) => ({ id: u.id, on: u.running })),
    ...hall.chillers.map((u) => ({ id: u.id, on: u.running })), ...hall.pdus.map((u) => ({ id: u.id, on: u.on })),
  ]
  const picked = selection?.unit
  return (
    <>
      <p>Inlet {hall.inlet_c} °C · generator {hall.generator_running ? 'running' : 'standby'}</p>
      {hall.power_source && (
        <p data-testid="aih-power" className={hall.power_source === 'utility' ? '' : 'aih-error'}>
          Power from {hall.power_source} · UPS battery {hall.battery_s} s{hall.cooling_powered === false && ' · cooling stopped'}
        </p>
      )}
      {plant.map((u) => (
        <div key={u.id} className={`aih-unit${picked === u.id || (picked === 'PDU' && u.id.startsWith('PDU')) ? ' sel' : ''}`}>
          <span>{u.id}</span><span className={u.on ? 'aih-ok' : 'aih-error'}>{u.on ? 'on' : 'off'}</span>
          <button type="button" disabled={busy} onClick={() => act('aihall_plant', { unit: u.id, on: !u.on })}>
            {u.on ? `Switch off ${u.id}` : `Switch on ${u.id}`}
          </button>
        </div>
      ))}
    </>
  )
}

function StoreList({ hall, act, busy }) {
  const open = hall.tickets.filter((t) => t.status === 'at-dock' || t.status === 'shipped')
  return (
    <>
      <h4>On the shelves</h4>
      {Object.entries(hall.stock).map(([key, n]) => {
        const kind = key.split(':')[1]
        const price = hall.order_price?.[kind]
        return (
          <div key={key} className="aih-unit">
            <span>{spareName(key)}{hall.part_numbers?.[key] ? ` · ${hall.part_numbers[key]}` : ''}</span><b>×{n}</b>
            {price && n < 2 && (
              <button type="button" disabled={busy} aria-label={`Order ${spareName(key)}`} onClick={() => act('aihall_order', { key })}>Order ({price})</button>
            )}
          </div>
        )
      })}
      {(hall.orders || []).map((o) => <p key={`${o.key}${o.eta}`} className="aih-hint">On order: {spareName(o.key)}, {o.eta_seconds} s</p>)}
      <p className="aih-hint">GPUs, CPUs, memory, adapters, system boards and rails are only supplied by the vendor against a case.</p>
      <h4>Loading dock</h4>
      {open.length === 0 && <p>Nothing in transit.</p>}
      {open.map((t) => <CaseCard key={t.id} ticket={t} act={act} busy={busy} />)}
      <h4>Defective parts to return</h4>
      {hall.returns.length === 0 && <p>None.</p>}
      {hall.returns.map((r) => <div key={r.serial}>{r.device} {r.part} · {r.serial}</div>)}
    </>
  )
}

export const TABS = [['shift', 'Shift'], ['build', 'Build'], ['cases', 'Cases'], ['store', 'Parts'], ['plant', 'Plant'], ['guide', 'Guide']]

export function Overview({ hall, tab, setTab, select, setView, act, busy, selection, carrying, setCarrying }) {
  return (
    <section>
      <div className="aih-row" role="tablist">
        {TABS.map(([id, label]) => <button type="button" role="tab" key={id} aria-selected={tab === id} onClick={() => setTab(id)}>{label}</button>)}
      </div>
      {tab === 'shift' && (
        <>
          <h3>Alarms</h3>
          {hall.issues.length === 0
            ? <p className="aih-ok" data-testid="aih-healthy">All systems healthy.</p>
            : (
              <ul className="aih-issues">
                {hall.issues.map((i) => (
                  <li key={`${i.device}-${i.text}`} className={i.severity}>
                    {i.device
                      ? <button type="button" className="aih-link" onClick={() => { select({ device: i.device, part: i.part || undefined }); setView('service') }}>{i.device}</button>
                      : null} {i.text}
                  </li>
                ))}
              </ul>
            )}
          <div className="aih-row">
            <button type="button" disabled={busy} onClick={() => act('aihall_fault', {})}>Raise a new fault</button>
            <button type="button" disabled={busy} onClick={() => act('aihall_reset', {})}>Restart shift</button>
          </div>
          <h3>Racks</h3>
          {hall.devices.map((d) => (
            <button type="button" key={d.id} className="aih-server" onClick={() => { select({ device: d.id }); setView('service') }}>
              <i className={`aih-dot ${d.health}`} aria-hidden="true" />
              <b>{d.id}</b> {d.vendor} · {d.rack} U{d.u}
              <span className={`aih-badge ${d.status}`}>{STATUS_LABEL[d.status]}</span>
            </button>
          ))}
        </>
      )}
      {tab === 'cases' && (
        <>
          <h3>Vendor cases</h3>
          {hall.tickets.length === 0 && <p>No cases yet. Select a failed part, collect the support bundle, then open a case.</p>}
          {[...hall.tickets].reverse().map((t) => <CaseCard key={t.id} ticket={t} act={act} busy={busy} />)}
        </>
      )}
      {tab === 'build' && <BuildPanel hall={hall} act={act} busy={busy} carrying={carrying} setCarrying={setCarrying} />}
      {tab === 'store' && <StoreList hall={hall} act={act} busy={busy} />}
      {tab === 'plant' && <><h3>Power and cooling</h3><PlantList hall={hall} act={act} busy={busy} selection={selection} /></>}
      {tab === 'guide' && (
        <>
          <h3>How a shift works</h3>
          <ol>
            <li>Walk in, sign in at reception and take your badge.</li>
            <li>Read the alarms (NOC video wall or this panel).</li>
            <li>Diagnose from the workstation: BMC event log, SSH, dmesg, nvidia-smi, ibstat, switch CLI.</li>
            <li>Collect the support bundle and open a case with the vendor who made the machine.</li>
            <li>Receive the delivery at the loading dock.</li>
            <li>Drain the node, power off, pull the cords, open the lid, wear the ESD strap, swap the part.</li>
            <li>Close up, power on, resume the node, verify, return the old part, close the case.</li>
          </ol>
          <p>Drives, PSUs, fans, transceivers, tape drives and cable management arms are hot-swappable; some have a spare on the shelf.</p>
          <p>Rails: power off, unplug every cable, take the chassis out of the rack (heavy servers use the lift). System board: a cold swap; afterwards the BMC needs its address set again.</p>
          <p>Controls: click the view to look with the mouse (Esc releases), WASD to walk, Shift to run, E or click to use what you look at. Arrow keys also walk and turn.</p>
        </>
      )}
    </section>
  )
}
