import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LessonPlayer from './LessonPlayer'
import { tutorialApi } from '../../api/tutorials'

vi.mock('../../api/tutorials', () => ({
  tutorialApi: { lesson: vi.fn(), lessonRun: vi.fn(), lessonCheck: vi.fn(), lessonQuiz: vi.fn(), lessonReset: vi.fn() },
}))
vi.mock('../../components/tutorials/TutorialMermaid', () => ({ default: () => <div>diagram</div> }))

const LESSON = {
  slug: 'demo',
  title: 'Demo lesson',
  summary: 'A demo.',
  plain: { simple: 'Simple.', analogy: 'Like this.', why: 'Because.', words: [{ term: 'ls', meaning: 'list' }] },
  diagram: 'flowchart LR\n a --> b',
  parts: [{ name: 'part', does: 'does', breaks: 'breaks' }],
  failures: [{ symptom: 'symptom', check: 'check', fix: 'fix' }],
  real_world: 'Real.',
  steps: [{ id: 'look', kind: 'run', title: 'Look', say: 'List.', commands: ['ls -l'], outputs: [], how: '' }],
  passed_steps: [],
  terminal: { prompt: '# ', transcript: [] },
}

function renderPlayer() {
  return render(
    <MemoryRouter initialEntries={['/tutorials/learn/demo']}>
      <Routes>
        <Route path="/tutorials/learn/:slug" element={<LessonPlayer />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('LessonPlayer', () => {
  afterEach(cleanup)

  beforeEach(() => {
    vi.clearAllMocks()
    tutorialApi.lesson.mockResolvedValue(LESSON)
  })

  it('runs a command on the lesson machine and shows the output', async () => {
    tutorialApi.lessonRun.mockResolvedValue({ output: 'total 0', exit_code: 0, prompt: '# ' })
    renderPlayer()
    fireEvent.click(await screen.findByRole('button', { name: 'Put in terminal: ls -l' }))
    expect(screen.getByLabelText('Command').value).toBe('ls -l')
    fireEvent.click(screen.getByRole('button', { name: 'Run' }))
    await waitFor(() => expect(screen.getByRole('log').textContent).toContain('total 0'))
    expect(tutorialApi.lessonRun).toHaveBeenCalledWith('demo', 'ls -l')
  })

  it('marks a step verified only when the server says so', async () => {
    tutorialApi.lessonCheck.mockResolvedValueOnce({ passed: false, detail: 'Not seen yet', passed_steps: [] })
    tutorialApi.lessonCheck.mockResolvedValueOnce({ passed: true, detail: 'You ran the commands.', passed_steps: ['look'] })
    renderPlayer()
    const button = await screen.findByRole('button', { name: 'Check my work' })
    fireEvent.click(button)
    expect(await screen.findByText('Not seen yet')).toBeTruthy()
    expect(screen.getByLabelText('Not verified yet')).toBeTruthy()
    await waitFor(() => expect(button.disabled).toBe(false))
    fireEvent.click(button)
    expect(await screen.findByLabelText('Verified')).toBeTruthy()
  })
})
