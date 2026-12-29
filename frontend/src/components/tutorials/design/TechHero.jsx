import { accentVars, techFor } from './techTheme'
import Stack3D from './Stack3D'
import TechIcon from './TechIcon'
import './tutorialDesign.css'

/** Accent-coloured page header with the technology's 3D stack beside the title. */
export default function TechHero({ topic, eyebrow, title, summary, compact = false, children }) {
  const tech = techFor(topic)
  return (
    <header className={`td-hero tech-scope ${compact ? 'td-hero-compact' : ''}`} style={accentVars(topic)}>
      <div className="td-hero-glow" aria-hidden="true" />
      <div className="td-hero-copy">
        <p className="td-eyebrow">
          <span className="td-chip-icon"><TechIcon topic={topic} size={16} /></span>
          {eyebrow || tech.label}
        </p>
        <h1 className="td-title"><span className="td-grad">{title}</span></h1>
        <p className="td-lead">{summary || tech.tagline}</p>
        {children}
      </div>
      {!compact && <div className="td-hero-art"><Stack3D topic={topic} /></div>}
    </header>
  )
}
