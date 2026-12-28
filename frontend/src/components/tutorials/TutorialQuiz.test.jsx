import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import TutorialQuiz from './TutorialQuiz'

const quiz = { question: 'Which command lists pods?', options: ['kubectl get pods', 'kubectl pods'] }

const answer = (option) => {
  fireEvent.click(screen.getByText(option))
  fireEvent.click(screen.getByText('Check answer'))
}

describe('TutorialQuiz', () => {
  afterEach(cleanup)

  it('sends the choices to the server and reports a pass', async () => {
    const onGrade = vi.fn().mockResolvedValue({
      passed: true, correct_count: 1, total: 1,
      results: [{ correct: true, answer: 0, explanation: 'get is the verb that lists.' }],
    })
    const onPassed = vi.fn()
    render(<TutorialQuiz quiz={quiz} onGrade={onGrade} onPassed={onPassed} />)
    answer('kubectl get pods')
    expect(await screen.findByText('get is the verb that lists.')).toBeTruthy()
    expect(onGrade).toHaveBeenCalledWith([0])
    expect(onPassed).toHaveBeenCalled()
  })

  it('offers a retry after a wrong answer', async () => {
    const onGrade = vi.fn().mockResolvedValue({ passed: false, correct_count: 0, total: 1, results: [{ correct: false }] })
    const onPassed = vi.fn()
    render(<TutorialQuiz quiz={quiz} onGrade={onGrade} onPassed={onPassed} />)
    answer('kubectl pods')
    expect(await screen.findByText('Try again')).toBeTruthy()
    expect(onPassed).not.toHaveBeenCalled()
  })

  it('says so when grading fails', async () => {
    render(<TutorialQuiz quiz={quiz} onGrade={vi.fn().mockRejectedValue(new Error('offline'))} />)
    answer('kubectl pods')
    expect(await screen.findByRole('alert')).toBeTruthy()
  })
})
