import { PanelRight } from 'lucide-react'
import { openJiraPanel } from '../store/sidePanelStore'

/**
 * Jira issue key — opens the in-app Jira simulation in the side panel. There is no external Jira to
 * link to, so a stored issue URL is deliberately ignored.
 */
export default function JiraTicketLink({
  issueKey,
  className = '',
  showIcon = true,
  onNavigate,
  // Lab session this ticket was opened from, when there is one. Opt-in on
  // purpose: Dashboard / AdminUsers / AdminJira list tickets with no lab in
  // play, and they must keep linking to the plain /jira/:key page. Passing it
  // is what lets JiraTicketPage offer "Back to lab" instead of dumping the
  // learner on /dashboard (audit L479).
  sessionId = null,
}) {
  if (!issueKey) return null

  // Keep the base path as one unconditional template literal and append the
  // query separately. A ternary over two `/jira/...` literals also works at
  // runtime, but routeReachability.test.js's link extractor reads a template
  // literal only up to its first `${` and would stop seeing this — the sole
  // inbound link to the /jira/:issueKey route — making the route look orphaned.
  const inAppHref = `/jira/${issueKey}`
    + (sessionId ? `?session=${encodeURIComponent(sessionId)}` : '')
  const href = inAppHref
  const baseClass = `font-mono font-semibold text-blue-400 underline decoration-blue-400/40 underline-offset-2 hover:text-blue-300 hover:decoration-blue-300 cursor-pointer transition-colors ${className}`

  const openTicket = (e) => {
    e.preventDefault()
    if (onNavigate) onNavigate()
    else openJiraPanel(issueKey, sessionId)
  }

  return (
    <a
      href={href}
      onClick={openTicket}
      className={`inline-flex items-center gap-1 ${baseClass}`}
      title="Open incident ticket (Jira)"
    >
      {issueKey}
      {showIcon && <PanelRight size={12} className="opacity-70" />}
    </a>
  )
}
