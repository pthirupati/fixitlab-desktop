import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, Layers, Target, BookOpen, Award, Route, FolderKanban, Mic2, Play } from 'lucide-react'
import { labApi } from '../api/labs'
import { scenarioApi } from '../api/scenarios'
import { tutorialApi } from '../api/tutorials'
import { certApi } from '../api/certifications'
import { journeyApi } from '../api/journeys'
import { jiraApi } from '../api/jira'
import NextLabCard from '../desktop/NextLabCard'
import { projectApi } from '../api/projects'
import { interviewsApi } from '../api/interviews'
import { useAuthStore } from '../store/authStore'
import { greetingName } from '../utils/constants'
import { LEVELS, loadLearnerPrefs } from '../desktop/learnerProfile'
import { HomeHero, TechMarquee } from '../desktop/home/HomeHero'
import HomeSections from '../desktop/home/HomeSections'
import GpuAcademyCard from '../desktop/GpuAcademyCard'
import { listLocalContinue } from '../utils/tutorialProgress'
import { usePageTitle } from '../hooks/usePageTitle'

const asList = (data, key) => (Array.isArray(data) ? data : (data?.[key] ?? []))

const SECTIONS = [
  { key: 'technologies', to: '/technologies', label: 'Technologies', icon: Layers, unit: 'technologies',
    load: () => scenarioApi.getTechnologies().then((d) => asList(d, 'technologies').filter((t) => !t.coming_soon).length) },
  { key: 'scenarios', to: '/scenarios', label: 'Scenarios', icon: Target, unit: 'hands-on labs',
    load: () => scenarioApi.getScenarios({ scoring: 'all' }).then((d) => d?.count) },
  { key: 'tutorials', to: '/tutorials', label: 'Tutorials', icon: BookOpen, unit: 'tutorials',
    load: () => tutorialApi.list().then((d) => d.tutorials.length) },
  { key: 'certifications', to: '/certifications', label: 'Certifications', icon: Award, unit: 'tracks',
    load: () => certApi.list().then((d) => asList(d, 'tracks').length) },
  { key: 'journeys', to: '/journeys', label: 'Journeys', icon: Route, unit: 'guided paths',
    load: () => journeyApi.list().then((d) => d.length) },
  { key: 'projects', to: '/projects', label: 'Projects', icon: FolderKanban, unit: 'projects',
    load: () => projectApi.list().then((d) => asList(d, 'projects').length) },
  { key: 'interviews', to: '/interviews', label: 'Interviews', icon: Mic2, unit: 'of your interviews',
    load: () => interviewsApi.listCampaigns().then((d) => asList(d, 'campaigns').length) },
]

/** A few unsolved labs per chosen technology, at the learner's level where possible. */
async function recommendFor(prefs, technologies) {
  const difficulty = LEVELS.find((l) => l.value === prefs.experience)?.difficulty
  const picked = prefs.interests
    .map((slug) => technologies.find((t) => t.slug === slug))
    .filter(Boolean)
    .slice(0, 4)
  const results = await Promise.allSettled(picked.map(async (tech) => {
    const filters = { technology_slug: tech.slug, completed: '0' }
    let data = await scenarioApi.getScenarios({ ...filters, difficulty })
    if (difficulty && !data?.results?.length) data = await scenarioApi.getScenarios(filters)
    return (data?.results ?? []).slice(0, picked.length > 2 ? 2 : 3)
      .map((s) => ({ slug: s.slug, title: s.title, difficulty: s.difficulty, technology: tech.name }))
  }))
  if (results.length && results.every((r) => r.status === 'rejected')) throw new Error('recommendations failed')
  return results.flatMap((r) => r.value ?? [])
}

function ItemLink({ to, title, detail }) {
  return (
    <li>
      <Link to={to} className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3 hover:border-accent-cyan/40 transition-colors">
        <Play size={14} className="text-accent-cyan shrink-0" aria-hidden="true" />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold text-white truncate">{title}</span>
          <span className="block text-xs text-surface-500 truncate">{detail}</span>
        </span>
        <ArrowRight size={14} className="text-surface-500 shrink-0" aria-hidden="true" />
      </Link>
    </li>
  )
}

/** What the learner was doing: paused and running labs, the lesson and the ticket left open, then the rest. */
async function loadContinue() {
  const [labs, progress, tutorials, journey, lessons, tickets] = await Promise.allSettled([
    labApi.getActiveLabs(), labApi.getProgress(), tutorialApi.getContinue(), journeyApi.getNext(),
    tutorialApi.lessons(), jiraApi.getUserTickets(),
  ])
  const running = asList(labs.value, 'results').filter((l) => l.status === 'RUNNING')
  const items = running.map((l) => ({
    to: `/lab/${l.id}`, title: l.scenario_detail?.title || 'Running lab', detail: l.paused ? 'Paused lab' : 'Lab is running',
  }))
  const lesson = (lessons.value ?? []).find((l) => !l.completed && l.steps_passed > 0)
  if (lesson) {
    items.push({ to: `/tutorials/learn/${lesson.slug}`, title: lesson.title, detail: `Next lesson: ${lesson.steps_passed} of ${lesson.steps_total} steps checked` })
  }
  const ticket = tickets.value?.data?.open_tickets?.[0]
  if (ticket) {
    items.push({ to: `/jira/${ticket.issue_key}`, title: `${ticket.issue_key}: ${ticket.scenario.title}`, detail: 'Open ticket' })
  }

  const seen = new Set(running.map((l) => l.scenario_detail?.slug))
  for (const a of progress.value?.recent_activity ?? []) {
    if (seen.size >= running.length + 3) break
    if (seen.has(a.scenario_slug)) continue
    seen.add(a.scenario_slug)
    items.push({ to: `/scenarios/${a.scenario_slug}`, title: a.scenario_title, detail: 'Recent lab' })
  }

  const saved = tutorials.value?.length ? tutorials.value : listLocalContinue()
  for (const t of saved.filter((i) => !i.completed && (i.progress_pct ?? 0) < 100).slice(0, 3)) {
    items.push({ to: `/tutorials/${t.tutorial_slug}`, title: t.tutorial_title || t.tutorial_slug, detail: 'Tutorial in progress' })
  }

  const next = journey.value
  if (next?.journey && next?.next_step) {
    items.push({ to: `/journeys/${next.journey.slug}`, title: next.journey.title, detail: 'Continue your journey' })
  }
  return { items, failed: [labs, progress, tutorials, journey, lessons, tickets].some((r) => r.status === 'rejected') }
}

export default function Home() {
  usePageTitle('Home', 'Your FixItLab home')
  const name = useAuthStore((s) => greetingName(s.user))
  const [counts, setCounts] = useState({})
  const [resume, setResume] = useState(null)
  const [recs, setRecs] = useState(null)
  const [techs, setTechs] = useState([])

  useEffect(() => {
    let active = true
    SECTIONS.forEach(({ key, load }) => {
      load()
        .then((n) => { if (active && Number.isFinite(n)) setCounts((c) => ({ ...c, [key]: n })) })
        .catch(() => { if (active) setCounts((c) => ({ ...c, [key]: null })) })
    })
    loadContinue().then((r) => { if (active) setResume(r) })
    scenarioApi.getTechnologies()
      .then((d) => { if (active) setTechs(asList(d, 'technologies').filter((t) => !t.coming_soon)) })
      .catch(() => {}) // the count tile already says when this failed

    ;(async () => {
      try {
        const prefs = await loadLearnerPrefs()
        let items
        if (prefs?.interests.length) {
          const data = await scenarioApi.getTechnologies()
          items = await recommendFor(prefs, asList(data, 'technologies'))
        } else {
          items = (await labApi.getProgress())?.recommended_scenarios ?? []
        }
        if (active) setRecs({ items: items.slice(0, 8), personalised: !!prefs?.interests.length })
      } catch {
        if (active) setRecs({ items: [], failed: true })
      }
    })()
    return () => { active = false }
  }, [])

  return (
    <div className="flex flex-col gap-6 w-full animate-fade-in">
      {(!resume || resume.failed || resume.items.length > 0) && (
        <section aria-labelledby="home-continue" className="glass-card p-5">
          <h2 id="home-continue" className="text-base font-bold text-white mt-0 mb-3">Continue where you were</h2>
          {!resume && <p className="text-sm text-surface-400 m-0">Loading…</p>}
          {resume?.failed && <p role="alert" className="text-sm text-amber-300">Some of your recent activity could not be loaded.</p>}
          <ul className="list-none p-0 m-0 space-y-2">
            {resume?.items.map((i) => <ItemLink key={i.to} {...i} />)}
          </ul>
        </section>
      )}

      <NextLabCard />

      <div className="fx-marketing-page home-showcase !min-h-0 rounded-2xl">
        <HomeHero name={name} counts={counts} resume={resume?.items[0]} />
        <TechMarquee technologies={techs} />
      </div>

      <nav aria-label="Explore" className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {SECTIONS.map(({ key, to, label, icon: Icon, unit }) => (
          <Link key={key} to={to} className="glass-card p-4 rounded-xl hover:border-accent-cyan/40 transition-colors">
            <Icon size={18} className="text-accent-cyan" aria-hidden="true" />
            <p className="text-sm font-semibold text-white mt-2 mb-0">{label}</p>
            <p className="text-xs text-surface-500 m-0" data-testid={`home-count-${key}`}>
              {counts[key] === undefined ? 'Loading…' : counts[key] === null ? 'Count unavailable' : `${counts[key]} ${unit}`}
            </p>
          </Link>
        ))}
      </nav>

      <div>
        <section aria-labelledby="home-recs" className="glass-card p-5">
          <h2 id="home-recs" className="text-base font-bold text-white mt-0 mb-3">Recommended for you</h2>
          {!recs && <p className="text-sm text-surface-400 m-0">Loading…</p>}
          {recs?.failed && <p role="alert" className="text-sm text-amber-300">Recommendations could not be loaded.</p>}
          {recs && !recs.failed && !recs.personalised && (
            <p className="text-sm text-surface-400">
              <Link to="/profile" className="text-accent-cyan">Choose your interests</Link> to tailor these suggestions.
            </p>
          )}
          {recs && !recs.failed && recs.items.length === 0 && (
            <p className="text-sm text-surface-400 m-0">No unsolved labs to suggest right now.</p>
          )}
          <ul className="list-none p-0 m-0 space-y-2">
            {recs?.items.map((s) => (
              <ItemLink key={s.slug} to={`/scenarios/${s.slug}`} title={s.title} detail={`${s.technology} · ${s.difficulty}`} />
            ))}
          </ul>
        </section>
      </div>

      <HomeSections />
      <GpuAcademyCard />

      <p className="text-xs text-surface-500 m-0">
        Something not working? <Link to="/support" className="text-accent-cyan">Contact support</Link>.
      </p>
    </div>
  )
}
