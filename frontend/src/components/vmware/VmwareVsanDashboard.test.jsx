// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, within } from '@testing-library/react'
import VmwareVsanDashboard from './VmwareVsanDashboard'

afterEach(cleanup)

const E1 = 'esxi-01.fixitlab.local'
const E2 = 'esxi-02.fixitlab.local'
const VSAN = (o = {}) => ({
  mode: 'disk_groups', health: 'warning', cluster_status: 'degraded', capacity_raw_tb: 3.6, min_raw_tb: 7.2, policy: 'FTT=1',
  disk_groups: [{ host: E1, disks: [{ id: 'a1', tier: 'cache', type: 'ssd', size_tb: 0.4 }, { id: 'a2', tier: 'capacity', type: 'hdd', size_tb: 1.8 }] }],
  unclaimed_disks: [
    { id: 'b1', host: E2, type: 'ssd', size_tb: 0.4, state: 'eligible' },
    { id: 'b2', host: E2, type: 'hdd', size_tb: 1.8, state: 'eligible' },
    { id: 'b3', host: E2, type: 'hdd', size_tb: 1.8, state: 'eligible' },
    { id: 'b4', host: E2, type: 'ssd', size_tb: 0.1, state: 'ineligible', reason: 'it holds the ESXi boot partitions' }],
  ...o,
})

describe('vSAN disk management', () => {
  it('creates a disk group from the chosen cache and capacity devices', () => {
    const onAction = vi.fn()
    render(<VmwareVsanDashboard vsan={VSAN()} onAction={onAction} acting={false} />)
    expect(screen.getByTestId('vsan-raw').textContent).toBe('3.6 TB')
    fireEvent.click(screen.getByLabelText('Cache b1'))
    fireEvent.click(screen.getByLabelText('Capacity b2'))
    fireEvent.click(screen.getByLabelText('Capacity b3'))
    fireEvent.click(screen.getByRole('button', { name: 'Create disk group' }))
    expect(onAction).toHaveBeenCalledWith('vsan_create_disk_group', { host_name: E2, cache_disk: 'b1', capacity_disks: ['b2', 'b3'] })
  })

  it('does not let the boot device be selected and explains why', () => {
    render(<VmwareVsanDashboard vsan={VSAN()} onAction={() => {}} acting={false} />)
    expect(screen.getByLabelText('Cache b4').disabled).toBe(true)
    expect(screen.getByLabelText('Capacity b4').disabled).toBe(true)
    expect(screen.getByText(/Ineligible — it holds the ESXi boot partitions/)).toBeTruthy()
  })

  it('a device chosen as cache cannot also be chosen as capacity', () => {
    render(<VmwareVsanDashboard vsan={VSAN()} onAction={() => {}} acting={false} />)
    fireEvent.click(screen.getByLabelText('Capacity b1'))
    fireEvent.click(screen.getByLabelText('Cache b1'))
    expect(screen.getByLabelText('Capacity b1').disabled).toBe(true)
    expect(screen.getByLabelText('Capacity b1').checked).toBe(false)
  })

  it('offers "Add to disk group" for a host that already has a group', () => {
    const onAction = vi.fn()
    const v = VSAN({ disk_groups: [{ host: E1, disks: [] }, { host: E2, disks: [{ id: 'b1', tier: 'cache', type: 'ssd', size_tb: 0.4 }] }],
      unclaimed_disks: [{ id: 'b3', host: E2, type: 'hdd', size_tb: 1.8, state: 'eligible' }] })
    render(<VmwareVsanDashboard vsan={v} onAction={onAction} acting={false} />)
    const host = within(screen.getByTestId(`vsan-host-${E2}`))
    expect(host.queryByRole('button', { name: 'Create disk group' })).toBeNull()
    fireEvent.click(host.getByRole('button', { name: 'Add to disk group' }))
    expect(onAction).toHaveBeenCalledWith('vsan_add_capacity_disk', { host_name: E2, disk_id: 'b3' })
  })

  it('keeps the original dashboard for sessions that do not use disk groups', () => {
    render(<VmwareVsanDashboard vsan={{ health: 'healthy', unclaimed_disks: [{ id: 'd1', host: 'h', size_tb: 1 }] }} onAction={() => {}} acting={false} />)
    expect(screen.getByRole('button', { name: 'Claim' })).toBeTruthy()
  })
})
