// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, within } from '@testing-library/react'
import NsxMicroSegmentationPanel from './NsxMicroSegmentationPanel'

const NSX = {
  enabled: true, dfw_enabled: true, manager: 'nsx-mgr', version: '4.1.0', services: ['ANY', 'SSH', 'HTTPS', 'MySQL'],
  groups: [{ id: 'g1', name: 'Web-Tier', members: ['web-prod-01'] }, { id: 'g2', name: 'App-Tier', members: ['api-prod-01'] }, { id: 'g3', name: 'DB-Tier', members: ['db-prod-01'] }],
  firewall_rules: [
    { id: 'rule-1', name: 'Web-to-App', sources: ['Web-Tier'], destinations: ['App-Tier'], services: ['HTTPS'], action: 'ALLOW', applied_to: 'DFW', enabled: true },
    { id: 'rule-3', name: 'TEMP-migration', sources: ['Web-Tier'], destinations: ['DB-Tier'], services: ['ANY'], action: 'ALLOW', applied_to: 'DFW', enabled: true },
    { id: 'rule-default', name: 'Default Layer3 Rule', sources: ['any'], destinations: ['any'], services: ['ANY'], action: 'DROP', applied_to: 'DFW', enabled: true, default: true },
  ],
  last_trace: { source: 'web-prod-01', destination: 'db-prod-01', service: 'SSH', verdict: 'ALLOW', rule: 'TEMP-migration' },
}
const VMS = [{ name: 'web-prod-01' }, { name: 'api-prod-01' }, { name: 'db-prod-01' }, { name: 'laptop' }]

afterEach(() => cleanup())

const setup = (props = {}) => {
  const onAction = vi.fn(async () => ({ ok: true }))
  render(<NsxMicroSegmentationPanel nsx={NSX} vms={VMS} onAction={onAction} acting={false} {...props} />)
  return onAction
}

describe('NSX distributed firewall panel', () => {
  it('shows the rules in order with the default rule last and the last trace', () => {
    setup()
    const rows = screen.getAllByTestId(/^nsx-rule-/)
    expect(rows.map((r) => r.getAttribute('data-testid'))).toEqual(['nsx-rule-rule-1', 'nsx-rule-rule-3', 'nsx-rule-rule-default'])
    expect(screen.getByTestId('nsx-trace').textContent).toMatch(/web-prod-01 → db-prod-01 SSH: ALLOW by “TEMP-migration”/)
  })

  it('sends the chosen groups, services, action and position when publishing a rule', () => {
    const onAction = setup()
    const publish = screen.getByRole('button', { name: 'Publish rule' })
    expect(publish.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Rule name'), { target: { value: 'App-to-DB' } })
    fireEvent.click(screen.getByLabelText('Sources: App-Tier'))
    fireEvent.click(screen.getByLabelText('Destinations: DB-Tier'))
    fireEvent.click(screen.getByLabelText('Services: MySQL'))
    fireEvent.change(screen.getByLabelText('Insert before rule'), { target: { value: '0' } })
    fireEvent.click(publish)
    expect(onAction).toHaveBeenCalledWith('nsx_rule_add', {
      name: 'App-to-DB', sources: ['App-Tier'], destinations: ['DB-Tier'], services: ['MySQL'], action: 'ALLOW', applied_to: 'DFW', position: 0,
    })
  })

  it('moves, toggles and deletes rules, and never offers that for the default rule', () => {
    const onAction = setup()
    fireEvent.click(screen.getByRole('button', { name: 'Move TEMP-migration up' }))
    expect(onAction).toHaveBeenCalledWith('nsx_rule_move', { rule_id: 'rule-3', position: 0 })
    fireEvent.click(screen.getByLabelText('Enable TEMP-migration'))
    expect(onAction).toHaveBeenCalledWith('nsx_rule_edit', { rule_id: 'rule-3', enabled: false })
    fireEvent.click(screen.getByRole('button', { name: 'Delete TEMP-migration' }))
    expect(onAction).toHaveBeenCalledWith('nsx_rule_delete', { rule_id: 'rule-3' })
    const def = screen.getByTestId('nsx-rule-rule-default')
    expect(within(def).queryByRole('button')).toBeNull()
    expect(screen.getByRole('button', { name: 'Move Web-to-App up' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Move TEMP-migration down' }).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Default rule action'), { target: { value: 'ALLOW' } })
    expect(onAction).toHaveBeenCalledWith('nsx_rule_edit', { rule_id: 'rule-default', action: 'ALLOW' })
  })

  it('switches the firewall off only through an explicit checkbox and traces a flow', () => {
    const onAction = setup()
    fireEvent.click(screen.getByLabelText('Distributed firewall enabled'))
    expect(onAction).toHaveBeenCalledWith('nsx_dfw_toggle', { enabled: false })
    const trace = screen.getByRole('button', { name: 'Trace' })
    expect(trace.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Traceflow source'), { target: { value: 'api-prod-01' } })
    fireEvent.change(screen.getByLabelText('Traceflow destination'), { target: { value: 'db-prod-01' } })
    fireEvent.change(screen.getByLabelText('Traceflow service'), { target: { value: 'MySQL' } })
    fireEvent.click(trace)
    expect(onAction).toHaveBeenCalledWith('nsx_traceflow', { source: 'api-prod-01', destination: 'db-prod-01', service: 'MySQL' })
    expect(screen.queryByRole('option', { name: 'laptop' })).toBeNull() // only the production VMs can be traced
  })

  it('says so when the firewall is off', () => {
    setup({ nsx: { ...NSX, dfw_enabled: false } })
    expect(screen.getByText(/DISABLED — every flow is allowed/)).toBeTruthy()
  })

  it('keeps the original panel for a session that has no security groups', () => {
    const onAction = setup({ nsx: { enabled: true, firewall_rules: [], segments: [{ id: 's', name: 'Prod-Segment', vlan: 120, subnets: ['10.20.30.0/24'] }] } })
    expect(screen.getByTestId('nsx-panel-legacy')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Add DFW Rule' }))
    expect(onAction).toHaveBeenCalledWith('create_nsx_firewall_rule', expect.objectContaining({ name: 'Allow-App-Tier', action: 'ALLOW' }))
  })

  it('offers Connect NSX when it is not connected', () => {
    const onAction = setup({ nsx: { enabled: false } })
    fireEvent.click(screen.getByRole('button', { name: 'Connect NSX' }))
    expect(onAction).toHaveBeenCalledWith('enable_nsx')
  })
})
