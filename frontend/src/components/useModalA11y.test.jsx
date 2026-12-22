// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { useState } from 'react'
import { useModalA11y } from './ConfirmModal'

function Dialog({ onClose, autoFocusField }) {
  const ref = useModalA11y(true, onClose)
  return (
    <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Demo">
      <input aria-label="Name" autoFocus={autoFocusField} />
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" disabled>Create (disabled)</button>
    </div>
  )
}
function Host({ autoFocusField }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      {open && <Dialog onClose={() => setOpen(false)} autoFocusField={autoFocusField} />}
    </>
  )
}

describe('useModalA11y', () => {
  afterEach(() => cleanup())

  it('wraps Tab from the last ENABLED control instead of the trailing disabled one', () => {
    render(<Host />)
    fireEvent.click(screen.getByText('Open'))
    const cancel = screen.getByRole('button', { name: 'Cancel' })
    cancel.focus()
    const notPrevented = fireEvent.keyDown(document, { key: 'Tab' })
    expect(notPrevented).toBe(false) // intercepted -> focus wrapped
    expect(document.activeElement).toBe(screen.getByLabelText('Name'))
  })

  it('restores focus to the opener even when a field inside autofocuses', () => {
    render(<Host autoFocusField />)
    const opener = screen.getByText('Open')
    opener.focus()
    fireEvent.click(opener)
    expect(document.activeElement).toBe(screen.getByLabelText('Name'))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(opener)
  })
})
