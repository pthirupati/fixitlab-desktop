// @vitest-environment jsdom
// Regression: the auth forms rendered <label> text with no htmlFor/id link, so
// screen readers announced the fields as unlabeled edit boxes (found by the
// route/control audit: inputsNoLabel on /login, /register, /forgot-password,
// /reset-password).
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.hoisted(() => {
  const store = new Map()
  globalThis.localStorage = {
    getItem: (k) => (store.has(String(k)) ? store.get(String(k)) : null),
    setItem: (k, v) => { store.set(String(k), String(v)) },
    removeItem: (k) => { store.delete(String(k)) },
    clear: () => store.clear(),
  }
})

import Login from './Login'
import Register from './Register'
import ForgotPassword from './ForgotPassword'
import ResetPassword from './ResetPassword'

afterEach(cleanup)
const wrap = (ui, path = '/') => render(<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>)

describe('auth forms expose programmatic labels', () => {
  it('Login: email + password', () => {
    wrap(<Login />, '/login')
    expect(screen.getByLabelText('Email').getAttribute('type')).toBe('email')
    expect(screen.getByLabelText('Password').getAttribute('type')).toBe('password')
  })

  it('Register step 1: email', () => {
    wrap(<Register />, '/register')
    expect(screen.getByLabelText('Email Address').getAttribute('type')).toBe('email')
  })

  it('ForgotPassword: email', () => {
    wrap(<ForgotPassword />, '/forgot-password')
    expect(screen.getByLabelText('Email Address').getAttribute('type')).toBe('email')
  })

  it('ResetPassword: new + confirm password', () => {
    wrap(<ResetPassword />, '/reset-password?token=t')
    expect(screen.getByLabelText('New Password')).toBeTruthy()
    expect(screen.getByLabelText('Confirm Password')).toBeTruthy()
  })
})
