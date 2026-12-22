// @vitest-environment jsdom
/**
 * The graded AWX pages beyond projects/templates: every control calls the engine action its lab fix needs.
 */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'

const action = vi.fn(async (sid, name) => (name === 'cli' ? { ok: true, lines: ['hello'], prompt: 'runner@awx-control:~$' } : { ok: true }))
vi.mock('../../api/awx', () => ({ awxApi: { action: (...a) => action(...a) } }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() }, Toaster: () => null }))

import AwxGradedView from './AwxGradedView'

const inv = {
  graded: true, clock: '2026-10-26T09:00:00Z',
  projects: [{ id: 1, name: 'infra-playbooks', status: 'successful', scm_update_on_launch: false, playbooks: [], files: {}, roles_installed: ['fixitlab.chrony,1.2.0'], collections: [] }],
  credentials: [], hosts: [], jobs: [],
  inventories: [{ id: 1, name: 'Production', hosts: 0, variables: {}, groups: { webservers: { vars: {}, children: [] }, web_canary: { vars: {}, children: [] } },
    source_list: [{ id: 1, name: 'repo-inventory', project_id: 1, source_path: 'inventory/prod.ini', status: 'failed', last_error: 'not found' }] }],
  job_templates: [{ id: 1, name: 'Deploy', playbook: 'a.yml', inventory: 'Production', project_id: 1, status: 'never' }, { id: 2, name: 'Smoke', playbook: 'b.yml', inventory: 'Production', project_id: 1, status: 'never' }],
  schedules: [{ id: 1, graded: true, name: 'Nightly', template: 'Deploy', template_id: 1, rrule: 'DTSTART:20261026T020000Z RRULE:FREQ=WEEKLY', enabled: false, next_runs: ['2026-11-01T02:00:00Z'], rrule_ok: true }],
  notification_templates: [{ id: 1, name: 'Slack ops', type: 'slack', problem: 'invalid_auth: the Slack bot token is missing', config_public: { channels: ['ops'] } }],
  notifications_sent: [],
  workflows: [{ id: 501, name: 'Pipeline', nodes: [{ id: 'a', template_id: 1, success: ['b'], failure: [], always: [] }, { id: 'b', template_id: 2, success: [], failure: [], always: [] }] }],
  workflow_jobs: [],
  rbac: { users: [{ username: 'bob', name: 'Bob', is_superuser: false }], teams: [{ name: 'Ops', organization: 'Default', members: ['bob'] }], assignments: [{ id: 3, principal: { type: 'user', name: 'bob' }, resource: { type: 'job_template', id: 1 }, role: 'admin' }] },
  access_report: [{ user: 'bob', template: 'Deploy', role: 'admin', launch: true, edit: true }],
}
const mount = (nav) => render(<AwxGradedView nav={nav} inv={inv} run={(fn) => fn()} refresh={vi.fn()} busy={false} sessionId="s1" setNav={vi.fn()} />)
afterEach(() => { cleanup(); action.mockClear() })

describe('graded AWX extras', () => {
  it('schedules: saves the rule, toggles, and advances the lab clock', () => {
    mount('schedules')
    fireEvent.click(screen.getByTestId('awx-clock-3d'))
    expect(action).toHaveBeenCalledWith('s1', 'clock_advance', { days: 3 })
    fireEvent.click(screen.getByTestId('awx-sched-1-toggle'))
    expect(action).toHaveBeenCalledWith('s1', 'schedule_toggle', { schedule_id: 1 })
    fireEvent.click(screen.getByTestId('awx-sched-1-edit'))
    fireEvent.change(screen.getByTestId('awx-sched-rrule'), { target: { value: 'DTSTART:20261026T020000Z RRULE:FREQ=DAILY;INTERVAL=1' } })
    fireEvent.click(screen.getByTestId('awx-sched-save'))
    expect(action).toHaveBeenCalledWith('s1', 'schedule_save', expect.objectContaining({ schedule_id: 1, rrule: expect.stringContaining('FREQ=DAILY') }))
  })

  it('notifications: shows why delivery fails and saves a template', () => {
    mount('notifications')
    expect(screen.getByTestId('awx-notif-1-problem').textContent).toContain('token is missing')
    fireEvent.click(screen.getByTestId('awx-notif-1-test'))
    expect(action).toHaveBeenCalledWith('s1', 'notification_test', { notification_id: 1 })
    fireEvent.click(screen.getByTestId('awx-notif-1-edit'))
    fireEvent.change(screen.getByTestId('awx-notif-token'), { target: { value: 'tok' } })
    fireEvent.change(screen.getByTestId('awx-notif-channels'), { target: { value: '#ops-alerts' } })
    fireEvent.click(screen.getByTestId('awx-notif-save'))
    expect(action).toHaveBeenCalledWith('s1', 'notification_save', expect.objectContaining({ notification_id: 1, config: expect.objectContaining({ channels: '#ops-alerts', token: 'tok' }) }))
  })

  it('workflows: links a new node on failure and saves', () => {
    mount('workflow-templates')
    fireEvent.click(screen.getByTestId('awx-wf-501-edit'))
    fireEvent.click(screen.getByTestId('awx-wf-add-node'))
    fireEvent.click(screen.getByTestId('awx-wf-node-1-failure-n3'))
    fireEvent.click(screen.getByTestId('awx-wf-save'))
    const call = action.mock.calls.find((c) => c[1] === 'workflow_save')
    expect(call[2].nodes.find((n) => n.id === 'b').failure).toEqual(['n3'])
    fireEvent.click(screen.getByTestId('awx-wf-501-launch'))
    expect(action).toHaveBeenCalledWith('s1', 'workflow_launch', { workflow_id: 501 })
  })

  it('access: revokes a role, grants one and launches as a user', () => {
    mount('access')
    fireEvent.click(screen.getByTestId('awx-role-3-revoke'))
    expect(action).toHaveBeenCalledWith('s1', 'role_revoke', { assignment_id: 3 })
    fireEvent.change(screen.getByTestId('awx-grant-principal'), { target: { value: 'Ops' } })
    fireEvent.change(screen.getByTestId('awx-grant-resource'), { target: { value: '1' } })
    fireEvent.click(screen.getByTestId('awx-grant-save'))
    expect(action).toHaveBeenCalledWith('s1', 'role_grant', expect.objectContaining({ principal: 'Ops', resource_id: 1, principal_type: 'team' }))
    fireEvent.click(screen.getByTestId('awx-launchas-bob-Deploy'))
    expect(action).toHaveBeenCalledWith('s1', 'launch_as', { as_user: 'bob', template_id: 1 })
  })

  it('inventory: edits group children and the inventory source', () => {
    mount('inventories')
    fireEvent.click(screen.getByTestId('awx-group-webservers-children'))
    fireEvent.click(screen.getByTestId('awx-child-web_canary'))
    fireEvent.click(screen.getByTestId('awx-children-save'))
    expect(action).toHaveBeenCalledWith('s1', 'group_save', { inventory_id: 1, name: 'webservers', children: ['web_canary'] })
    fireEvent.click(screen.getByTestId('awx-source-1-edit'))
    fireEvent.change(screen.getByTestId('awx-source-path'), { target: { value: 'inventory/production.ini' } })
    fireEvent.click(screen.getByTestId('awx-source-overwrite'))
    fireEvent.click(screen.getByTestId('awx-source-save'))
    expect(action).toHaveBeenCalledWith('s1', 'source_save', expect.objectContaining({ source_id: 1, source_path: 'inventory/production.ini', overwrite: true }))
    fireEvent.click(screen.getByTestId('awx-source-1-sync'))
    expect(action).toHaveBeenCalledWith('s1', 'source_sync', { inventory_id: 1, source_id: 1 })
  })

  it('terminal: sends the command through the cli action and prints the output', async () => {
    mount('terminal')
    const input = screen.getByTestId('awx-term-input')
    fireEvent.change(input, { target: { value: 'ansible all -m ping' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'cli', { command: 'ansible all -m ping' }))
    await waitFor(() => expect(screen.getByTestId('awx-term-output').textContent).toContain('hello'))
  })

  it('project editor offers update-on-launch', () => {
    mount('projects')
    fireEvent.click(screen.getByTestId('awx-project-1-edit'))
    fireEvent.click(screen.getByTestId('awx-project-update-on-launch'))
    fireEvent.click(screen.getByTestId('awx-project-save'))
    expect(action).toHaveBeenCalledWith('s1', 'project_update', expect.objectContaining({ scm_update_on_launch: true }))
  })
})
