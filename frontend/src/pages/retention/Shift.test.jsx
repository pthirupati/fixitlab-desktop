import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import Shift from './Shift'
import ShiftPager from './ShiftPager'
import { retentionApi } from '../../api/retention'
import { labApi } from '../../api/labs'

vi.mock('../../api/retention', () => ({ retentionApi: { shift: vi.fn(), shiftAction: vi.fn() } }))
vi.mock('../../api/labs', () => ({ labApi: { startLab: vi.fn(), pauseLab: vi.fn() } }))

const item = (key, extra) => ({
  key, scenario_id: 7, slug: key, title: `Ticket ${key}`, technology: 'Linux', priority: '3', kind: 'ticket',
  reason: '', status: 'waiting', session_id: '', acked: false, ...extra,
})
const RUNNING = {
  active: true, page: item('paged', { priority: '2', kind: 'page' }), last: null,
  shift: { handover_in: 'Watch web01.', record_in: [], items: [item('one', { status: 'working', session_id: 's1' }), item('paged', { priority: '2', kind: 'page' })] },
}

describe('Shift mode', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it('shows the queue and handover, and will not end without a note', async () => {
    retentionApi.shift.mockResolvedValue(RUNNING)
    retentionApi.shiftAction.mockResolvedValue({})
    render(<MemoryRouter><Shift /></MemoryRouter>)
    expect((await screen.findByTestId('handover-in')).textContent).toContain('Watch web01.')
    expect(screen.getAllByTestId('shift-ticket')).toHaveLength(2)
    const handOver = screen.getByRole('button', { name: 'Hand over and end the shift' })
    expect(handOver.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Handover note'), { target: { value: 'One still open.' } })
    fireEvent.click(handOver)
    await waitFor(() => expect(retentionApi.shiftAction).toHaveBeenCalledWith('end', { note: 'One still open.' }))
  })

  it('pauses the lab in progress before taking the page', async () => {
    retentionApi.shift.mockResolvedValue(RUNNING)
    retentionApi.shiftAction.mockResolvedValue(RUNNING)
    labApi.pauseLab.mockResolvedValue({})
    labApi.startLab.mockResolvedValue({ id: 's2' })
    render(<MemoryRouter initialEntries={['/lab/s1']}><ShiftPager /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'Take it now' }))
    await waitFor(() => expect(labApi.startLab).toHaveBeenCalledWith(7))
    expect(labApi.pauseLab).toHaveBeenCalledWith('s1')
    expect(labApi.pauseLab.mock.invocationCallOrder[0]).toBeLessThan(labApi.startLab.mock.invocationCallOrder[0])
  })

  it('shows nothing when no shift is running', async () => {
    retentionApi.shift.mockResolvedValue({ active: false, page: null })
    const { container } = render(<MemoryRouter><ShiftPager /></MemoryRouter>)
    await waitFor(() => expect(retentionApi.shift).toHaveBeenCalled())
    expect(container.innerHTML).toBe('')
  })
})
