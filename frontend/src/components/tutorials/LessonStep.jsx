import { useState } from 'react'
import { CheckCircle2, Circle } from 'lucide-react'
import { FixitPanel } from '../design'

const CHECKED = ['run', 'task']

function Outputs({ outputs, later }) {
  if (!outputs?.length) {
    // Holds the line the summary will take, so nothing below moves when it arrives.
    return later ? <p className="text-xs text-surface-500 mt-3 mb-0">Expected output appears once this step is checked.</p> : null
  }
  return (
    <details className="mt-3">
      <summary className="text-xs text-surface-400 cursor-pointer">Expected output</summary>
      <pre className="mt-2 p-3 rounded-lg bg-surface-950 text-xs font-mono text-surface-300 whitespace-pre-wrap overflow-x-auto">
        {outputs.map((row) => `$ ${row.cmd}\n${row.output}`).join('\n')}
      </pre>
      <p className="text-2xs text-surface-500 mt-1">IDs and times on your machine can differ.</p>
    </details>
  )
}

function Quiz({ step, passed, onQuiz }) {
  const [choice, setChoice] = useState(null)
  const [result, setResult] = useState(null)
  const answer = result?.passed ? result : passed ? step : null

  const submit = async () => {
    const data = await onQuiz(step.id, choice)
    if (data) setResult(data)
  }

  return (
    <fieldset className="mt-2">
      <legend className="text-sm text-surface-200 mb-2">{step.question}</legend>
      {step.options.map((option, index) => (
        <label key={option} className="flex items-start gap-2 text-sm text-surface-300 mb-1">
          <input type="radio" name={step.id} checked={choice === index} onChange={() => { setChoice(index); setResult(null) }} className="mt-1" />
          <span>{option}{answer?.answer === index ? ' (correct)' : ''}</span>
        </label>
      ))}
      <button type="button" onClick={submit} disabled={choice === null || !!answer} className="btn-secondary text-xs mt-2 disabled:opacity-60">Answer</button>
      <div role="status" className="min-h-[5rem] mt-2 text-sm">
        {result && !result.passed && <p className="text-accent-amber m-0">Not quite. Try another answer.</p>}
        {answer?.explanation && <p className="text-surface-300 m-0">{answer.explanation}</p>}
      </div>
    </fieldset>
  )
}

/** One lesson step: what to do, the commands or hints, and the server's check. */
export default function LessonStep({ number, step, passed, onUse, onCheck, onQuiz }) {
  const [feedback, setFeedback] = useState(null)
  const [hints, setHints] = useState(0)
  const [checking, setChecking] = useState(false)

  const check = async () => {
    setChecking(true)
    const data = await onCheck(step.id)
    setFeedback(data || { passed: false, detail: 'Could not check. Try again.' })
    setChecking(false)
  }

  return (
    <li>
      <FixitPanel padding="p-4">
        <h3 className="font-semibold text-white flex items-center gap-2">
          {step.kind !== 'read' && (passed
            ? <CheckCircle2 size={16} className="text-accent-green shrink-0" aria-label="Verified" />
            : <Circle size={16} className="text-surface-500 shrink-0" aria-label="Not verified yet" />)}
          {number}. {step.title}
        </h3>
        {step.say && <p className="text-sm text-surface-300 mt-2">{step.say}</p>}

        {step.kind === 'run' && (
          <ul className="mt-3 space-y-1">
            {step.commands.map((command) => (
              <li key={command} className="flex items-center gap-2">
                <code className="flex-1 px-2 py-1 rounded bg-surface-950 text-xs font-mono text-surface-200 break-all">{command}</code>
                <button type="button" onClick={() => onUse(command)} className="text-xs text-accent-cyan hover:underline shrink-0" aria-label={`Put in terminal: ${command}`}>
                  Put in terminal
                </button>
              </li>
            ))}
          </ul>
        )}

        {step.kind === 'task' && step.hints?.length > 0 && (
          <div className="mt-3">
            {step.hints.slice(0, hints).map((hint) => <p key={hint} className="text-xs text-accent-amber mb-1">{hint}</p>)}
            {hints < step.hints.length && (
              <button type="button" onClick={() => setHints(hints + 1)} className="text-xs text-surface-400 hover:text-accent-cyan">Show a hint</button>
            )}
          </div>
        )}

        {step.how && <p className="text-xs text-surface-400 mt-3"><strong className="text-surface-300">How to read it:</strong> {step.how}</p>}
        {CHECKED.includes(step.kind) && (
          <div className="mt-3">
            <button type="button" onClick={check} disabled={checking} className="btn-secondary text-xs disabled:opacity-60">
              {checking ? 'Checking…' : 'Check my work'}
            </button>
            {/* The room for the answer is there before it: a check never moves a button. */}
            <p role="status" className={`min-h-[5rem] mt-2 mb-0 text-sm whitespace-pre-line break-words ${feedback?.passed ? 'text-accent-green' : 'text-accent-amber'}`}>
              {feedback?.detail}
            </p>
          </div>
        )}
        <Outputs outputs={step.outputs} later={step.kind === 'task'} />

        {step.kind === 'quiz' && <Quiz step={step} passed={passed} onQuiz={onQuiz} />}
      </FixitPanel>
    </li>
  )
}
