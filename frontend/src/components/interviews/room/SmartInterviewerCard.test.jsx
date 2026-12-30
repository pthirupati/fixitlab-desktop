import { render, screen, waitFor, fireEvent, cleanup } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SmartInterviewerCard from './SmartInterviewerCard'
import { desktopApi } from '../../../desktop/api'

vi.mock('../../../desktop/api', () => ({
  desktopApi: { ollamaStatus: vi.fn(), ollamaStart: vi.fn(), getSetup: vi.fn(), saveSetup: vi.fn() },
  waitForJob: vi.fn(), openExternal: vi.fn(), errMsg: vi.fn(),
}))

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('SmartInterviewerCard', () => {
  it('turns an already downloaded model on from the lobby, in any language', async () => {
    desktopApi.ollamaStatus.mockResolvedValue({ running: true, selected_model: 'gemma3:4b', models: ['gemma3:4b'] })
    desktopApi.getSetup.mockResolvedValue({ interview_llm: 'builtin' })
    desktopApi.saveSetup.mockResolvedValue({})
    render(<SmartInterviewerCard language="te" />)
    fireEvent.click(await screen.findByText('Turn on smarter interviewer'))
    await waitFor(() => expect(desktopApi.saveSetup).toHaveBeenCalledWith({ interview_llm: 'ollama', ollama_model: 'gemma3:4b' }))
  })

  it('offers a model choice and install steps when nothing is set up', async () => {
    desktopApi.ollamaStatus.mockResolvedValue({ installed: false, running: false, selected_model: '', models: [] })
    desktopApi.getSetup.mockResolvedValue({ interview_llm: 'auto' })
    render(<SmartInterviewerCard language="en" />)
    fireEvent.click(await screen.findByText('Turn on smarter interviewer'))
    expect(await screen.findByRole('button', { name: 'Set up local AI' })).toBeTruthy()
    expect(screen.getAllByRole('radio')).toHaveLength(2)
  })

  it('uses a model that is already installed, starting Ollama, and offers no download', async () => {
    desktopApi.ollamaStatus.mockResolvedValue({
      installed: true, running: false, selected_model: '', models: ['qwen2.5:1.5b'], available_models: ['qwen2.5:1.5b'],
    })
    desktopApi.getSetup.mockResolvedValue({ interview_llm: 'auto' })
    desktopApi.ollamaStart.mockResolvedValue({ running: true })
    desktopApi.saveSetup.mockResolvedValue({})
    render(<SmartInterviewerCard language="en" />)
    fireEvent.click(await screen.findByText('Turn on smarter interviewer'))
    await waitFor(() => expect(desktopApi.saveSetup)
      .toHaveBeenCalledWith({ interview_llm: 'ollama', ollama_model: 'qwen2.5:1.5b' }))
    expect(desktopApi.ollamaStart).toHaveBeenCalled()
    expect(screen.queryByRole('radio')).toBeNull()
  })
})
