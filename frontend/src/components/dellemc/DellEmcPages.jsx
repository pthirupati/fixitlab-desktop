import { useState } from 'react'
import { Plus } from 'lucide-react'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { dellemcApi } from '../../api/dellemc'
import { renderPlatformPage } from './DellEmcPlatformPages'

/* Pages of the simulated Unisphere for PowerMax console. Every control sends one named action; the backend
   validates it like the array would (see dellemc_actions.py) and the page re-renders from the result. Controls
   marked "Lab control" stand in for physical events or the passage of time and are not Unisphere features. */

const SLOS = ['Diamond', 'Platinum', 'Gold', 'Silver', 'Bronze', 'Optimized']
const inputCls = 'w-full mt-1 border rounded px-2 py-1.5 text-sm'
const Field = ({ label, children }) => <label className="block text-sm mt-3 first:mt-0">{label}{children}</label>

function Footer({ onCancel, onOk, okLabel, disabled }) {
  return (
    <>
      <button type="button" className="text-sm px-3" onClick={onCancel}>Cancel</button>
      <button type="button" className="de-btn-primary" disabled={disabled} onClick={onOk}>{okLabel}</button>
    </>
  )
}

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

function Bar({ pct, tone }) {
  const color = tone === 'error' ? '#dc2626' : tone === 'warning' ? '#d97706' : '#0072c6'
  return (
    <div className="h-1.5 rounded bg-slate-200 overflow-hidden">
      <div className="h-full rounded" style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }} />
    </div>
  )
}

const useCall = ({ run, sessionId }) => (action, payload, msg) => run(() => dellemcApi.action(sessionId, action, payload), msg)
const stop = (fn) => (e) => { e?.stopPropagation?.(); fn() }

/* ── Dashboard ─────────────────────────────────────────────────────────── */

function Dashboard({ st }) {
  const d = st.derived || {}
  const srp = d.srp || {}
  const perf = d.performance || { storage_groups: {} }
  const worst = (d.alerts || []).some((a) => a.severity === 'error') ? 'error' : (d.alerts || []).length ? 'warning' : 'ok'
  return (
    <div className="space-y-4" data-testid="de-dashboard">
      <Header title="Dashboard" />
      <div className="grid md:grid-cols-3 gap-3">
        <div className="de-panel p-3">
          <div className="text-xs text-slate-500">Array health</div>
          <div className="mt-1"><SimStatusBadge status={worst === 'ok' ? 'success' : worst} label={worst === 'ok' ? 'Healthy' : worst === 'error' ? 'Needs attention' : 'Warnings'} /></div>
          <ul className="mt-2 text-xs space-y-1">
            {(d.alerts || []).map((a, i) => <li key={i} className={a.severity === 'error' ? 'text-red-700' : 'text-amber-700'}>{a.message}</li>)}
            {!(d.alerts || []).length && <li className="text-slate-500">No active alerts.</li>}
          </ul>
        </div>
        <div className="de-panel p-3">
          <div className="text-xs text-slate-500">{st.arrays?.[0]?.srp || 'SRP_1'} capacity</div>
          <div className="text-xl font-semibold mt-1">{srp.used_pct}% used</div>
          <Bar pct={srp.used_pct} tone={srp.used_pct >= 90 ? 'error' : srp.used_pct >= 80 ? 'warning' : 'ok'} />
          <div className="text-[11px] text-slate-500 mt-1">{Math.round(srp.used_gb)} of {Math.round(srp.usable_gb)} GB · {Math.round(srp.free_gb)} GB free · snapshots {Math.round(srp.snapshot_gb)} GB</div>
        </div>
        <div className="de-panel p-3">
          <div className="text-xs text-slate-500">Subscription</div>
          <div className="text-xl font-semibold mt-1">{srp.subscription_pct}% of {srp.subscription_limit_pct}% limit</div>
          <Bar pct={(srp.subscription_pct / srp.subscription_limit_pct) * 100} tone={srp.subscription_pct / srp.subscription_limit_pct >= 0.95 ? 'error' : 'ok'} />
          <div className="text-[11px] text-slate-500 mt-1">{Math.round(srp.subscribed_gb)} GB subscribed</div>
        </div>
      </div>
      <div>
        <h3 className="font-semibold text-sm mb-2">Performance by storage group — array at {perf.utilization_pct}% of its {perf.budget} IOPS budget</h3>
        <SimDataTable columns={[
          { key: 'name', label: 'Storage group' },
          { key: 'slo', label: 'Service level' },
          { key: 'demand', label: 'Demand IOPS' },
          { key: 'iops', label: 'Delivered IOPS', render: (r) => <>{r.iops}{r.throttled && <span className="ml-1 text-[10px] text-amber-700">(limited)</span>}</> },
          { key: 'latency', label: 'Response', render: (r) => <SimStatusBadge status={r.meets ? 'success' : 'error'} label={`${r.latency} ms`} /> },
        ]} rows={Object.entries(perf.storage_groups).map(([name, v]) => ({ id: name, name, slo: v.slo, demand: v.demand_iops, iops: v.iops, throttled: v.throttled, latency: v.latency_ms, meets: v.meets_slo }))} searchKeys={['name']} />
      </div>
    </div>
  )
}

/* ── Arrays / SRP ──────────────────────────────────────────────────────── */

function Arrays({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [open, setOpen] = useState(false)
  const [pct, setPct] = useState(200)
  const a = st.arrays?.[0] || {}
  const srp = st.derived?.srp || {}
  return (
    <div className="space-y-3">
      <Header title="Arrays" note="One array is modelled. Directors, cores and FAST tiering are not modelled." />
      <SimDataTable columns={[
        { key: 'id', label: 'Array ID' },
        { key: 'model', label: 'Model' },
        { key: 'srp', label: 'SRP' },
        { key: 'cap', label: 'Used / usable', render: () => `${Math.round(srp.used_gb)} / ${Math.round(srp.usable_gb)} GB (${srp.used_pct}%)` },
        { key: 'sub', label: 'Subscription', render: () => `${srp.subscription_pct}% (limit ${srp.subscription_limit_pct}%)` },
        { key: 'health', label: 'Health', render: (r) => <SimStatusBadge status={r.health === 'normal' ? 'success' : 'error'} label={r.health} /> },
        { key: 'actions', label: 'Actions', render: () => (
          <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => { setPct(srp.subscription_limit_pct || 200); setOpen(true) })}>Edit subscription limit</button>
        ) },
      ]} rows={[a].filter((x) => x.id)} searchKeys={['id']} />
      <SimModal shellClass="de-shell" open={open} onClose={() => setOpen(false)} title="Edit SRP subscription limit"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Save" disabled={busy}
          onOk={() => { call('set_subscription_limit', { pct }, 'Subscription limit updated'); setOpen(false) }} />}>
        <Field label="Subscription limit (%)"><input aria-label="Subscription limit (%)" type="number" className={inputCls} value={pct} onChange={(e) => setPct(Number(e.target.value))} /></Field>
        <p className="text-[11px] text-slate-500 mt-2">Thin volumes may promise more than the pool holds, up to this limit. Raising it adds risk, not capacity.</p>
      </SimModal>
    </div>
  )
}

/* ── Storage groups ────────────────────────────────────────────────────── */

function StorageGroups({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [create, setCreate] = useState(false)
  const [name, setName] = useState('')
  const [slo, setSlo] = useState('Optimized')
  const [limitFor, setLimitFor] = useState(null)
  const [iops, setIops] = useState(10000)
  const [addFor, setAddFor] = useState(null)
  const [pick, setPick] = useState('')
  const volumes = st.volumes || []
  const perf = st.derived?.performance?.storage_groups || {}
  return (
    <div className="space-y-3">
      <Header title="Storage groups">
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => { setName(''); setSlo('Optimized'); setCreate(true) }}><Plus size={14} /> Create storage group</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'Storage group', sortable: true },
        { key: 'volumes', label: 'Volumes', render: (r) => r.volumes.join(', ') || '—' },
        { key: 'slo', label: 'Service level', render: (r) => (
          <select aria-label={`Service level of ${r.name}`} className="border rounded px-1 py-0.5 text-xs" value={r.slo} disabled={busy}
            onChange={(e) => call('modify_storage_group', { name: r.name, slo: e.target.value }, 'Service level updated')}>
            {SLOS.map((s) => <option key={s}>{s}</option>)}
          </select>
        ) },
        { key: 'comp', label: 'Compression', render: (r) => (
          <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`${r.compression ? 'Disable' : 'Enable'} compression on ${r.name}`}
            onClick={stop(() => call('modify_storage_group', { name: r.name, compression: !r.compression }, 'Compression updated'))}>{r.compression ? 'On — disable' : 'Off — enable'}</button>
        ) },
        { key: 'limit', label: 'Host I/O limit', render: (r) => (r.host_io_limit ? `${r.host_io_limit} IOPS` : 'Unlimited') },
        { key: 'latency', label: 'Response', render: (r) => (perf[r.name] ? `${perf[r.name].latency_ms} ms` : '—') },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => { setAddFor(r.name); setPick(volumes.find((v) => !r.volumes.includes(v.id))?.id || '') })}>Add volumes</button>
            <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => { setLimitFor(r.name); setIops(r.host_io_limit || 10000) })}>Set I/O limit</button>
            {r.host_io_limit && <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('clear_host_io_limit', { storage_group: r.name }, 'Limit removed'))}>Clear limit</button>}
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('delete_storage_group', { name: r.name }, 'Storage group deleted'))}>Delete</button>
          </div>
        ) },
      ]} rows={(st.storage_groups || []).map((g) => ({ ...g, id: g.name }))} searchKeys={['name']} />
      <SimModal shellClass="de-shell" open={create} onClose={() => setCreate(false)} title="Create storage group"
        footer={<Footer onCancel={() => setCreate(false)} okLabel="Create" disabled={busy || !name.trim()}
          onOk={() => { call('create_storage_group', { name: name.trim(), slo }, 'Storage group created'); setCreate(false) }} />}>
        <Field label="Name"><input aria-label="Storage group name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Service level"><select aria-label="New service level" className={inputCls} value={slo} onChange={(e) => setSlo(e.target.value)}>{SLOS.map((s) => <option key={s}>{s}</option>)}</select></Field>
      </SimModal>
      <SimModal shellClass="de-shell" open={!!limitFor} onClose={() => setLimitFor(null)} title={`Host I/O limit — ${limitFor || ''}`}
        footer={<Footer onCancel={() => setLimitFor(null)} okLabel="Set limit" disabled={busy}
          onOk={() => { call('set_host_io_limit', { storage_group: limitFor, iops }, 'Host I/O limit set'); setLimitFor(null) }} />}>
        <Field label="Limit (IOPS)"><input aria-label="IOPS limit" type="number" className={inputCls} value={iops} onChange={(e) => setIops(Number(e.target.value))} /></Field>
      </SimModal>
      <SimModal shellClass="de-shell" open={!!addFor} onClose={() => setAddFor(null)} title={`Add volumes — ${addFor || ''}`}
        footer={<Footer onCancel={() => setAddFor(null)} okLabel="Add" disabled={busy || !pick}
          onOk={() => { call('add_volumes_to_sg', { storage_group: addFor, volume_ids: [pick] }, 'Volume added'); setAddFor(null) }} />}>
        <Field label="Volume">
          <select aria-label="Volume to add" className={inputCls} value={pick} onChange={(e) => setPick(e.target.value)}>
            {volumes.map((v) => <option key={v.id} value={v.id}>{v.id} — {v.size_gb} GB{v.storage_group ? ` (in ${v.storage_group})` : ' (ungrouped)'}</option>)}
          </select>
        </Field>
      </SimModal>
    </div>
  )
}

/* ── Volumes ───────────────────────────────────────────────────────────── */

function Volumes({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [create, setCreate] = useState(false)
  const [size, setSize] = useState(100)
  const [count, setCount] = useState(1)
  const [sg, setSg] = useState('')
  const [expand, setExpand] = useState(null)
  const [newSize, setNewSize] = useState(0)
  const [write, setWrite] = useState(null)
  const [gb, setGb] = useState(10)
  const groupsOf = (v) => (st.storage_groups || []).filter((g) => g.volumes.includes(v.id)).map((g) => g.name)
  const pair = (v) => (st.srdf || []).find((g) => g.pairs.some((p) => p.local_volume === v.id))
  return (
    <div className="space-y-3">
      <Header title="Volumes" note="Thin devices: allocated is what has been written, size is what the host sees.">
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => { setSize(100); setCount(1); setSg(''); setCreate(true) }}><Plus size={14} /> Create volume</button>
      </Header>
      <SimDataTable columns={[
        { key: 'id', label: 'Volume', sortable: true },
        { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
        { key: 'alloc', label: 'Allocated', render: (r) => `${r.allocated_gb} GB` },
        { key: 'sgs', label: 'Storage groups', render: (r) => groupsOf(r).join(', ') || '—' },
        { key: 'srdf', label: 'SRDF', render: (r) => (pair(r) ? `${pair(r).name} (${pair(r).state})` : '—') },
        { key: 'status', label: 'Status', render: (r) => (
          <div>
            <SimStatusBadge status={r.status === 'Ready' ? 'success' : 'warning'} label={r.status} />
            {r.data_state === 'corrupted' && <div className="text-[10px] text-red-700 mt-0.5">data corrupted</div>}
          </div>
        ) },
        { key: 'used', label: 'Used by', render: (r) => (r.consumers || []).map((c) => <div key={c} className="text-[11px] text-slate-600">{c}</div>) },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => { setExpand(r.id); setNewSize(r.size_gb + 100) })}>Expand</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} title="Lab control: write data as a host application" onClick={stop(() => { setWrite(r); setGb(10) })}>Write data</button>
            {groupsOf(r).map((g) => (
              <button key={g} type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Remove ${r.id} from ${g}`}
                onClick={stop(() => call('remove_volumes_from_sg', { storage_group: g, volume_ids: [r.id] }, 'Volume removed from group'))}>Remove from {g}</button>
            ))}
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('delete_volume', { volume_id: r.id }, 'Volume deleted'))}>Delete</button>
          </div>
        ) },
      ]} rows={st.volumes || []} searchKeys={['id']} />
      <SimModal shellClass="de-shell" open={create} onClose={() => setCreate(false)} title="Create volumes"
        footer={<Footer onCancel={() => setCreate(false)} okLabel="Create" disabled={busy}
          onOk={() => { call('create_volume', { size_gb: size, count, storage_group: sg || undefined }, 'Volume created'); setCreate(false) }} />}>
        <Field label="Size (GB)"><input aria-label="Volume size (GB)" type="number" className={inputCls} value={size} onChange={(e) => setSize(Number(e.target.value))} /></Field>
        <Field label="Number of volumes"><input aria-label="Number of volumes" type="number" className={inputCls} value={count} onChange={(e) => setCount(Number(e.target.value))} /></Field>
        <Field label="Storage group (optional)">
          <select aria-label="Volume storage group" className={inputCls} value={sg} onChange={(e) => setSg(e.target.value)}>
            <option value="">— none —</option>
            {(st.storage_groups || []).map((g) => <option key={g.name}>{g.name}</option>)}
          </select>
        </Field>
      </SimModal>
      <SimModal shellClass="de-shell" open={!!expand} onClose={() => setExpand(null)} title={`Expand volume ${expand || ''}`}
        footer={<Footer onCancel={() => setExpand(null)} okLabel="Expand" disabled={busy}
          onOk={() => { call('expand_volume', { volume_id: expand, size_gb: newSize }, 'Volume expanded'); setExpand(null) }} />}>
        <Field label="New size (GB)"><input aria-label="New volume size (GB)" type="number" className={inputCls} value={newSize} onChange={(e) => setNewSize(Number(e.target.value))} /></Field>
      </SimModal>
      <SimModal shellClass="de-shell" open={!!write} onClose={() => setWrite(null)} title={`Write data — ${write?.id || ''}`}
        footer={<Footer onCancel={() => setWrite(null)} okLabel="Write" disabled={busy}
          onOk={() => {
            const g = groupsOf(write)[0]
            call('simulate_write', { storage_group: g, gb }, 'Data written')
            setWrite(null)
          }} />}>
        <p className="text-xs text-slate-500">Lab control: writes data to the volume's first storage group as a host application would.</p>
        <Field label="Amount (GB)"><input aria-label="Amount to write (GB)" type="number" className={inputCls} value={gb} onChange={(e) => setGb(Number(e.target.value))} /></Field>
      </SimModal>
    </div>
  )
}

/* ── Hosts ─────────────────────────────────────────────────────────────── */

function Hosts({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [create, setCreate] = useState(false)
  const [name, setName] = useState('')
  const [wwn, setWwn] = useState('')
  const [type, setType] = useState('Linux')
  const [addFor, setAddFor] = useState(null)
  const [wwn2, setWwn2] = useState('')
  const view = (h) => st.derived?.hosts?.[h] || { luns: [], blockers: [], paths: 0 }
  return (
    <div className="space-y-3">
      <Header title="Hosts" note="A host is an initiator group: the WWPNs of its HBAs. The array evaluates what each host can see on every refresh.">
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => { setName(''); setWwn(''); setType('Linux'); setCreate(true) }}><Plus size={14} /> Register host</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'Host', sortable: true },
        { key: 'host_type', label: 'Type' },
        { key: 'initiators', label: 'Initiators', render: (r) => (
          <div className="space-y-0.5">
            {r.initiators.map((w) => (
              <div key={w} className="font-mono text-[11px] flex items-center gap-1">
                {w} <span className="text-slate-500">· logged in to {(st.derived?.logins?.[r.name]?.[w] || []).join(', ') || 'no port'}</span>
                <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Remove initiator ${w} from ${r.name}`}
                  onClick={stop(() => call('remove_initiator', { host: r.name, initiator: w }, 'Initiator removed'))}>×</button>
              </div>
            ))}
          </div>
        ) },
        { key: 'sees', label: 'Sees', render: (r) => {
          const v = view(r.name)
          return (
            <div className="text-[11px]">
              {v.luns.map((l) => <div key={l.volume}>LUN {l.volume} ({l.size_gb} GB){l.write_enabled ? '' : ' · read-only'}{l.discovered ? '' : ' · not rescanned'}</div>)}
              {!v.luns.length && <div className="text-slate-500">no LUNs</div>}
              <div className="text-slate-500">{v.paths} path(s)</div>
              {v.blockers.map((b, i) => <div key={i} className="text-amber-700">{b}</div>)}
            </div>
          )
        } },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy} title="Lab control: rescan the host's SCSI bus" onClick={stop(() => call('rescan_host', { host: r.name }, 'Host rescanned'))}>Rescan host</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => { setAddFor(r.name); setWwn2('') })}>Add initiator</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('delete_host', { name: r.name }, 'Host deleted'))}>Delete</button>
          </div>
        ) },
      ]} rows={(st.hosts || []).map((h) => ({ ...h, id: h.name }))} searchKeys={['name']} />
      <SimModal shellClass="de-shell" open={create} onClose={() => setCreate(false)} title="Register host"
        footer={<Footer onCancel={() => setCreate(false)} okLabel="Register" disabled={busy || !name.trim() || !wwn.trim()}
          onOk={() => { call('create_host', { name: name.trim(), initiators: [wwn.trim()], host_type: type }, 'Host registered'); setCreate(false) }} />}>
        <Field label="Host name"><input aria-label="Host name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Initiator WWPN"><input aria-label="Initiator WWPN" className={inputCls} placeholder="10:00:00:00:c9:aa:bb:03" value={wwn} onChange={(e) => setWwn(e.target.value)} /></Field>
        <Field label="Host type"><select aria-label="Host type" className={inputCls} value={type} onChange={(e) => setType(e.target.value)}><option>Linux</option><option>Windows</option><option>VMware</option></select></Field>
      </SimModal>
      <SimModal shellClass="de-shell" open={!!addFor} onClose={() => setAddFor(null)} title={`Add initiator — ${addFor || ''}`}
        footer={<Footer onCancel={() => setAddFor(null)} okLabel="Add" disabled={busy || !wwn2.trim()}
          onOk={() => { call('add_initiator', { host: addFor, initiator: wwn2.trim() }, 'Initiator added'); setAddFor(null) }} />}>
        <Field label="Initiator WWPN"><input aria-label="New initiator WWPN" className={inputCls} value={wwn2} onChange={(e) => setWwn2(e.target.value)} /></Field>
      </SimModal>
    </div>
  )
}

/* ── Fabric zoning ─────────────────────────────────────────────────────── */

function Zoning({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [open, setOpen] = useState(false)
  const [ini, setIni] = useState('')
  const [port, setPort] = useState('')
  const known = [...new Set((st.hosts || []).flatMap((h) => h.initiators))]
  return (
    <div className="space-y-3">
      <Header title="Fabric zoning" note="An initiator can log in to a front-end port only through an active zone. Zones live on the SAN switches; this view stands in for them.">
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => { setIni(known[0] || ''); setPort((st.ports || [])[0]?.id || ''); setOpen(true) }}><Plus size={14} /> Create zone</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'Zone', sortable: true },
        { key: 'initiator', label: 'Initiator', render: (r) => <span className="font-mono text-[11px]">{r.initiator}</span> },
        { key: 'host', label: 'Host', render: (r) => (st.hosts || []).find((h) => h.initiators.includes(r.initiator))?.name || 'unknown' },
        { key: 'port', label: 'Front-end port' },
        { key: 'active', label: 'State', render: (r) => <SimStatusBadge status={r.active ? 'success' : 'warning'} label={r.active ? 'active' : 'inactive'} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => call('set_zone_active', { name: r.name, active: !r.active }, 'Zone updated'))}>{r.active ? 'Deactivate' : 'Activate'}</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('delete_zone', { name: r.name }, 'Zone deleted'))}>Delete</button>
          </div>
        ) },
      ]} rows={(st.zones || []).map((z) => ({ ...z, id: z.name }))} searchKeys={['name', 'initiator', 'port']} emptyMessage="No zones." />
      <SimModal shellClass="de-shell" open={open} onClose={() => setOpen(false)} title="Create zone"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Create" disabled={busy || !ini || !port}
          onOk={() => { call('create_zone', { initiator: ini, port }, 'Zone created'); setOpen(false) }} />}>
        <Field label="Initiator WWPN"><input aria-label="Zone initiator" list="de-wwns" className={inputCls} value={ini} onChange={(e) => setIni(e.target.value)} /></Field>
        <datalist id="de-wwns">{known.map((w) => <option key={w} value={w} />)}</datalist>
        <Field label="Front-end port"><select aria-label="Zone port" className={inputCls} value={port} onChange={(e) => setPort(e.target.value)}>{(st.ports || []).map((p) => <option key={p.id}>{p.id}</option>)}</select></Field>
      </SimModal>
    </div>
  )
}

/* ── Port groups and ports ─────────────────────────────────────────────── */

function PortGroups({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [ports, setPorts] = useState([])
  const [addFor, setAddFor] = useState(null)
  const [pick, setPick] = useState('')
  const toggle = (p) => setPorts((c) => (c.includes(p) ? c.filter((x) => x !== p) : [...c, p]))
  return (
    <div className="space-y-3">
      <Header title="Port groups">
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => { setName(''); setPorts([]); setOpen(true) }}><Plus size={14} /> Create port group</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'Port group', sortable: true },
        { key: 'ports', label: 'Ports', render: (r) => r.ports.map((p) => (
          <span key={p} className="inline-flex items-center gap-1 mr-2 text-xs">
            <span className={st.ports.find((x) => x.id === p)?.status === 'online' ? '' : 'text-red-700'}>{p}</span>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Remove ${p} from ${r.name}`} onClick={stop(() => call('remove_port', { port_group: r.name, port: p }, 'Port removed'))}>×</button>
          </span>
        )) },
        { key: 'mv', label: 'Used by', render: (r) => (st.masking_views || []).filter((m) => m.port_group === r.name).map((m) => m.name).join(', ') || '—' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => { setAddFor(r.name); setPick((st.ports || []).find((p) => !r.ports.includes(p.id))?.id || '') })}>Add port</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('delete_port_group', { name: r.name }, 'Port group deleted'))}>Delete</button>
          </div>
        ) },
      ]} rows={(st.port_groups || []).map((g) => ({ ...g, id: g.name }))} searchKeys={['name']} />
      <SimModal shellClass="de-shell" open={open} onClose={() => setOpen(false)} title="Create port group"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Create" disabled={busy || !name.trim() || !ports.length}
          onOk={() => { call('create_port_group', { name: name.trim(), ports }, 'Port group created'); setOpen(false) }} />}>
        <Field label="Name"><input aria-label="Port group name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <fieldset className="mt-3 text-sm"><legend>Ports</legend>
          {(st.ports || []).map((p) => <label key={p.id} className="mr-4"><input type="checkbox" aria-label={`Port ${p.id}`} checked={ports.includes(p.id)} onChange={() => toggle(p.id)} /> {p.id}</label>)}
        </fieldset>
      </SimModal>
      <SimModal shellClass="de-shell" open={!!addFor} onClose={() => setAddFor(null)} title={`Add port — ${addFor || ''}`}
        footer={<Footer onCancel={() => setAddFor(null)} okLabel="Add" disabled={busy || !pick}
          onOk={() => { call('add_port', { port_group: addFor, port: pick }, 'Port added'); setAddFor(null) }} />}>
        <Field label="Port"><select aria-label="Port to add" className={inputCls} value={pick} onChange={(e) => setPick(e.target.value)}>{(st.ports || []).map((p) => <option key={p.id}>{p.id}</option>)}</select></Field>
      </SimModal>
    </div>
  )
}

function Ports({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  return (
    <div className="space-y-3">
      <Header title="Front-end ports" note="Enabling or disabling a port is an Admin action." />
      <SimDataTable columns={[
        { key: 'id', label: 'Port', sortable: true },
        { key: 'director', label: 'Director', sortable: true },
        { key: 'speed', label: 'Speed' },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'online' ? 'success' : 'error'} label={r.status} /> },
        { key: 'groups', label: 'Port groups', render: (r) => (st.port_groups || []).filter((g) => g.ports.includes(r.id)).map((g) => g.name).join(', ') || '—' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => call('set_port_status', { port: r.id, status: r.status === 'online' ? 'offline' : 'online' }, 'Port updated'))}>
            {r.status === 'online' ? 'Disable' : 'Enable'}
          </button>
        ) },
      ]} rows={(st.ports || []).map((p) => ({ ...p }))} searchKeys={['id']} />
    </div>
  )
}

/* ── Masking views ─────────────────────────────────────────────────────── */

function MaskingViews({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [sg, setSg] = useState('')
  const [host, setHost] = useState('')
  const [pg, setPg] = useState('')
  return (
    <div className="space-y-3">
      <Header title="Masking views" note="A masking view binds a storage group, a host and a port group. 'Validation' is what the host actually gets.">
        <button type="button" className="de-btn-primary" disabled={busy}
          onClick={() => { setName(''); setSg((st.storage_groups || [])[0]?.name || ''); setHost((st.hosts || [])[0]?.name || ''); setPg((st.port_groups || [])[0]?.name || ''); setOpen(true) }}><Plus size={14} /> Create masking view</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'Masking view', sortable: true },
        { key: 'storage_group', label: 'Storage group', sortable: true },
        { key: 'host', label: 'Host', sortable: true },
        { key: 'port_group', label: 'Port group', sortable: true },
        { key: 'validation', label: 'Validation', render: (r) => {
          const v = st.derived?.hosts?.[r.host]
          const mine = v?.blockers?.filter((b) => b.startsWith(`${r.name}:`)) || []
          if (mine.length) return <div className="text-[11px] text-amber-700">{mine.map((b) => <div key={b}>{b.replace(`${r.name}: `, '')}</div>)}</div>
          return <SimStatusBadge status="success" label={`${v?.luns?.filter((l) => l.mask === r.name).length || 0} LUN(s) visible`} />
        } },
        { key: 'actions', label: 'Actions', render: (r) => (
          <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={stop(() => call('delete_masking_view', { name: r.name }, 'Masking view deleted'))}>Delete</button>
        ) },
      ]} rows={(st.masking_views || []).map((v) => ({ ...v, id: v.name }))} searchKeys={['name', 'host']} />
      <SimModal shellClass="de-shell" open={open} onClose={() => setOpen(false)} title="Create masking view"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Create" disabled={busy || !name.trim()}
          onOk={() => { call('create_masking_view', { name: name.trim(), storage_group: sg, host, port_group: pg }, 'Masking view created'); setOpen(false) }} />}>
        <Field label="Name"><input aria-label="Masking view name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Storage group"><select aria-label="Masking view storage group" className={inputCls} value={sg} onChange={(e) => setSg(e.target.value)}>{(st.storage_groups || []).map((g) => <option key={g.name}>{g.name}</option>)}</select></Field>
        <Field label="Host"><select aria-label="Masking view host" className={inputCls} value={host} onChange={(e) => setHost(e.target.value)}>{(st.hosts || []).map((h) => <option key={h.name}>{h.name}</option>)}</select></Field>
        <Field label="Port group"><select aria-label="Masking view port group" className={inputCls} value={pg} onChange={(e) => setPg(e.target.value)}>{(st.port_groups || []).map((p) => <option key={p.name}>{p.name}</option>)}</select></Field>
      </SimModal>
    </div>
  )
}

/* ── SnapVX ────────────────────────────────────────────────────────────── */

function Snapshots({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [open, setOpen] = useState(false)
  const [sg, setSg] = useState('')
  const [name, setName] = useState('')
  const [ttl, setTtl] = useState('')
  const [linkFor, setLinkFor] = useState(null)
  const [target, setTarget] = useState('')
  const [copy, setCopy] = useState(false)
  const key = (r) => ({ storage_group: r.storage_group, name: r.name, generation: r.generation })
  return (
    <div className="space-y-3">
      <Header title="Snapshots (SnapVX)" note="Generation 0 is the newest. A snapshot with linked targets or an active restore cannot be terminated.">
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => { setSg((st.storage_groups || [])[0]?.name || ''); setName(''); setTtl(''); setOpen(true) }}><Plus size={14} /> Create snapshot</button>
      </Header>
      <SimDataTable columns={[
        { key: 'storage_group', label: 'Storage group', sortable: true },
        { key: 'name', label: 'Snapshot', sortable: true },
        { key: 'generation', label: 'Gen', sortable: true },
        { key: 'created', label: 'Created' },
        { key: 'allocated_gb', label: 'Allocated', render: (r) => `${r.allocated_gb} GB` },
        { key: 'links', label: 'Linked to', render: (r) => r.links.map((l) => `${l.target_sg} (${l.mode})`).join(', ') || '—' },
        { key: 'restored', label: 'Restore', render: (r) => (r.restored ? <SimStatusBadge status="warning" label="active" /> : '—') },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy} onClick={stop(() => { setLinkFor(r); setTarget((st.storage_groups || []).find((g) => g.name !== r.storage_group)?.name || ''); setCopy(false) })}>Link</button>
            {r.links.map((l) => (
              <button key={l.target_sg} type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Unlink ${r.name} gen ${r.generation} from ${l.target_sg}`}
                onClick={stop(() => call('unlink_snapshot', { ...key(r), target_sg: l.target_sg }, 'Snapshot unlinked'))}>Unlink {l.target_sg}</button>
            ))}
            {r.restored
              ? <button type="button" className="de-btn-sm" disabled={busy} aria-label={`Terminate restore of ${r.name} gen ${r.generation}`} onClick={stop(() => call('terminate_restore', key(r), 'Restore terminated'))}>Terminate restore</button>
              : <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Restore ${r.name} gen ${r.generation}`} onClick={stop(() => call('restore_snapshot', key(r), 'Snapshot restored'))}>Restore</button>}
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Terminate ${r.name} gen ${r.generation}`} onClick={stop(() => call('terminate_snapshot', key(r), 'Snapshot terminated'))}>Terminate</button>
          </div>
        ) },
      ]} rows={(st.snapshots || []).map((s) => ({ ...s, id: `${s.storage_group}/${s.name}/${s.generation}` }))} searchKeys={['name', 'storage_group']} emptyMessage="No snapshots." />
      <SimModal shellClass="de-shell" open={open} onClose={() => setOpen(false)} title="Create snapshot"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Create" disabled={busy || !name.trim()}
          onOk={() => { call('create_snapshot', { storage_group: sg, name: name.trim(), ttl_hours: ttl || undefined }, 'Snapshot created'); setOpen(false) }} />}>
        <Field label="Storage group"><select aria-label="Snapshot storage group" className={inputCls} value={sg} onChange={(e) => setSg(e.target.value)}>{(st.storage_groups || []).map((g) => <option key={g.name}>{g.name}</option>)}</select></Field>
        <Field label="Snapshot name"><input aria-label="Snapshot name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Time to live (hours, optional)"><input aria-label="Snapshot lifetime (hours)" type="number" className={inputCls} value={ttl} onChange={(e) => setTtl(e.target.value)} /></Field>
      </SimModal>
      <SimModal shellClass="de-shell" open={!!linkFor} onClose={() => setLinkFor(null)} title={`Link ${linkFor?.name || ''} gen ${linkFor?.generation ?? ''}`}
        footer={<Footer onCancel={() => setLinkFor(null)} okLabel="Link" disabled={busy || !target}
          onOk={() => { call('link_snapshot', { ...key(linkFor), target_sg: target, copy }, 'Snapshot linked'); setLinkFor(null) }} />}>
        <Field label="Target storage group"><select aria-label="Link target storage group" className={inputCls} value={target} onChange={(e) => setTarget(e.target.value)}>{(st.storage_groups || []).map((g) => <option key={g.name}>{g.name}</option>)}</select></Field>
        <label className="block text-sm mt-3"><input type="checkbox" aria-label="Full copy" checked={copy} onChange={(e) => setCopy(e.target.checked)} /> Full copy (uses pool space)</label>
        <p className="text-[11px] text-slate-500 mt-2">The target needs the same number of volumes with the same sizes as the source.</p>
      </SimModal>
    </div>
  )
}

/* ── SRDF ──────────────────────────────────────────────────────────────── */

const SRDF_TONE = { Synchronized: 'success', Consistent: 'success', SyncInProg: 'info', Suspended: 'warning', Split: 'warning', 'Failed Over': 'warning', Partitioned: 'error' }

function Srdf({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const op = (name, action, label, cls = 'de-btn-sm') => (
    <button key={action} type="button" className={cls} disabled={busy} aria-label={`${label} ${name}`} onClick={stop(() => call(action, { name }, `${label} done`))}>{label}</button>
  )
  const dr = st.remote?.hosts?.[0]?.name || 'dr01'
  const drLuns = (st.remote?.masking_views || []).filter((v) => v.host === dr).flatMap((v) => {
    const sg = (st.remote.storage_groups || []).find((g) => g.name === v.storage_group)
    return (st.remote.volumes || []).filter((x) => sg?.volumes.includes(x.id))
  })
  return (
    <div className="space-y-4">
      <Header title="SRDF groups" note="R1 is the production array, R2 the DR array. Failover makes R2 writable and R1 read-only." />
      <SimDataTable columns={[
        { key: 'name', label: 'RDF group', sortable: true },
        { key: 'remote_array', label: 'Remote array' },
        { key: 'mode', label: 'Mode', render: (r) => (
          <select aria-label={`Mode of ${r.name}`} className="border rounded px-1 py-0.5 text-xs" value={r.mode} disabled={busy}
            onChange={(e) => call('srdf_set_mode', { name: r.name, mode: e.target.value }, 'Mode updated')}><option>Synchronous</option><option>Asynchronous</option></select>
        ) },
        { key: 'pairs', label: 'Pairs', render: (r) => r.pairs.map((p) => `${p.local_volume}→${p.remote_volume}`).join(', ') },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={SRDF_TONE[r.state] || 'info'} label={r.state} /> },
        { key: 'link', label: 'RDF link', render: (r) => <SimStatusBadge status={r.link === 'online' ? 'success' : 'error'} label={r.link} /> },
        { key: 'owed', label: 'To copy', render: (r) => `${r.pairs.reduce((a, p) => a + p.invalids_gb, 0)} GB` },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            {op(r.name, 'srdf_suspend', 'Suspend', 'de-btn-sm de-btn-outline')}
            {op(r.name, 'srdf_resume', 'Resume')}
            {op(r.name, 'srdf_split', 'Split', 'de-btn-sm de-btn-outline')}
            {op(r.name, 'srdf_establish', 'Establish')}
            {op(r.name, 'srdf_failover', 'Failover', 'de-btn-sm de-btn-outline')}
            {op(r.name, 'srdf_failback', 'Failback')}
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} title="Lab control: the WAN circuit"
              onClick={stop(() => call('srdf_link', { name: r.name, status: r.link === 'online' ? 'offline' : 'online' }, 'Link updated'))}>
              {r.link === 'online' ? 'Fail the link' : 'Repair link'}
            </button>
          </div>
        ) },
      ]} rows={(st.srdf || []).map((g) => ({ ...g, id: g.name }))} searchKeys={['name']} />
      <div className="de-panel p-3" data-testid="de-remote">
        <h3 className="font-semibold text-sm">DR site — host {dr}</h3>
        <p className="text-xs text-slate-500 mt-1">What the DR host sees on array {st.remote?.array}.</p>
        <ul className="mt-2 text-sm">
          {drLuns.map((v) => <li key={v.id}>LUN {v.id} ({v.size_gb} GB) — {v.write_enabled ? <strong className="text-emerald-700">write enabled</strong> : <span className="text-slate-600">read-only (R2)</span>}</li>)}
          {!drLuns.length && <li className="text-slate-500">no LUNs</li>}
        </ul>
      </div>
    </div>
  )
}

/* ── VMware connections ────────────────────────────────────────────────── */

function VmwareConnections({ st }) {
  const vm = st.vmware || { hosts: [], datastores: [] }
  const hostName = (id) => (vm.hosts.find((h) => h.id === id)?.name || id).split('.')[0]
  const tone = (d) => (!d.accessible ? ['error', 'Inaccessible'] : d.read_only || Object.values(d.host_status || {}).some((x) => x.state !== 'ok') ? ['warning', 'Degraded'] : ['success', 'Accessible'])
  return (
    <div className="space-y-5" data-testid="de-vmware">
      <Header title="VMware connections" note="ESXi hosts registered on this array and the VMFS datastores built on its volumes. This view is live: it reflects the vCenter of this lab." />
      <SimDataTable columns={[
        { key: 'name', label: 'ESXi host', sortable: true },
        { key: 'dell_host', label: 'Array host' },
        { key: 'wwn', label: 'HBA WWPN', render: (r) => <span className="font-mono text-[11px]">{r.wwn}</span> },
        { key: 'paths', label: 'Live paths' },
        { key: 'volumes', label: 'Volumes presented', render: (r) => r.volumes.join(', ') || '—' },
        { key: 'blockers', label: 'Blockers', render: (r) => (r.blockers.length ? <span className="text-[11px] text-amber-700">{r.blockers[0]}</span> : '—') },
      ]} rows={vm.hosts} searchKeys={['name']} />
      <SimDataTable columns={[
        { key: 'name', label: 'Datastore', sortable: true },
        { key: 'backing', label: 'Backed by', render: (r) => <span className="font-mono text-[11px]">volume {r.backing.lun}</span> },
        { key: 'state', label: 'State', render: (r) => { const [t, l] = tone(r); return <div><SimStatusBadge status={t} label={l} />{r.reason && <div className="text-[10px] text-slate-500 mt-0.5 max-w-[260px]">{r.reason}</div>}</div> } },
        { key: 'hosts', label: 'Mounted on', render: (r) => (r.mounted_hosts || []).map(hostName).join(', ') || 'no host' },
        { key: 'cap', label: 'Free / capacity', render: (r) => `${r.free_gb} / ${r.capacity_gb} GB` },
        { key: 'vms', label: 'Virtual machines', render: (r) => (r.vms || []).map((v) => <div key={v.name} className="text-xs">{v.name} <span className="text-slate-500">· {v.power}{v.storage_state !== 'ok' ? ` · ${v.storage_state}` : ''}</span></div>) },
      ]} rows={vm.datastores} searchKeys={['name']} emptyMessage="No datastore is built on this array." />
    </div>
  )
}

/* ── Performance / simulator controls ──────────────────────────────────── */

function Performance({ st }) {
  const p = st.derived?.performance || { storage_groups: {} }
  return (
    <div className="space-y-3">
      <Header title="Performance" note={`The array is delivering ${p.array_iops} IOPS (${p.utilization_pct}% of its ${p.budget} budget). Above ~80% every group slows down.`} />
      <SimDataTable columns={[
        { key: 'name', label: 'Storage group' }, { key: 'slo', label: 'Service level' }, { key: 'demand', label: 'Demand IOPS' },
        { key: 'iops', label: 'Delivered IOPS' },
        { key: 'throttled', label: 'Host I/O limit', render: (r) => (r.throttled ? <SimStatusBadge status="warning" label="throttling" /> : '—') },
        { key: 'latency', label: 'Response', render: (r) => <SimStatusBadge status={r.meets ? 'success' : 'error'} label={`${r.latency} ms`} /> },
      ]} rows={Object.entries(p.storage_groups).map(([name, v]) => ({ id: name, name, slo: v.slo, demand: v.demand_iops, iops: v.iops, throttled: v.throttled, latency: v.latency_ms, meets: v.meets_slo }))} searchKeys={['name']} />
    </div>
  )
}

function Simulator({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [hours, setHours] = useState(1)
  const [sg, setSg] = useState('')
  const [gb, setGb] = useState(10)
  return (
    <div className="space-y-4">
      <Header title="Lab controls" note="These stand in for the passage of time and for events on hosts. They are not Unisphere features." />
      <div className="de-panel p-3 flex items-end gap-2 flex-wrap">
        <label className="text-sm">Advance modelled time (hours)
          <input aria-label="Hours to advance" type="number" className="block mt-1 border rounded px-2 py-1.5 text-sm w-28" value={hours} onChange={(e) => setHours(Number(e.target.value))} />
        </label>
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => call('advance_time', { hours }, 'Time advanced')}>Advance time</button>
        <span className="text-xs text-slate-500">Lets SRDF copy, and expires snapshots with a lifetime. Modelled clock: hour {st.clock_h}.</span>
      </div>
      <div className="de-panel p-3 flex items-end gap-2 flex-wrap">
        <label className="text-sm">Storage group
          <select aria-label="Write storage group" className="block mt-1 border rounded px-2 py-1.5 text-sm" value={sg || (st.storage_groups || [])[0]?.name || ''} onChange={(e) => setSg(e.target.value)}>{(st.storage_groups || []).map((g) => <option key={g.name}>{g.name}</option>)}</select>
        </label>
        <label className="text-sm">Amount (GB)
          <input aria-label="Write amount (GB)" type="number" className="block mt-1 border rounded px-2 py-1.5 text-sm w-28" value={gb} onChange={(e) => setGb(Number(e.target.value))} />
        </label>
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => call('simulate_write', { storage_group: sg || (st.storage_groups || [])[0]?.name, gb }, 'Data written')}>Write data</button>
        <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} onClick={() => call('inject_corruption', { storage_group: sg || (st.storage_groups || [])[0]?.name }, 'Corruption injected')}>Corrupt this group</button>
      </div>
    </div>
  )
}

/* ── Security ──────────────────────────────────────────────────────────── */

function Security({ st, busy, ...ctx }) {
  const call = useCall(ctx)
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [role, setRole] = useState('Monitor')
  const me = st.session?.user
  const ROLES = ['Monitor', 'StorageAdmin', 'SecurityAdmin', 'Admin']
  return (
    <div className="space-y-3">
      <Header title="Security" note={`Signed in as ${me} (${st.session?.role}). Monitor is read-only; StorageAdmin cannot manage ports or users; SecurityAdmin manages users only.`}>
        <button type="button" className="de-btn-primary" disabled={busy} onClick={() => { setName(''); setRole('Monitor'); setOpen(true) }}><Plus size={14} /> Add user</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'User', sortable: true },
        { key: 'role', label: 'Role', render: (r) => (
          <select aria-label={`Role for ${r.name}`} className="border rounded px-1 py-0.5 text-xs" value={r.role} disabled={busy}
            onChange={(e) => call('modify_user', { name: r.name, role: e.target.value }, 'Role updated')}>{ROLES.map((x) => <option key={x}>{x}</option>)}</select>
        ) },
        { key: 'locked', label: 'Status', render: (r) => <SimStatusBadge status={r.locked ? 'error' : 'success'} label={r.locked ? 'locked' : 'active'} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="de-btn-sm" disabled={busy || r.locked || r.name === me} aria-label={`Sign in as ${r.name}`} title="Lab control: switch the console to this account" onClick={stop(() => call('switch_user', { name: r.name }, `Signed in as ${r.name}`))}>Switch user</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`${r.locked ? 'Unlock' : 'Lock'} ${r.name}`} onClick={stop(() => call(r.locked ? 'unlock_user' : 'lock_user', { name: r.name }, r.locked ? 'User unlocked' : 'User locked'))}>{r.locked ? 'Unlock' : 'Lock'}</button>
            <button type="button" className="de-btn-sm de-btn-outline" disabled={busy} aria-label={`Delete user ${r.name}`} onClick={stop(() => call('delete_user', { name: r.name }, 'User deleted'))}>Delete</button>
          </div>
        ) },
      ]} rows={(st.users || []).map((u) => ({ ...u, id: u.name }))} searchKeys={['name']} />
      <h3 className="font-semibold text-sm pt-2">Refused actions</h3>
      <SimDataTable columns={[
        { key: 'time', label: 'Time' }, { key: 'user', label: 'User' }, { key: 'role', label: 'Role' }, { key: 'action', label: 'Action' }, { key: 'message', label: 'Reason' },
      ]} rows={(st.auth_denials || []).map((d, i) => ({ ...d, id: i }))} searchKeys={['action']} emptyMessage="No refused actions." />
      <SimModal shellClass="de-shell" open={open} onClose={() => setOpen(false)} title="Add user"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Create" disabled={busy || !name.trim()}
          onOk={() => { call('create_user', { name: name.trim(), role }, 'User created'); setOpen(false) }} />}>
        <Field label="User name"><input aria-label="User name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Role"><select aria-label="New user role" className={inputCls} value={role} onChange={(e) => setRole(e.target.value)}>{ROLES.map((x) => <option key={x}>{x}</option>)}</select></Field>
      </SimModal>
    </div>
  )
}

function Activity({ st }) {
  return (
    <div className="space-y-3">
      <Header title="Activity" />
      <SimDataTable columns={[
        { key: 'time', label: 'Time', sortable: true },
        { key: 'severity', label: 'Severity', render: (r) => <SimStatusBadge status={r.severity === 'success' ? 'success' : r.severity === 'warning' ? 'warning' : 'info'} label={r.severity} /> },
        { key: 'message', label: 'Message', sortable: true },
      ]} rows={(st.activity_log || []).map((e, i) => ({ ...e, id: i }))} searchKeys={['message']} emptyMessage="No activity yet." />
    </div>
  )
}

export function renderDellEmcPage({ nav, st, sessionId, busy, run }) {
  const props = { st, sessionId, busy, run }
  const platform = renderPlatformPage({ nav, ...props })
  if (platform) return platform
  switch (nav) {
    case 'dashboard': return <Dashboard st={st} />
    case 'arrays': return <Arrays {...props} />
    case 'storage-groups': return <StorageGroups {...props} />
    case 'volumes': return <Volumes {...props} />
    case 'hosts': return <Hosts {...props} />
    case 'zoning': return <Zoning {...props} />
    case 'port-groups': return <PortGroups {...props} />
    case 'masking-views': return <MaskingViews {...props} />
    case 'snapshots': return <Snapshots {...props} />
    case 'srdf': return <Srdf {...props} />
    case 'ports': return <Ports {...props} />
    case 'vmware': return <VmwareConnections st={st} />
    case 'performance': return <Performance st={st} />
    case 'simulator': return <Simulator {...props} />
    case 'security': return <Security {...props} />
    case 'activity': return <Activity st={st} />
    default: return null
  }
}
