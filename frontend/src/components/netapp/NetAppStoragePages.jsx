import { useState } from 'react'
import { Plus, AlertTriangle, Maximize2, ArrowRightLeft, PenLine, Settings2, Power, ServerCrash, Plug } from 'lucide-react'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { netappApi } from '../../api/netapp'
import { VmwareConnections } from './NetAppVmwarePages'

/* Storage, protection and HA pages for the simulated ONTAP cluster. Every control calls an engine
   action; the backend decides the result. Controls labelled "Simulator" stand in for physical events
   (cable pull, node halt) or the passage of time and are not ONTAP features. */

const ACCENT = '#0f6d5c'
const inputCls = 'w-full mt-1 border rounded px-2 py-1.5 text-sm'
const Field = ({ label, children }) => <label className="block text-sm mt-3 first:mt-0">{label}{children}</label>

function Bar({ pct, tone }) {
  const color = tone === 'error' ? '#dc2626' : tone === 'warning' ? '#d97706' : ACCENT
  return (
    <div className="h-1.5 rounded bg-slate-200 overflow-hidden">
      <div className="h-full rounded" style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }} />
    </div>
  )
}

function Header({ title, children }) {
  return (
    <div className="flex justify-between items-center flex-wrap gap-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="flex gap-2 flex-wrap">{children}</div>
    </div>
  )
}

const Footer = ({ onCancel, onOk, okLabel, disabled, cancelLabel = 'Cancel' }) => (
  <>
    <button type="button" className="text-sm px-3" onClick={onCancel}>{cancelLabel}</button>
    <button type="button" className="na-btn-primary" disabled={disabled} onClick={onOk}>{okLabel}</button>
  </>
)

// ── Volumes ────────────────────────────────────────────────────────────────

function Volumes({ st, busy, run, sessionId }) {
  const [create, setCreate] = useState(false)
  const [cName, setCName] = useState('vol_new')
  const [cSvm, setCSvm] = useState('svm-prod')
  const [cAggr, setCAggr] = useState('aggr1')
  const [cSize, setCSize] = useState(50)
  const [cProv, setCProv] = useState('volume')
  const [cType, setCType] = useState('rw')
  const [resize, setResize] = useState(null)
  const [rSize, setRSize] = useState(200)
  const [write, setWrite] = useState(null)
  const [wGb, setWGb] = useState(10)
  const [wQtree, setWQtree] = useState('')
  const [wUser, setWUser] = useState('')
  const [settings, setSettings] = useState(null)
  const [sGuar, setSGuar] = useState('volume')
  const [sAuto, setSAuto] = useState('off')
  const [sMax, setSMax] = useState('')
  const [sPolicy, setSPolicy] = useState('default')
  const [sReserve, setSReserve] = useState(5)
  const [sEff, setSEff] = useState(false)
  const [sAuto2, setSAuto2] = useState(false)
  const [sCommit, setSCommit] = useState('try')
  const [move, setMove] = useState(null)
  const [mAggr, setMAggr] = useState('')
  const broken = st.broken || {}
  const perf = st.performance?.volumes || {}
  const aggrs = st.aggregates || []
  const volWriteTarget = write ? (st.volumes || []).find((v) => v.name === write) : null

  const openSettings = (v) => {
    setSettings(v.name); setSGuar(v.guarantee || 'volume'); setSAuto(v.autosize?.mode || 'off')
    setSMax(v.autosize?.max_gb ?? ''); setSPolicy(v.snapshot_policy || 'default'); setSReserve(v.snapshot_reserve_pct ?? 5)
    setSEff(Boolean(v.efficiency?.dedupe || v.efficiency?.compression))
    setSAuto2(Boolean(v.autodelete?.enabled)); setSCommit(v.autodelete?.commitment || 'try')
  }
  const act = (fn, msg) => (e) => { e.stopPropagation(); run(fn, msg) }

  return (
    <div className="space-y-3">
      <Header title="Volumes">
        <button type="button" className="na-btn-primary" onClick={() => setCreate(true)}><Plus size={14} /> Create volume</button>
      </Header>
      {broken.volume_near_full && (
        <div className="na-panel text-sm text-amber-800 bg-amber-50 border border-amber-200 px-3 py-2 rounded flex items-center gap-2">
          <AlertTriangle size={14} /> <strong>{broken.volume_near_full}</strong> is nearly full — resize before it runs out of space.
        </div>
      )}
      <SimDataTable columns={[
        { key: 'name', label: 'Volume', sortable: true },
        { key: 'svm', label: 'SVM', sortable: true },
        { key: 'aggregate', label: 'Aggregate', sortable: true },
        { key: 'prov', label: 'Provisioning', render: (r) => (
          <span className="text-xs">{(r.guarantee || 'volume') === 'none' ? 'Thin' : 'Thick'}{r.autosize?.mode && r.autosize.mode !== 'off' ? ` · autosize ≤ ${r.autosize.max_gb} GB` : ''}{r.clone_of ? ` · clone of ${r.clone_of}` : ''}</span>
        ) },
        { key: 'policy', label: 'Export policy', render: (r) => r.policy || 'default' },
        { key: 'protection', label: 'Protection', render: (r) => (
          <span className="text-xs">
            {r.data_state === 'encrypted' ? <strong className="text-red-700">Encrypted data</strong> : 'Clean'}
            {r.arp && r.arp !== 'disabled' ? ` · ARP ${String(r.arp).replace('_', '-')}` : ''}
            {r.efficiency_saved_gb ? ` · saved ${r.efficiency_saved_gb} GB` : ''}
          </span>
        ) },
        { key: 'consumers', label: 'Used by', render: (r) => (r.consumers || []).map((c) => <div key={c} className="text-[11px] text-slate-600">{c}</div>) },
        { key: 'qos', label: 'QoS / IOPS', render: (r) => `${r.qos_policy || '—'} / ${perf[r.name]?.iops ?? 0}` },
        { key: 'used', label: 'Used', render: (r) => {
          const pct = Math.round(((r.used_gb || 0) / (r.size_gb || 1)) * 100)
          return (
            <div className="w-28">
              <Bar pct={pct} tone={pct > 85 ? 'error' : 'ok'} />
              <div className="text-[10px] text-slate-500 mt-0.5">{r.used_gb} / {r.size_gb} GB ({pct}%)</div>
            </div>
          )
        } },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={r.state === 'online' ? 'success' : 'error'} label={r.state} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap max-w-[330px]">
            <button type="button" className="na-btn-sm" onClick={(e) => { e.stopPropagation(); setResize(r.name); setRSize(Math.round(r.size_gb * 2)) }}><Maximize2 size={11} /> Resize</button>
            <button type="button" className="na-btn-sm" onClick={act(() => netappApi.takeSnapshot(sessionId, r.name), 'Snapshot created')}>Snap</button>
            {String(r.state).toLowerCase() === 'online' ? (
              <button type="button" className="na-btn-sm na-btn-outline" onClick={act(() => netappApi.offlineVolume(sessionId, r.name), 'Volume offline')}>Offline</button>
            ) : (
              <>
                <button type="button" className="na-btn-sm" onClick={act(() => netappApi.onlineVolume(sessionId, r.name), 'Volume online')}>Online</button>
                <button type="button" className="na-btn-sm na-btn-outline" onClick={act(() => netappApi.deleteVolume(sessionId, r.name), 'Volume deleted')}>Delete</button>
              </>
            )}
            <button type="button" className="na-btn-sm na-btn-outline" title="Mount this volume from client app01"
              onClick={act(() => netappApi.testMount(sessionId, r.name), 'Mount succeeded')}>Test mount</button>
            <button type="button" className="na-btn-sm na-btn-outline" title="Simulator: write data as a client application"
              onClick={(e) => { e.stopPropagation(); setWrite(r.name); setWQtree(''); setWUser('') }}><PenLine size={11} /> Write data</button>
            <button type="button" className="na-btn-sm na-btn-outline" onClick={(e) => { e.stopPropagation(); openSettings(r) }}><Settings2 size={11} /> Settings</button>
            {(r.efficiency?.dedupe || r.efficiency?.compression) && !r.efficiency_saved_gb && (
              <button type="button" className="na-btn-sm na-btn-outline" title="Run a storage-efficiency scan on existing data"
                onClick={act(() => netappApi.action(sessionId, 'efficiency_start', { volume: r.name }), 'Efficiency scan finished')}>Run efficiency</button>
            )}
            <button type="button" className="na-btn-sm na-btn-outline" onClick={(e) => { e.stopPropagation(); setMove(r.name); setMAggr(aggrs.find((a) => a.name !== r.aggregate)?.name || '') }}><ArrowRightLeft size={11} /> Move</button>
          </div>
        ) },
      ]} rows={(st.volumes || []).map((v) => ({ ...v, id: v.name }))} searchKeys={['name', 'svm', 'aggregate']} />

      <SimModal shellClass="na-shell" open={create} onClose={() => setCreate(false)} title="Create volume"
        footer={<Footer onCancel={() => setCreate(false)} okLabel="Create" disabled={busy} onOk={() => {
          run(() => netappApi.action(sessionId, 'create_volume', { name: cName, svm: cSvm, aggregate: cAggr, size_gb: cSize, guarantee: cProv, type: cType }), 'Volume created')
          setCreate(false)
        }} />}>
        <Field label="Volume name"><input aria-label="Volume name" className={inputCls} value={cName} onChange={(e) => setCName(e.target.value)} /></Field>
        <Field label="Storage VM">
          <select aria-label="Storage VM" className={inputCls} value={cSvm} onChange={(e) => setCSvm(e.target.value)}>{(st.svms || []).map((s) => <option key={s.name}>{s.name}</option>)}</select>
        </Field>
        <Field label="Aggregate">
          <select aria-label="Aggregate" className={inputCls} value={cAggr} onChange={(e) => setCAggr(e.target.value)}>{aggrs.map((a) => <option key={a.name}>{a.name}</option>)}</select>
        </Field>
        <Field label="Size (GB)"><input aria-label="Size (GB)" type="number" className={inputCls} value={cSize} onChange={(e) => setCSize(Number(e.target.value))} /></Field>
        <Field label="Space guarantee">
          <select aria-label="Space guarantee" className={inputCls} value={cProv} onChange={(e) => setCProv(e.target.value)}>
            <option value="volume">volume (thick — reserves space)</option><option value="none">none (thin — uses space as written)</option>
          </select>
        </Field>
        <Field label="Type">
          <select aria-label="Volume type" className={inputCls} value={cType} onChange={(e) => setCType(e.target.value)}>
            <option value="rw">rw</option><option value="dp">dp (SnapMirror destination)</option>
          </select>
        </Field>
      </SimModal>

      <SimModal shellClass="na-shell" open={!!resize} onClose={() => setResize(null)} title={`Resize volume — ${resize || ''}`}
        footer={<Footer onCancel={() => setResize(null)} okLabel="Resize" disabled={busy} onOk={() => { run(() => netappApi.resizeVolume(sessionId, resize, rSize), 'Volume resized'); setResize(null) }} />}>
        <Field label="New size (GB)"><input aria-label="New size (GB)" type="number" className={inputCls} value={rSize} onChange={(e) => setRSize(Number(e.target.value))} /></Field>
      </SimModal>

      <SimModal shellClass="na-shell" open={!!write} onClose={() => setWrite(null)} title={`Write data (simulated client) — ${write || ''}`}
        footer={<Footer onCancel={() => setWrite(null)} cancelLabel="Close" okLabel="Write" disabled={busy} onOk={() => {
          run(() => netappApi.action(sessionId, 'simulate_write', { volume: write, qtree: wQtree, gb: wGb, user: wUser.trim() }), 'Write completed')
        }} />}>
        <Field label="Data to write (GB)"><input aria-label="Data to write (GB)" type="number" className={inputCls} value={wGb} onChange={(e) => setWGb(Number(e.target.value))} /></Field>
        <Field label="Qtree (optional)">
          <select aria-label="Qtree" className={inputCls} value={wQtree} onChange={(e) => setWQtree(e.target.value)}>
            <option value="">(volume root)</option>
            {(st.qtrees || []).filter((q) => q.volume === write).map((q) => <option key={q.name}>{q.name}</option>)}
          </select>
        </Field>
        <Field label="As user (optional, for user quotas)"><input aria-label="As user" className={inputCls} placeholder="bob" value={wUser} onChange={(e) => setWUser(e.target.value)} /></Field>
        {volWriteTarget && <p className="text-[11px] text-slate-500 mt-2">{volWriteTarget.name}: {volWriteTarget.used_gb} / {volWriteTarget.size_gb} GB used. Simulator control — stands in for an application writing to the volume.</p>}
        {(st.write_tests || []).slice(0, 3).map((t, i) => (
          <p key={i} className={`text-xs mt-1 ${t.ok ? 'text-emerald-700' : 'text-red-700'}`}>{t.message}</p>
        ))}
      </SimModal>

      <SimModal shellClass="na-shell" open={!!settings} onClose={() => setSettings(null)} title={`Volume settings — ${settings || ''}`}
        footer={<Footer onCancel={() => setSettings(null)} okLabel="Save" disabled={busy} onOk={() => {
          run(async () => {
            const auto = await netappApi.action(sessionId, 'modify_autodelete', { volume: settings, enabled: sAuto2, commitment: sCommit })
            if (auto?.ok === false) return auto
            return netappApi.action(sessionId, 'modify_volume', {
              name: settings, guarantee: sGuar, autosize_mode: sAuto, autosize_max_gb: sMax === '' ? null : Number(sMax),
              snapshot_policy: sPolicy, snapshot_reserve_pct: sReserve, efficiency: sEff,
            })
          }, 'Volume settings saved')
          setSettings(null)
        }} />}>
        <Field label="Space guarantee">
          <select aria-label="Settings space guarantee" className={inputCls} value={sGuar} onChange={(e) => setSGuar(e.target.value)}>
            <option value="volume">volume (thick)</option><option value="none">none (thin)</option>
          </select>
        </Field>
        <Field label="Autosize mode">
          <select aria-label="Autosize mode" className={inputCls} value={sAuto} onChange={(e) => setSAuto(e.target.value)}>
            <option value="off">off</option><option value="grow">grow</option><option value="grow_shrink">grow_shrink</option>
          </select>
        </Field>
        <Field label="Autosize maximum (GB)"><input aria-label="Autosize maximum (GB)" type="number" className={inputCls} value={sMax} onChange={(e) => setSMax(e.target.value)} /></Field>
        <Field label="Snapshot policy">
          <select aria-label="Snapshot policy" className={inputCls} value={sPolicy} onChange={(e) => setSPolicy(e.target.value)}>
            {(st.snapshot_policies || []).map((p) => <option key={p.name}>{p.name}</option>)}
          </select>
        </Field>
        <Field label="Snapshot reserve (%)"><input aria-label="Snapshot reserve (%)" type="number" className={inputCls} value={sReserve} onChange={(e) => setSReserve(Number(e.target.value))} /></Field>
        <label className="flex items-center gap-2 text-sm mt-3"><input type="checkbox" aria-label="Snapshot autodelete" checked={sAuto2} onChange={(e) => setSAuto2(e.target.checked)} /> Snapshot autodelete when the volume runs out of space</label>
        <Field label="Autodelete commitment">
          <select aria-label="Autodelete commitment" className={inputCls} value={sCommit} onChange={(e) => setSCommit(e.target.value)}>
            <option value="try">try (keep snapshots in use, e.g. SnapMirror base)</option><option value="disrupt">disrupt (may delete snapshots in use)</option>
          </select>
        </Field>
        <label className="flex items-center gap-2 text-sm mt-3"><input type="checkbox" aria-label="Storage efficiency" checked={sEff} onChange={(e) => setSEff(e.target.checked)} /> Storage efficiency (deduplication and compression)</label>
      </SimModal>

      <SimModal shellClass="na-shell" open={!!move} onClose={() => setMove(null)} title={`Move volume — ${move || ''}`}
        footer={<Footer onCancel={() => setMove(null)} okLabel="Move" disabled={busy || !mAggr} onOk={() => { run(() => netappApi.action(sessionId, 'move_volume', { name: move, aggregate: mAggr }), 'Volume moved'); setMove(null) }} />}>
        <Field label="Destination aggregate">
          <select aria-label="Destination aggregate" className={inputCls} value={mAggr} onChange={(e) => setMAggr(e.target.value)}>
            {aggrs.map((a) => <option key={a.name} value={a.name}>{a.name} ({Math.max(0, a.size_gb - a.used_gb)} GB free)</option>)}
          </select>
        </Field>
        <p className="text-[11px] text-slate-500 mt-2">Non-disruptive: LUN maps, exports and shares are unchanged.</p>
      </SimModal>
    </div>
  )
}

// ── Aggregates (Tiers) ─────────────────────────────────────────────────────

function Aggregates({ st, busy, run, sessionId }) {
  const [addFor, setAddFor] = useState(null)
  const [count, setCount] = useState(2)
  const [create, setCreate] = useState(false)
  const [name, setName] = useState('aggr3')
  const [node, setNode] = useState('node-01')
  const [disks, setDisks] = useState(5)
  const [raid, setRaid] = useState('raid_dp')
  const spares = (n) => (st.disks || []).filter((d) => d.node === n && d.container === 'spare').length
  const failed = (n) => (st.disks || []).filter((d) => d.node === n && d.container === 'failed').length
  return (
    <div className="space-y-3">
      <Header title="Tiers (aggregates)">
        <button type="button" className="na-btn-primary" onClick={() => setCreate(true)}><Plus size={14} /> Add local tier</button>
      </Header>
      <div className="flex gap-3 flex-wrap text-xs text-slate-600">
        {(st.nodes || []).map((n) => (
          <span key={n.name} className="na-panel px-3 py-1.5">{n.name}: <strong>{spares(n.name)}</strong> spare disk(s){failed(n.name) ? `, ${failed(n.name)} failed` : ''}</span>
        ))}
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'node', label: 'Node', sortable: true },
        { key: 'raid', label: 'RAID' },
        { key: 'disks', label: 'Disks', render: (r) => (st.disks || []).filter((d) => d.container === r.name).length },
        { key: 'used', label: 'Used', render: (r) => {
          const pct = r.size_gb ? Math.round((r.used_gb / r.size_gb) * 100) : 0
          return <div className="w-36"><Bar pct={pct} tone={pct >= 90 ? 'warning' : 'ok'} /><div className="text-[10px] text-slate-500 mt-0.5">{r.used_gb} / {r.size_gb} GB ({pct}%)</div></div>
        } },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={r.state === 'online' ? 'success' : 'error'} label={r.state} /> },
        { key: 'commit', label: 'Provisioned', render: (r) => {
          const prov = (st.volumes || []).filter((v) => v.aggregate === r.name).reduce((a, v) => a + Number(v.size_gb || 0), 0)
          const pct = r.size_gb ? Math.round((prov / r.size_gb) * 100) : 0
          return <span className={`text-xs ${pct > 120 ? 'text-red-700 font-semibold' : ''}`} data-testid={`na-commit-${r.name}`}>{prov} GB ({pct}%)</span>
        } },
        { key: 'raid_status', label: 'RAID status', render: (r) => (
          <SimStatusBadge status={r.raid_status === 'normal' || !r.raid_status ? 'success' : r.raid_status === 'reconstructing' ? 'warning' : 'error'}
            label={r.raid_status === 'reconstructing' ? `reconstructing (${r.reconstruct_remaining_h}h)` : (r.raid_status || 'normal')} />
        ) },
        { key: 'actions', label: 'Actions', render: (r) => (
          <button type="button" className="na-btn-sm" disabled={busy} onClick={() => { setAddFor(r.name); setCount(Math.min(2, spares(r.node)) || 1) }}>Add disks</button>
        ) },
      ]} rows={(st.aggregates || []).map((a) => ({ ...a, id: a.name }))} searchKeys={['name', 'node']} />
      <p className="text-[11px] text-slate-500">Used is what the tier has allocated, including snapshot and metadata space that is not shown per volume; Provisioned is the sum of the volume sizes placed on it, so the two need not match.</p>
      <SimModal shellClass="na-shell" open={!!addFor} onClose={() => setAddFor(null)} title={`Add disks — ${addFor || ''}`}
        footer={<Footer onCancel={() => setAddFor(null)} okLabel="Add" disabled={busy} onOk={() => { run(() => netappApi.action(sessionId, 'add_disks', { aggregate: addFor, count }), 'Disks added'); setAddFor(null) }} />}>
        <Field label="Number of disks"><input aria-label="Number of disks" type="number" className={inputCls} value={count} onChange={(e) => setCount(Number(e.target.value))} /></Field>
        <p className="text-[11px] text-slate-500 mt-2">Each disk adds 625 GB usable. Uses spare disks on the aggregate&apos;s owning node.</p>
      </SimModal>
      <SimModal shellClass="na-shell" open={create} onClose={() => setCreate(false)} title="Add local tier"
        footer={<Footer onCancel={() => setCreate(false)} okLabel="Create" disabled={busy || !name.trim()} onOk={() => {
          run(() => netappApi.action(sessionId, 'create_aggregate', { name: name.trim(), node, disks, raid_type: raid }), 'Aggregate created'); setCreate(false)
        }} />}>
        <Field label="Name"><input aria-label="Aggregate name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Home node">
          <select aria-label="Home node" className={inputCls} value={node} onChange={(e) => setNode(e.target.value)}>{(st.nodes || []).map((n) => <option key={n.name}>{n.name}</option>)}</select>
        </Field>
        <Field label="Disks"><input aria-label="Disk count" type="number" className={inputCls} value={disks} onChange={(e) => setDisks(Number(e.target.value))} /></Field>
        <Field label="RAID type">
          <select aria-label="RAID type" className={inputCls} value={raid} onChange={(e) => setRaid(e.target.value)}><option>raid_dp</option><option>raid_tec</option><option>raid4</option></select>
        </Field>
      </SimModal>
    </div>
  )
}

// ── Snapshots + policies + simulated time ──────────────────────────────────

function Snapshots({ st, busy, run, sessionId }) {
  const [restoreFor, setRestoreFor] = useState(null)
  const [policyOpen, setPolicyOpen] = useState(false)
  const [pName, setPName] = useState('')
  const [pSched, setPSched] = useState('daily')
  const [pCount, setPCount] = useState(7)
  const [hours, setHours] = useState(24)
  return (
    <div className="space-y-3">
      <Header title="Snapshots">
        <button type="button" className="na-btn-primary" onClick={() => setPolicyOpen(true)}><Plus size={14} /> Add snapshot policy</button>
      </Header>
      <div className="na-panel p-3 flex items-end gap-3 flex-wrap">
        <div className="text-sm">
          <div className="font-semibold">Simulated time</div>
          <div className="text-xs text-slate-600" data-testid="na-sim-hours">{st.sim_hours || 0} hour(s) elapsed. Snapshot policies only run when time advances.</div>
        </div>
        <label className="text-xs">Advance by (hours)
          <input aria-label="Advance by (hours)" type="number" className="border rounded px-2 py-1 ml-2 w-24 text-sm" value={hours} onChange={(e) => setHours(Number(e.target.value))} />
        </label>
        <button type="button" className="na-btn-sm" disabled={busy} onClick={() => run(() => netappApi.action(sessionId, 'advance_time', { hours }), 'Time advanced')}>Advance time</button>
        <span className="text-[11px] text-slate-500">Simulator control, not an ONTAP feature.</span>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Snapshot policy' },
        { key: 'schedules', label: 'Schedules (name: copies kept)', render: (r) => r.schedules.map((s) => `${s.name}: ${s.count}`).join(', ') || '—' },
        { key: 'volumes', label: 'Volumes', render: (r) => (st.volumes || []).filter((v) => v.snapshot_policy === r.name).map((v) => v.name).join(', ') || '—' },
      ]} rows={(st.snapshot_policies || []).map((p) => ({ ...p, id: p.name }))} />
      <h3 className="font-semibold text-sm pt-2">Snapshot copies</h3>
      <SimDataTable columns={[
        { key: 'name', label: 'Snapshot', sortable: true },
        { key: 'volume', label: 'Volume', sortable: true },
        { key: 'schedule', label: 'Created by', render: (r) => r.schedule || 'manual' },
        { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
        { key: 'created', label: 'Created', sortable: true },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1">
            <button type="button" className="na-btn-sm" disabled={busy} aria-label={`Restore ${r.name}`}
              onClick={(e) => { e.stopPropagation(); setRestoreFor(r) }}>Restore</button>
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Delete ${r.name}`}
              onClick={(e) => { e.stopPropagation(); run(() => netappApi.deleteSnapshot(sessionId, r.volume, r.name), 'Snapshot deleted') }}>Delete</button>
          </div>
        ) },
      ]} rows={(st.snapshots || []).map((s) => ({ ...s, id: `${s.volume}/${s.name}` }))} searchKeys={['name', 'volume']} />
      <SimModal shellClass="na-shell" open={!!restoreFor} onClose={() => setRestoreFor(null)} title={`Restore volume from snapshot — ${restoreFor?.volume || ''}`}
        footer={<Footer onCancel={() => setRestoreFor(null)} okLabel="Restore volume" disabled={busy} onOk={() => {
          run(() => netappApi.action(sessionId, 'restore_snapshot', { volume: restoreFor.volume, name: restoreFor.name }), 'Volume restored'); setRestoreFor(null)
        }} />}>
        <p className="text-sm">Restore <strong>{restoreFor?.volume}</strong> to <strong>{restoreFor?.name}</strong>?</p>
        <p className="text-xs text-amber-800 mt-2">This reverts the active file system and permanently deletes every newer snapshot of the volume.</p>
      </SimModal>
      <SimModal shellClass="na-shell" open={policyOpen} onClose={() => setPolicyOpen(false)} title="Add snapshot policy"
        footer={<Footer onCancel={() => setPolicyOpen(false)} okLabel="Add" disabled={busy || !pName.trim()} onOk={() => {
          run(() => netappApi.action(sessionId, 'create_snapshot_policy', { name: pName.trim(), schedules: [{ name: pSched, count: pCount }] }), 'Policy created')
          setPolicyOpen(false); setPName('')
        }} />}>
        <Field label="Policy name"><input aria-label="Snapshot policy name" className={inputCls} value={pName} onChange={(e) => setPName(e.target.value)} /></Field>
        <Field label="Schedule">
          <select aria-label="Schedule" className={inputCls} value={pSched} onChange={(e) => setPSched(e.target.value)}><option>hourly</option><option>daily</option><option>weekly</option></select>
        </Field>
        <Field label="Copies to keep"><input aria-label="Copies to keep" type="number" className={inputCls} value={pCount} onChange={(e) => setPCount(Number(e.target.value))} /></Field>
      </SimModal>
    </div>
  )
}

// ── Qtrees and quotas ──────────────────────────────────────────────────────

function Quotas({ st, busy, run, sessionId }) {
  const [uOpen, setUOpen] = useState(false)
  const [uVol, setUVol] = useState('')
  const [uTarget, setUTarget] = useState('')
  const [uLimit, setULimit] = useState(10)
  const [qOpen, setQOpen] = useState(false)
  const [qVol, setQVol] = useState('')
  const [qName, setQName] = useState('')
  const [limitFor, setLimitFor] = useState(null)
  const [limit, setLimit] = useState(20)
  const volumes = st.volumes || []
  const ruleFor = (q) => (st.quotas || []).find((r) => r.volume === q.volume && r.qtree === q.name)
  return (
    <div className="space-y-3">
      <Header title="Qtrees & quotas">
        <button type="button" className="na-btn-primary" onClick={() => { setUOpen(true); setUVol(volumes[0]?.name || '') }}><Plus size={14} /> Add user rule</button>
        <button type="button" className="na-btn-primary" onClick={() => { setQOpen(true); setQVol(volumes[0]?.name || '') }}><Plus size={14} /> Add qtree</button>
      </Header>
      <div className="na-panel p-3">
        <h3 className="font-semibold text-sm mb-2">Quota state per volume</h3>
        <div className="flex gap-3 flex-wrap">
          {volumes.filter((v) => v.type !== 'dp').map((v) => (
            <span key={v.name} className="text-xs flex items-center gap-2">{v.name}: <strong>{v.quota || 'off'}</strong>
              <button type="button" className="na-btn-sm na-btn-outline" aria-label={`Turn quotas ${v.quota === 'on' ? 'off' : 'on'} for ${v.name}`} disabled={busy}
                onClick={() => run(() => netappApi.action(sessionId, v.quota === 'on' ? 'quota_off' : 'quota_on', { volume: v.name }), 'Quota state changed')}>
                Turn {v.quota === 'on' ? 'off' : 'on'}
              </button>
            </span>
          ))}
        </div>
      </div>
      <SimDataTable emptyMessage="No qtrees." columns={[
        { key: 'name', label: 'Qtree', sortable: true }, { key: 'volume', label: 'Volume', sortable: true },
        { key: 'security_style', label: 'Security style' },
        { key: 'used', label: 'Used', render: (q) => `${q.used_gb ?? 0} GB` },
        { key: 'limit', label: 'Hard limit', render: (q) => (ruleFor(q) ? `${ruleFor(q).limit_gb} GB` : 'none') },
        { key: 'actions', label: 'Actions', render: (q) => (
          <div className="flex gap-1">
            <button type="button" className="na-btn-sm" onClick={() => { setLimitFor(q); setLimit(ruleFor(q)?.limit_gb ?? 20) }}>Set limit</button>
            {ruleFor(q) && (
              <button type="button" className="na-btn-sm na-btn-outline" disabled={busy}
                onClick={() => run(() => netappApi.action(sessionId, 'delete_quota', { volume: q.volume, qtree: q.name }), 'Quota rule deleted')}>Delete rule</button>
            )}
          </div>
        ) },
      ]} rows={(st.qtrees || []).map((q) => ({ ...q, id: `${q.volume}/${q.name}` }))} searchKeys={['name', 'volume']} />
      <h3 className="font-semibold text-sm pt-2">User &amp; default quota rules</h3>
      <SimDataTable emptyMessage="No user quota rules." columns={[
        { key: 'volume', label: 'Volume' },
        { key: 'target', label: 'User', render: (r) => (r.target === '*' ? '* (default for all users)' : r.target) },
        { key: 'limit_gb', label: 'Hard limit', render: (r) => `${r.limit_gb} GB` },
        { key: 'actions', label: 'Actions', render: (r) => (
          <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Delete user rule ${r.target} on ${r.volume}`}
            onClick={() => run(() => netappApi.action(sessionId, 'delete_quota', { volume: r.volume, type: 'user', target: r.target }), 'User rule deleted')}>Delete</button>
        ) },
      ]} rows={(st.quotas || []).filter((q) => q.type === 'user').map((q) => ({ ...q, id: `${q.volume}/${q.target}` }))} />
      <SimModal shellClass="na-shell" open={uOpen} onClose={() => setUOpen(false)} title="Add user quota rule"
        footer={<Footer onCancel={() => setUOpen(false)} okLabel="Save" disabled={busy || !uTarget.trim()} onOk={() => {
          run(() => netappApi.action(sessionId, 'set_quota', { volume: uVol, type: 'user', target: uTarget.trim(), limit_gb: uLimit }), 'User rule saved'); setUOpen(false); setUTarget('')
        }} />}>
        <Field label="Volume">
          <select aria-label="User rule volume" className={inputCls} value={uVol} onChange={(e) => setUVol(e.target.value)}>{volumes.map((v) => <option key={v.name}>{v.name}</option>)}</select>
        </Field>
        <Field label="User (use * for the default rule)"><input aria-label="User rule target" className={inputCls} value={uTarget} onChange={(e) => setUTarget(e.target.value)} /></Field>
        <Field label="Hard disk limit (GB)"><input aria-label="User rule limit (GB)" type="number" className={inputCls} value={uLimit} onChange={(e) => setULimit(Number(e.target.value))} /></Field>
      </SimModal>
      <SimModal shellClass="na-shell" open={qOpen} onClose={() => setQOpen(false)} title="Add qtree"
        footer={<Footer onCancel={() => setQOpen(false)} okLabel="Add" disabled={busy || !qName.trim()} onOk={() => {
          run(() => netappApi.createQtree(sessionId, qVol, qName.trim()), 'Qtree created'); setQOpen(false); setQName('')
        }} />}>
        <Field label="Volume">
          <select aria-label="Qtree volume" className={inputCls} value={qVol} onChange={(e) => setQVol(e.target.value)}>{volumes.map((v) => <option key={v.name}>{v.name}</option>)}</select>
        </Field>
        <Field label="Qtree name"><input aria-label="Qtree name" className={inputCls} value={qName} onChange={(e) => setQName(e.target.value)} /></Field>
      </SimModal>
      <SimModal shellClass="na-shell" open={!!limitFor} onClose={() => setLimitFor(null)} title={`Tree quota — ${limitFor?.name || ''}`}
        footer={<Footer onCancel={() => setLimitFor(null)} okLabel="Save" disabled={busy} onOk={() => {
          run(() => netappApi.action(sessionId, 'set_quota', { volume: limitFor.volume, qtree: limitFor.name, limit_gb: limit }), 'Quota rule saved'); setLimitFor(null)
        }} />}>
        <Field label="Hard disk limit (GB)"><input aria-label="Hard disk limit (GB)" type="number" className={inputCls} value={limit} onChange={(e) => setLimit(Number(e.target.value))} /></Field>
        <p className="text-[11px] text-slate-500 mt-2">Enforced only while quotas are on for the volume.</p>
      </SimModal>
    </div>
  )
}

// ── Protection (SnapMirror lifecycle + SVM peers) ──────────────────────────

function Protection({ st, busy, run, sessionId }) {
  const [icOpen, setIcOpen] = useState(false)
  const [icNode, setIcNode] = useState('node-01')
  const [icPort, setIcPort] = useState('e0c')
  const [icAddr, setIcAddr] = useState('')
  const [cpOpen, setCpOpen] = useState(false)
  const [cpName, setCpName] = useState('fixitlab-dr')
  const [cpPass, setCpPass] = useState('')
  const [cpAddr, setCpAddr] = useState('')
  const [pCluster, setPCluster] = useState('')
  const remote = st.remote || { svms: [], volumes: [], hosts: [], intercluster_lifs: [] }
  const icPorts = (st.ports || []).filter((x) => x.node === icNode)
  // Submit exactly what the select displays: fall back to the node's first port when the remembered one is not on this node.
  const icPortValue = icPorts.some((x) => x.name === icPort) ? icPort : (icPorts[0]?.name || icPort)
  const [smOpen, setSmOpen] = useState(false)
  const [src, setSrc] = useState('')
  const [dst, setDst] = useState('')
  const [peerOpen, setPeerOpen] = useState(false)
  const [pA, setPA] = useState('svm-prod')
  const [pB, setPB] = useState('svm-dr')
  const vols = st.volumes || []
  const volOpt = (v) => `${v.svm}:${v.name}`
  const stateTone = (s) => (s === 'snapmirrored' ? 'success' : s === 'uninitialized' ? 'info' : 'warning')
  const btn = (label, action, id, msg, outline = true) => (
    <button type="button" className={`na-btn-sm ${outline ? 'na-btn-outline' : ''}`} disabled={busy} aria-label={`${label} ${id}`}
      onClick={() => run(() => netappApi.action(sessionId, action, { id }), msg)}>{label}</button>
  )
  return (
    <div className="space-y-3">
      <Header title="Protection — relationships">
        <button type="button" className="na-btn-primary" onClick={() => { setSmOpen(true); setSrc(volOpt(vols[0] || { svm: '', name: '' })); setDst(volOpt(vols.find((v) => v.type === 'dp') || vols[0] || { svm: '', name: '' })) }}><Plus size={14} /> Add relationship</button>
        <button type="button" className="na-btn-primary" onClick={() => setPeerOpen(true)}><Plus size={14} /> Peer storage VMs</button>
      </Header>
      <SimDataTable emptyMessage="No SnapMirror relationships." columns={[
        { key: 'source', label: 'Source', sortable: true }, { key: 'destination', label: 'Destination', sortable: true },
        { key: 'policy', label: 'Policy' },
        { key: 'schedule', label: 'Schedule', render: (r) => (
          <select aria-label={`Schedule for ${r.id}`} className="border rounded px-1 py-0.5 text-xs" value={r.schedule || 'none'} disabled={busy}
            onChange={(e) => run(() => netappApi.action(sessionId, 'modify_snapmirror', { id: r.id, schedule: e.target.value }), 'Schedule updated')}>
            <option value="none">none</option><option value="hourly">hourly</option><option value="daily">daily</option>
          </select>
        ) },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={stateTone(r.state)} label={r.state} /> },
        { key: 'lag', label: 'Lag' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap max-w-[300px]">
            {r.state === 'uninitialized' && btn('Initialize', 'snapmirror_initialize', r.id, 'Baseline transfer complete', false)}
            {r.state === 'snapmirrored' && (<>
              {btn('Update', 'snapmirror_update', r.id, 'Update complete', false)}
              {btn('Quiesce', 'snapmirror_quiesce', r.id, 'Relationship quiesced')}
              {btn('Break', 'break_mirror', r.id, 'SnapMirror broken')}
            </>)}
            {(r.state === 'broken-off' || r.state === 'quiesced') && btn('Resync', 'resync_mirror', r.id, 'SnapMirror resynced', false)}
            {r.state !== 'snapmirrored' && btn('Delete', 'delete_snapmirror', r.id, 'Relationship deleted')}
          </div>
        ) },
      ]} rows={(st.snapmirrors || []).map((m) => ({ ...m, id: m.id }))} searchKeys={['source', 'destination']} />
      <h3 className="font-semibold text-sm pt-2">Storage VM peers</h3>
      <SimDataTable emptyMessage="No peer relationships — SnapMirror cannot replicate between storage VMs." columns={[
        { key: 'svm', label: 'Storage VM' }, { key: 'peer', label: 'Peer storage VM' },
        { key: 'applications', label: 'Applications', render: (r) => r.applications.join(', ') },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status="success" label={r.state} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Delete peer ${r.svm} ${r.peer}`}
            onClick={() => run(() => netappApi.action(sessionId, 'delete_svm_peer', { svm: r.svm, peer: r.peer }), 'Peer deleted')}>Delete</button>
        ) },
      ]} rows={(st.svm_peers || []).map((p) => ({ ...p, id: `${p.svm}/${p.peer}` }))} />
      <h3 className="font-semibold text-sm pt-2">Cluster peers</h3>
      <div className="flex gap-2 flex-wrap">
        <button type="button" className="na-btn-primary" onClick={() => setCpOpen(true)}><Plus size={14} /> Peer clusters</button>
        <button type="button" className="na-btn-primary" onClick={() => { setIcOpen(true); setIcNode((st.nodes || [])[0]?.name || 'node-01') }}><Plus size={14} /> Add intercluster LIF</button>
      </div>
      <SimDataTable emptyMessage="No cluster peers — this cluster cannot replicate to another cluster." columns={[
        { key: 'remote', label: 'Peer cluster' }, { key: 'addresses', label: 'Peer addresses', render: (r) => (r.addresses || []).join(', ') },
        { key: 'state', label: 'Availability', render: (r) => <SimStatusBadge status={remote.reachable ? 'success' : 'error'} label={remote.reachable ? r.state : 'unavailable'} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Delete cluster peer ${r.remote}`}
            onClick={() => run(() => netappApi.action(sessionId, 'delete_cluster_peer', { remote: r.remote }), 'Cluster peer deleted')}>Delete</button>
        ) },
      ]} rows={(st.cluster_peers || []).map((c) => ({ ...c, id: c.remote }))} />
      <SimDataTable emptyMessage="No intercluster LIFs — create one on every node before peering." columns={[
        { key: 'name', label: 'Intercluster LIF' }, { key: 'node', label: 'Node' }, { key: 'port', label: 'Port' }, { key: 'address', label: 'Address' },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status="success" label={r.status} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Delete intercluster LIF ${r.name}`}
            onClick={() => run(() => netappApi.action(sessionId, 'delete_intercluster_lif', { name: r.name }), 'Intercluster LIF deleted')}>Delete</button>
        ) },
      ]} rows={(st.intercluster_lifs || []).map((l) => ({ ...l, id: l.name }))} />
      {remote.name && (
        <div className="na-panel p-3 space-y-2" data-testid="na-remote-cluster">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h3 className="font-semibold text-sm">DR cluster — {remote.name} <SimStatusBadge status={remote.reachable ? 'success' : 'error'} label={remote.reachable ? 'reachable' : 'unreachable'} /></h3>
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} title="Simulator: stands in for a WAN or site outage"
              onClick={() => run(() => netappApi.action(sessionId, 'remote_set_reachable', { reachable: !remote.reachable }), 'Remote cluster state changed')}>
              {remote.reachable ? 'Make unreachable' : 'Make reachable'}
            </button>
          </div>
          <SimDataTable columns={[
            { key: 'name', label: 'Remote volume' }, { key: 'svm', label: 'Storage VM' },
            { key: 'type', label: 'Type', render: (r) => <SimStatusBadge status={r.type === 'dp' ? 'info' : 'success'} label={r.type === 'dp' ? 'dp (read-only)' : 'rw'} /> },
            { key: 'used', label: 'Used', render: (r) => `${r.used_gb} / ${r.size_gb} GB` },
            { key: 'actions', label: 'Actions', render: (r) => (
              <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Mount ${r.name} from app-dr`}
                title="Simulator: runs a mount from the DR client app-dr (10.9.0.15)"
                onClick={() => run(() => netappApi.action(sessionId, 'mount_remote', { host: 'app-dr', volume: r.name, mode: 'rw' }), 'Mount succeeded')}>Mount from app-dr</button>
            ) },
          ]} rows={(remote.volumes || []).map((v) => ({ ...v, id: v.name }))} />
        </div>
      )}
      <SimModal shellClass="na-shell" open={icOpen} onClose={() => setIcOpen(false)} title="Add intercluster LIF"
        footer={<Footer onCancel={() => setIcOpen(false)} okLabel="Add" disabled={busy || !icAddr.trim()} onOk={() => {
          run(() => netappApi.action(sessionId, 'create_intercluster_lif', { node: icNode, port: icPortValue, address: icAddr.trim(), name: `ic-${icNode}` }), 'Intercluster LIF created'); setIcOpen(false); setIcAddr('')
        }} />}>
        <Field label="Node">
          <select aria-label="Intercluster node" className={inputCls} value={icNode} onChange={(e) => setIcNode(e.target.value)}>{(st.nodes || []).map((n) => <option key={n.name}>{n.name}</option>)}</select>
        </Field>
        <Field label="Port">
          <select aria-label="Intercluster port" className={inputCls} value={icPortValue} onChange={(e) => setIcPort(e.target.value)}>{icPorts.map((x) => <option key={x.name}>{x.name}</option>)}</select>
        </Field>
        <Field label="IP address"><input aria-label="Intercluster address" className={inputCls} placeholder="10.0.10.61" value={icAddr} onChange={(e) => setIcAddr(e.target.value)} /></Field>
      </SimModal>
      <SimModal shellClass="na-shell" open={cpOpen} onClose={() => setCpOpen(false)} title="Peer clusters"
        footer={<Footer onCancel={() => setCpOpen(false)} okLabel="Peer" disabled={busy || !cpPass || !cpAddr.trim()} onOk={() => {
          run(() => netappApi.action(sessionId, 'create_cluster_peer', { remote: cpName.trim(), passphrase: cpPass, addresses: cpAddr.split(',').map((a) => a.trim()).filter(Boolean) }), 'Cluster peer created'); setCpOpen(false); setCpPass('')
        }} />}>
        <Field label="Remote cluster name"><input aria-label="Remote cluster name" className={inputCls} value={cpName} onChange={(e) => setCpName(e.target.value)} /></Field>
        <Field label="Intercluster addresses of the remote cluster (comma-separated)"><input aria-label="Remote intercluster addresses" className={`${inputCls} font-mono text-xs`} placeholder="10.9.0.10" value={cpAddr} onChange={(e) => setCpAddr(e.target.value)} /></Field>
        <Field label="Passphrase"><input aria-label="Peering passphrase" type="password" autoComplete="off" className={inputCls} value={cpPass} onChange={(e) => setCpPass(e.target.value)} /></Field>
      </SimModal>
      <SimModal shellClass="na-shell" open={smOpen} onClose={() => setSmOpen(false)} title="Add SnapMirror relationship"
        footer={<Footer onCancel={() => setSmOpen(false)} okLabel="Save" disabled={busy} onOk={() => {
          const toRemote = (remote.svms || []).some((x) => dst.startsWith(`${x.name}:`))
          run(() => (toRemote ? netappApi.action(sessionId, 'create_remote_snapmirror', { source: src, destination: dst }) : netappApi.createSnapmirror(sessionId, src, dst)), 'Relationship created'); setSmOpen(false)
        }} />}>
        <Field label="Source volume">
          <select aria-label="Source volume" className={inputCls} value={src} onChange={(e) => setSrc(e.target.value)}>{vols.map((v) => <option key={volOpt(v)}>{volOpt(v)}</option>)}</select>
        </Field>
        <Field label="Destination volume (must be a DP volume)">
          <select aria-label="Destination volume" className={inputCls} value={dst} onChange={(e) => setDst(e.target.value)}>
            {vols.map((v) => <option key={volOpt(v)}>{volOpt(v)}</option>)}
            {(remote.volumes || []).map((v) => <option key={volOpt(v)} value={volOpt(v)}>{volOpt(v)} (on {remote.name})</option>)}
          </select>
        </Field>
      </SimModal>
      <SimModal shellClass="na-shell" open={peerOpen} onClose={() => setPeerOpen(false)} title="Peer storage VMs"
        footer={<Footer onCancel={() => setPeerOpen(false)} okLabel="Peer" disabled={busy} onOk={() => {
          run(() => netappApi.action(sessionId, 'create_svm_peer', { svm: pA, peer: pB, applications: ['snapmirror'], ...(pCluster ? { peer_cluster: pCluster } : {}) }), 'Peer created'); setPeerOpen(false)
        }} />}>
        <Field label="Peer cluster">
          <select aria-label="Peer cluster" className={inputCls} value={pCluster} onChange={(e) => { setPCluster(e.target.value); setPB(e.target.value ? (remote.svms[0]?.name || '') : 'svm-dr') }}>
            <option value="">(this cluster)</option>{remote.name && <option value={remote.name}>{remote.name}</option>}
          </select>
        </Field>
        <Field label="Storage VM">
          <select aria-label="Peer local SVM" className={inputCls} value={pA} onChange={(e) => setPA(e.target.value)}>{(st.svms || []).map((s) => <option key={s.name}>{s.name}</option>)}</select>
        </Field>
        <Field label="Peer storage VM">
          <select aria-label="Peer remote SVM" className={inputCls} value={pB} onChange={(e) => setPB(e.target.value)}>{(pCluster ? remote.svms : st.svms || []).map((x) => <option key={x.name}>{x.name}</option>)}</select>
        </Field>
      </SimModal>
    </div>
  )
}

// Disks that need attention first: unassigned, then failed, then spares, then in-use.
const diskRank = (d) => ({ unassigned: 0, failed: 1, spare: 2 }[d.container] ?? 3)

// ── Cluster: nodes, HA, disks ──────────────────────────────────────────────

function Cluster({ st, busy, run, sessionId }) {
  const stateTone = (s) => (s === 'up' ? 'success' : s === 'waiting-for-giveback' ? 'warning' : 'error')
  const nodeBtn = (label, action, nd, msg, icon, outline = true) => (
    <button type="button" className={`na-btn-sm ${outline ? 'na-btn-outline' : ''}`} disabled={busy} aria-label={`${label} ${nd}`}
      title={action === 'halt_node' || action === 'boot_node' || action === 'reboot_node' ? 'Simulator: stands in for a hardware event' : undefined}
      onClick={() => run(() => netappApi.action(sessionId, action, { node: nd }), msg)}>{icon}{label}</button>
  )
  return (
    <div className="space-y-4">
      <Header title="Cluster" />
      <SimDataTable columns={[
        { key: 'name', label: 'Node', sortable: true }, { key: 'model', label: 'Model' }, { key: 'uptime', label: 'Uptime' }, { key: 'boot_epoch', label: 'Boot', render: (r) => `#${r.boot_epoch ?? 1}` },
        { key: 'cache_hit_pct', label: 'Flash cache hits', render: (r) => `${r.cache_hit_pct ?? '-'}%` },
        { key: 'ha_partner', label: 'HA partner' },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={stateTone(r.state)} label={r.taken_over_by ? `${r.state} (taken over by ${r.taken_over_by})` : r.state} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap max-w-[360px]">
            {r.state === 'up' && nodeBtn('Reboot', 'reboot_node', r.name, 'Node rebooted', <Power size={11} />)}
            {r.state === 'up' && nodeBtn('Halt', 'halt_node', r.name, 'Node halted', <ServerCrash size={11} />)}
            {r.state !== 'up' && !r.taken_over_by && nodeBtn('Takeover', 'takeover', r.name, 'Takeover complete', <Power size={11} />, false)}
            {r.state === 'waiting-for-giveback' && nodeBtn('Giveback', 'giveback', r.name, 'Giveback complete', <Power size={11} />, false)}
            {r.state !== 'up' && nodeBtn('Boot', 'boot_node', r.name, 'Node booted', <Plug size={11} />)}
          </div>
        ) },
      ]} rows={(st.nodes || []).map((n) => ({ ...n, id: n.name }))} searchKeys={['name']} />
      <p className="text-[11px] text-slate-500">Halt and Boot are simulator controls standing in for hardware events. Takeover and Giveback follow ONTAP HA semantics.</p>
      <h3 className="font-semibold text-sm">Disks</h3>
      <SimDataTable columns={[
        { key: 'name', label: 'Disk', sortable: true }, { key: 'node', label: 'Node', sortable: true }, { key: 'type', label: 'Type' },
        { key: 'size_gb', label: 'Usable size', render: (r) => `${r.size_gb} GB` }, { key: 'container', label: 'Container', sortable: true },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1">
            {r.container === 'unassigned' && (st.nodes || []).map((n) => (
              <button key={n.name} type="button" className="na-btn-sm" disabled={busy} aria-label={`Assign ${r.name} to ${n.name}`}
                onClick={() => run(() => netappApi.action(sessionId, 'assign_disk', { disk: r.name, node: n.name }), 'Disk assigned')}>Assign to {n.name}</button>
            ))}
            {!['unassigned', 'spare', 'failed'].includes(r.container) && (
              <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`Fail disk ${r.name}`}
                title="Simulator: stands in for a physical disk failure" onClick={() => run(() => netappApi.action(sessionId, 'fail_disk', { disk: r.name }), 'Disk failed')}>Fail disk</button>
            )}
          </div>
        ) },
      ]} rows={[...(st.disks || [])].sort((a, b) => diskRank(a) - diskRank(b)).map((d) => ({ ...d, id: d.name }))} searchKeys={['name', 'node', 'container']} pageSize={12} />
    </div>
  )
}

// ── Network: LIFs + ports ──────────────────────────────────────────────────

function Network({ st, busy, run, sessionId, tab }) {
  const [migrate, setMigrate] = useState(null)
  const [mNode, setMNode] = useState('node-01')
  const [mPort, setMPort] = useState('e0b')
  if (tab === 'ports') {
    return (
      <div className="space-y-3">
        <Header title="Ethernet ports" />
        <SimDataTable columns={[
          { key: 'node', label: 'Node', sortable: true }, { key: 'name', label: 'Port', sortable: true },
          { key: 'type', label: 'Type' }, { key: 'mtu', label: 'MTU' }, { key: 'speed_mbps', label: 'Speed (Mbps)' },
          { key: 'link', label: 'Link', render: (r) => <SimStatusBadge status={r.link === 'up' ? 'success' : 'error'} label={r.link} /> },
          { key: 'actions', label: 'Actions', render: (r) => (
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} title="Simulator: stands in for pulling or restoring a cable"
              aria-label={`${r.link === 'up' ? 'Pull cable on' : 'Restore cable on'} ${r.node}:${r.name}`}
              onClick={() => run(() => netappApi.action(sessionId, 'set_port_link', { node: r.node, port: r.name, link: r.link === 'up' ? 'down' : 'up' }), 'Port link changed')}>
              {r.link === 'up' ? 'Pull cable' : 'Restore cable'}
            </button>
          ) },
        ]} rows={(st.ports || []).map((p) => ({ ...p, id: `${p.node}/${p.name}` }))} searchKeys={['node', 'name']} />
      </div>
    )
  }
  const portsOf = (n) => (st.ports || []).filter((p) => p.node === n)
  return (
    <div className="space-y-3">
      <Header title="Network interfaces" />
      <SimDataTable columns={[
        { key: 'name', label: 'LIF', sortable: true }, { key: 'svm', label: 'Storage VM', sortable: true },
        { key: 'address', label: 'IP address', sortable: true },
        { key: 'home', label: 'Home', render: (r) => `${r.home_node}:${r.home_port}` },
        { key: 'current', label: 'Current', render: (r) => `${r.current_node}:${r.current_port}` },
        { key: 'status', label: 'Admin status', render: (r) => <SimStatusBadge status={r.status === 'up' ? 'success' : 'error'} label={r.status} /> },
        { key: 'auto_revert', label: 'Auto-revert', render: (r) => (
          <label className="flex items-center gap-1 text-xs">
            <input type="checkbox" checked={r.auto_revert !== false} disabled={busy} aria-label={`Auto-revert ${r.name}`}
              onChange={(e) => run(() => netappApi.action(sessionId, 'set_lif_autorevert', { name: r.name, enabled: e.target.checked }), 'Auto-revert updated')} />
            {r.auto_revert !== false ? 'on' : 'off'}
          </label>) },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy}
              onClick={() => run(() => netappApi.setLifStatus(sessionId, r.name, r.status === 'up' ? 'down' : 'up'), 'LIF updated')}>
              {r.status === 'up' ? 'Disable' : 'Enable'}
            </button>
            <button type="button" className="na-btn-sm" onClick={() => { setMigrate(r.name); setMNode(r.current_node); setMPort(portsOf(r.current_node).find((p) => p.name !== r.current_port)?.name || 'e0b') }}>Migrate</button>
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy || (r.current_node === r.home_node && r.current_port === r.home_port)}
              onClick={() => run(() => netappApi.action(sessionId, 'revert_lif', { name: r.name }), 'LIF reverted')}>Revert</button>
          </div>
        ) },
      ]} rows={(st.network_interfaces || []).map((n) => ({ ...n, id: n.name }))} searchKeys={['name', 'address']} />
      <SimModal shellClass="na-shell" open={!!migrate} onClose={() => setMigrate(null)} title={`Migrate LIF — ${migrate || ''}`}
        footer={<Footer onCancel={() => setMigrate(null)} okLabel="Migrate" disabled={busy} onOk={() => {
          run(() => netappApi.action(sessionId, 'migrate_lif', { name: migrate, node: mNode, port: mPort }), 'LIF migrated'); setMigrate(null)
        }} />}>
        <Field label="Destination node">
          <select aria-label="Destination node" className={inputCls} value={mNode} onChange={(e) => setMNode(e.target.value)}>{(st.nodes || []).map((n) => <option key={n.name}>{n.name}</option>)}</select>
        </Field>
        <Field label="Destination port">
          <select aria-label="Destination port" className={inputCls} value={mPort} onChange={(e) => setMPort(e.target.value)}>
            {portsOf(mNode).map((p) => <option key={p.name} value={p.name}>{p.name} ({p.link})</option>)}
          </select>
        </Field>
      </SimModal>
    </div>
  )
}

export function renderStoragePage({ nav, st, sessionId, busy, run }) {
  const props = { st, sessionId, busy, run }
  switch (nav) {
    case 'volumes': return <Volumes {...props} />
    case 'vmware': return <VmwareConnections st={st} />
    case 'aggregates': return <Aggregates {...props} />
    case 'snapshots': return <Snapshots {...props} />
    case 'quotas': return <Quotas {...props} />
    case 'protection': return <Protection {...props} />
    case 'clusters': return <Cluster {...props} />
    case 'network': return <Network {...props} tab="lifs" />
    case 'ports': return <Network {...props} tab="ports" />
    default: return null
  }
}
