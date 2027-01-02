import { useState } from 'react'
import { Play, Square, RotateCw } from 'lucide-react'
import { useOS } from '../store'
import { useCtxMenu, Dialog, Tabs } from '../ui'
import { pressable } from '../../../../utils/a11y'

export default function Services() {
  const os = useOS()
  const ctx = useCtxMenu()
  const [sel, setSel] = useState(null)
  const [props, setProps] = useState(null)
  const [sort, setSort] = useState('display')

  const svcs = [...os.services].sort((a, b) => String(a[sort]).localeCompare(String(b[sort])))
  const selected = os.services.find((s) => s.name === sel)

  const start = (name) => {
    os.startService(name)
    if (os.labAction) os.labAction('start_service', { service: name })
  }
  const stop = (name) => {
    os.stopService(name)
    if (os.labAction) os.labAction('stop_service', { service: name })
  }
  const restart = (name) => {
    os.stopService(name)
    setTimeout(() => {
      os.startService(name)
      if (os.labAction) os.labAction('restart_service', { service: name })
    }, 50)
  }

  const rowCtx = (s) => (e) => {
    e.preventDefault(); setSel(s.name)
    ctx.open(e.clientX, e.clientY, [
      { label: 'Start', disabled: s.status === 'Running' || s.startup === 'Disabled', onClick: () => start(s.name) },
      { label: 'Stop', disabled: s.status !== 'Running', onClick: () => stop(s.name) },
      { label: 'Pause', disabled: true }, { label: 'Resume', disabled: true },
      { label: 'Restart', disabled: s.status !== 'Running', onClick: () => restart(s.name) },
      { sep: true }, { label: 'Refresh' }, { label: 'Properties', onClick: () => setProps(s) },
    ])
  }

  return (
    <div className="winos-app">
      <div className="winos-toolbar">
        <strong style={{ fontSize: 13 }}>Services</strong>
        <span style={{ flex: 1 }} />
        <button className="winos-btn" disabled={!selected || selected.status === 'Running' || selected.startup === 'Disabled'} onClick={() => start(sel)}><Play size={13} /> Start</button>
        <button className="winos-btn" disabled={!selected || selected.status !== 'Running'} onClick={() => stop(sel)}><Square size={13} /> Stop</button>
        <button className="winos-btn" disabled={!selected || selected.status !== 'Running'} onClick={() => restart(sel)}><RotateCw size={13} /> Restart</button>
      </div>
      <div className="winos-split">
        {selected && (
          <div style={{ width: 230, flex: 'none', borderRight: '1px solid #e2e2e2', padding: 12, fontSize: 12 }}>
            <div style={{ fontWeight: 600, marginBottom: 6 }}>{selected.display}</div>
            <div style={{ color: '#555', marginBottom: 10, lineHeight: 1.4 }}>{selected.desc}</div>
            {selected.status === 'Running'
              ? <><a style={{ color: '#06c', cursor: 'default' }} {...pressable(() => stop(sel))}>Stop the service</a><br /><a style={{ color: '#06c', cursor: 'default' }} {...pressable(() => restart(sel))}>Restart the service</a></>
              : <a style={{ color: '#06c', cursor: 'default' }} {...pressable(() => selected.startup !== 'Disabled' && start(sel))}>Start the service</a>}
          </div>
        )}
        <div className="winos-main">
          <table className="winos-table">
            <thead><tr>
              <th {...pressable(() => setSort('display'), { role: null })}>Name</th><th>Description</th><th {...pressable(() => setSort('status'), { role: null })}>Status</th><th {...pressable(() => setSort('startup'), { role: null })}>Startup Type</th><th {...pressable(() => setSort('logon'), { role: null })}>Log On As</th>
            </tr></thead>
            <tbody>
              {svcs.map((s) => (
                <tr key={s.name} className={sel === s.name ? 'sel' : ''} {...pressable(() => setSel(s.name), { onDoubleClick: () => setProps(s), role: null })} onContextMenu={rowCtx(s)}>
                  <td>{s.display}</td>
                  <td style={{ maxWidth: 280, overflow: 'hidden', textOverflow: 'ellipsis' }}>{s.desc}</td>
                  <td>{s.status === 'Running' ? <span className="winos-badge ok">Running</span> : ''}</td>
                  <td>{s.startup}</td><td>{s.logon}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="winos-status"><span>{os.services.length} services</span><span>Standard / Extended</span></div>
      {props && <ServiceProps svc={props} onClose={() => setProps(null)} />}
    </div>
  )
}

function toEngineStartup(ui) {
  const raw = String(ui || '').toLowerCase()
  if (raw.includes('disabled')) return 'disabled'
  if (raw.includes('delayed')) return 'automatic-delayed'
  if (raw.includes('auto')) return 'automatic'
  return 'manual'
}

function ServiceProps({ svc, onClose }) {
  const os = useOS()
  const [tab, setTab] = useState('General')
  const live = os.services.find((s) => s.name === svc.name) || svc
  const [startup, setStartup] = useState(live.startup)
  const rec = live.recovery || { reset: 0, actions: [] }
  const kind = (i) => rec.actions?.[i]?.[0] ?? ''
  const [f1, setF1] = useState(kind(0))
  const [f2, setF2] = useState(kind(1))
  const [f3, setF3] = useState(kind(2))
  const [delayMin, setDelayMin] = useState(String(Math.max(1, Math.round(((rec.actions?.[0]?.[1]) || 60000) / 60000))))
  const [resetDays, setResetDays] = useState(String(rec.reset ? Math.max(1, Math.round(rec.reset / 86400)) : 1))
  const [acct, setAcct] = useState(live.logon === 'Local System' ? '' : live.logon)
  const [pw, setPw] = useState('')
  const [note, setNote] = useState('')
  const graded = os.graded && os.labCommand
  const act = (k) => `${k || '""'}/${k ? Math.max(1, Number(delayMin) || 1) * 60000 : 0}`
  const applyRecovery = async () => {
    const cmd = `sc.exe failure ${live.name} reset= ${Math.max(0, Number(resetDays) || 0) * 86400} actions= ${act(f1)}/${act(f2)}/${act(f3)}`
    const r = await os.labCommand(cmd, 'ps')
    setNote(r?.stderr || r?.stdout || 'Recovery options applied.')
  }
  const applyLogon = async () => {
    if (!acct) { setNote('Local System account selected (no change).'); return }
    const r = await os.labCommand(`sc.exe config ${live.name} obj= ${JSON.stringify(acct)}${pw ? ` password= ${JSON.stringify(pw)}` : ''}`, 'ps')
    setNote(r?.stderr || r?.stdout || 'Log on account updated.')
  }
  const applyStartup = () => {
    os.setService(svc.name, { startup })
    if (os.labAction) os.labAction('set_startup', { service: svc.name, startup: toEngineStartup(startup) })
    if (graded && tab === 'Recovery') applyRecovery()
    if (graded && tab === 'Log On') applyLogon()
  }
  return (
    <Dialog title={`${live.display} Properties (Local Computer)`} onClose={onClose} width={460}
      footer={<><button className="winos-btn primary" onClick={() => { applyStartup(); onClose() }}>OK</button><button className="winos-btn" onClick={onClose}>Cancel</button><button className="winos-btn" onClick={applyStartup}>Apply</button></>}>
      <Tabs tabs={['General', 'Log On', 'Recovery', 'Dependencies']} active={tab} onChange={setTab} />
      <div style={{ paddingTop: 12, fontSize: 12.5 }}>
        {tab === 'General' && (
          <div className="winos-grid2">
            <span style={{ color: '#666' }}>Service name:</span><span>{live.name}</span>
            <span style={{ color: '#666' }}>Display name:</span><span>{live.display}</span>
            <span style={{ color: '#666', alignSelf: 'start' }}>Description:</span><textarea aria-label="Description" className="winos-input" rows={3} readOnly value={live.desc} />
            <span style={{ color: '#666' }}>Path to executable:</span><span style={{ fontSize: '0.75rem' }}>{live.binary || 'C:\\Windows\\system32\\svchost.exe -k netsvcs -p'}</span>
            <span style={{ color: '#666' }}>Startup type:</span>
            <select aria-label="Startup type" className="winos-input" value={startup} onChange={(e) => setStartup(e.target.value)}>
              {['Automatic (Delayed)', 'Automatic', 'Manual', 'Disabled'].map((o) => <option key={o}>{o}</option>)}
            </select>
            <span style={{ color: '#666' }}>Service status:</span><span>{['Running', 'Paused'].includes(live.status) ? live.status : 'Stopped'}</span>
            <span /><div style={{ display: 'flex', gap: 6 }}>
              <button className="winos-btn" disabled={['Running', 'Paused'].includes(live.status)} onClick={() => {
                os.startService(live.name)
                if (os.labAction) os.labAction('start_service', { service: live.name })
              }}>Start</button>
              <button className="winos-btn" disabled={!['Running', 'Paused'].includes(live.status)} onClick={() => {
                os.stopService(live.name)
                if (os.labAction) os.labAction('stop_service', { service: live.name })
              }}>Stop</button>
              <button className="winos-btn" disabled={live.status !== 'Running'} onClick={() => {
                os.pauseService(live.name)
                if (os.labAction) os.labAction('pause_service', { service: live.name })
              }}>Pause</button>
              <button className="winos-btn" disabled={live.status !== 'Paused'} onClick={() => {
                os.resumeService(live.name)
                if (os.labAction) os.labAction('resume_service', { service: live.name })
              }}>Resume</button>
            </div>
          </div>
        )}
        {tab === 'Log On' && (
          <div>
            <label style={{ display: 'block', marginBottom: 8 }}><input type="radio" name="logon" checked={!acct} onChange={() => setAcct('')} /> Local System account</label>
            <label style={{ display: 'block', marginBottom: 6 }}><input type="radio" name="logon" checked={!!acct} onChange={() => setAcct(live.logon === 'Local System' ? 'CORP\\' : live.logon)} /> This account:</label>
            <div style={{ marginLeft: 22 }}>
              <input className="winos-input" aria-label="Account" value={acct} onChange={(e) => setAcct(e.target.value)} style={{ width: 240 }} />
              <div style={{ marginTop: 6 }}>Password: <input className="winos-input" aria-label="Password" type="password" value={pw} onChange={(e) => setPw(e.target.value)} /></div>
            </div>
          </div>
        )}
        {tab === 'Recovery' && (
          <div className="winos-grid2">
            {[['First failure', f1, setF1], ['Second failure', f2, setF2], ['Subsequent failures', f3, setF3]].map(([lab, v, set]) => (
              <label key={lab} style={{ display: 'contents' }}>
                <span style={{ color: '#666' }}>{lab}:</span>
                <select className="winos-input" aria-label={lab} value={v} onChange={(e) => set(e.target.value)}>
                  <option value="">Take No Action</option><option value="restart">Restart the Service</option><option value="run">Run a Program</option><option value="reboot">Restart the Computer</option>
                </select>
              </label>
            ))}
            <span style={{ color: '#666' }}>Reset fail count after:</span><span><input className="winos-input" aria-label="Reset days" value={resetDays} onChange={(e) => setResetDays(e.target.value)} style={{ width: 50 }} /> days</span>
            <span style={{ color: '#666' }}>Restart service after:</span><span><input className="winos-input" aria-label="Restart minutes" value={delayMin} onChange={(e) => setDelayMin(e.target.value)} style={{ width: 50 }} /> minutes</span>
          </div>
        )}
        {tab === 'Dependencies' && (
          <div>
            <div style={{ color: '#666', marginBottom: 6 }}>This service depends on the following system components:</div>
            <div style={{ border: '1px solid #ddd', height: 90, overflow: 'auto', marginBottom: 10 }}>
              {(os.graded ? (live.dependsOn || []) : ['Remote Procedure Call (RPC)']).map((d) => <div key={d} className="winos-tree-row">{d}</div>)}
              {os.graded && !(live.dependsOn || []).length && <div className="winos-tree-row">&lt;No dependencies&gt;</div>}
            </div>
            <div style={{ color: '#666', marginBottom: 6 }}>The following system components depend on this service:</div>
            <div style={{ border: '1px solid #ddd', height: 90, overflow: 'auto' }}>
              <div className="winos-tree-row">&lt;No dependencies&gt;</div>
            </div>
          </div>
        )}
      </div>
      {note && <div role="status" data-testid="svc-note" style={{ marginTop: 8, fontSize: 12, color: '#334', whiteSpace: 'pre-wrap' }}>{note}</div>}
    </Dialog>
  )
}
