// @vitest-environment jsdom
// Regression: every start failure toasted "Could not start project. Please log in.",
// including the 403 subscription_required a signed-in free user gets.
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'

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

const toastError = vi.fn()
vi.mock('react-hot-toast', () => ({ default: { error: (...a) => toastError(...a), success: vi.fn() } }))
const get = vi.fn()
const start = vi.fn()
vi.mock('../../api/projects', () => ({ projectApi: { get: (...a) => get(...a), start: (...a) => start(...a) } }))
vi.mock('../../store/authStore', () => ({ useAuthStore: (sel) => sel({ isAuthenticated: true }) }))

import ProjectDetail from './ProjectDetail'

const PROJECT = { id: 5, slug: 'p', title: 'First Server', description: 'd', has_lab: true, tasks: [], technology: { slug: 'linux', name: 'Linux' } }
afterEach(() => { cleanup(); toastError.mockReset(); get.mockReset(); start.mockReset() })

async function clickStart() {
  get.mockResolvedValue(PROJECT)
  render(<MemoryRouter initialEntries={['/projects/p']}><Routes><Route path="/projects/:slug" element={<ProjectDetail />} /></Routes></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /Start project lab/ }))
}

describe('ProjectDetail start failures', () => {
  it('shows the server subscription message on 403 (not "Please log in")', async () => {
    start.mockRejectedValue({ response: { status: 403, data: { error: 'An active subscription for this technology is required to start the project.' } } })
    await clickStart()
    await waitFor(() => expect(toastError).toHaveBeenCalledWith('An active subscription for this technology is required to start the project.'))
  })
  it('asks to log in again only on 401', async () => {
    start.mockRejectedValue({ response: { status: 401 } })
    await clickStart()
    await waitFor(() => expect(toastError).toHaveBeenCalledWith(expect.stringMatching(/log in again/i)))
  })
  it('uses a neutral message for anything else', async () => {
    start.mockRejectedValue(new Error('boom'))
    await clickStart()
    await waitFor(() => expect(toastError).toHaveBeenCalledWith(expect.stringMatching(/try again/i)))
  })
})
