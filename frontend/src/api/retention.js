import api from './client'

/** Skill map, after-pass review, incident export and shift mode. All of it is read from the learner's own records. */
export const retentionApi = {
  async skills() {
    const { data } = await api.get('/progress/skill-map/', { silentError: true })
    return data // { graded_labs, min_labs, skills, next_step }
  },

  async shift() {
    const { data } = await api.get('/progress/shift/', { silentError: true })
    return data // { active, shift: { items, handover_in, record_in }, page, last }
  },

  async shiftAction(action, body = {}) {
    const { data } = await api.post('/progress/shift/', { action, ...body }, { silentError: true })
    return data
  },

  async handled() {
    const { data } = await api.get('/progress/handled/', { silentError: true })
    return data // { statement, summary, incidents }
  },

  async exportHandled(as, name) {
    const { data } = await api.get('/progress/handled/export/', { params: { as, name }, responseType: 'blob' })
    return data
  },

  async review(sessionId) {
    const { data } = await api.get(`/labs/${sessionId}/review/`, { silentError: true })
    return data
  },
}
