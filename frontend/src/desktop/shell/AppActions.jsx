import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { actionForKey } from './keys'
import CommandPalette from './CommandPalette'
import FindBar from './FindBar'
import { leaveThen } from './leaveGuard'

/** Back, forward, find on page and the command palette: from keys, the Go menu and mouse buttons. */
export default function AppActions() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [finding, setFinding] = useState(false)
  const [palette, setPalette] = useState(false)

  useEffect(() => {
    const run = (name) => {
      if (name === 'back') leaveThen(() => navigate(-1))
      if (name === 'forward') leaveThen(() => navigate(1))
      if (name === 'find') setFinding(true)
      if (name === 'palette') setPalette((open) => !open)
    }
    const onKey = (e) => {
      const name = actionForKey(e)
      if (!name) return
      e.preventDefault()
      run(name)
    }
    const onAction = (e) => run(e.detail)
    window.addEventListener('keydown', onKey)
    window.addEventListener('fixitlab:action', onAction)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('fixitlab:action', onAction)
    }
  }, [navigate])

  return (
    <>
      {finding && <FindBar pathname={pathname} onClose={() => setFinding(false)} />}
      {palette && <CommandPalette onClose={() => setPalette(false)} />}
    </>
  )
}
