// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent } from '@testing-library/react'
import VmConfigurePanel from './VmConfigurePanel'

const vm = { id: 'vm-web', name: 'web-prod-01', power: 'poweredOff', cpu: 4, memory_mb: 32768, disk_gb: 80, memory_reservation_mb: 32768 }
afterEach(() => cleanup())

describe('VM memory reservation', () => {
  it('shows the current reservation and sends the new one in MB', () => {
    const onSetReservation = vi.fn()
    render(<VmConfigurePanel vm={vm} networks={[]} datastores={[]} acting={false} onSave={vi.fn()} onAddDisk={vi.fn()} onEditNetwork={vi.fn()} onSetReservation={onSetReservation} />)
    const input = screen.getByLabelText('Memory reservation (GB)')
    expect(input.value).toBe('32')
    fireEvent.change(input, { target: { value: '8' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply reservation' }))
    expect(onSetReservation).toHaveBeenCalledWith('vm-web', 8192)
  })

  it('sends null for an empty field so the engine refuses it with a message', () => {
    const onSetReservation = vi.fn()
    render(<VmConfigurePanel vm={vm} networks={[]} datastores={[]} acting={false} onSave={vi.fn()} onAddDisk={vi.fn()} onEditNetwork={vi.fn()} onSetReservation={onSetReservation} />)
    fireEvent.change(screen.getByLabelText('Memory reservation (GB)'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply reservation' }))
    expect(onSetReservation).toHaveBeenCalledWith('vm-web', null)
  })

  it('is still usable while the VM runs (reservations can change online)', () => {
    render(<VmConfigurePanel vm={{ ...vm, power: 'poweredOn' }} networks={[]} datastores={[]} acting={false} onSave={vi.fn()} onAddDisk={vi.fn()} onEditNetwork={vi.fn()} onSetReservation={vi.fn()} />)
    expect(screen.getByLabelText('Memory reservation (GB)').disabled).toBe(false)
  })
})
