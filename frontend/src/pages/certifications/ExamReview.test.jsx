import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { ReviewBeforeSubmit, FlagButton } from './ExamReview'

describe('exam review', () => {
  afterEach(cleanup)

  it('counts solved and flagged labs before grading', () => {
    const onSubmit = vi.fn()
    render(<ReviewBeforeSubmit onSubmit={onSubmit} onBack={() => {}} scenarios={[
      { slug: 'a', title: 'A', completed: true },
      { slug: 'b', title: 'B', completed: false, flagged: true },
    ]} />)
    expect(screen.getByText('1 of 2 labs solved, 1 flagged.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Submit for grading' }))
    expect(onSubmit).toHaveBeenCalled()
  })

  it('says whether a lab is flagged', () => {
    render(<FlagButton flagged title="A" onToggle={() => {}} />)
    expect(screen.getByRole('button', { name: 'Flag A to come back to' }).getAttribute('aria-pressed')).toBe('true')
  })
})
