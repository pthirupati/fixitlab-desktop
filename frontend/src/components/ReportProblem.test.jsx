// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../desktop/api', () => ({
  desktopApi: { diagnostics: vi.fn(() => Promise.resolve({ version: '9.9.9', os: 'TestOS', recent_errors: ['ERROR boom'] })) },
}))

import ReportProblem, { issueUrl, ISSUES_URL } from './ReportProblem'

describe('report a problem', () => {
  it('prepares text and a link, adding errors only when asked', async () => {
    render(<ReportProblem scenario={{ slug: 'disk-full', title: 'Disk full' }} session={{ provider: 'simulation' }} />)
    fireEvent.click(screen.getByRole('button', { name: /report a problem/i }))
    const box = screen.getByLabelText('Report text')
    await waitFor(() => expect(box.value).toContain('9.9.9'))
    expect(box.value).toContain('disk-full')
    expect(box.value).not.toContain('boom')
    fireEvent.click(screen.getByRole('button', { name: 'Add recent errors' }))
    expect(box.value).toContain('ERROR boom')
    expect(screen.getByRole('link', { name: 'Open as GitHub issue' }).getAttribute('href')).toContain(ISSUES_URL)
  })

  it('keeps the address short enough to open', () => {
    expect(issueUrl('t', 'x'.repeat(50000)).length).toBeLessThanOrEqual(7000)
  })
})
