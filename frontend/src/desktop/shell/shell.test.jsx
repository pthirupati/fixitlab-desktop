import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'

vi.mock('../../api/client', () => ({ default: { get: vi.fn(() => Promise.resolve({ data: { results: [] } })) } }))
vi.mock('../../api/scenarios', () => ({ scenarioApi: { getTechnologies: vi.fn(() => Promise.resolve([{ name: 'Kafka', slug: 'kafka' }])) } }))
vi.mock('../../api/tutorials', () => ({ tutorialApi: { list: vi.fn(() => Promise.reject(new Error('down'))) } }))
vi.mock('../../api/projects', () => ({ projectApi: { list: vi.fn(() => Promise.resolve([])) } }))
vi.mock('../../api/certifications', () => ({ certApi: { list: vi.fn(() => Promise.resolve([])) } }))
vi.mock('../../api/playgrounds', () => ({
  playgroundApi: { list: vi.fn(() => Promise.resolve({ playgrounds: [{ name: 'Vim drill', slug: 'vim', kind: 'lab_link', scenario_slug: 'vim-lab' }] })) },
}))

import AppActions from './AppActions'
import { actionForKey } from './keys'
import { findRanges } from './find'
import { filterItems, loadPaletteItems } from './paletteItems'
import { leaveThen, setLeaveGuard } from './leaveGuard'

const press = (key, extra = {}, target = document.body) => actionForKey({ key, target, ...extra })

describe('app shortcuts', () => {
  it('maps keys to actions', () => {
    expect(press('f', { ctrlKey: true })).toBe('find')
    expect(press('P', { metaKey: true, shiftKey: true })).toBe('palette')
    expect(press('ArrowLeft', { altKey: true })).toBe('back')
    expect(press(']', { metaKey: true })).toBe('forward')
    expect(press('ArrowLeft')).toBeNull()
  })

  it('leaves terminals and typing alone', () => {
    const terminal = document.createElement('div')
    terminal.className = 'xterm'
    const inner = document.createElement('textarea')
    terminal.appendChild(inner)
    expect(press('f', { ctrlKey: true }, inner)).toBeNull()
    expect(press('ArrowLeft', { altKey: true }, document.createElement('input'))).toBeNull()
  })
})

describe('find on page', () => {
  it('finds every visible match', () => {
    const root = document.createElement('div')
    root.innerHTML = '<p>Disk full. disk</p><p hidden>disk</p><span aria-hidden="true">disk</span>'
    expect(findRanges(root, 'DISK')).toHaveLength(2)
    expect(findRanges(root, '')).toHaveLength(0)
  })
})

describe('palette', () => {
  beforeEach(() => { Element.prototype.scrollIntoView = vi.fn() })

  it('keeps working when one list fails, and follows lab links', async () => {
    const items = await loadPaletteItems()
    expect(filterItems(items, 'kafka')[0].to).toBe('/technologies/kafka')
    expect(filterItems(items, 'vim drill')[0].to).toBe('/scenarios/vim-lab')
    expect(filterItems(items, 'backup settings')[0].to).toBe('/desktop')
  })

  it('opens from the menu and goes to the chosen result with the keyboard', async () => {
    const Where = () => <p data-testid="where">{useLocation().pathname}</p>
    render(<MemoryRouter><AppActions /><Where /></MemoryRouter>)
    act(() => { window.dispatchEvent(new CustomEvent('fixitlab:action', { detail: 'palette' })) })
    const input = screen.getByRole('combobox')
    fireEvent.change(input, { target: { value: 'kafka' } })
    await screen.findByRole('option', { name: /Kafka/ })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(screen.getByTestId('where').textContent).toBe('/technologies/kafka')
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('leave guard', () => {
  it('holds back the move until the screen allows it', () => {
    let allow
    const unset = setLeaveGuard((go) => { allow = go })
    const go = vi.fn()
    leaveThen(go)
    expect(go).not.toHaveBeenCalled()
    allow()
    expect(go).toHaveBeenCalledTimes(1)
    unset()
    leaveThen(go)
    expect(go).toHaveBeenCalledTimes(2)
  })
})
