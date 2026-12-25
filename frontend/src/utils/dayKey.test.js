import { describe, expect, it } from 'vitest'
import { localDayKey } from './dayKey'

describe('localDayKey', () => {
  it('uses the local calendar day, at both ends of the day', () => {
    expect(localDayKey(new Date(2026, 2, 5, 0, 10))).toBe('2026-03-05')
    expect(localDayKey(new Date(2026, 2, 5, 23, 50))).toBe('2026-03-05')
  })

  it('keeps a date-only string as it is', () => {
    expect(localDayKey('2026-03-05')).toBe('2026-03-05')
  })

  it('returns nothing for an unreadable value', () => {
    expect(localDayKey('not a date')).toBe('')
  })
})
