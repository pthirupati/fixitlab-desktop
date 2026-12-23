import { useState, useEffect } from 'react'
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

  if (!offline) return null

  return (
    <div
      className="fixed bottom-0 inset-x-0 z-[100] pointer-events-none bg-[#7f1d1d] text-[#fff] text-sm text-center py-2 px-4 flex items-center justify-center gap-2 shadow-lg"
      role="status"
    >
      <WifiOff size={16} />
      <span>No internet connection. Labs and progress keep working; updates need a connection.</span>
    </div>
  )
}
