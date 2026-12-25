import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OllamaPanel from './OllamaPanel'
import { desktopApi } from './api'

vi.mock('./api', () => ({
  desktopApi: { ollamaStatus: vi.fn(), ollamaPull: vi.fn() },
  waitForJob: vi.fn(), openExternal: vi.fn(), errMsg: () => 'error',
}))

const status = { installed: true, running: true, models: [], selected_model: '', recommended_model: 'gemma3:4b' }

describe('OllamaPanel', () => {
  afterEach(cleanup)

  it('offers the recommended model with its terms and downloads nothing by itself', async () => {
    desktopApi.ollamaStatus.mockResolvedValue(status)
    render(<OllamaPanel recommendedModel="" />)
    expect(await screen.findByRole('button', { name: 'Download gemma3:4b' })).toBeTruthy()
    expect(screen.getByText(/Gemma Terms of Use/)).toBeTruthy()
    await waitFor(() => expect(desktopApi.ollamaPull).not.toHaveBeenCalled())
  })

  it('shows no Gemma terms for other models', async () => {
    desktopApi.ollamaStatus.mockResolvedValue(status)
    render(<OllamaPanel recommendedModel="qwen2.5:1.5b" />)
    await screen.findByRole('button', { name: 'Download qwen2.5:1.5b' })
    expect(screen.queryByText(/Gemma Terms/)).toBeNull()
  })
})
