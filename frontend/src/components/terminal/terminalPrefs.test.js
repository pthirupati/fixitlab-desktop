// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { Terminal } from '@xterm/xterm'
import { followTerminalPrefs, loadTerminalPrefs, saveTerminalPrefs, xtermPrefs } from './terminalPrefs'
import { findMatches } from './terminalSearch'

beforeEach(() => localStorage.clear())

describe('terminal preferences', () => {
  it('keeps valid values, ignores the rest and tells every terminal', () => {
    expect(loadTerminalPrefs()).toMatchObject({ scrollback: 5000, fontSize: null, screenReader: false })
    const term = { options: {} }
    const after = vi.fn()
    const stop = followTerminalPrefs(term, { fontSize: 12, cursorStyle: 'bar' }, after)
    saveTerminalPrefs({ scrollback: 10000, screenReader: true })
    expect(term.options).toMatchObject({ scrollback: 10000, screenReaderMode: true, fontSize: 12, cursorStyle: 'bar' })
    expect(after).toHaveBeenCalled()
    stop()
    saveTerminalPrefs({ scrollback: 1000 })
    expect(term.options.scrollback).toBe(10000)
    localStorage.setItem('fixitlab.terminal.prefs', '{"scrollback":-1,"fontSize":500,"cursorStyle":"x"}')
    expect(xtermPrefs(loadTerminalPrefs())).toMatchObject({ scrollback: 5000, fontSize: 20, cursorStyle: 'block' })
    localStorage.setItem('fixitlab.terminal.prefs', 'not json')
    expect(loadTerminalPrefs().scrollback).toBe(5000)
  })
})

describe('find in scrollback', () => {
  it('finds matches without regard to case, across wrapped rows', async () => {
    const term = new Terminal({ cols: 10, rows: 4, scrollback: 100 })
    await new Promise((done) => term.write('Error one\r\nabcdefghERROR two\r\nfine\r\n', done))
    expect(findMatches(term, 'error')).toEqual([{ row: 0, col: 0, length: 5 }, { row: 1, col: 8, length: 5 }])
    expect(findMatches(term, 'nothing')).toEqual([])
    expect(findMatches(term, '')).toEqual([])
  })
})
