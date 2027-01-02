import { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { GraduationCap, Save } from 'lucide-react'
import LearnerFields from './LearnerFields'
import RolePicker from './RolePicker'
import { loadRoles } from './nextLab'
import { loadInterestOptions, loadLearnerPrefs, saveLearnerPrefs } from './learnerProfile'

export default function LearningPreferencesCard() {
  const [experience, setExperience] = useState('')
  const [interests, setInterests] = useState([])
  const [role, setRole] = useState('')
  const [roles, setRoles] = useState([])
  const [technologies, setTechnologies] = useState(null)
  const [loadFailed, setLoadFailed] = useState(false)
  // Saving before the stored values arrive would overwrite them with blanks.
  const [prefsState, setPrefsState] = useState('loading') // loading | ready | failed
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let active = true
    loadInterestOptions()
      .then((list) => { if (active) setTechnologies(list) })
      .catch(() => { if (active) setLoadFailed(true) })
    loadRoles()
      .then((list) => { if (active) setRoles(list) })
      .catch(() => {})
    loadLearnerPrefs()
      .then((prefs) => {
        if (!active) return
        setExperience(prefs?.experience || '')
        setInterests(prefs?.interests || [])
        setRole(prefs?.role || '')
        setPrefsState('ready')
      })
      .catch(() => { if (active) setPrefsState('failed') })
    return () => { active = false }
  }, [])

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    try {
      await saveLearnerPrefs({ experience, interests, ...(role && { role }) })
      toast.success('Learning preferences saved')
    } catch {
      toast.error('Could not save your preferences')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="glass-card p-6">
      <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
        <GraduationCap size={18} className="text-accent-cyan" /> Learning preferences
      </h2>
      {prefsState === 'failed' && (
        <p role="alert" className="text-sm text-amber-300">Your saved preferences could not be loaded. Reload to edit them.</p>
      )}
      <form onSubmit={save} className="space-y-4">
        <RolePicker role={role} onRole={setRole} roles={roles} />
        <LearnerFields experience={experience} onExperience={setExperience}
          interests={interests} onInterests={setInterests}
          technologies={technologies} loadFailed={loadFailed} />
        <button type="submit" disabled={saving || prefsState !== 'ready'} className="btn-primary flex items-center gap-2 text-sm disabled:opacity-50">
          <Save size={14} /> {saving ? 'Saving...' : 'Save preferences'}
        </button>
      </form>
    </div>
  )
}
