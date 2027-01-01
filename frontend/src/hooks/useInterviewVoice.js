/**
 * useInterviewVoice.js
 *
 * Unified voice hook for FixitLab interview room.
 *
 * TTS:  Browser SpeechSynthesis by default. When the backend reports
 *       uses_server_tts (Piper / IndicF5 via FIXITLAB_* env), speak() POSTs to
 *       /api/interviews/tts/synthesize/ and plays the returned audio.
 * STT:  Browser SpeechRecognition by default. When uses_server_stt is set
 *       (faster-whisper / IndicWhisper / vosk), listen() can POST recorded
 *       blobs to /api/interviews/stt/transcribe/. The desktop app always takes
 *       this path: the engine transcribes on this computer.
 *
 * Both paths are transparent to callers — the same speak() / listen() API
 * works regardless of which backend is active.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createChunkPlayer } from './interview/chunkQueue'
import { createSegmentQueue, mergeSegments, createPartialPreview } from './interview/segmentedStt'
import { createInterimStore } from './interview/interimStore'
import { splitSentences } from './interview/sentences'
import { genderOfCode, pickInterviewerVoice } from './interview/voicePick'
import { toWav16k } from './interview/wav'
import { createSpeechGate, toPcm16 } from './interview/speechGate'
import {
  computeSilenceWindow, createPauseTracker,
} from './interview/silencePolicy'
import { createTurnDetector, levelDb, FRAME_MS } from './interview/vad'
import { interviewsApi } from '../api/interviews'
import { refreshSession } from '../api/client'
import { ensureDesktopSession } from '../desktop/api'
import { IS_DESKTOP } from '../desktop/env'

// ---------------------------------------------------------------------------
// Browser voice picker (used for browser TTS fallback)
//
// NATURALNESS (FIX 2): browsers expose a mix of voices of wildly different
// quality on the same OS — the old robotic eSpeak/"Microsoft David Desktop"
// engines sit in the same list as modern on-device NEURAL voices (e.g.
// "Microsoft Aria Online (Natural)", Google's "en-US" WaveNet voices, Apple's
// "Samantha"/"Ava"/Siri voices). We score the list so we always reach for the
// most human-sounding LOCAL/neural voice for the right accent instead of
// whatever the OS picked as #0 (often the worst one). This is the single
// biggest free win for sounding less robotic.
//
// NOTE: truly human-grade TTS needs a paid/local-neural model (ElevenLabs,
// Azure Neural, Piper, etc.) — that is explicitly out of scope / forbidden
// here. This gets as close as free in-browser voices allow.
// ---------------------------------------------------------------------------

// Names that signal a high-quality neural/natural voice, in rough rank order.
// These substrings appear in the voiceURI/name across Chrome, Edge, Safari.
const _NATURAL_NAME_HINTS = [
  'natural', 'neural', 'wavenet', 'premium', 'enhanced', 'siri',
  // Modern Edge/Windows neural voices.
  'aria', 'jenny', 'guy', 'libby', 'ryan', 'sonia', 'natasha', 'clara',
  'neerja', 'prabhat',
  // Apple's better voices (macOS/iOS) — far smoother than the legacy "Fred".
  'ava', 'samantha', 'allison', 'zoe', 'evan', 'nathan', 'serena', 'daniel',
  // Google's voices (Chrome/Android) are decent and usually contain "Google".
  'google',
]

// Names that are notably ROBOTIC — actively de-prioritise these even if the OS
// lists them first or they match the locale.
const _ROBOTIC_NAME_HINTS = [
  'espeak', 'pico', 'compact', 'david', 'mark', 'zira', 'hazel', 'fred',
  'albert', 'bad news', 'good news', 'bahh', 'bells', 'boing', 'bubbles',
  'cellos', 'deranged', 'eddy', 'flo', 'grandma', 'grandpa', 'jester',
  'organ', 'reed', 'rocko', 'sandy', 'shelley', 'superstar', 'trinoids',
  'whisper', 'wobble', 'zarvox', 'junior', 'kathy', 'ralph', 'novelty',
]

function _voiceNaturalnessScore(voice, locale) {
  if (!voice) return -Infinity
  const name = (voice.name || '').toLowerCase()
  const uri = (voice.voiceURI || '').toLowerCase()
  const hay = `${name} ${uri}`
  let score = 0

  // Strongly reward known-natural markers (earlier in the list = higher weight).
  _NATURAL_NAME_HINTS.forEach((hint, i) => {
    if (hay.includes(hint)) score += 40 - i
  })
  // "(Natural)" / "Neural" in the display name is the clearest signal of all.
  if (/\bnatural\b|\bneural\b/.test(hay)) score += 60

  // Penalise the legacy robotic engines hard.
  _ROBOTIC_NAME_HINTS.forEach((hint) => {
    if (hay.includes(hint)) score -= 50
  })
  // eSpeak "compact"/"desktop" variants are the worst.
  if (hay.includes('desktop') || hay.includes('compact')) score -= 25

  // Locale fit: exact match best, language-family match good, else mild penalty.
  const base = (locale || 'en-US').split('-')[0]
  if (voice.lang === locale) score += 30
  else if (voice.lang?.startsWith(base)) score += 18
  else score -= 20 // wrong language entirely — avoid unless nothing else.

  // localService voices play instantly & offline; "online" neural voices sound
  // best but can lag. Give a small nudge to local so the convo stays snappy,
  // but not enough to override a clearly-natural online voice.
  if (voice.localService) score += 6

  // Tie-breaker toward the ROUND's language, not English specifically. This
  // used to be an unconditional `startsWith('en') += 8`, which handed English
  // voices a bonus even when the caller asked for a non-English locale — on a
  // hi-IN round an en-US voice scored 8 above an equally-natural hi-IN one and
  // could win outright once the +18 family match tied. Keying off `base` keeps
  // the original intent (English rounds still get it, since base === 'en') and
  // makes the scorer correct for every other locale without needing a separate
  // round-language plumb-through.
  if (voice.lang?.startsWith(base)) score += 8

  return score
}

// Rank ALL voices for a locale, best-first. Exposed so the in-room voice picker
// can present the most natural options at the top of the dropdown.
// macOS also lists joke and effect voices, and dozens of other languages: none suit an interviewer.
const NOVELTY_VOICE = /^(albert|bad news|bahh|bells|boing|bubbles|cellos|deranged|good news|hysterical|jester|organ|superstar|trinoids|whisper|wobble|zarvox|fred|junior|kathy|ralph|eddy|flo|grandma|grandpa|reed|rocko|sandy|shelley)\b/i

function interviewerVoices(voices, locale) {
  const language = locale.slice(0, 2).toLowerCase()
  const usable = voices.filter((v) => v.lang?.toLowerCase().startsWith(language) && !NOVELTY_VOICE.test(v.name))
  return usable.length ? usable : voices
}

function rankVoicesByNaturalness(voices, locale) {
  return [...(voices || [])]
    .map((v) => ({ v, s: _voiceNaturalnessScore(v, locale) }))
    .sort((a, b) => b.s - a.s)
    .map((x) => x.v)
}

function pickBrowserVoice(hint, locale, preferredURI, gender) {
  if (!window.speechSynthesis) return null
  const voices = window.speechSynthesis.getVoices()
  if (!voices.length) return null
  // The desktop app and Indian personas choose by gender and accent, never by the OS's order.
  if (IS_DESKTOP || /-IN$/i.test(locale || '')) {
    if (!IS_DESKTOP && preferredURI) {
      const chosen = voices.find(v => v.voiceURI === preferredURI)
      if (chosen) return chosen
    }
    const picked = pickInterviewerVoice(voices, { language: (locale || 'en').slice(0, 2), gender })
    if (picked) return picked.voice
  }
  // An explicit in-room user choice always wins — the candidate is in control.
  if (preferredURI) {
    const chosen = voices.find(v => v.voiceURI === preferredURI)
    if (chosen) return chosen
  }
  // An admin/persona hint (e.g. "Neerja", "Samantha") is a strong preference,
  // but only if that named voice exists; otherwise fall through to ranking.
  if (hint) {
    const match = voices.find(v => v.name.toLowerCase().includes(hint.toLowerCase()))
    // The default persona hint ('Zira', 'David', 'Mark') names legacy SAPI voices
    // that the naturalness ranker itself marks robotic. Honour the hint only when
    // it is not a robotic voice, or when nothing clearly better is installed.
    if (match) {
      const best = rankVoicesByNaturalness(voices, locale)[0]
      const hintScore = _voiceNaturalnessScore(match, locale)
      if (!best || hintScore >= 0 || _voiceNaturalnessScore(best, locale) - hintScore < 40) return match
    }
  }
  // No explicit choice → pick the most natural-sounding voice for this accent.
  const ranked = rankVoicesByNaturalness(voices, locale)
  return ranked[0] || voices[0]
}

// ---------------------------------------------------------------------------
// Sentence segmentation + natural pauses (FIX 2)
//
// Speaking a long paragraph as ONE utterance is what makes Web Speech sound
// monotone — there's no breath, no beat between thoughts. We split the reply
// into sentence-ish chunks and speak them as a queue with a short, slightly
// randomised gap between them. The result is a more conversational cadence
// (a tiny "thinking" beat after a question mark, a shorter beat after a comma
// clause) without any paid API.
// ---------------------------------------------------------------------------

function segmentForSpeech(text) {
  const clean = (text || '').replace(/\s+/g, ' ').trim()
  if (!clean) return []
  // One sentence at a time, then also break very long comma-spliced clauses so we still get a breath.
  const out = []
  for (const seg of splitSentences(clean)) {
    const s = seg.trim()
    if (!s) continue
    if (s.length <= 140) {
      out.push(s)
    } else {
      // Long sentence — break on a comma/semicolon/dash boundary near halves so
      // no single utterance runs on robotically.
      let buf = ''
      for (const part of s.split(/(?<=[,;:—-])\s+/)) {
        if ((buf + ' ' + part).trim().length > 140 && buf) {
          out.push(buf.trim())
          buf = part
        } else {
          buf = (buf ? buf + ' ' : '') + part
        }
      }
      if (buf.trim()) out.push(buf.trim())
    }
  }
  return out
}

// Pause (ms) AFTER a segment, derived from its trailing punctuation so the
// cadence feels human: a real beat after a question, a clear stop after a
// period, a light lilt after a comma.
function pauseAfter(segment) {
  const last = segment.trim().slice(-1)
  if (last === '?') return 340
  if (last === '!') return 280
  if (last === '.') return 240
  if (last === ',' || last === ';' || last === ':') return 150
  return 200
}

// "Still thinking" / end-of-speech detection now lives in ./interview/silencePolicy.js

import { userScopedKey } from '../utils/userScopedStorage'
import { useAuthStore } from '../store/authStore'

const VOICE_STORAGE_BASE = 'fixitlab.interview.voiceURI'

function voiceStorageKey() {
  const userId = useAuthStore.getState().user?.id
  return userScopedKey(VOICE_STORAGE_BASE, userId)
}

function loadPersistedVoiceURI() {
  try {
    return window.localStorage.getItem(voiceStorageKey()) || ''
  } catch {
    return ''
  }
}

function persistVoiceURI(uri) {
  try {
    const key = voiceStorageKey()
    if (uri) window.localStorage.setItem(key, uri)
    else window.localStorage.removeItem(key)
  } catch { /* storage unavailable — non-fatal */ }
}

// The desktop app's Chromium has the speech API but no speech service behind it,
// so it always fails; the desktop records and transcribes locally instead.
function getSpeechRecognition() {
  return IS_DESKTOP ? undefined : window.SpeechRecognition || window.webkitSpeechRecognition
}

/** Offline capability probe for preflight (no paid APIs). */
export function detectSpeechCapabilities() {
  if (typeof window === 'undefined') {
    return { stt: false, tts: false, any: false }
  }
  const stt = !!getSpeechRecognition()
  const tts = !!window.speechSynthesis
  return { stt, tts, any: stt || tts }
}

// ---------------------------------------------------------------------------
// Audio playback helper (for server TTS base64 audio)
// ---------------------------------------------------------------------------

let _currentAudio = null

async function playBase64Audio(base64, mime = 'audio/mpeg') {
  if (_currentAudio) {
    _currentAudio.pause()
    _currentAudio = null
  }
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))
  // Web Audio first: the desktop app's content security policy has no media source
  // for blob: URLs, so an <audio> element is refused there and the line is never heard.
  const stopped = { current: false }
  const handle = { pause: () => { stopped.current = true } }
  _currentAudio = handle
  const source = await decodeForPlayback(bytes)
  if (stopped.current) return undefined
  if (source) {
    return new Promise((resolve) => {
      let timer
      const finish = () => { clearTimeout(timer); resolve() }
      handle.pause = () => { try { source.stop() } catch { /* already ended */ } finish() }
      source.onended = finish
      // Never leave the turn hanging if the output device goes away mid-sentence.
      timer = setTimeout(finish, source.buffer.duration * 1000 + 3000)
      source.start()
    })
  }
  const url = URL.createObjectURL(new Blob([bytes], { type: mime }))
  const audio = new Audio(url)
  _currentAudio = audio
  return new Promise((resolve, reject) => {
    let done = false
    const finish = () => { if (done) return; done = true; URL.revokeObjectURL(url); resolve() }
    audio.onended = finish
    // A barge-in / cancelSpeech pauses the audio — treat that as "finished" so
    // the awaited speak() promise resolves instead of hanging mid-utterance.
    audio.onpause = finish
    audio.onerror = (e) => { if (done) return; done = true; URL.revokeObjectURL(url); reject(e) }
    audio.play().catch(reject)
  })
}

/** A ready-to-start Web Audio source, or null when this browser cannot play it that way. */
async function decodeForPlayback(bytes) {
  try {
    ensureAudioGraph()
    const ctx = _unlockAudioCtx
    if (!ctx?.decodeAudioData) return null
    if (ctx.state !== 'running') await ctx.resume()
    if (ctx.state !== 'running') return null
    const buffer = await ctx.decodeAudioData(bytes.slice().buffer)
    const source = ctx.createBufferSource()
    source.buffer = buffer
    source.connect(ctx.destination)
    return source
  } catch {
    return null
  }
}

function stopAudio({ cancelSynth = true } = {}) {
  if (_currentAudio) {
    _currentAudio.pause()
    _currentAudio = null
  }
  // Never cancel the synth while a Join→startRound hold is keeping Chrome's
  // user-gesture unlock alive — that is the #1 cause of post-join silence.
  if (cancelSynth && window.speechSynthesis && !_speechHoldActive) {
    window.speechSynthesis.cancel()
  }
}

// Keep one AudioContext alive — creating+closing on every unlock can leave
// Chrome/Safari without a primed audio graph after an await (startRound).
let _unlockAudioCtx = null
let _primeCooldownUntil = 0
// True while speak() owns the synthesis queue — skip silent primes that steal
// the queue / cancel race with the real interviewer line.
let _speakInFlight = false
// Set during a real user gesture (Test / Join / Hear interviewer). Survives
// awaits so post-startRound TTS does not call cancel() and drop the unlock.
let _speechGestureUnlocked = false
// Keep a near-silent utterance queued across long awaits (startRound API).
let _speechHoldActive = false
let _speechHoldTimer = null
// When true, hold still blocks cancelSpeech from wiping the synth, but no new
// near-silent primes are enqueued (used right before the real interviewer line).
let _holdPrimesPaused = false

/**
 * Hold Chrome's speech unlock across an await that leaves the user-gesture
 * stack (e.g. interviewsApi.startRound). Call from Join / Begin click, then
 * releaseSpeechHold() after the real interviewer speak() finishes.
 */
export function holdSpeechUnlock() {
  if (typeof window === 'undefined' || !window.speechSynthesis) return
  _speechGestureUnlocked = true
  _speechHoldActive = true
  _holdPrimesPaused = false
  const tick = () => {
    if (!_speechHoldActive || !window.speechSynthesis) return
    try {
      if (window.speechSynthesis.paused) window.speechSynthesis.resume()
      try {
        if (_unlockAudioCtx?.state === 'suspended') _unlockAudioCtx.resume().catch(() => {})
      } catch { /* non-fatal */ }
      // Never inject a prime while speak() owns the queue — that races the
      // gesture warm-up / interviewer line and is a common silence cause.
      if (
        _holdPrimesPaused
        || _speakInFlight
        || window.speechSynthesis.speaking
        || window.speechSynthesis.pending
      ) {
        _speechHoldTimer = setTimeout(tick, 1800)
        return
      }
      // Chrome ignores volume=0 primes for autoplay unlock — use a barely
      // audible tick so the gesture grant survives the startRound() await.
      const u = new SpeechSynthesisUtterance('.')
      u.volume = 0.02
      u.rate = 2
      u.pitch = 1
      window.speechSynthesis.speak(u)
    } catch { /* non-fatal */ }
    _speechHoldTimer = setTimeout(tick, 1800)
  }
  if (_speechHoldTimer) clearTimeout(_speechHoldTimer)
  tick()
}

/** Stop injecting hold primes but keep cancelSpeech from wiping the synth. */
export function pauseSpeechHoldPrimes() {
  _holdPrimesPaused = true
  if (_speechHoldTimer) {
    clearTimeout(_speechHoldTimer)
    _speechHoldTimer = null
  }
}

export function releaseSpeechHold() {
  _speechHoldActive = false
  _holdPrimesPaused = false
  if (_speechHoldTimer) {
    clearTimeout(_speechHoldTimer)
    _speechHoldTimer = null
  }
}

/**
 * Re-assert unlock after an await leaves the user-gesture stack (startRound).
 * Safe to call mid-hold: resumes synth/audio graph and primes only if idle.
 */
export function reassertSpeechUnlockAfterAwait({ allowPrime = true } = {}) {
  if (typeof window === 'undefined') return
  _speechGestureUnlocked = true
  resumeSpeechSynthesis()
  ensureAudioGraph()
  if (!allowPrime) return
  if (!window.speechSynthesis) return
  if (_speakInFlight || window.speechSynthesis.speaking || window.speechSynthesis.pending) return
  if (_holdPrimesPaused) return
  try {
    const now = Date.now()
    if (now < _primeCooldownUntil) return
    _primeCooldownUntil = now + 500
    const u = new SpeechSynthesisUtterance('.')
    u.volume = 0.02
    u.rate = 2
    u.pitch = 1
    window.speechSynthesis.speak(u)
  } catch { /* non-fatal */ }
}

/** Wait for SpeechSynthesis to go idle without cancel() (cancel drops Chrome unlock). */
function waitForSynthIdle(maxMs = 900) {
  return new Promise((resolve) => {
    if (typeof window === 'undefined' || !window.speechSynthesis) {
      resolve()
      return
    }
    const start = Date.now()
    const tick = () => {
      const s = window.speechSynthesis
      if (!s.speaking && !s.pending) {
        resolve()
        return
      }
      if (Date.now() - start >= maxMs) {
        resolve()
        return
      }
      setTimeout(tick, 40)
    }
    tick()
  })
}

/** Test-only: reset module speech unlock flags between Vitest cases. */
export function _resetSpeechUnlockStateForTests() {
  _speakInFlight = false
  _speechGestureUnlocked = false
  _speechHoldActive = false
  _holdPrimesPaused = false
  _primeCooldownUntil = 0
  if (_speechHoldTimer) {
    clearTimeout(_speechHoldTimer)
    _speechHoldTimer = null
  }
}

export function _getSpeechUnlockStateForTests() {
  return {
    gestureUnlocked: _speechGestureUnlocked,
    holdActive: _speechHoldActive,
    holdPrimesPaused: _holdPrimesPaused,
    speakInFlight: _speakInFlight,
  }
}

function ensureAudioGraph() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext
    if (!Ctx) return
    if (!_unlockAudioCtx || _unlockAudioCtx.state === 'closed') {
      _unlockAudioCtx = new Ctx()
    }
    if (_unlockAudioCtx.state === 'suspended') {
      _unlockAudioCtx.resume().catch(() => {})
    }
    // Silent tick keeps the graph "used" under autoplay policy.
    const osc = _unlockAudioCtx.createOscillator()
    const gain = _unlockAudioCtx.createGain()
    gain.gain.value = 0.0001
    osc.connect(gain)
    gain.connect(_unlockAudioCtx.destination)
    osc.start()
    osc.stop(_unlockAudioCtx.currentTime + 0.02)
  } catch { /* non-fatal */ }
}

/**
 * Chrome/Safari often start with speechSynthesis paused until a user gesture.
 * Call on Join / Begin / Test (during the gesture). Prefer this over resume-only
 * so the AudioContext unlock survives the startRound() await.
 *
 * Soft mode (during speak): resume + audio graph only — never enqueue a silent
 * SpeechSynthesis utterance that would race with the real line.
 */
export function unlockSpeech({ soft = false } = {}) {
  if (typeof window === 'undefined') return
  try {
    if (window.speechSynthesis?.paused) window.speechSynthesis.resume()
  } catch { /* non-fatal */ }
  ensureAudioGraph()
  if (!soft) _speechGestureUnlocked = true
  if (soft || _speakInFlight) return
  try {
    if (window.speechSynthesis) {
      // Avoid stacking silent primes — that fills Chrome's queue and starves
      // the real interviewer utterance.
      const now = Date.now()
      if (now < _primeCooldownUntil) return
      _primeCooldownUntil = now + 800
      // Non-zero volume required — Chrome does not treat volume=0 as unlock.
      const u = new SpeechSynthesisUtterance('.')
      u.volume = 0.02
      u.rate = 2
      u.pitch = 1
      window.speechSynthesis.speak(u)
    }
  } catch { /* non-fatal */ }
}

/** Resume TTS that Chrome paused while the tab was backgrounded / after awaits. */
export function resumeSpeechSynthesis() {
  if (typeof window === 'undefined') return
  try {
    if (window.speechSynthesis?.paused) window.speechSynthesis.resume()
  } catch { /* non-fatal */ }
  try {
    if (_unlockAudioCtx?.state === 'suspended') {
      _unlockAudioCtx.resume().catch(() => {})
    }
  } catch { /* non-fatal */ }
}

async function waitForBrowserVoices(maxMs = 2400) {
  if (!window.speechSynthesis) return
  const start = Date.now()
  while (Date.now() - start < maxMs) {
    if (window.speechSynthesis.getVoices().length) return
    await new Promise((r) => setTimeout(r, 80))
  }
}

function speakBrowserUtterance(seg, { voice, locale, rate, pitch, onStart }) {
  return new Promise((resolve) => {
    let settled = false
    let started = false
    let stuckTimer
    let earlyStartTimer
    let speakingPoll
    let endWatch
    let hardCap

    let startNotified = false
    const notifyStart = () => {
      if (startNotified) return
      startNotified = true
      try { onStart?.() } catch { /* listener errors must not break playback */ }
    }

    const finish = (ok) => {
      if (settled) return
      settled = true
      clearTimeout(stuckTimer)
      clearTimeout(earlyStartTimer)
      clearTimeout(hardCap)
      clearInterval(speakingPoll)
      clearInterval(endWatch)
      if (!started && window.speechSynthesis && (window.speechSynthesis.speaking || window.speechSynthesis.pending)) {
        started = true
      }
      resolve(ok ?? started)
    }

    const u = new SpeechSynthesisUtterance(seg)
    u.lang = (voice && voice.lang) || locale || 'en-US'
    u.rate = rate
    u.pitch = pitch
    // Soft AEC half: slightly below unity reduces speaker→mic bleed into STT.
    u.volume = 0.82
    if (voice) u.voice = voice
    u.onstart = () => { started = true; notifyStart() }
    u.onend = () => finish(true)
    u.onerror = () => {
      started = started || !!(window.speechSynthesis?.speaking || window.speechSynthesis?.pending)
      finish(started)
    }
    speakingPoll = setInterval(() => {
      if (window.speechSynthesis?.speaking || window.speechSynthesis?.pending) { started = true; notifyStart() }
    }, 80)

    // If onstart is late, resume only — never re-speak the same Utterance object
    // (Chrome footgun that races/cancels mid-question).
    earlyStartTimer = setTimeout(() => {
      if (started || settled) return
      try {
        if (window.speechSynthesis?.paused) window.speechSynthesis.resume()
        else window.speechSynthesis?.resume?.()
      } catch { /* */ }
    }, 900)

    const stuckMs = Math.min(45000, Math.max(4000, 1500 + seg.length * 85))
    stuckTimer = setTimeout(() => {
      if (settled) return
      if (!started && window.speechSynthesis?.paused) {
        try { window.speechSynthesis.resume() } catch { /* */ }
      }
      if (window.speechSynthesis?.speaking || window.speechSynthesis?.pending) {
        started = true
        // Still speaking — do not finish mid-utterance.
        return
      }
      finish(started)
    }, stuckMs)

    endWatch = setInterval(() => {
      if (settled) return
      if (started && !(window.speechSynthesis?.speaking || window.speechSynthesis?.pending)) {
        finish(true)
      }
    }, 200)

    hardCap = setTimeout(() => finish(started), Math.min(90000, stuckMs + 15000))

    try {
      window.speechSynthesis.resume?.()
      window.speechSynthesis.speak(u)
    } catch {
      finish(false)
    }
  })
}

// ---------------------------------------------------------------------------
// Server TTS call
// ---------------------------------------------------------------------------

/**
 * fetch with the session's headers. An expired access token is renewed through the API client's
 * single shared refresh and the request sent once more, as axios requests are.
 */
// A request that never answers must not freeze the turn.
export const TIMEOUTS = { config: 8000, tts: 20000, stt: 60000 }

function withTimeout(promise, ms, controller) {
  let timer
  const limit = new Promise((_, reject) => {
    timer = setTimeout(() => {
      controller?.abort()
      reject(Object.assign(new Error('The request timed out'), { name: 'TimeoutError' }))
    }, ms)
  })
  return Promise.race([promise, limit]).finally(() => clearTimeout(timer))
}

async function authedFetch(url, { headers, timeout = TIMEOUTS.config, ...init } = {}) {
  const send = async () => {
    const controller = new AbortController()
    const res = await withTimeout(fetch(url, {
      credentials: 'same-origin', ...init, headers: { ...headers, ...authHeaders() }, signal: controller.signal,
    }), timeout, controller)
    // The body is read under the same limit.
    const json = res.json?.bind(res)
    return { ok: res.ok, status: res.status, json: () => withTimeout(json(), timeout, controller) }
  }
  const res = await send()
  if (res.status !== 401) return res
  try {
    await refreshSession()
  } catch {
    if (!IS_DESKTOP) return res
    try { await ensureDesktopSession() } catch { return res }
  }
  return send()
}

async function serverSpeak(text, voiceCode, language) {
  const res = await authedFetch('/api/interviews/tts/synthesize/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, voice_code: voiceCode, language }),
    timeout: TIMEOUTS.tts,
  })
  if (!res.ok) throw new Error('TTS server error')
  return res.json()
}

// These two calls use raw fetch (not the axios client), so they must carry the same proof
// of origin the client adds. The backend REJECTS cookie-authenticated POSTs that lack
// X-Requested-With (apps/auth_app/cookie_auth.py, SECURITY_AUDIT A-01) and the in-memory
// bearer token is only attached by axios - without this, server TTS / STT failed on every
// call and the room silently fell back to the browser voice / Type mode.
export function authHeaders() {
  const headers = {
    'X-CSRFToken': getCsrfToken(),
    'X-Requested-With': 'XMLHttpRequest',
  }
  try {
    const token = useAuthStore.getState().accessToken
    if (token) headers.Authorization = `Bearer ${token}`
  } catch { /* store unavailable (tests) — cookie auth still applies */ }
  return headers
}

function getCsrfToken() {
  return document.cookie
    .split('; ')
    .find(r => r.startsWith('csrftoken='))
    ?.split('=')[1] || ''
}

// ---------------------------------------------------------------------------
// MediaRecorder-based audio capture (for server STT)
// ---------------------------------------------------------------------------

class AudioRecorder {
  constructor() {
    this.mediaRecorder = null
    this.chunks = []
    this.stream = null
  }

  async start(stream) {
    this.stream = stream
    this.chunks = []

    // Prefer webm/opus for best compression + quality
    const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
      ? 'audio/webm;codecs=opus'
      : MediaRecorder.isTypeSupported('audio/webm')
        ? 'audio/webm'
        : 'audio/ogg'

    this.mimeType = mimeType.split(';')[0]
    // The room's stream carries the camera track too. An audio-only mimeType on a stream
    // with video makes Chrome throw NotSupportedError from start(), which silently killed
    // every server-STT turn whenever the camera was on. Record the audio tracks only.
    let source = stream
    try {
      const audioTracks = typeof stream?.getAudioTracks === 'function' ? stream.getAudioTracks() : []
      if (audioTracks.length && typeof MediaStream === 'function' && (stream.getVideoTracks?.().length || 0) > 0) {
        source = new MediaStream(audioTracks)
      }
    } catch { /* fall back to the whole stream */ }
    this.mediaRecorder = new MediaRecorder(source, { mimeType })
    this.mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) this.chunks.push(e.data)
    }
    // A chunk each second, so the piece being recorded can be previewed (see peek).
    this.mediaRecorder.start(1000)
  }

  /** What has been recorded of the current piece, without ending it. */
  peek() {
    return this.chunks.length ? { blob: new Blob(this.chunks, { type: this.mimeType }), mimeType: this.mimeType } : null
  }

  // Close the current piece and immediately start recording the next one on the same stream
  // (each piece is a self-contained file the server can decode). Called only inside a pause.
  async cut() {
    const stream = this.stream
    const piece = await this.stop()
    if (stream) await this.start(stream)
    return piece
  }

  stop() {
    return new Promise((resolve) => {
      if (!this.mediaRecorder || this.mediaRecorder.state === 'inactive') {
        resolve(null)
        return
      }
      this.mediaRecorder.onstop = () => {
        const blob = new Blob(this.chunks, { type: this.mimeType })
        this.chunks = []
        resolve({ blob, mimeType: this.mimeType })
      }
      this.mediaRecorder.stop()
    })
  }
}

// ---------------------------------------------------------------------------
// Server STT (Vosk — active only when the backend reports uses_server_stt)
// ---------------------------------------------------------------------------

export async function serverTranscribe(recorded, recordedType, prompt = '', language = 'en', format = null, roundId = null) {
  let blob = recorded
  let mimeType = recordedType
  if (format === 'wav') {
    try {
      blob = await toWav16k(recorded)
      mimeType = 'audio/wav'
    } catch {
      const err = new Error('That recording could not be read. Please say it again.')
      err.code = 'stt_unavailable'
      throw err
    }
  }
  const form = new FormData()
  form.append('audio_blob', blob, `recording.${mimeType.split('/')[1]}`)
  form.append('mime_type', mimeType)
  if (prompt) form.append('prompt', prompt)
  if (language) form.append('language', language)
  // The engine adds the round's own technical vocabulary to the recogniser's hint.
  if (roundId) form.append('round_id', roundId)

  const started = Date.now()
  let res
  try {
    res = await authedFetch('/api/interviews/stt/transcribe/', { method: 'POST', body: form, timeout: TIMEOUTS.stt })
  } catch (cause) {
    const err = new Error(cause?.name === 'TimeoutError'
      ? 'Speech recognition took too long. Please say it again.' : 'Speech recognition could not be reached.')
    err.code = 'stt_unavailable'
    throw err
  }
  console.debug(`[interview] speech to text: ${Date.now() - started} ms, ${blob.size} bytes`)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    const err = new Error(body.message || 'STT server error')
    err.code = body.error_code || 'stt_unavailable'
    throw err
  }
  return res.json()
}

/** Probability that the newest audio (16 kHz PCM) is a person speaking, from the local engine. */
export async function serverSpeechProbability(pcm) {
  const form = new FormData()
  form.append('pcm', new Blob([pcm], { type: 'application/octet-stream' }), 'voice.pcm')
  const res = await authedFetch('/api/interviews/stt/vad/', { method: 'POST', body: form, timeout: 2000 })
  if (!res.ok) throw new Error('voice activity unavailable')
  return Number((await res.json()).probability)
}

/** A speech gate listening to `source` (the unfiltered microphone) in the audio context `ctx`. */
export function createServerSpeechGate(ctx, source) {
  const analyser = ctx.createAnalyser()
  analyser.fftSize = 32768   // the newest 0.7 s of sound, read whole each time
  source.connect(analyser)
  const data = new Float32Array(analyser.fftSize)
  return createSpeechGate({
    now: Date.now(),
    read: () => {
      analyser.getFloatTimeDomainData(data)
      return toPcm16(data, ctx.sampleRate || 48000)
    },
    send: serverSpeechProbability,
  })
}

// ---------------------------------------------------------------------------
// Main hook
// ---------------------------------------------------------------------------

export function useInterviewVoice({ trackInterimState = true } = {}) {
  const [config, setConfig] = useState({
    stt_provider: 'browser',
    tts_provider: 'browser',
    voices: [],
    default_voice_code: 'US_F_ZIRA',
    uses_paid_apis: false,
    uses_server_stt: false,
    uses_server_tts: false,
  })
  const configRef = useRef(config)
  configRef.current = config
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [isListening, setIsListening] = useState(false)
  // True from the end of a server-STT turn until its transcript comes back: the mic is shut but
  // the answer is not yet known, so the hands-free loop must NOT open a second turn meanwhile.
  const [isTranscribing, setIsTranscribing] = useState(false)
  const [interimTranscriptState, setInterimTranscriptState] = useState('')
  // Interim captions live in an external store so leaf components can subscribe
  // without re-rendering the room per recognised word. React state is only kept
  // for consumers that still read `interimTranscript` (throttled, see below).
  const interimStore = useMemo(() => createInterimStore(), [])
  const interimThrottleRef = useRef({ timer: null, pending: '' })
  const trackInterimRef = useRef(trackInterimState)
  trackInterimRef.current = trackInterimState
  const setInterimTranscript = useCallback((text) => {
    const next = text || ''
    interimStore.set(next)
    if (!trackInterimRef.current) return
    const th = interimThrottleRef.current
    th.pending = next
    // Flush immediately when the caption appears or clears; otherwise at most ~4/s.
    if (!next || !th.timer) {
      if (th.timer) { clearTimeout(th.timer); th.timer = null }
      setInterimTranscriptState(next)
      if (next) {
        th.timer = setTimeout(() => {
          th.timer = null
          setInterimTranscriptState(th.pending)
        }, 250)
      }
    }
  }, [interimStore])
  const interimTranscript = interimTranscriptState
  // The live player for the interviewer's current reply (for cancel/resume).
  const playerRef = useRef(null)
  const speakSeqRef = useRef(0)
  // True only while sound is actually coming out of the speaker (not during the lead
  // pause, the TTS fetch, or the gaps between sentences). Barge-in uses it to learn
  // the echo level at the moment the echo exists.
  const audibleRef = useRef(false)
  // Live list of browser TTS voices for the in-room voice switcher.
  const [browserVoices, setBrowserVoices] = useState([])
  // User-selected voiceURI (persisted). '' = use the profile/admin default.
  const [selectedVoiceURI, setSelectedVoiceURI] = useState(loadPersistedVoiceURI)

  const audioRecorder = useRef(new AudioRecorder())
  // Active browser SpeechRecognition instance (so stopListening can finalize it).
  const recognizerRef = useRef(null)
  const paceTrackerRef = useRef(null)   // how this candidate pauses, learned over the whole interview
  // Monotonic token: bumped on every cancelSpeech() so an in-flight segmented
  // utterance queue knows to abort mid-paragraph (barge-in / next turn).
  const speakTokenRef = useRef(0)
  // Pending inter-sentence pause timer, so cancelSpeech can clear it instantly.
  const speakPauseTimerRef = useRef(null)
  // Keep the latest selection in a ref so speak() always reads the current
  // value without needing to be re-created (and without stale closures).
  const selectedVoiceRef = useRef(selectedVoiceURI)
  useEffect(() => { selectedVoiceRef.current = selectedVoiceURI }, [selectedVoiceURI])

  // What the engine can do changes when a voice pack finishes downloading.
  const refreshConfig = useCallback(() => (
    Promise.all([
      interviewsApi.getVoiceConfig().catch(() => ({})),
      authedFetch('/api/interviews/tts/config/').then(r => r.json()).catch(() => ({})),
      authedFetch('/api/interviews/stt/config/').then(r => r.json()).catch(() => ({})),
    ]).then(([voiceConfig, ttsConfig, sttConfig]) => {
      setConfig(prev => ({
        ...prev,
        ...voiceConfig,
        ...ttsConfig,
        ...sttConfig,
      }))
    })
  ), [])

  // Load voice + capability config from server
  useEffect(() => {
    refreshConfig()

    // SpeechSynthesis populates voices asynchronously; refresh on the event and
    // also poll once shortly after mount (some browsers never fire the event).
    if (window.speechSynthesis) {
      const refresh = () => {
        const v = window.speechSynthesis.getVoices() || []
        if (v.length) setBrowserVoices(v)
      }
      window.speechSynthesis.onvoiceschanged = refresh
      refresh()
      const timers = [400, 1200, 2800].map((ms) => setTimeout(refresh, ms))
      return () => {
        timers.forEach(clearTimeout)
        // onvoiceschanged is a single-slot global. Only null it if OUR handler
        // is still installed — if a second consumer mounted after us and
        // overwrote the slot, clearing it unconditionally would silently kill
        // their voice-list refresh (this hook already has two call sites:
        // InterviewRoom and AsyncVideoRoom).
        if (window.speechSynthesis?.onvoiceschanged === refresh) {
          window.speechSynthesis.onvoiceschanged = null
        }
      }
    }
  }, [refreshConfig])

  // Unmount teardown: the mic and TTS are global singletons, so leaving the
  // room without stopping them leaves the recognizer live and the interviewer
  // talking over the next page. InterviewRoom happens to call
  // cancelSpeech()/stopListening() in its own cleanup, but AsyncVideoRoom does
  // not — and a hook that owns global hardware should not depend on every
  // consumer remembering to. Owned here so both call sites are safe.
  //
  // Deliberately NOT stopListening(): that routes through _finishLive/onend,
  // which settles the turn as 'manual' and hands the caller an empty answer to
  // submit. Under React 18 StrictMode the dev double-mount would fire that on
  // every entry. Instead we detach the handlers FIRST (same order settle() uses
  // at :1134-1139) so no late onend/onresult can resolve anything, then abort()
  // — which discards results outright rather than finalizing them.
  useEffect(() => {
    const throttle = interimThrottleRef.current
    return () => {
      const r = recognizerRef.current
      if (r) {
        recognizerRef.current = null
        r.onresult = null
        r.onend = null
        r.onerror = null
        r.onspeechstart = null
        r._finishLive = null
        // abort() discards in-flight audio; stop() would try to finalize it.
        try { r.abort() } catch { try { r.stop() } catch { /* already dead */ } }
      }
      // Release a pending listen() promise so its await doesn't hang forever.
      if (audioRecorder.current?._resolve) {
        audioRecorder.current._resolve()
        audioRecorder.current._resolve = null
      }
      try { audioRecorder.current?.stop?.() } catch { /* not recording */ }

      // Drop the speech hold before stopping audio — stopAudio() refuses to
      // cancel the synth while a hold is active, which is correct during a
      // Join→startRound await but would leave the interviewer speaking here.
      releaseSpeechHold()
      stopAudio()
      if (speakPauseTimerRef.current) {
        clearTimeout(speakPauseTimerRef.current)
        speakPauseTimerRef.current = null
      }
      // Invalidate any in-flight segmented utterance queue.
      speakTokenRef.current += 1
      playerRef.current?.cancel()
      playerRef.current = null
      speakSeqRef.current += 1
      if (throttle.timer) { clearTimeout(throttle.timer); throttle.timer = null }
    }
  }, [])

  const selectVoice = useCallback((voiceURI) => {
    setSelectedVoiceURI(voiceURI || '')
    persistVoiceURI(voiceURI || '')
  }, [])

  const resolveVoiceProfile = useCallback((voiceCode) => {
    const cfg = configRef.current
    const code = voiceCode || cfg.default_voice_code
    return (
      cfg.voices?.find(v => v.code === code) ||
      cfg.voices?.[0] || {
        code: 'US_F_ZIRA',
        locale: 'en-US',
        browser_voice_hint: '',
        pitch: 1,
        rate: 0.95,
      }
    )
  }, [])

  // ------------------------------------------------------------------
  // speak() — server TTS with browser fallback, played as a chunk queue
  //
  // speechOverrides: { rate, pitch, pauseQuestionMs, pausePeriodMs,
  //   chunks: [{text, pauseBefore}] | string[]   backend sentence chunks (<=25 words)
  //   pauseMsBefore                              backend `pause_ms_before`
  //   allowWhileListening                        bypass the echo guard (never needed in the room) }
  //
  // Returns { spoken, status, interruptedIndex, remaining } where status is
  // 'completed' | 'cancelled' | 'mic_busy' | 'failed'. A cancelled utterance
  // reports where it was cut off so the room can resume sensibly after a
  // barge-in that turned out to be noise or an "mm-hm".
  // ------------------------------------------------------------------
  const speak = useCallback(async (text, voiceCode, speechOverrides = {}) => {
    const given = Array.isArray(speechOverrides.chunks)
      ? speechOverrides.chunks
        .map((c) => (typeof c === 'string' ? { text: c, pauseBefore: 0 } : { text: c?.text || '', pauseBefore: c?.pauseBefore || 0 }))
        .filter((c) => c.text.trim())
      : []
    const planChunks = given.length ? given : segmentForSpeech(text).map((t) => ({ text: t, pauseBefore: 0 }))
    if (!planChunks.length) return { spoken: false, status: 'failed', remaining: 0 }

    // A newer utterance supersedes the one in flight; only the newest owns the
    // isSpeaking flag (an older call's cleanup must not clear it).
    playerRef.current?.cancel()
    const mySeq = ++speakSeqRef.current
    setIsSpeaking(true)
    _speakInFlight = true
    let spoken = false
    let finalResult = { status: 'failed', interruptedIndex: -1 }
    let player = null

    try {
      // Soft unlock only — a silent priming utterance here races with the real
      // line and is a common cause of "Voice unavailable" after Join.
      unlockSpeech({ soft: true })
      resumeSpeechSynthesis()

      const profile = resolveVoiceProfile(voiceCode)
      // The desktop app's own voice: once it speaks a language, nothing else does, so the
      // interviewer never changes voice part way through.
      const neural = configRef.current.tts_provider === 'local_neural'
      const ownVoice = neural && (configRef.current.tts_languages || []).includes(speechOverrides.language || 'en')
      const useServer = neural ? ownVoice : !!configRef.current.uses_server_tts
      const hasBrowserTts = !!window.speechSynthesis
      if (!useServer && !hasBrowserTts) return { spoken: false, status: 'failed', remaining: 0 }

      // Hindi and Telugu lines need a voice of that language, whatever the persona's own locale says.
      const locale = { hi: 'hi-IN', te: 'te-IN' }[speechOverrides.language] || profile.locale
      const gender = genderOfCode(voiceCode || profile.code)

      const rate = Math.min(1.08, Math.max(0.88, speechOverrides.rate ?? profile.rate ?? 0.98))
      const pitch = Math.min(1.15, Math.max(0.88, speechOverrides.pitch ?? profile.pitch ?? 1))
      const pauseOverrides = { question: speechOverrides.pauseQuestionMs, period: speechOverrides.pausePeriodMs }
      let voiceLocked = null

      if (hasBrowserTts) {
        // Voices often load late (Chrome fires voiceschanged after first use).
        // Wait a little, then keep re-resolving per chunk until one is found so a
        // late-arriving natural voice is used rather than the robotic default.
        if (!window.speechSynthesis.getVoices().length) await waitForBrowserVoices(1200)
        if (mySeq !== speakSeqRef.current) return { spoken: false, status: 'cancelled', remaining: planChunks.length }

        // Chrome: cancel() after an await often kills the gesture unlock and the
        // next utterance never starts. Prefer waiting for hold primes to drain.
        const synth = window.speechSynthesis
        pauseSpeechHoldPrimes()
        if (synth.speaking || synth.pending) {
          await waitForSynthIdle(_speechHoldActive ? 1200 : 600)
          resumeSpeechSynthesis()
          ensureAudioGraph()
        }
        if (_speechHoldActive && (synth.speaking || synth.pending)) {
          try { synth.cancel() } catch { /* */ }
          await new Promise((r) => setTimeout(r, 60))
          resumeSpeechSynthesis()
          ensureAudioGraph()
        } else if (!_speechGestureUnlocked && (synth.speaking || synth.pending)) {
          try { synth.cancel() } catch { /* */ }
          await new Promise((r) => setTimeout(r, 35))
        }
        resumeSpeechSynthesis()
        _speechGestureUnlocked = true
      }

      const browserOpts = () => {
        if (!voiceLocked && hasBrowserTts) {
          voiceLocked = pickBrowserVoice(profile.browser_voice_hint, locale, selectedVoiceRef.current, gender)
        }
        return { voice: voiceLocked, locale, rate, pitch }
      }

      const speakChunk = async (chunkText, { prepared }) => {
        try {
          if (useServer) {
            // Server (Piper) audio when configured; any failure drops to the browser
            // voice for just this chunk so the interviewer never goes silent.
            // The persona's own code carries the voice's gender, even when it is not in the voice list.
            const request = () => serverSpeak(chunkText, voiceCode || profile.code, speechOverrides.language).catch(() => null)
            let result = prepared || await request()
            for (let again = 0; ownVoice && !result?.audio_b64 && again < 2; again += 1) {
              await new Promise((r) => setTimeout(r, 400))
              result = await request()
            }
            if (result?.audio_b64) {
              audibleRef.current = true
              await playBase64Audio(result.audio_b64, result.mime || 'audio/wav')
              return true
            }
          }
          if (!hasBrowserTts || ownVoice) return false
          return await speakBrowserUtterance(chunkText, { ...browserOpts(), onStart: () => { audibleRef.current = true } })
        } finally {
          audibleRef.current = false
        }
      }

      player = createChunkPlayer({
        speakChunk,
        stopOnFailure: true,
        isMicBusy: () => !speechOverrides.allowWhileListening && !!recognizerRef.current,
        prepare: useServer ? (t) => serverSpeak(t, voiceCode || profile.code, speechOverrides.language) : null,
        gapAfter: (chunk, i) => {
          const last = chunk.trim().slice(-1)
          let gap = pauseAfter(chunk)
          if (last === '?' && pauseOverrides.question) gap = pauseOverrides.question
          else if (last === '.' && pauseOverrides.period) gap = pauseOverrides.period
          // Server audio is already phrased per sentence: keep only a short beat.
          if (useServer) gap = Math.round(gap * 0.5)
          return gap + (((i * 37) % 61) - 30)
        },
      })
      playerRef.current = player
      // Chrome silences speech after ~15s and sometimes pauses the queue between
      // utterances; a low-frequency resume() keeps every chunk audible.
      const keepAlive = setInterval(() => {
        try { if (window.speechSynthesis?.paused) window.speechSynthesis.resume() } catch { /* non-fatal */ }
      }, 2500)
      try {
        finalResult = await player.play({ chunks: planChunks, leadMs: speechOverrides.pauseMsBefore || 0 })
        // A sentence that produced no sound stops the line there: report it, so the room offers
        // to carry on from that sentence instead of going on without it.
        spoken = finalResult.status === 'completed' && finalResult.spokenCount === planChunks.length

        // Chrome sometimes resolves utterances instantly without onstart: retry
        // once as a single block so the candidate still hears the interviewer.
        if (finalResult.status === 'failed' && hasBrowserTts && !ownVoice && mySeq === speakSeqRef.current) {
          const clean = planChunks.map((c) => c.text).join(' ').replace(/\s+/g, ' ').trim()
          if (clean) {
            unlockSpeech({ soft: true })
            resumeSpeechSynthesis()
            spoken = await speakBrowserUtterance(clean, browserOpts())
            if (spoken) finalResult = { ...finalResult, status: 'completed' }
          }
        }
      } finally {
        clearInterval(keepAlive)
      }
      return {
        spoken,
        status: finalResult.status,
        interruptedIndex: finalResult.interruptedIndex,
        remaining: player.remainingCount(),
      }
    } finally {
      if (mySeq === speakSeqRef.current) {
        _speakInFlight = false
        setIsSpeaking(false)
      }
    }
  }, [resolveVoiceProfile])

  const cancelSpeech = useCallback(() => {
    // Invalidate any in-flight queue so it stops between sentences.
    speakTokenRef.current += 1
    playerRef.current?.cancel()
    if (speakPauseTimerRef.current) {
      clearTimeout(speakPauseTimerRef.current)
      speakPauseTimerRef.current = null
    }
    stopAudio()
    audibleRef.current = false
    setIsSpeaking(false)
  }, [])

  // Continue the interviewer's last reply from the sentence that was cut off.
  const resumeSpeech = useCallback(async () => {
    const player = playerRef.current
    if (!player || player.remainingCount() === 0) return { spoken: false, status: 'completed', remaining: 0 }
    const mySeq = ++speakSeqRef.current
    setIsSpeaking(true)
    _speakInFlight = true
    try {
      unlockSpeech({ soft: true })
      resumeSpeechSynthesis()
      const r = await player.resume()
      return { spoken: r.status === 'completed', status: r.status, interruptedIndex: r.interruptedIndex, remaining: player.remainingCount() }
    } finally {
      if (mySeq === speakSeqRef.current) {
        _speakInFlight = false
        setIsSpeaking(false)
      }
    }
  }, [])

  // Sentences of the current/last reply not yet fully spoken (0 when finished).
  const remainingSpeech = useCallback(() => playerRef.current?.remainingCount() || 0, [])

  const isTtsAudible = useCallback(() => audibleRef.current, [])

  // True while the microphone is open for the candidate's turn.
  const isMicCapturing = useCallback(() => !!recognizerRef.current, [])

  // ------------------------------------------------------------------
  // listen() — Vosk (server, when enabled) with browser SpeechRecognition fallback
  // Returns { transcript, filteredText, confidence, provider }
  // ------------------------------------------------------------------
  const listen = useCallback(async (mediaStream, options = {}) => {
    const {
      locale = 'en-US',
      maxDuration = 60000,       // ms — max recording time
      onInterim = null,          // callback(text) for live transcript display
      techPrompt = '',           // vocabulary hint forwarded to the server STT
    } = options

    setIsListening(true)
    setInterimTranscript('')

    try {
      // --- Server-side STT path (Vosk) ---
      if (configRef.current.uses_server_stt && mediaStream) {
        await audioRecorder.current.start(mediaStream)

        // Show browser interim results while recording (best effort)
        let browserRecognizer = null
        const SR = getSpeechRecognition()
        if (SR && onInterim) {
          browserRecognizer = new SR()
          browserRecognizer.lang = locale
          browserRecognizer.continuous = true
          browserRecognizer.interimResults = true
          browserRecognizer.onresult = (e) => {
            const interim = Array.from(e.results)
              .map(r => r[0].transcript)
              .join(' ')
            setInterimTranscript(interim)
            onInterim(interim)
          }
          try { browserRecognizer.start() } catch { /* */ }
        }

        // Wait for stop signal (caller calls stopListening or timeout)
        await new Promise(r => {
          audioRecorder.current._resolve = r
          setTimeout(r, maxDuration)
        })

        if (browserRecognizer) {
          try { browserRecognizer.stop() } catch { /* */ }
        }

        const recording = await audioRecorder.current.stop()
        setInterimTranscript('')

        if (recording?.blob?.size > 500) {
          const result = await serverTranscribe(
            recording.blob,
            recording.mimeType,
            techPrompt,
            (locale || 'en').split('-')[0],
            configRef.current.stt_audio_format,
          )
          return result
        }
      }

      // --- Browser SpeechRecognition fallback ---
      const SR = getSpeechRecognition()
      if (!SR) return { transcript: '', filtered_text: '', confidence: 0, provider: 'none' }

      return new Promise((resolve) => {
        const r = new SR()
        r.lang = locale
        // Continuous so a multi-sentence answer (with natural pauses) is captured
        // as one turn. The room decides when to finalize — on the explicit Stop
        // button, on skip-on-silence, or on the maxDuration safety timeout.
        r.continuous = true
        r.interimResults = true

        let finalText = ''           // accumulated finalized speech
        // Chrome often reports confidence: 0 on interim/final; do NOT seed a fake
        // 0.8 — that made clarity recovery (threshold ~0.42) unreachable (§Y1g).
        let lastConfidence = 0
        let settled = false
        recognizerRef.current = r

        const finish = () => {
          if (settled) return
          settled = true
          recognizerRef.current = null
          clearTimeout(timer)
          setInterimTranscript('')
          const text = finalText.trim()
          resolve({
            transcript: text,
            filtered_text: text,
            confidence: lastConfidence,
            provider: 'browser',
            is_final: true,
            word_count: text ? text.split(/\s+/).length : 0,
          })
        }

        r.onresult = (e) => {
          let interim = ''
          for (let i = e.resultIndex; i < e.results.length; i++) {
            const res = e.results[i]
            const chunk = res[0].transcript
            if (res.isFinal) {
              finalText += (finalText ? ' ' : '') + chunk.trim()
              {
                const c = res[0].confidence
                if (typeof c === 'number' && Number.isFinite(c) && c > 0) {
                  lastConfidence = c
                }
              }
            } else {
              interim += chunk
            }
          }
          const display = (finalText + ' ' + interim).trim()
          setInterimTranscript(display)
          if (onInterim) onInterim(display)
        }

        // A transient no-speech / aborted error shouldn't throw away what we
        // already captured — just finalize with whatever we have.
        r.onerror = finish
        r.onend = finish

        try { r.start() } catch { finish() }
        // Safety cap so a stuck recognizer can never listen forever.
        const timer = setTimeout(() => { try { r.stop() } catch { finish() } }, maxDuration)
      })
    } finally {
      setIsListening(false)
      setInterimTranscript('')
    }
  }, [setInterimTranscript])

  // ------------------------------------------------------------------
  // listenLive() — TRUE hands-free turn (FIX 1 / WS1)
  //
  // Browser path: continuous SpeechRecognition + interim results + a DYNAMIC
  // trailing-SILENCE timer that AUTO-FINALIZES the turn after the candidate
  // stops talking. This is what removes the send button: the candidate just
  // speaks, stops, and their answer submits itself — but only once we're
  // confident they're actually done, not mid-thought.
  //
  // Server path (when uses_server_stt && mediaStream): MediaRecorder capture +
  // /stt/transcribe/, with a simple mic-energy trailing-silence detector (and
  // optional browser interim captions if SpeechRecognition is available).
  // Settles on silence / stopListening (manual) / maxDuration, then transcribes.
  //
  // WS1 — don't cut people off (browser path; server approximates via energy):
  //   * The silence timer is NOT armed until we've both landed at least one
  //     FINAL result AND heard >~1.2s of real speech. A short "uh, well…" or a
  //     single early interim never self-submits.
  //   * The window GROWS with the answer: base + ~400ms per sentence boundary,
  //     capped at ~4500ms, so a long multi-sentence reply gets more breathing
  //     room than a one-liner.
  //   * If the captured utterance currently ENDS on a connector/filler word
  //     ('and', 'so', 'um', 'because', 'which means', 'then', 'like', …) the
  //     speaker is still mid-thought, so we EXTEND the window instead of
  //     settling.
  //   * onSilenceCountdown(remainingMs, totalMs) fires while the window runs so
  //     the room can show a "still listening — take your time" affordance with a
  //     small countdown; it's cancelled (remainingMs=null) on any new speech.
  //
  // Other robustness rules (unchanged):
  //   * The timer is RESET on every new token, so a natural mid-sentence pause
  //     never auto-submits — only a real trailing window of quiet after speech.
  //   * We only auto-finalize-by-silence once REAL speech has been heard AND we
  //     have a non-empty transcript. An empty/no-speech turn never resolves via
  //     the silence path (it waits for the caller's stop or the safety cap).
  //   * Chrome ends continuous recognition itself after a pause; we transparently
  //     restart it until the caller stops or silence fires, so one long answer
  //     with pauses is captured as a single turn.
  //
  // Resolves with { transcript, filtered_text, confidence, provider, reason,
  // had_speech }. ``reason`` is 'silence' | 'manual' | 'timeout' | 'error' |
  // 'unsupported' so the room can decide whether to submit.
  //
  // Browser-native by default; when the backend reports uses_server_stt the
  // live turn records audio and POSTs to /stt/transcribe/ (no paid STT).
  // ------------------------------------------------------------------
  const listenLive = useCallback((mediaStream, options = {}) => {
    const {
      locale = 'en-US',
      maxDuration = 90000,        // hard safety cap
      silenceMs = null,           // legacy: overrides the 'complete sentence' window
      minSpeechMs = 400,          // require this much speech before we arm silence
      maxSilenceMs = null,        // legacy: upper bound on the window
      getMode = null,             // () => 'quick'|'normal'|'relaxed' (read each time, may change mid-turn)
      autoSubmit = true,          // false = push-to-talk: only stopListening()/timeout ends the turn
      isHeld = null,              // () => bool: candidate pressed "I'm still thinking"; never auto-submit
      onInterim = null,
      onSilenceCountdown = null,  // (remainingMs|null, totalMs) for the affordance
      onSpeechActivity = null,    // () => void on every recognised/heard speech burst
      techPrompt = '',            // vocabulary hint for server STT
      onNoSignal = null,          // () => the microphone delivers pure digital silence
      onFaint = null,             // () => the voice stood barely above the room noise
    } = options
    // Adaptive end-of-speech policy: window depends on whether the utterance
    // sounds finished (see hooks/interview/silencePolicy.js), not on punctuation
    // counts that Chrome's recognizer rarely produces.
    const policyCfg = {
      ...(silenceMs != null ? { completeMs: silenceMs } : {}),
      ...(maxSilenceMs != null ? { maxMs: maxSilenceMs } : {}),
    }
    paceTrackerRef.current ||= createPauseTracker()
    const paceTracker = paceTrackerRef.current
    const windowFor = (text) => computeSilenceWindow({
      text, mode: (getMode && getMode()) || 'normal', paceFactor: paceTracker.factor(), cfg: policyCfg,
    })

    const SR = getSpeechRecognition()
    const useServer = !!(configRef.current.uses_server_stt && mediaStream)

    // Server STT does not need SpeechRecognition. Only unsupported when neither
    // path is available.
    if (!useServer && !SR) {
      return Promise.resolve({
        transcript: '', filtered_text: '', confidence: 0,
        provider: 'none', reason: 'unsupported', had_speech: false,
      })
    }

    setIsListening(true)
    setInterimTranscript('')

    // ---- Server STT live turn (record → energy silence / manual / timeout → transcribe) ----
    if (useServer) {
      return new Promise((resolveTurn) => {
        const resolve = (v) => { setIsTranscribing(false); resolveTurn(v) }
        let settled = false
        let hadSpeech = false
        let vadTimer = 0
        let energyCtx = null
        let captionRecognizer = null
        let interimText = ''
        let capTimer = null

        // Each pause-delimited piece is recognised while the candidate is still talking: the
        // words decide how long to keep waiting, and at the end nothing is left to decode.
        const segmented = options.segmentedStt ?? (configRef.current.segmented_stt !== false)
        const lang2 = (locale || 'en').split('-')[0]
        const segQueue = createSegmentQueue({
          transcribe: (blob, mime, ctx) => serverTranscribe(
            blob, mime, `${(techPrompt || '').slice(0, 300)} ${ctx}`.trim(), lang2,
            configRef.current.stt_audio_format, options.roundId,
          ),
        })
        let cutPromise = Promise.resolve()
        const windows = {
          ...(silenceMs != null ? { completeMs: silenceMs } : {}),
          ...(maxSilenceMs != null ? { maxMs: maxSilenceMs } : {}),
        }
        const startedAt = Date.now()
        const detector = createTurnDetector({ now: startedAt, mode: getMode, paceTracker, windows })
        // The pieces drive the waiting and the live captions. Where they may have split or
        // clipped words, the finished answer is recognised once more from a whole recording.
        const whole = new AudioRecorder()
        const wholeStarted = segmented ? whole.start(mediaStream).catch(() => {}) : null

        const stopEnergy = () => {
          if (vadTimer) { clearInterval(vadTimer); vadTimer = 0 }
          try { energyCtx?.close?.() } catch { /* */ }
          energyCtx = null
        }

        const stopCaptions = () => {
          if (!captionRecognizer) return
          const cr = captionRecognizer
          captionRecognizer = null
          cr.onresult = null
          cr.onend = null
          cr.onerror = null
          try { cr.stop() } catch { /* */ }
          try { cr.abort?.() } catch { /* */ }
        }

        const discard = () => {
          // Unmount / abort: release hardware without resolving (StrictMode-safe).
          if (settled) return
          settled = true
          if (capTimer) clearTimeout(capTimer)
          stopEnergy()
          stopCaptions()
          if (recognizerRef.current?._finishLive) recognizerRef.current = null
          try { audioRecorder.current?.stop?.() } catch { /* */ }
          whole.stop()
          setInterimTranscript('')
          setIsListening(false)
          if (onSilenceCountdown) onSilenceCountdown(null, 0)
        }

        const settle = async (reason) => {
          if (settled) return
          settled = true
          if (capTimer) clearTimeout(capTimer)
          stopEnergy()
          stopCaptions()
          recognizerRef.current = null
          setInterimTranscript('')
          if (onSilenceCountdown) onSilenceCountdown(null, 0)

          let recording = null
          try {
            await cutPromise
            recording = await audioRecorder.current.stop()
          } catch { /* not recording */ }

          await wholeStarted
          const full = await whole.stop().catch(() => null)
          if (detector.hadSpeech() && detector.faint()) onFaint?.()
          setIsListening(false)
          setIsTranscribing(true)

          // Pieces were already sent at pauses: add the unsent tail (only if it holds speech),
          // wait for the ordered queue, and merge. A queue with no pieces falls through to the
          // single upload below.
          if (segmented && segQueue.count() > 0) {
            const length = Date.now() - startedAt
            const fromWhole = async () => {
              if (!(full?.blob?.size > 500) || length > (detector.faint() ? 90000 : 45000)) return false
              try {
                const again = await serverTranscribe(
                  full.blob, full.mimeType, techPrompt, lang2, configRef.current.stt_audio_format, options.roundId,
                )
                const said = (again?.transcript || again?.filtered_text || '').trim()
                if (!said) return false
                resolve({
                  ...again, transcript: said, filtered_text: said, reason, had_speech: true,
                  is_final: true, word_count: said.split(/\s+/).length,
                })
                return true
              } catch { return false /* the pieces still hold the answer */ }
            }
            // Pieces cut at pauses are good as they are. The whole answer is recognised again only
            // when a word may have been split, or the pieces failed: it doubles the wait otherwise.
            const doubtful = reason !== 'silence' || detector.forcedCut() || detector.hasUnsentSpeech() || detector.faint()
            if (doubtful && await fromWhole()) return
            // The tail after a detected end is silence; after "Done" or the time cap it may not be.
            if (recording?.blob?.size > 500 && (reason !== 'silence' || detector.hasUnsentSpeech())) {
              segQueue.push(recording.blob, recording.mimeType)
            }
            const merged = mergeSegments(await segQueue.finish())
            const poor = merged.failedCount > 0 || !merged.text || (merged.confidence > 0 && merged.confidence < 0.45)
            if (!doubtful && poor && await fromWhole()) return
            const captioned = (interimText || '').trim()
            if (merged.okCount > 0 && merged.failedCount === 0) {
              resolve({
                ...(merged.first || {}),
                transcript: merged.text, filtered_text: merged.text,
                confidence: merged.confidence, reason, had_speech: hadSpeech || !!merged.text,
                is_final: true, word_count: merged.text ? merged.text.split(/\s+/).length : 0,
                low_confidence: merged.confidence < 0.45 && !!merged.text,
                segments: merged.okCount,
              })
              return
            }
            // A piece failed: the browser captions (if running) hold the whole answer.
            if (captioned) {
              resolve({
                transcript: captioned, filtered_text: captioned, confidence: 0.5,
                provider: 'browser_fallback', reason, had_speech: true, is_final: true,
                word_count: captioned.split(/\s+/).length, stt_fallback: true,
                error_code: merged.firstError?.code || 'stt_unavailable',
              })
              return
            }
            if (merged.okCount > 0) {
              resolve({
                ...(merged.first || {}),
                transcript: merged.text, filtered_text: merged.text,
                confidence: Math.min(merged.confidence, 0.4), reason, had_speech: true, is_final: true,
                word_count: merged.text.split(/\s+/).length, low_confidence: true, stt_partial: true,
                error_code: merged.firstError?.code || 'stt_unavailable',
              })
              return
            }
            resolve({
              transcript: '', filtered_text: '', confidence: 0, provider: 'none', reason: 'error',
              had_speech: hadSpeech, is_final: true, word_count: 0,
              error_code: merged.firstError?.code || 'stt_unavailable',
              message: merged.firstError?.message || 'Speech recognition unavailable',
            })
            return
          }

          if (recording?.blob?.size > 500) {
            try {
              const result = await serverTranscribe(
                recording.blob,
                recording.mimeType,
                techPrompt,
                (locale || 'en').split('-')[0],
                configRef.current.stt_audio_format,
                options.roundId,
              )
              const text = (result?.transcript || result?.filtered_text || '').trim()
              resolve({
                ...result,
                transcript: text || result?.transcript || '',
                filtered_text: text || result?.filtered_text || '',
                reason,
                had_speech: hadSpeech || !!text,
                is_final: true,
                word_count: text ? text.split(/\s+/).length : (result?.word_count || 0),
              })
              return
            } catch (err) {
              // Server STT is down: the browser recogniser was captioning the same turn, so
              // keep the candidate's answer instead of dropping it (low confidence flagged).
              const captioned = (interimText || '').trim()
              if (captioned) {
                resolve({
                  transcript: captioned, filtered_text: captioned, confidence: 0.5,
                  provider: 'browser_fallback', reason, had_speech: true,
                  is_final: true, word_count: captioned.split(/\s+/).length,
                  stt_fallback: true, error_code: err?.code || 'stt_unavailable',
                })
                return
              }
              resolve({
                transcript: '', filtered_text: '', confidence: 0,
                provider: 'none', reason: 'error', had_speech: hadSpeech,
                is_final: true, word_count: 0,
                error_code: err?.code || 'stt_unavailable',
                message: err?.message || 'Speech recognition unavailable',
              })
              return
            }
          }

          resolve({
            transcript: '', filtered_text: '', confidence: 0,
            provider: configRef.current.stt_provider || 'server',
            reason,
            had_speech: hadSpeech,
            is_final: true,
            word_count: 0,
          })
        }

        // Session controller so stopListening() / unmount teardown share the
        // same finish/abort hooks as the browser recognizer path.
        const session = {
          onresult: null,
          onend: null,
          onerror: null,
          onspeechstart: null,
          _finishLive: () => { settle('manual') },
          abort: discard,
          stop: () => { settle('manual') },
        }
        recognizerRef.current = session

        // Optional browser interim captions while we record for server STT.
        if (SR && onInterim) {
          try {
            captionRecognizer = new SR()
            captionRecognizer.lang = locale
            captionRecognizer.continuous = true
            captionRecognizer.interimResults = true
            captionRecognizer.onresult = (e) => {
              const interim = Array.from(e.results)
                .map(r => r[0].transcript)
                .join(' ')
              interimText = interim.trim()
              setInterimTranscript(interimText)
              onInterim(interimText)
              if (interimText) {
                if (onSpeechActivity) onSpeechActivity()
                hadSpeech = true
              }
            }
            captionRecognizer.onerror = () => { /* captions are best-effort */ }
            captionRecognizer.onend = () => {
              // Keep captions alive until settle/discard stops them.
              if (settled || !captionRecognizer) return
              try { captionRecognizer.start() } catch { /* */ }
            }
            captionRecognizer.start()
          } catch {
            captionRecognizer = null
          }
        }

        let committed = ''
        const preview = createPartialPreview({
          transcribe: (blob, mime) => serverTranscribe(
            blob, mime, (techPrompt || '').slice(0, 300), lang2, configRef.current.stt_audio_format, options.roundId,
          ),
          show: (words) => {
            if (!settled) setInterimTranscript(`${committed} ${words}…`.trim())
          },
        })

        const sendPiece = () => {
          preview.discard()
          const started = pieceStartedAt
          pieceStartedAt = Date.now()
          const length = pieceStartedAt - started
          cutPromise = cutPromise.then(() => audioRecorder.current.cut()).then((piece) => {
            if (!(piece?.blob?.size > 500)) { detector.addText('', 0); return }
            segQueue.push(piece.blob, piece.mimeType, (words) => {
              const all = detector.addText(words, length)
              if (settled || !words) return
              committed = all
              hadSpeech = true
              if (onSpeechActivity) onSpeechActivity()
              setInterimTranscript(all)
              if (onInterim) onInterim(all)
            })
          }).catch(() => { detector.addText('', 0) })
        }
        let pieceStartedAt = Date.now()

        // Level detector on the raw samples, with hum and hiss filtered out of the measurement.
        // A timer rather than animation frames: frames stop when the window is covered.
        try {
          const Ctx = window.AudioContext || window.webkitAudioContext
          if (Ctx) {
            energyCtx = new Ctx()
            energyCtx.resume?.()?.catch?.(() => {})
            let node = energyCtx.createMediaStreamSource(mediaStream)
            const gate = configRef.current.speech_gate ? createServerSpeechGate(energyCtx, node) : null
            if (energyCtx.createBiquadFilter) {
              for (const [type, hz] of [['highpass', 150], ['lowpass', 3800]]) {
                const filter = energyCtx.createBiquadFilter()
                filter.type = type
                filter.frequency.value = hz
                node.connect(filter)
                node = filter
              }
            }
            const analyser = energyCtx.createAnalyser()
            analyser.fftSize = 2048
            node.connect(analyser)
            const data = new Float32Array(analyser.fftSize)
            let zeroSince = Date.now()
            let showing = false
            vadTimer = setInterval(() => {
              if (settled) return
              analyser.getFloatTimeDomainData(data)
              const now = Date.now()
              const db = levelDb(data)
              // A working microphone is never exactly silent: zeros mean the system is
              // withholding the sound (a stale permission) or the device is muted.
              if (db !== -Infinity) zeroSince = now
              else if (onNoSignal && now - zeroSince > 5000 && !detector.hadSpeech()) { zeroSince = Infinity; onNoSignal() }
              gate?.tick(now)
              const step = detector.observe(now, db, {
                canEnd: autoSubmit && !(isHeld && isHeld()), speech: gate ? gate.state(now) : null,
              })
              if (step.speaking) {
                hadSpeech = true
                if (onSpeechActivity) onSpeechActivity()
              }
              if (step.cut && segmented) sendPiece()
              else if (segmented && !captionRecognizer && options.partialStt !== false) {
                preview.tick({
                  now, pieceStartedAt, speaking: step.speaking, queueIdle: segQueue.idle(),
                  peek: () => audioRecorder.current?.peek?.(),
                })
              }
              if (onSilenceCountdown) {
                const show = step.remaining != null && !step.end
                if (show) onSilenceCountdown(step.remaining, step.total)
                else if (showing) onSilenceCountdown(null, 0)
                showing = show
              }
              if (step.end) settle('silence')
            }, FRAME_MS)
          }
        } catch { /* level detector unavailable — manual / timeout only */ }

        audioRecorder.current.start(mediaStream).then(() => {
          if (settled) {
            try { audioRecorder.current.stop() } catch { /* */ }
          }
        }).catch(() => {
          settle('error')
        })

        capTimer = setTimeout(() => { settle('timeout') }, maxDuration)
      })
    }

    // ---- Browser SpeechRecognition live turn ----
    return new Promise((resolve) => {
      const r = new SR()
      r.lang = locale
      r.continuous = true
      r.interimResults = true

      let finalText = ''
      let lastInterim = ''           // most recent interim — Chrome can be slow
                                     // to promote it to final on a pause.
      // Chrome often reports confidence: 0 on interim/final; do NOT seed a fake
      // 0.8 — that made clarity recovery (threshold ~0.42) unreachable (§Y1g).
      let lastConfidence = 0
      let hadSpeech = false
      let speechStartedAt = 0        // first real speech (ms) — gates min duration
      let settled = false
      let stopRequested = false      // caller asked us to finalize now (manual)
      let silenceTimer = null
      let countdownInterval = null
      let restartGuard = false
      let lastTokenAt = 0
      recognizerRef.current = r

      const clearSilence = () => {
        if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null }
        if (countdownInterval) { clearInterval(countdownInterval); countdownInterval = null }
      }

      // Best transcript we currently hold: finalized speech, plus any trailing
      // interim that Chrome hasn't promoted yet (so a short answer ending on a
      // pause isn't lost just because the engine was slow to finalize).
      const bestText = () => (finalText + ' ' + (lastInterim || '')).trim()

      // Compute the dynamic trailing-silence window for the answer captured so
      // far. Longer / multi-sentence answers earn a wider window; an utterance
      // that trails off on a connector earns the widest (they're still thinking).
      const settle = (reason, errorCode) => {
        if (settled) return
        settled = true
        clearSilence()
        clearTimeout(capTimer)
        recognizerRef.current = null
        // Detach handlers so a late onend/onresult can't fire after we resolve.
        r.onresult = null
        r.onend = null
        r.onerror = null
        r.onspeechstart = null
        try { r.stop() } catch { /* already stopping */ }
        try { r.abort?.() } catch { /* */ }
        setInterimTranscript('')
        setIsListening(false)
        if (onSilenceCountdown) onSilenceCountdown(null, 0)
        const text = bestText()
        resolve({
          transcript: text,
          filtered_text: text,
          confidence: lastConfidence,
          provider: 'browser',
          reason,
          had_speech: hadSpeech,
          is_final: true,
          word_count: text ? text.split(/\s+/).length : 0,
          ...(errorCode ? { error_code: errorCode } : {}),
        })
      }

      // Arm the trailing-silence auto-submit. Only meaningful once we've heard
      // real speech and captured some text (interim counts: Chrome can be slow
      // to promote it to final, and waiting for that added its own endpointing
      // delay on top of ours). The window is chosen by silencePolicy from what
      // the utterance sounds like, so a short pause after a complete sentence
      // submits quickly and a pause after "and..." / "um" waits for the rest.
      const armSilence = () => {
        clearSilence()
        if (!autoSubmit || !hadSpeech || !bestText()) return
        if (isHeld && isHeld()) { silenceTimer = setTimeout(armSilence, 300); return }
        // A one-word answer ("yes") arrives as a single result, so the speech-length
        // gate must delay the end of turn rather than skip arming it (it used to hang
        // until the 90 s cap whenever the first result landed inside minSpeechMs).
        const total = Math.max(windowFor(bestText()), minSpeechMs - (speechStartedAt ? Date.now() - speechStartedAt : 0))
        const startedAt = Date.now()
        silenceTimer = setTimeout(() => settle('silence'), total)
        if (onSilenceCountdown) {
          onSilenceCountdown(total, total)
          // Tick the visible countdown so the affordance counts down smoothly.
          countdownInterval = setInterval(() => {
            const remaining = Math.max(0, total - (Date.now() - startedAt))
            onSilenceCountdown(remaining, total)
            if (remaining <= 0 && countdownInterval) {
              clearInterval(countdownInterval); countdownInterval = null
            }
          }, 150)
        }
      }

      r.onspeechstart = () => {
        hadSpeech = true
        if (onSpeechActivity) onSpeechActivity()
        if (!speechStartedAt) speechStartedAt = Date.now()
      }

      r.onresult = (e) => {
        hadSpeech = true
        if (onSpeechActivity) onSpeechActivity()
        // Speech resumed after a pause: that pause was NOT an end of turn. Learn it.
        if (lastTokenAt) paceTracker.observeResumedGap(Date.now() - lastTokenAt)
        lastTokenAt = Date.now()
        if (!speechStartedAt) speechStartedAt = Date.now()
        let interim = ''
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const res = e.results[i]
          const chunk = res[0].transcript
          if (res.isFinal) {
            finalText += (finalText ? ' ' : '') + chunk.trim()
            {
                const c = res[0].confidence
                if (typeof c === 'number' && Number.isFinite(c) && c > 0) {
                  lastConfidence = c
                }
              }
          } else {
            interim += chunk
          }
        }
        lastInterim = interim.trim()
        const display = bestText()
        setInterimTranscript(display)
        if (onInterim) onInterim(display)
        // New tokens → cancel any visible countdown and reset the trailing-silence
        // window. A pause only counts once tokens STOP arriving for the full
        // (dynamic) window.
        if (onSilenceCountdown) onSilenceCountdown(null, 0)
        armSilence()
      }

      r.onerror = (ev) => {
        // 'no-speech' / 'aborted' are transient — don't trash a captured answer.
        if (ev?.error === 'no-speech' || ev?.error === 'aborted') {
          // Let onend handle the restart/settle decision.
          return
        }
        settle('error', ev?.error || 'error')
      }

      // Chrome fires onend whenever it pauses recognition (after silence) or on
      // stop(). If the caller hasn't asked to stop and we're under the cap,
      // transparently restart so a long, pause-laden answer is one turn. If the
      // caller stopped (manual/barge-in), finalize.
      r.onend = () => {
        if (settled) return
        if (stopRequested) { settle('manual'); return }
        // If silence already captured a real answer, the timer will settle; if
        // not, keep listening by restarting (guard against tight restart loops).
        if (!restartGuard) {
          restartGuard = true
          setTimeout(() => { restartGuard = false }, 250)
          try { r.start(); return } catch { /* fall through to settle */ }
        }
        // Couldn't restart — finalize with whatever we have (silence if we have
        // speech+text, else manual so the caller treats it as "nothing said").
        settle(hadSpeech && bestText() ? 'silence' : 'manual')
      }

      // Expose a finalize hook for stopListening()/barge-in to end this turn.
      r._finishLive = () => { stopRequested = true; try { r.stop() } catch { settle('manual') } }

      try { r.start() } catch { settle('error') }
      const capTimer = setTimeout(() => settle('timeout'), maxDuration)
    })
  }, [setInterimTranscript])

  // Stop the active capture and finalize it. Works for the live hands-free turn
  // (listenLive), the server-STT path (resolves the recorder), and the
  // explicit browser path (stops the recognizer so its onend resolves with the
  // accumulated transcript). Called by the Stop button, skip-on-silence, and
  // barge-in handling.
  const stopListening = useCallback(() => {
    if (audioRecorder.current._resolve) {
      audioRecorder.current._resolve()
      audioRecorder.current._resolve = null
    }
    if (recognizerRef.current) {
      // listenLive instances carry a finalize hook so we end the turn cleanly
      // and report it as a manual stop (vs an auto silence-submit).
      if (recognizerRef.current._finishLive) {
        recognizerRef.current._finishLive()
      } else {
        try { recognizerRef.current.stop() } catch { /* already stopped */ }
      }
    }
  }, [])

  // Ranked browser voices (most natural first) for the in-room/preflight picker.
  // Falls back to the raw list if ranking yields nothing.
  const naturalVoices = useCallback((locale = 'en-US') => {
    return rankVoicesByNaturalness(interviewerVoices(browserVoices, locale), locale)
  }, [browserVoices])

  return {
    config,
    isSpeaking,
    isListening,
    isTranscribing,
    interimTranscript,
    speak,
    unlockSpeech,
    holdSpeechUnlock,
    pauseSpeechHoldPrimes,
    releaseSpeechHold,
    reassertSpeechUnlockAfterAwait,
    resumeSpeechSynthesis,
    cancelSpeech,
    resumeSpeech,
    remainingSpeech,
    isTtsAudible,
    isMicCapturing,
    interimStore,
    listen,
    listenLive,
    stopListening,
    resolveVoiceProfile,
    // In-room voice switching (P2.1)
    browserVoices,
    naturalVoices,
    selectedVoiceURI,
    selectVoice,
    refreshConfig,
  }
}
