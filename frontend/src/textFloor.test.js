// No page text under 12px at the default text size, and sizes that follow the text size setting.
import { describe, expect, it } from 'vitest'
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'

const SRC = path.dirname(fileURLToPath(import.meta.url))
// Selectors that draw hardware to scale (rack faceplates, sleds, wall screens): a picture, not page text.
const DRAWING = /fx-dcw-sled-gpu|fx-dcw-rack-top|fx-dc-u-num|fx-dc-u-label|fx-dc-gpu-|dc-rack-pdu|dc-rack-empty|dc-server-u|dc-server-power|dc-noc-wall-label|dc-tablet-bezel-label/

function files(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const full = path.join(dir, e.name)
    if (e.isDirectory()) return files(full)
    return /\.(jsx?|css)$/.test(e.name) && !/\.test\./.test(e.name) ? [full] : []
  })
}

describe('smallest text', () => {
  const all = files(SRC).map((f) => [path.relative(SRC, f), fs.readFileSync(f, 'utf8')])

  it('uses no class under 12px, and no class size that ignores the text size setting', () => {
    const bad = all.flatMap(([f, s]) => (s.match(/text-\[(?:[0-9]|1[0-5])(?:\.[0-9]+)?px\]/g) ?? []).map((m) => `${f}: ${m}`))
    expect(bad).toEqual([])
  })

  it('has no style rule under 12px outside the hardware drawings', () => {
    const bad = []
    for (const [f, s] of all.filter(([name]) => name.endsWith('.css'))) {
      const lines = s.split('\n')
      let selector = ''
      lines.forEach((line, i) => {
        if (line.includes('{')) selector = line.split('{')[0].trim() || (lines[i - 1] ?? '').trim()
        for (const m of line.matchAll(/font-size:\s*([0-9]*\.?[0-9]+)(px|rem)/g)) {
          if (Number(m[1]) * (m[2] === 'rem' ? 16 : 1) < 12 && !DRAWING.test(selector)) bad.push(`${f}:${i + 1} ${m[0]}`)
        }
      })
    }
    expect(bad).toEqual([])
  })

  it('has no inline style under 12px', () => {
    const bad = all.flatMap(([f, s]) => s.split('\n')
      .filter((l) => (l.includes('style=') || l.includes('const MONO')) && /fontSize: (?:[0-9]|1[01])(?:\.[0-9]+)?(?![0-9.])|fontSize: '0\.[0-6]/.test(l))
      .map((l) => `${f}: ${l.trim().slice(0, 80)}`))
    expect(bad).toEqual([])
  })
})
