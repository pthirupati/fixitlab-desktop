import api from './client'

// Session-scoped calls (mounted under /api/vmware/nmap/). There is no demo sandbox for this
// console, so a refused or expired session comes back as a readable result, not a second 404.
const SESSION_GONE = 'This lab session is no longer running. Start the lab again.'

async function getState(sessionId, scenario) {
  const params = scenario ? { scenario } : undefined
  const { data } = await api.get(`/vmware/nmap/sessions/${sessionId}/`, { params, silentError: true })
  return data
}

async function sessionAction(sessionId, action, payload) {
  try {
    const { data } = await api.post(`/vmware/nmap/sessions/${sessionId}/action/`, { action, payload }, { silentError: true })
    return data
  } catch (err) {
    const { status, data } = err?.response || {}
    if (status !== 400 && status !== 403 && status !== 404) throw err
    // An engine refusal (bad filter, missing sudo, out-of-order finding) carries its own message.
    const refused = data?.error && data.error !== 'Lab session not running' && data.error !== 'Session not found'
    return { ...data, ok: false, error: refused ? data.error : SESSION_GONE }
  }
}

export const nmapApi = {
  getState: (sessionId, scenario = '') => getState(sessionId, scenario),
  action: (sessionId, action, payload = {}) => sessionAction(sessionId, action, payload),
  // Convenience wrapper for the most common action.
  scan: (sessionId, payload) => sessionAction(sessionId, 'scan', payload),
  release: (sessionId) => {
    if (!sessionId) return Promise.resolve({ released: true })
    return api.post(`/vmware/nmap/sessions/${sessionId}/release/`, {}, { silentError: true })
      .then(r => r.data)
      .catch(() => ({ released: true }))
  },
}
