// Dev-only harness (not part of the product build): mounts the REAL lab terminal (LabTerminal -> /ws/terminal/<sid>/)
// beside a checklist that calls the REAL validation endpoint, so graded Linux / shell-script labs can be driven in Chrome.
// Auth: the terminal WebSocket authenticates with the httpOnly `access_token` cookie (set by the driver); the check
// button sends the same token as a Bearer header.  Usage: /harness/linux-harness.html?sid=<LabSession id>&slug=<slug>&token=<jwt>
import React, { useCallback, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import '../src/styles/index.css'
import LabTerminal from '../src/components/LabTerminal'
import { useAuthStore } from '../src/store/authStore'

const q = new URLSearchParams(window.location.search)
const sid = q.get('sid') || ''
const slug = q.get('slug') || ''
const token = q.get('token') || ''
useAuthStore.setState({ isAuthenticated: true, accessToken: token || null, user: { email: 'harness@fixitlab.test' } })

function Harness() {
  const [verdict, setVerdict] = useState(null)
  const [busy, setBusy] = useState(false)
  const session = { id: sid, status: 'RUNNING', provider: 'simulation', container_id: `sim-${sid}`, scenario: { slug } }
  const check = useCallback(async () => {
    setBusy(true)
    setVerdict(null)
    try {
      const res = await fetch(`/api/labs/${sid}/validate/`, { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: '{}' })
      setVerdict({ status: res.status, ...(await res.json()) })
    } finally { setBusy(false) }
  }, [])
  useEffect(() => { window.__check = check }, [check])
  const items = verdict?.checklist?.items || verdict?.checklist || []
  return (
    <div style={{ height: '100vh', display: 'flex', fontFamily: 'system-ui, sans-serif' }}>
      <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' }} data-testid="lx-terminal">
        <LabTerminal sessionId={sid} session={session} label={slug} className="flex-1" />
      </div>
      <aside style={{ width: 340, borderLeft: '1px solid #cbd5e1', padding: 12, overflowY: 'auto', background: '#fff', color: '#0f172a' }} data-testid="lx-panel">
        <h2 style={{ fontSize: 14, margin: '0 0 8px' }}>{slug}</h2>
        <button type="button" onClick={check} disabled={busy} data-testid="lx-check" style={{ padding: '6px 12px', borderRadius: 6, border: '1px solid #0f6d5c', background: '#0f6d5c', color: '#fff' }}>
          {busy ? 'Checking…' : 'Check Solution'}
        </button>
        {verdict && (
          <div data-testid="lx-verdict" data-passed={verdict.passed ? 'true' : 'false'} style={{ marginTop: 10, fontSize: 13 }}>
            <strong>{verdict.passed ? 'PASSED' : 'Not yet'}</strong>
            <div style={{ color: '#475569', marginTop: 4, whiteSpace: 'pre-wrap' }}>{verdict.output || verdict.message || ''}</div>
            <ol style={{ paddingLeft: 18, marginTop: 8 }}>
              {(Array.isArray(items) ? items : []).map((it, i) => (
                <li key={i} data-done={it.done || it.passed ? 'true' : 'false'} style={{ margin: '4px 0' }}>
                  {(it.done || it.passed) ? '✔ ' : '○ '}{it.text || it.title || it.objective}
                  {!(it.done || it.passed) && it.detail && <div style={{ color: '#64748b', fontSize: 11 }}>{it.detail}</div>}
                </li>
              ))}
            </ol>
          </div>
        )}
      </aside>
    </div>
  )
}
createRoot(document.getElementById('root')).render(<Harness />)
