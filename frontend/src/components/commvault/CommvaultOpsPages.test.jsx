// @vitest-environment jsdom
/**
 * Every engine action a cv-* operations lab needs must have a caller in the console, and the pages must send what the
 * backend expects (the browser never decides an outcome).
 */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, fireEvent, act, screen } from '@testing-library/react'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { renderCommvaultOpsPage, ClientNetworkModal } from './CommvaultOpsPages'

vi.mock('../../api/commvault', () => ({ commvaultApi: { action: vi.fn(async () => ({ ok: true })) } }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() }, Toaster: () => null }))

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SRC = ['CommvaultOpsPages.jsx', 'CommvaultSimulator.jsx'].map((f) => fs.readFileSync(path.join(HERE, f), 'utf8')).join('\n')

const ACTIONS = [
  'set_activity', 'op_window_update', 'op_window_delete', 'op_window_create', 'advance_time', 'client_firewall',
  'client_firewall_power', 'client_route', 'client_services', 'ma_services', 'ddb_expand', 'ddb_recover', 'ddb_seal',
  'mount_path_write', 'library_share_path', 'library_failover', 'library_credentials', 'run_data_aging', 'sql_backup',
  'sql_recovery_model', 'plan_assign', 'plan_update', 'dr_configure', 'dr_run', 'assoc_add', 'assoc_remove', 'role_permission',
  'effective_access', 'smtp_configure', 'smtp_test', 'alert_update', 'throttle_set', 'copy_create', 'index_rebuild',
]

const ST = {
  clients: [{ name: 'db01' }, { name: 'web01' }],
  media_agents: [{ name: 'MA-01', status: 'online', os: 'Linux', streams: 10, free_space_gb: 5 }],
  jobs: [],
  libraries: [],
  cvx: {
    clock: { hour: 23 },
    op_windows: [{ id: 'ow2', name: 'Business-Hours-Blackout', scope: 'commcell', operations: ['backup'], start: 20, end: 6, enabled: true }],
    activity: { commcell: { backup: false, restore: true }, clients: {} },
    ma: { 'MA-01': { uptime_h: 4, boot_epoch: 2 } },
    ddbs: [{ name: 'DDB-01', ma: 'MA-01', volume: '/ddb', capacity_gb: 500, used_gb: 468, free_pct: 6.4, status: 'online', generation: 1, max_gb: 900 }],
    net: { fs01: { services: 'running', fw_enabled: true, route: 'direct', fw: [{ port: 8400, action: 'block' }] } },
    sql: [], plans: [], sla: [], throttle: [], dr: {}, aging: { log: [] }, required_copies: {},
    security: { users: [], roles: {}, associations: [], client_groups: {}, access_checks: [] },
    alerts: { smtp: {}, rules: [], log: [] },
  },
}

afterEach(cleanup)

describe('Commvault operations console', () => {
  it('has a caller for every action the operations labs use', () => {
    for (const a of ACTIONS) expect(SRC, a).toContain(`'${a}'`)
  })

  it('edits an operation window through the engine action with the typed hours', async () => {
    const { commvaultApi } = await import('../../api/commvault')
    const run = vi.fn(async (fn) => fn())
    render(renderCommvaultOpsPage({ nav: 'op-windows', st: ST, sessionId: 's1', busy: false, run }))
    fireEvent.change(screen.getByLabelText('Start hour of Business-Hours-Blackout'), { target: { value: '8' } })
    fireEvent.change(screen.getByLabelText('End hour of Business-Hours-Blackout'), { target: { value: '18' } })
    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: 'Save' })[0]) })
    expect(commvaultApi.action).toHaveBeenCalledWith('s1', 'op_window_update', { id: 'ow2', start: '8', end: '18' })
  })

  it('activity control toggles send the scope and operation', async () => {
    const { commvaultApi } = await import('../../api/commvault')
    const run = vi.fn(async (fn) => fn())
    render(renderCommvaultOpsPage({ nav: 'activity-control', st: ST, sessionId: 's1', busy: false, run }))
    await act(async () => { fireEvent.click(screen.getByLabelText('backup activity CommCell')) })
    expect(commvaultApi.action).toHaveBeenCalledWith('s1', 'set_activity', { scope: 'commcell', client: undefined, operation: 'backup', enabled: true })
  })

  it('the DDB page extends the volume and asks before sealing', async () => {
    const { commvaultApi } = await import('../../api/commvault')
    const run = vi.fn(async (fn) => fn())
    render(renderCommvaultOpsPage({ nav: 'ddb', st: ST, sessionId: 's1', busy: false, run }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Extend volume' })) })
    expect(commvaultApi.action).toHaveBeenCalledWith('s1', 'ddb_expand', { name: 'DDB-01', add_gb: 100 })
    commvaultApi.action.mockClear()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Seal store…' })) })
    expect(commvaultApi.action).not.toHaveBeenCalled()
  })

  it('the network dialog shows the host firewall rules and proxy choices', () => {
    const run = vi.fn()
    render(<ClientNetworkModal client="fs01" st={ST} sessionId="s1" busy={false} run={run} onClose={() => {}} />)
    expect(screen.getByText(/8400/)).toBeTruthy()
    expect(screen.getByLabelText('Network route')).toBeTruthy()
  })
})
