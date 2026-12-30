import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import SetupWizard from './SetupWizard'

const api = vi.hoisted(() => ({ probe: vi.fn(), saveSetup: vi.fn() }))
vi.mock('./api', () => ({ desktopApi: api, errMsg: () => 'error', openExternal: vi.fn() }))
vi.mock('./OllamaPanel', () => ({ default: () => null }))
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
})
