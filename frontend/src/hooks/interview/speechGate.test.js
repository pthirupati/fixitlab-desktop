// Noise is not an answer: the voice model's verdict drives the turn, the level is the fallback.
import { describe, expect, it } from 'vitest'
import { createBargeInDetector } from './bargeIn'
import { createSpeechGate, toPcm16 } from './speechGate'
import { createTurnDetector, FRAME_MS } from './vad'

/** A loud, uneven noise (an engine going past). */
const engine = (now) => -18 + 6 * Math.sin(now / 130)

function run(detector, until, frame) {
  for (let now = FRAME_MS; now <= until; now += FRAME_MS) {
    const step = frame(now)
    if (step.end) return now
  }
  return null
}

describe('turn detection with a voice model', () => {
  it('loud noise that is not a voice is never taken for an answer', () => {
    const detector = createTurnDetector({ now: 0 })
    const ended = run(detector, 30000, (now) => {
      const step = detector.observe(now, now < 1000 ? -60 : engine(now), { speech: false })
      if (step.cut) detector.addText('', 9000)
      return step
    })
    expect(ended).toBeNull()
    expect(detector.hadSpeech()).toBe(false)
  })

  it('an answer ends although the noise carries on', () => {
    const detector = createTurnDetector({ now: 0 })
    const ended = run(detector, 30000, (now) => {
      const step = detector.observe(now, engine(now), { speech: now > 1000 && now < 5000 })
      if (step.cut) detector.addText(now < 7000 ? 'I would check the pod logs and roll back the deployment.' : '', 2000)
      return step
    })
    expect(ended).not.toBeNull()
    expect(ended).toBeLessThan(10000)
  })

  it('a quiet speaker the model hears counts, whatever the level', () => {
    const detector = createTurnDetector({ now: 0 })
    detector.observe(FRAME_MS, -63, { speech: true })
    expect(detector.hadSpeech()).toBe(true)
  })

  it('without the model, pieces with no words still end an answer held open by noise', () => {
    const detector = createTurnDetector({ now: 0 })
    detector.addText('I would restart the service.', 2000)
    const ended = run(detector, 60000, (now) => {
      const step = detector.observe(now, now % 9000 < 8000 ? engine(now) : -60)
      if (step.cut) detector.addText('', 9000)
      return step
    })
    expect(ended).not.toBeNull()
    expect(ended).toBeLessThan(30000)
  })
})

describe('speech gate', () => {
  const flush = () => new Promise((r) => setTimeout(r, 0))

  it('follows the model with hysteresis and sends one request at a time', async () => {
    const replies = [0.4, 0.8, 0.4, 0.1]
    let sent = 0
    const gate = createSpeechGate({ read: () => null, send: async () => replies[sent++] })
    const seen = []
    for (const now of [0, 300, 600, 900]) {
      gate.tick(now)
      gate.tick(now)
      await flush()
      seen.push(gate.state(now))
    }
    expect(sent).toBe(4)
    expect(seen).toEqual([false, true, true, false])
  })

  it('gives up, so the level detector is used, when the engine cannot answer', async () => {
    const gate = createSpeechGate({ read: () => null, send: async () => { throw new Error('down') } })
    for (const now of [0, 300, 600]) {
      gate.tick(now)
      await flush()
    }
    expect(gate.state(600)).toBeNull()
  })

  it('converts 48 kHz samples to 16 kHz PCM', () => {
    const pcm = toPcm16(Float32Array.from({ length: 4800 }, () => 0.5), 48000)
    expect(pcm.length).toBe(1600)
    expect(pcm[0]).toBe(16384)
  })
})

describe('barge-in', () => {
  it('can fire again after a sound that was not a voice', () => {
    const detector = createBargeInDetector()
    detector.ttsStarted(0, { audible: false })
    const fire = (from) => {
      for (let now = from; now < from + 600; now += 16) if (detector.feed(0.8, now)) return true
      return false
    }
    expect(fire(1000)).toBe(true)
    expect(fire(2000)).toBe(false)
    detector.rearm()
    expect(fire(3000)).toBe(true)
  })
})
