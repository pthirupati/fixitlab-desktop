import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../../hooks/useConfirm', () => ({ useConfirm: () => ({ confirm: async () => true, ConfirmPortal: () => null }) }))

import CloudDeletePanel from './CloudDeletePanel'

const st = { vnets: [{ name: 'vnet-a', subnets: [{ name: 'web' }] }], nsgs: [{ name: 'nsg-a' }] }

describe('CloudDeletePanel', () => {
  it('sends the kind, name and parent of the picked resource', async () => {
    const onDelete = vi.fn()
    render(<CloudDeletePanel provider="azure" nav="networking" st={st} onDelete={onDelete} />)
    fireEvent.click(screen.getByLabelText('Delete subnet web'))
    await waitFor(() => expect(onDelete).toHaveBeenCalledWith({ kind: 'subnet', name: 'web', parent: 'vnet-a' }))
  })

  it('renders nothing in a graded lab', () => {
    const { container } = render(<CloudDeletePanel provider="azure" nav="networking" st={{ ...st, graded: true }} onDelete={() => {}} />)
    expect(container.firstChild).toBeNull()
  })
})
