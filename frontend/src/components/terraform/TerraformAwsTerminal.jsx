import { useEffect, useRef, useState } from 'react'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { WebLinksAddon } from '@xterm/addon-web-links'
import '@xterm/xterm/css/xterm.css'
import { runAwsCommand, runTerraformCommand } from '../../utils/terraformAwsBridge'
import { xtermLineEditor } from '../terminal/xtermLineEditor'
import { followTerminalPrefs, loadTerminalPrefs, xtermPrefs } from '../terminal/terminalPrefs'
import { createLinuxShell, purgeGuestStateForLab } from '../vmware/linuxShell'
import LinuxEditor from '../vmware/LinuxEditor'

const HOME = '/home/cloudshell-user'
/** Where the shell keeps its copy of the files open in the IDE. */
export const WORKSPACE = `${HOME}/terraform`

const VM = {
  id: 'terraform-cloudshell', name: 'cloudshell', hostname: 'ip-10-0-0-12', ip: '10.0.0.12',
  guest_os: 'Amazon Linux 2023', disk_gb: 8, memory_mb: 1024, cpu: 2,
}

let shellCount = 0

const onDisk = (content) => (content === '' || content.endsWith('\n') ? content : `${content}\n`)

/**
 * The shared browser shell with `aws` and `terraform` added, over a copy of the IDE's files.
 * The IDE owns those files: run() refreshes the copy before a command and puts back anything the command changed.
 */
export function createTerraformShell(filesRef) {
  shellCount += 1
  const session = `terraform-ide-${shellCount}`
  const files = () => filesRef?.current || {}
  const shell = createLinuxShell(VM, {
    user: 'cloudshell-user',
    labSessionId: session,
    programs: {
      aws: (args) => runAwsCommand(args),
      terraform: (args) => runTerraformCommand(args, files()),
      help: () => ['terraform <cmd>, aws <cmd>, and a shell: ls cd cat grep echo mkdir vi, pipes, redirects, $( ), for / while',
        `The files in the editor are copied to ${WORKSPACE}. Change them in the editor.`],
    },
  })
  const copied = new Set()
  const at = (path) => `${WORKSPACE}/${path}`
  const sync = () => {
    for (const path of copied) {
      if (path in files()) continue
      shell.run(`rm -f '${at(path)}'`, { noHistory: true })
      copied.delete(path)
    }
    for (const [path, content] of Object.entries(files())) {
      if (shell.readFile(at(path)) !== onDisk(content)) shell.saveFile(at(path), content)
      copied.add(path)
    }
  }
  shell.run(`mkdir -p ${WORKSPACE}`, { noHistory: true })
  shell.run(`cd ${WORKSPACE}`, { noHistory: true })
  sync()

  const isIdeFile = (path) => Object.keys(files()).some((name) => at(name) === path)

  return {
    history: shell.history,
    complete: shell.complete,
    saveFile: shell.saveFile,
    prompt: () => {
      const cwd = shell.getCwd()
      const name = cwd === HOME ? '~' : cwd.split('/').pop() || '/'
      return `\x1b[38;5;214m[cloudshell-user@ip-10-0-0-12 ${name}]$\x1b[0m `
    },
    run(line) {
      sync()
      const res = shell.run(line)
      const changed = Object.entries(files()).filter(([path, content]) => shell.readFile(at(path)) !== onDisk(content)).map(([path]) => path)
      sync()
      const lines = [...(res.lines || [])]
      if (changed.length) lines.push(`Not changed: ${changed.join(', ')}. The editor owns these files; edit them there.`)
      if (res.exit) lines.push('This terminal stays open with the lab.')
      let editor = res.editor || null
      if (editor && isIdeFile(editor.path)) editor = { ...editor, readonly: true, writable: false }
      return { lines: lines.length === 1 && lines[0] === '' ? [] : lines, clear: res.clear, editor }
    },
    dispose: () => purgeGuestStateForLab(session),
  }
}

/**
 * In-lab CloudShell for the Terraform workspace IDE.
 *
 * `aws` and `terraform` run against the shared AWS store and the learner's live IDE files (`filesRef`), so HCL written
 * in the editor shows up in the AWS console and in `aws ec2 describe-instances` here. `filesRef` is a ref so the terminal
 * reads the latest editor content without remounting.
 */
export default function TerraformAwsTerminal({ filesRef }) {
  const containerRef = useRef(null)
  const [editing, setEditing] = useState(null)

  useEffect(() => {
    if (!containerRef.current) return undefined
    const own = { fontSize: 13 }
    const term = new Terminal({
      fontFamily: '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace',
      theme: { background: '#16191f', foreground: '#e7ebef', cursor: '#ff9900', selectionBackground: '#37475a' },
      convertEol: true,
      ...xtermPrefs(loadTerminalPrefs(), own),
    })
    const fit = new FitAddon()
    term.loadAddon(fit)
    term.loadAddon(new WebLinksAddon())
    term.open(containerRef.current)
    try { fit.fit() } catch { /* container not measured yet */ }

    term.writeln('Welcome to AWS CloudShell (Terraform lab)')
    term.writeln('')
    term.writeln('Run \x1b[38;5;170mterraform\x1b[0m init / plan / apply / destroy against the files in the editor,')
    term.writeln('then verify with \x1b[38;5;214maws\x1b[0m ec2 describe-instances / aws s3 ls.')
    term.writeln('Resources you create appear in the AWS Console tab.')
    term.writeln('')

    const shell = createTerraformShell(filesRef)
    term.write(`\r\n${shell.prompt()}`)

    const onData = xtermLineEditor(term, {
      prompt: () => shell.prompt(),
      history: () => shell.history,
      complete: (before) => shell.complete(before),
      run: async (line) => {
        const res = shell.run(line)
        if (res.clear) term.write('\x1b[2J\x1b[H')
        res.lines.forEach((l) => term.writeln(l))
        if (!res.editor) return undefined
        await new Promise((done) => setEditing({ editor: res.editor, shell, done }))
        term.focus()
        return false // the rest of a pasted block is not typed into the shell behind the editor
      },
    })
    const disp = term.onData(onData)

    const refit = () => { try { fit.fit() } catch { /* noop */ } }
    const unfollow = followTerminalPrefs(term, own, refit)
    const ro = new ResizeObserver(refit)
    ro.observe(containerRef.current)

    return () => { unfollow(); disp.dispose(); ro.disconnect(); term.dispose(); shell.dispose() }
    // filesRef is a stable ref; the terminal reads .current at run time.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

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
