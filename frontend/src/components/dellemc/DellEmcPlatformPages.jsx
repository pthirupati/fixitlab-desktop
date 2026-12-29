import { useState } from 'react'
import { Plus } from 'lucide-react'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { dellemcApi } from '../../api/dellemc'

/* Simplified consoles for the other Dell platforms in the suite: Data Domain, PowerStore, VxRail and iDRAC. Every
   control sends one named action that the backend validates (see dellemc_platforms.py for what is modelled). */

const inputCls = 'w-full mt-1 border rounded px-2 py-1.5 text-sm'
const Field = ({ label, children }) => <label className="block text-sm mt-3 first:mt-0">{label}{children}</label>
const stop = (fn) => (e) => { e?.stopPropagation?.(); fn() }
const useCall = ({ run, sessionId }) => (action, payload, msg) => run(() => dellemcApi.action(sessionId, action, payload), msg)

function Header({ title, note, children }) {
  return (
    <div>
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        <div className="flex gap-2 flex-wrap">{children}</div>
      </div>
      {note && <p className="text-xs text-slate-500 mt-1">{note}</p>}
    </div>
  )
}

function Footer({ onCancel, onOk, okLabel, disabled }) {
  return (
    <>
      <button type="button" className="text-sm px-3" onClick={onCancel}>Cancel</button>
      <button type="button" className="de-btn-primary" disabled={disabled} onClick={onOk}>{okLabel}</button>
    </>
  )
}

function Bar({ pct, tone }) {
  const color = tone === 'error' ? '#dc2626' : tone === 'warning' ? '#d97706' : '#0072c6'
  return <div className="h-1.5 rounded bg-slate-200 overflow-hidden"><div className="h-full rounded" style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }} /></div>
}

/* ── Data Domain ───────────────────────────────────────────────────────── */

function DataDomain({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const dd = st.dd || { mtrees: [], files: [], boost_units: [] }
  const stats = st.derived?.platforms?.dd || {}
  const [dlg, setDlg] = useState(null)
  const [val, setVal] = useState(0)
  const [val2, setVal2] = useState('')
  const open = (kind, mtree, init = 0, init2 = '') => { setDlg({ kind, mtree }); setVal(init); setVal2(init2) }
  const submit = () => {
    const { kind, mtree } = dlg
    if (kind === 'quota') call('dd_set_quota', { mtree, quota_gb: val }, 'Quota set')
    else if (kind === 'write') call('dd_write', { mtree, gb: val }, 'Data written')
    else if (kind === 'expire') call('dd_expire_data', { mtree, gb: val }, 'Data expired')
    else if (kind === 'create') call('dd_create_mtree', { name: val2, quota_gb: val || undefined }, 'MTree created')
    else if (kind === 'lock') call('dd_enable_lock', { mtree, mode: val2 || 'governance', min_days: 30, max_days: val || 365 }, 'Retention lock set')
    else if (kind === 'replicate') call('dd_repl_add', { mtree, destination: val2 }, 'Replication context added')
    setDlg(null)
  }
  return (
    <div className="space-y-4" data-testid="de-dd">
      <Header title="Data Domain" note="Deleted or expired data is returned only by cleaning. A compliance retention lock cannot be relaxed. MTree replication to dd9400-dr is modelled; Cloud Tier is not simulated.">
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => open('create', '', 0, '/data/col1/')}><Plus size={14} /> Create MTree</button>
        <button type="button" className="de-btn-sm" disabled={busy} onClick={() => call('dd_clean', {}, 'Cleaning finished')}>Run cleaning</button>
        <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={() => call('dd_filesys_restart', {}, 'Filesystem restarted')}>Restart filesystem</button>
        {stats.filesys_status !== 'enabled' && (
          <button type="button" className="de-btn-sm" disabled={busy} onClick={() => call('dd_filesys_enable', {}, 'Filesystem enabled')}>Enable filesystem</button>
        )}
      </Header>
      <div className="de-panel p-3">
        <div className="text-xs text-slate-500">{dd.system} filesystem</div>
        <div className="text-xl font-semibold mt-1">{stats.used_pct}% used</div>
        <Bar pct={stats.used_pct} tone={stats.used_pct >= 90 ? 'error' : stats.used_pct >= 80 ? 'warning' : 'ok'} />
        <div className="text-[11px] text-slate-500 mt-1">{Math.round(stats.used_gb)} of {Math.round(stats.usable_gb)} GB · <strong data-testid="de-dd-reclaimable">{stats.reclaimable_gb} GB waiting for cleaning</strong> · dedupe {stats.dedupe}x</div>
        <div className="text-[11px] text-slate-500 mt-1" data-testid="de-dd-fs">Filesystem {stats.filesys_status} · up {stats.filesys_uptime} (boot {stats.filesys_boot_epoch}) · {stats.boost_sessions} DD Boost sessions · cache {stats.cache_warm_pct}% warm</div>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'MTree', sortable: true },
        { key: 'logical', label: 'Logical', render: (r) => `${r.logical_gb} GB` },
        { key: 'physical', label: 'Physical', render: (r) => `${r.physical_gb} GB` },
        { key: 'quota', label: 'Quota', render: (r) => (r.quota_gb ? `${r.quota_gb} GB` : 'none') },
        { key: 'lock', label: 'Retention lock', render: (r) => (r.lock ? `${r.lock.mode} ${r.lock.min_days}-${r.lock.max_days} d` : 'off') },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => open('write', r.name, 100))}>Write data</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => open('expire', r.name, 1000))}>Expire data</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => open('quota', r.name, (r.quota_gb || r.logical_gb) + 10000))}>Set quota</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => open('lock', r.name, 365, 'governance'))}>Retention lock</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => open('replicate', r.name, 0, `mtree://dd9400-dr${r.name}`))}>Add replication</button>
          </div>
        ) },
      ]} rows={dd.mtrees.map((t) => ({ ...t, id: t.name }))} searchKeys={['name']} />
      <h3 className="font-semibold text-sm">MTree replication</h3>
      <SimDataTable columns={[
        { key: 'source', label: 'Source MTree' }, { key: 'destination', label: 'Destination' }, { key: 'status', label: 'Status' },
        { key: 'remaining_gb', label: 'Left to copy', render: (r) => `${r.remaining_gb} GB` },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            {r.status === 'uninitialized' && <button type="button" className="de-btn-sm" disabled={busy} aria-label={`Initialize replication of ${r.source}`} onClick={stop(() => call('dd_repl_initialize', { mtree: r.source }, 'Initialization started'))}>Initialize</button>}
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Break replication of ${r.source}`} onClick={stop(() => call('dd_repl_break', { mtree: r.source }, 'Context broken'))}>Break</button>
          </div>
        ) },
      ]} rows={(dd.replication || []).map((c) => ({ ...c, id: c.source }))} emptyMessage="No replication contexts." />
      <h3 className="font-semibold text-sm">Files under retention</h3>
      <SimDataTable columns={[
        { key: 'mtree', label: 'MTree' }, { key: 'path', label: 'File' }, { key: 'logical_gb', label: 'Size', render: (r) => `${r.logical_gb} GB` },
        { key: 'lock', label: 'Locked until (sim. hour)', render: (r) => (r.locked_until_h == null ? '—' : `${r.locked_until_h} (now ${st.clock_h})`) },
        { key: 'actions', label: 'Actions', render: (r) => <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Delete ${r.path}`} onClick={stop(() => call('dd_delete_file', { mtree: r.mtree, path: r.path }, 'File deleted'))}>Delete</button> },
      ]} rows={dd.files.map((f) => ({ ...f, id: `${f.mtree}/${f.path}` }))} searchKeys={['path']} emptyMessage="No tracked files." />
      <SimModal shellClass="de-shell" open={!!dlg} onClose={() => setDlg(null)} title={dlg ? `${{ quota: 'Set quota', write: 'Write data', expire: 'Expire data', create: 'Create MTree', lock: 'Retention lock', replicate: 'Add replication' }[dlg.kind]}${dlg.mtree ? ` — ${dlg.mtree}` : ''}` : ''}
        footer={<Footer onCancel={() => setDlg(null)} okLabel="OK" disabled={busy} onOk={submit} />}>
        {dlg?.kind === 'create' && <Field label="MTree path"><input aria-label="MTree path" className={inputCls} value={val2} onChange={(e) => setVal2(e.target.value)} /></Field>}
        {dlg?.kind === 'lock' && <Field label="Mode"><select aria-label="Lock mode" className={inputCls} value={val2} onChange={(e) => setVal2(e.target.value)}><option>governance</option><option>compliance</option></select></Field>}
        {dlg?.kind === 'replicate' && <Field label="Destination"><input aria-label="Destination" className={inputCls} value={val2} onChange={(e) => setVal2(e.target.value)} /></Field>}
        {dlg?.kind !== 'replicate' && <Field label={dlg?.kind === 'lock' ? 'Maximum retention (days)' : dlg?.kind === 'create' ? 'Quota (GB, optional)' : 'Amount (GB)'}>
          <input aria-label="Amount" type="number" className={inputCls} value={val} onChange={(e) => setVal(Number(e.target.value))} />
        </Field>}
      </SimModal>
    </div>
  )
}

/* ── PowerStore ────────────────────────────────────────────────────────── */

function PowerStore({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const ps = st.ps || { hosts: [], volumes: [], policies: [], snapshots: [] }
  const vis = st.derived?.platforms?.ps || {}
  const [dlg, setDlg] = useState(null)
  const [a, setA] = useState('')
  const [b, setB] = useState('')
  const [n, setN] = useState(100)
  const [backup, setBackup] = useState(true)
  const openD = (kind, x = '', y = '', num = 100) => { setDlg({ kind, target: x }); setA(x); setB(y); setN(num) }
  const submit = () => {
    const k = dlg.kind
    if (k === 'volume') call('ps_create_volume', { name: a, size_gb: n }, 'Volume created')
    else if (k === 'initiator') call('ps_add_initiator', { host: dlg.target, initiator: b }, 'Initiator added')
    else if (k === 'map') call('ps_map_volume', { volume: dlg.target, host: b }, 'Volume mapped')
    else if (k === 'policy') call('ps_attach_policy', { volume: dlg.target, policy: b }, 'Policy updated')
    else if (k === 'resize') call('ps_resize_volume', { volume: dlg.target, size_gb: n }, 'Volume resized')
    else if (k === 'clone') call('ps_clone_volume', { volume: dlg.target, new_name: a, snapshot: b || undefined }, 'Thin clone created')
    else if (k === 'restore') call('ps_restore_snapshot', { volume: dlg.target, snapshot: b, backup }, 'Volume restored')
    setDlg(null)
  }
  return (
    <div className="space-y-4" data-testid="de-ps">
      <Header title="PowerStore" note="A mapped volume is visible only to a host that has an initiator registered. Protection policies create snapshots as simulated time passes. Metro volumes and NAS are not simulated.">
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => openD('volume', '', '', 100)}><Plus size={14} /> Create volume</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'Volume', sortable: true },
        { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
        { key: 'mapped', label: 'Mapped to', render: (r) => r.mapped.join(', ') || '—' },
        { key: 'policy', label: 'Protection', render: (r) => r.policy || 'none' },
        { key: 'snaps', label: 'Snapshots', render: (r) => ps.snapshots.filter((s) => s.volume === r.name).length },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => openD('map', r.name, ps.hosts[0]?.name || ''))}>Map to host</button>
            {r.mapped.map((h) => <button key={h} type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Unmap ${r.name} from ${h}`} onClick={stop(() => call('ps_unmap_volume', { volume: r.name, host: h }, 'Volume unmapped'))}>Unmap {h}</button>)}
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => openD('policy', r.name, ps.policies[0]?.name || ''))}>Protection</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => openD('resize', r.name, '', r.size_gb + 100))}>Expand</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('ps_take_snapshot', { volume: r.name }, 'Snapshot taken'))}>Snapshot</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => { openD('clone', r.name, ''); setA(`${r.name}_clone`) })}>Thin clone</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy || !ps.snapshots.some((x) => x.volume === r.name)} onClick={stop(() => { setBackup(true); openD('restore', r.name, ps.snapshots.find((x) => x.volume === r.name)?.name || '') })}>Restore</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('ps_delete_volume', { volume: r.name }, 'Volume deleted'))}>Delete</button>
          </div>
        ) },
      ]} rows={ps.volumes.map((v) => ({ ...v, id: v.name }))} searchKeys={['name']} />
      <SimDataTable columns={[
        { key: 'name', label: 'Host', sortable: true },
        { key: 'initiators', label: 'Initiators', render: (r) => r.initiators.join(', ') || <span className="text-amber-700">none — cannot log in</span> },
        { key: 'sees', label: 'Sees', render: (r) => (vis[r.name] || []).join(', ') || '—' },
        { key: 'actions', label: 'Actions', render: (r) => <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => openD('initiator', r.name, ''))}>Add initiator</button> },
      ]} rows={ps.hosts.map((h) => ({ ...h, id: h.name }))} searchKeys={['name']} />
      <h3 className="font-semibold text-sm">Snapshots</h3>
      <SimDataTable columns={[
        { key: 'volume', label: 'Volume', sortable: true }, { key: 'name', label: 'Snapshot' },
        { key: 'created_h', label: 'Taken (sim. hour)', render: (r) => `${r.created_h} (now ${st.clock_h})` },
        { key: 'source', label: 'Created by' },
      ]} rows={ps.snapshots.map((x) => ({ ...x, id: `${x.volume}/${x.name}` }))} searchKeys={['volume', 'name']} emptyMessage="No snapshots." />
      <SimModal shellClass="de-shell" open={!!dlg} onClose={() => setDlg(null)} title={dlg ? { clone: `Thin clone of ${dlg.target}`, restore: `Restore ${dlg.target}`, volume: 'Create volume', initiator: `Add initiator — ${dlg.target}`, map: `Map ${dlg.target}`, policy: `Protection — ${dlg.target}`, resize: `Expand ${dlg.target}` }[dlg.kind] : ''}
        footer={<Footer onCancel={() => setDlg(null)} okLabel="OK" disabled={busy} onOk={submit} />}>
        {dlg?.kind === 'clone' && <Field label="Clone name"><input aria-label="Clone name" className={inputCls} value={a} onChange={(e) => setA(e.target.value)} /></Field>}
        {['clone', 'restore'].includes(dlg?.kind) && <Field label="Snapshot"><select aria-label="Snapshot" className={inputCls} value={b} onChange={(e) => setB(e.target.value)}>
          {dlg.kind === 'clone' && <option value="">Current data</option>}
          {ps.snapshots.filter((x) => x.volume === dlg.target).map((x) => <option key={x.name} value={x.name}>{x.name} (hour {x.created_h})</option>)}
        </select></Field>}
        {dlg?.kind === 'restore' && <label className="flex gap-2 text-sm mt-3"><input type="checkbox" checked={backup} onChange={(e) => setBackup(e.target.checked)} /> Take a backup snapshot of the current data first</label>}
        {dlg?.kind === 'volume' && <Field label="Name"><input aria-label="Volume name" className={inputCls} value={a} onChange={(e) => setA(e.target.value)} /></Field>}
        {['volume', 'resize'].includes(dlg?.kind) && <Field label="Size (GB)"><input aria-label="Size (GB)" type="number" className={inputCls} value={n} onChange={(e) => setN(Number(e.target.value))} /></Field>}
        {dlg?.kind === 'initiator' && <Field label="Initiator (IQN or WWPN)"><input aria-label="Initiator" className={inputCls} value={b} onChange={(e) => setB(e.target.value)} /></Field>}
        {dlg?.kind === 'map' && <Field label="Host"><select aria-label="Host" className={inputCls} value={b} onChange={(e) => setB(e.target.value)}>{ps.hosts.map((h) => <option key={h.name}>{h.name}</option>)}</select></Field>}
        {dlg?.kind === 'policy' && <Field label="Policy"><select aria-label="Policy" className={inputCls} value={b} onChange={(e) => setB(e.target.value)}><option value="">— none —</option>{ps.policies.map((p) => <option key={p.name}>{p.name}</option>)}</select></Field>}
      </SimModal>
    </div>
  )
}

/* ── VxRail ────────────────────────────────────────────────────────────── */

function VxRail({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const vx = st.vx || { nodes: [], lcm: { log: [], progress: [] } }
  const pre = st.derived?.platforms?.vx?.precheck || []
  return (
    <div className="space-y-4" data-testid="de-vx">
      <Header title="VxRail" note="LCM refuses to upgrade a cluster with an unhealthy node, a vSAN rebuild or too little free capacity. Upgrades roll one node per simulated hour.">
        <button type="button" className="de-btn-sm" disabled={busy} onClick={() => call('vx_lcm_precheck', {}, 'Precheck run')}>Run precheck</button>
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => call('vx_lcm_start', {}, 'Upgrade started')}>Start upgrade to {vx.bundle}</button>
      </Header>
      <div className="de-panel p-3 text-sm">
        <div>Cluster <strong>{vx.cluster}</strong> at <strong>{vx.version}</strong> · LCM status <strong data-testid="de-vx-status">{vx.lcm.status}</strong> · vSAN resync {vx.resync_gb} GB</div>
        <ul className="mt-2 text-xs space-y-1">{pre.map((f) => <li key={f} className="text-amber-700">Precheck would fail: {f}</li>)}{!pre.length && <li className="text-slate-500">Precheck would pass.</li>}</ul>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Node', sortable: true },
        { key: 'version', label: 'Version' },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={r.state === 'ok' ? 'success' : 'warning'} label={r.state} /> },
        { key: 'disks', label: 'Capacity disks', render: (r) => (r.disks_ok ? <SimStatusBadge status="success" label="ok" /> : <SimStatusBadge status="error" label="failed disk" />) },
        { key: 'actions', label: 'Actions', render: (r) => (!r.disks_ok ? <button type="button" className="de-btn-sm" disabled={busy} aria-label={`Replace disk on ${r.name}`} onClick={stop(() => call('vx_replace_disk', { node: r.name }, 'Disk replaced'))}>Replace disk</button> : null) },
      ]} rows={vx.nodes.map((n) => ({ ...n, id: n.name }))} searchKeys={['name']} />
      <SimDataTable columns={[{ key: 'time', label: 'Time' }, { key: 'event', label: 'Event' }, { key: 'result', label: 'Result' }]} rows={vx.lcm.log.map((l, i) => ({ ...l, id: i }))} emptyMessage="No LCM events yet." />
    </div>
  )
}

/* ── iDRAC ─────────────────────────────────────────────────────────────── */

function Idrac({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const d = st.idrac || { fans: [], psus: [], sel: [] }
  const s = st.derived?.platforms?.idrac || {}
  return (
    <div className="space-y-4" data-testid="de-idrac">
      <Header title={`iDRAC — ${d.host}`} note="CPU temperature follows fan health and load. Virtual console and firmware updates are not simulated.">
        {['on', 'graceful', 'reset', 'cycle', 'off'].map((op) => <button key={op} type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={() => call('idrac_power', { op }, `Power ${op} sent`)}>Power {op}</button>)}
        <button type="button" className="de-btn-sm" disabled={busy} onClick={() => call('idrac_clear_sel', {}, 'Event log cleared')}>Clear event log</button>
      </Header>
      <div className="grid md:grid-cols-3 gap-3">
        <div className="de-panel p-3"><div className="text-xs text-slate-500">Health</div><div className="mt-1"><SimStatusBadge status={s.health === 'OK' ? 'success' : s.health === 'Warning' ? 'warning' : 'error'} label={s.health || '—'} /></div><div className="text-[11px] text-slate-500 mt-1">Service tag {d.service_tag} · power {d.power}</div><div className="text-[11px] text-slate-500" data-testid="de-idrac-boot">Server up {s.uptime} (boot {s.boot_epoch}) · POST {s.post} · iDRAC up {s.bmc_uptime}</div></div>
        <div className="de-panel p-3"><div className="text-xs text-slate-500">CPU temperature</div><div className="text-xl font-semibold mt-1" data-testid="de-idrac-temp">{s.cpu_temp_c} °C</div>{s.throttling && <div className="text-[11px] text-red-700">Throttling above 85 °C</div>}</div>
        <div className="de-panel p-3"><div className="text-xs text-slate-500">Power redundancy</div><div className="text-sm mt-1">{s.redundant_power ? 'Redundant' : 'Lost'}</div></div>
      </div>
      <SimDataTable columns={[
        { key: 'name', label: 'Fan' }, { key: 'rpm', label: 'Speed', render: (r) => `${r.rpm} rpm` },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={r.state === 'ok' ? 'success' : 'error'} label={r.state} /> },
        { key: 'actions', label: 'Actions', render: (r) => (r.state !== 'ok' ? <button type="button" className="de-btn-sm" disabled={busy} aria-label={`Replace ${r.name}`} onClick={stop(() => call('idrac_replace_fan', { fan: r.name }, 'Fan replaced'))}>Replace</button> : null) },
      ]} rows={d.fans.map((f) => ({ ...f, id: f.name }))} />
      <SimDataTable columns={[
        { key: 'name', label: 'Power supply' }, { key: 'watts', label: 'Output', render: (r) => `${r.watts} W` },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={r.state === 'ok' ? 'success' : 'error'} label={r.state} /> },
        { key: 'actions', label: 'Actions', render: (r) => (r.state !== 'ok' ? <button type="button" className="de-btn-sm" disabled={busy} aria-label={`Replace ${r.name}`} onClick={stop(() => call('idrac_replace_psu', { psu: r.name }, 'PSU replaced'))}>Replace</button> : null) },
      ]} rows={d.psus.map((p) => ({ ...p, id: p.name }))} />
      <h3 className="font-semibold text-sm">System event log</h3>
      <SimDataTable columns={[{ key: 'time', label: 'Time' }, { key: 'sev', label: 'Severity', render: (r) => <SimStatusBadge status={r.sev === 'CRITICAL' ? 'error' : r.sev === 'WARNING' ? 'warning' : 'info'} label={r.sev} /> }, { key: 'msg', label: 'Message' }]}
        rows={d.sel.map((e, i) => ({ ...e, id: i }))} />
    </div>
  )
}

export function renderPlatformPage({ nav, st, sessionId, busy, run }) {
  const props = { st, sessionId, busy, run }
  switch (nav) {
    case 'datadomain': return <DataDomain {...props} />
    case 'powerstore': return <PowerStore {...props} />
    case 'vxrail': return <VxRail {...props} />
    case 'idrac': return <Idrac {...props} />
    default: return null
  }
}
