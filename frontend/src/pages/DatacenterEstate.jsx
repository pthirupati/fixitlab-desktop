import { useSearchParams } from 'react-router-dom'
import EstateBrowser from '../components/company/EstateBrowser'
import { usePageTitle } from '../hooks/usePageTitle'

export default function DatacenterEstate() {
  usePageTitle('Company datacenters')
  const [params] = useSearchParams()
  const ci = params.get('ci') || ''
  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-2xl font-bold text-surface-100">Company datacenters</h1>
        <p className="text-sm text-surface-400">Every site, rack and machine. Each unit is the same record the CMDB holds.</p>
      </div>
      <EstateBrowser key={ci} initialId={ci} />
    </div>
  )
}
