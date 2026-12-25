// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api/interviews', () => ({ interviewsApi: { getVoiceConfig: vi.fn(() => Promise.resolve({})) } }))

import { serverTranscribe, TIMEOUTS } from './useInterviewVoice'

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

describe('speech requests that never answer', () => {
  it('give up after the limit, with an error the room can recover from', async () => {
    vi.useFakeTimers()
    let signal
    globalThis.fetch = vi.fn((url, init) => { signal = init.signal; return new Promise(() => {}) })
    const out = serverTranscribe(new Blob([new Uint8Array(800)]), 'audio/webm').catch((e) => e)
    await vi.advanceTimersByTimeAsync(TIMEOUTS.stt + 10)
    expect((await out).code).toBe('stt_unavailable')
    expect(signal.aborted).toBe(true)
  })

  it('also give up when the headers arrive and the body does not', async () => {
    vi.useFakeTimers()
    globalThis.fetch = vi.fn(() => Promise.resolve({ ok: true, status: 200, json: () => new Promise(() => {}) }))
    const out = serverTranscribe(new Blob([new Uint8Array(800)]), 'audio/webm').catch((e) => e)
    await vi.advanceTimersByTimeAsync(TIMEOUTS.stt + 10)
    expect((await out).name).toBe('TimeoutError')
  })

  it('sends the round id so the engine can hint the recogniser', async () => {
    let body
    globalThis.fetch = vi.fn((url, init) => { body = init.body; return Promise.resolve({ ok: true, json: () => Promise.resolve({}) }) })
    await serverTranscribe(new Blob([new Uint8Array(800)]), 'audio/webm', '', 'en', null, 'round-1')
    expect(body.get('round_id')).toBe('round-1')
  })
})
