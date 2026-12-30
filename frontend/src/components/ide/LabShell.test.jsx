// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import LabShell from './LabShell'

afterEach(cleanup)

describe('LabShell keys', () => {
  it('has history, Ctrl keys and runs a pasted block in order', async () => {
    const run = vi.fn(async (line) => ({ ok: true, lines: [`ran ${line}`] }))
    render(<LabShell run={run} testPrefix="t" />)
    const input = screen.getByTestId('t-shell-input')
    fireEvent.paste(input, { clipboardData: { getData: () => 'git status\ngit log\n' } })
    await waitFor(() => expect(screen.getByTestId('t-shell-output').textContent).toContain('ran git log'))
    expect(run.mock.calls.map((c) => c[0])).toEqual(['git status', 'git log'])
    await waitFor(() => expect(input.readOnly).toBe(false))
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    expect(input.value).toBe('git log')
    fireEvent.keyDown(input, { key: 'r', ctrlKey: true })
    fireEvent.keyDown(input, { key: 'u', ctrlKey: true })
    expect(input.value).toBe('')
    fireEvent.change(input, { target: { value: 'half typed' } })
    fireEvent.keyDown(input, { key: 'c', ctrlKey: true })
    expect(screen.getByTestId('t-shell-output').textContent).toContain('half typed^C')
    fireEvent.keyDown(input, { key: 'l', ctrlKey: true })
    expect(screen.getByTestId('t-shell-output').textContent).toBe('')
  })
})
