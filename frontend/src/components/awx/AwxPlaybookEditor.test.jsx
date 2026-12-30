// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import AwxPlaybookEditor from './AwxPlaybookEditor'

const action = vi.hoisted(() => vi.fn())
vi.mock('../../api/awx', () => ({ awxApi: { action } }))
vi.mock('../ide/CodeEditor', () => ({ default: ({ value, onChange }) => <textarea aria-label="playbook" value={value} onChange={(e) => onChange(e.target.value)} /> }))
afterEach(() => { cleanup(); action.mockReset() })

const project = { id: 1, playbooks: ['deploy.yml', 'gone.yml'], requirements: 'roles: []\n' }

describe('AWX playbook editor', () => {
  it('saves the edited playbook to the engine and says if it would still fail', async () => {
    action.mockResolvedValue({ ok: true, will_fail: true, failure_reason: 'unknown module' })
    render(<AwxPlaybookEditor project={project} playbooks={{ 'deploy.yml': '- hosts: all\n' }} run={(fn) => fn()} sessionId="s" />)
    expect(screen.queryByRole('button', { name: 'gone.yml' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'deploy.yml' }))
    fireEvent.change(screen.getByLabelText('playbook'), { target: { value: '- hosts: web\n' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save deploy.yml' }))
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('unknown module'))
    expect(action).toHaveBeenCalledWith('s', 'edit_playbook', { playbook: 'deploy.yml', content: '- hosts: web\n' })
  })

  it('keeps the draft when the save is refused, and saves requirements by project', async () => {
    action.mockResolvedValue({ ok: false, error: 'no' })
    render(<AwxPlaybookEditor project={project} playbooks={{}} run={(fn) => fn()} sessionId="s" />)
    fireEvent.click(screen.getByRole('button', { name: 'roles/requirements.yml' }))
    fireEvent.change(screen.getByLabelText('playbook'), { target: { value: 'roles:\n- name: a\n' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save roles/requirements.yml' }))
    await waitFor(() => expect(action).toHaveBeenCalledWith('s', 'edit_requirements', { project_id: 1, content: 'roles:\n- name: a\n' }))
    expect(screen.getByLabelText('playbook').value).toBe('roles:\n- name: a\n')
  })
})
