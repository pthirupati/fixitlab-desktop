'use strict'
// Remembers the window's size and place between launches.
const fs = require('node:fs')

const DEFAULTS = { width: 1360, height: 860 }
const MIN = { width: 980, height: 640 }

const int = (v) => (Number.isInteger(v) ? v : null)

/** Bounds to open with. A position is used only if the title bar would be on a connected screen. */
function restoreBounds(saved, workAreas) {
  const s = saved && typeof saved === 'object' ? saved : {}
  const width = Math.max(int(s.width) ?? DEFAULTS.width, MIN.width)
  const height = Math.max(int(s.height) ?? DEFAULTS.height, MIN.height)
  const out = { width, height, maximized: s.maximized === true, fullscreen: s.fullscreen === true }
  const x = int(s.x), y = int(s.y)
  const visible = x !== null && y !== null && workAreas.some((a) =>
    x + width - 100 > a.x && x + 100 < a.x + a.width && y >= a.y - 10 && y + 40 < a.y + a.height)
  return visible ? { ...out, x, y } : out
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

module.exports = { restoreBounds, load, save, track, keepZoom, zoomLevel, DEFAULTS, MIN }
