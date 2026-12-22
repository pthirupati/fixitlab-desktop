// Near-real-time server STT without a streaming server.
//
// faster-whisper-server transcribes a whole file per request (its `stream` flag only
// streams the *output* segments), so a single end-of-turn upload makes the candidate wait
// for the full answer to be decoded (measured ~0.1-0.25x real time on the CPU Whisper
// small: a 20 s answer = 2-5 s of silence from the interviewer). Instead the room cuts the
// recording at natural pauses and transcribes each piece while the candidate is still
// finishing; at end-of-turn only the unsent tail (usually nothing) is left to decode.
//
// Pure helpers, no DOM/React: the hook feeds them mic levels and recorder blobs.

/**
 * Decides when to cut a segment: after real speech, once the mic has been quiet for
 * `pauseMs`, and the segment is at least `minSegMs` long (very short pieces transcribe badly).
 * Cuts never happen mid-speech, so no word is split.
 */
export function createSegmentCutter({ pauseMs = 450, minSegMs = 2500 } = {}) {
  let segStart = 0
  let speechSince = false
  let quietSince = null
  return {
    reset(now) { segStart = now; speechSince = false; quietSince = null },
    /** @param {number} now ms @param {'speech'|'quiet'|'mid'} state @returns {boolean} true = cut here */
    observe(now, state) {
      if (state === 'speech') { speechSince = true; quietSince = null; return false }
      if (state !== 'quiet') { quietSince = null; return false }
      if (quietSince == null) quietSince = now
      if (speechSince && now - quietSince >= pauseMs && now - segStart >= minSegMs) {
        segStart = now; speechSince = false; quietSince = null
        return true
      }
      return false
    },
    /** True when audio since the last cut contains speech (so the tail is worth sending). */
    hasPendingSpeech: () => speechSince,
  }
}

/**
 * Transcribes segments strictly in order, one request at a time (keeps the transcript in
 * order and gives each request the tail of the previous text as Whisper context).
 *
 * @param {{transcribe:(blob:Blob, mime:string, context:string)=>Promise<any>, contextChars?:number}} o
 */
export function createSegmentQueue({ transcribe, contextChars = 160 }) {
  let chain = Promise.resolve()
  const results = []
  let acc = ''
  return {
    push(blob, mime) {
      const idx = results.length
      results.push({ status: 'pending' })
      chain = chain.then(async () => {
        try {
          const r = await transcribe(blob, mime, acc.slice(-contextChars).trim())
          const text = (r?.transcript || r?.filtered_text || '').trim()
          results[idx] = { status: 'ok', text, result: r }
          if (text) acc = `${acc} ${text}`.trim()
        } catch (err) {
          results[idx] = { status: 'error', err }
        }
      })
      return idx
    },
    count: () => results.length,
    /** Resolves once every pushed segment has settled. */
    async finish() { await chain; return results.slice() },
  }
}

/** Join segment results into one answer. */
export function mergeSegments(results) {
  const ok = results.filter((r) => r.status === 'ok')
  const failed = results.filter((r) => r.status === 'error')
  const text = ok.map((r) => r.text).filter(Boolean).join(' ').replace(/\s+/g, ' ').trim()
  const confs = ok.map((r) => Number(r.result?.confidence)).filter((n) => Number.isFinite(n))
  const first = ok[0]?.result || null
  return {
    text,
    // The weakest piece decides: one garbled segment makes the whole answer "unclear".
    confidence: confs.length ? Math.min(...confs) : 0,
    okCount: ok.length,
    failedCount: failed.length,
    firstError: failed[0]?.err || null,
    first,
  }
}
