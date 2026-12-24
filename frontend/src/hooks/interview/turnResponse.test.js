import { describe, expect, it } from 'vitest'
import {
  chunksCover, normalizeTurnResponse, roundKindLabel, splitIntoChunks, stageLabel, timeBudgetRemainingSeconds,
} from './turnResponse'
import { describeVoiceFailure, derivePhase } from './voiceFailure'
import { createInterimStore, createStore } from './interimStore'

const v1 = {
  candidate_message: { id: 'c1', content: 'I used Redis.' },
  interviewer_reply: { id: 'r1', content: 'Got it, thanks for walking me through that.' },
  next_question: { id: 'q2', content: 'How did you handle cache invalidation?' },
  advanced: true,
  thinking_delay_ms: 900,
  speech_profile: { rate: 0.95 },
}

describe('normalizeTurnResponse: graceful degradation (v1 payload, no optional keys)', () => {
  const t = normalizeTurnResponse(v1)
  it('derives chunks locally from reply + question and defaults every optional key', () => {
    expect(t.chunks.map((c) => c.text)).toEqual([
      'Got it, thanks for walking me through that.',
      'How did you handle cache invalidation?',
    ])
    expect(t.leadMs).toBe(0)
    expect(t.backchannel).toBe('')
    expect(t.answerSummary).toBe('')
    expect(t.stage).toBe('')
    expect(t.roundKind).toBe('')
    expect(t.timeBudget).toBeNull()
    expect(t.usedServerChunks).toBe(false)
    expect(t.thinkingDelayMs).toBe(900)
  })
  it('survives null, empty and garbage input', () => {
    expect(() => normalizeTurnResponse(null)).not.toThrow()
    expect(normalizeTurnResponse({}).chunks).toEqual([])
    const g = normalizeTurnResponse({ chunks: 'nope', pause_ms_before: 'x', time_budget: 5, stage: 7, backchannel: 3, thinking_delay_ms: 'a' })
    expect(g.chunks).toEqual([])
    expect(g.leadMs).toBe(0)
    expect(g.timeBudget).toBeNull()
    expect(g.stage).toBe('')
    expect(g.thinkingDelayMs).toBeNull()
  })
  it('does not speak the question when the turn did not advance', () => {
    const t2 = normalizeTurnResponse({ ...v1, advanced: false })
    expect(t2.questionText).toBe('')
    expect(t2.chunks.map((c) => c.text)).toEqual(['Got it, thanks for walking me through that.'])
  })
})

describe('normalizeTurnResponse: v2 keys', () => {
  it('uses backend chunks (strings or objects) and appends a question they do not already contain', () => {
    const t = normalizeTurnResponse({
      ...v1,
      chunks: ['Thanks, that makes sense.', { text: 'You cached per tenant.', pause_ms: 400 }],
      pause_ms_before: 700,
    })
    expect(t.usedServerChunks).toBe(true)
    // pause_ms_before replaces thinking_delay_ms (900) rather than adding to it
    expect(t.thinkingDelayMs).toBe(700)
    expect(t.leadMs).toBe(0)
    expect(t.chunks.map((c) => c.text)).toEqual([
      'Thanks, that makes sense.', 'You cached per tenant.', 'How did you handle cache invalidation?',
    ])
    expect(t.chunks[1].pauseBefore).toBe(400)
  })
  it('does not repeat the question when the backend chunks already include it', () => {
    const t = normalizeTurnResponse({
      ...v1, chunks: ['Thanks.', 'How did you handle cache invalidation?'],
    })
    expect(t.chunks).toHaveLength(2)
  })
  it('clamps absurd pauses, keeps a short spoken backchannel only, and passes stage/summary/time budget through', () => {
    const t = normalizeTurnResponse({
      ...v1, pause_ms_before: 999999, backchannel: 'mm-hm', answer_summary: ' You used Redis for caching. ',
      stage: 'core', round_kind: 'technical_deep_dive', time_budget: { remaining_s: 600 },
    })
    expect(t.thinkingDelayMs).toBe(2500)
    expect(t.chunks[0].text).toBe('mm-hm')
    expect(t.answerSummary).toBe('You used Redis for caching.')
    expect(t.stage).toBe('core')
    expect(timeBudgetRemainingSeconds(t.timeBudget)).toBe(600)
    const long = normalizeTurnResponse({ ...v1, backchannel: 'that is a really interesting point you made there' })
    expect(long.backchannel).toBe('')
  })
})

describe('chunking helpers', () => {
  it('splits long text into <=25-word chunks without losing words', () => {
    const text = `${Array(40).fill('alpha').join(' ')}. Short one.`
    const out = splitIntoChunks(text)
    expect(out.every((c) => c.split(' ').length <= 25)).toBe(true)
    expect(out.join(' ').replace(/\s+/g, ' ')).toContain('Short one.')
    expect(out.join(' ').split(' ').filter((w) => w.startsWith('alpha'))).toHaveLength(40)
  })
  it('chunksCover tolerates punctuation and case', () => {
    expect(chunksCover([{ text: 'how did you HANDLE cache invalidation' }], 'How did you handle cache invalidation?')).toBe(true)
    expect(chunksCover([{ text: 'unrelated' }], 'How did you handle cache invalidation?')).toBe(false)
  })
  it('labels', () => {
    expect(stageLabel('core')).toBe('Core questions')
    expect(stageLabel('nonsense')).toBe('')
    expect(roundKindLabel('system_design')).toBe('System design')
  })
  it('time budget accepts several shapes and null otherwise', () => {
    expect(timeBudgetRemainingSeconds({ remaining_min: 4 })).toBe(240)
    expect(timeBudgetRemainingSeconds({ minutes_left: 2 })).toBe(120)
    expect(timeBudgetRemainingSeconds({ foo: 1 })).toBeNull()
    expect(timeBudgetRemainingSeconds(undefined)).toBeNull()
  })
})

describe('describeVoiceFailure', () => {
  it('maps SpeechRecognition / getUserMedia errors to recoveries that keep the interview going', () => {
    expect(describeVoiceFailure({ error_code: 'not-allowed' })).toMatchObject({ kind: 'permission' })
    expect(describeVoiceFailure({ name: 'NotAllowedError' }).actions).toContain('retry')
    expect(describeVoiceFailure({ error_code: 'audio-capture' }).actions).toContain('device')
    expect(describeVoiceFailure({ name: 'NotReadableError' }).kind).toBe('busy')
    expect(describeVoiceFailure({ error_code: 'network' }).actions).toContain('retry')
    expect(describeVoiceFailure({ reason: 'unsupported' })).toMatchObject({ kind: 'unsupported', actions: [] })
    expect(describeVoiceFailure({ reason: 'track_ended' }).kind).toBe('disconnected')
  })
  it('every recoverable outcome offers a spoken retry and never typing', () => {
    for (const c of ['not-allowed', 'audio-capture', 'network', 'stt_unavailable', 'zzz', undefined]) {
      const { actions, message } = describeVoiceFailure({ error_code: c })
      expect(actions).toContain('retry')
      expect(actions).not.toContain('type')
      expect(message).not.toMatch(/typ(e|ing)/i)
    }
    expect(describeVoiceFailure(null).title).toBeTruthy()
  })
})

describe('derivePhase', () => {
  it('prioritises speaking, then thinking, then the candidate states', () => {
    expect(derivePhase({ speaking: true, listening: true })).toBe('interviewer_speaking')
    expect(derivePhase({ thinking: true })).toBe('interviewer_thinking')
    expect(derivePhase({ processing: true })).toBe('interviewer_thinking')
    expect(derivePhase({ listening: true, held: true })).toBe('candidate_thinking')
    expect(derivePhase({ listening: true, candidateSpeaking: true })).toBe('candidate_speaking')
    expect(derivePhase({ listening: true })).toBe('candidate_turn')
    expect(derivePhase({})).toBe('idle')
  })
})

describe('stores', () => {
  it('notify subscribers only on change and unsubscribe cleanly', () => {
    const s = createInterimStore()
    let n = 0
    const off = s.subscribe(() => { n += 1 })
    s.set('hello'); s.set('hello'); s.set('hello world')
    expect(n).toBe(2)
    off(); s.set('x')
    expect(n).toBe(2)
    expect(s.get()).toBe('x')
    const c = createStore(null)
    c.set({ a: 1 })
    expect(c.get()).toEqual({ a: 1 })
  })
})
