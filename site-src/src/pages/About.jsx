import {
  Terminal, Shield, Cloud, Target, Zap, ArrowRight, Heart, Code, Cpu, CheckCircle2, Ticket, Bot, Brain,
  Sparkles, Layers, GitBranch, BarChart3, Lock, Monitor, GraduationCap, Server, Users, Download, BookOpen, Laptop,
} from 'lucide-react'
import Page from '../components/Chrome'
import Panel from '../components/Panel'
import { useRevealOnScroll } from '../hooks/useRevealOnScroll'
import { Link, num, useData, useRelease, SUPPORT_EMAIL } from '../lib'

const milestones = [
  { year: '2025', title: 'Idea Born', desc: 'Concept for a hands-on troubleshooting platform started from real hiring pain points.', icon: Brain, color: 'text-accent-purple', bg: 'bg-accent-purple/10', border: 'border-accent-purple/20' },
  { year: '2025', title: 'MVP Launch', desc: 'First Docker-based scenarios went live with Nginx, Cron, and DNS challenges.', icon: Terminal, color: 'text-accent-cyan', bg: 'bg-accent-cyan/10', border: 'border-accent-cyan/20' },
  { year: '2026', title: 'Cloud Labs', desc: 'Added cloud and infrastructure scenarios for problems that need more than one server.', icon: Cloud, color: 'text-accent-blue', bg: 'bg-accent-blue/10', border: 'border-accent-blue/20' },
  { year: '2026', title: 'Jira & Interviews', desc: 'Incident tickets per scenario, simulated team replies, and AI interview coaching.', icon: Ticket, color: 'text-accent-green', bg: 'bg-accent-green/10', border: 'border-accent-green/20' },
  { year: '2026', title: 'Desktop Application', desc: 'The platform became a free app that runs entirely on your own computer: macOS, Windows and Linux, with no account.', icon: Laptop, color: 'text-accent-amber', bg: 'bg-accent-amber/10', border: 'border-accent-amber/20' },
]

const values = [
  { icon: Terminal, title: 'Learn by Doing', desc: 'We believe the best way to learn is by breaking things and fixing them — not only reading docs.', color: 'text-accent-cyan', bg: 'bg-accent-cyan/10' },
  { icon: Shield, title: 'Safe to Fail', desc: 'Labs are simulated or run in local containers. Break them as often as you like, then reset.', color: 'text-accent-green', bg: 'bg-accent-green/10' },
  { icon: Heart, title: 'Accessible', desc: 'Free, with everything unlocked from the first launch. No account and no sign-up.', color: 'text-accent-pink', bg: 'bg-accent-pink/10' },
  { icon: Lock, title: 'Private', desc: 'No telemetry. Your progress, notes and interview answers stay on your machine.', color: 'text-accent-blue', bg: 'bg-accent-blue/10' },
  { icon: Code, title: 'Works Offline', desc: 'Scenarios and tutorials ship inside the app, so practice does not depend on a connection.', color: 'text-accent-purple', bg: 'bg-accent-purple/10' },
  { icon: Zap, title: 'Instant Feedback', desc: 'Auto-validation checks your fix inside the lab. Know if you solved it immediately.', color: 'text-accent-amber', bg: 'bg-accent-amber/10' },
]

const colorMap = {
  blue: { bg: 'bg-accent-blue/10', text: 'text-accent-blue' },
  cyan: { bg: 'bg-accent-cyan/10', text: 'text-accent-cyan' },
  purple: { bg: 'bg-accent-purple/10', text: 'text-accent-purple' },
  green: { bg: 'bg-accent-green/10', text: 'text-accent-green' },
  amber: { bg: 'bg-accent-amber/10', text: 'text-accent-amber' },
}

const features = [
  { icon: Ticket, title: 'Jira Incident Workflow', color: 'blue', desc: 'Many scenarios open with a realistic support ticket — issue key, priority, and status timeline. Practise triage the way SRE and L1/L2 teams do.', bullets: ['A ticket panel inside the app with comments, activity history and status', 'The ticket moves through its workflow as you work the lab', 'A self-contained workspace: no Atlassian account and no connection to Atlassian'] },
  { icon: Bot, title: 'Simulated Teams & Customer', color: 'cyan', desc: 'Customer and team bots reply to your comments so you practise real incident communication.', bullets: ['Mention a team such as network or storage and wait for a reply', 'Ask the customer for details — they answer from the incident facts', 'Invalid status changes are refused, as in Jira'] },
  { icon: Brain, title: 'AI Interview Studio', color: 'purple', desc: 'Practice interview cycles with resume-aware questions across several rounds.', bullets: ['Technical, behavioural, system design and hands-on rounds', 'Spoken in English, Hindi or Telugu (from 0.1.5)', 'STAR scoring and post-round reports', 'Built-in engine works offline; optional local AI through Ollama'] },
  { icon: Monitor, title: 'Terminal & Consoles', color: 'green', desc: 'A lab terminal plus simulated product consoles, all on your laptop.', bullets: ['AWS, Azure, GCP and VMware vSphere style consoles with no cloud bill', 'A 3D datacenter to walk, plus bare metal and BMC practice', 'Docker containers for supported labs if Docker is running'] },
  { icon: BookOpen, title: 'Tutorials & Projects', color: 'amber', desc: 'Start from zero, then build something you can talk about.', bullets: ['Tutorials grouped by technology, readable offline', 'Guided projects and learning journeys', 'Certification practice tracks (not official exams)'] },
  { icon: BarChart3, title: 'Progress & Bookmarks', color: 'green', desc: 'Your dashboard shows what you have solved and what to try next.', bullets: ['Lab history, achievements and session replay', 'Bookmark scenarios for interview preparation', 'All of it stored locally, on your computer'] },
]

const whoItsFor = [
  { icon: GraduationCap, title: 'Students & career switchers', desc: 'Build muscle memory in a terminal instead of only watching videos.', color: 'text-accent-cyan', bg: 'bg-accent-cyan/10' },
  { icon: Target, title: 'Interview candidates', desc: 'Interview practice plus timed Fix / Do / Build labs and ticket-driven on-call prep.', color: 'text-accent-purple', bg: 'bg-accent-purple/10' },
  { icon: Server, title: 'DevOps & SRE engineers', desc: 'Drill broken Nginx, DNS, Kubernetes or cloud misconfigurations in minutes.', color: 'text-accent-green', bg: 'bg-accent-green/10' },
  { icon: Layers, title: 'Support engineers', desc: 'Practise investigating from a symptom and communicating on a ticket.', color: 'text-accent-amber', bg: 'bg-accent-amber/10' },
]

const reasons = [
  { title: 'Hands-on labs', desc: 'Break-fix scenarios in isolated environments — the same muscle memory you need on the job.' },
  { title: 'Visible progress', desc: 'Achievements, practice certificates and interview reports to review your growth.' },
  { title: 'Keeps improving', desc: 'The app checks for new content and new versions when you are online.' },
  { title: 'Free', desc: 'No subscriptions and no locked content.' },
  { title: 'Privacy first', desc: 'No account and no analytics. Delete the data folder and your data is gone.' },
  { title: 'Reachable support', desc: 'Technical problems go straight to the support mailbox or a GitHub issue.' },
]

const delay = (i) => `reveal reveal-delay-${(i % 5) + 1}`

function Heading({ icon: Icon, label, tone, title, children }) {
  return (
    <div className="text-center mb-14">
      {label && (
        <div className={`inline-flex items-center gap-2 px-4 py-1.5 rounded-full border text-sm mb-4 ${tone}`}>
          <Icon size={14} />{label}
        </div>
      )}
      <h2 className="text-3xl sm:text-4xl font-bold text-white mb-3">{title}</h2>
      {children && <p className="text-surface-400 max-w-2xl mx-auto leading-relaxed">{children}</p>}
    </div>
  )
}

export default function About() {
  const stats = useData('stats')
  const { release } = useRelease()
  useRevealOnScroll()

  return (
    <Page magnetic={false}>
      <section className="relative overflow-hidden py-20 sm:py-28 aurora-bg mesh-gradient">
        <div className="absolute inset-0 hero-grid opacity-50 pointer-events-none" />
        <div className="max-w-4xl mx-auto px-6 text-center relative animate-fade-in">
          <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-accent-purple/10 border border-accent-purple/20 text-accent-purple text-sm mb-8">
            <Heart size={14} /> Our Mission
          </div>
          <h1 className="text-4xl sm:text-5xl lg:text-7xl font-extrabold text-white leading-[1.05] mb-6 tracking-tight glow-text">
            Master Technology
            <span className="block text-transparent bg-clip-text bg-gradient-to-r from-accent-cyan via-accent-blue to-accent-purple">Through Practice</span>
          </h1>
          <p className="text-lg sm:text-xl text-surface-400 max-w-2xl mx-auto leading-relaxed mb-10">
            FixItLab was built by an engineer who was tired of theoretical learning. We believe the best way to master
            any technology is to actually use it — on real problems. This is the desktop application: the labs,
            tutorials and interview practice in one app that runs on your own computer.
          </p>
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <Link to="/download" className="btn-primary text-base px-8 py-3 inline-flex items-center justify-center gap-2 no-underline">
              Download free <ArrowRight size={16} />
            </Link>
            <Link to="/technologies" className="btn-secondary text-base px-8 py-3 inline-flex items-center justify-center gap-2 no-underline">
              Browse Challenges
            </Link>
          </div>
        </div>
      </section>

      <section className="border-y border-surface-800/50 bg-surface-900/40">
        <div className="max-w-5xl mx-auto px-6 py-12 grid grid-cols-2 md:grid-cols-4 gap-8 text-center">
          {[
            { value: num(stats?.scenarios), label: stats ? `Labs (${num(stats.scored)} auto-scored)` : 'Labs', icon: Target, color: 'text-accent-cyan' },
            { value: num(stats?.technologies), label: 'Technologies', icon: Cpu, color: 'text-accent-purple' },
            { value: num(stats?.tutorials), label: 'Tutorials', icon: BookOpen, color: 'text-accent-blue' },
            { value: num(release?.total), label: 'Installer downloads', icon: Download, color: 'text-accent-green' },
          ].map(({ value, label, icon: Icon, color }) => (
            <div key={label}>
              <div className="w-12 h-12 rounded-xl bg-surface-800 flex items-center justify-center mx-auto mb-3"><Icon size={22} className={color} /></div>
              <p className="text-3xl font-extrabold text-white mb-1">{value}</p>
              <p className="text-sm text-surface-400">{label}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="max-w-7xl mx-auto px-6 py-24">
        <Heading icon={Sparkles} label="Core Principles" tone="bg-accent-cyan/10 border-accent-cyan/20 text-accent-cyan" title="What We Believe">
          These principles guide every feature we build and every scenario we design.
        </Heading>
        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-5">
          {values.map(({ icon: Icon, title, desc, color, bg }, i) => (
            <Panel key={title} className={delay(i)}>
              <div className={`w-12 h-12 rounded-xl ${bg} flex items-center justify-center mb-4`}><Icon size={22} className={color} /></div>
              <h3 className="text-lg font-semibold text-white mb-2">{title}</h3>
              <p className="text-sm text-surface-400 leading-relaxed">{desc}</p>
            </Panel>
          ))}
        </div>
      </section>

      <section className="bg-surface-900/40 border-y border-surface-800/50">
        <div className="max-w-4xl mx-auto px-6 py-24">
          <Heading icon={GitBranch} label="Our Journey" tone="bg-accent-amber/10 border-accent-amber/20 text-accent-amber" title="From Idea to Platform" />
          <div className="relative">
            <div className="absolute left-[2.5rem] top-4 bottom-4 w-px bg-gradient-to-b from-accent-cyan/40 via-accent-purple/40 to-accent-amber/40 hidden md:block" />
            <div className="space-y-8">
              {milestones.map(({ year, title, desc, icon: Icon, color, bg, border }, i) => (
                <div key={title} className={`flex gap-5 items-start ${delay(i)}`}>
                  <div className="shrink-0 hidden md:flex flex-col items-center gap-1 w-20 pt-1">
                    <span className={`text-xs font-bold ${color} mb-1`}>{year}</span>
                    <div className={`w-9 h-9 rounded-xl ${bg} border ${border} flex items-center justify-center z-10`}><Icon size={16} className={color} /></div>
                  </div>
                  <Panel padding="p-5" className="flex-1">
                    <div className="flex items-center gap-2 mb-2 md:hidden"><Icon size={14} className={color} /><span className={`text-xs font-bold ${color}`}>{year}</span></div>
                    <h3 className="text-lg font-semibold text-white mb-1">{title}</h3>
                    <p className="text-sm text-surface-400 leading-relaxed">{desc}</p>
                  </Panel>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section id="team" className="max-w-7xl mx-auto px-6 py-24">
        <Heading icon={Users} label="The People" tone="bg-accent-green/10 border-accent-green/20 text-accent-green" title="The Founder" />
        <Panel padding="p-8" className={`text-center max-w-sm mx-auto ${delay(0)}`}>
          <div className="w-20 h-20 rounded-2xl bg-gradient-to-br from-accent-cyan/20 to-accent-blue/10 border border-accent-cyan/20 flex items-center justify-center mx-auto mb-5">
            <span className="text-2xl font-extrabold text-accent-cyan">TP</span>
          </div>
          <h3 className="text-base font-semibold text-white mb-1">Thirupathi P.</h3>
          <p className="text-xs text-accent-cyan font-semibold mb-3 uppercase tracking-wide">Founder &amp; Lead Engineer</p>
          <p className="text-sm text-surface-400 leading-relaxed">
            Full-stack engineer passionate about hands-on tech education. Built FixItLab to make real-world technology skills accessible to everyone.
          </p>
        </Panel>
      </section>

      <section className="bg-surface-900/40 border-y border-surface-800/50">
        <div className="max-w-7xl mx-auto px-6 py-24">
          <Heading icon={Sparkles} label="Full platform tour" tone="bg-accent-cyan/10 border-accent-cyan/20 text-accent-cyan" title="Everything FixItLab Offers">
            Beyond launching a terminal — FixItLab combines incident workflows, AI interview practice, tutorials and progress tracking.
          </Heading>
          <div className="grid lg:grid-cols-2 gap-5">
            {features.map(({ icon: Icon, title, desc, bullets, color }) => (
              <Panel key={title}>
                <div className={`w-12 h-12 rounded-xl ${colorMap[color].bg} flex items-center justify-center mb-4`}><Icon size={22} className={colorMap[color].text} /></div>
                <h3 className="text-lg font-semibold text-white mb-2">{title}</h3>
                <p className="text-sm text-surface-400 leading-relaxed mb-4">{desc}</p>
                <ul className="space-y-2">
                  {bullets.map((b) => (
                    <li key={b} className="flex gap-2.5 text-sm text-surface-300">
                      <CheckCircle2 size={14} className={`${colorMap[color].text} shrink-0 mt-0.5`} /><span>{b}</span>
                    </li>
                  ))}
                </ul>
              </Panel>
            ))}
          </div>
        </div>
      </section>

      <section className="max-w-7xl mx-auto px-6 py-24">
        <Heading title="Who Uses FixItLab?">From first terminal to on-call drills.</Heading>
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-5">
          {whoItsFor.map(({ icon: Icon, title, desc, color, bg }) => (
            <Panel key={title} className="text-center">
              <div className={`w-12 h-12 rounded-xl ${bg} flex items-center justify-center mx-auto mb-4`}><Icon size={22} className={color} /></div>
              <h3 className="text-sm font-semibold text-white mb-2">{title}</h3>
              <p className="text-xs text-surface-400 leading-relaxed">{desc}</p>
            </Panel>
          ))}
        </div>
      </section>

      <section className="bg-surface-900/40 border-y border-surface-800/50">
        <div className="max-w-5xl mx-auto px-6 py-24">
          <Heading title="Why engineers choose FixItLab">Structured practice you can keep on your own machine.</Heading>
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-5">
            {reasons.map(({ title, desc }) => (
              <Panel key={title} padding="p-5">
                <div className="w-2 h-2 rounded-full bg-accent-cyan mb-3" />
                <h3 className="text-sm font-semibold text-white mb-2">{title}</h3>
                <p className="text-xs text-surface-400 leading-relaxed">{desc}</p>
              </Panel>
            ))}
          </div>
        </div>
      </section>

      <section className="max-w-4xl mx-auto px-6 py-24 text-center">
        <Panel padding="p-8 sm:p-12">
          <h2 className="text-3xl sm:text-4xl font-extrabold text-white mb-4">Ready to start fixing?</h2>
          <p className="text-surface-400 mb-8 max-w-md mx-auto leading-relaxed">Download the app and solve your first incident. Free, no account.</p>
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <Link to="/download" className="btn-primary text-base px-10 py-3.5 inline-flex items-center justify-center gap-2 no-underline">Download free <ArrowRight size={18} /></Link>
            <Link to="/contact" className="btn-secondary text-base px-10 py-3.5 inline-flex items-center justify-center gap-2 no-underline">Contact us</Link>
          </div>
          <p className="text-xs text-surface-500 mt-6 break-all">Technical support: <a className="text-accent-cyan" href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a></p>
        </Panel>
      </section>
    </Page>
  )
}
