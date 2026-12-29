import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Lessons from './Lessons'
import { tutorialApi } from '../../api/tutorials'

vi.mock('../../api/tutorials', () => ({ tutorialApi: { lessons: vi.fn() } }))

const lesson = (slug, level) => ({
  slug, level, tech: 'Python', title: slug, summary: 'A lesson.', minutes: 10, steps_total: 3, steps_passed: 0, completed: false,
})

afterEach(cleanup)

describe('Lessons', () => {
  it('shows each technology as a track ordered from beginner to production', async () => {
    tutorialApi.lessons.mockResolvedValue([
      lesson('ship', 'production'), lesson('grow', 'intermediate'), lesson('start', 'beginner'), lesson('deep', 'advanced'),
    ])
    render(<MemoryRouter><Lessons /></MemoryRouter>)
    const track = await screen.findByRole('list', { name: 'Python track' })
    expect(within(track).getAllByRole('heading').map((h) => h.textContent)).toEqual(['start', 'grow', 'deep', 'ship'])
    expect(within(track).getByText('Step 4')).toBeTruthy()
  })
})
