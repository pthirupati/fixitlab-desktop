import { Ban, ArrowDownToLine, Unlock, RotateCw, Trash2, Undo2, FileText, ScrollText, Eye } from 'lucide-react'
import { SimDataTable, SimStatusBadge } from '../sim/shared'
import { k8sApi } from '../../api/k8s'

/** The cluster's tables. Every button here is a real kubectl operation (same semantics as the terminal). A graded lab
 *  offers no one-click "create" or "bind" shortcuts, because it is graded on the cluster state; the company cluster
 *  (`company`) adds them (see K8sCompanyPanels). */

function tone(status) {
  if (['Running', 'Ready', 'Bound', 'Active', 'Available', 'Completed', 'Complete', 'Succeeded'].includes(status)) return 'success'
  if (['Pending', 'ContainerCreating', 'Terminating', 'Released', 'PodInitializing', 'Suspended'].includes(status)) return 'pending'
  if (/^Init:/.test(String(status)) && !/Error|CrashLoop|ImagePull/.test(String(status))) return 'pending'
  return 'error'
}

/** kubectl line -> the { ok, message, error } shape `run` understands. */
const asResult = (r) => ({ ok: (r?.exit_code ?? 0) === 0, message: r?.output, error: r?.output })

const ghost = 'k8s-btn-ghost'

export function renderGradedPage({ nav, cluster, sessionId, busy, run, inspect, setScaleTarget, setDrainTarget, company = false }) {
  const nodes = cluster.nodes || []
  const pods = cluster.pods || []
  const deployments = cluster.deployments || []
  const stop = (fn) => (e) => { e.stopPropagation(); fn() }
  const describe = (kind, name, ns) => inspect(`${kind} ${name}`, `kubectl describe ${kind} ${name}${ns ? ` -n ${ns}` : ''}`)
  const yaml = (kind, name, ns) => inspect(`${kind} ${name} (YAML)`, `kubectl get ${kind} ${name}${ns ? ` -n ${ns}` : ''} -o yaml`)

  if (nav === 'nodes') {
    return (
      <SimDataTable
        searchKeys={['name', 'status']}
        columns={[
          { key: 'name', label: 'Name', sortable: true },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.status)} label={r.unschedulable ? `${r.status}, SchedulingDisabled` : r.status} /> },
          { key: 'roles', label: 'Roles', render: (r) => (r.roles || []).join(', ') },
          { key: 'pods', label: 'Pods', render: (r) => r.podCount },
          { key: 'cpu', label: 'CPU req / alloc', render: (r) => `${r.requested?.cpu || '0'} / ${r.allocatable?.cpu || '—'}` },
          { key: 'taints', label: 'Taints', render: (r) => (r.taints || []).map((t) => `${t.key}${t.value ? `=${t.value}` : ''}:${t.effect}`).join(', ') || '—' },
          { key: 'pressure', label: 'Pressure', render: (r) => {
            const on = (r.conditions || []).filter((c) => c.status === 'True' && c.type !== 'Ready').map((c) => c.type)
            return on.length ? <SimStatusBadge status="error" label={on.join(', ')} /> : '—'
          } },
          {
            key: 'actions', label: 'Actions',
            render: (r) => (
              <div className="flex gap-1 flex-wrap">
                <button type="button" className={ghost} onClick={stop(() => describe('node', r.name))}><Eye size={12} className="inline mr-0.5" />Describe</button>
                <button type="button" className={ghost} disabled={busy || r.unschedulable} onClick={stop(() => run(() => k8sApi.cordonNode(sessionId, r.name), 'Cordoned'))}>
                  <Ban size={12} className="inline mr-0.5" />Cordon
                </button>
                <button type="button" className={ghost} disabled={busy} onClick={stop(() => setDrainTarget(r))}>
                  <ArrowDownToLine size={12} className="inline mr-0.5" />Drain
                </button>
                <button type="button" className={ghost} disabled={busy || !r.unschedulable} onClick={stop(() => run(() => k8sApi.uncordonNode(sessionId, r.name), 'Uncordoned'))}>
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

  if (nav === 'pods') {
    return (
      <SimDataTable
        searchKeys={['name', 'namespace', 'node', 'status']}
        pageSize={15}
        columns={[
          { key: 'name', label: 'Name', sortable: true },
          { key: 'namespace', label: 'Namespace', sortable: true },
          { key: 'ready', label: 'Ready' },
          { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.status)} label={r.status} /> },
          { key: 'restarts', label: 'Restarts', render: (r) => (r.containers || []).reduce((n, c) => n + (c.restartCount || 0), 0) },
          { key: 'node', label: 'Node', render: (r) => r.node || '—' },
          {
            key: 'actions', label: 'Actions',
            render: (r) => (
              <div className="flex gap-1 flex-wrap">
                <button type="button" className={ghost} onClick={stop(() => describe('pod', r.name, r.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button>
                <button type="button" className={ghost} onClick={stop(() => inspect(`Logs of ${r.name}`, `kubectl logs ${r.name} -n ${r.namespace}`))}><ScrollText size={12} className="inline mr-0.5" />Logs</button>
                <button type="button" className={ghost} onClick={stop(() => inspect(`Scheduling of ${r.name}`, `scheduler-explain ${r.name} -n ${r.namespace}`))}>Scheduling</button>
                <button type="button" className={ghost} disabled={busy} onClick={stop(() => run(() => k8sApi.deletePod(sessionId, r.name, r.namespace), 'Pod deleted'))}>
                  <Trash2 size={12} className="inline mr-0.5" />Delete
                </button>
              </div>
            ),
          },
        ]}
        rows={pods}
      />
    )
  }

  const kc = (line, msg) => run(() => k8sApi.kubectl(sessionId, line).then(asResult), msg)

  if (nav === 'workloads') {
    const Section = ({ title, rows, children }) => (rows && rows.length > 0 ? (
      <div className="mb-6" data-testid={`k8s-section-${title.toLowerCase().replace(/[^a-z]/g, '')}`}>
        <h3 className="text-sm font-semibold text-slate-700 mb-2">{title}</h3>
        {children}
      </div>
    ) : null)
    const actions = (kind, r, extra) => (
      <div className="flex gap-1 flex-wrap">
        <button type="button" className={ghost} onClick={stop(() => describe(kind, r.name, r.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button>
        <button type="button" className={ghost} onClick={stop(() => yaml(kind, r.name, r.namespace))}><FileText size={12} className="inline mr-0.5" />YAML</button>
        {extra}
        <button type="button" className={ghost} disabled={busy} onClick={stop(() => kc(`kubectl delete ${kind} ${r.name} -n ${r.namespace}`, 'Deleted'))}>
          <Trash2 size={12} className="inline mr-0.5" />Delete
        </button>
      </div>
    )
    return (
      <div>
        <h3 className="text-sm font-semibold text-slate-700 mb-2">Deployments</h3>
        <SimDataTable
          searchKeys={['name', 'namespace']}
          columns={[
            { key: 'name', label: 'Deployment', sortable: true },
            { key: 'namespace', label: 'Namespace', sortable: true },
            { key: 'ready', label: 'Ready', render: (r) => <SimStatusBadge status={r.readyReplicas === r.replicas && r.replicas > 0 ? 'success' : r.readyReplicas === 0 ? 'error' : 'pending'} label={`${r.readyReplicas ?? 0}/${r.replicas ?? 0}`} /> },
            { key: 'updatedReplicas', label: 'Up-to-date' },
            { key: 'image', label: 'Image' },
            {
              key: 'actions', label: 'Actions',
              render: (r) => (
                <div className="flex gap-1 flex-wrap">
                  <button type="button" className={ghost} onClick={stop(() => describe('deployment', r.name, r.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button>
                  <button type="button" className={ghost} onClick={stop(() => yaml('deployment', r.name, r.namespace))}><FileText size={12} className="inline mr-0.5" />YAML</button>
                  <button type="button" className={ghost} disabled={busy} onClick={stop(() => setScaleTarget(r))}>Scale</button>
                  <button type="button" className={ghost} disabled={busy} onClick={stop(() => run(() => k8sApi.restartDeployment(sessionId, r.name, r.namespace), 'Rolling restart started'))}>
                    <RotateCw size={12} className="inline mr-0.5" />Restart
                  </button>
                  <button type="button" className={ghost} disabled={busy} onClick={stop(() => run(() => k8sApi.rolloutUndo(sessionId, r.name, r.namespace), 'Rolled back'))}>
                    <Undo2 size={12} className="inline mr-0.5" />Undo rollout
                  </button>
                  <button type="button" className={ghost} disabled={busy} onClick={stop(() => run(() => k8sApi.deleteResource(sessionId, 'deployment', r.name, r.namespace), 'Deleted'))}>
                    <Trash2 size={12} className="inline mr-0.5" />Delete
                  </button>
                </div>
              ),
            },
          ]}
          rows={deployments}
        />
        <div className="mt-6" />
        <Section title="StatefulSets" rows={cluster.statefulsets}>
          <SimDataTable searchKeys={['name', 'namespace']} columns={[
            { key: 'name', label: 'StatefulSet', sortable: true }, { key: 'namespace', label: 'Namespace' },
            { key: 'ready', label: 'Ready', render: (r) => <SimStatusBadge status={r.readyReplicas === r.replicas && r.replicas > 0 ? 'success' : r.readyReplicas === 0 ? 'error' : 'pending'} label={r.ready} /> },
            { key: 'serviceName', label: 'Service' }, { key: 'image', label: 'Image' },
            { key: 'actions', label: 'Actions', render: (r) => actions('statefulset', r, <>
              <button type="button" className={ghost} disabled={busy} onClick={stop(() => setScaleTarget({ ...r, kind: 'statefulset' }))}>Scale</button>
              <button type="button" className={ghost} disabled={busy} onClick={stop(() => kc(`kubectl rollout restart statefulset/${r.name} -n ${r.namespace}`, 'Rolling restart started'))}><RotateCw size={12} className="inline mr-0.5" />Restart</button>
            </>) },
          ]} rows={cluster.statefulsets} />
        </Section>
        <Section title="DaemonSets" rows={cluster.daemonsets}>
          <SimDataTable searchKeys={['name', 'namespace']} columns={[
            { key: 'name', label: 'DaemonSet', sortable: true }, { key: 'namespace', label: 'Namespace' },
            { key: 'ready', label: 'Ready', render: (r) => <SimStatusBadge status={r.desired > 0 && r.ready === r.desired ? 'success' : r.desired === 0 ? 'error' : 'pending'} label={`${r.ready}/${r.desired}`} /> },
            { key: 'nodeSelector', label: 'Node selector', render: (r) => Object.entries(r.nodeSelector || {}).map(([k, v]) => `${k}=${v}`).join(', ') || '—' },
            { key: 'actions', label: 'Actions', render: (r) => actions('daemonset', r, <button type="button" className={ghost} disabled={busy} onClick={stop(() => kc(`kubectl rollout restart daemonset/${r.name} -n ${r.namespace}`, 'Rolling restart started'))}><RotateCw size={12} className="inline mr-0.5" />Restart</button>) },
          ]} rows={cluster.daemonsets} />
        </Section>
        <Section title="Jobs" rows={cluster.jobs}>
          <SimDataTable searchKeys={['name', 'namespace', 'status']} columns={[
            { key: 'name', label: 'Job', sortable: true }, { key: 'namespace', label: 'Namespace' },
            { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.status === 'Running' ? 'Pending' : r.status)} label={r.status} /> },
            { key: 'completions', label: 'Completions' }, { key: 'failed', label: 'Failed pods', render: (r) => r.failed || 0 },
            { key: 'owner', label: 'Owner', render: (r) => r.owner || '—' },
            { key: 'actions', label: 'Actions', render: (r) => actions('job', r, <button type="button" className={ghost} onClick={stop(() => inspect(`Logs of job ${r.name}`, `kubectl logs job/${r.name} -n ${r.namespace}`))}><ScrollText size={12} className="inline mr-0.5" />Logs</button>) },
          ]} rows={cluster.jobs} />
        </Section>
        <Section title="CronJobs" rows={cluster.cronjobs}>
          <SimDataTable searchKeys={['name', 'namespace']} columns={[
            { key: 'name', label: 'CronJob', sortable: true }, { key: 'namespace', label: 'Namespace' },
            { key: 'schedule', label: 'Schedule' },
            { key: 'suspend', label: 'Suspended', render: (r) => <SimStatusBadge status={r.suspend ? 'error' : 'success'} label={r.suspend ? 'Suspended' : 'Active'} /> },
            { key: 'active', label: 'Active jobs' }, { key: 'lastSchedule', label: 'Last schedule', render: (r) => r.lastSchedule || '—' },
            { key: 'actions', label: 'Actions', render: (r) => actions('cronjob', r, <>
              <button type="button" className={ghost} disabled={busy} onClick={stop(() => kc(`kubectl patch cronjob ${r.name} -n ${r.namespace} -p '{"spec":{"suspend":${r.suspend ? 'false' : 'true'}}}'`, r.suspend ? 'Resumed' : 'Suspended'))}>{r.suspend ? 'Resume' : 'Suspend'}</button>
              <button type="button" className={ghost} disabled={busy} onClick={stop(() => kc(`kubectl create job ${r.name}-manual-${Date.now().toString(36).slice(-4)} --from=cronjob/${r.name} -n ${r.namespace}`, 'Job created from the CronJob'))}>Run now</button>
            </>) },
          ]} rows={cluster.cronjobs} />
        </Section>
        <Section title="Ray clusters" rows={cluster.ray_clusters}>
          <SimDataTable searchKeys={['name', 'namespace']} columns={[
            { key: 'name', label: 'RayCluster', sortable: true }, { key: 'namespace', label: 'Namespace' },
            { key: 'desiredWorkerReplicas', label: 'Desired workers', render: (r) => r.desiredWorkerReplicas ?? '—' },
            { key: 'availableWorkerReplicas', label: 'Available workers', render: (r) => r.availableWorkerReplicas ?? '—' },
            { key: 'desiredGPU', label: 'GPUs', render: (r) => r.desiredGPU || '—' },
            { key: 'state', label: 'Status', render: (r) => <SimStatusBadge status={r.state === 'ready' ? 'success' : 'pending'} label={r.state || 'pending'} /> },
            { key: 'actions', label: 'Actions', render: (r) => actions('raycluster', r) },
          ]} rows={cluster.ray_clusters} />
        </Section>
      </div>
    )
  }

  if (nav === 'hpa') {
    return (
      <div>
        <p className="text-xs text-slate-500 mb-2">HorizontalPodAutoscalers read CPU utilisation from metrics-server (kubectl top); <code>&lt;unknown&gt;</code> means no metric could be computed.</p>
        <SimDataTable searchKeys={['name', 'namespace', 'reference']} columns={[
          { key: 'name', label: 'Name', sortable: true }, { key: 'namespace', label: 'Namespace' }, { key: 'reference', label: 'Target' },
          { key: 'targets', label: 'CPU now/target', render: (r) => <SimStatusBadge status={r.scalingActive === 'True' ? (r.scalingLimited === 'True' ? 'pending' : 'success') : 'error'} label={r.targets} /> },
          { key: 'min', label: 'Min' }, { key: 'max', label: 'Max' }, { key: 'replicas', label: 'Replicas' },
          { key: 'message', label: 'Condition', render: (r) => <span>{r.scalingActive === 'True' ? (r.scalingLimited === 'True' ? 'Capped at maxReplicas' : 'Scaling normally') : (r.reason || 'No metrics')}{r.scalingActive !== 'True' && r.message ? <span className="block text-[11px] text-slate-500">{r.message}</span> : null}</span> },
          { key: 'actions', label: 'Actions', render: (r) => (
            <div className="flex gap-1">
              <button type="button" className={ghost} onClick={stop(() => describe('hpa', r.name, r.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button>
              <button type="button" className={ghost} onClick={stop(() => yaml('hpa', r.name, r.namespace))}><FileText size={12} className="inline mr-0.5" />YAML</button>
              <button type="button" className={ghost} disabled={busy} onClick={stop(() => kc(`kubectl delete hpa ${r.name} -n ${r.namespace}`, 'Deleted'))}><Trash2 size={12} className="inline mr-0.5" />Delete</button>
            </div>
          ) },
        ]} rows={cluster.hpas || []} />
      </div>
    )
  }

  if (nav === 'quotas') {
    const quotas = cluster.quotas || []
    const lrs = cluster.limitranges || []
    return (
      <div className="space-y-6">
        <div>
          <h3 className="text-sm font-semibold text-slate-700 mb-2">Resource quotas</h3>
          {quotas.length === 0 && <p className="text-xs text-slate-500">No ResourceQuota in this namespace.</p>}
          {quotas.map((q) => (
            <div key={`${q.namespace}/${q.name}`} className="mb-3 bg-white border border-slate-200 rounded p-3" data-testid={`k8s-quota-${q.name}`}>
              <div className="text-sm font-medium mb-1">{q.name} <span className="text-slate-500 text-xs">({q.namespace})</span>
                <button type="button" className={`${ghost} ml-2`} onClick={stop(() => describe('quota', q.name, q.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button></div>
              <table className="text-xs"><tbody>{q.rows.map((r) => (
                <tr key={r.resource}><td className="pr-4 py-0.5 text-slate-600">{r.resource}</td><td className="pr-2 font-mono">{r.used}</td><td className="text-slate-400">of</td><td className="pl-2 font-mono">{r.hard}</td></tr>
              ))}</tbody></table>
            </div>
          ))}
        </div>
        <div>
          <h3 className="text-sm font-semibold text-slate-700 mb-2">Limit ranges</h3>
          {lrs.length === 0 && <p className="text-xs text-slate-500">No LimitRange in this namespace.</p>}
          {lrs.map((lr) => (
            <div key={`${lr.namespace}/${lr.name}`} className="mb-3 bg-white border border-slate-200 rounded p-3">
              <div className="text-sm font-medium mb-1">{lr.name} <span className="text-slate-500 text-xs">({lr.namespace})</span>
                <button type="button" className={`${ghost} ml-2`} onClick={stop(() => describe('limitrange', lr.name, lr.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button></div>
              {lr.limits.map((l, i) => (
                <div key={i} className="text-xs font-mono text-slate-700">{l.type}: {['min', 'max', 'default', 'defaultRequest'].filter((k) => l[k]).map((k) => `${k} ${Object.entries(l[k]).map(([a, b]) => `${a}=${b}`).join(',')}`).join(' · ')}</div>
              ))}
            </div>
          ))}
        </div>
      </div>
    )
  }

  if (nav === 'services') {
    return (
      <SimDataTable
        searchKeys={['name', 'namespace', 'type']}
        columns={[
          { key: 'name', label: 'Name', sortable: true },
          { key: 'namespace', label: 'Namespace', sortable: true },
          { key: 'type', label: 'Type' },
          { key: 'clusterIP', label: 'Cluster IP' },
          { key: 'ports', label: 'Port → target', render: (r) => (r.ports || []).map((p) => `${p.port}→${p.targetPort}`).join(', ') },
          { key: 'selector', label: 'Selector', render: (r) => Object.entries(r.selector || {}).map(([k, v]) => `${k}=${v}`).join(',') || '—' },
          {
            key: 'actions', label: 'Actions',
            render: (r) => (
              <div className="flex gap-1">
                <button type="button" className={ghost} onClick={stop(() => describe('service', r.name, r.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button>
                <button type="button" className={ghost} onClick={stop(() => yaml('service', r.name, r.namespace))}><FileText size={12} className="inline mr-0.5" />YAML</button>
              </div>
            ),
          },
        ]}
        rows={cluster.services || []}
      />
    )
  }

  const simple = (cols, rows, kind, keys = ['name', 'namespace'], extra, expandRow) => (
    <SimDataTable
      searchKeys={keys}
      expandRow={expandRow}
      columns={[...cols, {
        key: 'actions', label: 'Actions',
        render: (r) => (
          <div className="flex gap-1">
            <button type="button" className={ghost} onClick={stop(() => describe(kind, r.name, r.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button>
            <button type="button" className={ghost} onClick={stop(() => yaml(kind, r.name, r.namespace))}><FileText size={12} className="inline mr-0.5" />YAML</button>
            {extra?.(r)}
          </div>
        ),
      }]}
      rows={rows}
    />
  )

  if (nav === 'ingress') {
    return simple([
      { key: 'name', label: 'Name', sortable: true }, { key: 'namespace', label: 'Namespace' },
      { key: 'className', label: 'Class', render: (r) => r.className || '—' },
      { key: 'rules', label: 'Routes', render: (r) => (r.rules || []).map((x) => `${x.host}${x.path} (${x.pathType}) → ${x.service}:${x.port}`).join(' · ') },
    ], cluster.ingresses || [], 'ingress')
  }
  if (nav === 'netpol') {
    return simple([
      { key: 'name', label: 'Name', sortable: true }, { key: 'namespace', label: 'Namespace' },
      { key: 'pod_selector', label: 'Selects pods', render: (r) => Object.entries(r.pod_selector || {}).map(([k, v]) => `${k}=${v}`).join(',') || 'all' },
      { key: 'policy_types', label: 'Types', render: (r) => (r.policy_types || []).join(', ') },
    ], cluster.network_policies || [], 'networkpolicy')
  }
  if (nav === 'configmaps') {
    return simple([
      { key: 'name', label: 'Name', sortable: true }, { key: 'namespace', label: 'Namespace' },
      { key: 'data', label: 'Keys', render: (r) => Object.keys(r.data || {}).join(', ') },
    ], (cluster.configmaps || []).filter((c) => c.namespace !== 'kube-system'), 'configmap', ['name', 'namespace'],
    company ? (r) => (
      <button type="button" className={ghost} disabled={busy}
        onClick={stop(() => run(() => k8sApi.patchResource(sessionId, 'configmap', r.name, { data: { 'lab.patched': 'true' } }, r.namespace), 'ConfigMap patched'))}>Patch</button>
    ) : undefined,
    company ? (r) => <pre className="text-xs p-2 bg-slate-50 overflow-auto">{JSON.stringify(r.data || {}, null, 2)}</pre> : undefined)
  }
  if (nav === 'secrets') {
    return simple([
      { key: 'name', label: 'Name', sortable: true }, { key: 'namespace', label: 'Namespace' }, { key: 'type', label: 'Type' },
      { key: 'dataKeys', label: 'Keys', render: (r) => (r.dataKeys || []).join(', ') },
    ], cluster.secrets || [], 'secret')
  }
  if (nav === 'rbac') {
    return (
      <div className="space-y-6">
        <div>
          <h3 className="text-sm font-semibold text-slate-700 mb-2">Roles</h3>
          {simple([
            { key: 'name', label: 'Role', sortable: true }, { key: 'namespace', label: 'Namespace' },
            { key: 'rules', label: 'Rules', render: (r) => (r.rules || []).map((x) => `${(x.resources || []).join(',')}: ${(x.verbs || []).join(',')}`).join(' · ') },
          ], cluster.roles || [], 'role')}
        </div>
        <div>
          <h3 className="text-sm font-semibold text-slate-700 mb-2">Role bindings</h3>
          {simple([
            { key: 'name', label: 'Binding', sortable: true }, { key: 'namespace', label: 'Namespace' },
            { key: 'roleRef', label: 'Role', render: (r) => r.roleRef?.name },
            { key: 'subjects', label: 'Subjects', render: (r) => (r.subjects || []).map((s) => `${s.kind}:${s.namespace ? `${s.namespace}/` : ''}${s.name}`).join(', ') },
          ], cluster.role_bindings || [], 'rolebinding')}
        </div>
      </div>
    )
  }
  if (nav === 'namespaces') {
    return (
      <SimDataTable searchKeys={['name']} columns={[{ key: 'name', label: 'Name', sortable: true }, { key: 'status', label: 'Status' },
        { key: 'labels', label: 'Labels', render: (r) => Object.entries(r.labels || {}).map(([k, v]) => `${k}=${v}`).join(', ') },
        ...(company ? [{ key: 'actions', label: 'Actions', render: (r) => (['default', 'kube-system', 'kube-public', 'kube-node-lease'].includes(r.name) ? null : (
          <button type="button" className={ghost} disabled={busy} onClick={stop(() => run(() => k8sApi.deleteNamespace(sessionId, r.name), 'Namespace deleted'))}>
            <Trash2 size={12} className="inline mr-0.5" />Delete
          </button>
        )) }] : [])]} rows={cluster.namespaces || []} />
    )
  }
  if (nav === 'storage') {
    return (
      <div className="space-y-6">
        <div>
          <h3 className="text-sm font-semibold text-slate-700 mb-2">Persistent Volume Claims</h3>
          <SimDataTable
            searchKeys={['name', 'namespace', 'status']}
            columns={[
              { key: 'name', label: 'Name', sortable: true }, { key: 'namespace', label: 'Namespace' },
              { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.status)} label={r.status} /> },
              { key: 'capacity', label: 'Capacity' }, { key: 'storageClass', label: 'Storage class', render: (r) => r.storageClass || '—' },
              { key: 'accessModes', label: 'Access', render: (r) => (r.accessModes || []).join(', ') },
              {
                key: 'actions', label: 'Actions',
                render: (r) => (
                  <div className="flex gap-1">
                    <button type="button" className={ghost} onClick={stop(() => describe('pvc', r.name, r.namespace))}><Eye size={12} className="inline mr-0.5" />Describe</button>
                    <button type="button" className={ghost} onClick={stop(() => yaml('pvc', r.name, r.namespace))}><FileText size={12} className="inline mr-0.5" />YAML</button>
                    {company && r.status === 'Pending' && (
                      <button type="button" className={ghost} disabled={busy} onClick={stop(() => run(() => k8sApi.bindPvc(sessionId, r.name, r.namespace), 'PVC bound'))}>Bind</button>
                    )}
                    <button type="button" className={ghost} disabled={busy} onClick={stop(() => run(() => k8sApi.deleteResource(sessionId, 'pvc', r.name, r.namespace), 'Claim deleted'))}>
                      <Trash2 size={12} className="inline mr-0.5" />Delete
                    </button>
                  </div>
                ),
              },
            ]}
            rows={cluster.pvcs || []}
          />
        </div>
        <div>
          <h3 className="text-sm font-semibold text-slate-700 mb-2">Persistent Volumes</h3>
          <SimDataTable
            searchKeys={['name', 'status']}
            columns={[
              { key: 'name', label: 'Name', sortable: true }, { key: 'status', label: 'Status', render: (r) => <SimStatusBadge status={tone(r.status)} label={r.status} /> },
              { key: 'capacity', label: 'Capacity' }, { key: 'claim', label: 'Claim', render: (r) => r.claim || '—' },
              { key: 'storageClass', label: 'Storage class', render: (r) => r.storageClass || '—' }, { key: 'reclaimPolicy', label: 'Reclaim' },
            ]}
            rows={cluster.pvs || []}
          />
        </div>
      </div>
    )
  }
  return null
}
