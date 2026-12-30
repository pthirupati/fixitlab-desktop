// The line editing every command line in the app shares (pure functions; the input and xterm consoles both use them).

/** Candidates for the word being typed, from a plain list of command words. */
export function wordCompleter(words) {
  return (before) => {
    const partial = before.split(/\s+/).pop()
    return { partial, candidates: words.filter((w) => w.startsWith(partial)) }
  }
}

function commonPrefix(list) {
  let prefix = list[0] || ''
  for (const item of list) {
    while (!item.startsWith(prefix)) prefix = prefix.slice(0, -1)
  }
  return prefix
}

/** Bash-style Tab: finish a unique word, else extend to the common prefix, else list the candidates. */
export function completeAt(line, cursor, complete) {
  const before = line.slice(0, cursor)
  const { partial, candidates } = complete(before)
  const found = [...new Set(candidates)].sort()
  if (!found.length) return { line, cursor, list: null }
  let word = commonPrefix(found)
  if (found.length === 1) word = /[/\\]$/.test(word) ? word : `${word} `
  else if (word.length <= partial.length) return { line, cursor, list: found }
  const head = before.slice(0, before.length - partial.length) + word
  return { line: head + line.slice(cursor), cursor: head.length, list: null }
}

/** Ctrl+A/E/U/K/W on a line: the new {line, cursor}, or null for any other key. */
export function controlEdit(key, line, cursor) {
  switch (key) {
    case 'a': return { line, cursor: 0 }
    case 'e': return { line, cursor: line.length }
    case 'u': return { line: line.slice(cursor), cursor: 0 }
    case 'k': return { line: line.slice(0, cursor), cursor }
    case 'w': {
      const head = line.slice(0, cursor).replace(/\S+\s*$/, '')
      return { line: head + line.slice(cursor), cursor: head.length }
    }
    default: return null
  }
}

/** The newest history entry older than `from` that contains `query`, or -1. */
export function searchHistory(history, query, from) {
  for (let i = Math.min(from, history.length) - 1; i >= 0; i -= 1) {
    if (history[i].includes(query)) return i
  }
  return -1
}
