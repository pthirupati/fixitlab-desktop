import { useEffect, useRef, useState } from 'react'
import { motion } from 'framer-motion'
import {
  ArrowRight, Play, Terminal, BookOpen, Sparkles, Award, Mic2, Server, Layers, Zap, Wrench, LineChart,
  Bug, Lightbulb, MessageSquare, LifeBuoy, FlaskConical, Cpu, Boxes, Thermometer, Cable, Gauge, Shield, Clock, Trophy, Monitor, CheckCircle2, Ticket, Bot, Hammer, Gift, ArrowUpRight, Video,
} from 'lucide-react'
import Page from '../components/Chrome'
import DownloadCards, { primaryDownload } from '../components/Downloads'
import HeroShowcase from '../components/HeroShowcase'
import TechIcon from '../components/TechIcon'
import TechCardGrid from '../components/TechCardGrid'
import InterviewShowcase from '../components/InterviewShowcase'
import VMwareShowcase from '../components/VMwareShowcase'
import DatacenterWalkAnimation from '../components/DatacenterWalkAnimation'
import { catalogEntryForTech } from '../techCatalog'
import { fadeUp, fadeLeft, fadeRight, scaleIn, blurIn, staggerContainer, viewportOnce } from '../motion'
import { Link, countsNote, num, useData, useRelease } from '../lib'

const reveal = (variants) => ({ initial: 'hidden', whileInView: 'visible', viewport: viewportOnce, variants })

function Eyebrow({ rgb, color, children, center = true }) {
  return (
    <div className={`fx-home-eyebrow ${center ? 'mx-auto' : ''}`} style={{ background: `rgba(${rgb},.12)`, border: `1px solid rgba(${rgb},.3)`, color }}>
      {children}
    </div>
  )
}

function Heading({ eyebrow, rgb, color, title, children, className = 'mb-14' }) {
  return (
    <motion.div className={`text-center max-w-[640px] mx-auto ${className}`} {...reveal(blurIn)}>
      {eyebrow && <Eyebrow rgb={rgb} color={color}>{eyebrow}</Eyebrow>}
      <h2 className="fx-home-title">{title}</h2>
      <p className="fx-home-sub mx-auto">{children}</p>
    </motion.div>
  )
}

function Orb({ className, parallax, size, color, opacity = 0.1 }) {
  return (
    <div className={`fx-parallax-orb absolute pointer-events-none ${className}`} aria-hidden="true" data-parallax={parallax}
      style={{ width: size, height: size, background: `radial-gradient(circle, ${color} 0%, transparent 70%)`, opacity, filter: 'blur(44px)' }} />
  )
}

/* ── Hero ─────────────────────────────────────────────── */
function Hero({ stats, download, release }) {
  const orbs = [
    { top: '-180px', left: '8%', width: 560, height: 560, c: '--fx-ac3', opacity: 0.3, animation: 'fxFloat 13s ease-in-out infinite' },
    { top: 80, right: -100, width: 520, height: 520, c: '--fx-ac2', opacity: 0.26, animation: 'fxFloatX 16s ease-in-out infinite' },
    { bottom: -220, left: '38%', width: 480, height: 480, c: '--fx-ac', opacity: 0.22, animation: 'fxMorph 18s ease-in-out infinite' },
  ]
  return (
    <section className="fx-hero">
      <div className="fx-hero-bg" aria-hidden="true" />
      <div className="fx-hero-grid-bg" aria-hidden="true" data-parallax="0.06" />
      {orbs.map(({ c, ...style }) => (
        <div key={c} className="fx-hero-orb" aria-hidden="true" style={{ ...style, background: `radial-gradient(circle, var(${c}) 0%, transparent 65%)` }} />
      ))}
      <motion.div className="fx-hero-inner" initial="hidden" animate="visible" variants={staggerContainer}>
        <div>
          <motion.div className="fx-hero-eyebrow" variants={fadeUp}>
            <span className="fx-pulse-dot" style={{ background: '#56e0b0' }} />
            Free desktop app · Jira tickets · AI interviews
          </motion.div>
          <motion.h1 className="fx-hero-h1" variants={fadeUp}>
            Break things.<br />
            <span className="fx-hero-gradient-text">Fix them.</span> Get hired.
          </motion.h1>
          <motion.p className="fx-hero-lead" variants={fadeUp}>
            Train like your whole platform team is on call. Break-fix labs across{' '}
            <strong>{stats ? num(stats.technologies) : 'dozens of'} technologies</strong> — Linux, AWS, Azure,
            GCP, Kubernetes, Docker, Terraform, VMware, Ansible, networking, databases, security &amp; SOC,
            observability, and a deep <strong>AI infrastructure track</strong>: GPUs and NVIDIA
            diagnostics, LLM serving, prompt engineering and data science.
          </motion.p>
          <motion.p className="fx-hero-lead" variants={fadeUp}>
            Start from zero with guided tutorials, pick up a Jira-style incident, work the problem in a simulated
            environment on your own computer, fix it under time pressure, and check it instantly. Walk a{' '}
            <strong>3D datacenter</strong> to swap failed hardware, chase thermal and power faults, and trace
            cabling. Then work through <strong>portfolio projects</strong> and practise a{' '}
            <strong>mock interview</strong> — free, offline and with no account.
          </motion.p>
          <motion.div className="fx-hero-cta-row" variants={fadeUp}>
            <a href={download.href} data-magnetic className="fx-btn-primary">
              {download.label} <ArrowRight size={17} />
            </a>
            <Link to="/tutorials" className="fx-btn-secondary">
              <BookOpen size={16} /> Read the tutorials
            </Link>
          </motion.div>
          <motion.p className="text-sm text-white/55 -mt-2 mb-6 min-h-[1.4em]" variants={fadeUp}>{download.note}</motion.p>
          <motion.div className="fx-hero-stats" variants={fadeUp}>
            {[['technologies', 'Technologies'], ['scored', 'Auto-scored labs'], ['tutorials', 'Tutorials'], ['projects', 'Guided projects']].map(([key, label]) => (
              <div key={key}>
                <div className="fx-hero-stat-val">{num(stats?.[key])}</div>
                <div className="fx-hero-stat-label">{label}</div>
              </div>
            ))}
          </motion.div>
          <p className="text-xs text-amber-300/90 mt-3 mb-0">{countsNote(stats, release)}</p>
        </div>
        <motion.div variants={fadeUp} className="order-first lg:order-none">
          <HeroShowcase />
        </motion.div>
      </motion.div>
    </section>
  )
}

/* ── Marquee ──────────────────────────────────────────── */
function Marquee({ technologies }) {
  const pills = (hidden) => technologies.map((tech) => (
    <Link key={tech.slug} to={`/technologies?t=${tech.slug}`} className="fx-marquee-pill" tabIndex={hidden ? -1 : undefined}>
      <span className="fx-marquee-pill-icon"><TechIcon slug={tech.slug} name={tech.name} size={19} /></span>
      <span className="fx-marquee-pill-name">{tech.name}</span>
      <span className="fx-marquee-pill-count">{num(tech.scenario_count)} labs</span>
    </Link>
  ))
  return (
    <section className="fx-marquee-section">
      <p className="fx-marquee-label">Practise across every technology</p>
      <div className="fx-marquee-track-wrap">
        <div className="fx-marquee-track">{pills(false)}</div>
        <div className="fx-marquee-track" aria-hidden="true" inert="">{pills(true)}</div>
      </div>
    </section>
  )
}

/* ── Start from zero ──────────────────────────────────── */
const TRACKS = [
  { id: 'linux', label: 'Linux & Cloud Ops', tutorial: '/tutorials?c=guides-linux&t=linux-command-line-basics', tech: 'linux', basics: 'the Linux command line', path: 'Linux' },
  { id: 'ai', label: 'AI Infra & GPUs', tutorial: '/tutorials?c=gpu-nvidia-zero-hero', tech: 'gpu', basics: 'GPUs, drivers and CUDA', path: 'GPU & AI infrastructure' },
  { id: 'data', label: 'Data & ML', tutorial: '/tutorials?c=data-science-zero-hero', tech: 'data-science', basics: 'pandas, SQL and real datasets', path: 'data science' },
  { id: 'k8s', label: 'Containers & K8s', tutorial: '/tutorials?c=docker-containers-zero-hero', tech: 'kubernetes', basics: 'containers and Kubernetes', path: 'container platform' },
]

function Onboarding() {
  const [trackId, setTrackId] = useState(TRACKS[0].id)
  const track = TRACKS.find((t) => t.id === trackId)
  const steps = [
    { icon: BookOpen, title: 'Learn the basics', desc: `A plain-English tutorial on ${track.basics} — no prior experience needed.`, to: track.tutorial, cta: 'Read the tutorial' },
    { icon: Terminal, title: 'Fix your first lab', desc: 'Install the app, open an easy scenario and solve it with hints when you need them.', to: '/download', cta: 'Get the app' },
    { icon: Sparkles, title: 'Build a streak', desc: `Follow the ${track.path} scenarios from easy to hard and unlock achievements as you go.`, to: `/technologies?t=${track.tech}`, cta: 'See the labs' },
  ]
  return (
    <section className="fx-home-section overflow-hidden">
      <div className="fx-home-section-inner max-w-[1100px]">
        <motion.div className="text-center max-w-[640px] mx-auto mb-12" {...reveal(blurIn)}>
          <Eyebrow rgb="6,182,212" color="#22d3ee">New here?</Eyebrow>
          <h2 className="fx-home-title">Start from zero — pick your track</h2>
          <p className="fx-home-sub mx-auto">
            Whether you are heading for cloud ops, GPUs and AI infrastructure, data and ML, or
            container platforms — three short steps from zero to your first solved lab.
          </p>
          <div className="flex flex-wrap justify-center gap-2 mt-7">
            {TRACKS.map((t) => (
              <button key={t.id} type="button" onClick={() => setTrackId(t.id)} aria-pressed={t.id === trackId}
                className="px-3.5 py-2 rounded-full text-xs font-semibold transition-colors"
                style={t.id === trackId
                  ? { background: 'rgba(6,182,212,.16)', border: '1px solid rgba(6,182,212,.5)', color: '#67e8f9' }
                  : { background: 'rgba(255,255,255,.04)', border: '1px solid rgba(255,255,255,.1)', color: 'rgba(255,255,255,.62)' }}>
                {t.label}
              </button>
            ))}
          </div>
        </motion.div>
        <motion.div className="grid gap-4 sm:grid-cols-3" {...reveal(staggerContainer)}>
          {steps.map(({ icon: Icon, title, desc, to, cta }, i) => (
            <motion.div key={title} variants={fadeUp}>
              <Link to={to} data-magnetic className="group flex h-full flex-col rounded-2xl p-6 transition-colors" style={{ background: 'rgba(255,255,255,.03)', border: '1px solid rgba(255,255,255,.08)' }}>
                <div className="flex items-center gap-3 mb-3">
                  <span className="w-9 h-9 rounded-xl flex items-center justify-center shrink-0" style={{ background: 'rgba(6,182,212,.12)', border: '1px solid rgba(6,182,212,.25)', color: '#22d3ee' }}>
                    <Icon size={18} strokeWidth={1.8} />
                  </span>
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-white/55">Step {i + 1}</span>
                </div>
                <h3 className="text-base font-bold text-white mb-1.5">{title}</h3>
                <p className="text-sm text-white/55 leading-relaxed flex-1">{desc}</p>
                <span className="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-accent-cyan group-hover:gap-2 transition-all">
                  {cta} <ArrowRight size={15} />
                </span>
              </Link>
            </motion.div>
          ))}
        </motion.div>
      </div>
    </section>
  )
}

/* ── Challenge modes ──────────────────────────────────── */
const MODES = [
  { type: 'fix', icon: Wrench, label: 'Fix It', rgb: '73,181,255', accent: '#49b5ff', desc: 'Something is broken. Diagnose the root cause and repair it before the timer runs out — like a real on-call page.' },
  { type: 'do', icon: Play, label: 'Do It', rgb: '86,224,176', accent: '#56e0b0', desc: 'Carry out an operational task from start to finish — configure services and prove you can deliver.' },
  { type: 'build', icon: Hammer, label: 'Build It', rgb: '235,106,94', accent: '#ec6a5e', desc: 'Start from a minimal environment and put a working setup together yourself.' },
]

function ChallengeModes({ stats }) {
  return (
    <section id="modes" className="fx-home-section">
      <Orb className="top-[4%] right-[5%]" parallax="0.24" size={320} color="var(--fx-ac3)" />
      <div className="fx-home-section-inner">
        <Heading eyebrow="Challenge modes" rgb="109,120,255" color="#aeb4ff" title="Three ways to prove yourself" className="mb-16">
          Each scenario type tests a different depth of skill — from rapid triage to building from scratch.
        </Heading>
        <div className="fx-challenge-grid">
          {MODES.map(({ type, icon: Icon, label, rgb, accent, desc }, i) => (
            <motion.div key={type} {...reveal([fadeLeft, scaleIn, fadeRight][i])} transition={{ delay: i * 0.08 }}>
              <Link to="/technologies" className="fx-challenge-card" style={{ background: `linear-gradient(165deg, rgba(${rgb},.08), rgba(255,255,255,.02))` }}>
                <div className="fx-challenge-icon" style={{ background: `linear-gradient(135deg, rgba(${rgb},.22), rgba(${rgb},.06))`, borderColor: `rgba(${rgb},.3)`, color: accent }}>
                  <Icon size={28} />
                </div>
                <h3>{label}</h3>
                <p>{desc}</p>
                {stats?.by_type?.[type] ? <p className="!mt-3 font-semibold" style={{ color: accent }}>{num(stats.by_type[type])} labs</p> : null}
              </Link>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  )
}

/* ── Technologies ─────────────────────────────────────── */
function Technologies({ technologies }) {
  return (
    <section id="tech" className="fx-home-section" style={{ paddingTop: 0 }}>
      <div className="fx-home-section-inner">
        <Heading eyebrow="Technologies" rgb="86,224,176" color="#56e0b0" title="Choose your battleground">
          Every technology is included and free. Scenario counts come from the content shipped with the app.
        </Heading>
        {technologies.length > 0 && (
          <motion.div {...reveal(staggerContainer)}>
            <TechCardGrid technologies={technologies} linkTo={(tech) => `/technologies?t=${tech.slug}`} />
          </motion.div>
        )}
        <motion.div className="fx-cta-strip mt-10" {...reveal(scaleIn)}>
          <div className="fx-cta-strip-glow" aria-hidden="true" />
          <div className="relative">
            <h2>Not sure where to start?</h2>
            <p>Browse the full lab list and filter by technology, difficulty, and type.</p>
          </div>
          <Link to="/technologies" data-magnetic className="fx-btn-primary relative shrink-0">
            Browse the labs <ArrowRight size={15} />
          </Link>
        </motion.div>
      </div>
    </section>
  )
}

/* ── Certifications and journeys ──────────────────────── */
function Certifications({ paths }) {
  const [all, setAll] = useState(false)
  if (!paths) return null
  const tracks = all ? paths.certifications : paths.certifications.slice(0, 8)
  const card = 'block h-full p-5 rounded-2xl border border-surface-800 bg-surface-900/40'
  return (
    <section id="certifications" className="fx-home-section">
      <div className="fx-home-section-inner">
        <Heading eyebrow="Certification prep" rgb="245,166,35" color="#f5a623" title="Vendor-aligned certification labs">
          RHCSA, CKA and more. These are practice tracks to organise your study — not official exams, and not affiliated with or endorsed by any vendor.
        </Heading>
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {tracks.map((track) => (
            <div key={track.code} className={card}>
              <div className="flex items-center gap-2 mb-2">
                <Award size={18} className="text-amber-400 shrink-0" />
                <span className="text-xs font-mono text-surface-500 uppercase">{track.vendor || 'Cert'}</span>
              </div>
              <h3 className="font-semibold text-white">{track.name}</h3>
              <p className="text-xs text-surface-500 mt-2 line-clamp-2">{track.description || track.code}</p>
            </div>
          ))}
        </div>
        {paths.certifications.length > 8 && (
          <div className="text-center mt-10">
            <button type="button" className="fx-btn-secondary inline-flex items-center gap-2" aria-expanded={all} onClick={() => setAll(!all)}>
              {all ? 'Show fewer' : `View all ${paths.certifications.length} tracks`}
            </button>
          </div>
        )}
        <h3 className="text-2xl font-bold text-white text-center mt-16 mb-6">Learning journeys</h3>
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {paths.journeys.map((j) => (
            <details key={j.title} className={card}>
              <summary className="cursor-pointer font-semibold text-white">{j.title}</summary>
              <p className="text-xs text-surface-400 mt-3 mb-0 leading-relaxed">{j.description}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  )
}

/* ── Interview studio ─────────────────────────────────── */
const INTERVIEW_BULLETS = [
  { icon: Mic2, title: 'Spoken, in your language', desc: 'From version 0.1.5, interviews are held by voice in English, Hindi or Telugu: you listen and answer out loud.' },
  { icon: Video, title: 'Camera is your choice', desc: 'Every join starts with camera and microphone off. You turn on the microphone to answer; the camera is optional.' },
  { icon: Award, title: 'STAR scoring engine', desc: 'Answers are scored on Situation, Task, Action and Result coverage, with feedback after the round.' },
  { icon: Terminal, title: 'Works offline', desc: 'A built-in interview engine needs no internet. Voices are downloaded once (English about 400 MB, Hindi 537 MB, Telugu 265 MB, all about 800 MB). Optional local AI through Ollama runs on your machine.' },
  { icon: Trophy, title: 'Reports you keep', desc: 'Round reports and practice certificates are records stored on your computer, not accredited qualifications.' },
]

function Interview() {
  return (
    <section id="interview" className="fx-home-section overflow-hidden">
      <div className="absolute inset-[-120px] pointer-events-none" aria-hidden="true" data-parallax="0.1" style={{ background: 'linear-gradient(135deg, rgba(88,28,135,.28) 0%, rgba(139,92,246,.12) 42%, rgba(12,10,28,0) 72%)' }} />
      <div className="fx-home-section-inner grid grid-cols-1 lg:grid-cols-2 gap-[72px] items-center relative">
        <motion.div {...reveal(fadeLeft)}>
          <Eyebrow rgb="178,102,224" color="#d6a8ee" center={false}>AI Interview Studio</Eyebrow>
          <h2 className="fx-home-title">Get ready with face-to-face AI interviews</h2>
          <p className="fx-home-sub !mb-9">
            Talk with an AI interviewer in a video-call style room, in English, Hindi or Telugu. Technical, Techno-Manager, HR, Deep Dive and Leadership rounds with STAR scoring and actionable feedback. The interviewer’s voice is computer-generated.
          </p>
          <div className="flex flex-col gap-5 mb-10">
            {INTERVIEW_BULLETS.map(({ icon: Icon, title, desc }) => (
              <div key={title} className="flex items-start gap-[15px]">
                <div className="w-10 h-10 rounded-[11px] shrink-0 flex items-center justify-center" style={{ background: 'rgba(178,102,224,.12)', border: '1px solid rgba(178,102,224,.25)', color: '#d6a8ee' }}>
                  <Icon size={17} />
                </div>
                <div>
                  <p className="font-semibold text-base text-white m-0 mb-0.5">{title}</p>
                  <p className="text-sm leading-relaxed text-white/55 m-0">{desc}</p>
                </div>
              </div>
            ))}
          </div>
          <div className="flex flex-wrap gap-3">
            <Link to="/download" data-magnetic className="fx-btn-primary" style={{ background: 'linear-gradient(135deg, var(--fx-ac2), var(--fx-ac))', boxShadow: '0 10px 34px rgba(178,102,224,.38)' }}>
              Download to practise <ArrowRight size={16} />
            </Link>
            <Link to="/mock-interviews" className="fx-btn-secondary">How mock interviews work</Link>
          </div>
        </motion.div>
        <motion.div {...reveal(fadeRight)}>
          <InterviewShowcase />
        </motion.div>
      </div>
    </section>
  )
}

/* ── VMware ───────────────────────────────────────────── */
function Bullets({ items, rgb, color }) {
  return (
    <div className="flex flex-col gap-4 mb-9">
      {items.map(([Icon, text]) => (
        <div key={text} className="flex items-center gap-[13px]">
          <span className="w-[34px] h-[34px] rounded-[9px] shrink-0 flex items-center justify-center" style={{ background: `rgba(${rgb},.12)`, border: `1px solid rgba(${rgb},.25)`, color }}>
            <Icon size={16} strokeWidth={1.8} />
          </span>
          <span className="fx-home-bullet-text text-[15px] text-white/80">{text}</span>
        </div>
      ))}
    </div>
  )
}

function VMware() {
  return (
    <section id="vmware" className="fx-home-section overflow-hidden" style={{ paddingTop: 0 }}>
      <div className="fx-home-section-inner grid grid-cols-1 lg:grid-cols-[1.05fr_0.95fr] gap-[60px] items-center relative">
        <motion.div {...reveal(fadeLeft)}>
          <VMwareShowcase />
        </motion.div>
        <motion.div {...reveal(fadeRight)}>
          <Eyebrow rgb="91,155,213" color="#7cc0f0" center={false}><Server size={13} className="inline mr-1" /> VMware vCenter Lab</Eyebrow>
          <h2 className="fx-home-title">Master VMware vSphere in a simulated lab</h2>
          <p className="fx-home-sub !mb-[34px]">
            Practise vCenter and ESXi operations in a simulated environment — no expensive lab hardware. Fix HA failures, run vMotion migrations, resolve datastore alerts and more.
          </p>
          <Bullets rgb="91,155,213" color="#7cc0f0" items={[
            [Layers, 'vCenter-style UI — hosts, VMs, storage & networking'],
            [Zap, 'vMotion, HA, DRS, snapshots & maintenance mode'],
            [Wrench, 'Realistic faults: disconnected hosts, full datastores'],
            [LineChart, 'Performance charts & recent-tasks panel'],
          ]} />
          <div className="flex flex-col sm:flex-row gap-3">
            <Link to="/technologies?t=vmware" data-magnetic className="fx-btn-primary inline-flex" style={{ background: 'linear-gradient(135deg, #2a6ab5, #5b9bd5)', boxShadow: '0 10px 34px rgba(91,155,213,.4)' }}>
              See VMware labs <ArrowRight size={16} />
            </Link>
            <Link to="/technologies" className="fx-btn-secondary inline-flex items-center gap-2">All technologies</Link>
          </div>
        </motion.div>
      </div>
    </section>
  )
}

/* ── Datacenter / GPU ─────────────────────────────────── */
function Datacenter() {
  return (
    <section id="datacenter" className="fx-home-section overflow-hidden">
      <div className="fx-home-section-inner grid grid-cols-1 lg:grid-cols-[0.95fr_1.05fr] gap-[60px] items-center relative">
        <motion.div {...reveal(fadeLeft)}>
          <Eyebrow rgb="118,185,0" color="#9ae600" center={false}><Cpu size={13} className="inline mr-1" /> 3D Datacenter &amp; GPU / AI Infrastructure</Eyebrow>
          <h2 className="fx-home-title">Walk a datacenter. Run a GPU fleet.</h2>
          <p className="fx-home-sub !mb-[34px]">
            Put on a badge and walk a simulated floor in 3D — open racks, pull a dead PSU, reseat a fibre run,
            and watch the thermal envelope react. Then take the same fleet up the stack: NVIDIA driver and XID
            diagnostics, DCGM health, MIG partitioning, LLM serving and MLOps.
          </p>
          <Bullets rgb="118,185,0" color="#9ae600" items={[
            [Boxes, 'Walk the hall in first person — WASD, mouse-look, badge-in at the mantrap'],
            [Thermometer, 'Chase facility faults: CRAC failure, hot aisles, PDU load, breaker trips'],
            [Cable, 'Swap failed sleds, reseat cables, trace ToR-to-spine links by hand'],
            [Gauge, 'GPU fleet ops: XID faults, ECC row-remap, NVLink degradation, MIG, DCGM'],
          ]} />
          <div className="flex flex-wrap gap-3">
            <Link to="/technologies?t=datacenter" data-magnetic className="fx-btn-primary">Datacenter labs <ArrowRight size={17} /></Link>
            <Link to="/technologies?t=gpu" className="fx-btn-secondary"><Cpu size={16} /> Explore GPU labs</Link>
          </div>
        </motion.div>
        <motion.div {...reveal(fadeRight)}>
          <DatacenterWalkAnimation />
        </motion.div>
      </div>
    </section>
  )
}

/* ── Features and how it works ────────────────────────── */
const COLORS = {
  cyan: { background: 'rgba(73,181,255,.18)', borderColor: 'rgba(73,181,255,.25)', color: '#49b5ff' },
  purple: { background: 'rgba(178,102,224,.18)', borderColor: 'rgba(178,102,224,.25)', color: '#d6a8ee' },
  amber: { background: 'rgba(254,177,85,.18)', borderColor: 'rgba(254,177,85,.25)', color: '#feb155' },
  green: { background: 'rgba(86,224,176,.18)', borderColor: 'rgba(86,224,176,.25)', color: '#56e0b0' },
}
const FEATURES = [
  [Terminal, 'cyan', 'Terminal & Technology Labs', 'A lab terminal plus Grafana, AWX, VMware vCenter, Terraform and Windows Server style consoles. Built-in simulator, with real containers for supported labs if you run Docker.'],
  [Ticket, 'amber', 'Jira & ITSM Workflow', 'Scenarios open with a realistic ticket — incident narrative, priority, environment state and resolution criteria. Practise the way platform teams work.'],
  [Mic2, 'purple', 'AI Interview Studio', 'Voice interviews in English, Hindi and Telugu: technical, manager, HR, deep-dive and leadership rounds with resume-aware questions and STAR scoring.'],
  [Shield, 'purple', 'Private by Design', 'No account and no telemetry. Your progress and answers stay on your computer.'],
  [Clock, 'amber', 'Timed Incident Response', 'Race the clock like a real on-call page — the same pressure you face in production.'],
  [Zap, 'cyan', 'Instant Validation', 'Click "Check Solution" and the grader inspects your lab to verify the fix.'],
  [Bot, 'green', 'Guided Hints', 'Progressive hints, from a nudge to the full fix. Learn the method first, answers only when you need them.'],
  [Gift, 'amber', 'Free and Offline', 'Everything is unlocked from the first launch, with no account. Internet is only needed to download and update.'],
]

function Features() {
  return (
    <section id="features" className="fx-home-section">
      <Orb className="top-[8%] left-[4%]" parallax="0.2" size={340} color="var(--fx-ac2)" opacity={0.09} />
      <div className="fx-home-section-inner">
        <Heading eyebrow="Platform" rgb="73,181,255" color="#7cc6ff" title="Built for serious engineers" className="mb-[60px]">
          Everything you need to practise any of these technologies — in one app.
        </Heading>
        <motion.div className="fx-feature-grid" {...reveal(staggerContainer)}>
          {FEATURES.map(([Icon, color, title, desc]) => (
            <motion.div key={title} className="fx-feature-card" variants={scaleIn}>
              <div className="fx-feature-icon" style={COLORS[color]}><Icon size={22} /></div>
              <h3>{title}</h3>
              <p>{desc}</p>
            </motion.div>
          ))}
        </motion.div>
      </div>
    </section>
  )
}

const STAGES = [
  ['Read the ticket', 'What is broken, who is affected, and what "resolved" has to look like.'],
  ['Investigate', 'Logs, status commands and consoles in the simulated environment. Change nothing yet.'],
  ['Name the cause', 'Say what you think is wrong. If you are stuck, take one hint, not the whole answer.'],
  ['Fix it', 'Apply the change. Break something else? Reset the lab and try again.'],
  ['Check Solution', 'The grader inspects the state of your lab, so you know whether it really works.'],
  ['Explain it', 'Retell the incident out loud in a mock interview.'],
]

function HowItWorks() {
  const bubble = 'rounded-xl px-4 py-3 text-sm leading-relaxed'
  return (
    <section id="how" className="fx-home-section overflow-hidden">
      <div className="fx-home-section-inner max-w-[1100px] grid grid-cols-1 lg:grid-cols-2 gap-12 items-start">
        <div>
          <Eyebrow rgb="254,177,85" color="#feb155" center={false}>How a lab works</Eyebrow>
          <h2 className="fx-home-title">You do the fixing. The app checks it.</h2>
          <p className="fx-home-sub !mb-8">Watching someone else solve an outage feels like learning. Solving one yourself is.</p>
          <ol className="list-none p-0 m-0">
            {STAGES.map(([title, desc], i) => (
              <li key={title} className="flex gap-4 py-3 border-b border-white/10">
                <span className="font-mono text-xs text-[#feb155] pt-1">{String(i + 1).padStart(2, '0')}</span>
                <span>
                  <b className="block text-white">{title}</b>
                  <span className="text-sm text-white/60">{desc}</span>
                </span>
              </li>
            ))}
          </ol>
        </div>
        <figure className="m-0 rounded-2xl border border-white/10 bg-[#0d1022] p-5 lg:sticky lg:top-24">
          <figcaption className="text-xs uppercase tracking-wider text-white/55 mb-4">Illustration of a lab session</figcaption>
          <div className="flex flex-col gap-3">
            <p className={`${bubble} m-0 bg-amber-500/10 border border-amber-500/25 text-white/80`}><b className="text-amber-300">Ticket:</b> The web page is down. It must answer on port 80 again.</p>
            <pre className={`${bubble} m-0 bg-black/40 border border-white/10 text-emerald-300 overflow-x-auto`}>{'$ systemctl status nginx\n  Active: failed\n$ nginx -t\n  [emerg] unexpected "}" in nginx.conf\n$ vi /etc/nginx/nginx.conf\n$ systemctl restart nginx'}</pre>
            <p className={`${bubble} m-0 bg-emerald-500/10 border border-emerald-500/25 text-white/80`}><b className="text-emerald-300">Check Solution:</b> passed.</p>
          </div>
        </figure>
      </div>
    </section>
  )
}

/* ── What is in the app ───────────────────────────────── */
const WAYS = [
  [Terminal, 'Break-fix labs', 'Tickets, a lab terminal, simulated consoles and an instant check.', '/technologies', 'Browse the labs'],
  [BookOpen, 'Tutorials', 'Lessons with diagrams and a short quiz, readable here and offline in the app.', '/tutorials', 'Read the tutorials'],
  [Mic2, 'Mock interviews', 'Spoken rounds in English, Hindi or Telugu with a report afterwards.', '/mock-interviews', 'See how they work'],
  [FlaskConical, 'Projects and playgrounds', 'Longer guided builds, plus scratch space for commands, SQL and code.', '/projects', 'See the projects'],
]

function FourWays() {
  return (
    <section id="app" className="fx-home-section">
      <div className="fx-home-section-inner max-w-[1100px]">
        <Heading eyebrow="One app" rgb="109,120,255" color="#aeb4ff" title="Four ways to get better" className="mb-10">
          Learn it, practise it, build with it and talk about it, without moving between sites.
        </Heading>
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {WAYS.map(([Icon, title, desc, to, cta]) => (
            <Link key={title} to={to} className={`${card} no-underline hover:bg-white/5`} style={cardStyle}>
              <Icon size={22} className="text-[#aeb4ff] mb-3" />
              <h3 className="text-base font-bold text-white mb-1.5">{title}</h3>
              <p className="text-sm text-white/60 leading-relaxed flex-1 m-0">{desc}</p>
              <span className="mt-4 text-sm font-semibold text-[#aeb4ff]">{cta} <ArrowRight size={14} className="inline" /></span>
            </Link>
          ))}
        </div>
      </div>
    </section>
  )
}

/* ── First launch, under the download cards ───────────── */
const FIRST_LAUNCH = [
  ['macOS', 'Drag the app to Applications, Control-click it, choose Open. On macOS 15 use System Settings, Privacy & Security, Open Anyway.'],
  ['Windows', 'In "Windows protected your PC", click More info, then Run anyway. JavaScript, HTML, Python and shell code labs do not run on Windows yet.'],
  ['Linux', 'Make the AppImage executable and run it. Install bubblewrap to run code labs.'],
]

function FirstLaunch() {
  return (
    <>
      <aside id="first-launch" className="mt-8 rounded-2xl p-6 border border-amber-500/30 bg-amber-500/5">
        <h3 className="text-lg font-bold text-white mb-1">Your system will warn you the first time</h3>
        <p className="text-sm text-white/65 mb-4">The installers are not code-signed, so your system asks you to confirm once.</p>
        <div className="grid md:grid-cols-3 gap-4">
          {FIRST_LAUNCH.map(([os, text]) => (
            <p key={os} className="m-0 text-sm text-white/65 leading-relaxed"><b className="block text-white mb-1">{os}</b>{text}</p>
          ))}
        </div>
        <p className="text-sm mt-4 mb-0"><Link to="/download#install" className="text-[#aeb4ff]">Full first launch and checksum steps</Link></p>
      </aside>
      <ol className="grid sm:grid-cols-3 gap-4 list-none p-0 mt-6 mb-0">
        {[['Install', 'Open the app. No account to create.'], ['Pick a model (optional)', 'Setup can install Ollama for interview wording. A separate, large download.'], ['Start', 'Open an easy lab and fix it.']].map(([title, text], i) => (
          <li key={title} className={card} style={cardStyle}>
            <span className="font-mono text-xs text-[#aeb4ff]">Step {i + 1}</span>
            <b className="text-white mt-1">{title}</b>
            <span className="text-sm text-white/60">{text}</span>
          </li>
        ))}
      </ol>
    </>
  )
}

/* ── Release notes ────────────────────────────────────── */
function WhatsNew({ release }) {
  const body = useRef(null)
  useEffect(() => {
    if (!body.current || !release?.notes) return
    body.current.textContent = ''
    window.FXL_MD(body.current, release.notes)
  }, [release])
  return (
    <section id="whats-new" className="fx-home-section" style={{ paddingTop: 0 }}>
      <div className="fx-home-section-inner max-w-[820px]">
        <Heading eyebrow="What's new" rgb="86,224,176" color="#56e0b0" title={release?.version ? `Version ${release.version}` : 'Latest release'} className="mb-8">
          {release?.date ? `Released ${release.date}.` : 'Release notes are published with every version.'}
        </Heading>
        {release?.notes && <div ref={body} className="max-h-72 overflow-y-auto rounded-2xl p-6 text-sm text-white/65 [&_h2]:text-white [&_h2]:font-bold [&_h3]:text-white [&_h3]:font-bold [&_h2]:mt-3 [&_h3]:mt-3 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5" style={cardStyle} tabIndex={0} />}
        <p className="text-center text-sm mt-5 mb-0">
          <Link to="/changelog" className="text-[#aeb4ff]">Full changelog</Link> · <Link to="/releases" className="text-[#aeb4ff]">All versions</Link>
        </p>
      </div>
    </section>
  )
}

/* ── Support and the closing call ─────────────────────── */
const HELP = [
  [Bug, 'Report a bug', 'Something fails or grades wrongly.', '/contact#bug'],
  [Lightbulb, 'Request a feature', 'A lab, topic or option you miss.', '/contact#feature'],
  [MessageSquare, 'Send feedback', 'What helped and what got in the way.', '/contact#feedback'],
  [LifeBuoy, 'Troubleshooting', 'First launch, sandbox, voices and updates.', '/contact#troubleshooting'],
]

function Support({ download }) {
  return (
    <>
      <section id="support" className="fx-home-section" style={{ paddingTop: 0 }}>
        <div className="fx-home-section-inner max-w-[1100px]">
          <Heading eyebrow="Support" rgb="73,181,255" color="#7cc6ff" title="Stuck, or found a problem?" className="mb-8">
            Messages open in your own email app or on the public issue tracker.
          </Heading>
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {HELP.map(([Icon, title, desc, to]) => (
              <Link key={title} to={to} className={`${card} no-underline hover:bg-white/5`} style={cardStyle}>
                <Icon size={22} className="text-[#7cc6ff] mb-3" />
                <h3 className="text-base font-bold text-white mb-1">{title}</h3>
                <p className="text-sm text-white/60 m-0">{desc}</p>
              </Link>
            ))}
          </div>
        </div>
      </section>
      <section className="fx-home-section" style={{ paddingTop: 0 }}>
        <div className="fx-home-section-inner max-w-[1100px]">
          <div className="fx-cta-strip">
            <div className="fx-cta-strip-glow" aria-hidden="true" />
            <div className="relative">
              <h2>Break something on purpose today</h2>
              <p>Free for macOS, Windows and Linux. No account.</p>
            </div>
            <a href={download.href} className="fx-btn-primary relative shrink-0">{download.label} <ArrowRight size={15} /></a>
          </div>
        </div>
      </section>
    </>
  )
}

/* ── Tutorials, about and help ────────────────────────── */
const ACADEMY = 'https://ai-learning-pink-five.vercel.app/index.html'
const card = 'flex flex-col rounded-2xl p-6'
const cardStyle = { background: 'rgba(255,255,255,.03)', border: '1px solid rgba(255,255,255,.08)' }

function Learn({ stats }) {
  return (
    <section id="learn" className="fx-home-section" style={{ paddingTop: 0 }}>
      <div className="fx-home-section-inner max-w-[1100px]">
        <Heading eyebrow="Tutorials" rgb="6,182,212" color="#22d3ee" title="Read before you fix" className="mb-10">
          Lessons with diagrams and copy-ready code, free in your browser and inside the app.
        </Heading>
        <div className="grid md:grid-cols-2 gap-4">
          <article className={card} style={cardStyle}>
            <h3 className="text-lg font-bold text-white mb-2">FixItLab tutorials</h3>
            <p className="text-sm text-white/60 leading-relaxed flex-1">
              {stats ? `${num(stats.tutorials)} lessons` : 'Lessons'} by technology and level, with search and progress saved in your browser.
            </p>
            <Link to="/tutorials" className="fx-btn-secondary self-start mt-4">Open the tutorials <ArrowRight size={15} /></Link>
          </article>
          <article className={card} style={cardStyle}>
            <h3 className="text-lg font-bold text-white mb-2">GPU Academy</h3>
            <p className="text-sm text-white/60 leading-relaxed flex-1">
              A separate website by Ponguluri Thirupathi about GPU infrastructure, NVIDIA and AMD side by side, with a live cluster simulator, courses and interview question banks.
            </p>
            <a href={ACADEMY} target="_blank" rel="noopener noreferrer" className="fx-btn-secondary self-start mt-4">
              Open GPU Academy<span className="sr-only"> (opens in a new tab)</span> <ArrowUpRight size={15} />
            </a>
          </article>
        </div>
      </div>
    </section>
  )
}

const QUESTIONS = [
  ['Is it free? Do I need an account?', 'It is free, with everything unlocked. There is no account, sign-up or login.'],
  ['Do I need an internet connection?', 'To download the app, updates and interview voices. Labs and tutorials ship inside it.'],
  ['Why does my system warn me on first launch?', 'The installers are not code-signed yet, so your system asks you to confirm the first launch once.'],
  ['Where is my data stored?', 'In your user folder on your own computer. Deleting that folder deletes it.'],
]

function AboutAndHelp() {
  return (
    <section id="help" className="fx-home-section" style={{ paddingTop: 0 }}>
      <div className="fx-home-section-inner max-w-[1100px] grid grid-cols-1 lg:grid-cols-2 gap-10">
        <div id="why">
          <h2 className="fx-home-title">About FixItLab</h2>
          <p className="fx-home-sub !mb-5">
            Reading about an outage is not the same as fixing one. FixItLab puts the ticket, the broken system and the check
            in one free app on your own computer, with no account and no telemetry.
          </p>
          <Link to="/about" className="fx-btn-secondary">More about us <ArrowRight size={15} /></Link>
          <ul className="flex flex-wrap gap-x-6 gap-y-2 list-none p-0 mt-8 mb-0 text-sm">
            {[['/contact', 'Support'], ['/privacy', 'Privacy'], ['/terms', 'Terms'], ['/acceptable-use', 'Acceptable use'], ['/changelog', 'Changelog']].map(([to, label]) => (
              <li key={to}><Link to={to} className="text-[#aeb4ff]">{label}</Link></li>
            ))}
          </ul>
        </div>
        <div>
          <h2 className="fx-home-title">Questions</h2>
          <div className="flex flex-col gap-3">
            {QUESTIONS.map(([q, a]) => (
              <details key={q} className="rounded-xl p-4" style={cardStyle}>
                <summary className="cursor-pointer font-semibold text-white">{q}</summary>
                <p className="text-sm text-white/60 leading-relaxed mt-2 mb-0">{a}</p>
              </details>
            ))}
          </div>
          <p className="text-sm mt-4 mb-0"><Link to="/faq" className="text-[#aeb4ff]">All questions in the FAQ</Link></p>
        </div>
      </div>
    </section>
  )
}

export default function Home() {
  const stats = useData('stats')
  const raw = useData('technologies')
  const paths = useData('paths')
  const system = useRelease()
  const technologies = (raw || []).map((t) => ({ ...catalogEntryForTech(t), ...t, scenario_count: t.count }))
  const download = primaryDownload(system)

  return (
    <Page>
      <Hero stats={stats} download={download} release={system.release} />
      <Marquee technologies={technologies} />
      <FourWays />
      <HowItWorks />
      <section id="get" className="fx-home-section">
        <div className="fx-home-section-inner max-w-[1100px]">
          <Heading eyebrow="Download" rgb="109,120,255" color="#aeb4ff" title="Download and start fixing" className="mb-10">
            Free installers for macOS, Windows and Linux. No account.
          </Heading>
          <DownloadCards platform={system.platform} release={system.release} />
          <FirstLaunch />
        </div>
      </section>
      <WhatsNew release={system.release} />
      <Onboarding />
      <ChallengeModes stats={stats} />
      <Technologies technologies={technologies} />
      <Interview />
      <VMware />
      <Datacenter />
      <Certifications paths={paths} />
      <Features />
      <Learn stats={stats} />
      <AboutAndHelp />
      <Support download={download} />
    </Page>
  )
}
