// @vitest-environment jsdom
/** Network lab console: typed lines go to the engine with the selected device, the per-task checklist and topology render from the
 *  engine state, and nothing here fakes an outcome in the browser. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'

const { api } = vi.hoisted(() => {
  const makeState = (scroll = {}) => ({
    graded: true,
    console: 'PC-A',
    goal: { title: 'Two sales PCs cannot reach the file server' },
    lab_ticket: 'PC-A and PC-B cannot reach the file server.',
    lab_limitations: ['A deterministic model, not real devices.'],
    lab: { done: 1, total: 2, tasks: [
      { id: 'pca', text: 'PC-A reaches the file server', do: 'Compare ip route with PC-C', done: true, detail: '' },
      { id: 'pcb', text: 'PC-B reaches PC-C', do: 'Think about the /28', done: false, detail: 'PC-B has no route to 10.20.4.200' },
    ] },
    alerts: ['Broadcast storm: VLAN 10 is in a forwarding loop across ACC1'],
    layout: { 'PC-A': [100, 100], R1: [400, 100], ISP: [700, 100] },
    devices: [
      { name: 'PC-A', kind: 'host', os: 'linux', role: 'Sales desk PC', locked: false, uptime: '2 days, 3 hours, 5 minutes', boot_epoch: 0, unsaved: false, prompt: 'root@PC-A:~# ', ifaces: [{ name: 'eth0', ip: '10.20.4.50', plen: 24, status: 'up', protocol: 'up' }] },
      { name: 'R1', kind: 'router', os: 'ios', role: '', locked: false, unsaved: true, prompt: 'R1#', ifaces: [{ name: 'Gi0/0', ip: '10.20.4.1', plen: 24, status: 'up', protocol: 'up' }, { name: 'Gi0/1', ip: '192.0.2.2', plen: 30, status: 'up', protocol: 'down', errdisabled: true }] },
      { name: 'ISP', kind: 'router', os: 'ios', role: 'Provider', locked: true, prompt: 'ISP#', ifaces: [] },
    ],
    links: [{ id: 0, a: ['PC-A', 'eth0'], b: ['R1', 'Gi0/0'], status: 'up', speed: 1000, note: 'up' }, { id: 1, a: ['R1', 'Gi0/1'], b: ['ISP', 'Gi0/0'], status: 'warn', speed: 100, note: 'duplex mismatch' }],
    scroll,
  })
  const api = {
    importClab: vi.fn(async () => ({ ok: false, error: 'node `a`: kind `nokia_srlinux` is not modelled.' })),
    getState: vi.fn(async () => makeState()),
    action: vi.fn(async () => ({ ok: true })),
    complete: vi.fn(async (_sid, _device, line) => (line === 'sh' ? { ok: true, completions: ['show', 'shutdown'], line: 'sh' } : { ok: true, completions: [], line: 'show ' })),
    cli: vi.fn(async (_sid, device, line) => ({ ok: true, output: `ran on ${device}: ${line}`, state: makeState({ [device]: [{ prompt: device === 'R1' ? 'R1#' : 'root@PC-A:~# ', cmd: line, out: `ran on ${device}: ${line}`, ok: true }] }) })),
  }
  return { api }
})
vi.mock('../../api/netlab', () => ({ netlabApi: api, default: api }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() }, Toaster: () => null }))
vi.mock('../lab/LabChromeBar', () => ({ default: () => null }))

import NetlabConsole from './NetlabConsole'

describe('NetlabConsole', () => {
  beforeEach(() => { vi.clearAllMocks() })
  afterEach(cleanup)

  it('shows the ticket, the checklist, the topology, alerts and one tab per device', async () => {
    render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    await screen.findByTestId('netlab-console')
    expect(screen.getByTestId('netlab-ticket').textContent).toContain('cannot reach the file server')
    expect(screen.getByTestId('netlab-lab-tasks')).toBeTruthy()
    expect(screen.getByTestId('netlab-tasks-count').textContent).toBe('1/2')
    expect(screen.getByTestId('netlab-topology')).toBeTruthy()
    expect(screen.getByTestId('netlab-node-R1')).toBeTruthy()
    expect(screen.getByTestId('netlab-link-1').getAttribute('data-status')).toBe('warn')
    expect(screen.getByTestId('netlab-alerts').textContent).toContain('forwarding loop')
    expect(screen.getByTestId('netlab-tab-ISP')).toBeTruthy()
    expect(screen.getByTestId('netlab-device-info').textContent).toContain('10.20.4.50/24')
  })

  it('sends a typed line to the engine for the selected device and prints the engine output', async () => {
    render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    const input = await screen.findByTestId('netlab-terminal-input')
    fireEvent.change(input, { target: { value: 'ip route' } })
    fireEvent.submit(input.closest('form'))
    await waitFor(() => expect(api.cli).toHaveBeenCalledWith('s1', 'PC-A', 'ip route'))
    await waitFor(() => expect(screen.getByTestId('netlab-terminal-output').textContent).toContain('ran on PC-A: ip route'))
  })

  it('switches console by clicking a topology node or a tab and uses that device for the next line', async () => {
    render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    await screen.findByTestId('netlab-console')
    fireEvent.click(screen.getByTestId('netlab-node-R1'))
    expect(screen.getByTestId('netlab-prompt').textContent).toBe('R1#')
    const input = screen.getByTestId('netlab-terminal-input')
    fireEvent.change(input, { target: { value: 'show ip route' } })
    fireEvent.submit(input.closest('form'))
    await waitFor(() => expect(api.cli).toHaveBeenCalledWith('s1', 'R1', 'show ip route'))
    fireEvent.click(screen.getByTestId('netlab-tab-ISP'))
    expect(screen.getByTestId('netlab-device-info').textContent).toContain('read-only')
  })

  it('walks the command history with the arrow keys', async () => {
    render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    const input = await screen.findByTestId('netlab-terminal-input')
    for (const line of ['ip addr', 'ip route']) {
      fireEvent.change(input, { target: { value: line } })
      fireEvent.submit(input.closest('form'))
      await waitFor(() => expect(api.cli).toHaveBeenCalledWith('s1', 'PC-A', line))
    }
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    expect(input.value).toBe('ip route')
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    expect(input.value).toBe('ip addr')
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    expect(input.value).toBe('ip route')
  })

  it('shows interface end colours, the unsaved-config marker and the uptime of the selected device', async () => {
    render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    await screen.findByTestId('netlab-console')
    expect(screen.getByTestId('netlab-end-0-a').getAttribute('data-state')).toBe('up')
    expect(screen.getByTestId('netlab-end-1-a').getAttribute('data-state')).toBe('err-disabled')
    expect(screen.getByTestId('netlab-unsaved-R1')).toBeTruthy()
    expect(screen.getByTestId('netlab-errdis-R1')).toBeTruthy()
    expect(screen.getByTestId('netlab-uptime').textContent).toContain('2 days')
    fireEvent.click(screen.getByTestId('netlab-tab-R1'))
    expect(screen.getByTestId('netlab-unsaved-badge')).toBeTruthy()
  })

  it('Tab asks the engine for completions and applies the result; several candidates are listed', async () => {
    render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    const input = await screen.findByTestId('netlab-terminal-input')
    fireEvent.change(input, { target: { value: 'sh' } })
    fireEvent.keyDown(input, { key: 'Tab' })
    await waitFor(() => expect(api.complete).toHaveBeenCalledWith('s1', 'PC-A', 'sh'))
    await waitFor(() => expect(screen.getByTestId('netlab-terminal-output').textContent).toContain('show  shutdown'))
    fireEvent.change(input, { target: { value: 'sho' } })
    fireEvent.keyDown(input, { key: 'Tab' })
    await waitFor(() => expect(input.value).toBe('show '))
  })

  it('"?" on an IOS device asks for context help without submitting the line', async () => {
    render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    await screen.findByTestId('netlab-console')
    fireEvent.click(screen.getByTestId('netlab-tab-R1'))
    const input = screen.getByTestId('netlab-terminal-input')
    fireEvent.change(input, { target: { value: 'show ip ' } })
    fireEvent.keyDown(input, { key: '?' })
    await waitFor(() => expect(api.cli).toHaveBeenCalledWith('s1', 'R1', 'show ip ?'))
    expect(input.value).toBe('show ip ')
  })

  it('Ctrl+Z on an IOS device sends end and Ctrl+C discards the line', async () => {
    render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    await screen.findByTestId('netlab-console')
    fireEvent.click(screen.getByTestId('netlab-tab-R1'))
    const input = screen.getByTestId('netlab-terminal-input')
    fireEvent.change(input, { target: { value: 'interface gi0/0' } })
    fireEvent.keyDown(input, { key: 'c', ctrlKey: true })
    expect(input.value).toBe('')
    fireEvent.keyDown(input, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(api.cli).toHaveBeenCalledWith('s1', 'R1', 'end'))
  })

  it('offers the containerlab import only outside graded labs and shows the refusal from the engine', async () => {
    const view = render(<NetlabConsole sessionId="s1" scenario={{ slug: 'net-subnet-mask-gateway', title: 'x' }} />)
    await screen.findByTestId('netlab-console')
    expect(screen.queryByTestId('netlab-clab-toggle')).toBeNull()
    view.unmount()
    const graded = await api.getState()
    api.getState.mockResolvedValueOnce({ ...graded, graded: false, lab: null, goal: { title: 'Free play', objective: 'Explore.' } })
    render(<NetlabConsole sessionId="s2" scenario={{ slug: '', title: 'x' }} />)
    fireEvent.click(await screen.findByTestId('netlab-clab-toggle'))
    fireEvent.change(screen.getByTestId('netlab-clab-input'), { target: { value: 'name: x' } })
    fireEvent.click(screen.getByTestId('netlab-clab-import'))
    await waitFor(() => expect(api.importClab).toHaveBeenCalledWith('s2', 'name: x'))
    await waitFor(() => expect(screen.getByTestId('netlab-clab-note').textContent).toContain('not modelled'))
  })
})
