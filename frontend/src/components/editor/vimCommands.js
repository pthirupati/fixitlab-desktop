/**
 * The ex commands that need the editor's owner (write, quit, reload, options).
 *
 * codemirror-vim keeps one global command table, so each command is defined once here and dispatched to whichever host
 * is bound to the EditorView the command was typed in.
 */
import { Vim } from '@replit/codemirror-vim'

const hosts = new WeakMap()
let defined = false

const hostOf = (cm) => (cm?.cm6 ? hosts.get(cm.cm6) : null)

/** "w! /tmp/x" reaches a command as argString "! /tmp/x". */
export function parseExArgs(argString = '') {
  const text = argString.trim()
  const force = text.startsWith('!')
  return { force, path: (force ? text.slice(1) : text).trim() }
}

const BOOLEAN_OPTIONS = [['number', ['nu']], ['relativenumber', ['rnu']], ['expandtab', ['et']], ['wrap', []], ['autoindent', ['ai']], ['paste', []]]
const NUMBER_OPTIONS = [['tabstop', ['ts'], 8], ['shiftwidth', ['sw'], 8]]

function define() {
  if (defined) return
  defined = true
  const ex = (name, short, run) => Vim.defineEx(name, short, (cm, params) => {
    const host = hostOf(cm)
    if (host) run(host, parseExArgs(params?.argString))
  })
  ex('write', 'w', (h, args) => h.write?.(args))
  ex('update', 'up', (h, args) => h.writeQuit?.({ ...args, onlyIfModified: true, stay: true }))
  ex('quit', 'q', (h, args) => h.quit?.(args))
  ex('qall', 'qa', (h, args) => h.quit?.(args))
  ex('quitall', 'quita', (h, args) => h.quit?.(args))
  ex('wq', 'wq', (h, args) => h.writeQuit?.(args))
  ex('wqall', 'wqa', (h, args) => h.writeQuit?.(args))
  ex('xit', 'x', (h, args) => h.writeQuit?.({ ...args, onlyIfModified: true }))
  ex('xall', 'xa', (h, args) => h.writeQuit?.({ ...args, onlyIfModified: true }))
  ex('exit', 'exi', (h, args) => h.writeQuit?.({ ...args, onlyIfModified: true }))
  ex('wall', 'wa', (h, args) => h.write?.(args))
  ex('edit', 'e', (h, args) => h.edit?.(args))
  ex('syntax', 'sy', () => {})

  Vim.defineAction('fixitZZ', (cm) => hostOf(cm)?.writeQuit?.({ force: false, path: '', onlyIfModified: true }))
  Vim.defineAction('fixitZQ', (cm) => hostOf(cm)?.quit?.({ force: true, path: '' }))
  Vim.mapCommand('ZZ', 'action', 'fixitZZ', {}, { context: 'normal' })
  Vim.mapCommand('ZQ', 'action', 'fixitZQ', {}, { context: 'normal' })

  const option = (name, type, aliases, fallback) => {
    const values = new WeakMap()
    Vim.defineOption(name, undefined, type, aliases, (value, cm) => {
      if (!cm?.cm6) return value === undefined ? fallback : undefined
      if (value === undefined) return values.has(cm.cm6) ? values.get(cm.cm6) : fallback
      values.set(cm.cm6, value)
      hostOf(cm)?.option?.(name, value)
      return undefined
    })
  }
  BOOLEAN_OPTIONS.forEach(([name, aliases]) => option(name, 'boolean', aliases, false))
  NUMBER_OPTIONS.forEach(([name, aliases, fallback]) => option(name, 'number', aliases, fallback))
}

/** Bind `host` to an EditorView; returns the function that unbinds it. */
export function bindVimHost(view, host) {
  define()
  hosts.set(view, host)
  return () => hosts.delete(view)
}
