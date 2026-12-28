import api from './client'

/** Stands in for a lab session id to reach the learner's own cluster. */
export const WORKSPACE_ID = 'workspace'

const base = (sessionId) => (sessionId === WORKSPACE_ID ? '/vmware/k8s/workspace' : `/vmware/k8s/sessions/${sessionId}`)

export const k8sApi = {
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
  /** Lab console sign-in is client-gated; engines do not yet expose a login verb. */
  login(_sessionId, user = 'admin') {
    return Promise.resolve({ ok: true, message: 'Signed in', user })
  },
  cordonNode(sessionId, name) {
    return k8sApi.action(sessionId, 'cordon_node', { name })
  },
  drainNode(sessionId, name, opts = {}) {
    return k8sApi.action(sessionId, 'drain_node', {
      name,
      ignore_daemonsets: !!opts.ignoreDaemonsets,
      delete_emptydir_data: !!opts.deleteEmptydirData,
      force: !!opts.force,
    })
  },
  uncordonNode(sessionId, name) {
    return k8sApi.action(sessionId, 'uncordon_node', { name })
  },
  deletePod(sessionId, name, namespace = '') {
    return k8sApi.action(sessionId, 'delete_pod', { name, namespace })
  },
  scaleDeployment(sessionId, name, replicas, namespace = 'production') {
    return k8sApi.action(sessionId, 'scale_deployment', { name, replicas, namespace })
  },
  createDeployment(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_deployment', payload)
  },
  deleteDeployment(sessionId, name, namespace = 'production') {
    return k8sApi.action(sessionId, 'delete_deployment', { name, namespace })
  },
  restartDeployment(sessionId, name, namespace = 'production') {
    return k8sApi.action(sessionId, 'restart_deployment', { name, namespace })
  },
  applyConfigMap(sessionId, name, data = {}, namespace = 'production') {
    return k8sApi.action(sessionId, 'apply_configmap', { name, data, namespace })
  },
  applySecret(sessionId, name, keys = [], namespace = 'production', type = 'Opaque') {
    return k8sApi.action(sessionId, 'apply_secret', { name, keys, namespace, type })
  },
  createNamespace(sessionId, name, labels = {}) {
    return k8sApi.action(sessionId, 'create_namespace', { name, labels })
  },
  deleteNamespace(sessionId, name) {
    return k8sApi.action(sessionId, 'delete_namespace', { name })
  },
  bindPvc(sessionId, name, namespace = 'production', volumeName = '') {
    return k8sApi.action(sessionId, 'bind_pvc', {
      name, namespace, ...(volumeName ? { volume_name: volumeName } : {}),
    })
  },
  createPvc(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_pvc', payload)
  },
  createService(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_service', payload)
  },
  patchResource(sessionId, kind, name, patch = {}, namespace = '') {
    return k8sApi.action(sessionId, 'patch_resource', { kind, name, patch, namespace })
  },
  createIngress(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_ingress', payload)
  },
  createNetworkPolicy(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_network_policy', payload)
  },
  helmInstall(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'helm_install', payload)
  },
  helmUpgrade(sessionId, name, payload = {}) {
    return k8sApi.action(sessionId, 'helm_upgrade', { name, ...payload })
  },
  helmRollback(sessionId, name) {
    return k8sApi.action(sessionId, 'helm_rollback', { name })
  },
  helmUninstall(sessionId, name) {
    return k8sApi.action(sessionId, 'helm_uninstall', { name })
  },
  createHpa(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_hpa', payload)
  },
  createRoleBinding(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_role_binding', payload)
  },
  createOpenShiftProject(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_openshift_project', payload)
  },
  createOpenShiftRoute(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'create_openshift_route', payload)
  },
  startOpenShiftBuild(sessionId, payload = {}) {
    return k8sApi.action(sessionId, 'start_openshift_build', payload)
  },
  /** Graded labs: one kubectl command line (or a heredoc manifest). Resolves to { output, exit_code, state }. */
  kubectl(sessionId, line) {
    return k8sApi.action(sessionId, 'kubectl', { line })
  },
  /** `kubectl apply -f -` for the manifest editor. */
  applyManifest(sessionId, text, namespace = '') {
    return k8sApi.action(sessionId, 'apply_manifest', { text, namespace })
  },
  /** YAML of a live object, ready to edit and apply. */
  getManifest(sessionId, kind, name, namespace = '') {
    return k8sApi.action(sessionId, 'get_manifest', { kind, name, namespace })
  },
  saveManifest(sessionId, name, text) {
    return k8sApi.action(sessionId, 'save_manifest', { name, text })
  },
  readManifest(sessionId, name) {
    return k8sApi.action(sessionId, 'read_manifest', { name })
  },
  deleteFile(sessionId, name) {
    return k8sApi.action(sessionId, 'delete_file', { name })
  },
  renameFile(sessionId, name, newName) {
    return k8sApi.action(sessionId, 'rename_file', { name, new_name: newName })
  },
  /** Lab Browser: one HTTP request into the simulated cluster. Resolves to { page }. */
  browse(sessionId, url, method = 'GET', body = '') {
    return k8sApi.action(sessionId, 'http_request', { url, method, ...(body ? { body } : {}) })
  },
  rolloutUndo(sessionId, name, namespace, revision) {
    return k8sApi.action(sessionId, 'rollout_undo', { name, namespace, ...(revision ? { revision } : {}) })
  },
  deleteResource(sessionId, kind, name, namespace = '') {
    return k8sApi.action(sessionId, 'delete_resource', { kind, name, namespace })
  },
}
