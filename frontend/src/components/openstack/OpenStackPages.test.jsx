import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { useActionForm, GradedInstances, GradedSecurityGroups, GradedRouters, GradedFloatingIps, GradedVolumes } from './OpenStackPages'
import { OPS } from './OpenStackOps'
import { openstackApi } from '../../api/openstack'

vi.mock('../../api/openstack', () => ({ openstackApi: { action: vi.fn(() => Promise.resolve({ ok: true })) } }))

const st = {
  flavors: [{ name: 'm1.small' }], images: [{ name: 'ubuntu-22.04' }], networks: [{ name: 'private', subnets: [{ name: 'private-subnet', cidr: '10.0.0.0/24', gateway: '10.0.0.1', pools: [] }] }],
  instances: [{ id: 'i1', name: 'portal-01', status: 'ACTIVE', flavor: 'm1.small', network: 'private', private_ip: '10.0.0.11', floating_ip: '172.24.4.110', security_groups: ['default'], host: 'compute-02', key_name: '' }],
  security_groups: [{ name: 'default', rules: [{ id: 'r1', direction: 'ingress', protocol: 'tcp', port_min: 22, port_max: 22, remote: '0.0.0.0/0' }] }, { name: 'web', rules: [] }],
  routers: [{ name: 'router1', status: 'DOWN', admin_state: false, external_network: 'public', interfaces: [{ subnet: 'private-subnet', ip: '10.0.0.1' }] }],
  floating_ips: [{ id: 'f1', address: '172.24.4.110', pool: 'public', status: 'ACTIVE', instance: 'i1' }, { id: 'f2', address: '172.24.4.111', pool: 'public', status: 'DOWN', instance: null }],
  volumes: [{ id: 'v1', name: 'db-data', size_gb: 50, status: 'in-use', attached_to: 'i1', device: '/dev/vdb' }],
  projects: [], users: [], hosts: [], keypairs: [], volume_snapshots: [], heat_stacks: [],
}

function Harness({ children }) {
  const ui = useActionForm({ st, sessionId: 's1', run: (fn) => fn() })
  return <>{children(ui)}{ui.modal}</>
}

describe('graded Horizon pages open the same operation forms the CLI uses', () => {
  it('shows security groups, key and floating IP of each server and offers per-row actions', () => {
    render(<Harness>{(ui) => <GradedInstances st={st} ui={ui} busy={false} onStart={() => {}} onStop={() => {}} />}</Harness>)
    expect(screen.getByText(/172\.24\.4\.110/)).toBeTruthy()
    expect(screen.getByText('default')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('More actions for portal-01'), { target: { value: 'addsg' } })
    const form = screen.getByTestId('os-op-add_server_sg')
    expect(form.querySelector('input').value).toBe('portal-01')
  })

  it('security group page lists rules with their IDs and deletes through the rule form', () => {
    render(<Harness>{(ui) => <GradedSecurityGroups st={st} ui={ui} busy={false} />}</Harness>)
    expect(screen.getByTestId('os-sg-rules').textContent).toContain('r1')
    fireEvent.click(screen.getByText('Delete rule'))
    const form = screen.getByTestId('os-op-delete_security_group_rule')
    expect(form.querySelector('input').value).toBe('r1')
    fireEvent.click(form.querySelector('button[type=submit]'))
    expect(openstackApi.action).toHaveBeenCalledWith('s1', 'delete_security_group_rule', { rule_id: 'r1' })
  })

  it('router page shows the admin state and offers enable for a router that is down', () => {
    render(<Harness>{(ui) => <GradedRouters st={st} ui={ui} busy={false} />}</Harness>)
    fireEvent.click(screen.getByText('Enable'))
    const form = screen.getByTestId('os-op-set_router')
    fireEvent.click(form.querySelector('button[type=submit]'))
    expect(openstackApi.action).toHaveBeenCalledWith('s1', 'set_router', { router: 'router1', enable: true })
  })

  it('floating IP page can release and associate; volume page can extend', () => {
    render(<Harness>{(ui) => <><GradedFloatingIps st={st} ui={ui} busy={false} /><GradedVolumes st={st} ui={ui} busy={false} /></>}</Harness>)
    expect(screen.getAllByText('Release').length).toBe(2)
    expect(screen.getByText('Associate')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('More actions for db-data'), { target: { value: 'extend' } })
    expect(screen.getByTestId('os-op-extend_volume')).toBeTruthy()
  })

  it('every new engine action has an operation form', () => {
    const actions = new Set(OPS.map((o) => o.action))
    ;['release_floating_ip', 'create_keypair', 'delete_keypair', 'create_network', 'create_subnet', 'create_router', 'set_router',
      'add_server_sg', 'remove_server_sg', 'create_project', 'create_user', 'set_user', 'create_security_group'].forEach((a) => expect(actions.has(a), a).toBe(true))
  })
})
