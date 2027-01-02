import axios from 'axios'
import { useAuthStore } from '../store/authStore'

// Plain axios (not ../api/client) so these calls can never recurse into the
// 401-refresh interceptor that itself depends on ensureDesktopSession().
const http = axios.create({
  baseURL: '/api/desktop',
  timeout: 15000,
  withCredentials: true,
  headers: { 'X-Requested-With': 'XMLHttpRequest' },
})

export const desktopApi = {
  questionPacks: () => http.get('/question-packs/').then((r) => r.data),
  questionPack: (id) => http.get(`/question-packs/${id}/`).then((r) => r.data),
  saveQuestionPack: (body) => http.post('/question-packs/', body).then((r) => r.data),
  deleteQuestionPack: (id) => http.delete(`/question-packs/${id}/`).then((r) => r.data),
  questionQuiz: (id, params) => http.get(`/question-packs/${id}/quiz/`, { params }).then((r) => r.data),
  gradeQuestions: (id, answers) => http.post(`/question-packs/${id}/quiz/`, { answers }).then((r) => r.data),
  status: () => http.get('/status/').then((r) => r.data),
  erasePending: () => http.get('/erase/').then((r) => r.data),
  erase: (body) => http.post('/erase/', body).then((r) => r.data),
  started: () => http.post('/started/'),
  probe: () => http.get('/probe/', { timeout: 30000 }).then((r) => r.data),
  getSetup: () => http.get('/setup/').then((r) => r.data),
  saveSetup: (patch) => http.post('/setup/', patch).then((r) => r.data),
  ollamaStatus: () => http.get('/ollama/status/', { timeout: 20000 }).then((r) => r.data),
  ollamaSetup: (model) => http.post('/ollama/setup/', { model }, { timeout: 30000 }).then((r) => r.data),
  ollamaStart: () => http.post('/ollama/start/', null, { timeout: 40000 }).then((r) => r.data),
  ollamaPull: (model) => http.post('/ollama/pull/', { model }).then((r) => r.data),
  downloads: () => http.get('/downloads/', { timeout: 30000 }).then((r) => r.data),
  removeDownloads: (ids) => http.post('/downloads/', { ids }, { timeout: 90000 }).then((r) => r.data),
  allDownloads: () => http.get('/downloads/', { params: { scope: 'all' }, timeout: 30000 }).then((r) => r.data),
  components: () => http.get('/components/', { timeout: 30000 }).then((r) => r.data),
  installComponent: (id) => http.post('/components/', { id }).then((r) => r.data),
  storage: () => http.get('/storage/', { timeout: 60000 }).then((r) => r.data),
  clearHistory: (ids) => http.post('/storage/', { clear: ids }, { timeout: 180000 }).then((r) => r.data),
  removeFromAllDownloads: (ids) => http.post('/downloads/', { ids, scope: 'all' }, { timeout: 90000 }).then((r) => r.data),
  job: (id) => http.get(`/jobs/${id}/`).then((r) => r.data),
  cancelJob: (id) => http.post(`/jobs/${id}/cancel/`).then((r) => r.data),
  updates: () => http.get('/updates/', { timeout: 20000 }).then((r) => r.data),
  checkUpdates: () => http.post('/updates/', null, { timeout: 30000 }).then((r) => r.data),
  installPack: (id) => http.post('/updates/install-pack/', { id }).then((r) => r.data),
  removePack: (id) => http.post('/updates/remove-pack/', { id }).then((r) => r.data),
  connectivity: () => http.get('/connectivity/', { timeout: 12000 }).then((r) => r.data),
  downloadApp: (version) => http.post('/updates/download-app/', version ? { version } : {}).then((r) => r.data),
  openInstaller: () => http.post('/updates/open-installer/').then((r) => r.data),
  catalog: () => http.get('/catalog/').then((r) => r.data),
  refreshCatalog: () => http.post('/catalog/').then((r) => r.data),
  getUiState: () => http.get('/ui-state/').then((r) => r.data),
  saveUiState: (values) => http.put('/ui-state/', { values }).then((r) => r.data),
  workspaces: () => http.get('/workspaces/').then((r) => r.data),
  createWorkspace: (name) => http.post('/workspaces/', { name }).then((r) => r.data),
  updateWorkspace: (id, patch) => http.patch(`/workspaces/${id}/`, patch).then((r) => r.data),
  deleteWorkspace: (id) => http.delete(`/workspaces/${id}/`),
  openWorkspace: (id) => http.post(`/workspaces/${id}/open/`).then((r) => r.data),
  exportLab: (id, sessionId) => http.post(`/workspaces/${id}/export-lab/`, { session_id: sessionId }, { timeout: 60000 }).then((r) => r.data),
  diagnostics: () => http.get('/diagnostics/').then((r) => r.data),
  exportBackup: () => http.get('/backup/', { timeout: 60000 }).then((r) => r.data),
  restoreBackup: (data) => http.post('/backup/', data, { timeout: 120000 }).then((r) => r.data),
  backups: () => http.get('/backups/').then((r) => r.data),
  backupAction: (body) => http.post('/backups/', body, { timeout: 120000 }).then((r) => r.data),
}

let sessionPromise = null

/** Sign the SPA in as the single local learner. Single-flight: concurrent 401s share one call. */
export function ensureDesktopSession() {
  if (!sessionPromise) {
    sessionPromise = http
      .post('/session/')
      .then(({ data }) => {
        useAuthStore.getState().setAuth(data.user, data.access, data.refresh)
        return data
      })
      .finally(() => { sessionPromise = null })
  }
  return sessionPromise
}

/** Poll a background job until it finishes. onProgress receives each snapshot. */
export async function waitForJob(id, onProgress, { intervalMs = 700, signal } = {}) {
  for (;;) {
    if (signal?.aborted) throw new Error('cancelled')
    const job = await desktopApi.job(id)
    onProgress?.(job)
    if (job.state === 'done' || job.state === 'cancelled') return job
    if (job.state === 'error') throw new Error(job.error || 'Failed')
    await new Promise((r) => setTimeout(r, intervalMs))
  }
}

export function openExternal(url) {
  if (typeof url === 'string' && url.startsWith('https://')) {
    window.open(url, '_blank', 'noopener,noreferrer')
  }
}

export function errMsg(e, fallback = 'Something went wrong') {
  return e?.response?.data?.error || e?.message || fallback
}
