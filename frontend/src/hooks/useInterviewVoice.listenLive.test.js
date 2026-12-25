// @vitest-environment jsdom
//
// listenLive server-STT path: when uses_server_stt && mediaStream, do not require
// browser SpeechRecognition; record via MediaRecorder and POST /stt/transcribe/.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'

vi.mock('../api/interviews', () => ({
  interviewsApi: { getVoiceConfig: vi.fn(() => Promise.resolve({})) },
}))

import { useInterviewVoice, _resetSpeechUnlockStateForTests } from './useInterviewVoice'

function installMediaRecorder() {
  const instances = []
  class FakeMediaRecorder {
    constructor(stream, opts) {
      this.stream = stream
      this.opts = opts
      this.state = 'inactive'
      this.ondataavailable = null
      this.onstop = null
      instances.push(this)
    }
    start() {
      this.state = 'recording'
    }
    stop() {
      this.state = 'inactive'
      const blob = new Blob([new Uint8Array(800)], { type: 'audio/webm' })
      if (this.ondataavailable) this.ondataavailable({ data: blob })
      if (this.onstop) this.onstop()
    }
  }
  FakeMediaRecorder.isTypeSupported = () => true
  window.MediaRecorder = FakeMediaRecorder
  return instances
}

function installAudioContext({ level = 0 } = {}) {
  // level 0–1 → byte avg via avg/80 scale used by the hook
  const byteAvg = Math.round(level * 80)
  window.AudioContext = class {
    constructor() {
      this.state = 'running'
    }
    createMediaStreamSource() {
      return { connect: () => {} }
    }
    createAnalyser() {
      return {
        fftSize: 256,
        frequencyBinCount: 128,
        getByteFrequencyData: (arr) => { arr.fill(byteAvg) },
        getFloatTimeDomainData: (arr) => { arr.fill(level) },
      }
    }
    close() {}
    resume() { return Promise.resolve() }
  }
  window.webkitAudioContext = window.AudioContext
}

function mockFetchWithServerStt() {
  globalThis.fetch = vi.fn((url, init) => {
    const u = String(url)
    if (u.includes('/stt/config/')) {
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({
          uses_server_stt: true,
          stt_provider: 'vosk',
        }),
      })
    }
    if (u.includes('/stt/transcribe/')) {
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({
          transcript: 'hello from server',
          filtered_text: 'hello from server',
          confidence: 0.9,
          provider: 'vosk',
          is_final: true,
          word_count: 3,
        }),
      })
    }
    return Promise.resolve({ ok: true, json: () => Promise.resolve({}) })
  })
}

beforeEach(() => {
  _resetSpeechUnlockStateForTests()
  delete window.SpeechRecognition
  delete window.webkitSpeechRecognition
  mockFetchWithServerStt()
  installMediaRecorder()
  installAudioContext({ level: 0 })
})

afterEach(() => {
  _resetSpeechUnlockStateForTests()
  delete window.MediaRecorder
  delete window.AudioContext
  delete window.webkitAudioContext
  delete window.SpeechRecognition
  delete window.webkitSpeechRecognition
  vi.restoreAllMocks()
})

describe('listenLive server STT path', () => {
  it('returns unsupported when neither server STT nor SpeechRecognition is available', async () => {
    globalThis.fetch = vi.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({}) }),
    )
    const { result } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config).toBeTruthy())
    // uses_server_stt stays false with empty configs
    const out = await result.current.listenLive(null, {})
    expect(out.reason).toBe('unsupported')
    expect(out.provider).toBe('none')
  })

  it('does not early-return unsupported when server STT is on and SpeechRecognition is missing', async () => {
    const { result } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config.uses_server_stt).toBe(true))

    const mediaStream = { id: 'fake-stream' }
    let settled
    await act(async () => {
      settled = result.current.listenLive(mediaStream, { maxDuration: 5000, silenceMs: 200 })
    })

    // Still listening — not the unsupported short-circuit.
    expect(result.current.isListening).toBe(true)

    await act(async () => {
      result.current.stopListening()
    })
    const out = await settled
    expect(out.reason).toBe('manual')
    expect(out.transcript).toBe('hello from server')
    expect(out.provider).toBe('vosk')
    expect(globalThis.fetch).toHaveBeenCalledWith(
      '/api/interviews/stt/transcribe/',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('discards the server turn on unmount without resolving as a manual answer', async () => {
    const { result, unmount } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config.uses_server_stt).toBe(true))

    const settled = vi.fn()
    await act(async () => {
      result.current.listenLive({ id: 's' }, { maxDuration: 30000 }).then(settled)
    })
    expect(result.current.isListening).toBe(true)

    unmount()
    await Promise.resolve()
    await Promise.resolve()
    expect(settled).not.toHaveBeenCalled()
  })

  it('keeps the browser captions as the answer when the server transcriber is down', async () => {
    let recognizer
    window.SpeechRecognition = class {
      constructor() { recognizer = this }
      start() {}
      stop() {}
      abort() {}
    }
    const base = globalThis.fetch
    globalThis.fetch = vi.fn((url, init) => {
      if (String(url).includes('/stt/transcribe/')) {
        return Promise.resolve({
          ok: false, status: 503,
          json: () => Promise.resolve({ error_code: 'stt_unavailable', message: 'down' }),
        })
      }
      return base(url, init)
    })
    const { result } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config.uses_server_stt).toBe(true))
    let settled
    await act(async () => {
      settled = result.current.listenLive({ id: 's' }, { maxDuration: 5000, autoSubmit: false, onInterim: () => {} })
    })
    await act(async () => {
      recognizer.onresult({ results: [[{ transcript: 'I would check the pod logs first' }]] })
    })
    await act(async () => { result.current.stopListening() })
    const out = await settled
    expect(out.provider).toBe('browser_fallback')
    expect(out.transcript).toBe('I would check the pod logs first')
    expect(out.stt_fallback).toBe(true)
  })

  it('still reports an error when the server is down and there were no captions', async () => {
    const base = globalThis.fetch
    globalThis.fetch = vi.fn((url, init) => {
      if (String(url).includes('/stt/transcribe/')) {
        return Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({ error_code: 'stt_unavailable' }) })
      }
      return base(url, init)
    })
    const { result } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config.uses_server_stt).toBe(true))
    let settled
    await act(async () => { settled = result.current.listenLive({ id: 's' }, { maxDuration: 5000 }) })
    await act(async () => { result.current.stopListening() })
    const out = await settled
    expect(out.reason).toBe('error')
    expect(out.error_code).toBe('stt_unavailable')
  })

  it('reports isTranscribing while the server transcript is pending so no second turn opens', async () => {
    let release
    const gate = new Promise((r) => { release = r })
    const base = globalThis.fetch
    globalThis.fetch = vi.fn(async (url, init) => {
      if (String(url).includes('/stt/transcribe/')) {
        await gate
        return { ok: true, json: () => Promise.resolve({ transcript: 'late words', confidence: 0.9, provider: 'faster_whisper' }) }
      }
      return base(url, init)
    })
    const { result } = renderHook(() => useInterviewVoice())
    await waitFor(() => expect(result.current.config.uses_server_stt).toBe(true))
    let settled
    await act(async () => { settled = result.current.listenLive({ id: 's' }, { maxDuration: 5000 }) })
    await act(async () => { result.current.stopListening() })
    await waitFor(() => expect(result.current.isTranscribing).toBe(true))
    expect(result.current.isListening).toBe(false)
    await act(async () => { release(); await settled })
    expect(result.current.isTranscribing).toBe(false)
    expect((await settled).transcript).toBe('late words')
  })
})

describe('listenLive(): whole-answer recognition', () => {
  it('recognises the finished answer from one recording when it was split into pieces', async () => {
    installMediaRecorder()
    installAudioContext()
    const uploads = []
    globalThis.fetch = vi.fn((url) => {
      if (!String(url).includes('transcribe')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(
          String(url).includes('stt') ? { uses_server_stt: true, segmented_stt: true } : {},
        ) })
      }
      uploads.push(url)
      const transcript = uploads.length === 1 ? 'I would restart' : 'I would restart the service.'
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ transcript, confidence: 0.9 }) })
    })
    vi.useFakeTimers()
    const { result } = renderHook(() => useInterviewVoice())
    await act(async () => { await vi.advanceTimersByTimeAsync(5) })
    let turn
    await act(async () => { turn = result.current.listenLive({ getAudioTracks: () => [], getVideoTracks: () => [] }, {}) })
    await act(async () => { await vi.advanceTimersByTimeAsync(9500) })   // one forced piece
    await act(async () => { result.current.stopListening() })
    await act(async () => { await vi.advanceTimersByTimeAsync(50) })
    expect((await turn).transcript).toBe('I would restart the service.')
    vi.useRealTimers()
  })
})

describe('listenLive(): an answer that ends by itself is not recognised twice', () => {
  it('uploads only the pause-delimited pieces', async () => {
    installMediaRecorder()
    let level = 0.001
    installAudioContext()
    const Base = window.AudioContext
    window.AudioContext = class extends Base {
      createAnalyser() {
        return { ...super.createAnalyser(), getFloatTimeDomainData: (a) => a.fill(level) }
      }
    }
    window.webkitAudioContext = window.AudioContext
    let uploads = 0
    globalThis.fetch = vi.fn((url) => {
      if (!String(url).includes('transcribe')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(
          String(url).includes('stt') ? { uses_server_stt: true, segmented_stt: true } : {},
        ) })
      }
      uploads += 1
      return Promise.resolve({ ok: true, json: () => Promise.resolve({
        transcript: 'I would restart the service and then check the logs.', confidence: 0.9,
      }) })
    })
    vi.useFakeTimers()
    const { result } = renderHook(() => useInterviewVoice())
    await act(async () => { await vi.advanceTimersByTimeAsync(5) })
    let turn
    await act(async () => { turn = result.current.listenLive({ getAudioTracks: () => [], getVideoTracks: () => [] }, {}) })
    await act(async () => { await vi.advanceTimersByTimeAsync(800) })
    level = 0.3
    await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
    level = 0.001
    await act(async () => { await vi.advanceTimersByTimeAsync(12000) })
    const out = await turn
    expect(out.reason).toBe('silence')
    expect(out.transcript).toBe('I would restart the service and then check the logs.')
    expect(uploads).toBe(1)
    vi.useRealTimers()
  })
})
