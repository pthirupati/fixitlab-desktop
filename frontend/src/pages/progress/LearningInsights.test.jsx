import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import LearningInsights from './LearningInsights'
import { insightsApi } from '../../api/insights'

vi.mock('../../api/insights', () => ({ insightsApi: { get: vi.fn(), saveGoal: vi.fn(), report: vi.fn(), clearHistory: vi.fn() } }))

const DATA = {
  goal: { weekly_labs: 3, remind: true, solved_this_week: 1, reminder: '2 more labs to reach your goal.' },
  review_queue: [{ slug: 'disk', title: 'Disk full', technology: 'Linux', best_score: 80, due_days_ago: 2 }],
  skill_map: [{ slug: 'linux', name: 'Linux', total: 10, solved: 4 }, { slug: 'aws', name: 'AWS', total: 5, solved: 0 }],
  history_count: 0,
}

describe('LearningInsights', () => {
  afterEach(cleanup)

  it('shows what is due, the goal and only the technologies already started', async () => {
    insightsApi.get.mockResolvedValue(DATA)
    insightsApi.saveGoal.mockResolvedValue({ ...DATA.goal, weekly_labs: 5 })
    render(<MemoryRouter><LearningInsights /></MemoryRouter>)
    expect((await screen.findByRole('link', { name: 'Disk full' })).getAttribute('href')).toBe('/scenarios/disk')
    expect(screen.getByRole('progressbar', { name: 'Linux' }).getAttribute('aria-valuenow')).toBe('4')
    expect(screen.queryByRole('progressbar', { name: 'AWS' })).toBeNull()
    expect(screen.getByRole('button', { name: /clear lab history/i }).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Labs a week'), { target: { value: '5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save goal' }))
    expect(insightsApi.saveGoal).toHaveBeenCalledWith(5, true)
  })
})
