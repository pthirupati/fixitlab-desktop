import api from './client'
import { forgetDirectoryAccount } from './directoryAccount'

// Thin client for the server-authoritative Dell EMC Unisphere / PowerMax engine
// (backend apps/vmware_sim/dellemc_engine.py, routes under /vmware/dellemc/...). Every console control sends one
// named action; the backend validates it and decides the outcome.
const base = (sessionId) => `/vmware/dellemc/sessions/${sessionId}`

export const dellemcApi = {
  getState(sessionId, scenarioSlug = '') {
    const q = scenarioSlug ? `?scenario=${encodeURIComponent(scenarioSlug)}` : ''
    return api.get(`${base(sessionId)}${q}`, { silentError: true }).then((r) => r.data)
  },
  action(sessionId, action, payload = {}) {
    return api.post(`${base(sessionId)}/action/`, { action, payload }).then((r) => r.data)
  },
  release(sessionId) {
    return api.post(`${base(sessionId)}/release/`, {}).then((r) => r.data)
  },
  login(sessionId) {
    forgetDirectoryAccount('dellemc', sessionId)
    return dellemcApi.action(sessionId, 'login', { user: 'admin' })
  },
}

export default dellemcApi
