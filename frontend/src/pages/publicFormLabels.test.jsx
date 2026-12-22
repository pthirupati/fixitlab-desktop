// @vitest-environment jsdom
// Regression: public forms rendered <label> text without a htmlFor/id link, and
// the search boxes had only a placeholder — unlabeled to assistive tech.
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
vi.mock('../api/client', () => ({
  default: { get: vi.fn(() => new Promise(() => {})), post: vi.fn(() => new Promise(() => {})) },
}))

import Contact from './Contact'
import ContactSales from './ContactSales'
import CertificateVerify from './CertificateVerify'
import FAQ from './FAQ'

afterEach(cleanup)
const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>)

describe('public forms expose programmatic labels', () => {
  it('Contact: name, email, subject, message', () => {
    wrap(<Contact />)
    for (const l of ['Name', 'Email', 'Subject', 'Message']) expect(screen.getByLabelText(l)).toBeTruthy()
  })

  it('ContactSales: required fields', () => {
    wrap(<ContactSales />)
    for (const l of [/Full name/, /Organization name/, /Work email/, 'Team size']) expect(screen.getByLabelText(l)).toBeTruthy()
  })

  it('CertificateVerify: certificate id', () => {
    wrap(<CertificateVerify />)
    expect(screen.getByLabelText('Certificate ID')).toBeTruthy()
  })

  it('FAQ: search box', () => {
    wrap(<FAQ />)
    expect(screen.getByLabelText('Search questions')).toBeTruthy()
  })
})
