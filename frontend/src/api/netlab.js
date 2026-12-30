import api from './client'

const base = (sessionId) => `/vmware/netlab/sessions/${sessionId}`

export const netlabApi = {
  getState(sessionId, scenarioSlug = '') {
    const q = scenarioSlug ? `?scenario=${encodeURIComponent(scenarioSlug)}` : ''
    return api.get(`${base(sessionId)}${q}`, { silentError: true }).then((r) => r.data)
  },
  action(sessionId, action, payload = {}) {
    return api.post(`${base(sessionId)}/action/`, { action, payload }, { silentError: true }).then((r) => r.data)
  },
  release(sessionId) {
    return api.post(`${base(sessionId)}/release/`, {}, { silentError: true }).then((r) => r.data).catch(() => ({ released: true }))
  },
  /** One typed console line on one device (IOS-style on routers/switches, Linux on hosts). The engine answers with the real output. */
  editorSave(sessionId, payload) {
    return netlabApi.action(sessionId, 'editor_save', payload)
  },
  cli(sessionId, device, line) {
    return netlabApi.action(sessionId, 'cli', { device, line })
  },
  /** Tab completion for the console line: {completions: [...], line} computed by the engine's own command tables. */
  complete(sessionId, device, line) {
    return netlabApi.action(sessionId, 'complete', { device, line })
  },
  /** Free-play only: replace the sandbox with a containerlab `.clab.yml` topology. */
  importClab(sessionId, yaml) {
    return netlabApi.action(sessionId, 'import_clab', { yaml })
  },
  /** Free-play only: put the sandbox back. Graded labs refuse it. */
  reset(sessionId) {
    return netlabApi.action(sessionId, 'reset', {})
  },
}
