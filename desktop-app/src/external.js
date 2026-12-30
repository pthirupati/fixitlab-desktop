'use strict'
// Leaving the app. Any script in a page can ask for a web address to be opened, and an address
// can carry data, so only the project's own pages and the few the app links to open directly;
// the person sees every other address in full and decides.

const { isSafeExternalUrl, isSupportMailto } = require('./security')

/** [host, path the address must be at or under] */
const KNOWN_PAGES = [
  ['github.com', '/pthirupati/fixitlab-desktop'],
  ['fixitlab-desktop.vercel.app', '/'],
  ['ai-learning-pink-five.vercel.app', '/'],
  ['ollama.com', '/download'],
  ['ai.google.dev', '/gemma/terms'],
  ['www.docker.com', '/'],
]

function isKnownPage(url) {
  if (!isSafeExternalUrl(url)) return false
  const u = new URL(url) // resolves ".." segments before the path is compared
  if (u.port || u.username || u.password) return false
  return KNOWN_PAGES.some(([host, path]) => u.hostname === host
    && (path === '/' || u.pathname === path || u.pathname.startsWith(path + '/')))
}

let asking = false

/** Resolves true if the address was opened. One question at a time: a loop cannot pile up dialogs. */
async function openExternal(url, { shell, dialog, win }) {
  if (isSupportMailto(url) || isKnownPage(url)) {
    await shell.openExternal(url)
    return true
  }
  if (!isSafeExternalUrl(url) || asking) return false
  asking = true
  try {
    const options = {
      type: 'question', buttons: ['Cancel', 'Open in browser'], defaultId: 0, cancelId: 0,
      message: `Open a page on ${new URL(url).hostname}?`,
      detail: url.length > 1500 ? `${url.slice(0, 1500)}… (${url.length} characters)` : url,
    }
    const { response } = await (win ? dialog.showMessageBox(win, options) : dialog.showMessageBox(options))
    if (response !== 1) return false
    await shell.openExternal(url)
    return true
  } finally {
    asking = false
  }
}

module.exports = { openExternal, isKnownPage }
