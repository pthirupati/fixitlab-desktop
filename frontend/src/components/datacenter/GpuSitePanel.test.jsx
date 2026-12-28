// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import GpuSitePanel from './GpuSitePanel'

const SITE = {
  kind: 'site', note: 'No hardware exists behind this lab.',
  racks: [{ id: 'a1', name: 'Rack A1', load_kw: 9.1, power_kw: 22, nameplate_kw: 10.2, cooling: 'air', cooling_kw: 22, over_power: false, over_cooling: false }],
  assets: [{ id: 'xe9680-01', model: 'PowerEdge XE9680', rack: 'a1', u: 10, bmc: 'iDRAC9', status: 'warning', power: 'on', sched: 'idle', gpus: 8, gpus_ok: 8, max_temp_c: 60.8, kw: 7.2, problems: ['PSU3 failed: redundancy reduced'] }],
  jobs: [{ id: 'j-501', name: 'llm-8b-finetune', state: 'RUNNING', reason: '', assets: ['xe9680-01'], gpus: 8, throughput: 1 }],
  alerts: [{ severity: 'warning', asset: 'xe9680-01', text: 'PSU3 failed: redundancy reduced' }],
  spares: { psu: 2 }, cmdb_changes: [],
  actions: [
    { name: 'site_shell', label: 'Server shell (read-only)', params: [{ name: 'asset', label: 'Unit', options: ['xe9680-01'] }, { name: 'command', label: 'Command' }] },
    { name: 'site_replace', label: 'Replace part', params: [{ name: 'asset', label: 'Unit', options: ['xe9680-01'] }, { name: 'part', label: 'Part', options: ['psu', 'cable'] }, { name: 'slot', label: 'Slot' }] },
  ],
}

describe('AI site panel', () => {
  afterEach(() => cleanup())

  it('shows racks, units, alerts and jobs from the engine snapshot', () => {
    render(<GpuSitePanel hall={SITE} call={vi.fn()} />)
    expect(screen.getByTestId('site-note').textContent).toMatch(/No hardware/)
    expect(screen.getByTestId('site-asset-xe9680-01').textContent).toMatch(/PSU3 failed/)
    expect(screen.getByTestId('site-job-j-501').getAttribute('data-state')).toBe('RUNNING')
    expect(screen.getByTestId('site-alert').textContent).toMatch(/redundancy/)
  })

  it('sends the typed parameters and shows the engine answer verbatim', async () => {
    const call = vi.fn(async () => ({ ok: true, message: 'site_shell', output: 'PS Redundancy  Redundancy Lost' }))
    render(<GpuSitePanel hall={SITE} call={call} />)
    fireEvent.change(screen.getByLabelText('Command'), { target: { value: 'racadm getsensorinfo' } })
    fireEvent.click(screen.getByTestId('site-send'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('site_shell', { asset: 'xe9680-01', command: 'racadm getsensorinfo' }))
    await waitFor(() => expect(screen.getByTestId('site-output').textContent).toMatch(/Redundancy Lost/))
  })

  it('shows a refusal as the engine worded it', async () => {
    const call = vi.fn(async () => ({ ok: false, error: 'PSU1 is healthy' }))
    render(<GpuSitePanel hall={SITE} call={call} />)
    fireEvent.change(screen.getByTestId('site-action'), { target: { value: 'site_replace' } })
    fireEvent.change(screen.getByLabelText('Slot'), { target: { value: '1' } })
    fireEvent.click(screen.getByTestId('site-send'))
    await waitFor(() => expect(screen.getByTestId('site-result').textContent).toMatch(/PSU1 is healthy/))
    expect(call).toHaveBeenCalledWith('site_replace', { asset: 'xe9680-01', part: 'psu', slot: '1' })
  })
})
