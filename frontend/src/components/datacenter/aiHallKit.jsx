/* eslint-disable react/no-unknown-property -- react-three-fiber elements */
// Small shared building blocks of the hall scene: cached materials, one unit box and canvas textures.
import { useEffect, useLayoutEffect, useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

const UNIT = new THREE.BoxGeometry(1, 1, 1)
const cache = new Map()

/** One material per look, shared by every mesh that uses it. */
export function mat(color, { metal = 0.3, rough = 0.65, emissive = '#000000', glow = 1, opacity = 1, basic = false } = {}) {
  const key = `${color}|${metal}|${rough}|${emissive}|${glow}|${opacity}|${basic}`
  if (!cache.has(key)) {
    const extra = opacity < 1 ? { transparent: true, opacity, depthWrite: false } : {}
    cache.set(key, basic
      ? new THREE.MeshBasicMaterial({ color, toneMapped: false, ...extra })
      : new THREE.MeshStandardMaterial({ color, metalness: metal, roughness: rough, emissive, emissiveIntensity: glow, ...extra }))
  }
  return cache.get(key)
}

export function Box({ size, color, at, metal, rough, emissive, glow, opacity, basic, ...rest }) {
  return (
    <mesh geometry={UNIT} material={mat(color, { metal, rough, emissive, glow, opacity, basic })} position={at}
      scale={size} {...rest} />
  )
}

export function useCanvasTexture(draw, w, h, key) {
  const tex = useMemo(() => {
    const c = document.createElement('canvas')
    c.width = w
    c.height = h
    const g = c.getContext('2d')
    if (g) draw(g, w, h)
    const t = new THREE.CanvasTexture(c)
    t.colorSpace = THREE.SRGBColorSpace
    t.anisotropy = 4
    return t
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => tex.dispose(), [tex])
  return tex
}

export function Sign({ text, at, turn = 0, width = 1, color = '#e2e8f0', bg = '#0f172a', flat = false }) {
  const tex = useCanvasTexture((g, w, h) => {
    g.fillStyle = bg
    g.fillRect(0, 0, w, h)
    g.fillStyle = color
    g.textAlign = 'center'
    g.textBaseline = 'middle'
    let px = 64
    do { g.font = `600 ${px}px system-ui, sans-serif`; px -= 4 } while (g.measureText(text).width > w - 24 && px > 20)
    g.fillText(text, w / 2, h / 2)
  }, 512, 96, `${text}|${color}|${bg}`)
  return (
    <mesh position={at} rotation={flat ? [-Math.PI / 2, 0, turn] : [0, turn, 0]}>
      <planeGeometry args={[width, width * (96 / 512)]} />
      <meshBasicMaterial map={tex} toneMapped={false} />
    </mesh>
  )
}

/** A monitor whose picture is a list of coloured text lines. */
export function Screen({ lines, at, turn = 0, size = [0.6, 0.36] }) {
  const tex = useCanvasTexture((g, w, h) => {
    g.fillStyle = '#04101f'
    g.fillRect(0, 0, w, h)
    g.textBaseline = 'top'
    lines.slice(0, 11).forEach(([text, color], i) => {
      g.fillStyle = color || '#cbd5e1'
      g.font = `${i ? 500 : 700} ${i ? 22 : 28}px ui-monospace, Menlo, monospace`
      g.fillText(String(text).slice(0, 44), 14, 10 + i * 27)
    })
  }, 600, Math.round(600 * (size[1] / size[0])), JSON.stringify(lines))
  return (
    <group position={at} rotation={[0, turn, 0]}>
      <Box size={[size[0] + 0.03, size[1] + 0.03, 0.03]} color="#0b0f16" at={[0, 0, -0.017]} />
      <mesh>
        <planeGeometry args={size} />
        <meshBasicMaterial map={tex} toneMapped={false} />
      </mesh>
    </group>
  )
}

export function Rotor({ spin, radius, blades = 5, at, turn }) {
  const ref = useRef(null)
  useFrame((_, dt) => { if (spin && ref.current) ref.current.rotation.z += Math.min(dt, 0.05) * 13 })
  return (
    <group position={at} rotation={turn}>
      <mesh material={mat('#0b0f16', { basic: true })}><ringGeometry args={[radius * 0.95, radius * 1.1, 24]} /></mesh>
      <group ref={ref}>
        {Array.from({ length: blades }, (_, i) => (
          <Box key={i} size={[radius * 1.8, radius * 0.28, 0.002]} color="#64748b" at={[0, 0, 0.002]}
            rotation={[0, 0, (i * Math.PI * 2) / blades]} />
        ))}
      </group>
    </group>
  )
}

/** Deterministic grain, so floors and metal do not look like flat paint. */
export function speckle(g, w, h, dots, alpha = 0.09) {
  let seed = 7
  const next = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647 }
  for (let i = 0; i < dots; i += 1) {
    g.fillStyle = next() > 0.5 ? `rgba(255,255,255,${alpha})` : `rgba(0,0,0,${alpha})`
    g.fillRect(next() * w, next() * h, 1 + next() * 2, 1 + next() * 2)
  }
}

/** Many identical boxes in one draw call. `items` are [x, y, z]. */
export function Instances({ items, size, color, metal, rough, basic, material }) {
  const ref = useRef(null)
  useLayoutEffect(() => {
    const m = new THREE.Matrix4()
    items.forEach((p, i) => {
      m.makeScale(size[0], size[1], size[2])
      m.setPosition(p[0], p[1], p[2])
      ref.current.setMatrixAt(i, m)
    })
    ref.current.instanceMatrix.needsUpdate = true
    ref.current.computeBoundingSphere()
  }, [items, size])
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, items.length]} raycast={() => null}
      material={material || mat(color, { metal, rough, basic })}>
      <boxGeometry args={[1, 1, 1]} />
    </instancedMesh>
  )
}

/** userData that makes a mesh or group usable: click it, or look at it and press E. */
export const usable = (label, act) => ({ userData: { label, act } })
