'use strict'
// Pure helpers so the policy is unit-testable without launching Electron.

/** Only https links leave the app (opened in the user's browser). Everything else is refused. */
function isSafeExternalUrl(url) {
  try {
    const u = new URL(url)
    return u.protocol === 'https:' && !!u.hostname
  } catch { return false }
}

/** The window may only ever show the local engine's origin. */
function isAppOrigin(url, port) {
  try {
    const u = new URL(url)
    return u.protocol === 'http:' && u.hostname === '127.0.0.1' && Number(u.port) === Number(port)
  } catch { return false }
}

/** Permissions the page may request: microphone/camera for interviews, clipboard, fullscreen. Nothing else. */
const ALLOWED_PERMISSIONS = new Set(['media', 'fullscreen', 'clipboard-sanitized-write', 'clipboard-read', 'notifications'])
function isPermissionAllowed(permission, requestingUrl, port) {
  return ALLOWED_PERMISSIONS.has(permission) && isAppOrigin(requestingUrl, port)
}

module.exports = { isSafeExternalUrl, isAppOrigin, isPermissionAllowed }
