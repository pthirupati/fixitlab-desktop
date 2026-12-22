import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'

const getState = vi.fn()
const action = vi.fn()
vi.mock('../../api/secops', () => ({
  secopsApi: {
    getState: (...a) => getState(...a),
    action: (...a) => action(...a),
    saveFiles: (sid, files, active) => action(sid, 'save_files', { files, active_file: active }),
    run: (sid, command) => action(sid, 'run', { command }),
    deleteFile: (sid, path) => action(sid, 'delete_file', { path }),
  },
}))
vi.mock('../ide/CodeEditor', () => ({
  default: ({ value, readOnly, onChange, docPath }) => (
    <textarea data-testid="editor" data-path={docPath} readOnly={readOnly} value={value} onChange={(e) => onChange(e.target.value)} />
  ),
}))
vi.mock('../lab/LabChromeBar', () => ({ default: ({ title, subtitle }) => <div data-testid="chrome">{title} {subtitle}</div> }))

import SecopsWorkbench, { languageFor } from './SecopsWorkbench'

const baseState = () => ({
  graded: true, lab_slug: 'sec-sqli-parameterise', technology: 'security', goal: {},
  files: { 'app.py': 'def find_orders(db, c):\n    pass\n', 'public_tests.py': '# cases\n' }, readonly: ['public_tests.py'], active_file: 'app.py',
  console: [{ cmd: 'help', out: 'Console commands for this lab', rc: 0 }],
  lab: {
    title: 'Orders API', ticket: 'Fix the injection.', limitations: ['A model, not the real thing'], grading: 'Hidden cases run against app.py',
    done: 1, total: 2, toolbar: [{ label: 'Run public tests', command: 'run-tests' }],
    tasks: [{ id: 't1', text: 'find_orders is safe', done: true, detail: '' }, { id: 't2', text: 'login is safe', done: false, detail: 'an attack still works: comment out the password check', do: 'Bind both values.' }],
  },
})

describe('SecopsWorkbench', () => {
  afterEach(() => cleanup())
  beforeEach(() => {
    getState.mockReset(); action.mockReset()
    getState.mockResolvedValue(baseState())
    action.mockImplementation(async (sid, name, payload) => ({ ok: true, state: { ...baseState(), console: name === 'run' ? [{ cmd: payload.command, out: 'PASS case', rc: 0 }] : [] } }))
  })

  it('shows the project files, the ticket, the honest limitations and the per-task checklist', async () => {
    render(<SecopsWorkbench sessionId="s1" scenario={{ slug: 'sec-sqli-parameterise', title: 'x' }} />)
    await screen.findByTestId('secops-workbench')
    expect(screen.getByTestId('secops-file-app.py')).toBeTruthy()
    expect(screen.getByTestId('secops-file-public_tests.py')).toBeTruthy()
    expect(screen.getByTestId('secops-ticket').textContent).toContain('Fix the injection.')
    expect(screen.getByTestId('secops-ticket').textContent).toContain('A model, not the real thing')
    expect(screen.getByTestId('secops-task-t1').getAttribute('data-done')).toBe('true')
    expect(screen.getByTestId('secops-task-t2').getAttribute('data-done')).toBe('false')
    expect(screen.getByTestId('secops-task-t2').textContent).toContain('an attack still works')
    expect(screen.getByTestId('secops-tasks-count').textContent).toBe('1/2')
  })

  it('opens a read-only file read-only and never offers a one-click fix', async () => {
    render(<SecopsWorkbench sessionId="s1" scenario={{ slug: 'x' }} />)
    await screen.findByTestId('secops-workbench')
    fireEvent.click(screen.getByTestId('secops-file-public_tests.py'))
    expect(screen.getByTestId('editor').getAttribute('data-path')).toBe('public_tests.py')
    expect(screen.getByTestId('editor').readOnly).toBe(true)
    expect(screen.queryByText(/fix it for me|auto.?fix/i)).toBeNull()
  })

  it('saves the edited file before running a console command and shows the output', async () => {
    render(<SecopsWorkbench sessionId="s1" scenario={{ slug: 'x' }} />)
    await screen.findByTestId('secops-workbench')
    fireEvent.change(screen.getByTestId('editor'), { target: { value: 'def find_orders(db, c):\n    return []\n' } })
    fireEvent.click(screen.getByTestId('secops-tool-run-tests'))
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'run', { command: 'run-tests' }))
    const calls = action.mock.calls.map((c) => c[1])
    expect(calls.indexOf('save_files')).toBeGreaterThanOrEqual(0)
    expect(calls.indexOf('save_files')).toBeLessThan(calls.indexOf('run'))
    expect(action.mock.calls.find((c) => c[1] === 'save_files')[2].files['app.py']).toContain('return []')
    await waitFor(() => expect(screen.getByTestId('secops-output').textContent).toContain('PASS case'))
  })

  it('runs a typed command from the input', async () => {
    render(<SecopsWorkbench sessionId="s1" scenario={{ slug: 'x' }} />)
    await screen.findByTestId('secops-workbench')
    fireEvent.change(screen.getByTestId('secops-input'), { target: { value: 'ls' } })
    fireEvent.submit(screen.getByTestId('secops-input').closest('form'))
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'run', { command: 'ls' }))
  })

  it('creates a new file from the sidebar and opens it', async () => {
    render(<SecopsWorkbench sessionId="s1" scenario={{ slug: 'x' }} />)
    await screen.findByTestId('secops-workbench')
    fireEvent.click(screen.getByTestId('secops-new-file'))
    fireEvent.change(screen.getByTestId('secops-new-file-input'), { target: { value: 'k8s/serviceaccount.yaml' } })
    fireEvent.submit(screen.getByTestId('secops-new-file-input').closest('form'))
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'save_files', { files: { 'k8s/serviceaccount.yaml': '' }, active_file: 'k8s/serviceaccount.yaml' }))
  })

  it('deletes the open file only when it is editable', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<SecopsWorkbench sessionId="s1" scenario={{ slug: 'x' }} />)
    await screen.findByTestId('secops-workbench')
    fireEvent.click(screen.getByTestId('secops-delete-file'))
    await waitFor(() => expect(action).toHaveBeenCalledWith('s1', 'delete_file', { path: 'app.py' }))
    fireEvent.click(screen.getByTestId('secops-file-public_tests.py'))
    await waitFor(() => expect(screen.getByTestId('secops-delete-file').disabled).toBe(true))
    confirm.mockRestore()
  })

  it('groups nested files under folder rows', async () => {
    getState.mockResolvedValue({ ...baseState(), files: { 'app.py': 'x', '.github/workflows/ci.yml': 'on: push', 'k8s/a.yaml': 'a', 'k8s/b.yaml': 'b' }, readonly: [], active_file: 'app.py' })
    render(<SecopsWorkbench sessionId="s1" scenario={{ slug: 'x' }} />)
    await screen.findByTestId('secops-workbench')
    const nav = screen.getByTestId('secops-files').textContent
    expect(nav.indexOf('app.py')).toBeLessThan(nav.indexOf('k8s/'))
    expect(nav).toContain('workflows/')
    expect(screen.getByTestId('secops-file-k8s/a.yaml').textContent).toBe('a.yaml')
  })

  it('picks a syntax mode from the file name', () => {
    expect(languageFor('app.py')).toBe('python')
    expect(languageFor('policy.json')).toBe('json')
    expect(languageFor('.github/workflows/ci.yml')).toBe('yaml')
    expect(languageFor('nginx.conf')).toBe('shell')
    expect(languageFor('unknown.xyz')).toBe('')
    expect(languageFor('infra/main.tf')).toBe('hcl')
    expect(languageFor('.env.example')).toBe('shell')
  })

  it('reports a load failure with a retry', async () => {
    getState.mockReset(); getState.mockRejectedValue(new Error('boom'))
    render(<SecopsWorkbench sessionId="s1" scenario={{ slug: 'x' }} />)
    expect(await screen.findByText(/Retry/)).toBeTruthy()
  })
})
