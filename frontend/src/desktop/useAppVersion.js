import { useEffect, useState } from 'react'
import { desktopApi } from './api'

/** The running app's version, or '' until the engine answers. */
export function useAppVersion() {
  const [version, setVersion] = useState('')
  useEffect(() => {
    let active = true
    desktopApi.status().then((s) => { if (active) setVersion(s?.version || '') }).catch(() => {})
    return () => { active = false }
  }, [])
  return version
}
