// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { DeployFromTemplateModal, GrowDisk } from './VmwareTemplateDeploy'

afterEach(() => cleanup())

const templates = [{ id: 't1', name: 'rhel8-template', guest_os_version: 'RHEL 8.6' }, { id: 't2', name: 'ubuntu-2204-template', guest_os: 'Ubuntu' }]
const hosts = [{ id: 'h1', name: 'esxi-01', status: 'connected' }, { id: 'h2', name: 'esxi-02', status: 'connected' }, { id: 'h3', name: 'esxi-03', status: 'connected', maintenance: true }]
const datastores = [{ id: 'd1', name: 'ds-ssd', accessible: true }, { id: 'd2', name: 'ds-nfs', accessible: true }, { id: 'd3', name: 'ds-down', accessible: false }]
const networks = [{ id: 'n1', name: 'VM Network' }, { id: 'n2', name: 'Prod-VLAN-120' }]

describe('DeployFromTemplateModal', () => {
  it('sends placement, customization and power-on, and omits customization when left blank', async () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    const onClose = vi.fn()
    render(<DeployFromTemplateModal templates={templates} hosts={hosts} datastores={datastores} networks={networks} onClose={onClose} onAction={onAction} />)
    const selects = screen.getAllByRole('combobox')
    expect(screen.queryByText('esxi-03')).toBeNull()
    expect(screen.queryByText('ds-down')).toBeNull()
    fireEvent.change(selects[0], { target: { value: 'rhel8-template' } })
    fireEvent.change(screen.getByPlaceholderText('virtual machine name'), { target: { value: 'web-clone-01' } })
    fireEvent.change(selects[1], { target: { value: 'h2' } })
    fireEvent.change(selects[2], { target: { value: 'd2' } })
    fireEvent.change(selects[3], { target: { value: 'n2' } })
    fireEvent.change(screen.getByLabelText('Guest host name'), { target: { value: 'web-clone-01' } })
    fireEvent.change(screen.getByLabelText('Guest IP address'), { target: { value: '10.20.30.71' } })
    fireEvent.click(screen.getByLabelText('Power on after deployment'))
    fireEvent.click(screen.getByRole('button', { name: 'Deploy' }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(onAction).toHaveBeenCalledWith('deploy_from_template', {
      template_name: 'rhel8-template', vm_name: 'web-clone-01', host_id: 'h2', datastore_id: 'd2', network_id: 'n2', power_on: true,
      customization: { hostname: 'web-clone-01', ip: '10.20.30.71' },
    })
  })

  it('leaves customization out when no guest identity is typed', async () => {
    const onAction = vi.fn(async () => ({ ok: true }))
    render(<DeployFromTemplateModal templates={templates} hosts={hosts} datastores={datastores} networks={networks} onClose={vi.fn()} onAction={onAction} />)
    fireEvent.change(screen.getByPlaceholderText('virtual machine name'), { target: { value: 'x1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Deploy' }))
    await waitFor(() => expect(onAction).toHaveBeenCalled())
    expect(onAction.mock.calls[0][1]).not.toHaveProperty('customization')
    expect(onAction.mock.calls[0][1]).toMatchObject({ template_name: 'rhel8-template', power_on: false })
  })

  it('shows the refusal and stays open', async () => {
    const onAction = vi.fn(async () => { throw { response: { data: { error: 'IP address 10.20.30.41 is already in use by another VM' } } } })  // eslint-disable-line no-throw-literal
    const onClose = vi.fn()
    render(<DeployFromTemplateModal templates={templates} hosts={hosts} datastores={datastores} networks={networks} onClose={onClose} onAction={onAction} />)
    fireEvent.change(screen.getByPlaceholderText('virtual machine name'), { target: { value: 'x1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Deploy' }))
    await waitFor(() => expect(screen.getByTestId('deploy-template-error').textContent).toMatch(/already in use/))
    expect(onClose).not.toHaveBeenCalled()
  })
})

describe('GrowDisk', () => {
  it('only enables Grow for a larger size and sends the new size', () => {
    const onGrow = vi.fn()
    render(<GrowDisk disk={{ id: 'd6', label: 'Hard disk 6', capacity_gb: 25 }} busy={false} onGrow={onGrow} />)
    const button = screen.getByRole('button', { name: 'Grow' })
    expect(button.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('New size in GB for Hard disk 6'), { target: { value: '50' } })
    expect(button.disabled).toBe(false)
    fireEvent.click(button)
    expect(onGrow).toHaveBeenCalledWith(50)
    fireEvent.change(screen.getByLabelText('New size in GB for Hard disk 6'), { target: { value: '10' } })
    expect(button.disabled).toBe(true)
  })
})
