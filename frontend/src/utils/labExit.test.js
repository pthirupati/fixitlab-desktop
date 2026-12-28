import { describe, it, expect } from 'vitest'
import { labExitPath } from './labExit'

describe('labExitPath', () => {
  it('returns to the technology the lab was launched from', () => {
    expect(labExitPath({ launchTech: 'kubernetes', slug: 'k8s-crashloop' })).toBe('/technologies/kubernetes')
  })
  it('uses the technology of the session when the launch did not name one', () => {
    const sessionOrLab = { scenario: 'uuid-1', scenario_detail: { slug: 'x', technology: { slug: 'docker' } } }
    expect(labExitPath({ sessionOrLab })).toBe('/technologies/docker')
  })
  it('falls back to the scenario page, then the list, only without a technology', () => {
    expect(labExitPath({ slug: 'x' })).toBe('/scenarios/x')
    expect(labExitPath()).toBe('/scenarios')
  })
})
