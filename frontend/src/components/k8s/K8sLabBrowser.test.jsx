// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/k8s', () => ({ k8sApi: { browse: vi.fn() } }))

import { k8sApi } from '../../api/k8s'
import K8sLabBrowser, { exposedAddresses, pageDocument, LAB_BROWSER_NAV } from './K8sLabBrowser'

const PAGE = { ok: true, status: 200, content_type: 'text/html', body: '<!DOCTYPE html><h1>hi</h1>', url: 'http://203.0.113.51/', route: 'LoadBalancer', trace: [] }
const CLUSTER = { services: [{ name: 'web', namespace: 'default', externalIP: '203.0.113.51', ports: [{ port: 80 }] }] }

beforeEach(() => { k8sApi.browse.mockReset(); k8sApi.browse.mockResolvedValue({ ok: true, page: PAGE }) })
afterEach(cleanup)

function navigate(source, href) {
  const event = new MessageEvent('message', { data: { type: LAB_BROWSER_NAV, href } })
  Object.defineProperty(event, 'source', { value: source })
  fireEvent(window, event)
}

describe('K8sLabBrowser', () => {
  it('shows the deployed page in a sandboxed frame with no origin of its own', async () => {
    render(<K8sLabBrowser sessionId="workspace" cluster={CLUSTER} />)
    fireEvent.click(screen.getByText('http://203.0.113.51'))
    const frame = await screen.findByTitle('Deployed application')
    expect(k8sApi.browse).toHaveBeenCalledWith('workspace', 'http://203.0.113.51', 'GET')
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts allow-forms')
    expect(frame.getAttribute('sandbox')).not.toContain('allow-same-origin')
    expect(frame.getAttribute('srcdoc')).toContain("default-src 'none'")
    expect(screen.getByTestId('k8s-browser-status').textContent).toContain('HTTP 200 via LoadBalancer')
  })

  it('follows links from its own frame only', async () => {
    render(<K8sLabBrowser sessionId="workspace" cluster={CLUSTER} />)
    fireEvent.click(screen.getByText('http://203.0.113.51'))
    const frame = await screen.findByTitle('Deployed application')
    navigate(window, '/elsewhere')
    expect(k8sApi.browse).toHaveBeenCalledTimes(1)
    navigate(frame.contentWindow, '/about.html')
    await waitFor(() => expect(k8sApi.browse).toHaveBeenLastCalledWith('workspace', 'http://203.0.113.51/about.html', 'GET'))
  })

  it('shows why a page could not be reached', async () => {
    k8sApi.browse.mockResolvedValue({ ok: true, page: { ok: false, error: 'Connection refused', url: 'http://localhost:8080' } })
    render(<K8sLabBrowser sessionId="workspace" cluster={{}} />)
    fireEvent.change(screen.getByLabelText('Address'), { target: { value: 'http://localhost:8080' } })
    fireEvent.click(screen.getByRole('button', { name: 'Go' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Connection refused')
    expect(screen.queryByTitle('Deployed application')).toBeNull()
  })

  it('lists what the cluster exposes and puts its policy before the page', () => {
    const urls = exposedAddresses({
      ...CLUSTER,
      ingresses: [{ name: 'web', namespace: 'default', rules: [{ host: 'web.lab.local', path: '/' }] }],
    }, [{ local: 9000, kind: 'Service', name: 'api' }]).map((a) => a.url)
    expect(urls).toEqual(['http://203.0.113.51', 'http://web.lab.local/', 'http://localhost:9000'])
    const doc = pageDocument('<!DOCTYPE html><script>first()</script>')
    expect(doc.startsWith('<!DOCTYPE html>')).toBe(true)
    expect(doc.indexOf('Content-Security-Policy')).toBeLessThan(doc.indexOf('first()'))
  })
})
