import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react'
import TerminalEditor from './TerminalEditor'
import { modeLabel, ruler, toBuffer, toFile, writtenMessage } from './editorText'
import { createEditorChannel, parseEditorOsc } from './terminalChannel'
import { parseExArgs } from './vimCommands'

afterEach(cleanup)

// jsdom has no layout: CodeMirror only needs these to answer, not to be right.
Range.prototype.getClientRects = () => []
Range.prototype.getBoundingClientRect = () => ({ top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 })

const session = (extra = {}) => ({ id: 's1', tool: 'vim', path: '/etc/app.conf', content: 'hello\nworld\n', ...extra })

function open(extra) {
  const write = vi.fn().mockResolvedValue({ ok: true })
  const finish = vi.fn().mockResolvedValue({ done: '' })
  const onClose = vi.fn()
  render(<TerminalEditor session={session(extra)} write={write} finish={finish} onClose={onClose} />)
  const content = screen.queryByLabelText('Editing /etc/app.conf')
  const press = (key, more = {}) => fireEvent.keyDown(content, { key, ...more })
  return { write, finish, onClose, content, press }
}

describe('editor text rules', () => {
  it('keeps the final newline of a file out of the buffer and puts it back', () => {
    expect(toBuffer('a\nb\n')).toBe('a\nb')
    expect(toFile('a\nb', 'a\n')).toBe('a\nb\n')
    expect(toFile('', '')).toBe('')
  })

  it('words the status line the way vim does', () => {
    expect(writtenMessage('/tmp/a', 'x\ny\n', false)).toBe('"/tmp/a" 2L, 4B written')
    expect(ruler(1, 1, 1, 10, 10)).toBe('1,1   All')
    expect(ruler(20, 3, 11, 30, 30)).toBe('20,3   Bot')
    expect(modeLabel('visual', 'linewise')).toBe('-- VISUAL LINE --')
    expect(parseExArgs('! /tmp/x')).toEqual({ force: true, path: '/tmp/x' })
  })
})

describe('the editor over the terminal socket', () => {
  const frame = (kind, payload) => `${kind};${btoa(JSON.stringify(payload))}`

  it('opens once per session and pairs each request with its answer', async () => {
    const sent = []
    const onOpen = vi.fn()
    const channel = createEditorChannel({ send: (m) => { sent.push(m); return true }, onOpen })
    channel.receive(frame('open', { id: 'a' }))
    channel.receive(frame('open', { id: 'a' }))
    expect(onOpen).toHaveBeenCalledTimes(1)
    const answer = channel.request({ action: 'write', content: 'x' })
    expect(sent[0].editor).toMatchObject({ action: 'write', session: 'a', request: 1 })
    channel.receive(frame('result', { request: 1, ok: true }))
    await expect(answer).resolves.toMatchObject({ ok: true })
    expect(parseEditorOsc('open;not-base64!')).toBeNull()
  })

  it('says so when the socket is closed', async () => {
    const channel = createEditorChannel({ send: () => false, onOpen: () => {} })
    await expect(channel.request({ action: 'write' })).resolves.toMatchObject({ ok: false })
  })
})

describe('the editor', () => {
  it('runs normal mode commands and ZZ writes the file', async () => {
    const { write, onClose, press } = open()
    press('x')
    press('Z', { shiftKey: true })
    press('Z', { shiftKey: true })
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(write).toHaveBeenCalledWith('ello\nworld\n', { force: false, path: '' })
  })

  it('shows the insert mode line and leaves it on Escape', async () => {
    const { press } = open()
    press('i')
    await screen.findByText('-- INSERT --')
    press('Escape')
    await waitFor(() => expect(screen.queryByText('-- INSERT --')).toBeNull())
  })

  it('keeps Escape away from whatever is behind it', () => {
    const behind = vi.fn()
    window.addEventListener('keydown', behind)
    const { press } = open()
    press('Escape')
    window.removeEventListener('keydown', behind)
    expect(behind).not.toHaveBeenCalled()
  })

  it('does not write a read-only file without !', async () => {
    const { write, press } = open({ readonly: true })
    press('x')
    press('Z', { shiftKey: true })
    press('Z', { shiftKey: true })
    await screen.findByText(/E45/)
    expect(write).not.toHaveBeenCalled()
  })

  it('offers the swap file choices', () => {
    open({ swap: { name: '/etc/.app.conf.swp', user: 'root' } })
    expect(screen.getByTestId('term-editor-swap').textContent).toContain('E325')
  })
})
