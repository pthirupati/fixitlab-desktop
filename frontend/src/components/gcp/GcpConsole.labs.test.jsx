// @vitest-environment jsdom
/**
 * Controls the gcp-* labs depend on. Each one must call the real engine action through gcpApi (the backend decides
 * the outcome); the console never fakes a result in the browser.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act, screen, fireEvent } from '@testing-library/react'

const ok = () => vi.fn(async () => ({ ok: true, message: 'ok' }))
const api = {
  getState: vi.fn(),
  action: ok(),
  login: ok(),
  updateFirewallRule: ok(),
  createFirewallRule: ok(),
  deleteFirewallRule: ok(),
  sshExec: vi.fn(async () => ({ ok: true, stdout: 'web01', message: 'web01' })),
  setBucketUniformAccess: ok(),
  setBucketPublicAccessPrevention: ok(),
  removeBucketIam: ok(),
  addBucketIam: ok(),
  resizeDisk: ok(),
  attachDisk: ok(),
  createSnapshot: ok(),
  setScheduling: ok(),
  setServiceAccount: ok(),
  setMachineType: ok(),
  setNetworkTags: ok(),
  connectivityTest: vi.fn(async () => ({ ok: true, verdict: 'UNREACHABLE', trace: ['Ingress firewall at web01: DENY'] })),
}

vi.mock('../../api/gcp', () => ({ gcpApi: api, default: api }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() }, Toaster: () => null }))

const STATE = {
  session: { logged_in: true, user: 'admin@fixitlab.io' },
  project: { id: 'p', name: 'Project' },
  goal: { title: 'Lab goal', objective: 'Fix it' },
  broken: {},
  client_ip: '203.0.113.25',
  lab: { total: 2, done: 1, tasks: [
    { id: 'a', text: 'First task', do: 'Do a', done: true, detail: '' },
    { id: 'b', text: 'Second task', do: 'Do b', done: false, detail: 'still blocked' },
  ] },
  networks: [{ name: 'vpc-prod', mode: 'custom', subnets: [{ name: 's1', region: 'us-central1', range: '10.128.0.0/20' }] }],
  instances: [{ id: 'vm1', name: 'web01', zone: 'us-central1-a', machine_type: 'e2-medium', status: 'RUNNING', internal_ip: '10.128.0.4',
    external_ip: '34.1.1.1', tags: ['web'], scheduling: { provisioning_model: 'SPOT', automatic_restart: false, on_host_maintenance: 'TERMINATE' },
    service_account: 'sa@x', scopes: ['devstorage.read_only'] }],
  service_accounts: [{ email: 'sa@x' }],
  firewall_rules: [{ id: 'f1', name: 'allow-ssh-corp', network: 'vpc-prod', direction: 'INGRESS', priority: 1000, action: 'ALLOW',
    source_ranges: ['203.0.113.0/24'], protocols: 'tcp:22', target_tags: ['web'] }],
  disks: [{ id: 'd1', name: 'app-data', zone: 'us-central1-a', size_gb: 50, type: 'pd-ssd', attached_to: 'web01', boot: false }],
  buckets: [{ name: 'exports', location: 'US', storage_class: 'STANDARD', objects: [], uniform_access: false,
    public_access_prevention: 'inherited', iam: [{ member: 'allUsers', role: 'roles/storage.objectViewer' }],
    public_via: ['IAM: allUsers has roles/storage.objectViewer'] }],
  iam_bindings: [{ member: 'user:admin@fixitlab.io', role: 'roles/owner' }],
  routes: [], routers: [], evidence: [], alert_policies: [], notification_channels: [], log_entries: [],
}

let GcpConsole
async function mount() {
  await act(async () => { render(<GcpConsole sessionId="s1" scenario={{ slug: 'gcp-x', title: 'T' }} />) })
}
const nav = async (label) => { await act(async () => { fireEvent.click(screen.getAllByText(label)[0]) }) }

describe('GcpConsole lab controls', () => {
  beforeEach(async () => {
    Object.values(api).forEach((f) => f.mockClear?.())
    api.getState.mockResolvedValue({ state: STATE })
    ;({ default: GcpConsole } = await import('./GcpConsole'))
  })
  afterEach(() => cleanup())

  it('shows the per-task checklist for a graded lab', async () => {
    await mount()
    expect(screen.getByTestId('gcp-lab-tasks')).toBeTruthy()
    expect(screen.getByTestId('gcp-tasks-count').textContent).toBe('1/2')
    expect(screen.getByTestId('gcp-task-b').getAttribute('data-done')).toBe('false')
  })

  it('turns deletion protection on from the instance editor', async () => {
    await mount()
    await nav('VM instances')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^\s*Edit$/ })) })
    await act(async () => { fireEvent.click(screen.getByLabelText('Enable deletion protection')) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save' })) })
    expect(api.action).toHaveBeenCalledWith('s1', 'set_deletion_protection', { instance_name: 'web01', enabled: true })
  })

  it('edits a firewall rule through update_firewall_rule', async () => {
    await mount()
    await nav('VPC network')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Edit rule allow-ssh-corp' })) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Priority'), { target: { value: '400' } }) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save' })) })
    expect(api.updateFirewallRule).toHaveBeenCalledTimes(1)
    const [sid, name, body] = api.updateFirewallRule.mock.calls[0]
    expect([sid, name, body.priority, body.source_ranges]).toEqual(['s1', 'allow-ssh-corp', 400, ['203.0.113.0/24']])
  })

  it('creates a firewall rule with a source range and tag', async () => {
    await mount()
    await nav('VPC network')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Create firewall rule/ })) })
    await act(async () => { fireEvent.change(screen.getByLabelText('IP ranges'), { target: { value: '35.235.240.0/20' } }) })
    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: 'Create' }).pop()) })
    const body = api.createFirewallRule.mock.calls[0][1]
    expect(body.source_ranges).toEqual(['35.235.240.0/20'])
    expect(body.target_tags).toEqual(['web'])
    expect(body.direction).toBe('INGRESS')
  })

  it('runs a command over SSH, optionally through IAP', async () => {
    await mount()
    await nav('VM instances')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'SSH web01' })) })
    await act(async () => { fireEvent.click(screen.getByLabelText('Use IAP tunnel')) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Command'), { target: { value: 'lsblk' } }) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Run command' })) })
    expect(api.sshExec).toHaveBeenCalledWith('s1', 'web01', 'lsblk', { viaIap: true, asMember: 'user:admin@fixitlab.io' })
    expect(screen.getByLabelText('SSH output').textContent).toContain('$ lsblk')
  })

  it('configures scheduling through set_scheduling', async () => {
    await mount()
    await nav('VM instances')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Configure web01' })) })
    await act(async () => { fireEvent.change(screen.getByLabelText('Provisioning model'), { target: { value: 'STANDARD' } }) })
    await act(async () => { fireEvent.click(screen.getByLabelText('Automatic restart')) })
    await act(async () => { fireEvent.change(screen.getByLabelText('On host maintenance'), { target: { value: 'MIGRATE' } }) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save availability policy' })) })
    expect(api.setScheduling).toHaveBeenCalledWith('s1', 'web01', { provisioning_model: 'STANDARD', automatic_restart: true, on_host_maintenance: 'MIGRATE' })
  })

  it('resizes and snapshots a disk', async () => {
    await mount()
    await nav('Disks')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Snapshot app-data' })) })
    expect(api.createSnapshot).toHaveBeenCalledWith('s1', 'app-data', 'app-data-snap')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resize app-data' })) })
    await act(async () => { fireEvent.change(screen.getByLabelText('New size (GB)'), { target: { value: '200' } }) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Resize' })) })
    expect(api.resizeDisk).toHaveBeenCalledWith('s1', 'app-data', 200)
  })

  it('bucket card exposes the public path and the access controls', async () => {
    await mount()
    await nav('Cloud Storage')
    expect(screen.getByText(/Public to the internet/)).toBeTruthy()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Access control: Fine-grained/ })) })
    expect(api.setBucketUniformAccess).toHaveBeenCalledWith('s1', 'exports', true)
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Public access prevention: Not enforced/ })) })
    expect(api.setBucketPublicAccessPrevention).toHaveBeenCalledWith('s1', 'exports', 'enforced')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Remove allUsers roles/storage.objectViewer' })) })
    expect(api.removeBucketIam).toHaveBeenCalledWith('s1', 'exports', 'allUsers', 'roles/storage.objectViewer')
  })

  it('runs a Connectivity Test and shows the trace', async () => {
    await mount()
    await nav('Connectivity Tests')
    await act(async () => { fireEvent.change(screen.getByLabelText('Destination IP address'), { target: { value: '10.128.0.4' } }) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Run test' })) })
    expect(api.connectivityTest).toHaveBeenCalledWith('s1', { destination_ip: '10.128.0.4', destination_port: 22, source_ip: '203.0.113.25' })
    expect(await screen.findByText(/Ingress firewall at web01: DENY/)).toBeTruthy()
  })
})
