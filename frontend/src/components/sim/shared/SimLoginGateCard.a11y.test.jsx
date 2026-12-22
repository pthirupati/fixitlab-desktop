// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import SimLoginGateCard from './SimLoginGateCard'

describe('SimLoginGateCard accessibility', () => {
  afterEach(() => cleanup())

  it('exposes a named dialog landmark, focuses the first field and closes on Escape', () => {
    const onClose = vi.fn()
    render(
      <SimLoginGateCard title="Sign in to Ansible AWX" onClose={onClose}>
        <input aria-label="Username" />
        <button type="button">Sign In</button>
      </SimLoginGateCard>,
    )
    const dialog = screen.getByRole('dialog', { name: 'Sign in to Ansible AWX' })
    expect(document.activeElement).toBe(screen.getByLabelText('Username'))
    fireEvent.keyDown(dialog, { key: 'Escape' })
    expect(onClose).toHaveBeenCalled()
  })

  it('is non-modal: it does not trap Tab, so lab chrome stays keyboard-reachable', () => {
    render(
      <div>
        <button type="button">Stop lab</button>
        <SimLoginGateCard title="Sign in to Docker">
          <input aria-label="Username" />
          <button type="button">Sign In</button>
        </SimLoginGateCard>
      </div>,
    )
    expect(screen.getByRole('dialog').getAttribute('aria-modal')).not.toBe('true')
    const signIn = screen.getByRole('button', { name: 'Sign In' })
    signIn.focus()
    // Tab from the last control is NOT intercepted (a trap would preventDefault
    // and wrap focus back to the first field).
    const notPrevented = fireEvent.keyDown(signIn, { key: 'Tab' })
    expect(notPrevented).toBe(true)
    expect(document.body.style.overflow).not.toBe('hidden')
  })

  it('Escape without onClose is a no-op rather than an error', () => {
    render(<SimLoginGateCard title="Sign in"><button type="button">Go</button></SimLoginGateCard>)
    expect(() => fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })).not.toThrow()
  })
})
