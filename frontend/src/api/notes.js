import api from './client'

const quiet = (version) => ({ silentError: true, headers: version ? { 'If-Match': `"${version}"` } : { 'If-None-Match': '*' } })

export const notesApi = {
  list: () => api.get('/account/notes/', { silentError: true }).then((r) => r.data.notes ?? []),
  /** Creates the note when it has no version yet. A clash keeps both copies. */
  save: ({ id, version, title, body, scenario_slug }) => api
    .put(`/account/notes/${id}/${version ? '?on_conflict=fork' : ''}`, { title, body, scenario_slug: scenario_slug || '' }, quiet(version))
    .then((r) => r.data.note ?? r.data),
  remove: ({ id, version }) => api.delete(`/account/notes/${id}/`, quiet(version)),
}
