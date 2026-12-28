/** One-shot "open the AWS console at this page" hand-off (the console has its own in-memory router). */
const KEY = 'fixitlab-aws-deeplink'

export function setAwsDeepLink(path) {
  try { sessionStorage.setItem(KEY, path) } catch { /* storage blocked: the console opens on its home page */ }
}

export function takeAwsDeepLink() {
  try {
    const path = sessionStorage.getItem(KEY)
    sessionStorage.removeItem(KEY)
    return path && path.startsWith('/aws-sim/') ? path : null
  } catch {
    return null
  }
}
