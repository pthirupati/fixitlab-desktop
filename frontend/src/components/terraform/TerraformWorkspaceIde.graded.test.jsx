import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const action = vi.fn()
vi.mock('../../api/terraform', () => ({ terraformApi: { action: (...a) => action(...a) } }))
vi.mock('../ide/CodeEditor', () => ({ default: ({ value }) => <pre data-testid="editor">{value}</pre> }))
vi.mock('../LabTerminal', () => ({ default: () => null, scheduleReadySend: () => () => {} }))
vi.mock('../aws/store/awsStore', () => ({ useAwsStore: { getState: () => ({ resetSimulation() {}, armLabSync() {}, setLabSessionId() {}, disarmLabSync() {}, hydrateVpcRoutingBroken() {} }) } }))
vi.mock('../../hooks/useConfirm', () => ({ useConfirm: () => ({ confirm: async () => true, ConfirmPortal: () => null }) }))

import TerraformWorkspaceIde from './TerraformWorkspaceIde'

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
