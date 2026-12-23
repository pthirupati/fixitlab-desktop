import { describe, it, expect } from 'vitest'
import { formatRunResult } from './PlaygroundDetail'

// Code and SQL playgrounds showed nothing: the page only read `output`, `error` and `message`.
describe('playground results', () => {
  it('shows program output from the code runners', () => {
    expect(formatRunResult({ ok: true, exit_code: 0, stdout: '42\n', stderr: '' })).toBe('42')
    expect(formatRunResult({ ok: false, exit_code: 1, stdout: '', stderr: 'NameError' })).toBe('NameError')
    expect(formatRunResult({ ok: true, exit_code: 0, stdout: '', stderr: '' })).toBe('(no output, exit code 0)')
  })
  it('shows SQL rows, including NULLs', () => {
    expect(formatRunResult({ ok: true, columns: ['a', 'b'], rows: [[1, null]], rowcount: 1 })).toBe('a | b\n1 | NULL\n(1 row)')
  })
  it('keeps terminal output and plain messages', () => {
    expect(formatRunResult({ output: 'root' })).toBe('root')
    expect(formatRunResult({ message: 'Enter a SQL statement.' })).toBe('Enter a SQL statement.')
  })
})
