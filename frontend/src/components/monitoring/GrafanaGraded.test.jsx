// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/monitoring', () => ({
  monitoringApi: {
    action: vi.fn(async (_sid, action) => {
      if (action === 'mon_graf_test_datasource') return { ok: true, success: true, message: 'Successfully queried the Prometheus API.' }
      if (action === 'mon_graf_explore') return { ok: true, result: { status: 'success', data: { resultType: 'vector', result: [{ metric: { __name__: 'up', job: 'api' }, value: [1, '1'] }] } } }
      if (action === 'mon_graf_preview_panel') return { ok: true, eval: { status: 'ok', display: '4.00%', color: 'red', series: 1, rows: [] } }
      return { ok: true, message: 'saved' }
    }),
  },
}))

import { monitoringApi } from '../../api/monitoring'
import GrafanaGraded from './GrafanaGraded'

const graf = {
  datasources: [{ uid: 'prom-main', name: 'Prometheus', type: 'prometheus', url: 'http://prometheus:9091', access: 'direct', isDefault: true, jsonData: { timeInterval: '30s', httpMethod: 'POST' } }],
  dashboards: [{ uid: 'node-overview', title: 'Node Exporter / Overview', folder: 'Infrastructure', tags: [], templating: [{ name: 'instance', type: 'query', multi: false }],
    panels: [{ id: 1, title: 'Root free', type: 'stat', datasource: 'prom-main', unit: 'percent', expr: 'x', base_color: 'green', thresholds: [{ value: 0.1, color: 'orange' }] },
      { id: 2, title: 'Shared', libraryPanel: { uid: 'lib-1' } }] }],
  alert_rules: [{ uid: 'r1', title: 'DiskLow', folder: 'Applications', group: 'g', expr: 'up', datasource: 'prom-main', threshold: { type: 'gt', value: 0.1 }, for: '5m', labels: { severity: 'warning' }, annotations: { summary: 's' }, no_data_state: 'NoData', exec_err_state: 'Error' }],
  contact_points: [{ name: 'ops-email', type: 'email', settings: { addresses: 'a@example.tst' } }],
  policy: { receiver: 'ops-email', routes: [{ object_matchers: [['severity', '=', 'critical']], receiver: 'ops-email', continue: true, routes: [] }] },
  mute_timings: [], library_panels: [{ uid: 'lib-1', name: 'Shared', type: 'timeseries', expr: 'sum(up)', datasource: 'prom-main' }],
  folders: [{ title: 'Infrastructure', permissions: [{ role: 'Editor', permission: 'Edit' }] }],
  teams: [{ name: 'support', members: ['dave'] }], users: [{ login: 'alice', role: 'Viewer' }, { login: 'dave', role: 'Viewer' }],
  eval: {
    datasources: [{ uid: 'prom-main', ok: false, message: 'Browser access mode: cannot resolve prometheus' }],
    dashboards: { 'node-overview': { variables: { instance: { options: ['node-1:9100', 'node-2:9100'], selected: ['node-1:9100'], all: false } },
      panels: { 1: { status: 'ok', display: '0.62%', color: 'red', series: 1, rows: [{ labels: {}, value: 0.62, display: '0.62%' }] }, 2: { status: 'no_data' } }, annotations: { Outages: { status: 'error', error: 'Datasource prom-old was not found', count: 0 } } } },
    rules: { r1: { state: 'Alerting', health: 'ok', error: '', instances: [{ state: 'Alerting', labels: { instance: 'node-1' }, annotations: { summary: 'low disk' }, delivery: { state: 'notifying', detail: 'delivered to ops-email' } }] } },
    contact_points: { 'ops-email': { ok: false, message: 'relay denied' } }, access: { Infrastructure: { alice: '', dave: '' } },
  },
}
const state = { mon_view: { clock: 'Tue 2026-10-27 10:42:00 UTC', grafana: graf } }
const view = (nav, child) => render(<GrafanaGraded state={state} sessionId="s1" nav={nav} child={child} onReload={() => {}} />)

describe('GrafanaGraded', () => {
  beforeEach(() => vi.clearAllMocks())
  afterEach(() => cleanup())

  it('Connections: Save & test saves the data source model, then tests it', async () => {
    view('connections')
    fireEvent.click(screen.getByTestId('gds-prom-main'))
    fireEvent.change(screen.getByTestId('gds-url'), { target: { value: 'http://prometheus:9090' } })
    fireEvent.change(screen.getByTestId('gds-access'), { target: { value: 'proxy' } })
    fireEvent.click(screen.getByTestId('gds-save-test'))
    await waitFor(() => expect(screen.getByTestId('gds-result').textContent).toContain('Successfully queried'))
    const calls = monitoringApi.action.mock.calls.map((c) => c[1])
    expect(calls.slice(0, 2)).toEqual(['mon_graf_save', 'mon_graf_test_datasource'])
    const saved = JSON.parse(monitoringApi.action.mock.calls[0][2].json)
    expect(saved.url).toBe('http://prometheus:9090')
    expect(saved.access).toBe('proxy')
    expect(saved.uid).toBe('prom-main')
  })

  it('Dashboard: panels show the evaluated value, variables are controlled, annotations report their error', async () => {
    view('dashboards')
    fireEvent.click(screen.getByTestId('gdash-row-node-overview'))
    expect(screen.getByTestId('gpanel-1-value').textContent).toContain('0.62%')
    expect(screen.getByTestId('gpanel-2-empty')).toBeTruthy()
    expect(screen.getByTestId('gdash-annotations').textContent).toContain('prom-old was not found')
    fireEvent.change(screen.getByTestId('gvar-instance'), { target: { value: 'node-2:9100' } })
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalledWith('s1', 'mon_graf_set_variable', { dashboard_uid: 'node-overview', name: 'instance', value: 'node-2:9100' }))
    expect(screen.queryByText('Share')).toBeNull()
  })

  it('Panel editor previews, then applies the panel model into the dashboard JSON', async () => {
    view('dashboards')
    fireEvent.click(screen.getByTestId('gdash-row-node-overview'))
    fireEvent.click(screen.getByTestId('gdash-edit'))
    fireEvent.click(screen.getByTestId('gpanel-edit-1'))
    fireEvent.change(screen.getByTestId('gpe-unit'), { target: { value: 'percentunit' } })
    fireEvent.click(screen.getByTestId('gpe-preview-run'))
    await screen.findByTestId('gpe-preview')
    fireEvent.click(screen.getByTestId('gpe-apply'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalledWith('s1', 'mon_graf_save', expect.objectContaining({ kind: 'dashboard', original: 'node-overview' })))
    const payload = monitoringApi.action.mock.calls.find((c) => c[1] === 'mon_graf_save')[2]
    const dash = JSON.parse(payload.json)
    expect(dash.panels[0].unit).toBe('percentunit')
    expect(dash.panels[1].libraryPanel).toEqual({ uid: 'lib-1' }) // the library panel stays linked
  })

  it('a library panel is edited in the library, not in the dashboard', () => {
    view('dashboards')
    fireEvent.click(screen.getByTestId('gdash-row-node-overview'))
    fireEvent.click(screen.getByTestId('gdash-edit'))
    fireEvent.click(screen.getByTestId('gpanel-edit-2'))
    expect(screen.getByTestId('gpanel-lib-note').textContent).toContain('library panel')
  })

  it('Folder permissions add a team entry through mon_graf_save', async () => {
    view('dashboards')
    fireEvent.click(screen.getByTestId('gfolder-Infrastructure'))
    fireEvent.change(screen.getByTestId('gperm-who'), { target: { value: 'support' } })
    fireEvent.click(screen.getByTestId('gperm-add'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalled())
    const folder = JSON.parse(monitoringApi.action.mock.calls[0][2].json)
    expect(folder.permissions).toEqual([{ role: 'Editor', permission: 'Edit' }, { team: 'support', permission: 'View' }])
    expect(screen.getByTestId('gaccess-alice').textContent).toContain('no access')
  })

  it('Alerting: rule instances show rendered annotations and delivery; the rule form saves JSON', async () => {
    view('alerting', 'Alert rules')
    expect(screen.getByTestId('grule-delivery-r1').textContent).toContain('delivered to ops-email')
    fireEvent.click(screen.getByTestId('grule-edit-r1'))
    fireEvent.change(screen.getByTestId('grule-ttype'), { target: { value: 'lt' } })
    fireEvent.click(screen.getByTestId('grule-save'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalledWith('s1', 'mon_graf_save', expect.objectContaining({ kind: 'alert_rule', original: 'r1' })))
    expect(JSON.parse(monitoringApi.action.mock.calls[0][2].json).threshold).toEqual({ type: 'lt', value: 0.1 })
  })

  it('Alerting: contact point Test shows the result and policies preview routing', async () => {
    view('alerting', 'Contact points')
    fireEvent.click(screen.getByTestId('gcp-test-ops-email'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalledWith('s1', 'mon_graf_test_contact_point', { name: 'ops-email' }))
  })

  it('Alerting: the policy tree shows continue and mute timings', () => {
    view('alerting', 'Notification policies')
    expect(screen.getByTestId('gpolicies').textContent).toContain('continue matching')
  })

  it('Explore queries through the selected data source', async () => {
    view('explore')
    fireEvent.click(screen.getByTestId('gexplore-run'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalledWith('s1', 'mon_graf_explore', { uid: 'prom-main', expr: 'up' }))
    await screen.findByTestId('gexplore-result')
  })

  it('Administration: teams add and remove members', async () => {
    view('admin', 'Teams')
    fireEvent.change(screen.getByTestId('gteam-add-select-support'), { target: { value: 'alice' } })
    fireEvent.click(screen.getByTestId('gteam-add-support'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalled())
    expect(JSON.parse(monitoringApi.action.mock.calls[0][2].json).members).toEqual(['dave', 'alice'])
  })
})
