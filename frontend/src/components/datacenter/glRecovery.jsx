import { useCallback, useEffect, useRef, useState } from 'react'
import { useThree } from '@react-three/fiber'

export const GL_RESTORE_WAIT_MS = 4000
export const MAX_GL_REBUILDS = 2
/** A canvas that survives this long after a rebuild earns its retries back, so
 *  occasional sleep/wake resets over a long session never end the 3D view. */
export const GL_STABLE_MS = 60_000

/** WebGL context loss handling. A lost context that the browser does not restore
 *  in time gets a fresh canvas (use `glGeneration` as the Canvas key), at most
 *  MAX_GL_REBUILDS times. `glLost` is false, 'restoring' or 'failed'. */
export function useGlRecovery() {
  const [glGeneration, setGlGeneration] = useState(0)
  const [glLost, setGlLost] = useState(false)
  const rebuilds = useRef(0)
  const timer = useRef(null)
  const stable = useRef(null)
  const onContextLost = useCallback(() => {
    clearTimeout(timer.current)
    clearTimeout(stable.current)
    const gaveUp = rebuilds.current >= MAX_GL_REBUILDS
    setGlLost(gaveUp ? 'failed' : 'restoring')
    if (gaveUp) return
    timer.current = setTimeout(() => {
      rebuilds.current += 1
      setGlLost(false)
      setGlGeneration((n) => n + 1)
      clearTimeout(stable.current)
      stable.current = setTimeout(() => { rebuilds.current = 0 }, GL_STABLE_MS)
    }, GL_RESTORE_WAIT_MS)
  }, [])
  const onContextRestored = useCallback(() => {
    clearTimeout(timer.current)
    setGlLost(false)
  }, [])
  useEffect(() => () => { clearTimeout(timer.current); clearTimeout(stable.current) }, [])
  return { glGeneration, glLost, onContextLost, onContextRestored }
}

/** Render inside a Canvas. Ignores the deliberate context release of an unmounted canvas. */
export function ContextWatch({ onLost, onRestored }) {
  const gl = useThree((st) => st.gl)
  useEffect(() => {
    const el = gl.domElement
    const lost = (e) => {
      if (!el.isConnected) return
      e.preventDefault()
      onLost()
    }
    el.addEventListener('webglcontextlost', lost)
    el.addEventListener('webglcontextrestored', onRestored)
    return () => {
      el.removeEventListener('webglcontextlost', lost)
      el.removeEventListener('webglcontextrestored', onRestored)
    }
  }, [gl, onLost, onRestored])
  return null
}
