// @vitest-environment jsdom
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import GrafanaAdministrationPanel from './GrafanaAdministrationPanel'

describe('Grafana administration sample rows', () => {
  it('are labelled as sample data only when the lab supplies none', () => {
    const { rerender } = render(<GrafanaAdministrationPanel admin={{}} />)
    expect(screen.getByRole('note').textContent).toMatch(/Sample data/)
    rerender(<GrafanaAdministrationPanel admin={{ users: [{ login: 'a', name: 'A', email: 'a@lab', role: 'Admin' }] }} />)
    expect(screen.queryByRole('note')).toBeNull()
  })
})
