import api from './client'

// Session-scoped calls for the configuration labs (OpenTelemetry Collector, service mesh). The backend mounts them under
// /api/vmware/otel/ and /api/vmware/mesh/ (the vmware_sim app owns the engines). There is no free-play fallback: the labs
// are graded on a session.
export function cfgLabApi(kind) {
  const base = `/vmware/${kind}/sessions`
  return {
    getState: async (sessionId, scenario = '') => {
      const { data } = await api.get(`${base}/${sessionId}/`, { params: scenario ? { scenario } : undefined, silentError: true })
      return data
    },
    action: async (sessionId, action, payload = {}) => {
      try {
        const { data } = await api.post(`${base}/${sessionId}/action/`, { action, payload }, { silentError: true })
        return data
      } catch (err) {
        const body = err?.response?.data
        if (err?.response?.status === 400 && body) return { ok: false, error: body.message || body.error || 'Action refused' }
        throw err
      }
    },
    release: (sessionId) => api.post(`${base}/${sessionId}/release/`, {}, { silentError: true }).then((r) => r.data).catch(() => ({ released: true })),
  }
}

export const otelApi = cfgLabApi('otel')
export const meshApi = cfgLabApi('mesh')
