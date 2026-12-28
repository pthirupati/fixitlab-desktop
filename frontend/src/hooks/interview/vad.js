// Voice activity and end-of-answer detection on the candidate's microphone. Pure logic (no
// DOM, no timers) so it can be tested with synthesised room noise and speech.
//
// The previous detector averaged the byte spectrum against fixed thresholds capped at 0.12:
// an ordinary fan sat above the "quiet" threshold, so a finished answer was never noticed.
// Here the room's own noise floor is tracked and speech is judged relative to it, and the
// speech recogniser's view of each recorded piece backs the level detector up.

import { computeSilenceWindow } from './silencePolicy'

export const FRAME_MS = 40

/** dB relative to full scale of one block of float samples; -Infinity for digital silence. */
export function levelDb(samples) {
  let sum = 0
  for (let i = 0; i < samples.length; i += 1) sum += samples[i] * samples[i]
  return 10 * Math.log10(sum / samples.length)
}

export const VAD_DEFAULTS = Object.freeze({
  windowMs: 6000,     // the noise floor is the quietest stretch in this window
  smooth: 3,          // frames averaged for that minimum
  onsetDb: 8,         // above the floor: speech
  offsetDb: 4,        // below floor + this: quiet
  minSpeechDb: -60,   // never call anything softer than this speech
  onsetFrames: 3,
  floorMin: -75,
  floorMax: -28,
})

export function createVad(cfg = {}) {
  const c = { ...VAD_DEFAULTS, ...cfg }
  const recent = []   // [time, dB]
  const mins = []     // [time, smoothed dB]
  let speaking = false
  let over = 0
  let floor = c.floorMin
  return {
    /** Feed one frame; returns true while the candidate is speaking. */
    push(now, rawDb) {
      const db = Math.max(-100, rawDb)
      recent.push(db)
      if (recent.length > c.smooth) recent.shift()
      mins.push([now, recent.reduce((a, b) => a + b, 0) / recent.length])
      while (mins.length > 1 && now - mins[0][0] > c.windowMs) mins.shift()
      let low = Infinity
      for (const [, v] of mins) if (v < low) low = v
      floor = Math.min(c.floorMax, Math.max(c.floorMin, low))
      const loud = db > floor + c.onsetDb && db > c.minSpeechDb
      if (loud) {
        over += 1
        if (over >= c.onsetFrames) speaking = true
      } else {
        over = 0
        if (db < floor + c.offsetDb || db <= c.minSpeechDb - 2) speaking = false
      }
      return speaking
    },
    floor: () => floor,
  }
}

export const TURN_DEFAULTS = Object.freeze({
  cutPauseMs: 500,      // a pause this long sends what was said so far to the recogniser
  minPieceMs: 1200,
  maxPieceMs: 9000,     // send a piece even without a pause (noise, or speech the level missed)
  emptyPieceMs: 6000,   // this much audio with no words after an answer ends the turn
  maxQuietMs: 6500,     // do not wait longer than this for the recogniser
  emptyPiecesEnd: 2,    // this many long pieces without words in a row end the turn, however loud it is
  clearVoiceDb: 18,     // a voice less than this above the noise is checked by the recogniser
})

// Recorded answers have no live word stream, and Indian English often pauses between
// sentences, so these are a little longer than the caption-based defaults.
export const RECORDED_WINDOWS = Object.freeze({ completeMs: 1800, unknownMs: 2100, openMs: 3200 })

// A first sentence of only a few words is often followed by a pause to think, not the end.
const BRIEF_ANSWER = Object.freeze({ words: 8, waitMs: 2900 })

/**
 * Decides when to send a piece for recognition and when the answer is over.
 * Feed mic frames with ``observe`` and recognised pieces with ``addText``.
 */
export function createTurnDetector({ now: start = 0, mode, paceTracker, windows, cfg, vadCfg } = {}) {
  const c = { ...TURN_DEFAULTS, ...(cfg || {}) }
  const vad = createVad(vadCfg)
  let text = ''
  let speaking = false
  let hadSpeech = false
  let levelHeard = false    // the level detector itself has heard them
  let unsent = false        // speech since the last piece was sent
  let quietSince = null
  let pieceStart = start
  let pending = 0
  let noWords = false
  let emptyRun = 0          // long pieces in a row with no words, after an answer
  let peak = -100           // loudest speech so far, to judge how far above the noise it is
  let confirming = false    // the closing check on a voice barely above the noise
  let forced = false        // a piece was cut while they were still talking, so a word may be split
  const window = () => {
    const pace = (mode && mode()) || 'normal'
    const ms = computeSilenceWindow({
      text, mode: pace, paceFactor: paceTracker?.factor() ?? 1, cfg: { ...RECORDED_WINDOWS, ...(windows || {}) },
    })
    const count = text ? text.split(/\s+/).length : 0
    return count && count < BRIEF_ANSWER.words && pace !== 'quick' ? Math.max(ms, BRIEF_ANSWER.waitMs) : ms
  }
  return {
    /** ``speech`` is the voice model's verdict (see speechGate); null falls back to the level. */
    observe(now, db, { canEnd = true, speech = null } = {}) {
      const was = speaking
      const loud = vad.push(now, db)   // always fed: it tracks the room's noise floor
      speaking = speech == null ? loud : speech
      if (speaking) {
        if (!was && quietSince != null && levelHeard) paceTracker?.observeResumedGap(now - quietSince)
        hadSpeech = true
        levelHeard = true
        unsent = true
        noWords = false
        confirming = false
        quietSince = null
        peak = Math.max(peak, db)
      } else if (quietSince == null) quietSince = now

      const quiet = quietSince == null ? 0 : now - quietSince
      const age = now - pieceStart
      let cut = false
      if ((unsent && quiet >= c.cutPauseMs && age >= c.minPieceMs) || age >= c.maxPieceMs) {
        cut = true
        if (speaking) forced = true
        pending += 1
        unsent = false
        pieceStart = now
      }

      let remaining = null
      let total = 0
      let end = false
      // Noise that sounds like speech to the level detector must not hold the turn open for ever.
      if (canEnd && (noWords || emptyRun >= c.emptyPiecesEnd)) end = true
      // Speech the level never picked up is ended only by a piece with no words in it.
      else if (canEnd && levelHeard && quietSince != null) {
        total = pending || unsent ? c.maxQuietMs : window()
        remaining = Math.max(0, total - quiet)
        end = remaining === 0
        // Level alone cannot tell a soft voice from the noise it sits in. Before ending,
        // send what has arrived since the last piece: words in it mean they are not done.
        if (end && !confirming && !pending && peak > -100 && peak - vad.floor() < c.clearVoiceDb
          && age >= c.minPieceMs) {
          confirming = true
          if (!cut) { cut = true; pending += 1; pieceStart = now }
          end = false
        }
      }
      return { speaking, cut, end, remaining, total, hadSpeech }
    },
    /** The recogniser's words for one piece that covered ``pieceMs`` of audio. */
    addText(piece, pieceMs = 0) {
      pending = Math.max(0, pending - 1)
      const words = (piece || '').trim()
      if (confirming && !pending) {
        if (words) { confirming = false; quietSince = null } else noWords = true
      }
      if (words) {
        text = `${text} ${words}`.trim()
        hadSpeech = true
        emptyRun = 0
      } else if (text && pieceMs >= c.emptyPieceMs) {
        noWords = true
        emptyRun += 1
      }
      return text
    },
    hasUnsentSpeech: () => unsent,
    forcedCut: () => forced,
    /** The voice stood barely above the noise, so where the pauses fell is uncertain. */
    faint: () => peak > -100 && peak - vad.floor() < c.clearVoiceDb,
    hadSpeech: () => hadSpeech,
    text: () => text,
    floor: () => vad.floor(),
  }
}
