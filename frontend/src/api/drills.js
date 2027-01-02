import api from './client'

export const drillApi = {
  async queue() {
    const { data } = await api.get('/progress/drills/')
    return data
  },
  async attempt(id, lines) {
    const { data } = await api.post(`/progress/drills/${id}/`, { lines })
    return data
  },
  async reveal(id) {
    const { data } = await api.post(`/progress/drills/${id}/`, { reveal: true })
    return data
  },
}
