import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { interviewsApi } from '../../api/interviews'
import { adminApi } from '../../api/admin'
import {
  useInterviewVoice,
  unlockSpeech,
  holdSpeechUnlock,
  pauseSpeechHoldPrimes,
  releaseSpeechHold,
  reassertSpeechUnlockAfterAwait,
  resumeSpeechSynthesis,
  detectSpeechCapabilities,
} from '../../hooks/useInterviewVoice'
import {
  getMediaErrorMessage,
  isMediaDevicesSupported,
  isPermissionDeniedError,
  requestUserMedia,
  stopMediaStream,
  streamHasLiveTrack,
} from '../../utils/mediaDevices'
import { pickBackchannel } from '../../utils/interviewBackchannel'
import InterviewVideoPreview from '../../components/interviews/InterviewVideoPreview'
import InterviewerTile from '../../components/interviews/room/InterviewerTile'
import TurnStatus from '../../components/interviews/room/TurnStatus'
import HeardPanel from '../../components/interviews/room/HeardPanel'
import VoiceProblemBanner from '../../components/interviews/room/VoiceProblemBanner'
import RoomSettingsPanel from '../../components/interviews/room/RoomSettingsPanel'
import MicLevelMeter from '../../components/interviews/room/MicLevelMeter'
import MicTest from '../../components/interviews/room/MicTest'
import { IS_DESKTOP } from '../../desktop/env'
import { CandidateCaption, InterimLine } from '../../components/interviews/room/LiveCaptions'
import { createStore } from '../../hooks/interview/interimStore'
import { createBargeInDetector, decideAfterBargeIn } from '../../hooks/interview/bargeIn'
import { nextSilenceStep } from '../../hooks/interview/silencePolicy'
import { normalizeTurnResponse, timeBudgetRemainingSeconds } from '../../hooks/interview/turnResponse'
import { describeVoiceFailure, derivePhase } from '../../hooks/interview/voiceFailure'

/** Map InterviewRound.language (en|hi|te) → BCP-47 for ASR/TTS. */
const INTERVIEW_LANG_LOCALE = { en: 'en-US', hi: 'hi-IN', te: 'te-IN' }
const interviewLocale = (code) => INTERVIEW_LANG_LOCALE[code] || INTERVIEW_LANG_LOCALE.en
import PracticalAnswerPanel from '../../components/interviews/PracticalAnswerPanel'
import CoachingTip from '../../components/interviews/CoachingTip'
import { PageHeader } from '../../components/design'
import {
  Mic, MicOff, Video, VideoOff, PhoneOff, Clock, MessageSquare, Terminal,
  Volume2, VolumeX, Plus, ExternalLink, Loader2, ArrowLeft, Calendar, X, SkipForward,
  CheckCircle2, HelpCircle, RotateCcw, Star, Settings2,
} from 'lucide-react'
import toast from 'react-hot-toast'
import { useConfirm } from '../../hooks/useConfirm'
import { usePageTitle } from '../../hooks/usePageTitle'

// Silence ladder (see hooks/interview/silencePolicy.nextSilenceStep): gentle nudge,
// then an offer to repeat/rephrase, and only as a last resort move on so the
// fixed round time still covers the planned material. "I'm still thinking" freezes it.
const HOLD_MAX_MS = 90000
const POST_SPEECH_SETTLE_MS = 250   // let the speaker tail die before the mic opens
const TURN_MODE_KEY = 'fixitlab.interview.turnMode'
function loadTurnMode() {
  try { return localStorage.getItem(TURN_MODE_KEY) === 'push_to_talk' ? 'push_to_talk' : 'hands_free' } catch { return 'hands_free' }
}

function fmtClock(s) {
  if (s == null) return '--:--'
  const m = Math.floor(s / 60)
  const sec = s % 60
  return `${m}:${sec.toString().padStart(2, '0')}`
}

// Build the room transcript from a /start/ response (audit L420 — reconnect).
//
// start/ is idempotent: on a refresh mid-round the server returns the FULL prior
// transcript in `messages` AND echoes the intro / outstanding question as
// separate keys. Blindly appending those echoes duplicated them in the room, so
// merge by id. `resuming` reports whether there was already a transcript, which
// the caller uses to suppress re-speaking the welcome line.
export function mergeStartTranscript(data) {
  const messages = [...(data?.messages || [])]
  const seen = new Set(messages.map(m => m?.id).filter(Boolean))
  const resuming = seen.size > 0
  for (const extra of [data?.intro, data?.first_question]) {
    if (extra?.id && !seen.has(extra.id)) {
      seen.add(extra.id)
      messages.push(extra)
    }
  }
  return { messages, resuming }
}
// End-of-speech windows are decided by hooks/interview/silencePolicy (adaptive:
// short after a finished sentence, long when the candidate is mid-thought).
// Barge-in thresholds are adaptive too (hooks/interview/bargeIn): the echo level
// is measured while the interviewer talks instead of being guessed.
// Mic energy for candidate active-speaker glow (lower than barge-in).
const CANDIDATE_SPEAKING_LEVEL = 0.1

// WS5 — lightweight client-side question classifier. The backend is the source
// of truth for intent, but tagging input_type:'question' up front (e.g. on a
// barge-in interruption) makes the engine's clarification path deterministic.
// Matches a trailing '?', leading interrogatives, and common ask/repeat phrasing.
const _QUESTION_LEADS = /^(what|why|how|when|where|which|who|whom|whose|can|could|would|should|do|does|did|is|are|was|were|will|may|might|shall|sorry|pardon|wait)\b/i
const _QUESTION_PHRASES = /\b(repeat that|say that again|come again|can you repeat|could you repeat|what do you mean|what does that mean|can you clarify|could you clarify|not sure i (?:understand|follow)|didn'?t (?:catch|hear|understand)|rephrase|one more time|ask that again)\b/i
function looksLikeQuestion(text) {
  const t = (text || '').trim()
  if (!t) return false
  const words = t.split(/\s+/).length
  // Explicit meta-phrases always count.
  if (_QUESTION_PHRASES.test(t)) return true
  // Long spoken answers are answers — not interruptions — even if they end with '?'.
  if (words > 20) return false
  if (/^(what is |what's |what are )/i.test(t)) return true
  if (t.endsWith('?') && words <= 16 && _QUESTION_LEADS.test(t)) return true
  return _QUESTION_LEADS.test(t) && words <= 12
}

function assessTranscriptClarity(text, result) {
  const t = (text || '').trim()
  if (!t) {
    return result?.had_speech ? 'unclear' : 'empty'
  }
  const conf = result?.confidence
  if (typeof conf === 'number' && conf > 0 && conf < 0.42) return 'unclear'
  const words = t.split(/\s+/).filter(Boolean)
  if (result?.had_speech && words.length <= 1 && !/^(yes|no|ok|okay)$/i.test(t)) return 'unclear'
  if (result?.reason === 'error' && result?.had_speech) return 'unclear'
  const alpha = (t.match(/[a-zA-Z]/g) || []).length
  if (t.length > 8 && alpha / t.length < 0.55) return 'unclear'
  return 'ok'
}

export default function InterviewRoom() {
  const { roundId } = useParams()
  const [searchParams] = useSearchParams()
  const observerToken = searchParams.get('observer')
  const observerTokenRef = useRef(observerToken)
  const processedHostMsgRef = useRef(new Set())
  // True while Join bootstrap TTS is running — blocks VAD barge-in and host-sync
  // re-speak of the same first question (was the "sound dies after join" bug).
  const bootstrapVoiceRef = useRef(false)
  const navigate = useNavigate()
  const { confirm, ConfirmPortal } = useConfirm()

  usePageTitle('Interview room', 'Live technical interview on FixitLab', { noIndex: true })

  // Strip sensitive observer token from URL immediately to avoid leaking via
  // browser history, server logs, or Referer headers.
  useEffect(() => {
    if (observerToken) {
      const url = new URL(window.location.href)
      url.searchParams.delete('observer')
      window.history.replaceState({}, '', url.toString())
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const streamRef = useRef(null)
  // Serializes media requests so the proactive prompt, the buttons, and
  // "Try again" never run getUserMedia concurrently (concurrent calls race and
  // one rejects with NotReadable/NotAllowed even though access was granted).
  const mediaInFlightRef = useRef(null)
  const recorderRef = useRef(null)
  const recChunksRef = useRef([])
  // Live VAD (barge-in + skip-on-silence) — its own AudioContext so it runs
  // during the interview, independent of the preflight mic meter.
  const vadCtxRef = useRef(null)
  const vadRafRef = useRef(null)
  // Mutable mirrors of speaking/listening so the VAD rAF loop reads fresh values
  // without re-subscribing every frame.
  const isSpeakingRef = useRef(false)
  const isListeningRef = useRef(false)
  const bargedInRef = useRef(false)        // guard: only barge in once per utterance
  const silenceTimerRef = useRef(null)     // skip-on-silence countdown
  const awaitingAnswerRef = useRef(false)  // true while a question is open
  const answerRef = useRef('')             // live mirror of the answer box
  const bargeInHandlerRef = useRef(null)   // latest barge-in action (set below)
  const [mediaStream, setMediaStream] = useState(null)
  const [recordingReady, setRecordingReady] = useState(false)
  // Active-speaker highlight for the candidate tile (FIX 4): true while the live
  // mic VAD hears the candidate's voice. Drives the green glow + caption.
  const [candidateSpeaking, setCandidateSpeaking] = useState(false)
  // The AI's most recent spoken line, shown as a live caption on its tile.
  const [aiCaption, setAiCaption] = useState('')
  // trackInterimState:false — interim captions flow through `interimStore` to leaf
  // components, so a recognised word never re-renders this whole room.
  const {
    speak, listenLive, stopListening, cancelSpeech, resumeSpeech, remainingSpeech, isTtsAudible,
    config: voiceConfig,
    interimStore,
    isSpeaking, isListening, isTranscribing,
    browserVoices, naturalVoices, selectedVoiceURI, selectVoice,
  } = useInterviewVoice({ trackInterimState: false })
  // Turn-taking UI state. `countdownStore` is a store (not state): it updates ~7x/s
  // while the end-of-answer window drains and only the countdown bar subscribes.
  const countdownStore = useMemo(() => createStore(null), [])
  const [turnMode, setTurnMode] = useState(loadTurnMode)
  const typingAnswerRef = useRef(false)
  const turnModeRef = useRef(turnMode)
  turnModeRef.current = turnMode
  const [relaxedPace, setRelaxedPace] = useState(false)
  const relaxedRef = useRef(false)
  relaxedRef.current = relaxedPace
  const [held, setHeld] = useState(false)          // "I'm still thinking"
  const heldRef = useRef(false)
  const heldTimerRef = useRef(null)
  const [pttActive, setPttActive] = useState(false)
  const pttHeldRef = useRef(false)
  const [silencePrompt, setSilencePrompt] = useState('none')
  const silenceLadderRef = useRef({ nudged: false, offered: false })
  const lastSpeechAtRef = useRef(0)
  const silenceTickRef = useRef(null)
  const [voiceProblem, setVoiceProblem] = useState(null)
  const [heardItems, setHeardItems] = useState([])
  const [turnMeta, setTurnMeta] = useState({ stage: '', roundKind: '', timeBudget: null })
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [processing, setProcessing] = useState(false)  // answer sent, reply not back yet
  const detectorRef = useRef(null)
  if (!detectorRef.current) detectorRef.current = createBargeInDetector()
  const lastBargeRemainingRef = useRef(0)
  const speakRef = useRef(speak)
  const resumeSpeechRef = useRef(resumeSpeech)
  const remainingSpeechRef = useRef(remainingSpeech)
  const isTtsAudibleRef = useRef(isTtsAudible)
  const cancelSpeechRef = useRef(cancelSpeech)
  const speakThenListenRef = useRef(null)
  // Stable handle to the LATEST voiceAnswer closure. The hands-free loop and
  // barge-in handler call through this ref so they never capture a stale
  // closure AND never need voiceAnswer in their dependency arrays (which would
  // otherwise re-subscribe every render — the churn that cancelled in-flight
  // TTS/STT each cycle and made the room feel like it was "refreshing").
  const voiceAnswerRef = useRef(null)
  speakRef.current = speak
  cancelSpeechRef.current = cancelSpeech
  resumeSpeechRef.current = resumeSpeech
  remainingSpeechRef.current = remainingSpeech
  isTtsAudibleRef.current = isTtsAudible
  const backchannelStateRef = useRef({})
  const backchannelIdRef = useRef(0)

  const [round, setRound] = useState(null)
  const [messages, setMessages] = useState([])
  const [answer, setAnswer] = useState('')
  const [micOn, setMicOn] = useState(false)
  const [cameraOn, setCameraOn] = useState(false)
  // "Mute interviewer" — silences TTS output while keeping the live caption and
  // the hands-free loop intact (candidate reads the question, then answers).
  const [interviewerMuted, setInterviewerMuted] = useState(false)
  const interviewerMutedRef = useRef(false)
  const clockRef = useRef(null)
  const [started, setStarted] = useState(false)
  const [practicalMode, setPracticalMode] = useState(false)
  const [practicalLab, setPracticalLab] = useState(null)
  const [labLoading, setLabLoading] = useState(false)
  const [preflight, setPreflight] = useState(true)
  const [joinRequests, setJoinRequests] = useState([])
  const [observerMode, setObserverMode] = useState(!!observerToken)
  // Time-up handling: the countdown used to be paint-only, so a round whose clock hit zero
  // stayed open until the candidate noticed. The server also enforces ends_at (+grace) and
  // answers 409 time_expired; this ref lets the clock end the round client-side too.
  const timeUpFiredRef = useRef(false)
  const timeUpHandlerRef = useRef(null)
  const liveRoundRef = useRef({ started: false, observer: false })
  const [hostState, setHostState] = useState(null)
  const [adminQuestion, setAdminQuestion] = useState('')
  const [hostBusy, setHostBusy] = useState(false)
  const [observerJoined, setObserverJoined] = useState(false)
  const [rateTarget, setRateTarget] = useState(null)
  const [hostFeedback, setHostFeedback] = useState('')
  const [consentAccepted, setConsentAccepted] = useState(false)
  const [interviewLanguage, setInterviewLanguage] = useState('en')
  const [showReschedule, setShowReschedule] = useState(false)
  const [rescheduleAt, setRescheduleAt] = useState('')
  const [mediaError, setMediaError] = useState('')
  const [mediaLoading, setMediaLoading] = useState(false)
  const [backgroundId, setBackgroundId] = useState('none')
  // Practice/coaching mode (parity: interviewai.io practice mode): when on, the
  // engine returns an instant coaching tip after each answer.
  const [practiceMode, setPracticalCoaching] = useState(false)
  const [coaching, setCoaching] = useState(null)
  const [typingAnswer, setTypingAnswer] = useState(false)
  const [mobileTranscriptOpen, setMobileTranscriptOpen] = useState(false)
  const [speechSupported, setSpeechSupported] = useState(true)
  const [ttsSupported, setTtsSupported] = useState(true)
  const [soundVerified, setSoundVerified] = useState(false)
  const [soundTesting, setSoundTesting] = useState(false)
  const voiceUnavailableToastRef = useRef(false)
  // When TTS fails after Join (gesture unlock lost), offer a one-tap replay
  // instead of spamming toasts — tap restores the user-gesture unlock.
  const [pendingHearText, setPendingHearText] = useState(null)
  const pendingHearVoiceRef = useRef(null)
  const audioCutoutToastAtRef = useRef(0)
  const [audioDevices, setAudioDevices] = useState([])
  const [videoDevices, setVideoDevices] = useState([])
  const [selectedAudioId, setSelectedAudioId] = useState('')
  const [selectedVideoId, setSelectedVideoId] = useState('')
  // Voice works without the browser's Web Speech API when the backend runs the self-hosted
  // engines: server STT (mic -> Whisper) and server TTS (Piper audio). Firefox / Brave /
  // headless Chrome therefore keep voice instead of being forced into Type mode.
  const serverStt = !!voiceConfig?.uses_server_stt
  const serverTts = !!voiceConfig?.uses_server_tts
  // The on-device engine understands English only.
  const sttLanguageOk = !voiceConfig?.stt_languages || voiceConfig.stt_languages.includes(interviewLanguage)
  // Some computers have the speech API but not a single installed voice (often Linux):
  // nothing can be read aloud there, so show the question and open the mic.
  const [voicesMissing, setVoicesMissing] = useState(false)
  const noTtsRef = useRef(false)
  useEffect(() => {
    if (browserVoices.length || !window.speechSynthesis) { setVoicesMissing(false); return undefined }
    const t = setTimeout(() => setVoicesMissing(!window.speechSynthesis.getVoices().length), 4000)
    return () => clearTimeout(t)
  }, [browserVoices.length])
  const typedByCapsRef = useRef(false)
  useEffect(() => {
    const caps = detectSpeechCapabilities()
    const sttOk = (caps.stt || serverStt) && sttLanguageOk
    const ttsOk = serverTts || (caps.tts && !voicesMissing)
    noTtsRef.current = !ttsOk
    setSpeechSupported(sttOk)
    setTtsSupported(ttsOk)
    if (!sttOk) {
      typedByCapsRef.current = true
      setTypingAnswer(true)
    } else if (typedByCapsRef.current) {
      // The capability config arrived after we defaulted to Type mode.
      typedByCapsRef.current = false
      setTypingAnswer(false)
    }
  }, [serverStt, serverTts, sttLanguageOk, voicesMissing])

  useEffect(() => {
    if (!isMediaDevicesSupported()) return
    const refresh = async () => {
      try {
        const devices = await navigator.mediaDevices.enumerateDevices()
        setAudioDevices(devices.filter(d => d.kind === 'audioinput'))
        setVideoDevices(devices.filter(d => d.kind === 'videoinput'))
      } catch { /* ignore */ }
    }
    refresh()
    navigator.mediaDevices?.addEventListener?.('devicechange', refresh)
    return () => navigator.mediaDevices?.removeEventListener?.('devicechange', refresh)
  }, [micOn, cameraOn])

  // WS5 — when true, the NEXT captured utterance is sent as a candidate question
  // (input_type:'question') rather than an answer: the engine clarifies/repeats
  // and re-asks the SAME question instead of scoring + advancing.
  const askModeRef = useRef(false)
  const [askMode, setAskMode] = useState(false)
  const unclearAudioCountRef = useRef(0)
  const speechProfileRef = useRef(null)
  const [personaTitle, setPersonaTitle] = useState('')
  const [isThinking, setIsThinking] = useState(false)

  // Keep refs in sync so the VAD loop and timers see current speaking/listening.
  useEffect(() => { isSpeakingRef.current = isSpeaking }, [isSpeaking])
  useEffect(() => { isListeningRef.current = isListening }, [isListening])
  useEffect(() => { answerRef.current = answer }, [answer])
  typingAnswerRef.current = typingAnswer
  // Mirror practical mode + the persona voice so the host-sync poll can read the
  // latest value WITHOUT listing them as effect deps. Previously `practicalMode`
  // (which toggles mid-interview) was a dependency of the 3s poll, so every
  // practical question tore down and rebuilt the interval — and each rebuild
  // fired an extra immediate getRound + could cancel/re-speak the current line.
  const practicalModeRef = useRef(false)
  useEffect(() => { practicalModeRef.current = practicalMode }, [practicalMode])
  const personaVoiceIdRef = useRef(round?.persona_voice_id)
  useEffect(() => { personaVoiceIdRef.current = round?.persona_voice_id }, [round?.persona_voice_id])
  // WS1 — never leave a stale "still listening" countdown on screen once the
  // mic closes (skip, end, barge-in, or a finalized turn).
  useEffect(() => { if (!isListening) countdownStore.set(null) }, [isListening, countdownStore])

  const endsAt = round?.ends_at ? new Date(round.ends_at).getTime() : null
  liveRoundRef.current = { started, observer: observerMode }

  // Reconnect (audit L420): a refresh drops React state but not the server-side
  // round, so preflight must present itself as "rejoin", not "start over".
  const isResume = !observerMode && round?.status === 'in_progress'
  // Transcript replay shown on the reconnect screen. System/AV-warning rows are
  // machine chatter, not conversation, so they stay out of the recap.
  const replayMessages = isResume
    ? messages.filter(m => m?.content && (m.role === 'candidate' || m.role === 'interviewer'))
    : []

  // Proactively request permissions when preflight loads — triggers the browser
  // dialog immediately (like Google Meet), before the user clicks any button.
  // Goes through the same acquireMedia() path as the buttons so a grant attaches
  // the stream and clears any error automatically (no manual re-click needed).
  useEffect(() => {
    if (observerMode && !preflight && isMediaDevicesSupported()) {
      acquireMedia('both', { silent: true })
    }
  }, [observerMode]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!preflight || observerMode || !isMediaDevicesSupported()) return
    acquireMedia('both', { silent: true })
  }, [preflight]) // eslint-disable-line react-hooks/exhaustive-deps

  // Recover automatically when a device is plugged in or permission is granted
  useEffect(() => {
    if ((!preflight && !observerMode) || !navigator.mediaDevices?.addEventListener) return
    const onDeviceChange = () => {
      if (!micOn || !cameraOn) acquireMedia('both', { silent: true })
    }
    navigator.mediaDevices.addEventListener('devicechange', onDeviceChange)
    return () => navigator.mediaDevices.removeEventListener('devicechange', onDeviceChange)
  }, [preflight, observerMode, micOn, cameraOn]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    return () => {
      stopMediaStream(streamRef.current)
      streamRef.current = null
      setMediaStream(null)
      cancelAnimationFrame(vadRafRef.current)
      if (silenceTimerRef.current) clearTimeout(silenceTimerRef.current)
      if (silenceTickRef.current) clearInterval(silenceTickRef.current)
      if (heldTimerRef.current) clearTimeout(heldTimerRef.current)
      if (vadCtxRef.current) {
        vadCtxRef.current.close()
        vadCtxRef.current = null
      }
      // Stop any in-flight TTS/STT so it doesn't keep running after we leave.
      cancelSpeech()
      stopListening()
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Live VAD for barge-in: while the interview is running, watch mic energy.
  // If the candidate starts talking while the bot is speaking, cancel the bot
  // and start listening (the loop's auto-listen then captures the answer).
  // Reuses the same AudioContext-analyser technique as the preflight meter.
  useEffect(() => {
    if (preflight || !started || observerMode || !micOn || !mediaStream) {
      cancelAnimationFrame(vadRafRef.current)
      setCandidateSpeaking(false)
      return
    }
    let ctx
    try {
      ctx = new (window.AudioContext || window.webkitAudioContext)()
      vadCtxRef.current = ctx
      const source = ctx.createMediaStreamSource(mediaStream)
      const analyser = ctx.createAnalyser()
      analyser.fftSize = 256
      source.connect(analyser)
      const data = new Uint8Array(analyser.frequencyBinCount)
      let speakingFrames = 0   // hysteresis for the active-speaker glow
      let quietFrames = 0
      const detector = detectorRef.current
      let wasSpeaking = false
      let wasAudible = false
      const tick = () => {
        analyser.getByteFrequencyData(data)
        let sum = 0
        for (let i = 0; i < data.length; i += 1) sum += data[i]
        const level = Math.min(1, sum / data.length / 80)
        const now = performance.now()
        // Barge-in: the detector learns the speaker->mic bleed during the first
        // ~200 ms of each interviewer utterance and fires on sustained speech
        // clearly above it (~170 ms confirm), so candidates can interrupt
        // quickly without shouting and without self-triggering on echo.
        // Push-to-talk: the candidate takes the floor with the key, never by voice.
        const speakingNow = isSpeakingRef.current && !bootstrapVoiceRef.current
        // `audibleNow` is true only while sound is really coming out of the speaker, so the
        // echo level is learned when the echo exists (not during a lead pause / TTS fetch).
        const audibleNow = speakingNow && !!isTtsAudibleRef.current?.()
        if (speakingNow && !wasSpeaking) detector.ttsStarted(now, { audible: false })
        if (!speakingNow && wasSpeaking) detector.ttsEnded()
        if (speakingNow && audibleNow !== wasAudible) detector.audio(audibleNow, now)
        wasSpeaking = speakingNow
        wasAudible = audibleNow
        if (speakingNow && turnModeRef.current !== 'push_to_talk' && !bargedInRef.current && detector.feed(level, now)) {
          bargedInRef.current = true
          bargeInHandlerRef.current?.()
        }
        // Active-speaker highlight (FIX 4): glow the candidate tile while they
        // talk. Don't light it for the bot's own audio bleeding into the mic —
        // only when we're NOT speaking (or they've barged in). Hysteresis
        // (a few frames each way) keeps the glow steady, not flickery.
        const candidateVoice =
          level > CANDIDATE_SPEAKING_LEVEL && (!isSpeakingRef.current || bargedInRef.current)
        if (candidateVoice) {
          speakingFrames += 1
          quietFrames = 0
          lastSpeechAtRef.current = Date.now()
          if (speakingFrames >= 2) setCandidateSpeaking(true)
        } else {
          quietFrames += 1
          speakingFrames = 0
          if (quietFrames >= 8) setCandidateSpeaking(false)
        }
        vadRafRef.current = requestAnimationFrame(tick)
      }
      vadRafRef.current = requestAnimationFrame(tick)
    } catch {
      // AudioContext not available — barge-in simply disabled.
    }
    return () => {
      cancelAnimationFrame(vadRafRef.current)
      setCandidateSpeaking(false)
      if (ctx) ctx.close()
      vadCtxRef.current = null
    }
  }, [preflight, started, observerMode, micOn, mediaStream])

  // Soft AEC half (audit WebRTC/speex AEC): keep mic open for barge-in VAD.
  // Echo control is (1) faster endpointing above, (2) never start STT while
  // isSpeakingRef is true (listenLive callers already gate), (3) TTS utterance
  // volume capped in useInterviewVoice. Residual: true WebRTC/speex AEC.

  const syncMediaState = (stream) => {
    streamRef.current = stream
    setMediaStream(stream || null)
    const audioTrack = stream?.getAudioTracks()[0]
    const videoTrack = stream?.getVideoTracks()[0]
    setMicOn(!!audioTrack?.enabled)
    setCameraOn(!!videoTrack?.enabled)
  }

  // Single, serialized media-acquisition path used by the proactive prompt, the
  // Enable/Mic/Camera buttons, the in-room toggles, and "Try again". Centralizing
  // it guarantees: (1) only one getUserMedia runs at a time, (2) a successful
  // stream is authoritative — we attach it and clear any error, and (3) the
  // "blocked" error is only shown after a real getUserMedia rejection, never
  // because of a race with another in-flight request.
  const acquireMedia = (type = 'both', { silent = false } = {}) => {
    // Coalesce concurrent callers onto the in-flight promise.
    if (mediaInFlightRef.current) return mediaInFlightRef.current

    const constraints =
      type === 'audio' ? { audio: selectedAudioId ? { deviceId: { exact: selectedAudioId } } : true, video: false } :
      type === 'video' ? { audio: false, video: selectedVideoId ? { deviceId: { exact: selectedVideoId } } : true } :
      {
        audio: selectedAudioId ? { deviceId: { exact: selectedAudioId } } : true,
        video: selectedVideoId ? { deviceId: { exact: selectedVideoId } } : true,
      }

    const run = async () => {
      // Camera/microphone access requires HTTPS (or localhost).
      const host = window.location.hostname
      if (window.location.protocol !== 'https:' && host !== 'localhost' && host !== '127.0.0.1') {
        const msg = 'Camera and microphone access requires a secure (HTTPS) connection. Please open this page over HTTPS and try again.'
        setMediaError(msg)
        if (!silent) toast.error(msg)
        return
      }
      if (!isMediaDevicesSupported()) {
        const msg = getMediaErrorMessage({ name: 'NotSupportedError' })
        setMediaError(msg)
        if (!silent) toast.error(msg)
        return
      }

      setMediaLoading(true)
      try {
        // requestUserMedia falls back gracefully (e.g. video fails -> audio-only)
        // and merges into the existing stream.
        const { stream, audio, video } = await requestUserMedia(constraints, streamRef.current)
        stream.getAudioTracks().forEach((t) => { t.enabled = true })
        stream.getVideoTracks().forEach((t) => { t.enabled = true })
        syncMediaState(stream)
        // Success is authoritative: clear any stale "blocked" banner.
        setMediaError('')
        if (!silent) {
          if (audio && video) toast.success('Camera and microphone ready')
          else if (video) toast.success('Camera enabled')
          else if (audio) toast.success('Microphone enabled')
        }
      } catch (err) {
        // If a working track already exists (e.g. a concurrent/prior request
        // succeeded, or video failed but audio is live), do NOT paint an error.
        if (streamHasLiveTrack(streamRef.current, constraints) ||
            streamHasLiveTrack(streamRef.current)) {
          syncMediaState(streamRef.current)
          setMediaError('')
          return
        }
        const msg = getMediaErrorMessage(err)
        setMediaError(msg)
        // Only nag with a toast for a genuine permission denial, and never on
        // the silent auto-prompt (the user may simply not have answered yet).
        if (!silent && isPermissionDeniedError(err)) toast.error(msg)
      } finally {
        setMediaLoading(false)
      }
    }

    const promise = run().finally(() => { mediaInFlightRef.current = null })
    mediaInFlightRef.current = promise
    return promise
  }

  const enableMic = () => acquireMedia('audio')
  const enableCamera = () => acquireMedia('video')
  const enableMedia = () => acquireMedia('both')

  // Switch (or re-acquire) the microphone. requestUserMedia() ignores deviceId
  // constraints and will not replace an existing audio track, so the old picker
  // never actually changed device; this does the swap directly and builds a NEW
  // MediaStream so the VAD / meter / recorder effects rebind to the new track.
  const switchAudioDevice = async (deviceId) => {
    setSelectedAudioId(deviceId)
    if (!isMediaDevicesSupported()) return
    try {
      const next = await navigator.mediaDevices.getUserMedia({
        audio: {
          ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
          echoCancellation: true, noiseSuppression: true, autoGainControl: true,
        },
        video: false,
      })
      const prev = streamRef.current
      const tracks = [...next.getAudioTracks(), ...(prev ? prev.getVideoTracks() : [])]
      prev?.getAudioTracks().forEach((t) => t.stop())
      syncMediaState(new MediaStream(tracks))
      setMediaError('')
      setVoiceProblem(null)
    } catch (err) {
      setVoiceProblem(describeVoiceFailure(err))
    }
  }

  // Banner recovery: re-acquire a dead mic, leave Type mode, and reopen the turn.
  const retryVoice = async () => {
    setVoiceProblem(null)
    if (!streamHasLiveTrack(streamRef.current, { audio: true })) await switchAudioDevice(selectedAudioId)
    setTypingAnswer(false)
    awaitingAnswerRef.current = true
    voiceAnswerRef.current?.()
  }

  useEffect(() => {
    let active = true
    const controller = new AbortController()
    if (observerToken) {
      setObserverMode(true)
      setPreflight(false)
      setStarted(true)
      const token = observerTokenRef.current || observerToken
      adminApi.getInterviewObserverSession(token, { signal: controller.signal }).then(data => {
        if (!active) return
        setRound(data.round)
        setMessages(data.messages || [])
        setHostState(data.host_state || null)
        setObserverJoined(!!data.host_state?.joined)
      }).catch((err) => {
        if (!active || err?.name === 'CanceledError' || err?.code === 'ERR_CANCELED') return
        toast.error('Observer session unavailable')
        navigate('/interviews')
      })
      return () => {
        active = false
        controller.abort()
      }
    }
    interviewsApi.getRound(roundId, { signal: controller.signal }).then((data) => {
      if (!active) return
      setRound(data)
      if (data?.language) setInterviewLanguage(data.language)
      // Reconnect (audit L420): the round survives a refresh server-side, but the
      // room used to come back as a blank pre-interview check with the transcript
      // gone. Rehydrate it here so the candidate can read what was already said.
      // We deliberately do NOT auto-rejoin: camera/mic and the TTS autoplay grant
      // both need a fresh user gesture, and re-POSTing start/ without one lands
      // them in a silent room. Preflight stays, relabelled as a resume.
      if (data?.status === 'in_progress') {
        setMessages(data.messages || [])
      }
    }).catch((err) => {
      if (!active || err?.name === 'CanceledError' || err?.code === 'ERR_CANCELED') return
      toast.error('Round not found')
      navigate('/interviews')
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [roundId, observerToken, navigate])

  // Prime browser TTS on the first user gesture (Chrome/Safari autoplay policy).
  useEffect(() => {
    if (observerMode) return
    const prime = () => unlockSpeech()
    window.addEventListener('pointerdown', prime, { once: true, capture: true })
    window.addEventListener('keydown', prime, { once: true, capture: true })
    return () => {
      window.removeEventListener('pointerdown', prime, { capture: true })
      window.removeEventListener('keydown', prime, { capture: true })
    }
  }, [observerMode])

  // Admin host: poll transcript while observing.
  useEffect(() => {
    if (!observerMode || !observerTokenRef.current) return
    const token = observerTokenRef.current
    let active = true
    const controller = new AbortController()
    const poll = () => {
      adminApi.getInterviewObserverSession(token, { signal: controller.signal }).then(data => {
        if (!active) return
        setMessages(data.messages || [])
        setHostState((prev) => {
          const hs = data.host_state || null
          const a = JSON.stringify(prev ?? null)
          const b = JSON.stringify(hs ?? null)
          return a === b ? prev : hs
        })
        setObserverJoined(!!data.host_state?.joined)
        setRateTarget(data.rate_target || null)
      }).catch(() => {})
    }
    poll()
    const iv = setInterval(poll, 2500)
    return () => {
      active = false
      controller.abort()
      clearInterval(iv)
    }
  }, [observerMode])

  const joinAsHost = async () => {
    const token = observerTokenRef.current
    if (!token) return
    if (!micOn) {
      toast.error('Enable microphone before joining live')
      await acquireMedia('both')
      if (!streamRef.current?.getAudioTracks?.().some(t => t.readyState === 'live')) return
    }
    setHostBusy(true)
    try {
      const res = await adminApi.observerJoinSession(token, 'Founder')
      setHostState(res.host_state)
      setObserverJoined(true)
      if (res.messages?.length) {
        setMessages(m => [...m, ...res.messages.filter(x => !m.some(y => y.id === x.id))])
      }
      toast.success('You joined live — AI is paused while you host')
    } catch {
      toast.error('Could not join session')
    } finally {
      setHostBusy(false)
    }
  }

  const sendAdminQuestion = async (textOverride, { spoken = false } = {}) => {
    const token = observerTokenRef.current
    const q = (textOverride ?? adminQuestion).trim()
    if (!token || !q) return
    if (spoken && !micOn) {
      toast.error('Enable your microphone to ask by voice')
      await acquireMedia('audio')
      return
    }
    setHostBusy(true)
    try {
      const res = await adminApi.observerAskQuestion(token, q, { spoken })
      setAdminQuestion('')
      if (res.message) setMessages(m => [...m, res.message])
      setHostState(res.host_state)
      toast.success(spoken ? 'Question sent (from your voice)' : 'Question sent to candidate')
    } catch {
      toast.error('Could not send question')
    } finally {
      setHostBusy(false)
    }
  }

  const adminVoiceAsk = async () => {
    if (hostBusy) return
    if (!micOn || !mediaStream) {
      toast.error('Allow microphone access to ask by voice')
      await acquireMedia('both')
      return
    }
    if (isListening) {
      stopListening()
      return
    }
    unlockSpeech()
    try {
      const result = await listenLive(mediaStream, {
        locale: interviewLocale(interviewLanguage),
        silenceMs: 1600,
        minSpeechMs: 500,
        maxSilenceMs: 4000,
        onInterim: (txt) => setAdminQuestion(txt),
      })
      const text = (result?.transcript || result?.filtered_text || '').trim()
      if (text) {
        setAdminQuestion(text)
        await sendAdminQuestion(text, { spoken: true })
      } else {
        toast('No speech detected — try again or type your question', { icon: '🎤' })
      }
    } catch {
      toast.error('Could not capture your voice')
    }
  }

  const toggleHostMic = async () => {
    if (micOn) {
      mediaStream?.getAudioTracks().forEach(t => { t.enabled = false })
      setMicOn(false)
      return
    }
    await acquireMedia('audio')
  }

  const toggleHostCamera = async () => {
    if (cameraOn) {
      mediaStream?.getVideoTracks().forEach(t => { t.enabled = false })
      setCameraOn(false)
      return
    }
    await acquireMedia('video')
  }

  const submitAdminRating = async ({ quality, score, useAi = true } = {}) => {
    const token = observerTokenRef.current
    if (!token || !rateTarget?.candidate_message_id) return
    setHostBusy(true)
    try {
      const res = await adminApi.observerRateAnswer(token, {
        candidate_message_id: rateTarget.candidate_message_id,
        quality,
        score,
        use_ai: useAi,
        feedback: hostFeedback.trim() || undefined,
      })
      if (res.candidate_message) {
        setMessages(m => m.map(x => x.id === res.candidate_message.id ? res.candidate_message : x))
      }
      if (res.feedback_message) setMessages(m => [...m, res.feedback_message])
      setRateTarget(res.rate_target || null)
      setHostFeedback('')
      toast.success(`Rated ${Math.round(res.score_result?.score || 0)}/100`)
    } catch {
      toast.error('Could not save rating')
    } finally {
      setHostBusy(false)
    }
  }

  const toggleHostAi = async (enabled) => {
    const token = observerTokenRef.current
    if (!token) return
    setHostBusy(true)
    try {
      const res = await adminApi.observerSetAi(token, enabled)
      setHostState(res.host_state)
      if (res.messages?.length) {
        setMessages(m => {
          const ids = new Set(m.map(x => x.id))
          return [...m, ...res.messages.filter(x => !ids.has(x.id))]
        })
      }
      toast.success(enabled ? 'AI resumed — next question sent' : 'AI paused — you are hosting')
    } catch {
      toast.error('Could not update AI mode')
    } finally {
      setHostBusy(false)
    }
  }

  useEffect(() => {
    if (observerMode || !started) return
    const poll = () => {
      interviewsApi.getPendingJoinRequests(roundId)
        .then(d => setJoinRequests(d.requests || []))
        .catch(() => {})
    }
    poll()
    const iv = setInterval(poll, 12000)
    return () => clearInterval(iv)
  }, [roundId, started, observerMode])

  useEffect(() => {
    if (!endsAt || round?.paused_at) {
      if (clockRef.current) clockRef.current.textContent = '--:--'
      return
    }
    timeUpFiredRef.current = false
    const paint = () => {
      const left = Math.max(0, Math.floor((endsAt - Date.now()) / 1000))
      // DOM-only — avoid 1Hz setState that re-rendered the whole room every second.
      if (clockRef.current) clockRef.current.textContent = fmtClock(left)
      if (left === 0 && !timeUpFiredRef.current && liveRoundRef.current.started && !liveRoundRef.current.observer) {
        timeUpFiredRef.current = true
        timeUpHandlerRef.current?.()
      }
    }
    paint()
    const t = setInterval(paint, 1000)
    return () => clearInterval(t)
  }, [endsAt, round?.paused_at])

  // Pause timer when tab is hidden; resume (extends ends_at) when user returns.
  // Debounced — brief focus blips must not spam pause/resume (felt like a 1s refresh).
  useEffect(() => {
    if (!roundId || !started || observerMode) return
    let t = null
    const onVis = () => {
      clearTimeout(t)
      t = setTimeout(() => {
        if (document.hidden) {
          interviewsApi.pauseRound(roundId).then((r) => setRound((prev) => ({ ...prev, ...r }))).catch(() => {})
        } else {
          interviewsApi.resumeRound(roundId).then((r) => setRound((prev) => ({ ...prev, ...r }))).catch(() => {})
          unlockSpeech({ soft: true })
          resumeSpeechSynthesis()
        }
      }, 400)
    }
    document.addEventListener('visibilitychange', onVis)
    return () => {
      clearTimeout(t)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [roundId, started, observerMode])

  // Proctoring: paste-into-answer detection (report-only; never blocks).
  useEffect(() => {
    if (!roundId || !started || observerMode) return undefined
    const onPaste = (e) => {
      const t = e.target
      if (!(t instanceof HTMLElement)) return
      // Answer box, practical code/command editors, or any contenteditable in the room.
      const isAnswer =
        t.id === 'interview-answer-input'
        || t.closest?.('[data-interview-answer="1"]')
        || t.closest?.('.cm-editor')
        || t.isContentEditable
      if (!isAnswer) return
      const source = t.closest?.('.cm-editor') ? 'code_editor' : 'answer'
      interviewsApi.recordPaste(roundId, source).catch(() => {})
    }
    document.addEventListener('paste', onPaste, true)
    return () => document.removeEventListener('paste', onPaste, true)
  }, [roundId, started, observerMode])

  const cancelInterview = async () => {
    if (!await confirm({ message: 'Cancel this interview round?', danger: true, confirmLabel: 'Cancel round' })) return
    stopMediaStream(streamRef.current)
    streamRef.current = null
    setMediaStream(null)
    try {
      if (round?.campaign_id) {
        await interviewsApi.cancelCampaign(round.campaign_id)
        toast.success('Interview cancelled — confirmation email sent')
      }
    } catch {
      toast.error('Could not cancel interview')
    }
    navigate('/interviews')
  }

  // Visible "Back" exit. While a round is live, confirm first (the round keeps
  // running on the server — the candidate can resume from the campaign page).
  // Always releases the camera/mic so the device light turns off on exit.
  const exitToList = async (dest = '/interviews') => {
    if (started && !observerMode) {
      const ok = await confirm({
        title: 'Leave interview?',
        message:
          'Leave the interview? The round stays in progress — you can resume it from your interviews page. ' +
          'To finish and get your report, use "End round" instead.',
        confirmLabel: 'Leave',
      })
      if (!ok) return
    }
    stopRecording()
    stopMediaStream(streamRef.current)
    streamRef.current = null
    setMediaStream(null)
    navigate(dest)
  }

  const rescheduleRound = async () => {
    if (!rescheduleAt) {
      toast.error('Pick a date and time')
      return
    }
    try {
      await interviewsApi.scheduleRound(roundId, new Date(rescheduleAt).toISOString())
      toast.success('Round rescheduled — check your email')
      setShowReschedule(false)
      const updated = await interviewsApi.getRound(roundId)
      setRound(updated)
    } catch (e) {
      toast.error(e.response?.data?.error || 'Could not reschedule')
    }
  }

  useEffect(() => {
    if (!started || preflight) return
    const iv = setInterval(() => {
      interviewsApi.reportAv(roundId, micOn, cameraOn).then(res => {
        if (res.ended) {
          toast.error('Interview ended — camera/mic required')
          navigate(`/interviews/round/${roundId}/report`)
        } else if (res.action === 'warn') {
          toast('Enable mic and camera within 5 minutes', { icon: '⚠️' })
        }
      }).catch(() => {})
    }, 30000)
    return () => clearInterval(iv)
  }, [started, preflight, micOn, cameraOn, roundId, navigate])

  // Keep Chrome speechSynthesis from staying paused after awaits / tab blur.
  useEffect(() => {
    if (!started || preflight) return undefined
    const tick = () => resumeSpeechSynthesis()
    const iv = setInterval(tick, 3000)
    const onVis = () => {
      if (document.visibilityState === 'visible') {
        // Soft only — a hard unlock enqueues a silent utterance that races
        // with the interviewer line and causes post-join silence.
        unlockSpeech({ soft: true })
        resumeSpeechSynthesis()
      }
    }
    document.addEventListener('visibilitychange', onVis)
    window.addEventListener('focus', onVis)
    return () => {
      clearInterval(iv)
      document.removeEventListener('visibilitychange', onVis)
      window.removeEventListener('focus', onVis)
    }
  }, [started, preflight])

  const beginInterview = async () => {
    if (!micOn || !cameraOn) {
      toast.error('Enable microphone and camera first')
      return
    }
    // User gesture — hard-unlock TTS and HOLD the synth queue across startRound().
    // Also speak a short audible line HERE (still inside the click stack) so
    // Chrome's autoplay grant is tied to a real utterance, not only a silent prime.
    unlockSpeech()
    holdSpeechUnlock()
    const gestureWarm = speak(
      `Hi, this is ${round?.persona_name || 'your interviewer'}. One moment while we begin.`,
      round?.persona_voice_id,
    ).catch(() => ({ spoken: false }))
    setPreflight(false)
    setPendingHearText(null)
    voiceUnavailableToastRef.current = false
    bootstrapVoiceRef.current = true
    // Fullscreen prompt (I11 proctoring) — request only; never block if denied.
    try {
      if (!document.fullscreenElement && document.documentElement?.requestFullscreen) {
        document.documentElement.requestFullscreen().catch(() => {})
      }
    } catch { /* browsers may reject outside gesture / policy */ }
    try {
      const data = await interviewsApi.startRound(roundId, { language: interviewLanguage })
      // startRound left the user-gesture stack — reassert unlock before we speak.
      reassertSpeechUnlockAfterAwait()
      setRound(data)
      const { messages: msgs, resuming } = mergeStartTranscript(data)
      // Mark bootstrap messages BEFORE setStarted so syncHost cannot cancelSpeech
      // on the same intro/first_question we are about to speak locally.
      for (const m of msgs) {
        if (m?.id) processedHostMsgRef.current.add(m.id)
      }
      setMessages(msgs)
      setStarted(true)
      if (data.speech_profile) {
        speechProfileRef.current = data.speech_profile
        setPersonaTitle(data.speech_profile.persona_title || '')
      }
      if (streamRef.current) startRecording(streamRef.current)
      const voiceId = data.persona_voice_id
      const introText = data.intro?.content || ''
      const firstQ = data.first_question
      if (isPracticalMessage(firstQ)) {
        setPracticalMode(true)
        if (data.practical_lab_session_id) {
          setPracticalLab({ session_id: data.practical_lab_session_id, lab_url: `/lab/${data.practical_lab_session_id}` })
        } else {
          startPracticalLabInline().catch(() => {})
        }
      }
      // Let the gesture warm line finish (or fail) before the real bootstrap.
      // Keep the speech hold ACTIVE across bootstrap — releasing here was the
      // main post-Join silence bug (Chrome drops the gesture grant after await).
      await gestureWarm
      pauseSpeechHoldPrimes()
      // Resume only — do NOT enqueue another '.' prime right before speak();
      // that prime + cancel race was silencing the intro/first question.
      reassertSpeechUnlockAfterAwait({ allowPrime: false })
      unlockSpeech({ soft: true })
      resumeSpeechSynthesis()
      // On a resume the candidate already heard the intro — replaying "welcome to
      // your interview" after a refresh reads as a restart. Re-ask only the
      // outstanding question so they can answer where they left off.
      const bootstrap = [resuming ? '' : introText, firstQ?.content]
        .filter(Boolean)
        .join(' ')
      if (bootstrap) {
        await speakThenListen(bootstrap, {
          autoListen: !isPracticalMessage(firstQ),
          voiceId,
          thinking: false,
        })
      }
    } catch (e) {
      toast.error(e.response?.data?.error || 'Could not start')
    } finally {
      bootstrapVoiceRef.current = false
      releaseSpeechHold()
    }
  }

  // text === '' (explicit, e.g. skip-on-silence) submits an empty answer the
  // engine scores as "skipped" and advances. A null/undefined text falls back
  // to the typed box and must be non-empty.
  //
  // WS5: pass { asQuestion: true } when the candidate is ASKING the interviewer
  // (Ask a question / Repeat that, or a barge-in classified as a question). The
  // backend then replies with a clarification and re-asks the SAME question
  // (res.advanced === false) instead of scoring + advancing. We read res.advanced
  // to decide whether a new question landed: when it's false we keep the current
  // question on screen and don't treat the turn as progress.
  const submitAnswer = async (text, {
    asQuestion = false,
    forceAdvance = false,
    audioUnclear = false,
    transcriptionConfidence = null,
    bargeIn = false,
  } = {}) => {
    const isSkip = text === '' && !forceAdvance
    const ans = (text === '' && forceAdvance) ? '' : (isSkip ? '' : (text ?? answer).trim())
    if (!forceAdvance && !audioUnclear && !isSkip && !ans) return
    // A candidate question is never a skip — guard so '' can't be sent as one.
    const isQuestion = asQuestion && !isSkip && !!ans
    // An answer (or skip) arrived — stop the silence countdown for this turn and
    // close the mic: the interviewer must never speak into an open microphone.
    clearSilenceTimer()
    releaseHold()
    stopListening()
    awaitingAnswerRef.current = false
    setProcessing(true)
    setAnswer('')
    // Reset ask-mode now that we've consumed it for this turn.
    askModeRef.current = false
    setAskMode(false)
    if (audioUnclear) {
      unclearAudioCountRef.current += 1
    } else if (ans) {
      unclearAudioCountRef.current = 0
    }
    try {
      const res = await interviewsApi.sendMessage(roundId, ans, {
        input_type: isQuestion ? 'question' : 'answer',
        practice: practiceMode,
        force_advance: forceAdvance,
        user_skip: forceAdvance,
        audio_unclear: audioUnclear,
        transcription_confidence: transcriptionConfidence,
        barge_in: bargeIn,
      })
      if (res.host_mode || res.ai_paused) {
        setHostState(prev => ({ ...(prev || {}), joined: true, ai_enabled: false }))
      }
      if (res.speech_profile) {
        speechProfileRef.current = res.speech_profile
        setPersonaTitle(res.speech_profile.persona_title || '')
      }
      // v1/v2 response normaliser: every v2 key (chunks, pause_ms_before,
      // backchannel, answer_summary, stage, round_kind, time_budget) is optional.
      const turn = normalizeTurnResponse(res)
      const thinkingDelayMs = turn.thinkingDelayMs ?? res.thinking_delay_ms
      if (turn.answerSummary) {
        setHeardItems((items) => [...items, {
          id: res.candidate_message?.id || `heard-${items.length}`, summary: turn.answerSummary,
        }])
      }
      if (turn.stage || turn.roundKind || turn.timeBudget) {
        setTurnMeta((m) => ({
          stage: turn.stage || m.stage,
          roundKind: turn.roundKind || m.roundKind,
          timeBudget: turn.timeBudget || m.timeBudget,
        }))
      }
      // advanced === false → the interviewer clarified / re-asked the SAME
      // question (a candidate question, a re-ask of a thin answer, or no new
      // question). Don't append a duplicate next_question or flip practical mode
      // in that case — the question already on screen still stands.
      const advanced = res.advanced !== false && !!res.next_question
      setCoaching(res.coaching || null)
      // A real interviewer does not announce how an answer scored; only practice mode does.
      if (practiceMode && res.correctness && res.correctness !== 'unknown' && !res.host_mode) {
        const label = ({
          correct: 'Solid answer',
          partial: 'Partially covered — expect a follow-up',
          off_base: 'Off-base — clarifying / probing',
          incorrect: 'Needs more depth',
        })[res.correctness] || null
        if (label) {
          toast(label, {
            icon: res.correctness === 'correct' ? '✅' : res.correctness === 'partial' ? '🟡' : '🔎',
            duration: 2800,
          })
        }
      }
      setMessages(m => [
        ...m,
        res.candidate_message,
        res.interviewer_reply,
        ...(advanced ? [res.next_question] : []),
      ].filter(Boolean))
      for (const m of [res.candidate_message, res.interviewer_reply, res.next_question].filter(Boolean)) {
        if (m?.id) processedHostMsgRef.current.add(m.id)
      }
      if (res.host_mode || res.ai_paused) {
        if (res.interviewer_reply?.content) {
          await speakThenListen(res.interviewer_reply.content, {
            autoListen: !practicalMode, thinkingDelayMs, chunks: turn.chunks, leadMs: turn.leadMs,
          })
        } else {
          awaitingAnswerRef.current = true
          if (micOn && !practicalMode && !typingAnswer) {
            setTimeout(() => voiceAnswer(), 400)
          }
        }
        return
      }
      if (advanced) {
        const nextIsPractical = isPracticalMessage(res.next_question)
        setPracticalMode(nextIsPractical)
        if (nextIsPractical) {
          setPracticalLab(null)
          startPracticalLabInline().catch(() => {})
        } else {
          setPracticalLab(null)
        }
        // Speak the reply and the new question as ONE turn (one thinking beat,
        // natural gaps between sentences) and then re-open the mic. Previously
        // these were two speakThenListen calls with two thinking delays, and a
        // barge-in during the reply did not stop the second call, so the
        // interviewer talked over the candidate. Practical questions don't
        // auto-listen (the candidate works in the lab).
        await speakThenListen(
          [turn.replyText, turn.questionText].filter(Boolean).join(' '),
          {
            autoListen: !nextIsPractical, thinkingDelayMs, chunks: turn.chunks, leadMs: turn.leadMs,
          },
        )
      } else {
        // Same question stands. Speak the clarification/reply, then re-open the
        // mic so the candidate can now answer the (unchanged) question — but
        // only when we're not in a practical question (they work in the lab).
        if (audioUnclear && unclearAudioCountRef.current >= 4 && !typingAnswer) {
          const now = Date.now()
          if (now - audioCutoutToastAtRef.current > 90_000) {
            audioCutoutToastAtRef.current = now
            toast('Audio keeps cutting out — try Type mode below if that\'s easier.', { icon: '⌨️', duration: 6000 })
          }
          if (unclearAudioCountRef.current >= 6) setTypingAnswer(true)
        }
        await speakThenListen(
          turn.replyText || res.reply,
          { autoListen: !practicalMode, thinkingDelayMs, chunks: turn.chunks, leadMs: turn.leadMs },
        )
      }
    } catch (err) {
      const status = err?.response?.status
      const data = err?.response?.data || {}
      if (status === 409 && data.code === 'time_expired') {
        // The server closed the round at its own clock; show the report it produced.
        toast('Time is up — opening your report', { icon: '⏱️' })
        navigate(`/interviews/round/${roundId}/report`, { state: { report: data.report } })
        return
      }
      // The input was cleared optimistically above. A network error, a throttle (429) or a
      // double-submit (409) used to throw the candidate's answer away with only a toast;
      // put it back so nothing they typed or said is lost, and let them retry.
      if (ans && !isQuestion) setAnswer((prev) => prev || ans)
      awaitingAnswerRef.current = true
      if (status === 409) {
        toast.error('Still processing your previous answer — give it a moment, then send again.')
      } else if (status === 429) {
        toast.error('You are sending answers too quickly — wait a moment, then send again.')
      } else {
        toast.error('Could not send answer — your text is still in the box, press send to retry.')
      }
    } finally {
      setProcessing(false)
    }
  }

  // TRUE hands-free turn (FIX 1 — no send button). Opens the mic and lets the
  // candidate just SPEAK; when they STOP (DYNAMIC trailing silence detected by
  // the hook) the turn AUTO-SUBMITS and the AI responds. A second click of the
  // mic button (or Enter / the Done button) finalizes early as an accessibility
  // fallback. Browser SpeechRecognition by default; when uses_server_stt is on,
  // listenLive records + transcribes via /stt/transcribe/ (no paid STT).
  const voiceAnswer = async () => {
    if (isListening) {
      // Manual "done" affordance — finalize the current capture immediately.
      stopListening()
      return
    }
    // If the bot is mid-sentence, stop it first so STT doesn't transcribe TTS.
    cancelSpeech()
    // Arm the long skip-on-silence safety net for THIS turn: if the candidate
    // stays totally silent (never speaks at all), submit an empty (skipped)
    // answer so the round keeps moving. The SHORT trailing-silence window inside
    // listenLive handles the normal "they finished talking" auto-submit.
    armSilenceSkip()
    // Remember whether this turn was explicitly opened as a question (Ask /
    // Repeat). A barge-in also opens a turn; we additionally classify the
    // captured text below so an interrupting question still routes correctly.
    const openedAsQuestion = askModeRef.current
    // listenLive flips isListening itself and resolves when the turn ends. The
    // end-of-answer window is adaptive (hooks/interview/silencePolicy): short
    // after a finished sentence, long when mid-thought, longer in "take your
    // time" mode, frozen by "I'm still thinking", and absent in push-to-talk.
    // Interim text goes to the caption store, not React state.
    const result = await listenLive(streamRef.current, {
      locale: interviewLocale(round?.language || interviewLanguage),
      minSpeechMs: 600,
      // Recorded answers get three minutes (the upload limit allows five).
      ...(voiceConfig?.uses_server_stt ? { maxDuration: 180000 } : {}),
      autoSubmit: turnModeRef.current !== 'push_to_talk',
      getMode: () => (relaxedRef.current ? 'relaxed' : 'normal'),
      isHeld: () => heldRef.current,
      onInterim: (txt) => { answerRef.current = txt },
      onSpeechActivity: markSpeechActivity,
      onSilenceCountdown: (remaining, total) => {
        countdownStore.set(remaining == null ? null : { remaining, total })
      },
    })
    countdownStore.set(null)
    if (result?.reason === 'unsupported') {
      // Keep the interview going in Type mode, and say why + how to recover.
      setTypingAnswer(true)
      setVoiceProblem(describeVoiceFailure({ reason: 'unsupported' }))
      return
    }
    if (result?.error_code === 'stt_unavailable' || (result?.reason === 'error' && !result?.transcript)) {
      setTypingAnswer(true)
      setVoiceProblem(describeVoiceFailure(result))
      return
    }
    const text = (result?.transcript || result?.filtered_text || '').trim()
    // If the skip-silence timer (or a manual skip / barge-in) already resolved
    // this turn, awaitingAnswerRef is false — don't submit again even if late
    // STT text arrives. Closes the double-submit race.
    if (!awaitingAnswerRef.current) {
      setAnswer('')
      return
    }
    // Barge-in that turned out to be a cough, noise, or an "mm-hm / go on":
    // the interviewer picks up where it was cut off instead of dropping the question.
    if (bargedInRef.current && decideAfterBargeIn({ text, remainingChunks: lastBargeRemainingRef.current }) === 'resume') {
      bargedInRef.current = false
      setAnswer('')
      const r = await resumeSpeechRef.current?.()
      if (r?.status === 'completed' && awaitingAnswerRef.current && !isListeningRef.current
          && turnModeRef.current !== 'push_to_talk') {
        voiceAnswerRef.current?.()
      }
      return
    }
    if (text) {
      // Consume the barge flag BEFORE awaiting: submitAnswer resolves only after the
      // interviewer's whole reply has been spoken, and a barge-in during that reply
      // sets the flag again. Clearing it after the await (as before) erased it, so the
      // resume-vs-answer decision for the interruption never saw it.
      const wasBarge = bargedInRef.current
      bargedInRef.current = false
      const clarity = assessTranscriptClarity(text, result)
      if (clarity === 'unclear' && !openedAsQuestion) {
        await submitAnswer(text, {
          audioUnclear: true,
          transcriptionConfidence: result?.confidence ?? null,
          bargeIn: wasBarge,
        })
        return
      }
      const asQuestion = openedAsQuestion || looksLikeQuestion(text)
      await submitAnswer(text, { asQuestion, bargeIn: wasBarge })
    } else if (result?.reason === 'silence' || result?.reason === 'manual') {
      // The mic reopens by itself; say why, so the candidate repeats the answer.
      if (result.had_speech) toast('I did not catch that. Please say it again.', { icon: '🎤' })
      setAnswer('')
    } else {
      // Recognizer ended with nothing captured (e.g. the candidate clicked Done
      // before speaking). Don't submit an empty answer here — leave the
      // skip-silence timer running so a truly idle turn still advances the round.
      setAnswer('')
    }
  }
  voiceAnswerRef.current = voiceAnswer

  // WS5 — explicit "Ask a question" / "Repeat that" control. Arms ask-mode and
  // opens the mic; the captured utterance is sent with input_type:'question'.
  // For "Repeat that" we can submit immediately without waiting for speech.
  const askQuestion = (prefill) => {
    if (observerMode) return
    cancelSpeech()
    if (prefill) {
      // One-tap "Repeat that" — no need to speak; ask the engine to repeat.
      stopListening()
      awaitingAnswerRef.current = true
      submitAnswer(prefill, { asQuestion: true })
      return
    }
    askModeRef.current = true
    setAskMode(true)
    if (isListening) {
      // Already capturing — just let the in-flight turn finalize as a question.
      return
    }
    voiceAnswer()
  }

  // Push-to-talk: hold Space (or the Talk button) to speak, release to send.
  const pttStart = () => {
    if (observerMode || turnModeRef.current !== 'push_to_talk' || pttHeldRef.current) return
    pttHeldRef.current = true
    setPttActive(true)
    unlockSpeech({ soft: true })
    if (!isListeningRef.current) {
      awaitingAnswerRef.current = true
      voiceAnswerRef.current?.()
    }
  }
  const pttEnd = () => {
    if (!pttHeldRef.current) return
    pttHeldRef.current = false
    setPttActive(false)
    stopListening()
  }
  const changeTurnMode = (mode) => {
    setTurnMode(mode)
    try { localStorage.setItem(TURN_MODE_KEY, mode) } catch { /* private mode */ }
    if (mode === 'push_to_talk' && isListeningRef.current && !pttHeldRef.current) stopListening()
    // Back to hands-free while it is the candidate's turn: reopen the mic.
    if (mode === 'hands_free' && awaitingAnswerRef.current) setTimeout(() => voiceAnswerRef.current?.(), 0)
  }
  const pttRef = useRef({ start: pttStart, end: pttEnd })
  pttRef.current = { start: pttStart, end: pttEnd }
  useEffect(() => {
    if (!started || observerMode || turnMode !== 'push_to_talk') return undefined
    const typing = (el) => el instanceof HTMLElement
      && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.closest?.('.cm-editor'))
    const down = (e) => {
      if (e.code !== 'Space' || e.repeat || typing(e.target)) return
      // Space is the talk key everywhere except while editing text or inside the settings
      // dialog (a focused button must not swallow it and fire its own click instead).
      if (e.target instanceof HTMLElement && e.target.closest('[role=dialog]')) return
      e.preventDefault()
      pttRef.current.start()
    }
    const up = (e) => { if (e.code === 'Space') pttRef.current.end() }
    const blur = () => pttRef.current.end()
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    window.addEventListener('blur', blur)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
      window.removeEventListener('blur', blur)
    }
  }, [started, observerMode, turnMode])

  // A microphone that disappears mid-interview (unplugged, revoked) must say so
  // and keep the interview going in Type mode instead of silently going deaf.
  useEffect(() => {
    const track = mediaStream?.getAudioTracks?.()[0]
    if (!track || !started || observerMode) return undefined
    const onEnded = () => {
      stopListening()
      setMicOn(false)
      setTypingAnswer(true)
      setVoiceProblem(describeVoiceFailure({ reason: 'track_ended' }))
    }
    track.addEventListener('ended', onEnded)
    return () => track.removeEventListener('ended', onEnded)
  }, [mediaStream, started, observerMode]) // eslint-disable-line react-hooks/exhaustive-deps

  // Begin the candidate's turn. Hands-free opens the mic; push-to-talk and Type
  // mode wait for the candidate but still run the silence ladder.
  const openTurn = () => {
    if (turnModeRef.current === 'push_to_talk' || typingAnswerRef.current) armSilenceSkip()
    else voiceAnswer()
  }

  // Speak a bot line, then automatically open the mic for the candidate's reply.
  // This is the heart of the hands-free voice loop.
  const speakThenListen = async (text, {
    autoListen = true, voiceId, thinking = true, thinkingDelayMs, chunks = null, leadMs = 0,
  } = {}) => {
    setProcessing(false)
    if (!text) {
      if (autoListen && !observerMode && !practicalMode && !isListeningRef.current) openTurn()
      return
    }
    bargedInRef.current = false
    lastBargeRemainingRef.current = 0
    const sp = speechProfileRef.current
    if (thinking) {
      // Server already includes ±15% jitter (P2.R1). Only add client jitter when
      // the API omitted thinking_delay_ms (older payloads / start-round).
      //
      // Floor is 300ms to match timing._MIN_MS. The old 500ms floor here would
      // silently re-inflate any value the server had already shortened to
      // absorb slow scoring, so the backend's latency work never reached the
      // candidate. Keep the two floors in sync.
      let delay
      if (thinkingDelayMs != null && Number.isFinite(Number(thinkingDelayMs))) {
        delay = Math.max(300, Number(thinkingDelayMs))
      } else {
        const base = sp?.thinking_base_ms ?? 600
        delay = Math.max(300, base + 120 + Math.random() * 200)
      }
      setIsThinking(true)
      // Caption stays empty while "writing notes" (the tile shows that state);
      // a fake 'is typing' line made the call feel like a chat bot.
      setAiCaption('')
      await new Promise(r => setTimeout(r, delay))
      setIsThinking(false)
    }
    setAiCaption(text)
    // Interviewer muted — skip TTS entirely, but keep the loop human: show the
    // caption, give the candidate a beat to read it, then open the mic.
    if (interviewerMutedRef.current || noTtsRef.current) {
      await new Promise(r => setTimeout(r, Math.min(4000, 900 + text.length * 28)))
      if (autoListen && !observerMode && !isListeningRef.current && !bargedInRef.current) {
        openTurn()
      }
      return
    }
    const speechOpts = sp ? {
      rate: sp.rate,
      pitch: sp.pitch,
      pauseQuestionMs: sp.pause_question_ms,
      pausePeriodMs: sp.pause_period_ms,
    } : {}
    // Soft re-prime — silent SpeechSynthesis primes race with the real line.
    unlockSpeech({ soft: true })
    resumeSpeechSynthesis()
    const vid = voiceId ?? round?.persona_voice_id
    const { spoken, status } = await speak(text, vid, {
      ...speechOpts, chunks, pauseMsBefore: leadMs,
    }) || {}
    // Cut off (barge-in, mute, skip, a newer line) — whoever cancelled owns what
    // happens next; do not open the mic or flag a playback failure.
    if (status === 'cancelled') return
    // The mic was open, so the echo guard held the line back. The caption is on
    // screen; nothing is wrong with the audio device.
    if (status === 'mic_busy') return
    if (spoken === false) {
      pendingHearVoiceRef.current = vid
      setPendingHearText(text)
      if (!voiceUnavailableToastRef.current) {
        voiceUnavailableToastRef.current = true
        toast('Tap “Hear interviewer” if you do not hear audio.', { icon: '🔊', duration: 5000 })
      }
      // Do NOT open the mic until the candidate hears the question — otherwise
      // the loop looks broken (silence + immediate listen) and feels like a refresh.
      return
    }
    setPendingHearText(null)
    if (autoListen && !observerMode && !bargedInRef.current) {
      // Let the speaker's tail die away before the mic opens (echo guard).
      await new Promise((r) => setTimeout(r, POST_SPEECH_SETTLE_MS))
      if (isListeningRef.current || bargedInRef.current) return
      openTurn()
    }
  }
  speakThenListenRef.current = speakThenListen

  // Candidate: sync admin/host messages (founder join, manual questions, AI resume).
  useEffect(() => {
    if (!started || observerMode || !roundId) return
    let active = true
    const controller = new AbortController()
    const syncHost = async () => {
      try {
        const data = await interviewsApi.getRound(roundId, { silent: true, signal: controller.signal })
        if (!active) return
        const hs = data.host_state || null
        setHostState((prev) => {
          const a = JSON.stringify(prev ?? null)
          const b = JSON.stringify(hs ?? null)
          return a === b ? prev : hs
        })
        const incoming = data.messages || []
        setMessages(prev => {
          const ids = new Set(prev.map(m => m.id))
          const added = incoming.filter(m => !ids.has(m.id))
          return added.length ? [...prev, ...added] : prev
        })
        for (const m of incoming) {
          if (!active) return
          if (!m?.id || processedHostMsgRef.current.has(m.id)) continue
          const meta = m.metadata || {}
          const isAdminLine = meta.admin_host
          const isNewQuestion = m.message_type === 'question' && m.role === 'interviewer'
          const isWelcome = meta.event === 'admin_welcome'
          const isHandoff = meta.event === 'ai_resume'
          if (!isWelcome && !isHandoff && !(isNewQuestion && m.content)) continue
          // During Join bootstrap, do not cancel/re-speak — beginInterview owns TTS.
          // Leave IDs unmarked so a real host question after bootstrap still fires.
          if (bootstrapVoiceRef.current) continue
          processedHostMsgRef.current.add(m.id)
          if (isWelcome && m.content) {
            cancelSpeechRef.current()
            setAiCaption((prev) => (prev === m.content ? prev : m.content))
            await speakRef.current(m.content, personaVoiceIdRef.current)
          } else if (isHandoff && m.content) {
            cancelSpeechRef.current()
            setAiCaption((prev) => (prev === m.content ? prev : m.content))
            await speakThenListenRef.current?.(m.content, { autoListen: false, voiceId: personaVoiceIdRef.current })
          } else if (isNewQuestion && m.content) {
            cancelSpeechRef.current()
            const hostLabel = hs?.display_name || meta.asked_by || 'Guest interviewer'
            if (isAdminLine) setPersonaTitle(hostLabel)
            const caption = isAdminLine ? `${hostLabel}: ${m.content}` : m.content
            setAiCaption((prev) => (prev === caption ? prev : caption))
            awaitingAnswerRef.current = true
            await speakThenListenRef.current?.(m.content, {
              autoListen: !practicalModeRef.current,
              voiceId: personaVoiceIdRef.current,
            })
          }
        }
      } catch {
        /* polling best-effort / aborted */
      }
    }
    syncHost()
    const iv = setInterval(syncHost, 3000)
    return () => {
      active = false
      controller.abort()
      clearInterval(iv)
    }
    // Deps are intentionally minimal: the poll interval is created ONCE per
    // interview and reads the latest practicalMode / persona voice from refs, so
    // it never tears down + double-fires mid-interview (the "refresh" symptom).
  }, [started, observerMode, roundId])

  // Toggle interviewer TTS. When muting mid-sentence, cut the current utterance.
  const toggleInterviewerMute = () => {
    setInterviewerMuted((prev) => {
      const next = !prev
      interviewerMutedRef.current = next
      if (next) cancelSpeechRef.current()
      toast(next ? 'Interviewer muted — captions still show' : 'Interviewer voice on', {
        icon: next ? '🔇' : '🔊',
      })
      return next
    })
  }

  // ---- silence ladder --------------------------------------------------
  // While a question is open: after ~14 s of silence show one gentle nudge, at
  // ~28 s offer to repeat / rephrase / move on, and only at ~90 s move on so the
  // fixed round time still covers the plan (it used to skip silently at 45 s).
  // "I'm still thinking" freezes the ladder. Visual only: speaking a nudge would
  // talk into the open mic.
  const markSpeechActivity = () => {
    lastSpeechAtRef.current = Date.now()
    if (silenceLadderRef.current.nudged || silenceLadderRef.current.offered) setSilencePrompt('none')
  }

  const clearSilenceTimer = () => {
    if (silenceTimerRef.current) {
      clearTimeout(silenceTimerRef.current)
      silenceTimerRef.current = null
    }
    if (silenceTickRef.current) {
      clearInterval(silenceTickRef.current)
      silenceTickRef.current = null
    }
    setSilencePrompt('none')
  }

  const releaseHold = () => {
    if (heldTimerRef.current) { clearTimeout(heldTimerRef.current); heldTimerRef.current = null }
    heldRef.current = false
    setHeld(false)
    lastSpeechAtRef.current = Date.now()
  }

  const holdTurn = () => {
    heldRef.current = true
    setHeld(true)
    setSilencePrompt('none')
    if (heldTimerRef.current) clearTimeout(heldTimerRef.current)
    heldTimerRef.current = setTimeout(releaseHold, HOLD_MAX_MS)
  }

  const armSilenceSkip = () => {
    if (silenceTickRef.current) return   // already running for this open question
    if (!awaitingAnswerRef.current) silenceLadderRef.current = { nudged: false, offered: false }
    awaitingAnswerRef.current = true
    lastSpeechAtRef.current = Date.now()
    setSilencePrompt('none')
    silenceTickRef.current = setInterval(() => {
      if (!awaitingAnswerRef.current) return
      // Silence only counts while it is the candidate's turn.
      if (isSpeakingRef.current) { lastSpeechAtRef.current = Date.now(); return }
      if ((answerRef.current || '').trim()) lastSpeechAtRef.current = Date.now() // mid-answer
      const step = nextSilenceStep(
        Date.now() - lastSpeechAtRef.current, silenceLadderRef.current, { held: heldRef.current },
      )
      if (step === 'nudge') {
        silenceLadderRef.current = { ...silenceLadderRef.current, nudged: true }
        setSilencePrompt('nudge')
      } else if (step === 'offer') {
        silenceLadderRef.current = { ...silenceLadderRef.current, offered: true }
        setSilencePrompt('offer')
      } else if (step === 'skip') {
        clearSilenceTimer()
        stopListening()
        toast('No response — moving on', { icon: '⏭️' })
        submitAnswer('', { forceAdvance: true })
      }
    }, 1000)
  }

  const nextQuestion = () => {
    if (observerMode) return
    clearSilenceTimer()
    stopListening()
    cancelSpeech()
    toast('Moving to next question', { icon: '⏭️' })
    submitAnswer('', { forceAdvance: true })
  }

  // In-room voice switch: persist the choice (handled by the hook) and give a
  // short spoken preview so the candidate hears the new voice immediately.
  const changeVoice = (voiceURI) => {
    cancelSpeech()
    selectVoice(voiceURI)
    // Preview only when idle so we don't talk over an open question/answer.
    if (!isListeningRef.current && !awaitingAnswerRef.current) {
      // speak() reads the latest selection via a ref, so the preview already
      // uses the just-picked voice.
      setTimeout(() => speak("Okay, I'll use this voice from now on.", round?.persona_voice_id), 0)
    }
  }

  // Keep the barge-in action pointing at the latest closure. When the VAD
  // detects the candidate talking over the bot, stop the bot and start
  // capturing their answer immediately.
  useEffect(() => {
    bargeInHandlerRef.current = () => {
      // Remember how much of the reply was left, then stop the interviewer NOW.
      // Playback is cut within the detector's ~170 ms confirm window; STT opens
      // right after (the old 450 ms wait is unnecessary once audio is stopped,
      // and it dropped the candidate's first words).
      lastBargeRemainingRef.current = remainingSpeechRef.current?.() ?? 0
      cancelSpeechRef.current()
      setTimeout(() => {
        if (!isListeningRef.current) {
          voiceAnswerRef.current?.()
        }
      }, 60)
    }
  })

  useEffect(() => {
    if (!started || !practicalMode || practicalLab?.session_id || labLoading) return
    startPracticalLabInline().catch(() => {})
  }, [started, practicalMode, practicalLab?.session_id, labLoading]) // eslint-disable-line react-hooks/exhaustive-deps

  // Hands-free loop: when the interview is live and idle, keep the mic open so
  // the candidate never needs a Send button — speak, pause, auto-submit.
  useEffect(() => {
    if (!started || preflight || observerMode || practicalMode || typingAnswer) return
    if (turnMode === 'push_to_talk' || processing) return
    if (isSpeaking || isListening || isTranscribing) return
    if (!awaitingAnswerRef.current || !micOn) return
    const t = setTimeout(() => {
      if (!isSpeakingRef.current && !isListeningRef.current && awaitingAnswerRef.current) {
        voiceAnswerRef.current?.()
      }
    }, 400)
    return () => clearTimeout(t)
    // voiceAnswer is called via voiceAnswerRef (always latest), so it is
    // deliberately not a dependency — listing it would re-arm this timer every
    // render and fight the hands-free loop.
  }, [started, preflight, observerMode, practicalMode, typingAnswer, isSpeaking, isListening, isTranscribing, micOn, turnMode, processing])

  // P2.R2 — while candidate is mid-answer (sustained interim STT), inject a soft
  // greyed backchannel line so the call feels attended, not silent.
  useEffect(() => {
    if (!started || preflight || observerMode || practicalMode || typingAnswer) {
      backchannelStateRef.current = pickBackchannel(backchannelStateRef.current, {
        speechActive: false,
      }).state
      return undefined
    }
    if (!isListening) {
      backchannelStateRef.current = pickBackchannel(backchannelStateRef.current, {
        speechActive: false,
      }).state
      return undefined
    }
    // Reads the interim store inside the tick instead of depending on interim
    // text, so this effect is not torn down and rebuilt on every recognised word.
    const tick = () => {
      const speechActive = interimStore.get().trim().length >= 8
      const { cue, state } = pickBackchannel(backchannelStateRef.current, { speechActive })
      backchannelStateRef.current = state
      if (!cue) return
      backchannelIdRef.current += 1
      const id = `bc-${backchannelIdRef.current}`
      setMessages((prev) => [
        ...prev,
        {
          id,
          role: 'interviewer',
          content: cue,
          message_type: 'backchannel',
          metadata: { backchannel: true },
        },
      ])
      // Visual-only backchannel — speaking over the live mic pollutes Web Speech
      // STT and causes "unable to hear you" / unclear-audio loops.
    }
    const id = setInterval(tick, 1200)
    tick()
    return () => clearInterval(id)
  }, [started, preflight, observerMode, practicalMode, typingAnswer, isListening, interimStore])

  const startRecording = (stream) => {
    if (!stream || !window.MediaRecorder) return
    try {
      const mimeType = ['video/webm;codecs=vp9,opus', 'video/webm;codecs=vp8,opus', 'video/webm', 'audio/webm'].find(
        t => MediaRecorder.isTypeSupported(t)
      )
      if (!mimeType) return
      recChunksRef.current = []
      const rec = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 500_000 })
      rec.ondataavailable = e => { if (e.data?.size > 0) recChunksRef.current.push(e.data) }
      rec.onstop = () => {
        if (recChunksRef.current.length > 0) setRecordingReady(true)
      }
      rec.start(5000) // collect in 5-second chunks
      recorderRef.current = rec
    } catch { /* MediaRecorder not supported — silently skip */ }
  }

  const stopRecording = () => {
    try { recorderRef.current?.stop() } catch { /* ignore */ }
  }

  const downloadRecording = () => {
    const chunks = recChunksRef.current
    if (!chunks.length) return
    const blob = new Blob(chunks, { type: chunks[0].type || 'video/webm' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `interview-${roundId}-recording.webm`
    a.click()
    URL.revokeObjectURL(url)
  }

  const endInterview = async (opts = {}) => {
    const { goNextRound = false } = opts
    clearSilenceTimer()
    awaitingAnswerRef.current = false
    stopListening()
    cancelSpeech()
    stopRecording()
    stopMediaStream(streamRef.current)
    streamRef.current = null
    setMediaStream(null)
    try {
      const res = await interviewsApi.endRound(roundId)
      if (res.closing_remark) {
        setIsThinking(false)
        setAiCaption(res.closing_remark)
        const sp = speechProfileRef.current
        await speak(res.closing_remark, round?.persona_voice_id, sp ? {
          rate: sp.rate, pitch: sp.pitch,
          pauseQuestionMs: sp.pause_question_ms,
          pausePeriodMs: sp.pause_period_ms,
        } : {})
      }
      if (goNextRound && res.next_round?.id) {
        toast.success('Moving to the next interview round')
        navigate(`/interviews/room/${res.next_round.id}`)
        return
      }
      toast.success(res.passed ? 'Round passed!' : 'Round complete — see report')
      navigate(`/interviews/round/${roundId}/report`, { state: { report: res.report } })
    } catch {
      navigate(`/interviews/campaign/${round?.campaign_id || ''}`)
    }
  }

  timeUpHandlerRef.current = () => {
    toast('Time is up — wrapping up your round', { icon: '⏱️' })
    endInterview()
  }

  const finishAndNextRound = async () => {
    if (observerMode) return
    if (!await confirm({ message: 'End this round and go to the next one in your campaign?', confirmLabel: 'End & next' })) return
    endInterview({ goNextRound: true })
  }

  const extend = async () => {
    try {
      const data = await interviewsApi.extendRound(roundId, 10)
      setRound(data)
      toast.success('+10 minutes for Q&A')
    } catch {
      toast.error('Extension not available')
    }
  }

  const launchPracticalLab = async () => {
    if (practicalLab?.lab_url) {
      window.open(practicalLab.lab_url, '_blank', 'noopener,noreferrer')
      return
    }
    setLabLoading(true)
    try {
      const lab = await interviewsApi.startPracticalLab(roundId)
      if (lab.error) {
        toast.error(lab.error)
        return
      }
      setPracticalLab(lab)
      toast.success('Lab environment ready')
      window.open(lab.lab_url, '_blank', 'noopener,noreferrer')
    } catch (e) {
      toast.error(e.response?.data?.error || 'Could not start lab')
    } finally {
      setLabLoading(false)
    }
  }

  // Validate an inline practical command/code answer. The backend grades it with
  // the same free engines the labs use and returns { validated, feedback }. We
  // surface the verdict in the live transcript as the interviewer's response so
  // the candidate sees real feedback; on a pass, their next answer is scored with
  // the practical credit automatically (the backend stamps the round).
  const validatePracticalAnswer = async (answer) => {
    try {
      const res = await interviewsApi.validatePractical(roundId, answer)
      if (res?.error) {
        toast.error(res.error)
        return res
      }
      if (res?.feedback) {
      setMessages((m) => [
        ...m,
        {
          id: `practical-cmd-${Date.now()}`,
          role: 'candidate',
          message_type: 'command',
          content: answer,
        },
        {
          id: `practical-fb-${Date.now() + 1}`,
          role: 'interviewer',
          message_type: 'practical_feedback',
          content: res.feedback,
        },
      ])
      // Speak the feedback so the loop stays conversational (browser TTS, free).
      speakThenListen(res.feedback, { autoListen: false })
      }
      return res
    } catch (e) {
      toast.error(e.response?.data?.error || 'Could not validate practical answer')
      throw e
    }
  }

  const isPracticalMessage = (m) => {
    if (!m) return false
    if (m.message_type === 'practical') return true
    const k = m.metadata?.kind
    if (k === 'live_coding' || k === 'live_coding_followup') return true
    return Boolean(m.practical_config?.kind)
  }

  const activePracticalConfig = practicalMode
    ? [...messages].reverse().find(isPracticalMessage)?.practical_config || null
    : null

  const startPracticalLabInline = async () => {
    try {
      const lab = await interviewsApi.startPracticalLab(roundId)
      if (lab?.error) {
        toast.error(lab.error)
        return lab
      }
      if (lab?.inline_only) return lab
      setPracticalLab(lab)
      return lab
    } catch (e) {
      toast.error(e.response?.data?.error || 'Could not start practical lab')
      throw e
    }
  }

  if (!round) return <p className="text-surface-500 p-8">Loading room…</p>

  const phase = derivePhase({
    processing, thinking: isThinking, speaking: isSpeaking, listening: isListening,
    transcribing: isTranscribing, candidateSpeaking, held,
  })
  const planSecondsLeft = timeBudgetRemainingSeconds(turnMeta.timeBudget)

  if (observerMode) {
    const aiOn = hostState?.ai_enabled !== false
    return (
      <div className="h-[calc(100vh-4rem)] flex flex-col bg-surface-950">
        <header className="px-4 py-3 border-b border-surface-800 bg-amber-500/10 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-amber-300 font-medium">
              Live host — {round.title}
            </p>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={toggleHostMic}
                disabled={mediaLoading}
                className={`text-xs px-2 py-1 rounded-lg border inline-flex items-center gap-1 min-h-[44px] ${
                  micOn ? 'border-emerald-500/40 text-emerald-300' : 'border-surface-700 text-surface-400'
                }`}
                title="Microphone"
                aria-label={micOn ? 'Mute microphone' : 'Unmute microphone'}
                aria-pressed={micOn}
              >
                {micOn ? <Mic size={12} /> : <MicOff size={12} />}
                Mic
              </button>
              <button
                type="button"
                onClick={toggleHostCamera}
                disabled={mediaLoading}
                className={`text-xs px-2 py-1 rounded-lg border inline-flex items-center gap-1 min-h-[44px] ${
                  cameraOn ? 'border-emerald-500/40 text-emerald-300' : 'border-surface-700 text-surface-400'
                }`}
                title="Camera (optional)"
                aria-label={cameraOn ? 'Turn camera off' : 'Turn camera on'}
                aria-pressed={cameraOn}
              >
                {cameraOn ? <Video size={12} /> : <VideoOff size={12} />}
                Cam
              </button>
              {!micOn && !cameraOn && (
                <button
                  type="button"
                  onClick={() => acquireMedia('both')}
                  disabled={mediaLoading}
                  className="btn-primary text-[10px] py-1 px-2"
                >
                  Allow mic & camera
                </button>
              )}
            </div>
          </div>
          {mediaError && (
            <p className="text-[10px] text-amber-200 bg-amber-500/10 rounded px-2 py-1">{mediaError}</p>
          )}
          {!observerJoined ? (
            <button
              type="button"
              disabled={hostBusy || !micOn}
              onClick={joinAsHost}
              className="btn-primary text-xs py-1.5 px-3 disabled:opacity-50"
            >
              Join session & welcome candidate
            </button>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300">
                Hosting as {hostState?.display_name || 'Founder'}
              </span>
              <span className={`text-[10px] px-2 py-0.5 rounded-full ${aiOn ? 'bg-indigo-500/20 text-indigo-300' : 'bg-surface-700 text-surface-400'}`}>
                AI {aiOn ? 'on' : 'paused'}
              </span>
              <button
                type="button"
                disabled={hostBusy}
                onClick={() => toggleHostAi(!aiOn)}
                className="btn-secondary text-[10px] py-1 px-2"
              >
                {aiOn ? 'Pause AI — I will ask' : 'Hand back to AI'}
              </button>
            </div>
          )}
          {!micOn && (
            <p className="text-[10px] text-surface-400">
              Allow microphone access to join and ask questions by voice (same as the candidate flow).
            </p>
          )}
        </header>
        {cameraOn && mediaStream && (
          <div className="px-4 pt-3">
            <div className="aspect-video max-h-36 rounded-lg overflow-hidden border border-surface-800">
              <InterviewVideoPreview
                stream={mediaStream}
                cameraOn={cameraOn}
                backgroundId="none"
                className="w-full h-full"
                mirror
              />
            </div>
          </div>
        )}
        <div className="flex-1 overflow-y-auto p-4 space-y-3 min-h-0">
          {messages.map(m => (
            <div
              key={m.id}
              className={`text-xs rounded-lg p-2 border ${
                m.message_type === 'backchannel' || m.metadata?.backchannel
                  ? 'bg-transparent border-transparent text-surface-500 italic ml-2 py-0.5'
                  : m.role === 'interviewer'
                  ? 'bg-indigo-500/10 border-indigo-500/20 text-indigo-100'
                  : m.role === 'candidate'
                    ? 'bg-surface-900 border-surface-800 text-surface-200 ml-6'
                    : 'bg-amber-500/10 border-amber-500/20 text-amber-200 text-center'
              }`}
            >
              {!(m.message_type === 'backchannel' || m.metadata?.backchannel) && (
              <span className="text-[10px] uppercase opacity-60">
                {m.metadata?.admin_host ? (m.metadata?.asked_by || 'host') : m.role}
              </span>
              )}
              <p className={`mt-0.5 whitespace-pre-wrap ${m.message_type === 'backchannel' || m.metadata?.backchannel ? 'text-[11px] opacity-70' : ''}`}>{m.content}</p>
              {m.score != null && (
                <p className="text-[10px] text-surface-500 mt-1">
                  Score: {Math.round(m.score)}
                  {m.metadata?.admin_rated && m.metadata?.admin_rater && (
                    <span className="text-amber-400 ml-1">· rated by {m.metadata.admin_rater}</span>
                  )}
                </p>
              )}
            </div>
          ))}
        </div>
        {observerJoined && rateTarget && (
          <div className="px-4 py-3 border-t border-indigo-500/30 bg-indigo-500/5 space-y-2">
            <div className="flex items-center gap-1.5 text-xs text-indigo-200 font-medium">
              <Star size={13} className="text-amber-400" />
              Rate latest answer — same scoring model as AI
            </div>
            {rateTarget.question_preview && (
              <p className="text-[10px] text-surface-500 line-clamp-2">
                Q: {rateTarget.question_preview}
              </p>
            )}
            <p className="text-xs text-surface-300 bg-surface-950/60 rounded-lg px-2 py-1.5 line-clamp-3">
              {rateTarget.answer_preview}
            </p>
            {rateTarget.ai_suggestion && (
              <p className="text-[10px] text-indigo-300">
                AI suggests{' '}
                <span className="font-semibold">{Math.round(rateTarget.ai_suggestion.score || 0)}/100</span>
                {' '}({rateTarget.ai_suggestion.quality || 'adequate'})
                {rateTarget.ai_suggestion.feedback && (
                  <span className="text-surface-400"> — {rateTarget.ai_suggestion.feedback.slice(0, 120)}</span>
                )}
              </p>
            )}
            <textarea
              value={hostFeedback}
              onChange={e => setHostFeedback(e.target.value)}
              rows={2}
              placeholder="Optional feedback to candidate (defaults to AI wording)"
              className="w-full text-xs rounded-lg bg-surface-950 border border-surface-700 px-2 py-1.5 text-white"
            />
            <div className="flex flex-wrap gap-1.5">
              <button
                type="button"
                disabled={hostBusy}
                onClick={() => submitAdminRating({ quality: 'strong', useAi: false })}
                className="text-[10px] py-1.5 px-2.5 rounded-lg bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
              >
                Strong
              </button>
              <button
                type="button"
                disabled={hostBusy}
                onClick={() => submitAdminRating({ quality: 'adequate', useAi: false })}
                className="text-[10px] py-1.5 px-2.5 rounded-lg bg-indigo-500/20 text-indigo-300 border border-indigo-500/30"
              >
                Adequate
              </button>
              <button
                type="button"
                disabled={hostBusy}
                onClick={() => submitAdminRating({ quality: 'brief', useAi: false })}
                className="text-[10px] py-1.5 px-2.5 rounded-lg bg-surface-700/50 text-surface-300 border border-surface-600"
              >
                Brief
              </button>
              <button
                type="button"
                disabled={hostBusy}
                onClick={() => submitAdminRating({ quality: 'weak', useAi: false })}
                className="text-[10px] py-1.5 px-2.5 rounded-lg bg-red-500/15 text-red-300 border border-red-500/25"
              >
                Weak
              </button>
              <button
                type="button"
                disabled={hostBusy}
                onClick={() => submitAdminRating({ useAi: true })}
                className="text-[10px] py-1.5 px-2.5 rounded-lg btn-primary"
              >
                Accept AI score
              </button>
            </div>
          </div>
        )}
        {observerJoined && (
          <div className="p-4 border-t border-surface-800 space-y-2 bg-surface-900/80">
            {isListening && (
              <p className="text-[10px] text-emerald-400 flex items-center gap-1">
                <Mic size={11} className="animate-pulse" /> Listening… <InterimLine store={interimStore} />
              </p>
            )}
            <textarea
              value={adminQuestion}
              onChange={e => setAdminQuestion(e.target.value)}
              rows={2}
              placeholder="Type a question — or tap the mic and speak"
              className="w-full text-sm rounded-lg bg-surface-950 border border-surface-700 px-3 py-2 text-white"
            />
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={hostBusy || !micOn}
                onClick={adminVoiceAsk}
                className={`text-xs py-2 px-4 inline-flex items-center gap-1.5 ${
                  isListening ? 'btn-secondary ring-2 ring-emerald-500/50' : 'btn-primary'
                }`}
              >
                {isListening ? <Loader2 size={14} className="animate-spin" /> : <Mic size={14} />}
                {isListening ? 'Done speaking' : 'Ask by voice'}
              </button>
              <button
                type="button"
                disabled={hostBusy || !adminQuestion.trim()}
                onClick={() => sendAdminQuestion()}
                className="btn-secondary text-xs py-2 px-4"
              >
                Send typed question
              </button>
            </div>
            {aiOn && (
              <p className="text-[10px] text-surface-500">Your question pauses the AI until you hand back control.</p>
            )}
          </div>
        )}
      </div>
    )
  }

  if (preflight) {
    return (
      <>
      <div className="max-w-lg mx-auto p-8 space-y-6 animate-fade-in">
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => exitToList(round.campaign_id ? `/interviews/campaign/${round.campaign_id}` : '/interviews')}
            className="text-xs text-surface-500 hover:text-white inline-flex items-center gap-1"
          >
            <ArrowLeft size={14} /> Back
          </button>
          <button type="button" onClick={cancelInterview} className="text-xs text-red-400 hover:text-red-300 inline-flex items-center gap-1">
            <X size={14} /> Cancel
          </button>
        </div>
        <PageHeader
          eyebrow="AI Interview Studio"
          title={isResume ? 'Reconnect to your interview' : 'Pre-interview check'}
          subtitle={`${round.title} with ${round.persona_name}`}
        />
        {isResume && (
          <div className="rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-3 py-2 text-xs text-indigo-100 space-y-2" role="status">
            <p>
              <strong>This round is still running.</strong> Your clock never stopped and nothing you
              already answered was lost — re-enable camera and mic to rejoin where you left off.
            </p>
            {replayMessages.length > 0 && (
              <details className="text-indigo-200/90">
                <summary className="cursor-pointer select-none">
                  Show what was said so far ({replayMessages.length})
                </summary>
                <div className="mt-2 max-h-48 overflow-y-auto space-y-1.5 pr-1">
                  {replayMessages.map(m => (
                    <p key={m.id} className="leading-snug">
                      <span className="text-indigo-400 font-medium">
                        {m.role === 'candidate' ? 'You' : round.persona_name}:
                      </span>{' '}
                      <span className="text-surface-300">{m.content}</span>
                    </p>
                  ))}
                </div>
              </details>
            )}
          </div>
        )}
        {round.is_sample && (
          <p className="text-xs text-cyan-400 font-medium -mt-4">Sample interview — {round.duration_minutes} minutes</p>
        )}
        {!speechSupported && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-100" role="status">
            <strong>Voice input unavailable</strong>{' '}
            {!sttLanguageOk
              ? '— voice answers on this computer are English only. Choose English, or type your answers.'
              : IS_DESKTOP
                ? '— the speech recognition engine is missing or has not loaded. Type mode is on; reinstalling the app restores voice.'
                : '— Firefox, Safari, and some mobile browsers do not support live speech recognition. Type mode is enabled automatically; you can still read the interviewer captions.'}
          </div>
        )}
        {speechSupported && !ttsSupported && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-100" role="status">
            <strong>Interviewer audio unavailable</strong> — {IS_DESKTOP ? 'no speech voices are installed on this computer.' : 'your browser cannot play synthesized speech.'}
            Questions appear as on-screen captions; answer with the mic or Type mode.
          </div>
        )}
        <ul className="text-xs text-surface-400 space-y-2 list-disc pl-4">
          <li>This is a spoken interview: listen to the question, then answer out loud. A short pause ends your answer. Typing is there as a fallback.</li>
          <li>Quiet room, headphones recommended</li>
          <li>Microphone and camera must stay on</li>
          <li>5-minute grace if either is disabled — then session ends</li>
          <li>
            Round duration: {round.duration_minutes} minutes
            {!round.is_sample && ' (+10 optional extension)'}
          </li>
          {round.is_sample && (
            <li>This is a short preview round</li>
          )}
          <li>Transcripts are stored for feedback; video is not recorded</li>
          <li>We may ask for fullscreen; tab switches and paste-into-answer are noted on your report (not blocked)</li>
        </ul>
        <label className="flex items-start gap-2 text-xs text-surface-400 cursor-pointer">
          <input
            type="checkbox"
            checked={consentAccepted}
            onChange={e => setConsentAccepted(e.target.checked)}
            className="mt-0.5 rounded"
          />
          <span>
            I agree to camera/mic use and local transcript processing for AI Interview Studio.
          </span>
        </label>
        <label className="flex flex-col gap-1 text-xs text-surface-400">
          <span className="font-medium text-surface-300">Interview language</span>
          <select
            value={interviewLanguage}
            onChange={async (e) => {
              const next = e.target.value
              setInterviewLanguage(next)
              try {
                const updated = await interviewsApi.setRoundLanguage(roundId, next)
                setRound((prev) => ({ ...prev, ...updated }))
              } catch { /* pre-start PATCH may fail on older servers — startRound still sends it */ }
            }}
            className="rounded-lg border border-surface-700 bg-surface-900 px-2 py-1.5 text-surface-200"
          >
            <option value="en">English</option>
            <option value="hi">Hindi</option>
            <option value="te">Telugu</option>
          </select>
        </label>
        <div className="aspect-video rounded-xl overflow-hidden border border-surface-700">
          <InterviewVideoPreview
            stream={mediaStream}
            cameraOn={cameraOn}
            backgroundId={backgroundId}
            onBackgroundChange={setBackgroundId}
            className="w-full h-full min-h-[200px]"
            mirror
            placeholder="Click Allow below — your browser will ask to use camera & mic"
          />
        </div>
        {micOn && mediaStream && (
          <div className="space-y-1.5">
            <p className="text-xs text-surface-400 flex items-center gap-1.5">
              <Mic size={12} className="text-emerald-400" />
              Microphone level — speak to test
            </p>
            <MicLevelMeter stream={mediaStream} active={micOn} />
            {serverStt && sttLanguageOk && <MicTest stream={mediaStream} format={voiceConfig?.stt_audio_format} />}
          </div>
        )}
        {(audioDevices.length > 1 || videoDevices.length > 1) && (
          <div className="grid sm:grid-cols-2 gap-2">
            {audioDevices.length > 1 && (
              <label className="text-xs text-surface-400 space-y-1">
                <span className="flex items-center gap-1"><Mic size={12} /> Microphone</span>
                <select
                  value={selectedAudioId}
                  onChange={e => switchAudioDevice(e.target.value)}
                  className="input-field text-xs w-full"
                >
                  <option value="">System default</option>
                  {audioDevices.map(d => (
                    <option key={d.deviceId} value={d.deviceId}>{d.label || `Mic ${d.deviceId.slice(0, 6)}`}</option>
                  ))}
                </select>
                {!voiceConfig?.uses_server_stt && (
                  <span className="block text-[10px] text-surface-500">
                    Browser speech recognition always listens to your system default microphone; this choice drives the level meter.
                  </span>
                )}
              </label>
            )}
            {videoDevices.length > 1 && (
              <label className="text-xs text-surface-400 space-y-1">
                <span className="flex items-center gap-1"><Video size={12} /> Camera</span>
                <select
                  value={selectedVideoId}
                  onChange={e => { setSelectedVideoId(e.target.value); if (cameraOn) acquireMedia('video') }}
                  className="input-field text-xs w-full"
                >
                  <option value="">System default</option>
                  {videoDevices.map(d => (
                    <option key={d.deviceId} value={d.deviceId}>{d.label || `Camera ${d.deviceId.slice(0, 6)}`}</option>
                  ))}
                </select>
              </label>
            )}
          </div>
        )}
        {mediaError && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-100 space-y-1.5">
            <p>{mediaError}</p>
            {(mediaError.includes('blocked') || mediaError.includes('Allow')) && (
              <p className="text-amber-300/80">
                Open your computer&apos;s <strong>privacy settings</strong> → Camera and Microphone → allow FixItLab, then restart the app.
                Safari: Settings → Safari → Camera &amp; Microphone → Allow.
              </p>
            )}
            <button
              type="button"
              onClick={enableMedia}
              disabled={mediaLoading}
              className="text-amber-300 underline hover:text-amber-100 disabled:opacity-50 inline-flex items-center gap-1"
            >
              {mediaLoading && <Loader2 size={12} className="animate-spin" />}
              Try again
            </button>
          </div>
        )}
        {ttsSupported && (
          <div className="space-y-1.5">
            <p className="text-xs text-surface-400 flex items-center gap-1.5">
              <Volume2 size={12} className="text-indigo-400" />
              Interviewer voice — most natural voices first. You can also change this mid-interview.
            </p>
            <div className="flex items-center gap-2">
              <select
                value={selectedVoiceURI}
                onChange={e => selectVoice(e.target.value)}
                className="input-field text-xs flex-1"
              >
                <option value="">Recommended ({round.persona_name}'s accent)</option>
                {naturalVoices('en-US').map(v => (
                  <option key={v.voiceURI} value={v.voiceURI}>{v.name} ({v.lang})</option>
                ))}
              </select>
              <button
                type="button"
                disabled={soundTesting}
                onClick={async () => {
                  // ALWAYS produce sound on Test — unlock during this user gesture
                  // so Join can reuse the same Chrome autoplay grant.
                  setSoundTesting(true)
                  try {
                    unlockSpeech()
                    holdSpeechUnlock()
                    const { spoken } = await speak(
                      'Hi, this is how I will sound during your interview. If you can hear me, you are ready to join.',
                      round.persona_voice_id,
                    ) || {}
                    if (spoken) {
                      setSoundVerified(true)
                      toast.success('Speaker check passed — you can join.', { duration: 2500 })
                    } else {
                      setSoundVerified(false)
                      toast.error('No audio detected. Unmute your speakers, then tap Test again.')
                    }
                  } finally {
                    releaseSpeechHold()
                    setSoundTesting(false)
                  }
                }}
                className={`btn-secondary text-xs whitespace-nowrap inline-flex items-center gap-1 ${soundVerified ? 'border-emerald-500/50 text-emerald-300' : ''}`}
                title="Preview voice — required before Join"
              >
                {soundTesting ? <Loader2 size={12} className="animate-spin" /> : <Volume2 size={12} />}
                {soundVerified ? 'Heard ✓' : 'Test speakers'}
              </button>
            </div>
            <p className="text-[10px] text-surface-600">
              {soundVerified
                ? 'Speakers verified. Join will keep this unlock so the interviewer can speak after Start.'
                : browserVoices.length > 0
                  ? 'Tap Test speakers and confirm you hear the voice before Join — required for reliable interview audio.'
                  : 'Voices are free and run in your browser. Tap Test speakers first — more options appear once voices load.'}
            </p>
          </div>
        )}
        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={enableMedia}
            disabled={mediaLoading}
            className="interview-media-btn interview-media-btn-primary flex-1 min-w-[160px]"
          >
            {mediaLoading ? <Loader2 size={16} className="animate-spin" /> : <Video size={16} />}
            Enable camera & mic
          </button>
          <button
            type="button"
            onClick={enableMic}
            disabled={mediaLoading || micOn}
            className={`interview-media-btn ${micOn ? 'interview-media-btn-active' : ''}`}
          >
            {micOn ? <Mic size={16} /> : <MicOff size={16} />}
            {micOn ? 'Mic on' : 'Mic only'}
          </button>
          <button
            type="button"
            onClick={enableCamera}
            disabled={mediaLoading || cameraOn}
            className={`interview-media-btn ${cameraOn ? 'interview-media-btn-active' : ''}`}
          >
            {cameraOn ? <Video size={16} /> : <VideoOff size={16} />}
            {cameraOn ? 'Camera on' : 'Camera only'}
          </button>
          {!round.is_sample && (
            <button type="button" onClick={() => setShowReschedule(s => !s)} className="interview-media-btn">
              <Calendar size={16} /> Reschedule
            </button>
          )}
        </div>
        {showReschedule && (
          <div className="flex gap-2 items-center">
            <input
              type="datetime-local"
              value={rescheduleAt}
              onChange={e => setRescheduleAt(e.target.value)}
              className="input-field text-xs flex-1"
            />
            <button type="button" onClick={rescheduleRound} className="btn-secondary text-xs whitespace-nowrap">
              Save
            </button>
          </div>
        )}
        <button
          type="button"
          disabled={!micOn || !cameraOn || !consentAccepted || (ttsSupported && !soundVerified)}
          onClick={beginInterview}
          className="w-full interview-media-btn interview-media-btn-primary py-3.5 text-base disabled:opacity-40"
          title={ttsSupported && !soundVerified ? 'Tap Test speakers first and confirm you hear audio' : undefined}
        >
          {ttsSupported && !soundVerified
            ? 'Test speakers first — then start'
            : isResume ? 'Rejoin interview' : "I'm ready — start interview"}
        </button>
      </div>
      </>
    )
  }

  return (
    <>
    <div className="h-[calc(100vh-4rem)] flex flex-col bg-surface-950">
      <header className="flex items-center justify-between px-4 py-2 border-b border-surface-800 bg-surface-900/80 gap-2 overflow-x-auto">
        <div className="min-w-0 shrink basis-40">
          <button
            type="button"
            onClick={() => exitToList('/interviews')}
            className="text-[10px] text-surface-500 hover:text-white inline-flex items-center gap-1 whitespace-nowrap"
          >
            <ArrowLeft size={12} /> Back to interviews
          </button>
          <p className="text-xs text-indigo-400">{round.persona_name}</p>
          <p className="text-sm font-medium text-white truncate">{round.title}</p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <label className="flex items-center gap-1 text-[10px] text-surface-400" title="Change interviewer voice anytime">
            <Volume2 size={12} className="text-indigo-400" />
            <select
              value={selectedVoiceURI}
              onChange={e => changeVoice(e.target.value)}
              className="bg-surface-800 border border-surface-700 rounded text-[11px] text-surface-200 py-1 px-1.5 max-w-[160px]"
            >
              <option value="">Recommended voice</option>
              {(naturalVoices('en-US').length ? naturalVoices('en-US') : browserVoices).map(v => (
                <option key={v.voiceURI} value={v.voiceURI}>
                  {v.name} ({v.lang})
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => {
                unlockSpeech()
                speak('Voice check — I will use this voice for the rest of the interview.', round?.persona_voice_id)
              }}
              className="text-[10px] text-indigo-300 hover:text-white px-1"
              title="Test voice"
            >
              Test
            </button>
          </label>
          <span className="text-sm font-mono text-amber-400 flex items-center gap-1">
            <Clock size={14} /> <span ref={clockRef}>--:--</span>
          </span>

          {pendingHearText && (
            <button
              type="button"
              onClick={async () => {
                // Fresh user gesture — hard unlock so the replay actually plays.
                unlockSpeech()
                resumeSpeechSynthesis()
                const text = pendingHearText
                const vid = pendingHearVoiceRef.current ?? round?.persona_voice_id
                const { spoken } = await speak(text, vid) || {}
                if (spoken) {
                  setPendingHearText(null)
                  voiceUnavailableToastRef.current = false
                }
              }}
              className="text-xs inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-indigo-500 text-white border border-indigo-300/40 hover:bg-indigo-400 animate-pulse"
              title="Browser blocked autoplay — tap to hear the interviewer"
            >
              <Volume2 size={12} /> Hear interviewer
            </button>
          )}
          <div
            className={`interview-live-call-badge whitespace-nowrap ${isListening ? 'is-your-turn' : isSpeaking ? 'is-speaking' : ''}`}
            title="Live two-way voice interview"
          >
            <span className="interview-live-dot" aria-hidden />
            <span>Live</span>
            {isListening && <span className="interview-live-sub">Your turn</span>}
            {isSpeaking && !isListening && <span className="interview-live-sub">Speaking</span>}
          </div>
          {!round.is_sample && (
            <>
              <button
                type="button"
                onClick={nextQuestion}
                disabled={observerMode}
                className="text-xs text-surface-300 hover:text-white flex items-center gap-1 px-2 py-1 rounded-lg bg-surface-800/80 border border-surface-700"
                title="Skip to the next question (won't affect your score negatively)"
              >
                <SkipForward size={12} /> Next question
              </button>
              <button type="button" onClick={() => setShowReschedule(s => !s)} className="text-xs text-surface-400 hover:text-white flex items-center gap-1">
                <Calendar size={12} /> Reschedule
              </button>
              <button type="button" onClick={extend} className="text-xs text-surface-400 hover:text-white flex items-center gap-1">
                <Plus size={12} /> 10m
              </button>
            </>
          )}
          <button
            type="button"
            onClick={toggleInterviewerMute}
            className={`text-xs flex items-center gap-1 px-2 py-1 rounded-lg border transition-colors ${
              interviewerMuted
                ? 'bg-red-500/20 text-red-300 border-red-500/30'
                : 'bg-surface-800/80 text-surface-300 border-surface-700 hover:text-white'
            }`}
            title={interviewerMuted ? 'Unmute interviewer voice' : 'Mute interviewer voice (captions stay on)'}
          >
            {interviewerMuted ? <VolumeX size={12} /> : <Volume2 size={12} />}
            {interviewerMuted ? 'Unmute' : 'Mute'} interviewer
          </button>
          <button type="button" onClick={cancelInterview} className="p-2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg bg-surface-800 text-surface-400 hover:text-white" title="Cancel interview" aria-label="Cancel interview">
            <X size={16} />
          </button>
          <button type="button" onClick={finishAndNextRound} className="text-xs text-indigo-300 hover:text-white flex items-center gap-1 px-2 py-1 rounded-lg bg-indigo-500/15 border border-indigo-500/25" title="End this round and open the next one">
            <SkipForward size={12} /> Next round
          </button>
          <button type="button" onClick={() => endInterview()} className="px-2 py-1 rounded-lg bg-red-500/20 text-red-400 text-xs inline-flex items-center gap-1" title="End this round and view report">
            <PhoneOff size={14} /> Finish round
          </button>
          {recordingReady && (
            <button type="button" onClick={downloadRecording}
              className="px-2 py-1 rounded-lg bg-accent-cyan/20 text-accent-cyan text-xs font-medium hover:bg-accent-cyan/30 transition-colors"
              title="Download interview recording">
              ⬇ Recording
            </button>
          )}
        </div>
      </header>
      {showReschedule && (
        <div className="px-4 py-2 border-b border-surface-800 bg-surface-900/50 flex gap-2 items-center">
          <input
            type="datetime-local"
            value={rescheduleAt}
            onChange={e => setRescheduleAt(e.target.value)}
            className="input-field text-xs flex-1 max-w-xs"
          />
          <button type="button" onClick={rescheduleRound} className="btn-secondary text-xs">Save schedule</button>
        </div>
      )}

      <div className="flex-1 grid lg:grid-cols-3 gap-0 min-h-0">
        <div className="lg:col-span-2 flex flex-col min-h-0 border-r border-surface-800">
          {/* ── Split-screen: AI interviewer tile + candidate webcam tile ── */}
          <div className="interview-stage-grid flex-1 p-3 sm:p-4">
            {/* AI interviewer tile — glows while the AI is speaking */}
            <div className={`interview-tile ${isSpeaking ? 'interview-tile-active' : ''}`}>
              <InterviewerTile
                name={round.persona_name}
                title={personaTitle}
                roundTitle={round.title}
                phase={phase}
                stage={turnMeta.stage}
                roundKind={turnMeta.roundKind}
                planMinutesLeft={planSecondsLeft != null ? Math.max(1, Math.round(planSecondsLeft / 60)) : null}
                caption={aiCaption}
                live
              />
            </div>

            {/* Candidate webcam tile — glows green while they speak */}
            <div className={`interview-tile ${candidateSpeaking ? 'interview-tile-active-candidate' : ''}`}>
              <InterviewVideoPreview
                stream={mediaStream}
                cameraOn={cameraOn}
                backgroundId={backgroundId}
                onBackgroundChange={setBackgroundId}
                className="absolute inset-0 w-full h-full"
                mirror
                placeholder=""
              />
              {/* In-tile mic/camera toggles */}
              <div className="absolute bottom-3 left-1/2 -translate-x-1/2 flex gap-2 z-20">
                <button
                  type="button"
                  onClick={async () => {
                    const t = streamRef.current?.getAudioTracks()[0]
                    if (!t) { await acquireMedia('audio'); return }
                    t.enabled = !t.enabled
                    setMicOn(t.enabled)
                  }}
                  className={`p-2.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-full transition-colors ${micOn ? 'bg-surface-800/90 text-white hover:bg-surface-700' : 'bg-red-500/90 text-white'}`}
                  title={micOn ? 'Mute' : 'Unmute'}
                  aria-label={micOn ? 'Mute microphone' : 'Unmute microphone'}
                  aria-pressed={micOn}
                >
                  {micOn ? <Mic size={18} /> : <MicOff size={18} />}
                </button>
                <button
                  type="button"
                  onClick={async () => {
                    const t = streamRef.current?.getVideoTracks()[0]
                    if (!t) { await acquireMedia('video'); return }
                    t.enabled = !t.enabled
                    setCameraOn(t.enabled)
                  }}
                  className={`p-2.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-full transition-colors ${cameraOn ? 'bg-surface-800/90 text-white hover:bg-surface-700' : 'bg-red-500/90 text-white'}`}
                  title={cameraOn ? 'Turn camera off' : 'Turn camera on'}
                  aria-label={cameraOn ? 'Turn camera off' : 'Turn camera on'}
                  aria-pressed={cameraOn}
                >
                  {cameraOn ? <Video size={18} /> : <VideoOff size={18} />}
                </button>
              </div>
              {/* Candidate name plate */}
              <div className="interview-nameplate">
                <span className={`interview-nameplate-dot ${candidateSpeaking ? 'is-on' : ''}`} />
                You
              </div>
              {/* Live candidate caption (interim STT) — leaf component subscribed to
                  the interim store; aria-live polite + non-atomic (see LiveCaptions). */}
              <CandidateCaption store={interimStore} active={isListening} />
            </div>
          </div>

          <VoiceProblemBanner
            problem={voiceProblem}
            onRetry={retryVoice}
            onType={() => {
              setTypingAnswer(true)
              setVoiceProblem(null)
              setTimeout(() => document.getElementById('interview-answer-input')?.focus(), 0)
            }}
            onDevice={() => { setSettingsOpen(true); setVoiceProblem(null) }}
            onDismiss={() => setVoiceProblem(null)}
          />
          <TurnStatus
            phase={phase}
            personaName={round.persona_name}
            countdownStore={countdownStore}
            interimStore={interimStore}
            mode={turnMode}
            held={held}
            silencePrompt={silencePrompt}
            askMode={askMode}
            pttActive={pttActive}
            onHold={holdTurn}
            onRelease={releaseHold}
            onRepeat={() => askQuestion('Could you repeat the question, please?')}
            onRephrase={() => askQuestion('Could you ask that another way? I am not sure how to approach it.')}
            onMoveOn={nextQuestion}
            onDone={stopListening}
          />

          {practicalMode && activePracticalConfig?.kind === 'command' && (
            <div className="px-4 py-2 border-t border-surface-800 bg-surface-900/50 space-y-2 mt-1">
              <p className="text-xs text-cyan-400 flex items-center gap-1">
                <Terminal size={12} /> Command lab — run commands in the terminal below or grade inline
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={launchPracticalLab}
                  disabled={labLoading || observerMode}
                  className="btn-primary text-xs py-1.5 px-3 inline-flex items-center gap-1.5"
                >
                  {labLoading ? <Loader2 size={12} className="animate-spin" /> : <ExternalLink size={12} />}
                  {practicalLab ? 'Reopen lab' : 'Launch lab'}
                </button>
                {practicalLab?.scenario_title && (
                  <span className="text-[10px] text-surface-500">{practicalLab.scenario_title}</span>
                )}
              </div>
            </div>
          )}
          {practicalMode && activePracticalConfig?.kind === 'code' && (
            <p className="text-[10px] text-surface-500 px-4 py-2 border-t border-surface-800">
              Live coding — write your solution in the editor below. I&apos;ll run it against the
              tests inline (no separate lab needed).
            </p>
          )}

          {practicalMode && (
            <PracticalAnswerPanel
              onValidate={validatePracticalAnswer}
              disabled={observerMode}
              practicalConfig={activePracticalConfig}
              labSession={practicalLab}
              onStartLab={startPracticalLabInline}
              onOpenLab={launchPracticalLab}
              onValidated={() => {
                toast.success('Verified — nicely done')
              }}
            />
          )}

          {practiceMode && coaching && (
            <div className="px-4 pt-2">
              <CoachingTip coaching={coaching} />
            </div>
          )}

          {/* Control bar — hands-free is the default; these are fallbacks for
              accessibility (manual mic toggle, type-to-answer, Done, Skip). */}
          <div className="p-3 border-t border-surface-800 flex flex-wrap gap-2 items-center">
            <button
              type="button"
              onClick={() => setMobileTranscriptOpen((v) => !v)}
              className={`lg:hidden px-2.5 py-1.5 rounded-lg text-[11px] font-medium shrink-0 inline-flex items-center gap-1 ${
                mobileTranscriptOpen ? 'bg-indigo-500/20 text-indigo-200' : 'btn-secondary'
              }`}
            >
              <MessageSquare size={14} /> Transcript
            </button>
            <button
              type="button"
              onClick={() => setPracticalCoaching(v => !v)}
              title="Practice mode — instant coaching tips after each answer"
              className={`px-2.5 py-1.5 rounded-lg text-[11px] font-medium shrink-0 transition-colors ${
                practiceMode
                  ? 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-400/40'
                  : 'btn-secondary'
              }`}
            >
              Coach {practiceMode ? 'on' : 'off'}
            </button>
            <button
              type="button"
              onClick={() => { setTypingAnswer(false); voiceAnswer() }}
              className={`px-3 py-2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg transition-colors shrink-0 ${
                isListening
                  ? 'bg-emerald-500/30 text-emerald-200 ring-1 ring-emerald-400 animate-pulse'
                  : 'btn-secondary opacity-60'
              }`}
              title={isListening ? 'Listening…' : 'Voice (automatic)'}
              aria-label={isListening ? 'Listening for answer' : 'Start voice answer'}
              aria-hidden={!typingAnswer}
              tabIndex={typingAnswer ? 0 : -1}
            >
              {isListening ? <CheckCircle2 size={16} /> : <Mic size={16} />}
            </button>
            {/* WS5 — interactive: ask the interviewer a question / get a repeat.
                The captured speech is sent as input_type:'question', so the bot
                clarifies and re-asks the SAME question instead of advancing. */}
            <button
              type="button"
              onClick={() => askQuestion()}
              disabled={observerMode}
              className={`px-2.5 py-1.5 rounded-lg text-[11px] font-medium shrink-0 inline-flex items-center gap-1 transition-colors ${
                askMode
                  ? 'bg-indigo-500/25 text-indigo-200 ring-1 ring-indigo-400/50'
                  : 'btn-secondary'
              }`}
              title="Ask the interviewer a question (won't be scored)"
            >
              <HelpCircle size={14} /> Ask
            </button>
            <button
              type="button"
              onClick={() => askQuestion('Could you repeat the question, please?')}
              disabled={observerMode}
              className="px-2.5 py-1.5 rounded-lg text-[11px] font-medium shrink-0 inline-flex items-center gap-1 btn-secondary"
              title="Ask the interviewer to repeat the question"
            >
              <RotateCcw size={14} /> Repeat
            </button>
            {turnMode === 'push_to_talk' && (
              <button
                type="button"
                onPointerDown={(e) => { e.preventDefault(); pttStart() }}
                onPointerUp={pttEnd}
                onPointerLeave={pttEnd}
                onKeyDown={(e) => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); pttStart() } }}
                onKeyUp={(e) => { if (e.key === ' ' || e.key === 'Enter') pttEnd() }}
                className={`px-3 py-2 min-h-[44px] rounded-lg text-xs font-medium shrink-0 inline-flex items-center gap-1.5 select-none ${
                  pttActive ? 'bg-emerald-500/30 text-emerald-100 ring-1 ring-emerald-400' : 'btn-secondary'
                }`}
                aria-pressed={pttActive}
                title="Hold to talk (or hold Space)"
                data-testid="ptt-button"
              >
                <Mic size={14} /> {pttActive ? 'Release to send' : 'Hold to talk'}
              </button>
            )}
            <div className="relative shrink-0">
              <button
                type="button"
                onClick={() => setSettingsOpen((v) => !v)}
                className={`px-2.5 py-1.5 rounded-lg text-[11px] font-medium inline-flex items-center gap-1 ${settingsOpen ? 'bg-indigo-500/20 text-indigo-200' : 'btn-secondary'}`}
                aria-expanded={settingsOpen}
                aria-haspopup="dialog"
                title="Microphone, turn-taking and pace"
                data-testid="room-settings-toggle"
              >
                <Settings2 size={14} /> Audio
              </button>
              {settingsOpen && (
                <RoomSettingsPanel
                  audioDevices={audioDevices}
                  videoDevices={videoDevices}
                  selectedAudioId={selectedAudioId}
                  selectedVideoId={selectedVideoId}
                  onSelectAudio={switchAudioDevice}
                  onSelectVideo={(id) => { setSelectedVideoId(id); if (cameraOn) acquireMedia('video') }}
                  stream={mediaStream}
                  micOn={micOn}
                  mode={turnMode}
                  onModeChange={changeTurnMode}
                  relaxed={relaxedPace}
                  onRelaxedChange={setRelaxedPace}
                  sttUsesDefaultMic={!voiceConfig?.uses_server_stt}
                />
              )}
            </div>
            <button
              type="button"
              onClick={() => { setTypingAnswer(true); setTimeout(() => document.getElementById('interview-answer-input')?.focus(), 0) }}
              className={`px-2.5 py-1.5 rounded-lg text-[11px] font-medium shrink-0 ${typingAnswer ? 'bg-indigo-500/20 text-indigo-200' : 'btn-secondary'}`}
              title="Type your answer instead of speaking"
            >
              Type
            </button>
            <input
              id="interview-answer-input"
              data-interview-answer="1"
              value={answer}
              readOnly={started && !typingAnswer}
              onChange={e => { setAnswer(e.target.value); if (e.target.value.trim()) setTypingAnswer(true) }}
              onKeyDown={e => e.key === 'Enter' && typingAnswer && submitAnswer()}
              placeholder={isListening ? 'Listening… speak naturally' : (typingAnswer ? 'Type your answer…' : turnMode === 'push_to_talk' ? 'Hold Space to talk' : 'Live call — speak naturally')}
              className={`input-field flex-1 text-sm ${isListening ? 'ring-1 ring-emerald-500/40' : ''}`}
            />
            {typingAnswer && answer.trim() && (
              <button type="button" onClick={() => submitAnswer()} className="btn-primary px-4 text-sm shrink-0" title="Send typed answer">
                Send
              </button>
            )}
            <button
              type="button"
              onClick={nextQuestion}
              disabled={observerMode}
              className="btn-secondary px-3 shrink-0 inline-flex items-center gap-1.5 text-xs"
              title="Skip to the next question"
            >
              <SkipForward size={16} /> Next
            </button>
          </div>
        </div>

        <div className={`flex flex-col min-h-0 bg-surface-900/30 ${
          mobileTranscriptOpen
            ? 'fixed inset-x-0 bottom-0 z-40 h-[55vh] border-t border-surface-700 lg:relative lg:inset-auto lg:h-auto lg:z-auto'
            : 'hidden lg:flex'
        }`}>
          {hostState?.joined && (
            <div className="p-3 border-b border-indigo-500/30 bg-indigo-500/10 text-xs text-indigo-100">
              <p className="font-medium">
                {hostState.display_name || 'FixitLab team'} joined live
                {hostState.ai_enabled === false ? ' — answering your questions now' : ' — AI will continue shortly'}
              </p>
              <p className="text-[10px] text-indigo-200/80 mt-1">Take your time — jump in anytime if you need to clarify.</p>
            </div>
          )}
          {joinRequests.length > 0 && (
            <div className="p-3 border-b border-amber-500/30 bg-amber-500/10 space-y-2">
              {joinRequests.map(req => (
                <div key={req.id} className="text-xs text-amber-100">
                  <p>{req.admin?.email} requests to observe: {req.message}</p>
                  <div className="flex gap-2 mt-2">
                    <button
                      type="button"
                      onClick={() => interviewsApi.respondJoinRequest(req.id, true).then(() => {
                        toast.success('Admin can now observe')
                        setJoinRequests(j => j.filter(x => x.id !== req.id))
                      })}
                      className="btn-primary text-[10px] py-1 px-2"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      onClick={() => interviewsApi.respondJoinRequest(req.id, false).then(() => {
                        setJoinRequests(j => j.filter(x => x.id !== req.id))
                      })}
                      className="btn-secondary text-[10px] py-1 px-2"
                    >
                      Decline
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
          <p className="text-xs text-surface-500 px-3 py-2 border-b border-surface-800 flex items-center gap-1">
            <MessageSquare size={12} /> Live transcript
          </p>
          <HeardPanel items={heardItems} personaName={round.persona_name} />
          <div className="flex-1 overflow-y-auto p-3 space-y-3" role="log" aria-live="polite" aria-label="Interview transcript">
            {messages.map(m => (
              <div
                key={m.id}
                className={`text-xs rounded-lg p-2 ${
                  m.message_type === 'backchannel' || m.metadata?.backchannel
                    ? 'bg-transparent text-surface-500 italic ml-2 py-0.5'
                    : m.role === 'interviewer'
                    ? 'bg-indigo-500/10 border border-indigo-500/20 text-indigo-100'
                    : m.role === 'candidate'
                      ? 'bg-surface-800 text-surface-200 ml-4'
                      : 'bg-amber-500/10 text-amber-200 text-center'
                }`}
              >
                {!(m.message_type === 'backchannel' || m.metadata?.backchannel) && (
                  <span className="text-[10px] uppercase opacity-60">{m.role}</span>
                )}
                <p className={`mt-0.5 whitespace-pre-wrap ${m.message_type === 'backchannel' || m.metadata?.backchannel ? 'text-[11px] opacity-70' : ''}`}>{m.content}</p>
                {m.score != null && (
                  <p className="text-[10px] text-surface-500 mt-1">Score: {m.score}</p>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
    <ConfirmPortal />
    </>
  )
}
