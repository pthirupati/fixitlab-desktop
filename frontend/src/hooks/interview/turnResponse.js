// Normalise a /rounds/<id>/message/ response (v1 or v2 engine) into one
// "what to show / what to say" object. Every v2 key is optional: a v1 response
// (no chunks, no pause_ms_before, no answer_summary, ...) must behave exactly
// as before, just with locally derived chunks.

const MAX_CHUNK_WORDS = 25
const norm = (s) => (s || '').toLowerCase().replace(/[^\p{L}\p{M}\p{N}' ]/gu, ' ').replace(/\s+/g, ' ').trim()
const wc = (s) => (s || '').trim().split(/\s+/).filter(Boolean).length
const clampMs = (v, max) => {
  const n = Number(v)
  return Number.isFinite(n) && n > 0 ? Math.min(max, Math.round(n)) : 0
}

/** Split text into sentence chunks of at most `maxWords` words (comma/clause breaks for long ones). */
export function splitIntoChunks(text, maxWords = MAX_CHUNK_WORDS) {
  const clean = (text || '').replace(/\s+/g, ' ').trim()
  if (!clean) return []
  const sentences = clean.match(/[^.!?।]+[.!?।]+(?:["')\]]+)?|\S[^.!?।]*$/g) || [clean]
  const out = []
  for (const raw of sentences) {
    const s = raw.trim()
    if (!s) continue
    if (wc(s) <= maxWords) { out.push(s); continue }
    let buf = []
    for (const part of s.split(/(?<=[,;:—])\s+/)) {
      const piece = part.trim()
      if (buf.length && wc(buf.join(' ') + ' ' + piece) > maxWords) { out.push(buf.join(' ')); buf = [] }
      if (wc(piece) > maxWords) {
        // No punctuation to break on: hard split on word count.
        const w = piece.split(/\s+/)
        for (let i = 0; i < w.length; i += maxWords) out.push(w.slice(i, i + maxWords).join(' '))
      } else buf.push(piece)
    }
    if (buf.length) out.push(buf.join(' '))
  }
  return out
}

function asChunkObjects(raw) {
  if (!Array.isArray(raw)) return []
  return raw
    .map((c) => (typeof c === 'string'
      ? { text: c.trim(), pauseBefore: 0 }
      : { text: String(c?.text || '').trim(), pauseBefore: clampMs(c?.pause_ms ?? c?.pause_ms_before, 2500) }))
    .filter((c) => c.text)
}

/** Do the server chunks already contain `text`? (so we do not speak a question twice) */
export function chunksCover(chunks, text) {
  const target = new Set(norm(text).split(' ').filter(Boolean))
  if (!target.size) return true
  const have = new Set(norm(chunks.map((c) => c.text).join(' ')).split(' '))
  let hit = 0
  for (const w of target) if (have.has(w)) hit += 1
  return hit / target.size >= 0.8
}

/**
 * @returns {{
 *   replyText:string, questionText:string, advanced:boolean,
 *   chunks:{text:string,pauseBefore:number}[], leadMs:number (always 0: see thinkingDelayMs),
 *   backchannel:string, answerSummary:string, stage:string, roundKind:string,
 *   timeBudget:object|null, thinkingDelayMs:number|null, usedServerChunks:boolean
 * }}
 */
export function normalizeTurnResponse(res) {
  const r = res || {}
  const replyText = (r.interviewer_reply?.content || r.reply || '').trim()
  const advanced = r.advanced !== false && !!r.next_question
  const questionText = advanced ? (r.next_question?.content || '').trim() : ''

  let chunks = asChunkObjects(r.chunks)
  const usedServerChunks = chunks.length > 0
  if (usedServerChunks) {
    // The backend phrases the reply; make sure a separately-delivered question is spoken too.
    if (questionText && !chunksCover(chunks, questionText)) {
      chunks = [...chunks, ...splitIntoChunks(questionText).map((text) => ({ text, pauseBefore: 0 }))]
    }
  } else {
    chunks = [replyText, questionText].filter(Boolean)
      .flatMap((t) => splitIntoChunks(t)).map((text) => ({ text, pauseBefore: 0 }))
  }

  const bc = typeof r.backchannel === 'string' ? r.backchannel.trim() : ''
  // A spoken acknowledgement is only credible as a very short lead-in.
  const backchannel = bc && wc(bc) <= 4 ? bc : ''
  if (backchannel) chunks = [{ text: backchannel, pauseBefore: 0 }, ...chunks]

  const tb = r.time_budget && typeof r.time_budget === 'object' ? r.time_budget : null
  // v2's `pause_ms_before` IS the natural thinking delay before speaking (backend types.py);
  // v1's `thinking_delay_ms` is the same idea. Use one, never both, or the interviewer sits
  // in silence for the sum. It is spent in the "writing notes" state, before the first word.
  const lead = clampMs(r.pause_ms_before, 2500)
  const td = lead > 0 ? lead : Number(r.thinking_delay_ms)
  return {
    replyText,
    questionText,
    advanced,
    chunks,
    leadMs: 0,
    backchannel,
    answerSummary: typeof r.answer_summary === 'string' ? r.answer_summary.trim() : '',
    stage: typeof r.stage === 'string' ? r.stage : '',
    roundKind: typeof r.round_kind === 'string' ? r.round_kind : '',
    timeBudget: tb,
    thinkingDelayMs: Number.isFinite(td) ? td : null,
    usedServerChunks,
  }
}

const STAGE_LABELS = {
  opening: 'Opening', warmup: 'Warm-up', core: 'Core questions',
  candidate_questions: 'Your questions', closing: 'Closing', done: 'Wrapping up',
}
export const stageLabel = (stage) => STAGE_LABELS[stage] || ''

const ROUND_KIND_LABELS = {
  recruiter_screen: 'Recruiter screen', hiring_manager: 'Hiring manager',
  technical_deep_dive: 'Technical deep dive', system_design: 'System design',
  behavioural: 'Behavioural', bar_raiser: 'Bar raiser',
  customer_discovery: 'Customer discovery', decomposition: 'Problem decomposition',
}
export const roundKindLabel = (kind) => ROUND_KIND_LABELS[kind] || ''

/**
 * Seconds left in the round according to an optional `time_budget` object.
 * The backend contract only says "dict", so accept the plausible key spellings
 * and return null (UI hides it) when none is present.
 */
export function timeBudgetRemainingSeconds(tb) {
  if (!tb || typeof tb !== 'object') return null
  const pick = (...keys) => { for (const k of keys) { const n = Number(tb[k]); if (Number.isFinite(n)) return n } return null }
  const s = pick('remaining_s', 'remaining_seconds', 'seconds_left')
  if (s != null) return Math.max(0, Math.round(s))
  const m = pick('remaining_min', 'remaining_minutes', 'minutes_left')
  return m != null ? Math.max(0, Math.round(m * 60)) : null
}
