import { Link } from 'react-router-dom'
import {
  ArrowRight, Bot, BookOpen, CheckCircle2, Clock, Mic2, Monitor, Server, Skull, Terminal, Ticket, Play, Wrench, Zap,
} from 'lucide-react'

// Challenge types as the Scenarios page filters them.
const MODES = [
  { type: 'fix', icon: Wrench, label: 'Fix It', accent: '#49b5ff', desc: 'Something is broken. Find the root cause and repair it, as you would on a real on-call page.' },
  { type: 'do', icon: Play, label: 'Build It', accent: '#56e0b0', desc: 'Complete a task from scratch: configure services, ship infrastructure and prove it works.' },
  { type: 'hack', icon: Skull, label: 'Hack It', accent: '#ec6a5e', desc: 'Exploit a weakness, capture a hidden flag or break into a misconfigured system.' },
]

const FEATURES = [
  { icon: Terminal, title: 'Terminals and consoles', desc: 'A shell plus consoles such as Grafana, AWX, vCenter, Terraform and Windows Server. Each lab says whether its systems are modelled or run in a container.' },
  { icon: Ticket, title: 'Ticket workflow', desc: 'Labs open with an incident ticket: what happened, the priority, and what resolved looks like.' },
  { icon: Zap, title: 'Instant checking', desc: 'Check Solution inspects the lab and tells you what is still wrong. Practice labs are marked as unscored.' },
  { icon: Bot, title: 'Hints in steps', desc: 'A nudge first, then diagnostic steps, then the full fix. You choose how much help to take.' },
  { icon: Clock, title: 'Timed practice', desc: 'Work against the clock and see your best times in History.' },
  { icon: BookOpen, title: 'Tutorials and paths', desc: 'Lessons, projects, certification tracks and guided journeys linked to the labs.' },
]

const PRODUCTS = [
  { to: '/interviews', icon: Mic2, title: 'Mock interviews', desc: 'Voice interview rounds on your own machine, with a written report at the end.', cta: 'Open interviews' },
  { to: '/simulators', icon: Monitor, title: 'VMware and more', desc: 'A vCenter-style console with hosts, virtual machines and realistic faults, alongside the other lab consoles.', cta: 'Open lab consoles' },
  { to: '/technologies/ai-infra', icon: Server, title: 'Datacenter and GPU', desc: 'GPU and AI infrastructure labs, including a 3D datacenter where you replace failed hardware.', cta: 'See the labs' },
]

const STEPS = [
  { icon: BookOpen, color: '#49b5ff', title: 'Pick a ticket', desc: 'Choose a technology and a lab. The ticket tells you what is wrong.' },
  { icon: Monitor, color: '#d6a8ee', title: 'Start the lab', desc: 'A modelled system, or a Docker container on this computer if you have Docker.' },
  { icon: CheckCircle2, color: '#56e0b0', title: 'Fix and check', desc: 'Diagnose, repair, then check your answer and read the explanation.' },
]

function Heading({ eyebrow, title }) {
  return (
    <div className="text-center max-w-[640px] mx-auto mb-10">
      <p className="fx-home-eyebrow mx-auto" style={{ background: 'rgba(109,120,255,.1)', border: '1px solid rgba(109,120,255,.25)', color: '#aeb4ff' }}>{eyebrow}</p>
      <h2 className="fx-home-title">{title}</h2>
    </div>
  )
}

export default function HomeSections() {
  return (
    <div className="fx-marketing-page home-showcase !min-h-0 rounded-2xl">
      <section aria-label="Challenge modes" className="fx-home-section !py-12 !px-6">
        <div className="fx-home-section-inner">
          <Heading eyebrow="Challenge modes" title="Three ways to prove yourself" />
          <div className="fx-challenge-grid">
            {MODES.map(({ type, icon: Icon, label, accent, desc }) => (
              <Link key={type} to={`/scenarios?type=${type}`} className="fx-challenge-card">
                <div className="fx-challenge-icon" style={{ color: accent, borderColor: `${accent}4d`, background: `${accent}1f` }}>
                  <Icon size={28} aria-hidden="true" />
                </div>
                <h3>{label}</h3>
                <p>{desc}</p>
              </Link>
            ))}
          </div>
        </div>
      </section>

      <section aria-label="Interviews, lab consoles and datacenter" className="fx-home-section !py-12 !px-6">
        <div className="fx-home-section-inner">
          <Heading eyebrow="Beyond the terminal" title="Interviews, VMware and the datacenter" />
          <div className="fx-challenge-grid">
            {PRODUCTS.map(({ to, icon: Icon, title, desc, cta }) => (
              <Link key={to} to={to} className="fx-challenge-card">
                <div className="fx-challenge-icon" style={{ color: '#7cc6ff', borderColor: 'rgba(73,181,255,.3)', background: 'rgba(73,181,255,.12)' }}>
                  <Icon size={28} aria-hidden="true" />
                </div>
                <h3>{title}</h3>
                <p>{desc}</p>
                <p className="inline-flex items-center gap-1 home-card-cta mt-3">{cta} <ArrowRight size={14} aria-hidden="true" /></p>
              </Link>
            ))}
          </div>
        </div>
      </section>

      <section aria-label="What is included" className="fx-home-section !py-12 !px-6">
        <div className="fx-home-section-inner">
          <Heading eyebrow="In the app" title="Built for serious practice" />
          <div className="fx-feature-grid">
            {FEATURES.map(({ icon: Icon, title, desc }) => (
              <div key={title} className="fx-feature-card">
                <div className="fx-feature-icon" style={{ color: '#d6a8ee', borderColor: 'rgba(178,102,224,.25)', background: 'rgba(178,102,224,.18)' }}>
                  <Icon size={22} aria-hidden="true" />
                </div>
                <h3>{title}</h3>
                <p>{desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section aria-label="How it works" className="fx-home-section !py-12 !px-6">
        <div className="fx-home-section-inner">
          <Heading eyebrow="How it works" title="From ticket to fix" />
          <ol className="fx-how-grid list-none p-0 m-0">
            {STEPS.map(({ icon: Icon, color, title, desc }, i) => (
              <li key={title} className="fx-how-step text-center">
                <div className="fx-how-step-icon" style={{ color, borderColor: `${color}40`, background: `${color}2e`, border: `1px solid ${color}40` }}>
                  <Icon size={30} strokeWidth={1.6} aria-hidden="true" />
                </div>
                <div className="fx-how-step-pill" style={{ color, borderColor: `${color}40` }}>Step {i + 1}</div>
                <h3>{title}</h3>
                <p>{desc}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>
    </div>
  )
}
