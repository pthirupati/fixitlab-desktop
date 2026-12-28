// @vitest-environment jsdom
/** Wave-2 controls of the graded CI/CD and GitOps console: manual runs with inputs, cancel, tags and releases, render, environment rules,
 *  runners, matrix legs and artifacts, Helm, Argo CD rollback / projects / ApplicationSets, object delete. Every control sends a real engine action. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'

const { api } = vi.hoisted(() => {
  const run = { id: 9, number: 4, attempt: 1, workflow: 'Build', path: '.github/workflows/build.yml', sha: 'abc1234', branch: 'main', ref_type: 'branch', event: 'push', actor: 'alice',
    status: 'queued', conclusion: null, invalid: '', logs_deleted: false, created: 'x', message: 'feat', concurrency: 'deploy', cancelled_by: '', inputs: { version: '2.5.2' },
    artifacts: [{ id: 1, name: 'dist', size: 10, files: ['index.js'], expired: false }],
    jobs: [{ id: 'build (20)', name: 'build (20)', status: 'queued', conclusion: null, needs: [], environment: '', waiting_for: null, permissions: {}, matrix: { node: 20 },
      note: 'Waiting for a runner to pick up this job... Requested labels: self-hosted, builder.', runner: '', runs_on: ['self-hosted', 'builder'], steps: [] }] }
  const view = {
    repo: { name: 'fixitlab/app', default_branch: 'main', tags: { 'v1.0.0': 'abc1234' }, workflows: {
      '.github/workflows/rollback.yml': { name: 'Rollback', events: ['workflow_dispatch'], dispatch: true, inputs: { version: { description: 'Version', required: true, default: 'latest', type: 'string', options: [] } } },
      '.github/workflows/build.yml': { name: 'Build', events: ['push'], dispatch: false, inputs: {} } },
      branches: { main: { head: 'abc1234', files: { '.github/workflows/build.yml': 'x', 'apps/orders/overlays/prod/kustomization.yaml': 'k', 'chart/Chart.yaml': 'c' }, log: [] } } },
    releases: [{ tag: 'v1.0.0', title: 'v1.0.0', assets: ['app.tgz'] }],
    runs: [run],
    settings: { secrets: [], variables: [], workflow_permissions: 'read', branch_protection: {}, runners: [{ name: 'build-01', labels: ['self-hosted', 'build'], status: 'online' }],
      environments: { production: { reviewers: ['bob'], url: '', branches: ['main'], prevent_self_review: false } } },
    caches: [], registry: {}, tokens: [], reveal: null, cloud: { roles: {} }, prs: [],
    cluster: { namespaces: ['production'], events: [{ at: 't', type: 'Warning', reason: 'ReplicasReset', object: 'Deployment/orders', message: 'applied replicas 2' }], objects: [
      { key: 'production/Service/app', namespace: 'production', kind: 'Service', name: 'app', selector: { app: 'orders', colour: 'green' }, endpoints: [], published: ['orders.fixitlab.local'], editable: true, yaml: 'kind: Service\n' },
      { key: 'production/ExternalSecret/db', namespace: 'production', kind: 'ExternalSecret', name: 'db', status: { ready: false, message: 'secretstore "x" not found' }, editable: true, yaml: 'kind: ExternalSecret\n' }] },
    helm: [{ name: 'app', namespace: 'production', status: 'failed', values: { replicaCount: 2 }, history: [
      { revision: 3, status: 'failed', chart: 'app-0.3.0', app_version: '2.3.0', description: 'Upgrade failed' }, { revision: 2, status: 'superseded', chart: 'app-0.3.0', app_version: '2.3.0', description: 'Upgrade complete' }] }],
    argo: { rbac: true, rbac_user: { sub: 'lab-user', groups: ['dev'] },
      apps: [{ name: 'shop', project: 'payments', owner: 'appset:orders', spec: { source: { path: 'apps/shop', targetRevision: 'main' }, destination: { namespace: 'shop' } }, yaml: 'kind: Application\n',
        sync: 'Synced', health: 'Degraded', revision: 'abc', conditions: [], options: [], auto: null, blocked: 'cannot sync: blocked by sync window', ignore: [{ kind: 'Deployment', jsonPointers: ['/spec/replicas'] }],
        history: [{ id: 3, revision: 'abc1234', at: 't', trigger: 'auto', phase: 'Succeeded', message: '', changes: ['Deployment/shop'] }], op: null, resources: [] }],
      projects: [{ name: 'default', builtin: true, yaml: '', spec: {}, apps: [] }, { name: 'payments', yaml: 'kind: AppProject\n', apps: ['shop'],
        spec: { sourceRepos: ['https://github.com/x/y.git'], destinations: [{ server: 'https://kubernetes.default.svc', namespace: 'payments' }], syncWindows: [{ kind: 'deny', schedule: '0 22 * * *', duration: '8h', manualSync: false }] } }],
      appsets: [{ name: 'orders', yaml: 'kind: ApplicationSet\n', status: { ready: false, message: 'invalid name' }, apps: ['dev-orders'] }] },
    flux: { HelmRelease: [{ kind: 'HelmRelease', name: 'orders', ready: false, message: 'no chart version found', suspended: false, depends: [], yaml: 'kind: HelmRelease\n' }] },
    ui: { tabs: ['actions', 'code', 'settings', 'cluster', 'helm', 'argocd', 'flux'], default: 'actions' },
  }
  const state = { graded: true, goal: { title: 'Fix it' }, lab: { done: 0, total: 3, tasks: [{ id: 'a', text: 'First', do: 'hint', done: false, detail: 'why' }] }, limitations: [], view }
  const api = { getState: vi.fn(async () => state), action: vi.fn(async () => ({ ok: true, message: 'ok', output: '---\nkind: Deployment\n', state })) }
  return { api }
})
vi.mock('../../api/cicd', () => ({ cicdApi: api, default: api }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() }, Toaster: () => null }))
vi.mock('../lab/LabChromeBar', () => ({ default: () => null }))
vi.mock('../ide/CodeEditor', () => ({ default: ({ value, onChange }) => <textarea data-testid="code-editor" value={value} onChange={(e) => onChange(e.target.value)} /> }))

import CicdLabConsole from './CicdLabConsole'

const lastAction = () => api.action.mock.calls.at(-1)
const tab = (id) => fireEvent.click(screen.getByTestId(`tab-${id}`))
async function open() {
  render(<CicdLabConsole sessionId="s1" scenario={{ slug: 'devops-ci-x', title: 'x' }} />)
  await screen.findByTestId('actions-panel')
}

describe('wave-2 console controls', () => {
  beforeEach(() => { vi.clearAllMocks() })
  afterEach(cleanup)

  it('shows matrix legs, runner notes and artifacts, and cancels a queued run', async () => {
    await open()
    expect(screen.getByTestId('job-note').textContent).toMatch(/Waiting for a runner/)
    expect(screen.getByText(/node: 20/)).toBeTruthy()
    expect(screen.getByTestId('artifacts').textContent).toMatch(/dist/)
    expect(screen.getByTestId('run-inputs').textContent).toMatch(/version=2.5.2/)
    fireEvent.click(screen.getByTestId('cancel-run'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'cancel_run', { run_id: 9 }]))
  })

  it('runs a workflow with the inputs it declares, and disables workflows without a manual trigger', async () => {
    await open()
    fireEvent.change(screen.getByLabelText('Workflow'), { target: { value: '.github/workflows/build.yml' } })
    expect(screen.getByTestId('run-workflow').disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Workflow'), { target: { value: '.github/workflows/rollback.yml' } })
    fireEvent.change(await screen.findByTestId('dispatch-input-version'), { target: { value: '2.5.2' } })
    fireEvent.click(screen.getByTestId('run-workflow'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'run_workflow', { path: '.github/workflows/rollback.yml', branch: 'main', inputs: { version: '2.5.2' } }]))
  })

  it('creates and deletes tags and renders a kustomization or chart', async () => {
    await open()
    tab('code')
    expect((await screen.findByTestId('tag-list')).textContent).toMatch(/v1.0.0/)
    expect(screen.getByTestId('release-list').textContent).toMatch(/app.tgz/)
    fireEvent.change(screen.getByTestId('new-tag-name'), { target: { value: 'v2.1.1' } })
    fireEvent.click(screen.getByTestId('create-tag'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'create_tag', { name: 'v2.1.1', branch: 'main' }]))
    fireEvent.click(screen.getByTestId('delete-tag-v1.0.0'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'delete_tag', { name: 'v1.0.0' }]))
    fireEvent.click(screen.getByTestId('file-apps/orders/overlays/prod/kustomization.yaml'))
    fireEvent.click(await screen.findByTestId('render-path'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'kustomize_build', { branch: 'main', path: 'apps/orders/overlays/prod', release: 'preview', namespace: 'default' }]))
    expect((await screen.findByTestId('render-output')).textContent).toMatch(/kind: Deployment/)
  })

  it('edits an environment and lists runners', async () => {
    await open()
    tab('settings')
    expect((await screen.findByTestId('runners-table')).textContent).toMatch(/build-01/)
    fireEvent.change(screen.getByTestId('env-branches-production'), { target: { value: 'main\nrelease/*' } })
    fireEvent.click(screen.getByTestId('save-env-production'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'set_environment', { name: 'production', reviewers: ['bob'], branches: ['main', 'release/*'], prevent_self_review: false }]))
  })

  it('shows services with their endpoints, custom resource status, events, and deletes an object', async () => {
    await open()
    tab('cluster')
    expect((await screen.findByTestId('no-endpoints')).textContent).toMatch(/no ready pod/)
    expect(screen.getByTestId('cluster-events').textContent).toMatch(/ReplicasReset/)
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(screen.getByTestId('delete-object'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'delete_object', { namespace: 'production', kind: 'Service', name: 'app' }]))
    fireEvent.click(screen.getByTestId('obj-production/ExternalSecret/db'))
    expect((await screen.findByTestId('object-status')).textContent).toMatch(/secretstore/)
  })

  it('rolls a Helm release back from its history', async () => {
    await open()
    tab('helm')
    expect((await screen.findByTestId('helm-status')).textContent).toBe('failed')
    fireEvent.click(screen.getByTestId('helm-rollback'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'helm_rollback', { namespace: 'production', name: 'app' }]))
    fireEvent.click(screen.getByTestId('helm-rollback-2'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'helm_rollback', { namespace: 'production', name: 'app', revision: 2 }]))
  })

  it('drives Argo CD rollback, projects and ApplicationSets, and explains a blocked sync', async () => {
    await open()
    tab('argocd')
    expect((await screen.findByTestId('argo-blocked')).textContent).toMatch(/sync window/)
    expect(screen.getByTestId('argo-ignore').textContent).toMatch(/\/spec\/replicas/)
    expect(screen.getByTestId('argo-rbac-banner').textContent).toMatch(/lab-user/)
    fireEvent.click(screen.getByTestId('rollback-3'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'argo_rollback', { name: 'shop', id: 3 }]))
    fireEvent.click(screen.getByTestId('argo-section-projects'))
    fireEvent.click(await screen.findByTestId('project-payments'))
    expect(screen.getByTestId('sync-window').textContent).toMatch(/manual sync blocked/)
    fireEvent.change(screen.getByTestId('project-yaml'), { target: { value: 'kind: AppProject\nspec: {}\n' } })
    fireEvent.click(screen.getByTestId('project-save'))
    await waitFor(() => expect(lastAction()).toEqual(['s1', 'argo_edit_object', { kind: 'AppProject', name: 'payments', yaml: 'kind: AppProject\nspec: {}\n' }]))
    fireEvent.click(screen.getByTestId('argo-section-appsets'))
    expect((await screen.findByTestId('appset-status-orders')).textContent).toMatch(/invalid name/)
  })

  it('lists Flux HelmReleases with their status', async () => {
    await open()
    tab('flux')
    expect((await screen.findByTestId('flux-HelmRelease-orders')).textContent).toMatch(/no chart version found/)
  })
})
