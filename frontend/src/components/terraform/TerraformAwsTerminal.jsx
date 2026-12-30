import { useEffect, useRef } from 'react'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { WebLinksAddon } from '@xterm/addon-web-links'
import '@xterm/xterm/css/xterm.css'
import { runAwsCommand, runTerraformCommand } from '../../utils/terraformAwsBridge'
import { xtermLineEditor } from '../terminal/xtermLineEditor'
import { wordCompleter } from '../terminal/lineEditing'
import { shellWords } from '../vmware/shellSyntax'

/**
 * In-lab CloudShell for the Terraform workspace IDE.
 *
 * Unlike the generic AWS console CloudShell (which keeps its own isolated VFS),
 * this terminal runs `aws` and `terraform` commands against BOTH the shared AWS
 * store AND the learner's live IDE files (`filesRef`). That closes the cross-tech
 * loop: HCL written in the editor → `terraform apply` here → resources appear in
 * the AWS Console AND in `aws ec2 describe-instances` in this same terminal.
 *
 * `filesRef` is a ref so the terminal always reads the latest editor content
 * without needing to remount when the learner edits a .tf file.
 */
export default function TerraformAwsTerminal({ filesRef }) {
  const containerRef = useRef(null)

  useEffect(() => {
    if (!containerRef.current) return undefined
    const term = new Terminal({
      fontFamily: '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace',
      fontSize: 13,
      theme: { background: '#16191f', foreground: '#e7ebef', cursor: '#ff9900', selectionBackground: '#37475a' },
      cursorBlink: true,
      convertEol: true,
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

    const PROMPT = '\x1b[38;5;214m[cloudshell-user@ip-10-0-0-12 terraform]$\x1b[0m '
    term.write(`\r\n${PROMPT}`)
    const history = []

    const runLine = (raw) => {
      const line = raw.trim()
      if (!line) return
      history.push(line)
      let lines = []
      if (line === 'clear') { term.write('\x1b[2J\x1b[H'); return }
      if (line === 'aws' || line.startsWith('aws ')) {
        lines = runAwsCommand(shellWords(line).slice(1))
      } else if (line === 'terraform' || line.startsWith('terraform ')) {
        lines = runTerraformCommand(shellWords(line).slice(1), filesRef?.current || {})
      } else if (line === 'ls') {
        lines = Object.keys(filesRef?.current || {}).sort()
      } else if (line === 'help') {
        lines = ['Available: terraform <cmd>, aws <cmd>, ls, clear']
      } else {
        const cmd = line.split(/\s+/)[0]
        lines = [`${cmd}: command not found (this shell runs \`aws\`, \`terraform\`, \`ls\`, \`clear\`)`]
      }
      lines.forEach((l) => term.writeln(l))
    }

    const onData = xtermLineEditor(term, {
      prompt: () => PROMPT,
      history: () => history,
      complete: wordCompleter(['terraform', 'aws', 'ls', 'clear', 'help', 'init', 'plan', 'apply', 'destroy', 'validate', 'fmt', 'output', 'state', 'ec2', 's3', 'describe-instances']),
      run: runLine,
    })
    const disp = term.onData(onData)

    const ro = new ResizeObserver(() => { try { fit.fit() } catch { /* noop */ } })
    ro.observe(containerRef.current)

    return () => { disp.dispose(); ro.disconnect(); term.dispose() }
    // filesRef is a stable ref; the terminal reads .current at run time.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return <div ref={containerRef} style={{ width: '100%', height: '100%', background: '#16191f', padding: '4px 8px' }} />
}
