import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Plus, Trash2 } from 'lucide-react'
import { ACCOUNT, useAwsStore } from '../../store/awsStore'
import { arn } from '../../lib/ids'
import { Badge, Breadcrumb, Button, ConfirmDialog, DataTable, EmptyState, IDCopy, Modal, SectionLabel, Tabs } from '../../ui/primitives'
import MetricChart from '../../ui/MetricChart'
import { costsFor, isUp, sinceOf } from '../../ui/metrics'
import { BASE } from '../../layout/serviceNav'
import { getResourceConfig, SERVICE_CONFIGS } from './serviceConfigs'
import { GENERIC_COMMANDS } from '../../terminal/awscli'
import RecordSets from './RecordSets'
import { pressable } from '../../../../utils/a11y'

function statusToBadge(status) {
  const s = String(status || '').toLowerCase()
  if (['active', 'available', 'enabled', 'issued', 'healthy', 'ok', 'deployed', 'running', 'create_complete'].includes(s)) return 'running'
  // Preserve transient states so they map to their own pulsing badge classes.
  if (['creating', 'backing-up', 'rebooting', 'modifying'].includes(s)) return s
  if (['deleting', 'delete_in_progress'].includes(s)) return 'deleting'
  if (['create_in_progress', 'update_in_progress'].includes(s)) return 'in-progress'
  if (['updating', 'pending', 'in-progress'].includes(s)) return 'pending'
  if (['disabled', 'stopped', 'inactive'].includes(s)) return 'stopped'
  if (['failed', 'error', 'alarm', 'delete_failed', 'create_failed'].includes(s)) return 'failed'
  return 'available'
}

// A row is mid-lifecycle (create walk, delete, or a reboot/modify action) when
// the durable tick has scheduled a pending transition on it.
function isTransientRow(row) {
  return !!(row && (row.pendingTransition || row.stateTransitionAt))
}

const CHART_COLORS = ['#0073bb', '#1d8102', '#d13212', '#ff9900', '#8b5cf6', '#9d5025']

// Resolve the per-service Monitoring/Home charts. Uses cfg.metrics when the
// service declares them (so e.g. a DynamoDB table never shows Latency(ms)),
// otherwise falls back to sensible request/error/cost defaults.
// Charts report the resources they are about: none running, no data or zero.
function resolveMetrics(cfg, prefix, rows) {
  const up = rows.filter(isUp)
  const since = sinceOf(rows)
  const level = (base) => (!rows.length ? null : up.length ? base : 0)
  return rawMetrics(cfg, prefix).map((m) => ({ ...m, level: level(m.base), variance: up.length ? m.variance : 0, since }))
}

function rawMetrics(cfg, prefix) {
  if (cfg?.metrics?.length) {
    return cfg.metrics.map((m, i) => ({
      title: prefix ? `${prefix} · ${m.title}` : m.title,
      unit: m.unit ?? '',
      color: m.color || CHART_COLORS[i % CHART_COLORS.length],
      base: m.base ?? 60,
      variance: m.variance ?? 40,
    }))
  }
  return [
    { title: prefix ? `${prefix} · Requests` : 'Requests', unit: '', color: '#0073bb', base: 120, variance: 400 },
    { title: prefix ? `${prefix} · Errors` : 'Errors', unit: '', color: '#d13212', base: 0, variance: 8 },
    { title: prefix ? `${prefix} · Estimated cost (USD)` : 'Estimated cost (USD)', unit: '', color: '#1d8102', base: 4, variance: 22 },
  ]
}

// Render a typed create-form control from a field config.
function FieldControl({ field, value, onChange }) {
  const input = field.input || 'text'
  if (input === 'select') {
    return (
      <select aria-label={field.label || field.name} className="aws-select" value={value ?? ''} onChange={(e) => onChange(e.target.value)}>
        {(field.options || []).map((opt) => {
          const val = typeof opt === 'object' ? opt.value : opt
          const label = typeof opt === 'object' ? opt.label : opt
          return <option key={val} value={val}>{label}</option>
        })}
      </select>
    )
  }
  if (input === 'number') {
    return (
      <input aria-label={field.label || field.name}
        className="aws-input"
        type="number"
        value={value ?? ''}
        min={field.min}
        max={field.max}
        onChange={(e) => onChange(e.target.value === '' ? '' : Number(e.target.value))}
      />
    )
  }
  if (input === 'toggle') {
    return (
      <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', height: 34 }}>
        <input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
        <span style={{ fontSize: 13 }}>{value ? 'Enabled' : 'Disabled'}</span>
      </label>
    )
  }
  if (input === 'radio-cards') {
    return (
      <div style={{ display: 'grid', gridTemplateColumns: `repeat(auto-fit, minmax(140px, 1fr))`, gap: 8 }}>
        {(field.options || []).map((opt) => {
          const val = typeof opt === 'object' ? opt.value : opt
          const label = typeof opt === 'object' ? opt.label : opt
          const selected = value === val
          return (
            <button
              type="button"
              key={val}
              onClick={() => onChange(val)}
              style={{
                textAlign: 'left', padding: '10px 12px', borderRadius: 'var(--aws-radius-md)', cursor: 'pointer',
                border: `2px solid ${selected ? 'var(--aws-text-link)' : 'var(--aws-border)'}`,
                background: selected ? 'var(--aws-info-bg, var(--aws-page-bg))' : 'var(--aws-content-bg)',
                display: 'flex', alignItems: 'center', gap: 8,
              }}
            >
              <span style={{
                width: 14, height: 14, borderRadius: '50%', flexShrink: 0,
                border: `2px solid ${selected ? 'var(--aws-text-link)' : 'var(--aws-text-muted)'}`,
                background: selected ? 'var(--aws-text-link)' : 'transparent',
                boxShadow: selected ? 'inset 0 0 0 2px var(--aws-content-bg)' : 'none',
              }} />
              <span style={{ fontSize: 13, fontWeight: selected ? 600 : 400 }}>{label}</span>
            </button>
          )
        })}
      </div>
    )
  }
  return <input aria-label={field.label || field.name} className="aws-input" value={value ?? ''} onChange={(e) => onChange(e.target.value)} />
}

// Multi-step-feeling create wizard: the name/identifier lives in its own card,
// then the remaining typed fields are grouped into aws-card sections by
// field.group so it reads like a real AWS create flow instead of a text-box list.
function CreateResourceModal({ cfg, resource, region, name, setName, draft, setDraft, validationError, onClose, onSubmit }) {
  const fields = editableFields(cfg)
  // Group order preserves first-seen order of field.group.
  const groups = []
  const byGroup = {}
  fields.forEach((f) => {
    const g = f.group || 'Service configuration'
    if (!byGroup[g]) { byGroup[g] = []; groups.push(g) }
    byGroup[g].push(f)
  })
  const setField = (key, value) => setDraft((d) => ({ ...d, [key]: value }))
  return (
    <Modal
      title={cfg.createLabel}
      width={720}
      onClose={onClose}
      footer={(
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!name || !!validationError} onClick={onSubmit}>{cfg.createLabel}</Button>
        </>
      )}
    >
      <div className="aws-card" style={{ marginBottom: 12 }}>
        <SectionLabel>Basic configuration</SectionLabel>
        <label className="aws-label" style={{ marginTop: 10 }}>{cfg.idLabel || 'Name'}</label>
        <input aria-label={`my-${resource.replace(/s$/, '')}`} className={`aws-input ${validationError ? 'aws-invalid' : ''}`} value={name} onChange={(e) => setName(e.target.value)} placeholder={`my-${resource.replace(/s$/, '')}`} autoFocus />
        {validationError && <div className="aws-field-error">{validationError}</div>}
        <div className="aws-hint">The resource will be created in {region} and persisted locally.</div>
      </div>
      {groups.map((g) => (
        <div className="aws-card" style={{ marginBottom: 12 }} key={g}>
          <SectionLabel>{g}</SectionLabel>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 14, marginTop: 10 }}>
            {byGroup[g].map((f) => (
              <div key={f.key} style={f.input === 'radio-cards' ? { gridColumn: '1 / -1' } : undefined}>
                <label className="aws-label">{f.label}{f.required ? ' *' : ''}</label>
                <FieldControl field={f} value={draft[f.key]} onChange={(v) => setField(f.key, v)} />
                {f.suffix && <div className="aws-hint">Measured in{f.suffix}.</div>}
              </div>
            ))}
          </div>
        </div>
      ))}
      {fields.length === 0 && (
        <div className="aws-card"><div className="aws-hint">This resource type uses the AWS defaults for its initial configuration.</div></div>
      )}
    </Modal>
  )
}

function fieldValue(row, field) {
  const value = row[field.key]
  if (value === undefined || value === null || value === '') return '—'
  if (field.badge) return <Badge state={statusToBadge(value)}>{value}</Badge>
  return `${field.prefix || ''}${value}${field.suffix || ''}`
}

function resourceArn(serviceKey, resourceKey, row, region, cfg) {
  if (cfg.arnService === 'cloudfront' || cfg.arnService === 'route53') {
    return `arn:aws:${cfg.arnService}::${ACCOUNT}:${cfg.arnResource(row)}`
  }
  return arn(cfg.arnService || serviceKey, region, ACCOUNT, cfg.arnResource ? cfg.arnResource(row) : `${resourceKey}/${row.name}`)
}

function PageHeader({ title, action }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
      <h1>{title}</h1>
      {action}
    </div>
  )
}

// Editable fields = everything that isn't the name/status/badge column and
// isn't a purely-derived display field. A field with an explicit `input` is
// always editable; a field without one is editable only if it has a default we
// can seed (keeps display-only counters like "items"/"running" out of the form).
function editableFields(cfg) {
  return cfg.fields.filter((f) => {
    if (f.key === 'name' || f.key === 'status' || f.badge) return false
    if (f.input) return f.input !== 'display'
    return false
  })
}

function createDraftFromConfig(cfg) {
  const draft = {}
  editableFields(cfg).forEach((f) => {
    draft[f.key] = cfg.defaults?.[f.key] ?? (f.input === 'number' ? (f.min ?? 0) : f.input === 'toggle' ? false : '')
  })
  return draft
}

function coerceDraftValue(value, original) {
  if (typeof original === 'number') {
    const n = Number(value)
    return Number.isFinite(n) ? n : original
  }
  if (typeof original === 'boolean') return !!value
  return value
}

export function GenericServiceHome() {
  const { service } = useParams()
  const navigate = useNavigate()
  const region = useAwsStore((s) => s.region)
  const resources = useAwsStore((s) => s.genericResources?.[service] || {})
  const cfg = SERVICE_CONFIGS[service]

  if (!cfg) {
    return <div className="aws-page"><EmptyState title="Service not found" action={<Button onClick={() => navigate(`${BASE}/console/home`)}>Back to console home</Button>} /></div>
  }

  const cards = Object.entries(cfg.resources).map(([resourceKey, rcfg]) => {
    const rows = (resources[resourceKey] || []).filter((r) => !r.region || r.region === region)
    return { resourceKey, cfg: rcfg, count: rows.length }
  })

  return (
    <div>
      <Breadcrumb items={[{ label: 'AWS', onClick: () => navigate(`${BASE}/console/home`) }, { label: cfg.title }]} />
      <div className="aws-page" style={{ paddingTop: 0 }}>
        <PageHeader title={cfg.title.endsWith('Dashboard') ? cfg.title : `${cfg.title} Dashboard`} action={<Button variant="primary" icon={Plus} onClick={() => navigate(`${BASE}/${service}/${cfg.primary}`)}>{cfg.resources[cfg.primary]?.createLabel || 'Create resource'}</Button>} />
        <div className="aws-card" style={{ marginBottom: 16 }}>
          <SectionLabel>{cfg.title} resources · {region}</SectionLabel>
          <div className="aws-summary-grid" style={{ marginTop: 8 }}>
            {cards.map((c) => (
              <div key={c.resourceKey} className="aws-kv" style={{ cursor: 'pointer' }} {...pressable(() => navigate(`${BASE}/${service}/${c.resourceKey}`))}>
                <span className="v" style={{ fontSize: 24, fontWeight: 700, color: 'var(--aws-text-link)' }}>{c.count}</span>
                <span className="k">{c.cfg.label}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="aws-card" style={{ marginBottom: 12 }}>
          <SectionLabel>Key metrics</SectionLabel>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: 12 }}>
          {resolveMetrics(cfg.resources[cfg.primary], '', (resources[cfg.primary] || []).filter((r) => !r.region || r.region === region)).map((m) => (
            <MetricChart key={m.title} title={m.title} unit={m.unit} color={m.color} level={m.level} variance={m.variance} since={m.since} />
          ))}
        </div>
      </div>
    </div>
  )
}

export function GenericResourceList() {
  const { service, resource } = useParams()
  const navigate = useNavigate()
  const region = useAwsStore((s) => s.region)
  const rows = (useAwsStore((s) => s.genericResources?.[service]?.[resource]) || []).filter((r) => !r.region || r.region === region)
  const createGenericResource = useAwsStore((s) => s.createGenericResource)
  const deleteGenericResource = useAwsStore((s) => s.deleteGenericResource)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const serviceCfg = SERVICE_CONFIGS[service]
  const cfg = getResourceConfig(service, resource)
  const [selected, setSelected] = useState([])
  const [creating, setCreating] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [name, setName] = useState('')
  const [draft, setDraft] = useState({})
  const [filter, setFilter] = useState('')

  const visible = useMemo(() => {
    if (!filter) return rows
    const q = filter.toLowerCase()
    return rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q))
  }, [rows, filter])

  if (!serviceCfg || !cfg) {
    return <div className="aws-page"><EmptyState title="Resource page not found" action={<Button onClick={() => navigate(`${BASE}/console/home`)}>Back to console home</Button>} /></div>
  }

  const columns = [
    { key: 'name', label: cfg.idLabel || 'Name', render: (r) => <a {...pressable(() => navigate(`${BASE}/${service}/${resource}/${r.id}`))}>{r.name}</a> },
    { key: 'id', label: 'Resource ID', render: (r) => <IDCopy value={r.id} /> },
    ...cfg.fields.filter((f) => f.key !== 'name').map((f) => ({ key: f.key, label: f.label, render: (r) => fieldValue(r, f) })),
    { key: 'arn', label: 'ARN', sortable: false, render: (r) => <IDCopy value={resourceArn(service, resource, r, region, cfg)} /> },
  ]

  const validationError = !name
    ? ''
    : rows.some((r) => r.name === name)
      ? `${cfg.idLabel || 'Name'} already exists in ${region}.`
      : !/^[A-Za-z0-9._:/+=,@ -]{1,128}$/.test(name)
        ? 'Use 1-128 valid AWS identifier characters.'
        // Honor the config-declared validator so form-level errors surface
        // inline before the (also-guarded) store call runs.
        : (cfg.validate ? cfg.validate(name, { ...cfg.defaults, ...draft }, rows) || '' : '')

  const openCreate = () => {
    setName('')
    setDraft(createDraftFromConfig(cfg))
    setCreating(true)
  }

  const submitCreate = () => {
    const resolved = Object.fromEntries(
      Object.entries(draft).map(([key, value]) => [key, coerceDraftValue(value, cfg.defaults?.[key])])
    )
    // Merge config-declared derived values (e.g. RDS endpoint) on submit.
    const derived = cfg.derive ? cfg.derive(name, { ...cfg.defaults, ...resolved }) : {}
    const created = createGenericResource(service, resource, { name, ...cfg.defaults, ...resolved, ...derived })
    // Creates can now fail (validate/guard) and return { ok:false, error } — the
    // store already pushed the error flash, so just keep the modal open.
    if (!created || created.ok === false) return
    pushFlash('success', `${cfg.label.replace(/s$/, '')} ${created.name} created`)
    setCreating(false)
    setName('')
    setDraft({})
    navigate(`${BASE}/${service}/${resource}/${created.id}`)
  }

  return (
    <div>
      <Breadcrumb items={[{ label: serviceCfg.title, onClick: () => navigate(`${BASE}/${service}/home`) }, { label: cfg.label }]} />
      <div className="aws-page" style={{ paddingTop: 0 }}>
        <PageHeader
          title={`${cfg.label} (${visible.length})`}
          action={(
            <div style={{ display: 'flex', gap: 8 }}>
              <Button disabled={!selected.length} icon={Trash2} onClick={() => {
                setDeleteTarget({ ids: selected, label: `${selected.length} ${cfg.label.toLowerCase()}`, confirmText: String(selected.length) })
              }}>Delete</Button>
              <Button variant="primary" icon={Plus} onClick={openCreate}>{cfg.createLabel}</Button>
            </div>
          )}
        />
        <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
          <input aria-label={`Search ${cfg.label.toLowerCase()}`} className="aws-input" style={{ maxWidth: 420 }} value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={`Search ${cfg.label.toLowerCase()}`} />
          <Button onClick={() => setFilter('')}>Clear filters</Button>
        </div>
        <DataTable
          columns={columns}
          rows={visible}
          getRowKey={(r) => r.id}
          selectable
          selected={selected}
          onSelect={setSelected}
          onRowClick={(r) => navigate(`${BASE}/${service}/${resource}/${r.id}`)}
          rowActions={(r) => [
            { label: 'View details', onClick: () => navigate(`${BASE}/${service}/${resource}/${r.id}`) },
            { label: 'Copy resource ID', onClick: () => navigator.clipboard?.writeText(r.id) },
            { label: 'Delete', danger: true, onClick: () => setDeleteTarget({ ids: [r.id], label: r.name, confirmText: r.name }) },
          ]}
          tableId={`${service}:${resource}`}
          emptyTitle={`No ${cfg.label.toLowerCase()} in this Region`}
          emptyBody={`Use ${cfg.createLabel} to add one.`}
        />
      </div>
      {creating && (
        <CreateResourceModal
          cfg={cfg}
          resource={resource}
          region={region}
          name={name}
          setName={setName}
          draft={draft}
          setDraft={setDraft}
          validationError={validationError}
          onClose={() => setCreating(false)}
          onSubmit={submitCreate}
        />
      )}
      {deleteTarget && (
        <ConfirmDialog
          title={`Delete ${deleteTarget.label}?`}
          body={`This permanently removes ${deleteTarget.label} from the local ${serviceCfg.title} environment in ${region}. This action cannot be undone.`}
          confirmLabel="Delete"
          confirmText={deleteTarget.confirmText}
          onCancel={() => setDeleteTarget(null)}
          onConfirm={() => {
            deleteTarget.ids.forEach((id) => deleteGenericResource(service, resource, id))
            pushFlash('success', `Deleted ${deleteTarget.label}`)
            setSelected([])
            setDeleteTarget(null)
          }}
        />
      )}
    </div>
  )
}

export function GenericResourceDetail() {
  const { service, resource, id } = useParams()
  const navigate = useNavigate()
  const region = useAwsStore((s) => s.region)
  const rows = useAwsStore((s) => s.genericResources?.[service]?.[resource] || [])
  const deleteGenericResource = useAwsStore((s) => s.deleteGenericResource)
  const updateGenericResource = useAwsStore((s) => s.updateGenericResource)
  const transitionGenericResource = useAwsStore((s) => s.transitionGenericResource)
  const publishSnsTopic = useAwsStore((s) => s.publishSnsTopic)
  const sendSqsMessage = useAwsStore((s) => s.sendSqsMessage)
  const receiveSqsMessage = useAwsStore((s) => s.receiveSqsMessage)
  const purgeSqsQueue = useAwsStore((s) => s.purgeSqsQueue)
  const getSecretValue = useAwsStore((s) => s.getSecretValue)
  const rotateSecret = useAwsStore((s) => s.rotateSecret)
  const scaleEksResource = useAwsStore((s) => s.scaleEksResource)
  const scaleEcsService = useAwsStore((s) => s.scaleEcsService)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const serviceCfg = SERVICE_CONFIGS[service]
  const cfg = getResourceConfig(service, resource)
  const row = rows.find((r) => r.id === id)
  const [tab, setTab] = useState('overview')
  const [rawOpen, setRawOpen] = useState(false)
  const [secretReveal, setSecretReveal] = useState(null)

  if (!serviceCfg || !cfg || !row) {
    return <div className="aws-page"><EmptyState title="Resource not found" action={<Button onClick={() => navigate(`${BASE}/${service}/home`)}>Back to service</Button>} /></div>
  }

  const rowStatus = row.status || 'Active'
  const normalizedStatus = String(rowStatus).toLowerCase()
  // While the row is mid-transition (create walk / deleting / reboot / modify)
  // its action buttons are locked, mirroring the real console.
  const transient = isTransientRow(row)
  const kind = `${service}/${resource}`
  // Only these resource types have a modelled on/off state.
  const toggle = {
    'rds/databases': { off: 'Stop', on: 'Start' },
    'eventbridge/rules': { off: 'Disable', on: 'Enable', offStatus: 'Disabled', onStatus: 'Active' },
    'kms/keys': { off: 'Disable', on: 'Enable', offStatus: 'Disabled', onStatus: 'Enabled' },
    'cloudfront/distributions': { off: 'Disable', on: 'Enable', offStatus: 'Disabled', onStatus: 'Deployed' },
  }[kind]
  const canPause = !['disabled', 'stopped', 'inactive'].includes(normalizedStatus)
  const toggleStatus = () => {
    if (kind === 'rds/databases') {
      const res = transitionGenericResource(service, resource, row.id, canPause ? 'stop' : 'start')
      if (res?.ok === false) pushFlash('error', res.error)
      else pushFlash('info', `${canPause ? 'Stopping' : 'Starting'} ${row.name}`)
      return
    }
    updateGenericResource(service, resource, row.id, { status: canPause ? toggle.offStatus : toggle.onStatus, lastModified: new Date().toISOString() })
    pushFlash('success', `${row.name} ${canPause ? 'disabled' : 'enabled'}`)
  }

  const primary = {
    'rds/databases': ['Reboot', () => {
      transitionGenericResource(service, resource, row.id, 'reboot', undefined, { mirror: false })
      useAwsStore.getState()._syncAction('reboot_rds', { id: row.id, name: row.name })
      pushFlash('info', `Rebooting ${row.name}`)
    }],
    'sns/topics': ['Publish', () => {
      const res = publishSnsTopic(row.id)
      if (res?.ok === false) pushFlash('error', res.error)
      else pushFlash('success', `Published message to ${row.name}`)
    }],
    'sqs/queues': ['Send message', () => {
      const res = sendSqsMessage(row.id)
      if (res?.ok === false) pushFlash('error', res.error)
      else pushFlash('success', `Sent message to ${row.name}`)
    }],
    'secretsmanager/secrets': ['Retrieve secret value', () => {
      const res = getSecretValue(row.id)
      if (res?.ok === false) { pushFlash('error', res.error); return }
      setSecretReveal(res.value)
      pushFlash('success', `Retrieved secret ${row.name}`)
    }],
  }[kind]

  // Only things this console really recorded; no invented history.
  const activity = [
    ['created', 'Create resource'], ['lastModified', 'Update resource'], ['lastPublish', 'Publish message'],
    ['lastSend', 'Send message'], ['lastReceive', 'Receive messages'], ['lastPurge', 'Purge queue'],
    ['lastAccessed', 'Get secret value'],
  ].filter(([key]) => row[key]).map(([key, event]) => ({ time: new Date(row[key]).toLocaleString(), event, at: new Date(row[key]).getTime() }))
    .sort((x, y) => y.at - x.at)

  const cli = GENERIC_COMMANDS[service]?.[resource]
  const cliService = { states: 'stepfunctions', eventbridge: 'events' }[service] || service

  const onDelete = () => {
    const res = deleteGenericResource(service, resource, row.id)
    if (res && res.ok === false) return
    pushFlash('success', cfg.lifecycle?.deleteState ? `Deleting ${row.name}` : `Deleted ${row.name}`)
    navigate(`${BASE}/${service}/${resource}`)
  }

  return (
    <div>
      <Breadcrumb items={[{ label: serviceCfg.title, onClick: () => navigate(`${BASE}/${service}/home`) }, { label: cfg.label, onClick: () => navigate(`${BASE}/${service}/${resource}`) }, { label: row.name }]} />
      <div className="aws-page" style={{ paddingTop: 0 }}>
        <PageHeader
          title={row.name}
          action={(
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {primary && <Button disabled={transient} onClick={primary[1]}>{primary[0]}</Button>}
              {service === 'eks' && (resource === 'clusters' || resource === 'node-groups') && (
                <>
                  <Button disabled={transient} onClick={() => {
                    const cur = resource === 'clusters' ? (row.nodes || 0) : (row.desired || 0)
                    const patch = resource === 'clusters' ? { nodes: cur + 1 } : { desired: cur + 1 }
                    const res = scaleEksResource(row.id, patch)
                    if (res?.ok === false) pushFlash('error', res.error)
                    else pushFlash('success', `Scaled ${row.name} up`)
                  }}>+ Scale</Button>
                  <Button disabled={transient} onClick={() => {
                    const cur = resource === 'clusters' ? (row.nodes || 0) : (row.desired || 0)
                    const next = Math.max(0, cur - 1)
                    const patch = resource === 'clusters' ? { nodes: next } : { desired: next }
                    const res = scaleEksResource(row.id, patch)
                    if (res?.ok === false) pushFlash('error', res.error)
                    else pushFlash('success', `Scaled ${row.name} down`)
                  }}>− Scale</Button>
                </>
              )}
              {service === 'ecs' && resource === 'services' && (
                <>
                  <Button disabled={transient} onClick={() => {
                    const res = scaleEcsService(row.id, (row.desired || 0) + 1)
                    if (res?.ok === false) pushFlash('error', res.error)
                    else pushFlash('success', `Desired → ${(row.desired || 0) + 1}`)
                  }}>+ Desired</Button>
                  <Button disabled={transient} onClick={() => {
                    const next = Math.max(0, (row.desired || 0) - 1)
                    const res = scaleEcsService(row.id, next)
                    if (res?.ok === false) pushFlash('error', res.error)
                    else pushFlash('success', `Desired → ${next}`)
                  }}>− Desired</Button>
                </>
              )}
              {service === 'sqs' && resource === 'queues' && (
                <>
                  <Button disabled={transient} onClick={() => {
                    const res = receiveSqsMessage(row.id)
                    if (res?.ok === false) pushFlash('error', res.error)
                    else pushFlash('success', res.count ? `Received message from ${row.name}` : `No messages in ${row.name}`)
                  }}>Receive</Button>
                  <Button disabled={transient} onClick={() => {
                    const res = purgeSqsQueue(row.id)
                    if (res?.ok === false) pushFlash('error', res.error)
                    else pushFlash('success', `Purged ${row.name}`)
                  }}>Purge</Button>
                </>
              )}
              {service === 'secretsmanager' && resource === 'secrets' && (
                <Button disabled={transient} onClick={() => {
                  const res = rotateSecret(row.id)
                  if (res?.ok === false) pushFlash('error', res.error)
                  else { setSecretReveal(res.value); pushFlash('success', `Rotated ${row.name}`) }
                }}>Rotate secret</Button>
              )}
              {toggle && <Button disabled={transient} onClick={toggleStatus}>{canPause ? toggle.off : toggle.on}</Button>}
              <Button variant="danger" disabled={transient} onClick={onDelete}>Delete</Button>
            </div>
          )}
        />
        {transient && (
          <div className="aws-flash aws-flash-info" style={{ marginBottom: 12 }}>
            <span className="aws-spinner" style={{ width: 14, height: 14 }} />
            <div style={{ flex: 1 }}>{row.name} is {rowStatus.toLowerCase?.() || rowStatus}. Actions are unavailable until the operation completes.</div>
          </div>
        )}
        {secretReveal != null && (
          <div className="aws-flash aws-flash-success" style={{ marginBottom: 12 }}>
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 600, marginBottom: 4 }}>Secret value</div>
              <code style={{ fontSize: 12 }}>{secretReveal}</code>
            </div>
            <Button onClick={() => setSecretReveal(null)}>Hide</Button>
          </div>
        )}
        {kind === 'route53/hosted-zones' && <RecordSets zone={row} />}
        {!primary && kind !== 'route53/hosted-zones' && (
          <div className="aws-hint" data-testid="aws-run-not-simulated" style={{ marginBottom: 12 }}>
            Running or testing this resource is not simulated. Its settings, tags and deletion are.
          </div>
        )}
        <div className="aws-card" style={{ marginBottom: 16 }}>
          <div className="aws-summary-grid">
            <div className="aws-kv"><span className="k">Resource ID</span><span className="v"><IDCopy value={row.id} /></span></div>
            <div className="aws-kv"><span className="k">ARN</span><span className="v"><IDCopy value={resourceArn(service, resource, row, region, cfg)} /></span></div>
            <div className="aws-kv"><span className="k">Region</span><span className="v">{row.region || region}</span></div>
            <div className="aws-kv"><span className="k">Status</span><span className="v"><Badge state={statusToBadge(row.status)}>{row.status || 'Active'}</Badge></span></div>
          </div>
        </div>
        <Tabs tabs={[{ key: 'overview', label: 'Overview' }, { key: 'configuration', label: 'Configuration' }, { key: 'monitoring', label: 'Monitoring' }, { key: 'activity', label: 'Activity' }, { key: 'integrations', label: 'Integrations' }, { key: 'tags', label: 'Tags' }]} active={tab} onChange={setTab} />
        <div style={{ marginTop: 16 }}>
          {tab === 'overview' && (
            <div className="aws-card">
              {cfg.fields.map((f) => (
                <div className="aws-kv" style={{ marginBottom: 10 }} key={f.key}>
                  <span className="k">{f.label}</span>
                  <span className="v">{fieldValue(row, f)}</span>
                </div>
              ))}
            </div>
          )}
          {tab === 'configuration' && (
            <div style={{ display: 'grid', gap: 12 }}>
              <div className="aws-card">
                <SectionLabel>Configuration</SectionLabel>
                <div className="aws-summary-grid" style={{ marginTop: 8 }}>
                  {cfg.fields.map((f) => (
                    <div className="aws-kv" key={f.key}>
                      <span className="k">{f.label}</span>
                      <span className="v">{fieldValue(row, f)}</span>
                    </div>
                  ))}
                  <div className="aws-kv"><span className="k">Created</span><span className="v">{row.created ? new Date(row.created).toLocaleString() : '—'}</span></div>
                  {row.lastModified && <div className="aws-kv"><span className="k">Last modified</span><span className="v">{new Date(row.lastModified).toLocaleString()}</span></div>}
                </div>
              </div>
              <div className="aws-card">
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <SectionLabel>Raw JSON</SectionLabel>
                  <Button onClick={() => setRawOpen((o) => !o)}>{rawOpen ? 'Hide' : 'Show'} raw JSON</Button>
                </div>
                {rawOpen && (
                  <pre className="aws-mono" style={{ background: 'var(--aws-page-bg)', padding: 12, overflowX: 'auto', borderRadius: 4, marginTop: 8 }}>{JSON.stringify(row, null, 2)}</pre>
                )}
              </div>
            </div>
          )}
          {tab === 'activity' && (
            <div className="aws-card">
              <SectionLabel>Recorded activity</SectionLabel>
              <DataTable
                columns={[{ key: 'time', label: 'Time' }, { key: 'event', label: 'Event' }]}
                rows={activity}
                getRowKey={(r) => `${r.time}:${r.event}`}
                tableId={`${service}:${resource}:${row.id}:activity`}
                emptyTitle="No recorded activity"
              />
            </div>
          )}
          {tab === 'integrations' && (
            <div className="aws-card">
              <SectionLabel>CLI</SectionLabel>
              {cli ? (
                <pre className="aws-mono" style={{ background: 'var(--aws-page-bg)', padding: 12, overflowX: 'auto', borderRadius: 4, margin: 0 }}>
                  {[...new Set([`aws ${cliService} ${cli.list}`, `aws ${cliService} ${cli.describe} --${cli.nameFlag} ${row.name}`, `aws ${cliService} ${cli.delete} --${cli.nameFlag} ${row.name}`])].join('\n')}
                </pre>
              ) : (
                <div className="aws-hint" style={{ marginTop: 8 }}>CLI commands for this resource type are not simulated.</div>
              )}
              <div className="aws-hint" style={{ marginTop: 8 }}>Integrations with other services are not simulated.</div>
            </div>
          )}
          {tab === 'monitoring' && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: 12 }}>
              {resolveMetrics(cfg, row.name, [row]).map((m) => (
                <MetricChart key={m.title} title={m.title} unit={m.unit} color={m.color} level={m.level} variance={m.variance} since={m.since} />
              ))}
            </div>
          )}
          {tab === 'tags' && (
            <div className="aws-card">
              <DataTable
                columns={[{ key: 'key', label: 'Key' }, { key: 'value', label: 'Value' }]}
                rows={Object.entries(row.tags || {}).map(([key, value]) => ({ key, value }))}
                getRowKey={(r) => r.key}
                emptyTitle="No tags"
              />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export function BillingDashboard() {
  const store = useAwsStore()
  const { services: costs, daily, total } = costsFor(store)
  const today = new Date()
  const days = new Date(today.getFullYear(), today.getMonth() + 1, 0).getDate()
  const forecast = (total / Math.max(1, today.getDate())) * days
  return (
    <div className="aws-page">
      <PageHeader title="Billing and Cost Management" />
      <div className="aws-hint" style={{ marginBottom: 12 }}>Worked out from the resources running in this environment, at approximate list prices.</div>
      <div className="aws-card" style={{ marginBottom: 16 }}>
        <SectionLabel>Month-to-date costs</SectionLabel>
        <div style={{ fontSize: 32, fontWeight: 700 }}>${total.toFixed(2)}</div>
        <div className="aws-hint">Forecasted month-end spend: ${forecast.toFixed(2)}</div>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: 12 }}>
        <MetricChart title="Daily cost" unit="$" color="#0073bb" values={daily} from="start of month" />
        <div className="aws-card">
          <SectionLabel>Service breakdown</SectionLabel>
          {costs.map((c) => (
            <div key={c.service} style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 10 }}>
              <span style={{ width: 100 }}>{c.service}</span>
              <div style={{ flex: 1, height: 8, background: 'var(--aws-page-bg)', borderRadius: 4 }}>
                <div style={{ width: `${total ? (c.cost / total) * 100 : 0}%`, height: '100%', background: 'var(--aws-orange)', borderRadius: 4 }} />
              </div>
              <strong>${c.cost.toFixed(2)}</strong>
            </div>
          ))}
        </div>
        <div className="aws-card">
          <SectionLabel>Free Tier usage</SectionLabel>
          {[
            ['EC2 instance hours', Math.round((store.instances || []).filter(isUp).reduce((sum, i) => sum + Math.max(0, today.getTime() - Math.max(Date.parse(i.launchTime) || 0, new Date(today.getFullYear(), today.getMonth(), 1).getTime())) / 3600e3, 0)), 750],
            ['S3 storage GB', Number(((store.s3Buckets || []).reduce((sum, b) => sum + (b.objects || []).reduce((t, o) => t + (o.size || 0), 0), 0) / 1e9).toFixed(3)), 5],
            ['Lambda requests (millions)', (store.genericResources?.lambda?.functions || []).reduce((sum, f) => sum + (f.invocations_24h || 0), 0) / 1e6, 1],
          ].map(([label, used, limit]) => (
            <div key={label} style={{ marginTop: 10 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}><span>{label}</span><span>{used}/{limit}</span></div>
              <div style={{ height: 8, background: 'var(--aws-page-bg)', borderRadius: 4 }}>
                <div style={{ width: `${Math.min(100, (used / limit) * 100)}%`, height: '100%', background: used / limit > 0.9 ? 'var(--aws-error)' : used / limit > 0.75 ? 'var(--aws-warning)' : 'var(--aws-success)', borderRadius: 4 }} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
