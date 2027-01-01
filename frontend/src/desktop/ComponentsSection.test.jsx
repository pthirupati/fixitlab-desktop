import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import ComponentsSection from './ComponentsSection'
import { desktopApi } from './api'

const base = { version: '1', summary: 'S.', licence: 'L', download_bytes: 70e6, unpacked_bytes: 600e6, disk_bytes: 0, downloaded_bytes: 0, unsupported: '', job: null }

describe('optional components', () => {
  it('lists sizes, offers download or remove, and says what is not available', async () => {
    vi.spyOn(desktopApi, 'components').mockResolvedValue({ components: [
      { ...base, id: 'go', name: 'Go toolchain', installed: false },
      { ...base, id: 'linux', name: 'Real Linux machine', installed: true, disk_bytes: 40e6 },
      { ...base, id: 'postgres', name: 'PostgreSQL server', installed: false, unsupported: 'No build.' },
    ] })
    const install = vi.spyOn(desktopApi, 'installComponent').mockResolvedValue({ id: 'j1', state: 'done' })
    vi.spyOn(desktopApi, 'job').mockResolvedValue({ id: 'j1', state: 'done' })
    render(<MemoryRouter><ComponentsSection /></MemoryRouter>)
    expect((await screen.findAllByText(/Download 70 MB, about 600 MB on disk/)).length).toBe(2)
    expect(screen.getByRole('link', { name: 'Open' }).getAttribute('href')).toBe('/real-linux')
    expect(screen.getByText(/Not available on this computer. No build./)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Download PostgreSQL server' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Download Go toolchain' }))
    await waitFor(() => expect(install).toHaveBeenCalledWith('go'))
  })
})
