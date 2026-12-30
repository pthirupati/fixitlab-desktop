/** A screen with work in progress can ask before the app leaves it. */
let guard = null

export function setLeaveGuard(fn) {
  guard = fn
  return () => { if (guard === fn) guard = null }
}

export function leaveThen(go) {
  if (guard) guard(go)
  else go()
}
