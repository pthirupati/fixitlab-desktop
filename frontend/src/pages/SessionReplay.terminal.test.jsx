// @vitest-environment jsdom
// The recording is written into a terminal emulator, not printed as text.
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import SessionReplay from './SessionReplay'

const terms = vi.hoisted(() => [])
vi.mock('@xterm/xterm', () => ({
  Terminal: class {
    constructor() {
      this.written = ''
      this.open = vi.fn()
      this.dispose = vi.fn()
      this.reset = vi.fn(() => { this.written = '' })
      terms.push(this)
    }

    write(text) { this.written += text }
  },
}))
vi.mock('@xterm/xterm/css/xterm.css', () => ({ default: {} }))
vi.mock('../api/labs', () => ({ labApi: {
  getSessionReplay: async () => ({ total_duration: 10, events: [[1, 'o', 'a\x1b[2J'], [4, 'i', 'x'], [5, 'o', 'b'], [9, 'o', 'c']] }),
  getCommandHistory: async () => ({ commands: [], total_commands: 0 }),
} }))
afterEach(cleanup)

describe('SessionReplay', () => {
  it('writes output up to the chosen time and starts over when seeking back', async () => {
    const view = render(<MemoryRouter><SessionReplay embedded sessionId="s" /></MemoryRouter>)
    const seek = await screen.findByLabelText('Replay position')
    await act(async () => {}) // the slider can appear before the screen's effect has run; that effect rebuilds the screen
    fireEvent.change(seek, { target: { value: '6' } })
    await waitFor(() => expect(terms[0].written).toBe('a\x1b[2Jb'))
    fireEvent.change(seek, { target: { value: '10' } })
    await waitFor(() => expect(terms[0].written).toBe('a\x1b[2Jbc'))
    fireEvent.change(seek, { target: { value: '2' } })
    expect(terms[0].reset).toHaveBeenCalled()
    expect(terms[0].written).toBe('a\x1b[2J')
    fireEvent.click(screen.getByText('Command Log'))
    expect(terms[0].dispose).toHaveBeenCalled()
    view.unmount()
    expect(terms).toHaveLength(1)
  })
})
