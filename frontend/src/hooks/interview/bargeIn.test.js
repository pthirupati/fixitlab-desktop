import { describe, expect, it } from 'vitest'
import { createBargeInDetector, decideAfterBargeIn } from './bargeIn'

// Feed a constant level for `ms` at ~16 ms frames; return the time barge fired (or null).
function drive(det, level, from, ms) {
  for (let t = from; t <= from + ms; t += 16) if (det.feed(level, t)) return t
  return null
}

describe('createBargeInDetector', () => {
  it('stays quiet for the interviewer\'s own speaker bleed', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0)
    // Echo at 0.25 during the grace window sets the baseline; the same level later is not a barge-in.
    expect(drive(d, 0.25, 0, 200)).toBeNull()
    expect(drive(d, 0.26, 216, 3000)).toBeNull()
    expect(d.threshold()).toBeGreaterThan(0.25)
  })
  it('echo that pauses between sentences and resumes does not look like the candidate', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0)
    expect(drive(d, 0.25, 0, 1200)).toBeNull()        // sentence 1 (echo from the first word)
    expect(drive(d, 0.02, 1216, 400)).toBeNull()      // 400 ms gap, speaker silent
    expect(drive(d, 0.25, 1632, 1500)).toBeNull()     // sentence 2 echo returns
  })
  it('fires within ~250 ms of clear speech and only once per utterance', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0)
    drive(d, 0.05, 0, 400) // quiet room, quiet speaker
    const t0 = 416
    const fired = drive(d, 0.4, t0, 600)
    expect(fired).not.toBeNull()
    expect(fired - t0).toBeLessThanOrEqual(250)
    expect(drive(d, 0.5, fired + 16, 1000)).toBeNull()
  })
  it('does not need a loud shout: normal speech levels above the floor trigger it', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0)
    drive(d, 0.04, 0, 300)
    expect(drive(d, 0.22, 316, 500)).not.toBeNull()
  })
  it('ignores a single short click or cough burst', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0)
    drive(d, 0.05, 0, 300)
    expect(drive(d, 0.6, 316, 80)).toBeNull()      // 80 ms burst < confirm window
    expect(drive(d, 0.05, 400, 400)).toBeNull()
  })
  it('tolerates a frame-level dropout inside one burst', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0)
    drive(d, 0.05, 0, 300)
    let fired = null
    const levels = [0.4, 0.4, 0.4, 0.05, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4]
    levels.forEach((l, i) => { if (fired == null && d.feed(l, 316 + i * 16)) fired = 316 + i * 16 })
    expect(fired).not.toBeNull()
  })
  it('is inactive when the interviewer is not speaking and re-arms on the next utterance', () => {
    const d = createBargeInDetector()
    expect(drive(d, 0.9, 0, 1000)).toBeNull()
    d.ttsStarted(2000)
    drive(d, 0.05, 2000, 300)
    expect(drive(d, 0.4, 2316, 600)).not.toBeNull()
    d.ttsEnded()
    d.ttsStarted(5000)
    drive(d, 0.05, 5000, 300)
    expect(drive(d, 0.4, 5316, 600)).not.toBeNull()
  })
})

describe('per-sentence audibility (lead pauses, TTS fetch, sentence gaps)', () => {
  it('echo that only starts after a silent lead-in is learned at its onset, not mistaken for the candidate', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0, { audible: false })              // speak() began, no sound yet (lead pause / server TTS fetch)
    expect(drive(d, 0.02, 0, 1500)).toBeNull()
    d.audio(true, 1516)                              // first sentence actually starts
    expect(drive(d, 0.28, 1516, 2000)).toBeNull()    // its echo
  })
  it('lets the candidate cut in during a silent gap between sentences using the plain floor', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0, { audible: false })
    d.audio(true, 0)
    drive(d, 0.28, 0, 1200)
    d.audio(false, 1216)
    drive(d, 0.02, 1216, 300)                        // gap, past the reverb tail
    expect(drive(d, 0.3, 1532, 400)).not.toBeNull()  // candidate speaks in the gap
  })
  it('speech already in progress when the next sentence starts is not learned as echo', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0, { audible: false })
    d.audio(true, 0); drive(d, 0.1, 0, 600); d.audio(false, 616)
    // candidate starts in the gap, and the next sentence begins 80 ms later
    expect(drive(d, 0.7, 700, 64)).toBeNull()
    d.audio(true, 780)
    expect(drive(d, 0.7, 780, 400)).not.toBeNull()
  })
  it('a candidate whose speech ramps up through the sub-threshold band is not absorbed into the echo baseline', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0)
    drive(d, 0.2, 0, 800)                              // echo ~0.2 learned
    let fired = null
    ;[0.3, 0.4, 0.44, 0.6, 0.8, 0.85, 0.85, 0.85, 0.85, 0.85, 0.85, 0.85, 0.85, 0.85, 0.85, 0.85].forEach((l, i) => {
      if (fired == null && d.feed(l, 816 + i * 16)) fired = i
    })
    expect(fired).not.toBeNull()
  })
  it('relearns the echo level for every sentence', () => {
    const d = createBargeInDetector()
    d.ttsStarted(0, { audible: false })
    d.audio(true, 0); drive(d, 0.1, 0, 800); d.audio(false, 816)
    d.audio(true, 1400)                              // next sentence is louder through the speaker
    expect(drive(d, 0.35, 1400, 1500)).toBeNull()
  })
})

describe('decideAfterBargeIn', () => {
  it('resumes after silence/noise or an acknowledgement when sentences remain', () => {
    expect(decideAfterBargeIn({ text: '', remainingChunks: 2 })).toBe('resume')
    expect(decideAfterBargeIn({ text: 'mm-hm', remainingChunks: 2 })).toBe('resume')
    expect(decideAfterBargeIn({ text: 'okay, go on', remainingChunks: 1 })).toBe('resume')
    expect(decideAfterBargeIn({ text: 'Sorry, yes', remainingChunks: 1 })).toBe('resume')
  })
  it('treats real speech as the candidate\'s turn', () => {
    expect(decideAfterBargeIn({ text: 'I would start by checking the logs', remainingChunks: 3 })).toBe('answer')
    expect(decideAfterBargeIn({ text: 'yes I led that migration at my last company', remainingChunks: 3 })).toBe('answer')
  })
  it('never resumes when nothing is left to say', () => {
    expect(decideAfterBargeIn({ text: '', remainingChunks: 0 })).toBe('answer')
    expect(decideAfterBargeIn({ text: 'okay', remainingChunks: 0 })).toBe('answer')
  })
})

describe('barge-in in a noisy room', () => {
  it('does not treat a steady fan above the fixed floor as an interruption', () => {
    const d = createBargeInDetector()
    for (let i = 0; i < 600; i += 1) d.room(0.3)
    d.ttsStarted(0, { audible: false })
    for (let now = 0; now < 2000; now += 16) expect(d.feed(0.3, now)).toBe(false)
    let fired = false
    for (let now = 2000; now < 2600; now += 16) fired = d.feed(0.7, now) || fired
    expect(fired).toBe(true)
  })
})
