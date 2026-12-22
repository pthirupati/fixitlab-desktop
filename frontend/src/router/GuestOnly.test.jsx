// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'

// jsdom here has no usable localStorage (zustand persist needs it) — same shim as
// pages/Dashboard.loadError.test.jsx.
vi.hoisted(() => {
  const store = new Map()
  globalThis.localStorage = {
    getItem: (k) => (store.has(String(k)) ? store.get(String(k)) : null),
    setItem: (k, v) => { store.set(String(k), String(v)) },
    removeItem: (k) => { store.delete(String(k)) },
    clear: () => store.clear(),
  }
})

import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { GuestOnly } from './AppRouter'
import { useAuthStore } from '../store/authStore'

function setup(path = '/login') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/login" element={<GuestOnly><div>login form</div></GuestOnly>} />
        <Route path="/dashboard" element={<div>dashboard page</div>} />
        <Route path="/admin" element={<div>admin page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('GuestOnly (login/register for signed-out visitors)', () => {
  beforeEach(() => useAuthStore.getState().logout())
  afterEach(cleanup)

  it('shows the form to a signed-out visitor', () => {
    setup()
    expect(screen.getByText('login form')).toBeTruthy()
  })

  it('sends a signed-in user to the dashboard', () => {
    useAuthStore.getState().setAuth({ id: 1, is_staff: false }, 'a', 'r')
    setup()
    expect(screen.getByText('dashboard page')).toBeTruthy()
    expect(screen.queryByText('login form')).toBeNull()
  })

  it('sends a signed-in staff user to /admin', () => {
    useAuthStore.getState().setAuth({ id: 1, is_staff: true }, 'a', 'r')
    setup()
    expect(screen.getByText('admin page')).toBeTruthy()
  })

  it('does not yank the form away when auth flips WHILE mounted (login page navigates itself)', () => {
    setup()
    useAuthStore.getState().setAuth({ id: 1, is_staff: false }, 'a', 'r')
    expect(screen.getByText('login form')).toBeTruthy()
  })
})
