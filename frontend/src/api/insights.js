import api from './client'

/** The learner's own insights: review queue, weekly goal, skill map, report and history. */
export const insightsApi = {
  async get() {
    const { data } = await api.get('/progress/insights/', { silentError: true })
    return data // { review_queue, goal, skill_map, history_count }
  },

  async goal() {
    const { data } = await api.get('/progress/goal/', { silentError: true })
    return data
  },

  async saveGoal(weeklyLabs, remind) {
    const { data } = await api.put('/progress/goal/', { weekly_labs: weeklyLabs, remind })
    return data
  },

  async report() {
    const { data } = await api.get('/progress/report/', { responseType: 'blob' })
    return data
  },

  async clearHistory() {
    const { data } = await api.post('/progress/history/clear/', {})
    return data // { cleared }
  },
}
