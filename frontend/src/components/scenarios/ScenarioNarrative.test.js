import { describe, expect, it } from 'vitest'
import { parseScenarioSections } from './ScenarioNarrative'

describe('parseScenarioSections', () => {
  it('splits upper-case headings and leaves "impact:" in prose alone', () => {
    const s = parseScenarioSections('CONTEXT: A ticket. Business impact: users blocked. ENVIRONMENT: one node. SYMPTOM / STARTING STATE: online.')
    expect(Object.keys(s)).toEqual(['context', 'environment', 'symptom / starting state'])
    expect(s.context).toBe('A ticket. Business impact: users blocked.')
  })

  it('still reads briefs written with title-case headings', () => {
    expect(Object.keys(parseScenarioSections('Context: a. Impact: b.'))).toEqual(['context', 'impact'])
  })

  it('returns null for plain prose', () => {
    expect(parseScenarioSections('Just fix it.')).toBeNull()
  })
})
