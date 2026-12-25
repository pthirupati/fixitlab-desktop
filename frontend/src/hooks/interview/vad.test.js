// Synthesised rooms: fan noise, a quiet microphone, pauses mid-answer and noise that is never silent.
import { describe, expect, it } from 'vitest'
import { classifyEnding } from './silencePolicy'
import { createTurnDetector, createVad, levelDb, FRAME_MS } from './vad'

let seed = 7
const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647 }
/** One 2048-sample block at roughly the given level. */
function block(db) {
  const amplitude = 10 ** (db / 20) * Math.sqrt(3)
  return Float32Array.from({ length: 2048 }, () => (random() * 2 - 1) * amplitude)
}
/** Speech is uneven: syllables well above its average with short dips between them. */
const speechDb = (i, db) => (i % 7 === 6 ? db - 14 : db + 3 * Math.sin(i))
const mix = (a, b) => 10 * Math.log10(10 ** (a / 10) + 10 ** (b / 10))

/** Run a script of [seconds, speechDbOrNull] segments over a noise bed; returns when things happened. */
function play(script, { noise = -80, words = () => 'We checked the logs and restarted the failing pod.', stt = 400 } = {}) {
  const detector = createTurnDetector({ now: 0 })
  let now = 0
  let ended = null
  let speechEnd = 0
  let cuts = 0
  const waiting = []
  let voiced = false        // speech since the last piece: a silent piece has no words
  for (const [seconds, db] of script) {
    for (let i = 0; i < (seconds * 1000) / FRAME_MS && ended == null; i += 1) {
      now += FRAME_MS
      const bed = levelDb(block(noise))
      const level = db == null ? bed : mix(bed, levelDb(block(speechDb(i, db))))
      const step = detector.observe(now, level)
      if (db != null) voiced = true
      if (step.cut) { cuts += 1; waiting.push({ at: now + stt, voiced, spoke: speechEnd }); voiced = false }
      if (db != null) speechEnd = now
      while (waiting.length && waiting[0].at <= now) {
        const piece = waiting.shift()
        detector.addText(piece.voiced ? words(piece) : '', 2000)
      }
      if (step.end) ended = now
    }
  }
  return { ended, speechEnd, cuts, hadSpeech: detector.hadSpeech() }
}

describe('end of answer', () => {
  it.each([
    ['a silent room', -90], ['a quiet fan', -60], ['a laptop fan', -45], ['a loud fan', -35],
  ])('is noticed within 2.5 s in %s', (_name, noise) => {
    const r = play([[1, null], [4, -22], [12, null]], { noise })
    expect(r.ended).not.toBeNull()
    expect(r.ended - r.speechEnd).toBeLessThanOrEqual(2500)
    expect(r.ended - r.speechEnd).toBeGreaterThanOrEqual(1200)
  })

  it('hears a soft, distant speaker', () => {
    const r = play([[1, null], [4, -48], [12, null]], { noise: -68 })
    expect(r.hadSpeech).toBe(true)
    expect(r.ended - r.speechEnd).toBeLessThanOrEqual(2500)
  })

  it('does not cut off a candidate who pauses to think mid-sentence', () => {
    const r = play([[1, null], [3, -22], [2.4, null], [3, -22], [12, null]], {
      noise: -45, words: (piece) => (piece.spoke < 5000 ? 'I would check the logs and' : 'then roll back the deployment.'),
    })
    expect(r.ended).toBeGreaterThan(9000)
  })

  it('asks the recogniser before ending on a voice barely above the noise', () => {
    const detector = createTurnDetector({ now: 0 })
    const pieces = ['I would check the logs', 'and then roll back.', '']
    let ended = null
    let sent = 0
    for (let now = FRAME_MS; now < 30000 && ended == null; now += FRAME_MS) {
      // Speech only 12 dB over the noise; after 3 s it sinks under it though still talking.
      const step = detector.observe(now, now > 1000 && now < 3000 && now % 280 < 240 ? -38 : -50)
      if (step.cut) { detector.addText(pieces[Math.min(sent, pieces.length - 1)], 2000); sent += 1 }
      if (step.end) ended = now
    }
    expect(sent).toBeGreaterThanOrEqual(3)
    expect(detector.text()).toBe('I would check the logs and then roll back.')
    expect(ended).not.toBeNull()
  })

  it('ignores the room before the candidate says anything', () => {
    expect(play([[20, null]], { noise: -40, words: () => '' }).ended).toBeNull()
  })

  it('ends on the recogniser finding no more words when the noise never settles', () => {
    let calls = 0
    const detector = createTurnDetector({ now: 0 })
    let ended = null
    for (let now = FRAME_MS; now < 60000 && ended == null; now += FRAME_MS) {
      // Loud, uneven noise (a television) that the level detector hears as speech throughout.
      const step = detector.observe(now, Math.floor(now / 200) % 2 ? -20 : -50)
      if (step.cut) { calls += 1; detector.addText(calls === 1 ? 'I would restart it.' : '', 9000) }
      if (step.end) ended = now
    }
    expect(ended).not.toBeNull()
    expect(ended).toBeLessThan(25000)
  })

  it('keeps waiting while the candidate holds the turn', () => {
    const detector = createTurnDetector({ now: 0 })
    for (let now = FRAME_MS; now < 12000; now += FRAME_MS) {
      const step = detector.observe(now, now < 3000 && now % 400 < 300 ? -20 : -70, { canEnd: false })
      expect(step.end).toBe(false)
    }
  })

  it('measures digital silence as such', () => {
    expect(levelDb(new Float32Array(64))).toBe(-Infinity)
    const vad = createVad()
    for (let i = 0; i < 100; i += 1) expect(vad.push(i * FRAME_MS, -Infinity)).toBe(false)
  })
})

describe('an unfinished sentence in any of the three languages', () => {
  it.each([
    'I checked the logs and.', 'So first I would look at the', 'पहले मैं logs देखूँगा और', 'ముందుగా logs చూస్తాను, కానీ',
  ])('%s', (text) => expect(classifyEnding(text)).toBe('open'))
})

describe('a pause to think after a short first sentence', () => {
  const answer = (pause) => play([[1, null], [1.5, -22], [pause, null], [4, -22], [12, null]], {
    noise: -55, words: () => 'First I would check the logs.',
  })

  it('does not end the turn at 2.4 s', () => {
    const r = answer(2.4)
    expect(r.ended).toBeGreaterThan(8900)
  })

  it('still ends a short answer within 3.5 s', () => {
    const r = play([[1, null], [1.5, -22], [12, null]], { noise: -55, words: () => 'First I would check the logs.' })
    expect(r.ended - r.speechEnd).toBeLessThanOrEqual(3500)
  })
})

describe('a piece cut while the candidate is still talking', () => {
  it('is flagged, so the whole answer is recognised again', () => {
    const d = createTurnDetector({ now: 0 })
    for (let t = 0; t <= 2000; t += 40) d.observe(t, -60)
    expect(d.forcedCut()).toBe(false)
    for (let t = 2040; t <= 14000; t += 40) d.observe(t, t % 400 < 320 ? -20 : -55)
    expect(d.forcedCut()).toBe(true)
  })
})
