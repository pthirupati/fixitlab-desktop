// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react'
import VamiAppliancePanel from './VamiAppliancePanel'

afterEach(() => cleanup())

const VCENTER = {
  services: {
    'vmware-vpxd': { running: false, loaded_serial: 1 },
    'vsphere-ui': { running: true, loaded_serial: 1 },
    'vmware-sts': { running: true, loaded_serial: 2 },
  },
  stale_services: ['vsphere-ui'],
  partition_view: [{ mount: '/storage/seat', disk: 'Hard disk 6', disk_capacity_gb: 50, size_gb: 25, used_gb: 24.8, used_pct: 99.3, unallocated_gb: 25 }],
}
const reject = (error) => vi.fn(async () => { throw { response: { data: { error } } } })  // eslint-disable-line no-throw-literal

describe('VamiAppliancePanel', () => {
  it('walks the update through check, stage and install, and only enables each button when its stage allows', async () => {
    const calls = []
    const onAction = vi.fn(async (action, payload) => {
      calls.push(action)
      if (action === 'vami_check_patches') return { ok: true, pending: ['vCenter Server 7.0.3.01200 (critical)'], count: 1 }
      if (action === 'vami_advance_stage') return { ok: true, stage: 'staging', progress: (calls.filter(c => c === 'vami_advance_stage').length) * 25 }
      return { ok: true }
    })
    const vami = { version: '7.0.3.01000', target_version: '7.0.3.01200', pending_patches: 1, stage: 'idle', reboot_required: false }
    const { rerender } = render(<VamiAppliancePanel vami={vami} vcenter={VCENTER} onAction={onAction} acting={false} />)
    expect(screen.getByRole('button', { name: 'Install' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Reboot appliance' }).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Check Updates' }))
    await waitFor(() => expect(screen.getByText(/7.0.3.01200 \(critical\)/)).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'Stage Update' }))
    await waitFor(() => expect(calls.filter(c => c === 'vami_advance_stage')).toHaveLength(4))
    rerender(<VamiAppliancePanel vami={{ ...vami, stage: 'staged' }} vcenter={VCENTER} onAction={onAction} acting={false} />)
    expect(screen.getByRole('button', { name: 'Install' }).disabled).toBe(false)
    rerender(<VamiAppliancePanel vami={{ ...vami, stage: 'installed', reboot_required: true }} vcenter={VCENTER} onAction={onAction} acting={false} />)
    expect(screen.getByRole('button', { name: 'Reboot appliance' }).disabled).toBe(false)
    expect(screen.getByTestId('vami-version').textContent).toMatch(/reboot required/)
  })

  it('shows the pre-check refusal inline when the install is rejected', async () => {
    const onAction = reject('Pre-update check failed: there is no recent file-based backup and no snapshot of the appliance VM.')
    render(<VamiAppliancePanel vami={{ version: '7.0.3.01000', pending_patches: 1, stage: 'staged' }} vcenter={VCENTER} onAction={onAction} acting={false} />)
    fireEvent.click(screen.getByRole('button', { name: 'Install' }))
    await waitFor(() => expect(screen.getByTestId('vami-error').textContent).toMatch(/no recent file-based backup/))
  })

  it('sends the backup location', async () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    render(<VamiAppliancePanel vami={{ version: '7.0.3.01000' }} vcenter={VCENTER} onAction={onAction} acting={false} />)
    fireEvent.change(screen.getByPlaceholderText('protocol://server/path'), { target: { value: 'sftp://backup.fixitlab.local/vcsa' } })
    fireEvent.click(screen.getByRole('button', { name: 'Back up now' }))
    expect(onAction).toHaveBeenCalledWith('vami_backup', { location: 'sftp://backup.fixitlab.local/vcsa' })
  })

  it('lists services with their certificate state and sends restart, start and stop per service', () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    render(<VamiAppliancePanel vami={{}} vcenter={VCENTER} onAction={onAction} acting={false} />)
    const rows = within(screen.getByTestId('vami-services')).getAllByRole('row')
    expect(rows[1].textContent).toMatch(/Stopped/)
    expect(rows[2].textContent).toMatch(/Previous certificate/)
    fireEvent.click(within(rows[1]).getByRole('button', { name: 'Start' }))
    expect(onAction).toHaveBeenCalledWith('vami_service', { service: 'vmware-vpxd', operation: 'start' })
    fireEvent.click(within(rows[2]).getByRole('button', { name: 'Restart' }))
    expect(onAction).toHaveBeenCalledWith('vami_service', { service: 'vsphere-ui', operation: 'restart' })
    fireEvent.click(within(rows[3]).getByRole('button', { name: 'Stop' }))
    expect(onAction).toHaveBeenCalledWith('vami_service', { service: 'vmware-sts', operation: 'stop' })
    fireEvent.click(screen.getByRole('button', { name: 'Restart all services' }))
    expect(onAction).toHaveBeenCalledWith('vami_service', { service: 'all', operation: 'restart' })
  })

  it('shows the partition usage and extends a partition, showing the refusal when there is no space', async () => {
    const onAction = reject('No unallocated space behind /storage/seat')
    render(<VamiAppliancePanel vami={{}} vcenter={VCENTER} onAction={onAction} acting={false} />)
    const row = within(screen.getByTestId('vami-disks')).getAllByRole('row')[1]
    expect(row.textContent).toMatch(/24.8 GB \(99.3%\)/)
    fireEvent.click(within(row).getByRole('button', { name: 'Extend' }))
    expect(onAction).toHaveBeenCalledWith('vami_extend_disk', { mount: '/storage/seat' })
    await waitFor(() => expect(screen.getByTestId('vami-error').textContent).toMatch(/No unallocated space/))
  })
})
