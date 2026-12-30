/**
 * Local xterm for coding-mode labs (audit Y2e integrated terminal half).
 *
 * Not a real shell / WebSocket — echoes typed lines and accepts writeln() from
 * Run/Check so the Terminal tab is interactive rather than a read-only <pre>.
 */
import { useEffect, useRef, useImperativeHandle, forwardRef } from 'react'
import { Terminal } from '@xterm/xterm'
import '@xterm/xterm/css/xterm.css'
import { xtermLineEditor } from '../terminal/xtermLineEditor'
import { wordCompleter } from '../terminal/lineEditing'
import { followTerminalPrefs, loadTerminalPrefs, xtermPrefs } from '../terminal/terminalPrefs'

const IdeLocalTerminal = forwardRef(function IdeLocalTerminal(
  { initialText = '', className = '' },
  ref,
) {
  const hostRef = useRef(null)
  const termRef = useRef(null)

  useImperativeHandle(ref, () => ({
    writeln(line) {
      const t = termRef.current
      if (!t) return
      const text = String(line ?? '')
      t.writeln(text)
    },
    clear() {
      termRef.current?.clear()
      termRef.current?.write('$ ')
    },
  }), [])

  useEffect(() => {
    if (!hostRef.current || termRef.current) return undefined
    const term = new Terminal({
      convertEol: true,
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
      ...xtermPrefs(loadTerminalPrefs(), { fontSize: 12 }),
      theme: {
        background: '#0d1117',
        foreground: '#e6edf3',
        cursor: '#58a6ff',
      },
      disableStdin: false,
    })
    term.open(hostRef.current)
    termRef.current = term
    term.writeln('Run log. This is not a shell: use the Run and Check Solution buttons (type help, clear or echo).')
    if (initialText) {
      initialText.split('\n').forEach((ln) => { if (ln) term.writeln(ln) })
    }
    term.write('$ ')

    const history = []
    const run = (line) => {
      const cmd = line.trim()
      history.push(cmd)
      if (cmd === 'help') {
        term.writeln('Builtins: help, clear, echo <text> — Run/Check also append here.')
      } else if (cmd === 'clear') {
        term.write('\x1b[2J\x1b[H')
      } else if (cmd === 'echo' || cmd.startsWith('echo ')) {
        term.writeln(cmd.slice(5))
      } else {
        term.writeln(`lab: command not found: ${cmd.split(/\s+/)[0]} (this IDE has no shell; use Run or Check Solution)`)
      }
    }
    term.onData(xtermLineEditor(term, { prompt: () => '$ ', history: () => history, complete: wordCompleter(['help', 'clear', 'echo']), run }))
    const unfollow = followTerminalPrefs(term, { fontSize: 12 })
    return () => {
      unfollow()
      term.dispose()
      termRef.current = null
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps -- mount once
  }, [])

  return (
    <div
      ref={hostRef}
      className={className}
      style={{ width: '100%', minHeight: 160, height: '100%' }}
      data-testid="ide-local-terminal"
    />
  )
})

export default IdeLocalTerminal
