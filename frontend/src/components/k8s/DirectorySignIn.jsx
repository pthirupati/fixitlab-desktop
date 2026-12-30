import { useEffect, useState } from 'react'
import { k8sApi, WORKSPACE_ID } from '../../api/k8s'
import { itsmApi } from '../../api/itsm'

/** Use your own cluster as an account of a running lab's company directory: its groups decide the role. */
export default function DirectorySignIn() {
  const [labs, setLabs] = useState([])
  const [identity, setIdentity] = useState(null)
  const [lab, setLab] = useState('')
  const [user, setUser] = useState('')
  const [message, setMessage] = useState('')

  useEffect(() => {
    let alive = true
    Promise.resolve(itsmApi.getCompany()).then((r) => { if (alive) setLabs(r?.data?.labs || []) }).catch(() => {})
    Promise.resolve(k8sApi.getState(WORKSPACE_ID)).then((d) => { if (alive) setIdentity(d?.identity || null) }).catch(() => {})
    return () => { alive = false }
  }, [])

  const send = async (action, payload) => {
    try {
      const res = await k8sApi.action(WORKSPACE_ID, action, payload)
      setMessage(res?.message || res?.error || '')
      setIdentity(res?.state?.identity || null)
    } catch (e) {
      setMessage(e?.response?.data?.error || 'Sign-in failed')
    }
  }

  if (!identity && !labs.length) return null
  return (
    <div className="flex gap-2 flex-wrap items-center text-xs text-surface-300 pb-2" data-testid="directory-sign-in">
      {identity ? (
        <>
          <span>Signed in as {identity.user} ({identity.role})</span>
          <button type="button" className="btn-secondary text-xs" onClick={() => send('sign_out', {})}>Sign out</button>
        </>
      ) : (
        <form className="flex gap-2 flex-wrap items-center" onSubmit={(e) => { e.preventDefault(); send('sign_in', { session_id: lab || labs[0].session_id, user }) }}>
          <span>You are the cluster administrator. Sign in with a directory account of</span>
          <select aria-label="Lab whose directory to use" className="input-field text-xs py-1 !w-auto min-w-0 max-w-[260px]" value={lab} onChange={(e) => setLab(e.target.value)}>
            {labs.map((l) => <option key={l.session_id} value={l.session_id}>{l.title}</option>)}
          </select>
          <input aria-label="Directory account" className="input-field text-xs py-1 !w-36" placeholder="account" value={user} onChange={(e) => setUser(e.target.value)} />
          <button type="submit" className="btn-secondary text-xs" disabled={!user}>Sign in</button>
        </form>
      )}
      {message && <span role="status">{message}</span>}
    </div>
  )
}
