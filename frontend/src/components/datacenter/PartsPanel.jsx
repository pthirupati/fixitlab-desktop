import { useState } from 'react'

const describe = (p) => (p.kind === 'cable'
  ? `${p.type} (${p.connector}) ${p.length_m} m`
  : `${p.model}${p.socket ? ` · socket ${p.socket}` : ''}`)

/** CPUs, GPUs and cables of one server, and the spare shelf. The engine decides what fits and says why not. */
export default function PartsPanel({ busy, spares, call }) {
  const [parts, setParts] = useState(null)
  const [error, setError] = useState('')
  const [choice, setChoice] = useState({})

  const send = async (action, payload = {}) => {
    const res = await call(action, payload)
    setError(res?.ok ? '' : res?.error || 'Action failed')
    if (res?.parts) setParts(res.parts)
  }

  return (
    <div data-testid="dc-parts-panel">
      <div className="dc-drawer-label">CPUs, GPUs and cables</div>
      <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy} onClick={() => send('part_inventory')}>
        Read part inventory
      </button>
      {error && <p className="dc-hw-meta" role="alert">{error}</p>}
      {(parts || []).map((p) => (
        <div key={p.id} className="dc-hw-meta" data-testid={`dc-part-${p.id}`}>
          <div>
            <span className="dc-hw-k">{p.id}</span> {describe(p)}
            {p.kind === 'cable' ? ` · port ${p.port}, run ${p.run_m} m` : ''}
            {p.present ? ` · ${p.status} · ${p.serial}` : ' · empty'}
          </div>
          {p.present ? (
            <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy} aria-label={`Remove ${p.id}`}
              onClick={() => send('part_remove', { part_id: p.id })}>Remove</button>
          ) : (
            <div className="dc-action-row">
              <select aria-label={`Spare for ${p.id}`} value={choice[p.id] || ''}
                onChange={(e) => setChoice((c) => ({ ...c, [p.id]: e.target.value }))}>
                <option value="">Choose a spare…</option>
                {spares.filter((s) => s.kind === p.kind).map((s) => (
                  <option key={s.id} value={s.id}>{s.id} · {describe(s)}</option>
                ))}
              </select>
              <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy || !choice[p.id]}
                onClick={() => send('part_fit', { part_id: p.id, spare_id: choice[p.id] })}>Fit into {p.id}</button>
            </div>
          )}
        </div>
      ))}
    </div>
  )
}
