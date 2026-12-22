// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'

const rateHint = vi.fn()
const toastError = vi.fn()
vi.mock('../api/labs', () => ({ labApi: { rateHint: (...a) => rateHint(...a) } }))
vi.mock('react-hot-toast', () => ({ default: { error: (...a) => toastError(...a) } }))

import useHintFeedback from './useHintFeedback'

describe('useHintFeedback', () => {
  beforeEach(() => { rateHint.mockReset(); toastError.mockReset() })

  it('shows the vote immediately and persists it', async () => {
    let release
    rateHint.mockReturnValue(new Promise((r) => { release = r }))
    const { result } = renderHook(() => useHintFeedback('sess-1'))
    let p
    act(() => { p = result.current.mark(1, 'up') })
    expect(result.current.feedback[1]).toBe('up') // optimistic, server not answered yet
    expect(rateHint).toHaveBeenCalledWith('sess-1', 1, 'up')
    await act(async () => { release({}); await p })
    expect(result.current.feedback[1]).toBe('up')
    expect(toastError).not.toHaveBeenCalled()
  })

  it('rolls back and tells the user when the server rejects the vote', async () => {
    rateHint.mockRejectedValue(new Error('500'))
    const { result } = renderHook(() => useHintFeedback('sess-1'))
    await act(async () => { await result.current.mark(2, 'down') })
    expect(result.current.feedback[2]).toBe('')
    expect(toastError).toHaveBeenCalledTimes(1)
  })

  it('restores the earlier vote when changing it fails', async () => {
    rateHint.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('503'))
    const { result } = renderHook(() => useHintFeedback('s'))
    await act(async () => { await result.current.mark(1, 'up') })
    await act(async () => { await result.current.mark(1, 'down') })
    expect(result.current.feedback[1]).toBe('up')
  })

  it('clicking the active thumb retracts the vote via an empty value', async () => {
    rateHint.mockResolvedValue({})
    const { result } = renderHook(() => useHintFeedback('s'))
    await act(async () => { await result.current.mark(1, 'up') })
    await act(async () => { await result.current.mark(1, 'up') })
    expect(rateHint).toHaveBeenLastCalledWith('s', 1, '')
    expect(result.current.feedback[1]).toBe('')
  })

  it('seeds saved votes from the hints payload without overriding fresh clicks', async () => {
    rateHint.mockResolvedValue({})
    const { result } = renderHook(() => useHintFeedback('s'))
    await act(async () => { await result.current.mark(2, 'down') })
    act(() => result.current.seed([{ order: 1, feedback: 'up' }, { order: 2, feedback: 'up' }, { order: 3, feedback: '' }]))
    expect(result.current.feedback).toMatchObject({ 1: 'up', 2: 'down' })
  })
})
