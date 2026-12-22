import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'

describe('chassis wiring and geometry guards', () => {
  const read = (f) => readFileSync(new URL(`./${f}`, import.meta.url), 'utf8')
  it('hall peek offers Open chassis and the simulator mounts the chassis view', () => {
    expect(read('DatacenterTwin3D.jsx')).toContain('onOpenChassis')
    expect(read('DatacenterSimulator.jsx')).toContain('LazyDcServerChassis3D')
  })
  it('chassis scene never uses <Bvh> and runs the empty-mesh guard', () => {
    const src = read('DcServerChassis3D.jsx')
    expect(src).not.toMatch(/<Bvh/)
    expect(src).toContain('guardEmptyMeshes')
  })
})
