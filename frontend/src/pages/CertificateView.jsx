import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import { authApi } from '../api/auth'
import { certApi } from '../api/certifications'
import { interviewsApi } from '../api/interviews'
import { labApi } from '../api/labs'
import { useAuthStore } from '../store/authStore'
import { usePageTitle } from '../hooks/usePageTitle'

const PLACEHOLDER = 'FixItLab Learner'

/** The learner's name as set in their profile, or '' while it is still the built-in placeholder. */
export function holderName(user, fallback = '') {
  const own = `${user?.first_name || ''} ${user?.last_name || ''}`.trim()
  return [own, fallback].find((n) => n && n !== PLACEHOLDER && n !== user?.username) || ''
}

const LOADERS = {
  track: async (id) => {
    const found = (await certApi.myCertificates()).certificates?.find((c) => c.certificate_id === id)
    return found && {
      id: found.certificate_id, heading: found.track_name, holder: found.holder_name, issued: found.issued_at,
      statement: 'passed the timed practice exam for', detail: `Score ${found.score}%`,
      withdrawn: found.revoked,
    }
  },
  interview: async (id) => {
    const found = (await interviewsApi.listCertificates()).certificates?.find((c) => c.certificate_id === id)
    return found && {
      id: found.certificate_id, heading: found.technology_name, holder: found.holder_name, issued: found.issued_at,
      statement: 'cleared every round of a mock interview in',
      detail: `${found.rounds_cleared} rounds · Score ${Math.round(found.overall_score)}`,
    }
  },
  technology: async (slug) => {
    const data = await labApi.getAchievementsCertificate(slug)
    return data?.certificate_id && {
      id: data.certificate_id, heading: data.technology, holder: data.username, issued: data.issued_at || data.generated_at,
      statement: 'completed every scored lab in',
      detail: `${data.scenarios_completed} labs · Total score ${data.total_score}`,
    }
  },
}

// Only the certificate goes on paper, in dark ink on white whatever the app theme is.
const PRINT_CSS = `@media print {
  @page { size: landscape; margin: 12mm; }
  body * { visibility: hidden; }
  #certificate, #certificate * { visibility: visible; color: #111 !important; }
  #certificate { position: fixed; inset: 0; margin: 0; background: #fff !important; border-color: #111 !important; }
}`

export default function CertificateView() {
  const { kind, id } = useParams()
  const user = useAuthStore((s) => s.user)
  const [cert, setCert] = useState(null)
  const [state, setState] = useState('loading')
  const [name, setName] = useState('')
  usePageTitle(cert ? `Certificate: ${cert.heading}` : 'Certificate')

  const load = useCallback(() => {
    setState('loading')
    Promise.resolve(LOADERS[kind]?.(id))
      .then((found) => {
        if (!found) return setState('missing')
        setCert(found)
        setName(holderName(useAuthStore.getState().user, found.holder))
        return setState('ready')
      })
      .catch(() => setState('failed'))
  }, [kind, id])

  useEffect(() => { load() }, [load])

  const saveName = async () => {
    const [first, ...rest] = name.trim().split(/\s+/)
    try {
      await authApi.updateProfile({ first_name: first, last_name: rest.join(' ') })
      useAuthStore.setState({ user: { ...user, first_name: first, last_name: rest.join(' ') } })
      toast.success('Saved as your name.')
    } catch (e) {
      toast.error(e?.response?.data?.error || 'Your name could not be saved.')
    }
  }

  if (state === 'loading') return <p className="text-sm text-surface-400 p-8">Loading certificate…</p>
  if (state !== 'ready') {
    return (
      <div className="max-w-xl mx-auto p-8 space-y-4">
        <p role="alert" className="text-surface-300">
          {state === 'missing' ? 'That certificate is not on this computer.' : 'The certificate could not be loaded.'}
        </p>
        <div className="flex gap-3">
          {state === 'failed' && <button type="button" className="btn-primary text-sm" onClick={load}>Try again</button>}
          <Link to="/achievements" className="btn-secondary text-sm">All certificates</Link>
        </div>
      </div>
    )
  }

  return (
    <div className="max-w-3xl mx-auto space-y-5 pb-8">
      <style>{PRINT_CSS}</style>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs text-surface-400">
          Name on this certificate
          <input className="input-field !py-2 mt-1 block" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
        </label>
        <button type="button" className="btn-secondary text-sm" disabled={!name.trim()} onClick={saveName}>Save as my name</button>
        <button type="button" className="btn-primary text-sm" disabled={!name.trim()} onClick={() => window.print()}>
          Print or save as PDF
        </button>
      </div>
      {!name.trim() && <p className="text-xs text-accent-amber">Enter your name to print the certificate.</p>}

      <article id="certificate" className="rounded-2xl border-4 border-double border-accent-cyan bg-surface-900 px-10 py-14 text-center flex flex-col items-center justify-center">
        <p className="text-xs uppercase tracking-[0.35em] text-surface-400">FixItLab practice record</p>
        <p className="mt-8 text-sm text-surface-400">This records that</p>
        <p className="mt-2 font-display text-3xl font-semibold text-white">{name.trim() || 'Your name'}</p>
        <p className="mt-4 text-sm text-surface-400">{cert.statement}</p>
        <h1 className="mt-2 font-display text-2xl text-white">{cert.heading}</h1>
        <p className="mt-3 text-sm text-surface-300">{cert.detail}</p>
        {cert.withdrawn && <p className="mt-3 text-sm font-semibold text-accent-red">Withdrawn</p>}
        <p className="mt-10 text-xs text-surface-500">
          {cert.issued ? new Date(cert.issued).toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' }) : ''}
          {' · '}{cert.id}
        </p>
        <p className="mt-2 text-[11px] text-surface-500">
          Earned by practising on the holder&apos;s own computer. Not an accredited qualification and not verifiable online.
        </p>
      </article>
    </div>
  )
}
