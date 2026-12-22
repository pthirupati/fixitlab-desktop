/**
 * URL allow-listing for hrefs / redirects whose value comes from the server,
 * an LLM, tutorial/scenario content or an admin form.
 *
 * React does not block `javascript:` in `href` (it only warns), so any link fed
 * from data must pass through here. Allowed: http(s), mailto, and same-site
 * paths. Everything else (javascript:, data:, vbscript:, blob:, file:) yields
 * the fallback.
 */
const ALLOWED_PROTOCOLS = new Set(['http:', 'https:', 'mailto:'])

export function safeHref(value, fallback = '#') {
  if (typeof value !== 'string') return fallback
  // Browsers strip tab/CR/LF/NUL from URLs before parsing, so `java\tscript:`
  // is a real javascript: URL. Reject control characters outright.
  if (/[\u0000-\u001f\u007f]/.test(value)) return fallback
  const trimmed = value.trim()
  if (!trimmed) return fallback
  if (trimmed.startsWith('#')) return trimmed
  if (trimmed.startsWith('/') && !trimmed.startsWith('//') && !trimmed.startsWith('/\\')) return trimmed
  try {
    const u = new URL(trimmed)
    return ALLOWED_PROTOCOLS.has(u.protocol) ? trimmed : fallback
  } catch {
    return fallback
  }
}

/** Same as safeHref but only http(s) / same-site path: for window.location redirects. */
export function safeRedirectUrl(value, fallback = '/') {
  const href = safeHref(value, null)
  if (!href || href.startsWith('mailto:') || href.startsWith('#')) return fallback
  return href
}

/** Image src: http(s), same-site path, or inline raster data: URI. */
export function safeImgSrc(value, fallback = '') {
  if (typeof value === 'string' && /^data:image\/(png|jpe?g|gif|webp);/i.test(value.trim())) return value.trim()
  const href = safeHref(value, null)
  if (!href || href.startsWith('mailto:') || href.startsWith('#')) return fallback
  return href
}
