// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DesktopSettings from './DesktopSettings'
import { updateDetail } from './UpdateBanner'

const api = vi.hoisted(() => ({
  status: vi.fn(), getSetup: vi.fn(), updates: vi.fn(), catalog: vi.fn(), downloadApp: vi.fn(), openInstaller: vi.fn(),
  checkUpdates: vi.fn(), saveSetup: vi.fn(),
}))
vi.mock('./api', () => ({ desktopApi: api, errMsg: (e) => e?.message, waitForJob: vi.fn(async (id) => ({ id, state: 'done', percent: 100 })) }))
vi.mock('./ConnectionBadge', () => ({ default: () => null, useConnectivity: () => ({ online: true, recheck: vi.fn() }), connectionDetail: () => 'Online' }))
vi.mock('./BackupSection', () => ({ default: () => null }))
vi.mock('./StorageSection', () => ({ default: () => null }))
vi.mock('./ComponentsSection', () => ({ default: () => null }))
vi.mock('./OllamaPanel', () => ({ default: () => null }))

const release = (version, latest = false) => ({ version, notes: `notes ${version}`, download_url: `https://example.invalid/${version}`, latest })
const updates = (over = {}) => ({
  app: { current: '1.5.0', latest: '1.7.0', update_available: true, notes: 'notes 1.7.0', releases: [release('1.7.0', true), release('1.6.0')] },
  packs: [], downloaded: '', download_job: null, auto_update: false, ...over,
})
const show = async (over) => {
  api.updates.mockResolvedValue(updates(over))
  render(<MemoryRouter><DesktopSettings /></MemoryRouter>)
  await screen.findByRole('combobox', { name: 'Version to install' })
}

describe('choosing a version in Settings', () => {
  beforeEach(() => {
    api.status.mockResolvedValue({ version: '1.5.0', data_dir: '/tmp/x', lab_runtime: 'simulation' })
    api.getSetup.mockResolvedValue({ lab_runtime: 'auto' })
    api.catalog.mockResolvedValue({ needs_refresh: false })
    api.downloadApp.mockResolvedValue({ id: 'j', state: 'running', tag: '' })
  })
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it('starts on the latest and downloads it', async () => {
    await show()
    expect(screen.getByRole('combobox', { name: 'Version to install' }).value).toBe('1.7.0')
    expect(screen.getByRole('option', { name: '1.7.0 (latest)' })).toBeTruthy()
    expect(screen.getByText('notes 1.7.0')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Download 1.7.0' }))
    await screen.findByRole('button', { name: 'Install 1.7.0' })
    expect(api.downloadApp).toHaveBeenCalledWith('')
  })

  it('downloads and offers to install the version picked, with its notes', async () => {
    api.downloadApp.mockResolvedValue({ id: 'j', state: 'running', tag: '1.6.0' })
    await show({ auto_update: true })
    fireEvent.change(screen.getByRole('combobox', { name: 'Version to install' }), { target: { value: '1.6.0' } })
    expect(screen.getByText('notes 1.6.0')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Download 1.6.0' }))
    await screen.findByRole('button', { name: 'Install 1.6.0' })
    expect(api.downloadApp).toHaveBeenCalledWith('1.6.0')
    expect(screen.getByText(/moves on to the latest version, 1\.7\.0/)).toBeTruthy()
  })

  it('remembers a chosen download and still offers the latest', async () => {
    await show({ downloaded: '1.6.0' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Install 1.6.0' })).toBeTruthy())
    expect(screen.getByRole('button', { name: 'Download 1.7.0' })).toBeTruthy()
  })
})

describe('update banner', () => {
  it('names the latest and a different version that is waiting', () => {
    expect(updateDetail(updates())).toBe('Version 1.7.0 is available.')
    expect(updateDetail(updates({ downloaded: '1.6.0' }))).toBe('Version 1.6.0 is downloaded and ready to install. The latest is 1.7.0.')
  })
})
