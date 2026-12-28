// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent } from '@testing-library/react'
import VmConfigurePanel from './VmConfigurePanel'

const disk = (unit, gb) => ({ id: `d${unit}`, label: `Hard disk ${unit + 1}`, scsi_controller: 0, scsi_unit: unit, scsi_id: `0:${unit}`, capacity_gb: gb })
const nic = (n) => ({ id: `n${n}`, label: `Network adapter ${n}`, connected: true })
const vm = { id: 'vm-web', name: 'web-prod-01', power: 'poweredOn', cpu: 4, memory_mb: 8192, disks: [disk(0, 80), disk(1, 20)], nics: [nic(1), nic(2)] }
const show = (props) => render(<VmConfigurePanel vm={vm} networks={[]} datastores={[]} acting={false} onSave={vi.fn()} onAddDisk={vi.fn()} onEditNetwork={vi.fn()} {...props} />)
afterEach(() => cleanup())

describe('removing virtual hardware', () => {
  it('removes a data disk and an adapter, never the boot disk', () => {
    const onRemoveDisk = vi.fn()
    const onRemoveNic = vi.fn()
    show({ onRemoveDisk, onRemoveNic })
    expect(screen.queryByRole('button', { name: 'Remove Hard disk 1' })).toBeNull()
    expect(screen.getByText('Boot disk — cannot be removed')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Hard disk 2' }))
    expect(onRemoveDisk).toHaveBeenCalledWith(vm.disks[1])
    fireEvent.click(screen.getByRole('button', { name: 'Remove Network adapter 2' }))
    expect(onRemoveNic).toHaveBeenCalledWith(vm.nics[1])
  })

  it('says why the only adapter has no Remove button', () => {
    show({ vm: { ...vm, nics: [nic(1)] }, onRemoveDisk: vi.fn(), onRemoveNic: vi.fn() })
    expect(screen.getByText('Only adapter — add another before removing it')).toBeTruthy()
  })
})
