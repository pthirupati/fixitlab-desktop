// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../../api/labs', () => ({
  labApi: {
    getSessionStatus: vi.fn().mockResolvedValue({ jira_issue_key: 'FIX-1', scenario_detail: { slug: 'vmware-guest-hung-ssh' }, time_remaining: 600 }),
    getHints: vi.fn().mockResolvedValue({ revealed: [], total_hints: 3, hints_used: 0 }),
  },
}))
vi.mock('../../api/vmware', () => ({
  vmwareApi: {
    getState: vi.fn().mockResolvedValue({
      summary: {},
      inventory: { workflow: { enforce: true, vm: 'web-prod-01', notes: [], approved_seq: null } },
    }),
    action: vi.fn().mockResolvedValue({ ok: true, message: 'Customer approved' }),
  },
}))

import VmwareLabChrome from './VmwareLabChrome'
import { vmwareApi } from '../../api/vmware'

afterEach(() => cleanup())

describe('VmwareLabChrome incident workflow', () => {
  it('asks the simulator to refresh after a change-control action so the Lab tasks panel turns green', async () => {
    const onRefresh = vi.fn()
    render(<MemoryRouter><VmwareLabChrome sessionId="s1" onRefresh={onRefresh} /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: /Incident ticket/ }))
    fireEvent.click(await screen.findByTestId('incident-approval'))
    await waitFor(() => expect(vmwareApi.action).toHaveBeenCalledWith('s1', 'confirm_customer_reboot', {}))
    await waitFor(() => expect(onRefresh).toHaveBeenCalled())
  })
})
