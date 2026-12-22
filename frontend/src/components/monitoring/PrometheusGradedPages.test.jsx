// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/monitoring', () => ({
  monitoringApi: {
    action: vi.fn(async () => ({ ok: true, message: 'done' })),
    query: vi.fn(async () => ({ result: { status: 'success', data: { resultType: 'vector', result: [
      { metric: { __name__: 'up', job: 'api', instance: 'api-1:8080' }, value: [1, '1'] },
      { metric: { __name__: 'up', job: 'api', instance: 'api-2:8080' }, value: [1, '0'] }] } } })),
  },
}))

import { monitoringApi } from '../../api/monitoring'
import PrometheusGradedPages from './PrometheusGradedPages'

const state = {
  mon_view: { clock: 'Tue 2026-10-27 10:42:00 UTC' },
  prom_flags: [{ flag: '--storage.tsdb.retention.time', value: '15d' }],
  prometheus: {
    version: '2.52.0', scrape_interval: '30s', evaluation_interval: '30s',
    config_yaml: 'global:\n  scrape_interval: 30s\nscrape_configs:\n- job_name: api\n',
    targets: [
      { job: 'api', instance: 'api-1:8080', scrape_url: 'http://api-1:8080/metrics', health: 'up', labels: { job: 'api', instance: 'api-1:8080' }, scrape_duration_ms: 50, interval_s: 30, timeout_s: 10, last_error: '' },
      { job: 'api', instance: 'api-2:8080', scrape_url: 'http://api-2:8080/metrics', health: 'down', labels: { job: 'api', instance: 'api-2:8080' }, scrape_duration_ms: 0, interval_s: 30, timeout_s: 10, last_error: 'context deadline exceeded' }],
    rule_groups: [{ file: '/etc/prometheus/rules/alerts.yml', name: 'availability', interval: '30s', rules: [
      { name: 'ApiDown', kind: 'alert', expr: 'up{job="api"} == 0', for: '2m', labels: { severity: 'critical' }, annotations: { summary: 'api-2 is down' }, health: 'ok', error: '', samples: 1, state: 'firing',
        alerts: [{ labels: { alertname: 'ApiDown', instance: 'api-2:8080' }, annotations: { summary: 'api-2 is down' }, state: 'firing', value: 0, active_since: '2026-10-27T10:17:00Z', delivery: { state: 'notifying', detail: 'notifying team-pager' } }] },
      { name: 'job:rate', kind: 'record', expr: 'sum by (job) (rate(x[5m]))', for: '0s', labels: {}, annotations: {}, health: 'err', error: 'boom', samples: 0, state: 'inactive', alerts: [] }] }],
    service_discovery: [{ job: 'api', dropped: 1, errors: ['Error reading file /etc/prometheus/targets/api.json: bad json'], targets: [
      { discovered: { __address__: 'api-1:8080', job: 'api' }, target_labels: { job: 'api' }, state: 'active' }, { discovered: { __address__: 'api-9:8080' }, target_labels: {}, state: 'dropped' }] }],
    runtime: { version: '2.52.0', start_time: '2026-10-24T10:42:00Z', last_reload_ok: false, last_reload_error: 'bad yaml', last_reload_at: 'x', storage_retention: '15d', head_series: 84 },
    tsdb_status: { head_series: 84, label_pairs: 52, series_by_metric: [['node_cpu_seconds_total', 24]], label_value_counts: [['instance', 6]] },
    remote_write: [{ url: 'https://metrics.internal/api/v1/write', name: 'store', health: 'down', error: 'server returned HTTP status 401 Unauthorized', series_shipped: 5 }],
  },
}

const page = (props) => render(<PrometheusGradedPages state={state} sessionId="s1" onReload={() => {}} {...props} />)

describe('PrometheusGradedPages', () => {
  beforeEach(() => vi.clearAllMocks())
  afterEach(() => cleanup())

  it('draws the Alerts page from the evaluated rules, with Alertmanager delivery and no fire/resolve shortcuts', () => {
    page({ activeNav: 'alerts' })
    expect(screen.getByTestId('prom-rule-ApiDown').textContent).toContain('ApiDown firing')
    expect(screen.getByTestId('prom-delivery-ApiDown').textContent).toContain('notifying team-pager')
    expect(screen.queryByText('Resolve')).toBeNull()
    expect(screen.queryByText('Fire')).toBeNull()
    expect(screen.queryByTestId('prom-rule-job:rate')).toBeNull() // recording rules are not on the Alerts page
    fireEvent.click(screen.getByTestId('prom-filter-firing'))
    expect(screen.queryByTestId('prom-rule-ApiDown')).toBeNull()
  })

  it('lists targets with their scrape error and filters unhealthy ones', () => {
    page({ activeNav: 'status', statusSub: 'targets' })
    expect(screen.getByTestId('prom-target-api-api-2:8080').textContent).toContain('context deadline exceeded')
    fireEvent.click(screen.getByTestId('prom-targets-unhealthy'))
    expect(screen.queryByTestId('prom-target-api-api-1:8080')).toBeNull()
    expect(screen.queryByText('Add target')).toBeNull()
    expect(screen.queryByText('Delete')).toBeNull()
  })

  it('shows the running configuration, not a built-in sample', () => {
    page({ activeNav: 'status', statusSub: 'configuration' })
    expect(screen.getByTestId('prom-config-yaml').textContent).toContain('job_name: api')
  })

  it('shows service discovery errors and dropped targets', () => {
    page({ activeNav: 'status', statusSub: 'service-discovery' })
    expect(screen.getByTestId('prom-sd-error').textContent).toContain('bad json')
    fireEvent.click(screen.getByTestId('prom-sd-api'))
    expect(screen.getByText('Dropped')).toBeTruthy()
  })

  it('shows rule health, runtime reload failure, remote write failure and TSDB counts', () => {
    const { unmount } = page({ activeNav: 'status', statusSub: 'rules' })
    expect(screen.getByText('boom')).toBeTruthy()
    unmount()
    const r2 = page({ activeNav: 'status', statusSub: 'runtime' })
    expect(screen.getByTestId('prom-runtime-page').textContent).toContain('FAILED: bad yaml')
    expect(screen.getByTestId('prom-rw-store').textContent).toContain('401')
    r2.unmount()
    page({ activeNav: 'status', statusSub: 'tsdb' })
    expect(screen.getByTestId('prom-head-series').textContent).toBe('84')
  })

  it('runs a query and draws flat lines honestly in the Graph tab', async () => {
    page({ activeNav: 'graph', defaultExpr: 'up' })
    await waitFor(() => expect(monitoringApi.query).toHaveBeenCalledWith('s1', 'up'))
    await screen.findByTestId('prom-result')
    fireEvent.click(screen.getByTestId('prom-tab-graph'))
    expect(screen.getByTestId('prom-graph').textContent).toContain('flat line')
    fireEvent.change(screen.getByTestId('prom-expr'), { target: { value: 'sum(up)' } })
    fireEvent.click(screen.getByTestId('prom-execute'))
    await waitFor(() => expect(monitoringApi.query).toHaveBeenCalledWith('s1', 'sum(up)'))
  })

  it('carries the lab clock with Wait buttons', async () => {
    page({ activeNav: 'alerts' })
    fireEvent.click(screen.getByTestId('lab-wait-15'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalledWith('s1', 'mon_advance', { minutes: 15 }))
  })
})
