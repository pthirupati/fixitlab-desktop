// Headset mode: the camera rides on a floor-level rig that follows the same walker as the desktop view.
// Left stick walks, right stick snap-turns, the trigger uses what the controller ray points at.
/* eslint-disable react/no-unknown-property -- react-three-fiber elements */
import { useEffect, useRef, useState } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { snapTurn, vrMenuItems, vrMove } from './hallVr'
import { Sign, usable } from './aiHallKit'
import { deviceCenter, rackOf } from './aiHallLayout'

export function VrRig({ player, vr, pick }) {
  const gl = useThree((s) => s.gl)
  const scene = useThree((s) => s.scene)
  const camera = useThree((s) => s.camera)
  const rig = useRef(null)
  const armed = useRef(true)
  const head = useRef(new THREE.Vector3())
  const pickRef = useRef(pick)
  pickRef.current = pick

  useEffect(() => {
    const group = new THREE.Group()
    const ray = new THREE.Raycaster()
    ray.far = 6
    const line = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(0, 0, -3)])
    const paint = new THREE.LineBasicMaterial({ color: '#38bdf8' })
    const hands = [0, 1].map((i) => {
      const hand = gl.xr.getController(i)
      const use = () => {
        const origin = new THREE.Vector3().setFromMatrixPosition(hand.matrixWorld)
        const aim = new THREE.Vector3(0, 0, -1).transformDirection(hand.matrixWorld)
        ray.set(origin, aim)
        pickRef.current(ray, scene)?.act?.()
      }
      const beam = new THREE.Line(line, paint)
      beam.raycast = () => {}
      hand.add(beam)
      hand.addEventListener('selectstart', use)
      group.add(hand)
      return { hand, use, beam }
    })
    const started = () => {
      rig.current = group
      scene.add(group)
      group.add(camera)
    }
    const ended = () => {
      rig.current = null
      group.remove(camera)
      scene.remove(group)
      // The headset overwrote the lens: put the desktop one back.
      camera.fov = 68
      camera.updateProjectionMatrix()
    }
    gl.xr.addEventListener('sessionstart', started)
    gl.xr.addEventListener('sessionend', ended)
    const api = vr.current
    api.enter = async (mode = 'immersive-vr') => {
      const session = await navigator.xr.requestSession(mode, { optionalFeatures: ['local-floor'] })
      // In AR the room is real: drop the painted sky so the camera feed shows behind the racks.
      if (mode === 'immersive-ar') { const sky = scene.background; scene.background = null; session.addEventListener('end', () => { scene.background = sky }) }
      await gl.xr.setSession(session)
    }
    return () => {
      delete api.enter
      gl.xr.removeEventListener('sessionstart', started)
      gl.xr.removeEventListener('sessionend', ended)
      gl.xr.getSession?.()?.end?.()?.catch?.(() => {})
      hands.forEach(({ hand, use, beam }) => { hand.removeEventListener('selectstart', use); hand.remove(beam) })
      line.dispose()
      paint.dispose()
    }
  }, [gl, scene, camera, vr])

  useFrame((_, rawDt) => {
    if (!rig.current || !gl.xr.isPresenting) return
    const p = player.current
    const dt = Math.min(rawDt, 0.1)
    camera.getWorldDirection(head.current)
    const headYaw = Math.atan2(-head.current.x, -head.current.z)
    for (const source of gl.xr.getSession()?.inputSources || []) {
      const axes = source.gamepad?.axes
      if (!axes) continue
      const x = axes[2] ?? axes[0] ?? 0
      const y = axes[3] ?? axes[1] ?? 0
      if (source.handedness === 'right') {
        const turn = snapTurn(x, armed.current)
        armed.current = turn.armed
        p.yaw += turn.turn
      } else Object.assign(p, vrMove(p, x, y, headYaw, dt, p.badge))
    }
    // Desktop yaw doubles as the direction the play space faces.
    rig.current.position.set(p.x, p.y, p.z)
    rig.current.rotation.y = p.yaw
  })
  return null
}

/** Buttons floating beside the selected machine, visible only in a headset (the HTML panels are not). */
export function VrMenu({ hall, selection, act }) {
  const gl = useThree((s) => s.gl)
  const [presenting, setPresenting] = useState(false)
  useEffect(() => {
    const on = () => setPresenting(true)
    const off = () => setPresenting(false)
    gl.xr.addEventListener?.('sessionstart', on)
    gl.xr.addEventListener?.('sessionend', off)
    return () => { gl.xr.removeEventListener?.('sessionstart', on); gl.xr.removeEventListener?.('sessionend', off) }
  }, [gl])
  const device = hall.devices.find((d) => d.id === selection?.device)
  if (!presenting || !device) return null
  const rack = rackOf(device)
  const c = deviceCenter(device, true)
  return (
    <group position={[c[0] - rack.face * 0.55, c[1] + 0.5, c[2]]} rotation={[0, rack.face === 1 ? 0 : Math.PI, 0]}>
      {vrMenuItems(hall, selection).map((item, i) => (
        <group key={item.label} position={[0, -i * 0.11, 0]} {...usable(item.label, () => act(item.action, item.payload))}>
          <Sign text={item.label} width={0.5} at={[0, 0, 0]} />
        </group>
      ))}
    </group>
  )
}
