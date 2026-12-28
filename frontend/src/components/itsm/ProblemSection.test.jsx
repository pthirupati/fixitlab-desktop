// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/react'

const { api } = vi.hoisted(() => ({ api: { raiseProblem: vi.fn(async () => ({ data: { id: 'i' } })), updateProblem: vi.fn(async () => ({ data: { id: 'i' } })) } }))
vi.mock('../../api/itsm', () => ({ itsmApi: api }))

import ProblemSection from './ProblemSection'

const incident = { id: 'i', ticket_type: 'incident', children: [] }

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('ProblemSection', () => {
  it('opens a problem record from the incident', async () => {
    const onUpdated = vi.fn()
    render(<ProblemSection ticket={incident} onUpdated={onUpdated} />)
    fireEvent.click(screen.getByText('Open a problem record'))
    await waitFor(() => expect(onUpdated).toHaveBeenCalledWith({ id: 'i' }))
    expect(api.raiseProblem).toHaveBeenCalledWith('i')
  })

  it('sends the root cause and permanent fix when resolving', async () => {
    const child = { id: 'p', number: 'PRB1', ticket_type: 'problem', state: 'new', state_label: 'New', problem: {} }
    render(<ProblemSection ticket={{ ...incident, children: [child] }} onUpdated={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('Root cause'), { target: { value: 'cause' } })
    fireEvent.change(screen.getByLabelText('Permanent fix'), { target: { value: 'fix' } })
    fireEvent.click(screen.getByText('Resolve problem'))
    await waitFor(() => expect(api.updateProblem).toHaveBeenCalledWith('p', { root_cause: 'cause', workaround: '', permanent_fix: 'fix', resolve: true }))
  })
})
