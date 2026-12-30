import { useState } from 'react'

const MTU_OPTIONS = [1500, 9000]

function VmkernelRow({ host, vmk, acting, onAction }) {
  const [mtu, setMtu] = useState(String(vmk.mtu))
  return (
    <tr>
      <td>{host.name}</td>
      <td className="font-mono text-[10px]">{vmk.name}</td>
      <td>{vmk.service}</td>
      <td>{vmk.switch}</td>
      <td>
        <select aria-label={`MTU of ${vmk.name} on ${host.name}`} value={mtu} onChange={e => setMtu(e.target.value)} className="vm-input !pl-2 text-[11px] py-0.5">
          {MTU_OPTIONS.map(m => <option key={m} value={m}>{m}</option>)}
          {!MTU_OPTIONS.includes(vmk.mtu) && <option value={vmk.mtu}>{vmk.mtu}</option>}
        </select>
      </td>
      <td>
        <button type="button" disabled={acting || Number(mtu) === vmk.mtu} className="vm-btn text-[10px] py-0.5 px-2"
          onClick={() => onAction('set_vmkernel_mtu', { host_id: host.id, vmk: vmk.name, mtu: parseInt(mtu, 10) })}>
          Set MTU
        </button>
      </td>
    </tr>
  )
}

export default function VmwareDvsEditor({ vswitches, hosts = [], onAction, acting }) {
  const dvsList = (vswitches || []).filter(v => v.type === 'distributed')
  const [selected, setSelected] = useState(dvsList[0]?.name || '')
  const [mtu, setMtu] = useState(String(dvsList[0]?.mtu || 1500))
  const [teaming, setTeaming] = useState(dvsList[0]?.teaming || 'loadbalance_srcmac')
  // Falls back to the first switch once the selected one has been deleted.
  const dvs = dvsList.find(v => v.name === selected) || dvsList[0]
  const vmkHosts = hosts.filter(h => (h.vmks || []).length > 0)

  const save = () => {
    onAction('update_dvs', { dvs_name: dvs.name, mtu: parseInt(mtu, 10), teaming })
  }

  return (
    <div className="vm-panel">
      <div className="vm-panel-header">Distributed switch editor</div>
      <div className="vm-panel-body space-y-3">
        <div>
          <label className="block text-[10px] text-[#8fa5b8] mb-1 uppercase">Distributed switch</label>
          <select aria-label="Distributed switch" value={dvs?.name || ''} onChange={e => { setSelected(e.target.value); const d = dvsList.find(v => v.name === e.target.value); setMtu(String(d?.mtu || 1500)) }} className="vm-input !pl-3 w-full">
            {dvsList.map(v => <option key={v.id} value={v.name}>{v.name}</option>)}
          </select>
        </div>
        {dvs && (
          <>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div><span className="text-[#8fa5b8]">Version</span><p className="text-white m-0">{dvs.version || '7.0.0'}</p></div>
              <div><span className="text-[#8fa5b8]">Ports</span><p className="text-white m-0">{dvs.ports}</p></div>
              <div><span className="text-[#8fa5b8]">Uplinks</span><p className="text-white m-0">{dvs.uplinks?.join(', ')}</p></div>
              <div><span className="text-[#8fa5b8]">Port groups</span><p className="text-white m-0">{dvs.portgroups?.join(', ')}</p></div>
              <div><span className="text-[#8fa5b8]">Current MTU</span><p className="text-white m-0" data-testid="dvs-current-mtu">{dvs.mtu}</p></div>
            </div>
            <div>
              <label htmlFor="dvs-mtu" className="block text-[10px] text-[#8fa5b8] mb-1">MTU</label>
              <select id="dvs-mtu" value={mtu} onChange={e => setMtu(e.target.value)} className="vm-input !pl-3 w-full">
                <option value="1500">1500 (Standard)</option>
                <option value="9000">9000 (Jumbo frames)</option>
              </select>
            </div>
            <div>
              <label className="block text-[10px] text-[#8fa5b8] mb-1">Teaming policy</label>
              <select aria-label="Teaming policy" value={teaming} onChange={e => setTeaming(e.target.value)} className="vm-input !pl-3 w-full">
                <option value="loadbalance_srcmac">Route based on originating virtual port</option>
                <option value="loadbalance_ip">Route based on IP hash</option>
                <option value="failover_explicit">Failover explicit</option>
              </select>
            </div>
            <div className="flex gap-2">
              <button type="button" disabled={acting} onClick={save} className="vm-btn vm-btn-blue text-xs">Apply DVS settings</button>
              <button type="button" disabled={acting} onClick={() => onAction('remove_vswitch', { vswitch_id: dvs.id })} className="vm-btn vm-btn-red text-xs">Delete distributed switch</button>
            </div>
          </>
        )}
        {vmkHosts.length > 0 && (
          <div data-testid="vmk-table">
            <p className="text-[11px] font-semibold text-white mb-2">VMkernel adapters</p>
            <table className="vm-table">
              <thead><tr>{['Host', 'Adapter', 'Service', 'Switch', 'MTU', ''].map(h => <th key={h}>{h}</th>)}</tr></thead>
              <tbody>
                {vmkHosts.flatMap(h => h.vmks.map(k => (
                  <VmkernelRow key={`${h.id}-${k.name}-${k.mtu}`} host={h} vmk={k} acting={acting} onAction={onAction} />
                )))}
              </tbody>
            </table>
            <p className="text-[10px] text-[#8fa5b8] mt-2">
              {vmkHosts.map(h => `${h.name}: vMotion path MTU ${h.vmotion_path_mtu ?? '—'}`).join(' · ')}
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
