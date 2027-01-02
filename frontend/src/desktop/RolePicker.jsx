import { ChoiceCard } from './ui'

/** "Which job are you working toward?" as one radio group. */
export default function RolePicker({ role, onRole, roles }) {
  if (!roles?.length) return null
  return (
    <div>
      <p className="text-sm font-medium text-surface-300 m-0 mb-2">The job you are working toward</p>
      <div role="radiogroup" aria-label="Role" className="grid sm:grid-cols-2 gap-2 max-h-56 overflow-y-auto">
        {roles.map((r) => (
          <ChoiceCard key={r.slug} selected={role === r.slug} onClick={() => onRole(r.slug)} title={r.role_label}>
            <span className="capitalize">{r.level}</span>
          </ChoiceCard>
        ))}
      </div>
    </div>
  )
}
