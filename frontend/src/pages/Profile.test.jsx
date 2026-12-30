// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const getProfile = vi.fn()
const interviewGetProfile = vi.fn()
const updateProfile = vi.fn()
const toastError = vi.fn()

vi.mock('../api/auth', () => ({
  authApi: { getProfile: (...a) => getProfile(...a), updateProfile: (...a) => updateProfile(...a) },
}))
vi.mock('../api/interviews', () => ({
  interviewsApi: { getProfile: (...a) => interviewGetProfile(...a) },
}))
vi.mock('../store/authStore', () => ({ useAuthStore: () => ({ user: { username: 'alice' } }) }))
vi.mock('react-hot-toast', () => ({ default: { error: (...a) => toastError(...a), success: vi.fn() } }))
vi.mock('../hooks/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn(), ConfirmPortal: () => null }) }))
vi.mock('../components/engagement', () => ({ XpLevelCard: () => null, StreakWidget: () => null, BadgeWall: () => null }))

vi.mock('../desktop/LearningPreferencesCard', () => ({ default: () => null }))

import Profile from './Profile'

describe('Profile (local, single user)', () => {
  beforeEach(() => {
    cleanup()
    toastError.mockReset()
    getProfile.mockReset().mockResolvedValue({ username: 'alice', first_name: 'Al', last_name: 'Ice' })
    interviewGetProfile.mockReset().mockResolvedValue({ has_resume: false })
  })
  afterEach(() => cleanup())

  it('shows the display-name form and no account, billing or team controls', async () => {
    render(<MemoryRouter><Profile /></MemoryRouter>)
    await waitFor(() => expect(screen.getByLabelText('First name')).toBeTruthy())
    expect(screen.getByLabelText('First name').value).toBe('Al')
    for (const gone of [/password/i, /subscri/i, /billing/i, /team/i, /delete account/i, /two-factor|mfa/i]) {
      expect(screen.queryByText(gone)).toBeNull()
    }
  })

  it('reports a failed profile load', async () => {
    getProfile.mockRejectedValue(new Error('503'))
    render(<MemoryRouter><Profile /></MemoryRouter>)
    await waitFor(() => expect(toastError).toHaveBeenCalledWith('Failed to load your profile'))
  })
})
