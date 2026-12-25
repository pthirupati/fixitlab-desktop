// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, renderHook } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const api = vi.hoisted(() => ({
  getUiState: vi.fn(), saveUiState: vi.fn(), workspaces: vi.fn(), createWorkspace: vi.fn(), updateWorkspace: vi.fn(),
  deleteWorkspace: vi.fn(), openWorkspace: vi.fn(), exportLab: vi.fn(), history: vi.fn(), prefs: vi.fn(), options: vi.fn(),
  tutorials: vi.fn(), projects: vi.fn(),
}))
vi.mock('./api', () => ({ desktopApi: api, errMsg: (e) => e?.message }))
vi.mock('../api/auth', () => ({ authApi: { getLabHistory: api.history } }))
vi.mock('./learnerProfile', () => ({ loadLearnerPrefs: api.prefs, loadInterestOptions: api.options }))
vi.mock('../api/tutorials', () => ({ tutorialApi: { list: api.tutorials } }))
vi.mock('../api/projects', () => ({ projectApi: { list: api.projects } }))

import { restoreUiState, snapshot, startUiSync, REV_KEY } from './uiState'
import Workspaces from './pages/Workspaces'
import InterestsStrip from './InterestsStrip'
import GpuAcademyCard from './GpuAcademyCard'
import RuntimeBadge, { labRuntime } from './RuntimeBadge'
import LabTopology from './LabTopology'
import { useSearchExtras } from './searchExtras'
import { interestsFirst } from './useInterests'
import { MAIL_REQUESTS, requestMailto } from './support'

const show = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>)
const memoryStorage = () => {
  const store = new Map()
  return {
    get length() { return store.size },
    key: (i) => [...store.keys()][i] ?? null,
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  }
}
beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset())
  vi.stubGlobal('localStorage', memoryStorage())
  Object.defineProperty(window, 'localStorage', { value: globalThis.localStorage, configurable: true })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('preferences survive a change of port', () => {
  it('restores the engine copy into an empty window and never mirrors sign-in data', async () => {
    api.getUiState.mockResolvedValue({ rev: 3, values: { 'fixitlab-theme': 'light', 'fixitlab-auth': 'x' } })
    expect(await restoreUiState()).toBe(true)
    expect(localStorage.getItem('fixitlab-theme')).toBe('light')
    expect(localStorage.getItem('fixitlab-auth')).toBeNull()
    expect(localStorage.getItem(REV_KEY)).toBe('3')
    expect(await restoreUiState()).toBe(false) // already up to date: no reload loop
  })

  it('saves changes and remembers the revision', async () => {
    localStorage.setItem('panel', '400')
    localStorage.setItem('access_token', 'secret')
    localStorage.setItem('sim-scratch', 'x'.repeat(200_000))
    expect(snapshot()).toEqual({ panel: '400' })
    api.saveUiState.mockResolvedValue({ rev: 7 })
    const stop = new AbortController()
    const push = startUiSync(stop.signal, localStorage, 1e9)
    await push()
    await push()
    expect(api.saveUiState).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(REV_KEY)).toBe('7')
    stop.abort()
  })

  it('does not block the start when the engine cannot be asked', async () => {
    api.getUiState.mockRejectedValue(new Error('down'))
    expect(await restoreUiState()).toBe(false)
  })
})

describe('workspaces page', () => {
  const ws = { id: 'w-1', name: 'Homework', notes: '', path: '/data/workspaces/w-1', files: [] }

  it('creates a workspace, copies a lab into it and confirms before deleting', async () => {
    api.workspaces.mockResolvedValue({ workspaces: [ws] })
    api.history.mockResolvedValue({ history: [{ id: 's1', scenario: 'Disk full', started_at: '2026-12-25T10:00:00Z' }] })
    api.exportLab.mockResolvedValue({ folder: 'disk-full-1', files: 3, skipped: 0 })
    show(<Workspaces />)
    fireEvent.change(await screen.findByLabelText('Lab to copy into this workspace'), { target: { value: 's1' } })
    await waitFor(() => expect(screen.getByRole('option', { name: /Disk full/ })).toBeTruthy())
    fireEvent.change(screen.getByLabelText('Lab to copy into this workspace'), { target: { value: 's1' } })
    fireEvent.click(screen.getByText('Copy lab files here'))
    expect(await screen.findByText('Copied 3 files into disk-full-1.')).toBeTruthy()
    expect(api.exportLab).toHaveBeenCalledWith('w-1', 's1')

    api.createWorkspace.mockResolvedValue({})
    fireEvent.change(screen.getByLabelText('New workspace name'), { target: { value: 'Next' } })
    fireEvent.click(screen.getByText('Create workspace'))
    await waitFor(() => expect(api.createWorkspace).toHaveBeenCalledWith('Next'))

    fireEvent.click(screen.getByLabelText('Delete Homework'))
    expect(api.deleteWorkspace).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(api.deleteWorkspace).toHaveBeenCalledWith('w-1'))
  })

  it('says so when the list cannot be loaded', async () => {
    api.workspaces.mockRejectedValue(new Error('engine busy'))
    api.history.mockResolvedValue({ history: [] })
    show(<Workspaces />)
    expect((await screen.findByRole('alert')).textContent).toBe('engine busy')
  })
})

describe('interests, links and labels', () => {
  it('lists the chosen technologies and sorts them first', async () => {
    api.prefs.mockResolvedValue({ interests: ['docker'] })
    api.options.mockResolvedValue([{ slug: 'docker', name: 'Docker' }])
    show(<InterestsStrip />)
    expect((await screen.findByRole('link', { name: 'Docker' })).getAttribute('href')).toBe('/technologies/docker')
    expect(interestsFirst(['a', 'b', 'c'], (x) => x === 'c')).toEqual(['c', 'a', 'b'])
  })

  it('opens GPU Academy outside the app and says it needs internet', () => {
    show(<GpuAcademyCard />)
    const link = screen.getByRole('link', { name: /Open GPU Academy/ })
    expect(link.getAttribute('href')).toBe('https://ai-learning-pink-five.vercel.app/index.html')
    expect(link.getAttribute('target')).toBe('_blank')
    expect(screen.getByText(/needs internet/)).toBeTruthy()
  })

  it('tells simulated, container and code labs apart', () => {
    expect(labRuntime({ session: { provider: 'simulation' }, scenario: {} })).toBe('simulated')
    expect(labRuntime({ session: { provider: 'docker', container_id: 'sim-1' }, scenario: {} })).toBe('simulated')
    expect(labRuntime({ session: { provider: 'docker', container_id: '9f2c' }, scenario: {} })).toBe('container')
    expect(labRuntime({ session: {}, scenario: { coding_mode: true } })).toBe('code')
    show(<RuntimeBadge kind="container" />)
    expect(screen.getByTestId('runtime-badge').textContent).toMatch(/^Local container/)
  })

  it('draws a topology only for multi-server labs', () => {
    const { container } = show(<LabTopology hosts={[{ name: 'one' }]} />)
    expect(container.querySelector('svg')).toBeNull()
    show(<LabTopology hosts={[{ name: 'primary', ip: '10.0.0.10' }, { name: 'web1', ip: '10.0.0.11' }]} />)
    expect(screen.getByRole('img').getAttribute('aria-label')).toContain('web1 at 10.0.0.11')
  })

  it('finds tutorials and projects from the header search', async () => {
    api.tutorials.mockResolvedValue({ tutorials: [{ slug: 'bash-1', title: 'Bash basics', topic: 'Linux' }] })
    api.projects.mockResolvedValue({ projects: [{ slug: 'p1', title: 'Linux web farm' }] })
    const { result } = renderHook(() => useSearchExtras('linux'))
    await waitFor(() => expect(result.current.map((r) => r.to)).toEqual(['/tutorials/bash-1', '/projects/p1']))
  })

  it('has a filled-in email for a problem, a bug, a feature and feedback', () => {
    expect(MAIL_REQUESTS.map((r) => r.key)).toEqual(['problem', 'bug', 'feature', 'feedback'])
    for (const request of MAIL_REQUESTS) {
      const url = new URL(requestMailto(request, '1.2.3'))
      expect(url.pathname).toBe(['problem', 'bug'].includes(request.key)
        ? 'fixitlab.techsupport@gmail.com' : 'fixitlab.admin@gmail.com')
      expect(url.searchParams.get('subject')).toContain(request.topic)
      expect([...url.searchParams.keys()]).toEqual(['subject', 'body']) // all the shell allows
    }
  })
})
