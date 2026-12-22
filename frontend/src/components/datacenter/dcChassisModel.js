/**
 * Pure model for the open-chassis server view. Everything here is derived from the server record the backend
 * returns (backend/apps/vmware_sim/datacenter_engine.py + datacenter_digital_twin.py): `hardware`, `motherboard`,
 * `raid`, `components`, `power_feeds`, `bios`, `bmc`. Nothing is invented: when the backend does not say which
 * unit of a kind is faulty, every unit of that kind is flagged as "kind-level" and says so.
 */

const BAD = new Set(['failed', 'fail', 'dead', 'damaged', 'offline', 'critical', 'down'])
const WARN = new Set(['degraded', 'unseated', 'loose', 'warning', 'rebuilding', 'foreign', 'predictive', 'empty-fault'])

/** Map a backend status string to a severity rank: 0 ok/neutral, 1 warn, 2 fault. */
export function severityOf(status) {
  const s = String(status ?? '').toLowerCase()
  if (BAD.has(s)) return 2
  if (WARN.has(s)) return 1
  return 0
}

/** LED: { color: 'green'|'amber'|'off', mode: 'solid'|'blink' }. Fault blinks amber, a warning is solid amber,
 *  healthy+powered is green (blinking when `activity`, e.g. a drive that is online). Unpowered is dark. */
export function ledFor(severity, { powered = true, activity = false, present = true } = {}) {
  if (!present) return { color: 'off', mode: 'solid' }
  if (severity >= 2) return { color: 'amber', mode: 'blink' }
  if (severity === 1) return { color: 'amber', mode: 'solid' }
  if (!powered) return { color: 'off', mode: 'solid' }
  return { color: 'green', mode: activity ? 'blink' : 'solid' }
}

const isGpu = (d) => /nvidia|instinct|\bgpu\b|a40|h100|a100|l40/i.test(d || '')
const isNic = (d) => /connectx|mellanox|\bnic\b|ethernet|gbe/i.test(d || '')
const isRaid = (d) => /perc|smart array|raid|megaraid|9500|12g sas/i.test(d || '')
const isHba = (d) => /emulex|hba|lpe|qlogic|fibre|\bfc\d/i.test(d || '')

export function pcieKind(device) {
  if (!device) return 'pcie'
  if (isGpu(device)) return 'gpu'
  if (isRaid(device)) return 'raid'
  if (isHba(device)) return 'hba'
  if (isNic(device)) return 'nic'
  return 'pcie'
}

/** Feed letter for a PSU id: PSU1 -> A, PSU2 -> B (convention of this view; the backend only stores `power_feeds`). */
export function feedForPsu(psuId, index = 0) {
  const m = /(\d+)$/.exec(String(psuId || ''))
  const n = m ? Number(m[1]) - 1 : index
  return String.fromCharCode(65 + Math.max(0, n))
}

export function serverFeeds(server) {
  const f = server?.power_feeds
  return Array.isArray(f) && f.length ? f.map((x) => String(x).toUpperCase()) : ['A']
}

const kindFault = (server, kind) => severityOf((server?.components || {})[kind]) > 0

/** Build the part list. Each part: { id, kind, label, status, severity, led, detail, note, slot }. */
export function buildChassis(server) {
  const srv = server || {}
  const powered = srv.power_state === 'on'
  const mb = srv.motherboard || {}
  const hw = srv.hardware || {}
  const raid = srv.raid || {}
  const sm = srv.service_mode || {}
  const coverOpen = !!(mb.cover_open || sm.cover_open)
  const parts = []

  // -- CPUs
  ;(mb.cpu_sockets || []).forEach((c) => {
    const populated = c.populated !== false
    const sev = !populated ? 0 : Math.max(severityOf(c.status), c.paste_applied === false ? 1 : 0)
    parts.push({
      id: c.id, kind: 'cpu', label: c.id, slot: c.id, populated,
      status: populated ? c.status || 'healthy' : 'empty', severity: sev,
      led: ledFor(sev, { powered, present: populated }),
      detail: populated ? `${c.die || 'CPU'} · ${c.temp_c ?? '?'} C${c.heatsink ? '' : ' · NO HEATSINK'}${c.paste_applied === false ? ' · paste not applied' : ''}` : 'socket empty',
      heatsink: !!c.heatsink, paste: c.paste_applied !== false,
    })
  })

  // -- DIMMs
  const dimmKind = kindFault(srv, 'dimm')
  const dimmSlots = mb.dimm_slots || []
  const anyDimmSpecific = dimmSlots.some((d) => severityOf(d.status) > 0 || d.clips_locked === false)
  dimmSlots.forEach((d) => {
    const unseated = d.clips_locked === false
    let sev = Math.max(severityOf(d.status), unseated ? 1 : 0, Number(d.ecc_corrections_24h) > 0 && severityOf(d.status) === 0 ? 1 : 0)
    let note = ''
    if (!anyDimmSpecific && dimmKind) { sev = Math.max(sev, 1); note = 'kind-level fault: backend does not say which DIMM' }
    parts.push({
      id: d.id, kind: 'dimm', label: d.id, slot: d.id, populated: d.populated !== false,
      status: unseated ? 'unseated' : d.status || 'healthy', severity: sev,
      led: ledFor(sev, { powered, present: d.populated !== false }),
      detail: `${d.module || 'DIMM'} · ECC corr 24h ${d.ecc_corrections_24h ?? 0}${unseated ? ' · clips open' : ''}`,
      note, clipsLocked: d.clips_locked !== false,
    })
  })

  // -- PCIe: GPUs / NICs / RAID / HBA
  ;(mb.pcie_slots || []).forEach((p) => {
    const kind = pcieKind(p.device)
    const present = !!p.device
    let sev = present ? severityOf(p.status) : 0
    let note = ''
    if (present && sev === 0 && kindFault(srv, kind) && kind !== 'pcie') {
      const specific = (mb.pcie_slots || []).some((q) => pcieKind(q.device) === kind && severityOf(q.status) > 0)
      if (!specific) { sev = 1; note = 'kind-level fault: backend does not say which card' }
    }
    parts.push({
      id: p.id, kind, label: p.id, slot: p.id, populated: present,
      status: present ? p.status || 'healthy' : 'empty', severity: sev,
      led: ledFor(sev, { powered, present, activity: present && powered && Number(p.bw_gbs) > 0 }),
      detail: present ? `${p.device} · Gen${p.gen} x${p.lanes} · ${p.bw_gbs ?? 0} GB/s` : `empty · Gen${p.gen} x${p.lanes}`,
      note, device: p.device || null, pcie: true,
    })
  })

  // -- Drive bays (hardware.storage merged with raid.physical_disks by bay)
  const diskKind = kindFault(srv, 'disk')
  const pds = raid.physical_disks || []
  const bays = (hw.storage || []).map((b) => ({ bay: b.bay, model: b.model, size_gb: b.size_gb, bus: b.bus, status: b.status }))
  pds.forEach((pd) => { if (!bays.some((b) => b.bay === pd.bay)) bays.push({ bay: pd.bay, model: pd.model, size_gb: pd.size_gb, bus: pd.bus, status: pd.status }) })
  bays.sort((a, b) => (a.bay ?? 0) - (b.bay ?? 0))
  const anyBayBad = bays.some((b) => severityOf(b.status) > 0) || pds.some((d) => severityOf(d.status) > 0)
  bays.forEach((b) => {
    const pd = pds.find((d) => d.bay === b.bay)
    const st = pd ? (severityOf(pd.status) >= severityOf(b.status) ? pd.status : b.status) : b.status
    let sev = severityOf(st)
    let note = ''
    if (!anyBayBad && diskKind) { sev = Math.max(sev, 1); note = 'kind-level fault: backend does not say which drive' }
    if (pd && pd.smart && pd.smart !== 'OK') sev = Math.max(sev, 1)
    parts.push({
      id: `BAY${b.bay}`, kind: 'drive', label: `Bay ${b.bay}`, slot: b.bay, populated: true,
      status: st || 'healthy', severity: sev,
      led: ledFor(sev, { powered, activity: powered && String(st).toLowerCase() === 'online' }),
      detail: `${b.model || 'drive'} · ${b.size_gb ?? '?'} GB ${b.bus || ''}${pd ? ` · SMART ${pd.smart}` : ''}`, note,
    })
  })

  // -- Fans
  const fanKind = kindFault(srv, 'fan')
  const fans = hw.fans || []
  const anyFanBad = fans.some((f) => severityOf(f.status) > 0)
  fans.forEach((f) => {
    let sev = severityOf(f.status)
    let note = ''
    if (!anyFanBad && fanKind) { sev = 1; note = 'kind-level fault: backend does not say which fan' }
    parts.push({
      id: f.id, kind: 'fan', label: f.id, slot: f.id, populated: true,
      status: f.status || 'healthy', severity: sev, rpm: f.rpm,
      led: ledFor(sev, { powered }),
      detail: `${f.rpm ?? 0} rpm`, note,
    })
  })

  // -- PSUs + power cords (power_feeds: PSU1<->feed A, PSU2<->feed B by this view's convention)
  const feeds = serverFeeds(srv)
  const psuKind = kindFault(srv, 'power')
  const psus = hw.psus || []
  const anyPsuBad = psus.some((p) => severityOf(p.status) > 0)
  psus.forEach((p, i) => {
    const feed = feedForPsu(p.id, i)
    const corded = feeds.includes(feed) && !sm.power_cables_disconnected
    let sev = severityOf(p.status)
    let note = ''
    if (!anyPsuBad && psuKind) { sev = 1; note = 'kind-level fault: backend does not say which PSU' }
    if (!corded) sev = Math.max(sev, 1)
    parts.push({
      id: p.id, kind: 'psu', label: p.id, slot: p.id, populated: true,
      status: p.status || 'healthy', severity: sev, feed, corded,
      led: ledFor(sev, { powered: powered && corded }),
      detail: `${p.watts ?? '?'} W${p.redundant ? ' redundant' : ''} · feed ${feed} ${corded ? 'corded' : 'cord OUT'}`, note,
    })
  })

  // -- Network cables
  ;(hw.cables || []).forEach((c) => {
    const sev = severityOf(c.status)
    parts.push({
      id: c.id, kind: 'cable', label: c.id, slot: c.id, populated: true,
      status: c.status || 'seated', severity: sev, port: c.port, cableType: c.type,
      led: ledFor(sev, { powered, activity: sev === 0 && powered }),
      detail: `${c.type || 'cable'} · ${c.port || '?'} · ${c.status || 'seated'}`, note: '',
    })
  })

  return { server: srv, powered, coverOpen, railsExtended: !!sm.rails_extended, feeds, parts }
}

export const partsOfKind = (chassis, ...kinds) => chassis.parts.filter((p) => kinds.includes(p.kind))

/** Actions a part offers. Each action: { id, label, call: [method, ...args] | null, enabled, reason, danger, hint }.
 *  `call` is a descriptor consumed by runChassisAction against the real datacenterApi: nothing here mutates state. */
export function partActions(part, chassis) {
  if (!part) return []
  const sid = chassis.server?.id
  const needCover = chassis.coverOpen ? null : 'Open the chassis cover first'
  const act = (id, label, call, extra = {}) => ({ id, label, call, enabled: !extra.reason, danger: false, ...extra })
  switch (part.kind) {
    case 'dimm':
      return [
        act('dimm-reseat', part.clipsLocked ? 'Pull (unlatch clips)' : 'Seat + latch clips',
          ['motherboardOps', sid, 'reseat_dimm', { slot_id: part.slot }], { reason: needCover }),
        act('dimm-replace', 'Replace module', ['replaceDimmSlot', sid, part.slot],
          { danger: true, reason: needCover, hint: 'Graded labs require the host powered off first (backend enforces it).' }),
      ]
    case 'cpu': {
      const out = []
      if (part.populated) {
        out.push(act('cpu-remove', 'Pull CPU', ['motherboardOps', sid, 'remove_cpu', { socket_id: part.slot }], { danger: true, reason: needCover }))
        out.push(act(part.heatsink ? 'hs-remove' : 'hs-install', part.heatsink ? 'Remove heatsink' : 'Install heatsink',
          ['motherboardOps', sid, part.heatsink ? 'remove_heatsink' : 'install_heatsink', { socket_id: part.slot }], { reason: needCover }))
        out.push(act('paste', 'Reapply thermal paste', ['applyThermalPaste', sid, part.slot]))
      } else {
        out.push(act('cpu-install', 'Seat CPU', ['motherboardOps', sid, 'install_cpu', { socket_id: part.slot }], { reason: needCover }))
      }
      return out
    }
    case 'gpu': case 'nic': case 'raid': case 'hba': case 'pcie': {
      if (!part.populated) {
        return [
          act('pcie-install-gpu', 'Seat GPU (NVIDIA A40)', ['motherboardOps', sid, 'install_pcie', { slot_id: part.slot, device: 'NVIDIA A40' }], { reason: needCover }),
          act('pcie-install-nic', 'Seat NIC (ConnectX-7 100GbE)', ['motherboardOps', sid, 'install_pcie', { slot_id: part.slot, device: 'ConnectX-7 100GbE' }], { reason: needCover }),
        ]
      }
      const out = [act('pcie-pull', 'Pull card', ['motherboardOps', sid, 'remove_pcie', { slot_id: part.slot }], { danger: true, reason: needCover })]
      const comp = part.kind === 'pcie' ? null : part.kind
      if (comp) {
        out.push(act('pcie-replace', `Replace ${comp.toUpperCase()}`, ['replaceComponent', comp, sid],
          { danger: true, hint: 'Backend replaces the component class, not one slot.' }))
      }
      return out
    }
    case 'psu':
      return [
        act('psu-swap', 'Hot-swap PSU', ['serviceMode', sid, 'hotswap_psu', { psu_id: part.slot }], { danger: true }),
        part.corded
          ? act('cord-pull', `Unplug power cord (feed ${part.feed})`, ['setServerPowerFeeds', sid, chassis.feeds.filter((f) => f !== part.feed)],
            { reason: chassis.feeds.length <= 1 ? 'Last live cord: a graceful shutdown should come first' : null, danger: true, hint: 'Stored as power_feeds; PSU1=A, PSU2=B in this view.' })
          : act('cord-plug', `Plug power cord (feed ${part.feed})`, ['setServerPowerFeeds', sid, [...chassis.feeds, part.feed].sort()]),
      ]
    case 'fan':
      return [act('fan-replace', 'Replace fan module', ['replaceComponent', 'fan', sid], { danger: true, hint: 'Backend replaces the whole fan set (no per-fan action).' })]
    case 'drive':
      return [act('drive-replace', 'Replace drive', ['replaceComponent', 'disk', sid], { danger: true, hint: 'Backend replaces the disk component (no per-bay pull action).' })]
    case 'cable':
      return part.severity === 0
        ? [act('cable-unplug', 'Unplug cable', ['unplugCable', sid, part.slot], { danger: true })]
        : [act('cable-plug', 'Plug / reseat cable', ['plugCable', sid, part.slot])]
    default:
      return []
  }
}

export function coverAction(chassis) {
  const sid = chassis.server?.id
  return { id: 'cover', label: chassis.coverOpen ? 'Close chassis cover' : 'Open chassis cover', call: ['toggleChassisCover', sid], enabled: true }
}

/** Run an action descriptor against the datacenterApi object. */
export function runChassisAction(api, sessionId, action) {
  if (!action?.call) return Promise.resolve(null)
  const [method, ...args] = action.call
  const fn = api?.[method]
  if (typeof fn !== 'function') return Promise.reject(new Error(`datacenterApi.${method} missing`))
  return fn(sessionId, ...args)
}

/** Crash-cart monitor text. Strictly from backend state: bios.post_state/post_log, bios.setup_open, bmc product/
 *  firmware/endpoint/ip/sel, state.console (serial/KVM) lines for this host, and the component fault map.
 *  When the backend has no POST output yet, that is stated rather than invented. */
export function crashCartScreen(server, consoleState = null) {
  const srv = server || {}
  const bios = srv.bios || {}
  const bmc = srv.bmc || {}
  const lines = []
  const host = srv.hostname || srv.id || 'host'
  lines.push({ t: 'hdr', s: `${bmc.product || 'BMC'} ${bmc.firmware ? `fw ${bmc.firmware}` : ''} - ${host}`.trim() })
  if (bmc.network?.ipv4) lines.push({ t: 'dim', s: `BMC ${bmc.network.ipv4}  ${bmc.endpoint || ''}`.trim() })
  lines.push({ t: 'dim', s: `${srv.vendor || ''} ${srv.model || ''}  tag ${srv.service_tag || '-'}  BIOS ${bios.version || '-'}`.trim() })
  if (srv.power_state !== 'on') {
    lines.push({ t: 'warn', s: 'No video signal: host is powered off.' })
    lines.push({ t: 'dim', s: `Power state: ${srv.power_state || 'unknown'}  BMC power: ${bmc.power || 'unknown'}` })
  } else if (bios.setup_open) {
    lines.push({ t: 'hdr', s: `${bios.vendor || ''} BIOS Setup Utility  (${bios.mode || 'UEFI'})`.trim() })
    Object.entries(bios.settings || {}).slice(0, 8).forEach(([k, v]) => lines.push({ t: 'dim', s: `  ${k}: ${v}` }))
    lines.push({ t: 'dim', s: `  Boot order: ${(bios.boot_order || []).join(' > ')}` })
  } else {
    lines.push({ t: 'dim', s: `POST state: ${bios.post_state || 'idle'}` })
    const log = bios.post_log || []
    if (log.length) log.forEach((l) => lines.push({ t: /ERROR/.test(l) ? 'err' : /WARN/.test(l) ? 'warn' : 'ok', s: l }))
    else lines.push({ t: 'dim', s: 'No POST output recorded yet. Use "Run POST" to power-on-self-test through the BMC.' })
  }
  const faults = Object.entries(srv.components || {}).filter(([, v]) => v !== 'healthy')
  if (faults.length) lines.push({ t: 'warn', s: `Component faults: ${faults.map(([k, v]) => `${k}=${v}`).join(', ')}` })
  const sel = (bmc.sel || []).slice(-4)
  sel.forEach((e) => lines.push({ t: e.severity === 'critical' || e.severity === 'error' ? 'err' : 'dim', s: `SEL ${e.time || ''} ${e.severity || ''}: ${e.message || ''}`.trim() }))
  if (consoleState?.open && consoleState.asset_id === srv.id) {
    lines.push({ t: 'hdr', s: '--- attached console session ---' })
    ;(consoleState.lines || []).forEach((l) => lines.push({ t: 'ok', s: l }))
  }
  return lines
}
