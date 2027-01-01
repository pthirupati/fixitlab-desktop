import { useCommandEditor } from '../editor/useCommandEditor'
import { useRef, useState } from 'react'
import { Terminal, Cpu, FileText, Layers, AlertTriangle, ChevronRight } from 'lucide-react'
import { gpuApi } from '../../api/gpu'
import LabChromeBar from '../lab/LabChromeBar'
import { simPanelRoot } from '../../utils/simLayout'
import { SimSidebar, useSimSession } from '../sim/shared'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import DockerTerminal from '../docker/DockerTerminal'
import GpuFiles from './GpuFiles'
import PlatformView from './PlatformView'
import { capLines } from '../../utils/capLines'

const ACCENT = '#76b900'
const NAV = [
  { key: 'terminal', label: 'Terminal', icon: Terminal },
  { key: 'node', label: 'Node', icon: Cpu },
  { key: 'files', label: 'Files', icon: FileText },
]
const PLATFORM_NAV = { key: 'platform', label: 'AI platform', icon: Layers }
const BANNER = [
  'GPU node terminal with real command grammar: nvidia-smi (-L, -q -d, --query-gpu, dmon, mig, nvlink, topo -m),',
  'systemctl, journalctl, docker, nvidia-ctk, kubectl, curl, vllm, ipmitool, dmesg, ps, kill, sed ...',
  'Edit config files in the Files tab or with sed -i. Commands this lab does not model say so.',
  'No GPU is behind this lab: every figure is modelled, not measured.',
]
const PLATFORM_HINT = 'This node also runs the lab\'s AI platform: type aiplat --help (datasets, training, registry, serving, gateway).'

const AMD_BANNER = [
  'AMD GPU node terminal with real command grammar: amd-smi, rocm-smi, rocminfo, amdgpu-install, dkms, apt,',
  'systemctl, journalctl, docker, kubectl, rvs, all_reduce_perf, dmesg, ps, kill, sed ...',
  'Edit config files in the Files tab or with sed -i. Commands this lab does not model say so.',
  'No GPU is behind this lab: every figure is modelled, not measured.',
]

function Bar({ used, total }) {
  const pct = total ? Math.min(100, Math.round((used / total) * 100)) : 0
  return (
    <div className="w-32 h-2 bg-slate-200 rounded overflow-hidden" aria-label={`${pct}% memory used`}>
      <div className="h-full" style={{ width: `${pct}%`, background: pct > 90 ? '#dc2626' : ACCENT }} />
    </div>
  )
}

function NodeView({ node, limitations }) {
  const d = node.driver || {}
  const amd = node.vendor === 'amd'
  const mismatch = !amd && d.library && d.kernel_module && d.library !== d.kernel_module
  const stack = [['Host', node.hostname], ['Kernel module', d.kernel_module || 'not loaded']]
  stack.push(...(amd ? [['ROCm userspace', d.library], ['Kernel', node.kernel]] : [['Library', d.library], ['CUDA (driver max)', d.cuda]]))
  return (
    <div data-testid="gpu-node-view" className="space-y-4 text-slate-900">
      <div className="bg-amber-50 border border-amber-300 text-amber-900 rounded px-3 py-2 text-xs flex gap-2 items-start" role="note">
        <AlertTriangle size={14} className="mt-0.5 shrink-0" />
        <span>Modelled node: no GPU exists behind this lab. Temperatures, clocks, power and memory are computed by a deterministic model from the node state, not measured.</span>
      </div>
      <div className="grid sm:grid-cols-4 gap-3">
        {stack.map(([k, v]) => (
          <div key={k} className="bg-white border border-slate-200 rounded p-3">
            <div className="text-sm font-semibold break-all" style={{ color: k === 'Library' && mismatch ? '#dc2626' : '#14532d' }}>{v}</div>
            <div className="text-xs text-slate-500 mt-0.5">{k}</div>
          </div>
        ))}
      </div>
      <div className="bg-white border border-slate-200 rounded overflow-x-auto">
        <table className="w-full text-xs" data-testid="gpu-table">
          <thead className="bg-slate-50 text-slate-500 text-left">
            <tr>{['GPU', 'Name', 'Temp', 'Power / limit', 'Memory', 'Util', 'State'].map((h) => <th key={h} className="px-2 py-1.5 font-semibold">{h}</th>)}</tr>
          </thead>
          <tbody>
            {(node.gpus || []).map((g) => (
              <tr key={g.idx} className="border-t border-slate-100" data-testid={`gpu-row-${g.idx}`}>
                <td className="px-2 py-1.5 font-mono">{g.idx}</td>
                <td className="px-2 py-1.5">{g.name}</td>
                <td className="px-2 py-1.5">{g.temp} C</td>
                <td className="px-2 py-1.5">{Math.round(g.power)} W / {g.power_limit} W</td>
                <td className="px-2 py-1.5"><div className="flex items-center gap-2"><Bar used={g.mem_used} total={g.mem_total} /><span>{g.mem_used} / {g.mem_total} MiB</span></div></td>
                <td className="px-2 py-1.5">{g.util}%</td>
                <td className="px-2 py-1.5">
                  {g.off_bus ? <span className="text-red-700 font-semibold">off the bus</span> : null}
                  {g.retired_pending ? <span className="text-amber-700"> retirement pending</span> : null}
                  {(g.reasons || []).filter((r) => r !== 'gpu_idle').map((r) => <span key={r} className="text-amber-700"> {r.replace(/_/g, ' ')}</span>)}
                  <span className="text-slate-500">
                    {amd ? ` partition ${g.partition} / ${g.mem_partition} · perf ${g.perf}` : ` MIG ${g.mig} · ${g.pcie} · persistence ${g.persistence ? 'on' : 'off'}`}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="grid md:grid-cols-2 gap-3">
        <div className="bg-white border border-slate-200 rounded p-3">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">GPU processes</h4>
          {(node.procs || []).length === 0 ? <p className="text-xs text-slate-500">None.</p> : (
            <ul className="text-xs font-mono space-y-0.5">
              {node.procs.map((p) => <li key={p.pid}>{p.pid} {p.user} {p.name} GPU{p.gpu.join(',')} {p.mem} MiB{p.container ? ` [${p.container}]` : ''}</li>)}
            </ul>
          )}
        </div>
        <div className="bg-white border border-slate-200 rounded p-3">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">Services</h4>
          <ul className="text-xs font-mono space-y-0.5">
            {(node.services || []).map((s) => <li key={s.name}>{s.name}: <span style={{ color: s.active === 'active' ? '#15803d' : s.active === 'failed' ? '#b91c1c' : '#64748b' }}>{s.active}</span>{s.enabled ? '' : ' (disabled)'}</li>)}
          </ul>
        </div>
      </div>
      {(limitations || []).length > 0 && (
        <details className="bg-white border border-slate-200 rounded p-3" data-testid="gpu-limitations">
          <summary className="text-xs font-semibold cursor-pointer">What this lab does not model</summary>
          <ul className="list-disc ml-5 mt-2 text-xs text-slate-700 space-y-1">{limitations.map((l) => <li key={l}>{l}</li>)}</ul>
        </details>
      )}
    </div>
  )
}

// The same console serves bare-metal server labs, which are not GPU nodes.
function consoleTitle(scenario) {
  const tech = scenario?.technology?.slug || scenario?.technology_slug || scenario?.technology?.name || scenario?.technology
  return /bare.?metal/i.test(String(tech || '')) ? 'Server Node Console' : 'GPU Node Console'
}

export default function GpuConsole({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend,
  hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false,
}) {
  const slug = scenario?.slug || ''
  const { state, setState, loading, busy, run } = useSimSession(sessionId, slug, gpuApi)
  const [nav, setNav] = useState('terminal')
  const [termLines, setTermLines] = useState([])
  const [labOpen, setLabOpen] = useState(true)
  const cliQueue = useRef(Promise.resolve())
  const editor = useCommandEditor({
    save: (file, content) => gpuApi.editorSave(sessionId, { path: file.path, content, sudo: Boolean(file.sudo) }),
  })

  const lab = state?.lab || null
  const node = state?.node || {}
  const files = state?.files || {}
  const sections = state?.platform ? [...NAV, PLATFORM_NAV] : NAV

  // Typed lines run strictly in order, so a fast typist never loses a command.
  const runCli = (line) => {
    let opened = false
    cliQueue.current = cliQueue.current.then(async () => {
      setTermLines((l) => capLines([...l, { cmd: line }]))
      try {
        const res = await gpuApi.cli(sessionId, line)
        if (res?.state) setState(res.state)
        if (res?.editor) { opened = true; editor.open(res.editor) }
        setTermLines((l) => capLines([...l, { out: res?.output ?? '', exit: res?.exit || 0 }]))
      } catch (e) {
        setTermLines((l) => capLines([...l, { out: e?.response?.data?.error || 'The lab terminal could not reach the node.', exit: 1 }]))
      }
    })
    return cliQueue.current.then(() => opened) // tells a pasted block to stop
  }
  const saveFile = async (path, content) => {
    const res = await run(() => gpuApi.writeFile(sessionId, path, content), `Saved ${path}`)
    return res || false
  }

  const chromeProps = {
    onHints, onCheck, onExtend, onStop,
    onBackToTerminal: embedded ? (onToggleTerminal || undefined) : onExit,
    hintsLabel, checkDisabled, extendDisabled,
    backLabel: simTerminalOpen ? 'Hide terminal' : 'Terminal',
  }

  const content = () => {
    if (loading && !state) return <p className="text-sm text-slate-500">Loading the node…</p>
    if (nav === 'platform' && state?.platform) return <PlatformView platform={state.platform} />
    if (nav === 'node') return <NodeView node={node} limitations={state?.limitations} />
    if (nav === 'files') {
      return (
        <div className="mt-2">
          <GpuFiles files={files} onSave={saveFile} busy={busy} draftKey={`gpu:${sessionId}`}
            terminal={<DockerTerminal lines={termLines} onRun={runCli} busy={false} prompt={`root@${node.hostname || 'gpu-node'}:~# `} testPrefix="gpu" placeholder={node.vendor === 'amd' ? 'amd-smi' : 'nvidia-smi'} />} />
        </div>
      )
    }
    return (
      <div className="mt-2" style={{ height: 'max(420px, calc(100vh - 190px))' }}>
        <DockerTerminal lines={termLines} onRun={runCli} busy={false} banner={node.vendor === 'amd' ? AMD_BANNER : state?.platform ? [...BANNER, PLATFORM_HINT] : BANNER} prompt={`root@${node.hostname || 'gpu-node'}:~# `}
          testPrefix="gpu" placeholder={node.vendor === 'amd' ? 'amd-smi' : 'nvidia-smi'} />
      </div>
    )
  }

  return (
    <div className={simPanelRoot(embedded, 'bg-[#f0f4f0] text-slate-900')}>
      {editor.overlay}
      <LabChromeBar title={consoleTitle(scenario)} subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
      <div className="flex flex-1 min-h-0">
        <SimSidebar sections={sections} activeKey={nav} onSelect={setNav} accent={ACCENT} className="!w-[200px] !bg-[#1a2118] text-white" />
        <main className="flex-1 overflow-auto p-5 bg-[#f0f4f0]">
          <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-xs mb-2 text-slate-500" data-testid="gpu-breadcrumb">
            <button type="button" className="text-emerald-800 hover:underline" onClick={() => setNav('terminal')}>{node.hostname || 'GPU node'}</button>
            <ChevronRight size={12} aria-hidden="true" />
            <span className="font-medium text-slate-900">{sections.find((n) => n.key === nav)?.label || nav}</span>
          </nav>
          {lab && !labOpen && (
            <button type="button" className="mb-3 text-xs px-3 py-1 rounded border border-slate-300 bg-white" onClick={() => setLabOpen(true)} data-testid="gpu-lab-tasks-open">
              Lab tasks {lab.done}/{lab.total}
            </button>
          )}
          {content()}
        </main>
        {lab && labOpen && (
          <SimLabTasksPanel lab={lab} title={state?.goal?.title || scenario?.title || 'Lab tasks'} accent="#3f6212" testPrefix="gpu"
            border="#d4e0c3" ink="#1a2e05" onCollapse={() => setLabOpen(false)} />
        )}
      </div>
    </div>
  )
}
