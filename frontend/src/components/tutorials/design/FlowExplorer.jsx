import { useRef, useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { accentVars, techFor } from './techTheme'
import './tutorialDesign.css'

/** A step-through of one "what happens when" flow. Arrow keys move between steps. */
export default function FlowExplorer({ topic }) {
  const tech = techFor(topic)
  const [at, setAt] = useState(0)
  const buttons = useRef([])
  const step = Math.min(at, tech.steps.length - 1)
  const go = (next, focus) => {
    const n = Math.max(0, Math.min(tech.steps.length - 1, next))
    setAt(n)
    if (focus) buttons.current[n]?.focus()
  }
  const onKeyDown = (e) => {
    const move = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]
    if (!move) return
    e.preventDefault()
    go(step + move, true)
  }

  return (
    <section className="td-panel tech-scope" style={accentVars(topic)} aria-label={tech.flowTitle}>
      <h2 className="td-panel-title">{tech.flowTitle}</h2>
      <ol className="td-flow">
        {tech.steps.map(([name], i) => (
          <li key={name}>
            <button
              type="button"
              ref={(el) => { buttons.current[i] = el }}
              className={`td-flow-step ${i === step ? 'is-on' : ''} ${i < step ? 'is-done' : ''}`}
              aria-current={i === step ? 'step' : undefined}
              onClick={() => go(i)}
              onKeyDown={onKeyDown}
            >
              <span className="td-flow-num">{i + 1}</span>
              {name}
            </button>
          </li>
        ))}
      </ol>
      <div className="td-flow-say" aria-live="polite">
        <p><strong>{tech.steps[step][0]}.</strong> {tech.steps[step][1]}</p>
      </div>
      <div className="td-flow-nav">
        <button type="button" onClick={() => go(step - 1)} disabled={step === 0}><ChevronLeft size={14} aria-hidden="true" /> Back</button>
        <span>Step {step + 1} of {tech.steps.length}</span>
        <button type="button" onClick={() => go(step + 1)} disabled={step === tech.steps.length - 1}>Next <ChevronRight size={14} aria-hidden="true" /></button>
      </div>
    </section>
  )
}
