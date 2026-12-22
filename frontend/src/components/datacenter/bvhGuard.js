import * as THREE from 'three'

/** drei's <Bvh> builds a bounds tree for every Mesh under it and throws on one without position data (a `<mesh>`
 *  that never got a geometry). The throw happens at mount, PhysicsSafe/ErrorBoundary rebuilds the tree, it throws
 *  again, and the main thread never gets back — the hall froze the whole page. A Mesh with nothing to hit is simply
 *  kept out of the BVH: its raycast is no longer the stock one, which is exactly what <Bvh> skips. Returns the
 *  names of the meshes it excluded. */
export function guardEmptyMeshes(root) {
  const skipped = []
  root?.traverse?.((o) => {
    if (o.isMesh && o.raycast === THREE.Mesh.prototype.raycast && !(o.geometry?.attributes?.position?.count > 0)) {
      o.raycast = () => {}
      skipped.push(o.name || o.parent?.name || o.uuid)
    }
  })
  return skipped
}
