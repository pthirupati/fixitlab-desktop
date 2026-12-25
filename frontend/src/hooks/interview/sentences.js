// Splitting a reply into sentences to speak. A dot only ends a sentence when a space follows it,
// so "node.js", "3.5" and "ci.yml" stay whole, and so do "e.g.", "i.e." and "Dr.".

const ABBREVIATION = /(?:^|[\s(])(?:e\.g|i\.e|etc|vs|mr|mrs|ms|dr|approx|fig|inc)\.$/i

export function splitSentences(text) {
  const clean = (text || '').replace(/\s+/g, ' ').trim()
  if (!clean) return []
  const out = []
  for (const part of clean.split(/(?<=[.!?।]["')\]]*)\s+|(?<=।)(?=[^\s"')\]])/)) {
    if (out.length && ABBREVIATION.test(out[out.length - 1])) out[out.length - 1] += ` ${part}`
    else if (part) out.push(part)
  }
  return out
}
