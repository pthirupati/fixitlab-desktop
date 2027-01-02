// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'
import { SECTIONS, locate } from './sections'
import SectionTabs from './SectionTabs'
import { loadPaletteItems } from '../../desktop/shell/paletteItems'

// Only the fixed page list matters here: the fetched lists are left to fail.
vi.mock('../../api/client', () => ({ default: { get: vi.fn(() => Promise.reject(new Error('no engine'))) } }))

const here = path.dirname(fileURLToPath(import.meta.url))
const router = fs.readFileSync(path.join(here, '../../router/AppRouter.jsx'), 'utf8')
const routes = [...router.matchAll(/<Route path="(\/[^"*]*)"/g)].map((m) => m[1])

describe('main menu', () => {
  afterEach(() => cleanup())

  it('has seven groups and no technology in it', () => {
    expect(SECTIONS.map((s) => s.label)).toEqual(['Home', 'Learn', 'Practice', 'Company', 'Interview', 'Progress', 'Settings'])
  })

  it('places every screen of the app in a group', () => {
    // The two lab screens are full-screen and reached from a lab.
    const outside = ['/lab/:sessionId', '/vmware/:sessionId', '/vmware-sim']
    const lost = routes.filter((r) => !outside.includes(r) && !locate(r.replace(/:\w+/g, 'x')).section)
    expect(lost).toEqual([])
  })

  it('offers every tab in the command palette too', async () => {
    const known = new Set((await loadPaletteItems()).map((i) => i.to))
    const missing = SECTIONS.flatMap((s) => [s.to, ...s.pages.map((p) => p.path)]).filter((to) => !known.has(to))
    expect(missing).toEqual([])
  })

  it('marks the tab the address sits under', () => {
    render(<MemoryRouter initialEntries={['/tutorials/learn/linux-permissions']}><SectionTabs /></MemoryRouter>)
    expect(screen.getByRole('navigation', { name: 'Learn pages' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Tutorials' }).getAttribute('aria-current')).toBe('page')
    expect(locate('/profile').section.key).toBe('settings')
  })
})
