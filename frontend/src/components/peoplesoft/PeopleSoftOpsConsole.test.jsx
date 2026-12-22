// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import PeopleSoftOpsConsole from './PeopleSoftOpsConsole'

afterEach(cleanup)

const ops = (over = {}) => ({
  pia_available: true, pia_error: '',
  domains: [{ id: 'PRCS_PSNT', label: 'Process Scheduler domain', status: 'down', cfg: {}, running_cfg: {}, pending_restart: false }],
  servers: [{ name: 'PSNT', os: 'Windows', domain: 'PRCS_PSNT', status: 'Down', last_update: '', distribution_node: 'PSFT_RPT' }],
  definitions: { XRFWIN: {} }, run_controls: [], recurrences: [], report_nodes: {}, business_units: {}, setids: [], set_control: [],
  ib: { gateways: [], queues: [], routings: [], messages: [], nodes: [], domain_active: true },
  rowsec_classes: {}, users: [], permission_lists: [], ...over,
})
const state = (o) => ({
  ops: o, summary: { current_oprid: 'PS' },
  inventory: { process: { runs: [{ instance: 1011, ops: true, name: 'XRFWIN', status: 'no_success', server: 'PSNT', run_control: 'xref', distribution: 'N/A', oprid: 'PS' }] } },
})

describe('PeopleSoftOpsConsole', () => {
  it('shows the Server List and sends the Restart Request action for a No Success request', () => {
    const act = vi.fn(async () => ({ ok: true }))
    render(<PeopleSoftOpsConsole section="ops_prcs" state={state(ops())} act={act} busy={false} oprids={['PS', 'FINUSER']} />)
    expect(screen.getByTestId('ps-server-PSNT').textContent).toContain('Down')
    fireEvent.click(screen.getByTestId('ps-restart-1011'))
    expect(act).toHaveBeenCalledWith('restart_request', { instance: 1011 })
    fireEvent.click(screen.getByTestId('ops-signin-FINUSER'))
    expect(act).toHaveBeenCalledWith('login', { oprid: 'FINUSER' })
  })

  it('boots a domain from PSADMIN and warns when PIA is unreachable', () => {
    const act = vi.fn(async () => ({ ok: true }))
    render(<PeopleSoftOpsConsole section="ops_dom" state={state(ops({ pia_available: false, pia_error: 'Unable to connect to the application server.' }))} act={act} busy={false} />)
    expect(screen.getByTestId('pia-down').textContent).toContain('Unable to connect')
    fireEvent.click(screen.getByTestId('dom-start-PRCS_PSNT'))
    expect(act).toHaveBeenCalledWith('domain_admin', { domain: 'PRCS_PSNT', op: 'start' })
  })
})
