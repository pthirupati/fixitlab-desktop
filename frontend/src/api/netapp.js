import api from './client'
import { forgetDirectoryAccount } from './directoryAccount'

// Thin client for the server-authoritative NetApp ONTAP System Manager engine
// (backend apps/vmware_sim/netapp_engine.py, routes under /vmware/netapp/...).
const base = (sessionId) => `/vmware/netapp/sessions/${sessionId}`

export const netappApi = {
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
    forgetDirectoryAccount('netapp', sessionId)
    return netappApi.action(sessionId, 'login', { user: 'admin' })
  },
  createVolume(sessionId, name, svm, aggregate, sizeGb) {
    return netappApi.action(sessionId, 'create_volume', { name, svm, aggregate, size_gb: sizeGb })
  },
  resizeVolume(sessionId, name, sizeGb) {
    return netappApi.action(sessionId, 'resize_volume', { name, size_gb: sizeGb })
  },
  createSnapmirror(sessionId, source, destination) {
    return netappApi.action(sessionId, 'create_snapmirror', { source, destination })
  },
  breakMirror(sessionId, id) {
    return netappApi.action(sessionId, 'break_mirror', { id })
  },
  createExport(sessionId, volume, clients, policy = 'default', rules = 'rw') {
    return netappApi.action(sessionId, 'create_export', { volume, clients, policy, rules })
  },
  mountLun(sessionId, path, initiator) {
    return netappApi.action(sessionId, 'mount_lun', { path, initiator })
  },
  takeSnapshot(sessionId, volume, name) {
    return netappApi.action(sessionId, 'take_snapshot', { volume, name })
  },
  createQtree(sessionId, volume, name) {
    return netappApi.action(sessionId, 'create_qtree', { volume, name })
  },
  offlineVolume(sessionId, name) {
    return netappApi.action(sessionId, 'offline_volume', { name })
  },
  onlineVolume(sessionId, name) {
    return netappApi.action(sessionId, 'online_volume', { name })
  },
  createLun(sessionId, volume, sizeGb, path) {
    return netappApi.action(sessionId, 'create_lun', { volume, size_gb: sizeGb, path })
  },
  startSvm(sessionId, name) {
    return netappApi.action(sessionId, 'start_svm', { name })
  },
  enableProtocol(sessionId, svm, protocol) {
    return netappApi.action(sessionId, 'enable_protocol', { svm, protocol })
  },
  deleteSnapshot(sessionId, volume, name) {
    return netappApi.action(sessionId, 'delete_snapshot', { volume, name })
  },
  deleteVolume(sessionId, name) {
    return netappApi.action(sessionId, 'delete_volume', { name })
  },
  testMount(sessionId, volume, host = 'app01', mode = 'rw') {
    return netappApi.action(sessionId, 'test_mount', { host, volume, mode })
  },
  createExportPolicy(sessionId, svm, name) {
    return netappApi.action(sessionId, 'create_export_policy', { svm, name })
  },
  addExportRule(sessionId, payload) {
    return netappApi.action(sessionId, 'add_export_rule', payload)
  },
  modifyExportRule(sessionId, payload) {
    return netappApi.action(sessionId, 'modify_export_rule', payload)
  },
  deleteExportRule(sessionId, svm, policy, index) {
    return netappApi.action(sessionId, 'delete_export_rule', { svm, policy, index })
  },
  reorderExportRule(sessionId, svm, policy, index, newIndex) {
    return netappApi.action(sessionId, 'reorder_export_rule', { svm, policy, index, new_index: newIndex })
  },
  assignExportPolicy(sessionId, volume, policy) {
    return netappApi.action(sessionId, 'assign_export_policy', { volume, policy })
  },
  createIgroup(sessionId, payload) {
    return netappApi.action(sessionId, 'create_igroup', payload)
  },
  addInitiator(sessionId, igroup, initiator) {
    return netappApi.action(sessionId, 'add_initiator', { igroup, initiator })
  },
  removeInitiator(sessionId, igroup, initiator) {
    return netappApi.action(sessionId, 'remove_initiator', { igroup, initiator })
  },
  deleteIgroup(sessionId, igroup) {
    return netappApi.action(sessionId, 'delete_igroup', { igroup })
  },
  mapLun(sessionId, path, igroup) {
    return netappApi.action(sessionId, 'map_lun', { path, igroup })
  },
  unmapLun(sessionId, path, igroup) {
    return netappApi.action(sessionId, 'unmap_lun', { path, igroup })
  },
  createCifsServer(sessionId, svm, name, domain) {
    return netappApi.action(sessionId, 'create_cifs_server', { svm, name, domain })
  },
  createCifsShare(sessionId, svm, name, volume) {
    return netappApi.action(sessionId, 'create_cifs_share', { svm, name, volume })
  },
  deleteCifsShare(sessionId, svm, name) {
    return netappApi.action(sessionId, 'delete_cifs_share', { svm, name })
  },
  setShareAcl(sessionId, svm, name, principal, permission, remove = false) {
    return netappApi.action(sessionId, 'set_share_acl', { svm, name, principal, permission, remove })
  },
  testShareAccess(sessionId, svm, name, user, permission = 'Change') {
    return netappApi.action(sessionId, 'test_share_access', { svm, name, user, permission })
  },
  createQosPolicy(sessionId, svm, name, maxIops) {
    return netappApi.action(sessionId, 'create_qos_policy', { svm, name, max_iops: maxIops })
  },
  modifyQosPolicy(sessionId, svm, name, maxIops) {
    return netappApi.action(sessionId, 'modify_qos_policy', { svm, name, max_iops: maxIops })
  },
  assignQos(sessionId, volume, policy) {
    return netappApi.action(sessionId, 'assign_qos', { volume, policy })
  },
  setLifStatus(sessionId, name, status) {
    return netappApi.action(sessionId, 'set_lif_status', { name, status })
  },
  resyncMirror(sessionId, id) {
    return netappApi.action(sessionId, 'resync_mirror', { id })
  },
  createFlexgroup(sessionId, payload = {}) {
    return netappApi.action(sessionId, 'create_flexgroup', payload)
  },
}

export default netappApi
