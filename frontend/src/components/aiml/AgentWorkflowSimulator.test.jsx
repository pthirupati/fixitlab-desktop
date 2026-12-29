import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import AgentWorkflowSimulator from './AgentWorkflowSimulator'
import { aimlApi } from '../../api/aiml'

vi.mock('../../api/aiml', () => ({
  aimlApi: { getState: vi.fn(), configureNode: vi.fn(), moveNode: vi.fn() },
}))
vi.mock('../lab/LabChromeBar', () => ({ default: ({ children }) => <div>{children}</div> }))

const STATE = {
  graph: {
    nodes: [
      { id: 'trigger1', type: 'trigger', label: 'Start', x: 40, y: 40, config: { kind: 'ticket' } },
      { id: 'agent1', type: 'agent', label: 'Planner', x: 1400, y: 40, config: { max_iters: 3, tools: ['db_query'] } },
    ],
    edges: [],
  },
  palette: [],
  catalog: {},
  summary: {},
  last_run: { ok: true, trace: [], usage: { total_tokens: 12, cost_usd: 0.000024, latency_ms: 244, tool_calls: 1 } },
}

describe('AgentWorkflowSimulator', () => {
  afterEach(cleanup)
  beforeEach(() => {
    vi.clearAllMocks()
    aimlApi.getState.mockResolvedValue(STATE)
    aimlApi.configureNode.mockResolvedValue({ ok: true })
    aimlApi.moveNode.mockResolvedValue({ ok: true })
  })

  it('says on the canvas that it is simulated, including the usage figures', async () => {
    render(<AgentWorkflowSimulator sessionId="s1" scenario={{ slug: 'x' }} />)
    expect(await screen.findByText('Planner')).toBeTruthy()
    expect(screen.getByTestId('agent-simulated').textContent).toBe('Simulated')
    expect(screen.getByTestId('agent-simulated-note').textContent).toMatch(/no AI model or network/)
    expect(screen.getByTestId('agent-usage').textContent).toMatch(/Simulated usage.*12 tokens/)
  })

  it('saves a text setting once, on blur, not on every key', async () => {
    render(<AgentWorkflowSimulator sessionId="s1" scenario={{ slug: 'x' }} />)
    fireEvent.click(await screen.findByText('Start'))
    const input = screen.getByPlaceholderText('ticket / webhook / chat')
    fireEvent.change(input, { target: { value: 'web' } })
    fireEvent.change(input, { target: { value: 'webhook' } })
    expect(aimlApi.configureNode).not.toHaveBeenCalled()
    fireEvent.blur(input)
    await waitFor(() => expect(aimlApi.configureNode).toHaveBeenCalledTimes(1))
    expect(aimlApi.configureNode).toHaveBeenCalledWith('s1', 'trigger1', { kind: 'webhook' }, true)
  })

  it('saves where a node was dropped', async () => {
    render(<AgentWorkflowSimulator sessionId="s1" scenario={{ slug: 'x' }} />)
    const title = await screen.findByText('Start')
    fireEvent.mouseDown(title, { button: 0, clientX: 50, clientY: 50 })
    fireEvent.mouseMove(window, { clientX: 150, clientY: 90 })
    fireEvent.mouseUp(window)
    await waitFor(() => expect(aimlApi.moveNode).toHaveBeenCalledWith('s1', 'trigger1', 140, 80))
  })

  it('configures an agent node', async () => {
    render(<AgentWorkflowSimulator sessionId="s1" scenario={{ slug: 'x' }} />)
    fireEvent.click(await screen.findByText('Planner'))
    fireEvent.click(screen.getByLabelText('http_get'))
    await waitFor(() => expect(aimlApi.configureNode).toHaveBeenCalledWith('s1', 'agent1', { tools: ['db_query', 'http_get'] }, true))
  })
})
