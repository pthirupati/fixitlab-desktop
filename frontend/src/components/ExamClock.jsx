import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import { certApi } from '../api/certifications'

function clock(seconds) {
  const s = Math.max(0, seconds | 0)
  const h = Math.floor(s / 3600)
  const m = String(Math.floor((s % 3600) / 60)).padStart(2, '0')
  return `${h > 0 ? `${h}:` : ''}${m}:${String(s % 60).padStart(2, '0')}`
}

/** What a screen reader hears: only at a few marks, not every second. */
export function announcement(seconds) {
  if (seconds <= 0) return 'Exam time is up'
  if (seconds <= 60) return 'Less than one minute left in the exam'
  if (seconds <= 300) return 'Less than five minutes left in the exam'
  if (seconds <= 900) return 'Less than fifteen minutes left in the exam'
  return ''
}

/** The exam countdown on the screen of a lab that belongs to a running exam. */
export default function ExamClock({ scenarioSlug }) {
  const [exam, setExam] = useState(null)
  const [left, setLeft] = useState(0)

  useEffect(() => {
    let cancelled = false
    setExam(null)
    if (!scenarioSlug) return undefined
    Promise.resolve(certApi.activeExam?.())
      .then((data) => {
        const found = data?.exams?.find((e) => e.scenarios?.some((s) => s.slug === scenarioSlug))
        if (!cancelled && found) {
          setLeft(found.seconds_remaining)
          setExam(found)
        }
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [scenarioSlug])

  useEffect(() => {
    if (!exam) return undefined
    const end = Date.now() + exam.seconds_remaining * 1000
    const id = setInterval(() => {
      const next = Math.max(0, Math.round((end - Date.now()) / 1000))
      setLeft(next)
      if (next > 0) return
      clearInterval(id)
      certApi.submitExam(exam.id)
        .then((r) => toast(`Exam time is up. Scored ${r.score}% (pass mark ${r.passing_score}%).`, { duration: 10000 }))
        .catch(() => toast('Exam time is up. Open the certification page to see the result.'))
    }, 1000)
    return () => clearInterval(id)
  }, [exam])

  if (!exam) return null
  return (
    <div className="fixed top-1 left-1/2 -translate-x-1/2 z-[96] flex items-center gap-2 rounded-full border border-accent-amber/50 bg-surface-950/95 px-3 py-1 text-xs text-accent-amber shadow-lg">
      <Link to={`/certifications/${exam.track_slug}`} className="font-semibold hover:underline">
        {left > 0 ? 'Exam' : 'Exam over'}
      </Link>
      <span role="timer" className="font-mono tabular-nums">{clock(left)}</span>
      <span className="sr-only" aria-live="assertive">{announcement(left)}</span>
    </div>
  )
}
