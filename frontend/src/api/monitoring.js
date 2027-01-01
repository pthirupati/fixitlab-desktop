import toast from 'react-hot-toast'
import api from './client'

function isSubscriptionDenied(err) {
  const code = err?.response?.data?.code
  return err?.response?.status === 403 && (
    code === 'SUBSCRIPTION_REQUIRED' || code === 'SUBSCRIPTION_EXPIRED'
  )
}

/**
 * Session-scoped monitoring console with careful demo fallback.
 *
 * Never fall back to the demo on SUBSCRIPTION_REQUIRED — that would let a
 * non-monitoring subscriber open Grafana/Prometheus via a 403 soft-open
 * (same class of revenue breach as the VMware demo fallback).
 *
 * Demo fallback is only for expired/missing sessions (404/400).
 */
async function getStateWithFallback(sessionId, scenario) {
  const params = scenario ? { scenario } : undefined
  if (!sessionId) {
    const { data } = await api.get('/vmware/monitoring/demo/', { params, silentError: true })
    return data
  }
  try {
    const { data } = await api.get(`/vmware/monitoring/sessions/${sessionId}/`, { params, silentError: true })
    return data
  } catch (err) {
    if (isSubscriptionDenied(err)) throw err
    const status = err?.response?.status
    if (status === 404 || status === 400) {
      try {
        const { data } = await api.get('/vmware/monitoring/demo/', { params, silentError: true })
        return data
      } catch (demoErr) {
        if (isSubscriptionDenied(demoErr)) throw demoErr
        throw err
      }
    }
    throw err
  }
}

// An action the engine itself refused (a graded lab turning down a one-click shortcut, a config that fails validation) answers 400
// with a reason. That is a real answer from THIS session: it must never be replayed against the demo session.
function isEngineRefusal(err) {
  const data = err?.response?.data
  return err?.response?.status === 400 && data && data.ok === false && typeof data.error === 'string'
}

async function actionWithFallback(sessionId, action, payload) {
  if (!sessionId) {
    const { data } = await api.post('/vmware/monitoring/demo/action/', { action, payload }, { silentError: true })
    return data
  }
  try {
    const { data } = await api.post(`/vmware/monitoring/sessions/${sessionId}/action/`, { action, payload }, { silentError: true })
    return data
  } catch (err) {
    if (isSubscriptionDenied(err)) throw err
    if (isEngineRefusal(err)) throw err
    const status = err?.response?.status
    if (status === 404 || status === 400) {
      try {
        const { data } = await api.post('/vmware/monitoring/demo/action/', { action, payload }, { silentError: true })
        return data
      } catch (demoErr) {
        if (isSubscriptionDenied(demoErr)) throw demoErr
        throw err
      }
    }
    throw err
  }
}

// Legacy one-click training tools. A graded lab refuses them; the console shows the reason instead of failing silently.
const LEGACY_SHORTCUTS = new Set([
  'mark_fix_applied', 'reload_config', 'toggle_alert_rule', 'add_scrape_target', 'delete_scrape_target', 'add_alert_rule',
  'add_recording_rule', 'add_datasource', 'update_panel', 'add_panel', 'remove_panel', 'reorder_panels', 'add_dashboard',
  'create_grafana_alert_rule', 'create_contact_point', 'blackbox_probe', 'pushgateway_push', 'create_playlist', 'create_snapshot',
  'create_library_panel', 'create_folder', 'create_grafana_user', 'create_grafana_team', 'create_service_account',
])

async function actionOrRefusal(sessionId, action, payload) {
  try {
    return await actionWithFallback(sessionId, action, payload)
  } catch (err) {
    if (LEGACY_SHORTCUTS.has(action) && isEngineRefusal(err)) {
      toast.error(err.response.data.error, { id: 'graded-refusal', duration: 6000 })
      return err.response.data
    }
    throw err
  }
}

export const monitoringApi = {
  getState: (sessionId, scenario = '') => getStateWithFallback(sessionId, scenario),
  action: (sessionId, action, payload = {}) => actionOrRefusal(sessionId, action, payload),
  query: (sessionId, expr) => actionWithFallback(sessionId, 'query', { expr }),
  queryRange: (sessionId, expr) => actionWithFallback(sessionId, 'query_range', { expr }),
  createPlaylist: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_playlist', payload),
  createSnapshot: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_snapshot', payload),
  createLibraryPanel: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_library_panel', payload),
  createFolder: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_folder', payload),
  createGrafanaUser: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_grafana_user', payload),
  createGrafanaTeam: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_grafana_team', payload),
  createServiceAccount: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_service_account', payload),
  createGrafanaAlertRule: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_grafana_alert_rule', payload),
  createContactPoint: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'create_contact_point', payload),
  pushgatewayPush: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'pushgateway_push', payload),
  blackboxProbe: (sessionId, payload = {}) => actionOrRefusal(sessionId, 'blackbox_probe', payload),
  createSilence: (sessionId, payload = {}) => actionWithFallback(sessionId, 'create_silence', payload),
  expireSilence: (sessionId, id) => actionWithFallback(sessionId, 'expire_silence', { id }),
  release: (sessionId) => {
    if (!sessionId) return Promise.resolve({ released: true })
    return api.post(`/vmware/monitoring/sessions/${sessionId}/release/`, {}, { silentError: true })
      .then(r => r.data)
      .catch(() => ({ released: true }))
  },
}
