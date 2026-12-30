import api from './client'

// Signing a console in as an account of the lab's company directory (Active Directory). The server gate
// (apps/vmware_sim/company_gate.py) reads the account from the console's `login` action, refuses disabled and locked
// accounts, and limits later actions to what the account's groups allow.

// The console's own account, used to leave a directory account again. vSphere ("") has no login of its own.
const OWN_ACCOUNT = {
  '': 'administrator@vsphere.local',
  aws: 'root',
  azure: 'admin@fixitlab.onmicrosoft.com',
  gcp: 'admin@fixitlab.io',
  soc: 'analyst',
  peoplesoft: 'PS',
}

const key = (consoleName, sessionId) => `fixitlab_directory_${consoleName || 'vsphere'}_${sessionId}`

export function signedInAccount(consoleName, sessionId) {
  try { return sessionStorage.getItem(key(consoleName, sessionId)) || '' } catch { return '' }
}

export function forgetDirectoryAccount(consoleName, sessionId) {
  try { sessionStorage.removeItem(key(consoleName, sessionId)) } catch { /* storage disabled */ }
}

function send(consoleName, sessionId, action, payload) {
  const prefix = consoleName ? `${consoleName}/` : ''
  return api
    .post(`/vmware/${prefix}sessions/${sessionId}/action/`, { action, payload }, { silentError: true })
    .then((r) => r.data)
}

// PeopleSoft calls the account an operator ID (`oprid`); the server gate reads `user`.
const credentials = (consoleName, user) => (consoleName === 'peoplesoft' ? { user, oprid: user } : { user })

const errorText = (e, fallback) => e?.response?.data?.error || fallback

export async function directorySignIn(consoleName, sessionId, user) {
  try {
    const res = await send(consoleName, sessionId, 'login', credentials(consoleName, user))
    if (res?.ok === false) return { ok: false, message: res.error || 'Sign-in failed' }
    try { sessionStorage.setItem(key(consoleName, sessionId), user) } catch { /* storage disabled */ }
    return { ok: true, message: `Signed in as ${user}. If the lab's directory has this account, its groups decide what it may do.` }
  } catch (e) {
    const message = errorText(e, 'Sign-in failed')
    // A console without a sign-in of its own answers "Unknown action" for a name the directory does not have.
    return { ok: false, message: /unknown action/i.test(message) ? `${user} is not an account in this lab's directory.` : message }
  }
}

export async function directorySignOut(consoleName, sessionId) {
  const own = OWN_ACCOUNT[consoleName] || 'admin'
  for (const [action, payload] of [['login', credentials(consoleName, own)], ['logout', {}]]) {
    try {
      const res = await send(consoleName, sessionId, action, payload)
      if (res?.ok === false) continue
      forgetDirectoryAccount(consoleName, sessionId)
      return { ok: true, message: 'Signed out of the directory account.' }
    } catch { /* try the next way */ }
  }
  return { ok: false, message: 'This console cannot sign out of a directory account yet. It stays in force until the lab ends.' }
}
