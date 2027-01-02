// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const api = vi.hoisted(() => ({ list: vi.fn(), detail: vi.fn(), prefs: vi.fn(), save: vi.fn() }))
vi.mock('../api/journeys', () => ({ journeyApi: { list: api.list, detail: api.detail } }))
vi.mock('./learnerProfile', () => ({ loadLearnerPrefs: api.prefs, saveLearnerPrefs: api.save }))

import NextLabCard from './NextLabCard'

const lab = (slug, completed) => ({ kind: 'scenario', slug, title: `Lab ${slug}`, resolved: true, completed })
const path = (...labs) => ({
  slug: 'linux-admin', title: 'Junior Linux Admin', role_label: 'Junior Linux Admin',
  steps: [{ kind: 'tutorial_course', references: [] }, { kind: 'scenarios', references: labs }],
})
const mount = (props) => render(<MemoryRouter><NextLabCard {...props} /></MemoryRouter>)

describe('the next lab of the chosen role', () => {
  beforeEach(() => {
    api.prefs.mockReset().mockResolvedValue(null)
    api.save.mockReset().mockImplementation(async (p) => { api.prefs.mockResolvedValue(p) })
    api.list.mockReset().mockResolvedValue([{ slug: 'linux-admin', role_label: 'Junior Linux Admin', steps: [{ kind: 'scenarios' }] }])
    api.detail.mockReset().mockResolvedValue(path(lab('a', false), lab('b', false)))
  })
  afterEach(cleanup)

  it('asks for a role, then gives the first lab', async () => {
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Junior Linux Admin' }))
    expect((await screen.findByRole('link', { name: /Open this lab/ })).getAttribute('href')).toBe('/scenarios/a')
    expect(screen.getByRole('heading', { name: 'Start here' })).toBeTruthy()
    expect(api.save).toHaveBeenCalledWith({ experience: '', interests: [], role: 'linux-admin' })
  })

  it('moves to the next lab once one is solved', async () => {
    api.prefs.mockResolvedValue({ role: 'linux-admin' })
    api.detail.mockResolvedValue(path(lab('a', true), lab('b', false)))
    mount({ compact: true })
    expect((await screen.findByRole('link', { name: /Open this lab/ })).getAttribute('href')).toBe('/scenarios/b')
    expect(screen.getByText('Lab 2 of 2 for Junior Linux Admin')).toBeTruthy()
  })
})
