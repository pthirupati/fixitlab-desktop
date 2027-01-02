import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import LoadFailed from '../../components/LoadFailed'

const LINKS = [{ to: '/shift', label: 'Shift mode' }, { to: '/skills', label: 'Skill map' },
  { to: '/handled', label: 'Incidents handled' }, { to: '/lab-history', label: 'Lab history' }]

export function RetentionNav({ here }) {
  return (
    <nav aria-label="Your work" className="flex flex-wrap gap-2 text-xs">
      {LINKS.map(({ to, label }) => (
        <Link key={to} to={to} aria-current={to === here ? 'page' : undefined}
          className={`px-3 py-1.5 rounded-md border ${to === here ? 'border-accent-cyan text-accent-cyan' : 'border-surface-700 text-surface-300 hover:text-white'}`}>
          {label}
        </Link>
      ))}
    </nav>
  )
}

/** [data, reload, body]: ``body`` is what to show while there is no data. */
export function useLoaded(load, what) {
  const [state, setState] = useState({ data: null, failed: false })
  const reload = useCallback(() => load()
    .then((data) => setState({ data, failed: false }))
    .catch((error) => setState({ data: null, failed: error?.response?.data?.error || true })), [load])
  useEffect(() => { reload() }, [reload])
  let body = null
  if (state.failed) {
    body = typeof state.failed === 'string'
      ? <p role="alert" className="text-sm text-accent-amber">{state.failed}</p>
      : <LoadFailed what={what} onRetry={reload} />
  } else if (!state.data) {
    body = <p className="text-sm text-surface-400">Loading...</p>
  }
  return [state.data, reload, body]
}
