// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

const api = vi.hoisted(() => ({ getSetup: vi.fn(), saveSetup: vi.fn() }))
vi.mock('./api', () => ({ desktopApi: api, errMsg: (e) => e?.message, openExternal: vi.fn() }))

import VersionReportPrompt from './VersionReportPrompt'

describe('version report question', () => {
  beforeEach(() => {
    api.getSetup.mockReset().mockResolvedValue({ version_report: '' })
    api.saveSetup.mockReset().mockResolvedValue({})
  })
  afterEach(cleanup)

  it.each([['Yes, share it', 'yes'], ['No thanks', 'no']])('%s saves %s and closes', async (button, value) => {
    render(<VersionReportPrompt />)
    fireEvent.click(await screen.findByRole('button', { name: button }))
    expect(api.saveSetup).toHaveBeenCalledWith({ version_report: value })
    expect(screen.queryByRole('region')).toBeNull()
  })

  it.each(['yes', 'no'])('is not asked again after %s', async (value) => {
    api.getSetup.mockResolvedValue({ version_report: value })
    render(<VersionReportPrompt />)
    await waitFor(() => expect(api.getSetup).toHaveBeenCalled())
    expect(screen.queryByRole('region')).toBeNull()
  })

  it('stays away when the setting cannot be read', async () => {
    api.getSetup.mockRejectedValue(new Error('down'))
    render(<VersionReportPrompt />)
    await waitFor(() => expect(api.getSetup).toHaveBeenCalled())
    expect(screen.queryByRole('region')).toBeNull()
  })
})
