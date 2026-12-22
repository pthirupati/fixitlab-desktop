import { describe, expect, it } from 'vitest'
import { createSegmentCutter, createSegmentQueue, mergeSegments } from './segmentedStt'

describe('createSegmentCutter', () => {
  it('cuts after speech once the pause is long enough and the segment is long enough', () => {
    const c = createSegmentCutter({ pauseMs: 450, minSegMs: 2000 })
    c.reset(0)
    for (let t = 0; t <= 3000; t += 50) expect(c.observe(t, 'speech')).toBe(false)
    expect(c.observe(3050, 'quiet')).toBe(false)
    expect(c.observe(3300, 'quiet')).toBe(false)
    expect(c.observe(3500, 'quiet')).toBe(true) // 450 ms of quiet
    expect(c.hasPendingSpeech()).toBe(false)
  })

  it('never cuts mid-speech and a mid-level blip resets the pause', () => {
    const c = createSegmentCutter({ pauseMs: 400, minSegMs: 1000 })
    c.reset(0)
    c.observe(1000, 'speech')
    expect(c.observe(1100, 'quiet')).toBe(false)
    expect(c.observe(1300, 'mid')).toBe(false)   // breath / noise: restart the pause
    expect(c.observe(1400, 'quiet')).toBe(false)
    expect(c.observe(1700, 'quiet')).toBe(false)
    expect(c.observe(1800, 'quiet')).toBe(true)
  })

  it('does not cut a too-short segment, nor a silent one', () => {
    const c = createSegmentCutter({ pauseMs: 300, minSegMs: 2500 })
    c.reset(0)
    c.observe(100, 'speech')
    expect(c.observe(500, 'quiet')).toBe(false)
    expect(c.observe(900, 'quiet')).toBe(false) // pause ok but segment only 0.9 s
    const d = createSegmentCutter({ pauseMs: 300, minSegMs: 100 })
    d.reset(0)
    expect(d.observe(1000, 'quiet')).toBe(false)
    expect(d.observe(2000, 'quiet')).toBe(false) // no speech since the last cut
  })

  it('keeps cutting on later pauses', () => {
    const c = createSegmentCutter({ pauseMs: 300, minSegMs: 500 })
    c.reset(0)
    const cuts = []
    let t = 0
    for (let seg = 0; seg < 3; seg++) {
      for (let i = 0; i < 20; i++, t += 50) c.observe(t, 'speech')
      for (let i = 0; i < 10; i++, t += 50) if (c.observe(t, 'quiet')) cuts.push(t)
    }
    expect(cuts.length).toBe(3)
  })
})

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
