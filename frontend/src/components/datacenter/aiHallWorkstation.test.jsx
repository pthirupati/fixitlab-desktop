// @vitest-environment jsdom
import { useState } from 'react'
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { Workstation } from './aiHallWorkstation'

vi.mock('./aiHallPanels', () => ({ CaseCard: () => null }))
afterEach(cleanup)

function Bench({ exec }) {
  const [session, setSession] = useState({ host: 'workstation', lines: [], history: [], editor: null })
  return <Workstation hall={{ devices: [], tickets: [], workstation_ip: '10.0.0.1' }} exec={exec} session={session} setSession={setSession} onClose={() => {}} />
}

describe('AI hall workstation terminal', () => {
  it('runs pasted lines, recalls history and clears with Ctrl+L', async () => {
    const exec = vi.fn(async (cmd, host) => ({ ok: true, output: `ran ${cmd}`, host }))
    render(<Bench exec={exec} />)
    const input = screen.getByLabelText('Terminal command')
    const output = screen.getByTestId('aih-term-output')
    fireEvent.paste(input, { clipboardData: { getData: () => 'uptime\nnvidia-smi\n' } })
    await waitFor(() => expect(output.textContent).toContain('ran nvidia-smi'))
    expect(exec.mock.calls.map((c) => c[0])).toEqual(['uptime', 'nvidia-smi'])
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    expect(input.value).toBe('uptime')
    fireEvent.keyDown(input, { key: 'u', ctrlKey: true })
    expect(input.value).toBe('')
    fireEvent.keyDown(input, { key: 'l', ctrlKey: true })
    expect(output.textContent).toBe('')
  })
})
