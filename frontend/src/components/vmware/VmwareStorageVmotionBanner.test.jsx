// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent } from '@testing-library/react'
import VmwareStorageVmotionBanner from './VmwareStorageVmotionBanner'

afterEach(cleanup)

const VM = (o) => ({ name: 'api-prod-01', storage_vmotion: { job_id: 'svm-1', progress: 47, status: 'stalled', target: 'datastore-nfs-01', detail: 'Waiting for space on datastore-nfs-01: 20 GB still to copy, 6 GB free' }, ...o })

describe('VmwareStorageVmotionBanner', () => {
  it('renders nothing without a task', () => {
    const { container } = render(<VmwareStorageVmotionBanner vm={{ name: 'x' }} onAction={() => {}} />)
    expect(container.firstChild).toBeNull()
  })

  it('shows why the task is stalled and sends the exact actions for Resume and Cancel', () => {
    const onAction = vi.fn()
    render(<VmwareStorageVmotionBanner vm={VM()} onAction={onAction} acting={false} />)
    expect(screen.getByTestId('vm-svmotion-state').textContent).toMatch(/Stalled at 47%.*6 GB free/)
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    expect(onAction).toHaveBeenCalledWith('advance_storage_vmotion', { job_id: 'svm-1', step: 25 })
    fireEvent.click(screen.getByRole('button', { name: 'Cancel task' }))
    expect(onAction).toHaveBeenCalledWith('cancel_storage_vmotion', { job_id: 'svm-1' })
  })

  it('disables the buttons while another action runs', () => {
    render(<VmwareStorageVmotionBanner vm={VM({ storage_vmotion: { job_id: 'j', progress: 10, status: 'running', target: 't', detail: '' } })} onAction={() => {}} acting />)
    expect(screen.getByRole('button', { name: 'Resume' }).disabled).toBe(true)
    expect(screen.getByTestId('vm-svmotion-state').textContent).toMatch(/Running — 10%/)
  })
})
