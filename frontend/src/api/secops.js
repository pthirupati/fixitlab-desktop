import api, { TIMEOUTS } from './client'

// Security workbench (security + devsecops-supplychain labs). Session-scoped like the other simulators; the backend mounts it
// under /api/vmware/secops/ (the vmware_sim app owns the engines).
const base = (sessionId) => `/vmware/secops/sessions/${sessionId}`

export const secopsApi = {
  getState(sessionId, scenarioSlug = '') {
    const q = scenarioSlug ? `?scenario=${encodeURIComponent(scenarioSlug)}` : ''
    return api.get(`${base(sessionId)}/${q}`, { silentError: true, timeout: TIMEOUTS.sandbox }).then((r) => r.data)
  },
  action(sessionId, action, payload = {}) {
    return api.post(`${base(sessionId)}/action/`, { action, payload }, { silentError: true, timeout: TIMEOUTS.sandbox })
      .then((r) => r.data)
      .catch((err) => {
        // A 400 that carries an error message is the engine refusing the request (read-only file, unknown command): show it.
        if (err?.response?.status === 400 && err.response.data?.error) return { ok: false, error: err.response.data.error }
        throw err
      })
  },
  saveFiles(sessionId, files, activeFile) {
    return secopsApi.action(sessionId, 'save_files', { files, active_file: activeFile })
  },
  deleteFile(sessionId, path) {
    return secopsApi.action(sessionId, 'delete_file', { path })
  },
  run(sessionId, command) {
    return secopsApi.action(sessionId, 'run', { command })
  },
  release(sessionId) {
    return api.post(`${base(sessionId)}/release/`, {}, { silentError: true }).then((r) => r.data).catch(() => ({ released: true }))
  },
}
