import { describe, expect, it, vi } from 'vitest'
import { assessTranscriptClarity, looksLikeQuestion, REPEAT_LINE, REPHRASE_LINE, WARM_UP_LINE } from './utterance'
import { splitSentences } from './sentences'
import { watchTracks } from './tracks'

describe('looksLikeQuestion', () => {
  it('tags requests, not answers that happen to contain their words', () => {
    for (const t of ['Can you repeat that?', 'Sorry, say that again.', 'What do you mean?', REPEAT_LINE.en]) {
      expect(looksLikeQuestion(t), t).toBe(true)
    }
    for (const t of [
      "I didn't understand the error, so I read the logs.", 'I would ask them to repeat that step one more time.',
      'What I would do is restart it.', "I didn't hear back, so I escalated.",
    ]) expect(looksLikeQuestion(t), t).toBe(false)
  })
})

describe('assessTranscriptClarity', () => {
  const heard = { had_speech: true, confidence: 0.8 }
  it('accepts short real answers', () => {
    for (const t of ['DNS.', 'No.', 'Yes.', 'journalctl', 'systemctl status', 'Ports 80, 443, 8080.', 'लॉग्स', 'df -h']) {
      expect(assessTranscriptClarity(t, heard), t).toBe('ok')
    }
  })
  it('still treats noise and low confidence as unclear', () => {
    for (const t of ['you', 'Uh.', '.', 'Thank you.']) expect(assessTranscriptClarity(t, heard), t).toBe('unclear')
    expect(assessTranscriptClarity('restart it', { had_speech: true, confidence: 0.2 })).toBe('unclear')
    expect(assessTranscriptClarity('', { had_speech: false })).toBe('empty')
  })
})

describe('spoken lines', () => {
  it('exist in the script of each language, and the warm-up line is not a greeting', () => {
    for (const lines of [REPEAT_LINE, REPHRASE_LINE, WARM_UP_LINE]) {
      expect(lines.hi).toMatch(/[\u0900-\u097f]/)
      expect(lines.te).toMatch(/[\u0c00-\u0c7f]/)
    }
    expect(WARM_UP_LINE.en).not.toMatch(/\b(hi|hello|this is)\b/i)
  })
})

describe('splitSentences', () => {
  it('keeps names, numbers and abbreviations whole', () => {
    expect(splitSentences('Use node.js 3.5 here, e.g. for APIs. Then edit ci.yml! Why?'))
      .toEqual(['Use node.js 3.5 here, e.g. for APIs.', 'Then edit ci.yml!', 'Why?'])
  })
  it('splits at the Devanagari full stop', () => {
    expect(splitSentences('ठीक है।अगला सवाल।')).toEqual(['ठीक है।', 'अगला सवाल।'])
  })
})

describe('watchTracks', () => {
  it('reports a camera or microphone that ends, until it is stopped watching', () => {
    const make = (kind) => Object.assign(new EventTarget(), { kind })
    const tracks = [make('audio'), make('video')]
    const onEnded = vi.fn()
    const off = watchTracks({ getTracks: () => tracks }, onEnded)
    tracks[1].dispatchEvent(new Event('ended'))
    tracks[0].dispatchEvent(new Event('ended'))
    expect(onEnded.mock.calls).toEqual([['video'], ['audio']])
    off()
    tracks[0].dispatchEvent(new Event('ended'))
    expect(onEnded).toHaveBeenCalledTimes(2)
  })
})
