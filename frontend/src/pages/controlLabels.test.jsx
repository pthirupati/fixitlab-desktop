// @vitest-environment jsdom
// Route/control audit follow-up: placeholder-only inputs and filter selects
// had no accessible name. Each control must be reachable by its label.
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))
vi.mock('../hooks/useConfirm', () => ({ useConfirm: () => ({ confirm: vi.fn(), ConfirmPortal: () => null }) }))

const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>)
afterEach(() => cleanup())

describe('named form controls', () => {
  it('VmwareLoginGate fields resolve through their visible labels', async () => {
    const { default: C } = await import('../components/vmware/VmwareLoginGate')
    wrap(<C onAuthenticated={() => {}} />)
    expect(screen.getByLabelText('Username')).toBeTruthy()
    expect(screen.getByLabelText('Password')).toBeTruthy()
    expect(screen.getByLabelText(/Role \(RBAC\)/)).toBeTruthy()
  })
})
