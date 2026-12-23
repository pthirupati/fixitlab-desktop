// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const get = vi.fn()
const put = vi.fn()
const updateProfile = vi.fn()
const getTechnologies = vi.fn()
const auth = vi.hoisted(() => ({ state: {} }))

vi.mock('../store/authStore', () => ({
  useAuthStore: { getState: () => auth.state, setState: (patch) => Object.assign(auth.state, patch) },
}))
vi.mock('../api/client', () => ({ default: { get: (...a) => get(...a), put: (...a) => put(...a) } }))
vi.mock('../api/auth', () => ({ authApi: { updateProfile: (...a) => updateProfile(...a) } }))
vi.mock('../api/scenarios', () => ({ scenarioApi: { getTechnologies: () => getTechnologies() } }))

import OnboardingGate from './OnboardingGate'
import { PREF_KEY } from './learnerProfile'

const mount = () => render(<MemoryRouter><OnboardingGate><p>the app</p></OnboardingGate></MemoryRouter>)
const saved = () => put.mock.calls[0][1].preferences[PREF_KEY].value

describe('first-run profile setup', () => {
  beforeEach(() => {
    get.mockReset().mockResolvedValue({ data: { preferences: {} } })
    put.mockReset().mockResolvedValue({ data: {} })
    updateProfile.mockReset().mockResolvedValue({})
    getTechnologies.mockReset().mockResolvedValue([
      { slug: 'linux', name: 'Linux', scenario_count: 4 },
      { slug: 'empty', name: 'Empty', scenario_count: 0 },
    ])
    auth.state.user = { username: 'learner' }
  })
  afterEach(cleanup)

  it('saves name, level and interests, then opens the app', async () => {
    mount()
    fireEvent.change(await screen.findByLabelText('Display name'), { target: { value: ' Sam ' } })
    fireEvent.click(screen.getByRole('radio', { name: /Intermediate/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Linux' }))
    expect(screen.queryByRole('button', { name: 'Empty' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Save and continue' }))

    expect(await screen.findByText('the app')).toBeTruthy()
    expect(updateProfile).toHaveBeenCalledWith({ username: 'learner', first_name: 'Sam', last_name: '' })
    expect(saved()).toEqual({ experience: 'intermediate', interests: ['linux'] })
    expect(auth.state.user.first_name).toBe('Sam')
  })

  it('can be skipped, and records that so it is not asked again', async () => {
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Skip for now' }))
    expect(await screen.findByText('the app')).toBeTruthy()
    expect(saved()).toEqual({ experience: '', interests: [] })
    expect(updateProfile).not.toHaveBeenCalled()
  })

  it('stays on the form when saving fails', async () => {
    put.mockRejectedValue(new Error('500'))
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Save and continue' }))
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.queryByText('the app')).toBeNull()
  })

  it('does not ask a learner who already answered', async () => {
    get.mockResolvedValue({ data: { preferences: { [PREF_KEY]: { value: { experience: '', interests: [] } } } } })
    mount()
    expect(await screen.findByText('the app')).toBeTruthy()
    expect(screen.queryByText('Set up your profile')).toBeNull()
  })

  it('never blocks the app when the lookup fails', async () => {
    get.mockRejectedValue(new Error('503'))
    mount()
    await waitFor(() => expect(screen.getByText('the app')).toBeTruthy())
  })
})
