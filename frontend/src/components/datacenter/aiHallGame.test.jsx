import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react'
import { BuildPanel, nextStep } from './aiHallBuild'
import { SceneBoundary } from './AiHall'
import { FRONTS, ledList } from './aiHallDevices'
import { CHASSIS, FLOOR_H, partBox, walkStep, areaAt, deviceHeight, DOORS } from './aiHallLayout'
import { serverSound } from './hallAudio'
import { vrMenuItems } from './hallVr'

vi.mock('./webglSupport', () => ({ detectWebGL: () => ({ ok: false }) }))
afterEach(cleanup)

const colo = {
  coins: 6000, per_hour: 0, reputation: 0, bays: ['A04', 'A05'], racks: {}, items: [], orders: [],
  cables: { power: 0, patch: 0, fibre: 0 }, fankits: 0, heat_w: 0, cooling_w: 8000, events: [], goals: [],
  catalog: [{ id: 'rack', name: 'Bayline 24U rack', price: 700, watts: 0 }],
  contracts: [{ id: 'bakery', name: 'Corner Bakery', needs: { web: 1 }, pay: 100, reputation: 0, signed: false }],
}

describe('build and grow', () => {
  it('leads a new player one step at a time', () => {
    expect(nextStep(colo)).toMatch(/Order a rack/)
    expect(nextStep({ ...colo, orders: [{ arrived: true }] })).toMatch(/loading dock/)
    expect(nextStep({ ...colo, items: [{ item: 'rack', kind: 'rack' }] })).toMatch(/empty bay/)
  })

  it('orders from the supplier and will not sell what you cannot afford', () => {
    const act = vi.fn()
    const { rerender } = render(<BuildPanel hall={{ colo }} act={act} busy={false} setCarrying={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Order Bayline 24U rack' }))
    expect(act).toHaveBeenCalledWith('aihall_build_buy', { item: 'rack' })
    rerender(<BuildPanel hall={{ colo: { ...colo, coins: 10 } }} act={act} busy={false} setCarrying={() => {}} />)
    expect(screen.getByRole('button', { name: 'Order Bayline 24U rack' }).disabled).toBe(true)
  })

  it('picks up burnt-in hardware and can rack it without walking', () => {
    const act = vi.fn()
    const carry = vi.fn()
    const item = { id: 3, item: 'web', kind: 'server', name: 'Wren 1U web node', state: 'ready', units: 1, watts: 350, feeds: [] }
    render(<BuildPanel hall={{ colo: { ...colo, racks: { A04: {} }, items: [item] } }} act={act} setCarrying={carry} />)
    fireEvent.click(screen.getByRole('button', { name: 'Pick up' }))
    expect(carry).toHaveBeenCalledWith(3)
    fireEvent.click(screen.getByRole('button', { name: 'Rack in A04' }))
    expect(act).toHaveBeenCalledWith('aihall_build_mount', { id: 3, bay: 'A04' })
  })

  it('lights the racks the player built, and nothing in an unrented bay', () => {
    const hall = { devices: [], pdus: [], cracs: [] }
    const empty = ledList({ ...hall, colo: { ...colo, items: [] } }).length
    const item = { id: 3, bay: 'A04', u: 1, units: 1, on: true, online: true }
    const built = ledList({ ...hall, colo: { ...colo, racks: { A04: {} }, items: [item] } })
    expect(built.length).toBeGreaterThan(empty + 1)
    expect(empty).toBeLessThan(ledList(hall).length)
  })
})

describe('hardware and rooms', () => {
  it('fits the new parts inside every chassis height that carries them', () => {
    for (const height of [deviceHeight({ height: 2 }), deviceHeight({ height: 8 })]) {
      for (const [kind, n] of [['heatsink', 2], ['gpubase', 1], ['nvswitch', 4], ['pcisw', 1], ['bmcmod', 1], ['dpu', 1]]) {
        for (let i = 0; i < n; i += 1) {
          const box = partBox({ kind, slot: 'X0' }, height, i, n)
          expect(Math.abs(box.pos[0]) + box.size[0] / 2).toBeLessThanOrEqual(CHASSIS.w / 2)
          expect(Math.abs(box.pos[2]) + box.size[2] / 2).toBeLessThanOrEqual(CHASSIS.d / 2)
          expect(box.size[1]).toBeLessThanOrEqual(height)
        }
      }
    }
  })

  it('gives each make its own front', () => {
    const fronts = ['Dell', 'HPE', 'NVIDIA', 'AMD'].map((v) => JSON.stringify(FRONTS[v](0.45, 0.09)))
    expect(new Set(fronts).size).toBe(4)
  })

  it('has a meet-me room that only a badged visitor enters, through its door', () => {
    const door = DOORS.find((d) => d.id === 'mmr')
    const start = { x: door.x + 1, z: door.z, y: FLOOR_H }
    const inside = walkStep(start, -2, 0, true)
    expect(areaAt(inside.x, inside.z, inside.y)).toBe('mmr')
    expect(walkStep(start, -2, 0, false).x).toBeGreaterThan(door.x)
    expect(walkStep({ ...start, z: -7 }, -2, 0, true).x).toBeGreaterThan(door.x)
  })

  it('gets louder with load and places a failed fan to one side', () => {
    const fan = { kind: 'fan', present: true, health: 'failed' }
    const devices = [{ power: 'on', watts: 9000, parts: [fan] }]
    const right = serverSound({ devices }, { x: 0, z: 0, yaw: 0 }, () => [3, 1, 0])
    expect(right.pan).toBeGreaterThan(0.9)
    expect(right.whine).toBeGreaterThan(0)
    expect(serverSound({ devices }, { x: 0, z: 0, yaw: Math.PI }, () => [3, 1, 0]).pan).toBeLessThan(-0.9)
    expect(serverSound({ devices: [] }, { x: 0, z: 0, yaw: 0 }).load).toBe(0)
  })

  it('offers headset actions for whatever is selected', () => {
    const device = { id: 'n1', power: 'on', parts: [{ id: 'fan0', slot: 'FAN0', present: true }], cables: [] }
    const hall = { devices: [device], esd: false }
    expect(vrMenuItems(hall, null)).toEqual([])
    const items = vrMenuItems(hall, { device: 'n1', part: 'fan0' })
    expect(items[0]).toEqual({ label: 'Remove FAN0', action: 'aihall_part', payload: { server: 'n1', part: 'fan0', op: 'remove' } })
    expect(items.map((i) => i.label)).toContain('Power off')
  })
})

describe('3D view failure', () => {
  it('can be retried', async () => {
    const quiet = vi.spyOn(console, 'error').mockImplementation(() => {})
    let broken = true
    const View = () => { if (broken) throw new Error('boom'); return <p>scene</p> }
    render(<SceneBoundary><View /></SceneBoundary>)
    broken = false
    fireEvent.click(screen.getByRole('button', { name: 'Try the 3D view again' }))
    await waitFor(() => expect(screen.getByText('scene')).toBeTruthy())
    quiet.mockRestore()
  })
})
