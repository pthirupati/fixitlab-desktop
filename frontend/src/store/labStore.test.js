import { describe, it, expect, vi, afterEach } from 'vitest'
import { useLabStore } from './labStore'

describe('lab countdown', () => {
  afterEach(() => {
    useLabStore.getState().clearSession()
    vi.useRealTimers()
  })

  it('keeps wall-clock time when the timer runs late, and expires once', () => {
    vi.useFakeTimers()
    const onExpire = vi.fn()
    useLabStore.getState().startTimer(120, onExpire, 's1')
    vi.advanceTimersByTime(1000)
    expect(useLabStore.getState().timeRemaining).toBe(119)

    // A throttled window: the clock moves on a minute but only one tick runs.
    vi.setSystemTime(Date.now() + 60_000)
    vi.advanceTimersByTime(1000)
    expect(useLabStore.getState().timeRemaining).toBe(58)

    vi.setSystemTime(Date.now() + 600_000)
    vi.advanceTimersByTime(5000)
    expect(useLabStore.getState().timeRemaining).toBe(0)
    expect(onExpire).toHaveBeenCalledTimes(1)
  })
})
