// What a recognised utterance is: a request to the interviewer, or an answer, and whether it was heard
// well enough to use. The engine decides intent; this only avoids tagging real answers as questions.

const REQUEST = /^(?:(?:can|could|would) you (?:please )?(?:repeat|rephrase|clarify|say (?:that|it) again|ask (?:that|it) (?:again|another way))(?: (?:that|it|the question|your question))?(?: again| please)?|(?:please )?repeat(?: (?:that|it|the question))?(?: please)?|say (?:that|it) again|come again|pardon(?: me)?|what do you mean(?: by that)?|what does that mean|(?:i )?(?:didn t|did not) (?:catch|hear|understand)(?: (?:that|it|you|the question))?|i am not sure i (?:understand|follow)(?: the question)?|(?:i m )?not sure i (?:understand|follow)|one more time(?: please)?|ask that again)$/
const LEADS = /^(what|why|how|when|where|which|who|whom|whose|can|could|would|should|do|does|did|is|are|was|were|will|may|might|shall|sorry|pardon|wait)\b/i
const FILLER = /^(?:sorry|um+|uh+|okay|ok|so|yes|no|sir|madam|please|hey)(?: |$)/

const clauses = (text) => text.toLowerCase().split(/[.?!,;।]+/)
  .map((c) => c.replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim()).filter(Boolean)

export function looksLikeQuestion(text) {
  const t = (text || '').trim()
  if (!t) return false
  const words = t.split(/\s+/).length
  if (words > 20) return false
  // Every part of it must be the request: "I didn't understand the error, so I read the logs" is an answer.
  const parts = clauses(t).map((c) => { let s = c; while (FILLER.test(s)) s = s.replace(FILLER, ''); return s }).filter(Boolean)
  if (parts.length && parts.every((c) => REQUEST.test(c))) return true
  // Otherwise only what the recogniser heard as a question: "What I would do is restart it" is an answer.
  return t.endsWith('?') && words <= 16 && LEADS.test(t)
}

// What recognisers produce from a cough, a chair or silence.
const NOISE = /^(?:you|uh+|um+|hmm+|mm+|ah+|eh|the|a|so|thank you|thanks for watching|bye)?$/

export function assessTranscriptClarity(text, result) {
  const t = (text || '').trim()
  if (!t) return result?.had_speech ? 'unclear' : 'empty'
  const conf = result?.confidence
  if (typeof conf === 'number' && conf > 0 && conf < 0.42) return 'unclear'
  const said = clauses(t).join(' ')
  // One word is often the whole answer ("DNS.", "No.", "journalctl"): only noise is unclear.
  if (result?.had_speech && NOISE.test(said)) return 'unclear'
  if (result?.reason === 'error' && result?.had_speech) return 'unclear'
  // Letters, their vowel marks and digits in any script: "ports 80, 443 and 8080" is clear speech.
  const readable = (t.match(/[\p{L}\p{M}\p{N}]/gu) || []).length
  if (t.length > 8 && readable / t.length < 0.55) return 'unclear'
  return 'ok'
}

// What the Repeat and Rephrase buttons say for the candidate (the engine recognises each), and the
// line that holds the browser's speech permission while the round starts (not a second greeting).
export const REPEAT_LINE = {
  en: 'Could you repeat the question, please?',
  hi: 'क्या आप सवाल दोबारा पूछ सकते हैं?',
  te: 'ప్రశ్న మళ్ళీ అడగగలరా?',
}
export const REPHRASE_LINE = {
  en: 'Could you ask that another way? I am not sure how to approach it.',
  hi: 'क्या आप सवाल आसान भाषा में पूछ सकते हैं?',
  te: 'ప్రశ్న సులభంగా అడగగలరా?',
}
export const WARM_UP_LINE = { en: 'One moment.', hi: 'एक क्षण।', te: 'ఒక్క క్షణం.' }
