// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const api = vi.hoisted(() => ({
  getTechnologies: vi.fn(), getScenarios: vi.fn(), tutorials: vi.fn(), getContinue: vi.fn(),
  certs: vi.fn(), journeys: vi.fn(), next: vi.fn(), projects: vi.fn(), campaigns: vi.fn(),
  active: vi.fn(), progress: vi.fn(), prefs: vi.fn(), lessons: vi.fn(), tickets: vi.fn(),
}))

vi.mock('../api/scenarios', () => ({ scenarioApi: { getTechnologies: api.getTechnologies, getScenarios: api.getScenarios } }))
vi.mock('../api/tutorials', () => ({ tutorialApi: { list: api.tutorials, getContinue: api.getContinue, lessons: api.lessons } }))
vi.mock('../api/jira', () => ({ jiraApi: { getUserTickets: api.tickets } }))
// The card has its own test.
vi.mock('../desktop/NextLabCard', () => ({ default: () => null }))
vi.mock('../api/certifications', () => ({ certApi: { list: api.certs } }))
vi.mock('../api/journeys', () => ({ journeyApi: { list: api.journeys, getNext: api.next } }))
vi.mock('../api/projects', () => ({ projectApi: { list: api.projects } }))
vi.mock('../api/interviews', () => ({ interviewsApi: { listCampaigns: api.campaigns } }))
vi.mock('../api/labs', () => ({ labApi: { getActiveLabs: api.active, getProgress: api.progress } }))
vi.mock('../desktop/learnerProfile', () => ({
  LEVELS: [{ value: 'advanced', difficulty: 'hard' }],
  loadLearnerPrefs: api.prefs,
}))
vi.mock('../utils/tutorialProgress', () => ({ listLocalContinue: () => [] }))

import Home from './Home'

const mount = () => render(<MemoryRouter><Home /></MemoryRouter>)
const count = (key) => screen.getByTestId(`home-count-${key}`).textContent

describe('desktop Home page', () => {
  beforeEach(() => {
    api.getTechnologies.mockReset().mockResolvedValue([
      { slug: 'linux', name: 'Linux' }, { slug: 'docker', name: 'Docker' }, { slug: 'later', name: 'Later', coming_soon: true },
    ])
    api.getScenarios.mockReset().mockImplementation(async (f) => (f?.technology_slug
      ? { count: 1, results: [{ slug: 'fix-disk', title: 'Fix the full disk', difficulty: 'hard' }] }
      : { count: 37, results: [] }))
    api.tutorials.mockReset().mockResolvedValue({ tutorials: [{}, {}, {}] })
    api.getContinue.mockReset().mockResolvedValue([{ tutorial_slug: 'bash-101', tutorial_title: 'Bash 101', progress_pct: 40 }])
    api.certs.mockReset().mockResolvedValue({ tracks: [{}] })
    api.journeys.mockReset().mockResolvedValue([{}, {}])
    api.next.mockReset().mockResolvedValue({ journey: null, next_step: null })
    api.projects.mockReset().mockResolvedValue({ projects: [{}, {}, {}, {}] })
    api.campaigns.mockReset().mockResolvedValue({ campaigns: [] })
    api.active.mockReset().mockResolvedValue([
      { id: 's1', status: 'RUNNING', scenario_detail: { slug: 'nginx-down', title: 'Nginx is down' } },
    ])
    api.progress.mockReset().mockResolvedValue({
      recent_activity: [{ scenario_slug: 'nginx-down', scenario_title: 'Nginx is down' }, { scenario_slug: 'dns', scenario_title: 'Broken DNS' }],
      recommended_scenarios: [{ slug: 'starter', title: 'Starter lab', difficulty: 'easy', technology: 'Linux' }],
    })
    api.prefs.mockReset().mockResolvedValue({ experience: 'advanced', interests: ['docker'] })
    api.lessons.mockReset().mockResolvedValue([])
    api.tickets.mockReset().mockResolvedValue({ data: { open_tickets: [] } })
  })
  afterEach(cleanup)

  it('takes every count from the APIs', async () => {
    mount()
    await waitFor(() => expect(count('scenarios')).toBe('37 hands-on labs'))
    await waitFor(() => expect(count('technologies')).toBe('2 technologies'))
    expect(count('tutorials')).toBe('3 tutorials')
    expect(count('certifications')).toBe('1 tracks')
    expect(count('journeys')).toBe('2 guided paths')
    expect(count('projects')).toBe('4 projects')
    expect(count('interviews')).toBe('0 of your interviews')
  })

  it('says a count is unavailable instead of inventing one', async () => {
    api.certs.mockRejectedValue(new Error('500'))
    mount()
    await waitFor(() => expect(count('certifications')).toBe('Count unavailable'))
  })

  it('links back to the running lab, recent labs and tutorials without duplicates', async () => {
    mount()
    expect((await screen.findByRole('link', { name: /Nginx is down/ })).getAttribute('href')).toBe('/lab/s1')
    expect(screen.getAllByRole('link', { name: /Nginx is down/ })).toHaveLength(1)
    expect(screen.getByRole('link', { name: /Broken DNS/ }).getAttribute('href')).toBe('/scenarios/dns')
    expect(screen.getByRole('link', { name: /Bash 101/ }).getAttribute('href')).toBe('/tutorials/bash-101')
  })

  it('offers the paused lab, the next lesson and the open ticket', async () => {
    api.active.mockResolvedValue([{ id: 's2', status: 'RUNNING', paused: true, scenario_detail: { slug: 'x', title: 'Disk is full' } }])
    api.lessons.mockResolvedValue([{ slug: 'linux-permissions', title: 'Permissions', steps_passed: 2, steps_total: 5 }])
    api.tickets.mockResolvedValue({ data: { open_tickets: [{ issue_key: 'OPS-7', scenario: { title: 'Site is down' } }] } })
    mount()
    expect((await screen.findByRole('link', { name: /Disk is full.*Paused lab/ })).getAttribute('href')).toBe('/lab/s2')
    expect(screen.getByRole('link', { name: /Permissions/ }).getAttribute('href')).toBe('/tutorials/learn/linux-permissions')
    expect(screen.getByRole('link', { name: /OPS-7/ }).getAttribute('href')).toBe('/jira/OPS-7')
  })

  it('recommends unsolved labs for the chosen interest and level', async () => {
    mount()
    expect((await screen.findByRole('link', { name: /Fix the full disk/ })).getAttribute('href')).toBe('/scenarios/fix-disk')
    expect(api.getScenarios).toHaveBeenCalledWith({ technology_slug: 'docker', completed: '0', difficulty: 'hard' })
    expect(screen.queryByRole('link', { name: /Starter lab/ })).toBeNull()
  })

  it('falls back to the general suggestions when no interests are chosen', async () => {
    api.prefs.mockResolvedValue(null)
    mount()
    expect(await screen.findByRole('link', { name: /Starter lab/ })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Choose your interests' }).getAttribute('href')).toBe('/profile')
  })
})
