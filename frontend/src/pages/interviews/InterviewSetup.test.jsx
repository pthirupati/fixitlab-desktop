import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import InterviewSetup, { stepErrors } from './InterviewSetup'
import { interviewsApi } from '../../api/interviews'

vi.mock('../../api/interviews', () => ({
  interviewsApi: {
    getVoices: vi.fn(() => Promise.resolve({ voices: [] })),
    getProfile: vi.fn(() => Promise.resolve(null)),
    updateProfile: vi.fn(() => Promise.resolve({})),
    scoreResume: vi.fn(), createCampaign: vi.fn(),
  },
}))
vi.mock('../../hooks/useFetch', () => ({ useFetch: () => ({ data: [] }) }))

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('interview setup validation', () => {
  it('checks each step with its own rules', () => {
    expect(stepErrors(0, {}, { name: 'cv.exe', size: 10 }).resume).toMatch(/PDF/)
    expect(stepErrors(0, {}, { name: 'cv.pdf', size: 6e6 }).resume).toMatch(/5 MB/)
    expect(stepErrors(0, {}, null)).toEqual({})
    const bad = stepErrors(1, { target_role: ' ', years_experience: 99, current_package_lpa: 'lots', notice_period_days: '-3' })
    expect(Object.keys(bad)).toEqual(['target_role', 'years_experience', 'current_package_lpa', 'notice_period_days'])
    expect(stepErrors(1, { target_role: 'SRE', years_experience: 3, current_package_lpa: '24.5', notice_period_days: '30' })).toEqual({})
  })

  it('does not leave the career step until it is filled in', async () => {
    render(<MemoryRouter><InterviewSetup /></MemoryRouter>)
    fireEvent.click(screen.getByText('Next'))
    const role = await screen.findByPlaceholderText('e.g. Senior DevOps Engineer')
    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByRole('alert').textContent).toMatch(/target role/)
    expect(screen.queryByText('Choose interview length')).toBeNull()
    fireEvent.change(role, { target: { value: 'SRE' } })
    fireEvent.click(screen.getByText('Next'))
    await waitFor(() => expect(screen.getByText('Choose interview length')).toBeTruthy())
    expect(interviewsApi.createCampaign).not.toHaveBeenCalled()
  })
})

describe('interview round styles', () => {
  it('sends the chosen style of each round', async () => {
    interviewsApi.createCampaign.mockResolvedValue({ id: 'c1' })
    render(<MemoryRouter><InterviewSetup /></MemoryRouter>)
    fireEvent.click(screen.getByText('Next'))
    fireEvent.change(await screen.findByPlaceholderText('e.g. Senior DevOps Engineer'), { target: { value: 'SRE' } })
    fireEvent.click(screen.getByText('Next'))
    fireEvent.change(await screen.findByLabelText('Style of round 2'), { target: { value: 'decomposition' } })
    fireEvent.click(screen.getByText('Create interview'))
    await waitFor(() => expect(interviewsApi.createCampaign).toHaveBeenCalled())
    expect(interviewsApi.createCampaign.mock.calls[0][0].round_kinds).toEqual(['', 'decomposition', ''])
  })
})
