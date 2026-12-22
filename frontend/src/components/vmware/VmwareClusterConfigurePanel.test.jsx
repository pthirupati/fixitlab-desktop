// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, within } from '@testing-library/react'
import VmwareClusterConfigurePanel from './VmwareClusterConfigurePanel'

const hosts = [
  { id: 'host-01', name: 'esxi-01', cpu_pct: 66 },
  { id: 'host-02', name: 'esxi-02', cpu_pct: 0 },
]
const vms = [
  { id: 'vm-web', name: 'web-prod-01', host_id: 'host-01', power: 'poweredOn' },
  { id: 'vm-db', name: 'db-prod-01', host_id: 'host-02', power: 'poweredOff', ha_restart_priority: 'disabled' },
]
const datastores = [
  { id: 'ds-01', name: 'datastore-ssd-01', hosts: ['host-01', 'host-02'] },
  { id: 'ds-03', name: 'datastore-local-esxi01', hosts: ['host-01'] },
]
const inv = {
  ha: { enabled: false, host_monitoring: false, policy: 'disabled', host_failures: 1, percent: 25, hb_datastores: [] },
  drs: { enabled: false, automation: 'manual', threshold: 3 },
  ha_capacity: { used_mb: 90112, allowable_mb: 65536, reserve_mb: 131072, total_mb: 196608, ok: false },
  drs_recommendations: [{ vm_id: 'vm-db', vm_name: 'db-prod-01', from_name: 'esxi-01', to_name: 'esxi-02', to_id: 'host-02', reason: 'balance CPU' }],
  drs_imbalance: 66,
}
const setup = (over = {}) => {
  const onAction = vi.fn(async () => ({ ok: true }))
  render(<VmwareClusterConfigurePanel inv={{ ...inv, ...over }} hosts={hosts} vms={vms} datastores={datastores} onAction={onAction} acting={false} />)
  return onAction
}
afterEach(() => cleanup())

describe('VmwareClusterConfigurePanel', () => {
  it('sends the HA form to the engine exactly as filled in', () => {
    const onAction = setup()
    fireEvent.click(screen.getByLabelText('Turn ON vSphere HA'))
    fireEvent.click(screen.getByLabelText('Enable host monitoring'))
    fireEvent.change(screen.getByLabelText('Admission control policy'), { target: { value: 'host_failures' } })
    fireEvent.change(screen.getByLabelText('Host failures to tolerate'), { target: { value: '1' } })
    fireEvent.click(screen.getByLabelText('Heartbeat datastore-ssd-01'))
    fireEvent.click(screen.getByRole('button', { name: 'Apply vSphere HA settings' }))
    expect(onAction).toHaveBeenCalledWith('set_ha_config', {
      enabled: true, host_monitoring: true, policy: 'host_failures', host_failures: 1, hb_datastores: ['ds-01'],
    })
  })

  it('offers only datastores that more than one host can see as heartbeat datastores', () => {
    setup()
    expect(screen.getByLabelText('Heartbeat datastore-ssd-01')).toBeTruthy()
    expect(screen.queryByLabelText('Heartbeat datastore-local-esxi01')).toBeNull()
  })

  it('shows the failover arithmetic and flags an unsatisfied level', () => {
    setup()
    const cap = screen.getByTestId('ha-capacity')
    expect(cap.textContent).toMatch(/88 GB of 64 GB allowed/)
    expect(cap.textContent).toMatch(/not satisfied/)
  })

  it('changes a VM restart priority through the override table', () => {
    const onAction = setup()
    fireEvent.change(screen.getByLabelText('Restart priority for db-prod-01'), { target: { value: 'high' } })
    expect(onAction).toHaveBeenCalledWith('set_vm_ha_override', { vm_id: 'vm-db', restart_priority: 'high' })
  })

  it('sends the DRS form and applies a single recommendation', () => {
    const onAction = setup()
    fireEvent.click(screen.getByLabelText('Turn ON vSphere DRS'))
    fireEvent.change(screen.getByLabelText('DRS automation level'), { target: { value: 'fullyAutomated' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply vSphere DRS settings' }))
    expect(onAction).toHaveBeenCalledWith('set_drs_config', { enabled: true, automation: 'fullyAutomated', threshold: 3 })
    const recs = screen.getByTestId('drs-recommendations')
    fireEvent.click(within(recs).getByRole('button', { name: 'Apply' }))
    expect(onAction).toHaveBeenCalledWith('apply_drs_recommendation', { vm_id: 'vm-db' })
    expect(screen.getByTestId('drs-imbalance').textContent).toMatch(/66 points/)
  })

  it('disables Run DRS while DRS is off and falls back to a summary for a legacy inventory', () => {
    setup()
    expect(screen.getByRole('button', { name: 'Run DRS now' }).disabled).toBe(true)
    cleanup()
    render(<VmwareClusterConfigurePanel inv={{ cluster_ha: true, cluster_drs: false }} onAction={vi.fn()} acting={false} />)
    expect(screen.getByText(/vSphere HA enabled, DRS disabled/)).toBeTruthy()
  })

  it('swallows a refused operation instead of leaving a rejection unhandled', async () => {
    const onAction = vi.fn(() => Promise.reject(new Error('refused')))
    render(<VmwareClusterConfigurePanel inv={inv} hosts={hosts} vms={vms} datastores={datastores} onAction={onAction} acting={false} />)
    fireEvent.click(screen.getByRole('button', { name: 'Apply vSphere HA settings' }))
    await Promise.resolve()
    expect(onAction).toHaveBeenCalled()
  })
})
