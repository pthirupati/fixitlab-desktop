import { useEffect, useState } from 'react'

/** True while the window is minimised or on another tab, so a 3D scene can stop its render loop. */
export default function usePageHidden() {
  const [hidden, setHidden] = useState(() => document.visibilityState === 'hidden')
  useEffect(() => {
    const update = () => setHidden(document.visibilityState === 'hidden')
    document.addEventListener('visibilitychange', update)
    update()
    return () => document.removeEventListener('visibilitychange', update)
  }, [])
  return hidden
}
