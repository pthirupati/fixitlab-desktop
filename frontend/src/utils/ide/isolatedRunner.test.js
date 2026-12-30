// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest'
import { sandboxPolicy, sandboxDocument, startSandbox } from './isolatedRunner'

// What a browser enforces is checked end to end in desktop-app/test-e2e; here, what the frame asks for.
describe('the sandbox learner code runs in', () => {
  afterEach(() => { document.body.innerHTML = '' })

  it('never gets the app origin', () => {
    const sandbox = startSandbox('const handle = () => {}', { onMessage() {}, onError() {} })
    const frame = document.querySelector('iframe')
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts')
    sandbox.dispose()
    expect(document.querySelector('iframe')).toBeNull()
  })

  it('may connect to nothing, or only to the Python runtime folder', () => {
    expect(sandboxPolicy()).toContain("connect-src 'none'")
    const python = sandboxPolicy('http://127.0.0.1:8765/pyodide/')
    expect(python).toContain('connect-src http://127.0.0.1:8765/pyodide/')
    expect(python).not.toContain("'self'")
    expect(python).toMatch(/^default-src 'none'/)
    expect(sandboxDocument()).toContain('http-equiv="Content-Security-Policy"')
  })
})
