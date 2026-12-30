// @vitest-environment jsdom
// A new tab and Split open real shell sessions: their own xterm and socket, asking the backend for that tab.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, waitFor, fireEvent, screen } from '@testing-library/react'

const terms = []
vi.mock('@xterm/xterm', () => ({
  Terminal: class {
    constructor(opts) {
      this.options = opts || {}
      this.cols = 80
      this.rows = 24
      for (const name of ['loadAddon', 'open', 'write', 'writeln', 'focus', 'dispose', 'onData', 'onResize']) this[name] = vi.fn()
      terms.push(this)
    }
  },
}))
vi.mock('@xterm/addon-fit', () => ({ FitAddon: class { fit = vi.fn() } }))
vi.mock('@xterm/addon-web-links', () => ({ WebLinksAddon: class {} }))
vi.mock('@xterm/xterm/css/xterm.css', () => ({ default: {} }))
vi.mock('../store/authStore', () => ({
  useAuthStore: Object.assign(
    (selector) => selector({ accessToken: 't' }),
    { getState: () => ({ accessToken: 't' }) },
  ),
}))

const sockets = []
class MockWebSocket {
  static OPEN = 1
  constructor(url) {
    this.url = url
    this.readyState = 1
    this.send = vi.fn()
    this.close = vi.fn()
    sockets.push(this)
  }
}

let LabTerminal

beforeEach(async () => {
  terms.length = 0
  sockets.length = 0
  vi.stubGlobal('WebSocket', MockWebSocket)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  ;({ default: LabTerminal } = await import('./LabTerminal'))
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const session = { status: 'RUNNING', provider: 'simulation' }

describe('LabTerminal tabs', () => {
  it('opens one more session per tab and closes it with the tab', async () => {
    render(<LabTerminal sessionId="s" session={session} />)
    await waitFor(() => expect(sockets).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: 'New terminal tab' }))
    await waitFor(() => expect(sockets).toHaveLength(2))
    expect(terms).toHaveLength(2)
    expect(sockets[1].url).toContain('tab=2')
    fireEvent.click(screen.getByRole('button', { name: 'Close terminal tab 2' }))
    await waitFor(() => expect(sockets[1].close).toHaveBeenCalled())
    expect(sockets[0].close).not.toHaveBeenCalled()
  })

  it('split with one tab starts a second session', async () => {
    render(<LabTerminal sessionId="s" session={session} />)
    await waitFor(() => expect(sockets).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: 'Split terminal' }))
    await waitFor(() => expect(sockets).toHaveLength(2))
  })
})
