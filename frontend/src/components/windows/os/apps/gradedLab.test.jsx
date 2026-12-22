// @vitest-environment jsdom
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import Terminal from './Terminal'
import EventViewer from './EventViewer'
import { useOS } from '../store'
import { APPS } from './registry'

/** In a graded Windows lab the console runs every line on the server model (the 'powershell' action), Event Viewer reads the
 *  server's real logs, and the client never changes state optimistically. */
describe('graded Windows lab console', () => {
  beforeEach(() => {
    Element.prototype.scrollTo = () => {}
    useOS.setState({ graded: false, gradedEvents: null, labCommand: null, labAction: null })
  })
  afterEach(() => cleanup())

  it('sends the typed line to the engine and prints its real stdout and stderr', async () => {
    const labCommand = vi.fn(async (cmd) => (cmd.startsWith('Foo')
      ? { ok: false, stdout: '', stderr: "Foo-Bar : The term 'Foo-Bar' is not recognized", cwd: 'C:\\Users\\Administrator' }
      : { ok: true, stdout: 'Name  Value\n----  -----', stderr: '', cwd: 'C:\\Users\\Administrator' }))
    useOS.setState({ graded: true, labCommand })
    const { container } = render(<Terminal win={{ id: 'w1', props: { shell: 'ps' } }} />)
    const input = container.querySelector('input')
    fireEvent.change(input, { target: { value: 'Get-Thing' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(container.textContent).toContain('Name  Value'))
    expect(labCommand).toHaveBeenCalledWith('Get-Thing', 'ps')
    fireEvent.change(input, { target: { value: 'Foo-Bar' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(container.textContent).toContain("is not recognized"))
    expect(container.querySelector('.err')).toBeTruthy()
  })

  it('does not run its own local simulation of a service command in a graded lab', async () => {
    const labCommand = vi.fn(async () => ({ ok: false, stdout: '', stderr: 'Start-Service : cannot be started', cwd: 'C:\\' }))
    useOS.setState({ graded: true, labCommand })
    const before = useOS.getState().services.map((s) => s.status).join()
    const { container } = render(<Terminal win={{ id: 'w2', props: { shell: 'ps' } }} />)
    const input = container.querySelector('input')
    fireEvent.change(input, { target: { value: 'Start-Service Spooler' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(labCommand).toHaveBeenCalled())
    expect(useOS.getState().services.map((s) => s.status).join()).toBe(before)
  })

  it('Event Viewer shows the server logs and reports a log as read', async () => {
    const labAction = vi.fn(async () => ({ ok: true }))
    useOS.setState({
      graded: true, labAction,
      gradedEvents: {
        System: [{ id: 7001, level: 'Error', src: 'Service Control Manager', time: '2026-10-26 08:00:00', msg: 'depends on', log: 'System', computer: 'X', kw: 'Classic', task: 'None' }],
        'DNS Server': [{ id: 6525, level: 'Warning', src: 'DNS', time: '2026-10-26 08:00:00', msg: 'refused', log: 'DNS Server', computer: 'X', kw: 'Classic', task: 'None' }],
      },
    })
    render(<EventViewer />)
    expect((await screen.findAllByText('7001')).length).toBeGreaterThan(0)
    fireEvent.click(screen.getByText('DNS Server'))
    expect((await screen.findAllByText('6525')).length).toBeGreaterThan(0)
    expect(labAction).toHaveBeenCalledWith('view_event_log', { log: 'DNS Server' })
  })

  it('does not change AD users or services locally when graded', () => {
    useOS.setState({ graded: true })
    const users = JSON.stringify(useOS.getState().adUsers)
    useOS.getState().modifyADUser(useOS.getState().adUsers[1].sam, { locked: false, enabled: false })
    useOS.getState().startService('Spooler')
    expect(JSON.stringify(useOS.getState().adUsers)).toBe(users)
  })

  it('role manager windows are read-only and say so in a graded lab', () => {
    useOS.setState({ graded: true })
    const Dns = APPS.DNSManager.c
    render(<Dns win={{ id: 'w3', props: {} }} />)
    expect(screen.getByTestId('winos-graded-readonly').textContent).toMatch(/PowerShell/)
  })
})
