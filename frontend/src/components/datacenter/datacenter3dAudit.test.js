/**
 * 3D hall audit (2026-10) regression tests.
 *
 * Pure helpers are tested behaviourally. The R3F wiring cannot be mounted under vitest's node environment
 * (no DOM, no WebGL), so — like datacenter3dControls.test.js — the scene-graph fixes are pinned with
 * source-level contracts. Each one names the failure it prevents; all of them were reproduced in a real
 * Chrome/WebGL session first.
 */
import { describe, expect, it } from 'vitest'
import { promises as fs } from 'fs'
import { pointerNdc, ROOM_HOTKEYS } from './DatacenterTwin3D'
import { psu1Done } from './ServerTwinPanels'

const read = (name) => fs.readFile(new URL(name, import.meta.url), 'utf8')

describe('pointerNdc (crosshair picking while pointer-locked)', () => {
  const size = { width: 1000, height: 500 }
  it('uses the screen centre when locked, whatever the frozen cursor coordinates are', () => {
    expect(pointerNdc({ offsetX: 12, offsetY: 480 }, size, true)).toEqual({ x: 0, y: 0 })
  })
  it('maps offsetX/offsetY to NDC when unlocked', () => {
    expect(pointerNdc({ offsetX: 0, offsetY: 0 }, size, false)).toEqual({ x: -1, y: 1 })
    expect(pointerNdc({ offsetX: 1000, offsetY: 500 }, size, false)).toEqual({ x: 1, y: -1 })
    const mid = pointerNdc({ offsetX: 500, offsetY: 250 }, size, false)
    expect(mid.x).toBeCloseTo(0)
    expect(mid.y).toBeCloseTo(0)
  })
})

describe('room hotkeys', () => {
  it('keeps 1-4 and adds 5 so there is an in-world way back to the data hall', () => {
    expect(ROOM_HOTKEYS.Digit1.id).toBe('loading-dock')
    expect(ROOM_HOTKEYS.Digit3.id).toBe('mdf')
    expect(ROOM_HOTKEYS.Digit4.id).toBe('noc')
    expect(ROOM_HOTKEYS.Digit5.id).toBe('data-hall-a')
  })
})

describe('psu1Done (service checklist tick)', () => {
  it('is not ticked while PSU1 is failed, ticked once healthy', () => {
    expect(psu1Done({ psus: [{ id: 'PSU1', status: 'failed' }, { id: 'PSU2', status: 'healthy' }] }, { power: 'failed' })).toBe(false)
    expect(psu1Done({ psus: [{ id: 'PSU1', status: 'healthy' }] }, { power: 'healthy' })).toBe(true)
  })
  it('falls back to the power component when there is no PSU inventory', () => {
    expect(psu1Done(undefined, { power: 'failed' })).toBe(false)
    expect(psu1Done({}, { power: 'healthy' })).toBe(true)
  })
})

describe('DatacenterTwin3D scene wiring (source contracts)', () => {
  it('rebuilds the dust attribute when the LOD flips the count instead of resizing it in place', async () => {
    const src = await read('./DatacenterTwin3D.jsx')
    const dust = src.slice(src.indexOf('function HallDust'), src.indexOf('function HallDust') + 1400)
    expect(dust).toMatch(/<points key=\{count\}/)
    expect(dust).toMatch(/<bufferAttribute attach="attributes-position" args=\{\[positions, 3\]\}/)
    expect(dust).not.toMatch(/count=\{count\} array=\{positions\}/)
  })

  it('does not swap the whole scene between the Physics tree and the bare tree on an FPS-LOD flip', async () => {
    const src = await read('./DatacenterTwin3D.jsx')
    expect(src).toMatch(/\{physicsEnabled \? \(\s*<Suspense fallback=\{null\}>\s*<Physics/)
    expect(src).not.toMatch(/\{effectivePhysics \? \(\s*<Suspense/)
    expect(src).toMatch(/<Physics gravity=\{\[0, -9\.81, 0\]\} colliders=\{false\} paused=\{!effectivePhysics\}/)
  })

  it('renders the rack as an open-front shell, not a solid slab that swallows the servers', async () => {
    const src = await read('./DatacenterTwin3D.jsx')
    expect(src).toMatch(/function RackShell/)
    expect(src).not.toMatch(/<RoundedBox args=\{\[RACK_W, RACK_H, RACK_D\]\}/)
  })

  it('keeps decoration out of the click path (aura, doors, blanking panels) and lets the faceplate select the server', async () => {
    const src = await read('./DatacenterTwin3D.jsx')
    expect(src).toMatch(/const NO_RAYCAST = \(\) => null/)
    expect((src.match(/raycast=\{NO_RAYCAST\}/g) || []).length).toBeGreaterThanOrEqual(3)
    const face = src.slice(src.indexOf('function ServerFaceDetail'), src.indexOf('function ServerFaceDetail') + 3000)
    expect(face).toMatch(/onClick=\{\(e\) => \{ e\.stopPropagation\(\); onSelect\?\.\(s\.id\) \}\}/)
  })

  it('picks at the crosshair while locked (events.compute override) and restores it on teardown', async () => {
    const src = await read('./DatacenterTwin3D.jsx')
    expect(src).toMatch(/pointerNdc\(event, state\.size, document\.pointerLockElement === canvas\)/)
    expect(src).toMatch(/if \(prev\) setEvents\(\{ compute: prev \}\)/)
  })

  it('disposes the postprocessing composer on unmount (shared fullscreen buffer pinned the old WebGL context)', async () => {
    const src = await read('./DatacenterTwin3D.jsx')
    expect(src).toMatch(/function DisposableComposer/)
    expect(src).toMatch(/holder\.current\?\.dispose\?\.\(\)/)
    expect(src).not.toMatch(/<EffectComposer multisampling/)
  })

  it('has no in-world label that can fill the screen from point-blank range', async () => {
    const src = await read('./DatacenterTwin3D.jsx')
    const cable = await read('./DcCableSystem.jsx')
    expect(src).not.toMatch(/<DistanceCullingHtml/)
    expect(cable).not.toMatch(/<DistanceCullingHtml/)
  })
})

describe('DatacenterSimulator wiring (source contracts)', () => {
  it('Esc closes the server drawer/tablet', async () => {
    const src = await read('./DatacenterSimulator.jsx')
    expect(src).toMatch(/if \(e\.code === 'Escape'\) setSelectedServerId\(null\)/)
  })
  it('passes real PSU health into the service checklist', async () => {
    const src = await read('./DatacenterSimulator.jsx')
    expect(src).toMatch(/psuHealthy=\{psu1Done\(selectedServer\.hardware, selectedServer\.components\)\}/)
  })
})
