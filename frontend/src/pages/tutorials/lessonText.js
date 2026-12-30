// Pure helpers for how a tutorial section is displayed.

/**
 * A fenced shell block that shows a session ("$ command" lines followed by what they printed).
 * Every line is kept, in order. A block without "$ " lines is a script: its "#" comments are
 * not prompts, so it returns null and is shown as code.
 */
export function shellSession(lines) {
  if (!lines.some((l) => l.startsWith('$ '))) return null
  let continued = false
  const rows = lines.map((text) => {
    const command = continued || text.startsWith('$ ')
    continued = command && text.endsWith('\\')
    return { text, command }
  })
  const copyText = rows.filter((r) => r.command).map((r) => r.text.replace(/^\$ /, '')).join('\n')
  return { rows, copyText }
}

/** A section body usually opens by repeating its own heading, which the card already shows. */
export function withoutRepeatedHeading(body, heading) {
  const [first, ...rest] = (body || '').split('\n')
  return first.trim() === `## ${heading}` ? rest.join('\n') : body || ''
}
