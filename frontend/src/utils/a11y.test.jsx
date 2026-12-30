// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { useState } from 'react'
import { pressable, keyPressable } from './a11y'
import { useMenuKeys } from '../hooks/useMenuKeys'
import { useModalA11y } from '../components/ConfirmModal'

afterEach(() => cleanup())

describe('pressable', () => {
  it('activates on Enter and Space', () => {
    const go = vi.fn()
    render(<div {...pressable(go)}>Tile</div>)
    const tile = screen.getByRole('button', { name: 'Tile' })
    expect(tile.tabIndex).toBe(0)
    fireEvent.keyDown(tile, { key: 'Enter' })
    fireEvent.keyDown(tile, { key: ' ' })
    fireEvent.keyDown(tile, { key: 'a' })
    expect(go).toHaveBeenCalledTimes(2)
  })

  it('selects with Space, opens with Enter, and opens the context menu with Shift+F10', () => {
    const select = vi.fn()
    const open = vi.fn()
    const menu = vi.fn()
    render(
      <table><tbody>
        <tr {...pressable(select, { onDoubleClick: open, role: null })} onContextMenu={menu}><td>row</td></tr>
      </tbody></table>,
    )
    const row = screen.getByRole('row')
    fireEvent.keyDown(row, { key: ' ' })
    expect([select.mock.calls.length, open.mock.calls.length]).toEqual([1, 0])
    fireEvent.keyDown(row, { key: 'Enter' })
    expect([select.mock.calls.length, open.mock.calls.length]).toEqual([1, 1])
    fireEvent.keyDown(row, { key: 'F10', shiftKey: true })
    expect(menu).toHaveBeenCalledTimes(1)
  })

  it('leaves keys typed into a control inside it alone', () => {
    const go = vi.fn()
    render(<div {...pressable(go)}><input aria-label="Name" /></div>)
    fireEvent.keyDown(screen.getByLabelText('Name'), { key: 'Enter' })
    expect(go).not.toHaveBeenCalled()
  })

  it('adds nothing when there is nothing to do', () => {
    expect(pressable(undefined)).toEqual({})
  })

  it('keyPressable runs from the keyboard only', () => {
    const toggle = vi.fn()
    render(<div {...keyPressable(toggle)}>Start</div>)
    fireEvent.click(screen.getByRole('button'))
    fireEvent.keyDown(screen.getByRole('button'), { key: 'Enter' })
    expect(toggle).toHaveBeenCalledTimes(1)
  })
})

function Menu({ onClose }) {
  const ref = useMenuKeys(true, onClose)
  return (
    <div ref={ref} role="menu">
      <button type="button" role="menuitem">One</button>
      <div role="menuitem" tabIndex={0} aria-disabled="true">Off</div>
      <button type="button" role="menuitem">Two</button>
    </div>
  )
}

describe('useMenuKeys', () => {
  it('moves focus in, arrows over enabled items and closes on Escape', () => {
    const close = vi.fn()
    render(<Menu onClose={close} />)
    const one = screen.getByText('One')
    expect(document.activeElement).toBe(one)
    fireEvent.keyDown(one, { key: 'ArrowDown' })
    expect(document.activeElement).toBe(screen.getByText('Two'))
    fireEvent.keyDown(document.activeElement, { key: 'ArrowDown' })
    expect(document.activeElement).toBe(one)
    fireEvent.keyDown(one, { key: 'Escape' })
    expect(close).toHaveBeenCalledTimes(1)
  })
})

function Dialog({ name, onClose, children }) {
  const ref = useModalA11y(true, onClose)
  return <div ref={ref} role="dialog" tabIndex={-1} aria-label={name}>{children}</div>
}

describe('stacked dialogs', () => {
  it('Escape closes only the newest one', () => {
    const closed = []
    function Host() {
      const [second, setSecond] = useState(false)
      return (
        <Dialog name="first" onClose={() => closed.push('first')}>
          <button type="button" onClick={() => setSecond(true)}>More</button>
          {second && <Dialog name="second" onClose={() => { closed.push('second'); setSecond(false) }}><button type="button">OK</button></Dialog>}
        </Dialog>
      )
    }
    render(<Host />)
    fireEvent.click(screen.getByText('More'))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(closed).toEqual(['second'])
  })

  it('leaves Escape to an editor that used it', () => {
    const close = vi.fn()
    render(<Dialog name="editor" onClose={close}><textarea aria-label="vi" onKeyDown={(e) => e.preventDefault()} /></Dialog>)
    fireEvent.keyDown(screen.getByLabelText('vi'), { key: 'Escape' })
    expect(close).not.toHaveBeenCalled()
  })
})
