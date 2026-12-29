// @vitest-environment jsdom
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/nmap', () => ({
  nmapApi: { getState: vi.fn(), scan: vi.fn(), action: vi.fn(), release: vi.fn() },
}))
vi.mock('../lab/LabChromeBar', () => ({ LabChromeControls: () => null }))

import { nmapApi } from '../../api/nmap'
import NmapSimulator from './NmapSimulator'

const base = {
  inventory: { subnet: '10.10.10.0/24', gateway: '10.10.10.1', scanner_ip: '10.10.10.250', firewall: null, discovered_hosts: [{ ip: '10.10.10.10', ports: [] }] },
  summary: { hosts_discovered: 0, hosts_total: null, open_ports_found: 0, versions_found: 0, scans_run: 0 },
  nse_catalog: [{ name: 'http-title', categories: ['default', 'safe'], desc: 'Shows the title' }],
  findings: [], incidents: [], scope_violations: [], pending_transitions: [], scan_log: [], events: [],
}
const graded = {
  ...base, graded: true,
  goal: { title: 'web01 audit', objective: 'Find what else listens.' },
  scope: { include: ['10.10.10.10'], exclude: ['10.10.10.200-210'] },
  policy: { sudo_allowed: true, budget_seconds: 600, scan_seconds: 12 },
  lab: { done: 1, total: 3, tasks: [
    { id: 'full', text: 'Scan every TCP port', done: true, detail: '' },
    { id: 'find', text: 'Find the unapproved port', done: false, detail: 'no scan has shown it', do: 'Use -p-' },
    { id: 'finding', text: 'Record the finding', done: false, detail: 'record it' },
  ] },
  lab_limitations: ['A training model of nmap.'],
}
const freePlay = { ...base, graded: false, goal: { title: 'Free-play scanning lab', objective: 'explore' }, scope: null, policy: { sudo_allowed: true } }
const scanResult = { ok: true, scan: { command: 'nmap -p- 10.10.10.10', scan_type: 'port_scan', hosts: [], hosts_up: 0, addresses_scanned: 1, summary: 'Nmap done', caps: {}, duration: 1, host_count: 1, port_count: 3, output: 'Starting Nmap 7.95\nNmap done: 1 IP address (0 hosts up)' } }

describe('Nmap console', () => {
  beforeEach(() => { nmapApi.getState.mockResolvedValue(graded); nmapApi.scan.mockResolvedValue(scanResult); nmapApi.action.mockResolvedValue({ ok: true, message: 'Finding #1 recorded' }) })
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  const open = async (st = graded) => {
    nmapApi.getState.mockResolvedValue(st)
    render(<NmapSimulator sessionId="s1" scenario={{ slug: 'nmap-enumerate-open-ports', title: 'web01' }} />)
    await screen.findByText(/Nmap scanner/)
    await waitFor(() => expect(nmapApi.getState).toHaveBeenCalled())
  }

  it('shows the task checklist, the rules of engagement and no one-click shortcuts in a graded lab', async () => {
    await open()
    expect(await screen.findByTestId('nmap-lab-tasks')).toBeTruthy()
    expect(screen.getByTestId('nmap-tasks-count').textContent).toBe('1/3')
    expect(screen.getByTestId('nmap-task-full').getAttribute('data-done')).toBe('true')
    expect(screen.getByTestId('nmap-task-find').getAttribute('data-done')).toBe('false')
    const roe = await screen.findByTestId('nmap-roe')
    expect(roe.textContent).toContain('10.10.10.10')
    expect(roe.textContent).toContain('10.10.10.200-210')
    expect(roe.textContent).toContain('600s')
    expect(screen.queryByRole('button', { name: /Reset/ })).toBeNull()
  })

  it('does not pre-fill a target in a graded lab (the scope is the learner\'s to respect)', async () => {
    await open()
    expect(screen.getByTestId('nmap-command').value).toContain('<targets>')
  })

  it('sends the typed nmap command line exactly as written', async () => {
    await open()
    const input = screen.getByTestId('nmap-command')
    fireEvent.change(input, { target: { value: 'sudo nmap -p- -T4 10.10.10.10' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(nmapApi.scan).toHaveBeenCalledWith('s1', { command: 'sudo nmap -p- -T4 10.10.10.10' }))
  })

  it('builder chips rebuild the command line and the sudo chip is disabled when the account has no sudo', async () => {
    await open({ ...graded, policy: { sudo_allowed: false } })
    const chip = screen.getByTitle(/no sudo/i)
    expect(chip.disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: '-sU' }))
    expect(screen.getByTestId('nmap-command').value).toContain('-sU')
  })

  it('shows the text a shell line answers with', async () => {
    nmapApi.scan.mockResolvedValue({ ok: true, scan: null, shell_output: '10.10.10.71\n10.10.10.72', command: 'cat targets.txt' })
    await open()
    const input = screen.getByTestId('nmap-command')
    fireEvent.change(input, { target: { value: 'cat targets.txt' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    const out = await screen.findByTestId('nmap-shell-output')
    expect(out.textContent).toContain('$ cat targets.txt')
    expect(out.textContent).toContain('10.10.10.72')
  })

  it('shows the engine\'s refusal instead of a result when a command is rejected', async () => {
    nmapApi.scan.mockResolvedValue({ ok: false, error: 'nmap option -sX (Xmas scans) is not supported by this lab environment.' })
    await open()
    const input = screen.getByTestId('nmap-command')
    fireEvent.change(input, { target: { value: 'nmap -sX 10.10.10.10' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(await screen.findByText(/not supported by this lab environment/)).toBeTruthy()
  })

  it('records a finding through the report form and shows the engine message', async () => {
    await open()
    fireEvent.change(screen.getByTestId('nmap-f-host'), { target: { value: '10.10.10.10' } })
    fireEvent.change(screen.getByTestId('nmap-f-port'), { target: { value: '6379' } })
    fireEvent.change(screen.getByTestId('nmap-f-service'), { target: { value: 'redis' } })
    fireEvent.change(screen.getByTestId('nmap-f-risk'), { target: { value: 'critical' } })
    fireEvent.click(screen.getByTestId('nmap-f-record'))
    await waitFor(() => expect(nmapApi.action).toHaveBeenCalledWith('s1', 'record_finding',
      expect.objectContaining({ host: '10.10.10.10', port: '6379', proto: 'tcp', state: 'open', service: 'redis', risk: 'critical' })))
    expect((await screen.findByTestId('nmap-f-msg')).textContent).toContain('Finding #1 recorded')
  })

  it('a host-level finding sends no port and no state', async () => {
    await open()
    fireEvent.change(screen.getByTestId('nmap-f-host'), { target: { value: '10.10.10.66' } })
    fireEvent.change(screen.getByTestId('nmap-f-service'), { target: { value: 'unmanaged raspberry pi' } })
    fireEvent.click(screen.getByTestId('nmap-f-record'))
    await waitFor(() => expect(nmapApi.action).toHaveBeenCalledWith('s1', 'record_finding', expect.objectContaining({ port: '', state: '' })))
  })

  it('removes a recorded finding', async () => {
    await open({ ...graded, findings: [{ id: 7, host: '10.10.10.10', port: 6379, proto: 'tcp', state: 'open', service: 'redis', risk: 'high' }] })
    fireEvent.click(await screen.findByRole('button', { name: 'Remove finding 7' }))
    await waitFor(() => expect(nmapApi.action).toHaveBeenCalledWith('s1', 'remove_finding', { id: 7 }))
  })

  it('free-play keeps the subnet pre-filled and the Reset button, with no checklist', async () => {
    await open(freePlay)
    await waitFor(() => expect(screen.getByTestId('nmap-command').value).toContain('10.10.10.0/24'))
    expect(screen.getByRole('button', { name: /Reset/ })).toBeTruthy()
    expect(screen.queryByTestId('nmap-lab-tasks')).toBeNull()
  })

  it('lists only the NSE scripts the lab models', async () => {
    await open()
    fireEvent.click(screen.getByRole('button', { name: 'Tools' }))
    fireEvent.click(await screen.findByText('NSE Scripts Browser'))
    expect(await screen.findByText('http-title.nse')).toBeTruthy()
    expect(screen.queryByText('vulners.nse')).toBeNull()
  })
})
