import { useState } from 'react'

function Card({ title, children, testId }) {
  return (
    <div className="vm-panel" data-testid={testId}>
      <div className="vm-panel-header">{title}</div>
      <div className="vm-panel-body space-y-2">{children}</div>
    </div>
  )
}

/** Site Recovery Manager: pair sites, replicate VMs, protect them, order a recovery plan, test it in an isolated bubble. */
export default function SrmDisasterRecoveryPanel({ srm, linkedMode, vms = [], onAction, acting }) {
  const [address, setAddress] = useState('')
  const [user, setUser] = useState('')
  const [password, setPassword] = useState('')
  const [rpo, setRpo] = useState({})
  const [pgName, setPgName] = useState('')
  const [pgVms, setPgVms] = useState([])
  const [planName, setPlanName] = useState('')
  const [planGroups, setPlanGroups] = useState([])

  if (srm && !srm.pairing) return <LegacySrm srm={srm} linkedMode={linkedMode} onAction={onAction} acting={acting} />

  const paired = srm?.pairing?.connected
  const prod = vms.filter((v) => /-prod-/.test(v.name) && v.name !== 'monitor-prod-01')
  const reps = srm?.replications || {}
  const groups = srm?.protection_groups || []
  const plans = srm?.recovery_plans || []
  const tests = srm?.tests || []
  const ds = srm?.dr_datastore
  const choices = srm?.rpo_choices || [5, 15, 30, 60, 240, 1440]
  const protectedVms = new Set(groups.flatMap((g) => g.vms))
  const free = Object.keys(reps).filter((v) => !protectedVms.has(v))
  const toggle = (list, set, v) => set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v])

  return (
    <div className="space-y-3" data-testid="srm-panel">
      <div className="vm-panel p-4 flex items-center gap-3">
        <span className={`w-11 h-11 rounded-[11px] flex items-center justify-center text-lg ${paired ? 'bg-[rgba(93,184,93,.12)] text-[#5DB85D]' : 'bg-[rgba(217,83,79,.12)] text-[#D9534F]'}`}>{paired ? '✓' : '!'}</span>
        <div className="flex-1">
          <p className="text-sm font-bold text-white m-0">Site Recovery Manager</p>
          <p className="text-xs text-[#8FA5B8] m-0 mt-1">
            {paired ? `Paired: ${srm.site_a} ↔ ${srm.site_b} (${srm.pairing.remote})` : 'The sites are not paired yet'}
          </p>
        </div>
      </div>

      {!paired && (
        <Card title="Pair sites" testId="srm-pair">
          <p className="text-xs text-[#8FA5B8] m-0">Enter the recovery site&apos;s vCenter address and an SSO account that may pair sites.</p>
          <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Remote vCenter address" aria-label="Remote vCenter address" className="vm-input !pl-2 text-xs w-full" />
          <input value={user} onChange={(e) => setUser(e.target.value)} placeholder="SSO user name" aria-label="SSO user name" className="vm-input !pl-2 text-xs w-full" />
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" aria-label="SSO password" className="vm-input !pl-2 text-xs w-full" />
          <button type="button" className="vm-btn vm-btn-blue text-xs" disabled={acting || !address || !user || !password}
            onClick={() => onAction('srm_pair_sites', { address, username: user, password })}>Pair sites</button>
        </Card>
      )}

      {paired && (
        <>
          <Card title={`Replication to ${ds?.name || 'the recovery site'} (${ds ? `${ds.free_gb} GB free` : '—'})`} testId="srm-replication">
            <table className="vm-table">
              <thead><tr><th>VM</th><th>Disk</th><th>Replication</th><th>Objective</th><th>RPO</th><th /></tr></thead>
              <tbody>
                {prod.map((v) => {
                  const r = reps[v.name]
                  const target = srm?.rpo_targets?.[v.name]
                  return (
                    <tr key={v.id} data-testid={`srm-vm-${v.name}`}>
                      <td>{v.name}</td>
                      <td>{v.disk_gb} GB</td>
                      <td>{r ? `${r.state} · every ${r.rpo_min} min` : 'not replicated'}</td>
                      <td>{target ? `${target} min` : '—'}</td>
                      <td>
                        <select value={rpo[v.name] ?? ''} onChange={(e) => setRpo({ ...rpo, [v.name]: e.target.value })} aria-label={`RPO for ${v.name}`} className="vm-input !pl-2 text-xs">
                          <option value="">RPO…</option>
                          {choices.map((c) => <option key={c} value={c}>{c} min</option>)}
                        </select>
                      </td>
                      <td>
                        <button type="button" className="vm-btn text-[10px] py-0.5 px-2" disabled={acting || !rpo[v.name]} aria-label={`Configure replication for ${v.name}`}
                          onClick={() => onAction('srm_set_replication', { vm_name: v.name, rpo_minutes: Number(rpo[v.name]) })}>{r ? 'Reconfigure' : 'Configure'}</button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </Card>

          <Card title="Protection groups" testId="srm-groups">
            <ul className="text-xs text-[#E8EDF2] space-y-1">
              {groups.map((g) => <li key={g.name}>• {g.name}: {g.vms.join(', ')}</li>)}
              {!groups.length && <li className="text-[#8FA5B8]">No protection groups yet.</li>}
            </ul>
            <input value={pgName} onChange={(e) => setPgName(e.target.value)} placeholder="Protection group name" aria-label="Protection group name" className="vm-input !pl-2 text-xs w-full" />
            <div className="flex flex-wrap gap-3 text-xs">
              {free.map((v) => (
                <label key={v} className="flex items-center gap-1">
                  <input type="checkbox" checked={pgVms.includes(v)} onChange={() => toggle(pgVms, setPgVms, v)} aria-label={`Protect ${v}`} /> {v}
                </label>
              ))}
              {!free.length && <span className="text-[#8FA5B8]">Replicate a VM first to protect it.</span>}
            </div>
            <button type="button" className="vm-btn vm-btn-green text-xs" disabled={acting || !pgName.trim() || !pgVms.length}
              onClick={async () => { await onAction('srm_create_protection_group', { name: pgName, vms: pgVms }); setPgVms([]); setPgName('') }}>Create protection group</button>
          </Card>

          <Card title="Recovery plans" testId="srm-plans">
            {plans.map((p) => (
              <div key={p.name} className="border border-[#22303f] rounded p-2" data-testid={`srm-plan-${p.name}`}>
                <div className="flex items-center justify-between text-sm">
                  <span className="text-[#E8EDF2] font-semibold">{p.name}</span>
                  <button type="button" className="vm-btn vm-btn-blue text-xs" disabled={acting || !!srm?.test_env} onClick={() => onAction('srm_test_recovery_plan', { plan: p.name })}>Test</button>
                </div>
                <p className="text-[10px] uppercase text-[#8FA5B8] m-0 mt-2">Start-up order</p>
                <ol className="text-xs space-y-1 mt-1">
                  {p.priority.map((v, i) => (
                    <li key={v} className="flex items-center gap-2">
                      <span className="w-4 text-[#8FA5B8]">{i + 1}</span><span className="flex-1">{v}</span>
                      <button type="button" className="vm-btn text-[10px] py-0 px-1.5" disabled={acting || i === 0} aria-label={`Move ${v} up`}
                        onClick={() => onAction('srm_move_recovery_vm', { plan: p.name, vm_name: v, direction: 'up' })}>↑</button>
                      <button type="button" className="vm-btn text-[10px] py-0 px-1.5" disabled={acting || i === p.priority.length - 1} aria-label={`Move ${v} down`}
                        onClick={() => onAction('srm_move_recovery_vm', { plan: p.name, vm_name: v, direction: 'down' })}>↓</button>
                    </li>
                  ))}
                </ol>
              </div>
            ))}
            {!plans.length && <p className="text-xs text-[#8FA5B8] m-0">No recovery plans yet.</p>}
            <input value={planName} onChange={(e) => setPlanName(e.target.value)} placeholder="Recovery plan name" aria-label="Recovery plan name" className="vm-input !pl-2 text-xs w-full" />
            <div className="flex flex-wrap gap-3 text-xs">
              {groups.map((g) => (
                <label key={g.name} className="flex items-center gap-1">
                  <input type="checkbox" checked={planGroups.includes(g.name)} onChange={() => toggle(planGroups, setPlanGroups, g.name)} aria-label={`Include ${g.name}`} /> {g.name}
                </label>
              ))}
            </div>
            <button type="button" className="vm-btn vm-btn-green text-xs" disabled={acting || !planName.trim() || !planGroups.length}
              onClick={async () => { await onAction('srm_create_recovery_plan', { name: planName, groups: planGroups }); setPlanGroups([]); setPlanName('') }}>Create recovery plan</button>
          </Card>

          {srm?.test_env && (
            <div className="vm-panel border border-[#F5A623] p-3 flex items-center gap-3" data-testid="srm-test-env">
              <p className="flex-1 text-xs text-[#E8EDF2] m-0">A test of {srm.test_env.plan} is running in an isolated network at the recovery site. Production is not affected.</p>
              <button type="button" className="vm-btn text-xs" disabled={acting} onClick={() => onAction('srm_cleanup_test')}>Clean up</button>
            </div>
          )}

          <Card title="Test history" testId="srm-tests">
            {tests.length ? (
              <table className="vm-table">
                <thead><tr><th>#</th><th>Plan</th><th>Result</th><th>Why</th></tr></thead>
                <tbody>
                  {tests.map((t) => (
                    <tr key={t.seq} data-testid={`srm-test-${t.seq}`}>
                      <td>{t.seq}</td><td>{t.plan}</td>
                      <td style={{ color: t.result === 'passed' ? '#5DB85D' : '#D9534F' }}>{t.result}</td>
                      <td className="text-[11px]">{(t.problems || []).join('; ') || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <p className="text-xs text-[#8FA5B8] m-0">No tests have been run.</p>}
          </Card>
        </>
      )}
    </div>
  )
}

/** The original panel, kept as it was for sessions that are not built on the pairing/replication model above. */
function LegacySrm({ srm, linkedMode, onAction, acting }) {
  const [confirmFailover, setConfirmFailover] = useState(false)
  return (
    <div className="space-y-3" data-testid="srm-panel-legacy">
      <div className="vm-panel p-4 flex items-center gap-3">
        <span className={`w-11 h-11 rounded-[11px] flex items-center justify-center text-lg ${srm?.enabled ? 'bg-[rgba(93,184,93,.12)] text-[#5DB85D]' : 'bg-[rgba(217,83,79,.12)] text-[#D9534F]'}`}>
          {srm?.enabled ? '✓' : '!'}
        </span>
        <div className="flex-1">
          <p className="text-sm font-bold text-white m-0">Site Recovery Manager</p>
          <p className="text-xs text-[#8FA5B8] m-0 mt-1">
            {linkedMode ? 'Linked mode active · DC-Prod ↔ DC-DR' : 'Enable linked mode before SRM pairing'}
          </p>
        </div>
        {!srm?.enabled && (
          <button type="button" disabled={acting || !linkedMode} onClick={() => onAction('configure_srm')} className="vm-btn vm-btn-blue text-xs py-2 px-4">
            Configure SRM
          </button>
        )}
      </div>

      {srm?.enabled && (
        <>
          <div className="vm-panel">
            <div className="vm-panel-header">Protection Groups</div>
            <div className="vm-panel-body">
              <ul className="text-xs text-[#E8EDF2] space-y-1">
                {(srm.protection_groups || []).map(pg => (
                  <li key={pg.name}>• {pg.name}: {(pg.vms || []).join(', ')}</li>
                ))}
              </ul>
              <p className="text-xs text-[#8FA5B8] mt-2">Replication: {srm.replication_ok ? 'OK' : 'Not configured'}</p>
            </div>
          </div>

          <div className="vm-panel">
            <div className="vm-panel-header">Recovery Plans</div>
            <div className="vm-panel-body space-y-2">
              {(srm.recovery_plans || []).map(rp => (
                <div key={rp.name} className="flex items-center justify-between text-sm">
                  <span className="text-[#E8EDF2]">{rp.name}</span>
                  <span className="text-xs text-[#5DB85D]">{rp.status}</span>
                </div>
              ))}
              {srm.last_test && (
                <p className="text-xs text-[#8FA5B8]">Last test: {new Date(srm.last_test).toLocaleString()}</p>
              )}
              <div className="flex gap-2 pt-2">
                <button type="button" disabled={acting} onClick={() => onAction('srm_test_recovery')} className="vm-btn vm-btn-blue text-xs">
                  Test Recovery Plan
                </button>
                <button
                  type="button"
                  disabled={acting || (!srm.failover_ready && !srm.replication_ok)}
                  onClick={() => setConfirmFailover(true)}
                  className="vm-btn vm-btn-red text-xs"
                >
                  Planned Migration
                </button>
              </div>
            </div>
          </div>
        </>
      )}

      {confirmFailover && (
        <div className="vm-panel border border-[#D9534F] p-3">
          <p className="text-xs text-[#E8EDF2] mb-2">Execute planned migration to DC-DR?</p>
          <div className="flex gap-2">
            <button type="button" onClick={() => setConfirmFailover(false)} className="vm-btn text-xs">Cancel</button>
            <button
              type="button"
              disabled={acting}
              onClick={async () => {
                await onAction('srm_failover')
                setConfirmFailover(false)
              }}
              className="vm-btn vm-btn-red text-xs"
            >
              Confirm Failover
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
