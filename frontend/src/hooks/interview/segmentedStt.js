// Near-real-time server STT without a streaming server.
//
// faster-whisper-server transcribes a whole file per request (its `stream` flag only
// streams the *output* segments), so a single end-of-turn upload makes the candidate wait
// for the full answer to be decoded (measured ~0.1-0.25x real time on the CPU Whisper
// small: a 20 s answer = 2-5 s of silence from the interviewer). Instead the room cuts the
// recording at natural pauses and transcribes each piece while the candidate is still
// finishing; at end-of-turn only the unsent tail (usually nothing) is left to decode.
//
// Pure helpers, no DOM/React. Where to cut is decided by ./vad.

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
    push(blob, mime, onDone) {
      const idx = results.length
      results.push({ status: 'pending' })
      chain = chain.then(async () => {
        try {
          const r = await transcribe(blob, mime, acc.slice(-contextChars).trim())
          const text = (r?.transcript || r?.filtered_text || '').trim()
          results[idx] = { status: 'ok', text, result: r }
          if (text) acc = `${acc} ${text}`.trim()
          onDone?.(text)
        } catch (err) {
          results[idx] = { status: 'error', err }
          onDone?.('')
        }
      })
      return idx
    },
    count: () => results.length,
    /** No piece is waiting for its words. */
    idle: () => results.every((r) => r.status !== 'pending'),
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

/**
 * Words on screen while someone talks without pausing: every so often the piece recorded so far is transcribed and
 * shown as tentative text. It is only a preview: the answer is still built from the cut pieces. At most one request
 * at a time, none while a real piece is waiting, and a machine too slow for it stops being asked.
 */
export function createPartialPreview({ transcribe, show, everyMs = 2500, slowMs = 1500, clock = () => Date.now() }) {
  let busy = false
  let off = false
  let generation = 0
  let last = 0
  return {
    tick({ now, pieceStartedAt, speaking, queueIdle, peek }) {
      if (off || busy || !speaking || !queueIdle || now - Math.max(pieceStartedAt, last) < everyMs) return
      const piece = peek()
      if (!piece) return
      busy = true
      last = now
      const mine = generation
      const asked = clock()
      Promise.resolve()
        .then(() => transcribe(piece.blob, piece.mimeType))
        .then((r) => {
          const text = (r?.transcript || r?.filtered_text || '').trim()
          if (mine === generation && text) show(text)
        })
        .catch(() => { off = true })
        .finally(() => {
          busy = false
          if (clock() - asked > slowMs) off = true
        })
    },
    /** The piece was cut or the turn ended: a late preview must not be shown. */
    discard() { generation += 1 },
  }
}
