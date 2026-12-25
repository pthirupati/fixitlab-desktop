import { useState, useEffect, useLayoutEffect, useRef } from 'react'
import { WifiOff } from '../ui/eagerIcons'

/**
 * Shows a fixed banner when the user goes offline.
 * Auto-hides when connectivity is restored.
 */
export default function OfflineBanner() {
  const [offline, setOffline] = useState(!navigator.onLine)

  useEffect(() => {
    const goOffline = () => setOffline(true)
    const goOnline = () => setOffline(false)

    window.addEventListener('offline', goOffline)
    window.addEventListener('online', goOnline)
    return () => {
      window.removeEventListener('offline', goOffline)
      window.removeEventListener('online', goOnline)
    }
  }, [])

  // Full-screen views (the walkable datacenter) end above the banner instead of being covered by it.
  const banner = useRef(null)
  useLayoutEffect(() => {
    const el = banner.current
    if (!el) return undefined
    const root = document.documentElement.style
    const measure = () => root.setProperty('--offline-banner-h', `${el.offsetHeight}px`)
    measure()
    window.addEventListener('resize', measure)
    return () => { window.removeEventListener('resize', measure); root.removeProperty('--offline-banner-h') }
  }, [offline])

  if (!offline) return null

  return (
    <div
      ref={banner}
      className="fixed bottom-0 inset-x-0 z-[100] pointer-events-none bg-[#7f1d1d] text-[#fff] text-sm text-center py-2 px-4 flex items-center justify-center gap-2 shadow-lg"
      role="status"
    >
      <WifiOff size={16} />
      <span>No internet connection. Labs and progress keep working; updates need a connection.</span>
    </div>
  )
}
