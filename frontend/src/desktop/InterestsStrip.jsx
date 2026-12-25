import { Link } from 'react-router-dom'
import { Star } from 'lucide-react'
import { useInterests } from './useInterests'

/** Shortcuts to the technologies the learner chose. Renders nothing until there are some. */
export default function InterestsStrip({ to = (slug) => `/technologies/${slug}`, label = 'Your interests' }) {
  const interests = useInterests()
  if (!interests.length) return null
  return (
    <nav aria-label={label} className="flex flex-wrap items-center gap-2">
      <span className="text-xs font-semibold text-surface-400 inline-flex items-center gap-1.5">
        <Star size={13} className="text-accent-amber" aria-hidden="true" /> {label}
      </span>
      {interests.map((i) => (
        <Link key={i.slug} to={to(i.slug)}
          className="px-3 py-1.5 rounded-lg text-xs font-semibold border border-accent-cyan/25 bg-accent-cyan/10 text-accent-cyan hover:border-accent-cyan/60">
          {i.name}
        </Link>
      ))}
      <Link to="/profile" className="text-xs text-surface-500 hover:text-white underline">Change</Link>
    </nav>
  )
}
