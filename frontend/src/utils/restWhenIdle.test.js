// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { restWhenIdle } from './restWhenIdle'

const resting = () => document.documentElement.classList.contains('fx-rest')

describe('restWhenIdle', () => {
  let stop
  beforeEach(() => { vi.useFakeTimers(); window.history.pushState({}, '', '/dashboard') })
  afterEach(() => { stop(); vi.useRealTimers() })

  it('rests after a quiet spell and wakes on input', () => {
    stop = restWhenIdle(window, 1000)
    vi.advanceTimersByTime(900)
    window.dispatchEvent(new Event('pointermove'))
    vi.advanceTimersByTime(900)
    expect(resting()).toBe(false)
    vi.advanceTimersByTime(200)
    expect(resting()).toBe(true)
    window.dispatchEvent(new Event('keydown'))
    expect(resting()).toBe(false)
  })

  it('leaves an interview moving', () => {
    window.history.pushState({}, '', '/interviews/room/1')
    stop = restWhenIdle(window, 1000)
    vi.advanceTimersByTime(5000)
    window.dispatchEvent(new Event('blur'))
    expect(resting()).toBe(false)
  })
})
