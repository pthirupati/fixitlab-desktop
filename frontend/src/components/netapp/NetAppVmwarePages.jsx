import { SimDataTable, SimStatusBadge } from '../sim/shared'

/* "VMware connections": the ESXi hosts that use this cluster as storage and the datastores built on it. Everything is
   read from the live VMware session of the same lab, so a change made in either console shows here after a refresh. */

const STATUS = {
  ok: ['success', 'Accessible'],
  readonly: ['warning', 'Read-only'],
  inaccessible: ['error', 'Inaccessible'],
}

function datastoreState(d) {
  if (!d.accessible) return 'inaccessible'
  if (d.read_only) return 'readonly'
  const partial = Object.values(d.host_status || {}).some((s) => s.state !== 'ok')
  return partial ? 'readonly' : 'ok'
}

export function VmwareConnections({ st }) {
  const vm = st.vmware || { hosts: [], datastores: [] }
  const hostName = (id) => (vm.hosts.find((h) => h.id === id)?.name || id).split('.')[0]
  return (
    <div className="space-y-5" data-testid="na-vmware">
      <div>
        <h2 className="text-lg font-semibold">VMware connections</h2>
        <p className="text-xs text-slate-500 mt-1">ESXi hosts that use this cluster for NFS and iSCSI storage, and the datastores built on it. This view is live: it reflects the vCenter of this lab.</p>
      </div>

      <section>
        <h3 className="text-sm font-semibold mb-2">ESXi hosts</h3>
        <SimDataTable columns={[
          { key: 'name', label: 'Host', sortable: true },
          { key: 'ip', label: 'VMkernel IP (NFS client)' },
          { key: 'iqn', label: 'iSCSI initiator name', render: (r) => <span className="font-mono text-[11px]">{r.iqn}</span> },
          { key: 'in_igroup', label: 'In an initiator group', render: (r) => <SimStatusBadge status={r.in_igroup ? 'success' : 'error'} label={r.in_igroup ? 'Yes' : 'No — cannot log in'} /> },
          { key: 'luns', label: 'LUNs mapped to it', render: (r) => (r.luns || []).join(', ') || '—' },
        ]} rows={vm.hosts} searchKeys={['name']} />
      </section>

      <section>
        <h3 className="text-sm font-semibold mb-2">Datastores on this cluster</h3>
        <SimDataTable columns={[
          { key: 'name', label: 'Datastore', sortable: true },
          { key: 'type', label: 'Type' },
          { key: 'backing', label: 'Backed by', render: (r) => (
            <span className="font-mono text-[11px]">{r.backing.kind === 'nfs' ? `${r.backing.svm}:/${r.backing.volume}` : r.backing.lun}</span>
          ) },
          { key: 'state', label: 'State', render: (r) => {
            const [tone, label] = STATUS[datastoreState(r)]
            return (
              <div>
                <SimStatusBadge status={tone} label={label} />
                {r.reason && <div className="text-[10px] text-slate-500 mt-0.5 max-w-[260px]">{r.reason}</div>}
              </div>
            )
          } },
          { key: 'hosts', label: 'Mounted on', render: (r) => (r.mounted_hosts || []).map(hostName).join(', ') || 'no host' },
          { key: 'cap', label: 'Free / capacity', render: (r) => `${r.free_gb} / ${r.capacity_gb} GB` },
          { key: 'vms', label: 'Virtual machines', render: (r) => (
            <div className="text-xs">
              {(r.vms || []).map((v) => (
                <div key={v.name}>{v.name} <span className="text-slate-500">· {v.power}{v.storage_state !== 'ok' ? ` · ${v.storage_state}` : ''}</span></div>
              ))}
              {!(r.vms || []).length && '—'}
            </div>
          ) },
        ]} rows={vm.datastores} searchKeys={['name']} />
      </section>
    </div>
  )
}
