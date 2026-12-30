import { useCommandEditor } from '../editor/useCommandEditor'
import { useRef, useState } from 'react'
import { dockerApi } from '../../api/docker'
import LabChromeBar from '../lab/LabChromeBar'
import {
  LogIn, Container, Image, Network, HardDrive, Layers,
  Play, Square, Trash2, RotateCw, Plus, Download, Hexagon, KeyRound, Archive, Terminal, Info, Eraser, Activity, FileText,
} from 'lucide-react'
import { simPanelRoot } from '../../utils/simLayout'
import { SimSidebar, SimBreadcrumbs, SimDataTable, SimStatusBadge, SimModal, useSimSession, SimLoginGateCard } from '../sim/shared'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { renderDockerV2Page } from './DockerV2Panels'
import DockerTerminal from './DockerTerminal'
import DockerFiles from './DockerFiles'
import '../../styles/sim-products.css'
import './docker.css'
import { capLines } from '../../utils/capLines'
import DirectoryAccountSignIn from '../sim/shared/DirectoryAccountSignIn'

/* SIMULATED-CREDENTIAL: lab-console flavour, not a real secret. Shown to the
   learner on screen (with an autofill button) so the fake console feels real, and
   the gate is bypassed entirely once a provisioned lab session exists. Grants no
   access to anything. Secret scanners should allowlist this marker rather than
   flagging these lines. See docs/AUDIT_2026_08_TODO.md §Y2e. */
const DOCKER_LAB_USER = 'admin'
const DOCKER_LAB_PASS = 'lab123'
const ACCENT = '#2496ed'

const SIDEBAR = [
  { key: 'containers', label: 'Containers', icon: Container },
  { key: 'images', label: 'Images', icon: Image },
  { key: 'networks', label: 'Networks', icon: Network },
  { key: 'volumes', label: 'Volumes', icon: HardDrive },
  { key: 'compose', label: 'Compose', icon: Layers },
  { key: 'swarm', label: 'Swarm', icon: Hexagon },
  { key: 'secrets', label: 'Secrets & Configs', icon: KeyRound },
  { key: 'registry', label: 'Registry', icon: Archive },
]

/**
 * Expanded container row: the two surfaces this console previously had no way to
 * show or edit. Env vars are printed verbatim — `docker inspect` hands them to
 * anyone who can reach the daemon, and seeing that is the point of the secrets
 * lab. Mounted secrets show their target path only; the value is readable solely
 * from inside the container (`exec` → `cat /run/secrets/<name>`).
 */
const GRADED_SIDEBAR = [
  { key: 'containers', label: 'Containers', icon: Container },
  { key: 'images', label: 'Images', icon: Image },
  { key: 'networks', label: 'Networks', icon: Network },
  { key: 'volumes', label: 'Volumes', icon: HardDrive },
  { key: 'terminal', label: 'Terminal', icon: Terminal },
  { key: 'files', label: 'Files', icon: FileText },
]

function ContainerDetails({ container, sessionId, busy, run, graded }) {
  const env = container.env || []
  const mounts = container.secretMounts || []
  return (
    <div className="grid md:grid-cols-2 gap-4 p-1">
      <div>
        <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
          Environment ({env.length})
        </h4>
        {env.length === 0 ? (
          <p className="text-xs text-slate-500">No environment variables.</p>
        ) : (
          <ul className="space-y-1">
            {env.map((entry) => {
              const idx = entry.indexOf('=')
              const key = idx === -1 ? entry : entry.slice(0, idx)
              const value = idx === -1 ? '' : entry.slice(idx + 1)
              return (
                <li key={key} className="flex items-start gap-2 bg-white border border-slate-200 rounded px-2 py-1">
                  <div className="min-w-0 flex-1 font-mono text-[11px] leading-relaxed">
                    <span className="font-semibold text-slate-700">{key}</span>
                    <span className="text-slate-400">=</span>
                    <span className="text-slate-600 break-all">{value}</span>
                  </div>
                  {!graded && <button type="button" title={`Remove ${key}`} className="docker-btn-ghost shrink-0 text-[11px]"
                    disabled={busy}
                    onClick={(e) => {
                      e.stopPropagation()
                      run(() => dockerApi.unsetContainerEnv(sessionId, container.shortName, key), `Removed ${key}`)
                    }}>
                    <Trash2 size={11} className="inline mr-0.5" />Remove
                  </button>}
                </li>
              )
            })}
          </ul>
        )}
      </div>
      <div>
        <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
          Mounted secrets ({mounts.length})
        </h4>
        {mounts.length === 0 ? (
          <p className="text-xs text-slate-500">
            None. Mount one from <span className="font-medium">Secrets &amp; Configs</span> to give this
            container a credential without putting it in the environment.
          </p>
        ) : (
          <ul className="space-y-1">
            {mounts.map((m) => (
              <li key={m.secret} className="flex items-center gap-2 bg-white border border-slate-200 rounded px-2 py-1">
                <div className="min-w-0 flex-1 text-[11px] leading-relaxed">
                  <div className="font-semibold text-slate-700">{m.secret}</div>
                  <div className="font-mono text-slate-500 break-all">{m.target} · mode {m.mode || '0400'}</div>
                </div>
                <button type="button" title={`Unmount ${m.secret}`} className="docker-btn-ghost shrink-0 text-[11px]"
                  disabled={busy}
                  onClick={(e) => {
                    e.stopPropagation()
                    run(() => dockerApi.unmountSecret(sessionId, container.shortName, m.secret), 'Unmounted')
                  }}>
                  Unmount
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

function containerTone(state) {
  if (state === 'running') return 'success'
  if (state === 'exited' || state === 'dead') return 'error'
  return 'pending'
}

function composeTone(status) {
  if (status === 'running') return 'success'
  if (status === 'exited') return 'error'
  return 'pending'
}

export default function DockerConsole({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend,
  hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false,
}) {
  const slug = scenario?.slug || ''
  const { state, setState, loading, busy, run } = useSimSession(sessionId, slug, dockerApi)
  const [nav, setNav] = useState('containers')
  const [loggedIn, setLoggedIn] = useState(false)
  const [loginUser, setLoginUser] = useState('')
  const [loginPass, setLoginPass] = useState('')
  const [loginError, setLoginError] = useState('')
  const [pullOpen, setPullOpen] = useState(false)
  const [pullImage, setPullImage] = useState('nginx:latest')
  const [runOpen, setRunOpen] = useState(false)
  const [runForm, setRunForm] = useState({ name: 'web', image: 'nginx:latest', network: 'bridge', publish: '8080:80' })
  const [connectOpen, setConnectOpen] = useState(null)
  const [connectNet, setConnectNet] = useState('')
  const [peek, setPeek] = useState(null) // { title, text }: what stats, inspect and exec returned
  const show = async (title, fn, message, pick) => {
    const res = await run(fn, message)
    const value = res && pick(res)
    if (value !== undefined && value !== null) setPeek({ title, text: typeof value === 'string' ? value : JSON.stringify(value, null, 2) })
  }
  const [netOpen, setNetOpen] = useState(false)
  const [newNet, setNewNet] = useState('')
  const [volOpen, setVolOpen] = useState(false)
  const [newVol, setNewVol] = useState('')
  const [termLines, setTermLines] = useState([])
  const [labOpen, setLabOpen] = useState(true)

  const daemon = state?.daemon || {}
  const summary = state?.summary || {}
  const containers = daemon.containers || []
  const images = daemon.images || []
  const networks = daemon.networks || []
  const volumes = daemon.volumes || []
  const composeGroups = daemon.compose_services || []
  const graded = !!state?.graded
  const lab = state?.lab || null
  const files = daemon.rt?.files || {}
  const sidebar = graded ? GRADED_SIDEBAR : SIDEBAR

  const cliQueue = useRef(Promise.resolve())
  const editor = useCommandEditor({
    save: (file, content) => dockerApi.editorSave(sessionId, { path: file.path, content, sudo: Boolean(file.sudo) }),
  })
  // Typed lines run strictly in order (a fast typist never loses a command to a busy flag).
  const runCli = (line) => {
    let opened = false
    cliQueue.current = cliQueue.current.then(async () => {
      setTermLines((l) => capLines([...l, { cmd: line }]))
      try {
        const res = await dockerApi.cli(sessionId, line)
        if (res?.state) setState(res.state)
        if (res?.editor) { opened = true; editor.open(res.editor) }
        setTermLines((l) => capLines([...l, { out: res?.output ?? '', exit: res?.exit || 0 }]))
      } catch (e) {
        setTermLines((l) => capLines([...l, { out: e?.response?.data?.error || 'The lab terminal could not reach the engine.', exit: 1 }]))
      }
    })
    return cliQueue.current.then(() => opened) // tells a pasted block to stop
  }
  const termCmd = (line) => { setNav('terminal'); runCli(line) }
  const saveFile = async (path, content) => {
    const res = await run(() => dockerApi.writeFile(sessionId, path, content), `Saved ${path}`)
    return res || false
  }

  const chromeProps = {
    onHints, onCheck, onExtend, onStop,
    onBackToTerminal: embedded ? (onToggleTerminal || undefined) : onExit,
    hintsLabel, checkDisabled, extendDisabled,
    backLabel: simTerminalOpen ? 'Hide terminal' : 'Terminal',
  }

  const breadcrumbs = [
    { label: 'Docker Host', onClick: () => setNav('containers') },
  ]
  if (nav !== 'containers') {
    breadcrumbs.push({ label: sidebar.find((s) => s.key === nav)?.label || nav })
  }

  if (!loading && state && !loggedIn) {
    const submitLogin = (e) => {
      e.preventDefault()
      if (busy) return
      const u = loginUser.trim().toLowerCase()
      const ok = (u === DOCKER_LAB_USER && loginPass === DOCKER_LAB_PASS) || (u === 'admin' && loginPass === 'admin')
      if (ok) {
        setLoginError('')
        setLoggedIn(true)
        run(() => dockerApi.login(sessionId, DOCKER_LAB_USER), 'Signed in')
      } else {
        setLoginError(`Invalid credentials. Use ${DOCKER_LAB_USER} / ${DOCKER_LAB_PASS}`)
      }
    }
    return (
      <div className={simPanelRoot(embedded, 'bg-[#0d1117]')}>
        <LabChromeBar title="Docker Host Console" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex items-center justify-center p-4">
          <SimLoginGateCard title="Sign in to Docker" onClose={onExit} className="bg-white rounded shadow-2xl w-full max-w-[400px] overflow-hidden">
            <div className="px-6 py-4 text-white font-semibold flex items-center gap-2" style={{ background: '#1a75bf' }}>
              <Container size={18} /> Sign in to Docker Host
            </div>
            <form onSubmit={submitLogin} className="p-6 space-y-4">
              <p className="text-sm text-slate-600">Authenticate to manage containers on this host.</p>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Username</label>
                <input aria-label="Username" value={loginUser} onChange={(e) => setLoginUser(e.target.value)} autoFocus
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm" placeholder={DOCKER_LAB_USER} />
              </div>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Password</label>
                <input aria-label="Password" type="password" value={loginPass} onChange={(e) => setLoginPass(e.target.value)}
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm" />
              </div>
              {loginError && <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded px-3 py-2">{loginError}</p>}
              <button type="submit" disabled={busy} className="docker-btn-primary w-full py-2 flex items-center justify-center gap-2">
                <LogIn size={16} /> Sign In
              </button>
              <button type="button"
                onClick={() => { setLoginUser(DOCKER_LAB_USER); setLoginPass(DOCKER_LAB_PASS); setLoginError('') }}
                className="w-full py-1.5 text-xs text-slate-600 border border-slate-300 rounded hover:bg-slate-50">
                Use lab credentials (autofill)
              </button>
            </form>
          </SimLoginGateCard>
        </div>
      </div>
    )
  }

  const flatCompose = composeGroups.flatMap((g) =>
    (g.services || []).map((svc) => ({ ...svc, project: g.project })),
  )

  const renderContent = () => {
    if (graded && nav === 'terminal') {
      return <div className="mt-2" style={{ height: '62vh' }}><DockerTerminal lines={termLines} onRun={runCli} busy={false} /></div>
    }
    if (graded && nav === 'files') {
      return (
        <div className="mt-2">
          <DockerFiles files={files} onSave={saveFile} busy={busy} draftKey={`docker:${sessionId}`}
            terminal={<DockerTerminal lines={termLines} onRun={runCli} busy={false} />} />
        </div>
      )
    }
    const v2 = graded ? null : renderDockerV2Page({ nav, daemon, sessionId, busy, run })
    if (v2) return v2
    if (nav === 'containers') {
      return (
        <div>
          <div className="grid sm:grid-cols-3 gap-3 mb-4">
            {[
              { label: 'Running', value: summary.containers_running ?? 0 },
              { label: 'Stopped', value: summary.containers_stopped ?? 0 },
              { label: 'Disk usage', value: `${summary.disk_usage_gb ?? 0} GB` },
            ].map((c) => (
              <div key={c.label} className="bg-white border border-slate-200 rounded p-3">
                <div className="text-xl font-semibold" style={{ color: ACCENT }}>{c.value}</div>
                <div className="text-xs text-slate-500 mt-0.5">{c.label}</div>
              </div>
            ))}
          </div>
          <div className="flex justify-end mb-3 gap-2">
            <button type="button" className="docker-btn-ghost inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              disabled={busy}
              onClick={() => run(() => dockerApi.systemPrune(sessionId, { all: false, volumes: false }), 'System pruned')}>
              <Eraser size={14} /> System prune
            </button>
            <button type="button" className="docker-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              disabled={busy}
              onClick={() => setRunOpen(true)}>
              <Plus size={14} /> Run container
            </button>
          </div>
          <SimDataTable
            searchKeys={['shortName', 'image', 'status']}
            columns={[
              { key: 'shortName', label: 'Name', sortable: true },
              { key: 'image', label: 'Image', sortable: true },
              {
                key: 'state', label: 'Status',
                render: (r) => <SimStatusBadge status={containerTone(r.state)} label={r.status || r.state} />,
              },
              {
                key: 'ports', label: 'Ports',
                render: (r) => (r.ports || []).map((p) => `${p.host || ''}:${p.container}/${p.protocol || 'tcp'}`).join(', ') || '—',
              },
              { key: 'cpu', label: 'CPU %', render: (r) => r.cpuPercent ?? 0 },
              { key: 'mem', label: 'Mem', render: (r) => `${r.memUsageMb ?? 0} / ${r.memLimitMb ? `${r.memLimitMb} MB` : 'no limit'}` },
              {
                key: 'config', label: 'Env / Secrets',
                render: (r) => (
                  <span className="text-xs text-slate-600 whitespace-nowrap">
                    {(r.env || []).length} env
                    <span className="text-slate-300 mx-1">·</span>
                    {(r.secretMounts || []).length} mounted
                  </span>
                ),
              },
              {
                key: 'actions', label: 'Actions',
                render: (r) => (
                  <div className="flex gap-1 flex-wrap">
                    <button type="button" title="Start" aria-label="Start container" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded hover:bg-slate-100" disabled={busy || r.state === 'running'}
                      onClick={(e) => { e.stopPropagation(); run(() => dockerApi.startContainer(sessionId, r.shortName), 'Started') }}>
                      <Play size={14} />
                    </button>
                    <button type="button" title="Stop" aria-label="Stop container" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded hover:bg-slate-100" disabled={busy || r.state !== 'running'}
                      onClick={(e) => { e.stopPropagation(); run(() => dockerApi.stopContainer(sessionId, r.shortName), 'Stopped') }}>
                      <Square size={14} />
                    </button>
                    <button type="button" title="Restart" aria-label="Restart container" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded hover:bg-slate-100" disabled={busy}
                      onClick={(e) => { e.stopPropagation(); run(() => dockerApi.restartContainer(sessionId, r.shortName), 'Restarted') }}>
                      <RotateCw size={14} />
                    </button>
                    <button type="button" title="Exec" aria-label="Exec into container" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded hover:bg-slate-100" disabled={busy || r.state !== 'running'}
                      onClick={(e) => { e.stopPropagation(); if (graded) termCmd(`docker exec ${r.shortName} ps`); else show(`docker exec ${r.shortName} ps`, () => dockerApi.execContainer(sessionId, r.shortName, 'ps'), 'Exec OK', (res) => res.output) }}>
                      <Terminal size={14} />
                    </button>
                    <button type="button" title="Inspect" aria-label="Inspect container" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded hover:bg-slate-100" disabled={busy}
                      onClick={(e) => { e.stopPropagation(); if (graded) termCmd(`docker inspect ${r.shortName}`); else show(`docker inspect ${r.shortName}`, () => dockerApi.inspectContainer(sessionId, r.shortName), 'Inspected', (res) => res.detail || res.inspect || res.container) }}>
                      <Info size={14} />
                    </button>
                    <button type="button" title="Stats" aria-label="Container stats" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded hover:bg-slate-100" disabled={busy || r.state !== 'running'}
                      onClick={(e) => { e.stopPropagation(); if (graded) termCmd(`docker stats --no-stream ${r.shortName}`); else show(`docker stats ${r.shortName} (simulated)`, () => dockerApi.statsContainer(sessionId, r.shortName), 'Stats OK', (res) => res.stats) }}>
                      <Activity size={14} />
                    </button>
                    <button type="button" title="Connect network" aria-label="Connect network" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded hover:bg-slate-100" disabled={busy}
                      onClick={(e) => {
                        e.stopPropagation()
                        setConnectOpen(r.shortName)
                        setConnectNet(networks.find((n) => !['bridge', 'host', 'none'].includes(n.name))?.name || '')
                      }}>
                      <Network size={14} />
                    </button>
                    <button type="button" title="Remove" aria-label={`Remove container ${r.shortName}`} className="p-1 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded hover:bg-slate-100" disabled={busy}
                      onClick={(e) => {
                        e.stopPropagation()
                        run(() => dockerApi.removeContainer(sessionId, r.shortName, r.state === 'running'), 'Removed')
                      }}>
                      <Trash2 size={14} />
                    </button>
                  </div>
                ),
              },
            ]}
            rows={containers}
            expandRow={(r) => (
              <ContainerDetails container={r} sessionId={sessionId} busy={busy} run={run} graded={graded} />
            )}
          />
          <p className="text-xs text-slate-500 mt-2">
            Select a container to view its environment variables and mounted secrets.
          </p>
        </div>
      )
    }

    if (nav === 'images') {
      return (
        <div>
          <div className="flex justify-end mb-3 gap-2">
            <button type="button" className="docker-btn-ghost inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              disabled={busy}
              onClick={() => run(() => dockerApi.systemPrune(sessionId, { all: true, volumes: false }), 'Pruned unused')}>
              <Eraser size={14} /> Prune unused
            </button>
            <button type="button" className="docker-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              onClick={() => setPullOpen(true)} disabled={busy}>
              <Download size={14} /> Pull image
            </button>
          </div>
          <SimDataTable
            searchKeys={['repoTag', 'repository', 'tag']}
            columns={[
              { key: 'repoTag', label: 'Repository:Tag', sortable: true, render: (r) => r.repoTag || `${r.repository}:${r.tag}` },
              { key: 'id', label: 'Image ID', render: (r) => (r.id || '').slice(0, 12) },
              { key: 'sizeMb', label: 'Size (MB)', sortable: true },
              { key: 'dangling', label: 'Dangling', render: (r) => (r.dangling ? 'yes' : '—') },
              {
                key: 'actions', label: 'Actions',
                render: (r) => (
                  <button type="button" className="docker-btn-ghost" disabled={busy}
                    onClick={(e) => {
                      e.stopPropagation()
                      run(() => dockerApi.removeImage(sessionId, r.repoTag || `${r.repository}:${r.tag}`, !!r.dangling), 'Image removed')
                    }}>
                    <Trash2 size={12} className="inline mr-0.5" />Remove
                  </button>
                ),
              },
            ]}
            rows={images}
          />
        </div>
      )
    }

    if (nav === 'networks') {
      return (
        <div>
          <div className="flex justify-end mb-3">
            <button type="button" className="docker-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              onClick={() => setNetOpen(true)} disabled={busy}>
              <Plus size={14} /> Create network
            </button>
          </div>
          <SimDataTable
            searchKeys={['name', 'driver']}
            columns={[
              { key: 'name', label: 'Name', sortable: true },
              { key: 'driver', label: 'Driver' },
              { key: 'scope', label: 'Scope' },
              { key: 'id', label: 'ID', render: (r) => (r.id || '').slice(0, 12) },
              {
                key: 'actions', label: 'Actions',
                render: (r) => (['bridge', 'host', 'none'].includes(r.name) ? null : (
                  <button type="button" className="docker-btn-ghost" disabled={busy}
                    onClick={(e) => { e.stopPropagation(); run(() => dockerApi.removeNetwork(sessionId, r.name), 'Network removed') }}>
                    <Trash2 size={12} className="inline mr-0.5" />Remove
                  </button>
                )),
              },
            ]}
            rows={networks}
          />
        </div>
      )
    }

    if (nav === 'volumes') {
      return (
        <div>
          <div className="flex justify-end gap-2 mb-3">
            <button type="button" className="docker-btn-ghost" disabled={busy}
              onClick={() => run(() => dockerApi.pruneVolumes(sessionId), 'Pruned')}>
              Prune dangling
            </button>
            <button type="button" className="docker-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              onClick={() => setVolOpen(true)} disabled={busy}>
              <Plus size={14} /> Create volume
            </button>
          </div>
          <SimDataTable
            searchKeys={['name', 'driver']}
            columns={[
              { key: 'name', label: 'Name', sortable: true },
              { key: 'driver', label: 'Driver' },
              { key: 'sizeMb', label: 'Size (MB)', sortable: true },
              { key: 'dangling', label: 'Dangling', render: (r) => (r.dangling ? 'yes' : '—') },
              {
                key: 'actions', label: 'Actions',
                render: (r) => (
                  <button type="button" className="docker-btn-ghost" disabled={busy}
                    onClick={(e) => { e.stopPropagation(); run(() => dockerApi.removeVolume(sessionId, r.name), 'Volume removed') }}>
                    <Trash2 size={12} className="inline mr-0.5" />Remove
                  </button>
                ),
              },
            ]}
            rows={volumes}
          />
        </div>
      )
    }

    return (
      <div className="space-y-4">
        {composeGroups.map((g) => (
          <div key={g.project} className="bg-white border border-slate-200 rounded p-4">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-sm font-semibold text-slate-800">Project: {g.project}</h3>
              <div className="flex gap-2">
                <button type="button" className="docker-btn-primary inline-flex items-center gap-1 px-2.5 py-1 text-xs" disabled={busy}
                  onClick={() => run(() => dockerApi.composeUp(sessionId, g.project), 'Compose up')}>
                  <Play size={12} /> Up
                </button>
                <button type="button" className="docker-btn-ghost" disabled={busy}
                  onClick={() => run(() => dockerApi.composeDown(sessionId, g.project), 'Compose down')}>
                  <Square size={12} className="inline mr-0.5" />Down
                </button>
                <button type="button" className="docker-btn-ghost" disabled={busy}
                  onClick={() => run(() => dockerApi.composeRestart(sessionId, g.project), 'Compose restart')}>
                  <RotateCw size={12} className="inline mr-0.5" />Restart
                </button>
              </div>
            </div>
            <SimDataTable
              searchKeys={['name', 'image', 'status']}
              columns={[
                { key: 'name', label: 'Service', sortable: true },
                { key: 'image', label: 'Image' },
                {
                  key: 'status', label: 'Status',
                  render: (r) => <SimStatusBadge status={composeTone(r.status)} label={`${r.status} (${r.runningReplicas ?? 0}/${r.replicas ?? 1})`} />,
                },
                {
                  key: 'actions', label: 'Actions',
                  render: (r) => (
                    <button type="button" className="docker-btn-ghost" disabled={busy}
                      onClick={(e) => {
                        e.stopPropagation()
                        run(() => dockerApi.composeUp(sessionId, g.project, r.name), 'Service up')
                      }}>
                      Start
                    </button>
                  ),
                },
              ]}
              rows={g.services || []}
            />
          </div>
        ))}
        {flatCompose.length === 0 && (
          <p className="text-sm text-slate-500">No Compose projects on this host.</p>
        )}
      </div>
    )
  }

  return (
    <div className={simPanelRoot(embedded, 'bg-[#f0f4f8] text-slate-900')}>
      {editor.overlay}
      <LabChromeBar title="Docker Host Console" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps}>
        <DirectoryAccountSignIn console="docker" sessionId={sessionId} />
      </LabChromeBar>
      <div className="flex flex-1 min-h-0">
        <SimSidebar sections={sidebar} activeKey={nav} onSelect={setNav} accent={ACCENT}
          className="!w-[220px] !bg-[#1d252d] text-white" />
        <main className="flex-1 overflow-auto p-5 bg-[#f0f4f8]">
          <SimBreadcrumbs items={breadcrumbs} />
          {graded && lab && !labOpen && (
            <button type="button" className="docker-btn-ghost mb-3" onClick={() => setLabOpen(true)} data-testid="docker-lab-tasks-open">
              Lab tasks {lab.done}/{lab.total}
            </button>
          )}
          {renderContent()}
        </main>
        {graded && lab && labOpen && (
          <SimLabTasksPanel lab={lab} title={daemon.goal?.title || scenario?.title || 'Lab tasks'} accent={ACCENT} testPrefix="docker"
            border="#cfe3f5" ink="#0b2a45" onCollapse={() => setLabOpen(false)} />
        )}
      </div>

      <SimModal open={pullOpen} onClose={() => setPullOpen(false)} title="Pull image"
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setPullOpen(false)}>Cancel</button>
          <button type="button" className="docker-btn-primary px-3 py-1.5 text-sm" disabled={busy || !pullImage.trim()}
            onClick={() => {
              run(() => dockerApi.pullImage(sessionId, pullImage.trim()), 'Pull complete')
              setPullOpen(false)
            }}>Pull</button>
        </>}>
        <label className="block text-sm text-slate-200">Image
          <input className="mt-1 w-full border rounded px-2 py-1.5 text-sm text-slate-900"
            value={pullImage} onChange={(e) => setPullImage(e.target.value)} placeholder="nginx:latest" />
        </label>
      </SimModal>

      <SimModal open={runOpen} onClose={() => setRunOpen(false)} title="Run container"
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setRunOpen(false)}>Cancel</button>
          <button type="button" className="docker-btn-primary px-3 py-1.5 text-sm" disabled={busy || !runForm.image.trim()}
            onClick={() => {
              run(() => dockerApi.createContainer(sessionId, {
                name: runForm.name.trim() || undefined,
                image: runForm.image.trim(),
                network: runForm.network || 'bridge',
                publish: runForm.publish.trim() || undefined,
              }), 'Container created')
              setRunOpen(false)
            }}>Run</button>
        </>}>
        <div className="space-y-3 text-sm text-slate-200">
          <label className="block">Name
            <input className="mt-1 w-full border rounded px-2 py-1.5 text-slate-900"
              value={runForm.name} onChange={(e) => setRunForm((f) => ({ ...f, name: e.target.value }))} />
          </label>
          <label className="block">Image
            <input className="mt-1 w-full border rounded px-2 py-1.5 text-slate-900"
              value={runForm.image} onChange={(e) => setRunForm((f) => ({ ...f, image: e.target.value }))} />
          </label>
          <label className="block">Network
            <select className="mt-1 w-full border rounded px-2 py-1.5 text-slate-900"
              value={runForm.network} onChange={(e) => setRunForm((f) => ({ ...f, network: e.target.value }))}>
              {(networks.length ? networks : [{ name: 'bridge' }]).map((n) => (
                <option key={n.name} value={n.name}>{n.name}</option>
              ))}
            </select>
          </label>
          <label className="block">Publish ports (host:container)
            <input className="mt-1 w-full border rounded px-2 py-1.5 text-slate-900"
              value={runForm.publish} onChange={(e) => setRunForm((f) => ({ ...f, publish: e.target.value }))} placeholder="8080:80" />
          </label>
        </div>
      </SimModal>

      <SimModal open={!!peek} onClose={() => setPeek(null)} title={peek?.title || ''}>
        <pre className="text-[11px] font-mono whitespace-pre-wrap max-h-[60vh] overflow-auto m-0">{peek?.text}</pre>
      </SimModal>

      <SimModal open={!!connectOpen} onClose={() => setConnectOpen(null)} title={`Connect ${connectOpen || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setConnectOpen(null)}>Cancel</button>
          <button type="button" className="docker-btn-primary px-3 py-1.5 text-sm" disabled={busy || !connectNet}
            onClick={() => {
              run(() => dockerApi.connectNetwork(sessionId, connectOpen, connectNet), 'Connected')
              setConnectOpen(null)
            }}>Connect</button>
        </>}>
        <label className="block text-sm text-slate-200">Network
          <select className="mt-1 w-full border rounded px-2 py-1.5 text-sm text-slate-900"
            value={connectNet} onChange={(e) => setConnectNet(e.target.value)}>
            <option value="">Select network…</option>
            {networks.map((n) => <option key={n.name} value={n.name}>{n.name}</option>)}
          </select>
        </label>
      </SimModal>

      <SimModal open={netOpen} onClose={() => setNetOpen(false)} title="Create network"
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setNetOpen(false)}>Cancel</button>
          <button type="button" className="docker-btn-primary px-3 py-1.5 text-sm" disabled={busy || !newNet.trim()}
            onClick={() => {
              run(() => dockerApi.createNetwork(sessionId, newNet.trim()), 'Network created')
              setNetOpen(false)
              setNewNet('')
            }}>Create</button>
        </>}>
        <label className="block text-sm text-slate-200">Name
          <input className="mt-1 w-full border rounded px-2 py-1.5 text-sm text-slate-900"
            value={newNet} onChange={(e) => setNewNet(e.target.value)} placeholder="app-net" />
        </label>
      </SimModal>

      <SimModal open={volOpen} onClose={() => setVolOpen(false)} title="Create volume"
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setVolOpen(false)}>Cancel</button>
          <button type="button" className="docker-btn-primary px-3 py-1.5 text-sm" disabled={busy || !newVol.trim()}
            onClick={() => {
              run(() => dockerApi.createVolume(sessionId, newVol.trim()), 'Volume created')
              setVolOpen(false)
              setNewVol('')
            }}>Create</button>
        </>}>
        <label className="block text-sm text-slate-200">Name
          <input className="mt-1 w-full border rounded px-2 py-1.5 text-sm text-slate-900"
            value={newVol} onChange={(e) => setNewVol(e.target.value)} placeholder="app-data" />
        </label>
      </SimModal>
    </div>
  )
}
