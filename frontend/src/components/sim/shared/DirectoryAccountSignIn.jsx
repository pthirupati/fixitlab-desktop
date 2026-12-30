import { useState } from 'react'
import { createPortal } from 'react-dom'
import { UserRound } from 'lucide-react'
import { useDialogProps } from '../../../hooks/useDialogProps'
import { directorySignIn, directorySignOut, signedInAccount } from '../../../api/directoryAccount'

/** Console toolbar control: work in this lab console as an account of the company directory. */
export default function DirectoryAccountSignIn({ console: consoleName, sessionId }) {
  const [open, setOpen] = useState(false)
  if (!sessionId) return null
  const account = signedInAccount(consoleName, sessionId)
  return (
    <>
      <button type="button" className="lab-chrome-btn" onClick={() => setOpen(true)}>
        <UserRound size={13} /> {account ? `Directory: ${account}` : 'Directory account'}
      </button>
      {open && createPortal(
        <SignInDialog consoleName={consoleName} sessionId={sessionId} onClose={() => setOpen(false)} />,
        document.body,
      )}
    </>
  )
}

function SignInDialog({ consoleName, sessionId, onClose }) {
  const dialog = useDialogProps('Directory account', onClose)
  const [user, setUser] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const account = signedInAccount(consoleName, sessionId)

  const run = async (call) => {
    setBusy(true)
    const res = await call()
    setMessage(res.message)
    setBusy(false)
  }

  return (
    <div className="fixed inset-0 z-[200] flex items-center justify-center bg-black/60 p-4">
      <div {...dialog} className="w-full max-w-sm rounded-lg bg-white p-4 text-sm text-slate-800 shadow-2xl">
        <h2 className="text-base font-semibold text-slate-900">Directory account</h2>
        <p className="mt-1 text-xs text-slate-600">
          {account
            ? `This console is signed in as ${account}.`
            : 'Sign in with an account of the lab\'s company directory. Disabled and locked accounts are refused.'}
        </p>
        <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); run(() => directorySignIn(consoleName, sessionId, user.trim())) }}>
          <input aria-label="Directory account name" className="min-w-0 flex-1 rounded border border-slate-300 bg-white px-2 py-1 text-slate-900"
            placeholder="account" autoComplete="off" value={user} onChange={(e) => setUser(e.target.value)} />
          <button type="submit" className="rounded bg-slate-900 px-3 py-1 text-white disabled:opacity-50" disabled={busy || !user.trim()}>Sign in</button>
        </form>
        {message && <p role="status" className="mt-2 text-xs text-slate-700">{message}</p>}
        <div className="mt-3 flex justify-end gap-2">
          {account && (
            <button type="button" className="rounded border border-slate-300 px-3 py-1 disabled:opacity-50" disabled={busy}
              onClick={() => run(() => directorySignOut(consoleName, sessionId))}>Sign out</button>
          )}
          <button type="button" className="rounded border border-slate-300 px-3 py-1" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  )
}
