import { useRef } from 'react'
import { completeAt, controlEdit, searchHistory } from './lineEditing'

/**
 * Shell keys for a console whose command line is an <input> or <textarea>.
 *
 * Returns {onKeyDown, onPaste}. onKeyDown returns true when it used the key, so a console can chain its own handling.
 *
 * history: oldest first. complete(textBeforeCursor) -> {partial, candidates}. onList(candidates) shows several matches.
 * onCancel(line) is Ctrl+C, onClear is Ctrl+L, onEOF is Ctrl+D on an empty line, onLines(lines) runs a pasted block.
 */
export function useTerminalKeys({ value, setValue, history = [], complete, onList, onCancel, onClear, onEOF, onLines }) {
  const recall = useRef({ index: null, draft: '', query: null })

  const place = (input, text, cursor = text.length) => {
    setValue(text)
    requestAnimationFrame(() => input?.setSelectionRange?.(cursor, cursor))
  }

  const onKeyDown = (e) => {
    const input = e.target
    const state = recall.current
    const cursor = input.selectionStart ?? value.length
    const ctrl = e.ctrlKey && !e.metaKey && !e.altKey
    const key = ctrl ? e.key.toLowerCase() : e.key
    const handled = () => { e.preventDefault(); return true }
    if (!(ctrl && key === 'r') && key !== 'Control') state.query = null

    if (!ctrl && (key === 'ArrowUp' || key === 'ArrowDown')) {
      if (value.includes('\n')) return false // the arrows move inside a multi-line command
      const at = state.index === null || state.index > history.length ? history.length : state.index
      if (at === history.length) state.draft = value
      const next = Math.max(0, Math.min(history.length, at + (key === 'ArrowUp' ? -1 : 1)))
      if (next === at) return handled()
      state.index = next
      place(input, next === history.length ? state.draft : history[next])
      return handled()
    }
    if (key === 'Enter') {
      state.index = null
      return false
    }
    if (key === 'Tab' && !e.shiftKey && !ctrl) {
      if (!complete || !value.trim()) return false // an empty line lets Tab move the focus on
      const result = completeAt(value, cursor, complete)
      if (result.list) onList?.(result.list)
      else place(input, result.line, result.cursor)
      return handled()
    }
    if (!ctrl) return false
    // utils/consoleKeys has already deleted the word where the browser would have closed the window on Ctrl+W.
    if (key === 'w' && e.defaultPrevented) return true
    if (key === 'c') {
      if (input.selectionStart !== input.selectionEnd) return false // copy the selection
      state.index = null
      onCancel?.(value)
      setValue('')
      return handled()
    }
    if (key === 'l') { onClear?.(); return handled() }
    if (key === 'd') {
      if (!value) onEOF?.()
      else place(input, value.slice(0, cursor) + value.slice(cursor + 1), cursor)
      return handled()
    }
    if (key === 'r') {
      if (state.query === null) { state.query = value; state.index = history.length }
      const found = searchHistory(history, state.query, state.index)
      if (found >= 0) { state.index = found; place(input, history[found]) }
      return handled()
    }
    const edit = controlEdit(key, value, cursor)
    if (!edit) return false
    place(input, edit.line, edit.cursor)
    return handled()
  }

  // An <input> would glue pasted lines together: run them one after another instead.
  const onPaste = (e) => {
    const text = e.clipboardData?.getData('text') ?? ''
    if (!onLines || !/[\r\n]/.test(text.replace(/[\r\n]+$/, ''))) return
    e.preventDefault()
    const input = e.target
    const lines = (value.slice(0, input.selectionStart ?? value.length) + text).split(/\r\n|\r|\n/)
    const rest = lines.pop()
    setValue(rest + value.slice(input.selectionEnd ?? value.length))
    onLines(lines.filter((l) => l.trim()))
  }

  return { onKeyDown, onPaste }
}
