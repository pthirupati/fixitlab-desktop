// Small input helpers shared by the two walkable halls (kept free of heavy imports).
export const PITCH_LIMIT = 1.25

/** Pure mouse-look integration. Returns clamped {yaw, pitch}. */
export function applyLook({ yaw, pitch }, movementX, movementY, look) {
  const s = look.sensitivity
  const yDir = look.invertY ? -1 : 1
  const nextYaw = yaw - movementX * s
  const nextPitch = pitch - movementY * s * (look.yScale ?? 1) * yDir
  return {
    yaw: nextYaw,
    pitch: Math.max(-PITCH_LIMIT, Math.min(PITCH_LIMIT, nextPitch)),
  }
}

/** True when a keystroke belongs to a text-entry surface rather than the game. */
export function isTypingTarget(target) {
  if (!target || typeof target !== 'object') return false
  const tag = (target.tagName || '').toUpperCase()
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  return Boolean(target.isContentEditable)
}
