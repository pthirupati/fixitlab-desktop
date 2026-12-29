/** Circular percentage; the number is also the accessible name. */
export default function ProgressRing({ pct = 0, size = 64, label = 'complete' }) {
  const value = Math.max(0, Math.min(100, Math.round(pct)))
  const r = 26
  const c = 2 * Math.PI * r
  return (
    <svg className="td-ring" width={size} height={size} viewBox="0 0 64 64" role="img" aria-label={`${value}% ${label}`}>
      <circle className="td-ring-track" cx="32" cy="32" r={r} />
      <circle className="td-ring-fill" cx="32" cy="32" r={r} strokeDasharray={c} strokeDashoffset={c * (1 - value / 100)} transform="rotate(-90 32 32)" />
      <text x="32" y="36" textAnchor="middle">{value}%</text>
    </svg>
  )
}
