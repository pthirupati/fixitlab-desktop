import { useState } from 'react'
import { Plus } from 'lucide-react'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { netappApi } from '../../api/netapp'

/* FlexGroups, ONTAP S3 and SVM-DR. Every row comes from the cluster's own SVMs, aggregates and peers; the backend
   validates every request (see netapp_v2_facades.py for what is and is not modelled). */

const inputCls = 'w-full mt-1 border rounded px-2 py-1.5 text-sm'
const Field = ({ label, children }) => <label className="block text-sm mt-3 first:mt-0">{label}{children}</label>

function Footer({ onCancel, onOk, okLabel, disabled }) {
  return (
    <>
      <button type="button" className="text-sm px-3" onClick={onCancel}>Cancel</button>
      <button type="button" className="na-btn-primary" disabled={disabled} onClick={onOk}>{okLabel}</button>
    </>
  )
}

function Header({ title, note, children }) {
  return (
    <div>
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        <div className="flex gap-2">{children}</div>
      </div>
      {note && <p className="text-xs text-slate-500 mt-1">{note}</p>}
    </div>
  )
}

const act = (fn) => (e) => { e?.stopPropagation?.(); fn() }

function FlexGroups({ st, busy, run, sessionId }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [svm, setSvm] = useState('')
  const [aggrs, setAggrs] = useState([])
  const [size, setSize] = useState(500)
  const [resize, setResize] = useState(null)
  const [rSize, setRSize] = useState(0)
  const svms = (st.svms || []).map((s) => s.name)
  const aggregates = (st.aggregates || []).map((a) => a.name)
  const toggle = (a) => setAggrs((cur) => (cur.includes(a) ? cur.filter((x) => x !== a) : [...cur, a]))
  const doAct = (action, payload, msg) => act(() => run(() => netappApi.action(sessionId, action, payload), msg))
  return (
    <div className="space-y-3" data-testid="na-flexgroups">
      <Header title="FlexGroup volumes" note="A FlexGroup draws an even share of its size from each selected aggregate. Mounting/exporting a FlexGroup and constituent rebalancing are not simulated.">
        <button type="button" className="na-btn-primary flex items-center gap-1" disabled={busy}
          onClick={() => { setName(''); setSvm(svms[0] || ''); setAggrs(aggregates.slice(0, 1)); setSize(500); setOpen(true) }}><Plus size={14} /> Create FlexGroup</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'svm', label: 'SVM' },
        { key: 'aggregates', label: 'Aggregates', render: (r) => r.aggregates.join(', ') },
        { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
        { key: 'constituents', label: 'Constituents' },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={r.state === 'online' ? 'success' : 'error'} label={r.state} /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="na-btn-sm" disabled={busy} onClick={(e) => { e.stopPropagation(); setResize(r.name); setRSize(r.size_gb * 2) }}>Resize</button>
            {r.state === 'online'
              ? <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} onClick={doAct('offline_flexgroup', { name: r.name }, 'FlexGroup offline')}>Offline</button>
              : <>
                <button type="button" className="na-btn-sm" disabled={busy} onClick={doAct('online_flexgroup', { name: r.name }, 'FlexGroup online')}>Online</button>
                <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} onClick={doAct('delete_flexgroup', { name: r.name }, 'FlexGroup deleted')}>Delete</button>
              </>}
          </div>
        ) },
      ]} searchKeys={['name', 'svm']} rows={(st.flexgroups || []).map((f) => ({ ...f, id: f.name }))} emptyMessage="No FlexGroups yet. Create one to spread a volume over several aggregates." />
      <SimModal shellClass="na-shell" open={open} onClose={() => setOpen(false)} title="Create FlexGroup"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Create" disabled={busy || !name.trim() || !aggrs.length}
          onOk={() => { run(() => netappApi.createFlexgroup(sessionId, { name: name.trim(), svm, aggregates: aggrs, size_gb: size }), 'FlexGroup created'); setOpen(false) }} />}>
        <Field label="Name"><input aria-label="FlexGroup name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Storage VM">
          <select aria-label="FlexGroup storage VM" className={inputCls} value={svm} onChange={(e) => setSvm(e.target.value)}>{svms.map((s) => <option key={s}>{s}</option>)}</select>
        </Field>
        <fieldset className="mt-3 text-sm"><legend>Aggregates</legend>
          {aggregates.map((a) => (
            <label key={a} className="mr-4"><input type="checkbox" aria-label={`Aggregate ${a}`} checked={aggrs.includes(a)} onChange={() => toggle(a)} /> {a}</label>
          ))}
        </fieldset>
        <Field label="Total size (GB)"><input aria-label="FlexGroup size (GB)" type="number" className={inputCls} value={size} onChange={(e) => setSize(Number(e.target.value))} /></Field>
      </SimModal>
      <SimModal shellClass="na-shell" open={!!resize} onClose={() => setResize(null)} title={`Resize FlexGroup — ${resize || ''}`}
        footer={<Footer onCancel={() => setResize(null)} okLabel="Resize" disabled={busy}
          onOk={() => { run(() => netappApi.action(sessionId, 'resize_flexgroup', { name: resize, size_gb: rSize }), 'FlexGroup resized'); setResize(null) }} />}>
        <Field label="New size (GB)"><input aria-label="New FlexGroup size (GB)" type="number" className={inputCls} value={rSize} onChange={(e) => setRSize(Number(e.target.value))} /></Field>
      </SimModal>
    </div>
  )
}

function S3({ st, busy, run, sessionId }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [svm, setSvm] = useState('')
  const [aggr, setAggr] = useState('')
  const [cap, setCap] = useState(100)
  const [ver, setVer] = useState(false)
  const [up, setUp] = useState(null)
  const [upGb, setUpGb] = useState(1)
  const [upN, setUpN] = useState(100)
  const svms = (st.svms || []).map((s) => s.name)
  const aggregates = (st.aggregates || []).map((a) => a.name)
  const s3Svms = (st.svms || []).filter((s) => (s.protocols || []).includes('s3')).map((s) => s.name)
  return (
    <div className="space-y-3" data-testid="na-s3">
      <Header title="ONTAP S3" note={s3Svms.length ? `S3 is enabled on: ${s3Svms.join(', ')}.` : 'No storage VM allows S3 yet — enable it under Storage VMs first. Users, keys and policies are not simulated.'}>
        <button type="button" className="na-btn-primary flex items-center gap-1" disabled={busy}
          onClick={() => { setName(''); setSvm(s3Svms[0] || svms[0] || ''); setAggr(aggregates[0] || ''); setCap(100); setVer(false); setOpen(true) }}><Plus size={14} /> Create bucket</button>
      </Header>
      <SimDataTable columns={[
        { key: 'name', label: 'Bucket', sortable: true },
        { key: 'svm', label: 'SVM' },
        { key: 'aggregate', label: 'Aggregate' },
        { key: 'use', label: 'Used / capacity', render: (r) => `${r.used_gb} / ${r.capacity_gb} GB` },
        { key: 'objects', label: 'Objects' },
        { key: 'versioning', label: 'Versioning', render: (r) => (
          <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} aria-label={`${r.versioning ? 'Suspend' : 'Enable'} versioning on ${r.name}`}
            onClick={act(() => run(() => netappApi.action(sessionId, 'set_s3_versioning', { name: r.name, svm: r.svm, enabled: !r.versioning }), 'Versioning updated'))}>{r.versioning ? 'On — suspend' : 'Off — enable'}</button>
        ) },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            <button type="button" className="na-btn-sm" title="Simulator: upload objects as a client application" disabled={busy}
              onClick={(e) => { e.stopPropagation(); setUp(r) }}>Upload objects</button>
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy}
              onClick={act(() => run(() => netappApi.action(sessionId, 'delete_s3_bucket', { name: r.name, svm: r.svm }), 'Bucket deleted'))}>Delete</button>
          </div>
        ) },
      ]} searchKeys={['name', 'svm']} rows={(st.s3_buckets || []).map((b) => ({ ...b, id: `${b.svm}/${b.name}` }))} emptyMessage="No buckets yet." />
      <SimModal shellClass="na-shell" open={open} onClose={() => setOpen(false)} title="Create S3 bucket"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Create" disabled={busy || !name.trim()}
          onOk={() => { run(() => netappApi.action(sessionId, 'create_s3_bucket', { name: name.trim(), svm, aggregate: aggr, capacity_gb: cap, versioning: ver }), 'Bucket created'); setOpen(false) }} />}>
        <Field label="Bucket name"><input aria-label="Bucket name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Storage VM"><select aria-label="Bucket storage VM" className={inputCls} value={svm} onChange={(e) => setSvm(e.target.value)}>{svms.map((s) => <option key={s}>{s}</option>)}</select></Field>
        <Field label="Aggregate"><select aria-label="Bucket aggregate" className={inputCls} value={aggr} onChange={(e) => setAggr(e.target.value)}>{aggregates.map((a) => <option key={a}>{a}</option>)}</select></Field>
        <Field label="Capacity (GB)"><input aria-label="Bucket capacity (GB)" type="number" className={inputCls} value={cap} onChange={(e) => setCap(Number(e.target.value))} /></Field>
        <label className="block text-sm mt-3"><input type="checkbox" aria-label="Enable versioning" checked={ver} onChange={(e) => setVer(e.target.checked)} /> Enable versioning</label>
      </SimModal>
      <SimModal shellClass="na-shell" open={!!up} onClose={() => setUp(null)} title={`Upload objects — ${up?.name || ''}`}
        footer={<Footer onCancel={() => setUp(null)} okLabel="Upload" disabled={busy}
          onOk={() => { run(() => netappApi.action(sessionId, 's3_put_objects', { name: up.name, svm: up.svm, gb: upGb, objects: upN }), 'Objects uploaded'); setUp(null) }} />}>
        <Field label="Objects"><input aria-label="Objects to upload" type="number" className={inputCls} value={upN} onChange={(e) => setUpN(Number(e.target.value))} /></Field>
        <Field label="Total size (GB)"><input aria-label="Upload size (GB)" type="number" className={inputCls} value={upGb} onChange={(e) => setUpGb(Number(e.target.value))} /></Field>
      </SimModal>
    </div>
  )
}

const DR_TONE = { snapmirrored: 'success', uninitialized: 'warning', 'broken-off': 'error' }

function SvmDr({ st, busy, run, sessionId }) {
  const [open, setOpen] = useState(false)
  const [src, setSrc] = useState('')
  const [dst, setDst] = useState('')
  const svms = (st.svms || []).map((s) => s.name)
  const call = (action, id, msg) => act(() => run(() => netappApi.action(sessionId, action, { id }), msg))
  return (
    <div className="space-y-3" data-testid="na-svmdr">
      <Header title="SVM disaster recovery" note="Replicates a whole storage VM to another. Needs a snapmirror-capable SVM peer. Identity preserve/discard, LIF replication and lag growth are not simulated.">
        <button type="button" className="na-btn-primary flex items-center gap-1" disabled={busy}
          onClick={() => { setSrc(svms[0] || ''); setDst(svms[1] || svms[0] || ''); setOpen(true) }}><Plus size={14} /> Create relationship</button>
      </Header>
      <SimDataTable columns={[
        { key: 'source_svm', label: 'Source SVM' },
        { key: 'dest_svm', label: 'Destination SVM' },
        { key: 'state', label: 'State', render: (r) => <SimStatusBadge status={DR_TONE[r.state] || 'info'} label={r.state} /> },
        { key: 'lag_sec', label: 'Lag (s)', render: (r) => (r.lag_sec ?? '—') },
        { key: 'last_transfer', label: 'Last transfer' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 flex-wrap">
            {r.state === 'uninitialized' && <button type="button" className="na-btn-sm" disabled={busy} onClick={call('svm_dr_initialize', r.id, 'Baseline transferred')}>Initialize</button>}
            {r.state === 'snapmirrored' && <button type="button" className="na-btn-sm" disabled={busy} onClick={call('svm_dr_update', r.id, 'Update transferred')}>Update</button>}
            {r.state !== 'broken-off' && <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} onClick={call('svm_dr_failover', r.id, 'Failed over')}>Failover</button>}
            {r.state === 'broken-off' && <button type="button" className="na-btn-sm" disabled={busy} onClick={call('svm_dr_resync', r.id, 'Resynchronized')}>Resync</button>}
            <button type="button" className="na-btn-sm na-btn-outline" disabled={busy} onClick={call('delete_svm_dr', r.id, 'Relationship deleted')}>Delete</button>
          </div>
        ) },
      ]} searchKeys={['source_svm', 'dest_svm', 'state']} rows={st.svm_dr || []} emptyMessage="No SVM-DR relationships yet." />
      <SimModal shellClass="na-shell" open={open} onClose={() => setOpen(false)} title="Create SVM-DR relationship"
        footer={<Footer onCancel={() => setOpen(false)} okLabel="Create" disabled={busy || !src || !dst}
          onOk={() => { run(() => netappApi.action(sessionId, 'create_svm_dr', { source_svm: src, dest_svm: dst }), 'Relationship created'); setOpen(false) }} />}>
        <Field label="Source SVM"><select aria-label="DR source SVM" className={inputCls} value={src} onChange={(e) => setSrc(e.target.value)}>{svms.map((s) => <option key={s}>{s}</option>)}</select></Field>
        <Field label="Destination SVM"><select aria-label="DR destination SVM" className={inputCls} value={dst} onChange={(e) => setDst(e.target.value)}>{svms.map((s) => <option key={s}>{s}</option>)}</select></Field>
      </SimModal>
    </div>
  )
}

export function renderNetAppV2Page({ nav, st, sessionId, busy, run }) {
  const props = { st, sessionId, busy, run }
  if (nav === 'flexgroups') return <FlexGroups {...props} />
  if (nav === 's3') return <S3 {...props} />
  if (nav === 'svmdr') return <SvmDr {...props} />
  return null
}
