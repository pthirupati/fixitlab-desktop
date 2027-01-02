import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Review from './Review'
import { retentionApi } from '../../api/retention'

vi.mock('../../api/retention', () => ({ retentionApi: { review: vi.fn() } }))

const DATA = {
  scenario: { slug: 'disk-full', title: 'Disk full' }, hints_used: 1, checks_recorded: true, failed_checks: [{}], seconds: 125,
  reference: { commands: ['truncate -s 0 /var/log/app.log'], note: '', explanation: 'Clear the log.' },
  yours: [{ text: 'df -h', kind: 'look' }, { text: 'chmod -R 777 /var', kind: 'change' }], yours_total: 2, looks: 1, changes: 1,
  extra_changes: ['chmod -R 777 /var'], risky: [{ command: 'chmod -R 777 /var', why: 'Makes files writable by everyone.', put_back: false }],
  unused_reference: ['truncate -s 0 /var/log/app.log'], repeats: [], company_incidents: [], refused_without_change: [],
}

const show = () => render(
  <MemoryRouter initialEntries={['/review/abc']}><Routes><Route path="/review/:sessionId" element={<Review />} /></Routes></MemoryRouter>,
)

describe('After-pass review', () => {
  afterEach(cleanup)

  it('puts the reference beside the recorded commands', async () => {
    retentionApi.review.mockResolvedValue(DATA)
    show()
    expect((await screen.findByTestId('review-reference')).textContent).toContain('truncate -s 0')
    expect(screen.getByTestId('review-extra').textContent).toContain('chmod -R 777 /var')
    expect(screen.getByTestId('review-risk').textContent).toContain('No later command put it back')
    expect(retentionApi.review).toHaveBeenCalledWith('abc')
  })

  it('says why there is no review before a pass', async () => {
    retentionApi.review.mockRejectedValue({ response: { data: { error: 'The review opens after the lab passes its check.' } } })
    show()
    expect((await screen.findByRole('alert')).textContent).toContain('after the lab passes')
  })
})
