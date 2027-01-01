import api from './client'

// ServiceNow-style ITSM ticketing for the lab runner. Endpoints are user-scoped
// and gated behind the same technology subscription as starting the lab.
export const itsmApi = {
  // Static vocabulary (types/states/priorities/teams) + the sub-ticket action
  // catalog used to render dropdowns.
  getMeta: () => api.get('/itsm/meta/', { silentError: true }),

  // The company inventory, with the user's running labs laid over it.
  getCompany: () => api.get('/itsm/company/', { silentError: true }),
  // Service operations: alerts, incidents, service levels, assets, releases and improvements.
  getOperations: () => api.get('/itsm/company/operations/', { silentError: true }),
  drill: (ci, status) => api.post('/itsm/company/drills/', { ci, status }),
  setAssetLifecycle: (ci, lifecycle, note) => api.post('/itsm/company/assets/', { ci, lifecycle, note }),
  createRelease: (payload) => api.post('/itsm/company/releases/', payload),
  stepRelease: (id, payload) => api.post(`/itsm/company/releases/${id}/`, payload),
  createImprovement: (payload) => api.post('/itsm/company/improvements/', payload),
  stepImprovement: (id, op, notes) => api.post(`/itsm/company/improvements/${id}/`, { op, notes }),

  // A change to the company itself (drill, asset, release, incident recovery); moved on with changeStep.
  raiseCompanyChange: (payload) => api.post('/itsm/company/changes/', payload),

  // Incidents raised from a company item that is down or degraded.
  raiseCompanyIncident: (ci) => api.post('/itsm/company/incidents/', { ci }),
  resolveCompanyIncident: (ticketId, notes) => api.post(`/itsm/company/incidents/${ticketId}/resolve/`, { notes }),

  // The parent ticket for a scenario. POST ensures it exists (opens it on first
  // call) and binds it to the running lab session.
  getScenarioTicket: (scenarioId, params = {}) =>
    api.get(`/itsm/scenario/${scenarioId}/`, { params, silentError: true }),
  ensureScenarioTicket: (scenarioId, sessionId) =>
    api.post(`/itsm/scenario/${scenarioId}/`, { session_id: sessionId }),

  // Change control: raise (or resubmit) a change on an incident, then start / complete / cancel it.
  submitChange: (ticketId, payload) => api.post(`/itsm/tickets/${ticketId}/changes/`, payload),
  changeStep: (changeId, op, notes = '') => api.post(`/itsm/changes/${changeId}/`, { op, notes }),

  // The lab's change control, from any console: state and approvals, and raising a prefilled change in one step.
  getSessionChange: (sessionId) => api.get(`/itsm/sessions/${sessionId}/change/`, { silentError: true }),
  raiseSessionChange: (sessionId, payload) => api.post(`/itsm/sessions/${sessionId}/change/`, payload),
  getCalendar: () => api.get('/itsm/calendar/', { silentError: true }),
  getKnowledge: () => api.get('/itsm/knowledge/', { silentError: true }),

  // Problem management: open the root-cause record of an incident, then investigate and resolve it.
  raiseProblem: (ticketId) => api.post(`/itsm/tickets/${ticketId}/problems/`, {}),
  updateProblem: (problemId, payload) => api.post(`/itsm/problems/${problemId}/`, payload),

  getTicket: (ticketId) => api.get(`/itsm/tickets/${ticketId}/`),
  transition: (ticketId, state, extra = {}) =>
    api.post(`/itsm/tickets/${ticketId}/transition/`, { state, ...extra }),
  transfer: (ticketId, team, reason = '') =>
    api.post(`/itsm/tickets/${ticketId}/transfer/`, { team, reason }),

  // Raise a child request to another team. `payload` is
  // { action_kind, team, short_description, description, action_params, auto_fulfil }.
  raiseSubTicket: (ticketId, payload) =>
    api.post(`/itsm/tickets/${ticketId}/sub-tickets/`, payload),
  // Explicitly let the assigned team action a (non-auto) sub-ticket.
  fulfil: (ticketId) => api.post(`/itsm/tickets/${ticketId}/fulfil/`),
}
