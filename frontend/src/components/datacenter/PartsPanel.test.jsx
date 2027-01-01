// @vitest-environment jsdom
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import { describe, it, expect, vi, afterEach } from 'vitest'
import PartsPanel from './PartsPanel'

const cpu = { id: 'CPU2', kind: 'cpu', model: 'Intel Xeon Gold 6338', socket: 'LGA4189', present: false, status: 'empty' }
const spares = [
  { id: 'SP-CPU-03', kind: 'cpu', model: 'Xeon Gold 6338' },
  { id: 'SP-GPU-01', kind: 'gpu', model: 'NVIDIA A40' },
]

describe('PartsPanel', () => {
  afterEach(cleanup)

  it('offers only spares of the same kind and fits the chosen one', async () => {
    const call = vi.fn(async () => ({ ok: true, parts: [cpu] }))
    render(<PartsPanel busy={false} spares={spares} call={call} />)
    fireEvent.click(screen.getByText('Read part inventory'))
    const select = await screen.findByLabelText('Spare for CPU2')
    expect(screen.queryByText(/SP-GPU-01/)).toBeNull()
    fireEvent.change(select, { target: { value: 'SP-CPU-03' } })
    fireEvent.click(screen.getByText('Fit into CPU2'))
    expect(call).toHaveBeenLastCalledWith('part_fit', { part_id: 'CPU2', spare_id: 'SP-CPU-03' })
  })

  it('shows the refusal from the engine', async () => {
    const call = vi.fn(async () => ({ ok: false, error: 'CPU2 is still fitted' }))
    render(<PartsPanel busy={false} spares={[]} call={call} />)
    fireEvent.click(screen.getByText('Read part inventory'))
    expect((await screen.findByRole('alert')).textContent).toBe('CPU2 is still fitted')
  })
})
