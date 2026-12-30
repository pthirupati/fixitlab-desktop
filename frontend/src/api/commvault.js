import api from './client'
import { forgetDirectoryAccount } from './directoryAccount'

// Thin client for the server-authoritative Commvault CommCell engine
// (backend apps/vmware_sim/commvault_engine.py, routes under /vmware/commvault/...).
const base = (sessionId) => `/vmware/commvault/sessions/${sessionId}`

export const commvaultApi = {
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
    forgetDirectoryAccount('commvault', sessionId)
    return commvaultApi.action(sessionId, 'login', { user: 'admin' })
  },
  runBackup(sessionId, client, type = 'Full') {
    return commvaultApi.action(sessionId, 'run_backup', { client, type })
  },
  // opts: { recovery_point, copy } — omitted fields use the engine defaults (newest point, primary copy).
  runRestore(sessionId, client, opts = {}) {
    return commvaultApi.action(sessionId, 'run_restore', { client, ...opts })
  },
  // payload: { client, recovery_point?, name?, datastore_id?, overwrite? } — creates the VM in the linked vCenter when the job completes.
  restoreVm(sessionId, payload) {
    return commvaultApi.action(sessionId, 'restore_vm', payload)
  },
  vsaAddVm(sessionId, client) {
    return commvaultApi.action(sessionId, 'vsa_add_vm', { client })
  },
  restartClientServices(sessionId, client) {
    return commvaultApi.action(sessionId, 'restart_client_services', { client })
  },
  expandLibrary(sessionId, name, addGb) {
    return commvaultApi.action(sessionId, 'expand_library', { name, add_gb: addGb })
  },
  createSubclient(sessionId, client, name, policy, content) {
    return commvaultApi.action(sessionId, 'create_subclient', { client, name, policy, content })
  },
  addClient(sessionId, name, os, ip) {
    return commvaultApi.action(sessionId, 'add_client', { name, os, ip })
  },
  enablePolicy(sessionId, name) {
    return commvaultApi.action(sessionId, 'enable_policy', { name })
  },
  setRetention(sessionId, name, retentionDays) {
    return commvaultApi.action(sessionId, 'set_retention', { name, retention_days: retentionDays })
  },
  killJob(sessionId, jobId) {
    return commvaultApi.action(sessionId, 'kill_job', { job_id: jobId })
  },
  enableSchedule(sessionId, name) {
    return commvaultApi.action(sessionId, 'enable_schedule', { name })
  },
  createSchedule(sessionId, payload) {
    return commvaultApi.action(sessionId, 'create_schedule', payload)
  },
  runAuxCopy(sessionId, name) {
    return commvaultApi.action(sessionId, 'run_aux_copy', { name })
  },
  addMediaAgent(sessionId, name, os = 'Linux') {
    return commvaultApi.action(sessionId, 'add_media_agent', { name, os })
  },
  createLibrary(sessionId, name, type = 'Disk', capacityGb = 1000) {
    return commvaultApi.action(sessionId, 'create_library', { name, type, capacity_gb: capacityGb })
  },
  enableRansomwareProtection(sessionId, client) {
    return commvaultApi.action(sessionId, 'enable_ransomware_protection', { client })
  },
  createK8sBackup(sessionId, payload = {}) {
    return commvaultApi.action(sessionId, 'create_k8s_backup', payload)
  },
  createPlan(sessionId, payload = {}) {
    return commvaultApi.action(sessionId, 'create_plan', payload)
  },
  runCustomReport(sessionId, payload = {}) {
    return commvaultApi.action(sessionId, 'run_custom_report', payload)
  },
  registerSaasApp(sessionId, payload = {}) {
    return commvaultApi.action(sessionId, 'register_saas_app', payload)
  },

}

export default commvaultApi
