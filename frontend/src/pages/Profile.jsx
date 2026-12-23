import { useState, useEffect } from 'react'
import { useAuthStore } from '../store/authStore'
import { authApi } from '../api/auth'
import { User, Save, Download, Trash2, Mic2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { useConfirm } from '../hooks/useConfirm'
import { validators } from '../utils/validators'
import { SkeletonCard } from '../components/Skeleton'
import { PageHeader } from '../components/design'
import { interviewsApi } from '../api/interviews'
import { XpLevelCard, StreakWidget, BadgeWall } from '../components/engagement'
import LearningPreferencesCard from '../desktop/LearningPreferencesCard'

/**
 * Local profile. FixItLab Desktop has a single local user, so this page only holds
 * the display name, interview data preferences and learning progress.
 */
export default function Profile() {
  const { confirm, ConfirmPortal } = useConfirm()
  const { user } = useAuthStore()
  const [username, setUsername] = useState(user?.username || '')
  const [firstName, setFirstName] = useState(user?.first_name || '')
  const [lastName, setLastName] = useState(user?.last_name || '')
  const [saving, setSaving] = useState(false)
  const [loading, setLoading] = useState(true)
  const [errors, setErrors] = useState({})
  const [interviewProfile, setInterviewProfile] = useState(null)
  const [gdprBusy, setGdprBusy] = useState(null)
  const [interviewProcessingConsent, setInterviewProcessingConsent] = useState(true)

  useEffect(() => {
    let active = true
    Promise.allSettled([authApi.getProfile(), interviewsApi.getProfile()]).then(([profileRes, intRes]) => {
      if (!active) return
      const profileData = profileRes.status === 'fulfilled' ? (profileRes.value || {}) : {}
      setUsername(profileData.username || '')
      setFirstName(profileData.first_name || '')
      setLastName(profileData.last_name || '')
      setInterviewProcessingConsent(profileData.interview_processing_consent !== false)
      setInterviewProfile(intRes.status === 'fulfilled' ? intRes.value : null)
      if (profileRes.status === 'rejected') toast.error('Failed to load your profile')
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])

  const handleUpdateProfile = async (e) => {
    e.preventDefault()
    const uv = validators.username(username)
    if (!uv.valid) {
      setErrors({ username: uv.error })
      return
    }
    setSaving(true)
    try {
      await authApi.updateProfile({ username, first_name: firstName, last_name: lastName })
      // Keep the header and Home greeting in step with what was just saved.
      useAuthStore.setState({ user: { ...user, username, first_name: firstName, last_name: lastName } })
      toast.success('Profile updated')
      setErrors({})
    } catch {
      toast.error('Update failed')
    } finally {
      setSaving(false)
    }
  }

  if (loading) return (
    <div className="max-w-2xl mx-auto space-y-6">
      <SkeletonCard lines={4} />
      <SkeletonCard lines={3} />
    </div>
  )

  return (
    <>
    <div className="max-w-2xl mx-auto space-y-6 animate-fade-in">
      <PageHeader
        eyebrow="Your profile"
        title="Profile"
        subtitle="Your name and learning progress on this computer"
      />

      <div className="grid sm:grid-cols-2 gap-6">
        <XpLevelCard />
        <StreakWidget />
      </div>
      <BadgeWall />

      <div className="glass-card p-6">
        <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
          <User size={18} className="text-accent-cyan" /> Display name
        </h2>
        <form onSubmit={handleUpdateProfile} className="space-y-4">
          <div>
            <label htmlFor="profile-username" className="block text-sm font-medium text-surface-300 mb-1.5">Username</label>
            <input id="profile-username" type="text" value={username} onChange={(e) => setUsername(e.target.value)}
              className={`input-field ${errors.username ? 'border-accent-red/50' : ''}`}
              aria-invalid={!!errors.username} aria-describedby={errors.username ? 'username-error' : undefined} />
            {errors.username && <p id="username-error" className="text-xs text-accent-red mt-1">{errors.username}</p>}
          </div>
          <div className="grid sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="profile-first-name" className="block text-sm font-medium text-surface-300 mb-1.5">First name</label>
              <input id="profile-first-name" type="text" value={firstName} onChange={(e) => setFirstName(e.target.value)}
                className="input-field" placeholder="First name" />
            </div>
            <div>
              <label htmlFor="profile-last-name" className="block text-sm font-medium text-surface-300 mb-1.5">Last name</label>
              <input id="profile-last-name" type="text" value={lastName} onChange={(e) => setLastName(e.target.value)}
                className="input-field" placeholder="Last name" />
            </div>
          </div>
          <button type="submit" disabled={saving} className="btn-primary flex items-center gap-2 text-sm disabled:opacity-50">
            <Save size={14} /> {saving ? 'Saving...' : 'Save changes'}
          </button>
        </form>
      </div>

      <LearningPreferencesCard />

      <div className="glass-card p-6">
        <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
          <Mic2 size={18} className="text-indigo-400" /> Interview data
        </h2>
        <p className="text-sm text-surface-400 mb-4">
          Resume and transcript data used for practice interviews. It is stored only on this computer.
        </p>
        <div className="space-y-3">
          <label className="flex items-center justify-between p-3 rounded-lg bg-surface-800/50 border border-surface-700/40 gap-3 cursor-pointer">
            <div>
              <p className="text-sm text-white">Save interview transcripts and scores</p>
              <p className="text-xs text-surface-500">Turn off to stop new practice rounds from being recorded.</p>
            </div>
            <input
              type="checkbox"
              checked={interviewProcessingConsent}
              aria-label="Save interview transcripts and scores"
              onChange={async () => {
                const next = !interviewProcessingConsent
                setInterviewProcessingConsent(next)
                try {
                  await authApi.updateProfile({ interview_processing_consent: next })
                  toast.success(next ? 'Interview data saving enabled' : 'Interview data saving turned off')
                } catch {
                  setInterviewProcessingConsent(!next)
                  toast.error('Failed to update preference')
                }
              }}
              className="h-5 w-5 accent-accent-cyan shrink-0"
            />
          </label>
          <div className="flex items-center justify-between p-3 rounded-lg bg-surface-800/50 border border-surface-700/40 gap-3">
            <div>
              <p className="text-sm text-white">Uploaded resume</p>
              <p className="text-xs text-surface-500">
                {interviewProfile?.has_resume ? 'On file, used to personalize questions' : 'No resume stored'}
              </p>
            </div>
            {interviewProfile?.has_resume && (
              <button
                type="button"
                disabled={gdprBusy === 'resume'}
                onClick={async () => {
                  if (!await confirm({ message: 'Delete your stored resume and parsed data? This cannot be undone.', danger: true, confirmLabel: 'Delete resume' })) return
                  setGdprBusy('resume')
                  try {
                    await interviewsApi.deleteResume()
                    setInterviewProfile(p => ({ ...p, has_resume: false, resume_text: '' }))
                    toast.success('Resume removed')
                  } catch {
                    toast.error('Could not delete resume')
                  } finally {
                    setGdprBusy(null)
                  }
                }}
                className="btn-secondary text-xs px-3 py-1.5 flex items-center gap-1 text-accent-red border-accent-red/30 shrink-0"
              >
                <Trash2 size={12} /> Delete resume
              </button>
            )}
          </div>
          <div className="flex items-center justify-between p-3 rounded-lg bg-surface-800/50 border border-surface-700/40 gap-3">
            <div>
              <p className="text-sm text-white">Interview transcripts</p>
              <p className="text-xs text-surface-500">Export all Q&amp;A from practice interviews as JSON</p>
            </div>
            <button
              type="button"
              disabled={gdprBusy === 'export'}
              onClick={async () => {
                setGdprBusy('export')
                try {
                  const blob = await interviewsApi.exportTranscripts(true)
                  const url = URL.createObjectURL(blob)
                  const a = document.createElement('a')
                  a.href = url
                  a.download = 'fixitlab-interview-transcripts.json'
                  a.click()
                  URL.revokeObjectURL(url)
                  toast.success('Transcripts exported')
                } catch {
                  toast.error('Export failed')
                } finally {
                  setGdprBusy(null)
                }
              }}
              className="btn-secondary text-xs px-3 py-1.5 flex items-center gap-1 shrink-0"
            >
              <Download size={12} /> Export JSON
            </button>
          </div>
        </div>
      </div>
    </div>
    <ConfirmPortal />
    </>
  )
}
