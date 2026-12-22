import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, act } from '@testing-library/react'

const action = vi.hoisted(() => vi.fn())
vi.mock('../../api/gcp', () => ({ gcpApi: { action } }))

import {
  SqlOps, SecretOps, RunOps, FunctionOps, PubsubOps, GkeOps, ArmorOps, LogsRouter, PeeringSection, SubnetAccessSection, SnapshotRestore, PUBSUB_AGENT,
} from './GcpOpsPanels'

const ST = {
  client_ip: '203.0.113.25',
  instances: [{ name: 'web01' }],
  networks: [
    { name: 'vpc-prod', subnets: [{ name: 'subnet-private', range: '10.128.16.0/20', private_google_access: false }], peerings: [{ name: 'p1', peer: 'vpc-data' }] },
    { name: 'vpc-data', subnets: [], peerings: [] },
  ],
  cloud_sql_instances: [{ name: 'sql-prod', database_version: 'POSTGRES_15', tier: 't', state: 'RUNNABLE', ip: '1.2.3.4', private_ip: '10.0.0.5', availability: 'ZONAL',
    public_ip_enabled: true, authorized_networks: [], backups: { enabled: false, pitr: false, retained: 1 }, backup_runs: [], storage_gb: 100, storage_used_gb: 100, auto_resize: false }],
  secrets: [{ name: 'db-password', iam: [], versions: [{ version: '1', state: 'DISABLED', created: 'x' }, { version: '2', state: 'ENABLED', created: 'x' }] }],
  cloud_run_services: [{ name: 'storefront', url: 'https://s', ingress: 'all', container_port: 8080, memory_mb: 512, iam: [],
    revisions: [{ name: 'storefront-00001-a', image: 'i1', container_port: 8080, memory_mb: 512, traffic_pct: 0 }, { name: 'storefront-00002-b', image: 'i2', container_port: 8080, memory_mb: 512, traffic_pct: 100 }] }],
  cloud_functions: [{ name: 'sync-orders', runtime: 'python312', memory_mb: 512, timeout_s: 60, vpc_connector: '', env: {}, iam: [] }],
  vpc_connectors: [{ name: 'conn-1', network: 'vpc-prod', ip_range: '10.8.0.0/28', state: 'READY' }],
  pubsub_topics: [{ name: 'orders', iam: [], subscriptions: [{ name: 'orders-worker', type: 'Pull', undelivered: 3, ack_deadline_s: 10, dead_letter: { topic: '', max_attempts: 5 }, iam: [] }] },
    { name: 'orders-dlq', iam: [], subscriptions: [] }],
  gke_clusters: [{ name: 'gke-prod', version: '1.29', endpoint: '1.1.1.1', workloads: [{ name: 'api', replicas: 2, cpu_m: 250 }], schedule: { nodes: 2, pending: 1, running: 1 },
    master_authorized_networks: { enabled: true, cidrs: ['198.51.100.0/24'] },
    node_pools: [{ name: 'default-pool', machine_type: 'e2-standard-2', node_count: 2, version: '1.29', autoscaling: { enabled: false, min: 1, max: 3 } }] }],
  armor_policies: [{ name: 'edge-waf', attached_to: ['lb'], rules: [{ priority: 200, action: 'deny(403)', match: 'srcIpRanges=203.0.112.0/22', description: '' }, { priority: 2147483647, action: 'allow', match: 'srcIpRanges=*', description: '' }] }],
  log_sinks: [{ name: 'audit-export', destination: 'storage.googleapis.com/b', filter: 'severity>=NOTICE', writer_identity: 'serviceAccount:w', disabled: false }],
  log_exclusions: [{ name: 'drop-noisy-services', filter: 'severity>=WARNING', disabled: false }],
  snapshots: [{ name: 'app-data-nightly-1024', source_disk: 'app-data', created: '2026-10-24', size_gb: 50 }],
}

const run = vi.fn(async (fn) => (typeof fn === 'function' ? fn() : null))
const props = { st: ST, sessionId: 's1', busy: false, run }
const lastCall = () => action.mock.calls[action.mock.calls.length - 1]
const fire = async (el) => { await act(async () => { fireEvent.click(el) }) }
const type = async (label, value) => { await act(async () => { fireEvent.change(screen.getByLabelText(label), { target: { value } }) }) }
const btn = (name) => screen.getByRole('button', { name })

describe('GCP service panels send the engine actions the labs grade', () => {
  beforeEach(() => { action.mockReset(); action.mockResolvedValue({ ok: true, message: 'done', verdict: 'CONNECTED' }); run.mockClear() })
  afterEach(() => cleanup())

  it('Cloud SQL: authorized networks, settings and the connection test', async () => {
    render(<SqlOps {...props} />)
    await type('Authorized networks of sql-prod', '203.0.113.0/24,34.72.1.10/32')
    await fire(btn('Save authorized networks of sql-prod'))
    expect(lastCall()).toEqual(['s1', 'sql_set_networks', { name: 'sql-prod', networks: '203.0.113.0/24,34.72.1.10/32' }])
    await act(async () => { fireEvent.click(screen.getByLabelText('Automated backups')) })
    await type('Storage capacity', '200')
    await fire(btn('Save settings of sql-prod'))
    expect(lastCall()[1]).toBe('sql_update')
    expect(lastCall()[2]).toMatchObject({ name: 'sql-prod', backup_enabled: true, storage_gb: 200 })
    await fire(btn('Test connection to sql-prod'))
    expect(lastCall()).toEqual(['s1', 'sql_probe', { name: 'sql-prod', source_ip: '203.0.113.25' }])
    expect(screen.getByText('Storage full: writes fail')).toBeTruthy()
  })

  it('Secret Manager: version state, grant and access test', async () => {
    render(<SecretOps {...props} />)
    await fire(btn('Disable version 2 of db-password'))
    expect(lastCall()).toEqual(['s1', 'secret_version', { secret: 'db-password', version: '2', op: 'disable' }])
    await type('Principal for db-password', 'serviceAccount:app@x')
    await fire(btn('Grant access on db-password'))
    expect(lastCall()).toEqual(['s1', 'secret_iam', { secret: 'db-password', member: 'serviceAccount:app@x', role: 'roles/secretmanager.secretAccessor', op: 'add' }])
    await type('Access db-password as', 'serviceAccount:app@x')
    await fire(btn('Access db-password'))
    expect(lastCall()).toEqual(['s1', 'secret_access', { secret: 'db-password', version: 'latest', as_member: 'serviceAccount:app@x' }])
  })

  it('Cloud Run: traffic split must add up to 100, deploy and invoker', async () => {
    render(<RunOps {...props} />)
    await type('Traffic % for storefront-00001-a', '60')
    expect(btn('Apply traffic split of storefront').disabled).toBe(true)
    await type('Traffic % for storefront-00002-b', '40')
    await fire(btn('Apply traffic split of storefront'))
    expect(lastCall()[1]).toBe('run_set_traffic')
    expect(lastCall()[2].traffic).toEqual([{ revision: 'storefront-00001-a', percent: 60 }, { revision: 'storefront-00002-b', percent: 40 }])
    await type('Container port of storefront', '3000')
    await fire(btn('Deploy new revision of storefront'))
    expect(lastCall()[2]).toMatchObject({ name: 'storefront', container_port: 3000, memory_mb: 512 })
    await type('Principal for storefront', 'allUsers')
    await fire(btn('Grant access on storefront'))
    expect(lastCall()[2]).toMatchObject({ name: 'storefront', member: 'allUsers', role: 'roles/run.invoker', op: 'add' })
    await fire(btn('Send test request to storefront'))
    expect(lastCall()[1]).toBe('run_probe')
  })

  it('Cloud Functions: env, connector and a connector form', async () => {
    render(<FunctionOps {...props} />)
    await type('Environment variables of sync-orders', 'DB_HOST=10.128.0.50,DB_USER=app')
    await type('VPC connector of sync-orders', 'conn-1')
    await fire(btn('Deploy sync-orders'))
    expect(lastCall()[1]).toBe('function_update')
    expect(lastCall()[2]).toMatchObject({ name: 'sync-orders', env: 'DB_HOST=10.128.0.50,DB_USER=app', vpc_connector: 'conn-1' })
    await type('Connector name', 'conn-2')
    await fire(btn('Create connector'))
    expect(lastCall()).toEqual(['s1', 'create_vpc_connector', { name: 'conn-2', network: 'vpc-prod', ip_range: '10.8.0.0/28' }])
  })

  it('Pub/Sub: subscription settings, service agent hint and health check', async () => {
    render(<PubsubOps {...props} />)
    expect(screen.getAllByText(PUBSUB_AGENT).length).toBeGreaterThan(0)
    await type('Ack deadline of orders-worker', '60')
    await type('Dead-letter topic of orders-worker', 'orders-dlq')
    await fire(btn('Save subscription orders-worker'))
    expect(lastCall()[2]).toMatchObject({ topic: 'orders', subscription: 'orders-worker', ack_deadline_s: 60, dead_letter_topic: 'orders-dlq', max_attempts: 5 })
    await fire(btn('Check health of orders-worker'))
    expect(lastCall()).toEqual(['s1', 'pubsub_probe', { topic: 'orders', subscription: 'orders-worker' }])
  })

  it('GKE: pending pods, node pool autoscaling, authorized networks and kubectl', async () => {
    render(<GkeOps {...props} />)
    expect(screen.getByText('1 running, 1 pending')).toBeTruthy()
    await act(async () => { fireEvent.click(screen.getByLabelText('Autoscaling of default-pool')) })
    await type('Max nodes of default-pool', '6')
    await fire(btn('Save node pool default-pool'))
    expect(lastCall()[2]).toMatchObject({ cluster: 'gke-prod', pool: 'default-pool', autoscale: true, max: 6 })
    await type('Authorized networks of gke-prod', '198.51.100.0/24,203.0.113.0/24')
    await fire(btn('Save authorized networks of gke-prod'))
    expect(lastCall()).toEqual(['s1', 'gke_master_networks', { cluster: 'gke-prod', enabled: true, cidrs: '198.51.100.0/24,203.0.113.0/24' }])
    await fire(btn('Run kubectl on gke-prod'))
    expect(lastCall()).toEqual(['s1', 'gke_kubectl', { cluster: 'gke-prod', command: 'get pods' }])
  })

  it('Cloud Armor: add a rule, delete a rule (never the default) and test a request', async () => {
    render(<ArmorOps {...props} />)
    expect(screen.queryByRole('button', { name: 'Delete rule 2147483647 of edge-waf' })).toBeNull()
    await type('New rule priority for edge-waf', '150')
    await type('New rule source ranges for edge-waf', '203.0.113.0/24')
    await type('New rule action for edge-waf', 'allow')
    await fire(btn('Add rule to edge-waf'))
    expect(lastCall()).toEqual(['s1', 'armor_add_rule', { policy: 'edge-waf', priority: 150, action: 'allow', src_ranges: '203.0.113.0/24' }])
    await fire(btn('Delete rule 200 of edge-waf'))
    expect(lastCall()).toEqual(['s1', 'armor_delete_rule', { policy: 'edge-waf', priority: 200 }])
    await fire(btn('Test request through edge-waf'))
    expect(lastCall()).toEqual(['s1', 'armor_probe', { policy: 'edge-waf', ip: '203.0.113.25', attack: false }])
  })

  it('Logs Router: edit the exclusion filter and write a test entry', async () => {
    render(<LogsRouter {...props} />)
    await type('Filter of exclusion drop-noisy-services', 'severity<=INFO')
    await fire(btn('Save exclusion drop-noisy-services'))
    expect(lastCall()).toEqual(['s1', 'log_exclusion_update', { name: 'drop-noisy-services', filter: 'severity<=INFO' }])
    await fire(btn('Write test log entry'))
    expect(lastCall()).toEqual(['s1', 'log_write_test', { severity: 'ERROR' }])
    await fire(btn('Disable sink audit-export'))
    expect(lastCall()).toEqual(['s1', 'log_sink_update', { name: 'audit-export', disabled: true }])
  })

  it('VPC: peering shows INACTIVE until both sides exist, subnet Private Google Access toggles, snapshot restore', async () => {
    render(<><PeeringSection {...props} /><SubnetAccessSection {...props} /><SnapshotRestore {...props} /></>)
    expect(screen.getByText('INACTIVE')).toBeTruthy()
    await type('Peering name', 'peer-data-to-prod')
    await type('Peering network', 'vpc-data')
    await type('Peered network', 'vpc-prod')
    await fire(btn('Create peering'))
    expect(lastCall()).toEqual(['s1', 'create_peering', { name: 'peer-data-to-prod', network: 'vpc-data', peer: 'vpc-prod' }])
    await fire(btn('Private Google Access for subnet-private: off'))
    expect(lastCall()).toEqual(['s1', 'update_subnet', { network: 'vpc-prod', subnet: 'subnet-private', private_google_access: true }])
    await type('New disk name from app-data-nightly-1024', 'app-data-restored')
    await fire(btn('Create disk from app-data-nightly-1024'))
    expect(lastCall()).toEqual(['s1', 'create_disk_from_snapshot', { snapshot: 'app-data-nightly-1024', name: 'app-data-restored' }])
  })
})
