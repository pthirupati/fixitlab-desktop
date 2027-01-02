// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import VMwareSimulator from './VMwareSimulator'
import { vmwareApi } from '../../api/vmware'

const host = { id: 'host-01', name: 'esxi-01.fixitlab.local', ip: '192.168.10.11', status: 'connected', maintenance_mode: true,
  cpu_sockets: 2, cpu_cores_per_socket: 8, memory_gb: 64, vmnics: [], vmkernel: [] }
const state = { inventory: { datacenter: 'DC-01', cluster: 'Cluster-01', hosts: [host], vms: [], datastores: [], networks: [] },
  events: [], tasks: [], alarms: [] }

vi.mock('../../api/vmware', () => ({ vmwareApi: { getState: vi.fn(), action: vi.fn() } }))
vi.mock('../../api/labs', () => ({ labApi: { getSessionStatus: vi.fn(async () => ({})), getTasks: vi.fn(async () => ({ tasks: [] })) } }))
vi.mock('../../components/vmware/VmwareLoginGate', () => ({ default: () => null, isVcenterAuthenticated: () => true }))

afterEach(() => cleanup())

describe('vCenter host Power menu', () => {
  it('Shut Down asks the engine to shut the host down', async () => {
    Element.prototype.scrollTo = vi.fn()
    vmwareApi.getState.mockResolvedValue(state)
    vmwareApi.action.mockResolvedValue({ ok: true, message: 'Host shut down', state })
    render(<MemoryRouter><VMwareSimulator embedded sessionId="s1" /></MemoryRouter>)
    const names = await screen.findAllByText(/esxi-01/)
    fireEvent.contextMenu(names[0])
    const power = await screen.findByText('Power')
    fireEvent.click(power)
    fireEvent.click(await screen.findByText('Shut Down'))
    await waitFor(() => expect(vmwareApi.action).toHaveBeenCalledWith('s1', 'shutdown_host', { host_id: 'host-01' }))
  })
})
