/** Contact addresses. desktop-app/src/security.js allows mailto links to these only. */
export const SUPPORT_EMAIL = 'fixitlab.techsupport@gmail.com'
export const GENERAL_EMAIL = 'fixitlab.admin@gmail.com'
export const PRIVACY_EMAIL = GENERAL_EMAIL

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
    ...(info.startup ? [`Last start: ${info.startup}`] : []),
    '',
    errors.length ? 'Recent errors:' : 'Recent errors: none in the log',
    ...errors,
  ].join('\n')
}

/** The four ways to write in. Each opens the mail app with the questions already there.
 * Problems and bugs are technical support; ideas and feedback go to the general address. */
export const MAIL_REQUESTS = [
  { key: 'problem', label: 'Email support', topic: 'technical issue',
    body: 'What happened:\n\nWhat I expected:\n\nLab or page:\n\nDiagnostic info (paste here):\n' },
  { key: 'bug', label: 'Report a bug', topic: 'bug report',
    body: 'Steps to make it happen:\n1.\n2.\n\nWhat happened:\n\nWhat I expected:\n\nHow often: every time / sometimes\n\nDiagnostic info (paste here):\n' },
  { key: 'feature', label: 'Request a feature', topic: 'feature request', to: GENERAL_EMAIL,
    body: 'What I would like to do:\n\nHow I do it today:\n\nWhere in the app it belongs:\n' },
  { key: 'feedback', label: 'Send feedback', topic: 'feedback', to: GENERAL_EMAIL,
    body: 'What works well:\n\nWhat gets in the way:\n\nAnything else:\n' },
]

export function requestMailto(request, version) {
  return mailtoUrl(request.to ?? SUPPORT_EMAIL, `FixItLab Desktop${version ? ` ${version}` : ''}: ${request.topic}`, request.body)
}
