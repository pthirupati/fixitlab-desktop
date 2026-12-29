import { useCallback, useEffect, useState } from 'react'
import { commvaultApi } from '../../api/commvault'

/** Instances, disks, buckets and databases of the lab's cloud consoles: back them up, schedule them and restore them. */
export default function CommvaultCloudPage({ sessionId, busy, run }) {
  const [data, setData] = useState({ objects: [], points: [], policies: [] })
  const [form, setForm] = useState({ name: '', frequency_hours: 24, retention: 7 })
  const [picked, setPicked] = useState({})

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
      <h3 className="text-sm font-semibold">Protection policies</h3>
      <form className="cv-panel flex gap-2 flex-wrap items-center px-3 py-1 text-sm"
        onSubmit={(e) => { e.preventDefault(); act(() => commvaultApi.action(sessionId, 'cloud_policy_create', form), 'Policy created') }}>
        <input aria-label="Policy name" placeholder="Policy name" className="border rounded px-2 py-1 text-slate-900 bg-white" value={form.name}
          onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <label>Every <input aria-label="Frequency in hours" type="number" min="1" max="720" className="w-20 border rounded px-2 py-1 text-slate-900 bg-white" value={form.frequency_hours}
          onChange={(e) => setForm({ ...form, frequency_hours: e.target.value })} /> h</label>
        <label>Keep <input aria-label="Recovery points to keep" type="number" min="1" max="30" className="w-16 border rounded px-2 py-1 text-slate-900 bg-white" value={form.retention}
          onChange={(e) => setForm({ ...form, retention: e.target.value })} /></label>
        <button type="submit" className="cv-btn-sm" disabled={busy || !form.name}>Create policy</button>
      </form>
      {(data.policies || []).map((policy) => {
        const key = picked[policy.name] || ''
        const object = data.objects.find((o) => `${o.engine}:${o.kind}:${o.name}` === key)
        return (
          <div key={policy.name} className="cv-panel px-3 py-1 text-sm space-y-1">
            <div className="flex gap-2 flex-wrap items-center">
              <strong>{policy.name}</strong> every {policy.frequency_hours} h, keeping {policy.retention}
              <select aria-label={`Object for ${policy.name}`} className="border rounded px-2 py-1 text-slate-900 bg-white" value={key}
                onChange={(e) => setPicked({ ...picked, [policy.name]: e.target.value })}>
                <option value="">Choose an object</option>
                {data.objects.map((o) => <option key={`${o.engine}:${o.kind}:${o.name}`} value={`${o.engine}:${o.kind}:${o.name}`}>{o.engine} {o.kind} {o.name}</option>)}
              </select>
              <button type="button" className="cv-btn-sm" disabled={busy || !object}
                onClick={() => act(() => commvaultApi.action(sessionId, 'cloud_policy_assign', { policy: policy.name, ...object }), 'Added to the policy')}>Add</button>
              <button type="button" className="cv-btn-sm" disabled={busy || !policy.items.length}
                onClick={() => act(() => commvaultApi.action(sessionId, 'cloud_policy_run', { policy: policy.name }), 'Policy ran')}>Run now</button>
              <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
                onClick={() => act(() => commvaultApi.action(sessionId, 'cloud_policy_delete', { policy: policy.name }), 'Policy deleted')}>Delete</button>
            </div>
            {policy.items.map((i) => <p key={`${i.engine}:${i.kind}:${i.name}`}>{i.engine} {i.kind} {i.name}: {i.status}</p>)}
          </div>
        )
      })}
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
