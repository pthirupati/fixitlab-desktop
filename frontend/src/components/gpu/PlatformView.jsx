const TABLES = [
  ['runs', 'Experiment runs', ['name', 'status', 'method', 'rank', 'batch', 'lr', 'gpu', 'loss', 'eval_loss', 'error']],
  ['models', 'Model registry', ['name', 'version', 'stage', 'run', 'eval_loss']],
  ['deploys', 'Deployments', ['name', 'model', 'replicas', 'autoscale']],
  ['routes', 'Gateway routes', ['name', 'backend', 'fallback']],
  ['keys', 'Gateway keys', ['name', 'rpm', 'revoked']],
]

const cell = (v) => {
  if (v === null || v === undefined || v === '') return '-'
  if (typeof v === 'boolean') return v ? 'yes' : 'no'
  if (typeof v === 'object') return `${v.min} to ${v.max}, target queue ${v.target}`
  return String(v)
}

/** Read-only view of the lab's AI platform; changes are made with `aiplat` in the terminal. */
export default function PlatformView({ platform }) {
  return (
    <div data-testid="gpu-platform-view" className="space-y-3 text-slate-900">
      <p className="text-xs text-slate-500">Change these with the aiplat command in the terminal. Loss, throughput and cost are modelled.</p>
      {TABLES.map(([key, title, columns]) => (
        <div key={key} className="bg-white border border-slate-200 rounded p-3 overflow-x-auto">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">{title}</h4>
          {(platform[key] || []).length === 0 ? <p className="text-xs text-slate-500">None.</p> : (
            <table className="w-full text-xs">
              <thead className="text-slate-500 text-left">
                <tr>{columns.map((c) => <th key={c} className="px-2 py-1 font-semibold">{c.replace('_', ' ')}</th>)}</tr>
              </thead>
              <tbody>
                {platform[key].map((row) => (
                  <tr key={`${row.name}-${row.version || ''}`} className="border-t border-slate-100">
                    {columns.map((c) => <td key={c} className="px-2 py-1">{cell(row[c])}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ))}
    </div>
  )
}
