import api from './client'

/** Capstone projects catalog — audit §C3 browse surface. */
export const projectApi = {
  async list(params = {}) {
    const { data } = await api.get('/projects/', { params, silentError: true })
    return data // { projects, count }
  },

  async get(slug) {
    const { data } = await api.get(`/projects/${slug}/`, { silentError: true })
    return data
  },

  async start(projectId, stageId) {
    const { data } = await api.post(`/projects/${projectId}/start/`, stageId ? { stage_id: stageId } : {})
    return data
  },

  /** `patch` is {status, notes}, or a FormData with a screenshot. */
  async updateTask(projectId, taskId, patch) {
    const { data } = await api.post(`/projects/${projectId}/tasks/${taskId}/update/`, patch, {
      silentError: true,
      ...(patch instanceof FormData ? { headers: { 'Content-Type': 'multipart/form-data' } } : {}),
    })
    return data
  },
}
