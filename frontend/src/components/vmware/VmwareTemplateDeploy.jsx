import { useDialogProps } from '../../hooks/useDialogProps'
import { useState } from 'react'

/* Template deployment dialog (placement, guest customization, power on) and the per-disk Grow control of Edit Settings. */

export function GrowDisk({ disk, busy, onGrow }) {
  const [size, setSize] = useState(String(disk.capacity_gb))
  return (
    <span className="flex items-center gap-1">
      <input type="number" min={disk.capacity_gb} value={size} onChange={e => setSize(e.target.value)}
        aria-label={`New size in GB for ${disk.label || disk.id}`} className="vm-input !pl-2 w-16 text-[10px] py-0.5" />
      <button type="button" disabled={busy || parseInt(size, 10) <= disk.capacity_gb}
        onClick={() => onGrow(parseInt(size, 10))} className="vm-btn text-[10px] py-0.5 px-2 disabled:opacity-30">Grow</button>
    </span>
  )
}

export function DeployFromTemplateModal({ templates, hosts, datastores = [], networks = [], onClose, onAction }) {
  const [templateName, setTemplateName] = useState(templates[0]?.name || '')
  const [vmName, setVmName] = useState('')
  const [hostId, setHostId] = useState(hosts.find(h => h.status === 'connected' && !h.maintenance)?.id || '')
  const [dsId, setDsId] = useState('')
  const [netId, setNetId] = useState('')
  const [custHostname, setCustHostname] = useState('')
  const [custIp, setCustIp] = useState('')
  const [powerOn, setPowerOn] = useState(false)
  const [acting, setActing] = useState(false)
  const [error, setError] = useState('')

  const deploy = async () => {
    if (!templateName) { setError('Select a template'); return }
    setActing(true); setError('')
    try {
      await onAction('deploy_from_template', {
        template_name: templateName,
        vm_name: vmName.trim() || undefined,
        host_id: hostId || undefined,
        datastore_id: dsId || undefined,
        network_id: netId || undefined,
        power_on: powerOn,
        ...((custHostname.trim() || custIp.trim()) ? { customization: { hostname: custHostname.trim(), ip: custIp.trim() } } : {}),
      })
      onClose()
    } catch (e) {
      setError(e?.response?.data?.error || 'Deploy failed')
    } finally { setActing(false) }
  }

  const dialog = useDialogProps('Deploy VM from Template', onClose)
  return (
    <div className="vm-modal-overlay">
      <div {...dialog} className="vm-modal w-[420px] max-w-[95vw]">
        <div className="vm-modal-header">
          <span>Deploy VM from Template</span>
          <button type="button" onClick={onClose} aria-label="Close dialog" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center text-[#8fa5b8] hover:text-white">✕</button>
        </div>
        <div className="vm-modal-body space-y-3">
          <div>
            <label className="block text-xs text-[#8fa5b8] mb-1">Template</label>
            <select aria-label="Template" value={templateName} onChange={e => setTemplateName(e.target.value)} className="vm-input !pl-3">
              {templates.map(t => <option key={t.id} value={t.name}>{t.name} ({t.guest_os_version || t.guest_os})</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs text-[#8fa5b8] mb-1">New VM name</label>
            <input aria-label="New VM name" value={vmName} onChange={e => setVmName(e.target.value)} placeholder="virtual machine name" className="vm-input !pl-3" />
          </div>
          <div>
            <label className="block text-xs text-[#8fa5b8] mb-1">Target host</label>
            <select aria-label="Target host" value={hostId} onChange={e => setHostId(e.target.value)} className="vm-input !pl-3">
              {hosts.filter(h => h.status === 'connected' && !h.maintenance).map(h => (
                <option key={h.id} value={h.id}>{h.name}</option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-[#8fa5b8] mb-1">Datastore</label>
              <select aria-label="Datastore" value={dsId} onChange={e => setDsId(e.target.value)} className="vm-input !pl-3">
                <option value="">Same as the template</option>
                {datastores.filter(d => d.accessible).map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs text-[#8fa5b8] mb-1">Network</label>
              <select aria-label="Network" value={netId} onChange={e => setNetId(e.target.value)} className="vm-input !pl-3">
                <option value="">Same as the template</option>
                {networks.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}
              </select>
            </div>
          </div>
          <div>
            <p className="text-[11px] font-bold text-[#8fa5b8] uppercase tracking-wide m-0 mb-1">Guest customization (optional)</p>
            <div className="grid grid-cols-2 gap-3">
              <input value={custHostname} onChange={e => setCustHostname(e.target.value)} placeholder="guest host name" aria-label="Guest host name" className="vm-input !pl-3" />
              <input value={custIp} onChange={e => setCustIp(e.target.value)} placeholder="static IPv4 address" aria-label="Guest IP address" className="vm-input !pl-3" />
            </div>
          </div>
          <label className="flex items-center gap-2 text-xs text-[#E8EDF2]">
            <input type="checkbox" checked={powerOn} onChange={e => setPowerOn(e.target.checked)} />
            Power on after deployment
          </label>
          {error && <p className="text-xs text-[#D9534F]" data-testid="deploy-template-error">{error}</p>}
        </div>
        <div className="vm-modal-footer">
          <button type="button" onClick={onClose} className="vm-btn">Cancel</button>
          <button type="button" disabled={acting || !templateName} onClick={deploy} className="vm-btn vm-btn-blue">
            {acting ? 'Deploying…' : 'Deploy'}
          </button>
        </div>
      </div>
    </div>
  )
}
