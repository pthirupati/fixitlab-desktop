import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, waitFor, renderHook, act } from '@testing-library/react'
import AiHall from './AiHall'
import { promptFor } from './aiHallWorkstation'
import { ledList } from './aiHallDevices'
import { useGlRecovery, GL_RESTORE_WAIT_MS, GL_STABLE_MS } from './glRecovery'
import {
  BADGE_DESK, CHASSIS, DOORS, FLOOR_H, RACKS, ROOMS, STAIRS, areaAt, blocked, cablePath, deviceCenter, deviceHeight,
  partBox, walkStep,
} from './aiHallLayout'

vi.mock('./webglSupport', () => ({ detectWebGL: () => ({ ok: false }) }))
// The editor has its own tests; here it only has to be handed the file and save it to the host.
vi.mock('../editor/LazyTerminalEditor', () => ({
  default: ({ session, write, onClose }) => (
    <div>
      <span>{`${session.tool || 'vim'} ${session.path}`}</span>
      <button type="button" onClick={() => write('hello\n')}>write file</button>
      <button type="button" onClick={onClose}>quit editor</button>
    </div>
  ),
}))

const gpu3 = { id: 'gpu3', kind: 'gpu', slot: 'GPU3', label: 'H100', present: true, health: 'failed', serial: 'X1' }
const device = {
  id: 'dgx-01', kind: 'gpu', vendor: 'NVIDIA', model: 'DGX H100-class', rack: 'A01', u: 30, height: 8, os_ip: '10.40.0.11',
  bmc_ip: '10.40.1.11', power: 'on', standby: true, status: 'up', health: 'critical', watts: 7000, gpu_temp: 60,
  throttling: false, lid_open: false, drained: false, diag: true, parts: [gpu3], psu_live: [], sel: [],
  cables: [{ id: 'ib1', type: 'infiniband', port: 'ib1', to: 'leaf-ib-01', to_port: 'swp1', connected: false, link: false }],
}
const hall = {
  devices: [device], pdus: [], ups: [], cracs: [{ id: 'CRAC-1', running: true }], chillers: [], inlet_c: 22, utility: true,
  generator_ok: true, generator_running: false, wan_up: true, stock: {}, returns: [], tickets: [], score: 0, badge: true,
  esd: false, portals: { NVIDIA: 'NVIDIA Enterprise Support', Dell: 'Dell ProSupport' },
  issues: [{ device: 'dgx-01', text: 'GPU3 has failed', severity: 'critical', part: 'gpu3' }],
  workstation_ip: '10.40.0.5', bmc_user: 'admin', bmc_password: 'pw',
}

const route = (from, moves, badge = true) => moves.reduce((p, [dx, dz]) => walkStep(p, dx, dz, badge), from)

describe('AI datacenter layout', () => {
  it('lets the walker stand at every room pose', () => {
    for (const [id, r] of Object.entries(ROOMS)) expect([id, blocked(r.level, r.x, r.z, true)]).toEqual([id, false])
  })

  it('keeps visitors without a badge outside the secured rooms', () => {
    const lobby = route({ x: 0, z: 19.5, y: 0 }, [[0, -9]], false)
    expect(areaAt(lobby.x, lobby.z, lobby.y)).toBe('reception')
    expect(walkStep(lobby, 0, -10, false).z).toBeGreaterThan(4)
    expect(walkStep(lobby, 0, -8, true).z).toBeLessThan(4)
    expect(DOORS.find((d) => d.id === 'entrance').badge).toBe(false)
    expect(blocked(BADGE_DESK.level, BADGE_DESK.x, BADGE_DESK.z, true)).toBe(true)
  })

  it('walks from the car park through reception, up the stairs and into the data hall', () => {
    const top = route({ x: 0, z: 19.5, y: 0 }, [[0, -9], [0, -8], [9.5, 0], [0, -2.5], [0, -10]])
    expect(top.y).toBeCloseTo(FLOOR_H)
    expect(top.z).toBeLessThan(STAIRS.zTop)
    const inHall = route(top, [[0, 0.3], [-4, 0]])
    expect(areaAt(inHall.x, inHall.z, inHall.y)).toBe('network')
    expect(inHall.x).toBeLessThan(8)
  })

  it('cannot walk through walls, racks, stair rails or the back of the stairs', () => {
    expect(walkStep({ x: 3, z: -1, y: FLOOR_H }, 0, -20, true).z).toBeGreaterThan(-12)
    expect(walkStep({ x: 0, z: 0, y: FLOOR_H }, 0, -3, true).z).toBeGreaterThan(-1.5)
    expect(walkStep({ x: 9.5, z: -10, y: 0 }, 0, 6, true).z).toBeLessThan(STAIRS.zTop)
    expect(walkStep({ x: 12, z: -5, y: 0 }, -4, 0, true).x).toBeGreaterThan(STAIRS.x2)
    expect(walkStep({ x: 9.5, z: 0, y: FLOOR_H }, 0, -3, true).z).toBeGreaterThan(STAIRS.zBottom)
  })

  it('keeps parts inside the chassis and hangs unplugged cables to the floor', () => {
    for (const height of [deviceHeight({ height: 1 }), deviceHeight({ height: 2 }), deviceHeight({ height: 8 })]) {
      for (const [kind, n] of [['gpu', 8], ['cpu', 2], ['psu', 6], ['fan', 10], ['drive', 24], ['sfp', 24], ['controller', 2], ['tapedrive', 2], ['nic', 5]]) {
        for (let i = 0; i < n; i += 1) {
          const box = partBox({ kind, slot: 'A1' }, height, i, n)
          expect(Math.abs(box.pos[0]) + box.size[0] / 2).toBeLessThanOrEqual(CHASSIS.w / 2)
          expect(Math.abs(box.pos[2]) + box.size[2] / 2).toBeLessThanOrEqual(CHASSIS.d / 2)
          expect(box.size[1]).toBeLessThanOrEqual(height)
        }
      }
    }
    expect(cablePath(device, device.cables[0]).at(-1)[1]).toBeLessThan(FLOOR_H + 0.1)
    expect(deviceCenter(device, true)[2]).toBeGreaterThan(RACKS.find((r) => r.id === 'A01').z)
  })

  it('shows a failed device with a fast red light and an unplugged port dark', () => {
    const leds = ledList(hall)
    expect(leds.some((l) => l.color === '#ef4444' && l.blink === 'fast')).toBe(true)
    expect(leds.some((l) => l.color === '#1f2937' && l.blink === 'slow')).toBe(true)
  })

  it('prompts like the device you are on', () => {
    const devices = [{ id: 'leaf', kind: 'switch' }, { id: 'n1', kind: 'gpu' }, { id: 'nas', kind: 'storage' }]
    expect(promptFor('workstation', devices)).toBe('tech@workstation:~$')
    expect(promptFor('leaf(config-if swp3)', devices)).toBe('leaf(config-if swp3)#')
    expect(promptFor('n1', devices)).toBe('root@n1:~#')
    expect(promptFor('nas', devices)).toBe('admin@nas>')
  })
})

describe('WebGL recovery', () => {
  it('earns its retries back after a stable period, so rare resets never end the view', () => {
    vi.useFakeTimers()
    const { result, unmount } = renderHook(() => useGlRecovery())
    for (let i = 0; i < 6; i += 1) {
      act(() => result.current.onContextLost())
      expect(result.current.glLost).toBe('restoring')
      act(() => { vi.advanceTimersByTime(GL_RESTORE_WAIT_MS + GL_STABLE_MS) })
    }
    expect(result.current.glGeneration).toBe(6)
    unmount()
    vi.useRealTimers()
  })
})

describe('AiHall panel', () => {
  beforeEach(() => window.localStorage?.clear?.())
  afterEach(cleanup)

  it('removes a selected part through the engine and shows its refusal', async () => {
    const onAction = vi.fn().mockResolvedValue({ ok: false, error: 'power dgx-01 off first' })
    render(<AiHall hall={hall} onAction={onAction} onClose={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: /dgx-01 NVIDIA/ }))
    fireEvent.click(screen.getByRole('button', { name: 'GPU3' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remove GPU3' }))
    expect(onAction).toHaveBeenCalledWith('aihall_part', { server: 'dgx-01', part: 'gpu3', op: 'remove' })
    await waitFor(() => expect(screen.getByText('power dgx-01 off first')).toBeTruthy())
  })

  it('opens a case only with a vendor the learner chose', () => {
    const onAction = vi.fn().mockResolvedValue({ ok: true, message: 'Case opened' })
    render(<AiHall hall={hall} onAction={onAction} onClose={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'dgx-01' }))
    expect(screen.getByRole('button', { name: 'Open case' }).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Vendor'), { target: { value: 'NVIDIA' } })
    fireEvent.click(screen.getByRole('button', { name: 'Open case' }))
    expect(onAction).toHaveBeenCalledWith('aihall_ticket', { op: 'open', device: 'dgx-01', part: 'gpu3', vendor: 'NVIDIA' })
  })

  it('refuses quick travel into secured rooms until the badge is issued', () => {
    const onAction = vi.fn().mockResolvedValue({ ok: true })
    render(<AiHall hall={{ ...hall, badge: false }} onAction={onAction} onClose={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Data hall' }))
    expect(screen.getByText(/Access denied/)).toBeTruthy()
    expect(screen.getByTestId('aih-hud').textContent).toContain('Outside')
    fireEvent.click(screen.getByRole('button', { name: 'Sign in and collect badge' }))
    expect(onAction).toHaveBeenCalledWith('aihall_badge', {})
  })

  it('runs terminal commands on the host the session is logged in to', async () => {
    const onAction = vi.fn()
      .mockResolvedValueOnce({ ok: true, output: 'Welcome', host: 'dgx-01' })
      .mockResolvedValueOnce({ ok: true, output: 'dgx-01', host: 'dgx-01' })
    render(<AiHall hall={hall} onAction={onAction} onClose={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Open workstation' }))
    const input = screen.getByLabelText('Terminal command')
    fireEvent.change(input, { target: { value: 'ssh 10.40.0.11' } })
    fireEvent.submit(input.closest('form'))
    await screen.findByText('root@dgx-01:~#')
    fireEvent.change(input, { target: { value: 'hostname' } })
    fireEvent.submit(input.closest('form'))
    await waitFor(() => expect(onAction).toHaveBeenLastCalledWith('aihall_exec', { line: 'hostname', host: 'dgx-01' }))
  })

  it('shows the user and directory of a Linux session in the prompt', () => {
    expect(promptFor('dgx-01(alice:/home/alice)', [device])).toBe('alice@dgx-01:~$')
    expect(promptFor('dgx-01(root:/etc)', [device])).toBe('root@dgx-01:/etc#')
    expect(promptFor('dgx-01', [device])).toBe('root@dgx-01:~#')
  })

  it('opens the editor the shell asks for and saves the file to the host', async () => {
    const editor = { host: 'dgx-01', path: '/etc/motd', content: '', readonly: false }
    const onAction = vi.fn()
      .mockResolvedValueOnce({ ok: true, output: 'vi: opened /etc/motd', host: 'dgx-01', editor })
      .mockResolvedValueOnce({ ok: true, message: 'saved' })
    render(<AiHall hall={hall} onAction={onAction} onClose={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Open workstation' }))
    const input = screen.getByLabelText('Terminal command')
    fireEvent.change(input, { target: { value: 'vi /etc/motd' } })
    fireEvent.submit(input.closest('form'))
    await screen.findByText('vim /etc/motd')
    fireEvent.click(screen.getByRole('button', { name: 'write file' }))
    await waitFor(() => expect(onAction).toHaveBeenLastCalledWith('aihall_write', { host: 'dgx-01', path: '/etc/motd', content: 'hello\n' }))
    fireEvent.click(screen.getByRole('button', { name: 'quit editor' }))
    expect(screen.getByLabelText('Terminal command')).toBeTruthy()
  })
})
