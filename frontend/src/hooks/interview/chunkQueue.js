// Sequential playback of the interviewer's sentence chunks.
//
// - plays chunks one after another with a punctuation-aware, deterministic gap
// - honours an optional leading pause (backend `pause_ms_before`)
// - never speaks while the microphone is capturing (echo / feedback loop)
// - cancel() stops instantly (barge-in, mute, unmount) and records where we
//   were cut off so the caller can resume from that sentence
// - optional prepare(): start fetching chunk i+1 (server TTS) while chunk i plays

export function defaultGapAfter(chunk, index = 0) {
  const last = (chunk || '').trim().slice(-1)
  let gap = 220
  if (last === '?') gap = 420
  else if (last === '!' || last === '.') gap = 300
  else if (last === ',' || last === ';' || last === ':') gap = 160
  // Deterministic jitter (+-30 ms) so the cadence is not metronomic yet tests are stable.
  return gap + (((index * 37) % 61) - 30)
}

const wait = (ms, timers) => new Promise((resolve) => {
  const id = setTimeout(() => { timers.delete(id); resolve(true) }, Math.max(0, ms))
  timers.set(id, resolve)
})

/**
 * @param {object} o
 * @param {(text:string, ctx:{index:number, prepared:any}) => Promise<boolean>} o.speakChunk resolves true if audio actually played
 * @param {() => boolean} [o.isMicBusy]
 * @param {(text:string, index:number) => Promise<any>} [o.prepare]
 * @param {(chunk:string, index:number) => number} [o.gapAfter]
 * @param {number} [o.lookahead] how many chunks ahead of the one playing may be synthesised (sequentially, one request at a time)
 * @param {number} [o.maxMicWaitMs] how long to wait for the mic to close before giving up
 * @param {(e:{type:string, index?:number}) => void} [o.onEvent]
 * @param {boolean} [o.stopOnFailure] a sentence that will not play is tried once more, then playback stops there
 *        (status 'partial', or 'failed' for the first) so that resume() starts from it: nothing is skipped in silence
 */
export function createChunkPlayer({
  speakChunk, isMicBusy = () => false, prepare = null, gapAfter = defaultGapAfter,
  maxMicWaitMs = 1500, onEvent = () => {}, lookahead = 2, stopOnFailure = false,
}) {
  let token = 0
  let plan = []
  let nextIndex = 0
  let interruptedIndex = -1
  const timers = new Map()

  const clearTimers = () => {
    for (const [id, resolve] of timers) { clearTimeout(id); resolve(false) }
    timers.clear()
  }

  async function run(chunks, leadMs, startIndex = 0) {
    const my = ++token
    plan = chunks
    nextIndex = startIndex
    interruptedIndex = -1
    let spoken = 0
    const alive = () => my === token
    const result = (status) => ({ status, spokenCount: spoken, nextIndex, interruptedIndex })

    if (!chunks.length) return result('completed')
    if (leadMs > 0) {
      onEvent({ type: 'lead_pause' })
      await wait(leadMs, timers)
      if (!alive()) return result('cancelled')
    }

    const prepared = new Map()
    let playing = startIndex
    // One synthesis request in flight at a time, in order, at most `lookahead` chunks ahead of
    // the one playing. Depth 1 left a silent gap whenever a chunk (a short acknowledgement such
    // as "Mm-hm.") played for less time than the next chunk took to synthesise; running the
    // look-ahead sequentially keeps the next chunk first in line instead of competing with
    // later ones (Piper serialises concurrent requests anyway).
    const prep = (i) => {
      if (!prepare || i >= chunks.length || prepared.has(i)) return
      prepared.set(i, Promise.resolve(prepare(chunks[i].text, i)).catch(() => null).then((r) => {
        if (alive() && i + 1 <= playing + lookahead) prep(i + 1)
        return r
      }))
    }
    prep(startIndex)

    for (let i = startIndex; i < chunks.length; i++) {
      // Echo guard: never talk into an open microphone.
      let waited = 0
      while (isMicBusy()) {
        if (waited >= maxMicWaitMs) return result('mic_busy')
        await wait(100, timers)
        if (!alive()) return result('cancelled')
        waited += 100
      }
      const { text, pauseBefore = 0 } = chunks[i]
      if (pauseBefore > 0 && i > startIndex) {
        await wait(pauseBefore, timers)
        if (!alive()) return result('cancelled')
      }
      nextIndex = i
      playing = i
      prep(i + 1)
      const pre = prepared.has(i) ? await prepared.get(i) : null
      if (!alive()) { interruptedIndex = i; return result('cancelled') }
      onEvent({ type: 'chunk_start', index: i })
      let played = false
      try { played = await speakChunk(text, { index: i, prepared: pre }) } catch { played = false }
      if (!alive()) { interruptedIndex = i; return result('cancelled') }
      if (!played && stopOnFailure && i > startIndex) {   // a first sentence that fails is handled below
        try { played = await speakChunk(text, { index: i, prepared: null }) } catch { played = false }
        if (!alive()) { interruptedIndex = i; return result('cancelled') }
        if (!played) { interruptedIndex = i; return result('partial') }
      }
      onEvent({ type: 'chunk_end', index: i })
      if (played) spoken += 1
      else if (spoken === 0 && i === startIndex) return result('failed')
      nextIndex = i + 1
      if (i < chunks.length - 1) {
        await wait(gapAfter(text, i), timers)
        if (!alive()) return result('cancelled')
      }
    }
    return result('completed')
  }

  return {
    play: ({ chunks, leadMs = 0 }) => run(chunks, leadMs, 0),
    /** Continue from the sentence that was cut off (or the next unspoken one). */
    resume: () => {
      const from = interruptedIndex >= 0 ? interruptedIndex : nextIndex
      if (from >= plan.length) return Promise.resolve({ status: 'completed', spokenCount: 0, nextIndex: from, interruptedIndex: -1 })
      return run(plan, 0, from)
    },
    cancel() { token += 1; clearTimers() },
    remainingCount: () => Math.max(0, plan.length - (interruptedIndex >= 0 ? interruptedIndex : nextIndex)),
  }
}
