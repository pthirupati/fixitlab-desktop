// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'

vi.mock('../../api/soc', () => ({ socApi: { action: vi.fn(() => Promise.resolve({ ok: true })) } }))

import { socApi } from '../../api/soc'
import { ReportTable, isReport, renderSocSurfacePage } from './SocSurfaces'

const run = (fn) => fn()
const page = (nav, st) => render(renderSocSurfacePage({ nav, st, sessionId: 's1', busy: false, run }))

describe('SOC surfaces', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it('tells a statistics result from a list of events', () => {
    expect(isReport([{ user: 'a', count: 2 }])).toBe(true)
    expect(isReport([{ message: 'x', host: 'h' }])).toBe(false)
    expect(isReport([])).toBe(false)
    render(<ReportTable rows={[{ user: 'carol', count: 7 }]} />)
    expect(screen.getByText('carol')).toBeTruthy()
  })

  it('sends one firewall command line to the engine', () => {
    page('firewall', { panos: { mode: 'configure', console: [], running: [] } })
    fireEvent.change(screen.getByLabelText('Firewall command'), { target: { value: 'commit' } })
    fireEvent.click(screen.getByRole('button', { name: 'Run' }))
    expect(socApi.action).toHaveBeenCalledWith('s1', 'panos_cli', { line: 'commit' })
  })

  it('names the approver it sends, and offers no page for other sections', () => {
    page('pam', { pam_targets: [], pam_requests: [{ id: 'REQ-1001', user: 'analyst', target: 'T', reason: 'r', status: 'Pending' }] })
    fireEvent.change(screen.getByLabelText('Approver'), { target: { value: 'lead' } })
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(socApi.action).toHaveBeenCalledWith('s1', 'pam_decide', { id: 'REQ-1001', decision: 'approve', approver: 'lead' })
    expect(renderSocSurfacePage({ nav: 'alerts', st: {} })).toBeNull()
  })

  it('draws the map and the heatmap from engine data', () => {
    page('overview', { surfaces: { threat_map: { site: { name: 'HQ', lat: 1, lon: 1 }, points: [{ ip: '203.0.113.9', place: 'x', lat: 2, lon: 2, alerts: 1, events: 1 }] }, heatmap: [{ technique: 'T1110', count: 3, rules: ['CR-001'] }], feed: [] } })
    expect(screen.getByRole('img', { name: /Threat map/ })).toBeTruthy()
    expect(screen.getByTestId('soc-heatmap').textContent).toContain('T1110')
  })
})
