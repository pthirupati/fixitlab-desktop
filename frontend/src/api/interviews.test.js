import { describe, expect, it, vi } from 'vitest'
import api from './client'
import { interviewsApi } from './interviews'

vi.mock('./client', () => ({ default: { put: vi.fn(() => Promise.resolve({ data: {} })) } }))

describe('interview profile request', () => {
  it('sends nothing the caller did not give', async () => {
    await interviewsApi.updateProfile({ target_role: 'SRE' })
    expect(api.put).toHaveBeenLastCalledWith('/interviews/profile/', { target_role: 'SRE' })
  })

  it('sends lists as JSON text and empty values as empty fields with a file', async () => {
    await interviewsApi.updateProfile(
      { secondary_technologies: ['Docker'], primary_technology: null, years_experience: 3 },
      new File(['x'], 'cv.txt'),
    )
    const form = api.put.mock.calls.at(-1)[1]
    expect(form.get('secondary_technologies')).toBe('["Docker"]')
    expect(form.get('primary_technology')).toBe('')
    expect(form.get('years_experience')).toBe('3')
    expect([...form.keys()]).not.toContain('resume_text')
  })
})
