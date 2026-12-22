// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, within } from '@testing-library/react'
import VmwareHostConfigurePanel from './VmwareHostConfigurePanel'

const host = {
  id: 'host-01', name: 'esxi-01.fixitlab.local', ip: '192.168.10.11', version: '7.0.3', status: 'notResponding',
  cpu_sockets: 2, cpu_cores_per_socket: 8, memory_gb: 64, vmnics: [], mgmt_reachable: false,
  ntp_servers: ['10.99.99.1'], ntp_server: '10.99.99.1', ntp_synced: false, time_skew_s: 340,
  services: {
    vpxa: { label: 'vCenter Agent (vpxa)', running: false, policy: 'on' },
    hostd: { label: 'ESX Management Agent (hostd)', running: true, policy: 'on' },
    ntpd: { label: 'NTP Daemon', running: false, policy: 'off' },
  },
  vmkernel: [{ name: 'vmk0', label: 'Management Network', ip: '192.168.10.11', vlan: 99, services: ['Management'] }],
}
const setup = (sub, h = host) => {
  const onAction = vi.fn(async () => ({ ok: true }))
  render(<VmwareHostConfigurePanel host={h} onAction={onAction} acting={false} />)
  fireEvent.click(screen.getByRole('button', { name: sub }))
  return onAction
}
afterEach(() => cleanup())

describe('Host Configure: services, time, VMkernel and direct console', () => {
  it('lists services with their real state and sends start/restart/stop and policy changes', () => {
    const onAction = setup('Services')
    const table = screen.getByTestId('services-table')
    expect(within(table).getAllByText('Running')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Start vpxa' }))
    expect(onAction).toHaveBeenCalledWith('host_service', { host_id: 'host-01', service: 'vpxa', service_action: 'start' })
    fireEvent.change(screen.getByLabelText('Startup policy for ntpd'), { target: { value: 'on' } })
    expect(onAction).toHaveBeenCalledWith('host_service', { host_id: 'host-01', service: 'ntpd', service_policy: 'on' })
    expect(screen.getByRole('button', { name: 'Stop vpxa' }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Start hostd' }).disabled).toBe(true)
  })

  it('edits NTP servers and starts the service from Time Configuration', () => {
    const onAction = setup('Time Configuration')
    expect(screen.getByText(/Not synchronised \(about 340 s off\)/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText('NTP servers'), { target: { value: 'ntp.fixitlab.local' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save servers' }))
    expect(onAction).toHaveBeenCalledWith('host_ntp_configure', { host_id: 'host-01', servers: 'ntp.fixitlab.local' })
    fireEvent.click(screen.getByRole('button', { name: 'Start NTP service' }))
    expect(onAction).toHaveBeenCalledWith('host_service', { host_id: 'host-01', service: 'ntpd', service_action: 'start' })
  })

  it('keeps the legacy Synchronize button for a host without the service model', () => {
    const onAction = setup('Time Configuration', { ...host, services: undefined, ntp_synced: false })
    fireEvent.click(screen.getByRole('button', { name: 'Synchronize NTP' }))
    expect(onAction).toHaveBeenCalledWith('sync_ntp', { host_id: 'host-01' })
  })

  it('shows the VMkernel VLAN and why vCenter cannot change it', () => {
    setup('VMkernel adapters')
    const table = screen.getByTestId('vmkernel-table')
    expect(within(table).getByText('99')).toBeTruthy()
    expect(screen.getByText(/only be changed from the host's direct console/)).toBeTruthy()
  })

  it('applies the management VLAN and tests the network from the direct console', () => {
    const onAction = setup('Direct Console (DCUI)')
    fireEvent.change(screen.getByLabelText('Management VLAN ID'), { target: { value: '10' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply and restart management network' }))
    expect(onAction).toHaveBeenCalledWith('dcui_configure_management_network', { host_id: 'host-01', vlan_id: 10 })
    fireEvent.click(screen.getByRole('button', { name: 'Test Management Network' }))
    expect(onAction).toHaveBeenCalledWith('dcui_test_management_network', { host_id: 'host-01' })
  })

  it('sends an empty VLAN as null so the engine can refuse it with a message', () => {
    const onAction = setup('Direct Console (DCUI)')
    fireEvent.change(screen.getByLabelText('Management VLAN ID'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply and restart management network' }))
    expect(onAction).toHaveBeenCalledWith('dcui_configure_management_network', { host_id: 'host-01', vlan_id: null })
  })
})
