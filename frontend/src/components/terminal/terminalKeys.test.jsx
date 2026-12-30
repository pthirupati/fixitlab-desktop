// @vitest-environment jsdom
// The line editing shared by every console: the <input> hook and the xterm editor.
import { describe, it, expect, vi, afterEach } from 'vitest'
import { useState } from 'react'
import { render, cleanup, fireEvent, screen } from '@testing-library/react'
import { useTerminalKeys } from './useTerminalKeys'
import { wordCompleter } from './lineEditing'
import { xtermLineEditor } from './xtermLineEditor'

afterEach(cleanup)

function Console({ on }) {
  const [value, setValue] = useState('')
  const keys = useTerminalKeys({ value, setValue, history: ['docker ps', 'ls -l'], complete: wordCompleter(['docker']), ...on })
  return <input aria-label="cmd" value={value} onChange={(e) => setValue(e.target.value)} {...keys} />
}

describe('useTerminalKeys', () => {
  it('walks the history, completes with Tab, cancels with Ctrl+C and clears with Ctrl+L', () => {
    const on = { onCancel: vi.fn(), onClear: vi.fn() }
    render(<Console on={on} />)
    const input = screen.getByLabelText('cmd')
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    expect(input.value).toBe('ls -l')
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    expect(input.value).toBe('docker ps')
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    expect(input.value).toBe('')
    fireEvent.change(input, { target: { value: 'doc' } })
    fireEvent.keyDown(input, { key: 'Tab' })
    expect(input.value).toBe('docker ')
    fireEvent.keyDown(input, { key: 'c', ctrlKey: true })
    expect(on.onCancel).toHaveBeenCalledWith('docker ')
    expect(input.value).toBe('')
    fireEvent.keyDown(input, { key: 'l', ctrlKey: true })
    expect(on.onClear).toHaveBeenCalled()
  })

  it('runs a pasted block line by line and keeps the unfinished line', () => {
    const onLines = vi.fn()
    render(<Console on={{ onLines }} />)
    const input = screen.getByLabelText('cmd')
    fireEvent.paste(input, { clipboardData: { getData: () => 'docker ps\ndocker images\ndocker lo' } })
    expect(onLines).toHaveBeenCalledWith(['docker ps', 'docker images'])
    expect(input.value).toBe('docker lo')
  })
})

describe('xtermLineEditor', () => {
  const make = () => {
    const term = { cols: 80, write: vi.fn() }
    const run = vi.fn()
    const type = xtermLineEditor(term, { prompt: () => '$ ', history: () => ['echo old'], complete: wordCompleter(['terraform']), run })
    return { term, run, type }
  }

  it('edits in the middle of a line and runs pasted lines one after another', async () => {
    const { run, type } = make()
    await type('ac\x1b[Db\r')
    await type('one\rtwo\r')
    expect(run.mock.calls.map((c) => c[0])).toEqual(['abc', 'one', 'two'])
  })

  it('handles Home, Ctrl keys, history, Tab and keys it does not know', async () => {
    const { run, type } = make()
    await type('world\x1b[Hhello \x05!\r')
    await type('\x1b[A\x17new\x1b[5~\r')
    await type('terr\t\r')
    await type('junk\x15ok\r')
    expect(run.mock.calls.map((c) => c[0])).toEqual(['hello world!', 'echo new', 'terraform ', 'ok'])
  })
})
