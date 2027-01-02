// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import VMwareSimulator from './VMwareSimulator'
import { vmwareApi } from '../../api/vmware'

const host = { id: 'host-01', name: 'esxi-01.fixitlab.local', ip: '192.168.10.11', status: 'connected', maintenance_mode: true,
  cpu_sockets: 2, cpu_cores_per_socket: 8, memory_gb: 64, cpu_usage_percent: 10, memory_usage_percent: 20,
  vmnics: [], vmkernel: [], dns_servers: [] }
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
    const datacenter = await waitFor(() => screen.getAllByText('DC-01').map(n => n.closest('[role="button"]')).find(Boolean))
    fireEvent.keyDown(datacenter, { key: 'ArrowRight' }) // expand the datacenter and then the cluster
    const cluster = screen.getAllByText('Cluster-01').map(n => n.closest('[role="button"]')).find(Boolean)
    fireEvent.keyDown(cluster, { key: 'ArrowRight' })
    const row = screen.getAllByText('esxi-01.fixitlab.local').map(n => n.closest('[role="button"]')).find(Boolean)
    fireEvent.contextMenu(row)
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Power' }))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Shut Down' }))
    await waitFor(() => expect(vmwareApi.action).toHaveBeenCalledWith('s1', 'shutdown_host', { host_id: 'host-01' }))
  })
})
