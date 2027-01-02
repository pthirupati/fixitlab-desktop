import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Drills from './Drills'
import { drillApi } from '../../api/drills'

vi.mock('../../api/drills', () => ({
  drillApi: {
    queue: vi.fn(async () => ({ ready: [{ id: 'user-add', topic: 'Users', task: 'Create the user amara.', seen: false }], total: 1, learned: 0, next_due: null })),
    attempt: vi.fn(async (id, lines) => ({ outputs: lines.map(() => ''), passed: lines.includes('useradd amara') })),
    reveal: vi.fn(),
  },
}))

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('command drills', () => {
  it('sends every typed line and moves on once the drill passes', async () => {
    render(<MemoryRouter><Drills /></MemoryRouter>)
    const type = async (text) => {
      const input = await screen.findByLabelText('Command')
      fireEvent.change(input, { target: { value: text } })
      fireEvent.submit(input.closest('form'))
      await screen.findByText(`$ ${text}`)
    }
    await type('id amara')
    await type('useradd amara')
    expect(drillApi.attempt).toHaveBeenLastCalledWith('user-add', ['id amara', 'useradd amara'])
    fireEvent.click(await screen.findByRole('button', { name: 'Next drill' }))
    expect(screen.getByText(/Nothing more is due/)).toBeTruthy()
  })
})
