// @vitest-environment jsdom
/**
 * Controls the cv-* labs depend on. Each one must call the real engine action (the backend
 * decides the outcome), never fake a result in the browser.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act, screen, fireEvent, within } from '@testing-library/react'

const api = {
  getState: vi.fn(),
  action: vi.fn(async () => ({ ok: true })),
  login: vi.fn(async () => ({ ok: true })),
  restartClientServices: vi.fn(async () => ({ ok: true, message: 'ok' })),
  expandLibrary: vi.fn(async () => ({ ok: true, message: 'ok' })),
  runRestore: vi.fn(async () => ({ ok: true, message: 'ok' })),
  runBackup: vi.fn(async () => ({ ok: true })),
}

vi.mock('../../api/commvault', () => ({ commvaultApi: api, default: api }))
vi.mock('react-hot-toast', () => ({
  default: { success: vi.fn(), error: vi.fn() },
  Toaster: () => null,
}))

const STATE = {
  session: { logged_in: true, user: 'admin' },
  summary: { commcell: 'CommCell' },
  goal: {},
  broken: {},
  clients: [
    { id: 'c1', name: 'web01', os: 'Linux', ip: '10.0.0.11', status: 'online', backup_health: 'protected', source: 'Static' },
    { id: 'c2', name: 'db01', os: 'Linux', ip: '10.0.0.12', status: 'offline', backup_health: 'overdue', source: 'Static' },
  ],
  jobs: [
    { id: 1003, kind: 'backup', subclient: 'default (db01)', type: 'Full', size_gb: 4, status: 'waiting',
      wait_reason: 'Waiting for resources: no free space on library DiskLib-01 (0 GB usable above reserve)', progress: 0 },
    { id: 1002, kind: 'backup', subclient: 'default (db01)', type: 'Full', size_gb: 4, status: 'failed',
      fail_reason: 'Failed to connect to client db01 — check that its services are running', progress: 100 },
  ],
  libraries: [
    { name: 'DiskLib-01', type: 'Disk', capacity_gb: 2000, used_gb: 1985, reserve_gb: 50, media_agent: 'MA-01' },
    { name: 'CloudLib-S3', type: 'Cloud', capacity_gb: 10000, used_gb: 2100, reserve_gb: 100, media_agent: 'MA-02' },
  ],
  recovery_points: [
    { id: 'rp-1001', client: 'web01', type: 'Full', created: '2026-10-22T10:00:00Z', copies: ['primary', 'CloudLib-S3'] },
    { id: 'rp-1000', client: 'web01', type: 'Full', created: '2026-10-22T09:00:00Z', copies: ['primary'] },
    { id: 'rp-999', client: 'db01', type: 'Full', created: '2026-10-22T08:00:00Z', copies: ['primary'] },
  ],
}

let CommvaultSimulator

async function mount() {
  await act(async () => {
    render(<CommvaultSimulator sessionId="s1" scenario={{ slug: 'cv-backup-client-offline' }} />)
  })
}

async function openTab(label) {
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: new RegExp(label, 'i') })) })
}

describe('CommvaultSimulator lab controls', () => {
  beforeEach(async () => {
    Object.values(api).forEach((f) => f.mockClear?.())
    api.getState.mockResolvedValue({ state: STATE })
    ;({ default: CommvaultSimulator } = await import('./CommvaultSimulator'))
  })
  afterEach(() => cleanup())

  it('shows the lab checklist with live task state and a per-task hint', async () => {
    api.getState.mockResolvedValue({ state: { ...STATE, goal: { title: 'db01 backup failing' }, lab: {
      done: 1, total: 2, tasks: [
        { id: 'online', text: 'Bring db01 back online', do: 'Restart its services.', done: true, detail: '' },
        { id: 'backup', text: 'Complete a backup of db01', do: 'Run a backup.', done: false, detail: 'no completed backup of db01 yet' },
      ] } } })
    await mount()
    expect(screen.getByTestId('cv-tasks-count').textContent).toBe('1/2')
    expect(screen.getByTestId('cv-task-online').getAttribute('data-done')).toBe('true')
    const open = screen.getByTestId('cv-task-backup')
    expect(open.textContent).toMatch(/no completed backup of db01 yet/)
    expect(screen.getByTestId('cv-hint-backup').textContent).toMatch(/Run a backup/)
    expect(screen.queryByTestId('cv-hint-online')).toBeNull()
  })

  it('offers Restart services only for an offline client and calls the engine action', async () => {
    await mount()
    const buttons = screen.getAllByRole('button', { name: /restart services/i })
    expect(buttons).toHaveLength(1)
    await act(async () => { fireEvent.click(buttons[0]) })
    expect(api.restartClientServices).toHaveBeenCalledWith('s1', 'db01')
  })

  it('shows why a job is waiting and why a job failed', async () => {
    await mount()
    await openTab('Job Controller')
    expect(screen.getByTestId('job-wait-1003').textContent).toMatch(/DiskLib-01/)
    expect(screen.getByTestId('job-fail-1002').textContent).toMatch(/Failed to connect to client db01/)
  })

  it('offers Add mount path on disk libraries only', async () => {
    await mount()
    await openTab('Libraries')
    const buttons = screen.getAllByRole('button', { name: /add mount path/i })
    expect(buttons).toHaveLength(1)
    await act(async () => { fireEvent.click(buttons[0]) })
    expect(api.expandLibrary).toHaveBeenCalledWith('s1', 'DiskLib-01', 500)
  })

  it('restores the latest point from the primary copy by default', async () => {
    await mount()
    const row = screen.getByText('web01').closest('tr')
    await act(async () => { fireEvent.click(within(row).getByRole('button', { name: /restore/i })) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /restore latest backup/i })) })
    expect(api.runRestore).toHaveBeenCalledWith('s1', 'web01', { copy: 'primary' })
  })

  it('lets the learner pick a recovery point and copy, listing only that client\'s points', async () => {
    await mount()
    const row = screen.getByText('web01').closest('tr')
    await act(async () => { fireEvent.click(within(row).getByRole('button', { name: /restore/i })) })
    const [copySelect, pointSelect] = screen.getAllByRole('combobox')
    expect(Array.from(copySelect.options).map((o) => o.value)).toEqual(['primary', 'CloudLib-S3'])
    expect(Array.from(pointSelect.options).map((o) => o.value)).toEqual(['', 'rp-1001', 'rp-1000'])
    await act(async () => { fireEvent.change(copySelect, { target: { value: 'CloudLib-S3' } }) })
    await act(async () => { fireEvent.change(pointSelect, { target: { value: 'rp-1001' } }) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /restore selected point/i })) })
    expect(api.runRestore).toHaveBeenCalledWith('s1', 'web01', { copy: 'CloudLib-S3', recovery_point: 'rp-1001' })
  })
})
