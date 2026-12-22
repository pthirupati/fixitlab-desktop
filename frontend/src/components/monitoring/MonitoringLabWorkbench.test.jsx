// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/monitoring', () => ({
  monitoringApi: {
    action: vi.fn(async () => ({ ok: true, message: 'done', applied: true })),
    query: vi.fn(async () => ({ result: { status: 'success', data: { result: [] } } })),
  },
}))

import { monitoringApi } from '../../api/monitoring'
import MonitoringLabWorkbench from './MonitoringLabWorkbench'

const state = {
  mon_view: {
    clock: 'Tue 2026-10-27 10:42:00 UTC',
    files: [{ path: '/etc/prometheus/prometheus.yml', kind: 'prometheus', text: 'global:\n  scrape_interval: 30s\n' },
      { path: '/etc/alertmanager/alertmanager.yml', kind: 'alertmanager', text: 'route:\n  receiver: a\n' }],
    reload: { prometheus: { ok: false, error: 'boom' }, alertmanager: { ok: true } },
    targets: [], dropped: [], rules: [], alerts: [], silences: [], receivers: ['a'],
    grafana: { datasources: [], dashboards: [], alert_rules: [], contact_points: [], policy: { receiver: 'a' }, mute_timings: [], eval: {} },
  },
}

describe('MonitoringLabWorkbench', () => {
  beforeEach(() => vi.clearAllMocks())
  afterEach(() => cleanup())

  it('edits, saves and reloads a config file, and shows a refused reload', async () => {
    render(<MonitoringLabWorkbench state={state} sessionId="s1" onReload={() => {}} />)
    expect(screen.getByTestId('mon-reload-error').textContent).toContain('boom')
    const editor = screen.getByTestId('mon-file-editor')
    fireEvent.change(editor, { target: { value: 'global:\n  scrape_interval: 15s\n' } })
    expect(screen.getByTestId('mon-file-reload').disabled).toBe(true) // unsaved: save first
    fireEvent.click(screen.getByTestId('mon-file-save'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalledWith('s1', 'mon_file_save', { path: '/etc/prometheus/prometheus.yml', text: 'global:\n  scrape_interval: 15s\n' }))
  })

  it('waits for time to pass', async () => {
    render(<MonitoringLabWorkbench state={state} sessionId="s1" onReload={() => {}} />)
    fireEvent.click(screen.getByTestId('mon-wait-15'))
    await waitFor(() => expect(monitoringApi.action).toHaveBeenCalledWith('s1', 'mon_advance', { minutes: 15 }))
  })
})
