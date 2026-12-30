// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const info = {
  enabled: true, keep: 5, folder: '', default_folder: '/data/backups/auto', pending: null,
  files: [{ name: 'fixitlab-auto-20260101-000000.json', created: '2026-01-01T00:00:00Z' }],
  copies: [{ name: 'before-2.0.0.sqlite3', created: '2026-01-01T00:00:00Z' }],
}
vi.mock('./api', () => ({
  desktopApi: {
    backups: vi.fn(() => Promise.resolve(info)),
    backupAction: vi.fn(() => Promise.resolve({ ...info, pending: 'before-2.0.0.sqlite3' })),
  },
  errMsg: (e) => e?.message,
}))

import AutoBackupSection from './AutoBackupSection'
import { desktopApi } from './api'

describe('automatic backups', () => {
  it('goes back to a database copy only after asking', async () => {
    window.confirm = vi.fn(() => false)
    render(<AutoBackupSection />)
    const button = await screen.findByRole('button', { name: 'Go back to before-2.0.0.sqlite3' })
    fireEvent.click(button)
    expect(desktopApi.backupAction).not.toHaveBeenCalled()
    window.confirm = vi.fn(() => true)
    fireEvent.click(button)
    await waitFor(() => expect(screen.getByText(/will replace your data/)).toBeTruthy())
    expect(desktopApi.backupAction).toHaveBeenCalledWith({ action: 'restore-copy', name: 'before-2.0.0.sqlite3' })
  })
})
