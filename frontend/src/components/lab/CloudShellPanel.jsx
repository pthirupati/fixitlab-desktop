/**
 * Shared Cloud Shell drawer for Azure / GCP lab consoles.
 * Parses a small subset of az / gcloud commands and calls the tech API action.
 * Learner-facing label: Cloud Shell (never Simulation).
 */
import { useCallback, useRef, useState } from 'react'
import { X, Maximize2, Minimize2, Terminal } from 'lucide-react'
import { capLines } from '../../utils/capLines'

function parseAzureLine(line) {
  const parts = line.trim().split(/\s+/).filter(Boolean)
  if (!parts.length || parts[0] !== 'az') return null
  // az vm start --name X
  if (parts[1] === 'vm' && parts[2] === 'start') {
    const i = parts.indexOf('--name')
    return { action: 'start_vm', payload: { name: parts[i + 1] || parts[3] } }
  }
  if (parts[1] === 'vm' && parts[2] === 'stop') {
    const i = parts.indexOf('--name')
    return { action: 'stop_vm', payload: { name: parts[i + 1] || parts[3] } }
  }
  if (parts[1] === 'vm' && parts[2] === 'restart') {
    const i = parts.indexOf('--name')
    return { action: 'restart_vm', payload: { name: parts[i + 1] || parts[3] } }
  }
  if (parts[1] === 'vm' && parts[2] === 'resize') {
    const ni = parts.indexOf('--name')
    const si = parts.indexOf('--size')
    return { action: 'resize_vm', payload: { name: parts[ni + 1], size: parts[si + 1] } }
  }
  if (parts[1] === 'group' && parts[2] === 'create') {
    const i = parts.indexOf('--name')
    return { action: 'create_resource_group', payload: { name: parts[i + 1] } }
  }
  if (parts[1] === 'storage' && parts[2] === 'account' && parts[3] === 'create') {
    const i = parts.indexOf('--name')
    return { action: 'create_storage_account', payload: { name: parts[i + 1] } }
  }
  if (parts[1] === 'role' && parts[2] === 'assignment' && parts[3] === 'create') {
    const ai = parts.indexOf('--assignee')
    const ri = parts.indexOf('--role')
    return { action: 'assign_role', payload: { principal: parts[ai + 1], role: parts[ri + 1] } }
  }
  return { help: true }
}

function tokenize(line) {
  const out = []
  const re = /"([^"]*)"|'([^']*)'|(\S+)/g
  let m
  while ((m = re.exec(line)) !== null) out.push(m[1] ?? m[2] ?? m[3])
  // join `--flag="a b"` pieces: the regex above splits `--command="x y"` into `--command=` and `x y`
  const joined = []
  for (const t of out) {
    if (joined.length && joined[joined.length - 1].endsWith('=')) joined[joined.length - 1] += t
    else joined.push(t)
  }
  return joined
}

function flagsOf(parts) {
  const pos = []
  const f = {}
  for (let i = 0; i < parts.length; i += 1) {
    const t = parts[i]
    if (t.startsWith('--')) {
      const eq = t.indexOf('=')
      if (eq > 0) f[t.slice(2, eq)] = t.slice(eq + 1)
      else if (i + 1 < parts.length && !parts[i + 1].startsWith('--')) { f[t.slice(2)] = parts[i + 1]; i += 1 } else f[t.slice(2)] = true
    } else pos.push(t)
  }
  return { pos, f }
}

const list = (v) => (typeof v === 'string' ? v.split(',').map((x) => x.trim()).filter(Boolean) : [])
const gb = (v) => Number(String(v || '').replace(/[^0-9]/g, ''))

function parseGcpLine(line) {
  const parts = tokenize(line.trim())
  if (!parts.length || parts[0] !== 'gcloud') return null
  const { pos, f } = flagsOf(parts.slice(1))
  const [g1, g2, g3, g4] = pos
  if (g1 === 'compute' && g2 === 'instances') {
    const name = pos[3]
    if (g3 === 'start') return { action: 'start_instance', payload: { name } }
    if (g3 === 'stop') return { action: 'stop_instance', payload: { name } }
    if (g3 === 'reset') return { action: 'reset_instance', payload: { name } }
    if (g3 === 'set-machine-type') return { action: 'set_machine_type', payload: { instance_name: name, machine_type: f['machine-type'] } }
    if (g3 === 'attach-disk') return { action: 'attach_disk', payload: { instance_name: name, disk_name: f.disk, device_name: f['device-name'], mode: f.mode || 'rw' } }
    if (g3 === 'detach-disk') return { action: 'detach_disk', payload: { disk_name: f.disk } }
    if (g3 === 'set-scheduling') {
      const p = { instance_name: name }
      if (f['provisioning-model']) p.provisioning_model = f['provisioning-model']
      if (f['restart-on-failure'] !== undefined) p.automatic_restart = true
      if (f['no-restart-on-failure'] !== undefined) p.automatic_restart = false
      if (f['maintenance-policy']) p.on_host_maintenance = f['maintenance-policy']
      return { action: 'set_scheduling', payload: p }
    }
    if (g3 === 'set-service-account') {
      return { action: 'set_service_account', payload: { instance_name: name, service_account: f['service-account'], scopes: list(f.scopes) } }
    }
  }
  if (g1 === 'compute' && g2 === 'ssh') {
    return { action: 'ssh_exec', payload: { instance_name: g3, command: f.command || 'hostname', via_iap: f['tunnel-through-iap'] !== undefined } }
  }
  if (g1 === 'compute' && g2 === 'disks') {
    if (g3 === 'create') return { action: 'create_disk', payload: { name: g4, size_gb: gb(f.size) || 100 } }
    if (g3 === 'snapshot') return { action: 'create_snapshot', payload: { disk_name: g4, name: f['snapshot-names'] } }
    if (g3 === 'resize') return { action: 'resize_disk', payload: { disk_name: g4, size_gb: gb(f.size) } }
  }
  if (g1 === 'compute' && g2 === 'firewall-rules') {
    if (g3 === 'delete') return { action: 'delete_firewall_rule', payload: { name: g4 } }
    const body = {}
    const ranges = list(f['source-ranges'] || f['destination-ranges'])
    if (f.allow || f.rules) { body.protocols = f.allow || f.rules; body.action = f.allow ? 'ALLOW' : String(f.action || 'ALLOW').toUpperCase() }
    if (f.action && !f.allow && !f.rules) body.action = String(f.action).toUpperCase()
    if (f.priority !== undefined) body.priority = Number(f.priority)
    if (f['target-tags'] !== undefined) body.target_tags = list(f['target-tags'])
    if (f['destination-ranges']) body.destination_ranges = ranges
    else if (f['source-ranges']) body.source_ranges = ranges
    if (f.disabled !== undefined) body.disabled = true
    if (f['no-disabled'] !== undefined) body.disabled = false
    if (g3 === 'create') return { action: 'create_firewall_rule', payload: { name: g4, direction: String(f.direction || 'INGRESS').toUpperCase(), ...body } }
    if (g3 === 'update') return { action: 'update_firewall_rule', payload: { name: g4, ...body } }
  }
  if (g1 === 'compute' && g2 === 'routes' && g3 === 'delete') return { action: 'delete_route', payload: { name: g4 } }
  if (g1 === 'compute' && g2 === 'routers') {
    if (g3 === 'create') return { action: 'create_router', payload: { name: g4, region: f.region || 'us-central1', network: f.network } }
    if (g3 === 'nats' && g4 === 'create') {
      return { action: 'create_nat', payload: { name: pos[4], router: f.router, subnets: f['nat-all-subnet-ip-ranges'] !== undefined ? [] : list(f['nat-custom-subnet-ip-ranges']) } }
    }
  }
  if (g1 === 'storage' && g2 === 'buckets') {
    const bucket = (pos[3] || '').replace(/^gs:\/\//, '')
    if (g3 === 'create') return { action: 'create_bucket', payload: { name: bucket } }
    if (g3 === 'update') {
      if (f['uniform-bucket-level-access'] !== undefined) return { action: 'set_bucket_uniform_access', payload: { bucket, enabled: true } }
      if (f['no-uniform-bucket-level-access'] !== undefined) return { action: 'set_bucket_uniform_access', payload: { bucket, enabled: false } }
      if (f['public-access-prevention'] !== undefined) return { action: 'set_bucket_public_access_prevention', payload: { bucket, value: f['public-access-prevention'] === true ? 'enforced' : f['public-access-prevention'] } }
    }
    if (g3 === 'add-iam-policy-binding') return { action: 'add_bucket_iam', payload: { bucket, member: f.member, role: f.role } }
    if (g3 === 'remove-iam-policy-binding') return { action: 'remove_bucket_iam', payload: { bucket, member: f.member, role: f.role } }
  }
  if (g1 === 'projects' && g2 === 'add-iam-policy-binding') return { action: 'add_iam_binding', payload: { member: f.member, role: f.role } }
  if (g1 === 'projects' && g2 === 'remove-iam-policy-binding') return { action: 'remove_iam_binding', payload: { member: f.member, role: f.role } }
  return { help: true }
}

const HELP = {
  azure: [
    'Azure Cloud Shell — supported commands:',
    '  az vm start --name <vm>',
    '  az vm stop --name <vm>',
    '  az vm restart --name <vm>',
    '  az vm resize --name <vm> --size Standard_B2s',
    '  az group create --name <rg>',
    '  az storage account create --name <name>',
    '  az role assignment create --assignee <user> --role Reader',
  ].join('\n'),
  gcp: [
    'Google Cloud Shell: supported commands',
    '  gcloud compute instances start|stop|reset <name>',
    '  gcloud compute instances set-machine-type <name> --machine-type=e2-standard-2',
    '  gcloud compute instances attach-disk <vm> --disk=<d> --device-name=data1 --mode=rw',
    '  gcloud compute instances set-scheduling <vm> --provisioning-model=STANDARD --restart-on-failure --maintenance-policy=MIGRATE',
    '  gcloud compute instances set-service-account <vm> --service-account=<email> --scopes=cloud-platform',
    '  gcloud compute ssh <vm> --command="lsblk" [--tunnel-through-iap]',
    '  gcloud compute disks create|snapshot|resize <name> [--size=200GB]',
    '  gcloud compute firewall-rules create|update|delete <name> --allow=tcp:22 --source-ranges=... --target-tags=... --priority=...',
    '  gcloud compute routes delete <name>   |   gcloud compute routers create <r> --region=... --network=...',
    '  gcloud compute routers nats create <nat> --router=<r> --nat-all-subnet-ip-ranges',
    '  gcloud storage buckets create|update gs://<b> [--uniform-bucket-level-access] [--public-access-prevention]',
    '  gcloud storage buckets add-iam-policy-binding|remove-iam-policy-binding gs://<b> --member=... --role=...',
    '  gcloud projects add-iam-policy-binding|remove-iam-policy-binding --member=... --role=...',
  ].join('\n'),
}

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
  onCommand,
  onRawLine,
  rawPrefixes = ['az '],
  title,
}) {
  const [maximized, setMaximized] = useState(false)
  const rawHelp = provider === 'gcp' ? GCP_RAW_HELP : RAW_HELP
  const [lines, setLines] = useState([onRawLine ? rawHelp : (HELP[provider] || '')])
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
      else append(onRawLine ? rawHelp : HELP[provider])
      return
    }
    if (onRawLine && rawPrefixes.some((pre) => line.startsWith(pre))) {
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
      return
    }
    const parsed = provider === 'gcp' ? parseGcpLine(line) : parseAzureLine(line)
    if (!parsed) {
      append(`bash: ${line.split(/\s+/)[0]}: command not found`)
      return
    }
    if (parsed.help) {
      append(HELP[provider])
      return
    }
    setBusy(true)
    try {
      const res = await onCommand?.(parsed.action, parsed.payload || {})
      if (res?.ok === false) append(`ERROR: ${res.error || 'command failed'}`)
      else append(res?.message || 'OK')
    } catch (err) {
      append(`ERROR: ${err?.message || 'request failed'}`)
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
