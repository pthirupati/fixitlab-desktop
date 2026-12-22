// @vitest-environment jsdom
/**
 * Controls the na-* labs depend on. Each one must call the real engine action (the backend decides
 * the outcome), never fake a result in the browser.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act, screen, fireEvent, within } from '@testing-library/react'

const ok = async () => ({ ok: true, message: 'ok' })
const names = [
  'login', 'startSvm', 'enableProtocol', 'deleteSnapshot', 'deleteVolume', 'testMount', 'offlineVolume',
  'onlineVolume', 'takeSnapshot', 'resizeVolume', 'createExportPolicy', 'addExportRule', 'deleteExportRule',
  'reorderExportRule', 'assignExportPolicy', 'createIgroup', 'addInitiator', 'removeInitiator', 'deleteIgroup',
  'mapLun', 'unmapLun', 'createCifsServer', 'createCifsShare', 'deleteCifsShare', 'setShareAcl',
  'testShareAccess', 'createQosPolicy', 'assignQos', 'setLifStatus', 'createSnapmirror', 'createFlexgroup',
]
const api = { getState: vi.fn(), action: vi.fn(ok), ...Object.fromEntries(names.map((n) => [n, vi.fn(ok)])) }

vi.mock('../../api/netapp', () => ({ netappApi: api, default: api }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() }, Toaster: () => null }))

const STATE = {
  session: { logged_in: true, user: 'admin', role: 'admin' },
  summary: { cluster: 'fixitlab-cluster', version: 'ONTAP 9.14.1' },
  goal: {},
  broken: {},
  svms: [
    { name: 'svm-prod', state: 'stopped', protocols: ['cifs', 'iscsi'] },
    { name: 'svm-dr', state: 'running', protocols: ['nfs'] },
  ],
  cifs_servers: [{ svm: 'svm-prod', name: 'SVMPROD', domain: 'lab.local', state: 'up' }],
  volumes: [
    { name: 'vol_web_data', svm: 'svm-prod', aggregate: 'aggr1', size_gb: 100, used_gb: 95, state: 'online', type: 'rw', policy: 'default', guarantee: 'volume', autosize: { mode: 'off', max_gb: null }, snapshot_policy: 'default', snapshot_reserve_pct: 5 },
    { name: 'vol_scratch', svm: 'svm-prod', aggregate: 'aggr1', size_gb: 200, used_gb: 3, state: 'offline', type: 'rw', policy: 'default', data_state: 'encrypted', arp: 'enabled', efficiency: { dedupe: true, compression: true }, efficiency_saved_gb: 0 },
    { name: 'vol_worm_ent', svm: 'svm-prod', aggregate: 'aggr2', size_gb: 50, used_gb: 1, state: 'online', type: 'rw', policy: 'default',
      snaplock: { type: 'enterprise', min_days: 1, max_days: 3650, default_days: 30, privileged_delete: 'disabled' },
      worm_files: [{ path: 'contracts/oops.docx', size_gb: 0.1, retention_until_h: 9000 }, { path: 'old.txt', size_gb: 0.1, retention_until_h: 10 }] },
    { name: 'vol_worm_cmp', svm: 'svm-prod', aggregate: 'aggr2', size_gb: 50, used_gb: 1, state: 'online', type: 'rw', policy: 'default',
      snaplock: { type: 'compliance', min_days: 1, max_days: 3650, default_days: 30, privileged_delete: 'disabled' },
      worm_files: [{ path: 'audit/ledger.pdf', size_gb: 0.1, retention_until_h: 9000 }] },
  ],
  snapshots: [{ name: 'vol_web_data.daily.20261019', volume: 'vol_web_data', size_gb: 12, created: '2026-10-19T02:00:00Z' }],
  export_policies: [{ svm: 'svm-prod', name: 'default', rules: [
    { index: 1, clientmatch: ['10.0.20.0/24'], ro: 'sys', rw: 'never', superuser: 'none', protocol: 'nfs' },
    { index: 2, clientmatch: ['10.0.0.0/16'], ro: 'sys', rw: 'sys', superuser: 'none', protocol: 'nfs' },
  ] }, { svm: 'svm-dr', name: 'default', rules: [] }],
  igroups: [{ svm: 'svm-prod', name: 'ig_web', protocol: 'iscsi', os_type: 'linux', initiators: ['iqn.1994-05.com.redhat:client1'] }],
  luns: [{ path: '/vol/vol_db_data/lun0', size_gb: 150, svm: 'svm-prod', mapped: true, os_type: 'linux', igroups: ['ig_web'] },
    { path: '/vol/vol_db_data/lun1', size_gb: 10, svm: 'svm-prod', mapped: false, os_type: 'linux', igroups: [] }],
  cifs_shares: [{ svm: 'svm-prod', name: 'finance', volume: 'vol_db_data', path: '/vol_db_data',
    acl: [{ principal: 'Everyone', permission: 'Full Control' }] }],
  share_tests: [{ user: 'LAB\\bob', share: 'finance', ok: false, message: 'LAB\\bob has no access' }],
  qos_policies: [{ svm: 'svm-prod', name: 'pol_batch', max_iops: 10000 }],
  network_interfaces: [{ name: 'svm-prod-data', svm: 'svm-prod', address: '10.0.10.50', home_port: 'e0a', home_node: 'node-01', current_node: 'node-02', current_port: 'e0a', status: 'up' }],
  ports: [
    { node: 'node-01', name: 'e0a', type: 'physical', speed_mbps: 10000, link: 'up', mtu: 1500 },
    { node: 'node-02', name: 'e0a', type: 'physical', speed_mbps: 10000, link: 'up', mtu: 1500 },
    { node: 'node-02', name: 'e0b', type: 'physical', speed_mbps: 10000, link: 'up', mtu: 1500 },
  ],
  aggregates: [{ name: 'aggr1', size_gb: 5000, used_gb: 4950, state: 'online', raid: 'raid_dp', node: 'node-01', raid_status: 'reconstructing', reconstruct_remaining_h: 3 }, { name: 'aggr2', size_gb: 5000, used_gb: 500, state: 'online', raid: 'raid_dp', node: 'node-02' }],
  nodes: [
    { name: 'node-01', model: 'AFF-A400', uptime: '42d', state: 'down', ha_partner: 'node-02', taken_over_by: null },
    { name: 'node-02', model: 'AFF-A400', uptime: '42d', state: 'up', ha_partner: 'node-01', taken_over_by: null },
  ],
  disks: [{ name: '1.0.0', node: 'node-01', type: 'SSD', size_gb: 625, container: 'aggr1' }, { name: '1.0.10', node: 'node-01', type: 'SSD', size_gb: 625, container: 'spare' }, { name: '3.0.0', node: '', type: 'SSD', size_gb: 625, container: 'unassigned' }],
  events: [{ time: 't', severity: 'success', message: 'did a thing' }],
  jobs: [{ id: 1000, name: 'did a thing', node: 'node-01', start: 't', duration: '00:00:01', state: 'success' }],
  snapmirrors: [
    { id: 'sm1', source: 'svm-prod:vol_web_data', destination: 'svm-dr:vol_dr_copy', state: 'snapmirrored', lag: '00:05:00', policy: 'MirrorAllSnapshots', schedule: 'hourly' },
    { id: 'sm2', source: 'svm-prod:vol_db_data', destination: 'svm-dr:vol_db_dr', state: 'uninitialized', lag: '-', policy: 'MirrorAllSnapshots', schedule: 'hourly' },
    { id: 'sm3', source: 'svm-prod:vol_x', destination: 'svm-dr:vol_y', state: 'broken-off', lag: '26:00:00', policy: 'MirrorAllSnapshots', schedule: 'hourly' },
  ],
  svm_peers: [{ svm: 'svm-prod', peer: 'svm-dr', applications: ['snapmirror'], state: 'peered' }],
  snapshot_policies: [{ name: 'default', schedules: [{ name: 'daily', count: 2 }] }, { name: 'none', schedules: [] }],
  sim_hours: 48,
  quotas: [
    { svm: 'svm-prod', volume: 'vol_web_data', qtree: 'qt_users', type: 'tree', limit_gb: 20 },
    { svm: 'svm-prod', volume: 'vol_web_data', qtree: '', type: 'user', target: '*', limit_gb: 5 },
  ],
  qtrees: [{ name: 'qt_users', volume: 'vol_web_data', security_style: 'unix', used_gb: 19.5 }],
  lab: {
    done: 1, total: 3,
    tasks: [
      { id: 'start', text: 'Storage VM svm-prod is running', done: true, detail: '' },
      { id: 'nfs', text: 'svm-prod allows the NFS protocol', done: false, detail: 'NFS is not allowed on svm-prod' },
      { id: 'proof', text: 'app01 can mount vol_db_data read-write', done: false, detail: 'no mount test of vol_db_data has been run yet' },
    ],
  },
  write_tests: [],
  remote: {
    name: 'fixitlab-dr', reachable: true,
    svms: [{ name: 'svm-remote', state: 'running', protocols: ['nfs'] }],
    volumes: [{ name: 'vol_remote_dp', svm: 'svm-remote', size_gb: 400, used_gb: 0, type: 'dp', state: 'online' }],
    hosts: [{ name: 'app-dr', ip: '10.9.0.15' }], intercluster_lifs: [],
  },
  cluster_peers: [{ remote: 'fixitlab-dr', addresses: ['10.9.0.10'], state: 'available' }],
  intercluster_lifs: [{ name: 'ic1', node: 'node-01', port: 'e0c', address: '10.0.10.61', status: 'up' }],
  autosupport: { enabled: true, transport: 'smtp', mail_hosts: ['mial.lab.local'], to: [], from: 'cluster@lab.local' },
  asup_messages: [{ id: 1, time: 't', type: 'test', transport: 'smtp', status: 'failed', detail: "SMTP: cannot resolve mail host 'mial.lab.local'" }],
  logins: [
    { name: 'admin', role: 'admin', locked: false, applications: 'ssh' },
    { name: 'contractor_jo', role: 'admin', locked: false, applications: 'ssh' },
    { name: 'monitor', role: 'readonly', locked: true, applications: 'http' },
  ],
  auth_denials: [{ time: 't', user: 'monitor', role: 'readonly', action: 'resize_volume', message: 'not authorized' }],
  arp_alerts: [{ id: 'arp1', volume: 'vol_scratch', time: 't', state: 'suspected', snapshot: 'Anti_ransomware_backup.1', detail: 'High-entropy write burst detected' }],
  ems: [{ time: 't', node: 'node-01', severity: 'warning', name: 'wafl.vol.full', message: 'Volume vol_web_data is full' }],
  performance_series: Array.from({ length: 24 }, (_, i) => ({ t: i - 23, iops: 1000 + i * 100, latency_ms: 0.5 + i * 0.1 })),
  performance: { volumes: { vol_web_data: { iops: 2000, latency_ms: 9.1 } } },
  dashboard: {
    health: 'warning', alerts: [{ severity: 'warning', message: 'Cluster latency is 9.1 ms (100% of the node IOPS budget)' }],
    capacity: { total_gb: 10000, used_gb: 5450, free_gb: 4550 },
    performance: { cluster_iops: 35000, utilization_pct: 117, latency_ms: 9.1, throughput_mbps: 273, node_iops_budget: 30000,
      volumes: { vol_web_data: { demand_iops: 2000, iops: 2000, throttled: false, latency_ms: 9.1, throughput_mbps: 15, qos_policy: null } } },
  },
}

let NetAppSimulator

async function mount() {
  await act(async () => { render(<NetAppSimulator sessionId="s1" scenario={{ slug: 'na-svm-stopped-nfs' }} />) })
}
async function openNav(label) {
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${label}$`, 'i') })) })
}
const click = (el) => act(async () => { fireEvent.click(el) })

describe('NetAppSimulator System Manager pages', () => {
  beforeEach(async () => {
    Object.values(api).forEach((f) => f.mockClear?.())
    api.getState.mockResolvedValue({ state: STATE })
    ;({ default: NetAppSimulator } = await import('./NetAppSimulator'))
  })
  afterEach(() => cleanup())

  it('lands on a dashboard showing health, alerts, capacity and latency from the engine', async () => {
    await mount()
    const dash = screen.getByTestId('na-dashboard')
    expect(dash.textContent).toMatch(/Needs attention/)
    expect(dash.textContent).toMatch(/Cluster latency is 9\.1 ms/)
    expect(dash.textContent).toMatch(/9\.1 ms/)
    expect(dash.textContent).toMatch(/5450 \/ 10000 GB used/)
  })

  it('starts an SVM and enables NFS only where they apply', async () => {
    await mount(); await openNav('Storage VMs')
    const starts = screen.getAllByRole('button', { name: /^start$/i })
    expect(starts).toHaveLength(1)
    await click(starts[0])
    await click(screen.getByRole('button', { name: /enable nfs/i }))
    expect(api.startSvm).toHaveBeenCalledWith('s1', 'svm-prod')
    expect(api.enableProtocol).toHaveBeenCalledWith('s1', 'svm-prod', 'nfs')
    expect(screen.getAllByRole('button', { name: /set up cifs/i })).toHaveLength(1)
  })

  it('offers Delete only on offline volumes and Test mount on all', async () => {
    await mount(); await openNav('Volumes')
    expect(screen.getAllByRole('button', { name: /^delete$/i })).toHaveLength(1)
    await click(within(screen.getByText('vol_scratch').closest('tr')).getByRole('button', { name: /^delete$/i }))
    expect(api.deleteVolume).toHaveBeenCalledWith('s1', 'vol_scratch')
    await click(within(screen.getByText('vol_web_data').closest('tr')).getByRole('button', { name: /test mount/i }))
    expect(api.testMount).toHaveBeenCalledWith('s1', 'vol_web_data')
  })

  it('deletes the chosen snapshot', async () => {
    await mount(); await openNav('Snapshots')
    await click(screen.getByRole('button', { name: 'Delete vol_web_data.daily.20261019' }))
    expect(api.deleteSnapshot).toHaveBeenCalledWith('s1', 'vol_web_data', 'vol_web_data.daily.20261019')
  })

  it('shows export rules in index order and reorders, deletes and adds through the engine', async () => {
    await mount(); await openNav('Export policies')
    const rows = screen.getAllByRole('row').filter((r) => /10\.0\./.test(r.textContent))
    expect(rows[0].textContent).toMatch(/10\.0\.20\.0\/24/)
    await click(screen.getByRole('button', { name: 'Move rule 2 up' }))
    expect(api.reorderExportRule).toHaveBeenCalledWith('s1', 'svm-prod', 'default', 2, 1)
    expect(screen.getByRole('button', { name: 'Move rule 1 up' }).disabled).toBe(true)
    await click(screen.getByRole('button', { name: 'Delete rule 1' }))
    expect(api.deleteExportRule).toHaveBeenCalledWith('s1', 'svm-prod', 'default', 1)
    await click(screen.getByRole('button', { name: /add rule/i }))
    const add = screen.getByRole('button', { name: /^add$/i })
    expect(add.disabled).toBe(true)
    await act(async () => { fireEvent.change(screen.getByLabelText('Rule client match'), { target: { value: '10.0.20.15, 10.0.30.0/24' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('RW rule'), { target: { value: 'any' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Superuser rule'), { target: { value: 'sys' } }) })
    await click(screen.getByRole('button', { name: /^add$/i }))
    expect(api.addExportRule).toHaveBeenCalledWith('s1', {
      svm: 'svm-prod', policy: 'default', clientmatch: ['10.0.20.15', '10.0.30.0/24'], ro: 'sys', rw: 'any', superuser: 'sys',
    })
  })

  it('edits an existing export rule in place with its superuser setting', async () => {
    api.modifyExportRule = vi.fn(ok)
    await mount(); await openNav('Export policies')
    await click(screen.getAllByRole('button', { name: /^edit rule 1$/i })[0])
    expect(screen.getByLabelText('Rule client match').value).toContain('10.0.20.0/24')
    await act(async () => { fireEvent.change(screen.getByLabelText('Superuser rule'), { target: { value: 'sys' } }) })
    await click(screen.getByRole('button', { name: /^save$/i }))
    expect(api.modifyExportRule).toHaveBeenCalledWith('s1', expect.objectContaining({ index: 1, superuser: 'sys', policy: 'default' }))
  })

  it('creates a LUN with a chosen volume, size and OS type, and resizes one', async () => {
    await mount(); await openNav('LUNs')
    await click(screen.getByRole('button', { name: /create lun/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('LUN volume'), { target: { value: 'vol_scratch' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('LUN name'), { target: { value: 'fin01' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('LUN size (GB)'), { target: { value: '500' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('LUN OS type'), { target: { value: 'vmware' } }) })
    await click(screen.getByRole('button', { name: /^create$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_lun', { volume: 'vol_scratch', size_gb: 500, path: '/vol/vol_scratch/fin01', os_type: 'vmware' })
    await click(screen.getByRole('button', { name: 'Resize /vol/vol_db_data/lun0' }))
    await act(async () => { fireEvent.change(screen.getByLabelText('New LUN size (GB)'), { target: { value: '900' } }) })
    await click(screen.getByRole('button', { name: /^resize$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'resize_lun', { path: '/vol/vol_db_data/lun0', size_gb: 900 })
  })

  it('assigns an export policy to a volume', async () => {
    await mount(); await openNav('Export policies')
    await act(async () => { fireEvent.change(screen.getByLabelText('Policy for vol_web_data'), { target: { value: 'default' } }) })
    expect(api.assignExportPolicy).toHaveBeenCalledWith('s1', 'vol_web_data', 'default')
  })

  it('edits a share ACL and records access tests as the chosen user', async () => {
    await mount(); await openNav('Shares')
    await click(screen.getByRole('button', { name: /edit acl/i }))
    await click(screen.getByRole('button', { name: 'Remove Everyone' }))
    expect(api.setShareAcl).toHaveBeenCalledWith('s1', 'svm-prod', 'finance', 'Everyone', null, true)
    await act(async () => { fireEvent.change(screen.getByLabelText('User or group'), { target: { value: 'LAB\\finance-users' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Permission'), { target: { value: 'Change' } }) })
    await click(screen.getByRole('button', { name: /add \/ update entry/i }))
    expect(api.setShareAcl).toHaveBeenCalledWith('s1', 'svm-prod', 'finance', 'LAB\\finance-users', 'Change')
    await click(screen.getByRole('button', { name: /done/i }))
    await click(screen.getByRole('button', { name: /test access/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Test user'), { target: { value: 'LAB\\bob' } }) })
    await click(screen.getByRole('button', { name: /run test/i }))
    expect(api.testShareAccess).toHaveBeenCalledWith('s1', 'svm-prod', 'finance', 'LAB\\bob', 'Change')
    expect(screen.getByText(/LAB\\bob has no access/)).toBeTruthy()
  })

  it('maps a LUN to a chosen initiator group and can unmap it', async () => {
    await mount(); await openNav('LUNs')
    const lun1 = screen.getByText('/vol/vol_db_data/lun1').closest('tr')
    await click(within(lun1).getByRole('button', { name: /^map$/i }))
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^map$/i }))
    expect(api.mapLun).toHaveBeenCalledWith('s1', '/vol/vol_db_data/lun1', 'ig_web')
    await click(screen.getByRole('button', { name: 'Unmap ig_web' }))
    expect(api.unmapLun).toHaveBeenCalledWith('s1', '/vol/vol_db_data/lun0', 'ig_web')
  })

  it('creates an igroup and edits its initiators', async () => {
    await mount(); await openNav('SAN initiator groups')
    await click(screen.getByRole('button', { name: /^add$/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Igroup name'), { target: { value: 'ig_db' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Igroup initiators'), { target: { value: 'iqn.a, iqn.b' } }) })
    await click(screen.getAllByRole('button', { name: /^add$/i }).pop())
    expect(api.createIgroup).toHaveBeenCalledWith('s1', expect.objectContaining({ name: 'ig_db', initiators: ['iqn.a', 'iqn.b'] }))
    await click(screen.getByRole('button', { name: 'Remove iqn.1994-05.com.redhat:client1 from ig_web' }))
    expect(api.removeInitiator).toHaveBeenCalledWith('s1', 'ig_web', 'iqn.1994-05.com.redhat:client1')
  })

  it('assigns and clears a QoS policy group on a volume', async () => {
    await mount(); await openNav('Quality of service')
    await act(async () => { fireEvent.change(screen.getByLabelText('QoS for vol_web_data'), { target: { value: 'pol_batch' } }) })
    expect(api.assignQos).toHaveBeenCalledWith('s1', 'vol_web_data', 'pol_batch')
    await click(screen.getByRole('button', { name: /add policy group/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Policy group name'), { target: { value: 'pol_x' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Maximum IOPS'), { target: { value: '5000' } }) })
    await click(screen.getAllByRole('button', { name: /^add$/i }).pop())
    expect(api.createQosPolicy).toHaveBeenCalledWith('s1', 'svm-prod', 'pol_x', 5000)
  })

  it('disables and enables a LIF through the engine', async () => {
    await mount(); await openNav('Overview \\(LIFs\\)')
    await click(screen.getByRole('button', { name: /^disable$/i }))
    expect(api.setLifStatus).toHaveBeenCalledWith('s1', 'svm-prod-data', 'down')
  })

  it('renders cluster inventory, events and jobs from state', async () => {
    await mount(); await openNav('Nodes & disks')
    expect(screen.getAllByText('AFF-A400').length).toBe(2)
    expect(screen.getByText('1.0.0')).toBeTruthy()
    await openNav('Events')
    expect(screen.getByText('did a thing')).toBeTruthy()
    expect(screen.getByText('wafl.vol.full')).toBeTruthy()
    await openNav('Jobs')
    expect(screen.getByText('1000')).toBeTruthy()
  })

  it('draws the simulated performance history on the dashboard', async () => {
    await mount()
    expect(screen.getByRole('img', { name: /IOPS over the last 24 samples/ })).toBeTruthy()
    expect(screen.getByRole('img', { name: /Latency over the last 24 samples/ })).toBeTruthy()
  })

  it('adds disks to an aggregate and creates a new one', async () => {
    await mount(); await openNav('Tiers \\(aggregates\\)')
    expect(screen.getByText((_, el) => el?.tagName === 'SPAN' && el.textContent.startsWith('node-01: 1 spare disk'))).toBeTruthy()
    await click(within(screen.getByText('aggr1').closest('tr')).getByRole('button', { name: /^add disks$/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Number of disks'), { target: { value: '1' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^add$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'add_disks', { aggregate: 'aggr1', count: 1 })
    await click(screen.getByRole('button', { name: /add local tier/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Aggregate name'), { target: { value: 'aggr9' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^create$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_aggregate', { name: 'aggr9', node: 'node-01', disks: 5, raid_type: 'raid_dp' })
  })

  it('writes data, changes volume settings and moves a volume through engine actions', async () => {
    await mount(); await openNav('Volumes')
    const row = () => screen.getByText('vol_web_data').closest('tr')
    await click(within(row()).getByRole('button', { name: /write data/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Data to write (GB)'), { target: { value: '60' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^write$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'simulate_write', { volume: 'vol_web_data', qtree: '', gb: 60, user: '' })
    await click(within(screen.getByRole('dialog')).getAllByRole('button', { name: /^close$/i }).pop())
    await click(within(row()).getByRole('button', { name: /settings/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Autosize mode'), { target: { value: 'grow' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Autosize maximum (GB)'), { target: { value: '200' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^save$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'modify_volume', expect.objectContaining({ name: 'vol_web_data', autosize_mode: 'grow', autosize_max_gb: 200, guarantee: 'volume' }))
    await click(within(row()).getByRole('button', { name: /move/i }))
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^move$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'move_volume', { name: 'vol_web_data', aggregate: 'aggr2' })
  })

  it('shows thick/thin provisioning and the autosize ceiling in the volume list', async () => {
    await mount(); await openNav('Volumes')
    expect(within(screen.getByText('vol_web_data').closest('tr')).getByText(/Thick/)).toBeTruthy()
  })

  it('creates a snapshot policy and advances simulated time', async () => {
    await mount(); await openNav('Snapshots')
    expect(screen.getByTestId('na-sim-hours').textContent).toMatch(/48 hour/)
    await click(screen.getByRole('button', { name: /^advance time$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'advance_time', { hours: 24 })
    await click(screen.getByRole('button', { name: /add snapshot policy/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Snapshot policy name'), { target: { value: 'daily7' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Copies to keep'), { target: { value: '7' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^add$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_snapshot_policy', { name: 'daily7', schedules: [{ name: 'daily', count: 7 }] })
  })

  it('manages quotas: toggles enforcement and edits or deletes a rule', async () => {
    await mount(); await openNav('Qtrees & quotas')
    await click(screen.getByRole('button', { name: 'Turn quotas on for vol_web_data' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'quota_on', { volume: 'vol_web_data' })
    await click(screen.getByRole('button', { name: /set limit/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Hard disk limit (GB)'), { target: { value: '40' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^save$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'set_quota', { volume: 'vol_web_data', qtree: 'qt_users', limit_gb: 40 })
    await click(screen.getByRole('button', { name: /delete rule/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'delete_quota', { volume: 'vol_web_data', qtree: 'qt_users' })
  })

  it('offers only the SnapMirror operations that fit each relationship state', async () => {
    await mount(); await openNav('Relationships')
    expect(screen.getByRole('button', { name: 'Initialize sm2' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Initialize sm1' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Update sm1' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Quiesce sm1' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Resync sm3' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Delete sm1' })).toBeNull()
    await click(screen.getByRole('button', { name: 'Initialize sm2' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'snapmirror_initialize', { id: 'sm2' })
    await click(screen.getByRole('button', { name: 'Delete sm3' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'delete_snapmirror', { id: 'sm3' })
    await click(screen.getByRole('button', { name: /peer storage vms/i }))
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^peer$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_svm_peer', { svm: 'svm-prod', peer: 'svm-dr', applications: ['snapmirror'] })
  })

  it('offers takeover for a down node and halt for a healthy one', async () => {
    await mount(); await openNav('Nodes & disks')
    await click(screen.getByRole('button', { name: 'Takeover node-01' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'takeover', { node: 'node-01' })
    expect(screen.getByRole('button', { name: 'Halt node-02' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Halt node-01' })).toBeNull()
  })

  it('migrates a LIF to a chosen port and can pull a simulated cable', async () => {
    await mount(); await openNav('Overview \\(LIFs\\)')
    await click(screen.getByRole('button', { name: /^migrate$/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Destination port'), { target: { value: 'e0b' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^migrate$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'migrate_lif', { name: 'svm-prod-data', node: 'node-02', port: 'e0b' })
    await openNav('Ethernet ports')
    await click(screen.getByRole('button', { name: 'Pull cable on node-01:e0a' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'set_port_link', { node: 'node-01', port: 'e0a', link: 'down' })
  })

  it('shows RAID status and lets the learner fail or assign disks', async () => {
    await mount(); await openNav('Tiers \\(aggregates\\)')
    expect(screen.getByText('reconstructing (3h)')).toBeTruthy()
    await openNav('Nodes & disks')
    await click(screen.getByRole('button', { name: 'Assign 3.0.0 to node-01' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'assign_disk', { disk: '3.0.0', node: 'node-01' })
    await click(screen.getByRole('button', { name: 'Fail disk 1.0.0' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'fail_disk', { disk: '1.0.0' })
    expect(screen.queryByRole('button', { name: 'Fail disk 1.0.10' })).toBeNull()
  })

  it('manages users and roles and shows who is signed in and what was refused', async () => {
    await mount(); await openNav('Security')
    expect(screen.getByTestId('na-current-user').textContent).toMatch(/admin.*role.*admin/)
    expect(screen.getByTestId('na-header-user').textContent).toMatch(/admin · admin/)
    await act(async () => { fireEvent.change(screen.getByLabelText('Role for contractor_jo'), { target: { value: 'readonly' } }) })
    expect(api.action).toHaveBeenCalledWith('s1', 'modify_login', { name: 'contractor_jo', role: 'readonly' })
    await click(screen.getByRole('button', { name: 'Lock contractor_jo' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'lock_login', { name: 'contractor_jo' })
    expect(screen.getByRole('button', { name: 'Unlock monitor' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Sign in as monitor' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Sign in as admin' }).disabled).toBe(true)
    await click(screen.getByRole('button', { name: 'Sign in as contractor_jo' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'switch_user', { name: 'contractor_jo' })
    expect(screen.getByText('not authorized')).toBeTruthy()
    await click(screen.getByRole('button', { name: /add user/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('New user name'), { target: { value: 'auditor' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^add$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_login', { name: 'auditor', role: 'readonly' })
  })

  it('warns restricted roles that changes will be refused, and stays quiet for admins', async () => {
    api.getState.mockResolvedValue({ state: { ...STATE, session: { logged_in: true, user: 'monitor', role: 'readonly' } } })
    await mount()
    expect(screen.getByTestId('na-role-banner').textContent).toMatch(/monitor \(read-only\).*will be refused/)
    cleanup()
    api.getState.mockResolvedValue({ state: { ...STATE, session: { logged_in: true, user: 'svmadmin', role: 'vsadmin' } } })
    await mount()
    expect(screen.getByTestId('na-role-banner').textContent).toMatch(/SVM administrator/)
    cleanup()
    api.getState.mockResolvedValue({ state: STATE })
    await mount()
    expect(screen.queryByTestId('na-role-banner')).toBeNull()
  })

  it('handles anti-ransomware: modes, alerts and the attack simulator', async () => {
    await mount(); await openNav('Security')
    await click(screen.getByRole('tab', { name: /anti-ransomware/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('ARP mode for vol_web_data'), { target: { value: 'enabled' } }) })
    expect(api.action).toHaveBeenCalledWith('s1', 'set_arp_mode', { volume: 'vol_web_data', mode: 'enabled' })
    await click(screen.getByRole('button', { name: 'Simulate attack on vol_web_data' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'inject_ransomware', { volume: 'vol_web_data' })
    expect(screen.getByRole('button', { name: 'Simulate attack on vol_scratch' }).disabled).toBe(true)
    await click(screen.getByRole('button', { name: 'Confirm attack on vol_scratch' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'arp_resolve', { volume: 'vol_scratch', false_positive: false })
    await click(screen.getByRole('button', { name: 'Mark false positive on vol_scratch' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'arp_resolve', { volume: 'vol_scratch', false_positive: true })
  })

  it('asks for confirmation before a snapshot restore that deletes newer snapshots', async () => {
    await mount(); await openNav('Snapshots')
    await click(screen.getByRole('button', { name: 'Restore vol_web_data.daily.20261019' }))
    expect(screen.getByText(/permanently deletes every newer snapshot/)).toBeTruthy()
    expect(api.action).not.toHaveBeenCalledWith('s1', 'restore_snapshot', expect.anything())
    await click(screen.getByRole('button', { name: /restore volume/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'restore_snapshot', { volume: 'vol_web_data', name: 'vol_web_data.daily.20261019' })
  })

  it('changes a SnapMirror schedule from the relationships table', async () => {
    await mount(); await openNav('Relationships')
    await act(async () => { fireEvent.change(screen.getByLabelText('Schedule for sm1'), { target: { value: 'daily' } }) })
    expect(api.action).toHaveBeenCalledWith('s1', 'modify_snapmirror', { id: 'sm1', schedule: 'daily' })
  })

  it('offers an efficiency scan only where it applies, writes as a user, and flags encrypted volumes', async () => {
    await mount(); await openNav('Volumes')
    expect(screen.getAllByRole('button', { name: /run efficiency/i })).toHaveLength(1)
    expect(within(screen.getByText('vol_scratch').closest('tr')).getByText(/Encrypted data/)).toBeTruthy()
    await click(within(screen.getByText('vol_scratch').closest('tr')).getByRole('button', { name: /run efficiency/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'efficiency_start', { volume: 'vol_scratch' })
    await click(within(screen.getByText('vol_web_data').closest('tr')).getByRole('button', { name: /write data/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('As user'), { target: { value: 'bob' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^write$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'simulate_write', expect.objectContaining({ volume: 'vol_web_data', user: 'bob' }))
  })

  it('lists and edits user quota rules including the default rule', async () => {
    await mount(); await openNav('Qtrees & quotas')
    expect(screen.getByText('* (default for all users)')).toBeTruthy()
    await click(screen.getByRole('button', { name: /add user rule/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('User rule target'), { target: { value: 'bob' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('User rule limit (GB)'), { target: { value: '10' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^save$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'set_quota', { volume: 'vol_web_data', type: 'user', target: 'bob', limit_gb: 10 })
    await click(screen.getByRole('button', { name: 'Delete user rule * on vol_web_data' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'delete_quota', { volume: 'vol_web_data', type: 'user', target: '*' })
  })

  it('builds DR from the Protection page: intercluster LIF, cluster peer, cross-cluster SVM peer and a remote relationship', async () => {
    await mount(); await openNav('Relationships')
    await click(screen.getByRole('button', { name: /add intercluster lif/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Intercluster address'), { target: { value: '10.0.10.62' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^add$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_intercluster_lif', { node: 'node-01', port: 'e0a', address: '10.0.10.62', name: 'ic-node-01' })
    await click(screen.getByRole('button', { name: /peer clusters/i }))
    expect(within(screen.getByRole('dialog')).getByRole('button', { name: /^peer$/i }).disabled).toBe(true)
    await act(async () => { fireEvent.change(screen.getByLabelText('Remote intercluster addresses'), { target: { value: '10.9.0.10' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Peering passphrase'), { target: { value: 'secret' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^peer$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_cluster_peer', { remote: 'fixitlab-dr', passphrase: 'secret', addresses: ['10.9.0.10'] })
    await click(screen.getByRole('button', { name: /peer storage vms/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Peer cluster'), { target: { value: 'fixitlab-dr' } }) })
    expect(screen.getByLabelText('Peer remote SVM').value).toBe('svm-remote')
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^peer$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_svm_peer', { svm: 'svm-prod', peer: 'svm-remote', applications: ['snapmirror'], peer_cluster: 'fixitlab-dr' })
    await click(screen.getByRole('button', { name: /add relationship/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('Destination volume'), { target: { value: 'svm-remote:vol_remote_dp' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^save$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'create_remote_snapmirror', expect.objectContaining({ destination: 'svm-remote:vol_remote_dp' }))
  })

  it('shows the DR cluster, its DP volume, and the failover controls', async () => {
    await mount(); await openNav('Relationships')
    const panel = screen.getByTestId('na-remote-cluster')
    expect(within(panel).getByText(/dp \(read-only\)/)).toBeTruthy()
    await click(within(panel).getByRole('button', { name: 'Mount vol_remote_dp from app-dr' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'mount_remote', { host: 'app-dr', volume: 'vol_remote_dp', mode: 'rw' })
    await click(within(panel).getByRole('button', { name: /make unreachable/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'remote_set_reachable', { reachable: false })
    await click(screen.getByRole('button', { name: 'Delete cluster peer fixitlab-dr' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'delete_cluster_peer', { remote: 'fixitlab-dr' })
    await click(screen.getByRole('button', { name: 'Delete intercluster LIF ic1' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'delete_intercluster_lif', { name: 'ic1' })
  })

  it('SnapLock: privileged-delete controls exist only for Enterprise volumes and the file actions go to the engine', async () => {
    await mount(); await openNav('SnapLock')
    const ent = screen.getByTestId('na-snaplock-vol_worm_ent')
    const cmp = screen.getByTestId('na-snaplock-vol_worm_cmp')
    expect(within(ent).getByText('enterprise')).toBeTruthy()
    expect(within(cmp).getByText('compliance')).toBeTruthy()
    expect(within(cmp).queryByRole('button', { name: /privileged/i })).toBeNull()
    expect(within(ent).getByText('expired')).toBeTruthy()
    await click(screen.getByRole('button', { name: 'Enable privileged delete on vol_worm_ent' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'snaplock_modify', { volume: 'vol_worm_ent', privileged_delete: 'enabled' })
    await click(screen.getByRole('button', { name: 'Privileged delete contracts/oops.docx on vol_worm_ent' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'snaplock_delete', { volume: 'vol_worm_ent', path: 'contracts/oops.docx', privileged: true })
    await click(screen.getByRole('button', { name: 'Delete audit/ledger.pdf on vol_worm_cmp' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'snaplock_delete', { volume: 'vol_worm_cmp', path: 'audit/ledger.pdf' })
    await click(within(ent).getByRole('button', { name: /commit file/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('WORM file path'), { target: { value: 'new.pdf' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^commit$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'snaplock_commit', { volume: 'vol_worm_ent', path: 'new.pdf', retention_days: 30 })
    await click(screen.getByRole('button', { name: /add snaplock volume/i }))
    await act(async () => { fireEvent.change(screen.getByLabelText('SnapLock volume name'), { target: { value: 'vol_x' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('SnapLock type'), { target: { value: 'compliance' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^create$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'snaplock_create', expect.objectContaining({ name: 'vol_x', type: 'compliance' }))
  })

  it('AutoSupport: shows the failure history, saves the edited configuration and sends a test', async () => {
    await mount(); await openNav('AutoSupport')
    expect(screen.getByText(/cannot resolve mail host 'mial.lab.local'/)).toBeTruthy()
    expect(screen.getByLabelText('Mail hosts').value).toBe('mial.lab.local')
    await act(async () => { fireEvent.change(screen.getByLabelText('Mail hosts'), { target: { value: 'mail.lab.local' } }) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Recipients'), { target: { value: 'storage-team@lab.local, ops@lab.local' } }) })
    await click(screen.getByRole('button', { name: /^save$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'autosupport_modify', { enabled: true, transport: 'smtp', mail_hosts: ['mail.lab.local'], to: ['storage-team@lab.local', 'ops@lab.local'] })
    await click(screen.getByRole('button', { name: /send test message/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'autosupport_invoke', { type: 'test' })
  })

  it('saves snapshot autodelete with its commitment from the volume settings, in one chained call', async () => {
    await mount(); await openNav('Volumes')
    await click(within(screen.getByText('vol_web_data').closest('tr')).getByRole('button', { name: /settings/i }))
    await click(screen.getByLabelText('Snapshot autodelete'))
    await act(async () => { fireEvent.change(screen.getByLabelText('Autodelete commitment'), { target: { value: 'disrupt' } }) })
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: /^save$/i }))
    expect(api.action).toHaveBeenCalledWith('s1', 'modify_autodelete', { volume: 'vol_web_data', enabled: true, commitment: 'disrupt' })
    expect(api.action).toHaveBeenCalledWith('s1', 'modify_volume', expect.objectContaining({ name: 'vol_web_data' }))
  })

  it('shows how much of each aggregate is promised to volumes', async () => {
    await mount(); await openNav('Tiers \\(aggregates\\)')
    expect(screen.getByTestId('na-commit-aggr1').textContent).toMatch(/GB \(\d+%\)/)
  })

  it('shows the live lab task list with real progress and what is still missing', async () => {
    await mount()
    const panel = screen.getByTestId('na-lab-tasks')
    expect(within(panel).getByTestId('na-tasks-count').textContent).toBe('1/3')
    expect(within(panel).getByRole('img', { name: '33% of tasks complete' })).toBeTruthy()
    expect(screen.getByTestId('na-task-start').getAttribute('data-done')).toBe('true')
    expect(screen.getByTestId('na-task-nfs').getAttribute('data-done')).toBe('false')
    expect(within(screen.getByTestId('na-task-nfs')).getByText(/Still to do: NFS is not allowed on svm-prod/)).toBeTruthy()
    expect(within(screen.getByTestId('na-task-start')).queryByText(/Still to do/)).toBeNull()
    expect(within(panel).getByText('Task 3')).toBeTruthy()
  })

  it('collapses and reopens the task panel and remembers the choice', async () => {
    const store = new Map()
    vi.stubGlobal('localStorage', { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) })
    Object.defineProperty(window, 'localStorage', { value: globalThis.localStorage, configurable: true })
    await mount()
    await click(screen.getByRole('button', { name: 'Hide lab tasks' }))
    expect(screen.queryByTestId('na-lab-tasks')).toBeNull()
    expect(screen.getByRole('button', { name: /Tasks 1\/3/ }).getAttribute('aria-pressed')).toBe('false')
    cleanup()
    await mount()
    expect(screen.queryByTestId('na-lab-tasks')).toBeNull()  // remembered
    await click(screen.getByRole('button', { name: /Tasks 1\/3/ }))
    expect(screen.getByTestId('na-lab-tasks')).toBeTruthy()
    vi.unstubAllGlobals()
  })

  it('celebrates completion only when every task is done', async () => {
    api.getState.mockResolvedValue({ state: { ...STATE, lab: { done: 3, total: 3, tasks: STATE.lab.tasks.map((t) => ({ ...t, done: true, detail: '' })) } } })
    await mount()
    expect(screen.getByText(/All tasks complete/)).toBeTruthy()
    cleanup()
    api.getState.mockResolvedValue({ state: STATE })
    await mount()
    expect(screen.queryByText(/All tasks complete/)).toBeNull()
  })

  it('has no task panel for a lab without a task list', async () => {
    const rest = { ...STATE }
    delete rest.lab
    api.getState.mockResolvedValue({ state: rest })
    await mount()
    expect(screen.queryByTestId('na-lab-tasks')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Tasks/ })).toBeNull()
  })

  it('shows the live VMware connections page only when the lab is linked to vCenter', async () => {
    const vmware = {
      hosts: [{ id: 'host-01', name: 'esxi-01.fixitlab.local', ip: '192.168.10.11', iqn: 'iqn.1998-01.com.vmware:esxi-01', in_igroup: true, luns: ['/vol/vol_vmware_san/ds01'] },
        { id: 'host-02', name: 'esxi-02.fixitlab.local', ip: '192.168.10.12', iqn: 'iqn.1998-01.com.vmware:esxi-02-r2', in_igroup: false, luns: [] }],
      datastores: [
        { name: 'datastore-nfs-01', type: 'NFS', backing: { kind: 'nfs', svm: 'svm-prod', volume: 'vol_vmware_nfs' }, accessible: false, read_only: false,
          reason: 'no rule in export policy pol_vmware matches 192.168.10.11', mounted_hosts: [], capacity_gb: 800, free_gb: 280,
          host_status: {}, vms: [{ name: 'db-prod-01', power: 'poweredOn', storage_state: 'inaccessible' }] },
        { name: 'datastore-ssd-01', type: 'VMFS', backing: { kind: 'lun', svm: 'svm-prod', lun: '/vol/vol_vmware_san/ds01' }, accessible: true, read_only: false,
          reason: '', mounted_hosts: ['host-01'], capacity_gb: 600, free_gb: 220, host_status: { 'host-01': { state: 'ok' }, 'host-02': { state: 'inaccessible' } }, vms: [] },
      ],
    }
    api.getState.mockResolvedValue({ state: { ...STATE, vmware, volumes: STATE.volumes.map((v, i) => (i === 0 ? { ...v, consumers: ['VMware datastore datastore-nfs-01 (2 VMs)'] } : v)) } })
    await mount()
    await openNav('VMware connections')
    const page = screen.getByTestId('na-vmware')
    expect(page.textContent).toContain('192.168.10.12')
    expect(page.textContent).toContain('No — cannot log in')
    expect(page.textContent).toContain('svm-prod:/vol_vmware_nfs')
    expect(page.textContent).toContain('Inaccessible')
    expect(page.textContent).toContain('no rule in export policy pol_vmware matches 192.168.10.11')
    expect(page.textContent).toContain('db-prod-01')
    expect(page.textContent).toContain('Read-only') // ssd-01 is only partly mounted, shown as degraded rather than healthy
    await openNav('Volumes')
    expect(screen.getByText('VMware datastore datastore-nfs-01 (2 VMs)')).toBeTruthy()
    cleanup()
    api.getState.mockResolvedValue({ state: STATE })
    await mount()
    expect(screen.queryByRole('button', { name: 'VMware connections' })).toBeNull()
  })

  it('FlexGroups, S3 and SVM-DR use the cluster\'s own objects and send validated payloads', async () => {
    api.getState.mockResolvedValue({ state: { ...STATE, flexgroups: [], s3_buckets: [], svm_dr: [{ id: 'svmdr1', source_svm: 'svm-prod', dest_svm: 'svm-dr', state: 'uninitialized', lag_sec: null, last_transfer: '-' }] } })
    await mount(); await openNav('FlexGroups')
    expect(screen.getByTestId('na-flexgroups').textContent).toContain('No FlexGroups yet')
    await click(screen.getByRole('button', { name: /create flexgroup/i }))
    fireEvent.change(screen.getByLabelText('FlexGroup name'), { target: { value: 'fg_media' } })
    await click(screen.getByLabelText('Aggregate aggr2'))
    fireEvent.change(screen.getByLabelText('FlexGroup size (GB)'), { target: { value: '800' } })
    await click(screen.getByRole('button', { name: /^create$/i }))
    expect(api.createFlexgroup).toHaveBeenCalledWith('s1', { name: 'fg_media', svm: 'svm-prod', aggregates: ['aggr1', 'aggr2'], size_gb: 800 })
    await openNav('ONTAP S3')
    expect(screen.getByTestId('na-s3').textContent).toContain('No storage VM allows S3 yet')
    await openNav('SVM-DR')
    expect(screen.getByRole('button', { name: 'Initialize' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Update' })).toBeNull()  // only a snapmirrored relationship can be updated
    await click(screen.getByRole('button', { name: 'Initialize' }))
    expect(api.action).toHaveBeenCalledWith('s1', 'svm_dr_initialize', { id: 'svmdr1' })
  })
})
