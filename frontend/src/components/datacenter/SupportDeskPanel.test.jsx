// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/datacenter', () => {
  const fn = () => vi.fn(() => Promise.resolve({ ok: true, message: 'ok' }))
  return {
    datacenterApi: {
      supportRunEpsa: fn(), supportOpenCase: fn(), supportAttachDiagnostics: fn(), supportDispatchPart: fn(), supportReceivePart: fn(),
      supportPrechecks: fn(), supportReplacePart: fn(), supportPostchecks: fn(), supportClearSel: fn(), supportCloseCase: fn(),
      supportUpdateFirmware: fn(), supportCrashCart: fn(), supportIdracSettings: fn(), supportBmcProbe: fn(), supportBmcReset: fn(),
      supportCmdbAudit: fn(), supportCmdbSync: fn(), bmcLogin: fn(), bmcLogout: fn(),
    },
  }
})
import { datacenterApi as api } from '../../api/datacenter'
import SupportDeskPanel, { partList } from './SupportDeskPanel'

const SRV = {
  id: 'srv-1', hostname: 'web-prod-02', vendor: 'Dell', model: 'R750', rack: 'R01', u_slot: 14, power_state: 'on', service_tag: 'T0UX1PC',
  bmc: { session: { authenticated: false }, network: { ipv4: '10.90.0.21', netmask: '255.255.255.0', gateway: '10.90.0.1', vlan: 90, mode: 'Dedicated' }, login_hint: 'root / calvin' },
  inventory: { firmware: { bios: '2.12.0', bmc: '6.10.30.00' }, parts: [{ part_id: 'PSU1', kind: 'psu', serial: 'CN1' }, { part_id: 'PSU2', kind: 'psu', serial: 'CNOLD' }] },
  support: {
    parts: { PSU1: { id: 'PSU1', kind: 'psu', serial: 'CN1' }, PSU2: { id: 'PSU2', kind: 'psu', serial: 'CNOLD' } },
    epsa_runs: [{ id: 'EPSA-0001', suite: 'Power', result: 'FAIL', findings: [{ part: 'PSU2', serial: 'CNOLD', status: 'FAIL', detail: 'no output' }] }],
    fw_log: [], probes: [],
  },
}
const mkCase = (status, extra = {}) => ({
  id: 'SR1', asset_id: 'srv-1', hostname: 'web-prod-02', service_tag: 'T0UX1PC', symptom: 'psu_failure', severity: 'Sev2', status,
  history: ['open', 'diagnostics_attached', 'part_dispatched', 'part_received', 'prechecks_done', 'part_replaced', 'postchecks_passed', 'closed']
    .slice(0, ['open', 'diagnostics_attached', 'part_dispatched', 'part_received', 'prechecks_done', 'part_replaced', 'postchecks_passed', 'closed'].indexOf(status) + 1)
    .map((s, i) => ({ seq: i, status: s })),
  diagnostics: null, dispatch: null, prechecks: null, replacement: null, postchecks: null, ...extra,
})
const call = vi.fn((fn) => fn())

function mount(cases, supExtra = {}, srv = SRV) {
  return render(<SupportDeskPanel sessionId="sid" servers={[srv]} support={{ cases, refusals: [], mgmt: { jump_host: 'jump' }, ...supExtra }}
    fixedAssetId="srv-1" call={call} />)
}

describe('support desk', () => {
  beforeEach(() => { vi.clearAllMocks() })
  afterEach(() => cleanup())

  it('opens a case with the typed tag and symptom, never a pre-filled tag', async () => {
    mount([])
    expect(screen.getByTestId('support-no-cases')).toBeTruthy()
    expect(screen.getByLabelText('Service tag').value).toBe('')
    fireEvent.change(screen.getByLabelText('Service tag'), { target: { value: 'T0UX1PC' } })
    fireEvent.click(screen.getByTestId('support-open-case'))
    await waitFor(() => expect(api.supportOpenCase).toHaveBeenCalledWith('sid', { asset_id: 'srv-1', service_tag: 'T0UX1PC', symptom: 'psu_failure', note: '' }))
  })

  it('shows the case timeline with the reached states', () => {
    mount([mkCase('part_dispatched', { dispatch: { part_id: 'PSU2', part_number: 'SIM-PSU', ship_serial: 'SLIP123', status: 'shipped' } })])
    const tl = screen.getByTestId('support-timeline-SR1')
    expect(tl.querySelector('[data-state="part_dispatched"]').getAttribute('data-current')).toBe('true')
    expect(tl.querySelector('[data-state="diagnostics_attached"]').getAttribute('data-done')).toBe('true')
    expect(tl.querySelector('[data-state="closed"]').getAttribute('data-done')).toBe('false')
    expect(screen.getByTestId('support-slip-SR1').textContent).toMatch(/SLIP123/)
  })

  it('drives each case step with what the operator typed', async () => {
    const { rerender } = mount([mkCase('open')])
    fireEvent.click(screen.getByTestId('support-attach-SR1'))
    await waitFor(() => expect(api.supportAttachDiagnostics).toHaveBeenCalledWith('sid', 'SR1', ''))

    const again = (c) => rerender(<SupportDeskPanel sessionId="sid" servers={[SRV]} support={{ cases: [c], refusals: [] }} fixedAssetId="srv-1" call={call} />)
    again(mkCase('diagnostics_attached'))
    fireEvent.change(screen.getByLabelText('Part to dispatch'), { target: { value: 'PSU2' } })
    fireEvent.click(screen.getByTestId('support-dispatch-SR1'))
    await waitFor(() => expect(api.supportDispatchPart).toHaveBeenCalledWith('sid', 'SR1', 'PSU2'))

    again(mkCase('part_dispatched', { dispatch: { part_id: 'PSU2', part_number: 'P', ship_serial: 'SLIP123', status: 'shipped' } }))
    expect(screen.getByLabelText('Serial on the part label').value).toBe('')
    fireEvent.change(screen.getByLabelText('Serial on the part label'), { target: { value: 'SLIP123' } })
    fireEvent.click(screen.getByTestId('support-receive-SR1'))
    await waitFor(() => expect(api.supportReceivePart).toHaveBeenCalledWith('sid', 'SR1', 'SLIP123'))

    again(mkCase('part_received'))
    fireEvent.change(screen.getByLabelText('Service tag read from the chassis'), { target: { value: 'T0UX1PC' } })
    fireEvent.click(screen.getByTestId('support-prechecks-run-SR1'))
    await waitFor(() => expect(api.supportPrechecks).toHaveBeenCalledWith('sid', 'SR1', 'T0UX1PC'))

    again(mkCase('prechecks_done'))
    fireEvent.change(screen.getByLabelText('Slot being replaced'), { target: { value: 'PSU2' } })
    fireEvent.change(screen.getByLabelText('Serial of the part you pulled'), { target: { value: 'CNOLD' } })
    fireEvent.click(screen.getByTestId('support-replace-SR1'))
    await waitFor(() => expect(api.supportReplacePart).toHaveBeenCalledWith('sid', 'SR1', 'PSU2', 'CNOLD'))

    again(mkCase('part_replaced'))
    fireEvent.click(screen.getByTestId('support-clear-sel-SR1'))
    await waitFor(() => expect(api.supportClearSel).toHaveBeenCalledWith('sid', 'srv-1'))
    fireEvent.click(screen.getByTestId('support-postchecks-run-SR1'))
    await waitFor(() => expect(api.supportPostchecks).toHaveBeenCalledWith('sid', 'SR1'))

    again(mkCase('postchecks_passed'))
    expect(screen.getByTestId('support-close-SR1').disabled).toBe(true)
    fireEvent.click(screen.getByTestId('support-case-cmdb-sync-SR1'))
    await waitFor(() => expect(api.supportCmdbSync).toHaveBeenCalledWith('sid', 'srv-1'))
    fireEvent.change(screen.getByLabelText('Resolution note'), { target: { value: 'Replaced PSU2, post-checks passed' } })
    fireEvent.click(screen.getByTestId('support-close-SR1'))
    await waitFor(() => expect(api.supportCloseCase).toHaveBeenCalledWith('sid', 'SR1', 'Replaced PSU2, post-checks passed'))
  })

  it('prints a refusal verbatim and lists the check results', async () => {
    const msg = 'Prechecks failed: the service tag you read from the chassis does not match the case: wrong server'
    call.mockImplementationOnce(async () => ({ ok: false, error: msg }))
    mount([mkCase('part_received', { prechecks: { passed: false, checks: [{ name: 'chassis service tag', ok: false, detail: 'wrong server' }] } })],
      { refusals: [{ seq: 3, error: 'earlier refusal text' }] })
    fireEvent.change(screen.getByLabelText('Service tag read from the chassis'), { target: { value: 'WRONG' } })
    fireEvent.click(screen.getByTestId('support-prechecks-run-SR1'))
    await waitFor(() => expect(screen.getByTestId('support-last-result-text').textContent).toBe(msg))
    expect(screen.getByTestId('support-last-result').getAttribute('data-ok')).toBe('false')
    expect(screen.getByTestId('support-prechecks-SR1').textContent).toMatch(/FAIL chassis service tag/)
    expect(screen.getByTestId('support-refusals').textContent).toMatch(/earlier refusal text/)
  })

  it('runs ePSA, firmware update, crash cart, settings, probe, reset and CMDB audit/sync', async () => {
    api.supportCmdbAudit.mockResolvedValueOnce({ ok: true, message: 'x', drift: [{ asset_id: 'srv-1', hostname: 'web-prod-02', part_id: 'PSU2', type: 'serial_mismatch', discovered: 'CNNEW', cmdb: 'CNOLD' }] })
    mount([])
    expect(screen.getByTestId('support-epsa-EPSA-0001').textContent).toMatch(/PSU2 serial CNOLD/)
    fireEvent.change(screen.getByTestId('support-epsa-suite'), { target: { value: 'Power' } })
    fireEvent.click(screen.getByTestId('support-epsa-run'))
    await waitFor(() => expect(api.supportRunEpsa).toHaveBeenCalledWith('sid', 'srv-1', 'Power'))

    fireEvent.change(screen.getByLabelText('Firmware version'), { target: { value: '6.10.30.00' } })
    fireEvent.click(screen.getByTestId('support-fw-update'))
    await waitFor(() => expect(api.supportUpdateFirmware).toHaveBeenCalledWith('sid', 'srv-1', 'BMC', '6.10.30.00', 'idrac', false))

    fireEvent.click(screen.getByTestId('support-cart-connect'))
    await waitFor(() => expect(api.supportCrashCart).toHaveBeenCalledWith('sid', 'srv-1', 'connect'))
    fireEvent.change(screen.getByLabelText('iDRAC ipv4'), { target: { value: '10.90.0.31' } })
    fireEvent.click(screen.getByTestId('support-idrac-apply'))
    await waitFor(() => expect(api.supportIdracSettings).toHaveBeenCalledWith('sid', 'srv-1', { ipv4: '10.90.0.31', mode: 'Dedicated' }))
    fireEvent.click(screen.getByTestId('support-bmc-probe'))
    await waitFor(() => expect(api.supportBmcProbe).toHaveBeenCalledWith('sid', 'srv-1'))
    fireEvent.click(screen.getByTestId('support-bmc-reset'))
    await waitFor(() => expect(api.supportBmcReset).toHaveBeenCalledWith('sid', 'srv-1'))

    fireEvent.click(screen.getByTestId('support-cmdb-audit'))
    await waitFor(() => expect(screen.getByTestId('support-cmdb-drift').textContent).toMatch(/PSU2: serial_mismatch/))
    fireEvent.click(screen.getByTestId('support-cmdb-sync'))
    await waitFor(() => expect(api.supportCmdbSync).toHaveBeenCalledWith('sid', 'srv-1', {}))
  })

  it('iDRAC sign-in sends typed credentials; no password is pre-filled', async () => {
    mount([])
    expect(screen.getByLabelText('iDRAC password').value).toBe('')
    expect(screen.getByTestId('support-idrac-login').disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('iDRAC password'), { target: { value: 'typed' } })
    fireEvent.click(screen.getByTestId('support-idrac-login'))
    await waitFor(() => expect(api.bmcLogin).toHaveBeenCalledWith('sid', 'srv-1', 'root', 'typed'))
  })

  it('flags CMDB serial drift in the parts table and falls back to CMDB records when the iDRAC list is empty', () => {
    const srv = { ...SRV, inventory: { ...SRV.inventory, parts: [{ part_id: 'PSU1', kind: 'psu', serial: 'CN1' }, { part_id: 'PSU2', kind: 'psu', serial: 'STALE' }] } }
    mount([], {}, srv)
    const rows = screen.getByTestId('support-parts').querySelectorAll('tbody tr')
    expect(Array.from(rows).map((r) => r.getAttribute('data-drift'))).toEqual(['false', 'true'])
    expect(partList({ inventory: { parts: [{ part_id: 'A1', kind: 'dimm', serial: 'S' }] } })[0].id).toBe('A1')
  })
})
