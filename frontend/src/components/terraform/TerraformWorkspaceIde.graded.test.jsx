import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const action = vi.fn()
vi.mock('../../api/terraform', () => ({ terraformApi: { action: (...a) => action(...a) } }))
vi.mock('../ide/CodeEditor', () => ({ default: ({ value }) => <pre data-testid="editor">{value}</pre> }))
vi.mock('../LabTerminal', () => ({ default: () => null, scheduleReadySend: () => () => {} }))
vi.mock('../aws/store/awsStore', () => ({ useAwsStore: { getState: () => ({ resetSimulation() {}, armLabSync() {}, setLabSessionId() {}, disarmLabSync() {}, hydrateVpcRoutingBroken() {} }) } }))
vi.mock('../../hooks/useConfirm', () => ({ useConfirm: () => ({ confirm: async () => true, ConfirmPortal: () => null }) }))

import TerraformWorkspaceIde from './TerraformWorkspaceIde'
import { takeAwsDeepLink } from '../../utils/awsDeepLink'

const graded = {
  state: {
    graded: true, files: { 'main.tf': 'resource "aws_instance" "app" {}\n', 'terraform.tfvars': 'a = 1\n' }, active_file: 'main.tf',
    goal: { title: 'Plan wants to replace the production app server', objective: 'Keep the server.' },
    lab: { done: 1, total: 2, tasks: [{ id: 'a', text: 'No replace', done: true }, { id: 'b', text: 'Tag applied', done: false, detail: 'apply it' }] },
    view: { workspace: 'prod', backend: { type: 's3' }, serial: 3, initialized: true, runbook: 'Ticket TF-1', locks: [] },
  },
}

describe('TerraformWorkspaceIde in a graded lab', () => {
  beforeEach(() => { action.mockReset(); action.mockResolvedValue({ ok: true, rc: 0, output: 'No changes.', state: graded.state }) })

  it('shows the task checklist, the real files and a CLI line, and sends terraform_cli (never a one-click fix)', async () => {
    render(<TerraformWorkspaceIde sessionId="s1" scenario={{ slug: 'x' }} state={graded} setState={() => {}} onRefresh={() => {}} standalone />)
    expect(screen.getByTestId('tf-lab-tasks')).toBeTruthy()
    expect(screen.getByTestId('tf-task-b').getAttribute('data-done')).toBe('false')
    expect(screen.getAllByText('terraform.tfvars').length).toBeGreaterThan(0)
    expect(screen.queryByText('force-unlock')).toBeNull()
    fireEvent.change(screen.getByTestId('tf-cli-input'), { target: { value: 'terraform plan -refresh-only' } })
    fireEvent.click(screen.getByTestId('tf-cli-run'))
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'terraform_cli', { command: 'terraform plan -refresh-only' }))
    await waitFor(() => expect(screen.getByTestId('tf-transcript').textContent).toContain('No changes.'))
  })

  it('does not inject the starter files into a graded workspace', () => {
    render(<TerraformWorkspaceIde sessionId="s1" scenario={{ slug: 'x' }} state={graded} setState={() => {}} onRefresh={() => {}} standalone />)
    expect(screen.queryByText('variables.tf')).toBeNull()
    expect(screen.queryByText('outputs.tf')).toBeNull()
  })
})

describe('Cloud resources after a graded apply', () => {
  it('offers no console before anything is created', () => {
    render(<TerraformWorkspaceIde sessionId="s1" scenario={{ slug: 'x' }} state={graded} setState={() => {}} onRefresh={() => {}} standalone />)
    expect(screen.queryByText('Cloud resources')).toBeNull()
    expect(screen.queryByText('Open Cloud:')).toBeNull()
  })

  it('lists created resources and opens the console on the one picked', () => {
    const link = { provider: 'aws', address: 'aws_instance.app', type: 'aws_instance', id: 'i-0abc', path: '/aws-sim/console/ec2/instances/i-0abc', ssh: 'ssh ec2-user@3.1.2.3' }
    const applied = { state: { ...graded.state, view: { ...graded.state.view, console_links: [link] } } }
    const opened = vi.fn()
    window.addEventListener('fixitlab:open-companion', opened)
    render(<TerraformWorkspaceIde sessionId="s1" scenario={{ slug: 'x' }} state={applied} setState={() => {}} onRefresh={() => {}} standalone />)
    fireEvent.click(screen.getByText('Cloud resources'))
    expect(screen.getByTestId('tf-cloud-resources').textContent).toContain('ssh ec2-user@3.1.2.3')
    fireEvent.click(screen.getByTestId('tf-open-aws_instance.app'))
    expect(opened.mock.calls[0][0].detail).toEqual({ kind: 'aws' })
    expect(takeAwsDeepLink()).toBe(link.path)
    expect(takeAwsDeepLink()).toBeNull()
    window.removeEventListener('fixitlab:open-companion', opened)
  })
})
