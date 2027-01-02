import { useMemo, useState } from 'react'
import { gcpApi } from '../../api/gcp'
import LabChromeBar from '../lab/LabChromeBar'
import ManagedCluster from '../aws/ManagedCluster'
import {
  LogIn, Cloud, Server, Network, Shield, HardDrive, Plus, AlertTriangle,
  Terminal, Play, Square, RotateCw, Settings2, Link2, Unlink,
  Container, Radio, Boxes, Zap, Database, KeyRound, ShieldAlert, Globe2, Table2, Scale, RefreshCw,
  Activity, FileText, Router, Radar, Cpu,
} from 'lucide-react'
import { simPanelRoot } from '../../utils/simLayout'
import {
  SimSidebar, SimBreadcrumbs, SimDataTable, SimStatusBadge, SimModal, useSimSession,
  GlobalSearch, indexGcpState, SimLoginGateCard } from '../sim/shared'
import CloudShellPanel from '../lab/CloudShellPanel'
import { renderGcpV2Page } from './GcpV2Panels'
import CloudDeletePanel from '../sim/shared/CloudDeletePanel'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import CloudResourceDetail, { collectionOf, rowName } from '../sim/shared/CloudResourceDetail'
import {
  GCP_ROLES, FirewallRuleModal, SshModal, InstanceConfigModal, AttachDiskModal, ResizeDiskModal, BucketCard,
  RoutesSection, NatPage, ConnectivityPage, MonitoringPage, LoggingPage, HealthChecksSection,
} from './GcpLabPanels'
import {
  SqlOps, SecretOps, RunOps, FunctionOps, PubsubOps, GkeOps, ArmorOps, LogsRouter, PeeringSection, SubnetAccessSection, SnapshotRestore,
} from './GcpOpsPanels'
import CloudServicePage from '../sim/shared/CloudServicePage'
import { GCP_SERVICE_NAV, gcpServicePage } from './gcpServicePages'
import '../../styles/sim-products.css'
import './gcp.css'
import MachineNetworkActions from '../sim/MachineNetworkActions'
import DirectoryAccountSignIn from '../sim/shared/DirectoryAccountSignIn'

/* SIMULATED-CREDENTIAL: lab-console flavour, not a real secret. Shown to the
   learner on screen (with an autofill button) so the fake console feels real, and
   the gate is bypassed entirely once a provisioned lab session exists. Grants no
   access to anything. Secret scanners should allowlist this marker rather than
   flagging these lines. See docs/AUDIT_2026_08_TODO.md §Y2e. */
const GCP_LAB_USER = 'admin@fixitlab.io'
const GCP_LAB_PASS = 'lab123'
const ACCENT = '#4285f4'

// Stable fallbacks for absent server state. A bare `|| {}` mints a new identity
// every render, so the `indexGcpState(st)` memo below re-indexed the entire
// console state on every pass. Frozen so an accidental in-place mutation throws
// rather than silently corrupting the shared fallback.
const EMPTY_OBJ = Object.freeze({})
const EMPTY_ARR = Object.freeze([])

const SIDEBAR = [
  { key: 'overview', label: 'Overview', icon: Cloud },
  { key: 'instances', label: 'VM instances', icon: Server },
  { key: 'gke', label: 'Kubernetes Engine', icon: Boxes },
  { key: 'run', label: 'Cloud Run', icon: Container },
  { key: 'functions', label: 'Cloud Functions', icon: Zap },
  { key: 'networking', label: 'VPC network', icon: Network },
  { key: 'lb', label: 'Load balancing', icon: Scale },
  { key: 'nat', label: 'Cloud NAT', icon: Router },
  { key: 'connectivity', label: 'Connectivity Tests', icon: Radar },
  { key: 'armor', label: 'Cloud Armor', icon: ShieldAlert },
  { key: 'disks', label: 'Disks', icon: HardDrive },
  { key: 'storage', label: 'Cloud Storage', icon: HardDrive },
  { key: 'sql', label: 'Cloud SQL', icon: Database },
  { key: 'bigquery', label: 'BigQuery', icon: Table2 },
  { key: 'spanner', label: 'Spanner', icon: Globe2 },
  { key: 'pubsub', label: 'Pub/Sub', icon: Radio },
  { key: 'secrets', label: 'Secret Manager', icon: KeyRound },
  { key: 'iam', label: 'IAM & Admin', icon: Shield },
  { key: 'monitoring', label: 'Monitoring', icon: Activity },
  { key: 'logging', label: 'Logging', icon: FileText },
  { key: 'operations', label: 'Operations', icon: Settings2 },
  ...GCP_SERVICE_NAV.map(([key, label]) => ({ key, label, icon: Cpu })),
]

const MACHINE_TYPE_OPTIONS = [
  { value: 'e2-micro', label: 'e2-micro (2 shared vCPU, 1 GiB) — cost-optimized' },
  { value: 'e2-small', label: 'e2-small (2 shared vCPU, 2 GiB) — cost-optimized' },
  { value: 'e2-medium', label: 'e2-medium (2 shared vCPU, 4 GiB) — cost-optimized' },
  { value: 'e2-standard-2', label: 'e2-standard-2 (2 vCPU, 8 GiB) — general purpose' },
  { value: 'e2-standard-4', label: 'e2-standard-4 (4 vCPU, 16 GiB) — general purpose' },
  { value: 'n2-standard-2', label: 'n2-standard-2 (2 vCPU, 8 GiB) — general purpose' },
  { value: 'n2-standard-4', label: 'n2-standard-4 (4 vCPU, 16 GiB) — general purpose' },
  { value: 'n2-highmem-2', label: 'n2-highmem-2 (2 vCPU, 16 GiB) — memory optimized' },
  { value: 'c2-standard-4', label: 'c2-standard-4 (4 vCPU, 16 GiB) — compute optimized' },
  { value: 'c2-standard-8', label: 'c2-standard-8 (8 vCPU, 32 GiB) — compute optimized' },
]

const GCP_ZONE_OPTIONS = [
  { value: 'us-central1-a', label: 'us-central1-a (Iowa)' },
  { value: 'us-central1-b', label: 'us-central1-b (Iowa)' },
  { value: 'us-east1-b', label: 'us-east1-b (South Carolina)' },
  { value: 'us-west1-a', label: 'us-west1-a (Oregon)' },
  { value: 'europe-west1-b', label: 'europe-west1-b (Belgium)' },
  { value: 'asia-southeast1-a', label: 'asia-southeast1-a (Singapore)' },
]

const GCP_IMAGE_FAMILY_OPTIONS = [
  { value: 'debian-12', label: 'Debian 12 (bookworm)', os: 'Debian GNU/Linux 12' },
  { value: 'debian-11', label: 'Debian 11 (bullseye)', os: 'Debian GNU/Linux 11' },
  { value: 'ubuntu-2204-lts', label: 'Ubuntu 22.04 LTS', os: 'Ubuntu 22.04 LTS' },
  { value: 'ubuntu-2404-lts', label: 'Ubuntu 24.04 LTS', os: 'Ubuntu 24.04 LTS' },
  { value: 'rhel-9', label: 'Red Hat Enterprise Linux 9', os: 'Red Hat Enterprise Linux 9' },
  { value: 'cos-stable', label: 'Container-Optimized OS', os: 'Container-Optimized OS' },
]

const GCP_DISK_TYPE_OPTIONS = [
  { value: 'pd-balanced', label: 'Balanced persistent disk' },
  { value: 'pd-ssd', label: 'SSD persistent disk' },
  { value: 'pd-standard', label: 'Standard persistent disk' },
  { value: 'pd-extreme', label: 'Extreme persistent disk' },
]

function statusBadge(status) {
  if (status === 'RUNNING') return 'success'
  if (status === 'TERMINATED') return 'error'
  return 'pending'
}

function AddSubnetForm({ networks, busy, onAdd }) {
  const [network, setNetwork] = useState('')
  const [name, setName] = useState('subnet-app')
  const [range, setRange] = useState('10.128.32.0/20')
  const net = network || networks[0]?.name || ''
  return (
    <form className="flex flex-wrap items-end gap-2 text-xs" onSubmit={(e) => { e.preventDefault(); if (net && name.trim() && range.trim()) onAdd(net, name.trim(), range.trim()) }}>
      <label>Network
        <select className="block border rounded px-1 py-1" value={net} onChange={(e) => setNetwork(e.target.value)}>
          {networks.map((n) => <option key={n.name} value={n.name}>{n.name}</option>)}
        </select>
      </label>
      <label>Subnet name
        <input className="block border rounded px-1 py-1" value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label>IP range
        <input className="block border rounded px-1 py-1 font-mono" value={range} onChange={(e) => setRange(e.target.value)} />
      </label>
      <button type="submit" className="gcp-btn-sm" disabled={busy || !net}><Plus size={11} /> Add subnet</button>
    </form>
  )
}

export default function GcpConsole({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend,
  hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false,
}) {
  const slug = scenario?.slug || ''
  const { state, loading, busy, error, run, refresh } = useSimSession(sessionId, slug, gcpApi)
  const [nav, setNav] = useState('overview')
  const [loginUser, setLoginUser] = useState('')
  const [loginPass, setLoginPass] = useState('')
  const [loginError, setLoginError] = useState('')
  const [instanceDetail, setInstanceDetail] = useState(null)
  const [resizeTo, setResizeTo] = useState('')
  const [editTags, setEditTags] = useState('')
  const [editProtect, setEditProtect] = useState(false)
  const [ruleModal, setRuleModal] = useState(null) // null | { rule?: existing rule }
  const [sshTarget, setSshTarget] = useState(null)
  const [configTarget, setConfigTarget] = useState(null)
  const [resizeDiskTarget, setResizeDiskTarget] = useState(null)
  const [tasksOpen, setTasksOpen] = useState(true)
  const [detail, setDetail] = useState(null)
  const [attachTarget, setAttachTarget] = useState(null)
  const [createDiskModal, setCreateDiskModal] = useState(false)
  const [newDiskName, setNewDiskName] = useState('disk-new')
  const [newDiskSize, setNewDiskSize] = useState(100)
  const [bucketName, setBucketName] = useState('fixitlab-new-bucket')
  const [iamMember, setIamMember] = useState('user:ops@fixitlab.io')
  const [iamRole, setIamRole] = useState('roles/viewer')
  const [createBucketOpen, setCreateBucketOpen] = useState(false)
  const [iamOpen, setIamOpen] = useState(false)
  const [cloudShellOpen, setCloudShellOpen] = useState(false)
  const [createRunOpen, setCreateRunOpen] = useState(false)
  const [runName, setRunName] = useState('worker-service')
  const [createTopicOpen, setCreateTopicOpen] = useState(false)
  const [topicName, setTopicName] = useState('events')
  const [createGkeOpen, setCreateGkeOpen] = useState(false)
  const [gkeName, setGkeName] = useState('gke-lab')
  const [createFnOpen, setCreateFnOpen] = useState(false)
  const [fnName, setFnName] = useState('hello-http')
  const [createSqlOpen, setCreateSqlOpen] = useState(false)
  const [sqlName, setSqlName] = useState('sql-lab')
  const [createSecOpen, setCreateSecOpen] = useState(false)
  const [secName, setSecName] = useState('api-key')
  const [createVmOpen, setCreateVmOpen] = useState(false)
  const [vmName, setVmName] = useState('lab-vm')
  const [vmMachineType, setVmMachineType] = useState('e2-medium')
  const [vmZone, setVmZone] = useState('us-central1-a')
  const [vmImageFamily, setVmImageFamily] = useState('debian-12')
  const [vmNetwork, setVmNetwork] = useState('')
  const [vmExternalIp, setVmExternalIp] = useState(true)
  const [vmDiskGb, setVmDiskGb] = useState(20)
  const [vmDiskType, setVmDiskType] = useState('pd-balanced')
  const [vmStartupScript, setVmStartupScript] = useState('')
  const [vmLabels, setVmLabels] = useState('')
  const [vmTags, setVmTags] = useState('web')

  const st = state?.state || EMPTY_OBJ
  const loggedIn = st?.session?.logged_in
  const goal = st?.goal || EMPTY_OBJ
  const broken = st?.broken || EMPTY_OBJ
  const instances = st.instances || EMPTY_ARR
  const firewallRules = st.firewall_rules || EMPTY_ARR
  const disks = st.disks || EMPTY_ARR
  const networks = st.networks || EMPTY_ARR
  const buckets = st.buckets || EMPTY_ARR
  const iamBindings = st.iam_bindings || EMPTY_ARR
  const operations = st.operations || st.events || EMPTY_ARR
  const forwardingRules = st.forwarding_rules || EMPTY_ARR
  const snapshots = st.snapshots || EMPTY_ARR
  const searchServices = useMemo(
    () => SIDEBAR.map((s) => ({ key: s.key, label: s.label, keywords: s.key })),
    [],
  )
  const searchResources = useMemo(() => indexGcpState(st), [st])

  const subnetOptions = useMemo(() => {
    const opts = []
    for (const net of networks) {
      for (const sn of (net.subnets || [])) {
        opts.push({
          value: `${net.name}/${sn.name}`,
          label: `${net.name} / ${sn.name}${sn.range ? ` (${sn.range})` : ''}`,
          network: net.name,
          subnet: sn.name,
        })
      }
    }
    return opts
  }, [networks])
  const defaultSubnet = subnetOptions[0]?.value || 'vpc-prod/subnet-us-central1'

  const openCreateInstance = () => {
    setVmName(`lab-vm-${Date.now().toString(36).slice(-4)}`)
    setVmMachineType('e2-medium')
    setVmZone('us-central1-a')
    setVmImageFamily('debian-12')
    setVmNetwork(defaultSubnet)
    setVmExternalIp(true)
    setVmDiskGb(20)
    setVmDiskType('pd-balanced')
    setVmStartupScript('')
    setVmLabels('')
    setCreateVmOpen(true)
  }

  const submitCreateInstance = () => {
    const img = GCP_IMAGE_FAMILY_OPTIONS.find((o) => o.value === vmImageFamily) || GCP_IMAGE_FAMILY_OPTIONS[0]
    const [network, subnet] = (vmNetwork || defaultSubnet).split('/')
    const payload = {
      name: vmName.trim(),
      machine_type: vmMachineType,
      zone: vmZone,
      image_family: img.value,
      os: img.os,
      network,
      subnet,
      assign_external_ip: !!vmExternalIp,
      boot_disk_gb: Number(vmDiskGb) || 20,
      boot_disk_type: vmDiskType,
    }
    if (vmStartupScript.trim()) payload.startup_script = vmStartupScript
    if (vmLabels.trim()) payload.labels = vmLabels.trim()
    if (vmTags.trim()) {
      payload.tags = vmTags.split(/[\s,]+/).map((t) => t.trim()).filter(Boolean)
    }
    run(() => gcpApi.createInstance(sessionId, payload), 'Instance created')
    setCreateVmOpen(false)
  }

  const chromeProps = {
    onHints, onCheck, onExtend, onStop,
    onBackToTerminal: onExit || onToggleTerminal,
    hintsLabel, checkDisabled, extendDisabled,
    backLabel: simTerminalOpen ? 'Hide terminal' : (onExit ? 'Close' : 'Terminal'),
  }

  const breadcrumbs = [{ label: st?.project?.name || 'Project', onClick: () => goNav('overview') }]
  if (nav !== 'overview') breadcrumbs.push({ label: SIDEBAR.find((s) => s.key === nav)?.label || nav, onClick: detail ? () => setDetail(null) : undefined })
  if (detail) breadcrumbs.push({ label: detail.name })

  if (loading) {
    return (
      <div className={simPanelRoot(embedded, 'bg-[#202124]')}>
        <LabChromeBar title="Google Cloud" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex items-center justify-center p-6 text-sm text-slate-400">
          Loading Google Cloud Console…
        </div>
      </div>
    )
  }

  if (error || !state) {
    return (
      <div className={simPanelRoot(embedded, 'bg-[#202124]')}>
        <LabChromeBar title="Google Cloud" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex flex-col items-center justify-center gap-3 p-6 text-center">
          <AlertTriangle className="text-amber-400" size={32} aria-hidden />
          <p className="text-sm text-slate-300 max-w-md">
            {error || 'Could not load Google Cloud Console state. Check that the lab session is running, then retry.'}
          </p>
          <button
            type="button"
            onClick={() => refresh()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-blue-500/40 text-blue-300 text-sm hover:bg-blue-500/10"
          >
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      </div>
    )
  }

  if (!loading && state && !loggedIn) {
    const submitLogin = (e) => {
      e.preventDefault()
      if (busy) return
      const u = loginUser.trim().toLowerCase()
      const ok = (u === GCP_LAB_USER && loginPass === GCP_LAB_PASS) || (u === 'admin' && loginPass === 'admin')
      if (ok) {
        setLoginError('')
        run(() => gcpApi.login(sessionId), 'Signed in')
      } else {
        setLoginError(`Invalid credentials. Use ${GCP_LAB_USER} / ${GCP_LAB_PASS} for training labs.`)
      }
    }
    return (
      <div className={simPanelRoot(embedded, 'bg-[#0d1117]')}>
        <LabChromeBar title="Google Cloud" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex items-center justify-center p-4">
          <SimLoginGateCard title="Sign in to Google Cloud" onClose={onExit} className="bg-white rounded-lg shadow-2xl w-full max-w-[400px] overflow-hidden">
            <div className="px-6 py-4 text-white font-semibold flex items-center gap-2" style={{ background: ACCENT }}>
              <Cloud size={18} /> Sign in to Google Cloud
            </div>
            <form onSubmit={submitLogin} className="p-6 space-y-4">
              <p className="text-sm text-slate-600">Sign in to the FixItLab Enterprise Project.</p>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Email</label>
                <input aria-label="Email" value={loginUser} onChange={(e) => setLoginUser(e.target.value)} autoFocus autoComplete="username"
                  placeholder={GCP_LAB_USER}
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Password</label>
                <input aria-label="Password" type="password" value={loginPass} onChange={(e) => setLoginPass(e.target.value)} autoComplete="current-password"
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none" />
              </div>
              {loginError && (
                <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded px-3 py-2">{loginError}</p>
              )}
              <button type="submit" disabled={busy}
                className="gcp-btn-primary w-full py-2 flex items-center justify-center gap-2">
                <LogIn size={16} /> Sign in
              </button>
              <button type="button"
                onClick={() => { setLoginUser(GCP_LAB_USER); setLoginPass(GCP_LAB_PASS); setLoginError('') }}
                className="w-full py-1.5 text-xs text-slate-600 border border-slate-300 rounded hover:bg-slate-50">
                Use lab credentials (autofill)
              </button>
              <p className="text-[10px] text-slate-500 text-center pt-2 border-t border-slate-100">
                Training credentials: <span className="font-mono text-slate-700">{GCP_LAB_USER}</span> / <span className="font-mono text-slate-700">{GCP_LAB_PASS}</span>
              </p>
            </form>
          </SimLoginGateCard>
        </div>
      </div>
    )
  }

  const instancePower = (inst, op) => {
    const fn = op === 'start' ? gcpApi.startInstance : op === 'stop' ? gcpApi.stopInstance : gcpApi.resetInstance
    run(() => fn(sessionId, inst.name), `${op[0].toUpperCase()}${op.slice(1)} requested`)
  }

  const openDetail = (collection, name) => setDetail({ collection, name })
  const goNav = (key) => { setDetail(null); setNav(key) }
  const nameLink = (collection) => function NameCell(r) {
    return (
    <button type="button" className="text-sky-700 hover:underline font-semibold" onClick={(e) => { e.stopPropagation(); openDetail(collection, rowName(r)) }}>
      {rowName(r)}
    </button>
    )
  }

  const renderOverview = () => (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Project</h2>
      <div className="gcp-panel">
        <div className="text-sm"><span className="text-slate-500">Project ID:</span> <span className="font-mono">{st?.project?.id}</span></div>
        <div className="text-sm mt-1"><span className="text-slate-500">Name:</span> {st?.project?.name}</div>
      </div>
      <h2 className="text-lg font-semibold pt-2">Quick glance</h2>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className="gcp-tile"><Server size={16} /> <div><div className="gcp-tile-num">{instances.length}</div><div className="gcp-tile-label">VM instances</div></div></div>
        <div className="gcp-tile"><Network size={16} /> <div><div className="gcp-tile-num">{networks.length}</div><div className="gcp-tile-label">VPC networks</div></div></div>
        <div className="gcp-tile"><Shield size={16} /> <div><div className="gcp-tile-num">{firewallRules.length}</div><div className="gcp-tile-label">Firewall rules</div></div></div>
        <div className="gcp-tile"><HardDrive size={16} /> <div><div className="gcp-tile-num">{disks.length}</div><div className="gcp-tile-label">Disks</div></div></div>
      </div>
    </div>
  )

  const renderInstances = () => (
    <div className="space-y-3">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h2 className="text-lg font-semibold">VM instances</h2>
        <button type="button" className="gcp-btn-primary flex items-center gap-1" disabled={busy}
          onClick={openCreateInstance}>
          <Plus size={14} /> Create instance
        </button>
      </div>
      {broken.vm_undersized && (
        <div className="gcp-banner">
          <AlertTriangle size={14} /> <strong>{broken.vm_undersized}</strong> looks undersized for its current workload — consider a larger machine type.
        </div>
      )}
      {broken.vm_stopped && (
        <div className="gcp-banner">
          <AlertTriangle size={14} /> <strong>{broken.vm_stopped}</strong> is stopped.
        </div>
      )}
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={statusBadge(r.status)} label={r.status} /> },
        { key: 'machine_type', label: 'Machine type', sortable: true },
        { key: 'provisioning', label: 'Model', render: (r) => r.scheduling?.provisioning_model || 'STANDARD' },
        { key: 'internal_ip', label: 'Internal IP', sortable: true },
        { key: 'zone', label: 'Zone', sortable: true },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex items-center gap-1">
            {r.status !== 'RUNNING' && (
              <button type="button" className="gcp-btn-sm" onClick={(e) => { e.stopPropagation(); instancePower(r, 'start') }}>
                <Play size={11} /> Start
              </button>
            )}
            {r.status === 'RUNNING' && (
              <button type="button" className="gcp-btn-sm" onClick={(e) => { e.stopPropagation(); instancePower(r, 'stop') }}>
                <Square size={11} /> Stop
              </button>
            )}
            <button type="button" className="gcp-btn-sm" onClick={(e) => { e.stopPropagation(); instancePower(r, 'reset') }}>
              <RotateCw size={11} /> Reset
            </button>
            <button type="button" className="gcp-btn-sm" aria-label={`SSH ${r.name}`} onClick={(e) => { e.stopPropagation(); setSshTarget(r) }}>
              <Terminal size={11} /> SSH
            </button>
            <button type="button" className="gcp-btn-sm" aria-label={`Configure ${r.name}`} onClick={(e) => { e.stopPropagation(); setConfigTarget(r) }}>
              <Shield size={11} /> Configure
            </button>
            <button type="button" className="gcp-btn-sm"
              onClick={(e) => {
                e.stopPropagation()
                setInstanceDetail(r)
                setResizeTo(r.machine_type)
                setEditTags((r.tags || []).join(' '))
                setEditProtect(!!r.deletion_protection)
              }}>
              <Settings2 size={11} /> Edit
            </button>
          </div>
        ) },
      ]} searchKeys={['name', 'status', 'machine_type', 'internal_ip', 'zone']} rows={instances} onRowClick={(r) => openDetail('instances', r.name)} />
      <MachineNetworkActions machineKey="instance_name" snapshotKey="snapshot_name" detachKey="nic" busy={busy}
        restore="restore_boot_disk" attach="add_network_interface" detach="remove_network_interface"
        machines={instances.map((v) => ({ value: v.name, nics: v.extra_nics }))}
        snapshots={(st.snapshots || []).filter((s) => instances.some((v) => v.boot_disk === s.source_disk)).map((s) => ({ value: s.name }))}
        onRun={(action, payload) => run(() => gcpApi.action(sessionId, action, payload), 'Done')} />
    </div>
  )

  const renderNetworking = () => (
    <div className="space-y-5">
      <div>
        <div className="flex justify-between items-center mb-2 flex-wrap gap-2">
          <h2 className="text-lg font-semibold">VPC networks</h2>
          <button type="button" className="gcp-btn-sm" onClick={() => run(() => gcpApi.createVpc(sessionId, {
            name: `vpc-${Date.now().toString(36).slice(-4)}`,
          }), 'VPC created')}>
            <Plus size={11} /> Create VPC
          </button>
        </div>
        <SimDataTable columns={[
          { key: 'name', label: 'Name', sortable: true },
          { key: 'mode', label: 'Subnet mode', sortable: true },
          { key: 'subnets', label: 'Subnets', render: (r) => (r.subnets || []).map((s) => `${s.name} (${s.range})`).join(', ') },
        ]} searchKeys={['name', 'mode', 'subnets']} rows={networks} onRowClick={(r) => openDetail('networks', r.name)} />
      </div>
      <div className="overflow-x-auto">
        <div className="flex items-center justify-between mb-2">
          <h2 className="text-lg font-semibold">Firewall rules</h2>
          <button type="button" className="gcp-btn-sm" onClick={() => setRuleModal({})}>
            <Plus size={11} /> Create firewall rule
          </button>
        </div>
        <SimDataTable columns={[
          { key: 'priority', label: 'Priority', sortable: true },
          { key: 'name', label: 'Name', sortable: true, render: nameLink('firewall_rules') },
          ...(networks.length > 1 ? [{ key: 'network', label: 'Network', sortable: true }] : []),
          { key: 'direction', label: 'Direction', sortable: true },
          { key: 'protocols', label: 'Protocols', sortable: true },
          { key: 'ranges', label: 'Source / destination', render: (r) => ((r.direction === 'EGRESS' ? r.destination_ranges : r.source_ranges) || []).join(', ') || '0.0.0.0/0' },
          { key: 'target_tags', label: 'Targets', render: (r) => (r.target_tags || []).join(', ') || 'all instances' },
          { key: 'action', label: 'Action', render: (r) => <SimStatusBadge status={r.disabled ? 'pending' : r.action === 'ALLOW' ? 'success' : 'error'} label={r.disabled ? `${r.action} (disabled)` : r.action} /> },
          { key: 'actions', label: '', render: (r) => !r.system && (
            <div className="flex gap-1">
              <button type="button" className="gcp-btn-sm" aria-label={`Edit rule ${r.name}`} onClick={() => setRuleModal({ rule: r })}>Edit</button>
              <button type="button" className="gcp-btn-sm gcp-btn-outline" aria-label={`Delete rule ${r.name}`}
                onClick={() => run(() => gcpApi.deleteFirewallRule(sessionId, r.name), 'Firewall rule deleted')}>
                Delete
              </button>
            </div>
          ) },
        ]} searchKeys={['priority', 'name', 'direction', 'protocols']} rows={firewallRules} pageSize={20} />
      </div>
    </div>
  )

  const renderDisks = () => (
    <div className="space-y-3">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold">Disks</h2>
        <button type="button" className="gcp-btn-primary flex items-center gap-1" onClick={() => setCreateDiskModal(true)}>
          <Plus size={14} /> Create disk
        </button>
      </div>
      {broken.disk_unattached && (
        <div className="gcp-banner">
          <AlertTriangle size={14} /> <strong>{broken.disk_unattached}</strong> is unattached.
        </div>
      )}
      <SimDataTable columns={[
        { key: 'name', label: 'Name', sortable: true },
        { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
        { key: 'type', label: 'Type', sortable: true },
        { key: 'zone', label: 'Zone' },
        { key: 'attached_to', label: 'In use by', render: (r) => r.attached_to ? <SimStatusBadge status="success" label={r.attached_to} /> : <SimStatusBadge status="warning" label="Not attached" /> },
        { key: 'actions', label: 'Actions', render: (r) => (
          <div className="flex gap-1">
            {r.attached_to && !r.boot ? (
              <button type="button" className="gcp-btn-sm" onClick={(e) => { e.stopPropagation(); run(() => gcpApi.detachDisk(sessionId, r.name), 'Disk detached') }}>
                <Unlink size={11} /> Detach
              </button>
            ) : !r.attached_to ? (
              <button type="button" className="gcp-btn-sm" onClick={(e) => { e.stopPropagation(); setAttachTarget(r.name) }}>
                <Link2 size={11} /> Attach to instance
              </button>
            ) : null}
            {!r.boot && (
              <button type="button" className="gcp-btn-sm" aria-label={`Resize ${r.name}`} onClick={(e) => { e.stopPropagation(); setResizeDiskTarget(r) }}>
                Resize
              </button>
            )}
            <button type="button" className="gcp-btn-sm" aria-label={`Snapshot ${r.name}`} onClick={(e) => {
              e.stopPropagation()
              run(() => gcpApi.createSnapshot(sessionId, r.name, `${r.name}-snap`), 'Snapshot created')
            }}>
              Snapshot
            </button>
          </div>
        ) },
      ]} searchKeys={['name', 'size_gb', 'type', 'attached_to']} rows={disks} onRowClick={(r) => openDetail('disks', r.name)} />
      {snapshots.length > 0 && (
        <>
          <h2 className="text-lg font-semibold pt-2">Snapshots</h2>
          <SimDataTable columns={[
            { key: 'name', label: 'Name', render: nameLink('snapshots') },
            { key: 'source_disk', label: 'Source disk' },
            { key: 'size_gb', label: 'Size', render: (r) => `${r.size_gb} GB` },
            { key: 'status', label: 'Status' },
          ]} searchKeys={['name', 'source_disk', 'size_gb', 'status']} rows={snapshots} />
        </>
      )}
      <SnapshotRestore st={st} sessionId={sessionId} busy={busy} run={run} />
    </div>
  )

  const renderStorage = () => (
    <div className="space-y-3">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold">Buckets</h2>
        <button type="button" className="gcp-btn-primary flex items-center gap-1" onClick={() => setCreateBucketOpen(true)}>
          <Plus size={14} /> Create bucket
        </button>
      </div>
      {buckets.map((b) => (
        <div key={b.name}>
          <button type="button" className="text-xs text-sky-700 hover:underline" onClick={() => openDetail('buckets', b.name)}>Details for {b.name}</button>
          <BucketCard b={b} sessionId={sessionId} busy={busy} run={run} />
        </div>
      ))}
    </div>
  )

  const renderIam = () => (
    <div className="space-y-3">
      <div className="flex justify-between items-center flex-wrap gap-2">
        <h2 className="text-lg font-semibold">IAM principals</h2>
        <button type="button" className="gcp-btn-primary flex items-center gap-1" onClick={() => setIamOpen(true)}>
          <Plus size={14} /> Grant access
        </button>
      </div>
      <SimDataTable columns={[
        { key: 'member', label: 'Principal', sortable: true },
        { key: 'role', label: 'Role', sortable: true },
        { key: 'actions', label: '', render: (r) => (
          <button type="button" className="gcp-btn-sm" onClick={() => run(() => gcpApi.removeIamBinding(sessionId, r.member, r.role), 'Binding removed')}>
            Remove
          </button>
        ) },
      ]} searchKeys={['member', 'role']} rows={iamBindings} />
    </div>
  )

  const renderOperations = () => (
    <div className="space-y-3">
      <h2 className="text-lg font-semibold">Operations</h2>
      <SimDataTable columns={[
        { key: 'time', label: 'Time', render: (r) => r.time || r.created },
        { key: 'description', label: 'Description', render: (r) => r.description || r.message },
        { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={(r.status || '').includes('ERROR') || r.severity === 'error' ? 'error' : 'success'} label={r.status || r.severity || 'DONE'} /> },
      ]} searchKeys={['time', 'description', 'status']} rows={operations} pageSize={25} />
    </div>
  )

  const renderContent = () => {
    // A Kubernetes lab's cluster: one cluster shared with the lab terminal, kept on the server.
    if (nav === 'gke' && state?.managed_k8s) {
      return (
        <ManagedCluster managed={state.managed_k8s} onRefresh={refresh}
          onAction={async (op, params) => {
            const res = await gcpApi.action(sessionId, 'managed_k8s', { op, params })
            await refresh()
            return res
          }} />
      )
    }
    if (detail) {
      return (
        <CloudResourceDetail key={`${detail.collection}/${detail.name}`} provider="gcp" collection={detail.collection} name={detail.name}
          st={st} busy={busy} sizes={MACHINE_TYPE_OPTIONS.map((o) => o.value)} onBack={() => setDetail(null)} onOpen={openDetail}
          onAction={(action, payload) => run(() => gcpApi.action(sessionId, action, payload), 'Done')} />
      )
    }
    const v2 = renderGcpV2Page({
      nav, st, sessionId, busy, run,
      createRunOpen, setCreateRunOpen, runName, setRunName,
      createTopicOpen, setCreateTopicOpen, topicName, setTopicName,
      createGkeOpen, setCreateGkeOpen, gkeName, setGkeName,
      createFnOpen, setCreateFnOpen, fnName, setFnName,
      createSqlOpen, setCreateSqlOpen, sqlName, setSqlName,
      createSecOpen, setCreateSecOpen, secName, setSecName,
      nameLink,
    })
    const ops = { busy, run, st, sessionId }
    if (nav === 'lb' && v2) return <>{v2}<HealthChecksSection st={st} sessionId={sessionId} busy={busy} run={run} /></>
    if (v2) {
      const extra = { sql: SqlOps, secrets: SecretOps, run: RunOps, functions: FunctionOps, pubsub: PubsubOps, gke: GkeOps, armor: ArmorOps }[nav]
      if (extra) { const Extra = extra; return <>{v2}<Extra {...ops} /></> }
      return v2
    }
    if (nav === 'nat') return <NatPage st={st} sessionId={sessionId} busy={busy} run={run} />
    if (nav === 'connectivity') return <ConnectivityPage st={st} sessionId={sessionId} busy={busy} run={run} />
    if (nav === 'monitoring') return <MonitoringPage st={st} sessionId={sessionId} busy={busy} run={run} />
    if (nav === 'logging') return <><LoggingPage st={st} /><LogsRouter {...ops} /></>
    if (nav === 'instances') return renderInstances()
    if (nav === 'networking') return (
      <div className="space-y-5">
        {renderNetworking()}
        <RoutesSection st={st} sessionId={sessionId} busy={busy} run={run} />
        <SubnetAccessSection {...ops} />
        <PeeringSection {...ops} />
        <div>
          <div className="flex justify-between items-center mb-2">
            <h2 className="text-lg font-semibold">Forwarding rules</h2>
            <button type="button" className="gcp-btn-sm" onClick={() => run(() => gcpApi.createForwardingRule(sessionId, { name: `fr-${Date.now().toString(36).slice(-4)}`, port: 443 }), 'Forwarding rule created')}>
              <Plus size={11} /> Create
            </button>
          </div>
          <SimDataTable columns={[
            { key: 'name', label: 'Name', render: nameLink('forwarding_rules') },
            { key: 'ip', label: 'IP' },
            { key: 'port', label: 'Port' },
            { key: 'target', label: 'Target' },
          ]} searchKeys={['name', 'ip', 'port', 'target']} rows={forwardingRules} />
        </div>
        <AddSubnetForm networks={networks} busy={busy}
          onAdd={(net, name, range) => run(() => gcpApi.createSubnet(sessionId, net, name, range), 'Subnet created')} />
      </div>
    )
    if (nav === 'disks') return renderDisks()
    if (nav === 'storage') return renderStorage()
    if (nav === 'iam') return renderIam()
    if (nav === 'operations') return renderOperations()
    const service = gcpServicePage(nav, st)
    if (service) return <CloudServicePage key={nav} page={service} tool="gcloud" api={gcpApi} sessionId={sessionId} busy={busy} run={run} />
    return renderOverview()
  }

  return (
    <div className={simPanelRoot(embedded, 'gcp-shell sim-product')}>
      <LabChromeBar title="Google Cloud" subtitle={scenario?.title || slug} accent={ACCENT}
        className="lab-chrome-bar !bg-[#1a73e8]" {...chromeProps}>
        <DirectoryAccountSignIn console="gcp" sessionId={sessionId} />
        <GlobalSearch
          services={searchServices}
          resources={searchResources}
          placeholder="Search resources, services… (/)"
          onSelect={(hit) => {
            if (hit.navKey) goNav(hit.navKey)
            const collection = hit.meta && collectionOf('gcp', st, hit.meta)
            if (collection) openDetail(collection, rowName(hit.meta))
          }}
        />
        <button type="button" className="lab-chrome-btn flex items-center gap-1" onClick={() => setCloudShellOpen((o) => !o)}>
          <Terminal size={13} /> {cloudShellOpen ? 'Hide Cloud Shell' : 'Cloud Shell'}
        </button>
        {onToggleTerminal && (
          <button type="button" className="lab-chrome-btn flex items-center gap-1" onClick={onToggleTerminal}>
            <Terminal size={13} /> {simTerminalOpen ? 'Hide terminal' : 'Terminal'}
          </button>
        )}
      </LabChromeBar>

      {goal.objective && (
        <div className="sim-goal-banner">
          <AlertTriangle size={14} className="shrink-0" />
          <span><strong>{goal.title}:</strong> {goal.objective}</span>
        </div>
      )}

      <div className="px-4 py-2 bg-[#0b3d91] border-b border-black/20 flex items-center justify-between">
        <SimBreadcrumbs items={breadcrumbs} className="!text-slate-300" />
        <span className="text-xs text-slate-300">{st?.session?.user || 'admin'}</span>
      </div>

      <div className="flex flex-1 min-h-0">
        <SimSidebar sections={SIDEBAR} activeKey={nav} onSelect={goNav} accent={ACCENT}
          className="!w-[220px] !bg-[#0b1b33] gcp-sidebar" />
        <section aria-label="Console content" className="flex-1 overflow-auto p-5 pb-20 bg-[#f8f9fa]">{renderContent()}
          {!detail && <CloudDeletePanel provider="gcp" nav={nav} st={st} busy={busy}
            onDelete={(payload) => run(() => gcpApi.action(sessionId, 'delete_resource', payload), 'Deleted')} />}
        </section>
        {st.lab && tasksOpen && (
          <SimLabTasksPanel lab={st.lab} title={goal.title} onCollapse={() => setTasksOpen(false)} testPrefix="gcp"
            accent="#1a73e8" border="#dadce0" ink="#202124" />
        )}
      </div>

      {cloudShellOpen && (
        <CloudShellPanel
          provider="gcp"
          accent={ACCENT}
          onClose={() => setCloudShellOpen(false)}
          rawPrefixes={['gcloud ', 'gsutil ', 'kubectl ']}
          onRawLine={async (line) => {
            const res = await gcpApi.action(sessionId, 'gcloud_cli', { command: line })
            await refresh()
            return res
          }}
          onCommand={async (action, payload) => {
            const res = await gcpApi.action(sessionId, action, payload)
            await run(() => Promise.resolve(res), res?.message || 'Cloud Shell command')
            return res
          }}
        />
      )}

      <SimModal shellClass="gcp-shell" open={!!instanceDetail} onClose={() => setInstanceDetail(null)} title={`${instanceDetail?.name || ''} — Edit`}
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setInstanceDetail(null)}>Cancel</button>
          <button type="button" className="gcp-btn-primary" disabled={busy} onClick={() => {
            const tags = editTags.split(/[\s,]+/).map((t) => t.trim()).filter(Boolean)
            const name = instanceDetail.name
            run(async () => {
              if (editProtect !== !!instanceDetail.deletion_protection) {
                const guarded = await gcpApi.action(sessionId, 'set_deletion_protection', { instance_name: name, enabled: editProtect })
                if (guarded?.ok === false) return guarded
              }
              if (resizeTo && resizeTo !== instanceDetail.machine_type) {
                const resized = await gcpApi.setMachineType(sessionId, name, resizeTo)
                if (resized?.ok === false) return resized
              }
              return gcpApi.setNetworkTags(sessionId, name, tags)
            }, 'Instance updated')
            setInstanceDetail(null)
          }}>Save</button>
        </>}>
        <p className="text-xs text-slate-400 mb-3">Current machine type: <span className="font-mono">{instanceDetail?.machine_type}</span> · Status: {instanceDetail?.status}</p>
        {instanceDetail?.status === 'RUNNING' && (
          <div className="gcp-banner mb-3"><AlertTriangle size={13} /> Stop the instance first to change its machine type.</div>
        )}
        <label className="block text-sm">New machine type
          <select className="w-full mt-1 border rounded px-2 py-1.5 text-slate-900" value={resizeTo} onChange={(e) => setResizeTo(e.target.value)}>
            {MACHINE_TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
        <label className="block text-sm mt-3">Network tags <span className="text-slate-500">(space/comma)</span>
          <input className="w-full mt-1 border rounded px-2 py-1.5 font-mono text-xs" value={editTags}
            onChange={(e) => setEditTags(e.target.value)} placeholder="web http-server" />
        </label>
        <label className="flex items-center gap-2 text-sm mt-3">
          <input type="checkbox" checked={editProtect} onChange={(e) => setEditProtect(e.target.checked)} />
          Enable deletion protection
        </label>
      </SimModal>

      <FirewallRuleModal open={!!ruleModal} onClose={() => setRuleModal(null)} sessionId={sessionId} run={run} busy={busy}
        rule={ruleModal?.rule} network={networks[0]?.name} networks={networks.map((n) => n.name)} />
      <SshModal open={!!sshTarget} onClose={() => setSshTarget(null)} sessionId={sessionId} instance={sshTarget && instances.find((i) => i.name === sshTarget.name)} st={st} busy={busy} run={run} />
      <InstanceConfigModal open={!!configTarget} onClose={() => setConfigTarget(null)} sessionId={sessionId}
        instance={configTarget && instances.find((i) => i.name === configTarget.name)} st={st} busy={busy} run={run} />
      <AttachDiskModal open={!!attachTarget} onClose={() => setAttachTarget(null)} sessionId={sessionId} disk={attachTarget}
        instances={instances} busy={busy} run={run} />
      <ResizeDiskModal open={!!resizeDiskTarget} onClose={() => setResizeDiskTarget(null)} sessionId={sessionId}
        disk={resizeDiskTarget} busy={busy} run={run} />

      <SimModal shellClass="gcp-shell" open={createDiskModal} onClose={() => setCreateDiskModal(false)} title="Create persistent disk"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCreateDiskModal(false)}>Cancel</button>
          <button type="button" className="gcp-btn-primary" disabled={busy} onClick={() => {
            run(() => gcpApi.createDisk(sessionId, newDiskName, Number(newDiskSize)), 'Disk created')
            setCreateDiskModal(false)
          }}>Create</button>
        </>}>
        <label className="block text-sm">Disk name
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={newDiskName} onChange={(e) => setNewDiskName(e.target.value)} />
        </label>
        <label className="block text-sm mt-3">Size (GB)
          <input type="number" className="w-full mt-1 border rounded px-2 py-1.5" value={newDiskSize} onChange={(e) => setNewDiskSize(e.target.value)} />
        </label>
      </SimModal>

      <SimModal shellClass="gcp-shell" open={createVmOpen} onClose={() => setCreateVmOpen(false)} title="Create a VM instance" width="max-w-2xl"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCreateVmOpen(false)}>Cancel</button>
          <button type="button" className="gcp-btn-primary" disabled={busy || !vmName.trim()} onClick={submitCreateInstance}>
            Create
          </button>
        </>}>
        <div className="space-y-3">
          <p className="text-xs text-slate-500">Name and region · Machine configuration · Boot disk · Networking (lab simulation)</p>
          <label className="block text-sm">Name
            <input className="w-full mt-1 border rounded px-2 py-1.5" value={vmName} onChange={(e) => setVmName(e.target.value)} />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block text-sm">Region / zone
              <select className="w-full mt-1 border rounded px-2 py-1.5" value={vmZone} onChange={(e) => setVmZone(e.target.value)}>
                {GCP_ZONE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </label>
            <label className="block text-sm">Machine type
              <select className="w-full mt-1 border rounded px-2 py-1.5" value={vmMachineType} onChange={(e) => setVmMachineType(e.target.value)}>
                {MACHINE_TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </label>
          </div>
          <label className="block text-sm">Boot disk image / family
            <select className="w-full mt-1 border rounded px-2 py-1.5" value={vmImageFamily} onChange={(e) => setVmImageFamily(e.target.value)}>
              {GCP_IMAGE_FAMILY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block text-sm">Boot disk type
              <select className="w-full mt-1 border rounded px-2 py-1.5" value={vmDiskType} onChange={(e) => setVmDiskType(e.target.value)}>
                {GCP_DISK_TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </label>
            <label className="block text-sm">Boot disk size (GB)
              <input type="number" min={10} className="w-full mt-1 border rounded px-2 py-1.5" value={vmDiskGb} onChange={(e) => setVmDiskGb(e.target.value)} />
            </label>
          </div>
          <label className="block text-sm">VPC network / subnet
            <select className="w-full mt-1 border rounded px-2 py-1.5" value={vmNetwork || defaultSubnet} onChange={(e) => setVmNetwork(e.target.value)}>
              {subnetOptions.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              {!subnetOptions.length && <option value={defaultSubnet}>{defaultSubnet}</option>}
            </select>
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={vmExternalIp} onChange={(e) => setVmExternalIp(e.target.checked)} />
            Ephemeral external IP
          </label>
          <label className="block text-sm">Network tags <span className="text-slate-500">(space/comma separated)</span>
            <input
              className="w-full mt-1 border rounded px-2 py-1.5 font-mono text-xs"
              placeholder="web http-server"
              value={vmTags}
              onChange={(e) => setVmTags(e.target.value)}
            />
          </label>
          <label className="block text-sm">Labels <span className="text-slate-500">(optional, key=value …)</span>
            <input
              className="w-full mt-1 border rounded px-2 py-1.5 font-mono text-xs"
              placeholder="env=lab team=sre"
              value={vmLabels}
              onChange={(e) => setVmLabels(e.target.value)}
            />
          </label>
          <label className="block text-sm">Startup script <span className="text-slate-500">(optional)</span>
            <textarea
              className="w-full mt-1 border rounded px-2 py-1.5 font-mono text-xs min-h-[80px]"
              placeholder="#!/bin/bash&#10;apt-get update -y"
              value={vmStartupScript}
              onChange={(e) => setVmStartupScript(e.target.value)}
            />
          </label>
        </div>
      </SimModal>

      <SimModal shellClass="gcp-shell" open={createBucketOpen} onClose={() => setCreateBucketOpen(false)} title="Create bucket"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setCreateBucketOpen(false)}>Cancel</button>
          <button type="button" className="gcp-btn-primary" disabled={busy} onClick={() => {
            run(() => gcpApi.createBucket(sessionId, bucketName), 'Bucket created')
            setCreateBucketOpen(false)
          }}>Create</button>
        </>}>
        <label className="block text-sm">Name
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={bucketName} onChange={(e) => setBucketName(e.target.value)} />
        </label>
      </SimModal>

      <SimModal shellClass="gcp-shell" open={iamOpen} onClose={() => setIamOpen(false)} title="Grant access"
        footer={<>
          <button type="button" className="text-sm px-3" onClick={() => setIamOpen(false)}>Cancel</button>
          <button type="button" className="gcp-btn-primary" disabled={busy} onClick={() => {
            run(() => gcpApi.addIamBinding(sessionId, iamMember, iamRole), 'Access granted')
            setIamOpen(false)
          }}>Grant</button>
        </>}>
        <label className="block text-sm">Principal
          <input className="w-full mt-1 border rounded px-2 py-1.5" value={iamMember} onChange={(e) => setIamMember(e.target.value)} />
        </label>
        <label className="block text-sm mt-3">Role
          <select className="w-full mt-1 border rounded px-2 py-1.5" value={iamRole} onChange={(e) => setIamRole(e.target.value)}>
            {GCP_ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
      </SimModal>
    </div>
  )
}
