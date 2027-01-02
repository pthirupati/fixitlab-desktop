import { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { FixitLogo } from '../components/design'
import LearnerFields from './LearnerFields'
import RolePicker from './RolePicker'
import { loadRoles } from './nextLab'
import { loadInterestOptions, loadLearnerPrefs, saveDisplayName, saveLearnerPrefs } from './learnerProfile'
import { Spinner } from './ui'

function Onboarding({ onDone }) {
  const [name, setName] = useState('')
  const [experience, setExperience] = useState('')
  const [interests, setInterests] = useState([])
  const [role, setRole] = useState('')
  const [roles, setRoles] = useState([])
  const [technologies, setTechnologies] = useState(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')

  useEffect(() => {
    let active = true
    loadInterestOptions()
      .then((list) => { if (active) setTechnologies(list) })
      .catch(() => { if (active) setLoadFailed(true) })
    loadRoles()
      .then((list) => { if (active) setRoles(list) })
      .catch(() => {}) // Home asks again
    return () => { active = false }
  }, [])

  const save = async (e) => {
    e.preventDefault()
    setSaving(true); setSaveError('')
    try {
      if (name.trim()) await saveDisplayName(name)
      await saveLearnerPrefs({ experience, interests, role })
      onDone()
    } catch {
      setSaveError('Could not save your choices. Try again, or skip for now.')
      setSaving(false)
    }
  }

  // Skipping records an empty answer so the question is not asked again.
  const skip = async () => {
    setSaving(true)
    try {
      await saveLearnerPrefs({ experience: '', interests: [] })
    } catch {
      toast.error('Could not remember that you skipped. You may be asked again.')
    }
    onDone()
  }

  return (
    <div className="min-h-screen bg-surface-950 text-white flex items-center justify-center p-4">
      <main className="w-full max-w-2xl">
        <div className="flex justify-center mb-6"><FixitLogo size="lg" to={null} /></div>
        <form onSubmit={save} className="glass-card rounded-2xl p-6 sm:p-8 space-y-6">
          <div>
            <h1 className="text-2xl font-bold m-0">Set up your profile</h1>
            <p className="text-sm text-surface-400 mt-2 mb-0">
              Used to suggest where to start. Stored only on this computer, and you can change it on the Profile page.
            </p>
          </div>
          <div>
            <label htmlFor="onboarding-name" className="block text-sm font-medium text-surface-300 mb-1.5">Display name</label>
            <input id="onboarding-name" type="text" maxLength={60} value={name} onChange={(e) => setName(e.target.value)}
              className="input-field" placeholder="What should we call you?" autoComplete="off" />
          </div>
          <RolePicker role={role} onRole={setRole} roles={roles} />
          <LearnerFields experience={experience} onExperience={setExperience}
            interests={interests} onInterests={setInterests}
            technologies={technologies} loadFailed={loadFailed} />
          {saveError && <p role="alert" className="text-sm text-amber-300 m-0">{saveError}</p>}
          <div className="flex justify-between">
            <button type="button" className="btn-secondary text-sm" onClick={skip} disabled={saving}>Skip for now</button>
            <button type="submit" className="btn-primary text-sm" disabled={saving}>{saving ? 'Saving…' : 'Save and continue'}</button>
          </div>
        </form>
      </main>
    </div>
  )
}

/**
 * Asks for the learner profile once, after the setup wizard. Sits inside the session
 * boot because it needs the signed-in local user. A failed lookup never blocks the app.
 */
export default function OnboardingGate({ children }) {
  const [phase, setPhase] = useState('loading') // loading | ask | ready

  useEffect(() => {
    let active = true
    loadLearnerPrefs()
      .then((prefs) => { if (active) setPhase(prefs ? 'ready' : 'ask') })
      .catch(() => { if (active) setPhase('ready') })
    return () => { active = false }
  }, [])

  if (phase === 'loading') {
    return (
      <div className="flex items-center justify-center min-h-screen bg-surface-950">
        <Spinner className="text-accent-cyan" />
      </div>
    )
  }
  if (phase === 'ask') return <Onboarding onDone={() => setPhase('ready')} />
  return children
}
