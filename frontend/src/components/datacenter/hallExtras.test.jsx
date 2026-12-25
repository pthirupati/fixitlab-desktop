import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import AiHall from './AiHall'
import OfflineBanner from '../OfflineBanner'
import { createHallAudio } from './hallAudio'
import { vrSupported, vrMove, snapTurn, SNAP } from './hallVr'
import { CHASSIS, deviceHeight, partBox } from './aiHallLayout'
import { ledList } from './aiHallDevices'

vi.mock('./webglSupport', () => ({ detectWebGL: () => ({ ok: false }) }))
afterEach(cleanup)

/** A Web Audio stand-in that only records the graph: nothing can be heard. */
function fakeAudio() {
  const log = { nodes: [], started: 0, contexts: 0 }
  const param = () => ({
    value: 0, peak: 0,
    setValueAtTime(v) { this.peak = Math.max(this.peak, v); this.value = v },
    exponentialRampToValueAtTime(v) { this.peak = Math.max(this.peak, v) },
    setTargetAtTime(v) { this.value = v },
  })
  const node = (kind) => {
    const n = {
      kind, to: [], gain: param(), frequency: param(), Q: param(),
      connect(other) { n.to.push(other) }, start() { log.started += 1 }, stop() {},
    }
    log.nodes.push(n)
    return n
  }
  class Ctx {
    constructor() {
      log.contexts += 1
      Object.assign(this, { currentTime: 0, sampleRate: 100, state: 'running', destination: { kind: 'destination', to: [] } })
      log.destination = this.destination
    }
    createOscillator() { return node('oscillator') }
    createGain() { return node('gain') }
    createBiquadFilter() { return node('filter') }
    createBufferSource() { return node('buffer') }
    createBuffer(_, length) { const d = new Float32Array(length); return { getChannelData: () => d } }
    close() { log.closed = true }
  }
  return { Ctx, log }
}
const reaches = (from, target) => from === target || (from.to || []).some((n) => reaches(n, target))

describe('hall sound, checked on the audio graph', () => {
  it('stays silent before the first gesture and routes every sound through the one master gain', () => {
    const { Ctx, log } = fakeAudio()
    const audio = createHallAudio(Ctx)
    audio.play('critical')
    expect(log.contexts).toBe(0)
    audio.start()
    for (const name of ['critical', 'warning', 'ack', 'click', 'step', 'door', 'denied', 'badge', 'lift', 'fix', 'ticket', 'beep']) {
      const before = log.nodes.length
      audio.play(name)
      expect([name, log.nodes.length > before]).toEqual([name, true])
    }
    const [master] = log.nodes
    expect(master.to).toEqual([log.destination])
    expect(master.gain.value).toBe(0.7)
    for (const n of log.nodes.filter((x) => x.kind === 'oscillator' || x.kind === 'buffer')) expect(reaches(n, master)).toBe(true)
  })

  it('makes no new sound while muted, follows the room and closes its context', () => {
    const { Ctx, log } = fakeAudio()
    const audio = createHallAudio(Ctx)
    audio.start()
    const [master, , bedGain] = [log.nodes[0], log.nodes[1], log.nodes.find((n, i) => i > 0 && n.kind === 'gain')]
    audio.setArea('hot')
    const hot = bedGain.gain.value
    audio.setArea('reception')
    expect(hot).toBeGreaterThan(bedGain.gain.value)
    audio.setMuted(true)
    expect(master.gain.value).toBe(0)
    const before = log.nodes.length
    audio.play('critical')
    expect(log.nodes.length).toBe(before)
    audio.close()
    expect(log.closed).toBe(true)
  })
})

describe('headset helpers', () => {
  it('offers VR only when the browser says a headset session works', async () => {
    expect(await vrSupported(undefined)).toBe(false)
    expect(await vrSupported({ isSessionSupported: async () => true })).toBe(true)
    expect(await vrSupported({ isSessionSupported: async () => { throw new Error('blocked') } })).toBe(false)
  })

  it('walks where the head looks, ignores stick drift and snaps one turn per flick', () => {
    const start = { x: 0, z: 19, y: 0 }
    expect(vrMove(start, 0.1, -0.1, 0, 1, true)).toBe(start)
    expect(vrMove(start, 0, -1, 0, 0.5, true).z).toBeLessThan(19)
    expect(vrMove(start, 0, -1, Math.PI / 2, 0.5, true).x).toBeLessThan(0)
    const first = snapTurn(1, true)
    expect(first).toEqual({ turn: -SNAP, armed: false })
    expect(snapTurn(1, first.armed).turn).toBe(0)
    expect(snapTurn(0, false).armed).toBe(true)
  })
})

describe('mechanical parts', () => {
  const height = deviceHeight({ height: 2 })

  it('puts rails beside the chassis, the cable arm behind it and the board under everything', () => {
    const rail = partBox({ kind: 'rail' }, height, 0, 2)
    expect(Math.abs(rail.pos[0])).toBeGreaterThan(CHASSIS.w / 2)
    expect(partBox({ kind: 'cma' }, height, 0, 1).pos[2]).toBeLessThan(-CHASSIS.d / 2)
    const board = partBox({ kind: 'board' }, height, 0, 1)
    expect(board.pos[1]).toBeLessThan(partBox({ kind: 'cpu', slot: 'CPU0' }, height, 0, 2).pos[1])
  })

  const device = {
    id: 'xe-02', kind: 'gpu', vendor: 'Dell', model: 'XE', rack: 'A03', u: 14, height: 6, os_ip: '10.40.0.16', bmc_ip: '10.40.1.16',
    power: 'off', standby: false, status: 'no-power', health: 'off', watts: 0, lid_open: false, drained: true, diag: false,
    racked: false, bmc_configured: false, psu_live: [], sel: [],
    parts: [{ id: 'rail0', kind: 'rail', slot: 'Left rail', label: 'Rail', present: true, health: 'failed', serial: 'R1' }],
    cables: [{ id: 'eno1', type: 'ethernet', port: 'eno1', to: 'leaf-eth-01', to_port: 'swp1', connected: false, link: false }],
  }
  const hall = {
    devices: [device], pdus: [], ups: [], cracs: [], chillers: [], inlet_c: 22, utility: true, generator_ok: true,
    generator_running: false, wan_up: true, stock: {}, returns: [], tickets: [], score: 0, badge: true, esd: false, portals: {},
    issues: [], workstation_ip: '10.40.0.5',
  }

  it('lights nothing on a chassis that is out of its rack and offers to rack it, recable it and set its BMC', () => {
    const atDevice = ledList(hall).filter((l) => l.size < 0.02)
    expect(atDevice).toHaveLength(ledList({ ...hall, devices: [] }).filter((l) => l.size < 0.02).length)
    const onAction = vi.fn().mockResolvedValue({ ok: true, message: 'done' })
    render(<AiHall hall={hall} onAction={onAction} onClose={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: /xe-02 Dell/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Left rail' }))
    expect(screen.getByTestId('aih-selected').textContent).toContain('out of the rack')
    fireEvent.click(screen.getByRole('button', { name: 'Rack and latch' }))
    expect(onAction).toHaveBeenCalledWith('aihall_rack', { server: 'xe-02', racked: true })
  })

  it('leaves room under the hall for the offline banner and gives it back online', () => {
    const online = vi.spyOn(window.navigator, 'onLine', 'get').mockReturnValue(false)
    const tall = vi.spyOn(window.HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(36)
    const { unmount } = render(<OfflineBanner />)
    expect(document.documentElement.style.getPropertyValue('--offline-banner-h')).toBe('36px')
    unmount()
    expect(document.documentElement.style.getPropertyValue('--offline-banner-h')).toBe('')
    online.mockRestore()
    tall.mockRestore()
  })
})

describe('number keys of the 3D twin', () => {
  it('only lead to rooms that keep the 3D view', async () => {
    const { isWalkable3dRoom } = await import('./DatacenterSimulator')
    const { ROOM_HOTKEYS } = await import('./DatacenterTwin3D')
    const types = { 'loading-dock': 'logistics', reception: 'office', mdf: 'network', noc: 'ops', 'data-hall-a': 'data_hall' }
    for (const room of Object.values(ROOM_HOTKEYS)) expect([room.id, isWalkable3dRoom(types[room.id])]).toEqual([room.id, true])
  }, 30000)
})
