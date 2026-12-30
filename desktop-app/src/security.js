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
  'fixitlab.techsupport@gmail.com', 'fixitlab.admin@gmail.com',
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

/**
 * window.open / target=_blank. One app window is the rule: links to app pages move the window that
 * asked. Two cases need a second one: a blank page to print into, and the practical lab opened
 * during an interview, which must not replace the running interview.
 */
function windowOpenTarget(url, port, openerUrl = '') {
  if (url === 'about:blank') return 'window'
  if (isAppOrigin(url, port)) {
    const lab = new URL(url).pathname.startsWith('/lab/')
    const fromInterview = isAppOrigin(openerUrl, port) && new URL(openerUrl).pathname.startsWith('/interviews/')
    return lab && fromInterview ? 'window' : 'navigate'
  }
  if (isSafeExternalUrl(url) || isSupportMailto(url)) return 'external'
  return 'deny'
}

/** Permissions the page may request: microphone/camera (interview pages only),
 *  copying, fullscreen, and mouse capture for the 3D datacenter. Nothing else. */
const ALLOWED_PERMISSIONS = new Set(['media', 'fullscreen', 'pointerLock', 'clipboard-sanitized-write'])

/** `pageUrl` is what the window shows, where it is known: a frame cannot borrow an interview page's address. */
function isPermissionAllowed(permission, requestingUrl, port, pageUrl = '') {
  if (!ALLOWED_PERMISSIONS.has(permission) || !isAppOrigin(requestingUrl, port)) return false
  if (permission !== 'media') return true
  // The permission check is given only an origin; the page the window shows then says where it is.
  const where = pageUrl || requestingUrl
  return isAppOrigin(where, port) && new URL(where).pathname.split('/')[1] === 'interviews'
}

/**
 * The headers of a request to the engine, with the launch token. A frame with no origin of its own
 * (the sandbox learner code runs in, previews) says "Origin: null" and never gets it.
 */
function withLaunchToken(requestHeaders, token) {
  const opaque = Object.entries(requestHeaders).some(([k, v]) => k.toLowerCase() === 'origin' && v === 'null')
  return opaque ? requestHeaders : { ...requestHeaders, 'X-FixItLab-Token': token }
}

module.exports = { withLaunchToken, isSafeExternalUrl, isSupportMailto, isAppOrigin, windowOpenTarget, isPermissionAllowed }
