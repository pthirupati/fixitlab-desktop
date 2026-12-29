import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { BookOpen, Clock, ArrowRight, Layers, Terminal, Search, GraduationCap, ChevronDown, ChevronRight } from 'lucide-react'
import TechHero from '../../components/tutorials/design/TechHero'
import TechIcon from '../../components/tutorials/design/TechIcon'
import ArchitectureDiagram from '../../components/tutorials/design/ArchitectureDiagram'
import FlowExplorer from '../../components/tutorials/design/FlowExplorer'
import { accentVars, techFor } from '../../components/tutorials/design/techTheme'
import { FixitPanel } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { tutorialApi } from '../../api/tutorials'
import GpuAcademyCard from '../../desktop/GpuAcademyCard'
import { interestsFirst, useIsInterest } from '../../desktop/useInterests'

const DIFFICULTY_CLASS = {
  beginner: 'text-accent-green bg-accent-green/10 border-accent-green/20',
  intermediate: 'text-accent-amber bg-accent-amber/10 border-accent-amber/20',
  advanced: 'text-accent-red bg-accent-red/10 border-accent-red/20',
  expert: 'text-pink-400 bg-pink-500/10 border-pink-500/20',
  enterprise: 'text-accent-purple bg-accent-purple/10 border-accent-purple/20',
}

function TutorialCard({ t, pct }) {
  return (
    <Link
      to={`/tutorials/${t.slug}`}
      style={accentVars(t.topic)}
      className="tech-scope group tutorial-track-card p-5 flex flex-col hover:border-accent-cyan/40 transition-all hover:shadow-lg hover:shadow-accent-cyan/5"
    >
      <div className="flex items-center justify-between gap-2 mb-3">
        <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border capitalize ${DIFFICULTY_CLASS[t.difficulty] || DIFFICULTY_CLASS.beginner}`}>
          {t.difficulty}
        </span>
        {t.level_track && (
          <span className={`text-[10px] font-medium capitalize tutorial-level-${t.level_track}`}>{t.level_track}</span>
        )}
        <span className="text-[10px] text-surface-500 ml-auto">{t.section_count} sections</span>
      </div>
      <p className="text-[10px] font-bold uppercase tracking-wider text-accent-cyan mb-1">{t.topic}</p>
      <h3 className="font-display font-semibold text-white text-base leading-snug mb-2 group-hover:text-accent-cyan transition-colors">
        {t.title}
      </h3>
      <p className="text-sm text-surface-400 leading-relaxed flex-1 line-clamp-2">{t.summary}</p>
      <div className="mt-4 pt-3 border-t border-surface-800 flex items-center justify-between text-xs text-surface-500">
        <span className="flex items-center gap-1"><Clock size={12} /> {t.estimated_minutes} min</span>
        <span className="flex items-center gap-1 font-semibold text-accent-cyan">
          {pct >= 100 ? 'Review' : pct > 0 ? `Continue · ${pct}%` : 'Start'} <ArrowRight size={12} />
        </span>
      </div>
    </Link>
  )
}

function CourseTrack({ course, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <section className="tech-scope tutorial-track-card overflow-hidden tutorial-course-header" style={accentVars(course.topic)}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center gap-4 p-5 text-left hover:bg-surface-800/30 transition-colors"
      >
        <div className="w-11 h-11 rounded-xl bg-gradient-to-br from-accent-purple/25 to-accent-cyan/10 border border-accent-purple/25 flex items-center justify-center shrink-0">
          <span className="text-accent-cyan"><TechIcon topic={course.topic} /></span>
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-[10px] font-bold uppercase tracking-wider text-accent-purple mb-0.5">{course.topic}</p>
          <h2 className="font-display font-bold text-white text-lg">{course.course_title}</h2>
          <p className="text-xs text-surface-400 mt-0.5">
            {course.module_count} modules · {course.total_sections} sections · beginner → enterprise · full textbook + notes per module
          </p>
        </div>
        {open ? <ChevronDown size={18} className="text-surface-500 shrink-0" /> : <ChevronRight size={18} className="text-surface-500 shrink-0" />}
      </button>
      {open && (
        <div className="px-5 pb-5 pt-0 space-y-2 border-t border-surface-800/60">
          {course.modules.map((t, i) => (
            <Link
              key={t.slug}
              to={`/tutorials/${t.slug}`}
              className="group flex items-center gap-3 p-3 rounded-lg border border-surface-800/80 hover:border-accent-purple/30 hover:bg-surface-900/50 transition-colors"
            >
              <span className="shrink-0 w-8 h-8 rounded-lg bg-surface-800 border border-surface-700 flex items-center justify-center text-xs font-mono text-surface-400 group-hover:text-accent-purple">
                {String(i + 1).padStart(2, '0')}
              </span>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-white truncate group-hover:text-accent-cyan">{t.title}</p>
                <p className="text-[11px] text-surface-500 truncate">{t.summary}</p>
              </div>
              {t.level_track && (
                <span className={`hidden sm:inline text-[10px] px-2 py-0.5 rounded-full border border-surface-700 capitalize tutorial-level-${t.level_track}`}>{t.level_track}</span>
              )}
              <ArrowRight size={14} className="text-surface-600 group-hover:text-accent-cyan shrink-0" />
            </Link>
          ))}
        </div>
      )}
    </section>
  )
}

function TechnologyTrack({ track, defaultOpen, progress }) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <section className="tech-scope tutorial-track-card overflow-hidden tutorial-tech-header" style={accentVars(track.topic)}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center gap-4 p-5 text-left hover:bg-surface-800/30 transition-colors"
      >
        <div className="w-11 h-11 rounded-xl bg-gradient-to-br from-accent-cyan/20 to-accent-purple/10 border border-accent-cyan/20 flex items-center justify-center shrink-0">
          <span className="text-accent-cyan"><TechIcon topic={track.topic} /></span>
        </div>
        <div className="flex-1 min-w-0">
          <h2 className="font-display font-bold text-white text-lg">{track.topic}</h2>
          <p className="text-xs text-surface-400 mt-0.5">
            {track.tutorial_count} tutorials · {track.total_sections} topics · zero to hero learning path
          </p>
        </div>
        {open ? <ChevronDown size={18} className="text-surface-500 shrink-0" /> : <ChevronRight size={18} className="text-surface-500 shrink-0" />}
      </button>
      {open && (
        <div className="px-5 pb-5 pt-0 grid sm:grid-cols-2 lg:grid-cols-3 gap-4 border-t border-surface-800/60">
          {track.tutorials.map((t) => <TutorialCard key={t.slug} t={t} pct={progress[t.slug]?.pct || 0} />)}
        </div>
      )}
    </section>
  )
}

export default function Tutorials() {
  const [searchParams] = useSearchParams()
  const [curriculum, setCurriculum] = useState([])
  const [courses, setCourses] = useState([])
  const [topics, setTopics] = useState([])
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [progress, setProgress] = useState({})
  const [allTopics, setAllTopics] = useState(false)
  const topicParam = searchParams.get('topic') || ''
  const courseParam = searchParams.get('course') || ''
  const isInterest = useIsInterest()

  usePageTitle(
    'Free Tech Tutorials',
    'Original, hands-on tutorials on Linux, Git, Docker, Kubernetes, Python, and more — organized by technology with step-by-step topics from zero to hero.',
  )

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    Promise.all([
      tutorialApi.curriculum().catch(() => ({ curriculum: [] })),
      tutorialApi.list().catch(() => ({ topics: [] })),
    ])
      .then(([cur, list]) => {
        if (cancelled) return
        setCurriculum(cur?.curriculum || [])
        setCourses(cur?.courses || [])
        setTopics(list?.topics || [])
      })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [])

  // Read progress, newest first, for the resume strip and the card labels.
  useEffect(() => {
    let cancelled = false
    Promise.resolve()
      .then(() => tutorialApi.getProgress())
      .then((rows) => {
        if (cancelled) return
        setProgress(Object.fromEntries((rows || []).map((r) => [r.tutorial_slug, { pct: r.progress_pct, title: r.tutorial_title, topic: r.topic, done: r.completed }])))
      })
      .catch(() => {}) // the page works without it
    return () => { cancelled = true }
  }, [])

  const resume = Object.entries(progress).filter(([, p]) => !p.done).slice(0, 3)
  const counts = useMemo(() => Object.fromEntries(curriculum.map((c) => [c.topic, c.tutorial_count])), [curriculum])
  const tiles = interestsFirst(topics, (t) => isInterest(t))
  const totalTutorials = curriculum.reduce((n, c) => n + (c.tutorial_count || 0), 0)

  const filteredCourses = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q && !topicParam && !courseParam) return courses
    return courses
      .filter((course) => !courseParam || course.course_slug === courseParam)
      .map((course) => ({
        ...course,
        modules: course.modules.filter((t) => {
          if (topicParam && t.topic !== topicParam) return false
          if (q && !(`${t.title} ${t.summary} ${course.course_title} ${t.topic}`.toLowerCase().includes(q))) return false
          return true
        }),
      }))
      .filter((course) => course.modules.length > 0)
      .map((course) => ({
        ...course,
        module_count: course.modules.length,
        total_sections: course.modules.reduce((n, t) => n + (t.section_count || 0), 0),
      }))
  }, [courses, query, topicParam, courseParam])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q && !topicParam && !courseParam) return curriculum
    return curriculum
      .map((track) => ({
        ...track,
        tutorials: track.tutorials.filter((t) => {
          if (courseParam && t.course_slug !== courseParam) return false
          if (topicParam && t.topic !== topicParam) return false
          if (q && !(`${t.title} ${t.summary} ${t.topic}`.toLowerCase().includes(q))) return false
          return true
        }),
      }))
      .filter((track) => track.tutorials.length > 0)
      .map((track) => ({
        ...track,
        tutorial_count: track.tutorials.length,
        total_sections: track.tutorials.reduce((n, t) => n + (t.section_count || 0), 0),
      }))
  }, [curriculum, query, topicParam, courseParam])

  return (
    <>
      <div className="tutorial-page max-w-7xl mx-auto px-4 sm:px-6 py-8">
        <div className="mb-6">
          <TechHero
            topic={topicParam || 'Linux'}
            eyebrow={topicParam || 'Learn by doing'}
            title={topicParam ? `${topicParam} tutorials` : 'Technology Tutorials'}
            summary={topicParam
              ? techFor(topicParam).tagline
              : 'Learning paths for every technology: see how it fits together, read, practise on a lab machine, then prove it.'}
          >
            {!loading && totalTutorials > 0 && (
              <div className="td-stats">
                <div className="td-stat"><b>{topicParam ? counts[topicParam] || 0 : totalTutorials}</b>tutorials</div>
                {!topicParam && <div className="td-stat"><b>{topics.length}</b>technologies</div>}
                <div className="td-stat"><b>{resume.length}</b>in progress</div>
              </div>
            )}
          </TechHero>
        </div>

        {topicParam && (
          <div className="td-overview mb-6">
            <ArchitectureDiagram topic={topicParam} />
            <FlowExplorer key={topicParam} topic={topicParam} />
          </div>
        )}

        {resume.length > 0 && (
          <section className="mb-6" aria-label="Continue where you left off">
            <h2 className="text-sm font-semibold text-surface-200 mb-2">Continue where you left off</h2>
            <ul className="td-tiles">
              {resume.map(([slug, p]) => (
                <li key={slug} className="tech-scope" style={accentVars(p.topic)}>
                  <Link to={`/tutorials/${slug}`} className="td-tile">
                    <span className="td-chip-icon"><TechIcon topic={p.topic} size={16} /></span>
                    <span className="min-w-0">
                      <span className="td-tile-name truncate">{p.title}</span>
                      <span className="td-tile-meta">{p.pct}% read</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="mb-8 flex flex-col gap-3">
          <div className="relative w-full sm:max-w-xs">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-surface-500" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search tutorials…" aria-label="Search tutorials"
              className="w-full pl-9 pr-3 py-2 rounded-lg bg-surface-900 border border-surface-700 text-sm text-surface-100 placeholder:text-surface-500 focus:border-accent-cyan focus:outline-none focus:ring-2 focus:ring-accent-cyan/20"
            />
          </div>
          {topicParam && (
            <Link to="/tutorials" className="self-start px-3 py-1.5 rounded-full text-xs font-medium border border-surface-700 text-surface-300 hover:text-surface-100">
              All technologies
            </Link>
          )}
          {!topicParam && (
            <nav aria-label="Technologies">
              <ul className="td-tiles">
                {(allTopics ? tiles : tiles.slice(0, 18)).map((topic) => (
                  <li key={topic} className="tech-scope" style={accentVars(topic)}>
                    <Link to={`/tutorials?topic=${encodeURIComponent(topic)}`} className="td-tile">
                      <span className="td-chip-icon"><TechIcon topic={topic} size={16} /></span>
                      <span className="min-w-0">
                        <span className="td-tile-name">{topic}</span>
                        <span className="td-tile-meta">{counts[topic] || 0} tutorials</span>
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
              {tiles.length > 18 && (
                <button type="button" onClick={() => setAllTopics((v) => !v)} aria-expanded={allTopics} className="btn-secondary text-xs mt-3">
                  {allTopics ? 'Show fewer technologies' : `Show all ${tiles.length} technologies`}
                </button>
              )}
            </nav>
          )}
        </div>

        <FixitPanel className="mb-8 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4" padding="p-5">
          <div className="flex items-start gap-3">
            <Terminal size={20} className="text-accent-purple mt-0.5 shrink-0" />
            <div>
              <h2 className="font-display font-semibold text-white">Preparing for a certification?</h2>
              <p className="text-sm text-surface-400">Follow an objective-mapped track with hands-on labs and a timed practice exam.</p>
            </div>
          </div>
          <Link to="/certifications" className="btn-secondary text-sm shrink-0">Browse Certifications</Link>
        </FixitPanel>

        <FixitPanel className="mb-8 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4" padding="p-5">
          <div className="flex items-start gap-3">
            <GraduationCap size={20} className="text-accent-cyan mt-0.5 shrink-0" />
            <div>
              <h2 className="font-display font-semibold text-white">Interactive lessons</h2>
              <p className="text-sm text-surface-400">Read the idea, run the commands on a live machine beside the lesson, and have each task checked.</p>
            </div>
          </div>
          <Link to="/tutorials/learn" className="btn-primary text-sm shrink-0">Start learning</Link>
        </FixitPanel>

        <div className="mb-8"><GpuAcademyCard /></div>

        {isInterest.any && !loading && (
          <p className="text-xs text-surface-400 mb-3">Tutorials for your interests are listed first.</p>
        )}

        {loading ? (
          <div className="space-y-4">
            {Array.from({ length: 3 }).map((_, i) => (
              <div key={i} className="fx-panel h-32 animate-pulse bg-surface-900/40" />
            ))}
          </div>
        ) : filtered.length === 0 && filteredCourses.length === 0 ? (
          <div className="text-center py-16 text-surface-500">
            <BookOpen size={32} className="mx-auto mb-3 opacity-50" />
            <p>No tutorials match your search yet.</p>
          </div>
        ) : (
          <div className="space-y-5">
            {filteredCourses.length > 0 ? (
              <div className="space-y-4">
                <h2 className="text-sm font-semibold text-surface-300 flex items-center gap-2">
                  <Layers size={16} className="text-accent-purple" /> Course curriculum
                </h2>
                <p className="text-xs text-surface-500 -mt-2">
                  Expand a course to see every module in order — like TutorialsPoint or JavaPoint. Each module has 20 sections with diagrams, shell commands, code, and quizzes.
                </p>
                {interestsFirst(filteredCourses, (c) => isInterest(c.topic, c.course_slug)).map((course, i) => (
                  <CourseTrack key={course.course_slug} course={course} defaultOpen={Boolean(courseParam) || (i === 0 && !topicParam)} />
                ))}
              </div>
            ) : filtered.length > 0 ? (
              interestsFirst(filtered, (t) => isInterest(t.topic)).map((track, i) => (
                <TechnologyTrack key={track.topic} track={track} progress={progress} defaultOpen={!topicParam || topicParam === track.topic || i === 0} />
              ))
            ) : null}
          </div>
        )}
      </div>
    </>
  )
}
