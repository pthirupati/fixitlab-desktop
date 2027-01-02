import { useCallback, useEffect, useState } from 'react'
import LoadFailed from '../../components/LoadFailed'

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
