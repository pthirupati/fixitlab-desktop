// @vitest-environment jsdom
import { render, screen, cleanup } from '@testing-library/react'
import { describe, it, expect, afterEach } from 'vitest'
import PlatformView from './PlatformView'

describe('PlatformView', () => {
  afterEach(cleanup)

  it('lists runs, deployments with their autoscaling and keys', () => {
    render(<PlatformView platform={{
      runs: [{ name: 'lora-night', status: 'failed' }],
      deploys: [{ name: 'chat', model: 'm', replicas: 2, autoscale: { min: 1, max: 4, target: 10 } }],
      keys: [{ name: 'shared', rpm: 60, revoked: true }],
    }} />)
    expect(screen.getByText('lora-night')).toBeTruthy()
    expect(screen.getByText('1 to 4, target queue 10')).toBeTruthy()
    expect(screen.getByText('yes')).toBeTruthy()
  })
})
