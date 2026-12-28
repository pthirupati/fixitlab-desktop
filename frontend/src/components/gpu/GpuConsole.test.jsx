// @vitest-environment jsdom
/** GPU node labs: typed lines and file saves go to the engine in order, the per-task checklist shows, the node view labels every figure
 *  as modelled, and every engine action the console can send has a caller in api/gpu.js. Nothing fakes an outcome in the browser. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const { api } = vi.hoisted(() => {
  const STATE = {
    graded: true, modelled: true,
    goal: { title: 'CUDA out of memory' },
    limitations: ['No GPU exists behind this lab.'],
    lab: { done: 1, total: 3, tasks: [
      { id: 'diagnose', text: 'Identify every process on GPU 0', do: 'nvidia-smi --query-compute-apps', done: true, detail: '' },
      { id: 'free', text: 'Free the memory', do: 'kill the idle holder', done: false, detail: 'the notebook still holds 28 GiB' },
      { id: 'run', text: 'Run the job', do: 'bash finetune.sh', done: false, detail: 'job not running' },
    ] },
    node: {
      hostname: 'gpu-node-07', driver: { kernel_module: '535.129.03', library: '535.129.03', cuda: '12.2' },
      gpus: [{ idx: 0, name: 'NVIDIA A100-SXM4-80GB', temp: 66, power: 380, power_limit: 400, mem_used: 80004, mem_total: 81920, util: 97, persistence: true, mig: 'Disabled', pcie: 'Gen4 x16', reasons: [], off_bus: false, retired_pending: false }],
      procs: [{ pid: 3377, user: 'alice', name: 'python', gpu: [0], mem: 28000, container: 'jupyter-alice' }],
      services: [{ name: 'docker', active: 'active', enabled: true }],
    },
    files: { '/opt/jobs/finetune.sh': { content: '#!/bin/bash\n', mode: '0755', owner: 'root:root' } },
  }
  const api = {
    getState: vi.fn(async () => STATE),
    action: vi.fn(async () => ({ ok: true })),
    cli: vi.fn(async (_sid, line) => ({ ok: true, exit: 0, output: `ran: ${line}`, state: STATE })),
    writeFile: vi.fn(async () => ({ ok: true, state: STATE })),
  }
  return { api }
})
vi.mock('../../api/gpu', () => ({ gpuApi: api, default: api }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() }, Toaster: () => null }))
// CodeMirror does not take fireEvent.change, so a textarea stands in for it.
vi.mock('../ide/CodeEditor', () => ({ default: ({ value, onChange }) => <textarea value={value} onChange={(e) => onChange(e.target.value)} /> }))
vi.mock('../lab/LabChromeBar', () => ({ default: () => null }))

import GpuConsole from './GpuConsole'

async function open() {
  render(<GpuConsole sessionId="s1" scenario={{ slug: 'gn-vram-oom-holder', title: 'x' }} />)
  await screen.findByTestId('gpu-lab-tasks')
}

const HERE = path.dirname(fileURLToPath(import.meta.url))

describe('GPU node console', () => {
  beforeEach(() => { vi.clearAllMocks() })
  afterEach(cleanup)

  it('shows the lab checklist with per-task hints', async () => {
    await open()
    expect(screen.getByTestId('gpu-tasks-count').textContent).toBe('1/3')
    expect(screen.getByTestId('gpu-task-free').getAttribute('data-done')).toBe('false')
    expect(screen.getByTestId('gpu-hint-free')).toBeTruthy()
  })

  it('sends typed lines to the node in order and prints the output', async () => {
    await open()
    const input = screen.getByTestId('gpu-terminal-input')
    fireEvent.change(input, { target: { value: 'nvidia-smi -L' } })
    fireEvent.submit(input.closest('form'))
    fireEvent.change(input, { target: { value: 'ps -p 3377' } })
    fireEvent.submit(input.closest('form'))
    await waitFor(() => expect(api.cli).toHaveBeenCalledTimes(2))
    expect(api.cli.mock.calls.map((c) => c[1])).toEqual(['nvidia-smi -L', 'ps -p 3377'])
    await waitFor(() => expect(screen.getByTestId('gpu-terminal-output').textContent).toContain('ran: ps -p 3377'))
  })

  it('labels the node view as modelled and lists processes and limitations', async () => {
    await open()
    fireEvent.click(screen.getByText('Node'))
    expect(screen.getByRole('note').textContent).toMatch(/Modelled node: no GPU exists/)
    expect(screen.getByTestId('gpu-row-0').textContent).toContain('NVIDIA A100-SXM4-80GB')
    expect(screen.getByText(/3377 alice python GPU0 28000 MiB \[jupyter-alice\]/)).toBeTruthy()
    expect(screen.getByTestId('gpu-limitations')).toBeTruthy()
  })

  it('saves a node file through the engine', async () => {
    await open()
    fireEvent.click(screen.getByText('Files'))
    const ed = (await screen.findByTestId('gpu-file-editor')).querySelector('textarea')
    fireEvent.change(ed, { target: { value: '#!/bin/bash\necho hi\n' } })
    fireEvent.click(screen.getByTestId('gpu-file-save'))
    await waitFor(() => expect(api.writeFile).toHaveBeenCalledWith('s1', '/opt/jobs/finetune.sh', '#!/bin/bash\necho hi\n'))
  })

  it('has a caller for every engine action and offers no one-click fix', () => {
    const src = fs.readFileSync(path.resolve(HERE, '../../api/gpu.js'), 'utf8')
    expect(src).toContain("'cli'")
    expect(src).toContain("'write_file'")
    const ui = fs.readFileSync(path.resolve(HERE, 'GpuConsole.jsx'), 'utf8')
    expect(ui).not.toMatch(/clear_failure|inject_failure|apply_fix|one-click/i)
  })
})
