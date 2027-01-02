/**
 * Shared Cloud Shell drawer for Azure / GCP lab consoles.
 * It parses no commands of its own: each line goes to the engine that also answers `az` and `gcloud` in the lab terminal.
 * Learner-facing label: Cloud Shell (never Simulation).
 */
import { useCallback, useRef, useState } from 'react'
import { X, Maximize2, Minimize2, Terminal } from 'lucide-react'
import { capLines } from '../../utils/capLines'

const GCP_RAW_HELP = [
  'Google Cloud Shell: type any gcloud, gsutil or kubectl command for this lab, for example:',
  '  gcloud compute firewall-rules list  |  gcloud compute ssh web01 --command=lsblk',
  '  gcloud sql instances describe sql-prod  |  gcloud run services describe storefront',
  '  gcloud secrets versions access latest --secret=db-password  |  kubectl get pods',
  '  gcloud help   lists every supported command group',
].join('\n')

const RAW_HELP = [
  'Azure Cloud Shell — type any az command for this lab, for example:',
  '  az vm list  |  az vm deallocate -n <vm>  |  az disk list',
  '  az network nsg show -n <nsg>  |  az network watcher test-ip-flow ...',
  '  az role assignment list --all  |  az storage account show -n <name>',
  '  az webapp log tail -n <app>  |  az monitor metrics alert list',
].join('\n')

export default function CloudShellPanel({
  provider = 'azure',
  accent = '#0078d4',
  onClose,
  onRawLine,
  commands = ['az'],
  title,
}) {
  const [maximized, setMaximized] = useState(false)
  const rawHelp = provider === 'gcp' ? GCP_RAW_HELP : RAW_HELP
  const [lines, setLines] = useState([rawHelp])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const endRef = useRef(null)
  const height = maximized ? '70vh' : 280
  const prompt = provider === 'gcp' ? 'cloudshell:~$' : 'azureuser@cloudshell:~$'

  const append = useCallback((text) => {
    setLines((prev) => capLines([...prev, text]))
    setTimeout(() => endRef.current?.scrollIntoView({ behavior: 'smooth' }), 30)
  }, [])

  const runLine = async (e) => {
    e?.preventDefault()
    const line = input.trim()
    if (!line || busy) return
    setInput('')
    append(`${prompt} ${line}`)
    if (line === 'help' || line === 'clear') {
      if (line === 'clear') setLines([])
      else append(rawHelp)
      return
    }
    const program = line.split(/\s+/)[0]
    if (!commands.includes(program)) {
      append(`bash: ${program}: command not found`)
      return
    }
    // The engine parses the full cloud CLI line (same state as the console).
    setBusy(true)
    try {
      const res = await onRawLine(line)
      const text = res?.stdout || res?.message
      if (text) append(text)
      if (res?.stderr) append(res.stderr)
      if (!text && !res?.stderr) append(res?.ok === false ? `ERROR: ${res.error || 'command failed'}` : 'OK')
    } catch (err) {
      const data = err?.response?.data
      append(data?.stderr || (data?.error ? `ERROR: ${data.error}` : `ERROR: ${err?.message || 'request failed'}`))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      className="fixitlab-cloudshell"
      style={{
        height,
        display: 'flex',
        flexDirection: 'column',
        background: '#0c0c0c',
        borderTop: `2px solid ${accent}`,
        color: '#d4d4d4',
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
        fontSize: 12,
      }}
    >
      <div style={{
        height: 32, display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        padding: '0 10px', borderBottom: '1px solid #222', background: '#141414',
      }}>
        <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Terminal size={13} style={{ color: accent }} />
          <strong style={{ color: accent }}>{title || (provider === 'gcp' ? 'Cloud Shell' : 'Azure Cloud Shell')}</strong>
          <span style={{ opacity: 0.5 }}>/home/cloudshell</span>
        </span>
        <span style={{ display: 'flex', gap: 8 }}>
          <button type="button" onClick={() => setMaximized((m) => !m)} style={{ background: 'none', border: 0, color: '#aaa', cursor: 'pointer' }} aria-label={maximized ? 'Restore cloud shell' : 'Maximize cloud shell'}>
            {maximized ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
          </button>
          <button type="button" onClick={onClose} style={{ background: 'none', border: 0, color: '#aaa', cursor: 'pointer' }} aria-label="Close cloud shell">
            <X size={15} />
          </button>
        </span>
      </div>
      <div style={{ flex: 1, overflow: 'auto', padding: 10, whiteSpace: 'pre-wrap' }}>
        {lines.map((l, i) => <div key={`${i}-${l.slice(0, 12)}`}>{l}</div>)}
        <div ref={endRef} />
      </div>
      <form onSubmit={runLine} style={{ display: 'flex', gap: 8, padding: '6px 10px', borderTop: '1px solid #222' }}>
        <span style={{ color: accent, whiteSpace: 'nowrap' }}>{prompt}</span>
        <input aria-label="Type a command — help for list"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={busy}
          autoFocus
          spellCheck={false}
          style={{
            flex: 1, background: 'transparent', border: 0, outline: 'none', color: '#eaeaea',
            fontFamily: 'inherit', fontSize: 12,
          }}
          placeholder="Type a command — help for list"
        />
      </form>
    </div>
  )
}
