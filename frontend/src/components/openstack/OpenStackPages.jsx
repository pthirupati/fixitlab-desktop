import { useState } from 'react'
import { Plus } from 'lucide-react'
import { SimDataTable, SimModal, SimStatusBadge } from '../sim/shared'
import { OpForm, opFor } from './OpenStackOps'

/* Horizon-style resource pages for graded labs. Every button opens the SAME operation form the Operations page and the
   `openstack` CLI use (one engine action each), pre-filled from the row, so the console, the shell and the grader can
   never disagree. Row menus are plain selects so they are keyboard- and screen-reader-friendly. */

const tone = (s) => (s === 'ACTIVE' || s === 'up' || s === 'available' || s === 'in-use' ? 'success' : (s === 'ERROR' || s === 'SHUTOFF' || s === 'DOWN' || s === 'error' ? 'error' : 'pending'))
const primary = 'os-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-sm'

export function useActionForm({ st, sessionId, run }) {
  const [form, setForm] = useState(null)
  const open = (action, preset) => setForm({ action, preset })
  const modal = form ? (
    <SimModal open onClose={() => setForm(null)} title={opFor(form.action)?.label || form.action} width="max-w-xl">
      <OpForm op={opFor(form.action)} st={st} sessionId={sessionId} run={run} preset={form.preset} onDone={() => setForm(null)} />
    </SimModal>
  ) : null
  return { open, modal }
}

function RowMenu({ label, items, onPick }) {
  return (
    <select aria-label={label} className="text-xs border border-slate-300 rounded px-1 py-1 bg-white text-slate-900" value=""
      onChange={(e) => { const it = items.find((i) => i.key === e.target.value); if (it) onPick(it) }}>
      <option value="">More actions…</option>
      {items.map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}
    </select>
  )
}

const subnetsOf = (st) => (st.networks || []).flatMap((n) => (n.subnets || []).map((s) => ({ ...s, network: n.name, project: n.project })))

export function GradedInstances({ st, ui, busy, onStart, onStop }) {
  const items = (r) => [
    { key: 'resize', label: 'Resize', action: 'resize_instance', preset: { instance: r.name } },
    { key: 'reboot', label: 'Hard reboot', action: 'reboot_instance', preset: { instance: r.name } },
    { key: 'migrate', label: 'Live migrate', action: 'live_migrate', preset: { instance: r.name } },
    { key: 'addsg', label: 'Add security group', action: 'add_server_sg', preset: { instance: r.name } },
    { key: 'rmsg', label: 'Remove security group', action: 'remove_server_sg', preset: { instance: r.name } },
    { key: 'assoc', label: 'Associate floating IP', action: 'associate_floating_ip', preset: { instance: r.name } },
    { key: 'disassoc', label: 'Disassociate floating IP', action: 'disassociate_floating_ip', preset: r.floating_ip ? { address: r.floating_ip } : {} },
    { key: 'attach', label: 'Attach volume', action: 'attach_volume', preset: { instance: r.name } },
    { key: 'delete', label: 'Delete instance', action: 'delete_instance', preset: { instance: r.name } },
  ]
  return (
    <div>
      <div className="flex justify-end mb-3">
        <button type="button" className={primary} onClick={() => ui.open('create_instance')} disabled={busy}><Plus size={14} /> Launch Instance</button>
      </div>
      <SimDataTable searchKeys={['name', 'private_ip', 'floating_ip']} rows={st.instances || []} columns={[
        { key: 'name', label: 'Instance Name', sortable: true },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.status)} label={r.status} /> },
        { key: 'flavor', label: 'Flavor', sortable: true },
        { key: 'private_ip', label: 'Network / IP', sortable: true, render: (r) => `${r.network}: ${r.private_ip || '—'}${r.floating_ip ? `, ${r.floating_ip}` : ''}` },
        { key: 'security_groups', label: 'Security Groups', render: (r) => (r.security_groups || []).join(', ') },
        { key: 'host', label: 'Host / Key', render: (r) => `${r.host || '—'} / ${r.key_name || '—'}` },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1 items-center">
            <button type="button" className="text-xs text-red-700 underline" onClick={(e) => { e.stopPropagation(); onStart(r) }} disabled={busy}>Start</button>
            <button type="button" className="text-xs text-red-700 underline" onClick={(e) => { e.stopPropagation(); onStop(r) }} disabled={busy}>Stop</button>
            <RowMenu label={`More actions for ${r.name}`} items={items(r)} onPick={(it) => ui.open(it.action, it.preset)} />
          </div>) },
      ]} />
      {(st.instances || []).filter((i) => i.fault).map((i) => (
        <div key={i.id} className="mt-2 text-xs bg-red-50 border border-red-200 text-red-900 rounded px-3 py-2">
          <strong>{i.name}</strong> fault: {i.fault.message}
        </div>
      ))}
    </div>
  )
}

export function GradedNetworks({ st, ui, busy }) {
  return (
    <div className="space-y-3">
      <div className="flex justify-end gap-2">
        <button type="button" className={primary} onClick={() => ui.open('create_network')} disabled={busy}><Plus size={14} /> Create Network</button>
        <button type="button" className={primary} onClick={() => ui.open('create_subnet')} disabled={busy}><Plus size={14} /> Create Subnet</button>
      </div>
      <SimDataTable searchKeys={['name']} rows={st.networks || []} columns={[
        { key: 'name', label: 'Network Name', sortable: true },
        { key: 'project', label: 'Project' },
        { key: 'external', label: 'External', render: (r) => (r.external ? 'Yes' : 'No') },
        { key: 'status', label: 'Status' },
        { key: 'subnets', label: 'Subnets', render: (r) => (r.subnets || []).map((s) => `${s.name} ${s.cidr}`).join('; ') || 'none' },
      ]} />
      <h3 className="text-sm font-semibold pt-2">Subnets</h3>
      <SimDataTable searchKeys={['name', 'cidr']} rows={subnetsOf(st)} columns={[
        { key: 'name', label: 'Name' }, { key: 'network', label: 'Network' }, { key: 'cidr', label: 'CIDR' },
        { key: 'gateway', label: 'Gateway', render: (r) => r.gateway || 'none' },
        { key: 'enable_dhcp', label: 'DHCP', render: (r) => (r.enable_dhcp ? 'on' : 'off') },
        { key: 'pools', label: 'Allocation pools', render: (r) => (r.pools || []).map((p) => `${p.start}-${p.end}`).join(', ') || 'none' },
        { key: 'actions', label: '', render: (r) => <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('set_subnet', { subnet: r.name })}>Edit</button> },
      ]} />
    </div>
  )
}

export function GradedRouters({ st, ui, busy }) {
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <button type="button" className={primary} onClick={() => ui.open('create_router')} disabled={busy}><Plus size={14} /> Create Router</button>
      </div>
      <SimDataTable searchKeys={['name']} rows={st.routers || []} columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.admin_state === false ? 'DOWN' : r.status)} label={r.admin_state === false ? 'DOWN' : r.status} /> },
        { key: 'admin_state', label: 'Admin state', render: (r) => (r.admin_state === false ? 'Down' : 'Up') },
        { key: 'external_network', label: 'External network', render: (r) => r.external_network || 'none' },
        { key: 'interfaces', label: 'Interfaces', render: (r) => (r.interfaces || []).map((i) => `${i.subnet} (${i.ip})`).join(', ') || 'none' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-2">
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('add_router_interface', { router: r.name })}>Add interface</button>
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('remove_router_interface', { router: r.name })}>Remove interface</button>
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('set_router_gateway', { router: r.name, network: r.external_network || 'public' })}>Gateway</button>
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('set_router', { router: r.name, mode: r.admin_state === false ? 'enable' : 'disable' })}>{r.admin_state === false ? 'Enable' : 'Disable'}</button>
          </div>) },
      ]} />
    </div>
  )
}

export function GradedSecurityGroups({ st, ui, busy }) {
  const [sel, setSel] = useState('')
  const groups = st.security_groups || []
  const cur = groups.find((g) => g.name === (sel || groups[0]?.name))
  const ports = (r) => (r.port_min ? (r.port_min === r.port_max ? `${r.port_min}` : `${r.port_min}-${r.port_max}`) : 'any')
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <button type="button" className={primary} onClick={() => ui.open('create_security_group')} disabled={busy}><Plus size={14} /> Create Security Group</button>
      </div>
      <SimDataTable searchKeys={['name']} rows={groups} columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'rules', label: 'Rules', render: (r) => (r.rules || []).length },
        { key: 'used', label: 'Used by', render: (r) => (st.instances || []).filter((i) => (i.security_groups || []).includes(r.name)).map((i) => i.name).join(', ') || 'no server' },
        { key: 'actions', label: 'Actions', render: (r) => <button type="button" className="text-xs text-red-700 underline" onClick={() => setSel(r.name)}>Manage rules</button> },
      ]} />
      {cur && (
        <div data-testid="os-sg-rules">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-sm font-semibold">Rules of {cur.name}</h3>
            <button type="button" className={primary} onClick={() => ui.open('add_security_group_rule', { name: cur.name })}><Plus size={14} /> Add Rule</button>
          </div>
          <SimDataTable searchKeys={['remote', 'protocol']} rows={cur.rules || []} columns={[
            { key: 'direction', label: 'Direction' }, { key: 'protocol', label: 'Protocol' },
            { key: 'ports', label: 'Port range', render: ports }, { key: 'remote', label: 'Remote prefix' },
            { key: 'id', label: 'Rule ID', render: (r) => <span className="font-mono text-[11px]">{r.id}</span> },
            { key: 'actions', label: '', render: (r) => <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('delete_security_group_rule', { rule_id: r.id })}>Delete rule</button> },
          ]} />
        </div>
      )}
    </div>
  )
}

export function GradedFloatingIps({ st, ui, busy }) {
  const name = (id) => (st.instances || []).find((i) => i.id === id)?.name
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <button type="button" className={primary} onClick={() => ui.open('allocate_floating_ip')} disabled={busy}><Plus size={14} /> Allocate IP To Project</button>
      </div>
      <SimDataTable searchKeys={['address']} rows={st.floating_ips || []} columns={[
        { key: 'address', label: 'IP Address', sortable: true }, { key: 'pool', label: 'Pool' },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.status)} label={r.status} /> },
        { key: 'instance', label: 'Mapped instance', render: (r) => name(r.instance) || '—' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-2">
            {r.instance
              ? <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('disassociate_floating_ip', { address: r.address })}>Disassociate</button>
              : <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('associate_floating_ip', { address: r.address })}>Associate</button>}
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('release_floating_ip', { address: r.address })}>Release</button>
          </div>) },
      ]} />
    </div>
  )
}

export function GradedVolumes({ st, ui, busy }) {
  const host = (id) => (st.instances || []).find((i) => i.id === id)?.name
  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <button type="button" className={primary} onClick={() => ui.open('create_volume')} disabled={busy}><Plus size={14} /> Create Volume</button>
      </div>
      <SimDataTable searchKeys={['name']} rows={st.volumes || []} columns={[
        { key: 'name', label: 'Volume Name', sortable: true }, { key: 'size_gb', label: 'Size (GiB)', sortable: true },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.status)} label={r.status} /> },
        { key: 'attached_to', label: 'Attached to', render: (r) => (r.attached_to ? `${host(r.attached_to) || r.attached_to} on ${r.device}` : '—') },
        { key: 'actions', label: 'Actions', render: (r) => (
          <RowMenu label={`More actions for ${r.name}`} onPick={(it) => ui.open(it.action, it.preset)} items={[
            { key: 'attach', label: 'Attach to instance', action: 'attach_volume', preset: { volume: r.name } },
            { key: 'detach', label: 'Detach', action: 'detach_volume', preset: { volume: r.name } },
            { key: 'extend', label: 'Extend volume', action: 'extend_volume', preset: { volume: r.name } },
            { key: 'snap', label: 'Create snapshot', action: 'create_volume_snapshot', preset: { volume: r.name, force: r.status === 'in-use' } },
            { key: 'delete', label: 'Delete volume', action: 'delete_volume', preset: { volume: r.name } }]} />) },
      ]} />
    </div>
  )
}

export function GradedSnapshots({ st, ui, busy }) {
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <button type="button" className={primary} onClick={() => ui.open('create_volume_snapshot')} disabled={busy}><Plus size={14} /> Create Volume Snapshot</button>
      </div>
      <SimDataTable searchKeys={['name', 'volume']} rows={st.volume_snapshots || []} columns={[
        { key: 'name', label: 'Name', sortable: true }, { key: 'volume', label: 'Volume' }, { key: 'size_gb', label: 'Size (GiB)' },
        { key: 'status', label: 'Status' }, { key: 'created', label: 'Created' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-2">
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('create_volume', { snapshot: r.name, size_gb: r.size_gb })}>Create volume</button>
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('delete_volume_snapshot', { snapshot: r.name })}>Delete</button>
          </div>) },
      ]} />
    </div>
  )
}

export function GradedImages({ st, ui }) {
  return (
    <div className="space-y-3">
      <p className="text-xs text-slate-600">Image upload is not modelled in this training cloud; visibility and sharing are.</p>
      <SimDataTable searchKeys={['name']} rows={st.images || []} columns={[
        { key: 'name', label: 'Image', sortable: true }, { key: 'status', label: 'Status' }, { key: 'owner', label: 'Owner' },
        { key: 'visibility', label: 'Visibility' }, { key: 'size_gb', label: 'Size (GiB)' },
        { key: 'min', label: 'Min disk / RAM', render: (r) => `${r.min_disk} GiB / ${r.min_ram} MiB` },
        { key: 'members', label: 'Shared with', render: (r) => (r.members || []).map((m) => `${m.project} (${m.status})`).join(', ') || '—' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-2">
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('set_image', { image: r.name, visibility: r.visibility })}>Visibility</button>
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('share_image', { image: r.name })}>Share</button>
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('set_image_member_status', { image: r.name })}>Accept / reject</button>
          </div>) },
      ]} />
    </div>
  )
}

export function GradedKeyPairs({ st, ui, busy }) {
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <button type="button" className={primary} onClick={() => ui.open('create_keypair')} disabled={busy}><Plus size={14} /> Create Key Pair</button>
      </div>
      <SimDataTable searchKeys={['name']} rows={st.keypairs || []} columns={[
        { key: 'name', label: 'Name', sortable: true }, { key: 'type', label: 'Type' }, { key: 'fingerprint', label: 'Fingerprint', render: (r) => <span className="font-mono text-[11px]">{r.fingerprint}</span> },
        { key: 'actions', label: '', render: (r) => <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('delete_keypair', { name: r.name })}>Delete</button> },
      ]} />
    </div>
  )
}

export function GradedStacks({ st, ui, busy }) {
  const server = (id) => (st.instances || []).find((i) => i.id === id)?.name
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <button type="button" className={primary} onClick={() => ui.open('create_heat_stack')} disabled={busy}><Plus size={14} /> Launch Stack</button>
      </div>
      <SimDataTable searchKeys={['name']} rows={st.heat_stacks || []} columns={[
        { key: 'name', label: 'Stack Name', sortable: true },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status.endsWith('COMPLETE') ? 'success' : (r.status.endsWith('FAILED') ? 'error' : 'pending')} label={r.status} /> },
        { key: 'parameters', label: 'Parameters', render: (r) => Object.entries(r.parameters || {}).map(([k, v]) => `${k}=${v}`).join(', ') },
        { key: 'server', label: 'Server', render: (r) => server(r.server) || '—' },
        { key: 'reason', label: 'Status reason' },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-2">
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('update_heat_stack', { name: r.name, ...r.parameters })}>Update</button>
            <button type="button" className="text-xs text-red-700 underline" onClick={() => ui.open('delete_heat_stack', { name: r.name })}>Delete</button>
          </div>) },
      ]} />
    </div>
  )
}
