import { TechniqueMapper } from './SocEngPages'
import { useState } from 'react'
import { Ban, Lock, UserX, UserCheck, KeyRound, MailX, Globe, FolderPlus, NotebookPen, Gavel, ArrowUpCircle, CheckCircle2, PlayCircle } from 'lucide-react'
import { SimDataTable, SimStatusBadge } from '../sim/shared'
import { socApi } from '../../api/soc'

const label = (v) => (v || '').replace(/_/g, ' ')

function Field({ name, children }) {
  return (
    <label className="block text-[11px] text-slate-400">
      <span className="uppercase tracking-wide">{name}</span>
      <div className="mt-0.5">{children}</div>
    </label>
  )
}

export function SeverityChip({ severity }) {
  const cls = { critical: 'soc-sev-critical', high: 'soc-sev-high', medium: 'soc-sev-medium', low: 'soc-sev-low' }[severity] || 'soc-sev-low'
  return <span className={`soc-sev-badge ${cls}`}>{severity}</span>
}

/** Evidence the analyst has picked from log search results; cited by dispositions and case notes. */
export function EvidenceTray({ tray, onRemove, onClear }) {
  return (
    <div className="soc-panel p-2 text-xs" data-testid="soc-evidence-tray">
      <div className="flex items-center justify-between">
        <span className="uppercase tracking-wide text-slate-400 text-[11px]">Evidence tray ({tray.length})</span>
        {tray.length > 0 && <button type="button" className="text-[11px] text-slate-400 hover:text-white" onClick={onClear}>Clear</button>}
      </div>
      <div className="flex flex-wrap gap-1 mt-1">
        {tray.length === 0 && <span className="text-slate-500">Pick log lines on the Log Search page (+ evidence). Only lines you retrieved can be cited.</span>}
        {tray.map((id) => (
          <button key={id} type="button" className="soc-ip-chip font-mono" onClick={() => onRemove(id)} aria-label={`Remove ${id} from evidence`}>{id} ×</button>
        ))}
      </div>
    </div>
  )
}

/** Triage, escalation and closure of one alert. Every control maps to one engine action and sends what the analyst typed. */
export function AlertWorkPanel({ alert, st, sessionId, busy, run, tray }) {
  const [disposition, setDisposition] = useState('')
  const [attack, setAttack] = useState('')
  const [rationale, setRationale] = useState('')
  const [severity, setSeverity] = useState('')
  const [owner, setOwner] = useState('')
  const [resolution, setResolution] = useState('')
  const [summary, setSummary] = useState('')
  const vocab = st.vocab || {}
  const incident = (st.incidents || []).find((i) => i.alert_id === alert.id)
  return (
    <div className="space-y-3 mt-3" data-testid="soc-alert-work">
      <div className="soc-panel p-3 space-y-2">
        <div className="text-xs font-semibold flex items-center gap-1"><Gavel size={13} /> Triage judgement</div>
        {alert.disposition && (
          <div className="text-[11px] text-slate-300" data-testid="soc-disposition-current">
            Recorded: <strong>{label(alert.disposition)}</strong> / {label(alert.attack_type) || 'n/a'} · evidence {(alert.evidence || []).join(', ')}
          </div>
        )}
        <div className="grid grid-cols-2 gap-2">
          <Field name="Disposition">
            <select className="soc-input w-full" value={disposition} onChange={(e) => setDisposition(e.target.value)} aria-label="Disposition">
              <option value="">choose…</option>
              {(vocab.dispositions || []).map((d) => <option key={d} value={d}>{label(d)}</option>)}
            </select>
          </Field>
          <Field name="Attack type">
            <select className="soc-input w-full" value={attack} onChange={(e) => setAttack(e.target.value)} aria-label="Attack type">
              <option value="">choose…</option>
              {(vocab.attack_types || []).map((d) => <option key={d} value={d}>{label(d)}</option>)}
            </select>
          </Field>
        </div>
        <Field name="Rationale">
          <input className="soc-input w-full" value={rationale} onChange={(e) => setRationale(e.target.value)} placeholder="Why, in one line" aria-label="Rationale" />
        </Field>
        <button type="button" className="soc-btn-outline" disabled={busy || !disposition}
          onClick={() => run(() => socApi.setDisposition(sessionId, { alertId: alert.id, disposition, attackType: attack, evidence: tray, rationale }), 'Disposition recorded')}>
          <Gavel size={13} /> Record disposition ({tray.length} evidence)
        </button>
      </div>

      <TechniqueMapper alert={alert} st={st} sessionId={sessionId} busy={busy} run={run} tray={tray} />

      {alert.status !== 'closed' && !incident && (
        <div className="soc-panel p-3 space-y-2">
          <div className="text-xs font-semibold flex items-center gap-1"><ArrowUpCircle size={13} /> Escalate to an incident</div>
          <div className="grid grid-cols-2 gap-2">
            <Field name="Severity">
              <select className="soc-input w-full" value={severity} onChange={(e) => setSeverity(e.target.value)} aria-label="Incident severity">
                <option value="">choose…</option>
                {(vocab.severities || []).map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </Field>
            <Field name="Owning team">
              <select className="soc-input w-full" value={owner} onChange={(e) => setOwner(e.target.value)} aria-label="Owning team">
                <option value="">choose…</option>
                {(st.teams || []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </Field>
          </div>
          <button type="button" className="soc-btn-outline" disabled={busy || !severity || !owner}
            onClick={() => run(() => socApi.escalateIncident(sessionId, alert.id, severity, owner), 'Escalated to incident')}>
            <ArrowUpCircle size={13} /> Escalate
          </button>
        </div>
      )}

      {alert.status !== 'closed' && (
        <div className="soc-panel p-3 space-y-2">
          <div className="text-xs font-semibold flex items-center gap-1"><CheckCircle2 size={13} /> Close {incident ? incident.id : alert.id}</div>
          <Field name="Resolution">
            <select className="soc-input w-full" value={resolution} onChange={(e) => setResolution(e.target.value)} aria-label="Resolution">
              <option value="">choose…</option>
              {(vocab.resolutions || []).map((d) => <option key={d} value={d}>{label(d)}</option>)}
            </select>
          </Field>
          <Field name="Closing summary">
            <textarea className="soc-input w-full" rows={2} value={summary} onChange={(e) => setSummary(e.target.value)}
              placeholder="What happened, what you did, what you verified" aria-label="Closing summary" />
          </Field>
          <button type="button" className="soc-btn-danger" disabled={busy || !resolution}
            onClick={() => run(() => socApi.closeIncident(sessionId, incident?.id, alert.id, resolution, summary), 'Closed')}>
            Close
          </button>
        </div>
      )}
    </div>
  )
}

function ServiceImpact({ st }) {
  const services = st.services || []
  if (!services.length) return null
  return (
    <div className="soc-panel p-3" data-testid="soc-service-impact">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">Business services and what they depend on</div>
      <SimDataTable columns={[
        { key: 'name', label: 'Service' },
        { key: 'criticality', label: 'Criticality', render: (r) => <SeverityChip severity={r.criticality} /> },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'up' ? 'success' : 'error'} label={r.status} /> },
        { key: 'deps', label: 'Depends on', render: (r) => [...(r.depends_on || []), ...(r.depends_on_ips || []), ...(r.depends_on_domains || []), ...(r.depends_on_accounts || [])].join(', ') || '-' },
        { key: 'reason', label: 'Why down' },
      ]} rows={services} searchKeys={['name']} />
      {(st.outages || []).length > 0 && (
        <div className="mt-2 text-[11px] text-red-300" data-testid="soc-outages">
          Outages recorded: {(st.outages || []).map((o) => `${o.name} (${o.cause})`).join('; ')}
        </div>
      )}
    </div>
  )
}

export function renderSocCaseworkPage({ nav, st, sessionId, busy, run, forms, setForm }) {
  const form = (k) => forms[k] ?? ''
  if (nav === 'containment') {
    const live = (st.assets || []).filter((a) => !a.quarantined)
    return (
      <div className="space-y-3">
        <h2 className="soc-h">Containment</h2>
        <div className="soc-panel p-3 space-y-2">
          <div className="text-xs font-semibold flex items-center gap-1"><Lock size={13} /> Isolate a host</div>
          <select className="soc-input w-full" aria-label="Host to isolate" value={form('isolate')} onChange={(e) => setForm('isolate', e.target.value)}>
            <option value="">choose a host…</option>
            {live.map((a) => <option key={a.name} value={a.name}>{a.name} - {a.role} ({a.criticality})</option>)}
          </select>
          <button type="button" className="soc-btn-outline" disabled={busy || !form('isolate')}
            onClick={() => run(() => socApi.quarantineHost(sessionId, form('isolate')), 'Host isolated')}><Lock size={13} /> Isolate host</button>
        </div>
        <div className="grid md:grid-cols-2 gap-3">
          <div className="soc-panel p-3 space-y-2">
            <div className="text-xs font-semibold flex items-center gap-1"><Ban size={13} /> Block an IP address at the firewall</div>
            <input className="soc-input w-full font-mono" aria-label="IP address to block" placeholder="203.0.113.5" value={form('ip')} onChange={(e) => setForm('ip', e.target.value)} />
            <button type="button" className="soc-btn-outline" disabled={busy || !form('ip')}
              onClick={() => run(() => socApi.blockIp(sessionId, form('ip').trim()), 'IP blocked')}><Ban size={13} /> Block IP</button>
          </div>
          <div className="soc-panel p-3 space-y-2">
            <div className="text-xs font-semibold flex items-center gap-1"><Globe size={13} /> Block a domain at the proxy and DNS</div>
            <input className="soc-input w-full font-mono" aria-label="Domain to block" placeholder="bad.example" value={form('domain')} onChange={(e) => setForm('domain', e.target.value)} />
            <button type="button" className="soc-btn-outline" disabled={busy || !form('domain')}
              onClick={() => run(() => socApi.blockDomain(sessionId, form('domain').trim()), 'Domain blocked')}><Globe size={13} /> Block domain</button>
          </div>
        </div>
        <div className="soc-panel p-3 text-xs space-y-1" data-testid="soc-containment-state">
          <div><span className="soc-meta-k">Isolated</span> {(st.assets || []).filter((a) => a.quarantined).map((a) => a.name).join(', ') || 'none'}</div>
          <div className="flex flex-wrap gap-1.5 items-center"><span className="soc-meta-k">Blocked IPs</span>
            {(st.blocked_ips || []).map((ip) => <button key={ip} type="button" className="soc-ip-chip font-mono" onClick={() => run(() => socApi.unblockIp(sessionId, ip), 'IP unblocked')}>{ip} ×</button>)}
            {(st.blocked_ips || []).length === 0 && 'none'}</div>
          <div className="flex flex-wrap gap-1.5 items-center"><span className="soc-meta-k">Blocked domains</span>
            {(st.blocked_domains || []).map((d) => <button key={d} type="button" className="soc-ip-chip font-mono" onClick={() => run(() => socApi.unblockDomain(sessionId, d), 'Domain unblocked')}>{d} ×</button>)}
            {(st.blocked_domains || []).length === 0 && 'none'}</div>
        </div>
        <ServiceImpact st={st} />
      </div>
    )
  }
  if (nav === 'identity') {
    return (
      <div className="space-y-3">
        <h2 className="soc-h">Identity</h2>
        <SimDataTable columns={[
          { key: 'user', label: 'Account', sortable: true },
          { key: 'role', label: 'Role' },
          { key: 'kind', label: 'Type', render: (r) => (r.service ? 'service' : r.privileged ? 'privileged' : 'user') },
          { key: 'enabled', label: 'State', render: (r) => <SimStatusBadge status={r.enabled ? 'success' : 'error'} label={r.enabled ? 'Enabled' : 'Disabled'} /> },
          { key: 'must_change_password', label: 'Credentials', render: (r) => (r.must_change_password ? 'reset, sessions revoked' : 'unchanged') },
          { key: 'actions', label: 'Actions', render: (r) => (
            <div className="flex gap-1.5">
              <button type="button" className="soc-btn-outline" disabled={busy} aria-label={`Reset credentials for ${r.user}`}
                onClick={(e) => { e.stopPropagation(); run(() => socApi.resetCredentials(sessionId, r.user), 'Credentials reset') }}><KeyRound size={12} /> Reset</button>
              {r.enabled ? (
                <button type="button" className="soc-btn-outline" disabled={busy} aria-label={`Disable ${r.user}`}
                  onClick={(e) => { e.stopPropagation(); run(() => socApi.disableAccount(sessionId, r.user), 'Account disabled') }}><UserX size={12} /> Disable</button>
              ) : (
                <button type="button" className="soc-btn-outline" disabled={busy} aria-label={`Enable ${r.user}`}
                  onClick={(e) => { e.stopPropagation(); run(() => socApi.enableAccount(sessionId, r.user), 'Account enabled') }}><UserCheck size={12} /> Enable</button>
              )}
            </div>
          ) },
        ]} rows={st.accounts || []} searchKeys={['user', 'role']} emptyMessage="No accounts in this environment." />
      </div>
    )
  }
  if (nav === 'mail') {
    return (
      <div className="space-y-3">
        <h2 className="soc-h">Mail gateway</h2>
        <SimDataTable columns={[
          { key: 'id', label: 'Message', sortable: true },
          { key: 'sender', label: 'From', sortable: true },
          { key: 'subject', label: 'Subject' },
          { key: 'recipients', label: 'Recipients', render: (r) => (r.recipients || []).join(', ') },
          { key: 'url', label: 'Link / attachment', render: (r) => r.url || r.attachment || '-' },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'delivered' ? 'warning' : 'success'} label={r.status} /> },
          { key: 'actions', label: '', render: (r) => r.status === 'delivered' && (
            <button type="button" className="soc-btn-outline" disabled={busy} aria-label={`Purge ${r.id}`}
              onClick={(e) => { e.stopPropagation(); run(() => socApi.purgeEmail(sessionId, r.id), 'Message purged') }}><MailX size={12} /> Purge</button>
          ) },
        ]} rows={st.mailboxes || []} searchKeys={['id', 'sender', 'subject']} emptyMessage="No messages in this environment." />
      </div>
    )
  }
  if (nav === 'services') {
    return (
      <div className="space-y-3">
        <h2 className="soc-h">Service impact</h2>
        <ServiceImpact st={st} />
        {(st.known_ips || []).length > 0 && (
          <div className="soc-panel p-3 text-xs">
            <div className="font-semibold uppercase tracking-wide text-slate-400 mb-1">Known addresses</div>
            {(st.known_ips || []).map((k) => <div key={k.ip}><span className="font-mono">{k.ip}</span> - {k.label}</div>)}
          </div>
        )}
      </div>
    )
  }
  if (nav === 'policy') {
    return (
      <div className="space-y-3">
        <h2 className="soc-h">Severity and ownership policy</h2>
        <SimDataTable columns={[
          { key: 'severity', label: 'Severity', render: (r) => <SeverityChip severity={r.severity} /> },
          { key: 'when', label: 'Use when' },
        ]} rows={st.severity_matrix || []} searchKeys={['when']} />
        <SimDataTable columns={[{ key: 'owner', label: 'Owning team' }, { key: 'for', label: 'Owns' }]} rows={st.ownership || []} searchKeys={['for']} />
        <div className="soc-panel p-3 text-xs">Asset criticality, data class and isolation policy are on the Assets page; they decide how bold you can be.</div>
      </div>
    )
  }
  return null
}

export function CasesPanel({ st, sessionId, busy, run, tray, forms, setForm }) {
  const form = (k) => forms[k] ?? ''
  const alerts = st.alerts || []
  const picked = forms.caseAlerts || []
  const togglePick = (id) => setForm('caseAlerts', picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id])
  return (
    <div className="space-y-3" data-testid="soc-cases">
      <div className="soc-panel p-3 space-y-2">
        <div className="text-xs font-semibold flex items-center gap-1"><FolderPlus size={13} /> Open a case</div>
        <input className="soc-input w-full" aria-label="Case title" placeholder="Case title" value={form('caseTitle')} onChange={(e) => setForm('caseTitle', e.target.value)} />
        <div className="flex flex-wrap gap-2 text-xs">
          {alerts.map((a) => (
            <label key={a.id} className="flex items-center gap-1"><input type="checkbox" checked={picked.includes(a.id)} onChange={() => togglePick(a.id)} /> {a.id}</label>
          ))}
        </div>
        <button type="button" className="soc-btn-primary" disabled={busy || form('caseTitle').trim().length < 5}
          onClick={async () => { const r = await run(() => socApi.createCase(sessionId, form('caseTitle').trim(), picked), 'Case created'); if (r?.ok) { setForm('caseTitle', ''); setForm('caseAlerts', []) } }}>
          Create case
        </button>
      </div>
      {(st.cases || []).map((c) => (
        <CaseCard key={c.id} c={c} st={st} sessionId={sessionId} busy={busy} run={run} tray={tray} />
      ))}
      {(st.journal || []).length > 0 && (
        <div className="soc-panel p-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-1">Analyst timeline</div>
          <ol className="text-[11px] text-slate-300 space-y-0.5 max-h-48 overflow-y-auto font-mono" data-testid="soc-journal">
            {[...(st.journal || [])].reverse().map((j) => (
              <li key={j.seq}>#{j.seq} {j.time.slice(11, 19)} {j.kind}{j.target ? ` ${j.target}` : ''}{j.alert_id ? ` ${j.alert_id}` : ''}{j.count !== undefined ? ` (${j.count} rows)` : ''}</li>
            ))}
          </ol>
        </div>
      )}
    </div>
  )
}

function CaseCard({ c, st, sessionId, busy, run, tray }) {
  const [text, setText] = useState('')
  const [hosts, setHosts] = useState(c.scope?.hosts || [])
  const [accts, setAccts] = useState(c.scope?.accounts || [])
  const [iocs, setIocs] = useState((c.scope?.iocs || []).join(', '))
  const [resolution, setResolution] = useState('')
  const [summary, setSummary] = useState('')
  const toggle = (list, setList, v) => setList(list.includes(v) ? list.filter((x) => x !== v) : [...list, v])
  return (
    <div className="soc-panel p-3 space-y-3" data-testid={`soc-case-${c.id}`}>
      <div className="flex items-center justify-between">
        <div className="font-semibold text-sm">{c.id} - {c.title}</div>
        <SimStatusBadge status={c.status === 'closed' ? 'success' : 'warning'} label={c.status} />
      </div>
      <div className="text-[11px] text-slate-400">Alerts: {(c.alert_ids || []).join(', ') || 'none'}</div>
      <div>
        <div className="text-xs font-semibold flex items-center gap-1 mb-1"><NotebookPen size={13} /> Timeline notes</div>
        <ul className="text-xs space-y-1">
          {(c.notes || []).map((n) => (
            <li key={n.seq} className="border-l-2 border-slate-600 pl-2">{n.text}{n.evidence?.length > 0 && <span className="font-mono text-slate-400"> [{n.evidence.join(', ')}]</span>}</li>
          ))}
        </ul>
        {c.status !== 'closed' && (
          <div className="mt-2 flex gap-2">
            <input className="soc-input flex-1" aria-label={`Note for ${c.id}`} placeholder="What you found and why" value={text} onChange={(e) => setText(e.target.value)} />
            <button type="button" className="soc-btn-outline" disabled={busy || text.trim().length < 15}
              onClick={async () => { const r = await run(() => socApi.addCaseNote(sessionId, c.id, text.trim(), tray), 'Note added'); if (r?.ok) setText('') }}>
              Add note ({tray.length} evidence)
            </button>
          </div>
        )}
      </div>
      {c.status !== 'closed' && (
        <div className="space-y-2">
          <div className="text-xs font-semibold">Scope</div>
          <div className="flex flex-wrap gap-2 text-xs">
            {(st.assets || []).map((a) => <label key={a.name} className="flex items-center gap-1"><input type="checkbox" checked={hosts.includes(a.name)} onChange={() => toggle(hosts, setHosts, a.name)} /> {a.name}</label>)}
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            {(st.accounts || []).filter((a) => a.privileged || a.service || (st.accounts || []).length < 12).map((a) => (
              <label key={a.user} className="flex items-center gap-1"><input type="checkbox" checked={accts.includes(a.user)} onChange={() => toggle(accts, setAccts, a.user)} /> {a.user}</label>
            ))}
          </div>
          <input className="soc-input w-full font-mono" aria-label={`Indicators for ${c.id}`} placeholder="indicators, comma separated" value={iocs} onChange={(e) => setIocs(e.target.value)} />
          <button type="button" className="soc-btn-outline" disabled={busy}
            onClick={() => run(() => socApi.setCaseScope(sessionId, c.id, { hosts, accounts: accts, iocs: iocs.split(',').map((x) => x.trim()).filter(Boolean) }), 'Scope recorded')}>
            Save scope
          </button>
        </div>
      )}
      {c.status !== 'closed' && (
        <div className="space-y-2">
          <div className="text-xs font-semibold">Close the case</div>
          <select className="soc-input w-full" aria-label={`Resolution for ${c.id}`} value={resolution} onChange={(e) => setResolution(e.target.value)}>
            <option value="">resolution…</option>
            {(st.vocab?.resolutions || []).map((d) => <option key={d} value={d}>{label(d)}</option>)}
          </select>
          <textarea className="soc-input w-full" rows={2} aria-label={`Closing summary for ${c.id}`} placeholder="Closing summary" value={summary} onChange={(e) => setSummary(e.target.value)} />
          <button type="button" className="soc-btn-danger" disabled={busy || !resolution}
            onClick={() => run(() => socApi.closeCase(sessionId, c.id, resolution, summary), 'Case closed')}>Close case</button>
        </div>
      )}
      {c.closure && <div className="text-[11px] text-slate-400">Closed as {c.closure.resolution}: {c.closure.summary}</div>}
    </div>
  )
}

export function PlaybookRunner({ pb, st, sessionId, busy, run, graded }) {
  const [target, setTarget] = useState('')
  const options = pb.target_kind === 'host' ? (st.assets || []).map((a) => a.name)
    : pb.target_kind === 'message' ? (st.mailboxes || []).map((m) => m.id) : []
  return (
    <div className="flex items-center gap-2">
      {graded && (pb.target_kind === 'ip' ? (
        <input className="soc-input font-mono" aria-label={`Target for ${pb.name}`} placeholder="IP address" value={target} onChange={(e) => setTarget(e.target.value)} />
      ) : (
        <select className="soc-input" aria-label={`Target for ${pb.name}`} value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="">target {pb.target_kind}…</option>
          {options.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      ))}
      <button type="button" disabled={busy || (graded && !target)} className="soc-btn-outline"
        onClick={() => run(() => socApi.runPlaybook(sessionId, pb.id, target || undefined), `${pb.name} executed`)}>
        <PlayCircle size={13} /> Run
      </button>
    </div>
  )
}
