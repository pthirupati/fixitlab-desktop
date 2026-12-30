import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'

const css = readFileSync(new URL('./index.css', import.meta.url), 'utf8')

/** The custom properties of one theme block, as RGB triples. */
function theme(selector) {
  const start = css.indexOf(selector)
  const block = css.slice(start, css.indexOf('\n}', start))
  return Object.fromEntries([...block.matchAll(/--([\w-]+):\s+(\d+)\s+(\d+)\s+(\d+);/g)].map((m) => [m[1], m.slice(2).map(Number)]))
}

const luminance = (rgb) => {
  const [r, g, b] = rgb.map((v) => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
const ratio = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

const WHITE = [255, 255, 255]
const dark = theme('[data-theme="dark"] {')
const light = theme('[data-theme="light"] {')

describe('theme contrast (WCAG AA)', () => {
  it.each([['dark', dark], ['light', light]])('white text on the %s primary button', (_name, t) => {
    expect(ratio(WHITE, t['btn-from'])).toBeGreaterThanOrEqual(4.5)
    expect(ratio(WHITE, t['btn-to'])).toBeGreaterThanOrEqual(4.5)
  })

  it('accent text on white in the light theme', () => {
    for (const name of ['a-cyan', 'a-green', 'a-amber', 'a-red', 'a-purple', 'a-blue']) {
      expect(ratio(WHITE, light[name]), name).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('meaningful icons (surface-500) against cards in the dark theme', () => {
    expect(ratio(dark['s-500'], dark['s-800'])).toBeGreaterThanOrEqual(3)
  })
})
