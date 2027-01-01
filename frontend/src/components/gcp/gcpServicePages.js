/* The pages of the services behind `svc_cli`: what each lists and which command each control sends. */

const REGION = 'us-central1'
const at = (r) => `--region=${r.region || REGION}`
const list = (v) => v || []

export const GCP_SERVICE_NAV = [
  ['builds', 'Cloud Build'], ['deploy', 'Cloud Deploy'], ['scc', 'Security Command Center'], ['vertex', 'Vertex AI'],
  ['dataflow', 'Dataflow'], ['composer', 'Composer'], ['dataproc', 'Dataproc'], ['bigtable', 'Bigtable'],
  ['firestore', 'Firestore'], ['redis', 'Memorystore'], ['appengine', 'App Engine'], ['profiler', 'Profiler'],
  ['autopilot', 'GKE Autopilot'], ['bqschema', 'BigQuery tables'],
]

export function gcpServicePage(nav, st) {
  const svc = st.svc || {}
  const project = st.project?.id || ''
  const pages = {
    builds: () => ({
      title: 'Cloud Build',
      intro: 'Builds are recorded, not run. Build config files are not read: build with an image tag or run a trigger.',
      tables: [
        { title: 'History', rows: list(svc.builds), columns: [['id', 'ID'], ['source', 'Source'], ['images', 'Images'], ['status', 'Status']],
          actions: [{ label: 'View log', tokens: (r) => ['builds', 'log', r.id] }] },
        { title: 'Triggers', rows: list(svc.triggers), columns: [['name', 'Name'], ['repo', 'Repository'], ['branchPattern', 'Branch'], ['filename', 'Config']],
          actions: [{ label: 'Run', tokens: (r) => ['builds', 'triggers', 'run', r.name, '--branch=main'] }] },
      ],
      forms: [{ title: 'Submit build', fields: [{ name: 'tag', label: 'Image tag', value: `gcr.io/${project}/web:2` }], tokens: (v) => ['builds', 'submit', `--tag=${v.tag}`] }],
    }),
    deploy: () => ({
      title: 'Cloud Deploy',
      tables: [
        { title: 'Delivery pipelines', rows: list(svc.pipelines), columns: [['name', 'Name'], ['stages', 'Stages']] },
        { title: 'Releases', rows: list(svc.releases), columns: [['name', 'Release'], ['pipeline', 'Pipeline'], ['createTime', 'Created']],
          actions: [{ label: 'Promote', tokens: (r) => ['deploy', 'releases', 'promote', `--release=${r.name}`, `--delivery-pipeline=${r.pipeline}`, at(r)] }] },
        { title: 'Rollouts', rows: list(svc.rollouts), columns: [['name', 'Rollout'], ['target', 'Target'], ['state', 'State'], ['approvalState', 'Approval']],
          actions: ['approve', 'reject'].map((verb) => ({
            label: verb === 'approve' ? 'Approve' : 'Reject', show: (r) => r.approvalState === 'NEEDS_APPROVAL',
            tokens: (r) => ['deploy', 'rollouts', verb, r.name, `--release=${r.release}`, `--delivery-pipeline=${r.pipeline}`, at(r)],
          })) },
      ],
      forms: [{ title: 'Create release', fields: [{ name: 'name', label: 'Release', value: 'rel-002' }, { name: 'image', label: 'Image', value: `${REGION}-docker.pkg.dev/${project}/apps/web:2.0` }],
        tokens: (v) => ['deploy', 'releases', 'create', v.name, '--delivery-pipeline=web-pipeline', `--region=${REGION}`, `--images=web=${v.image}`] }],
    }),
    scc: () => ({
      title: 'Security Command Center',
      tables: [{ title: 'Findings', rows: list(svc.findings), columns: [['category', 'Category'], ['severity', 'Severity'], ['state', 'State'], ['mute', 'Mute'], ['resourceName', 'Resource']],
        actions: [
          { label: 'Mute', show: (r) => r.mute !== 'MUTED', tokens: (r) => ['scc', 'findings', 'set-mute', r.name, `--project=${project}`, '--mute=MUTED'] },
          { label: 'Unmute', show: (r) => r.mute === 'MUTED', tokens: (r) => ['scc', 'findings', 'set-mute', r.name, `--project=${project}`, '--mute=UNMUTED'] },
          { label: 'Mark inactive', show: (r) => r.state === 'ACTIVE', tokens: (r) => ['scc', 'findings', 'update', r.name, `--project=${project}`, '--state=INACTIVE'] },
        ] }],
    }),
    vertex: () => ({
      title: 'Vertex AI',
      intro: 'Models and endpoints are records: no prediction is served.',
      tables: [
        { title: 'Models', rows: list(svc.models), columns: [['id', 'Model ID'], ['displayName', 'Name']],
          actions: [{ label: 'Delete', tokens: (r) => ['ai', 'models', 'delete', r.id, at(r)] }] },
        { title: 'Endpoints', rows: list(svc.endpoints).map((e) => ({ ...e, deployed: e.deployedModels.map((d) => d.displayName) })),
          columns: [['id', 'Endpoint ID'], ['displayName', 'Name'], ['deployed', 'Deployed models']],
          actions: [
            { label: 'Undeploy', show: (r) => r.deployedModels.length === 1, tokens: (r) => ['ai', 'endpoints', 'undeploy-model', r.id, at(r), `--deployed-model-id=${r.deployedModels[0].id}`] },
            { label: 'Delete', tokens: (r) => ['ai', 'endpoints', 'delete', r.id, at(r)] },
          ] },
      ],
      forms: [{ title: 'Deploy model', fields: [
        { name: 'endpoint', label: 'Endpoint', options: list(svc.endpoints).map((e) => e.id) },
        { name: 'model', label: 'Model', options: list(svc.models).map((m) => m.id) },
        { name: 'name', label: 'Deployed name', value: 'v1' }],
        tokens: (v) => ['ai', 'endpoints', 'deploy-model', v.endpoint, `--region=${REGION}`, `--model=${v.model}`, `--display-name=${v.name}`] }],
    }),
    dataflow: () => ({
      title: 'Dataflow',
      tables: [{ title: 'Jobs', rows: list(svc.dataflow_jobs), columns: [['name', 'Name'], ['type', 'Type'], ['state', 'State'], ['region', 'Region']],
        actions: [
          { label: 'Drain', show: (r) => r.state === 'Running' && r.type === 'Streaming', tokens: (r) => ['dataflow', 'jobs', 'drain', r.id, at(r)] },
          { label: 'Cancel', show: (r) => r.state === 'Running', tokens: (r) => ['dataflow', 'jobs', 'cancel', r.id, at(r)] },
        ] }],
      forms: [{ title: 'Create job from template', fields: [{ name: 'name', label: 'Job name', value: 'word-count' }, { name: 'path', label: 'Template', value: 'gs://dataflow-templates/latest/Word_Count' }],
        tokens: (v) => ['dataflow', 'jobs', 'run', v.name, `--gcs-location=${v.path}`, `--region=${REGION}`] }],
    }),
    composer: () => ({
      title: 'Cloud Composer',
      tables: [{ title: 'Environments', rows: list(svc.composer), columns: [['name', 'Name'], ['location', 'Location'], ['environmentSize', 'Size'], ['state', 'State']],
        actions: [
          { label: 'Unpause daily_etl', show: (r) => r.dags.daily_etl, tokens: (r) => ['composer', 'environments', 'run', r.name, `--location=${r.location}`, 'dags', 'unpause', '--', 'daily_etl'] },
          { label: 'Trigger daily_etl', tokens: (r) => ['composer', 'environments', 'run', r.name, `--location=${r.location}`, 'dags', 'trigger', '--', 'daily_etl'] },
          { label: 'Delete', tokens: (r) => ['composer', 'environments', 'delete', r.name, `--location=${r.location}`] },
        ] }],
      forms: [{ title: 'Create environment', fields: [{ name: 'name', label: 'Name', value: 'airflow-prod' }, { name: 'size', label: 'Size', options: ['small', 'medium', 'large'] }],
        tokens: (v) => ['composer', 'environments', 'create', v.name, `--location=${REGION}`, `--environment-size=${v.size}`] }],
    }),
    dataproc: () => ({
      title: 'Dataproc',
      tables: [
        { title: 'Clusters', rows: list(svc.dataproc), columns: [['name', 'Name'], ['workers', 'Workers'], ['status', 'Status'], ['region', 'Region']],
          actions: [
            { label: 'Stop', show: (r) => r.status === 'RUNNING', tokens: (r) => ['dataproc', 'clusters', 'stop', r.name, at(r)] },
            { label: 'Start', show: (r) => r.status === 'STOPPED', tokens: (r) => ['dataproc', 'clusters', 'start', r.name, at(r)] },
            { label: 'Delete', tokens: (r) => ['dataproc', 'clusters', 'delete', r.name, at(r)] },
          ] },
        { title: 'Jobs', rows: list(svc.dataproc_jobs), columns: [['id', 'Job ID'], ['cluster', 'Cluster'], ['type', 'Type'], ['state', 'State']] },
      ],
      forms: [{ title: 'Create cluster', fields: [{ name: 'name', label: 'Name', value: 'etl' }, { name: 'workers', label: 'Workers', value: '2' }],
        tokens: (v) => ['dataproc', 'clusters', 'create', v.name, `--region=${REGION}`, `--num-workers=${v.workers}`] }],
    }),
    bigtable: () => ({
      title: 'Bigtable',
      tables: [{ title: 'Clusters', rows: list(svc.bigtable).flatMap((i) => i.clusters.map((c) => ({ ...c, instance: i.name }))),
        columns: [['instance', 'Instance'], ['name', 'Cluster'], ['zone', 'Zone'], ['nodes', 'Nodes'], ['storage', 'Storage']],
        actions: [{ label: 'Add node', tokens: (r) => ['bigtable', 'clusters', 'update', r.name, `--instance=${r.instance}`, `--num-nodes=${r.nodes + 1}`] }] }],
      forms: [{ title: 'Create instance', fields: [{ name: 'id', label: 'Instance ID', value: 'metrics-db' }, { name: 'nodes', label: 'Nodes', value: '1' }],
        tokens: (v) => ['bigtable', 'instances', 'create', v.id, `--display-name=${v.id}`, `--cluster-config=id=${v.id}-c1,zone=${REGION}-b,nodes=${v.nodes}`] }],
    }),
    firestore: () => ({
      title: 'Firestore',
      tables: [
        { title: 'Databases', rows: list(svc.firestore), columns: [['name', 'Database'], ['locationId', 'Location'], ['type', 'Type'], ['deleteProtectionState', 'Delete protection']],
          actions: [
            { label: 'Protect', show: (r) => r.deleteProtectionState.endsWith('DISABLED'), tokens: (r) => ['firestore', 'databases', 'update', `--database=${r.name}`, '--delete-protection'] },
            { label: 'Unprotect', show: (r) => r.deleteProtectionState.endsWith('ENABLED'), tokens: (r) => ['firestore', 'databases', 'update', `--database=${r.name}`, '--no-delete-protection'] },
            { label: 'Delete', tokens: (r) => ['firestore', 'databases', 'delete', `--database=${r.name}`] },
          ] },
        { title: 'Composite indexes', rows: list(svc.firestore_indexes), columns: [['collectionGroup', 'Collection group'], ['fields', 'Fields'], ['state', 'State']] },
      ],
      forms: [{ title: 'Create database', fields: [{ name: 'name', label: 'Database ID', value: '(default)' }, { name: 'location', label: 'Location', options: ['nam5', 'eur3', 'us-central1'] }],
        tokens: (v) => ['firestore', 'databases', 'create', `--database=${v.name}`, `--location=${v.location}`] }],
    }),
    redis: () => ({
      title: 'Memorystore for Redis',
      tables: [{ title: 'Instances', rows: list(svc.redis), columns: [['name', 'Name'], ['tier', 'Tier'], ['memorySizeGb', 'Size (GB)'], ['host', 'Host'], ['state', 'State']],
        actions: [
          { label: 'Failover', show: (r) => r.tier === 'STANDARD', tokens: (r) => ['redis', 'instances', 'failover', r.name, at(r)] },
          { label: 'Delete', tokens: (r) => ['redis', 'instances', 'delete', r.name, at(r)] },
        ] }],
      forms: [{ title: 'Create instance', fields: [{ name: 'name', label: 'Name', value: 'cache-1' }, { name: 'tier', label: 'Tier', options: ['basic', 'standard'] }, { name: 'size', label: 'Size (GB)', value: '1' }],
        tokens: (v) => ['redis', 'instances', 'create', v.name, `--region=${REGION}`, `--tier=${v.tier}`, `--size=${v.size}`] }],
    }),
    appengine: () => ({
      title: 'App Engine',
      intro: 'Deploying needs application source, which this lab does not read.',
      tables: [{ title: 'Versions', rows: list(svc.app_versions).map((v) => ({ ...v, name: `${v.service}/${v.id}`, version: v.id })),
        columns: [['service', 'Service'], ['version', 'Version'], ['traffic', 'Traffic'], ['servingStatus', 'Status']],
        actions: [
          { label: 'Send all traffic', show: (r) => r.traffic !== 1, tokens: (r) => ['app', 'services', 'set-traffic', r.service, `--splits=${r.version}=1`] },
          { label: 'Stop', show: (r) => r.servingStatus === 'SERVING', tokens: (r) => ['app', 'versions', 'stop', r.version, `--service=${r.service}`] },
          { label: 'Start', show: (r) => r.servingStatus === 'STOPPED', tokens: (r) => ['app', 'versions', 'start', r.version, `--service=${r.service}`] },
        ] }],
    }),
    profiler: () => ({
      title: 'Cloud Profiler',
      intro: 'A recorded sample profile of the checkout service. Profiler has no gcloud commands.',
      tables: list(svc.profiles).map((p) => ({ title: `${p.service}: ${p.type} profile`, rows: p.functions,
        columns: [['name', 'Function'], ['self', 'Self %'], ['total', 'Total %']] })),
    }),
    autopilot: () => ({
      title: 'GKE Autopilot',
      intro: 'Google manages the nodes of an Autopilot cluster, so it has no node pools to size.',
      tables: [{ title: 'Autopilot clusters', rows: list(st.gke_clusters).filter((c) => c.mode === 'Autopilot'),
        columns: [['name', 'Name'], ['location', 'Region'], ['releaseChannel', 'Channel'], ['status', 'Status']] }],
      forms: [{ title: 'Create Autopilot cluster', fields: [{ name: 'name', label: 'Name', value: 'auto-1' }, { name: 'channel', label: 'Release channel', options: ['regular', 'rapid', 'stable'] }],
        tokens: (v) => ['container', 'clusters', 'create-auto', v.name, `--region=${REGION}`, `--release-channel=${v.channel}`] }],
    }),
    bqschema: () => {
      const tables = list(st.bigquery_datasets).flatMap((d) => list(d.tables).map((t) => ({
        ...t, name: `${d.dataset_id}.${t.name}`, schema: list(t.columns).map(([n, k]) => `${n}:${k}`),
        filter: t.require_partition_filter ? 'required' : '',
      })))
      return {
        title: 'BigQuery tables', binary: 'bq',
        intro: 'Schemas, partitioning and what a query would read. No rows are stored.',
        tables: [{ title: 'Tables', rows: tables, columns: [['name', 'Table'], ['schema', 'Schema'], ['partition_field', 'Partitioned by'], ['clustering', 'Clustered by'], ['filter', 'Partition filter']],
          actions: [
            { label: 'Require partition filter', show: (r) => r.partition_field && !r.require_partition_filter, tokens: (r) => ['update', '--require_partition_filter=true', r.name] },
            { label: 'Dry run SELECT *', tokens: (r) => ['query', '--use_legacy_sql=false', '--dry_run', `SELECT * FROM ${r.name}${r.require_partition_filter ? ` WHERE ${r.partition_field} = CURRENT_DATE()` : ''}`] },
          ] }],
        forms: [{ title: 'Create partitioned table', fields: [{ name: 'ref', label: 'dataset.table', value: 'analytics.orders' }, { name: 'schema', label: 'Schema', value: 'day:DATE,customer:STRING,total:NUMERIC' }, { name: 'part', label: 'Partition column', value: 'day' }],
          tokens: (v) => ['mk', '--table', `--time_partitioning_field=${v.part}`, v.ref, v.schema] }],
      }
    },
  }
  return pages[nav]?.() || null
}
