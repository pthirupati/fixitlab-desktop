import { describe, expect, it } from 'vitest'
import { createSegmentQueue, mergeSegments } from './segmentedStt'

describe('createSegmentQueue / mergeSegments', () => {
  it('transcribes in order, one at a time, passing the previous text as context', async () => {
    const calls = []
    let inFlight = 0
    let maxInFlight = 0
    const q = createSegmentQueue({
      transcribe: async (blob, mime, ctx) => {
        inFlight += 1; maxInFlight = Math.max(maxInFlight, inFlight)
        calls.push({ blob, ctx })
        await new Promise((r) => setTimeout(r, blob === 'a' ? 20 : 1))
        inFlight -= 1
        return { transcript: blob === 'a' ? 'first part' : 'second part', confidence: blob === 'a' ? 0.9 : 0.6 }
      },
    })
    q.push('a', 'audio/webm')
    q.push('b', 'audio/webm')
    const res = await q.finish()
    expect(maxInFlight).toBe(1)
    expect(calls.map((c) => c.ctx)).toEqual(['', 'first part'])
    const m = mergeSegments(res)
    expect(m.text).toBe('first part second part')
    expect(m.confidence).toBe(0.6)
    expect(m.okCount).toBe(2)
  })

  it('records a failed segment without losing the others', async () => {
    const q = createSegmentQueue({
      transcribe: async (blob) => { if (blob === 'bad') throw Object.assign(new Error('down'), { code: 'stt_unavailable' }); return { transcript: `ok ${blob}`, confidence: 0.8 } },
    })
    q.push('x', 'm'); q.push('bad', 'm'); q.push('y', 'm')
    const m = mergeSegments(await q.finish())
    expect(m.text).toBe('ok x ok y')
    expect(m.failedCount).toBe(1)
    expect(m.firstError.code).toBe('stt_unavailable')
  })

  it('empty queue merges to nothing', async () => {
    const q = createSegmentQueue({ transcribe: async () => ({}) })
    const m = mergeSegments(await q.finish())
    expect(m.text).toBe('')
    expect(m.okCount).toBe(0)
  })
})
