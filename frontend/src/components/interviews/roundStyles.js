// Interview styles a learner can pick for one round. '' is the usual spoken interview (English, Hindi or Telugu);
// every other style runs the adaptive interviewer, which speaks English only. Keep in step with ROUND_STYLES on the server.
export const ROUND_STYLES = [
  ['', 'Usual interview'],
  ['auto', 'Adaptive interviewer'],
  ['recruiter_screen', 'Recruiter screen'],
  ['hiring_manager', 'Hiring manager'],
  ['technical_deep_dive', 'Technical deep dive'],
  ['system_design', 'System design'],
  ['behavioural', 'Behavioural'],
  ['bar_raiser', 'Bar raiser'],
  ['customer_discovery', 'Customer discovery role-play'],
  ['decomposition', 'Problem decomposition'],
]

export const styleLabel = (id) => ROUND_STYLES.find(([value]) => value === id)?.[1] || ''

export const ENGLISH_ONLY_NOTE = 'Styles other than the usual interview are in English. A Hindi or Telugu round uses the usual interview.'
