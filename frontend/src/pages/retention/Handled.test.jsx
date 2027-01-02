import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import Handled from './Handled'
import { retentionApi } from '../../api/retention'

vi.mock('../../api/retention', () => ({ retentionApi: { handled: vi.fn(), exportHandled: vi.fn() } }))

describe('Incidents handled', () => {
  afterEach(cleanup)

  it('states what the record is and saves it with the typed name', async () => {
    retentionApi.handled.mockResolvedValue({
      statement: 'This is a record of practice in a modelled environment.',
      summary: { handled: 1, resolved: 1, first_time_without_hints: 1 },
      incidents: [{ slug: 'disk-full', title: 'Disk full', resolved: true, technology: 'Linux', date: '2027-01-01' }],
    })
    retentionApi.exportHandled.mockResolvedValue(new Blob(['x']))
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    render(<MemoryRouter><Handled /></MemoryRouter>)
    expect((await screen.findByTestId('handled-statement')).textContent).toContain('modelled environment')
    fireEvent.change(screen.getByLabelText(/Your name/), { target: { value: 'Sam' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save as web page' }))
    await waitFor(() => expect(retentionApi.exportHandled).toHaveBeenCalledWith('html', 'Sam'))
  })
})
