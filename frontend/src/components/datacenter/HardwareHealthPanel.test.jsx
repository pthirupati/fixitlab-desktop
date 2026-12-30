// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import HardwareHealthPanel from './HardwareHealthPanel'

const SERVERS = [{ id: 'srv-r03-u08', hostname: 'gpu-node-01' }]
const FAULT = { id: 'HW-001', host: 'gpu-node-01', title: 'GPU overheating', stage: 'throttling', temp_c: 88, gpu: 2, component: 'fan', replaced: false, next: 'replace the fan' }

describe('hardware health panel', () => {
  afterEach(() => cleanup())

  it('shows the fault, replaces the part and prints what the console command answers', async () => {
    const onAction = vi.fn().mockResolvedValue({ ok: true, output: 'NVRM: Xid 79' })
    render(<HardwareHealthPanel faults={[FAULT]} servers={SERVERS} onAction={onAction} />)
    expect(screen.getByTestId('dc-fault-HW-001').textContent).toMatch(/gpu-node-01.*GPU 2.*88 °C/)
    fireEvent.click(screen.getByText('Replace fan'))
    expect(onAction).toHaveBeenCalledWith('replace_fan', { asset_id: 'gpu-node-01' })
    fireEvent.click(screen.getByText('Run'))
    await waitFor(() => expect(screen.getByTestId('dc-hw-output').textContent).toMatch(/Xid 79/))
  })

  it('shows a refusal, and offers no fault injection in a graded lab', async () => {
    const onAction = vi.fn().mockResolvedValue({ ok: false, error: 'Change control: no approved change' })
    render(<HardwareHealthPanel faults={[FAULT]} servers={SERVERS} graded onAction={onAction} />)
    expect(screen.queryByText(/Raise fault on/)).toBeNull()
    fireEvent.click(screen.getByText('Replace fan'))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/no approved change/))
  })
})
