// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import SrmDisasterRecoveryPanel from './SrmDisasterRecoveryPanel'

const VMS = [{ id: 'v1', name: 'web-prod-01', disk_gb: 80 }, { id: 'v2', name: 'api-prod-01', disk_gb: 40 }, { id: 'v3', name: 'db-prod-01', disk_gb: 500 }, { id: 'v4', name: 'monitor-prod-01', disk_gb: 20 }]
const BASE = {
  enabled: false, site_a: 'DC-Prod', site_b: 'DC-DR', pairing: { connected: false, remote: null }, replications: {}, protection_groups: [],
  recovery_plans: [], tests: [], test_env: null, dr_datastore: { name: 'datastore-dr-01', free_gb: 1500 },
  rpo_targets: { 'db-prod-01': 15, 'api-prod-01': 60, 'web-prod-01': 60 }, rpo_choices: [5, 15, 60, 240],
}
const PAIRED = {
  ...BASE, enabled: true, pairing: { connected: true, remote: 'vcenter-dr.fixitlab.local' },
  replications: { 'db-prod-01': { rpo_min: 15, state: 'ok' }, 'api-prod-01': { rpo_min: 240, state: 'ok' } },
  protection_groups: [{ name: 'PG-1', vms: ['db-prod-01'] }],
  recovery_plans: [{ name: 'RP-1', groups: ['PG-1'], priority: ['web-prod-01', 'db-prod-01'] }],
  tests: [{ seq: 1, plan: 'RP-1', result: 'failed', problems: ['web-prod-01 starts before db-prod-01, which it depends on'] }],
}

afterEach(() => cleanup())

const setup = (srm, props = {}) => {
  const onAction = vi.fn(async () => ({ ok: true }))
  render(<SrmDisasterRecoveryPanel srm={srm} vms={VMS} linkedMode={false} onAction={onAction} acting={false} {...props} />)
  return onAction
}

describe('SRM panel', () => {
  it('pairs sites with the exact address and credentials typed and nothing else is offered before pairing', () => {
    const onAction = setup(BASE)
    expect(screen.queryByTestId('srm-replication')).toBeNull()
    const pair = screen.getByRole('button', { name: 'Pair sites' })
    expect(pair.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Remote vCenter address'), { target: { value: 'vcenter-dr.fixitlab.local' } })
    fireEvent.change(screen.getByLabelText('SSO user name'), { target: { value: 'administrator@vsphere.local' } })
    fireEvent.change(screen.getByLabelText('SSO password'), { target: { value: 'pw' } })
    fireEvent.click(pair)
    expect(onAction).toHaveBeenCalledWith('srm_pair_sites', { address: 'vcenter-dr.fixitlab.local', username: 'administrator@vsphere.local', password: 'pw' })
  })

  it('configures replication per VM with the chosen RPO, only for production tiers', () => {
    const onAction = setup(PAIRED)
    expect(screen.queryByTestId('srm-vm-monitor-prod-01')).toBeNull()
    expect(screen.getByTestId('srm-vm-web-prod-01').textContent).toMatch(/not replicated/)
    expect(screen.getByTestId('srm-vm-api-prod-01').textContent).toMatch(/every 240 min/)
    const btn = screen.getByRole('button', { name: 'Configure replication for web-prod-01' })
    expect(btn.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('RPO for web-prod-01'), { target: { value: '60' } })
    fireEvent.click(btn)
    expect(onAction).toHaveBeenCalledWith('srm_set_replication', { vm_name: 'web-prod-01', rpo_minutes: 60 })
    expect(screen.getByRole('button', { name: 'Configure replication for api-prod-01' }).textContent).toBe('Reconfigure')
  })

  it('creates a protection group only from replicated, unprotected VMs', async () => {
    const onAction = setup(PAIRED)
    expect(screen.queryByLabelText('Protect db-prod-01')).toBeNull()
    expect(screen.queryByLabelText('Protect web-prod-01')).toBeNull()
    fireEvent.change(screen.getByLabelText('Protection group name'), { target: { value: 'PG-2' } })
    fireEvent.click(screen.getByLabelText('Protect api-prod-01'))
    fireEvent.click(screen.getByRole('button', { name: 'Create protection group' }))
    expect(onAction).toHaveBeenCalledWith('srm_create_protection_group', { name: 'PG-2', vms: ['api-prod-01'] })
  })

  it('orders the plan and tests it; the failure reason is shown', () => {
    const onAction = setup(PAIRED)
    fireEvent.click(screen.getByRole('button', { name: 'Move db-prod-01 up' }))
    expect(onAction).toHaveBeenCalledWith('srm_move_recovery_vm', { plan: 'RP-1', vm_name: 'db-prod-01', direction: 'up' })
    expect(screen.getByRole('button', { name: 'Move web-prod-01 up' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Move db-prod-01 down' }).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Test' }))
    expect(onAction).toHaveBeenCalledWith('srm_test_recovery_plan', { plan: 'RP-1' })
    expect(screen.getByTestId('srm-test-1').textContent).toMatch(/failed.*starts before db-prod-01/)
  })

  it('creates a plan from protection groups', () => {
    const onAction = setup(PAIRED)
    fireEvent.change(screen.getByLabelText('Recovery plan name'), { target: { value: 'RP-2' } })
    fireEvent.click(screen.getByLabelText('Include PG-1'))
    fireEvent.click(screen.getByRole('button', { name: 'Create recovery plan' }))
    expect(onAction).toHaveBeenCalledWith('srm_create_recovery_plan', { name: 'RP-2', groups: ['PG-1'] })
  })

  it('shows a running test, blocks a second one and cleans up', () => {
    const onAction = setup({ ...PAIRED, test_env: { plan: 'RP-1', vms: [] } })
    expect(screen.getByTestId('srm-test-env').textContent).toMatch(/Production is not affected/)
    expect(screen.getByRole('button', { name: 'Test' }).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Clean up' }))
    expect(onAction).toHaveBeenCalledWith('srm_cleanup_test')
  })

  it('keeps the original panel, including planned migration, for a session without pairing', () => {
    const onAction = setup({ enabled: true, replication_ok: true, protection_groups: [], recovery_plans: [] }, { linkedMode: true })
    expect(screen.getByTestId('srm-panel-legacy')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Test Recovery Plan' }))
    expect(onAction).toHaveBeenCalledWith('srm_test_recovery')
    fireEvent.click(screen.getByRole('button', { name: 'Planned Migration' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Failover' }))
    expect(onAction).toHaveBeenCalledWith('srm_failover')
  })
})
