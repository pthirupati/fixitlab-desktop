import { Link } from 'react-router-dom'
import { ArrowRight, Play } from 'lucide-react'
import TechIcon from '../../components/marketing/TechIcon'

const known = (n) => Number.isFinite(n)

/** The fixitlab home hero, with only what is true of this app and counts read from it. */
export function HomeHero({ name, counts, resume }) {
  const stats = [
    { value: counts.scenarios, label: 'hands-on labs' },
    { value: counts.technologies, label: 'technologies' },
    { value: counts.tutorials, label: 'tutorials' },
  ].filter((s) => known(s.value))
  return (
    <section aria-labelledby="home-title" className="fx-hero !py-8 !px-6">
      <div className="fx-hero-bg" aria-hidden="true" />
      <div className="fx-hero-grid-bg" aria-hidden="true" />
      <div className="fx-hero-orb" aria-hidden="true"
        style={{ top: -180, left: '8%', width: 460, height: 460, background: 'radial-gradient(circle, var(--fx-ac3) 0%, transparent 65%)', opacity: 0.28 }} />
      <div className="fx-hero-orb" aria-hidden="true"
        style={{ top: 40, right: -120, width: 420, height: 420, background: 'radial-gradient(circle, var(--fx-ac2) 0%, transparent 65%)', opacity: 0.22 }} />
      <div className="relative z-[2] max-w-[760px]">
        <p className="fx-hero-eyebrow">
          <span className="fx-pulse-dot" style={{ background: '#56e0b0' }} aria-hidden="true" />
          {name ? `Welcome, ${name}` : 'Welcome'}
        </p>
        <h1 id="home-title" className="fx-hero-h1 !text-[clamp(2.25rem,4.5vw,3.5rem)]">
          Break things.<br />
          <span className="fx-hero-gradient-text">Fix them.</span> Learn.
        </h1>
        <p className="fx-hero-lead">
          Practise on broken Linux, cloud, Kubernetes, networking, database, security and GPU systems.
          Pick up a ticket, find the cause, fix it and check your answer. Labs, tutorials and mock
          interviews run on this computer.
        </p>
        <div className="fx-hero-cta-row">
          {/* A returning learner's next step, without scrolling past the hero. */}
          {resume && (
            <Link to={resume.to} className="fx-btn-secondary" data-testid="home-resume">
              <Play size={16} aria-hidden="true" /> Continue where you left off
            </Link>
          )}
          <Link to="/scenarios" className="fx-btn-primary">Browse labs <ArrowRight size={17} aria-hidden="true" /></Link>
          <Link to="/dashboard" className="fx-btn-secondary">
            <Play size={16} fill="currentColor" stroke="none" aria-hidden="true" /> View dashboard
          </Link>
        </div>
        {stats.length > 0 && (
          <dl className="fx-hero-stats">
            {stats.map((s) => (
              <div key={s.label} className="flex flex-col-reverse">
                <dt className="fx-hero-stat-label">{s.label}</dt>
                <dd className="fx-hero-stat-val m-0">{s.value.toLocaleString('en-US')}</dd>
              </div>
            ))}
          </dl>
        )}
      </div>
    </section>
  )
}

function Pill({ tech }) {
  return (
    <Link to={`/scenarios?technology=${tech.slug}`} className="fx-marquee-pill">
      <span className="fx-marquee-pill-icon"><TechIcon slug={tech.slug} name={tech.name} size={19} /></span>
      <span className="fx-marquee-pill-name">{tech.name}</span>
      {tech.scenario_count > 0 && <span className="fx-marquee-pill-count">{tech.scenario_count} labs</span>}
    </Link>
  )
}

export function TechMarquee({ technologies }) {
  if (!technologies.length) return null
  return (
    <section aria-label="Technologies with labs" className="fx-marquee-section">
      <p className="fx-marquee-label">Practise across every technology</p>
      <div className="fx-marquee-track-wrap">
        <div className="fx-marquee-track">{technologies.map((t) => <Pill key={t.slug} tech={t} />)}</div>
        {/* The second copy makes the loop seamless and is hidden from the keyboard and screen readers. */}
        <div className="fx-marquee-track" aria-hidden="true" inert="">
          {technologies.map((t) => <Pill key={t.slug} tech={t} />)}
        </div>
      </div>
    </section>
  )
}
