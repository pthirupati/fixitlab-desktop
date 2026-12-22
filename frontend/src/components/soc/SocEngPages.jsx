import { useState } from 'react'
import { SimDataTable, SimStatusBadge } from '../sim/shared'
import { socApi } from '../../api/soc'

// Detection-engineering pages: rule replay and tuning, log-source health, and ATT&CK technique mapping on an alert.
// Every control calls one engine action; the browser never decides an outcome.

export function RuleTuning({ st, sessionId, busy, run }) {
  const rules = st.det_rules || []
  const [excl, setExcl] = useState({})
  const [thr, setThr] = useState({})
  if (!rules.length) return null
  const act = (payload, msg) => run(() => socApi.action(sessionId, 'tune_rule', payload), msg)
  return (
    <div className="space-y-3" data-testid="rule-tuning">
      <h3 className="soc-h">Rule tuning (replay over indexed logs)</h3>
      {rules.map((r) => (
        <div key={r.id} className="soc-panel p-3 space-y-2" data-testid={`det-rule-${r.id}`}>
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="text-sm font-medium">{r.id}: {r.name}</div>
            <SimStatusBadge status={r.enabled ? 'success' : 'disabled'} label={r.enabled ? 'Enabled' : 'Disabled'} />
          </div>
          <div className="text-xs text-slate-300">Would fire for: <strong data-testid={`rule-fires-${r.id}`}>{(r.fires || []).join(', ') || 'nothing'}</strong> · exclusions: {(r.exclude_ips || []).join(', ') || 'none'}</div>
          <div className="flex gap-2 items-center flex-wrap">
            <label className="text-xs">Threshold (distinct ports)</label>
            <input type="number" className="soc-input w-20" aria-label={`Threshold of ${r.id}`} value={thr[r.id] ?? r.threshold} onChange={(e) => setThr({ ...thr, [r.id]: e.target.value })} />
            <button type="button" className="soc-btn-outline" disabled={busy} onClick={() => act({ rule_id: r.id, threshold: Number(thr[r.id] ?? r.threshold) }, 'Threshold saved')}>Save threshold</button>
            <input className="soc-input w-40" aria-label={`Exclude source IP for ${r.id}`} placeholder="source IP to exclude" value={excl[r.id] || ''} onChange={(e) => setExcl({ ...excl, [r.id]: e.target.value })} />
            <button type="button" className="soc-btn-outline" disabled={busy || !excl[r.id]} onClick={() => act({ rule_id: r.id, add_exclusion: excl[r.id] }, 'Exclusion added')}>Add exclusion</button>
            {(r.exclude_ips || []).map((ip) => (
              <button key={ip} type="button" className="soc-btn-outline" disabled={busy} onClick={() => act({ rule_id: r.id, remove_exclusion: ip }, 'Exclusion removed')}>Remove {ip}</button>
            ))}
            <button type="button" className="soc-btn-outline" disabled={busy} onClick={() => act({ rule_id: r.id, enabled: !r.enabled }, r.enabled ? 'Rule disabled' : 'Rule enabled')}>{r.enabled ? 'Disable' : 'Enable'}</button>
            <button type="button" className="soc-btn-outline" data-testid={`rule-replay-${r.id}`} disabled={busy} onClick={() => run(() => socApi.action(sessionId, 'replay_rule', { rule_id: r.id }), 'Replay finished')}>Replay</button>
          </div>
        </div>
      ))}
    </div>
  )
}

export function LogSources({ st, sessionId, busy, run }) {
  const srcs = st.log_sources || []
  const status = st.eng?.source_status || {}
  const [edit, setEdit] = useState({})
  const cfg = (name, payload, msg) => run(() => socApi.action(sessionId, 'configure_log_source', { name, ...payload }), msg)
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="soc-h">Log sources</h2>
        <button type="button" className="soc-btn-outline" data-testid="logsrc-refresh" disabled={busy} onClick={() => run(() => socApi.action(sessionId, 'view_log_sources', {}), 'Health refreshed')}>Refresh health</button>
      </div>
      <div className="soc-panel p-3 flex gap-3 items-center flex-wrap text-xs" data-testid="siem-components">
        {Object.entries(st.eng?.siem?.components || {}).map(([k, c]) => (
          <span key={k} className="flex items-center gap-2">{k}: up {c.uptime_h} h (boot {c.boot_epoch})
            <button type="button" className="soc-btn-outline" data-testid={`siem-restart-${k}`} disabled={busy}
              onClick={() => run(() => socApi.action(sessionId, 'restart_component', { component: k }), `${k} restarted`)}>Restart {k}</button></span>
        ))}
        <span>Search cache: {st.eng?.siem?.search_cache ?? 0} entries · events replayed after restarts: {st.eng?.siem?.replayed ?? 0}</span>
      </div>
      <p className="text-xs text-slate-400">The collector listens on UDP/TCP 514 and expects every source to report in UTC with the parser that matches its format.</p>
      <SimDataTable rowKey="name" rows={srcs.map((s) => ({ ...s, health: status[s.name] || '' }))} emptyMessage="This lab has no managed log sources." columns={[
        { key: 'name', label: 'Source' },
        { key: 'kind', label: 'Type' },
        { key: 'health', label: 'Health', render: (r) => <SimStatusBadge status={r.health === 'healthy' ? 'success' : 'error'} label={r.health} /> },
        { key: 'dest_port', label: 'Collector port', render: (r) => <input type="number" className="soc-input w-24" aria-label={`Collector port of ${r.name}`} value={edit[`${r.name}.p`] ?? r.dest_port} onChange={(e) => setEdit({ ...edit, [`${r.name}.p`]: e.target.value })} /> },
        { key: 'tz', label: 'Time zone', render: (r) => (
          <select className="soc-input" aria-label={`Time zone of ${r.name}`} value={edit[`${r.name}.z`] ?? r.tz} onChange={(e) => setEdit({ ...edit, [`${r.name}.z`]: e.target.value })}>
            {['UTC', 'UTC+5', 'UTC-5', 'Europe/Berlin', 'America/New_York'].map((z) => <option key={z}>{z}</option>)}</select>) },
        { key: 'parser', label: 'Parser', render: (r) => (
          <select className="soc-input" aria-label={`Parser of ${r.name}`} value={edit[`${r.name}.f`] ?? r.parser} onChange={(e) => setEdit({ ...edit, [`${r.name}.f`]: e.target.value })}>
            {['syslog', 'cef', 'winevt', 'json', 'csv'].map((z) => <option key={z}>{z}</option>)}</select>) },
        { key: 'a', label: '', render: (r) => (
          <button type="button" className="soc-btn-outline" data-testid={`logsrc-save-${r.name}`} disabled={busy}
            onClick={() => cfg(r.name, { dest_port: Number(edit[`${r.name}.p`] ?? r.dest_port), tz: edit[`${r.name}.z`] ?? r.tz, parser: edit[`${r.name}.f`] ?? r.parser }, 'Source saved')}>Apply</button>) },
      ]} />
    </div>
  )
}

export function TechniqueMapper({ alert, st, sessionId, busy, run, tray }) {
  const [tech, setTech] = useState('')
  const techs = st.eng?.techniques
  if (!techs) return null
  return (
    <div className="soc-panel p-3 space-y-2" data-testid="soc-technique">
      <div className="text-xs font-semibold">MITRE ATT&CK technique</div>
      {alert.technique && <div className="text-[11px] text-slate-300">Mapped: <strong>{alert.technique}</strong> ({techs[alert.technique]}) · evidence {(alert.technique_evidence || []).join(', ')}</div>}
      <select className="soc-input w-full" aria-label="Technique" value={tech} onChange={(e) => setTech(e.target.value)}>
        <option value="">choose a technique…</option>
        {Object.entries(techs).map(([id, name]) => <option key={id} value={id}>{id} {name}</option>)}
      </select>
      <button type="button" className="soc-btn-outline" disabled={busy || !tech}
        onClick={() => run(() => socApi.action(sessionId, 'map_technique', { alert_id: alert.id, technique: tech, evidence: tray }), 'Technique mapped')}>
        Map technique ({tray.length} evidence)
      </button>
    </div>
  )
}
