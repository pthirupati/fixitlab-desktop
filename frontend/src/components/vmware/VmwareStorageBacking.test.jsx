// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { CreateDatastoreModal } from './VmwareResourceModals'
import { StorageBackingPanel, VmStorageBanner } from './VmwareStorageBacking'

const FABRIC = {
  linked: true,
  exports: [{ server: '10.0.10.50', folder: '/vol_vmware_nfs', volume: 'vol_vmware_nfs', svm: 'svm-prod', size_gb: 800 }],
  devices: [
    { host_id: 'host-01', path: '/vol/vol_vmware_san/ds01', size_gb: 600, visible: true, datastore: 'datastore-ssd-01' },
    { host_id: 'host-01', path: '/vol/vol_fin/l1', size_gb: 500, visible: false, datastore: null },
    { host_id: 'host-02', path: '/vol/vol_fin/l1', size_gb: 500, visible: false, datastore: null },
    { host_id: 'host-01', path: '/vol/vol_new/l2', size_gb: 100, visible: true, datastore: null },
  ],
}

afterEach(() => cleanup())

describe('New Datastore on a NetApp-linked lab', () => {
  it('asks for server and folder for NFS and sends exactly those, never a made-up capacity', async () => {
    const onAction = vi.fn(async () => ({}))
    render(<CreateDatastoreModal fabric={FABRIC} onClose={() => {}} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('Datastore name *'), { target: { value: 'ds-new' } })
    fireEvent.change(screen.getByLabelText('Type'), { target: { value: 'NFS' } })
    expect(screen.queryByLabelText('Capacity (GB)')).toBeNull()
    const create = screen.getByRole('button', { name: 'Create datastore' })
    expect(create.disabled).toBe(true) // storage not chosen yet
    fireEvent.change(screen.getByLabelText('NFS server *'), { target: { value: '10.0.10.50' } })
    fireEvent.change(screen.getByLabelText('Folder *'), { target: { value: '/vol_vmware_nfs' } })
    fireEvent.click(create)
    await waitFor(() => expect(onAction).toHaveBeenCalledWith('create_datastore', { name: 'ds-new', type: 'NFS', server: '10.0.10.50', folder: '/vol_vmware_nfs' }))
  })

  it('lists LUNs for VMFS, disabling the ones in use or not yet discovered', async () => {
    const onAction = vi.fn(async () => ({}))
    render(<CreateDatastoreModal fabric={FABRIC} onClose={() => {}} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('Datastore name *'), { target: { value: 'ds-lun' } })
    const select = screen.getByLabelText('Storage device *')
    const opt = (path) => [...select.options].find((o) => o.value === path)
    expect(opt('/vol/vol_vmware_san/ds01').disabled).toBe(true)
    expect(opt('/vol/vol_vmware_san/ds01').textContent).toContain('in use by datastore-ssd-01')
    expect(opt('/vol/vol_fin/l1').disabled).toBe(true)
    expect(opt('/vol/vol_fin/l1').textContent).toContain('rescan')
    expect(opt('/vol/vol_new/l2').disabled).toBe(false)
    fireEvent.change(select, { target: { value: '/vol/vol_new/l2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create datastore' }))
    await waitFor(() => expect(onAction).toHaveBeenCalledWith('create_datastore', { name: 'ds-lun', type: 'VMFS', device: '/vol/vol_new/l2' }))
  })

  it('keeps the standalone form unchanged outside NetApp labs', async () => {
    const onAction = vi.fn(async () => ({}))
    render(<CreateDatastoreModal onClose={() => {}} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('Datastore name *'), { target: { value: 'plain' } })
    expect(screen.getByLabelText('Capacity (GB)')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Create datastore' }))
    await waitFor(() => expect(onAction).toHaveBeenCalledWith('create_datastore', { name: 'plain', type: 'VMFS', capacity_gb: 512 }))
  })

  it('shows the array error returned for a refused mount', async () => {
    const onAction = vi.fn(async () => { throw { response: { data: { error: 'NFS mount 10.0.10.50:/x failed on esxi-01: no rule matches' } } } })
    render(<CreateDatastoreModal fabric={FABRIC} onClose={() => {}} onAction={onAction} />)
    fireEvent.change(screen.getByLabelText('Datastore name *'), { target: { value: 'ds' } })
    fireEvent.change(screen.getByLabelText('Type'), { target: { value: 'NFS' } })
    fireEvent.change(screen.getByLabelText('NFS server *'), { target: { value: '10.0.10.50' } })
    fireEvent.change(screen.getByLabelText('Folder *'), { target: { value: '/x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create datastore' }))
    expect((await screen.findByRole('alert')).textContent).toContain('no rule matches')
  })
})

describe('Backing storage panel', () => {
  const hosts = [{ id: 'host-01', name: 'esxi-01.fixitlab.local' }, { id: 'host-02', name: 'esxi-02.fixitlab.local' }]
  const nfs = {
    name: 'datastore-nfs-01', accessible: false, read_only: false, inaccessible_reason: 'no rule in export policy pol_vmware matches 192.168.10.11',
    backing: { kind: 'nfs', svm: 'svm-prod', volume: 'vol_vmware_nfs', server: '10.0.10.50', folder: '/vol_vmware_nfs' },
    host_status: { 'host-01': { state: 'inaccessible', reason: 'no rule matches' }, 'host-02': { state: 'inaccessible', reason: 'no rule matches' } },
  }

  it('renders nothing for a datastore that is not on the array', () => {
    const { container } = render(<StorageBackingPanel ds={{ name: 'local' }} hosts={hosts} onAction={() => {}} />)
    expect(container.textContent).toBe('')
  })

  it('explains an inaccessible NFS datastore and offers no capacity button', () => {
    const onAction = vi.fn()
    render(<StorageBackingPanel ds={nfs} hosts={hosts} onAction={onAction} />)
    expect(screen.getByRole('alert').textContent).toContain('Inaccessible: no rule in export policy pol_vmware')
    expect(screen.getByText('10.0.10.50:/vol_vmware_nfs')).toBeTruthy()
    expect(screen.getAllByText('Inaccessible').length).toBe(2)
    expect(screen.queryByRole('button', { name: /Increase datastore capacity/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Rescan storage on all hosts' }))
    expect(onAction).toHaveBeenCalledWith('rescan_storage', {})
  })

  it('enables Increase capacity for VMFS only once the hosts see extra LUN space', () => {
    const onAction = vi.fn()
    const vmfs = { name: 'datastore-ssd-01', accessible: true, read_only: false, lun_size_gb: 900, expandable_gb: 0,
      backing: { kind: 'lun', svm: 'svm-prod', lun: '/vol/vol_vmware_san/ds01' }, host_status: { 'host-01': { state: 'ok', reason: '' } } }
    const { rerender } = render(<StorageBackingPanel ds={vmfs} hosts={hosts} onAction={onAction} />)
    expect(screen.getByRole('button', { name: /Increase datastore capacity/ }).disabled).toBe(true)
    rerender(<StorageBackingPanel ds={{ ...vmfs, expandable_gb: 300 }} hosts={hosts} onAction={onAction} />)
    const btn = screen.getByRole('button', { name: 'Increase datastore capacity (+300 GB)' })
    expect(btn.disabled).toBe(false)
    fireEvent.click(btn)
    expect(onAction).toHaveBeenCalledWith('expand_datastore', { datastore: 'datastore-ssd-01' })
  })

  it('warns on a VM whose datastore is inaccessible', () => {
    render(<VmStorageBanner vm={{ storage_state: 'inaccessible', storage_note: 'volume is offline' }} />)
    expect(screen.getByRole('alert').textContent).toContain('inaccessible: volume is offline')
    cleanup()
    const { container } = render(<VmStorageBanner vm={{ name: 'fine' }} />)
    expect(container.textContent).toBe('')
  })
})
