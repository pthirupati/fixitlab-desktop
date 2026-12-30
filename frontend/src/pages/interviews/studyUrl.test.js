import { describe, it, expect } from 'vitest'
import { studyUrl } from './InterviewReport'

describe('studyUrl', () => {
  it('rewrites links that filtered nothing', () => {
    expect(studyUrl('/technologies/linux?topic=system_design')).toBe('/scenarios?search=system+design')
    expect(studyUrl('/scenarios?mode=simulation')).toBe('/scenarios')
    expect(studyUrl('/technologies/linux')).toBe('/technologies/linux')
  })
})
