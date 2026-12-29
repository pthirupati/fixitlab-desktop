import { Link } from 'react-router-dom'
import FxPanel from '../../ui/FxPanel'

/**
 * The four parts of a GPU vendor track: architecture, commands, labs, learning path.
 * Every command listed here is run by backend/tests/test_gpu_tracks.py against the simulator.
 */
export const GPU_TRACKS = {
  gpu: {
    name: 'NVIDIA',
    lesson: 'nvidia-gpu-node-architecture',
    journey: 'nvidia-gpu-operations',
    commands: [
      ['See the hardware', ['nvidia-smi', 'nvidia-smi -L', 'nvidia-smi topo -m', 'lspci', 'lsmod']],
      ['Driver and packages', ['modinfo nvidia', 'dkms status', 'apt-mark showhold', 'mokutil --sb-state']],
      ['Health and logs', ['dcgmi diag -r 1', 'dmesg', 'journalctl -u nvidia-persistenced']],
      ['Performance', ['nvidia-smi -q -d PERFORMANCE', 'nvidia-smi dmon -c 1', 'dcgmi dmon -e 1002 -c 1', 'nvbandwidth -t host_to_device_memcpy_ce']],
    ],
  },
  amd: {
    name: 'AMD',
    lesson: 'amd-rocm-node-architecture',
    journey: 'amd-rocm-operations',
    commands: [
      ['See the hardware', ['amd-smi list', 'rocm-smi', 'rocminfo', 'rocm_agent_enumerator', 'lspci']],
      ['Driver and ROCm', ['amd-smi version', 'dkms status', 'modinfo amdgpu', 'hipconfig --version']],
      ['Health and logs', ['amd-smi metric -e', 'amd-smi bad-pages', 'amd-smi firmware', 'dmesg']],
      ['Partitions and links', ['amd-smi partition', 'amd-smi topology']],
    ],
  },
}

export default function GpuTrackPanel({ slug, onShowLabs }) {
  const track = GPU_TRACKS[slug]
  if (!track) return null
  const box = 'block text-left rounded-xl border border-white/10 bg-white/[0.04] px-4 py-3 hover:border-accent-cyan/40 transition-colors'
  const part = (title, text) => (
    <>
      <span className="block text-sm font-bold text-white">{title}</span>
      <span className="block text-xs text-surface-400 mt-1">{text}</span>
    </>
  )
  return (
    <FxPanel>
      <h2 className="text-base font-bold text-white m-0 mb-3">{track.name} track</h2>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <Link to={`/tutorials/learn/${track.lesson}`} className={box}>
          {part('Architecture', `How an ${track.name} GPU node is put together`)}
        </Link>
        <button type="button" onClick={onShowLabs} className={box}>
          {part('Labs', `Break-fix labs on a simulated ${track.name} node`)}
        </button>
        <Link to={`/journeys/${track.journey}`} className={box}>
          {part('Learning path', 'Lessons, labs and projects in order')}
        </Link>
      </div>
      <details className="mt-3">
        <summary className="cursor-pointer text-sm font-bold text-white py-2">Commands</summary>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
          {track.commands.map(([group, commands]) => (
            <div key={group}>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-surface-500 m-0 mb-1.5">{group}</h3>
              <ul className="m-0 p-0 list-none space-y-1">
                {commands.map((c) => <li key={c}><code className="text-xs text-surface-200">{c}</code></li>)}
              </ul>
            </div>
          ))}
        </div>
        <p className="text-xs text-surface-500 mt-3 mb-0">Run these in a lab terminal. Their output is simulated; no real GPU is involved.</p>
      </details>
    </FxPanel>
  )
}
