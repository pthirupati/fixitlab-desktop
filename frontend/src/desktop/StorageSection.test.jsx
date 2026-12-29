import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import { describe, it, expect, vi, afterEach } from 'vitest'
import StorageSection from './StorageSection'
import { desktopApi } from './api'

vi.mock('./api', () => ({
  desktopApi: { allDownloads: vi.fn(), removeFromAllDownloads: vi.fn() },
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
})
