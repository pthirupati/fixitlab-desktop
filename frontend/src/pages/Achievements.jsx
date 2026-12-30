import { useState, useEffect } from 'react'
import AppLink from '../desktop/AppLink'
import { labApi } from '../api/labs'
import {
  Star, Award, CheckCircle2,
  Download, Shield, Clock, FileText, Server, Monitor, Globe,
  Database, Cpu, Lock, AlertTriangle
} from 'lucide-react'
import { SkeletonCard } from '../components/Skeleton'
import { interviewsApi } from '../api/interviews'
import { ACHIEVEMENT_META } from '../utils/constants'
import { PageHeader, FixitPanel } from '../components/design'
import { IS_DESKTOP } from '../desktop/env'

const techIcons = { Linux: Server, Docker: Monitor, Networking: Globe, 'Web Servers': Globe, Databases: Database, AWS: Cpu, Kubernetes: Cpu, Security: Shield }

export default function Achievements() {
  const [achievements, setAchievements] = useState([])
  const [eligibleTechs, setEligibleTechs] = useState([])
  const [loading, setLoading] = useState(true)
  const [interviewCerts, setInterviewCerts] = useState([])
  const [loadFailed, setLoadFailed] = useState(false)

  useEffect(() => {
    // allSettled so a failed fetch is distinguishable from a real empty result:
    // the old .catch(() => []) rendered "0 of 0 achievements unlocked" and
    // "No certificates available yet", which is exactly what a brand-new user
    // sees. An earned certificate silently vanishing is the worse failure here.
    let active = true
    Promise.allSettled([
      labApi.getAchievements(),
      labApi.getAchievementsCertificate(),
      interviewsApi.listCertificates(),
    ]).then(([achData, certData, intCerts]) => {
      if (!active) return
      setAchievements(achData.status === 'fulfilled' ? (achData.value || []) : [])
      setEligibleTechs(certData.status === 'fulfilled' ? (certData.value?.eligible_technologies || []) : [])
      setInterviewCerts(intCerts.status === 'fulfilled' ? (intCerts.value?.certificates || []) : [])
      setLoadFailed([achData, certData, intCerts].some(r => r.status === 'rejected'))
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])

  const earned = achievements.filter(a => a.earned)
  const locked = achievements.filter(a => !a.earned)

  if (loading) return (
    <div className="max-w-5xl mx-auto space-y-6">
      <SkeletonCard lines={3} />
      <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {[...Array(6)].map((_, i) => <SkeletonCard key={i} lines={2} />)}
      </div>
    </div>
  )

  return (
    <div className="max-w-5xl mx-auto space-y-8 animate-fade-in">
      <PageHeader
        eyebrow="Milestones"
        title="Achievements & Certificates"
        subtitle={`${earned.length} of ${achievements.length} achievements unlocked`}
      />

      {loadFailed && (
        <div
          data-testid="achievements-load-error"
          className="glass-card p-4 border-accent-red/30 bg-accent-red/[0.04] flex items-start gap-3"
        >
          <AlertTriangle size={18} className="text-accent-red shrink-0 mt-0.5" />
          <div className="flex-1">
            <p className="text-sm text-surface-200">Some of this page couldn't be loaded</p>
            <p className="text-xs text-surface-500 mt-0.5">
              Anything missing below is a loading problem, not lost progress. Reload to try again.
            </p>
          </div>
          <button onClick={() => window.location.reload()} className="btn-secondary text-xs px-3 py-1.5 shrink-0">
            Reload
          </button>
        </div>
      )}

      {/* ═══ Technology Certificates Section ═══ */}
      <FixitPanel>
        <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
          <FileText size={18} className="text-accent-cyan" /> Technology Certificates
        </h2>
        <p className="text-sm text-surface-400 mb-4">
          Complete 100% of scenarios in a technology to earn your certificate.{' '}
          {IS_DESKTOP ? 'Certificates are saved on this computer.' : 'Certificates are sent to your email and can be verified online.'}
        </p>

        {eligibleTechs.length === 0 ? (
          <div className="glass-card p-8 text-center">
            <Lock size={32} className="mx-auto mb-3 text-surface-600" />
            <p className="text-surface-400 mb-1">No certificates available yet</p>
            <p className="text-xs text-surface-500">Complete all scenarios in a technology to earn its certificate.</p>
          </div>
        ) : (
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {eligibleTechs.map(tech => {
              const Icon = techIcons[tech.technology] || Server
              const pct = tech.total_scenarios > 0
                ? Math.round((tech.completed / tech.total_scenarios) * 100)
                : 0
              const isComplete = tech.can_generate
              return (
                <div key={tech.slug} className={`glass-card p-5 transition-all duration-300 ${
                  isComplete
                    ? 'border-accent-green/30 bg-accent-green/[0.03] hover:border-accent-green/50'
                    : 'hover:border-surface-600/50'
                }`}>
                  <div className="flex items-center gap-3 mb-3">
                    <div className={`w-10 h-10 rounded-xl flex items-center justify-center ${
                      isComplete ? 'bg-accent-green/20' : 'bg-surface-800'
                    }`}>
                      <Icon size={20} className={isComplete ? 'text-accent-green' : 'text-surface-400'} />
                    </div>
                    <div className="flex-1">
                      <h3 className="font-bold text-white text-sm">{tech.technology}</h3>
                      <p className="text-xs text-surface-500">
                        {tech.completed}/{tech.total_scenarios} scenarios completed
                      </p>
                    </div>
                    {isComplete && (
                      <CheckCircle2 size={20} className="text-accent-green shrink-0" />
                    )}
                  </div>

                  {/* Progress bar */}
                  <div className="w-full h-2 bg-surface-800 rounded-full overflow-hidden mb-3">
                    <div
                      className={`h-full rounded-full transition-all duration-700 ${
                        isComplete
                          ? 'bg-gradient-to-r from-accent-green to-emerald-400'
                          : 'bg-gradient-to-r from-accent-cyan to-accent-blue'
                      }`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>

                  <div className="flex items-center justify-between mb-3">
                    <span className={`text-xs font-bold ${isComplete ? 'text-accent-green' : 'text-accent-cyan'}`}>
                      {pct}% Complete
                    </span>
                    {!isComplete && (
                      <span className="text-[10px] text-surface-500">
                        {tech.total_scenarios - tech.completed} remaining
                      </span>
                    )}
                  </div>

                  {isComplete ? (
                    <AppLink
                      to={`/certificate/technology/${tech.slug}`}
                      className="w-full py-2.5 rounded-lg font-semibold text-center bg-accent-green/10 text-accent-green border border-accent-green/20 hover:bg-accent-green/20 transition-all flex items-center justify-center gap-2 text-sm"
                    >
                      <Download size={14} /> View certificate
                    </AppLink>
                  ) : (
                    <div className="w-full py-2.5 rounded-lg text-center bg-surface-800/50 text-surface-500 border border-surface-700/30 flex items-center justify-center gap-2 text-xs">
                      <Lock size={12} /> Complete all scenarios to unlock
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </FixitPanel>

      {/* Interview certificates */}
      <FixitPanel>
        <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
          <Award size={18} className="text-indigo-400" /> Interview Certificates (FIXIT-INT)
        </h2>
        <p className="text-sm text-surface-400 mb-4">
          {IS_DESKTOP
            ? 'Earned by clearing all rounds in an interview campaign. Kept on this computer as a record of your practice; it cannot be verified online.'
            : 'Earned by clearing all rounds in an AI interview campaign. A record of your practice, not an accredited qualification.'}
        </p>
        {interviewCerts.length === 0 ? (
          <div className="glass-card p-6 text-center border border-dashed border-surface-700">
            <p className="text-surface-400 text-sm">No interview certificates yet.</p>
            <AppLink to="/interviews" className="text-xs text-indigo-400 hover:underline mt-2 inline-block">Start an AI interview →</AppLink>
          </div>
        ) : (
          <div className="grid sm:grid-cols-2 gap-4">
            {interviewCerts.map(cert => (
              <div key={cert.certificate_id} className="glass-card p-5 border border-indigo-500/20">
                <p className="text-sm font-bold text-white">{cert.technology_name}</p>
                <p className="text-xs text-surface-500 font-mono mt-1">{cert.certificate_id}</p>
                <p className="text-xs text-surface-400 mt-2">
                  {cert.rounds_cleared} rounds · Score {Math.round(cert.overall_score)} · {new Date(cert.issued_at).toLocaleDateString()}
                </p>
                <div className="flex gap-3 mt-3">
                  <AppLink to={`/certificate/interview/${cert.certificate_id}`} className="text-xs text-indigo-400 hover:underline">
                    View certificate
                  </AppLink>
                  {!IS_DESKTOP && cert.linkedin_share_text && (
                    <a
                      href={`https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(`${window.location.origin}${cert.verify_url}`)}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-xs text-blue-400 hover:underline"
                    >
                      LinkedIn
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </FixitPanel>

      {/* Progress bar */}
      <div className="glass-card p-5">
        <div className="flex items-center justify-between text-sm mb-2">
          <span className="text-surface-400">Overall Achievement Progress</span>
          <span className="text-white font-semibold">{earned.length}/{achievements.length}</span>
        </div>
        <div className="h-3 bg-surface-800 rounded-full overflow-hidden">
          <div
            className="h-full bg-gradient-to-r from-accent-cyan to-accent-amber rounded-full transition-all duration-700"
            style={{ width: `${(earned.length / Math.max(achievements.length, 1)) * 100}%` }}
          />
        </div>
      </div>

      {/* Earned Achievements */}
      {earned.length > 0 && (
        <div>
          <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
            <Star size={18} className="text-accent-amber" /> Unlocked Achievements
          </h2>
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {earned.map(a => {
              const meta = ACHIEVEMENT_META[a.key] || {}
              const Icon = meta.icon || Award
              return (
                <div key={a.key} className={`glass-card p-5 border ${meta.border || 'border-surface-700'} hover:scale-[1.02] transition-all`}>
                  <div className="flex items-start gap-3">
                    <div className={`w-12 h-12 rounded-xl ${meta.bg} flex items-center justify-center shrink-0`}>
                      <Icon size={24} className={meta.color} />
                    </div>
                    <div className="flex-1 min-w-0">
                      <h3 className="text-sm font-semibold text-white">{a.label}</h3>
                      <p className="text-xs text-surface-500 mt-0.5">{meta.desc}</p>
                      <p className="text-[10px] text-surface-600 mt-1.5 flex items-center gap-1">
                        <Clock size={10} />
                        {a.earned_at ? new Date(a.earned_at).toLocaleDateString() : 'Earned'}
                      </p>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Locked Achievements */}
      {locked.length > 0 && (
        <div>
          <h2 className="text-lg font-semibold text-surface-400 mb-4 flex items-center gap-2">
            <Shield size={18} /> Locked Achievements
          </h2>
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {locked.map(a => {
              const meta = ACHIEVEMENT_META[a.key] || {}
              const Icon = meta.icon || Award
              return (
                <div key={a.key} className="glass-card p-5 opacity-50 hover:opacity-70 transition-opacity">
                  <div className="flex items-start gap-3">
                    <div className="w-12 h-12 rounded-xl bg-surface-800 flex items-center justify-center shrink-0">
                      <Icon size={24} className="text-surface-600" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <h3 className="text-sm font-semibold text-surface-500">{a.label}</h3>
                      <p className="text-xs text-surface-600 mt-0.5">{meta.desc}</p>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}
