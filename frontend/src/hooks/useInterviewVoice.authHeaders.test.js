// @vitest-environment jsdom
//
// Server TTS / STT use raw fetch. The backend rejects cookie-authenticated POSTs without
// X-Requested-With, so both calls must send it (and the bearer token when one is held).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'

vi.mock('../api/interviews', () => ({
  interviewsApi: { getVoiceConfig: vi.fn(() => Promise.resolve({})) },
}))

const refreshSession = vi.fn()
vi.mock('../api/client', () => ({ refreshSession: (...a) => refreshSession(...a), default: {} }))

import { useAuthStore } from '../store/authStore'
import { authHeaders, useInterviewVoice, _resetSpeechUnlockStateForTests } from './useInterviewVoice'

function installMediaRecorder() {
  class FakeMediaRecorder {
    constructor() { this.state = 'inactive'; this.ondataavailable = null; this.onstop = null }
    start() { this.state = 'recording' }
    stop() {
      this.state = 'inactive'
      const blob = new Blob([new Uint8Array(800)], { type: 'audio/webm' })
      if (this.ondataavailable) this.ondataavailable({ data: blob })
      if (this.onstop) this.onstop()
    }
  }
  FakeMediaRecorder.isTypeSupported = () => true
  window.MediaRecorder = FakeMediaRecorder
}

function mockFetch(config) {
  globalThis.fetch = vi.fn((url) => {
    const u = String(url)
    if (u.includes('/stt/config/')) return Promise.resolve({ ok: true, json: () => Promise.resolve(config.stt || {}) })
    if (u.includes('/tts/config/')) return Promise.resolve({ ok: true, json: () => Promise.resolve(config.tts || {}) })
    if (u.includes('/stt/transcribe/')) {
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ transcript: 'ok then', confidence: 0.9, provider: 'x' }) })
    }
    if (u.includes('/tts/synthesize/')) {
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ provider: 'browser', audio_b64: null }) })
    }
    return Promise.resolve({ ok: true, json: () => Promise.resolve({}) })
  })
}

// The persisted store cannot be written to in this environment (no web storage), so the
// token is supplied by stubbing getState, which is all authHeaders reads.
function holdToken(token) {
  vi.spyOn(useAuthStore, 'getState').mockReturnValue({ accessToken: token })
}

beforeEach(() => {
  _resetSpeechUnlockStateForTests()
  delete window.SpeechRecognition
  delete window.webkitSpeechRecognition
  installMediaRecorder()
  holdToken(null)
})

afterEach(() => {
  _resetSpeechUnlockStateForTests()
  delete window.MediaRecorder
  vi.restoreAllMocks()
})

describe('authHeaders', () => {
  it('always proves the request came from our JS', () => {
    expect(authHeaders()['X-Requested-With']).toBe('XMLHttpRequest')
  })

  it('adds the bearer token when the store holds one, and none otherwise', () => {
    expect(authHeaders().Authorization).toBeUndefined()
    holdToken('tok123')
    expect(authHeaders().Authorization).toBe('Bearer tok123')
  })
})

describe('server STT / TTS requests', () => {
  it('sends X-Requested-With (+ bearer) on /stt/transcribe/', async () => {
    holdToken('tok123')
    mockFetch({ stt: { uses_server_stt: true, stt_provider: 'faster_whisper' } })
    const { result } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config.uses_server_stt).toBe(true))
    window.AudioContext = undefined
    let settled
    await act(async () => { settled = result.current.listenLive({ id: 's' }, { maxDuration: 5000 }) })
    await act(async () => { result.current.stopListening() })
    await settled
    const call = globalThis.fetch.mock.calls.find(([u]) => String(u).includes('/stt/transcribe/'))
    expect(call).toBeTruthy()
    expect(call[1].headers['X-Requested-With']).toBe('XMLHttpRequest')
    expect(call[1].headers.Authorization).toBe('Bearer tok123')
    expect(call[1].credentials).toBe('same-origin')
  })

  it('sends X-Requested-With on /tts/synthesize/', async () => {
    mockFetch({ tts: { uses_server_tts: true, tts_provider: 'piper' } })
    const { result } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config.uses_server_tts).toBe(true))
    await act(async () => { await result.current.speak('Walk me through the logs.', 'US_F_ZIRA') })
    const call = globalThis.fetch.mock.calls.find(([u]) => String(u).includes('/tts/synthesize/'))
    expect(call).toBeTruthy()
    expect(call[1].headers['X-Requested-With']).toBe('XMLHttpRequest')
    expect(call[1].headers['Content-Type']).toBe('application/json')
  })
})

describe('an expired access token', () => {
  it('is renewed through the shared refresh and the request sent again', async () => {
    holdToken('old')
    mockFetch({ tts: { uses_server_tts: true, tts_provider: 'piper' } })
    const plain = globalThis.fetch.getMockImplementation()
    globalThis.fetch.mockImplementation((url, init) => (
      String(url).includes('/tts/synthesize/') && init.headers.Authorization === 'Bearer old'
        ? Promise.resolve({ ok: false, status: 401, json: () => Promise.resolve({}) })
        : plain(url, init)
    ))
    refreshSession.mockImplementation(async () => { holdToken('new') })
    const { result } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config.uses_server_tts).toBe(true))
    await act(async () => { await result.current.speak('Walk me through the logs.', 'US_F_ZIRA') })
    const sent = globalThis.fetch.mock.calls.filter(([u]) => String(u).includes('/tts/synthesize/'))
    expect(refreshSession).toHaveBeenCalledTimes(1)
    expect(sent.map(([, init]) => init.headers.Authorization)).toEqual(['Bearer old', 'Bearer new'])
  })
})
