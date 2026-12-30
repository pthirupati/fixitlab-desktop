// @ts-check
// Every diagram in the website's lessons draws with the Mermaid file the site ships (site/vendor/).
const fs = require('node:fs')
const path = require('node:path')
const { test, expect } = require('@playwright/test')

const SITE = path.join(__dirname, '../../../site')

// Lessons whose diagram source is already invalid (reserved words `call` and `class` as node names, and `-.x` for
// `-.-x`). Remove each name once its source under backend/apps/tutorials/ is corrected and site/data rebuilt.
const KNOWN_BROKEN = [
  'fde-zero-hero.json', 'guides-python.json', 'nvidia-gpu-track.json', 'openstack-track.json', 'shell-scripting-track.json',
]

function diagrams() {
  const found = []
  const walk = (value, where) => {
    if (typeof value === 'string') {
      for (const m of value.matchAll(/```mermaid\n([\s\S]*?)```/g)) found.push({ where, source: m[1] })
    } else if (value && typeof value === 'object') {
      for (const inner of Object.values(value)) walk(inner, where)
    }
  }
  const folder = path.join(SITE, 'data/tutorials')
  for (const file of fs.readdirSync(folder)) walk(JSON.parse(fs.readFileSync(path.join(folder, file), 'utf8')), file)
  return found
}

test('every lesson diagram on the website renders', async ({ page }) => {
  const all = diagrams()
  expect(all.length).toBeGreaterThan(10)
  await page.setContent('<!doctype html><body></body>')
  await page.addScriptTag({ path: path.join(SITE, 'vendor/mermaid.min.js') })
  const failed = await page.evaluate(async (list) => {
    // As site/tutorials.js sets it up.
    window.mermaid.initialize({ startOnLoad: false, theme: 'base', securityLevel: 'strict', suppressErrorRendering: true })
    const out = []
    for (const [i, { where, source }] of list.entries()) {
      try {
        const { svg } = await window.mermaid.render(`mmd-${i}`, source)
        if (!svg.includes('<svg')) out.push(`${where}: no drawing`)
      } catch (e) { out.push(`${where}: ${String(e.message || e).slice(0, 200)}`) }
    }
    return out
  }, all)
  expect(failed.filter((f) => !KNOWN_BROKEN.some((name) => f.startsWith(`${name}:`)))).toEqual([])
})
