import { useEffect, useState } from 'react'
import { interviewsApi } from '../../api/interviews'

/** Answer scores per topic, oldest first, from finished interviews. */
export default function TopicTrend() {
  const [topics, setTopics] = useState([])
  useEffect(() => {
    let active = true
    Promise.resolve(interviewsApi.getTrend?.())
      .then((data) => { if (active) setTopics(data?.topics || []) })
      .catch(() => {})
    return () => { active = false }
  }, [])
  if (!topics.length) return null
  return (
    <section aria-label="Progress by topic" className="glass-card p-4 border border-surface-800">
      <h2 className="text-lg font-semibold text-white mt-0 mb-2">Progress by topic</h2>
      <ul className="list-none p-0 m-0 space-y-1.5">
        {topics.map((t) => (
          <li key={t.topic} className="flex flex-wrap justify-between gap-2 text-sm">
            <span className="text-surface-200 capitalize">{t.topic}</span>
            <span className="text-xs text-surface-400">
              {t.points.map((p) => p.score).join(' → ')}
              {t.points.length > 1 && ` (${t.change >= 0 ? '+' : ''}${t.change})`}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
