'use strict'
// Chromium slows timers and stops animation frames in a hidden or minimised window. The app wants
// that everywhere except an interview, which times the end of an answer while the window may be covered.

function needsFullSpeed(url) {
  try { return new URL(url).pathname.startsWith('/interviews/') } catch { return false }
}

/** Keeps a window's background throttling in step with the page it shows (full loads and route changes). */
function followRoute(contents) {
  const apply = (url) => contents.setBackgroundThrottling(!needsFullSpeed(url))
  contents.on('did-navigate', (_e, url) => apply(url))
  contents.on('did-navigate-in-page', (_e, url, isMainFrame) => { if (isMainFrame) apply(url) })
}

module.exports = { needsFullSpeed, followRoute }
