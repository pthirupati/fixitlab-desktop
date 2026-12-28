import { describe, it, expect } from 'vitest'
import { evaluateSum } from './RemainingApps'

describe('Windows calculator', () => {
  it('follows operator precedence without eval', () => {
    expect(evaluateSum('2+3*4')).toBe('14')
    expect(evaluateSum('10/4-1')).toBe('1.5')
    expect(evaluateSum('0.1+0.2')).toBe('0.3')
  })
  it('shows Error instead of throwing', () => {
    for (const bad of ['5+', '*2', '1/0', '1..2']) expect(evaluateSum(bad)).toBe('Error')
  })
})
