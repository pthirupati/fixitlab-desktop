// Turn-taking policy for the interview room: pure functions, no React, no DOM.
//
// Problem with the previous policy (useInterviewVoice.listenLive): the trailing
// silence window grew by a fixed amount per sentence boundary, counted from
// '.', '!' and '?' in the transcript. Chrome's SpeechRecognition rarely emits
// punctuation for en-US interim/final text, so the growth term was almost
// always zero and every answer got the same short window regardless of whether
// the candidate was mid-thought. This module decides the window from what the
// utterance *looks like* (does it end on an open clause, a filler, a complete
// thought?), how long the answer is, and how this candidate paces themselves.

const FILLERS = new Set(['um', 'uh', 'er', 'erm', 'hmm', 'mm', 'ah', 'eh'])

const OPEN_WORDS = new Set([
  'and', 'so', 'like', 'because', 'cause', 'then', 'but', 'or', 'with', 'to', 'the', 'a', 'an',
  'of', 'for', 'that', 'which', 'who', 'where', 'when', 'while', 'also', 'plus', 'basically',
  'actually', 'well', 'means', 'is', 'are', 'was', 'were', 'in', 'on', 'at', 'by', 'as', 'if',
  'i', "i'm", "i'd", "i've", "it's", 'its', 'my', 'our', 'we', 'you', 'they', 'this', 'these',
  'those', 'from', 'into', 'about', 'than', 'how', 'what', 'why', 'not', 'very', 'really',
  'maybe', 'probably', 'kind', 'sort', 'just', 'would', 'could', 'should', 'can', 'will',
  'have', 'has', 'had', 'be', 'been', 'do', 'does', 'did',
])

const OPEN_PHRASES = [
  'which means', 'so that', 'such as', 'as well', 'kind of', 'sort of', 'i think', 'i mean',
  'you know', 'for example', 'let me', 'going to', 'want to', 'need to', 'trying to',
  'in order', 'depends on', 'let me think', 'how do i',
]

// Joining words in the three interview languages: an answer ending on one is not finished,
// even when the recogniser closes the piece with a full stop.
const JOINERS = new Set([
  'and', 'so', 'because', 'but', 'or', 'the', 'a', 'an', 'to', 'of', 'with', 'then', 'which',
  'और', 'लेकिन', 'क्योंकि', 'फिर', 'तो', 'या', 'मतलब', 'कि',
  'మరియు', 'కానీ', 'ఎందుకంటే', 'తర్వాత', 'లేదా', 'అంటే', 'ఇంకా',
])

function words(text) {
  return (text || '').trim().split(/\s+/).filter(Boolean)
}

function lastWordOf(text) {
  const w = words(text)
  if (!w.length) return ''
  return w[w.length - 1].toLowerCase().replace(/[^\p{L}\p{M}']/gu, '')
}

/**
 * Classify how finished the utterance sounds.
 *   'empty'      nothing captured
 *   'open'       clearly mid-thought (filler, connector, dangling clause, trailing comma/ellipsis)
 *   'complete'   ends on sentence punctuation, or is long and ends on a content word
 *   'unknown'    short or unpunctuated and ends on a content word; could go either way
 */
export function classifyEnding(text) {
  const clean = (text || '').trim()
  if (!clean) return 'empty'
  if (/(\.\.\.|…|[,;:—-])\s*$/.test(clean)) return 'open'
  const lw = lastWordOf(clean)
  if (FILLERS.has(lw) || JOINERS.has(lw)) return 'open'
  if (/[.!?।]["')\]]*$/.test(clean)) return 'complete'
  const lower = clean.toLowerCase().replace(/[^\p{L}\p{M}' ]/gu, ' ').replace(/\s+/g, ' ').trim()
  const lastTwo = lower.split(' ').slice(-2).join(' ')
  if (OPEN_PHRASES.includes(lastTwo)) return 'open'
  if (OPEN_WORDS.has(lw)) return 'open'
  return words(clean).length >= 7 ? 'complete' : 'unknown'
}

/** True when a filler ("um", "uh") sits in the last three tokens: the speaker is hunting for a word. */
export function hasRecentHesitation(text) {
  const tail = words(text).slice(-3).map((w) => w.toLowerCase().replace(/[^a-z']/g, ''))
  return tail.some((w) => FILLERS.has(w))
}

export const SILENCE_DEFAULTS = Object.freeze({
  completeMs: 1000,      // a finished sentence: answer is probably over
  unknownMs: 1700,       // could go either way
  openMs: 2800,          // mid-thought: wait for the rest
  hesitationExtraMs: 900,
  minMs: 700,
  maxMs: 6500,
  shortAnswerWords: 3,   // "yes", "not sure": give them room to continue
  shortAnswerFloorMs: 1800,
  perWordMs: 6,          // long answers earn a little more breathing room
  perWordCapMs: 700,
})

export const PACE_MODES = Object.freeze({ quick: 0.8, normal: 1, relaxed: 1.45 })

/**
 * Trailing-silence window (ms) to wait after the last token before ending the turn.
 *
 * @param {{text:string, paceFactor?:number, mode?:'quick'|'normal'|'relaxed', cfg?:object}} p
 */
export function computeSilenceWindow({ text, paceFactor = 1, mode = 'normal', cfg } = {}) {
  const c = { ...SILENCE_DEFAULTS, ...(cfg || {}) }
  const ending = classifyEnding(text)
  const n = words(text).length
  let ms
  if (ending === 'complete') ms = c.completeMs
  else if (ending === 'open') ms = c.openMs
  else ms = c.unknownMs
  if (ending !== 'empty' && hasRecentHesitation(text)) ms += c.hesitationExtraMs
  if (n > 0 && n < c.shortAnswerWords) ms = Math.max(ms, c.shortAnswerFloorMs)
  ms += Math.min(c.perWordCapMs, n * c.perWordMs)
  const modeFactor = PACE_MODES[mode] ?? 1
  const pace = Math.min(1.6, Math.max(0.8, Number.isFinite(paceFactor) ? paceFactor : 1))
  ms *= modeFactor * pace
  return Math.round(Math.min(c.maxMs, Math.max(c.minMs, ms)))
}

/**
 * Learns how long THIS candidate pauses mid-answer. Every time speech resumes
 * after a gap we know the gap was not an end-of-turn; a candidate who routinely
 * pauses 1.5 s mid-thought gets a proportionally longer window.
 */
export function createPauseTracker({ keep = 12, baselineMs = 700 } = {}) {
  const gaps = []
  return {
    /** Record a pause that was followed by more speech. */
    observeResumedGap(ms) {
      if (!Number.isFinite(ms) || ms < 250 || ms > 8000) return
      gaps.push(ms)
      if (gaps.length > keep) gaps.shift()
    },
    /** Multiplier for computeSilenceWindow, clamped to [1, 1.6]; never shortens the window. */
    factor() {
      if (gaps.length < 2) return 1
      const sorted = [...gaps].sort((a, b) => a - b)
      const p75 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.75))]
      return Math.min(1.6, Math.max(1, p75 / (baselineMs * 1.6)))
    },
    size: () => gaps.length,
  }
}

export const SILENCE_LADDER_DEFAULTS = Object.freeze({
  nudgeAfterMs: 14000,   // gentle "take your time", once
  offerAfterMs: 28000,   // offer repeat / rephrase / move on
  skipAfterMs: 90000,    // last resort so the clock still covers the plan
})

/**
 * Where on the "candidate is silent" ladder are we? Pure so it can be tested
 * without timers. `state` records what has already been shown for this turn.
 * Returns the step to take now: 'none' | 'nudge' | 'offer' | 'skip'.
 * `held` (candidate pressed "I'm still thinking") freezes the ladder.
 */
export function nextSilenceStep(silentMs, state = {}, { held = false, cfg } = {}) {
  const c = { ...SILENCE_LADDER_DEFAULTS, ...(cfg || {}) }
  if (held) return 'none'
  if (silentMs >= c.skipAfterMs && state.offered) return 'skip'
  if (silentMs >= c.offerAfterMs && !state.offered) return 'offer'
  if (silentMs >= c.nudgeAfterMs && !state.nudged && !state.offered) return 'nudge'
  return 'none'
}
