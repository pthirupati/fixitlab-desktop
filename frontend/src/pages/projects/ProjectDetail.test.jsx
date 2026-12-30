import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import ProjectDetail from './ProjectDetail'
import { projectApi } from '../../api/projects'

vi.mock('../../api/projects', () => ({ projectApi: { get: vi.fn(), start: vi.fn(), updateTask: vi.fn() } }))

const task = (over) => ({
  id: 1, jira_key: 'B-1', title: 'First', description: 'Do the first thing', acceptance_criteria: 'It works',
  user_status: 'todo', stage_id: null, depends_on: null, check_lab: null, ...over,
})

function show() {
  return render(
    <MemoryRouter initialEntries={['/projects/p']}>
      <Routes><Route path="/projects/:slug" element={<ProjectDetail />} /></Routes>
    </MemoryRouter>,
  )
}

describe('ProjectDetail', () => {
  beforeEach(() => vi.clearAllMocks())
  afterEach(cleanup)

  it('says what to do and marks a task done', async () => {
    projectApi.get.mockResolvedValue({ id: 7, slug: 'p', title: 'P', description: 'd', tasks: [task()], stages: [] })
    projectApi.updateTask.mockResolvedValue({})
    show()
    expect(await screen.findByText('Do the first thing')).toBeTruthy()
    expect(screen.getByText('It works')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    await waitFor(() => expect(projectApi.updateTask).toHaveBeenCalledWith(7, 1, { status: 'done' }))
  })

  it('does not allow done before the check lab is passed', async () => {
    projectApi.get.mockResolvedValue({
      id: 7, slug: 'p', title: 'P', description: 'd', stages: [],
      tasks: [task({ check_lab: { id: 3, slug: 'l', title: 'The lab', passed: false } })],
    })
    show()
    expect((await screen.findByRole('button', { name: 'Done' })).disabled).toBe(true)
  })

  it('offers a retry when loading fails rather than saying not found', async () => {
    projectApi.get.mockRejectedValue({ response: { status: 500 } })
    show()
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeTruthy()
  })
})
