/**
 * "YYYY-MM-DD" of a date where the learner is, matching the engine's activity
 * calendar. `toISOString()` gives the UTC day, which is the previous or next
 * day for part of every day outside UTC.
 */
export function localDayKey(value) {
  if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)) return value
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
