import { describe, expect, it } from 'vitest'
import { isWorkScreen, takesUpdateCard } from './quietScreens'

describe('floating cards stay off lessons and labs', () => {
  it('shows the update card only on Home and Settings', () => {
    expect(['/', '/desktop'].map(takesUpdateCard)).toEqual([true, true])
    expect(['/lab/1', '/tutorials/learn/x', '/scenarios', '/dashboard'].map(takesUpdateCard)).toEqual([false, false, false, false])
  })

  it('knows the screens where someone is working', () => {
    for (const p of ['/lab/1', '/tutorials/learn/x', '/vmware/1', '/vmware-sim', '/kubernetes', '/interviews/room/2']) {
      expect(isWorkScreen(p), p).toBe(true)
    }
    for (const p of ['/', '/desktop', '/scenarios', '/tutorials', '/projects', '/interviews']) {
      expect(isWorkScreen(p), p).toBe(false)
    }
  })
})
