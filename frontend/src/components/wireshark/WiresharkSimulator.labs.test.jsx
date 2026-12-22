// @vitest-environment jsdom
/**
 * The graded Wireshark labs: the console renders the engine's lab block (task checklist, findings form) and every
 * control a lab needs calls a real engine action. The browser never decides whether a finding is right.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act, screen, fireEvent } from '@testing-library/react'

const api = {
  getState: vi.fn(), setCaptureFilter: vi.fn(), setDisplayFilter: vi.fn(), followStream: vi.fn(), selectPacket: vi.fn(),
  markPacket: vi.fn(), clearFilters: vi.fn(), refreshAnalysis: vi.fn(), statsConversations: vi.fn(), statsIoGraph: vi.fn(),
  recordFinding: vi.fn(), clearFinding: vi.fn(), release: vi.fn(),
}
vi.mock('../../api/wireshark', () => ({ wiresharkApi: api }))
vi.mock('../lab/LabChromeBar', () => ({ LabChromeControls: () => null }))

const PKTS = [
  { no: 1, time: 0, src: '10.0.0.15', dst: '10.0.1.20', protocol: 'TCP', src_port: 50312, dst_port: 8000, length: 54, info: '50312 > 8000 [SYN] Seq=0', tcp_flags: 'SYN', stream_id: 0, l4: 'tcp', l4_stream: 0 },
  { no: 2, time: 0.01, src: '10.0.1.20', dst: '10.0.0.15', protocol: 'TCP', src_port: 8000, dst_port: 50312, length: 54, info: '[TCP Retransmission] 8000 > 50312', tcp_flags: 'ACK', stream_id: 0, l4: 'tcp', l4_stream: 0 },
]
const LAB = {
  done: 1, total: 4, capture_point: 'SPAN port of file-srv', synthetic: true, limitations: ['The capture is a synthetic script.'],
  tasks: [
    { id: 'retx', text: 'Show every TCP retransmission', done: true, detail: '', do: 'hint' },
    { id: 'dupack', text: 'Show the duplicate ACKs', done: false, detail: 'apply a display filter', do: 'hint' },
    { id: 'streams', text: 'Record the streams', done: false, detail: 'record it', do: 'hint' },
    { id: 'conclude', text: 'Conclude', done: false, detail: 'x', do: 'hint' },
  ],
  findings: [
    { id: 'fast_stream', label: 'Fast retransmit stream', type: 'int' },
    { id: 'loss_direction', label: 'What the duplicate ACKs tell you', type: 'choice', options: [{ v: 'a', label: 'Option A' }, { v: 'b', label: 'Option B' }] },
  ],
  recorded: {},
}
const STATE = {
  session_id: 's1', scenario_slug: 'ws-tcp-retrans', graded: true, lab: LAB, events: [], expert_info: [], endpoints: [], flow_graph: [],
  selected_detail: [{ depth: 0, label: 'Frame 2: 54 bytes on wire' }, { depth: 1, label: '[retransmission]  (tcp.analysis.retransmission)', warn: true }],
  inventory: { interface: 'eth0', capture_filter: '', display_filter: '', task: 'Find the loss', packets: PKTS, selected_packet: 2, marked_packets: [],
    followed_stream: null, stream_payload: [], protocols: ['TCP'], hosts: {} },
  summary: { wire_packets: 2, captured_packets: 2, displayed_packets: 2, marked_packets: 0 },
}

let Sim
beforeEach(async () => {
  Object.values(api).forEach((f) => f.mockReset())
  api.getState.mockResolvedValue(STATE)
  for (const k of ['setCaptureFilter', 'setDisplayFilter', 'followStream', 'selectPacket', 'markPacket', 'clearFilters', 'recordFinding',
    'statsConversations', 'statsIoGraph']) api[k].mockResolvedValue({ ok: true })
  api.statsConversations.mockResolvedValue({ ok: true, rows: [{ a: '10.0.0.15', a_port: 50312, b: '10.0.1.20', b_port: 8000, packets: 2, bytes: 108, packets_ab: 1, bytes_ab: 54, packets_ba: 1, bytes_ba: 54, rel_start: 0, duration: 0.01, stream: 0, filter: 'tcp.stream == 0' }] })
  api.statsIoGraph.mockResolvedValue({ ok: true, series: [{ t: 0, v: 2 }, { t: 1, v: 0 }] })
  Sim = (await import('./WiresharkSimulator')).default
})
afterEach(cleanup)

const mount = async () => { await act(async () => { render(<Sim sessionId="s1" scenario={{ slug: 'ws-tcp-retrans', title: 'ws' }} />) }) }

describe('graded Wireshark console', () => {
  it('renders the engine checklist and the findings form', async () => {
    await mount()
    expect(screen.getByTestId('ws-lab-tasks')).toBeTruthy()
    expect(screen.getByTestId('ws-task-retx').getAttribute('data-done')).toBe('true')
    expect(screen.getByTestId('ws-task-dupack').getAttribute('data-done')).toBe('false')
    expect(screen.getByTestId('ws-findings')).toBeTruthy()
    expect(screen.getByTestId('ws-lab-notice').textContent).toMatch(/Synthetic capture/)
  })

  it('shows the engine dissection of the selected packet, with analysis rows highlighted', async () => {
    await mount()
    const rows = screen.getAllByTestId('ws-detail-row').map((r) => r.textContent)
    expect(rows.join(' ')).toMatch(/tcp\.analysis\.retransmission/)
  })

  it('recording a finding calls the engine, with the typed value', async () => {
    await mount()
    await act(async () => { fireEvent.change(screen.getByTestId('ws-finding-input-fast_stream'), { target: { value: '0' } }) })
    await act(async () => { fireEvent.click(screen.getByTestId('ws-finding-save-fast_stream')) })
    expect(api.recordFinding).toHaveBeenCalledWith('s1', 'fast_stream', '0')
    await act(async () => { fireEvent.change(screen.getByTestId('ws-finding-input-loss_direction'), { target: { value: 'b' } }) })
    await act(async () => { fireEvent.click(screen.getByTestId('ws-finding-save-loss_direction')) })
    expect(api.recordFinding).toHaveBeenCalledWith('s1', 'loss_direction', 'b')
  })

  it('an engine refusal is shown and nothing is claimed as recorded', async () => {
    api.recordFinding.mockResolvedValue({ ok: false, error: 'This finding needs a whole number' })
    await mount()
    await act(async () => { fireEvent.change(screen.getByTestId('ws-finding-input-fast_stream'), { target: { value: 'abc' } }) })
    await act(async () => { fireEvent.click(screen.getByTestId('ws-finding-save-fast_stream')) })
    expect(screen.getByText('This finding needs a whole number')).toBeTruthy()
    expect(screen.getByTestId('ws-finding-fast_stream').getAttribute('data-recorded')).toBe('false')
  })

  it('applies the display filter through the engine (Enter or Apply)', async () => {
    await mount()
    const input = screen.getAllByRole('textbox').find((i) => /e\.g\. http/.test(i.getAttribute('placeholder') || ''))
    await act(async () => { fireEvent.change(input, { target: { value: 'tcp.analysis.flags' } }) })
    await act(async () => { fireEvent.keyDown(input, { key: 'Enter' }) })
    expect(api.setDisplayFilter).toHaveBeenCalledWith('s1', 'tcp.analysis.flags')
  })

  it('Statistics > Conversations asks the engine and can turn a row into a display filter', async () => {
    await mount()
    await act(async () => { fireEvent.click(screen.getByLabelText('Conversations')) })
    expect(api.statsConversations).toHaveBeenCalledWith('s1', 'tcp', false)
    await act(async () => { fireEvent.click(await screen.findByTestId('ws-conv-apply')) })
    expect(api.setDisplayFilter).toHaveBeenCalledWith('s1', 'tcp.stream == 0')
  })

  it('Statistics > I/O Graph plots the filter and interval the learner chose, via the engine', async () => {
    await mount()
    await act(async () => { fireEvent.click(screen.getByLabelText('I/O Graph')) })
    await act(async () => { fireEvent.change(await screen.findByTestId('ws-io-filter'), { target: { value: 'ip.addr == 10.0.0.15' } }) })
    await act(async () => { fireEvent.change(screen.getByTestId('ws-io-interval'), { target: { value: '10' } }) })
    await act(async () => { fireEvent.click(screen.getByTestId('ws-io-plot')) })
    expect(api.statsIoGraph).toHaveBeenLastCalledWith('s1', { filter: 'ip.addr == 10.0.0.15', interval: 10, metric: 'packets' })
    expect(screen.getByTestId('ws-io-svg')).toBeTruthy()
  })

  it('Follow on a packet follows by its own stream id and marks go through the engine', async () => {
    await mount()
    await act(async () => { fireEvent.click(screen.getAllByText('follow')[0]) })
    expect(api.followStream).toHaveBeenCalledWith('s1', { stream_id: 0 })
    await act(async () => { fireEvent.click(screen.getAllByTitle('Mark packet')[0]) })
    expect(api.markPacket).toHaveBeenCalledWith('s1', 1)
  })
})
