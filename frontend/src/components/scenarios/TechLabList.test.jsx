import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import TechLabList from './TechLabList'
import { scenarioApi } from '../../api/scenarios'

vi.mock('../../api/scenarios', () => ({
  scenarioApi: {
    getTechnologyLabs: vi.fn(async (slug, f) => ({
      results: [{ id: 1, slug: 'a', title: `Lab page ${f.page}`, difficulty: 'easy', category: 'Disk', is_practice: false, completed: true }],
      count: 120, page: f.page, page_size: 50, categories: ['Disk'], difficulties: ['easy'], totals: { all: 120, scored: 100, practice: 20 },
    })),
  },
}))

afterEach(() => { cleanup(); vi.clearAllMocks() })

const last = () => scenarioApi.getTechnologyLabs.mock.calls.at(-1)[1]

describe('technology lab list', () => {
  it('asks the server for each page and filter, and goes back to the first page when a filter changes', async () => {
    render(<MemoryRouter><TechLabList slug="aws" category="" onCategoryChange={() => {}} /></MemoryRouter>)
    await screen.findByText('Lab page 1')
    expect(screen.getByRole('status').textContent).toBe('Showing 1–1 of 120 labs')
    expect(screen.getByText('Scored (100)')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /next/i }))
    await screen.findByText('Lab page 2')
    fireEvent.click(screen.getByText('Practice (20)'))
    await waitFor(() => expect(last()).toMatchObject({ scoring: 'practice', page: 1 }))
    fireEvent.change(screen.getByLabelText('Difficulty'), { target: { value: 'easy' } })
    await waitFor(() => expect(last()).toMatchObject({ scoring: 'practice', difficulty: 'easy', page: 1 }))
    fireEvent.change(screen.getByLabelText('Search these labs'), { target: { value: 'disk' } })
    await waitFor(() => expect(last().q).toBe('disk'))
  })
})
