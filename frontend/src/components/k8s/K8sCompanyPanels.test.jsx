// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'

vi.mock('../../api/k8s', () => ({ k8sApi: new Proxy({}, { get: (t, name) => (t[name] ||= vi.fn(async () => ({ ok: true }))) }) }))

import { k8sApi } from '../../api/k8s'
import { CompanyToolbar, renderCompanyPage } from './K8sCompanyPanels'

const run = (call) => call()

beforeEach(() => { vi.clearAllMocks() })
afterEach(cleanup)

describe('company cluster forms', () => {
  it.each([
    ['workloads', 'Create Deployment', 'createDeployment'],
    ['services', 'Create Service', 'createService'],
    ['ingress', 'Create Ingress', 'createIngress'],
    ['netpol', 'Create NetworkPolicy', 'createNetworkPolicy'],
    ['configmaps', 'Apply ConfigMap', 'applyConfigMap'],
    ['secrets', 'Apply Secret', 'applySecret'],
    ['hpa', 'Create HPA', 'createHpa'],
    ['rbac', 'Bind role', 'createRoleBinding'],
    ['storage', 'Create PVC', 'createPvc'],
  ])('%s has its create button', (nav, label, method) => {
    render(<CompanyToolbar nav={nav} sessionId="s1" run={run} />)
    fireEvent.click(screen.getByText(label))
    expect(k8sApi[method]).toHaveBeenCalled()
  })

  it('creates a namespace from its dialog', () => {
    render(<CompanyToolbar nav="namespaces" sessionId="s1" run={run} />)
    fireEvent.click(screen.getByText('Create Namespace'))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'team-a' } })
    fireEvent.click(screen.getByText('Create'))
    expect(k8sApi.createNamespace).toHaveBeenCalledWith('s1', 'team-a')
  })

  it('lists releases with upgrade and uninstall', () => {
    const cluster = { helm_releases: [{ name: 'storefront', namespace: 'staging', chart: 'webapp', version: '1.4.2', status: 'deployed', revision: 1 }] }
    render(renderCompanyPage({ nav: 'helm', cluster, sessionId: 's1', run }))
    fireEvent.click(screen.getByText('Upgrade'))
    expect(k8sApi.helmUpgrade).toHaveBeenCalledWith('s1', 'storefront', 'staging')
    expect(screen.getByText('Rollback').disabled).toBe(true)
    fireEvent.click(screen.getByText('Uninstall'))
    expect(k8sApi.helmUninstall).toHaveBeenCalledWith('s1', 'storefront', 'staging')
  })

  it.each([
    ['projects', 'Create Project', 'createOpenShiftProject'],
    ['routes', 'Create Route', 'createOpenShiftRoute'],
    ['builds', 'Start Build', 'startOpenShiftBuild'],
  ])('the OpenShift %s page has its button', (nav, label, method) => {
    render(renderCompanyPage({ nav, cluster: { openshift: true }, sessionId: 's1', run }))
    fireEvent.click(screen.getByText(label))
    expect(k8sApi[method]).toHaveBeenCalled()
  })
})
