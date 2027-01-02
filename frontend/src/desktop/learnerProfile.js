// The learner's level and technology interests. Stored in the local database as a
// UserPreference row (GET/PUT /api/account/preferences/), so no schema change is needed.
import api from '../api/client'
import { authApi } from '../api/auth'
import { scenarioApi } from '../api/scenarios'
import { useAuthStore } from '../store/authStore'

export const PREF_KEY = 'learner.profile'

export const LEVELS = [
  { value: 'beginner', label: 'Beginner', hint: 'New to this, start with the basics', difficulty: 'easy' },
  { value: 'intermediate', label: 'Intermediate', hint: 'Comfortable day to day', difficulty: 'medium' },
  { value: 'advanced', label: 'Advanced', hint: 'Give me the hard incidents', difficulty: 'hard' },
]

const MAX_INTERESTS = 100

function clean(value) {
  const v = value && typeof value === 'object' ? value : {}
  const role = typeof v.role === 'string' ? v.role.slice(0, 200) : ''
  return {
    ...(role && { role }),
    experience: LEVELS.some((l) => l.value === v.experience) ? v.experience : '',
    interests: Array.isArray(v.interests)
      ? v.interests.filter((s) => typeof s === 'string').slice(0, MAX_INTERESTS)
      : [],
  }
}

/** Resolves to null when the learner has never answered or skipped. Rejects if the load fails. */
export async function loadLearnerPrefs() {
  const { data } = await api.get('/account/preferences/', { silentError: true })
  const row = data?.preferences?.[PREF_KEY]
  return row ? clean(row.value) : null
}

export async function saveLearnerPrefs(prefs) {
  await api.put('/account/preferences/', { preferences: { [PREF_KEY]: { value: clean(prefs) } } })
}

export async function saveDisplayName(name) {
  const user = useAuthStore.getState().user
  const patch = { first_name: name.trim(), last_name: '' }
  await authApi.updateProfile({ username: user?.username, ...patch })
  useAuthStore.setState({ user: { ...user, ...patch } })
}

/** Technologies that can be picked as interests: live ones that have scenarios. */
export async function loadInterestOptions() {
  const data = await scenarioApi.getTechnologies()
  const list = Array.isArray(data) ? data : (data?.technologies ?? [])
  return list.filter((t) => !t.coming_soon && t.scenario_count > 0)
}
