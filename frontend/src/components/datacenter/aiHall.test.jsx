import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react'
import AiHall from './AiHall'
import {
  COLLIDERS, RACKS, ROOMS, blocked, walkStep, cablePath, partBox, serverHeight,
} from './aiHallLayout'

vi.mock('./webglSupport', () => ({ detectWebGL: () => ({ ok: false }) }))

const server = {
  id: 'dgx-01', vendor: 'NVIDIA', model: 'DGX H100-class', rack: 'A01', u: 30, os_ip: '10.40.0.11', bmc_ip: '10.40.1.11',
  power: 'on', status: 'up', watts: 7000, gpu_temp: 60, throttling: false, lid_open: false,
  parts: [{ id: 'gpu3', kind: 'gpu', slot: 'GPU3', label: 'H100', present: true, health: 'failed', serial: 'X1' }],
  cables: [{ id: 'ib1', type: 'infiniband', port: 'ib1', to: 'IB leaf switch', connected: false }],
  links: {}, sel: [],
}
const hall = {
  servers: [server], pdus: [], ups: [], cracs: [{ id: 'CRAC-1', running: true }], inlet_c: 22,
  issues: [{ server: 'dgx-01', text: 'GPU3 has failed' }], workstation_ip: '10.40.0.5', bmc_user: 'admin', bmc_password: 'pw',
}

describe('AI hall layout', () => {
  it('lets the player stand at every room pose', () => {
    for (const [id, r] of Object.entries(ROOMS)) expect([id, blocked(r.pose.x, r.pose.z)]).toEqual([id, false])
  })

  it('cannot be walked through walls or racks, and doorways are open', () => {
    expect(walkStep({ x: 4, z: -4 }, 0, -10).z).toBeGreaterThan(-6)
    expect(walkStep({ x: 0, z: -4 }, 0, -4).z).toBeCloseTo(-8)
    expect(walkStep({ x: -1.3, z: 0 }, 0, -3).z).toBeGreaterThan(-1.5)
    expect(walkStep({ x: 4, z: 2 }, 6, 0).x).toBeLessThan(6)
    expect(walkStep({ x: 4, z: 0 }, 4, 0).x).toBeCloseTo(8)
    expect(COLLIDERS.length).toBeGreaterThan(RACKS.length)
  })

  it('hangs an unplugged cable down to the floor and keeps parts inside the chassis', () => {
    const path = cablePath(server, server.cables[0])
    expect(path.at(-1)[1]).toBeLessThan(0.1)
    const h = serverHeight(server)
    for (const kind of ['gpu', 'cpu', 'psu', 'fan', 'drive']) {
      const box = partBox({ id: `${kind}3`, kind, slot: 'x' }, h)
      expect(Math.abs(box.pos[0]) + box.size[0] / 2).toBeLessThan(0.25)
      expect(box.pos[1] + box.size[1] / 2).toBeLessThan(h / 2 + 0.001)
    }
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
})
