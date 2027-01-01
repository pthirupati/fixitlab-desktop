import { useState } from 'react'
import { Plus } from 'lucide-react'
import { SimDataTable, SimStatusBadge, SimModal } from '../sim/shared'
import { k8sApi } from '../../api/k8s'

/** The one-click forms of the company cluster. Each one runs as the matching kubectl / helm command on the server, so
 *  what it creates shows in the terminal too. Graded labs do not get them: they are graded on the cluster state. */

const suffix = (n = 4) => Date.now().toString(36).slice(-n)

function Add({ busy, onClick, children }) {
  return (
    <button type="button" className="k8s-btn-primary flex items-center gap-1 px-3 py-1.5 text-sm" disabled={busy} onClick={onClick}>
      <Plus size={14} /> {children}
    </button>
  )
}

function CreateNamespace({ sessionId, busy, run }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const create = () => {
    if (!name.trim()) return
    run(() => k8sApi.createNamespace(sessionId, name.trim()), 'Namespace created')
    setOpen(false)
    setName('')
  }
  return (
    <>
      <Add busy={busy} onClick={() => setOpen(true)}>Create Namespace</Add>
      <SimModal open={open} onClose={() => setOpen(false)} title="Create Namespace"
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setOpen(false)}>Cancel</button>
          <button type="button" className="k8s-btn-primary px-3 py-1.5 text-sm" disabled={busy || !name.trim()} onClick={create}>Create</button>
        </>}>
        <label className="block text-sm text-slate-200">Name
          <input className="mt-1 w-full border rounded px-2 py-1.5 text-sm text-slate-900" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
      </SimModal>
    </>
  )
}

/** The create buttons shown above a page's table. */
export function CompanyToolbar({ nav, sessionId, busy, run }) {
  const form = (label, call, done) => <Add busy={busy} onClick={() => run(call, done)}>{label}</Add>
  const buttons = {
    workloads: () => form('Create Deployment', () => k8sApi.createDeployment(sessionId, { name: `app-${suffix()}`, namespace: 'production', replicas: 1, image: 'nginx:1.25' }), 'Deployment created'),
    services: () => form('Create Service', () => k8sApi.createService(sessionId, { name: `svc-${suffix()}`, namespace: 'production', port: 80 }), 'Service created'),
    ingress: () => form('Create Ingress', () => k8sApi.createIngress(sessionId, { name: `ing-${suffix()}`, host: 'app.fixitlab.io', service: 'frontend' }), 'Ingress created'),
    netpol: () => form('Create NetworkPolicy', () => k8sApi.createNetworkPolicy(sessionId, { name: `allow-${suffix(3)}`, app: 'api' }), 'NetworkPolicy created'),
    configmaps: () => form('Apply ConfigMap', () => k8sApi.applyConfigMap(sessionId, `cm-${suffix()}`, { KEY: 'value' }), 'ConfigMap applied'),
    secrets: () => form('Apply Secret', () => k8sApi.applySecret(sessionId, `sec-${suffix()}`, ['password']), 'Secret applied'),
    hpa: () => form('Create HPA', () => k8sApi.createHpa(sessionId, { name: `hpa-${suffix(3)}` }), 'HPA created'),
    rbac: () => form('Bind role', () => k8sApi.createRoleBinding(sessionId, { name: `rb-${suffix()}`, role: 'secret-reader', subject: 'deploy-bot', subject_kind: 'User' }), 'RoleBinding created'),
    storage: () => form('Create PVC', () => k8sApi.createPvc(sessionId, { name: `claim-${suffix()}`, namespace: 'production', capacity: '10Gi' }), 'PVC created'),
    namespaces: () => <CreateNamespace sessionId={sessionId} busy={busy} run={run} />,
  }
  if (!buttons[nav]) return null
  return <div className="flex justify-end mb-2">{buttons[nav]()}</div>
}

/** Pages only the company cluster's console has: Helm releases and the OpenShift blades. */
export function renderCompanyPage({ nav, cluster, sessionId, busy, run }) {
  const stop = (fn) => (e) => { e.stopPropagation(); fn() }
  const head = (title, button) => (
    <div className="flex justify-between items-center flex-wrap gap-2"><h2 className="text-lg font-semibold">{title}</h2>{button}</div>
  )
  const add = (label, call, done) => <Add busy={busy} onClick={() => run(call, done)}>{label}</Add>

  if (nav === 'helm') {
    return (
      <div className="space-y-3">
        {head('Helm Releases', add('Install chart', () => k8sApi.helmInstall(sessionId, { name: `chart-${suffix()}` }), 'Helm install complete'))}
        <SimDataTable searchKeys={['name', 'namespace', 'chart', 'status']} rows={cluster.helm_releases || []} columns={[
          { key: 'name', label: 'Name', sortable: true }, { key: 'namespace', label: 'Namespace' }, { key: 'chart', label: 'Chart' },
          { key: 'version', label: 'Version' },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={r.status === 'deployed' ? 'success' : 'error'} label={r.status} /> },
          { key: 'revision', label: 'Rev' },
          {
            key: 'actions', label: 'Actions', render: (r) => (
              <div className="flex gap-1 flex-wrap">
                <button type="button" className="k8s-btn-ghost" disabled={busy} onClick={stop(() => run(() => k8sApi.helmUpgrade(sessionId, r.name, r.namespace), 'Helm upgrade complete'))}>Upgrade</button>
                <button type="button" className="k8s-btn-ghost" disabled={busy || (r.revision || 1) <= 1} onClick={stop(() => run(() => k8sApi.helmRollback(sessionId, r.name, r.namespace), 'Helm rollback complete'))}>Rollback</button>
                <button type="button" className="k8s-btn-ghost" disabled={busy} onClick={stop(() => run(() => k8sApi.helmUninstall(sessionId, r.name, r.namespace), 'Helm uninstall complete'))}>Uninstall</button>
              </div>
            ),
          },
        ]} />
      </div>
    )
  }
  if (!cluster.openshift) return null
  if (nav === 'projects') {
    return (
      <div className="space-y-3">
        {head('Projects', add('Create Project', () => k8sApi.createOpenShiftProject(sessionId, { name: `proj-${suffix()}` }), 'Project created'))}
        <SimDataTable searchKeys={['name', 'status']} rows={cluster.openshift_projects || []} columns={[
          { key: 'name', label: 'Name', sortable: true }, { key: 'displayName', label: 'Display name' },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status="success" label={r.status} /> },
        ]} />
      </div>
    )
  }
  if (nav === 'routes') {
    return (
      <div className="space-y-3">
        {head('Routes', add('Create Route', () => k8sApi.createOpenShiftRoute(sessionId, { name: `route-${suffix()}`, service: 'api' }), 'Route created'))}
        <SimDataTable searchKeys={['name', 'namespace', 'host', 'service']} rows={cluster.openshift_routes || []} columns={[
          { key: 'name', label: 'Name', sortable: true }, { key: 'namespace', label: 'Namespace' }, { key: 'host', label: 'Hostname' },
          { key: 'service', label: 'Service' }, { key: 'tls', label: 'TLS' },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status="success" label={r.status} /> },
        ]} />
      </div>
    )
  }
  if (nav === 'builds') {
    return (
      <div className="space-y-3">
        {head('Builds', add('Start Build', () => k8sApi.startOpenShiftBuild(sessionId, { name: 'api' }), 'Build recorded'))}
        <p className="text-xs text-slate-500">Builds are recorded here; no image is produced.</p>
        <SimDataTable searchKeys={['name', 'namespace', 'from']} rows={cluster.openshift_builds || []} columns={[
          { key: 'name', label: 'Build', sortable: true }, { key: 'namespace', label: 'Namespace' }, { key: 'from', label: 'From' },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status="success" label={r.status} /> },
          { key: 'duration', label: 'Duration (s)' },
        ]} />
        <h3 className="text-sm font-semibold text-slate-600 pt-2">Security Context Constraints</h3>
        <SimDataTable searchKeys={['name']} rows={cluster.sccs || []} columns={[
          { key: 'name', label: 'SCC' }, { key: 'priority', label: 'Priority' },
          { key: 'users', label: 'Users', render: (r) => (r.users || []).join(', ') },
        ]} />
      </div>
    )
  }
  return null
}
