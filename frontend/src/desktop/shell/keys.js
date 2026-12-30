/** Terminals and code editors own their keys; a shortcut must not reach over them. */
export function inOwnKeyArea(target) {
  return !!target?.closest?.('.xterm, .cm-editor, [data-own-keys]')
}

export function isTyping(target) {
  return /^(INPUT|TEXTAREA|SELECT)$/.test(target?.tagName) || !!target?.isContentEditable
}

/** The app action a key press asks for, or null. */
export function actionForKey(e) {
  if (e.defaultPrevented || inOwnKeyArea(e.target)) return null
  const command = e.metaKey || e.ctrlKey
  const key = (e.key || '').toLowerCase()
  if (command && !e.altKey && e.shiftKey && key === 'p') return 'palette'
  if (command && !e.altKey && !e.shiftKey && key === 'f') return 'find'
  if (isTyping(e.target) || e.shiftKey) return null
  if (e.altKey && !command && key === 'arrowleft') return 'back'
  if (e.altKey && !command && key === 'arrowright') return 'forward'
  if (e.metaKey && !e.altKey && key === '[') return 'back'
  if (e.metaKey && !e.altKey && key === ']') return 'forward'
  return null
}
