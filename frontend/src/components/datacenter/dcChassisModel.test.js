import { describe, it, expect, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import {
  buildChassis, crashCartScreen, ledFor, partActions, pcieKind, runChassisAction, severityOf, coverAction,
} from './dcChassisModel'
import { datacenterApi } from '../../api/datacenter'

// Shapes copied from backend datacenter_engine._hardware_inventory / datacenter_digital_twin.build_*.
const server = (over = {}) => ({
  id: 'srv-1', hostname: 'web-01', vendor: 'Dell', model: 'R750', service_tag: 'ABC123', power_state: 'on',
  components: { nic: 'healthy', disk: 'healthy', dimm: 'healthy', fan: 'healthy', power: 'healthy', gpu: 'healthy', cpu: 'healthy' },
  power_feeds: ['A', 'B'],
  motherboard: {
    cover_open: false,
    cpu_sockets: [{ id: 'CPU1', populated: true, status: 'healthy', die: 'Xeon', temp_c: 48, heatsink: 'x', paste_applied: true }],
    dimm_slots: [
      { id: 'A1', populated: true, status: 'healthy', module: '32GB', ecc_corrections_24h: 0, clips_locked: true },
      { id: 'A2', populated: true, status: 'healthy', module: '32GB', ecc_corrections_24h: 0, clips_locked: true },
    ],
    pcie_slots: [
      { id: 'PCIE1', gen: 5, lanes: 16, device: 'NVIDIA A40', status: 'healthy', bw_gbs: 12 },
      { id: 'PCIE3', gen: 4, lanes: 8, device: 'ConnectX-6 25GbE', status: 'healthy', bw_gbs: 5 },
      { id: 'PCIE5', gen: 4, lanes: 4, device: null, status: 'empty', bw_gbs: 0 },
    ],
  },
  hardware: {
    storage: [{ bay: 0, model: 'PM9A3', size_gb: 1920, bus: 'NVMe', status: 'healthy' }, { bay: 1, model: 'PM9A3', size_gb: 1920, bus: 'NVMe', status: 'healthy' }],
    psus: [{ id: 'PSU1', watts: 1400, redundant: true, status: 'healthy' }, { id: 'PSU2', watts: 1400, redundant: true, status: 'healthy' }],
    fans: [{ id: 'FAN1', rpm: 7250, status: 'healthy' }, { id: 'FAN2', rpm: 7300, status: 'healthy' }],
    cables: [{ id: 'NIC0-front', type: 'DAC', port: 'eth0', status: 'seated' }, { id: 'NIC1-rear', type: 'fiber', port: 'eth1', status: 'seated' }],
  },
  raid: { physical_disks: [{ id: 'PD0', bay: 0, status: 'online', smart: 'OK' }, { id: 'PD1', bay: 1, status: 'online', smart: 'OK' }] },
  ...over,
})
const part = (c, id) => c.parts.find((p) => p.id === id)

describe('severity and LED mapping', () => {
  it('maps statuses to severity and LED colour/mode', () => {
    expect(severityOf('healthy')).toBe(0)
    expect(severityOf('unseated')).toBe(1)
    expect(severityOf('failed')).toBe(2)
    expect(ledFor(2)).toEqual({ color: 'amber', mode: 'blink' })
    expect(ledFor(1)).toEqual({ color: 'amber', mode: 'solid' })
    expect(ledFor(0, { powered: false })).toEqual({ color: 'off', mode: 'solid' })
    expect(ledFor(0, { activity: true })).toEqual({ color: 'green', mode: 'blink' })
    expect(ledFor(0, { present: false }).color).toBe('off')
  })
  it('classifies PCIe devices', () => {
    expect(pcieKind('NVIDIA H100 80GB')).toBe('gpu')
    expect(pcieKind('Dell PERC H755')).toBe('raid')
    expect(pcieKind('ConnectX-6 25GbE')).toBe('nic')
    expect(pcieKind('Emulex LPe32002')).toBe('hba')
    expect(pcieKind(null)).toBe('pcie')
  })
})

describe('buildChassis', () => {
  it('derives every part kind from backend state with healthy LEDs', () => {
    const c = buildChassis(server())
    const kinds = new Set(c.parts.map((p) => p.kind))
    ;['cpu', 'dimm', 'gpu', 'nic', 'drive', 'fan', 'psu', 'cable'].forEach((k) => expect(kinds.has(k)).toBe(true))
    expect(part(c, 'PCIE1').kind).toBe('gpu')
    expect(part(c, 'PCIE5').led.color).toBe('off')
    expect(part(c, 'FAN1').led).toEqual({ color: 'green', mode: 'solid' })
    expect(part(c, 'BAY0').led).toEqual({ color: 'green', mode: 'blink' })
  })
  it('blinks amber on the specific DIMM the backend marks failed', () => {
    const s = server()
    s.components.dimm = 'failed'
    s.motherboard.dimm_slots[0].status = 'failed'
    const c = buildChassis(s)
    expect(part(c, 'A1').led).toEqual({ color: 'amber', mode: 'blink' })
    expect(part(c, 'A2').severity).toBe(0)
  })
  it('flags every unit of a kind (with a note) when only the component class is faulty', () => {
    const s = server()
    s.components.fan = 'failed'
    const c = buildChassis(s)
    expect(part(c, 'FAN1').severity).toBe(1)
    expect(part(c, 'FAN1').note).toMatch(/kind-level/)
  })
  it('reflects unseated clips, a pulled card, a loose cable and an unplugged power cord', () => {
    const s = server({ power_feeds: ['A'] })
    s.motherboard.dimm_slots[1].clips_locked = false
    s.motherboard.dimm_slots[1].status = 'unseated'
    s.hardware.cables[0].status = 'unseated'
    const c = buildChassis(s)
    expect(part(c, 'A2').status).toBe('unseated')
    expect(part(c, 'NIC0-front').led.color).toBe('amber')
    expect(part(c, 'PSU2').corded).toBe(false)
    expect(part(c, 'PSU1').corded).toBe(true)
  })
  it('darkens LEDs when the host is off', () => {
    const c = buildChassis(server({ power_state: 'off' }))
    expect(part(c, 'FAN1').led.color).toBe('off')
  })
  it('survives a bare server record', () => {
    expect(buildChassis(null).parts).toEqual([])
    expect(buildChassis({}).coverOpen).toBe(false)
  })
})

describe('part actions use real backend actions and respect the cover', () => {
  it('disables cover-dependent FRU work until the cover is open', () => {
    const closed = buildChassis(server())
    const a = partActions(part(closed, 'A1'), closed)
    expect(a.find((x) => x.id === 'dimm-reseat').enabled).toBe(false)
    const s = server(); s.motherboard.cover_open = true
    const open = buildChassis(s)
    const b = partActions(part(open, 'A1'), open)
    expect(b.find((x) => x.id === 'dimm-reseat').call).toEqual(['motherboardOps', 'srv-1', 'reseat_dimm', { slot_id: 'A1' }])
    expect(b.find((x) => x.id === 'dimm-replace').call).toEqual(['replaceDimmSlot', 'srv-1', 'A1'])
  })
  it('offers pull/seat for GPU slots and replace for components', () => {
    const s = server(); s.motherboard.cover_open = true
    const c = buildChassis(s)
    expect(partActions(part(c, 'PCIE1'), c).map((x) => x.id)).toEqual(['pcie-pull', 'pcie-replace'])
    expect(partActions(part(c, 'PCIE5'), c)[0].call[2]).toBe('install_pcie')
    expect(partActions(part(c, 'FAN1'), c)[0].call).toEqual(['replaceComponent', 'fan', 'srv-1'])
    expect(partActions(part(c, 'BAY0'), c)[0].call).toEqual(['replaceComponent', 'disk', 'srv-1'])
    expect(partActions(part(c, 'PSU1'), c)[0].call).toEqual(['serviceMode', 'srv-1', 'hotswap_psu', { psu_id: 'PSU1' }])
  })
  it('cables and power cords map to plug/unplug and power_feeds', () => {
    const c = buildChassis(server())
    expect(partActions(part(c, 'NIC0-front'), c)[0].call).toEqual(['unplugCable', 'srv-1', 'NIC0-front'])
    expect(partActions(part(c, 'PSU2'), c).find((x) => x.id === 'cord-pull').call).toEqual(['setServerPowerFeeds', 'srv-1', ['A']])
    const s = server({ power_feeds: ['A'] })
    const c2 = buildChassis(s)
    expect(partActions(part(c2, 'PSU2'), c2).find((x) => x.id === 'cord-plug').call).toEqual(['setServerPowerFeeds', 'srv-1', ['A', 'B']])
    s.hardware.cables[0].status = 'unseated'
    const c3 = buildChassis(s)
    expect(partActions(part(c3, 'NIC0-front'), c3)[0].call[0]).toBe('plugCable')
  })
  it('every referenced datacenterApi method exists and runChassisAction dispatches it', async () => {
    const s = server(); s.motherboard.cover_open = true
    const c = buildChassis(s)
    const all = [coverAction(c), ...c.parts.flatMap((p) => partActions(p, c))]
    all.forEach((a) => expect(typeof datacenterApi[a.call[0]]).toBe('function'))
    const api = { toggleChassisCover: vi.fn().mockResolvedValue({ ok: true }) }
    await runChassisAction(api, 'sess', coverAction(c))
    expect(api.toggleChassisCover).toHaveBeenCalledWith('sess', 'srv-1')
    await expect(runChassisAction({}, 's', coverAction(c))).rejects.toThrow()
  })
  it('the backend actions behind the API methods exist', () => {
    const src = readFileSync(new URL('../../api/datacenter.js', import.meta.url), 'utf8')
    ;['toggle_chassis_cover', 'motherboard_ops', 'replace_dimm_slot', 'unplug_cable', 'plug_cable', 'set_server_power_feeds', 'service_mode_action', 'bios_run_post'].forEach((n) => expect(src).toContain(`'${n}'`))
  })
})

describe('crash cart text comes from backend state', () => {
  it('says so when there is no POST output and never invents one', () => {
    const lines = crashCartScreen({ ...server(), bios: { post_state: 'idle', post_log: [], version: '2.12.0' }, bmc: { product: 'iDRAC9', firmware: '6.10', network: { ipv4: '10.90.1.2' }, endpoint: 'https://bmc' } })
    const text = lines.map((l) => l.s).join('\n')
    expect(text).toContain('iDRAC9')
    expect(text).toContain('10.90.1.2')
    expect(text).toContain('No POST output recorded')
    expect(text).not.toContain('POST: CPU OK')
  })
  it('prints the backend post_log and component faults, flags ERROR lines', () => {
    const s = server({ bios: { post_state: 'setup', post_log: ['POST: CPU OK', 'POST ERROR: BIOS image checksum mismatch'] } })
    s.components.dimm = 'failed'
    const lines = crashCartScreen(s)
    expect(lines.find((l) => l.s === 'POST: CPU OK').t).toBe('ok')
    expect(lines.find((l) => /ERROR/.test(l.s)).t).toBe('err')
    expect(lines.some((l) => /dimm=failed/.test(l.s))).toBe(true)
  })
  it('shows no-signal when powered off, BIOS setup when open, and the attached console for this host only', () => {
    expect(crashCartScreen(server({ power_state: 'off' })).some((l) => /No video signal/.test(l.s))).toBe(true)
    const setup = crashCartScreen(server({ bios: { setup_open: true, mode: 'UEFI', vendor: 'Dell', settings: { SRIOV: 'Enabled' }, boot_order: ['Hard Disk'] } }))
    expect(setup.some((l) => /BIOS Setup Utility/.test(l.s))).toBe(true)
    const withCon = crashCartScreen(server(), { open: true, asset_id: 'srv-1', lines: ['KVM line'] })
    expect(withCon.some((l) => l.s === 'KVM line')).toBe(true)
    const other = crashCartScreen(server(), { open: true, asset_id: 'srv-9', lines: ['KVM line'] })
    expect(other.some((l) => l.s === 'KVM line')).toBe(false)
  })
})
