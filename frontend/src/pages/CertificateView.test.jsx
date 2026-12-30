import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import CertificateView, { holderName } from './CertificateView'
import { certApi } from '../api/certifications'

vi.mock('../api/certifications', () => ({ certApi: { myCertificates: vi.fn() } }))

describe('CertificateView', () => {
  afterEach(cleanup)

  it('never uses the built-in placeholder as a name', () => {
    expect(holderName({ first_name: 'FixItLab', last_name: 'Learner' }, 'FixItLab Learner')).toBe('')
    expect(holderName({ first_name: 'Asha', last_name: 'Rao' }, 'FixItLab Learner')).toBe('Asha Rao')
  })

  it('asks for a name, then prints', async () => {
    certApi.myCertificates.mockResolvedValue({
      certificates: [{ certificate_id: 'C1', track_name: 'RHCSA', holder_name: 'FixItLab Learner', score: 90 }],
    })
    window.print = vi.fn()
    render(
      <MemoryRouter initialEntries={['/certificate/track/C1']}>
        <Routes><Route path="/certificate/:kind/:id" element={<CertificateView />} /></Routes>
      </MemoryRouter>,
    )
    const print = await screen.findByRole('button', { name: 'Print or save as PDF' })
    expect(print.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Name on this certificate'), { target: { value: 'Asha Rao' } })
    fireEvent.click(print)
    expect(window.print).toHaveBeenCalled()
  })
})
