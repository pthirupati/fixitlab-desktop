import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import EstateBrowser from './EstateBrowser'
import { itsmApi } from '../../api/itsm'

vi.mock('../../api/itsm', () => ({ itsmApi: { getCompany: vi.fn() } }))

const item = (id, rack, u, extra = {}) => ({
  id, name: id, kind: 'server', site: 'dc1', status: 'up', depends_on: [], powered_by: [], consoles: [],
  model: 'PowerEdge R660', ip: '', location: { room: 'Data Hall B', row: 'A', rack, u, height: 1 }, ...extra,
})

describe('EstateBrowser', () => {
  beforeEach(() => {
    itsmApi.getCompany.mockResolvedValue({
      data: {
        company: { name: 'FixItLab', sites: [{ id: 'dc1', name: 'DC1' }] },
        items: [item('app-001', 'BA01', 1, { serial: 'SER-1' }), item('app-002', 'BA02', 3, { ip: '10.100.2.13' })],
      },
    })
  })

  it('draws the racks and finds a machine by address', async () => {
    render(<MemoryRouter><EstateBrowser /></MemoryRouter>)
    await waitFor(() => expect(screen.getByRole('region', { name: 'Rack BA01' })).toBeTruthy())
    fireEvent.change(screen.getByLabelText('Search the datacenter'), { target: { value: '10.100.2.13' } })
    expect(screen.getByText('1 found')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'app-002' }))
    expect(screen.getByLabelText('Details of app-002')).toBeTruthy()
    expect(screen.getByText('CMDB record')).toBeTruthy()
  })
})
