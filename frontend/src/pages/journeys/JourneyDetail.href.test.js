import { describe, it, expect } from 'vitest'
import { stepReferenceHref } from './JourneyDetail'

describe('journey step reference destinations', () => {
  it('sends a tutorial_course (a COURSE slug) to the filtered catalog, not the single-tutorial 404', () => {
    expect(stepReferenceHref({ kind: 'tutorial_course', slug: 'linux-sysadmin-zero-hero' }))
      .toBe('/tutorials?course=linux-sysadmin-zero-hero')
  })
  it('keeps the direct routes for scenarios, projects and certifications', () => {
    expect(stepReferenceHref({ kind: 'scenario', slug: 'broken-nginx' })).toBe('/scenarios/broken-nginx')
    expect(stepReferenceHref({ kind: 'project', slug: 'p1' })).toBe('/projects/p1')
    expect(stepReferenceHref({ kind: 'certification', slug: 'rhcsa' })).toBe('/certifications/rhcsa')
  })
})
