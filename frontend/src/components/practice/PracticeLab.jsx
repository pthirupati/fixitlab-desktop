export const PRACTICE_NOTE = 'This practice lab is not auto-scored: no pass, score, XP or certificate credit is awarded.'

export function PracticeBadge({ className = '' }) {
  return (
    <span
      title={PRACTICE_NOTE}
      className={`px-1.5 py-0.5 rounded text-2xs font-semibold bg-accent-amber/10 text-accent-amber border border-accent-amber/25 shrink-0 ${className}`}
    >
      Practice
    </span>
  )
}

export function PracticeBanner({ className = '' }) {
  return (
    <div role="note" className={`shrink-0 px-4 py-2 bg-accent-amber/10 border-b border-accent-amber/25 text-center text-xs text-accent-amber ${className}`}>
      <strong>Practice lab.</strong> Not auto-scored: no pass, score, XP or certificate credit is awarded.
    </div>
  )
}

export const COMMAND_PRACTICE_NOTE = 'Command practice: only the commands this lab lists exist, and they change the lab\u2019s recorded settings. There is no full system behind them, so a command outside the list does nothing.'

export function CommandPracticeBadge({ className = '' }) {
  return (
    <span className={`shrink-0 px-1.5 py-0.5 rounded text-2xs font-semibold bg-surface-800 text-surface-300 border border-surface-700 ${className}`} title={COMMAND_PRACTICE_NOTE}>
      Command practice
    </span>
  )
}
