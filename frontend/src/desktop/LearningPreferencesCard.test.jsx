// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

const load = vi.fn()
const save = vi.fn()

vi.mock('./learnerProfile', () => ({
  LEVELS: [{ value: 'beginner', label: 'Beginner' }, { value: 'advanced', label: 'Advanced' }],
  loadLearnerPrefs: () => load(),
  saveLearnerPrefs: (p) => save(p),
  loadInterestOptions: async () => [{ slug: 'linux', name: 'Linux' }, { slug: 'docker', name: 'Docker' }],
}))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))

import LearningPreferencesCard from './LearningPreferencesCard'

describe('learning preferences on the Profile page', () => {
  beforeEach(() => {
    load.mockReset().mockResolvedValue({ experience: 'beginner', interests: ['linux'] })
    save.mockReset().mockResolvedValue()
  })
  afterEach(cleanup)

  it('shows the stored choices and saves edits', async () => {
    render(<LearningPreferencesCard />)
    const button = screen.getByRole('button', { name: /Save preferences/ })
    await waitFor(() => expect(button.disabled).toBe(false))
    fireEvent.click(await screen.findByRole('button', { name: 'Docker' }))
    fireEvent.click(screen.getByRole('radio', { name: /Advanced/ }))
    fireEvent.click(button)
    await waitFor(() => expect(save).toHaveBeenCalledWith({ experience: 'advanced', interests: ['linux', 'docker'] }))
  })

  it('will not overwrite stored choices it failed to load', async () => {
    load.mockRejectedValue(new Error('503'))
    render(<LearningPreferencesCard />)
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.getByRole('button', { name: /Save preferences/ }).disabled).toBe(true)
  })
})
