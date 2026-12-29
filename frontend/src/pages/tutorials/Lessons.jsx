import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, ChevronLeft, Clock } from 'lucide-react'
import { usePageTitle } from '../../hooks/usePageTitle'
import { tutorialApi } from '../../api/tutorials'
import TechHero from '../../components/tutorials/design/TechHero'
import TechIcon from '../../components/tutorials/design/TechIcon'
import ProgressRing from '../../components/tutorials/design/ProgressRing'
import { accentVars } from '../../components/tutorials/design/techTheme'

const LEVELS = ['beginner', 'intermediate', 'advanced', 'production']

/** Index of the interactive lessons: one track per technology, in the order to take them. */
export default function Lessons() {
  const [lessons, setLessons] = useState(null)
  const [error, setError] = useState(false)
  usePageTitle('Interactive lessons', 'Learn on a live machine, with every task checked.')

  useEffect(() => {
    let cancelled = false
    tutorialApi.lessons()
      .then((rows) => { if (!cancelled) setLessons(rows) })
      .catch(() => { if (!cancelled) setError(true) })
    return () => { cancelled = true }
  }, [])

  const groups = []
  for (const lesson of lessons || []) {
    let group = groups.find((g) => g.tech === lesson.tech)
    if (!group) groups.push((group = { tech: lesson.tech, lessons: [] }))
    group.lessons.push(lesson)
  }
  // Array.sort is stable, so lessons of the same level keep the order the server sends them.
  for (const group of groups) group.lessons.sort((a, b) => LEVELS.indexOf(a.level) - LEVELS.indexOf(b.level))

  return (
    <div className="tutorial-page max-w-6xl mx-auto px-4 sm:px-6 py-10">
      <Link to="/tutorials" className="inline-flex items-center gap-1.5 text-sm text-surface-400 hover:text-accent-cyan mb-6">
        <ChevronLeft size={15} /> All tutorials
      </Link>
      <div className="mb-8">
        <TechHero
          topic="Linux"
          eyebrow="Learn by doing"
          title="Interactive lessons"
          summary="Each lesson has its own simulated machine. You type the commands, and the server checks your work on that machine."
          compact
        />
      </div>

      {error && <p role="alert" className="text-sm text-accent-red">Could not load the lessons. Try again.</p>}
      {!error && lessons === null && <p className="text-sm text-surface-400">Loading lessons…</p>}

      {groups.map((group) => (
        <section key={group.tech} className="tech-scope mb-8" style={accentVars(group.tech)}>
          <h2 className="font-display text-lg font-semibold text-white mb-3 flex items-center gap-2">
            <span className="td-chip-icon"><TechIcon topic={group.tech} size={16} /></span>
            {group.tech}
          </h2>
          <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label={`${group.tech} track`}>
            {group.lessons.map((lesson, index) => (
              <li key={lesson.slug}>
                <Link to={`/tutorials/learn/${lesson.slug}`} className="td-panel td-panel-link flex h-full items-start gap-3">
                  <ProgressRing pct={lesson.steps_total ? (lesson.steps_passed / lesson.steps_total) * 100 : 0} size={46} label="verified" />
                  <div className="min-w-0">
                    <h3 className="font-semibold text-white flex items-center gap-2">
                      {lesson.title}
                      {lesson.completed && <CheckCircle2 size={16} className="text-accent-green shrink-0" aria-label="Completed" />}
                    </h3>
                    <p className="text-sm text-surface-400 mt-1">{lesson.summary}</p>
                    <p className="text-xs text-surface-500 mt-2 flex flex-wrap items-center gap-3">
                      <span>Step {index + 1}</span>
                      <span className="capitalize">{lesson.level}</span>
                      <span className="inline-flex items-center gap-1"><Clock size={12} /> {lesson.minutes} min</span>
                      <span>{lesson.steps_passed} of {lesson.steps_total} steps verified</span>
                    </p>
                  </div>
                </Link>
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  )
}
