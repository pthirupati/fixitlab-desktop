// @vitest-environment jsdom
//
// Turn-taking / chunked-playback behaviour of the voice hook with a fake
// SpeechSynthesis + SpeechRecognition: sentence queue, echo guard, barge-in cancel
// + resume, adaptive end-of-speech window, error codes, interim store.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'

vi.mock('../api/interviews', () => ({
  interviewsApi: { getVoiceConfig: vi.fn(() => Promise.resolve({})) },
}))

import { useInterviewVoice, _resetSpeechUnlockStateForTests } from './useInterviewVoice'

const spoken = []
function installSynth({ utteranceMs = 60 } = {}) {
  let current = null
  window.SpeechSynthesisUtterance = function U(text) { this.text = text }
  window.speechSynthesis = {
    speaking: false, pending: false, paused: false,
    getVoices: () => [{ name: 'Test Voice', voiceURI: 'test', lang: 'en-US', localService: true }],
    onvoiceschanged: null,
    resume: vi.fn(),
    speak(u) {
      current = u
      window.speechSynthesis.speaking = true
      setTimeout(() => { u.onstart?.() }, 1)
      current._t = setTimeout(() => {
        if (current !== u) return
        spoken.push(u.text)
        window.speechSynthesis.speaking = false
        current = null
        u.onend?.()
      }, utteranceMs)
    },
    cancel() {
      const u = current
      current = null
      window.speechSynthesis.speaking = false
      if (u) { clearTimeout(u._t); u.onerror?.({ error: 'interrupted' }) }
    },
  }
}

let srInstances = []
function installSR() {
  srInstances = []
  function FakeSR() {
    this.start = vi.fn(); this.stop = vi.fn(() => { this.onend?.() }); this.abort = vi.fn()
    srInstances.push(this)
  }
  window.SpeechRecognition = FakeSR
  window.webkitSpeechRecognition = FakeSR
}
const say = (sr, text, isFinal = false) => sr.onresult({
  resultIndex: 0, results: [Object.assign([{ transcript: text, confidence: 0.9 }], { isFinal })],
})

beforeEach(() => {
  vi.useFakeTimers()
  _resetSpeechUnlockStateForTests()
  spoken.length = 0
  globalThis.fetch = vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({}) }))
  installSynth()
  installSR()
})
afterEach(() => {
  vi.useRealTimers()
  _resetSpeechUnlockStateForTests()
  delete window.speechSynthesis; delete window.SpeechRecognition; delete window.webkitSpeechRecognition
  vi.restoreAllMocks()
})

async function mount(opts) {
  const h = renderHook(() => useInterviewVoice(opts))
  await act(async () => { await vi.advanceTimersByTimeAsync(5) })
  return h
}
const run = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

describe('speak(): chunk queue', () => {
  it('speaks backend chunks one sentence at a time, in order, and reports completion', async () => {
    const { result } = await mount()
    let p
    await act(async () => { p = result.current.speak('ignored', undefined, { chunks: ['First.', 'Second?', 'Third.'] }) })
    await run(3000)
    const out = await p
    expect(spoken).toEqual(['First.', 'Second?', 'Third.'])
    expect(out).toMatchObject({ spoken: true, status: 'completed', remaining: 0 })
  })

  it('falls back to splitting text when the backend sends no chunks (v1 payload)', async () => {
    const { result } = await mount()
    let p
    await act(async () => { p = result.current.speak('Hello there. How are you today?') })
    await run(3000)
    await p
    expect(spoken).toEqual(['Hello there.', 'How are you today?'])
  })

  it('waits pause_ms_before before the first word', async () => {
    const { result } = await mount()
    let p
    await act(async () => { p = result.current.speak('x', undefined, { chunks: ['Hi.'], pauseMsBefore: 900 }) })
    await run(500)
    expect(spoken).toEqual([])
    await run(1500)
    await p
    expect(spoken).toEqual(['Hi.'])
  })

  it('does not speak into an open microphone (echo guard)', async () => {
    const { result } = await mount()
    await act(async () => { result.current.listenLive(null, {}) })   // opens the recognizer
    expect(srInstances.length).toBe(1)
    let p
    await act(async () => { p = result.current.speak('Hello.', undefined, { chunks: ['Hello.'] }) })
    await run(3000)
    const out = await p
    expect(spoken).toEqual([])
    expect(out.status).toBe('mic_busy')
    expect(out.spoken).toBe(false)
  })

  it('cancelSpeech() (barge-in) stops mid-reply; resumeSpeech() continues from the cut sentence', async () => {
    const { result } = await mount()
    let p
    await act(async () => { p = result.current.speak('x', undefined, { chunks: ['One.', 'Two.', 'Three.'] }) })
    await run(200)    // One. finished, in the gap or Two. started
    await act(async () => { result.current.cancelSpeech() })
    const out = await (async () => { await run(10); return p })()
    expect(out.status).toBe('cancelled')
    expect(result.current.remainingSpeech()).toBeGreaterThanOrEqual(1)
    expect(spoken).not.toContain('Three.')
    let r
    await act(async () => { r = result.current.resumeSpeech() })
    await run(3000)
    expect((await r).status).toBe('completed')
    expect(spoken).toContain('Three.')
    expect(result.current.remainingSpeech()).toBe(0)
  })

  it('a newer utterance cancels the one in flight', async () => {
    const { result } = await mount()
    let a; let b
    await act(async () => { a = result.current.speak('x', undefined, { chunks: ['Old one.', 'Old two.'] }) })
    await run(20)
    await act(async () => { b = result.current.speak('x', undefined, { chunks: ['New.'] }) })
    await run(3000)
    expect((await a).status).toBe('cancelled')
    expect((await b).status).toBe('completed')
    expect(spoken).not.toContain('Old two.')
    expect(spoken).toContain('New.')
  })
})

describe('listenLive(): adaptive end-of-speech', () => {
  async function startTurn(opts = {}) {
    const h = await mount({ trackInterimState: false })
    let p
    await act(async () => { p = h.result.current.listenLive(null, { minSpeechMs: 0, ...opts }) })
    return { ...h, turn: p, sr: srInstances[0] }
  }

  it('ends the turn about a second after a finished sentence', async () => {
    const { turn, sr } = await startTurn()
    await act(async () => { say(sr, 'We moved the service to Kubernetes and rolled it out region by region.', true) })
    let done = false
    turn.then(() => { done = true })
    await run(600)
    expect(done).toBe(false)            // not cut off after 0.6 s
    await run(1500)
    expect(done).toBe(true)
    const r = await turn
    expect(r.reason).toBe('silence')
    expect(r.transcript).toMatch(/Kubernetes/)
  })

  it('a single short final result (one-word answer) still ends the turn, with the default speech-length gate', async () => {
    const { turn, sr } = await startTurn({ minSpeechMs: 600 })
    await act(async () => { say(sr, 'Yes.', true) })   // the ONLY result event of the turn
    let done = false
    turn.then(() => { done = true })
    await run(1500)
    expect(done).toBe(false)
    await run(1500)
    expect(done).toBe(true)
    expect((await turn).transcript).toBe('Yes.')
  })

  it('keeps waiting when the candidate trails off mid-thought', async () => {
    const { turn, sr } = await startTurn()
    await act(async () => { say(sr, 'We moved the service to Kubernetes and then', false) })
    let done = false
    turn.then(() => { done = true })
    await run(2500)
    expect(done).toBe(false)
    await run(1500)
    expect(done).toBe(true)
  })

  it('"take your time" mode waits longer than normal', async () => {
    const { turn, sr } = await startTurn({ getMode: () => 'relaxed' })
    await act(async () => { say(sr, 'We moved the service to Kubernetes and rolled it out region by region.', true) })
    let done = false
    turn.then(() => { done = true })
    await run(1500)
    expect(done).toBe(false)
    await run(1500)
    expect(done).toBe(true)
  })

  it('never auto-submits while the candidate says they are still thinking, then ends after release', async () => {
    let held = true
    const { turn, sr } = await startTurn({ isHeld: () => held })
    await act(async () => { say(sr, 'Let me think about the trade offs here.', true) })
    let done = false
    turn.then(() => { done = true })
    await run(20000)
    expect(done).toBe(false)
    held = false
    await run(2500)
    expect(done).toBe(true)
  })

  it('push-to-talk (autoSubmit:false) only ends on stopListening()', async () => {
    const { turn, sr, result } = await startTurn({ autoSubmit: false })
    await act(async () => { say(sr, 'This is a complete sentence.', true) })
    let done = false
    turn.then(() => { done = true })
    await run(15000)
    expect(done).toBe(false)
    await act(async () => { result.current.stopListening() })
    await run(10)
    const r = await turn
    expect(r.reason).toBe('manual')
    expect(r.transcript).toBe('This is a complete sentence.')
  })

  it('reports the SpeechRecognition error code so the room can show the right recovery', async () => {
    const { turn, sr } = await startTurn()
    await act(async () => { sr.onerror({ error: 'not-allowed' }) })
    const r = await turn
    expect(r).toMatchObject({ reason: 'error', error_code: 'not-allowed' })
  })

  it('streams interim text to the store without React state when trackInterimState is false', async () => {
    const { turn, sr, result } = await startTurn()
    const seen = []
    result.current.interimStore.subscribe(() => seen.push(result.current.interimStore.get()))
    await act(async () => { say(sr, 'hello', false) })
    await act(async () => { say(sr, 'hello world', false) })
    expect(seen).toEqual(['hello', 'hello world'])
    expect(result.current.interimTranscript).toBe('')
    await act(async () => { result.current.stopListening() })
    await turn
  })
})
