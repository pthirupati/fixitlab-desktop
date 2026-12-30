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
    fireEvent.keyDown(dcRow, { key: 'ArrowRight' }) // expand the datacenter from the keyboard
    fireEvent.click(screen.getByText('Cluster-01'))
    expect(setSelectedNode).toHaveBeenLastCalledWith({ type: 'cluster', id: 'dc-prod' })
    expect(setActiveTab).toHaveBeenLastCalledWith('summary')
  })
})

describe('Inventory tree: several clusters', () => {
  it('shows each cluster with its own hosts and selects the second one by id', () => {
    const setSelectedNode = vi.fn()
    const dc = { id: 'dc-prod', name: 'DC-Prod', clusters: [{ id: 'cluster-01', name: 'Cluster-01', hosts: ['host-01'] }, { id: 'cluster-02', name: 'Edge', hosts: ['host-02'] }] }
    const hosts = [{ id: 'host-01', name: 'esxi-01', status: 'connected' }, { id: 'host-02', name: 'esxi-02', status: 'connected' }]
    render(
      <VmwareInventoryTree inv={{}} hosts={hosts} vms={[]} datastores={[]} networks={[]} datacenters={[dc]}
        filterLabel={() => true} selectedNode={{ type: 'datacenter', id: 'dc-prod' }}
        setSelectedNode={setSelectedNode} setActiveTab={vi.fn()} />,
    )
    fireEvent.click(screen.getByText('DC-Prod').closest('[role="button"]').querySelector('span[aria-hidden="true"]'))
    fireEvent.click(screen.getByText('Edge'))
    expect(setSelectedNode).toHaveBeenLastCalledWith({ type: 'cluster', id: 'dc-prod', clusterId: 'cluster-02' })
    expect(screen.getByText('esxi-02')).toBeTruthy()
    expect(screen.queryByText('esxi-01')).toBeNull()
  })
})
