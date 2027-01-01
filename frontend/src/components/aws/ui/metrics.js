import { INSTANCE_TYPES } from '../lib/instanceTypes'

// CloudWatch figures worked out from the resources in this environment: nothing exists, no data;
// a stopped resource reads zero; history starts when the resource was made. The same resource
// always draws the same history.
const HOUR = 3600e3

function noise(seed, n) {
  let h = 2166136261
  const text = `${seed}:${n}`
  for (let i = 0; i < text.length; i += 1) h = Math.imul(h ^ text.charCodeAt(i), 16777619)
  return ((h >>> 0) % 1000) / 1000 - 0.5
}

export function metricSeries({ seed, level, variance = 0, since = 0, points = 168, now = Date.now(), recent = null }) {
  const end = Math.floor(now / HOUR)
  return Array.from({ length: points }, (_, i) => {
    const hour = end - (points - 1 - i)
    if (recent != null && i >= points - 3) return recent
    if (!level || (since && (hour + 1) * HOUR < since)) return 0
    const day = Math.sin(((hour % 24) / 24) * Math.PI * 2)
    return Math.max(0, level + noise(seed, hour) * (variance / 3) + day * (variance / 8))
  })
}

const startOf = (row) => Date.parse(row?.launchTime || row?.created || row?.createdAt || '') || 0
export const sinceOf = (rows) => (rows.length ? Math.min(...rows.map(startOf)) : 0)

const DOWN = ['stopped', 'stopping', 'terminated', 'shutting-down', 'deleting', 'deleted', 'failed']
export const isUp = (row) => !DOWN.includes(String(row?.state || row?.status || '').toLowerCase())

const inRegion = (rows, region) => (rows || []).filter((r) => r && (!r.region || r.region === region))

// The resources behind one namespace in this region.
export function resourcesFor(state, region, namespace) {
  const generic = state.genericResources || {}
  const rows = {
    'AWS/EC2': state.instances, CWAgent: state.instances,
    'AWS/RDS': generic.rds?.databases, 'AWS/Lambda': generic.lambda?.functions,
    'AWS/DynamoDB': generic.dynamodb?.tables, 'AWS/S3': state.s3Buckets,
    'AWS/ApplicationELB': state.loadBalancers,
  }[namespace]
  return inRegion(rows, namespace === 'AWS/S3' ? undefined : region)
}

// Per-resource level and spread; a count grows with the number of resources, a percentage does not.
const SHAPE = {
  CPUUtilization: [14, 20, 'average'], disk_used_percent: [46, 6, 'average'],
  NetworkIn: [50000, 40000], NetworkOut: [40000, 30000], DiskReadOps: [12, 20], StatusCheckFailed: [0, 0],
  DatabaseConnections: [12, 8], FreeableMemory: [780, 120, 'average'], ReadIOPS: [40, 30], WriteIOPS: [25, 20],
  ConsumedReadCapacityUnits: [30, 20], ConsumedWriteCapacityUnits: [18, 12], ThrottledRequests: [0, 0],
  RequestCount: [300, 200], TargetResponseTime: [0.2, 0.2, 'average'], HTTPCode_Target_5XX_Count: [0, 0],
  AllRequests: [8, 10], '4xxErrors': [0, 0], '5xxErrors': [0, 0],
}

function lambdaSeries(functions, metric, points, now) {
  const history = functions.flatMap((f) => f.invocationHistory || [])
  if (metric === 'Throttles') return Array(points).fill(0)
  const end = Math.floor(now / HOUR)
  return Array.from({ length: points }, (_, i) => {
    const hour = end - (points - 1 - i)
    const hits = history.filter((h) => Math.floor(Date.parse(h.at) / HOUR) === hour)
    if (metric === 'Errors') return hits.filter((h) => h.statusCode >= 400).length
    if (metric === 'Duration') return hits.length ? hits.reduce((s, h) => s + h.durationMs, 0) / hits.length : 0
    return hits.length
  })
}

// What MetricChart should draw for one metric: { values } or { level, variance, since }; empty means no data.
export function metricFor(state, region, namespace, metric, { points = 168, now = Date.now() } = {}) {
  const rows = resourcesFor(state, region, namespace)
  if (!rows.length) return {}
  if (namespace === 'AWS/Lambda') return { values: lambdaSeries(rows, metric, points, now) }
  const objects = rows.reduce((s, b) => s + (b.objects || []).length, 0)
  if (metric === 'BucketSizeBytes') return { current: rows.reduce((s, b) => s + (b.objects || []).reduce((t, o) => t + (o.size || 0), 0), 0) }
  if (metric === 'NumberOfObjects') return { current: objects }
  const up = rows.filter(isUp)
  const [each, variance, kind] = SHAPE[metric] || [10, 8]
  const count = metric === 'AllRequests' ? objects : up.length
  return { level: kind === 'average' ? (up.length ? each : 0) : each * count, variance, since: sinceOf(rows) }
}

const PRICE = Object.fromEntries(INSTANCE_TYPES.map((t) => [t.type, t.price]))

// Charges worked out from the running resources at list prices: per service for the month to date,
// and one figure per day of it.
export function costsFor(state, now = Date.now()) {
  const today = new Date(now)
  const monthStart = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1)
  const generic = state.genericResources || {}
  const lines = [
    ...(state.instances || []).filter(isUp).map((i) => ({ service: 'EC2', hourly: PRICE[i.type] ?? 0.05, since: startOf(i) })),
    ...(generic.rds?.databases || []).filter(isUp).map((d) => ({ service: 'RDS', hourly: 0.017, since: startOf(d) })),
    ...(state.loadBalancers || []).map((l) => ({ service: 'Load balancing', hourly: 0.0225, since: startOf(l) })),
    ...(state.s3Buckets || []).map((b) => ({
      service: 'S3', since: startOf(b),
      hourly: ((b.objects || []).reduce((s, o) => s + (o.size || 0), 0) / 1e9) * (0.023 / 730),
    })),
  ]
  const daily = []
  const totals = {}
  for (let day = monthStart; day <= now; day += 24 * HOUR) {
    let sum = 0
    for (const line of lines) {
      const hours = Math.max(0, Math.min(day + 24 * HOUR, now) - Math.max(day, line.since)) / HOUR
      sum += hours * line.hourly
      totals[line.service] = (totals[line.service] || 0) + hours * line.hourly
    }
    daily.push(sum)
  }
  const services = Object.entries(totals).map(([service, cost]) => ({ service, cost })).sort((a, b) => b.cost - a.cost)
  return { services, daily, total: services.reduce((s, c) => s + c.cost, 0) }
}
