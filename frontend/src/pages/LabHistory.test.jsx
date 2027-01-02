import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import LabHistory from './LabHistory'
import { authApi } from '../api/auth'

vi.mock('../api/auth', () => ({ authApi: { getLabHistory: vi.fn() } }))
// The insights panel loads on its own; left unanswered so it cannot settle after the test environment is gone.
vi.mock('./progress/LearningInsights', () => ({ default: () => null }))

describe('LabHistory', () => {
  afterEach(cleanup)

  it('shows totals for all sessions, not just the page', async () => {
    authApi.getLabHistory.mockResolvedValue({
      history: [{ id: '1', scenario: 'Disk full', scenario_slug: 'd', status: 'RUNNING', paused: true }],
      count: 45, passed_count: 30, not_passed_count: 10, total_pages: 3,
    })
    render(<MemoryRouter><LabHistory /></MemoryRouter>)
    expect(await screen.findByText('Paused')).toBeTruthy()
    expect(screen.getByText('45')).toBeTruthy()
    expect(screen.getByText('75%')).toBeTruthy()
    expect(authApi.getLabHistory).toHaveBeenCalledWith({ page: 1, page_size: 20 })
  })
})
