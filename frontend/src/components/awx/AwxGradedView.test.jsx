// @vitest-environment jsdom
/**
 * The graded AWX pages: each control calls the engine action its lab fix needs, and the launch dialog offers only the prompts the
 * job template allows (AWX ignores everything else, so offering more would be a lie).
 */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'

const action = vi.fn(async () => ({ ok: true, job_id: 7 }))
vi.mock('../../api/awx', () => ({
  awxApi: {
    action: (...a) => action(...a),
    syncProject: (...a) => action('sync_project', ...a),
    launchTemplate: (sid, id, extra) => action('launch_template', sid, { ...extra, template_id: id }),
    relaunchJob: (...a) => action('relaunch_job', ...a),
    toggleHost: (...a) => action('toggle_host', ...a),
  },
}))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() }, Toaster: () => null }))
// CodeMirror does not take fireEvent.change, so a textarea stands in for it.
vi.mock('../ide/CodeEditor', () => ({ default: ({ value, onChange }) => <textarea data-testid="awx-file-editor" value={value} onChange={(e) => onChange(e.target.value)} /> }))

import AwxGradedView from './AwxGradedView'

const inv = {
  graded: true,
  projects: [{ id: 1, name: 'webapp-playbooks', status: 'failed', scm_url: 'https://git.fixitlab.local/x.git', scm_branch: 'master', scm_credential_id: null,
    revision: null, remote_rev: null, playbooks: [], files: {}, last_error: "fatal: repository 'x' not found" }],
  credentials: [{ id: 2, name: 'gitlab-deploy-token', kind: 'Source Control', username: 'bot', secrets_set: [] },
    { id: 3, name: 'svc-deploy', kind: 'Machine', username: 'deploy', secrets_set: ['become_password'] }],
  inventories: [{ id: 1, name: 'Production', hosts: 1, variables: {}, groups: { webservers: { vars: {}, children: [] } } }],
  hosts: [{ id: 'h1', name: 'web01', inventory: 'Production', enabled: true, groups: [], vars: { ansible_host: '10.0.0.1' } }],
  job_templates: [
    { id: 1, name: 'Plain', playbook: 'a.yml', inventory: 'Production', inventory_id: 1, project_id: 1, status: 'never' },
    { id: 2, name: 'Asks', playbook: 'a.yml', inventory: 'Production', inventory_id: 1, project_id: 1, status: 'never', ask_limit_on_launch: true,
      survey_enabled: true, survey_spec: { spec: [{ question_name: 'Version', variable: 'app_version', type: 'text', required: true }] } },
  ],
  jobs: [{ id: 5, name: 'Plain', status: 'successful', recap: {}, stdout: ['ok'], check_mode: false, started: 'now', playbook: 'a.yml', inventory: 'Production' }],
}

const mount = (nav) => render(<AwxGradedView nav={nav} inv={inv} run={(fn) => fn()} refresh={vi.fn()} busy={false} sessionId="s1" setNav={vi.fn()} />)

afterEach(() => { cleanup(); action.mockClear() })

describe('AwxGradedView', () => {
  it('shows the failed sync error and saves SCM settings through project_update', () => {
    mount('projects')
    expect(screen.getByTestId('awx-project-1-error').textContent).toContain('not found')
    fireEvent.click(screen.getByTestId('awx-project-1-edit'))
    fireEvent.change(screen.getByTestId('awx-project-branch'), { target: { value: 'main' } })
    fireEvent.change(screen.getByTestId('awx-project-cred'), { target: { value: '2' } })
    fireEvent.click(screen.getByTestId('awx-project-save'))
    expect(action).toHaveBeenCalledWith(expect.anything(), 'project_update', expect.objectContaining({ project_id: 1, scm_branch: 'main', scm_credential_id: 2 }))
  })

  it('syncs a project', () => {
    mount('projects')
    fireEvent.click(screen.getByTestId('awx-project-1-sync'))
    expect(action).toHaveBeenCalledWith('sync_project', 's1', 1)
  })

  it('edits project files in the same working copy as the terminal, then commits them', async () => {
    const project = { ...inv.projects[0], id: 1, files: { 'site.yml': '- hosts: all\n' }, working: { 'site.yml': '- hosts: web\n' }, pushed: {} }
    render(<AwxGradedView nav="projects" inv={{ ...inv, projects: [project] }} run={(fn) => fn()} refresh={vi.fn()} busy={false} sessionId="s1" setNav={vi.fn()} />)
    fireEvent.click(screen.getByTestId('awx-project-1-files'))
    expect(screen.getByTestId('awx-file-editor').value).toBe('- hosts: web\n')
    fireEvent.change(screen.getByTestId('awx-file-editor'), { target: { value: '- hosts: db\n' } })
    fireEvent.click(screen.getByTestId('awx-file-save'))
    expect(action).toHaveBeenCalledWith('s1', 'cli_write_file', { project_id: 1, path: 'site.yml', content: '- hosts: db\n' })
    await waitFor(() => expect(screen.getByTestId('awx-file-editor').value).toBe('- hosts: web\n'))
    fireEvent.click(screen.getByTestId('awx-file-commit'))
    expect(action).toHaveBeenCalledWith('s1', 'project_commit_file', { project_id: 1, path: 'site.yml', content: '- hosts: web\n' })
  })

  it('offers no prompts for a template that does not allow them', () => {
    mount('job-templates')
    fireEvent.click(screen.getByTestId('awx-jt-1-launch'))
    expect(screen.getByTestId('awx-launch-noprompts')).toBeTruthy()
    expect(screen.queryByTestId('awx-launch-limit')).toBeNull()
  })

  it('offers the limit prompt and the survey questions when the template allows them and sends the answers', () => {
    mount('job-templates')
    fireEvent.click(screen.getByTestId('awx-jt-2-launch'))
    fireEvent.change(screen.getByTestId('awx-launch-limit'), { target: { value: 'canary' } })
    fireEvent.change(screen.getByTestId('awx-survey-answer-app_version'), { target: { value: '2.4.1' } })
    fireEvent.click(screen.getByTestId('awx-launch-confirm'))
    expect(action).toHaveBeenCalledWith('launch_template', 's1', expect.objectContaining({ template_id: 2, limit: 'canary', survey: { app_version: '2.4.1' } }))
  })

  it('edits a host through host_save and an inventory group through group_save', () => {
    mount('inventories')
    fireEvent.click(screen.getByTestId('awx-host-web01-edit'))
    fireEvent.click(screen.getByTestId('awx-host-group-webservers'))
    fireEvent.click(screen.getByTestId('awx-host-save'))
    expect(action).toHaveBeenCalledWith(expect.anything(), 'host_save', expect.objectContaining({ host_id: 'h1', groups: ['webservers'] }))
    fireEvent.change(screen.getByTestId('awx-group-name'), { target: { value: 'canary' } })
    fireEvent.click(screen.getByTestId('awx-group-create'))
    expect(action).toHaveBeenCalledWith(expect.anything(), 'group_save', expect.objectContaining({ inventory_id: 1, name: 'canary' }))
  })

  it('says so when a finished job ran on no hosts', () => {
    const { container } = mount('jobs')
    fireEvent.click(screen.getByText('Plain'))
    expect(container.querySelector('[data-testid="awx-recap-empty"]')).toBeTruthy()
  })

  it('never renders stored secrets in the credential form', () => {
    mount('credentials')
    fireEvent.click(screen.getByTestId('awx-cred-3-edit'))
    expect(screen.getByTestId('awx-cred-name').value).toBe('svc-deploy')
    expect(screen.getByTestId('awx-cred-become').value).toBe('')
    expect(screen.getByText(/privilege escalation password is set/i)).toBeTruthy()
  })
})
