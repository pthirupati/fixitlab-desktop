// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

const STATE = {
  graded: true,
  limitations: ['A training model of Kubernetes v1.30 semantics, not a real cluster.'],
  lab: { done: 1, total: 2, tasks: [
    { id: 'a', text: 'Read why the pods fail', do: 'describe a pod', done: true, detail: '' },
    { id: 'b', text: 'The command exists in the image', do: 'patch it', done: false, detail: 'not an executable' },
  ] },
  summary: { nodes_ready: 4, nodes_total: 4, pods_running: 1, deployments_healthy: 0, deployments_total: 1, namespaces: 3 },
  cluster: {
    namespaces: [{ name: 'default' }, { name: 'shop' }, { name: 'kube-system' }],
    nodes: [{ name: 'worker-1', status: 'Ready', roles: ['worker'], podCount: 2, requested: { cpu: '100m' }, allocatable: { cpu: '3900m' }, taints: [], unschedulable: false }],
    pods: [{ name: 'api-1', namespace: 'shop', ready: '0/1', status: 'CrashLoopBackOff', containers: [{ restartCount: 7 }], node: 'worker-1' },
      { name: 'coredns-1', namespace: 'kube-system', ready: '1/1', status: 'Running', containers: [{ restartCount: 0 }], node: 'worker-1' }],
    deployments: [{ name: 'api', namespace: 'shop', replicas: 3, readyReplicas: 0, updatedReplicas: 3, image: 'x:1' }],
    services: [], ingresses: [], network_policies: [], configmaps: [], secrets: [], roles: [], role_bindings: [], pvcs: [], pvs: [], events: [],
    manifest_files: [],
    statefulsets: [{ name: 'kv', namespace: 'shop', ready: '1/3', replicas: 3, readyReplicas: 1, serviceName: 'kv', image: 'kv:2.1' }],
    jobs: [{ name: 'db-migrate', namespace: 'shop', status: 'Failed', completions: '0/1', failed: 4, owner: '' }],
    cronjobs: [{ name: 'nightly', namespace: 'shop', schedule: '30 2 * * *', suspend: true, active: 0, lastSchedule: '' }],
    daemonsets: [{ name: 'node-agent', namespace: 'shop', desired: 0, ready: 0, nodeSelector: { 'kubernetes.io/os': 'Linux' } }],
    hpas: [{ name: 'web', namespace: 'shop', reference: 'Deployment/web', targets: '<unknown>', min: 2, max: 4, replicas: 2, scalingActive: 'False', scalingLimited: '', message: 'missing request for cpu' }],
    quotas: [{ name: 'compute', namespace: 'shop', rows: [{ resource: 'requests.cpu', used: '1', hard: '2' }] }],
    limitranges: [{ name: 'bounds', namespace: 'shop', limits: [{ type: 'Container', max: { cpu: '1' } }] }],
  },
}

vi.mock('../../api/k8s', () => ({
  WORKSPACE_ID: 'workspace',
  k8sApi: {
    getState: vi.fn(async () => STATE),
    action: vi.fn(async () => ({ ok: true })),
    kubectl: vi.fn(async () => ({ ok: true, output: 'Name: api-1', exit_code: 0 })),
    login: vi.fn(async () => ({ ok: true })),
    cordonNode: vi.fn(), uncordonNode: vi.fn(), deletePod: vi.fn(), scaleDeployment: vi.fn(), restartDeployment: vi.fn(),
    rolloutUndo: vi.fn(), deleteResource: vi.fn(), drainNode: vi.fn(), applyManifest: vi.fn(), getManifest: vi.fn(),
    saveManifest: vi.fn(), readManifest: vi.fn(),
  },
}))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))
vi.mock('../lab/LabChromeBar', () => ({ default: () => <div data-testid="chrome" /> }))
// CodeMirror does not take fireEvent.change, so a textarea stands in for it.
vi.mock('../ide/CodeEditor', () => ({ default: ({ value, onChange }) => <textarea data-testid="editor-text" value={value} onChange={(e) => onChange(e.target.value)} /> }))

import { k8sApi } from '../../api/k8s'
import K8sConsole from './K8sConsole'

afterEach(cleanup)

async function signIn() {
  render(<K8sConsole sessionId="s1" scenario={{ slug: 'k8s-crashloop-bad-command', title: 'api crash' }} embedded />)
  fireEvent.click(await screen.findByRole('button', { name: /Use lab credentials/ }))
  fireEvent.click(screen.getByRole('button', { name: /Sign In/ }))
}

describe('K8sConsole in a graded lab', () => {
  it('shows the per-task checklist, the kubectl terminal and no one-click create buttons', async () => {
    await signIn()
    expect(await screen.findByTestId('k8s-lab-tasks')).toBeTruthy()
    expect(screen.getByTestId('k8s-task-b').getAttribute('data-done')).toBe('false')
    expect(screen.getByTestId('k8s-task-a').getAttribute('data-done')).toBe('true')
    expect(screen.getByTestId('k8s-terminal')).toBeTruthy()
    fireEvent.click(screen.getByText('Workloads'))
    expect(screen.queryByText(/Create Deployment/)).toBeNull()
    fireEvent.click(screen.getByText('Storage'))
    expect(screen.queryByText(/Create PVC/)).toBeNull()
    expect(screen.queryByText(/^Bind$/)).toBeNull()
    expect(screen.queryByText('Helm')).toBeNull()
  })

  it('lists the lab namespace first and can switch to all namespaces', async () => {
    await signIn()
    fireEvent.click(await screen.findByText('Pods'))
    expect(await screen.findByText('api-1')).toBeTruthy()
    expect(screen.queryByText('coredns-1')).toBeNull()
    fireEvent.change(screen.getByTestId('k8s-ns-filter'), { target: { value: '' } })
    expect(await screen.findByText('coredns-1')).toBeTruthy()
  })

  it('describe and logs go through the same kubectl the terminal uses', async () => {
    await signIn()
    fireEvent.click(await screen.findByText('Pods'))
    fireEvent.click((await screen.findAllByRole('button', { name: /Describe/ }))[0])
    await waitFor(() => expect(k8sApi.kubectl).toHaveBeenCalledWith('s1', 'kubectl describe pod api-1 -n shop'))
    expect(await screen.findByTestId('k8s-viewer-text')).toBeTruthy()
  })

  it('shows StatefulSets, Jobs, CronJobs and DaemonSets under Workloads, each with real kubectl actions', async () => {
    await signIn()
    fireEvent.click(await screen.findByText('Workloads'))
    expect(await screen.findByTestId('k8s-section-statefulsets')).toBeTruthy()
    expect(screen.getByTestId('k8s-section-jobs')).toBeTruthy()
    expect(screen.getByTestId('k8s-section-cronjobs')).toBeTruthy()
    expect(screen.getByTestId('k8s-section-daemonsets')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    await waitFor(() => expect(k8sApi.kubectl).toHaveBeenCalledWith('s1', `kubectl patch cronjob nightly -n shop -p '{"spec":{"suspend":false}}'`))
    fireEvent.click(screen.getAllByRole('button', { name: /Logs/ })[0])
    await waitFor(() => expect(k8sApi.kubectl).toHaveBeenCalledWith('s1', 'kubectl logs job/db-migrate -n shop'))
  })

  it('has an HPA page that explains <unknown> and a quotas page with used versus hard', async () => {
    await signIn()
    fireEvent.click(await screen.findByText('HPA'))
    expect((await screen.findAllByText('<unknown>')).length).toBeGreaterThan(0)
    expect(screen.getByText(/missing request for cpu/)).toBeTruthy()
    fireEvent.click(screen.getByText('Quotas & limits'))
    expect(await screen.findByTestId('k8s-quota-compute')).toBeTruthy()
    expect(screen.getByText('requests.cpu')).toBeTruthy()
    expect(screen.getByText(/Container: max cpu=1/)).toBeTruthy()
  })

  it('opens the drain dialog with the safety flags', async () => {
    await signIn()
    fireEvent.click(await screen.findByText('Nodes'))
    fireEvent.click(await screen.findByRole('button', { name: /Drain/ }))
    expect(await screen.findByText('--ignore-daemonsets')).toBeTruthy()
    expect(screen.getByText('--delete-emptydir-data')).toBeTruthy()
  })

  it('has a code editor over the cluster manifest files', async () => {
    k8sApi.saveManifest.mockResolvedValue({ ok: true })
    k8sApi.applyManifest.mockResolvedValue({ ok: true, output: 'pod/web created' })
    await signIn()
    fireEvent.click(await screen.findByText('Code editor'))
    fireEvent.change(screen.getByLabelText('New file name'), { target: { value: 'web.yaml' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    fireEvent.change(await screen.findByTestId('editor-text'), { target: { value: 'kind: Pod\n' } })
    fireEvent.click(screen.getByTestId('k8s-code-file-apply'))
    await waitFor(() => expect(k8sApi.applyManifest).toHaveBeenCalledWith('s1', 'kind: Pod\n', 'shop'))
    expect(k8sApi.saveManifest).toHaveBeenCalledWith('s1', 'web.yaml', 'kind: Pod\n')
  })

  it('never shows the docked terminal and the lab terminal together', async () => {
    const onHide = vi.fn()
    render(<K8sConsole sessionId="s2" scenario={{ slug: 'k8s-crashloop-bad-command', title: 'api crash' }} embedded simTerminalOpen onHideLabTerminal={onHide} />)
    fireEvent.click(await screen.findByRole('button', { name: /Use lab credentials/ }))
    fireEvent.click(screen.getByRole('button', { name: /Sign In/ }))
    await screen.findByTestId('k8s-dock-terminal')
    expect(screen.queryByTestId('k8s-terminal')).toBeNull()
    fireEvent.click(screen.getByTestId('k8s-dock-terminal'))
    expect(onHide).toHaveBeenCalled()
  })
})
