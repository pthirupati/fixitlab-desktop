import { useEffect, useMemo, useState } from 'react'
import { Clock, FileCode2, Play, RefreshCw, Save, ShieldCheck, Timer } from 'lucide-react'
import { monitoringApi } from '../../api/monitoring'
import MonitoringGrafanaObjects from './MonitoringGrafanaObjects'

/** The Lab workbench: what an operator does on the servers. Edit prometheus.yml / rule files / alertmanager.yml, run the
 *  checker, reload, query, wait for `for:` periods, manage silences and test routing. Everything it shows is derived by the
 *  backend world model; nothing here grades or decides. */

const BADGE = { up: 'mon-badge-up', ok: 'mon-badge-up', firing: 'mon-badge-down', down: 'mon-badge-down', err: 'mon-badge-down',
  pending: 'mon-badge-warn', inactive: 'mon-badge-up', active: 'mon-badge-warn', expired: 'mon-badge-up' }

export function useRunner(sessionId, onReload) {
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)
  const run = async (action, payload = {}) => {
    setBusy(true)
    try {
      const res = await monitoringApi.action(sessionId, action, payload)
      const text = res?.message || (res?.ok === false ? res?.error : 'Done')
      const bad = res?.ok === false || res?.applied === false || res?.valid === false || res?.success === false
      setMsg({ ok: !bad, text })
      onReload?.()
      return res
    } catch (err) {
      const text = err?.response?.data?.error || err?.message || 'Action failed'
      setMsg({ ok: false, text })
      return err?.response?.data || { ok: false, error: text }
    } finally {
      setBusy(false)
    }
  }
  return { run, msg, busy, setMsg }
}

function Badge({ state }) {
  return <span className={`mon-badge ${BADGE[state] || 'mon-badge-warn'}`}>{state}</span>
}

function Section({ title, sub, children, testId }) {
  return (
    <section className="mon-card mb-3" data-testid={testId}>
      <div className="mb-2"><span className="mon-panel-title">{title}</span>{sub && <span className="mon-panel-sub ml-2">{sub}</span>}</div>
      {children}
    </section>
  )
}

function FilesTab({ view, run, busy }) {
  const files = useMemo(() => view.files || [], [view.files])
  const [path, setPath] = useState(files[0]?.path || '')
  const [drafts, setDrafts] = useState({})
  const current = files.find((f) => f.path === path) || files[0]
  const saved = current?.text ?? ''
  const draft = drafts[current?.path] ?? saved
  const dirty = draft !== saved
  useEffect(() => { if (!path && files[0]) setPath(files[0].path) }, [files, path])
  if (!current) return <div className="mon-panel-sub">No files.</div>
  const isAm = current.kind === 'alertmanager'
  const isGrafana = current.kind === 'grafana'
  const readonly = current.path.endsWith('README')
  const save = async () => {
    const res = await run('mon_file_save', { path: current.path, text: draft })
    if (res?.ok) setDrafts((d) => { const n = { ...d }; delete n[current.path]; return n })
  }
  const check = () => run(isAm ? 'mon_amtool_check' : 'mon_promtool_check', {})
  const reload = () => run(isGrafana ? 'mon_graf_reload_provisioning' : isAm ? 'mon_am_reload' : 'mon_prom_reload', {})
  const rl = (isGrafana ? null : isAm ? view.reload?.alertmanager : view.reload?.prometheus) || {}
  return (
    <div className="grid grid-cols-[220px_1fr] gap-3" data-testid="mon-files">
      <ul className="space-y-1" aria-label="Configuration files">
        {files.map((f) => (
          <li key={f.path}>
            <button type="button" data-testid={`mon-file-${f.path.split('/').pop()}`} onClick={() => setPath(f.path)}
              className={`mon-tab w-full text-left font-mono !text-2xs ${f.path === current.path ? 'mon-tab-active' : ''}`}>
              <FileCode2 size={11} className="inline mr-1" />{f.path.replace('/etc/', '')}{drafts[f.path] != null && drafts[f.path] !== f.text ? ' *' : ''}
            </button>
          </li>
        ))}
      </ul>
      <div>
        <textarea aria-label={`Contents of ${current.path}`} data-testid="mon-file-editor" className="mon-input w-full font-mono !text-[0.75rem] leading-snug"
          rows={22} spellCheck={false} readOnly={readonly} value={draft}
          onChange={(e) => setDrafts((d) => ({ ...d, [current.path]: e.target.value }))} />
        <div className="flex flex-wrap items-center gap-2 mt-2">
          {!readonly && <button type="button" className="mon-btn" disabled={busy || !dirty} onClick={save} data-testid="mon-file-save"><Save size={13} /> Save file</button>}
          {!readonly && (
            <>
              {!isGrafana && <button type="button" className="mon-btn" disabled={busy || dirty} onClick={check} data-testid="mon-file-check"><ShieldCheck size={13} /> {isAm ? 'amtool check-config' : 'promtool check config'}</button>}
              <button type="button" className="mon-btn" disabled={busy || dirty} onClick={reload} data-testid="mon-file-reload"><RefreshCw size={13} /> {isGrafana ? 'Reload provisioning' : isAm ? 'Reload Alertmanager' : 'Reload Prometheus'}</button>
            </>
          )}
          {dirty && <span className="mon-panel-sub">Unsaved changes: save the file before checking or reloading.</span>}
        </div>
        {rl.ok === false && (
          <div className="mon-banner mon-banner-err mt-2" data-testid="mon-reload-error">Last reload failed, previous configuration still running: {rl.error}</div>
        )}
      </div>
    </div>
  )
}

function StatusTab({ view, busy, sessionId }) {
  const [expr, setExpr] = useState('up')
  const [result, setResult] = useState(null)
  const query = async () => {
    const res = await monitoringApi.query(sessionId, expr)
    setResult(res?.result || null)
  }
  return (
    <div data-testid="mon-status">
      <Section title="Targets" sub={`${(view.targets || []).filter((t) => t.health === 'up').length}/${(view.targets || []).length} up`} testId="mon-targets">
        <table className="mon-table"><thead><tr><th>Job</th><th>Instance</th><th>State</th><th>Endpoint</th><th>Error</th></tr></thead>
          <tbody>
            {(view.targets || []).map((t) => (
              <tr key={`${t.job}/${t.instance}`} data-testid={`mon-target-${t.job}-${t.instance}`}>
                <td>{t.job}</td><td className="font-mono">{t.instance}</td><td><Badge state={t.health} /></td>
                <td className="font-mono">{t.scrape_url}</td><td className="text-[#ffb4b4]">{t.last_error}</td>
              </tr>
            ))}
          </tbody></table>
        {(view.dropped || []).length > 0 && <div className="mon-panel-sub mt-2">Dropped by relabeling: {(view.dropped || []).map((d) => `${d.job}/${d.address}`).join(', ')}</div>}
        <div className="mon-panel-sub mt-1">TSDB head series: {view.head_series}</div>
      </Section>
      <Section title="Rules" sub="loaded rule groups" testId="mon-rules">
        <table className="mon-table"><thead><tr><th>Group</th><th>Rule</th><th>Type</th><th>Health</th><th>Expression</th></tr></thead>
          <tbody>
            {(view.rules || []).map((r) => (
              <tr key={`${r.file}/${r.group}/${r.name}`}>
                <td>{r.group}</td><td className="font-mono">{r.name}</td><td>{r.kind}</td><td><Badge state={r.health} /></td>
                <td className="font-mono">{r.expr}{r.error ? <div className="text-[#ffb4b4]">{r.error}</div> : null}</td>
              </tr>
            ))}
            {(view.rules || []).length === 0 && <tr><td colSpan={5} className="mon-panel-sub">No rules loaded.</td></tr>}
          </tbody></table>
      </Section>
      <Section title="Alerts" sub="what is active and where it goes" testId="mon-alerts">
        <table className="mon-table"><thead><tr><th>Alert</th><th>State</th><th>Labels</th><th>Summary</th><th>Delivery</th></tr></thead>
          <tbody>
            {(view.alerts || []).map((a, i) => (
              <tr key={`${a.rule}-${i}`} data-testid={`mon-alert-${a.rule}`}>
                <td className="font-mono">{a.rule}</td><td><Badge state={a.state} /></td>
                <td className="font-mono">{Object.entries(a.labels).filter(([k]) => k !== 'alertname').map(([k, v]) => `${k}="${v}"`).join(' ')}</td>
                <td>{a.annotations?.summary}</td>
                <td data-testid={`mon-delivery-${a.rule}`}>{a.delivery?.state}: {a.delivery?.detail}</td>
              </tr>
            ))}
            {(view.alerts || []).length === 0 && <tr><td colSpan={5} className="mon-panel-sub">No alert is active.</td></tr>}
          </tbody></table>
      </Section>
      <Section title="Query" sub="PromQL against the series Prometheus holds" testId="mon-query">
        <div className="flex gap-2">
          <input aria-label="PromQL expression" data-testid="mon-query-input" className="mon-input flex-1 font-mono" value={expr}
            onChange={(e) => setExpr(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') query() }} />
          <button type="button" className="mon-btn" onClick={query} disabled={busy} data-testid="mon-query-run"><Play size={13} /> Execute</button>
        </div>
        {result?.status === 'error' && <div className="mon-banner mon-banner-err mt-2" data-testid="mon-query-error">{result.error}</div>}
        {result?.status === 'success' && (
          <table className="mon-table mt-2" data-testid="mon-query-result"><tbody>
            {(result.data?.result || []).map((r, i) => (
              <tr key={i}><td className="font-mono">{r.metric ? `{${Object.entries(r.metric).map(([k, v]) => `${k}="${v}"`).join(', ')}}` : ''}</td><td className="font-mono">{Array.isArray(r.value) ? r.value[1] : String(r.value)}</td></tr>
            ))}
            {(result.data?.result || []).length === 0 && <tr><td className="mon-panel-sub">Empty query result</td></tr>}
          </tbody></table>
        )}
      </Section>
    </div>
  )
}

function parseLabels(text) {
  const out = {}
  text.split(',').map((s) => s.trim()).filter(Boolean).forEach((pair) => {
    const i = pair.indexOf('=')
    if (i > 0) out[pair.slice(0, i).trim()] = pair.slice(i + 1).trim().replace(/^"|"$/g, '')
  })
  return out
}

function AlertmanagerTab({ view, run, busy }) {
  const [labels, setLabels] = useState('team=db,severity=critical')
  const [routed, setRouted] = useState(null)
  const [sil, setSil] = useState({ name: 'alertname', value: '', hours: '2', comment: '' })
  const test = async () => {
    const res = await run('mon_am_route_test', { labels: parseLabels(labels) })
    setRouted(res?.ok ? res : null)
  }
  return (
    <div data-testid="mon-am">
      <Section title="Silences" sub="active, pending and expired" testId="mon-silences">
        <table className="mon-table"><thead><tr><th>ID</th><th>Matchers</th><th>Comment</th><th>Ends</th><th>State</th><th /></tr></thead>
          <tbody>
            {(view.silences || []).map((s) => (
              <tr key={s.id} data-testid={`mon-silence-${s.id}`}>
                <td className="font-mono">{s.id}</td>
                <td className="font-mono">{s.matchers.map((m) => `${m.name}${m.isRegex ? '=~' : '='}"${m.value}"`).join(', ')}</td>
                <td>{s.comment}<div className="mon-panel-sub">by {s.created_by}</div></td><td>{s.ends_at}</td><td><Badge state={s.state} /></td>
                <td>{s.state === 'active' && <button type="button" className="mon-btn" disabled={busy} data-testid={`mon-expire-${s.id}`} onClick={() => run('mon_am_expire_silence', { id: s.id })}>Expire</button>}</td>
              </tr>
            ))}
            {(view.silences || []).length === 0 && <tr><td colSpan={6} className="mon-panel-sub">No silences.</td></tr>}
          </tbody></table>
        <div className="flex flex-wrap gap-2 mt-3 items-end">
          <input aria-label="Silence matcher label" className="mon-input w-32" value={sil.name} onChange={(e) => setSil({ ...sil, name: e.target.value })} />
          <input aria-label="Silence matcher value" placeholder="value" className="mon-input w-40" value={sil.value} onChange={(e) => setSil({ ...sil, value: e.target.value })} />
          <input aria-label="Silence hours" className="mon-input w-16" value={sil.hours} onChange={(e) => setSil({ ...sil, hours: e.target.value })} />
          <input aria-label="Silence comment" placeholder="comment" className="mon-input flex-1" value={sil.comment} onChange={(e) => setSil({ ...sil, comment: e.target.value })} />
          <button type="button" className="mon-btn" disabled={busy || !sil.value} data-testid="mon-silence-create"
            onClick={() => run('mon_am_create_silence', { matchers: [{ name: sil.name, value: sil.value, isRegex: false }], hours: Number(sil.hours) || 2, comment: sil.comment })}>Create silence</button>
        </div>
      </Section>
      <Section title="Routing test" sub="like amtool config routes test, against the RUNNING configuration" testId="mon-route-test">
        <div className="flex gap-2">
          <input aria-label="Alert labels" data-testid="mon-route-labels" className="mon-input flex-1 font-mono" value={labels} onChange={(e) => setLabels(e.target.value)} />
          <button type="button" className="mon-btn" disabled={busy} data-testid="mon-route-run" onClick={test}>Test routing</button>
        </div>
        {routed && <div className="mon-code mt-2" data-testid="mon-route-result">{routed.message}</div>}
        <div className="mon-panel-sub mt-2">Receivers defined: {(view.receivers || []).join(', ')}</div>
      </Section>
    </div>
  )
}

const WAITS = [[5, '5 min'], [15, '15 min'], [60, '1 hour']]

export default function MonitoringLabWorkbench({ state, sessionId, onReload, flavor = 'prometheus' }) {
  const view = state?.mon_view
  const { run, msg, busy } = useRunner(sessionId, onReload)
  const [tab, setTab] = useState(flavor === 'grafana' ? 'grafana' : 'files')
  const tabs = useMemo(() => [['files', 'Config files'], ['status', 'Targets, rules, alerts'], ['am', 'Alertmanager'], ['grafana', 'Grafana objects']], [])
  if (!view) return <div className="mon-panel-sub">Loading the workbench…</div>
  return (
    <div data-testid="mon-workbench">
      <div className="mon-card mb-3 flex flex-wrap items-center gap-3">
        <span className="mon-panel-title flex items-center gap-1"><Clock size={13} /> <span data-testid="mon-clock">{view.clock}</span></span>
        <span className="mon-panel-sub">Alerts only move from pending to firing when time passes.</span>
        <span className="flex items-center gap-1 ml-auto"><Timer size={13} />
          {WAITS.map(([m, label]) => (
            <button key={m} type="button" className="mon-btn" disabled={busy} data-testid={`mon-wait-${m}`} onClick={() => run('mon_advance', { minutes: m })}>Wait {label}</button>
          ))}
        </span>
      </div>
      {msg && <div className={`mon-banner ${msg.ok ? '' : 'mon-banner-err'}`} role="status" data-testid="mon-message">{msg.text}</div>}
      <div className="flex gap-1 mb-3" role="tablist">
        {tabs.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} data-testid={`mon-tab-${k}`} className={`mon-tab ${tab === k ? 'mon-tab-active' : ''}`} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>
      {tab === 'files' && <FilesTab view={view} run={run} busy={busy} />}
      {tab === 'status' && <StatusTab view={view} busy={busy} sessionId={sessionId} />}
      {tab === 'am' && <AlertmanagerTab view={view} run={run} busy={busy} />}
      {tab === 'grafana' && <MonitoringGrafanaObjects view={view} run={run} busy={busy} />}
    </div>
  )
}
