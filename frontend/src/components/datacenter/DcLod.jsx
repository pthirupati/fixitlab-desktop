/**
 * Distance-culled drei Html — skip CSS-projected DOM labels when far from camera.
 * Shared by Twin3D + cable ports so D10 can close an honest half without a sprite atlas.
 */
import { useFrame, useThree } from '@react-three/fiber'
import { Html } from '@react-three/drei'
import { useMemo, useRef } from 'react'
import * as THREE from 'three'

/** Default cull distance for non-faceplate Html overlays (metres). */
export const HTML_LABEL_MAX_DIST = 7
/** Labels scale with 1/distance, so one a metre from the camera fills the screen. Hide them inside this range. */
export const HTML_LABEL_MIN_DIST = 2.4
/** drei puts Html at z-index 16777271 by default, which paints labels over the HUD and the pause menu. The twin's own
 *  overlays use z-index 5 and up (pause menu 6, toolbar 60), so in-world labels stay in 0-4 beneath them. */
export const HTML_Z_RANGE = [4, 0]

export function DistanceCullingHtml({
  maxDist = HTML_LABEL_MAX_DIST,
  minDist = 0,
  children,
  ...props
}) {
  const group = useRef()
  const { camera } = useThree()
  const worldPos = useMemo(() => new THREE.Vector3(), [])
  useFrame(() => {
    if (!group.current) return
    group.current.getWorldPosition(worldPos)
    const d = camera.position.distanceTo(worldPos)
    group.current.visible = d <= maxDist && d >= minDist
  })
  return (
    <group ref={group}>
      <Html zIndexRange={HTML_Z_RANGE} {...props}>{children}</Html>
    </group>
  )
}

/** Every in-world label goes through this: culled by distance both ways and kept under the 2D overlays. */
export function DcHtml(props) {
  return <DistanceCullingHtml minDist={HTML_LABEL_MIN_DIST} {...props} />
}
