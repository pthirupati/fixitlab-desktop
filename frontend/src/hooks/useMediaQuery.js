import { useState, useEffect } from 'react'
import { IS_DESKTOP } from '../desktop/env'

export function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => {
    if (typeof window === 'undefined') return false
    return window.matchMedia(query).matches
  })

  useEffect(() => {
    const media = window.matchMedia(query)
    const handler = (e) => setMatches(e.matches)
    setMatches(media.matches)
    media.addEventListener('change', handler)
    return () => media.removeEventListener('change', handler)
  }, [query])

  return matches
}

// The desktop window is at least 980px wide: its panels stay docked, never a phone drawer.
export function useIsMobile() {
  return useMediaQuery(`(max-width: ${IS_DESKTOP ? 767 : 1023}px)`)
}
