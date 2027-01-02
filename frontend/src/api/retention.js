import api from './client'

/** Skill map, after-pass review, incident export and shift mode. All of it is read from the learner's own records. */
export const retentionApi = {
  async skills() {
    const { data } = await api.get('/progress/skill-map/', { silentError: true })
    return data // { graded_labs, min_labs, skills, next_step }
  },

  async review(sessionId) {
    const { data } = await api.get(`/labs/${sessionId}/review/`, { silentError: true })
    return data
  },
}
