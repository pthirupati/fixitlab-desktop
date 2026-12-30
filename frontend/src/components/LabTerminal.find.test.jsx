// @vitest-environment jsdom
// Find in scrollback and the shared terminal settings on the lab terminal.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, waitFor, fireEvent, screen } from '@testing-library/react'
import LabTerminal from './LabTerminal'

const terms = vi.hoisted(() => [])
vi.mock('@xterm/xterm', () => ({
  Terminal: class {
    constructor(opts) {
      this.options = { ...opts }
      this.cols = 80
      this.rows = 24
      const lines = ['disk full', 'all fine', 'disk ok']
      this.buffer = { active: { length: lines.length, getLine: (i) => ({ isWrapped: false, translateToString: () => lines[i] }) } }
      for (const name of ['loadAddon', 'open', 'write', 'focus', 'dispose', 'onData', 'onResize', 'select', 'scrollToLine', 'clearSelection']) this[name] = vi.fn()
      terms.push(this)
    }
  },
}))
vi.mock('@xterm/addon-fit', () => ({ FitAddon: class { fit = vi.fn() } }))
vi.mock('@xterm/addon-web-links', () => ({ WebLinksAddon: class {} }))
vi.mock('@xterm/xterm/css/xterm.css', () => ({ default: {} }))
vi.mock('../store/authStore', () => ({
  useAuthStore: Object.assign((select) => select({ accessToken: 't' }), { getState: () => ({ accessToken: 't' }) }),
}))

beforeEach(() => {
  terms.length = 0
  localStorage.clear()
  vi.stubGlobal('WebSocket', class { static OPEN = 1; send() {} close() {} })
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const open = async () => {
  render(<LabTerminal sessionId="s" session={{ status: 'RUNNING', provider: 'simulation' }} />)
  await waitFor(() => expect(terms).toHaveLength(1))
}

describe('LabTerminal find and settings', () => {
  it('steps through the matches from the newest and says when there is none', async () => {
    await open()
    fireEvent.click(screen.getByRole('button', { name: 'Find in terminal' }))
    const input = screen.getByLabelText('Find in scrollback')
    fireEvent.change(input, { target: { value: 'disk' } })
    expect(screen.getByRole('status').textContent).toBe('2/2')
    fireEvent.click(screen.getByRole('button', { name: 'Previous match' }))
    expect(screen.getByRole('status').textContent).toBe('1/2')
    expect(terms[0].select).toHaveBeenLastCalledWith(0, 0, 4)
    fireEvent.change(input, { target: { value: 'zzz' } })
    expect(screen.getByRole('status').textContent).toBe('No match')
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(screen.queryByLabelText('Find in scrollback')).toBeNull()
  })

  it('applies settings to the open terminal and remembers the font size', async () => {
    await open()
    fireEvent.click(screen.getByRole('button', { name: 'Terminal settings' }))
    fireEvent.change(screen.getByLabelText('Scrollback'), { target: { value: '10000' } })
    fireEvent.click(screen.getByLabelText('Screen reader mode'))
    fireEvent.click(screen.getByRole('button', { name: 'Increase font size' }))
    await waitFor(() => expect(terms[0].options).toMatchObject({ scrollback: 10000, screenReaderMode: true, fontSize: 14 }))
    expect(JSON.parse(localStorage.getItem('fixitlab.terminal.prefs')).fontSize).toBe(14)
  })
})
