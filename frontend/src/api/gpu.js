import api from './client'

const base = (sessionId) => `/vmware/gpu/sessions/${sessionId}`

/** GPU node / AI-infrastructure labs: every change goes through a typed command line or a file save; there are no one-click fixes. */
export const gpuApi = {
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
  /** One typed command line (nvidia-smi, docker, kubectl, systemctl, vllm, ...) run by the node model. */
  editorSave(sessionId, payload) {
    return gpuApi.action(sessionId, 'editor_save', payload)
  },
  cli(sessionId, line) {
    return gpuApi.action(sessionId, 'cli', { line })
  },
  /** Save a configuration file of the node (unit files, env files, manifests, daemon.json ...). */
  writeFile(sessionId, path, content) {
    return gpuApi.action(sessionId, 'write_file', { path, content })
  },
}

export default gpuApi
