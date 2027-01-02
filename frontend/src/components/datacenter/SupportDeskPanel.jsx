import { useMemo, useState } from 'react'
import { datacenterApi } from '../../api/datacenter'

/**
 * Field-support desk for the Dell-style support labs (backend dc_support_actions.py).
 *
 * SIMULATED workflow, not Dell's process or data. Every control maps to one engine action; the engine decides, this panel only
 * sends what the operator typed and prints what the engine answers. Refusals are shown verbatim (the latest call inline, the
 * recent history from state.support.refusals). Nothing is pre-filled for the fields that exist to prove the technician looked
 * at the hardware (service tag, serial printed on the packing slip, serial of the part pulled).
 */

export const CASE_STATES = ['open', 'diagnostics_attached', 'part_dispatched', 'part_received', 'prechecks_done',
  'part_replaced', 'postchecks_passed', 'closed']
export const CASE_LABELS = {
  open: 'Open', diagnostics_attached: 'Diagnostics attached', part_dispatched: 'Part dispatched', part_received: 'Part received',
  prechecks_done: 'Prechecks passed', part_replaced: 'Part replaced', postchecks_passed: 'Post-checks passed', closed: 'Closed',
}
export const SYMPTOMS = ['psu_failure', 'memory_ecc', 'drive_failure', 'fan_failure', 'nic_failure']
export const EPSA_SUITES = ['Quick', 'Memory', 'Storage', 'Power', 'Thermal', 'Network', 'PCIe', 'CPU', 'Burn-In']
// Suggestions only (mirrors the engine catalogue); the engine validates whatever is typed.
export const FW_COMPONENTS = { BMC: ['5.10.50.00', '6.00.10.00', '6.10.30.00', '7.00.00.00'], BIOS: ['2.12.0', '2.13.1', '2.14.0'],
  RAID: ['51.14.0-3900', '51.16.0-4076', '52.22.0-4606'], NIC: ['20.28.2', '22.31.6', '22.38.1'] }

const OK = { color: '#047857' }
const BAD = { color: '#b91c1c' }
const MONO = { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: '0.75rem' }
const BOX = { border: '1px solid #e7d5c8', borderRadius: 8, padding: '8px 10px', marginTop: 8, background: '#fff' }

export function partList(srv) {
  const live = srv?.support?.parts
  if (live && Object.keys(live).length) return Object.values(live)
  return (srv?.inventory?.parts || []).map((p) => ({ id: p.part_id, kind: p.kind, serial: p.serial, part_number: p.part_number, fw: p.fw }))
}

function Result({ res }) {
  if (!res) return null
  const ok = res.ok !== false
  return (
    <div data-testid="support-last-result" data-ok={ok ? 'true' : 'false'} role="status"
      style={{ ...BOX, borderColor: ok ? '#a7f3d0' : '#fecaca', background: ok ? '#ecfdf5' : '#fef2f2' }}>
      <strong style={ok ? OK : BAD}>{ok ? 'Done' : 'Refused'}:</strong>{' '}
      <span data-testid="support-last-result-text">{ok ? (res.message || 'ok') : (res.error || 'refused')}</span>
    </div>
  )
}

function Checks({ title, rec, testid }) {
  if (!rec?.checks) return null
  return (
    <div data-testid={testid} style={{ marginTop: 6 }}>
      <div className="dc-drawer-label">{title} {rec.passed ? <span style={OK}>passed</span> : <span style={BAD}>failed</span>}</div>
      {rec.checks.map((c) => (
        <div key={c.name} style={{ fontSize: 12 }}>
          <span style={c.ok ? OK : BAD}>{c.ok ? 'PASS' : 'FAIL'}</span> {c.name}: <span className="dc-muted">{c.detail}</span>
        </div>
      ))}
    </div>
  )
}

function Timeline({ c }) {
  const reached = new Set((c.history || []).map((h) => h.status))
  return (
    <ol data-testid={`support-timeline-${c.id}`} style={{ display: 'flex', flexWrap: 'wrap', gap: 4, listStyle: 'none', padding: 0, margin: '6px 0' }}>
      {CASE_STATES.map((s) => {
        const done = reached.has(s)
        const cur = c.status === s
        return (
          <li key={s} data-state={s} data-done={done ? 'true' : 'false'} data-current={cur ? 'true' : 'false'}
            style={{ fontSize: '0.75rem', padding: '2px 8px', borderRadius: 999, border: '1px solid ' + (cur ? '#c2410c' : '#d6d3d1'),
              background: done ? (cur ? '#ffedd5' : '#ecfdf5') : '#fafaf9', color: done ? '#1c1917' : '#a8a29e', fontWeight: cur ? 700 : 400 }}>
            {CASE_LABELS[s]}
          </li>
        )
      })}
    </ol>
  )
}

function CaseCard({ c, srv, parts, run, busy, sessionId }) {
  const [partId, setPartId] = useState('')
  const [shipSerial, setShipSerial] = useState('')
  const [chassisTag, setChassisTag] = useState('')
  const [pulledPart, setPulledPart] = useState('')
  const [pulledSerial, setPulledSerial] = useState('')
  const [resolution, setResolution] = useState('')
  const [runId, setRunId] = useState('')
  const runs = srv?.support?.epsa_runs || []
  const d = c.dispatch
  const id = c.id
  return (
    <div data-testid={`support-case-${id}`} data-status={c.status} style={BOX}>
      <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
        <strong style={MONO}>{id}</strong>
        <span className="dc-topology-chip">{c.severity}</span>
        <span>{c.hostname}</span>
        <span className="dc-muted">{String(c.symptom).replace(/_/g, ' ')} · tag {c.service_tag}</span>
      </div>
      <Timeline c={c} />
      {c.diagnostics && (
        <div className="dc-muted" style={{ fontSize: 12 }} data-testid={`support-case-diag-${id}`}>
          Attached report {c.diagnostics.run_id} ({c.diagnostics.suite}): {c.diagnostics.result}
          {(c.diagnostics.findings || []).map((f) => (
            <div key={f.part} style={MONO}>{f.status} {f.part} serial {f.serial}: {f.detail}</div>
          ))}
        </div>
      )}
      {d && (
        <div data-testid={`support-slip-${id}`} style={{ ...BOX, background: '#fffbeb' }}>
          <div className="dc-drawer-label">Packing slip</div>
          <div style={MONO}>part {d.part_id} · P/N {d.part_number} · serial {d.ship_serial} · {d.status}</div>
        </div>
      )}
      {c.replacement && (
        <div className="dc-muted" style={{ fontSize: 12 }}>Replaced {c.replacement.part_id}: {c.replacement.old_serial} to {c.replacement.new_serial}</div>
      )}
      <Checks title="Field-visit prechecks" rec={c.prechecks} testid={`support-prechecks-${id}`} />
      <Checks title="Post-checks" rec={c.postchecks} testid={`support-postchecks-${id}`} />
      {c.resolution && <div className="dc-muted" style={{ fontSize: 12 }}>Resolution: {c.resolution}</div>}

      {c.status === 'open' && (
        <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
          <select className="dc-input" aria-label="ePSA report" value={runId} onChange={(e) => setRunId(e.target.value)}>
            <option value="">Latest covering report</option>
            {runs.map((r) => <option key={r.id} value={r.id}>{r.id} {r.suite} {r.result}</option>)}
          </select>
          <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy} data-testid={`support-attach-${id}`}
            onClick={() => run(() => datacenterApi.supportAttachDiagnostics(sessionId, id, runId))}>Attach diagnostics</button>
        </div>
      )}
      {c.status === 'diagnostics_attached' && (
        <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
          <select className="dc-input" aria-label="Part to dispatch" value={partId} onChange={(e) => setPartId(e.target.value)}>
            <option value="">Select part…</option>
            {parts.map((p) => <option key={p.id} value={p.id}>{p.id} ({p.kind})</option>)}
          </select>
          <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !partId} data-testid={`support-dispatch-${id}`}
            onClick={() => run(() => datacenterApi.supportDispatchPart(sessionId, id, partId))}>Request part dispatch</button>
        </div>
      )}
      {c.status === 'part_dispatched' && (
        <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
          <input className="dc-input" aria-label="Serial on the part label" placeholder="Serial printed on the part label"
            value={shipSerial} onChange={(e) => setShipSerial(e.target.value)} />
          <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !shipSerial} data-testid={`support-receive-${id}`}
            onClick={() => run(() => datacenterApi.supportReceivePart(sessionId, id, shipSerial))}>Receive part</button>
        </div>
      )}
      {c.status === 'part_received' && (
        <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
          <input className="dc-input" aria-label="Service tag read from the chassis" placeholder="Service tag read from the chassis"
            value={chassisTag} onChange={(e) => setChassisTag(e.target.value)} />
          <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !chassisTag} data-testid={`support-prechecks-run-${id}`}
            onClick={() => run(() => datacenterApi.supportPrechecks(sessionId, id, chassisTag))}>Run prechecks</button>
        </div>
      )}
      {c.status === 'prechecks_done' && (
        <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
          <select className="dc-input" aria-label="Slot being replaced" value={pulledPart} onChange={(e) => setPulledPart(e.target.value)}>
            <option value="">Slot…</option>
            {parts.map((p) => <option key={p.id} value={p.id}>{p.id} ({p.kind})</option>)}
          </select>
          <input className="dc-input" aria-label="Serial of the part you pulled" placeholder="Serial of the part you pulled"
            value={pulledSerial} onChange={(e) => setPulledSerial(e.target.value)} />
          <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !pulledPart || !pulledSerial} data-testid={`support-replace-${id}`}
            onClick={() => run(() => datacenterApi.supportReplacePart(sessionId, id, pulledPart, pulledSerial))}>Replace part</button>
        </div>
      )}
      {c.status === 'part_replaced' && (
        <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
          <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy} data-testid={`support-clear-sel-${id}`}
            onClick={() => run(() => datacenterApi.supportClearSel(sessionId, c.asset_id))}>Clear SEL (needs iDRAC session)</button>
          <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy} data-testid={`support-postchecks-run-${id}`}
            onClick={() => run(() => datacenterApi.supportPostchecks(sessionId, id))}>Run post-checks</button>
        </div>
      )}
      {c.status === 'postchecks_passed' && (
        <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
          <input className="dc-input" aria-label="Resolution note" placeholder="Resolution note (10+ characters)" style={{ minWidth: 260 }}
            value={resolution} onChange={(e) => setResolution(e.target.value)} />
          <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy} data-testid={`support-case-cmdb-sync-${id}`}
            onClick={() => run(() => datacenterApi.supportCmdbSync(sessionId, c.asset_id))}>Sync CMDB</button>
          <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !resolution} data-testid={`support-close-${id}`}
            onClick={() => run(() => datacenterApi.supportCloseCase(sessionId, id, resolution))}>Close case</button>
        </div>
      )}
    </div>
  )
}

export default function SupportDeskPanel({ sessionId, servers = [], support = null, selectedServerId = null, fixedAssetId = null, busy = false, call, onClose }) {
  const [assetId, setAssetId] = useState(fixedAssetId || selectedServerId || servers[0]?.id || '')
  const asset = fixedAssetId || assetId
  const srv = servers.find((s) => s.id === asset) || null
  const [last, setLast] = useState(null)
  const [tag, setTag] = useState('')
  const [symptom, setSymptom] = useState('psu_failure')
  const [note, setNote] = useState('')
  const [suite, setSuite] = useState('Quick')
  const [fw, setFw] = useState({ component: 'BMC', version: '', method: 'idrac', down: false })
  const [net, setNet] = useState({ ipv4: '', netmask: '', gateway: '', vlan: '', mode: 'Dedicated' })
  const [cred, setCred] = useState({ user: 'root', pass: '' })
  const [audit, setAudit] = useState(null)
  const [confirmRemoved, setConfirmRemoved] = useState(false)
  const sup = support || {}
  const cases = (sup.cases || []).filter((c) => !asset || c.asset_id === asset)
  const parts = useMemo(() => partList(srv), [srv])
  const bmc = srv?.bmc || {}
  const authed = !!bmc.session?.authenticated
  const cart = sup.crash_cart_asset === asset
  const ssup = srv?.support || {}

  // Every action goes through one wrapper: it records the engine's answer verbatim and lets the parent refresh state.
  const run = async (fn) => {
    const res = await call(fn)
    setLast(res)
    return res
  }
  const A = (fn) => () => run(fn)

  return (
    <section data-testid="support-desk" className="dc-twin-panel dc-light-panel" style={{ minWidth: 0 }}>
      <div className="dc-twin-toolbar">
        <span className="dc-twin-title">Field support desk</span>
        <span className="dc-muted">Modelled workflow: not Dell&apos;s process or data</span>
        {onClose && <button type="button" className="dc-btn-outline dc-btn-xs" onClick={onClose} aria-label="Close support desk">Close</button>}
      </div>

      {!fixedAssetId && (
        <div className="dc-action-row">
          <label className="dc-muted" htmlFor="support-asset">Server</label>
          <select id="support-asset" className="dc-input" value={asset} onChange={(e) => setAssetId(e.target.value)} data-testid="support-asset">
            {servers.map((s) => <option key={s.id} value={s.id}>{s.hostname} ({s.rack} U{s.u_slot})</option>)}
          </select>
        </div>
      )}
      {srv && (
        <div className="dc-muted" style={{ fontSize: 12 }} data-testid="support-server-line">
          {srv.hostname} · {srv.vendor} {srv.model} · service tag {srv.service_tag || 'unknown'} · power {srv.power_state} · iDRAC {authed ? 'signed in' : 'signed out'}{cart ? ' · crash cart connected' : ''}
        </div>
      )}

      <Result res={last} />

      <div className="dc-drawer-label mt-2">iDRAC session</div>
      {authed ? (
        <div className="dc-action-row">
          <span className="dc-text-ok">Signed in as {bmc.session?.user}</span>
          <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy} data-testid="support-idrac-logout"
            onClick={A(() => datacenterApi.bmcLogout(sessionId, asset))}>Sign out</button>
        </div>
      ) : (
        <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
          <input className="dc-input" aria-label="iDRAC user" value={cred.user} onChange={(e) => setCred({ ...cred, user: e.target.value })} style={{ width: 90 }} />
          <input className="dc-input" aria-label="iDRAC password" type="password" value={cred.pass} placeholder="password"
            onChange={(e) => setCred({ ...cred, pass: e.target.value })} style={{ width: 120 }} />
          <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy || !cred.user || !cred.pass} data-testid="support-idrac-login"
            onClick={A(() => datacenterApi.bmcLogin(sessionId, asset, cred.user, cred.pass))}>Sign in</button>
          {bmc.login_hint && <span className="dc-muted">Lab hint: {bmc.login_hint}</span>}
        </div>
      )}

      <div className="dc-drawer-label mt-2">ePSA diagnostics</div>
      <div className="dc-action-row">
        <select className="dc-input" aria-label="ePSA suite" value={suite} onChange={(e) => setSuite(e.target.value)} data-testid="support-epsa-suite">
          {EPSA_SUITES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !asset} data-testid="support-epsa-run"
          onClick={A(() => datacenterApi.supportRunEpsa(sessionId, asset, suite))}>Run ePSA</button>
      </div>
      {(ssup.epsa_runs || []).slice(0, 4).map((r) => (
        <div key={r.id} data-testid={`support-epsa-${r.id}`} style={{ fontSize: 12, marginTop: 4 }}>
          <strong style={MONO}>{r.id}</strong> {r.suite}: <span style={r.result === 'PASS' ? OK : BAD}>{r.result}</span>
          {(r.findings || []).map((f) => <div key={f.part} style={MONO}>{f.status} {f.part} serial {f.serial}: {f.detail}</div>)}
        </div>
      ))}

      <div className="dc-drawer-label mt-2">Support cases</div>
      <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
        <input className="dc-input" aria-label="Service tag" placeholder="Service tag from the chassis" value={tag} onChange={(e) => setTag(e.target.value)} />
        <select className="dc-input" aria-label="Symptom" value={symptom} onChange={(e) => setSymptom(e.target.value)}>
          {SYMPTOMS.map((s) => <option key={s} value={s}>{s.replace(/_/g, ' ')}</option>)}
        </select>
        <input className="dc-input" aria-label="Case note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !tag || !asset} data-testid="support-open-case"
          onClick={A(() => datacenterApi.supportOpenCase(sessionId, { asset_id: asset, service_tag: tag, symptom, note }))}>Open case</button>
      </div>
      {cases.length === 0 && <p className="dc-muted" data-testid="support-no-cases">No support case for this server yet.</p>}
      {cases.map((c) => <CaseCard key={c.id} c={c} srv={srv} parts={parts} run={run} busy={busy} sessionId={sessionId} />)}

      <div className="dc-drawer-label mt-2">Firmware update</div>
      <div className="dc-muted" style={{ fontSize: 12 }} data-testid="support-fw-installed">
        Installed: {Object.entries(srv?.inventory?.firmware || {}).map(([k, v]) => `${k.toUpperCase()} ${v}`).join(' · ') || 'unknown'}
      </div>
      <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
        <select className="dc-input" aria-label="Firmware component" value={fw.component} onChange={(e) => setFw({ ...fw, component: e.target.value, version: '' })}>
          {Object.keys(FW_COMPONENTS).map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <input className="dc-input" aria-label="Firmware version" list="support-fw-versions" placeholder="version" value={fw.version}
          onChange={(e) => setFw({ ...fw, version: e.target.value })} />
        <datalist id="support-fw-versions">{FW_COMPONENTS[fw.component].map((v) => <option key={v} value={v} />)}</datalist>
        <select className="dc-input" aria-label="Update method" value={fw.method} onChange={(e) => setFw({ ...fw, method: e.target.value })}>
          <option value="idrac">iDRAC (web/Redfish)</option>
          <option value="lifecycle_controller">Lifecycle Controller (crash cart)</option>
        </select>
        <label className="dc-muted" style={{ fontSize: 12 }}>
          <input type="checkbox" checked={fw.down} onChange={(e) => setFw({ ...fw, down: e.target.checked })} /> allow downgrade
        </label>
        <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !fw.version || !asset} data-testid="support-fw-update"
          onClick={A(() => datacenterApi.supportUpdateFirmware(sessionId, asset, fw.component, fw.version, fw.method, fw.down))}>Update firmware</button>
      </div>
      {(ssup.fw_log || []).slice(0, 4).map((e) => (
        <div key={e.seq} style={MONO}>{e.method}: {e.component} {e.from} to {e.to}</div>
      ))}

      <div className="dc-drawer-label mt-2">iDRAC network, crash cart and reachability</div>
      <div className="dc-muted" style={{ fontSize: 12 }} data-testid="support-idrac-net">
        Current: {bmc.network ? `${bmc.network.ipv4} / ${bmc.network.netmask} gw ${bmc.network.gateway} VLAN ${bmc.network.vlan} ${bmc.network.mode}` : 'unknown'}
        {' '}· jump host {sup.mgmt?.jump_host || 'unknown'}
      </div>
      <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
        <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy || !asset} data-testid="support-cart-connect"
          onClick={A(() => datacenterApi.supportCrashCart(sessionId, asset, 'connect'))}>Connect crash cart</button>
        <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy || !asset || !cart} data-testid="support-cart-disconnect"
          onClick={A(() => datacenterApi.supportCrashCart(sessionId, asset, 'disconnect'))}>Disconnect crash cart</button>
        <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy || !asset} data-testid="support-bmc-probe"
          onClick={A(() => datacenterApi.supportBmcProbe(sessionId, asset))}>Probe iDRAC from jump host</button>
        <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy || !asset} data-testid="support-bmc-reset"
          onClick={A(() => datacenterApi.supportBmcReset(sessionId, asset))}>Reset iDRAC</button>
      </div>
      <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
        {['ipv4', 'netmask', 'gateway', 'vlan'].map((k) => (
          <input key={k} className="dc-input" aria-label={`iDRAC ${k}`} placeholder={k} value={net[k]} style={{ width: k === 'vlan' ? 70 : 120 }}
            onChange={(e) => setNet({ ...net, [k]: e.target.value })} />
        ))}
        <select className="dc-input" aria-label="iDRAC NIC selection" value={net.mode} onChange={(e) => setNet({ ...net, mode: e.target.value })}>
          <option>Dedicated</option><option>Shared</option>
        </select>
        <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !asset} data-testid="support-idrac-apply"
          onClick={A(() => {
            const body = Object.fromEntries(Object.entries(net).filter(([, v]) => v !== ''))
            return datacenterApi.supportIdracSettings(sessionId, asset, body)
          })}>Apply iDRAC settings</button>
      </div>
      {(ssup.probes || []).slice(0, 2).map((p) => (
        <div key={p.seq} data-testid="support-probe" data-reachable={p.reachable ? 'true' : 'false'} style={{ fontSize: 12, marginTop: 4 }}>
          <span style={p.reachable ? OK : BAD}>{p.reachable ? 'reachable' : 'NOT reachable'}</span> {p.ip}
          {(p.checks || []).filter((c) => !c.ok).map((c) => <div key={c.name} className="dc-muted">{c.name}: {c.detail}</div>)}
        </div>
      ))}

      <div className="dc-drawer-label mt-2">Parts and CMDB</div>
      <table style={{ width: '100%', fontSize: '0.75rem', ...MONO }} data-testid="support-parts">
        <thead><tr><th align="left">Part</th><th align="left">iDRAC serial</th><th align="left">CMDB serial</th></tr></thead>
        <tbody>
          {parts.map((p) => {
            const rec = (srv?.inventory?.parts || []).find((r) => r.part_id === p.id)
            const drift = rec && rec.serial !== p.serial
            return (
              <tr key={p.id} data-drift={drift ? 'true' : 'false'}>
                <td>{p.id}</td><td>{p.serial}</td><td style={drift ? BAD : undefined}>{rec ? rec.serial : 'not in CMDB'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <div className="dc-action-row" style={{ flexWrap: 'wrap' }}>
        <button type="button" className="dc-btn-outline dc-btn-xs" disabled={busy} data-testid="support-cmdb-audit"
          onClick={async () => { const r = await run(() => datacenterApi.supportCmdbAudit(sessionId)); if (r?.drift) setAudit(r.drift) }}>Run CMDB audit</button>
        <label className="dc-muted" style={{ fontSize: 12 }}>
          <input type="checkbox" checked={confirmRemoved} onChange={(e) => setConfirmRemoved(e.target.checked)} /> confirm retired parts
        </label>
        <button type="button" className="dc-btn-primary dc-btn-xs" disabled={busy || !asset} data-testid="support-cmdb-sync"
          onClick={A(() => datacenterApi.supportCmdbSync(sessionId, asset, confirmRemoved ? { confirm_removed: true } : {}))}>Sync CMDB for this server</button>
      </div>
      {audit && (
        <div data-testid="support-cmdb-drift" style={{ fontSize: 12, marginTop: 4 }}>
          {audit.length === 0 && <span style={OK}>No differences.</span>}
          {audit.map((d) => (
            <div key={`${d.asset_id}-${d.part_id}-${d.type}`} style={MONO}>{d.hostname} {d.part_id}: {d.type} (iDRAC {d.discovered || '-'} vs CMDB {d.cmdb || '-'})</div>
          ))}
        </div>
      )}

      {(sup.refusals || []).length > 0 && (
        <details data-testid="support-refusals" style={{ marginTop: 8 }}>
          <summary className="dc-muted">Refusals the engine recorded ({sup.refusals.length})</summary>
          {sup.refusals.slice(0, 8).map((r) => <div key={r.seq} style={{ ...MONO, ...BAD }}>#{r.seq} {r.error}</div>)}
        </details>
      )}
    </section>
  )
}
