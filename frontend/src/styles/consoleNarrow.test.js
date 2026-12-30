import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import * as csstree from 'css-tree'

// The consoles had no narrow-width layout at all. Guard the shared rules and that they still match real class names.
const read = (name) => readFileSync(fileURLToPath(new URL(name, import.meta.url)), 'utf8')

function narrowSelectors(css) {
  const out = []
  csstree.walk(csstree.parse(css), {
    visit: 'Atrule',
    enter(atrule) {
      if (atrule.name !== 'media' || !/max-width/.test(csstree.generate(atrule.prelude))) return
      csstree.walk(atrule.block, {
        visit: 'Rule',
        enter(rule) { out.push(...csstree.generate(rule.prelude).split(',')) },
      })
    },
  })
  return out
}

describe('console narrow-width layouts', () => {
  it('narrows and then stacks the shared sidebar, and wraps the lab bar', () => {
    const selectors = narrowSelectors(read('./lab-chrome.css'))
    expect(selectors).toContain('.sim-sidebar')
    expect(selectors).toContain('.lab-chrome-bar')
    expect(selectors.some((s) => s.startsWith(':has(') && s.includes('.sim-sidebar'))).toBe(true)
    expect(read('../components/sim/shared/SimSidebar.jsx')).toContain('sim-sidebar ')
    expect(read('../components/sim/shared/SimLabTasksPanel.jsx')).toContain('aria-label="Lab tasks"')
  })

  it('fits the Windows desktop and the VyOS dashboard', () => {
    expect(narrowSelectors(read('../components/windows/os/os.css'))).toEqual(expect.arrayContaining(['.winos-win', '.winos-startmenu']))
    expect(narrowSelectors(read('../components/vyos/vyos.css'))).toContain('.vyos-grid')
  })
})
