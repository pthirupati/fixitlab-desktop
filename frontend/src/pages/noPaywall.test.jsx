// @vitest-environment jsdom
// Desktop regression: no free/paid concept may render on the catalog pages,
// even when the API still carries legacy is_free / is_accessible fields.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

vi.hoisted(() => {
  globalThis.IntersectionObserver = globalThis.IntersectionObserver || class {
    observe() {} unobserve() {} disconnect() {} takeRecords() { return [] }
  }
  globalThis.matchMedia = globalThis.matchMedia || (() => ({
    matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
  }))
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
import { MemoryRouter, Route, Routes } from 'react-router-dom'

const scenario = (id, extra = {}) => ({
  id, slug: `lab-${id}`, title: `Lab ${id}`, description: 'desc', difficulty: 'easy',
  scenario_type: 'fix', category: 'Basics', is_free: id % 2 === 0, is_accessible: true,
  objectives: ['o'], tags: [], max_score: 100, technology: { id: 1, name: 'Linux', slug: 'linux' },
  technology_name: 'Linux', ...extra,
})
const list = [scenario(1), scenario(2), scenario(3, { is_accessible: false })]

vi.mock('../api/scenarios', () => ({
  scenarioApi: {
    getScenarios: vi.fn(async () => ({ results: list, count: list.length })),
    getTags: vi.fn(async () => []),
    toggleBookmark: vi.fn(),
    getScenarioDetail: vi.fn(async () => scenario(2)),
    getTechnologyDetail: vi.fn(async () => ({
      technology: { id: 1, name: 'Linux', slug: 'linux', is_free: true, learning_path: [] },
      projects: [], cert_tracks: [],
      summary: { total: 3, practice_total: 0, completed: 0, average: 0, modules: [{ name: 'Basics', total: 3, done: 0, level: 'Beginner' }],
        skills: ['Basics'], steps: [], next_lab: list[0] },
    })),
    getTechnologyLabs: vi.fn(async () => ({
      results: list, count: 3, page: 1, page_size: 50, categories: ['Basics'], difficulties: ['easy'],
      totals: { all: 3, scored: 3, practice: 0 },
    })),
  },
}))
vi.mock('../api/tutorials', () => ({ tutorialApi: { list: vi.fn(async () => ({ tutorials: [] })) } }))
vi.mock('../api/labs', () => ({ labApi: { startLab: vi.fn(), getActiveSessions: vi.fn(async () => []) } }))
vi.mock('../api/ratings', () => ({ ratingsApi: { getRatings: vi.fn(async () => ({ recent_reviews: [] })), submitRating: vi.fn() } }))
vi.mock('../api/jira', () => ({ jiraApi: { ensureScenarioTicket: vi.fn(async () => ({ data: {} })) } }))
vi.mock('../store/authStore', () => ({ useAuthStore: () => ({ isAuthenticated: false }) }))
vi.mock('../store/dataStore', () => ({
  useDataStore: (sel) => sel({ getTechnologies: vi.fn(async () => []) }),
}))
vi.mock('react-hot-toast', () => ({ default: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }) }))
vi.mock('../hooks/usePageTitle', () => ({ usePageTitle: () => {} }))
vi.mock('../hooks/useScrollHideToolbar', () => ({ useScrollHideToolbar: () => ({}) }))
vi.mock('../hooks/useStructuredData', () => ({
  useStructuredData: () => {}, scenarioCourseSchema: () => null, breadcrumbSchema: () => null,
}))
vi.mock('../components/engagement', () => ({ ScenarioStatsChip: () => null }))

import Scenarios from './Scenarios'
import ScenarioDetail from './ScenarioDetail'
import TechnologyDetail from './TechnologyDetail'

const FORBIDDEN = /premium|upgrade|subscribe|subscription|free plan|free only|paid only|\bfree\b|start free/i

async function renderAt(path, route, el) {
  const { container } = render(
    <MemoryRouter initialEntries={[path]}>
      <Routes><Route path={route} element={el} /></Routes>
    </MemoryRouter>,
  )
  return container
}

describe('desktop has no free/paid UI', () => {
  beforeEach(() => cleanup())
  afterEach(() => cleanup())

  it('Scenarios', async () => {
    const c = await renderAt('/scenarios', '/scenarios', <Scenarios />)
    await waitFor(() => expect(screen.getAllByText('Lab 1').length).toBeGreaterThan(0))
    expect(c.textContent).not.toMatch(FORBIDDEN)
    expect(c.querySelector('[title="Subscription required"]')).toBeNull()
  })

  it('ScenarioDetail', async () => {
    const c = await renderAt('/scenarios/lab-2', '/scenarios/:slug', <ScenarioDetail />)
    await waitFor(() => expect(screen.getAllByText('Lab 2').length).toBeGreaterThan(0))
    expect(c.textContent).not.toMatch(FORBIDDEN)
  })

  it('TechnologyDetail', async () => {
    const c = await renderAt('/technologies/linux', '/technologies/:slug', <TechnologyDetail />)
    await waitFor(() => expect(screen.getAllByText('Lab 1').length).toBeGreaterThan(0), { timeout: 10000 })
    expect(c.textContent).not.toMatch(FORBIDDEN)
  })
})
