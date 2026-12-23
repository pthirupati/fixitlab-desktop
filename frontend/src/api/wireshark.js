import api from './client'

// Session-scoped calls (mounted under /api/vmware/wireshark/). There is no demo sandbox for this
// console, so a refused or expired session comes back as a readable result, not a second 404.
const SESSION_GONE = 'This lab session is no longer running. Start the lab again.'

async function getState(sessionId, scenario) {
  const params = scenario ? { scenario } : undefined
  const { data } = await api.get(`/vmware/wireshark/sessions/${sessionId}/`, { params, silentError: true })
  return data
}

async function sessionAction(sessionId, action, payload) {
  try {
    const { data } = await api.post(`/vmware/wireshark/sessions/${sessionId}/action/`, { action, payload }, { silentError: true })
    return data
  } catch (err) {
    const { status, data } = err?.response || {}
    if (status !== 400 && status !== 403 && status !== 404) throw err
    // An engine refusal (bad filter, missing sudo, out-of-order finding) carries its own message.
    const refused = data?.error && data.error !== 'Lab session not running' && data.error !== 'Session not found'
    return { ...data, ok: false, error: refused ? data.error : SESSION_GONE }
  }
}

export const wiresharkApi = {
  getState: (sessionId, scenario = '') => getState(sessionId, scenario),
  action: (sessionId, action, payload = {}) => sessionAction(sessionId, action, payload),
  setCaptureFilter: (sessionId, filter) => sessionAction(sessionId, 'set_capture_filter', { filter }),
  setDisplayFilter: (sessionId, filter) => sessionAction(sessionId, 'set_display_filter', { filter }),
  followStream: (sessionId, payload) => sessionAction(sessionId, 'follow_tcp_stream', payload),
  selectPacket: (sessionId, packetNo) => sessionAction(sessionId, 'select_packet', { packet_no: packetNo }),
  markPacket: (sessionId, packetNo) => sessionAction(sessionId, 'mark_packet', { packet_no: packetNo }),
  clearFilters: (sessionId) => sessionAction(sessionId, 'clear_filters', {}),
  refreshAnalysis: (sessionId) => sessionAction(sessionId, 'refresh_analysis', {}),
  // Statistics windows and the Findings panel (graded labs record what the learner concluded from the capture)
  statsConversations: (sessionId, type = 'tcp', limitToDisplayFilter = false) =>
    sessionAction(sessionId, 'stats_conversations', { type, limit_to_display_filter: limitToDisplayFilter }),
  statsIoGraph: (sessionId, { filter = '', interval = 1, metric = 'packets' } = {}) =>
    sessionAction(sessionId, 'stats_io_graph', { filter, interval, metric }),
  recordFinding: (sessionId, id, value) => sessionAction(sessionId, 'record_finding', { id, value }),
  clearFinding: (sessionId, id) => sessionAction(sessionId, 'clear_finding', { id }),
  release: (sessionId) => {
    if (!sessionId) return Promise.resolve({ released: true })
    return api.post(`/vmware/wireshark/sessions/${sessionId}/release/`, {}, { silentError: true })
      .then(r => r.data)
      .catch(() => ({ released: true }))
  },
}
