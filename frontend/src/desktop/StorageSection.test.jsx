import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import { describe, it, expect, vi, afterEach } from 'vitest'
import StorageSection from './StorageSection'
import { desktopApi } from './api'

vi.mock('./api', () => ({
  desktopApi: {
    allDownloads: vi.fn(), removeFromAllDownloads: vi.fn(), clearHistory: vi.fn(),
    storage: vi.fn(() => Promise.resolve({ total: 0, parts: [], history: [] })),
  },
  errMsg: (e) => e.message,
}))

const ITEM = { id: 'pack:core', label: 'Content pack core 1.2.0', bytes: 5e6, stays: 'Labs already added stay.' }

describe('StorageSection', () => {
  afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks() })

  it('asks before removing and says what stays', async () => {
    desktopApi.allDownloads.mockResolvedValue({ items: [ITEM], kept: ['your progress'] })
    desktopApi.removeFromAllDownloads.mockResolvedValue({ items: [], failed: [] })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    render(<StorageSection />)
    const button = await screen.findByLabelText(`Remove ${ITEM.label}`)
    fireEvent.click(button)
    expect(confirm.mock.calls[0][0]).toContain('Labs already added stay.')
    expect(desktopApi.removeFromAllDownloads).not.toHaveBeenCalled()
    fireEvent.click(button)
    await waitFor(() => expect(desktopApi.removeFromAllDownloads).toHaveBeenCalledWith(['pack:core']))
    expect(await screen.findByText(/Nothing has been downloaded/)).toBeTruthy()
  })

  it('shows the sizes and clears only the ticked history', async () => {
    const usage = {
      total: 3e6, parts: [{ id: 'database', label: 'Database', bytes: 3e6 }],
      history: [
        { id: 'commands', label: 'Terminal commands', count: 4, bytes: 2000, keeps: 'Progress stays.' },
        { id: 'replays', label: 'Session replays', count: 0, bytes: 0, keeps: '' },
      ],
    }
    desktopApi.allDownloads.mockResolvedValue({ items: [] })
    desktopApi.storage.mockResolvedValueOnce(usage)
    desktopApi.clearHistory.mockResolvedValue({ ...usage, history: [] })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<StorageSection />)
    expect(await screen.findByText('Database')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Clear selected' }).disabled).toBe(true)
    fireEvent.click(screen.getByRole('checkbox', { name: /Terminal commands/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Clear selected' }))
    expect(confirm.mock.calls[0][0]).toContain('Progress stays.')
    await waitFor(() => expect(desktopApi.clearHistory).toHaveBeenCalledWith(['commands']))
  })
})
