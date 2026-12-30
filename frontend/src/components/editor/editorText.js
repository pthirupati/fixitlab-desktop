/** Text rules shared by the vim and nano modes, kept free of CodeMirror so they can be tested directly. */

/** A file ends in a newline; the buffer does not show it, as in vim. */
export function toBuffer(content) {
  const text = String(content ?? '').replace(/\r\n/g, '\n')
  return text.endsWith('\n') ? text.slice(0, -1) : text
}

export function toFile(buffer, original) {
  if (buffer === '' && !original) return ''
  return `${buffer}\n`
}

export const countLines = (text) => (text ? text.replace(/\n$/, '').split('\n').length : 0)
export const countBytes = (text) => new TextEncoder().encode(text || '').length

export function openedMessage({ path, content, isNew, readonly }) {
  const name = `"${path}"`
  if (isNew) return `${name} [New]`
  const flag = readonly ? ' [readonly]' : ''
  return `${name}${flag} ${countLines(content)}L, ${countBytes(content)}B`
}

export function writtenMessage(path, content, isNew) {
  return `"${path}"${isNew ? ' [New]' : ''} ${countLines(content)}L, ${countBytes(content)}B written`
}

/** vim's ruler: "line,column  Top|Bot|All|NN%". */
export function ruler(line, column, first, last, total) {
  let where = 'All'
  if (first > 1 || last < total) {
    if (first <= 1) where = 'Top'
    else if (last >= total) where = 'Bot'
    else where = `${Math.round(((first - 1) / Math.max(1, total - (last - first + 1))) * 100)}%`
  }
  return `${line},${column}   ${where}`
}

export function modeLabel(mode, subMode) {
  if (mode === 'insert') return '-- INSERT --'
  if (mode === 'replace') return '-- REPLACE --'
  if (mode === 'visual') {
    if (subMode === 'linewise') return '-- VISUAL LINE --'
    if (subMode === 'blockwise') return '-- VISUAL BLOCK --'
    return '-- VISUAL --'
  }
  return ''
}

/** Line numbers (1-based) of `a` that are not part of the longest common subsequence with `b`. */
export function differingLines(a, b) {
  const x = a.split('\n')
  const y = b.split('\n')
  if (x.length * y.length > 4_000_000) return []
  const table = Array.from({ length: x.length + 1 }, () => new Uint16Array(y.length + 1))
  for (let i = x.length - 1; i >= 0; i -= 1) {
    for (let j = y.length - 1; j >= 0; j -= 1) {
      table[i][j] = x[i] === y[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1])
    }
  }
  const out = []
  let i = 0
  let j = 0
  while (i < x.length) {
    if (j < y.length && x[i] === y[j]) {
      i += 1
      j += 1
    } else if (j >= y.length || table[i + 1][j] >= table[i][j + 1]) {
      out.push(i + 1)
      i += 1
    } else j += 1
  }
  return out
}
