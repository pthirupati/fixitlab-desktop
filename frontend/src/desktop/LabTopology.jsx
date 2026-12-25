/** The machines of a multi-server lab and the network they share. */
export default function LabTopology({ hosts }) {
  const machines = (hosts ?? []).filter((h) => h?.name)
  if (machines.length < 2) return null
  const row = 46
  const height = machines.length * row + 10
  const middle = height / 2
  return (
    <figure className="m-0">
      <figcaption className="text-xs font-semibold text-surface-400 uppercase tracking-wider mb-2">Lab topology</figcaption>
      <svg viewBox={`0 0 260 ${height}`} className="w-full h-auto" role="img"
        aria-label={`${machines.length} machines on one private network: ${machines.map((h) => `${h.name}${h.ip ? ` at ${h.ip}` : ''}`).join(', ')}`}>
        <circle cx="30" cy={middle} r="22" className="fill-surface-800 stroke-surface-600" />
        <text x="30" y={middle + 3} textAnchor="middle" className="fill-surface-300 text-[9px]">network</text>
        {machines.map((h, i) => {
          const y = 8 + i * row
          return (
            <g key={h.name}>
              <line x1="52" y1={middle} x2="100" y2={y + 17} className="stroke-surface-600" />
              <rect x="100" y={y} width="156" height="36" rx="6" className="fill-surface-800 stroke-surface-600" />
              <text x="108" y={y + 15} className="fill-white text-[11px] font-semibold">{h.name.slice(0, 22)}</text>
              <text x="108" y={y + 28} className="fill-surface-400 text-[9px]">{[h.role, h.ip].filter(Boolean).join(' · ').slice(0, 32)}</text>
            </g>
          )
        })}
      </svg>
    </figure>
  )
}
