// @vitest-environment jsdom
// Route/control audit follow-up: placeholder-only inputs and filter selects
// had no accessible name. Each control must be reachable by its label.
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const never = () => new Promise(() => {})
vi.mock('../api/interviews', () => ({
  interviewsApi: {
    compareCandidates: vi.fn(() => Promise.resolve({ candidates: [] })),
    listInvitations: vi.fn(() => Promise.resolve({ invitations: [] })),
    listTemplates: vi.fn(() => Promise.resolve({ templates: [{ id: 't1', name: 'DevOps' }] })),
  },
}))
vi.mock('../api/admin', () => ({
  adminApi: {
    getJiraTickets: vi.fn(() => Promise.resolve({ tickets: [] })),
    getItsmTickets: vi.fn(() => Promise.resolve({ tickets: [] })),
    getItsmMeta: vi.fn(() => Promise.resolve({ states: [], ticket_types: [], teams: [] })),
    getAuditLogs: vi.fn(() => Promise.resolve({ logs: [], stats: [] })),
    getAnalytics: vi.fn(() => Promise.resolve({})),
    getUsers: vi.fn(() => Promise.resolve([])),
    getScenarios: vi.fn(() => Promise.resolve([])),
  },
}))
vi.mock('../api/org', () => ({
  orgApi: {
    list: vi.fn(() => Promise.resolve({ organizations: [], can_create_team: true })),
    get: vi.fn(() => never()), getAnalytics: vi.fn(() => never()),
  },
}))
vi.mock('../api/subscriptions', () => ({ subscriptionApi: {} }))
vi.mock('../api/client', () => ({ default: { post: vi.fn(), get: vi.fn() } }))
vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))
vi.mock('../hooks/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn(), ConfirmPortal: () => null }) }))
vi.mock('../components/JiraTicketLink', () => ({ default: () => null }))

const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>)
afterEach(() => cleanup())

describe('named form controls', () => {
  it('RecruiterCompare invitation form', async () => {
    const { default: C } = await import('./interviews/RecruiterCompare')
    wrap(<C />)
    expect(await screen.findByLabelText('Candidate email')).toBeTruthy()
    expect(screen.getByLabelText('Role title')).toBeTruthy()
    expect(screen.getByRole('combobox', { name: 'Interview template' })).toBeTruthy()
    expect(screen.getByRole('combobox', { name: 'Interview mode' })).toBeTruthy()
    expect(screen.getByLabelText('Message to the candidate')).toBeTruthy()
  })

  it('Team create-team form', async () => {
    const { default: C } = await import('./Team')
    wrap(<C />)
    expect(await screen.findByRole('textbox', { name: 'Team name' })).toBeTruthy()
  })

  it('AdminItsm filters', async () => {
    const { default: C } = await import('./admin/AdminItsm')
    wrap(<C />)
    for (const n of ['Filter by status', 'Filter by state', 'Filter by ticket type', 'Filter by team'])
      expect(await screen.findByRole('combobox', { name: n })).toBeTruthy()
  })

  it('AdminJira filter', async () => {
    const { default: C } = await import('./admin/AdminJira')
    wrap(<C />)
    expect(await screen.findByRole('combobox', { name: 'Filter tickets by status' })).toBeTruthy()
  })

  it('AdminAuditLogs filters', async () => {
    const { default: C } = await import('./admin/AdminAuditLogs')
    wrap(<C />)
    expect(await screen.findByRole('combobox', { name: 'Time range' })).toBeTruthy()
    expect(screen.getByRole('combobox', { name: 'Filter by action' })).toBeTruthy()
  })

  it('AdminAnalytics range', async () => {
    const { default: C } = await import('./admin/AdminAnalytics')
    wrap(<C />)
    expect(await screen.findByRole('combobox', { name: 'Time range' })).toBeTruthy()
  })

  it('VmwareLoginGate fields resolve through their visible labels', async () => {
    const { default: C } = await import('../components/vmware/VmwareLoginGate')
    wrap(<C onAuthenticated={() => {}} />)
    expect(screen.getByLabelText('Username')).toBeTruthy()
    expect(screen.getByLabelText('Password')).toBeTruthy()
    expect(screen.getByLabelText(/Role \(RBAC\)/)).toBeTruthy()
  })
})
