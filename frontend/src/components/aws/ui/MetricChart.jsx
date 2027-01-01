import { useMemo, useState } from 'react'
import { metricSeries } from './metrics'

// Lightweight offline SVG time-series chart (CloudWatch-style) with a hover tooltip. Avoids
// pulling a chart lib so the sim stays 100% offline. It draws what it is given: `values`, a single
// `current` figure, or a history worked out from `level` (see metrics.js). None of these: no data.
export default function MetricChart({ title, unit = '%', color = '#0073bb', level = null, variance = 0, since = 0, recent = null, points = 168, threshold = null, current = null, values = null, from = '7 days ago' }) {
  const data = useMemo(() => {
    if (values) return values.length > 1 ? values : [0, ...values, 0].slice(0, 2)
    // A figure the console really holds is drawn as it is: there is no history to invent.
    if (current != null) return Array(points).fill(current)
    if (level == null) return null
    return metricSeries({ seed: title, level, variance, since, points, recent })
  }, [values, current, title, level, variance, since, points, recent])

  const [hover, setHover] = useState(null)
  const W = 320
  const H = 120
  const pad = 24
  if (!data) {
    return (
      <div className="aws-card" style={{ padding: 12 }}>
        <div style={{ fontSize: 13, fontWeight: 700, marginBottom: 4 }}>{title}</div>
        <div style={{ fontSize: 12, color: 'var(--aws-text-secondary)', padding: '32px 0', textAlign: 'center' }}>No data: there is no resource to report this metric.</div>
      </div>
    )
  }
  const max = Math.max(...data, 1, threshold != null ? threshold : 0) * 1.1
  const thresholdY = threshold != null && max > 0 ? H - pad - (threshold / max) * (H - pad * 2) : null
  const stepX = (W - pad * 2) / (data.length - 1)
  const path = data.map((d, i) => `${i === 0 ? 'M' : 'L'} ${pad + i * stepX} ${H - pad - (d / max) * (H - pad * 2)}`).join(' ')

  return (
    <div className="aws-card" style={{ padding: 12 }}>
      <div style={{ fontSize: 13, fontWeight: 700, marginBottom: 4 }}>{title}</div>
      <div style={{ fontSize: 11, color: 'var(--aws-text-secondary)', marginBottom: 4 }}>{current != null ? 'Current value in this simulation; no history is kept' : 'Simulated from the resources in this environment'}</div>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} style={{ overflow: 'visible' }}
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect()
          const x = ((e.clientX - rect.left) / rect.width) * W
          const idx = Math.round((x - pad) / stepX)
          if (idx >= 0 && idx < data.length) setHover({ idx, v: data[idx] })
        }}
        onMouseLeave={() => setHover(null)}>
        {[0, 0.5, 1].map((g) => (
          <line key={g} x1={pad} x2={W - pad} y1={pad + g * (H - pad * 2)} y2={pad + g * (H - pad * 2)} stroke="#e9eaea" strokeWidth="1" />
        ))}
        <path d={`${path} L ${pad + (data.length - 1) * stepX} ${H - pad} L ${pad} ${H - pad} Z`} fill={color} opacity="0.08" />
        <path d={path} fill="none" stroke={color} strokeWidth="1.5" />
        {thresholdY != null && (
          <>
            <line x1={pad} x2={W - pad} y1={thresholdY} y2={thresholdY} stroke="#d13212" strokeWidth="1" strokeDasharray="4 3" />
            <text x={W - pad} y={thresholdY - 3} fontSize="9" fill="#d13212" textAnchor="end">Threshold {threshold}{unit}</text>
          </>
        )}
        {hover && (
          <>
            <line x1={pad + hover.idx * stepX} x2={pad + hover.idx * stepX} y1={pad} y2={H - pad} stroke={color} strokeDasharray="3 3" opacity="0.5" />
            <circle cx={pad + hover.idx * stepX} cy={H - pad - (hover.v / max) * (H - pad * 2)} r="3" fill={color} />
          </>
        )}
        <text x={pad} y={14} fontSize="10" fill="#879596">{max.toFixed(0)}{unit}</text>
        <text x={pad} y={H - pad + 12} fontSize="10" fill="#879596">{from}</text>
        <text x={W - pad - 20} y={H - pad + 12} fontSize="10" fill="#879596">now</text>
      </svg>
      {hover && <div style={{ fontSize: 12, color: 'var(--aws-text-secondary)' }}>Value: <strong>{hover.v.toFixed(2)}{unit}</strong></div>}
    </div>
  )
}
