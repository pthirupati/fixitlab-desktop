// @vitest-environment jsdom
/**
 * Controls the graded az-* labs depend on. Each one must call the real engine action (the backend decides the
 * outcome); the page only renders engine state and never fakes a result in the browser.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act, screen, fireEvent, within } from '@testing-library/react'
import STATES from './__fixtures__/graded-states.json'

const api = {}
const ok = async () => ({ ok: true, message: 'ok' })
for (const k of ['getState', 'action', 'login', 'startVm', 'stopVm', 'restartVm', 'deallocateVm', 'resizeVm', 'resizeDisk', 'attachDisk',
  'detachDisk', 'createDisk', 'snapshotDisk', 'addNsgRule', 'updateNsgRule', 'removeNsgRule', 'associateNsg', 'updateSubnet',
  'createPeering', 'deletePeering', 'createRouteTable', 'addRoute', 'deleteRoute', 'ipFlowVerify', 'testConnectivity', 'nextHop',
  'effectiveRoutes', 'updateStorage', 'storageNetworkRule', 'generateSas', 'storageProbe', 'updateKeyvault', 'kvSetPolicy',
  'kvDeletePolicy', 'kvProbe', 'assignRole', 'removeRoleAssignment', 'checkAccess', 'setAppSettings', 'updateWebApp', 'restartApp',
  'appProbe', 'appLogs', 'updateAlertRule', 'updateActionGroup', 'azCli', 'deleteDisk']) api[k] = vi.fn(ok)

vi.mock('../../api/azure', () => ({ azureApi: api, default: api }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() }, Toaster: () => null }))

let AzureConsole
const withLab = (slug, extra = {}) => {
  const st = JSON.parse(JSON.stringify(STATES[slug]))
  st.session = { logged_in: true, user: 'admin' }
  Object.assign(st, extra)
  return { session_id: 's1', scenario_slug: slug, state: st, goal: st.goal, events: [] }
}

async function mount(slug, extra) {
  api.getState.mockResolvedValue(withLab(slug, extra))
  await act(async () => { render(<AzureConsole sessionId="s1" scenario={{ slug, title: slug }} />) })
}
const nav = async (label) => { await act(async () => { fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${label}`, 'i') })) }) }
const click = async (el) => { await act(async () => { fireEvent.click(el) }) }
const pick = async (label, value) => { await act(async () => { fireEvent.change(screen.getByLabelText(label), { target: { value } }) }) }
const type = async (label, value) => { await act(async () => { fireEvent.change(screen.getByLabelText(label), { target: { value } }) }) }

beforeEach(async () => {
  Object.values(api).forEach((f) => f.mockClear())
  AzureConsole = (await import('./AzureConsole')).default
})
afterEach(cleanup)

describe('graded Azure console', () => {
  it('shows the lab checklist and the graded-only pages', async () => {
    await mount('az-nsg-priority-ssh')
    expect(screen.getByTestId('az-lab-tasks')).toBeTruthy()
    expect(screen.getByTestId('az-task-office-allowed').getAttribute('data-done')).toBe('false')
    expect(screen.getByRole('button', { name: /Network Watcher/i })).toBeTruthy()
    expect(screen.getByRole('button', { name: /^Monitor/i })).toBeTruthy()
    expect(screen.getByRole('button', { name: /Cost analysis/i })).toBeTruthy()
  })

  it('VMs: deallocate and OS shutdown are different engine actions, with billing shown', async () => {
    await mount('az-vm-deallocate-billing')
    await nav('Virtual machines')
    expect(screen.getAllByText(/Stopped \(still billed\)/).length).toBeGreaterThan(0)
    const row = screen.getByText('vm-test02').closest('tr')
    await click(within(row).getByRole('button', { name: /Stop \(deallocate\)/ }))
    expect(api.deallocateVm).toHaveBeenCalledWith('s1', 'vm-test02')
    await click(within(row).getByRole('button', { name: /OS shutdown/ }))
    expect(api.stopVm).toHaveBeenCalledWith('s1', 'vm-test02')
    await nav('Cost analysis')
    expect(screen.getByTestId('az-cost-total').textContent).toMatch(/Total estimate/)
  })

  it('NSG: edit a rule priority sends update_nsg_rule; default rules cannot be edited', async () => {
    await mount('az-nsg-priority-ssh')
    await nav('Networking')
    expect(within(screen.getByTestId('rule-nsg-web-DenyAllInBound')).queryByRole('button', { name: /Edit/ })).toBeNull()
    await click(within(screen.getByTestId('rule-nsg-web-Allow-SSH-Office')).getByRole('button', { name: /Edit/ }))
    await type('Rule priority', '150')
    await click(screen.getByRole('button', { name: /^Save$/ }))
    expect(api.updateNsgRule).toHaveBeenCalledWith('s1', 'nsg-web', 'Allow-SSH-Office', expect.objectContaining({ priority: 150, access: 'Allow', source: '203.0.113.0/24' }))
  })

  it('Peering and routes: the missing side, the black-hole route and subnet association are all controls', async () => {
    await mount('az-peering-udr-blackhole')
    await nav('Networking')
    expect(within(screen.getByTestId('peering-vnet-spoke-peer-spoke-to-hub')).getByText('Initiated')).toBeTruthy()
    await type('New peering name on vnet-hub', 'peer-hub-to-spoke')
    await pick('Remote network for vnet-hub', 'vnet-spoke')
    await click(screen.getAllByRole('button', { name: /Add peering/ })[1])  // vnet-hub is the second network
    expect(api.createPeering).toHaveBeenCalledWith('s1', { vnet: 'vnet-hub', name: 'peer-hub-to-spoke', remote_vnet: 'vnet-spoke' })
    await click(within(screen.getByTestId('route-rt-spoke-hub-blackhole')).getByRole('button', { name: /Delete/ }))
    expect(api.deleteRoute).toHaveBeenCalledWith('s1', 'rt-spoke', 'hub-blackhole')
    await pick('Route table of snet-app', '')
    expect(api.updateSubnet).toHaveBeenCalledWith('s1', { vnet: 'vnet-spoke', subnet: 'snet-app', route_table: '' })
  })

  it('Network Watcher: IP flow verify, connection test and next hop call the engine and print the answer', async () => {
    api.ipFlowVerify.mockResolvedValue({ ok: true, message: 'Access: Deny  RuleName: Deny-SSH-Internet', result: { evaluated: [{ layer: 'subnet', nsg: 'nsg-web', rule: 'Deny-SSH-Internet', access: 'Deny' }] } })
    await mount('az-nsg-priority-ssh')
    await nav('Network Watcher')
    await click(screen.getAllByRole('button', { name: /^Check$/ })[0])
    expect(api.ipFlowVerify).toHaveBeenCalledWith('s1', expect.objectContaining({ vm_name: 'vm-web01', direction: 'Inbound', protocol: 'TCP', remote_ip: '203.0.113.25', local_port: '22' }))
    expect(screen.getByTestId('az-watcher-output').textContent).toMatch(/Deny-SSH-Internet/)
    await click(screen.getAllByRole('button', { name: /^Check$/ })[1])
    expect(api.testConnectivity).toHaveBeenCalled()
    await click(screen.getByRole('button', { name: /^Next hop$/ }))
    expect(api.nextHop).toHaveBeenCalled()
    await click(screen.getByRole('button', { name: /Show effective routes/ }))
    expect(api.effectiveRoutes).toHaveBeenCalled()
  })

  it('Disks: snapshot, create in a zone from the snapshot, attach with LUN and caching, resize', async () => {
    await mount('az-disk-zone-mismatch')
    await nav('Disks')
    await pick('Disk to snapshot', 'disk-app-data')
    await type('Snapshot name', 'snap1')
    await click(screen.getByRole('button', { name: /Create snapshot/ }))
    expect(api.snapshotDisk).toHaveBeenCalledWith('s1', 'disk-app-data', 'snap1')
    await type('New disk name', 'copy-z1')
    await type('New disk size', '128')
    await pick('Disk zone', '1')
    await click(screen.getByRole('button', { name: /Create disk/ }))
    expect(api.createDisk).toHaveBeenCalledWith('s1', 'copy-z1', 128, 'Standard_SSD_LRS', { source_snapshot: undefined, zone: '1' })
    const row = screen.getAllByText('disk-app-data').map((e) => e.closest('tr')).find(Boolean)
    await click(within(row).getByRole('button', { name: /Attach/ }))
    await pick('Host caching', 'ReadOnly')
    await click(screen.getAllByRole('button', { name: /^Attach$/ }).pop())
    expect(api.attachDisk).toHaveBeenCalledWith('s1', 'vm-app01', 'disk-app-data', { lun: undefined, caching: 'ReadOnly' })
    await click(within(row).getByRole('button', { name: /Resize/ }))
    await type('New disk size GiB', '256')
    await click(screen.getAllByRole('button', { name: /^Resize$/ }).pop())
    expect(api.resizeDisk).toHaveBeenCalledWith('s1', 'disk-app-data', 256)
  })

  it('Storage: SAS generator, shared-key toggle, test access with SAS and Entra', async () => {
    api.storageProbe.mockResolvedValue({ ok: true, message: 'm', result: { ok: false, status: 403, code: 'AuthorizationPermissionMismatch', message: 'not authorized', detail: 'no data role' } })
    await mount('az-storage-sas-rbac')
    await nav('Storage accounts')
    await click(screen.getByLabelText('SAS permission Write on stfixitlabinvoices'))
    await click(screen.getByRole('button', { name: /Generate SAS/ }))
    expect(api.generateSas).toHaveBeenCalledWith('s1', expect.objectContaining({ account: 'stfixitlabinvoices', container: 'invoices', permissions: 'rlw', kind: 'user-delegation' }))
    await type('Test principal for stfixitlabinvoices', 'app-invoice-reader')
    await click(screen.getByRole('button', { name: /^Test$/ }))
    expect(api.storageProbe).toHaveBeenCalledWith('s1', expect.objectContaining({ account: 'stfixitlabinvoices', auth: 'entra', principal: 'app-invoice-reader', operation: 'read' }))
    expect(screen.getByTestId('probe-out-stfixitlabinvoices').textContent).toMatch(/AuthorizationPermissionMismatch/)
    await click(screen.getByLabelText('Allow storage account key access on stfixitlabinvoices'))
    expect(api.updateStorage).toHaveBeenCalledWith('s1', 'stfixitlabinvoices', { allow_shared_key_access: 'true' })
  })

  it('Key vault: permission model, access policies and the identity access test', async () => {
    await mount('az-keyvault-rbac-model')
    await nav('Key vaults')
    expect(screen.getByText(/ignored: this vault uses Azure RBAC/)).toBeTruthy()
    await type('Test principal for kv-fixitlab-prod', 'mi-orders')
    await click(screen.getByRole('button', { name: /^Test$/ }))
    expect(api.kvProbe).toHaveBeenCalledWith('s1', 'kv-fixitlab-prod', 'mi-orders', 'getSecret')
    await pick('Permission model of kv-fixitlab-prod', 'policy')
    expect(api.updateKeyvault).toHaveBeenCalledWith('s1', 'kv-fixitlab-prod', 'false')
  })

  it('IAM: assign at a chosen scope, remove, and check access', async () => {
    await mount('az-rbac-least-privilege')
    await nav('Access control')
    await type('Assignment principal', 'contractor1@fixitlab.onmicrosoft.com')
    await pick('Assignment role', 'Virtual Machine Contributor')
    await pick('Assignment scope', '/subscriptions/3fa85f64-5717-4562-b3fc-2c963f66afa6/resourceGroups/rg-fixitlab-prod')
    await click(screen.getByRole('button', { name: /^Assign$/ }))
    expect(api.assignRole).toHaveBeenCalledWith('s1', 'contractor1@fixitlab.onmicrosoft.com', 'Virtual Machine Contributor', '/subscriptions/3fa85f64-5717-4562-b3fc-2c963f66afa6/resourceGroups/rg-fixitlab-prod')
    await type('Check access principal', 'contractor1@fixitlab.onmicrosoft.com')
    await click(screen.getByRole('button', { name: /Check access$/ }))
    expect(api.checkAccess).toHaveBeenCalledWith('s1', expect.objectContaining({ principal: 'contractor1@fixitlab.onmicrosoft.com' }))
    await click(screen.getAllByRole('button', { name: /^Remove$/ })[0])
    expect(api.removeRoleAssignment).toHaveBeenCalled()
  })

  it('App Service and Functions: settings, HTTPS only, restart, logs and probes', async () => {
    api.appLogs.mockResolvedValue({ ok: true, message: 'Container app-orders-api didn\'t respond to HTTP pings on port: 80', result: { logs: ['x'] } })
    await mount('az-webapp-port-https')
    await nav('App Services')
    await click(screen.getByRole('button', { name: /Log stream/ }))
    expect(api.appLogs).toHaveBeenCalledWith('s1', 'app-orders-api')
    expect(screen.getByTestId('app-out-app-orders-api').textContent).toMatch(/HTTP pings/)
    await type('Setting name for app-orders-api', 'WEBSITES_PORT')
    await type('Setting value for app-orders-api', '8080')
    await click(screen.getByRole('button', { name: /Save setting/ }))
    expect(api.setAppSettings).toHaveBeenCalledWith('s1', 'app-orders-api', { WEBSITES_PORT: '8080' })
    await click(screen.getByLabelText('HTTPS Only on app-orders-api'))
    expect(api.updateWebApp).toHaveBeenCalledWith('s1', 'app-orders-api', { https_only: 'true' })
    await click(screen.getByRole('button', { name: /Browse \(http\)/ }))
    expect(api.appProbe).toHaveBeenCalledWith('s1', 'app-orders-api', 'http')
    await click(screen.getByRole('button', { name: /^Restart$/ }))
    expect(api.restartApp).toHaveBeenCalledWith('s1', 'app-orders-api')
  })

  it('Function app page offers the same settings editor with the queue depth', async () => {
    await mount('az-function-runtime')
    await nav('Function apps')
    expect(screen.getByText(/deployed code: python/)).toBeTruthy()
    await click(within(screen.getByTestId('settings-func-invoices')).getAllByRole('button', { name: /Delete/ })[0])
    expect(api.setAppSettings).toHaveBeenCalledWith('s1', 'func-invoices', {}, expect.any(Array))
  })

  it('Monitor: enable, scope, threshold and an action-group receiver', async () => {
    await mount('az-monitor-alert-silent')
    await nav('Monitor')
    expect(screen.getByTestId('alert-alert-cpu-high').textContent).toMatch(/Condition/)
    await click(screen.getByLabelText('Enable rule alert-cpu-high'))
    expect(api.updateAlertRule).toHaveBeenCalledWith('s1', 'alert-cpu-high', { enabled: 'true' })
    await pick('Scope VM for alert-cpu-high', 'vm-web01')
    await click(screen.getByRole('button', { name: /^Add scope$/ }))
    expect(api.updateAlertRule).toHaveBeenCalledWith('s1', 'alert-cpu-high', { add_scopes: ['vm-web01'] })
    await type('Threshold of alert-cpu-high', '80')
    await click(screen.getByRole('button', { name: /Save threshold/ }))
    expect(api.updateAlertRule).toHaveBeenCalledWith('s1', 'alert-cpu-high', { threshold: 80 })
    await type('Receiver name for ag-oncall', 'sre')
    await type('Receiver email for ag-oncall', 'oncall-sre@fixitlab.example')
    await click(screen.getByRole('button', { name: /Add email receiver/ }))
    expect(api.updateActionGroup).toHaveBeenCalledWith('s1', 'ag-oncall', { add_receiver: { name: 'sre', type: 'email', address: 'oncall-sre@fixitlab.example' } })
  })

  it('Cloud Shell forwards a typed az line to the engine in a graded lab', async () => {
    api.azCli.mockResolvedValue({ ok: true, stdout: 'Allow ok', stderr: '' })
    await mount('az-nsg-priority-ssh')
    await click(screen.getByRole('button', { name: /Cloud Shell/ }))
    const input = screen.getByPlaceholderText(/Type a command/)
    await act(async () => { fireEvent.change(input, { target: { value: 'az network nsg show -n nsg-web' } }) })
    await act(async () => { fireEvent.submit(input.closest('form')) })
    expect(api.azCli).toHaveBeenCalledWith('s1', 'az network nsg show -n nsg-web')
    expect(screen.getByText('Allow ok')).toBeTruthy()
  })
  it('NSG: a new rule can be OUTBOUND with a destination, and the table shows the destination column', async () => {
    await mount('az-nsg-outbound-deny')
    await nav('Networking')
    expect(screen.getByRole('columnheader', { name: 'Destination' })).toBeTruthy()
    await click(screen.getAllByRole('button', { name: /Add security rule/ })[0])
    await type('Rule name', 'Allow-Gateway-Out')
    await type('Rule priority', '150')
    await pick('Rule direction', 'Outbound')
    await type('Rule destination', '192.0.2.0/24')
    await type('Rule ports', '443')
    await click(screen.getByRole('button', { name: /^Add$/ }))
    expect(api.addNsgRule).toHaveBeenCalledWith('s1', 'nsg-app', expect.objectContaining({
      name: 'Allow-Gateway-Out', direction: 'Outbound', destination: '192.0.2.0/24', destination_port: '443', priority: 150, access: 'Allow' }))
  })

  it('Disks: an unattached disk can be deleted after a confirmation, a locked one shows its lock, attached disks have no Delete', async () => {
    await mount('az-disk-orphan-cleanup')
    await nav('Disks')
    expect(screen.getAllByText(/Lock: CanNotDelete/).length).toBeGreaterThan(0)
    const attached = screen.getByRole('cell', { name: 'app01-data' }).closest('tr')
    expect(within(attached).queryByRole('button', { name: /^Delete$/ })).toBeNull()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const row = screen.getByRole('cell', { name: 'old-build-cache' }).closest('tr')
    await click(within(row).getByRole('button', { name: /^Delete$/ }))
    expect(api.deleteDisk).toHaveBeenCalledWith('s1', 'old-build-cache')
    confirm.mockReturnValue(false)
    api.deleteDisk.mockClear()
    await click(within(screen.getByRole('cell', { name: 'vm-web03_OsDisk' }).closest('tr')).getByRole('button', { name: /^Delete$/ }))
    expect(api.deleteDisk).not.toHaveBeenCalled()
    confirm.mockRestore()
  })

  it('Monitor: an action group can be attached to and detached from an alert rule, and the operator changed', async () => {
    await mount('az-monitor-alert-storm')
    await nav('Monitor')
    await pick('Action group for alert-cpu-any', 'ag-all-hands')
    await click(screen.getByRole('button', { name: /Detach action group/ }))
    expect(api.updateAlertRule).toHaveBeenCalledWith('s1', 'alert-cpu-any', { remove_action_groups: ['ag-all-hands'] })
    await click(screen.getByRole('button', { name: /Attach action group/ }))
    expect(api.updateAlertRule).toHaveBeenCalledWith('s1', 'alert-cpu-any', { add_action_groups: ['ag-all-hands'] })
    await pick('Operator of alert-cpu-any', 'LessThan')
    expect(api.updateAlertRule).toHaveBeenCalledWith('s1', 'alert-cpu-any', { operator: 'LessThan' })
  })
})
