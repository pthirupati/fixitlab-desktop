// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const api = vi.hoisted(() => ({ getSessionChange: vi.fn(), raiseSessionChange: vi.fn(), changeStep: vi.fn() }))
vi.mock('../../api/itsm', () => ({ itsmApi: api }))

import ChangeBar, { EXPLAINED_KEY } from './ChangeBar'

const state = (extra) => ({ data: { controlled: true, relaxed: false, suggested: ['reboot'], classes: [{ value: 'reboot', label: 'reboot', standard: false }], changes: [], ...extra } })
const slot = document.body.appendChild(document.createElement('div'))
const mount = () => render(<MemoryRouter><ChangeBar sessionId="s1" noteSlot={slot} /></MemoryRouter>)

describe('change control in a lab', () => {
  beforeEach(() => {
    localStorage.clear()
    api.getSessionChange.mockReset().mockResolvedValue(state())
    api.raiseSessionChange.mockReset().mockImplementation(async (_id, body) => (body.draft
      ? { data: { draft: { actions: ['reboot'], justification: 'Resolve INC1', implementation_plan: 'Reboot once.', backout_plan: 'Restore.', verification_plan: 'Check.', impact: 'One server.' } } }
      : state()))
  })
  afterEach(cleanup)

  it('explains itself the first time and drafts a change without submitting it', async () => {
    mount()
    await screen.findByRole('button', { name: 'Draft the change for me' })
    // Explained in the lab panel; the floating panel stays shut until asked for, so nothing is covered.
    expect(slot.textContent).toContain('This lab is a company system')
    expect(screen.queryByRole('region', { name: 'Change control' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Draft it for me' })).toBeNull() // one draft button at a time
    fireEvent.click(screen.getByRole('button', { name: 'Draft the change for me' }))
    expect((await screen.findByRole('textbox', { name: 'Why' })).value).toBe('Resolve INC1')
    expect(api.raiseSessionChange).toHaveBeenCalledTimes(1)
    expect(api.raiseSessionChange).toHaveBeenCalledWith('s1', { draft: true, actions: ['reboot'] })
    expect(localStorage.getItem(EXPLAINED_KEY)).toBe('1')
    fireEvent.click(screen.getByRole('button', { name: 'Submit for approval' }))
    await waitFor(() => expect(api.raiseSessionChange).toHaveBeenCalledTimes(2))
    expect(api.raiseSessionChange.mock.calls[1][1]).toMatchObject({ actions: ['reboot'], justification: 'Resolve INC1' })
  })

  it('stays closed once it has been read', async () => {
    localStorage.setItem(EXPLAINED_KEY, '1')
    mount()
    expect(await screen.findByRole('button', { name: 'Raise change' })).toBeTruthy()
    expect(screen.queryByText('This lab is a company system')).toBeNull()
    expect(screen.queryByRole('region', { name: 'Change control' })).toBeNull()
  })

  it('says clearly that it is relaxed', async () => {
    api.getSessionChange.mockResolvedValue(state({ relaxed: true }))
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Change control relaxed' }))
    expect(screen.getByText(/run without an approved change/)).toBeTruthy()
  })
})
