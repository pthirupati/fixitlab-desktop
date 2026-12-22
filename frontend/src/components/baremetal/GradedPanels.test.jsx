// @vitest-environment jsdom
//
// Controls of the graded bare-metal labs: each one must send exactly the engine action its lab's fix needs, with the
// fields the engine validates (the browser never decides an outcome).
import { describe, it, expect, afterEach, vi, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/baremetal', () => ({
  baremetalApi: {
    ipmitool: vi.fn(async () => ({ ok: true, output: 'Chassis Power is off' })),
    vlanConfigure: vi.fn(async () => ({ ok: true })),
    subnetRange: vi.fn(async () => ({ ok: true })),
  },
}))

import { baremetalApi } from '../../api/baremetal'
import {
  ConsolePanel, HardwarePanel, IpmiConsole, NetworkEditor, PowerConfigCard, StorageEditor, TestPicker, VerifyNetwork,
  VlanDhcpCards,
} from './GradedPanels'

afterEach(cleanup)
beforeEach(() => vi.clearAllMocks())

const machine = {
  id: 2,
  hostname: 'gpu-node-02',
  status: 'Ready',
  power_params: { power_type: 'ipmi', power_address: '10.20.0.102', power_user: 'maas', power_driver: 'LAN_2_0', privilege_level: 'ADMIN', power_pass_set: true },
  power_check: { ok: false, message: 'RMCP+ status: unauthorized password' },
  hw: {
    dimms: [{ slot: 'A1', size_gb: 32, part: 'x' }, { slot: 'B2', size_gb: 32, part: 'x' }],
    disks: [{ name: 'sda', size_gb: 480, type: 'SSD', model: 'm' }, { name: 'nvme0n1', size_gb: 1920, type: 'NVMe', model: 'm' },
      { name: 'nvme1n1', size_gb: 1920, type: 'NVMe', model: 'm' }],
    fans: [{ id: 'FAN1' }],
    switch: { eth0: { port: 'sw-a1 Eth1/21', mode: 'lacp', vlans: [20, 30] } },
  },
  storage_cfg: { boot_disk: 'sda', raids: [], mounts: { '/': 'sda' } },
  interfaces: [{ name: 'eth0' }, { name: 'eth1' }],
  work_orders: [{ id: 'WO-3', kind: 'replace_fan', component: 'FAN3', status: 'completed' }],
  deployed: { os: 'x' },
}

describe('graded bare-metal controls', () => {
  it('power configuration saves the typed credentials and checks power', () => {
    const onAction = vi.fn()
    render(<PowerConfigCard machine={machine} busy={false} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('BMC password'), { target: { value: 'new-secret' } })
    fireEvent.change(screen.getByLabelText('Privilege level'), { target: { value: 'OPERATOR' } })
    fireEvent.click(screen.getByText('Save power configuration'))
    expect(onAction).toHaveBeenCalledWith('setPower', expect.objectContaining({
      power_type: 'ipmi', power_user: 'maas', power_pass: 'new-secret', privilege_level: 'OPERATOR',
    }))
    fireEvent.click(screen.getByText('Check power'))
    expect(onAction).toHaveBeenCalledWith('checkPower')
    expect(screen.getByTestId('bm-power-check').textContent).toContain('unauthorized password')
  })

  it('hardware work order names the component and the kind', () => {
    const onAction = vi.fn()
    render(<HardwarePanel machine={machine} busy={false} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('Work order type'), { target: { value: 'replace_fan' } })
    fireEvent.change(screen.getByLabelText('Work order component'), { target: { value: 'FAN3' } })
    fireEvent.click(screen.getByText('Open work order'))
    expect(onAction).toHaveBeenCalledWith('workOrder', expect.objectContaining({ kind: 'replace_fan', component: 'FAN3' }))
    expect(screen.getByText(/WO-3/)).toBeTruthy()
  })

  it('console shows what the engine returns', async () => {
    const onAction = vi.fn(async () => ({ console: ['PXE-E51: No DHCP or proxyDHCP offers were received.'] }))
    render(<ConsolePanel machine={machine} busy={false} onAction={onAction} />)
    fireEvent.click(screen.getByText('Refresh console'))
    await waitFor(() => expect(screen.getByText(/PXE-E51/)).toBeTruthy())
  })

  it('test picker sends only the ticked scripts', () => {
    const onRun = vi.fn()
    render(<TestPicker busy={false} onRun={onRun} />)
    fireEvent.click(screen.getByLabelText('Test memtester'))
    fireEvent.click(screen.getByLabelText('Test fio'))
    fireEvent.click(screen.getByText('Test hardware'))
    expect(onRun).toHaveBeenCalledWith(['smartctl-validate', 'stress-ng-cpu-short', 'fio'])
  })

  it('bond editor sends mode, LACP rate and hash; VLAN editor sends parent, vlan and address', () => {
    const onAction = vi.fn()
    const vlans = [{ name: 'pxe', vid: 20 }, { name: 'storage', vid: 30 }]
    const m = { ...machine, interfaces: [{ name: 'eth0' }, { name: 'eth1' }, { name: 'bond0', bond_members: ['eth0', 'eth1'] }] }
    render(<NetworkEditor machine={m} vlans={vlans} busy={false} onAction={onAction} />)
    expect(screen.getByText(/port-channel member/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText('VLAN parent'), { target: { value: 'bond0' } })
    fireEvent.change(screen.getByLabelText('VLAN'), { target: { value: 'storage' } })
    fireEvent.change(screen.getByLabelText('VLAN IP address'), { target: { value: '10.30.0.21' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add VLAN interface' }))
    expect(onAction).toHaveBeenCalledWith('vlanIface', { parent: 'bond0', vlan: 'storage', ip_mode: 'static', ip: '10.30.0.21' })
    cleanup()
    render(<NetworkEditor machine={machine} vlans={vlans} busy={false} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('Bond mode'), { target: { value: '802.3ad' } })
    fireEvent.change(screen.getByLabelText('Transmit hash policy'), { target: { value: 'layer3+4' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create bond' }))
    expect(onAction).toHaveBeenCalledWith('createBond', {
      interfaces: ['eth0', 'eth1'], name: 'bond0', mode: '802.3ad', lacp_rate: 'fast', xmit_hash: 'layer3+4',
    })
  })

  it('storage editor builds a RAID and mounts a filesystem', () => {
    const onAction = vi.fn()
    const withRaid = { ...machine, storage_cfg: { boot_disk: 'sda', raids: [{ name: 'md0', level: 10, devices: ['nvme0n1', 'nvme1n1'] }], mounts: { '/': 'sda' } } }
    render(<StorageEditor machine={machine} busy={false} onAction={onAction} />)
    fireEvent.click(screen.getByLabelText('RAID member nvme0n1'))
    fireEvent.click(screen.getByLabelText('RAID member nvme1n1'))
    fireEvent.click(screen.getByRole('button', { name: 'Create RAID' }))
    expect(onAction).toHaveBeenCalledWith('storageOp', { op: 'create_raid', level: 10, devices: ['nvme0n1', 'nvme1n1'] })
    cleanup()
    render(<StorageEditor machine={withRaid} busy={false} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('Format device'), { target: { value: 'md0' } })
    fireEvent.change(screen.getByLabelText('Filesystem'), { target: { value: 'xfs' } })
    fireEvent.click(screen.getByRole('button', { name: 'Format and mount' }))
    expect(onAction).toHaveBeenCalledWith('storageOp', { op: 'format', device: 'md0', fs: 'xfs', mount: '/data' })
  })

  it('verify network pings the typed address on a deployed machine only', async () => {
    const onAction = vi.fn(async () => ({ output: 'ping 10.30.0.21: reply' }))
    const { container } = render(<VerifyNetwork machine={{ ...machine, status: 'Ready' }} busy={false} onAction={onAction} />)
    expect(container.textContent).toBe('')
    cleanup()
    render(<VerifyNetwork machine={{ ...machine, status: 'Deployed' }} busy={false} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('Address to ping'), { target: { value: '10.30.0.21' } })
    fireEvent.click(screen.getByText('Ping from region controller'))
    expect(onAction).toHaveBeenCalledWith('probe', { ip: '10.30.0.21' })
    await waitFor(() => expect(screen.getByText(/reply/)).toBeTruthy())
  })

  it('ipmitool console runs a typed command against the chosen BMC and refreshes the lab state', async () => {
    const onRefresh = vi.fn()
    render(<IpmiConsole sessionId="s1" machines={[{ id: 2, hostname: 'gpu-node-02', bmc: {} }]} onRefresh={onRefresh} />)
    const input = screen.getByLabelText('ipmitool command')
    fireEvent.change(input, { target: { value: 'ipmitool -I lanplus -H 10.20.0.102 -U admin -P x chassis power status' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(screen.getByText(/Chassis Power is off/)).toBeTruthy())
    expect(baremetalApi.ipmitool).toHaveBeenCalledWith('s1', 2, expect.stringContaining('chassis power status'))
    expect(onRefresh).toHaveBeenCalled()
  })

  it('VLAN and subnet cards send DHCP, relay and range changes', () => {
    const run = vi.fn(async (fn) => fn())
    const state = { maas: {
      vlans: [{ name: 'pxe', vid: 20, dhcp_on: false }, { name: 'rack-b', vid: 40, dhcp_on: false }],
      subnets: [{ cidr: '10.10.20.0/24', vlan: 'pxe', gateway: '10.10.20.1', ranges: [] }],
      controllers: [{ name: 'rack-1', type: 'rack' }],
    } }
    render(<VlanDhcpCards state={state} busy={false} sessionId="s1" run={run} />)
    fireEvent.click(screen.getAllByText(/Enable DHCP on rack-1/)[0])
    expect(baremetalApi.vlanConfigure).toHaveBeenCalledWith('s1', { vlan: 'pxe', dhcp_on: true, primary_rack: 'rack-1' })
    fireEvent.change(screen.getByLabelText('Relay target for rack-b'), { target: { value: 'pxe' } })
    fireEvent.click(screen.getAllByText('Set relay')[1])
    expect(baremetalApi.vlanConfigure).toHaveBeenCalledWith('s1', { vlan: 'rack-b', relay_vlan: 'pxe' })
    fireEvent.change(screen.getByLabelText('Range start for 10.10.20.0/24'), { target: { value: '10.10.20.100' } })
    fireEvent.change(screen.getByLabelText('Range end for 10.10.20.0/24'), { target: { value: '10.10.20.199' } })
    fireEvent.click(screen.getByText('Add dynamic range'))
    expect(baremetalApi.subnetRange).toHaveBeenCalledWith('s1', { cidr: '10.10.20.0/24', op: 'add', start: '10.10.20.100', end: '10.10.20.199' })
  })
})
