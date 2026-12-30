// Settings every xterm console shares, kept in this browser.

const KEY = 'fixitlab.terminal.prefs'
const EVENT = 'fixitlab:terminal-prefs'

export const SCROLLBACK_SIZES = [1000, 5000, 10000, 50000]
export const CURSOR_STYLES = ['block', 'bar', 'underline']
export const MIN_FONT = 9
export const MAX_FONT = 20

/** null means "as the console sets it". */
const DEFAULTS = { fontSize: null, cursorStyle: null, cursorBlink: true, scrollback: 5000, screenReader: false }

export function loadTerminalPrefs() {
  let saved = {}
  try { saved = JSON.parse(window.localStorage.getItem(KEY)) || {} } catch { /* no storage, or not JSON */ }
  const prefs = { ...DEFAULTS }
  if (Number.isFinite(saved.fontSize)) prefs.fontSize = Math.max(MIN_FONT, Math.min(MAX_FONT, saved.fontSize))
  if (CURSOR_STYLES.includes(saved.cursorStyle)) prefs.cursorStyle = saved.cursorStyle
  if (typeof saved.cursorBlink === 'boolean') prefs.cursorBlink = saved.cursorBlink
  if (SCROLLBACK_SIZES.includes(saved.scrollback)) prefs.scrollback = saved.scrollback
  if (typeof saved.screenReader === 'boolean') prefs.screenReader = saved.screenReader
  return prefs
}

export function saveTerminalPrefs(patch) {
  const next = { ...loadTerminalPrefs(), ...patch }
  try { window.localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* private mode: lasts for this page */ }
  window.dispatchEvent(new CustomEvent(EVENT, { detail: next }))
  return next
}

/** Calls `listener(prefs)` on every change; returns the unsubscribe function. */
export function onTerminalPrefs(listener) {
  const handle = (e) => listener(e.detail)
  window.addEventListener(EVENT, handle)
  return () => window.removeEventListener(EVENT, handle)
}

/** The xterm options for these preferences, over the console's own font size and cursor. */
export function xtermPrefs(prefs, { fontSize = 13, cursorStyle = 'block' } = {}) {
  return {
    fontSize: prefs.fontSize ?? fontSize,
    cursorStyle: prefs.cursorStyle ?? cursorStyle,
    cursorBlink: prefs.cursorBlink,
    scrollback: prefs.scrollback,
    screenReaderMode: prefs.screenReader,
  }
}

/** Keeps a live terminal in step with the preferences; returns the unsubscribe function. */
export function followTerminalPrefs(term, own, after) {
  return onTerminalPrefs((prefs) => {
    Object.entries(xtermPrefs(prefs, own)).forEach(([key, value]) => {
      if (term.options) term.options[key] = value
    })
    after?.()
  })
}
