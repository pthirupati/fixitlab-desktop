import { useState } from 'react'
import { GitMerge, GitPullRequest, UserCheck } from 'lucide-react'
import { Btn, Card, Empty, Mono, Pill, StatusIcon, toneFor } from './ui'

/** Pull requests with the checks they report, their reviews and what blocks the merge. */
export default function PullsPanel({ view, act, busy }) {
  const prs = view.prs
  const [selected, setSelected] = useState(prs[0]?.number)
  const [reviewer, setReviewer] = useState('')
  const pr = prs.find((p) => p.number === selected) || prs[0]
  const prot = view.settings.branch_protection[pr?.base] || {}

  if (!pr) return <Card><Empty>There are no pull requests.</Empty></Card>
  return (
    <div className="space-y-3 max-w-4xl" data-testid="pulls-panel">
      {prs.length > 1 && (
        <select aria-label="Pull request" className="rounded border border-[#d0d7de] bg-white px-2 py-1 text-xs" value={pr.number} onChange={(e) => setSelected(Number(e.target.value))}>
          {prs.map((p) => <option key={p.number} value={p.number}>#{p.number} {p.title}</option>)}
        </select>
      )}
      <Card>
        <div className="flex items-center gap-2 flex-wrap">
          <GitPullRequest size={18} className={pr.state === 'merged' ? 'text-purple-600' : 'text-emerald-600'} />
          <h2 className="text-base font-semibold">{pr.title} <span className="text-slate-500 font-normal">#{pr.number}</span></h2>
          <Pill tone={pr.state === 'merged' ? 'blue' : 'green'} testId="pr-state">{pr.state}</Pill>
        </div>
        <p className="text-xs text-slate-600 mt-1"><strong>{pr.author}</strong> wants to merge <Mono>{pr.head}</Mono> into <Mono>{pr.base}</Mono></p>
      </Card>

      <Card title="Checks">
        {pr.checks.length === 0 ? <Empty>No checks have reported on the latest commit.</Empty> : (
          <ul className="space-y-1 text-xs" data-testid="pr-checks">
            {pr.checks.map((c) => (
              <li key={`${c.run_id}-${c.name}`} className="flex items-center gap-2"><StatusIcon status={c.status} conclusion={c.conclusion} /><span>{c.name}</span>
                <span className="text-slate-400">({c.conclusion || c.status})</span></li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Reviews" right={pr.state === 'open' && (
        <div className="flex items-center gap-1">
          <select aria-label="Reviewer" className="rounded border border-[#d0d7de] bg-white px-1 py-0.5 text-xs" value={reviewer || pr.reviewers[0] || ''} onChange={(e) => setReviewer(e.target.value)}>
            {pr.reviewers.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
          <Btn testId="request-review" disabled={busy || pr.reviewers.length === 0} onClick={() => act('request_review', { number: pr.number, user: reviewer || pr.reviewers[0] }, 'Review requested')}>
            <UserCheck size={12} /> Request review
          </Btn>
        </div>
      )}>
        {pr.reviews.length === 0 ? <Empty>No reviews yet.</Empty> : (
          <ul className="space-y-1 text-xs" data-testid="pr-reviews">
            {pr.reviews.map((r, i) => (
              <li key={i} className="flex items-center gap-2"><strong>{r.user}</strong>
                <Pill tone={r.state === 'approved' ? 'green' : r.state === 'dismissed' ? 'amber' : 'red'}>{r.state}</Pill>
                <span className="text-slate-400">on <Mono>{r.sha}</Mono></span></li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Merge">
        {pr.state === 'merged' ? <p className="text-xs text-slate-700">This pull request was merged.</p> : (
          <>
            {pr.blockers.length > 0 ? (
              <ul className="mb-2 space-y-1 text-xs text-red-800" data-testid="pr-blockers">
                {pr.blockers.map((b) => <li key={b} className="rounded border border-red-200 bg-red-50 px-2 py-1">{b}</li>)}
              </ul>
            ) : <p className="mb-2 text-xs text-emerald-700">All branch protection rules are satisfied.</p>}
            <Btn tone="primary" testId="merge-pr" disabled={busy} onClick={() => act('merge_pr', { number: pr.number }, 'Merged')}><GitMerge size={12} /> Merge pull request</Btn>
            <p className="mt-2 text-[11px] text-slate-500">
              Rules on <Mono>{pr.base}</Mono>: {(prot.required_checks || []).length ? `required checks ${(prot.required_checks || []).map((c) => `"${c}"`).join(', ')}` : 'no required checks'}; {prot.required_reviews || 0} approving review(s)
              {prot.dismiss_stale_reviews ? '; stale approvals are dismissed on new commits' : ''}. Admin override is disabled in this lab.
            </p>
          </>
        )}
      </Card>
      {pr.checks.some((c) => toneFor(c.conclusion) === 'red') && <p className="text-xs text-red-700">One or more checks are failing.</p>}
    </div>
  )
}
