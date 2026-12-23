import { ChoiceCard, Spinner } from './ui'
import { LEVELS } from './learnerProfile'

/** Experience level and technology interests, shared by onboarding and the Profile page. */
export default function LearnerFields({ experience, onExperience, interests, onInterests, technologies, loadFailed }) {
  const toggle = (slug) => onInterests(
    interests.includes(slug) ? interests.filter((s) => s !== slug) : [...interests, slug],
  )

  return (
    <>
      <div>
        <p className="text-sm font-medium text-surface-300 m-0 mb-2">Experience level</p>
        <div role="radiogroup" aria-label="Experience level" className="grid sm:grid-cols-3 gap-2">
          {LEVELS.map((l) => (
            <ChoiceCard key={l.value} selected={experience === l.value} onClick={() => onExperience(l.value)} title={l.label}>
              {l.hint}
            </ChoiceCard>
          ))}
        </div>
      </div>

      <div>
        <p id="interests-label" className="text-sm font-medium text-surface-300 m-0 mb-2">
          Technology interests <span className="text-surface-500 font-normal">({interests.length} selected)</span>
        </p>
        {!technologies && !loadFailed && (
          <p className="text-sm text-surface-400 flex items-center gap-2 m-0"><Spinner /> Loading technologies…</p>
        )}
        {loadFailed && (
          <p role="alert" className="text-sm text-amber-300 m-0">
            Technologies could not be loaded. You can pick interests later on the Profile page.
          </p>
        )}
        {technologies && (
          <div role="group" aria-labelledby="interests-label" className="flex flex-wrap gap-2 max-h-52 overflow-y-auto">
            {technologies.map((t) => {
              const on = interests.includes(t.slug)
              return (
                <button key={t.slug} type="button" aria-pressed={on} onClick={() => toggle(t.slug)}
                  className={`text-xs px-3 py-1.5 rounded-full border transition-colors ${
                    on ? 'border-accent-cyan bg-accent-cyan/15 text-white' : 'border-white/10 bg-white/[0.03] text-surface-300 hover:bg-white/[0.07]'
                  }`}>
                  {t.name}
                </button>
              )
            })}
          </div>
        )}
      </div>
    </>
  )
}
