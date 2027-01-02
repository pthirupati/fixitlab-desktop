// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../desktop/api', () => ({
  desktopApi: { diagnostics: vi.fn(() => Promise.resolve({ version: '9.9.9', os: 'TestOS', recent_errors: ['ERROR boom'] })) },
}))

import ReportProblem, { issueUrl, ISSUES_URL, reportMailto } from './ReportProblem'

describe('report a problem', () => {
  afterEach(cleanup)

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

  it('saves the report to a file and offers the support address, sending nothing', () => {
    const made = vi.fn(() => 'blob:report')
    URL.createObjectURL = made
    URL.revokeObjectURL = vi.fn()
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    render(<ReportProblem scenario={{ slug: 'disk-full', title: 'Disk full' }} session={{}} />)
    fireEvent.click(screen.getByRole('button', { name: /report a problem/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Save to file' }))
    expect(made).toHaveBeenCalled()
    expect(clicked.mock.contexts[0].download).toBe('fixitlab-report-disk-full.txt')
    expect(screen.getByRole('link', { name: 'Email support' }).getAttribute('href'))
      .toMatch(/^mailto:fixitlab\.techsupport@gmail\.com\?subject=/)
    clicked.mockRestore()
    expect(reportMailto('disk-full', 'x'.repeat(50000)).length).toBeLessThanOrEqual(1800)
  })

  it('keeps the address short enough to open', () => {
    expect(issueUrl('t', 'x'.repeat(50000)).length).toBeLessThanOrEqual(7000)
  })
})
