import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import QuestionBank from './QuestionBank'
import { desktopApi } from '../api'

vi.mock('../api', () => ({
  desktopApi: {
    questionPacks: vi.fn(), questionPack: vi.fn(), saveQuestionPack: vi.fn(), deleteQuestionPack: vi.fn(),
    questionQuiz: vi.fn(), gradeQuestions: vi.fn(),
  },
  errMsg: (e) => e.message,
}))

const builtin = { id: 'builtin-cka', title: 'CKA questions', author: 'FixItLab', read_only: true, choice_questions: 5, case_questions: 0, interview_questions: 0 }
const show = () => render(<MemoryRouter><QuestionBank /></MemoryRouter>)

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Question banks', () => {
  it('practises a bank and shows the score', async () => {
    desktopApi.questionPacks.mockResolvedValue({ packs: [builtin] })
    desktopApi.questionPack.mockResolvedValue({ id: 'builtin-cka', title: 'CKA questions' })
    desktopApi.questionQuiz.mockResolvedValue({ questions: [{ kind: 'choice', id: 'q1', question: 'Which stores state?', options: ['etcd', 'kubelet'], several: false }], skills: [] })
    desktopApi.gradeQuestions.mockResolvedValue({ correct: 1, total: 1, skills: [], rows: [{ kind: 'choice', id: 'q1', correct: true, expected: ['etcd'], explanation: '' }] })
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Practise' }))
    fireEvent.click(await screen.findByLabelText('etcd'))
    fireEvent.click(screen.getByRole('button', { name: 'Check answers' }))
    expect(await screen.findByText('You got 1 of 1.')).toBeTruthy()
    expect(desktopApi.gradeQuestions).toHaveBeenCalledWith('builtin-cka', [{ kind: 'choice', id: 'q1', answer: [0] }])
  })

  it('saves a question written in the editor', async () => {
    const pack = { id: 'mine', title: 'Mine', description: '', author: '', read_only: false, choice_questions: [], case_questions: [], interview_questions: [] }
    desktopApi.questionPacks.mockResolvedValue({ packs: [] })
    desktopApi.saveQuestionPack.mockResolvedValue(pack)
    show()
    fireEvent.change(await screen.findByLabelText('Name of the new bank'), { target: { value: 'Mine' } })
    fireEvent.click(screen.getByRole('button', { name: 'New bank' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Add multiple choice question' }))
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'Two?' } })
    fireEvent.change(screen.getByLabelText('Options, one per line (2 to 6)'), { target: { value: 'yes\nno' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(desktopApi.saveQuestionPack).toHaveBeenLastCalledWith(expect.objectContaining({ replace: true })))
    expect(desktopApi.saveQuestionPack.mock.calls.at(-1)[0].pack.choice_questions[0]).toMatchObject({ options: ['yes', 'no'], answer: [0] })
  })
})
