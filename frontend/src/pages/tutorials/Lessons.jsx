import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, ChevronLeft, Clock } from 'lucide-react'
import { FixitPanel } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { tutorialApi } from '../../api/tutorials'

/** Index of the interactive lessons, grouped by technology in the order the server sends them. */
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

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 py-10">
      <Link to="/tutorials" className="inline-flex items-center gap-1.5 text-sm text-surface-400 hover:text-accent-cyan mb-6">
        <ChevronLeft size={15} /> All tutorials
      </Link>
      <h1 className="font-display text-2xl font-bold text-white mb-2">Interactive lessons</h1>
      <p className="text-sm text-surface-400 mb-8">
        Each lesson has its own simulated machine. You type the commands, and the server checks your work on that machine.
      </p>

      {error && <p role="alert" className="text-sm text-accent-red">Could not load the lessons. Try again.</p>}
      {!error && lessons === null && <p className="text-sm text-surface-400">Loading lessons…</p>}

      {groups.map((group) => (
        <section key={group.tech} className="mb-8">
          <h2 className="font-display text-lg font-semibold text-white mb-3">{group.tech}</h2>
          <ul className="grid gap-3 sm:grid-cols-2">
            {group.lessons.map((lesson) => (
              <li key={lesson.slug}>
                <Link to={`/tutorials/learn/${lesson.slug}`} className="block h-full">
                  <FixitPanel className="h-full hover:border-accent-cyan/40" padding="p-4">
                    <h3 className="font-semibold text-white flex items-center gap-2">
                      {lesson.title}
                      {lesson.completed && <CheckCircle2 size={16} className="text-accent-green shrink-0" aria-label="Completed" />}
                    </h3>
                    <p className="text-sm text-surface-400 mt-1">{lesson.summary}</p>
                    <p className="text-xs text-surface-500 mt-2 flex items-center gap-3">
                      <span className="capitalize">{lesson.level}</span>
                      <span className="inline-flex items-center gap-1"><Clock size={12} /> {lesson.minutes} min</span>
                      <span>{lesson.steps_passed} of {lesson.steps_total} steps verified</span>
                    </p>
                  </FixitPanel>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}
