import api from './client'
import { forgetDirectoryAccount } from './directoryAccount'

const base = (sessionId) => `/vmware/openstack/sessions/${sessionId}`

// Identity the console acts as (Keystone user + project scope). Merged into every action so a lab can be worked
// as admin, as deploy-bot in `payments`, or as alice in `analytics`, exactly like --os-username/--os-project-name.
let identity = { as_user: '', as_project: '' }

export const openstackApi = {
  setIdentity(user, project) {
    identity = { as_user: user || '', as_project: project || '' }
  },
  getIdentity() {
    return identity
  },
  getState(sessionId, scenarioSlug = '') {
    const q = scenarioSlug ? `?scenario=${encodeURIComponent(scenarioSlug)}` : ''
    return api.get(`${base(sessionId)}${q}`, { silentError: true }).then((r) => r.data)
  },
  action(sessionId, action, payload = {}) {
    const scoped = { ...payload }
    if (identity.as_user && !scoped.as_user) scoped.as_user = identity.as_user
    if (identity.as_project && !scoped.as_project) scoped.as_project = identity.as_project
    return api.post(`${base(sessionId)}/action/`, { action, payload: scoped }).then((r) => r.data)
  },
  release(sessionId) {
    return api.post(`${base(sessionId)}/release/`, {}).then((r) => r.data)
  },
  /** Run one `openstack ...` / ping / ssh / curl line. Failures (HTTP 400) still carry stdout/stderr. */
  cli(sessionId, command) {
    return openstackApi.action(sessionId, 'cli', { command }).catch((e) => e?.response?.data || { ok: false, rc: 1, stderr: 'request failed', stdout: '' })
  },
  login(sessionId, user = 'admin') {
    forgetDirectoryAccount('openstack', sessionId)
    return openstackApi.action(sessionId, 'login', { user })
  },
  startInstance(sessionId, name) {
    return openstackApi.action(sessionId, 'start_instance', { name })
  },
  stopInstance(sessionId, name) {
    return openstackApi.action(sessionId, 'stop_instance', { name })
  },
  createInstance(sessionId, payload) {
    return openstackApi.action(sessionId, 'create_instance', payload)
  },
  attachVolume(sessionId, volumeName, instanceName) {
    return openstackApi.action(sessionId, 'attach_volume', {
      name: volumeName, instance: instanceName,
    })
  },
  resizeInstance(sessionId, name, flavor) {
    return openstackApi.action(sessionId, 'resize_instance', { name, flavor })
  },
}
