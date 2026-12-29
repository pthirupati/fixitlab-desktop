import { useState } from 'react'

/** Network adapters, addresses and system-disk restores of a cloud console's machines. */

const CONTROL = 'border border-slate-400 rounded px-2 py-1 text-sm bg-white text-slate-900'

export default function MachineNetworkActions({ machineKey, machines, snapshotKey, snapshots, restore, attach, detach, detachKey, setIp, busy, onRun }) {
  const [machine, setMachine] = useState('')
  const [snapshot, setSnapshot] = useState('')
  const [nic, setNic] = useState('')
  const [ip, setIpValue] = useState('')
  const chosen = machines.find((m) => m.value === machine) || machines[0]
  if (!chosen) return null
  const target = { [machineKey]: chosen.value }
  const nics = chosen.nics || []

  return (
    <div className="space-y-2 pt-3" data-testid="machine-network-actions">
      <h3 className="text-sm font-semibold">Network interfaces and system disk restore</h3>
      {machines.length > 1 && (
        <select aria-label="Machine" className={CONTROL} value={chosen.value} onChange={(e) => setMachine(e.target.value)}>
          {machines.map((m) => <option key={m.value} value={m.value}>{m.label || m.value}</option>)}
        </select>
      )}
      <p className="text-xs">{nics.length ? nics.map((n) => `${n.name} ${n.ip}`).join(', ') : 'No additional network interfaces.'}</p>
      <div className="flex gap-2 flex-wrap items-center">
        <button type="button" className={CONTROL} disabled={busy} onClick={() => onRun(attach, target)}>Attach network interface</button>
        {nics.length > 0 && (
          <>
            <select aria-label="Network interface" className={CONTROL} value={nic || nics[0].name} onChange={(e) => setNic(e.target.value)}>
              {nics.map((n) => <option key={n.name} value={n.name}>{n.name}</option>)}
            </select>
            <button type="button" className={CONTROL} disabled={busy}
              onClick={() => onRun(detach, { ...target, [detachKey]: nic || nics[0].name })}>Detach</button>
          </>
        )}
      </div>
      {setIp && (
        <div className="flex gap-2 flex-wrap items-center">
          <input aria-label="Static private IP address" className={CONTROL} value={ip} placeholder={chosen.ip || '10.0.0.10'} onChange={(e) => setIpValue(e.target.value)} />
          <button type="button" className={CONTROL} disabled={busy || !ip} onClick={() => onRun(setIp, { ...target, ip })}>Set private IP</button>
        </div>
      )}
      {snapshots.length > 0 && (
        <div className="flex gap-2 flex-wrap items-center">
          <select aria-label="Snapshot" className={CONTROL} value={snapshot || snapshots[0].value} onChange={(e) => setSnapshot(e.target.value)}>
            {snapshots.map((s) => <option key={s.value} value={s.value}>{s.label || s.value}</option>)}
          </select>
          <button type="button" className={CONTROL} disabled={busy}
            onClick={() => onRun(restore, { ...target, [snapshotKey]: snapshot || snapshots[0].value })}>Restore system disk from snapshot</button>
        </div>
      )}
    </div>
  )
}
