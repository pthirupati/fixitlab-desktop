// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent } from '@testing-library/react'
import DcAssetPanel from './DcAssetPanel'

const asset = (hostname, extra = {}) => ({
  asset_id: `srv-${hostname}`, hostname, role: 'app', vendor: 'Dell', model: 'R750', serial: `SN-${hostname}`, rack: 'R01', u_slot: 10,
  power: 'on', faults: [], cables: [{ id: 'NIC0-front', port: 'eth0', type: 'DAC', status: 'seated' }],
  parts: { dimm: ['A1'], disk: ['BAY0'] }, removed_parts: [], protected: false, ...extra,
})
const cmdb = { assets: [asset('web-prod-01'), asset('db-prod-01', { faults: ['power'] })], retired: [], changes: [], racks: [{ id: 'R01', free_units: [3, 4] }] }
const show = (props = {}) => render(<DcAssetPanel cmdb={cmdb} onAction={vi.fn().mockResolvedValue({ ok: true })} onOpenServer={vi.fn()} onClose={vi.fn()} {...props} />)
afterEach(() => cleanup())

describe('datacenter CMDB panel', () => {
  it('lists every asset with its health, filters, and opens a server', () => {
    const onOpenServer = vi.fn()
    show({ onOpenServer })
    expect(screen.getByTestId('dc-asset-db-prod-01').textContent).toMatch(/power failed/)
    fireEvent.change(screen.getByLabelText('Search assets'), { target: { value: 'web' } })
    expect(screen.queryByTestId('dc-asset-db-prod-01')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Open server' }))
    expect(onOpenServer).toHaveBeenCalledWith('srv-web-prod-01')
  })

  it('unplugs a cable and shows why the engine refused something', async () => {
    const onAction = vi.fn().mockResolvedValue({ ok: false, error: 'Change freeze active' })
    show({ onAction })
    fireEvent.click(screen.getByRole('button', { name: 'Cables & ports' }))
    fireEvent.click(screen.getByRole('button', { name: 'Unplug' }))
    expect(onAction).toHaveBeenCalledWith('unplug_cable', { asset_id: 'srv-web-prod-01', cable_id: 'NIC0-front' })
    expect((await screen.findByRole('alert')).textContent).toMatch(/Change freeze/)
  })

  it('racks a new server into a free unit', () => {
    const onAction = vi.fn().mockResolvedValue({ ok: true })
    show({ onAction })
    fireEvent.click(screen.getByRole('button', { name: 'Install / remove' }))
    fireEvent.change(screen.getByLabelText('Rack unit'), { target: { value: '3' } })
    fireEvent.change(screen.getByLabelText('Hostname'), { target: { value: 'new-node-01' } })
    fireEvent.click(screen.getByRole('button', { name: 'Install server' }))
    expect(onAction).toHaveBeenCalledWith('install_server', { rack_id: 'R01', u_slot: 3, hostname: 'new-node-01' })
  })

  it('offers no dismantling on a server the grader reads', () => {
    show({ cmdb: { ...cmdb, assets: [asset('web-prod-01', { protected: true })] } })
    fireEvent.click(screen.getByRole('button', { name: 'Install / remove' }))
    expect(screen.queryByRole('button', { name: 'Remove server from rack' })).toBeNull()
  })
})
