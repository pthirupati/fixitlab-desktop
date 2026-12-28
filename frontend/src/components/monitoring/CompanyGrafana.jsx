import { useState } from 'react'
import { useCompany } from '../company/useCompany'

/** Read-only dashboards for the whole company (Linux, VMware, Kubernetes). It reads the company inventory, never the
 *  lab's Grafana world, so nothing here changes what a lab grades. */

const DASHBOARDS = [
  { key: 'linux', label: 'Linux servers', kinds: ['vm'] },
  { key: 'vmware', label: 'VMware', kinds: ['hypervisor', 'vm', 'datastore'] },
  { key: 'k8s', label: 'Kubernetes', kinds: ['k8s_cluster', 'k8s_node'] },
]

function Spark({ values, color }) {
  if (!values?.length) return <div className="text-xs text-[#8a93b2] h-8">No data</div>
  const points = values.map((v, i) => `${(i / (values.length - 1)) * 100},${32 - (Math.min(v, 100) / 100) * 32}`).join(' ')
  return (
    <svg viewBox="0 0 100 32" preserveAspectRatio="none" className="w-full h-8" aria-hidden="true">
      <polyline points={points} fill="none" stroke={color} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

export default function CompanyGrafana() {
  const { data, error, load } = useCompany()
  const [dash, setDash] = useState('linux')
  if (error) return <div className="mon-banner mon-banner-err">{error}</div>
  if (!data) return <div className="text-center text-[#8a93b2] py-16">Loading company dashboards…</div>

  const kinds = DASHBOARDS.find((d) => d.key === dash).kinds
  const items = data.items.filter((ci) => kinds.includes(ci.kind))
  const down = items.filter((ci) => ci.status !== 'up').length

  return (
    <div data-testid="company-grafana">
      <div className="flex flex-wrap items-center gap-2 mb-3">
        {DASHBOARDS.map((d) => (
          <button key={d.key} type="button" className={`mon-tab ${dash === d.key ? 'mon-tab-active' : ''}`} onClick={() => setDash(d.key)}>
            {d.label}
          </button>
        ))}
        <button type="button" className="mon-btn" onClick={load}>Reload</button>
        <span className={`text-xs ${down ? 'text-[#ff6b6b]' : 'text-[#56e0b0]'}`}>
          {items.length - down}/{items.length} up
        </span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
        {items.map((ci) => (
          <div key={ci.id} className="mon-card">
            <div className="flex justify-between gap-2 text-sm">
              <span className="truncate">{ci.name}</span>
              <span className={ci.status === 'up' ? 'text-[#56e0b0]' : 'text-[#ff6b6b]'}>{ci.status.toUpperCase()}</span>
            </div>
            <div className="mon-panel-sub">{ci.ip || ci.owner}{ci.lab ? ` · from lab: ${ci.lab}` : ''}</div>
            {'cpu' in ci && (
              <div className="mt-2 space-y-1">
                <div className="mon-panel-sub">CPU {ci.cpu.length ? `${ci.cpu[ci.cpu.length - 1]}%` : ''}</div>
                <Spark values={ci.cpu} color="#f7913b" />
                <div className="mon-panel-sub">Memory {ci.memory.length ? `${ci.memory[ci.memory.length - 1]}%` : ''}</div>
                <Spark values={ci.memory} color="#56e0b0" />
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
