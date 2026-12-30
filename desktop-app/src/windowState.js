'use strict'
// Remembers the window's size and place between launches.
const fs = require('node:fs')

const DEFAULTS = { width: 1360, height: 860 }
const MIN = { width: 980, height: 640 }

const int = (v) => (Number.isInteger(v) ? v : null)

/** The smallest size the window may take on a screen: MIN, or the whole work area where that is smaller. */
const minSize = (area) => ({
  width: Math.min(MIN.width, area?.width ?? MIN.width),
  height: Math.min(MIN.height, area?.height ?? MIN.height),
})

/** The work area a rectangle is on (its title bar is reachable there), if any. */
const areaOf = (r, workAreas) => workAreas.find((a) =>
  r.x + r.width - 100 > a.x && r.x + 100 < a.x + a.width && r.y >= a.y - 10 && r.y + 40 < a.y + a.height)

/**
 * Bounds to open with. A position is used only if the title bar would be on a connected screen, and the
 * window is never larger than that screen (scaled displays can be smaller than MIN).
 */
function restoreBounds(saved, workAreas) {
  const s = saved && typeof saved === 'object' ? saved : {}
  let width = Math.max(int(s.width) ?? DEFAULTS.width, MIN.width)
  let height = Math.max(int(s.height) ?? DEFAULTS.height, MIN.height)
  let x = int(s.x), y = int(s.y)
  const home = x !== null && y !== null ? areaOf({ x, y, width, height }, workAreas) : undefined
  const area = home ?? workAreas[0]
  if (area && width > area.width) {
    width = area.width
    if (home) x = area.x
  }
  if (area && height > area.height) {
    height = area.height
    if (home) y = area.y
  }
  const out = { width, height, maximized: s.maximized === true, fullscreen: s.fullscreen === true }
  return home ? { ...out, x, y } : out
}

function load(file) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')) } catch { return null }
}

/** Saves the normal (not maximised) size, so un-maximising next time goes back to it. */
function save(file, win) {
  try {
    const state = { ...win.getNormalBounds(), maximized: win.isMaximized(), fullscreen: win.isFullScreen() }
    fs.writeFileSync(file, JSON.stringify(state))
  } catch { /* a window size is not worth failing over */ }
}

/** Save shortly after the window stops moving, and on close. */
function track(file, win) {
  let timer = null
  const later = () => { clearTimeout(timer); timer = setTimeout(() => { if (!win.isDestroyed()) save(file, win) }, 500) }
  for (const event of ['resize', 'move', 'maximize', 'unmaximize', 'enter-full-screen', 'leave-full-screen']) win.on(event, later)
  win.on('close', () => { clearTimeout(timer); save(file, win) })
}

/** A zoom level worth applying, or 0 (actual size). */
const zoomLevel = (saved) => (Number.isFinite(saved?.level) && Math.abs(saved.level) <= 5 ? saved.level : 0)

/** Apply the remembered zoom and save it as it changes (the menu shortcuts do not report it). */
function keepZoom(file, contents) {
  let level = zoomLevel(load(file))
  contents.setZoomLevel(level)
  const timer = setInterval(() => {
    if (contents.isDestroyed()) return clearInterval(timer)
    const now = contents.getZoomLevel()
    if (now === level) return
    level = now
    try { fs.writeFileSync(file, JSON.stringify({ level })) } catch { /* not worth failing over */ }
  }, 2000)
  timer.unref?.()
}

module.exports = { restoreBounds, minSize, load, save, track, keepZoom, zoomLevel, DEFAULTS, MIN }
