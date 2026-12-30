// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../../api/notes', () => ({
  notesApi: {
    list: vi.fn(() => Promise.resolve([])),
    save: vi.fn((n) => Promise.resolve({ ...n, version: 1 })),
    remove: vi.fn(),
  },
}))

import Notes from './Notes'
import { notesApi } from '../../api/notes'

describe('notes', () => {
  it('writes a new note and lists it', async () => {
    render(<MemoryRouter><Notes /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'New note' }))
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'LVM steps' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'LVM steps' })).toBeTruthy())
    expect(notesApi.save.mock.calls[0][0].title).toBe('LVM steps')
  })
})
