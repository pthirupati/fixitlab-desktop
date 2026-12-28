import { useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import { useConfirm } from '../../../hooks/useConfirm'

// Detail page shared by the Azure and Google Cloud consoles. Everything shown is read from the engine state, and every
// button calls an engine action; the engine decides whether it is allowed.

const KINDS = {
  azure: {
    resource_groups: { label: 'Resource group', del: 'resource_group' },
    vms: { label: 'Virtual machine' },
    disks: { label: 'Disk', del: 'disk' },
    vnets: { label: 'Virtual network', del: 'vnet' },
    nsgs: { label: 'Network security group', del: 'nsg' },
    public_ips: { label: 'Public IP address', del: 'public_ip' },
    load_balancers: { label: 'Load balancer', del: 'load_balancer' },
    storage_accounts: { label: 'Storage account', del: 'storage_account' },
    key_vaults: { label: 'Key vault', del: 'key_vault' },
    snapshots: { label: 'Snapshot', del: 'snapshot' },
    vmss: { label: 'Scale set' },
    web_apps: { label: 'App Service' },
    function_apps: { label: 'Function app' },
    container_apps: { label: 'Container app' },
    aks_clusters: { label: 'Kubernetes service' },
    cosmos_accounts: { label: 'Azure Cosmos DB account' },
    firewalls: { label: 'Firewall' },
    vpn_gateways: { label: 'VPN gateway' },
  },
  gcp: {
    instances: { label: 'VM instance' },
    disks: { label: 'Disk', del: 'disk' },
    snapshots: { label: 'Snapshot', del: 'snapshot' },
    networks: { label: 'VPC network', del: 'network' },
    firewall_rules: { label: 'Firewall rule' },
    forwarding_rules: { label: 'Forwarding rule', del: 'forwarding_rule' },
    buckets: { label: 'Bucket' },
    gke_clusters: { label: 'GKE cluster' },
    cloud_sql_instances: { label: 'Cloud SQL instance' },
    cloud_run_services: { label: 'Cloud Run service' },
    cloud_functions: { label: 'Cloud Function' },
    pubsub_topics: { label: 'Pub/Sub topic' },
    secrets: { label: 'Secret' },
    armor_policies: { label: 'Cloud Armor policy' },
    spanner_instances: { label: 'Spanner instance' },
    bigquery_datasets: { label: 'BigQuery dataset' },
    http_load_balancers: { label: 'Load balancer' },
    instance_groups: { label: 'Instance group' },
    service_accounts: { label: 'Service account' },
  },
}

export const rowName = (row) => String(row?.name || row?.dataset_id || row?.id || row?.email || '')

/** Which state collection holds this exact row (used to open a global-search hit). */
export function collectionOf(provider, st, row) {
  return Object.keys(KINDS[provider]).find((key) => Array.isArray(st?.[key]) && st[key].includes(row)) || null
}

/** Resources that reference, or are referenced by, this one: [{ collection, row }]. */
export function relatedResources(provider, collection, row, st) {
  const out = []
  const add = (key, match) => (st?.[key] || []).filter(match).forEach((r) => out.push({ collection: key, row: r }))
  const name = rowName(row)
  if (provider === 'azure') {
    if (collection === 'resource_groups') Object.keys(KINDS.azure).filter((k) => k !== 'resource_groups').forEach((k) => add(k, (r) => r.resource_group === name))
    else if (row.resource_group) add('resource_groups', (r) => r.name === row.resource_group)
    if (collection === 'vms') {
      add('disks', (d) => d.attached_to === name)
      add('public_ips', (p) => p.attached_to === name)
      add('vnets', (v) => v.name === row.vnet)
      add('nsgs', (n) => n.name === row.nsg || n.name === row.nic_nsg)
    }
    if (collection === 'disks' || collection === 'public_ips') add('vms', (v) => v.name === row.attached_to)
    if (collection === 'public_ips') add('load_balancers', (l) => l.name === row.attached_to)
    if (collection === 'vnets') add('vms', (v) => v.vnet === name)
    if (collection === 'nsgs') {
      add('vms', (v) => v.nsg === name || v.nic_nsg === name)
      add('vnets', (v) => (v.subnets || []).some((s) => s.nsg === name))
    }
    if (collection === 'snapshots') add('disks', (d) => d.name === row.source_disk)
  } else {
    if (collection === 'instances') {
      add('disks', (d) => d.attached_to === name)
      add('networks', (n) => n.name === row.network)
      add('firewall_rules', (f) => f.network === row.network && (!(f.target_tags || []).length || f.target_tags.some((t) => (row.tags || []).includes(t))))
    }
    if (collection === 'disks') {
      add('instances', (i) => i.name === row.attached_to)
      add('snapshots', (s) => s.source_disk === name)
    }
    if (collection === 'networks') {
      add('instances', (i) => i.network === name)
      add('firewall_rules', (f) => f.network === name)
    }
    if (collection === 'firewall_rules') add('networks', (n) => n.name === row.network)
    if (collection === 'snapshots') add('disks', (d) => d.name === row.source_disk)
  }
  return out
}

const title = (key) => key.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())
const scalar = (v) => v === null || ['string', 'number', 'boolean'].includes(typeof v)
const shown = (v) => {
  if (v === null || v === '') return '-'
  if (typeof v === 'boolean') return v ? 'Yes' : 'No'
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}
const SECRET = /password|secret_value|^value$|^payload$|^data$|private_key|token/i

function properties(row) {
  return Object.entries(row).filter(([k, v]) => !k.startsWith('_') && !SECRET.test(k) && v !== undefined
    && (scalar(v) || (Array.isArray(v) && v.every(scalar)) || (v && typeof v === 'object' && !Array.isArray(v))))
    .map(([k, v]) => [k, Array.isArray(v) ? (v.join(', ') || '-') : v])
}

function SubTable({ name, rows }) {
  const cols = [...new Set(rows.flatMap((r) => Object.keys(r)))].filter((k) => !k.startsWith('_') && !SECRET.test(k)).slice(0, 7)
  return (
    <div className="mt-4">
      <h3 className="text-sm font-semibold mb-1">{title(name)} ({rows.length})</h3>
      <div className="overflow-x-auto border border-slate-200 rounded">
        <table className="w-full text-xs">
          <thead><tr className="bg-slate-50 text-left">{cols.map((c) => <th key={c} className="px-2 py-1">{title(c)}</th>)}</tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={r.id || r.name || i} className="border-t border-slate-200">{cols.map((c) => <td key={c} className="px-2 py-1">{shown(r[c] ?? null)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function PickAndRun({ label, options, button, disabled, onRun }) {
  const [value, setValue] = useState('')
  const picked = value || options[0] || ''
  return (
    <span className="inline-flex items-center gap-1">
      <select aria-label={label} className="border border-slate-300 rounded px-1 py-1 text-xs" value={picked} onChange={(e) => setValue(e.target.value)}>
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
      <button type="button" className="border border-slate-400 rounded px-2 py-1 text-xs disabled:opacity-50" disabled={disabled || !picked} onClick={() => onRun(picked)}>{button}</button>
    </span>
  )
}

export default function CloudResourceDetail({ provider, collection, name, st, busy, sizes = [], onBack, onOpen, onAction }) {
  const [tab, setTab] = useState('overview')
  const { confirm, ConfirmPortal } = useConfirm()
  const kind = KINDS[provider][collection] || { label: title(collection) }
  const row = (st?.[collection] || []).find((r) => rowName(r) === name)

  const back = (
    <button type="button" className="inline-flex items-center gap-1 text-xs text-sky-700 hover:underline" onClick={onBack}>
      <ArrowLeft size={12} /> Back to list
    </button>
  )
  if (!row) {
    return (
      <div className="space-y-2 text-slate-800" data-testid="cloud-detail">
        {back}
        <p className="text-sm">{kind.label} &quot;{name}&quot; no longer exists.</p>
      </div>
    )
  }

  const related = relatedResources(provider, collection, row, st)
  const events = (st.activity_log || st.events || []).filter((e) => String(e.operation || e.message || '').includes(name))
  const nested = Object.entries(row).filter(([, v]) => Array.isArray(v) && v.length && v.every((x) => x && typeof x === 'object'))
  const vmsKey = provider === 'azure' ? 'vms' : 'instances'
  const vmNames = (st[vmsKey] || []).map((v) => v.name)

  const button = (label, action, payload, extra = {}) => (
    <button key={label} type="button" disabled={busy} className={`border rounded px-2 py-1 text-xs disabled:opacity-50 ${extra.danger ? 'border-red-400 text-red-700' : 'border-slate-400'}`}
      onClick={async () => {
        if (extra.confirm && !(await confirm({ message: extra.confirm, danger: true, confirmLabel: label }))) return
        onAction(action, payload)
        if (extra.leave) onBack()
      }}>
      {label}
    </button>
  )

  const actions = []
  const ask = `Delete ${kind.label.toLowerCase()} "${name}"?${collection === 'resource_groups' ? ' Everything inside it is deleted too.' : ''}`
  if (collection === 'vms') {
    const id = { vm_name: name, name }
    if (row.power_state !== 'running') actions.push(button('Start', 'start_vm', id))
    if (row.power_state === 'running') actions.push(button('Stop', 'stop_vm', id))
    actions.push(button('Restart', 'restart_vm', id))
    if (sizes.length) actions.push(<PickAndRun key="resize" label="New size" options={sizes} button="Resize" disabled={busy} onRun={(size) => onAction('resize_vm', { vm_name: name, size })} />)
    const free = (st.disks || []).filter((d) => !d.attached_to).map((d) => d.name)
    if (free.length) actions.push(<PickAndRun key="disk" label="Data disk" options={free} button="Attach disk" disabled={busy} onRun={(disk) => onAction('attach_disk', { vm_name: name, disk_name: disk })} />)
    if (!st.graded) actions.push(button('Delete', 'delete_vm', id, { danger: true, confirm: ask }))
  }
  if (collection === 'instances') {
    const id = { instance_name: name, name }
    if (row.status !== 'RUNNING') actions.push(button('Start', 'start_instance', id))
    if (row.status === 'RUNNING') actions.push(button('Stop', 'stop_instance', id))
    actions.push(button('Reset', 'reset_instance', id))
    if (sizes.length) actions.push(<PickAndRun key="resize" label="New machine type" options={sizes} button="Change type" disabled={busy} onRun={(type) => onAction('set_machine_type', { instance_name: name, machine_type: type })} />)
    const free = (st.disks || []).filter((d) => !d.attached_to).map((d) => d.name)
    if (free.length) actions.push(<PickAndRun key="disk" label="Data disk" options={free} button="Attach disk" disabled={busy} onRun={(disk) => onAction('attach_disk', { instance_name: name, disk_name: disk, mode: 'rw' })} />)
    if (!st.graded) actions.push(button('Delete', 'delete_instance', id, { danger: true, confirm: ask }))
  }
  if (collection === 'disks') {
    if (row.attached_to && !row.os_disk && !row.boot) actions.push(button('Detach', 'detach_disk', { disk_name: name }))
    if (!row.attached_to && vmNames.length) {
      actions.push(<PickAndRun key="attach" label="Attach to" options={vmNames} button="Attach" disabled={busy}
        onRun={(vm) => onAction('attach_disk', provider === 'azure' ? { vm_name: vm, disk_name: name } : { instance_name: vm, disk_name: name, mode: 'rw' })} />)
    }
    actions.push(button('Snapshot', provider === 'azure' ? 'snapshot_disk' : 'create_snapshot', { disk_name: name, name: `${name}-snap` }))
  }
  if (provider === 'azure' && collection === 'public_ips') {
    if (row.attached_to) actions.push(button('Disassociate', 'disassociate_public_ip', { name }))
    else if (vmNames.length) actions.push(<PickAndRun key="assoc" label="Virtual machine" options={vmNames} button="Associate" disabled={busy} onRun={(vm) => onAction('associate_public_ip', { name, vm_name: vm })} />)
  }
  if (provider === 'gcp' && collection === 'firewall_rules' && !row.system) {
    actions.push(button('Delete', 'delete_firewall_rule', { name }, { danger: true, confirm: ask, leave: true }))
  }
  if (kind.del && !st.graded) actions.push(button('Delete', 'delete_resource', { kind: kind.del, name }, { danger: true, confirm: ask }))

  const tabs = [['overview', 'Overview'], ['related', `Related (${related.length})`], ['activity', 'Activity'], ['json', 'JSON']]

  return (
    <div className="bg-white border border-slate-200 rounded p-4 text-slate-800" data-testid="cloud-detail">
      {back}
      <h2 className="text-lg font-semibold mt-1">{name}</h2>
      <p className="text-xs text-slate-500">{kind.label}</p>
      <div className="flex flex-wrap gap-2 items-center mt-3">
        {actions}
        {!actions.length && <span className="text-xs text-slate-500">No actions are simulated for this resource here; use the list page or Cloud Shell.</span>}
      </div>
      <div className="flex gap-3 border-b border-slate-200 mt-4 text-sm" role="tablist">
        {tabs.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
            className={`pb-1 ${tab === key ? 'border-b-2 border-sky-600 font-semibold' : 'text-slate-500'}`}>{label}</button>
        ))}
      </div>
      {tab === 'overview' && (
        <>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 mt-3 text-xs">
            {properties(row).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3 border-b border-slate-100 py-1">
                <dt className="text-slate-500">{title(k)}</dt>
                <dd className="font-mono text-right break-all">{shown(v)}</dd>
              </div>
            ))}
          </dl>
          {nested.map(([k, v]) => <SubTable key={k} name={k} rows={v} />)}
        </>
      )}
      {tab === 'related' && (
        <ul className="mt-3 text-xs space-y-1">
          {related.map(({ collection: key, row: r }) => (
            <li key={`${key}/${rowName(r)}`}>
              <span className="text-slate-500">{KINDS[provider][key]?.label || title(key)}: </span>
              <button type="button" className="text-sky-700 hover:underline font-mono" onClick={() => onOpen(key, rowName(r))}>{rowName(r)}</button>
            </li>
          ))}
          {!related.length && <li className="text-slate-500">Nothing is linked to this resource.</li>}
        </ul>
      )}
      {tab === 'activity' && (
        <ul className="mt-3 text-xs space-y-1">
          {events.map((e, i) => <li key={`${e.time}-${i}`}><span className="text-slate-500">{e.time}</span> {e.operation || e.message}</li>)}
          {!events.length && <li className="text-slate-500">No recorded activity for this resource.</li>}
        </ul>
      )}
      {tab === 'json' && <pre className="mt-3 text-xs bg-slate-50 p-3 rounded overflow-auto">{JSON.stringify(row, (k, v) => (SECRET.test(k) ? '********' : v), 2)}</pre>}
      <ConfirmPortal />
    </div>
  )
}
