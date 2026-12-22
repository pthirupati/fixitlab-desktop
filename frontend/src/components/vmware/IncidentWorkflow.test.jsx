// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import IncidentWorkflow from './IncidentWorkflow'

afterEach(() => cleanup())

const WF = { enforce: true, vm: 'web-prod-01', notes: [], approved_seq: null }

describe('incident change-control form', () => {
  it('sends the note type and text, and clears the text only when the engine accepted it', async () => {
    const onAction = vi.fn()
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(true)
    render(<IncidentWorkflow workflow={WF} busy={false} onAction={onAction} />)
    const add = screen.getByRole('button', { name: 'Add note to incident' })
    expect(add.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Incident note'), { target: { value: 'sshd blocked' } })
    fireEvent.click(add)
    await waitFor(() => expect(onAction).toHaveBeenCalledWith('jira_add_note', { kind: 'findings', note: 'sshd blocked' }))
    expect(screen.getByLabelText('Incident note').value).toBe('sshd blocked') // refused: keep what was typed
    fireEvent.change(screen.getByTestId('incident-note-kind'), { target: { value: 'resolution' } })
    fireEvent.click(add)
    await waitFor(() => expect(onAction).toHaveBeenLastCalledWith('jira_add_note', { kind: 'resolution', note: 'sshd blocked' }))
    await waitFor(() => expect(screen.getByLabelText('Incident note').value).toBe(''))
  })

  it('requests approval once and shows existing notes', () => {
    const onAction = vi.fn()
    const { rerender } = render(<IncidentWorkflow workflow={{ ...WF, notes: [{ seq: 1, kind: 'findings', text: 'hung_task seen' }] }} busy={false} onAction={onAction} />)
    expect(screen.getByTestId('incident-note-findings').textContent).toMatch(/hung_task seen/)
    fireEvent.click(screen.getByTestId('incident-approval'))
    expect(onAction).toHaveBeenCalledWith('confirm_customer_reboot')
    rerender(<IncidentWorkflow workflow={{ ...WF, approved_seq: 2 }} busy={false} onAction={onAction} />)
    expect(screen.getByTestId('incident-approval').disabled).toBe(true)
    expect(screen.getByTestId('incident-approval').textContent).toMatch(/approved/)
  })

  it('is disabled while a request is in flight', () => {
    render(<IncidentWorkflow workflow={WF} busy onAction={vi.fn()} />)
    expect(screen.getByTestId('incident-approval').disabled).toBe(true)
  })
})
