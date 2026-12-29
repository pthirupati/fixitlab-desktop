// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { act, render, screen, cleanup, fireEvent } from '@testing-library/react'
import CrossTechConsoles, { crossTechConsoles } from './CrossTechConsoles'
import { useSidePanel } from '../../store/sidePanelStore'

vi.mock('./labSimLoader', () => {
  const sim = (name) => function Sim() { return <div>{name} console</div> }
  return {
    LazyAwsLabOverlay: sim('aws'), LazyAwxSimulator: sim('awx'), LazyAzureConsole: sim('azure'),
    LazyBaremetalSimulator: sim('maas'), LazyCicdPipelineSim: sim('cicd'), LazyDatacenterSimulator: sim('dc'),
    LazyGcpConsole: sim('gcp'), LazyK8sConsole: sim('k8s'), LazyLxdConsole: sim('lxd'),
    LazyMonitoringSimulator: sim('mon'), LazyTerraformSimulator: sim('tf'),
  }
})

const show = (props) => {
  const onOpen = vi.fn()
  const onClose = vi.fn()
  render(<CrossTechConsoles sessionId="s1" scenario={{ slug: 'xt-x' }} active={null} onOpen={onOpen} onClose={onClose} {...props} />)
  return { onOpen, onClose }
}

describe('cross-technology consoles', () => {
  afterEach(() => { cleanup(); useSidePanel.getState().close() })

  it('reads the list the lab session carries', () => {
    expect(crossTechConsoles({ crosstech_consoles: ['k8s'] })).toEqual(['k8s'])
    expect(crossTechConsoles({ consoles: ['k8s'] })).toEqual([])
    expect(crossTechConsoles(undefined)).toEqual([])
  })

  it('offers every console of the ticket and keeps the terminal as the first screen', () => {
    const { onOpen } = show({ consoles: ['k8s', 'aws', 'terraform', 'terminal'] })
    expect(onOpen).not.toHaveBeenCalled()
    for (const label of ['Open Kubernetes', 'Open AWS', 'Open Terraform']) screen.getByRole('button', { name: label })
    fireEvent.click(screen.getByRole('button', { name: 'Open Terraform' }))
    expect(onOpen).toHaveBeenCalledWith('terraform')
  })

  it('shows the chosen console over the terminal', () => {
    show({ consoles: ['k8s', 'terminal'], active: 'k8s' })
    screen.getByText('k8s console')
  })

  it('opens the first console when no part of the ticket is on a server', () => {
    const { onOpen } = show({ consoles: ['datacenter', 'vmware'] })
    expect(onOpen).toHaveBeenCalledWith('datacenter')
  })

  it('opens vCenter in the side panel', () => {
    show({ consoles: ['vmware', 'terminal'] })
    fireEvent.click(screen.getByRole('button', { name: 'Open vCenter' }))
    expect(useSidePanel.getState().panel).toMatchObject({ type: 'vmware', sessionId: 's1', scenario: 'xt-x' })
  })

  it('follows a cloud-console link from the Terraform workspace', () => {
    const { onOpen } = show({ consoles: ['terraform', 'terminal'] })
    act(() => { window.dispatchEvent(new CustomEvent('fixitlab:open-companion', { detail: { kind: 'aws' } })) })
    expect(onOpen).toHaveBeenCalledWith('aws')
  })
})
