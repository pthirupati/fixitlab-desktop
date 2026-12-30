import { useEffect, useState } from 'react'
import { Link, useInRouterContext } from 'react-router-dom'
import { k8sApi, WORKSPACE_ID } from '../../api/k8s'
import LabChromeBar from '../lab/LabChromeBar'
import {
  LogIn, Layers, Server, Box, Network, FolderTree, HardDrive, Activity,
  Plus, RotateCw, Trash2, Ban, ArrowDownToLine, Unlock, KeyRound, FileCode,
  Shield, Gauge, Package, Route, Hammer, FolderKanban, SlidersHorizontal, Globe,
} from 'lucide-react'
import { simPanelRoot } from '../../utils/simLayout'
import { SimSidebar, SimBreadcrumbs, SimDataTable, SimStatusBadge, SimModal, useSimSession, SimLoginGateCard } from '../sim/shared'
import { renderK8sV2Page } from './K8sV2Panels'
import { renderGradedPage } from './K8sGradedViews'
import { K8sKubectlTerminal, K8sManifestEditor } from './K8sWorkbench'
import K8sCodeEditor from './K8sCodeEditor'
import K8sClusterBar from './K8sClusterBar'
import K8sLabBrowser from './K8sLabBrowser'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import '../../styles/sim-products.css'
import K8sCloudView from './K8sCloudView'
import './k8s.css'
import DirectoryAccountSignIn from '../sim/shared/DirectoryAccountSignIn'

/* SIMULATED-CREDENTIAL: lab-console flavour, not a real secret. Shown to the
   learner on screen (with an autofill button) so the fake console feels real, and
   the gate is bypassed entirely once a provisioned lab session exists. Grants no
   access to anything. Secret scanners should allowlist this marker rather than
   flagging these lines. See docs/AUDIT_2026_08_TODO.md §Y2e. */
const K8S_LAB_USER = 'admin'
const K8S_LAB_PASS = 'lab123'
const ACCENT = '#326ce5'
const OCP_ACCENT = '#ee0000'

const SIDEBAR_BASE = [
  { key: 'overview', label: 'Overview', icon: Layers },
  { key: 'nodes', label: 'Nodes', icon: Server },
  { key: 'workloads', label: 'Workloads', icon: Box },
  { key: 'pods', label: 'Pods', icon: Box },
  { key: 'services', label: 'Services', icon: Network },
  { key: 'ingress', label: 'Ingresses', icon: Route },
  { key: 'netpol', label: 'NetworkPolicies', icon: Shield },
  { key: 'configmaps', label: 'ConfigMaps', icon: FileCode },
  { key: 'secrets', label: 'Secrets', icon: KeyRound },
  { key: 'hpa', label: 'HPA', icon: Gauge },
  { key: 'quotas', label: 'Quotas & limits', icon: SlidersHorizontal },
  { key: 'helm', label: 'Helm', icon: Package },
  { key: 'rbac', label: 'RBAC', icon: Unlock },
  { key: 'namespaces', label: 'Namespaces', icon: FolderTree },
  { key: 'storage', label: 'Storage', icon: HardDrive },
  { key: 'events', label: 'Events', icon: Activity },
]

/** Items that make sense on the object-model cluster of a graded lab (no Helm / OpenShift blades). */
const GRADED_HIDDEN = new Set(['helm'])
/** Items only the graded object-model cluster has (the older simulated clusters have no quotas page). */
const GRADED_ONLY = new Set(['quotas'])

const SIDEBAR_OCP = [
  { key: 'projects', label: 'Projects', icon: FolderKanban },
  { key: 'routes', label: 'Routes', icon: Route },
  { key: 'builds', label: 'Builds', icon: Hammer },
]

function nodeTone(status) {
  if (status === 'Ready') return 'success'
  if (status === 'NotReady') return 'error'
  return 'pending'
}

function podTone(phase, containers = []) {
  if (containers.some((c) => c.reason === 'CrashLoopBackOff')) return 'error'
  if (phase === 'Running') return 'success'
  if (phase === 'Pending' || phase === 'Terminating') return 'pending'
  return 'error'
}

function depTone(d) {
  if (d.readyReplicas === d.replicas && d.replicas > 0) return 'success'
  if (d.readyReplicas === 0) return 'error'
  return 'pending'
}

function pvcTone(status) {
  if (status === 'Bound') return 'success'
  if (status === 'Pending') return 'pending'
  return 'error'
}

export default function K8sConsole({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend,
  hintsLabel, checkDisabled, extendDisabled, embedded = false,
  onToggleTerminal, simTerminalOpen = false, onHideLabTerminal,
}) {
  const slug = scenario?.slug || ''
  const isOpenShift = /openshift|ocp|okd/.test(`${slug} ${scenario?.technology?.slug || ''}`.toLowerCase())
  const accent = isOpenShift ? OCP_ACCENT : ACCENT
  const { state, loading, busy, run, refresh } = useSimSession(sessionId, slug, k8sApi)
  // `graded` means the object-model cluster: graded labs and the learner's own cluster both run on it.
  const graded = !!state?.graded
  const own = sessionId === WORKSPACE_ID
  const workspace = state?.workspace
  const inRouter = useInRouterContext()
  // The learner's own cluster, and labs where an application is built and deployed, have the Lab Browser.
  const hasBrowser = own || !!state?.lab_browser
  const SIDEBAR = graded
    // Only the object-model cluster has files the backend saves, so only it gets the editor.
    ? [{ key: 'editor', label: 'Code editor', icon: FileCode }, ...(hasBrowser ? [{ key: 'browser', label: 'Lab Browser', icon: Globe }] : []),
      ...(state?.cluster?.cloud ? [{ key: 'cloud', label: state.cluster.cloud.title, icon: Server }] : []),
      ...SIDEBAR_BASE.filter((i) => !GRADED_HIDDEN.has(i.key))]
    : isOpenShift
      ? [...SIDEBAR_BASE.filter((i) => !GRADED_ONLY.has(i.key)).slice(0, 5), ...SIDEBAR_OCP, ...SIDEBAR_BASE.filter((i) => !GRADED_ONLY.has(i.key)).slice(5)]
      : SIDEBAR_BASE.filter((i) => !GRADED_ONLY.has(i.key))
  const [nav, setNav] = useState('overview')
  const [dock, setDock] = useState('terminal')
  const [dockOpen, setDockOpen] = useState(true)
  const [tasksOpen, setTasksOpen] = useState(true)
  const [viewer, setViewer] = useState(null)
  const [nsFilter, setNsFilter] = useState(null)
  const [drainTarget, setDrainTarget] = useState(null)
  const [drainFlags, setDrainFlags] = useState({ ignoreDaemonsets: false, deleteEmptydirData: false, force: false })
  const [loggedIn, setLoggedIn] = useState(own)
  const [loginUser, setLoginUser] = useState('')
  const [loginPass, setLoginPass] = useState('')
  const [loginError, setLoginError] = useState('')
  const [scaleTarget, setScaleTarget] = useState(null)
  const [scaleReplicas, setScaleReplicas] = useState(1)
  useEffect(() => { if (scaleTarget) setScaleReplicas(scaleTarget.replicas ?? 1) }, [scaleTarget])
  const [nsOpen, setNsOpen] = useState(false)
  const [newNs, setNewNs] = useState('')

  const rawCluster = state?.cluster || {}
  // A graded lab lists one namespace at a time (default: the lab namespace) so the incident is not buried in system pods.
  const labNs = rawCluster.lab_ns || (own ? 'default' : '') || ((rawCluster.namespaces || []).some((n) => n.name === 'shop') ? 'shop' : '')
  const activeNs = graded ? (nsFilter ?? labNs) : ''
  const cluster = (() => {
    if (!graded || !activeNs) return rawCluster
    const inNs = (rows) => (rows || []).filter((r) => r.namespace === activeNs)
    return {
      ...rawCluster, pods: inNs(rawCluster.pods), deployments: inNs(rawCluster.deployments), services: inNs(rawCluster.services),
      ingresses: inNs(rawCluster.ingresses), network_policies: inNs(rawCluster.network_policies), configmaps: inNs(rawCluster.configmaps),
      secrets: inNs(rawCluster.secrets), roles: inNs(rawCluster.roles), role_bindings: inNs(rawCluster.role_bindings), pvcs: inNs(rawCluster.pvcs),
      statefulsets: inNs(rawCluster.statefulsets), daemonsets: inNs(rawCluster.daemonsets), jobs: inNs(rawCluster.jobs), cronjobs: inNs(rawCluster.cronjobs),
      hpas: inNs(rawCluster.hpas), quotas: inNs(rawCluster.quotas), limitranges: inNs(rawCluster.limitranges), ray_clusters: inNs(rawCluster.ray_clusters),
      events: (rawCluster.events || []).filter((e) => !e.namespace || e.namespace === activeNs),
    }
  })()
  const summary = state?.summary || {}
  const nodes = cluster.nodes || []
  const deployments = cluster.deployments || []
  const pods = cluster.pods || []
  const services = cluster.services || []
  const namespaces = cluster.namespaces || []
  const pvcs = cluster.pvcs || []
  const pvs = cluster.pvs || []
  const events = cluster.events || []

  // The lab terminal below the console and the docked kubectl terminal run the same
  // cluster, so only one of them is shown at a time.
  const labTerminalShown = embedded && simTerminalOpen
  const dockShown = dockOpen && !(labTerminalShown && dock === 'terminal')
  const showDock = (which) => {
    setDock(which)
    setDockOpen(true)
    if (which === 'terminal' && labTerminalShown) onHideLabTerminal?.()
  }
  const toggleDock = () => (dockShown ? setDockOpen(false) : showDock(dock))

  const chromeProps = {
    onHints, onCheck, onExtend, onStop,
    onBackToTerminal: embedded ? (onToggleTerminal || undefined) : onExit,
    hintsLabel, checkDisabled, extendDisabled, showTimer: !own,
    backLabel: simTerminalOpen ? 'Hide terminal' : 'Terminal',
  }

  const breadcrumbs = [
    { label: 'Cluster', onClick: () => setNav('overview') },
  ]
  if (nav !== 'overview') {
    breadcrumbs.push({ label: SIDEBAR.find((s) => s.key === nav)?.label || nav })
  }

  if (!loading && state && !loggedIn) {
    const submitLogin = (e) => {
      e.preventDefault()
      if (busy) return
      const u = loginUser.trim().toLowerCase()
      const ok = (u === K8S_LAB_USER && loginPass === K8S_LAB_PASS) || (u === 'admin' && loginPass === 'admin')
      if (ok) {
        setLoginError('')
        setLoggedIn(true)
        run(() => k8sApi.login(sessionId, K8S_LAB_USER), 'Signed in')
      } else {
        setLoginError(`Invalid credentials. Use ${K8S_LAB_USER} / ${K8S_LAB_PASS}`)
      }
    }
    return (
      <div className={simPanelRoot(embedded, 'bg-[#1a1a2e]')}>
        <LabChromeBar title="Kubernetes Console" subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
        <div className="flex-1 flex items-center justify-center p-4">
          <SimLoginGateCard title="Sign in to Kubernetes" onClose={onExit} className="bg-white rounded shadow-2xl w-full max-w-[400px] overflow-hidden">
            <div className="px-6 py-4 text-white font-semibold flex items-center gap-2" style={{ background: ACCENT }}>
              <Layers size={18} /> Sign in to Kubernetes
            </div>
            <form onSubmit={submitLogin} className="p-6 space-y-4">
              <p className="text-sm text-slate-600">Authenticate to the lab cluster to manage workloads.</p>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Username</label>
                <input aria-label="Username" value={loginUser} onChange={(e) => setLoginUser(e.target.value)} autoFocus
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm" placeholder={K8S_LAB_USER} />
              </div>
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Password</label>
                <input aria-label="Password" type="password" value={loginPass} onChange={(e) => setLoginPass(e.target.value)}
                  className="w-full border border-slate-300 rounded px-3 py-2 text-sm" />
              </div>
              {loginError && <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded px-3 py-2">{loginError}</p>}
              <button type="submit" disabled={busy} className="k8s-btn-primary w-full py-2 flex items-center justify-center gap-2">
                <LogIn size={16} /> Sign In
              </button>
              <button type="button"
                onClick={() => { setLoginUser(K8S_LAB_USER); setLoginPass(K8S_LAB_PASS); setLoginError('') }}
                className="w-full py-1.5 text-xs text-slate-600 border border-slate-300 rounded hover:bg-slate-50">
                Use lab credentials (autofill)
              </button>
            </form>
          </SimLoginGateCard>
        </div>
      </div>
    )
  }

  const inspect = async (title, line) => {
    try {
      const res = await k8sApi.kubectl(sessionId, line)
      setViewer({ title, text: res?.output || '(no output)' })
      refresh()
    } catch (e) {
      setViewer({ title, text: e?.response?.data?.error || 'The command failed' })
    }
  }

  const renderContent = () => {
    if (graded) {
      const g = renderGradedPage({ nav, cluster, sessionId, busy, run, inspect, setScaleTarget, setDrainTarget })
      if (g) return g
    }
    const v2 = graded ? null : renderK8sV2Page({ nav, cluster, sessionId, busy, run, isOpenShift })
    if (v2) return v2
    if (nav === 'overview') {
      return (
        <div className="space-y-4">
          <div className="grid sm:grid-cols-4 gap-3">
            {[
              { label: 'Nodes Ready', value: `${summary.nodes_ready ?? 0}/${summary.nodes_total ?? 0}`, go: 'nodes' },
              { label: 'Pods Running', value: summary.pods_running ?? 0, go: 'pods' },
              { label: 'Deployments', value: `${summary.deployments_healthy ?? 0}/${summary.deployments_total ?? 0}`, go: 'workloads' },
              { label: 'Namespaces', value: summary.namespaces ?? 0, go: 'namespaces' },
            ].map((c) => (
              <button key={c.label} type="button" onClick={() => setNav(c.go)}
                className="text-left bg-white border border-slate-200 rounded p-4 hover:border-blue-300">
                <div className="text-2xl font-semibold" style={{ color: ACCENT }}>{c.value}</div>
                <div className="text-xs text-slate-500 mt-1">{c.label}</div>
              </button>
            ))}
          </div>
          {(summary.pods_crashloop > 0 || summary.pods_pending > 0 || summary.nodes_draining > 0) && (
            <div className="text-sm bg-amber-50 border border-amber-200 text-amber-900 rounded px-3 py-2">
              {[
                summary.pods_crashloop > 0 && `${summary.pods_crashloop} CrashLoopBackOff`,
                summary.pods_pending > 0 && `${summary.pods_pending} Pending`,
                summary.nodes_draining > 0 && `${summary.nodes_draining} draining`,
              ].filter(Boolean).join(' · ')}
            </div>
          )}
        </div>
      )
    }

    if (nav === 'nodes') {
      return (
        <SimDataTable
          searchKeys={['name', 'status']}
          columns={[
            { key: 'name', label: 'Name', sortable: true },
            {
              key: 'status', label: 'Status',
              render: (r) => <SimStatusBadge status={nodeTone(r.status)} label={r.unschedulable ? `${r.status} (cordoned)` : r.status} />,
            },
            { key: 'roles', label: 'Roles', render: (r) => (r.roles || []).join(', ') },
            { key: 'version', label: 'Version' },
            { key: 'cpu', label: 'CPU', render: (r) => `${r.requested?.cpu || '—'} / ${r.capacity?.cpu || '—'}` },
            { key: 'memory', label: 'Memory', render: (r) => `${r.requested?.memory || '—'} / ${r.capacity?.memory || '—'}` },
            {
              key: 'actions', label: 'Actions',
              render: (r) => (
                <div className="flex gap-1 flex-wrap">
                  <button type="button" className="k8s-btn-ghost" disabled={busy || r.unschedulable}
                    onClick={(e) => { e.stopPropagation(); run(() => k8sApi.cordonNode(sessionId, r.name), 'Cordoned') }}>
                    <Ban size={12} className="inline mr-0.5" />Cordon
                  </button>
                  <button type="button" className="k8s-btn-ghost" disabled={busy}
                    onClick={(e) => { e.stopPropagation(); run(() => k8sApi.drainNode(sessionId, r.name), 'Draining') }}>
                    <ArrowDownToLine size={12} className="inline mr-0.5" />Drain
                  </button>
                  <button type="button" className="k8s-btn-ghost" disabled={busy || !r.unschedulable}
                    onClick={(e) => { e.stopPropagation(); run(() => k8sApi.uncordonNode(sessionId, r.name), 'Uncordoned') }}>
                    <Unlock size={12} className="inline mr-0.5" />Uncordon
                  </button>
                </div>
              ),
            },
          ]}
          rows={nodes}
        />
      )
    }

    if (nav === 'workloads') {
      return (
        <div>
          <div className="flex justify-end mb-3">
            <button type="button" className="k8s-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              disabled={busy}
              onClick={() => run(() => k8sApi.createDeployment(sessionId, {
                name: `app-${Date.now().toString(36).slice(-4)}`,
                namespace: 'production',
                replicas: 1,
                image: 'nginx:1.25',
              }), 'Deployment created')}>
              <Plus size={14} /> Create Deployment
            </button>
          </div>
          <SimDataTable
          searchKeys={['name', 'namespace']}
          columns={[
            { key: 'name', label: 'Deployment', sortable: true },
            { key: 'namespace', label: 'Namespace', sortable: true },
            {
              key: 'ready', label: 'Ready',
              render: (r) => <SimStatusBadge status={depTone(r)} label={`${r.readyReplicas ?? 0}/${r.replicas ?? 0}`} />,
            },
            { key: 'image', label: 'Image', render: (r) => r.image || '—' },
            {
              key: 'actions', label: 'Actions',
              render: (r) => (
                <div className="flex gap-1 flex-wrap">
                  <button type="button" className="k8s-btn-ghost" disabled={busy}
                    onClick={(e) => {
                      e.stopPropagation()
                      setScaleTarget(r)
                      setScaleReplicas(r.replicas ?? 1)
                    }}>Scale</button>
                  <button type="button" className="k8s-btn-ghost" disabled={busy}
                    onClick={(e) => { e.stopPropagation(); run(() => k8sApi.restartDeployment(sessionId, r.name, r.namespace), 'Restarted') }}>
                    <RotateCw size={12} className="inline mr-0.5" />Restart
                  </button>
                  <button type="button" className="k8s-btn-ghost" disabled={busy}
                    onClick={(e) => { e.stopPropagation(); run(() => k8sApi.deleteDeployment(sessionId, r.name, r.namespace), 'Deleted') }}>
                    <Trash2 size={12} className="inline mr-0.5" />Delete
                  </button>
                </div>
              ),
            },
          ]}
          rows={deployments}
        />
        </div>
      )
    }

    if (nav === 'pods') {
      return (
        <SimDataTable
          searchKeys={['name', 'namespace', 'node']}
          columns={[
            { key: 'name', label: 'Name', sortable: true },
            { key: 'namespace', label: 'Namespace', sortable: true },
            {
              key: 'phase', label: 'Status',
              render: (r) => {
                const reason = (r.containers || []).find((c) => c.reason)?.reason
                return <SimStatusBadge status={podTone(r.phase, r.containers)} label={reason || r.phase} />
              },
            },
            { key: 'node', label: 'Node', render: (r) => r.node || '—' },
            { key: 'restarts', label: 'Restarts', render: (r) => (r.containers || []).reduce((n, c) => n + (c.restartCount || 0), 0) },
            {
              key: 'actions', label: 'Actions',
              render: (r) => (
                <button type="button" className="k8s-btn-ghost" disabled={busy}
                  onClick={(e) => { e.stopPropagation(); run(() => k8sApi.deletePod(sessionId, r.name, r.namespace), 'Pod deleted') }}>
                  <Trash2 size={12} className="inline mr-0.5" />Delete
                </button>
              ),
            },
          ]}
          rows={pods}
        />
      )
    }

    if (nav === 'services') {
      return (
        <div>
          <div className="flex justify-end mb-3">
            <button type="button" className="k8s-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              onClick={() => run(() => k8sApi.createService(sessionId, {
                name: `svc-${Date.now().toString(36).slice(-4)}`,
                namespace: 'production',
                port: 80,
              }), 'Service created')} disabled={busy}>
              <Plus size={14} /> Create Service
            </button>
          </div>
          <SimDataTable
            searchKeys={['name', 'namespace', 'type']}
            columns={[
              { key: 'name', label: 'Name', sortable: true },
              { key: 'namespace', label: 'Namespace', sortable: true },
              { key: 'type', label: 'Type', sortable: true },
              { key: 'clusterIP', label: 'Cluster IP' },
              { key: 'externalIP', label: 'External IP', render: (r) => r.externalIP || '—' },
              {
                key: 'ports', label: 'Ports',
                render: (r) => (r.ports || []).map((p) => `${p.port}${p.nodePort ? `:${p.nodePort}` : ''}/${p.protocol}`).join(', '),
              },
            ]}
            rows={services}
          />
        </div>
      )
    }

    if (nav === 'namespaces') {
      return (
        <div>
          <div className="flex justify-end mb-3">
            <button type="button" className="k8s-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              onClick={() => setNsOpen(true)} disabled={busy}>
              <Plus size={14} /> Create Namespace
            </button>
          </div>
          <SimDataTable
            searchKeys={['name', 'status']}
            columns={[
              { key: 'name', label: 'Name', sortable: true },
              { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'Active' ? 'success' : 'pending'} label={r.status} /> },
              {
                key: 'actions', label: 'Actions',
                render: (r) => (r.name === 'default' || r.name === 'kube-system') ? null : (
                  <button type="button" className="k8s-btn-ghost" disabled={busy}
                    onClick={(e) => { e.stopPropagation(); run(() => k8sApi.deleteNamespace(sessionId, r.name), 'Namespace deleted') }}>
                    <Trash2 size={12} className="inline mr-0.5" />Delete
                  </button>
                ),
              },
            ]}
            rows={namespaces}
          />
        </div>
      )
    }

    if (nav === 'storage') {
      return (
        <div className="space-y-6">
          <div>
            <div className="flex justify-between items-center mb-2 flex-wrap gap-2">
              <h3 className="text-sm font-semibold text-slate-700">Persistent Volume Claims</h3>
              <button type="button" className="k8s-btn-primary flex items-center gap-1" disabled={busy}
                onClick={() => run(() => k8sApi.createPvc(sessionId, {
                  name: `claim-${Date.now().toString(36).slice(-4)}`,
                  namespace: 'production',
                  capacity: '10Gi',
                }), 'PVC created')}>
                Create PVC
              </button>
            </div>
            <SimDataTable
              searchKeys={['name', 'namespace', 'status']}
              columns={[
                { key: 'name', label: 'Name', sortable: true },
                { key: 'namespace', label: 'Namespace', sortable: true },
                { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={pvcTone(r.status)} label={r.status} /> },
                { key: 'capacity', label: 'Capacity', render: (r) => r.capacity || '—' },
                { key: 'storageClass', label: 'Storage Class', render: (r) => r.storageClass || '—' },
                {
                  key: 'actions', label: 'Actions',
                  render: (r) => r.status === 'Pending' ? (
                    <button type="button" className="k8s-btn-ghost" disabled={busy}
                      onClick={(e) => { e.stopPropagation(); run(() => k8sApi.bindPvc(sessionId, r.name, r.namespace), 'PVC bound') }}>
                      Bind
                    </button>
                  ) : null,
                },
              ]}
              rows={pvcs}
            />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-slate-700 mb-2">Persistent Volumes</h3>
            <SimDataTable
              searchKeys={['name', 'status']}
              columns={[
                { key: 'name', label: 'Name', sortable: true },
                { key: 'status', label: 'Status' },
                { key: 'capacity', label: 'Capacity' },
                { key: 'claim', label: 'Claim', render: (r) => r.claim || '—' },
                { key: 'storageClass', label: 'Storage Class', render: (r) => r.storageClass || '—' },
              ]}
              rows={pvs}
            />
          </div>
        </div>
      )
    }

    return (
      <SimDataTable
        searchKeys={['message', 'reason', 'involvedObject', 'namespace']}
        columns={[
          { key: 'time', label: 'Time', render: (r) => r.time || '—' },
          { key: 'type', label: 'Type', render: (r) => r.type || '—' },
          { key: 'reason', label: 'Reason' },
          { key: 'involvedObject', label: 'Object', render: (r) => r.involvedObject || '—' },
          { key: 'namespace', label: 'Namespace', render: (r) => r.namespace || '—' },
          { key: 'message', label: 'Message' },
        ]}
        rows={[...events].reverse()}
      />
    )
  }

  return (
    <div className={simPanelRoot(embedded, 'bg-[#f5f7fb] text-slate-900')}>
      <LabChromeBar title={isOpenShift ? 'OpenShift Console' : 'Kubernetes Console'} subtitle={scenario?.title || slug} accent={accent} {...chromeProps}>
        {/* The own cluster has its own sign-in (DirectorySignIn). */}
        {!workspace && <DirectoryAccountSignIn console="k8s" sessionId={sessionId} />}
      </LabChromeBar>
      {workspace && <K8sClusterBar workspace={workspace} busy={busy} run={run} />}
      {state?.cluster?.api_error && (
        <p role="alert" data-testid="k8s-api-error" className="shrink-0 px-3 py-1 text-xs font-mono bg-red-50 text-red-900 border-b border-red-200">
          {state.cluster.api_error}
        </p>
      )}
      {state && !graded && inRouter && (
        <p className="shrink-0 px-3 py-1 text-xs bg-blue-50 text-blue-900 border-b border-blue-200">
          This lab has no code editor. To write and deploy your own code, open <Link to="/kubernetes" className="underline font-semibold">your own cluster</Link>.
        </p>
      )}
      <div className="flex flex-1 min-h-0">
        <SimSidebar sections={SIDEBAR} activeKey={nav} onSelect={setNav} accent={accent}
          className="!w-[220px] !bg-[#1e2430] text-white" />
        <div className="flex-1 min-w-0 flex flex-col">
          {graded && nav === 'editor' ? (
            <div className="flex-1 min-h-0 p-2">
              <K8sCodeEditor sessionId={sessionId} files={cluster.manifest_files || []}
                namespace={own ? (activeNs === 'default' ? '' : activeNs) : (activeNs || 'default')}
                refresh={refresh} showTerminal={!labTerminalShown} manageFiles={own} version={workspace?.files_version} />
            </div>
          ) : (
          <main className="flex-1 min-h-0 overflow-auto p-5 bg-[#f5f7fb]">
            <div className="flex items-center justify-between gap-3 flex-wrap">
              <SimBreadcrumbs items={breadcrumbs} />
              {graded && (
                <label className="text-xs text-slate-600 flex items-center gap-1">Namespace
                  <select aria-label="Namespace filter" data-testid="k8s-ns-filter" className="border rounded px-1 py-0.5 text-xs bg-white"
                    value={activeNs} onChange={(e) => setNsFilter(e.target.value)}>
                    <option value="">All namespaces</option>
                    {(rawCluster.namespaces || []).map((n) => <option key={n.name} value={n.name}>{n.name}</option>)}
                  </select>
                </label>
              )}
            </div>
            {state?.limitations?.length > 0 && graded && nav === 'overview' && (
              <p className="text-xs text-slate-500 mb-3" data-testid="k8s-limitations">{state.limitations[0]}</p>
            )}
            {hasBrowser && nav === 'browser'
              ? <K8sLabBrowser sessionId={sessionId} cluster={rawCluster} forwards={workspace?.forwards || []} />
              : nav === 'cloud' && state?.cluster?.cloud ? <K8sCloudView cloud={state.cluster.cloud} /> : renderContent()}
          </main>
          )}
          {graded && nav !== 'editor' && (
            <section className="shrink-0 border-t border-slate-300 bg-white flex flex-col" style={{ height: dockShown ? 'min(300px, 45%)' : 34 }} aria-label="Workbench">
              <div className="flex items-center gap-1 px-2 border-b border-slate-200 bg-slate-100 h-[34px] shrink-0">
                <button type="button" className={`text-xs px-3 py-1 rounded ${dock === 'terminal' ? 'bg-white shadow font-semibold' : ''}`}
                  onClick={() => showDock('terminal')} data-testid="k8s-dock-terminal">kubectl terminal</button>
                <button type="button" className={`text-xs px-3 py-1 rounded ${dock === 'manifest' ? 'bg-white shadow font-semibold' : ''}`}
                  onClick={() => showDock('manifest')} data-testid="k8s-dock-manifest">Manifest editor</button>
                <button type="button" className="ml-auto text-xs px-2 text-slate-600" onClick={toggleDock} data-testid="k8s-dock-toggle">
                  {dock === 'terminal' ? (dockShown ? 'Hide terminal' : 'Show terminal') : (dockShown ? 'Collapse' : 'Expand')}
                </button>
                {!tasksOpen && <button type="button" className="text-xs px-2 text-slate-600" onClick={() => setTasksOpen(true)}>Show tasks</button>}
              </div>
              {dockShown && (
                <div className="flex-1 min-h-0">
                  {dock === 'terminal'
                    ? <K8sKubectlTerminal sessionId={sessionId} onAfter={refresh} />
                    : <K8sManifestEditor sessionId={sessionId} files={cluster.manifest_files || []} onAfter={refresh} defaultNs={activeNs || 'default'} />}
                </div>
              )}
            </section>
          )}
        </div>
        {graded && tasksOpen && state?.lab && (
          <SimLabTasksPanel lab={state.lab} title={scenario?.title || 'Lab tasks'} testPrefix="k8s" accent={ACCENT} border="#d6dff5" ink="#1f2d4d"
            onCollapse={() => setTasksOpen(false)} />
        )}
      </div>

      <SimModal open={!!viewer} onClose={() => setViewer(null)} title={viewer?.title || ''} width="max-w-4xl">
        <pre className="text-[12px] whitespace-pre-wrap max-h-[60vh] overflow-auto bg-slate-900 text-slate-100 rounded p-3" data-testid="k8s-viewer-text">{viewer?.text}</pre>
      </SimModal>

      <SimModal open={!!drainTarget} onClose={() => setDrainTarget(null)} title={`Drain ${drainTarget?.name || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setDrainTarget(null)}>Cancel</button>
          <button type="button" className="k8s-btn-primary px-3 py-1.5 text-sm" disabled={busy} data-testid="k8s-drain-confirm"
            onClick={async () => {
              const target = drainTarget
              setDrainTarget(null)
              try {
                const res = await k8sApi.drainNode(sessionId, target.name, drainFlags)
                setViewer({ title: `kubectl drain ${target.name}`, text: res?.output || res?.message || 'done' })
              } catch (e) {
                setViewer({ title: `kubectl drain ${target.name}`, text: e?.response?.data?.output || e?.response?.data?.error || 'drain failed' })
              }
              refresh()
            }}>Drain</button>
        </>}>
        <p className="text-sm text-slate-200 mb-2">Equivalent of <code>kubectl drain {drainTarget?.name}</code> with the flags below. The node is cordoned first.</p>
        {[['ignoreDaemonsets', '--ignore-daemonsets'], ['deleteEmptydirData', '--delete-emptydir-data'], ['force', '--force']].map(([k, label]) => (
          <label key={k} className="flex items-center gap-2 text-sm text-slate-200 py-0.5">
            <input type="checkbox" checked={drainFlags[k]} onChange={(e) => setDrainFlags((f) => ({ ...f, [k]: e.target.checked }))} />{label}
          </label>
        ))}
      </SimModal>

      <SimModal open={!!scaleTarget} onClose={() => setScaleTarget(null)} title={`Scale ${scaleTarget?.name || ''}`}
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setScaleTarget(null)}>Cancel</button>
          <button type="button" className="k8s-btn-primary px-3 py-1.5 text-sm" disabled={busy}
            onClick={() => {
              if (scaleTarget.kind) {
                run(() => k8sApi.kubectl(sessionId, `kubectl scale ${scaleTarget.kind}/${scaleTarget.name} --replicas=${Number(scaleReplicas)} -n ${scaleTarget.namespace}`)
                  .then((r) => ({ ok: (r?.exit_code ?? 0) === 0, message: r?.output, error: r?.output })), 'Scaled')
              } else {
                run(() => k8sApi.scaleDeployment(sessionId, scaleTarget.name, Number(scaleReplicas), scaleTarget.namespace), 'Scaled')
              }
              setScaleTarget(null)
            }}>Scale</button>
        </>}>
        <label className="block text-sm text-slate-200">Replicas
          <input type="number" min={0} max={20} className="mt-1 w-full border rounded px-2 py-1.5 text-sm text-slate-900"
            value={scaleReplicas} onChange={(e) => setScaleReplicas(e.target.value)} />
        </label>
      </SimModal>

      <SimModal open={nsOpen} onClose={() => setNsOpen(false)} title="Create Namespace"
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setNsOpen(false)}>Cancel</button>
          <button type="button" className="k8s-btn-primary px-3 py-1.5 text-sm" disabled={busy || !newNs.trim()}
            onClick={() => {
              run(() => k8sApi.createNamespace(sessionId, newNs.trim()), 'Namespace created')
              setNsOpen(false)
              setNewNs('')
            }}>Create</button>
        </>}>
        <label className="block text-sm text-slate-200">Name
          <input className="mt-1 w-full border rounded px-2 py-1.5 text-sm text-slate-900"
            value={newNs} onChange={(e) => setNewNs(e.target.value)} placeholder="staging-2" />
        </label>
      </SimModal>
    </div>
  )
}
