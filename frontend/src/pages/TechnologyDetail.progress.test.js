import { describe, expect, it } from 'vitest'
import { scoredProgressPct } from './TechnologyDetail'

describe('technology progress bar', () => {
  it('matches the scored-lab count printed next to it', () => {
    expect(scoredProgressPct({ completed: 0, total: 59 })).toBe(0)
    expect(scoredProgressPct({ completed: 59, total: 59 })).toBe(100)
    expect(scoredProgressPct(null)).toBe(0)
  })
})
