import { useCallback, useEffect, useState } from 'react'
import { commvaultApi } from '../../api/commvault'

/** Instances, disks, buckets and databases of the lab's cloud consoles: back them up and restore them. */
export default function CommvaultCloudPage({ sessionId, busy, run }) {
  const [data, setData] = useState({ objects: [], points: [] })

  const load = useCallback(
    () => commvaultApi.action(sessionId, 'cloud_list').then(setData).catch(() => {}),
    [sessionId],
  )
  useEffect(() => { load() }, [load])

  const act = async (call, done) => {
    await run(call, done)
    load()
  }

  return (
    <div className="space-y-3">
      <div>
        <h2 className="text-lg font-semibold">Cloud</h2>
        <p className="text-xs text-slate-500">What the cloud consoles of this lab hold. Open a cloud console once to see its objects here.</p>
      </div>
      {data.objects.map((o) => (
        <div key={`${o.engine}:${o.kind}:${o.name}`} className="cv-panel flex items-center justify-between px-3 py-1 text-sm">
          <span>{o.engine} {o.kind} <strong>{o.name}</strong></span>
          <button type="button" className="cv-btn-sm" disabled={busy}
            onClick={() => act(() => commvaultApi.action(sessionId, 'cloud_backup', o), 'Backup completed')}>Backup</button>
        </div>
      ))}
      {data.points.length > 0 && <h3 className="text-sm font-semibold">Recovery points</h3>}
      {data.points.map((p) => (
        <div key={p.id} className="cv-panel flex items-center justify-between px-3 py-1 text-sm">
          <span>{p.engine} {p.kind} <strong>{p.name}</strong> · {p.created}</span>
          <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
            onClick={() => act(() => commvaultApi.action(sessionId, 'cloud_restore', { recovery_point: p.id }), 'Restore completed')}>Restore</button>
        </div>
      ))}
    </div>
  )
}
