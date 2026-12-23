'use strict'
// Pure helpers so the policy is unit-testable without launching Electron.

/** Web links leave the app over https only (see isSupportMailto for email). */
function isSafeExternalUrl(url) {
  try {
    const u = new URL(url)
    return u.protocol === 'https:' && !!u.hostname
  } catch { return false }
}

/** Must match frontend/src/desktop/support.js. */
const SUPPORT_ADDRESSES = new Set([
  'fixitlab.techsupport@gmail.com', 'fixitlab.admin@gmail.com', 'piracy.fixitlab@gmail.com',
])

/** mailto: to one of our addresses, with at most a subject and body. No cc, bcc or attachments. */
function isSupportMailto(url) {
  try {
    const u = new URL(url)
    return u.protocol === 'mailto:' && SUPPORT_ADDRESSES.has(u.pathname)
      && [...u.searchParams.keys()].every((k) => k === 'subject' || k === 'body')
  } catch { return false }
}

/** The window may only ever show the local engine's origin. */
function isAppOrigin(url, port) {
  try {
    const u = new URL(url)
    return u.protocol === 'http:' && u.hostname === '127.0.0.1' && Number(u.port) === Number(port)
  } catch { return false }
}

/** window.open / target=_blank: app pages (and a blank page to print into) open as app windows. */
function windowOpenTarget(url, port) {
  if (url === 'about:blank' || isAppOrigin(url, port)) return 'window'
  if (isSafeExternalUrl(url) || isSupportMailto(url)) return 'external'
  return 'deny'
}

/** Permissions the page may request: microphone/camera for interviews, clipboard, fullscreen. Nothing else. */
const ALLOWED_PERMISSIONS = new Set(['media', 'fullscreen', 'clipboard-sanitized-write', 'clipboard-read'])
function isPermissionAllowed(permission, requestingUrl, port) {
  return ALLOWED_PERMISSIONS.has(permission) && isAppOrigin(requestingUrl, port)
}

module.exports = { isSafeExternalUrl, isSupportMailto, isAppOrigin, windowOpenTarget, isPermissionAllowed }
