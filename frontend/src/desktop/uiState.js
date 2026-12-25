/**
 * Mirrors interface preferences (theme, panel sizes, drafts) to the engine. The window's
 * storage belongs to one web address, and the port changes when the usual one is busy.
 */
import { desktopApi } from './api'

export const REV_KEY = 'fxl_ui_rev'
// Large entries are simulator scratch state, not preferences.
const MAX_VALUE = 100_000
// Sign-in state is rebuilt at every start and is not a preference.
const SKIP = /auth|token|jwt|password|secret|chunk-reload|^fxl_ui_/i

export function snapshot(storage = window.localStorage) {
  const values = {}
  for (let i = 0; i < storage.length; i += 1) {
    const key = storage.key(i)
    const value = SKIP.test(key) ? null : storage.getItem(key)
    if (value !== null && value.length <= MAX_VALUE) values[key] = value
  }
  return values
}

/** Brings this window up to the engine's copy if it is newer. True when something changed. */
export async function restoreUiState(storage = window.localStorage) {
  try {
    const saved = await desktopApi.getUiState()
    if (!saved || !(saved.rev > Number(storage.getItem(REV_KEY) || 0))) return false
    const before = JSON.stringify(snapshot(storage))
    Object.keys(snapshot(storage)).filter((k) => !(k in saved.values)).forEach((k) => storage.removeItem(k))
    Object.entries(saved.values).forEach(([k, v]) => { if (!SKIP.test(k)) storage.setItem(k, v) })
    storage.setItem(REV_KEY, String(saved.rev))
    return JSON.stringify(snapshot(storage)) !== before
  } catch {
    return false // preferences are never worth blocking the start for
  }
}

export function startUiSync(signal, storage = window.localStorage, intervalMs = 4000) {
  let sent = ''
  let busy = false
  const push = async () => {
    if (busy) return
    const values = snapshot(storage)
    const text = JSON.stringify(values)
    if (text === sent || !Object.keys(values).length) return
    busy = true
    try {
      const { rev } = await desktopApi.saveUiState(values)
      storage.setItem(REV_KEY, String(rev))
      sent = text
    } catch { /* try again at the next tick */ } finally { busy = false }
  }
  const timer = setInterval(push, intervalMs)
  window.addEventListener('pagehide', push)
  signal?.addEventListener('abort', () => { clearInterval(timer); window.removeEventListener('pagehide', push) })
  return push
}
