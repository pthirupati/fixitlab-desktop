import { describe, expect, it } from 'vitest'
import {
  classifyEnding, computeSilenceWindow, createPauseTracker, hasRecentHesitation, nextSilenceStep,
} from './silencePolicy'

describe('classifyEnding', () => {
  it('treats sentence punctuation as complete', () => {
    expect(classifyEnding('We moved the service to Kubernetes.')).toBe('complete')
    expect(classifyEnding('Why did that matter?')).toBe('complete')
  })
  it('treats fillers, connectors and dangling clauses as open', () => {
    for (const t of ['I led the migration and', 'so basically um', 'we chose Kafka because', 'it depends on', 'the latency was, ', 'we tried that...']) {
      expect(classifyEnding(t), t).toBe('open')
    }
  })
  it('unpunctuated long speech ending on a content word is complete (Chrome emits no punctuation)', () => {
    expect(classifyEnding('we reduced the p99 latency by half after adding a read replica')).toBe('complete')
  })
  it('short unpunctuated speech is unknown and empty is empty', () => {
    expect(classifyEnding('kubernetes mostly')).toBe('unknown')
    expect(classifyEnding('   ')).toBe('empty')
  })
})

describe('computeSilenceWindow', () => {
  const complete = 'We moved the service to Kubernetes and rolled it out region by region.'
  const open = 'We moved the service to Kubernetes and then'
  it('is short after a complete sentence and long mid-thought', () => {
    const a = computeSilenceWindow({ text: complete })
    const b = computeSilenceWindow({ text: open })
    expect(a).toBeLessThan(1500)
    expect(b).toBeGreaterThan(a * 2)
  })
  it('never ends a one-word answer faster than the short-answer floor', () => {
    expect(computeSilenceWindow({ text: 'yes' })).toBeGreaterThanOrEqual(1800)
  })
  it('adds time for a hesitation filler near the end', () => {
    expect(hasRecentHesitation('so we used um')).toBe(true)
    expect(hasRecentHesitation('so we used redis')).toBe(false)
    expect(computeSilenceWindow({ text: 'so we used redis for the um' }))
      .toBeGreaterThan(computeSilenceWindow({ text: 'so we used redis for the cache' }))
  })
  it('relaxed mode waits longer than quick mode, and the result is clamped', () => {
    const q = computeSilenceWindow({ text: complete, mode: 'quick' })
    const n = computeSilenceWindow({ text: complete })
    const r = computeSilenceWindow({ text: complete, mode: 'relaxed' })
    expect(q).toBeLessThan(n)
    expect(n).toBeLessThan(r)
    expect(computeSilenceWindow({ text: open, mode: 'relaxed', paceFactor: 9 })).toBeLessThanOrEqual(6500)
    expect(computeSilenceWindow({ text: complete, mode: 'quick', cfg: { completeMs: 10 } })).toBeGreaterThanOrEqual(700)
  })
  it('grows slightly with answer length', () => {
    const short = computeSilenceWindow({ text: 'We used Redis.' })
    const long = computeSilenceWindow({ text: Array(60).fill('word').join(' ') + '.' })
    expect(long).toBeGreaterThan(short)
  })
})

describe('createPauseTracker', () => {
  it('does not change the window until it has seen evidence', () => {
    const t = createPauseTracker()
    expect(t.factor()).toBe(1)
    t.observeResumedGap(1000)
    expect(t.factor()).toBe(1)
  })
  it('lengthens the window for a candidate who pauses a lot mid-answer, never shortens it', () => {
    const slow = createPauseTracker()
    ;[1600, 1800, 1500, 2000].forEach((g) => slow.observeResumedGap(g))
    expect(slow.factor()).toBeGreaterThan(1.2)
    expect(slow.factor()).toBeLessThanOrEqual(1.6)
    const fast = createPauseTracker()
    ;[300, 350, 400].forEach((g) => fast.observeResumedGap(g))
    expect(fast.factor()).toBe(1)
  })
  it('ignores implausible gaps', () => {
    const t = createPauseTracker()
    ;[10, 99999, NaN].forEach((g) => t.observeResumedGap(g))
    expect(t.size()).toBe(0)
  })
})

describe('nextSilenceStep (silence ladder)', () => {
  it('nudges once, then offers, then moves on only after an offer', () => {
    expect(nextSilenceStep(5000, {})).toBe('none')
    expect(nextSilenceStep(15000, {})).toBe('nudge')
    expect(nextSilenceStep(16000, { nudged: true })).toBe('none')
    expect(nextSilenceStep(30000, { nudged: true })).toBe('offer')
    expect(nextSilenceStep(60000, { nudged: true, offered: true })).toBe('none')
    expect(nextSilenceStep(95000, { nudged: true, offered: true })).toBe('skip')
  })
  it('jumps straight to the offer if the nudge was never shown, never skips without an offer', () => {
    expect(nextSilenceStep(40000, {})).toBe('offer')
    expect(nextSilenceStep(200000, {})).toBe('offer')
  })
  it('is frozen while the candidate says they are still thinking', () => {
    expect(nextSilenceStep(500000, { nudged: true, offered: true }, { held: true })).toBe('none')
  })
})
