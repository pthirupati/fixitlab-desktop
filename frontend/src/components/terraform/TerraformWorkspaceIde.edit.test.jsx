import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'

const action = vi.fn()
vi.mock('../../api/terraform', () => ({ terraformApi: { action: (...a) => action(...a) } }))
vi.mock('../ide/CodeEditor', () => ({ default: ({ value, onChange }) => <textarea data-testid="editor" value={value} onChange={(e) => onChange(e.target.value)} /> }))
vi.mock('../LabTerminal', () => ({ default: () => null, scheduleReadySend: () => () => {} }))
vi.mock('../aws/store/awsStore', () => ({ useAwsStore: { getState: () => ({ resetSimulation() {}, armLabSync() {}, setLabSessionId() {}, disarmLabSync() {}, hydrateVpcRoutingBroken() {} }) } }))
vi.mock('../../hooks/useConfirm', () => ({ useConfirm: () => ({ confirm: async () => true, ConfirmPortal: () => null }) }))

import TerraformWorkspaceIde from './TerraformWorkspaceIde'

const graded = {
  state: {
    graded: true, active_file: 'main.tf',
    files: { 'main.tf': 'resource "aws_vpc" "v" {}\n', 'modules/net/main.tf': 'variable "cidr" {}\n' },
    goal: { title: 'Lab', objective: 'x' },
    lab: { done: 0, total: 1, tasks: [{ id: 'a', text: 'Do it', done: false }] },
    view: { workspace: 'default', backend: { type: 'local' }, serial: 1, initialized: true, runbook: '', locks: [] },
  },
}

describe('TerraformWorkspaceIde editing in a graded lab', () => {
  afterEach(() => cleanup())
  beforeEach(() => { action.mockReset(); action.mockResolvedValue({ ok: true, rc: 0, output: 'done', state: graded.state }) })

  it('saves only the edited file, and saves it before a command runs so the CLI sees what the editor shows', async () => {
    render(<TerraformWorkspaceIde sessionId="s1" scenario={{ slug: 'x' }} state={graded} setState={() => {}} onRefresh={() => {}} standalone />)
    fireEvent.change(screen.getByTestId('editor'), { target: { value: 'resource "aws_vpc" "v" {\n  cidr_block = "10.0.0.0/16"\n}\n' } })
    fireEvent.change(screen.getByTestId('tf-cli-input'), { target: { value: 'terraform plan' } })
    fireEvent.click(screen.getByTestId('tf-cli-run'))
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'terraform_cli', { command: 'terraform plan' }))
    const calls = action.mock.calls.map((c) => c[1])
    expect(calls.indexOf('save_files')).toBeGreaterThanOrEqual(0)
    expect(calls.indexOf('save_files')).toBeLessThan(calls.indexOf('terraform_cli'))
    const saved = action.mock.calls.find((c) => c[1] === 'save_files')[2]
    expect(Object.keys(saved.files)).toEqual(['main.tf'])      // the untouched module file is never re-posted (a stale copy would undo `terraform fmt`)
  })

  it('does not save when the editor merely re-reports unchanged content', async () => {
    render(<TerraformWorkspaceIde sessionId="s1" scenario={{ slug: 'x' }} state={graded} setState={() => {}} onRefresh={() => {}} standalone />)
    fireEvent.change(screen.getByTestId('editor'), { target: { value: 'resource "aws_vpc" "v" {}\n' } })
    fireEvent.click(screen.getAllByText('terraform validate')[0])
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'terraform_cli', { command: 'terraform validate' }))
    expect(action.mock.calls.some((c) => c[1] === 'save_files')).toBe(false)
  })

  it('offers terraform fmt as a real CLI command', async () => {
    render(<TerraformWorkspaceIde sessionId="s1" scenario={{ slug: 'x' }} state={graded} setState={() => {}} onRefresh={() => {}} standalone />)
    fireEvent.click(screen.getAllByText('terraform fmt')[0])
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'terraform_cli', { command: 'terraform fmt -recursive' }))
  })
})
