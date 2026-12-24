// With loudspeakers (Bluetooth ones lag most) the end of the interviewer's own sentence can
// still be sounding when the microphone opens. Those words are not the candidate's answer.

const words = (text) => (text || '').toLowerCase().replace(/[^\p{L}\p{M}\p{N}\s]/gu, ' ').split(/\s+/).filter(Boolean)

/** True when what was heard is just the tail of the line the interviewer has finished saying. */
export function isEchoOfLine(heard, line) {
  const said = words(heard)
  if (!said.length || said.length > 12) return false
  if (said.length === 1 && /^(yes|no|ok|okay|हाँ|नहीं|అవును|లేదు)$/.test(said[0])) return false
  const tail = words(line).slice(-said.length)
  // A short answer that happens to repeat one of the closing words is not an echo.
  if (said.length < 3 && said.join('').length < 6) return false
  return tail.length === said.length && tail.every((w, i) => w === said[i])
}
