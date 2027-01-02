import { Link, useLocation } from 'react-router-dom'
import { locate } from './sections'

/** The pages of the current menu group. Nothing for a group that is a single page. */
export default function SectionTabs() {
  const { pathname } = useLocation()
  const { section, page } = locate(pathname)
  if (!section?.pages.length) return null
  return (
    <nav aria-label={`${section.label} pages`} className="mb-5 flex flex-wrap gap-1.5 border-b border-surface-700/70 pb-2">
      {section.pages.map(({ path: to, label }) => (
        <Link key={to} to={to} aria-current={to === page ? 'page' : undefined}
          className={`section-tab ${to === page ? 'sidebar-nav-active' : 'sidebar-nav-idle'}`}>
          {label}
        </Link>
      ))}
    </nav>
  )
}
