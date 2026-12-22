// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/k8s', () => ({
  k8sApi: {
    kubectl: vi.fn(async () => ({ ok: true, output: 'NAME   READY\napi-1  1/1', exit_code: 0 })),
    applyManifest: vi.fn(async () => ({ ok: true, output: 'deployment.apps/api configured' })),
    getManifest: vi.fn(async () => ({ ok: true, text: 'kind: Deployment\n' })),
    saveManifest: vi.fn(async () => ({ ok: true })),
    readManifest: vi.fn(async () => ({ ok: true, text: 'kind: Service\n' })),
  },
}))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))

import { k8sApi } from '../../api/k8s'
import { heredocOpen, K8sKubectlTerminal, K8sManifestEditor } from './K8sWorkbench'

beforeEach(() => { vi.clearAllMocks() })
afterEach(cleanup)

describe('heredocOpen', () => {
  it('is open until the delimiter line appears', () => {
    expect(heredocOpen('kubectl apply -f - <<EOF')).toBe(true)
    expect(heredocOpen('kubectl apply -f - <<EOF\nkind: Pod')).toBe(true)
    expect(heredocOpen('kubectl apply -f - <<EOF\nkind: Pod\nEOF')).toBe(false)
    expect(heredocOpen("kubectl apply -f - <<'END'\nx\nEND")).toBe(false)
  })
  it('is never open for a plain command', () => {
    expect(heredocOpen('kubectl get pods -A')).toBe(false)
  })
})

describe('K8sKubectlTerminal', () => {
  it('runs the typed command on Enter and prints the output', async () => {
    const onAfter = vi.fn()
    render(<K8sKubectlTerminal sessionId="s1" onAfter={onAfter} />)
    const input = screen.getByTestId('k8s-terminal-input')
    fireEvent.change(input, { target: { value: 'kubectl get pods -n shop' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(k8sApi.kubectl).toHaveBeenCalledWith('s1', 'kubectl get pods -n shop'))
    await waitFor(() => expect(screen.getByTestId('k8s-terminal-output').textContent).toContain('api-1'))
    expect(onAfter).toHaveBeenCalled()
  })

  it('keeps a heredoc open on Enter instead of running half a command', async () => {
    render(<K8sKubectlTerminal sessionId="s1" />)
    const input = screen.getByTestId('k8s-terminal-input')
    fireEvent.change(input, { target: { value: 'kubectl apply -f - <<EOF' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(k8sApi.kubectl).not.toHaveBeenCalled()
  })

  it('shows a failed command in the error colour', async () => {
    k8sApi.kubectl.mockResolvedValueOnce({ ok: true, output: 'Error from server (NotFound): pods "x" not found', exit_code: 1 })
    render(<K8sKubectlTerminal sessionId="s1" />)
    const input = screen.getByTestId('k8s-terminal-input')
    fireEvent.change(input, { target: { value: 'kubectl get pod x' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    const line = await screen.findByText(/NotFound/)
    expect(line.className).toContain('rose')
  })
})

describe('K8sManifestEditor', () => {
  it('applies the edited manifest and shows the result', async () => {
    render(<K8sManifestEditor sessionId="s1" files={['api.yaml']} />)
    fireEvent.change(screen.getByTestId('k8s-manifest-text'), { target: { value: 'kind: Deployment\n' } })
    fireEvent.click(screen.getByTestId('k8s-manifest-apply'))
    await waitFor(() => expect(k8sApi.applyManifest).toHaveBeenCalledWith('s1', 'kind: Deployment\n'))
    expect((await screen.findByTestId('k8s-manifest-output')).textContent).toContain('configured')
  })

  it('loads a live object into the editor', async () => {
    render(<K8sManifestEditor sessionId="s1" />)
    fireEvent.change(screen.getByLabelText('Object name'), { target: { value: 'api' } })
    fireEvent.click(screen.getByRole('button', { name: /Load YAML/ }))
    await waitFor(() => expect(k8sApi.getManifest).toHaveBeenCalledWith('s1', 'Deployment', 'api', 'shop'))
    await waitFor(() => expect(screen.getByTestId('k8s-manifest-text').value).toContain('Deployment'))
  })

  it('opens a saved file from the list', async () => {
    render(<K8sManifestEditor sessionId="s1" files={['svc.yaml']} />)
    fireEvent.click(screen.getByRole('button', { name: /svc.yaml/ }))
    await waitFor(() => expect(screen.getByTestId('k8s-manifest-text').value).toContain('Service'))
  })
})
