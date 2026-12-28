// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

const STATE = {
  graded: true,
  limitations: ['Simulated CPU cluster.'],
  summary: { nodes_ready: 4, nodes_total: 4, pods_running: 3, deployments_healthy: 0, deployments_total: 0, namespaces: 4 },
  cluster: { namespaces: [{ name: 'default' }], nodes: [], pods: [], deployments: [], services: [], manifest_files: [] },
  workspace: {
    current: 'home',
    clusters: [{ name: 'home', version: 'v1.37.4', nodes: 4 }, { name: 'stage', version: 'v1.38.0', nodes: 3 }],
    max_clusters: 3, versions: ['v1.38.0', 'v1.37.4'], default_version: 'v1.37.4', versions_checked_on: '2026-12-28',
    profiles: [{ id: 'standard', label: '3 workers' }], starters: ['static-site'], files_version: 'a', forwards: [],
  },
}

vi.mock('../../api/k8s', () => ({
  WORKSPACE_ID: 'workspace',
  k8sApi: { getState: vi.fn(async () => STATE), action: vi.fn(async () => ({ ok: true })), kubectl: vi.fn(), browse: vi.fn() },
}))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))
vi.mock('../lab/LabChromeBar', () => ({ default: () => <div data-testid="chrome" /> }))

import { k8sApi } from '../../api/k8s'
import K8sConsole from './K8sConsole'

afterEach(cleanup)

describe('K8sConsole on the learner\'s own cluster', () => {
  it('needs no lab sign-in and offers the editor, the Lab Browser and the clusters', async () => {
    render(<K8sConsole sessionId="workspace" embedded />)
    expect(await screen.findByTestId('k8s-cluster-bar')).toBeTruthy()
    expect(screen.queryByText('Sign in to Kubernetes')).toBeNull()
    expect(screen.getByText('Code editor')).toBeTruthy()
    fireEvent.click(screen.getByText('Lab Browser'))
    expect(screen.getByTestId('k8s-lab-browser')).toBeTruthy()
  })

  it('switches cluster and asks before resetting', async () => {
    render(<K8sConsole sessionId="workspace" embedded />)
    fireEvent.change(await screen.findByLabelText('Cluster'), { target: { value: 'stage' } })
    await waitFor(() => expect(k8sApi.action).toHaveBeenCalledWith('workspace', 'use_cluster', { name: 'stage' }))
    k8sApi.action.mockClear()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reset workspace' }).disabled).toBe(false))
    fireEvent.click(screen.getByRole('button', { name: 'Reset workspace' }))
    expect(k8sApi.action).not.toHaveBeenCalled()
    fireEvent.click(screen.getByTestId('k8s-cluster-confirm'))
    await waitFor(() => expect(k8sApi.action).toHaveBeenCalledWith('workspace', 'reset', { name: 'home' }))
  })
})
