// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../api', () => ({
  desktopApi: {
    status: vi.fn(() => Promise.resolve({ version: '9.9.9' })),
    diagnostics: vi.fn(() => Promise.resolve({ version: '9.9.9', os: 'TestOS 1', lab_runtime: 'simulation', recent_errors: ['ERROR boom'] })),
    exportBackup: vi.fn(), restoreBackup: vi.fn(() => Promise.resolve({ scenarios: 2, tutorials: 0, achievements: 0, bookmarks: 1, notes: 0, lab_sessions: 4, interviews: 1, certificates: 1, skipped: 3 })),
  },
  errMsg: (e) => e?.message,
}))
vi.mock('../ConnectionBadge', () => ({ useConnectivity: () => ({ online: false }) }))

import About from './About'
import Support from './Support'
import Faq from './Faq'
import Terms from './Terms'
import Privacy from './Privacy'
import BackupSection from '../BackupSection'
import SupportHint from '../SupportHint'
import SimErrorBoundary from '../../components/SimErrorBoundary'
import ErrorBoundary from '../../components/ErrorBoundary'
import { SUPPORT_EMAIL, GENERAL_EMAIL, PRIVACY_EMAIL } from '../support'

const show = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>)
const mailtos = () => [...document.querySelectorAll('a[href^="mailto:"]')]
const writeText = vi.fn(() => Promise.resolve())

beforeEach(() => { Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true }) })
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('information pages', () => {
  it('About names the founder and shows the running version', async () => {
    show(<About />)
    expect(screen.getByText('Thirupathi P.')).toBeTruthy()
    expect(screen.getByText('Founder & Lead Engineer')).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId('about-version').textContent).toBe('9.9.9'))
  })

  it.each([['FAQ', Faq], ['Terms of use', Terms], ['Privacy', Privacy]])('%s renders', (title, Page) => {
    show(<Page />)
    expect(screen.getByRole('heading', { level: 1, name: title })).toBeTruthy()
  })

  it('Support lists the support and general addresses and copies diagnostic info', async () => {
    show(<Support />)
    for (const address of [SUPPORT_EMAIL, GENERAL_EMAIL, PRIVACY_EMAIL]) expect(screen.getByText(address)).toBeTruthy()
    await waitFor(() => expect(screen.getByText('Email support').getAttribute('href')).toContain('9.9.9'))
    expect(screen.getByText('Email support').getAttribute('href')).toMatch(new RegExp(`^mailto:${SUPPORT_EMAIL}\\?subject=`))
    mailtos().forEach((a) => expect(a.getAttribute('target')).toBe('_blank'))
    fireEvent.click(screen.getByText('Copy diagnostic info'))
    await waitFor(() => expect(writeText).toHaveBeenCalled())
    const copied = writeText.mock.calls[0][0]
    for (const part of ['9.9.9', 'TestOS 1', 'simulation', 'offline', 'ERROR boom']) expect(copied).toContain(part)
    expect(screen.getByLabelText('Diagnostic info').value).toBe(copied)
  })
})

describe('backup', () => {
  it('reports what was restored and refuses a file that is not JSON', async () => {
    show(<BackupSection />)
    const pick = (text) => fireEvent.change(screen.getByLabelText('Backup file'), { target: { files: [{ text: () => Promise.resolve(text) }] } })
    pick('{}')
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Restored 2 labs'))
    expect(screen.getByRole('status').textContent).toContain('3 items')
    pick('not json')
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('not a FixItLab backup'))
  })
})

describe('error screens', () => {
  const Boom = () => { throw new Error('boom') }
  it.each([['lab', SimErrorBoundary], ['app', ErrorBoundary]])('the %s error screen offers support email', (_, Boundary) => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    show(<Boundary><Boom /></Boundary>)
    expect(screen.getByText(SUPPORT_EMAIL).getAttribute('href')).toContain(`mailto:${SUPPORT_EMAIL}`)
  })

  it('the hint links to the Support page', () => {
    show(<SupportHint context="x" />)
    expect(screen.getByText('Support').getAttribute('href')).toBe('/support')
  })
})
