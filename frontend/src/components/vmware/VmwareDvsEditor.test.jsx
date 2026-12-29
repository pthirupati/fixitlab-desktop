// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent } from '@testing-library/react'
import VmwareDvsEditor from './VmwareDvsEditor'

afterEach(cleanup)

const SW = [{ id: 'vsw-02', name: 'dvSwitch-Prod', type: 'distributed', mtu: 1500, ports: 256, uplinks: ['vmnic2'], portgroups: ['Prod-VLAN-120'] }]
const HOSTS = [
  { id: 'host-01', name: 'esxi-01.fixitlab.local', vmotion_path_mtu: 1500, vmks: [{ name: 'vmk1', service: 'vmotion', switch: 'dvSwitch-Prod', mtu: 9000 }] },
  { id: 'host-02', name: 'esxi-02.fixitlab.local', vmotion_path_mtu: 1500, vmks: [{ name: 'vmk1', service: 'vmotion', switch: 'dvSwitch-Prod', mtu: 1500 }] },
]

describe('VmwareDvsEditor', () => {
  it('applies the switch MTU with the exact payload', () => {
    const onAction = vi.fn()
    render(<VmwareDvsEditor vswitches={SW} hosts={HOSTS} onAction={onAction} acting={false} />)
    expect(screen.getByTestId('dvs-current-mtu').textContent).toBe('1500')
    fireEvent.change(screen.getByLabelText('MTU'), { target: { value: '9000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply DVS settings' }))
    expect(onAction).toHaveBeenCalledWith('update_dvs', { dvs_name: 'dvSwitch-Prod', mtu: 9000, teaming: 'loadbalance_srcmac' })
  })

  it('lists every vMotion adapter and sets one host MTU independently', () => {
    const onAction = vi.fn()
    render(<VmwareDvsEditor vswitches={SW} hosts={HOSTS} onAction={onAction} acting={false} />)
    const buttons = screen.getAllByRole('button', { name: 'Set MTU' })
    expect(buttons).toHaveLength(2)
    expect(buttons[0].disabled).toBe(true) // esxi-01 already 9000
    fireEvent.change(screen.getByLabelText('MTU of vmk1 on esxi-02.fixitlab.local'), { target: { value: '9000' } })
    expect(buttons[1].disabled).toBe(false)
    fireEvent.click(buttons[1])
    expect(onAction).toHaveBeenCalledWith('set_vmkernel_mtu', { host_id: 'host-02', vmk: 'vmk1', mtu: 9000 })
    expect(screen.getByText(/esxi-02.fixitlab.local: vMotion path MTU 1500/)).toBeTruthy()
  })

  it('shows no adapter table when hosts have no VMkernel data', () => {
    render(<VmwareDvsEditor vswitches={SW} hosts={[{ id: 'h', name: 'h' }]} onAction={() => {}} acting={false} />)
    expect(screen.queryByTestId('vmk-table')).toBeNull()
  })
})

describe('Deleting a distributed switch', () => {
  it('sends remove_vswitch for the selected switch', () => {
    const onAction = vi.fn()
    render(<VmwareDvsEditor vswitches={[{ id: 'vsw-02', name: 'dvSwitch-Prod', type: 'distributed', mtu: 1500 }]} onAction={onAction} />)
    fireEvent.click(screen.getByText('Delete distributed switch'))
    expect(onAction).toHaveBeenCalledWith('remove_vswitch', { vswitch_id: 'vsw-02' })
  })
})
