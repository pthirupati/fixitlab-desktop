import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { loadLearnerPrefs, saveLearnerPrefs } from './learnerProfile'
import { loadNextLab, loadRoles } from './nextLab'

/**
 * One role, one lab, then the next. On Home it also asks for the role; after a solved lab (compact) it only
 * shows what comes next, and nothing when there is nothing to say.
 */
export default function NextLabCard({ compact = false }) {
  const [state, setState] = useState({ status: 'loading' })

  const load = useCallback(async () => {
    const prefs = await loadLearnerPrefs()
    if (prefs?.role) return { status: 'next', ...(await loadNextLab(prefs.role)) }
    return compact ? { status: 'none' } : { status: 'choose', prefs, roles: await loadRoles() }
  }, [compact])

  useEffect(() => {
    let active = true
    load().then((s) => { if (active) setState(s) }).catch(() => { if (active) setState({ status: 'failed' }) })
    return () => { active = false }
  }, [load])

  const choose = async (role) => {
    try {
      await saveLearnerPrefs({ experience: '', interests: [], ...state.prefs, role })
      setState(await load())
    } catch {
      setState({ status: 'failed' })
    }
  }

  if (state.status === 'loading' || state.status === 'none') return null
  if (state.status === 'failed') {
    return compact ? null : <p role="alert" className="text-sm text-amber-300 m-0">Your next lab could not be loaded.</p>
  }

  if (state.status === 'choose') {
    if (!state.roles.length) return null
    return (
      <section aria-labelledby="next-lab" className="glass-card p-5">
        <h2 id="next-lab" className="text-base font-bold text-white mt-0 mb-1">Start here: choose your role</h2>
        <p className="text-sm text-surface-400 mt-0 mb-3">You get one lab to begin with, then the next. You can change this on your profile.</p>
        <div className="flex flex-wrap gap-2">
          {state.roles.map((r) => (
            <button key={r.slug} type="button" onClick={() => choose(r.slug)} className="btn-secondary text-sm">{r.role_label}</button>
          ))}
        </div>
      </section>
    )
  }

  const { path, lab, position, total, solved } = state
  return (
    <section aria-labelledby="next-lab" className={compact ? 'border-t border-surface-800 pt-4' : 'glass-card p-5'}>
      <h2 id="next-lab" className="text-base font-bold text-white mt-0 mb-1">
        {!lab ? `${path.role}: every lab of the path is solved` : solved ? 'Your next lab' : 'Start here'}
      </h2>
      {lab && (
        <>
          <p className="text-sm text-surface-200 mt-0 mb-1">{lab.title}</p>
          <p className="text-xs text-surface-500 mt-0 mb-3">Lab {position} of {total} for {path.role}</p>
        </>
      )}
      <div className="flex flex-wrap gap-2">
        {lab && (
          <Link to={`/scenarios/${lab.slug}`} className="btn-primary text-sm inline-flex items-center gap-1.5">
            Open this lab <ArrowRight size={14} aria-hidden="true" />
          </Link>
        )}
        <Link to={`/journeys/${path.slug}`} className="btn-secondary text-sm">See the whole path</Link>
      </div>
    </section>
  )
}
