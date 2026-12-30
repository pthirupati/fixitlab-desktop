import { render, screen, fireEvent, cleanup, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import StoredResume from './StoredResume'
import { interviewsApi } from '../../api/interviews'

vi.mock('../../api/interviews', () => ({
  interviewsApi: { deleteResume: vi.fn(() => Promise.resolve({})), updateProfile: vi.fn(() => Promise.resolve({ has_resume: true })) },
}))

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('stored resume', () => {
  it('removes only after confirmation', async () => {
    const onRemoved = vi.fn()
    render(<StoredResume profile={{ resume_name: 'cv.pdf' }} onRemoved={onRemoved} />)
    expect(screen.getByText('cv.pdf')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Remove resume/ }))
    const dialog = await screen.findByRole('dialog')
    expect(interviewsApi.deleteResume).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove resume' }))
    await waitFor(() => expect(onRemoved).toHaveBeenCalled())
    expect(interviewsApi.deleteResume).toHaveBeenCalledTimes(1)
  })

  it('replaces with only the chosen file', async () => {
    const onReplaced = vi.fn()
    render(<StoredResume profile={{}} onReplaced={onReplaced} />)
    const file = new File(['resume text'], 'new.txt', { type: 'text/plain' })
    fireEvent.change(screen.getByLabelText('Replacement resume file'), { target: { files: [file] } })
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Replace resume' }))
    await waitFor(() => expect(onReplaced).toHaveBeenCalled())
    expect(interviewsApi.updateProfile).toHaveBeenCalledWith({}, file)
  })
})
