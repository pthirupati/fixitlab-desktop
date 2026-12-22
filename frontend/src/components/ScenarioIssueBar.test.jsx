// @vitest-environment jsdom
// Regression: when the ticket request failed (403 for a lab you may run via a free
// cert track, or a 5xx) the bar kept saying "Loading incident details…" forever.
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import ScenarioIssueBar from './ScenarioIssueBar'

afterEach(cleanup)
const scenario = { is_accessible: true, technology: { name: 'Linux Administration' } }
const bar = (props) => render(<MemoryRouter><ScenarioIssueBar scenario={scenario} isAuthenticated {...props} /></MemoryRouter>)

describe('ScenarioIssueBar load states', () => {
  it('shows loading only while the request is in flight', () => {
    bar({ jiraStatus: 'loading' })
    expect(screen.getByText(/Loading incident details/)).toBeTruthy()
  })
  it('replaces the spinner copy with an unavailable note on 403', () => {
    bar({ jiraStatus: 'denied' })
    expect(screen.queryByText(/Loading incident details/)).toBeNull()
    expect(screen.getByTestId('issue-bar-denied').textContent).toMatch(/not available/)
    expect(screen.queryByRole('link', { name: /subscription/i })).toBeNull()
  })
  it('shows a failure note on a non-403 error', () => {
    bar({ jiraStatus: 'error' })
    expect(screen.queryByText(/Loading incident details/)).toBeNull()
    expect(screen.getByTestId('issue-bar-error')).toBeTruthy()
  })
})
