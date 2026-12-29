import { techFor } from './techTheme'

const HALF_W = 96
const HALF_H = 46
const DEPTH = 15
const GAP = 58
const CX = 112

/** An isometric drawing of a technology's layers, top layer first. */
export default function Stack3D({ topic }) {
  const tech = techFor(topic)
  const height = 2 * HALF_H + GAP * (tech.layers.length - 1) + DEPTH + 24
  const label = `${tech.label} stack, top to bottom: ${tech.layers.map(([name]) => name).join(', ')}`
  return (
    <svg className="td-stack" viewBox={`0 0 440 ${height}`} role="img" aria-label={label}>
      {/* Painted bottom-up so each layer sits on the one below. */}
      {tech.layers.map((_, n) => tech.layers.length - 1 - n).map((i) => {
        const y = 12 + HALF_H + i * GAP
        const [name, detail] = tech.layers[i]
        return (
          <g key={name} className="td-slab" style={{ '--i': i }}>
            <path className="td-slab-left" d={`M${CX - HALF_W} ${y} L${CX} ${y + HALF_H} v${DEPTH} L${CX - HALF_W} ${y + DEPTH} Z`} />
            <path className="td-slab-right" d={`M${CX} ${y + HALF_H} L${CX + HALF_W} ${y} v${DEPTH} L${CX} ${y + HALF_H + DEPTH} Z`} />
            <path className="td-slab-top" d={`M${CX} ${y - HALF_H} L${CX + HALF_W} ${y} L${CX} ${y + HALF_H} L${CX - HALF_W} ${y} Z`} />
            <circle className="td-slab-dot" cx={CX + HALF_W - 10} cy={y} r="3.5" />
            <path className="td-slab-leader" d={`M${CX + HALF_W - 10} ${y} H${CX + HALF_W + 24}`} />
            <text className="td-slab-name" x={CX + HALF_W + 30} y={y - 2}>{name}</text>
            <text className="td-slab-detail" x={CX + HALF_W + 30} y={y + 13}>{detail.length > 36 ? `${detail.slice(0, 35)}…` : detail}</text>
          </g>
        )
      })}
    </svg>
  )
}
