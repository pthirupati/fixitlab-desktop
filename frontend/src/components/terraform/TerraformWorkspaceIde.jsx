import { useCallback, useEffect, useRef, useState } from 'react'
import { openVmwarePanel } from '../../store/sidePanelStore'
import { terraformApi } from '../../api/terraform'
import toast from 'react-hot-toast'
import { useConfirm } from '../../hooks/useConfirm'
import CodeEditor from '../ide/CodeEditor'
import IdeExplorer from '../ide/IdeExplorer'
import LabTerminal, { scheduleReadySend } from '../LabTerminal'
import TerraformAwsTerminal from './TerraformAwsTerminal'
import VsCodeWorkbench, { VscEditorTab, VscPanelTab, VscActivityButton } from '../ide/VsCodeWorkbench'
import { getIacProfile } from '../../utils/iacFlavor'
import { LabChromeControls } from '../lab/LabChromeBar'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { syncTerraformApplyToAwsConsole, syncTerraformDestroyToClouds, detectCloudProvidersFromHcl } from '../../utils/terraformAwsBridge'
import { useAwsStore } from '../aws/store/awsStore'
import { setAwsDeepLink } from '../../utils/awsDeepLink'
import {
  FileCode, FolderOpen, Folder, Play, Plus, AlertTriangle, RefreshCw, Terminal, CloudCog, Files, CheckCircle2, History, ExternalLink, ChevronRight, Palette,
} from 'lucide-react'
import '../../styles/vscode-workbench.css'

const CONSOLE_LABELS = { aws: 'AWS', azure: 'Azure', gcp: 'GCP', vmware: 'vCenter' }

const DEFAULT_FILES = ['main.tf', 'variables.tf', 'outputs.tf']
const STARTER_FILES = {
  'main.tf': `terraform {
  required_version = ">= 1.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

resource "aws_instance" "web" {
  ami           = var.ami_id
  instance_type = var.instance_type

  tags = {
    Name = "web-server"
  }
}
`,
  'variables.tf': `variable "aws_region" {
  description = "AWS region"
  type        = string
  default     = "ap-south-1"
}

variable "ami_id" {
  description = "AMI for the web server"
  type        = string
  default     = "ami-0c55b159cbfafe1f0"
}

variable "instance_type" {
  description = "EC2 instance type"
  type        = string
  default     = "t3.medium"
}
`,
  'outputs.tf': `output "instance_id" {
  description = "ID of the web EC2 instance"
  value       = aws_instance.web.id
}

output "public_ip" {
  description = "Public IP of the web server"
  value       = aws_instance.web.public_ip
}
`,
}
const IDE_THEMES = [
  { id: 'vscode', label: 'Dark+' },
  { id: 'light', label: 'Light+' },
  { id: 'hc', label: 'High Contrast' },
]

/** VS Code–style Terraform workspace — files, init/plan/apply, scenario-driven output. */
export default function TerraformWorkspaceIde({
  sessionId, scenario, terminalSession, terminalHost = 'primary',
  blockedCommands = [], isMobile = false, state, setState, onRefresh,
  standalone = false,
  // Lab chrome controls — rendered inline in the IDE toolbar so the standard
  // Hints / Check / +30m / Stop buttons are always reachable in a terraform lab,
  // even when the IDE is the standalone surface inside the Cloud shell.
  onHints, onCheck, onExtend, onStop,
  hintsLabel, checkDisabled, extendDisabled, showLabControls = false,
}) {
  const { confirm, ConfirmPortal } = useConfirm()
  const profile = getIacProfile()
  const cli = 'terraform'
  const [files, setFiles] = useState(() => ({ ...STARTER_FILES }))
  const [activeFile, setActiveFile] = useState('main.tf')
  const [bottomTab, setBottomTab] = useState('output')
  const [output, setOutput] = useState('')
  const [busy, setBusy] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [showTerminal, setShowTerminal] = useState(!standalone)
  const [terminalReady, setTerminalReady] = useState({})
  const [ideTheme, setIdeTheme] = useState(() => {
    try { return sessionStorage.getItem('fixitlab-tf-ide-theme') || 'vscode' } catch { return 'vscode' }
  })
  const [expandedDirs, setExpandedDirs] = useState(() => new Set(['modules', 'modules/vpc', 'modules/network', 'modules/app', 'env']))
  const saveTimer = useRef(null)
  const dirtyPaths = useRef(new Set())      // files edited locally and not yet saved: only these are sent, never a stale snapshot of the rest
  const activeRef = useRef('main.tf')
  const filesRef = useRef({})
  const terminalRef = useRef(null)
  const pendingSendRef = useRef(null)
  const sendCancelRef = useRef(null)

  useEffect(() => () => { sendCancelRef.current?.() }, [])

  // Match AwsLabOverlay: always re-seed the shared AWS store on mount so a
  // returning learner never paints from a corrupt persisted blob inside the IDE.
  useState(() => {
    try { useAwsStore.getState().resetSimulation() } catch { /* ignore */ }
    return true
  })

  useEffect(() => {
    try { useAwsStore.getState().resetSimulation() } catch { /* ignore */ }
    const slug = `${scenario?.slug || ''}`.toLowerCase()
    if (/vpc-routing|vpc_routing/.test(slug)) {
      try { useAwsStore.getState().hydrateVpcRoutingBroken() } catch { /* ignore */ }
    }
    if (sessionId) {
      try { useAwsStore.getState().armLabSync(sessionId) } catch { /* ignore */ }
      try { useAwsStore.getState().setLabSessionId(sessionId) } catch { /* ignore */ }
    }
    return () => {
      try { useAwsStore.getState().disarmLabSync() } catch { /* ignore */ }
      try { useAwsStore.getState().setLabSessionId(null) } catch { /* ignore */ }
    }
  }, [scenario?.slug, sessionId])

  // Fired by <LabTerminal> once its shell is ready (backend shell_ready or the
  // sim/cloud fallback timer). Flush any command queued while the pane was
  // still mounting its xterm + WebSocket.
  const handleTerminalReady = useCallback((hostKey) => {
    setTerminalReady((prev) => (prev[hostKey] ? prev : { ...prev, [hostKey]: true }))
    const pending = pendingSendRef.current
    if (pending) {
      // Stop the polling loop first so it can't also fire a (spurious) error.
      sendCancelRef.current?.()
      sendCancelRef.current = null
      pendingSendRef.current = null
      if (terminalRef.current?.sendCommand(pending.line)) {
        toast.success(`Terminal: ${pending.cmd}`, { duration: 1500 })
      }
    }
  }, [])

  const actionPrefix = 'terraform'

  useEffect(() => {
    const remoteFiles = state?.state?.files || {}
    setFiles((prev) => {
      // Prefer dirty local edits; otherwise hydrate from server; if the server
      // never seeded files (or only empty strings), fall back to editable
      // starter HCL so the IDE is never an empty pane with no way to write code.
      let next = Object.keys(prev).length && dirty ? prev : remoteFiles
      if (state?.state?.graded) {
        filesRef.current = next
        return next
      }
      const bodies = Object.values(next || {})
      const allEmpty = !next || !Object.keys(next).length
        || (bodies.length > 0 && bodies.every((v) => !String(v || '').trim()))
      if (allEmpty) {
        next = { ...STARTER_FILES }
      } else {
        // Fill any blank file bodies from starters when present.
        next = { ...next }
        for (const [k, v] of Object.entries(STARTER_FILES)) {
          if (!(k in next) || !String(next[k] || '').trim()) next[k] = v
        }
      }
      filesRef.current = next
      return next
    })
    if (state?.state?.active_file && !dirty) setActiveFile(state.state.active_file)
  }, [state, dirty])

  // Save ONLY the files that changed: a CLI command such as `terraform fmt` rewrites other files on the server, and posting a whole
  // local snapshot would silently put their old contents back.
  const persistFiles = useCallback(async (changed, nextActive = activeFile) => {
    setBusy(true)
    try {
      const res = await terraformApi.action(sessionId, 'save_files', { files: changed, active_file: nextActive })
      Object.keys(changed).forEach((path) => dirtyPaths.current.delete(path))
      if (!dirtyPaths.current.size) setDirty(false)
      if (res?.state) setState(res.state)
      toast.success('Saved', { id: 'tf-save', duration: 1200 })
    } catch {
      toast.error('Save failed')
    } finally { setBusy(false) }
  }, [sessionId, activeFile, setState])

  // Write pending edits now (before a command runs, so the CLI always sees what the editor shows).
  const flushSave = async () => {
    if (saveTimer.current) { clearTimeout(saveTimer.current); saveTimer.current = null }
    const changed = {}
    dirtyPaths.current.forEach((path) => { if (filesRef.current[path] !== undefined) changed[path] = filesRef.current[path] })
    if (!Object.keys(changed).length) { dirtyPaths.current.clear(); return }
    await persistFiles(changed, activeRef.current)
  }

  const fileList = Object.keys(files).length ? Object.keys(files).sort() : DEFAULT_FILES
  const breadcrumbParts = (activeFile || 'main.tf').split('/')

  const handleFileChange = (content) => {
    if ((filesRef.current[activeFile] ?? '') === content) return      // not an edit (editor re-sync)
    const next = { ...filesRef.current, [activeFile]: content }
    filesRef.current = next
    activeRef.current = activeFile
    dirtyPaths.current.add(activeFile)
    setFiles(next)
    setDirty(true)
    if (saveTimer.current) clearTimeout(saveTimer.current)
    saveTimer.current = setTimeout(() => { void flushSave() }, 1500)
  }

  const run = async (action, payload = {}, okMsg) => {
    if (busy) return
    await flushSave()
    setBusy(true)
    setBottomTab('output')
    try {
      const res = await terraformApi.action(sessionId, action, payload)
      if (res?.ok === false) {
        toast.error(res.error || 'Failed')
        setOutput(res.output || res.error || 'Command failed')
      } else {
        if (okMsg) toast.success(res?.message || okMsg, { duration: 2000 })
        setOutput(res?.output || res?.plan?.summary || JSON.stringify(res?.plan || res, null, 2) || '')
        if (action === `${actionPrefix}_apply` || action === 'terraform_apply') {
          syncTerraformApplyToAwsConsole(res?.state ? { state: res.state } : state)
          toast.success('Resources mirrored — open AWS / Azure / GCP overlays to verify.', { duration: 3500 })
        }
        if (action === `${actionPrefix}_destroy` || action === 'terraform_destroy') {
          syncTerraformDestroyToClouds()
          toast.success('Destroyed — cloud consoles updated.', { duration: 3000 })
        }
      }
      if (res?.state) setState(res.state)
      else onRefresh?.()
    } finally { setBusy(false) }
  }

  /** Graded labs: one real Terraform CLI line through the engine's grammar (never a one-click fix). */
  const runCli = async (line) => {
    const cmd = String(line || '').trim()
    if (!cmd || busy) return
    await flushSave()
    setBusy(true)
    setBottomTab('output')
    setCmdHistory((h) => [cmd, ...h.filter((x) => x !== cmd)].slice(0, 40))
    setHistIdx(-1)
    try {
      const res = await terraformApi.action(sessionId, 'terraform_cli', { command: cmd })
      setTranscript((t) => `${t}$ ${cmd}\n${res?.output || res?.error || ''}\n`)
      if (res?.state) setState(res.state)
      else onRefresh?.()
    } catch {
      setTranscript((t) => `${t}$ ${cmd}\nrequest failed\n`)
    } finally { setBusy(false) }
  }

  const deleteFile = async (name) => {
    if (!await confirm({ message: `Delete ${name}?`, danger: true, confirmLabel: 'Delete' })) return
    const res = await terraformApi.action(sessionId, 'delete_file', { path: name })
    if (res?.ok === false) { toast.error(res.error || 'Delete failed'); return }
    const next = { ...filesRef.current }
    delete next[name]
    filesRef.current = next
    setFiles(next)
    if (activeFile === name) setActiveFile('main.tf')
    if (res?.state) setState(res.state)
    else onRefresh?.()
    toast.success(`Deleted ${name}`)
  }

  // Readiness-driven send. The <LabTerminal> only mounts when
  // bottomTab === 'terminal' && showTerminal, so we FIRST reveal it, then wait
  // for its xterm dynamic-import + WebSocket handshake before flushing. The
  // command is queued so onReady can flush it the instant the shell connects,
  // and we only toast an error after a bounded timeout.
  const sendToTerminal = (cmd) => {
    const line = cmd.startsWith('cd ') ? cmd : `cd /root/terraform && ${cmd}`
    // Mount the terminal pane if it is not already visible.
    setShowTerminal(true)
    setBottomTab('terminal')
    sendCancelRef.current?.()
    pendingSendRef.current = { cmd, line }

    sendCancelRef.current = scheduleReadySend(line, {
      // Skip if handleTerminalReady already flushed this queued command.
      getTerminal: () => (pendingSendRef.current?.line === line ? terminalRef.current : null),
      onSuccess: () => {
        pendingSendRef.current = null
        sendCancelRef.current = null
        toast.success(`Terminal: ${cmd}`, { duration: 1500 })
      },
      onError: () => {
        pendingSendRef.current = null
        sendCancelRef.current = null
        toast.error('Terminal not ready — use Output panel buttons')
      },
      timeoutMs: 5000,
      intervalMs: 150,
      // Defer the first attempt so the terminal pane actually mounts first.
      initialDelayMs: 150,
    })
  }

  const graded = !!state?.state?.graded
  const lab = state?.state?.lab || null
  const view = state?.state?.view || {}
  const [transcript, setTranscript] = useState('')
  const [cmdLine, setCmdLine] = useState('')
  const [cmdHistory, setCmdHistory] = useState([])
  const [histIdx, setHistIdx] = useState(-1)
  const [tasksOpen, setTasksOpen] = useState(true)
  const transcriptRef = useRef(null)
  useEffect(() => { const el = transcriptRef.current; if (el) el.scrollTop = el.scrollHeight }, [transcript])
  const tf = state?.state?.terraform || {}
  const broken = state?.state?.broken || {}
  const events = state?.state?.events || []
  const goal = state?.state?.goal || {}
  const editorLang = 'hcl'
  const canTerminal = terminalSession?.status === 'RUNNING'
  // Graded labs: the server lists what apply really created; consoles are offered only for those.
  const consoleLinks = graded ? (view.console_links || []) : []
  const cloudLinks = graded
    ? Object.fromEntries(consoleLinks.map((l) => [l.provider, true]))
    : { ...(detectCloudProvidersFromHcl(files) || {}), ...(tf.cloud_links || {}) }
  useEffect(() => {
    try { sessionStorage.setItem('fixitlab-tf-ide-theme', ideTheme) } catch { /* */ }
  }, [ideTheme])

  const openCloud = (key) => {
    // Prefer full overlay popups (with lab chrome) over cramming consoles into
    // the IDE bottom panel — LabRunner listens for fixitlab:open-companion.
    if (typeof window !== 'undefined') {
      if (key === 'aws') {
        window.dispatchEvent(new CustomEvent('fixitlab:open-companion', { detail: { kind: 'aws' } }))
        toast.success('Opening AWS console overlay', { duration: 1200 })
        return
      }
      if (key === 'azure') {
        window.dispatchEvent(new CustomEvent('fixitlab:open-companion', { detail: { kind: 'azure' } }))
        toast.success('Opening Azure portal overlay', { duration: 1200 })
        return
      }
      if (key === 'gcp') {
        window.dispatchEvent(new CustomEvent('fixitlab:open-companion', { detail: { kind: 'gcp' } }))
        toast.success('Opening GCP console overlay', { duration: 1200 })
        return
      }
    }
    if (key === 'vmware' && sessionId) {
      openVmwarePanel(sessionId, scenario?.slug)
    } else if ((key === 'maas' || key === 'lxd' || key === 'baremetal') && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('fixitlab:open-companion', { detail: { kind: 'baremetal' } }))
    }
  }

  const openResource = (link) => {
    if (link.provider === 'aws' && link.path) setAwsDeepLink(link.path)
    openCloud(link.provider)
  }

  const toggleDir = (path) => {
    setExpandedDirs((prev) => {
      const next = new Set(prev)
      if (next.has(path)) next.delete(path)
      else next.add(path)
      return next
    })
  }

  const createFileAt = (rawPath) => {
    let path = String(rawPath || '').trim().replace(/^\/+/, '')
    if (!path) return
    if (!path.includes('.')) path = `${path}.tf`
    if (!path.endsWith('.tf') && !path.endsWith('.tfvars') && !path.endsWith('.hcl')) {
      toast.error('Use a .tf / .tfvars / .hcl path')
      return
    }
    if (filesRef.current[path] !== undefined) {
      toast.error('File already exists')
      return
    }
    const next = {
      ...filesRef.current,
      [path]: path.endsWith('.tfvars') ? '# variables\n' : '# New configuration\n',
    }
    filesRef.current = next
    setFiles(next)
    setActiveFile(path)
    const parent = path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : ''
    if (parent) setExpandedDirs((prev) => new Set([...prev, ...parent.split('/').map((_, i, a) => a.slice(0, i + 1).join('/'))]))
    persistFiles({ [path]: next[path] }, path)
    toast.success(`Created ${path}`)
  }

  const createFolderAt = (rawDir) => {
    const path = String(rawDir || '').trim().replace(/^\/+|\/+$/g, '')
    if (!path) return
    const keep = `${path}/.keep`
    if (filesRef.current[keep] !== undefined) {
      setExpandedDirs((prev) => new Set([...prev, path]))
      return
    }
    const next = { ...filesRef.current, [keep]: '' }
    filesRef.current = next
    setFiles(next)
    setExpandedDirs((prev) => new Set([...prev, path]))
    persistFiles({ [keep]: '' }, activeFile)
    toast.success(`Created folder ${path}/`)
  }

  const createPath = (kind) => {
    if (kind === 'folder') createFolderAt('modules/network')
    else createFileAt('modules/vpc/main.tf')
  }

  const renameTfFile = (path) => {
    if (DEFAULT_FILES.includes(path)) {
      toast.error('Cannot rename starter files')
      return
    }
    const input = window.prompt('Rename file', path)
    if (!input) return
    const nextName = input.trim().replace(/^\/+/, '')
    if (!nextName || nextName === path) return
    if (filesRef.current[nextName] !== undefined) {
      toast.error('File already exists')
      return
    }
    const next = { ...filesRef.current }
    next[nextName] = next[path]
    delete next[path]
    filesRef.current = next
    setFiles(next)
    setActiveFile(nextName)
    persistFiles({ [nextName]: next[nextName] }, nextName).then(() => terraformApi.action(sessionId, 'delete_file', { path })).catch(() => {})
  }

  const bottomContent = () => {
    if (bottomTab === 'terminal' && showTerminal && canTerminal) {
      return (
        <LabTerminal ref={terminalRef} sessionId={sessionId} session={terminalSession} hostKey={terminalHost}
          isMobile={isMobile} blockedCommands={blockedCommands} className="h-full min-h-[180px]"
          welcomeHint={`cd /root/terraform — ${cli} init / plan / apply`}
          onReady={() => handleTerminalReady(terminalHost)} />
      )
    }
    if (bottomTab === 'events') {
      return (
        <div className="space-y-1 max-h-[220px] overflow-y-auto text-xs">
          {events.length === 0 ? (
            <p className="text-[var(--vsc-muted)]">No events yet — run init, plan, or apply.</p>
          ) : events.map((ev, i) => (
            <div key={i} className="flex gap-2 py-0.5 border-b border-[var(--vsc-border)]/40">
              <span className="text-[var(--vsc-muted)] shrink-0">{ev.time?.replace('T', ' ').replace('Z', '')}</span>
              <span className={ev.severity === 'success' ? 'text-emerald-400' : ''}>{ev.message}</span>
            </div>
          ))}
        </div>
      )
    }
    if (bottomTab === 'cloud') {
      return (
        <ul className="space-y-1 max-h-[220px] overflow-y-auto text-xs" data-testid="tf-cloud-resources">
          {consoleLinks.map((link) => (
            <li key={link.address} className="flex flex-wrap items-center gap-2 py-0.5 border-b border-[var(--vsc-border)]/40">
              <span className="font-mono">{link.address}</span>
              <span className="text-[var(--vsc-muted)]">{link.id}</span>
              {link.ssh && <code className="select-all text-emerald-300">{link.ssh}</code>}
              <button type="button" onClick={() => openResource(link)} className="vsc-btn text-[10px] ml-auto" data-testid={`tf-open-${link.address}`}>
                <ExternalLink size={11} /> Open in {CONSOLE_LABELS[link.provider] || link.provider}
              </button>
            </li>
          ))}
        </ul>
      )
    }
    if (bottomTab === 'aws') {
      return (
        <div className="h-full min-h-[200px] flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2 shrink-0 px-1">
            <p className="text-[10px] text-[var(--vsc-muted)]">
              AWS CloudShell — <code className="text-violet-300">terraform apply</code> then verify with AWS CLI. Full console opens as an overlay.
            </p>
            <button
              type="button"
              onClick={() => openCloud('aws')}
              className="vsc-btn text-[10px] inline-flex items-center gap-1"
              style={{ borderColor: '#ff9900', color: '#ff9900' }}
            >
              <ExternalLink size={11} /> Open AWS Console
            </button>
          </div>
          <div className="flex-1 min-h-[180px] rounded border border-[var(--vsc-border)] overflow-hidden">
            <TerraformAwsTerminal filesRef={filesRef} />
          </div>
        </div>
      )
    }
    if (bottomTab === 'runbook') {
      return (
        <div className="h-full overflow-auto text-xs font-mono whitespace-pre-wrap" data-testid="tf-runbook">
          {view.runbook || 'No notes for this lab.'}
          {(view.locks || []).length > 0 && (
            <div className="mt-3 text-amber-300">State lock held by {view.locks[0].who} ({view.locks[0].operation}) since {view.locks[0].created}</div>
          )}
        </div>
      )
    }
    if (graded) {
      return (
        <div className="space-y-2 h-full flex flex-col min-h-0">
          <div className="flex flex-wrap gap-1.5 shrink-0 items-center">
            <button type="button" onClick={() => runCli('terraform init')} disabled={busy} className="vsc-btn vsc-btn-primary">terraform init</button>
            <button type="button" onClick={() => runCli('terraform validate')} disabled={busy} className="vsc-btn">terraform validate</button>
            <button type="button" onClick={() => runCli('terraform fmt -recursive')} disabled={busy} className="vsc-btn" title="Format every .tf file, including modules">terraform fmt</button>
            <button type="button" onClick={() => runCli('terraform plan')} disabled={busy} className="vsc-btn">terraform plan</button>
            <button type="button" onClick={() => runCli('terraform apply -auto-approve')} disabled={busy} className="vsc-btn"
              style={{ background: '#107c10', borderColor: '#107c10', color: '#fff' }}><Play size={11} /> terraform apply</button>
            <span className="text-[10px] text-[var(--vsc-muted)]">workspace {view.workspace || 'default'} · backend {view.backend?.type || 'local'} · serial {view.serial ?? 0}</span>
            <button type="button" onClick={() => setTranscript('')} className="vsc-btn ml-auto" title="Clear output">Clear</button>
          </div>
          <pre ref={transcriptRef} data-testid="tf-transcript" className="text-xs whitespace-pre-wrap break-words flex-1 overflow-auto font-mono leading-relaxed text-[var(--vsc-text)]">{transcript || 'Type a Terraform command below, for example: terraform init, terraform plan, terraform state list, terraform workspace show. Edit files in the editor; they save automatically.'}</pre>
          <form className="flex gap-1.5 shrink-0" onSubmit={(e) => { e.preventDefault(); const l = cmdLine; setCmdLine(''); runCli(l) }}>
            <span className="font-mono text-xs self-center text-[var(--vsc-muted)]">$</span>
            <input data-testid="tf-cli-input" aria-label="Terraform command line" value={cmdLine} onChange={(e) => setCmdLine(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowUp' && cmdHistory.length) { e.preventDefault(); const i = Math.min(histIdx + 1, cmdHistory.length - 1); setHistIdx(i); setCmdLine(cmdHistory[i]) }
                if (e.key === 'ArrowDown') { e.preventDefault(); const i = histIdx - 1; setHistIdx(i); setCmdLine(i >= 0 ? cmdHistory[i] : '') }
              }}
              className="flex-1 font-mono text-xs bg-transparent border border-[var(--vsc-border)] rounded px-2 py-1 text-[var(--vsc-text)]"
              placeholder="terraform plan -var key=value" autoComplete="off" spellCheck={false} />
            <button type="submit" disabled={busy || !cmdLine.trim()} className="vsc-btn vsc-btn-primary" data-testid="tf-cli-run">Run</button>
          </form>
        </div>
      )
    }
    return (
      <div className="space-y-2 h-full flex flex-col min-h-0">
        <div className="flex flex-wrap gap-1.5 shrink-0">
          <button type="button" onClick={() => run(`${actionPrefix}_init`, {}, 'Initialized')} disabled={busy || tf.initialized} className="vsc-btn vsc-btn-primary">{cli} init</button>
          <button type="button" onClick={() => run(`${actionPrefix}_validate`)} disabled={busy} className="vsc-btn">{cli} validate</button>
          <button type="button" onClick={() => run(`${actionPrefix}_plan`)} disabled={busy || !tf.initialized} className="vsc-btn">{cli} plan</button>
          <button type="button" onClick={() => run(`${actionPrefix}_apply`)} disabled={busy || !tf.last_plan} className="vsc-btn vsc-btn-primary" style={{ background: '#107c10', borderColor: '#107c10' }}>
            <Play size={11} /> {cli} apply
          </button>
          <button
            type="button"
            onClick={() => run(`${actionPrefix}_destroy`)}
            disabled={busy || !tf.last_apply || (tf.resources || []).length === 0}
            className="vsc-btn"
            style={{ color: '#f87171', borderColor: '#7f1d1d' }}
            title={`${cli} destroy — remove mirrored cloud resources`}
          >
            {cli} destroy
          </button>
          {broken.stale_lock && (
            <button type="button" onClick={() => run('force_unlock', {}, 'Unlocked')} className="vsc-btn" style={{ color: '#fbbf24' }}>force-unlock</button>
          )}
          <button type="button" onClick={onRefresh} className="vsc-btn min-h-[44px] min-w-[44px] inline-flex items-center justify-center" title="Refresh" aria-label="Refresh workspace"><RefreshCw size={11} /></button>
          {canTerminal && (
            <button type="button" onClick={() => sendToTerminal(`${cli} plan`)} className="vsc-btn"
              title={terminalReady[terminalHost] ? `Run ${cli} plan in terminal` : 'Opens the terminal and runs once connected'}>
              <Terminal size={11} /> Shell{terminalReady[terminalHost] ? '' : ' ▸'}</button>
          )}
        </div>
        <pre className="text-xs whitespace-pre-wrap break-words flex-1 overflow-auto font-mono leading-relaxed text-[var(--vsc-text)]">{output || `Run ${cli} init, then plan and apply. Output reflects this lab scenario.`}</pre>
      </div>
    )
  }

  return (
    <>
    <div className="flex flex-1 min-h-0 min-w-0">
    <div className="flex flex-col flex-1 min-h-0 min-w-0">
    <VsCodeWorkbench
      accent={profile.accent}
      theme={ideTheme}
      className="flex-1 min-h-0"
      sidebarMobile={standalone ? 'horizontal' : 'hidden'}
      title={`${profile.label} Workspace`}
      subtitle={scenario?.title || goal.title || 'IaC IDE'}
      toolbar={(
        <div className="flex items-center gap-1.5">
          <Palette size={12} className="text-[var(--vsc-muted)]" />
          <select
            className="vsc-btn text-[10px] py-0.5"
            value={ideTheme}
            onChange={(e) => setIdeTheme(e.target.value)}
            title="IDE color theme"
          >
            {IDE_THEMES.map((t) => (
              <option key={t.id} value={t.id}>{t.label}</option>
            ))}
          </select>
        </div>
      )}
      activityBar={(
        <div className="vsc-activity-bar hidden sm:flex">
          <VscActivityButton active title="Explorer"><Files size={22} /></VscActivityButton>
          <VscActivityButton active={bottomTab === 'aws'} onClick={() => setBottomTab('aws')} title="AWS CLI"><CloudCog size={22} /></VscActivityButton>
          {cloudLinks.aws && (
            <VscActivityButton onClick={() => openCloud('aws')} title="AWS Console overlay"><ExternalLink size={22} /></VscActivityButton>
          )}
          {canTerminal && (
            <VscActivityButton active={bottomTab === 'terminal'} onClick={() => { setBottomTab('terminal'); setShowTerminal(true) }} title="Terminal"><Terminal size={22} /></VscActivityButton>
          )}
        </div>
      )}
      sidebarHeader={(
        <>
          <span className="flex items-center gap-1"><FolderOpen size={11} /> {profile.explorerLabel}</span>
          <span className="flex items-center gap-1 ml-auto">
            <button type="button" onClick={() => createPath('folder')} className="text-[var(--vsc-accent)]" title="New folder"><Folder size={12} /></button>
            <button type="button" onClick={() => createPath('file')} className="text-[var(--vsc-accent)]" title="New file"><Plus size={12} /></button>
          </span>
        </>
      )}
      sidebar={(
        <IdeExplorer
          files={Object.keys(files).length ? files : STARTER_FILES}
          activePath={activeFile}
          dirtyPaths={dirty ? new Set([activeFile]) : new Set()}
          expandedDirs={expandedDirs}
          language="hcl"
          onToggleDir={toggleDir}
          onOpenFile={setActiveFile}
          onDeleteFile={deleteFile}
          onRenameFile={renameTfFile}
          onCreateFileAt={createFileAt}
          onCreateFolderAt={createFolderAt}
          protectedPaths={graded ? new Set() : new Set(DEFAULT_FILES)}
          emptyHint="No Terraform files — create a .tf module to begin."
        />
      )}
      editorTabs={fileList.map((f) => (
        <VscEditorTab key={f} active={activeFile === f} onClick={() => setActiveFile(f)}>
          <FileCode size={12} /> {f.split('/').pop()}{dirty && activeFile === f ? ' ●' : ''}
        </VscEditorTab>
      ))}
      editorToolbar={(
        <>
          <div className="vsc-breadcrumb flex items-center gap-0.5 text-[10px] text-[var(--vsc-muted)] mr-2 max-w-[40%] truncate">
            <FolderOpen size={11} />
            {breadcrumbParts.map((part, i) => (
              <span key={`${part}-${i}`} className="inline-flex items-center gap-0.5">
                {i > 0 && <ChevronRight size={10} />}
                <span className={i === breadcrumbParts.length - 1 ? 'text-[var(--vsc-text)]' : ''}>{part}</span>
              </span>
            ))}
          </div>
          {!standalone && [`${cli} init`, `${cli} plan`, `${cli} apply -auto-approve`, `${cli} destroy -auto-approve`, `${cli} fmt`].map((cmd) => (
            <button key={cmd} type="button" onClick={() => sendToTerminal(cmd)} className="vsc-btn"
              title={terminalReady[terminalHost] ? `Run: ${cmd}` : 'Opens the terminal and runs once connected'}>
              <Terminal size={11} /> {cmd}
            </button>
          ))}
          {(cloudLinks.aws || cloudLinks.azure || cloudLinks.gcp || cloudLinks.vmware || cloudLinks.maas || cloudLinks.lxd) && (
            <div className="flex items-center gap-1 ml-1">
              <span className="text-[10px] text-[var(--vsc-muted)]">Open Cloud:</span>
              {cloudLinks.aws && (
                <button type="button" onClick={() => openCloud('aws')} className="vsc-btn text-[10px]" style={{ borderColor: '#ff9900', color: '#ff9900' }}>
                  <ExternalLink size={11} /> AWS
                </button>
              )}
              {cloudLinks.azure && (
                <button type="button" onClick={() => openCloud('azure')} className="vsc-btn text-[10px]" style={{ borderColor: '#0078d4', color: '#50b0f0' }}>
                  <ExternalLink size={11} /> Azure
                </button>
              )}
              {cloudLinks.gcp && (
                <button type="button" onClick={() => openCloud('gcp')} className="vsc-btn text-[10px]" style={{ borderColor: '#4285f4', color: '#8ab4f8' }}>
                  <ExternalLink size={11} /> GCP
                </button>
              )}
              {cloudLinks.vmware && (
                <button type="button" onClick={() => openCloud('vmware')} className="vsc-btn text-[10px]" style={{ borderColor: '#71afe5', color: '#71afe5' }}>
                  <ExternalLink size={11} /> VMware
                </button>
              )}
              {(cloudLinks.maas || cloudLinks.lxd) && (
                <button type="button" onClick={() => openCloud('baremetal')} className="vsc-btn text-[10px]" style={{ borderColor: '#0d9488', color: '#2dd4bf' }}>
                  <ExternalLink size={11} /> Bare Metal
                </button>
              )}
            </div>
          )}
          {showLabControls && (onHints || onCheck || onExtend || onStop) && (
            <div className="ml-auto flex items-center gap-1.5 lab-chrome-actions">
              <LabChromeControls
                onHints={onHints}
                onCheck={onCheck}
                onExtend={onExtend}
                onStop={onStop}
                hintsLabel={hintsLabel}
                checkDisabled={checkDisabled}
                extendDisabled={extendDisabled}
                showTimer={false}
              />
            </div>
          )}
        </>
      )}
      editor={(
        <CodeEditor key={activeFile} value={files[activeFile] ?? STARTER_FILES[activeFile] ?? ''} onChange={handleFileChange}
          language={editorLang} fontSize={13} formatOnSave />
      )}
      bottomPanel={{
        height: standalone ? 280 : (showTerminal ? 240 : 200),
        tabs: (
          <>
            <VscPanelTab active={bottomTab === 'output'} onClick={() => setBottomTab('output')}>{profile.label} Output</VscPanelTab>
            <VscPanelTab active={bottomTab === 'events'} onClick={() => setBottomTab('events')}><History size={11} /> Events</VscPanelTab>
            {graded && <VscPanelTab active={bottomTab === 'runbook'} onClick={() => setBottomTab('runbook')}>Runbook</VscPanelTab>}
            {!graded && <VscPanelTab active={bottomTab === 'aws'} onClick={() => setBottomTab('aws')}>AWS CLI</VscPanelTab>}
            {consoleLinks.length > 0 && <VscPanelTab active={bottomTab === 'cloud'} onClick={() => setBottomTab('cloud')}>Cloud resources</VscPanelTab>}
            {canTerminal && showTerminal && (
              <VscPanelTab active={bottomTab === 'terminal'} onClick={() => setBottomTab('terminal')}>Terminal</VscPanelTab>
            )}
          </>
        ),
        content: bottomContent(),
      }}
      statusBar={{
        left: activeFile,
        center: `${profile.label} · HCL · ${(graded ? view.initialized : tf.initialized) ? 'initialized' : 'not initialized'} · ${ideTheme}`,
        right: (
          <>
            <span>{dirty ? '● Modified' : 'Saved'}</span>
            {tf.last_apply && <span className="text-emerald-400 flex items-center gap-1"><CheckCircle2 size={10} /> Applied</span>}
            {broken.drift && !tf.last_apply && <span className="text-amber-400">Drift</span>}
            {broken.stale_lock && <span className="text-red-400">Locked</span>}
          </>
        ),
      }}
      footer={goal.objective && (
        <div className="px-3 py-1.5 text-[11px] bg-amber-900/30 border-t border-amber-700/40 flex items-center gap-2 shrink-0">
          <AlertTriangle size={12} className="text-amber-400 shrink-0" />
          <span><strong>{goal.title}:</strong> {goal.objective}</span>
        </div>
      )}
    />
    </div>
    {graded && lab && tasksOpen && (
      <SimLabTasksPanel lab={lab} title={goal.title || scenario?.title || 'Lab tasks'} testPrefix="tf" accent="#7b42bc"
        onCollapse={() => setTasksOpen(false)} />
    )}
    </div>
    <ConfirmPortal />
    </>
  )
}
