// Is that a voice? Loudness alone takes a motorbike or a fan for an answer, so while the room
// listens it asks the engine's voice-activity model about the newest audio. Pure logic: the
// caller supplies `read` (the samples) and `send` (the request). When the model cannot be
// reached `state` returns null and the caller falls back to the level detector.
import { STT_SAMPLE_RATE } from './wav'

export const GATE_DEFAULTS = Object.freeze({
  intervalMs: 300,
  onThreshold: 0.5,      // speech starts
  offThreshold: 0.35,    // and continues while above this
  staleMs: 2500,         // an older answer says nothing about now
  maxFailures: 3,
})

/** Float samples at `rate` -> 16 kHz 16-bit PCM (averaging the samples each new one covers). */
export function toPcm16(samples, rate) {
  const step = Math.max(1, rate / STT_SAMPLE_RATE)
  const out = new Int16Array(Math.floor(samples.length / step))
  for (let i = 0; i < out.length; i += 1) {
    const from = Math.floor(i * step)
    const to = Math.max(from + 1, Math.floor((i + 1) * step))
    let sum = 0
    for (let j = from; j < to; j += 1) sum += samples[j]
    const s = Math.max(-1, Math.min(1, sum / (to - from)))
    out[i] = Math.round(s * 0x7fff)
  }
  return out
}

export function createSpeechGate({ read, send, now: startedAt = 0, cfg } = {}) {
  const c = { ...GATE_DEFAULTS, ...(cfg || {}) }
  let inFlight = false
  let sentAt = -Infinity
  let answeredAt = null
  let failures = 0
  let speech = false
  return {
    /** Call every frame; sends at most one request at a time. */
    tick(now) {
      if (inFlight || failures >= c.maxFailures || now - sentAt < c.intervalMs) return
      sentAt = now
      inFlight = true
      let request
      try { request = Promise.resolve(send(read())) } catch (err) { request = Promise.reject(err) }
      request.then((probability) => {
        if (!Number.isFinite(probability)) throw new Error('no probability')
        speech = probability >= (speech ? c.offThreshold : c.onThreshold)
        answeredAt = now
        failures = 0
      }).catch(() => { failures += 1 }).finally(() => { inFlight = false })
    },
    /** true: a voice; false: not a voice; null: unknown, use the level detector. */
    state(now) {
      if (failures >= c.maxFailures) return null
      // Just opened: the first answer is on its way, so a noise is not yet taken for a voice.
      if (answeredAt == null) return now - startedAt > c.staleMs ? null : false
      return now - answeredAt > c.staleMs ? null : speech
    },
  }
}
