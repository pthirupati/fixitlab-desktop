import { Cpu, ExternalLink } from 'lucide-react'
import { GPU_ACADEMY_URL } from './links'

export default function GpuAcademyCard() {
  return (
    <aside aria-label="GPU Academy" className="glass-card rounded-xl p-5 flex flex-wrap items-center gap-4">
      <Cpu size={28} className="text-accent-cyan shrink-0" aria-hidden="true" />
      <div className="flex-1 min-w-[220px]">
        <h2 className="text-base font-bold text-white m-0">GPU Academy</h2>
        <p className="text-sm text-surface-400 m-0">
          Lessons on GPUs and AI infrastructure on our companion website. Opens in your browser and needs internet.
        </p>
      </div>
      <a href={GPU_ACADEMY_URL} target="_blank" rel="noreferrer" className="btn-secondary text-sm inline-flex items-center gap-2">
        Open GPU Academy <ExternalLink size={14} aria-hidden="true" />
      </a>
    </aside>
  )
}
