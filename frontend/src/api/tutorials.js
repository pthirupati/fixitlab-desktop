import api from './client'

/** Public Tutorials API (no auth required). */
export const tutorialApi = {
  async list(topic = '') {
    const params = topic ? { topic } : undefined
    const { data } = await api.get('/tutorials/', { params, silentError: true })
    // Tolerate any response shape: { tutorials, topics }, a bare array, or a
    // DRF { results } envelope — so a backend/serializer change can't blank the page.
    const tutorials = Array.isArray(data) ? data : (data?.tutorials ?? data?.results ?? [])
    const topics = data?.topics ?? [...new Set(tutorials.map((t) => t.topic).filter(Boolean))]
    return { tutorials, topics }
  },

  async detail(slug) {
    const { data } = await api.get(`/tutorials/${slug}/`, { silentError: true })
    return data
  },

  async gradeQuiz(slug, sectionOrder, choices) {
    const { data } = await api.post(
      `/tutorials/${slug}/quiz/`,
      { section_order: sectionOrder, choices },
      { silentError: true },
    )
    return data // { passed, correct_count, total, results: [{ correct, answer?, explanation? }] }
  },

  async curriculum() {
    const { data } = await api.get('/tutorials/curriculum/', { silentError: true })
    return data // { curriculum: [{ topic, tutorial_count, total_sections, tutorials }] }
  },

  async getProgress() {
    const { data } = await api.get('/tutorials/progress/', { silentError: true })
    return data?.progress || []
  },

  async getContinue() {
    const { data } = await api.get('/tutorials/progress/continue/', { silentError: true })
    return data?.continue || []
  },

  async updateProgress(slug, payload) {
    const { data } = await api.post(`/tutorials/${slug}/progress/`, payload, { silentError: true })
    return data
  },

  // Interactive lessons (signed in): the server runs the commands and decides what passed.
  async lessons() {
    const { data } = await api.get('/tutorials/lessons/', { silentError: true })
    return data?.lessons || []
  },

  async lesson(slug) {
    const { data } = await api.get(`/tutorials/lessons/${slug}/`, { silentError: true })
    return data
  },

  async lessonEditor(slug, editor) {
    const { data } = await api.post(`/tutorials/lessons/${slug}/run/`, { editor }, { silentError: true })
    return data // { ok, message } after a write; { done, transcript, prompt } after quitting
  },

  async lessonRun(slug, command) {
    const { data } = await api.post(`/tutorials/lessons/${slug}/run/`, { command }, { silentError: true })
    return data // { output, exit_code, prompt }
  },

  async lessonCheck(slug, stepId) {
    const { data } = await api.post(`/tutorials/lessons/${slug}/check/`, { step_id: stepId }, { silentError: true })
    return data // { passed, detail, passed_steps, completed, step? }
  },

  async lessonQuiz(slug, stepId, choice) {
    const { data } = await api.post(`/tutorials/lessons/${slug}/quiz/`, { step_id: stepId, choice }, { silentError: true })
    return data // { passed, answer?, explanation?, passed_steps, completed }
  },

  async lessonReset(slug) {
    const { data } = await api.post(`/tutorials/lessons/${slug}/reset/`, {}, { silentError: true })
    return data // { terminal: { prompt, transcript } }
  },
}
