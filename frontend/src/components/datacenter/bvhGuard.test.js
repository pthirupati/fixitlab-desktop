// @vitest-environment jsdom
import { describe, it, expect } from 'vitest'
import * as THREE from 'three'
import { guardEmptyMeshes } from './bvhGuard'
import twin from './DatacenterTwin3D.jsx?raw'
import cables from './DcCableSystem.jsx?raw'
import lod from './DcLod.jsx?raw'

describe('guardEmptyMeshes (the hall froze because <Bvh> threw on a mesh with no geometry)', () => {
  it('keeps a geometry-less mesh out of the BVH and leaves real meshes alone', () => {
    const root = new THREE.Group()
    const real = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1))
    const empty = new THREE.Mesh() // default BufferGeometry: no position attribute, exactly what the dead marker mesh was
    empty.name = 'marker'
    root.add(real, empty)
    expect(guardEmptyMeshes(root)).toEqual(['marker'])
    expect(real.raycast).toBe(THREE.Mesh.prototype.raycast)
    expect(empty.raycast).not.toBe(THREE.Mesh.prototype.raycast)
  })

  it('does not throw on a null root and ignores non-meshes', () => {
    expect(guardEmptyMeshes(null)).toEqual([])
    const g = new THREE.Group(); g.add(new THREE.Points(new THREE.BufferGeometry()))
    expect(guardEmptyMeshes(g)).toEqual([])
  })
})

describe('no geometry-less <mesh /> in the 3D hall sources', () => {
  it('has no self-closing <mesh .../> (it would have no geometry)', () => {
    const sources = { 'DatacenterTwin3D.jsx': twin, 'DcCableSystem.jsx': cables, 'DcLod.jsx': lod }
    for (const [f, src] of Object.entries(sources)) {
      expect(src.match(/<mesh\b[^>]*\/>/g) || [], f).toEqual([])
    }
  })
})
