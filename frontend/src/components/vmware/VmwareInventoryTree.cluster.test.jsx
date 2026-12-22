// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent } from '@testing-library/react'
import VmwareInventoryTree from './VmwareInventoryTree'

afterEach(() => cleanup())

describe('Inventory tree: cluster node', () => {
  it('selects the cluster (so its Configure tab can be opened) when the cluster row is clicked', () => {
    const setSelectedNode = vi.fn()
    const setActiveTab = vi.fn()
    const inv = { datacenter: 'DC-Prod', cluster: 'Cluster-01' }
    const dc = { id: 'dc-prod', name: 'DC-Prod', clusters: [{ name: 'Cluster-01' }] }
    render(
      <VmwareInventoryTree inv={inv} hosts={[]} vms={[]} templates={[]} datastores={[]} networks={[]} datacenters={[dc]}
        filterLabel={() => true} selectedNode={{ type: 'datacenter', id: 'dc-prod' }}
        setSelectedNode={setSelectedNode} setActiveTab={setActiveTab} />,
    )
    const dcRow = screen.getByText('DC-Prod').closest('[role="button"]')
    fireEvent.click(dcRow.querySelector('span[role="button"]')) // expand the datacenter
    fireEvent.click(screen.getByText('Cluster-01'))
    expect(setSelectedNode).toHaveBeenLastCalledWith({ type: 'cluster', id: 'dc-prod' })
    expect(setActiveTab).toHaveBeenLastCalledWith('summary')
  })
})
