import { useEffect, useState, useRef, useCallback } from 'react'
import LoadFailed from '../../components/LoadFailed'
import { Link, useParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import {
  Award, ArrowLeft, CheckCircle2, Circle, ShieldCheck, Timer, ExternalLink,
} from 'lucide-react'
import MarketingPageShell from '../../components/MarketingPageShell'
import { FixitPanel } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { certApi } from '../../api/certifications'
import PageBreadcrumbs from '../../components/PageBreadcrumbs'
import { AttemptHistory, FlagButton, ReviewBeforeSubmit } from './ExamReview'

function ProgressBar({ percent, label }) {
  const p = Math.min(100, Math.max(0, Number(percent) || 0))
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={p}
      className="h-2 rounded-full bg-surface-800 overflow-hidden w-full">
      <div className="h-full bg-accent-cyan rounded-full transition-all" style={{ width: `${p}%` }} />
    </div>
  )
}

function fmt(seconds) {
  const s = Math.max(0, seconds | 0)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  return `${h > 0 ? `${h}:` : ''}${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`
}

export default function CertificationDetail() {
  const { slug } = useParams()

  const [detail, setDetail] = useState(null)
  const [loading, setLoading] = useState(true)
  const [exam, setExam] = useState(null)
  const [result, setResult] = useState(null)
  const [remaining, setRemaining] = useState(0)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [reviewing, setReviewing] = useState(false)
  const autoSubmitted = useRef(false)

  usePageTitle(detail ? `${detail.code} Certification Prep` : 'Certification Prep')

  const load = useCallback(() => {
    setLoading(true)
    setFailed(false)
    certApi
      .detail(slug)
      .then((data) => {
        setDetail(data)
        // The clock ran out while this page was closed; show what it was graded as.
        if (data?.last_result) setResult((current) => current || data.last_result)
      })
      .catch((e) => {
        setDetail(null)
        setFailed(e?.response?.status !== 404)
      })
      .finally(() => setLoading(false))
  }, [slug])

  useEffect(() => {
    load()
  }, [load])

  // Resume an in-progress attempt surfaced by the detail payload.
  useEffect(() => {
    if (detail?.active_attempt?.id && !exam && !result) {
      certApi.exam(detail.active_attempt.id).then(setExam).catch(() => {})
    }
  }, [detail, exam, result])

  // Countdown tick for an active exam.
  useEffect(() => {
    if (!exam) return undefined
    setRemaining(exam.seconds_remaining || 0)
    // Count wall-clock seconds, not ticks: a hidden window runs timers late.
    let last = Date.now()
    const id = setInterval(() => {
      const elapsed = Math.round((Date.now() - last) / 1000)
      if (elapsed < 1) return
      last += elapsed * 1000
      setRemaining((r) => Math.max(0, r - elapsed))
    }, 1000)
    return () => clearInterval(id)
  }, [exam])

  const submitExam = useCallback(
    async (auto = false) => {
      if (!exam) return
      setBusy(true)
      try {
        const data = await certApi.submitExam(exam.id)
        setResult(data)
        setExam(null)
        load()
        if (data.passed) toast.success(`Passed with ${data.score}% — certificate issued!`)
        else if (auto) toast(`Time's up — scored ${data.score}% (need ${data.passing_score}%).`)
        else toast(`Scored ${data.score}% (need ${data.passing_score}%).`)
      } catch (err) {
        toast.error(err?.response?.data?.error || 'Could not submit the exam.')
      } finally {
        setBusy(false)
      }
    },
    [exam, load],
  )

  // Auto-submit when the exam's real expiry elapses. Driven off the actual
  // seconds_remaining via a setTimeout (always async/post-commit) rather than the
  // ticking `remaining` state — the old `remaining === 0` guard fired on the very
  // first commit after the exam was set (before the display timer had applied the
  // real duration), which instantly auto-submitted a fresh exam as "Time's up 0%".
  useEffect(() => {
    if (!exam) return undefined
    const secs = Math.max(0, exam.seconds_remaining || 0)
    const expire = setTimeout(() => {
      if (!autoSubmitted.current) {
        autoSubmitted.current = true
        submitExam(true)
      }
    }, secs * 1000)
    return () => clearTimeout(expire)
  }, [exam, submitExam])

  // Read the solved state again, so the review screen is not the one from when the exam began.
  const openReview = async () => {
    setBusy(true)
    try {
      setExam(await certApi.exam(exam.id))
    } catch {
      toast.error('Could not refresh the exam; showing the last known state.')
    } finally {
      setBusy(false)
      setReviewing(true)
    }
  }

  const toggleFlag = async (lab) => {
    try {
      const { flagged } = await certApi.flagExamLab(exam.id, lab.slug, !lab.flagged)
      setExam((e) => e && { ...e, scenarios: e.scenarios.map((s) => ({ ...s, flagged: flagged.includes(s.slug) })) })
    } catch {
      toast.error('Could not flag that lab.')
    }
  }

  const startExam = async () => {
    setBusy(true)
    try {
      autoSubmitted.current = false
      setReviewing(false)
      const data = await certApi.startExam(slug)
      setExam(data)
      setResult(null)
      // Fullscreen prompt (C5 proctoring) — request only; never block if denied.
      try {
        if (!document.fullscreenElement && document.documentElement?.requestFullscreen) {
          await document.documentElement.requestFullscreen()
          certApi.recordProctoring(data.id, 'fullscreen_entered').catch(() => {})
        }
      } catch {
        certApi.recordProctoring(data.id, 'fullscreen_denied').catch(() => {})
      }
      if (data.resumed) toast('Resumed your in-progress exam.')
      else toast.success('Timed exam started — complete the labs before time runs out.')
    } catch (err) {
      toast.error(err?.response?.data?.error || 'Could not start the exam.')
    } finally {
      setBusy(false)
    }
  }

  // Proctoring: tab-switch / paste signals (report-only; never blocks grading).
  useEffect(() => {
    if (!exam?.id) return undefined
    let t = null
    const onVis = () => {
      clearTimeout(t)
      t = setTimeout(() => {
        if (document.hidden) {
          certApi.recordProctoring(exam.id, 'tab_switch').catch(() => {})
        }
      }, 400)
    }
    const onPaste = () => {
      certApi.recordProctoring(exam.id, 'paste', { source: 'page' }).catch(() => {})
    }
    document.addEventListener('visibilitychange', onVis)
    document.addEventListener('paste', onPaste, true)
    return () => {
      clearTimeout(t)
      document.removeEventListener('visibilitychange', onVis)
      document.removeEventListener('paste', onPaste, true)
    }
  }, [exam?.id])

  if (loading) {
    return (
      <>
        <MarketingPageShell title="Loading…">
          <div className="space-y-4">
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="fx-panel h-20 animate-pulse bg-surface-900/40" />
            ))}
          </div>
        </MarketingPageShell>
      </>
    )
  }

  if (!detail && failed) {
    return (
      <MarketingPageShell title="Certification">
        <LoadFailed what="This certification track" onRetry={load} />
      </MarketingPageShell>
    )
  }

  if (!detail) {
    return (
      <>
        <MarketingPageShell title="Track not found">
          <Link to="/certifications" className="btn-secondary text-sm inline-flex items-center gap-2">
            <ArrowLeft size={14} /> Back to certifications
          </Link>
        </MarketingPageShell>
      </>
    )
  }

  const earned = detail.earned_certificate

  return (
    <>
      <MarketingPageShell eyebrow={detail.vendor || 'Certification'} title={detail.name} subtitle={detail.description} breadcrumbs={(
          <PageBreadcrumbs
            className="mb-6"
            items={[
              { label: 'Home', to: '/' },
              { label: 'Certifications', to: '/certifications' },
              { label: detail.name },
            ]}
          />
      )}>
        {/* Unmistakable exam-in-progress banner so the learner always knows the
            timed exam is running and how much time is left. */}
        {exam && !earned && (
          <div className="sticky top-2 z-30 mb-6 rounded-xl border border-accent-amber/40 bg-accent-amber/10 backdrop-blur px-4 py-3 flex flex-wrap items-center justify-between gap-3 shadow-lg">
            <div className="flex items-center gap-2.5">
              <span className="relative flex h-2.5 w-2.5">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-accent-amber opacity-75" />
                <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-accent-amber" />
              </span>
              <span className="text-sm font-semibold text-white">Timed exam in progress</span>
              <span className="text-xs text-surface-300 hidden sm:inline">
                Complete the labs below before the timer reaches zero.
              </span>
            </div>
            <div className="flex items-center gap-3">
              <span className="inline-flex items-center gap-1.5 text-sm font-mono font-semibold text-accent-amber tabular-nums">
                <Timer size={15} /> {fmt(remaining)}
              </span>
              <button onClick={openReview} disabled={busy} className="btn-primary text-xs px-3 py-1.5 disabled:opacity-60">
                {busy ? 'Please wait…' : 'Review and submit'}
              </button>
            </div>
          </div>
        )}

        {/* Overall + exam control */}
        <FixitPanel className="mb-8" padding="p-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-4">
            <div>
              <h2 className="font-display font-semibold text-white text-lg flex items-center gap-2">
                <Award size={18} className="text-accent-amber" /> {detail.code} readiness
              </h2>
              <p className="text-sm text-surface-400">
                {detail.overall_percent}% of objective labs complete · pass mark {detail.passing_score}% ·
                {' '}{detail.exam_duration_minutes} min exam
              </p>
            </div>
            <div className="shrink-0">
              {earned ? (
                <span className="inline-flex items-center gap-2 text-sm text-accent-green">
                  <ShieldCheck size={16} /> Practice track completed
                  <Link to={`/certificate/track/${earned.certificate_id}`} className="underline">View certificate</Link>
                </span>
              ) : exam ? (
                <span className="inline-flex items-center gap-2 text-sm text-accent-amber font-medium">
                  <Timer size={16} /> {fmt(remaining)} remaining
                </span>
              ) : (
                <button onClick={startExam} disabled={busy} className="btn-primary text-sm disabled:opacity-60">
                  {busy ? 'Starting…' : 'Start timed practice exam'}
                </button>
              )}
            </div>
          </div>
          <ProgressBar percent={detail.overall_percent} label={`${detail.code} readiness`} />
        </FixitPanel>

        {exam && reviewing && (
          <ReviewBeforeSubmit scenarios={exam.scenarios} busy={busy} onSubmit={() => submitExam(false)} onBack={() => setReviewing(false)} />
        )}

        {/* Active exam panel */}
        {exam ? (
          <FixitPanel className="mb-8 border-accent-amber/30" padding="p-6">
            <div className="flex items-center justify-between gap-4 mb-4">
              <h3 className="font-display font-semibold text-white">Timed exam in progress</h3>
              <button onClick={openReview} disabled={busy} className="btn-primary text-sm disabled:opacity-60">
                {busy ? 'Please wait…' : 'Review and submit'}
              </button>
            </div>
            <p className="text-sm text-surface-400 mb-4">
              Open each lab below and complete it; the clock stays on screen inside the lab. When you finish (or time runs out) the exam is
              graded on the labs you completed during this window. Hints and solutions are off for these labs until then. Tab switches and paste events are noted on
              your result (report-only — they do not block submission).
            </p>
            <ul className="space-y-2">
              {exam.scenarios.map((s) => (
                <li key={s.slug} className="flex items-center gap-2">
                  <FlagButton flagged={!!s.flagged} title={s.title} onToggle={() => toggleFlag(s)} />
                  <Link
                    to={`/scenarios/${s.slug}`}
                    className="flex-1 flex items-center justify-between gap-3 px-3 py-2 rounded-lg bg-surface-900 border border-surface-800 hover:border-accent-cyan/40 text-sm"
                  >
                    <span className="text-surface-200">{s.title}</span>
                    <span className="text-accent-cyan inline-flex items-center gap-1 text-xs">
                      Open <ExternalLink size={12} />
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </FixitPanel>
        ) : null}

        {/* Last result */}
        {result ? (
          <FixitPanel
            className={`mb-8 ${result.passed ? 'border-accent-green/30' : 'border-accent-red/30'}`}
            padding="p-6"
          >
            <h3 className="font-display font-semibold text-white mb-1">
              {result.passed ? 'Passed 🎉' : result.expired ? 'Time expired' : 'Not yet'}
            </h3>
            <p className="text-sm text-surface-400">
              You scored {result.score}% (pass mark {result.passing_score}%).
              {result.certificate
                ? ` Certificate ${result.certificate.certificate_id} issued.`
                : ' Complete more objective labs and try again.'}
            </p>
          </FixitPanel>
        ) : null}

        <AttemptHistory slug={slug} refreshKey={result} />

        {/* Certification scenarios — a distinct, certification-scoped group.
            Every lab below is flagged is_certification by the API; the same lab
            may also live under its normal technology, but here it is presented
            as part of this track's certification path, grouped by objective. */}
        <div className="flex items-center gap-2 mb-3 mt-2">
          <Award size={15} className="text-accent-amber" />
          <h2 className="font-display font-semibold text-white text-sm uppercase tracking-wider">
            Certification scenarios
          </h2>
          <span className="text-xs text-surface-500">· grouped by exam objective</span>
        </div>
        <p className="text-xs text-surface-500 mb-3 leading-relaxed">
          The areas are FixItLab's own reading of a published exam outline, and the labs are its own. FixItLab is not affiliated with or
          endorsed by {detail.vendor || 'any exam provider'}; finishing these labs does not certify you and does not predict an exam result.
        </p>
        <div className="space-y-4">
          {detail.objectives.map((o) => (
            <FixitPanel key={o.code} padding="p-5">
              <div className="flex items-center justify-between gap-3 mb-2">
                <h3 className="font-display font-semibold text-white">{o.title}</h3>
                <span className="text-xs text-surface-400 shrink-0">
                  {o.completed_scenarios}/{o.total_scenarios} · {o.percent}%
                </span>
              </div>
              <ProgressBar percent={o.percent} label={o.title} />
              <ul className="mt-3 grid sm:grid-cols-2 gap-x-6 gap-y-1.5">
                {o.scenarios.map((s) => (
                  <li key={s.slug}>
                    <Link
                      to={`/scenarios/${s.slug}`}
                      className="flex items-center gap-2 text-sm text-surface-300 hover:text-accent-cyan py-0.5"
                    >
                      {s.completed ? (
                        <CheckCircle2 size={14} className="text-accent-green shrink-0" />
                      ) : (
                        <Circle size={14} className="text-surface-600 shrink-0" />
                      )}
                      <span className="truncate">{s.title}</span>
                    </Link>
                  </li>
                ))}
              </ul>
              {o.practice_sets?.length > 0 && (
                <p className="mt-3 text-xs text-surface-400 leading-relaxed">
                  Further practice, not counted in progress or the mock exam:{' '}
                  {o.practice_sets.map((set, i) => (
                    <span key={set.key}>
                      {i > 0 && ', '}
                      <Link to={`/scenarios?practice_set=${encodeURIComponent(set.key)}`} className="text-accent-cyan hover:underline">
                        {set.key.split(':')[1].replace(/-/g, ' ')} ({set.labs})
                      </Link>
                    </span>
                  ))}
                </p>
              )}
            </FixitPanel>
          ))}
        </div>
      </MarketingPageShell>
    </>
  )
}
