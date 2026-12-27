import { describe, it, expect } from 'vitest'
import { capLines, MAX_OUTPUT_LINES } from './capLines'

describe('capLines', () => {
  it('returns a short list untouched', () => {
    const lines = ['a', 'b']
    expect(capLines(lines)).toBe(lines)
  })

  it('keeps only the newest entries', () => {
    const lines = Array.from({ length: MAX_OUTPUT_LINES + 5 }, (_, i) => i)
    const capped = capLines(lines)
    expect(capped).toHaveLength(MAX_OUTPUT_LINES)
    expect(capped[0]).toBe(5)
    expect(capped.at(-1)).toBe(MAX_OUTPUT_LINES + 4)
  })
})
