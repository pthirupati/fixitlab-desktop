import { Link } from 'react-router-dom'
import { Ticket, Bot, Lock, ExternalLink, MessageSquare } from 'lucide-react'
import JiraTicketLink from './JiraTicketLink'
import { inPanel, openJiraPanel } from '../store/sidePanelStore'
import { StatusLozenge } from './jira/JiraUi'

/**
 * Top-of-page incident bar — Jira link for the incident ticket.
 */
export default function ScenarioIssueBar({
  jiraTicket,
  jiraComments = [],
  jiraStatus = 'loading',
  isAuthenticated,
  onOpenJira,
}) {
  if (!isAuthenticated) {
    return (
      <div className="fx-panel p-4">
        <div className="flex items-start gap-3">
          <Ticket size={18} className="text-surface-500 mt-0.5 shrink-0" />
          <div>
            <p className="text-sm font-medium text-surface-300">Incident ticket</p>
            <p className="text-xs text-surface-500 mt-1">
              Open the incident in Jira, read full customer notes, and ask the Jira bot for help.
            </p>
          </div>
        </div>
      </div>
    )
  }

  if (!jiraTicket?.issue_key && jiraStatus === 'denied') {
    return (
      <div className="fx-panel p-4 border-accent-purple/25 bg-accent-purple/[0.04]" data-testid="issue-bar-denied">
        <div className="flex items-start gap-3">
          <Lock size={18} className="text-accent-purple mt-0.5 shrink-0" />
          <div className="flex-1 min-w-0">
            <p className="text-sm font-medium text-white">Incident ticket</p>
            <p className="text-xs text-surface-400 mt-1 leading-relaxed">
              The incident ticket is not available for this lab. You can still work the lab.
            </p>
          </div>
        </div>
      </div>
    )
  }

  if (!jiraTicket?.issue_key && jiraStatus === 'error') {
    return (
      <div className="fx-panel p-4 border-accent-amber/25" data-testid="issue-bar-error">
        <div className="flex items-start gap-3">
          <Ticket size={18} className="text-accent-amber mt-0.5 shrink-0" />
          <div>
            <p className="text-sm font-medium text-surface-200">Incident ticket</p>
            <p className="text-xs text-surface-400 mt-1">Couldn&apos;t load the incident ticket. Reload the page to try again.</p>
          </div>
        </div>
      </div>
    )
  }

  if (!jiraTicket?.issue_key) {
    return (
      <div className="fx-panel p-4 border-[#4C9AFF]/20">
        <div className="flex items-start gap-3">
          <Ticket size={18} className="text-[#4C9AFF] mt-0.5 shrink-0" />
          <div>
            <p className="text-sm font-medium text-surface-200">Incident ticket</p>
            <p className="text-xs text-surface-400 mt-1">
              Loading incident details… Start the lab to sync ticket status to In Progress.
            </p>
          </div>
        </div>
      </div>
    )
  }

  const issueUrl = jiraTicket.issue_url || `/jira/${jiraTicket.issue_key}`

  return (
    <div className="fx-panel p-4 border-[#4C9AFF]/20">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-start gap-3 min-w-0">
          <Ticket size={18} className="text-[#4C9AFF] mt-0.5 shrink-0" />
          <div className="min-w-0">
            <p className="fx-page-eyebrow m-0 mb-1 !text-[10px]">
              Issue
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <JiraTicketLink
                issueKey={jiraTicket.issue_key}
                issueUrl={issueUrl}
                showIcon
              />
              {jiraTicket.jira_status && (
                <StatusLozenge status={jiraTicket.jira_status} className="!text-[10px]" />
              )}
              {jiraTicket.run_count > 1 && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400">
                  Attempt #{jiraTicket.run_count}
                </span>
              )}
            </div>
            {jiraTicket.summary && (
              <p className="text-sm text-surface-200 mt-1 truncate">{jiraTicket.summary}</p>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Link
            to={`/jira/${jiraTicket.issue_key}`}
            onClick={inPanel(() => { onOpenJira?.(); openJiraPanel(jiraTicket.issue_key) })}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-[#4C9AFF]/30 bg-[#0052CC]/10 text-[#79B8FF] hover:bg-[#0052CC]/20 transition-colors"
          >
            Open Jira <ExternalLink size={12} />
          </Link>
        </div>
      </div>
      <div className="mt-3 pt-3 border-t border-white/[0.06] flex items-start gap-2">
        <Bot size={14} className="text-accent-purple mt-0.5 shrink-0" />
        <p className="text-xs text-surface-400 leading-relaxed">
          Open Jira for full customer notes, attachments, and lab history. Use the in-app Jira bot to ask follow-up
          questions about impact, error messages, or recent changes — it responds with scenario-aware guidance.
        </p>
      </div>
      {jiraComments.length > 0 && (
        <div className="mt-3 space-y-2">
          <p className="text-[10px] uppercase tracking-wide text-surface-500 flex items-center gap-1">
            <MessageSquare size={11} /> Recent updates
          </p>
          {jiraComments.slice(0, 2).map((c, i) => (
            <div key={i} className="text-xs bg-surface-900/50 rounded-lg p-2 border border-white/[0.06]">
              <span className="text-surface-400 font-medium">{c.author}</span>
              <span className="text-surface-600 mx-1">·</span>
              <span className="text-surface-500">{new Date(c.created_at).toLocaleString()}</span>
              <p className="text-surface-400 mt-1 line-clamp-2">{c.text}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
