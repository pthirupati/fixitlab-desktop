// @vitest-environment jsdom
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

const mockApi = { getState: vi.fn(), action: vi.fn(), release: vi.fn() }
vi.mock('../../api/cfglab', () => ({ cfgLabApi: () => mockApi }))
vi.mock('../lab/LabChromeBar', () => ({ LabChromeControls: () => null }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))

import OtelConsole from './OtelConsole'
import MeshConsole from './MeshConsole'

const otel = {
  graded: true, goal: { title: 'Collector will not start', objective: 'Fix collector.yaml' },
  files: [
    { name: 'collector.yaml', content: 'receivers: {}\n', editable: true, dirty: false },
    { name: 'services.yaml', content: 'services: {}\n', editable: true, dirty: false },
    { name: 'environment.txt', content: 'ENV', editable: false, dirty: false },
  ],
  commands: [{ cmd: 'help', ok: true, out: 'commands:' }],
  views: {
    collector: { status: 'crashloop', detail: 'unknown type', log: ['error otelcol bad'], debug_lines: 0, oom: false, errors: [], warnings: [] },
    sdk: [{ service: 'frontend', resource_service_name: 'frontend', protocol: 'http/protobuf', endpoint: 'http://otel-collector:4318', propagators: ['tracecontext'], sampler: 'parentbased_always_on', exports_ok: false, messages: ['ERROR failed'] }],
    traces: { rows: [{ trace_id: 'abc', root: 'frontend: GET /checkout', spans: 7, services: ['frontend', 'checkout'], roots: 1, duration_ms: 149, status: 'ok' }], total: 1 },
    metrics: { rows: [], total: 0 }, logs: { rows: [], total: 0 }, summary: { spans_stored: 7, traces_stored: 1, metric_series: 0, logs_stored: 0, requests_sent: 60 },
  },
  lab: { done: 0, total: 2, tasks: [{ id: 'validates', text: 'Config validates', done: false, detail: 'crashloop', do: 'otelcol validate' }, { id: 'traces', text: 'Traces arrive', done: false, detail: 'none' }] },
  limitations: ['A model of the Collector, not the Collector.'],
}
const mesh = {
  graded: true, goal: { title: 'STRICT breaks batch', objective: 'Enrol the client' },
  files: [{ name: 'security.yaml', content: 'kind: PeerAuthentication\n', editable: true, dirty: false }, { name: 'environment.txt', content: 'ENV', editable: false }],
  commands: [],
  views: {
    namespaces: [{ name: 'legacy', labels: {}, injection: false }], pods: [{ ns: 'legacy', name: 'batch-job-abcdef123-aaa', deploy: 'batch-job', ready: '1/1', sidecar: false, labels: { app: 'batch-job' }, serviceAccount: 'batch-job' }, { ns: 'shop', name: 'sleep-abcdef123-aaa', deploy: 'sleep', ready: '2/2', sidecar: true, labels: { app: 'sleep' }, serviceAccount: 'sleep' }],
    objects: [{ kind: 'PeerAuthentication', ns: 'istio-system', name: 'default', summary: 'mode=STRICT' }], analysis: ['Warning [IST0102] (Namespace legacy) not injected'], outbound: 'ALLOW_ANY',
    traffic: [{ from: 'shop/sleep', url: 'http://orders.shop:8080/orders', method: 'GET', count: 1, results: [{ code: 200, flags: '-', version: 'v1', exit: 0, n: 1 }], note: '' }],
  },
  lab: { done: 1, total: 3, tasks: [{ id: 'reach', text: 'Batch reaches orders', done: false, detail: 'reset' }, { id: 'enrolled', text: 'Has sidecar', done: false, detail: 'no' }, { id: 'all', text: 'All', done: true, detail: '' }] },
  limitations: ['A model of Istio.'],
}

describe('Config lab console', () => {
  beforeEach(() => { mockApi.getState.mockResolvedValue(otel); mockApi.action.mockResolvedValue({ ok: true, message: 'ok', state: otel }) })
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it('shows the ticket, the files, the per-task checklist and the model disclaimer', async () => {
    render(<OtelConsole sessionId="s1" scenario={{ slug: 'otel-collector-config-yaml-invalid' }} />)
    expect(await screen.findByTestId('cfg-ticket')).toBeTruthy()
    expect(screen.getByTestId('cfg-file-collector.yaml')).toBeTruthy()
    expect(screen.getByTestId('otel-tasks-count').textContent).toBe('0/2')
    expect(screen.getByTestId('otel-task-validates').getAttribute('data-done')).toBe('false')
    fireEvent.click(screen.getByTestId('cfg-about'))
    expect(screen.getByTestId('cfg-limitations').textContent).toMatch(/not the real product/)
  })

  it('edits, saves and applies through the three file actions only', async () => {
    render(<OtelConsole sessionId="s1" scenario={{ slug: 'x' }} />)
    const ed = await screen.findByTestId('cfg-editor')
    fireEvent.change(ed, { target: { value: 'receivers:\n  otlp: {}\n' } })
    fireEvent.click(screen.getByTestId('cfg-save'))
    await waitFor(() => expect(mockApi.action).toHaveBeenCalledWith('s1', 'edit_file', { file: 'collector.yaml', content: 'receivers:\n  otlp: {}\n' }))
    fireEvent.click(screen.getByTestId('cfg-apply'))
    await waitFor(() => expect(mockApi.action).toHaveBeenCalledWith('s1', 'apply_file', { file: 'collector.yaml' }))
  })

  it('apply saves unsaved edits first', async () => {
    render(<OtelConsole sessionId="s1" scenario={{ slug: 'x' }} />)
    const ed = await screen.findByTestId('cfg-editor')
    fireEvent.change(ed, { target: { value: 'changed' } })
    fireEvent.click(screen.getByTestId('cfg-apply'))
    await waitFor(() => expect(mockApi.action).toHaveBeenCalledWith('s1', 'apply_file', { file: 'collector.yaml' }))
    expect(mockApi.action.mock.calls[0][1]).toBe('edit_file')
  })

  it('runs terminal commands and read-only files cannot be edited', async () => {
    render(<OtelConsole sessionId="s1" scenario={{ slug: 'x' }} />)
    const input = await screen.findByTestId('cfg-terminal-input')
    fireEvent.change(input, { target: { value: 'otelcol validate --config collector.yaml' } })
    fireEvent.click(screen.getByTestId('cfg-terminal-run'))
    await waitFor(() => expect(mockApi.action).toHaveBeenCalledWith('s1', 'run_command', { command: 'otelcol validate --config collector.yaml' }))
    fireEvent.click(screen.getByTestId('cfg-file-environment.txt'))
    expect(screen.getByTestId('cfg-editor').readOnly).toBe(true)
    expect(screen.queryByTestId('cfg-save')).toBeNull()
  })

  it('renders the backend viewers computed by the model', async () => {
    render(<OtelConsole sessionId="s1" scenario={{ slug: 'x' }} />)
    fireEvent.click(await screen.findByTestId('cfg-tab-traces'))
    expect(screen.getByTestId('cfg-view-traces').textContent).toMatch(/frontend: GET \/checkout/)
    fireEvent.click(screen.getByTestId('cfg-tab-collector'))
    expect(screen.getByTestId('cfg-view-collector').textContent).toMatch(/crashloop/)
    fireEvent.click(screen.getByTestId('cfg-tab-sdk'))
    expect(screen.getByTestId('cfg-view-sdk').textContent).toMatch(/FAILING/)
  })

  it('opens a trace as a span waterfall with attributes, flags split traces and shows the parsed pipelines', async () => {
    const detail = [
      { id: 'a1', parent: null, service: 'frontend', name: 'GET /checkout', offset_ms: 0, duration_ms: 149, status: 'ok', kind: 'server', attrs: { 'http.route': '/checkout' }, resource: { 'service.name': 'frontend' }, message: '' },
      { id: 'b2', parent: 'a1', service: 'checkout', name: 'POST /api/checkout', offset_ms: 8, duration_ms: 113, status: 'error', kind: 'server', attrs: {}, resource: { 'service.name': 'checkout' }, message: 'upstream error' },
    ]
    const withDetail = { ...otel, views: { ...otel.views,
      traces: { rows: [{ ...otel.views.traces.rows[0], spans: 2, roots: 2, detail }], total: 1 },
      collector: { ...otel.views.collector, status: 'running', pipelines: [{ id: 'traces', signal: 'traces', receivers: ['otlp'], processors: ['memory_limiter', 'batch'], exporters: ['otlp/tempo'] }], extensions: ['health_check'] } } }
    mockApi.getState.mockResolvedValue(withDetail)
    render(<OtelConsole sessionId="s1" scenario={{ slug: 'x' }} />)
    fireEvent.click(await screen.findByTestId('cfg-tab-traces'))
    expect(screen.queryByTestId('cfg-waterfall')).toBeNull()
    fireEvent.click(screen.getByTestId('cfg-trace-open'))
    const wf = screen.getByTestId('cfg-waterfall')
    expect(wf.textContent).toMatch(/2 root spans: the context was not propagated/)
    const rows = screen.getAllByTestId('cfg-span-row')
    expect(rows).toHaveLength(2)
    fireEvent.click(rows[1])
    expect(screen.getByTestId('cfg-span-detail').textContent).toMatch(/upstream error/)
    fireEvent.click(screen.getByTestId('cfg-trace-open'))
    expect(screen.queryByTestId('cfg-waterfall')).toBeNull()
    fireEvent.click(screen.getByTestId('cfg-tab-collector'))
    expect(screen.getByTestId('cfg-pipelines').textContent).toMatch(/otlp.*memory_limiter.*batch.*otlp\/tempo/)
    expect(screen.getByTestId('cfg-pipelines').textContent).toMatch(/health_check/)
  })

  it('filters traces and logs in the viewers and runs PromQL through the read-only promql action', async () => {
    const rows = [{ ...otel.views.traces.rows[0], trace_id: 't-ok', status: 'ok' }, { ...otel.views.traces.rows[0], trace_id: 't-bad', status: 'error', services: ['payment'] }]
    const st = { ...otel, views: { ...otel.views, traces: { rows, total: 2 },
      logs: { rows: [{ time_ms: 1, service: 'payment', severity: 'ERROR', body: 'card declined for order 7', trace_id: 'x' }, { time_ms: 2, service: 'frontend', severity: 'INFO', body: 'handled GET', trace_id: '' }], total: 2 } } }
    mockApi.getState.mockResolvedValue(st)
    mockApi.action.mockResolvedValue({ ok: true, promql: { resultType: 'vector', result: [{ metric: { job: 'checkout' }, value: [1, '54'] }] } })
    render(<OtelConsole sessionId="s1" scenario={{ slug: 'x' }} />)
    fireEvent.click(await screen.findByTestId('cfg-tab-traces'))
    expect(screen.getAllByTestId('cfg-trace-open')).toHaveLength(2)
    fireEvent.click(screen.getByTestId('cfg-trace-errors'))
    expect(screen.getAllByTestId('cfg-trace-open')).toHaveLength(1)
    fireEvent.click(screen.getByTestId('cfg-tab-logs'))
    fireEvent.change(screen.getByTestId('cfg-log-severity'), { target: { value: 'ERROR' } })
    expect(screen.getByTestId('cfg-view-logs').textContent).toMatch(/card declined/)
    expect(screen.getByTestId('cfg-view-logs').textContent).not.toMatch(/handled GET/)
    fireEvent.click(screen.getByTestId('cfg-tab-metrics'))
    fireEvent.change(screen.getByTestId('cfg-promql-input'), { target: { value: 'sum(app_orders_placed_total)' } })
    fireEvent.click(screen.getByTestId('cfg-promql-run'))
    await waitFor(() => expect(mockApi.action).toHaveBeenCalledWith('s1', 'promql', { expr: 'sum(app_orders_placed_total)' }))
    expect((await screen.findByTestId('cfg-promql-result')).textContent).toMatch(/job="checkout".*54/)
  })

  it('mesh: draws the service graph from observed traffic and application dependencies', async () => {
    const withGraph = { ...mesh, views: { ...mesh.views, graph: {
      nodes: [{ id: 'shop/sleep', ns: 'shop', app: 'sleep', versions: { v1: 1 }, sidecar: true, service: false },
        { id: 'shop/reviews', ns: 'shop', app: 'reviews', versions: { v1: 2, v2: 1 }, sidecar: true, service: true },
        { id: 'shop/ratings', ns: 'shop', app: 'ratings', versions: { v1: 1 }, sidecar: false, service: true }],
      edges: [{ src: 'shop/sleep', dst: 'shop/reviews', dependency: false, n: 10, ok: 7, fail: 3, versions: { v1: 7 }, flags: ['UH'] },
        { src: 'shop/reviews', dst: 'shop/ratings', dependency: true, n: 0, ok: 0, fail: 0, versions: {}, flags: [] }] } } }
    mockApi.getState.mockResolvedValue(withGraph)
    render(<MeshConsole sessionId="s2" scenario={{ slug: 'x' }} />)
    fireEvent.click(await screen.findByTestId('cfg-tab-graph'))
    expect(screen.getAllByTestId('cfg-graph-node')).toHaveLength(3)
    const edges = screen.getAllByTestId('cfg-graph-edge')
    expect(edges).toHaveLength(2)
    expect(edges[0].textContent).toMatch(/10 req: 7 ok, 3 failed \(UH\)/)
    expect(edges[1].textContent).toMatch(/calls/)
  })

  it('mesh: sends a request through the terminal command and shows objects, pods and analysis', async () => {
    mockApi.getState.mockResolvedValue(mesh)
    mockApi.action.mockResolvedValue({ ok: true, message: 'ok', state: mesh })
    render(<MeshConsole sessionId="s2" scenario={{ slug: 'mesh-mtls-strict-breaks-plaintext' }} />)
    fireEvent.click(await screen.findByTestId('cfg-tab-traffic'))
    fireEvent.change(screen.getByTestId('cfg-traffic-url'), { target: { value: 'http://orders.shop:8080/orders' } })
    fireEvent.click(screen.getByTestId('cfg-traffic-send'))
    await waitFor(() => expect(mockApi.action).toHaveBeenCalled())
    const [, action, payload] = mockApi.action.mock.calls[0]
    expect(action).toBe('run_command')
    expect(payload.command).toMatch(/^curl .*http:\/\/orders\.shop:8080\/orders$/)
    fireEvent.click(screen.getByTestId('cfg-tab-objects'))
    expect(screen.getByTestId('cfg-view-objects').textContent).toMatch(/mode=STRICT/)
    fireEvent.click(screen.getByTestId('cfg-tab-pods'))
    expect(screen.getByTestId('cfg-view-pods').textContent).toMatch(/batch-job/)
    fireEvent.click(screen.getByTestId('cfg-tab-analysis'))
    expect(screen.getByTestId('cfg-view-analysis').textContent).toMatch(/IST0102/)
  })
})
