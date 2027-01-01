import { useState } from 'react'

const REPLACE = { fan: 'replace_fan', gpu: 'replace_gpu', power: 'replace_power', dimm: 'replace_dimm', disk: 'replace_disk', nic: 'replace_nic' }
const KINDS = [
  ['gpu_overheat', 'GPU overheating'], ['gpu_missing', 'GPU off the bus'], ['gpu_ecc', 'GPU ECC error'], ['gpu_xid', 'GPU Xid error'],
  ['fan', 'Fan'], ['psu', 'Power supply'], ['dimm', 'DIMM'], ['disk', 'Disk'], ['nic', 'Network adapter'], ['link', 'Cable / link'],
]
const NEXT_CHANGE = { draft: ['submit_cab', 'Submit to CAB'], cab: ['cab_approve', 'CAB approve'], approved: ['implement', 'Implement'], implementing: ['verify', 'Verify'], verified: ['close', 'Close'] }
const FIELD = 'rounded border border-slate-600 bg-slate-800 px-2 py-1 text-xs text-slate-100'
const BUTTON = 'rounded border border-slate-500 px-2 py-1 text-[11px] hover:bg-slate-700 disabled:opacity-50'

/** Open hardware faults, the change that covers the repair, and the server console of a floor machine. */
export default function HardwareHealthPanel({ faults = [], servers = [], changes = [], graded = false, busy = false, initialHost = '', onAction, onClose }) {
  const [host, setHost] = useState(initialHost || faults[0]?.host || servers[0]?.hostname || '')
  const [command, setCommand] = useState('dmesg')
  const [log, setLog] = useState('')
  const [error, setError] = useState('')
  const [kind, setKind] = useState('gpu_overheat')
  const [gpu, setGpu] = useState('0')
  const [vendor, setVendor] = useState('nvidia')

  const act = async (action, payload) => {
    setError('')
    const res = await onAction(action, payload)
    if (res && res.ok === false) setError(res.error || 'Refused')
    return res
  }
  const runCommand = async (event) => {
    event.preventDefault()
    const line = command.trim()
    if (!line) return
    const res = await act('hw_shell', { asset_id: host, command: line })
    if (res?.ok) setLog((old) => `${old}${old ? '\n' : ''}${host}# ${line}\n${res.output}`.slice(-20000))
  }
  const covering = changes.filter((c) => `${c.title} ${c.impact}`.toLowerCase().includes(host.toLowerCase()))

  return (
    <section data-testid="dc-hardware" aria-label="Hardware health"
      className="fixed left-3 bottom-12 z-40 max-h-[70vh] w-[min(640px,94vw)] overflow-y-auto rounded-lg border border-slate-700 bg-slate-900/95 p-3 text-slate-200 shadow-xl">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Hardware health</h2>
        <button type="button" onClick={onClose} aria-label="Hide hardware health" className="text-slate-400 hover:text-white">×</button>
      </div>
      {faults.length === 0 && <p className="mt-2 text-xs text-slate-400">No open hardware fault.</p>}
      <ul className="mt-2 grid gap-2">
        {faults.map((f) => (
          <li key={f.id} data-testid={`dc-fault-${f.id}`} className="rounded border border-amber-600/50 p-2 text-xs">
            <div className="font-semibold">{f.host} · {f.title}{f.gpu !== null && f.gpu !== undefined ? ` (GPU ${f.gpu})` : ''}</div>
            <div className="text-slate-400">
              {f.stage}{f.temp_c ? ` · ${f.temp_c} °C` : ''}{f.xid ? ` · Xid ${f.xid}` : ''} · next: {f.next}
            </div>
            <div className="mt-1 flex flex-wrap gap-1">
              <button type="button" className={BUTTON} onClick={() => setHost(f.host)}>Open console</button>
              {REPLACE[f.component] && !f.replaced && (
                <button type="button" className={BUTTON} disabled={busy} onClick={() => act(REPLACE[f.component], { asset_id: f.host })}>Replace {f.component}</button>
              )}
              <button type="button" className={BUTTON} disabled={busy} onClick={() => act('bmc_power', { asset_id: f.host, mode: 'cycle' })}>BMC power cycle</button>
            </div>
          </li>
        ))}
      </ul>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <label className="text-xs" htmlFor="dc-hw-host">Server</label>
        <select id="dc-hw-host" className={FIELD} value={host} onChange={(e) => setHost(e.target.value)}>
          {servers.map((s) => <option key={s.id} value={s.hostname}>{s.hostname}</option>)}
        </select>
        <button type="button" className={BUTTON} disabled={busy || !host}
          onClick={() => act('change_ops', { op: 'create', title: `Repair ${host}`, impact: `${host} drained for the repair` })}>
          Raise change
        </button>
      </div>
      <ul className="mt-1 grid gap-1">
        {covering.map((c) => (
          <li key={c.id} className="flex items-center gap-2 text-[11px]">
            <span>{c.id} · {c.title} · {c.status}</span>
            {NEXT_CHANGE[c.status] && (
              <button type="button" className={BUTTON} disabled={busy} onClick={() => act('change_ops', { op: NEXT_CHANGE[c.status][0], change_id: c.id })}>
                {NEXT_CHANGE[c.status][1]}
              </button>
            )}
          </li>
        ))}
      </ul>

      {error && <p role="alert" className="mt-2 text-xs text-red-300">{error}</p>}
      {log && <pre data-testid="dc-hw-output" className="mt-2 max-h-56 overflow-auto rounded bg-black p-2 text-[11px] text-emerald-200">{log}</pre>}
      <form className="mt-2 flex gap-2" onSubmit={runCommand}>
        <input aria-label={`Command on ${host}`} className={`${FIELD} flex-1 font-mono`} value={command} onChange={(e) => setCommand(e.target.value)} />
        <button type="submit" className={BUTTON} disabled={busy || !host}>Run</button>
      </form>
      <p className="mt-1 text-[10px] text-slate-500">nvidia-smi, dcgmi, amd-smi, rocm-smi, lspci, dmesg, ipmitool, esxcli, reboot. Modelled output.</p>

      {!graded && (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-700 pt-2">
          <select aria-label="Fault to raise" className={FIELD} value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          {kind.startsWith('gpu_') && (
            <>
              <select aria-label="GPU index" className={FIELD} value={gpu} onChange={(e) => setGpu(e.target.value)}>
                {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => <option key={i} value={i}>GPU {i}</option>)}
              </select>
              <select aria-label="GPU vendor" className={FIELD} value={vendor} onChange={(e) => setVendor(e.target.value)}>
                <option value="nvidia">NVIDIA</option>
                <option value="amd">AMD</option>
              </select>
            </>
          )}
          <button type="button" className={BUTTON} disabled={busy || !host}
            onClick={() => act('raise_hw_fault', { asset_id: host, kind, ...(kind.startsWith('gpu_') ? { gpu: Number(gpu), vendor } : {}) })}>
            Raise fault on {host}
          </button>
        </div>
      )}
    </section>
  )
}
