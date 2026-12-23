/** Contact addresses. desktop-app/src/security.js allows mailto links to these only. */
export const SUPPORT_EMAIL = 'fixitlab.techsupport@gmail.com'
export const GENERAL_EMAIL = 'fixitlab.admin@gmail.com'
export const PRIVACY_EMAIL = 'piracy.fixitlab@gmail.com'

export function mailtoUrl(address, subject, body) {
  const query = [['subject', subject], ['body', body]]
    .filter(([, v]) => v)
    .map(([k, v]) => `${k}=${encodeURIComponent(v)}`)
    .join('&')
  return `mailto:${address}${query ? `?${query}` : ''}`
}

export function formatDiagnostics(info, online) {
  const errors = info.recent_errors ?? []
  return [
    `FixItLab Desktop ${info.version}`,
    `Operating system: ${info.os}`,
    `Lab runtime: ${info.lab_runtime}`,
    `Internet: ${online === true ? 'online' : online === false ? 'offline' : 'unknown'}`,
    '',
    errors.length ? 'Recent errors:' : 'Recent errors: none in the log',
    ...errors,
  ].join('\n')
}
