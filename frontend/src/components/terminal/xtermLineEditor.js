import { completeAt, controlEdit, searchHistory } from './lineEditing'

const ANSI = /\x1b\[[0-9;?]*[A-Za-z]/g // eslint-disable-line no-control-regex
const KEYS = /\x1b\[[0-9;]*[A-Za-z~]|\x1bO[A-Za-z]|\r\n|[\s\S]/g // eslint-disable-line no-control-regex

/**
 * Line editor for a console that drives its own xterm: cursor keys, Ctrl keys, history, Tab and multi-line paste.
 *
 * prompt() -> string (may carry colours), history() -> oldest-first array, complete -> see lineEditing,
 * run(line) may return a promise (of false to drop the rest of a pasted block), interrupt() is Ctrl+C while a command runs. Returns the onData handler.
 */
export function xtermLineEditor(term, { prompt, history, complete, run, interrupt }) {
  let line = ''
  let cursor = 0
  let index = null
  let query = null
  let drawnRow = 0 // rows between the prompt's first row and the cursor, so a wrapped line redraws in place
  let running = false
  let queue = []

  const width = () => Math.max(1, term.cols || 80)
  const promptLength = () => prompt().replace(ANSI, '').length

  const redraw = () => {
    const cols = width()
    const end = promptLength() + line.length
    const at = promptLength() + cursor
    let out = `${drawnRow ? `\x1b[${drawnRow}A` : ''}\r\x1b[J${prompt()}${line}`
    if (end && end % cols === 0) out += '\r\n' // the terminal has not wrapped yet: make the next row real
    const up = Math.floor(end / cols) - Math.floor(at / cols)
    out += `${up ? `\x1b[${up}A` : ''}\r${at % cols ? `\x1b[${at % cols}C` : ''}`
    drawnRow = Math.floor(at / cols)
    term.write(out)
  }

  const fresh = () => {
    line = ''
    cursor = 0
    index = null
    drawnRow = 0
    term.write(`\r\n${prompt()}`)
  }

  const submit = async () => {
    const text = line
    cursor = line.length
    redraw()
    term.write('\r\n')
    line = ''
    cursor = 0
    index = null
    drawnRow = 0
    if (text.trim()) {
      running = true
      try {
        if ((await run(text)) === false) queue = []
      } finally {
        running = false
      }
    }
    fresh()
  }

  const set = (text, at = text.length) => {
    line = text
    cursor = at
    redraw()
  }

  const key = async (k) => {
    const list = history()
    if (k !== '\x12') query = null
    if (k === '\r' || k === '\r\n' || k === '\n') return submit()
    if (k === '\x7f' || k === '\b') { if (cursor) set(line.slice(0, cursor - 1) + line.slice(cursor), cursor - 1); return }
    if (k === '\x1b[3~' || (k === '\x04' && line)) { set(line.slice(0, cursor) + line.slice(cursor + 1), cursor); return }
    if (k === '\x1b[D' || k === '\x02') { if (cursor) set(line, cursor - 1); return }
    if (k === '\x1b[C' || k === '\x06') { if (cursor < line.length) set(line, cursor + 1); return }
    if (k === '\x1b[H' || k === '\x1bOH' || k === '\x1b[1~') { set(line, 0); return }
    if (k === '\x1b[F' || k === '\x1bOF' || k === '\x1b[4~') { set(line); return }
    if (k === '\x1b[A' || k === '\x1b[B') {
      const at = index ?? list.length
      const next = Math.max(0, Math.min(list.length, at + (k === '\x1b[A' ? -1 : 1)))
      if (next === at) return
      index = next
      set(list[next] ?? '')
      return
    }
    if (k === '\x12') {
      if (query === null) { query = line; index = list.length }
      const found = searchHistory(list, query, index ?? list.length)
      if (found >= 0) { index = found; set(list[found]) }
      return
    }
    if (k === '\x0c') { term.write('\x1b[2J\x1b[H'); drawnRow = 0; redraw(); return }
    if (k === '\t') {
      if (!complete) return
      const result = completeAt(line, cursor, complete)
      if (result.list) {
        term.write(`\r\n${result.list.join('  ')}\r\n`)
        drawnRow = 0
        redraw()
      } else set(result.line, result.cursor)
      return
    }
    if (k.length === 1 && k < ' ') {
      const edit = controlEdit(String.fromCharCode(k.charCodeAt(0) + 96), line, cursor)
      if (edit) set(edit.line, edit.cursor)
      return
    }
    if (k.startsWith('\x1b')) return // a key with no meaning here is ignored
    line = line.slice(0, cursor) + k + line.slice(cursor)
    cursor += k.length
    if (cursor === line.length && (promptLength() + cursor) % width()) {
      drawnRow = Math.floor((promptLength() + cursor) / width())
      term.write(k)
    } else redraw()
  }

  const drain = async () => {
    while (queue.length && !running) {
      await key(queue.shift())
    }
  }

  return (data) => {
    const keys = data.match(KEYS) || []
    for (const k of keys) {
      if (k === '\x03') {
        queue = []
        if (running) interrupt?.()
        else { term.write('^C'); fresh() }
      } else queue.push(k)
    }
    return drain()
  }
}
