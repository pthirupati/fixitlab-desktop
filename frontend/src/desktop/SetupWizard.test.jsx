import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import SetupWizard from './SetupWizard'

const api = vi.hoisted(() => ({ probe: vi.fn(), saveSetup: vi.fn() }))
vi.mock('./api', () => ({ desktopApi: api, errMsg: () => 'error', openExternal: vi.fn() }))
vi.mock('./OllamaPanel', () => ({ default: () => null, gigabytes: (b) => `${(b / 1e9).toFixed(1)} GB` }))
vi.mock('../components/design', () => ({ FixitLogo: () => null }))

describe('SetupWizard', () => {
  afterEach(cleanup)

  it('recommended settings do not switch on a model that was never downloaded', async () => {
    api.probe.mockResolvedValue({ recommended: { lab_runtime: 'simulation', ollama_model: 'llama3.2:3b' }, docker: {}, ollama: {} })
    api.saveSetup.mockResolvedValue({})
    const done = vi.fn()
    render(<SetupWizard onDone={done} />)
    const button = await screen.findByRole('button', { name: 'Use recommended settings' })
    await waitFor(() => expect(button.disabled).toBe(false))
    fireEvent.click(button)
    await waitFor(() => expect(done).toHaveBeenCalled())
    expect(api.saveSetup).toHaveBeenCalledWith(expect.objectContaining({ interview_llm: 'builtin', ollama_model: '' }))
  })

  const withPlan = {
    recommended: { lab_runtime: 'simulation', ollama_model: 'qwen2.5:1.5b' }, docker: {}, ollama: {},
    ai_plan: { possible: true, model: 'qwen2.5:1.5b', total_bytes: 1_200_000_000, reason: '' },
  }

  it.each([
    [false, { interview_llm: 'ollama', ollama_model: 'qwen2.5:1.5b', ai_setup: 'pending' }],
    [true, { interview_llm: 'builtin', ollama_model: '', ai_setup: '' }],
  ])('sets up local AI by default, showing its size, unless skipped (%s)', async (skip, saved) => {
    api.probe.mockResolvedValue(withPlan)
    api.saveSetup.mockResolvedValue({})
    render(<SetupWizard onDone={vi.fn()} />)
    const box = await screen.findByRole('checkbox', { name: /Downloads about 1.2 GB/ })
    expect(box.checked).toBe(true)
    if (skip) fireEvent.click(box)
    fireEvent.click(screen.getByRole('button', { name: 'Use recommended settings' }))
    await waitFor(() => expect(api.saveSetup).toHaveBeenLastCalledWith(expect.objectContaining(saved)))
  })

  it('leaves local AI off on a computer short of memory, and lets the learner switch it on', async () => {
    api.probe.mockResolvedValue({ ...withPlan, recommended: { ...withPlan.recommended, local_ai_by_default: false } })
    api.saveSetup.mockResolvedValue({})
    render(<SetupWizard onDone={vi.fn()} />)
    const box = await screen.findByRole('checkbox', { name: /short of memory/ })
    expect(box.checked).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Use recommended settings' }))
    await waitFor(() => expect(api.saveSetup).toHaveBeenLastCalledWith(expect.objectContaining({ interview_llm: 'builtin', ollama_model: '' })))
  })
})
