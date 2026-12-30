import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import { Download, Target, Trash2 } from 'lucide-react'
import LoadFailed from '../../components/LoadFailed'
import { useConfirm } from '../../hooks/useConfirm'
import { insightsApi } from '../../api/insights'

function GoalForm({ goal, onSaved }) {
  const [weekly, setWeekly] = useState(String(goal.weekly_labs))
  const [remind, setRemind] = useState(goal.remind)
  const [busy, setBusy] = useState(false)

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      onSaved(await insightsApi.saveGoal(Number(weekly), remind))
      toast.success('Goal saved')
    } catch (err) {
      toast.error(err?.response?.data?.error || 'Could not save the goal')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="flex flex-wrap items-center gap-3 text-sm text-surface-300">
      <label className="flex items-center gap-2">
        Labs a week
        <input type="number" min="0" max="100" value={weekly} onChange={(e) => setWeekly(e.target.value)} className="input-field w-20 py-1" />
      </label>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={remind} onChange={(e) => setRemind(e.target.checked)} /> Remind me
      </label>
      <button type="submit" disabled={busy || weekly === ''} className="btn-secondary text-xs px-3 py-1.5 disabled:opacity-50">Save goal</button>
    </form>
  )
}

/** Review queue, weekly goal, skill map, report export and history clearing. */
export default function LearningInsights({ onHistoryCleared }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const { confirm, ConfirmPortal } = useConfirm()

  const load = useCallback(() => {
    setFailed(false)
    insightsApi.get().then(setData).catch(() => setFailed(true))
  }, [])
  useEffect(() => { load() }, [load])

  if (failed) return <LoadFailed what="your learning insights" onRetry={load} />
  if (!data?.goal) return null

  const exportReport = async () => {
    try {
      const url = URL.createObjectURL(await insightsApi.report())
      const a = document.createElement('a')
      a.href = url
      a.download = 'fixitlab-progress.csv'
      a.click()
      URL.revokeObjectURL(url)
    } catch {
      toast.error('Export failed')
    }
  }

  const clearHistory = async () => {
    const ok = await confirm({
      title: 'Clear lab history?',
      message: `This deletes ${data.history_count} finished lab sessions and their command logs. Solved labs and scores stay.`,
      confirmLabel: 'Clear history',
      danger: true,
    })
    if (!ok) return
    try {
      const { cleared } = await insightsApi.clearHistory()
      toast.success(`Cleared ${cleared} sessions`)
      load()
      onHistoryCleared?.()
    } catch {
      toast.error('Could not clear the history')
    }
  }

  const started = data.skill_map.filter((t) => t.solved > 0)

  return (
    <div className="space-y-4">
      <section aria-label="Weekly goal" className="glass-card p-5 space-y-3">
        <h2 className="text-base font-semibold text-white flex items-center gap-2 m-0"><Target size={16} /> Weekly goal</h2>
        <p className="text-sm text-surface-400 m-0">{data.goal.solved_this_week} solved this week. {data.goal.reminder}</p>
        <GoalForm goal={data.goal} onSaved={(goal) => setData((d) => ({ ...d, goal }))} />
      </section>

      <section aria-label="Due for review" className="glass-card p-5">
        <h2 className="text-base font-semibold text-white mt-0 mb-2">Due for review</h2>
        {data.review_queue.length === 0 ? (
          <p className="text-sm text-surface-500 m-0">Nothing is due. Solved labs come back here after a few days.</p>
        ) : (
          <ul className="list-none p-0 m-0 space-y-1">
            {data.review_queue.map((item) => (
              <li key={item.slug} className="flex justify-between gap-3 text-sm">
                <Link to={`/scenarios/${item.slug}`} className="text-surface-200 hover:text-accent-cyan truncate">{item.title}</Link>
                <span className="text-xs text-surface-500 shrink-0">{item.technology} · best {item.best_score}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-label="Skill map" className="glass-card p-5">
        <h2 className="text-base font-semibold text-white mt-0 mb-2">Skill map</h2>
        {started.length === 0 ? (
          <p className="text-sm text-surface-500 m-0">Solve a scored lab to start the map.</p>
        ) : (
          <ul className="list-none p-0 m-0 space-y-2">
            {started.map((t) => (
              <li key={t.slug} className="text-sm">
                <div className="flex justify-between text-surface-300"><span>{t.name}</span><span className="text-xs">{t.solved}/{t.total}</span></div>
                <div role="progressbar" aria-label={t.name} aria-valuemin={0} aria-valuemax={t.total} aria-valuenow={t.solved}
                  className="h-1.5 rounded-full bg-surface-800 overflow-hidden">
                  <div className="h-full bg-accent-cyan" style={{ width: `${(t.solved / Math.max(1, t.total)) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={exportReport} className="btn-secondary text-xs px-3 py-1.5 inline-flex items-center gap-1.5">
          <Download size={12} /> Export progress report (CSV)
        </button>
        <button type="button" onClick={clearHistory} disabled={!data.history_count}
          className="btn-secondary text-xs px-3 py-1.5 inline-flex items-center gap-1.5 disabled:opacity-50">
          <Trash2 size={12} /> Clear lab history
        </button>
      </div>
      <ConfirmPortal />
    </div>
  )
}
