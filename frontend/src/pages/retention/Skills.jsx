import { Link } from 'react-router-dom'
import { PageHeader } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'
import { retentionApi } from '../../api/retention'
import { RetentionNav, useLoaded } from './shared'

const VERDICTS = {
  can_do: ['You can do this', 'text-accent-green'],
  with_help: ['With retries or hints', 'text-accent-cyan'],
  guessing: ['Trial and error', 'text-accent-amber'],
  not_yet: ['Not yet', 'text-accent-red'],
  not_enough_data: ['Not enough data', 'text-surface-400'],
}
const OUTCOMES = {
  clean: 'passed first time, no hints',
  helped: 'passed with a retry or hints',
  guessed: 'passed after many checks',
  failed: 'not passed',
  unknown: 'passed (how it went was not recorded)',
}

function Skill({ skill }) {
  const [label, tone] = VERDICTS[skill.verdict]
  return (
    <section className="glass-card p-4 text-sm space-y-2" data-testid={`skill-${skill.id}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold text-surface-100">{skill.label}</h2>
        <span className={`text-xs font-semibold ${tone}`}>{label}</span>
      </div>
      <p className="text-surface-300">{skill.statement}</p>
      {skill.evidence.length > 0 && (
        <details>
          <summary className="cursor-pointer text-xs text-surface-400">Evidence ({skill.graded} graded)</summary>
          <ul className="mt-2 space-y-1">
            {skill.evidence.map((e) => (
              <li key={e.slug} className="text-xs text-surface-400">
                <Link to={`/scenarios/${e.slug}`} className="text-surface-200 hover:text-accent-cyan">{e.title}</Link>
                {' '}: {OUTCOMES[e.outcome]}
                {e.failed_checks > 0 && `, ${e.failed_checks} failed check${e.failed_checks === 1 ? '' : 's'}`}
                {e.hints > 0 && `, ${e.hints} hint${e.hints === 1 ? '' : 's'}`}
                {e.date && ` (${e.date})`}
                {e.failed_tasks.length > 0 && <span className="block pl-3">Still failing at one check: {e.failed_tasks.join('; ')}</span>}
              </li>
            ))}
          </ul>
        </details>
      )}
      {skill.next.length > 0 && (
        <p className="text-xs text-surface-400">
          Try next:{' '}
          {skill.next.map((lab, i) => (
            <span key={lab.slug}>{i > 0 && ', '}<Link to={`/scenarios/${lab.slug}`} className="text-accent-cyan">{lab.title}</Link></span>
          ))}
        </p>
      )}
    </section>
  )
}

export default function Skills() {
  usePageTitle('Skill map', 'What your graded labs show you can do')
  const [data, , body] = useLoaded(retentionApi.skills, 'Your skill map')
  return (
    <div className="space-y-4 animate-fade-in">
      <PageHeader eyebrow="Your progress" title="Skill map"
        subtitle="Built only from checks the app ran on your labs. It is practice in a modelled environment, not a certification." />
      <RetentionNav here="/skills" />
      {body}
      {data && (
        <>
          <p className="text-xs text-surface-400">
            {data.graded_labs} graded lab{data.graded_labs === 1 ? '' : 's'}. A skill is judged after {data.min_labs} graded labs.
          </p>
          {data.next_step && (
            <div className="glass-card p-4 text-sm border border-accent-cyan/30" data-testid="next-step">
              <p className="font-semibold text-surface-100">What to do next: {data.next_step.skill}</p>
              <p className="text-surface-400">{data.next_step.reason}</p>
              <Link to={`/scenarios/${data.next_step.lab.slug}`} className="text-accent-cyan">{data.next_step.lab.title}</Link>
            </div>
          )}
          <div className="grid gap-3 lg:grid-cols-2">
            {data.skills.map((skill) => <Skill key={skill.id} skill={skill} />)}
          </div>
        </>
      )}
    </div>
  )
}
