// Regression: the Dashboard ticket rows nested JiraTicketLink's <a> inside the scenario <Link>
// (<a> in <a> — invalid HTML, React validateDOMNesting warning, ambiguous click target).
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

// OnboardingChecklist reads localStorage during render, and jsdom 29 does not
// provide it here without --localstorage-file (same workaround as
// CodeEditor.docSwap.test.jsx).
vi.hoisted(() => {
  const store = new Map()
  // jsdom's storage is a getter; make it replaceable.
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, writable: true, value: undefined })
  globalThis.localStorage = {
    getItem: (k) => (store.has(String(k)) ? store.get(String(k)) : null),
    setItem: (k, v) => { store.set(String(k), String(v)) },
    removeItem: (k) => { store.delete(String(k)) },
    clear: () => store.clear(),
  }
})

import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const getProgress = vi.fn()
const getAchievements = vi.fn()
const getActiveLabs = vi.fn()
const getMySubscriptions = vi.fn()
const getUserTickets = vi.fn()
const getBookmarks = vi.fn()
const apiGet = vi.fn()
const getEntitlement = vi.fn()
const getMyAnalytics = vi.fn()
const tutorialList = vi.fn()
const tutorialContinue = vi.fn()
const getNextJourney = vi.fn()

vi.mock('../api/labs', () => ({
  labApi: {
    getProgress: (...a) => getProgress(...a),
    getAchievements: (...a) => getAchievements(...a),
    getActiveLabs: (...a) => getActiveLabs(...a),
  },
}))
vi.mock('../api/scenarios', () => ({
  scenarioApi: { getBookmarks: (...a) => getBookmarks(...a) },
}))
vi.mock('../api/client', () => ({ default: { get: (...a) => apiGet(...a) } }))
vi.mock('../api/subscriptions', () => ({
  subscriptionApi: {
    getMySubscriptions: (...a) => getMySubscriptions(...a),
    cancelSubscription: vi.fn(),
  },
}))
vi.mock('../api/jira', () => ({
  jiraApi: { getUserTickets: (...a) => getUserTickets(...a) },
}))
vi.mock('../api/interviews', () => ({
  interviewsApi: {
    getEntitlement: (...a) => getEntitlement(...a),
    getMyAnalytics: (...a) => getMyAnalytics(...a),
  },
}))
vi.mock('../api/tutorials', () => ({
  tutorialApi: {
    list: (...a) => tutorialList(...a),
    getContinue: (...a) => tutorialContinue(...a),
  },
}))
vi.mock('../api/journeys', () => ({
  journeyApi: { getNext: (...a) => getNextJourney(...a) },
}))
vi.mock('../store/authStore', () => ({
  useAuthStore: () => ({ user: { username: 'alice' }, isAuthenticated: true }),
}))
vi.mock('../utils/tutorialProgress', () => ({
  listLocalContinue: () => [],
  progressPct: () => 0,
}))
// Heavy/irrelevant children — this suite is about fetch failure, not chrome.
vi.mock('../components/OnboardingTour', () => ({ default: () => null }))
vi.mock('../components/ActivityHeatmap', () => ({ default: () => null }))
vi.mock('../components/certifications/CertDashboardPanel', () => ({ default: () => null }))
vi.mock('../components/engagement', () => ({
  DailyChallengeCard: () => null, StreakWidget: () => null, XpLevelCard: () => null,
}))

import Dashboard from './Dashboard'

const renderDash = () => render(<MemoryRouter><Dashboard /></MemoryRouter>)

const PROGRESS = {
  summary: { completed: 3, total_attempts: 5, average_score: 80, completion_rate: 60 },
  technology_progress: {},
  difficulty_progress: {},
  recent_activity: [],
  recommended_scenarios: [],
}


describe('Dashboard incident-ticket rows', () => {
  beforeEach(() => {
    cleanup()
    localStorage.setItem('onboarding_dismissed', '1')
    getProgress.mockReset().mockResolvedValue(PROGRESS)
    getAchievements.mockReset().mockResolvedValue([])
    getActiveLabs.mockReset().mockResolvedValue([])
    getMySubscriptions.mockReset().mockResolvedValue({ subscriptions: [] })
    getBookmarks.mockReset().mockResolvedValue([])
    apiGet.mockReset().mockResolvedValue({ data: { notifications: [] } })
    getEntitlement.mockReset().mockResolvedValue({ platform_enabled: false })
    getMyAnalytics.mockReset().mockResolvedValue(null)
    tutorialList.mockReset().mockResolvedValue({ tutorials: [] })
    tutorialContinue.mockReset().mockResolvedValue([])
    getNextJourney.mockReset().mockResolvedValue({ journey: null, next_step: null })
    getUserTickets.mockReset().mockResolvedValue({ data: { tickets: [
      { issue_key: 'FIX-7', is_closed: false, run_count: 1, jira_status: 'Open', scenario: { slug: 'broken-nginx', title: 'Broken Nginx' } },
      { issue_key: 'FIX-3', is_closed: true, run_count: 2, jira_status: 'Done', scenario: { slug: 'dns-down', title: 'DNS Down' } },
    ] } })
  })
  afterEach(() => cleanup())

  it('renders the scenario link and the ticket link as siblings, never nested', async () => {
    const err = vi.spyOn(console, 'error').mockImplementation(() => {})
    const { container } = renderDash()
    await waitFor(() => expect(screen.getByText('FIX-7')).toBeTruthy())
    expect(screen.getByText('FIX-3')).toBeTruthy()
    expect(container.querySelectorAll('a a')).toHaveLength(0)
    expect(screen.getByText('Broken Nginx').closest('a').getAttribute('href')).toBe('/scenarios/broken-nginx')
    expect(screen.getByText('FIX-7').closest('a').getAttribute('href')).toBe('/jira/FIX-7')
    expect(err.mock.calls.some((c) => String(c[0]).includes('validateDOMNesting'))).toBe(false)
    err.mockRestore()
  })
})
