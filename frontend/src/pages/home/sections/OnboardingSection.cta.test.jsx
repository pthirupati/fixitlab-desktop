// @vitest-environment jsdom
// The "Fix your first lab" CTA must open a lab a learner can actually start: its
// slug has to exist under scenarios/ and must not be retired (`is_active: false`).
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

vi.mock('framer-motion', () => ({
  motion: new Proxy({}, {
    get: () => ({ children, initial: _i, whileInView: _w, viewport: _v, variants: _va, ...rest }) => (
      <div {...rest}>{children}</div>
    ),
  }),
}))

import OnboardingSection from './OnboardingSection'

const SCENARIOS = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../../../scenarios')

// slug -> { active } resolved the way the seeder does (declared slug, else dir name).
function scenarioIndex() {
  const idx = new Map()
  for (const tech of fs.readdirSync(SCENARIOS)) {
    const techDir = path.join(SCENARIOS, tech)
    if (!fs.statSync(techDir).isDirectory()) continue
    for (const name of fs.readdirSync(techDir)) {
      const file = path.join(techDir, name, 'scenario.yaml')
      if (!fs.existsSync(file)) continue
      const text = fs.readFileSync(file, 'utf8')
      const declared = /^slug:\s*(\S+)/m.exec(text)
      idx.set(declared ? declared[1].replace(/['"]/g, '') : name, !/^is_active:\s*false\s*$/m.test(text))
    }
  }
  return idx
}

afterEach(cleanup)

describe('OnboardingSection first-lab CTA', () => {
  it('links every track to an existing, active scenario', () => {
    const idx = scenarioIndex()
    expect(idx.size).toBeGreaterThan(1000)
    render(
      <MemoryRouter>
        <OnboardingSection isAuthenticated />
      </MemoryRouter>,
    )
    const tracks = screen.getAllByRole('button')
    expect(tracks.length).toBeGreaterThanOrEqual(4)
    for (const btn of tracks) {
      fireEvent.click(btn)
      const link = screen.getByText('Open the lab').closest('a')
      const slug = link.getAttribute('href').replace('/scenarios/', '')
      expect(idx.has(slug), `${slug} does not exist`).toBe(true)
      expect(idx.get(slug), `${slug} is retired`).toBe(true)
    }
  })

  it('sends signed-out visitors to register, not to a lab', () => {
    render(
      <MemoryRouter>
        <OnboardingSection isAuthenticated={false} />
      </MemoryRouter>,
    )
    expect(screen.getByText('Open the lab').closest('a').getAttribute('href')).toBe('/register')
  })
})
