// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, act } from '@testing-library/react'
import { saveTerminalPrefs } from '../../terminal/terminalPrefs'

const terms = []
vi.mock('@xterm/xterm', () => ({
  Terminal: class {
    constructor(options) { this.options = { ...options }; terms.push(this) }
    loadAddon() {}
    open() {}
    write() {}
    writeln() {}
    focus() {}
    onData() { return { dispose() {} } }
    attachCustomKeyEventHandler() {}
    dispose() {}
  },
}))
vi.mock('@xterm/addon-fit', () => ({ FitAddon: class { fit() {} } }))
vi.mock('@xterm/addon-web-links', () => ({ WebLinksAddon: class {} }))
vi.mock('../../terminal/xtermLineEditor', () => ({ xtermLineEditor: () => () => {} }))

import AwsTerminal from './AwsTerminal'

afterEach(() => { cleanup(); localStorage.clear(); terms.length = 0; vi.unstubAllGlobals() })

describe('AWS terminal preferences', () => {
  it('starts with the saved settings and follows later changes', () => {
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
    saveTerminalPrefs({ fontSize: 17, scrollback: 10000 })
    render(<AwsTerminal cloudShell />)
    expect(terms[0].options).toMatchObject({ fontSize: 17, scrollback: 10000, cursorStyle: 'block' })
    act(() => { saveTerminalPrefs({ fontSize: 11 }) })
    expect(terms[0].options.fontSize).toBe(11)
  })
})
