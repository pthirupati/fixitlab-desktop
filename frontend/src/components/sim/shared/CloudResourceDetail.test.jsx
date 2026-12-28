// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, act } from '@testing-library/react'

vi.mock('../../../hooks/useConfirm', () => ({ useConfirm: () => ({ confirm: async () => true, ConfirmPortal: () => null }) }))

import CloudResourceDetail, { collectionOf, relatedResources } from './CloudResourceDetail'

afterEach(cleanup)

const azure = {
  vms: [{ name: 'vm-a', power_state: 'stopped', size: 'Standard_B1s', resource_group: 'rg1', vnet: 'vnet-a' }],
  disks: [{ name: 'data-1', attached_to: 'vm-a', resource_group: 'rg1' }, { name: 'data-2', resource_group: 'rg1' }],
  vnets: [{ name: 'vnet-a', resource_group: 'rg1', subnets: [{ name: 'web', address_prefix: '10.0.0.0/24' }] }],
  resource_groups: [{ name: 'rg1', location: 'eastus' }],
}

const show = (props) => {
  const fns = { onAction: vi.fn(), onBack: vi.fn(), onOpen: vi.fn() }
  render(<CloudResourceDetail provider="azure" st={azure} {...fns} {...props} />)
  return fns
}

describe('CloudResourceDetail', () => {
  it('offers the actions that fit the VM state and sends them to the engine', async () => {
    const { onAction } = show({ collection: 'vms', name: 'vm-a' })
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start' })) })
    expect(onAction).toHaveBeenCalledWith('start_vm', { vm_name: 'vm-a', name: 'vm-a' })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Attach disk' })) })
    expect(onAction).toHaveBeenCalledWith('attach_disk', { vm_name: 'vm-a', disk_name: 'data-2' })
  })

  it('links related resources and opens them', () => {
    const { onOpen } = show({ collection: 'vms', name: 'vm-a' })
    fireEvent.click(screen.getByRole('tab', { name: /Related/ }))
    fireEvent.click(screen.getByRole('button', { name: 'data-1' }))
    expect(onOpen).toHaveBeenCalledWith('disks', 'data-1')
    expect(relatedResources('azure', 'resource_groups', azure.resource_groups[0], azure).map((r) => r.row.name))
      .toEqual(expect.arrayContaining(['vm-a', 'data-1', 'data-2', 'vnet-a']))
    expect(collectionOf('azure', azure, azure.disks[0])).toBe('disks')
  })

  it('shows nested rows and hides delete in a graded lab', () => {
    show({ collection: 'vnets', name: 'vnet-a', st: { ...azure, graded: true } })
    expect(screen.getByText('10.0.0.0/24')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull()
  })

  it('says when the resource is gone', () => {
    show({ collection: 'vms', name: 'nope' })
    expect(screen.getByText(/no longer exists/)).toBeTruthy()
  })
})
