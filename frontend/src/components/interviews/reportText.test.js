import { describe, expect, it } from 'vitest'
import { reportText } from './reportText'

describe('scorecard wording', () => {
  it('is Hindi or Telugu for those rounds and English otherwise', () => {
    expect(reportText('hi')('Overall')).toBe('कुल')
    expect(reportText('te')('Strengths')).toBe('బలాలు')
    expect(reportText('en')('Overall')).toBe('Overall')
    expect(reportText('hi')('Something new')).toBe('Something new')
  })
})
