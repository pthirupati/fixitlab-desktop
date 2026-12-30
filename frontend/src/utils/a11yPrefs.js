/** Text size, motion and contrast the learner chose, kept on this computer and applied to the document root. */
const KEY = 'fixitlab-a11y'
export const TEXT_SIZES = [100, 112, 125, 150]
export const DEFAULT_A11Y = { textSize: 100, reduceMotion: false, highContrast: false }

export function readA11yPrefs() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || '{}')
    return {
      textSize: TEXT_SIZES.includes(saved.textSize) ? saved.textSize : 100,
      reduceMotion: saved.reduceMotion === true,
      highContrast: saved.highContrast === true,
    }
  } catch {
    return { ...DEFAULT_A11Y }
  }
}

export function applyA11yPrefs(prefs = readA11yPrefs()) {
  const root = document.documentElement
  root.style.fontSize = prefs.textSize === 100 ? '' : `${prefs.textSize}%`
  root.toggleAttribute('data-reduce-motion', prefs.reduceMotion)
  root.toggleAttribute('data-high-contrast', prefs.highContrast)
}

export function saveA11yPrefs(prefs) {
  try { localStorage.setItem(KEY, JSON.stringify(prefs)) } catch { /* storage disabled: applies until the window closes */ }
  applyA11yPrefs(prefs)
}
