// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'
import StorageVmotionWizard from './StorageVmotionWizard'
import VmotionWizard from './VmotionWizard'

afterEach(cleanup)

const VM = { id: 'vm-api', name: 'api-prod-01', host_id: 'host-01', datastore_id: 'ds-01', power: 'poweredOn', memory_mb: 4096,
  disks: [{ capacity_gb: 40, used_gb: 38, thin_provisioned: true, datastore_id: 'ds-01' }] }
const DS = [
  { id: 'ds-01', name: 'datastore-ssd-01', accessible: true, free_gb: 10, hosts: ['host-01', 'host-02'] },
  { id: 'ds-02', name: 'datastore-nfs-01', accessible: true, free_gb: 600, hosts: ['host-01', 'host-02'] },
  { id: 'ds-03', name: 'datastore-local-esxi02', accessible: true, free_gb: 300, hosts: ['host-02'] },
]

describe('StorageVmotionWizard', () => {
  it('only offers datastores the VM host can see and shows what the VM consumes', () => {
    render(<StorageVmotionWizard vm={VM} datastores={DS} onClose={() => {}} onAction={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByText(/uses about 38 GB/)).toBeTruthy()
    expect(screen.getByText('datastore-nfs-01')).toBeTruthy()
    expect(screen.queryByText('datastore-local-esxi02')).toBeNull()
    expect(screen.queryByText('datastore-ssd-01')).toBeNull()
  })

  it('shows the backend reason when the relocation stalls instead of hanging silently', async () => {
    const onAction = vi.fn(async (action) => {
      if (action === 'start_storage_vmotion') return { job_id: 'j1', progress: 0 }
      const err = new Error('stalled')
      err.response = { data: { error: 'Relocation of api-prod-01 is stalled at 47%: datastore-nfs-01 has 6 GB free' } }
      throw err
    })
    render(<StorageVmotionWizard vm={VM} datastores={DS} onClose={() => {}} onAction={onAction} onRefresh={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(screen.getByLabelText(/datastore-nfs-01/))
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start storage vMotion' }))
    await waitFor(() => expect(screen.getByText(/stalled at 47%/)).toBeTruthy(), { timeout: 3000 })
  })

  it('shows start errors from the backend', async () => {
    const onAction = vi.fn(async () => {
      const err = new Error('x')
      err.response = { data: { error: 'Insufficient disk space on datastore datastore-nfs-01' } }
      throw err
    })
    render(<StorageVmotionWizard vm={VM} datastores={DS} onClose={() => {}} onAction={onAction} />)
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(screen.getByLabelText(/datastore-nfs-01/))
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start storage vMotion' }))
    await waitFor(() => expect(screen.getByText(/Insufficient disk space/)).toBeTruthy())
  })
})

describe('VmotionWizard compatibility failures', () => {
  it('lists every failed check with the real cause', async () => {
    const onAction = vi.fn(async () => ({ ready: false, checks: [
      { name: 'Compatibility', passed: true, detail: 'ok' },
      { name: 'Network', passed: false, detail: "Network 'Isolated-300' used by the VM is not available on esxi-02" },
      { name: 'Devices', passed: false, detail: 'CD/DVD drive 1 is connected to datastore-local-esxi01' }] }))
    const hosts = [{ id: 'host-01', name: 'esxi-01', status: 'connected' }, { id: 'host-02', name: 'esxi-02', status: 'connected', cpu_pct: 10, mem_pct: 20 }]
    render(<VmotionWizard vm={{ ...VM, memory_mb: 4096 }} hosts={hosts} onClose={() => {}} onAction={onAction} />)
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(screen.getByLabelText(/esxi-02/))
    fireEvent.click(screen.getByRole('button', { name: 'Run compatibility check' }))
    await waitFor(() => expect(screen.getByTestId('vmotion-checks-failed')).toBeTruthy())
    expect(screen.getByText(/Isolated-300/)).toBeTruthy()
    expect(screen.getByText(/connected to datastore-local-esxi01/)).toBeTruthy()
  })
})
