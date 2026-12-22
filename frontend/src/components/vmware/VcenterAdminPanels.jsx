import { useState } from 'react'

/* vCenter Administration panels: Certificate Management, Database settings, Single Sign On configuration and
   Linked vCenter Servers. Every control sends one real vCenter operation and shows the refusal text from the
   server; nothing here decides an outcome. */

function useRun(onAction) {
  const [error, setError] = useState('')
  const run = async (action, payload) => {
    setError('')
    try {
      return await onAction(action, payload)
    } catch (e) {
      setError(e?.response?.data?.error || 'Action failed')
      return null
    }
  }
  return [run, error]
}

function Panel({ title, children }) {
  return (
    <div className="vm-panel">
      <div className="vm-panel-header">{title}</div>
      <div className="vm-panel-body">{children}</div>
    </div>
  )
}

function Row({ label, value, color }) {
  return (
    <div className="vm-info-row">
      <span className="vm-info-label">{label}</span>
      <span className="vm-info-value" style={color ? { color } : undefined}>{value ?? '—'}</span>
    </div>
  )
}

function Field({ label, children }) {
  return (
    <label className="block text-[10px] text-[#8fa5b8] mb-1">
      {label}
      {children}
    </label>
  )
}

const fmtDate = (iso) => (iso || '').slice(0, 10)

export function CertificateManagement({ vcenter, onAction, acting }) {
  const [run, error] = useRun(onAction)
  const [days, setDays] = useState('730')
  const cert = vcenter?.cert || {}
  const view = vcenter?.cert_view || {}
  const stale = vcenter?.stale_services || []
  return (
    <div className="space-y-3" data-testid="cert-management">
      <Panel title="Machine SSL certificate">
        <Row label="Subject" value={cert.subject} />
        <Row label="Issuer" value={cert.issuer} />
        <Row label="Serial" value={cert.serial} />
        <Row label="Valid from" value={fmtDate(view.not_before)} />
        <Row label="Valid until" value={fmtDate(view.not_after)} />
        <Row label="Status" value={view.valid ? `Valid (${Math.max(0, Math.round(view.days_left))} days left)` : 'Expired'}
          color={view.valid ? '#5DB85D' : '#D9534F'} />
        {stale.length > 0 && (
          <p className="text-[11px] text-[#F5A623] mt-2" data-testid="cert-stale">
            Not using the current certificate until restarted: {stale.join(', ')}.
          </p>
        )}
      </Panel>
      <Panel title="Renew with VMCA">
        <div className="grid grid-cols-[160px_auto] gap-2 items-end">
          <Field label="Validity (days, 30–730)">
            <input type="number" value={days} onChange={e => setDays(e.target.value)} className="vm-input !pl-3 text-xs mt-1" />
          </Field>
          <button type="button" disabled={acting} onClick={() => run('renew_machine_cert', { validity_days: days })}
            className="vm-btn vm-btn-blue text-xs">Renew</button>
        </div>
        <p className="text-[10px] text-[#8fa5b8] mt-2">A renewed certificate is loaded by each service when it restarts (VAMI &gt; Services).</p>
        {error && <p className="text-[11px] text-[#D9534F] mt-2" data-testid="cert-error">{error}</p>}
      </Panel>
    </div>
  )
}

export function DatabaseSettings({ vcenter, onAction, acting }) {
  const [run, error] = useRun(onAction)
  const [days, setDays] = useState(String(vcenter?.db?.retention_days ?? 180))
  const seat = (vcenter?.partition_view || []).find(p => p.mount === '/storage/seat')
  return (
    <div className="space-y-3" data-testid="db-settings">
      <Panel title="Database">
        <Row label="Partition" value="/storage/seat" />
        <Row label="Used" value={seat ? `${seat.used_gb} of ${seat.size_gb} GB (${seat.used_pct}%)` : '—'}
          color={seat && seat.used_pct >= 80 ? '#D9534F' : '#5DB85D'} />
      </Panel>
      <Panel title="Task and event retention">
        <div className="grid grid-cols-[160px_auto] gap-2 items-end">
          <Field label="Retention (days)">
            <input type="number" value={days} onChange={e => setDays(e.target.value)} className="vm-input !pl-3 text-xs mt-1" />
          </Field>
          <button type="button" disabled={acting} onClick={() => run('set_db_retention', { retention_days: days })}
            className="vm-btn vm-btn-blue text-xs">Save</button>
        </div>
        <p className="text-[10px] text-[#8fa5b8] mt-2">Audit policy requires at least 30 days of tasks and events.</p>
        {error && <p className="text-[11px] text-[#D9534F] mt-2" data-testid="db-error">{error}</p>}
      </Panel>
    </div>
  )
}

export function SsoConfiguration({ vcenter, onAction, acting }) {
  const [run, error] = useRun(onAction)
  const pol = vcenter?.sso?.policy || {}
  const pw = vcenter?.sso?.password_policy || {}
  const [maxFailed, setMaxFailed] = useState(String(pol.max_failed ?? 5))
  const [interval, setInterval_] = useState(String(pol.interval_s ?? 180))
  const [unlock, setUnlock] = useState(String(pol.unlock_s ?? 900))
  return (
    <div className="space-y-3" data-testid="sso-config">
      <Panel title="Lockout policy">
        <div className="grid grid-cols-3 gap-2">
          <Field label="Maximum failed attempts">
            <input type="number" value={maxFailed} onChange={e => setMaxFailed(e.target.value)} className="vm-input !pl-3 text-xs mt-1" />
          </Field>
          <Field label="Failure interval (seconds)">
            <input type="number" value={interval} onChange={e => setInterval_(e.target.value)} className="vm-input !pl-3 text-xs mt-1" />
          </Field>
          <Field label="Unlock time (seconds, 0 = administrator unlocks)">
            <input type="number" value={unlock} onChange={e => setUnlock(e.target.value)} className="vm-input !pl-3 text-xs mt-1" />
          </Field>
        </div>
        <button type="button" disabled={acting} className="vm-btn vm-btn-blue text-xs mt-3"
          onClick={() => run('sso_set_lockout_policy', { max_failed: maxFailed, interval_s: interval, unlock_s: unlock })}>
          Save lockout policy
        </button>
        {error && <p className="text-[11px] text-[#D9534F] mt-2" data-testid="sso-error">{error}</p>}
      </Panel>
      <Panel title="Password policy">
        <Row label="Minimum length" value={pw.min_length} />
        <Row label="Password lifetime" value={`${pw.lifetime_days ?? '—'} days`} />
        <Row label="Complexity" value="Upper and lower case, a digit and a symbol; must not contain the user name" />
      </Panel>
    </div>
  )
}

export function LinkedVcenters({ vcenter, linkedMode, onAction, acting }) {
  const [run, error] = useRun(onAction)
  const elm = vcenter?.elm || {}
  const [ntp, setNtp] = useState('')
  const [peer, setPeer] = useState('')
  const [domain, setDomain] = useState('')
  const skewMin = Math.round(Math.abs(elm.peer_skew_s || 0) / 60)
  return (
    <div className="space-y-3" data-testid="linked-vcenters">
      <Panel title="Linked vCenter Server systems">
        <Row label="This vCenter" value={`${vcenter?.fqdn || 'vcenter.fixitlab.local'} (${vcenter?.sso?.domain || 'vsphere.local'})`} />
        {elm.local_ntp && <Row label="This vCenter's NTP server" value={elm.local_ntp} />}
        <Row label="Enhanced Linked Mode" value={linkedMode ? 'Enabled' : 'Not linked'} color={linkedMode ? '#5DB85D' : '#F5A623'} />
        {elm.joined && <Row label="Linked system" value={`${elm.peer_fqdn} (${elm.peer_domain})`} color="#5DB85D" />}
      </Panel>
      {!elm.joined && (
        <>
          <Panel title={`Appliance management of ${elm.peer_fqdn || 'the other vCenter'} — time`}>
            <Row label="Clock offset from this vCenter" value={skewMin ? `${skewMin} minutes` : 'In sync'} color={skewMin > 5 ? '#D9534F' : '#5DB85D'} />
            <Row label="NTP server" value={elm.peer_ntp || 'Not configured'} />
            <div className="grid grid-cols-[1fr_auto] gap-2 items-end mt-2">
              <Field label="NTP server">
                <input value={ntp} onChange={e => setNtp(e.target.value)} placeholder="ntp server address" className="vm-input !pl-3 text-xs mt-1" />
              </Field>
              <button type="button" disabled={acting} onClick={() => run('elm_sync_dr_time', { ntp_server: ntp })}
                className="vm-btn text-xs">Apply and synchronise</button>
            </div>
          </Panel>
          <Panel title="Join a vCenter Server to this SSO domain">
            <div className="grid grid-cols-2 gap-2">
              <Field label="vCenter Server (FQDN)">
                <input value={peer} onChange={e => setPeer(e.target.value)} placeholder="vcenter FQDN" className="vm-input !pl-3 text-xs mt-1" />
              </Field>
              <Field label="SSO domain to join">
                <input value={domain} onChange={e => setDomain(e.target.value)} placeholder="SSO domain" className="vm-input !pl-3 text-xs mt-1" />
              </Field>
            </div>
            <button type="button" disabled={acting} className="vm-btn vm-btn-blue text-xs mt-3"
              onClick={() => run('elm_join', { vcenter: peer, sso_domain: domain })}>Join</button>
          </Panel>
        </>
      )}
      {error && <p className="text-[11px] text-[#D9534F]" data-testid="elm-error">{error}</p>}
    </div>
  )
}
