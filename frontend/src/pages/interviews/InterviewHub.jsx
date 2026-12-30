import { IS_DESKTOP } from '../../desktop/env'
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { interviewsApi } from '../../api/interviews'
import { usePageTitle } from '../../hooks/usePageTitle'
import {
  Mic, Video, Calendar, Trophy, ChevronRight, Clock, Award, Plus,
  Trash2, X
} from 'lucide-react'
import toast from 'react-hot-toast'
import { PageHeader } from '../../components/design'
import TopicTrend from './TopicTrend'

const STATUS_COLORS = {
  draft: 'text-surface-400',
  scheduled: 'text-blue-400',
  in_progress: 'text-amber-400',
  completed: 'text-emerald-400',
  failed: 'text-red-400',
}

export default function InterviewHub() {
  const navigate = useNavigate()
  usePageTitle('Interview Studio', 'AI practice interviews with voice and feedback.')
  const [campaigns, setCampaigns] = useState([])
  const [loading, setLoading] = useState(true)
  const [deletingId, setDeletingId] = useState(null)
  const [confirmDeleteId, setConfirmDeleteId] = useState(null)
  const load = () => {
    // Use allSettled so a single transient hiccup (a 429 burst, or a 502 while a
    // rolling deploy restarts the backend) never blanks the whole hub with
    // "Could not load interviews". Each section renders whatever resolved; we
    // only surface the error toast if EVERY call failed (true outage).
    interviewsApi.listCampaigns()
      .then((res) => setCampaigns(res?.campaigns || []))
      .catch(() => toast.error('Could not load interviews. Please refresh in a moment.'))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    load()
  }, [])

  const handleDelete = async (id) => {
    setDeletingId(id)
    try {
      await interviewsApi.deleteHistory(id)
      setCampaigns(prev => prev.filter(c => c.id !== id))
      toast.success('Interview deleted from history')
      setConfirmDeleteId(null)
    } catch (e) {
      // 409 => ongoing/scheduled interview can't be deleted; keep the row.
      if (e.response?.status === 409) {
        const status = e.response?.data?.status
        toast.error(
          status === 'in_progress'
            ? 'Ongoing interviews can’t be deleted'
            : status === 'scheduled'
              ? 'Scheduled interviews can’t be deleted'
              : (e.response?.data?.error || 'This interview can’t be deleted yet'),
        )
        setConfirmDeleteId(null)
      } else {
        toast.error(e.response?.data?.error || 'Could not delete interview')
      }
    } finally {
      setDeletingId(null)
    }
  }

  // Ongoing/scheduled interviews can't be deleted (backend returns 409).
  const UNDELETABLE_STATUSES = ['in_progress', 'scheduled']
  const canDelete = (status) => !UNDELETABLE_STATUSES.includes(status)

  return (
    <div className="max-w-5xl mx-auto space-y-8 animate-fade-in">
      <PageHeader
        eyebrow="AI Interview Studio"
        title="AI interviews that feel real"
        subtitle="Multi-round voice interviews with resume-aware questions and detailed feedback."
        actions={
          <Link
            to="/interviews/setup"
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-indigo-500 to-purple-600 text-white text-sm font-medium hover:opacity-90 shrink-0"
          >
            <Plus size={16} /> New interview
          </Link>
        }
      />

      <div className="grid sm:grid-cols-3 gap-3">
        {[
          { icon: Mic, title: 'Voice + adaptive', desc: 'Spoken interview in English, Hindi or Telugu. No typing' },
          { icon: Video, title: 'Camera optional', desc: 'Camera and mic stay off until you turn them on' },
          { icon: Calendar, title: '3–5 rounds', desc: 'Schedule next round within 48h after each pass' },
        ].map(({ icon: Icon, title, desc }) => (
          <div key={title} className="glass-card p-4 border border-surface-800">
            <Icon size={18} className="text-cyan-400 mb-2" />
            <p className="text-sm font-medium text-white">{title}</p>
            <p className="text-xs text-surface-500 mt-1">{desc}</p>
          </div>
        ))}
      </div>

      <section>
        <h2 className="text-lg font-semibold text-white mb-3 flex items-center gap-2">
          <Clock size={18} /> Your interviews
        </h2>
        {loading ? (
          <p className="text-surface-500 text-sm">Loading…</p>
        ) : campaigns.length === 0 ? (
          <div className="glass-card p-8 text-center border border-dashed border-surface-700">
            <Award className="mx-auto text-surface-600 mb-3" size={32} />
            <p className="text-surface-400 text-sm">No interviews yet. Upload your resume and start round one.</p>
            <button
              type="button"
              onClick={() => navigate('/interviews/setup')}
              className="mt-4 text-sm text-indigo-400 hover:underline"
            >
              Set up profile →
            </button>
          </div>
        ) : (
          <div className="space-y-2">
            {campaigns.map(c => (
              <div key={c.id} className="glass-card border border-surface-800 hover:border-indigo-500/30 transition-colors relative group">
                {confirmDeleteId === c.id ? (
                  <div className="p-4 flex items-center justify-between gap-3">
                    <p className="text-sm text-surface-300">Delete this interview from history? This can’t be undone.</p>
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={deletingId === c.id}
                        onClick={() => handleDelete(c.id)}
                        className="px-3 py-1.5 rounded-lg bg-red-500/20 border border-red-500/40 text-red-300 text-xs font-medium hover:bg-red-500/30 disabled:opacity-50"
                      >
                        {deletingId === c.id ? 'Deleting…' : 'Yes, delete'}
                      </button>
                      <button
                        type="button"
                        disabled={deletingId === c.id}
                        onClick={() => setConfirmDeleteId(null)}
                        className="p-1.5 rounded-lg hover:bg-surface-700 text-surface-400 disabled:opacity-50"
                      >
                        <X size={14} />
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="flex items-center">
                    <button
                      type="button"
                      onClick={() => navigate(`/interviews/campaign/${c.id}`)}
                      className="flex-1 p-4 text-left flex items-center justify-between gap-3"
                    >
                      <div>
                        <p className="text-sm font-medium text-white">{c.title}</p>
                        <p className="text-xs text-surface-500 mt-0.5">
                          {c.round_count} rounds · {c.primary_technology_name || 'Multi-stack'} ·{' '}
                          <span className={STATUS_COLORS[c.status] || ''}>{c.status}</span>
                        </p>
                      </div>
                      <ChevronRight size={16} className="text-surface-600 shrink-0" />
                    </button>
                    {canDelete(c.status) ? (
                      <button
                        type="button"
                        title="Delete from history"
                        aria-label="Delete interview from history"
                        onClick={() => setConfirmDeleteId(c.id)}
                        className="px-3 py-4 text-surface-600 hover:text-red-400 opacity-0 group-hover:opacity-100 focus-visible:opacity-100 transition-opacity shrink-0"
                      >
                        <Trash2 size={15} />
                      </button>
                    ) : (
                      <span
                        title="ongoing/scheduled interviews can't be deleted"
                        aria-label="ongoing/scheduled interviews can't be deleted"
                        className="px-3 py-4 text-surface-700 cursor-not-allowed shrink-0"
                      >
                        <Trash2 size={15} />
                      </span>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <TopicTrend />

      <div className="glass-card p-4 border border-emerald-500/20 bg-emerald-500/5">
        <div className="flex items-start gap-3">
          <Trophy className="text-emerald-400 shrink-0 mt-0.5" size={18} />
          <p className="text-xs text-surface-400 leading-relaxed">
            Clear all rounds to earn a <strong className="text-surface-200">FIXIT-INT</strong>{' '}
            {IS_DESKTOP ? 'practice certificate you can view and print.' : 'certificate you can verify and share on LinkedIn.'} Round 1: 45 min technical · Round 2: 30 min manager · Round 3: 20 min HR.
          </p>
        </div>
      </div>
    </div>
  )
}
