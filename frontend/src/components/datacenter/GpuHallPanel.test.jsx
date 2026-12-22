// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import GpuHallPanel from './GpuHallPanel'

const HALL = {
  modelled: true, note: 'No GPU hall exists behind this lab. Modelled.',
  racks: [{ id: 'gr01', name: 'GPU Hall B / R01', load_kw: 5.5, pdu_kw: 22, pdu_pct: 25.1, cooling_kw: 20, cooling_pct: 27.6, inlet_c: 26, over_pdu: false, over_cooling: false },
    { id: 'gr02', name: 'GPU Hall B / R02', load_kw: 15.2, pdu_kw: 14.5, pdu_pct: 105.3, cooling_kw: 13.5, cooling_pct: 113.1, inlet_c: 28, over_pdu: true, over_cooling: true }],
  nodes: [
    { id: 'dgx-01', rack: 'gr01', u: 10, power: 'on', sched: 'idle', sled: 'in', gpus_ok: 8, gpus: 8, max_temp_c: 36.5, kw: 2.4, nvlink_active: true, fw_skew: [], baseboard: 'B1', driver: '550', fabric_manager: { installed: '550', running: true } },
    { id: 'dgx-02', rack: 'gr01', u: 20, power: 'on', sched: 'idle', sled: 'in', gpus_ok: 7, gpus: 8, max_temp_c: 36.5, kw: 2.3, nvlink_active: false, fw_skew: ['gpu_vbios 96.00.89 behind fleet'], baseboard: 'B2', driver: '550', fabric_manager: { installed: '549', running: false } },
  ],
  faults: [{ node: 'dgx-02', gpu: 3, kind: 'fell_off_bus', xid: 79, severity: 'critical', action: 'reboot the node', jobs: [] }],
  jobs: [{ id: 'j-4101', name: 'llm-70b-pretrain', state: 'FAILED', prod: true, gpus: 16, nodes: ['dgx-01', 'dgx-02'], throughput: 0, fail_reason: 'XID 79 on dgx-02 GPU3' }],
  totals: { gpus: 16, gpus_ok: 15, jobs_running: 0, jobs_failed: 1, load_kw: 20.7, faults: 1 },
}
const call = vi.fn(async () => ({ ok: true, message: 'done', output: '' }))
const mount = () => render(<GpuHallPanel hall={HALL} call={call} />)

describe('GPU hall panel', () => {
  beforeEach(() => call.mockClear())
  afterEach(() => cleanup())

  it('renders racks, 8 GPU cells per node, the faulted GPU, NVLink and fabric manager status, jobs and totals', () => {
    mount()
    expect(screen.getByTestId('gpu-hall-note').textContent).toMatch(/No GPU hall exists/)
    expect(screen.getByTestId('gpu-rack-gr02').textContent).toMatch(/PDU 105.3% of 14.5 kW OVER/)
    expect(screen.getByTestId('gpu-node-dgx-01').querySelectorAll('[data-testid^="gpu-cell-"]')).toHaveLength(8)
    expect(screen.getByTestId('gpu-cell-dgx-02-3').getAttribute('data-fault')).toBe('fell_off_bus')
    expect(screen.getByTestId('gpu-cell-dgx-02-2').getAttribute('data-fault')).toBe('')
    expect(screen.getByTestId('gpu-nvlink-dgx-02').textContent).toMatch(/DEGRADED/)
    expect(screen.getByTestId('gpu-nvlink-dgx-01').textContent).toMatch(/all links active/)
    expect(screen.getByTestId('gpu-node-dgx-02').textContent).toMatch(/fabric manager NOT running/)
    expect(screen.getByTestId('gpu-skew-dgx-02').textContent).toMatch(/behind fleet/)
    expect(screen.getByTestId('gpu-fault').textContent).toMatch(/XID 79/)
    expect(screen.getByTestId('gpu-job-j-4101').getAttribute('data-state')).toBe('FAILED')
    expect(screen.getByTestId('gpu-totals').textContent).toMatch(/GPUs 15\/16/)
  })

  it('has no fix-it or fault-injection shortcut', () => {
    mount()
    for (const bad of ['clear_fault', 'inject_fault', 'set_health', 'heal_gpu', 'fix_all']) {
      expect(screen.queryByTestId(`gpu-act-${bad}`)).toBeNull()
    }
  })

  it('sends the selected node and the typed parameters', async () => {
    mount()
    fireEvent.change(screen.getByTestId('gpu-node-select'), { target: { value: 'dgx-02' } })
    fireEvent.change(screen.getByLabelText('Drain reason'), { target: { value: 'xid79 gpu3' } })
    fireEvent.click(screen.getByTestId('gpu-act-drain_node'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('drain_node', { node: 'dgx-02', reason: 'xid79 gpu3' }))
    fireEvent.click(screen.getByTestId('gpu-act-power_cycle_node'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('power_cycle_node', { node: 'dgx-02' }))
    fireEvent.change(screen.getByLabelText('DCGM diag level'), { target: { value: '2' } })
    fireEvent.click(screen.getByTestId('gpu-act-dcgm_diag'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('dcgm_diag', { node: 'dgx-02', level: 2 }))
    fireEvent.click(screen.getByTestId('gpu-act-requeue_job-j-4101'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('requeue_job', { job: 'j-4101' }))
    fireEvent.change(screen.getByLabelText('Firmware version'), { target: { value: '96.00.9F.00.01' } })
    fireEvent.click(screen.getByTestId('gpu-act-flash_firmware'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('flash_firmware', { node: 'dgx-02', component: 'gpu_vbios', version: '96.00.9F.00.01' }))
    fireEvent.change(screen.getByLabelText('Fabric manager operation'), { target: { value: 'start' } })
    fireEvent.click(screen.getByTestId('gpu-act-fabric_manager'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('fabric_manager', { node: 'dgx-02', op: 'start' }))
    fireEvent.change(screen.getByLabelText('Power limit watts'), { target: { value: '560' } })
    fireEvent.click(screen.getByTestId('gpu-act-set_power_limit'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('set_power_limit', { node: 'dgx-02', gpu: 'all', watts: 560 }))
    fireEvent.click(screen.getByTestId('gpu-act-rack_power-gr02'))
    await waitFor(() => expect(call).toHaveBeenCalledWith('rack_power', { rack: 'gr02' }))
  })

  it('shows a refusal exactly as the engine worded it, and read-only output in the console', async () => {
    const refusal = 'modelled policy: drain the node before resetting GPUs on an NVSwitch (HGX) system'
    call.mockImplementationOnce(async () => ({ ok: false, error: refusal }))
    mount()
    fireEvent.click(screen.getByTestId('gpu-act-gpu_reset'))
    await waitFor(() => expect(screen.getByTestId('gpu-last-result-text').textContent).toBe(refusal))
    expect(screen.getByTestId('gpu-last-result').getAttribute('data-ok')).toBe('false')

    call.mockImplementationOnce(async () => ({ ok: true, message: 'xid log', output: 't=3 GPU3 XID 79 (GPU has fallen off the bus) -> reboot the node' }))
    fireEvent.click(screen.getByTestId('gpu-act-xid_log'))
    await waitFor(() => expect(screen.getByTestId('gpu-output').textContent).toMatch(/XID 79 \(GPU has fallen off the bus\)/))
    expect(screen.getByTestId('gpu-last-result').getAttribute('data-ok')).toBe('true')
  })

  it('renders nothing without a hall', () => {
    const { container } = render(<GpuHallPanel hall={null} call={call} />)
    expect(container.textContent).toBe('')
  })
})

const HERE = path.dirname(fileURLToPath(import.meta.url))
// Every engine action a fix uses must have a caller in the frontend (no API-only steps).
const SRC = path.resolve(HERE, '..', '..')
function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) walk(p, out)
    else if (/\.(jsx?|tsx?)$/.test(e.name) && !/\.test\./.test(e.name)) out.push(p)
  }
  return out
}
const CORPUS = walk(SRC).map((f) => fs.readFileSync(f, 'utf8')).join('\n')

describe('frontend callers for the engine actions', () => {
  const GPU = ['drain_node', 'undrain_node', 'requeue_job', 'gpu_reset', 'power_cycle_node', 'power_off_node', 'power_on_node', 'loto', 'release_loto',
    'pull_sled', 'insert_sled', 'replace_baseboard', 'tag_rma', 'flash_firmware', 'fabric_manager', 'replace_fan', 'set_power_limit', 'persist_power_limit',
    'dcgm_health', 'dcgm_diag', 'xid_log', 'nvlink_status', 'fw_inventory', 'job_impact', 'rack_power', 'topology', 'status']
  const SUPPORT = ['support_open_case', 'support_attach_diagnostics', 'support_dispatch_part', 'support_receive_part', 'support_prechecks',
    'support_replace_part', 'support_postchecks', 'support_clear_sel', 'support_close_case', 'support_run_epsa', 'support_update_firmware',
    'support_crash_cart', 'support_idrac_settings', 'support_bmc_probe', 'support_bmc_reset', 'support_cmdb_audit', 'support_cmdb_sync']
  const panel = fs.readFileSync(path.join(HERE, 'GpuHallPanel.jsx'), 'utf8')
  const api = fs.readFileSync(path.resolve(SRC, 'api', 'datacenter.js'), 'utf8')
  const desk = fs.readFileSync(path.join(HERE, 'SupportDeskPanel.jsx'), 'utf8')
  it.each(GPU)('GPU action %s is sent by GpuHallPanel', (a) => {
    expect(panel).toContain(`'${a}'`)
  })
  it.each(SUPPORT)('support action %s is defined in the API client', (a) => {
    expect(api).toContain(`'${a}'`)
  })
  it('every support API helper is called by the support desk', () => {
    const helpers = [...api.matchAll(/^\s{2}(support[A-Za-z]+)\(/gm)].map((m) => m[1])
    expect(helpers).toHaveLength(SUPPORT.length)
    for (const h of helpers) expect(desk).toContain(`datacenterApi.${h}(`)
  })
  it('the simulator mounts both panels', () => {
    expect(CORPUS).toContain('<SupportDeskPanel')
    expect(CORPUS).toContain('<GpuHallPanel')
  })
})
