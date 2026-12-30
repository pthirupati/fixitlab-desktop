// Find in an xterm's scrollback, without an add-on: matches carry over wrapped rows.

/** Every match as {row, col, length}, oldest first. Case is ignored. */
export function findMatches(term, query) {
  const buffer = term?.buffer?.active
  const needle = String(query || '').toLowerCase()
  if (!buffer || !needle) return []
  const matches = []
  let text = ''
  let start = 0
  const flush = () => {
    const hay = text.toLowerCase()
    for (let at = hay.indexOf(needle); at >= 0; at = hay.indexOf(needle, at + needle.length)) {
      matches.push({ row: start + Math.floor(at / term.cols), col: at % term.cols, length: needle.length })
    }
    text = ''
  }
  for (let row = 0; row < buffer.length; row += 1) {
    const line = buffer.getLine(row)
    if (!line?.isWrapped) {
      flush()
      start = row
    }
    text += line?.translateToString(false) ?? ''
  }
  flush()
  return matches
}

export function showMatch(term, match) {
  term.select(match.col, match.row, match.length)
  term.scrollToLine(Math.max(0, match.row - Math.floor(term.rows / 2)))
}
