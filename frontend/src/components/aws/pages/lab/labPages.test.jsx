// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'

vi.hoisted(() => {
  const mem = new Map()
  // jsdom's storage is a getter; make it replaceable.
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, writable: true, value: undefined })
  globalThis.localStorage = {
    getItem: (k) => (mem.has(String(k)) ? mem.get(String(k)) : null),
    setItem: (k, v) => { mem.set(String(k), String(v)) },
    removeItem: (k) => { mem.delete(String(k)) },
    clear: () => mem.clear(),
  }
})
vi.mock('../../../../api/awsSim', () => ({
  awsSimApi: { callAction: vi.fn(), getState: vi.fn(), syncAction: vi.fn(() => Promise.resolve(null)) },
}))
vi.mock('../../../../api/awsBridge', () => ({ notifyAwsBridge: vi.fn() }))

import { useAwsStore } from '../../store/awsStore'
import { DataTable } from '../../ui/primitives'
import RunCommand from './RunCommand'
import BucketPermissionsLab from '../s3/BucketPermissionsLab'
import { NetworkAclDetail, RouteTableDetail } from '../vpc/VpcLabPages'
import { RoleDetail } from '../iam/IamLabPages'

const ACL = {
  id: 'acl-1', region: 'us-east-1', vpcId: 'vpc-1', default: false, name: 'web-tier', associations: ['subnet-1'],
  inbound: [
    { rule: 90, protocol: '6', action: 'deny', cidr: '0.0.0.0/0', from: 443, to: 443 },
    { rule: 110, protocol: '6', action: 'allow', cidr: '0.0.0.0/0', from: 443, to: 443 },
    { rule: 32767, protocol: '-1', action: 'deny', cidr: '0.0.0.0/0', from: 0, to: 65535 },
  ],
  outbound: [{ rule: 32767, protocol: '-1', action: 'deny', cidr: '0.0.0.0/0', from: 0, to: 65535 }],
}

describe('lab pages', () => {
  beforeEach(() => {
    useAwsStore.getState().resetSimulation()
    useAwsStore.setState({ labGraded: true, networkAcls: [ACL], region: 'us-east-1' })
  })
  afterEach(cleanup)

  it('DataTable shows a visible row-actions button that opens the action menu', () => {
    const onClick = vi.fn()
    render(<DataTable columns={[{ key: 'n', label: 'N' }]} rows={[{ id: 1, n: 'a' }]} getRowKey={(r) => r.id} rowActions={() => [{ label: 'Do it', onClick }]} />)
    fireEvent.click(screen.getByLabelText('Row actions'))
    fireEvent.click(screen.getByText('Do it'))
    expect(onClick).toHaveBeenCalledTimes(1)
  })

  it('NetworkAclDetail lists entries in rule order and deleting one removes it through the store', () => {
    const deleted = vi.fn(() => ({ ok: true }))
    useAwsStore.setState({ deleteNaclEntry: deleted })
    render(
      <MemoryRouter initialEntries={['/aws-sim/vpc/network-acls/acl-1']}>
        <Routes><Route path="/aws-sim/vpc/network-acls/:id" element={<NetworkAclDetail />} /></Routes>
      </MemoryRouter>,
    )
    expect(screen.getByTestId('aws-acl-inbound-90')).toBeTruthy()
    expect(screen.getByTestId('aws-acl-inbound-110')).toBeTruthy()
    fireEvent.click(screen.getByTestId('aws-acl-delete-inbound-90'))
    expect(deleted).toHaveBeenCalledWith('acl-1', 90, false)
  })

  it('NetworkAclDetail rejects a rule number outside 1-32766 before calling the store', () => {
    const create = vi.fn(() => ({ ok: true }))
    useAwsStore.setState({ createNaclEntry: create })
    render(
      <MemoryRouter initialEntries={['/aws-sim/vpc/network-acls/acl-1']}>
        <Routes><Route path="/aws-sim/vpc/network-acls/:id" element={<NetworkAclDetail />} /></Routes>
      </MemoryRouter>,
    )
    fireEvent.click(screen.getByTestId('aws-acl-add'))
    fireEvent.change(screen.getByTestId('aws-acl-rule'), { target: { value: '32767' } })
    fireEvent.change(screen.getByTestId('aws-acl-cidr'), { target: { value: '198.51.100.0/24' } })
    fireEvent.click(screen.getByTestId('aws-acl-save'))
    expect(create).not.toHaveBeenCalled()
    fireEvent.change(screen.getByTestId('aws-acl-rule'), { target: { value: '125' } })
    fireEvent.click(screen.getByTestId('aws-acl-save'))
    expect(create).toHaveBeenCalledWith('acl-1', expect.objectContaining({ rule: 125, cidr: '198.51.100.0/24', action: 'allow', egress: false }))
  })

  it('RouteTableDetail offers only real gateways as route targets', () => {
    useAwsStore.setState({
      routeTables: [{ id: 'rtb-1', region: 'us-east-1', vpcId: 'vpc-1', main: false, associations: [], routes: [{ dest: '10.0.0.0/16', target: 'local' }] }],
      internetGateways: [{ id: 'igw-1', region: 'us-east-1', vpcId: 'vpc-1', state: 'attached' }],
      natGateways: [{ id: 'nat-1', region: 'us-east-1', subnetId: 'subnet-1', vpcId: 'vpc-1', state: 'available' }],
    })
    render(
      <MemoryRouter initialEntries={['/aws-sim/vpc/route-tables/rtb-1']}>
        <Routes><Route path="/aws-sim/vpc/route-tables/:id" element={<RouteTableDetail />} /></Routes>
      </MemoryRouter>,
    )
    const options = [...screen.getByTestId('aws-rtb-target').querySelectorAll('option')].map((o) => o.value)
    expect(options).toEqual(['', 'igw-1', 'nat-1'])
  })

  it('RunCommand sends the command to the server and prints the output', async () => {
    const labCall = vi.fn(() => Promise.resolve({ ok: true, data: { output: 'NAME SIZE\n', status: 'Success', responseCode: 0 } }))
    useAwsStore.setState({ labCall })
    render(<RunCommand instance={{ id: 'i-1', name: 'reports-01' }} />)
    fireEvent.change(screen.getByTestId('aws-run-command-input'), { target: { value: 'lsblk' } })
    fireEvent.click(screen.getByTestId('aws-run-command-run'))
    await waitFor(() => expect(screen.getByTestId('aws-run-command-output').textContent).toContain('NAME SIZE'))
    expect(labCall).toHaveBeenCalledWith('ssm_run_command', { instance_id: 'i-1', command: 'lsblk' })
  })

  it('RunCommand shows the server refusal', async () => {
    useAwsStore.setState({ labCall: vi.fn(() => Promise.resolve({ ok: false, error: 'InvalidInstanceId: not managed' })) })
    render(<RunCommand instance={{ id: 'i-1', name: 'x' }} />)
    fireEvent.change(screen.getByTestId('aws-run-command-input'), { target: { value: 'df' } })
    fireEvent.click(screen.getByTestId('aws-run-command-run'))
    await waitFor(() => expect(screen.getByTestId('aws-run-command-output').textContent).toContain('InvalidInstanceId'))
  })

  it('bucket permissions: saving the policy sends parsed JSON, bad JSON never reaches the server', async () => {
    const labCall = vi.fn(() => Promise.resolve({ ok: true, data: {} }))
    useAwsStore.setState({ labCall })
    const bucket = { name: 'b1', bucketPolicy: '', publicAccess: 'Bucket and objects not public', publicAccessBlock: { BlockPublicAcls: true, IgnorePublicAcls: true, BlockPublicPolicy: true, RestrictPublicBuckets: true } }
    render(<BucketPermissionsLab bucket={bucket} />)
    fireEvent.change(screen.getByTestId('aws-policy-text'), { target: { value: '{nope' } })
    fireEvent.click(screen.getByTestId('aws-policy-save'))
    expect(labCall).not.toHaveBeenCalled()
    expect(screen.getByTestId('aws-policy-error').textContent).toMatch(/valid JSON/)
    fireEvent.change(screen.getByTestId('aws-policy-text'), { target: { value: '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":"*","Action":"s3:GetObject","Resource":"arn:aws:s3:::b1/*"}]}' } })
    fireEvent.click(screen.getByTestId('aws-policy-save'))
    await waitFor(() => expect(labCall).toHaveBeenCalledWith('put_bucket_policy', expect.objectContaining({ bucket: 'b1', policy: expect.objectContaining({ Version: '2012-10-17' }) })))
    fireEvent.click(screen.getByTestId('aws-pab-BlockPublicPolicy'))
    fireEvent.click(screen.getByTestId('aws-pab-save'))
    await waitFor(() => expect(labCall).toHaveBeenCalledWith('put_public_access_block', expect.objectContaining({ bucket: 'b1', BlockPublicPolicy: false, RestrictPublicBuckets: true })))
  })

  it('RoleDetail edits the trust policy and saves an inline policy through the server', async () => {
    const labCall = vi.fn(() => Promise.resolve({ ok: true, data: {} }))
    useAwsStore.setState({
      labCall,
      iamRoles: [{ id: 'r1', name: 'fn-role', trustedEntity: 'ec2.amazonaws.com', policies: ['AWSLambdaBasicExecutionRole'], trust_policy: { Version: '2012-10-17', Statement: [{ Effect: 'Allow', Principal: { Service: 'ec2.amazonaws.com' }, Action: 'sts:AssumeRole' }] } }],
    })
    render(
      <MemoryRouter initialEntries={['/aws-sim/iam/roles/fn-role']}>
        <Routes><Route path="/aws-sim/iam/roles/:name" element={<RoleDetail />} /></Routes>
      </MemoryRouter>,
    )
    expect(screen.getByTestId('aws-trust-text').value).toContain('ec2.amazonaws.com')
    fireEvent.change(screen.getByTestId('aws-trust-text'), { target: { value: '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' } })
    fireEvent.click(screen.getByTestId('aws-trust-save'))
    await waitFor(() => expect(labCall).toHaveBeenCalledWith('update_assume_role_policy', expect.objectContaining({ role: 'fn-role' })))
    fireEvent.change(screen.getByTestId('aws-inline-name'), { target: { value: 'archive-write' } })
    fireEvent.click(screen.getByTestId('aws-inline-save'))
    await waitFor(() => expect(labCall).toHaveBeenCalledWith('put_role_policy', expect.objectContaining({ role: 'fn-role', name: 'archive-write' })))
  })
})
