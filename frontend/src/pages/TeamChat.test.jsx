import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import TeamChat from './TeamChat'
import { jiraApi } from '../api/jira'

vi.mock('../api/jira', () => ({ jiraApi: { getBoard: vi.fn(), getIssue: vi.fn(), addComment: vi.fn() } }))

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Team chat', () => {
  it('sends a message to the chosen team on the ticket', async () => {
    jiraApi.getBoard.mockResolvedValue({ data: { columns: { 'To Do': [{ key: 'FIX-1', summary: 'Disk full' }] } } })
    jiraApi.getIssue.mockResolvedValue({ data: { issue_key: 'FIX-1', comments: [] } })
    jiraApi.addComment.mockResolvedValue({ data: {
      issue_key: 'FIX-1', comments: [{ author: 'Me', text: '@storage team add a disk', created_at: '2026-01-01T00:00:00Z' }],
      team_reply: { scheduled: true, pending_author: 'Storage Team', delay_seconds: 30 },
    } })
    render(<MemoryRouter><TeamChat /></MemoryRouter>)
    await screen.findByText('No messages yet.')
    fireEvent.change(screen.getByLabelText('Team to ask'), { target: { value: 'storage' } })
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'add a disk' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(jiraApi.addComment).toHaveBeenCalledWith('FIX-1', '@storage team add a disk'))
    expect(await screen.findByText('Storage Team is working on it.')).toBeTruthy()
  })
})
