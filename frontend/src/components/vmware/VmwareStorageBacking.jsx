/* What backs a datastore on the NetApp array, and how each ESXi host currently sees it.

   Everything shown here is read from the live simulator state (the array's SVM/volume/export/LUN-mapping health is
   re-evaluated on every refresh), so it changes the moment the storage team changes something on the NetApp. */

const STATE_STYLE = {
  ok: { color: '#5DB85D', label: 'Mounted' },
  readonly: { color: '#F5A623', label: 'Read-only' },
  inaccessible: { color: '#D9534F', label: 'Inaccessible' },
}

export function backingTarget(b) {
  if (!b) return ''
  return b.kind === 'nfs' ? `${b.server}:${b.folder}` : b.lun
}

export function StorageBackingPanel({ ds, hosts = [], acting, onAction }) {
  const b = ds?.backing
  if (!b) return null
  const rows = Object.entries(ds.host_status || {})
  const name = (id) => hosts.find(h => h.id === id)?.name || id
  const nfs = b.kind === 'nfs'
  const pm = b.kind === 'powermax'
  return (
    <div className="vm-panel mb-4" data-testid="storage-backing">
      <div className="vm-panel-header">Backing storage ({pm ? 'Dell EMC PowerMax' : 'NetApp'})</div>
      <div className="vm-panel-body space-y-2">
        <div className="vm-info-row"><span className="vm-info-label">Protocol</span><span className="vm-info-value">{nfs ? 'NFS export' : pm ? 'Fibre Channel volume (VMFS)' : 'iSCSI LUN (VMFS)'}</span></div>
        <div className="vm-info-row"><span className="vm-info-label">{nfs ? 'Server : folder' : pm ? 'Array volume' : 'LUN path'}</span><span className="vm-info-value font-mono text-[11px]">{backingTarget(b)}</span></div>
        <div className="vm-info-row"><span className="vm-info-label">{pm ? 'Array' : 'Storage VM'}</span><span className="vm-info-value">{pm ? b.array : b.svm}</span></div>
        {nfs
          ? <div className="vm-info-row"><span className="vm-info-label">Array volume</span><span className="vm-info-value">{b.volume} — capacity follows its size</span></div>
          : <div className="vm-info-row"><span className="vm-info-label">{pm ? 'Volume size on the array' : 'LUN size on the array'}</span><span className="vm-info-value">{ds.lun_size_gb} GB{ds.expandable_gb > 0 ? ` — ${ds.expandable_gb} GB not yet used by the datastore` : ''}</span></div>}
        {!ds.accessible && (
          <div role="alert" className="rounded border border-[#D9534F]/50 bg-[rgba(217,83,79,.12)] px-3 py-2 text-xs text-[#f5a0a0]">
            Inaccessible: {ds.inaccessible_reason}
          </div>
        )}
        {ds.accessible && ds.read_only && (
          <div role="alert" className="rounded border border-[#F5A623]/50 bg-[rgba(245,166,35,.12)] px-3 py-2 text-xs text-[#f5c97a]">
            Read-only: {ds.inaccessible_reason}
          </div>
        )}
        <table className="vm-table">
          <thead><tr><th>Host</th><th>State</th><th>Detail</th></tr></thead>
          <tbody>
            {rows.map(([id, st]) => {
              const s = STATE_STYLE[st.state] || STATE_STYLE.inaccessible
              return (
                <tr key={id}>
                  <td>{name(id)}</td>
                  <td style={{ color: s.color }}>{s.label}</td>
                  <td className="text-[10px] text-[#8FA5B8]">{st.reason || '—'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
        <div className="flex gap-2 pt-1">
          <button type="button" disabled={acting} className="vm-btn text-[11px]" onClick={() => onAction('rescan_storage', {})}>Rescan storage on all hosts</button>
          {!nfs && (
            <button type="button" disabled={acting || !(ds.expandable_gb > 0)} className="vm-btn vm-btn-blue text-[11px]"
              title={ds.expandable_gb > 0 ? '' : 'The hosts see no extra space on the device. Grow it on the array and rescan first.'}
              onClick={() => onAction('expand_datastore', { datastore: ds.name })}>
              Increase datastore capacity{ds.expandable_gb > 0 ? ` (+${ds.expandable_gb} GB)` : ''}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

const BANNER = {
  inaccessible: 'The datastore holding this VM is inaccessible',
  readonly: 'The datastore holding this VM is read-only',
  full: 'The datastore holding this VM is full',
}

export function VmStorageBanner({ vm }) {
  if (!vm?.storage_state) return null
  const bad = vm.storage_state === 'inaccessible' || vm.storage_state === 'full'
  return (
    <div role="alert" className="shrink-0 px-4 py-2 flex items-center gap-2 border-b text-[11px]"
      style={{ borderColor: bad ? 'rgba(217,83,79,.35)' : 'rgba(245,166,35,.35)', background: bad ? 'rgba(217,83,79,.1)' : 'rgba(245,166,35,.1)', color: bad ? '#f5a0a0' : '#f5c97a' }}>
      <span>⚠ {BANNER[vm.storage_state] || BANNER.readonly}: {vm.storage_note}</span>
    </div>
  )
}

export function StorageDeviceRows({ devices = [], hostId }) {
  const mine = devices.filter(d => d.host_id === hostId)
  return mine.map(d => (
    <tr key={d.path}>
      <td className="font-mono text-[10px] text-[#8FA5B8]">{d.naa}</td>
      <td>{d.visible ? 'disk (NetApp LUN)' : 'not discovered — rescan'}</td>
      <td>{d.size_gb} GB</td>
      <td className="text-[#5b9bf5]">{d.datastore || (d.visible ? 'unused' : '—')}</td>
    </tr>
  ))
}
