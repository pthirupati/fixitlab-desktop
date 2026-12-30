import { useState } from 'react'
import { Play, RotateCcw, Plus } from 'lucide-react'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { commvaultApi } from '../../api/commvault'
import { mouseOnly } from '../../utils/a11y'

const POWER = { poweredOn: 'On', poweredOff: 'Off', suspended: 'Suspended' }

/** VMs of the linked VMware console as the Virtual Server Agent sees them; every outcome is decided by the backend. */
export default function CommvaultVmPage({ st, sessionId, busy, run }) {
  const [restoreFor, setRestoreFor] = useState(null)
  const [point, setPoint] = useState('')
  const [name, setName] = useState('')
  const [datastore, setDatastore] = useState('')
  const [overwrite, setOverwrite] = useState(false)

  const vms = st.vmware_vms || []
  const stores = st.vmware_datastores || []
  const group = st.vsa?.group || 'VM group'
  const hasGroup = Boolean(st.vsa)
  const points = (st.recovery_points || []).filter((p) => p.client === restoreFor?.client && p.vm_spec)

  const openRestore = (vm) => {
    setPoint('')
    setName('')
    setDatastore('')
    setOverwrite(false)
    setRestoreFor(vm)
  }

  const submitRestore = () => {
    const payload = { client: restoreFor.client }
    if (point) payload.recovery_point = point
    if (name.trim()) payload.name = name.trim()
    if (datastore) payload.datastore_id = datastore
    if (overwrite) payload.overwrite = true
    run(() => commvaultApi.restoreVm(sessionId, payload), 'VM restore job started')
    setRestoreFor(null)
  }

  return (
    <div className="space-y-3">
      <div>
        <h2 className="text-lg font-semibold">Virtual Machines</h2>
        <p className="text-xs text-slate-500">
          Discovered by the Virtual Server Agent from the linked vCenter. Power, datastore and snapshots are read from vCenter each time this page loads.
        </p>
      </div>
      {vms.length === 0 && (
        <div className="cv-panel text-sm text-slate-600 px-3 py-2">No VMs discovered yet. Open the VMware console once so the VSA can read its inventory.</div>
      )}
      <SimDataTable columns={[
        { key: 'name', label: 'VM', sortable: true, render: (r) => (
          <span>{r.name}{!r.present && <span className="ml-2 text-[11px] text-red-600">not in vCenter</span>}
            {r.restored_by && <span className="ml-2 text-[11px] text-emerald-700">restored by job {r.restored_by.job}</span>}</span>
        ) },
        { key: 'power', label: 'Power', render: (r) => (r.present ? (POWER[r.power] || r.power) : '—') },
        { key: 'datastore', label: 'Datastore', render: (r) => (r.present
          ? <span>{r.datastore}{!r.datastore_ok && <span className="ml-1 text-[11px] text-red-600">inaccessible</span>}<span className="block text-[11px] text-slate-500">{Math.round(r.datastore_free_gb)} GB free</span></span>
          : '—') },
        { key: 'snapshots', label: 'Snapshots', render: (r) => (r.present ? r.snapshots : '—') },
        ...(hasGroup ? [{ key: 'in_vsa_group', label: group, render: (r) => (r.in_vsa_group ? 'Yes' : 'No') }] : []),
        { key: 'protection', label: 'Protection', render: (r) => (
          <SimStatusBadge status={r.protection === 'protected' ? 'success' : r.protection === 'overdue' ? 'warning' : 'error'} label={r.protection} />
        ) },
        { key: 'blocker', label: 'Backup readiness', render: (r) => (r.blocker
          ? <span className="text-[11px] text-red-600" data-testid={`vm-blocker-${r.name}`}>{r.blocker}</span>
          : <span className="text-[11px] text-emerald-700">Ready</span>) },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1" {...mouseOnly((e) => e.stopPropagation())}>
            {hasGroup && !r.in_vsa_group && r.present && (
              <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy}
                onClick={() => run(() => commvaultApi.vsaAddVm(sessionId, r.client), `Added to ${group}`)}>
                <Plus size={11} /> Add to group
              </button>
            )}
            <button type="button" className="cv-btn-sm" disabled={busy}
              onClick={() => run(() => commvaultApi.runBackup(sessionId, r.client), 'Backup job started')}>
              <Play size={11} /> Backup
            </button>
            <button type="button" className="cv-btn-sm cv-btn-outline" disabled={busy} onClick={() => openRestore(r)}>
              <RotateCcw size={11} /> Restore VM
            </button>
          </div>
        ) },
      ]} rows={vms} searchKeys={['name', 'datastore', 'protection']} />

      <SimModal shellClass="cv-shell" open={!!restoreFor} onClose={() => setRestoreFor(null)}
        title={`Restore VM — ${restoreFor?.name || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setRestoreFor(null)}>Cancel</button>
          <button type="button" className="cv-btn-primary" disabled={busy} onClick={submitRestore}>Restore VM</button>
        </>}>
        <p className="text-sm text-slate-600">
          Creates the VM in vCenter from a VM-level recovery point when the job completes. The VM is created powered off.
        </p>
        <label className="block text-sm mt-3">Recovery point
          <select className="w-full mt-1 border rounded px-2 py-1.5" value={point} onChange={(e) => setPoint(e.target.value)}>
            <option value="">Latest available</option>
            {points.map((p) => <option key={p.id} value={p.id}>{`${p.id} · ${p.created} · ${p.type}`}</option>)}
          </select>
        </label>
        <label className="block text-sm mt-3">Restore as (VM name)
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={name} placeholder={restoreFor?.name || ''}
            onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="block text-sm mt-3">Destination datastore
          <select className="w-full mt-1 border rounded px-2 py-1.5" value={datastore} onChange={(e) => setDatastore(e.target.value)}>
            <option value="">Original datastore</option>
            {stores.map((d) => (
              <option key={d.id} value={d.id}>{`${d.name} · ${Math.round(d.free_gb)} GB free${d.accessible ? '' : ' · inaccessible'}`}</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm mt-3">
          <input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} />
          Overwrite an existing VM with this name
        </label>
      </SimModal>
    </div>
  )
}
