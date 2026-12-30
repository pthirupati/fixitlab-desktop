/**
 * Decorative animations never end, and each one keeps the graphics chip drawing: on a screen nobody is touching that was
 * a quarter of a processor core. After a few seconds without input, or when the window loses focus, `fx-rest` on <html>
 * pauses them (styles/index.css); the next movement or key starts them again.
 */
export const REST_AFTER_MS = 12_000
const WAKE = ['pointermove', 'pointerdown', 'keydown', 'wheel', 'scroll', 'touchstart', 'focus']

export function restWhenIdle(win = window, after = REST_AFTER_MS) {
  const root = win.document.documentElement
  let timer = null
  let restAt = 0
  // An interview is watched and listened to without touching anything: the speaking avatar must keep moving.
  const rest = () => { if (!win.location.pathname.startsWith('/interviews/')) root.classList.add('fx-rest') }
  // Pointer moves arrive many times a second: only the time is noted, and one timer checks it.
  const check = () => {
    const left = restAt - Date.now()
    if (left > 0) { timer = win.setTimeout(check, left); return }
    timer = null
    rest()
  }
  const wake = () => {
    root.classList.remove('fx-rest')
    restAt = Date.now() + after
    if (timer === null) timer = win.setTimeout(check, after)
  }
  WAKE.forEach((name) => win.addEventListener(name, wake, { capture: true, passive: true }))
  win.addEventListener('blur', rest)
  wake()
  return () => {
    WAKE.forEach((name) => win.removeEventListener(name, wake, { capture: true }))
    win.removeEventListener('blur', rest)
    win.clearTimeout(timer)
    root.classList.remove('fx-rest')
  }
}
