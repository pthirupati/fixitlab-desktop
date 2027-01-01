// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ServiceOperations from './ServiceOperations'
import { itsmApi } from '../api/itsm'

vi.mock('../api/itsm', () => ({ itsmApi: { getOperations: vi.fn(), drill: vi.fn() } }))

const data = {
  alerts: [{ ci: 'svc-db', name: 'Orders database', status: 'degraded', severity: 'warning', kind: 'symptom', summary: 'x', incident: 'INC1', lab: '' }],
  incidents: [], drills: [], targets: [{ id: 'db-prod-01', name: 'db-prod-01', kind: 'vm', status: 'up' }],
  service_levels: { services: [], window_hours: 1, resolution_compliance: null, resolved: 0, resolved_in_target: 0, open: 0, open_breached: 0 },
  assets: [], releases: [], improvements: [], suggestions: [],
}

describe('ServiceOperations', () => {
  beforeEach(() => {
    itsmApi.getOperations.mockResolvedValue({ data })
    itsmApi.drill.mockRejectedValue({ response: { data: { error: 'Refused.' } } })
  })

  it('says it is a simulation, runs a drill and shows why one was refused', async () => {
    render(<MemoryRouter><ServiceOperations /></MemoryRouter>)
    expect(await screen.findByTestId('simulation-note')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Item to break'), { target: { value: 'db-prod-01' } })
    fireEvent.click(screen.getByText('Fail it (simulated)'))
    await waitFor(() => expect(itsmApi.drill).toHaveBeenCalledWith('db-prod-01', 'down'))
    expect((await screen.findByRole('alert')).textContent).toBe('Refused.')
  })
})
