// The workstation: an SSH terminal, the BMC web console and the vendor case portal.
import { useEffect, useRef, useState } from 'react'
import { CaseCard } from './aiHallPanels'

export function promptFor(host, devices) {
  if (!host || host === 'workstation') return 'tech@workstation:~$'
  const [name, mode] = host.split('(')
  const kind = devices.find((d) => d.id === name)?.kind
  if (kind === 'switch' || kind === 'router') return `${host}#`
  if (kind === 'gpu' || kind === 'compute') {
    // Linux hosts carry "(user:cwd[:user exit returns to])"; a bare name is root in /root.
    const [user, cwd] = mode ? mode.replace(/\)$/, '').split(':') : ['root', '/root']
    const home = user === 'root' ? '/root' : `/home/${user}`
    const where = cwd === home || cwd.startsWith(`${home}/`) ? `~${cwd.slice(home.length)}` : cwd
    return `${user}@${name}:${where}${user === 'root' ? '#' : '$'}`
  }
  return `admin@${name}>`
}

/** What `vi`, `vim` or `nano` opens: the file of the simulated host, saved back to it. */
function Editor({ file, save, onClose }) {
  const [text, setText] = useState(file.content)
  const [status, setStatus] = useState('')
  const [saving, setSaving] = useState(false)
  const write = async () => {
    setSaving(true)
    const res = await save(file.host, file.path, text)
    setSaving(false)
    setStatus(res?.ok ? 'Saved' : res?.error || 'The file was not saved')
  }
  // Escape and typed letters stay in the editor: they must not close the workstation or move the walker.
  const onKeyDown = (e) => {
    e.stopPropagation()
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); if (!file.readonly) write() }
  }
  return (
    <div className="aih-editor" role="group" aria-label={`Editing ${file.path}`} onKeyDown={onKeyDown}>
      <div className="aih-row">
        <b>{file.path}{file.readonly ? ' (read-only)' : ''}</b>
        <button type="button" disabled={file.readonly || saving} onClick={write}>Save</button>
        <button type="button" onClick={onClose}>Close editor</button>
        <span role="status">{status}</span>
      </div>
      <textarea aria-label="File contents" value={text} readOnly={file.readonly} autoFocus spellCheck={false}
        onChange={(e) => { setText(e.target.value); setStatus('') }} />
    </div>
  )
}

/** `ssh` moves the session onto a device; `exit` brings it back. */
function Terminal({ devices, exec, save, session, setSession }) {
  const { host, lines, history, editor } = session
  const [line, setLine] = useState('')
  const [cursor, setCursor] = useState(-1)
  const end = useRef(null)
  const input = useRef(null)
  const queue = useRef(Promise.resolve())
  const hostRef = useRef(host)
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'end' }) }, [lines])
  useEffect(() => { input.current?.focus() }, [])

  // Commands typed while one is still running are queued, and run on the host the previous one left us on.
  const submit = (e) => {
    e.preventDefault()
    const cmd = line.trim()
    setLine('')
    setCursor(-1)
    queue.current = queue.current.then(async () => {
      if (cmd === 'clear') { setSession((s) => ({ ...s, lines: [] })); return }
      const from = hostRef.current
      const res = cmd ? await exec(cmd, from) : { ok: true, output: '', host: from }
      if (res.ok) hostRef.current = res.host
      const out = res.ok ? res.output : res.error
      setSession((s) => ({
        host: hostRef.current,
        editor: res.ok && res.editor ? res.editor : s.editor,
        history: cmd ? [...s.history, cmd].slice(-100) : s.history,
        lines: [...s.lines, `${promptFor(from, devices)} ${cmd}`, ...(out ? [out] : [])].slice(-300),
      }))
    })
  }

  const onKeyDown = (e) => {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
    e.preventDefault()
    const next = e.key === 'ArrowUp' ? Math.min(history.length - 1, cursor + 1) : Math.max(-1, cursor - 1)
    setCursor(next)
    setLine(next < 0 ? '' : history[history.length - 1 - next])
  }

  if (editor) {
    return <Editor file={editor} save={save} onClose={() => setSession((s) => ({ ...s, editor: null }))} />
  }
  return (
    <div className="aih-term" onClick={() => input.current?.focus()}>
      <pre data-testid="aih-term-output">{lines.join('\n')}</pre>
      <form onSubmit={submit}>
        <span>{promptFor(host, devices)}</span>
        <input ref={input} value={line} onChange={(e) => setLine(e.target.value)} onKeyDown={onKeyDown}
          aria-label="Terminal command" autoComplete="off" autoCapitalize="off" spellCheck={false} />
      </form>
      <div ref={end} />
    </div>
  )
}

const REDFISH_ID = { Dell: 'System.Embedded.1', HPE: '1', NVIDIA: 'DGX', AMD: 'system' }

/** The web page a BMC serves. Every request goes over the simulated out-of-band network. */
function BmcConsole({ hall, exec }) {
  const nodes = hall.devices.filter((d) => d.bmc_ip)
  const [ip, setIp] = useState(nodes[0]?.bmc_ip || '')
  const [user, setUser] = useState('')
  const [password, setPassword] = useState('')
  const [signedIn, setSignedIn] = useState(false)
  const [error, setError] = useState('')
  const [page, setPage] = useState({ title: '', text: '' })
  const quote = (v) => `'${v.replace(/'/g, '')}'`
  const ipmi = (command) => exec(`ipmitool -I lanplus -H ${ip} -U ${quote(user)} -P ${quote(password)} ${command}`, 'workstation')

  const node = nodes.find((s) => s.bmc_ip === ip)
  const vendorName = node?.bmc_name || 'BMC'
  const redfish = async (title, path) => {
    const res = await exec(`curl -k -u ${quote(`${user}:${password}`)} https://${ip}/redfish/v1${path}`, 'workstation')
    setPage({ title, text: res.ok ? res.output : res.error })
  }
  const show = async (title, command) => {
    const res = await ipmi(command)
    const text = res.ok ? res.output : res.error
    if (text.startsWith('Error:')) { setSignedIn(false); setError(text); return }
    setPage({ title, text })
  }
  const login = async (e) => {
    e.preventDefault()
    setError('')
    const res = await ipmi('chassis status')
    const text = res.ok ? res.output : res.error
    if (text.startsWith('Error:')) { setError(text); return }
    setSignedIn(true)
    setPage({ title: 'Power status', text })
  }

  return (
    <div className="aih-bmc" data-vendor={node?.vendor}>
      <h3 className="aih-bmc-title" data-testid="aih-bmc-title">{vendorName} · {node?.model}</h3>
      <label>BMC address
        <select value={ip} onChange={(e) => { setIp(e.target.value); setSignedIn(false); setError('') }}>
          {nodes.map((s) => <option key={s.id} value={s.bmc_ip}>{s.bmc_ip} ({s.id})</option>)}
        </select>
      </label>
      {!signedIn ? (
        <form onSubmit={login}>
          <label>User<input value={user} onChange={(e) => setUser(e.target.value)} autoComplete="off" /></label>
          <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="off" /></label>
          <button type="submit">Sign in to BMC</button>
          <p className="aih-hint">Training credentials: {hall.bmc_user} / {hall.bmc_password}</p>
        </form>
      ) : (
        <>
          <div className="aih-row">
            <button type="button" onClick={() => show('Power status', 'chassis status')}>Status</button>
            <button type="button" onClick={() => show('Power on', 'chassis power on')}>Power on</button>
            <button type="button" onClick={() => show('Power off', 'chassis power off')}>Power off</button>
            <button type="button" onClick={() => show('Power cycle', 'chassis power cycle')}>Power cycle</button>
            <button type="button" onClick={() => show('Sensors', 'sensor')}>Sensors</button>
            <button type="button" onClick={() => show('Event log (SEL)', 'sel list')}>Event log</button>
            <button type="button" onClick={() => show('Event log', 'sel clear')}>Clear log</button>
            <button type="button" onClick={() => show('Inventory', 'fru')}>Inventory</button>
            <button type="button" onClick={() => show('Virtual console (serial over LAN)', 'sol activate')}>Virtual console</button>
            <button type="button" onClick={() => show('Boot from virtual media next', 'chassis bootdev cdrom')}>Boot from media</button>
            <button type="button" onClick={() => redfish('Redfish: system', `/Systems/${REDFISH_ID[node.vendor]}`)}>Redfish system</button>
            <button type="button" onClick={() => redfish('Redfish: thermal', `/Chassis/${REDFISH_ID[node.vendor]}/Thermal`)}>Redfish thermal</button>
          </div>
          <h4>{page.title}</h4>
          <pre data-testid="aih-bmc-output">{page.text}</pre>
        </>
      )}
      {error && <p className="aih-error" role="alert">{error}</p>}
    </div>
  )
}

export function Workstation({ hall, exec, save, act, busy, session, setSession, onClose }) {
  const [tab, setTab] = useState('term')
  useEffect(() => {
    const onKey = (e) => { if (e.code === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="aih-ws" role="dialog" aria-label="Workstation">
      <header>
        <button type="button" aria-pressed={tab === 'term'} onClick={() => setTab('term')}>Terminal</button>
        <button type="button" aria-pressed={tab === 'bmc'} onClick={() => setTab('bmc')}>BMC web console</button>
        <button type="button" aria-pressed={tab === 'cases'} onClick={() => setTab('cases')}>Support portal</button>
        <span>{hall.workstation_ip} · type help</span>
        <button type="button" onClick={onClose}>Stand up (Esc)</button>
      </header>
      {tab === 'term' && <Terminal devices={hall.devices} exec={exec} save={save} session={session} setSession={setSession} />}
      {tab === 'bmc' && <BmcConsole hall={hall} exec={exec} />}
      {tab === 'cases' && (
        <div className="aih-bmc">
          {hall.tickets.length === 0 && <p>No cases. Open one from the failed part once its support bundle is collected.</p>}
          {[...hall.tickets].reverse().map((t) => <CaseCard key={t.id} ticket={t} act={act} busy={busy} />)}
        </div>
      )}
    </div>
  )
}
