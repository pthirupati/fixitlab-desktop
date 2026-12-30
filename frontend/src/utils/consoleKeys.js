/**
 * Ctrl+R and Ctrl+W are shell keys (history search, delete word). In a command line that is a plain input they would
 * instead reload the app or close its window on Windows and Linux, and throw the session away.
 */
const CONSOLE_INPUT = '[data-console-input], [data-testid$="terminal-input"], [aria-label*="command" i], [aria-label="SQL statement"]'

export function deleteWordBefore(value, caret) {
  const head = value.slice(0, caret).replace(/\S*\s*$/, '')
  return { value: head + value.slice(caret), caret: head.length }
}

export function onConsoleKey(event, platform = navigator.platform) {
  if (event.defaultPrevented || !event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return
  if (/mac|iphone|ipad/i.test(platform || '')) return   // the app's own shortcuts use Cmd there
  const input = event.target
  if (!input?.matches?.('input, textarea') || !input.matches(CONSOLE_INPUT)) return
  const key = String(event.key).toLowerCase()
  if (key !== 'r' && key !== 'w') return
  event.preventDefault()
  if (key !== 'w' || input.readOnly || input.disabled) return
  const next = deleteWordBefore(input.value, input.selectionStart ?? input.value.length)
  // React only notices a value set through the element's own setter followed by an input event
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value').set.call(input, next.value)
  input.setSelectionRange(next.caret, next.caret)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

export function installConsoleKeys(target = window) {
  const listener = (event) => onConsoleKey(event)
  // capture: several consoles stop propagation of their own keys
  target.addEventListener('keydown', listener, true)
  return () => target.removeEventListener('keydown', listener, true)
}
