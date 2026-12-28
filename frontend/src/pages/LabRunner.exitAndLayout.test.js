// LabRunner is too large to mount here, so these check the wiring in its source.
import { describe, it, expect } from 'vitest'
import fs from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const read = (rel) => fs.readFile(path.join(HERE, rel), 'utf8')

describe('lab screen', () => {
  it('leaves a lab for its technology, not the list of every scenario', async () => {
    const src = await read('LabRunner.jsx')
    expect(src).not.toMatch(/navigate\(['"`]\/scenarios['"`]\)/)
    expect(await read('TechnologyDetail.jsx')).toContain('useLabReturnToast()')
  })

  it('gives the primary console no second copy of the lab toolbar', async () => {
    const src = await read('LabRunner.jsx')
    const props = src.slice(src.indexOf('const primarySimProps'), src.indexOf('const renderPrimarySim'))
    expect(props).not.toContain('...simChromeProps')
    expect(props).not.toContain('onExit:')
    expect(props).not.toContain('onToggleTerminal:')
  })

  it('stacks the lab screen above the app sidebar and keeps consoles beside the lab panel', async () => {
    expect(await read('../components/layout/MainLayout.jsx')).toContain("isFullscreenRoute ? 'z-[35]' : 'z-10'")
    const src = await read('LabRunner.jsx')
    expect(src).toMatch(/companionOverlayClass = 'absolute [^']*--lab-panel-left/)
  })
})
