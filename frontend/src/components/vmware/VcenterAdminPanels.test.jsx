// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { CertificateManagement, DatabaseSettings, SsoConfiguration, LinkedVcenters } from './VcenterAdminPanels'
import VmwareAdministration from './VmwareAdministration'
import VmwarePermissionsPanel from './VmwarePermissionsPanel'
import VmwareOvfDeployModal from './VmwareOvfDeployModal'
import VmCreateWizard from './wizards/VmCreateWizard'

afterEach(() => cleanup())

const reject = (error) => vi.fn(async () => { throw { response: { data: { error } } } })  // eslint-disable-line no-throw-literal

const VC = {
  cert: { subject: 'vcenter.fixitlab.local', issuer: 'VMCA', serial: 2 },
  cert_view: { valid: false, days_left: -2, not_before: '2025-10-01T00:00:00Z', not_after: '2026-10-20T00:00:00Z' },
  stale_services: ['vmware-vpxd', 'vsphere-ui'],
  db: { retention_days: 180 },
  partition_view: [{ mount: '/storage/seat', used_gb: 24.8, size_gb: 25, used_pct: 99.3 }],
  sso: { policy: { max_failed: 1, interval_s: 86400, unlock_s: 0 }, password_policy: { min_length: 8, lifetime_days: 90 } },
  elm: { peer_fqdn: 'vc-dr.fixitlab.local', peer_domain: 'dr.local', peer_skew_s: 720, peer_ntp: null, local_ntp: 'ntp.fixitlab.local', joined: false },
}

describe('CertificateManagement', () => {
  it('shows the expiry and the services still on the old certificate', () => {
    render(<CertificateManagement vcenter={VC} onAction={vi.fn()} acting={false} />)
    expect(screen.getByText('Expired')).toBeTruthy()
    expect(screen.getByTestId('cert-stale').textContent).toMatch(/vmware-vpxd, vsphere-ui/)
  })

  it('sends the entered validity and shows the server refusal', async () => {
    const onAction = reject('Validity (days) must be between 30 and 730')
    render(<CertificateManagement vcenter={VC} onAction={onAction} acting={false} />)
    fireEvent.change(screen.getByLabelText(/Validity/), { target: { value: '10' } })
    fireEvent.click(screen.getByRole('button', { name: 'Renew' }))
    expect(onAction).toHaveBeenCalledWith('renew_machine_cert', { validity_days: '10' })
    await waitFor(() => expect(screen.getByTestId('cert-error').textContent).toMatch(/between 30 and 730/))
  })
})

describe('DatabaseSettings and SsoConfiguration', () => {
  it('saves the retention and shows the partition usage', () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    render(<DatabaseSettings vcenter={VC} onAction={onAction} acting={false} />)
    expect(screen.getByText(/24.8 of 25 GB \(99.3%\)/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/Retention/), { target: { value: '60' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(onAction).toHaveBeenCalledWith('set_db_retention', { retention_days: '60' })
  })

  it('saves all three lockout fields', () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    render(<SsoConfiguration vcenter={VC} onAction={onAction} acting={false} />)
    fireEvent.change(screen.getByLabelText(/Maximum failed attempts/), { target: { value: '5' } })
    fireEvent.change(screen.getByLabelText(/Failure interval/), { target: { value: '180' } })
    fireEvent.change(screen.getByLabelText(/Unlock time/), { target: { value: '900' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save lockout policy' }))
    expect(onAction).toHaveBeenCalledWith('sso_set_lockout_policy', { max_failed: '5', interval_s: '180', unlock_s: '900' })
  })
})

describe('LinkedVcenters', () => {
  it('sends the NTP server and the join request and hides both once joined', async () => {
    const onAction = reject('Join failed: the clock on vc-dr.fixitlab.local is 12 minutes off')
    const { rerender } = render(<LinkedVcenters vcenter={VC} linkedMode={false} onAction={onAction} acting={false} />)
    expect(screen.getByText('12 minutes')).toBeTruthy()
    expect(screen.getByText('ntp.fixitlab.local')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('NTP server'), { target: { value: 'ntp.fixitlab.local' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply and synchronise' }))
    expect(onAction).toHaveBeenCalledWith('elm_sync_dr_time', { ntp_server: 'ntp.fixitlab.local' })
    fireEvent.change(screen.getByLabelText('vCenter Server (FQDN)'), { target: { value: 'vc-dr.fixitlab.local' } })
    fireEvent.change(screen.getByLabelText('SSO domain to join'), { target: { value: 'vsphere.local' } })
    fireEvent.click(screen.getByRole('button', { name: 'Join' }))
    expect(onAction).toHaveBeenCalledWith('elm_join', { vcenter: 'vc-dr.fixitlab.local', sso_domain: 'vsphere.local' })
    await waitFor(() => expect(screen.getByTestId('elm-error').textContent).toMatch(/12 minutes off/))
    rerender(<LinkedVcenters vcenter={{ ...VC, elm: { ...VC.elm, joined: true, peer_domain: 'vsphere.local' } }} linkedMode onAction={onAction} acting={false} />)
    expect(screen.queryByRole('button', { name: 'Join' })).toBeNull()
    expect(screen.getByText('Enabled')).toBeTruthy()
  })
})

describe('Administration users table', () => {
  const users = [
    { id: 'u1', username: 'administrator@vsphere.local', role: 'Administrator', enabled: true, builtin: true, sso_status: 'Locked' },
    { id: 'u2', username: 'lab_vmware', role: 'Virtual Machine User', enabled: true, builtin: true, sso_status: 'Enabled' },
  ]

  it('offers Unlock only for a locked account and shows its status', () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    render(<VmwareAdministration users={users} rolesCatalog={['Administrator', 'Read Only']} permissions={[]} inventory={{ vcenter: VC }} onAction={onAction} acting={false} />)
    expect(screen.getByTestId('user-status-administrator@vsphere.local').textContent).toBe('Locked')
    expect(screen.getAllByRole('button', { name: 'Unlock' })).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Unlock' }))
    expect(onAction).toHaveBeenCalledWith('sso_unlock_user', { user_id: 'u1', username: 'administrator@vsphere.local' })
  })

  it('shows the password refusal from the server when a reset is rejected', async () => {
    const onAction = reject('Password must be at least 8 characters')
    render(<VmwareAdministration users={users} rolesCatalog={['Administrator']} permissions={[]} inventory={{ vcenter: VC }} onAction={onAction} acting={false} />)
    fireEvent.click(screen.getAllByRole('button', { name: 'Reset password' })[0])
    fireEvent.change(screen.getByPlaceholderText('New password'), { target: { value: 'longenough' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.getByTestId('users-error').textContent).toMatch(/at least 8/))
  })

  it('reaches the new administration views from the left rail', () => {
    render(<VmwareAdministration users={users} rolesCatalog={['Administrator']} permissions={[]} inventory={{ vcenter: VC, linked_mode: false }} onAction={vi.fn()} acting={false} />)
    fireEvent.click(screen.getByRole('button', { name: 'Certificate Management' }))
    expect(screen.getByTestId('cert-management')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Database' }))
    expect(screen.getByTestId('db-settings')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Linked vCenter Servers' }))
    expect(screen.getByTestId('linked-vcenters')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Configuration' }))
    expect(screen.getByTestId('sso-config')).toBeTruthy()
  })
})

describe('VmwarePermissionsPanel inheritance', () => {
  const permissions = [
    { id: 'perm-root', entity: 'vCenter', principal: 'VSPHERE.LOCAL\\Administrators', role: 'Administrator', propagate: true },
    { id: 'p-dc', entity: 'DC-Prod', principal: 'jdoe', role: 'Read Only', propagate: true },
    { id: 'p-dc-np', entity: 'DC-Prod', principal: 'ghost', role: 'Read Only', propagate: false },
    { id: 'p-vm', entity: 'web-prod-01', entity_id: 'vm-web', principal: 'jdoe', role: 'Virtual Machine User', propagate: false },
  ]

  it('lists inherited permissions without a Remove button and skips non-propagating ones', () => {
    render(<VmwarePermissionsPanel entityName="web-prod-01" entityId="vm-web" entityType="vm" permissions={permissions} rolesCatalog={['Read Only']} onAction={vi.fn()} acting={false} />)
    expect(screen.getByTestId('perm-defined-p-dc').textContent).toBe('DC-Prod (inherited)')
    expect(screen.queryByTestId('perm-defined-p-dc-np')).toBeNull()
    expect(screen.getAllByRole('button', { name: 'Remove' })).toHaveLength(1)
  })
})

describe('OVF deploy modal', () => {
  const library = [{ id: 'cl', name: 'Lib', items: [
    { id: 'a', name: 'rhel8-minimal.ova', os: 'Linux', size_mb: 512, description: 'RHEL 8.6 current image', version: '8.6', status: 'current' },
    { id: 'b', name: 'rhel8-minimal-eol.ova', os: 'Linux', size_mb: 480, description: 'end of life, do not deploy', status: 'eol' },
  ] }]
  const hosts = [{ id: 'h1', name: 'esxi-01', status: 'connected' }, { id: 'h2', name: 'esxi-02', status: 'connected' }]
  const datastores = [{ id: 'd1', name: 'ds1', accessible: true }, { id: 'd2', name: 'ds2', accessible: true }]
  const networks = [{ id: 'n1', name: 'VM Network' }, { id: 'n2', name: 'Prod' }]

  it('shows the selected item description and sends placement and power-on', async () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    render(<VmwareOvfDeployModal contentLibrary={library} hosts={hosts} datastores={datastores} networks={networks} onClose={vi.fn()} onAction={onAction} />)
    expect(screen.getByTestId('ovf-description').textContent).toMatch(/RHEL 8.6 current image/)
    fireEvent.change(screen.getByRole('combobox', { name: /OVF\/OVA template/ }), { target: { value: 'rhel8-minimal-eol.ova' } })
    expect(screen.getByTestId('ovf-description').textContent).toMatch(/end of life/)
    fireEvent.change(screen.getByRole('combobox', { name: /OVF\/OVA template/ }), { target: { value: 'rhel8-minimal.ova' } })
    fireEvent.change(screen.getByLabelText('VM name'), { target: { value: 'rhel8-app-02' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Host' }), { target: { value: 'h2' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Datastore' }), { target: { value: 'd2' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Network' }), { target: { value: 'n2' } })
    fireEvent.click(screen.getByLabelText('Power on after deployment'))
    fireEvent.click(screen.getByRole('button', { name: 'Deploy OVF' }))
    await waitFor(() => expect(onAction).toHaveBeenCalled())
    expect(onAction).toHaveBeenCalledWith('deploy_ovf', {
      ovf_name: 'rhel8-minimal.ova', vm_name: 'rhel8-app-02', host_id: 'h2', datastore_id: 'd2', network_id: 'n2', power_on: true,
    })
  })

  it('shows the refusal when the deployment is rejected', async () => {
    const onAction = reject('Datastore ds1 has 2 GB free; this VM needs 4 GB')
    render(<VmwareOvfDeployModal contentLibrary={library} hosts={hosts} datastores={datastores} networks={networks} onClose={vi.fn()} onAction={onAction} />)
    fireEvent.click(screen.getByRole('button', { name: 'Deploy OVF' }))
    await waitFor(() => expect(screen.getByTestId('ovf-error').textContent).toMatch(/2 GB free/))
  })
})

describe('New Virtual Machine wizard', () => {
  it('sends the chosen disk provisioning and summarises the datastore, network and firmware', async () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    const hosts = [{ id: 'h1', name: 'esxi-01', status: 'connected' }]
    const datastores = [{ id: 'd1', name: 'datastore-nfs-01', accessible: true }]
    const networks = [{ id: 'n1', name: 'Prod-VLAN-120' }]
    render(<VmCreateWizard hosts={hosts} datastores={datastores} networks={networks} onClose={vi.fn()} onAction={onAction} />)
    const next = () => fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    next()
    fireEvent.change(screen.getByPlaceholderText('app-server-01'), { target: { value: 'app-prod-02' } })
    for (let i = 0; i < 8; i += 1) next()
    expect(screen.getByText('Disk provisioning')).toBeTruthy()
    fireEvent.change(screen.getByDisplayValue(/Thick provision/), { target: { value: 'thin' } })
    next(); next(); next()
    expect(screen.getByText(/Datastore:/).parentElement.textContent).toMatch(/datastore-nfs-01/)
    expect(screen.getByText(/Network:/).parentElement.textContent).toMatch(/Prod-VLAN-120/)
    expect(screen.getByText(/40 GB thin/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Finish' }))
    await waitFor(() => expect(onAction).toHaveBeenCalled())
    expect(onAction.mock.calls[0][1]).toMatchObject({ name: 'app-prod-02', disk_provisioning: 'thin', firmware: 'BIOS' })
  })
})
