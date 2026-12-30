import { useEffect, useRef, useState } from 'react'
import { Play } from 'lucide-react'
import { openstackApi } from '../../api/openstack'
import { SimDataTable, SimStatusBadge } from '../sim/shared'
import { capLines } from '../../utils/capLines'
import { useTerminalKeys } from '../terminal/useTerminalKeys'
import { wordCompleter } from '../terminal/lineEditing'

/* Operator tools for the graded OpenStack labs: a cloud shell (the `openstack` CLI, plus ping/ssh/curl from the
   management bastion), forms for every engine action a fix needs, and read-only admin views (compute services,
   role assignments, quotas, subnets, image sharing). Every control calls the same engine action the CLI does. */

const names = (rows, key = 'name') => (rows || []).map((r) => r[key])

export const OPS = [
  { action: 'create_instance', group: 'Compute', label: 'Launch instance', fields: [
    { key: 'name', label: 'Name' }, { key: 'flavor', label: 'Flavor', opts: (st) => names(st.flavors), def: 'm1.small' },
    { key: 'image', label: 'Image', opts: (st) => names(st.images), def: 'ubuntu-22.04' },
    { key: 'network', label: 'Network', opts: (st) => names(st.networks), def: 'private' },
    { key: 'security_group', label: 'Security group' }, { key: 'key_name', label: 'Key pair' }] },
  { action: 'delete_instance', group: 'Compute', label: 'Delete instance', fields: [{ key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }] },
  { action: 'start_instance', group: 'Compute', label: 'Start instance', fields: [{ key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }] },
  { action: 'stop_instance', group: 'Compute', label: 'Stop instance', fields: [{ key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }] },
  { action: 'reboot_instance', group: 'Compute', label: 'Hard reboot instance', fields: [{ key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }] },
  { action: 'resize_instance', group: 'Compute', label: 'Resize instance', fields: [
    { key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }, { key: 'flavor', label: 'New flavor', opts: (st) => names(st.flavors) }] },
  { action: 'create_server_image', group: 'Compute', label: 'Create image of instance', fields: [
    { key: 'name', label: 'Instance', opts: (st) => names(st.instances) }, { key: 'image_name', label: 'Image name' }] },
  { action: 'rebuild_instance', group: 'Compute', label: 'Rebuild instance from image', fields: [
    { key: 'name', label: 'Instance', opts: (st) => names(st.instances) }, { key: 'image', label: 'Image', opts: (st) => names(st.images) }] },
  { action: 'attach_interface', group: 'Network', label: 'Attach interface to instance', fields: [
    { key: 'name', label: 'Instance', opts: (st) => names(st.instances) }] },
  { action: 'detach_interface', group: 'Network', label: 'Detach interface from instance', fields: [
    { key: 'name', label: 'Instance', opts: (st) => names(st.instances) }, { key: 'port', label: 'Interface', ph: 'nic1' }] },
  { action: 'live_migrate', group: 'Compute', label: 'Live migrate instance', fields: [
    { key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }, { key: 'host', label: 'Destination host (blank = scheduler)', opts: (st) => names(st.hosts) }] },
  { action: 'set_compute_service', group: 'Compute', label: 'Enable / disable nova-compute', fields: [
    { key: 'host', label: 'Host', opts: (st) => names(st.hosts) },
    { key: 'mode', label: 'Action', choices: ['enable', 'disable'], def: 'enable' }, { key: 'reason', label: 'Disable reason' }] },
  { action: 'attach_volume', group: 'Storage', label: 'Attach volume', fields: [
    { key: 'volume', label: 'Volume', opts: (st) => names(st.volumes) }, { key: 'instance', label: 'Instance', opts: (st) => names(st.instances) },
    { key: 'device', label: 'Device (optional)', ph: '/dev/vdb' }] },
  { action: 'detach_volume', group: 'Storage', label: 'Detach volume', fields: [{ key: 'volume', label: 'Volume', opts: (st) => names(st.volumes) }] },
  { action: 'create_volume', group: 'Storage', label: 'Create volume', fields: [
    { key: 'name', label: 'Name' }, { key: 'size_gb', label: 'Size (GiB)', type: 'number' },
    { key: 'snapshot', label: 'From snapshot (optional)', opts: (st) => names(st.volume_snapshots) }] },
  { action: 'extend_volume', group: 'Storage', label: 'Extend volume', fields: [
    { key: 'volume', label: 'Volume', opts: (st) => names(st.volumes) }, { key: 'size_gb', label: 'New size (GiB)', type: 'number' }] },
  { action: 'delete_volume', group: 'Storage', label: 'Delete volume', fields: [{ key: 'volume', label: 'Volume', opts: (st) => names(st.volumes) }] },
  { action: 'create_volume_snapshot', group: 'Storage', label: 'Create volume snapshot', fields: [
    { key: 'volume', label: 'Volume', opts: (st) => names(st.volumes) }, { key: 'snapshot_name', label: 'Snapshot name' },
    { key: 'force', label: 'Force (volume is in-use)', type: 'checkbox' }] },
  { action: 'delete_volume_snapshot', group: 'Storage', label: 'Delete snapshot', fields: [{ key: 'snapshot', label: 'Snapshot', opts: (st) => names(st.volume_snapshots) }] },
  { action: 'set_subnet', group: 'Network', label: 'Update subnet', fields: [
    { key: 'subnet', label: 'Subnet', opts: (st) => (st.networks || []).flatMap((n) => n.subnets.map((s) => s.name)) },
    { key: 'gateway', label: 'Gateway IP (or none)' }, { key: 'allocation_pool', label: 'Allocation pool', ph: 'start=10.0.0.10,end=10.0.0.100' },
    { key: 'no_allocation_pool', label: 'Replace existing pools', type: 'checkbox' }, { key: 'dhcp', label: 'DHCP', choices: ['', 'true', 'false'], def: '' }] },
  { action: 'set_router_gateway', group: 'Network', label: 'Set router external gateway', fields: [
    { key: 'router', label: 'Router', opts: (st) => names(st.routers) }, { key: 'network', label: 'External network (blank = clear)', opts: (st) => (st.networks || []).filter((n) => n.external).map((n) => n.name) }] },
  { action: 'add_router_interface', group: 'Network', label: 'Add router interface', fields: [
    { key: 'router', label: 'Router', opts: (st) => names(st.routers) }, { key: 'subnet', label: 'Subnet', opts: (st) => (st.networks || []).flatMap((n) => n.subnets.map((s) => s.name)) }] },
  { action: 'remove_router_interface', group: 'Network', label: 'Remove router interface', fields: [
    { key: 'router', label: 'Router', opts: (st) => names(st.routers) }, { key: 'subnet', label: 'Subnet', opts: (st) => (st.networks || []).flatMap((n) => n.subnets.map((s) => s.name)) }] },
  { action: 'allocate_floating_ip', group: 'Network', label: 'Allocate floating IP', fields: [{ key: 'pool', label: 'Pool', def: 'public' }] },
  { action: 'associate_floating_ip', group: 'Network', label: 'Associate floating IP', fields: [
    { key: 'address', label: 'Floating IP', opts: (st) => names(st.floating_ips, 'address') }, { key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }] },
  { action: 'disassociate_floating_ip', group: 'Network', label: 'Disassociate floating IP', fields: [{ key: 'address', label: 'Floating IP', opts: (st) => names(st.floating_ips, 'address') }] },
  { action: 'add_security_group_rule', group: 'Network', label: 'Add security group rule', fields: [
    { key: 'name', label: 'Security group', opts: (st) => names(st.security_groups) },
    { key: 'direction', label: 'Direction', choices: ['ingress', 'egress'], def: 'ingress' },
    { key: 'protocol', label: 'Protocol', choices: ['tcp', 'udp', 'icmp', 'any'], def: 'tcp' },
    { key: 'port', label: 'Port (tcp/udp)' }, { key: 'remote', label: 'Remote CIDR', def: '0.0.0.0/0' }] },
  { action: 'create_security_group', group: 'Network', label: 'Create security group', fields: [{ key: 'name', label: 'Group name' }] },
  { action: 'delete_security_group_rule', group: 'Network', label: 'Delete security group rule', fields: [{ key: 'rule_id', label: 'Rule ID' }] },
  { action: 'set_image', group: 'Images', label: 'Set image visibility', fields: [
    { key: 'image', label: 'Image', opts: (st) => names(st.images) }, { key: 'visibility', label: 'Visibility', choices: ['private', 'shared', 'community', 'public'], def: 'shared' }] },
  { action: 'share_image', group: 'Images', label: 'Share image with project', fields: [
    { key: 'image', label: 'Image', opts: (st) => names(st.images) }, { key: 'project', label: 'Project', opts: (st) => names(st.projects) }] },
  { action: 'set_image_member_status', group: 'Images', label: 'Accept / reject image share', fields: [
    { key: 'image', label: 'Image', opts: (st) => names(st.images) }, { key: 'status', label: 'Status', choices: ['accepted', 'rejected', 'pending'], def: 'accepted' }] },
  { action: 'role_add', group: 'Identity', label: 'Grant role', fields: [
    { key: 'user', label: 'User', opts: (st) => names(st.users) }, { key: 'project', label: 'Project', opts: (st) => names(st.projects) }, { key: 'role', label: 'Role', choices: ['reader', 'member', 'admin'], def: 'member' }] },
  { action: 'role_remove', group: 'Identity', label: 'Revoke role', fields: [
    { key: 'user', label: 'User', opts: (st) => names(st.users) }, { key: 'project', label: 'Project', opts: (st) => names(st.projects) }, { key: 'role', label: 'Role', choices: ['reader', 'member', 'admin'], def: 'member' }] },
  { action: 'set_quota', group: 'Identity', label: 'Set project quota', fields: [
    { key: 'project', label: 'Project', opts: (st) => names(st.projects) }, { key: 'instances', label: 'Instances', type: 'number' }, { key: 'cores', label: 'Cores', type: 'number' }, { key: 'ram_gb', label: 'RAM (GiB)', type: 'number' },
    { key: 'volumes', label: 'Volumes', type: 'number' }, { key: 'gigabytes', label: 'Volume storage (GiB)', type: 'number' }, { key: 'floatingips', label: 'Floating IPs', type: 'number' }] },
  { action: 'create_heat_stack', group: 'Orchestration', label: 'Create stack', fields: [
    { key: 'name', label: 'Stack name' }, { key: 'flavor', label: 'flavor', def: 'm1.small' }, { key: 'image', label: 'image', def: 'ubuntu-22.04' },
    { key: 'network', label: 'network', def: 'private' }, { key: 'key_name', label: 'key_name', def: 'lab-key' }] },
  { action: 'update_heat_stack', group: 'Orchestration', label: 'Update stack parameters', fields: [
    { key: 'name', label: 'Stack', opts: (st) => names(st.heat_stacks) }, { key: 'flavor', label: 'flavor' }, { key: 'image', label: 'image' },
    { key: 'network', label: 'network' }, { key: 'key_name', label: 'key_name' }] },
  { action: 'delete_heat_stack', group: 'Orchestration', label: 'Delete stack', fields: [{ key: 'name', label: 'Stack', opts: (st) => names(st.heat_stacks) }] },
  { action: 'add_server_sg', group: 'Compute', label: 'Add security group to instance', fields: [
    { key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }, { key: 'security_group', label: 'Security group', opts: (st) => names(st.security_groups) }] },
  { action: 'remove_server_sg', group: 'Compute', label: 'Remove security group from instance', fields: [
    { key: 'instance', label: 'Instance', opts: (st) => names(st.instances) }, { key: 'security_group', label: 'Security group', opts: (st) => names(st.security_groups) }] },
  { action: 'create_flavor', group: 'Compute', label: 'Create flavor', fields: [
    { key: 'name', label: 'Flavor name' }, { key: 'vcpus', label: 'vCPUs', type: 'number' }, { key: 'ram_gb', label: 'RAM (GiB)', type: 'number' }, { key: 'disk_gb', label: 'Disk (GiB)', type: 'number' }] },
  { action: 'set_flavor', group: 'Compute', label: 'Set flavor property', fields: [
    { key: 'name', label: 'Flavor', opts: (st) => names(st.flavors) }, { key: 'property', label: 'Property (key=value)', ph: 'hw:cpu_policy=dedicated' }] },
  { action: 'delete_flavor', group: 'Compute', label: 'Delete flavor', fields: [{ key: 'name', label: 'Flavor', opts: (st) => names(st.flavors) }] },
  { action: 'create_keypair', group: 'Compute', label: 'Create key pair', fields: [{ key: 'name', label: 'Key pair name' }] },
  { action: 'delete_keypair', group: 'Compute', label: 'Delete key pair', fields: [{ key: 'name', label: 'Key pair', opts: (st) => names(st.keypairs) }] },
  { action: 'create_network', group: 'Network', label: 'Create network', fields: [{ key: 'name', label: 'Network name' }] },
  { action: 'create_subnet', group: 'Network', label: 'Create subnet', fields: [
    { key: 'name', label: 'Subnet name' }, { key: 'network', label: 'Network', opts: (st) => names(st.networks) },
    { key: 'cidr', label: 'Subnet range (CIDR)', ph: '10.20.0.0/24' }, { key: 'gateway', label: 'Gateway IP (blank = first address, none = no gateway)' },
    { key: 'no_dhcp', label: 'Disable DHCP', type: 'checkbox' }] },
  { action: 'create_router', group: 'Network', label: 'Create router', fields: [{ key: 'name', label: 'Router name' }] },
  { action: 'set_router', group: 'Network', label: 'Router admin state', fields: [
    { key: 'router', label: 'Router', opts: (st) => names(st.routers) }, { key: 'mode', label: 'Admin state', choices: ['enable', 'disable'], def: 'enable' }] },
  { action: 'release_floating_ip', group: 'Network', label: 'Release floating IP', fields: [{ key: 'address', label: 'Floating IP', opts: (st) => names(st.floating_ips, 'address') }] },
  { action: 'create_project', group: 'Identity', label: 'Create project', fields: [{ key: 'name', label: 'Project name' }] },
  { action: 'create_user', group: 'Identity', label: 'Create user', fields: [
    { key: 'name', label: 'User name' }, { key: 'project', label: 'Default project', opts: (st) => names(st.projects) }] },
  { action: 'set_user', group: 'Identity', label: 'Enable / disable user', fields: [
    { key: 'user', label: 'User', opts: (st) => names(st.users) }, { key: 'mode', label: 'Action', choices: ['enable', 'disable'], def: 'disable' }] },
  { action: 'probe', group: 'Diagnostics', label: 'Connectivity test from the bastion (203.0.113.10)', fields: [
    { key: 'target', label: 'Target IP', opts: (st) => names(st.floating_ips, 'address') }, { key: 'protocol', label: 'Protocol', choices: ['tcp', 'icmp'], def: 'tcp' }, { key: 'port', label: 'Port', def: '22' }] },
]

/** Turn form values into the engine payload (stack parameters, enable/disable, security group list). */
export function buildPayload(op, v) {
  const p = {}
  op.fields.forEach((f) => { if (v[f.key] !== undefined && v[f.key] !== '') p[f.key] = f.type === 'checkbox' ? !!v[f.key] : v[f.key] })
  if (op.action === 'create_instance' && p.security_group) { p.security_groups = [p.security_group]; delete p.security_group }
  if (op.action === 'set_compute_service' || op.action === 'set_router' || op.action === 'set_user') { p[p.mode === 'disable' ? 'disable' : 'enable'] = true; delete p.mode }
  if (op.action === 'create_heat_stack' || op.action === 'update_heat_stack') {
    const parameters = {}
    ;['flavor', 'image', 'network', 'key_name'].forEach((k) => { if (p[k]) { parameters[k] = p[k]; delete p[k] } })
    p.parameters = parameters
  }
  return p
}

export const opFor = (action) => OPS.find((o) => o.action === action)

export function OpenStackShell({ sessionId, refresh, identity }) {
  const [line, setLine] = useState('')
  const [log, setLog] = useState([{ cmd: '', out: 'Cloud shell. Try: openstack help   (ping, ssh and curl run from the management bastion 203.0.113.10)', err: false }])
  const [hist, setHist] = useState([])
  const end = useRef(null)
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'end' }) }, [log])
  const run = async (cmd) => {
    setLine('')
    setHist((h) => [cmd, ...h])
    const res = await openstackApi.cli(sessionId, /^(ping|ssh|curl|help)\b/.test(cmd) ? cmd : (cmd.startsWith('openstack') ? cmd : `openstack ${cmd}`))
    setLog((l) => capLines([...l, { cmd, out: (res.stdout || '') + (res.stderr ? `${res.stdout ? '\n' : ''}${res.stderr}` : '') || res.message || '', err: res.ok === false }]))
    refresh?.()
  }

  const submit = async (e) => {
    e.preventDefault()
    const cmd = line.trim()
    if (cmd) await run(cmd)
  }
  const terminalKeys = useTerminalKeys({
    value: line,
    setValue: setLine,
    history: [...hist].reverse(),
    complete: wordCompleter(['openstack', 'server', 'network', 'subnet', 'router', 'volume', 'image', 'flavor', 'keypair', 'security', 'group', 'rule', 'floating', 'ip', 'port', 'project', 'user', 'role', 'quota', 'list', 'show', 'create', 'delete', 'set', 'add', 'remove', 'start', 'stop', 'reboot', 'ping', 'ssh', 'curl', 'help']),
    onList: (found) => setLog((l) => capLines([...l, { cmd: line, out: found.join('  ') }])),
    onCancel: (typed) => setLog((l) => capLines([...l, { cmd: `${typed}^C`, out: '' }])),
    onClear: () => setLog([]),
    onLines: async (pasted) => { for (const cmd of pasted) await run(cmd.trim()) },
  })
  return (
    <div className="space-y-2" data-testid="os-shell">
      <h2 className="text-lg font-semibold">Cloud shell</h2>
      <p className="text-xs text-slate-600">Acting as <strong>{identity.user}</strong> in project <strong>{identity.project}</strong>. Override per command with --os-username / --os-project-name.</p>
      <div className="bg-[#111] text-slate-100 font-mono text-xs rounded p-3 h-[420px] overflow-auto" role="log" aria-label="Cloud shell output">
        {log.map((l, i) => (
          <div key={i} className="mb-2">
            {l.cmd && <div className="text-emerald-300">$ {l.cmd}</div>}
            <pre className={`whitespace-pre-wrap ${l.err ? 'text-red-300' : ''}`}>{l.out}</pre>
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={submit} className="flex gap-2">
        <input aria-label="Shell command" data-testid="os-shell-input" className="flex-1 border border-slate-300 rounded px-3 py-2 text-sm font-mono bg-white text-slate-900" value={line}
          onChange={(e) => setLine(e.target.value)} {...terminalKeys} placeholder="openstack server list" autoComplete="off" spellCheck="false" />
        <button type="submit" className="os-btn-primary px-3 py-2 text-sm inline-flex items-center gap-1" data-testid="os-shell-run"><Play size={14} /> Run</button>
      </form>
    </div>
  )
}

export function OpForm({ op, st, sessionId, run, preset, onDone }) {
  const [vals, setVals] = useState(() => ({ ...Object.fromEntries(op.fields.filter((f) => f.def !== undefined).map((f) => [f.key, f.def])), ...(preset || {}) }))
  const set = (k, v) => setVals((x) => ({ ...x, [k]: v }))
  return (
    <form className="os-opform bg-white border border-slate-200 rounded p-3 space-y-2" data-testid={`os-op-${op.action}`}
      onSubmit={(e) => { e.preventDefault(); Promise.resolve(run(() => openstackApi.action(sessionId, op.action, buildPayload(op, vals)), op.label)).then((res) => { if (res?.ok !== false) onDone?.() }) }}>
      <div className="text-sm font-semibold">{op.label}</div>
      {op.fields.map((f) => (
        <label key={f.key} className="block text-xs text-slate-600">
          {f.label}
          {f.choices ? (
            <select className="mt-1 w-full border border-slate-300 rounded px-2 py-1 text-sm bg-white text-slate-900" value={vals[f.key] ?? ''} onChange={(e) => set(f.key, e.target.value)}>
              {f.choices.map((c) => <option key={c} value={c}>{c || '(unchanged)'}</option>)}
            </select>
          ) : f.type === 'checkbox' ? (
            <input type="checkbox" className="ml-2" checked={!!vals[f.key]} onChange={(e) => set(f.key, e.target.checked)} />
          ) : (
            <>
              <input className="mt-1 w-full border border-slate-300 rounded px-2 py-1 text-sm bg-white text-slate-900" type={f.type === 'number' ? 'number' : 'text'} value={vals[f.key] ?? ''}
                placeholder={f.ph || ''} list={f.opts ? `os-dl-${op.action}-${f.key}` : undefined} onChange={(e) => set(f.key, e.target.value)} />
              {f.opts && <datalist id={`os-dl-${op.action}-${f.key}`}>{f.opts(st).map((o) => <option key={o} value={o} />)}</datalist>}
            </>
          )}
        </label>
      ))}
      <button type="submit" className="os-btn-primary px-3 py-1.5 text-sm">Run</button>
    </form>
  )
}

export function OpenStackOperations({ st, sessionId, run, busy }) {
  const groups = [...new Set(OPS.map((o) => o.group))]
  const [group, setGroup] = useState(groups[0])
  return (
    <div className="space-y-3" data-testid="os-operations" aria-busy={busy}>
      <h2 className="text-lg font-semibold">Operations</h2>
      <div className="flex flex-wrap gap-1" role="tablist">
        {groups.map((g) => (
          <button key={g} type="button" role="tab" aria-selected={g === group} onClick={() => setGroup(g)}
            className={`px-3 py-1 text-sm rounded border ${g === group ? 'bg-[#cf2a27] text-white border-[#cf2a27]' : 'bg-white border-slate-300'}`}>{g}</button>
        ))}
      </div>
      <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">
        {OPS.filter((o) => o.group === group).map((o) => <OpForm key={o.action} op={o} st={st} sessionId={sessionId} run={run} />)}
      </div>
    </div>
  )
}

export function OpenStackAdminView({ st, sessionId, run }) {
  const usage = st.quota_usage || {}
  const quotaRows = Object.entries(st.quotas || {}).map(([project, q]) => ({
    project, instances: `${usage[project]?.instances ?? 0} / ${q.instances}`, cores: `${usage[project]?.cores ?? 0} / ${q.cores}`,
    ram: `${usage[project]?.ram_gb ?? 0} / ${q.ram_gb}`, volumes: `${usage[project]?.volumes ?? 0} / ${q.volumes}`,
  }))
  const toggle = (h, enable) => run(() => openstackApi.action(sessionId, 'set_compute_service', enable
    ? { host: h.name, enable: true } : { host: h.name, disable: true, reason: 'disabled from the console' }), enable ? 'Enabled' : 'Disabled')
  return (
    <div className="space-y-5" data-testid="os-admin">
      <section>
        <h2 className="text-lg font-semibold mb-2">Compute services</h2>
        <SimDataTable searchKeys={['name']} rows={st.hosts || []} columns={[
          { key: 'name', label: 'Host' }, { key: 'service', label: 'Binary' },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'enabled' ? 'success' : 'error'} label={r.status} /> },
          { key: 'state', label: 'State' }, { key: 'disabled_reason', label: 'Disabled reason' },
          { key: 'cap', label: 'Capacity', render: (r) => { const hv = (st.hypervisors || []).find((h) => h.hostname === r.name) || {}; return `${hv.vcpus_used ?? 0}/${r.vcpus} vCPU, ${hv.ram_used_gb ?? 0}/${r.ram_gb} GiB, ${hv.vms ?? 0} VMs` } },
          { key: 'act', label: '', render: (r) => (r.status === 'enabled'
            ? <button type="button" className="text-xs text-red-700 underline" onClick={() => toggle(r, false)}>Disable</button>
            : <button type="button" className="text-xs text-red-700 underline" onClick={() => toggle(r, true)}>Enable</button>) },
        ]} />
      </section>
      <section>
        <h2 className="text-lg font-semibold mb-2">Projects and quotas (used / limit)</h2>
        <SimDataTable searchKeys={['project']} rows={quotaRows} columns={[
          { key: 'project', label: 'Project' }, { key: 'instances', label: 'Instances' }, { key: 'cores', label: 'Cores' },
          { key: 'ram', label: 'RAM GiB' }, { key: 'volumes', label: 'Volumes' }]} />
      </section>
      <section>
        <h2 className="text-lg font-semibold mb-2">Role assignments</h2>
        <SimDataTable searchKeys={['user', 'project', 'role']} rows={st.role_assignments || []} columns={[
          { key: 'user', label: 'User' }, { key: 'project', label: 'Project' }, { key: 'role', label: 'Role' }]} />
      </section>
      <section>
        <h2 className="text-lg font-semibold mb-2">Subnets</h2>
        <SimDataTable searchKeys={['name']} rows={(st.networks || []).flatMap((n) => n.subnets.map((s) => ({ ...s, network: n.name })))} columns={[
          { key: 'name', label: 'Subnet' }, { key: 'network', label: 'Network' }, { key: 'cidr', label: 'CIDR' },
          { key: 'gateway', label: 'Gateway', render: (r) => r.gateway || 'none' }, { key: 'enable_dhcp', label: 'DHCP', render: (r) => (r.enable_dhcp ? 'on' : 'off') },
          { key: 'pools', label: 'Allocation pools', render: (r) => (r.pools || []).map((p) => `${p.start}-${p.end}`).join(', ') || 'none' }]} />
      </section>
      <section>
        <h2 className="text-lg font-semibold mb-2">Security group rules</h2>
        <SimDataTable searchKeys={['group', 'remote']} rows={(st.security_groups || []).flatMap((g) => g.rules.map((r) => ({ ...r, group: g.name })))} columns={[
          { key: 'group', label: 'Group' }, { key: 'direction', label: 'Direction' }, { key: 'protocol', label: 'Protocol' },
          { key: 'ports', label: 'Ports', render: (r) => (r.port_min ? `${r.port_min}-${r.port_max}` : 'any') }, { key: 'remote', label: 'Remote' }, { key: 'id', label: 'Rule ID' }]} />
      </section>
      <section>
        <h2 className="text-lg font-semibold mb-2">Image sharing</h2>
        <SimDataTable searchKeys={['name']} rows={st.images || []} columns={[
          { key: 'name', label: 'Image' }, { key: 'owner', label: 'Owner project' }, { key: 'visibility', label: 'Visibility' },
          { key: 'members', label: 'Members', render: (r) => (r.members || []).map((m) => `${m.project} (${m.status})`).join(', ') || 'none' }]} />
      </section>
    </div>
  )
}
