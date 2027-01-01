import { Plus } from 'lucide-react'
import { SimDataTable, SimStatusBadge } from '../sim/shared'
import { socApi } from '../../api/soc'

export function renderSocV2Page({ nav, st, sessionId, busy, run }) {
  if (nav === 'vulns') {
    return (
      <div className="space-y-3">
        <div className="flex justify-between items-center flex-wrap gap-2">
          <h2 className="text-lg font-semibold text-[#e6edf3]">Vulnerabilities</h2>
          <button type="button" className="soc-btn-primary flex items-center gap-1" disabled={busy}
            onClick={() => run(() => socApi.scanAsset(sessionId, 'WIN-WEB-02'), 'Scan complete')}>
            <Plus size={14} /> Scan asset
          </button>
        </div>
        <SimDataTable
          variant="dark"
          columns={[
            { key: 'cve', label: 'CVE', sortable: true },
            { key: 'title', label: 'Title' },
            { key: 'cvss', label: 'CVSS', sortable: true },
            { key: 'epss', label: 'EPSS' },
            { key: 'asset', label: 'Asset' },
            { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'Fixed' ? 'success' : 'error'} label={r.status} /> },
            {
              key: 'actions', label: '',
              render: (r) => (r.status !== 'Fixed' && !st.graded) ? (
                <button type="button" className="soc-btn-outline" disabled={busy}
                  onClick={(e) => { e.stopPropagation(); run(() => socApi.markVulnFixed(sessionId, r.id), 'Marked fixed') }}>
                  Mark fixed
                </button>
              ) : null,
            },
          ]} searchKeys={['cve', 'title', 'cvss', 'epss', 'asset', 'status']} rows={st.vulnerabilities || []}
          
        />
      </div>
    )
  }
  return null
}
