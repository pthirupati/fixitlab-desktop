/**
 * The managed Kubernetes cluster of a Kubernetes lab (EKS, AKS, GKE), as its cloud console shows it. Used by the AWS,
 * Azure and GCP consoles. There is one cluster: every button runs the matching provider CLI command on the lab's state
 * (server side) and the command is shown, so the console and the lab terminal cannot disagree.
 */
import { useEffect, useState } from 'react'

const ROLE = 'arn:aws:iam::111122223333:role/'
const NAMES = {
  eks: { cluster: 'Cluster', pool: 'node group', cli: 'aws eks update-kubeconfig --region us-east-1 --name' },
  aks: { cluster: 'Kubernetes service', pool: 'node pool', cli: 'az aks get-credentials' },
  gke: { cluster: 'Cluster', pool: 'node pool', cli: 'gcloud container clusters get-credentials' },
}
const ACCESS_ROLES = {
  eks: ['AmazonEKSViewPolicy', 'AmazonEKSEditPolicy', 'AmazonEKSAdminPolicy', 'AmazonEKSClusterAdminPolicy'],
  aks: ['Azure Kubernetes Service RBAC Reader', 'Azure Kubernetes Service RBAC Writer', 'Azure Kubernetes Service RBAC Cluster Admin'],
  gke: ['roles/container.viewer', 'roles/container.developer', 'roles/container.admin'],
}

const field = 'mt-1 w-full border border-slate-300 rounded px-2 py-1 text-sm bg-white text-slate-900'
const button = 'border border-slate-400 rounded px-3 py-1 text-sm bg-white text-slate-900 hover:bg-slate-100 disabled:opacity-50'

function Card({ title, children }) {
  return (
    <section className="border border-slate-300 rounded p-3 bg-white text-slate-900">
      <h3 className="font-semibold text-sm mb-2">{title}</h3>
      {children}
    </section>
  )
}

function Table({ head, rows, empty }) {
  if (!rows.length) return <p className="text-sm text-slate-500">{empty}</p>
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead><tr>{head.map((h) => <th key={h} className="text-left font-medium text-slate-500 pr-3 py-1">{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-t border-slate-200">{r.map((c, j) => <td key={j} className="pr-3 py-1 align-top">{c}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** A form described as [key, label, initial, options?]; a boolean initial is a checkbox. */
function Form({ label, fields, submit, busy, onSubmit }) {
  const [values, setValues] = useState(() => Object.fromEntries(fields.map(([key, , initial]) => [key, initial])))
  const set = (key, value) => setValues((v) => ({ ...v, [key]: value }))
  return (
    <form aria-label={label} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 items-end"
      onSubmit={(e) => { e.preventDefault(); onSubmit(values) }}>
      {fields.map(([key, text, initial, options]) => (typeof initial === 'boolean' ? (
        <label key={key} className="text-xs flex items-center gap-2">
          <input type="checkbox" checked={values[key]} onChange={(e) => set(key, e.target.checked)} /> {text}
        </label>
      ) : (
        <label key={key} className="text-xs">
          {text}
          {options ? (
            <select className={field} value={values[key]} onChange={(e) => set(key, e.target.value)}>
              {options.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          ) : (
            <input className={field} value={values[key]} onChange={(e) => set(key, e.target.value)} />
          )}
        </label>
      )))}
      <div><button type="submit" className={button} disabled={busy}>{submit}</button></div>
    </form>
  )
}

function createFields(provider, options, ip) {
  const version = ['version', 'Kubernetes version', options.versions[1], options.versions]
  const size = ['size', 'Node size', options.sizes[0], options.sizes]
  if (provider === 'eks') {
    return [['name', 'Cluster name', ''], version, ['role_arn', 'Cluster service role ARN', `${ROLE}eksClusterRole`],
      ['subnets', 'Subnet IDs (at least two zones)', 'subnet-0a1,subnet-0b2'], ['public_access', 'Public endpoint access', true],
      ['private_access', 'Private endpoint access', false], ['public_cidrs', `Public access CIDRs (you are ${ip})`, '0.0.0.0/0']]
  }
  if (provider === 'aks') {
    return [['name', 'Cluster name', ''], ['resource_group', 'Resource group', 'rg-shop'], version, ['count', 'Node count', '2'], size,
      ['subnet', 'Virtual network subnet', 'aks-subnet', ['aks-subnet', 'apps-subnet']], ['plugin', 'Network plugin', 'azure', ['azure', 'kubenet']],
      ['private_cluster', 'Private cluster', false], ['authorized_cidrs', `API authorized IP ranges (you are ${ip}; empty: any)`, '']]
  }
  return [['name', 'Cluster name', ''], ['zone', 'Zone', 'us-central1-a'], version, ['count', 'Nodes', '1'], size,
    ['subnetwork', 'Subnetwork', 'default', ['default', 'gke-subnet']], ['private_nodes', 'Private nodes', false],
    ['private_endpoint', 'Private endpoint only', false], ['authorized_cidrs', `Authorized networks (you are ${ip}; empty: off)`, '']]
}

function networkFields(provider, cluster, ip) {
  if (provider === 'eks') {
    const vpc = cluster.resourcesVpcConfig || {}
    return [['public_access', 'Public endpoint access', vpc.endpointPublicAccess !== false],
      ['private_access', 'Private endpoint access', Boolean(vpc.endpointPrivateAccess)],
      ['public_cidrs', `Public access CIDRs (you are ${ip})`, (vpc.publicAccessCidrs || ['0.0.0.0/0']).join(',')]]
  }
  const current = provider === 'aks'
    ? (cluster.apiServerAccessProfile?.authorizedIpRanges || [])
    : (cluster.masterAuthorizedNetworksConfig?.enabled ? cluster.masterAuthorizedNetworksConfig.cidrBlocks : [])
  return [['authorized_cidrs', `Authorized IP ranges (you are ${ip}; empty: any)`, (current || []).join(',')]]
}

function poolFields(provider, options) {
  const base = [['name', 'Name', ''], ['count', 'Nodes', '2'], ['size', 'Node size', options.sizes[0], options.sizes]]
  if (provider === 'eks') {
    return [...base, ['min', 'Minimum', '1'], ['max', 'Maximum', '3'], ['node_role', 'Node role ARN', `${ROLE}eksNodeRole`],
      ['subnets', 'Subnet IDs', 'subnet-0a1,subnet-0b2']]
  }
  if (provider === 'aks') return [...base, ['labels', 'Labels (key=value)', ''], ['taints', 'Taints (key=value:Effect)', '']]
  return [...base, ['labels', 'Labels (key=value)', '']]
}

function PoolControls({ provider, pool, options, run, busy }) {
  const fields = [['count', 'Nodes', String(pool.count)]]
  if (provider === 'eks') fields.push(['min', 'Minimum', String(pool.min ?? 1)], ['max', 'Maximum', String(pool.max ?? 3)])
  return (
    <div className="space-y-2 border-t border-slate-200 pt-2 mt-2">
      <Form key={`scale-${pool.count}-${pool.min}-${pool.max}`} label={`Scale ${pool.name}`} fields={fields} submit={`Scale ${pool.name}`} busy={busy}
        onSubmit={(v) => run('scale_pool', { name: pool.name, ...v })} />
      {provider !== 'eks' && (
        <Form label={`Autoscaling of ${pool.name}`} submit={`Save autoscaling of ${pool.name}`} busy={busy}
          fields={[['enabled', 'Autoscale', Boolean(pool.autoscale)], ['min', 'Minimum', String(pool.autoscale?.min ?? 1)],
            ['max', 'Maximum', String(pool.autoscale?.max ?? 3)]]}
          onSubmit={(v) => run('autoscale_pool', { name: pool.name, ...v })} />
      )}
      {options.versions.some((v) => v > pool.version) && (
        <Form label={`Upgrade ${pool.name}`} submit={`Upgrade ${pool.name}`} busy={busy}
          fields={[['version', 'Node version', options.versions.find((v) => v > pool.version), options.versions.filter((v) => v > pool.version)]]}
          onSubmit={(v) => run('upgrade_pool', { name: pool.name, ...v })} />
      )}
    </div>
  )
}

export default function ManagedCluster({ managed, onAction, onRefresh }) {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const { provider, cluster, options, network } = managed
  const names = NAMES[provider]

  // The lab terminal changes the same cluster: read it again when this page is opened.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { onRefresh?.() }, [])

  const run = async (op, params = {}) => {
    if (busy) return
    setBusy(true)
    try {
      setResult(await onAction(op, params))
    } catch (err) {
      setResult({ ok: false, error: err?.response?.data?.error || 'The request failed' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 p-3 text-slate-900" data-testid="managed-cluster">
      <div className="text-xs rounded border border-amber-300 bg-amber-50 p-2">
        {managed.title} of this Kubernetes lab, in a simulated account. Changes here and in the lab terminal act on the same cluster.
        Deleting clusters and {names.pool}s is not simulated.
        {onRefresh && <button type="button" className={`${button} ml-2`} onClick={onRefresh}>Refresh</button>}
      </div>
      {result && (
        <div role="status" className={`text-xs rounded border p-2 whitespace-pre-wrap font-mono ${result.ok === false ? 'border-red-300 bg-red-50' : 'border-emerald-300 bg-emerald-50'}`}>
          {(result.commands || []).map((c) => `$ ${c}`).join('\n')}
          {result.commands?.length ? '\n' : ''}{result.ok === false ? result.error : result.output || result.message}
        </div>
      )}

      {!cluster ? (
        <Card title={`Create ${names.cluster.toLowerCase()}`}>
          <Form label="Create cluster" fields={createFields(provider, options, managed.workstation_ip)} submit="Create cluster" busy={busy}
            onSubmit={(v) => run('create_cluster', v)} />
        </Card>
      ) : (
        <>
          <Card title={`${names.cluster} ${cluster.name}`}>
            <Table head={['Version', 'Location', 'Status', 'kubectl in the lab terminal']} empty=""
              rows={[[cluster.version, cluster.region, cluster.status,
                managed.connected ? 'connected' : `not connected: run ${names.cli} ...`]]} />
            {managed.endpoint_error && <p className="text-sm text-red-700 mt-2">{managed.endpoint_error}</p>}
            {options.upgrades.length > 0 && (
              <div className="mt-2">
                <Form label="Upgrade control plane" submit="Upgrade control plane" busy={busy}
                  fields={[['version', 'Control plane version', options.upgrades[0], options.upgrades]]}
                  onSubmit={(v) => run('upgrade_control', v)} />
              </div>
            )}
            {provider === 'aks' && <button type="button" className={`${button} mt-2`} disabled={busy} onClick={() => run('get_upgrades')}>Check for upgrades</button>}
          </Card>

          <Card title={`${names.pool[0].toUpperCase()}${names.pool.slice(1)}s`}>
            <Table head={['Name', 'Size', 'Nodes', 'Version', 'Autoscaling', 'Status']} empty={`No ${names.pool}s: pods have nowhere to run.`}
              rows={managed.pools.map((p) => [p.name, p.size, p.count, p.version, p.autoscale ? `${p.autoscale.min} to ${p.autoscale.max}` : (p.max ? `${p.min} to ${p.max} (size limits)` : 'off'), p.status])} />
            {managed.pools.map((p) => <PoolControls key={p.name} provider={provider} pool={p} options={{ ...options, versions: options.versions.filter((v) => v <= cluster.version) }} run={run} busy={busy} />)}
            <div className="border-t border-slate-200 pt-2 mt-2">
              <Form label={`Add ${names.pool}`} fields={poolFields(provider, options)} submit={`Add ${names.pool}`} busy={busy}
                onSubmit={(v) => run('create_pool', v)} />
            </div>
          </Card>

          <Card title="Networking">
            <p className="text-sm mb-1">{provider === 'eks' ? 'VPC' : 'Virtual network'} {network.name} ({network.cidr})</p>
            <Table head={['Subnet', 'Range', 'Zone', 'Type', 'Used by this cluster']} empty=""
              rows={network.subnets.map((s) => {
                const used = (cluster.resourcesVpcConfig?.subnetIds || [cluster.vnetSubnet || cluster.subnetwork]).includes(s.id)
                return [s.id, s.cidr, s.zone, s.public ? 'public' : 'private', used ? 'yes' : 'no']
              })} />
            <div className="mt-2">
              <Form key={JSON.stringify(networkFields(provider, cluster, managed.workstation_ip))} label="API endpoint access" submit="Save endpoint access" busy={busy}
                fields={networkFields(provider, cluster, managed.workstation_ip)} onSubmit={(v) => run('network', v)} />
            </div>
          </Card>

          <Card title="Access">
            <Table head={['Principal', 'Level', 'Granted by']} empty="No access grants."
              rows={managed.access.map((a) => [a.principal, a.level || 'none', (a.policies || []).join(', ')])} />
            <div className="mt-2">
              <Form label="Grant access" submit="Grant access" busy={busy}
                fields={[['principal', provider === 'eks' ? 'IAM principal ARN' : 'User', ''], ['role', 'Role', ACCESS_ROLES[provider][0], ACCESS_ROLES[provider]],
                  ...(provider === 'eks' ? [['namespaces', 'Namespaces (empty: whole cluster)', '']] : [])]}
                onSubmit={(v) => run('grant_access', v)} />
            </div>
          </Card>

          {provider === 'eks' && (
            <Card title="Add-ons">
              <Table head={['Name']} empty="No add-ons installed." rows={managed.addons.map((a) => [a])} />
              {!managed.addons.includes('aws-ebs-csi-driver') && (
                <button type="button" className={`${button} mt-2`} disabled={busy} onClick={() => run('install_addon', { name: 'aws-ebs-csi-driver' })}>
                  Add aws-ebs-csi-driver
                </button>
              )}
            </Card>
          )}

          <Card title="Nodes">
            <Table head={['Name', 'Pool', 'Kubelet', 'Internal IP']} empty="No nodes."
              rows={managed.nodes.map((n) => [n.name, n.pool, n.version, n.address])} />
          </Card>
          <Card title="Workloads">
            <Table head={['Namespace', 'Deployment', 'Ready']} empty="No deployments."
              rows={managed.workloads.map((w) => [w.namespace, w.name, `${w.ready}/${w.replicas}`])} />
          </Card>
        </>
      )}
      {managed.updates.length > 0 && (
        <Card title={`${names.pool[0].toUpperCase()}${names.pool.slice(1)} updates`}>
          <Table head={['Pool', 'Status', 'Error']} empty=""
            rows={managed.updates.map((u) => [u.pool, u.status, u.error ? `${u.error} (${u.budget})` : ''])} />
        </Card>
      )}
    </div>
  )
}
