import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { CheckCircle2, Circle, Clock, FolderKanban, Lock, Play } from 'lucide-react'
import toast from 'react-hot-toast'
import { FixitPanel } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { projectApi } from '../../api/projects'
import PageBreadcrumbs from '../../components/PageBreadcrumbs'
import TaskCard from './TaskCard'

/** The task the learner should be on: the first unfinished one in the current stage. */
export function nextTask(tasks, stageId) {
  const open = tasks.filter((t) => t.user_status !== 'done')
  return open.find((t) => t.user_status === 'in_progress')
    || open.find((t) => !stageId || t.stage_id === stageId)
    || open[0] || null
}

export default function ProjectDetail() {
  const { slug } = useParams()
  const navigate = useNavigate()
  const [project, setProject] = useState(null)
  const [loading, setLoading] = useState(true)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState(null)
  const [openId, setOpenId] = useState(null)

  usePageTitle(
    project ? `${project.title} — Capstone Project` : 'Capstone Project',
    project?.description || 'Guided FixitLab capstone project.',
  )

  const load = useCallback(async ({ quiet = false } = {}) => {
    if (!quiet) setLoading(true)
    try {
      const data = await projectApi.get(slug)
      setProject(data)
      setError(null)
      setOpenId((current) => current ?? nextTask(data.tasks || [], data.current_stage_id)?.id ?? null)
    } catch (e) {
      if (!quiet) setError(e?.response?.status === 404 ? 'missing' : 'failed')
    } finally {
      if (!quiet) setLoading(false)
    }
  }, [slug])

  useEffect(() => { load() }, [load])

  const openLab = async (labScenarioId) => {
    const { labApi } = await import('../../api/labs')
    const session = await labApi.startLab(labScenarioId)
    navigate(`/lab/${session.id}`, {
      state: { techSlug: project.technology?.slug, projectSlug: project.slug },
    })
  }

  const startProject = async (stageId) => {
    if (!project?.id || starting) return
    setStarting(true)
    try {
      const started = await projectApi.start(project.id, stageId)
      if (started?.lab_scenario_id) await openLab(started.lab_scenario_id)
      else {
        toast.success('Project started. Work through the tasks below.')
        await load({ quiet: true })
      }
    } catch (e) {
      toast.error(e?.response?.status === 401 ? 'Your session has expired. Please log in again.'
        : e?.response?.data?.error || 'Could not open the project workspace. Please try again.')
      await load({ quiet: true })
    } finally {
      setStarting(false)
    }
  }

  const openCheckLab = async (lab) => {
    setStarting(true)
    try {
      await openLab(lab.id)
    } catch (e) {
      toast.error(e?.response?.data?.error || 'Could not open the lab for this task.')
    } finally {
      setStarting(false)
    }
  }

  const updateTask = async (task, patch) => {
    try {
      await projectApi.updateTask(project.id, task.id, patch)
    } catch (e) {
      toast.error(e?.response?.data?.message || e?.response?.data?.error || 'Could not save the task.')
      return false
    }
    await load({ quiet: true })
    return true
  }

  if (loading) {
    return <div className="max-w-3xl mx-auto px-4 py-16 text-surface-400 text-sm">Loading project…</div>
  }

  if (error || !project) {
    return (
      <div className="max-w-3xl mx-auto px-4 py-16">
        <h1 className="text-surface-300 text-base font-normal mb-4">
          {error === 'missing' ? 'Project not found.' : 'This project could not be loaded. Your progress is safe.'}
        </h1>
        <div className="flex gap-3">
          {error !== 'missing' && <button type="button" onClick={() => load()} className="btn-primary text-sm">Try again</button>}
          <Link to="/projects" className="btn-secondary text-sm">All projects</Link>
        </div>
      </div>
    )
  }

  const objectives = project.objectives || []
  const tasks = project.tasks || []
  const stages = project.stages || []
  const done = tasks.filter((t) => t.user_status === 'done').length
  const percent = tasks.length ? Math.round((done / tasks.length) * 100) : 0
  const currentStage = stages.find((s) => s.id === project.current_stage_id)
  const complete = project.user_progress?.status === 'completed'
  const doneIds = new Set(tasks.filter((t) => t.user_status === 'done').map((t) => t.id))
  const blockedBy = (task) => (task.depends_on && !doneIds.has(task.depends_on)
    ? tasks.find((t) => t.id === task.depends_on) : null)

  const taskList = (list) => (
    <ol className="space-y-2">
      {list.map((t) => (
        <TaskCard
          key={t.id}
          task={t}
          blockedBy={blockedBy(t)}
          open={openId === t.id}
          onToggle={() => setOpenId(openId === t.id ? null : t.id)}
          onUpdate={updateTask}
          onOpenLab={openCheckLab}
          busy={starting}
        />
      ))}
    </ol>
  )

  return (
    <div className="max-w-3xl mx-auto px-4 py-10">
      <PageBreadcrumbs
        className="mb-6"
        items={[
          { label: 'Home', to: '/' },
          { label: 'Projects', to: '/projects' },
          { label: project.title },
        ]}
      />

      <div className="flex items-start gap-4 mb-6">
        <div className="w-12 h-12 rounded-xl bg-surface-800/70 border border-surface-700 flex items-center justify-center text-accent-cyan shrink-0">
          <FolderKanban size={22} />
        </div>
        <div className="min-w-0">
          <p className="text-[11px] font-medium uppercase tracking-wider text-surface-500 mb-1">
            {project.technology?.name || 'Capstone'}
          </p>
          <h1 className="font-display text-2xl font-semibold text-white leading-tight">{project.title}</h1>
          <p className="text-sm text-surface-400 mt-2 flex flex-wrap items-center gap-3">
            <span className="capitalize">{project.difficulty}</span>
            <span className="inline-flex items-center gap-1"><Clock size={13} /> ~{project.estimated_hours || 4}h</span>
            {tasks.length > 0 && <span>{done} of {tasks.length} tasks done</span>}
            {complete && <span className="text-accent-green font-medium">Project completed</span>}
          </p>
        </div>
      </div>

      {tasks.length > 0 && (
        <div
          role="progressbar"
          aria-label="Project progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          className="h-2 rounded-full bg-surface-800 overflow-hidden mb-6"
        >
          <div className="h-full bg-accent-cyan rounded-full transition-all" style={{ width: `${percent}%` }} />
        </div>
      )}

      <FixitPanel className="p-5 mb-6">
        <p className="text-surface-300 leading-relaxed whitespace-pre-wrap">{project.description}</p>
        {objectives.length > 0 && (
          <ul className="mt-4 space-y-1.5">
            {objectives.map((obj) => (
              <li key={obj} className="text-sm text-surface-400 flex gap-2">
                <span className="text-accent-cyan">•</span>
                <span>{obj}</span>
              </li>
            ))}
          </ul>
        )}
        <div className="mt-5 flex flex-wrap gap-3">
          <button
            type="button"
            onClick={() => startProject()}
            disabled={starting}
            className="btn-primary text-sm inline-flex items-center gap-1.5"
          >
            <Play size={14} />
            {starting ? 'Starting…'
              : project.user_progress ? (currentStage ? `Resume: ${currentStage.title}` : 'Resume project')
                : (project.has_lab ? 'Start project lab' : 'Start project')}
          </button>
          {project.technology?.slug && (
            <Link to={`/technologies/${project.technology.slug}`} className="btn-secondary text-sm">
              View technology
            </Link>
          )}
        </div>
      </FixitPanel>

      {stages.length > 0 ? (
        <div className="space-y-4">
          {stages.map((stage, index) => {
            const list = tasks.filter((t) => t.stage_id === stage.id)
            const finished = list.length === 0 || list.every((t) => t.user_status === 'done')
            const locked = currentStage && stage.order > currentStage.order
            return (
              <FixitPanel key={stage.id} className="p-5">
                <div className="flex items-center justify-between gap-3 mb-2">
                  <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                    {locked ? <Lock size={14} className="text-surface-500" />
                      : finished ? <CheckCircle2 size={14} className="text-accent-green" />
                        : <Circle size={14} className="text-accent-cyan" />}
                    Stage {index + 1}: {stage.title}
                  </h2>
                  {!locked && stage.lab_scenario_id && (
                    <button type="button" onClick={() => startProject(stage.id)} disabled={starting} className="btn-secondary text-xs">
                      Open stage lab
                    </button>
                  )}
                </div>
                {stage.description && <p className="text-sm text-surface-400 mb-3 whitespace-pre-wrap">{stage.description}</p>}
                {locked ? <p className="text-xs text-surface-500">Finish the earlier stages to open this one.</p> : taskList(list)}
              </FixitPanel>
            )
          })}
          {tasks.some((t) => !t.stage_id) && <FixitPanel className="p-5">{taskList(tasks.filter((t) => !t.stage_id))}</FixitPanel>}
        </div>
      ) : tasks.length > 0 && (
        <FixitPanel className="p-5">
          <h2 className="text-sm font-semibold text-white mb-3">Tasks</h2>
          {taskList(tasks)}
        </FixitPanel>
      )}
    </div>
  )
}
