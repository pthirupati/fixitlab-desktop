// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import K8sCloudView from './K8sCloudView'

afterEach(cleanup)

describe('K8sCloudView', () => {
  it('lists the cluster, pools and access grants', () => {
    render(<K8sCloudView cloud={{
      title: 'Amazon EKS',
      cluster: { name: 'shop', region: 'us-east-1', version: '1.37', status: 'ACTIVE' },
      pools: [{ name: 'general', size: 'm5.large', count: 2, version: '1.37', status: 'ACTIVE' }],
      access: [{ principal: 'platform-admin', level: 'admin', policies: ['cluster creator'] }],
      addons: [],
    }} />)
    expect(screen.getByText('general')).toBeTruthy()
    expect(screen.getByText('cluster creator')).toBeTruthy()
    expect(screen.getByText('No add-ons installed.')).toBeTruthy()
  })

  it('says when there is no cluster yet', () => {
    render(<K8sCloudView cloud={{ title: 'Azure AKS', cluster: null, pools: [], access: [], addons: [] }} />)
    expect(screen.getByText('No cluster yet.')).toBeTruthy()
  })
})
