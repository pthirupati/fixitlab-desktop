import { useCallback, useEffect, useState } from 'react'
import { PageHeader } from '../../components/design'
import { desktopApi, errMsg } from '../api'

const key = (q) => `${q.kind}:${q.id}`

/** A short round from one bank, marked on this computer, with the score per exam objective. */
export default function QuestionPractice({ pack, onBack }) {
  const [objective, setObjective] = useState('')
  const [quiz, setQuiz] = useState(null)
  const [skills, setSkills] = useState([])
  const [answers, setAnswers] = useState({})
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')

  const start = useCallback((only) => {
    setQuiz(null)
    setResult(null)
    setAnswers({})
    setError('')
    desktopApi.questionQuiz(pack.id, { objective: only, size: 10 })
      .then((d) => { setQuiz(d.questions); setSkills(d.skills) })
      .catch((e) => setError(errMsg(e)))
  }, [pack.id])
  useEffect(() => { start('') }, [start])

  const pick = (q, index) => setAnswers((a) => {
    const chosen = a[key(q)] || []
    const next = !q.several ? [index] : chosen.includes(index) ? chosen.filter((i) => i !== index) : [...chosen, index]
    return { ...a, [key(q)]: next }
  })

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    try {
      const done = await desktopApi.gradeQuestions(pack.id,
        quiz.map((q) => ({ kind: q.kind, id: q.id, answer: answers[key(q)] ?? (q.kind === 'choice' ? [] : '') })))
      setResult(done)
      setSkills(done.skills)
    } catch (err) {
      setError(errMsg(err))
    }
  }

  const marked = Object.fromEntries((result?.rows || []).map((r) => [key(r), r]))

  return (
    <div className="max-w-3xl mx-auto space-y-5">
      <button type="button" className="btn-secondary text-sm" onClick={onBack}>Back to question banks</button>
      <PageHeader title={pack.title} subtitle="Not a vendor exam. Marked on this computer." />
      {skills.length > 0 && (
        <table className="w-full text-sm">
          <caption className="text-left text-white font-semibold mb-1">Skill map (your latest answer to each question)</caption>
          <thead><tr className="text-surface-400 text-left"><th scope="col">Objective</th><th scope="col">Answered</th><th scope="col">Right</th><th scope="col"><span className="sr-only">Practise</span></th></tr></thead>
          <tbody>
            {skills.map((s) => (
              <tr key={s.objective} className="border-t border-white/10">
                <th scope="row" className="text-left font-normal text-surface-300">{s.objective}</th>
                <td>{s.answered} of {s.questions}</td>
                <td>{s.correct}</td>
                <td className="text-right">
                  <button type="button" className="text-accent-cyan hover:underline" aria-label={`Practise ${s.objective}`}
                    onClick={() => { setObjective(s.objective); start(s.objective) }}>Practise</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      {quiz === null && !error && <p className="text-surface-400">Loading…</p>}
      {quiz && (
        <form onSubmit={submit} className="space-y-4">
          {quiz.map((q, n) => (
            <fieldset key={key(q)} className="glass-card rounded-2xl p-4 space-y-2">
              <legend className="sr-only">Question {n + 1}</legend>
              {q.evidence && <pre className="text-xs whitespace-pre-wrap bg-black/30 rounded-lg p-3 m-0">{q.evidence}</pre>}
              <p className="text-white m-0">{n + 1}. {q.question}{q.several ? ' (choose all that apply)' : ''}</p>
              {q.kind === 'choice' ? q.options.map((option, i) => (
                <label key={option} className="flex gap-2 text-sm text-surface-300">
                  <input type={q.several ? 'checkbox' : 'radio'} name={key(q)} disabled={!!result}
                    checked={(answers[key(q)] || []).includes(i)} onChange={() => pick(q, i)} />
                  {option}
                </label>
              )) : (
                <input aria-label={`Answer to question ${n + 1}`} className="input-field text-sm" disabled={!!result} maxLength={300}
                  value={answers[key(q)] || ''} onChange={(e) => setAnswers((a) => ({ ...a, [key(q)]: e.target.value }))} />
              )}
              {marked[key(q)] && (
                <p className={`text-sm m-0 ${marked[key(q)].correct ? 'text-emerald-300' : 'text-amber-300'}`}>
                  {marked[key(q)].correct ? 'Right.' : `Not quite. Expected: ${marked[key(q)].expected.join('; ')}.`} {marked[key(q)].explanation}
                </p>
              )}
            </fieldset>
          ))}
          {result ? (
            <div className="flex gap-3 items-center">
              <p role="status" className="text-white m-0">You got {result.correct} of {result.total}.</p>
              <button type="button" className="btn-primary text-sm" onClick={() => start(objective)}>Another round</button>
              {objective && <button type="button" className="btn-secondary text-sm" onClick={() => { setObjective(''); start('') }}>All objectives</button>}
            </div>
          ) : <button type="submit" className="btn-primary text-sm">Check answers</button>}
        </form>
      )}
    </div>
  )
}
