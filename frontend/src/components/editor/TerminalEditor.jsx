/**
 * The one editor every lab console opens for vi, vim, view, nano, vimdiff, visudo, crontab -e, kubectl edit and the
 * like: CodeMirror with a real vim mode, or nano's keys.
 *
 * The owner supplies the file (`session`) and two functions:
 *   write(content, { force, path })  -> { ok, message }
 *   finish(choice, content)          -> { done } | { ask: { text, choices }, content? } | { reopen, message }
 * so the simulated file system, its permissions and whatever happens after the editor exits stay with the engine.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Compartment, EditorState, Prec } from '@codemirror/state'
import { Decoration, EditorView, drawSelection, highlightSpecialChars, keymap, lineNumbers } from '@codemirror/view'
import { defaultKeymap, history, redo, undo } from '@codemirror/commands'
import { StreamLanguage, indentUnit, syntaxHighlighting } from '@codemirror/language'
import { yaml } from '@codemirror/lang-yaml'
import { json } from '@codemirror/lang-json'
import { python } from '@codemirror/lang-python'
import { shell } from '@codemirror/legacy-modes/mode/shell'
import { oneDarkHighlightStyle } from '@codemirror/theme-one-dark'
import { getCM, vim } from '@replit/codemirror-vim'
import { bindVimHost } from './vimCommands'
import { countLines, differingLines, modeLabel, openedMessage, ruler, toBuffer, toFile, writtenMessage } from './editorText'
import './terminalEditor.css'

const inElectron = () => typeof navigator !== 'undefined' && /Electron/i.test(navigator.userAgent)
const CLAIMED = ['w', 's', 'o', 'p', 'f', 'g', 'h', 'k', 'r', 'u', 'd', 'n', 't', 'e', 'b']

function language(path) {
  if (/\.(ya?ml)$|kubectl-edit/.test(path)) return yaml()
  if (/\.json$/.test(path)) return json()
  if (/\.py$/.test(path)) return python()
  if (/\.(sh|bash|conf|cfg|ini|env|service)$|crontab|sudoers|fstab|hosts/.test(path)) return StreamLanguage.define(shell)
  return []
}

const theme = EditorView.theme({
  '&': { height: '100%', backgroundColor: '#000000', color: '#e5e5e5' },
  '.cm-scroller': { fontFamily: '"JetBrains Mono", "Ubuntu Mono", Menlo, monospace', lineHeight: '1.35' },
  '.cm-content': { caretColor: '#e5e5e5', padding: '2px 0' },
  '.cm-gutters': { backgroundColor: '#000000', color: '#c4a000', border: 'none' },
  '&.cm-focused .cm-cursor': { borderLeftColor: '#e5e5e5' },
  '.cm-fat-cursor': { background: '#d3d7cf !important', color: '#000 !important' },
  '&:not(.cm-focused) .cm-fat-cursor': { background: 'none !important', outline: 'solid 1px #d3d7cf' },
  '.cm-selectionBackground, &.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground': { backgroundColor: '#555753' },
  '.cm-searchMatch': { backgroundColor: '#c4a000', color: '#000' },
  '.cm-panels, .cm-vim-panel': { backgroundColor: '#000', color: '#e5e5e5', border: 'none' },
  '.fx-diff-line': { backgroundColor: '#3a1f4d' },
}, { dark: true })

function diffDecorations(lines) {
  return EditorView.decorations.of((view) => Decoration.set(
    lines.filter((n) => n <= view.state.doc.lines).map((n) => Decoration.line({ class: 'fx-diff-line' }).range(view.state.doc.line(n).from)),
    true,
  ))
}

const NANO_HELP = [
  ['^G', 'Help'], ['^O', 'Write Out'], ['^W', 'Where Is'], ['^K', 'Cut'], ['^C', 'Location'], ['M-U', 'Undo'],
  ['^X', 'Exit'], ['^S', 'Save'], ['F6', 'Search'], ['^U', 'Paste'], ['^_', 'Go To Line'], ['M-E', 'Redo'],
]

export default function TerminalEditor({ session, write, finish, onClose, fontSize = 13 }) {
  const isNano = session.tool === 'nano'
  const path = session.title || session.path
  const rootRef = useRef(null)
  const hostRef = useRef(null)
  const otherRef = useRef(null)
  const viewRef = useRef(null)
  const savedRef = useRef(toBuffer(session.content))
  const isNewRef = useRef(Boolean(session.new))
  const busyRef = useRef(false)
  const readonlyRef = useRef(Boolean(session.readonly))
  const clipRef = useRef({ text: '', chain: false })
  const searchRef = useRef('')
  const promptRef = useRef(null)
  const [phase, setPhase] = useState(session.swap ? 'swap' : 'edit')
  const [mode, setMode] = useState('')
  const [message, setMessage] = useState(() => session.message || openedMessage({ path, content: session.content, isNew: session.new, readonly: session.readonly }))
  const [error, setError] = useState(false)
  const [where, setWhere] = useState('1,1   All')
  const [modified, setModified] = useState(false)
  const [ask, setAsk] = useState(null)
  const [prompt, setPrompt] = useState(null) // nano: { label, value, run } or { label, keys }
  const [help, setHelp] = useState(false)

  const say = useCallback((text, isError = false) => { setMessage(text); setError(isError) }, [])
  const buffer = () => viewRef.current?.state.doc.toString() ?? savedRef.current
  const isModified = () => buffer() !== savedRef.current
  const focus = () => viewRef.current?.focus()
  const replaceAll = (text) => viewRef.current?.dispatch({ changes: { from: 0, to: viewRef.current.state.doc.length, insert: text }, selection: { anchor: 0 } })

  const close = async (choice) => {
    const result = await finish(choice, toFile(savedRef.current, session.content))
    if (result?.ask) {
      if (result.content !== undefined) {
        savedRef.current = toBuffer(result.content)
        replaceAll(savedRef.current)
      }
      setAsk(result.ask)
      setPhase('ask')
      return
    }
    if (result?.reopen) {
      setAsk(null)
      setPhase('edit')
      say(result.message || '')
      requestAnimationFrame(focus)
      return
    }
    onClose(result?.done || '')
  }

  const save = async ({ force = false, path: other = '' } = {}) => {
    const elsewhere = Boolean(other) && other !== session.path
    if (readonlyRef.current && !force && !elsewhere) { say("E45: 'readonly' option is set (add ! to override)", true); return false }
    const text = buffer()
    const content = toFile(text, session.content)
    const result = await write(content, { force, path: elsewhere ? other : '' })
    if (!result?.ok) { say(result?.message || `E212: Can't open file for writing: ${elsewhere ? other : path}`, true); return false }
    if (!elsewhere) {
      savedRef.current = text
      setModified(false)
    }
    const lines = countLines(content)
    say(isNano ? `[ Wrote ${lines} line${lines === 1 ? '' : 's'} ]` : writtenMessage(elsewhere ? other : path, content, isNewRef.current))
    if (!elsewhere) isNewRef.current = false
    return true
  }

  // One command at a time: a slow write must finish before the quit that follows it.
  const once = async (run) => {
    if (busyRef.current) return
    busyRef.current = true
    try { await run() } finally { busyRef.current = false }
  }

  const hostApi = useRef(null)
  hostApi.current = {
    write: (args) => once(() => save(args)),
    quit: ({ force }) => once(async () => {
      if (!force && isModified()) { say('E37: No write since last change (add ! to override)', true); return }
      await close()
    }),
    writeQuit: ({ force, path: other, onlyIfModified, stay }) => once(async () => {
      if ((!onlyIfModified || isModified()) && !(await save({ force, path: other }))) return
      if (!stay) await close()
    }),
    edit: ({ force, path: other }) => {
      if (other && other !== session.path) { say('This editor holds one file: quit, then open the other one', true); return }
      if (!force && isModified()) { say('E37: No write since last change (add ! to override)', true); return }
      replaceAll(savedRef.current)
      say(openedMessage({ path, content: toFile(savedRef.current, session.content), isNew: isNewRef.current, readonly: readonlyRef.current }))
    },
  }

  // ── nano keys ───────────────────────────────────────────────────────────
  const askLine = (label, value, run) => setPrompt({ label, value, run })
  const nanoExit = () => {
    if (!isModified()) { close(); return }
    setPrompt({
      label: 'Save modified buffer?  (Y)es  (N)o  ^C Cancel',
      keys: {
        y: () => askLine('File Name to Write: ', session.path, (name) => once(async () => { if (await save({ path: name })) await close() })),
        n: () => once(() => close()),
      },
    })
  }
  const findNext = (view, needle) => {
    const text = view.state.doc.toString()
    let at = text.indexOf(needle, view.state.selection.main.head + 1)
    const wrapped = at < 0
    if (wrapped) at = text.indexOf(needle)
    if (at < 0) { say(`[ "${needle}" not found ]`); return }
    view.dispatch({ selection: { anchor: at }, scrollIntoView: true })
    say(wrapped ? '[ Search Wrapped ]' : '')
  }
  const search = (view) => askLine(`Search${searchRef.current ? ` [${searchRef.current}]` : ''}: `, '', (value) => {
    searchRef.current = value || searchRef.current
    if (searchRef.current) findNext(view, searchRef.current)
  })
  const cutLine = (view) => {
    const line = view.state.doc.lineAt(view.state.selection.main.head)
    const text = `${line.text}\n`
    clipRef.current = { text: clipRef.current.chain ? clipRef.current.text + text : text, chain: true }
    view.dispatch({ changes: { from: line.from, to: Math.min(view.state.doc.length, line.to + 1) }, selection: { anchor: line.from }, userEvent: 'delete.cut' })
  }
  const nanoKeys = () => Prec.highest(keymap.of([
    { key: 'Ctrl-o', run: () => { askLine('File Name to Write: ', session.path, (name) => once(() => save({ path: name }))); return true } },
    { key: 'Ctrl-s', run: () => { hostApi.current.write({}); return true } },
    { key: 'Meta-s', run: () => { hostApi.current.write({}); return true } },
    { key: 'Ctrl-x', run: () => { nanoExit(); return true } },
    { key: 'Ctrl-w', run: (v) => { search(v); return true } },
    { key: 'F6', run: (v) => { search(v); return true } },
    { key: 'Alt-w', run: (v) => { if (searchRef.current) findNext(v, searchRef.current); return true } },
    { key: 'Ctrl-k', run: (v) => { cutLine(v); return true } },
    { key: 'Ctrl-u', run: (v) => { v.dispatch(v.state.replaceSelection(clipRef.current.text), { userEvent: 'input.paste' }); return true } },
    {
      key: 'Ctrl-c',
      run: (v) => {
        const at = v.state.selection.main.head
        const line = v.state.doc.lineAt(at)
        say(`[ line ${line.number}/${v.state.doc.lines}, col ${at - line.from + 1}/${line.length + 1}, char ${at}/${v.state.doc.length} ]`)
        return true
      },
    },
    { key: 'Ctrl-g', run: () => { setHelp((h) => !h); return true } },
    {
      key: 'Ctrl-_',
      run: (v) => {
        askLine('Enter line number: ', '', (value) => {
          const n = Math.max(1, Math.min(v.state.doc.lines, parseInt(value, 10) || 1))
          v.dispatch({ selection: { anchor: v.state.doc.line(n).from }, scrollIntoView: true })
        })
        return true
      },
    },
    { key: 'Alt-u', run: undo },
    { key: 'Alt-e', run: redo },
  ]))

  // ── the CodeMirror view ─────────────────────────────────────────────────
  const swapping = phase === 'swap'
  useEffect(() => {
    if (swapping || !hostRef.current) return undefined
    const numbers = new Compartment()
    const tabs = new Compartment()
    const wrapping = new Compartment()
    const insertTab = (view) => {
      const unit = view.state.facet(indentUnit)
      view.dispatch(view.state.replaceSelection(unit === '\t' ? '\t' : ' '.repeat(unit.length)), { userEvent: 'input' })
      return true
    }
    const isYaml = /\.(ya?ml)$|kubectl-edit/.test(path)
    const indent = {
      expandtab: session.expandtab ?? (isYaml || /\.py$/.test(path)),
      tabstop: 8,
      shiftwidth: isYaml ? 2 : /\.py$/.test(path) ? 4 : 8,
    }
    const tabConfig = () => [EditorState.tabSize.of(indent.tabstop), indentUnit.of(indent.expandtab ? ' '.repeat(indent.shiftwidth) : '\t')]
    let number = false
    let relative = false
    let view = null
    const gutter = () => (number || relative ? lineNumbers({
      formatNumber: (n, state) => {
        if (!relative) return String(n)
        const current = state.doc.lineAt(state.selection.main.head).number
        return String(n === current ? (number ? n : 0) : Math.abs(n - current))
      },
    }) : [])
    const report = (state) => {
      const at = state.selection.main.head
      const line = state.doc.lineAt(at)
      let first = 1
      let last = state.doc.lines
      const dom = view?.scrollDOM
      if (dom && dom.clientHeight && dom.scrollHeight > dom.clientHeight + 2) {
        first = state.doc.lineAt(view.lineBlockAtHeight(dom.scrollTop).from).number
        last = state.doc.lineAt(view.lineBlockAtHeight(dom.scrollTop + dom.clientHeight - 4).from).number
      }
      setWhere(ruler(line.number, at - line.from + 1, first, last, state.doc.lines))
    }
    const other = session.other ? toBuffer(session.other.content) : null
    view = new EditorView({
      parent: hostRef.current,
      state: EditorState.create({
        doc: savedRef.current,
        extensions: [
          isNano ? nanoKeys() : vim(),
          history(),
          drawSelection(),
          highlightSpecialChars(),
          numbers.of([]),
          tabs.of(tabConfig()),
          wrapping.of(EditorView.lineWrapping),
          language(path),
          syntaxHighlighting(oneDarkHighlightStyle),
          keymap.of([{ key: 'Tab', run: insertTab }, ...defaultKeymap]),
          theme,
          other === null ? [] : diffDecorations(differingLines(savedRef.current, other)),
          EditorView.contentAttributes.of({ 'aria-label': `Editing ${path}`, autocapitalize: 'off', autocorrect: 'off', spellcheck: 'false' }),
          EditorView.updateListener.of((update) => {
            if (update.docChanged) {
              setModified(update.state.doc.toString() !== savedRef.current)
              if (!update.transactions.some((t) => t.isUserEvent('delete.cut'))) clipRef.current.chain = false
              if (readonlyRef.current) say('W10: Warning: Changing a readonly file', true)
              else if (isNano) say('')
            } else if (update.selectionSet) clipRef.current.chain = false
            if (update.selectionSet || update.docChanged || update.geometryChanged) report(update.state)
          }),
          EditorView.domEventHandlers({ scroll: (_e, v) => { report(v.state) } }),
        ],
      }),
    })
    viewRef.current = view
    let unbind = () => {}
    if (!isNano) {
      unbind = bindVimHost(view, {
        write: (a) => hostApi.current.write(a),
        quit: (a) => hostApi.current.quit(a),
        writeQuit: (a) => hostApi.current.writeQuit(a),
        edit: (a) => hostApi.current.edit(a),
        option: (name, value) => {
          if (name === 'number' || name === 'relativenumber') {
            if (name === 'number') number = Boolean(value)
            else relative = Boolean(value)
            view.dispatch({ effects: numbers.reconfigure(gutter()) })
          } else if (name === 'wrap') view.dispatch({ effects: wrapping.reconfigure(value ? EditorView.lineWrapping : []) })
          else if (name in indent) {
            indent[name] = value
            view.dispatch({ effects: tabs.reconfigure(tabConfig()) })
          }
        },
      })
      getCM(view)?.on('vim-mode-change', (e) => {
        const label = modeLabel(e.mode, e.subMode)
        setMode(label)
        if (label) { setMessage(''); setError(false) }
      })
    }
    if (session.line) {
      const n = Math.max(1, Math.min(view.state.doc.lines, session.line))
      view.dispatch({ selection: { anchor: view.state.doc.line(n).from }, scrollIntoView: true })
    }
    let otherView = null
    if (other !== null && otherRef.current) {
      otherView = new EditorView({
        parent: otherRef.current,
        state: EditorState.create({
          doc: other,
          extensions: [theme, lineNumbers(), EditorState.readOnly.of(true), diffDecorations(differingLines(other, savedRef.current))],
        }),
      })
    }
    report(view.state)
    view.focus()
    return () => {
      unbind()
      view.destroy()
      otherView?.destroy()
      viewRef.current = null
    }
    // The view is created once per opened file; everything it calls is read through refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [swapping])

  useEffect(() => {
    if (prompt?.value !== undefined) promptRef.current?.focus()
    else if (prompt || phase !== 'edit') rootRef.current?.focus()
    else focus()
  }, [prompt, phase])

  // A browser keeps Ctrl-W for itself: at least ask before the tab, and the unsaved file, are gone.
  useEffect(() => {
    const warn = (e) => { if (isModified()) { e.preventDefault(); e.returnValue = '' } }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
    // reads refs only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const chooseSwap = (key) => {
    const swap = session.swap
    if (key === 'q' || key === 'a') { once(() => close('abort')); return }
    if (key === 'o') readonlyRef.current = true
    if (key === 'r' && swap.content !== undefined) savedRef.current = toBuffer(swap.content)
    if (key === 'd') finish('delete-swap', '')
    if (key === 'r') say('Recovery completed. You should check if everything is OK.')
    setPhase('edit')
  }

  // Keys belong to the editor while it is open: nothing behind it may close on Escape or react to a shortcut.
  const onKeyDown = (e) => {
    e.stopPropagation()
    const key = e.key.toLowerCase()
    if (e.key === 'Escape' || e.key === 'Tab' || ((e.ctrlKey || e.metaKey) && CLAIMED.includes(key))) e.preventDefault()
    if (phase === 'swap') {
      if (['o', 'e', 'r', 'd', 'q', 'a'].includes(key)) { e.preventDefault(); chooseSwap(key) }
    } else if (phase === 'ask') {
      if (ask.choices.some((c) => c.key === e.key)) { e.preventDefault(); once(() => close(e.key)) }
    } else if (prompt) {
      if (e.key === 'Escape' || (e.ctrlKey && key === 'c')) { e.preventDefault(); setPrompt(null); say('[ Cancelled ]') }
      else if (prompt.keys) {
        e.preventDefault()
        const run = prompt.keys[key]
        if (run) { setPrompt(null); run() }
      } else if (e.key === 'Enter') {
        e.preventDefault()
        const { run, value } = prompt
        setPrompt(null)
        run(value)
      }
    }
  }

  const stop = (e) => e.stopPropagation()

  return (
    <div
      ref={rootRef}
      className="fx-term-editor"
      role="application"
      aria-label={`${isNano ? 'nano' : 'vim'} ${path}`}
      tabIndex={-1}
      data-testid="term-editor"
      data-tool={session.tool}
      style={{ fontSize }}
      onKeyDown={onKeyDown}
      onKeyUp={stop}
      onKeyPress={stop}
      onMouseDown={stop}
      onClick={stop}
    >
      {isNano && (
        <div className="fx-te-title">
          <span>  GNU nano 5.6.1</span>
          <span data-testid="term-editor-path">{path}</span>
          <span>{modified ? 'Modified' : session.readonly ? 'View' : ''}</span>
        </div>
      )}
      {swapping ? (
        <pre className="fx-te-screen" data-testid="term-editor-swap">{[
          'E325: ATTENTION',
          `Found a swap file by the name "${session.swap.name}"`,
          `          owned by: ${session.swap.user}`,
          `         file name: ${path}`,
          '          modified: YES',
          `While opening file "${path}"`,
          '',
          '(1) Another program may be editing the same file.',
          '(2) An edit session for this file crashed.',
          '',
          `Swap file "${session.swap.name}" already exists!`,
          '[O]pen Read-Only, (E)dit anyway, (R)ecover, (D)elete it, (Q)uit, (A)bort:',
        ].join('\n')}</pre>
      ) : (
        <div className={`fx-te-panes ${session.other ? 'fx-te-split' : ''}`}>
          <div className="fx-te-pane" ref={hostRef} />
          {session.other && (
            <div className="fx-te-pane fx-te-other">
              <div className="fx-te-other-name">{session.other.path} (read-only)</div>
              <div ref={otherRef} />
            </div>
          )}
        </div>
      )}
      {help && (
        <pre className="fx-te-help">{'^O write out   ^X exit   ^W or F6 search   M-W next match   ^K cut line   ^U paste\n^_ go to line  ^C where am I   M-U undo   M-E redo   ^G close this help'}</pre>
      )}
      {phase === 'ask' && ask && <pre className="fx-te-ask" data-testid="term-editor-ask">{ask.text}</pre>}
      {prompt && (
        <div className="fx-te-prompt">
          <label>
            <span>{prompt.label}</span>
            {prompt.value !== undefined && (
              <input ref={promptRef} data-testid="term-editor-prompt" value={prompt.value} autoComplete="off" spellCheck={false}
                onChange={(e) => setPrompt((p) => ({ ...p, value: e.target.value }))} />
            )}
          </label>
        </div>
      )}
      <div className="fx-te-status">
        <span role="status" data-testid="term-editor-status" className={error ? 'fx-te-error' : ''}>{message || (isNano ? '' : mode)}</span>
        {!isNano && phase === 'edit' && <span data-testid="term-editor-ruler">{where}</span>}
      </div>
      {isNano && (
        <div className="fx-te-keys" aria-hidden="true">
          {NANO_HELP.map(([k, label]) => <span key={k}><b>{k}</b> {label}</span>)}
        </div>
      )}
      {!isNano && !inElectron() && <div className="fx-te-note">Browsers keep Ctrl-W (close tab). Use :q to leave vim.</div>}
    </div>
  )
}
