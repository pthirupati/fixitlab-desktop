// @vitest-environment jsdom
/** The service pages send the same command words the terminal takes, and show what came back. */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, act } from '@testing-library/react'
import CloudServicePage from '../sim/shared/CloudServicePage'
import { gcpServicePage, GCP_SERVICE_NAV } from './gcpServicePages'
import { azureServicePage, AZURE_SERVICE_NAV } from '../azure/azureServicePages'

const run = async (fn) => fn()
const click = async (name) => { await act(async () => { fireEvent.click(screen.getByRole('button', { name })) }) }

describe('cloud service pages', () => {
  afterEach(cleanup)

  it('has a page for every navigation entry, also on an empty state', () => {
    for (const [key] of GCP_SERVICE_NAV) expect(gcpServicePage(key, {})?.title, key).toBeTruthy()
    for (const [key] of AZURE_SERVICE_NAV) expect(azureServicePage(key, {})?.title, key).toBeTruthy()
    expect(gcpServicePage('instances', {})).toBeNull()
    expect(azureServicePage('vms', {})).toBeNull()
  })

  it('a row action and a create form send svc_cli, and the answer is shown', async () => {
    const action = vi.fn(async () => ({ ok: true, stdout: 'done' }))
    const st = { svc: { redis: [{ name: 'c1', region: 'us-central1', tier: 'STANDARD', memorySizeGb: 1, host: 'h', state: 'READY' }] } }
    render(<CloudServicePage page={gcpServicePage('redis', st)} tool="gcloud" api={{ action }} sessionId="s1" busy={false} run={run} />)
    await click('Failover c1')
    expect(action).toHaveBeenLastCalledWith('s1', 'svc_cli', { binary: 'gcloud', tokens: ['redis', 'instances', 'failover', 'c1', '--region=us-central1'] })
    await click('Create instance')
    expect(action).toHaveBeenLastCalledWith('s1', 'svc_cli', { binary: 'gcloud', tokens: ['redis', 'instances', 'create', 'cache-1', '--region=us-central1', '--tier=basic', '--size=1'] })
    expect(screen.getByRole('status').textContent).toContain('done')
  })

  it('shows the refusal the server sends', async () => {
    const action = vi.fn(async () => { throw { response: { data: { ok: false, stderr: 'ERROR: not allowed' } } } })
    const st = { resource_groups: [{ name: 'rg' }], svc: {} }
    render(<CloudServicePage page={azureServicePage('redis', st)} tool="az" api={{ action }} sessionId="s1" busy={false} run={run} />)
    await click('Create cache')
    expect(screen.getByRole('status').textContent).toContain('ERROR: not allowed')
  })
})
