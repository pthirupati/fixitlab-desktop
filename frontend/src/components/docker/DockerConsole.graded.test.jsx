// @vitest-environment jsdom
/** Graded Docker labs: typed commands and file saves must go to the engine, the per-task checklist must show, and the
 *  one-click env edit must not be offered. Nothing here fakes an outcome in the browser. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'

const { api } = vi.hoisted(() => {
const STATE = {
  graded: true,
  lab: { done: 1, total: 2, tasks: [
    { id: 'diagnose', text: 'Find the cause', do: 'docker logs api', done: true, detail: '' },
    { id: 'fix', text: 'Run it again', do: 'docker run ...', done: false, detail: 'api is not running' },
  ] },
  summary: { containers_running: 0, containers_stopped: 1, disk_usage_gb: 0.1 },
  daemon: {
    goal: { title: 'api Container Exits Immediately' },
    containers: [{ shortName: 'api', image: 'acme/api:1.0', state: 'created', status: 'Created', ports: [], env: ['A=1'], secretMounts: [] }],
    images: [], networks: [], volumes: [], compose_services: [],
    rt: { files: { Dockerfile: { content: 'FROM python:3.12-slim\n', mode: '0644' }, 'start.sh': { content: '#!/bin/sh\n', mode: '0644' } } },
  },
}
const api = {
  getState: vi.fn(async () => STATE),
  action: vi.fn(async () => ({ ok: true })),
  cli: vi.fn(async (_sid, line) => ({ ok: true, exit: 0, output: `ran: ${line}`, state: STATE })),
  writeFile: vi.fn(async () => ({ ok: true, state: STATE })),
  login: vi.fn(async () => ({ ok: true })),
}
return { api }
})
vi.mock('../../api/docker', () => ({ dockerApi: api, default: api }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() }, Toaster: () => null }))
// CodeMirror does not take fireEvent.change, so a textarea stands in for it.
vi.mock('../ide/CodeEditor', () => ({ default: ({ value, onChange }) => <textarea value={value} onChange={(e) => onChange(e.target.value)} /> }))
vi.mock('../lab/LabChromeBar', () => ({ default: () => null }))

import DockerConsole from './DockerConsole'

async function open() {
  render(<DockerConsole sessionId="s1" scenario={{ slug: 'dock-entrypoint-not-executable', title: 'x' }} />)
  fireEvent.click(await screen.findByText('Use lab credentials (autofill)'))
  fireEvent.click(screen.getByRole('button', { name: /sign in/i }))
  await screen.findByText('Containers')
}

describe('graded Docker console', () => {
  beforeEach(() => { vi.clearAllMocks() })
  afterEach(cleanup)

  it('shows the lab checklist and only the graded navigation', async () => {
    await open()
    expect(screen.getByTestId('docker-lab-tasks')).toBeTruthy()
    expect(screen.getByTestId('docker-tasks-count').textContent).toBe('1/2')
    expect(screen.getByText('Terminal')).toBeTruthy()
    expect(screen.getByText('Files')).toBeTruthy()
    expect(screen.queryByText('Swarm')).toBeNull()
    expect(screen.queryByText('Secrets & Configs')).toBeNull()
  })

  it('sends typed lines to the engine in order and prints the engine output', async () => {
    await open()
    fireEvent.click(screen.getByText('Terminal'))
    const input = screen.getByTestId('docker-terminal-input')
    fireEvent.change(input, { target: { value: 'docker ps -a' } })
    fireEvent.submit(input.closest('form'))
    fireEvent.change(input, { target: { value: 'docker logs api' } })
    fireEvent.submit(input.closest('form'))
    await waitFor(() => expect(api.cli).toHaveBeenCalledTimes(2))
    expect(api.cli.mock.calls.map((c) => c[1])).toEqual(['docker ps -a', 'docker logs api'])
    await waitFor(() => expect(screen.getByTestId('docker-terminal-output').textContent).toContain('ran: docker logs api'))
  })

  it('saves project files through the engine', async () => {
    await open()
    fireEvent.click(screen.getByText('Files'))
    const editor = (await screen.findByTestId('docker-file-editor')).querySelector('textarea')
    fireEvent.change(editor, { target: { value: 'FROM alpine\n' } })
    fireEvent.click(screen.getByTestId('docker-file-save'))
    await waitFor(() => expect(api.writeFile).toHaveBeenCalledWith('s1', 'Dockerfile', 'FROM alpine\n'))
  })

  it('does not offer the one-click environment edit in a graded lab', async () => {
    await open()
    fireEvent.click(screen.getByText('api'))
    await screen.findByText(/Environment \(1\)/)
    expect(screen.queryByTitle('Remove A')).toBeNull()
  })

  it('inspect and exec buttons run the real command in the terminal', async () => {
    await open()
    fireEvent.click(screen.getByLabelText('Inspect container'))
    await waitFor(() => expect(api.cli).toHaveBeenCalledWith('s1', 'docker inspect api'))
  })
})
