import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import usePageHidden from './usePageHidden'

const setVisibility = (value) => {
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(value)
  act(() => { document.dispatchEvent(new Event('visibilitychange')) })
}

describe('usePageHidden', () => {
  afterEach(() => vi.restoreAllMocks())

  it('follows the page visibility', () => {
    const { result } = renderHook(() => usePageHidden())
    expect(result.current).toBe(false)
    setVisibility('hidden')
    expect(result.current).toBe(true)
    setVisibility('visible')
    expect(result.current).toBe(false)
  })
})
