import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createChunkPlayer, defaultGapAfter } from './chunkQueue'

beforeEach(() => { vi.useFakeTimers() })

// Advance in small steps so timers created by promise continuations land at the right fake time.
async function tick(ms, step = 10) {
  for (let t = 0; t < ms; t += step) await vi.advanceTimersByTimeAsync(Math.min(step, ms - t))
}
afterEach(() => { vi.useRealTimers() })

const chunks = (...t) => t.map((text) => ({ text, pauseBefore: 0 }))

function harness(over = {}) {
  const log = []
  const speakChunk = vi.fn(async (text) => { log.push(`say:${text}`); await new Promise((r) => setTimeout(r, 100)); return true })
  const player = createChunkPlayer({ speakChunk, ...over })
  return { log, speakChunk, player }
}

describe('createChunkPlayer', () => {
  it('plays chunks in order with a gap between them (none after the last)', async () => {
    const { log, player } = harness({ gapAfter: () => 300 })
    const done = player.play({ chunks: chunks('One.', 'Two?', 'Three.') })
    await vi.advanceTimersByTimeAsync(100)          // One. finished
    expect(log).toEqual(['say:One.'])
    await vi.advanceTimersByTimeAsync(299)
    expect(log).toEqual(['say:One.'])               // still in the gap
    await vi.advanceTimersByTimeAsync(1)
    expect(log).toEqual(['say:One.', 'say:Two?'])
    await vi.advanceTimersByTimeAsync(100 + 300 + 100)
    const r = await done
    expect(log).toEqual(['say:One.', 'say:Two?', 'say:Three.'])
    expect(r).toMatchObject({ status: 'completed', spokenCount: 3 })
  })

  it('waits pause_ms_before (leadMs) before the first word and honours per-chunk pauses', async () => {
    const { log, player } = harness({ gapAfter: () => 0 })
    const done = player.play({ leadMs: 800, chunks: [{ text: 'A.', pauseBefore: 0 }, { text: 'B.', pauseBefore: 500 }] })
    await tick(790)
    expect(log).toEqual([])
    await tick(20)
    expect(log).toEqual(['say:A.'])
    await tick(100 + 480)
    expect(log).toEqual(['say:A.'])          // 500 ms per-chunk pause not over yet
    await tick(40)
    expect(log).toEqual(['say:A.', 'say:B.'])
    await tick(200)
    expect((await done).status).toBe('completed')
  })

  it('never speaks while the mic is capturing: waits for it to close', async () => {
    let busy = true
    const { log, player } = harness({ isMicBusy: () => busy })
    const done = player.play({ chunks: chunks('Hello.') })
    await vi.advanceTimersByTimeAsync(600)
    expect(log).toEqual([])
    busy = false
    await vi.advanceTimersByTimeAsync(150)
    expect(log).toEqual(['say:Hello.'])
    await vi.advanceTimersByTimeAsync(200)
    expect((await done).status).toBe('completed')
  })

  it('gives up with mic_busy (and says nothing) if the mic never closes', async () => {
    const { log, player } = harness({ isMicBusy: () => true, maxMicWaitMs: 500 })
    const done = player.play({ chunks: chunks('Hello.') })
    await vi.advanceTimersByTimeAsync(2000)
    expect(await done).toMatchObject({ status: 'mic_busy', spokenCount: 0 })
    expect(log).toEqual([])
  })

  it('cancel() during a gap stops immediately and resume() restarts at the next sentence', async () => {
    const { log, player } = harness({ gapAfter: () => 500 })
    const done = player.play({ chunks: chunks('One.', 'Two.', 'Three.') })
    await vi.advanceTimersByTimeAsync(150)          // One. done, in gap
    player.cancel()
    const r = await done
    expect(r.status).toBe('cancelled')
    expect(player.remainingCount()).toBe(2)
    const resumed = player.resume()
    await vi.advanceTimersByTimeAsync(2000)
    expect((await resumed).status).toBe('completed')
    expect(log).toEqual(['say:One.', 'say:Two.', 'say:Three.'])
  })

  it('cancel() mid-sentence re-says the interrupted sentence on resume', async () => {
    const { log, player } = harness({ gapAfter: () => 0 })
    const done = player.play({ chunks: chunks('One.', 'Two.', 'Three.') })
    await tick(150)          // One. done, Two. started
    player.cancel()
    await tick(200)          // (the real engine stops the audio, ending the in-flight utterance)
    const r = await done
    expect(r).toMatchObject({ status: 'cancelled', interruptedIndex: 1 })
    const resumed = player.resume()
    await vi.advanceTimersByTimeAsync(1000)
    await resumed
    expect(log).toEqual(['say:One.', 'say:Two.', 'say:Two.', 'say:Three.'])
  })

  it('reports failed when the first chunk cannot play, and skips an isolated later failure', async () => {
    const a = createChunkPlayer({ speakChunk: async () => false, gapAfter: () => 0 })
    const pa = a.play({ chunks: chunks('x', 'y') })
    await vi.advanceTimersByTimeAsync(10)
    expect((await pa).status).toBe('failed')
    let n = 0
    const b = createChunkPlayer({ speakChunk: async () => (++n !== 2), gapAfter: () => 0 })
    const pb = b.play({ chunks: chunks('x', 'y', 'z') })
    await vi.advanceTimersByTimeAsync(10)
    expect(await pb).toMatchObject({ status: 'completed', spokenCount: 2 })
  })

  it('prefetches the next chunk while the current one plays (server TTS)', async () => {
    const order = []
    const player = createChunkPlayer({
      prepare: async (t) => { order.push(`prep:${t}`); return t },
      speakChunk: async (t) => { order.push(`say:${t}`); await new Promise((r) => setTimeout(r, 50)); return true },
      gapAfter: () => 0,
    })
    const done = player.play({ chunks: chunks('a', 'b') })
    await vi.advanceTimersByTimeAsync(500)
    await done
    expect(order.indexOf('prep:b')).toBeLessThan(order.indexOf('say:b'))
    expect(order.indexOf('prep:b')).toBeLessThan(order.indexOf('say:a') + 1) // fetched while a plays, not after
  })

  it('looks two chunks ahead, one synthesis at a time, so a short chunk never leaves a gap', async () => {
    const log = []
    const player = createChunkPlayer({
      prepare: async (t) => { log.push(`start:${t}`); await new Promise((r) => setTimeout(r, 10)); log.push(`done:${t}`); return t },
      speakChunk: async (t) => { log.push(`say:${t}`); await new Promise((r) => setTimeout(r, 100)); return true },
      gapAfter: () => 0,
    })
    const done = player.play({ chunks: chunks('a', 'b', 'c', 'd') })
    await vi.advanceTimersByTimeAsync(50) // a is playing
    expect(log).toContain('start:c')      // two ahead of the chunk playing
    expect(log).not.toContain('start:d')  // but no further
    expect(log.indexOf('start:c')).toBeGreaterThan(log.indexOf('done:b')) // sequential, b first
    await vi.advanceTimersByTimeAsync(1000)
    expect((await done).status).toBe('completed')
    expect(log.filter((e) => e.startsWith('say:'))).toEqual(['say:a', 'say:b', 'say:c', 'say:d'])
  })

  it('does not keep synthesising after cancel()', async () => {
    const started = []
    const player = createChunkPlayer({
      prepare: async (t) => { started.push(t); await new Promise((r) => setTimeout(r, 10)); return t },
      speakChunk: async () => { await new Promise((r) => setTimeout(r, 100)); return true },
      gapAfter: () => 0,
    })
    const done = player.play({ chunks: chunks('a', 'b', 'c', 'd') })
    await vi.advanceTimersByTimeAsync(5)
    player.cancel()
    await vi.advanceTimersByTimeAsync(1000)
    await done
    expect(started).not.toContain('d')
  })

  it('a second play() supersedes the first', async () => {
    const { log, player } = harness({ gapAfter: () => 0 })
    const first = player.play({ chunks: chunks('Old one.', 'Old two.') })
    await vi.advanceTimersByTimeAsync(50)
    const second = player.play({ chunks: chunks('New.') })
    await vi.advanceTimersByTimeAsync(1000)
    expect((await first).status).toBe('cancelled')
    expect((await second).status).toBe('completed')
    expect(log).not.toContain('say:Old two.')
  })
})

describe('defaultGapAfter', () => {
  it('pauses longer after a question than after a comma, deterministically', () => {
    expect(defaultGapAfter('Really?', 0)).toBeGreaterThan(defaultGapAfter('well,', 0))
    expect(defaultGapAfter('Ok.', 3)).toBe(defaultGapAfter('Ok.', 3))
  })
})

describe('createChunkPlayer with stopOnFailure: no sentence is skipped', () => {
  it('tries a failed sentence again and carries on when that works', async () => {
    const said = []
    let failures = 1
    const player = createChunkPlayer({
      speakChunk: async (t) => { if (t === 'y' && failures-- > 0) return false; said.push(t); return true },
      gapAfter: () => 0, stopOnFailure: true,
    })
    const done = player.play({ chunks: chunks('x', 'y', 'z') })
    await tick(100)
    expect(await done).toMatchObject({ status: 'completed', spokenCount: 3 })
    expect(said).toEqual(['x', 'y', 'z'])
  })

  it('stops at a sentence that will not play, and resume() starts from it', async () => {
    const said = []
    let broken = true
    const player = createChunkPlayer({
      speakChunk: async (t) => { if (broken && t === 'y') return false; said.push(t); return true },
      gapAfter: () => 0, stopOnFailure: true,
    })
    const done = player.play({ chunks: chunks('x', 'y', 'z') })
    await tick(100)
    expect(await done).toMatchObject({ status: 'partial', spokenCount: 1, interruptedIndex: 1 })
    expect(said).toEqual(['x'])
    expect(player.remainingCount()).toBe(2)
    broken = false
    const resumed = player.resume()
    await tick(100)
    expect((await resumed).status).toBe('completed')
    expect(said).toEqual(['x', 'y', 'z'])
  })
})
