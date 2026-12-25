import { useEffect, useMemo, useState } from 'react'
import { loadInterestOptions, loadLearnerPrefs } from './learnerProfile'

const NONE = []

/** Technologies chosen during setup or on the Profile page, as {slug, name}. Empty if none. */
export function useInterests() {
  const [interests, setInterests] = useState(NONE)
  useEffect(() => {
    let active = true
    Promise.resolve()
      .then(loadLearnerPrefs)
      .then(async (prefs) => {
        if (!prefs?.interests?.length) return
        const options = await Promise.resolve().then(loadInterestOptions).catch(() => [])
        const chosen = prefs.interests.map((slug) => options.find((o) => o.slug === slug) ?? { slug, name: slug })
        if (active) setInterests(chosen)
      })
      .catch(() => {}) // the pages work without it
    return () => { active = false }
  }, [])
  return interests
}

const squash = (text) => String(text ?? '').toLowerCase().replace(/[^a-z0-9]/g, '')

/** Does a heading such as "Kubernetes" or a slug such as "rhel-linux" name a chosen technology? */
export function useIsInterest() {
  const interests = useInterests()
  return useMemo(() => {
    const wanted = new Set(interests.flatMap((i) => [squash(i.slug), squash(i.name)]))
    return Object.assign((...labels) => labels.some((l) => l && wanted.has(squash(l))), { any: interests.length > 0 })
  }, [interests])
}

/** Matching items first, keeping the order within each group. */
export function interestsFirst(items, matches) {
  return [...items.filter(matches), ...items.filter((i) => !matches(i))]
}
