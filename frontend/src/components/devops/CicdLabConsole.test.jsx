// @vitest-environment jsdom
/** Graded CI/CD and GitOps console: every control sends the real engine action, the checklist is shown, nothing fixes a lab in the
 *  browser, and non-graded sessions keep the pipeline player. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'

const { api } = vi.hoisted(() => {
  const view = {
    repo: { name: 'fixitlab/app', default_branch: 'main', branches: { main: { head: 'abc1234', files: {
      '.github/workflows/ci.yml': 'name: CI\non: push\njobs: {}\n', 'jest.config.json': '{}\n' }, log: [
      { sha: 'abc1234', parent: 'def5678', message: 'ci: tweak', author: 'alice', changed: [], reverts: '' },
      { sha: 'def5678', parent: '', message: 'initial', author: 'alice', changed: [], reverts: '' }] } } },
    runs: [{ id: 7, number: 3, attempt: 1, workflow: 'CI', path: '.github/workflows/ci.yml', sha: 'abc1234', branch: 'main', event: 'push', actor: 'alice',
      status: 'completed', conclusion: 'failure', invalid: '', logs_deleted: false, created: '2026-10-14T18:00:00Z', message: 'ci: tweak',
      jobs: [{ id: 'test', name: 'test', status: 'completed', conclusion: 'failure', needs: [], environment: '', waiting_for: null, permissions: {},
        steps: [{ name: 'npm test', conclusion: 'failure', lines: ['FAIL tests/cart.test.js', '##[error]Process completed with exit code 1.'] }] },
      { id: 'deploy', name: 'deploy', status: 'waiting', conclusion: null, needs: ['test'], environment: 'production', waiting_for: 'production', permissions: {}, steps: [] }] }],
    settings: { secrets: [{ name: 'REGISTRY_TOKEN', scope: 'repository', updated: 'x' }], variables: [], workflow_permissions: 'read',
      environments: { production: { reviewers: ['bob'], url: '' } }, branch_protection: { main: { required_checks: ['build'], required_reviews: 1, dismiss_stale_reviews: true } } },
    caches: [{ id: 4, key: 'Linux-node-modules', paths: ['node_modules'], created: 'x', branch: 'main' }],
    registry: { 'registry.fixitlab.local/app': [{ tag: '1.0', digest: 'sha256:aa', built_from: 'abc' }] },
    tokens: [{ id: 'tok-1', host: 'registry.fixitlab.local', user: 'ci-bot', name: 'ci-push', active: true, created: 'x' }], reveal: null,
    cloud: { roles: { 'arn:aws:iam::1:role/r': { trust_sub: ['repo:fixitlab/app:ref:refs/heads/main'] } } },
    cluster: { namespaces: ['production'], objects: [{ key: 'production/Deployment/app', namespace: 'production', kind: 'Deployment', name: 'app', health: 'Degraded',
      reason: 'Readiness probe failed', ready: 0, desired: 2, revision: 2, can_undo: true, errors: ['old pods fail'], editable: true, yaml: 'kind: Deployment\n',
      pods: [{ name: 'app-x-0', status: 'Unhealthy', ready: false, image: 'r/app:2', message: 'probe' }] }] },
    prs: [{ number: 12, title: 'feat', author: 'alice', head: 'f', base: 'main', state: 'open', reviews: [], mergeable: false, blockers: ['Required status check "build" is expected'],
      checks: [{ name: 'Build', status: 'completed', conclusion: 'success', run_id: 1 }], reviewers: ['bob'] }],
    argo: { apps: [{ name: 'web', project: 'default', spec: { source: { path: 'apps/web', targetRevision: 'main' }, destination: { namespace: 'web' } }, yaml: 'kind: Application\n',
      sync: 'OutOfSync', health: 'Healthy', revision: 'abc', conditions: [], options: [], auto: null, history: [], op: null,
      resources: [{ kind: 'Deployment', name: 'web', namespace: 'web', key: 'web/Deployment/web', sync: 'OutOfSync', health: 'Healthy', diff: '-replicas: 2\n+replicas: 4', prune: false }] }] },
    flux: { GitRepository: [{ kind: 'GitRepository', name: 'apps', ready: false, message: 'timeout', suspended: false, depends: [], yaml: 'kind: GitRepository\n' }] },
    ui: { tabs: ['actions', 'code', 'pulls', 'settings', 'cache', 'registry', 'iam', 'cluster', 'argocd', 'flux'], default: 'actions' },
    delivery: [{ namespace: 'production', name: 'app', source: { sha: 'abc1234', message: 'ci: tweak', author: 'alice' }, build: { run_id: 7, number: 3, workflow: 'CI', result: 'failure' },
      artifact: { image: 'r/app:2', in_registry: false, digest: '' }, deploy: { revision: 2, ready: 0, desired: 2 }, monitor: { health: 'Degraded', reason: 'Readiness probe failed', errors: [] } }],
  }
  const state = { graded: true, goal: { title: 'Fix it' }, lab: { done: 1, total: 3, tasks: [
    { id: 'a', text: 'First', do: 'hint', done: true, detail: '' }, { id: 'b', text: 'Second', do: 'hint', done: false, detail: 'why not' },
    { id: 'c', text: 'Third', do: 'hint', done: false, detail: 'later' }] }, limitations: ['A training model.'], view }
  const api = { getState: vi.fn(async () => state), action: vi.fn(async () => ({ ok: true, message: 'ok', state })) }
  return { api }
})
vi.mock('../../api/cicd', () => ({ cicdApi: api, default: api }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() }, Toaster: () => null }))
vi.mock('../lab/LabChromeBar', () => ({ default: () => null }))
vi.mock('./CicdPipelineSim', () => ({ default: () => <div data-testid="legacy-sim" /> }))
// CodeMirror does not take fireEvent.change, so a textarea stands in for it.
vi.mock('../ide/CodeEditor', () => ({ default: ({ value, onChange }) => <textarea data-testid="code-editor" value={value} onChange={(e) => onChange(e.target.value)} /> }))

import CicdLabConsole from './CicdLabConsole'
import CicdSimEntry from './CicdSimEntry'

const lastAction = () => api.action.mock.calls.at(-1)

async function open() {
  render(<CicdLabConsole sessionId="s1" scenario={{ slug: 'ci-x', title: 'x' }} />)
  await screen.findByTestId('actions-panel')
}
const tab = (id) => fireEvent.click(screen.getByTestId(`tab-${id}`))

describe('graded CI/CD console', () => {
  beforeEach(() => { vi.clearAllMocks() })
  afterEach(cleanup)

  it('shows the checklist with the engine detail and no pipeline-player shortcuts', async () => {
    await open()
    expect(screen.getByTestId('cicd-tasks-count').textContent).toBe('1/3')
    expect(screen.getByText(/Still to do: why not/)).toBeTruthy()
    expect(screen.queryByText(/Fault/)).toBeNull()
    expect(screen.queryByText('Run pipeline')).toBeNull()
  })

  it('opens the failing step of a run and sends re-run, review and log deletion to the engine', async () => {
    await open()
    // The failing step opens one render after the panel appears.
    expect(await screen.findByText('FAIL tests/cart.test.js')).toBeTruthy()
    fireEvent.click(screen.getByTestId('rerun'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'rerun', { run_id: 7 }]))
    fireEvent.click(screen.getByTestId('approve-deployment'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'approve_deployment', { run_id: 7, environment: 'production' }]))
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(screen.getByTestId('delete-logs'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'delete_run_logs', { run_id: 7 }]))
  })

  it('commits an edited file to the chosen branch', async () => {
    await open()
    tab('code')
    fireEvent.click(await screen.findByTestId('file-jest.config.json'))
    fireEvent.change(screen.getByTestId('code-editor'), { target: { value: '{"testPathIgnorePatterns": ["tests/ws"]}\n' } })
    fireEvent.change(screen.getByLabelText('Commit message'), { target: { value: 'quarantine ws' } })
    fireEvent.click(screen.getByTestId('commit-file'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'save_file', { branch: 'main', path: 'jest.config.json', content: '{"testPathIgnorePatterns": ["tests/ws"]}\n', message: 'quarantine ws' }]))
    fireEvent.click(screen.getByTestId('revert-abc1234'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'revert_commit', { branch: 'main', sha: 'abc1234' }]))
  })

  it('saves to the working copy and runs terminal commands against the same lab', async () => {
    await open()
    tab('code')
    fireEvent.click(await screen.findByTestId('file-jest.config.json'))
    fireEvent.change(screen.getByTestId('code-editor'), { target: { value: '{"bail": 1}\n' } })
    fireEvent.click(screen.getByTestId('save-file'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'write_file', { branch: 'main', path: 'jest.config.json', content: '{"bail": 1}\n' }]))
    await waitFor(() => expect(screen.getByTestId('code-editor').value).toBe('{}\n')) // the save has settled
    api.action.mockResolvedValueOnce({ ok: true, rc: 0, lines: ['On branch main'] })
    const input = screen.getByTestId('cicd-shell-input')
    fireEvent.change(input, { target: { value: 'git status' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'cli', { command: 'git status' }]))
    await waitFor(() => expect(screen.getByTestId('cicd-shell-output').textContent).toContain('On branch main'))
  })

  it('sends settings changes: secret, protection rule, permissions', async () => {
    await open()
    tab('settings')
    fireEvent.change(await screen.findByTestId('secret-name'), { target: { value: 'API_KEY' } })
    fireEvent.change(screen.getByTestId('secret-value'), { target: { value: 'v' } })
    fireEvent.click(screen.getByTestId('save-secret'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'set_secret', { name: 'API_KEY', value: 'v', scope: 'repository' }]))
    fireEvent.change(screen.getByTestId('required-checks'), { target: { value: 'Build and test (node 20)\n' } })
    fireEvent.click(screen.getByTestId('save-protection'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'set_branch_protection', { branch: 'main', required_checks: ['Build and test (node 20)'], required_reviews: 1, dismiss_stale_reviews: true }]))
    fireEvent.change(screen.getByTestId('workflow-permissions'), { target: { value: 'write' } })
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'set_workflow_permissions', { mode: 'write' }]))
    fireEvent.click(screen.getByTestId('delete-secret-REGISTRY_TOKEN'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'delete_secret', { name: 'REGISTRY_TOKEN', scope: 'repository' }]))
  })

  it('merges and requests reviews from the pull request page, and shows why a merge is blocked', async () => {
    await open()
    tab('pulls')
    expect((await screen.findByTestId('pr-blockers')).textContent).toMatch(/expected/)
    fireEvent.click(screen.getByTestId('request-review'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'request_review', { number: 12, user: 'bob' }]))
    fireEvent.click(screen.getByTestId('merge-pr'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'merge_pr', { number: 12 }]))
  })

  it('shows the delivery chain from commit to health', async () => {
    await open()
    tab('delivery')
    const panel = await screen.findByTestId('delivery-panel')
    expect(panel.textContent).toMatch(/CI #3: failure/)
    expect(panel.textContent).toMatch(/Not in this registry/)
    expect(screen.getByTestId('health-app').textContent).toBe('Degraded')
  })

  it('operates caches, tokens and trust policies', async () => {
    await open()
    tab('cache')
    fireEvent.click(await screen.findByTestId('delete-cache-4'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'delete_cache', { id: 4 }]))
    tab('registry')
    fireEvent.click(await screen.findByTestId('revoke-tok-1'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'revoke_token', { id: 'tok-1' }]))
    fireEvent.click(screen.getByTestId('issue-token'))
    await waitFor(() => expect(lastAction()[1]).toBe('issue_token'))
    tab('iam')
    fireEvent.change(await screen.findByTestId('trust-editor'), { target: { value: 'repo:fixitlab/app:environment:production\n' } })
    fireEvent.click(screen.getByTestId('save-trust'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'set_role_trust', { role: 'arn:aws:iam::1:role/r', trust_sub: ['repo:fixitlab/app:environment:production'] }]))
  })

  it('operates the cluster: undo, restart, live edit', async () => {
    await open()
    tab('cluster')
    expect((await screen.findByTestId('service-error')).textContent).toMatch(/old pods fail/)
    fireEvent.click(screen.getByTestId('rollout-undo'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'rollout_undo', { namespace: 'production', name: 'app' }]))
    fireEvent.click(screen.getByTestId('rollout-restart'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'rollout_restart', { namespace: 'production', name: 'app' }]))
    fireEvent.change(screen.getByTestId('live-yaml'), { target: { value: 'kind: Deployment\nspec: {}\n' } })
    fireEvent.click(screen.getByTestId('apply-live'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'edit_live', { namespace: 'production', kind: 'Deployment', name: 'app', yaml: 'kind: Deployment\nspec: {}\n' }]))
  })

  it('drives Argo CD and Flux through their real controls', async () => {
    await open()
    tab('argocd')
    fireEvent.click(await screen.findByTestId('argo-sync'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'argo_sync', { name: 'web', prune: false }]))
    fireEvent.click(screen.getByTestId('diff-Deployment-web'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'argo_diff', { name: 'web' }]))
    expect(screen.getByTestId('argo-diff').textContent).toMatch(/replicas: 4/)
    fireEvent.change(screen.getByTestId('argo-yaml'), { target: { value: 'kind: Application\nspec: {x: 1}\n' } })
    fireEvent.click(screen.getByTestId('argo-save-app'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'argo_edit_app', { name: 'web', yaml: 'kind: Application\nspec: {x: 1}\n' }]))
    tab('flux')
    fireEvent.click(await screen.findByTestId('suspend-GitRepository-apps'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'flux_suspend', { kind: 'GitRepository', name: 'apps' }]))
    fireEvent.click(screen.getByTestId('reconcile-GitRepository-apps'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'flux_reconcile', { kind: 'GitRepository', name: 'apps' }]))
  })
})

describe('CI/CD entry point', () => {
  afterEach(cleanup)

  it('opens the graded console for a graded session', async () => {
    render(<CicdSimEntry sessionId="s1" scenario={{ slug: 'ci-x', title: 'x' }} />)
    expect(await screen.findByTestId('cicd-lab-console')).toBeTruthy()
  })

  it('keeps the pipeline player for every other session', async () => {
    api.getState.mockResolvedValueOnce({ graded: undefined, jobs: [] })
    render(<CicdSimEntry sessionId="s2" scenario={{ slug: 'cicd-pipeline-broken', title: 'x' }} />)
    expect(await screen.findByTestId('legacy-sim')).toBeTruthy()
  })
})
