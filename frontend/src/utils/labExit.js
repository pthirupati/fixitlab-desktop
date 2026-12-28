/**
 * Where a lab sends the learner when it is completed, stopped or expires: back to
 * the technology's scenario list, so they stay with the same technology. The
 * scenario page is only used when the technology is unknown.
 */
export function labExitPath({ sessionOrLab, launchTech = '', slug = '' } = {}) {
  const sc = [sessionOrLab?.scenario_detail, sessionOrLab?.scenario].find((v) => v && typeof v === 'object') || {}
  const tech = launchTech || sc.technology?.slug || ''
  if (tech) return `/technologies/${tech}`
  const scenarioSlug = slug || sc.slug || ''
  return scenarioSlug ? `/scenarios/${scenarioSlug}` : '/scenarios'
}
