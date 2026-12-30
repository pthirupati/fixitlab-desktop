import { useEffect, useRef, useState } from 'react'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { WebLinksAddon } from '@xterm/addon-web-links'
import '@xterm/xterm/css/xterm.css'
import { Shell } from './shell'
import { xtermLineEditor } from '../../terminal/xtermLineEditor'
import { defaultUser } from './vfs'
import { useAwsStore } from '../store/awsStore'
import LinuxEditor from '../../vmware/LinuxEditor'
import { followTerminalPrefs, loadTerminalPrefs, xtermPrefs } from '../../terminal/terminalPrefs'

// Full xterm.js terminal bound to a simulated EC2 instance, running the Shell
// interpreter behind the shared line editor.
export default function AwsTerminal({ instance, username, cloudShell = false }) {
  const containerRef = useRef(null)
  const termRef = useRef(null)
  const shellRef = useRef(null)
  const [editing, setEditing] = useState(null) // { editor, shell, done } while vi or nano is open

  useEffect(() => {
    if (!containerRef.current) return undefined
    const store = useAwsStore.getState()
    const inst = instance ? { ...instance } : {
      id: 'cloudshell', region: store.region, os: 'amazon-linux-2023',
      type: 't3.micro', privateIp: '10.0.0.12', publicIp: '', rootVolume: null, iamRole: 'CloudShellRole',
    }
    if (username) inst.sshUser = username
    const own = { fontSize: 13 }
    const term = new Terminal({
      fontFamily: '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace',
      ...xtermPrefs(loadTerminalPrefs(), own),
      theme: { background: '#16191f', foreground: '#e7ebef', cursor: '#ff9900', selectionBackground: '#37475a' },
      convertEol: true,
    })
    const fit = new FitAddon()
    term.loadAddon(fit)
    term.loadAddon(new WebLinksAddon())
    term.open(containerRef.current)
    try { fit.fit() } catch { /* container not measured yet */ }
    termRef.current = term

    const shell = new Shell({ instance: inst, store, cloudShell })
    shellRef.current = shell
    // Welcome banner
    if (cloudShell) {
      term.writeln('Welcome to AWS CloudShell!')
      term.writeln('')
      term.writeln('Type "aws help" for AWS CLI or "terraform -help" for IaC against this account.')
      term.writeln('Starter template: ~/main.tf')
      term.writeln('')
    } else {
      const user = username || defaultUser(inst.os)
      term.writeln('\x1b[33mEC2 Instance Connect\x1b[0m')
      term.writeln(`Connecting to ${inst.id} (${inst.os}) as ${user}...`)
      const moded = (shell.fs['/etc/motd']?.content || '').split('\n')
      moded.forEach((l) => term.writeln(l))
      term.writeln(`Last login: ${new Date().toUTCString()} from 203.0.113.10`)
    }
    term.write(`\r\n${shell.prompt()}`)

    const write = (t) => term.write(t)
    const onData = xtermLineEditor(term, {
      prompt: () => shell.prompt(),
      history: () => shell.history,
      complete: (before) => shell.complete(before),
      interrupt: () => {
        shell._aborted = true
        if (shell._interrupt) shell._interrupt()
        else term.write('^C')
      },
      run: async (line) => {
        shell.onExit = () => { term.writeln('\r\nConnection to instance closed.'); }
        shell._aborted = false
        try {
          const opened = await shell.run(line, write)
          if (opened?.editor) {
            await new Promise((done) => setEditing({ ...opened, done }))
            term.focus()
            return false // the rest of a pasted block is not typed into the shell behind the editor
          }
        } catch (e) {
          term.writeln(`\r\n\x1b[31m${e?.message || e}\x1b[0m`)
        }
      },
    })
    const disp = term.onData(onData)

    const refit = () => { try { fit.fit() } catch { /* noop */ } }
    const unfollow = followTerminalPrefs(term, own, refit)
    const ro = new ResizeObserver(refit)
    ro.observe(containerRef.current)

    return () => { disp.dispose(); unfollow(); ro.disconnect(); term.dispose() }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [instance?.id, username, cloudShell])

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%' }}>
      <div ref={containerRef} style={{ width: '100%', height: '100%', background: '#16191f', padding: '4px 8px' }} />
      {editing && (
        <LinuxEditor className="absolute inset-0 z-20" editor={editing.editor} shell={editing.shell}
          onClose={() => { setEditing(null); editing.done() }} />
      )}
    </div>
  )
}
