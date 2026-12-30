import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { insightsApi } from '../../api/insights'

/** One line on the dashboard while the weekly goal is not yet met. */
export default function GoalReminder() {
  const [message, setMessage] = useState('')
  useEffect(() => {
    let active = true
    insightsApi.goal().then((g) => { if (active) setMessage(g?.reminder || '') }).catch(() => {})
    return () => { active = false }
  }, [])
  if (!message) return null
  return (
    <p role="status" className="glass-card px-4 py-3 text-sm text-surface-300 m-0">
      {message} <Link to="/lab-history" className="text-accent-cyan underline">See your goal</Link>
    </p>
  )
}
