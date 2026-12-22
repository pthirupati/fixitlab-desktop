import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { OPS, buildPayload, OpenStackOperations, OpenStackShell } from './OpenStackOps'
import { openstackApi } from '../../api/openstack'

vi.mock('../../api/openstack', () => ({
  openstackApi: { action: vi.fn(() => Promise.resolve({ ok: true })), cli: vi.fn(() => Promise.resolve({ ok: true, stdout: 'hello', stderr: '' })) },
}))

const op = (name) => OPS.find((o) => o.action === name)

describe('buildPayload', () => {
  it('turns the compute-service form into enable/disable flags', () => {
    expect(buildPayload(op('set_compute_service'), { host: 'compute-02', mode: 'enable' })).toEqual({ host: 'compute-02', enable: true })
    expect(buildPayload(op('set_compute_service'), { host: 'compute-01', mode: 'disable', reason: 'firmware' }))
      .toEqual({ host: 'compute-01', reason: 'firmware', disable: true })
  })
  it('collects stack parameters', () => {
    const p = buildPayload(op('update_heat_stack'), { name: 'web-tier-v2', flavor: 'm1.medium', key_name: 'lab-key' })
    expect(p).toEqual({ name: 'web-tier-v2', parameters: { flavor: 'm1.medium', key_name: 'lab-key' } })
  })
  it('wraps the security group and keeps the force flag boolean', () => {
    expect(buildPayload(op('create_instance'), { name: 'a', security_group: 'web' }).security_groups).toEqual(['web'])
    expect(buildPayload(op('create_volume_snapshot'), { volume: 'v', snapshot_name: 's', force: true }).force).toBe(true)
  })
})

describe('OpenStackOperations', () => {
  it('submits the chosen action with the typed values', async () => {
    const run = vi.fn((fn) => fn())
    render(<OpenStackOperations st={{ flavors: [], images: [], networks: [], instances: [], hosts: [] }} sessionId="s1" run={run} busy={false} />)
    fireEvent.click(screen.getByRole('tab', { name: 'Network' }))
    const form = screen.getByTestId('os-op-set_router_gateway')
    const inputs = form.querySelectorAll('input')
    fireEvent.change(inputs[0], { target: { value: 'edge-router' } })
    fireEvent.change(inputs[1], { target: { value: 'public' } })
    fireEvent.click(form.querySelector('button'))
    expect(openstackApi.action).toHaveBeenCalledWith('s1', 'set_router_gateway', { router: 'edge-router', network: 'public' })
  })
})

describe('OpenStackShell', () => {
  it('runs a typed command through the cli action and prints the output', async () => {
    render(<OpenStackShell sessionId="s1" refresh={() => {}} identity={{ user: 'admin', project: 'fixitlab-prod' }} />)
    fireEvent.change(screen.getByTestId('os-shell-input'), { target: { value: 'server list' } })
    fireEvent.click(screen.getByTestId('os-shell-run'))
    await waitFor(() => expect(screen.getByText('hello')).toBeTruthy())
    expect(openstackApi.cli).toHaveBeenCalledWith('s1', 'openstack server list')
  })
})
