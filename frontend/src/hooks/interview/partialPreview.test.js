import { describe, expect, it, vi } from 'vitest'
import { createPartialPreview } from './segmentedStt'

const flush = () => new Promise((r) => setTimeout(r, 0))
const args = (over) => ({ now: 5000, pieceStartedAt: 0, speaking: true, queueIdle: true, peek: () => ({ blob: 'b', mimeType: 'audio/webm' }), ...over })

describe('live preview of speech', () => {
  it('shows words for a long piece, one request at a time, and drops a late one after a cut', async () => {
    let answer
    const transcribe = vi.fn(() => new Promise((r) => { answer = r }))
    const show = vi.fn()
    const preview = createPartialPreview({ transcribe, show, clock: () => 0 })
    preview.tick(args({ now: 1000 }))
    preview.tick(args({ speaking: false }))
    preview.tick(args({ queueIdle: false }))
    await flush()
    expect(transcribe).not.toHaveBeenCalled()
    preview.tick(args())
    preview.tick(args({ now: 9000 }))
    await flush()
    expect(transcribe).toHaveBeenCalledTimes(1)
    answer({ transcript: 'hello' })
    await flush()
    expect(show).toHaveBeenCalledWith('hello')
    preview.tick(args({ now: 10000 }))
    await flush()
    preview.discard()
    answer({ transcript: 'late' })
    await flush()
    expect(show).toHaveBeenCalledTimes(1)
  })

  it('stops asking a machine that is too slow', async () => {
    let now = 0
    const transcribe = vi.fn(async () => { now += 4000; return { transcript: 'x' } })
    const preview = createPartialPreview({ transcribe, show: vi.fn(), clock: () => now })
    preview.tick(args())
    await flush()
    preview.tick(args({ now: 20000 }))
    await flush()
    expect(transcribe).toHaveBeenCalledTimes(1)
  })
})
