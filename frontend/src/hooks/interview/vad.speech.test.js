// Level envelopes (dB per 40 ms) of an Indian English voice (macOS "Rishi") answering with a long pause in the
// middle, in a quiet room and with fan noise. The words arrive as they would from the recogniser.
import { describe, expect, it } from 'vitest'
import { createTurnDetector } from './vad'
import fixtures from './vad.speechFixtures.json'

const PIECES = ['First I would check the pod logs and the events, and then', 'I would look at the readiness probe and roll back the deployment.']

function run({ db, frameMs }) {
  const detector = createTurnDetector({ now: 0 })
  const due = []
  let piece = 0
  for (let i = 0; i < db.length; i += 1) {
    const now = i * frameMs
    while (due.length && due[0].at <= now) detector.addText(due.shift().text, 3000)
    const step = detector.observe(now, db[i])
    if (step.cut) { due.push({ at: now + 600, text: detector.hadSpeech() ? PIECES[Math.min(piece, 1)] : '' }); if (detector.hadSpeech()) piece += 1 }
    if (step.end) return now
  }
  return null
}

describe('end of answer on recorded Indian English speech', () => {
  for (const [name, fixture] of Object.entries(fixtures)) {
    it(`${name}: waits through the pause and ends within 4 s of the last word`, () => {
      const ended = run(fixture)
      expect(ended).not.toBeNull()
      expect(ended).toBeGreaterThan(fixture.speechEndMs)
      expect(ended - fixture.speechEndMs).toBeLessThanOrEqual(4000)
    })
  }
})
