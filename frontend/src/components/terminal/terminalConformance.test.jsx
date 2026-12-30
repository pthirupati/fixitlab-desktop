// @vitest-environment jsdom
// One set of raw key sequences, typed into a real xterm (never opened, so no canvas) behind every xterm console.
// The input-box consoles share useTerminalKeys, tested in terminalKeys.test.jsx.
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, cleanup, waitFor } from '@testing-library/react'
import IdeLocalTerminal from '../ide/IdeLocalTerminal'
import TerraformAwsTerminal from '../terraform/TerraformAwsTerminal'
import AwsTerminal from '../aws/terminal/AwsTerminal'
import LabTerminal from '../LabTerminal'

const terms = vi.hoisted(() => [])
vi.mock('@xterm/xterm', async () => {
  const real = await vi.importActual('@xterm/xterm')
  const Base = real.Terminal || real.default.Terminal
  return {
    Terminal: class extends Base {
      constructor(options) {
        super(options)
        terms.push(this)
      }

      open() {}

      loadAddon() {}
    },
  }
})
vi.mock('@xterm/addon-fit', () => ({ FitAddon: class { fit() {} } }))
vi.mock('@xterm/addon-web-links', () => ({ WebLinksAddon: class {} }))
vi.mock('@xterm/xterm/css/xterm.css', () => ({ default: {} }))
vi.mock('../../store/authStore', () => ({
  useAuthStore: Object.assign((select) => select({ accessToken: 't' }), { getState: () => ({ accessToken: 't' }) }),
}))

const screenLines = (term) => {
  const buffer = term.buffer.active
  return Array.from({ length: buffer.length }, (_, i) => buffer.getLine(i).translateToString(true))
}

const sockets = []
class Socket {
  static OPEN = 1

  constructor() {
    this.readyState = 1
    this.send = vi.fn()
    this.close = vi.fn()
    sockets.push(this)
  }
}

beforeEach(() => {
  terms.length = 0
  sockets.length = 0
  localStorage.clear()
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('WebSocket', Socket)
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const SEQUENCES = [
  ['Left arrow inserts in the middle of the line', 'echo helo\x1b[Dl\r', 'hello'],
  ['Up arrow runs the last command again', '\x1b[A\r', 'hello'],
  ['Ctrl+U empties the line', 'junk\x15echo cleared\r', 'cleared'],
  ['Home, Delete and End', 'xecho ends\x1b[H\x1b[3~\x1b[Fdone\r', 'endsdone'],
  ['Ctrl+A, Ctrl+E and Backspace', 'cho moved\x01e\x05!\x7f\r', 'moved'],
  ['Ctrl+W removes a word', 'echo keep dropme\x17\r', 'keep'],
  ['Ctrl+C abandons the line', 'echo never\x03echo after\r', 'after'],
  ['pasted lines run one after another', 'echo first\recho second\r', 'second'],
]

const CONSOLES = [
  ['coding IDE run log', () => <IdeLocalTerminal />],
  ['Terraform lab CloudShell', () => <TerraformAwsTerminal filesRef={{ current: {} }} />],
  ['AWS CloudShell', () => <AwsTerminal cloudShell />],
]

describe.each(CONSOLES)('%s', (_name, make) => {
  it('reads raw key sequences as a shell does', async () => {
    render(make())
    await waitFor(() => expect(terms).toHaveLength(1))
    const [term] = terms
    for (const [what, keys, output] of SEQUENCES) {
      term.input(keys)
      await waitFor(() => expect(screenLines(term).map((l) => l.trim()), what).toContain(output))
    }
    const lines = screenLines(term).map((l) => l.trim())
    expect(lines).toContain('first')
    expect(lines).not.toContain('never')
  })
})

describe('lab terminal', () => {
  it('sends every raw sequence to the server shell unchanged', async () => {
    render(<LabTerminal sessionId="s" session={{ status: 'RUNNING', provider: 'simulation' }} />)
    await waitFor(() => expect(sockets).toHaveLength(1))
    const keys = [...SEQUENCES.map(([, sequence]) => sequence), '\t', '\x0c', '\x12', '\x1b[5~']
    keys.forEach((sequence) => terms[0].input(sequence))
    expect(sockets[0].send.mock.calls.map(([frame]) => JSON.parse(frame).input)).toEqual(keys)
  })
})
