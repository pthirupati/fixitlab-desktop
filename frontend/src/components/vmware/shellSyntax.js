// How bash reads a command line: quotes, escapes, operators and redirections, for the in-browser guest shell.

/** Walk `text`, calling `visit(index, quoted)` for each character; quoted is true inside quotes or after a backslash. */
function scan(text, visit) {
  let quote = ''
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (ch === '\\' && quote !== "'") {
      visit(i, true)
      if (i + 1 < text.length) visit(i + 1, true)
      i += 1
    } else if (quote) {
      visit(i, true)
      if (ch === quote) quote = ''
    } else if (ch === "'" || ch === '"') {
      quote = ch
      visit(i, true)
    } else {
      i += visit(i, false) || 0
    }
  }
}

/** The line without an unquoted comment. */
export function stripComment(line) {
  let end = line.length
  scan(line, (i, quoted) => {
    if (!quoted && end === line.length && line[i] === '#' && (i === 0 || /[\s;&|]/.test(line[i - 1]))) end = i
  })
  return line.slice(0, end).trimEnd()
}

function splitOn(line, operators) {
  const parts = []
  let start = 0
  let op = ''
  scan(line, (i, quoted) => {
    if (quoted) return 0
    const found = operators.find((o) => line.startsWith(o, i))
    // `|` must not eat half of `||`, nor split `>|`.
    if (!found || (found === '|' && (line[i + 1] === '|' || line[i - 1] === '|' || line[i - 1] === '>'))) return 0
    parts.push({ op, text: line.slice(start, i).trim() })
    op = found
    start = i + found.length
    return found.length - 1
  })
  parts.push({ op, text: line.slice(start).trim() })
  return parts
}

/** `a && b; c` as [{op: '', text: 'a'}, {op: '&&', text: 'b'}, {op: ';', text: 'c'}]. */
export function splitList(line) {
  return splitOn(line, ['&&', '||', ';']).filter((p) => p.text)
}

export function splitPipes(line) {
  return splitOn(line, ['|']).map((p) => p.text).filter(Boolean)
}

/** Take the redirections off one command: {command, stdout, stderr, stdin}. */
export function parseRedirects(segment) {
  const found = []
  scan(segment, (i, quoted) => {
    if (quoted) return 0
    const m = /^(2>&1|>&2|&>>|&>|2>>|2>|1>>|1>|>>|>|<(?!<))/.exec(segment.slice(i))
    if (!m) return 0
    const op = m[1]
    // `2>` is a redirection of stderr only when the 2 stands alone.
    if (/^[12]/.test(op) && i > 0 && !/\s/.test(segment[i - 1])) return 0
    let end = i + op.length
    let target = ''
    if (op !== '2>&1' && op !== '>&2') {
      const t = /^\s*("[^"]*"|'[^']*'|[^\s<>|&;]+)/.exec(segment.slice(end))
      if (!t) return 0
      target = t[1].replace(/^(["'])(.*)\1$/, '$2')
      end += t[0].length
    }
    found.push({ op, target, start: i, end })
    return end - i - 1
  })
  const result = { command: segment, stdout: null, stderr: null, stdin: null }
  for (const { op, target } of found) {
    const file = { path: target, append: op.endsWith('>>') }
    if (op === '<') result.stdin = target
    else if (op === '2>&1') result.stderr = result.stdout || { toStdout: true }
    else if (op === '>&2') result.stdout = result.stderr || { toStderr: true }
    else if (op.startsWith('&')) result.stdout = result.stderr = file
    else if (op.startsWith('2')) result.stderr = file
    else result.stdout = file
  }
  for (const { start, end } of [...found].reverse()) result.command = result.command.slice(0, start) + result.command.slice(end)
  result.command = result.command.trim()
  return result
}

/**
 * The words of one command with quotes removed and variables expanded (never inside single quotes).
 * `glob(pattern)` returns the matching names of an unquoted pattern, or an empty list.
 */
export function shellWords(command, { env = {}, expand = true, glob } = {}) {
  const words = []
  let word = ''
  let started = false
  let quote = ''
  let pattern = false
  const finish = () => {
    if (started) {
      const matches = pattern && glob ? glob(word) : []
      words.push(...(matches.length ? matches : [word]))
    }
    word = ''
    started = false
    pattern = false
  }
  const variable = (i) => {
    const m = /^\$(?:\{(\w+|\?)\}|(\w+|\?))/.exec(command.slice(i))
    const name = m && (m[1] || m[2])
    if (!expand || !m || (name !== '?' && env[name] === undefined)) return 0
    word += String(env[name] ?? '')
    started = true
    return m[0].length
  }
  for (let i = 0; i < command.length; i += 1) {
    const ch = command[i]
    if (quote === "'") {
      if (ch === "'") quote = ''
      else word += ch
    } else if (ch === '\\' && i + 1 < command.length) {
      const next = command[i + 1]
      word += quote === '"' && !'"\\$`'.includes(next) ? ch + next : next
      started = true
      i += 1
    } else if (ch === '$' && variable(i)) {
      i += /^\$(\{[^}]*\}|\w+|\?)/.exec(command.slice(i))[0].length - 1
    } else if (quote) {
      if (ch === quote) quote = ''
      else word += ch
    } else if (ch === "'" || ch === '"') {
      quote = ch
      started = true
    } else if (/\s/.test(ch)) {
      finish()
    } else {
      if (ch === '*' || ch === '?') pattern = true
      word += ch
      started = true
    }
  }
  finish()
  return words
}

/** A glob word as a RegExp for one path component. */
export function globRegExp(pattern) {
  const source = pattern.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.')
  return new RegExp(`^${source}$`)
}

const ERROR_LINE = /(No such file or directory|Permission denied|command not found|cannot (access|open|create|remove|stat)|Is a directory|Not a directory)/

/** The guest shell returns one list of lines: error messages are the ones bash would send to stderr. */
export function divertStreams(lines, redirects) {
  const toOut = []
  const toFile = new Map()
  const send = (line, target) => {
    if (!target || target.toStdout || target.toStderr) return toOut.push(line)
    if (!toFile.has(target)) toFile.set(target, [])
    return toFile.get(target).push(line)
  }
  for (const line of lines) {
    if (ERROR_LINE.test(line)) send(line, redirects.stderr?.toStdout ? redirects.stdout : redirects.stderr)
    else send(line, redirects.stdout)
  }
  for (const target of [redirects.stdout, redirects.stderr]) {
    if (target?.path && !toFile.has(target)) toFile.set(target, [])
  }
  return { toTerminal: toOut, toFile }
}
