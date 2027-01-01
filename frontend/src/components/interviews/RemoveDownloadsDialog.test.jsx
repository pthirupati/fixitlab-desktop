// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RemoveDownloadsDialog from './RemoveDownloadsDialog'
import { desktopApi } from '../../desktop/api'

vi.mock('../../desktop/api', () => ({
  desktopApi: { downloads: vi.fn(), removeDownloads: vi.fn(), saveSetup: vi.fn() },
  errMsg: () => 'error',
}))

afterEach(() => { cleanup(); vi.clearAllMocks(); sessionStorage.clear() })

const items = [
  { id: 'llm:qwen2.5:1.5b', label: 'Local AI model qwen2.5:1.5b', bytes: 1e9 },
  { id: 'speech:voice-te', label: 'Interviewer voice: Telugu', bytes: 127e6 },
]

describe('RemoveDownloadsDialog', () => {
  it('removes only what stays ticked, after the learner says yes', async () => {
    desktopApi.downloads.mockResolvedValue({ items, ask: true })
    desktopApi.removeDownloads.mockResolvedValue({ removed: ['llm:qwen2.5:1.5b'], failed: [], items: [] })
    render(<RemoveDownloadsDialog onceKey="r1" />)
    const telugu = await screen.findByRole('checkbox', { name: /Telugu/ })
    await act(async () => {}) // let the dialog's effects finish before touching it
    fireEvent.click(telugu)
    await waitFor(() => expect(telugu.checked).toBe(false))
    expect(desktopApi.removeDownloads).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: /^Remove/ }))
    await waitFor(() => expect(desktopApi.removeDownloads).toHaveBeenCalledWith(['llm:qwen2.5:1.5b']))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('stays away when there is nothing of ours, or when switched off', async () => {
    for (const reply of [{ items: [], ask: true }, { items, ask: false }]) {
      desktopApi.downloads.mockResolvedValueOnce(reply)
      render(<RemoveDownloadsDialog onceKey="r2" />)
      await waitFor(() => expect(desktopApi.downloads).toHaveBeenCalled())
      expect(screen.queryByRole('dialog')).toBeNull()
      cleanup()
      desktopApi.downloads.mockClear()
    }
  })
})
