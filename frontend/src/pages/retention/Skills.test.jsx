import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import Skills from './Skills'
import { retentionApi } from '../../api/retention'

vi.mock('../../api/retention', () => ({ retentionApi: { skills: vi.fn() } }))

const DATA = {
  graded_labs: 3, min_labs: 3,
  next_step: { skill: 'DNS and name resolution', reason: 'Not yet.', lab: { slug: 'dns-2', title: 'Fix the resolver' } },
  skills: [
    { id: 'dns', label: 'DNS and name resolution', verdict: 'guessing', graded: 3, statement: 'You get there by trial and error.', next: [],
      evidence: [{ slug: 'dns-1', title: 'Name lookups fail', outcome: 'guessed', failed_checks: 3, hints: 0, failed_tasks: ['The name resolves'], date: '2027-01-01' }] },
    { id: 'tls', label: 'Certificates and TLS', verdict: 'not_enough_data', graded: 0, statement: 'Not enough data: 0 graded labs, 3 needed.', next: [], evidence: [] },
  ],
}

describe('Skill map', () => {
  afterEach(cleanup)

  it('shows each statement with its evidence, and says when there is not enough data', async () => {
    retentionApi.skills.mockResolvedValue(DATA)
    render(<MemoryRouter><Skills /></MemoryRouter>)
    expect((await screen.findByRole('link', { name: 'Fix the resolver' })).getAttribute('href')).toBe('/scenarios/dns-2')
    expect(screen.getByTestId('skill-dns').textContent).toContain('3 failed checks')
    expect(screen.getByTestId('skill-dns').textContent).toContain('Still failing at one check: The name resolves')
    expect(screen.getByTestId('skill-tls').textContent).toContain('Not enough data')
  })

  it('offers a retry when the records cannot be read', async () => {
    retentionApi.skills.mockRejectedValue(new Error('offline'))
    render(<MemoryRouter><Skills /></MemoryRouter>)
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeTruthy()
  })
})
