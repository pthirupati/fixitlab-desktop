import { Suspense, lazy, useEffect, useState } from 'react'
import { cicdApi } from '../../api/cicd'
import CicdPipelineSim from './CicdPipelineSim'

const CicdLabConsole = lazy(() => import('./CicdLabConsole'))

/**
 * Entry point of the CI/CD console. A session of a graded lab (the backend marks it `graded`) gets the repository-and-cluster
 * console; every other CI/CD lab keeps the pipeline player.
 */
export default function CicdSimEntry(props) {
  const { sessionId, scenario } = props
  const [mode, setMode] = useState(sessionId ? 'loading' : 'legacy')

  useEffect(() => {
    let live = true
    if (!sessionId) { setMode('legacy'); return undefined }
    cicdApi.getState(sessionId, scenario?.slug || '')
      .then((d) => { if (live) setMode(d?.graded ? 'graded' : 'legacy') })
      .catch(() => { if (live) setMode('legacy') })
    return () => { live = false }
  }, [sessionId, scenario?.slug])

  if (mode === 'loading') return <div className="h-full flex items-center justify-center text-sm text-slate-500" role="status">Loading the lab environment…</div>
  if (mode === 'graded') {
    return (
      <Suspense fallback={<div className="h-full flex items-center justify-center text-sm text-slate-500" role="status">Loading the console…</div>}>
        <CicdLabConsole {...props} />
      </Suspense>
    )
  }
  return <CicdPipelineSim {...props} />
}
