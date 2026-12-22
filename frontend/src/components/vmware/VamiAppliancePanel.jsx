import { useState } from 'react'

/* VAMI — vCenter Server Appliance management: Update (check, stage, install, reboot behind a backup precheck),
   Services (start/stop/restart) and Disks (extend a partition into space added to the appliance VM's disk).
   Every control sends one real operation; refusals from the server are shown inline. */

const SERVICE_LABEL = {
  'vmware-vpxd': 'VMware vCenter Server',
  'vsphere-ui': 'vSphere Client',
  'vmware-sts': 'VMware Security Token Service',
}

export default function VamiAppliancePanel({ vami, vcenter, vcenterVersion, onAction, acting }) {
  const [pending, setPending] = useState(null)
  const [stageProgress, setStageProgress] = useState(0)
  const [backupLocation, setBackupLocation] = useState('')
  const [error, setError] = useState('')

  const guard = async (fn) => {
    setError('')
    try {
      return await fn()
    } catch (e) {
      setError(e?.response?.data?.error || 'Action failed')
      return null
    }
  }

  const check = () => guard(async () => {
    const res = await onAction('vami_check_patches', {}, { silent: true })
    setPending(res?.pending || [])
  })

  const stage = () => guard(async () => {
    await onAction('vami_stage_patches')
    setStageProgress(0)
    for (let i = 0; i < 4; i += 1) {
      const res = await onAction('vami_advance_stage', { step: 25 }, { silent: true })
      setStageProgress(res?.progress ?? (i + 1) * 25)
    }
  })

  const install = () => guard(async () => {
    await onAction('vami_install_patches')
  })

  const reboot = () => guard(async () => {
    await onAction('vami_reboot')
    setPending([])
  })

  const backup = () => guard(async () => {
    await onAction('vami_backup', { location: backupLocation })
  })

  const count = vami?.pending_patches ?? 0
  const stageName = vami?.stage || 'idle'
  const services = Object.entries(vcenter?.services || {})
  const parts = vcenter?.partition_view || []
  const stale = new Set(vcenter?.stale_services || [])

  return (
    <div className="space-y-3" data-testid="vami-panel">
      <div className="vm-panel p-4 flex items-center gap-3">
        <span className={`w-11 h-11 rounded-[11px] flex items-center justify-center text-lg ${count === 0 ? 'bg-[rgba(93,184,93,.12)] text-[#5DB85D]' : 'bg-[rgba(245,166,35,.12)] text-[#F5A623]'}`}>
          {count === 0 ? '✓' : count}
        </span>
        <div className="flex-1">
          <p className="text-sm font-bold text-white m-0">VAMI — vCenter Appliance</p>
          <p className="text-xs text-[#8FA5B8] m-0 mt-1" data-testid="vami-version">
            Version {vami?.version || vcenterVersion || '7.0.3'} · {count} pending update{count !== 1 ? 's' : ''}
            {vami?.reboot_required ? ' · reboot required' : ''}
          </p>
        </div>
        <button type="button" disabled={acting} onClick={check} className="vm-btn vm-btn-blue text-xs py-2 px-4">
          Check Updates
        </button>
      </div>

      {(pending?.length > 0 || count > 0) && (
        <div className="vm-panel">
          <div className="vm-panel-header">Appliance Updates</div>
          <div className="vm-panel-body space-y-3">
            <ul className="text-xs text-[#E8EDF2] space-y-1">
              {(pending?.length ? pending : [`vCenter Server ${vami?.target_version || ''} (update available — check to see details)`]).map((p, i) => (
                <li key={i}>• {p}</li>
              ))}
            </ul>
            {stageName !== 'idle' && (
              <div>
                <p className="text-xs text-[#8FA5B8] mb-1" data-testid="vami-stage">Stage: {stageName} ({stageName === 'staging' ? stageProgress || vami?.stage_progress || 0 : 100}%)</p>
                <div className="vm-usage-bar"><div className="vm-usage-bar-fill" style={{ width: `${stageName === 'staging' ? stageProgress || vami?.stage_progress || 0 : 100}%` }} /></div>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled={acting || ['staging', 'staged', 'installed'].includes(stageName)} onClick={stage} className="vm-btn text-xs">Stage Update</button>
              <button type="button" disabled={acting || stageName !== 'staged'} onClick={install} className="vm-btn vm-btn-green text-xs">Install</button>
              <button type="button" disabled={acting || !vami?.reboot_required} onClick={reboot} className="vm-btn vm-btn-green text-xs">Reboot appliance</button>
            </div>
            <p className="text-[10px] text-[#8fa5b8]">The install pre-check needs a recent file-based backup or a snapshot of the appliance VM.</p>
          </div>
        </div>
      )}

      <div className="vm-panel">
        <div className="vm-panel-header">Backup</div>
        <div className="vm-panel-body">
          <p className="text-xs text-[#8FA5B8] m-0 mb-2">Last backup: {vami?.last_backup || 'never'}</p>
          <div className="grid grid-cols-[1fr_auto] gap-2 items-end">
            <label className="block text-[10px] text-[#8fa5b8]">Backup location
              <input value={backupLocation} onChange={e => setBackupLocation(e.target.value)} placeholder="protocol://server/path" className="vm-input !pl-3 text-xs mt-1" />
            </label>
            <button type="button" disabled={acting} onClick={backup} className="vm-btn text-xs">Back up now</button>
          </div>
        </div>
      </div>

      <div className="vm-panel">
        <div className="vm-panel-header">Services</div>
        <div className="vm-panel-body">
          <table className="vm-table" data-testid="vami-services">
            <thead><tr>{['Service', 'Status', 'Certificate', ''].map(h => <th key={h || 'x'}>{h}</th>)}</tr></thead>
            <tbody>
              {services.map(([name, svc]) => (
                <tr key={name}>
                  <td>{SERVICE_LABEL[name] || name} <span className="text-[#8FA5B8] font-mono">({name})</span></td>
                  <td className={svc.running ? 'text-[#5DB85D] font-semibold' : 'text-[#D9534F] font-semibold'}>{svc.running ? 'Started' : 'Stopped'}</td>
                  <td className={stale.has(name) ? 'text-[#F5A623]' : 'text-[#8FA5B8]'}>{stale.has(name) ? 'Previous certificate' : 'Current'}</td>
                  <td className="whitespace-nowrap">
                    <button type="button" disabled={acting} className="text-[10px] text-[#5b9bf5] hover:underline mr-2"
                      onClick={() => guard(() => onAction('vami_service', { service: name, operation: 'restart' }))}>Restart</button>
                    <button type="button" disabled={acting} className="text-[10px] text-[#5b9bf5] hover:underline mr-2"
                      onClick={() => guard(() => onAction('vami_service', { service: name, operation: 'start' }))}>Start</button>
                    <button type="button" disabled={acting} className="text-[10px] text-[#D9534F] hover:underline"
                      onClick={() => guard(() => onAction('vami_service', { service: name, operation: 'stop' }))}>Stop</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <button type="button" disabled={acting} className="vm-btn text-xs mt-2"
            onClick={() => guard(() => onAction('vami_service', { service: 'all', operation: 'restart' }))}>Restart all services</button>
        </div>
      </div>

      <div className="vm-panel">
        <div className="vm-panel-header">Disks</div>
        <div className="vm-panel-body">
          <table className="vm-table" data-testid="vami-disks">
            <thead><tr>{['Partition', 'Virtual disk', 'Size', 'Used', 'Unallocated', ''].map(h => <th key={h || 'x'}>{h}</th>)}</tr></thead>
            <tbody>
              {parts.map(p => (
                <tr key={p.mount}>
                  <td className="font-mono">{p.mount}</td>
                  <td>{p.disk} ({p.disk_capacity_gb} GB)</td>
                  <td>{p.size_gb} GB</td>
                  <td className={p.used_pct >= 80 ? 'text-[#D9534F] font-semibold' : ''}>{p.used_gb} GB ({p.used_pct}%)</td>
                  <td>{p.unallocated_gb} GB</td>
                  <td>
                    <button type="button" disabled={acting} className="text-[10px] text-[#5b9bf5] hover:underline"
                      onClick={() => guard(() => onAction('vami_extend_disk', { mount: p.mount }))}>Extend</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {error && <p className="text-[11px] text-[#D9534F]" data-testid="vami-error">{error}</p>}
    </div>
  )
}
