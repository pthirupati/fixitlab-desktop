// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { renderHook, cleanup, act } from '@testing-library/react'

const api = vi.hoisted(() => ({ connectivity: vi.fn() }))
vi.mock('./api', () => ({ desktopApi: api }))

import { useConnectivity, resetConnectivityCache, POLL_MS } from './ConnectionBadge'

const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })

describe('how often the update site is contacted', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    resetConnectivityCache()
    api.connectivity.mockReset().mockResolvedValue({ update_service: true, internet: true })
  })
  afterEach(() => { cleanup(); vi.useRealTimers() })

  it('is once per interval, however many screens ask or the window is shown again', async () => {
    renderHook(() => useConnectivity())
    await flush()
    const second = renderHook(() => useConnectivity())
    await flush()
    act(() => { document.dispatchEvent(new Event('visibilitychange')) })
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS - 1000) })
    expect(second.result.current.online).toBe(true)
    expect(api.connectivity).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
    expect(api.connectivity).toHaveBeenCalledTimes(2)
  })

  it('checks at once when asked, or when the network comes back', async () => {
    const hook = renderHook(() => useConnectivity())
    await flush()
    await act(async () => { await hook.result.current.recheck() })
    act(() => { window.dispatchEvent(new Event('online')) })
    await flush()
    expect(api.connectivity).toHaveBeenCalledTimes(3)
  })
})
