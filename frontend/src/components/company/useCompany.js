import { useCallback, useEffect, useState } from 'react'
import { itsmApi } from '../../api/itsm'

/** The read-only company snapshot: inventory, running labs and open tickets. */
export function useCompany() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const load = useCallback(() => {
    setError('')
    itsmApi.getCompany()
      .then((res) => setData(res.data))
      .catch(() => setError('Could not load the company inventory.'))
  }, [])
  useEffect(() => { load() }, [load])
  return { data, error, load }
}
