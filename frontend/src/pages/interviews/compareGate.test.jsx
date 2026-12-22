// @vitest-environment jsdom
// Ordinary users must never fire GET /interviews/analytics/compare/ (it 403s
// and logs a console error). The gate is `can_compare` from analytics/me.
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const api = {
  getMyAnalytics: vi.fn(),
  compareCandidates: vi.fn(),
  listInvitations: vi.fn(() => Promise.resolve({ invitations: [] })),
  listTemplates: vi.fn(() => Promise.resolve({ templates: [] })),
}
vi.mock('../../api/interviews', () => ({ interviewsApi: api }))
vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))

const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>)
beforeEach(() => { api.getMyAnalytics.mockReset(); api.compareCandidates.mockReset() })
afterEach(() => cleanup())

describe('recruiter-compare gating', () => {
  it('InterviewAnalytics does not call compare for a user without access', async () => {
    api.getMyAnalytics.mockResolvedValue({ attempts: 0, can_compare: false })
    const { default: C } = await import('./InterviewAnalytics')
    wrap(<C />)
    await waitFor(() => expect(api.getMyAnalytics).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 20))
    expect(api.compareCandidates).not.toHaveBeenCalled()
  })

  it('InterviewAnalytics offers the recruiter link when can_compare is true, still without probing', async () => {
    api.getMyAnalytics.mockResolvedValue({ attempts: 0, can_compare: true })
    const { default: C } = await import('./InterviewAnalytics')
    wrap(<C />)
    await waitFor(() => expect(document.querySelector('a[href*="compare"]')).toBeTruthy())
    expect(api.compareCandidates).not.toHaveBeenCalled()
  })

  it('RecruiterCompare skips compare when can_compare is false and still shows the invite form', async () => {
    api.getMyAnalytics.mockResolvedValue({ can_compare: false })
    const { default: C } = await import('./RecruiterCompare')
    wrap(<C />)
    expect(await screen.findByLabelText('Candidate email')).toBeTruthy()
    await new Promise((r) => setTimeout(r, 20))
    expect(api.compareCandidates).not.toHaveBeenCalled()
  })

  it('RecruiterCompare loads the comparison when allowed', async () => {
    api.getMyAnalytics.mockResolvedValue({ can_compare: true })
    api.compareCandidates.mockResolvedValue({ count: 0, candidates: [], dimensions: [] })
    const { default: C } = await import('./RecruiterCompare')
    wrap(<C />)
    await waitFor(() => expect(api.compareCandidates).toHaveBeenCalledTimes(1))
  })
})
