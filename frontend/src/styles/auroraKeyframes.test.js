import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'

const css = readFileSync(new URL('./index.css', import.meta.url), 'utf8')

describe('aurora background animation', () => {
  it('animates .aurora-bg with opacity/filter only, never a transform that shifts the section sideways', () => {
    const rule = css.match(/\n\.aurora-bg\s*\{[^}]*animation:\s*([\w-]+)/)
    expect(rule).not.toBeNull()
    const name = rule[1]
    const frames = css.match(new RegExp(`@keyframes\\s+${name}\\s*\\{([\\s\\S]*?)\\n\\}`))
    expect(frames).not.toBeNull()
    expect(frames[1]).not.toMatch(/transform/)
    // and the name must not be shared with the transform-based ::before drift
    expect(name).not.toBe('aurora-shift')
  })
})
