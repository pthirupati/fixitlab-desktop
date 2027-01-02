/**
 * Says where a lab or console actually runs. Nothing in the desktop app runs in a cloud:
 * it is a model of a system, a container on this computer, or the learner's code on this computer.
 */
const KINDS = {
  simulated: ['Modelled', 'A modelled system inside FixItLab on this computer. Commands do not touch real machines.'],
  container: ['Local container', 'A real Docker container running on this computer.'],
  code: ['Runs on this computer', 'Your code is run by a sandbox on this computer.'],
}

export function labRuntime({ session, scenario }) {
  if (scenario?.coding_mode) return 'code'
  const container = String(session?.container_id ?? '')
  const real = session?.provider === 'docker' && scenario?.lab_mode !== 'simulation' && container && !container.startsWith('sim')
  return real ? 'container' : 'simulated'
}

export default function RuntimeBadge({ kind = 'simulated', className = '' }) {
  const [label, detail] = KINDS[kind] ?? KINDS.simulated
  return (
    <span data-testid="runtime-badge" title={detail}
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded border border-sky-400/40 bg-surface-950/90 px-2 py-0.5 text-[10px] font-semibold text-sky-300 ${className}`}>
      {label}<span className="sr-only">. {detail}</span>
    </span>
  )
}
