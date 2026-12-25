// Which of the computer's own voices may speak for the interviewer when no neural voice is installed.
// The interviewer is an Indian woman (or man, if chosen), so the order is: right gender first, then an
// Indian accent. A male or American voice is never taken for her without the candidate agreeing to it.

const FEMALE = /\b(female|neerja|veena|isha|heera|raveena|kalpana|swara|aditi|sangeeta|lekha|geeta|tara|shruti|samantha|ava|allison|zoe|serena|karen|moira|tessa|fiona|victoria|susan|kate|stephanie|zira|hazel|aria|jenny|libby|sonia|natasha|clara)\b/i
const MALE = /\b(male|prabhat|rishi|aman|ravi|hemant|madhur|mohan|daniel|alex|tom|oliver|david|mark|guy|ryan|arthur|aaron|evan|nathan)\b/i
// macOS joke and effect voices, and engines that sound like machines.
const UNUSABLE = /^(albert|bad news|bahh|bells|boing|bubbles|cellos|deranged|good news|hysterical|jester|organ|superstar|trinoids|whisper|wobble|zarvox|fred|junior|kathy|ralph|eddy|flo|grandma|grandpa|reed|rocko|sandy|shelley)\b|espeak|pico/i

export const genderOfCode = (code) => {
  const c = String(code || '').toLowerCase()
  return (c.includes('male') && !c.includes('female')) || c.includes('_m_') ? 'm' : 'f'
}

export function genderOfVoice(voice) {
  const name = voice?.name || ''
  if (FEMALE.test(name)) return 'f'
  return MALE.test(name) ? 'm' : ''
}

/**
 * The best installed voice for ``language`` and ``gender``, or null when none speaks it.
 * @returns {{voice:object, indian:boolean, sameGender:boolean}|null}
 */
export function pickInterviewerVoice(voices, { language = 'en', gender = 'f' } = {}) {
  let best = null
  for (const voice of voices || []) {
    const lang = (voice.lang || '').toLowerCase().replace('_', '-')
    const indian = lang.endsWith('-in')
    // For English, an Indian voice of another language (Hindi reading English) keeps the accent.
    const speaks = lang.startsWith(language) || (language === 'en' && lang.startsWith('hi-') && genderOfVoice(voice))
    if (!speaks || UNUSABLE.test(voice.name || '')) continue
    const g = genderOfVoice(voice)
    const score = (g === gender ? 1000 : g ? 0 : 500)
      + (indian ? (lang.startsWith(language) ? 300 : 200) : lang.endsWith('-gb') ? 20 : 0)
      + (/natural|neural|premium|enhanced|siri/i.test(voice.name || '') ? 50 : 0)
      + (/compact|desktop/i.test(voice.name || '') ? -10 : 0)
    if (!best || score > best.score) best = { score, voice, indian, sameGender: g === gender }
  }
  return best && { voice: best.voice, indian: best.indian, sameGender: best.sameGender }
}

/**
 * Whether the desktop lobby must wait before Join. Hindi and Telugu need their download. English needs the
 * Indian voice, unless the computer has an Indian voice of the interviewer's gender or the candidate has
 * agreed to whatever voice it does have.
 */
export function voiceGate({ desktop, language, packReady, voices, voiceCode, accepted, canSpeak = true }) {
  if (!desktop || packReady === true) return { blocked: false }
  if (language !== 'en') return { blocked: true }
  const gender = genderOfCode(voiceCode)
  const pick = pickInterviewerVoice(voices, { language: 'en', gender })
  if (!canSpeak || accepted || (pick?.indian && pick.sameGender)) return { blocked: false }
  const wrong = []
  if (pick && !pick.sameGender) wrong.push(gender === 'f' ? 'not a woman\'s voice' : 'not a man\'s voice')
  if (pick && !pick.indian) wrong.push('not an Indian accent')
  return {
    blocked: true,
    offer: pick ? `${pick.voice.name} (${pick.voice.lang})` : 'your computer\'s default voice',
    wrong: wrong.join(', '),
  }
}
