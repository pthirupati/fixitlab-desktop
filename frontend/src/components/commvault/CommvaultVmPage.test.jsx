// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, within } from '@testing-library/react'

const api = vi.hoisted(() => ({
  runBackup: vi.fn(async () => ({ ok: true })),
  restoreVm: vi.fn(async () => ({ ok: true })),
  vsaAddVm: vi.fn(async () => ({ ok: true })),
}))
vi.mock('../../api/commvault', () => ({ commvaultApi: api, default: api }))

import CommvaultVmPage from './CommvaultVmPage'

const VM = (o) => ({
  client: 'db-prod-01.fixitlab.local', name: 'db-prod-01', vm_id: 'vm-db', power: 'poweredOn', datastore: 'datastore-nfs-01',
  datastore_ok: true, datastore_free_gb: 300, datastore_headroom_gb: 200, snapshots: 1, present: true,
  protection: 'overdue', blocker: '', in_vsa_group: true, restored_by: null, ...o,
})
const ST = {
  vsa: { group: 'VMware-Prod', content: [] },
  vmware_vms: [VM(), VM({ client: 'x', name: 'gone-vm', present: false, blocker: 'VM gone-vm no longer exists in vCenter inventory — there is nothing to back up' }),
    VM({ client: 'api', name: 'api-prod-01', in_vsa_group: false })],
  vmware_datastores: [{ id: 'ds-01', name: 'datastore-ssd-01', free_gb: 412, accessible: true },
    { id: 'ds-02', name: 'datastore-nfs-01', free_gb: 300, accessible: false }],
  recovery_points: [{ id: 'rp-1001', client: 'db-prod-01.fixitlab.local', created: '2026-10-22T10:00:00Z', type: 'Full', vm_spec: { name: 'db-prod-01' } },
    { id: 'rp-9', client: 'db-prod-01.fixitlab.local', created: 't', type: 'Full' }],
}
const run = vi.fn(async (fn) => fn())

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('CommvaultVmPage', () => {
  it('shows the backend blocker, missing VMs and only offers add-to-group where it applies', () => {
    render(<CommvaultVmPage st={ST} sessionId="s1" busy={false} run={run} />)
    expect(screen.getByTestId('vm-blocker-gone-vm').textContent).toMatch(/no longer exists/)
    expect(screen.getByText('not in vCenter')).toBeTruthy()
    expect(screen.getAllByRole('button', { name: /Add to group/ })).toHaveLength(1)
  })

  it('calls the engine actions with the exact payloads', () => {
    render(<CommvaultVmPage st={ST} sessionId="s1" busy={false} run={run} />)
    const row = screen.getByText('db-prod-01').closest('tr')
    fireEvent.click(within(row).getByRole('button', { name: /Backup/ }))
    expect(api.runBackup).toHaveBeenCalledWith('s1', 'db-prod-01.fixitlab.local')
    fireEvent.click(screen.getAllByRole('button', { name: /Add to group/ })[0])
    expect(api.vsaAddVm).toHaveBeenCalledWith('s1', 'api')
    fireEvent.click(within(row).getByRole('button', { name: /Restore VM/ }))
    const dialog = screen.getByText(/Creates the VM in vCenter/).closest('div')
    expect(within(dialog.parentElement).queryByText(/rp-9/)).toBeNull()
    fireEvent.change(screen.getByLabelText(/Destination datastore/), { target: { value: 'ds-01' } })
    fireEvent.change(screen.getByLabelText(/Restore as/), { target: { value: ' new-db ' } })
    fireEvent.click(screen.getByLabelText(/Overwrite an existing VM/))
    fireEvent.change(screen.getByLabelText(/Recovery point/), { target: { value: 'rp-1001' } })
    const buttons = screen.getAllByRole('button', { name: /^Restore VM$/ })
    fireEvent.click(buttons[buttons.length - 1])
    expect(api.restoreVm).toHaveBeenCalledWith('s1', {
      client: 'db-prod-01.fixitlab.local', recovery_point: 'rp-1001', name: 'new-db', datastore_id: 'ds-01', overwrite: true,
    })
  })

  it('explains an empty inventory', () => {
    render(<CommvaultVmPage st={{}} sessionId="s1" busy={false} run={run} />)
    expect(screen.getByText(/No VMs discovered yet/)).toBeTruthy()
  })
})
