import { useCommandEditor } from '../../components/editor/useCommandEditor'
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ChevronLeft } from 'lucide-react'
import { FixitPanel } from '../../components/design'
import TutorialMermaid from '../../components/tutorials/TutorialMermaid'
import LessonStep from '../../components/tutorials/LessonStep'
import LessonTerminal from '../../components/tutorials/LessonTerminal'
import TechHero from '../../components/tutorials/design/TechHero'
import ProgressRing from '../../components/tutorials/design/ProgressRing'
import { accentVars } from '../../components/tutorials/design/techTheme'
import { usePageTitle } from '../../hooks/usePageTitle'
import { tutorialApi } from '../../api/tutorials'

/** Lesson prose marks commands with backticks. */
const code = (text) => String(text || '').split('`').map((part, i) => (i % 2 ? <code key={i} className="font-mono text-accent-cyan">{part}</code> : part))

function Table({ caption, head, rows }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-xs">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>{head.map((h) => <th key={h} scope="col" className="py-1 pr-3 text-surface-400 font-medium">{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((cells) => (
            <tr key={cells[0]} className="border-t border-surface-800 align-top">
              {cells.map((cell, i) => <td key={i} className="py-1.5 pr-3 text-surface-300">{cell}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** A lesson on the left, its live machine on the right. All grading happens on the server. */
export default function LessonPlayer() {
  const { slug } = useParams()
  // Remount per lesson so no terminal, hint or quiz state carries over to another one.
  return <Player key={slug} slug={slug} />
}

function Player({ slug }) {
  const [lesson, setLesson] = useState(null)
  const [missing, setMissing] = useState(false)
  const [steps, setSteps] = useState([])
  const [passed, setPassed] = useState([])
  const [terminal, setTerminal] = useState({ prompt: '', transcript: [] })
  const [busy, setBusy] = useState(false)
  const [draft, setDraft] = useState(null)
  const [error, setError] = useState('')

  const saveLessonFile = async (file, content, options) => tutorialApi.lessonEditor(slug, { action: 'write', content, ...options })
  saveLessonFile.endsSession = async () => {
    const res = await tutorialApi.lessonEditor(slug, { action: 'finish' })
    if (res?.transcript) setTerminal({ prompt: res.prompt, transcript: res.transcript.slice(-100) })
    return res
  }
  const editor = useCommandEditor({ save: saveLessonFile })

  usePageTitle(lesson?.title || 'Lesson', lesson?.summary || '')

  useEffect(() => {
    let cancelled = false
    tutorialApi.lesson(slug)
      .then((data) => {
        if (cancelled) return
        setLesson(data)
        setSteps(data.steps)
        setPassed(data.passed_steps)
        setTerminal(data.terminal)
      })
      .catch(() => { if (!cancelled) setMissing(true) })
    return () => { cancelled = true }
  }, [slug])

  const failed = (e) => setError(e?.response?.data?.error || 'The lesson server did not answer. Try again.')

  const run = async (command) => {
    setBusy(true)
    setError('')
    try {
      const res = await tutorialApi.lessonRun(slug, command)
      setTerminal((t) => ({
        prompt: res.prompt,
        transcript: [...t.transcript, { cmd: command, output: res.output, prompt: t.prompt }].slice(-100),
      }))
      if (res.editor) editor.open(res.editor)
      return true
    } catch (e) {
      failed(e)
      return false
    } finally {
      setBusy(false)
    }
  }

  const reset = async () => {
    setBusy(true)
    setError('')
    try {
      const res = await tutorialApi.lessonReset(slug)
      setTerminal(res.terminal)
    } catch (e) {
      failed(e)
    } finally {
      setBusy(false)
    }
  }

  const check = async (stepId) => {
    try {
      const res = await tutorialApi.lessonCheck(slug, stepId)
      if (res.passed) {
        setPassed(res.passed_steps)
        if (res.step) setSteps((all) => all.map((s) => (s.id === stepId ? res.step : s)))
      }
      return res
    } catch (e) {
      failed(e)
      return null
    }
  }

  const answerQuiz = async (stepId, choice) => {
    try {
      const res = await tutorialApi.lessonQuiz(slug, stepId, choice)
      setPassed(res.passed_steps)
      return res
    } catch (e) {
      failed(e)
      return null
    }
  }

  const back = (
    <Link to="/tutorials/learn" className="inline-flex items-center gap-1.5 text-sm text-surface-400 hover:text-accent-cyan mb-4">
      <ChevronLeft size={15} /> All lessons
    </Link>
  )

  if (missing) {
    return (
      <div className="max-w-xl mx-auto px-4 py-24 text-center">
        <h1 className="text-surface-400 text-base font-normal mb-4">Could not open this lesson.</h1>
        {back}
      </div>
    )
  }
  if (!lesson) return <p className="max-w-4xl mx-auto px-4 py-16 text-sm text-surface-400">Loading lesson…</p>

  const graded = steps.filter((s) => s.kind !== 'read').length
  const done = graded > 0 && passed.length >= graded

  return (
    <div className="tutorial-page tech-scope max-w-7xl mx-auto px-4 sm:px-6 py-8" style={accentVars(lesson.tech)}>
      {back}
      <div className="mb-6">
        <TechHero topic={lesson.tech} title={lesson.title} summary={lesson.summary} compact>
          <div className="td-actions">
            <ProgressRing pct={graded ? (passed.length / graded) * 100 : 0} label="of this lesson verified" />
            <p className="text-sm text-surface-300" role="status">
              {passed.length} of {graded} steps verified{done ? '. Lesson complete.' : ''}
            </p>
            {done && <Link to="/tutorials/learn" className="btn-primary text-sm">Choose the next lesson</Link>}
          </div>
        </TechHero>
      </div>

      <div className="grid gap-6 lg:grid-cols-2 items-start">
        <div className="space-y-4 min-w-0">
          <FixitPanel padding="p-4">
            <h2 className="font-semibold text-white mb-2">The idea</h2>
            <p className="text-sm text-surface-300">{code(lesson.plain.simple)}</p>
            <p className="text-sm text-surface-400 mt-2">{code(lesson.plain.analogy)}</p>
            <h2 className="font-semibold text-white mt-4 mb-2">Why it matters</h2>
            <p className="text-sm text-surface-300">{code(lesson.plain.why)}</p>
            <h2 className="font-semibold text-white mt-4 mb-2">Words used here</h2>
            <dl className="text-sm">
              {lesson.plain.words.map((w) => (
                <div key={w.term} className="mb-1">
                  <dt className="inline font-mono text-accent-cyan">{w.term}</dt>
                  <dd className="inline text-surface-300">: {w.meaning}</dd>
                </div>
              ))}
            </dl>
          </FixitPanel>

          <FixitPanel padding="p-4">
            <h2 className="font-semibold text-white mb-2">How the pieces fit</h2>
            <TutorialMermaid chart={lesson.diagram} topic={lesson.tech} />
            <Table caption="Parts" head={['Part', 'What it does', 'What breaks without it']} rows={lesson.parts.map((p) => [p.name, p.does, p.breaks])} />
          </FixitPanel>

          <ol className="space-y-4">
            {steps.map((step, index) => (
              <LessonStep
                key={step.id}
                number={index + 1}
                step={step}
                passed={passed.includes(step.id)}
                onUse={(command) => setDraft({ command })}
                onCheck={check}
                onQuiz={answerQuiz}
              />
            ))}
          </ol>

          <FixitPanel padding="p-4">
            <h2 className="font-semibold text-white mb-2">When it goes wrong</h2>
            <Table caption="Common failures" head={['Symptom', 'Check', 'Fix']} rows={lesson.failures.map((f) => [f.symptom, f.check, f.fix])} />
            <h2 className="font-semibold text-white mt-4 mb-2">On the job</h2>
            <p className="text-sm text-surface-300">{lesson.real_world}</p>
          </FixitPanel>
        </div>

        <div className="lg:sticky lg:top-4 min-w-0">
          {error && <p role="alert" className="text-sm text-accent-red mb-2">{error}</p>}
          {editor.overlay}
          <LessonTerminal
            prompt={terminal.prompt}
            transcript={terminal.transcript}
            busy={busy}
            draft={draft}
            onRun={run}
            onReset={reset}
          />
        </div>
      </div>
    </div>
  )
}
